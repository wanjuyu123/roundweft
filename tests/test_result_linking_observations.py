"""Tests for cross-file linking of result observations with lifecycle states.

All observations are synthetic in-memory entries (CSV-style table changes,
JSON-style lifecycle events, Markdown-style table changes or generic metric
observations); no files or model calls are involved.  The existing numeric-only
linker is exercised alongside the new state-aware linker to check that its
behaviour is unchanged.
"""

import copy
import json
import re
import unittest

from roundweft.result_linking import (
    LINKING_VERSION,
    NUMERIC_TOLERANCE,
    OBSERVATION_DIRECTIONS,
    OBSERVATION_LINKING_NOTE,
    OBSERVATION_LINKING_NOTE_EN,
    OBSERVATION_LINKING_NOTE_ZH,
    OBSERVATION_SKIPPED_REASONS,
    OBSERVATION_STATES,
    group_related_result_changes,
    group_related_result_observations,
)

GROUP_ID_RE = re.compile(r"^rl-[0-9a-f]{16}$")
SOURCE_KEYS = {
    "round_id",
    "previous_round_id",
    "path",
    "metric",
    "field",
    "original_field",
    "format",
    "source",
    "row_key",
    "locator",
    "before_locator",
    "matching",
    "key_columns",
    "before",
    "after",
    "before_text",
    "after_text",
    "before_state",
    "after_state",
}

_OMIT = object()


def observation(
    path="results/a.csv",
    *,
    metric="auc",
    field=_OMIT,
    before=0.5,
    after=0.75,
    before_state=None,
    after_state=None,
    round_id="02",
    previous_round_id="01",
    before_text=None,
    after_text=None,
    row_key="dataset=test",
    locator="row=2",
    before_locator="row=2",
    matching="key",
    key_columns=("dataset",),
    **extra,
):
    """Build one generic result observation with lifecycle fields."""
    item = {
        "round_id": round_id,
        "previous_round_id": previous_round_id,
        "path": path,
        "before": before,
        "after": after,
        "row_key": row_key,
        "locator": locator,
        "before_locator": before_locator,
        "matching": matching,
        "key_columns": list(key_columns),
    }
    if metric is not _OMIT:
        item["metric"] = metric
    if field is not _OMIT:
        item["field"] = field
    if before_state is not None:
        item["before_state"] = before_state
    if after_state is not None:
        item["after_state"] = after_state
    if before_text is not None:
        item["before_text"] = before_text
    if after_text is not None:
        item["after_text"] = after_text
    item.update(extra)
    return item


def add_group(entries, *, metric, before, after, paths, **extra):
    """Append one same-value observation group (one entry per path)."""
    for path in paths:
        entries.append(
            observation(
                path,
                metric=metric,
                before=before,
                after=after,
                **extra,
            )
        )


def single_group(entries):
    result = group_related_result_observations(entries)
    if len(result["groups"]) != 1:
        raise AssertionError(
            f"expected exactly one group, got {len(result['groups'])}"
        )
    return result, result["groups"][0]


class ObservationGroupingTests(unittest.TestCase):
    def test_two_files_numeric_modified_group_matches_existing_scenario(self):
        entries = [
            observation(
                "results/b.csv",
                metric="coefficient",
                before=0.25,
                after=0.5,
                before_text="0.25",
                after_text="0.50",
                locator="row=3",
                before_locator="row=2",
            ),
            observation(
                "results/a.csv",
                metric="coefficient",
                before=0.25,
                after=0.5,
                before_text="0.25",
                after_text="0.50",
            ),
        ]
        result = group_related_result_observations(entries)

        self.assertEqual(result["version"], LINKING_VERSION)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertRegex(group["group_id"], GROUP_ID_RE)
        self.assertEqual(group["round_id"], "02")
        self.assertEqual(group["previous_round_id"], "01")
        self.assertEqual(group["field"], "coefficient")
        self.assertEqual(group["metric"], "coefficient")
        self.assertEqual(group["before"], 0.25)
        self.assertEqual(group["after"], 0.5)
        self.assertEqual(group["before_text"], "0.25")
        self.assertEqual(group["after_text"], "0.50")
        self.assertEqual(group["before_state"], "numeric")
        self.assertEqual(group["after_state"], "numeric")
        self.assertEqual(group["direction"], "increased")
        self.assertEqual(group["paths"], ["results/a.csv", "results/b.csv"])
        self.assertEqual(group["path_count"], 2)
        self.assertEqual(group["source_count"], 2)
        self.assertEqual(
            [source["path"] for source in group["sources"]],
            ["results/a.csv", "results/b.csv"],
        )
        self.assertIs(group["candidate"], True)
        self.assertEqual(group["basis"], ["same_metric", "same_before_after"])
        self.assertFalse(group["long_format"])
        self.assertEqual(group["note"], OBSERVATION_LINKING_NOTE)
        self.assertIn(OBSERVATION_LINKING_NOTE_ZH, group["note"])
        self.assertIn(OBSERVATION_LINKING_NOTE_EN, group["note"])
        for phrase in (
            "相同指标+相同前后值/状态",
            "可能来自独立实验",
            "仅候选",
            "未确认同源",
            "仅作关联展示候选",
        ):
            self.assertIn(phrase, group["note"])
        self.assertNotIn("confirmed_same_source", group)
        self.assertFalse(group["sources_truncated"])
        self.assertEqual(group["sources_omitted"], 0)
        for source in group["sources"]:
            self.assertTrue(SOURCE_KEYS.issubset(source))
            self.assertEqual(source["round_id"], "02")
            self.assertEqual(source["previous_round_id"], "01")
            self.assertEqual(source["path"], source["path"].strip())
            self.assertEqual(source["metric"], "coefficient")
            self.assertEqual(source["field"], "coefficient")
            self.assertEqual(source["original_field"], "coefficient")
            self.assertEqual(source["before"], 0.25)
            self.assertEqual(source["after"], 0.5)
            self.assertEqual(source["before_state"], "numeric")
            self.assertEqual(source["after_state"], "numeric")
            self.assertEqual(source["before_text"], "0.25")
            self.assertEqual(source["after_text"], "0.50")
            self.assertIsInstance(source["key_columns"], list)

        meta = result["meta"]
        self.assertEqual(meta["input_count"], 2)
        self.assertEqual(meta["eligible_source_count"], 2)
        self.assertEqual(meta["grouped_source_count"], 2)
        self.assertEqual(meta["ungrouped_source_count"], 0)
        self.assertEqual(meta["skipped_count"], 0)
        self.assertEqual(
            set(meta["skipped"]), set(OBSERVATION_SKIPPED_REASONS)
        )
        self.assertTrue(all(count == 0 for count in meta["skipped"].values()))
        self.assertEqual(meta["clusters_before_path_filter"], 1)
        self.assertEqual(meta["multi_path_groups"], 1)
        self.assertEqual(meta["single_path_groups_ignored"], 0)
        self.assertEqual(meta["single_path_sources_ignored"], 0)
        self.assertEqual(meta["long_format_groups"], 0)
        self.assertEqual(
            meta["direction_counts"],
            {
                "added": 0,
                "decreased": 0,
                "increased": 1,
                "modified": 0,
                "removed": 0,
                "unchanged": 0,
            },
        )
        self.assertEqual(meta["from_non_numeric_groups"], 0)
        self.assertEqual(meta["to_non_numeric_groups"], 0)
        self.assertEqual(meta["groups_before_cap"], 1)
        self.assertEqual(meta["groups_kept"], 1)
        self.assertEqual(meta["groups_omitted"], 0)
        self.assertFalse(meta["groups_truncated"])
        self.assertEqual(meta["sources_in_kept_groups"], 2)
        self.assertEqual(meta["sources_emitted"], 2)
        self.assertEqual(meta["sources_omitted"], 0)
        self.assertFalse(meta["sources_truncated"])
        self.assertEqual(meta["sources_truncated_groups"], 0)
        self.assertEqual(meta["sources_in_omitted_groups"], 0)
        self.assertFalse(meta["truncated"])
        self.assertEqual(meta["max_groups"], 20)
        self.assertEqual(meta["max_sources"], 24)
        self.assertEqual(meta["tolerance"], NUMERIC_TOLERANCE)
        self.assertEqual(meta["min_paths"], 2)
        self.assertTrue(meta["round_scoped"])
        self.assertEqual(meta["states"], list(OBSERVATION_STATES))
        self.assertTrue(
            all(isinstance(line, str) and line for line in result["limitations"])
        )

        # The same scenario through the existing numeric-only linker still
        # groups identically (schema-compatible paths, values and direction).
        legacy = group_related_result_changes(
            [
                {
                    "path": "results/b.csv",
                    "field": "coefficient",
                    "before": 0.25,
                    "after": 0.5,
                    "round_id": "02",
                    "previous_round_id": "01",
                },
                {
                    "path": "results/a.csv",
                    "field": "coefficient",
                    "before": 0.25,
                    "after": 0.5,
                    "round_id": "02",
                    "previous_round_id": "01",
                },
            ]
        )
        self.assertEqual(len(legacy["groups"]), 1)
        legacy_group = legacy["groups"][0]
        self.assertRegex(legacy_group["group_id"], GROUP_ID_RE)
        for key in ("round_id", "previous_round_id", "field", "before", "after"):
            self.assertEqual(legacy_group[key], group[key])
        self.assertEqual(legacy_group["paths"], group["paths"])
        self.assertEqual(legacy_group["direction"], group["direction"])
        self.assertEqual(legacy_group["path_count"], group["path_count"])
        json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_three_files_and_duplicate_rows_keep_all_sources(self):
        entries = [
            observation("c.csv", locator="row=5"),
            observation("a.csv", locator="row=2"),
            observation("b.csv", locator="row=1"),
            observation("a.csv", locator="row=10"),
            observation("a.csv", locator="row=2"),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["paths"], ["a.csv", "b.csv", "c.csv"])
        self.assertEqual(group["path_count"], 3)
        self.assertEqual(group["source_count"], 5)
        self.assertEqual(len(group["sources"]), 5)
        self.assertEqual(
            [(source["path"], source["locator"]) for source in group["sources"]],
            [
                ("a.csv", "row=2"),
                ("a.csv", "row=2"),
                ("a.csv", "row=10"),
                ("b.csv", "row=1"),
                ("c.csv", "row=5"),
            ],
        )
        meta = result["meta"]
        self.assertEqual(meta["grouped_source_count"], 5)
        self.assertEqual(meta["multi_path_groups"], 1)
        self.assertEqual(meta["single_path_groups_ignored"], 0)
        self.assertEqual(meta["sources_emitted"], 5)

    def test_numeric_to_missing_two_files_form_removed_group(self):
        entries = [
            observation(
                "results/b.csv",
                before=0.42,
                after=None,
                after_state="missing",
                before_text="0.42",
                after_text="NA",
            ),
            observation(
                "results/a.csv",
                before=0.42,
                after=None,
                after_state="missing",
                before_text="0.42",
                after_text="NA",
            ),
        ]
        result, group = single_group(entries)
        self.assertEqual(group["paths"], ["results/a.csv", "results/b.csv"])
        self.assertEqual(group["before"], 0.42)
        self.assertIsNone(group["after"])
        self.assertEqual(group["before_text"], "0.42")
        self.assertEqual(group["after_text"], "NA")
        self.assertEqual(group["before_state"], "numeric")
        self.assertEqual(group["after_state"], "missing")
        self.assertEqual(group["direction"], "removed")
        self.assertEqual(group["basis"], ["same_metric", "same_state"])
        self.assertTrue(group["note"].startswith(OBSERVATION_LINKING_NOTE))
        self.assertIn("before=numeric → after=missing", group["note"])
        self.assertIn("记为 removed", group["note"])
        self.assertIn("不表示实验、结论或数据被删除", group["note"])
        self.assertNotIn("increased", group["direction"])
        for source in group["sources"]:
            self.assertEqual(source["before"], 0.42)
            self.assertIsNone(source["after"])
            self.assertEqual(source["before_state"], "numeric")
            self.assertEqual(source["after_state"], "missing")
            self.assertEqual(source["after_text"], "NA")
        meta = result["meta"]
        self.assertEqual(meta["direction_counts"]["removed"], 1)
        self.assertEqual(meta["direction_counts"]["increased"], 0)
        self.assertEqual(meta["grouped_source_count"], 2)
        self.assertFalse(meta["truncated"])

        # Omitting the state on a None after value infers ``missing`` and
        # produces the same grouping and note.
        inferred = [
            observation(
                "results/b.csv",
                before=0.42,
                after=None,
                before_text="0.42",
                after_text="NA",
            ),
            observation(
                "results/a.csv",
                before=0.42,
                after=None,
                before_text="0.42",
                after_text="NA",
            ),
        ]
        self.assertEqual(group_related_result_observations(inferred), result)

    def test_numeric_to_absent_is_removed_and_distinct_from_missing(self):
        entries = [
            observation(
                "results/a.csv",
                before=0.42,
                after=None,
                after_state="absent",
                before_text="0.42",
                after_text="",
            ),
            observation(
                "results/b.csv",
                before=0.42,
                after=None,
                after_state="absent",
                before_text="0.42",
                after_text="",
            ),
            observation(
                "results/a.csv",
                before=0.42,
                after=None,
                after_state="missing",
                before_text="0.42",
                after_text="NA",
            ),
            observation(
                "results/b.csv",
                before=0.42,
                after=None,
                after_state="missing",
                before_text="0.42",
                after_text="NA",
            ),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 2)
        by_state = {
            group["after_state"]: group for group in result["groups"]
        }
        absent = by_state["absent"]
        missing = by_state["missing"]
        self.assertEqual(absent["after_state"], "absent")
        self.assertEqual(missing["after_state"], "missing")
        self.assertEqual(absent["paths"], ["results/a.csv", "results/b.csv"])
        self.assertEqual(missing["paths"], ["results/a.csv", "results/b.csv"])
        self.assertEqual(absent["path_count"], 2)
        self.assertEqual(missing["path_count"], 2)
        self.assertEqual(absent["source_count"], 2)
        self.assertEqual(missing["source_count"], 2)
        self.assertNotEqual(absent["group_id"], missing["group_id"])
        self.assertEqual(absent["direction"], "removed")
        self.assertEqual(missing["direction"], "removed")
        self.assertIsNone(absent["after"])
        self.assertIsNone(missing["after"])
        self.assertEqual(absent["after_text"], "")
        self.assertEqual(missing["after_text"], "NA")
        self.assertIn("before=numeric → after=absent", absent["note"])
        self.assertIn("before=numeric → after=missing", missing["note"])
        meta = result["meta"]
        self.assertEqual(meta["multi_path_groups"], 2)
        self.assertEqual(meta["direction_counts"]["removed"], 2)
        self.assertEqual(meta["grouped_source_count"], 4)

    def test_missing_and_empty_to_numeric_form_added_groups(self):
        entries = [
            observation(
                "missing/a.csv",
                before=None,
                after=0.6,
                before_state="missing",
                after_text="0.60",
            ),
            observation(
                "missing/b.csv",
                before=None,
                after=0.6,
                before_state="missing",
                after_text="0.60",
            ),
            observation(
                "empty/a.csv",
                before="",
                after=0.6,
                before_state="empty",
                after_text="0.60",
            ),
            observation(
                "empty/b.csv",
                before="",
                after=0.6,
                before_state="empty",
                after_text="0.60",
            ),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 2)
        empty_group, missing_group = result["groups"]
        self.assertEqual(empty_group["before_state"], "empty")
        self.assertEqual(missing_group["before_state"], "missing")
        self.assertEqual(
            empty_group["paths"], ["empty/a.csv", "empty/b.csv"]
        )
        self.assertEqual(
            missing_group["paths"], ["missing/a.csv", "missing/b.csv"]
        )
        for group in (empty_group, missing_group):
            self.assertIsNone(group["before"])
            self.assertEqual(group["after"], 0.6)
            self.assertEqual(group["before_text"], "")
            self.assertEqual(group["after_text"], "0.60")
            self.assertEqual(group["before_state"], "empty" if group is empty_group else "missing")
            self.assertEqual(group["after_state"], "numeric")
            self.assertEqual(group["direction"], "added")
            self.assertEqual(group["basis"], ["same_metric", "same_state"])
            self.assertIn(f"before={group['before_state']} → after=numeric", group["note"])
            self.assertIn("记为 added", group["note"])
            self.assertIn("不等同于新增实验", group["note"])
        self.assertNotEqual(empty_group["group_id"], missing_group["group_id"])
        meta = result["meta"]
        self.assertEqual(meta["direction_counts"]["added"], 2)
        self.assertEqual(meta["from_non_numeric_groups"], 0)
        self.assertEqual(meta["multi_path_groups"], 2)
        for source in missing_group["sources"]:
            self.assertIsNone(source["before"])
            self.assertEqual(source["before_state"], "missing")
            self.assertEqual(source["before_text"], "")

    def test_non_numeric_to_numeric_is_added_but_distinguished(self):
        entries = [
            observation(
                "from_text/a.json",
                before="pending",
                after=0.75,
                before_text="pending",
                after_text="0.750",
            ),
            observation(
                "from_text/b.json",
                before="pending",
                after=0.75,
                before_text="pending",
                after_text="0.750",
            ),
            observation(
                "from_missing/a.csv",
                before=None,
                after=0.75,
                before_state="missing",
                after_text="0.750",
            ),
            observation(
                "from_missing/b.csv",
                before=None,
                after=0.75,
                before_state="missing",
                after_text="0.750",
            ),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 2)
        from_missing, from_text = result["groups"]
        self.assertEqual(from_missing["before_state"], "missing")
        self.assertEqual(from_text["before_state"], "non_numeric")
        self.assertEqual(from_text["direction"], "added")
        self.assertEqual(from_missing["direction"], "added")
        self.assertIsNone(from_text["before"])
        self.assertEqual(from_text["after"], 0.75)
        self.assertEqual(from_text["before_text"], "pending")
        self.assertEqual(from_text["after_text"], "0.750")
        self.assertEqual(from_text["basis"], ["same_metric", "same_state"])
        self.assertIn("before=non_numeric → after=numeric", from_text["note"])
        self.assertIn("区别于空/缺失→numeric", from_text["note"])
        self.assertIn("需核对原始文本", from_text["note"])
        self.assertNotIn("before=non_numeric", from_missing["note"])
        self.assertNotEqual(from_missing["group_id"], from_text["group_id"])
        for source in from_text["sources"]:
            self.assertEqual(source["before"], "pending")
            self.assertEqual(source["before_state"], "non_numeric")
            self.assertEqual(source["after"], 0.75)
            self.assertEqual(source["after_state"], "numeric")
            self.assertEqual(source["before_text"], "pending")
        meta = result["meta"]
        self.assertEqual(meta["direction_counts"]["added"], 2)
        self.assertEqual(meta["from_non_numeric_groups"], 1)
        self.assertEqual(meta["to_non_numeric_groups"], 0)
        self.assertTrue(
            any("non_numeric→numeric" in line for line in result["limitations"])
        )

    def test_numeric_to_non_numeric_is_modified_not_removed(self):
        entries = [
            observation(
                "results/a.csv",
                before=0.5,
                after="pending",
                after_text="pending",
                locator="row=2",
            ),
            observation(
                "results/b.csv",
                before=0.5,
                after="failed",
                after_text="failed",
                locator="row=3",
            ),
        ]
        result, group = single_group(entries)
        self.assertEqual(group["before"], 0.5)
        self.assertIsNone(group["after"])
        self.assertEqual(group["before_state"], "numeric")
        self.assertEqual(group["after_state"], "non_numeric")
        self.assertEqual(group["direction"], "modified")
        self.assertEqual(group["basis"], ["same_metric", "same_state"])
        self.assertEqual(group["before_text"], "0.5")
        # Non-numeric sides are grouped by state, not by text; the group shows
        # the anchor text and each source keeps its own text.
        self.assertEqual(group["after_text"], "pending")
        self.assertIn("before=numeric → after=non_numeric", group["note"])
        self.assertIn("记为 modified", group["note"])
        self.assertIn("不按缺失或未报告处理", group["note"])
        self.assertIn("非数值一侧仅按状态归组", group["note"])
        self.assertNotIn("removed", group["direction"])
        self.assertEqual(
            [(source["path"], source["after"], source["after_text"]) for source in group["sources"]],
            [
                ("results/a.csv", "pending", "pending"),
                ("results/b.csv", "failed", "failed"),
            ],
        )
        meta = result["meta"]
        self.assertEqual(meta["direction_counts"]["modified"], 1)
        self.assertEqual(meta["direction_counts"]["removed"], 0)
        self.assertEqual(meta["to_non_numeric_groups"], 1)
        self.assertEqual(meta["from_non_numeric_groups"], 0)
        self.assertTrue(
            any("numeric→non_numeric" in line for line in result["limitations"])
        )

    def test_entries_without_a_numeric_side_are_skipped(self):
        entries = [
            observation("bad/a.csv", before="pending", after="failed"),
            observation("bad/b.csv", before="pending", after="failed"),
            observation("bad/c.csv", before=None, after=None),
            observation("bad/d.csv", before=None, after=None),
            observation("bad/e.csv", before="", after=None),
            observation("bad/f.csv", before="NA", after=""),
            observation("good/a.csv", before=0.2, after=0.3),
            observation("good/b.csv", before=0.2, after=0.3),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(result["groups"][0]["paths"], ["good/a.csv", "good/b.csv"])
        meta = result["meta"]
        self.assertEqual(meta["input_count"], 8)
        self.assertEqual(meta["eligible_source_count"], 2)
        self.assertEqual(meta["grouped_source_count"], 2)
        self.assertEqual(meta["skipped_count"], 6)
        self.assertEqual(meta["skipped"]["unsupported_transition"], 6)
        for reason in OBSERVATION_SKIPPED_REASONS:
            if reason != "unsupported_transition":
                self.assertEqual(meta["skipped"][reason], 0)
        self.assertEqual(meta["multi_path_groups"], 1)
        self.assertEqual(
            meta["direction_counts"]["removed"] + meta["direction_counts"]["added"],
            0,
        )
        self.assertTrue(
            any("其中 6 条两侧均非 numeric" in line for line in result["limitations"])
        )
        self.assertTrue(
            any("共有 6 条输入未参与分组" in line for line in result["limitations"])
        )

    def test_mixed_missing_after_states_do_not_merge(self):
        entries = [
            observation("d_numeric/a.csv", before=0.5, after=0.75),
            observation("d_numeric/b.csv", before=0.5, after=0.75),
            observation(
                "b_missing/a.csv",
                before=0.5,
                after=None,
                after_state="missing",
                after_text="NA",
            ),
            observation(
                "b_missing/b.csv",
                before=0.5,
                after=None,
                after_state="missing",
                after_text="NA",
            ),
            observation(
                "a_absent/a.csv",
                before=0.5,
                after=None,
                after_state="absent",
                after_text="",
            ),
            observation(
                "a_absent/b.csv",
                before=0.5,
                after=None,
                after_state="absent",
                after_text="",
            ),
            observation(
                "c_empty/a.csv",
                before=0.5,
                after="",
                after_state="empty",
                after_text="",
            ),
            observation(
                "c_empty/b.csv",
                before=0.5,
                after="",
                after_state="empty",
                after_text="",
            ),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 4)
        self.assertEqual(
            [group["after_state"] for group in result["groups"]],
            ["absent", "missing", "empty", "numeric"],
        )
        self.assertEqual(
            [group["paths"] for group in result["groups"]],
            [
                ["a_absent/a.csv", "a_absent/b.csv"],
                ["b_missing/a.csv", "b_missing/b.csv"],
                ["c_empty/a.csv", "c_empty/b.csv"],
                ["d_numeric/a.csv", "d_numeric/b.csv"],
            ],
        )
        for group in result["groups"]:
            self.assertEqual(group["path_count"], 2)
            self.assertEqual(group["source_count"], 2)
            self.assertEqual(group["metric"], "auc")
            self.assertEqual(group["before"], 0.5)
        self.assertEqual(
            [group["direction"] for group in result["groups"]],
            ["removed", "removed", "removed", "increased"],
        )
        self.assertIsNone(result["groups"][0]["after"])
        self.assertIsNone(result["groups"][1]["after"])
        self.assertIsNone(result["groups"][2]["after"])
        self.assertEqual(result["groups"][3]["after"], 0.75)
        self.assertEqual(
            len({group["group_id"] for group in result["groups"]}), 4
        )
        meta = result["meta"]
        self.assertEqual(meta["multi_path_groups"], 4)
        self.assertEqual(meta["direction_counts"]["removed"], 3)
        self.assertEqual(meta["direction_counts"]["increased"], 1)
        self.assertEqual(meta["grouped_source_count"], 8)

    def test_addition_source_states_do_not_merge(self):
        entries = [
            observation(
                "add_absent/a.csv",
                metric="accuracy",
                before=None,
                after=0.9,
                before_state="absent",
            ),
            observation(
                "add_absent/b.csv",
                metric="accuracy",
                before=None,
                after=0.9,
                before_state="absent",
            ),
            observation(
                "add_empty/a.csv",
                metric="accuracy",
                before="",
                after=0.9,
                before_state="empty",
            ),
            observation(
                "add_empty/b.csv",
                metric="accuracy",
                before="",
                after=0.9,
                before_state="empty",
            ),
            observation(
                "add_missing/a.csv",
                metric="accuracy",
                before=None,
                after=0.9,
                before_state="missing",
            ),
            observation(
                "add_missing/b.csv",
                metric="accuracy",
                before=None,
                after=0.9,
                before_state="missing",
            ),
            observation(
                "add_nonnum/a.csv",
                metric="accuracy",
                before="pending",
                after=0.9,
                before_text="pending",
            ),
            observation(
                "add_nonnum/b.csv",
                metric="accuracy",
                before="pending",
                after=0.9,
                before_text="pending",
            ),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 4)
        self.assertEqual(
            [group["before_state"] for group in result["groups"]],
            ["absent", "empty", "missing", "non_numeric"],
        )
        for group in result["groups"]:
            self.assertIsNone(group["before"])
            self.assertEqual(group["after"], 0.9)
            self.assertEqual(group["after_state"], "numeric")
            self.assertEqual(group["direction"], "added")
            self.assertEqual(group["metric"], "accuracy")
            self.assertEqual(group["basis"], ["same_metric", "same_state"])
            self.assertEqual(group["path_count"], 2)
        self.assertEqual(
            len({group["group_id"] for group in result["groups"]}), 4
        )
        meta = result["meta"]
        self.assertEqual(meta["multi_path_groups"], 4)
        self.assertEqual(meta["direction_counts"]["added"], 4)
        self.assertEqual(meta["from_non_numeric_groups"], 1)
        self.assertEqual(meta["grouped_source_count"], 8)
        self.assertEqual(
            result["groups"][3]["before_text"], "pending"
        )

    def test_different_metric_round_or_previous_round_do_not_group(self):
        cases = {
            "different_metric": [
                observation("results/a.csv", metric="auc"),
                observation("results/b.csv", metric="accuracy"),
            ],
            "different_round": [
                observation("results/a.csv", round_id="02"),
                observation("results/b.csv", round_id="03"),
            ],
            "different_previous_round": [
                observation("results/a.csv", previous_round_id="01"),
                observation("results/b.csv", previous_round_id="02"),
            ],
            "missing_vs_present_previous": [
                observation("results/a.csv", previous_round_id=None),
                observation("results/b.csv", previous_round_id="01"),
            ],
        }
        for name, entries in cases.items():
            with self.subTest(case=name):
                result = group_related_result_observations(entries)
                self.assertEqual(result["groups"], [])
                meta = result["meta"]
                self.assertEqual(meta["eligible_source_count"], 2)
                self.assertEqual(meta["grouped_source_count"], 0)
                self.assertEqual(meta["ungrouped_source_count"], 2)
                self.assertEqual(meta["clusters_before_path_filter"], 2)
                self.assertEqual(meta["single_path_groups_ignored"], 2)
                self.assertEqual(meta["single_path_sources_ignored"], 2)
                self.assertEqual(meta["multi_path_groups"], 0)
                self.assertTrue(
                    any("仅涉及 1 个 path" in line for line in result["limitations"])
                )

        # A metric declared as ``field`` on one side and ``metric`` on the
        # other resolves to the same name and groups.
        mixed_declaration = [
            observation("results/a.csv", metric=_OMIT, field="auc", round_id="03", previous_round_id="02"),
            observation("results/b.csv", metric="auc", round_id="03", previous_round_id="02"),
        ]
        result = group_related_result_observations(mixed_declaration)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["metric"], "auc")
        self.assertEqual(group["field"], "auc")
        self.assertEqual(group["round_id"], "03")
        self.assertEqual(group["previous_round_id"], "02")
        self.assertEqual(group["paths"], ["results/a.csv", "results/b.csv"])

    def test_same_path_multiple_rows_alone_do_not_form_group(self):
        rows = [
            observation(
                "results/long.csv",
                metric="value",
                row_key="statistic=mean",
                locator="row=2",
                before=0.8,
                after=0.9,
            ),
            observation(
                "results/long.csv",
                metric="value",
                row_key="statistic=median",
                locator="row=3",
                before=0.8,
                after=0.9,
            ),
        ]
        solo = group_related_result_observations(rows)
        self.assertEqual(solo["groups"], [])
        meta = solo["meta"]
        self.assertEqual(meta["eligible_source_count"], 2)
        self.assertEqual(meta["grouped_source_count"], 0)
        self.assertEqual(meta["ungrouped_source_count"], 2)
        self.assertEqual(meta["clusters_before_path_filter"], 1)
        self.assertEqual(meta["multi_path_groups"], 0)
        self.assertEqual(meta["single_path_groups_ignored"], 1)
        self.assertEqual(meta["single_path_sources_ignored"], 2)
        self.assertEqual(meta["long_format_groups"], 0)

        with_other = rows + [
            observation(
                "results/other.csv",
                metric="value",
                row_key="statistic=mean",
                locator="row=2",
                before=0.8,
                after=0.9,
            )
        ]
        result = group_related_result_observations(with_other)
        self.assertEqual(len(result["groups"]), 1)
        group = result["groups"][0]
        self.assertEqual(group["paths"], ["results/long.csv", "results/other.csv"])
        self.assertEqual(group["path_count"], 2)
        self.assertEqual(group["source_count"], 3)
        self.assertEqual(
            [(source["path"], source["locator"]) for source in group["sources"]],
            [
                ("results/long.csv", "row=2"),
                ("results/long.csv", "row=3"),
                ("results/other.csv", "row=2"),
            ],
        )
        self.assertTrue(group["long_format"])
        self.assertIn("long-format", group["note"])
        self.assertIn("row_key 不同", group["note"])
        self.assertTrue(group["note"].startswith(OBSERVATION_LINKING_NOTE))
        self.assertEqual(result["meta"]["long_format_groups"], 1)
        self.assertTrue(
            any("long-format" in line for line in result["limitations"])
        )

    def test_numeric_directions_decreased_and_unchanged(self):
        entries = [
            observation("inc/a.csv", metric="f_inc", before=0.1, after=0.2),
            observation("inc/b.csv", metric="f_inc", before=0.1, after=0.2),
            observation("dec/a.csv", metric="f_dec", before=0.5, after=0.2),
            observation("dec/b.csv", metric="f_dec", before=0.5, after=0.2),
            observation("same/a.csv", metric="f_same", before=0.5, after=0.5),
            observation("same/b.csv", metric="f_same", before=0.5, after=0.5),
            observation(
                "tol/a.csv",
                metric="f_tol",
                before=1.0,
                after=1.0 + 5e-10,
            ),
            observation(
                "tol/b.csv",
                metric="f_tol",
                before=1.0,
                after=1.0 + 5e-10,
            ),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 4)
        by_metric = {group["metric"]: group for group in result["groups"]}
        self.assertEqual(by_metric["f_inc"]["direction"], "increased")
        self.assertEqual(by_metric["f_dec"]["direction"], "decreased")
        self.assertEqual(by_metric["f_same"]["direction"], "unchanged")
        # A sub-tolerance numeric change is grouped as unchanged, not dropped.
        self.assertEqual(by_metric["f_tol"]["direction"], "unchanged")
        for group in result["groups"]:
            self.assertEqual(group["before_state"], "numeric")
            self.assertEqual(group["after_state"], "numeric")
            self.assertEqual(group["basis"], ["same_metric", "same_before_after"])
            self.assertEqual(group["note"], OBSERVATION_LINKING_NOTE)
            self.assertIsNotNone(group["before"])
            self.assertIsNotNone(group["after"])
        meta = result["meta"]
        self.assertEqual(
            meta["direction_counts"],
            {
                "added": 0,
                "decreased": 1,
                "increased": 1,
                "modified": 0,
                "removed": 0,
                "unchanged": 2,
            },
        )


class ObservationLifecycleAndToleranceTests(unittest.TestCase):
    def test_tolerance_clustering_and_anchor_are_deterministic(self):
        entries = [
            observation(
                "results/a.csv",
                before=1.0,
                after=2.0,
                before_text="1.00",
                after_text="2.00",
            ),
            # Exactly 1e-9 away: the stored binary difference is slightly
            # above 1e-9, which exercises the tolerance boundary handling.
            observation(
                "results/b.csv",
                before=1.0 + 1e-9,
                after=2.0 - 1e-9,
                before_text="1.000000001",
                after_text="1.999999999",
            ),
            observation(
                "results/c.csv",
                before=1.0 + 5e-9,
                after=2.0,
                before_text="1.000000005",
                after_text="2.00",
            ),
            observation(
                "results/d.csv",
                before=1.0 + 5e-9,
                after=2.0,
                before_text="1.000000005",
                after_text="2.00",
            ),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 2)
        first, second = result["groups"]
        self.assertEqual(first["paths"], ["results/a.csv", "results/b.csv"])
        self.assertEqual(first["before"], 1.0)
        self.assertEqual(first["after"], 2.0)
        self.assertEqual(first["before_text"], "1.00")
        self.assertEqual(first["after_text"], "2.00")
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
        self.assertEqual(
            group_related_result_observations(list(reversed(entries))), result
        )

        # Tolerance also applies to the single numeric side of a removal.
        removal_entries = [
            observation(
                "rem/x.csv",
                before=1.0,
                after=None,
                after_state="missing",
                after_text="NA",
            ),
            observation(
                "rem/y.csv",
                before=1.0 + 1e-9,
                after=None,
                after_state="missing",
                after_text="NA",
            ),
            observation(
                "rem/z.csv",
                before=1.0 + 5e-9,
                after=None,
                after_state="missing",
                after_text="NA",
            ),
        ]
        removal = group_related_result_observations(removal_entries)
        self.assertEqual(len(removal["groups"]), 1)
        group = removal["groups"][0]
        self.assertEqual(group["paths"], ["rem/x.csv", "rem/y.csv"])
        self.assertEqual(group["before"], 1.0)
        self.assertIsNone(group["after"])
        self.assertEqual(group["direction"], "removed")
        self.assertEqual(
            [source["before"] for source in group["sources"]],
            [1.0, 1.0 + 1e-9],
        )
        meta = removal["meta"]
        self.assertEqual(meta["clusters_before_path_filter"], 2)
        self.assertEqual(meta["multi_path_groups"], 1)
        self.assertEqual(meta["single_path_groups_ignored"], 1)
        self.assertEqual(meta["single_path_sources_ignored"], 1)
        self.assertEqual(meta["eligible_source_count"], 3)
        self.assertEqual(meta["grouped_source_count"], 2)
        self.assertEqual(meta["ungrouped_source_count"], 1)

    def test_metric_precedence_and_original_field_are_preserved(self):
        entries = [
            observation(
                "results/a.csv",
                metric="auc",
                field="value",
                original_field="CSV AUC (raw)",
                format="csv",
                source="table_changes",
                pointer="/metrics/auc",
                custom={"keep": [1, 2]},
                candidate=False,
                before_text="0.25",
                after_text="0.50",
            ),
            observation(
                "results/b.json",
                metric="  auc  ",
                field="auc_est",
                format="json",
                source="json_result",
                pointer="/metrics/auc",
                locator="pointer=/metrics/auc",
                before_text="0.25",
                after_text="0.50",
            ),
        ]
        result, group = single_group(entries)
        self.assertEqual(group["metric"], "auc")
        self.assertEqual(group["field"], "auc")
        self.assertEqual(group["paths"], ["results/a.csv", "results/b.json"])
        source_a, source_b = group["sources"]
        self.assertEqual(source_a["metric"], "auc")
        self.assertEqual(source_a["field"], "auc")
        self.assertEqual(source_a["original_field"], "CSV AUC (raw)")
        self.assertEqual(source_a["format"], "csv")
        self.assertEqual(source_a["source"], "table_changes")
        self.assertEqual(source_a["pointer"], "/metrics/auc")
        self.assertEqual(source_a["custom"], {"keep": [1, 2]})
        self.assertIs(source_a["candidate"], False)
        self.assertEqual(source_b["metric"], "auc")
        self.assertEqual(source_b["field"], "auc")
        # No explicit original_field: the original ``field`` value is kept.
        self.assertEqual(source_b["original_field"], "auc_est")
        self.assertEqual(source_b["format"], "json")
        self.assertEqual(source_b["source"], "json_result")
        self.assertEqual(source_b["pointer"], "/metrics/auc")
        self.assertEqual(source_b["locator"], "pointer=/metrics/auc")
        self.assertEqual(source_a["before_text"], "0.25")
        self.assertEqual(source_a["after_text"], "0.50")

        field_only = [
            observation("x.csv", metric=_OMIT, field="coefficient"),
            observation("y.csv", metric=_OMIT, field="coefficient"),
        ]
        field_result, field_group = single_group(field_only)
        self.assertEqual(field_group["metric"], "coefficient")
        self.assertEqual(field_group["field"], "coefficient")
        for source in field_group["sources"]:
            self.assertEqual(source["original_field"], "coefficient")
            self.assertEqual(source["metric"], "coefficient")
            self.assertEqual(source["field"], "coefficient")
        self.assertEqual(field_result["meta"]["multi_path_groups"], 1)

        # A non-string metric is ignored and ``field`` is used instead.
        fallback = [
            observation("x.csv", metric=123, field="fallback_metric"),
            observation("y.csv", metric=123, field="fallback_metric"),
        ]
        fallback_result, fallback_group = single_group(fallback)
        self.assertEqual(fallback_group["metric"], "fallback_metric")
        self.assertEqual(fallback_group["field"], "fallback_metric")
        for source in fallback_group["sources"]:
            self.assertEqual(source["original_field"], "fallback_metric")
            self.assertEqual(source["metric"], "fallback_metric")
        self.assertEqual(fallback_result["meta"]["multi_path_groups"], 1)

    def test_round_and_path_ids_are_normalized(self):
        entries = [
            observation(
                "  results/a.csv  ",
                metric="  auc  ",
                round_id=5,
                previous_round_id="",
                before=0.5,
                after=0.75,
            ),
            observation(
                "results/b.csv",
                metric="auc",
                round_id=" 5 ",
                previous_round_id=None,
                before=0.5,
                after=0.75,
            ),
        ]
        result, group = single_group(entries)
        self.assertEqual(group["round_id"], "5")
        self.assertIsNone(group["previous_round_id"])
        self.assertEqual(group["metric"], "auc")
        self.assertEqual(group["paths"], ["results/a.csv", "results/b.csv"])
        self.assertEqual(
            {source["round_id"] for source in group["sources"]}, {"5"}
        )
        self.assertEqual(
            {source["previous_round_id"] for source in group["sources"]}, {None}
        )
        self.assertEqual(
            [source["path"] for source in group["sources"]],
            ["results/a.csv", "results/b.csv"],
        )

    def test_long_format_caveat_controls(self):
        flagged = group_related_result_observations(
            [
                observation(
                    "results/long_a.csv",
                    metric="value",
                    row_key="statistic=mean",
                    before=0.8,
                    after=0.9,
                ),
                observation(
                    "results/long_b.csv",
                    metric="value",
                    row_key="statistic=median",
                    before=0.8,
                    after=0.9,
                ),
            ]
        )
        group = flagged["groups"][0]
        self.assertTrue(group["long_format"])
        self.assertIn("long-format", group["note"])
        self.assertIn("row_key 不同", group["note"])
        self.assertIn("metric='value'", group["note"])
        self.assertTrue(group["note"].startswith(OBSERVATION_LINKING_NOTE))
        self.assertEqual(flagged["meta"]["long_format_groups"], 1)
        self.assertTrue(
            any("long-format" in line for line in flagged["limitations"])
        )

        same_row_key = group_related_result_observations(
            [
                observation(
                    "results/long_a.csv",
                    metric="value",
                    row_key="statistic=mean",
                    before=0.8,
                    after=0.9,
                ),
                observation(
                    "results/long_b.csv",
                    metric="value",
                    row_key="statistic=mean",
                    before=0.8,
                    after=0.9,
                ),
            ]
        )
        same_group = same_row_key["groups"][0]
        self.assertFalse(same_group["long_format"])
        self.assertEqual(same_group["note"], OBSERVATION_LINKING_NOTE)
        self.assertEqual(same_row_key["meta"]["long_format_groups"], 0)
        self.assertFalse(
            any("long-format" in line for line in same_row_key["limitations"])
        )

        other_metric = group_related_result_observations(
            [
                observation(
                    "results/a.csv",
                    metric="estimate",
                    row_key="statistic=mean",
                    before=0.8,
                    after=0.9,
                ),
                observation(
                    "results/b.csv",
                    metric="estimate",
                    row_key="statistic=median",
                    before=0.8,
                    after=0.9,
                ),
            ]
        )
        other_group = other_metric["groups"][0]
        self.assertFalse(other_group["long_format"])
        self.assertEqual(other_group["note"], OBSERVATION_LINKING_NOTE)

        # The resolved metric (not the raw field) drives the long-format flag.
        resolved_metric = group_related_result_observations(
            [
                observation(
                    "results/a.csv",
                    metric="value",
                    field="AUC",
                    row_key="statistic=mean",
                    before=0.8,
                    after=0.9,
                ),
                observation(
                    "results/b.csv",
                    metric="value",
                    field="AUC",
                    row_key="statistic=median",
                    before=0.8,
                    after=0.9,
                ),
            ]
        )
        self.assertTrue(resolved_metric["groups"][0]["long_format"])

    def test_cross_format_metrics_group_but_states_stay_separate(self):
        cross = [
            observation(
                "results/main.csv",
                metric="auc",
                field="AUC",
                original_field="AUC",
                format="csv",
                source="table_changes",
                row_key="model=A",
                locator="row=3",
                before=0.7,
                after=0.75,
                before_text="0.70",
                after_text="0.75",
            ),
            observation(
                "results/robust.json",
                metric="auc",
                field="auc",
                original_field="auc",
                format="json",
                source="json_result",
                row_key="",
                locator="pointer=/metrics/auc",
                pointer="/metrics/auc",
                before=0.7,
                after=0.75,
                before_state="numeric",
                after_state="numeric",
                before_text="0.70",
                after_text="0.75",
            ),
            observation(
                "results/summary.md",
                metric="auc",
                field="AUC (test)",
                original_field="AUC (test)",
                format="markdown",
                source="markdown_table",
                row_key="model=A",
                locator="line=8",
                before=0.7,
                after=0.75,
                before_text="0.70",
                after_text="0.75",
            ),
        ]
        result, group = single_group(cross)
        self.assertEqual(group["metric"], "auc")
        self.assertEqual(group["field"], "auc")
        self.assertEqual(group["paths"], ["results/main.csv", "results/robust.json", "results/summary.md"])
        self.assertEqual(group["path_count"], 3)
        self.assertEqual(group["source_count"], 3)
        self.assertEqual(group["direction"], "increased")
        self.assertFalse(group["long_format"])
        self.assertEqual(group["note"], OBSERVATION_LINKING_NOTE)
        self.assertEqual(
            [source["format"] for source in group["sources"]],
            ["csv", "json", "markdown"],
        )
        self.assertEqual(
            [source["source"] for source in group["sources"]],
            ["table_changes", "json_result", "markdown_table"],
        )
        self.assertEqual(
            [source["original_field"] for source in group["sources"]],
            ["AUC", "auc", "AUC (test)"],
        )
        self.assertEqual(group["sources"][1]["pointer"], "/metrics/auc")
        self.assertEqual(result["meta"]["multi_path_groups"], 1)

        # Cross-format removal: CSV numeric->empty and JSON numeric->missing
        # have different state pairs, so they never merge even with the same
        # metric and before value.
        state_split = [
            observation(
                "results/main.csv",
                format="csv",
                source="table_changes",
                before=0.7,
                after="",
                after_state="empty",
                after_text="",
            ),
            observation(
                "results/appendix.csv",
                format="csv",
                source="table_changes",
                before=0.7,
                after="",
                after_state="empty",
                after_text="",
            ),
            observation(
                "results/robust.json",
                format="json",
                source="json_result",
                before=0.7,
                after=None,
                after_state="missing",
                after_text="NA",
                locator="pointer=/metrics/auc",
            ),
            observation(
                "results/extra.json",
                format="json",
                source="json_result",
                before=0.7,
                after=None,
                after_state="missing",
                after_text="NA",
                locator="pointer=/metrics/auc",
            ),
        ]
        split_result = group_related_result_observations(state_split)
        self.assertEqual(len(split_result["groups"]), 2)
        empty_group, missing_group = split_result["groups"]
        self.assertEqual(empty_group["after_state"], "empty")
        self.assertEqual(missing_group["after_state"], "missing")
        self.assertEqual(empty_group["direction"], "removed")
        self.assertEqual(missing_group["direction"], "removed")
        self.assertEqual(
            empty_group["paths"], ["results/appendix.csv", "results/main.csv"]
        )
        self.assertEqual(
            missing_group["paths"], ["results/extra.json", "results/robust.json"]
        )
        self.assertEqual(empty_group["path_count"], 2)
        self.assertEqual(missing_group["path_count"], 2)
        self.assertNotEqual(empty_group["group_id"], missing_group["group_id"])
        for source in empty_group["sources"]:
            self.assertEqual(source["format"], "csv")
            self.assertEqual(source["after"], "")
        for source in missing_group["sources"]:
            self.assertEqual(source["format"], "json")
            self.assertIsNone(source["after"])
        split_meta = split_result["meta"]
        self.assertEqual(split_meta["multi_path_groups"], 2)
        self.assertEqual(split_meta["direction_counts"]["removed"], 2)
        self.assertEqual(split_meta["grouped_source_count"], 4)


class ObservationCapsOrderingAndHashTests(unittest.TestCase):
    def test_caps_truncate_groups_and_sources(self):
        entries = []
        add_group(
            entries,
            metric="alpha",
            before=0.1,
            after=0.2,
            paths=["g1/a.csv", "g1/b.csv", "g1/c.csv"],
        )
        add_group(
            entries,
            metric="beta",
            before=0.1,
            after=0.2,
            paths=["g2/a.csv", "g2/b.csv"],
        )
        add_group(
            entries,
            metric="gamma",
            before=0.1,
            after=0.2,
            paths=["g3/a.csv", "g3/b.csv"],
        )
        full = group_related_result_observations(entries)
        self.assertEqual(
            [group["metric"] for group in full["groups"]],
            ["alpha", "beta", "gamma"],
        )
        full_alpha = full["groups"][0]
        self.assertEqual(full_alpha["path_count"], 3)
        self.assertEqual(full_alpha["source_count"], 3)
        self.assertEqual(
            [source["path"] for source in full_alpha["sources"]],
            ["g1/a.csv", "g1/b.csv", "g1/c.csv"],
        )
        self.assertFalse(full_alpha["sources_truncated"])
        self.assertEqual(full_alpha["sources_omitted"], 0)

        limited_sources = group_related_result_observations(
            entries, max_sources=2
        )
        alpha = limited_sources["groups"][0]
        self.assertEqual(alpha["source_count"], 3)
        self.assertEqual(alpha["path_count"], 3)
        self.assertEqual(
            alpha["paths"], ["g1/a.csv", "g1/b.csv", "g1/c.csv"]
        )
        self.assertEqual(
            [source["path"] for source in alpha["sources"]],
            ["g1/a.csv", "g1/b.csv"],
        )
        self.assertTrue(alpha["sources_truncated"])
        self.assertEqual(alpha["sources_omitted"], 1)
        self.assertEqual(alpha["group_id"], full_alpha["group_id"])
        meta = limited_sources["meta"]
        self.assertEqual(meta["sources_in_kept_groups"], 7)
        self.assertEqual(meta["sources_emitted"], 6)
        self.assertEqual(meta["sources_omitted"], 1)
        self.assertTrue(meta["sources_truncated"])
        self.assertTrue(meta["truncated"])
        self.assertEqual(meta["sources_truncated_groups"], 1)
        self.assertEqual(meta["sources_in_omitted_groups"], 0)
        self.assertTrue(
            any("max_sources=2" in line for line in limited_sources["limitations"])
        )
        self.assertFalse(full["meta"]["sources_truncated"])
        self.assertEqual(full["meta"]["sources_emitted"], 7)
        self.assertEqual(full["meta"]["sources_omitted"], 0)

        limited_groups = group_related_result_observations(
            entries, max_groups=2
        )
        self.assertEqual(
            [group["metric"] for group in limited_groups["groups"]],
            ["alpha", "beta"],
        )
        self.assertEqual(
            [group["group_id"] for group in limited_groups["groups"]],
            [group["group_id"] for group in full["groups"][:2]],
        )
        gmeta = limited_groups["meta"]
        self.assertEqual(gmeta["groups_before_cap"], 3)
        self.assertEqual(gmeta["groups_kept"], 2)
        self.assertEqual(gmeta["groups_omitted"], 1)
        self.assertTrue(gmeta["groups_truncated"])
        self.assertTrue(gmeta["truncated"])
        self.assertEqual(gmeta["sources_in_kept_groups"], 5)
        self.assertEqual(gmeta["sources_in_omitted_groups"], 2)
        self.assertEqual(gmeta["sources_emitted"], 5)
        self.assertTrue(
            any("max_groups=2" in line for line in limited_groups["limitations"])
        )

        zero_groups = group_related_result_observations(entries, max_groups=0)
        self.assertEqual(zero_groups["groups"], [])
        zmeta = zero_groups["meta"]
        self.assertEqual(zmeta["groups_before_cap"], 3)
        self.assertEqual(zmeta["groups_kept"], 0)
        self.assertEqual(zmeta["groups_omitted"], 3)
        self.assertTrue(zmeta["groups_truncated"])
        self.assertTrue(zmeta["truncated"])
        self.assertEqual(zmeta["sources_in_omitted_groups"], 7)
        self.assertEqual(zmeta["sources_emitted"], 0)
        self.assertTrue(
            any("max_groups=0" in line for line in zero_groups["limitations"])
        )

        zero_sources = group_related_result_observations(entries, max_sources=0)
        self.assertEqual(len(zero_sources["groups"]), 3)
        first = zero_sources["groups"][0]
        self.assertEqual(first["sources"], [])
        self.assertEqual(first["source_count"], 3)
        self.assertEqual(first["path_count"], 3)
        self.assertEqual(first["paths"], ["g1/a.csv", "g1/b.csv", "g1/c.csv"])
        self.assertTrue(first["sources_truncated"])
        self.assertEqual(first["sources_omitted"], 3)
        self.assertEqual(first["group_id"], full_alpha["group_id"])
        smeta = zero_sources["meta"]
        self.assertEqual(smeta["sources_emitted"], 0)
        self.assertEqual(smeta["sources_omitted"], 7)
        self.assertTrue(smeta["sources_truncated"])
        self.assertTrue(smeta["truncated"])
        self.assertEqual(smeta["sources_truncated_groups"], 3)
        self.assertTrue(
            any("max_sources=0" in line for line in zero_sources["limitations"])
        )

    def test_invalid_caps_raise_value_error(self):
        entries = [observation("results/a.csv"), observation("results/b.csv")]
        for bad in (-1, 1.5, "2", True, None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    group_related_result_observations(entries, max_groups=bad)
                with self.assertRaises(ValueError):
                    group_related_result_observations(entries, max_sources=bad)
        self.assertEqual(
            group_related_result_observations(entries, max_groups=0)["groups"],
            [],
        )
        self.assertEqual(
            group_related_result_observations(entries, max_sources=0)["groups"][0]["sources"],
            [],
        )

    def test_group_ordering_is_deterministic_with_none_values(self):
        entries = []
        add_group(
            entries,
            metric="alpha",
            before=0.0,
            after=1.0,
            paths=["a1/a.csv", "a1/b.csv", "a1/c.csv"],
        )
        add_group(
            entries,
            metric="alpha",
            before=-1.0,
            after=None,
            after_state="missing",
            paths=["b1/a.csv", "b1/b.csv"],
        )
        add_group(
            entries,
            metric="alpha",
            before=None,
            after=2.0,
            before_state="missing",
            paths=["c1/a.csv", "c1/b.csv"],
        )
        add_group(
            entries,
            metric="alpha",
            before=0.0,
            after=2.0,
            paths=["d1/a.csv", "d1/b.csv"],
        )
        add_group(
            entries,
            metric="beta",
            before=0.0,
            after=1.0,
            paths=["e1/a.csv", "e1/b.csv"],
        )
        add_group(
            entries,
            metric="alpha",
            before=-2.0,
            after=None,
            after_state="absent",
            paths=["f1/a.csv", "f1/b.csv"],
        )
        result = group_related_result_observations(entries)
        self.assertEqual(
            [
                (
                    group["metric"],
                    group["before"],
                    group["after"],
                    group["before_state"],
                    group["after_state"],
                    group["paths"],
                )
                for group in result["groups"]
            ],
            [
                ("alpha", 0.0, 1.0, "numeric", "numeric", ["a1/a.csv", "a1/b.csv", "a1/c.csv"]),
                ("alpha", None, 2.0, "missing", "numeric", ["c1/a.csv", "c1/b.csv"]),
                ("alpha", -2.0, None, "numeric", "absent", ["f1/a.csv", "f1/b.csv"]),
                ("alpha", -1.0, None, "numeric", "missing", ["b1/a.csv", "b1/b.csv"]),
                ("alpha", 0.0, 2.0, "numeric", "numeric", ["d1/a.csv", "d1/b.csv"]),
                ("beta", 0.0, 1.0, "numeric", "numeric", ["e1/a.csv", "e1/b.csv"]),
            ],
        )
        self.assertEqual(
            [group["path_count"] for group in result["groups"]],
            [3, 2, 2, 2, 2, 2],
        )
        self.assertEqual(
            [group["direction"] for group in result["groups"]],
            ["increased", "added", "removed", "removed", "increased", "increased"],
        )
        self.assertEqual(
            group_related_result_observations(list(reversed(entries))), result
        )

    def test_group_id_is_stable_across_order_paths_and_caps(self):
        base = [
            observation(
                "results/a.csv",
                before=0.25,
                after=0.5,
                before_text="0.25",
                after_text="0.50",
            ),
            observation(
                "results/b.csv",
                before=0.25,
                after=0.5,
                before_text="0.25",
                after_text="0.50",
            ),
            observation(
                "results/c.csv",
                metric="std_error",
                before=0.1,
                after=0.2,
            ),
            observation(
                "results/d.csv",
                metric="std_error",
                before=0.1,
                after=0.2,
            ),
        ]
        result = group_related_result_observations(base)
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual(group_related_result_observations(base), result)
        self.assertEqual(
            group_related_result_observations(list(reversed(base))), result
        )
        group_id = result["groups"][0]["group_id"]
        self.assertRegex(group_id, GROUP_ID_RE)

        with_third_path = base + [
            observation(
                "results/z.csv",
                before=0.25,
                after=0.5,
                before_text="0.25",
                after_text="0.50",
            )
        ]
        coefficient_group = [
            group
            for group in group_related_result_observations(with_third_path)["groups"]
            if group["metric"] == "auc"
        ][0]
        self.assertEqual(coefficient_group["group_id"], group_id)
        self.assertEqual(coefficient_group["path_count"], 3)

        capped = group_related_result_observations(base, max_sources=1)
        self.assertEqual(capped["groups"][0]["group_id"], group_id)
        self.assertTrue(capped["groups"][0]["sources_truncated"])

        other_paths = [
            observation("results/x.csv", before=0.25, after=0.5),
            observation("results/y.csv", before=0.25, after=0.5),
        ]
        other_group = group_related_result_observations(other_paths)["groups"][0]
        self.assertEqual(other_group["group_id"], group_id)

        # The id changes when the round scope, metric or anchor values change.
        variants = [
            [
                observation("results/a.csv", round_id="03", before=0.25, after=0.5),
                observation("results/b.csv", round_id="03", before=0.25, after=0.5),
            ],
            [
                observation("results/a.csv", previous_round_id="00", before=0.25, after=0.5),
                observation("results/b.csv", previous_round_id="00", before=0.25, after=0.5),
            ],
            [
                observation("results/a.csv", previous_round_id=None, before=0.25, after=0.5),
                observation("results/b.csv", previous_round_id=None, before=0.25, after=0.5),
            ],
            [
                observation("results/a.csv", metric="other", before=0.25, after=0.5),
                observation("results/b.csv", metric="other", before=0.25, after=0.5),
            ],
            [
                observation("results/a.csv", before=0.26, after=0.5),
                observation("results/b.csv", before=0.26, after=0.5),
            ],
            [
                observation("results/a.csv", before=0.25, after=0.51),
                observation("results/b.csv", before=0.25, after=0.51),
            ],
        ]
        for variant in variants:
            variant_groups = group_related_result_observations(variant)["groups"]
            self.assertEqual(len(variant_groups), 1)
            self.assertNotEqual(variant_groups[0]["group_id"], group_id)

    def test_group_id_includes_lifecycle_states(self):
        def group_id(entries):
            result = group_related_result_observations(entries)
            self.assertEqual(len(result["groups"]), 1)
            return result["groups"][0]["group_id"]

        removal_ids = {
            "missing": group_id(
                [
                    observation("a.csv", before=0.5, after=None, after_state="missing"),
                    observation("b.csv", before=0.5, after=None, after_state="missing"),
                ]
            ),
            "absent": group_id(
                [
                    observation("a.csv", before=0.5, after=None, after_state="absent"),
                    observation("b.csv", before=0.5, after=None, after_state="absent"),
                ]
            ),
            "empty": group_id(
                [
                    observation("a.csv", before=0.5, after="", after_state="empty"),
                    observation("b.csv", before=0.5, after="", after_state="empty"),
                ]
            ),
        }
        self.assertEqual(len(set(removal_ids.values())), 3)
        self.assertTrue(all(GROUP_ID_RE.match(value) for value in removal_ids.values()))

        numeric_pair = group_id(
            [
                observation("a.csv", before=0.5, after=0.5),
                observation("b.csv", before=0.5, after=0.5),
            ]
        )
        removal = removal_ids["missing"]
        self.assertNotEqual(numeric_pair, removal)

        addition_ids = {
            "missing": group_id(
                [
                    observation("a.csv", before=None, after=0.5, before_state="missing"),
                    observation("b.csv", before=None, after=0.5, before_state="missing"),
                ]
            ),
            "empty": group_id(
                [
                    observation("a.csv", before="", after=0.5, before_state="empty"),
                    observation("b.csv", before="", after=0.5, before_state="empty"),
                ]
            ),
            "absent": group_id(
                [
                    observation("a.csv", before=None, after=0.5, before_state="absent"),
                    observation("b.csv", before=None, after=0.5, before_state="absent"),
                ]
            ),
            "non_numeric": group_id(
                [
                    observation("a.csv", before="pending", after=0.5),
                    observation("b.csv", before="pending", after=0.5),
                ]
            ),
        }
        self.assertEqual(len(set(addition_ids.values())), 4)
        self.assertTrue(
            all(GROUP_ID_RE.match(value) for value in addition_ids.values())
        )
        self.assertNotIn(numeric_pair, set(addition_ids.values()))
        self.assertNotIn(removal, set(addition_ids.values()))

        modified_text = group_id(
            [
                observation("a.csv", before=0.5, after="pending"),
                observation("b.csv", before=0.5, after="pending"),
            ]
        )
        self.assertNotEqual(modified_text, numeric_pair)
        self.assertNotEqual(modified_text, removal)
        self.assertNotIn(modified_text, set(addition_ids.values()))


class ObservationPreservationAndValidationTests(unittest.TestCase):
    def test_input_is_not_mutated_and_output_is_a_copy(self):
        entries = [
            observation(
                "results/a.csv",
                before_text="0.25",
                after_text="0.50",
                key_columns=["dataset"],
                extra={"note": "keep", "nested": {"x": [1, 2]}},
            ),
            observation(
                "results/b.csv",
                before_text="0.25",
                after_text="0.50",
                key_columns=["dataset"],
            ),
        ]
        snapshot = copy.deepcopy(entries)
        result = group_related_result_observations(entries, max_sources=1)
        self.assertEqual(entries, snapshot)
        emitted = result["groups"][0]["sources"][0]
        emitted["key_columns"].append("mutated")
        emitted["extra"]["nested"]["x"].append(3)
        emitted["path"] = "changed.csv"
        emitted["before"] = 99.0
        emitted["before_text"] = "changed"
        self.assertEqual(entries, snapshot)
        self.assertEqual(entries[0]["key_columns"], ["dataset"])
        self.assertEqual(entries[0]["extra"]["nested"]["x"], [1, 2])
        self.assertEqual(entries[0]["path"], "results/a.csv")
        self.assertEqual(entries[0]["before"], 0.5)

    def test_output_is_json_safe(self):
        entries = [
            observation(
                "results/a.csv",
                before_text="0.25",
                after_text="0.50",
                weird_tuple=(1, "x"),
                weird_set={"b", "a"},
                nan_extra=float("nan"),
                inf_extra=float("inf"),
                extra={"note": "keep", "nested": {"x": [1, 2]}},
            ),
            observation(
                "results/b.csv",
                before_text="0.25",
                after_text="0.50",
            ),
            None,
            observation("bad/nan.csv", before=float("nan"), after=0.5),
            observation("bad/inf.csv", before=float("inf"), after=0.5),
        ]
        result = group_related_result_observations(
            entries, max_groups=5, max_sources=5
        )
        encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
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
        self.assertEqual(source_a["extra"], {"note": "keep", "nested": {"x": [1, 2]}})
        meta = result["meta"]
        self.assertEqual(meta["skipped"]["non_mapping"], 1)
        self.assertEqual(meta["skipped"]["invalid_values"], 2)
        self.assertEqual(meta["grouped_source_count"], 2)

    def test_empty_and_malformed_inputs(self):
        for value in ([], (), None, "not-a-list", 42):
            with self.subTest(value=value):
                result = group_related_result_observations(value)
                self.assertEqual(result["version"], LINKING_VERSION)
                self.assertEqual(result["groups"], [])
                self.assertEqual(result["meta"]["input_count"], 0)
                self.assertEqual(result["meta"]["eligible_source_count"], 0)
                self.assertEqual(result["meta"]["grouped_source_count"], 0)
                self.assertEqual(result["meta"]["skipped_count"], 0)
                self.assertEqual(
                    set(result["meta"]["skipped"]),
                    set(OBSERVATION_SKIPPED_REASONS),
                )
                self.assertTrue(
                    all(count == 0 for count in result["meta"]["skipped"].values())
                )
                self.assertEqual(result["meta"]["multi_path_groups"], 0)
                self.assertEqual(result["meta"]["groups_before_cap"], 0)
                self.assertEqual(
                    result["meta"]["direction_counts"],
                    {direction: 0 for direction in OBSERVATION_DIRECTIONS},
                )
                self.assertEqual(result["meta"]["from_non_numeric_groups"], 0)
                self.assertEqual(result["meta"]["to_non_numeric_groups"], 0)
                self.assertTrue(result["limitations"])
                self.assertTrue(
                    all(
                        isinstance(line, str) and line
                        for line in result["limitations"]
                    )
                )
                json.dumps(result, ensure_ascii=False, allow_nan=False)

        single = group_related_result_observations(
            observation("results/a.csv")
        )
        self.assertEqual(single["meta"]["input_count"], 1)
        self.assertEqual(single["meta"]["eligible_source_count"], 1)
        self.assertEqual(single["groups"], [])
        self.assertEqual(single["meta"]["single_path_groups_ignored"], 1)
        self.assertEqual(single["meta"]["single_path_sources_ignored"], 1)

        generator = (
            entry
            for entry in [
                observation("results/a.csv"),
                observation("results/b.csv"),
            ]
        )
        result = group_related_result_observations(generator)
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(result["groups"][0]["source_count"], 2)

    def test_skip_reasons_and_counts_for_malformed_entries(self):
        no_round = observation("bad/no_round.csv")
        del no_round["round_id"]
        no_path = observation()
        del no_path["path"]
        no_metric = observation()
        del no_metric["metric"]

        entries = [
            # non_mapping: 4
            None,
            "text",
            ["nested"],
            42,
            # missing_round_id: 4
            no_round,
            observation("bad/blank_round.csv", round_id="   "),
            observation("bad/bool_round.csv", round_id=True),
            observation("bad/float_round.csv", round_id=1.5),
            # invalid_previous_round_id: 3
            observation("bad/prev_list.csv", previous_round_id=["01"]),
            observation("bad/prev_bool.csv", previous_round_id=True),
            observation("bad/prev_float.csv", previous_round_id=1.5),
            # missing_path: 3
            no_path,
            observation(path="   "),
            observation(path=123),
            # missing_metric: 4
            no_metric,
            observation(metric="   "),
            observation(metric=None, field=123),
            observation(metric=42, field="  "),
            # invalid_values: 6
            observation("bad/numeric_none.csv", before=None, before_state="numeric"),
            observation("bad/numeric_string.csv", before="0.5", before_state="numeric"),
            observation("bad/unknown_state.csv", before_state="present"),
            observation("bad/state_type.csv", before_state=1),
            observation("bad/nan.csv", before=float("nan")),
            observation("bad/inf.csv", after=float("inf"), after_state="numeric"),
            # unsupported_transition: 4
            observation("bad/text_text.csv", before="pending", after="pending"),
            observation("bad/none_none.csv", before=None, after=None),
            observation("bad/empty_missing.csv", before="", after=None),
            observation("bad/na_empty.csv", before="NA", after=""),
            # valid group: 2
            observation("good/a.csv"),
            observation("good/b.csv"),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(
            result["groups"][0]["paths"], ["good/a.csv", "good/b.csv"]
        )
        meta = result["meta"]
        self.assertEqual(meta["input_count"], 30)
        self.assertEqual(meta["eligible_source_count"], 2)
        self.assertEqual(meta["grouped_source_count"], 2)
        self.assertEqual(meta["skipped_count"], 28)
        self.assertEqual(
            meta["skipped"],
            {
                "non_mapping": 4,
                "missing_round_id": 4,
                "invalid_previous_round_id": 3,
                "missing_path": 3,
                "missing_metric": 4,
                "invalid_values": 6,
                "unsupported_transition": 4,
            },
        )
        self.assertEqual(meta["multi_path_groups"], 1)
        self.assertEqual(meta["groups_before_cap"], 1)
        self.assertTrue(
            any("共有 28 条输入未参与分组" in line for line in result["limitations"])
        )
        self.assertTrue(
            any("其中 4 条两侧均非 numeric" in line for line in result["limitations"])
        )

    def test_state_inference_and_explicit_state_override(self):
        entries = [
            # Strings are never parsed as numbers: "0.5" and True are
            # non_numeric, grouped as an addition from non-numeric text.
            observation("auc/a.csv", before="0.5", after=0.75, before_text="0.5"),
            observation("auc/b.csv", before="0.5", after=0.75, before_text="0.5"),
            observation("auc/c.csv", before=True, after=0.75),
            observation("auc/d.csv", before=True, after=0.75),
            # int/float -> numeric, normalized to floats.
            observation("num/a.csv", metric="num", before=1, after=2),
            observation("num/b.csv", metric="num", before=1, after=2),
            # None -> missing, "" -> empty, whitespace -> empty.
            observation("miss/a.csv", metric="miss", before=None, after=0.5),
            observation("miss/b.csv", metric="miss", before=None, after=0.5),
            observation("emp/a.csv", metric="emp", before="", after=0.5),
            observation("emp/b.csv", metric="emp", before="", after=0.5),
            observation(
                "space/a.csv",
                metric="space",
                before="   ",
                after=0.5,
                before_text="   ",
            ),
            observation(
                "space/b.csv",
                metric="space",
                before="   ",
                after=0.5,
                before_text="   ",
            ),
            # Explicit states are normalized (case/whitespace) and override
            # inference; a blank explicit state is treated as omitted.
            observation(
                "upper/a.csv",
                metric="upper",
                before=0.5,
                after=0.75,
                before_state=" NUMERIC ",
            ),
            observation(
                "upper/b.csv",
                metric="upper",
                before=0.5,
                after=0.75,
                before_state="numeric",
            ),
            observation(
                "blankstate/a.csv",
                metric="blankstate",
                before=0.5,
                after=0.75,
                before_state="",
            ),
            observation(
                "blankstate/b.csv",
                metric="blankstate",
                before=0.5,
                after=0.75,
                before_state="   ",
            ),
            # A boolean after value is non_numeric -> modified, not removed.
            observation(
                "boolafter/a.csv",
                metric="boolafter",
                before=0.5,
                after=True,
                after_text="True",
            ),
            observation(
                "boolafter/b.csv",
                metric="boolafter",
                before=0.5,
                after=True,
                after_text="True",
            ),
            # Non-finite raw numbers are malformed, not non-numeric text.
            observation("nan/a.csv", metric="nan", before=float("nan"), after=0.5),
            observation("nan/b.csv", metric="nan", before=float("nan"), after=0.5),
        ]
        result = group_related_result_observations(entries)
        by_metric = {group["metric"]: group for group in result["groups"]}
        self.assertEqual(len(result["groups"]), 8)
        self.assertEqual(
            set(by_metric),
            {
                "auc",
                "num",
                "miss",
                "emp",
                "space",
                "upper",
                "blankstate",
                "boolafter",
            },
        )
        auc = by_metric["auc"]
        self.assertEqual(auc["before_state"], "non_numeric")
        self.assertEqual(auc["after_state"], "numeric")
        self.assertIsNone(auc["before"])
        self.assertEqual(auc["after"], 0.75)
        self.assertEqual(auc["direction"], "added")
        self.assertEqual(auc["path_count"], 4)
        self.assertEqual(auc["source_count"], 4)
        self.assertEqual(auc["before_text"], "0.5")
        self.assertEqual(
            [source["before"] for source in auc["sources"]],
            ["0.5", "0.5", True, True],
        )
        self.assertEqual(
            [source["before_text"] for source in auc["sources"]],
            ["0.5", "0.5", "True", "True"],
        )

        num = by_metric["num"]
        self.assertEqual(num["before"], 1.0)
        self.assertEqual(num["after"], 2.0)
        self.assertIsInstance(num["before"], float)
        self.assertIsInstance(num["after"], float)
        self.assertEqual(num["before_state"], "numeric")
        self.assertEqual(num["after_state"], "numeric")
        self.assertEqual(num["direction"], "increased")

        self.assertEqual(by_metric["miss"]["before_state"], "missing")
        self.assertEqual(by_metric["miss"]["direction"], "added")
        self.assertIsNone(by_metric["miss"]["before"])
        self.assertEqual(by_metric["emp"]["before_state"], "empty")
        self.assertEqual(by_metric["emp"]["direction"], "added")
        self.assertEqual(by_metric["space"]["before_state"], "empty")
        self.assertEqual(by_metric["space"]["before_text"], "   ")

        self.assertEqual(by_metric["upper"]["before_state"], "numeric")
        self.assertEqual(by_metric["upper"]["direction"], "increased")
        self.assertEqual(by_metric["blankstate"]["before_state"], "numeric")
        self.assertEqual(by_metric["blankstate"]["direction"], "increased")

        boolafter = by_metric["boolafter"]
        self.assertEqual(boolafter["before_state"], "numeric")
        self.assertEqual(boolafter["after_state"], "non_numeric")
        self.assertIsNone(boolafter["after"])
        self.assertEqual(boolafter["after_text"], "True")
        self.assertEqual(boolafter["direction"], "modified")

        meta = result["meta"]
        self.assertEqual(meta["input_count"], 20)
        self.assertEqual(meta["eligible_source_count"], 18)
        self.assertEqual(meta["grouped_source_count"], 18)
        self.assertEqual(meta["skipped_count"], 2)
        self.assertEqual(meta["skipped"]["invalid_values"], 2)
        self.assertEqual(meta["multi_path_groups"], 8)
        self.assertEqual(
            meta["direction_counts"],
            {
                "added": 4,
                "decreased": 0,
                "increased": 3,
                "modified": 1,
                "removed": 0,
                "unchanged": 0,
            },
        )
        self.assertEqual(meta["from_non_numeric_groups"], 1)
        self.assertEqual(meta["to_non_numeric_groups"], 1)

    def test_meta_counts_are_consistent_with_mixed_inputs(self):
        entries = [
            observation("g/a.csv", metric="coef", before=0.1, after=0.2),
            observation("g/b.csv", metric="coef", before=0.1, after=0.2),
            observation(
                "solo/c.csv",
                metric="coef",
                before=0.3,
                after=0.4,
                row_key="term=one",
                locator="row=2",
            ),
            observation(
                "solo/c.csv",
                metric="coef",
                before=0.3,
                after=0.4,
                row_key="term=two",
                locator="row=3",
            ),
            observation("g/bad.csv", metric="coef", before=float("nan"), after=0.2),
            observation("g/none.csv", metric="coef", before=None, after=None),
            None,
        ]
        result = group_related_result_observations(entries)
        meta = result["meta"]
        self.assertEqual(meta["input_count"], 7)
        self.assertEqual(meta["eligible_source_count"], 4)
        self.assertEqual(meta["grouped_source_count"], 2)
        self.assertEqual(meta["ungrouped_source_count"], 2)
        self.assertEqual(meta["skipped_count"], 3)
        self.assertEqual(meta["skipped"]["invalid_values"], 1)
        self.assertEqual(meta["skipped"]["unsupported_transition"], 1)
        self.assertEqual(meta["skipped"]["non_mapping"], 1)
        self.assertEqual(
            meta["eligible_source_count"],
            meta["grouped_source_count"] + meta["ungrouped_source_count"],
        )
        self.assertEqual(
            meta["input_count"],
            meta["eligible_source_count"] + meta["skipped_count"],
        )
        self.assertEqual(meta["clusters_before_path_filter"], 2)
        self.assertEqual(meta["multi_path_groups"], 1)
        self.assertEqual(meta["single_path_groups_ignored"], 1)
        self.assertEqual(meta["single_path_sources_ignored"], 2)
        self.assertEqual(
            meta["clusters_before_path_filter"],
            meta["multi_path_groups"] + meta["single_path_groups_ignored"],
        )
        self.assertEqual(meta["long_format_groups"], 0)
        self.assertEqual(meta["groups_before_cap"], 1)
        self.assertEqual(meta["groups_kept"], 1)
        self.assertEqual(meta["groups_omitted"], 0)
        self.assertEqual(
            meta["groups_before_cap"],
            meta["groups_kept"] + meta["groups_omitted"],
        )
        self.assertFalse(meta["groups_truncated"])
        self.assertEqual(meta["sources_in_kept_groups"], 2)
        self.assertEqual(meta["sources_emitted"], 2)
        self.assertEqual(meta["sources_omitted"], 0)
        self.assertEqual(
            meta["sources_in_kept_groups"],
            meta["sources_emitted"] + meta["sources_omitted"],
        )
        self.assertFalse(meta["sources_truncated"])
        self.assertFalse(meta["truncated"])
        self.assertEqual(meta["sources_truncated_groups"], 0)
        self.assertEqual(meta["sources_in_omitted_groups"], 0)
        self.assertEqual(meta["direction_counts"]["increased"], 1)
        self.assertEqual(result["groups"][0]["paths"], ["g/a.csv", "g/b.csv"])
        self.assertTrue(
            any("共有 3 条输入未参与分组" in line for line in result["limitations"])
        )
        self.assertTrue(
            any("其中 1 条两侧均非 numeric" in line for line in result["limitations"])
        )
        self.assertTrue(
            any("另有 1 个候选簇仅涉及 1 个 path" in line for line in result["limitations"])
        )
        json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_candidate_boundary_is_kept_for_all_group_kinds(self):
        entries = [
            observation(
                "experiments/sim_a/results.csv",
                metric="estimate",
                before=0.1,
                after=0.2,
                before_text="0.100",
                after_text="0.200",
                locator="row=4",
            ),
            observation(
                "experiments/sim_b/results.csv",
                metric="estimate",
                before=0.1,
                after=0.2,
                before_text="0.100",
                after_text="0.200",
                locator="row=7",
            ),
            observation(
                "experiments/sim_a/results.csv",
                metric="empty_cell",
                before=0.4,
                after=None,
                after_state="empty",
                after_text="",
                locator="row=5",
            ),
            observation(
                "experiments/sim_b/results.csv",
                metric="empty_cell",
                before=0.4,
                after=None,
                after_state="empty",
                after_text="",
                locator="row=8",
            ),
            observation(
                "experiments/sim_a/results.csv",
                metric="new_value",
                before=None,
                after=0.6,
                before_state="absent",
                locator="row=6",
            ),
            observation(
                "experiments/sim_b/results.csv",
                metric="new_value",
                before=None,
                after=0.6,
                before_state="absent",
                locator="row=9",
            ),
        ]
        result = group_related_result_observations(entries)
        self.assertEqual(len(result["groups"]), 3)
        self.assertEqual(
            {group["metric"] for group in result["groups"]},
            {"estimate", "empty_cell", "new_value"},
        )
        for group in result["groups"]:
            self.assertIs(group["candidate"], True)
            self.assertIn(OBSERVATION_LINKING_NOTE_ZH, group["note"])
            self.assertIn(OBSERVATION_LINKING_NOTE_EN, group["note"])
            self.assertIn("独立实验", group["note"])
            self.assertIn("仅候选", group["note"])
            self.assertIn("未确认同源", group["note"])
            self.assertNotIn("confirmed_same_source", group)
            self.assertEqual(
                group["paths"],
                [
                    "experiments/sim_a/results.csv",
                    "experiments/sim_b/results.csv",
                ],
            )
            self.assertEqual(len(group["sources"]), 2)
        notes = {
            group["metric"]: group["note"] for group in result["groups"]
        }
        self.assertEqual(notes["estimate"], OBSERVATION_LINKING_NOTE)
        self.assertIn("removed", notes["empty_cell"])
        self.assertIn("added", notes["new_value"])
        joined = " ".join(result["limitations"])
        self.assertIn("未确认同源", joined)
        self.assertIn("仅当至少一侧为 numeric", joined)
        self.assertIn("至少需要 2 个不同 path", joined)
        self.assertIn("跨格式关联尤其需要人工核对", joined)


if __name__ == "__main__":
    unittest.main()
