"""Model-free Basic mode orchestration and CLI (v0.0.11)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roundweft.basic_mode import BasicModeError, run_basic

ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-12-30T12:00:00Z"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_project(root: Path, name: str = "basic-project") -> Path:
    project = root / name
    write(
        project / "notes" / "round-01.md",
        "# Round 01 - Pilot\n\nA synthetic pilot observation.\n",
    )
    write(
        project / "notes" / "round-02.md",
        "# Round 02 - Follow-up\n\nA synthetic follow-up observation.\n",
    )
    write(
        project / "results" / "main.csv",
        "wave,estimate,std_error\npilot,0.42,0.11\nmain,0.38,0.10\n",
    )
    write(project / "README.md", "# Synthetic project\n\nFor Basic tests only.\n")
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


class BasicModeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_basic_runs_without_model_audit_or_git_history(self):
        project = make_project(self.root)
        result = run_basic(
            project, strategy="round-paths", now=NOW, title="Synthetic Basic"
        )
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["run_id"], "0001")
        state = project / ".roundweft"
        run_dir = state / "basic" / "runs" / "0001"
        self.assertEqual(Path(result["run_dir"]), run_dir.resolve())
        self.assertEqual(
            Path(result["report"]), (state / "basic" / "report.html").resolve()
        )
        self.assertEqual(
            Path(result["observations_path"]),
            (state / "basic" / "observations.json").resolve(),
        )
        for path in (
            run_dir / "report.html",
            run_dir / "observations.json",
            run_dir / "run.json",
            state / "basic" / "report.html",
            state / "basic" / "observations.json",
        ):
            self.assertTrue(path.is_file(), path)

        # No semantic monitor state, runs, or snapshot was created.
        self.assertFalse((state / "state.json").exists())
        self.assertFalse((state / "runs").exists())
        self.assertFalse((state / "objects").exists())
        self.assertFalse((state / "report.html").exists())

        observations = json.loads(
            (state / "basic" / "observations.json").read_text(encoding="utf-8")
        )
        self.assertEqual(observations["observation_version"], "0.2")
        self.assertEqual(observations["kind"], "mechanical_observation")
        self.assertEqual(observations["method"], "round-paths")
        self.assertEqual([item["id"] for item in observations["rounds"]], ["01", "02"])
        self.assertIs(observations["semantic_layer"]["included"], False)
        self.assertEqual(observations["project"]["title"], "Synthetic Basic")
        self.assertEqual(observations["generated_at"], "2026-12-30T12:00:00+00:00")
        self.assertEqual(observations["workspace_version"], "0.1")
        working = observations["working_state"]
        self.assertFalse(working["available"])
        self.assertIsNone(working["kind"])
        self.assertEqual(working["status"], "unavailable")
        self.assertEqual(working["base"]["kind"], "none")
        self.assertEqual(working["files"], {"added": [], "modified": [], "removed": [], "renamed": []})
        since = observations["since_last_run"]
        self.assertTrue(since["available"])
        self.assertEqual(since["kind"], "local_baseline")
        self.assertEqual(since["status"], "baseline_established")
        self.assertEqual(since["base"]["kind"], "none")
        self.assertEqual(since["files"], {"added": [], "modified": [], "removed": [], "renamed": []})
        self.assertEqual(since["tables"], [])
        self.assertEqual(since["summary"]["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0})
        for key in ("claim_changes", "primary_effect", "effects", "claims"):
            self.assertNotIn(key, observations)
            for round_item in observations["rounds"]:
                self.assertNotIn(key, round_item)

        run_json = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run_json["workspace_version"], "0.1")
        self.assertEqual(run_json["model_calls"], 0)
        self.assertEqual(run_json["round_count"], 2)
        self.assertEqual(run_json["semantic_layer"]["included"], False)
        self.assertEqual(run_json["workspace"]["workspace_version"], "0.1")
        self.assertEqual(run_json["workspace"]["working_state"]["status"], "unavailable")
        self.assertEqual(run_json["workspace"]["since_last_run"]["status"], "baseline_established")
        self.assertEqual(run_json["workspace"]["baseline"]["snapshot"], "basic/baseline/snapshot.json")
        self.assertTrue((state / "basic" / "baseline" / "snapshot.json").is_file())
        self.assertTrue((state / "basic" / "baseline" / "objects").is_dir())

        report = (state / "basic" / "report.html").read_text(encoding="utf-8")
        self.assertIn("Basic 不调用模型，不推断研究含义", report)
        self.assertIn("语义层：未包含", report)
        self.assertIn('id="working-state"', report)
        self.assertIn('id="since-last-run"', report)
        self.assertNotIn("<script", report)
        self.assertNotIn("http://", report)
        self.assertNotIn("https://", report)
        messages = "\n".join(result["messages"])
        self.assertIn("No model or API calls", messages)
        self.assertIn("Git working tree: unavailable", messages)
        self.assertIn("Since last run: baseline established", messages)
        self.assertFalse(
            any("primary_effect" in line or "deepen" in line for line in result["messages"])
        )

    def test_second_basic_run_keeps_history_and_updates_stable_report(self):
        project = make_project(self.root)
        first = run_basic(project, strategy="round-paths", now=NOW)
        first_report = (project / ".roundweft" / "basic" / "runs" / "0001" / "report.html")
        first_bytes = first_report.read_bytes()
        second = run_basic(
            project,
            strategy="round-paths",
            now="2026-12-31T12:00:00Z",
        )
        self.assertEqual(second["run_id"], "0002")
        self.assertEqual(first["run_id"], "0001")
        self.assertEqual(first_report.read_bytes(), first_bytes)
        self.assertTrue(
            (project / ".roundweft" / "basic" / "runs" / "0002" / "report.html").is_file()
        )
        self.assertEqual(
            json.loads(
                (project / ".roundweft" / "basic" / "observations.json").read_text(
                    encoding="utf-8"
                )
            )["generated_at"],
            "2026-12-31T12:00:00+00:00",
        )
        self.assertEqual(second["since_last_run"]["status"], "clean")
        self.assertEqual(second["since_last_run"]["base"]["kind"], "previous_run")
        self.assertEqual(second["since_last_run"]["base"]["run_id"], "0001")
        self.assertEqual(second["since_last_run"]["files"]["added"], [])
        self.assertIn("Since last run: clean", "\n".join(second["messages"]))
        snapshot = json.loads(
            (project / ".roundweft" / "basic" / "baseline" / "snapshot.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(snapshot["run_id"], "0002")
        run_json = json.loads(
            (project / ".roundweft" / "basic" / "runs" / "0002" / "run.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(run_json["workspace"]["since_last_run"]["status"], "clean")

    def test_basic_coexists_without_touching_semantic_state(self):
        project = make_project(self.root)
        state = project / ".roundweft"
        state.mkdir()
        sentinel = state / "state.json"
        sentinel.write_text('{"sentinel": true}\n', encoding="utf-8")
        before = sentinel.read_bytes()
        run_basic(project, strategy="round-paths", now=NOW)
        self.assertEqual(sentinel.read_bytes(), before)
        self.assertFalse((state / "runs").exists())
        self.assertTrue((state / "basic" / "report.html").is_file())
        self.assertTrue((state / "basic" / "baseline" / "snapshot.json").is_file())
        self.assertFalse((state / "objects").exists())
        self.assertFalse((state / "report.html").exists())

    def test_low_confidence_rounds_need_confirmation_and_write_nothing(self):
        project = self.root / "single-round"
        write(project / "notes" / "round-01.md", "# Round 01\n\nOnly one round.\n")
        result = run_basic(project, strategy="round-paths", now=NOW)
        self.assertEqual(result["status"], "needs_confirmation")
        self.assertEqual(result["exit_code"], 2)
        self.assertNotIn("report", result)
        self.assertFalse((project / ".roundweft").exists())
        self.assertNotIn("working_state", result)
        self.assertNotIn("since_last_run", result)
        self.assertTrue(
            any("--accept-inferred" in line for line in result["messages"])
        )

        cli = run_cli(
            "monitor", project, "--basic", "--round-strategy", "round-paths", "--state-dir", self.root / "state"
        )
        self.assertEqual(cli.returncode, 2, cli.stderr)
        self.assertIn("--accept-inferred", cli.stdout)
        self.assertFalse((project / ".roundweft").exists())
        self.assertFalse((self.root / "state").exists())
        # A low-confidence run never establishes a baseline, not even in a
        # custom state directory.
        result = run_basic(
            project,
            strategy="round-paths",
            now=NOW,
            state_dir=self.root / "custom-state",
        )
        self.assertEqual(result["status"], "needs_confirmation")
        self.assertFalse((self.root / "custom-state").exists())

    def test_cli_basic_needs_no_agent_or_audit_and_writes_report(self):
        project = make_project(self.root)
        cli = run_cli(
            "monitor",
            project,
            "--basic",
            "--round-strategy",
            "round-paths",
            "--title",
            "CLI Basic",
        )
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertIn("File groups are not verified revisions", cli.stdout)
        self.assertIn("No model or API calls", cli.stdout)
        self.assertIn("Git working tree: unavailable", cli.stdout)
        self.assertIn("Since last run: baseline established", cli.stdout)
        self.assertNotIn("auditor", cli.stdout.lower())
        self.assertTrue((project / ".roundweft" / "basic" / "report.html").is_file())
        self.assertTrue((project / ".roundweft" / "basic" / "baseline" / "snapshot.json").is_file())
        self.assertFalse((project / ".roundweft" / "state.json").exists())

    def test_cli_basic_rejects_semantic_audit_flags(self):
        project = make_project(self.root)
        for extra in (
            ("--agent", "codex"),
            ("--dry-run",),
            ("--force",),
            ("--check-only",),
            ("--reaudit-risky-docs",),
            ("--strict-impact",),
            ("--include", "*.csv"),
        ):
            cli = run_cli(
                "monitor", project, "--basic", "--round-strategy", "round-paths", *extra
            )
            self.assertEqual(cli.returncode, 1, (extra, cli.stdout, cli.stderr))
            self.assertIn("Basic mode does not use semantic-audit", cli.stderr)
            self.assertFalse((project / ".roundweft").exists())

    def test_cli_reaudit_risky_docs_rejects_check_only_and_dry_run(self):
        project = make_project(self.root)
        for extra in (("--check-only",), ("--dry-run",)):
            cli = run_cli(
                "monitor",
                project,
                "--round-strategy",
                "round-paths",
                "--reaudit-risky-docs",
                *extra,
            )
            self.assertEqual(cli.returncode, 1, (extra, cli.stdout, cli.stderr))
            self.assertIn("--reaudit-risky-docs cannot be combined", cli.stderr)

    def test_basic_respects_custom_state_dir(self):
        project = make_project(self.root)
        state = self.root / "separate-state"
        result = run_basic(
            project,
            strategy="round-paths",
            state_dir=state,
            now=NOW,
        )
        self.assertEqual(result["status"], "observed")
        self.assertTrue((state / "basic" / "report.html").is_file())
        self.assertTrue((state / "basic" / "baseline" / "snapshot.json").is_file())
        self.assertEqual(result["since_last_run"]["status"], "baseline_established")
        self.assertEqual(result["working_state"]["status"], "unavailable")
        self.assertFalse((project / ".roundweft").exists())

    def test_basic_workspace_observation_written_before_commit_only_on_success(self):
        project = make_project(self.root)
        first = run_basic(project, strategy="round-paths", now=NOW)
        self.assertEqual(first["run_id"], "0001")
        state = project / ".roundweft"
        snapshot_path = state / "basic" / "baseline" / "snapshot.json"
        baseline_before = snapshot_path.read_bytes()
        first_report = state / "basic" / "runs" / "0001" / "report.html"
        first_report_before = first_report.read_bytes()
        write(
            project / "results" / "main.csv",
            "wave,estimate,std_error\npilot,0.55,0.11\nmain,0.38,0.10\n",
        )
        with mock.patch(
            "roundweft.basic_mode.render_basic_report",
            side_effect=RuntimeError("synthetic render failure"),
        ):
            with self.assertRaises(RuntimeError):
                run_basic(project, strategy="round-paths", now="2026-12-31T12:00:00Z")
        # The failed run wrote no run artifacts and did not move the baseline.
        self.assertEqual(snapshot_path.read_bytes(), baseline_before)
        self.assertEqual(first_report.read_bytes(), first_report_before)
        self.assertFalse((state / "basic" / "runs" / "0002").exists())

        retry = run_basic(project, strategy="round-paths", now="2026-12-31T12:00:00Z")
        self.assertEqual(retry["run_id"], "0002")
        since = retry["since_last_run"]
        self.assertEqual(since["status"], "changed")
        self.assertEqual(since["base"]["run_id"], "0001")
        self.assertEqual(since["files"]["modified"], ["results/main.csv"])
        self.assertEqual(since["summary"]["numeric_change_totals"], {"tables": 1, "rows": 1, "fields": 1})
        self.assertEqual(
            json.loads(snapshot_path.read_text(encoding="utf-8"))["run_id"], "0002"
        )

    def test_cli_table_key_reaches_baseline_comparison(self):
        project = make_project(self.root)
        write(
            project / "results" / "main.csv",
            "id,group,estimate\nr1,g1,0.42\nr2,g2,0.38\n",
        )
        first = run_cli(
            "monitor",
            project,
            "--basic",
            "--round-strategy",
            "round-paths",
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        write(
            project / "results" / "main.csv",
            "id,group,estimate\nr1,g1,0.47\nr2,g2,0.38\n",
        )
        second = run_cli(
            "monitor",
            project,
            "--basic",
            "--round-strategy",
            "round-paths",
            "--table-key",
            "results/main.csv=group",
        )
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("Since last run: changed", second.stdout)
        self.assertIn("1 result table(s) with numeric changes", second.stdout)
        observations = json.loads(
            (project / ".roundweft" / "basic" / "observations.json").read_text(
                encoding="utf-8"
            )
        )
        since = observations["since_last_run"]
        self.assertEqual(since["status"], "changed")
        table = since["tables"][0]
        self.assertEqual(table["matching"]["mode"], "declared_key")
        self.assertEqual(table["matching"]["key_source"], "declared")
        self.assertEqual(table["matching"]["key_columns"], ["group"])
        self.assertEqual(table["changed_rows"], 1)
        self.assertEqual(table["changed_fields"], ["estimate"])
        self.assertEqual(since["summary"]["numeric_change_totals"], {"tables": 1, "rows": 1, "fields": 1})

    def test_basic_rejects_bad_table_keys_without_writing(self):
        project = make_project(self.root)
        for bad in ("id", 5, [1, "id"]):
            with self.assertRaises(BasicModeError):
                run_basic(project, strategy="round-paths", now=NOW, table_keys=bad)
            self.assertFalse((project / ".roundweft").exists())


if __name__ == "__main__":
    unittest.main()
