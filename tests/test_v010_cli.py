"""CLI integration for v0.0.10 material scope, storage, and history checks."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDITOR = ROOT / "tests" / "fixtures" / "monitor_auditor.py"


def run_cli(*args: object):
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "roundweft", *[str(a) for a in args]],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )


def monotone_project(root: Path, *, with_raw: bool = False):
    project = root / "research"
    (project / "notes").mkdir(parents=True)
    (project / "notes" / "round-01.md").write_text(
        "# Round 01 - Pilot\n\nInitial synthetic record.\n", encoding="utf-8"
    )
    (project / "notes" / "round-02.md").write_text(
        "# Round 02 - Follow-up\n\nSynthetic follow-up.\n", encoding="utf-8"
    )
    (project / "results.csv").write_text(
        "metric,value\nestimate,0.42\n", encoding="utf-8"
    )
    if with_raw:
        (project / "data").mkdir()
        (project / "data" / "raw.csv").write_text(
            "id,value\n" + "".join(f"{index},0.5\n" for index in range(120000)),
            encoding="utf-8",
        )
    runner = [
        "--runner",
        sys.executable,
        AUDITOR,
        "--request",
        "{request}",
        "--output",
        "{output}",
    ]
    return project, runner


class MaterialScopeCliTests(unittest.TestCase):
    def test_research_profile_copies_evidence_and_indexes_large_unmapped_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, runner = monotone_project(root, with_raw=True)
            raw_size = (project / "data" / "raw.csv").stat().st_size
            self.assertGreater(raw_size, 1024 * 1024)
            result = run_cli(
                "monitor",
                project,
                "--scope-profile",
                "research",
                "--scope-budget-mb",
                "1",
                *runner,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Material profile: research", result.stdout)
            self.assertIn("Indexed-only:", result.stdout)
            self.assertIn("Material scope: research", result.stdout)
            pack = json.loads(
                (
                    project
                    / ".roundweft"
                    / "runs"
                    / "0001"
                    / "snapshot"
                    / "pack.json"
                ).read_text(encoding="utf-8")
            )
            files = {entry["path"] for entry in pack["files"]}
            self.assertIn("notes/round-01.md", files)
            self.assertIn("results.csv", files)
            self.assertNotIn("data/raw.csv", files)
            scope = pack["material_scope"]
            self.assertEqual(scope["profile_used"], "research")
            self.assertEqual(scope["profile_requested"], "research")
            indexed = {entry["path"]: entry for entry in scope["indexed_files"]}
            self.assertIn("data/raw.csv", indexed)
            self.assertIn("budget_limit", indexed["data/raw.csv"]["reason"])
            self.assertFalse(
                (project / ".roundweft" / "runs" / "0001" / "snapshot" / "files" / "data" / "raw.csv").exists()
            )
            run_json = json.loads(
                (
                    project / ".roundweft" / "runs" / "0001" / "run.json"
                ).read_text(encoding="utf-8")
            )
            summary = run_json["monitor_info"]["snapshot"]["material_scope"]
            self.assertEqual(summary["profile_used"], "research")
            self.assertGreaterEqual(summary["indexed_files_count"], 1)
            self.assertEqual(summary["selected_files"], 3)

            unchanged = run_cli(
                "monitor",
                project,
                "--scope-profile",
                "research",
                "--scope-budget-mb",
                "1",
            )
            self.assertEqual(unchanged.returncode, 0, unchanged.stderr)
            self.assertIn("Reused run 0002", unchanged.stdout)


class StorageCliTests(unittest.TestCase):
    def test_storage_usage_and_verify_detect_tampered_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, runner = monotone_project(root)
            first = run_cli("monitor", project, *runner)
            self.assertEqual(first.returncode, 0, first.stderr)
            state = project / ".roundweft"

            usage = run_cli("storage", project, "--json")
            self.assertEqual(usage.returncode, 0, usage.stderr)
            data = json.loads(usage.stdout)
            self.assertTrue(data["state_exists"])
            self.assertEqual(data["summary"]["runs"], 1)
            self.assertEqual(data["summary"]["snapshots_retained"], 1)
            self.assertIsInstance(data["summary"]["hardlink_supported"], bool)

            verified = run_cli("storage", project, "--verify")
            self.assertEqual(verified.returncode, 0, verified.stderr)
            self.assertIn("Storage verification: OK", verified.stdout)
            self.assertIn("Audits: 1 valid of 1 checked", verified.stdout)

            tampered = state / "runs" / "0001" / "snapshot" / "files" / "results.csv"
            tampered.write_text("metric,value\nestimate,-0.99\n", encoding="utf-8")
            bad = run_cli("storage", project, "--verify")
            self.assertEqual(bad.returncode, 1)
            self.assertIn("Storage verification: FAILED", bad.stdout)
            self.assertIn("corrupt", bad.stdout.lower())

    def test_prune_cli_keeps_history_metadata_and_monitor_can_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, runner = monotone_project(root)
            first = run_cli("monitor", project, *runner)
            self.assertEqual(first.returncode, 0, first.stderr)
            for _ in range(2):
                reused = run_cli("monitor", project)
                self.assertEqual(reused.returncode, 0, reused.stderr)
            state = project / ".roundweft"

            plan = run_cli("storage", project, "--prune-keep", "1")
            self.assertEqual(plan.returncode, 0, plan.stderr)
            self.assertIn("plan only", plan.stdout)
            self.assertTrue((state / "runs" / "0001" / "snapshot" / "files").is_dir())
            self.assertFalse((state / "retention.json").exists())

            applied = run_cli("storage", project, "--prune-keep", "1", "--apply", "--json")
            self.assertEqual(applied.returncode, 0, applied.stderr)
            plan_data = json.loads(applied.stdout)
            self.assertTrue(plan_data["applied"])
            self.assertIn("0002", plan_data["newly_pruned_run_ids"])
            self.assertTrue((state / "retention.json").is_file())
            self.assertTrue((state / "runs" / "0001" / "snapshot" / "files").is_dir())
            self.assertTrue((state / "runs" / "0001" / "audit.json").is_file())
            self.assertTrue((state / "runs" / "0002" / "audit.json").is_file())
            self.assertTrue((state / "runs" / "0002" / "report.html").is_file())
            self.assertTrue((state / "runs" / "0002" / "snapshot" / "pack.json").is_file())
            self.assertFalse((state / "runs" / "0002" / "snapshot" / "files").exists())
            self.assertTrue((state / "runs" / "0003" / "snapshot" / "files").is_dir())

            verify = run_cli("storage", project, "--verify")
            self.assertEqual(verify.returncode, 0, verify.stderr)
            self.assertIn("Storage verification: OK", verify.stdout)
            self.assertIn("pruned metadata-only: 1", verify.stdout)

            after = run_cli("monitor", project)
            self.assertEqual(after.returncode, 0, after.stderr)
            self.assertIn("Reused run 0004", after.stdout)

    def test_monitor_verify_history_stops_on_tampered_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, runner = monotone_project(root)
            first = run_cli("monitor", project, *runner)
            self.assertEqual(first.returncode, 0, first.stderr)
            state = project / ".roundweft"
            tampered = state / "runs" / "0001" / "snapshot" / "files" / "results.csv"
            tampered.write_text("metric,value\nestimate,-0.99\n", encoding="utf-8")
            failed = run_cli("monitor", project, "--verify-history")
            self.assertEqual(failed.returncode, 1)
            self.assertIn("historical state verification failed", failed.stderr)
            self.assertFalse((state / "runs" / "0002").exists())


if __name__ == "__main__":
    unittest.main()
