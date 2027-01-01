"""Historical-evidence privacy authorization and sensitive-content preflight.

The production default is deny: an external auditor may read original Git
historical content only after ``--allow-historical-model-access`` (or the
``ROUNDWEFT_ALLOW_HISTORICAL_MODEL_ACCESS`` environment variable), and flagged
sensitive historical files additionally need ``--allow-sensitive-history`` (or
``ROUNDWEFT_ALLOW_SENSITIVE_HISTORY``).  Local L2/L3 verification keeps using
the full historical views without either flag.

``tests/__init__.py`` opts the existing Git monitor tests into both flags; the
tests here remove those variables (or pass explicit ``False``) so default-deny
and the two gates are exercised directly.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from roundweft.history_privacy import (
    ENV_ALLOW_HISTORICAL_MODEL_ACCESS,
    ENV_ALLOW_SENSITIVE_HISTORY,
    MAX_FINDING_MATCHES,
    SCAN_MAX_BYTES,
    scan_round_evidence,
    summarize_history_scope,
)
from roundweft.monitor import MonitorError, run_monitor
from tests.test_monitor import (
    HAS_GIT,
    NOW1,
    NOW2,
    NOW3,
    commit_all,
    git,
    load_json,
    make_git_project,
    run_count,
    runner_command,
    write,
)

ROOT = Path(__file__).resolve().parents[1]
MONITOR_AUDITOR = ROOT / "tests" / "fixtures" / "monitor_auditor.py"
HISTORY_AUDITOR = ROOT / "tests" / "fixtures" / "history_auditor.py"

AUTH_ENV_KEYS = (
    ENV_ALLOW_HISTORICAL_MODEL_ACCESS,
    ENV_ALLOW_SENSITIVE_HISTORY,
)

# Synthetic markers used only in temporary fixture projects.
FAKE_PASSWORD = "FixtureSecretValue123"
FAKE_EMAIL = "fixture.person@example.invalid"
FAKE_AWS_KEY = "AKIAIOSFODNN7EXAMPLE"
FAKE_CN_ID = "110101199003071234"


@contextmanager
def authorization_env(**overrides: str):
    """Run with both authorization environment variables cleared, then restore."""
    saved = {key: os.environ.get(key) for key in AUTH_ENV_KEYS}
    for key in AUTH_ENV_KEYS:
        os.environ.pop(key, None)
    try:
        os.environ.update(overrides)
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def make_secret_project(root: Path, name: str = "secret-project") -> dict:
    """Two committed rounds: round 01 has fake sensitive content, round 02 removes it."""
    project = root / name
    project.mkdir(parents=True)
    git(project, "init", "-q")
    write(project / "results.csv", "metric,value\nestimate,0.15\n")
    write(
        project / "notes.md",
        "# Round 01\n\n"
        "Baseline estimate: 0.15.\n"
        f"password = {FAKE_PASSWORD}\n"
        f"contact {FAKE_EMAIL}\n"
        "This is confidential.\n",
    )
    first = commit_all(project, "round one: baseline with sensitive notes")
    write(project / "results.csv", "metric,value\nestimate,0.42\n")
    write(
        project / "notes.md",
        "# Round 02\n\nRevised estimate: 0.42. Sensitive notes removed.\n",
    )
    second = commit_all(project, "round two: revised estimate")
    return {"project": project, "first": first, "second": second}


def notes_observer_runner(root: Path, counter: Path) -> list[str]:
    """Build a runner that records round-view notes, then delegates to history_auditor.

    The wrapper is written to the temporary test root, not the repository.  It
    reads each round's own historical ``notes.md`` from ``ROUNDWEFT_ROUND_EVIDENCE``
    and writes ``.notes-observations.json`` into the task workdir; it then runs
    ``tests/fixtures/history_auditor.py`` so the emitted audit is valid and its
    own historical observations are available too.
    """
    script = root / "notes_observer_runner.py"
    lines = [
        "import json, os, subprocess, sys",
        "from pathlib import Path",
        "counter = Path(sys.argv[1])",
        "auditor = sys.argv[2]",
        "counter.parent.mkdir(parents=True, exist_ok=True)",
        "with counter.open('a', encoding='utf-8') as stream:",
        "    stream.write('run\\n')",
        "evidence = json.loads(",
        "    Path(os.environ['ROUNDWEFT_ROUND_EVIDENCE']).read_text(encoding='utf-8')",
        ")",
        "observations = {}",
        "for rid, entry in (evidence.get('rounds') or {}).items():",
        "    path = Path(entry['files_root']) / 'notes.md'",
        "    observations[rid] = (",
        "        path.read_text(encoding='utf-8') if path.is_file() else None",
        "    )",
        "workdir = Path(os.environ['ROUNDWEFT_WORKDIR'])",
        "(workdir / '.notes-observations.json').write_text(",
        "    json.dumps(observations, ensure_ascii=False), encoding='utf-8'",
        ")",
        "result = subprocess.run(",
        "    [",
        "        sys.executable,",
        "        auditor,",
        "        '--request',",
        "        os.environ['ROUNDWEFT_REQUEST'],",
        "        '--output',",
        "        os.environ['ROUNDWEFT_OUTPUT'],",
        "    ],",
        "    capture_output=True,",
        "    text=True,",
        "    encoding='utf-8',",
        ")",
        "if result.stderr:",
        "    print(result.stderr, file=sys.stderr)",
        "raise SystemExit(result.returncode)",
    ]
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return [sys.executable, str(script), str(counter), str(HISTORY_AUDITOR)]


def round_meta(files_root: Path) -> dict:
    return {
        "rounds": {
            "01": {
                "available": True,
                "round_id": "01",
                "files_root": str(files_root),
                "reason": None,
            }
        }
    }


class HistoryPrivacyScanTests(unittest.TestCase):
    """Pure scan/summary behavior; no Git or monitor state involved."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="roundweft-privacy-scan-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_pattern_categories_masking_lines_and_path_matches(self):
        files = self.root / "01" / "files"
        (files / "notes").mkdir(parents=True)
        write(
            files / "notes" / "notes.md",
            "# Round 01\n\n"
            f"password = {FAKE_PASSWORD}\n"
            "This is confidential.\n",
        )
        write(
            files / "contact.csv",
            "comment\n"
            f"{FAKE_EMAIL}\n"
            f"id {FAKE_CN_ID}\n"
            f"aws {FAKE_AWS_KEY}\n",
        )
        write(files / "clean.py", "value = 1\n")
        write(files / "private-notes.md", "nothing sensitive written here\n")
        write(files / "secrets.json", '{"status": "ok"}\n')
        binary = files / "blob.bin"
        binary.write_bytes(b"\x00\x01\x02" + FAKE_PASSWORD.encode("utf-8"))

        scan = scan_round_evidence(round_meta(files))
        serialized = json.dumps(scan, ensure_ascii=False)

        # Raw matched values are never returned, not even in masked previews.
        for raw in (FAKE_PASSWORD, FAKE_EMAIL, FAKE_AWS_KEY, FAKE_CN_ID):
            self.assertNotIn(raw, serialized)

        self.assertEqual(scan["privacy_version"], "0.1")
        self.assertEqual(scan["scanned_rounds"], ["01"])
        self.assertEqual(scan["scanned_files"], 5)
        self.assertEqual(scan["categories"], {
            "credentials": 3,
            "personal_data": 1,
            "confidential": 2,
        })
        self.assertEqual(scan["rounds"]["01"]["files"], 5)
        self.assertEqual(scan["rounds"]["01"]["total_files"], 6)
        self.assertEqual(scan["rounds"]["01"]["findings"], 4)
        self.assertEqual(scan["rounds"]["01"]["categories"], scan["categories"])
        self.assertEqual(
            [item["path"] for item in scan["skipped_binary_files"]], ["blob.bin"]
        )
        self.assertTrue(
            any("not exhaustive" in item for item in scan["limitations"])
        )

        by_path = {item["path"]: item for item in scan["findings"]}
        self.assertEqual(
            set(by_path),
            {"notes/notes.md", "contact.csv", "private-notes.md", "secrets.json"},
        )

        notes = by_path["notes/notes.md"]
        self.assertEqual(notes["categories"], ["credentials", "confidential"])
        self.assertEqual(notes["line_numbers"], [3, 4])
        self.assertIn("pas…", notes["masked_preview"])
        self.assertNotIn(FAKE_PASSWORD, notes["masked_preview"])
        self.assertEqual(notes["previews"][0]["kind"], "credential_assignment")
        self.assertTrue(notes["content_scanned"])
        self.assertFalse(notes["truncated"])

        contact = by_path["contact.csv"]
        self.assertEqual(contact["categories"], ["credentials", "personal_data"])
        self.assertEqual(contact["line_numbers"], [2, 3, 4])
        kinds = set(contact["kinds"])
        self.assertIn("email_address", kinds)
        self.assertIn("cn_resident_id", kinds)
        self.assertIn("aws_access_key", kinds)
        # The AWS key is a credential even though it sits in a contact file.
        self.assertIn("credentials", contact["categories"])

        # Path-based matches work even when only the path is sensitive.
        self.assertEqual(by_path["private-notes.md"]["categories"], ["confidential"])
        self.assertEqual(by_path["private-notes.md"]["line_numbers"], [])
        self.assertIn("advisory_path_keyword", by_path["private-notes.md"]["kinds"])
        self.assertEqual(by_path["secrets.json"]["categories"], ["credentials"])
        self.assertIn("sensitive_path_name", by_path["secrets.json"]["kinds"])

        # A binary file with a secret and no sensitive path is skipped entirely.
        self.assertNotIn("blob.bin", by_path)
        # The clean file has no finding.
        self.assertNotIn("clean.py", by_path)

    def test_deduplicates_per_line_caps_matches_and_marks_truncation(self):
        files = self.root / "01" / "files"
        files.mkdir(parents=True)
        write(
            files / "repeat.md",
            f"{FAKE_EMAIL} {FAKE_EMAIL}\nsecond {FAKE_EMAIL}\n",
        )
        write(
            files / "many.md",
            "\n".join(
                f"password = FixtureSecretValue{index:02d}abcd"
                for index in range(MAX_FINDING_MATCHES + 5)
            )
            + "\n",
        )
        scan = scan_round_evidence(round_meta(files))
        by_path = {item["path"]: item for item in scan["findings"]}

        repeat = by_path["repeat.md"]
        self.assertEqual(repeat["total_matches"], 2)
        self.assertEqual(repeat["line_numbers"], [1, 2])
        self.assertFalse(repeat["truncated"])

        many = by_path["many.md"]
        self.assertTrue(many["truncated"])
        self.assertEqual(many["total_matches"], MAX_FINDING_MATCHES + 5)
        self.assertEqual(many["reported_matches"], MAX_FINDING_MATCHES)
        self.assertEqual(len(many["previews"]), MAX_FINDING_MATCHES)
        self.assertEqual(len(many["line_numbers"]), 8)
        self.assertTrue(many["line_numbers_truncated"])
        self.assertEqual(len(scan["finding_truncations"]), 1)
        self.assertEqual(scan["finding_truncations"][0]["path"], "many.md")
        self.assertEqual(
            scan["finding_truncations"][0]["total_matches"],
            MAX_FINDING_MATCHES + 5,
        )

    def test_binary_skip_and_file_scan_cap(self):
        files = self.root / "01" / "files"
        files.mkdir(parents=True)
        binary = files / "blob.bin"
        binary.write_bytes(b"\x00\x01" + FAKE_PASSWORD.encode("utf-8"))
        big = files / "big.md"
        big.write_bytes(
            b"a" * SCAN_MAX_BYTES
            + b"\n"
            + f"password = {FAKE_PASSWORD}\n".encode("utf-8")
        )

        scan = scan_round_evidence(round_meta(files))
        self.assertEqual(scan["scanned_files"], 1)
        self.assertEqual(scan["scanned_bytes"], SCAN_MAX_BYTES)
        self.assertEqual(scan["findings"], [])
        self.assertEqual(
            [item["path"] for item in scan["skipped_binary_files"]], ["blob.bin"]
        )
        self.assertEqual(
            [item["path"] for item in scan["truncated_files"]], ["big.md"]
        )
        self.assertTrue(any("scan cap" in item for item in scan["limitations"]))

    def test_scope_counts_material_categories_bytes_and_round_filter(self):
        root = self.root
        round_one = root / "01" / "files"
        round_two = root / "02" / "files"
        round_one.mkdir(parents=True)
        round_two.mkdir(parents=True)
        write(round_one / "code.py", "x = 1\n")
        write(round_one / "notes.md", "# notes\n")
        write(round_one / "results.csv", "metric,value\nestimate,0.1\n")
        write(round_one / "config.yaml", "seed: 1\n")
        (round_one / "data.bin").write_bytes(b"\x00\x01\x02")
        write(round_two / "extra.py", "y = 2\n")
        metadata = {
            "rounds": {
                "01": {
                    "available": True,
                    "files_root": str(round_one),
                    "round_id": "01",
                },
                "02": {
                    "available": True,
                    "files_root": str(round_two),
                    "round_id": "02",
                },
                "03": {
                    "available": False,
                    "files_root": None,
                    "reason": "round source kind is 'path', not a Git commit",
                    "round_id": "03",
                },
            }
        }
        scope = summarize_history_scope(metadata)
        self.assertEqual(scope["available_round_ids"], ["01", "02"])
        self.assertEqual(scope["unavailable_round_ids"], ["03"])
        self.assertEqual(scope["file_count"], 6)
        round_one_files = (
            round_one / "code.py",
            round_one / "notes.md",
            round_one / "results.csv",
            round_one / "config.yaml",
            round_one / "data.bin",
        )
        round_one_bytes = sum(path.stat().st_size for path in round_one_files)
        round_two_bytes = (round_two / "extra.py").stat().st_size
        expected_bytes = round_one_bytes + round_two_bytes
        self.assertEqual(scope["total_bytes"], expected_bytes)
        self.assertEqual(
            {key: value["files"] for key, value in scope["categories"].items()},
            {"code": 2, "notes-paper": 1, "tables": 1, "config-other": 2},
        )
        self.assertEqual(scope["rounds"]["01"]["files"], 5)
        self.assertEqual(scope["rounds"]["01"]["bytes"], round_one_bytes)
        self.assertFalse(scope["rounds"]["03"]["available"])
        self.assertEqual(scope["rounds"]["03"]["files"], 0)

        only_two = summarize_history_scope(metadata, round_ids=["02"])
        self.assertEqual(only_two["available_round_ids"], ["02"])
        self.assertEqual(only_two["file_count"], 1)
        self.assertEqual(only_two["total_bytes"], round_two_bytes)
        self.assertEqual(
            {key: value["files"] for key, value in only_two["categories"].items()},
            {"code": 1, "notes-paper": 0, "tables": 0, "config-other": 0},
        )
        only_three = summarize_history_scope(metadata, round_ids=["03"])
        self.assertEqual(only_three["file_count"], 0)
        self.assertEqual(only_three["available_round_ids"], [])
        self.assertEqual(only_three["unavailable_round_ids"], ["03"])

    def test_scan_respects_round_filter_and_skips_unavailable_views(self):
        root = self.root
        round_one = root / "01" / "files"
        round_two = root / "02" / "files"
        round_one.mkdir(parents=True)
        round_two.mkdir(parents=True)
        write(round_one / "notes.md", f"password = {FAKE_PASSWORD}\n")
        write(round_two / "notes.md", "clean follow-up notes\n")
        metadata = {
            "rounds": {
                "01": {"available": True, "files_root": str(round_one)},
                "02": {"available": True, "files_root": str(round_two)},
                "03": {"available": False, "files_root": None},
            }
        }
        only_two = scan_round_evidence(metadata, round_ids=["02", "03"])
        self.assertEqual(only_two["scanned_rounds"], ["02"])
        self.assertEqual(only_two["skipped_rounds"], ["03"])
        self.assertEqual(only_two["findings"], [])
        self.assertEqual(only_two["scanned_files"], 1)
        self.assertEqual(only_two["categories"], {
            "credentials": 0,
            "personal_data": 0,
            "confidential": 0,
        })
        only_one = scan_round_evidence(metadata, round_ids=["01"])
        self.assertEqual(only_one["scanned_rounds"], ["01"])
        self.assertEqual(len(only_one["findings"]), 1)
        self.assertEqual(only_one["findings"][0]["path"], "notes.md")


@unittest.skipUnless(HAS_GIT, "git is not available")
class HistoryPrivacyMonitorTests(unittest.TestCase):
    """Monitor gate, preflight messages, artifacts and history-aware runner."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="roundweft-privacy-monitor-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.counter = self.root / "runner-counter.log"
        self.runner = runner_command(self.counter)

    def test_git_history_requires_flag_and_authorized_run_shows_scope(self):
        fixture = make_git_project(self.root)
        project = fixture["project"]
        state_dir = project / ".roundweft"

        with authorization_env():
            with self.assertRaises(MonitorError) as caught:
                run_monitor(project, runner=self.runner, now=NOW1)
        message = str(caught.exception)
        self.assertIn("Historical evidence is available", message)
        self.assertIn("--allow-historical-model-access", message)
        self.assertIn("--basic", message)
        self.assertIn("material categories:", message)
        for category in ("code=", "notes-paper=", "tables=", "config-other="):
            self.assertIn(category, message)
        self.assertIn("round(s) 01", message)
        self.assertIn("02 (3 file(s))", message)
        self.assertFalse(self.counter.exists(), "the runner must not be invoked")
        self.assertFalse((state_dir / "state.json").exists())
        self.assertFalse((state_dir / "runs").exists())

        with authorization_env():
            result = run_monitor(
                project,
                runner=self.runner,
                now=NOW1,
                allow_historical_model_access=True,
            )
        self.assertEqual(result["status"], "audited")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(
            [item["id"] for item in result["audit"]["rounds"]], ["01", "02"]
        )
        self.assertEqual(run_count(self.counter), 1)

        messages = "\n".join(result["messages"])
        self.assertIn("Historical evidence preflight", messages)
        self.assertIn("Sensitive history scan", messages)
        self.assertIn("material categories:", messages)
        self.assertIn("0 finding(s)", messages)
        for category in ("code=", "notes-paper=", "tables=", "config-other="):
            self.assertIn(category, messages)
        self.assertIn("round(s) 01", messages)
        self.assertIn("02 (3 file(s))", messages)

        run_dir = Path(result["run_dir"])
        hp = load_json(run_dir / "history-privacy.json")
        self.assertEqual(hp["privacy_version"], "0.1")
        self.assertEqual(hp["scan"]["findings"], [])
        self.assertEqual(hp["scan"]["scanned_rounds"], ["01", "02"])
        self.assertGreater(hp["scope"]["file_count"], 0)
        self.assertGreater(hp["scope"]["total_bytes"], 0)
        self.assertEqual(hp["gate"]["status"], "allowed")
        self.assertTrue(hp["authorization"]["allow_historical_model_access"])
        self.assertFalse(hp["authorization"]["allow_sensitive_history"])
        self.assertEqual(hp["authorization"]["historical_access_source"], "flag")
        self.assertEqual(hp["authorization"]["sensitive_access_source"], "default")
        self.assertTrue(hp["preflight_messages"])
        self.assertIn("not redacted", " ".join(hp["preflight_messages"]))

        self.assertEqual(
            result["monitor_info"]["history_privacy"]["scan"]["findings"], []
        )
        run_json = load_json(run_dir / "run.json")
        self.assertEqual(run_json["history_privacy"]["gate"]["status"], "allowed")
        self.assertEqual(
            run_json["artifacts"]["history_privacy"], "history-privacy.json"
        )
        state = load_json(state_dir / "state.json")
        self.assertEqual(state["runs"][0]["history_privacy"]["gate_status"], "allowed")
        self.assertEqual(
            state["runs"][0]["history_privacy"]["historical_round_ids"],
            ["01", "02"],
        )

        # The preflight record is local; the model brief still receives only the
        # normal round-evidence views.
        self.assertNotIn(
            "history-privacy", (run_dir / "task" / "TASK.md").read_text(encoding="utf-8")
        )
        request_text = (run_dir / "task" / "request.json").read_text(encoding="utf-8")
        self.assertNotIn("history-privacy", request_text)
        self.assertNotIn("history_privacy", request_text)

    def test_environment_authorization_and_explicit_false_override(self):
        fixture = make_git_project(self.root)
        project = fixture["project"]
        state_dir = project / ".roundweft"
        env_access = {ENV_ALLOW_HISTORICAL_MODEL_ACCESS: "yes"}

        with authorization_env(**env_access):
            first = run_monitor(project, runner=self.runner, now=NOW1)
        self.assertEqual(first["status"], "audited")
        hp = load_json(Path(first["run_dir"]) / "history-privacy.json")
        self.assertTrue(hp["authorization"]["allow_historical_model_access"])
        self.assertEqual(hp["authorization"]["historical_access_source"], "env")
        self.assertFalse(hp["authorization"]["allow_sensitive_history"])
        self.assertEqual(hp["authorization"]["sensitive_access_source"], "default")

        state_before = (state_dir / "state.json").read_bytes()
        with authorization_env(**env_access):
            with self.assertRaises(MonitorError) as caught:
                run_monitor(
                    project,
                    runner=self.runner,
                    now=NOW2,
                    force=True,
                    allow_historical_model_access=False,
                )
        self.assertIn("--allow-historical-model-access", str(caught.exception))
        self.assertEqual(run_count(self.counter), 1)
        self.assertEqual((state_dir / "state.json").read_bytes(), state_before)
        # With an existing timeline the denied run directory is retained for
        # diagnosis, but the audit still was not produced.
        self.assertTrue((state_dir / "runs" / "0002" / "history-privacy.json").is_file())
        self.assertFalse((state_dir / "runs" / "0002" / "audit.json").exists())

    def test_sensitive_history_needs_both_flags_and_masks_content(self):
        fixture = make_secret_project(self.root)
        project = fixture["project"]
        state_dir = project / ".roundweft"
        runner = notes_observer_runner(self.root, self.counter)

        # 1) Default: historical model access is denied and the sensitive flag is
        #    mentioned because the scan found something.
        with authorization_env():
            with self.assertRaises(MonitorError) as caught:
                run_monitor(project, runner=runner, now=NOW1)
        message = str(caught.exception)
        self.assertIn("Historical evidence is available", message)
        self.assertIn("--allow-historical-model-access", message)
        self.assertIn("--allow-sensitive-history", message)
        self.assertIn("notes.md", message)
        for category in ("credentials", "personal_data", "confidential"):
            self.assertIn(category, message)
        self.assertIn("--basic", message)
        for raw in (FAKE_PASSWORD, FAKE_EMAIL):
            self.assertNotIn(raw, message)
        self.assertFalse(self.counter.exists())
        self.assertFalse((state_dir / "state.json").exists())

        # 2) General access alone is still blocked by the sensitive-history gate.
        with authorization_env():
            with self.assertRaises(MonitorError) as caught:
                run_monitor(
                    project,
                    runner=runner,
                    now=NOW1,
                    allow_historical_model_access=True,
                )
        message = str(caught.exception)
        self.assertIn("Sensitive content was found", message)
        self.assertIn("--allow-sensitive-history", message)
        self.assertIn("notes.md", message)
        self.assertIn("lines 4, 5, 6", message)
        for category in ("credentials", "personal_data", "confidential"):
            self.assertIn(category, message)
        for raw in (FAKE_PASSWORD, FAKE_EMAIL):
            self.assertNotIn(raw, message)
        self.assertFalse(self.counter.exists())
        self.assertFalse((state_dir / "state.json").exists())

        # 3) Both flags: the run succeeds, the scan is stored masked, and the
        #    history-aware runner observes round 01's later-removed content.
        with authorization_env():
            result = run_monitor(
                project,
                runner=runner,
                now=NOW1,
                allow_historical_model_access=True,
                allow_sensitive_history=True,
            )
        self.assertEqual(result["status"], "audited")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(run_count(self.counter), 1)

        messages = "\n".join(result["messages"])
        self.assertIn("Sensitive history scan:", messages)
        self.assertIn("notes.md", messages)
        for category in ("credentials", "personal_data", "confidential"):
            self.assertIn(category, messages)
        self.assertIn("--allow-sensitive-history", messages)

        run_dir = Path(result["run_dir"])
        hp = load_json(run_dir / "history-privacy.json")
        serialized = json.dumps(hp, ensure_ascii=False)
        for raw in (FAKE_PASSWORD, FAKE_EMAIL, FAKE_AWS_KEY, FAKE_CN_ID):
            self.assertNotIn(raw, serialized)
        findings = hp["scan"]["findings"]
        self.assertEqual(len(findings), 1)
        finding = findings[0]
        self.assertEqual(finding["round_id"], "01")
        self.assertEqual(finding["path"], "notes.md")
        self.assertEqual(
            finding["categories"],
            ["credentials", "personal_data", "confidential"],
        )
        self.assertEqual(finding["line_numbers"], [4, 5, 6])
        self.assertIn("pas…", finding["masked_preview"])
        self.assertNotIn(FAKE_PASSWORD, finding["masked_preview"])
        self.assertEqual(
            hp["scan"]["categories"],
            {"credentials": 1, "personal_data": 1, "confidential": 1},
        )
        self.assertTrue(hp["authorization"]["allow_historical_model_access"])
        self.assertTrue(hp["authorization"]["allow_sensitive_history"])
        self.assertEqual(hp["gate"]["status"], "allowed")
        self.assertTrue(hp["authorization"]["sensitive_access_required"])

        # The historical view materialises the removed round-01 content and the
        # clean round-02 version; the current working tree is clean too.
        round_one_notes = (
            run_dir / "round-evidence" / "01" / "files" / "notes.md"
        ).read_text(encoding="utf-8")
        round_two_notes = (
            run_dir / "round-evidence" / "02" / "files" / "notes.md"
        ).read_text(encoding="utf-8")
        self.assertIn(FAKE_PASSWORD, round_one_notes)
        self.assertNotIn(FAKE_PASSWORD, round_two_notes)
        self.assertNotIn(
            FAKE_PASSWORD, (project / "notes.md").read_text(encoding="utf-8")
        )

        # The external runner actually read round 01's historical notes (and not
        # round 02's clean version) before writing the valid history audit.
        observations = load_json(run_dir / "task" / ".notes-observations.json")
        self.assertIn(FAKE_PASSWORD, observations["01"])
        self.assertNotIn(FAKE_PASSWORD, observations["02"])
        history_observations = load_json(
            run_dir / "task" / ".history-auditor-observations.json"
        )
        self.assertEqual(history_observations["rounds"]["01"]["estimate"], 0.15)
        self.assertEqual(history_observations["rounds"]["02"]["estimate"], 0.42)
        self.assertEqual(
            history_observations["rounds"]["01"]["files_root"],
            str((run_dir / "round-evidence" / "01" / "files").resolve()),
        )

    def test_incremental_audit_scans_only_new_round_views(self):
        fixture = make_secret_project(self.root)
        project = fixture["project"]
        state_dir = project / ".roundweft"

        with authorization_env():
            first = run_monitor(
                project,
                runner=self.runner,
                now=NOW1,
                allow_historical_model_access=True,
                allow_sensitive_history=True,
            )
        self.assertEqual(first["status"], "audited")
        self.assertEqual(run_count(self.counter), 1)
        first_privacy = load_json(Path(first["run_dir"]) / "history-privacy.json")
        self.assertEqual(first_privacy["scan"]["categories"]["credentials"], 1)

        # A new clean round only adds a file; prior files and sources are unchanged,
        # so the monitor appends an incremental audit for round 03.
        write(project / "notes" / "round-03.md", "# Round 03\n\nClean follow-up notes.\n")
        commit_all(project, "round three: clean follow-up")

        with authorization_env():
            second = run_monitor(
                project,
                runner=self.runner,
                now=NOW2,
                allow_historical_model_access=True,
            )
        self.assertEqual(second["status"], "audited")
        self.assertEqual(run_count(self.counter), 2)
        info = second["monitor_info"]
        self.assertTrue(info["incremental_audit"])
        self.assertEqual(info["new_round_ids"], ["03"])
        self.assertEqual(
            [item["id"] for item in second["audit"]["rounds"]], ["01", "02", "03"]
        )

        hp = load_json(Path(second["run_dir"]) / "history-privacy.json")
        self.assertEqual(hp["target_round_ids"], ["03"])
        self.assertEqual(hp["scan"]["scanned_rounds"], ["03"])
        self.assertEqual(hp["historical_round_ids"], ["03"])
        self.assertEqual(hp["scan"]["findings"], [])
        self.assertFalse(hp["authorization"]["sensitive_access_required"])
        self.assertEqual(hp["gate"]["status"], "allowed")
        self.assertIn("Sensitive history scan: 0 finding(s)", "\n".join(second["messages"]))
        # Round 01's sensitive view is still present in the run's evidence, but it
        # was not in the incremental audience and did not require the sensitive flag.
        self.assertTrue(
            (
                Path(second["run_dir"])
                / "round-evidence"
                / "01"
                / "files"
                / "notes.md"
            ).is_file()
        )

        # A forced full re-audit sends every round's historical view again, so the
        # old sensitive round is back in scope and the general flag alone is blocked.
        state_before = (project / ".roundweft" / "state.json").read_bytes()
        with authorization_env():
            with self.assertRaises(MonitorError) as caught:
                run_monitor(
                    project,
                    runner=self.runner,
                    now=NOW3,
                    force=True,
                    allow_historical_model_access=True,
                )
        message = str(caught.exception)
        self.assertIn("Sensitive content was found", message)
        self.assertIn("--allow-sensitive-history", message)
        self.assertEqual(run_count(self.counter), 2)
        self.assertEqual(
            (project / ".roundweft" / "state.json").read_bytes(), state_before
        )

    def test_reuse_and_check_do_not_require_authorization_despite_sensitive_history(self):
        fixture = make_secret_project(self.root)
        project = fixture["project"]
        state_dir = project / ".roundweft"

        with authorization_env():
            first = run_monitor(
                project,
                runner=self.runner,
                now=NOW1,
                allow_historical_model_access=True,
                allow_sensitive_history=True,
            )
        self.assertEqual(first["status"], "audited")
        self.assertEqual(run_count(self.counter), 1)
        self.assertTrue(
            load_json(Path(first["run_dir"]) / "history-privacy.json")["scan"][
                "findings"
            ]
        )

        # No flags and no runner: reuse still verifies against the full historical
        # views locally, and the sensitive scan is recorded without a gate.
        with authorization_env():
            reused = run_monitor(project, runner=None, now=NOW2)
        self.assertEqual(reused["status"], "reused")
        self.assertEqual(reused["exit_code"], 0)
        self.assertEqual(run_count(self.counter), 1)
        reused_messages = "\n".join(reused["messages"])
        self.assertNotIn("Historical evidence preflight", reused_messages)
        self.assertNotIn("Sensitive history scan", reused_messages)
        reused_privacy = reused["monitor_info"]["history_privacy"]
        self.assertFalse(reused_privacy["model_audience"])
        self.assertEqual(reused_privacy["gate"]["status"], "not_required")
        self.assertFalse(reused_privacy["authorization"]["historical_access_required"])
        self.assertFalse(reused_privacy["authorization"]["allow_historical_model_access"])
        self.assertTrue(reused_privacy["scan"]["findings"])

        with authorization_env():
            checked = run_monitor(project, runner=None, check_only=True, now=NOW2)
        self.assertEqual(checked["status"], "checked")
        self.assertEqual(checked["exit_code"], 0)
        self.assertEqual(run_count(self.counter), 1)
        checked_messages = "\n".join(checked["messages"])
        self.assertNotIn("Historical evidence preflight", checked_messages)
        checked_privacy = checked["monitor_info"]["history_privacy"]
        self.assertFalse(checked_privacy["model_audience"])
        self.assertEqual(checked_privacy["gate"]["status"], "not_required")
        self.assertTrue(checked_privacy["scan"]["findings"])
        state = load_json(state_dir / "state.json")
        self.assertEqual(state["last_audit"]["run_id"], "0001")
        self.assertEqual(state["runs"][-1]["history_privacy"]["gate_status"], "not_required")

    def test_non_git_round_paths_run_without_authorization(self):
        project = self.root / "plain-project"
        project.mkdir()
        write(project / "results.csv", "metric,value\nestimate,0.55\n")
        write(project / "notes" / "round-01.md", "# Round 01\n\nInitial notes.\n")
        write(project / "notes" / "round-02.md", "# Round 02\n\nFollow-up notes.\n")

        with authorization_env():
            result = run_monitor(
                project,
                runner=self.runner,
                strategy="round-paths",
                now=NOW1,
            )
        self.assertEqual(result["status"], "audited")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["rounds"]["method"], "round-paths")
        self.assertEqual(
            [item["id"] for item in result["audit"]["rounds"]], ["01", "02"]
        )
        self.assertEqual(run_count(self.counter), 1)

        messages = "\n".join(result["messages"])
        self.assertIn("0 of 2 round(s) bound to their own Git commit version", messages)
        self.assertNotIn("Historical evidence preflight", messages)
        self.assertNotIn("Sensitive history scan", messages)

        hp = load_json(Path(result["run_dir"]) / "history-privacy.json")
        self.assertEqual(hp["scan"]["scanned_rounds"], [])
        self.assertEqual(hp["scan"]["findings"], [])
        self.assertEqual(hp["scope"]["file_count"], 0)
        self.assertEqual(hp["historical_round_ids"], [])
        self.assertEqual(hp["gate"]["status"], "not_required")
        self.assertFalse(hp["authorization"]["historical_access_required"])
        self.assertFalse(hp["authorization"]["allow_historical_model_access"])
        self.assertEqual(hp["authorization"]["historical_access_source"], "default")
        self.assertEqual(run_count(self.counter), 1)


class HistoryPrivacyCliTests(unittest.TestCase):
    """CLI flag wiring and the default-deny -> flag-authorized retry path."""

    @staticmethod
    def _run(args: list[str], *, env: dict[str, str], timeout: int = 180):
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "roundweft", *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
        )

    def test_cli_help_flags_default_deny_and_authorized_retry(self):
        with tempfile.TemporaryDirectory(prefix="roundweft-privacy-cli-") as tmp:
            root = Path(tmp)
            fixture = make_git_project(root)
            project = fixture["project"]
            state_dir = project / ".roundweft"
            env = os.environ.copy()
            for key in AUTH_ENV_KEYS:
                env.pop(key, None)

            help_result = self._run(["monitor", "--help"], env=env)
            self.assertEqual(help_result.returncode, 0, help_result.stderr)
            self.assertIn("--allow-historical-model-access", help_result.stdout)
            self.assertIn("--allow-sensitive-history", help_result.stdout)
            self.assertIn(
                ENV_ALLOW_HISTORICAL_MODEL_ACCESS, help_result.stdout
            )
            self.assertIn(ENV_ALLOW_SENSITIVE_HISTORY, help_result.stdout)
            self.assertIn("default: deny", help_result.stdout)

            runner_args = [
                "--runner",
                sys.executable,
                str(MONITOR_AUDITOR),
                "--request",
                "{request}",
                "--output",
                "{output}",
            ]
            denied = self._run(
                ["monitor", str(project), *runner_args], env=env
            )
            self.assertEqual(denied.returncode, 1)
            self.assertIn("Historical evidence is available", denied.stderr)
            self.assertIn("--allow-historical-model-access", denied.stderr)
            self.assertFalse((state_dir / "state.json").exists())
            self.assertFalse((state_dir / "runs").exists())

            # The denied first run left no orphan run directory, so the retry in
            # the same state directory works once the flag is supplied.
            allowed = self._run(
                [
                    "monitor",
                    str(project),
                    "--allow-historical-model-access",
                    *runner_args,
                ],
                env=env,
            )
            self.assertEqual(allowed.returncode, 0, allowed.stderr)
            self.assertIn("Historical evidence preflight", allowed.stdout)
            self.assertIn("Sensitive history scan", allowed.stdout)
            hp = load_json(state_dir / "runs" / "0001" / "history-privacy.json")
            self.assertEqual(hp["gate"]["status"], "allowed")
            self.assertEqual(hp["authorization"]["historical_access_source"], "flag")
            self.assertTrue((state_dir / "runs" / "0001" / "audit.json").is_file())


if __name__ == "__main__":
    unittest.main()
