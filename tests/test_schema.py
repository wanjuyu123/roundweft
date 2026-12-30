import unittest

from roundweft.schema import validate_dataset


def valid_dataset():
    return {
        "schema_version": "0.7",
        "project": {"id": "demo", "title": "Demo"},
        "review": {"status": "ai_draft"},
        "envelope": {
            "id": "env-a",
            "version": 1,
            "name": "Two rounds",
            "round_ids": ["01", "02"],
            "extends_future": False,
        },
        "goals": [
            {
                "id": "g1",
                "level": "ultimate",
                "status": "existing",
                "statement": "Does the effect exist?",
                "success_conditions": [],
            },
            {
                "id": "g2",
                "level": "stage",
                "status": "pending",
                "statement": None,
                "success_conditions": [],
            },
        ],
        "target_axis": {
            "status": "not_assessed",
            "reason": "No fixed success conditions.",
        },
        "threads": [{"id": "T1", "name": "Main"}],
        "claims": [
            {
                "id": "C1",
                "thread_id": "T1",
                "statement": "Retrieval practice improves delayed recall.",
            }
        ],
        "blind_reviews": [],
        "rounds": [
            {
                "id": "01",
                "title": "First",
                "primary_effect": "expand",
                "effects": ["expand"],
                "thread_ids": ["T1"],
                "summary": "Opened a thread.",
                "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
                "claim_changes": [
                    {
                        "claim_id": "C1",
                        "change": "introduced",
                        "before": {
                            "evidence": "untested",
                            "scope": "Unspecified pilot scope.",
                            "disposition": "proposed",
                            "maturity": "unassessed",
                        },
                        "after": {
                            "evidence": "suggestive",
                            "scope": "Pilot sample, immediate recall.",
                            "disposition": "proposed",
                            "maturity": "provisional",
                        },
                        "note": "The first pilot suggests an association but does not test the delayed outcome.",
                        "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
                    }
                ],
            },
            {
                "id": "02",
                "title": "Second",
                "primary_effect": "deepen",
                "effects": ["deepen", "maintain"],
                "thread_ids": ["T1"],
                "summary": "Tested it.",
                "evidence_refs": [{"path": "b.csv", "locator": "row 3"}],
                "effect_basis": [
                    {
                        "effect": "deepen",
                        "basis": "support_gained",
                        "claim_id": "C1",
                        "note": "The larger comparison adds support to the existing claim.",
                    }
                ],
                "claim_changes": [
                    {
                        "claim_id": "C1",
                        "change": "strengthened",
                        "before": {
                            "evidence": "suggestive",
                            "scope": "Pilot sample, immediate recall.",
                            "disposition": "proposed",
                            "maturity": "provisional",
                        },
                        "after": {
                            "evidence": "supported",
                            "scope": "Synthetic main comparison, immediate recall.",
                            "disposition": "active",
                            "maturity": "tested",
                        },
                        "note": "The larger comparison supports the delayed-recall association.",
                        "evidence_refs": [{"path": "b.csv", "locator": "row 3"}],
                    }
                ],
            },
        ],
    }


def custom_protocol():
    return {
        "id": "lab-audit",
        "name": "Lab audit protocol",
        "version": "2.1",
        "effects": [
            {
                "id": "advance",
                "label": "推进",
                "label_en": "Advance",
                "glyph": "进",
                "tone": "deepen",
                "description": "A claim becomes better supported.",
            },
            {
                "id": "stall",
                "label": "停滞",
                "label_en": "Stall",
                "glyph": "停",
                "tone": "spin",
                "description": "Activity without a knowledge-state change.",
            },
            {
                "id": "unknown",
                "label": "未定",
                "label_en": "Unknown",
                "glyph": "？",
                "tone": "unclear",
                "requires_evidence": False,
            },
        ],
        "maturity_gates": [
            {"id": "scope", "label": "范围确定", "label_en": "Scope fixed"},
            {"id": "replicated", "label": "独立复现", "label_en": "Replicated"},
        ],
    }


def custom_dataset():
    data = valid_dataset()
    data["protocol"] = custom_protocol()
    data["rounds"][0].update(
        primary_effect="advance",
        effects=["advance"],
        effect_basis=[],
        gates=[{"id": "scope", "status": "passed", "note": "Scope is explicit."}],
    )
    data["rounds"][1].update(
        primary_effect="stall",
        effects=["stall"],
        effect_basis=[],
        gates=[{"id": "replicated", "status": "not_met"}],
    )
    return data


def reviewed_dataset():
    data = valid_dataset()
    data["review"]["status"] = "human_reviewed"
    data["calibrations"] = [
        {
            "round_id": "01",
            "decision": "revise",
            "reviewer": "Researcher",
            "reviewed_at": "2026-12-30",
            "note": "Reclassified after checking the repository.",
            "corrections": {
                "primary_effect": "maintain",
                "effects": ["maintain"],
                "summary": "Only the pipeline was cleaned.",
                "thread_ids": ["T1"],
            },
        },
        {
            "round_id": "02",
            "decision": "confirm",
            "reviewer": "Researcher",
            "note": "",
        },
    ]
    return data


def sourced_dataset():
    data = valid_dataset()
    data["envelope"]["round_sources"] = [
        {
            "id": "01",
            "paths": ["notes/round-01.md"],
            "note": "Opening notes.",
        },
        {
            "id": "02",
            "paths": ["results", "notes/round-02.md"],
        },
    ]
    return data


class SchemaTests(unittest.TestCase):
    def test_valid_dataset_has_no_errors(self):
        self.assertEqual(validate_dataset(valid_dataset()), [])

    def test_pending_goal_needs_no_statement(self):
        data = valid_dataset()
        data["goals"][1]["status"] = "pending"
        data["goals"][1]["statement"] = None
        self.assertEqual(validate_dataset(data), [])

    def test_unknown_effect_is_rejected(self):
        data = valid_dataset()
        data["rounds"][0]["primary_effect"] = "improved"
        self.assertTrue(validate_dataset(data))

    def test_primary_effect_must_be_in_effect_vector(self):
        data = valid_dataset()
        data["rounds"][0]["effects"] = ["maintain"]
        self.assertTrue(validate_dataset(data))

    def test_non_unclear_round_needs_a_reference(self):
        data = valid_dataset()
        data["rounds"][1]["evidence_refs"] = []
        self.assertTrue(validate_dataset(data))

    def test_round_ids_must_match_envelope(self):
        data = valid_dataset()
        data["envelope"]["round_ids"] = ["01"]
        self.assertTrue(validate_dataset(data))

    def test_evidence_path_must_be_relative(self):
        data = valid_dataset()
        data["rounds"][0]["evidence_refs"][0]["path"] = "../outside.csv"
        self.assertTrue(validate_dataset(data))

    def test_evidence_ref_needs_a_locator(self):
        data = valid_dataset()
        data["rounds"][0]["evidence_refs"][0]["locator"] = ""
        self.assertTrue(validate_dataset(data))

    def test_empty_draft_may_declare_planned_rounds(self):
        data = valid_dataset()
        data["rounds"] = []
        data["threads"] = []
        data["claims"] = []
        self.assertEqual(validate_dataset(data), [])

    def test_custom_protocol_accepts_its_own_effects_and_gates(self):
        self.assertEqual(validate_dataset(custom_dataset()), [])

    def test_custom_protocol_rejects_default_effect(self):
        data = custom_dataset()
        data["rounds"][0]["primary_effect"] = "deepen"
        data["rounds"][0]["effects"] = ["deepen"]
        self.assertTrue(validate_dataset(data))

    def test_protocol_tone_and_effect_ids_are_validated(self):
        data = valid_dataset()
        protocol = custom_protocol()
        protocol["effects"][0]["tone"] = "red"
        protocol["effects"][1]["id"] = "advance"
        data["protocol"] = protocol
        errors = validate_dataset(data)
        self.assertTrue(any("tone" in error for error in errors))
        self.assertTrue(any("duplicate protocol effect id" in error for error in errors))

    def test_protocol_effect_can_waive_the_evidence_requirement(self):
        data = custom_dataset()
        data["rounds"][1].update(
            primary_effect="unknown",
            effects=["unknown"],
            evidence_refs=[],
            gates=[],
        )
        self.assertEqual(validate_dataset(data), [])

    def test_assessed_gate_requires_evidence(self):
        data = custom_dataset()
        data["rounds"][1].update(
            primary_effect="unknown",
            effects=["unknown"],
            evidence_refs=[],
        )
        self.assertTrue(validate_dataset(data))

    def test_unknown_gate_is_rejected(self):
        data = custom_dataset()
        data["rounds"][0]["gates"][0]["id"] = "not-a-gate"
        self.assertTrue(validate_dataset(data))

    def test_valid_calibrations_are_accepted(self):
        self.assertEqual(validate_dataset(reviewed_dataset()), [])

    def test_revise_needs_a_reason_and_valid_effect(self):
        data = reviewed_dataset()
        data["calibrations"][0]["note"] = ""
        data["calibrations"][0]["corrections"]["primary_effect"] = "not_an_effect"
        errors = validate_dataset(data)
        self.assertTrue(any("note is required" in error for error in errors))
        self.assertTrue(any("primary_effect is not a valid effect" in error for error in errors))

    def test_confirm_cannot_carry_corrections(self):
        data = reviewed_dataset()
        data["calibrations"][1]["corrections"] = {
            "primary_effect": "deepen",
            "effects": ["deepen"],
        }
        self.assertTrue(validate_dataset(data))

    def test_malformed_values_return_errors_instead_of_raising(self):
        data = valid_dataset()
        data["rounds"][0]["effects"] = [["expand"]]
        data["rounds"][0]["primary_effect"] = ["expand"]
        data["rounds"][0]["thread_ids"] = [["T1"]]
        data["calibrations"] = [
            {
                "round_id": [],
                "decision": "confirm",
                "reviewer": "Researcher",
                "note": 3,
            }
        ]
        self.assertTrue(validate_dataset(data))

    def test_round_sources_are_optional_and_cover_declared_rounds(self):
        self.assertEqual(validate_dataset(sourced_dataset()), [])
        data = sourced_dataset()
        data["envelope"]["round_sources"] = data["envelope"]["round_sources"][:1]
        errors = validate_dataset(data)
        self.assertTrue(any("must cover every declared round id" in error for error in errors))

    def test_round_source_ids_and_paths_are_validated(self):
        data = sourced_dataset()
        data["envelope"]["round_sources"][0]["id"] = "99"
        data["envelope"]["round_sources"][1]["paths"] = ["../outside.csv"]
        errors = validate_dataset(data)
        self.assertTrue(any("must name a round" in error for error in errors))
        self.assertTrue(any("safe forward-slash relative path" in error for error in errors))

    def test_planned_draft_can_declare_round_sources(self):
        data = sourced_dataset()
        data["rounds"] = []
        data["threads"] = []
        data["claims"] = []
        self.assertEqual(validate_dataset(data), [])

    def test_claim_changes_must_belong_to_a_thread_in_the_round(self):
        data = valid_dataset()
        data["threads"].append({"id": "T2", "name": "Other"})
        data["rounds"][1]["thread_ids"] = ["T2"]
        errors = validate_dataset(data)
        self.assertTrue(
            any("belongs to a thread not listed" in error for error in errors)
        )

    def test_claim_change_needs_evidence_and_note(self):
        data = valid_dataset()
        change = data["rounds"][1]["claim_changes"][0]
        change["evidence_refs"] = []
        change["note"] = ""
        errors = validate_dataset(data)
        self.assertTrue(any("evidence_refs must be a non-empty list" in error for error in errors))
        self.assertTrue(any("note is required" in error for error in errors))

    def test_claim_states_must_be_continuous(self):
        data = valid_dataset()
        data["rounds"][1]["claim_changes"][0]["before"]["evidence"] = "untested"
        errors = validate_dataset(data)
        self.assertTrue(
            any("does not match the previous recorded state" in error for error in errors)
        )

    def test_each_claim_needs_a_recorded_change(self):
        data = valid_dataset()
        data["claims"].append(
            {"id": "C2", "thread_id": "T1", "statement": "An unused claim."}
        )
        errors = validate_dataset(data)
        self.assertTrue(
            any("claim C2 has no recorded claim_changes" in error for error in errors)
        )

    def test_unchanged_change_must_not_differ(self):
        data = valid_dataset()
        data["rounds"][1]["claim_changes"][0]["change"] = "unchanged"
        errors = validate_dataset(data)
        self.assertTrue(
            any("is 'unchanged' but before and after differ" in error for error in errors)
        )

    def test_withdrawn_claim_must_be_retired(self):
        data = valid_dataset()
        change = data["rounds"][1]["claim_changes"][0]
        change["change"] = "withdrawn"
        errors = validate_dataset(data)
        self.assertTrue(
            any("must be 'retired'" in error for error in errors)
        )

    def test_introduced_claim_cannot_repeat(self):
        data = valid_dataset()
        data["rounds"][1]["claim_changes"][0]["change"] = "introduced"
        errors = validate_dataset(data)
        self.assertTrue(
            any("already has an earlier recorded state" in error for error in errors)
        )

    def test_calibration_cannot_remove_a_claim_thread(self):
        data = reviewed_dataset()
        data["threads"].append({"id": "T2", "name": "Other"})
        data["calibrations"][0]["corrections"]["thread_ids"] = ["T2"]
        errors = validate_dataset(data)
        self.assertTrue(
            any("would remove thread T1" in error for error in errors)
        )

    def test_record_with_rounds_needs_at_least_one_claim(self):
        data = valid_dataset()
        data["claims"] = []
        for round_item in data["rounds"]:
            round_item.pop("claim_changes", None)
        errors = validate_dataset(data)
        self.assertTrue(
            any("at least one claim when rounds are recorded" in error for error in errors)
        )

    def test_deepen_needs_a_verified_effect_basis(self):
        data = valid_dataset()
        data["rounds"][1]["effect_basis"] = []
        errors = validate_dataset(data)
        self.assertTrue(
            any("has effect 'deepen' but no verified effect_basis" in error for error in errors)
        )

    def test_effect_basis_must_match_the_claim_change(self):
        data = valid_dataset()
        data["rounds"][1]["effect_basis"][0]["basis"] = "boundary_identified"
        errors = validate_dataset(data)
        self.assertTrue(
            any("boundary_identified but claim C1 is not narrowed" in error for error in errors)
        )

    def test_effect_basis_claim_must_change_in_this_round(self):
        data = valid_dataset()
        data["rounds"][1]["effect_basis"][0]["claim_id"] = "C2"
        data["claims"].append(
            {"id": "C2", "thread_id": "T1", "statement": "Another claim."}
        )
        data["rounds"][0]["claim_changes"].append(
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
                    "evidence": "untested",
                    "scope": "Introduced in round 01.",
                    "disposition": "proposed",
                    "maturity": "unassessed",
                },
                "note": "A second claim.",
                "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
            }
        )
        errors = validate_dataset(data)
        self.assertTrue(
            any("must name a claim change in this round" in error for error in errors)
        )

    def test_question_resolved_requires_active_disposition(self):
        data = valid_dataset()
        data["rounds"][0]["claim_changes"][0]["after"]["disposition"] = "active"
        data["rounds"][1]["claim_changes"][0]["before"]["disposition"] = "active"
        data["rounds"][1]["effect_basis"][0]["basis"] = "question_resolved"
        errors = validate_dataset(data)
        self.assertTrue(
            any("does not move from proposed/disputed to active" in error for error in errors)
        )

    def test_correct_needs_counterevidence_or_boundary_basis(self):
        data = valid_dataset()
        data["rounds"][1]["primary_effect"] = "correct"
        data["rounds"][1]["effects"] = ["correct"]
        data["rounds"][1]["effect_basis"][0].update(effect="correct", basis="support_gained")
        errors = validate_dataset(data)
        self.assertTrue(
            any("no counterevidence or boundary_identified basis" in error for error in errors)
        )

    def test_gate_basis_requires_a_passed_gate(self):
        data = custom_dataset()
        data["rounds"][0]["effect_basis"] = [
            {
                "effect": "advance",
                "basis": "maturity_check",
                "gate_id": "scope",
                "note": "Scope gate passed in this round.",
            }
        ]
        self.assertEqual(validate_dataset(data), [])
        data["rounds"][0]["gates"][0]["status"] = "not_met"
        errors = validate_dataset(data)
        self.assertTrue(
            any("must name a passed gate in this round" in error for error in errors)
        )

    def test_valid_blind_review_is_accepted(self):
        data = valid_dataset()
        data["blind_reviews"] = [
            {
                "round_id": "02",
                "reviewer": "Researcher",
                "reviewed_at": "2026-12-30",
                "ai": {
                    "primary_effect": "deepen",
                    "effects": ["deepen", "maintain"],
                    "thread_ids": ["T1"],
                },
                "human": {
                    "primary_effect": "deepen",
                    "effects": ["deepen"],
                    "thread_ids": ["T1"],
                },
                "note": "I read the comparison as deepening the main claim only.",
            }
        ]
        self.assertEqual(validate_dataset(data), [])

    def test_blind_review_ai_snapshot_must_match_the_round(self):
        data = valid_dataset()
        data["blind_reviews"] = [
            {
                "round_id": "02",
                "reviewer": "Researcher",
                "ai": {
                    "primary_effect": "expand",
                    "effects": ["expand"],
                    "thread_ids": ["T1"],
                },
                "human": {
                    "primary_effect": "deepen",
                    "effects": ["deepen"],
                    "thread_ids": ["T1"],
                },
                "note": "Wrong AI snapshot.",
            }
        ]
        errors = validate_dataset(data)
        self.assertTrue(
            any("does not match the recorded AI draft label" in error for error in errors)
        )

    def test_blind_review_requires_note_and_valid_human_label(self):
        data = valid_dataset()
        data["blind_reviews"] = [
            {
                "round_id": "02",
                "reviewer": "Researcher",
                "ai": {
                    "primary_effect": "deepen",
                    "effects": ["deepen", "maintain"],
                    "thread_ids": ["T1"],
                },
                "human": {
                    "primary_effect": "deepen",
                    "effects": ["unclear"],
                    "thread_ids": ["T9"],
                },
                "note": "",
            }
        ]
        errors = validate_dataset(data)
        self.assertTrue(any("note must be a non-empty string" in error for error in errors))
        self.assertTrue(any("primary_effect must be in effects" in error for error in errors))
        self.assertTrue(any("unknown thread" in error for error in errors))

    def test_blind_review_rejects_duplicate_round_and_reviewer(self):
        data = valid_dataset()
        review = {
            "round_id": "02",
            "reviewer": "Researcher",
            "ai": {
                "primary_effect": "deepen",
                "effects": ["deepen", "maintain"],
                "thread_ids": ["T1"],
            },
            "human": {
                "primary_effect": "deepen",
                "effects": ["deepen"],
                "thread_ids": ["T1"],
            },
            "note": "First.",
        }
        data["blind_reviews"] = [review, dict(review, note="Second.")]
        errors = validate_dataset(data)
        self.assertTrue(
            any("duplicates a blind review" in error for error in errors)
        )

    def test_blind_reviews_list_is_required(self):
        data = valid_dataset()
        del data["blind_reviews"]
        errors = validate_dataset(data)
        self.assertTrue(any("blind_reviews must be a list" in error for error in errors))

    def test_legacy_blind_calibration_flag_is_ignored(self):
        data = reviewed_dataset()
        data["calibrations"][0]["blind"] = "yes"
        self.assertEqual(validate_dataset(data), [])

    def test_valid_value_checks_are_accepted(self):
        data = valid_dataset()
        data["rounds"][0]["value_checks"] = [
            {
                "id": "V-01-1",
                "statement": "The pilot estimate is positive.",
                "note": "Declared numeric assertion.",
                "assertions": [
                    {
                        "path": "a.csv",
                        "locator": "row=2",
                        "field": "estimate",
                        "op": "gt",
                        "expected": 0.01,
                    },
                    {
                        "path": "a.csv",
                        "locator": "row=2",
                        "field": "estimate",
                        "op": "approx",
                        "expected": 0.01,
                        "tolerance": 0.001,
                    },
                ],
            }
        ]
        self.assertEqual(validate_dataset(data), [])

    def test_value_checks_reject_bad_ops_expected_and_duplicates(self):
        data = valid_dataset()
        data["rounds"][0]["value_checks"] = [
            {
                "id": "V-01-1",
                "statement": "Bad assertion.",
                "assertions": [
                    {
                        "path": "a.csv",
                        "locator": "row=2",
                        "field": "estimate",
                        "op": "larger",
                        "expected": True,
                    },
                    {
                        "path": "../outside.csv",
                        "locator": "row=2",
                        "field": "estimate",
                        "op": "lt",
                        "expected": float("nan"),
                        "tolerance": -1,
                    },
                ],
            },
            {
                "id": "V-01-1",
                "statement": "Duplicate id.",
                "assertions": [
                    {
                        "path": "a.csv",
                        "locator": "row=2",
                        "field": "estimate",
                        "op": "eq",
                        "expected": 3,
                    }
                ],
            },
        ]
        errors = validate_dataset(data)
        self.assertTrue(any("op must be one of" in error for error in errors))
        self.assertTrue(any("expected must be a finite number" in error for error in errors))
        self.assertTrue(any("safe forward-slash relative path" in error for error in errors))
        self.assertTrue(any("tolerance must be a non-negative finite number" in error for error in errors))
        self.assertTrue(any("id is duplicated" in error for error in errors))

    def test_value_checks_require_assertions(self):
        data = valid_dataset()
        data["rounds"][0]["value_checks"] = [
            {"id": "V-01-1", "statement": "No assertions.", "assertions": []}
        ]
        errors = validate_dataset(data)
        self.assertTrue(any("assertions must be a non-empty list" in error for error in errors))

    def test_value_check_path_must_be_cited_in_the_round(self):
        data = valid_dataset()
        data["rounds"][0]["value_checks"] = [
            {
                "id": "V-01-1",
                "statement": "Uncited data.",
                "assertions": [
                    {
                        "path": "uncited.csv",
                        "locator": "row=2",
                        "field": "estimate",
                        "op": "gt",
                        "expected": 0,
                    }
                ],
            }
        ]
        errors = validate_dataset(data)
        self.assertTrue(
            any("must also be cited in this round" in error for error in errors)
        )


if __name__ == "__main__":
    unittest.main()
