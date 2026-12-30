"""Tests for optional thread goal mapping and the auditor handoff contract."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from roundweft.handoff import build_brief
from roundweft.incremental import (
    IncrementalError,
    build_incremental_brief,
    merge_incremental,
)
from roundweft.merge import merge_audit
from roundweft.pack import pack_project
from roundweft.scaffold import build_initial_dataset
from roundweft.schema import validate_dataset
from tests.test_incremental import (
    good_delta,
    make_draft as make_incremental_draft,
    make_project as make_incremental_project,
    sourced_previous_audit,
)
from tests.test_schema import valid_dataset

_UNSET = object()


def goal_records() -> list[dict]:
    return [
        {
            "id": "g1",
            "level": "ultimate",
            "status": "existing",
            "statement": "Improve delayed recall.",
            "success_conditions": ["Delayed recall improves."],
        },
        {
            "id": "g2",
            "level": "stage",
            "status": "pending",
            "statement": None,
            "success_conditions": [],
        },
    ]


def make_goal_research(root: Path) -> Path:
    research = root / "research"
    (research / "notes").mkdir(parents=True)
    (research / "notes" / "round-01.md").write_text(
        "# Round 1\n\nInitial evidence.\n", encoding="utf-8"
    )
    return research


def make_goal_draft() -> dict:
    return build_initial_dataset(
        "demo",
        "Demo",
        envelope_id="env-goals",
        round_sources=[{"id": "01", "paths": ["notes/round-01.md"]}],
        goals=goal_records(),
    )


class ThreadGoalMappingValidationTests(unittest.TestCase):
    def data_with_goal_ids(self, goal_ids, goals=_UNSET) -> dict:
        data = valid_dataset()
        if goals is not _UNSET:
            data["goals"] = goals
        data["threads"][0]["goal_ids"] = goal_ids
        return data

    def test_omitting_goal_ids_keeps_existing_records_valid(self):
        data = valid_dataset()
        self.assertNotIn("goal_ids", data["threads"][0])
        self.assertEqual(validate_dataset(data), [])

    def test_thread_goal_ids_may_cite_declared_goals(self):
        for goal_ids in (["g1"], ["g1", "g2"], ["g2"]):
            with self.subTest(goal_ids=goal_ids):
                self.assertEqual(
                    validate_dataset(self.data_with_goal_ids(goal_ids)), []
                )

    def test_unknown_goal_id_is_rejected(self):
        errors = validate_dataset(self.data_with_goal_ids(["g1", "missing"]))
        self.assertTrue(
            any(
                "threads[0].goal_ids" in error
                and "unknown goal id" in error
                and "missing" in error
                for error in errors
            ),
            errors,
        )

    def test_goal_ids_are_rejected_when_no_goals_are_declared(self):
        data = valid_dataset()
        data["goals"] = []
        self.assertEqual(validate_dataset(data), [])
        data["threads"][0]["goal_ids"] = ["g1"]
        errors = validate_dataset(data)
        self.assertTrue(
            any(
                "threads[0].goal_ids" in error and "unknown goal id" in error
                for error in errors
            ),
            errors,
        )

    def test_duplicate_goal_ids_are_rejected(self):
        errors = validate_dataset(self.data_with_goal_ids(["g1", "g1"]))
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("threads[0].goal_ids", errors[0])
        self.assertIn("duplicate goal id", errors[0])
        self.assertIn("g1", errors[0])

    def test_unknown_and_duplicate_goal_ids_are_both_reported(self):
        errors = validate_dataset(
            self.data_with_goal_ids(["missing", "missing"])
        )
        self.assertTrue(
            any("unknown goal id" in error for error in errors), errors
        )
        self.assertTrue(
            any("duplicate goal id" in error for error in errors), errors
        )

    def test_empty_goal_id_list_is_rejected(self):
        errors = validate_dataset(self.data_with_goal_ids([]))
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(
            "threads[0].goal_ids must be a non-empty list of goal ids", errors[0]
        )

    def test_non_list_goal_ids_are_rejected(self):
        for goal_ids in ("g1", None, 1, {"id": "g1"}, ("g1",)):
            with self.subTest(goal_ids=goal_ids):
                errors = validate_dataset(self.data_with_goal_ids(goal_ids))
                self.assertTrue(
                    any(
                        "threads[0].goal_ids must be a non-empty list of goal ids"
                        in error
                        for error in errors
                    ),
                    errors,
                )

    def test_non_string_or_empty_goal_ids_are_rejected(self):
        for goal_ids in (
            ["g1", 1],
            ["g1", None],
            ["g1", ""],
            ["g1", "   "],
            ["g1", ["g2"]],
            ["g1", {"id": "g2"}],
            [True],
        ):
            with self.subTest(goal_ids=goal_ids):
                errors = validate_dataset(self.data_with_goal_ids(goal_ids))
                self.assertTrue(
                    any(
                        "threads[0].goal_ids must contain only non-empty strings"
                        in error
                        for error in errors
                    ),
                    errors,
                )

    def test_malformed_goals_do_not_crash_goal_mapping_validation(self):
        data = valid_dataset()
        data["goals"] = "g1"
        data["threads"][0]["goal_ids"] = ["g1"]
        errors = validate_dataset(data)
        self.assertIn("goals must be a list", errors)
        self.assertTrue(
            any("unknown goal id" in error for error in errors), errors
        )

    def test_goal_id_error_points_at_the_offending_thread(self):
        data = valid_dataset()
        data["threads"].append(
            {"id": "T2", "name": "Other", "goal_ids": ["nope"]}
        )
        errors = validate_dataset(data)
        self.assertTrue(
            any(
                "threads[1].goal_ids" in error and "nope" in error
                for error in errors
            ),
            errors,
        )


class HandoffGoalMappingPromptTests(unittest.TestCase):
    def test_full_task_describes_optional_goal_mapping_and_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_goal_research(root), snapshot)
            packet = root / "packet"
            request = build_brief(make_goal_draft(), snapshot, packet)

            self.assertEqual(
                request["output"]["must_match"]["goals"], goal_records()
            )
            task = (packet / "TASK.md").read_text(encoding="utf-8")
            flat_task = " ".join(task.split())
            for needle in (
                "goal_ids",
                "`{id, name}`",
                "Goals are researcher-owned",
                "must be preserved unchanged",
                "never invent a goal id",
                "Omit it when the association is unclear",
                "monitoring association, not a research recommendation",
                "must match the base",
            ):
                self.assertIn(needle, flat_task)
            self.assertIn("optional `goal_ids`", flat_task)
            self.assertNotIn("must include `goal_ids`", flat_task)

    def test_incremental_task_still_keeps_goals_operator_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_incremental_project(root), snapshot)
            previous = sourced_previous_audit()
            draft = make_incremental_draft(previous=previous)
            packet = root / "packet"
            build_incremental_brief(previous, draft, ["03", "04"], snapshot, packet)

            task = (packet / "TASK.md").read_text(encoding="utf-8")
            self.assertIn("goals are preserved by the operator", task)
            self.assertIn("Do not emit `calibrations`", task)


class GoalMappingMergeCompatibilityTests(unittest.TestCase):
    def test_full_merge_keeps_goal_ids_on_threads_defined_by_the_auditor(self):
        base = build_initial_dataset(
            "demo",
            "Demo",
            envelope_id="env-a",
            round_ids=["01", "02"],
            goals=goal_records(),
        )
        incoming = valid_dataset()
        incoming["goals"] = copy.deepcopy(goal_records())
        incoming["threads"][0]["goal_ids"] = ["g1"]

        merged = merge_audit(base, incoming)

        self.assertEqual(merged["threads"][0]["goal_ids"], ["g1"])
        self.assertEqual(validate_dataset(merged), [])

    def test_full_merge_preserves_goal_ids_on_base_threads(self):
        base = build_initial_dataset(
            "demo",
            "Demo",
            envelope_id="env-a",
            round_ids=["01", "02"],
            goals=goal_records(),
        )
        base["threads"] = [{"id": "T1", "name": "Main", "goal_ids": ["g2"]}]
        incoming = valid_dataset()
        incoming["goals"] = copy.deepcopy(goal_records())

        merged = merge_audit(base, incoming)

        self.assertEqual(
            merged["threads"],
            [{"id": "T1", "name": "Main", "goal_ids": ["g2"]}],
        )
        self.assertEqual(validate_dataset(merged), [])

    def test_incremental_new_thread_may_carry_goal_ids(self):
        previous = sourced_previous_audit()
        draft = make_incremental_draft(previous=previous)
        delta = good_delta()
        delta["threads"] = [
            {"id": "T2", "name": "Extension", "goal_ids": ["g1"]}
        ]

        merged = merge_incremental(previous, delta, draft)

        self.assertEqual(
            merged["threads"][-1],
            {"id": "T2", "name": "Extension", "goal_ids": ["g1"]},
        )
        self.assertEqual(validate_dataset(merged), [])

    def test_incremental_new_thread_rejects_unknown_goal_ids(self):
        previous = sourced_previous_audit()
        draft = make_incremental_draft(previous=previous)
        delta = good_delta()
        delta["threads"] = [
            {"id": "T2", "name": "Extension", "goal_ids": ["missing"]}
        ]

        with self.assertRaises(IncrementalError) as caught:
            merge_incremental(previous, delta, draft)

        self.assertIn("unknown goal id", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
