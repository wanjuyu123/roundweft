"""Change-impact decisions in the monitor state machine (v0.0.10)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from roundweft.monitor import run_monitor
from tests.test_monitor import (
    NOW1,
    NOW2,
    NOW3,
    MonitorTestCase,
    load_json,
    run_count,
    write,
)


class MonitorImpactTests(MonitorTestCase):
    def test_unmapped_readme_change_reuses_audit_without_model_call(self):
        fixture = self.make_project()
        project = fixture["project"]
        first = run_monitor(
            project,
            runner=self.runner,
            strategy="round-paths",
            now=NOW1,
        )
        self.assertEqual(first["status"], "audited")
        self.assertEqual(run_count(self.counter), 1)
        audit1 = (project / ".roundweft" / "runs" / "0001" / "audit.json").read_bytes()
        state_dir = project / ".roundweft"

        write(
            project / "README.md",
            "# Synthetic project\n\nUpdated reading notes that are not cited evidence.\n",
        )
        second = run_monitor(project, runner=None, strategy="round-paths", now=NOW2)
        self.assertEqual(second["status"], "reused")
        self.assertEqual(second["exit_code"], 0)
        self.assertEqual(run_count(self.counter), 1)
        impact = second["monitor_info"]["change_impact"]
        self.assertEqual(impact["mode"], "reuse_with_ignored_changes")
        self.assertFalse(impact["model_called"])
        self.assertEqual(impact["changed_files"], ["README.md"])
        self.assertEqual(
            [item["path"] for item in impact["ignored_changes"]], ["README.md"]
        )
        self.assertTrue(impact["reused_claim_ids"])
        self.assertEqual(second["monitor_info"]["changed_files"], ["README.md"])
        self.assertEqual(load_json(state_dir / "state.json")["last_audit"]["run_id"], "0001")
        self.assertEqual(
            (state_dir / "runs" / "0001" / "audit.json").read_bytes(), audit1
        )
        self.assertTrue((state_dir / "runs" / "0002" / "impact.json").is_file())
        run_json = load_json(state_dir / "runs" / "0002" / "run.json")
        self.assertEqual(run_json["change_impact"]["mode"], "reuse_with_ignored_changes")
        self.assertFalse(run_json["change_impact"]["model_called"])
        self.assertTrue(
            any("without calling the runner" in line for line in second["messages"])
        )
        self.assertTrue(
            any(line.startswith("Model call: no") for line in second["messages"])
        )
        pack = load_json(state_dir / "runs" / "0002" / "snapshot" / "pack.json")
        self.assertIn("README.md", {entry["path"] for entry in pack["files"]})

    def test_readme_change_plus_new_round_stays_incremental(self):
        fixture = self.make_project()
        project = fixture["project"]
        run_monitor(project, runner=self.runner, strategy="round-paths", now=NOW1)
        write(project / "README.md", "# Updated notes\n")
        write(
            project / "notes" / "round-03.md",
            "# Round 03 - Extension\n\nA new synthetic follow-up.\n",
        )
        second = run_monitor(
            project, runner=self.runner, strategy="round-paths", now=NOW2
        )
        self.assertEqual(second["status"], "audited")
        self.assertEqual(run_count(self.counter), 2)
        self.assertTrue(second["monitor_info"]["incremental_audit"])
        self.assertEqual(second["monitor_info"]["new_round_ids"], ["03"])
        impact = second["monitor_info"]["change_impact"]
        self.assertEqual(impact["mode"], "incremental")
        self.assertTrue(impact["model_called"])
        self.assertEqual(impact["reused_round_ids"], ["01", "02"])
        self.assertEqual(impact["reaudited_round_ids"], ["03"])
        self.assertEqual(
            sorted(item["path"] for item in impact["ignored_changes"]), ["README.md"]
        )
        self.assertTrue(
            any("Incremental audit: reused 2 prior round(s)" in line for line in second["messages"])
        )

    def test_changed_cited_result_triggers_full_reaudit_and_reports_claims(self):
        fixture = self.make_project()
        project = fixture["project"]
        run_monitor(project, runner=self.runner, strategy="round-paths", now=NOW1)
        write(project / "results.csv", "metric,value\nestimate,0.11\n")
        second = run_monitor(
            project, runner=self.runner, strategy="round-paths", now=NOW2
        )
        self.assertEqual(second["status"], "audited")
        self.assertFalse(second["monitor_info"]["incremental_audit"])
        self.assertEqual(run_count(self.counter), 2)
        impact = second["monitor_info"]["change_impact"]
        self.assertEqual(impact["mode"], "full_reaudit")
        self.assertTrue(impact["model_called"])
        self.assertEqual(impact["changed_files"], ["results.csv"])
        self.assertEqual(impact["reused_round_ids"], [])
        self.assertEqual(impact["reaudited_round_ids"], ["01", "02"])
        self.assertIn(
            "results.csv",
            [item["path"] for item in impact["relevant_changes"]],
        )
        self.assertTrue(impact["affected_claim_ids"])
        self.assertTrue(
            any(line.startswith("Model call: yes") for line in second["messages"])
        )

    def test_strict_impact_forces_full_audit_for_readme_change(self):
        fixture = self.make_project()
        project = fixture["project"]
        run_monitor(project, runner=self.runner, strategy="round-paths", now=NOW1)
        write(project / "README.md", "# Updated notes\n")
        second = run_monitor(
            project,
            runner=self.runner,
            strategy="round-paths",
            now=NOW2,
            strict_impact=True,
        )
        self.assertEqual(second["status"], "audited")
        self.assertTrue(second["monitor_info"]["change_impact"]["model_called"])
        self.assertEqual(second["monitor_info"]["change_impact"]["mode"], "full_reaudit")
        self.assertEqual(run_count(self.counter), 2)

    def test_strict_impact_still_reuses_when_nothing_changed(self):
        fixture = self.make_project()
        project = fixture["project"]
        first = run_monitor(
            project, runner=self.runner, strategy="round-paths", now=NOW1
        )
        self.assertEqual(first["status"], "audited")
        second = run_monitor(
            project,
            runner=None,
            strategy="round-paths",
            now=NOW2,
            strict_impact=True,
        )
        self.assertEqual(second["status"], "reused")
        self.assertEqual(run_count(self.counter), 1)
        self.assertFalse(second["monitor_info"]["change_impact"]["model_called"])
        self.assertEqual(second["monitor_info"]["change_impact"]["mode"], "reuse_no_change")

    def test_modified_round_source_readme_requires_full_audit(self):
        fixture = self.make_project()
        project = fixture["project"]
        write(
            project / "README.md",
            "# Round notes\n\nInitial recorded summary.\n",
        )
        rounds_file = self.root / "rounds.json"
        rounds_file.write_text(
            json.dumps(
                [
                    {"id": "01", "paths": ["results.csv", "README.md"]},
                    {"id": "02", "paths": ["notes/round-01.md", "notes/round-02.md"]},
                ]
            ),
            encoding="utf-8",
        )
        run_monitor(
            project,
            runner=self.runner,
            strategy="round-paths",
            rounds_file=rounds_file,
            now=NOW1,
        )
        write(project / "README.md", "# Round notes\n\nChanged recorded summary.\n")
        second = run_monitor(
            project,
            runner=self.runner,
            strategy="round-paths",
            rounds_file=rounds_file,
            now=NOW2,
        )
        self.assertEqual(second["status"], "audited")
        self.assertEqual(run_count(self.counter), 2)
        impact = second["monitor_info"]["change_impact"]
        self.assertEqual(impact["mode"], "full_reaudit")
        self.assertEqual(impact["changed_files"], ["README.md"])
        self.assertIn(
            "README.md",
            [item["path"] for item in impact["relevant_changes"]],
        )
        self.assertFalse(second["monitor_info"]["incremental_audit"])


if __name__ == "__main__":
    unittest.main()
