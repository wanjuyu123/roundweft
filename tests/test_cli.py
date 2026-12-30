import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.pack import pack_project
from tests.test_handoff import make_draft, make_research
from tests.test_schema import reviewed_dataset, valid_dataset

ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def test_render_command_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "audit.json"
            output = Path(tmp) / "nested" / "report.html"
            source.write_text(json.dumps(valid_dataset()), encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "render",
                    str(source),
                    "--out",
                    str(output),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(
                output.read_text(encoding="utf-8").startswith("<!doctype html>")
            )

    def test_validate_fixture(self):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "roundweft",
                "validate",
                "tests/fixtures/minimal.json",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OK: 2 rounds", result.stdout)

    def test_invalid_record_exits_nonzero_without_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "bad.json"
            output = Path(tmp) / "report.html"
            data = valid_dataset()
            data["rounds"][0]["evidence_refs"] = []
            source.write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "render",
                    str(source),
                    "--out",
                    str(output),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 1)
            self.assertFalse(output.exists())

    def test_validate_prints_semantic_warnings_and_strict_mode_fails(self):
        data = valid_dataset()
        first = data["rounds"][0]["claim_changes"][0]
        second = data["rounds"][1]["claim_changes"][0]
        first["after"]["evidence"] = "supported"
        second["before"]["evidence"] = "supported"
        second["after"]["evidence"] = "insufficient"
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "warning.json"
            source.write_text(json.dumps(data), encoding="utf-8")
            command = [
                sys.executable,
                "-m",
                "roundweft",
                "validate",
                str(source),
            ]
            advisory = subprocess.run(
                command,
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(advisory.returncode, 0, advisory.stderr)
            self.assertIn("OK: 2 rounds", advisory.stdout)
            self.assertIn("Advisory claim-change warnings: 1", advisory.stdout)
            self.assertIn(
                "strengthened but evidence moved from supported to insufficient",
                advisory.stdout,
            )
            strict = subprocess.run(
                command + ["--strict-warnings"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(strict.returncode, 1)
            self.assertIn("Advisory claim-change warnings: 1", strict.stdout)

    def test_blind_sheet_refuses_an_adjudicated_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "reviewed.json"
            output = Path(tmp) / "blind.tsv"
            source.write_text(json.dumps(reviewed_dataset()), encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "calibration",
                    str(source),
                    "--out",
                    str(output),
                    "--blind",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("adjudicated record", result.stderr)
            self.assertFalse(output.exists())

    def test_values_command_verifies_declared_l3_assertions(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "values.json"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "values",
                    "examples/demo/audit.json",
                    "--project-root",
                    "examples/demo/research",
                    "--out",
                    str(output),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("L3 value checks: 1 group(s)", result.stdout)
            self.assertIn("2 assertion(s): 2 verified", result.stdout)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(report["summary"]["all_verified"])

    def test_values_command_fails_on_a_numeric_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = json.loads(
                (ROOT / "examples" / "demo" / "audit.json").read_text(encoding="utf-8")
            )
            data["rounds"][1]["value_checks"][0]["assertions"][0]["expected"] = 999
            source = root / "mismatch.json"
            source.write_text(json.dumps(data), encoding="utf-8")
            output = root / "values.json"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "values",
                    str(source),
                    "--project-root",
                    str(ROOT / "examples" / "demo" / "research"),
                    "--out",
                    str(output),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("1 failed", result.stdout)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertFalse(report["summary"]["all_verified"])
            self.assertEqual(report["summary"]["failed"], 1)

    def test_compare_audits_command_reports_unanimous_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "first.json"
            second = root / "second.json"
            payload = json.dumps(valid_dataset())
            first.write_text(payload, encoding="utf-8")
            second.write_text(payload, encoding="utf-8")
            output = root / "agreement.json"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "compare-audits",
                    str(first),
                    str(second),
                    "--out",
                    str(output),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Agreement: 2 run(s)", result.stdout)
            self.assertIn("primary 2/2 (100%)", result.stdout)

    def test_repeat_audit_command_keeps_workdirs_and_agreement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            base = root / "draft.json"
            base.write_text(json.dumps(make_draft()), encoding="utf-8")
            out = root / "repeat"
            runner = ROOT / "tests" / "fixtures" / "fake_auditor.py"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "repeat-audit",
                    str(base),
                    "--snapshot",
                    str(snapshot),
                    "--runs",
                    "2",
                    "--out-dir",
                    str(out),
                    "--runner",
                    sys.executable,
                    str(runner),
                    "--mode",
                    "ok",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Agreement: 2 run(s)", result.stdout)
            self.assertTrue((out / "agreement.json").is_file())
            self.assertTrue((out / "runs" / "run-01" / "task" / "TASK.md").is_file())
            self.assertTrue((out / "runs" / "run-02" / "audit.json").is_file())

    def test_experiments_command_runs_isolated_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            suite_path = root / "suite.json"
            suite_path.write_text(
                json.dumps(
                    {
                        "suite_version": "0.1",
                        "cases": [
                            {
                                "id": "irrelevant-file",
                                "description": "Add an unrelated file.",
                                "transformations": [
                                    {
                                        "kind": "add_text_file",
                                        "path": "notes/unrelated.txt",
                                        "text": "unrelated\n",
                                    }
                                ],
                                "expect": {
                                    "primary_effect": {
                                        "not_in": ["deepen", "correct"]
                                    }
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            base = root / "draft.json"
            base.write_text(json.dumps(make_draft()), encoding="utf-8")
            out = root / "experiments"
            runner = ROOT / "tests" / "fixtures" / "fake_auditor.py"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "experiments",
                    str(base),
                    "--project-root",
                    str(research),
                    "--suite",
                    str(suite_path),
                    "--out-dir",
                    str(out),
                    "--runner",
                    sys.executable,
                    str(runner),
                    "--mode",
                    "ok",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("1 case(s), 1 passed, 0 failed", result.stdout)
            report = json.loads(
                (out / "experiments.json").read_text(encoding="utf-8")
            )
            self.assertEqual(report["summary"]["passed"], 1)
            self.assertTrue((out / "baseline" / "audit.json").is_file())
            self.assertTrue(
                (out / "cases" / "irrelevant-file" / "audit.json").is_file()
            )
            self.assertFalse((research / "notes" / "unrelated.txt").exists())


if __name__ == "__main__":
    unittest.main()
