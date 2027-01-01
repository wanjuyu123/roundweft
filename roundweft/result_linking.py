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
``OBSERVATION_STATES`` / ``OBSERVATION_SKIPPED_REASONS``
    Lifecycle-state vocabulary and skip-reason vocabulary of
    :func:`group_related_result_observations`.
``group_related_result_observations(observations, *, max_groups=20, max_sources=24)``
    Generalised, read-only linker for result observations that carry lifecycle
    states (numeric modified / removed / added / non-numeric) and may come from
    different formats (CSV tables, JSON result lifecycle events, Markdown table
    changes, ...).  It keeps the output shape of
    :func:`group_related_result_changes` and adds ``metric``,
    ``before_state`` and ``after_state`` to every group.  See "Observation
    linking" below for its rules.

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

Observation linking
-------------------
``group_related_result_observations`` extends the numeric-only grouping above
so that a numeric value that became empty/missing/absent, a numeric value that
was newly added, and a non-numeric text that became numeric can all be linked
across files and formats.  Entries are still only *candidates*: equal metric
names, equal values and equal state transitions may come from independent
experiments.

An input entry is a mapping with ``round_id`` and ``path`` (required), an
optional ``previous_round_id``, a metric name taken from ``metric`` (preferred)
or ``field``, raw ``before``/``after`` values and optional
``before_state``/``after_state``.  States are ``numeric``, ``empty``,
``missing``, ``absent`` and ``non_numeric``.  When a state is omitted it is
inferred from the raw value: a finite ``int``/``float`` (never ``bool``) is
``numeric``; ``None`` is ``missing``; an empty/whitespace string is ``empty``;
any other string, a boolean or a container is ``non_numeric``; a non-finite
float is malformed and the entry is skipped.  A ``numeric`` state requires a
finite number (numeric strings are not parsed).  All other input fields
(``row_key``, ``locator``, ``before_locator``, ``matching``, ``key_columns``,
``original_field``, ``format``, ``source``, ``pointer``, ``candidate``, ...)
are preserved on every source and in the emitted groups' ``sources``.

Grouping key
    ``round_id``, ``previous_round_id``, resolved ``metric`` and the exact
    ``before_state``/``after_state`` pair.  Different round scopes, metrics or
    state pairs never merge.  Within a bucket, candidates are clustered by the
    numeric values that exist (before, after, or both) with the same 1e-9
    anchor clustering as above.  At least two distinct ``path`` values are
    required to form a group.  Non-numeric sides are not compared as text: two
    ``numeric`` -> ``non_numeric`` observations with the same numeric before
    and the same states are one candidate even when their after texts differ
    (each source keeps its own text).
Supported transitions
    Only entries with at least one ``numeric`` side participate.  The supported
    state pairs and their ``direction`` are:

    * ``numeric`` -> ``numeric``: ``increased`` / ``decreased`` /
      ``unchanged`` (1e-9 tolerance), ``basis=["same_metric",
      "same_before_after"]``;
    * ``numeric`` -> ``empty`` / ``missing`` / ``absent``: ``removed`` (a value
      became empty/missing/absent; *not* proof that an experiment or a
      conclusion was deleted);
    * ``empty`` / ``missing`` / ``absent`` -> ``numeric``: ``added``;
    * ``non_numeric`` -> ``numeric``: ``added``, distinguished in ``note`` and
      ``meta.from_non_numeric_groups`` from a missing-to-numeric addition;
    * ``numeric`` -> ``non_numeric``: ``modified`` (the value became
      non-numeric text; not treated as a removal).

    All transitions other than ``numeric`` -> ``numeric`` use
    ``basis=["same_metric", "same_state"]``.  Entries whose two states are both
    non-``numeric`` (both missing/empty/non-numeric) are skipped as
    ``unsupported_transition`` and never reported as removals or additions.
    ``empty``, ``missing`` and ``absent`` are different states and are never
    merged with each other.  When a side is not ``numeric`` its group-level
    ``before``/``after`` is ``None``; ``before_text``/``after_text`` preserve
    the display text, and each source keeps its raw value, text and states.

Output
    Same envelope as :func:`group_related_result_changes`
    (``version=LINKING_VERSION``, ``groups``, ``meta``, ``limitations``).
    Each group keeps ``field`` (equal to ``metric``) for schema compatibility
    and adds ``metric``, ``before_state`` and ``after_state``.  ``group_id`` is
    a stable hash of the round scope, metric, state pair and anchor numeric
    values (it includes the states and uses an observation-specific hash
    domain, so it is stable across input order, path sets and caps but is not
    interchangeable with the numeric-only ids above).  Groups are ordered by
    ``path_count`` descending, then ``metric``, ``before``, ``after`` (``None``
    is ordered before numbers, stably), ``direction``, ``paths``, ``round_id``,
    ``previous_round_id`` and ``group_id``.  ``long_format`` and the
    ``note`` long-format caveat follow the same rule as above, using the
    resolved ``metric``.  ``meta`` mirrors the numeric-only function's counts
    and caps (``skipped`` always carries ``non_mapping``, ``missing_round_id``,
    ``invalid_previous_round_id``, ``missing_path``, ``missing_metric``,
    ``invalid_values`` and ``unsupported_transition``), and adds
    ``direction_counts`` (all six directions, before caps),
    ``from_non_numeric_groups`` and ``to_non_numeric_groups``.  The
    ``candidate=True`` flag and the note remain normative: equal metric,
    values and states may be independent experiments and are only display
    candidates, never confirmed common origin.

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
    "OBSERVATION_STATES",
    "OBSERVATION_SKIPPED_REASONS",
    "OBSERVATION_DIRECTIONS",
    "OBSERVATION_LINKING_NOTE_ZH",
    "OBSERVATION_LINKING_NOTE_EN",
    "OBSERVATION_LINKING_NOTE",
    "group_related_result_changes",
    "group_related_result_observations",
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


# ---------------------------------------------------------------------------
# Observation linking: lifecycle states and cross-format metric observations

#: Lifecycle states accepted for ``before_state``/``after_state``.
OBSERVATION_STATES = ("numeric", "empty", "missing", "absent", "non_numeric")
#: States that mean "no numeric value here" for lifecycle transitions.
_MISSING_SIDE_STATES = frozenset({"empty", "missing", "absent"})
_OBSERVATION_STATE_SET = frozenset(OBSERVATION_STATES)
#: Skip reasons recorded in ``meta.skipped`` (always present, zero default).
OBSERVATION_SKIPPED_REASONS = (
    "non_mapping",
    "missing_round_id",
    "invalid_previous_round_id",
    "missing_path",
    "missing_metric",
    "invalid_values",
    "unsupported_transition",
)
#: Directions emitted by :func:`group_related_result_observations`.
OBSERVATION_DIRECTIONS = (
    "added",
    "decreased",
    "increased",
    "modified",
    "removed",
    "unchanged",
)

OBSERVATION_LINKING_NOTE_ZH = (
    "相同指标+相同前后值/状态可能来自独立实验，仅候选，未确认同源；"
    "仅作关联展示候选，不代表同一实验、同一代码、同一原因或同一结论。"
)
OBSERVATION_LINKING_NOTE_EN = (
    "Same metric and identical before/after values or lifecycle states may come "
    "from independent experiments; this is only a display candidate for "
    "relatedness, not confirmed common origin."
)
OBSERVATION_LINKING_NOTE = (
    OBSERVATION_LINKING_NOTE_ZH + " " + OBSERVATION_LINKING_NOTE_EN
)

_OBSERVATION_GROUP_ID_DOMAIN = (
    "roundweft.result_linking/observations/" + LINKING_VERSION
)

_OBSERVATION_BASE_LIMITATIONS = (
    "本模块只读：不修改、删除、合并或去重输入的 observations，也不修改调用方对象；"
    "每个来源条目都保留在 groups[*].sources 中（受 max_sources 限幅时记录于 "
    "sources_truncated/sources_omitted 与 meta）。",
    "相同指标+相同前后值/状态可能是独立实验，仅作关联展示候选，未确认同源；"
    "候选不代表同一实验、同一代码、同一原因或同一结论。",
    "只在同一个 round_id、同一个 previous_round_id、同一个 metric（metric 优先，缺失时取 field）"
    "和同一 before_state/after_state 组合内分组；不同轮次、不同上一轮、不同指标或不同状态组合"
    "不合并；缺少 round_id 的条目被跳过。",
    "状态语义：numeric 表示有限数值；empty/missing/absent 表示空、缺失或字段/行不存在；"
    "non_numeric 表示不可解析为有限数值的文本。numeric→empty/missing/absent 记为 removed"
    "（数值转为空/缺失，不等同于实验、结论或数据被删除）；empty/missing/absent→numeric "
    "记为 added；non_numeric→numeric 也记为 added，但在 direction/note 中区分来源；"
    "numeric→non_numeric 记为 modified，不按缺失或删除处理；两侧均非 numeric 的条目不参与分组。",
    "仅当至少一侧为 numeric 时才参与分组；数值相同按绝对容差 1e-9 判定，采用确定性的锚点聚类"
    "（容差关系不具传递性）。numeric→numeric 要求 before 与 after 都在容差内一致；"
    "只有一侧为 numeric 时只比较该侧的数值。",
    "非数值一侧不比较文本内容（仅按状态归组）；组的 before_text/after_text 取自排序后的锚点来源，"
    "其他来源的原始文本保留在各 sources 中。",
    "至少需要 2 个不同 path 才成组；同一 path 的多行或同一来源类型的多个条目本身不构成跨文件组"
    "（计数见 meta.single_path_groups_ignored）。",
    "分组只比较 metric 名称、状态与数值，不判断不同文件/格式中同名指标是否真的测量同一指标"
    "（单位、口径、样本可能不同）；跨格式关联尤其需要人工核对。",
    "before/after 仅在对应状态为 numeric 时输出为有限数值；非 numeric 一侧在 group 中为 None，"
    "但 before_state/after_state 与 before_text/after_text 始终保留。",
)

#: Sentinel for an explicitly supplied but unrecognized lifecycle state.
_INVALID_OBSERVATION_STATE = object()


def _observation_metric(entry: Mapping[str, Any]) -> str:
    """Resolve the metric name; ``metric`` wins over ``field``."""
    for key in ("metric", "field"):
        raw = entry.get(key)
        if isinstance(raw, str):
            text = raw.strip()
            if text:
                return text
    return ""


def _explicit_observation_state(raw: Any) -> Any:
    """Normalize an explicit state; ``None`` means omitted, sentinel invalid."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        return _INVALID_OBSERVATION_STATE
    text = raw.strip().lower()
    if not text:
        return None
    if text in _OBSERVATION_STATE_SET:
        return text
    return _INVALID_OBSERVATION_STATE


def _infer_observation_state(raw: Any) -> str | None:
    """Infer a state from a raw value; ``None`` means malformed numeric."""
    if _finite_number(raw) is not None:
        return "numeric"
    if raw is None:
        return "missing"
    if isinstance(raw, str):
        return "empty" if not raw.strip() else "non_numeric"
    if isinstance(raw, bool):
        return "non_numeric"
    if isinstance(raw, (int, float)):
        # Non-finite floats (and ints too large for a float) are malformed
        # numeric values, not non-numeric text.
        return None
    return "non_numeric"


def _resolve_observation_state(
    entry: Mapping[str, Any], key: str, raw_value: Any
) -> tuple[str | None, float | None, bool]:
    """Resolve ``(state, numeric_value, ok)`` for one side of an observation."""
    explicit = _explicit_observation_state(entry.get(key + "_state"))
    if explicit is _INVALID_OBSERVATION_STATE:
        return (None, None, False)
    if explicit is None:
        state = _infer_observation_state(raw_value)
        if state is None:
            return (None, None, False)
    else:
        state = explicit
    number: float | None = None
    if state == "numeric":
        number = _finite_number(raw_value)
        if number is None:
            # A numeric state must carry a finite number; numeric strings are
            # never parsed here.
            return (None, None, False)
    return (state, number, True)


def _observation_side_text(
    entry: Mapping[str, Any],
    key: str,
    raw_value: Any,
    number: float | None,
) -> str:
    """Resolve display text for one side, preferring supplied text."""
    raw_text = entry.get(key + "_text")
    if number is not None:
        return _display_text(raw_text, number)
    if isinstance(raw_text, str) and raw_text.strip():
        return raw_text
    if raw_text is not None and not isinstance(raw_text, str):
        text = _string_or_empty(raw_text)
        if text:
            return text
    if raw_value is not None:
        return _string_or_empty(raw_value)
    return ""


def _number_order_key(value: float | None) -> tuple[int, float]:
    """Total order for optional numbers: ``None`` sorts before numbers."""
    return (0, 0.0) if value is None else (1, value)


def _observation_transition_supported(before_state: str, after_state: str) -> bool:
    """Only transitions with at least one ``numeric`` side are supported."""
    return before_state == "numeric" or after_state == "numeric"


def _observation_direction(
    before_state: str,
    after_state: str,
    before: float | None,
    after: float | None,
) -> str:
    """Direction for one supported state pair."""
    if before_state == "numeric" and after_state == "numeric":
        # Both numeric states guarantee non-None finite values.
        if before is not None and after is not None:
            return _direction(before, after)
        return "modified"
    if before_state == "numeric" and after_state in _MISSING_SIDE_STATES:
        return "removed"
    if before_state in _MISSING_SIDE_STATES and after_state == "numeric":
        return "added"
    if before_state == "non_numeric" and after_state == "numeric":
        return "added"
    if before_state == "numeric" and after_state == "non_numeric":
        return "modified"
    # Unreachable for validated candidates; keep a deterministic fallback.
    return "modified"


def _observation_transition_note(before_state: str, after_state: str) -> str:
    """Caveat that distinguishes the lifecycle/source of a transition."""
    if before_state == "numeric" and after_state == "numeric":
        return ""
    if before_state == "numeric" and after_state in _MISSING_SIDE_STATES:
        return (
            f"生命周期状态为 before=numeric → after={after_state}：数值转为空/缺失/不存在，"
            "记为 removed；不表示实验、结论或数据被删除，也不代表不再报告该结果。"
        )
    if before_state in _MISSING_SIDE_STATES and after_state == "numeric":
        return (
            f"生命周期状态为 before={before_state} → after=numeric：数值从空/缺失/不存在"
            "变为有效数值，记为 added；不等同于新增实验或新增结论。"
        )
    if before_state == "non_numeric" and after_state == "numeric":
        return (
            "生命周期状态为 before=non_numeric → after=numeric：此前是非数值文本，"
            "按 added 记录但来源区别于空/缺失→numeric，需核对原始文本。"
        )
    if before_state == "numeric" and after_state == "non_numeric":
        return (
            "生命周期状态为 before=numeric → after=non_numeric：after 是非数值文本，"
            "记为 modified（不按缺失或未报告处理）；非数值一侧仅按状态归组，需核对原始文本。"
        )
    return ""


def _observation_candidate_from_entry(
    entry: Any, skipped: dict[str, int]
) -> dict[str, Any] | None:
    """Normalize one observation entry, or record why it cannot participate."""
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

    metric = _observation_metric(entry)
    if not metric:
        skipped["missing_metric"] += 1
        return None

    before_raw = entry.get("before")
    after_raw = entry.get("after")
    before_state, before, before_ok = _resolve_observation_state(
        entry, "before", before_raw
    )
    after_state, after, after_ok = _resolve_observation_state(
        entry, "after", after_raw
    )
    if (
        not before_ok
        or not after_ok
        or before_state is None
        or after_state is None
    ):
        skipped["invalid_values"] += 1
        return None
    if not _observation_transition_supported(before_state, after_state):
        skipped["unsupported_transition"] += 1
        return None

    before_text = _observation_side_text(entry, "before", before_raw, before)
    after_text = _observation_side_text(entry, "after", after_raw, after)
    row_key = _string_or_empty(entry.get("row_key"))
    locator = _string_or_empty(entry.get("locator"))
    before_locator = _string_or_empty(entry.get("before_locator"))
    matching = _string_or_empty(entry.get("matching"))
    key_columns = _normalized_key_columns(entry.get("key_columns"))

    raw_format = entry.get("format")
    format_name = raw_format.strip() if isinstance(raw_format, str) else ""
    raw_source = entry.get("source")
    source_name = raw_source.strip() if isinstance(raw_source, str) else ""

    raw_original_field = entry.get("original_field")
    raw_field = entry.get("field")
    field_text = raw_field.strip() if isinstance(raw_field, str) else ""
    if isinstance(raw_original_field, str) and raw_original_field.strip():
        original_field = raw_original_field.strip()
    elif field_text:
        original_field = field_text
    else:
        original_field = metric

    source = _json_safe(entry)
    if not isinstance(source, dict):
        source = {}
    # Raw (JSON-safe) values are preserved for non-numeric sides; numeric
    # sides expose the normalized finite float used for grouping.
    source_before = source.get("before")
    source_after = source.get("after")
    if before_state == "numeric":
        source_before = before
    if after_state == "numeric":
        source_after = after
    # Always expose the normalized fields used by the linker, while keeping
    # every additional field that the input entry carried.  ``original_field``
    # records the source-format field name (``field`` itself is normalized to
    # the resolved ``metric`` for schema compatibility).
    source.update(
        {
            "round_id": round_id,
            "previous_round_id": previous_round_id,
            "path": path,
            "metric": metric,
            "field": metric,
            "original_field": original_field,
            "format": format_name,
            "source": source_name,
            "row_key": row_key,
            "locator": locator,
            "before_locator": before_locator,
            "matching": matching,
            "key_columns": key_columns,
            "before": source_before,
            "after": source_after,
            "before_text": before_text,
            "after_text": after_text,
            "before_state": before_state,
            "after_state": after_state,
        }
    )
    source_json = json.dumps(
        source,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return {
        "round_id": round_id,
        "previous_round_id": previous_round_id,
        "path": path,
        "metric": metric,
        "field": metric,
        "original_field": original_field,
        "format": format_name,
        "source_name": source_name,
        "row_key": row_key,
        "locator": locator,
        "before_locator": before_locator,
        "matching": matching,
        "key_columns": key_columns,
        "before": before,
        "after": after,
        "before_text": before_text,
        "after_text": after_text,
        "before_state": before_state,
        "after_state": after_state,
        "source": source,
        "source_json": source_json,
    }


def _observation_candidate_order_key(candidate: Mapping[str, Any]) -> tuple[Any, ...]:
    """Total order used before clustering; independent of input order."""
    previous = candidate["previous_round_id"]
    return (
        candidate["round_id"],
        "" if previous is None else previous,
        candidate["metric"],
        candidate["before_state"],
        candidate["after_state"],
        _number_order_key(candidate["before"]),
        _number_order_key(candidate["after"]),
        candidate["path"],
        _locator_sort_key(candidate["locator"]),
        candidate["row_key"],
        _locator_sort_key(candidate["before_locator"]),
        candidate["matching"],
        candidate["original_field"],
        candidate["format"],
        candidate["source_name"],
        candidate["source_json"],
    )


def _observation_source_order_key(candidate: Mapping[str, Any]) -> tuple[Any, ...]:
    """Deterministic source order inside an observation group."""
    return (
        candidate["path"],
        _locator_sort_key(candidate["locator"]),
        candidate["row_key"],
        candidate["metric"],
        _locator_sort_key(candidate["before_locator"]),
        candidate["matching"],
        _number_order_key(candidate["before"]),
        _number_order_key(candidate["after"]),
        candidate["before_state"],
        candidate["after_state"],
        candidate["format"],
        candidate["source_name"],
        candidate["original_field"],
        candidate["source_json"],
    )


def _observation_values_match(
    candidate: Mapping[str, Any],
    anchor_before: float | None,
    anchor_after: float | None,
) -> bool:
    """Whether a candidate matches a cluster anchor on its numeric sides."""
    before = candidate["before"]
    after = candidate["after"]
    if before is None:
        if anchor_before is not None:
            return False
    elif anchor_before is None or not _within_tolerance(before, anchor_before):
        return False
    if after is None:
        if anchor_after is not None:
            return False
    elif anchor_after is None or not _within_tolerance(after, anchor_after):
        return False
    return True


def _stable_observation_group_id(
    round_id: str,
    previous_round_id: str | None,
    metric: str,
    before_state: str,
    after_state: str,
    before: float | None,
    after: float | None,
) -> str:
    """Stable ``rl-<sha256 prefix>`` id including lifecycle states.

    The hash covers the round scope, metric, state pair and anchor numeric
    values only.  It is independent of input order, of the set of paths and
    sources, and of the output caps.  It uses an observation-specific domain
    so it cannot be confused with the numeric-only ids of
    :func:`group_related_result_changes`.
    """
    payload = {
        "domain": _OBSERVATION_GROUP_ID_DOMAIN,
        "round_id": round_id,
        "previous_round_id": previous_round_id,
        "metric": metric,
        "before_state": before_state,
        "after_state": after_state,
        "before": None if before is None else format(before, ".17g"),
        "after": None if after is None else format(after, ".17g"),
    }
    canonical = json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return _GROUP_ID_PREFIX + digest[:16]


def _observation_group_order_key(group: Mapping[str, Any]) -> tuple[Any, ...]:
    """Deterministic group order: paths, metric, values (None stable), ..."""
    previous = group["previous_round_id"]
    return (
        -group["path_count"],
        group["metric"],
        _number_order_key(group["before"]),
        _number_order_key(group["after"]),
        group["direction"],
        tuple(group["paths"]),
        group["round_id"],
        "" if previous is None else previous,
        group["group_id"],
    )


def group_related_result_observations(
    observations: Sequence[Mapping[str, Any]] | None,
    *,
    max_groups: int = DEFAULT_MAX_GROUPS,
    max_sources: int = DEFAULT_MAX_SOURCES,
) -> dict[str, Any]:
    """Group same-round, same-metric observations across paths and states.

    ``observations`` is a sequence of result observations (a single mapping is
    tolerated) from any format: numeric ``table_changes`` entries, JSON result
    lifecycle events, Markdown table changes, or cross-format metric
    observations.  Each entry needs ``round_id`` and ``path`` plus a metric
    name in ``metric`` or ``field``; ``before``/``after`` may be ``None`` and
    ``before_state``/``after_state`` may be given explicitly or inferred from
    the raw values.  The function is read-only and never mutates its input.

    Entries group only when they share ``round_id``, ``previous_round_id``,
    the resolved metric and the exact state pair; numeric sides must agree
    within 1e-9.  At least two distinct paths are required.  Supported
    transitions are numeric->numeric (``increased``/``decreased``/
    ``unchanged``), numeric->empty/missing/absent (``removed``),
    empty/missing/absent->numeric (``added``), non_numeric->numeric
    (``added``, source distinguished in ``note``) and numeric->non_numeric
    (``modified``).  Entries with no numeric side are skipped as
    ``unsupported_transition`` and are never reported as removals or
    additions.

    Returns the JSON-safe structure documented in the module docstring:
    ``version``, ``groups``, ``meta`` and ``limitations``.  Every group keeps
    ``field`` (equal to ``metric``) for compatibility with
    :func:`group_related_result_changes` and adds ``metric``,
    ``before_state`` and ``after_state``.  ``candidate`` is always ``True`` and
    ``note`` states that equal metric names, values and states may be
    independent experiments and are not confirmed to share an origin.

    Malformed entries are skipped and counted in ``meta.skipped``; they never
    raise.  ``max_groups`` caps the number of output groups and ``max_sources``
    caps ``sources`` per group; both record what was omitted in ``meta``, in
    group fields and in ``limitations``.  Negative or non-integer caps raise
    ``ValueError``.
    """
    max_groups = _validate_cap("max_groups", max_groups)
    max_sources = _validate_cap("max_sources", max_sources)

    raw_items = _raw_items(observations)
    skipped = {reason: 0 for reason in OBSERVATION_SKIPPED_REASONS}
    candidates: list[dict[str, Any]] = []
    for entry in raw_items:
        candidate = _observation_candidate_from_entry(entry, skipped)
        if candidate is not None:
            candidates.append(candidate)

    candidates.sort(key=_observation_candidate_order_key)

    # Cluster candidates within each (round, previous round, metric, states)
    # bucket.  Candidates are globally sorted, so the first candidate of a
    # cluster is its deterministic anchor and input order cannot change the
    # clustering or the displayed values/texts.
    clusters_by_scope: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for candidate in candidates:
        scope = (
            candidate["round_id"],
            candidate["previous_round_id"],
            candidate["metric"],
            candidate["before_state"],
            candidate["after_state"],
        )
        scope_clusters = clusters_by_scope.setdefault(scope, [])
        placed = False
        for cluster in scope_clusters:
            if _observation_values_match(
                candidate, cluster["anchor_before"], cluster["anchor_after"]
            ):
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
            metric = anchor["metric"]
            before = anchor["before"]
            after = anchor["after"]
            before_state = anchor["before_state"]
            after_state = anchor["after_state"]
            direction = _observation_direction(
                before_state, after_state, before, after
            )
            row_keys = sorted(
                {
                    candidate["row_key"]
                    for candidate in group_candidates
                    if candidate["row_key"]
                }
            )
            long_format = _long_format_field(metric) and len(row_keys) >= 2
            note = OBSERVATION_LINKING_NOTE
            transition_note = _observation_transition_note(
                before_state, after_state
            )
            if transition_note:
                note = note + " " + transition_note
            if long_format:
                note = note + " " + (
                    f"注意：long-format 结果表中 metric={metric!r} 但 row_key 不同"
                    f"（{len(row_keys)} 个），相同数值/状态也可能属于不同指标行，"
                    "关联性更弱，需人工核对。"
                )
            basis = (
                ["same_metric", "same_before_after"]
                if before_state == "numeric" and after_state == "numeric"
                else ["same_metric", "same_state"]
            )
            drafts.append(
                {
                    "group_id": _stable_observation_group_id(
                        anchor["round_id"],
                        anchor["previous_round_id"],
                        metric,
                        before_state,
                        after_state,
                        before,
                        after,
                    ),
                    "round_id": anchor["round_id"],
                    "previous_round_id": anchor["previous_round_id"],
                    "field": metric,
                    "metric": metric,
                    "before": before,
                    "after": after,
                    "before_text": anchor["before_text"],
                    "after_text": anchor["after_text"],
                    "before_state": before_state,
                    "after_state": after_state,
                    "direction": direction,
                    "paths": paths,
                    "path_count": len(paths),
                    "source_count": len(group_candidates),
                    "basis": basis,
                    "long_format": long_format,
                    "note": note,
                    "_candidates": group_candidates,
                }
            )

    drafts.sort(key=_observation_group_order_key)
    groups_before_cap = len(drafts)
    kept_drafts = drafts[:max_groups]
    omitted_drafts = drafts[max_groups:]

    groups: list[dict[str, Any]] = []
    sources_omitted_total = 0
    sources_truncated_groups = 0
    sources_emitted = 0
    for draft in kept_drafts:
        ordered = sorted(
            draft["_candidates"], key=_observation_source_order_key
        )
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
                "metric": draft["metric"],
                "before": draft["before"],
                "after": draft["after"],
                "before_text": draft["before_text"],
                "after_text": draft["after_text"],
                "before_state": draft["before_state"],
                "after_state": draft["after_state"],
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
    direction_counts = {direction: 0 for direction in OBSERVATION_DIRECTIONS}
    for draft in drafts:
        direction_counts[draft["direction"]] += 1
    from_non_numeric_groups = sum(
        1
        for draft in drafts
        if draft["before_state"] == "non_numeric"
        and draft["after_state"] == "numeric"
    )
    to_non_numeric_groups = sum(
        1
        for draft in drafts
        if draft["before_state"] == "numeric"
        and draft["after_state"] == "non_numeric"
    )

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
        "direction_counts": direction_counts,
        "from_non_numeric_groups": from_non_numeric_groups,
        "to_non_numeric_groups": to_non_numeric_groups,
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
        "states": list(OBSERVATION_STATES),
    }

    limitations = list(_OBSERVATION_BASE_LIMITATIONS)
    if skipped_total:
        limitations.append(
            f"共有 {skipped_total} 条输入未参与分组（非映射、缺少 round_id/path/metric、"
            "previous_round_id 非法、状态/数值非法，或两侧均非 numeric），详见 meta.skipped。"
        )
    if skipped["unsupported_transition"]:
        limitations.append(
            f"其中 {skipped['unsupported_transition']} 条两侧均非 numeric"
            "（缺失/空/不存在/非数值的任意组合），不构成受支持的数值结果变化，"
            "未成组，也未按删除或新增处理。"
        )
    if from_non_numeric_groups:
        limitations.append(
            f"有 {from_non_numeric_groups} 个 added 组来自 non_numeric→numeric"
            "（非数值文本变为数值），与空/缺失→numeric 的来源不同；"
            "已在各组 note 中标明，需核对原始文本。"
        )
    if to_non_numeric_groups:
        limitations.append(
            f"有 {to_non_numeric_groups} 个 modified 组来自 numeric→non_numeric"
            "（数值变为非数值文本），不是 numeric→numeric 的数值修改，"
            "也不按缺失或删除处理；需核对原始文本。"
        )
    if single_path_clusters:
        limitations.append(
            f"另有 {single_path_clusters} 个候选簇仅涉及 1 个 path"
            f"（共 {single_path_sources} 条来源），未达到至少 2 个不同 path 的成组要求，"
            "未输出（同一 path 的多行不构成跨文件关联）。"
        )
    if long_format_groups:
        limitations.append(
            f"存在 {long_format_groups} 个 long-format 关联候选"
            "（metric=value/values 且 row_key 不同）：相同数值/状态也可能属于不同指标行，"
            "关联性更弱，仅作展示候选，需人工核对。"
        )
    if omitted_drafts:
        limitations.append(
            f"跨格式/生命周期关联候选组共 {groups_before_cap} 组，"
            f"超过 max_groups={max_groups}，已按排序截断，仅保留前 {len(groups)} 组；"
            f"省略 {len(omitted_drafts)} 组（涉及 {omitted_group_sources} 个来源，"
            "group cap）。原 observations 不受影响，但被省略的组未在本模块输出。"
        )
    if sources_omitted_total:
        limitations.append(
            f"部分候选组的来源数超过 max_sources={max_sources}，"
            f"已按稳定顺序截断 sources：共 {sources_truncated_groups} 组、"
            f"{sources_omitted_total} 个来源未在 sources 中列出"
            "（source cap；source_count、path_count、paths 仍按全部来源统计；"
            "原 observations 不受影响）。"
        )

    return {
        "version": LINKING_VERSION,
        "groups": groups,
        "meta": meta,
        "limitations": limitations,
    }
