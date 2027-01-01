"""Cross-file related-result-change candidates for Roundweft research history.

A researcher often updates two or more result files that report the same
metric and move from the same previous value to the same new value (for
example a main table and a robustness table).  The history layer already
lists each numeric table cell change independently.  This module adds a
read-only display grouping: it finds changes that share a round, a metric name
and both numeric values, and lists them together as a *candidate* for
relatedness.  It never decides that the changes came from the same experiment.

Public API
----------
``LINKING_VERSION``
    Schema version of the returned dictionary (``"0.1"``).
``NUMERIC_TOLERANCE``
    Absolute tolerance used to compare before and after values (``1e-9``).
``group_related_result_changes(changes, *, max_groups=20, max_sources=24)``
    Return JSON-safe grouped candidates.  ``changes`` is a sequence of
    ``round_history`` numeric ``table_changes`` entries.  Entries from
    ``rounds[*].table_changes`` do not carry ``round_id``; callers must attach
    the owning round id (as ``key_result_changes`` entries do) before calling.
    Entries without a usable round id are skipped.

Grouping rules
--------------
Scope
    Only entries with the same ``round_id`` and the same ``previous_round_id``
    are compared.  A missing/``null`` previous round compares equal to another
    missing previous round; a ``round_id`` is required.  Different rounds never
    merge.  Round ids are normalized to trimmed strings; ``previous_round_id``
    is a trimmed string or ``None``.
Metric and values
    A group is keyed by identical ``field`` (trimmed string) and both numeric
    values: ``before`` values must agree and ``after`` values must agree, each
    within an absolute tolerance of 1e-9.  ``before``/``after`` must be finite
    numbers (``int``/``float``, never ``bool``); text-only values, ``None``,
    missing keys, numeric strings, ``NaN`` and infinities are skipped, and
    ``before_text``/``after_text`` are never parsed as numbers.
Tolerance clustering
    Tolerance is not transitive.  Candidates inside one round/metric bucket
    are sorted deterministically (before, after, path, locator, ...); the first
    candidate opens a cluster as its anchor, and a later candidate joins the
    first cluster whose anchor is within tolerance on both values.  Otherwise
    it opens a new cluster.  The group's displayed before/after and texts come
    from the anchor; every other source keeps its own values in ``sources``.
Cross-file requirement
    A cluster becomes a group only when it contains at least two distinct
    ``path`` values.  Multiple rows from one path (for example several rows of
    the same long-format table) are kept as sources of a qualifying group but
    never form a cross-file group by themselves.
Sources
    Every input entry is a source.  Groups keep every source (duplicates
    included; nothing is deduplicated, merged or deleted), with the original
    fields plus normalized ``round_id``, ``previous_round_id``, ``path``,
    ``row_key``, ``field``, ``before``, ``after``, ``before_text``,
    ``after_text``, ``matching``, ``key_columns``, ``locator`` and
    ``before_locator``.  ``sources`` within a group is capped at
    ``max_sources``; ``source_count``, ``path_count`` and ``paths`` always
    describe all sources of the group, and truncation is recorded on the group,
    in ``meta`` and in ``limitations``.  This module is read-only: it never
    modifies, deletes, merges or deduplicates the caller's ``table_changes``.
Long-format caveat
    In long-format result tables the metric sits in a label column and the
    numeric column is often called ``value``.  Equal numeric changes in
    different rows then need not be the same metric.  When ``field`` is
    ``value``/``values`` and the group's ``row_key`` values differ, the group
    still becomes a candidate but is marked ``long_format=True`` and its
    ``note`` carries an extra caveat.

Output
------
::

    {"version": "0.1",
     "groups": [
       {"group_id": "rl-<16 hex digits>",
        "round_id": "02", "previous_round_id": "01",
        "field": "coefficient", "before": 0.25, "after": 0.5,
        "before_text": "0.25", "after_text": "0.5",
        "direction": "increased",
        "paths": ["results/a.csv", "results/b.csv"],
        "path_count": 2, "source_count": 2,
        "sources": [ ... ],
        "sources_truncated": False, "sources_omitted": 0,
        "candidate": True,
        "basis": ["same_metric", "same_before_after"],
        "long_format": False,
        "note": "<independent-experiments caveat>"},
     ],
     "meta": { ... counts, caps, skipped reasons and truncation flags ... },
     "limitations": [ ... ]}

``group_id`` is a stable hash of the round scope, field and anchor before/after
values; it does not depend on input order, on the set of paths or on the caps.
Groups are ordered by ``path_count`` descending, then ``field``, ``before``,
``after``, ``paths``, with ``round_id``, ``previous_round_id`` and ``group_id``
as tie-breakers.  ``direction`` is ``increased``, ``decreased`` or
``unchanged`` (using the same 1e-9 tolerance); entries whose before and after
are within tolerance are therefore grouped with ``direction="unchanged"``
rather than silently dropped.  Sources within a group are ordered by path,
locator (row numbers compared numerically), row key, before locator, matching
mode and values.

Meta keys
---------
All counts describe the whole input, before output caps:

``input_count``, ``skipped_count``, ``skipped``
    Total entries and a per-reason skip breakdown (``non_mapping``,
    ``missing_round_id``, ``invalid_previous_round_id``, ``missing_path``,
    ``missing_field``, ``invalid_numeric``; all keys are always present).
``eligible_source_count``, ``grouped_source_count``, ``ungrouped_source_count``
    Entries that passed validation, those inside multi-path groups and the
    remainder (single-path clusters).  ``eligible = grouped + ungrouped`` and
    ``input_count = eligible + skipped_count``.
``clusters_before_path_filter``, ``multi_path_groups``,
``single_path_groups_ignored``, ``single_path_sources_ignored``,
``long_format_groups``
    Tolerance clusters before the path-count filter, how many became groups,
    how many were ignored for having only one path, and how many multi-path
    groups carry the long-format caveat.
``groups_before_cap``, ``groups_kept``, ``groups_omitted``, ``groups_truncated``
    Group-cap accounting (``groups_before_cap = groups_kept + groups_omitted``).
``sources_in_kept_groups``, ``sources_emitted``, ``sources_omitted``,
``sources_truncated``, ``sources_truncated_groups``
    Source-cap accounting inside the kept groups:
    ``sources_in_kept_groups = sources_emitted + sources_omitted``.
    ``sources_omitted`` counts sources dropped by ``max_sources`` only.
``sources_in_omitted_groups``
    Sources belonging to groups dropped by ``max_groups`` (they are not
    emitted at all).
``truncated``
    ``True`` when either the group cap or the source cap omitted anything.
``max_groups``, ``max_sources``, ``tolerance``, ``min_paths``, ``round_scoped``
    The effective caps, the 1e-9 tolerance, the two-path minimum and the
    round-scoping flag.

All returned values are JSON-safe copies of the input: non-finite numbers in
extra source fields become ``None`` and non-JSON values are stringified or
bounded.  ``max_groups`` and ``max_sources`` must be non-negative integers
(0 is allowed); a negative or non-integer cap raises ``ValueError``.

The ``candidate`` flag and ``note`` are normative: equal metric names and
equal before/after values may be independent experiments.  A group is only a
display candidate, not confirmation that the changes share a source, code
path, cause, experiment or conclusion.  Grouping compares only ``field`` names
and numeric values; it does not verify that equally named fields in different
files measure the same quantity (units, definitions and samples may differ).
Only numeric ``before``/``after`` values are inspected; display text such as
``<0.001`` or parenthesized standard errors is not parsed.

The full extraction contract lives in this module's tests.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

__all__ = [
    "LINKING_VERSION",
    "NUMERIC_TOLERANCE",
    "DEFAULT_MAX_GROUPS",
    "DEFAULT_MAX_SOURCES",
    "LINKING_NOTE_ZH",
    "LINKING_NOTE_EN",
    "LINKING_NOTE",
    "group_related_result_changes",
]

LINKING_VERSION = "0.1"
#: Absolute tolerance for comparing before and after values across entries.
NUMERIC_TOLERANCE = 1e-9
DEFAULT_MAX_GROUPS = 20
DEFAULT_MAX_SOURCES = 24
#: Minimum number of distinct paths required before a cluster becomes a group.
MIN_PATHS = 2

#: Decimal places used when absorbing binary float noise at the tolerance edge.
#: For example the stored difference between ``1.0`` and ``1.0 + 1e-9`` is
#: about ``1.00000008e-9``, which a direct ``<= 1e-9`` comparison would reject.
_TOLERANCE_DECIMALS = 12

#: Prefix and domain separator for stable group identifiers.
_GROUP_ID_PREFIX = "rl-"
_GROUP_ID_DOMAIN = "roundweft.result_linking/" + LINKING_VERSION

#: Fields whose name indicates a long-format numeric value column.
_LONG_FORMAT_FIELDS = frozenset({"value", "values"})

LINKING_NOTE_ZH = "相同指标+相同前后值可能是独立实验，仅作关联展示候选，未确认同源。"
LINKING_NOTE_EN = (
    "Same metric and identical before/after values may come from independent "
    "experiments; this is only a display candidate for relatedness, not "
    "confirmed common origin."
)
LINKING_NOTE = LINKING_NOTE_ZH + " " + LINKING_NOTE_EN

#: Skip reasons recorded in ``meta.skipped`` (always present, zero default).
_SKIPPED_REASONS = (
    "non_mapping",
    "missing_round_id",
    "invalid_previous_round_id",
    "missing_path",
    "missing_field",
    "invalid_numeric",
)

_BASE_LIMITATIONS = (
    "本模块只读：不修改、删除、合并或去重输入的 table_changes，也不修改调用方对象；"
    "每个来源条目都保留在 groups[*].sources 中（受 max_sources 限幅时记录于 "
    "sources_truncated/sources_omitted 与 meta）。",
    "相同指标+相同前后值可能是独立实验，仅作关联展示候选，未确认同源；"
    "候选不代表同一实验、同一代码、同一原因或同一结论。",
    "只在同一个 round_id 且同一个 previous_round_id 内分组；不同轮次或不同上一轮不合并，"
    "缺少 round_id 的条目被跳过。",
    "before/after 必须是有限数值（缺失、None、布尔、字符串、NaN/Inf 等不参与分组），"
    "不解析 before_text/after_text；数值相同按绝对容差 1e-9 判定，"
    "采用确定性的锚点聚类（容差关系不具传递性）。",
    "至少需要 2 个不同 path 才成组；同一 path 的多行同值变化不构成跨文件组"
    "（计数见 meta.single_path_groups_ignored）。",
    "分组只比较 field 名称与 before/after 数值，不判断不同文件中同名字段是否真的测量同一指标"
    "（单位、口径、样本可能不同）。",
    "组的 before_text/after_text 取自排序后的锚点来源；其他来源的原始文本保留在各 sources 中。",
)

_LOCATOR_ROW_RE = re.compile(r"^(?:row|rows|line|lines)\s*=\s*(\d+)", re.IGNORECASE)
_LOCATOR_ROW_AT_RE = re.compile(r"^@(\d+)")

_MAX_COPY_DEPTH = 6
_MAX_COPY_ITEMS = 64
_MAX_COPY_TEXT = 400


# ---------------------------------------------------------------------------
# Small normalization helpers


def _string_or_empty(value: Any) -> str:
    """Return a display string for a source field without interpreting it."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def _scope_id(value: Any, *, allow_none: bool) -> tuple[bool, str | None]:
    """Normalize a round id; return ``(valid, normalized_value)``.

    Strings are trimmed; integers are stringified; ``None`` is allowed only for
    ``previous_round_id``.  Booleans, floats and other containers are invalid.
    """
    if value is None:
        return (allow_none, None)
    if isinstance(value, bool):
        return (False, None)
    if isinstance(value, int):
        return (True, str(value))
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return (allow_none, None)
        return (True, text)
    return (False, None)


def _finite_number(value: Any) -> float | None:
    """Return a normalized finite float for a numeric cell, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    # Normalize negative zero so values and stable hashes agree.
    return 0.0 if number == 0 else number


def _within_tolerance(left: float, right: float) -> bool:
    """Compare two finite floats with the module's 1e-9 absolute tolerance."""
    difference = abs(left - right)
    if difference == 0.0:
        return True
    # Rounding at 1e-12 absorbs binary representation noise at the boundary
    # without meaningfully widening the tolerance (at most 5e-13).
    return round(difference, _TOLERANCE_DECIMALS) <= NUMERIC_TOLERANCE


def _format_number(value: float) -> str:
    """Deterministic fallback display text for a grouped number."""
    return f"{value:.12g}"


def _display_text(raw: Any, fallback: float) -> str:
    """Use the supplied display text when non-empty, else format the number."""
    if isinstance(raw, str):
        if raw.strip():
            return raw
        return _format_number(fallback)
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        number = _finite_number(raw)
        if number is not None:
            return _format_number(number)
    return _format_number(fallback)


def _normalized_key_columns(value: Any) -> list[str]:
    """Normalize ``key_columns`` to a JSON-safe list of strings."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if item is not None]
    return []


def _short_text(value: Any, limit: int = _MAX_COPY_TEXT) -> str:
    text = value if isinstance(value, str) else str(value)
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def _json_safe(value: Any, depth: int = 0) -> Any:
    """Return a bounded, JSON-safe copy of an arbitrary source value."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if depth >= _MAX_COPY_DEPTH:
        return _short_text(value)
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        try:
            items = list(value.items())
        except (AttributeError, TypeError, ValueError):
            return _short_text(value)
        for index, (key, item) in enumerate(items):
            if index >= _MAX_COPY_ITEMS:
                break
            result[str(key)] = _json_safe(item, depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [_json_safe(item, depth + 1) for item in list(value)[:_MAX_COPY_ITEMS]]
    if isinstance(value, (set, frozenset)):
        items = [_json_safe(item, depth + 1) for item in value]
        try:
            return sorted(
                items,
                key=lambda item: json.dumps(
                    item, ensure_ascii=True, sort_keys=True, default=str
                ),
            )
        except (TypeError, ValueError):
            return [_short_text(item) for item in items]
    return _short_text(value)


def _locator_sort_key(locator: str) -> tuple[int, int, str]:
    """Order ``row=N``/``line=N`` locators numerically before other text."""
    text = locator.strip()
    match = _LOCATOR_ROW_RE.match(text) or _LOCATOR_ROW_AT_RE.match(text)
    if match:
        return (0, int(match.group(1)), locator)
    return (1, 0, locator)


def _validate_cap(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _raw_items(changes: Any) -> list[Any]:
    """Coerce the accepted input containers into a list without raising."""
    if changes is None or isinstance(changes, (str, bytes, bytearray)):
        return []
    if isinstance(changes, Mapping):
        return [changes]
    if isinstance(changes, Sequence):
        return list(changes)
    try:
        return list(changes)
    except TypeError:
        return []


# ---------------------------------------------------------------------------
# Candidate normalization


def _candidate_from_entry(
    entry: Any, skipped: dict[str, int]
) -> dict[str, Any] | None:
    """Normalize one input entry, or record why it cannot participate."""
    if not isinstance(entry, Mapping):
        skipped["non_mapping"] += 1
        return None

    round_ok, round_id = _scope_id(entry.get("round_id"), allow_none=False)
    if not round_ok or round_id is None:
        skipped["missing_round_id"] += 1
        return None

    previous_ok, previous_round_id = _scope_id(
        entry.get("previous_round_id"), allow_none=True
    )
    if not previous_ok:
        skipped["invalid_previous_round_id"] += 1
        return None

    raw_path = entry.get("path")
    path = raw_path.strip() if isinstance(raw_path, str) else ""
    if not path:
        skipped["missing_path"] += 1
        return None

    raw_field = entry.get("field")
    field = raw_field.strip() if isinstance(raw_field, str) else ""
    if not field:
        skipped["missing_field"] += 1
        return None

    before = _finite_number(entry.get("before"))
    after = _finite_number(entry.get("after"))
    if before is None or after is None:
        skipped["invalid_numeric"] += 1
        return None

    before_text = _display_text(entry.get("before_text"), before)
    after_text = _display_text(entry.get("after_text"), after)
    row_key = _string_or_empty(entry.get("row_key"))
    matching = _string_or_empty(entry.get("matching"))
    locator = _string_or_empty(entry.get("locator"))
    before_locator = _string_or_empty(entry.get("before_locator"))
    key_columns = _normalized_key_columns(entry.get("key_columns"))

    source = _json_safe(entry)
    if not isinstance(source, dict):
        source = {}
    # Always expose the normalized fields used by the linker, while keeping
    # every additional field that the input entry carried.
    source.update(
        {
            "path": path,
            "row_key": row_key,
            "field": field,
            "before": before,
            "after": after,
            "before_text": before_text,
            "after_text": after_text,
            "round_id": round_id,
            "previous_round_id": previous_round_id,
            "matching": matching,
            "key_columns": key_columns,
            "locator": locator,
            "before_locator": before_locator,
        }
    )
    source_json = json.dumps(
        source, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    return {
        "round_id": round_id,
        "previous_round_id": previous_round_id,
        "path": path,
        "row_key": row_key,
        "field": field,
        "before": before,
        "after": after,
        "before_text": before_text,
        "after_text": after_text,
        "matching": matching,
        "key_columns": key_columns,
        "locator": locator,
        "before_locator": before_locator,
        "source": source,
        "source_json": source_json,
    }


def _candidate_order_key(candidate: Mapping[str, Any]) -> tuple[Any, ...]:
    """Total order used before clustering; independent of input order."""
    previous = candidate["previous_round_id"]
    return (
        candidate["round_id"],
        "" if previous is None else previous,
        candidate["field"],
        candidate["before"],
        candidate["after"],
        candidate["path"],
        _locator_sort_key(candidate["locator"]),
        candidate["row_key"],
        _locator_sort_key(candidate["before_locator"]),
        candidate["matching"],
        candidate["source_json"],
    )


def _source_order_key(candidate: Mapping[str, Any]) -> tuple[Any, ...]:
    """Deterministic source order inside a group."""
    return (
        candidate["path"],
        _locator_sort_key(candidate["locator"]),
        candidate["row_key"],
        candidate["field"],
        _locator_sort_key(candidate["before_locator"]),
        candidate["matching"],
        candidate["before"],
        candidate["after"],
        candidate["source_json"],
    )


# ---------------------------------------------------------------------------
# Grouping and output construction


def _stable_group_id(
    round_id: str,
    previous_round_id: str | None,
    field: str,
    before: float,
    after: float,
) -> str:
    """Return a stable ``rl-<sha256 prefix>`` identifier for a group.

    The hash covers the round scope, metric name and anchor values only.  It is
    therefore independent of input order, of the number of sources and paths,
    and of the output caps; a later source with the same values keeps the id.
    """
    payload = {
        "domain": _GROUP_ID_DOMAIN,
        "round_id": round_id,
        "previous_round_id": previous_round_id,
        "field": field,
        "before": format(before, ".17g"),
        "after": format(after, ".17g"),
    }
    canonical = json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return _GROUP_ID_PREFIX + digest[:16]


def _direction(before: float, after: float) -> str:
    if _within_tolerance(before, after):
        return "unchanged"
    if after > before:
        return "increased"
    return "decreased"


def _long_format_field(field: str) -> bool:
    return field.strip().lower() in _LONG_FORMAT_FIELDS


def _group_order_key(group: Mapping[str, Any]) -> tuple[Any, ...]:
    previous = group["previous_round_id"]
    return (
        -group["path_count"],
        group["field"],
        group["before"],
        group["after"],
        tuple(group["paths"]),
        group["round_id"],
        "" if previous is None else previous,
        group["group_id"],
    )


def group_related_result_changes(
    changes: Sequence[Mapping[str, Any]] | None,
    *,
    max_groups: int = DEFAULT_MAX_GROUPS,
    max_sources: int = DEFAULT_MAX_SOURCES,
) -> dict[str, Any]:
    """Group same-round, same-metric, same-before/after changes across paths.

    ``changes`` is a sequence of ``round_history`` numeric ``table_changes``
    entries (a single mapping is tolerated as a one-entry sequence).  The
    function is read-only and never mutates its input.  It returns the
    JSON-safe structure documented in the module docstring: ``version``,
    ``groups``, ``meta`` and ``limitations``.  ``candidate`` is always ``True``
    and ``note`` states that equal metric names and values may be independent
    experiments and are not confirmed to share an origin.

    Malformed entries are skipped and counted in ``meta.skipped``; they never
    raise.  A cluster needs at least two distinct ``path`` values to become a
    group.  ``max_groups`` caps the number of output groups and ``max_sources``
    caps ``sources`` per group; both caps record what was omitted in ``meta``,
    in group fields and in ``limitations``.  Negative or non-integer caps raise
    ``ValueError``.
    """
    max_groups = _validate_cap("max_groups", max_groups)
    max_sources = _validate_cap("max_sources", max_sources)

    raw_items = _raw_items(changes)
    skipped = {reason: 0 for reason in _SKIPPED_REASONS}
    candidates: list[dict[str, Any]] = []
    for entry in raw_items:
        candidate = _candidate_from_entry(entry, skipped)
        if candidate is not None:
            candidates.append(candidate)

    candidates.sort(key=_candidate_order_key)

    # Cluster candidates within each (round_id, previous_round_id, field)
    # bucket.  Candidates are sorted by before/after/path, so the first
    # candidate of a cluster is its deterministic anchor and input order cannot
    # change the clustering.
    clusters_by_scope: dict[tuple[str, str | None, str], list[dict[str, Any]]] = {}
    for candidate in candidates:
        scope = (
            candidate["round_id"],
            candidate["previous_round_id"],
            candidate["field"],
        )
        scope_clusters = clusters_by_scope.setdefault(scope, [])
        placed = False
        for cluster in scope_clusters:
            if _within_tolerance(
                candidate["before"], cluster["anchor_before"]
            ) and _within_tolerance(candidate["after"], cluster["anchor_after"]):
                cluster["candidates"].append(candidate)
                placed = True
                break
        if not placed:
            scope_clusters.append(
                {
                    "anchor_before": candidate["before"],
                    "anchor_after": candidate["after"],
                    "candidates": [candidate],
                }
            )

    drafts: list[dict[str, Any]] = []
    single_path_clusters = 0
    single_path_sources = 0
    for scope_clusters in clusters_by_scope.values():
        for cluster in scope_clusters:
            group_candidates = cluster["candidates"]
            paths = sorted({candidate["path"] for candidate in group_candidates})
            if len(paths) < MIN_PATHS:
                single_path_clusters += 1
                single_path_sources += len(group_candidates)
                continue
            anchor = group_candidates[0]
            field = anchor["field"]
            before = anchor["before"]
            after = anchor["after"]
            row_keys = sorted(
                {candidate["row_key"] for candidate in group_candidates if candidate["row_key"]}
            )
            long_format = _long_format_field(field) and len(row_keys) >= 2
            note = LINKING_NOTE
            if long_format:
                note = LINKING_NOTE + " " + (
                    f"注意：long-format 结果表中 field={field!r} 但 row_key 不同"
                    f"（{len(row_keys)} 个），相同数值也可能属于不同指标行，"
                    "关联性更弱，需人工核对。"
                )
            drafts.append(
                {
                    "group_id": _stable_group_id(
                        anchor["round_id"],
                        anchor["previous_round_id"],
                        field,
                        before,
                        after,
                    ),
                    "round_id": anchor["round_id"],
                    "previous_round_id": anchor["previous_round_id"],
                    "field": field,
                    "before": before,
                    "after": after,
                    "before_text": anchor["before_text"],
                    "after_text": anchor["after_text"],
                    "direction": _direction(before, after),
                    "paths": paths,
                    "path_count": len(paths),
                    "source_count": len(group_candidates),
                    "basis": ["same_metric", "same_before_after"],
                    "long_format": long_format,
                    "note": note,
                    "_candidates": group_candidates,
                }
            )

    drafts.sort(key=_group_order_key)
    groups_before_cap = len(drafts)
    kept_drafts = drafts[:max_groups]
    omitted_drafts = drafts[max_groups:]

    groups: list[dict[str, Any]] = []
    sources_omitted_total = 0
    sources_truncated_groups = 0
    sources_emitted = 0
    for draft in kept_drafts:
        ordered = sorted(draft["_candidates"], key=_source_order_key)
        emitted = ordered[:max_sources]
        omitted_count = len(ordered) - len(emitted)
        if omitted_count:
            sources_truncated_groups += 1
            sources_omitted_total += omitted_count
        sources = [candidate["source"] for candidate in emitted]
        sources_emitted += len(sources)
        groups.append(
            {
                "group_id": draft["group_id"],
                "round_id": draft["round_id"],
                "previous_round_id": draft["previous_round_id"],
                "field": draft["field"],
                "before": draft["before"],
                "after": draft["after"],
                "before_text": draft["before_text"],
                "after_text": draft["after_text"],
                "direction": draft["direction"],
                "paths": list(draft["paths"]),
                "path_count": draft["path_count"],
                "source_count": draft["source_count"],
                "sources": sources,
                "sources_truncated": omitted_count > 0,
                "sources_omitted": omitted_count,
                "candidate": True,
                "basis": list(draft["basis"]),
                "long_format": draft["long_format"],
                "note": draft["note"],
            }
        )

    eligible_sources = len(candidates)
    grouped_sources = sum(draft["source_count"] for draft in drafts)
    kept_sources = sum(draft["source_count"] for draft in kept_drafts)
    omitted_group_sources = sum(draft["source_count"] for draft in omitted_drafts)
    long_format_groups = sum(1 for draft in drafts if draft["long_format"])
    skipped_total = sum(skipped.values())

    meta: dict[str, Any] = {
        "input_count": len(raw_items),
        "eligible_source_count": eligible_sources,
        "grouped_source_count": grouped_sources,
        "ungrouped_source_count": eligible_sources - grouped_sources,
        "skipped_count": skipped_total,
        "skipped": skipped,
        "clusters_before_path_filter": len(drafts) + single_path_clusters,
        "multi_path_groups": len(drafts),
        "single_path_groups_ignored": single_path_clusters,
        "single_path_sources_ignored": single_path_sources,
        "long_format_groups": long_format_groups,
        "groups_before_cap": groups_before_cap,
        "groups_kept": len(groups),
        "groups_omitted": len(omitted_drafts),
        "groups_truncated": bool(omitted_drafts),
        "sources_in_kept_groups": kept_sources,
        "sources_emitted": sources_emitted,
        "sources_omitted": sources_omitted_total,
        "sources_truncated": bool(sources_omitted_total),
        "sources_truncated_groups": sources_truncated_groups,
        "sources_in_omitted_groups": omitted_group_sources,
        "truncated": bool(omitted_drafts or sources_omitted_total),
        "max_groups": max_groups,
        "max_sources": max_sources,
        "tolerance": NUMERIC_TOLERANCE,
        "min_paths": MIN_PATHS,
        "round_scoped": True,
    }

    limitations = list(_BASE_LIMITATIONS)
    if skipped_total:
        limitations.append(
            f"共有 {skipped_total} 条输入未参与分组（非映射、缺少 round_id/path/field、"
            "previous_round_id 非法或 before/after 非有限数值），详见 meta.skipped。"
        )
    if long_format_groups:
        limitations.append(
            f"存在 {long_format_groups} 个 long-format 关联候选（field=value/values 且 row_key 不同）："
            "相同数值也可能属于不同指标行，关联性更弱，仅作展示候选，需人工核对。"
        )
    if omitted_drafts:
        limitations.append(
            f"跨文件关联候选组共 {groups_before_cap} 组，超过 max_groups={max_groups}，"
            f"已按排序截断，仅保留前 {len(groups)} 组；省略 {len(omitted_drafts)} 组"
            f"（涉及 {omitted_group_sources} 个来源，group cap）。原 table_changes "
            "不受影响，但被省略的组未在本模块输出。"
        )
    if sources_omitted_total:
        limitations.append(
            f"部分候选组的来源数超过 max_sources={max_sources}，已按稳定顺序截断 sources："
            f"共 {sources_truncated_groups} 组、{sources_omitted_total} 个来源未在 sources 中列出"
            "（source cap；source_count、path_count、paths 仍按全部来源统计；"
            "原 table_changes 不受影响）。"
        )

    return {
        "version": LINKING_VERSION,
        "groups": groups,
        "meta": meta,
        "limitations": limitations,
    }
