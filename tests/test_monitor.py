import hashlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.monitor import (
    MonitorError,
    load_preferred_agent,
    run_monitor,
    snapshot_fingerprint,
)
from roundweft.report import render_report
from roundweft.verification import verification_status

ROOT = Path(__file__).resolve().parents[1]
AUDITOR = ROOT / "tests" / "fixtures" / "monitor_auditor.py"
HAS_GIT = shutil.which("git") is not None
_REPORT_PARAMETERS = inspect.signature(render_report).parameters
REPORT_HAS_VERIFICATION = "verification" in _REPORT_PARAMETERS
REPORT_HAS_MONITOR = "monitor_info" in _REPORT_PARAMETERS

NOW1 = "2026-01-01T00:00:00Z"
NOW2 = "2026-01-02T00:00:00Z"
NOW3 = "2026-01-03T00:00:00Z"
NOW4 = "2026-01-04T00:00:00Z"
MONITOR_INFO_KEYS = {
    "monitor_version",
    "run_id",
    "run_index",
    "is_first_run",
    "generated_at",
    "reused_audit",
    "check_only",
    "force_audit",
    "round_inference",
    "new_round_ids",
    "changed_files",
    "affected_round_ids",
    "changes_since_previous",
    "previous_run",
    "agent",
    "snapshot",
}
RUN_ARTIFACTS = (
    "snapshot",
    "draft.json",
    "audit.json",
    "evidence.json",
    "values.json",
    "report.html",
    "run.json",
)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Roundweft Tests",
            "-c",
            "user.email=tests@example.invalid",
            "-c",
            "core.autocrlf=false",
            *args,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD")


def commit_all(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)
    return head(repo)


def make_git_project(root: Path, name: str = "pilot-project"):
    """A git project with two research commits and a fixture results.csv."""
    project = root / name
    project.mkdir(parents=True)
    git(project, "init", "-q")
    write(project / "results.csv", "metric,value\nestimate,0.72\n")
    write(
        project / "notes" / "round-01.md",
        "# Round 01 — Initial pilot\n\nInitial estimate recorded.\n",
    )
    first = commit_all(project, "round one: initial estimate")
    write(
        project / "notes" / "round-02.md",
        "# Round 02 — Robustness\n\nRobustness check recorded.\n",
    )
    second = commit_all(project, "round two: robustness")
    return {"project": project, "first": first, "second": second}


def runner_command(counter: Path | None = None, mode: str = "ok") -> list[str]:
    command = [
        sys.executable,
        str(AUDITOR),
        "--request",
        "{request}",
        "--output",
        "{output}",
    ]
    if counter is not None:
        command += ["--counter", str(counter)]
    if mode != "ok":
        command += ["--mode", mode]
    return command


def run_count(counter: Path) -> int:
    return len(counter.read_text(encoding="utf-8").splitlines()) if counter.exists() else 0


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


class MonitorTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.counter = self.root / "runner-counter.log"
        self.runner = runner_command(self.counter)
        self.cases = 0

    def make_project(self, name: str = "pilot-project"):
        self.cases += 1
        case_root = self.root / f"case-{self.cases}"
        case_root.mkdir()
        return make_git_project(case_root, name)

    def assert_monitor_info(self, info, *, first_run: bool):
        for key in MONITOR_INFO_KEYS:
            self.assertIn(key, info)
        self.assertEqual(info["monitor_version"], "0.1")
        self.assertEqual(info["is_first_run"], first_run)
        self.assertIn(info["round_inference"]["method"], {"git-history", "mtime", "round-paths"})
        self.assertIn("assumptions", info["round_inference"])
        self.assertIn("warnings", info["round_inference"])


@unittest.skipUnless(HAS_GIT, "git is not available")
class MonitorFirstRunTests(MonitorTestCase):
    def test_first_run_audits_infers_rounds_and_creates_artifacts(self):
        fixture = self.make_project()
        project = fixture["project"]
        result = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW1
        )
        self.assertEqual(result["status"], "audited")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["run_id"], "0001")
        state_dir = project / ".roundweft"
        run_dir = state_dir / "runs" / "0001"
        self.assertEqual(Path(result["run_dir"]), run_dir.resolve())
        self.assertEqual(Path(result["report"]), (run_dir / "report.html").resolve())
        self.assertIsInstance(result["audit"], dict)
        self.assertIsInstance(result["verification"], dict)
        self.assertTrue(result["messages"])
        for name in RUN_ARTIFACTS:
            self.assertTrue((run_dir / name).exists(), name)
        self.assertTrue((run_dir / "task" / "TASK.md").is_file())
        self.assertTrue((run_dir / "task" / "request.json").is_file())
        self.assertTrue((run_dir / "task" / "incoming.json").is_file())

        # Snapshot excludes monitor state and is reproducible.
        pack = load_json(run_dir / "snapshot" / "pack.json")
        files = {entry["path"] for entry in pack["files"]}
        self.assertIn("results.csv", files)
        self.assertIn("notes/round-01.md", files)
        self.assertIn("notes/round-02.md", files)
        self.assertFalse(any(".roundweft" in path for path in files))
        self.assertEqual(
            result["snapshot"]["fingerprint"],
            snapshot_fingerprint(run_dir / "snapshot"),
        )
        self.assertEqual(result["snapshot"]["file_count"], len(pack["files"]))
        self.assertEqual(result["snapshot"]["case_id"], pack["case_id"])
        self.assertEqual(result["snapshot"]["created_at"], "2026-01-01T00:00:00+00:00")

        # Inferred rounds and handoff.
        self.assertEqual(result["rounds"]["method"], "git-history")
        self.assertEqual(result["rounds"]["confidence"], "medium")
        self.assertEqual([item["id"] for item in result["rounds"]["rounds"]], ["01", "02"])
        self.assertEqual(
            [item["source"]["ref"] for item in result["rounds"]["rounds"]],
            [fixture["first"], fixture["second"]],
        )
        self.assertTrue(
            any("Both git history" in item for item in result["rounds"]["warnings"])
        )
        expected_sources = [
            {
                "id": item["id"],
                "paths": item["paths"],
                "note": item["note"],
            }
            for item in result["rounds"]["rounds"]
        ]
        self.assertEqual(expected_sources[0]["paths"][0], "notes/round-01.md")
        self.assertIn("results.csv", expected_sources[0]["paths"])
        self.assertEqual(expected_sources[1]["paths"], ["notes/round-02.md"])

        base = load_json(run_dir / "task" / "base-audit.json")
        request = load_json(run_dir / "task" / "request.json")
        draft = load_json(run_dir / "draft.json")
        audit = result["audit"]
        self.assertEqual(base, draft)
        self.assertEqual(base["project"]["id"], result["audit"]["project"]["id"])
        self.assertEqual(base["project"]["title"], "pilot-project")
        self.assertEqual(base["envelope"]["round_ids"], ["01", "02"])
        self.assertTrue(base["envelope"]["extends_future"])
        self.assertEqual(base["protocol"]["id"], "empirical-audit")
        self.assertEqual(base["envelope"]["round_sources"], expected_sources)
        self.assertEqual(request["round_sources"], expected_sources)
        self.assertEqual(request["output"]["must_match"]["round_ids"], ["01", "02"])
        self.assertEqual(audit["envelope"]["round_sources"], expected_sources)
        self.assertEqual([item["id"] for item in audit["rounds"]], ["01", "02"])
        self.assertTrue(all(item["evidence_refs"] for item in audit["rounds"]))
        self.assertTrue(all(item["value_checks"] for item in audit["rounds"]))

        # State is human-readable and stable.
        state = load_json(state_dir / "state.json")
        self.assertEqual(state["project"]["title"], "pilot-project")
        self.assertTrue(state["project"]["id"].startswith("proj-"))
        self.assertEqual(state["project"]["id"], state["project_id"])
        self.assertTrue(state["envelope"]["id"].startswith("env-"))
        self.assertEqual(state["envelope"]["id"], state["envelope_id"])
        self.assertEqual([item["id"] for item in state["rounds"]], ["01", "02"])
        self.assertEqual(
            [item["source"]["ref"] for item in state["rounds"]],
            [fixture["first"], fixture["second"]],
        )
        self.assertEqual(
            [item["title"] for item in state["rounds"]],
            ["round one: initial estimate", "round two: robustness"],
        )
        self.assertEqual(state["envelope"]["round_sources"], expected_sources)
        self.assertEqual(state["preferred_agent"], "claude-code")
        self.assertEqual(state["latest_run"], "0001")
        self.assertEqual(len(state["runs"]), 1)
        self.assertEqual(state["runs"][0]["run_index"], 1)
        self.assertEqual(state["runs"][0]["status"], "audited")
        self.assertEqual(state["runs"][0]["audit_baseline_run"], "0001")
        self.assertEqual(state["runs"][0]["verification_status"], "verified")
        self.assertEqual(state["created_at"], "2026-01-01T00:00:00+00:00")
        self.assertEqual(state["updated_at"], "2026-01-01T00:00:00+00:00")
        self.assertEqual(state["last_audit"]["run_id"], "0001")
        self.assertEqual(
            state["last_audit"]["snapshot"]["fingerprint"],
            result["snapshot"]["fingerprint"],
        )
        self.assertNotIn("monitor_auditor", (state_dir / "state.json").read_text(encoding="utf-8"))
        self.assertNotIn(sys.executable, (state_dir / "state.json").read_text(encoding="utf-8"))

        # Monitor metadata.
        self.assert_monitor_info(result["monitor_info"], first_run=True)
        info = result["monitor_info"]
        self.assertEqual(info["run_id"], "0001")
        self.assertEqual(info["run_index"], 1)
        self.assertFalse(info["reused_audit"])
        self.assertFalse(info["check_only"])
        self.assertFalse(info["force_audit"])
        self.assertEqual(info["new_round_ids"], ["01", "02"])
        self.assertEqual(info["changed_files"], [])
        self.assertEqual(info["affected_round_ids"], [])
        self.assertIsNone(info["changes_since_previous"])
        self.assertIsNone(info["previous_run"])
        self.assertEqual(info["agent"], "claude-code")
        self.assertEqual(info["snapshot"], result["snapshot"])
        self.assertEqual(info["round_inference"]["method"], "git-history")
        self.assertEqual(info["round_inference"]["confidence"], "medium")

        # Verification and report.
        status_info = verification_status(result["audit"], result["verification"])
        self.assertEqual(status_info["status"], "verified")
        self.assertFalse(status_info["needs_reaudit"])
        self.assertFalse(result["verification"]["evidence_errors"])
        self.assertEqual(result["verification"]["drift"]["status"], "unchanged")
        report_html = Path(result["report"]).read_text(encoding="utf-8")
        self.assertIn("0001", report_html)
        if REPORT_HAS_MONITOR:
            self.assertIn("claude-code", report_html)
        stable_report = state_dir / "report.html"
        self.assertTrue(stable_report.is_file())
        self.assertEqual(stable_report.read_text(encoding="utf-8"), report_html)
        self.assertEqual(result["latest_report"], str(stable_report.resolve()))
        self.assertEqual(
            result["monitor_info"]["latest_report"], str(stable_report.resolve())
        )
        self.assertTrue(
            any(line.startswith("Latest report:") for line in result["messages"])
        )

        # run.json mirrors the run.
        run_json = load_json(run_dir / "run.json")
        self.assertEqual(run_json["status"], "audited")
        self.assertEqual(run_json["exit_code"], 0)
        self.assertFalse(run_json["reused_audit"])
        self.assertTrue(run_json["runner_invoked"])
        self.assertEqual(run_json["round_sources"], expected_sources)
        self.assertEqual(run_json["snapshot"], result["snapshot"])
        self.assertEqual(run_json["verification"]["status"], "verified")
        self.assertEqual(run_json["new_round_ids"], ["01", "02"])
        self.assertEqual(
            run_json["latest_report"], str((state_dir / "report.html").resolve())
        )
        self.assertTrue(run_json["messages"])
        self.assertEqual(run_json["drift"]["status"], "unchanged")
        self.assertTrue((run_json["artifacts"]["task"]) == "task")
        self.assertEqual(run_count(self.counter), 1)

    def test_second_run_without_changes_reuses_audit_and_skips_runner(self):
        fixture = self.make_project()
        project = fixture["project"]
        first = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW1
        )
        state_dir = project / ".roundweft"
        run1 = state_dir / "runs" / "0001"
        report1 = (run1 / "report.html").read_bytes()
        state1 = load_json(state_dir / "state.json")
        self.assertEqual(run_count(self.counter), 1)

        second = run_monitor(project, runner=self.runner, now=NOW2)
        self.assertEqual(second["status"], "reused")
        self.assertEqual(second["exit_code"], 0)
        self.assertEqual(second["run_id"], "0002")
        run2 = state_dir / "runs" / "0002"
        self.assertEqual(Path(second["run_dir"]), run2.resolve())
        for name in RUN_ARTIFACTS:
            self.assertTrue((run2 / name).exists(), name)
        self.assertFalse((run2 / "task").exists())
        # No model/runner call, same audit, new report, prior report untouched.
        self.assertEqual(run_count(self.counter), 1)
        self.assertEqual(load_json(run2 / "audit.json"), first["audit"])
        self.assertEqual((run1 / "report.html").read_bytes(), report1)
        self.assertNotEqual((run2 / "report.html").read_bytes(), b"")
        self.assertEqual(second["audit"], first["audit"])
        self.assertEqual(second["report"], str((run2 / "report.html").resolve()))
        info = second["monitor_info"]
        self.assert_monitor_info(info, first_run=False)
        self.assertTrue(info["reused_audit"])
        self.assertFalse(info["check_only"])
        self.assertFalse(info["force_audit"])
        self.assertEqual(info["new_round_ids"], [])
        self.assertEqual(info["changed_files"], [])
        self.assertEqual(info["affected_round_ids"], [])
        self.assertEqual(info["changes_since_previous"], [])
        self.assertEqual(info["previous_run"], "runs/0001")
        self.assertEqual(info["agent"], "claude-code")
        self.assertEqual(info["run_index"], 2)
        self.assertEqual(info["generated_at"], "2026-01-02T00:00:00+00:00")
        self.assertEqual(info["snapshot"]["fingerprint"], first["snapshot"]["fingerprint"])
        status_info = verification_status(second["audit"], second["verification"])
        self.assertEqual(status_info["status"], "verified")
        self.assertFalse(status_info["needs_reaudit"])
        self.assertEqual(second["verification"]["drift"]["status"], "unchanged")
        self.assertIn("reused", " ".join(second["messages"]).lower())
        self.assertIn("prior audit and snapshot", " ".join(second["messages"]))
        report2 = (run2 / "report.html").read_text(encoding="utf-8")
        self.assertIn("0002", report2)
        stable_report = state_dir / "report.html"
        self.assertEqual(stable_report.read_bytes(), (run2 / "report.html").read_bytes())
        self.assertNotEqual(stable_report.read_bytes(), report1)
        self.assertEqual(second["latest_report"], str(stable_report.resolve()))

        state2 = load_json(state_dir / "state.json")
        self.assertEqual(len(state2["runs"]), 2)
        self.assertEqual(state2["runs"][1]["status"], "reused")
        self.assertEqual(state2["runs"][1]["audit_baseline_run"], "0001")
        self.assertEqual(state2["runs"][1]["verification_status"], "verified")
        self.assertEqual(state2["last_audit"]["run_id"], "0001")
        self.assertEqual(state2["last_audit"]["snapshot"], state1["last_audit"]["snapshot"])
        self.assertEqual(state2["project"]["id"], state1["project"]["id"])
        self.assertEqual(state2["envelope"]["id"], state1["envelope"]["id"])
        self.assertEqual(state2["preferred_agent"], "claude-code")
        self.assertEqual(state2["latest_run"], "0002")
        self.assertEqual(state2["latest_report"], "report.html")
        self.assertEqual(state2["created_at"], state1["created_at"])
        self.assertEqual(state2["updated_at"], "2026-01-02T00:00:00+00:00")

        # A later no-change run needs no runner at all.
        third = run_monitor(project, runner=None, now=NOW3)
        self.assertEqual(third["status"], "reused")
        self.assertEqual(third["run_id"], "0003")
        self.assertEqual(run_count(self.counter), 1)
        self.assertEqual(third["monitor_info"]["agent"], "claude-code")

    def test_new_commit_adds_round_and_preserves_prior_runs(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        first = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW1
        )
        report1 = (state_dir / "runs" / "0001" / "report.html").read_bytes()
        audit1 = (state_dir / "runs" / "0001" / "audit.json").read_bytes()
        state1 = load_json(state_dir / "state.json")
        self.assertEqual(run_count(self.counter), 1)

        write(
            project / "notes" / "round-03.md",
            "# Round 03 — Extension\n\nExtension check recorded.\n",
        )
        git(project, "add", "notes/round-03.md")
        git(project, "commit", "-qm", "round three: extension")
        third_hash = head(project)

        second = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW2
        )
        self.assertEqual(second["status"], "audited")
        self.assertEqual(second["exit_code"], 0)
        self.assertEqual(second["run_id"], "0002")
        self.assertEqual(run_count(self.counter), 2)
        run2 = state_dir / "runs" / "0002"
        for name in RUN_ARTIFACTS:
            self.assertTrue((run2 / name).exists(), name)
        self.assertTrue((run2 / "task" / "TASK.md").is_file())
        self.assertEqual((state_dir / "runs" / "0001" / "report.html").read_bytes(), report1)
        self.assertEqual((state_dir / "runs" / "0001" / "audit.json").read_bytes(), audit1)

        info = second["monitor_info"]
        self.assert_monitor_info(info, first_run=False)
        self.assertFalse(info["reused_audit"])
        self.assertFalse(info["force_audit"])
        self.assertEqual(info["new_round_ids"], ["03"])
        self.assertEqual(info["changed_files"], ["notes/round-03.md"])
        self.assertEqual(info["affected_round_ids"], ["03"])
        self.assertEqual(info["previous_run"], "runs/0001")
        self.assertEqual(info["run_index"], 2)
        self.assertIsInstance(info["changes_since_previous"], list)
        joined = " ".join(info["changes_since_previous"])
        self.assertIn("Round 03: new audited round", joined)
        self.assertIn("Claim C-03: introduced", joined)

        audit = second["audit"]
        self.assertEqual([item["id"] for item in audit["rounds"]], ["01", "02", "03"])
        sources = audit["envelope"]["round_sources"]
        self.assertEqual([source["id"] for source in sources], ["01", "02", "03"])
        self.assertEqual(sources[0], state1["envelope"]["round_sources"][0])
        self.assertEqual(sources[1], state1["envelope"]["round_sources"][1])
        self.assertEqual(sources[2]["paths"], ["notes/round-03.md"])
        state2 = load_json(state_dir / "state.json")
        self.assertEqual(len(state2["rounds"]), 3)
        self.assertEqual(
            [item["source"]["ref"] for item in state2["rounds"]],
            [fixture["first"], fixture["second"], third_hash],
        )
        for index in (0, 1):
            self.assertEqual(state2["rounds"][index]["title"], state1["rounds"][index]["title"])
            self.assertEqual(state2["rounds"][index]["source"], state1["rounds"][index]["source"])
            self.assertEqual(state2["rounds"][index]["paths"], state1["rounds"][index]["paths"])
        self.assertEqual(state2["rounds"][2]["title"], "round three: extension")
        self.assertEqual(state2["rounds"][2]["source"]["ref"], third_hash)
        self.assertEqual(len(state2["runs"]), 2)
        self.assertEqual(state2["last_audit"]["run_id"], "0002")
        self.assertEqual(state2["latest_run"], "0002")
        self.assertEqual(state2["preferred_agent"], "claude-code")
        self.assertEqual(
            state2["last_audit"]["snapshot"]["fingerprint"],
            second["snapshot"]["fingerprint"],
        )
        self.assertNotEqual(
            second["snapshot"]["fingerprint"], first["snapshot"]["fingerprint"]
        )
        self.assertEqual(verification_status(audit, second["verification"])["status"], "verified")
        self.assertIn("round-03.md", (run2 / "snapshot" / "pack.json").read_text(encoding="utf-8"))

    def test_csv_change_without_new_commit_reaudits_and_reports_affected_rounds(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        first = run_monitor(project, runner=self.runner, now=NOW1)
        report1 = (state_dir / "runs" / "0001" / "report.html").read_bytes()
        write(project / "results.csv", "metric,value\nestimate,0.85\n")
        second = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW2
        )
        self.assertEqual(second["status"], "audited")
        self.assertEqual(second["exit_code"], 0)
        self.assertEqual(second["run_id"], "0002")
        self.assertEqual(run_count(self.counter), 2)
        self.assertTrue((state_dir / "runs" / "0002" / "task").is_dir())
        self.assertEqual((state_dir / "runs" / "0001" / "report.html").read_bytes(), report1)
        info = second["monitor_info"]
        self.assertFalse(info["reused_audit"])
        self.assertFalse(info["force_audit"])
        self.assertEqual(info["new_round_ids"], [])
        self.assertEqual(info["changed_files"], ["results.csv"])
        self.assertEqual(info["affected_round_ids"], ["01"])
        self.assertEqual(info["previous_run"], "runs/0001")
        self.assertEqual(info["changes_since_previous"], [])
        self.assertNotEqual(
            second["snapshot"]["fingerprint"], first["snapshot"]["fingerprint"]
        )
        self.assertEqual(second["verification"]["drift"]["status"], "unchanged")
        status_info = verification_status(second["audit"], second["verification"])
        self.assertEqual(status_info["status"], "verified")
        self.assertFalse(status_info["needs_reaudit"])
        state2 = load_json(state_dir / "state.json")
        self.assertEqual(len(state2["runs"]), 2)
        self.assertEqual(state2["last_audit"]["run_id"], "0002")
        self.assertEqual(state2["last_audit"]["snapshot"], second["snapshot"])
        self.assertEqual(state2["preferred_agent"], "claude-code")
        self.assertEqual(len(state2["rounds"]), 2)

        # A batch of no-op runs reuses the new audit.
        third = run_monitor(project, runner=None, now=NOW3)
        self.assertEqual(third["status"], "reused")
        self.assertEqual(third["run_id"], "0003")
        self.assertEqual(third["monitor_info"]["changed_files"], [])
        self.assertEqual(third["monitor_info"]["affected_round_ids"], [])
        self.assertEqual(run_count(self.counter), 2)

    def test_dry_run_on_git_project_writes_nothing(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        result = run_monitor(project, runner=self.runner, dry_run=True, now=NOW1)
        self.assertEqual(result["status"], "dry_run")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["run_id"], None)
        self.assertEqual(result["run_dir"], None)
        self.assertEqual(result["report"], None)
        self.assertEqual(result["audit"], None)
        self.assertEqual(result["snapshot"], None)
        self.assertEqual(result["verification"], None)
        self.assertEqual(result["rounds"]["method"], "git-history")
        self.assertEqual(len(result["rounds"]["rounds"]), 2)
        self.assertFalse(state_dir.exists())
        self.assertEqual(run_count(self.counter), 0)
        self.assertTrue(any("Dry run" in line for line in result["messages"]))

        # The real run after a dry run starts at run 0001.
        real = run_monitor(project, runner=self.runner, now=NOW2)
        self.assertEqual(real["status"], "audited")
        self.assertEqual(real["run_id"], "0001")
        self.assertEqual(run_count(self.counter), 1)

    def test_custom_runner_and_agent_name_persistence(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        first = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW1
        )
        self.assertEqual(first["status"], "audited")
        self.assertEqual(load_preferred_agent(project), "claude-code")
        state_text = (state_dir / "state.json").read_text(encoding="utf-8")
        self.assertIn("claude-code", state_text)
        self.assertNotIn("monitor_auditor", state_text)
        self.assertNotIn(str(AUDITOR), state_text)
        self.assertNotIn(sys.executable, state_text)
        self.assertNotIn("{request}", state_text)

        # A custom runner without an agent label clears the stored preference.
        second = run_monitor(
            project, runner=runner_command(self.counter), force=True, now=NOW2
        )
        self.assertEqual(second["status"], "audited")
        self.assertEqual(second["run_id"], "0002")
        self.assertTrue(second["monitor_info"]["force_audit"])
        self.assertEqual(second["monitor_info"]["agent"], "custom runner")
        state2 = load_json(state_dir / "state.json")
        self.assertIsNone(state2["preferred_agent"])
        self.assertIsNone(load_preferred_agent(project))
        self.assertIn("Forced a fresh audit", " ".join(second["messages"]))
        self.assertNotIn("monitor_auditor", (state_dir / "state.json").read_text(encoding="utf-8"))

        # A named agent is stored when supplied.
        third = run_monitor(
            project, runner=self.runner, agent_name="codex", force=True, now=NOW3
        )
        self.assertEqual(third["status"], "audited")
        self.assertEqual(third["run_id"], "0003")
        self.assertEqual(third["monitor_info"]["agent"], "codex")
        self.assertEqual(load_preferred_agent(project), "codex")

        # Reuse preserves the preference, and an explicit name overrides it.
        fourth = run_monitor(project, runner=None, now=NOW4)
        self.assertEqual(fourth["status"], "reused")
        self.assertEqual(fourth["run_id"], "0004")
        self.assertEqual(fourth["monitor_info"]["agent"], "codex")
        self.assertEqual(load_preferred_agent(project), "codex")
        self.assertEqual(run_count(self.counter), 3)

    def test_runner_is_required_for_audit_but_not_for_reuse(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        with self.assertRaises(MonitorError) as caught:
            run_monitor(project, runner=None, now=NOW1)
        self.assertIn("runner", str(caught.exception).lower())
        self.assertFalse(state_dir.exists())

        first = run_monitor(project, runner=self.runner, now=NOW1)
        self.assertEqual(first["run_id"], "0001")
        self.assertEqual(run_count(self.counter), 1)

        reused = run_monitor(project, runner=None, now=NOW2)
        self.assertEqual(reused["status"], "reused")
        self.assertEqual(reused["run_id"], "0002")
        self.assertEqual(run_count(self.counter), 1)

        # Changing a file requires a runner; the failure writes no run directory.
        write(project / "results.csv", "metric,value\nestimate,0.85\n")
        state_before = (state_dir / "state.json").read_bytes()
        runs_before = sorted(path.name for path in (state_dir / "runs").iterdir())
        with self.assertRaises(MonitorError) as caught:
            run_monitor(project, runner=None, now=NOW3)
        self.assertIn("runner", str(caught.exception).lower())
        self.assertEqual((state_dir / "state.json").read_bytes(), state_before)
        self.assertEqual(
            sorted(path.name for path in (state_dir / "runs").iterdir()), runs_before
        )

        third = run_monitor(project, runner=self.runner, now=NOW3)
        self.assertEqual(third["status"], "audited")
        self.assertEqual(third["run_id"], "0003")
        self.assertEqual(run_count(self.counter), 2)


@unittest.skipUnless(HAS_GIT, "git is not available")
class MonitorCheckOnlyTests(MonitorTestCase):
    def test_check_only_unchanged_files_verifies_without_runner(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        first = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW1
        )
        report1 = (state_dir / "runs" / "0001" / "report.html").read_bytes()
        second = run_monitor(project, runner=self.runner, check_only=True, now=NOW2)
        self.assertEqual(second["status"], "checked")
        self.assertEqual(second["exit_code"], 0)
        self.assertEqual(second["run_id"], "0002")
        self.assertEqual(run_count(self.counter), 1)
        run2 = state_dir / "runs" / "0002"
        for name in RUN_ARTIFACTS:
            self.assertTrue((run2 / name).exists(), name)
        self.assertEqual(load_json(run2 / "audit.json"), first["audit"])
        self.assertEqual((state_dir / "runs" / "0001" / "report.html").read_bytes(), report1)
        self.assertEqual(
            (state_dir / "report.html").read_bytes(),
            (run2 / "report.html").read_bytes(),
        )
        info = second["monitor_info"]
        self.assertTrue(info["reused_audit"])
        self.assertTrue(info["check_only"])
        self.assertFalse(info["force_audit"])
        self.assertEqual(info["new_round_ids"], [])
        self.assertEqual(info["changed_files"], [])
        self.assertEqual(info["affected_round_ids"], [])
        self.assertEqual(info["previous_run"], "runs/0001")
        self.assertEqual(info["agent"], "claude-code")
        self.assertEqual(second["verification"]["drift"]["status"], "unchanged")
        self.assertIs(second["verification"]["drift"]["check_only_stale"], False)
        status_info = verification_status(second["audit"], second["verification"])
        self.assertEqual(status_info["status"], "verified")
        self.assertFalse(status_info["needs_reaudit"])
        self.assertIn("Check-only", " ".join(second["messages"]))
        state2 = load_json(state_dir / "state.json")
        self.assertEqual(state2["runs"][1]["status"], "checked")
        self.assertEqual(state2["last_audit"]["run_id"], "0001")

    def test_check_only_after_csv_flip_keeps_historical_checks_and_flags_drift(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        first = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW1
        )
        report1 = (state_dir / "runs" / "0001" / "report.html").read_bytes()
        flipped = "metric,value\nestimate,-0.5\n"
        write(project / "results.csv", flipped)
        second = run_monitor(project, runner=self.runner, check_only=True, now=NOW2)
        self.assertEqual(second["status"], "checked")
        self.assertEqual(second["exit_code"], 1)
        self.assertEqual(second["run_id"], "0002")
        self.assertEqual(run_count(self.counter), 1)
        run2 = state_dir / "runs" / "0002"
        for name in RUN_ARTIFACTS:
            self.assertTrue((run2 / name).exists(), name)
        self.assertFalse((run2 / "task").exists())
        self.assertEqual(load_json(run2 / "audit.json"), first["audit"])
        self.assertEqual((state_dir / "runs" / "0001" / "report.html").read_bytes(), report1)
        self.assertEqual(
            (state_dir / "report.html").read_bytes(),
            (run2 / "report.html").read_bytes(),
        )
        info = second["monitor_info"]
        self.assertTrue(info["reused_audit"])
        self.assertTrue(info["check_only"])
        self.assertFalse(info["force_audit"])
        self.assertEqual(info["new_round_ids"], [])
        self.assertEqual(info["changed_files"], ["results.csv"])
        self.assertEqual(info["removed_files"], [])
        self.assertEqual(info["affected_round_ids"], ["01"])
        self.assertEqual(info["previous_run"], "runs/0001")
        self.assertEqual(info["agent"], "claude-code")
        self.assertEqual(info["changes_since_previous"], [])
        self.assertNotEqual(
            second["snapshot"]["fingerprint"], first["snapshot"]["fingerprint"]
        )

        status_info = verification_status(second["audit"], second["verification"])
        # The uncommitted CSV flip changes the current snapshot, but the two
        # audited rounds remain bound to their own commits (both 0.72).  The
        # historical L3 checks still pass; drift alone makes the check stale.
        self.assertEqual(status_info["status"], "partial")
        self.assertTrue(status_info["needs_reaudit"])
        self.assertEqual(status_info["failure_counts"]["total"], 0)
        self.assertTrue(status_info["l3"]["all_verified"])
        self.assertTrue(status_info["l2"]["all_verified"])
        self.assertEqual(second["verification"]["drift"]["status"], "changed")
        self.assertIs(second["verification"]["drift"]["check_only_stale"], True)
        self.assertEqual(second["verification"]["drift"]["changed_files"], ["results.csv"])
        self.assertEqual(second["verification"]["drift"]["affected_round_ids"], ["01"])
        self.assertEqual(status_info["drift"]["status"], "changed")
        self.assertTrue(status_info["drift"]["needs_reaudit"])
        # evidence.json/values.json keep the historical round views and report
        # the current-snapshot result separately.
        evidence = load_json(run2 / "evidence.json")
        current_sha = hashlib.sha256(
            (project / "results.csv").read_bytes()
        ).hexdigest()
        historical_sha = hashlib.sha256(
            (state_dir / "runs" / "0001" / "snapshot" / "files" / "results.csv").read_bytes()
        ).hexdigest()
        self.assertNotEqual(current_sha, historical_sha)
        result_entries = [
            entry for entry in evidence["files"] if entry["path"] == "results.csv"
        ]
        self.assertEqual({entry["round_id"] for entry in result_entries}, {"01", "02"})
        self.assertTrue(
            all(entry["sha256"] == historical_sha for entry in result_entries)
        )
        self.assertTrue(
            all(entry["evidence_scope"] == "historical_round" for entry in result_entries)
        )
        values = load_json(run2 / "values.json")
        self.assertEqual(values["summary"]["all_verified"], True)
        for check in values["checks"]:
            assertion = check["assertions"][0]
            self.assertEqual(check["evidence_scope"], "historical_round")
            self.assertEqual(assertion["actual"], 0.72)
            self.assertEqual(assertion["status"], "verified")
            self.assertEqual(assertion["current_actual"], -0.5)
            self.assertEqual(assertion["current_status"], "failed")
            self.assertEqual(check["current_status"], "failed")

        run_json = load_json(run2 / "run.json")
        self.assertEqual(run_json["status"], "checked")
        self.assertEqual(run_json["exit_code"], 1)
        self.assertEqual(run_json["verification"]["status"], "partial")
        self.assertTrue(run_json["verification"]["needs_reaudit"])
        self.assertEqual(run_json["drift"]["status"], "changed")
        self.assertEqual(run_json["audit_baseline_run"], "0001")

        report_html = (run2 / "report.html").read_text(encoding="utf-8")
        self.assertEqual(
            (state_dir / "report.html").read_text(encoding="utf-8"), report_html
        )
        if REPORT_HAS_VERIFICATION:
            self.assertIn("results.csv", report_html)
            self.assertTrue(
                "re-audit" in report_html.lower() or "重新审计" in report_html
            )
        if REPORT_HAS_MONITOR:
            self.assertIn("0002", report_html)

        state2 = load_json(state_dir / "state.json")
        self.assertEqual(len(state2["runs"]), 2)
        self.assertEqual(state2["runs"][1]["status"], "checked")
        self.assertEqual(state2["runs"][1]["exit_code"], 1)
        self.assertEqual(state2["runs"][1]["verification_status"], "partial")
        self.assertTrue(state2["runs"][1]["needs_reaudit"])
        self.assertEqual(state2["last_audit"]["run_id"], "0001")
        self.assertEqual(
            state2["last_audit"]["snapshot"]["fingerprint"],
            first["snapshot"]["fingerprint"],
        )
        self.assertEqual(state2["preferred_agent"], "claude-code")

        # A normal run without changes to the files since the check re-audits,
        # because the audit baseline still predates the flipped CSV.  The new
        # audit still checks the historical round commits, where the estimate
        # remains positive; the current-file flip is reported as current-only.
        third = run_monitor(project, runner=self.runner, now=NOW3)
        self.assertEqual(third["status"], "audited")
        self.assertEqual(third["run_id"], "0003")
        self.assertEqual(third["exit_code"], 0)
        self.assertEqual(run_count(self.counter), 2)
        self.assertEqual(third["monitor_info"]["changed_files"], [])
        self.assertEqual(third["monitor_info"]["new_round_ids"], [])
        self.assertEqual(verification_status(third["audit"], third["verification"])["status"], "verified")
        state3 = load_json(state_dir / "state.json")
        self.assertEqual(state3["last_audit"]["run_id"], "0003")

    def test_check_only_rejects_new_rounds_and_missing_prior_audit(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        first = run_monitor(project, runner=self.runner, now=NOW1)
        report1 = (state_dir / "runs" / "0001" / "report.html").read_bytes()
        state_before = (state_dir / "state.json").read_bytes()
        runs_before = sorted(path.name for path in (state_dir / "runs").iterdir())

        write(
            project / "notes" / "round-03.md",
            "# Round 03 — Extension\n\nExtension check recorded.\n",
        )
        git(project, "add", "notes/round-03.md")
        git(project, "commit", "-qm", "round three: extension")
        with self.assertRaises(MonitorError) as caught:
            run_monitor(project, runner=self.runner, check_only=True, now=NOW2)
        message = str(caught.exception)
        self.assertIn("check_only", message)
        self.assertIn("03", message)
        self.assertIn("new round", message)
        self.assertEqual((state_dir / "state.json").read_bytes(), state_before)
        self.assertEqual(
            sorted(path.name for path in (state_dir / "runs").iterdir()), runs_before
        )
        self.assertEqual((state_dir / "runs" / "0001" / "report.html").read_bytes(), report1)
        self.assertEqual(run_count(self.counter), 1)

        # A fresh project has no prior audit to check against.
        other = make_git_project(self.root / "other-case")["project"]
        with self.assertRaises(MonitorError) as caught:
            run_monitor(other, runner=self.runner, check_only=True, now=NOW2)
        self.assertIn("prior audit", str(caught.exception))
        self.assertFalse((other / ".roundweft").exists())
        self.assertEqual(run_count(self.counter), 1)

    def test_check_only_drift_without_l3_failure_still_exits_one(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        first = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW1
        )
        report1 = (state_dir / "runs" / "0001" / "report.html").read_bytes()
        # Changing an audited note's content keeps L2/L3 checks passing (line 1
        # and the CSV are untouched) but still changes the evidence snapshot.
        write(
            project / "notes" / "round-01.md",
            "# Round 01 — Initial pilot\n\nInitial estimate recorded.\n\n"
            "Additional note added after the audit.\n",
        )
        second = run_monitor(project, runner=self.runner, check_only=True, now=NOW2)
        self.assertEqual(second["status"], "checked")
        self.assertEqual(second["exit_code"], 1)
        self.assertEqual(second["run_id"], "0002")
        self.assertEqual(run_count(self.counter), 1)
        info = second["monitor_info"]
        self.assertEqual(info["changed_files"], ["notes/round-01.md"])
        self.assertEqual(info["affected_round_ids"], ["01"])
        self.assertEqual(second["verification"]["drift"]["status"], "changed")
        self.assertIs(second["verification"]["drift"]["check_only_stale"], True)
        status_info = verification_status(second["audit"], second["verification"])
        # Drift alone is "partial" rather than a hard failure, but still needs
        # a fresh audit and must exit non-zero.
        self.assertEqual(status_info["status"], "partial")
        self.assertTrue(status_info["needs_reaudit"])
        self.assertEqual(status_info["failure_counts"]["total"], 0)
        self.assertTrue(status_info["l2"]["all_verified"])
        report_html = (state_dir / "runs" / "0002" / "report.html").read_text(encoding="utf-8")
        if REPORT_HAS_VERIFICATION:
            self.assertTrue(
                "re-audit" in report_html.lower() or "重新审计" in report_html
            )
        self.assertEqual((state_dir / "runs" / "0001" / "report.html").read_bytes(), report1)
        state2 = load_json(state_dir / "state.json")
        self.assertEqual(state2["runs"][1]["verification_status"], "partial")
        self.assertTrue(state2["runs"][1]["needs_reaudit"])
        self.assertEqual(state2["runs"][1]["exit_code"], 1)


@unittest.skipUnless(HAS_GIT, "git is not available")
class MonitorIntegrityTests(MonitorTestCase):
    def test_rewritten_or_removed_history_raises_and_keeps_prior_state(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        first = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW1
        )
        report1 = (state_dir / "runs" / "0001" / "report.html").read_bytes()
        state_before = (state_dir / "state.json").read_bytes()
        runs_before = sorted(path.name for path in (state_dir / "runs").iterdir())

        # Rewrite the second commit so its hash changes while the file content
        # survives.  The stored round 02 no longer matches the inferred ref.
        git(project, "reset", "--soft", "HEAD~1")
        git(project, "commit", "-qm", "round two rewritten")
        self.assertNotEqual(head(project), fixture["second"])
        with self.assertRaises(MonitorError) as caught:
            run_monitor(project, runner=self.runner, now=NOW2)
        message = str(caught.exception)
        self.assertIn("timeline", message.lower())
        self.assertIn("--state-dir", message)
        self.assertEqual((state_dir / "state.json").read_bytes(), state_before)
        self.assertEqual(
            sorted(path.name for path in (state_dir / "runs").iterdir()), runs_before
        )
        self.assertEqual((state_dir / "runs" / "0001" / "report.html").read_bytes(), report1)
        self.assertEqual(run_count(self.counter), 1)

        # Removing rounds entirely is also a timeline change, even though the
        # remaining single commit would only be low-confidence on its own.
        git(project, "reset", "--hard", "HEAD~1")
        with self.assertRaises(MonitorError) as caught:
            run_monitor(project, runner=self.runner, now=NOW3)
        message = str(caught.exception)
        self.assertIn("timeline", message.lower())
        self.assertIn("--state-dir", message)
        self.assertEqual((state_dir / "state.json").read_bytes(), state_before)
        self.assertEqual(
            sorted(path.name for path in (state_dir / "runs").iterdir()), runs_before
        )
        self.assertEqual((state_dir / "runs" / "0001" / "report.html").read_bytes(), report1)
        self.assertEqual(run_count(self.counter), 1)

    def test_failed_runner_keeps_state_and_prior_report_intact(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        first = run_monitor(
            project, runner=self.runner, agent_name="claude-code", now=NOW1
        )
        state_before = (state_dir / "state.json").read_bytes()
        report1 = (state_dir / "runs" / "0001" / "report.html").read_bytes()
        stable_report_before = (state_dir / "report.html").read_bytes()
        audit1 = (state_dir / "runs" / "0001" / "audit.json").read_bytes()
        runs_before = sorted(path.name for path in (state_dir / "runs").iterdir())

        failing_runner = runner_command(self.counter, mode="fail")
        with self.assertRaises(MonitorError) as caught:
            run_monitor(project, runner=failing_runner, force=True, now=NOW2)
        message = str(caught.exception)
        self.assertIn("external audit failed", message)
        self.assertIn("runs", message.replace("\\", "/"))
        self.assertIn("state.json", message)
        self.assertEqual((state_dir / "state.json").read_bytes(), state_before)
        self.assertEqual((state_dir / "runs" / "0001" / "report.html").read_bytes(), report1)
        # A failed runner never replaces the stable latest-report pointer.
        self.assertEqual((state_dir / "report.html").read_bytes(), stable_report_before)
        self.assertEqual((state_dir / "runs" / "0001" / "audit.json").read_bytes(), audit1)
        # The failed run is kept for diagnosis but did not produce an audit.
        after = sorted(path.name for path in (state_dir / "runs").iterdir())
        self.assertEqual(len(after), len(runs_before) + 1)
        failed_dir = state_dir / "runs" / "0002"
        self.assertTrue((failed_dir / "snapshot" / "pack.json").is_file())
        self.assertTrue((failed_dir / "draft.json").is_file())
        self.assertTrue((failed_dir / "task").is_dir())
        self.assertFalse((failed_dir / "audit.json").exists())
        self.assertFalse((failed_dir / "report.html").exists())
        state_after_fail = load_json(state_dir / "state.json")
        self.assertEqual(len(state_after_fail["runs"]), 1)
        self.assertEqual(state_after_fail["latest_run"], "0001")

        # A later successful run skips the kept failed directory, never overwrites it.
        second = run_monitor(
            project,
            runner=self.runner,
            agent_name="claude-code",
            force=True,
            now=NOW3,
        )
        self.assertEqual(second["status"], "audited")
        self.assertEqual(second["run_id"], "0003")
        self.assertEqual(second["monitor_info"]["previous_run"], "runs/0001")
        self.assertTrue((state_dir / "runs" / "0003" / "report.html").is_file())
        self.assertEqual(
            (state_dir / "report.html").read_bytes(),
            (state_dir / "runs" / "0003" / "report.html").read_bytes(),
        )
        self.assertEqual((state_dir / "runs" / "0001" / "report.html").read_bytes(), report1)
        self.assertEqual((state_dir / "runs" / "0002" / "draft.json").is_file(), True)
        state_final = load_json(state_dir / "state.json")
        self.assertEqual([entry["run_id"] for entry in state_final["runs"]], ["0001", "0003"])
        self.assertEqual(state_final["last_audit"]["run_id"], "0003")
        self.assertEqual(state_final["preferred_agent"], "claude-code")
        self.assertFalse(state_final["runs"][1]["reused_audit"])
        self.assertTrue(state_final["runs"][1]["force_audit"])

    def test_corrupt_or_missing_state_is_not_silently_rewritten(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        first = run_monitor(project, runner=self.runner, now=NOW1)
        state_file = state_dir / "state.json"
        original_state = state_file.read_text(encoding="utf-8")
        audit_path = state_dir / "runs" / "0001" / "audit.json"
        original_audit = audit_path.read_text(encoding="utf-8")
        runs_before = sorted(path.name for path in (state_dir / "runs").iterdir())

        state_file.write_text("{not valid json", encoding="utf-8")
        self.assertIsNone(load_preferred_agent(project))
        with self.assertRaises(MonitorError) as caught:
            run_monitor(project, runner=self.runner, now=NOW2)
        self.assertIn("not valid JSON", str(caught.exception))
        self.assertEqual(state_file.read_text(encoding="utf-8"), "{not valid json")
        self.assertEqual(
            sorted(path.name for path in (state_dir / "runs").iterdir()), runs_before
        )
        self.assertEqual(run_count(self.counter), 1)

        state_file.write_text(original_state, encoding="utf-8")
        audit_path.unlink()
        with self.assertRaises(MonitorError) as caught:
            run_monitor(project, runner=self.runner, now=NOW2)
        message = str(caught.exception)
        self.assertIn("last audit", message)
        self.assertIn("--state-dir", message)
        self.assertEqual(state_file.read_text(encoding="utf-8"), original_state)
        self.assertEqual(
            sorted(path.name for path in (state_dir / "runs").iterdir()), runs_before
        )
        self.assertEqual(run_count(self.counter), 1)

        # Runs without state.json are not guessed at or re-initialized.
        audit_path.write_text(original_audit, encoding="utf-8")
        state_file.unlink()
        with self.assertRaises(MonitorError) as caught:
            run_monitor(project, runner=self.runner, now=NOW2)
        self.assertIn("no state.json", str(caught.exception))
        self.assertFalse(state_file.exists())
        self.assertEqual(run_count(self.counter), 1)

    def test_external_state_dir_custom_inside_state_dir_and_invalid_locations(self):
        # External state directory: nothing is written inside the project.
        external_case = self.root / "external-case"
        external_case.mkdir()
        external_project = make_git_project(external_case)["project"]
        external_state = external_case / "state"
        first = run_monitor(
            external_project,
            runner=self.runner,
            agent_name="claude-code",
            state_dir=external_state,
            now=NOW1,
        )
        self.assertEqual(first["status"], "audited")
        self.assertTrue((external_state / "state.json").is_file())
        self.assertTrue((external_state / "runs" / "0001" / "report.html").is_file())
        self.assertFalse((external_project / ".roundweft").exists())
        self.assertEqual(
            load_preferred_agent(external_project, state_dir=external_state),
            "claude-code",
        )
        self.assertIsNone(load_preferred_agent(external_project))
        reused = run_monitor(
            external_project, runner=None, state_dir=external_state, now=NOW2
        )
        self.assertEqual(reused["status"], "reused")
        self.assertEqual(reused["run_id"], "0002")
        self.assertEqual(run_count(self.counter), 1)

        # A custom state directory inside the project is always excluded.
        inside_case = self.root / "inside-case"
        inside_case.mkdir()
        inside_project = make_git_project(inside_case)["project"]
        inside_state = inside_project / "monitor-state"
        inside = run_monitor(
            inside_project,
            runner=self.runner,
            agent_name="claude-code",
            state_dir=inside_state,
            now=NOW1,
        )
        self.assertEqual(inside["status"], "audited")
        self.assertTrue((inside_state / "state.json").is_file())
        pack = load_json(
            inside_state / "runs" / "0001" / "snapshot" / "pack.json"
        )
        paths = {entry["path"] for entry in pack["files"]}
        self.assertFalse(any(path.startswith("monitor-state/") for path in paths))
        self.assertFalse(any(".roundweft" in path for path in paths))
        for source in inside["audit"]["envelope"]["round_sources"]:
            for path in source["paths"]:
                self.assertNotIn("monitor-state", path)
        self.assertEqual(
            [source["id"] for source in inside["audit"]["envelope"]["round_sources"]],
            ["01", "02"],
        )
        inside_reuse = run_monitor(
            inside_project, runner=None, state_dir=inside_state, now=NOW2
        )
        self.assertEqual(inside_reuse["status"], "reused")
        self.assertEqual(run_count(self.counter), 2)
        reused_pack = load_json(
            inside_state / "runs" / "0002" / "snapshot" / "pack.json"
        )
        self.assertFalse(
            any(
                entry["path"].startswith("monitor-state/")
                for entry in reused_pack["files"]
            )
        )

        # Invalid state locations are rejected before any work.
        invalid_case = self.root / "invalid-case"
        invalid_case.mkdir()
        invalid_project = make_git_project(invalid_case)["project"]
        with self.assertRaises(MonitorError):
            run_monitor(invalid_project, runner=self.runner, state_dir=invalid_project)
        self.assertFalse((invalid_project / "runs").exists())
        baseline = run_monitor(invalid_project, runner=self.runner, now=NOW1)
        snapshot_dir = Path(baseline["run_dir"]) / "snapshot"
        state_before = (invalid_project / ".roundweft" / "state.json").read_bytes()
        for bad_state in (snapshot_dir, snapshot_dir / "files"):
            with self.assertRaises(MonitorError):
                run_monitor(
                    invalid_project, runner=self.runner, state_dir=bad_state, now=NOW2
                )
        self.assertEqual(
            (invalid_project / ".roundweft" / "state.json").read_bytes(), state_before
        )
        self.assertEqual(
            sorted(path.name for path in (invalid_project / ".roundweft" / "runs").iterdir()),
            ["0001"],
        )

    def test_include_filter_is_applied_to_snapshot_and_round_sources(self):
        fixture = self.make_project()
        project = fixture["project"]
        state_dir = project / ".roundweft"
        result = run_monitor(
            project,
            runner=self.runner,
            include=("notes/**",),
            now=NOW1,
        )
        self.assertEqual(result["status"], "audited")
        self.assertEqual(result["exit_code"], 0)
        pack = load_json(state_dir / "runs" / "0001" / "snapshot" / "pack.json")
        paths = {entry["path"] for entry in pack["files"]}
        self.assertEqual(paths, {"notes/round-01.md", "notes/round-02.md"})
        sources = result["audit"]["envelope"]["round_sources"]
        self.assertEqual([source["paths"] for source in sources], [
            ["notes/round-01.md"],
            ["notes/round-02.md"],
        ])
        self.assertEqual(sources, [
            {"id": item["id"], "paths": item["paths"], "note": item["note"]}
            for item in result["rounds"]["rounds"]
        ])
        state = load_json(state_dir / "state.json")
        self.assertEqual(
            [item["paths"] for item in state["rounds"]],
            [["notes/round-01.md"], ["notes/round-02.md"]],
        )
        # results.csv is outside the snapshot, so the fixture emits no L3 checks.
        status_info = verification_status(result["audit"], result["verification"])
        self.assertEqual(status_info["status"], "partial")
        self.assertFalse(status_info["needs_reaudit"])
        self.assertEqual(run_count(self.counter), 1)

        reused = run_monitor(
            project, runner=None, include=("notes/**",), now=NOW2
        )
        self.assertEqual(reused["status"], "reused")
        self.assertEqual(reused["run_id"], "0002")
        self.assertEqual(run_count(self.counter), 1)


class MonitorConfirmationTests(MonitorTestCase):
    def make_plain_project(self, name: str = "plain-project"):
        self.cases += 1
        project = self.root / f"plain-{self.cases}" / name
        write(project / "results.csv", "metric,value\nestimate,0.72\n")
        write(project / "notes.md", "# Notes\n\nPlain research notes.\n")
        stamp = 1767571200.0  # 2026-01-05T00:00:00Z
        for path in (project / "results.csv", project / "notes.md"):
            os.utime(path, (stamp, stamp))
        return project

    def test_confirmation_required_stops_before_any_write_and_dry_run_is_read_only(self):
        project = self.make_plain_project()
        state_dir = project / ".roundweft"
        result = run_monitor(project, runner=self.runner, now="2026-01-10T00:00:00Z")
        self.assertEqual(result["status"], "needs_confirmation")
        self.assertEqual(result["exit_code"], 2)
        self.assertIsNone(result["run_id"])
        self.assertIsNone(result["run_dir"])
        self.assertIsNone(result["report"])
        self.assertIsNone(result["audit"])
        self.assertIsNone(result["snapshot"])
        self.assertIsNone(result["verification"])
        self.assertEqual(result["rounds"]["method"], "mtime")
        self.assertEqual(result["rounds"]["confidence"], "low")
        self.assertTrue(result["rounds"]["requires_confirmation"])
        self.assertEqual(len(result["rounds"]["rounds"]), 1)
        self.assertTrue(result["monitor_info"]["requires_confirmation"])
        self.assertEqual(result["monitor_info"]["round_inference"]["method"], "mtime")
        joined = " ".join(result["messages"])
        self.assertIn("--accept-inferred", joined)
        self.assertIn("--rounds-file", joined)
        self.assertIn("01:", joined)
        self.assertFalse(state_dir.exists())
        self.assertEqual(run_count(self.counter), 0)

        # A dry run respects the same confirmation gate and writes nothing.
        dry = run_monitor(
            project, runner=self.runner, dry_run=True, now="2026-01-10T00:00:00Z"
        )
        self.assertEqual(dry["status"], "needs_confirmation")
        self.assertEqual(dry["exit_code"], 2)
        self.assertFalse(state_dir.exists())
        self.assertEqual(run_count(self.counter), 0)

        accepted_dry = run_monitor(
            project,
            runner=self.runner,
            dry_run=True,
            accept_inferred=True,
            now="2026-01-10T00:00:00Z",
        )
        self.assertEqual(accepted_dry["status"], "dry_run")
        self.assertEqual(accepted_dry["exit_code"], 0)
        self.assertEqual(accepted_dry["rounds"]["method"], "mtime")
        self.assertEqual(accepted_dry["rounds"]["confidence"], "low")
        self.assertFalse(accepted_dry["rounds"]["requires_confirmation"])
        self.assertFalse(state_dir.exists())
        self.assertEqual(run_count(self.counter), 0)

    def test_accepted_mtime_timeline_audits_then_requires_acceptance_again(self):
        project = self.make_plain_project()
        state_dir = project / ".roundweft"
        first = run_monitor(
            project,
            runner=self.runner,
            agent_name="claude-code",
            accept_inferred=True,
            now="2026-01-10T00:00:00Z",
        )
        self.assertEqual(first["status"], "audited")
        self.assertEqual(first["exit_code"], 0)
        self.assertEqual(first["run_id"], "0001")
        self.assertEqual(first["monitor_info"]["round_inference"]["confidence"], "low")
        self.assertFalse(first["monitor_info"]["round_inference"]["requires_confirmation"])
        self.assertEqual(len(first["audit"]["rounds"]), 1)
        self.assertEqual(run_count(self.counter), 1)
        state = load_json(state_dir / "state.json")
        self.assertEqual([item["id"] for item in state["rounds"]], ["01"])
        self.assertEqual(state["rounds"][0]["source"]["kind"], "mtime")
        self.assertEqual(state["rounds"][0]["source"]["ref"], ".")
        self.assertEqual(state["rounds"][0]["source"]["date"], "2026-01-05")
        status_info = verification_status(first["audit"], first["verification"])
        self.assertEqual(status_info["status"], "verified")

        # Without explicit acceptance on later runs, nothing is audited.
        state_before = (state_dir / "state.json").read_bytes()
        stopped = run_monitor(project, runner=self.runner, now="2026-01-11T00:00:00Z")
        self.assertEqual(stopped["status"], "needs_confirmation")
        self.assertEqual(stopped["exit_code"], 2)
        self.assertEqual((state_dir / "state.json").read_bytes(), state_before)
        self.assertEqual(run_count(self.counter), 1)
        self.assertEqual(
            sorted(path.name for path in (state_dir / "runs").iterdir()), ["0001"]
        )

        # With acceptance and no changes, the prior audit is reused.
        reused = run_monitor(
            project,
            runner=None,
            accept_inferred=True,
            now="2026-01-12T00:00:00Z",
        )
        self.assertEqual(reused["status"], "reused")
        self.assertEqual(reused["exit_code"], 0)
        self.assertEqual(reused["run_id"], "0002")
        self.assertEqual(reused["monitor_info"]["agent"], "claude-code")
        self.assertEqual(reused["monitor_info"]["new_round_ids"], [])
        self.assertEqual(run_count(self.counter), 1)

    def test_declared_rounds_file_audits_and_can_grow(self):
        self.cases += 1
        project = self.root / f"declared-{self.cases}" / "project"
        write(project / "results.csv", "metric,value\nestimate,0.72\n")
        write(project / "notes" / "round-01.md", "# Round 01\n\nOpening.\n")
        write(project / "notes" / "round-02.md", "# Round 02\n\nFollow-up.\n")
        rounds_file = project / "rounds.json"
        declarations = [
            {
                "id": "r1",
                "paths": ["notes/round-01.md", "results.csv"],
                "note": "Opening notes.",
            },
            {"id": "r2", "paths": ["notes/round-02.md"], "note": "Follow-up."},
        ]
        rounds_file.write_text(json.dumps(declarations), encoding="utf-8")
        first = run_monitor(
            project,
            runner=self.runner,
            agent_name="claude-code",
            rounds_file=rounds_file,
            now=NOW1,
        )
        self.assertEqual(first["status"], "audited")
        self.assertEqual(first["exit_code"], 0)
        self.assertEqual(first["rounds"]["method"], "declared")
        self.assertEqual(first["rounds"]["confidence"], "high")
        self.assertEqual([item["id"] for item in first["audit"]["rounds"]], ["r1", "r2"])
        sources = first["audit"]["envelope"]["round_sources"]
        self.assertEqual(sources[0]["paths"], ["notes/round-01.md", "results.csv"])
        self.assertEqual(sources[0]["note"], "Opening notes.")
        self.assertEqual(sources[1]["paths"], ["notes/round-02.md"])
        self.assertEqual(sources[1]["note"], "Follow-up.")
        state1 = load_json(project / ".roundweft" / "state.json")
        self.assertEqual([item["id"] for item in state1["rounds"]], ["r1", "r2"])
        self.assertEqual(state1["rounds"][0]["source"], {"kind": "declared", "ref": "rounds.json"})
        self.assertEqual(state1["rounds"][0]["title"], "Declared round r1")
        self.assertEqual(run_count(self.counter), 1)
        self.assertEqual(
            verification_status(first["audit"], first["verification"])["status"],
            "verified",
        )

        # Appending a declared round grows the timeline without re-initializing.
        write(project / "notes" / "round-03.md", "# Round 03\n\nExtension.\n")
        declarations.append(
            {"id": "r3", "paths": ["notes/round-03.md"], "note": "Extension."}
        )
        rounds_file.write_text(json.dumps(declarations), encoding="utf-8")
        second = run_monitor(
            project,
            runner=self.runner,
            agent_name="claude-code",
            rounds_file=rounds_file,
            now=NOW2,
        )
        self.assertEqual(second["status"], "audited")
        self.assertEqual(second["exit_code"], 0)
        self.assertEqual(second["run_id"], "0002")
        self.assertEqual(run_count(self.counter), 2)
        info = second["monitor_info"]
        self.assertEqual(info["new_round_ids"], ["r3"])
        self.assertEqual(
            info["changed_files"], ["notes/round-03.md", "rounds.json"]
        )
        self.assertEqual(info["affected_round_ids"], ["r3"])
        state2 = load_json(project / ".roundweft" / "state.json")
        self.assertEqual([item["id"] for item in state2["rounds"]], ["r1", "r2", "r3"])
        for index in (0, 1):
            self.assertEqual(state2["rounds"][index], state1["rounds"][index])
        self.assertEqual(state2["rounds"][2]["title"], "Declared round r3")
        self.assertEqual(
            state2["rounds"][2]["source"], {"kind": "declared", "ref": "rounds.json"}
        )
        self.assertEqual(state2["preferred_agent"], "claude-code")
        self.assertEqual(second["verification"]["drift"]["status"], "unchanged")

    def test_check_only_flags_round_source_remapping_without_file_changes(self):
        self.cases += 1
        case = self.root / f"remap-{self.cases}"
        project = case / "project"
        write(project / "results.csv", "metric,value\nestimate,0.72\n")
        write(project / "notes" / "a.md", "# A\n\nFirst note.\n")
        write(project / "notes" / "b.md", "# B\n\nSecond note.\n")
        rounds_file = case / "rounds.json"  # outside the snapshot
        declarations = [
            {"id": "r1", "paths": ["notes/a.md", "results.csv"]},
            {"id": "r2", "paths": ["notes/b.md"]},
        ]
        rounds_file.write_text(json.dumps(declarations), encoding="utf-8")
        first = run_monitor(
            project,
            runner=self.runner,
            rounds_file=rounds_file,
            now=NOW1,
        )
        self.assertEqual(first["status"], "audited")
        self.assertEqual(first["exit_code"], 0)
        self.assertEqual(run_count(self.counter), 1)
        first_fingerprint = first["snapshot"]["fingerprint"]

        # Swap the declared source paths between the same round ids.  The
        # rounds file is outside the project, so the snapshot is byte-identical.
        declarations[0]["paths"] = ["notes/b.md"]
        declarations[1]["paths"] = ["notes/a.md"]
        rounds_file.write_text(json.dumps(declarations), encoding="utf-8")
        checked = run_monitor(
            project,
            runner=self.runner,
            check_only=True,
            rounds_file=rounds_file,
            now=NOW2,
        )
        self.assertEqual(checked["status"], "checked")
        self.assertEqual(checked["exit_code"], 1)
        self.assertEqual(run_count(self.counter), 1)
        self.assertEqual(checked["snapshot"]["fingerprint"], first_fingerprint)
        self.assertEqual(checked["monitor_info"]["changed_files"], [])
        self.assertEqual(checked["monitor_info"]["new_round_ids"], [])
        drift = checked["verification"]["drift"]
        self.assertEqual(drift["status"], "changed")
        self.assertIs(drift["check_only_stale"], True)
        self.assertEqual(drift["changed_files"], [])
        self.assertEqual(drift["affected_round_ids"], ["r1", "r2"])
        self.assertIn("source paths differ", drift["reason"])
        status_info = verification_status(checked["audit"], checked["verification"])
        self.assertEqual(status_info["status"], "partial")
        self.assertTrue(status_info["needs_reaudit"])
        state = load_json(project / ".roundweft" / "state.json")
        self.assertEqual(
            [item["paths"] for item in state["rounds"]],
            [["notes/b.md"], ["notes/a.md"]],
        )
        self.assertEqual(state["last_audit"]["run_id"], "0001")
        self.assertEqual(
            state["last_audit"]["round_sources"][0]["paths"],
            ["notes/a.md", "results.csv"],
        )


if __name__ == "__main__":
    unittest.main()
