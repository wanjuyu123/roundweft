"""Unmapped documentation risk signals in the monitor state machine (v0.0.11)."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from roundweft.monitor import run_monitor
from tests.test_monitor import (
    AUDITOR,
    HAS_GIT,
    NOW1,
    NOW2,
    ROOT,
    MonitorTestCase,
    git,
    load_json,
    run_count,
    write,
)

CLEAN_README = "# Synthetic project\n\nThis is a synthetic project for interface tests.\n"
LEAK_README = (
    "# Synthetic project\n\n"
    "This is a synthetic project for interface tests.\n\n"
    "Due to sample leakage, the baseline conclusion is withdrawn.\n"
)
MEDIUM_README = (
    "# Synthetic project\n\n"
    "This is a synthetic project for interface tests.\n\n"
    "This is a limitation of the pilot and the estimate may be wrong.\n"
)
TYPO_README = "# Synthetic project\n\nThis is a synthethic project for intreface tests.\n"


@unittest.skipUnless(HAS_GIT, "git is not available")
class MonitorRiskyDocsTests(MonitorTestCase):
    def prepare(self):
        fixture = self.make_project()
        project = fixture["project"]
        write(project / "README.md", CLEAN_README)
        first = run_monitor(
            project, runner=self.runner, strategy="git", now=NOW1
        )
        self.assertEqual(first["status"], "audited")
        self.assertEqual(run_count(self.counter), 1)
        return project

    def test_high_risk_readme_is_disclosed_but_default_still_reuses(self):
        project = self.prepare()
        write(project / "README.md", LEAK_README)
        second = run_monitor(project, runner=None, strategy="git", now=NOW2)
        self.assertEqual(second["status"], "reused")
        self.assertEqual(second["exit_code"], 0)
        self.assertEqual(run_count(self.counter), 1)
        impact = second["monitor_info"]["change_impact"]
        self.assertFalse(impact["model_called"])
        self.assertEqual(impact["mode"], "reuse_with_ignored_changes")
        self.assertFalse(impact["documentation_reaudit"])
        signals = impact["documentation_signals"]
        self.assertEqual(len(signals), 1)
        signal = signals[0]
        self.assertEqual(signal["path"], "README.md")
        self.assertEqual(signal["severity"], "high")
        self.assertIn("sample leakage", signal["terms"])
        self.assertIn("withdrawn", signal["terms"])
        self.assertEqual(signal["matched_lines"][0]["line"], 5)
        self.assertIn("sample leakage", signal["matched_lines"][0]["text"])
        self.assertTrue(
            any(
                "unmapped documentation changed with review terms" in line
                and "sample leakage" in line
                for line in second["messages"]
            )
        )
        self.assertTrue(
            any(
                "The semantic audit was not updated" in line
                for line in second["messages"]
            )
        )
        run_json = load_json(project / ".roundweft" / "runs" / "0002" / "run.json")
        self.assertEqual(
            run_json["change_impact"]["documentation_signals"][0]["severity"], "high"
        )
        impact_json = load_json(
            project / ".roundweft" / "runs" / "0002" / "impact.json"
        )
        self.assertEqual(
            impact_json["analysis"]["documentation_signals"][0]["path"], "README.md"
        )
        report_html = (
            project / ".roundweft" / "runs" / "0002" / "report.html"
        ).read_text(encoding="utf-8")
        self.assertIn("sample leakage", report_html)
        self.assertIn("README.md", report_html)

    def test_plain_typo_fix_produces_no_risk_signal_or_warning(self):
        project = self.prepare()
        write(project / "README.md", TYPO_README)
        second = run_monitor(project, runner=None, strategy="git", now=NOW2)
        self.assertEqual(second["status"], "reused")
        self.assertEqual(run_count(self.counter), 1)
        impact = second["monitor_info"]["change_impact"]
        self.assertFalse(impact["model_called"])
        self.assertEqual(impact["documentation_signals"], [])
        self.assertEqual(impact["documentation_signal_counts"]["total"], 0)
        self.assertFalse(
            any(
                "changed with review terms" in line for line in second["messages"]
            )
        )

    def test_medium_risk_readme_is_a_warning_without_a_model_call(self):
        project = self.prepare()
        write(project / "README.md", MEDIUM_README)
        second = run_monitor(project, runner=None, strategy="git", now=NOW2)
        self.assertEqual(second["status"], "reused")
        self.assertEqual(run_count(self.counter), 1)
        impact = second["monitor_info"]["change_impact"]
        self.assertFalse(impact["model_called"])
        self.assertEqual(impact["documentation_signals"][0]["severity"], "medium")
        self.assertTrue(
            any(
                "changed with review terms" in line for line in second["messages"]
            )
        )

    def test_reaudit_flag_forces_full_audit_for_high_risk_readme(self):
        project = self.prepare()
        write(project / "README.md", LEAK_README)
        second = run_monitor(
            project,
            runner=self.runner,
            strategy="git",
            now=NOW2,
            reaudit_risky_docs=True,
        )
        self.assertEqual(second["status"], "audited")
        self.assertEqual(run_count(self.counter), 2)
        impact = second["monitor_info"]["change_impact"]
        self.assertTrue(impact["model_called"])
        self.assertEqual(impact["mode"], "full_reaudit")
        self.assertEqual(impact["impact_mode"], "full")
        self.assertTrue(impact["documentation_reaudit"])
        self.assertEqual(impact["reused_round_ids"], [])
        self.assertEqual(impact["reaudited_round_ids"], ["01", "02"])
        self.assertEqual(impact["documentation_signals"][0]["severity"], "high")
        self.assertTrue(
            any(
                "--reaudit-risky-docs forced a full semantic re-audit" in line
                for line in second["messages"]
            )
        )
        self.assertTrue(
            any(
                "Model call: yes" in line and "reaudit-risky-docs" in line
                for line in second["messages"]
            )
        )
        run_json = load_json(project / ".roundweft" / "runs" / "0002" / "run.json")
        self.assertTrue(run_json["change_impact"]["documentation_reaudit"])
        self.assertEqual(run_json["change_impact"]["mode"], "full_reaudit")

    def test_reaudit_flag_overrides_incremental_for_high_risk_readme(self):
        project = self.prepare()
        write(project / "README.md", LEAK_README)
        write(
            project / "notes" / "round-03.md",
            "# Round 03 - Extension\n\nA new synthetic round.\n",
        )
        # Commit only the new round source. The README edit stays in the working
        # tree as an unmapped, ignored documentation change.
        git(project, "add", "notes/round-03.md")
        git(project, "commit", "-qm", "round three: extension")
        second = run_monitor(
            project,
            runner=self.runner,
            strategy="git",
            now=NOW2,
            reaudit_risky_docs=True,
        )
        self.assertEqual(second["status"], "audited")
        self.assertEqual(run_count(self.counter), 2)
        impact = second["monitor_info"]["change_impact"]
        self.assertEqual(impact["mode"], "full_reaudit")
        self.assertEqual(second["monitor_info"]["new_round_ids"], ["03"])
        self.assertFalse(impact["incremental_audit"])
        self.assertTrue(impact["documentation_reaudit"])
        self.assertTrue(
            any("instead of an incremental delta" in line for line in second["messages"])
        )

    def test_reaudit_flag_on_clean_docs_still_reuses(self):
        project = self.prepare()
        write(project / "README.md", TYPO_README)
        second = run_monitor(
            project,
            runner=None,
            strategy="git",
            now=NOW2,
            reaudit_risky_docs=True,
        )
        self.assertEqual(second["status"], "reused")
        self.assertEqual(run_count(self.counter), 1)
        impact = second["monitor_info"]["change_impact"]
        self.assertFalse(impact["model_called"])
        self.assertFalse(impact["documentation_reaudit"])
        self.assertEqual(impact["documentation_signals"], [])

    def test_reaudit_flag_does_not_force_model_call_for_medium_only_docs(self):
        project = self.prepare()
        write(project / "README.md", MEDIUM_README)
        second = run_monitor(
            project,
            runner=None,
            strategy="git",
            now=NOW2,
            reaudit_risky_docs=True,
        )
        self.assertEqual(second["status"], "reused")
        self.assertEqual(run_count(self.counter), 1)
        impact = second["monitor_info"]["change_impact"]
        self.assertFalse(impact["model_called"])
        self.assertFalse(impact["documentation_reaudit"])
        self.assertEqual(impact["documentation_signals"][0]["severity"], "medium")
        self.assertTrue(
            any(
                "changed with review terms" in line for line in second["messages"]
            )
        )

    def test_reaudit_flag_rejects_check_only_and_dry_run(self):
        project = self.prepare()
        for kwargs in ({"check_only": True}, {"dry_run": True}):
            with self.assertRaisesRegex(ValueError, "reaudit_risky_docs"):
                run_monitor(
                    project,
                    runner=None,
                    strategy="git",
                    now=NOW2,
                    reaudit_risky_docs=True,
                    **kwargs,
                )

    def test_cli_reaudit_flag_reaches_monitor(self):
        project = self.prepare()
        write(project / "README.md", LEAK_README)
        result = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-m",
                "roundweft",
                "monitor",
                str(project),
                "--round-strategy",
                "git",
                "--reaudit-risky-docs",
                "--runner",
                sys.executable,
                str(AUDITOR),
                "--request",
                "{request}",
                "--output",
                "{output}",
                "--counter",
                str(self.counter),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--reaudit-risky-docs forced a full semantic re-audit", result.stdout)
        self.assertIn("Model call: yes", result.stdout)
        self.assertEqual(run_count(self.counter), 2)
        run_json = load_json(project / ".roundweft" / "runs" / "0002" / "run.json")
        self.assertEqual(run_json["change_impact"]["mode"], "full_reaudit")
        self.assertTrue(run_json["change_impact"]["documentation_reaudit"])


if __name__ == "__main__":
    unittest.main()
