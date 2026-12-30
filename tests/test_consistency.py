import copy
import unittest

from roundweft.consistency import (
    CODE_NARROWED_WITHOUT_SCOPE_OR_DISPOSITION_CHANGE,
    CODE_STRENGTHENED_DISPOSITION_DOWNGRADE,
    CODE_STRENGTHENED_EVIDENCE_DOWNGRADE,
    CODE_WEAKENED_DISPOSITION_UPGRADE,
    CODE_WEAKENED_EVIDENCE_UPGRADE,
    WARNING_CODES,
    claim_change_warnings,
    warning_messages,
)


def make_state(
    evidence="untested",
    scope="Scope A.",
    disposition="proposed",
    maturity="unassessed",
):
    return {
        "evidence": evidence,
        "scope": scope,
        "disposition": disposition,
        "maturity": maturity,
    }


def make_change(
    change_type,
    before,
    after,
    *,
    claim_id="C1",
    note="Author rationale.",
):
    return {
        "claim_id": claim_id,
        "change": change_type,
        "before": before,
        "after": after,
        "note": note,
    }


def warnings_for(*changes, round_id="01"):
    data = {"rounds": [{"id": round_id, "claim_changes": list(changes)}]}
    return claim_change_warnings(data)


class ClaimChangeWarningTests(unittest.TestCase):
    def test_strengthened_evidence_downgrade(self):
        for before, after in (
            ("supported", "untested"),
            ("supported", "insufficient"),
            ("suggestive", "untested"),
            ("suggestive", "insufficient"),
        ):
            with self.subTest(before=before, after=after):
                warnings = warnings_for(
                    make_change(
                        "strengthened",
                        make_state(evidence=before),
                        make_state(evidence=after),
                    )
                )
                self.assertEqual(len(warnings), 1)
                self.assertEqual(
                    warnings[0]["code"], CODE_STRENGTHENED_EVIDENCE_DOWNGRADE
                )
                self.assertEqual(
                    warnings[0]["message"],
                    f"strengthened but evidence moved from {before} to {after}",
                )

    def test_strengthened_disposition_downgrade(self):
        for before, after in (
            ("active", "disputed"),
            ("active", "retired"),
            ("narrowed", "disputed"),
            ("narrowed", "retired"),
        ):
            with self.subTest(before=before, after=after):
                warnings = warnings_for(
                    make_change(
                        "strengthened",
                        make_state(disposition=before),
                        make_state(disposition=after),
                    )
                )
                self.assertEqual(len(warnings), 1)
                self.assertEqual(
                    warnings[0]["code"], CODE_STRENGTHENED_DISPOSITION_DOWNGRADE
                )
                self.assertEqual(
                    warnings[0]["message"],
                    f"strengthened but disposition moved from {before} to {after}",
                )

    def test_weakened_evidence_upgrade(self):
        for before in ("untested", "insufficient", "suggestive"):
            with self.subTest(before=before):
                warnings = warnings_for(
                    make_change(
                        "weakened",
                        make_state(evidence=before),
                        make_state(evidence="supported"),
                    )
                )
                self.assertEqual(len(warnings), 1)
                self.assertEqual(warnings[0]["code"], CODE_WEAKENED_EVIDENCE_UPGRADE)
                self.assertEqual(
                    warnings[0]["message"],
                    f"weakened but evidence moved from {before} to supported",
                )

    def test_weakened_disposition_upgrade(self):
        for before in ("proposed", "disputed"):
            with self.subTest(before=before):
                warnings = warnings_for(
                    make_change(
                        "weakened",
                        make_state(disposition=before),
                        make_state(disposition="active"),
                    )
                )
                self.assertEqual(len(warnings), 1)
                self.assertEqual(
                    warnings[0]["code"], CODE_WEAKENED_DISPOSITION_UPGRADE
                )
                self.assertEqual(
                    warnings[0]["message"],
                    f"weakened but disposition moved from {before} to active",
                )

    def test_both_dimensions_warn_evidence_before_disposition(self):
        note = "Both evidence and disposition moved back.\nSecond line preserved."
        warnings = warnings_for(
            make_change(
                "strengthened",
                make_state(evidence="supported", disposition="active"),
                make_state(evidence="insufficient", disposition="retired"),
                note=note,
            )
        )
        self.assertEqual(
            [warning["code"] for warning in warnings],
            [
                CODE_STRENGTHENED_EVIDENCE_DOWNGRADE,
                CODE_STRENGTHENED_DISPOSITION_DOWNGRADE,
            ],
        )
        self.assertEqual(
            [warning["message"] for warning in warnings],
            [
                "strengthened but evidence moved from supported to insufficient",
                "strengthened but disposition moved from active to retired",
            ],
        )
        for warning in warnings:
            self.assertEqual(
                set(warning),
                {"round_id", "claim_id", "change", "code", "message", "note"},
            )
            self.assertEqual(warning["round_id"], "01")
            self.assertEqual(warning["claim_id"], "C1")
            self.assertEqual(warning["change"], "strengthened")
            self.assertEqual(warning["note"], note)

    def test_narrowed_warns_when_scope_and_disposition_unchanged(self):
        warnings = warnings_for(
            make_change(
                "narrowed",
                make_state(
                    evidence="supported",
                    scope="Same scope.",
                    disposition="active",
                    maturity="tested",
                ),
                make_state(
                    evidence="mixed",
                    scope="Same scope.",
                    disposition="active",
                    maturity="replicated",
                ),
            )
        )
        self.assertEqual(len(warnings), 1)
        self.assertEqual(
            warnings[0]["code"], CODE_NARROWED_WITHOUT_SCOPE_OR_DISPOSITION_CHANGE
        )
        self.assertEqual(
            warnings[0]["message"], "narrowed but scope and disposition are unchanged"
        )

    def test_narrowed_requires_both_scope_and_disposition_unchanged(self):
        cases = {
            "scope changed": (
                make_state(scope="Broader scope.", disposition="active"),
                make_state(scope="Narrower scope.", disposition="active"),
            ),
            "disposition changed": (
                make_state(scope="Same scope.", disposition="active"),
                make_state(scope="Same scope.", disposition="narrowed"),
            ),
            "both changed": (
                make_state(scope="Broader scope.", disposition="active"),
                make_state(scope="Narrower scope.", disposition="narrowed"),
            ),
        }
        for name, (before, after) in cases.items():
            with self.subTest(name=name):
                self.assertEqual(
                    warnings_for(make_change("narrowed", before, after)), []
                )

    def test_ambiguous_mixed_and_contested_evidence_never_warn(self):
        cases = (
            ("strengthened", "supported", "mixed"),
            ("strengthened", "supported", "contested"),
            ("strengthened", "mixed", "untested"),
            ("strengthened", "contested", "insufficient"),
            ("weakened", "untested", "mixed"),
            ("weakened", "insufficient", "contested"),
            ("weakened", "mixed", "supported"),
            ("weakened", "contested", "supported"),
        )
        for change_type, before, after in cases:
            with self.subTest(
                change_type=change_type, before=before, after=after
            ):
                self.assertEqual(
                    warnings_for(
                        make_change(
                            change_type,
                            make_state(evidence=before),
                            make_state(evidence=after),
                        )
                    ),
                    [],
                )

    def test_other_change_types_never_warn(self):
        conflicting_states = (
            make_state(
                evidence="supported",
                scope="Same scope.",
                disposition="active",
                maturity="tested",
            ),
            make_state(
                evidence="untested",
                scope="Same scope.",
                disposition="retired",
                maturity="unassessed",
            ),
        )
        same_state = make_state(evidence="supported", disposition="active")
        for change_type in ("unchanged", "introduced", "withdrawn", "reopened"):
            with self.subTest(change_type=change_type):
                self.assertEqual(
                    warnings_for(
                        make_change(change_type, *conflicting_states)
                    ),
                    [],
                )
                self.assertEqual(
                    warnings_for(
                        make_change(
                            change_type, copy.deepcopy(same_state), dict(same_state)
                        )
                    ),
                    [],
                )

    def test_identical_before_after_not_reported_for_directional_changes(self):
        for change_type in ("strengthened", "weakened"):
            for state in (
                make_state(evidence="supported", disposition="active"),
                make_state(evidence="untested", disposition="proposed"),
            ):
                with self.subTest(change_type=change_type, state=state):
                    self.assertEqual(
                        warnings_for(
                            make_change(
                                change_type, copy.deepcopy(state), dict(state)
                            )
                        ),
                        [],
                    )

    def test_warnings_follow_round_then_change_order(self):
        data = {
            "rounds": [
                {
                    "id": "02",
                    "claim_changes": [
                        make_change(
                            "strengthened",
                            make_state(evidence="supported", disposition="active"),
                            make_state(
                                evidence="insufficient", disposition="retired"
                            ),
                            claim_id="C-two",
                            note="Note two.",
                        ),
                        make_change(
                            "weakened",
                            make_state(evidence="untested", disposition="proposed"),
                            make_state(evidence="supported", disposition="active"),
                            claim_id="C-three",
                            note="Note three.",
                        ),
                    ],
                },
                {
                    "id": "01",
                    "claim_changes": [
                        make_change(
                            "narrowed",
                            make_state(scope="Same scope."),
                            make_state(scope="Same scope."),
                            claim_id="C-one",
                            note="Note one.",
                        )
                    ],
                },
            ]
        }
        warnings = claim_change_warnings(data)
        self.assertEqual(
            [
                (warning["round_id"], warning["claim_id"], warning["code"])
                for warning in warnings
            ],
            [
                (
                    "02",
                    "C-two",
                    CODE_STRENGTHENED_EVIDENCE_DOWNGRADE,
                ),
                (
                    "02",
                    "C-two",
                    CODE_STRENGTHENED_DISPOSITION_DOWNGRADE,
                ),
                ("02", "C-three", CODE_WEAKENED_EVIDENCE_UPGRADE),
                ("02", "C-three", CODE_WEAKENED_DISPOSITION_UPGRADE),
                ("01", "C-one", CODE_NARROWED_WITHOUT_SCOPE_OR_DISPOSITION_CHANGE),
            ],
        )
        self.assertEqual(
            [warning["note"] for warning in warnings],
            ["Note two.", "Note two.", "Note three.", "Note three.", "Note one."],
        )

    def test_malformed_structures_and_states_are_skipped(self):
        malformed = {
            "rounds": [
                None,
                "not a round",
                {"id": "  "},
                {"id": 7},
                {"id": "no-changes"},
                {"id": "bad-changes", "claim_changes": {"claim_id": "C1"}},
                {
                    "id": "bad-items",
                    "claim_changes": [
                        None,
                        42,
                        {"claim_id": "", "change": "strengthened"},
                        {"claim_id": "C1", "change": 9},
                        {
                            "claim_id": "C1",
                            "change": "strengthened",
                            "before": "not a state",
                            "after": make_state(evidence="insufficient"),
                        },
                        {
                            "claim_id": "C1",
                            "change": "strengthened",
                            "before": make_state(evidence="supported"),
                            "after": {
                                "evidence": "insufficient",
                                "scope": "Missing maturity.",
                                "disposition": "retired",
                            },
                        },
                        {
                            "claim_id": "C1",
                            "change": "narrowed",
                            "before": make_state(scope="Same scope."),
                            "after": make_state(
                                scope="Same scope.", evidence="not-a-state"
                            ),
                        },
                        {
                            "claim_id": "C1",
                            "change": "weakened",
                            "before": make_state(disposition="proposed"),
                            "after": make_state(disposition="invalid"),
                        },
                    ],
                },
            ]
        }
        self.assertEqual(claim_change_warnings(malformed), [])
        for bad in (None, [], "text", 5):
            with self.subTest(bad=bad):
                self.assertEqual(claim_change_warnings(bad), [])

    def test_valid_change_survives_malformed_siblings(self):
        data = {
            "rounds": [
                {
                    "id": "01",
                    "claim_changes": [
                        None,
                        {
                            "claim_id": "C-bad",
                            "change": "strengthened",
                            "before": None,
                            "after": None,
                        },
                        make_change(
                            "weakened",
                            make_state(evidence="untested"),
                            make_state(evidence="supported"),
                            claim_id="C-good",
                        ),
                    ],
                }
            ]
        }
        warnings = claim_change_warnings(data)
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["claim_id"], "C-good")

    def test_missing_or_malformed_note_becomes_empty_string(self):
        for note in (None, 7, ["not", "text"]):
            with self.subTest(note=note):
                warnings = warnings_for(
                    make_change(
                        "strengthened",
                        make_state(evidence="supported"),
                        make_state(evidence="insufficient"),
                        note=note,
                    )
                )
                self.assertEqual(len(warnings), 1)
                self.assertEqual(warnings[0]["note"], "")

        change = make_change(
            "strengthened",
            make_state(evidence="supported"),
            make_state(evidence="insufficient"),
        )
        del change["note"]
        warnings = warnings_for(change)
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["note"], "")

    def test_input_is_not_mutated(self):
        data = {
            "rounds": [
                {
                    "id": "01",
                    "claim_changes": [
                        make_change(
                            "strengthened",
                            make_state(evidence="supported", disposition="active"),
                            make_state(
                                evidence="insufficient", disposition="retired"
                            ),
                        )
                    ],
                }
            ]
        }
        before = copy.deepcopy(data)
        claim_change_warnings(data)
        self.assertEqual(data, before)


class WarningMessageTests(unittest.TestCase):
    def test_formatting_skips_malformed_entries(self):
        warnings = [
            None,
            "not a warning",
            {},
            {"message": ""},
            {"message": "no ids"},
            {"message": "message only", "round_id": "01", "claim_id": "C1"},
            {"round_id": "02", "message": "round only"},
            {"claim_id": "C3", "message": "claim only"},
        ]
        self.assertEqual(
            warning_messages(warnings),
            [
                "no ids",
                "01 / C1: message only",
                "02: round only",
                "C3: claim only",
            ],
        )

    def test_actual_warnings_format_as_printable_lines(self):
        warnings = warnings_for(
            make_change(
                "strengthened",
                make_state(evidence="supported"),
                make_state(evidence="insufficient"),
                claim_id="C-main",
                note="A note the report shows separately.",
            ),
            round_id="04",
        )
        self.assertEqual(
            warning_messages(warnings),
            ["04 / C-main: strengthened but evidence moved from supported to insufficient"],
        )

    def test_non_iterable_and_none_inputs(self):
        for value in (None, 5):
            with self.subTest(value=value):
                self.assertEqual(warning_messages(value), [])

    def test_declared_codes_are_unique(self):
        self.assertEqual(len(WARNING_CODES), len(set(WARNING_CODES)))
        self.assertEqual(len(WARNING_CODES), 5)


if __name__ == "__main__":
    unittest.main()
