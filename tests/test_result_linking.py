"""Tests for cross-file related-result-change candidates.

All changes are synthetic in-memory ``round_history``-shaped numeric
``table_changes`` entries; no files or model calls are involved.
"""

import copy
import json
import re
import unittest

from roundweft.result_linking import (
    LINKING_NOTE,
    LINKING_NOTE_ZH,
    LINKING_VERSION,
    NUMERIC_TOLERANCE,
    group_related_result_changes,
)

GROUP_ID_RE = re.compile(r"^rl-[0-9a-f]{16}$")
SKIPPED_REASONS = {
    "non_mapping",
    "missing_round_id",
    "invalid_previous_round_id",
    "missing_path",
    "missing_field",
    "invalid_numeric",
}
SOURCE_KEYS = {
    "path",
    "row_key",
    "field",
    "before",
    "after",
    "before_text",
    "after_text",
    "round_id",
    "previous_round_id",
    "matching",
    "key_columns",
    "locator",
    "before_locator",
}


def change(
    path="results/a.csv",
    *,
    row_key="term=post",
    field="coefficient",
    before=0.25,
    after=0.5,
    round_id="02",
    previous_round_id="01",
    locator="row=2",
    before_locator="row=2",
    before_text=None,
    after_text=None,
    **extra,
):
    """Build one numeric table change shaped like round_history output."""
    item = {
        "path": path,
        "row_key": row_key,
        "field": field,
        "before": before,
        "after": after,
        "locator": locator,
        "before_locator": before_locator,
        "matching": "key",
        "key_columns": ["term"],
        "round_id": round_id,
        "previous_round_id": previous_round_id,
    }
    if before_text is not None:
        item["before_text"] = before_text
    if after_text is not None:
        item["after_text"] = after_text
    item.update(extra)
    return item


def add_group(entries, *, field, before, after, paths, round_id="02", previous_round_id="01"):
    """Append one same-value group (one entry per path) to ``entries``."""
    for path in paths:
        entries.append(
            change(
                path=path,
                field=field,
                before=before,
                after=after,
                round_id=round_id,
                previous_round_id=previous_round_id,
            )
        )


class ResultLinkingGroupingTests(unittest.TestCase):
    def test_two_files_same_metric_same_values_form_group(self) -> None:
        entries = [
            change(
                path="results/b.csv",
                before_text="0.25",
                after_text="0.50",
                locator="row=3",
                before_locator="row=2",
            ),
            change(
                path="results/a.csv",
                before_text="0.25",
                after_text="0.50",
                locator="row=2",
                before_locator="row=2",
            ),
        ]
        result = group_related_result_changes(entries)

        self.assertEqual(result["version"], LINKING_VERSION)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertRegex(group["group_id"], GROUP_ID_RE)
        self.assertEqual(group["round_id"], "02")
        self.assertEqual(group["previous_round_id"], "01")
        self.assertEqual(group["field"], "coefficient")
        self.assertEqual(group["before"], 0.25)
        self.assertEqual(group["after"], 0.5)
        self.assertEqual(group["before_text"], "0.25")
        self.assertEqual(group["after_text"], "0.50")
        self.assertEqual(group["direction"], "increased")
        self.assertEqual(group["paths"], ["results/a.csv", "results/b.csv"])
        self.assertEqual(group["path_count"], 2)
        self.assertEqual(group["source_count"], 2)
        self.assertEqual(
            [source["path"] for source in group["sources"]],
            ["results/a.csv", "results/b.csv"],
        )
        self.assertTrue(group["candidate"])
        self.assertEqual(
            group["basis"], ["same_metric", "same_before_after"]
        )
        self.assertFalse(group["long_format"])
        self.assertEqual(group["note"], LINKING_NOTE)
        self.assertIn(LINKING_NOTE_ZH, group["note"])
        self.assertIn("可能是独立实验", group["note"])
        self.assertIn("仅作关联展示候选", group["note"])
        self.assertIn("未确认同源", group["note"])
        self.assertFalse(group["sources_truncated"])
        self.assertEqual(group["sources_omitted"], 0)
        for source in group["sources"]:
            self.assertTrue(SOURCE_KEYS.issubset(source))
            self.assertEqual(source["round_id"], "02")
            self.assertEqual(source["previous_round_id"], "01")
            self.assertEqual(source["field"], "coefficient")
            self.assertEqual(source["before"], 0.25)
            self.assertEqual(source["after"], 0.5)

        meta = result["meta"]
        self.assertEqual(meta["input_count"], 2)
        self.assertEqual(meta["eligible_source_count"], 2)
        self.assertEqual(meta["grouped_source_count"], 2)
        self.assertEqual(meta["ungrouped_source_count"], 0)
        self.assertEqual(meta["skipped_count"], 0)
        self.assertEqual(meta["multi_path_groups"], 1)
        self.assertEqual(meta["single_path_groups_ignored"], 0)
        self.assertEqual(meta["groups_before_cap"], 1)
        self.assertEqual(meta["groups_kept"], 1)
        self.assertEqual(meta["groups_omitted"], 0)
        self.assertFalse(meta["groups_truncated"])
        self.assertEqual(meta["sources_emitted"], 2)
        self.assertEqual(meta["sources_omitted"], 0)
        self.assertFalse(meta["sources_truncated"])
        self.assertFalse(meta["truncated"])
        self.assertEqual(meta["tolerance"], NUMERIC_TOLERANCE)
        self.assertEqual(meta["min_paths"], 2)
        self.assertTrue(meta["round_scoped"])
        self.assertTrue(result["limitations"])
        self.assertTrue(all(isinstance(line, str) and line for line in result["limitations"]))

    def test_three_files_keep_all_sources_and_paths(self) -> None:
        entries = [change(path=path) for path in ("c.csv", "a.csv", "b.csv")]
        result = group_related_result_changes(entries)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["paths"], ["a.csv", "b.csv", "c.csv"])
        self.assertEqual(group["path_count"], 3)
        self.assertEqual(group["source_count"], 3)
        self.assertEqual(len(group["sources"]), 3)
        self.assertEqual(
            [source["path"] for source in group["sources"]],
            ["a.csv", "b.csv", "c.csv"],
        )
        self.assertEqual(result["meta"]["grouped_source_count"], 3)
        self.assertEqual(result["meta"]["sources_emitted"], 3)

    def test_same_file_rows_alone_do_not_form_group(self) -> None:
        entries = [
            change(
                path="results/a.csv",
                row_key="statistic=mean",
                field="value",
                locator="row=2",
            ),
            change(
                path="results/a.csv",
                row_key="statistic=median",
                field="value",
                locator="row=3",
            ),
        ]
        result = group_related_result_changes(entries)
        self.assertEqual(result["groups"], [])
        meta = result["meta"]
        self.assertEqual(meta["eligible_source_count"], 2)
        self.assertEqual(meta["grouped_source_count"], 0)
        self.assertEqual(meta["ungrouped_source_count"], 2)
        self.assertEqual(meta["clusters_before_path_filter"], 1)
        self.assertEqual(meta["multi_path_groups"], 0)
        self.assertEqual(meta["single_path_groups_ignored"], 1)
        self.assertEqual(meta["single_path_sources_ignored"], 2)
        self.assertEqual(meta["groups_before_cap"], 0)
        self.assertEqual(meta["long_format_groups"], 0)

    def test_same_file_rows_join_group_with_another_path(self) -> None:
        entries = [
            change(
                path="results/a.csv",
                row_key="statistic=mean",
                field="value",
                locator="row=2",
            ),
            change(
                path="results/a.csv",
                row_key="statistic=median",
                field="value",
                locator="row=3",
            ),
            change(
                path="results/b.csv",
                row_key="statistic=mean",
                field="value",
                locator="row=2",
            ),
        ]
        result = group_related_result_changes(entries)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["paths"], ["results/a.csv", "results/b.csv"])
        self.assertEqual(group["path_count"], 2)
        self.assertEqual(group["source_count"], 3)
        self.assertEqual(len(group["sources"]), 3)
        self.assertEqual(
            [(source["path"], source["locator"]) for source in group["sources"]],
            [
                ("results/a.csv", "row=2"),
                ("results/a.csv", "row=3"),
                ("results/b.csv", "row=2"),
            ],
        )
        self.assertTrue(group["long_format"])
        self.assertIn("long-format", group["note"])

    def test_different_fields_or_values_do_not_group(self) -> None:
        different_field = [
            change(path="results/a.csv", field="coefficient"),
            change(path="results/b.csv", field="std_error"),
        ]
        result = group_related_result_changes(different_field)
        self.assertEqual(result["groups"], [])
        self.assertEqual(result["meta"]["single_path_groups_ignored"], 2)

        different_after = [
            change(path="results/a.csv", after=0.5),
            change(path="results/b.csv", after=0.5001),
        ]
        self.assertEqual(group_related_result_changes(different_after)["groups"], [])

        different_before = [
            change(path="results/a.csv", before=0.25),
            change(path="results/b.csv", before=0.2501),
        ]
        self.assertEqual(group_related_result_changes(different_before)["groups"], [])

    def test_values_within_tolerance_group_and_anchor_is_deterministic(self) -> None:
        entries = [
            change(
                path="results/a.csv",
                before=1.0,
                after=2.0,
                before_text="1.00",
                after_text="2.00",
            ),
            # Exactly 1e-9 away: stored binary difference is slightly above
            # 1e-9, so this checks boundary handling.
            change(
                path="results/b.csv",
                before=1.0 + 1e-9,
                after=2.0 - 1e-9,
                before_text="1.000000001",
                after_text="1.999999999",
            ),
            change(
                path="results/c.csv",
                before=1.0 + 5e-9,
                after=2.0,
                before_text="1.000000005",
                after_text="2.00",
            ),
            change(
                path="results/d.csv",
                before=1.0 + 5e-9,
                after=2.0,
                before_text="1.000000005",
                after_text="2.00",
            ),
        ]
        result = group_related_result_changes(entries)
        self.assertEqual(len(result["groups"]), 2)
        first, second = result["groups"]
        self.assertEqual(first["paths"], ["results/a.csv", "results/b.csv"])
        self.assertEqual(first["before"], 1.0)
        self.assertEqual(first["after"], 2.0)
        self.assertEqual(first["before_text"], "1.00")
        self.assertEqual(first["after_text"], "2.00")
        self.assertEqual(first["path_count"], 2)
        self.assertEqual(first["source_count"], 2)
        self.assertEqual(second["paths"], ["results/c.csv", "results/d.csv"])
        self.assertEqual(second["before"], 1.0 + 5e-9)
        self.assertEqual(second["after"], 2.0)
        self.assertNotEqual(first["group_id"], second["group_id"])

        b_source = [
            source for source in first["sources"] if source["path"] == "results/b.csv"
        ][0]
        self.assertEqual(b_source["before"], 1.0 + 1e-9)
        self.assertEqual(b_source["after"], 2.0 - 1e-9)
        self.assertEqual(b_source["before_text"], "1.000000001")
        self.assertEqual(b_source["after_text"], "1.999999999")

        # Reordering input must not change the anchor or the clusters.
        self.assertEqual(group_related_result_changes(list(reversed(entries))), result)

    def test_different_rounds_or_previous_rounds_do_not_group(self) -> None:
        per_round_single = [
            change(path="results/a.csv", round_id="02", previous_round_id="01"),
            change(path="results/b.csv", round_id="03", previous_round_id="02"),
        ]
        result = group_related_result_changes(per_round_single)
        self.assertEqual(result["groups"], [])
        self.assertEqual(result["meta"]["single_path_groups_ignored"], 2)

        per_round_pairs = [
            change(path="results/a.csv", round_id="02", previous_round_id="01"),
            change(path="results/b.csv", round_id="03", previous_round_id="02"),
            change(path="results/a.csv", round_id="03", previous_round_id="02"),
            change(path="results/b.csv", round_id="02", previous_round_id="01"),
        ]
        result = group_related_result_changes(per_round_pairs)
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual(
            [group["round_id"] for group in result["groups"]], ["02", "03"]
        )
        self.assertEqual(
            [group["previous_round_id"] for group in result["groups"]], ["01", "02"]
        )
        self.assertNotEqual(
            result["groups"][0]["group_id"], result["groups"][1]["group_id"]
        )
        for group in result["groups"]:
            self.assertEqual(group["paths"], ["results/a.csv", "results/b.csv"])
            self.assertEqual(group["source_count"], 2)
        self.assertEqual(result["meta"]["multi_path_groups"], 2)
        self.assertEqual(result["meta"]["grouped_source_count"], 4)

        different_previous = [
            change(path="results/a.csv", round_id="03", previous_round_id="01"),
            change(path="results/b.csv", round_id="03", previous_round_id="02"),
        ]
        result = group_related_result_changes(different_previous)
        self.assertEqual(result["groups"], [])
        self.assertEqual(result["meta"]["single_path_groups_ignored"], 2)

        previous_pairs = [
            change(path="results/a.csv", round_id="03", previous_round_id="01"),
            change(path="results/b.csv", round_id="03", previous_round_id="01"),
            change(path="results/a.csv", round_id="03", previous_round_id="02"),
            change(path="results/b.csv", round_id="03", previous_round_id="02"),
        ]
        result = group_related_result_changes(previous_pairs)
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual(
            [group["previous_round_id"] for group in result["groups"]], ["01", "02"]
        )
        self.assertNotEqual(
            result["groups"][0]["group_id"], result["groups"][1]["group_id"]
        )

    def test_missing_previous_round_is_allowed_and_round_ids_normalized(self) -> None:
        entries = [
            change(path="results/a.csv", round_id=5, previous_round_id=None),
            change(path="results/b.csv", round_id=" 5 ", previous_round_id=""),
        ]
        result = group_related_result_changes(entries)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["round_id"], "5")
        self.assertIsNone(group["previous_round_id"])
        self.assertEqual(
            {source["round_id"] for source in group["sources"]}, {"5"}
        )
        self.assertEqual(
            {source["previous_round_id"] for source in group["sources"]}, {None}
        )

    def test_independent_experiments_keep_sources_and_are_only_candidates(
        self,
    ) -> None:
        entries = [
            change(
                path="experiments/sim_a/results.csv",
                row_key="term=treated",
                field="estimate",
                before=0.1,
                after=0.2,
                before_text="0.100",
                after_text="0.200",
                locator="row=4",
                before_locator="row=4",
            ),
            change(
                path="experiments/sim_b/results.csv",
                row_key="term=treated",
                field="estimate",
                before=0.1,
                after=0.2,
                before_text="0.100",
                after_text="0.200",
                locator="row=7",
                before_locator="row=7",
            ),
        ]
        result = group_related_result_changes(entries)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertIs(group["candidate"], True)
        self.assertIn("独立实验", group["note"])
        self.assertIn("未确认同源", group["note"])
        self.assertEqual(group["source_count"], 2)
        self.assertEqual(len(group["sources"]), 2)
        self.assertEqual(
            [source["locator"] for source in group["sources"]], ["row=4", "row=7"]
        )
        self.assertEqual(
            {source["row_key"] for source in group["sources"]}, {"term=treated"}
        )
        self.assertEqual(
            (
                group["sources"][0]["path"],
                group["sources"][1]["path"],
            ),
            (
                "experiments/sim_a/results.csv",
                "experiments/sim_b/results.csv",
            ),
        )
        self.assertNotIn("confirmed_same_source", group)
        self.assertIn("未确认同源", " ".join(result["limitations"]))


class ResultLinkingValidationTests(unittest.TestCase):
    def test_missing_none_non_numeric_and_bool_values_are_ignored(self) -> None:
        missing_before = change(path="bad/h.csv")
        del missing_before["before"]
        entries = [
            change(path="bad/a.csv", before=None),
            change(path="bad/b.csv", after=None),
            change(path="bad/c.csv", before="0.25"),
            change(path="bad/d.csv", before=True),
            change(path="bad/e.csv", after=float("nan")),
            change(path="bad/f.csv", after=float("inf")),
            change(path="bad/g.csv", before=-float("inf")),
            missing_before,
            change(path="good/a.csv", before=0.25, after=0.5),
            change(path="good/b.csv", before=0.25, after=0.5),
        ]
        result = group_related_result_changes(entries)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["paths"], ["good/a.csv", "good/b.csv"])
        self.assertEqual(group["source_count"], 2)
        meta = result["meta"]
        self.assertEqual(meta["input_count"], 10)
        self.assertEqual(meta["eligible_source_count"], 2)
        self.assertEqual(meta["skipped_count"], 8)
        self.assertEqual(meta["skipped"]["invalid_numeric"], 8)
        for reason in SKIPPED_REASONS:
            self.assertIn(reason, meta["skipped"])
            if reason != "invalid_numeric":
                self.assertEqual(meta["skipped"][reason], 0)
        self.assertTrue(any("8 条输入未参与分组" in line for line in result["limitations"]))

    def test_non_mapping_and_missing_scope_or_fields_are_skipped(self) -> None:
        no_round = change(path="bad/no_round.csv")
        del no_round["round_id"]
        no_path = change()
        del no_path["path"]
        no_field = change()
        del no_field["field"]
        entries = [
            None,
            "text",
            ["nested"],
            42,
            {"path": "bad/no_round.csv"},
            no_round,
            change(path="bad/blank_round.csv", round_id="   "),
            change(path="bad/bool_round.csv", round_id=True),
            change(path="bad/bad_prev.csv", previous_round_id=["01"]),
            no_path,
            change(path="   "),
            change(path=123),
            no_field,
            change(field=["coefficient"]),
        ]
        result = group_related_result_changes(entries)
        self.assertEqual(result["groups"], [])
        meta = result["meta"]
        self.assertEqual(meta["input_count"], 14)
        self.assertEqual(meta["eligible_source_count"], 0)
        self.assertEqual(meta["skipped_count"], 14)
        self.assertEqual(meta["skipped"]["non_mapping"], 4)
        self.assertEqual(meta["skipped"]["missing_round_id"], 4)
        self.assertEqual(meta["skipped"]["invalid_previous_round_id"], 1)
        self.assertEqual(meta["skipped"]["missing_path"], 3)
        self.assertEqual(meta["skipped"]["missing_field"], 2)
        self.assertEqual(meta["skipped"]["invalid_numeric"], 0)
        self.assertEqual(meta["groups_before_cap"], 0)

    def test_missing_round_id_entries_are_skipped_not_grouped(self) -> None:
        first = change(path="results/a.csv")
        second = change(path="results/b.csv")
        del first["round_id"]
        del second["round_id"]
        result = group_related_result_changes([first, second])
        self.assertEqual(result["groups"], [])
        self.assertEqual(result["meta"]["eligible_source_count"], 0)
        self.assertEqual(result["meta"]["skipped"]["missing_round_id"], 2)
        self.assertEqual(result["meta"]["multi_path_groups"], 0)

    def test_empty_and_none_inputs(self) -> None:
        for value in ([], (), None, "not-a-list", 42):
            result = group_related_result_changes(value)
            self.assertEqual(result["version"], LINKING_VERSION)
            self.assertEqual(result["groups"], [])
            self.assertEqual(result["meta"]["input_count"], 0)
            self.assertEqual(result["meta"]["groups_before_cap"], 0)
            self.assertEqual(result["meta"]["skipped_count"], 0)
            self.assertEqual(set(result["meta"]["skipped"]), SKIPPED_REASONS)
            self.assertTrue(result["limitations"])
            json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_single_mapping_and_generator_inputs(self) -> None:
        single = group_related_result_changes(change(path="results/a.csv"))
        self.assertEqual(single["meta"]["input_count"], 1)
        self.assertEqual(single["meta"]["eligible_source_count"], 1)
        self.assertEqual(single["groups"], [])
        self.assertEqual(single["meta"]["single_path_groups_ignored"], 1)

        generator = (
            entry
            for entry in [
                change(path="results/a.csv"),
                change(path="results/b.csv"),
            ]
        )
        result = group_related_result_changes(generator)
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(result["groups"][0]["source_count"], 2)

    def test_invalid_caps_raise_value_error(self) -> None:
        entries = [change(path="results/a.csv"), change(path="results/b.csv")]
        for bad in (-1, 1.5, "2", True, None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    group_related_result_changes(entries, max_groups=bad)
                with self.assertRaises(ValueError):
                    group_related_result_changes(entries, max_sources=bad)
        self.assertEqual(
            group_related_result_changes(entries, max_groups=0)["groups"], []
        )
        self.assertEqual(
            group_related_result_changes(entries, max_sources=0)["groups"][0]["sources"],
            [],
        )


class ResultLinkingPreservationTests(unittest.TestCase):
    def test_duplicate_sources_are_preserved(self) -> None:
        first = change(
            path="results/a.csv", before_text="0.25", after_text="0.50"
        )
        second = change(
            path="results/b.csv", before_text="0.25", after_text="0.50"
        )
        entries = [first, copy.deepcopy(first), second]
        result = group_related_result_changes(entries)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["source_count"], 3)
        self.assertEqual(len(group["sources"]), 3)
        self.assertEqual(
            [source["path"] for source in group["sources"]],
            ["results/a.csv", "results/a.csv", "results/b.csv"],
        )
        self.assertEqual(group["paths"], ["results/a.csv", "results/b.csv"])
        self.assertEqual(group["path_count"], 2)
        self.assertEqual(result["meta"]["grouped_source_count"], 3)
        self.assertEqual(result["meta"]["eligible_source_count"], 3)

        solo = [first, copy.deepcopy(first)]
        solo_result = group_related_result_changes(solo)
        self.assertEqual(solo_result["groups"], [])
        self.assertEqual(solo_result["meta"]["single_path_groups_ignored"], 1)
        self.assertEqual(solo_result["meta"]["single_path_sources_ignored"], 2)

    def test_input_is_not_mutated_and_output_is_a_copy(self) -> None:
        entries = [
            change(
                path="results/a.csv",
                before_text="0.25",
                after_text="0.50",
                key_columns=["term"],
                extra={"note": "keep", "nested": {"x": [1, 2]}},
            ),
            change(
                path="results/b.csv",
                before_text="0.25",
                after_text="0.50",
                key_columns=["term"],
            ),
        ]
        snapshot = copy.deepcopy(entries)
        result = group_related_result_changes(entries, max_sources=1)
        self.assertEqual(entries, snapshot)

        emitted = result["groups"][0]["sources"][0]
        emitted["key_columns"].append("mutated")
        emitted["extra"]["nested"]["x"].append(3)
        emitted["path"] = "changed.csv"
        self.assertEqual(entries, snapshot)
        self.assertEqual(entries[0]["key_columns"], ["term"])
        self.assertEqual(entries[0]["extra"]["nested"]["x"], [1, 2])

    def test_output_is_json_safe(self) -> None:
        entries = [
            change(
                path="results/a.csv",
                before_text="0.25",
                after_text="0.50",
                weird_tuple=(1, "x"),
                weird_set={"b", "a"},
                nan_extra=float("nan"),
                inf_extra=float("inf"),
            ),
            change(
                path="results/b.csv",
                before_text="0.25",
                after_text="0.50",
            ),
            None,
            change(path="results/c.csv", before=float("nan")),
        ]
        result = group_related_result_changes(entries, max_groups=5, max_sources=5)
        encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
        # ``allow_nan=False`` already proves there are no NaN/Infinity literals;
        # the limitations text itself may legitimately mention "NaN/Inf".
        self.assertNotIn(": NaN", encoded)
        self.assertNotIn(": Infinity", encoded)
        self.assertEqual(json.loads(encoded), result)

        source_a = [
            source
            for source in result["groups"][0]["sources"]
            if source["path"] == "results/a.csv"
        ][0]
        self.assertEqual(source_a["weird_tuple"], [1, "x"])
        self.assertEqual(source_a["weird_set"], ["a", "b"])
        self.assertIsNone(source_a["nan_extra"])
        self.assertIsNone(source_a["inf_extra"])
        self.assertEqual(result["meta"]["skipped"]["non_mapping"], 1)
        self.assertEqual(result["meta"]["skipped"]["invalid_numeric"], 1)

    def test_row_order_sources_and_extra_fields_are_preserved(self) -> None:
        entries = [
            change(
                path="results/z.csv",
                row_key="",
                field="score",
                before=0.1,
                after=0.2,
                locator="row=5",
                before_locator="row=4",
                matching="row_order",
                key_columns=[],
                before_text="0.10",
                after_text="0.20",
                custom="z-value",
            ),
            change(
                path="results/a.csv",
                row_key="",
                field="score",
                before=0.1,
                after=0.2,
                locator="row=7",
                before_locator="row=6",
                matching="row_order",
                key_columns=[],
                before_text="0.10",
                after_text="0.20",
                custom="a-value",
            ),
        ]
        result = group_related_result_changes(entries)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["before_text"], "0.10")
        self.assertEqual(group["after_text"], "0.20")
        self.assertEqual(
            [source["path"] for source in group["sources"]],
            ["results/a.csv", "results/z.csv"],
        )
        for source in group["sources"]:
            self.assertEqual(source["matching"], "row_order")
            self.assertEqual(source["key_columns"], [])
            self.assertEqual(source["row_key"], "")
        self.assertEqual(group["sources"][0]["locator"], "row=7")
        self.assertEqual(group["sources"][0]["before_locator"], "row=6")
        self.assertEqual(group["sources"][0]["custom"], "a-value")
        self.assertEqual(group["sources"][1]["locator"], "row=5")
        self.assertEqual(group["sources"][1]["custom"], "z-value")

    def test_source_texts_come_from_anchor_and_fallback_formats_numbers(self) -> None:
        fallback_result = group_related_result_changes(
            [
                change(
                    path="results/a.csv",
                    before=1.234567890123,
                    after=2.5,
                ),
                change(
                    path="results/b.csv",
                    before=1.234567890123,
                    after=2.5,
                    before_text="1.2346",
                    after_text="2.50",
                ),
            ]
        )
        fallback_group = fallback_result["groups"][0]
        self.assertEqual(fallback_group["before_text"], "1.23456789012")
        self.assertEqual(fallback_group["after_text"], "2.5")
        self.assertEqual(fallback_group["sources"][0]["before_text"], "1.23456789012")
        self.assertEqual(fallback_group["sources"][1]["before_text"], "1.2346")
        self.assertEqual(fallback_group["sources"][1]["after_text"], "2.50")

        anchor_result = group_related_result_changes(
            [
                change(
                    path="results/a.csv",
                    before=1.234,
                    after=2.5,
                    before_text="1.23",
                    after_text="2.50",
                ),
                change(
                    path="results/b.csv",
                    before=1.234,
                    after=2.5,
                    before_text="1.24",
                    after_text="2.60",
                ),
            ]
        )
        anchor_group = anchor_result["groups"][0]
        self.assertEqual(anchor_group["before_text"], "1.23")
        self.assertEqual(anchor_group["after_text"], "2.50")
        self.assertEqual(anchor_group["sources"][1]["before_text"], "1.24")
        self.assertEqual(anchor_group["sources"][1]["after_text"], "2.60")

    def test_source_ordering_uses_path_and_numeric_locators(self) -> None:
        entries = [
            change(
                path="results/a.csv",
                row_key="statistic=mean",
                field="score",
                before=0.1,
                after=0.2,
                locator="row=10",
                before_locator="row=9",
            ),
            change(
                path="results/a.csv",
                row_key="statistic=mean",
                field="score",
                before=0.1,
                after=0.2,
                locator="row=2",
                before_locator="row=1",
            ),
            change(
                path="results/b.csv",
                row_key="statistic=mean",
                field="score",
                before=0.1,
                after=0.2,
                locator="row=1",
                before_locator="row=1",
            ),
        ]
        result = group_related_result_changes(entries)
        group = result["groups"][0]
        self.assertEqual(group["path_count"], 2)
        self.assertEqual(group["source_count"], 3)
        self.assertEqual(
            [(source["path"], source["locator"]) for source in group["sources"]],
            [
                ("results/a.csv", "row=2"),
                ("results/a.csv", "row=10"),
                ("results/b.csv", "row=1"),
            ],
        )


class ResultLinkingOrderingAndCapsTests(unittest.TestCase):
    def test_group_ordering_is_deterministic(self) -> None:
        entries = []
        add_group(
            entries,
            field="alpha",
            before=0.0,
            after=1.0,
            paths=["s/a.csv", "s/b.csv", "s/c.csv"],
        )
        add_group(
            entries,
            field="alpha",
            before=-1.0,
            after=2.0,
            paths=["e/a.csv", "e/b.csv"],
        )
        add_group(
            entries,
            field="alpha",
            before=0.0,
            after=1.0,
            paths=["u/a.csv", "u/b.csv"],
            round_id="03",
            previous_round_id="02",
        )
        add_group(
            entries,
            field="alpha",
            before=0.0,
            after=1.0,
            paths=["u/a.csv", "u/b.csv"],
            round_id="05",
            previous_round_id="04",
        )
        add_group(
            entries,
            field="alpha",
            before=0.0,
            after=1.0,
            paths=["v/a.csv", "v/b.csv"],
            round_id="04",
            previous_round_id="03",
        )
        add_group(
            entries,
            field="alpha",
            before=0.0,
            after=2.0,
            paths=["c/a.csv", "c/b.csv"],
        )
        add_group(
            entries,
            field="beta",
            before=0.0,
            after=0.5,
            paths=["d/a.csv", "d/b.csv"],
        )
        result = group_related_result_changes(entries)
        self.assertEqual(
            [
                (
                    group["field"],
                    group["before"],
                    group["after"],
                    group["paths"],
                    group["round_id"],
                )
                for group in result["groups"]
            ],
            [
                (
                    "alpha",
                    0.0,
                    1.0,
                    ["s/a.csv", "s/b.csv", "s/c.csv"],
                    "02",
                ),
                ("alpha", -1.0, 2.0, ["e/a.csv", "e/b.csv"], "02"),
                ("alpha", 0.0, 1.0, ["u/a.csv", "u/b.csv"], "03"),
                ("alpha", 0.0, 1.0, ["u/a.csv", "u/b.csv"], "05"),
                ("alpha", 0.0, 1.0, ["v/a.csv", "v/b.csv"], "04"),
                ("alpha", 0.0, 2.0, ["c/a.csv", "c/b.csv"], "02"),
                ("beta", 0.0, 0.5, ["d/a.csv", "d/b.csv"], "02"),
            ],
        )
        self.assertEqual(
            [group["path_count"] for group in result["groups"]],
            [3, 2, 2, 2, 2, 2, 2],
        )
        self.assertEqual(
            group_related_result_changes(list(reversed(entries))), result
        )

    def test_group_id_stable_across_order_caps_and_paths(self) -> None:
        base_entries = [
            change(
                path="results/a.csv",
                before=0.25,
                after=0.5,
                before_text="0.25",
                after_text="0.50",
            ),
            change(
                path="results/b.csv",
                before=0.25,
                after=0.5,
                before_text="0.25",
                after_text="0.50",
            ),
            change(
                path="results/c.csv",
                field="std_error",
                before=0.1,
                after=0.2,
            ),
            change(
                path="results/d.csv",
                field="std_error",
                before=0.1,
                after=0.2,
            ),
        ]
        result = group_related_result_changes(base_entries)
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual(group_related_result_changes(base_entries), result)
        self.assertEqual(
            group_related_result_changes(list(reversed(base_entries))), result
        )
        group_id = result["groups"][0]["group_id"]
        self.assertRegex(group_id, GROUP_ID_RE)

        with_third_path = base_entries + [
            change(
                path="results/z.csv",
                before=0.25,
                after=0.5,
                before_text="0.25",
                after_text="0.50",
            )
        ]
        coefficient_group = [
            group
            for group in group_related_result_changes(with_third_path)["groups"]
            if group["field"] == "coefficient"
        ][0]
        self.assertEqual(coefficient_group["group_id"], group_id)
        self.assertEqual(coefficient_group["path_count"], 3)

        capped = group_related_result_changes(base_entries, max_sources=1)
        self.assertEqual(capped["groups"][0]["group_id"], group_id)
        self.assertTrue(capped["groups"][0]["sources_truncated"])

        other_paths = [
            change(path="results/x.csv", before=0.25, after=0.5),
            change(path="results/y.csv", before=0.25, after=0.5),
        ]
        other_group = group_related_result_changes(other_paths)["groups"][0]
        self.assertEqual(other_group["group_id"], group_id)

        for variant in (
            [
                change(path="results/a.csv", round_id="03", before=0.25, after=0.5),
                change(path="results/b.csv", round_id="03", before=0.25, after=0.5),
            ],
            [
                change(path="results/a.csv", field="other", before=0.25, after=0.5),
                change(path="results/b.csv", field="other", before=0.25, after=0.5),
            ],
            [
                change(path="results/a.csv", before=0.26, after=0.5),
                change(path="results/b.csv", before=0.26, after=0.5),
            ],
            [
                change(path="results/a.csv", before=0.25, after=0.51),
                change(path="results/b.csv", before=0.25, after=0.51),
            ],
        ):
            variant_groups = group_related_result_changes(variant)["groups"]
            self.assertEqual(len(variant_groups), 1)
            self.assertNotEqual(variant_groups[0]["group_id"], group_id)

    def test_max_sources_truncation_is_recorded(self) -> None:
        entries = [
            change(
                path=f"results/{name}.csv",
                before_text="1.00",
                after_text="2.00",
            )
            for name in ("a", "b", "c")
        ]
        full = group_related_result_changes(entries)
        full_group = full["groups"][0]
        self.assertFalse(full_group["sources_truncated"])
        self.assertEqual(full_group["sources_omitted"], 0)
        self.assertEqual(len(full_group["sources"]), 3)

        limited = group_related_result_changes(entries, max_sources=2)
        group = limited["groups"][0]
        self.assertEqual(group["source_count"], 3)
        self.assertEqual(group["path_count"], 3)
        self.assertEqual(
            group["paths"],
            ["results/a.csv", "results/b.csv", "results/c.csv"],
        )
        self.assertEqual(
            [source["path"] for source in group["sources"]],
            ["results/a.csv", "results/b.csv"],
        )
        self.assertTrue(group["sources_truncated"])
        self.assertEqual(group["sources_omitted"], 1)
        self.assertEqual(group["group_id"], full_group["group_id"])

        meta = limited["meta"]
        self.assertEqual(meta["sources_in_kept_groups"], 3)
        self.assertEqual(meta["sources_emitted"], 2)
        self.assertEqual(meta["sources_omitted"], 1)
        self.assertTrue(meta["sources_truncated"])
        self.assertTrue(meta["truncated"])
        self.assertEqual(meta["sources_truncated_groups"], 1)
        self.assertEqual(meta["sources_in_omitted_groups"], 0)
        self.assertTrue(
            any("max_sources=2" in line for line in limited["limitations"])
        )
        self.assertEqual(full["meta"]["sources_in_kept_groups"], 3)
        self.assertEqual(full["meta"]["sources_emitted"], 3)
        self.assertEqual(full["meta"]["sources_omitted"], 0)
        self.assertFalse(full["meta"]["sources_truncated"])
        self.assertFalse(full["meta"]["truncated"])
        self.assertEqual(full["meta"]["sources_truncated_groups"], 0)

    def test_max_sources_zero_keeps_group_metadata(self) -> None:
        entries = [
            change(path="results/a.csv"),
            change(path="results/b.csv"),
        ]
        default_group = group_related_result_changes(entries)["groups"][0]
        result = group_related_result_changes(entries, max_sources=0)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["sources"], [])
        self.assertEqual(group["source_count"], 2)
        self.assertEqual(group["path_count"], 2)
        self.assertEqual(group["paths"], ["results/a.csv", "results/b.csv"])
        self.assertTrue(group["sources_truncated"])
        self.assertEqual(group["sources_omitted"], 2)
        self.assertEqual(group["group_id"], default_group["group_id"])
        meta = result["meta"]
        self.assertEqual(meta["sources_emitted"], 0)
        self.assertEqual(meta["sources_omitted"], 2)
        self.assertTrue(meta["sources_truncated"])
        self.assertTrue(meta["truncated"])
        self.assertEqual(meta["sources_truncated_groups"], 1)
        self.assertTrue(
            any("max_sources=0" in line for line in result["limitations"])
        )

    def test_max_groups_truncation_is_recorded(self) -> None:
        entries = []
        add_group(
            entries,
            field="coef",
            before=0.1,
            after=0.2,
            paths=["g1/a.csv", "g1/b.csv"],
        )
        add_group(
            entries,
            field="coef",
            before=0.1,
            after=0.3,
            paths=["g2/a.csv", "g2/b.csv", "g2/c.csv"],
        )
        add_group(
            entries,
            field="coef",
            before=0.1,
            after=0.4,
            paths=["g3/a.csv", "g3/b.csv"],
        )
        full = group_related_result_changes(entries)
        self.assertEqual(len(full["groups"]), 3)
        self.assertEqual(
            [group["paths"] for group in full["groups"]],
            [
                ["g2/a.csv", "g2/b.csv", "g2/c.csv"],
                ["g1/a.csv", "g1/b.csv"],
                ["g3/a.csv", "g3/b.csv"],
            ],
        )
        self.assertFalse(full["meta"]["groups_truncated"])
        self.assertFalse(full["meta"]["truncated"])
        self.assertEqual(full["meta"]["groups_before_cap"], 3)
        self.assertEqual(full["meta"]["sources_in_omitted_groups"], 0)

        limited = group_related_result_changes(entries, max_groups=2)
        self.assertEqual(
            [group["paths"] for group in limited["groups"]],
            [
                ["g2/a.csv", "g2/b.csv", "g2/c.csv"],
                ["g1/a.csv", "g1/b.csv"],
            ],
        )
        self.assertEqual(
            [group["group_id"] for group in limited["groups"]],
            [group["group_id"] for group in full["groups"][:2]],
        )
        meta = limited["meta"]
        self.assertEqual(meta["groups_before_cap"], 3)
        self.assertEqual(meta["groups_kept"], 2)
        self.assertEqual(meta["groups_omitted"], 1)
        self.assertTrue(meta["groups_truncated"])
        self.assertTrue(meta["truncated"])
        self.assertEqual(meta["sources_in_kept_groups"], 5)
        self.assertEqual(meta["sources_in_omitted_groups"], 2)
        self.assertEqual(meta["sources_emitted"], 5)
        self.assertTrue(
            any("max_groups=2" in line for line in limited["limitations"])
        )

        zero = group_related_result_changes(entries, max_groups=0)
        self.assertEqual(zero["groups"], [])
        zero_meta = zero["meta"]
        self.assertEqual(zero_meta["groups_before_cap"], 3)
        self.assertEqual(zero_meta["groups_kept"], 0)
        self.assertEqual(zero_meta["groups_omitted"], 3)
        self.assertTrue(zero_meta["groups_truncated"])
        self.assertTrue(zero_meta["truncated"])
        self.assertEqual(zero_meta["sources_in_omitted_groups"], 7)
        self.assertEqual(zero_meta["sources_emitted"], 0)
        self.assertTrue(
            any("max_groups=0" in line for line in zero["limitations"])
        )


class ResultLinkingLongFormatAndMetaTests(unittest.TestCase):
    def test_long_format_value_with_different_row_keys_is_flagged(self) -> None:
        entries = [
            change(
                path="results/long_a.csv",
                row_key="statistic=mean",
                field="value",
                before=0.8,
                after=0.9,
                before_text="0.80",
                after_text="0.90",
                locator="row=2",
            ),
            change(
                path="results/long_b.csv",
                row_key="statistic=median",
                field="value",
                before=0.8,
                after=0.9,
                before_text="0.80",
                after_text="0.90",
                locator="row=3",
            ),
        ]
        result = group_related_result_changes(entries)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertTrue(group["long_format"])
        self.assertTrue(group["candidate"])
        self.assertIn("long-format", group["note"])
        self.assertIn("row_key 不同", group["note"])
        self.assertIn(LINKING_NOTE_ZH, group["note"])
        self.assertEqual(group["basis"], ["same_metric", "same_before_after"])
        self.assertEqual(group["direction"], "increased")
        self.assertEqual(
            {source["row_key"] for source in group["sources"]},
            {"statistic=mean", "statistic=median"},
        )
        self.assertEqual(result["meta"]["long_format_groups"], 1)
        self.assertTrue(
            any("long-format" in line for line in result["limitations"])
        )

    def test_long_format_control_same_row_key_or_other_field_not_flagged(self) -> None:
        same_row_key = group_related_result_changes(
            [
                change(
                    path="results/long_a.csv",
                    row_key="statistic=mean",
                    field="value",
                    before=0.8,
                    after=0.9,
                ),
                change(
                    path="results/long_b.csv",
                    row_key="statistic=mean",
                    field="value",
                    before=0.8,
                    after=0.9,
                ),
            ]
        )
        group = same_row_key["groups"][0]
        self.assertFalse(group["long_format"])
        self.assertEqual(group["note"], LINKING_NOTE)
        self.assertEqual(same_row_key["meta"]["long_format_groups"], 0)
        self.assertFalse(
            any("long-format" in line for line in same_row_key["limitations"])
        )

        other_field = group_related_result_changes(
            [
                change(
                    path="results/a.csv",
                    row_key="statistic=mean",
                    field="estimate",
                    before=0.8,
                    after=0.9,
                ),
                change(
                    path="results/b.csv",
                    row_key="statistic=median",
                    field="estimate",
                    before=0.8,
                    after=0.9,
                ),
            ]
        )
        group = other_field["groups"][0]
        self.assertFalse(group["long_format"])
        self.assertEqual(group["note"], LINKING_NOTE)

    def test_direction_values_increased_decreased_unchanged(self) -> None:
        entries = [
            change(path="inc/a.csv", field="f_inc", before=0.1, after=0.2),
            change(path="inc/b.csv", field="f_inc", before=0.1, after=0.2),
            change(path="dec/a.csv", field="f_dec", before=0.5, after=0.2),
            change(path="dec/b.csv", field="f_dec", before=0.5, after=0.2),
            change(path="same/a.csv", field="f_same", before=0.5, after=0.5),
            change(path="same/b.csv", field="f_same", before=0.5, after=0.5),
        ]
        result = group_related_result_changes(entries)
        self.assertEqual(len(result["groups"]), 3)
        by_field = {group["field"]: group for group in result["groups"]}
        self.assertEqual(by_field["f_inc"]["direction"], "increased")
        self.assertEqual(by_field["f_dec"]["direction"], "decreased")
        self.assertEqual(by_field["f_same"]["direction"], "unchanged")
        self.assertEqual(by_field["f_same"]["before"], 0.5)
        self.assertEqual(by_field["f_same"]["after"], 0.5)
        self.assertTrue(by_field["f_same"]["candidate"])

    def test_meta_counts_consistent_with_mixed_inputs(self) -> None:
        entries = [
            change(path="g/a.csv", field="coef", before=0.1, after=0.2),
            change(path="g/b.csv", field="coef", before=0.1, after=0.2),
            change(
                path="solo/c.csv",
                field="coef",
                before=0.3,
                after=0.4,
                row_key="term=one",
                locator="row=2",
            ),
            change(
                path="solo/c.csv",
                field="coef",
                before=0.3,
                after=0.4,
                row_key="term=two",
                locator="row=3",
            ),
            change(path="g/bad.csv", field="coef", before=None, after=0.2),
            None,
        ]
        result = group_related_result_changes(entries)
        meta = result["meta"]
        self.assertEqual(meta["input_count"], 6)
        self.assertEqual(meta["eligible_source_count"], 4)
        self.assertEqual(meta["grouped_source_count"], 2)
        self.assertEqual(meta["ungrouped_source_count"], 2)
        self.assertEqual(meta["skipped_count"], 2)
        self.assertEqual(meta["skipped"]["invalid_numeric"], 1)
        self.assertEqual(meta["skipped"]["non_mapping"], 1)
        self.assertEqual(meta["clusters_before_path_filter"], 2)
        self.assertEqual(meta["multi_path_groups"], 1)
        self.assertEqual(meta["single_path_groups_ignored"], 1)
        self.assertEqual(meta["single_path_sources_ignored"], 2)
        self.assertEqual(meta["long_format_groups"], 0)
        self.assertEqual(meta["groups_before_cap"], 1)
        self.assertEqual(meta["groups_kept"], 1)
        self.assertEqual(meta["groups_omitted"], 0)
        self.assertFalse(meta["groups_truncated"])
        self.assertEqual(meta["sources_in_kept_groups"], 2)
        self.assertEqual(meta["sources_emitted"], 2)
        self.assertEqual(meta["sources_omitted"], 0)
        self.assertFalse(meta["sources_truncated"])
        self.assertFalse(meta["truncated"])
        self.assertEqual(meta["sources_truncated_groups"], 0)
        self.assertEqual(meta["sources_in_omitted_groups"], 0)
        self.assertEqual(meta["max_groups"], 20)
        self.assertEqual(meta["max_sources"], 24)
        self.assertEqual(meta["tolerance"], NUMERIC_TOLERANCE)
        self.assertEqual(meta["min_paths"], 2)
        self.assertTrue(meta["round_scoped"])
        self.assertEqual(result["groups"][0]["paths"], ["g/a.csv", "g/b.csv"])
        self.assertTrue(
            any("2 条输入未参与分组" in line for line in result["limitations"])
        )


if __name__ == "__main__":
    unittest.main()
