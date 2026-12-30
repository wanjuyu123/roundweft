import copy
import pathlib
import tempfile
import unittest

from roundweft.verification import (
    run_verification,
    verification_status,
)
from roundweft.schema import validate_dataset
from tests.test_schema import valid_dataset


def checked_dataset():
    """valid_dataset with one passing L3 group in each round."""
    data = valid_dataset()
    data["rounds"][0]["value_checks"] = [
        {
            "id": "V-01-1",
            "statement": "The base estimate in a.csv is positive.",
            "assertions": [
                {
                    "path": "a.csv",
                    "locator": "group=base",
                    "field": "estimate",
                    "op": "gt",
                    "expected": 0,
                }
            ],
        }
    ]
    data["rounds"][1]["value_checks"] = [
        {
            "id": "V-02-1",
            "statement": "The base estimate in b.csv is positive.",
            "assertions": [
                {
                    "path": "b.csv",
                    "locator": "group=base",
                    "field": "estimate",
                    "op": "gt",
                    "expected": 0,
                }
            ],
        }
    ]
    return data


def whole_file_dataset():
    data = checked_dataset()
    for round_item in data["rounds"]:
        for ref in round_item["evidence_refs"]:
            ref["locator"] = "whole file"
        for change in round_item.get("claim_changes", []):
            for ref in change.get("evidence_refs", []):
                ref["locator"] = "whole file"
    return data


class VerificationTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = pathlib.Path(self._tmp.name)
        (self.root / "a.csv").write_text(
            "group,estimate\nbase,0.42\nother,0.10\n", encoding="utf-8"
        )
        (self.root / "b.csv").write_text(
            "group,estimate\nbase,0.52\nother,0.10\nextra,0.20\n",
            encoding="utf-8",
        )

    def run_checked(self, data, **kwargs):
        verification = run_verification(data, self.root, **kwargs)
        return verification, verification_status(data, verification)


class RunVerificationTests(VerificationTestBase):
    def test_returns_contract_and_preserves_underlying_details(self):
        data = checked_dataset()
        self.assertEqual(validate_dataset(data), [])
        snapshot = {"case_id": "case-1", "file_count": 2, "fingerprint": "abc"}
        drift = {"status": "unchanged", "changed_files": []}
        verification = run_verification(
            data,
            self.root,
            snapshot=snapshot,
            drift=drift,
            checked_at="2026-12-30T12:00:00Z",
        )
        self.assertEqual(
            set(verification),
            {
                "evidence",
                "values",
                "evidence_errors",
                "value_errors",
                "snapshot",
                "drift",
                "checked_at",
            },
        )
        self.assertEqual(verification["evidence_errors"], [])
        self.assertEqual(verification["value_errors"], [])
        self.assertEqual(verification["snapshot"], snapshot)
        self.assertEqual(verification["drift"], drift)
        self.assertEqual(verification["checked_at"], "2026-12-30T12:00:00Z")
        manifest = verification["evidence"]
        self.assertEqual(len(manifest["files"]), 2)
        self.assertEqual(len(manifest["locators"]), 4)
        self.assertEqual(manifest["locator_summary"]["verified"], 4)
        checks = verification["values"]["checks"]
        self.assertEqual(len(checks), 2)
        self.assertEqual(checks[0]["assertions"][0]["status"], "verified")
        self.assertIn("reason", checks[0]["assertions"][0])
        # The whole verification dict must be JSON-serializable.
        import json

        json.dumps(verification)

    def test_is_read_only_and_does_not_modify_the_audit(self):
        data = checked_dataset()
        before = copy.deepcopy(data)
        files_before = {
            path.name: path.read_bytes() for path in self.root.iterdir()
        }
        run_verification(data, self.root, checked_at="2026-12-30T12:00:00Z")
        self.assertEqual(data, before)
        files_after = {path.name: path.read_bytes() for path in self.root.iterdir()}
        self.assertEqual(files_after, files_before)

    def test_captures_missing_project_root_as_data(self):
        data = checked_dataset()
        missing = self.root / "does-not-exist"
        verification = run_verification(data, missing)
        self.assertEqual(verification["evidence"], {})
        self.assertEqual(verification["values"], {})
        self.assertTrue(verification["evidence_errors"])
        self.assertIn("not a directory", verification["evidence_errors"][0])
        self.assertTrue(verification["value_errors"])
        status = verification_status(data, verification)
        self.assertEqual(status["status"], "failed")
        self.assertFalse(status["l2"]["available"])
        kinds = {failure["kind"] for failure in status["failures"]}
        self.assertIn("evidence_file_error", kinds)
        self.assertIn("value_error", kinds)

    def test_captures_missing_evidence_files_and_failed_locations(self):
        data = checked_dataset()
        empty = self.root / "empty"
        empty.mkdir()
        verification = run_verification(data, empty)
        self.assertTrue(
            any("missing evidence file" in error for error in verification["evidence_errors"])
        )
        status = verification_status(data, verification)
        self.assertEqual(status["status"], "failed")
        self.assertEqual(status["l2"]["failed"], 4)
        self.assertEqual(status["failure_counts"]["evidence_file_errors"], 4)
        kinds = {failure["kind"] for failure in status["failures"]}
        self.assertIn("l2_locator", kinds)
        self.assertIn("evidence_file_error", kinds)

    def test_captures_schema_errors_without_raising(self):
        data = checked_dataset()
        data["schema_version"] = "0.1"
        verification = run_verification(data, self.root)
        self.assertEqual(verification["evidence"], {})
        self.assertTrue(
            any("schema_version" in error for error in verification["evidence_errors"])
        )
        status = verification_status(data, verification)
        self.assertEqual(status["status"], "failed")
        self.assertEqual(status["failure_counts"]["evidence_file_errors"], 1)


class StatusTests(VerificationTestBase):
    def test_no_verification_is_not_run_and_declares_coverage(self):
        status = verification_status(valid_dataset())
        self.assertEqual(status["status"], "not_run")
        self.assertFalse(status["verification_present"])
        self.assertFalse(status["l2"]["available"])
        self.assertEqual(status["l2"]["declared"], 4)
        self.assertIsNone(status["l2"]["total"])
        self.assertEqual(status["l3"]["groups"], 0)
        self.assertEqual(status["declared_groups"], 0)
        self.assertEqual(status["l3_coverage"]["covered_rounds"], 0)
        self.assertEqual(status["l3_coverage"]["total_rounds"], 2)
        self.assertEqual(status["unverified_rounds"], ["01", "02"])
        self.assertEqual(status["approved_assertions"], 0)
        self.assertEqual(status["failure_counts"]["total"], 0)
        self.assertFalse(status["needs_reaudit"])
        self.assertTrue(any("未运行" in note for note in status["notes"]))

    def test_not_run_still_reports_declared_l3_coverage(self):
        status = verification_status(checked_dataset())
        self.assertEqual(status["status"], "not_run")
        self.assertEqual(status["declared_groups"], 2)
        self.assertEqual(status["declared_assertions"], 2)
        self.assertEqual(status["l3"]["groups"], 0)
        self.assertEqual(status["l3_coverage"]["basis"], "declared")
        self.assertEqual(status["l3_coverage"]["covered_rounds"], 2)
        self.assertEqual(status["l3_coverage"]["total_rounds"], 2)
        # Nothing executed, so nothing is approved and every round is unverified.
        self.assertEqual(status["approved_groups"], 0)
        self.assertEqual(status["approved_assertions"], 0)
        self.assertFalse(status["l3"]["all_verified"])
        self.assertEqual(status["unverified_rounds"], ["01", "02"])

    def test_zero_l3_checks_is_partial_not_verified(self):
        data = valid_dataset()
        _, status = self.run_checked(data)
        self.assertEqual(status["status"], "partial")
        self.assertEqual(status["l2"]["verified"], 4)
        self.assertTrue(status["l2"]["all_verified"])
        self.assertEqual(status["l3"]["groups"], 0)
        self.assertFalse(status["l3"]["all_verified"])
        # build_value_report's vacuous flag is preserved but not treated as success.
        self.assertTrue(status["l3"]["reported_all_verified"])
        self.assertEqual(status["l3_coverage"]["covered_rounds"], 0)
        self.assertEqual(status["l3_coverage"]["total_rounds"], 2)
        self.assertEqual(status["l3_coverage"]["percent"], 0.0)
        self.assertEqual(status["unverified_rounds"], ["01", "02"])
        self.assertEqual(status["unverified_round_count"], 2)
        self.assertEqual(status["approved_assertions"], 0)
        self.assertEqual(status["failure_counts"]["total"], 0)
        self.assertTrue(any("0/2" in note for note in status["notes"]))

    def test_full_verified_synthetic(self):
        data = checked_dataset()
        verification, status = self.run_checked(data)
        self.assertEqual(status["status"], "verified")
        self.assertEqual(verification["value_errors"], [])
        self.assertEqual(status["l2"]["verified"], 4)
        self.assertEqual(status["l2"]["total"], 4)
        self.assertTrue(status["l2"]["all_verified"])
        self.assertEqual(status["l3"]["groups"], 2)
        self.assertEqual(status["l3"]["assertions"], 2)
        self.assertEqual(status["approved_groups"], 2)
        self.assertEqual(status["approved_assertions"], 2)
        self.assertEqual(status["failed_groups"], 0)
        self.assertTrue(status["l3"]["all_verified"])
        self.assertEqual(status["l3_coverage"]["covered_rounds"], 2)
        self.assertEqual(status["l3_coverage"]["total_rounds"], 2)
        self.assertEqual(status["l3_coverage"]["percent"], 100.0)
        self.assertEqual(status["unverified_rounds"], [])
        self.assertEqual(status["failures"], [])
        self.assertFalse(status["needs_reaudit"])
        self.assertFalse(status["stale"])

    def test_l3_failed_group_is_a_hard_failure_with_details(self):
        data = checked_dataset()
        data["rounds"][1]["value_checks"][0]["assertions"][0]["expected"] = 99
        _, status = self.run_checked(data)
        self.assertEqual(status["status"], "failed")
        self.assertEqual(status["failed_groups"], 1)
        self.assertEqual(status["approved_groups"], 1)
        self.assertEqual(status["approved_assertions"], 1)
        self.assertEqual(status["failed_assertions"], 1)
        self.assertEqual(status["failure_counts"]["l3_failed"], 1)
        self.assertEqual(status["failure_counts"]["total"], 1)
        failure = status["failures"][0]
        self.assertEqual(failure["kind"], "l3_group")
        self.assertEqual(failure["status"], "failed")
        self.assertEqual(failure["round_id"], "02")
        self.assertEqual(failure["check_id"], "V-02-1")
        self.assertIn("base estimate in b.csv is positive", failure["statement"])
        assertion = failure["failing_assertions"][0]
        self.assertEqual(assertion["path"], "b.csv")
        self.assertEqual(assertion["locator"], "group=base")
        self.assertEqual(assertion["expected"], 99)
        self.assertEqual(assertion["actual"], 0.52)
        self.assertEqual(assertion["status"], "failed")
        self.assertIn("not greater than expected 99", assertion["reason"])
        # Round 02 has a failed check, so it is covered rather than unverified.
        self.assertEqual(status["unverified_rounds"], [])

    def test_l3_ambiguous_and_unsupported_are_failures(self):
        data = checked_dataset()
        data["rounds"][0]["value_checks"] = [
            {
                "id": "V-01-amb",
                "statement": "Ambiguous rows.",
                "assertions": [
                    {
                        "path": "a.csv",
                        "locator": "rows=2-3",
                        "field": "estimate",
                        "op": "gt",
                        "expected": 0,
                    }
                ],
            },
            {
                "id": "V-01-unsup",
                "statement": "A text cell cannot be compared numerically.",
                "assertions": [
                    {
                        "path": "a.csv",
                        "locator": "group=base",
                        "field": "group",
                        "op": "eq",
                        "expected": 0,
                    }
                ],
            },
        ]
        _, status = self.run_checked(data)
        self.assertEqual(status["status"], "failed")
        self.assertEqual(
            status["l3"]["group_status_counts"],
            {"verified": 1, "failed": 0, "ambiguous": 1, "unsupported": 1},
        )
        self.assertEqual(status["failed_groups"], 2)
        self.assertEqual(status["failure_counts"]["l3_ambiguous"], 1)
        self.assertEqual(status["failure_counts"]["l3_unsupported"], 1)
        self.assertEqual(status["failed_assertions"], 2)
        by_id = {failure["check_id"]: failure for failure in status["failures"]}
        self.assertEqual(by_id["V-01-amb"]["status"], "ambiguous")
        self.assertIn("matched 2 data rows", by_id["V-01-amb"]["assertions"][0]["reason"])
        self.assertEqual(by_id["V-01-unsup"]["status"], "unsupported")
        self.assertEqual(by_id["V-01-unsup"]["assertions"][0]["actual"], "base")
        self.assertIn(
            "not a plain numeric value", by_id["V-01-unsup"]["assertions"][0]["reason"]
        )
        for failure in by_id.values():
            self.assertEqual(failure["round_id"], "01")

    def test_partial_l3_coverage(self):
        data = checked_dataset()
        data["rounds"][1]["value_checks"] = []
        _, status = self.run_checked(data)
        self.assertEqual(status["status"], "partial")
        self.assertEqual(status["approved_groups"], 1)
        self.assertEqual(status["approved_assertions"], 1)
        self.assertEqual(status["failed_groups"], 0)
        self.assertEqual(status["l3_coverage"]["covered_rounds"], 1)
        self.assertEqual(status["l3_coverage"]["total_rounds"], 2)
        self.assertEqual(status["l3_coverage"]["percent"], 50.0)
        self.assertEqual(status["l3_coverage"]["covered_round_ids"], ["01"])
        self.assertEqual(status["unverified_rounds"], ["02"])
        self.assertEqual(status["unverified_round_count"], 1)
        self.assertFalse(status["l3"]["all_verified"])
        self.assertEqual(status["failure_counts"]["total"], 0)
        # Coverage gap is incomplete, not a hard failure.
        self.assertTrue(
            any(item["kind"] == "l3_coverage_gap" for item in status["incomplete"])
        )

    def test_l2_whole_file_is_partial_not_failed(self):
        data = whole_file_dataset()
        self.assertEqual(validate_dataset(data), [])
        _, status = self.run_checked(data)
        self.assertEqual(status["status"], "partial")
        self.assertEqual(status["l2"]["whole_file"], 4)
        self.assertEqual(status["l2"]["verified"], 0)
        self.assertEqual(status["l2"]["failed"], 0)
        self.assertFalse(status["l2"]["all_verified"])
        self.assertEqual(status["failure_counts"]["total"], 0)
        self.assertEqual(status["failed_groups"], 0)
        self.assertEqual(status["l3"]["all_verified"], True)  # L3 itself is complete
        self.assertTrue(status["l3_coverage"]["covered_rounds"] == 2)
        self.assertEqual(
            {entry["status"] for entry in status["l2"]["non_verified"]},
            {"whole_file"},
        )
        self.assertEqual(
            {entry["kind"] for entry in status["incomplete"]},
            {"l2_unverified"},
        )
        self.assertFalse(status["needs_reaudit"])

    def test_l2_failed_locator_is_a_hard_failure(self):
        data = checked_dataset()
        data["rounds"][0]["evidence_refs"][0]["locator"] = "row 99"
        data["rounds"][0]["claim_changes"][0]["evidence_refs"][0]["locator"] = "row 99"
        _, status = self.run_checked(data)
        self.assertEqual(status["status"], "failed")
        self.assertEqual(status["l2"]["failed"], 2)
        self.assertFalse(status["l2"]["all_verified"])
        self.assertEqual(status["failure_counts"]["l2_failed"], 2)
        l2_failures = [
            failure
            for failure in status["failures"]
            if failure["kind"] == "l2_locator"
        ]
        self.assertEqual(len(l2_failures), 2)
        self.assertEqual({failure["round_id"] for failure in l2_failures}, {"01"})
        self.assertEqual({failure["path"] for failure in l2_failures}, {"a.csv"})
        self.assertTrue(
            all("row" in failure["reason"].lower() or "Row" in failure["reason"] or "locator" in failure["reason"].lower() for failure in l2_failures)
        )
        self.assertEqual(status["failure_counts"]["evidence_file_errors"], 0)
        self.assertEqual(status["l3"]["all_verified"], True)

    def test_drift_changed_sets_needs_reaudit_but_is_not_failed(self):
        data = checked_dataset()
        drift = {
            "status": "changed",
            "changed_files": ["a.csv"],
            "removed_files": ["old.csv"],
            "affected_round_ids": ["01"],
            "reason": "a.csv content changed after the audit",
            "custom_key": "kept",
        }
        verification, status = self.run_checked(data, drift=drift)
        self.assertEqual(status["status"], "partial")
        self.assertTrue(status["needs_reaudit"])
        self.assertEqual(status["failure_counts"]["total"], 0)
        self.assertEqual(status["failures"], [])
        normalized = status["drift"]
        self.assertEqual(normalized["status"], "changed")
        self.assertEqual(normalized["changed_files"], ["a.csv"])
        self.assertEqual(normalized["removed_files"], ["old.csv"])
        self.assertEqual(normalized["affected_round_ids"], ["01"])
        self.assertTrue(normalized["needs_reaudit"])
        self.assertFalse(normalized["check_only_stale"])
        self.assertEqual(normalized["custom_key"], "kept")
        self.assertTrue(status["stale"] is False)
        self.assertIn("evidence_drift", {item["kind"] for item in status["incomplete"]})
        # The caller's raw drift is preserved verbatim in the collected result.
        self.assertEqual(verification["drift"], drift)
        # Unchanged drift keeps the full-verified state.
        _, unchanged = self.run_checked(
            data, drift={"status": "unchanged", "changed_files": []}
        )
        self.assertEqual(unchanged["status"], "verified")
        self.assertFalse(unchanged["needs_reaudit"])

    def test_check_only_stale_drift_requires_reaudit(self):
        data = checked_dataset()
        drift = {
            "status": "changed",
            "check_only_stale": True,
            "changed_files": ["b.csv"],
            "affected_round_ids": ["02"],
        }
        _, status = self.run_checked(data, drift=drift)
        self.assertEqual(status["status"], "partial")
        self.assertTrue(status["needs_reaudit"])
        self.assertTrue(status["drift"]["check_only_stale"])
        self.assertTrue(status["drift"]["needs_reaudit"])
        # A bare needs_reaudit flag also counts even when status says unchanged.
        _, flagged = self.run_checked(
            data, drift={"status": "unchanged", "needs_reaudit": True}
        )
        self.assertTrue(flagged["needs_reaudit"])
        self.assertNotEqual(flagged["status"], "verified")

    def test_stale_verification_is_never_verified(self):
        data = checked_dataset()
        verification, status = self.run_checked(data)
        self.assertEqual(status["status"], "verified")
        changed = copy.deepcopy(data)
        changed["rounds"][1]["value_checks"][0]["assertions"][0]["expected"] = 1
        stale = verification_status(changed, verification)
        self.assertEqual(stale["status"], "partial")
        self.assertTrue(stale["stale"])
        self.assertTrue(stale["needs_reaudit"])
        self.assertFalse(stale["l3"]["all_verified"])
        self.assertIn(
            "value verification assertions do not match the current audit declarations",
            stale["stale_reasons"],
        )
        self.assertTrue(
            any(item["kind"] == "stale_verification" for item in stale["incomplete"])
        )
        # Adding a declared group the supplied verification did not cover is stale too.
        added = copy.deepcopy(data)
        added["rounds"][0]["value_checks"].append(
            {
                "id": "V-01-2",
                "statement": "A second assertion not present in the verification.",
                "assertions": [
                    {
                        "path": "a.csv",
                        "locator": "group=other",
                        "field": "estimate",
                        "op": "gt",
                        "expected": 0,
                    }
                ],
            }
        )
        stale_added = verification_status(added, verification)
        self.assertTrue(stale_added["stale"])
        self.assertTrue(stale_added["needs_reaudit"])
        self.assertNotEqual(stale_added["status"], "verified")

    def test_malformed_or_missing_reports_are_handled(self):
        data = checked_dataset()
        verification, _ = self.run_checked(data)
        # An empty mapping means "not run", not a failed run.
        self.assertEqual(verification_status(data, {})["status"], "not_run")
        self.assertEqual(verification_status(data, None)["status"], "not_run")

        garbage = verification_status(data, "garbage")
        self.assertEqual(garbage["status"], "failed")
        self.assertTrue(garbage["integrity_errors"])

        bad_evidence = verification_status(data, {"evidence": "oops"})
        self.assertEqual(bad_evidence["status"], "failed")
        self.assertTrue(
            any("evidence manifest" in message for message in bad_evidence["integrity_errors"])
        )

        missing_values = verification_status(data, {"evidence": verification["evidence"]})
        self.assertEqual(missing_values["status"], "failed")
        self.assertTrue(
            any("value report" in message for message in missing_values["integrity_errors"])
        )

        bad_values = verification_status(
            data,
            {
                "evidence": verification["evidence"],
                "values": {"checks": "oops", "summary": {}},
            },
        )
        self.assertEqual(bad_values["status"], "failed")

        empty_reports = verification_status(data, {"evidence": {}, "values": {}})
        self.assertEqual(empty_reports["status"], "failed")
        self.assertTrue(empty_reports["integrity_errors"])

        wrapped_errors = verification_status(
            data,
            {
                "evidence": verification["evidence"],
                "values": verification["values"],
                "evidence_errors": "boom",
            },
        )
        self.assertEqual(wrapped_errors["status"], "failed")
        self.assertEqual(wrapped_errors["evidence_errors"], ["boom"])

    def test_not_run_ignores_empty_verification_mapping(self):
        data = checked_dataset()
        status = verification_status(data, {"snapshot": {"case_id": "c1"}})
        self.assertEqual(status["status"], "not_run")
        self.assertEqual(status["snapshot"], {"case_id": "c1"})

    def test_status_is_deterministic_and_does_not_mutate_inputs(self):
        data = checked_dataset()
        verification, _ = self.run_checked(
            data,
            drift={
                "status": "changed",
                "changed_files": ["a.csv"],
                "affected_round_ids": ["01"],
            },
        )
        data_before = copy.deepcopy(data)
        verification_before = copy.deepcopy(verification)
        first = verification_status(data, verification)
        second = verification_status(data, verification)
        self.assertEqual(first, second)
        self.assertEqual(data, data_before)
        self.assertEqual(verification, verification_before)
        import json

        json.dumps(first)

    def test_empty_draft_cannot_be_verified(self):
        data = valid_dataset()
        data["rounds"] = []
        data["threads"] = []
        data["claims"] = []
        data["envelope"]["round_ids"] = ["01", "02"]
        verification, status = self.run_checked(data)
        self.assertEqual(status["status"], "partial")
        self.assertEqual(status["l3_coverage"]["total_rounds"], 0)
        self.assertEqual(status["unverified_rounds"], [])
        self.assertIn("no_rounds", {item["kind"] for item in status["incomplete"]})
        self.assertEqual(
            status["l2"]["total"], 0
        )  # no references declared, so no L2 failures either


if __name__ == "__main__":
    unittest.main()
