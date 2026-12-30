"""End-to-end checks matching the first-use workflow in the fourth review."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.pack import pack_project
from tests.test_handoff import make_draft, make_research

ROOT = Path(__file__).resolve().parents[1]
MONITOR_AUDITOR = ROOT / "tests" / "fixtures" / "monitor_auditor.py"
FAKE_CLAUDE = ROOT / "tests" / "fixtures" / "fake_claude.py"


def run_cli(*args: object, env: dict[str, str] | None = None):
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "roundweft", *[str(a) for a in args]],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=180,
    )


class ReportVerificationFlowTests(unittest.TestCase):
    """Changing cited evidence must change the report the user sees."""

    def test_modified_result_changes_rendered_report_and_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = root / "research"
            shutil.copytree(ROOT / "examples" / "demo" / "research", research)
            audit = ROOT / "examples" / "demo" / "audit.json"

            baseline = root / "baseline.html"
            first = run_cli(
                "render", audit, "--project-root", research, "--out", baseline
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            baseline_bytes = baseline.read_bytes()

            csv_path = research / "results" / "main.csv"
            csv_path.write_text(
                csv_path.read_text(encoding="utf-8").replace(
                    "pilot,delayed_recall,0.42,0.18,0.66",
                    "pilot,delayed_recall,-0.42,-0.66,-0.18",
                ),
                encoding="utf-8",
            )

            failed = root / "failed.html"
            second = run_cli(
                "render", audit, "--project-root", research, "--out", failed
            )
            self.assertEqual(second.returncode, 1)
            failed_bytes = failed.read_bytes()
            self.assertNotEqual(failed_bytes, baseline_bytes)
            text = failed_bytes.decode("utf-8")
            self.assertIn("证据核验未通过", text)
            self.assertIn("V-02-1", text)
            self.assertIn("actual -0.42", text)
            self.assertIn('href="#round-02"', text)

            no_verify = root / "no-verify.html"
            third = run_cli("render", audit, "--out", no_verify)
            self.assertEqual(third.returncode, 0, third.stderr)
            self.assertIn(
                "未运行证据核验", no_verify.read_text(encoding="utf-8")
            )


class MonitorCliFlowTests(unittest.TestCase):
    """A first-time user can monitor a folder without writing audit JSON."""

    def _project(self, root: Path) -> tuple[Path, Path]:
        project = root / "research"
        (project / "notes").mkdir(parents=True)
        (project / "notes" / "round-01.md").write_text(
            "# Round 01 — Pilot\n\nSynthetic estimate was positive.\n",
            encoding="utf-8",
        )
        (project / "notes" / "round-02.md").write_text(
            "# Round 02 — Robustness\n\nAdjusted synthetic estimate.\n",
            encoding="utf-8",
        )
        (project / "results.csv").write_text(
            "metric,value\nestimate,0.42\n", encoding="utf-8"
        )
        return project, root / "runner-calls.txt"

    def _command(
        self, project: Path, counter: Path, *extra: object
    ) -> list[str]:
        return [
            "monitor",
            project,
            *extra,
            "--runner",
            sys.executable,
            MONITOR_AUDITOR,
            "--counter",
            counter,
        ]

    def test_monitor_infers_rounds_reuses_unchanged_and_detects_new_rounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, counter = self._project(root)

            dry = run_cli("monitor", project, "--dry-run")
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn("inferred 2 round(s)", dry.stdout)
            self.assertFalse((project / ".roundweft").exists())

            command = self._command(project, counter)
            first = run_cli(*command)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("Audited run 0001", first.stdout)
            state_dir = project / ".roundweft"
            stable = state_dir / "report.html"
            self.assertTrue(stable.is_file())
            self.assertEqual(len(counter.read_text(encoding="utf-8").splitlines()), 1)

            # No runner is needed when nothing changed; the CLI should reuse
            # the previous audit rather than demand an auditor.
            second = run_cli("monitor", project)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("Reused run 0002", second.stdout)
            self.assertEqual(len(counter.read_text(encoding="utf-8").splitlines()), 1)
            self.assertTrue((state_dir / "runs" / "0001" / "report.html").is_file())
            self.assertTrue((state_dir / "runs" / "0002" / "report.html").is_file())

            (project / "notes" / "round-03.md").write_text(
                "# Round 03 — Follow-up\n\nA new synthetic round.\n",
                encoding="utf-8",
            )
            third = run_cli(*command)
            self.assertEqual(third.returncode, 0, third.stderr)
            self.assertIn("Audited run 0003", third.stdout)
            self.assertIn("New round(s): 03", third.stdout)
            self.assertEqual(len(counter.read_text(encoding="utf-8").splitlines()), 2)
            self.assertTrue((state_dir / "runs" / "0003" / "report.html").is_file())

            state = json.loads(
                (state_dir / "state.json").read_text(encoding="utf-8")
            )
            self.assertEqual(state["latest_run"], "0003")
            self.assertEqual(len(state["rounds"]), 3)
            html = stable.read_text(encoding="utf-8")
            self.assertIn("Fixture audit of round 03", html)
            self.assertIn('href="#round-03"', html)

            results = project / "results.csv"
            results.write_text("metric,value\nestimate,-0.42\n", encoding="utf-8")
            checked = run_cli(
                "monitor", project, "--check-only"
            )
            self.assertEqual(checked.returncode, 1)
            self.assertIn("Verification: failed", checked.stdout)
            self.assertIn("re-audit needed", checked.stdout)
            self.assertEqual(len(counter.read_text(encoding="utf-8").splitlines()), 2)
            stable_html = stable.read_text(encoding="utf-8")
            self.assertIn("证据核验未通过", stable_html)
            self.assertIn("需重新审计", stable_html)
            self.assertIn("actual -0.42", stable_html)

    def test_monitor_reuses_snapshot_objects_when_nothing_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, counter = self._project(root)
            command = self._command(project, counter)
            first = run_cli(*command)
            self.assertEqual(first.returncode, 0, first.stderr)
            state_dir = project / ".roundweft"
            objects = sorted(
                path for path in (state_dir / "objects").rglob("*") if path.is_file()
            )
            self.assertEqual(len(objects), 3)
            pack1 = json.loads(
                (state_dir / "runs" / "0001" / "snapshot" / "pack.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(pack1["dedup"]["objects_new"], 3)
            self.assertEqual(pack1["dedup"]["files_linked"], 3)

            second = run_cli(*command)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("Reused run 0002", second.stdout)
            objects_after = sorted(
                path for path in (state_dir / "objects").rglob("*") if path.is_file()
            )
            self.assertEqual(objects_after, objects)
            pack2 = json.loads(
                (state_dir / "runs" / "0002" / "snapshot" / "pack.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(pack2["dedup"]["objects_new"], 0)
            self.assertEqual(pack2["dedup"]["objects_reused"], 3)
            self.assertGreater(pack2["dedup"]["files_linked"], 0)

    def test_monitor_no_dedup_copies_snapshot_files_without_an_object_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, counter = self._project(root)
            command = self._command(project, counter, "--no-dedup")
            first = run_cli(*command)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("Audited run 0001", first.stdout)
            self.assertNotIn("Snapshot storage:", first.stdout)
            state_dir = project / ".roundweft"
            self.assertFalse((state_dir / "objects").exists())
            pack = json.loads(
                (state_dir / "runs" / "0001" / "snapshot" / "pack.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertNotIn("dedup", pack)
            self.assertEqual(
                sorted(entry["path"] for entry in pack["files"]),
                ["notes/round-01.md", "notes/round-02.md", "results.csv"],
            )
            files_dir = state_dir / "runs" / "0001" / "snapshot" / "files"
            for path in files_dir.rglob("*"):
                if path.is_file():
                    self.assertFalse(path.is_symlink())
                    self.assertEqual(path.stat().st_nlink, 1)

    def test_monitor_goals_file_sets_goals_and_changed_goals_trigger_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, counter = self._project(root)
            goals_a = [
                {
                    "id": "goal-ultimate",
                    "level": "ultimate",
                    "status": "existing",
                    "statement": "Does the synthetic intervention improve the outcome?",
                    "success_conditions": [],
                }
            ]
            goals_b = [
                {
                    "id": "goal-ultimate",
                    "level": "ultimate",
                    "status": "existing",
                    "statement": "Does the synthetic intervention improve the outcome at six months?",
                    "success_conditions": [],
                }
            ]
            goals_a_path = root / "goals-a.json"
            goals_b_path = root / "goals-b.json"
            goals_a_path.write_text(json.dumps(goals_a), encoding="utf-8")
            goals_b_path.write_text(json.dumps(goals_b), encoding="utf-8")

            first = run_cli(
                *self._command(project, counter, "--goals-file", goals_a_path)
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            audit_file = project / ".roundweft" / "runs" / "0001" / "audit.json"
            self.assertEqual(
                json.loads(audit_file.read_text(encoding="utf-8"))["goals"],
                goals_a,
            )
            self.assertEqual(
                len(counter.read_text(encoding="utf-8").splitlines()), 1
            )

            unchanged = run_cli(
                *self._command(project, counter, "--goals-file", goals_a_path)
            )
            self.assertEqual(unchanged.returncode, 0, unchanged.stderr)
            self.assertIn("Reused run 0002", unchanged.stdout)
            self.assertEqual(
                len(counter.read_text(encoding="utf-8").splitlines()), 1
            )

            changed = run_cli(
                *self._command(project, counter, "--goals-file", goals_b_path)
            )
            self.assertEqual(changed.returncode, 0, changed.stderr)
            self.assertIn("Research goals changed", changed.stdout)
            self.assertEqual(
                len(counter.read_text(encoding="utf-8").splitlines()), 2
            )
            audit_file = project / ".roundweft" / "runs" / "0003" / "audit.json"
            self.assertEqual(
                json.loads(audit_file.read_text(encoding="utf-8"))["goals"],
                goals_b,
            )


class AgentAdapterCliTests(unittest.TestCase):
    def test_agents_lists_builtin_adapter(self):
        result = run_cli("agents")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("claude-code: Claude Code", result.stdout)

    def test_run_audit_agent_uses_builtin_adapter_through_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            snapshot = root / "snapshot"
            pack_project(research, snapshot)
            base = root / "base.json"
            base.write_text(
                json.dumps(make_draft(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            output = root / "merged.json"
            env = os.environ.copy()
            env["ROUNDWEFT_CLAUDE_COMMAND"] = json.dumps(
                [sys.executable, str(FAKE_CLAUDE)]
            )
            env["ROUNDWEFT_FAKE_CLAUDE_MODE"] = "ok"
            result = run_cli(
                "run-audit",
                base,
                "--snapshot",
                snapshot,
                "--out",
                output,
                "--agent",
                "claude-code",
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            merged = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(len(merged["rounds"]), 2)
            self.assertEqual(merged["review"]["status"], "ai_draft")

    def test_monitor_agent_uses_builtin_adapter_and_saves_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "research"
            (project / "notes").mkdir(parents=True)
            (project / "notes" / "round-01.md").write_text(
                "# Round 01 — Pilot\n\nSynthetic estimate.\n", encoding="utf-8"
            )
            (project / "notes" / "round-02.md").write_text(
                "# Round 02 — Follow-up\n\nSynthetic follow-up.\n",
                encoding="utf-8",
            )
            (project / "results.csv").write_text(
                "metric,value\nestimate,0.42\n", encoding="utf-8"
            )
            env = os.environ.copy()
            env["ROUNDWEFT_CLAUDE_COMMAND"] = json.dumps(
                [sys.executable, str(FAKE_CLAUDE)]
            )
            env["ROUNDWEFT_FAKE_CLAUDE_MODE"] = "ok"
            result = run_cli(
                "monitor", project, "--agent", "claude-code", env=env
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("agent claude-code", result.stdout)
            state = json.loads(
                (project / ".roundweft" / "state.json").read_text(encoding="utf-8")
            )
            self.assertEqual(state["preferred_agent"], "claude-code")
            report = (project / ".roundweft" / "report.html").read_text(
                encoding="utf-8"
            )
            self.assertIn("部分核验通过", report)


class SnapshotSafetyCliTests(unittest.TestCase):
    def test_credentials_are_excluded_and_sensitive_scope_is_shown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "research"
            (project / "notes").mkdir(parents=True)
            (project / ".ssh").mkdir()
            (project / "private").mkdir()
            (project / "notes" / "round-01.md").write_text(
                "# Round 01 — Pilot\n\nSynthetic estimate.\n", encoding="utf-8"
            )
            (project / "notes" / "round-02.md").write_text(
                "# Round 02 — Follow-up\n\nSynthetic follow-up.\n",
                encoding="utf-8",
            )
            (project / "results.csv").write_text(
                "metric,value\nestimate,0.42\n", encoding="utf-8"
            )
            (project / ".env").write_text(
                "DEEPSEEK_API_KEY=not-a-real-key\n", encoding="utf-8"
            )
            (project / "secrets.yaml").write_text(
                "token: not-a-real-token\n", encoding="utf-8"
            )
            (project / ".ssh" / "id_rsa").write_text(
                "not-a-real-private-key\n", encoding="utf-8"
            )
            (project / "private" / "notes.md").write_text(
                "Synthetic confidential research note.\n", encoding="utf-8"
            )
            result = run_cli(
                "monitor",
                project,
                "--runner",
                sys.executable,
                MONITOR_AUDITOR,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Snapshot scope (preflight)", result.stdout)
            self.assertIn("Excluded sensitive files (3)", result.stdout)
            self.assertIn(".env", result.stdout)
            self.assertIn("secrets.yaml", result.stdout)
            self.assertIn(".ssh/id_rsa", result.stdout)
            self.assertIn("Sensitive research-material advisories", result.stdout)
            self.assertIn("private/notes.md", result.stdout)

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
            paths = {entry["path"] for entry in pack["files"]}
            self.assertNotIn(".env", paths)
            self.assertNotIn("secrets.yaml", paths)
            self.assertNotIn(".ssh/id_rsa", paths)
            self.assertIn("private/notes.md", paths)
            self.assertIn("results.csv", paths)
            self.assertTrue(pack.get("dedup", {}).get("enabled"))


if __name__ == "__main__":
    unittest.main()
