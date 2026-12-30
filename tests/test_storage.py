"""Tests for Roundweft storage usage, verification, GC and snapshot retention."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roundweft.monitor import run_monitor, snapshot_fingerprint
from roundweft.pack import pack_project
from roundweft.schema import validate_dataset
from roundweft.storage import (
    DEFAULT_KEEP_LAST,
    StorageError,
    collect_garbage,
    hardlink_probe,
    probe_hardlink,
    prune_snapshots,
    state_usage,
    verify_state,
)
from tests.test_monitor import (
    HAS_GIT,
    NOW1,
    NOW2,
    NOW3,
    NOW4,
    make_git_project,
    runner_command,
    write,
)

PRUNE_NOW = "2026-01-05T00:00:00Z"
PRUNE_NOW2 = "2026-01-06T00:00:00Z"
OLD_DATA = b"x,y\n1,2\n"
NEW_DATA = b"x,y\n2,3\n"
NOTES = b"notes\n"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_tree(root: Path) -> dict[str, str]:
    """Hash every regular file under root so read-only checks are exact."""
    entries: dict[str, str] = {}
    for current, dirs, filenames in os.walk(root, followlinks=False):
        current_path = Path(current)
        dirs[:] = [
            name for name in dirs if not (current_path / name).is_symlink()
        ]
        for name in filenames:
            path = current_path / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                entries[relative] = "<symlink>"
                continue
            try:
                entries[relative] = sha256(path.read_bytes())
            except OSError:
                entries[relative] = "<unreadable>"
    return entries


def unique_inode_bytes(root: Path) -> int:
    """Independent inode-aware byte count used to check state_usage.disk."""
    sizes: dict[tuple[int, int], int] = {}
    for current, dirs, filenames in os.walk(root, followlinks=False):
        current_path = Path(current)
        dirs[:] = [
            name for name in dirs if not (current_path / name).is_symlink()
        ]
        for name in filenames:
            path = current_path / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                info = path.stat()
            except OSError:
                continue
            sizes[(info.st_dev, info.st_ino)] = info.st_size
    return sum(sizes.values())


def write_state(
    project: Path,
    state: Path,
    run_ids: list[str],
    *,
    last_audit_run: str,
    latest_run: str | None = None,
    statuses: dict[str, str] | None = None,
) -> dict:
    """Write a minimal state.json matching the monitor layout."""
    entries = []
    by_id = {}
    for index, run_id in enumerate(run_ids, start=1):
        run_dir = state / "runs" / run_id
        entry = {
            "run_id": run_id,
            "run_index": index,
            "run_dir": f"runs/{run_id}",
            "status": (statuses or {}).get(run_id, "audited"),
            "generated_at": "2026-01-01T00:00:00+00:00",
            "snapshot": {
                "fingerprint": snapshot_fingerprint(run_dir / "snapshot"),
            },
        }
        entries.append(entry)
        by_id[run_id] = entry
    state_obj = {
        "state_version": 1,
        "monitor_version": "0.1",
        "project": {
            "id": "proj-test",
            "title": "synthetic",
            "root": project.as_posix(),
        },
        "project_id": "proj-test",
        "title": "synthetic",
        "envelope": {"id": "env-test", "round_ids": []},
        "envelope_id": "env-test",
        "rounds": [],
        "runs": entries,
        "latest_run": latest_run or run_ids[-1],
        "last_audit": {
            "run_id": last_audit_run,
            "audit": f"runs/{last_audit_run}/audit.json",
            "snapshot": {
                "fingerprint": by_id[last_audit_run]["snapshot"]["fingerprint"],
            },
            "round_ids": [],
            "round_sources": [],
        },
    }
    (state / "state.json").write_text(
        json.dumps(state_obj, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return state_obj


def build_synthetic_state(
    root: Path,
    *,
    runs: int = 6,
    last_audit_run: str = "0004",
    latest_run: str | None = None,
    artifacts: bool = True,
    object_store: bool = True,
    old_runs: int = 3,
):
    """Create a monitor-shaped state with pack_project snapshots.

    Runs 1..old_runs carry OLD_DATA; later runs carry NEW_DATA.  No audit or
    report is valid unless artifacts=False; these states are for usage, prune
    and GC tests, not verify_state (which uses real monitor runs).
    """
    project = root / "project"
    project.mkdir(parents=True)
    state = project / ".roundweft"
    (state / "runs").mkdir(parents=True)
    staging = root / "staging"
    staging.mkdir()
    manifests: dict[str, dict] = {}
    run_ids: list[str] = []
    for index in range(1, runs + 1):
        run_id = f"{index:04d}"
        run_ids.append(run_id)
        (project / "data.csv").write_bytes(OLD_DATA if index <= old_runs else NEW_DATA)
        (project / "notes.md").write_bytes(NOTES)
        output = staging / f"snap-{run_id}"
        if object_store:
            manifest = pack_project(project, output, object_store=state / "objects")
        else:
            manifest = pack_project(project, output)
        run_dir = state / "runs" / run_id
        run_dir.mkdir(parents=True)
        shutil.move(str(output), str(run_dir / "snapshot"))
        if artifacts:
            for name in ("draft.json", "evidence.json", "values.json"):
                (run_dir / name).write_text("{}\n", encoding="utf-8")
            (run_dir / "audit.json").write_text(
                json.dumps({"run_id": run_id}) + "\n", encoding="utf-8"
            )
            (run_dir / "report.html").write_text(
                f"<html>report {run_id}</html>\n", encoding="utf-8"
            )
            (run_dir / "run.json").write_text(
                json.dumps({"run_id": run_id}) + "\n", encoding="utf-8"
            )
            (run_dir / "task").mkdir()
            (run_dir / "task" / "TASK.md").write_text("task\n", encoding="utf-8")
        manifests[run_id] = manifest
    state_obj = write_state(
        project,
        state,
        run_ids,
        last_audit_run=last_audit_run,
        latest_run=latest_run,
    )
    return {
        "project": project,
        "state": state,
        "manifests": manifests,
        "run_ids": run_ids,
        "state_obj": state_obj,
    }


def put_orphan(state: Path, content: bytes) -> tuple[str, Path]:
    digest = sha256(content)
    path = state / "objects" / digest[:2] / digest
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return digest, path


def choose_free_orphan(state: Path) -> tuple[str, Path]:
    """Pick deterministic orphan bytes whose shard is not already in use."""
    objects = state / "objects"
    existing_shards = (
        {child.name for child in objects.iterdir() if child.is_dir()}
        if objects.is_dir()
        else set()
    )
    for index in range(10000):
        content = f"orphan object payload {index}\n".encode("utf-8")
        digest = sha256(content)
        if digest[:2] not in existing_shards:
            path = objects / digest[:2] / digest
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            return digest, path
    raise AssertionError("could not find a free object shard")


class StorageTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def assert_json_safe(self, value):
        try:
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as error:  # pragma: no cover - failure path
            self.fail(f"result is not JSON-safe: {error}")
        self.assertEqual(json.loads(encoded), value)


class MonitorStorageCase(StorageTestCase):
    """Shared setup for tests that drive the real monitor workflow."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.counter = self.root / "runner-counter.log"
        self.runner = runner_command(self.counter)
        self.case = 0

    def make_project(self) -> Path:
        self.case += 1
        case = self.root / f"case-{self.case}"
        case.mkdir()
        return make_git_project(case)["project"]

    def monitor(self, project: Path, now: str) -> dict:
        return run_monitor(project, runner=self.runner, now=now)

    def runner_calls(self) -> int:
        if not self.counter.exists():
            return 0
        return len(self.counter.read_text(encoding="utf-8").splitlines())


# ---------------------------------------------------------------------------
# Hardlink capability probe


class HardlinkProbeTests(StorageTestCase):
    def test_probe_uses_state_directory_and_cleans_up(self):
        state = self.root / "state"
        state.mkdir()
        before = sorted(path.name for path in state.iterdir())
        result = probe_hardlink(state)
        self.assert_json_safe(result)
        self.assertEqual(result["method"], "os.link")
        self.assertEqual(result["scope"], "state")
        self.assertTrue(result["state_dir_tested"])
        self.assertEqual(result["tested_in"], str(state.resolve()))
        self.assertTrue(result["cleanup_ok"])
        self.assertIsNone(result["cleanup_error"])
        self.assertEqual(sorted(path.name for path in state.iterdir()), before)

        # Compare against an independent manual os.link attempt.
        manual = state / "manual-probe"
        manual.mkdir()
        expected = True
        try:
            (manual / "a").write_bytes(b"probe\n")
            try:
                os.link(manual / "a", manual / "b")
            except OSError:
                expected = False
        finally:
            shutil.rmtree(manual)
        self.assertEqual(result["supported"], expected)
        if result["supported"]:
            self.assertIsNone(result["reason"])
        else:
            self.assertTrue(result["reason"])
        self.assertIs(hardlink_probe, probe_hardlink)

    def test_probe_reports_failure_when_os_link_fails(self):
        state = self.root / "state"
        state.mkdir()
        before = sorted(path.name for path in state.iterdir())
        with mock.patch(
            "roundweft.storage.os.link",
            side_effect=OSError("simulated link failure"),
        ):
            result = probe_hardlink(state)
        self.assert_json_safe(result)
        self.assertFalse(result["supported"])
        self.assertIn("simulated link failure", result["reason"])
        self.assertEqual(result["scope"], "state")
        self.assertTrue(result["state_dir_tested"])
        self.assertTrue(result["cleanup_ok"])
        self.assertEqual(sorted(path.name for path in state.iterdir()), before)

    def test_probe_falls_back_to_temp_and_handles_invalid_state_dir(self):
        missing = self.root / "not-there"
        fallback = probe_hardlink(missing)
        self.assert_json_safe(fallback)
        self.assertEqual(fallback["scope"], "system_temp")
        self.assertFalse(fallback["state_dir_tested"])
        self.assertTrue(fallback["cleanup_ok"])
        self.assertFalse(missing.exists())

        bare = probe_hardlink()
        self.assert_json_safe(bare)
        self.assertEqual(bare["scope"], "system_temp")
        self.assertTrue(bare["cleanup_ok"])

        not_a_dir = self.root / "state-file"
        not_a_dir.write_text("not a directory\n", encoding="utf-8")
        invalid = probe_hardlink(not_a_dir)
        self.assert_json_safe(invalid)
        self.assertFalse(invalid["supported"])
        self.assertEqual(invalid["scope"], "invalid_state_dir")
        self.assertFalse(invalid["state_dir_tested"])
        self.assertIn("not a directory", invalid["reason"])
        self.assertTrue(not_a_dir.is_file())


# ---------------------------------------------------------------------------
# State usage / cost reporting


class StateUsageTests(StorageTestCase):
    def test_usage_on_dedup_state_reports_counts_bytes_and_unique_inodes(self):
        info = build_synthetic_state(self.root)
        project = info["project"]
        state = info["state"]
        manifests = info["manifests"]
        before_tree = file_tree(state)
        state_bytes = (state / "state.json").read_bytes()

        usage = state_usage(project)
        self.assert_json_safe(usage)
        self.assertTrue(usage["ok"], usage["errors"])
        self.assertEqual(usage["errors"], [])
        self.assertTrue(usage["state_exists"])
        self.assertTrue(usage["state_readable"])
        self.assertEqual(Path(usage["state_dir"]), state.resolve())

        # Runs.
        self.assertEqual(usage["runs"]["state_runs"], 6)
        self.assertEqual(usage["runs"]["run_dirs"], 6)
        self.assertEqual(usage["runs"]["managed"], 6)
        self.assertEqual(usage["runs"]["unmanaged"], 0)
        self.assertEqual(usage["runs"]["unmanaged_run_ids"], [])
        self.assertEqual(usage["runs"]["missing_run_dirs"], [])
        self.assertEqual(usage["runs"]["latest_run"], "0006")
        self.assertEqual(usage["runs"]["last_audit_run"], "0004")
        self.assertEqual(len(usage["runs"]["by_run"]), 6)

        # Snapshots: 6 retained * 2 files * 14 bytes.
        self.assertEqual(usage["snapshots"]["total"], 6)
        self.assertEqual(usage["snapshots"]["retained"], 6)
        self.assertEqual(usage["snapshots"]["pruned"], 0)
        self.assertEqual(usage["snapshots"]["file_count"], 12)
        self.assertEqual(usage["snapshots"]["logical_bytes"], 84)
        self.assertEqual(usage["snapshots"]["actual_file_count"], 12)

        expected_linked = sum(m["dedup"]["files_linked"] for m in manifests.values())
        expected_copied = sum(m["dedup"]["files_copied"] for m in manifests.values())
        self.assertEqual(expected_linked + expected_copied, 12)

        # Objects: old data, new data, notes.
        objects = usage["objects"]
        self.assertEqual(objects["count"], 3)
        self.assertEqual(objects["bytes"], 22)
        self.assertEqual(objects["referenced_count"], 3)
        self.assertEqual(objects["referenced_bytes"], 22)
        self.assertEqual(objects["orphan_count"], 0)
        self.assertEqual(objects["orphan_bytes"], 0)
        self.assertTrue(objects["referenced_complete"])
        self.assertEqual(objects["unexpected_count"], 0)
        self.assertEqual(objects["missing_referenced_count"], 0)
        self.assertEqual(objects["missing_referenced"], [])

        # Disk accounting counts shared inodes once.
        disk = usage["disk"]
        self.assertEqual(disk["unique_bytes"], unique_inode_bytes(state))
        self.assertEqual(disk["snapshot_files"], 12)
        self.assertEqual(disk["snapshot_files_hardlinked"], expected_linked)
        self.assertEqual(disk["snapshot_files_single_link"], expected_copied)
        self.assertEqual(
            disk["unique_bytes"],
            disk["objects_bytes"]
            + disk["snapshot_files_bytes"]
            + disk["metadata_bytes"]
            - disk["shared_snapshot_object_bytes"],
        )
        self.assertEqual(usage["snapshots"]["actual_bytes"], disk["snapshot_files_bytes"])
        self.assertEqual(usage["summary"]["unique_disk_bytes"], disk["unique_bytes"])
        if expected_linked:
            self.assertGreater(disk["shared_snapshot_object_bytes"], 0)
            self.assertEqual(disk["snapshot_files_exclusive_bytes"], 0)
            self.assertLess(
                disk["unique_bytes"],
                disk["objects_bytes"]
                + disk["snapshot_files_bytes"]
                + disk["metadata_bytes"],
            )
        else:
            self.assertEqual(disk["shared_snapshot_object_bytes"], 0)

        # Actual linked/copied/fallback counts come from manifests.
        dedup = usage["dedup"]
        self.assertEqual(dedup["manifests"], 6)
        self.assertEqual(dedup["retained_manifests"], 6)
        self.assertEqual(dedup["pruned_manifests"], 0)
        self.assertEqual(dedup["snapshots_with_dedup"], 6)
        self.assertEqual(dedup["snapshots_without_dedup"], 0)
        self.assertEqual(dedup["objects_new_total"], 3)
        self.assertEqual(dedup["objects_reused_total"], 9)
        self.assertEqual(dedup["unique_objects_total"], 12)
        self.assertEqual(dedup["files_linked_total"], expected_linked)
        self.assertEqual(dedup["files_copied_total"], expected_copied)
        self.assertEqual(
            dedup["retained_files_linked_total"], expected_linked
        )
        self.assertEqual(
            dedup["retained_files_copied_total"], expected_copied
        )
        self.assertEqual(dedup["fallback"], expected_copied > 0)
        self.assertEqual(
            dedup["fallback_run_count"], 6 if expected_copied else 0
        )
        self.assertEqual(len(dedup["by_run"]), 6)
        for entry in dedup["by_run"]:
            self.assertEqual(entry["files_linked"] + entry["files_copied"], 2)

        # Hardlink probe runs inside the state directory and cleans up.
        hardlink = usage["hardlink"]
        self.assert_json_safe(hardlink)
        self.assertEqual(hardlink["scope"], "state")
        self.assertTrue(hardlink["state_dir_tested"])
        self.assertTrue(hardlink["cleanup_ok"])
        self.assertEqual(hardlink["tested_in"], str(state.resolve()))
        self.assertEqual(usage["summary"]["hardlink_supported"], hardlink["supported"])

        # Estimated additional disk from the latest retained manifest (run 6).
        estimated = usage["estimated_additional"]
        self.assertTrue(estimated["derivable"])
        self.assertEqual(estimated["basis_run_id"], "0006")
        self.assertEqual(estimated["first_run"]["object_store_bytes"], 14)
        self.assertEqual(estimated["first_run"]["snapshot_bytes"], estimated["next_run_same_content"]["snapshot_bytes"])
        self.assertEqual(estimated["next_run_same_content"]["object_store_bytes"], 0)
        expected_next = 0 if hardlink["supported"] and not expected_copied else 14
        self.assertEqual(estimated["next_run_same_content"]["total_bytes"], expected_next)
        self.assertEqual(usage["summary"]["estimated_next_run_bytes"], expected_next)
        if expected_copied:
            self.assertEqual(estimated["mode"], "copy-fallback")
        elif hardlink["supported"]:
            self.assertEqual(estimated["mode"], "hardlink-dedup")
        else:
            self.assertEqual(estimated["mode"], "copy-no-hardlink")
        self.assertTrue(estimated["metadata_excluded"])

        # Retention state and next prune plan under the default policy.
        retention = usage["retention"]
        self.assertFalse(retention["present"])
        self.assertEqual(retention["policy_source"], "default")
        self.assertEqual(retention["keep_last"], DEFAULT_KEEP_LAST)
        self.assertEqual(retention["protected_run_ids"], ["0004", "0005", "0006"])
        self.assertEqual(retention["protected_reasons"]["0004"], ["last_n", "last_audit"])
        self.assertEqual(retention["protected_reasons"]["0006"], ["last_n", "latest_run"])
        self.assertEqual(retention["next_prune_run_ids"], ["0001", "0002", "0003"])
        self.assertEqual(retention["next_prune_logical_bytes"], 42)
        self.assertEqual(retention["pruned_run_ids"], [])

        # Summary mirrors the detailed sections.
        self.assertEqual(usage["summary"]["runs"], 6)
        self.assertEqual(usage["summary"]["snapshots_retained"], 6)
        self.assertEqual(usage["summary"]["snapshots_pruned"], 0)
        self.assertEqual(usage["summary"]["snapshots_missing"], 0)
        self.assertEqual(usage["summary"]["snapshots_unreadable"], 0)
        self.assertEqual(usage["summary"]["snapshot_files"], 12)
        self.assertEqual(usage["summary"]["logical_snapshot_bytes"], 84)
        self.assertEqual(usage["summary"]["objects"], 3)
        self.assertEqual(usage["summary"]["object_bytes"], 22)
        self.assertEqual(usage["summary"]["orphan_objects"], 0)
        self.assertEqual(usage["summary"]["dedup_files_linked"], expected_linked)
        self.assertEqual(usage["summary"]["dedup_files_copied"], expected_copied)
        self.assertEqual(usage["summary"]["dedup_fallback"], expected_copied > 0)

        # Read-only and deterministic (the probe cleans up after itself).
        self.assertEqual(file_tree(state), before_tree)
        self.assertEqual((state / "state.json").read_bytes(), state_bytes)
        self.assertEqual(state_usage(project), usage)

    def test_usage_reports_fallback_copies_from_manifest(self):
        project = self.root / "fallback-project"
        project.mkdir()
        (project / "a.txt").write_bytes(b"alpha\n")
        (project / "b.txt").write_bytes(b"beta\n")
        state = project / ".roundweft"
        (state / "runs").mkdir(parents=True)
        staging = self.root / "fallback-staging"
        staging.mkdir()
        first = pack_project(project, staging / "s1", object_store=state / "objects")
        if first["dedup"]["files_linked"] == 0:
            self.skipTest("hardlinks are unavailable in this environment")
        with mock.patch(
            "roundweft.pack.os.link",
            side_effect=OSError(5, "simulated hardlink failure"),
        ):
            second = pack_project(project, staging / "s2", object_store=state / "objects")
        self.assertIs(second["dedup"]["fallback"], True)
        self.assertIn("simulated hardlink failure", second["dedup"]["fallback_reason"])
        self.assertEqual(second["dedup"]["files_linked"], 0)
        self.assertEqual(second["dedup"]["files_copied"], 2)
        for number, manifest in ((1, first), (2, second)):
            run_id = f"{number:04d}"
            run_dir = state / "runs" / run_id
            run_dir.mkdir(parents=True)
            shutil.move(str(staging / f"s{number}"), str(run_dir / "snapshot"))
        write_state(
            project,
            state,
            ["0001", "0002"],
            last_audit_run="0002",
            latest_run="0002",
        )

        usage = state_usage(project)
        self.assert_json_safe(usage)
        self.assertTrue(usage["ok"], usage["errors"])
        dedup = usage["dedup"]
        self.assertEqual(dedup["files_linked_total"], 2)
        self.assertEqual(dedup["files_copied_total"], 2)
        self.assertEqual(dedup["retained_files_linked_total"], 2)
        self.assertEqual(dedup["retained_files_copied_total"], 2)
        self.assertTrue(dedup["fallback"])
        self.assertEqual(dedup["fallback_run_count"], 1)
        self.assertEqual(dedup["fallback_run_ids"], ["0002"])
        self.assertIn("simulated hardlink failure", dedup["fallback_reasons"][0])
        by_run = {entry["run_id"]: entry for entry in dedup["by_run"]}
        self.assertEqual(by_run["0001"]["files_linked"], 2)
        self.assertEqual(by_run["0001"]["files_copied"], 0)
        self.assertFalse(by_run["0001"]["fallback"])
        self.assertEqual(by_run["0002"]["files_linked"], 0)
        self.assertEqual(by_run["0002"]["files_copied"], 2)
        self.assertTrue(by_run["0002"]["fallback"])

        # Snapshot1 is linked to objects, snapshot2 is copied.
        disk = usage["disk"]
        self.assertEqual(disk["snapshot_files"], 4)
        self.assertEqual(disk["snapshot_files_hardlinked"], 2)
        self.assertEqual(disk["snapshot_files_single_link"], 2)
        self.assertEqual(disk["shared_snapshot_object_bytes"], 11)
        self.assertEqual(disk["snapshot_files_exclusive_bytes"], 11)
        self.assertEqual(disk["unique_bytes"], unique_inode_bytes(state))
        self.assertEqual(
            disk["unique_bytes"],
            disk["objects_bytes"]
            + disk["snapshot_files_bytes"]
            + disk["metadata_bytes"]
            - disk["shared_snapshot_object_bytes"],
        )

        # Since the latest manifest fell back to copies, the next same-content
        # run is estimated as a copy too.
        estimated = usage["estimated_additional"]
        self.assertTrue(estimated["derivable"])
        self.assertEqual(estimated["mode"], "copy-fallback")
        self.assertEqual(estimated["first_run"]["object_store_bytes"], 11)
        self.assertEqual(estimated["first_run"]["snapshot_bytes"], 11)
        self.assertEqual(estimated["first_run"]["total_bytes"], 22)
        self.assertEqual(estimated["next_run_same_content"]["snapshot_bytes"], 11)
        self.assertEqual(estimated["next_run_same_content"]["total_bytes"], 11)
        self.assertEqual(usage["objects"]["orphan_count"], 0)

    def test_usage_reports_legacy_full_copies_and_missing_state(self):
        # A project with no state directory is reported as empty without writes.
        empty_project = self.root / "empty-project"
        empty_project.mkdir()
        (empty_project / "x.txt").write_text("x\n", encoding="utf-8")
        missing = state_usage(empty_project)
        self.assert_json_safe(missing)
        self.assertTrue(missing["ok"])
        self.assertFalse(missing["state_exists"])
        self.assertEqual(missing["summary"]["runs"], 0)
        self.assertEqual(missing["summary"]["snapshots_retained"], 0)
        self.assertEqual(missing["summary"]["unique_disk_bytes"], 0)
        self.assertIsNone(missing["summary"]["orphan_objects"])
        self.assertTrue(missing["warnings"])
        self.assertFalse((empty_project / ".roundweft").exists())
        self.assertEqual(missing["hardlink"]["scope"], "system_temp")

        # A legacy snapshot packed without an object store: no dedup block.
        legacy_root = self.root / "legacy"
        legacy_root.mkdir()
        info = build_synthetic_state(
            legacy_root,
            runs=1,
            last_audit_run="0001",
            artifacts=False,
            object_store=False,
        )
        project = info["project"]
        state = info["state"]
        manifest = info["manifests"]["0001"]
        self.assertNotIn("dedup", manifest)
        usage = state_usage(project)
        self.assert_json_safe(usage)
        self.assertTrue(usage["ok"], usage["errors"])
        self.assertEqual(usage["snapshots"]["retained"], 1)
        self.assertEqual(usage["snapshots"]["file_count"], 2)
        self.assertEqual(usage["snapshots"]["logical_bytes"], 14)
        self.assertEqual(usage["objects"]["count"], 0)
        self.assertEqual(usage["objects"]["referenced_count"], 0)
        self.assertEqual(usage["objects"]["orphan_count"], 0)
        self.assertTrue(usage["objects"]["referenced_complete"])
        self.assertFalse(usage["objects"]["exists"])
        dedup = usage["dedup"]
        self.assertEqual(dedup["manifests"], 1)
        self.assertEqual(dedup["snapshots_with_dedup"], 0)
        self.assertEqual(dedup["snapshots_without_dedup"], 1)
        self.assertEqual(dedup["legacy_run_ids"], ["0001"])
        self.assertEqual(dedup["legacy_file_count"], 2)
        self.assertEqual(dedup["files_linked_total"], 0)
        self.assertEqual(dedup["files_copied_total"], 0)
        self.assertFalse(dedup["fallback"])
        self.assertEqual(usage["disk"]["snapshot_files_hardlinked"], 0)
        self.assertEqual(usage["disk"]["snapshot_files_single_link"], 2)
        self.assertEqual(usage["summary"]["unique_disk_bytes"], unique_inode_bytes(state))
        estimated = usage["estimated_additional"]
        self.assertTrue(estimated["derivable"])
        self.assertEqual(estimated["mode"], "full-copy")
        self.assertEqual(estimated["first_run"]["total_bytes"], 14)
        self.assertEqual(estimated["next_run_same_content"]["total_bytes"], 14)

    def test_usage_does_not_guess_orphans_when_retained_manifest_is_missing(self):
        info = build_synthetic_state(
            self.root, runs=2, last_audit_run="0002", latest_run="0002", artifacts=False
        )
        state = info["state"]
        (state / "runs" / "0001" / "snapshot" / "pack.json").unlink()
        usage = state_usage(info["project"])
        self.assert_json_safe(usage)
        self.assertFalse(usage["ok"])
        self.assertTrue(
            any("not retained and not documented as pruned" in error for error in usage["errors"])
        )
        self.assertEqual(usage["snapshots"]["retained"], 1)
        self.assertEqual(usage["snapshots"]["missing"], 1)
        self.assertEqual(usage["summary"]["snapshots_missing"], 1)
        self.assertFalse(usage["objects"]["referenced_complete"])
        self.assertIsNone(usage["objects"]["orphan_count"])
        self.assertIsNone(usage["objects"]["orphan_bytes"])
        self.assertIsNone(usage["summary"]["orphan_objects"])
        self.assertIsNone(usage["summary"]["orphan_bytes"])
        # Only the readable retained manifest contributes references.
        self.assertEqual(usage["objects"]["referenced_count"], 2)
        self.assertEqual(usage["objects"]["count"], 2)
        self.assertTrue(any("snapshot manifest is missing" in warning for warning in usage["warnings"]))


# ---------------------------------------------------------------------------
# History integrity verification (real monitor states)


@unittest.skipUnless(HAS_GIT, "git is not available")
class VerifyStateTests(MonitorStorageCase):
    def test_verify_clean_state_shape_read_only_and_unmanaged_run(self):
        project = self.make_project()
        self.monitor(project, NOW1)
        self.monitor(project, NOW2)
        state = project / ".roundweft"
        before_tree = file_tree(state)

        first = verify_state(project, now=NOW2)
        self.assert_json_safe(first)
        self.assertEqual(verify_state(project, now=NOW2), first)
        self.assertEqual(file_tree(state), before_tree)

        for key in ("ok", "checked_at", "runs", "errors", "summary"):
            self.assertIn(key, first)
        self.assertTrue(first["ok"], first["errors"])
        self.assertEqual(first["errors"], [])
        self.assertEqual(first["warnings"], [])
        self.assertEqual(first["checked_at"], "2026-01-02T00:00:00+00:00")
        self.assertEqual(first["state"]["present"], True)
        self.assertEqual(first["state"]["valid"], True)
        self.assertEqual(first["state"]["runs"], 2)
        self.assertEqual(first["state"]["latest_run"], "0002")
        self.assertEqual(first["state"]["last_audit_run"], "0001")
        self.assertEqual(first["retention"]["present"], False)
        self.assertEqual(first["retention"]["valid"], True)
        self.assertEqual([run["run_id"] for run in first["runs"]], ["0001", "0002"])

        summary = first["summary"]
        self.assertEqual(summary["runs"], 2)
        self.assertEqual(summary["managed_runs"], 2)
        self.assertEqual(summary["unmanaged_runs"], 0)
        self.assertEqual(summary["snapshots_retained"], 2)
        self.assertEqual(summary["snapshots_pruned_metadata_only"], 0)
        self.assertEqual(summary["snapshots_corrupt"], 0)
        self.assertEqual(summary["audits_checked"], 2)
        self.assertEqual(summary["audits_valid"], 2)
        self.assertEqual(summary["audits_missing"], 0)
        self.assertEqual(summary["audit_validation_errors"], 0)
        self.assertEqual(summary["artifacts_missing"], 0)
        self.assertEqual(summary["artifacts_invalid"], 0)
        self.assertEqual(summary["missing_evidence_paths"], 0)
        self.assertEqual(summary["errors"], 0)
        self.assertEqual(summary["warnings"], 0)
        self.assertGreater(summary["evidence_paths_checked"], 0)

        for run in first["runs"]:
            run_id = run["run_id"]
            run_dir = state / "runs" / run_id
            manifest = load_json(run_dir / "snapshot" / "pack.json")
            self.assertTrue(run["managed"])
            self.assertEqual(run["status"], "verified")
            self.assertTrue(run["ok"])
            self.assertEqual(run["errors"], [])
            self.assertEqual(run["warnings"], [])
            snapshot = run["snapshot"]
            self.assertEqual(snapshot["status"], "retained")
            self.assertTrue(snapshot["verified"])
            self.assertFalse(snapshot["metadata_only"])
            self.assertEqual(snapshot["file_count"], manifest["file_count"])
            self.assertEqual(snapshot["total_bytes"], manifest["total_bytes"])
            self.assertEqual(snapshot["fingerprint"], snapshot_fingerprint(run_dir / "snapshot"))
            self.assertEqual(snapshot["errors"], [])
            self.assertIs(snapshot["contents_copied"], True)
            self.assertEqual(snapshot["hardlink_fallback"], manifest["dedup"]["fallback"])
            self.assertEqual(snapshot["dedup"]["files_linked"], manifest["dedup"]["files_linked"])
            self.assertEqual(snapshot["dedup"]["files_copied"], manifest["dedup"]["files_copied"])
            audit = run["audit"]
            self.assertTrue(audit["present"])
            self.assertTrue(audit["valid"])
            self.assertEqual(audit["errors"], [])
            self.assertEqual(audit["missing_references"], [])
            self.assertGreater(audit["references_checked"], 0)
            self.assertEqual(
                run["artifacts"]["present"],
                ["draft.json", "audit.json", "evidence.json", "values.json", "report.html", "run.json"],
            )
            self.assertEqual(run["artifacts"]["missing"], [])
            self.assertEqual(run["artifacts"]["invalid"], [])
        self.assertEqual(
            summary["evidence_paths_checked"],
            sum(run["audit"]["references_checked"] for run in first["runs"]),
        )

        # An unmanaged run directory (for example a kept failed run) is
        # inspected for its snapshot but does not require audit artifacts.
        shutil.copytree(
            state / "runs" / "0002" / "snapshot",
            state / "runs" / "0003" / "snapshot",
        )
        with_unmanaged = verify_state(project, now=NOW2)
        self.assert_json_safe(with_unmanaged)
        self.assertTrue(with_unmanaged["ok"], with_unmanaged["errors"])
        self.assertEqual(with_unmanaged["summary"]["unmanaged_runs"], 1)
        self.assertEqual(with_unmanaged["summary"]["managed_runs"], 2)
        self.assertEqual(with_unmanaged["summary"]["snapshots_retained"], 3)
        unmanaged = next(run for run in with_unmanaged["runs"] if run["run_id"] == "0003")
        self.assertFalse(unmanaged["managed"])
        self.assertEqual(unmanaged["status"], "unmanaged")
        self.assertTrue(unmanaged["ok"])
        self.assertEqual(unmanaged["snapshot"]["status"], "retained")
        self.assertTrue(unmanaged["snapshot"]["verified"])
        self.assertFalse(unmanaged["audit"]["present"])
        self.assertEqual(unmanaged["audit"]["note"], "unmanaged run directory; audit artifacts are not required")

    def test_verify_detects_tampered_snapshot_and_missing_run_artifacts(self):
        project = self.make_project()
        self.monitor(project, NOW1)
        self.monitor(project, NOW2)
        state = project / ".roundweft"

        # Break one snapshot file's hardlink (unlink first) so only run 0001 is
        # tampered and run 0002 still verifies against the shared object.
        snapshot_file = state / "runs" / "0001" / "snapshot" / "files" / "results.csv"
        snapshot_file.unlink()
        snapshot_file.write_bytes(b"tampered results\n")
        (state / "runs" / "0002" / "audit.json").unlink()
        (state / "runs" / "0002" / "report.html").unlink()

        result = verify_state(project, now=NOW2)
        self.assert_json_safe(result)
        self.assertFalse(result["ok"])
        self.assertTrue(result["errors"])
        runs = {run["run_id"]: run for run in result["runs"]}

        broken = runs["0001"]
        self.assertEqual(broken["status"], "error")
        self.assertFalse(broken["ok"])
        self.assertEqual(broken["snapshot"]["status"], "corrupt")
        self.assertFalse(broken["snapshot"]["verified"])
        self.assertTrue(broken["snapshot"]["errors"])
        self.assertTrue(
            any("snapshot verification failed" in error for error in broken["errors"])
        )
        self.assertTrue(broken["audit"]["valid"])
        self.assertEqual(broken["artifacts"]["missing"], [])

        missing = runs["0002"]
        self.assertEqual(missing["status"], "error")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["snapshot"]["status"], "retained")
        self.assertTrue(missing["snapshot"]["verified"])
        self.assertEqual(missing["snapshot"]["errors"], [])
        self.assertEqual(
            missing["artifacts"]["missing"], ["audit.json", "report.html"]
        )
        self.assertFalse(missing["audit"]["present"])
        self.assertFalse(missing["audit"]["valid"])

        summary = result["summary"]
        self.assertEqual(summary["snapshots_retained"], 1)
        self.assertEqual(summary["snapshots_corrupt"], 1)
        self.assertEqual(summary["audits_checked"], 1)
        self.assertEqual(summary["audits_valid"], 1)
        self.assertEqual(summary["audits_missing"], 1)
        self.assertEqual(summary["artifacts_missing"], 2)
        self.assertEqual(summary["errors"], len(result["errors"]))
        self.assertTrue(any("run 0002: run artifact is missing: audit.json" in error for error in result["errors"]))
        self.assertTrue(any("run 0002: run artifact is missing: report.html" in error for error in result["errors"]))

    def test_verify_detects_audit_citations_outside_snapshot_manifest(self):
        project = self.make_project()
        self.monitor(project, NOW1)
        state = project / ".roundweft"
        clean = verify_state(project, now=NOW1)
        base_checks = clean["runs"][0]["audit"]["references_checked"]
        audit_path = state / "runs" / "0001" / "audit.json"
        audit = load_json(audit_path)
        ghost = "ghost-evidence-not-in-snapshot.txt"
        round_item = audit["rounds"][0]
        round_item["evidence_refs"].append({"path": ghost, "locator": "whole file"})
        round_item["claim_changes"][0]["evidence_refs"].append(
            {"path": ghost, "locator": "whole file"}
        )
        round_item["value_checks"].append(
            {
                "id": "V-ghost",
                "statement": "Ghost assertion used only to test coverage.",
                "assertions": [
                    {
                        "path": ghost,
                        "locator": "whole file",
                        "field": "value",
                        "op": "gt",
                        "expected": 0,
                    }
                ],
            }
        )
        # The modified record must still pass schema validation, so the
        # failure comes from manifest coverage rather than schema errors.
        self.assertEqual(validate_dataset(audit), [])
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        result = verify_state(project, now=NOW1)
        self.assert_json_safe(result)
        self.assertFalse(result["ok"])
        run = result["runs"][0]
        self.assertEqual(run["status"], "error")
        self.assertEqual(run["snapshot"]["status"], "retained")
        self.assertTrue(run["snapshot"]["verified"])
        self.assertEqual(run["audit"]["valid"], True)
        self.assertEqual(run["audit"]["missing_references"], [ghost])
        self.assertEqual(run["audit"]["references_checked"], base_checks + 3)
        self.assertEqual(result["summary"]["missing_evidence_paths"], 1)
        kinds = " | ".join(run["errors"])
        self.assertIn("evidence_ref", kinds)
        self.assertIn("claim_change_evidence_ref", kinds)
        self.assertIn("value_assertion", kinds)
        self.assertTrue(any(ghost in error for error in run["errors"]))
        self.assertTrue(all("not in the snapshot manifest" in error for error in run["errors"]))

    def test_verify_detects_invalid_audit_schema(self):
        project = self.make_project()
        self.monitor(project, NOW1)
        state = project / ".roundweft"
        audit_path = state / "runs" / "0001" / "audit.json"
        audit = load_json(audit_path)
        audit["schema_version"] = "0.0.0"
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        result = verify_state(project, now=NOW1)
        self.assert_json_safe(result)
        self.assertFalse(result["ok"])
        run = result["runs"][0]
        self.assertEqual(run["status"], "error")
        self.assertEqual(run["snapshot"]["status"], "retained")
        self.assertTrue(run["snapshot"]["verified"])
        self.assertTrue(run["audit"]["present"])
        self.assertFalse(run["audit"]["valid"])
        self.assertTrue(run["audit"]["errors"])
        self.assertTrue(any("audit.json is invalid: schema_version" in error for error in run["errors"]))
        self.assertEqual(result["summary"]["audits_checked"], 1)
        self.assertEqual(result["summary"]["audits_valid"], 0)
        self.assertGreater(result["summary"]["audit_validation_errors"], 0)

    def test_verify_detects_fingerprint_mismatches_and_missing_state_report(self):
        project = self.make_project()
        self.monitor(project, NOW1)
        state = project / ".roundweft"
        state_path = state / "state.json"
        state_obj = load_json(state_path)
        state_obj["runs"][0]["snapshot"]["fingerprint"] = "0" * 64
        state_obj["last_audit"]["snapshot"]["fingerprint"] = "1" * 64
        state_path.write_text(
            json.dumps(state_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        run_path = state / "runs" / "0001" / "run.json"
        run_record = load_json(run_path)
        run_record["run_id"] = "9999"
        run_record["snapshot"]["fingerprint"] = "2" * 64
        run_path.write_text(
            json.dumps(run_record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (state / "report.html").unlink()

        result = verify_state(project, now=NOW1)
        self.assert_json_safe(result)
        self.assertFalse(result["ok"])
        run = result["runs"][0]
        self.assertEqual(run["status"], "error")
        self.assertEqual(run["snapshot"]["status"], "retained")
        self.assertTrue(run["snapshot"]["verified"])
        joined = " | ".join(result["errors"])
        self.assertIn("state.json snapshot fingerprint does not match the snapshot manifest", joined)
        self.assertIn("run.json run_id '9999' does not match", joined)
        self.assertIn("run.json snapshot fingerprint does not match the snapshot manifest", joined)
        self.assertIn("state.json last_audit.snapshot fingerprint does not match the snapshot manifest", joined)
        self.assertIn("state report is missing: report.html", joined)

    def test_verify_detects_missing_or_corrupt_state_artifacts(self):
        project = self.root / "verify-project"
        project.mkdir()

        missing = verify_state(project, now=NOW1)
        self.assert_json_safe(missing)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["runs"], [])
        self.assertEqual(missing["checked_at"], "2026-01-01T00:00:00+00:00")
        self.assertTrue(any("state directory does not exist" in error for error in missing["errors"]))

        empty = self.root / "empty-state"
        empty.mkdir()
        empty_result = verify_state(project, state_dir=empty, now=NOW1)
        self.assert_json_safe(empty_result)
        self.assertTrue(empty_result["ok"], empty_result["errors"])
        self.assertEqual(empty_result["runs"], [])
        self.assertFalse(empty_result["state"]["present"])
        self.assertTrue(any("state.json is missing" in warning for warning in empty_result["warnings"]))

        runs_only = self.root / "runs-only"
        (runs_only / "runs" / "0001").mkdir(parents=True)
        (runs_only / "runs" / "0001" / "note.txt").write_text("x\n", encoding="utf-8")
        runs_only_result = verify_state(project, state_dir=runs_only, now=NOW1)
        self.assert_json_safe(runs_only_result)
        self.assertFalse(runs_only_result["ok"])
        self.assertTrue(any("contains runs but no state.json" in error for error in runs_only_result["errors"]))

        bad_json = self.root / "bad-json"
        bad_json.mkdir()
        (bad_json / "state.json").write_text("{not json", encoding="utf-8")
        bad_json_result = verify_state(project, state_dir=bad_json, now=NOW1)
        self.assert_json_safe(bad_json_result)
        self.assertFalse(bad_json_result["ok"])
        self.assertTrue(any("not valid JSON" in error for error in bad_json_result["errors"]))

        bad_shape = self.root / "bad-shape"
        bad_shape.mkdir()
        (bad_shape / "state.json").write_text(
            json.dumps({"runs": [], "last_audit": None}), encoding="utf-8"
        )
        bad_shape_result = verify_state(project, state_dir=bad_shape, now=NOW1)
        self.assert_json_safe(bad_shape_result)
        self.assertFalse(bad_shape_result["ok"])
        self.assertTrue(any("runs must be a non-empty list" in error for error in bad_shape_result["errors"]))

        unsafe = self.root / "unsafe-state"
        unsafe.mkdir()
        (unsafe / "state.json").write_text(
            json.dumps(
                {
                    "runs": [
                        {
                            "run_id": "0001",
                            "run_dir": "../outside",
                            "status": "audited",
                            "generated_at": "2026-01-01T00:00:00+00:00",
                        }
                    ],
                    "latest_run": "0001",
                    "last_audit": {
                        "run_id": "0001",
                        "audit": "runs/0001/audit.json",
                        "snapshot": {"fingerprint": "0" * 64},
                    },
                }
            ),
            encoding="utf-8",
        )
        unsafe_result = verify_state(project, state_dir=unsafe, now=NOW1)
        self.assert_json_safe(unsafe_result)
        self.assertFalse(unsafe_result["ok"])
        self.assertFalse(unsafe_result["state"]["valid"])
        self.assertTrue(any("unsafe" in error for error in unsafe_result["errors"]))


# ---------------------------------------------------------------------------
# Orphan-object garbage collection


@unittest.skipUnless(HAS_GIT, "git is not available")
class GarbageCollectionTests(MonitorStorageCase):
    def test_gc_dry_run_then_apply_removes_only_orphan_objects(self):
        project = self.make_project()
        self.monitor(project, NOW1)
        state = project / ".roundweft"
        objects = state / "objects"
        # Keep an unmanaged snapshot too: it must protect its objects and be
        # skipped by the collector rather than treated as corruption.
        shutil.copytree(
            state / "runs" / "0001" / "snapshot",
            state / "runs" / "0002" / "snapshot",
        )
        digest, orphan_path = choose_free_orphan(state)
        shard = digest[:2]
        orphan = {"path": f"{shard}/{digest}", "digest": digest, "bytes": orphan_path.stat().st_size}
        # Entries that are not content-addressed objects must be left alone.
        (objects / "README.txt").write_bytes(b"not an object\n")
        stray_shard = "ff" if shard != "ff" else "ee"
        (objects / stray_shard).mkdir(exist_ok=True)
        (objects / stray_shard / "ghost.tmp").write_bytes(b"temporary\n")
        (objects / "misc").mkdir(exist_ok=True)
        (objects / "misc" / "note.txt").write_bytes(b"ignored\n")

        snapshot_before = file_tree(state / "runs" / "0001" / "snapshot")
        state_before = (state / "state.json").read_bytes()
        verify_before = verify_state(project, now=NOW1)
        self.assertTrue(verify_before["ok"], verify_before["errors"])
        self.assertEqual(verify_before["summary"]["unmanaged_runs"], 1)

        plan = collect_garbage(project)
        self.assert_json_safe(plan)
        self.assertTrue(plan["ok"], plan["errors"])
        self.assertTrue(plan["dry_run"])
        self.assertFalse(plan["applied"])
        self.assertFalse(plan["aborted"])
        self.assertEqual(plan["deleted"], [])
        self.assertEqual(plan["deleted_count"], 0)
        self.assertEqual(plan["freed_bytes"], 0)
        self.assertEqual(plan["orphans"], [orphan])
        self.assertEqual(plan["remaining_orphan_count"], 1)
        self.assertEqual(plan["reclaimable_bytes"], orphan["bytes"])
        self.assertEqual(plan["objects"]["scanned"], True)
        self.assertEqual(plan["objects"]["scanned_count"], 4)
        self.assertEqual(plan["objects"]["referenced_count"], 3)
        self.assertEqual(plan["objects"]["orphan_count"], 1)
        self.assertEqual(plan["objects"]["orphan_bytes"], orphan["bytes"])
        self.assertEqual(plan["objects"]["unexpected_count"], 3)
        self.assertEqual(plan["objects"]["missing_referenced_count"], 0)
        self.assertEqual(plan["snapshots"]["retained_run_ids"], ["0001", "0002"])
        self.assertEqual(plan["snapshots"]["managed_retained_run_ids"], ["0001"])
        self.assertEqual(plan["snapshots"]["unmanaged_retained_run_ids"], ["0002"])
        self.assertEqual(plan["snapshots"]["unmanaged_run_ids"], ["0002"])
        self.assertEqual(plan["snapshots"]["pruned_run_ids"], [])
        # Dry run changes nothing.
        self.assertTrue(orphan_path.is_file())
        self.assertTrue((objects / "README.txt").is_file())
        self.assertTrue((objects / stray_shard / "ghost.tmp").is_file())
        self.assertTrue((objects / "misc" / "note.txt").is_file())
        self.assertEqual(file_tree(state / "runs" / "0001" / "snapshot"), snapshot_before)
        self.assertEqual((state / "state.json").read_bytes(), state_before)
        self.assertTrue(verify_state(project, now=NOW1)["ok"])
        self.assertEqual(state_usage(project)["objects"]["orphan_count"], 1)

        applied = collect_garbage(project, apply=True)
        self.assert_json_safe(applied)
        self.assertTrue(applied["ok"], applied["errors"])
        self.assertTrue(applied["applied"])
        self.assertFalse(applied["dry_run"])
        self.assertFalse(applied["aborted"])
        self.assertEqual(applied["deleted"], [orphan])
        self.assertEqual(applied["deleted_count"], 1)
        self.assertEqual(applied["freed_bytes"], orphan["bytes"])
        self.assertEqual(applied["remaining_orphan_count"], 0)
        self.assertEqual(applied["removed_empty_shard_dirs"], [shard])
        self.assertEqual(applied["objects"]["orphan_count"], 1)
        self.assertEqual(applied["objects"]["scanned_count"], 4)
        self.assertEqual(applied["summary"]["orphan_objects"], 1)
        self.assertEqual(applied["summary"]["deleted_objects"], 1)
        self.assertEqual(applied["summary"]["freed_bytes"], orphan["bytes"])
        # Only the orphan vanished; snapshots, referenced objects and
        # non-object entries are untouched.
        self.assertFalse(orphan_path.exists())
        self.assertFalse((objects / shard).exists())
        self.assertTrue((objects / "README.txt").is_file())
        self.assertTrue((objects / stray_shard / "ghost.tmp").is_file())
        self.assertTrue((objects / "misc" / "note.txt").is_file())
        self.assertEqual(file_tree(state / "runs" / "0001" / "snapshot"), snapshot_before)
        self.assertEqual((state / "state.json").read_bytes(), state_before)
        verify_after = verify_state(project, now=NOW1)
        self.assertTrue(verify_after["ok"], verify_after["errors"])
        usage_after = state_usage(project)
        self.assert_json_safe(usage_after)
        self.assertEqual(usage_after["objects"]["count"], 3)
        self.assertEqual(usage_after["objects"]["referenced_count"], 3)
        self.assertEqual(usage_after["objects"]["orphan_count"], 0)
        self.assertEqual(usage_after["objects"]["unexpected_count"], 3)

    def test_gc_aborts_on_tampered_hardlinked_snapshot(self):
        project = self.make_project()
        self.monitor(project, NOW1)
        state = project / ".roundweft"
        digest, orphan_path = choose_free_orphan(state)
        manifest = load_json(state / "runs" / "0001" / "snapshot" / "pack.json")
        entry = next(item for item in manifest["files"] if item["path"] == "results.csv")
        object_path = state / "objects" / entry["sha256"][:2] / entry["sha256"]
        snapshot_file = state / "runs" / "0001" / "snapshot" / "files" / "results.csv"
        linked = os.path.samefile(snapshot_file, object_path)
        tampered = snapshot_file.read_bytes() + b"tampered in place\n"
        snapshot_file.write_bytes(tampered)
        if linked:
            self.assertEqual(object_path.read_bytes(), tampered)

        verified = verify_state(project, now=NOW1)
        self.assert_json_safe(verified)
        self.assertFalse(verified["ok"])
        run = verified["runs"][0]
        self.assertEqual(run["snapshot"]["status"], "corrupt")
        self.assertFalse(run["snapshot"]["verified"])
        self.assertTrue(any("snapshot verification failed" in error for error in run["errors"]))

        result = collect_garbage(project, apply=True)
        self.assert_json_safe(result)
        self.assertFalse(result["ok"])
        self.assertTrue(result["aborted"])
        self.assertFalse(result["applied"])
        self.assertFalse(result["objects"]["scanned"])
        self.assertIsNone(result["objects"]["orphan_count"])
        self.assertEqual(result["orphans"], [])
        self.assertEqual(result["deleted"], [])
        self.assertEqual(result["deleted_count"], 0)
        self.assertEqual(result["freed_bytes"], 0)
        self.assertTrue(any("failed verification" in error for error in result["errors"]))
        self.assertTrue(orphan_path.is_file())

    def test_gc_aborts_on_missing_manifest_invalid_state_or_missing_state(self):
        info = build_synthetic_state(
            self.root / "missing-manifest",
            runs=1,
            last_audit_run="0001",
            artifacts=False,
        )
        state = info["state"]
        digest, orphan_path = put_orphan(state, b"orphan while history is broken\n")
        (state / "runs" / "0001" / "snapshot" / "pack.json").unlink()
        result = collect_garbage(info["project"], apply=True)
        self.assert_json_safe(result)
        self.assertFalse(result["ok"])
        self.assertTrue(result["aborted"])
        self.assertFalse(result["applied"])
        self.assertEqual(result["deleted"], [])
        self.assertIsNone(result["objects"]["orphan_count"])
        self.assertTrue(
            any("missing or unreadable" in error or "manifest" in error for error in result["errors"])
        )
        self.assertTrue(orphan_path.is_file())

        # Invalid state.json.
        bad_project = self.root / "bad-state-project"
        bad_project.mkdir()
        bad_state = bad_project / ".roundweft"
        bad_state.mkdir()
        _bad_digest, bad_orphan = put_orphan(bad_state, b"left alone\n")
        (bad_state / "state.json").write_text("{not json", encoding="utf-8")
        bad_result = collect_garbage(bad_project, apply=True)
        self.assert_json_safe(bad_result)
        self.assertFalse(bad_result["ok"])
        self.assertTrue(bad_result["aborted"])
        self.assertEqual(bad_result["deleted"], [])
        self.assertTrue(any("not valid JSON" in error for error in bad_result["errors"]))
        self.assertTrue(bad_orphan.is_file())

        # No state directory at all.
        empty_project = self.root / "no-state-project"
        empty_project.mkdir()
        missing_result = collect_garbage(empty_project, apply=True)
        self.assert_json_safe(missing_result)
        self.assertFalse(missing_result["ok"])
        self.assertTrue(missing_result["aborted"])
        self.assertEqual(missing_result["deleted"], [])
        self.assertTrue(any("state directory does not exist" in error for error in missing_result["errors"]))
        self.assertFalse((empty_project / ".roundweft").exists())

        # Runs present without state.json.
        runs_project = self.root / "runs-without-state"
        runs_project.mkdir()
        (runs_project / ".roundweft" / "runs" / "0001").mkdir(parents=True)
        runs_result = collect_garbage(runs_project, apply=True)
        self.assert_json_safe(runs_result)
        self.assertFalse(runs_result["ok"])
        self.assertTrue(runs_result["aborted"])
        self.assertTrue(any("contains runs but no state.json" in error for error in runs_result["errors"]))

        # The orphan from the first scenario is still in place.
        self.assertTrue(orphan_path.is_file())


# ---------------------------------------------------------------------------
# Snapshot retention pruning


class PruneSnapshotsTests(StorageTestCase):
    def test_prune_default_plan_protects_last_n_latest_and_last_audit(self):
        info = build_synthetic_state(self.root)
        project = info["project"]
        state = info["state"]
        manifests = info["manifests"]
        state_before = (state / "state.json").read_bytes()
        files_before = file_tree(state)

        plan = prune_snapshots(project, keep_last=2, now=PRUNE_NOW)
        self.assert_json_safe(plan)
        self.assertTrue(plan["ok"], plan["errors"])
        self.assertEqual(plan["errors"], [])
        self.assertFalse(plan["applied"])
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["now"], "2026-01-05T00:00:00+00:00")
        self.assertEqual(plan["keep_last"], 2)
        self.assertEqual(plan["policy"]["delete"], ["snapshot/files"])
        self.assertIn("snapshot/pack.json", plan["policy"]["keep_metadata"])
        self.assertIn("audit.json", plan["policy"]["keep_metadata"])
        self.assertIn("report.html", plan["policy"]["keep_metadata"])
        self.assertIn("run.json", plan["policy"]["keep_metadata"])
        self.assertEqual(plan["protected_run_ids"], ["0004", "0005", "0006"])
        self.assertEqual(plan["protected_reasons"]["0004"], ["last_audit"])
        self.assertEqual(plan["protected_reasons"]["0005"], ["last_n"])
        self.assertEqual(plan["protected_reasons"]["0006"], ["last_n", "latest_run"])
        self.assertEqual(plan["candidate_run_ids"], ["0001", "0002", "0003"])
        self.assertEqual(plan["newly_pruned_run_ids"], ["0001", "0002", "0003"])
        self.assertEqual(plan["pruned_run_ids"], ["0001", "0002", "0003"])
        self.assertEqual(plan["already_pruned_run_ids"], [])
        self.assertEqual(plan["retained_run_ids"], ["0004", "0005", "0006"])
        self.assertEqual(plan["unmanaged_run_ids"], [])
        expected_linked = sum(m["dedup"]["files_linked"] for m in manifests.values())
        self.assertEqual(plan["freed_bytes"], 42)
        self.assertEqual(plan["freed_bytes_logical"], 42)
        self.assertEqual(plan["summary"]["freed_bytes"], 42)
        self.assertEqual(plan["summary"]["candidate"], 3)
        self.assertEqual(plan["summary"]["pruned"], 3)
        self.assertEqual(plan["summary"]["protected"], 3)
        self.assertEqual(plan["gc_recommended"], expected_linked > 0)
        self.assertEqual(plan["freed_bytes_physical_estimate"], 0 if expected_linked else 42)
        self.assertIn("logical", plan["note"])
        self.assertIn("collect_garbage", plan["note"])
        runs = {run["run_id"]: run for run in plan["runs"]}
        for run_id in ("0001", "0002", "0003"):
            self.assertEqual(runs[run_id]["action"], "prune")
            self.assertEqual(runs[run_id]["file_count"], 2)
            self.assertEqual(runs[run_id]["logical_bytes"], 14)
            self.assertEqual(runs[run_id]["freed_bytes"], 14)
            self.assertFalse(runs[run_id]["snapshot_files_removed"])
            self.assertEqual(runs[run_id]["protected_reasons"], [])
        for run_id in ("0004", "0005", "0006"):
            self.assertEqual(runs[run_id]["action"], "keep")
            self.assertEqual(runs[run_id]["freed_bytes"], 0)
            self.assertTrue(runs[run_id]["protected_reasons"])
        record = plan["record"]
        self.assertEqual(record["retention_version"], "0.1")
        self.assertEqual(record["updated_at"], "2026-01-05T00:00:00+00:00")
        self.assertEqual(record["policy"]["keep_last"], 2)
        self.assertEqual(record["pruned_run_ids"], ["0001", "0002", "0003"])
        self.assertEqual([item["run_id"] for item in record["pruned_runs"]], ["0001", "0002", "0003"])
        self.assertEqual(record["freed_bytes_total"], 42)
        self.assertEqual(record["retained_run_ids"], ["0004", "0005", "0006"])
        self.assertEqual(record["protected_run_ids"], ["0004", "0005", "0006"])

        # A dry run deletes nothing and does not write retention.json.
        self.assertEqual(file_tree(state), files_before)
        self.assertEqual((state / "state.json").read_bytes(), state_before)
        self.assertFalse((state / "retention.json").exists())

        # Default keep_last=3 protects runs 4-6 as well (all last three).
        default_plan = prune_snapshots(project, now=PRUNE_NOW)
        self.assertEqual(default_plan["keep_last"], DEFAULT_KEEP_LAST)
        self.assertEqual(default_plan["protected_run_ids"], ["0004", "0005", "0006"])
        self.assertEqual(default_plan["candidate_run_ids"], ["0001", "0002", "0003"])

        # keep_last=0 still protects the latest run and the last audit run.
        zero = prune_snapshots(project, keep_last=0, now=PRUNE_NOW)
        self.assertEqual(zero["protected_run_ids"], ["0004", "0006"])
        self.assertEqual(zero["protected_reasons"]["0004"], ["last_audit"])
        self.assertEqual(zero["protected_reasons"]["0006"], ["latest_run"])
        self.assertEqual(zero["candidate_run_ids"], ["0001", "0002", "0003", "0005"])

        for invalid in (-1, True, "3", 1.5):
            with self.assertRaises(StorageError):
                prune_snapshots(project, keep_last=invalid)
        with self.assertRaises(StorageError):
            prune_snapshots(project, apply="yes")
        with self.assertRaises(StorageError):
            prune_snapshots(project, state_dir=project)

    def test_prune_apply_removes_only_snapshot_files_and_records_retention(self):
        info = build_synthetic_state(self.root)
        project = info["project"]
        state = info["state"]
        manifests = info["manifests"]
        state_bytes = (state / "state.json").read_bytes()
        artifacts = {}
        for run_id in info["run_ids"]:
            run_dir = state / "runs" / run_id
            artifacts[run_id] = {
                name: (run_dir / name).read_bytes()
                for name in ("draft.json", "audit.json", "evidence.json", "values.json", "report.html", "run.json")
            }
            artifacts[run_id]["task/TASK.md"] = (run_dir / "task" / "TASK.md").read_bytes()

        applied = prune_snapshots(project, keep_last=2, apply=True, now=PRUNE_NOW)
        self.assert_json_safe(applied)
        self.assertTrue(applied["ok"], applied["errors"])
        self.assertEqual(applied["errors"], [])
        self.assertTrue(applied["applied"])
        self.assertFalse(applied["dry_run"])
        self.assertEqual(applied["newly_pruned_run_ids"], ["0001", "0002", "0003"])
        self.assertEqual(applied["already_pruned_run_ids"], [])
        self.assertEqual(applied["candidate_run_ids"], ["0001", "0002", "0003"])
        self.assertEqual(applied["retained_run_ids"], ["0004", "0005", "0006"])
        self.assertEqual(applied["freed_bytes"], 42)
        expected_linked = sum(m["dedup"]["files_linked"] for m in manifests.values())
        self.assertEqual(applied["freed_bytes_physical_estimate"], 0 if expected_linked else 42)
        self.assertEqual(applied["gc_recommended"], expected_linked > 0)

        retention_path = state / "retention.json"
        self.assertTrue(retention_path.is_file())
        record = load_json(retention_path)
        self.assertEqual(record, applied["record"])
        self.assertEqual(record["updated_at"], "2026-01-05T00:00:00+00:00")
        self.assertEqual(record["policy"]["keep_last"], 2)
        self.assertEqual(record["pruned_run_ids"], ["0001", "0002", "0003"])
        self.assertEqual(record["retained_run_ids"], ["0004", "0005", "0006"])
        self.assertEqual(record["protected_run_ids"], ["0004", "0005", "0006"])
        self.assertEqual(record["freed_bytes_total"], 42)
        self.assertEqual([item["run_id"] for item in record["pruned_runs"]], ["0001", "0002", "0003"])
        for item in record["pruned_runs"]:
            self.assertEqual(item["pruned_at"], "2026-01-05T00:00:00+00:00")
            self.assertIs(item["snapshot_files_removed"], True)
            self.assertEqual(item["file_count"], 2)
            self.assertEqual(item["freed_bytes"], 14)
        self.assertEqual((state / "state.json").read_bytes(), state_bytes)

        for run_id in ("0001", "0002", "0003"):
            run_dir = state / "runs" / run_id
            self.assertFalse((run_dir / "snapshot" / "files").exists())
            self.assertTrue((run_dir / "snapshot" / "pack.json").is_file())
            # Conclusions and metadata are preserved byte-for-byte.
            for name, content in artifacts[run_id].items():
                self.assertEqual((run_dir / name).read_bytes(), content, f"{run_id}/{name}")
        for run_id in ("0004", "0005", "0006"):
            run_dir = state / "runs" / run_id
            self.assertTrue((run_dir / "snapshot" / "files").is_dir())
            pack = load_json(run_dir / "snapshot" / "pack.json")
            for entry in pack["files"]:
                self.assertTrue((run_dir / "snapshot" / "files" / entry["path"]).is_file())
            for name, content in artifacts[run_id].items():
                self.assertEqual((run_dir / name).read_bytes(), content, f"{run_id}/{name}")

        # A second apply is idempotent: nothing new is removed, the existing
        # records keep their original pruned_at, and the policy timestamp moves.
        second = prune_snapshots(project, keep_last=2, apply=True, now=PRUNE_NOW2)
        self.assert_json_safe(second)
        self.assertTrue(second["ok"], second["errors"])
        self.assertTrue(second["applied"])
        self.assertEqual(second["newly_pruned_run_ids"], [])
        self.assertEqual(second["candidate_run_ids"], [])
        self.assertEqual(second["already_pruned_run_ids"], ["0001", "0002", "0003"])
        self.assertEqual(second["freed_bytes"], 0)
        self.assertEqual(second["summary"]["pruned"], 0)
        second_record = load_json(retention_path)
        self.assertEqual(second_record, second["record"])
        self.assertEqual(second_record["updated_at"], "2026-01-06T00:00:00+00:00")
        self.assertEqual(second_record["pruned_run_ids"], ["0001", "0002", "0003"])
        self.assertEqual(second_record["freed_bytes_total"], 42)
        self.assertEqual(
            [item["pruned_at"] for item in second_record["pruned_runs"]],
            ["2026-01-05T00:00:00+00:00"] * 3,
        )

    def test_prune_handles_already_pruned_and_missing_manifests_gracefully(self):
        info = build_synthetic_state(
            self.root,
            runs=6,
            last_audit_run="0005",
            latest_run="0006",
        )
        project = info["project"]
        state = info["state"]
        # Run 0001 has files but no manifest; run 0002 has a manifest (and
        # audit metadata) but its snapshot files are already gone, unrecorded.
        (state / "runs" / "0001" / "snapshot" / "pack.json").unlink()
        shutil.rmtree(state / "runs" / "0002" / "snapshot" / "files")
        run1_files = file_tree(state / "runs" / "0001" / "snapshot" / "files")

        first = prune_snapshots(project, keep_last=1, apply=True, now=PRUNE_NOW)
        self.assert_json_safe(first)
        self.assertTrue(first["ok"], first["errors"])
        self.assertEqual(first["errors"], [])
        self.assertEqual(first["protected_run_ids"], ["0005", "0006"])
        self.assertEqual(first["candidate_run_ids"], ["0003", "0004"])
        self.assertEqual(first["newly_pruned_run_ids"], ["0003", "0004"])
        self.assertEqual(first["already_pruned_run_ids"], [])
        self.assertEqual(first["retained_run_ids"], ["0005", "0006"])
        self.assertEqual(first["freed_bytes"], 28)
        self.assertTrue(first["warnings"])
        joined = " | ".join(first["warnings"])
        self.assertIn("run 0001", joined)
        self.assertIn("manifest", joined)
        self.assertIn("run 0002", joined)
        self.assertIn("not recorded as pruned", joined)
        runs = {run["run_id"]: run for run in first["runs"]}
        self.assertEqual(runs["0001"]["action"], "skip")
        self.assertEqual(runs["0001"]["snapshot_status"], "manifest_missing")
        self.assertEqual(runs["0002"]["action"], "skip")
        self.assertEqual(runs["0002"]["snapshot_status"], "files_missing")
        self.assertEqual(runs["0003"]["action"], "pruned")
        self.assertEqual(runs["0004"]["action"], "pruned")

        record = load_json(state / "retention.json")
        self.assertEqual(record, first["record"])
        self.assertEqual(record["pruned_run_ids"], ["0003", "0004"])
        self.assertEqual(record["freed_bytes_total"], 28)
        # A skip never deletes files or silently records them as pruned.
        self.assertEqual(file_tree(state / "runs" / "0001" / "snapshot" / "files"), run1_files)
        self.assertFalse((state / "runs" / "0001" / "snapshot" / "pack.json").exists())
        self.assertFalse((state / "runs" / "0002" / "snapshot" / "files").exists())
        self.assertTrue((state / "runs" / "0002" / "snapshot" / "pack.json").is_file())
        self.assertFalse((state / "runs" / "0003" / "snapshot" / "files").exists())
        self.assertFalse((state / "runs" / "0004" / "snapshot" / "files").exists())

        second = prune_snapshots(project, keep_last=1, apply=True, now=PRUNE_NOW2)
        self.assert_json_safe(second)
        self.assertTrue(second["ok"], second["errors"])
        self.assertEqual(second["candidate_run_ids"], [])
        self.assertEqual(second["newly_pruned_run_ids"], [])
        self.assertEqual(second["already_pruned_run_ids"], ["0003", "0004"])
        self.assertEqual(second["freed_bytes"], 0)
        self.assertEqual(second["retained_run_ids"], ["0005", "0006"])
        self.assertEqual(load_json(state / "retention.json")["updated_at"], "2026-01-06T00:00:00+00:00")

    def test_prune_refuses_unsafe_or_mismatched_run_directories(self):
        # (a) A state entry claiming another run's directory must not delete it.
        info = build_synthetic_state(
            self.root / "mismatch",
            runs=2,
            last_audit_run="0002",
            latest_run="0002",
            artifacts=False,
        )
        project = info["project"]
        state = info["state"]
        state_path = state / "state.json"
        state_obj = load_json(state_path)
        state_obj["runs"][0]["run_dir"] = "runs/0002"
        state_path.write_text(
            json.dumps(state_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        run2_files = file_tree(state / "runs" / "0002" / "snapshot" / "files")
        result = prune_snapshots(project, keep_last=0, apply=True, now=PRUNE_NOW)
        self.assert_json_safe(result)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["candidate_run_ids"], ["0001"])
        self.assertEqual(result["newly_pruned_run_ids"], [])
        self.assertEqual(result["freed_bytes"], 0)
        self.assertEqual(file_tree(state / "runs" / "0002" / "snapshot" / "files"), run2_files)
        report = next(run for run in result["runs"] if run["run_id"] == "0001")
        self.assertEqual(report["action"], "skip")
        self.assertTrue(any("refusing to delete" in warning for warning in report["warnings"]))

        # (b) A state.json path traversal is rejected before any deletion or
        # object scan; the sentinel outside the state directory survives.
        unsafe_project = self.root / "unsafe-project"
        unsafe_project.mkdir()
        unsafe_state = unsafe_project / ".roundweft"
        (unsafe_state / "runs").mkdir(parents=True)
        outside = unsafe_project / "escape-run"
        (outside / "snapshot" / "files").mkdir(parents=True)
        sentinel = outside / "snapshot" / "files" / "sentinel.txt"
        sentinel.write_text("keep me\n", encoding="utf-8")
        (unsafe_state / "state.json").write_text(
            json.dumps(
                {
                    "runs": [
                        {
                            "run_id": "0001",
                            "run_dir": "../escape-run",
                            "status": "audited",
                            "generated_at": "2026-01-01T00:00:00+00:00",
                        }
                    ],
                    "latest_run": "0001",
                    "last_audit": {
                        "run_id": "0001",
                        "audit": "runs/0001/audit.json",
                        "snapshot": {"fingerprint": "0" * 64},
                    },
                }
            ),
            encoding="utf-8",
        )
        blocked = prune_snapshots(unsafe_project, keep_last=0, apply=True, now=PRUNE_NOW)
        self.assert_json_safe(blocked)
        self.assertFalse(blocked["ok"])
        self.assertFalse(blocked["applied"])
        self.assertTrue(any("unsafe" in error for error in blocked["errors"]))
        self.assertTrue(sentinel.is_file())
        self.assertFalse((unsafe_state / "retention.json").exists())

        collected = collect_garbage(unsafe_project, apply=True)
        self.assert_json_safe(collected)
        self.assertFalse(collected["ok"])
        self.assertTrue(collected["aborted"])
        self.assertTrue(sentinel.is_file())
        self.assertTrue(any("unsafe" in error for error in collected["errors"]))

        usage = state_usage(unsafe_project)
        self.assert_json_safe(usage)
        self.assertFalse(usage["ok"])
        self.assertTrue(any("unsafe" in error for error in usage["errors"]))


# ---------------------------------------------------------------------------
# End-to-end lifecycle with the real monitor


@unittest.skipUnless(HAS_GIT, "git is not available")
class StorageLifecycleIntegrationTests(MonitorStorageCase):
    def test_monitor_lifecycle_prune_gc_verify_and_reuse(self):
        project = self.make_project()
        first = self.monitor(project, NOW1)
        second = self.monitor(project, NOW2)
        self.assertEqual((first["run_id"], first["status"], first["exit_code"]), ("0001", "audited", 0))
        self.assertEqual((second["run_id"], second["status"], second["exit_code"]), ("0002", "reused", 0))
        self.assertEqual(self.runner_calls(), 1)
        state = project / ".roundweft"

        old_data = (project / "results.csv").read_bytes()
        old_digest = sha256(old_data)
        write(project / "results.csv", "metric,value\nestimate,0.81\n")
        new_data = (project / "results.csv").read_bytes()
        new_digest = sha256(new_data)
        self.assertNotEqual(old_digest, new_digest)
        third = self.monitor(project, NOW3)
        fourth = self.monitor(project, NOW4)
        self.assertEqual((third["run_id"], third["status"], third["exit_code"]), ("0003", "audited", 0))
        self.assertEqual((fourth["run_id"], fourth["status"], fourth["exit_code"]), ("0004", "reused", 0))
        self.assertEqual(self.runner_calls(), 2)
        state_obj = load_json(state / "state.json")
        self.assertEqual(state_obj["latest_run"], "0004")
        self.assertEqual(state_obj["last_audit"]["run_id"], "0003")
        manifests = {
            run_id: load_json(state / "runs" / run_id / "snapshot" / "pack.json")
            for run_id in ("0001", "0002", "0003", "0004")
        }
        expected_linked = sum(m["dedup"]["files_linked"] for m in manifests.values())
        expected_copied = sum(m["dedup"]["files_copied"] for m in manifests.values())

        # Clean history verifies and measures as expected.
        verify_initial = verify_state(project, now=PRUNE_NOW)
        self.assert_json_safe(verify_initial)
        self.assertTrue(verify_initial["ok"], verify_initial["errors"])
        self.assertEqual(verify_initial["errors"], [])
        self.assertEqual(verify_initial["warnings"], [])
        self.assertEqual(verify_initial["summary"]["snapshots_retained"], 4)
        self.assertEqual(verify_initial["summary"]["snapshots_pruned_metadata_only"], 0)
        self.assertEqual(verify_initial["summary"]["audits_checked"], 4)
        self.assertEqual(verify_initial["summary"]["audits_valid"], 4)
        self.assertEqual(verify_initial["summary"]["artifacts_missing"], 0)
        self.assertEqual(verify_initial["summary"]["audits_missing"], 0)
        self.assertGreater(verify_initial["summary"]["evidence_paths_checked"], 0)
        self.assertEqual(verify_initial["state"]["last_audit_run"], "0003")

        usage_initial = state_usage(project)
        self.assert_json_safe(usage_initial)
        self.assertTrue(usage_initial["ok"], usage_initial["errors"])
        self.assertEqual(usage_initial["summary"]["runs"], 4)
        self.assertEqual(usage_initial["summary"]["snapshots_retained"], 4)
        self.assertEqual(usage_initial["summary"]["snapshots_pruned"], 0)
        self.assertEqual(usage_initial["dedup"]["manifests"], 4)
        self.assertEqual(usage_initial["dedup"]["snapshots_without_dedup"], 0)
        self.assertEqual(usage_initial["dedup"]["files_linked_total"], expected_linked)
        self.assertEqual(usage_initial["dedup"]["files_copied_total"], expected_copied)
        self.assertEqual(usage_initial["dedup"]["fallback"], expected_copied > 0)
        self.assertEqual(usage_initial["objects"]["count"], 4)
        self.assertEqual(usage_initial["objects"]["referenced_count"], 4)
        self.assertEqual(usage_initial["objects"]["orphan_count"], 0)
        self.assertEqual(usage_initial["summary"]["unique_disk_bytes"], unique_inode_bytes(state))
        self.assertEqual(usage_initial["retention"]["protected_run_ids"], ["0002", "0003", "0004"])
        self.assertEqual(usage_initial["retention"]["next_prune_run_ids"], ["0001"])
        self.assertEqual(usage_initial["retention"]["next_prune_logical_bytes"], manifests["0001"]["total_bytes"])
        self.assertEqual(usage_initial["hardlink"]["scope"], "state")
        self.assertTrue(usage_initial["hardlink"]["state_dir_tested"])
        self.assertTrue(usage_initial["hardlink"]["cleanup_ok"])
        self.assertTrue(usage_initial["estimated_additional"]["derivable"])
        self.assertEqual(usage_initial["estimated_additional"]["basis_run_id"], "0004")
        self.assertEqual(
            usage_initial["estimated_additional"]["mode"],
            "hardlink-dedup" if usage_initial["hardlink"]["supported"] and not expected_copied else "copy-fallback",
        )

        # Plan the retention policy (dry run): keep run 4 (last 1 + latest) and
        # run 3 (last audit), prune old runs 1 and 2.
        state_bytes = (state / "state.json").read_bytes()
        plan = prune_snapshots(project, keep_last=1, now=PRUNE_NOW)
        self.assert_json_safe(plan)
        self.assertTrue(plan["ok"], plan["errors"])
        self.assertFalse(plan["applied"])
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["protected_run_ids"], ["0003", "0004"])
        self.assertEqual(plan["protected_reasons"]["0003"], ["last_audit"])
        self.assertEqual(plan["protected_reasons"]["0004"], ["last_n", "latest_run"])
        self.assertEqual(plan["candidate_run_ids"], ["0001", "0002"])
        self.assertEqual(plan["newly_pruned_run_ids"], ["0001", "0002"])
        self.assertEqual(plan["retained_run_ids"], ["0003", "0004"])
        expected_pruned_bytes = manifests["0001"]["total_bytes"] + manifests["0002"]["total_bytes"]
        self.assertEqual(plan["freed_bytes"], expected_pruned_bytes)
        self.assertFalse((state / "retention.json").exists())
        for run_id in ("0001", "0002", "0003", "0004"):
            self.assertTrue((state / "runs" / run_id / "snapshot" / "files").is_dir())

        applied = prune_snapshots(project, keep_last=1, apply=True, now=PRUNE_NOW)
        self.assert_json_safe(applied)
        self.assertTrue(applied["ok"], applied["errors"])
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["newly_pruned_run_ids"], ["0001", "0002"])
        self.assertEqual(applied["freed_bytes"], expected_pruned_bytes)
        self.assertEqual((state / "state.json").read_bytes(), state_bytes)
        self.assertTrue((state / "retention.json").is_file())
        for run_id in ("0001", "0002"):
            run_dir = state / "runs" / run_id
            self.assertFalse((run_dir / "snapshot" / "files").exists())
            self.assertTrue((run_dir / "snapshot" / "pack.json").is_file())
            for name in ("draft.json", "audit.json", "evidence.json", "values.json", "report.html", "run.json"):
                self.assertTrue((run_dir / name).is_file(), f"{run_id}/{name}")
        for run_id in ("0003", "0004"):
            self.assertTrue((state / "runs" / run_id / "snapshot" / "files").is_dir())

        # Pruned snapshots verify as metadata-only, not corruption, and their
        # audits and evidence paths are still checked against pack.json.
        verify_pruned = verify_state(project, now=PRUNE_NOW)
        self.assert_json_safe(verify_pruned)
        self.assertTrue(verify_pruned["ok"], verify_pruned["errors"])
        self.assertEqual(verify_pruned["errors"], [])
        self.assertEqual(verify_pruned["warnings"], [])
        self.assertEqual(verify_pruned["summary"]["snapshots_retained"], 2)
        self.assertEqual(verify_pruned["summary"]["snapshots_pruned_metadata_only"], 2)
        self.assertEqual(verify_pruned["summary"]["snapshots_corrupt"], 0)
        self.assertEqual(verify_pruned["summary"]["audits_checked"], 4)
        self.assertEqual(verify_pruned["summary"]["audits_valid"], 4)
        self.assertEqual(verify_pruned["summary"]["artifacts_missing"], 0)
        self.assertEqual(verify_pruned["summary"]["missing_evidence_paths"], 0)
        self.assertEqual(
            verify_pruned["summary"]["evidence_paths_checked"],
            verify_initial["summary"]["evidence_paths_checked"],
        )
        verified_runs = {run["run_id"]: run for run in verify_pruned["runs"]}
        for run_id in ("0001", "0002"):
            run = verified_runs[run_id]
            self.assertEqual(run["status"], "pruned_metadata_only")
            self.assertEqual(run["snapshot"]["status"], "pruned_metadata_only")
            self.assertTrue(run["snapshot"]["metadata_only"])
            self.assertFalse(run["snapshot"]["verified"])
            self.assertEqual(run["snapshot"]["errors"], [])
            self.assertEqual(run["errors"], [])
            self.assertTrue(run["audit"]["valid"])
            self.assertEqual(run["audit"]["missing_references"], [])
            self.assertGreater(run["audit"]["references_checked"], 0)
            self.assertEqual(run["artifacts"]["missing"], [])
            self.assertIn("removed by the retention policy", run["snapshot"]["note"])
        for run_id in ("0003", "0004"):
            self.assertEqual(verified_runs[run_id]["status"], "verified")
            self.assertTrue(verified_runs[run_id]["snapshot"]["verified"])

        # Usage now sees the orphaned old object and the pruned policy record.
        usage_pruned = state_usage(project)
        self.assert_json_safe(usage_pruned)
        self.assertTrue(usage_pruned["ok"], usage_pruned["errors"])
        self.assertEqual(usage_pruned["summary"]["runs"], 4)
        self.assertEqual(usage_pruned["snapshots"]["retained"], 2)
        self.assertEqual(usage_pruned["snapshots"]["pruned"], 2)
        self.assertEqual(usage_pruned["snapshots"]["pruned_logical_bytes"], expected_pruned_bytes)
        self.assertEqual(usage_pruned["summary"]["objects"], 4)
        self.assertEqual(usage_pruned["objects"]["referenced_count"], 3)
        self.assertEqual(usage_pruned["objects"]["orphan_count"], 1)
        self.assertEqual(usage_pruned["objects"]["orphan_bytes"], len(old_data))
        self.assertTrue(usage_pruned["objects"]["referenced_complete"])
        self.assertEqual(usage_pruned["dedup"]["manifests"], 4)
        self.assertEqual(usage_pruned["dedup"]["pruned_manifests"], 2)
        self.assertEqual(usage_pruned["dedup"]["retained_manifests"], 2)
        retention = usage_pruned["retention"]
        self.assertTrue(retention["present"])
        self.assertEqual(retention["policy_source"], "recorded")
        self.assertEqual(retention["keep_last"], 1)
        self.assertEqual(retention["pruned_run_ids"], ["0001", "0002"])
        self.assertEqual(retention["retained_run_ids"], ["0003", "0004"])
        self.assertEqual(retention["next_prune_run_ids"], [])
        self.assertEqual(usage_pruned["summary"]["unique_disk_bytes"], unique_inode_bytes(state))

        old_object = state / "objects" / old_digest[:2] / old_digest
        new_object = state / "objects" / new_digest[:2] / new_digest
        self.assertTrue(old_object.is_file())
        self.assertTrue(new_object.is_file())
        snapshot_before = file_tree(state / "runs" / "0003" / "snapshot")

        gc_plan = collect_garbage(project)
        self.assert_json_safe(gc_plan)
        self.assertTrue(gc_plan["ok"], gc_plan["errors"])
        self.assertTrue(gc_plan["dry_run"])
        self.assertFalse(gc_plan["applied"])
        self.assertEqual(gc_plan["orphans"], [{"path": f"{old_digest[:2]}/{old_digest}", "digest": old_digest, "bytes": len(old_data)}])
        self.assertEqual(gc_plan["objects"]["referenced_count"], 3)
        self.assertEqual(gc_plan["objects"]["orphan_count"], 1)
        self.assertEqual(gc_plan["objects"]["orphan_bytes"], len(old_data))
        self.assertEqual(gc_plan["snapshots"]["retained_run_ids"], ["0003", "0004"])
        self.assertEqual(gc_plan["snapshots"]["pruned_run_ids"], ["0001", "0002"])
        self.assertEqual(gc_plan["snapshots"]["unmanaged_run_ids"], [])
        self.assertTrue(old_object.is_file())
        self.assertTrue(verify_state(project, now=PRUNE_NOW)["ok"])

        gc_applied = collect_garbage(project, apply=True)
        self.assert_json_safe(gc_applied)
        self.assertTrue(gc_applied["ok"], gc_applied["errors"])
        self.assertTrue(gc_applied["applied"])
        self.assertEqual(gc_applied["deleted"], [{"path": f"{old_digest[:2]}/{old_digest}", "digest": old_digest, "bytes": len(old_data)}])
        self.assertEqual(gc_applied["deleted_count"], 1)
        self.assertEqual(gc_applied["freed_bytes"], len(old_data))
        self.assertEqual(gc_applied["remaining_orphan_count"], 0)
        self.assertFalse(old_object.exists())
        self.assertTrue(new_object.is_file())
        self.assertEqual(file_tree(state / "runs" / "0003" / "snapshot"), snapshot_before)
        verify_after_gc = verify_state(project, now=PRUNE_NOW)
        self.assertTrue(verify_after_gc["ok"], verify_after_gc["errors"])
        self.assertEqual(verify_after_gc["summary"]["snapshots_retained"], 2)

        # The monitor still reuses the last audit and produces a new run after
        # pruning and garbage collection; pruned runs are never treated as
        # missing baseline snapshots.
        fifth = self.monitor(project, "2026-01-05T00:00:00Z")
        self.assertEqual((fifth["run_id"], fifth["status"], fifth["exit_code"]), ("0005", "reused", 0))
        self.assertEqual(self.runner_calls(), 2)
        state_after = load_json(state / "state.json")
        self.assertEqual(state_after["latest_run"], "0005")
        self.assertEqual(state_after["last_audit"]["run_id"], "0003")
        self.assertEqual(len(state_after["runs"]), 5)
        for run_id in ("0001", "0002"):
            self.assertTrue((state / "runs" / run_id / "snapshot" / "pack.json").is_file())
            self.assertTrue((state / "runs" / run_id / "audit.json").is_file())
            self.assertTrue((state / "runs" / run_id / "report.html").is_file())

        verify_final = verify_state(project, now=PRUNE_NOW2)
        self.assert_json_safe(verify_final)
        self.assertTrue(verify_final["ok"], verify_final["errors"])
        self.assertEqual(verify_final["errors"], [])
        self.assertEqual(verify_final["warnings"], [])
        self.assertEqual(verify_final["summary"]["runs"], 5)
        self.assertEqual(verify_final["summary"]["managed_runs"], 5)
        self.assertEqual(verify_final["summary"]["snapshots_retained"], 3)
        self.assertEqual(verify_final["summary"]["snapshots_pruned_metadata_only"], 2)
        self.assertEqual(verify_final["summary"]["audits_checked"], 5)
        self.assertEqual(verify_final["summary"]["audits_valid"], 5)
        self.assertEqual(verify_final["summary"]["artifacts_missing"], 0)
        final_runs = {run["run_id"]: run for run in verify_final["runs"]}
        for run_id in ("0001", "0002"):
            self.assertEqual(final_runs[run_id]["status"], "pruned_metadata_only")
        for run_id in ("0003", "0004", "0005"):
            self.assertEqual(final_runs[run_id]["status"], "verified")
            self.assertTrue(final_runs[run_id]["snapshot"]["verified"])
        self.assertEqual(verify_final, verify_state(project, now=PRUNE_NOW2))

        usage_final = state_usage(project)
        self.assert_json_safe(usage_final)
        self.assertEqual(usage_final, state_usage(project))
        self.assertEqual(usage_final["summary"]["runs"], 5)
        self.assertEqual(usage_final["snapshots"]["retained"], 3)
        self.assertEqual(usage_final["snapshots"]["pruned"], 2)
        self.assertEqual(usage_final["objects"]["count"], 3)
        self.assertEqual(usage_final["objects"]["referenced_count"], 3)
        self.assertEqual(usage_final["objects"]["orphan_count"], 0)
        self.assertEqual(usage_final["summary"]["orphan_objects"], 0)
        self.assertEqual(usage_final["retention"]["pruned_run_ids"], ["0001", "0002"])
        self.assertEqual(usage_final["retention"]["retained_run_ids"], ["0003", "0004", "0005"])
        self.assertEqual(usage_final["retention"]["next_prune_run_ids"], ["0004"])
        self.assertEqual(
            usage_final["retention"]["next_prune_logical_bytes"],
            manifests["0004"]["total_bytes"],
        )
        self.assertEqual(usage_final["summary"]["unique_disk_bytes"], unique_inode_bytes(state))


if __name__ == "__main__":
    unittest.main()
