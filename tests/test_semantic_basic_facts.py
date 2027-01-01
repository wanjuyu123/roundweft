"""Semantic-entry integration tests for same-snapshot Basic facts (v0.0.13)."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.basic_facts import validate_basic_facts_identity
from roundweft.handoff import HandoffError, build_brief
from roundweft.monitor import run_monitor

ROOT = Path(__file__).resolve().parents[1]
AUDITOR = ROOT / "tests" / "fixtures" / "basic_facts_auditor.py"
NOW1 = "2026-01-01T00:00:00Z"
NOW2 = "2026-01-02T00:00:00Z"
NOW3 = "2026-01-03T00:00:00Z"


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


def make_project(
    root: Path,
    name: str = "semantic-basic-facts",
    *,
    value: str = "0.72",
    note_old: str = (
        "# Round 01\n\n## Conclusion\nC1: The evidence supports the hypothesis.\n"
    ),
) -> Path:
    project = root / name
    project.mkdir(parents=True)
    git(project, "init", "-q")
    write(project / "results.csv", f"metric,value\nestimate,{value}\n")
    write(project / "notes" / "round-01.md", note_old)
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "round one")
    write(project / "notes" / "round-02.md", "# Round 02\n\nFollow-up.\n")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "round two")
    return project


def runner(*extra: str) -> list[str]:
    return [
        sys.executable,
        str(AUDITOR),
        "--request",
        "{request}",
        "--output",
        "{output}",
        *extra,
    ]


class SemanticBasicFactsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_fixture_consumes_facts_and_numeric_conflict_keeps_both_sides(self):
        project = make_project(self.root, value="-0.25")
        result = run_monitor(
            project,
            runner=runner(),
            agent_name="basic-facts-fake",
            now=NOW1,
        )
        self.assertEqual(result["status"], "audited")
        self.assertEqual(result["exit_code"], 1)
        run_dir = Path(result["run_dir"])
        facts_path = run_dir / "basic-facts.json"
        self.assertTrue(facts_path.is_file())
        facts = read_json(facts_path)
        identity = facts["identity"]
        self.assertEqual(identity["project_id"], result["audit"]["project"]["id"])
        self.assertEqual(identity["envelope_id"], result["audit"]["envelope"]["id"])
        self.assertEqual(identity["envelope_version"], result["audit"]["envelope"]["version"])
        self.assertEqual(identity["snapshot_fingerprint"], result["snapshot"]["fingerprint"])
        self.assertTrue(identity["scope_fingerprint"])
        self.assertEqual(facts["kind"], "basic_snapshot_facts")
        self.assertTrue(
            any(table.get("path") == "results.csv" for table in facts["tables"])
        )
        conflicts = facts["conflicts"]
        numeric = [
            item for item in conflicts if item.get("kind") == "agent_vs_numeric_fact"
        ]
        self.assertTrue(numeric)
        conflict = numeric[0]
        self.assertEqual(conflict["status"], "conflict")
        self.assertEqual(conflict["agent_side"]["expected"], 0)
        self.assertEqual(conflict["agent_side"]["op"], "gt")
        self.assertEqual(conflict["fact_side"]["actual"], -0.25)
        self.assertEqual(conflict["fact_side"]["path"], "results.csv")
        self.assertIn("does not decide", conflict["note"])

        task_dir = run_dir / "task"
        self.assertTrue((task_dir / "basic-facts.json").is_file())
        request = read_json(task_dir / "request.json")
        self.assertEqual(request["basic_facts"]["file"], "basic-facts.json")
        self.assertEqual(
            request["basic_facts"]["identity"]["snapshot_fingerprint"],
            result["snapshot"]["fingerprint"],
        )
        self.assertIn("ROUNDWEFT_BASIC_FACTS", request["environment"])
        task_text = (task_dir / "TASK.md").read_text(encoding="utf-8")
        self.assertIn("basic-facts.json", task_text)
        self.assertIn("Basic facts", task_text)
        audit = read_json(run_dir / "audit.json")
        marker = f"basic-facts:0.1:{result['snapshot']['fingerprint'][:8]}:"
        self.assertTrue(
            all(marker in item["summary"] for item in audit["rounds"])
        )
        report = (run_dir / "report.html").read_text(encoding="utf-8")
        for needle in (
            'id="basic-facts"',
            "Directly checkable facts",
            "Rule-identified",
            "Agent interpretation",
            "冲突保留",
            "agent_vs_numeric_fact",
            "-0.25",
            "代理 / Agent",
            "Basic fact / 事实或规则",
        ):
            self.assertIn(needle, report)
        messages = "\n".join(result["messages"])
        self.assertIn("Basic facts:", messages)
        self.assertIn("Basic fact conflicts:", messages)

    def test_stale_cache_and_other_project_facts_are_not_mixed(self):
        project = make_project(self.root)
        first = run_monitor(
            project, runner=runner(), agent_name="basic-facts-fake", now=NOW1
        )
        run1 = Path(first["run_dir"])
        first_facts = read_json(run1 / "basic-facts.json")
        # Plant a stale/foreign cache where a naive implementation might look.
        stale = copy.deepcopy(first_facts)
        stale["identity"]["project_id"] = "proj-other-project"
        stale["identity"]["snapshot_fingerprint"] = "0" * 64
        stale["secret_marker"] = "STALE_CACHE_SECRET"
        (run1 / "basic-facts.json").write_text(
            json.dumps(stale), encoding="utf-8"
        )
        write(
            project / "notes" / "round-02.md",
            "# Round 02\n\nFollow-up changed.\n",
        )
        second = run_monitor(
            project, runner=runner(), agent_name="basic-facts-fake", now=NOW2
        )
        self.assertIn(second["status"], {"audited"})
        run2 = Path(second["run_dir"])
        self.assertNotEqual(run1, run2)
        second_facts = read_json(run2 / "basic-facts.json")
        dump = json.dumps(second_facts)
        self.assertNotIn("STALE_CACHE_SECRET", dump)
        self.assertNotEqual(
            second_facts["identity"]["snapshot_fingerprint"],
            "0" * 64,
        )
        self.assertEqual(
            second_facts["identity"]["snapshot_fingerprint"],
            second["snapshot"]["fingerprint"],
        )
        report = (run2 / "report.html").read_text(encoding="utf-8")
        self.assertNotIn("STALE_CACHE_SECRET", report)

        # Explicit identity validation rejects another project, envelope,
        # version, snapshot or scope.
        expected = {
            "project_id": second_facts["identity"]["project_id"],
            "envelope_id": second_facts["identity"]["envelope_id"],
            "envelope_version": second_facts["identity"]["envelope_version"],
            "snapshot_fingerprint": second_facts["identity"]["snapshot_fingerprint"],
            "scope_fingerprint": second_facts["identity"]["scope_fingerprint"],
        }
        self.assertEqual(validate_basic_facts_identity(second_facts, **expected), [])
        for key, wrong in (
            ("project_id", "proj-other-project"),
            ("envelope_id", "env-other"),
            ("envelope_version", 99),
            ("snapshot_fingerprint", "f" * 64),
            ("scope_fingerprint", "e" * 64),
        ):
            bad = dict(expected)
            bad[key] = wrong
            self.assertTrue(
                validate_basic_facts_identity(second_facts, **bad),
                key,
            )
        self.assertTrue(
            validate_basic_facts_identity(
                second_facts,
                **expected,
                manifest_files={"unrelated.md"},
            )
        )
        draft = read_json(run2 / "draft.json")
        wrong_facts = copy.deepcopy(second_facts)
        wrong_facts["identity"]["project_id"] = "proj-other-project"
        with self.assertRaises(HandoffError):
            build_brief(
                draft,
                run2 / "snapshot",
                self.root / "bad-brief",
                basic_facts=wrong_facts,
            )

    def test_rule_finding_and_agent_wording_conflict(self):
        note_old = "# Round 01\n\n## Conclusion\nC1: The evidence supports the hypothesis.\n"
        project = make_project(self.root, note_old=note_old)
        first = run_monitor(
            project, runner=runner(), agent_name="basic-facts-fake", now=NOW1
        )
        self.assertEqual(first["status"], "audited")
        write(
            project / "notes" / "round-01.md",
            "# Round 01\n\n## Conclusion\nC1: The evidence does not support the hypothesis.\n",
        )
        second = run_monitor(
            project,
            runner=runner("--wording-positive"),
            agent_name="basic-facts-fake",
            now=NOW2,
        )
        self.assertEqual(second["status"], "audited")
        run2 = Path(second["run_dir"])
        facts = read_json(run2 / "basic-facts.json")
        findings = facts["rule_findings"]
        conclusion = next(item for item in findings if item.get("id") == "C1")
        self.assertEqual(conclusion["status"], "modified")
        self.assertEqual(conclusion["category"], "conclusion")
        aspect = conclusion["aspects"][0]
        self.assertEqual(aspect["aspect"], "support_status")
        self.assertEqual(aspect["before"], "supported")
        self.assertEqual(aspect["after"], "not_supported")
        self.assertEqual(conclusion["rule"]["id"], "conclusion.support_status")
        self.assertTrue(
            any(
                item.get("kind") == "agent_vs_rule_wording"
                for item in facts["conflicts"]
            )
        )
        conflict = next(
            item
            for item in facts["conflicts"]
            if item.get("kind") == "agent_vs_rule_wording"
        )
        self.assertEqual(conflict["agent_side"]["reading"], "supported")
        self.assertEqual(conflict["fact_side"]["id"], "C1")
        self.assertIn("does not adjudicate", conflict["note"])
        report = (run2 / "report.html").read_text(encoding="utf-8")
        self.assertIn("conclusion.support_status", report)
        self.assertIn("C1", report)
        self.assertIn("agent_vs_rule_wording", report)
        self.assertIn("does not support", report)

    def test_excluded_material_is_not_sent_to_agent(self):
        project = make_project(self.root)
        secret = "SECRET_EXCLUDED_HYPOTHESIS_TEXT"
        write(
            project / "secret.md",
            f"## Hypothesis\nH1: {secret}\n",
        )
        # Keep a visible source in this round so that the monitor can audit it.
        write(project / "visible-note.md", "Method: OLS\n")
        git(project, "add", "-A")
        git(project, "commit", "-q", "-m", "add excluded secret")
        result = run_monitor(
            project,
            runner=runner(),
            agent_name="basic-facts-fake",
            exclude=["secret.md"],
            now=NOW1,
        )
        self.assertEqual(result["status"], "audited")
        run_dir = Path(result["run_dir"])
        task_dir = run_dir / "task"
        manifest = read_json(run_dir / "snapshot" / "pack.json")
        self.assertNotIn(
            "secret.md", [entry["path"] for entry in manifest["files"]]
        )
        for path in (
            run_dir / "basic-facts.json",
            task_dir / "basic-facts.json",
            task_dir / "request.json",
            task_dir / "TASK.md",
            run_dir / "report.html",
        ):
            if path.is_file():
                self.assertNotIn(secret, path.read_text(encoding="utf-8"), path)

    def test_dry_run_and_check_only_do_not_write_basic_state_or_artifact(self):
        project = make_project(self.root)
        state = self.root / "monitor-state"
        dry = run_monitor(
            project,
            runner=runner(),
            state_dir=state,
            dry_run=True,
            now=NOW1,
        )
        self.assertEqual(dry["status"], "dry_run")
        self.assertFalse(state.exists())
        first = run_monitor(
            project,
            runner=runner(),
            state_dir=state,
            now=NOW1,
        )
        self.assertEqual(first["status"], "audited")
        self.assertFalse((state / "basic").exists())
        checked = run_monitor(
            project,
            runner=runner(),
            state_dir=state,
            check_only=True,
            now=NOW2,
        )
        self.assertEqual(checked["status"], "checked")
        self.assertFalse((state / "basic").exists())
        checked_run = Path(checked["run_dir"])
        self.assertFalse((checked_run / "basic-facts.json").exists())
        self.assertTrue((checked_run / "report.html").is_file())
        report = (checked_run / "report.html").read_text(encoding="utf-8")
        self.assertIn('id="basic-facts"', report)

    def test_basic_remains_independent_of_semantic_entry(self):
        project = make_project(self.root)
        first = run_monitor(
            project, runner=runner(), agent_name="basic-facts-fake", now=NOW1
        )
        self.assertEqual(first["status"], "audited")
        state_file = project / ".roundweft" / "state.json"
        before = state_file.read_bytes()
        from roundweft.basic_mode import run_basic

        basic = run_basic(project, strategy="git", now=NOW2)
        self.assertEqual(basic["status"], "observed")
        self.assertIn("No model or API calls", "\n".join(basic["messages"]))
        self.assertEqual(state_file.read_bytes(), before)
        self.assertTrue(
            (project / ".roundweft" / "basic" / "report.html").is_file()
        )


if __name__ == "__main__":
    unittest.main()
