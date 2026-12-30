import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.evidence import build_evidence_manifest
from roundweft.locators import (
    FAILED,
    PARTIAL,
    UNPARSED,
    VERIFIED,
    WHOLE_FILE,
)
from tests.test_schema import valid_dataset

ROOT = Path(__file__).resolve().parents[1]


def dataset_with_refs(round_refs=None, claim_refs=None):
    """Copy valid_dataset(), replacing round and first claim-change refs."""
    data = copy.deepcopy(valid_dataset())
    for round_item in data["rounds"]:
        round_id = round_item["id"]
        if round_refs and round_id in round_refs:
            round_item["evidence_refs"] = round_refs[round_id]
        if claim_refs and round_id in claim_refs:
            round_item["claim_changes"][0]["evidence_refs"] = claim_refs[round_id]
    return data


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "roundweft", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class EvidenceTests(unittest.TestCase):
    def test_manifest_hashes_unique_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.csv").write_bytes(b"one\n")
            (root / "b.csv").write_bytes(b"two\n")
            manifest, errors = build_evidence_manifest(valid_dataset(), root)
            self.assertEqual(errors, [])
            self.assertEqual([item["path"] for item in manifest["files"]], ["a.csv", "b.csv"])
            self.assertEqual(
                manifest["files"][0]["sha256"],
                hashlib.sha256(b"one\n").hexdigest(),
            )
            self.assertNotIn(str(root), json.dumps(manifest))

    def test_missing_file_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest, errors = build_evidence_manifest(valid_dataset(), tmp)
            self.assertEqual(manifest["files"], [])
            self.assertTrue(any("missing evidence file" in error for error in errors))

    def test_evidence_command_writes_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            (root / "a.csv").write_text("one\n", encoding="utf-8")
            (root / "b.csv").write_text("two\n", encoding="utf-8")
            source = Path(tmp) / "audit.json"
            source.write_text(json.dumps(valid_dataset()), encoding="utf-8")
            output = Path(tmp) / "build" / "manifest.json"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "evidence",
                    str(source),
                    "--project-root",
                    str(root),
                    "--out",
                    str(output),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                len(json.loads(output.read_text(encoding="utf-8"))["files"]), 2
            )

    def test_manifest_records_locator_statuses_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.csv").write_text(
                "wave,outcome\n"
                "pilot,delayed_recall\n"
                "followup,delayed_recall\n",
                encoding="utf-8",
            )
            (root / "estimates.csv").write_text(
                "spec,estimate\nannual,0.42\n", encoding="utf-8"
            )
            (root / "notes.md").write_text(
                "# Notes\n\nRound 01\n", encoding="utf-8"
            )
            data = dataset_with_refs(
                round_refs={
                    "01": [
                        {"path": "main.csv", "locator": "whole file"},
                        {
                            "path": "main.csv",
                            "locator": "wave=pilot; outcome=delayed_recall",
                        },
                        {"path": "notes.md", "locator": "Round 01"},
                    ],
                    "02": [{"path": "estimates.csv", "locator": "model=annual"}],
                },
                claim_refs={
                    "01": [
                        {
                            "path": "main.csv",
                            "locator": "wave=followup; outcome=delayed_recall",
                        }
                    ],
                    "02": [
                        {"path": "estimates.csv", "locator": "spec=annual"}
                    ],
                },
            )
            manifest, errors = build_evidence_manifest(data, root)

            self.assertEqual(errors, [])
            self.assertEqual(
                [entry["status"] for entry in manifest["locators"]],
                [WHOLE_FILE, VERIFIED, VERIFIED, VERIFIED, FAILED, VERIFIED],
            )
            self.assertEqual(
                manifest["locator_summary"],
                {
                    "total": 6,
                    "verified": 4,
                    "partial": 0,
                    "whole_file": 1,
                    "unparsed": 0,
                    "failed": 1,
                    "all_verified": False,
                },
            )
            self.assertEqual(manifest["locators"][0]["source"], "round")
            self.assertNotIn("claim_id", manifest["locators"][0])
            self.assertEqual(manifest["locators"][3]["source"], "claim_change")
            self.assertEqual(manifest["locators"][3]["claim_id"], "C1")
            self.assertEqual(manifest["locators"][3]["round_id"], "01")
            self.assertIn(
                "column 'model' not found", manifest["locators"][4]["reason"]
            )
            self.assertEqual(len(manifest["files"]), 3)
            self.assertNotIn(
                str(root), json.dumps(manifest, ensure_ascii=False)
            )

    def test_claim_change_locators_are_in_audit_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.csv").write_text(
                "spec,estimate\nannual,0.42\n", encoding="utf-8"
            )
            (root / "b.csv").write_text(
                "spec,estimate\nbase,0.31\n", encoding="utf-8"
            )
            (root / "c.csv").write_text(
                "spec,estimate\ngamma,0.5\n", encoding="utf-8"
            )
            data = dataset_with_refs(
                round_refs={
                    "01": [{"path": "a.csv", "locator": "spec=annual"}],
                    "02": [{"path": "b.csv", "locator": "spec=base"}],
                },
                claim_refs={
                    "01": [{"path": "a.csv", "locator": "spec=annual"}],
                    "02": [{"path": "b.csv", "locator": "spec=base"}],
                },
            )
            data["claims"].append(
                {"id": "C2", "thread_id": "T1", "statement": "Second claim."}
            )
            data["rounds"][1]["claim_changes"].append(
                {
                    "claim_id": "C2",
                    "change": "introduced",
                    "before": {
                        "evidence": "untested",
                        "scope": "Unspecified.",
                        "disposition": "proposed",
                        "maturity": "unassessed",
                    },
                    "after": {
                        "evidence": "suggestive",
                        "scope": "Second scope.",
                        "disposition": "proposed",
                        "maturity": "provisional",
                    },
                    "note": "Introduced a second claim.",
                    "evidence_refs": [
                        {"path": "c.csv", "locator": "spec=gamma"},
                        {
                            "path": "c.csv",
                            "locator": "spec=gamma; columns spec, estimate",
                        },
                    ],
                }
            )
            manifest, errors = build_evidence_manifest(data, root)

            self.assertEqual(errors, [])
            self.assertEqual(
                [item["path"] for item in manifest["files"]],
                ["a.csv", "b.csv", "c.csv"],
            )
            self.assertEqual(
                [
                    (
                        entry["round_id"],
                        entry["source"],
                        entry.get("claim_id"),
                        entry["ref_index"],
                    )
                    for entry in manifest["locators"]
                ],
                [
                    ("01", "round", None, 0),
                    ("01", "claim_change", "C1", 0),
                    ("02", "round", None, 0),
                    ("02", "claim_change", "C1", 0),
                    ("02", "claim_change", "C2", 0),
                    ("02", "claim_change", "C2", 1),
                ],
            )
            self.assertTrue(
                all(entry["status"] == VERIFIED for entry in manifest["locators"])
            )
            self.assertTrue(manifest["locator_summary"]["all_verified"])
            self.assertEqual(manifest["locator_summary"]["total"], 6)

    def test_claim_change_missing_file_error_names_the_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.csv").write_text(
                "spec,estimate\nannual,0.42\n", encoding="utf-8"
            )
            data = dataset_with_refs(
                round_refs={
                    "01": [{"path": "a.csv", "locator": "spec=annual"}],
                    "02": [
                        {"path": "missing-round.csv", "locator": "whole file"}
                    ],
                },
                claim_refs={
                    "01": [
                        {"path": "missing-claim.csv", "locator": "whole file"}
                    ],
                    "02": [{"path": "a.csv", "locator": "spec=annual"}],
                },
            )
            manifest, errors = build_evidence_manifest(data, root)

            self.assertEqual(
                errors,
                [
                    "round 01 claim change C1: missing evidence file: "
                    "missing-claim.csv",
                    "missing evidence file: missing-round.csv",
                ],
            )
            self.assertEqual(
                [item["path"] for item in manifest["files"]], ["a.csv"]
            )
            self.assertEqual(
                manifest["locators"][1]["status"], FAILED
            )
            self.assertEqual(
                manifest["locators"][1]["source"], "claim_change"
            )
            self.assertEqual(
                manifest["locator_summary"]["failed"], 2
            )

    def test_locator_summary_marks_partial_and_unparsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "models.csv").write_text(
                "model,outcome\nAR1,3\nboth,0\n", encoding="utf-8"
            )
            (root / "changes.csv").write_text(
                "compatible,note\nyes,x\n", encoding="utf-8"
            )
            data = dataset_with_refs(
                round_refs={
                    "01": [
                        {
                            "path": "models.csv",
                            "locator": "model=AR1/both; outcome 8项",
                        }
                    ],
                    "02": [{"path": "changes.csv", "locator": "compatible"}],
                },
                claim_refs={
                    "01": [{"path": "models.csv", "locator": "model=AR1"}],
                    "02": [
                        {"path": "changes.csv", "locator": "text=compatible"}
                    ],
                },
            )
            manifest, errors = build_evidence_manifest(data, root)

            self.assertEqual(errors, [])
            self.assertEqual(
                [entry["status"] for entry in manifest["locators"]],
                [PARTIAL, VERIFIED, UNPARSED, VERIFIED],
            )
            self.assertEqual(
                [
                    clause["status"]
                    for clause in manifest["locators"][0]["clauses"]
                ],
                [VERIFIED, UNPARSED],
            )
            self.assertEqual(
                manifest["locator_summary"],
                {
                    "total": 4,
                    "verified": 2,
                    "partial": 1,
                    "whole_file": 0,
                    "unparsed": 1,
                    "failed": 0,
                    "all_verified": False,
                },
            )

    def test_evidence_cli_prints_summary_and_strict_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            (root / "a.csv").write_text(
                "spec,estimate\nannual,0.42\n", encoding="utf-8"
            )
            (root / "b.csv").write_text(
                "spec,estimate\nbase,0.31\n", encoding="utf-8"
            )
            data = dataset_with_refs(
                round_refs={
                    "01": [{"path": "a.csv", "locator": "spec=annual"}],
                    "02": [{"path": "b.csv", "locator": "spec=base"}],
                },
                claim_refs={
                    "01": [{"path": "a.csv", "locator": "model=annual"}],
                    "02": [{"path": "b.csv", "locator": "spec=base"}],
                },
            )
            source = Path(tmp) / "audit.json"
            source.write_text(json.dumps(data), encoding="utf-8")

            default_output = Path(tmp) / "default.json"
            default_run = run_cli(
                "evidence",
                str(source),
                "--project-root",
                str(root),
                "--out",
                str(default_output),
            )
            self.assertEqual(default_run.returncode, 0, default_run.stderr)
            self.assertIn(
                "Evidence locators: 4 total, 3 verified, 0 partial, "
                "0 whole_file, 0 unparsed, 1 failed",
                default_run.stdout,
            )
            default_manifest = json.loads(
                default_output.read_text(encoding="utf-8")
            )
            self.assertEqual(
                default_manifest["locator_summary"]["failed"], 1
            )
            self.assertEqual(
                default_manifest["locators"][1]["claim_id"], "C1"
            )

            strict_output = Path(tmp) / "strict.json"
            strict_run = run_cli(
                "evidence",
                str(source),
                "--project-root",
                str(root),
                "--out",
                str(strict_output),
                "--strict-locators",
            )
            self.assertEqual(strict_run.returncode, 1)
            self.assertIn(
                "Strict locator check failed: 1 evidence reference(s) "
                "are not verified.",
                strict_run.stderr,
            )
            self.assertIn("round 01 claim change C1", strict_run.stderr)
            self.assertIn("model=annual", strict_run.stderr)
            self.assertTrue(strict_output.is_file())
            strict_manifest = json.loads(
                strict_output.read_text(encoding="utf-8")
            )
            self.assertEqual(
                strict_manifest["locator_summary"]["failed"], 1
            )

    def test_strict_locators_pass_when_all_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            (root / "a.csv").write_text(
                "spec,estimate\nannual,0.42\n", encoding="utf-8"
            )
            (root / "b.csv").write_text(
                "spec,estimate\nbase,0.31\n", encoding="utf-8"
            )
            data = dataset_with_refs(
                round_refs={
                    "01": [{"path": "a.csv", "locator": "spec=annual"}],
                    "02": [{"path": "b.csv", "locator": "spec=base"}],
                },
                claim_refs={
                    "01": [{"path": "a.csv", "locator": "spec=annual"}],
                    "02": [{"path": "b.csv", "locator": "spec=base"}],
                },
            )
            source = Path(tmp) / "audit.json"
            source.write_text(json.dumps(data), encoding="utf-8")
            output = Path(tmp) / "manifest.json"
            result = run_cli(
                "evidence",
                str(source),
                "--project-root",
                str(root),
                "--out",
                str(output),
                "--strict-locators",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(
                "Evidence locators: 4 total, 4 verified, 0 partial, "
                "0 whole_file, 0 unparsed, 0 failed",
                result.stdout,
            )
            manifest = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(manifest["locator_summary"]["all_verified"])

    def test_missing_claim_file_cli_fails_and_names_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            (root / "a.csv").write_text(
                "spec,estimate\nannual,0.42\n", encoding="utf-8"
            )
            data = dataset_with_refs(
                round_refs={
                    "01": [{"path": "a.csv", "locator": "spec=annual"}],
                    "02": [{"path": "a.csv", "locator": "whole file"}],
                },
                claim_refs={
                    "01": [
                        {"path": "missing-claim.csv", "locator": "whole file"}
                    ],
                    "02": [{"path": "a.csv", "locator": "spec=annual"}],
                },
            )
            source = Path(tmp) / "audit.json"
            source.write_text(json.dumps(data), encoding="utf-8")
            output = Path(tmp) / "manifest.json"
            result = run_cli(
                "evidence",
                str(source),
                "--project-root",
                str(root),
                "--out",
                str(output),
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn(
                "round 01 claim change C1: missing evidence file: "
                "missing-claim.csv",
                result.stderr,
            )
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
