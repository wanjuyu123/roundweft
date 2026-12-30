import json
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.evidence import build_evidence_manifest
from roundweft.experiments import run_experiments
from roundweft.report import render_report
from roundweft.scaffold import build_initial_dataset
from roundweft.schema import validate_dataset

ROOT = Path(__file__).resolve().parents[1]


class DemoTests(unittest.TestCase):
    def test_demo_record_and_evidence_are_valid(self):
        data = json.loads(
            (ROOT / "examples" / "demo" / "audit.json").read_text(encoding="utf-8")
        )
        self.assertEqual(validate_dataset(data), [])
        self.assertEqual(data["schema_version"], "0.7")
        self.assertEqual(len(data["blind_reviews"]), 3)
        self.assertTrue(any(round_item.get("effect_basis") for round_item in data["rounds"]))
        self.assertTrue(any(round_item.get("value_checks") for round_item in data["rounds"]))
        manifest, errors = build_evidence_manifest(
            data, ROOT / "examples" / "demo" / "research"
        )
        self.assertEqual(errors, [])
        self.assertEqual(len(data["rounds"]), 12)
        self.assertEqual(len(manifest["files"]), 4)
        self.assertTrue(manifest["locator_summary"]["all_verified"])
        self.assertEqual(manifest["locator_summary"]["total"], 26)
        research_root = ROOT / "examples" / "demo" / "research"
        for source in data["envelope"]["round_sources"]:
            for path in source["paths"]:
                self.assertTrue((research_root / path).exists(), path)

    def test_demo_report_contains_all_six_effects(self):
        data = json.loads(
            (ROOT / "examples" / "demo" / "audit.json").read_text(encoding="utf-8")
        )
        report = render_report(data)
        for effect in ("deepen", "correct", "expand", "maintain", "spin", "unclear"):
            self.assertIn(f'data-effect="{effect}"', report)
        self.assertIn("data-effect=\"spin\" data-count=\"1\"", report)
        self.assertIn("data-effect=\"unclear\" data-count=\"1\"", report)

    def test_public_control_suite_runs_against_the_demo(self):
        data = json.loads(
            (ROOT / "examples" / "demo" / "audit.json").read_text(encoding="utf-8")
        )
        base = build_initial_dataset(
            project_id=data["project"]["id"],
            title=data["project"]["title"],
            round_ids=data["envelope"]["round_ids"],
            envelope_id=data["envelope"]["id"],
            envelope_name=data["envelope"]["name"],
            extends_future=data["envelope"]["extends_future"],
            round_sources=data["envelope"]["round_sources"],
            goals=data["goals"],
        )
        suite = json.loads(
            (ROOT / "examples" / "control-suite.json").read_text(encoding="utf-8")
        )
        runner = [
            sys.executable,
            str(ROOT / "tests" / "fixtures" / "fake_auditor.py"),
            "--mode",
            "ok",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            report = run_experiments(
                base,
                ROOT / "examples" / "demo" / "research",
                suite,
                runner,
                Path(tmp) / "control",
            )
            self.assertEqual(report["summary"]["cases"], 4)
            self.assertEqual(report["summary"]["passed"], 4)


if __name__ == "__main__":
    unittest.main()
