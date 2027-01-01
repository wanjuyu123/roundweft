"""Opt-in per-round evidence binding for evidence manifests and value reports."""

import copy
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from roundweft.evidence import build_evidence_manifest
from roundweft.locators import VERIFIED as LOCATOR_VERIFIED
from roundweft.round_evidence import build_round_evidence
from roundweft.value_checks import (
    FAILED,
    UNSUPPORTED,
    VERIFIED,
    ValueCheckError,
    build_value_report,
)
from tests.test_schema import valid_dataset


def run_git(cwd: Path, *args: str) -> str:
    completed = subprocess.run(
        [
            "git",
            "-c",
            "core.autocrlf=false",
            "-c",
            "core.safecrlf=false",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "user.name=Roundweft Tests",
            "-c",
            "user.email=roundweft@example.test",
            *args,
        ],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed ({completed.returncode}): "
            f"{completed.stderr.strip()}"
        )
    return completed.stdout.strip()


def write_results(root: Path, value: str) -> None:
    (root / "results.csv").write_text(
        f"metric,value\nestimate,{value}\n", encoding="utf-8", newline="\n"
    )


def results_sha(value: str) -> str:
    return hashlib.sha256(
        f"metric,value\nestimate,{value}\n".encode("utf-8")
    ).hexdigest()


def make_repo(root: Path, first_value: str, second_value: str) -> tuple[str, str]:
    """Create a two-commit repository whose second commit overwrites results.csv."""
    root.mkdir(parents=True, exist_ok=True)
    run_git(root, "init", "-q")
    # Keep committed blob bytes LF regardless of the user's global
    # core.autocrlf setting, so expected historical hashes are deterministic.
    run_git(root, "config", "core.autocrlf", "false")
    run_git(root, "config", "core.safecrlf", "false")
    write_results(root, first_value)
    run_git(root, "add", "results.csv")
    run_git(root, "commit", "-q", "-m", "round 01")
    first = run_git(root, "rev-parse", "HEAD")
    write_results(root, second_value)
    run_git(root, "add", "results.csv")
    run_git(root, "commit", "-q", "-m", "round 02")
    second = run_git(root, "rev-parse", "HEAD")
    return first, second


def round_links(first: str, second: str) -> list[dict[str, object]]:
    return [
        {"id": "01", "source": {"kind": "git", "ref": first}},
        {"id": "02", "source": {"kind": "git", "ref": second}},
    ]


def bound_dataset(
    round_one_expected: float = 0.15,
    round_two_expected: float = -0.23,
) -> dict:
    """A schema-valid dataset whose rounds cite results.csv and assert its value."""
    data = copy.deepcopy(valid_dataset())
    for round_item, expected in zip(
        data["rounds"], (round_one_expected, round_two_expected)
    ):
        refs = [{"path": "results.csv", "locator": "metric=estimate"}]
        round_item["evidence_refs"] = copy.deepcopy(refs)
        round_item["claim_changes"][0]["evidence_refs"] = copy.deepcopy(refs)
        round_item["value_checks"] = [
            {
                "id": f"value-{round_item['id']}",
                "statement": f"Round {round_item['id']} reports the expected estimate.",
                "assertions": [
                    {
                        "path": "results.csv",
                        "locator": "metric=estimate",
                        "field": "value",
                        "op": "eq",
                        "expected": expected,
                    }
                ],
            }
        ]
    return data


class RoundBindingEngineTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.repo = self.tmp / "project-a"
        first, second = make_repo(self.repo, "0.15", "-0.23")
        self.links = round_links(first, second)
        self.data = bound_dataset()

    def build_metadata(self, name, *, repo=None, links=None, **overrides):
        options = {
            "project_id": "demo",
            "envelope_id": "env-a",
            "envelope_version": 1,
            "snapshot_fingerprint": f"fingerprint-{name}",
        }
        options.update(overrides)
        return build_round_evidence(
            repo if repo is not None else self.repo,
            links if links is not None else self.links,
            ["results.csv"],
            self.tmp / f"evidence-{name}",
            **options,
        )

    def test_round_evidence_pins_history_and_reports_current(self):
        metadata = self.build_metadata("a")
        manifest, errors = build_evidence_manifest(
            self.data, self.repo, round_evidence=metadata
        )

        self.assertEqual(errors, [])
        self.assertEqual(len(manifest["files"]), 2)
        files = manifest["files"]
        self.assertEqual(
            [
                (entry["round_id"], entry["path"], entry["evidence_scope"])
                for entry in files
            ],
            [
                ("01", "results.csv", "historical_round"),
                ("02", "results.csv", "historical_round"),
            ],
        )
        self.assertEqual(
            [entry["sha256"] for entry in files],
            [results_sha("0.15"), results_sha("-0.23")],
        )
        self.assertNotEqual(files[0]["sha256"], files[1]["sha256"])
        for entry in files:
            self.assertEqual(
                set(entry),
                {"path", "sha256", "size", "round_id", "evidence_scope"},
            )

        self.assertEqual(len(manifest["locators"]), 4)
        self.assertTrue(
            all(entry["status"] == LOCATOR_VERIFIED for entry in manifest["locators"])
        )
        self.assertTrue(
            all(
                entry["current_status"] == LOCATOR_VERIFIED
                for entry in manifest["locators"]
            )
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
            ],
        )
        for entry in manifest["locators"]:
            self.assertEqual(entry["evidence_scope"], "historical_round")
            self.assertTrue(entry["current_reason"])
        self.assertEqual(
            manifest["round_scopes"],
            {"01": "historical_round", "02": "historical_round"},
        )
        expected_summary = {
            "version": "0.1",
            "rounds": {
                "01": {
                    "scope": "historical_round",
                    "available": True,
                    "reason": None,
                },
                "02": {
                    "scope": "historical_round",
                    "available": True,
                    "reason": None,
                },
            },
            "historical_unavailable_round_ids": [],
            "current_snapshot_fallback_round_ids": [],
            "limitations": [],
        }
        self.assertEqual(manifest["round_evidence"], expected_summary)
        expected_locators = {
            "total": 4,
            "verified": 4,
            "partial": 0,
            "whole_file": 0,
            "unparsed": 0,
            "failed": 0,
            "all_verified": True,
        }
        self.assertEqual(manifest["locator_summary"], expected_locators)
        self.assertEqual(manifest["current_locator_summary"], expected_locators)

        report = build_value_report(self.data, self.repo, round_evidence=metadata)
        self.assertEqual(report["round_evidence"], expected_summary)
        self.assertEqual(report["report_version"], "0.1")
        self.assertEqual([check["round_id"] for check in report["checks"]], ["01", "02"])
        first, second = report["checks"]

        self.assertEqual(first["status"], VERIFIED)
        self.assertEqual(first["evidence_scope"], "historical_round")
        self.assertEqual(first["current_status"], FAILED)
        first_assertion = first["assertions"][0]
        self.assertEqual(first_assertion["actual"], 0.15)
        self.assertEqual(first_assertion["status"], VERIFIED)
        self.assertEqual(first_assertion["evidence_scope"], "historical_round")
        self.assertEqual(first_assertion["current_actual"], -0.23)
        self.assertEqual(first_assertion["current_status"], FAILED)
        self.assertTrue(first_assertion["current_reason"])

        self.assertEqual(second["status"], VERIFIED)
        self.assertEqual(second["evidence_scope"], "historical_round")
        self.assertEqual(second["current_status"], VERIFIED)
        second_assertion = second["assertions"][0]
        self.assertEqual(second_assertion["actual"], -0.23)
        self.assertEqual(second_assertion["status"], VERIFIED)
        self.assertEqual(second_assertion["current_actual"], -0.23)
        self.assertEqual(second_assertion["current_status"], VERIFIED)
        self.assertEqual(
            report["summary"],
            {
                "groups": 2,
                "assertions": 2,
                "verified": 2,
                "failed": 0,
                "ambiguous": 0,
                "unsupported": 0,
                "all_verified": True,
            },
        )

    def test_without_round_evidence_reads_current_snapshot_for_every_round(self):
        manifest, errors = build_evidence_manifest(self.data, self.repo)
        self.assertEqual(errors, [])
        self.assertEqual(len(manifest["files"]), 1)
        self.assertEqual(manifest["files"][0]["path"], "results.csv")
        self.assertEqual(manifest["files"][0]["sha256"], results_sha("-0.23"))
        self.assertEqual(set(manifest["files"][0]), {"path", "sha256", "size"})
        for key in ("round_scopes", "round_evidence", "current_locator_summary"):
            self.assertNotIn(key, manifest)
        for entry in manifest["locators"]:
            self.assertNotIn("evidence_scope", entry)
            self.assertNotIn("current_status", entry)
            self.assertNotIn("current_reason", entry)

        report = build_value_report(self.data, self.repo)
        first, second = report["checks"]
        first_assertion = first["assertions"][0]
        self.assertEqual(first["status"], FAILED)
        self.assertEqual(first_assertion["actual"], -0.23)
        self.assertEqual(first_assertion["status"], FAILED)
        for key in (
            "evidence_scope",
            "current_actual",
            "current_status",
            "current_reason",
        ):
            self.assertNotIn(key, first_assertion)
        for key in ("evidence_scope", "current_status"):
            self.assertNotIn(key, first)
        self.assertNotIn("round_evidence", report)
        self.assertEqual(second["status"], VERIFIED)
        self.assertEqual(second["assertions"][0]["actual"], -0.23)
        self.assertEqual(second["assertions"][0]["status"], VERIFIED)

    def test_counterfactual_metadata_b_drives_round_one_value(self):
        metadata_a = self.build_metadata("a")
        repo_b = self.tmp / "project-b"
        first_b, second_b = make_repo(repo_b, "0.87", "-0.23")
        metadata_b = self.build_metadata(
            "b", repo=repo_b, links=round_links(first_b, second_b)
        )
        data_b = bound_dataset(round_one_expected=0.87)

        report_a = build_value_report(data_b, self.repo, round_evidence=metadata_a)
        self.assertEqual(
            report_a["checks"][0]["assertions"][0]["actual"], 0.15
        )
        self.assertEqual(report_a["checks"][0]["status"], FAILED)

        report_b = build_value_report(data_b, self.repo, round_evidence=metadata_b)
        assertion = report_b["checks"][0]["assertions"][0]
        self.assertEqual(assertion["actual"], 0.87)
        self.assertEqual(assertion["status"], VERIFIED)
        self.assertEqual(report_b["checks"][0]["status"], VERIFIED)
        self.assertEqual(assertion["current_actual"], -0.23)
        self.assertEqual(assertion["current_status"], FAILED)

        manifest_b, errors_b = build_evidence_manifest(
            data_b, self.repo, round_evidence=metadata_b
        )
        self.assertEqual(errors_b, [])
        self.assertEqual(
            [entry["sha256"] for entry in manifest_b["files"]],
            [results_sha("0.87"), results_sha("-0.23")],
        )
        manifest_a, errors_a = build_evidence_manifest(
            data_b, self.repo, round_evidence=metadata_a
        )
        self.assertEqual(errors_a, [])
        self.assertEqual(
            [entry["sha256"] for entry in manifest_a["files"]],
            [results_sha("0.15"), results_sha("-0.23")],
        )

    def test_historical_unavailable_is_unsupported_not_current_checked(self):
        metadata = self.build_metadata("a")
        unavailable = copy.deepcopy(metadata)
        unavailable["rounds"]["01"].update(
            available=False,
            source_kind="git",
            files_root=None,
            reason="simulated",
        )
        expected_reason = (
            "historical evidence for round 01 is unavailable: simulated; "
            "the current snapshot cannot establish the historical value"
        )

        report = build_value_report(self.data, self.repo, round_evidence=unavailable)
        first, second = report["checks"]
        self.assertEqual(first["status"], UNSUPPORTED)
        self.assertEqual(first["evidence_scope"], "historical_unavailable")
        self.assertEqual(first["current_status"], FAILED)
        assertion = first["assertions"][0]
        self.assertEqual(assertion["status"], UNSUPPORTED)
        self.assertIsNone(assertion["actual"])
        self.assertEqual(assertion["reason"], expected_reason)
        self.assertEqual(assertion["evidence_scope"], "historical_unavailable")
        self.assertEqual(assertion["current_actual"], -0.23)
        self.assertEqual(assertion["current_status"], FAILED)
        self.assertTrue(assertion["current_reason"])

        self.assertEqual(second["status"], VERIFIED)
        self.assertEqual(second["evidence_scope"], "historical_round")
        self.assertEqual(second["assertions"][0]["actual"], -0.23)
        self.assertEqual(report["summary"]["verified"], 1)
        self.assertEqual(report["summary"]["unsupported"], 1)
        self.assertEqual(report["summary"]["failed"], 0)
        self.assertFalse(report["summary"]["all_verified"])
        self.assertEqual(
            report["round_evidence"]["rounds"]["01"],
            {
                "scope": "historical_unavailable",
                "available": False,
                "reason": "simulated",
            },
        )
        self.assertEqual(
            report["round_evidence"]["rounds"]["02"]["scope"], "historical_round"
        )
        self.assertEqual(
            report["round_evidence"]["historical_unavailable_round_ids"], ["01"]
        )
        self.assertEqual(
            report["round_evidence"]["current_snapshot_fallback_round_ids"], []
        )

        manifest, errors = build_evidence_manifest(
            self.data, self.repo, round_evidence=unavailable
        )
        self.assertEqual(errors, [])
        self.assertEqual(
            manifest["round_scopes"],
            {"01": "historical_unavailable", "02": "historical_round"},
        )
        round_one_files = [
            entry for entry in manifest["files"] if entry["round_id"] == "01"
        ]
        self.assertEqual(len(round_one_files), 1)
        self.assertEqual(round_one_files[0]["evidence_scope"], "historical_unavailable")
        self.assertEqual(round_one_files[0]["sha256"], results_sha("-0.23"))
        round_one_locators = [
            entry for entry in manifest["locators"] if entry["round_id"] == "01"
        ]
        self.assertEqual(len(round_one_locators), 2)
        for entry in round_one_locators:
            self.assertEqual(entry["evidence_scope"], "historical_unavailable")
            self.assertEqual(entry["status"], LOCATOR_VERIFIED)
            self.assertEqual(entry["current_status"], LOCATOR_VERIFIED)
        self.assertEqual(
            manifest["round_evidence"]["historical_unavailable_round_ids"], ["01"]
        )

    def test_non_git_unavailable_round_is_labelled_current_fallback(self):
        metadata = self.build_metadata("a")
        fallback = copy.deepcopy(metadata)
        fallback["rounds"]["01"].update(
            available=False,
            source_kind="manual",
            files_root=None,
            manifest=None,
            reason="round is not a Git commit",
        )

        report = build_value_report(self.data, self.repo, round_evidence=fallback)
        first, second = report["checks"]
        self.assertEqual(first["evidence_scope"], "current_snapshot_fallback")
        self.assertEqual(first["status"], FAILED)
        assertion = first["assertions"][0]
        self.assertEqual(assertion["evidence_scope"], "current_snapshot_fallback")
        self.assertEqual(assertion["actual"], -0.23)
        self.assertEqual(assertion["status"], FAILED)
        self.assertEqual(assertion["current_actual"], -0.23)
        self.assertEqual(assertion["current_status"], FAILED)
        self.assertEqual(first["current_status"], FAILED)
        self.assertEqual(second["status"], VERIFIED)
        self.assertEqual(second["evidence_scope"], "historical_round")
        self.assertEqual(
            report["round_evidence"]["rounds"]["01"],
            {
                "scope": "current_snapshot_fallback",
                "available": False,
                "reason": "round is not a Git commit",
            },
        )
        self.assertEqual(
            report["round_evidence"]["current_snapshot_fallback_round_ids"], ["01"]
        )
        self.assertEqual(
            report["round_evidence"]["historical_unavailable_round_ids"], []
        )

        manifest, errors = build_evidence_manifest(
            self.data, self.repo, round_evidence=fallback
        )
        self.assertEqual(errors, [])
        self.assertEqual(
            manifest["round_scopes"],
            {"01": "current_snapshot_fallback", "02": "historical_round"},
        )
        round_one_files = [
            entry for entry in manifest["files"] if entry["round_id"] == "01"
        ]
        self.assertEqual(len(round_one_files), 1)
        self.assertEqual(round_one_files[0]["evidence_scope"], "current_snapshot_fallback")
        self.assertEqual(round_one_files[0]["sha256"], results_sha("-0.23"))
        round_one_locators = [
            entry for entry in manifest["locators"] if entry["round_id"] == "01"
        ]
        self.assertTrue(
            all(
                entry["evidence_scope"] == "current_snapshot_fallback"
                for entry in round_one_locators
            )
        )
        self.assertEqual(
            manifest["round_evidence"]["current_snapshot_fallback_round_ids"], ["01"]
        )

    def test_project_binding_mismatch_is_rejected(self):
        metadata = self.build_metadata("wrong-project", project_id="other-project")

        manifest, errors = build_evidence_manifest(
            self.data, self.repo, round_evidence=metadata
        )
        self.assertEqual(manifest, {})
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("round evidence binding error: "))
        self.assertIn("different project", errors[0])

        with self.assertRaises(ValueCheckError) as context:
            build_value_report(self.data, self.repo, round_evidence=metadata)
        self.assertIn("round evidence binding error: ", str(context.exception))
        self.assertIn("different project", str(context.exception))

    def test_tampered_or_missing_round_view_is_rejected_by_both_builders(self):
        scenarios = (
            ("modified", "round 01: historical file changed: results.csv"),
            ("removed", "round 01: historical files root is missing"),
        )
        for label, expected_fragment in scenarios:
            with self.subTest(scenario=label):
                metadata = self.build_metadata(f"integrity-{label}")
                round_one_root = Path(metadata["rounds"]["01"]["files_root"])
                if label == "modified":
                    # The tampered bytes equal the current snapshot's -0.23.
                    # Without the integrity gate the engine would silently
                    # accept this as round 01 history.
                    write_results(round_one_root, "-0.23")
                else:
                    # With files_root gone, round_roots() drops the round and
                    # the current snapshot would otherwise become its root.
                    shutil.rmtree(round_one_root)

                manifest, errors = build_evidence_manifest(
                    self.data, self.repo, round_evidence=metadata
                )
                self.assertEqual(manifest, {})
                self.assertEqual(len(errors), 1)
                self.assertTrue(
                    errors[0].startswith("round evidence integrity error: ")
                )
                self.assertIn(expected_fragment, errors[0])

                with self.assertRaises(ValueCheckError) as context:
                    build_value_report(self.data, self.repo, round_evidence=metadata)
                self.assertIn(
                    "round evidence integrity error: ", str(context.exception)
                )
                self.assertIn(expected_fragment, str(context.exception))

    def test_round_level_file_errors_are_prefixed_in_new_mode(self):
        data = copy.deepcopy(self.data)
        missing = {"path": "missing.csv", "locator": "whole file"}
        data["rounds"][0]["evidence_refs"].append(copy.deepcopy(missing))
        data["rounds"][0]["claim_changes"][0]["evidence_refs"].append(
            copy.deepcopy(missing)
        )
        metadata = self.build_metadata("prefix")

        manifest, errors = build_evidence_manifest(
            data, self.repo, round_evidence=metadata
        )
        self.assertEqual(
            errors,
            [
                "round 01: missing evidence file: missing.csv",
                "round 01 claim change C1: missing evidence file: missing.csv",
            ],
        )
        self.assertEqual(manifest["round_scopes"]["01"], "historical_round")

        old_manifest, old_errors = build_evidence_manifest(data, self.repo)
        self.assertEqual(
            old_errors,
            [
                "missing evidence file: missing.csv",
                "round 01 claim change C1: missing evidence file: missing.csv",
            ],
        )
        self.assertEqual(len(old_manifest["files"]), 1)
        self.assertEqual(old_manifest["files"][0]["path"], "results.csv")


if __name__ == "__main__":
    unittest.main()
