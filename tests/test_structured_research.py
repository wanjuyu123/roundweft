"""Tests for structured claims/questions and protocol parameter comparison."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from roundweft.structured_research import (
    MAX_ADDED_NOTES,
    MAX_CLAIMS,
    MAX_CHANGES,
    MAX_NOTE_LENGTH,
    MAX_NOTES_PER_QUESTION,
    MAX_PARAMETERS,
    MAX_TEXT_LENGTH,
    MAX_VALUE_TEXT_LENGTH,
    OPEN_QUESTION_STATUSES,
    STRUCTURED_RESEARCH_VERSION,
    compare_claims,
    compare_parameters,
    compare_questions,
    extract_claims,
    extract_parameters,
    extract_questions,
    is_claims_path,
    is_parameter_document_path,
    is_questions_path,
)


def jdump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def by_key(result: dict) -> dict[str, dict]:
    return {param["key"]: param for param in result["parameters"]}


class PathRecognitionTests(unittest.TestCase):
    def test_claims_paths(self) -> None:
        for path in (
            "claims.json",
            "report/claims.json",
            "data/claim_records.json",
            "data/claim-records-2024.json",
            "reports/CLAIMS.JSON",
            r"research\claims\round01_claims.json",
            "report/my_claims.json",
        ):
            self.assertTrue(is_claims_path(path), path)
        for path in (
            "notes/questions.json",
            "claims_questions.json",
            "questions_about_claims.json",
            "claims.txt",
            "claims.yaml",
            "claims_schema.json",
            "claims/template.json",
            "claims/README.md",
            "report/metrics.json",
            "",
            None,
            123,
        ):
            self.assertFalse(is_claims_path(path), path)

    def test_questions_paths(self) -> None:
        for path in (
            "questions.json",
            "notes/questions.json",
            "open_questions.json",
            "research_question_records.json",
            "notes/questions_round02.json",
            r"notes\questions\questions_round02.json",
        ):
            self.assertTrue(is_questions_path(path), path)
        for path in (
            "report/claims.json",
            "claim_questions.json",
            "questions_claims.json",
            "questions.yaml",
            "questions_schema.json",
            "q_and_a.json",
            "notes/open_questions.md",
            "",
            None,
        ):
            self.assertFalse(is_questions_path(path), path)

    def test_parameter_document_paths(self) -> None:
        for path in (
            "protocol/analysis_plan.md",
            "protocols/protocol.json",
            "config/settings.yaml",
            "configs/experiment.yml",
            "experiments/run_params.json",
            "params/model.toml",
            "report/analysis_plan.md",
            "docs/preregistration-v2.md",
            "docs/pre-registration.md",
            "config.toml",
            "study_protocol.json",
            "model_params.yaml",
            "settings.json",
            "analysis-plan.yaml",
            r"protocol\config.json",
        ):
            self.assertTrue(is_parameter_document_path(path), path)
        for path in (
            "results/protocol.md",
            "protocol/results.json",
            "experiments/metrics.json",
            "protocol/metrics.yaml",
            "config/claims.json",
            "config/questions.json",
            "notes/questions.yaml",
            "report/notes.md",
            "protocol/table.csv",
            "config.ini",
            "protocol/README.txt",
            "experiments/README",
            "metrics.yaml",
            "results/summary.json",
            "",
            None,
        ):
            self.assertFalse(is_parameter_document_path(path), path)

    def test_accepts_pathlib_paths(self) -> None:
        self.assertTrue(is_claims_path(Path("report/claims.json")))
        self.assertTrue(is_questions_path(Path("notes/questions.json")))
        self.assertTrue(
            is_parameter_document_path(Path("protocol/analysis_plan.md"))
        )
        result = extract_claims(jdump({"claims": [{"id": "C1"}]}))
        self.assertTrue(result["ok"])


class ClaimsTests(unittest.TestCase):
    def test_extract_claims_aliases_pointers_and_locators(self) -> None:
        text = jdump(
            {
                "project": "p",
                "claims": [
                    {
                        "claim_id": "C1",
                        "status": "supported",
                        "statement": "A causes B",
                    },
                    {"id": "C2", "state": "draft", "text": "X is higher"},
                    {"key": "C3", "description": "Y is lower"},
                    {"claim_id": "C4", "claim": "Z holds", "status": "open"},
                ],
            }
        )
        result = extract_claims(text)
        self.assertTrue(result["ok"])
        self.assertIsNone(result["error"])
        self.assertEqual(result["count"], 4)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(
            [claim["claim_id"] for claim in result["claims"]],
            ["C1", "C2", "C3", "C4"],
        )
        first = result["claims"][0]
        self.assertEqual(first["status"], "supported")
        self.assertEqual(first["statement"], "A causes B")
        self.assertEqual(first["pointer"], "/claims/0")
        self.assertEqual(first["locator"], "pointer=/claims/0")
        self.assertEqual(result["claims"][1]["pointer"], "/claims/1")
        self.assertEqual(result["claims"][2]["statement"], "Y is lower")
        self.assertEqual(result["claims"][3]["statement"], "Z holds")
        # No claim fields beyond the documented keys.
        self.assertEqual(
            set(first),
            {"claim_id", "status", "statement", "pointer", "locator"},
        )

    def test_extract_claims_top_level_list_and_empty(self) -> None:
        result = extract_claims(
            jdump(
                [
                    {"claim_id": "C1", "status": "ok", "statement": "s"},
                    {"id": "C2"},
                ]
            )
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["claims"][0]["pointer"], "/0")
        self.assertEqual(result["claims"][0]["locator"], "pointer=/0")
        self.assertEqual(result["claims"][1]["pointer"], "/1")
        self.assertIsNone(result["claims"][1]["status"])
        self.assertIsNone(result["claims"][1]["statement"])

        empty = extract_claims("[]")
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["count"], 0)
        self.assertEqual(empty["claims"], [])
        self.assertEqual(empty["unresolved"], [])

    def test_compare_claims_status_changed(self) -> None:
        previous = jdump(
            {
                "claims": [
                    {
                        "claim_id": "C1",
                        "status": "supported",
                        "statement": "A causes B",
                    }
                ]
            }
        )
        current = jdump(
            {
                "claims": [
                    {
                        "claim_id": "C1",
                        "status": "refuted",
                        "statement": "A causes B",
                    }
                ]
            }
        )
        result = compare_claims(
            previous,
            current,
            path="report/claims.json",
            previous_round_id="01",
            current_round_id="02",
        )
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["claim_id"], "C1")
        self.assertEqual(change["change"], "status_changed")
        self.assertEqual(change["before_status"], "supported")
        self.assertEqual(change["after_status"], "refuted")
        self.assertEqual(change["before_statement"], "A causes B")
        self.assertEqual(change["after_statement"], "A causes B")
        self.assertEqual(change["path"], "report/claims.json")
        self.assertEqual(change["locator"], "pointer=/claims/0")
        self.assertEqual(change["previous_locator"], "pointer=/claims/0")
        self.assertEqual(change["source"], "structured_claims")
        self.assertEqual(change["previous_round_id"], "01")
        self.assertEqual(change["current_round_id"], "02")
        self.assertEqual(result["added_claims"], [])
        self.assertEqual(result["removed_claims"], [])
        self.assertEqual(result["unresolved"], [])

    def test_compare_claims_statement_whitespace_normalisation(self) -> None:
        # Whitespace-only differences are not statement changes.
        previous = jdump(
            {
                "claims": [
                    {
                        "claim_id": "C1",
                        "status": "supported",
                        "statement": "A  causes\nB",
                    }
                ]
            }
        )
        current = jdump(
            {
                "claims": [
                    {
                        "claim_id": "C1",
                        "status": "supported",
                        "statement": "A causes B",
                    }
                ]
            }
        )
        unchanged = compare_claims(previous, current, path="claims.json")
        self.assertTrue(unchanged["ok"])
        self.assertEqual(unchanged["changes"], [])

        # A real statement change is reported with raw (clipped) statements.
        changed_text = jdump(
            {
                "claims": [
                    {
                        "claim_id": "C1",
                        "status": "supported",
                        "statement": "A causes   B in women",
                    }
                ]
            }
        )
        changed = compare_claims(previous, changed_text, path="claims.json")
        self.assertEqual(len(changed["changes"]), 1)
        change = changed["changes"][0]
        self.assertEqual(change["change"], "statement_changed")
        self.assertEqual(change["before_status"], "supported")
        self.assertEqual(change["after_status"], "supported")
        self.assertEqual(change["before_statement"], "A  causes\nB")
        self.assertEqual(change["after_statement"], "A causes   B in women")

    def test_compare_claims_status_and_statement_changed(self) -> None:
        previous = jdump(
            {"claims": [{"id": "C1", "status": "draft", "text": "old"}]}
        )
        current = jdump(
            {"claims": [{"id": "C1", "status": "supported", "text": "new"}]}
        )
        result = compare_claims(previous, current, path="claims.json")
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["change"], "status_and_statement_changed")
        self.assertEqual(change["before_status"], "draft")
        self.assertEqual(change["after_status"], "supported")
        self.assertEqual(change["before_statement"], "old")
        self.assertEqual(change["after_statement"], "new")

    def test_compare_claims_added_removed_and_unchanged(self) -> None:
        previous = jdump(
            {
                "claims": [
                    {"claim_id": "C1", "status": "s", "statement": "same"},
                    {"claim_id": "C2", "status": "s", "statement": "gone"},
                    {"claim_id": "C3", "status": "s", "statement": "stays"},
                ]
            }
        )
        current = jdump(
            {
                "claims": [
                    {"claim_id": "C1", "status": "s", "statement": "same"},
                    {"claim_id": "C3", "status": "s", "statement": "stays"},
                    {"claim_id": "C4", "status": "s", "statement": "new"},
                ]
            }
        )
        result = compare_claims(previous, current, path="claims.json")
        self.assertTrue(result["ok"])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["added_claims"], ["C4"])
        self.assertEqual(result["removed_claims"], ["C2"])

    def test_compare_claims_bad_json_is_reported_not_raised(self) -> None:
        bad = extract_claims("{not json")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["claims"], [])
        self.assertEqual(bad["count"], 0)
        self.assertEqual(bad["error"]["kind"], "json_parse_error")
        self.assertEqual(bad["unresolved"][0]["kind"], "json_parse_error")

        good = jdump({"claims": [{"claim_id": "C1", "status": "s"}]})
        bad_text = "{not json"
        result = compare_claims(
            bad_text,
            good,
            path="claims.json",
            previous_round_id="01",
            current_round_id="02",
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["added_claims"], [])
        self.assertEqual(result["removed_claims"], [])
        self.assertEqual(result["unresolved"][0]["kind"], "json_parse_error")
        self.assertEqual(result["unresolved"][0]["side"], "previous")
        self.assertEqual(bad_text, "{not json")

        both_bad = compare_claims("nope", "also nope", path="claims.json")
        self.assertFalse(both_bad["ok"])
        self.assertEqual(
            {item["side"] for item in both_bad["unresolved"]},
            {"previous", "current"},
        )

    def test_claims_missing_id_duplicate_and_invalid_entries(self) -> None:
        raw = jdump(
            [
                {"claim_id": "C1", "status": "ok", "statement": "a"},
                {"status": "lost"},
                "not-an-object",
                {"id": "C1", "status": "dup", "statement": "duplicate"},
                {"key": 7, "text": "numeric id"},
            ]
        )
        result = extract_claims(raw)
        self.assertTrue(result["ok"])
        self.assertEqual([claim["claim_id"] for claim in result["claims"]], ["C1", "7"])
        self.assertEqual(result["claims"][0]["status"], "ok")
        self.assertEqual(result["claims"][1]["status"], None)
        kinds = [item["kind"] for item in result["unresolved"]]
        self.assertIn("missing_claim_id", kinds)
        self.assertIn("invalid_claim_entry", kinds)
        self.assertIn("duplicate_claim_id", kinds)
        pointers = {
            item["kind"]: item["pointer"] for item in result["unresolved"]
        }
        self.assertEqual(pointers["missing_claim_id"], "/1")
        self.assertEqual(pointers["invalid_claim_entry"], "/2")
        self.assertEqual(pointers["duplicate_claim_id"], "/3")

        # The comparison still runs on the usable claims and surfaces issues.
        compared = compare_claims(raw, raw, path="claims.json")
        self.assertTrue(compared["ok"])
        self.assertEqual(compared["changes"], [])
        self.assertEqual(compared["added_claims"], [])
        self.assertEqual(compared["removed_claims"], [])
        self.assertEqual(
            {(item["kind"], item["side"]) for item in compared["unresolved"]},
            {
                ("missing_claim_id", "previous"),
                ("invalid_claim_entry", "previous"),
                ("duplicate_claim_id", "previous"),
                ("missing_claim_id", "current"),
                ("invalid_claim_entry", "current"),
                ("duplicate_claim_id", "current"),
            },
        )

    def test_claims_locators_after_reorder(self) -> None:
        previous = jdump(
            [
                {"claim_id": "C1", "status": "open", "statement": "s1"},
                {"claim_id": "C2", "status": "open", "statement": "s2"},
            ]
        )
        current = jdump(
            [
                {"claim_id": "C2", "status": "open", "statement": "s2"},
                {"claim_id": "C1", "status": "closed", "statement": "s1"},
            ]
        )
        result = compare_claims(previous, current, path="claims.json")
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["claim_id"], "C1")
        self.assertEqual(change["previous_locator"], "pointer=/0")
        self.assertEqual(change["locator"], "pointer=/1")

    def test_claims_wrong_shape_and_non_string_input(self) -> None:
        missing = extract_claims("{}")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"]["kind"], "missing_claims")
        self.assertEqual(missing["claims"], [])

        wrong = extract_claims(jdump({"claims": {"id": "C1"}}))
        self.assertFalse(wrong["ok"])
        self.assertEqual(wrong["error"]["kind"], "claims_not_a_list")

        scalar = extract_claims("123")
        self.assertFalse(scalar["ok"])
        self.assertEqual(scalar["error"]["kind"], "top_level_not_list_or_object")

        none_input = extract_claims(None)
        self.assertFalse(none_input["ok"])
        self.assertEqual(none_input["error"]["kind"], "invalid_text")

    def test_claims_caps_and_statement_clipping(self) -> None:
        claims = [
            {"claim_id": f"C{index}", "status": "ok", "statement": "x"}
            for index in range(MAX_CLAIMS + 3)
        ]
        result = extract_claims(jdump({"claims": claims}))
        self.assertEqual(result["count"], MAX_CLAIMS)
        self.assertTrue(result["truncated"])
        kinds = [item["kind"] for item in result["unresolved"]]
        self.assertIn("claims_truncated", kinds)

        long_statement = "y" * (MAX_TEXT_LENGTH + 50)
        clipped = extract_claims(
            jdump({"claims": [{"claim_id": "L1", "statement": long_statement}]})
        )
        self.assertTrue(clipped["truncated"])
        self.assertEqual(len(clipped["claims"][0]["statement"]), MAX_TEXT_LENGTH)
        self.assertTrue(clipped["claims"][0]["statement"].endswith("…"))


class QuestionsTests(unittest.TestCase):
    def test_extract_questions_open_rules(self) -> None:
        raw = jdump(
            [
                {"question_id": "s-open", "status": "open"},
                {"question_id": "s-unresolved", "status": "unresolved"},
                {"question_id": "s-pending", "status": "pending"},
                {"question_id": "s-active", "status": "active"},
                {"question_id": "s-progress", "status": "In Progress"},
                {"question_id": "s-resolved", "status": "resolved"},
                {"question_id": "s-closed", "status": "closed"},
                {"question_id": "s-answered", "status": "answered"},
                {"question_id": "r-false", "resolved": False},
                {"question_id": "r-true", "resolved": True},
                {"question_id": "o-true", "open": True},
                {"question_id": "o-false", "open": False},
                {"question_id": "none"},
                {"question_id": "r-wins", "resolved": True, "open": True},
            ]
        )
        result = extract_questions(raw)
        self.assertTrue(result["ok"])
        states = {q["question_id"]: q["open"] for q in result["questions"]}
        self.assertEqual(
            states,
            {
                "s-open": True,
                "s-unresolved": True,
                "s-pending": True,
                "s-active": True,
                "s-progress": True,
                "s-resolved": False,
                "s-closed": False,
                "s-answered": False,
                "r-false": True,
                "r-true": False,
                "o-true": True,
                "o-false": False,
                "none": False,
                "r-wins": False,
            },
        )
        self.assertIn("open", OPEN_QUESTION_STATUSES)
        self.assertIn("in_progress", OPEN_QUESTION_STATUSES)
        self.assertEqual(result["questions"][0]["pointer"], "/0")
        self.assertEqual(result["questions"][0]["locator"], "pointer=/0")

    def test_extract_questions_notes_shapes_and_unresolved_notes(self) -> None:
        raw = jdump(
            [
                {
                    "question_id": "Q1",
                    "status": "open",
                    "notes": [
                        "first",
                        {"text": "second"},
                        {"note": "third"},
                        {"statement": "fourth"},
                    ],
                    "unresolved_notes": ["explicit unresolved"],
                },
                {
                    "question_id": "Q2",
                    "status": "open",
                    "notes": ["ok", 5, {"text": None}, {}],
                },
                {"id": "Q3", "resolved": False, "notes": "single note"},
                {"key": "Q4", "open": True, "unresolved_notes": "one unresolved"},
            ]
        )
        result = extract_questions(raw)
        self.assertTrue(result["ok"])
        questions = {q["question_id"]: q for q in result["questions"]}
        self.assertEqual(
            questions["Q1"]["notes"],
            ["first", "second", "third", "fourth"],
        )
        self.assertEqual(questions["Q1"]["unresolved_notes"], ["explicit unresolved"])
        self.assertEqual(questions["Q2"]["notes"], ["ok"])
        self.assertEqual(len(questions["Q2"]["unresolved_notes"]), 3)
        self.assertTrue(questions["Q2"]["unresolved_notes"][0].startswith("notes[1]"))
        self.assertEqual(questions["Q3"]["notes"], ["single note"])
        self.assertTrue(questions["Q3"]["open"])
        self.assertEqual(questions["Q4"]["unresolved_notes"], ["one unresolved"])
        self.assertEqual(result["count"], 4)
        self.assertEqual(result["questions"][0]["pointer"], "/0")

    def test_compare_questions_persistent_added_note(self) -> None:
        previous = jdump(
            {
                "questions": [
                    {
                        "question_id": "Q1",
                        "status": "open",
                        "notes": ["initial note"],
                    }
                ]
            }
        )
        current = jdump(
            {
                "questions": [
                    {
                        "question_id": "Q1",
                        "status": "open",
                        "notes": ["initial note", "follow-up note"],
                    }
                ]
            }
        )
        result = compare_questions(
            previous,
            current,
            path="notes/questions.json",
            previous_round_id="01",
            current_round_id="02",
        )
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["persistent"]), 1)
        event = result["persistent"][0]
        self.assertEqual(event["question_id"], "Q1")
        self.assertEqual(event["status_before"], "open")
        self.assertEqual(event["status_after"], "open")
        self.assertEqual(event["added_notes"], ["follow-up note"])
        self.assertEqual(event["note_count_before"], 1)
        self.assertEqual(event["note_count_after"], 2)
        self.assertEqual(event["added_unresolved_notes"], [])
        self.assertEqual(event["path"], "notes/questions.json")
        self.assertEqual(event["locator"], "pointer=/questions/0")
        self.assertEqual(event["previous_locator"], "pointer=/questions/0")
        self.assertEqual(event["source"], "structured_questions")
        self.assertEqual(event["previous_round_id"], "01")
        self.assertEqual(event["current_round_id"], "02")
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["resolved"], [])
        self.assertEqual(result["opened"], [])

    def test_compare_questions_no_new_note_is_not_persistent(self) -> None:
        previous = jdump(
            {
                "questions": [
                    {
                        "question_id": "Q1",
                        "status": "open",
                        "notes": ["alpha", "beta"],
                    },
                    {"question_id": "Q2", "status": "pending", "notes": ["same"]},
                ]
            }
        )
        # Q1 notes reordered and whitespace-normalised only; Q2 identical.
        current = jdump(
            {
                "questions": [
                    {
                        "question_id": "Q1",
                        "status": "open",
                        "notes": ["beta", "alpha"],
                    },
                    {"question_id": "Q2", "status": "pending", "notes": ["same  "]},
                ]
            }
        )
        result = compare_questions(previous, current, path="notes/questions.json")
        self.assertTrue(result["ok"])
        self.assertEqual(result["persistent"], [])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["resolved"], [])
        self.assertEqual(result["opened"], [])

    def test_compare_questions_resolved_opened_removed_added(self) -> None:
        previous = jdump(
            {
                "questions": [
                    {"question_id": "Q1", "status": "open", "notes": ["n1"]},
                    {
                        "question_id": "Q2",
                        "status": "resolved",
                        "notes": ["old", "closed"],
                    },
                    {"question_id": "Q5", "status": "open", "notes": ["still"]},
                ]
            }
        )
        current = jdump(
            {
                "questions": [
                    {"question_id": "Q1", "status": "resolved", "notes": ["n1"]},
                    {
                        "question_id": "Q2",
                        "status": "open",
                        "notes": ["old", "closed", "reopened"],
                    },
                    {"question_id": "Q3", "status": "pending", "notes": []},
                    {"question_id": "Q4", "status": "resolved", "notes": []},
                ]
            }
        )
        result = compare_questions(previous, current, path="notes/questions.json")
        self.assertTrue(result["ok"])
        # Q1 resolved (even if notes were added) and Q2 was not open before;
        # new questions are not persistent either.
        self.assertEqual(result["persistent"], [])
        self.assertEqual(result["resolved"], ["Q1"])
        self.assertEqual(result["opened"], ["Q2", "Q3"])
        self.assertEqual(
            [(item["question_id"], item["change"]) for item in result["changes"]],
            [
                ("Q1", "resolved"),
                ("Q2", "reopened"),
                ("Q5", "removed"),
                ("Q3", "added"),
                ("Q4", "added"),
            ],
        )
        resolved_change = result["changes"][0]
        self.assertTrue(resolved_change["open_before"])
        self.assertFalse(resolved_change["open_after"])
        self.assertEqual(resolved_change["status_after"], "resolved")
        reopened = result["changes"][1]
        self.assertFalse(reopened["open_before"])
        self.assertTrue(reopened["open_after"])
        removed = result["changes"][2]
        self.assertIsNone(removed["locator"])
        self.assertEqual(removed["previous_locator"], "pointer=/questions/2")
        added = result["changes"][3]
        self.assertIsNone(added["previous_locator"])
        self.assertEqual(added["locator"], "pointer=/questions/2")

    def test_compare_questions_persistent_on_unresolved_notes_only(self) -> None:
        previous = jdump(
            {
                "questions": [
                    {
                        "question_id": "Q5",
                        "status": "open",
                        "notes": ["x"],
                        "unresolved_notes": ["u1"],
                    }
                ]
            }
        )
        current = jdump(
            {
                "questions": [
                    {
                        "question_id": "Q5",
                        "status": "open",
                        "notes": ["x"],
                        "unresolved_notes": ["u1", "u2"],
                    }
                ]
            }
        )
        result = compare_questions(previous, current, path="notes/questions.json")
        self.assertEqual(len(result["persistent"]), 1)
        event = result["persistent"][0]
        self.assertEqual(event["question_id"], "Q5")
        self.assertEqual(event["added_notes"], [])
        self.assertEqual(event["added_unresolved_notes"], ["u2"])
        self.assertEqual(event["note_count_before"], 1)
        self.assertEqual(event["note_count_after"], 1)

    def test_compare_questions_status_change_while_open(self) -> None:
        previous = jdump(
            {
                "questions": [
                    {"question_id": "Q1", "status": "active", "notes": ["n1"]},
                    {"question_id": "Q2", "status": "active", "notes": ["m1"]},
                ]
            }
        )
        current = jdump(
            {
                "questions": [
                    {
                        "question_id": "Q1",
                        "status": "pending",
                        "notes": ["n1", "n2"],
                    },
                    {"question_id": "Q2", "status": "pending", "notes": ["m1"]},
                ]
            }
        )
        result = compare_questions(previous, current, path="notes/questions.json")
        self.assertEqual([item["question_id"] for item in result["persistent"]], ["Q1"])
        event = result["persistent"][0]
        self.assertEqual(event["status_before"], "active")
        self.assertEqual(event["status_after"], "pending")
        self.assertEqual(event["added_notes"], ["n2"])
        self.assertEqual(
            [(item["question_id"], item["change"]) for item in result["changes"]],
            [("Q1", "status_changed"), ("Q2", "status_changed")],
        )
        self.assertEqual(result["resolved"], [])
        self.assertEqual(result["opened"], [])

    def test_compare_questions_bad_json(self) -> None:
        bad = extract_questions("[")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["questions"], [])
        self.assertEqual(bad["error"]["kind"], "json_parse_error")

        good = jdump({"questions": [{"question_id": "Q1", "status": "open"}]})
        result = compare_questions(
            good,
            "not json",
            path="notes/questions.json",
            previous_round_id="01",
            current_round_id="02",
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["persistent"], [])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["resolved"], [])
        self.assertEqual(result["opened"], [])
        self.assertEqual(result["unresolved"][0]["kind"], "json_parse_error")
        self.assertEqual(result["unresolved"][0]["side"], "current")

    def test_questions_top_level_list_and_reordered_locators(self) -> None:
        previous = jdump(
            [
                {"question_id": "Q1", "status": "open", "notes": []},
                {"question_id": "Q2", "status": "open", "notes": []},
            ]
        )
        current = jdump(
            [
                {"question_id": "Q2", "status": "open", "notes": []},
                {"question_id": "Q1", "status": "open", "notes": ["later"]},
            ]
        )
        extracted = extract_questions(previous)
        self.assertEqual(extracted["questions"][0]["pointer"], "/0")
        result = compare_questions(previous, current, path="notes/questions.json")
        self.assertEqual(len(result["persistent"]), 1)
        event = result["persistent"][0]
        self.assertEqual(event["question_id"], "Q1")
        self.assertEqual(event["previous_locator"], "pointer=/0")
        self.assertEqual(event["locator"], "pointer=/1")

    def test_questions_missing_duplicate_ids_and_wrong_shape(self) -> None:
        raw = jdump(
            [
                {"question_id": "Q1", "status": "open"},
                "bad",
                {"question_id": "Q1", "status": "closed"},
                {"status": "open"},
            ]
        )
        result = extract_questions(raw)
        self.assertTrue(result["ok"])
        self.assertEqual([q["question_id"] for q in result["questions"]], ["Q1"])
        kinds = [item["kind"] for item in result["unresolved"]]
        self.assertIn("invalid_question_entry", kinds)
        self.assertIn("duplicate_question_id", kinds)
        self.assertIn("missing_question_id", kinds)

        missing = extract_questions("{}")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"]["kind"], "missing_questions")
        wrong = extract_questions(jdump({"questions": "nope"}))
        self.assertFalse(wrong["ok"])
        self.assertEqual(wrong["error"]["kind"], "questions_not_a_list")
        non_string = extract_questions(None)
        self.assertFalse(non_string["ok"])
        self.assertEqual(non_string["error"]["kind"], "invalid_text")

    def test_question_note_and_added_note_truncation(self) -> None:
        long_note = "z" * (MAX_NOTE_LENGTH + 100)
        extracted = extract_questions(
            jdump(
                {
                    "questions": [
                        {"question_id": "Q1", "status": "open", "notes": [long_note]}
                    ]
                }
            )
        )
        self.assertTrue(extracted["truncated"])
        self.assertEqual(len(extracted["questions"][0]["notes"][0]), MAX_NOTE_LENGTH)
        self.assertTrue(extracted["questions"][0]["notes"][0].endswith("…"))

        many = [f"note {index}" for index in range(MAX_NOTES_PER_QUESTION + 5)]
        capped = extract_questions(
            jdump({"questions": [{"question_id": "Q2", "status": "open", "notes": many}]})
        )
        self.assertTrue(capped["truncated"])
        self.assertEqual(len(capped["questions"][0]["notes"]), MAX_NOTES_PER_QUESTION)
        self.assertTrue(
            any("note cap" in note for note in capped["questions"][0]["unresolved_notes"])
        )

        previous = jdump(
            {"questions": [{"question_id": "Q3", "status": "open", "notes": []}]}
        )
        current = jdump(
            {
                "questions": [
                    {
                        "question_id": "Q3",
                        "status": "open",
                        "notes": [f"new {index}" for index in range(MAX_ADDED_NOTES + 5)],
                    }
                ]
            }
        )
        result = compare_questions(previous, current, path="notes/questions.json")
        self.assertTrue(result["truncated"])
        event = result["persistent"][0]
        self.assertTrue(event["truncated"])
        self.assertEqual(len(event["added_notes"]), MAX_ADDED_NOTES)
        self.assertEqual(event["note_count_after"], MAX_ADDED_NOTES + 5)


class ParameterExtractionTests(unittest.TestCase):
    def test_markdown_protocol_parameters_skips_and_locators(self) -> None:
        text = "\n".join(
            [
                "# Study protocol",  # 1
                "",  # 2
                "max_depth: 3",  # 3
                "analysis.alpha: 0.05   # significance threshold",  # 4
                "Note: this is not a parameter",  # 5
                "plain: enabled",  # 6
                "- alpha_level: 0.1",  # 7
                "| metric_name | value |",  # 8
                "| --- | --- |",  # 9
                "https://example.com/protocol",  # 10
                "",  # 11
                "```yaml",  # 12
                "alpha_level: 0.10",  # 13
                "seed = 42",  # 14
                "retries: 5 # inline comment",  # 15
                "flag: true",  # 16
                'label: "none"',  # 17
                "```",  # 18
            ]
        )
        result = extract_parameters(text, path="protocol/analysis_plan.md")
        self.assertTrue(result["ok"])
        self.assertEqual(result["format"], "markdown")
        self.assertIsNone(result["error"])
        self.assertEqual(result["unresolved"], [])
        params = by_key(result)
        self.assertEqual(
            list(params),
            [
                "max_depth",
                "analysis.alpha",
                "alpha_level",
                "seed",
                "retries",
                "flag",
                "label",
            ],
        )
        self.assertNotIn("Note", params)
        self.assertNotIn("note", params)
        self.assertNotIn("plain", params)
        self.assertEqual(params["max_depth"]["value"], 3)
        self.assertEqual(params["max_depth"]["line"], 3)
        self.assertEqual(params["max_depth"]["locator"], "line=3")
        self.assertIsNone(params["max_depth"]["pointer"])
        self.assertEqual(params["analysis.alpha"]["value"], 0.05)
        self.assertEqual(params["analysis.alpha"]["line"], 4)
        self.assertEqual(params["alpha_level"]["value"], 0.1)
        self.assertEqual(params["alpha_level"]["line"], 13)
        self.assertEqual(params["alpha_level"]["locator"], "line=13")
        self.assertEqual(params["seed"]["value"], 42)
        self.assertEqual(params["retries"]["value"], 5)
        self.assertIs(params["flag"]["value"], True)
        self.assertEqual(params["label"]["value"], "none")

    def test_markdown_value_types_and_comments(self) -> None:
        text = "\n".join(
            [
                "alpha_level: 0.05",
                "beta_flag: TRUE",
                "disabled_flag: false",
                "retry_limit: 3",
                "ratio_value: 5e-2",
                "negative_offset: -2",
                'quoted_number: "3"',
                "single_quoted: 'hello # not comment'",
                "bare_label: hgb-v2",
                "missing_value: null",
                "empty_value:",
                "inline_comment: 7 # note",
                "hash_text: abc#def",
            ]
        )
        result = extract_parameters(text, path="protocol/params.md")
        params = by_key(result)
        self.assertEqual(params["alpha_level"]["value"], 0.05)
        self.assertIs(params["beta_flag"]["value"], True)
        self.assertIs(params["disabled_flag"]["value"], False)
        self.assertEqual(params["retry_limit"]["value"], 3)
        self.assertEqual(params["ratio_value"]["value"], 0.05)
        self.assertEqual(params["negative_offset"]["value"], -2)
        self.assertEqual(params["quoted_number"]["value"], "3")
        self.assertEqual(params["single_quoted"]["value"], "hello # not comment")
        self.assertEqual(params["bare_label"]["value"], "hgb-v2")
        self.assertIsNone(params["missing_value"]["value"])
        self.assertEqual(params["missing_value"]["value_text"], "null")
        self.assertIsNone(params["empty_value"]["value"])
        self.assertEqual(params["inline_comment"]["value"], 7)
        self.assertEqual(params["hash_text"]["value"], "abc#def")
        self.assertEqual(params["quoted_number"]["value_text"], "3")

    def test_markdown_parameter_change_fields(self) -> None:
        previous = "max_depth: 3\nalpha_level: 0.05\n"
        current = "# Protocol v2\nmax_depth: 5\nalpha_level: 0.05\n"
        result = compare_parameters(
            previous,
            current,
            path="protocol/analysis_plan.md",
            previous_round_id="01",
            current_round_id="02",
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["format_before"], "markdown")
        self.assertEqual(result["format_after"], "markdown")
        self.assertEqual(result["added_parameters"], [])
        self.assertEqual(result["removed_parameters"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["parameter"], "max_depth")
        self.assertEqual(change["before"], 3)
        self.assertEqual(change["after"], 5)
        self.assertEqual(change["before_text"], "3")
        self.assertEqual(change["after_text"], "5")
        self.assertEqual(change["path"], "protocol/analysis_plan.md")
        self.assertEqual(change["before_locator"], "line=1")
        self.assertEqual(change["locator"], "line=2")
        self.assertEqual(change["source"], "protocol_parameter")
        self.assertEqual(change["previous_round_id"], "01")
        self.assertEqual(change["current_round_id"], "02")

    def test_markdown_same_value_and_formatting_reflow_no_changes(self) -> None:
        previous = "alpha_level: 0.05\nmax_depth: 3\nseed_value: 42\n"
        current = (
            "## Protocol\n"
            "seed_value: 42   # unchanged\n"
            "max_depth: 3.0\n"
            "alpha_level: 5e-2\n"
        )
        result = compare_parameters(
            previous, current, path="protocol/analysis_plan.md"
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["added_parameters"], [])
        self.assertEqual(result["removed_parameters"], [])
        self.assertEqual(result["unresolved"], [])

    def test_markdown_note_text_change_is_not_a_parameter(self) -> None:
        previous = (
            "# Protocol\n"
            "Note: the threshold follows the preregistered plan.\n"
            "max_depth: 3\n"
        )
        current = (
            "# Protocol\n"
            "Note: rewritten prose, still not a parameter.\n"
            "<!-- md comment -->\n"
            "max_depth: 3\n"
        )
        result = compare_parameters(
            previous, current, path="protocol/analysis_plan.md"
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["added_parameters"], [])
        self.assertEqual(result["removed_parameters"], [])
        extraction = extract_parameters(previous, path="protocol/analysis_plan.md")
        self.assertEqual([param["key"] for param in extraction["parameters"]], ["max_depth"])

    def test_markdown_added_and_removed_parameters(self) -> None:
        previous = "alpha_level: 0.05\nold_param: 1\n"
        current = "alpha_level: 0.05\nnew_param: 2\n"
        result = compare_parameters(
            previous, current, path="protocol/analysis_plan.md"
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["added_parameters"], ["new_param"])
        self.assertEqual(result["removed_parameters"], ["old_param"])

    def test_markdown_duplicate_key_first_wins_with_unresolved(self) -> None:
        text = "max_depth: 3\nmax_depth: 9\nseed_value: 7\n"
        result = extract_parameters(text, path="protocol/analysis_plan.md")
        self.assertTrue(result["ok"])
        params = by_key(result)
        self.assertEqual(params["max_depth"]["value"], 3)
        self.assertEqual(params["max_depth"]["line"], 1)
        self.assertEqual(result["count"], 2)
        kinds = [item["kind"] for item in result["unresolved"]]
        self.assertEqual(kinds, ["duplicate_parameter_key"])
        self.assertEqual(result["unresolved"][0]["line"], 2)
        self.assertEqual(result["unresolved"][0]["first_line"], 1)

    def test_json_nested_parameters_and_pointers(self) -> None:
        doc = {
            "model": {
                "name": "hgb",
                "params": {"learning_rate": 0.05, "max_depth": 3},
            },
            "features": ["age", "income"],
            "seed": 7,
            "standardize": True,
            "holdout": None,
            "empty_list": [],
        }
        text = json.dumps(doc, indent=2)
        result = extract_parameters(text, path="config/params.json")
        self.assertTrue(result["ok"])
        self.assertEqual(result["format"], "json")
        params = by_key(result)
        self.assertEqual(
            list(params),
            [
                "model.name",
                "model.params.learning_rate",
                "model.params.max_depth",
                "features",
                "seed",
                "standardize",
                "holdout",
                "empty_list",
            ],
        )
        self.assertEqual(
            params["model.params.learning_rate"]["value"], 0.05
        )
        self.assertEqual(
            params["model.params.learning_rate"]["pointer"], "/model/params/learning_rate"
        )
        self.assertEqual(
            params["model.params.learning_rate"]["locator"],
            "pointer=/model/params/learning_rate",
        )
        self.assertIsNone(params["model.params.learning_rate"]["line"])
        self.assertEqual(params["features"]["value"], ["age", "income"])
        self.assertEqual(params["features"]["pointer"], "/features")
        self.assertEqual(params["empty_list"]["value"], [])
        self.assertIsNone(params["holdout"]["value"])
        self.assertIs(params["standardize"]["value"], True)

    def test_json_key_reorder_and_whitespace_no_changes(self) -> None:
        previous = '{"a": 1, "b": {"c": 2}, "flag": true}'
        current = '{\n  "flag": true,\n  "b": {"c": 2.0},\n  "a": 1.0000000000\n}'
        result = compare_parameters(previous, current, path="config/params.json")
        self.assertTrue(result["ok"])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["added_parameters"], [])
        self.assertEqual(result["removed_parameters"], [])

    def test_json_nested_change_and_list_change(self) -> None:
        previous = jdump(
            {
                "model": {"params": {"learning_rate": 0.05, "max_depth": 3}},
                "features": ["age", "income"],
            }
        )
        current = jdump(
            {
                "features": ["age", "income", "region"],
                "model": {"params": {"learning_rate": 0.08, "max_depth": 3}},
            }
        )
        result = compare_parameters(
            previous,
            current,
            path="config/params.json",
            previous_round_id="01",
            current_round_id="02",
        )
        self.assertTrue(result["ok"])
        self.assertEqual(
            [change["parameter"] for change in result["changes"]],
            ["model.params.learning_rate", "features"],
        )
        learning = result["changes"][0]
        self.assertEqual(learning["before"], 0.05)
        self.assertEqual(learning["after"], 0.08)
        self.assertEqual(learning["before_locator"], "pointer=/model/params/learning_rate")
        self.assertEqual(learning["locator"], "pointer=/model/params/learning_rate")
        features = result["changes"][1]
        self.assertEqual(features["before"], ["age", "income"])
        self.assertEqual(features["after"], ["age", "income", "region"])
        self.assertEqual(features["before_text"], '["age","income"]')
        self.assertEqual(features["after_text"], '["age","income","region"]')
        self.assertEqual(features["locator"], "pointer=/features")

    def test_toml_parameters_and_change(self) -> None:
        previous = (
            'title = "study"\n'
            "alpha = 0.05\n"
            "seed = 7\n"
            'features = ["age", "income"]\n'
            "\n"
            "[model]\n"
            'name = "hgb"\n'
            "max_depth = 3\n"
            "\n"
            "[model.params]\n"
            "learning_rate = 1e-2\n"
        )
        result = extract_parameters(previous, path="protocol/config.toml")
        self.assertTrue(result["ok"])
        self.assertEqual(result["format"], "toml")
        params = by_key(result)
        self.assertEqual(params["title"]["value"], "study")
        self.assertEqual(params["alpha"]["value"], 0.05)
        self.assertEqual(params["features"]["value"], ["age", "income"])
        self.assertEqual(params["model.max_depth"]["value"], 3)
        self.assertEqual(params["model.params.learning_rate"]["value"], 0.01)
        self.assertEqual(
            params["model.params.learning_rate"]["pointer"],
            "/model/params/learning_rate",
        )

        current = previous.replace("max_depth = 3", "max_depth = 5").replace(
            "alpha = 0.05", "alpha = 0.06"
        )
        compared = compare_parameters(
            previous,
            current,
            path="protocol/config.toml",
            previous_round_id="01",
            current_round_id="02",
        )
        self.assertTrue(compared["ok"])
        self.assertEqual(compared["format_before"], "toml")
        self.assertEqual(
            [change["parameter"] for change in compared["changes"]],
            ["alpha", "model.max_depth"],
        )
        self.assertEqual(compared["changes"][1]["locator"], "pointer=/model/max_depth")

    def test_toml_invalid_returns_error(self) -> None:
        result = extract_parameters("alpha = [1,\n", path="protocol/config.toml")
        self.assertFalse(result["ok"])
        self.assertEqual(result["format"], "toml")
        self.assertEqual(result["parameters"], [])
        self.assertEqual(result["error"]["kind"], "toml_parse_error")
        self.assertEqual(result["unresolved"][0]["kind"], "toml_parse_error")

    def test_yaml_nested_mapping_lists_and_scalars(self) -> None:
        text = "\n".join(
            [
                "# config",
                "model:",
                "  name: hgb",
                "  params:",
                "    learning_rate: 0.05",
                "    max_depth: 3",
                "  weighted: true",
                "features:",
                "  - age",
                "  - income",
                'inline_features: [age, "income group"]',
                "threshold: 0.05 # comment",
                'label: "none"',
                "single: 'it''s ok'",
                "nothing: null",
                "empty_list: []",
                "url: http://example.com/x#frag",
            ]
        )
        result = extract_parameters(text, path="config/settings.yaml")
        self.assertTrue(result["ok"])
        self.assertEqual(result["format"], "yaml")
        self.assertEqual(result["unresolved"], [])
        params = by_key(result)
        self.assertEqual(params["model.name"]["value"], "hgb")
        self.assertEqual(params["model.params.learning_rate"]["value"], 0.05)
        self.assertEqual(
            params["model.params.learning_rate"]["pointer"],
            "/model/params/learning_rate",
        )
        self.assertEqual(params["model.params.max_depth"]["value"], 3)
        self.assertIs(params["model.weighted"]["value"], True)
        self.assertEqual(params["features"]["value"], ["age", "income"])
        self.assertEqual(params["features"]["pointer"], "/features")
        self.assertEqual(params["inline_features"]["value"], ["age", "income group"])
        self.assertEqual(params["threshold"]["value"], 0.05)
        self.assertEqual(params["label"]["value"], "none")
        self.assertEqual(params["single"]["value"], "it's ok")
        self.assertIsNone(params["nothing"]["value"])
        self.assertEqual(params["empty_list"]["value"], [])
        self.assertEqual(params["url"]["value"], "http://example.com/x#frag")

    def test_yaml_reflow_no_changes_and_nested_change(self) -> None:
        previous = (
            "model:\n  alpha: 0.05\n  layers: 3\nfeatures:\n  - a\n  - b\n"
        )
        reordered = (
            "features:\n  - a\n  - b\n"
            "model:\n  layers: 3\n  alpha: 5e-2 # same value\n"
        )
        unchanged = compare_parameters(
            previous, reordered, path="config/settings.yaml"
        )
        self.assertTrue(unchanged["ok"])
        self.assertEqual(unchanged["changes"], [])
        self.assertEqual(unchanged["added_parameters"], [])
        self.assertEqual(unchanged["removed_parameters"], [])

        changed = "model:\n  alpha: 0.06\n  layers: 4\nfeatures:\n  - a\n"
        result = compare_parameters(
            previous,
            changed,
            path="config/settings.yaml",
            previous_round_id="01",
            current_round_id="02",
        )
        self.assertTrue(result["ok"])
        self.assertEqual(
            [change["parameter"] for change in result["changes"]],
            ["model.alpha", "model.layers", "features"],
        )
        first = result["changes"][0]
        self.assertEqual(first["before"], 0.05)
        self.assertEqual(first["after"], 0.06)
        self.assertEqual(first["locator"], "pointer=/model/alpha")
        self.assertEqual(first["before_locator"], "pointer=/model/alpha")
        self.assertEqual(result["changes"][2]["after"], ["a"])

    def test_yaml_invalid_or_unsupported_returns_not_ok(self) -> None:
        cases = {
            "indent": "model:\n  alpha: 0.05\n beta: 1\n",
            "duplicate": "alpha: 1\nalpha: 2\n",
            "anchor": "alpha: &x 0.05\n",
            "flow_map": "model: {alpha: 0.05}\n",
            "block_scalar": "description: |\n  multi\n  line\n",
            "tab": "model:\n\talpha: 0.05\n",
            "unclosed_flow": "features: [a, b\n",
            "top_list": "- a\n- b\n",
        }
        for label, text in cases.items():
            with self.subTest(label=label):
                result = extract_parameters(text, path="config/settings.yaml")
                self.assertFalse(result["ok"], label)
                self.assertEqual(result["format"], "yaml")
                self.assertEqual(result["parameters"], [])
                self.assertIsNotNone(result["error"])
                self.assertEqual(result["unresolved"][0]["kind"], result["error"]["kind"])

        good = "model:\n  alpha: 0.05\n"
        bad = "model:\n  alpha: [1, 2\n"
        compared = compare_parameters(
            good, bad, path="config/settings.yaml", previous_round_id="01", current_round_id="02"
        )
        self.assertFalse(compared["ok"])
        self.assertEqual(compared["format_before"], "yaml")
        self.assertEqual(compared["format_after"], "yaml")
        self.assertEqual(compared["changes"], [])
        self.assertIn("yaml_invalid_flow_list", {item["kind"] for item in compared["unresolved"]})
        self.assertEqual(
            {item["side"] for item in compared["unresolved"]}, {"current"}
        )

    def test_format_detection_and_unknown(self) -> None:
        self.assertEqual(extract_parameters('{"a": 1}')["format"], "json")
        self.assertEqual(extract_parameters('{"a": 1}', path="config.json")["format"], "json")
        self.assertEqual(extract_parameters("a = 1\n")["format"], "toml")
        self.assertEqual(extract_parameters("model:\n  alpha: 0.05\n")["format"], "yaml")
        self.assertEqual(
            extract_parameters("Some prose\n\nmax_depth: 3\n")["format"], "markdown"
        )
        self.assertEqual(extract_parameters("", path="protocol.md")["format"], "markdown")
        self.assertTrue(extract_parameters("", path="protocol.md")["ok"])

        unknown = extract_parameters("x", path="config.ini")
        self.assertFalse(unknown["ok"])
        self.assertEqual(unknown["format"], "unknown")
        self.assertEqual(unknown["error"]["kind"], "unknown_format")

        empty = extract_parameters("")
        self.assertFalse(empty["ok"])
        self.assertEqual(empty["format"], "unknown")

    def test_json_invalid_and_non_finite(self) -> None:
        bad = extract_parameters("{bad", path="config/params.json")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["format"], "json")
        self.assertEqual(bad["error"]["kind"], "json_parse_error")
        self.assertEqual(bad["unresolved"][0]["kind"], "json_parse_error")

        top_list = extract_parameters("[1, 2]", path="config/params.json")
        self.assertFalse(top_list["ok"])
        self.assertEqual(top_list["error"]["kind"], "top_level_not_object")

        nan_text = '{"alpha": NaN}'
        nan_result = extract_parameters(nan_text, path="config/params.json")
        self.assertFalse(nan_result["ok"])
        self.assertEqual(nan_result["error"]["kind"], "json_parse_error")

        non_string = extract_parameters(None, path="config/params.json")
        self.assertFalse(non_string["ok"])
        self.assertEqual(non_string["error"]["kind"], "invalid_text")

    def test_parameter_numeric_tolerance_and_value_types(self) -> None:
        previous = (
            "alpha_level: 0.3\n"
            "beta_value: 1.0\n"
            "gamma_value: 2\n"
            "ratio_value: 5e-1\n"
            'quoted_alpha: "0.3"\n'
            "flag_value: true\n"
            "int_value: 1\n"
        )
        current = (
            "alpha_level: 0.30000000005\n"
            "beta_value: 1.00000001\n"
            "gamma_value: 2.0\n"
            "ratio_value: 0.5\n"
            "quoted_alpha: 0.3\n"
            "flag_value: 1\n"
            "int_value: 1.0\n"
        )
        result = compare_parameters(
            previous, current, path="protocol/params.md"
        )
        self.assertTrue(result["ok"])
        self.assertEqual(
            [change["parameter"] for change in result["changes"]],
            ["beta_value", "quoted_alpha", "flag_value"],
        )
        by_parameter = {change["parameter"]: change for change in result["changes"]}
        self.assertEqual(by_parameter["beta_value"]["before"], 1.0)
        self.assertEqual(by_parameter["beta_value"]["after"], 1.00000001)
        self.assertEqual(by_parameter["quoted_alpha"]["before"], "0.3")
        self.assertEqual(by_parameter["quoted_alpha"]["after"], 0.3)
        self.assertEqual(by_parameter["flag_value"]["before"], True)
        self.assertEqual(by_parameter["flag_value"]["after"], 1)
        self.assertEqual(by_parameter["flag_value"]["before_text"], "true")
        self.assertEqual(by_parameter["flag_value"]["after_text"], "1")

    def test_parameter_caps_and_value_text_clipping(self) -> None:
        long_text = "v" * (MAX_VALUE_TEXT_LENGTH + 100)
        clipped = extract_parameters(
            jdump({"long_value": long_text}), path="config/params.json"
        )
        self.assertTrue(clipped["ok"])
        param = clipped["parameters"][0]
        self.assertEqual(len(param["value_text"]), MAX_VALUE_TEXT_LENGTH)
        self.assertEqual(param["value"], long_text)
        self.assertTrue(
            any(item["kind"] == "value_text_truncated" for item in clipped["notes"])
        )

        many = jdump({f"k{index}": index for index in range(MAX_PARAMETERS + 5)})
        capped = extract_parameters(many, path="config/params.json")
        self.assertEqual(capped["count"], MAX_PARAMETERS)
        self.assertTrue(capped["truncated"])
        self.assertIn(
            "parameters_truncated", [item["kind"] for item in capped["unresolved"]]
        )

    def test_toml_non_finite_and_datetime_are_json_safe(self) -> None:
        text = "when = 1979-05-27T07:32:00Z\nval = nan\ndata = [1.0, 2.5]\n"
        result = extract_parameters(text, path="protocol/config.toml")
        self.assertTrue(result["ok"])
        params = by_key(result)
        self.assertEqual(params["when"]["value"], "1979-05-27T07:32:00+00:00")
        self.assertEqual(params["val"]["value"], "nan")
        self.assertEqual(params["data"]["value"], [1.0, 2.5])
        self.assertTrue(
            any(item["kind"] == "datetime_stringified" for item in result["notes"])
        )
        self.assertTrue(
            any(item["kind"] == "non_finite_number" for item in result["unresolved"])
        )
        json.dumps(result, allow_nan=False)


class MarkdownBulletParameterTests(unittest.TestCase):
    def test_backticked_bullets_are_parameters(self) -> None:
        previous = (
            "# Protocol\n\n"
            "## Parameters\n\n"
            "- `cycle_window`: 4\n"
            "- `holdout_fraction`: 0.20\n"
            "- `descriptor_set`: core\n"
        )
        current = previous.replace("0.20", "0.25")
        result = extract_parameters(previous, path="protocol/plan.md")
        self.assertTrue(result["ok"])
        params = by_key(result)
        self.assertEqual(params["cycle_window"]["value"], 4)
        self.assertEqual(params["holdout_fraction"]["value"], 0.2)
        self.assertEqual(params["descriptor_set"]["value"], "core")
        comparison = compare_parameters(
            previous, current, path="protocol/plan.md"
        )
        self.assertTrue(comparison["ok"])
        self.assertEqual([item["parameter"] for item in comparison["changes"]], ["holdout_fraction"])
        change = comparison["changes"][0]
        self.assertEqual(change["before"], 0.2)
        self.assertEqual(change["after"], 0.25)
        self.assertEqual(change["source"], "protocol_parameter")
        self.assertEqual(change["locator"], "line=6")

    def test_explicit_bullets_only(self) -> None:
        text = (
            "# Notes\n\n"
            "- This is prose: not a parameter.\n"
            "- `alpha`: 0.05\n"
            "- **beta**: 0.10\n"
            "- plain_key: 1\n"  # no code/bold markup: prose-list skip rule
            "- plain words without underscore: 2\n"
        )
        result = extract_parameters(text, path="protocol/notes.md")
        self.assertTrue(result["ok"])
        self.assertEqual(
            sorted(by_key(result)),
            ["alpha", "beta"],
        )


class ParameterComparisonTests(unittest.TestCase):
    def test_compare_parameters_bad_side_reports_formats_and_unresolved(self) -> None:
        good = '{"alpha": 0.05}'
        bad = '{"alpha": "unterminated}'
        result = compare_parameters(
            good,
            bad,
            path="config/params.json",
            previous_round_id="01",
            current_round_id="02",
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["format_before"], "json")
        self.assertEqual(result["format_after"], "json")
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["added_parameters"], [])
        self.assertEqual(result["removed_parameters"], [])
        kinds = {(item["kind"], item["side"]) for item in result["unresolved"]}
        self.assertIn(("json_parse_error", "current"), kinds)

    def test_compare_parameters_metadata_and_removed_added(self) -> None:
        previous = "old_value: 1\nshared_value: 2\n"
        current = "shared_value: 2\nnew_value: 3\n"
        result = compare_parameters(
            previous,
            current,
            path="protocol/analysis_plan.md",
            previous_round_id="03",
            current_round_id="04",
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["path"], "protocol/analysis_plan.md")
        self.assertEqual(result["previous_round_id"], "03")
        self.assertEqual(result["current_round_id"], "04")
        self.assertEqual(result["removed_parameters"], ["old_value"])
        self.assertEqual(result["added_parameters"], ["new_value"])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["count_before"], 2)
        self.assertEqual(result["count_after"], 2)

    def test_compare_parameters_pathlib_and_none_inputs(self) -> None:
        result = compare_parameters(
            "alpha_level: 1\n",
            "alpha_level: 2\n",
            path=Path("protocol/analysis_plan.md"),
            previous_round_id=None,
            current_round_id="02",
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["path"], "protocol/analysis_plan.md")
        self.assertEqual(result["previous_round_id"], "")
        self.assertEqual(result["current_round_id"], "02")
        self.assertEqual(result["changes"][0]["locator"], "line=1")

        broken = compare_parameters(None, None, path="protocol/analysis_plan.md")
        self.assertFalse(broken["ok"])
        self.assertEqual(broken["changes"], [])
        self.assertEqual(
            {item["side"] for item in broken["unresolved"]}, {"previous", "current"}
        )


class ContractTests(unittest.TestCase):
    def test_version_and_constants(self) -> None:
        self.assertEqual(STRUCTURED_RESEARCH_VERSION, "0.1")
        self.assertGreater(MAX_CHANGES, 0)
        self.assertGreater(MAX_PARAMETERS, 0)
        self.assertIn("open", OPEN_QUESTION_STATUSES)

    def test_all_results_are_json_safe(self) -> None:
        claims_previous = jdump(
            {
                "claims": [
                    {"claim_id": "C1", "status": "supported", "statement": "A"},
                    {"claim_id": "C2", "status": "refuted", "statement": "B"},
                ]
            }
        )
        claims_current = jdump(
            {
                "claims": [
                    {"claim_id": "C1", "status": "refuted", "statement": "A2"},
                    {"claim_id": "C3", "status": "open", "statement": "C"},
                ]
            }
        )
        questions_previous = jdump(
            {
                "questions": [
                    {
                        "question_id": "Q1",
                        "status": "open",
                        "notes": ["n1"],
                        "unresolved_notes": ["u1"],
                    },
                    {"question_id": "Q2", "status": "resolved", "notes": []},
                ]
            }
        )
        questions_current = jdump(
            {
                "questions": [
                    {
                        "question_id": "Q1",
                        "status": "pending",
                        "notes": ["n1", {"text": "n2"}],
                    },
                    {"question_id": "Q3", "open": True},
                ]
            }
        )
        parameter_previous = (
            "model:\n  alpha: 0.05\n  features:\n    - a\n    - b\n"
        )
        parameter_current = (
            "model:\n  alpha: 0.1\n  features:\n    - a\n    - c\n"
        )
        results = [
            extract_claims(claims_previous),
            compare_claims(claims_previous, claims_current, path="claims.json"),
            extract_questions(questions_previous),
            compare_questions(questions_previous, questions_current, path="questions.json"),
            extract_parameters(parameter_previous, path="config/settings.yaml"),
            compare_parameters(
                parameter_previous, parameter_current, path="config/settings.yaml"
            ),
            extract_parameters("bad: [", path="config/settings.yaml"),
            extract_parameters(None),
            extract_claims(None),
        ]
        for result in results:
            json.dumps(result, allow_nan=False, ensure_ascii=False)

    def test_results_are_deterministic_and_inputs_unchanged(self) -> None:
        claims_previous = jdump(
            {"claims": [{"claim_id": "C1", "status": "a", "statement": "x"}]}
        )
        claims_current = jdump(
            {"claims": [{"claim_id": "C1", "status": "b", "statement": "y"}]}
        )
        before_previous = claims_previous
        before_current = claims_current
        first = compare_claims(claims_previous, claims_current, path="claims.json")
        second = compare_claims(claims_previous, claims_current, path="claims.json")
        self.assertEqual(first, second)
        self.assertEqual(claims_previous, before_previous)
        self.assertEqual(claims_current, before_current)

        yaml_previous = "alpha: 0.05\nvalue_list:\n  - 1\n  - 2\n"
        yaml_current = "alpha: 0.06\nvalue_list:\n  - 1\n  - 3\n"
        text_before = yaml_previous
        p1 = compare_parameters(yaml_previous, yaml_current, path="config/settings.yaml")
        p2 = compare_parameters(yaml_previous, yaml_current, path="config/settings.yaml")
        self.assertEqual(p1, p2)
        self.assertEqual(yaml_previous, text_before)

        # Returned structures are fresh per call.
        extracted = extract_parameters(yaml_previous, path="config/settings.yaml")
        extracted["parameters"][0]["key"] = "mutated"
        again = extract_parameters(yaml_previous, path="config/settings.yaml")
        self.assertEqual(again["parameters"][0]["key"], "alpha")


if __name__ == "__main__":
    unittest.main()
