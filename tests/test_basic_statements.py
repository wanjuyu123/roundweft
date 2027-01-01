"""Integration tests for Basic explicit-statement changes (v0.0.13)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roundweft import statements
from roundweft.basic_mode import run_basic

ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-12-30T12:00:00Z"
NOW_2 = "2026-12-31T12:00:00Z"
NOW_3 = "2027-01-01T12:00:00Z"
NOW_4 = "2027-01-02T12:00:00Z"

OLD_NOTE = """# Round 01

## Research question
RQ1: Does the treatment improve the outcome?

## Hypothesis
H1: The treatment has a positive effect on the outcome.

## Method
M1: We estimate the model using OLS.

## Conclusion
C1: The evidence supports the hypothesis.

## Evidence citation
E1: Table 2 reports the main estimate.
"""

NEW_NOTE = """# Round 01

## Research question
RQ1: Does the treatment improve the outcome?

## Hypothesis
H1: The treatment has a negative effect on the outcome.

## Method
M1: We estimate the model using IV.

## Conclusion
C1: The evidence does not support the hypothesis.

## Evidence citation
E1: Table 3 reports the main estimate.
"""


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def git(root: Path, *args: object) -> subprocess.CompletedProcess[str]:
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
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(str(a) for a in args)} failed: {result.stderr}")
    return result


def make_git_project(root: Path, name: str = "git-statements") -> Path:
    project = root / name
    project.mkdir(parents=True)
    git(project, "init", "-q")
    write(project / "notes" / "round-01.md", OLD_NOTE)
    write(project / "results" / "main.csv", "id,estimate\nr1,0.42\n")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "round 01")
    write(project / "notes" / "round-01.md", NEW_NOTE)
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "round 02")
    return project


def make_nongit_project(root: Path, name: str = "plain-statements") -> Path:
    project = root / name
    write(project / "notes" / "round-01.md", OLD_NOTE)
    write(project / "notes" / "round-02.md", "# Round 02\n\nFollow-up notes.\n")
    write(project / "results" / "main.csv", "id,estimate\nr1,0.42\n")
    return project


def run_cli(*args: object):
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "roundweft", *[str(arg) for arg in args]],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )


class BasicGitStatementTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_adjacent_git_versions_change_all_five_label_kinds(self):
        project = make_git_project(self.root)
        result = run_basic(project, strategy="git", now=NOW)
        self.assertEqual(result["status"], "observed")
        observations = result["observations"]
        rounds = observations["rounds"]
        self.assertEqual([item["id"] for item in rounds], ["01", "02"])
        first = rounds[0]["statements"]
        second = rounds[1]["statements"]
        self.assertEqual(first["status"], "not_compared")
        self.assertEqual(first["reason"], "no_baseline")
        self.assertEqual(second["status"], "compared")
        changes = {item.get("id"): item for item in second["changes"]}
        self.assertEqual(changes["H1"]["status"], "modified")
        self.assertEqual(changes["H1"]["changes"][0]["before"], "positive")
        self.assertEqual(changes["H1"]["changes"][0]["after"], "negative")
        self.assertEqual(changes["M1"]["changes"][0]["before"], ["OLS"])
        self.assertEqual(changes["M1"]["changes"][0]["after"], ["IV"])
        self.assertEqual(changes["C1"]["changes"][0]["before"], "supported")
        self.assertEqual(changes["C1"]["changes"][0]["after"], "not_supported")
        self.assertEqual(changes["E1"]["changes"][0]["before"], ["table 2"])
        self.assertEqual(changes["E1"]["changes"][0]["after"], ["table 3"])
        self.assertEqual(
            changes["H1"]["rule"]["source"], "roundweft/statements.py"
        )
        self.assertEqual(
            changes["H1"]["before"]["path"], "notes/round-01.md"
        )
        self.assertEqual(
            changes["H1"]["before"]["version"],
            rounds[0]["source"]["ref"],
        )
        self.assertEqual(
            changes["H1"]["after"]["version"],
            rounds[1]["source"]["ref"],
        )
        self.assertEqual(observations["statement_version"], "0.1")
        self.assertIn("02", observations["statement_summary"]["rounds_with_statement_changes"])

        report = (project / ".roundweft" / "basic" / "report.html").read_text(
            encoding="utf-8"
        )
        self.assertIn('id="explicit-statements"', report)
        self.assertIn("显式陈述变化", report)
        self.assertIn("假设 / Hypothesis", report)
        self.assertIn("roundweft/statements.py", report)
        self.assertIn("negative effect", report)
        self.assertNotIn(str(project.resolve()), report)
        self.assertNotIn("<script", report)
        self.assertNotIn("http://", report)

    def test_uncommitted_working_tree_statements_compare_against_head(self):
        project = self.root / "git-working-tree"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        write(project / "notes" / "round-01.md", OLD_NOTE)
        write(project / "results" / "main.csv", "id,estimate\nr1,0.42\n")
        git(project, "add", "-A")
        git(project, "commit", "-q", "-m", "round 01")
        write(project / "notes" / "summary.md", "# Summary\n\nBaseline.\n")
        git(project, "add", "-A")
        git(project, "commit", "-q", "-m", "round 01 follow-up")
        write(project / "notes" / "round-01.md", NEW_NOTE)
        result = run_basic(project, strategy="git", now=NOW)
        working = result["working_state"]
        self.assertEqual(working["status"], "changed")
        self.assertEqual(working["statements"]["status"], "compared")
        changes = {item.get("id"): item for item in working["statements"]["changes"]}
        self.assertEqual(changes["H1"]["status"], "modified")
        self.assertEqual(
            changes["H1"]["before"]["version"],
            "HEAD:" + working["base"]["ref"][:12],
        )
        self.assertEqual(changes["H1"]["after"]["version"], "working_tree")
        self.assertEqual(
            result["since_last_run"]["statements"]["status"], "not_compared"
        )
        self.assertEqual(
            result["since_last_run"]["statements"]["reason"], "no_baseline"
        )
        report = (project / ".roundweft" / "basic" / "report.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("working_tree", report)
        self.assertIn("notes/round-01.md", report)


class BasicPlainStatementTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def run_project(self, project: Path, now: str = NOW, **kwargs):
        options = {"strategy": "round-paths", "now": now}
        options.update(kwargs)
        return run_basic(project, **options)

    def test_first_baseline_then_change_then_clean_repeat(self):
        project = make_nongit_project(self.root)
        first = self.run_project(project)
        since = first["since_last_run"]
        self.assertEqual(since["status"], "baseline_established")
        self.assertEqual(since["statements"]["status"], "not_compared")
        self.assertEqual(since["statements"]["reason"], "no_baseline")
        self.assertFalse(
            any(ch["status"] == "added" for ch in since["statements"]["changes"])
        )
        for round_item in first["observations"]["rounds"]:
            self.assertEqual(round_item["statements"]["status"], "not_compared")
            self.assertEqual(round_item["statements"]["reason"], "no_baseline")

        clean = self.run_project(project, now=NOW_2)
        self.assertEqual(clean["since_last_run"]["status"], "clean")
        clean_statements = clean["since_last_run"]["statements"]
        self.assertEqual(clean_statements["status"], "compared")
        self.assertEqual(clean_statements["changes"], [])
        self.assertEqual(
            clean_statements["counts"],
            {
                "added": 0,
                "modified": 0,
                "removed": 0,
                "unknown": 0,
                "not_compared": 0,
                "unchanged": 0,
            },
        )

        write(project / "notes" / "round-01.md", NEW_NOTE)
        changed = self.run_project(project, now=NOW_3)
        since = changed["since_last_run"]
        self.assertEqual(since["status"], "changed")
        block = since["statements"]
        self.assertEqual(block["status"], "compared")
        changes = {item.get("id"): item for item in block["changes"]}
        self.assertEqual(changes["H1"]["status"], "modified")
        self.assertEqual(changes["H1"]["before"]["version"], "basic_run:0002")
        self.assertEqual(changes["H1"]["after"]["version"], "working_tree@run:0003")
        self.assertEqual(changes["H1"]["before"]["path"], "notes/round-01.md")
        for item in block["changes"]:
            for side_name in ("before", "after"):
                side = item.get(side_name)
                if isinstance(side, dict) and side.get("path"):
                    self.assertFalse(Path(side["path"]).is_absolute())
        report = (project / ".roundweft" / "basic" / "report.html").read_text(
            encoding="utf-8"
        )
        self.assertNotIn(str(project.resolve()), report)

        clean_again = self.run_project(project, now=NOW_4)
        self.assertEqual(clean_again["since_last_run"]["status"], "clean")
        self.assertEqual(clean_again["since_last_run"]["statements"]["changes"], [])

    def test_old_baseline_without_historical_text_is_not_compared(self):
        project = make_nongit_project(self.root)
        self.run_project(project, now=NOW)
        baseline = project / ".roundweft" / "basic" / "baseline"
        snapshot_path = baseline / "snapshot.json"
        snapshot = read_json(snapshot_path)
        for entry in snapshot["files"]:
            if entry["path"] == "notes/round-01.md":
                obj = entry.get("content_object")
                if obj:
                    obj_path = baseline / "objects" / obj
                    if obj_path.exists():
                        obj_path.unlink()
                entry["content_object"] = None
                entry["content_reason"] = "category_not_copied"
        snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
        write(project / "notes" / "round-01.md", NEW_NOTE)
        second = self.run_project(project, now=NOW_2)
        block = second["since_last_run"]["statements"]
        self.assertEqual(block["status"], "not_compared")
        self.assertEqual(block["reason"], "historical_text_unavailable")
        self.assertEqual(block["changes"][0]["status"], "not_compared")
        self.assertEqual(block["changes"][0]["reason"], "historical_text_unavailable")
        self.assertFalse(
            any(item["status"] == "modified" for item in block["changes"])
        )

    def test_sensitive_paths_are_not_extracted_or_reported(self):
        project = make_nongit_project(self.root)
        secret_marker = "TOP_SECRET_HYPOTHESIS_TEXT"
        write(project / "secrets.json", '{"note": "H1: ' + secret_marker + '"}\n')
        write(project / ".env", "H1=" + secret_marker + "\n")
        self.run_project(project, now=NOW)
        write(project / "notes" / "round-01.md", NEW_NOTE)
        self.run_project(project, now=NOW_2)
        observations_text = (
            project / ".roundweft" / "basic" / "observations.json"
        ).read_text(encoding="utf-8")
        report_text = (
            project / ".roundweft" / "basic" / "report.html"
        ).read_text(encoding="utf-8")
        self.assertNotIn(secret_marker, observations_text)
        self.assertNotIn(secret_marker, report_text)
        snapshot_text = (
            project / ".roundweft" / "basic" / "baseline" / "snapshot.json"
        ).read_text(encoding="utf-8")
        self.assertNotIn("secrets.json", snapshot_text)
        self.assertNotIn(".env", snapshot_text)
        self.assertIn("H1", observations_text)  # visible labelled statement is recorded

    def test_truncated_changed_text_is_not_compared(self):
        project = make_nongit_project(self.root)
        self.run_project(project, now=NOW)
        write(project / "notes" / "round-01.md", NEW_NOTE)
        with mock.patch.object(statements, "MAX_ENTRIES_PER_FILE", 1):
            second = self.run_project(project, now=NOW_2)
        block = second["since_last_run"]["statements"]
        self.assertEqual(block["status"], "not_compared")
        self.assertEqual(block["reason"], "truncated_source")
        self.assertEqual(block["changes"][0]["status"], "not_compared")
        self.assertEqual(block["changes"][0]["reason"], "truncated_source")

    def test_cli_basic_end_to_end_reports_statement_changes(self):
        project = make_nongit_project(self.root)
        state = self.root / "state"
        first = run_cli(
            "monitor",
            project,
            "--basic",
            "--round-strategy",
            "round-paths",
            "--state-dir",
            state,
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("No model or API calls", first.stdout)
        self.assertIn("Explicit statements (since last run): not compared (no_baseline).", first.stdout)
        self.assertIn("Explicit statement comparison not performed", first.stdout)
        write(project / "notes" / "round-01.md", NEW_NOTE)
        second = run_cli(
            "monitor",
            project,
            "--basic",
            "--round-strategy",
            "round-paths",
            "--state-dir",
            state,
        )
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("Since last run: changed", second.stdout)
        self.assertIn("Explicit statements (since last run):", second.stdout)
        self.assertIn("modified", second.stdout)
        report = (state / "basic" / "report.html").read_text(encoding="utf-8")
        self.assertIn('id="explicit-statements"', report)
        self.assertIn("C1", report)
        self.assertIn("conclusion.support_status", report)
        self.assertIn("notes/round-01.md", report)
        self.assertNotIn(str(project.resolve()), report)
        self.assertFalse((state / "state.json").exists())
        self.assertFalse((state / "runs").exists())
        self.assertNotIn("auditor", second.stdout.lower())


if __name__ == "__main__":
    unittest.main()
