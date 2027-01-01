"""Markdown pipe-table extraction and adjacent-round numeric comparison.

This module is a pure text layer for the v0.0.17 research-history expansion:
it extracts GFM-style pipe tables from Markdown and compares the numeric cells
of two adjacent views of one Markdown file by column name.  It never reads
files, runs Git, executes code, or mutates its inputs.  Callers pass the full
text of the two versions and receive JSON-safe deterministic dictionaries.

Public API
----------
``MARKDOWN_TABLES_VERSION``
    Schema version string (``"0.1"``).
``extract_markdown_tables(text, *, max_tables=40, max_rows=500, max_columns=60)``
    Extract pipe tables.  Returns ``{"ok", "tables", "table_count",
    "truncated", "notes"}``.  Each table is ``{"index", "line", "header",
    "rows", "alignments", "column_count"}`` where ``index`` is 0-based in
    document order, ``line`` is the 1-based physical line of the header row,
    ``rows`` contains ``(cells, line)`` tuples with the 1-based physical line
    of each data row, and ``alignments`` uses ``"left"``, ``"right"``,
    ``"center"`` and ``"none"`` for the four delimiter-cell forms.
``compare_markdown_tables(previous_text, current_text, *, path,
previous_round_id, current_round_id, max_changes=200)``
    Compare numeric cells of tables paired by header column set.  Returns
    ``{"ok", "version", "tables_compared", "changes", "unresolved", "notes",
    "table_metadata"}``.

Extraction rules
----------------
A table is a header row followed by a delimiter row (``---``, ``:---``,
``---:`` or ``:---:`` cells) whose cell count matches the header.  Leading and
trailing pipes are optional, but the header row and the delimiter row must each
contain at least one unescaped ``|``.  ``\\|`` becomes a literal ``|`` inside a
cell and ``\\\\`` becomes a literal ``\\``; other backslashes are kept.  Cell
text is stripped of surrounding whitespace.  A header row, delimiter row and
body row are split on every unescaped pipe, including inside inline code spans
(GFM requires escaping pipes there too).

Tables inside fenced code blocks (backtick or tilde fences, up to three leading
spaces, three or more fence characters) are skipped.  A body continues until a
blank line, a fence, or another block-level line (blockquote, ATX heading, list
marker, thematic break, HTML block, or four-space/tab indented line); a line
without an unescaped pipe also ends the table.  Body rows whose cell count
differs from the header are skipped and noted; they do not end the table.  A
table whose header cells are all empty is ignored and noted.  A header-only
table with at least one non-empty header cell is kept with ``rows=[]``.
Line numbers count ``\\n``-separated physical lines from 1 and ignore a trailing
``\\r`` (CRLF input).  Container blocks (blockquotes, list items) and raw HTML
blocks are not tracked as containers, and a pipe inside unescaped inline code
is still treated as a delimiter.

Caps: ``max_tables`` bounds the number of extracted tables (later tables are
not parsed and ``truncated`` becomes true), ``max_rows`` bounds data rows per
table (later rows are omitted and noted), and ``max_columns`` skips a table
whose header has more columns than allowed (the whole table is omitted and
noted, never silently truncated).  ``table_count`` always equals
``len(tables)``.  A non-string ``text`` yields ``ok=False`` with no tables.
``notes`` is capped at ``MAX_NOTES`` entries; any overflow is summarized in the
final note and does not by itself set ``truncated``.

Comparison rules
----------------
Tables are paired by the set of their (stripped) header names, independent of
column order; repeated header sets pair by order of appearance.  A table's
column names must be unique, and both sides of a pair must have the same name
set, before numeric cells are compared.  Columns are aligned by name, so
reordered columns do not shift values.  A single unnamed header cell is
allowed: it is aligned like any other column and reported under the fallback
field name ``column_<n>`` (its 1-based position in the current header); two or
more unnamed columns are not unique.  Unpaired tables (including tables whose
column set changed), duplicate column names, multiple unnamed columns, and
tables that cannot be row-aligned are recorded in ``unresolved`` and ``notes``
and never compared.

Rows are matched by the first-column label when it is unique and non-empty on
both sides; the first column of the previous table and the first column of the
current table are both considered, preferring more matched labels and then
non-numeric labels, so a label column moved by a column reorder is still used.
If no such key exists, equal row counts fall back to positional ``row_order``
matching with ``certainty="candidate"``; otherwise the pair is skipped and
recorded as unresolved.  Rows present on only one side are not numeric
modifications, so they are counted in ``table_metadata`` and noted, not
reported as changes.  If a usable key yields zero matched rows while both
tables have data, the pair is recorded as unresolved (``no_matched_row_key``)
rather than guessed positionally.

``field`` is the current column name (or ``column_<n>`` for an unnamed
column).  ``row_key`` is ``"<key column>=<label>"`` for key matching (bounded to 120
characters with a short digest suffix) and ``"row=<after row line>"`` for
row-order matching.  ``certainty`` is ``"observed"`` for key matching and
``"candidate"`` for row order; ``basis`` tokens are ``"same_row_key"`` or
``"same_row_order"``, plus ``"numeric_value_changed"`` and, when columns were
reordered, ``"columns_aligned_by_name"``.  ``tables_compared`` counts paired
tables whose headers were usable and examined, including pairs whose row
alignment is reported as unresolved.

Only numeric modifications are reported: both cells must parse as finite
numbers (plain integers/floats, scientific notation, or comma thousands such
as ``1,234.5``), and ``abs(after - before) > 1e-9`` is required.  Non-numeric
or empty cells on either side are ignored; numeric additions/removals are not
reported by this module.  Each change carries ``path``, ``previous_round_id``,
``row_key``, ``field``, ``before``, ``after``, ``before_text``, ``after_text``,
``locator`` (``line=<after row line>``), ``before_locator``
(``line=<before row line>``), ``matching`` (``"key"`` or ``"row_order"``),
``key_columns``, ``source`` (``"markdown_table"``), ``table_index``,
``header``, ``certainty``, ``basis`` and ``note``.  Per the module contract,
change records carry ``previous_round_id`` but not ``current_round_id``;
``table_metadata`` and ``unresolved`` entries carry both round ids for the
caller's event mapping.  ``changes`` is capped by ``max_changes`` and the
omitted count is noted.  ``notes`` is capped at ``MAX_NOTES`` entries.

``unresolved`` entries carry ``path``, both round ids, ``status``, ``reason``,
``detail``, ``side`` (``"previous"``, ``"current"`` or ``"both"``), table
indices and physical lines, and the header lists.  ``table_metadata`` has one
entry per current table plus previous-only tables, with status ``compared``,
``unresolved``, ``added`` or ``removed``, matching mode, key columns, row
counts, unmatched-row counts, change counts and a short note.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

MARKDOWN_TABLES_VERSION = "0.1"

MAX_TABLES = 40
MAX_ROWS = 500
MAX_COLUMNS = 60
MAX_CHANGES = 200
MAX_NOTES = 80
NUMERIC_TOLERANCE = 1e-9
ROW_KEY_LIMIT = 120

__all__ = [
    "MAX_CHANGES",
    "MAX_COLUMNS",
    "MAX_NOTES",
    "MAX_ROWS",
    "MAX_TABLES",
    "MARKDOWN_TABLES_VERSION",
    "NUMERIC_TOLERANCE",
    "compare_markdown_tables",
    "extract_markdown_tables",
]

_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_DELIMITER_CELL_RE = re.compile(r"^:?-+:?$")
_HEADING_RE = re.compile(r"^#{1,6}(?:[ \t]|$)")
_LIST_MARKER_RE = re.compile(r"^(?:[-+*]|\d{1,9}[.)])(?:[ \t]|$)")
_THEMATIC_BREAK_RE = re.compile(
    r"^(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$"
)
_NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_THOUSANDS_RE = re.compile(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?")


# ---------------------------------------------------------------------------
# Small text helpers


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def _cap(value: Any, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(0, value)


def _format_header(header: Sequence[str], limit: int = 8) -> str:
    names = [f"「{name}」" for name in header[:limit]]
    shown = "、".join(names) if names else "（无）"
    if len(header) > limit:
        shown += f" 等共 {len(header)} 列"
    return shown


def _format_row_key(field_name: str, value: str, limit: int = ROW_KEY_LIMIT) -> str:
    text = f"{field_name}={value}"
    if limit <= 0 or len(text) <= limit:
        return text
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    suffix = f"… [{digest}]"
    if len(suffix) >= limit:
        return suffix[:limit]
    return text[: limit - len(suffix)] + suffix


def _parse_number(value: Any) -> float | None:
    """Return a finite float for a numeric cell, else ``None``."""

    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if "," in text:
        if not _THOUSANDS_RE.fullmatch(text):
            return None
        text = text.replace(",", "")
    if not _NUMBER_RE.fullmatch(text):
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


class _Notes:
    """Bounded note collector with an explicit omitted-count summary."""

    __slots__ = ("items", "omitted", "_limit")

    def __init__(self, limit: int = MAX_NOTES) -> None:
        self.items: list[str] = []
        self.omitted = 0
        self._limit = max(0, int(limit))

    def add(self, message: str) -> None:
        text = str(message)
        if not text:
            return
        if len(self.items) < self._limit:
            self.items.append(text)
        else:
            self.omitted += 1

    def finish(self) -> list[str]:
        items = list(self.items)
        if self.omitted:
            items.append(f"另有 {self.omitted} 条说明因说明条数上限（{self._limit}）未列出。")
        return items


# ---------------------------------------------------------------------------
# Markdown line primitives


def _physical_lines(text: str) -> list[str]:
    lines = text.split("\n")
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def _fence_open(line: str) -> tuple[str, int] | None:
    match = _FENCE_OPEN_RE.match(line)
    if match is None:
        return None
    fence = match.group(1)
    info = match.group(2)
    if fence[0] == "`" and "`" in info:
        return None
    return fence[0], len(fence)


def _fence_closes(line: str, char: str, length: int) -> bool:
    match = _FENCE_CLOSE_RE.match(line)
    if match is None:
        return False
    fence = match.group(1)
    return fence[0] == char and len(fence) >= length


def _is_block_start(line: str) -> bool:
    """True for blank lines and lines that end a GFM table body."""

    if line.strip() == "":
        return True
    if line.startswith("\t"):
        return True
    stripped = line.lstrip(" ")
    if len(line) - len(stripped) >= 4:
        return True
    if stripped.startswith(">"):
        return True
    if _HEADING_RE.match(stripped):
        return True
    if _LIST_MARKER_RE.match(stripped):
        return True
    if _THEMATIC_BREAK_RE.match(stripped.rstrip()):
        return True
    if stripped.startswith("<"):
        return True
    return False


def _ends_with_unescaped_pipe(text: str) -> bool:
    if not text.endswith("|"):
        return False
    backslashes = 0
    index = len(text) - 2
    while index >= 0 and text[index] == "\\":
        backslashes += 1
        index -= 1
    return backslashes % 2 == 0


def _split_row(line: str) -> tuple[list[str], bool]:
    """Split a Markdown row into stripped cells and a has-delimiter flag.

    ``\\|`` is a literal pipe and ``\\\\`` is a literal backslash; a leading
    or trailing unescaped pipe marks the optional outer borders and is removed.
    """

    text = line.strip()
    if not text:
        return [], False
    starts_pipe = text.startswith("|")
    ends_pipe = _ends_with_unescaped_pipe(text)
    cells: list[str] = []
    buffer: list[str] = []
    has_pipe = False
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\\" and index + 1 < length:
            following = text[index + 1]
            if following == "|":
                buffer.append("|")
                index += 2
                continue
            if following == "\\":
                buffer.append("\\")
                index += 2
                continue
            buffer.append(char)
            index += 1
            continue
        if char == "|":
            has_pipe = True
            cells.append("".join(buffer).strip())
            buffer = []
            index += 1
            continue
        buffer.append(char)
        index += 1
    cells.append("".join(buffer).strip())
    if starts_pipe and cells:
        cells = cells[1:]
    if ends_pipe and cells:
        cells = cells[:-1]
    return cells, has_pipe


def _parse_delimiter(line: str) -> tuple[list[str], list[str]] | None:
    if _is_block_start(line):
        return None
    cells, has_pipe = _split_row(line)
    if not has_pipe or not cells:
        return None
    for cell in cells:
        if not _DELIMITER_CELL_RE.match(cell):
            return None
    alignments: list[str] = []
    for cell in cells:
        left = cell.startswith(":")
        right = cell.endswith(":")
        if left and right:
            alignments.append("center")
        elif left:
            alignments.append("left")
        elif right:
            alignments.append("right")
        else:
            alignments.append("none")
    return cells, alignments


def _looks_like_delimiter(line: str) -> bool:
    if _is_block_start(line):
        return False
    stripped = line.strip()
    if "-" not in stripped or "|" not in stripped:
        return False
    return all(char in "-:=| \t" for char in stripped)


# ---------------------------------------------------------------------------
# Table extraction


def _skip_table_body(lines: Sequence[str], start: int) -> int:
    """Return the index of the first line after a table body starting at ``start``."""

    index = start
    while index < len(lines):
        raw = lines[index]
        if _fence_open(raw) is not None or _is_block_start(raw):
            break
        _, has_pipe = _split_row(raw)
        if not has_pipe:
            break
        index += 1
    return index


def _read_table_header(
    lines: Sequence[str], header_index: int, notes: _Notes
) -> tuple[dict[str, Any] | None, int]:
    """Validate a header+delimiter pair and return shape metadata.

    Returns ``({"header", "alignments", "body_start"}, body_start)`` or
    ``(None, next_line_index)``.  Ignored empty-header tables consume their
    body so that body rows are not re-read as a new table.
    """

    header_line = header_index + 1
    header_raw = lines[header_index]
    if _is_block_start(header_raw):
        return None, header_index + 1
    header_cells, has_pipe = _split_row(header_raw)
    if not has_pipe:
        return None, header_index + 1
    if header_index + 1 >= len(lines):
        return None, header_index + 1
    delimiter_raw = lines[header_index + 1]
    delimiter = _parse_delimiter(delimiter_raw)
    if delimiter is None:
        if _looks_like_delimiter(delimiter_raw):
            notes.add(f"第 {header_line} 行的表头后分隔行无效，已忽略。")
        return None, header_index + 1
    delimiter_cells, alignments = delimiter
    if len(delimiter_cells) != len(header_cells):
        notes.add(
            f"第 {header_line} 行的表头有 {len(header_cells)} 列，"
            f"但分隔行有 {len(delimiter_cells)} 列；已忽略。"
        )
        return None, header_index + 1
    if not header_cells or all(cell == "" for cell in header_cells):
        notes.add(f"第 {header_line} 行的表格表头为空，已忽略。")
        return None, _skip_table_body(lines, header_index + 2)
    return (
        {"header": header_cells, "alignments": alignments, "body_start": header_index + 2},
        header_index + 2,
    )


def _read_table_rows(
    lines: Sequence[str],
    start: int,
    *,
    header_line: int,
    column_count: int,
    max_rows: int,
    notes: _Notes,
) -> tuple[list[tuple[list[str], int]], int, bool]:
    rows: list[tuple[list[str], int]] = []
    omitted = 0
    index = start
    while index < len(lines):
        raw = lines[index]
        if _fence_open(raw) is not None or _is_block_start(raw):
            break
        cells, has_pipe = _split_row(raw)
        if not has_pipe:
            break
        if len(cells) != column_count:
            notes.add(
                f"表头第 {header_line} 行的表格：第 {index + 1} 行有 {len(cells)} 列，"
                f"应为 {column_count} 列；已跳过该行。"
            )
            index += 1
            continue
        if len(rows) >= max_rows:
            omitted += 1
            index += 1
            continue
        rows.append((cells, index + 1))
        index += 1
    truncated = omitted > 0
    if truncated:
        notes.add(
            f"表头第 {header_line} 行的表格超过 max_rows={max_rows}，"
            f"省略后续 {omitted} 行。"
        )
    return rows, index, truncated


def extract_markdown_tables(
    text: str,
    *,
    max_tables: int = MAX_TABLES,
    max_rows: int = MAX_ROWS,
    max_columns: int = MAX_COLUMNS,
) -> dict[str, Any]:
    """Extract GFM pipe tables from ``text``.

    See the module docstring for the accepted syntax, line-number semantics and
    caps.  The result is deterministic and JSON-safe (``rows`` entries are
    ``(cells, line)`` tuples, which JSON encodes as two-element arrays).
    """

    table_cap = _cap(max_tables, MAX_TABLES)
    row_cap = _cap(max_rows, MAX_ROWS)
    column_cap = _cap(max_columns, MAX_COLUMNS)
    notes = _Notes(MAX_NOTES)
    if not isinstance(text, str):
        notes.add("输入不是字符串（text 必须为 str），未解析任何表格。")
        return {
            "ok": False,
            "tables": [],
            "table_count": 0,
            "truncated": False,
            "notes": notes.finish(),
        }

    lines = _physical_lines(text)
    tables: list[dict[str, Any]] = []
    truncated = False
    fence: tuple[str, int] | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        if fence is not None:
            if _fence_closes(line, fence[0], fence[1]):
                fence = None
            index += 1
            continue
        opened = _fence_open(line)
        if opened is not None:
            fence = opened
            index += 1
            continue
        if _is_block_start(line) or "|" not in line:
            index += 1
            continue
        shape, next_index = _read_table_header(lines, index, notes)
        if shape is None:
            index = max(next_index, index + 1)
            continue
        header_line = index + 1
        header_cells = shape["header"]
        if len(tables) >= table_cap:
            truncated = True
            notes.add(f"表格数量达到 max_tables={table_cap} 上限，后续表格未解析。")
            break
        if len(header_cells) > column_cap:
            truncated = True
            notes.add(
                f"第 {header_line} 行的表格有 {len(header_cells)} 列，"
                f"超过 max_columns={column_cap}；整表已跳过。"
            )
            index = _skip_table_body(lines, shape["body_start"])
            continue
        rows, end_index, rows_truncated = _read_table_rows(
            lines,
            shape["body_start"],
            header_line=header_line,
            column_count=len(header_cells),
            max_rows=row_cap,
            notes=notes,
        )
        if rows_truncated:
            truncated = True
        tables.append(
            {
                "index": len(tables),
                "line": header_line,
                "header": header_cells,
                "rows": rows,
                "alignments": shape["alignments"],
                "column_count": len(header_cells),
            }
        )
        index = max(end_index, index + 1)

    return {
        "ok": True,
        "tables": tables,
        "table_count": len(tables),
        "truncated": truncated,
        "notes": notes.finish(),
    }


# ---------------------------------------------------------------------------
# Table pairing and numeric comparison


def _header_problem(header: Sequence[str]) -> tuple[str, str] | None:
    names = [str(name) for name in header]
    empty_columns = [index + 1 for index, name in enumerate(names) if name == ""]
    counts: dict[str, int] = {}
    duplicates: list[str] = []
    for name in names:
        if name == "":
            continue
        counts[name] = counts.get(name, 0) + 1
        if counts[name] == 2:
            duplicates.append(name)
    if duplicates:
        duplicate_text = "、".join(f"「{name}」" for name in duplicates)
        detail = f"表头存在重复列名：{duplicate_text}；列名需唯一才能比较，未比较该表。"
        if len(empty_columns) > 1:
            columns = "、".join(str(column) for column in empty_columns)
            detail += f"此外第 {columns} 列表头为空。"
        return "duplicate_column_names", detail
    if len(empty_columns) > 1:
        columns = "、".join(str(column) for column in empty_columns)
        detail = f"表头第 {columns} 列同时为空；空列名需唯一才能按列名对齐，未比较该表。"
        return "empty_column_name", detail
    return None


def _field_names(header: Sequence[str]) -> list[str]:
    """Effective field names: ``column_<n>`` for a single unnamed column."""

    used = {str(name) for name in header if str(name)}
    names: list[str] = []
    for index, name in enumerate(header):
        text = str(name)
        if text:
            names.append(text)
            continue
        fallback = f"column_{index + 1}"
        while fallback in used:
            fallback += "_"
        used.add(fallback)
        names.append(fallback)
    return names


def _keys_qualify(keys: Sequence[str]) -> bool:
    if any(not key for key in keys):
        return False
    return len(set(keys)) == len(keys)


def _unresolved_item(
    *,
    path: str,
    previous_round_id: str,
    current_round_id: str,
    status: str,
    reason: str,
    detail: str,
    side: str,
    previous_table: Mapping[str, Any] | None = None,
    current_table: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "path": path,
        "previous_round_id": previous_round_id,
        "current_round_id": current_round_id,
        "status": status,
        "reason": reason,
        "detail": detail,
        "side": side,
        "table_index": int(current_table["index"]) if current_table is not None else None,
        "previous_table_index": (
            int(previous_table["index"]) if previous_table is not None else None
        ),
        "line": int(current_table["line"]) if current_table is not None else None,
        "previous_line": int(previous_table["line"]) if previous_table is not None else None,
        "header": (
            [str(name) for name in current_table["header"]]
            if current_table is not None
            else []
        ),
        "previous_header": (
            [str(name) for name in previous_table["header"]]
            if previous_table is not None
            else []
        ),
    }


def _table_metadata(
    *,
    path: str,
    previous_round_id: str,
    current_round_id: str,
    previous_table: Mapping[str, Any] | None,
    current_table: Mapping[str, Any] | None,
    status: str,
    reason: str = "",
    matching: str = "",
    key_columns: Sequence[str] = (),
    certainty: str = "",
    matched_rows: int = 0,
    rows_unmatched_before: int = 0,
    rows_unmatched_after: int = 0,
    column_order_changed: bool = False,
    change_count: int = 0,
    changes_omitted: int = 0,
    note: str = "",
) -> dict[str, Any]:
    previous_header = (
        [str(name) for name in previous_table["header"]]
        if previous_table is not None
        else []
    )
    current_header = (
        [str(name) for name in current_table["header"]]
        if current_table is not None
        else []
    )
    return {
        "path": path,
        "previous_round_id": previous_round_id,
        "current_round_id": current_round_id,
        "table_index": int(current_table["index"]) if current_table is not None else None,
        "previous_table_index": (
            int(previous_table["index"]) if previous_table is not None else None
        ),
        "line": int(current_table["line"]) if current_table is not None else None,
        "previous_line": int(previous_table["line"]) if previous_table is not None else None,
        "header": current_header,
        "previous_header": previous_header,
        "columns_before": len(previous_header),
        "columns_after": len(current_header),
        "rows_before": len(previous_table["rows"]) if previous_table is not None else 0,
        "rows_after": len(current_table["rows"]) if current_table is not None else 0,
        "status": status,
        "reason": reason,
        "matching": matching,
        "key_columns": list(key_columns),
        "certainty": certainty,
        "matched_rows": int(matched_rows),
        "rows_unmatched_before": int(rows_unmatched_before),
        "rows_unmatched_after": int(rows_unmatched_after),
        "column_order_changed": bool(column_order_changed),
        "changes": int(change_count),
        "changes_omitted": int(changes_omitted),
        "note": note,
    }


def _compare_table_pair(
    *,
    previous_table: Mapping[str, Any],
    current_table: Mapping[str, Any],
    path: str,
    previous_round_id: str,
    emit: Callable[[dict[str, Any]], bool],
    notes: _Notes,
) -> dict[str, Any]:
    """Compare one pair of column-aligned tables and emit numeric changes."""

    previous_header = [str(name) for name in previous_table["header"]]
    current_header = [str(name) for name in current_table["header"]]
    current_names = _field_names(current_header)
    previous_rows = list(previous_table["rows"])
    current_rows = list(current_table["rows"])
    previous_column = {name: index for index, name in enumerate(previous_header)}
    current_line = int(current_table["line"])
    column_order_changed = previous_header != current_header
    alignment_basis = ["columns_aligned_by_name"] if column_order_changed else []
    emitted = 0
    omitted = 0

    if column_order_changed:
        notes.add(
            f"本轮表格（表头第 {current_line} 行）列顺序与上一轮不同，已按列名对齐后比较。"
        )
    reorder_note = "列顺序与上一轮不同，已按列名对齐后比较。" if column_order_changed else ""

    def result(**overrides: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "status": "compared",
            "reason": "",
            "detail": "",
            "matching": "",
            "certainty": "observed",
            "key_columns": [],
            "matched_rows": 0,
            "rows_unmatched_before": 0,
            "rows_unmatched_after": 0,
            "column_order_changed": column_order_changed,
            "changes": emitted,
            "changes_omitted": omitted,
            "note": "",
        }
        payload.update(overrides)
        return payload

    def emit_change(
        *,
        row_key: str,
        field: str,
        before_number: float,
        after_number: float,
        before_text: str,
        after_text: str,
        before_line: int,
        after_line: int,
        matching: str,
        key_columns: Sequence[str],
        basis: Sequence[str],
        note: str,
    ) -> None:
        nonlocal emitted, omitted
        change = {
            "path": path,
            "previous_round_id": previous_round_id,
            "row_key": row_key,
            "field": field,
            "before": before_number,
            "after": after_number,
            "before_text": before_text,
            "after_text": after_text,
            "locator": f"line={after_line}",
            "before_locator": f"line={before_line}",
            "matching": matching,
            "key_columns": list(key_columns),
            "source": "markdown_table",
            "table_index": int(current_table["index"]),
            "header": list(current_header),
            "certainty": "candidate" if matching == "row_order" else "observed",
            "basis": list(basis),
            "note": note,
        }
        if emit(change):
            emitted += 1
        else:
            omitted += 1

    def scan_pair(
        previous_cells: Sequence[str],
        previous_line: int,
        current_cells: Sequence[str],
        current_line_number: int,
        *,
        row_key: str,
        matching: str,
        key_columns: Sequence[str],
        basis: Sequence[str],
        note: str,
    ) -> None:
        for column_index, raw_field in enumerate(current_header):
            before_raw = previous_cells[previous_column[raw_field]]
            after_raw = current_cells[column_index]
            before_number = _parse_number(before_raw)
            after_number = _parse_number(after_raw)
            if before_number is None or after_number is None:
                continue
            if abs(after_number - before_number) <= NUMERIC_TOLERANCE:
                continue
            emit_change(
                row_key=row_key,
                field=current_names[column_index],
                before_number=before_number,
                after_number=after_number,
                before_text=str(before_raw),
                after_text=str(after_raw),
                before_line=previous_line,
                after_line=current_line_number,
                matching=matching,
                key_columns=key_columns,
                basis=basis,
                note=note,
            )

    if not previous_rows and not current_rows:
        zero_note = "两侧均无数据行，无数值可比较。"
        return result(
            matching="empty",
            certainty="observed",
            note=(reorder_note + zero_note) if reorder_note else zero_note,
        )

    candidates: list[str] = []
    for name in (previous_header[0], current_header[0]):
        if name not in candidates:
            candidates.append(name)

    best: dict[str, Any] | None = None
    for order, name in enumerate(candidates):
        previous_column_index = previous_header.index(name)
        current_column_index = current_header.index(name)
        previous_keys = [cells[previous_column_index] for cells, _ in previous_rows]
        current_keys = [cells[current_column_index] for cells, _ in current_rows]
        if not _keys_qualify(previous_keys) or not _keys_qualify(current_keys):
            continue
        previous_map = {
            value: (cells, line)
            for value, (cells, line) in zip(previous_keys, previous_rows)
        }
        current_map = {
            value: (cells, line)
            for value, (cells, line) in zip(current_keys, current_rows)
        }
        matched = sum(1 for value in current_map if value in previous_map)
        all_numeric = (
            bool(previous_keys or current_keys)
            and all(_parse_number(value) is not None for value in previous_keys)
            and all(_parse_number(value) is not None for value in current_keys)
        )
        score = (matched, 0 if all_numeric else 1, -order)
        if best is None or score > best["score"]:
            best = {
                "name": name,
                "display": current_names[current_column_index],
                "score": score,
                "current_keys": current_keys,
                "previous_map": previous_map,
            }

    if best is not None:
        key_name = str(best["display"])
        previous_map = best["previous_map"]
        current_keys = best["current_keys"]
        key_columns = [key_name]
        key_basis = ["same_row_key", "numeric_value_changed", *alignment_basis]
        key_note = f"按行键「{key_name}」匹配的同一行、同一字段的数值发生变化。"
        matched_rows = 0
        for key_value, (current_cells, current_line_number) in zip(
            current_keys, current_rows
        ):
            if key_value not in previous_map:
                continue
            previous_cells, previous_line = previous_map[key_value]
            matched_rows += 1
            scan_pair(
                previous_cells,
                previous_line,
                current_cells,
                current_line_number,
                row_key=_format_row_key(key_name, key_value),
                matching="key",
                key_columns=key_columns,
                basis=key_basis,
                note=key_note,
            )
        unmatched_before = len(previous_rows) - matched_rows
        unmatched_after = len(current_rows) - matched_rows
        status = "compared"
        reason = ""
        detail = ""
        if matched_rows == 0 and previous_rows and current_rows:
            status = "unresolved"
            reason = "no_matched_row_key"
            detail = (
                f"本轮表格（表头第 {current_line} 行）按行键「{key_name}」匹配到 0 行"
                f"（上一轮 {len(previous_rows)} 行，本轮 {len(current_rows)} 行）；"
                "行标签可能已改变，未报告数值变化。"
            )
            notes.add(detail)
        elif unmatched_before or unmatched_after:
            notes.add(
                f"本轮表格（表头第 {current_line} 行）按行键「{key_name}」匹配到 "
                f"{matched_rows} 行；上一轮 {unmatched_before} 行、本轮 {unmatched_after} 行"
                "未参与数值比较（行新增/删除不在本模块数值变化范围内）。"
            )
        if status == "unresolved":
            meta_note = detail
        elif unmatched_before or unmatched_after:
            meta_note = (
                reorder_note + "按行键匹配；存在未匹配行，未参与数值比较。"
            )
        else:
            meta_note = reorder_note
        return result(
            status=status,
            reason=reason,
            detail=detail,
            matching="key",
            certainty="observed",
            key_columns=key_columns,
            matched_rows=matched_rows,
            rows_unmatched_before=unmatched_before,
            rows_unmatched_after=unmatched_after,
            note=meta_note,
        )

    if len(previous_rows) == len(current_rows):
        matched_rows = len(previous_rows)
        row_basis = ["same_row_order", "numeric_value_changed", *alignment_basis]
        notes.add(
            f"本轮表格（表头第 {current_line} 行）第一列（上一轮「{previous_header[0]}」、"
            f"本轮「{current_header[0]}」）不满足唯一非空键条件，但两表行数相同"
            f"（{matched_rows} 行），已按行序匹配；行顺序变化时可能错配（candidate）。"
        )
        for (previous_cells, previous_line), (current_cells, current_line_number) in zip(
            previous_rows, current_rows
        ):
            scan_pair(
                previous_cells,
                previous_line,
                current_cells,
                current_line_number,
                row_key=f"row={current_line_number}",
                matching="row_order",
                key_columns=[],
                basis=row_basis,
                note=(
                    "按行序（candidate）匹配的同一行、同一字段的数值发生变化；"
                    "行顺序变化时可能错配，需核对原文。"
                ),
            )
        return result(
            matching="row_order",
            certainty="candidate",
            key_columns=[],
            matched_rows=matched_rows,
            note=reorder_note + "第一列不满足唯一非空键条件，行数相同，按行序（candidate）匹配。",
        )

    detail = (
        f"本轮表格（表头第 {current_line} 行）第一列（上一轮「{previous_header[0]}」、"
        f"本轮「{current_header[0]}」）存在重复或空键，且两表行数不同"
        f"（上一轮 {len(previous_rows)} 行，本轮 {len(current_rows)} 行）；"
        "未按行序做数值比较。"
    )
    notes.add(detail)
    return result(
        status="unresolved",
        reason="no_row_key",
        detail=detail,
        matching="",
        certainty="",
        key_columns=[],
        matched_rows=0,
        rows_unmatched_before=len(previous_rows),
        rows_unmatched_after=len(current_rows),
        note=detail,
    )


def compare_markdown_tables(
    previous_text: str,
    current_text: str,
    *,
    path: str,
    previous_round_id: str,
    current_round_id: str,
    max_changes: int = MAX_CHANGES,
) -> dict[str, Any]:
    """Compare numeric cells of Markdown tables between two adjacent views.

    Tables are paired by header column set, columns are aligned by name, rows
    use the first-column label as key when usable and otherwise fall back to
    ``row_order`` only when both tables have the same number of rows.  Only
    numeric modifications with a difference greater than ``1e-9`` are emitted.
    See the module docstring for the exact pairing, key and output contracts.
    """

    path_text = _text(path)
    previous_round = _text(previous_round_id)
    current_round = _text(current_round_id)
    change_cap = _cap(max_changes, MAX_CHANGES)

    previous_result = extract_markdown_tables(previous_text)
    current_result = extract_markdown_tables(current_text)
    notes = _Notes(MAX_NOTES)
    for item in previous_result["notes"]:
        notes.add(f"上一轮解析：{item}")
    for item in current_result["notes"]:
        notes.add(f"本轮解析：{item}")

    changes: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    table_metadata: list[dict[str, Any]] = []
    tables_compared = 0
    omitted_changes = 0

    def emit(change: dict[str, Any]) -> bool:
        nonlocal omitted_changes
        if len(changes) >= change_cap:
            omitted_changes += 1
            return False
        changes.append(change)
        return True

    if not previous_result["ok"] or not current_result["ok"]:
        bad_sides: list[str] = []
        if not previous_result["ok"]:
            bad_sides.append("上一轮")
        if not current_result["ok"]:
            bad_sides.append("本轮")
        if len(bad_sides) == 2:
            side = "both"
        elif not previous_result["ok"]:
            side = "previous"
        else:
            side = "current"
        detail = "、".join(bad_sides) + "文本不是字符串，无法解析 Markdown 表格，未做比较。"
        notes.add(detail)
        unresolved.append(
            _unresolved_item(
                path=path_text,
                previous_round_id=previous_round,
                current_round_id=current_round,
                status="comparison_incomplete",
                reason="input_not_text",
                detail=detail,
                side=side,
            )
        )
        return {
            "ok": False,
            "version": MARKDOWN_TABLES_VERSION,
            "tables_compared": 0,
            "changes": [],
            "unresolved": unresolved,
            "notes": notes.finish(),
            "table_metadata": [],
        }

    previous_tables = previous_result["tables"]
    current_tables = current_result["tables"]

    previous_groups: dict[tuple[str, ...], list[int]] = {}
    for index, table in enumerate(previous_tables):
        if _header_problem(table["header"]) is None:
            previous_groups.setdefault(tuple(sorted(table["header"])), []).append(index)

    group_ranks: dict[tuple[str, ...], int] = {}
    used_previous: set[int] = set()

    for current_table in current_tables:
        current_line = int(current_table["line"])
        problem = _header_problem(current_table["header"])
        if problem is not None:
            reason, detail = problem
            unresolved.append(
                _unresolved_item(
                    path=path_text,
                    previous_round_id=previous_round,
                    current_round_id=current_round,
                    status="comparison_incomplete",
                    reason=reason,
                    detail=detail,
                    side="current",
                    current_table=current_table,
                )
            )
            table_metadata.append(
                _table_metadata(
                    path=path_text,
                    previous_round_id=previous_round,
                    current_round_id=current_round,
                    previous_table=None,
                    current_table=current_table,
                    status="unresolved",
                    reason=reason,
                    note=detail,
                )
            )
            notes.add(f"本轮表格（表头第 {current_line} 行）无法比较：{detail}")
            continue

        group_key = tuple(sorted(current_table["header"]))
        rank = group_ranks.get(group_key, 0)
        group_ranks[group_key] = rank + 1
        previous_indices = previous_groups.get(group_key, [])
        if rank >= len(previous_indices):
            detail = (
                f"本轮表格（表头第 {current_line} 行，列："
                f"{_format_header(current_table['header'])}）"
                "在上一轮没有列集合一致的对应表，未做数值比较。"
            )
            unresolved.append(
                _unresolved_item(
                    path=path_text,
                    previous_round_id=previous_round,
                    current_round_id=current_round,
                    status="table_added",
                    reason="table_added",
                    detail=detail,
                    side="current",
                    current_table=current_table,
                )
            )
            table_metadata.append(
                _table_metadata(
                    path=path_text,
                    previous_round_id=previous_round,
                    current_round_id=current_round,
                    previous_table=None,
                    current_table=current_table,
                    status="added",
                    reason="table_added",
                    note=detail,
                )
            )
            notes.add(detail)
            continue

        previous_index = previous_indices[rank]
        previous_table = previous_tables[previous_index]
        used_previous.add(previous_index)
        tables_compared += 1
        pair = _compare_table_pair(
            previous_table=previous_table,
            current_table=current_table,
            path=path_text,
            previous_round_id=previous_round,
            emit=emit,
            notes=notes,
        )
        if pair["status"] == "unresolved":
            unresolved.append(
                _unresolved_item(
                    path=path_text,
                    previous_round_id=previous_round,
                    current_round_id=current_round,
                    status="comparison_incomplete",
                    reason=str(pair["reason"]),
                    detail=str(pair["detail"]),
                    side="both",
                    previous_table=previous_table,
                    current_table=current_table,
                )
            )
        table_metadata.append(
            _table_metadata(
                path=path_text,
                previous_round_id=previous_round,
                current_round_id=current_round,
                previous_table=previous_table,
                current_table=current_table,
                status=str(pair["status"]),
                reason=str(pair["reason"]),
                matching=str(pair["matching"]),
                key_columns=list(pair["key_columns"]),
                certainty=str(pair["certainty"]),
                matched_rows=int(pair["matched_rows"]),
                rows_unmatched_before=int(pair["rows_unmatched_before"]),
                rows_unmatched_after=int(pair["rows_unmatched_after"]),
                column_order_changed=bool(pair["column_order_changed"]),
                change_count=int(pair["changes"]),
                changes_omitted=int(pair["changes_omitted"]),
                note=str(pair["note"]),
            )
        )

    for previous_index, previous_table in enumerate(previous_tables):
        if previous_index in used_previous:
            continue
        previous_line = int(previous_table["line"])
        problem = _header_problem(previous_table["header"])
        if problem is not None:
            reason, detail = problem
            detail = f"上一轮表格无法比较：{detail}"
            unresolved.append(
                _unresolved_item(
                    path=path_text,
                    previous_round_id=previous_round,
                    current_round_id=current_round,
                    status="comparison_incomplete",
                    reason=reason,
                    detail=detail,
                    side="previous",
                    previous_table=previous_table,
                )
            )
            table_metadata.append(
                _table_metadata(
                    path=path_text,
                    previous_round_id=previous_round,
                    current_round_id=current_round,
                    previous_table=previous_table,
                    current_table=None,
                    status="unresolved",
                    reason=reason,
                    note=detail,
                )
            )
            notes.add(f"上一轮表格（表头第 {previous_line} 行）无法比较：{detail}")
            continue
        detail = (
            f"上一轮表格（表头第 {previous_line} 行，列："
            f"{_format_header(previous_table['header'])}）"
            "在本轮没有列集合一致的对应表，未做数值比较。"
        )
        unresolved.append(
            _unresolved_item(
                path=path_text,
                previous_round_id=previous_round,
                current_round_id=current_round,
                status="table_removed",
                reason="table_removed",
                detail=detail,
                side="previous",
                previous_table=previous_table,
            )
        )
        table_metadata.append(
            _table_metadata(
                path=path_text,
                previous_round_id=previous_round,
                current_round_id=current_round,
                previous_table=previous_table,
                current_table=None,
                status="removed",
                reason="table_removed",
                note=detail,
            )
        )
        notes.add(detail)

    if omitted_changes:
        notes.add(
            f"数值变化超过 max_changes={change_cap} 上限，另有 {omitted_changes} 条未列出。"
        )

    return {
        "ok": True,
        "version": MARKDOWN_TABLES_VERSION,
        "tables_compared": tables_compared,
        "changes": changes,
        "unresolved": unresolved,
        "notes": notes.finish(),
        "table_metadata": table_metadata,
    }
