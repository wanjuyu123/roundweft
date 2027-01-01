"""Tests for the Basic-mode mechanical observation report renderer."""

from __future__ import annotations

import copy
import re
import unittest
from collections import Counter
from pathlib import Path

from roundweft.basic_report import (
    BOUNDARY_TEXT,
    ORDER_DIFF_WARNING,
    SEMANTIC_ABSENT_TEXT,
    render_basic_report,
)

BANNED_SEMANTIC_LABELS = (
    "deepen",
    "correct",
    "expand",
    "maintain",
    "spin",
    "unclear",
    "深化",
    "修正",
    "拓展",
    "维护",
    "打转",
    "无法判断",
)


# ---------------------------------------------------------------------------
# Synthetic fixtures (no real project data)
# ---------------------------------------------------------------------------


def public_case_observation() -> dict:
    """A four-round synthetic record shaped like a real table-change case."""

    return {
        "observation_version": "0.1",
        "kind": "mechanical_observation",
        "generated_at": "2031-05-06T07:08:09+08:00",
        "project": {
            "id": "proj-0123456789ab",
            "title": "Synthetic Sweep Study",
            "root": "/tmp/synthetic-sweep-study",
        },
        "method": "git-history",
        "confidence": "high",
        "rounds": [
            {
                "id": "01",
                "title": "Add baseline analysis files",
                "source": {
                    "kind": "git",
                    "ref": "1111111",
                    "date": "2031-04-01",
                    "subject": "Add baseline",
                },
                "parent": None,
                "date": "2031-04-01",
                "files": {
                    "added": ["README.md", "analysis.py", "data/raw.csv"],
                    "modified": [],
                    "removed": [],
                    "renamed": [],
                },
                "categories": {
                    "research_record": {"count": 1, "paths": ["README.md"]},
                    "code": {"count": 1, "paths": ["analysis.py"]},
                    "raw": {"count": 1, "paths": ["data/raw.csv"]},
                },
                "code": {"changed_files": 1, "added_lines": 42, "removed_lines": 0},
                "tables": [],
                "repetition": {
                    "candidate": False,
                    "signals": [],
                    "exact_duplicate_files": [],
                    "note": "",
                },
                "notes": ["Initial synthetic round."],
                "inventory": [],
            },
            {
                "id": "06",
                "title": "Clarify README wording",
                "source": {
                    "kind": "git",
                    "ref": "2222222",
                    "date": "2031-04-08",
                    "subject": "Docs only",
                },
                "parent": {
                    "ref": "1111111",
                    "date": "2031-04-01",
                    "subject": "Add baseline",
                },
                "date": "2031-04-08",
                "files": {
                    "added": [],
                    "modified": ["README.md"],
                    "removed": [],
                    "renamed": [],
                },
                "categories": {
                    "research_record": {"count": 1, "paths": ["README.md"]}
                },
                "code": {"changed_files": 0, "added_lines": 0, "removed_lines": 0},
                "tables": [],
                "repetition": {
                    "candidate": True,
                    "signals": ["docs_metadata_only", "no_research_artifacts"],
                    "exact_duplicate_files": ["README.md"],
                    "note": "Only the README path changed; no research artifacts changed.",
                },
                "notes": [],
                "inventory": [],
            },
            {
                "id": "09",
                "title": "Update nuisance R2 table",
                "source": {
                    "kind": "git",
                    "ref": "3333333",
                    "date": "2031-04-15",
                    "subject": "Update table",
                },
                "parent": {
                    "ref": "2222222",
                    "date": "2031-04-08",
                    "subject": "Docs only",
                },
                "date": "2031-04-15",
                "files": {
                    "added": [],
                    "modified": [
                        "analysis.py",
                        "results/sweep_dgp1/nuisance_r2.csv",
                    ],
                    "removed": [],
                    "renamed": [],
                },
                "categories": {
                    "code": {"count": 1, "paths": ["analysis.py"]},
                    "result_table": {
                        "count": 1,
                        "paths": ["results/sweep_dgp1/nuisance_r2.csv"],
                    },
                },
                "code": {"changed_files": 1, "added_lines": 3, "removed_lines": 2},
                "tables": [
                    {
                        "path": "results/sweep_dgp1/nuisance_r2.csv",
                        "change": "modified",
                        "format": "csv",
                        "rows_before": 96,
                        "rows_after": 96,
                        "columns_before": 5,
                        "columns_after": 5,
                        "changed_rows": 46,
                        "changed_rows_ratio": 46 / 96,
                        "changed_fields": ["mcfadden_mean", "mcfadden_std"],
                        "fields": [
                            {
                                "name": "mcfadden_mean",
                                "changed": True,
                                "numeric_changed": True,
                                "mean_before": 0.4123,
                                "mean_after": 0.4387,
                                "median_before": 0.4010,
                                "median_after": 0.4302,
                                "direction": "increased",
                                "values_increased": 44,
                                "values_decreased": 2,
                                "min_delta": 0.0004,
                                "max_delta": 0.0521,
                            },
                            {
                                "name": "mcfadden_std",
                                "changed": True,
                                "numeric_changed": True,
                                "mean_before": 0.4921,
                                "mean_after": 0.4517,
                                "median_before": 0.4890,
                                "median_after": 0.4471,
                                "direction": "decreased",
                                "values_increased": 3,
                                "values_decreased": 43,
                                "min_delta": -0.0867,
                                "max_delta": -0.0002,
                            },
                        ],
                        "rows_added": 0,
                        "rows_removed": 0,
                        "note": "Synthetic table with 96 rows; 46 rows differ.",
                    }
                ],
                "repetition": {
                    "candidate": False,
                    "signals": [],
                    "exact_duplicate_files": [],
                    "note": "",
                },
                "notes": ["Synthetic table update; numeric values are invented."],
                "inventory": [],
            },
            {
                "id": "10",
                "title": "Add summary table and rename panel",
                "source": {
                    "kind": "git",
                    "ref": "4444444",
                    "date": "2031-04-20",
                    "subject": "Summary table",
                },
                "parent": {
                    "ref": "3333333",
                    "date": "2031-04-15",
                    "subject": "Update table",
                },
                "date": "2031-04-20",
                "files": {
                    "added": ["results/summary.csv"],
                    "modified": [],
                    "removed": [],
                    "renamed": [
                        {"from": "results/panel_old.csv", "to": "results/panel.csv"}
                    ],
                },
                "categories": {
                    "result_table": {
                        "count": 2,
                        "paths": ["results/panel.csv", "results/summary.csv"],
                    }
                },
                "code": {"changed_files": 0, "added_lines": 0, "removed_lines": 0},
                "tables": [
                    {
                        "path": "results/summary.csv",
                        "change": "added",
                        "format": "csv",
                        "rows_before": None,
                        "rows_after": 3,
                        "columns_before": None,
                        "columns_after": 4,
                        "changed_rows": None,
                        "changed_rows_ratio": None,
                        "changed_fields": [],
                        "fields": [],
                        "rows_added": 3,
                        "rows_removed": None,
                        "note": "New summary table.",
                    },
                    {
                        "path": "results/panel.csv",
                        "change": "modified",
                        "format": "csv",
                        "rows_before": 12,
                        "rows_after": 12,
                        "columns_before": 5,
                        "columns_after": 6,
                        "changed_rows": None,
                        "changed_rows_ratio": None,
                        "changed_fields": [],
                        "fields": [],
                        "rows_added": 0,
                        "rows_removed": 0,
                        "note": "Header changed; rows were not compared.",
                    },
                ],
                "repetition": {
                    "candidate": False,
                    "signals": [],
                    "exact_duplicate_files": [],
                    "note": "",
                },
                "notes": [],
                "inventory": [],
            },
        ],
        "summary": {
            "round_count": 4,
            "file_change_counts": {
                "added": 4,
                "modified": 3,
                "removed": 0,
                "renamed": 1,
                "total": 8,
            },
            "rounds_with_research_changes": ["01", "06", "09", "10"],
            "rounds_with_code_changes": ["01", "09"],
            "rounds_with_table_changes": ["09", "10"],
            "rounds_with_numeric_changes": ["09"],
            "numeric_change_totals": {
                "tables": 1,
                "rows": 46,
                "fields": 2,
            },
            "table_change_totals": {
                "changed_rows": 46,
                "rows_added": 3,
                "rows_removed": 0,
            },
            "repetition_candidate_ids": ["06"],
            "exact_duplicate_count": 1,
            "exact_duplicate_round_ids": ["06"],
            "inventory_only_round_ids": [],
            "limitations": ["Synthetic fixture limitation: values are invented for tests."],
        },
        "limitations": [
            "Only changed files are recorded.",
            "Synthetic fixture; no real project data.",
        ],
        "semantic_layer": {
            "included": False,
            "note": "Basic mode does not call a model.",
        },
    }


def minimal_round(**overrides) -> dict:
    round_item = {
        "id": "01",
        "title": "Minimal round",
        "source": {
            "kind": "git",
            "ref": "aaaaaaa",
            "date": "2031-01-01",
            "subject": "Minimal",
        },
        "parent": None,
        "date": "2031-01-01",
        "files": {"added": [], "modified": [], "removed": [], "renamed": []},
        "categories": {},
        "code": {"changed_files": 0, "added_lines": 0, "removed_lines": 0},
        "tables": [],
        "repetition": {
            "candidate": False,
            "signals": [],
            "exact_duplicate_files": [],
            "note": "",
        },
        "notes": [],
        "inventory": [],
    }
    round_item.update(overrides)
    return round_item


def minimal_observation(rounds: list | None = None) -> dict:
    return {
        "observation_version": "0.1",
        "kind": "mechanical_observation",
        "generated_at": "2031-05-06T07:08:09+08:00",
        "project": {"id": "proj-minimal", "title": "Minimal Observation", "root": "/tmp/minimal"},
        "method": "git-history",
        "confidence": "high",
        "rounds": rounds if rounds is not None else [],
        "summary": {},
        "limitations": [],
        "semantic_layer": {"included": False, "note": "No model call."},
    }


def _matching(mode: str, status: str, **overrides) -> dict:
    """Build a complete synthetic v0.2 ``matching`` object."""

    base = {
        "mode": mode,
        "status": status,
        "key_columns": [],
        "key_source": None,
        "reliable": status in {"matched", "order_only"},
        "order_changed": True if status == "order_only" else False if status == "matched" else None,
        "rows_matched": None,
        "rows_unmatched_before": None,
        "rows_unmatched_after": None,
        "positional_diff_rows": None,
        "positional_changed_fields": [],
        "note": "",
    }
    base.update(overrides)
    return base


def _numeric_source_field(name: str, before: float, after: float, direction: str, up: int, down: int, low: float, high: float) -> dict:
    return {
        "name": name,
        "changed": True,
        "numeric_changed": True,
        "mean_before": before,
        "mean_after": after,
        "median_before": before,
        "median_after": after,
        "direction": direction,
        "values_increased": up,
        "values_decreased": down,
        "min_delta": low,
        "max_delta": high,
    }


def _v012_tables() -> dict:
    """Shared synthetic table entries for the v0.2 fixtures."""

    equal_fields = [
        {
            "name": "score",
            "changed": False,
            "numeric_changed": False,
            "mean_before": 1.25,
            "mean_after": 1.25,
            "median_before": 1.2,
            "median_after": 1.2,
            "direction": "unchanged",
            "values_increased": 0,
            "values_decreased": 0,
            "min_delta": 0.0,
            "max_delta": 0.0,
        }
    ]
    positional_fields = [
        _numeric_source_field("estimate", 0.5, 0.7, "increased", 4, 1, 0.05, 0.4),
        _numeric_source_field("p_value", 0.2, 0.1, "decreased", 1, 4, -0.2, -0.01),
    ]
    numeric_fields = [
        _numeric_source_field("mcfadden_mean", 0.4123, 0.4387, "increased", 44, 2, 0.0004, 0.0521),
        _numeric_source_field("mcfadden_std", 0.4921, 0.4517, "decreased", 3, 43, -0.0867, -0.0002),
    ]
    return {
        "equal_fields": equal_fields,
        "positional_fields": positional_fields,
        "numeric_fields": numeric_fields,
        "order_only": {
            "path": "results/order_only.csv",
            "change": "modified",
            "format": "csv",
            "rows_before": 48,
            "rows_after": 48,
            "columns_before": 3,
            "columns_after": 3,
            "changed_rows": 0,
            "changed_rows_ratio": 0.0,
            "changed_fields": [],
            "fields": equal_fields,
            "rows_added": 0,
            "rows_removed": 0,
            "note": "Rows reordered; content multiset equal.",
            "matching": _matching(
                "content_multiset",
                "order_only",
                order_changed=True,
                rows_matched=48,
                rows_unmatched_before=0,
                rows_unmatched_after=0,
                positional_diff_rows=6,
                positional_changed_fields=["score"],
                note="Content multiset equal; only row order changed.",
            ),
        },
        "unmatched": {
            "path": "results/unmatched.csv",
            "change": "modified",
            "format": "csv",
            "rows_before": 20,
            "rows_after": 20,
            "columns_before": 4,
            "columns_after": 4,
            "changed_rows": 5,
            "changed_rows_ratio": 0.25,
            "changed_fields": ["estimate", "p_value"],
            "fields": positional_fields,
            "rows_added": 1,
            "rows_removed": 1,
            "note": "Positional differences only; no reliable key.",
            "matching": _matching(
                "unmatched",
                "unmatched",
                reliable=False,
                positional_diff_rows=5,
                positional_changed_fields=["estimate", "p_value"],
                rows_unmatched_before=1,
                rows_unmatched_after=1,
                note="No reliable record identity; positional differences are unverified.",
            ),
        },
        "inserted": {
            "path": "results/panel.csv",
            "change": "modified",
            "format": "csv",
            "rows_before": 12,
            "rows_after": 15,
            "columns_before": 3,
            "columns_after": 3,
            "changed_rows": 0,
            "changed_rows_ratio": 0.0,
            "changed_fields": [],
            "fields": [],
            "rows_added": 3,
            "rows_removed": 0,
            "note": "Three rows inserted with new keys.",
            "matching": _matching(
                "inferred_key",
                "matched",
                key_columns=["id"],
                key_source="inferred",
                rows_matched=12,
                rows_unmatched_before=0,
                rows_unmatched_after=3,
                positional_diff_rows=3,
                positional_changed_fields=[],
                note="Inferred key id matched 12 rows; 3 new keys added.",
            ),
        },
        "invalid_key": {
            "path": "results/declared_key.csv",
            "change": "modified",
            "format": "csv",
            "rows_before": 8,
            "rows_after": 8,
            "columns_before": 3,
            "columns_after": 3,
            "changed_rows": 2,
            "changed_rows_ratio": 0.25,
            "changed_fields": ["value"],
            "fields": [],
            "rows_added": 0,
            "rows_removed": 0,
            "note": "Declared key column is missing.",
            "matching": _matching(
                "unmatched",
                "unmatched",
                key_columns=["no_such_column"],
                key_source="declared",
                reliable=False,
                positional_diff_rows=2,
                positional_changed_fields=["value"],
                note="Declared key column 'no_such_column' is missing; table left unmatched.",
            ),
        },
        "numeric": {
            "path": "results/nuisance_r2.csv",
            "change": "modified",
            "format": "csv",
            "rows_before": 96,
            "rows_after": 96,
            "columns_before": 5,
            "columns_after": 5,
            "changed_rows": 46,
            "changed_rows_ratio": 46 / 96,
            "changed_fields": ["mcfadden_mean", "mcfadden_std"],
            "fields": numeric_fields,
            "rows_added": 0,
            "rows_removed": 0,
            "note": "Synthetic 96-row table; 46 rows differ.",
            "matching": _matching(
                "inferred_key",
                "matched",
                key_columns=["id", "arm"],
                key_source="inferred",
                rows_matched=96,
                rows_unmatched_before=0,
                rows_unmatched_after=0,
                positional_diff_rows=46,
                positional_changed_fields=["mcfadden_mean", "mcfadden_std"],
                note="Inferred composite key id+arm matched all 96 rows.",
            ),
        },
        "added_table": {
            "path": "results/summary.csv",
            "change": "added",
            "format": "csv",
            "rows_before": None,
            "rows_after": 3,
            "columns_before": None,
            "columns_after": 4,
            "changed_rows": None,
            "changed_rows_ratio": None,
            "changed_fields": [],
            "fields": [],
            "rows_added": 3,
            "rows_removed": None,
            "note": "New table not yet committed.",
            "matching": _matching(
                "not_applicable",
                "not_applicable",
                reliable=False,
                note="Added table; no previous side to compare.",
            ),
        },
        "working_unmatched": {
            "path": "results/legacy/estimates.csv",
            "change": "modified",
            "format": "csv",
            "rows_before": 20,
            "rows_after": 20,
            "columns_before": 4,
            "columns_after": 4,
            "changed_rows": 2,
            "changed_rows_ratio": 0.1,
            "changed_fields": ["estimate"],
            "fields": positional_fields[:1],
            "rows_added": 1,
            "rows_removed": 1,
            "note": "Positional differences only.",
            "matching": _matching(
                "unmatched",
                "unmatched",
                reliable=False,
                positional_diff_rows=2,
                positional_changed_fields=["estimate"],
                rows_unmatched_before=1,
                rows_unmatched_after=1,
                note="No reliable key in working tree comparison.",
            ),
        },
    }


def v012_observation() -> dict:
    """Synthetic observation v0.2 with reliable, order-only and unmatched tables."""

    t = _v012_tables()
    return {
        "observation_version": "0.2",
        "workspace_version": "0.1",
        "kind": "mechanical_observation",
        "generated_at": "2031-05-06T07:08:09+08:00",
        "project": {
            "id": "proj-v012-synthetic",
            "title": "Synthetic Matching Study",
            "root": "/tmp/synthetic-matching-study",
        },
        "method": "git-history",
        "confidence": "high",
        "rounds": [
            minimal_round(
                id="01",
                title="Add baseline analysis files",
                source={"kind": "git", "ref": "1111111", "date": "2031-04-01", "subject": "Add baseline"},
                date="2031-04-01",
                files={
                    "added": ["analysis.py", "README.md"],
                    "modified": [],
                    "removed": [],
                    "renamed": [],
                },
                categories={
                    "code": {"count": 1, "paths": ["analysis.py"]},
                    "research_record": {"count": 1, "paths": ["README.md"]},
                },
                code={"changed_files": 1, "added_lines": 42, "removed_lines": 0},
                notes=["Synthetic baseline round."],
            ),
            minimal_round(
                id="02",
                title="Reorder score table rows",
                source={"kind": "git", "ref": "2222222", "date": "2031-04-05", "subject": "Reorder rows"},
                parent={"ref": "1111111", "date": "2031-04-01", "subject": "Add baseline"},
                date="2031-04-05",
                files={"added": [], "modified": ["results/order_only.csv"], "removed": [], "renamed": []},
                categories={"result_table": {"count": 1, "paths": ["results/order_only.csv"]}},
                code={"changed_files": 0, "added_lines": 0, "removed_lines": 0},
                tables=[t["order_only"]],
                notes=["Only the row order changed."],
            ),
            minimal_round(
                id="03",
                title="Rewrite estimates table without a record key",
                source={"kind": "git", "ref": "3333333", "date": "2031-04-08", "subject": "Rewrite estimates"},
                parent={"ref": "2222222", "date": "2031-04-05", "subject": "Reorder rows"},
                date="2031-04-08",
                files={"added": [], "modified": ["results/unmatched.csv"], "removed": [], "renamed": []},
                categories={"result_table": {"count": 1, "paths": ["results/unmatched.csv"]}},
                code={"changed_files": 0, "added_lines": 0, "removed_lines": 0},
                tables=[t["unmatched"]],
                notes=["Unverified positional warning case."],
            ),
            minimal_round(
                id="04",
                title="Insert three new panel rows",
                source={"kind": "git", "ref": "4444444", "date": "2031-04-10", "subject": "Insert panel rows"},
                parent={"ref": "3333333", "date": "2031-04-08", "subject": "Rewrite estimates"},
                date="2031-04-10",
                files={"added": [], "modified": ["results/panel.csv"], "removed": [], "renamed": []},
                categories={"result_table": {"count": 1, "paths": ["results/panel.csv"]}},
                code={"changed_files": 0, "added_lines": 0, "removed_lines": 0},
                tables=[t["inserted"]],
                notes=["Insertion should count as added rows, not changed rows."],
            ),
            minimal_round(
                id="05",
                title="Edit table with an invalid declared key",
                source={"kind": "git", "ref": "5555555", "date": "2031-04-12", "subject": "Invalid declared key"},
                parent={"ref": "4444444", "date": "2031-04-10", "subject": "Insert panel rows"},
                date="2031-04-12",
                files={"added": [], "modified": ["results/declared_key.csv"], "removed": [], "renamed": []},
                categories={"result_table": {"count": 1, "paths": ["results/declared_key.csv"]}},
                code={"changed_files": 0, "added_lines": 0, "removed_lines": 0},
                tables=[t["invalid_key"]],
                notes=["Invalid declared key falls back to the unmatched warning."],
            ),
            minimal_round(
                id="06",
                title="Update nuisance R2 table by inferred key",
                source={"kind": "git", "ref": "6666666", "date": "2031-04-15", "subject": "Update nuisance R2"},
                parent={"ref": "5555555", "date": "2031-04-12", "subject": "Invalid declared key"},
                date="2031-04-15",
                files={
                    "added": [],
                    "modified": ["analysis.py", "results/nuisance_r2.csv"],
                    "removed": [],
                    "renamed": [],
                },
                categories={
                    "code": {"count": 1, "paths": ["analysis.py"]},
                    "result_table": {"count": 1, "paths": ["results/nuisance_r2.csv"]},
                },
                code={"changed_files": 1, "added_lines": 3, "removed_lines": 2},
                tables=[t["numeric"]],
                notes=["Synthetic numeric change; values are invented."],
            ),
        ],
        "summary": {
            "round_count": 6,
            "file_change_counts": {"added": 2, "modified": 6, "removed": 0, "renamed": 0, "total": 8},
            "rounds_with_research_changes": ["01", "02", "03", "04", "05", "06"],
            "rounds_with_code_changes": ["01", "06"],
            "rounds_with_table_changes": ["02", "03", "04", "05", "06"],
            "rounds_with_numeric_changes": ["06"],
            "numeric_change_totals": {"tables": 1, "rows": 46, "fields": 2},
            # Deliberately unsafe totals (they include multiset rows from the
            # unmatched table): the renderer must prefer reliable table counts.
            "table_change_totals": {"changed_rows": 46, "rows_added": 4, "rows_removed": 1},
            "row_matching_totals": {
                "declared_key": 0,
                "inferred_key": 2,
                "content_multiset": 1,
                "unmatched": 2,
                "not_applicable": 0,
            },
            "rounds_with_row_order_changes": ["02"],
            "rounds_with_unmatched_tables": ["03", "05"],
            "repetition_candidate_ids": [],
            "exact_duplicate_count": 0,
            "inventory_only_round_ids": [],
            "limitations": ["Synthetic fixture limitation: values are invented."],
        },
        "working_state": {
            "available": True,
            "kind": "git_working_tree",
            "status": "changed",
            "base": {
                "kind": "head",
                "ref": "6666666",
                "subject": "Update nuisance R2 table by inferred key",
                "run_id": None,
                "generated_at": None,
            },
            "files": {"added": ["results/summary.csv"], "modified": ["analysis.py"], "removed": [], "renamed": []},
            "categories": {
                "code": {"count": 1, "paths": ["analysis.py"]},
                "result_table": {"count": 1, "paths": ["results/summary.csv"]},
            },
            "code": {"changed_files": 1, "added_lines": 12, "removed_lines": 3},
            "tables": [t["added_table"], t["working_unmatched"]],
            "summary": {
                "file_change_counts": {"added": 1, "modified": 1, "removed": 0, "renamed": 0, "total": 2},
                "table_change_totals": {"changed_rows": 2, "rows_added": 4, "rows_removed": 1},
                "numeric_change_totals": {"tables": 1, "rows": 2, "fields": 1},
                "row_matching_totals": {
                    "declared_key": 0,
                    "inferred_key": 0,
                    "content_multiset": 0,
                    "unmatched": 1,
                    "not_applicable": 1,
                },
            },
            "notes": ["Synthetic uncommitted working-tree changes."],
            "limitations": ["Working-state view compares visible files against HEAD only."],
        },
        "since_last_run": {
            "available": True,
            "kind": "local_baseline",
            "status": "changed",
            "base": {
                "kind": "previous_run",
                "ref": "0003",
                "subject": "Previous Basic run",
                "run_id": "0003",
                "generated_at": "2031-05-05T07:00:00+08:00",
            },
            "files": {"added": [], "modified": ["results/panel.csv"], "removed": [], "renamed": []},
            "categories": {"result_table": {"count": 1, "paths": ["results/panel.csv"]}},
            "code": {"changed_files": 0, "added_lines": 0, "removed_lines": 0},
            "tables": [t["inserted"]],
            "summary": {
                "file_change_counts": {"added": 0, "modified": 1, "removed": 0, "renamed": 0, "total": 1},
                "table_change_totals": {"changed_rows": 0, "rows_added": 3, "rows_removed": 0},
                "numeric_change_totals": {"tables": 0, "rows": 0, "fields": 0},
                "row_matching_totals": {
                    "declared_key": 0,
                    "inferred_key": 1,
                    "content_multiset": 0,
                    "unmatched": 0,
                    "not_applicable": 0,
                },
            },
            "notes": ["One table changed since the previous Basic run."],
            "limitations": [],
        },
        "limitations": [
            "Only changed files are recorded.",
            "Synthetic v0.2 fixture; no real project data.",
        ],
        "semantic_layer": {"included": False, "note": "Basic mode does not call a model."},
    }


def v012_demo_observation() -> dict:
    """Smaller synthetic v0.2 record used for the public demo and screenshot."""

    t = _v012_tables()
    base = v012_observation()
    rounds = [base["rounds"][0], base["rounds"][1], base["rounds"][5]]
    # Round 03 also carries the unmatched positional-only table so the warning
    # appears in the round timeline without growing the demo timeline.
    rounds[2] = copy.deepcopy(rounds[2])
    rounds[2]["id"] = "03"
    rounds[2]["title"] = "Update nuisance R2 and legacy estimates tables"
    rounds[2]["source"] = {
        "kind": "git",
        "ref": "6666666",
        "date": "2031-04-15",
        "subject": "Update nuisance R2 and estimates tables",
    }
    rounds[2]["parent"] = {
        "ref": "2222222",
        "date": "2031-04-05",
        "subject": "Reorder score table rows",
    }
    rounds[2]["date"] = "2031-04-15"
    rounds[2]["tables"] = [t["numeric"], t["unmatched"]]
    rounds[2]["files"] = {
        "added": [],
        "modified": ["analysis.py", "results/nuisance_r2.csv", "results/unmatched.csv"],
        "removed": [],
        "renamed": [],
    }
    rounds[2]["categories"] = {
        "code": {"count": 1, "paths": ["analysis.py"]},
        "result_table": {"count": 2, "paths": ["results/nuisance_r2.csv", "results/unmatched.csv"]},
    }
    rounds[2]["notes"] = ["Synthetic table update; numeric values are invented.", "The second table has no reliable record key."]
    demo = copy.deepcopy(base)
    demo["project"]["title"] = "Synthetic Rerun Study"
    demo["project"]["id"] = "proj-v012-demo"
    demo["rounds"] = rounds
    demo["summary"] = {
        "round_count": 3,
        "file_change_counts": {"added": 2, "modified": 4, "removed": 0, "renamed": 0, "total": 6},
        "rounds_with_research_changes": ["01", "02", "03"],
        "rounds_with_code_changes": ["01", "03"],
        "rounds_with_table_changes": ["02", "03"],
        "rounds_with_numeric_changes": ["03"],
        "numeric_change_totals": {"tables": 1, "rows": 46, "fields": 2},
        "table_change_totals": {"changed_rows": 46, "rows_added": 1, "rows_removed": 1},
        "row_matching_totals": {
            "declared_key": 0,
            "inferred_key": 1,
            "content_multiset": 1,
            "unmatched": 1,
            "not_applicable": 0,
        },
        "rounds_with_row_order_changes": ["02"],
        "rounds_with_unmatched_tables": ["03"],
        "repetition_candidate_ids": [],
        "exact_duplicate_count": 0,
        "inventory_only_round_ids": [],
        "limitations": ["Synthetic demo fixture: all numbers are invented."],
    }
    demo["working_state"] = {
        "available": True,
        "kind": "git_working_tree",
        "status": "changed",
        "base": {"kind": "head", "ref": "6666666", "subject": "Update nuisance R2 and estimates tables", "run_id": None, "generated_at": None},
        "files": {"added": [], "modified": ["analysis.py", "results/legacy/estimates.csv", "README.md"], "removed": [], "renamed": []},
        "categories": {
            "documentation": {"count": 1, "paths": ["README.md"]},
            "code": {"count": 1, "paths": ["analysis.py"]},
            "result_table": {"count": 1, "paths": ["results/legacy/estimates.csv"]},
        },
        "code": {"changed_files": 1, "added_lines": 5, "removed_lines": 1},
        "tables": [t["working_unmatched"]],
        "summary": {
            "file_change_counts": {"added": 0, "modified": 3, "removed": 0, "renamed": 0, "total": 3},
            "table_change_totals": {"changed_rows": 2, "rows_added": 1, "rows_removed": 1},
            "numeric_change_totals": {"tables": 0, "rows": 0, "fields": 0},
            "row_matching_totals": {"declared_key": 0, "inferred_key": 0, "content_multiset": 0, "unmatched": 1, "not_applicable": 0},
        },
        "notes": ["Uncommitted changes are synthetic."],
        "limitations": ["Working-state view compares visible files against HEAD only."],
    }

    from roundweft.statements import compare_text_sides
    demo["working_state"]["statements"] = compare_text_sides(
        "Conclusion: We support H1.\nEvidence: Table 2",
        "Conclusion: We do not support H1.\nEvidence: Table 3",
        path="README.md", old_version="HEAD", new_version="Working tree",
    )
    demo["since_last_run"] = {
        "available": True,
        "kind": "local_baseline",
        "status": "changed",
        "base": {"kind": "previous_run", "ref": "0002", "subject": "Previous Basic run", "run_id": "0002", "generated_at": "2031-05-01T07:00:00+08:00"},
        "files": {"added": [], "modified": ["results/panel.csv"], "removed": [], "renamed": []},
        "categories": {"result_table": {"count": 1, "paths": ["results/panel.csv"]}},
        "code": {"changed_files": 0, "added_lines": 0, "removed_lines": 0},
        "tables": [t["inserted"]],
        "summary": {
            "file_change_counts": {"added": 0, "modified": 1, "removed": 0, "renamed": 0, "total": 1},
            "table_change_totals": {"changed_rows": 0, "rows_added": 3, "rows_removed": 0},
            "numeric_change_totals": {"tables": 0, "rows": 0, "fields": 0},
            "row_matching_totals": {"declared_key": 0, "inferred_key": 1, "content_multiset": 0, "unmatched": 0, "not_applicable": 0},
        },
        "notes": ["Three rows were inserted since the previous Basic run."],
        "limitations": [],
    }
    demo["limitations"] = [
        "Synthetic demo fixture; all numbers, paths and commit refs are invented.",
        "No real project, private data or model call is involved.",
    ]
    return demo


# ---------------------------------------------------------------------------
# Shared assertions
# ---------------------------------------------------------------------------


def collect_ids_and_hrefs(html: str) -> tuple[list[str], list[str]]:
    ids = re.findall(r'(?<![-\w])id="([^"]+)"', html)
    hrefs = re.findall(r'(?<![-\w])href="([^"]*)"', html)
    return ids, hrefs


def between(html: str, start_marker: str, end_marker: str) -> str:
    start = html.index(start_marker)
    end = html.index(end_marker, start)
    return html[start:end]


class BasicReportTests(unittest.TestCase):
    def assert_offline_and_linked(self, html: str) -> None:
        lowered = html.lower()
        for needle in (
            "<script",
            "<link",
            "http://",
            "https://",
            "@import",
            "url(",
            "src=",
            "javascript:",
        ):
            self.assertNotIn(needle, lowered, f"unexpected external asset marker: {needle}")
        ids, hrefs = collect_ids_and_hrefs(html)
        self.assertEqual([item for item, count in Counter(ids).items() if count > 1], [])
        for href in hrefs:
            self.assertTrue(href.startswith("#"), f"non-internal href: {href}")
            self.assertIn(href[1:], ids, f"href target missing: {href}")

    # -- structure, boundary and offline shell -----------------------------

    def test_renders_offline_self_contained_html(self):
        html = render_basic_report(public_case_observation())
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn('<html lang="zh-CN" data-mode="basic">', html)
        self.assertEqual(html.count("<style>"), 1)
        self.assertIn("Synthetic Sweep Study", html)
        self.assertIn("Synthetic Sweep Study · 项目变化记录 · Roundweft", html)
        self.assertIn("最近记录", html)
        self.assertIn("No model calls · 未调用模型", html)
        self.assert_offline_and_linked(html)

    def test_boundary_and_semantic_layer_are_prominent(self):
        html = render_basic_report(public_case_observation())
        self.assertIn(BOUNDARY_TEXT, html)
        self.assertIn(SEMANTIC_ABSENT_TEXT, html)
        self.assertIn('data-semantic-included="false"', html)
        self.assertIn("Basic 不调用模型，不推断研究含义", html)
        self.assertLess(html.index(BOUNDARY_TEXT), html.index('id="summary"'))
        for label in BANNED_SEMANTIC_LABELS:
            self.assertNotIn(label, html, f"semantic effect label leaked: {label}")

    def test_inconsistent_record_flags_are_disclosed(self):
        observation = public_case_observation()
        observation["kind"] = "semantic_audit"
        observation["semantic_layer"]["included"] = True
        html = render_basic_report(observation)
        self.assertIn(BOUNDARY_TEXT, html)
        self.assertIn('data-semantic-included="true"', html)
        self.assertIn("语义层：记录标记为包含（Basic 报告不展示语义判断）", html)
        self.assertNotIn(SEMANTIC_ABSENT_TEXT, html)
        self.assertIn("不是预期的 mechanical_observation", html)
        self.assertIn("semantic_layer.included 为 true", html)
        self.assertIn("本报告仍不展示或生成语义判断", html)
        for label in BANNED_SEMANTIC_LABELS:
            self.assertNotIn(label, html, f"semantic effect label leaked: {label}")

    def test_section_anchors_and_order(self):
        html = render_basic_report(public_case_observation())
        ordered = [
            "overview",
            "summary",
            "numeric-history",
            "timeline",
            "working-state",
            "since-last-run",
            "repetition",
            "method",
        ]
        positions = [html.index(f'id="{anchor}"') for anchor in ordered]
        self.assertEqual(positions, sorted(positions))
        for anchor in ordered:
            self.assertIn(f'href="#{anchor}"', html)
        for number in ("01", "02", "03", "04", "05", "06", "07"):
            self.assertIn(f'<span class="section-number" aria-hidden="true">{number}</span>', html)
        for label, anchor in (
            ("当前工作区", "working-state"),
            ("自上次监测以来", "since-last-run"),
        ):
            self.assertIn(f'href="#{anchor}"', html)
            self.assertIn(f'<span class="toc-cn">{label}</span>', html)
        for round_id in ("01", "06", "09", "10"):
            self.assertIn(f'id="round-{round_id}"', html)
        self.assert_offline_and_linked(html)

    # -- summary ------------------------------------------------------------

    def test_summary_metrics_and_round_coverage(self):
        html = render_basic_report(public_case_observation())
        self.assertIn('<span class="snapshot-number">4</span>', html)
        self.assertIn("本记录覆盖 <strong>4</strong> 轮。", html)
        self.assertIn(
            "累计记录文件变化 <strong>8</strong> 项（新增 4、修改 3、删除 0、重命名 1）。",
            html,
        )
        self.assertIn("<strong>4</strong> 轮涉及研究材料变化", html)
        self.assertIn("<strong>2</strong> 轮涉及代码行变化", html)
        self.assertIn("<strong>2</strong> 轮涉及结果表变化", html)
        self.assertIn("<strong>1</strong> 轮出现数值字段变化", html)
        self.assertIn("重复候选 <strong>1</strong> 轮", html)
        self.assertIn(
            '<span class="metric-label">轮次 <span class="metric-en">Rounds</span></span>'
            '<span class="metric-value">4</span>',
            html,
        )
        self.assertIn(
            '<span class="metric-label">数值变化字段 <span class="metric-en">Numeric</span></span>'
            '<span class="metric-value">2</span>'
            '<span class="metric-detail">1 张表 · 46 行数值变化</span>',
            html,
        )
        self.assertIn(
            '<span class="metric-label">重复候选 <span class="metric-en">Candidates</span></span>'
            '<span class="metric-value">1</span>'
            '<span class="metric-detail">精确重复条目 1</span>',
            html,
        )
        self.assertIn(
            '<span class="metric-detail">+4 · ~3 · −0 · ⇄1</span>',
            html,
        )
        self.assertIn(
            '<span class="coverage-value"><strong>2</strong> 轮 <span class="coverage-links">'
            '<a class="round-link" href="#round-01">第 01 轮</a>'
            '<span class="round-link-sep">·</span>'
            '<a class="round-link" href="#round-09">第 09 轮</a></span></span>',
            html,
        )
        self.assertIn(
            '<span class="coverage-value"><strong>1</strong> 轮 <span class="coverage-links">'
            '<a class="round-link" href="#round-09">第 09 轮</a></span></span>',
            html,
        )
        self.assertIn(
            '<span class="coverage-value"><strong>1</strong> 轮 <span class="coverage-links">'
            '<a class="round-link" href="#round-06">第 06 轮</a></span></span>',
            html,
        )
        self.assertIn(
            "结果表合计（全部已记录结果表）：<strong>46</strong> 行有变化、新增 <strong>3</strong> 行、"
            "删除 <strong>0</strong> 行；仅列出可核对的行数。",
            html,
        )
        self.assertNotIn("清单轮次", html)

    def test_summary_fallback_without_summary(self):
        observation = public_case_observation()
        observation.pop("summary")
        html = render_basic_report(observation)
        self.assertIn("本记录覆盖 <strong>4</strong> 轮。", html)
        self.assertIn(
            "累计记录文件变化 <strong>8</strong> 项（新增 4、修改 3、删除 0、重命名 1）。",
            html,
        )
        self.assertIn("<strong>4</strong> 轮涉及研究材料变化", html)
        self.assertIn("<strong>2</strong> 轮涉及代码行变化", html)
        self.assertIn("<strong>2</strong> 轮涉及结果表变化", html)
        self.assertIn("<strong>1</strong> 轮出现数值字段变化", html)
        self.assertIn("重复候选 <strong>1</strong> 轮", html)
        self.assertIn('<span class="metric-detail">1 张表 · 46 行数值变化</span>', html)
        self.assertIn(
            "结果表合计（全部已记录结果表）：<strong>46</strong> 行有变化、新增 <strong>3</strong> 行、"
            "删除 <strong>0</strong> 行；仅列出可核对的行数。",
            html,
        )
        self.assertIn('class="numeric-entry is-notable"', html)

    # -- numeric history ----------------------------------------------------

    def test_numeric_history_highlights_46_row_change(self):
        html = render_basic_report(public_case_observation())
        history_start = html.index('id="numeric-history"')
        timeline_start = html.index('id="timeline"')
        history_html = html[history_start:timeline_start]
        self.assertIn("历史数值变化", history_html)
        self.assertIn(
            '<span class="movement-figure"><strong>96</strong>'
            '<span class="movement-arrow" aria-hidden="true">→</span>'
            "<strong>96</strong><small>行 / rows</small></span>",
            history_html,
        )
        self.assertIn(
            '<span class="movement-change"><strong>46</strong> 行变化 '
            '<span class="movement-ratio">47.9%</span></span>',
            history_html,
        )
        # One highlighted entry in the history and one in the round timeline.
        self.assertEqual(html.count('<li class="numeric-entry is-notable">'), 1)
        self.assertEqual(html.count('<div class="table-entry is-notable">'), 1)
        self.assertEqual(html.count("大表变动 / Large table change"), 2)
        self.assertEqual(html.count('<li class="numeric-entry'), 3)
        self.assertEqual(html.count('<div class="table-entry'), 3)
        self.assertIn("results/sweep_dgp1/nuisance_r2.csv", history_html)
        for field_name in ("mcfadden_mean", "mcfadden_std"):
            self.assertIn(f"<code>{field_name}</code>", history_html)
        for value in ("0.4123", "0.4387", "0.4921", "0.4517", "0.401", "0.4302", "0.489", "0.4471"):
            self.assertIn(value, history_html)
        self.assertIn("上升", history_html)
        self.assertIn("下降", history_html)
        self.assertIn("dir-up", history_html)
        self.assertIn("dir-down", history_html)
        self.assertIn("↑ 44", history_html)
        self.assertIn("↓ 2", history_html)
        self.assertIn("↑ 3", history_html)
        self.assertIn("↓ 43", history_html)
        self.assertIn("-0.0867", history_html)
        self.assertIn("0.0521", history_html)
        self.assertIn("值升高 / 降低", history_html)
        self.assertIn("Δ 范围", history_html)
        self.assertIn("不代表变好或变坏", history_html)
        self.assertIn("第 09 轮", history_html)

    def test_highlight_is_generic_for_other_paths_and_thresholds(self):
        observation = minimal_observation(
            [
                minimal_round(
                    id="A",
                    title="Three row movements",
                    tables=[
                        {
                            "path": "results/experiment.csv",
                            "change": "modified",
                            "format": "csv",
                            "rows_before": 8,
                            "rows_after": 8,
                            "columns_before": 2,
                            "columns_after": 2,
                            "changed_rows": 5,
                            "changed_rows_ratio": 0.625,
                            "changed_fields": ["score"],
                            "fields": [
                                {
                                    "name": "score",
                                    "changed": True,
                                    "numeric_changed": True,
                                    "mean_before": 1.0,
                                    "mean_after": 1.5,
                                    "median_before": 1.0,
                                    "median_after": 1.4,
                                    "direction": "increased",
                                    "values_increased": 5,
                                    "values_decreased": 0,
                                    "min_delta": 0.1,
                                    "max_delta": 0.9,
                                }
                            ],
                            "rows_added": 0,
                            "rows_removed": 0,
                            "note": "Five of eight rows differ.",
                        },
                        {
                            "path": "results/other.csv",
                            "change": "modified",
                            "format": "csv",
                            "rows_before": 96,
                            "rows_after": 96,
                            "changed_rows": 46,
                            "changed_rows_ratio": None,
                            "changed_fields": [],
                            "fields": [],
                            "note": "Ratio missing; computed from row counts.",
                        },
                        {
                            "path": "results/one.csv",
                            "change": "modified",
                            "format": "csv",
                            "rows_before": 100,
                            "rows_after": 100,
                            "changed_rows": 1,
                            "changed_rows_ratio": 0.01,
                            "changed_fields": [],
                            "fields": [],
                            "note": "Single row change.",
                        },
                    ],
                )
            ]
        )
        html = render_basic_report(observation)
        self.assertIn("results/experiment.csv", html)
        self.assertIn("results/other.csv", html)
        self.assertIn("results/one.csv", html)
        self.assertIn("62.5%", html)
        self.assertIn("47.9%", html)
        self.assertIn("1.0%", html)
        self.assertEqual(html.count('<li class="numeric-entry is-notable">'), 2)
        self.assertEqual(html.count('<div class="table-entry is-notable">'), 2)
        self.assertEqual(html.count('<li class="numeric-entry'), 3)
        self.assertEqual(html.count("大表变动 / Large table change"), 4)
        self.assertNotIn("sweep_dgp1", html)

    # -- per-round timeline -------------------------------------------------

    def test_per_round_files_code_tables_and_notes(self):
        html = render_basic_report(public_case_observation())
        self.assertIn("Add baseline analysis files", html)
        self.assertIn("README.md", html)
        self.assertIn("analysis.py", html)
        self.assertIn("data/raw.csv", html)
        self.assertIn('<span class="category-name">研究记录</span>', html)
        self.assertIn('<span class="category-key">research_record</span>', html)
        self.assertIn('<span class="category-name">代码</span>', html)
        self.assertIn('<span class="category-name">原始数据</span>', html)
        self.assertIn("Initial synthetic round.", html)
        self.assertIn("Synthetic table update; numeric values are invented.", html)
        # Code line totals per round.
        self.assertIn(
            '<span class="code-label">新增行</span><strong class="code-plus">+42</strong>',
            html,
        )
        self.assertIn(
            '<span class="code-label">新增行</span><strong class="code-plus">+3</strong>',
            html,
        )
        self.assertIn(
            '<span class="code-label">删除行</span><strong class="code-minus">−2</strong>',
            html,
        )
        # Round 06 has no code changes, round 01 has no tables.
        self.assertIn("本轮没有代码或配置行变化。", html)
        self.assertIn("本轮没有结果表记录。", html)
        # Round 10 rename, added table and structural note.
        self.assertIn(
            'kind-renamed">⇄ 重命名</span><code class="file-path">'
            "results/panel_old.csv → results/panel.csv</code>",
            html,
        )
        self.assertIn("新增 <strong>3</strong> 行", html)
        self.assertIn("Header changed; rows were not compared.", html)
        self.assertIn('<span class="meta-label">列</span>', html)
        self.assertIn(
            '<span class="movement-change">新增 <strong>3</strong> 行</span>',
            html,
        )
        # Source, parent and date metadata.
        self.assertIn("Git 提交", html)
        self.assertIn("1111111", html)
        self.assertIn("无（根提交）", html)
        self.assertIn("2031-04-15", html)
        # Rounds without notes do not get an empty notes block.
        self.assertNotIn("本轮没有注记", html)

    def test_round_anchors_and_chronology_links(self):
        html = render_basic_report(public_case_observation())
        for round_id in ("01", "06", "09", "10"):
            self.assertIn(f'id="round-{round_id}"', html)
            self.assertIn(f'href="#round-{round_id}"', html)
            self.assertIn(
                f'<a class="chrono-link" href="#round-{round_id}"',
                html,
            )
        self.assertIn('class="back-top" href="#summary"', html)
        self.assert_offline_and_linked(html)

    # -- repetition ---------------------------------------------------------

    def test_repetition_section_and_caveats(self):
        html = render_basic_report(public_case_observation())
        repetition_start = html.index('id="repetition"')
        method_start = html.index('id="method"')
        section = html[repetition_start:method_start]
        self.assertIn("重复候选", section)
        self.assertIn("仅文档或元数据变化", section)
        self.assertIn("docs_metadata_only", section)
        self.assertIn("没有研究材料变化", section)
        self.assertIn("no_research_artifacts", section)
        self.assertIn("README.md", section)
        self.assertIn("第 06 轮", section)
        self.assertIn("重复候选只是机械信号", section)
        self.assertIn("不等于停滞、低效或重复劳动", section)
        self.assertIn("精确重复文件条目（按轮次计）", section)
        self.assertIn("本轮未标记为重复候选。", html)
        # The stamp sits on the round block; the section marks its entries separately.
        self.assertEqual(html.count('class="candidate-stamp"'), 1)
        self.assertIn('class="rep-entry is-candidate"', section)
        self.assertIn("解释边界 / Caveat", html)

    # -- offline safety and escaping ---------------------------------------

    def test_escaping_of_untrusted_record_text(self):
        observation = public_case_observation()
        payload = '<script>alert("x")</script>'
        attr_payload = '"><img alt=x onerror=alert(1)>'
        observation["project"]["title"] = payload
        observation["project"]["id"] = '"><svg onload=alert(1)>'
        observation["rounds"][0]["title"] = attr_payload
        observation["rounds"][0]["notes"] = [payload]
        observation["rounds"][0]["files"]["added"] = ["<b>bad</b>.py"]
        observation["rounds"][0]["categories"] = {
            "research_record": {"count": 1, "paths": ["<b>bad</b>.py"]}
        }
        observation["rounds"][2]["tables"][0]["path"] = attr_payload
        observation["rounds"][2]["tables"][0]["fields"][0]["name"] = payload
        observation["rounds"][2]["tables"][0]["note"] = payload
        observation["rounds"][1]["repetition"]["signals"] = [payload, "docs_metadata_only"]
        observation["rounds"][1]["repetition"]["exact_duplicate_files"] = [payload]
        observation["rounds"][1]["repetition"]["note"] = attr_payload
        observation["rounds"][0]["source"]["ref"] = payload
        observation["rounds"][0]["parent"] = {"ref": payload}
        observation["limitations"] = [payload]
        observation["summary"]["limitations"] = [attr_payload]
        html = render_basic_report(observation)
        self.assertTrue(html.startswith("<!doctype html>"))
        for raw in (payload, attr_payload):
            self.assertNotIn(raw, html)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", html)
        self.assertIn("&lt;b&gt;bad&lt;/b&gt;.py", html)
        self.assertIn("&lt;img alt=x onerror=alert(1)&gt;", html)
        self.assertIn("&lt;svg onload=alert(1)&gt;", html)
        self.assertNotIn("<img", html.lower())
        self.assertNotIn("<b>bad", html)
        self.assert_offline_and_linked(html)

    def test_weird_round_id_anchor_is_sanitized(self):
        observation = public_case_observation()
        observation["rounds"] = [minimal_round(id='R 1" onmouseover=alert(1)')]
        observation["summary"] = {"round_count": 1}
        html = render_basic_report(observation)
        ids, hrefs = collect_ids_and_hrefs(html)
        round_ids = [item for item in ids if item.startswith("round-")]
        self.assertEqual(len(round_ids), 1)
        self.assertRegex(round_ids[0], r"^round-[A-Za-z0-9_.-]+$")
        self.assertIn(f"#{round_ids[0]}", hrefs)
        self.assertNotIn('onmouseover="alert(1)"', html)
        self.assertIn("&quot; onmouseover=alert(1)", html)
        self.assert_offline_and_linked(html)

    def test_generated_at_override_and_determinism(self):
        observation = public_case_observation()
        first = render_basic_report(observation)
        second = render_basic_report(copy.deepcopy(observation))
        self.assertEqual(first, second)
        self.assertIn("2031-05-06T07:08:09+08:00", first)
        explicit = render_basic_report(
            observation, generated_at="2040-01-02T03:04:05Z"
        )
        self.assertIn("2040-01-02T03:04:05Z", explicit)
        self.assertNotIn("2031-05-06T07:08:09+08:00", explicit)
        other = render_basic_report(observation, generated_at="2041-02-03T04:05:06Z")
        self.assertNotEqual(explicit, other)
        # Rendering does not mutate the input record.
        self.assertEqual(observation, public_case_observation())

    # -- empty and edge cases ----------------------------------------------

    def test_empty_observation(self):
        html = render_basic_report(minimal_observation([]))
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn(BOUNDARY_TEXT, html)
        self.assertIn(SEMANTIC_ABSENT_TEXT, html)
        for anchor in ("overview", "summary", "numeric-history", "timeline", "repetition", "method"):
            self.assertIn(f'id="{anchor}"', html)
        self.assertIn("观测记录中暂无轮次", html)
        self.assertIn("记录中没有结果表变化。", html)
        self.assertIn("未标记重复候选轮次", html)
        self.assertNotIn('class="round-entry"', html)
        self.assertNotIn('class="numeric-entry is-notable"', html)
        self.assertNotIn('class="table-entry is-notable"', html)
        self.assertIn('<span class="snapshot-number">0</span>', html)
        self.assert_offline_and_linked(html)

    def test_no_tables_and_no_code_changes(self):
        observation = minimal_observation(
            [
                minimal_round(
                    id="01",
                    title="Docs only round",
                    files={"added": [], "modified": ["README.md"], "removed": [], "renamed": []},
                    categories={"research_record": {"count": 1, "paths": ["README.md"]}},
                )
            ]
        )
        html = render_basic_report(observation)
        self.assertIn("本轮没有结果表记录。", html)
        self.assertIn("记录中没有结果表变化。", html)
        self.assertIn("本轮没有代码或配置行变化。", html)
        self.assertIn("本轮未标记为重复候选。", html)
        self.assertNotIn('class="numeric-entry is-notable"', html)
        self.assertNotIn('class="table-entry is-notable"', html)
        self.assert_offline_and_linked(html)

    def test_unchanged_table_is_not_highlighted(self):
        observation = minimal_observation(
            [
                minimal_round(
                    id="01",
                    tables=[
                        {
                            "path": "results/unchanged.csv",
                            "change": "unchanged",
                            "format": "csv",
                            "rows_before": 10,
                            "rows_after": 10,
                            "columns_before": 2,
                            "columns_after": 2,
                            "changed_rows": 0,
                            "changed_rows_ratio": 0.0,
                            "changed_fields": [],
                            "fields": [],
                            "rows_added": 0,
                            "rows_removed": 0,
                            "note": "",
                        }
                    ],
                )
            ]
        )
        html = render_basic_report(observation)
        self.assertIn("各轮结果表均未记录表内、表头或结构变化。", html)
        self.assertIn('class="table-entry is-unchanged"', html)
        self.assertIn("未检测到表内行或字段变化。", html)
        self.assertNotIn('class="numeric-entry is-notable"', html)
        self.assertNotIn('class="table-entry is-notable"', html)

    def test_non_git_fallback_limitations(self):
        observation = minimal_observation(
            [
                minimal_round(
                    id="01",
                    title="Inventory snapshot",
                    source={
                        "kind": "mtime",
                        "ref": "2031-01-01",
                        "date": "2031-01-01",
                        "subject": None,
                    },
                    parent=None,
                    date="2031-01-01",
                    code={
                        "changed_files": 0,
                        "added_lines": None,
                        "removed_lines": None,
                    },
                    repetition={
                        "candidate": False,
                        "signals": [],
                        "exact_duplicate_files": [],
                        "note": "Non-Git inventory: no history.",
                    },
                    notes=["Inventory-only round."],
                )
            ]
        )
        observation["method"] = "mtime"
        observation["confidence"] = "low"
        observation["limitations"] = [
            "Round source inferred from mtime; no historical diff is available."
        ]
        observation["summary"] = {
            "round_count": 1,
            "inventory_only_round_ids": ["01"],
            "limitations": ["Non-Git inventory has no historical diffs."],
        }
        html = render_basic_report(observation)
        self.assertIn("文件修改时间推断", html)
        self.assertIn("非 Git 回退 / Non-Git fallback", html)
        self.assertIn(
            "Round source inferred from mtime; no historical diff is available.", html
        )
        self.assertIn("Non-Git inventory has no historical diffs.", html)
        self.assertIn("非 Git 来源未提供代码行差异", html)
        self.assertIn("本轮没有文件增删改记录。", html)
        self.assertIn("本轮没有结果表记录。", html)
        self.assertIn("本轮未标记为重复候选。", html)
        self.assertIn("Non-Git inventory: no history.", html)
        self.assertIn("文件修改时间", html)
        self.assertIn("清单轮次", html)
        self.assertIn("Inventory-only · no diff", html)
        self.assertIn(
            '<span class="coverage-value"><strong>1</strong> 轮 <span class="coverage-links">'
            '<a class="round-link" href="#round-01">第 01 轮</a></span></span>',
            html,
        )
        self.assertNotIn("Git 提交", html)
        self.assertNotIn("无（根提交）", html)
        self.assert_offline_and_linked(html)

    def test_partial_inventory_fallback_in_git_timeline(self):
        observation = public_case_observation()
        observation["summary"]["inventory_only_round_ids"] = ["10"]
        observation["rounds"][3]["source"] = {
            "kind": "mtime",
            "ref": "2031-04-20",
            "date": "2031-04-20",
            "subject": None,
        }
        observation["rounds"][3]["code"] = {
            "changed_files": 0,
            "added_lines": None,
            "removed_lines": None,
        }
        html = render_basic_report(observation)
        self.assertIn(
            "部分轮次为清单回退 / Partial non-Git fallback", html
        )
        self.assertIn("其中 1 轮来自当前文件清单", html)
        self.assertIn("清单轮次", html)
        self.assertIn("非 Git 来源未提供代码行差异", html)
        self.assertIn("Git 提交", html)  # the other rounds remain Git diffs
        self.assert_offline_and_linked(html)

    def test_inventory_paths_are_not_presented_as_file_changes(self):
        observation = minimal_observation(
            [
                minimal_round(
                    id="01",
                    title="Inventory snapshot",
                    source={
                        "kind": "mtime",
                        "ref": "2031-01-01",
                        "date": "2031-01-01",
                        "subject": None,
                    },
                    parent=None,
                    files={
                        "added": [],
                        "modified": [],
                        "removed": [],
                        "renamed": [],
                    },
                    categories={
                        "research_record": {"count": 1, "paths": ["README.md"]},
                        "code": {"count": 1, "paths": ["analysis.py"]},
                    },
                )
            ]
        )
        observation["method"] = "mtime"
        observation["confidence"] = "low"
        observation["summary"] = {
            "round_count": 1,
            "inventory_only_round_ids": ["01"],
        }
        html = render_basic_report(observation)
        self.assertIn('<span class="block-en">Inventory</span>', html)
        self.assertIn("2 个路径", html)
        self.assertIn(
            "本轮没有文件增删改记录；以下按分类列出当前文件清单中的路径，不是历史变化。",
            html,
        )
        self.assertIn("README.md", html)
        self.assertIn("analysis.py", html)
        self.assertIn('<li class="file-item is-plain">', html)
        self.assertNotIn('<span class="file-kind-tag', html)
        self.assertIn("本轮没有结果表记录。", html)
        self.assertIn("清单轮次", html)
        self.assert_offline_and_linked(html)

    def test_partial_and_malformed_records_do_not_crash(self):
        partial = {
            "project": {"title": "Partial record"},
            "rounds": [{"id": "01"}],
        }
        html = render_basic_report(partial)
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn("Partial record", html)
        self.assertIn("第 01 轮", html)
        self.assertIn("本轮没有文件增删改记录。", html)
        self.assertIn("本轮未记录代码行差异。", html)
        self.assertIn("本轮没有结果表记录。", html)
        self.assertIn("本轮未记录重复候选信息。", html)
        self.assertIn(SEMANTIC_ABSENT_TEXT, html)
        self.assertIn("记录未列出额外限制。", html)
        self.assertNotIn("None", html)

        malformed = {
            "project": "not-a-mapping",
            "rounds": [
                "oops",
                None,
                {
                    "id": "x",
                    "title": None,
                    "files": "not-a-mapping",
                    "categories": ["raw", {"name": "bad"}],
                    "code": [],
                    "tables": [
                        "bad",
                        {"path": "results/t.csv", "fields": "bad", "change": "weird"},
                    ],
                    "repetition": "no",
                    "notes": "not-a-list",
                    "source": 5,
                    "parent": 7,
                },
            ],
            "summary": "not-a-mapping",
            "limitations": "not-a-list",
            "semantic_layer": [],
        }
        malformed_html = render_basic_report(malformed)
        self.assertTrue(malformed_html.startswith("<!doctype html>"))
        self.assertIn("results/t.csv", malformed_html)
        self.assertIn("未命名项目", malformed_html)
        self.assertNotIn("None", malformed_html)
        self.assert_offline_and_linked(malformed_html)
        # A non-mapping input is tolerated defensively rather than raising.
        self.assertTrue(
            render_basic_report(None).startswith("<!doctype html>")  # type: ignore[arg-type]
        )

    # -- additive / legacy shapes ------------------------------------------

    def test_additive_alias_shapes(self):
        observation = {
            "observation_version": "0.1",
            "kind": "mechanical_observation",
            "generated_at": "2031-01-01T00:00:00Z",
            "project": {"id": "alias", "title": "Alias Shapes"},
            "method": {"name": "git-history", "description": "git diff"},
            "confidence": {"level": "medium"},
            "rounds": [
                {
                    "id": "A-1",
                    "title": "Alias round",
                    "source": "abcdef0",
                    "parent": None,
                    "date": None,
                    "files": {
                        "modified": [
                            {"path": "out/table.csv", "category": "result_table"}
                        ],
                        "renamed": [{"old": "old.txt", "new": "new.txt"}],
                    },
                    "code": {
                        "files_changed": 1,
                        "lines_added": 2,
                        "lines_removed": 1,
                    },
                    "tables": [
                        {
                            "file": "out/table.csv",
                            "status": "changed",
                            "format": "csv",
                            "rows_before": 10,
                            "rows_after": 10,
                            "columns_before": 2,
                            "columns_after": 2,
                            "changed_rows": 5,
                            "changed_rows_ratio": "50%",
                            "changed_fields": ["score"],
                            "fields": [
                                {
                                    "field": "score",
                                    "changed": True,
                                    "numeric_changed": True,
                                    "mean_before": 1,
                                    "mean_after": 2,
                                    "median_before": 1,
                                    "median_after": 2,
                                    "direction": "increased",
                                    "values_increased": 5,
                                    "values_decreased": 0,
                                    "min_delta": 0.1,
                                    "max_delta": 0.9,
                                }
                            ],
                            "rows_added": 0,
                            "rows_removed": 0,
                            "note": "",
                        }
                    ],
                }
            ],
        }
        html = render_basic_report(observation)
        self.assertIn("Git 历史对比", html)
        self.assertIn("git diff", html)
        self.assertIn("中", html)
        self.assertIn("abcdef0", html)
        self.assertIn("out/table.csv", html)
        self.assertIn("结果表", html)
        self.assertIn("result_table", html)
        self.assertIn("old.txt → new.txt", html)
        self.assertIn("未分类", html)
        self.assertIn("⇄ 重命名", html)
        self.assertIn("50.0%", html)
        self.assertIn('class="numeric-entry is-notable"', html)
        self.assertIn("本记录覆盖 <strong>1</strong> 轮。", html)
        self.assertIn(
            "累计记录文件变化 <strong>2</strong> 项（新增 0、修改 1、删除 0、重命名 1）。",
            html,
        )
        self.assert_offline_and_linked(html)

    def test_mixed_directions_and_field_edge_cases(self):
        observation = minimal_observation(
            [
                minimal_round(
                    id="01",
                    tables=[
                        {
                            "path": "results/directions.csv",
                            "change": "modified",
                            "format": "csv",
                            "rows_before": 20,
                            "rows_after": 20,
                            "columns_before": 3,
                            "columns_after": 4,
                            "changed_rows": 5,
                            "changed_rows_ratio": "25%",
                            "changed_fields": ["alpha", "beta", "gamma", "epsilon"],
                            "fields": [
                                {
                                    "name": "alpha",
                                    "changed": True,
                                    "numeric_changed": True,
                                    "mean_before": 1.0,
                                    "mean_after": 2.0,
                                    "median_before": 1.0,
                                    "median_after": 2.0,
                                    "direction": "increased",
                                    "values_increased": 5,
                                    "values_decreased": 0,
                                    "min_delta": 0.1,
                                    "max_delta": 1.0,
                                },
                                {
                                    "name": "beta",
                                    "changed": True,
                                    "numeric_changed": True,
                                    "mean_before": 5.0,
                                    "mean_after": 4.0,
                                    "median_before": 4.5,
                                    "median_after": 4.2,
                                    "direction": "mixed",
                                    "values_increased": 2,
                                    "values_decreased": 3,
                                    "min_delta": -1.5,
                                    "max_delta": 0.4,
                                },
                                {
                                    "name": "gamma",
                                    "changed": True,
                                    "numeric_changed": False,
                                    "mean_before": None,
                                    "mean_after": None,
                                    "median_before": None,
                                    "median_after": None,
                                    "direction": "unchanged",
                                    "values_increased": 0,
                                    "values_decreased": 0,
                                    "min_delta": None,
                                    "max_delta": None,
                                },
                                {
                                    "name": "delta",
                                    "changed": False,
                                    "numeric_changed": False,
                                    "direction": "unchanged",
                                },
                                {
                                    "name": "epsilon",
                                    "changed": True,
                                    "numeric_changed": True,
                                    "mean_before": None,
                                    "mean_after": None,
                                    "median_before": None,
                                    "median_after": None,
                                    "direction": "decreased",
                                    "values_increased": 0,
                                    "values_decreased": 4,
                                    "min_delta": -0.4,
                                    "max_delta": -0.1,
                                },
                            ],
                            "rows_added": 0,
                            "rows_removed": 0,
                            "note": "",
                        }
                    ],
                )
            ]
        )
        html = render_basic_report(observation)
        self.assertIn("25.0%", html)
        self.assertIn("有升有降", html)
        self.assertIn("dir-mixed", html)
        self.assertIn("dir-up", html)
        self.assertIn("dir-down", html)
        self.assertIn("上升", html)
        self.assertIn("下降", html)
        self.assertIn("<code>gamma</code>", html)
        self.assertIn("非数值", html)
        self.assertIn("<code>epsilon</code>", html)
        self.assertIn("↓ 4", html)
        self.assertIn("-0.4 … -0.1", html)
        self.assertNotIn("<code>delta</code>", html)
        self.assertIn('class="numeric-entry is-notable"', html)

    # -- responsive / print hooks ------------------------------------------

    def test_print_and_mobile_css_hooks(self):
        html = render_basic_report(public_case_observation())
        for hook in (
            "@media print",
            "@page",
            "@media (max-width: 1040px)",
            "@media (max-width: 640px)",
            "overflow-x: auto",
            "break-inside: avoid",
            "prefers-reduced-motion",
            "thead { display: table-header-group; }",
            "@media (prefers-reduced-motion: reduce)",
        ):
            self.assertIn(hook, html)
        self.assertIn('class="table-scroll"', html)
        self.assertIn('class="skip-link" href="#main"', html)
        self.assertIn('aria-label="报告目录"', html)
        self.assertIn('scope="row"', html)
        self.assertIn('scope="col"', html)
        self.assertIn('<meta name="viewport" content="width=device-width, initial-scale=1">', html)
        self.assertIn(".file-item { display: grid;", html)

    # -- v0.2 row matching and workspace views ------------------------------

    def test_v012_summary_and_top_alert_surface_matching(self):
        html = render_basic_report(v012_observation())
        self.assertIn(
            "结果表行匹配：已匹配 <strong>2</strong> 张、仅顺序变化 <strong>1</strong> 张、"
            "未建立可靠匹配 <strong>2</strong> 张；涉及行顺序变化的轮次 "
            "<strong>1</strong> 轮，含未建立可靠匹配表格的轮次 <strong>2</strong> 轮。",
            html,
        )
        self.assertIn(
            'class="match-alert is-warning" role="note" aria-label="行匹配提示"', html
        )
        self.assertIn('data-order-only="1"', html)
        self.assertIn('data-unmatched="3"', html)
        self.assertIn("表格核对", html)
        self.assertIn("已匹配 <b>3</b> 张表", html)
        self.assertIn("仅顺序变化 <b>1</b> 张表", html)
        self.assertIn("未建立可靠匹配 <b>3</b> 张表", html)
        self.assertIn(
            'href="#working-state">当前工作区：仅顺序 0 · 未匹配 1</a>', html
        )
        self.assertIn(ORDER_DIFF_WARNING, html)
        self.assertIn("行匹配可靠性", html)
        self.assertIn(
            "按匹配方式计（row_matching_totals）：声明键 0 · 推断键 2 · "
            "内容多重集 1 · 未匹配 2 · 不适用 0。",
            html,
        )
        self.assertIn(
            "结果表合计（全部已记录结果表）：<strong>46</strong> 行有变化、"
            "新增 <strong>3</strong> 行、删除 <strong>0</strong> 行；"
            "仅列出可核对的行数。"
            "无法匹配或仅调整行序的表格已排除。",
            html,
        )
        # The summary's unsafe totals included multiset rows from the
        # unmatched table; the report must not present them as table totals.
        self.assertNotIn("新增 <strong>4</strong> 行", html)
        self.assertNotIn("删除 <strong>1</strong> 行", html)
        self.assertIn("<dt>仅顺序变化</dt><dd>1 张表</dd>", html)
        self.assertIn("<dt>未建立可靠匹配</dt><dd>2 张表</dd>", html)
        self.assertIn("仅顺序变化 1 张表 · 未建立可靠匹配 2 张表", html)
        self.assertIn(
            '<span class="metric-label">数值变化字段 <span class="metric-en">Numeric</span></span>'
            '<span class="metric-value">2</span>'
            '<span class="metric-detail">1 张表 · 46 行数值变化</span>',
            html,
        )
        self.assertIn(
            '<span class="coverage-value"><strong>1</strong> 轮 <span class="coverage-links">'
            '<a class="round-link" href="#round-06">第 06 轮</a></span></span>',
            html,
        )
        self.assertIn(
            '<a class="round-link" href="#round-03">第 03 轮</a>'
            '<span class="round-link-sep">·</span>'
            '<a class="round-link" href="#round-05">第 05 轮</a>',
            html,
        )
        self.assertIn(
            '<a class="round-link" href="#round-02">第 02 轮</a>', html
        )

    def test_v012_key_matched_numeric_table_badges_and_notability(self):
        html = render_basic_report(v012_observation())
        history = between(html, 'id="numeric-history"', 'id="timeline"')
        self.assertIn("已匹配", history)
        self.assertIn("badge-match-matched", history)
        self.assertIn('data-match-status="matched"', history)
        self.assertIn('data-match-mode="inferred_key"', history)
        self.assertIn("推断键匹配", history)
        self.assertIn("<code>inferred_key</code>", history)
        self.assertIn("推断键列", history)
        self.assertIn("<code>id</code>、<code>arm</code>", history)
        self.assertIn("匹配行数</span>96", history)
        self.assertIn("<strong>46</strong> 行变化", history)
        self.assertIn("47.9%", history)
        self.assertIn("<code>mcfadden_mean</code>", history)
        self.assertIn("0.4123", history)
        self.assertIn("0.4387", history)
        self.assertEqual(html.count('<li class="numeric-entry is-notable">'), 1)
        self.assertEqual(html.count('<div class="table-entry is-notable">'), 1)
        self.assertEqual(html.count("大表变动 / Large table change"), 2)
        self.assertEqual(html.count('<table class="fields-table">'), 2)
        # 25% / 5 positional rows must not turn the unmatched table notable.
        round_three = between(html, 'id="round-03"', 'id="round-04"')
        self.assertNotIn("is-notable", round_three)
        self.assertNotIn("大表变动 / Large table change", round_three)
        self.assertNotIn('class="notable-marker"', round_three)

    def test_v012_order_only_renders_zero_changed_rows(self):
        html = render_basic_report(v012_observation())
        section = between(html, 'id="round-02"', 'id="round-03"')
        self.assertIn("仅顺序变化", section)
        self.assertIn("badge-match-order", section)
        self.assertIn('data-match-status="order_only"', section)
        self.assertIn("内容多重集比对", section)
        self.assertIn("<code>content_multiset</code>", section)
        self.assertIn("行顺序变化", section)
        self.assertIn("匹配行数</span>48", section)
        self.assertIn(
            "内容多重集一致，仅行顺序不同；不计为数值变化。", section
        )
        self.assertIn(
            '<span class="movement-change movement-order">仅顺序变化 · '
            "<strong>0</strong> 行内容变化</span>",
            section,
        )
        self.assertIn("仅行顺序变化：未检测到行内容或字段数值变化。", section)
        self.assertIn("<span>数值字段 <strong>0</strong></span>", section)
        self.assertNotIn("match-warning", section)
        self.assertNotIn("fields-table", section)
        self.assertNotIn("is-notable", section)
        # Positional data (6 rows, field "score") is never shown as a change.
        self.assertNotIn("<strong>6</strong> 行", section)
        self.assertNotIn("<code>score</code>", section)
        self.assertNotIn("25.0%", section)
        history = between(html, 'id="numeric-history"', 'id="timeline"')
        self.assertEqual(history.count('<li class="numeric-entry is-order-only">'), 1)
        self.assertEqual(history.count('<li class="numeric-entry is-unmatched">'), 2)
        self.assertEqual(history.count('<li class="numeric-entry is-notable">'), 1)
        self.assertEqual(history.count('<li class="numeric-entry'), 5)

    def test_v012_unmatched_renders_warning_not_numeric_changes(self):
        html = render_basic_report(v012_observation())
        section = between(html, 'id="round-03"', 'id="round-04"')
        self.assertIn("未建立可靠匹配", section)
        self.assertIn("badge-match-unmatched", section)
        self.assertIn('data-match-status="unmatched"', section)
        self.assertIn("<code>unmatched</code>", section)
        self.assertIn("位置差异警告 / Unverified positional difference", section)
        self.assertIn(ORDER_DIFF_WARNING, section)
        self.assertIn(
            "内容多重集（仅内容层面，不确认研究对象身份）："
            "新增内容 <strong>1</strong> 行、消失内容 <strong>1</strong> 行",
            section,
        )
        self.assertIn(
            "按位置比较的差异（未验证，不计为数值变化）：<strong>5</strong> 行；"
            "字段 <code>estimate</code>、<code>p_value</code>",
            section,
        )
        self.assertIn(
            "No reliable record identity; positional differences are unverified.",
            section,
        )
        self.assertIn("不计为数值变化", section)
        self.assertIn("<span>数值字段 <strong>0</strong></span>", section)
        self.assertNotIn("fields-table", section)
        self.assertNotIn('class="movement-change"', section)
        self.assertNotIn("25.0%", section)
        self.assertNotIn("is-notable", section)
        self.assertNotIn("movement-change", section)
        # Positional fields never become an established field-level table.
        self.assertEqual(html.count('<table class="fields-table">'), 2)

    def test_v012_invalid_declared_key_shows_warning_and_note(self):
        html = render_basic_report(v012_observation())
        section = between(html, 'id="round-05"', 'id="round-06"')
        self.assertIn(ORDER_DIFF_WARNING, section)
        self.assertIn("badge-match-unmatched", section)
        self.assertIn("声明键列", section)
        self.assertIn("<code>no_such_column</code>", section)
        self.assertIn(
            "Declared key column &#x27;no_such_column&#x27; is missing; table left unmatched.",
            section,
        )
        self.assertIn(
            "按位置比较的差异（未验证，不计为数值变化）：<strong>2</strong> 行；"
            "字段 <code>value</code>",
            section,
        )
        self.assertNotIn("fields-table", section)
        self.assertNotIn("is-notable", section)
        self.assertNotIn('class="movement-change"', section)
        self.assertEqual(html.count("大表变动 / Large table change"), 2)

    def test_v012_key_matched_insertion_counts_added_not_changed(self):
        html = render_basic_report(v012_observation())
        section = between(html, 'id="round-04"', 'id="round-05"')
        self.assertIn("badge-match-matched", section)
        self.assertIn("推断键列", section)
        self.assertIn("<code>id</code>", section)
        self.assertIn("匹配行数</span>12", section)
        self.assertIn("后侧未匹配行</span>3", section)
        self.assertIn(
            "键匹配后：新增行按新增计数、消失行按删除计数，不计入变化行；变化行数为 0。",
            section,
        )
        self.assertIn(
            '<span class="movement-figure"><strong>12</strong>'
            '<span class="movement-arrow" aria-hidden="true">→</span>'
            "<strong>15</strong><small>行 / rows</small></span>",
            section,
        )
        self.assertIn(
            '<span class="movement-change"><strong>0</strong> 行变化 '
            '<span class="movement-ratio">0.0%</span></span>',
            section,
        )
        self.assertIn('<span class="meta-label">新增行</span>3</span>', section)
        self.assertNotIn("match-warning", section)
        self.assertNotIn("fields-table", section)
        self.assertNotIn("is-notable", section)

    def test_v012_workspace_and_baseline_sections(self):
        html = render_basic_report(v012_observation())
        order = [
            html.index(f'id="{anchor}"')
            for anchor in (
                "timeline",
                "working-state",
                "since-last-run",
                "repetition",
                "method",
            )
        ]
        self.assertEqual(order, sorted(order))
        for anchor in ("working-state", "since-last-run"):
            self.assertIn(f'href="#{anchor}"', html)
        working = between(html, 'id="working-state"', 'id="since-last-run"')
        self.assertIn("当前工作区", working)
        self.assertIn("Git 工作区（相对 HEAD）", working)
        self.assertIn("status-changed", working)
        self.assertIn('data-status="changed"', working)
        self.assertIn('data-kind="git_working_tree"', working)
        self.assertIn("有变化", working)
        self.assertIn("对比基准", working)
        self.assertIn("HEAD", working)
        self.assertIn("6666666", working)
        self.assertIn("Update nuisance R2 table by inferred key", working)
        self.assertIn("文件变化 <strong>2</strong>", working)
        self.assertIn("代码变更文件 <strong>1</strong>", working)
        self.assertIn("结果表 <strong>2</strong> 张", working)
        self.assertIn("数值变化字段 <strong>0</strong>", working)
        self.assertIn("数值变化行 <strong>0</strong>", working)
        self.assertIn("仅顺序变化 <strong>0</strong> 张", working)
        self.assertIn("未建立可靠匹配 <strong>1</strong> 张", working)
        self.assertIn("Synthetic uncommitted working-tree changes.", working)
        self.assertIn(
            "Working-state view compares visible files against HEAD only.", working
        )
        self.assertIn("新增、删除或结构变化表格，未逐行比对", working)
        self.assertIn("新增 <strong>3</strong> 行", working)
        self.assertIn("results/summary.csv", working)
        self.assertIn("results/legacy/estimates.csv", working)
        self.assertIn("badge-match-unmatched", working)
        self.assertIn(ORDER_DIFF_WARNING, working)
        self.assertIn("新增内容 <strong>1</strong> 行", working)
        self.assertIn("消失内容 <strong>1</strong> 行", working)
        # Changeset summary tests: positional numeric/rows must be excluded.
        self.assertNotIn("数值变化字段 <strong>1</strong>", working)
        self.assertNotIn("数值变化行 <strong>2</strong>", working)
        since = between(html, 'id="since-last-run"', 'id="repetition"')
        self.assertIn("自上次监测以来", since)
        self.assertIn("本地基线（上一次运行）", since)
        self.assertIn('data-kind="local_baseline"', since)
        self.assertIn("有变化", since)
        self.assertIn("上次 Basic 运行", since)
        self.assertIn("0003", since)
        self.assertIn("2031-05-05T07:00:00+08:00", since)
        self.assertIn("相对上次监测的本地基线检测到可见文件差异", since)
        self.assertIn("One table changed since the previous Basic run.", since)
        self.assertIn("results/panel.csv", since)
        self.assertIn("badge-match-matched", since)
        self.assertIn("后侧未匹配行</span>3", since)
        self.assertIn("键匹配后：新增行按新增计数", since)
        self.assertIn("<strong>0</strong> 行变化", since)
        self.assertIn('<span class="meta-label">新增行</span>3</span>', since)
        self.assertIn("Three rows inserted with new keys.", since)
        self.assertNotIn("match-warning", since)
        method = between(html, 'id="method"', "<footer>")
        self.assertIn("工作区视图版本", method)
        self.assertIn(">0.1<", method)
        self.assertIn("行匹配", method)
        self.assertIn("工作区与基线", method)

    def test_v012_working_state_clean_unavailable_and_inconsistency(self):
        clean = copy.deepcopy(v012_observation())
        clean["working_state"] = {
            "available": True,
            "kind": "git_working_tree",
            "status": "clean",
            "base": {"kind": "head", "ref": "6666666", "subject": "Update nuisance R2"},
            "files": {},
            "categories": {},
            "code": {"changed_files": 0, "added_lines": 0, "removed_lines": 0},
            "tables": [],
            "summary": {},
            "notes": ["Working tree is clean."],
            "limitations": [],
        }
        html = render_basic_report(clean)
        working = between(html, 'id="working-state"', 'id="since-last-run"')
        self.assertIn("status-clean", working)
        self.assertIn("干净", working)
        self.assertIn("Clean", working)
        self.assertIn("相对 HEAD 没有可见文件变化。", working)
        self.assertIn("Working tree is clean.", working)
        self.assertNotIn("changeset-details", working)
        self.assertNotIn("match-warning", working)
        self.assertNotIn("文件变化 Files", working)
        self.assertNotIn("状态与明细不一致", working)

        stray = copy.deepcopy(v012_observation())
        stray["working_state"]["status"] = "clean"
        html = render_basic_report(stray)
        working = between(html, 'id="working-state"', 'id="since-last-run"')
        self.assertIn("状态与明细不一致", working)
        self.assertIn("本报告以状态为准", working)
        self.assertNotIn("changeset-details", working)
        self.assertNotIn('class="match-warning"', working)

        nongit = copy.deepcopy(v012_observation())
        nongit["working_state"] = {
            "available": False,
            "kind": None,
            "status": "unavailable",
            "base": {"kind": "none"},
            "files": {},
            "categories": {},
            "code": None,
            "tables": [],
            "summary": {},
            "notes": [
                "Non-Git project: no Git working tree; compare with the local baseline instead."
            ],
            "limitations": ["No Git repository was detected."],
        }
        html = render_basic_report(nongit)
        working = between(html, 'id="working-state"', 'id="since-last-run"')
        self.assertIn("status-unavailable", working)
        self.assertIn("不可用", working)
        self.assertIn("Unavailable", working)
        self.assertIn("当前工作区视图不可用", working)
        self.assertIn("非 Git 项目没有 Git 工作树", working)
        self.assertIn(
            "Non-Git project: no Git working tree; compare with the local baseline instead.",
            working,
        )
        self.assertIn("No Git repository was detected.", working)
        self.assertNotIn("相对 HEAD 没有可见文件变化", working)
        self.assertNotIn("changeset-details", working)

    def test_v012_since_last_run_baseline_variants(self):
        established = copy.deepcopy(v012_observation())
        established["since_last_run"] = {
            "available": True,
            "kind": "local_baseline",
            "status": "baseline_established",
            "base": {"kind": "none"},
            "files": {},
            "categories": {},
            "code": None,
            "tables": [],
            "summary": {},
            "notes": ["First Basic run: baseline saved for future comparisons."],
            "limitations": [],
        }
        html = render_basic_report(established)
        section = between(html, 'id="since-last-run"', 'id="repetition"')
        self.assertIn("status-baseline", section)
        self.assertIn('data-status="baseline_established"', section)
        self.assertIn("已建立基线", section)
        self.assertIn("Baseline established", section)
        self.assertIn("首次运行已建立本地基线", section)
        self.assertIn("无（首次运行）", section)
        self.assertIn("First Basic run: baseline saved for future comparisons.", section)
        self.assertNotIn("changeset-details", section)
        self.assertNotIn("match-warning", section)

        clean = copy.deepcopy(v012_observation())
        clean["since_last_run"] = {
            "available": True,
            "kind": "local_baseline",
            "status": "clean",
            "base": {
                "kind": "previous_run",
                "ref": "0003",
                "subject": "Previous Basic run",
                "run_id": "0003",
                "generated_at": "2031-05-05T07:00:00+08:00",
            },
            "files": {},
            "categories": {},
            "code": {"changed_files": 0, "added_lines": 0, "removed_lines": 0},
            "tables": [],
            "summary": {},
            "notes": [],
            "limitations": [],
        }
        html = render_basic_report(clean)
        section = between(html, 'id="since-last-run"', 'id="repetition"')
        self.assertIn("status-clean", section)
        self.assertIn("干净", section)
        self.assertIn("相对上次监测的本地基线没有可见文件变化。", section)
        self.assertIn("0003", section)
        self.assertNotIn("changeset-details", section)

        unavailable = copy.deepcopy(v012_observation())
        unavailable["since_last_run"] = {
            "available": False,
            "kind": "local_baseline",
            "status": "unavailable",
            "base": {"kind": "none"},
            "files": {},
            "categories": {},
            "code": None,
            "tables": [],
            "summary": {},
            "notes": [
                "Baseline snapshot was corrupt; it will be re-established on the next successful run."
            ],
            "limitations": ["No previous baseline could be read."],
        }
        html = render_basic_report(unavailable)
        section = between(html, 'id="since-last-run"', 'id="repetition"')
        self.assertIn("status-unavailable", section)
        self.assertIn("不可用", section)
        self.assertIn("自上次监测以来的本地基线比较不可用", section)
        self.assertIn(
            "Baseline snapshot was corrupt; it will be re-established on the next successful run.",
            section,
        )
        self.assertIn("No previous baseline could be read.", section)
        self.assertNotIn("相对上次监测的本地基线没有可见文件变化", section)
        self.assertNotIn("changeset-details", section)

    def test_old_record_without_v012_keys_still_renders(self):
        html = render_basic_report(public_case_observation())
        for rendered in (
            'class="match-alert',
            'class="match-panel"',
            'class="badge badge-match',
            'class="status-badge',
            'class="changeset-',
            'class="match-warning"',
        ):
            self.assertNotIn(rendered, html)
        working = between(html, 'id="working-state"', 'id="since-last-run"')
        self.assertIn("观测记录未包含当前工作区状态（旧版记录或未采集）", working)
        self.assertIn("缺少该视图时不推断未提交变化", working)
        since = between(html, 'id="since-last-run"', 'id="repetition"')
        self.assertIn("观测记录未包含自上次监测以来的本地基线比较（旧版记录或未采集）", since)
        self.assertIn("缺少该视图时不推断上次运行以来的变化", since)
        self.assertIn(
            "结果表合计（全部已记录结果表）：<strong>46</strong> 行有变化、"
            "新增 <strong>3</strong> 行、删除 <strong>0</strong> 行；"
            "仅列出可核对的行数。</p>",
            html,
        )
        self.assertNotIn("仅顺序变化 1 张表", html)
        self.assertNotIn("None", html)
        self.assert_offline_and_linked(html)

    def test_summary_only_row_matching_totals(self):
        observation = public_case_observation()
        observation["summary"]["row_matching_totals"] = {
            "declared_key": 1,
            "inferred_key": 0,
            "content_multiset": 2,
            "unmatched": 3,
            "not_applicable": 1,
        }
        observation["summary"]["rounds_with_row_order_changes"] = ["09"]
        observation["summary"]["rounds_with_unmatched_tables"] = ["10"]
        html = render_basic_report(observation)
        self.assertIn("行匹配可靠性", html)
        self.assertIn("声明键 1 张 · 推断键 0 张", html)
        self.assertIn(
            "结果表行匹配：已匹配 <strong>1</strong> 张、仅顺序变化 <strong>1</strong> 张、"
            "未建立可靠匹配 <strong>3</strong> 张；涉及行顺序变化的轮次 "
            "<strong>1</strong> 轮，含未建立可靠匹配表格的轮次 <strong>1</strong> 轮。",
            html,
        )
        self.assertIn("row_matching_totals）：声明键 1 · 推断键 0 · 内容多重集 2 · 未匹配 3 · 不适用 1。", html)
        self.assertIn('href="#round-09">第 09 轮</a>', html)
        self.assertIn('href="#round-10">第 10 轮</a>', html)
        # No table carries matching, so the old explicit totals stay in use.
        self.assertIn(
            "结果表合计（全部已记录结果表）：<strong>46</strong> 行有变化、"
            "新增 <strong>3</strong> 行、删除 <strong>0</strong> 行；"
            "仅列出可核对的行数。</p>",
            html,
        )
        self.assertIn('class="match-alert is-warning"', html)
        self.assert_offline_and_linked(html)

    def test_v012_malformed_matching_and_changesets(self):
        tables = [
            {
                "path": "results/legacy_bad_string.csv",
                "change": "modified",
                "rows_before": 4,
                "rows_after": 4,
                "changed_rows": 1,
                "changed_fields": ["x"],
                "fields": [
                    {
                        "name": "x",
                        "changed": True,
                        "numeric_changed": True,
                        "mean_before": 1,
                        "mean_after": 2,
                    }
                ],
                "matching": "not-a-mode",
            },
            {
                "path": "results/unknown_mode.csv",
                "change": "modified",
                "rows_before": 4,
                "rows_after": 4,
                "changed_rows": 1,
                "matching": {"mode": "mystery"},
            },
            {
                "path": "results/order_inconsistent.csv",
                "change": "modified",
                "rows_before": 6,
                "rows_after": 6,
                "changed_rows": 7,
                "matching": {"mode": "content_multiset", "order_changed": True},
            },
            {
                "path": "results/unreliable_key.csv",
                "change": "modified",
                "rows_before": 6,
                "rows_after": 6,
                "changed_rows": 3,
                "matching": {
                    "mode": "inferred_key",
                    "reliable": False,
                    "note": "key check failed",
                },
            },
            {
                "path": "results/status_only.csv",
                "change": "modified",
                "rows_before": 3,
                "rows_after": 3,
                "changed_rows": 1,
                "matching": {"status": "unmatched"},
            },
            {
                "path": "results/multiset_added.csv",
                "change": "modified",
                "rows_before": 2,
                "rows_after": 4,
                "changed_rows": 2,
                "rows_added": 2,
                "rows_removed": 0,
                "matching": {"mode": "content_multiset"},
            },
            {
                "path": "results/declared_no_columns.csv",
                "change": "modified",
                "rows_before": 2,
                "rows_after": 2,
                "changed_rows": 1,
                "matching": {"status": "unmatched", "key_source": "declared"},
            },
            {
                "path": "results/not_a_mapping.csv",
                "change": "modified",
                "rows_before": 2,
                "rows_after": 2,
                "changed_rows": 1,
                "matching": 42,
            },
        ]
        observation = minimal_observation(
            [minimal_round(id="01", title="Malformed matching variants", tables=tables)]
        )
        observation["working_state"] = "not-a-mapping"
        observation["since_last_run"] = {
            "available": "false",
            "status": "clean",
            "files": "bad",
            "categories": "bad",
            "code": [],
            "tables": "bad",
            "summary": [],
            "notes": "not-a-list",
            "limitations": [],
        }
        html = render_basic_report(observation)
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertNotIn("None", html)
        section = between(html, 'id="round-01"', 'id="working-state"')
        self.assertIn("仅顺序变化 · <strong>0</strong> 行内容变化", section)
        self.assertIn("记录中的 changed_rows 为 7", section)
        self.assertNotIn("<strong>7</strong> 行变化", html)
        self.assertIn("badge-match-unmatched", section)
        self.assertIn("key check failed", section)
        self.assertIn(ORDER_DIFF_WARNING, section)
        self.assertIn("无有效键列", section)
        self.assertIn("新增内容 <strong>2</strong> 行", section)
        for path in (
            "results/legacy_bad_string.csv",
            "results/unknown_mode.csv",
            "results/order_inconsistent.csv",
            "results/unreliable_key.csv",
            "results/not_a_mapping.csv",
        ):
            self.assertIn(path, section)
        self.assertIn("观测记录未包含当前工作区状态（旧版记录或未采集）", html)
        since = between(html, 'id="since-last-run"', 'id="repetition"')
        self.assertIn("不可用", since)
        self.assertIn("自上次监测以来的本地基线比较不可用", since)
        self.assertNotIn("相对上次监测的本地基线没有可见文件变化", since)
        self.assert_offline_and_linked(html)

    def test_v012_escaping_of_matching_and_changeset_fields(self):
        payload = '<script>alert("x")</script>'
        attr_payload = '"><img alt=x onerror=alert(1)>'
        observation = v012_observation()
        order_table = observation["rounds"][1]["tables"][0]
        order_table["path"] = attr_payload
        order_table["matching"]["note"] = payload
        order_table["matching"]["key_columns"] = [payload]
        order_table["matching"]["positional_changed_fields"] = [payload]
        unmatched_table = observation["rounds"][2]["tables"][0]
        unmatched_table["note"] = attr_payload
        unmatched_table["changed_fields"] = ["<i>bad</i>"]
        unmatched_table["fields"] = []
        unmatched_table["matching"]["note"] = payload
        unmatched_table["matching"]["positional_changed_fields"] = ["<b>bad</b>"]
        working = observation["working_state"]
        working["base"]["ref"] = payload
        working["base"]["subject"] = attr_payload
        working["base"]["run_id"] = payload
        working["base"]["generated_at"] = attr_payload
        working["notes"] = [payload]
        working["limitations"] = [attr_payload]
        working["files"]["modified"] = ["<b>bad</b>.py"]
        working["categories"] = {
            "<b>bad</b>": {"count": 1, "paths": ["<b>bad</b>.py"]}
        }
        working["tables"][1]["path"] = attr_payload
        working["tables"][1]["matching"]["note"] = payload
        observation["since_last_run"]["notes"] = [attr_payload]
        observation["since_last_run"]["base"]["subject"] = payload
        observation["since_last_run"]["base"]["ref"] = attr_payload
        observation["summary"]["limitations"] = [payload]
        observation["limitations"] = [attr_payload]
        observation["project"]["title"] = payload + " " + attr_payload
        html = render_basic_report(observation)
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertNotIn(payload, html)
        self.assertNotIn(attr_payload, html)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", html)
        self.assertIn("&lt;b&gt;bad&lt;/b&gt;", html)
        self.assertIn("&lt;i&gt;bad&lt;/i&gt;", html)
        self.assertIn("&lt;img alt=x onerror=alert(1)&gt;", html)
        self.assertIn("&lt;b&gt;bad&lt;/b&gt;.py", html)
        self.assertNotIn("<img", html.lower())
        self.assertNotIn("<b>bad", html)
        self.assertNotIn("<i>bad", html)
        self.assertNotIn("None", html)
        self.assert_offline_and_linked(html)

    def test_v012_determinism_and_input_not_mutated(self):
        observation = v012_observation()
        first = render_basic_report(observation)
        second = render_basic_report(copy.deepcopy(observation))
        self.assertEqual(first, second)
        self.assertEqual(observation, v012_observation())
        explicit = render_basic_report(
            observation, generated_at="2040-01-02T03:04:05Z"
        )
        self.assertIn("2040-01-02T03:04:05Z", explicit)
        self.assertNotIn("2031-05-06T07:08:09+08:00", explicit)
        self.assertNotIn("None", first)
        self.assert_offline_and_linked(first)

    def test_v012_print_and_mobile_css_hooks(self):
        html = render_basic_report(v012_observation())
        for hook in (
            ".match-alert",
            ".match-panel",
            ".match-grid",
            ".match-cell.is-warning",
            ".match-warning",
            ".badge-match-matched",
            ".badge-match-order",
            ".badge-match-unmatched",
            ".status-badge.status-changed",
            ".changeset-card",
            ".changeset-message.is-unavailable",
            "grid-template-columns: repeat(4, minmax(0, 1fr))",
        ):
            self.assertIn(hook, html)
        self.assertIn(".match-grid { grid-template-columns: 1fr; }", html)
        self.assertIn(".match-warning, .match-alert, .match-panel", html)
        self.assertIn("class=\"match-alert is-warning\"", html)
        self.assertIn('class="table-scroll"', html)
        self.assertIn('aria-label="报告目录"', html)

    def test_public_demo_is_synthetic_v012_fixture(self):
        demo_path = (
            Path(__file__).resolve().parent.parent / "docs" / "demo" / "index.html"
        )
        if not demo_path.exists():
            self.skipTest("public demo asset is not present in this checkout")
        import re
        original = render_basic_report(v012_demo_observation())
        languages = {"index.html": "en", "es.html": "es", "zh.html": "zh-CN"}
        for filename, language in languages.items():
            page = demo_path.with_name(filename).read_text(encoding="utf-8")
            self.assertIn(f'lang="{language}"', page.split("<head>")[0])
            self.assertNotIn("brand-mark", page)
            nav = re.search(r'<nav [^>]*class="demo-lang".*?</nav>', page)[0]
            self.assertEqual(set(re.findall(r'href="([^"]+)"', nav)), set(languages) - {filename})
            html = page.replace(nav, "")
            self.assert_offline_and_linked(html)
            self.assertEqual(set(collect_ids_and_hrefs(original)[0]), set(collect_ids_and_hrefs(html)[0]))
            self.assertEqual(re.findall(r"<code>(.*?)</code>", original), re.findall(r"<code>(.*?)</code>", html))
            self.assertIn("<strong>46</strong>", html)
            if language == "zh-CN":
                chinese = re.sub(r"/\* demo only \*/.*?/\* end demo \*/", "", html, flags=re.S)
            else:
                self.assertNotRegex(html, r"[一-鿿]")
        html = chinese
        self.assertEqual(html, render_basic_report(v012_demo_observation()))
        self.assertIn("Synthetic Rerun Study", html)
        self.assertIn("第 03 轮，<code>nuisance_r2.csv</code> 中有 <strong>46</strong>", html)
        self.assertIn("Synthetic demo fixture", html)
        for anchor in (
            "overview",
            "summary",
            "numeric-history",
            "timeline",
            "working-state",
            "since-last-run",
            "repetition",
            "method",
        ):
            self.assertIn(f'id="{anchor}"', html)
        for round_id in ("01", "02", "03"):
            self.assertIn(f'id="round-{round_id}"', html)
        self.assertNotIn('id="round-06"', html)
        self.assertIn('href="#round-03"', html)
        self.assert_offline_and_linked(html)
        for label in BANNED_SEMANTIC_LABELS:
            self.assertNotIn(label, html, f"semantic effect label leaked: {label}")


if __name__ == "__main__":
    unittest.main()
