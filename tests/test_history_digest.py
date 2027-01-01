"""Tests for :mod:`roundweft.history_digest`.

The fixtures are hand-built history dictionaries matching the output shape of
``round_history.build_round_history`` (v0.0.16) plus the optional fields
described by the v0.0.17 modules.  No project files, Git repositories or model
calls are involved.
"""

from __future__ import annotations

import copy
import json
import unittest

from roundweft.history_digest import (
    HISTORY_DIGEST_VERSION,
    HISTORY_DIGEST_KIND_LABELS,
    build_history_digest,
)

ITEM_KEYS = {
    "round_id",
    "kind",
    "summary",
    "detail",
    "paths",
    "evidence",
    "candidate",
    "boundary",
}
EVIDENCE_KEYS = {"path", "locator", "before_locator"}


# ---------------------------------------------------------------------------
# Fixture helpers


def history(*rounds, **top):
    data = {
        "history_version": "0.1",
        "available": True,
        "views_available": True,
        "rounds": list(rounds),
    }
    data.update(top)
    return data


def make_round(round_id, **fields):
    data = {
        "id": round_id,
        "title": f"Round {round_id}",
        "event_type": "result_change",
        "headline": f"第 {round_id} 轮：测试轮次",
    }
    data.update(fields)
    return data


def bare_round(round_id, **fields):
    data = {"id": round_id}
    data.update(fields)
    return data


def lifecycle(events=None, unresolved=None, **fields):
    data = {
        "version": "0.1",
        "round_id": "",
        "status": "compared",
        "events": list(events or []),
        "counts": {},
        "counts_total": {},
        "events_omitted": 0,
        "tables": [],
        "unresolved": list(unresolved or []),
        "notes": [],
    }
    data.update(fields)
    return data


def table_change(
    path="results/main.csv",
    field="AUC",
    before=0.70,
    after=0.56,
    row_key="metric=AUC",
    locator="row=2",
    before_locator="row=2",
    **extra,
):
    data = {
        "path": path,
        "row_key": row_key,
        "field": field,
        "before": before,
        "after": after,
        "before_text": f"{before:.2f}" if isinstance(before, float) else str(before),
        "after_text": f"{after:.2f}" if isinstance(after, float) else str(after),
        "locator": locator,
        "before_locator": before_locator,
        "matching": "key",
        "previous_round_id": "01",
    }
    data.update(extra)
    return data


def source(path, locator="row=2", before_locator=None, row_key="metric=AUC"):
    data = {
        "path": path,
        "locator": locator,
        "before_locator": locator if before_locator is None else before_locator,
        "row_key": row_key,
    }
    return data


def obs_source(
    path,
    locator="row=2",
    before_locator=None,
    metric="AUC",
    original_field="AUC",
    row_key="metric=AUC",
    before_state="numeric",
    after_state="missing",
    source="table_lifecycle",
):
    return {
        "path": path,
        "locator": locator,
        "before_locator": locator if before_locator is None else before_locator,
        "row_key": row_key,
        "metric": metric,
        "field": metric,
        "original_field": original_field,
        "before_state": before_state,
        "after_state": after_state,
        "matching": "key",
        "source": source,
    }


def make_group(
    round_id="02",
    paths=("results/a.xlsx", "results/b.dta"),
    field="AUC",
    before=0.70,
    after=0.56,
    before_text="0.70",
    after_text="0.56",
    sources=None,
    **extra,
):
    paths = list(paths)
    if sources is None:
        sources = [
            source(path, locator=f"row={index + 2}")
            for index, path in enumerate(paths)
        ]
    data = {
        "group_id": f"rl-{round_id}-{field}-{len(paths)}",
        "round_id": round_id,
        "previous_round_id": "01",
        "field": field,
        "before": before,
        "after": after,
        "before_text": before_text,
        "after_text": after_text,
        "paths": paths,
        "path_count": len(paths),
        "source_count": len(sources),
        "sources": sources,
        "candidate": True,
        "basis": ["same_metric", "same_before_after"],
        "long_format": False,
        "note": "",
    }
    data.update(extra)
    return data


def items_of(digest, kind):
    return [item for item in digest["items"] if item["kind"] == kind]


def kinds(digest):
    return [item["kind"] for item in digest["items"]]


def round_items(digest, round_id):
    return [item for item in digest["items"] if item["round_id"] == round_id]


def round_kinds(digest, round_id):
    return [item["kind"] for item in round_items(digest, round_id)]


def assert_json_safe(test, value):
    test.assertEqual(json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False)), value)


# ---------------------------------------------------------------------------
# Cross-file related groups and numeric deduplication


class RelatedGroupTests(unittest.TestCase):
    def test_group_merges_two_files_and_suppresses_per_file_numeric_changes(self):
        group = make_group()
        changes = [
            table_change("results/a.xlsx", locator="row=2", before_locator="row=2"),
            table_change("results/b.dta", locator="row=3", before_locator="row=3"),
        ]
        events = [
            {
                **change,
                "type": "numeric_modified",
                "source": "matched_cell",
                "category": "result",
            }
            for change in changes
        ]
        data = history(
            make_round(
                "02",
                table_changes=changes,
                related_result_groups=[group],
                result_lifecycle=lifecycle(events=events),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(digest["version"], HISTORY_DIGEST_VERSION)
        self.assertEqual(kinds(digest), ["related_result"])
        self.assertEqual(digest["counts"], {"related_result": 1})
        item = digest["items"][0]
        self.assertEqual(
            item["summary"],
            "第 02 轮：AUC 0.70 → 0.56 同时出现在 results/a.xlsx 与 results/b.dta（2 个来源）",
        )
        self.assertEqual(item["paths"], ["results/a.xlsx", "results/b.dta"])
        self.assertEqual(
            item["evidence"],
            [
                {"path": "results/a.xlsx", "locator": "row=2", "before_locator": "row=2"},
                {"path": "results/b.dta", "locator": "row=3", "before_locator": "row=3"},
            ],
        )
        self.assertTrue(item["candidate"])
        self.assertIn("可能是独立实验，未确认同源", item["boundary"])
        self.assertIn("候选", item["boundary"])
        self.assertNotIn("numeric_modified", kinds(digest))

    def test_group_merges_three_files(self):
        paths = ["results/a.xlsx", "results/b.dta", "results/c.csv"]
        group = make_group(paths=paths, sources=[source(p, locator="row=2") for p in paths])
        data = history(make_round("02", related_result_groups=[group]))
        digest = build_history_digest(data)
        item = items_of(digest, "related_result")[0]
        self.assertEqual(
            item["summary"],
            "第 02 轮：AUC 0.70 → 0.56 同时出现在 results/a.xlsx、results/b.dta 与 results/c.csv（3 个来源）",
        )
        self.assertEqual(item["paths"], paths)
        self.assertEqual(len(item["evidence"]), 3)
        self.assertTrue(item["candidate"])

    def test_group_from_top_level_related_results_is_deduplicated(self):
        group = make_group()
        change = table_change("results/a.xlsx", locator="row=2", before_locator="row=2")
        data = history(
            make_round(
                "02",
                table_changes=[change],
                related_result_groups=[copy.deepcopy(group)],
            ),
            related_results={
                "version": "0.1",
                "groups": [copy.deepcopy(group)],
                "meta": {"groups_truncated": False},
                "limitations": [],
            },
        )
        digest = build_history_digest(data)
        self.assertEqual(kinds(digest), ["related_result"])
        self.assertEqual(len(items_of(digest, "related_result")), 1)
        self.assertTrue(digest["items"][0]["candidate"])

    def test_group_counts_multiple_changes_in_same_file(self):
        sources = [
            source("results/a.xlsx", locator="row=2", row_key="model=A"),
            source("results/a.xlsx", locator="row=5", row_key="model=B"),
            source("results/b.dta", locator="row=3", row_key="metric=AUC"),
        ]
        group = make_group(
            sources=sources,
            source_count=3,
            paths=["results/a.xlsx", "results/b.dta"],
        )
        data = history(make_round("02", related_result_groups=[group]))
        item = build_history_digest(data)["items"][0]
        self.assertIn("（2 个来源，3 处变化）", item["summary"])
        self.assertEqual(len(item["evidence"]), 3)
        self.assertIn("共 3 处变化", item["detail"])

    def test_group_requires_two_paths_and_numeric_values(self):
        single_path_group = make_group(
            group_id="g-single",
            paths=("results/a.xlsx",),
            sources=[source("results/a.xlsx")],
        )
        malformed_group = make_group(
            group_id="g-malformed",
            before=None,
            after=None,
            before_text="",
            after_text="",
        )
        change = table_change("results/a.xlsx", locator="row=2", before_locator="row=2")
        data = history(
            make_round(
                "02",
                table_changes=[change],
                related_result_groups=[single_path_group, malformed_group],
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(kinds(digest), ["numeric_modified"])
        item = digest["items"][0]
        self.assertIn("AUC 0.70 → 0.56", item["summary"])
        self.assertIn("results/a.xlsx", item["summary"])
        self.assertFalse(item["candidate"])
        self.assertTrue(any("related_result_groups" in note for note in digest["notes"]))
        self.assertIn("2 个", " ".join(digest["notes"]))

    def test_group_with_placeholder_paths_uses_table_change_locators(self):
        group = {
            "group_id": "g-placeholder",
            "round_id": "02",
            "field": "AUC",
            "before": 0.70,
            "after": 0.56,
            "before_text": "0.70",
            "after_text": "0.56",
            "paths": ["results/a.xlsx", "results/b.dta"],
        }
        changes = [
            table_change("results/a.xlsx", locator="row=2", before_locator="row=2"),
            table_change("results/b.dta", locator="row=3", before_locator="row=3"),
        ]
        data = history(
            make_round("02", table_changes=changes, related_result_groups=[group])
        )
        digest = build_history_digest(data)
        self.assertEqual(kinds(digest), ["related_result"])
        item = digest["items"][0]
        self.assertIn("（2 个来源）", item["summary"])
        self.assertNotIn("处变化", item["summary"])
        self.assertEqual(
            [entry["locator"] for entry in item["evidence"]], ["row=2", "row=3"]
        )

    def test_long_format_group_adds_caveat(self):
        sources = [
            source("results/a.xlsx", locator="row=2", row_key="metric=AUC"),
            source("results/b.dta", locator="row=3", row_key="metric=F1"),
        ]
        group = make_group(
            field="value",
            paths=["results/a.xlsx", "results/b.dta"],
            sources=sources,
            long_format=True,
            note="long-format note",
        )
        data = history(make_round("02", related_result_groups=[group]))
        item = build_history_digest(data)["items"][0]
        self.assertIn("long-format", item["boundary"])
        self.assertIn("需人工核对", item["boundary"])
        self.assertIn("long-format", item["detail"])
        self.assertTrue(item["candidate"])

    def test_removed_group_summary_candidate_and_suppresses_cell_removals(self):
        paths = ["results/a.xlsx", "results/b.dta"]
        sources = [
            obs_source(paths[0], locator="row=2"),
            obs_source(paths[1], locator="row=3", row_key="metric=AUC"),
        ]
        group = make_group(
            group_id="g-removed",
            metric="AUC",
            before=0.84,
            after=None,
            before_text="0.84",
            after_text="",
            before_state="numeric",
            after_state="missing",
            direction="removed",
            paths=paths,
            sources=sources,
            source_count=2,
        )
        events = [
            {
                "type": "numeric_removed",
                "path": paths[0],
                "row_key": "metric=AUC",
                "field": "AUC",
                "before": 0.84,
                "before_text": "0.84",
                "before_state": "numeric",
                "after_state": "empty",
                "locator": "row=2",
                "before_locator": "row=2",
                "matching": "key",
                "source": "matched_cell",
                "note": "按数据缺失处理。",
            },
            {
                "type": "numeric_removed",
                "path": paths[1],
                "row_key": "metric=AUC",
                "field": "AUC",
                "before": 0.84,
                "before_text": "0.84",
                "before_state": "numeric",
                "after_state": "missing",
                "locator": "row=3",
                "before_locator": "row=3",
                "matching": "key",
                "source": "matched_cell",
            },
        ]
        data = history(
            make_round(
                "02",
                related_result_groups=[group],
                result_lifecycle=lifecycle(events=events),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "02"), ["related_result"])
        item = digest["items"][0]
        self.assertEqual(
            item["summary"],
            "第 02 轮：AUC 0.84 在两份结果表中被移除/变为空值",
        )
        self.assertNotIn("None", item["summary"])
        self.assertNotIn("None", item["detail"])
        self.assertTrue(item["candidate"])
        self.assertEqual(item["paths"], paths)
        self.assertEqual(
            item["evidence"],
            [
                {"path": paths[0], "locator": "row=2", "before_locator": "row=2"},
                {"path": paths[1], "locator": "row=3", "before_locator": "row=3"},
            ],
        )
        self.assertIn("可能是独立实验，未确认同源", item["boundary"])
        self.assertIn("数据缺失", item["boundary"])
        self.assertIn("不是数值删除", item["boundary"])
        self.assertNotIn("numeric_removed", kinds(digest))
        self.assertNotIn("已变为空值/缺失", json.dumps(digest, ensure_ascii=False))

    def test_added_group_summary_and_suppresses_added_events(self):
        paths = ["results/a.xlsx", "results/b.dta"]
        sources = [
            obs_source(
                paths[0],
                locator="row=2",
                before_state="empty",
                after_state="numeric",
            ),
            obs_source(
                paths[1],
                locator="row=3",
                before_state="empty",
                after_state="numeric",
            ),
        ]
        group = make_group(
            group_id="g-added",
            metric="AUC",
            before=None,
            after=0.84,
            before_text="",
            after_text="0.84",
            before_state="empty",
            after_state="numeric",
            direction="added",
            paths=paths,
            sources=sources,
            source_count=2,
        )
        events = [
            {
                "type": "numeric_from_empty",
                "path": path,
                "row_key": "metric=AUC",
                "field": "AUC",
                "after": 0.84,
                "after_text": "0.84",
                "before_state": "empty",
                "after_state": "numeric",
                "locator": locator,
                "before_locator": locator,
                "matching": "key",
                "source": "matched_cell",
            }
            for path, locator in zip(paths, ("row=2", "row=3"))
        ]
        data = history(
            make_round(
                "03",
                related_result_groups=[group],
                result_lifecycle=lifecycle(events=events),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "03"), ["related_result"])
        item = digest["items"][0]
        self.assertEqual(
            item["summary"],
            "第 03 轮：AUC 0.84 在两份结果表中新增/由空值变为数值",
        )
        self.assertNotIn("None", item["summary"])
        self.assertNotIn("None", item["detail"])
        self.assertTrue(item["candidate"])
        self.assertIn("不代表新增实验", item["boundary"])
        self.assertEqual(len(item["evidence"]), 2)
        self.assertNotIn("numeric_from_empty", kinds(digest))

    def test_added_group_from_non_numeric_text(self):
        paths = ["results/a.xlsx", "results/b.dta"]
        sources = [
            obs_source(
                paths[0],
                locator="row=2",
                before_state="non_numeric",
                after_state="numeric",
            ),
            obs_source(
                paths[1],
                locator="row=3",
                before_state="non_numeric",
                after_state="numeric",
            ),
        ]
        group = make_group(
            group_id="g-added-text",
            metric="AUC",
            before=None,
            after=0.84,
            before_text="pending",
            after_text="0.84",
            before_state="non_numeric",
            after_state="numeric",
            direction="added",
            paths=paths,
            sources=sources,
            source_count=2,
        )
        events = [
            {
                "type": "numeric_added",
                "path": path,
                "row_key": "metric=AUC",
                "field": "AUC",
                "before_text": "pending",
                "after": 0.84,
                "after_text": "0.84",
                "before_state": "non_numeric",
                "after_state": "numeric",
                "locator": locator,
                "before_locator": locator,
                "matching": "key",
                "source": "from_non_numeric",
            }
            for path, locator in zip(paths, ("row=2", "row=3"))
        ]
        data = history(
            make_round(
                "04",
                related_result_groups=[group],
                result_lifecycle=lifecycle(events=events),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "04"), ["related_result"])
        item = digest["items"][0]
        self.assertIn(
            "AUC 0.84 在两份结果表中由非数值文本变为数值", item["summary"]
        )
        self.assertNotIn("None", item["summary"])
        self.assertNotIn("numeric_added", kinds(digest))

    def test_modified_group_suppresses_indeterminate_events(self):
        paths = ["results/a.xlsx", "results/b.dta"]
        sources = [
            obs_source(
                paths[0],
                locator="row=2",
                before_state="numeric",
                after_state="non_numeric",
            ),
            obs_source(
                paths[1],
                locator="row=3",
                before_state="numeric",
                after_state="non_numeric",
            ),
        ]
        group = make_group(
            group_id="g-modified",
            metric="AUC",
            before=0.84,
            after=None,
            before_text="0.84",
            after_text="pending",
            before_state="numeric",
            after_state="non_numeric",
            direction="modified",
            paths=paths,
            sources=sources,
            source_count=2,
        )
        events = [
            {
                "type": "indeterminate",
                "path": path,
                "row_key": "metric=AUC",
                "field": "AUC",
                "before": 0.84,
                "before_text": "0.84",
                "after_text": "pending",
                "before_state": "numeric",
                "after_state": "non_numeric",
                "locator": locator,
                "before_locator": locator,
                "matching": "key",
                "source": "matched_cell",
                "reason": "numeric_to_non_numeric",
            }
            for path, locator in zip(paths, ("row=2", "row=3"))
        ]
        data = history(
            make_round(
                "05",
                related_result_groups=[group],
                result_lifecycle=lifecycle(events=events),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "05"), ["related_result"])
        item = digest["items"][0]
        self.assertIn(
            "AUC 0.84 在两份结果表中变为非数值文本「pending」", item["summary"]
        )
        self.assertNotIn("None", item["summary"])
        self.assertNotIn("None", item["detail"])
        self.assertTrue(item["candidate"])
        self.assertIn("不按数值删除或修改处理", item["boundary"])
        self.assertIn("未按数值删除处理", item["detail"])
        self.assertNotIn("indeterminate", kinds(digest))

    def test_canonical_metric_group_matches_generic_table_field(self):
        paths = ["results/a.xlsx", "results/b.dta"]
        sources = [
            obs_source(
                paths[0],
                locator="row=2",
                metric="AUC",
                original_field="value",
                before_state="numeric",
                after_state="numeric",
                source="table_change",
            ),
            obs_source(
                paths[1],
                locator="row=3",
                metric="AUC",
                original_field="value",
                before_state="numeric",
                after_state="numeric",
                source="table_change",
            ),
        ]
        group = make_group(
            group_id="g-canonical",
            metric="AUC",
            field="AUC",
            before=0.70,
            after=0.56,
            before_text="0.70",
            after_text="0.56",
            before_state="numeric",
            after_state="numeric",
            direction="decreased",
            paths=paths,
            sources=sources,
            source_count=2,
        )
        changes = [
            table_change(
                paths[0],
                field="value",
                row_key="metric=AUC",
                before=0.70,
                after=0.56,
                before_text="0.70",
                after_text="0.56",
                locator="row=2",
                before_locator="row=2",
            ),
            table_change(
                paths[1],
                field="value",
                row_key="metric=AUC",
                before=0.70,
                after=0.56,
                before_text="0.70",
                after_text="0.56",
                locator="row=3",
                before_locator="row=3",
            ),
        ]
        data = history(
            make_round(
                "06",
                table_changes=changes,
                related_result_groups=[group],
                result_lifecycle=lifecycle(),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "06"), ["related_result"])
        item = digest["items"][0]
        self.assertEqual(
            item["summary"],
            "第 06 轮：AUC 0.70 → 0.56 同时出现在 results/a.xlsx 与 results/b.dta（2 个来源）",
        )
        self.assertEqual(len(item["evidence"]), 2)
        self.assertNotIn("numeric_modified", kinds(digest))

    def test_removed_group_with_json_and_table_sources(self):
        json_path = "results/metrics.json"
        table_path = "results/table.csv"
        sources = [
            obs_source(
                json_path,
                locator="pointer=/metrics/AUC",
                before_locator="pointer=/metrics/AUC",
                metric="AUC",
                original_field="metrics.AUC",
                row_key="",
                before_state="numeric",
                after_state="missing",
                source="json_result",
            ),
            obs_source(
                table_path,
                locator="row=3",
                before_locator="row=3",
                metric="AUC",
                original_field="value",
                before_state="numeric",
                after_state="missing",
                source="table_lifecycle",
            ),
        ]
        group = make_group(
            group_id="g-removed-mixed",
            metric="AUC",
            before=0.84,
            after=None,
            before_text="0.84",
            after_text="",
            before_state="numeric",
            after_state="missing",
            direction="removed",
            paths=[json_path, table_path],
            sources=sources,
            source_count=2,
        )
        events = [
            {
                "type": "numeric_removed",
                "path": json_path,
                "field": "metrics.AUC",
                "row_key": "",
                "before": 0.84,
                "before_text": "0.84",
                "before_state": "numeric",
                "after_state": "missing",
                "locator": "pointer=/metrics/AUC",
                "before_locator": "pointer=/metrics/AUC",
                "source": "json_result",
            },
            {
                "type": "numeric_removed",
                "path": table_path,
                "field": "value",
                "row_key": "metric=AUC",
                "before": 0.84,
                "before_text": "0.84",
                "before_state": "numeric",
                "after_state": "empty",
                "locator": "row=3",
                "before_locator": "row=3",
                "matching": "key",
                "source": "matched_cell",
            },
        ]
        data = history(
            make_round(
                "07",
                related_result_groups=[group],
                result_lifecycle=lifecycle(events=events),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "07"), ["related_result"])
        item = digest["items"][0]
        self.assertEqual(
            item["summary"],
            "第 07 轮：AUC 0.84 在两份结果表中被移除/变为空值",
        )
        self.assertEqual(
            item["evidence"],
            [
                {
                    "path": json_path,
                    "locator": "pointer=/metrics/AUC",
                    "before_locator": "pointer=/metrics/AUC",
                },
                {
                    "path": table_path,
                    "locator": "row=3",
                    "before_locator": "row=3",
                },
            ],
        )
        self.assertNotIn("numeric_removed", kinds(digest))
        self.assertNotIn("None", item["summary"])
        self.assertNotIn("None", item["detail"])

    def test_removed_group_without_per_file_events_still_emits(self):
        paths = ["results/a.xlsx", "results/b.dta"]
        group = make_group(
            group_id="g-removed-only",
            metric="AUC",
            before=0.84,
            after=None,
            before_text="0.84",
            after_text="",
            before_state="numeric",
            after_state="missing",
            direction="removed",
            paths=paths,
            sources=[
                obs_source(paths[0], locator="row=2"),
                obs_source(paths[1], locator="row=3"),
            ],
            source_count=2,
        )
        data = history(
            make_round(
                "08",
                related_result_groups=[group],
                result_lifecycle=lifecycle(),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "08"), ["related_result"])
        item = digest["items"][0]
        self.assertIn("AUC 0.84 在两份结果表中被移除/变为空值", item["summary"])
        self.assertTrue(item["candidate"])
        self.assertEqual(len(item["evidence"]), 2)

    def test_group_with_lifecycle_events_only_is_still_merged(self):
        group = make_group()
        events = [
            {
                "type": "numeric_modified",
                "path": "results/a.xlsx",
                "row_key": "metric=AUC",
                "field": "AUC",
                "before": 0.70,
                "after": 0.56,
                "before_text": "0.70",
                "after_text": "0.56",
                "locator": "row=2",
                "before_locator": "row=2",
                "matching": "key",
                "source": "matched_cell",
            },
            {
                "type": "numeric_modified",
                "path": "results/b.dta",
                "row_key": "metric=AUC",
                "field": "AUC",
                "before": 0.70,
                "after": 0.56,
                "before_text": "0.70",
                "after_text": "0.56",
                "locator": "row=3",
                "before_locator": "row=3",
                "matching": "key",
                "source": "matched_cell",
            },
        ]
        data = history(
            make_round(
                "02",
                related_result_groups=[group],
                result_lifecycle=lifecycle(events=events),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(kinds(digest), ["related_result"])
        self.assertIn("（2 个来源）", digest["items"][0]["summary"])


# ---------------------------------------------------------------------------
# Result lifecycle


class LifecycleTests(unittest.TestCase):
    def test_numeric_removed_matched_cell_uses_data_missing_wording(self):
        event = {
            "type": "numeric_removed",
            "path": "results/main.csv",
            "row_key": "model=A",
            "field": "AUC",
            "before": 0.70,
            "before_text": "0.70",
            "before_state": "numeric",
            "after_state": "empty",
            "source": "matched_cell",
            "locator": "row=3",
            "before_locator": "row=2",
            "matching": "key",
            "note": "按缺失处理，未当作删除。",
        }
        data = history(make_round("03", result_lifecycle=lifecycle(events=[event])))
        digest = build_history_digest(data)
        self.assertEqual(kinds(digest), ["numeric_removed"])
        item = digest["items"][0]
        self.assertIn(
            "第 03 轮：此前报告的 AUC 0.70 已变为空值/缺失（数据缺失，不是删除）",
            item["summary"],
        )
        self.assertFalse(item["candidate"])
        self.assertIn("不是数值删除", item["boundary"])
        self.assertEqual(
            item["evidence"],
            [{"path": "results/main.csv", "locator": "row=3", "before_locator": "row=2"}],
        )

    def test_numeric_modified_from_lifecycle_event_and_table_changes_is_deduplicated(self):
        change = table_change("results/main.csv", locator="row=4", before_locator="row=3")
        event = {
            **change,
            "type": "numeric_modified",
            "source": "matched_cell",
            "certainty": "observed",
            "note": "同一行同一字段的数值发生变化。",
        }
        data = history(
            make_round(
                "04",
                table_changes=[change],
                result_lifecycle=lifecycle(events=[event]),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "04"), ["numeric_modified"])
        item = digest["items"][0]
        self.assertIn("AUC 0.70 → 0.56", item["summary"])
        self.assertEqual(
            item["evidence"],
            [{"path": "results/main.csv", "locator": "row=4", "before_locator": "row=3"}],
        )
        self.assertEqual(len(items_of(digest, "numeric_modified")), 1)

    def test_structural_summary_is_not_reported_as_cell_becoming_empty(self):
        row_deleted = {
            "type": "row_deleted",
            "path": "results/main.csv",
            "row_key": "model=A",
            "locator": "row=4",
            "matching": "key",
            "rows_before": 5,
            "rows_after": 4,
            "numeric_value_count": 3,
            "note": "该结果行仅在上一轮出现。",
        }
        summary = {
            "type": "numeric_removed",
            "path": "results/main.csv",
            "row_key": "model=A",
            "locator": "row=4",
            "source": "row_deleted",
            "category": "structure",
            "numeric_value_count": 3,
            "matching": "key",
            "note": "随结果行删除而消失的数值（按行汇总）。",
        }
        data = history(
            make_round(
                "03",
                result_lifecycle=lifecycle(events=[row_deleted, summary]),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(kinds(digest), ["row_deleted"])
        self.assertNotIn("已变为空值/缺失", json.dumps(digest, ensure_ascii=False))
        item = digest["items"][0]
        self.assertIn("删除结果行 model=A", item["summary"])
        self.assertIn("results/main.csv", item["summary"])
        self.assertIn("随行消失 3 个数值", item["summary"])
        self.assertIn("row_key=model=A", item["detail"])
        self.assertEqual(item["evidence"][0]["locator"], "row=4")

    def test_structural_summary_alone_becomes_structural_item(self):
        summary = {
            "type": "numeric_removed",
            "path": "results/main.csv",
            "row_key": "model=A",
            "locator": "row=4",
            "source": "row_deleted",
            "category": "structure",
            "numeric_value_count": 3,
            "matching": "key",
        }
        data = history(
            make_round("03", result_lifecycle=lifecycle(events=[summary]))
        )
        digest = build_history_digest(data)
        self.assertEqual(kinds(digest), ["row_deleted"])
        item = digest["items"][0]
        self.assertIn("删除结果行 model=A", item["summary"])
        self.assertNotIn("已变为空值", item["summary"])

    def test_structural_added_summary_alone_becomes_file_added(self):
        summary = {
            "type": "numeric_added",
            "path": "results/new.csv",
            "source": "file_added",
            "category": "structure",
            "numeric_value_count": 4,
            "rows_after": 2,
            "columns_after": 3,
        }
        data = history(
            make_round("04", result_lifecycle=lifecycle(events=[summary]))
        )
        digest = build_history_digest(data)
        self.assertEqual(kinds(digest), ["file_added"])
        item = digest["items"][0]
        self.assertIn("新增结果表文件 results/new.csv", item["summary"])
        self.assertIn("4 个数值", item["summary"])

    def test_row_column_file_deleted_items_keep_identifiers(self):
        events = [
            {
                "type": "row_deleted",
                "path": "results/main.csv",
                "row_key": "model=B",
                "locator": "row=7",
                "matching": "key",
                "numeric_value_count": 2,
            },
            {
                "type": "column_deleted",
                "path": "results/main.csv",
                "column": "auc",
                "field": "auc",
                "locator": "row=1",
                "matching": "key",
                "numeric_value_count": 5,
            },
            {
                "type": "file_deleted",
                "path": "results/old.dta",
                "matching": "key",
                "parsed": True,
                "rows_before": 3,
                "columns_before": 2,
                "numeric_value_count": 4,
            },
        ]
        data = history(make_round("05", result_lifecycle=lifecycle(events=events)))
        digest = build_history_digest(data)
        self.assertEqual(
            round_kinds(digest, "05"),
            ["file_deleted", "column_deleted", "row_deleted"],
        )
        row = items_of(digest, "row_deleted")[0]
        self.assertIn("删除结果行 model=B", row["summary"])
        self.assertIn("results/main.csv", row["summary"])
        self.assertIn("row_key=model=B", row["detail"])
        column = items_of(digest, "column_deleted")[0]
        self.assertIn("删除结果列 auc", column["summary"])
        self.assertIn("随列消失 5 个数值", column["summary"])
        self.assertIn("column=auc", column["detail"])
        file_item = items_of(digest, "file_deleted")[0]
        self.assertIn("删除结果表文件 results/old.dta", file_item["summary"])
        self.assertIn("results/old.dta", file_item["paths"])
        self.assertIn("上一轮 3 行 × 2 列", file_item["summary"])

    def test_row_column_file_added_items(self):
        events = [
            {
                "type": "row_added",
                "path": "results/main.csv",
                "row_key": "model=D",
                "locator": "row=6",
                "matching": "row_order",
                "numeric_value_count": 2,
            },
            {
                "type": "column_added",
                "path": "results/main.csv",
                "column": "note",
                "field": "note",
                "locator": "row=1",
                "numeric_value_count": 1,
            },
            {
                "type": "file_added",
                "path": "results/new.csv",
                "parsed": True,
                "rows_after": 2,
                "columns_after": 3,
                "numeric_value_count": 4,
            },
        ]
        data = history(make_round("06", result_lifecycle=lifecycle(events=events)))
        digest = build_history_digest(data)
        self.assertEqual(
            round_kinds(digest, "06"),
            ["row_added", "column_added", "file_added"],
        )
        row = items_of(digest, "row_added")[0]
        self.assertIn("新增结果行 model=D", row["summary"])
        self.assertIn("新增 2 个数值", row["summary"])
        self.assertTrue(row["candidate"])
        self.assertIn("按行序匹配", row["boundary"])
        column = items_of(digest, "column_added")[0]
        self.assertIn("新增结果列 note", column["summary"])
        self.assertIn("新增 1 个数值", column["summary"])
        file_item = items_of(digest, "file_added")[0]
        self.assertIn("新增结果表文件 results/new.csv", file_item["summary"])
        self.assertIn("2 行 × 3 列", file_item["summary"])

    def test_numeric_from_empty_and_cell_numeric_added(self):
        events = [
            {
                "type": "numeric_from_empty",
                "path": "results/main.csv",
                "row_key": "model=A",
                "field": "AUC",
                "after": 0.70,
                "after_text": "0.70",
                "locator": "row=2",
                "before_locator": "row=2",
                "matching": "key",
            },
            {
                "type": "numeric_added",
                "path": "results/main.csv",
                "row_key": "model=B",
                "field": "AUC",
                "after": 0.60,
                "after_text": "0.60",
                "locator": "row=3",
                "before_locator": "row=3",
                "matching": "key",
                "source": "from_non_numeric",
            },
        ]
        data = history(make_round("06", result_lifecycle=lifecycle(events=events)))
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "06"), ["numeric_from_empty", "numeric_added"])
        from_empty = items_of(digest, "numeric_from_empty")[0]
        self.assertIn("AUC 由空值/缺失变为 0.70", from_empty["summary"])
        added = items_of(digest, "numeric_added")[0]
        self.assertIn("AUC 新增数值 0.60", added["summary"])
        self.assertEqual(added["evidence"][0]["locator"], "row=3")

    def test_historical_result_restored_is_candidate(self):
        event = {
            "type": "historical_result_restored",
            "path": "results/main.csv",
            "row_key": "model=A",
            "field": "AUC",
            "before": 0.56,
            "before_text": "0.56",
            "after": 0.70,
            "after_text": "0.70",
            "locator": "row=2",
            "before_locator": "row=2",
            "target_round_id": "01",
            "target_locator": "row=4",
            "matching": "key",
            "note": "历史结果恢复候选。",
        }
        data = history(make_round("04", result_lifecycle=lifecycle(events=[event])))
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "04"), ["historical_result_restored"])
        item = digest["items"][0]
        self.assertIn("回到第 01 轮的 0.70", item["summary"])
        self.assertIn("历史结果恢复候选", item["summary"])
        self.assertTrue(item["candidate"])
        self.assertIn("不代表研究方案、结论或数据来源已恢复", item["boundary"])
        self.assertIn("target_locator=row=4", item["detail"])
        self.assertEqual(
            item["evidence"],
            [{"path": "results/main.csv", "locator": "row=2", "before_locator": "row=2"}],
        )

    def test_indeterminate_keeps_original_text_and_judgement_boundary(self):
        event = {
            "type": "indeterminate",
            "path": "results/main.csv",
            "row_key": "model=C",
            "field": "AUC",
            "before": 0.25,
            "before_text": "0.25",
            "after_text": "pending",
            "before_state": "numeric",
            "after_state": "non_numeric",
            "locator": "row=5",
            "before_locator": "row=5",
            "reason": "numeric_to_non_numeric",
            "note": "保留原文供核对。",
        }
        data = history(make_round("07", result_lifecycle=lifecycle(events=[event])))
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "07"), ["indeterminate"])
        item = digest["items"][0]
        self.assertIn("无法判断", item["summary"])
        self.assertIn("0.25", item["summary"])
        self.assertIn("pending", item["summary"])
        self.assertIn("原文保留", item["detail"])
        self.assertTrue(item["candidate"])
        self.assertIn("不按数值删除或修改处理", item["boundary"])

    def test_unresolved_parse_and_complete_records_become_uncertainty(self):
        unresolved = [
            {
                "path": "results/main.csv",
                "status": "comparison_incomplete",
                "reason": "header_changed",
                "detail": "表头列集合不同，未做逐行数值比较。",
            },
            {
                "path": "results/other.csv",
                "status": "parse_error",
                "reason": "unsupported_format",
                "detail": "无法解析该表格。",
            },
        ]
        data = history(
            make_round(
                "08",
                result_lifecycle=lifecycle(unresolved=unresolved, status="not_compared"),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "08"), ["uncertainty", "uncertainty"])
        summaries = [item["summary"] for item in digest["items"]]
        self.assertTrue(any("comparison" in summary or "比较未完成" in summary for summary in summaries))
        self.assertTrue(any("解析失败" in summary for summary in summaries))
        for item in digest["items"]:
            self.assertIn("无法判断", item["summary"])
            self.assertTrue(item["candidate"])
            self.assertIn("不能据此认为未发生变化", item["boundary"])
        self.assertEqual(digest["items"][0]["paths"], ["results/main.csv"])

    def test_round_level_view_unavailable_is_uncertainty_not_no_change(self):
        unresolved = [
            {
                "scope": "round",
                "status": "material_unavailable",
                "reason": "historical view unavailable",
                "detail": "该轮没有可用的历史视图，不能推断文件或结果生命周期。",
            }
        ]
        data = history(
            make_round(
                "02",
                result_lifecycle=lifecycle(unresolved=unresolved, status="view_unavailable"),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "02"), ["uncertainty"])
        self.assertNotIn("no_change", kinds(digest))
        item = digest["items"][0]
        self.assertIn("本轮材料/历史视图不可用", item["summary"])
        self.assertIn("无法判断变化", item["summary"])
        self.assertEqual(item["evidence"], [])
        self.assertEqual(item["paths"], [])
        self.assertTrue(item["candidate"])

    def test_indeterminate_unresolved_deduplicated_against_event(self):
        event = {
            "type": "indeterminate",
            "path": "results/main.csv",
            "row_key": "model=C",
            "field": "AUC",
            "before": 0.25,
            "before_text": "0.25",
            "after_text": "pending",
            "locator": "row=5",
            "before_locator": "row=5",
            "reason": "numeric_to_non_numeric",
        }
        unresolved = [
            {
                "path": "results/main.csv",
                "row_key": "model=C",
                "field": "AUC",
                "status": "parse_error",
                "reason": "numeric_to_non_numeric",
                "detail": "数值变为非数值文本。",
            },
            {
                "path": "results/main.csv",
                "row_key": "model=C",
                "field": "AUC",
                "status": "indeterminate",
                "reason": "numeric_to_non_numeric",
                "detail": "数值变为非数值文本。",
            },
        ]
        data = history(
            make_round(
                "07",
                result_lifecycle=lifecycle(events=[event], unresolved=unresolved),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "07"), ["indeterminate"])

    def test_lifecycle_status_without_events_or_unresolved_is_not_no_change(self):
        data = history(
            make_round(
                "09",
                result_lifecycle=lifecycle(status="not_compared"),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "09"), ["uncertainty"])
        self.assertIn("结果表未完成比较", digest["items"][0]["summary"])
        self.assertTrue(digest["items"][0]["candidate"])

    def test_lifecycle_counts_without_events_are_reported_without_fabrication(self):
        data = history(
            make_round(
                "10",
                result_lifecycle=lifecycle(
                    status="compared",
                    counts_total={"numeric_modified": 2, "row_deleted": 1},
                    events_omitted=3,
                ),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "10"), ["result_change"])
        item = digest["items"][0]
        self.assertIn("结果生命周期记录 3 个事件", item["summary"])
        self.assertIn("numeric_modified 2", item["summary"])
        self.assertEqual(item["evidence"], [])
        self.assertTrue(any("events_omitted" in note for note in digest["notes"]))

    def test_problem_table_status_without_unresolved_becomes_uncertainty(self):
        data = history(
            make_round(
                "11",
                result_lifecycle=lifecycle(
                    status="not_compared",
                    tables=[
                        {"path": "results/bad.csv", "status": "parse_error", "reason": "无法读取"},
                        {"path": "results/good.csv", "status": "compared"},
                        {"path": "results/old.csv", "status": "file_deleted"},
                    ],
                ),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "11"), ["uncertainty"])
        item = digest["items"][0]
        self.assertIn("results/bad.csv 解析失败，无法判断变化", item["summary"])
        self.assertIn("无法读取", item["detail"])
        self.assertEqual(item["evidence"], [{"path": "results/bad.csv", "locator": ""}])
        self.assertTrue(item["candidate"])

    def test_structured_unresolved_kind_and_message_are_preserved(self):
        unresolved = [
            {
                "path": "notes/questions.json",
                "kind": "missing_question_id",
                "message": "question entry at /questions/0 has no usable question_id/id/key",
                "pointer": "/questions/0",
                "side": "previous",
            }
        ]
        data = history(
            make_round(
                "12",
                structured_unresolved=unresolved,
                result_lifecycle=lifecycle(status="no_tables"),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "12"), ["uncertainty"])
        item = digest["items"][0]
        self.assertIn(
            "notes/questions.json 记录不完整，无法判断变化", item["summary"]
        )
        self.assertIn("no usable question_id", item["detail"])
        self.assertIn("reason=missing_question_id", item["detail"])
        self.assertIn("pointer=/questions/0", item["detail"])
        self.assertIn("side=previous", item["detail"])
        self.assertTrue(item["candidate"])


# ---------------------------------------------------------------------------
# Models and restored files


class ModelAndRestoreTests(unittest.TestCase):
    def test_model_replaced_definition_and_call_events(self):
        events = [
            {
                "type": "model_replaced",
                "path": "analysis/train.py",
                "model": "SVC",
                "previous_model": "LogisticRegression",
                "before": "LogisticRegression",
                "after": "SVC",
                "locator": "line=10",
                "note": "同一模型绑定由上一轮的类变为新类。",
            },
            {
                "type": "model_definition_changed",
                "path": "analysis/train.py",
                "model": "SVC",
                "changed_params": [
                    {
                        "parameter": "C",
                        "before": 1.0,
                        "after": 2.0,
                        "before_text": "1.0",
                        "after_text": "2.0",
                    }
                ],
                "before": 1.0,
                "after": 2.0,
                "locator": "line=10",
            },
            {
                "type": "model_call_changed",
                "path": "analysis/train.py",
                "model": "SVC",
                "previous_model": "LogisticRegression",
                "before": "LogisticRegression",
                "after": "SVC",
                "call": "fit",
                "locator": "line=22",
            },
        ]
        data = history(
            make_round("03", model_changes=events, result_lifecycle=lifecycle())
        )
        digest = build_history_digest(data)
        self.assertEqual(
            round_kinds(digest, "03"),
            ["model_definition_changed", "model_replaced", "model_call_changed"],
        )
        replaced = items_of(digest, "model_replaced")[0]
        self.assertIn("模型由 LogisticRegression 替换为 SVC", replaced["summary"])
        self.assertIn("Python AST 静态分析，不证明执行", replaced["summary"])
        self.assertTrue(replaced["candidate"])
        self.assertIn("不导入或执行代码", replaced["boundary"])
        self.assertEqual(replaced["evidence"][0]["locator"], "line=10")
        definition = items_of(digest, "model_definition_changed")[0]
        self.assertIn("C 1.0 → 2.0", definition["summary"])
        self.assertIn("Python AST 静态分析，不证明执行", definition["summary"])
        call = items_of(digest, "model_call_changed")[0]
        self.assertIn("模型调用（fit）由 LogisticRegression 变为 SVC", call["summary"])
        self.assertIn("Python AST 静态分析，不证明执行", call["summary"])

    def test_top_level_model_events_are_deduplicated_and_truncation_noted(self):
        event = {
            "type": "model_replaced",
            "path": "analysis/train.py",
            "model": "SVC",
            "previous_model": "LogisticRegression",
            "before": "LogisticRegression",
            "after": "SVC",
            "locator": "line=10",
        }
        data = history(
            make_round("03", model_changes=[event], result_lifecycle=lifecycle()),
            model_tracking={
                "version": "0.1",
                "events": [copy.deepcopy(event)],
                "events_total": 3,
                "events_omitted": 2,
                "execution": {"confirmed": False, "reason": "static_analysis_only"},
            },
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "03"), ["model_replaced"])
        self.assertTrue(any("ModelTracking" not in note and "模型静态分析事件" in note for note in digest["notes"]))
        self.assertTrue(any("events_omitted" in note for note in digest["notes"]))

    def test_restored_files_code_and_protocol(self):
        code = {
            "round_id": "04",
            "previous_round_id": "03",
            "path": "analysis/train.py",
            "kind": "code",
            "category": "code",
            "target_round_id": "02",
            "matching_round_ids": ["02"],
            "locator": "whole file",
            "note": "该文件与更早轮次字节级一致。",
        }
        protocol = {
            "round_id": "04",
            "previous_round_id": "03",
            "path": "protocol/analysis_plan.md",
            "kind": "protocol",
            "category": "protocol",
            "target_round_id": "01",
            "matching_round_ids": ["01"],
            "locator": "whole file",
        }
        data = history(
            make_round(
                "04",
                restored_files=[protocol, code],
                result_lifecycle=lifecycle(),
            ),
            restored_files=[copy.deepcopy(code), copy.deepcopy(protocol)],
        )
        digest = build_history_digest(data)
        self.assertEqual(
            round_kinds(digest, "04"), ["restored_code", "restored_protocol"]
        )
        restored_code = items_of(digest, "restored_code")[0]
        self.assertIn(
            "代码/配置文件 analysis/train.py 恢复到第 02 轮的版本",
            restored_code["summary"],
        )
        self.assertIn("字节级一致", restored_code["summary"])
        self.assertTrue(restored_code["candidate"])
        self.assertIn("文件恢复不自动抑制方法/模型变化事件", restored_code["boundary"])
        self.assertEqual(
            restored_code["evidence"],
            [{"path": "analysis/train.py", "locator": "whole file"}],
        )
        restored_protocol = items_of(digest, "restored_protocol")[0]
        self.assertIn("方案文件 protocol/analysis_plan.md 恢复到第 01 轮的版本", restored_protocol["summary"])
        self.assertIn("不表示执行、结论或研究方案语义一致", restored_protocol["boundary"])

    def test_restored_file_without_target_round_uses_earlier_wording(self):
        raw = {
            "path": "analysis/run.py",
            "kind": "code",
            "locator": "whole file",
        }
        data = history(
            make_round("05", restored_files=[raw], result_lifecycle=lifecycle())
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "05"), ["restored_code"])
        self.assertIn("恢复到更早轮次的版本", digest["items"][0]["summary"])


# ---------------------------------------------------------------------------
# Optional newer fields: parameters, claims, questions, narrative


class OptionalFieldTests(unittest.TestCase):
    def test_protocol_parameter_changes_per_round(self):
        change = {
            "parameter": "fdr_threshold",
            "before": 0.05,
            "after": 0.10,
            "before_text": "0.05",
            "after_text": "0.10",
            "path": "protocol/analysis_plan.md",
            "locator": "line=12",
            "before_locator": "line=10",
            "source": "protocol_parameter",
        }
        data = history(
            make_round("05", parameter_changes=[change], result_lifecycle=lifecycle())
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "05"), ["protocol_parameter"])
        item = digest["items"][0]
        self.assertIn("protocol fdr_threshold 0.05 → 0.10", item["summary"])
        self.assertIn("protocol/analysis_plan.md", item["summary"])
        self.assertFalse(item["candidate"])
        self.assertIn("不代表分析实际按该参数执行", item["boundary"])
        self.assertEqual(
            item["evidence"],
            [
                {
                    "path": "protocol/analysis_plan.md",
                    "locator": "line=12",
                    "before_locator": "line=10",
                }
            ],
        )

    def test_top_level_round_keyed_parameter_changes_and_added_removed(self):
        data = history(
            make_round("02", result_lifecycle=lifecycle()),
            make_round("03", result_lifecycle=lifecycle()),
            parameter_changes={
                "02": [
                    {
                        "parameter": "alpha",
                        "before": 0.10,
                        "after": 0.05,
                        "before_text": "0.10",
                        "after_text": "0.05",
                        "path": "config/analysis.yaml",
                        "locator": "line=3",
                    }
                ],
                "03": {
                    "added_parameters": [
                        {"parameter": "n_bootstrap", "after": 500, "after_text": "500"}
                    ],
                    "removed_parameters": ["old_flag"],
                },
            },
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "02"), ["protocol_parameter"])
        self.assertIn("protocol alpha 0.10 → 0.05", round_items(digest, "02")[0]["summary"])
        round_three = round_items(digest, "03")
        self.assertEqual(round_kinds(digest, "03"), ["protocol_parameter", "protocol_parameter"])
        summaries = " ".join(item["summary"] for item in round_three)
        self.assertIn("protocol n_bootstrap 新增参数 500", summaries)
        self.assertIn("protocol old_flag 移除参数", summaries)

    def test_claim_status_change_and_claim_added(self):
        claims = [
            {
                "claim_id": "C-1",
                "change": "status_changed",
                "before_status": "supported",
                "after_status": "retracted",
                "path": "claims/claims.json",
                "locator": "line=9",
                "previous_locator": "line=7",
            },
            {
                "claim_id": "C-2",
                "change": "introduced",
                "after_status": "proposed",
                "path": "claims/claims.json",
                "locator": "line=15",
            },
        ]
        data = history(
            make_round("06", claims_change=claims, result_lifecycle=lifecycle())
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "06"), ["claim_change", "claim_change"])
        status_item = items_of(digest, "claim_change")[0]
        self.assertEqual(
            status_item["summary"],
            "第 06 轮：claim C-1 status supported → retracted",
        )
        self.assertFalse(status_item["candidate"])
        self.assertIn("不评价证据充分性", status_item["boundary"])
        self.assertEqual(
            status_item["evidence"],
            [
                {
                    "path": "claims/claims.json",
                    "locator": "line=9",
                    "before_locator": "line=7",
                }
            ],
        )
        second = items_of(digest, "claim_change")[1]
        self.assertIn("claim C-2 introduced", second["summary"])
        self.assertIn("（status proposed）", second["summary"])

    def test_claims_questions_payload_contains_claims_and_questions(self):
        payload = {
            "claims": {
                "changes": [
                    {
                        "claim_id": "C-3",
                        "change": "statement_changed",
                        "before_status": "supported",
                        "after_status": "supported",
                        "before_statement": "Old wording.",
                        "after_statement": "New wording.",
                        "path": "claims/claims.json",
                        "locator": "line=4",
                        "previous_locator": "line=3",
                    }
                ],
                "added_claims": [],
                "removed_claims": [],
            },
            "questions": {
                "persistent": [
                    {
                        "question_id": "Q-2",
                        "status_before": "open",
                        "status_after": "open",
                        "added_notes": ["是否需要更大样本？"],
                        "note_count_before": 1,
                        "note_count_after": 2,
                        "path": "notes/questions.json",
                        "locator": "line=9",
                        "previous_locator": "line=7",
                    }
                ]
            },
        }
        data = history(
            make_round(
                "07", claims_questions=payload, result_lifecycle=lifecycle()
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "07"), ["claim_change", "question_persistent"])
        claim_item = items_of(digest, "claim_change")[0]
        self.assertIn("claim C-3 表述发生变化", claim_item["summary"])
        self.assertIn("（status supported）", claim_item["summary"])
        question_item = items_of(digest, "question_persistent")[0]
        self.assertEqual(
            question_item["summary"],
            "第 07 轮：question Q-2 持续 open 且有新增未解决 note",
        )
        self.assertIn("是否需要更大样本", question_item["detail"])
        self.assertFalse(question_item["candidate"])
        self.assertEqual(
            question_item["evidence"],
            [
                {
                    "path": "notes/questions.json",
                    "locator": "line=9",
                    "before_locator": "line=7",
                }
            ],
        )

    def test_top_level_question_entries_with_round_ids_are_attributed(self):
        entries = [
            {
                "round_id": "02",
                "question_id": "Q-3",
                "status_before": "open",
                "status_after": "open",
                "added_notes": ["新增未解决说明"],
                "path": "notes/questions.json",
                "locator": "line=5",
                "previous_locator": "line=4",
            },
            {
                "round_id": "03",
                "question_id": "Q-4",
                "status_before": "open",
                "status_after": "resolved",
                "change": "status_changed",
                "path": "notes/questions.json",
                "locator": "line=8",
            },
        ]
        data = history(
            make_round("02", result_lifecycle=lifecycle()),
            make_round("03", result_lifecycle=lifecycle()),
            question_changes=entries,
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "02"), ["question_persistent"])
        self.assertIn(
            "question Q-3 持续 open 且有新增未解决 note",
            round_items(digest, "02")[0]["summary"],
        )
        self.assertEqual(round_kinds(digest, "03"), ["question_change"])
        self.assertIn(
            "question Q-4 status open → resolved",
            round_items(digest, "03")[0]["summary"],
        )

    def test_legacy_question_persistence_is_a_candidate_item(self):
        qp = {
            "stable_since_round_id": "01",
            "stable_through_round_id": "03",
            "stable_round_count": 3,
            "round_ids": ["01", "02", "03"],
            "question_title": "Does training increase employment?",
            "question_excerpt": "Does training increase employment?",
            "question_path": "notes/research-log.md",
            "question_locator": "line=3",
            "evidence": [
                {
                    "round_id": "01",
                    "path": "notes/research-log.md",
                    "locator": "line=3",
                    "kind": "question_stable_start",
                },
                {
                    "round_id": "03",
                    "path": "notes/research-log.md",
                    "locator": "line=7",
                    "kind": "question_stable_latest",
                },
            ],
            "candidate": True,
            "note": "文字持续，不代表判断未变。",
        }
        data = history(
            make_round("03", question_persistence=qp, result_lifecycle=lifecycle())
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "03"), ["question_persistent"])
        item = digest["items"][0]
        self.assertIn("研究问题/假设「Does training increase employment?」", item["summary"])
        self.assertIn("自第 01 轮起保持稳定", item["summary"])
        self.assertIn("文字持续候选", item["summary"])
        self.assertTrue(item["candidate"])
        self.assertIn("不代表研究判断、结论或质量未变", item["boundary"])
        self.assertEqual(
            [entry["locator"] for entry in item["evidence"]], ["line=3", "line=7"]
        )
        self.assertEqual(item["paths"], ["notes/research-log.md"])

    def test_audit_claim_changes_are_read_with_out_evidence_path(self):
        audit_change = {
            "claim_id": "C-1",
            "change": "narrowed",
            "before": {"evidence": "suggestive", "disposition": "active"},
            "after": {"evidence": "mixed", "disposition": "narrowed"},
            "note": "Audit limits the claim.",
            "statement": "Program participation is associated with employment.",
        }
        data = history(
            make_round("02", claim_changes=[audit_change], result_lifecycle=lifecycle())
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "02"), ["claim_change"])
        item = digest["items"][0]
        self.assertIn("claim C-1 narrowed", item["summary"])
        self.assertIn("evidence: suggestive → mixed", item["summary"])
        self.assertIn("disposition: active → narrowed", item["summary"])
        self.assertEqual(item["evidence"], [])
        self.assertFalse(item["candidate"])

    def test_added_and_removed_claims_keep_payload_path(self):
        payload = {
            "ok": True,
            "path": "claims/claims.json",
            "changes": [],
            "added_claims": ["C-2"],
            "removed_claims": ["C-3"],
            "unresolved": [],
            "truncated": False,
        }
        data = history(
            make_round("07", claims_change=payload, result_lifecycle=lifecycle())
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "07"), ["claim_change", "claim_change"])
        first = round_items(digest, "07")[0]
        self.assertIn("claim C-2 新增", first["summary"])
        self.assertEqual(
            first["evidence"], [{"path": "claims/claims.json", "locator": ""}]
        )
        second = round_items(digest, "07")[1]
        self.assertIn("claim C-3 移除", second["summary"])
        self.assertEqual(
            second["evidence"], [{"path": "claims/claims.json", "locator": ""}]
        )

    def test_integrated_round_fields_deduplicated_with_claims_questions_wrapper(self):
        claim_change = {
            "claim_id": "C-1",
            "change": "status_changed",
            "before_status": "supported",
            "after_status": "retracted",
            "path": "claims/claims.json",
            "locator": "line=4",
            "previous_locator": "line=3",
            "round_id": "02",
        }
        question_persistent = {
            "question_id": "Q-1",
            "status_before": "open",
            "status_after": "open",
            "added_notes": ["新增说明"],
            "path": "notes/questions.json",
            "locator": "line=5",
            "previous_locator": "line=4",
            "round_id": "02",
        }
        question_change = {
            "question_id": "Q-2",
            "change": "resolved",
            "status_before": "open",
            "status_after": "resolved",
            "path": "notes/questions.json",
            "locator": "line=8",
            "round_id": "02",
        }
        parameter_change = {
            "parameter": "fdr_threshold",
            "before": 0.05,
            "after": 0.10,
            "before_text": "0.05",
            "after_text": "0.10",
            "path": "protocol/analysis_plan.md",
            "locator": "line=1",
            "before_locator": "line=1",
            "round_id": "02",
        }
        conflict = {
            "claim_id": "C-9",
            "change": "status_changed",
            "before_status": "supported",
            "after_status": "retracted",
            "path": "claims/claims.json",
            "locator": "pointer=/claims/0",
            "previous_locator": "pointer=/claims/0",
            "round_id": "02",
        }
        record = make_round(
            "02",
            claims_changes=[claim_change],
            claims_added=["C-3"],
            claims_removed=["C-2"],
            structured_questions=[question_persistent],
            question_changes=[question_change],
            parameter_changes=[parameter_change],
            narrative_changes=[
                {
                    "kind": "conclusion_reversal",
                    "path": "report/paper.md",
                    "before": "The model generalizes well.",
                    "after": "The model fails on held-out data.",
                    "before_locator": "line=1",
                    "after_locator": "line=1",
                    "cues": ["antonym:generalizes→fails"],
                    "certainty": "candidate",
                }
            ],
            narrative_high_signal=True,
            claims_questions={
                "claims": {
                    "changes": [copy.deepcopy(claim_change)],
                    "added_claims": ["C-3"],
                    "removed_claims": ["C-2"],
                },
                "questions": {
                    "persistent": [copy.deepcopy(question_persistent)],
                    "changes": [copy.deepcopy(question_change)],
                    "resolved": ["Q-2"],
                    "opened": [],
                },
            },
            structured_unresolved=[
                {
                    "path": "protocol/analysis_plan.md",
                    "status": "parse_error",
                    "reason": "structured_parse_error",
                    "detail": "结构化文档解析失败。",
                }
            ],
            result_lifecycle=lifecycle(status="no_tables"),
        )
        digest = build_history_digest(history(record), max_items=32)
        self.assertEqual(
            digest["counts"],
            {
                "claim_change": 3,
                "narrative_candidate": 1,
                "protocol_parameter": 1,
                "question_change": 1,
                "question_persistent": 1,
                "uncertainty": 1,
            },
        )
        self.assertEqual(
            round_kinds(digest, "02"),
            [
                "uncertainty",
                "protocol_parameter",
                "claim_change",
                "claim_change",
                "claim_change",
                "question_persistent",
                "question_change",
                "narrative_candidate",
            ],
        )
        claim_summaries = [
            item["summary"] for item in items_of(digest, "claim_change")
        ]
        self.assertEqual(
            claim_summaries[0],
            "第 02 轮：claim C-1 status supported → retracted",
        )
        self.assertIn("claim C-3 新增", claim_summaries[1])
        self.assertIn("claim C-2 移除", claim_summaries[2])
        uncertainty = items_of(digest, "uncertainty")[0]
        self.assertIn("protocol/analysis_plan.md 解析失败", uncertainty["summary"])
        self.assertIn("无法判断变化", uncertainty["summary"])

    def test_single_round_top_level_optional_payload_without_round_id(self):
        data = history(
            make_round("02", result_lifecycle=lifecycle()),
            claims_change=[
                {
                    "claim_id": "C-9",
                    "before_status": "supported",
                    "after_status": "retracted",
                    "path": "claims/claims.json",
                    "locator": "line=4",
                }
            ],
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "02"), ["claim_change"])
        self.assertIn(
            "claim C-9 status supported → retracted",
            round_items(digest, "02")[0]["summary"],
        )

    def test_narrative_high_signal_candidate(self):
        candidate = {
            "kind": "conclusion_reversal",
            "path": "report/paper.md",
            "before": "The model generalizes well to new regions.",
            "after": "The model fails on held-out regions. We can no longer rely on it.",
            "before_lines": [12],
            "after_lines": [14, 15],
            "before_locator": "line=12",
            "after_locator": "lines=14-15",
            "cues": ["antonym:generalizes→fails", "negation:no longer"],
            "certainty": "candidate",
            "note": "候选，不裁决。",
        }
        payload = {
            "version": "0.1",
            "available": True,
            "candidates": [candidate],
            "text_changed": True,
            "high_signal": True,
            "truncated": False,
            "notes": [],
        }
        data = history(
            make_round("08", narrative_changes=payload, result_lifecycle=lifecycle())
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "08"), ["narrative_candidate"])
        item = digest["items"][0]
        self.assertIn("结论/限定/假设/结果失效候选，需核对原文", item["summary"])
        self.assertIn("结论反转", item["summary"])
        self.assertIn("report/paper.md", item["summary"])
        self.assertIn("The model generalizes well", item["summary"])
        self.assertIn("The model fails", item["summary"])
        self.assertTrue(item["candidate"])
        self.assertIn("不裁决结论对错", item["boundary"])
        self.assertEqual(
            item["evidence"],
            [
                {
                    "path": "report/paper.md",
                    "locator": "lines=14-15",
                    "before_locator": "line=12",
                }
            ],
        )
        self.assertIn("antonym:generalizes→fails", item["detail"])

    def test_narrative_plain_text_and_generic_text_change(self):
        plain_payload = {
            "available": True,
            "text_changed": True,
            "high_signal": False,
            "candidates": [
                {
                    "kind": "text_changed",
                    "path": "notes/log.md",
                    "before": "The baseline sample covers 2010-2020.",
                    "after": "The baseline sample covers 2010-2019.",
                    "before_locator": "line=3",
                    "after_locator": "line=3",
                }
            ],
            "truncated": False,
        }
        generic_payload = {
            "available": True,
            "text_changed": True,
            "high_signal": False,
            "candidates": [],
            "truncated": False,
        }
        data = history(
            make_round("09", narrative_changes=plain_payload, result_lifecycle=lifecycle()),
            make_round("10", narrative_changes=generic_payload, result_lifecycle=lifecycle()),
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "09"), ["narrative_text"])
        plain = round_items(digest, "09")[0]
        self.assertIn("文本变化", plain["summary"])
        self.assertIn("2010-2020", plain["summary"])
        self.assertIn("2010-2019", plain["summary"])
        self.assertTrue(plain["candidate"])
        self.assertIn("属于文本对照候选", plain["boundary"])
        self.assertEqual(round_kinds(digest, "10"), ["narrative_text"])
        generic = round_items(digest, "10")[0]
        self.assertIn("未识别到高信号候选", generic["summary"])
        self.assertEqual(generic["evidence"], [])

    def test_narrative_high_signal_flag_promotes_candidate_kind(self):
        payload = {
            "available": True,
            "text_changed": True,
            "high_signal": True,
            "candidates": [
                {
                    "kind": "text_changed",
                    "path": "report/paper.md",
                    "before": "Results hold for the full sample.",
                    "after": "Results hold only under a revised specification.",
                    "before_locator": "line=20",
                    "after_locator": "line=21",
                }
            ],
        }
        data = history(
            make_round("11", narrative_changes=payload, result_lifecycle=lifecycle())
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "11"), ["narrative_candidate"])
        item = digest["items"][0]
        self.assertIn("结论/限定/假设/结果失效候选，需核对原文", item["summary"])
        self.assertTrue(item["candidate"])

    def test_narrative_locator_falls_back_to_line_numbers(self):
        payload = {
            "available": True,
            "text_changed": True,
            "high_signal": True,
            "candidates": [
                {
                    "kind": "result_invalidation_candidate",
                    "path": "report/paper.md",
                    "before": "The effect is robust.",
                    "after": "The effect is no longer robust.",
                    "before_lines": [30],
                    "after_lines": [31, 32],
                }
            ],
        }
        data = history(
            make_round("12", narrative_changes=payload, result_lifecycle=lifecycle())
        )
        item = build_history_digest(data)["items"][0]
        self.assertEqual(
            item["evidence"],
            [
                {
                    "path": "report/paper.md",
                    "locator": "lines=31-32",
                    "before_locator": "line=30",
                }
            ],
        )

    def test_narrative_truncated_records_note(self):
        payload = {
            "available": True,
            "text_changed": True,
            "high_signal": False,
            "candidates": [],
            "truncated": True,
        }
        data = history(
            make_round("13", narrative_changes=payload, result_lifecycle=lifecycle())
        )
        digest = build_history_digest(data)
        self.assertTrue(any("narrative_changes" in note and "截断" in note for note in digest["notes"]))


# ---------------------------------------------------------------------------
# Fallbacks, baseline, ordering and truncation


class FallbackAndOrderingTests(unittest.TestCase):
    def test_method_text_file_fallbacks_without_high_signal_items(self):
        record = make_round(
            "06",
            methods_changed=True,
            method_changes=[
                {
                    "before": "OLS",
                    "after": "IV/2SLS",
                    "path": "analysis/run.do",
                    "before_path": "analysis/run.do",
                    "after_path": "analysis/run.do",
                    "before_locator": "line=8",
                    "after_locator": "line=10",
                }
            ],
            specification_changes=[
                {
                    "kind": "controls",
                    "before": "x1",
                    "after": "x1+x2",
                    "path": "analysis/run.do",
                    "before_path": "analysis/run.do",
                    "after_path": "analysis/run.do",
                    "before_locator": "line=12",
                    "after_locator": "line=12",
                }
            ],
            notes_changed=[
                {
                    "path": "notes/research-log.md",
                    "line": 5,
                    "excerpt": "限制条件：仅包含在职样本。",
                    "section": "Limitations",
                }
            ],
            files_modified=["analysis/run.do"],
            result_lifecycle=lifecycle(),
        )
        data = history(record)
        digest = build_history_digest(data)
        self.assertEqual(
            round_kinds(digest, "06"),
            ["method_change", "text_change", "file_change"],
        )
        method = items_of(digest, "method_change")[0]
        self.assertIn("方法/设定变化", method["summary"])
        self.assertIn("方法 OLS → IV/2SLS", method["summary"])
        self.assertIn("controls x1 → x1+x2", method["summary"])
        self.assertIn("不证明已执行", method["boundary"])
        self.assertFalse(method["candidate"])
        self.assertEqual(
            method["evidence"][0],
            {"path": "analysis/run.do", "locator": "line=10", "before_locator": "line=8"},
        )
        text_item = items_of(digest, "text_change")[0]
        self.assertIn("文本发生变化", text_item["summary"])
        self.assertIn("限制条件", text_item["summary"])
        self.assertEqual(
            text_item["evidence"],
            [{"path": "notes/research-log.md", "locator": "line=5"}],
        )
        file_item = items_of(digest, "file_change")[0]
        self.assertIn("文件变更（修改 1 个）", file_item["summary"])
        self.assertEqual(
            file_item["evidence"], [{"path": "analysis/run.do", "locator": ""}]
        )
        self.assertEqual(digest["counts"]["method_change"], 1)
        self.assertFalse(any("numeric_modified" in note for note in digest["notes"]))

    def test_no_change_round_uses_headline(self):
        data = history(
            bare_round(
                "07",
                event_type="no_change",
                headline="第 07 轮：仅格式变化，未检测到研究变化",
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "07"), ["no_change"])
        item = digest["items"][0]
        self.assertEqual(item["summary"], "第 07 轮：仅格式变化，未检测到研究变化")
        self.assertFalse(item["candidate"])
        self.assertIn("不代表研究没有发生实质变化", item["boundary"])
        self.assertEqual(item["evidence"], [])

    def test_event_type_fallbacks_for_result_change_and_unknown(self):
        data = history(
            bare_round("08", event_type="result_change", headline="第 08 轮：结果摘要变化"),
            bare_round("09", event_type="unknown", headline="第 09 轮：证据不足"),
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "08"), ["result_change"])
        self.assertIn("结果摘要变化", round_items(digest, "08")[0]["summary"])
        self.assertEqual(round_kinds(digest, "09"), ["uncertainty"])
        unknown = round_items(digest, "09")[0]
        self.assertIn("无法判断", unknown["summary"])
        self.assertTrue(unknown["candidate"])

    def test_event_type_narrative_candidate_fallback(self):
        data = history(
            bare_round(
                "11",
                event_type="narrative_change_candidate",
                headline="第 11 轮：结论表述变化",
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "11"), ["narrative_candidate"])
        item = digest["items"][0]
        self.assertIn("结论/限定/假设/结果失效候选，需核对原文", item["summary"])
        self.assertIn("结论表述变化", item["detail"])
        self.assertTrue(item["candidate"])
        self.assertEqual(item["evidence"], [])

    def test_baseline_round_from_initial_results(self):
        initial = [
            {
                "path": "results/main.csv",
                "row_key": "metric=AUC",
                "field": "AUC",
                "value": 0.70,
                "value_text": "0.70",
                "locator": "row=2",
            },
            {
                "path": "results/main.csv",
                "row_key": "metric=F1",
                "field": "F1",
                "value": 0.80,
                "value_text": "0.80",
                "locator": "row=3",
            },
        ]
        data = history(
            bare_round(
                "01",
                event_type="baseline",
                initial_results=initial,
                result_lifecycle=lifecycle(status="baseline"),
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "01"), ["baseline"])
        item = digest["items"][0]
        self.assertIn("基线轮，初始数值结果 2 项", item["summary"])
        self.assertIn("AUC = 0.70", item["summary"])
        self.assertEqual(
            [entry["locator"] for entry in item["evidence"]], ["row=2", "row=3"]
        )
        self.assertFalse(item["candidate"])
        self.assertIn("不代表研究结论、数据质量或进展", item["boundary"])

    def test_new_tables_fallback_and_deduplication_with_file_added(self):
        table = {
            "path": "results/new.csv",
            "rows": 2,
            "columns": 3,
            "numeric_value_count": 4,
            "numeric_fields": ["AUC"],
            "initial_values": [
                {"row_key": "metric=AUC", "field": "AUC", "value": 0.7, "value_text": "0.70", "locator": "row=2"}
            ],
            "summary": "新增结果表 results/new.csv（2 行 × 3 列）",
        }
        round_a = make_round("03", new_tables=[table], result_lifecycle=lifecycle())
        round_b = make_round(
            "04",
            new_tables=[copy.deepcopy(table)],
            result_lifecycle=lifecycle(
                events=[
                    {
                        "type": "file_added",
                        "path": "results/new.csv",
                        "parsed": True,
                        "rows_after": 2,
                        "columns_after": 3,
                        "numeric_value_count": 4,
                    }
                ]
            ),
        )
        digest = build_history_digest(history(round_a, round_b))
        self.assertEqual(round_kinds(digest, "03"), ["file_added"])
        round_three = round_items(digest, "03")[0]
        self.assertIn("新增结果表 results/new.csv", round_three["summary"])
        self.assertEqual(round_three["evidence"][0]["path"], "results/new.csv")
        self.assertEqual(round_three["evidence"][0]["locator"], "row=2")
        # Round 04 already has a lifecycle file_added for the same path.
        self.assertEqual(round_kinds(digest, "04"), ["file_added"])
        self.assertEqual(len(round_items(digest, "04")), 1)

    def test_priority_order_and_round_order(self):
        initial = [
            {
                "path": "results/main.csv",
                "field": "AUC",
                "value": 0.70,
                "value_text": "0.70",
                "locator": "row=2",
            }
        ]
        group = make_group()
        lifecycle_events = [
            {
                "type": "numeric_modified",
                "path": "results/a.xlsx",
                "row_key": "metric=AUC",
                "field": "AUC",
                "before": 0.70,
                "after": 0.56,
                "before_text": "0.70",
                "after_text": "0.56",
                "locator": "row=2",
                "before_locator": "row=2",
                "matching": "key",
                "source": "matched_cell",
            },
            {
                "type": "numeric_modified",
                "path": "results/b.dta",
                "row_key": "metric=AUC",
                "field": "AUC",
                "before": 0.70,
                "after": 0.56,
                "before_text": "0.70",
                "after_text": "0.56",
                "locator": "row=3",
                "before_locator": "row=3",
                "matching": "key",
                "source": "matched_cell",
            },
            {
                "type": "numeric_removed",
                "path": "results/main.csv",
                "row_key": "model=B",
                "field": "RM",
                "before": 0.5,
                "before_text": "0.50",
                "locator": "row=9",
                "before_locator": "row=8",
                "matching": "key",
                "source": "matched_cell",
                "before_state": "numeric",
                "after_state": "missing",
            },
            {
                "type": "indeterminate",
                "path": "results/main.csv",
                "row_key": "model=C",
                "field": "AUC",
                "before_text": "0.25",
                "after_text": "pending",
                "locator": "row=10",
                "before_locator": "row=10",
                "reason": "numeric_to_non_numeric",
            },
            {
                "type": "file_deleted",
                "path": "results/old.csv",
                "matching": "key",
                "numeric_value_count": 2,
                "rows_before": 2,
                "columns_before": 2,
            },
            {
                "type": "column_deleted",
                "path": "results/main.csv",
                "column": "note",
                "locator": "row=1",
                "numeric_value_count": 1,
            },
            {
                "type": "row_deleted",
                "path": "results/main.csv",
                "row_key": "model=A",
                "locator": "row=4",
                "matching": "key",
                "numeric_value_count": 2,
            },
            {
                "type": "historical_result_restored",
                "path": "results/main.csv",
                "row_key": "model=A",
                "field": "AUC",
                "before": 0.56,
                "before_text": "0.56",
                "after": 0.70,
                "after_text": "0.70",
                "locator": "row=2",
                "before_locator": "row=2",
                "target_round_id": "01",
                "target_locator": "row=4",
                "matching": "key",
            },
            {
                "type": "row_added",
                "path": "results/main.csv",
                "row_key": "model=D",
                "locator": "row=11",
                "matching": "key",
                "numeric_value_count": 2,
            },
            {
                "type": "column_added",
                "path": "results/main.csv",
                "column": "se",
                "locator": "row=1",
                "numeric_value_count": 2,
            },
            {
                "type": "file_added",
                "path": "results/new.csv",
                "matching": "key",
                "parsed": True,
                "rows_after": 2,
                "columns_after": 2,
                "numeric_value_count": 2,
            },
        ]
        narrative = {
            "available": True,
            "text_changed": True,
            "high_signal": True,
            "candidates": [
                {
                    "kind": "qualifier_change_candidate",
                    "path": "report/paper.md",
                    "before": "The effect holds for all firms.",
                    "after": "The effect holds only for small firms.",
                    "before_locator": "line=8",
                    "after_locator": "line=9",
                },
                {
                    "kind": "text_changed",
                    "path": "notes/log.md",
                    "before": "Wording A.",
                    "after": "Wording B.",
                    "before_locator": "line=2",
                    "after_locator": "line=2",
                },
            ],
        }
        record = make_round(
            "02",
            table_changes=[
                table_change("results/a.xlsx", locator="row=2", before_locator="row=2"),
                table_change("results/b.dta", locator="row=3", before_locator="row=3"),
                table_change(
                    "results/main.csv",
                    field="F1",
                    before=0.10,
                    after=0.20,
                    row_key="metric=F1",
                    locator="row=5",
                    before_locator="row=5",
                ),
            ],
            related_result_groups=[group],
            result_lifecycle=lifecycle(events=lifecycle_events),
            model_changes=[
                {
                    "type": "model_replaced",
                    "path": "analysis/train.py",
                    "model": "SVC",
                    "previous_model": "LogisticRegression",
                    "before": "LogisticRegression",
                    "after": "SVC",
                    "locator": "line=10",
                }
            ],
            restored_files=[
                {
                    "path": "analysis/run.py",
                    "kind": "code",
                    "target_round_id": "01",
                    "locator": "whole file",
                }
            ],
            parameter_changes=[
                {
                    "parameter": "fdr_threshold",
                    "before": 0.05,
                    "after": 0.10,
                    "before_text": "0.05",
                    "after_text": "0.10",
                    "path": "protocol/analysis_plan.md",
                    "locator": "line=6",
                    "before_locator": "line=5",
                }
            ],
            claims_change=[
                {
                    "claim_id": "C-1",
                    "before_status": "supported",
                    "after_status": "retracted",
                    "path": "claims/claims.json",
                    "locator": "line=4",
                }
            ],
            claims_questions={
                "questions": {
                    "persistent": [
                        {
                            "question_id": "Q-1",
                            "status_before": "open",
                            "status_after": "open",
                            "added_notes": ["新增未解决 note"],
                            "path": "notes/questions.json",
                            "locator": "line=3",
                            "previous_locator": "line=2",
                        }
                    ]
                }
            },
            narrative_changes=narrative,
        )
        baseline = bare_round(
            "01",
            event_type="baseline",
            initial_results=initial,
            result_lifecycle=lifecycle(status="baseline"),
        )
        digest = build_history_digest(history(baseline, record), max_items=32)
        expected_round_two = [
            "related_result",
            "numeric_modified",
            "numeric_removed",
            "indeterminate",
            "file_deleted",
            "column_deleted",
            "row_deleted",
            "historical_result_restored",
            "restored_code",
            "model_replaced",
            "row_added",
            "column_added",
            "file_added",
            "protocol_parameter",
            "claim_change",
            "question_persistent",
            "narrative_candidate",
            "narrative_text",
        ]
        self.assertEqual(round_kinds(digest, "01"), ["baseline"])
        self.assertEqual(round_kinds(digest, "02"), expected_round_two)
        self.assertEqual([item["round_id"] for item in digest["items"]][:1], ["01"])
        grouped = items_of(digest, "related_result")[0]
        self.assertIn("（2 个来源）", grouped["summary"])
        self.assertEqual(len(items_of(digest, "numeric_modified")), 1)
        self.assertIn("F1 0.10 → 0.20", items_of(digest, "numeric_modified")[0]["summary"])

    def test_counts_omitted_and_truncation_order(self):
        rounds = []
        for index in range(1, 5):
            rid = f"{index:02d}"
            rounds.append(
                make_round(
                    rid,
                    event_type="result_change",
                    result_lifecycle=lifecycle(
                        events=[
                            {
                                "type": "numeric_modified_event_placeholder",
                            }
                        ]
                    ),
                    methods_changed=True,
                    method_changes=[
                        {
                            "before": "OLS",
                            "after": f"M{index}",
                            "path": f"analysis/run{index}.do",
                            "after_locator": "line=3",
                        }
                    ],
                )
            )
        data = history(*rounds)
        full = build_history_digest(data)
        self.assertEqual(len(full["items"]), 4)
        self.assertEqual(full["omitted"], 0)
        self.assertEqual(sum(full["counts"].values()), 4)
        truncated = build_history_digest(data, max_items=2)
        self.assertEqual(len(truncated["items"]), 2)
        self.assertEqual(truncated["omitted"], 2)
        self.assertEqual(sum(truncated["counts"].values()), 2)
        self.assertEqual(
            [item["round_id"] for item in truncated["items"]], ["01", "02"]
        )
        self.assertTrue(any("max_items=2" in note for note in truncated["notes"]))
        self.assertTrue(any("省略 2 条" in note for note in truncated["notes"]))
        zero = build_history_digest(data, max_items=0)
        self.assertEqual(zero["items"], [])
        self.assertEqual(zero["omitted"], 4)
        self.assertEqual(zero["counts"], {})
        self.assertTrue(any("max_items=0" in note for note in zero["notes"]))

    def test_within_round_priority_controls_truncation(self):
        record = make_round(
            "02",
            result_lifecycle=lifecycle(
                events=[
                    {
                        "type": "numeric_removed",
                        "path": "results/main.csv",
                        "row_key": "model=A",
                        "field": "AUC",
                        "before": 0.7,
                        "before_text": "0.70",
                        "locator": "row=2",
                        "before_locator": "row=2",
                        "source": "matched_cell",
                    }
                ]
            ),
            claims_change=[
                {
                    "claim_id": "C-1",
                    "before_status": "supported",
                    "after_status": "retracted",
                    "path": "claims/claims.json",
                    "locator": "line=4",
                }
            ],
        )
        digest = build_history_digest(history(record), max_items=1)
        self.assertEqual(kinds(digest), ["numeric_removed"])
        self.assertEqual(digest["omitted"], 1)
        self.assertIn("省略 1 条", " ".join(digest["notes"]))

    def test_truncation_keeps_one_item_per_round_before_extras(self):
        round_one = make_round(
            "01",
            event_type="baseline",
            initial_results=[
                {
                    "path": "results/main.csv",
                    "field": "AUC",
                    "value": 0.70,
                    "value_text": "0.70",
                    "locator": "row=2",
                }
            ],
            result_lifecycle=lifecycle(status="baseline"),
        )
        # Round 02 has three points: related result, numeric removed, text fallback.
        round_two = make_round(
            "02",
            table_changes=[
                table_change("results/a.xlsx", locator="row=2", before_locator="row=2"),
                table_change("results/b.dta", locator="row=3", before_locator="row=3"),
            ],
            related_result_groups=[make_group()],
            result_lifecycle=lifecycle(
                events=[
                    {
                        "type": "numeric_removed",
                        "path": "results/main.csv",
                        "row_key": "model=A",
                        "field": "AUC",
                        "before": 0.7,
                        "before_text": "0.70",
                        "locator": "row=2",
                        "before_locator": "row=2",
                        "source": "matched_cell",
                    }
                ]
            ),
            notes_changed=[{"path": "notes/log.md", "line": 3, "excerpt": "文本变化"}],
        )
        round_three = make_round(
            "03",
            claims_change=[
                {
                    "claim_id": "C-1",
                    "before_status": "supported",
                    "after_status": "retracted",
                    "path": "claims/claims.json",
                    "locator": "line=4",
                }
            ],
            result_lifecycle=lifecycle(),
        )
        data = history(round_one, round_two, round_three)
        full = build_history_digest(data)
        self.assertEqual(
            [(item["round_id"], item["kind"]) for item in full["items"]],
            [
                ("01", "baseline"),
                ("02", "related_result"),
                ("02", "numeric_removed"),
                ("03", "claim_change"),
            ],
        )
        truncated = build_history_digest(data, max_items=2)
        self.assertEqual(
            [(item["round_id"], item["kind"]) for item in truncated["items"]],
            [("01", "baseline"), ("02", "related_result")],
        )
        self.assertEqual(truncated["omitted"], 2)
        three = build_history_digest(data, max_items=3)
        self.assertEqual(
            [(item["round_id"], item["kind"]) for item in three["items"]],
            [
                ("01", "baseline"),
                ("02", "related_result"),
                ("03", "claim_change"),
            ],
        )
        self.assertEqual(three["omitted"], 1)

    def test_max_items_validation(self):
        data = history(make_round("01"))
        for invalid in (-1, True, "3", 1.5, None):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    build_history_digest(data, max_items=invalid)

    def test_rounds_only_present_in_top_level_fields_are_appended(self):
        group = make_group(round_id="07", paths=["results/a.xlsx", "results/b.dta"])
        data = {"rounds": [], "related_results": {"groups": [group]}}
        digest = build_history_digest(data)
        self.assertEqual([item["round_id"] for item in digest["items"]], ["07"])
        self.assertEqual(kinds(digest), ["related_result"])

    def test_code_only_fallback_and_isolated_code_change(self):
        data = history(
            bare_round(
                "05",
                code_changed=True,
                code_stats={"files": 2, "added": 10, "removed": 4, "source": "observations"},
            )
        )
        digest = build_history_digest(data)
        self.assertEqual(round_kinds(digest, "05"), ["code_change"])
        item = digest["items"][0]
        self.assertIn("代码发生变化（2 个文件，+10/-4 行）", item["summary"])
        self.assertIn("未识别到方法、模型或结果变化", item["boundary"])


# ---------------------------------------------------------------------------
# Robustness: empty/malformed input, evidence integrity, JSON-safety, mutation


class RobustnessTests(unittest.TestCase):
    def test_kind_labels_cover_every_emitted_kind(self):
        import roundweft.history_digest as digest_module

        self.assertEqual(
            set(HISTORY_DIGEST_KIND_LABELS), set(digest_module._KIND_PRIORITY)
        )
        for kind, label in HISTORY_DIGEST_KIND_LABELS.items():
            self.assertTrue(kind)
            self.assertIsInstance(label, str)
            self.assertTrue(label)

    def test_empty_and_non_mapping_history(self):
        for bad in (None, [], "history", 42):
            with self.subTest(bad=bad):
                digest = build_history_digest(bad)
                self.assertEqual(digest["version"], HISTORY_DIGEST_VERSION)
                self.assertEqual(digest["items"], [])
                self.assertEqual(digest["counts"], {})
                self.assertEqual(digest["omitted"], 0)
                self.assertTrue(digest["notes"])
                assert_json_safe(self, digest)

    def test_empty_mapping_and_malformed_rounds(self):
        digest = build_history_digest({})
        self.assertEqual(digest["items"], [])
        self.assertTrue(any("没有可用轮次" in note for note in digest["notes"]))
        malformed = build_history_digest({"rounds": "not-a-list"})
        self.assertEqual(malformed["items"], [])
        self.assertTrue(any("rounds 不是列表" in note for note in malformed["notes"]))
        assert_json_safe(self, malformed)

    def test_malformed_records_are_skipped_without_raising(self):
        data = {
            "rounds": [
                None,
                "round",
                {"title": "missing id"},
                {
                    "id": "01",
                    "event_type": "",
                    "headline": "",
                    "result_lifecycle": {
                        "events": [
                            None,
                            {"type": "numeric_removed"},
                            {"type": "row_deleted"},
                            {"type": "indeterminate"},
                            {"type": "not_a_real_type", "path": "x"},
                        ],
                        "unresolved": [None, "bad"],
                    },
                    "related_result_groups": [None, {"field": "AUC"}, {"paths": ["a"]}],
                    "table_changes": [None, {}, "bad"],
                    "model_changes": [None, {}, {"type": "model_replaced"}],
                    "restored_files": [None, {}, {"path": "x"}],
                    "claim_changes": [None, {}],
                    "parameter_changes": [None, {"parameter": "x"}],
                    "narrative_changes": [None, {}],
                    "initial_results": [None, {}],
                    "new_tables": [None, {}],
                    "question_persistence": None,
                },
            ],
            "restored_files": [None, "bad"],
            "model_tracking": {"events": [None, {}]},
            "result_lifecycle": {"events": [None], "unresolved": [None]},
            "related_results": {"groups": [None, {}]},
        }
        digest = build_history_digest(data)
        assert_json_safe(self, digest)
        self.assertEqual(
            [item["round_id"] for item in digest["items"]], ["01"]
        )
        # Nothing usable was recorded, so the round still gets a no-change item.
        self.assertEqual(kinds(digest), ["no_change"])
        self.assertTrue(any("已跳过" in note for note in digest["notes"]))

    def test_evidence_paths_come_only_from_input(self):
        paths = ["results/a.xlsx", "results/b.dta", "results/main.csv"]
        group = make_group()
        data = history(
            make_round(
                "02",
                table_changes=[
                    table_change("results/a.xlsx", locator="row=2", before_locator="row=2"),
                    table_change("results/b.dta", locator="row=3", before_locator="row=3"),
                    table_change("results/main.csv", field="F1", before=0.1, after=0.2, row_key="metric=F1", locator="row=5"),
                ],
                related_result_groups=[group],
                result_lifecycle=lifecycle(
                    events=[
                        {
                            "type": "numeric_removed",
                            "path": "results/main.csv",
                            "row_key": "model=A",
                            "field": "AUC",
                            "before": 0.7,
                            "before_text": "0.70",
                            "locator": "row=2",
                            "before_locator": "row=2",
                            "source": "matched_cell",
                        }
                    ]
                ),
                notes_changed=[{"path": "notes/log.md", "line": 4, "excerpt": "x"}],
            )
        )
        digest = build_history_digest(data)
        evidence_paths = {
            entry["path"]
            for item in digest["items"]
            for entry in item["evidence"]
        }
        item_paths = {path for item in digest["items"] for path in item["paths"]}
        self.assertTrue(evidence_paths)
        self.assertTrue(evidence_paths <= set(paths))
        self.assertTrue(item_paths <= set(paths))
        for item in digest["items"]:
            self.assertEqual(set(item.keys()), ITEM_KEYS)
            for entry in item["evidence"]:
                self.assertTrue(set(entry.keys()) <= EVIDENCE_KEYS)
                self.assertIn("path", entry)
                self.assertIn("locator", entry)
                self.assertIsInstance(entry["path"], str)
                self.assertIsInstance(entry["locator"], str)
                self.assertNotIn("before_locator", entry if not entry.get("before_locator") else {})
            self.assertIsInstance(item["candidate"], bool)
            self.assertIsInstance(item["paths"], list)
            self.assertIsInstance(item["evidence"], list)

    def test_output_is_json_safe_and_deterministic(self):
        data = history(
            make_round(
                "01",
                event_type="baseline",
                initial_results=[
                    {
                        "path": "results/main.csv",
                        "field": "AUC",
                        "value": 0.7,
                        "value_text": "0.70",
                        "locator": "row=2",
                    }
                ],
                result_lifecycle=lifecycle(status="baseline"),
            ),
            make_round(
                "02",
                table_changes=[
                    table_change("results/a.xlsx", locator="row=2"),
                    table_change("results/b.dta", locator="row=3"),
                ],
                related_result_groups=[make_group()],
                model_changes=[
                    {
                        "type": "model_replaced",
                        "path": "analysis/train.py",
                        "before": "LogisticRegression",
                        "after": "SVC",
                        "locator": "line=10",
                    }
                ],
                narrative_changes={
                    "available": True,
                    "text_changed": True,
                    "high_signal": True,
                    "candidates": [
                        {
                            "kind": "conclusion_reversal",
                            "path": "report/paper.md",
                            "before": "A",
                            "after": "B",
                            "before_locator": "line=1",
                            "after_locator": "line=2",
                        }
                    ],
                },
                result_lifecycle=lifecycle(),
            ),
        )
        first = build_history_digest(data)
        second = build_history_digest(json.loads(json.dumps(data, ensure_ascii=False)))
        self.assertEqual(first, second)
        assert_json_safe(self, first)
        self.assertEqual(first, build_history_digest(data))
        for item in first["items"]:
            self.assertEqual(set(item.keys()), ITEM_KEYS)
            self.assertEqual(item["round_id"], str(item["round_id"]))
            self.assertIn(item["round_id"], {"01", "02"})
            for key in ("summary", "detail", "boundary"):
                self.assertIsInstance(item[key], str)
                self.assertTrue(item[key])
            self.assertNotIn("nan", json.dumps(item, allow_nan=False).lower())

    def test_input_is_not_mutated(self):
        data = history(
            make_round(
                "01",
                event_type="baseline",
                initial_results=[
                    {
                        "path": "results/main.csv",
                        "field": "AUC",
                        "value": 0.7,
                        "value_text": "0.70",
                        "locator": "row=2",
                    }
                ],
                result_lifecycle=lifecycle(status="baseline"),
            ),
            make_round(
                "02",
                table_changes=[
                    table_change("results/a.xlsx", locator="row=2", before_locator="row=2"),
                    table_change("results/b.dta", locator="row=3", before_locator="row=3"),
                    table_change(
                        "results/main.csv",
                        field="F1",
                        before=0.1,
                        after=0.2,
                        row_key="metric=F1",
                        locator="row=5",
                    ),
                ],
                related_result_groups=[make_group()],
                result_lifecycle=lifecycle(
                    events=[
                        {
                            "type": "numeric_modified",
                            "path": "results/a.xlsx",
                            "row_key": "metric=AUC",
                            "field": "AUC",
                            "before": 0.70,
                            "after": 0.56,
                            "before_text": "0.70",
                            "after_text": "0.56",
                            "locator": "row=2",
                            "before_locator": "row=2",
                            "matching": "key",
                            "source": "matched_cell",
                        }
                    ]
                ),
                claims_change=[
                    {
                        "claim_id": "C-1",
                        "before_status": "supported",
                        "after_status": "retracted",
                        "path": "claims/claims.json",
                        "locator": "line=4",
                    }
                ],
                parameter_changes=[
                    {
                        "parameter": "fdr_threshold",
                        "before": 0.05,
                        "after": 0.10,
                        "path": "protocol/analysis_plan.md",
                        "locator": "line=6",
                    }
                ],
                narrative_changes={
                    "available": True,
                    "text_changed": True,
                    "high_signal": True,
                    "candidates": [
                        {
                            "kind": "conclusion_reversal",
                            "path": "report/paper.md",
                            "before": "A",
                            "after": "B",
                            "before_locator": "line=1",
                            "after_locator": "line=2",
                        }
                    ],
                },
            ),
        )
        before = copy.deepcopy(data)
        build_history_digest(data)
        self.assertEqual(data, before)

    def test_real_round_history_output_is_accepted(self):
        from roundweft.round_history import build_round_history

        audit = {
            "project": {"id": "proj-digest", "title": "Digest fixture"},
            "envelope": {"id": "env-digest", "version": 1, "round_ids": ["01", "02"]},
            "claims": [],
            "rounds": [
                {
                    "id": "01",
                    "title": "Baseline",
                    "summary": "Audit summary one.",
                    "claim_changes": [],
                },
                {
                    "id": "02",
                    "title": "Second round",
                    "summary": "Audit summary two.",
                    "claim_changes": [],
                },
            ],
        }
        real_history = build_round_history(
            audit=audit, round_evidence=None, observations=None
        )
        original = copy.deepcopy(real_history)
        digest = build_history_digest(real_history)
        self.assertEqual(real_history, original)
        assert_json_safe(self, digest)
        self.assertEqual(
            [item["round_id"] for item in digest["items"]], ["01", "02"]
        )
        # With no historical views the rounds must not look like "no change".
        self.assertTrue(all(item["kind"] == "uncertainty" for item in digest["items"]))
        for item in digest["items"]:
            self.assertIn("无法判断", item["summary"])

    def test_key_result_changes_supplement_table_changes(self):
        data = history(
            make_round("02", result_lifecycle=lifecycle()),
            key_result_changes=[
                {
                    "round_id": "02",
                    "path": "results/main.csv",
                    "row_key": "metric=AUC",
                    "field": "AUC",
                    "before": 0.70,
                    "after": 0.56,
                    "before_text": "0.70",
                    "after_text": "0.56",
                    "locator": "row=2",
                    "before_locator": "row=2",
                    "matching": "key",
                }
            ],
        )
        digest = build_history_digest(data)
        self.assertEqual(kinds(digest), ["numeric_modified"])
        item = digest["items"][0]
        self.assertIn("AUC 0.70 → 0.56", item["summary"])
        self.assertEqual(item["evidence"][0]["path"], "results/main.csv")


if __name__ == "__main__":
    unittest.main()
