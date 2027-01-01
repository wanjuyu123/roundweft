"""Result lifecycle events for Roundweft's deterministic research history.

The research history used to report only numeric cells that were numeric on both
sides of an adjacent-round comparison.  This module adds the rest of a result's
lifecycle:

* ``numeric_added`` — numeric values appear in a new row, new column, new file,
  or a cell that was previously non-numeric;
* ``numeric_modified`` — numeric value changed (the existing table-change view);
* ``numeric_removed`` — a numeric value became empty/missing, or disappeared
  with a deleted row/column/file;
* ``numeric_from_empty`` — an empty/missing cell became numeric;
* ``row_added`` / ``row_deleted``;
* ``column_added`` / ``column_deleted``;
* ``file_added`` / ``file_deleted``;
* ``historical_result_restored`` — a value returns to a value seen in an earlier
  non-adjacent round;
* ``indeterminate`` — a numeric cell became non-numeric/unparsed, or another
  change cannot be classified without guessing.

Availability is separate from a real deletion.  A missing historical view, an
unreadable file, an oversized table and malformed content are recorded as
``material_unavailable`` or ``parse_error``; only an absent row/column/file in an
available and parsed view is reported as deleted.  Events are deterministic
candidates with evidence locators, never semantic conclusions.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

LIFECYCLE_VERSION = "0.1"

MAX_EVENTS_PER_ROUND = 120
MAX_EVENTS_TOTAL = 240
MAX_EVENT_VALUE_SAMPLES = 6
MAX_LIFECYCLE_NOTES = 24

MISSING_TOKENS = frozenset(
    {
        "",
        "na",
        "n/a",
        "n.a.",
        "n.a",
        "nan",
        "null",
        "none",
        "missing",
        ".",
        "-",
        "—",
        "–",
        "?",
        "not available",
        "not applicable",
    }
)

EVENT_PRIORITY = {
    "file_deleted": 0,
    "column_deleted": 1,
    "row_deleted": 2,
    "numeric_removed": 3,
    "numeric_from_empty": 4,
    "historical_result_restored": 5,
    "indeterminate": 6,
    "numeric_added": 7,
    "numeric_modified": 8,
    "row_added": 9,
    "column_added": 10,
    "file_added": 11,
}

EVENT_LABELS: dict[str, tuple[str, str]] = {
    "numeric_added": ("数值新增", "Numeric value added"),
    "numeric_modified": ("数值修改", "Numeric value modified"),
    "numeric_removed": ("数值转为空值", "Numeric value removed / missing"),
    "numeric_from_empty": ("空值恢复为有效值", "Numeric value restored from empty"),
    "row_added": ("结果行新增", "Result row added"),
    "row_deleted": ("结果行删除", "Result row deleted"),
    "column_added": ("结果列新增", "Result column added"),
    "column_deleted": ("结果列删除", "Result column deleted"),
    "file_added": ("结果文件新增", "Result file added"),
    "file_deleted": ("结果文件删除", "Result file deleted"),
    "historical_result_restored": (
        "历史结果恢复",
        "Historical result restored",
    ),
    "indeterminate": ("无法判断", "Indeterminate"),
}

_NUMERIC_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_THOUSANDS_RE = re.compile(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?")


def finite_number(value: Any) -> float | None:
    """Parse one cell into a finite float using the history table rules."""

    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if "," in text and _THOUSANDS_RE.fullmatch(text):
        text = text.replace(",", "")
    if not _NUMERIC_RE.fullmatch(text):
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def cell_state(value: Any) -> str:
    """Classify a table cell as numeric / empty / missing / non_numeric.

    ``empty`` is a blank/whitespace-only cell.  ``missing`` is an explicit
    missing-value token (``NA``, ``NaN``, ``null``, ``.`` ...).  ``non_numeric``
    is a non-empty value that is not a finite number (for example ``0.028***``,
    ``(0.009)`` or ``pending``) and is treated as a parse/format limitation, not
    as a deletion.
    """

    text = str(value).strip() if value is not None else ""
    if finite_number(text) is not None:
        return "numeric"
    if not text:
        return "empty"
    if text.casefold() in MISSING_TOKENS:
        return "missing"
    return "non_numeric"


def _is_missing_state(state: str) -> bool:
    return state in ("empty", "missing")


def _sample_numeric_cells(
    header: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    limit: int = MAX_EVENT_VALUE_SAMPLES,
) -> tuple[int, list[str], list[dict[str, Any]]]:
    count = 0
    fields: list[str] = []
    samples: list[dict[str, Any]] = []
    for row_index, cells in enumerate(rows):
        for column, cell in enumerate(cells):
            number = finite_number(cell)
            if number is None:
                continue
            count += 1
            field = (
                str(header[column]).strip()
                if column < len(header) and str(header[column]).strip()
                else f"column_{column + 1}"
            )
            if field not in fields:
                fields.append(field)
            if len(samples) < limit:
                samples.append(
                    {
                        "row_index": row_index + 1,
                        "field": field,
                        "value": number,
                        "value_text": str(cell).strip(),
                    }
                )
    return count, fields[:12], samples


def numeric_table_summary(
    header: Sequence[str],
    rows: Sequence[Sequence[str]],
) -> tuple[int, list[str], list[dict[str, Any]]]:
    """Public summary helper: numeric cell count, field names and samples."""

    return _sample_numeric_cells(header, rows)


def _base_event(
    *,
    round_id: str,
    previous_round_id: str,
    event_type: str,
    path: str,
    table_role: str = "result_table",
) -> dict[str, Any]:
    return {
        "round_id": str(round_id),
        "previous_round_id": str(previous_round_id or ""),
        "type": event_type,
        "label_zh": EVENT_LABELS.get(event_type, (event_type, event_type))[0],
        "label_en": EVENT_LABELS.get(event_type, (event_type, event_type))[1],
        "path": str(path or ""),
        "table_role": table_role,
        "row_key": "",
        "field": "",
        "column": "",
        "before": None,
        "after": None,
        "before_text": "",
        "after_text": "",
        "before_state": "",
        "after_state": "",
        "locator": "",
        "before_locator": "",
        "matching": "",
        "key_columns": [],
        "category": "structure",
        "source": "",
        "certainty": "observed",
        "basis": [],
        "note": "",
    }


def matched_row_events(
    *,
    round_id: str,
    previous_round_id: str,
    path: str,
    header: Sequence[str],
    before_cells: Sequence[str],
    before_line: int,
    after_cells: Sequence[str],
    after_line: int,
    row_key: str,
    matching: str,
    key_columns: Sequence[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Lifecycle events for one row matched between adjacent views.

    ``numeric_modified`` events are produced separately from the existing
    ``table_changes`` list; this function covers numeric removed / from-empty /
    non-numeric transitions and indeterminate cases.
    """

    events: list[dict[str, Any]] = []
    indeterminate: list[dict[str, Any]] = []
    certainty = "candidate_row_order" if matching == "row_order" else "observed"
    for index in range(len(header)):
        before_raw = before_cells[index] if index < len(before_cells) else ""
        after_raw = after_cells[index] if index < len(after_cells) else ""
        before_state = cell_state(before_raw)
        after_state = cell_state(after_raw)
        before_number = finite_number(before_raw)
        after_number = finite_number(after_raw)
        field = str(header[index]).strip() or f"column_{index + 1}"
        base = {
            "round_id": str(round_id),
            "previous_round_id": str(previous_round_id or ""),
            "path": str(path),
            "row_key": row_key,
            "field": field,
            "locator": f"row={after_line}",
            "before_locator": f"row={before_line}",
            "matching": matching,
            "key_columns": list(key_columns),
            "before_state": before_state,
            "after_state": after_state,
            "before_text": str(before_raw).strip(),
            "after_text": str(after_raw).strip(),
            "certainty": certainty,
        }
        if before_state == "numeric" and after_state == "numeric":
            # Numeric modifications are emitted from table_changes so that the
            # two views cannot disagree about the numeric delta.
            continue
        if before_state == "numeric" and _is_missing_state(after_state):
            event = _base_event(
                round_id=round_id,
                previous_round_id=previous_round_id,
                event_type="numeric_removed",
                path=path,
            )
            event.update(base)
            event.update(
                {
                    "before": before_number,
                    "source": "matched_cell",
                    "category": "result",
                    "basis": ["same_row_key", "numeric_to_missing"],
                    "note": (
                        "数值在当前轮变为空值或缺失标记；是数据缺失还是尚未填写未知，"
                        "按缺失处理，未当作删除。"
                        if after_state == "missing"
                        else "数值在当前轮变为空单元格；按数据缺失处理，未当作删除。"
                    ),
                }
            )
            events.append(event)
        elif _is_missing_state(before_state) and after_state == "numeric":
            event = _base_event(
                round_id=round_id,
                previous_round_id=previous_round_id,
                event_type="numeric_from_empty",
                path=path,
            )
            event.update(base)
            event.update(
                {
                    "after": after_number,
                    "source": "matched_cell",
                    "category": "result",
                    "basis": ["same_row_key", "missing_to_numeric"],
                    "note": "空值或缺失单元格在本轮恢复为数值。",
                }
            )
            events.append(event)
        elif before_state == "non_numeric" and after_state == "numeric":
            event = _base_event(
                round_id=round_id,
                previous_round_id=previous_round_id,
                event_type="numeric_added",
                path=path,
            )
            event.update(base)
            event.update(
                {
                    "after": after_number,
                    "source": "from_non_numeric",
                    "category": "result",
                    "basis": ["same_row_key", "non_numeric_to_numeric"],
                    "note": "此前单元格不是可解析数值，本轮成为数值；按数值新增记录。",
                }
            )
            events.append(event)
        elif before_state == "numeric" and after_state == "non_numeric":
            record = {
                "round_id": str(round_id),
                "previous_round_id": str(previous_round_id or ""),
                "path": str(path),
                "row_key": row_key,
                "field": field,
                "locator": f"row={after_line}",
                "before_locator": f"row={before_line}",
                "status": "parse_error",
                "reason": "numeric_to_non_numeric",
                "detail": (
                    f"数值 {before_raw!r} 在本轮变为非数值文本 {after_raw!r}；"
                    "无法判断是格式缺失、解析失败还是值被替换，未按数值删除或修改处理。"
                ),
                "before_state": before_state,
                "after_state": after_state,
                "matching": matching,
                "key_columns": list(key_columns),
            }
            indeterminate.append(record)
            event = _base_event(
                round_id=round_id,
                previous_round_id=previous_round_id,
                event_type="indeterminate",
                path=path,
            )
            event.update(base)
            event.update(
                {
                    "before": before_number,
                    "source": "matched_cell",
                    "category": "indeterminate",
                    "certainty": "indeterminate",
                    "basis": ["numeric_to_non_numeric"],
                    "note": "数值变为非数值文本；无法可靠分类，保留原文供核对。",
                    "reason": "numeric_to_non_numeric",
                }
            )
            events.append(event)
    return events, indeterminate


def numeric_modified_events(
    changes: Sequence[Mapping[str, Any]],
    *,
    round_id: str,
) -> list[dict[str, Any]]:
    """Convert existing numeric table changes into lifecycle events."""

    events: list[dict[str, Any]] = []
    for change in changes:
        if not isinstance(change, Mapping):
            continue
        event = _base_event(
            round_id=round_id,
            previous_round_id=str(change.get("previous_round_id") or ""),
            event_type="numeric_modified",
            path=str(change.get("path") or ""),
        )
        event.update(
            {
                "row_key": str(change.get("row_key") or ""),
                "field": str(change.get("field") or ""),
                "before": change.get("before"),
                "after": change.get("after"),
                "before_text": str(change.get("before_text") or ""),
                "after_text": str(change.get("after_text") or ""),
                "before_state": "numeric",
                "after_state": "numeric",
                "locator": str(change.get("locator") or ""),
                "before_locator": str(change.get("before_locator") or ""),
                "matching": str(change.get("matching") or ""),
                "key_columns": list(change.get("key_columns") or []),
                "source": "matched_cell",
                "category": "result",
                "certainty": (
                    "candidate_row_order"
                    if change.get("matching") == "row_order"
                    else "observed"
                ),
                "basis": ["same_row_key", "numeric_value_changed"],
                "note": "同一行同一字段的数值发生变化。",
            }
        )
        events.append(event)
    return events


def row_events(
    *,
    round_id: str,
    previous_round_id: str,
    path: str,
    header: Sequence[str],
    cells: Sequence[str],
    line: int,
    kind: str,
    row_key: str,
    matching: str,
    key_columns: Sequence[str],
    rows_before: int,
    rows_after: int,
) -> list[dict[str, Any]]:
    """Events for one added/deleted row, including numeric summary events."""

    if kind not in ("added", "deleted"):
        return []
    event_type = "row_added" if kind == "added" else "row_deleted"
    count, fields, samples = _sample_numeric_cells(header, [cells])
    event = _base_event(
        round_id=round_id,
        previous_round_id=previous_round_id,
        event_type=event_type,
        path=path,
    )
    event.update(
        {
            "row_key": row_key,
            "locator": f"row={line}",
            "matching": matching,
            "key_columns": list(key_columns),
            "rows_before": rows_before,
            "rows_after": rows_after,
            "columns": len(header),
            "numeric_value_count": count,
            "numeric_fields": fields,
            "sample_values": samples,
            "before_state": "absent" if kind == "added" else "present",
            "after_state": "present" if kind == "added" else "absent",
            "source": "row_added" if kind == "added" else "row_deleted",
            "certainty": "candidate_row_order" if matching == "row_order" else "observed",
            "basis": ["row_present_only_before" if kind == "deleted" else "row_present_only_after"],
            "note": (
                "该结果行仅在本轮出现；行内数值按新增记录。"
                if kind == "added"
                else "该结果行仅在上一轮出现；行内数值随行删除而不再存在。"
            ),
        }
    )
    events = [event]
    if count:
        summary = _base_event(
            round_id=round_id,
            previous_round_id=previous_round_id,
            event_type=("numeric_added" if kind == "added" else "numeric_removed"),
            path=path,
        )
        summary.update(
            {
                "row_key": row_key,
                "locator": f"row={line}",
                "matching": matching,
                "key_columns": list(key_columns),
                "before_state": "absent" if kind == "added" else "numeric",
                "after_state": "numeric" if kind == "added" else "absent",
                "source": "row_added" if kind == "added" else "row_deleted",
                "numeric_value_count": count,
                "numeric_fields": fields,
                "sample_values": samples,
                "category": "structure",
                "basis": [
                    "row_added_values" if kind == "added" else "row_deleted_values"
                ],
                "note": (
                    "新增结果行中的数值（按行汇总，非逐单元格事件）。"
                    if kind == "added"
                    else "随结果行删除而消失的数值（按行汇总，非逐单元格事件）。"
                ),
                "certainty": "candidate_row_order" if matching == "row_order" else "observed",
            }
        )
        events.append(summary)
    return events


def row_multiset_events(
    *,
    round_id: str,
    previous_round_id: str,
    path: str,
    header: Sequence[str],
    before_rows: Sequence[tuple[list[str], int]],
    after_rows: Sequence[tuple[list[str], int]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Row added/deleted events for an unkeyed table whose rows changed.

    Exact row multisets identify rows that disappear or appear, but they do not
    identify a changed row.  No numeric modification or numeric-to-empty claim is
    made for such rows; each row event is marked as multiset evidence.
    """

    before_counter = Counter(
        tuple(str(cell).strip() for cell in cells) for cells, _line in before_rows
    )
    after_counter = Counter(
        tuple(str(cell).strip() for cell in cells) for cells, _line in after_rows
    )
    removed = before_counter - after_counter
    added = after_counter - before_counter
    events: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []

    def pick_rows(
        rows: Sequence[tuple[list[str], int]], wanted: Counter[tuple[str, ...]]
    ) -> list[tuple[list[str], int]]:
        remaining = Counter(wanted)
        picked: list[tuple[list[str], int]] = []
        for cells, line in rows:
            key = tuple(str(cell).strip() for cell in cells)
            if remaining[key] > 0:
                picked.append((cells, line))
                remaining[key] -= 1
                if not +remaining:
                    break
        return picked

    for cells, line in pick_rows(before_rows, removed):
        events.extend(
            row_events(
                round_id=round_id,
                previous_round_id=previous_round_id,
                path=path,
                header=header,
                cells=cells,
                line=line,
                kind="deleted",
                row_key=f"row={line}",
                matching="content_multiset",
                key_columns=[],
                rows_before=len(before_rows),
                rows_after=len(after_rows),
            )
        )
    for cells, line in pick_rows(after_rows, added):
        events.extend(
            row_events(
                round_id=round_id,
                previous_round_id=previous_round_id,
                path=path,
                header=header,
                cells=cells,
                line=line,
                kind="added",
                row_key=f"row={line}",
                matching="content_multiset",
                key_columns=[],
                rows_before=len(before_rows),
                rows_after=len(after_rows),
            )
        )
    if removed or added:
        unresolved.append(
            {
                "round_id": str(round_id),
                "previous_round_id": str(previous_round_id or ""),
                "path": str(path),
                "status": "indeterminate",
                "reason": "no_stable_row_key",
                "detail": (
                    "表头一致但无唯一行键，且行数不同；只按内容多重集报告新增/删除行，"
                    "不把其余行按位置配对为数值修改。"
                ),
                "removed_rows": sum(removed.values()),
                "added_rows": sum(added.values()),
            }
        )
    return events, unresolved


def column_events(
    *,
    round_id: str,
    previous_round_id: str,
    path: str,
    header: Sequence[str],
    rows: Sequence[tuple[list[str], int]],
    kind: str,
    column_index: int,
    rows_before: int,
    rows_after: int,
    columns_before: int | None = None,
    columns_after: int | None = None,
) -> list[dict[str, Any]]:
    """Events for one added/deleted column, with numeric summary events."""

    if kind not in ("added", "deleted") or column_index < 0 or column_index >= len(header):
        return []
    name = str(header[column_index]).strip() or f"column_{column_index + 1}"
    values = [
        cells[column_index] if column_index < len(cells) else ""
        for cells, _line in rows
    ]
    count = sum(1 for value in values if finite_number(value) is not None)
    fields: list[str] = [name]
    samples: list[dict[str, Any]] = []
    for row_index, (cells, line) in enumerate(rows):
        if len(samples) >= MAX_EVENT_VALUE_SAMPLES:
            break
        cell = cells[column_index] if column_index < len(cells) else ""
        number = finite_number(cell)
        if number is not None:
            samples.append(
                {
                    "row_index": row_index + 1,
                    "field": name,
                    "value": number,
                    "value_text": str(cell).strip(),
                    "locator": f"row={line}",
                }
            )
    event_type = "column_added" if kind == "added" else "column_deleted"
    event = _base_event(
        round_id=round_id,
        previous_round_id=previous_round_id,
        event_type=event_type,
        path=path,
    )
    event.update(
        {
            "column": name,
            "field": name,
            "rows_before": rows_before,
            "rows_after": rows_after,
            "columns_before": (
                columns_before if columns_before is not None else len(header)
            ),
            "columns_after": (
                columns_after if columns_after is not None else len(header)
            ),
            "numeric_value_count": count,
            "numeric_fields": fields,
            "sample_values": samples,
            "before_state": "absent" if kind == "added" else "present",
            "after_state": "present" if kind == "added" else "absent",
            "source": "column_added" if kind == "added" else "column_deleted",
            "basis": [
                "column_present_only_before" if kind == "deleted" else "column_present_only_after"
            ],
            "note": (
                "该结果列仅在本轮出现；列内数值按新增记录。"
                if kind == "added"
                else "该结果列仅在上一轮出现；列内数值随列删除而不再存在。"
            ),
        }
    )
    events = [event]
    if count:
        summary = _base_event(
            round_id=round_id,
            previous_round_id=previous_round_id,
            event_type=("numeric_added" if kind == "added" else "numeric_removed"),
            path=path,
        )
        summary.update(
            {
                "column": name,
                "field": name,
                "before_state": "absent" if kind == "added" else "numeric",
                "after_state": "numeric" if kind == "added" else "absent",
                "source": "column_added" if kind == "added" else "column_deleted",
                "numeric_value_count": count,
                "numeric_fields": fields,
                "sample_values": samples,
                "category": "structure",
                "basis": [
                    "column_added_values" if kind == "added" else "column_deleted_values"
                ],
                "note": (
                    "新增结果列中的数值（按列汇总）。"
                    if kind == "added"
                    else "随结果列删除而消失的数值（按列汇总）。"
                ),
            }
        )
        events.append(summary)
    return events


def file_events(
    *,
    round_id: str,
    previous_round_id: str,
    path: str,
    kind: str,
    rows: int | None = None,
    columns: int | None = None,
    header: Sequence[str] | None = None,
    numeric_count: int | None = None,
    numeric_samples: Sequence[Mapping[str, Any]] | None = None,
    parsed: bool = True,
    error: str = "",
) -> list[dict[str, Any]]:
    """Events for an added/deleted table file."""

    if kind not in ("added", "deleted"):
        return []
    event_type = "file_added" if kind == "added" else "file_deleted"
    event = _base_event(
        round_id=round_id,
        previous_round_id=previous_round_id,
        event_type=event_type,
        path=path,
    )
    event.update(
        {
            "rows_before": rows if kind == "deleted" else 0,
            "rows_after": rows if kind == "added" else 0,
            "columns_before": columns if kind == "deleted" else 0,
            "columns_after": columns if kind == "added" else 0,
            "numeric_value_count": numeric_count,
            "numeric_fields": list(header or [])[:12],
            "sample_values": list(numeric_samples or [])[:MAX_EVENT_VALUE_SAMPLES],
            "before_state": "present" if kind == "deleted" else "absent",
            "after_state": "present" if kind == "added" else "absent",
            "source": "file_added" if kind == "added" else "file_deleted",
            "parsed": bool(parsed),
            "basis": [
                "file_present_only_before" if kind == "deleted" else "file_present_only_after"
            ],
            "note": (
                "结果表文件仅在本轮出现。"
                if kind == "added"
                else (
                    "结果表文件仅在上一轮出现且当前视图中不存在；按文件删除记录。"
                    if parsed
                    else "结果表文件仅在上一轮出现，但上一轮内容无法解析；按文件删除记录，"
                    "不推断其行或数值。"
                )
            ),
        }
    )
    if error:
        event["error"] = error
    events = [event]
    if parsed and numeric_count:
        summary = _base_event(
            round_id=round_id,
            previous_round_id=previous_round_id,
            event_type=("numeric_added" if kind == "added" else "numeric_removed"),
            path=path,
        )
        summary.update(
            {
                "before_state": "absent" if kind == "added" else "numeric",
                "after_state": "numeric" if kind == "added" else "absent",
                "source": "file_added" if kind == "added" else "file_deleted",
                "numeric_value_count": numeric_count,
                "numeric_fields": list(header or [])[:12],
                "sample_values": list(numeric_samples or [])[:MAX_EVENT_VALUE_SAMPLES],
                "rows_before": rows if kind == "deleted" else 0,
                "rows_after": rows if kind == "added" else 0,
                "category": "structure",
                "basis": [
                    "file_added_values" if kind == "added" else "file_deleted_values"
                ],
                "note": (
                    "新增结果文件中的数值（按文件汇总）。"
                    if kind == "added"
                    else "随结果文件删除而消失的数值（按文件汇总）。"
                ),
            }
        )
        events.append(summary)
    return events


def historical_restore_event(
    *,
    round_id: str,
    path: str,
    row_key: str,
    field: str,
    before: Any,
    after: Any,
    before_text: str,
    after_text: str,
    locator: str,
    before_locator: str,
    target_round_id: str,
    target_locator: str,
    matching: str,
    key_columns: Sequence[str],
    source: str = "historical_value",
) -> dict[str, Any]:
    event = _base_event(
        round_id=round_id,
        previous_round_id="",
        event_type="historical_result_restored",
        path=path,
    )
    event.update(
        {
            "row_key": row_key,
            "field": field,
            "before": before,
            "after": after,
            "before_text": before_text,
            "after_text": after_text,
            "before_state": "numeric",
            "after_state": "numeric",
            "locator": locator,
            "before_locator": before_locator,
            "target_round_id": target_round_id,
            "target_locator": target_locator,
            "matching": matching,
            "key_columns": list(key_columns),
            "source": source,
            "category": "result",
            "certainty": "candidate_row_order" if matching == "row_order" else "observed",
            "basis": ["same_path_row_field", "value_matches_earlier_round"],
            "note": (
                "本轮数值回到更早非相邻轮次出现过的值；按历史结果恢复候选记录，"
                "不代表研究结论或方案已回退（candidate）。"
            ),
        }
    )
    return event


def classify_problem(error: str) -> str:
    """Classify a table read/parse error as material unavailable or parse failure."""

    text = str(error or "").casefold()
    if any(
        marker in text
        for marker in (
            "cannot be read",
            "could not be read",
            "unreadable",
            "not available",
            "无法读取",
            "未读取",
            "超过",
            " cap",
            "cap;",
            "above the",
            "read budget",
            "文件无法读取",
            "解析上限",
        )
    ):
        return "material_unavailable"
    return "parse_error"


def _event_sort_key(event: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        EVENT_PRIORITY.get(str(event.get("type") or ""), 99),
        str(event.get("path") or ""),
        str(event.get("row_key") or ""),
        str(event.get("field") or ""),
        str(event.get("column") or ""),
        str(event.get("locator") or ""),
    )


def _event_counts(events: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for event in events:
        event_type = str(event.get("type") or "")
        if not event_type:
            continue
        counts[event_type] = counts.get(event_type, 0) + 1
    return counts


def summarize_round_lifecycle(
    round_id: str,
    *,
    status: str,
    events: Sequence[Mapping[str, Any]],
    tables: Sequence[Mapping[str, Any]] = (),
    unresolved: Sequence[Mapping[str, Any]] = (),
    notes: Sequence[str] = (),
    max_events: int = MAX_EVENTS_PER_ROUND,
) -> dict[str, Any]:
    """Build the per-round lifecycle object with counts and capped events."""

    all_events = [dict(event) for event in events if isinstance(event, Mapping)]
    sorted_events = sorted(all_events, key=_event_sort_key)
    kept = sorted_events[: max(0, int(max_events))]
    counts_total = _event_counts(all_events)
    counts_kept = _event_counts(kept)
    return {
        "version": LIFECYCLE_VERSION,
        "round_id": str(round_id),
        "status": str(status),
        "events": kept,
        "counts": counts_kept,
        "counts_total": counts_total,
        "events_omitted": len(all_events) - len(kept),
        "tables": [dict(table) for table in tables if isinstance(table, Mapping)],
        "unresolved": [dict(item) for item in unresolved if isinstance(item, Mapping)],
        "notes": [str(note) for note in notes if str(note).strip()][:MAX_LIFECYCLE_NOTES],
    }


def summarize_history_lifecycle(
    rounds: Sequence[Mapping[str, Any]],
    *,
    max_events: int = MAX_EVENTS_TOTAL,
) -> dict[str, Any]:
    """Aggregate per-round lifecycle objects into one top-level view."""

    all_events: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    counts_total: dict[str, int] = {}
    rounds_with_events: list[str] = []
    rounds_without_views: list[str] = []
    rounds_with_parse_errors: list[str] = []
    rounds_with_material_problems: list[str] = []
    rounds_with_indeterminate: list[str] = []
    rounds_with_incomplete_comparisons: list[str] = []
    tables_compared = 0
    for round_item in rounds:
        if not isinstance(round_item, Mapping):
            continue
        rid = str(round_item.get("id") or "")
        lifecycle = (
            round_item.get("result_lifecycle")
            if isinstance(round_item.get("result_lifecycle"), Mapping)
            else {}
        )
        if not lifecycle:
            continue
        for event in lifecycle.get("events") or []:
            if isinstance(event, Mapping):
                all_events.append(dict(event))
        for item in lifecycle.get("unresolved") or []:
            if isinstance(item, Mapping):
                unresolved.append({"round_id": rid, **dict(item)})
        for event_type, count in (lifecycle.get("counts_total") or {}).items():
            counts_total[str(event_type)] = counts_total.get(str(event_type), 0) + int(count or 0)
        if lifecycle.get("events") or lifecycle.get("counts_total"):
            rounds_with_events.append(rid)
        for table in lifecycle.get("tables") or []:
            if not isinstance(table, Mapping):
                continue
            if table.get("status") in ("compared", "reordered_compared"):
                tables_compared += 1
            if table.get("status") == "parse_error":
                rounds_with_parse_errors.append(rid)
            if table.get("status") == "material_unavailable":
                rounds_with_material_problems.append(rid)
            if table.get("status") == "comparison_incomplete" or table.get(
                "comparison_incomplete"
            ):
                rounds_with_incomplete_comparisons.append(rid)
        for item in lifecycle.get("unresolved") or []:
            if not isinstance(item, Mapping):
                continue
            if item.get("status") == "parse_error":
                rounds_with_parse_errors.append(rid)
            elif item.get("status") == "material_unavailable":
                rounds_with_material_problems.append(rid)
            elif item.get("status") == "indeterminate":
                rounds_with_indeterminate.append(rid)
            elif item.get("status") == "comparison_incomplete":
                rounds_with_incomplete_comparisons.append(rid)
        if lifecycle.get("status") in ("view_unavailable", "previous_view_unavailable"):
            rounds_without_views.append(rid)
        if any(
            str(event.get("category") or "") == "indeterminate"
            for event in lifecycle.get("events") or []
            if isinstance(event, Mapping)
        ) and rid not in rounds_with_indeterminate:
            rounds_with_indeterminate.append(rid)
    sorted_events = sorted(all_events, key=_event_sort_key)
    kept = sorted_events[: max(0, int(max_events))]
    return {
        "version": LIFECYCLE_VERSION,
        "events": kept,
        "counts": _event_counts(kept),
        "counts_total": counts_total,
        "events_omitted": len(all_events) - len(kept),
        "rounds_with_events": _dedupe(rounds_with_events),
        "rounds_without_views": _dedupe(rounds_without_views),
        "rounds_with_parse_errors": _dedupe(rounds_with_parse_errors),
        "rounds_with_material_problems": _dedupe(rounds_with_material_problems),
        "rounds_with_indeterminate": _dedupe(rounds_with_indeterminate),
        "rounds_with_incomplete_comparisons": _dedupe(
            rounds_with_incomplete_comparisons
        ),
        "tables_compared": tables_compared,
        "unresolved": unresolved[:MAX_EVENTS_TOTAL],
        "unresolved_omitted": max(0, len(unresolved) - MAX_EVENTS_TOTAL),
    }


def _dedupe(values: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result
