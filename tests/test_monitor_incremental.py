"""Monitor integration for append-only incremental audits."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.monitor import run_monitor
from tests.test_monitor import (
    NOW1,
    NOW2,
    MonitorTestCase,
    commit_all,
    load_json,
    run_count,
    write,
)

ROOT = Path(__file__).resolve().parents[1]
INCREMENTAL_AUDITOR = ROOT / "tests" / "fixtures" / "incremental_auditor.py"


class MonitorIncrementalTests(MonitorTestCase):
    def setUp(self):
        super().setUp()
        self.incremental_counter = self.root / "incremental-counter.log"
        self.incremental_runner = [
            sys.executable,
            str(INCREMENTAL_AUDITOR),
            "--request",
            "{request}",
            "--output",
            "{output}",
            "--counter",
            str(self.incremental_counter),
        ]

    def _add_round(self, project: Path, number: str) -> str:
        write(
            project / "notes" / f"round-{number}.md",
            f"# Round {number} — Incremental follow-up\n\n"
            "A synthetic follow-up round for the incremental audit test.\n",
        )
        return commit_all(project, f"round {number}: incremental follow-up")

    def test_new_round_reuses_prior_audit_and_only_audits_the_suffix(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"

        first = run_monitor(
            project, runner=self.incremental_runner, now=NOW1
        )
        self.assertEqual(first["status"], "audited")
        self.assertFalse(first["monitor_info"]["incremental_audit"])
        self.assertEqual(
            first["monitor_info"]["reused_round_ids"],
            [],
        )
        first_report = (Path(first["run_dir"]) / "report.html").read_bytes()
        first_audit = load_json(Path(first["run_dir"]) / "audit.json")
        self.assertEqual([item["id"] for item in first_audit["rounds"]], ["01", "02"])
        self.assertEqual(run_count(self.incremental_counter), 1)

        self._add_round(project, "03")
        second = run_monitor(
            project, runner=self.incremental_runner, now=NOW2
        )
        self.assertEqual(second["status"], "audited")
        info = second["monitor_info"]
        self.assertTrue(info["incremental_audit"])
        self.assertEqual(info["reused_round_ids"], ["01", "02"])
        self.assertEqual(info["new_round_ids"], ["03"])
        self.assertEqual(run_count(self.incremental_counter), 2)
        self.assertEqual(
            [item["id"] for item in second["audit"]["rounds"]], ["01", "02", "03"]
        )
        # Prior rounds are preserved verbatim; only the suffix is audited.
        self.assertEqual(
            second["audit"]["rounds"][:2], first_audit["rounds"]
        )
        self.assertTrue(
            any(
                "Incremental audit: reused 2 prior round(s); audited only new round(s) 03."
                in message
                for message in second["messages"]
            )
        )
        self.assertTrue(
            any("New round(s): 03" in message for message in second["messages"])
        )
        self.assertEqual(
            (state_dir / "runs" / "0001" / "report.html").read_bytes(), first_report
        )
        task = Path(second["run_dir"]) / "task"
        self.assertTrue((task / "previous-audit.json").is_file())
        self.assertTrue((task / "delta-context.json").is_file())
        self.assertIn(
            "delta_version",
            (task / "request.json").read_text(encoding="utf-8"),
        )
        second_audit = second["audit"]
        self.assertEqual(
            second_audit["envelope"]["round_ids"], ["01", "02", "03"]
        )
        state = load_json(state_dir / "state.json")
        self.assertEqual(state["last_audit"]["run_id"], "0002")
        self.assertEqual(
            load_json(Path(second["run_dir"]) / "run.json")["incremental_audit"],
            True,
        )

    def test_changed_prior_file_forces_full_reaudit(self):
        fixture = self.make_project()
        project = fixture["project"]
        first = run_monitor(
            project, runner=self.incremental_runner, now=NOW1
        )
        self.assertEqual(first["status"], "audited")

        write(project / "results.csv", "metric,value\nestimate,0.85\n")
        self._add_round(project, "03")
        second = run_monitor(
            project, runner=self.incremental_runner, now=NOW2
        )
        self.assertEqual(second["status"], "audited")
        info = second["monitor_info"]
        self.assertFalse(info["incremental_audit"])
        self.assertEqual(info["reused_round_ids"], [])
        self.assertEqual(run_count(self.incremental_counter), 2)
        self.assertTrue(
            any("Full re-audit" in message for message in second["messages"])
        )
        self.assertEqual(
            [item["id"] for item in second["audit"]["rounds"]], ["01", "02", "03"]
        )


if __name__ == "__main__":
    unittest.main()
