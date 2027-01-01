"""Local baseline and Git working-state tests for Basic mode (v0.0.12)."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roundweft import basic_workspace
from roundweft.basic_mode import BasicModeError, run_basic
from roundweft.basic_workspace import (
    BASELINE_SNAPSHOT_VERSION,
    MAX_HASH_BYTES,
    MAX_SNAPSHOT_FILES,
    MAX_TABLE_COPY_BYTES,
    MAX_TEXT_COPY_BYTES,
    MAX_TOTAL_OBJECT_BYTES,
    MAX_TOTAL_OBJECTS,
    WORKSPACE_VERSION,
    WorkspaceError,
    commit_workspace_baseline,
    prepare_workspace,
)

ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-12-30T12:00:00Z"
NOW_2 = "2026-12-31T12:00:00Z"
NOW_3 = "2027-01-01T12:00:00Z"
NOW_4 = "2027-01-02T12:00:00Z"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def git(root: Path, *args: object, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Roundweft Test",
            "-c",
            "user.email=roundweft-test@example.invalid",
            "-c",
            "core.autocrlf=false",
            "-c",
            "commit.gpgsign=false",
            *[str(arg) for arg in args],
        ],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(str(a) for a in args)} failed: {result.stderr}")
    return result


def make_project(
    root: Path,
    name: str = "basic-project",
    *,
    table: str = (
        "id,group,estimate\n"
        "r1,g1,0.42\n"
        "r2,g2,0.38\n"
    ),
) -> Path:
    project = root / name
    write(project / "notes" / "round-01.md", "# Round 01 - Pilot\n\nA synthetic pilot.\n")
    write(project / "notes" / "round-02.md", "# Round 02 - Follow-up\n\nA synthetic follow-up.\n")
    write(project / "results" / "main.csv", table)
    write(project / "scripts" / "run.py", "alpha = 1\nbeta = 2\n")
    write(project / "README.md", "# Synthetic project\n\nFor Basic tests only.\n")
    return project


def make_git_project(root: Path, name: str = "git-project") -> Path:
    project = root / name
    project.mkdir(parents=True)
    git(project, "init", "-q")
    write(project / "notes" / "round-01.md", "# Round 01 - Pilot\n\nA synthetic pilot.\n")
    write(project / "results" / "main.csv", "id,group,estimate\nr1,g1,0.42\nr2,g2,0.38\n")
    write(project / "scripts" / "run.py", "a = 1\nb = 2\n")
    write(project / "data" / "old.txt", "old data\n")
    write(project / "data" / "drop.txt", "drop me\n")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "round 01")
    write(project / "notes" / "round-02.md", "# Round 02 - Follow-up\n\nA synthetic follow-up.\n")
    write(project / "results" / "main.csv", "id,group,estimate\nr1,g1,0.45\nr2,g2,0.38\n")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "round 02")
    return project


def zero_summary() -> dict:
    return {
        "file_change_counts": {
            "added": 0,
            "modified": 0,
            "removed": 0,
            "renamed": 0,
            "total": 0,
        },
        "table_change_totals": {"changed_rows": 0, "rows_added": 0, "rows_removed": 0},
        "numeric_change_totals": {"tables": 0, "rows": 0, "fields": 0},
        "row_matching_totals": {
            "declared_key": 0,
            "inferred_key": 0,
            "content_multiset": 0,
            "unmatched": 0,
            "not_applicable": 0,
        },
    }


def empty_files() -> dict:
    return {"added": [], "modified": [], "removed": [], "renamed": []}


class LocalBaselineTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def run_project(self, project: Path, now: str = NOW, **kwargs):
        options = {"strategy": "round-paths", "now": now}
        options.update(kwargs)
        return run_basic(project, **options)

    def test_first_run_establishes_baseline_and_writes_workspace_sections(self):
        project = make_project(self.root)
        result = self.run_project(project)
        self.assertEqual(result["status"], "observed")

        observations = result["observations"]
        self.assertEqual(observations["observation_version"], "0.2")
        self.assertEqual(observations["workspace_version"], WORKSPACE_VERSION)
        since = observations["since_last_run"]
        self.assertTrue(since["available"])
        self.assertEqual(since["kind"], "local_baseline")
        self.assertEqual(since["status"], "baseline_established")
        self.assertEqual(
            since["base"],
            {
                "kind": "none",
                "ref": None,
                "subject": None,
                "run_id": None,
                "generated_at": None,
            },
        )
        self.assertEqual(since["files"], empty_files())
        self.assertEqual(since["categories"], {})
        self.assertEqual(since["code"], {"changed_files": 0, "added_lines": 0, "removed_lines": 0})
        self.assertEqual(since["tables"], [])
        self.assertEqual(since["summary"], zero_summary())
        self.assertTrue(any("no previous local baseline" in note for note in since["notes"]))
        self.assertTrue(any("established by this successful run" in note for note in since["notes"]))

        working = observations["working_state"]
        self.assertFalse(working["available"])
        self.assertIsNone(working["kind"])
        self.assertEqual(working["status"], "unavailable")
        self.assertEqual(working["base"]["kind"], "none")
        self.assertEqual(working["files"], empty_files())
        self.assertEqual(working["summary"], zero_summary())
        self.assertTrue(any("Not a Git work tree" in note for note in working["notes"]))
        self.assertTrue(any("local-baseline" in text for text in working["limitations"]))

        self.assertEqual(result["working_state"], working)
        self.assertEqual(result["since_last_run"], since)
        self.assertTrue(result["workspace"]["baseline"]["updated"])
        self.assertEqual(result["workspace"]["baseline"]["run_id"], "0001")

        # --- baseline layout and content addressed objects ------------------
        state = project / ".roundweft"
        baseline = state / "basic" / "baseline"
        snapshot_path = baseline / "snapshot.json"
        objects_dir = baseline / "objects"
        self.assertTrue(snapshot_path.is_file())
        snapshot = read_json(snapshot_path)
        self.assertEqual(snapshot["baseline_version"], BASELINE_SNAPSHOT_VERSION)
        self.assertEqual(snapshot["kind"], "local_baseline")
        self.assertEqual(snapshot["run_id"], "0001")
        self.assertEqual(snapshot["generated_at"], "2026-12-30T12:00:00+00:00")
        self.assertEqual(snapshot["root"], project.resolve().as_posix())
        self.assertEqual(
            snapshot["caps"],
            {
                "snapshot_files": MAX_SNAPSHOT_FILES,
                "hash_bytes_per_file": MAX_HASH_BYTES,
                "table_copy_bytes_per_file": MAX_TABLE_COPY_BYTES,
                "text_copy_bytes_per_file": MAX_TEXT_COPY_BYTES,
                "total_object_bytes": MAX_TOTAL_OBJECT_BYTES,
                "total_objects": MAX_TOTAL_OBJECTS,
            },
        )
        expected_paths = [
            "README.md",
            "notes/round-01.md",
            "notes/round-02.md",
            "results/main.csv",
            "scripts/run.py",
        ]
        self.assertEqual([entry["path"] for entry in snapshot["files"]], expected_paths)
        self.assertEqual(snapshot["files"][0]["category"], "research_record")
        self.assertEqual(snapshot["files"][3]["category"], "result_table")
        self.assertEqual(snapshot["files"][4]["category"], "code")
        for entry in snapshot["files"]:
            self.assertEqual(entry["content_reason"], "copied")
            self.assertEqual(entry["content_object"], entry["sha256"])
            self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
        expected_objects = {entry["content_object"] for entry in snapshot["files"]}
        self.assertEqual({path.name for path in objects_dir.iterdir()}, expected_objects)
        for name in expected_objects:
            self.assertEqual(basic_workspace.hashlib.sha256((objects_dir / name).read_bytes()).hexdigest(), name)
        csv_hash = snapshot["files"][3]["content_object"]
        self.assertEqual(
            (objects_dir / csv_hash).read_bytes(),
            (project / "results" / "main.csv").read_bytes(),
        )
        self.assertEqual(snapshot["counts"]["snapshot_files"], 5)
        self.assertEqual(snapshot["counts"]["hashed_files"], 5)
        self.assertEqual(snapshot["counts"]["content_copied_files"], 5)
        self.assertEqual(snapshot["counts"]["content_omitted_files"], 0)
        self.assertEqual(snapshot["counts"]["object_count"], len(expected_objects))
        self.assertFalse(any(".roundweft" in path for path in expected_paths))

        # --- run.json + messages -------------------------------------------
        run_json = read_json(state / "basic" / "runs" / "0001" / "run.json")
        self.assertEqual(run_json["model_calls"], 0)
        self.assertEqual(run_json["round_count"], 2)
        self.assertEqual(run_json["workspace_version"], WORKSPACE_VERSION)
        workspace = run_json["workspace"]
        self.assertEqual(workspace["workspace_version"], WORKSPACE_VERSION)
        self.assertEqual(workspace["working_state"]["status"], "unavailable")
        self.assertEqual(workspace["since_last_run"]["status"], "baseline_established")
        self.assertEqual(workspace["since_last_run"]["base"]["kind"], "none")
        self.assertEqual(workspace["since_last_run"]["summary"], zero_summary())
        self.assertEqual(workspace["baseline"]["snapshot"], "basic/baseline/snapshot.json")
        self.assertIn("Since last run: baseline established", "\n".join(result["messages"]))
        self.assertIn("Git working tree: unavailable", "\n".join(result["messages"]))
        self.assertTrue(any("No model or API calls" in line for line in result["messages"]))

        # Basic mode still does not touch the semantic layer.
        self.assertFalse((state / "state.json").exists())
        self.assertFalse((state / "runs").exists())
        self.assertFalse((state / "objects").exists())
        self.assertFalse((state / "report.html").exists())

    def test_second_run_detects_numeric_csv_change_and_third_is_clean(self):
        project = make_project(self.root)
        first = self.run_project(project, table_keys=["id"])
        self.assertEqual(first["run_id"], "0001")
        first_snapshot = read_json(project / ".roundweft" / "basic" / "baseline" / "snapshot.json")
        old_csv_hash = first_snapshot["files"][3]["content_object"]

        write(
            project / "results" / "main.csv",
            "id,group,estimate\n"
            "r1,g1,0.47\n"
            "r2,g2,0.38\n",
        )
        second = self.run_project(project, now=NOW_2, table_keys=["id"])
        self.assertEqual(second["run_id"], "0002")
        since = second["since_last_run"]
        self.assertTrue(since["available"])
        self.assertEqual(since["kind"], "local_baseline")
        self.assertEqual(since["status"], "changed")
        self.assertEqual(since["base"]["kind"], "previous_run")
        self.assertEqual(since["base"]["ref"], "basic/baseline/snapshot.json")
        self.assertEqual(since["base"]["run_id"], "0001")
        self.assertEqual(since["base"]["subject"], "Local baseline from Basic run 0001")
        self.assertEqual(since["base"]["generated_at"], "2026-12-30T12:00:00+00:00")
        self.assertEqual(
            since["files"],
            {"added": [], "modified": ["results/main.csv"], "removed": [], "renamed": []},
        )
        self.assertEqual(
            since["categories"],
            {"result_table": {"count": 1, "paths": ["results/main.csv"]}},
        )
        self.assertEqual(since["code"], {"changed_files": 0, "added_lines": 0, "removed_lines": 0})

        self.assertEqual(len(since["tables"]), 1)
        table = since["tables"][0]
        self.assertEqual(table["path"], "results/main.csv")
        self.assertEqual(table["change"], "modified")
        matching = table["matching"]
        self.assertEqual(matching["mode"], "declared_key")
        self.assertEqual(matching["status"], "matched")
        self.assertEqual(matching["key_columns"], ["id"])
        self.assertEqual(matching["key_source"], "declared")
        self.assertIs(matching["reliable"], True)
        self.assertIs(matching["order_changed"], False)
        self.assertEqual(matching["rows_matched"], 2)
        self.assertEqual(table["rows_before"], 2)
        self.assertEqual(table["rows_after"], 2)
        self.assertEqual(table["changed_rows"], 1)
        self.assertEqual(table["changed_rows_ratio"], 0.5)
        self.assertEqual(table["changed_fields"], ["estimate"])
        self.assertEqual(table["rows_added"], 0)
        self.assertEqual(table["rows_removed"], 0)
        fields = {field["name"]: field for field in table["fields"]}
        self.assertEqual(fields["estimate"]["direction"], "increased")
        self.assertTrue(fields["estimate"]["numeric_changed"])
        self.assertEqual(fields["estimate"]["values_increased"], 1)
        self.assertEqual(fields["estimate"]["values_decreased"], 0)
        self.assertAlmostEqual(fields["estimate"]["min_delta"], 0.05, places=9)
        self.assertAlmostEqual(fields["estimate"]["max_delta"], 0.05, places=9)
        self.assertFalse(fields["id"]["numeric_changed"])
        self.assertFalse(fields["group"]["numeric_changed"])

        self.assertEqual(
            since["summary"],
            {
                "file_change_counts": {
                    "added": 0,
                    "modified": 1,
                    "removed": 0,
                    "renamed": 0,
                    "total": 1,
                },
                "table_change_totals": {"changed_rows": 1, "rows_added": 0, "rows_removed": 0},
                "numeric_change_totals": {"tables": 1, "rows": 1, "fields": 1},
                "row_matching_totals": {
                    "declared_key": 1,
                    "inferred_key": 0,
                    "content_multiset": 0,
                    "unmatched": 0,
                    "not_applicable": 0,
                },
            },
        )
        self.assertTrue(
            any("Changes since the local baseline from Basic run 0001" in note for note in since["notes"])
        )
        messages = "\n".join(second["messages"])
        self.assertIn("Since last run: changed", messages)
        self.assertIn("1 result table(s) with numeric changes", messages)

        run_json = read_json(project / ".roundweft" / "basic" / "runs" / "0002" / "run.json")
        self.assertEqual(run_json["workspace"]["since_last_run"]["status"], "changed")
        self.assertEqual(
            run_json["workspace"]["since_last_run"]["summary"]["numeric_change_totals"],
            {"tables": 1, "rows": 1, "fields": 1},
        )

        new_snapshot = read_json(project / ".roundweft" / "basic" / "baseline" / "snapshot.json")
        self.assertEqual(new_snapshot["run_id"], "0002")
        csv_entry = next(entry for entry in new_snapshot["files"] if entry["path"] == "results/main.csv")
        self.assertNotEqual(csv_entry["content_object"], old_csv_hash)
        objects_dir = project / ".roundweft" / "basic" / "baseline" / "objects"
        self.assertIn(b"0.47", (objects_dir / csv_entry["content_object"]).read_bytes())
        # The superseded CSV content object was pruned.
        self.assertFalse((objects_dir / old_csv_hash).exists())

        third = self.run_project(project, now=NOW_3, table_keys=["id"])
        self.assertEqual(third["run_id"], "0003")
        clean = third["since_last_run"]
        self.assertTrue(clean["available"])
        self.assertEqual(clean["status"], "clean")
        self.assertEqual(clean["base"]["run_id"], "0002")
        self.assertEqual(clean["files"], empty_files())
        self.assertEqual(clean["tables"], [])
        self.assertEqual(clean["summary"], zero_summary())
        self.assertTrue(
            any("No visible file changes were detected" in note for note in clean["notes"])
        )
        self.assertIn("Since last run: clean", "\n".join(third["messages"]))

    def test_reorder_only_does_not_report_numeric_change(self):
        project = self.root / "reorder"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(
            project / "results" / "table.csv",
            "id,group,estimate\nr1,g1,0.42\nr2,g2,0.38\nr3,g3,0.51\n",
        )
        self.run_project(project, table_keys=["id"])
        write(
            project / "results" / "table.csv",
            "id,group,estimate\nr3,g3,0.51\nr1,g1,0.42\nr2,g2,0.38\n",
        )
        second = self.run_project(project, now=NOW_2, table_keys=["id"])
        since = second["since_last_run"]
        self.assertEqual(since["status"], "changed")
        self.assertEqual(since["files"]["modified"], ["results/table.csv"])
        table = since["tables"][0]
        self.assertEqual(table["changed_rows"], 0)
        self.assertEqual(table["matching"]["mode"], "declared_key")
        self.assertEqual(table["matching"]["status"], "matched")
        self.assertIs(table["matching"]["order_changed"], True)
        self.assertEqual(table["changed_fields"], [])
        self.assertTrue(all(not field["numeric_changed"] for field in table["fields"]))
        self.assertTrue(all(field["values_increased"] == 0 for field in table["fields"]))
        self.assertTrue(all(field["values_decreased"] == 0 for field in table["fields"]))
        self.assertEqual(since["summary"]["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0})
        self.assertEqual(
            since["summary"]["table_change_totals"],
            {"changed_rows": 0, "rows_added": 0, "rows_removed": 0},
        )
        self.assertTrue(any("changed row order only" in note for note in since["notes"]))

    def test_no_key_reorder_is_order_only_and_unmatched_change_is_not_numeric(self):
        project = self.root / "no-key"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "results" / "table.csv", "group,value\nx,1\nx,2\n")
        self.run_project(project)
        write(project / "results" / "table.csv", "group,value\nx,2\nx,1\n")
        reorder = self.run_project(project, now=NOW_2)
        table = reorder["since_last_run"]["tables"][0]
        self.assertEqual(table["changed_rows"], 0)
        self.assertEqual(table["matching"]["mode"], "content_multiset")
        self.assertEqual(table["matching"]["status"], "order_only")
        self.assertIs(table["matching"]["order_changed"], True)
        self.assertEqual(
            reorder["since_last_run"]["summary"]["numeric_change_totals"],
            {"tables": 0, "rows": 0, "fields": 0},
        )
        self.assertEqual(
            reorder["since_last_run"]["summary"]["row_matching_totals"]["content_multiset"], 1
        )

        write(project / "results" / "table.csv", "group,value\nx,1\nx,9\n")
        changed = self.run_project(project, now=NOW_3)
        since = changed["since_last_run"]
        table = since["tables"][0]
        self.assertEqual(table["matching"]["mode"], "unmatched")
        self.assertEqual(table["matching"]["status"], "unmatched")
        self.assertIs(table["matching"]["reliable"], False)
        self.assertIsNone(table["changed_rows"])
        self.assertEqual(table["changed_fields"], [])
        self.assertEqual(table["fields"], [])
        self.assertEqual(table["rows_added"], 1)
        self.assertEqual(table["rows_removed"], 1)
        self.assertEqual(
            since["summary"]["table_change_totals"],
            {"changed_rows": 0, "rows_added": 1, "rows_removed": 1},
        )
        self.assertEqual(since["summary"]["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0})
        self.assertEqual(since["summary"]["row_matching_totals"]["unmatched"], 1)
        self.assertTrue(any("could not be reliably matched" in note for note in since["notes"]))
        self.assertTrue(any("no reliable row key" in text for text in since["limitations"]))

    def test_added_removed_and_renamed_tables(self):
        project = self.root / "table-changes"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "results" / "keep.csv", "id,value\nk1,1\n")
        write(project / "results" / "gone.csv", "id,value\ng1,1\ng2,2\n")
        write(project / "results" / "oldname.csv", "id,value\no1,7\n")
        self.run_project(project, table_keys=["id"])
        (project / "results" / "gone.csv").unlink()
        (project / "results" / "oldname.csv").rename(project / "results" / "newname.csv")
        write(project / "results" / "added.csv", "id,value\na1,5\n")
        second = self.run_project(project, now=NOW_2, table_keys=["id"])
        since = second["since_last_run"]
        self.assertEqual(since["status"], "changed")
        self.assertEqual(
            since["files"],
            {
                "added": ["results/added.csv"],
                "modified": [],
                "removed": ["results/gone.csv"],
                "renamed": [{"from": "results/oldname.csv", "to": "results/newname.csv"}],
            },
        )
        tables = {table["path"]: table for table in since["tables"]}
        self.assertEqual(set(tables), {"results/added.csv", "results/gone.csv", "results/newname.csv"})
        added = tables["results/added.csv"]
        self.assertEqual(added["change"], "added")
        self.assertEqual(added["matching"]["mode"], "not_applicable")
        self.assertEqual(added["matching"]["status"], "not_applicable")
        self.assertEqual(added["rows_added"], 1)
        self.assertEqual(added["rows_removed"], 0)
        self.assertEqual(added["changed_rows"], 0)
        removed = tables["results/gone.csv"]
        self.assertEqual(removed["change"], "removed")
        self.assertEqual(removed["matching"]["mode"], "not_applicable")
        self.assertEqual(removed["rows_added"], 0)
        self.assertEqual(removed["rows_removed"], 2)
        renamed = tables["results/newname.csv"]
        self.assertEqual(renamed["change"], "renamed")
        self.assertEqual(renamed["matching"]["mode"], "declared_key")
        self.assertEqual(renamed["changed_rows"], 0)
        self.assertEqual(renamed["rows_before"], 1)
        self.assertEqual(renamed["rows_after"], 1)
        self.assertIn("Table was renamed from 'results/oldname.csv'", renamed["note"])
        self.assertEqual(since["summary"]["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0})
        self.assertEqual(
            since["summary"]["table_change_totals"],
            {"changed_rows": 0, "rows_added": 1, "rows_removed": 2},
        )
        self.assertEqual(
            since["summary"]["row_matching_totals"],
            {
                "declared_key": 1,
                "inferred_key": 0,
                "content_multiset": 0,
                "unmatched": 0,
                "not_applicable": 2,
            },
        )
        self.assertEqual(
            since["categories"],
            {
                "result_table": {
                    "count": 3,
                    "paths": ["results/added.csv", "results/gone.csv", "results/newname.csv"],
                }
            },
        )

    def test_baseline_rename_pairing_is_content_identity_only(self):
        project = self.root / "rename-modified"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "results" / "old.csv", "id,value\na,1\n")
        self.run_project(project, table_keys=["id"])
        (project / "results" / "old.csv").unlink()
        write(project / "results" / "new.csv", "id,value\na,2\n")
        second = self.run_project(project, now=NOW_2, table_keys=["id"])
        since = second["since_last_run"]
        self.assertEqual(
            since["files"],
            {"added": ["results/new.csv"], "modified": [], "removed": ["results/old.csv"], "renamed": []},
        )
        self.assertEqual([table["change"] for table in since["tables"]], ["added", "removed"])
        self.assertEqual(since["summary"]["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0})
        self.assertTrue(any("rename pairing" in text for text in since["limitations"]))

    def test_code_line_counts_from_baseline(self):
        project = self.root / "code-lines"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "scripts" / "run.py", "a = 1\nb = 2\n")
        write(project / "scripts" / "old.py", "p = 1\nq = 2\nr = 3\n")
        self.run_project(project)
        write(project / "scripts" / "run.py", "a = 1\nb = 9\n")
        write(project / "scripts" / "new.py", "x = 1\ny = 2\n")
        (project / "scripts" / "old.py").unlink()
        second = self.run_project(project, now=NOW_2)
        since = second["since_last_run"]
        self.assertEqual(
            since["files"],
            {
                "added": ["scripts/new.py"],
                "modified": ["scripts/run.py"],
                "removed": ["scripts/old.py"],
                "renamed": [],
            },
        )
        self.assertEqual(
            since["categories"],
            {
                "code": {
                    "count": 3,
                    "paths": ["scripts/new.py", "scripts/old.py", "scripts/run.py"],
                }
            },
        )
        self.assertEqual(
            since["code"],
            {"changed_files": 3, "added_lines": 3, "removed_lines": 4},
        )

    def test_corrupt_baseline_is_explicit_and_reestablished(self):
        project = make_project(self.root)
        self.run_project(project)
        state = project / ".roundweft"
        baseline = state / "basic" / "baseline"
        snapshot_path = baseline / "snapshot.json"
        self.assertTrue(snapshot_path.is_file())
        valid_snapshot = read_json(snapshot_path)

        snapshot_path.write_text("{not json", encoding="utf-8")
        second = self.run_project(project, now=NOW_2)
        since = second["since_last_run"]
        self.assertFalse(since["available"])
        self.assertEqual(since["kind"], "local_baseline")
        self.assertEqual(since["status"], "unavailable")
        self.assertEqual(since["base"]["kind"], "none")
        self.assertEqual(since["files"], empty_files())
        self.assertEqual(since["tables"], [])
        self.assertEqual(since["summary"], zero_summary())
        self.assertTrue(any("could not be used" in note for note in since["notes"]))
        self.assertTrue(any("Local baseline unavailable" in text for text in since["limitations"]))
        self.assertIn("Since last run: baseline unavailable", "\n".join(second["messages"]))
        # The successful run re-established a valid baseline.
        reestablished = read_json(snapshot_path)
        self.assertEqual(reestablished["run_id"], "0002")
        self.assertEqual(
            [entry["path"] for entry in reestablished["files"]],
            [entry["path"] for entry in valid_snapshot["files"]],
        )
        for entry in reestablished["files"]:
            if entry["content_object"]:
                self.assertTrue((baseline / "objects" / entry["content_object"]).is_file())

        third = self.run_project(project, now=NOW_3)
        self.assertEqual(third["since_last_run"]["status"], "clean")
        self.assertEqual(third["since_last_run"]["base"]["run_id"], "0002")

        # A missing content object is also treated as an unusable baseline.
        snapshot = read_json(snapshot_path)
        csv_entry = next(entry for entry in snapshot["files"] if entry["path"] == "results/main.csv")
        object_path = baseline / "objects" / csv_entry["content_object"]
        object_path.unlink()
        fourth = self.run_project(project, now=NOW_4)
        since = fourth["since_last_run"]
        self.assertFalse(since["available"])
        self.assertEqual(since["status"], "unavailable")
        self.assertTrue(any("content object" in text for text in since["limitations"]))
        self.assertTrue(object_path.is_file())
        fifth = self.run_project(project, now="2027-01-03T12:00:00Z")
        self.assertEqual(fifth["since_last_run"]["status"], "clean")
        self.assertEqual(fifth["since_last_run"]["base"]["run_id"], "0004")

    def test_deleting_baseline_directory_reestablishes_on_next_run(self):
        project = make_project(self.root)
        self.run_project(project)
        baseline = project / ".roundweft" / "basic" / "baseline"
        shutil.rmtree(baseline)
        second = self.run_project(project, now=NOW_2)
        since = second["since_last_run"]
        self.assertTrue(since["available"])
        self.assertEqual(since["status"], "baseline_established")
        self.assertEqual(since["base"]["kind"], "none")
        self.assertTrue((baseline / "snapshot.json").is_file())
        self.assertEqual(read_json(baseline / "snapshot.json")["run_id"], "0002")
        third = self.run_project(project, now=NOW_3)
        self.assertEqual(third["since_last_run"]["status"], "clean")
        self.assertEqual(third["since_last_run"]["base"]["run_id"], "0002")
        # An empty baseline directory is also "no baseline yet", not corruption.
        shutil.rmtree(baseline)
        baseline.mkdir(parents=True)
        fourth = self.run_project(project, now=NOW_4)
        self.assertEqual(fourth["since_last_run"]["status"], "baseline_established")
        self.assertTrue((baseline / "snapshot.json").is_file())

    def test_baseline_from_another_project_root_is_not_reused(self):
        state = self.root / "shared-state"
        project_a = make_project(self.root, "project-a")
        project_b = make_project(self.root, "project-b")
        first = run_basic(project_a, strategy="round-paths", now=NOW, state_dir=state)
        self.assertEqual(first["since_last_run"]["status"], "baseline_established")
        second = run_basic(project_b, strategy="round-paths", now=NOW_2, state_dir=state)
        since = second["since_last_run"]
        self.assertFalse(since["available"])
        self.assertEqual(since["status"], "unavailable")
        self.assertTrue(any("different project root" in text for text in since["limitations"]))
        third = run_basic(project_b, strategy="round-paths", now=NOW_3, state_dir=state)
        self.assertEqual(third["since_last_run"]["status"], "clean")
        self.assertEqual(third["since_last_run"]["base"]["run_id"], second["run_id"])

    def test_hidden_sensitive_and_state_paths_are_excluded(self):
        project = self.root / "filtered"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "results" / "main.csv", "id,value\na,1\n")
        write(project / ".env", "SECRET_TOKEN=abc123\n")
        write(project / ".hidden" / "secret.md", "HIDDEN_SECRET\n")
        write(project / "credentials.json", '{"password": "CRED_SECRET"}\n')
        state = project / "state"
        write(state / "keep.txt", "STATE_KEEP\n")
        first = run_basic(
            project, strategy="round-paths", now=NOW, state_dir=state
        )
        snapshot = read_json(state / "basic" / "baseline" / "snapshot.json")
        snapshot_paths = [entry["path"] for entry in snapshot["files"]]
        self.assertEqual(
            snapshot_paths,
            ["notes/round-01.md", "notes/round-02.md", "results/main.csv"],
        )
        for excluded in (".env", ".hidden/secret.md", "credentials.json", "state/keep.txt"):
            self.assertNotIn(excluded, snapshot_paths)
        self.assertGreaterEqual(snapshot["counts"]["excluded_hidden_sensitive_paths"], 2)
        self.assertEqual(snapshot["counts"]["excluded_state_dir_files"], 1)
        self.assertTrue(
            any("hidden, machinery, sensitive" in text for text in snapshot["limitations"])
        )
        self.assertTrue(
            any("inside the state directory" in text for text in snapshot["limitations"])
        )
        baseline_text = (state / "basic" / "baseline" / "snapshot.json").read_text(encoding="utf-8")
        objects_dir = state / "basic" / "baseline" / "objects"
        object_blobs = [path.read_bytes() for path in objects_dir.iterdir()]
        observations_text = (state / "basic" / "observations.json").read_text(encoding="utf-8")
        for marker in (b"SECRET_TOKEN", b"HIDDEN_SECRET", b"CRED_SECRET", b"STATE_KEEP"):
            self.assertNotIn(marker, baseline_text.encode("utf-8"))
            self.assertFalse(any(marker in blob for blob in object_blobs), marker)
            self.assertNotIn(marker.decode("ascii"), observations_text)
        for name in ("credentials.json", ".env", ".hidden"):
            self.assertNotIn(name, baseline_text)
            self.assertNotIn(name, observations_text)

        # Changes to excluded paths do not show up in since_last_run.
        write(project / ".env", "SECRET_TOKEN=changed\n")
        write(project / ".hidden" / "secret.md", "HIDDEN_SECRET_2\n")
        write(project / "credentials.json", '{"password": "CRED_SECRET_2"}\n')
        write(project / ".hidden" / "new.md", "HIDDEN_NEW\n")
        write(state / "other.txt", "STATE_OTHER\n")
        second = run_basic(project, strategy="round-paths", now=NOW_2, state_dir=state)
        since = second["since_last_run"]
        self.assertTrue(since["available"])
        self.assertEqual(since["status"], "clean")
        self.assertEqual(since["files"], empty_files())
        self.assertEqual(since["tables"], [])
        self.assertEqual(since["summary"], zero_summary())
        self.assertIn("Since last run: clean", "\n".join(second["messages"]))
        second_snapshot = read_json(state / "basic" / "baseline" / "snapshot.json")
        self.assertFalse(any(path.startswith("state/") for path in (entry["path"] for entry in second_snapshot["files"])))

    def test_code_and_text_caps_record_limitations_and_null_line_counts(self):
        project = self.root / "text-cap"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "scripts" / "app.py", "value_one = 1\nvalue_two = 2\n")
        with mock.patch.object(basic_workspace, "MAX_TEXT_COPY_BYTES", 25):
            self.run_project(project)
            snapshot = read_json(
                project / ".roundweft" / "basic" / "baseline" / "snapshot.json"
            )
            entry = next(entry for entry in snapshot["files"] if entry["path"] == "scripts/app.py")
            self.assertIsNone(entry["content_object"])
            self.assertEqual(entry["content_reason"], "above_text_copy_cap")
            self.assertTrue(
                any("text content-copy cap" in text for text in snapshot["limitations"])
            )
            write(project / "scripts" / "app.py", "value_one = 1\nvalue_two = 3\n")
            second = self.run_project(project, now=NOW_2)
        since = second["since_last_run"]
        self.assertEqual(since["status"], "changed")
        self.assertEqual(
            since["code"],
            {"changed_files": 1, "added_lines": None, "removed_lines": None},
        )
        self.assertTrue(any("line counts are null" in text for text in since["limitations"]))

    def test_table_cap_records_limitation_and_unavailable_comparison(self):
        project = self.root / "table-cap"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "results" / "table.csv", "id,estimate\nr1,0.123456\nr2,0.654321\n")
        with mock.patch.object(basic_workspace, "MAX_TABLE_COPY_BYTES", 30):
            self.run_project(project)
            snapshot = read_json(
                project / ".roundweft" / "basic" / "baseline" / "snapshot.json"
            )
            entry = next(
                entry for entry in snapshot["files"] if entry["path"] == "results/table.csv"
            )
            self.assertIsNone(entry["content_object"])
            self.assertEqual(entry["content_reason"], "above_table_copy_cap")
            self.assertTrue(
                any("table content-copy cap" in text for text in snapshot["limitations"])
            )
            write(project / "results" / "table.csv", "id,estimate\nr1,0.223456\nr2,0.654321\n")
            second = self.run_project(project, now=NOW_2)
        since = second["since_last_run"]
        self.assertEqual(since["status"], "changed")
        table = since["tables"][0]
        self.assertIsNone(table["changed_rows"])
        self.assertEqual(table["fields"], [])
        self.assertEqual(since["summary"]["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0})
        self.assertTrue(
            any("not available" in text or "not compared" in text for text in since["limitations"])
        )

    def test_total_object_budgets_are_enforced(self):
        project = self.root / "budget"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "results" / "a.csv", "id,value\na,123456\n")
        write(project / "results" / "b.csv", "id,value\nb,654321\n")
        with mock.patch.object(basic_workspace, "MAX_TOTAL_OBJECT_BYTES", 25):
            self.run_project(project)
            snapshot = read_json(
                project / ".roundweft" / "basic" / "baseline" / "snapshot.json"
            )
            entries = {entry["path"]: entry for entry in snapshot["files"]}
            self.assertIsNotNone(entries["results/a.csv"]["content_object"])
            self.assertIsNone(entries["results/b.csv"]["content_object"])
            self.assertEqual(entries["results/b.csv"]["content_reason"], "copy_budget")
            self.assertTrue(
                any("content-copy budget" in text for text in snapshot["limitations"])
            )
            self.assertLessEqual(snapshot["counts"]["object_bytes"], 25)

        project2 = self.root / "object-count-budget"
        write(project2 / "notes" / "round-01.md", "# R1\n")
        write(project2 / "notes" / "round-02.md", "# R2\n")
        write(project2 / "results" / "a.csv", "id,value\na,1\n")
        write(project2 / "results" / "b.csv", "id,value\nb,2\n")
        with mock.patch.object(basic_workspace, "MAX_TOTAL_OBJECTS", 1):
            self.run_project(project2)
            snapshot = read_json(
                project2 / ".roundweft" / "basic" / "baseline" / "snapshot.json"
            )
            entries = {entry["path"]: entry for entry in snapshot["files"]}
            self.assertEqual(entries["results/a.csv"]["content_reason"], "copied")
            self.assertEqual(entries["results/b.csv"]["content_reason"], "copy_budget")
            self.assertEqual(snapshot["counts"]["object_count"], 1)

    def test_snapshot_file_and_hash_caps_are_reported(self):
        project = self.root / "snapshot-cap"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "results" / "main.csv", "id,value\na,1\n")
        write(project / "scripts" / "run.py", "x = 1\n")
        with mock.patch.object(basic_workspace, "MAX_SNAPSHOT_FILES", 2):
            first = self.run_project(project)
            snapshot = read_json(
                project / ".roundweft" / "basic" / "baseline" / "snapshot.json"
            )
        self.assertEqual(len(snapshot["files"]), 2)
        self.assertEqual(snapshot["counts"]["visible_files_considered"], 4)
        self.assertTrue(
            any("first 2 of 4 visible files" in text for text in snapshot["limitations"])
        )
        self.assertTrue(first["since_last_run"]["available"])

        project2 = self.root / "hash-cap"
        write(project2 / "notes" / "round-01.md", "# Round 01 with text\n")
        write(project2 / "notes" / "round-02.md", "# Round 02 with text\n")
        with mock.patch.object(basic_workspace, "MAX_HASH_BYTES", 10):
            self.run_project(project2)
            snapshot = read_json(
                project2 / ".roundweft" / "basic" / "baseline" / "snapshot.json"
            )
            self.assertTrue(all(entry["sha256"] is None for entry in snapshot["files"]))
            self.assertTrue(
                all(entry["content_reason"] == "above_hash_cap" for entry in snapshot["files"])
            )
            self.assertTrue(
                any("SHA-256 hash cap" in text for text in snapshot["limitations"])
            )
            second = self.run_project(project2, now=NOW_2)
        since = second["since_last_run"]
        self.assertEqual(since["status"], "clean")
        self.assertTrue(any("could not be compared" in text for text in since["limitations"]))
        self.assertTrue(any("could not be verified" in note for note in since["notes"]))

    def test_content_is_copied_only_for_selected_table_and_text_files(self):
        project = self.root / "copy-selection"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "results" / "data.csv", "id,value\na,1\n")
        write(project / "results" / "book.xlsx", "not really xlsx")
        write(project / "results" / "book.parquet", "not a parseable table")
        write(project / "scripts" / "code.py", "x = 1\n")
        write(project / "config.yaml", "mode: test\n")
        write_bytes(project / "docs" / "paper.pdf", b"%PDF-1.4 binary \xff\xfe\x00")
        write_bytes(project / "figures" / "plot.png", b"\x89PNG\r\n\x1a\n\x00\x00")
        write_bytes(project / "raw" / "input.bin", b"\x00\x01\x02\x03")
        self.run_project(project)
        baseline = project / ".roundweft" / "basic" / "baseline"
        snapshot = read_json(baseline / "snapshot.json")
        entries = {entry["path"]: entry for entry in snapshot["files"]}
        for copied in (
            "notes/round-01.md",
            "notes/round-02.md",
            "results/data.csv",
            "results/book.xlsx",
            "scripts/code.py",
            "config.yaml",
        ):
            self.assertEqual(entries[copied]["content_reason"], "copied", copied)
            self.assertEqual(
                entries[copied]["content_object"], entries[copied]["sha256"], copied
            )
        self.assertEqual(entries["results/book.parquet"]["content_reason"], "not_copyable_format")
        self.assertIsNone(entries["results/book.parquet"]["content_object"])
        self.assertEqual(entries["docs/paper.pdf"]["content_reason"], "not_text")
        self.assertIsNone(entries["docs/paper.pdf"]["content_object"])
        self.assertEqual(entries["figures/plot.png"]["content_reason"], "category_not_copied")
        self.assertEqual(entries["raw/input.bin"]["content_reason"], "category_not_copied")
        for path in ("figures/plot.png", "raw/input.bin"):
            self.assertIsNone(entries[path]["content_object"])
            self.assertRegex(entries[path]["sha256"], r"^[0-9a-f]{64}$")
        object_names = {path.name for path in (baseline / "objects").iterdir()}
        expected_objects = {
            entry["content_object"]
            for entry in snapshot["files"]
            if entry["content_object"]
        }
        self.assertEqual(object_names, expected_objects)
        self.assertEqual(snapshot["counts"]["content_copied_files"], 6)
        self.assertEqual(snapshot["counts"]["content_omitted_files"], 4)
        self.assertTrue(
            any("formats without a parser" in text for text in snapshot["limitations"])
        )
        self.assertTrue(
            any("binary or not valid UTF-8/UTF-16" in text for text in snapshot["limitations"])
        )

    def test_unreferenced_objects_are_pruned_after_snapshot_update(self):
        project = self.root / "prune"
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "scripts" / "run.py", "a = 1\nb = 2\n")
        write(project / "results" / "main.csv", "id,value\na,1\n")
        write(project / "README.md", "# Readme\n")
        self.run_project(project)
        state = project / ".roundweft" / "basic" / "baseline"
        objects_dir = state / "objects"
        first_snapshot = read_json(state / "snapshot.json")
        entries = {entry["path"]: entry for entry in first_snapshot["files"]}
        old_run_object = entries["scripts/run.py"]["content_object"]
        csv_object = entries["results/main.csv"]["content_object"]
        kept_object = entries["README.md"]["content_object"]
        self.assertTrue((objects_dir / old_run_object).is_file())
        self.assertTrue((objects_dir / csv_object).is_file())
        # A stale object from an interrupted earlier write is also pruned.
        junk = objects_dir / ("0" * 64)
        junk.write_bytes(b"stale")
        self.assertTrue(junk.is_file())

        write(project / "scripts" / "run.py", "a = 1\nb = 3\n")
        (project / "results" / "main.csv").unlink()
        self.run_project(project, now=NOW_2)
        second_snapshot = read_json(state / "snapshot.json")
        referenced = {
            entry["content_object"]
            for entry in second_snapshot["files"]
            if entry["content_object"]
        }
        object_names = {path.name for path in objects_dir.iterdir()}
        self.assertEqual(object_names, referenced)
        self.assertFalse((objects_dir / old_run_object).exists())
        self.assertFalse((objects_dir / csv_object).exists())
        self.assertFalse(junk.exists())
        self.assertIn(kept_object, referenced)
        new_run_object = next(
            entry["content_object"]
            for entry in second_snapshot["files"]
            if entry["path"] == "scripts/run.py"
        )
        self.assertNotEqual(new_run_object, old_run_object)
        self.assertTrue((objects_dir / new_run_object).is_file())

    def test_basic_rejects_invalid_table_keys_and_state_dir(self):
        project = make_project(self.root)
        for bad in ("id", {"id": "x"}, [1]):
            with self.assertRaises(BasicModeError):
                run_basic(project, strategy="round-paths", now=NOW, table_keys=bad)
            self.assertFalse((project / ".roundweft").exists())
        with self.assertRaises(BasicModeError):
            run_basic(project, strategy="round-paths", now=NOW, state_dir=project)
        self.assertFalse((project / ".roundweft").exists())

    def test_commit_failure_keeps_previous_baseline(self):
        project = make_project(self.root)
        self.run_project(project)
        state = project / ".roundweft"
        snapshot_path = state / "basic" / "baseline" / "snapshot.json"
        before = snapshot_path.read_bytes()
        write(project / "results" / "main.csv", "id,group,estimate\nr1,g1,0.49\nr2,g2,0.38\n")
        with mock.patch(
            "roundweft.basic_mode.commit_workspace_baseline",
            side_effect=WorkspaceError("synthetic write failure"),
        ):
            with self.assertRaises(BasicModeError):
                self.run_project(project, now=NOW_2)
        self.assertEqual(snapshot_path.read_bytes(), before)
        # The next successful run still compares against the last saved baseline.
        # (The failed run had already written its own run artifacts, so it kept
        # its run index; only the baseline update was skipped.)
        retry = self.run_project(project, now=NOW_3)
        self.assertEqual(retry["run_id"], "0003")
        self.assertEqual(retry["since_last_run"]["status"], "changed")
        self.assertEqual(retry["since_last_run"]["base"]["run_id"], "0001")
        self.assertEqual(retry["since_last_run"]["files"]["modified"], ["results/main.csv"])

    def test_no_network_sockets_are_used(self):
        project = make_project(self.root)
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network used")):
            first = self.run_project(project)
            write(project / "results" / "main.csv", "id,group,estimate\nr1,g1,0.49\nr2,g2,0.38\n")
            second = self.run_project(project, now=NOW_2)
        self.assertEqual(first["status"], "observed")
        self.assertEqual(second["since_last_run"]["status"], "changed")
        self.assertTrue(any("No model or API calls" in line for line in second["messages"]))


class GitWorkingStateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def run_project(self, project: Path, now: str = NOW, **kwargs):
        options = {"strategy": "git", "now": now, "table_keys": ["id"]}
        options.update(kwargs)
        return run_basic(project, **options)

    def test_clean_git_working_state_and_not_a_round(self):
        project = make_git_project(self.root)
        result = self.run_project(project)
        self.assertEqual(result["status"], "observed")
        self.assertEqual([item["id"] for item in result["rounds"]], ["01", "02"])
        working = result["working_state"]
        self.assertTrue(working["available"])
        self.assertEqual(working["kind"], "git_working_tree")
        self.assertEqual(working["status"], "clean")
        head = git(project, "rev-parse", "HEAD").stdout.strip()
        self.assertEqual(working["base"]["kind"], "head")
        self.assertEqual(working["base"]["ref"], head)
        self.assertEqual(working["base"]["subject"], "round 02")
        self.assertIsNone(working["base"]["run_id"])
        self.assertTrue(working["base"]["generated_at"])
        self.assertEqual(working["files"], empty_files())
        self.assertEqual(working["categories"], {})
        self.assertEqual(working["code"], {"changed_files": 0, "added_lines": 0, "removed_lines": 0})
        self.assertEqual(working["tables"], [])
        self.assertEqual(working["summary"], zero_summary())
        self.assertTrue(any("matches HEAD" in note for note in working["notes"]))
        self.assertEqual(result["since_last_run"]["status"], "baseline_established")
        messages = "\n".join(result["messages"])
        self.assertIn("Git working tree: clean", messages)
        self.assertIn("Since last run: baseline established", messages)
        self.assertEqual(git(project, "rev-list", "--count", "HEAD").stdout.strip(), "2")
        run_json = read_json(project / ".roundweft" / "basic" / "runs" / "0001" / "run.json")
        self.assertEqual(run_json["round_count"], 2)
        self.assertEqual(run_json["workspace"]["working_state"]["status"], "clean")
        self.assertEqual(run_json["workspace"]["working_state"]["summary"], zero_summary())
        # Reading Basic output does not modify the repository.
        status = git(project, "status", "--porcelain").stdout
        self.assertNotIn("results/main.csv", status)
        self.assertNotIn("scripts/run.py", status)

    def test_git_working_tree_changes_are_not_rounds(self):
        project = make_git_project(self.root)
        first = self.run_project(project)
        self.assertEqual(first["since_last_run"]["status"], "baseline_established")
        write(project / "scripts" / "run.py", "a = 1\nb = 3\nc = 4\n")
        write(project / "scripts" / "extra.py", "x = 1\ny = 2\n")
        git(project, "add", "scripts/extra.py")
        write(project / "notes" / "added.md", "# Added note\n")
        write(project / "results" / "added.csv", "id,group,estimate\nr9,g9,0.9\n")
        (project / "data" / "drop.txt").unlink()
        git(project, "mv", "data/old.txt", "data/moved.txt")
        write(project / "results" / "main.csv", "id,group,estimate\nr1,g1,0.52\nr2,g2,0.38\n")

        second = self.run_project(project, now=NOW_2)
        self.assertEqual([item["id"] for item in second["rounds"]], ["01", "02"])
        self.assertEqual(git(project, "rev-list", "--count", "HEAD").stdout.strip(), "2")
        working = second["working_state"]
        self.assertTrue(working["available"])
        self.assertEqual(working["kind"], "git_working_tree")
        self.assertEqual(working["status"], "changed")
        self.assertEqual(
            working["files"],
            {
                "added": ["notes/added.md", "results/added.csv", "scripts/extra.py"],
                "modified": ["results/main.csv", "scripts/run.py"],
                "removed": ["data/drop.txt"],
                "renamed": [{"from": "data/old.txt", "to": "data/moved.txt"}],
            },
        )
        self.assertEqual(
            working["categories"],
            {
                "research_record": {
                    "count": 3,
                    "paths": ["data/drop.txt", "data/moved.txt", "notes/added.md"],
                },
                "code": {"count": 2, "paths": ["scripts/extra.py", "scripts/run.py"]},
                "result_table": {
                    "count": 2,
                    "paths": ["results/added.csv", "results/main.csv"],
                },
            },
        )
        self.assertEqual(
            working["code"],
            {"changed_files": 2, "added_lines": 4, "removed_lines": 1},
        )
        self.assertEqual(len(working["tables"]), 2)
        added_table = next(table for table in working["tables"] if table["path"] == "results/added.csv")
        self.assertEqual(added_table["change"], "added")
        self.assertEqual(added_table["matching"]["mode"], "not_applicable")
        self.assertEqual(added_table["rows_added"], 1)
        main_table = next(table for table in working["tables"] if table["path"] == "results/main.csv")
        self.assertEqual(main_table["change"], "modified")
        self.assertEqual(main_table["matching"]["mode"], "declared_key")
        self.assertEqual(main_table["matching"]["key_columns"], ["id"])
        self.assertEqual(main_table["changed_rows"], 1)
        self.assertEqual(main_table["changed_fields"], ["estimate"])
        self.assertEqual(
            working["summary"],
            {
                "file_change_counts": {
                    "added": 3,
                    "modified": 2,
                    "removed": 1,
                    "renamed": 1,
                    "total": 7,
                },
                "table_change_totals": {"changed_rows": 1, "rows_added": 1, "rows_removed": 0},
                "numeric_change_totals": {"tables": 1, "rows": 1, "fields": 1},
                "row_matching_totals": {
                    "declared_key": 1,
                    "inferred_key": 0,
                    "content_multiset": 0,
                    "unmatched": 0,
                    "not_applicable": 1,
                },
            },
        )
        self.assertTrue(any("differs from HEAD" in note for note in working["notes"]))
        self.assertFalse(any("unreliably" in note for note in working["notes"]))

        since = second["since_last_run"]
        self.assertTrue(since["available"])
        self.assertEqual(since["kind"], "local_baseline")
        self.assertEqual(since["status"], "changed")
        self.assertEqual(since["base"]["kind"], "previous_run")
        self.assertEqual(since["base"]["run_id"], "0001")
        self.assertEqual(since["files"], working["files"])
        self.assertEqual(since["code"], working["code"])
        self.assertEqual(
            since["summary"]["numeric_change_totals"],
            {"tables": 1, "rows": 1, "fields": 1},
        )
        messages = "\n".join(second["messages"])
        self.assertIn("Git working tree: changed", messages)
        self.assertIn("Since last run: changed", messages)
        self.assertIn("1 result table(s) with numeric changes", messages)
        run_json = read_json(project / ".roundweft" / "basic" / "runs" / "0002" / "run.json")
        self.assertEqual(run_json["workspace"]["working_state"]["status"], "changed")
        self.assertEqual(run_json["workspace"]["since_last_run"]["status"], "changed")
        self.assertEqual(run_json["round_count"], 2)
        report = (project / ".roundweft" / "basic" / "report.html").read_text(encoding="utf-8")
        self.assertIn('id="working-state"', report)
        self.assertIn('id="since-last-run"', report)

    def test_since_last_run_tracks_uncommitted_work_across_commit(self):
        project = make_git_project(self.root)
        self.run_project(project)
        write(project / "results" / "main.csv", "id,group,estimate\nr1,g1,0.55\nr2,g2,0.38\n")
        write(project / "notes" / "extra.md", "# Extra\n")
        second = self.run_project(project, now=NOW_2)
        self.assertEqual(second["working_state"]["status"], "changed")
        self.assertEqual(second["since_last_run"]["status"], "changed")
        self.assertEqual(second["since_last_run"]["files"]["modified"], ["results/main.csv"])
        self.assertEqual(second["since_last_run"]["files"]["added"], ["notes/extra.md"])

        # Committing the work makes the working tree clean and, because the
        # baseline already captured the uncommitted state, since_last_run clean.
        git(project, "add", "results/main.csv", "notes/extra.md")
        git(project, "commit", "-q", "-m", "committed after basic run")
        third = self.run_project(project, now=NOW_3)
        working = third["working_state"]
        self.assertEqual(working["status"], "clean")
        self.assertEqual(working["files"], empty_files())
        self.assertEqual(working["base"]["subject"], "committed after basic run")
        since = third["since_last_run"]
        self.assertEqual(since["status"], "clean")
        self.assertEqual(since["base"]["run_id"], "0002")
        self.assertEqual(since["files"], empty_files())
        self.assertIn("Git working tree: clean", "\n".join(third["messages"]))
        self.assertIn("Since last run: clean", "\n".join(third["messages"]))
        # The new commit is a formal Git-history round; the earlier uncommitted
        # working state never was one.
        self.assertEqual([item["id"] for item in third["rounds"]], ["01", "02", "03"])

    def test_git_unborn_repository_reports_all_visible_files_as_added(self):
        project = self.root / "unborn"
        project.mkdir()
        git(project, "init", "-q")
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "scripts" / "app.py", "x = 1\ny = 2\n")
        first = run_basic(project, strategy="round-paths", now=NOW)
        working = first["working_state"]
        self.assertTrue(working["available"])
        self.assertEqual(working["status"], "changed")
        self.assertEqual(working["base"]["kind"], "head")
        self.assertIsNone(working["base"]["ref"])
        self.assertEqual(
            working["files"],
            {
                "added": ["notes/round-01.md", "notes/round-02.md", "scripts/app.py"],
                "modified": [],
                "removed": [],
                "renamed": [],
            },
        )
        self.assertEqual(working["code"], {"changed_files": 1, "added_lines": 2, "removed_lines": 0})
        self.assertTrue(any("no HEAD commit" in note for note in working["notes"]))
        self.assertEqual(first["since_last_run"]["status"], "baseline_established")

        second = run_basic(project, strategy="round-paths", now=NOW_2)
        self.assertEqual(second["since_last_run"]["status"], "clean")
        self.assertEqual(second["working_state"]["status"], "changed")
        self.assertEqual(second["working_state"]["files"]["added"], working["files"]["added"])

    def test_git_custom_visible_state_dir_is_excluded(self):
        project = make_git_project(self.root)
        state = project / "state"
        first = run_basic(
            project, strategy="git", now=NOW, state_dir=state, table_keys=["id"]
        )
        self.assertEqual(first["working_state"]["status"], "clean")
        snapshot = read_json(state / "basic" / "baseline" / "snapshot.json")
        self.assertFalse(any(entry["path"].startswith("state/") for entry in snapshot["files"]))
        second = run_basic(
            project, strategy="git", now=NOW_2, state_dir=state, table_keys=["id"]
        )
        working = second["working_state"]
        self.assertEqual(working["status"], "clean")
        self.assertEqual(working["files"], empty_files())
        self.assertTrue(any("Excluded from working-state comparison" in note for note in working["notes"]))
        self.assertEqual(second["since_last_run"]["status"], "clean")
        self.assertFalse((project / ".roundweft").exists())

    def test_git_hidden_and_sensitive_paths_are_excluded(self):
        project = self.root / "git-filtered"
        project.mkdir()
        git(project, "init", "-q")
        write(project / "notes" / "round-01.md", "# R1\n")
        write(project / "results" / "main.csv", "id,value\na,1\n")
        write(project / ".env", "SECRET_TOKEN=abc123\n")
        write(project / "credentials.json", '{"password": "CRED_SECRET"}\n')
        git(project, "add", "-A")
        git(project, "commit", "-q", "-m", "round 01")
        write(project / "notes" / "round-02.md", "# R2\n")
        write(project / "results" / "main.csv", "id,value\na,2\n")
        git(project, "add", "-A")
        git(project, "commit", "-q", "-m", "round 02")
        first = run_basic(project, strategy="git", now=NOW, table_keys=["id"])
        self.assertEqual(first["working_state"]["status"], "clean")
        self.assertEqual(first["since_last_run"]["status"], "baseline_established")
        snapshot_text = (
            project / ".roundweft" / "basic" / "baseline" / "snapshot.json"
        ).read_text(encoding="utf-8")
        self.assertNotIn("credentials.json", snapshot_text)
        self.assertNotIn(".env", snapshot_text)

        write(project / ".env", "SECRET_TOKEN=changed\n")
        write(project / "credentials.json", '{"password": "CRED_SECRET_2"}\n')
        write(project / "secrets.json", '{"token": "NEW_SECRET"}\n')
        second = run_basic(project, strategy="git", now=NOW_2, table_keys=["id"])
        working = second["working_state"]
        self.assertTrue(working["available"])
        self.assertEqual(working["status"], "clean")
        self.assertEqual(working["files"], empty_files())
        self.assertTrue(any("Excluded from working-state comparison" in note for note in working["notes"]))
        self.assertEqual(second["since_last_run"]["status"], "clean")
        observations_text = (
            project / ".roundweft" / "basic" / "observations.json"
        ).read_text(encoding="utf-8")
        for secret in ("SECRET_TOKEN", "CRED_SECRET", "NEW_SECRET", "secrets.json", "credentials.json"):
            self.assertNotIn(secret, observations_text)

    def test_table_keys_are_forwarded_to_git_round_observations(self):
        project = make_git_project(self.root)
        declared = run_basic(project, strategy="git", now=NOW, table_keys=["group"])
        declared_table = next(
            table
            for table in declared["observations"]["rounds"][-1]["tables"]
            if table["path"] == "results/main.csv"
        )
        self.assertEqual(declared_table["matching"]["mode"], "declared_key")
        self.assertEqual(declared_table["matching"]["key_source"], "declared")
        self.assertEqual(declared_table["matching"]["key_columns"], ["group"])
        self.assertEqual(declared_table["changed_rows"], 1)
        self.assertEqual(declared_table["changed_fields"], ["estimate"])

        inferred_run = run_basic(project, strategy="git", now=NOW_2)
        inferred_table = next(
            table
            for table in inferred_run["observations"]["rounds"][-1]["tables"]
            if table["path"] == "results/main.csv"
        )
        self.assertEqual(inferred_table["matching"]["mode"], "inferred_key")
        self.assertEqual(inferred_table["matching"]["key_source"], "inferred")
        self.assertEqual(inferred_table["matching"]["key_columns"], ["id"])
        self.assertEqual(inferred_table["changed_rows"], 1)
        self.assertEqual(inferred_table["changed_fields"], ["estimate"])

    def test_git_working_state_reorder_only_is_not_numeric(self):
        project = make_git_project(self.root)
        self.run_project(project)
        write(
            project / "results" / "main.csv",
            "id,group,estimate\nr2,g2,0.38\nr1,g1,0.45\n",
        )
        second = self.run_project(project, now=NOW_2)
        working = second["working_state"]
        self.assertEqual(working["status"], "changed")
        self.assertEqual(working["files"]["modified"], ["results/main.csv"])
        table = working["tables"][0]
        self.assertEqual(table["changed_rows"], 0)
        self.assertIs(table["matching"]["order_changed"], True)
        self.assertEqual(table["changed_fields"], [])
        self.assertEqual(
            working["summary"]["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0}
        )
        self.assertEqual(
            working["summary"]["table_change_totals"],
            {"changed_rows": 0, "rows_added": 0, "rows_removed": 0},
        )
        self.assertTrue(any("changed row order only" in note for note in working["notes"]))
        self.assertEqual(
            second["since_last_run"]["summary"]["numeric_change_totals"],
            {"tables": 0, "rows": 0, "fields": 0},
        )


if __name__ == "__main__":
    unittest.main()
