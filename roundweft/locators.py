"""Mechanical (L2) locator verification for Roundweft evidence references.

This module checks whether the location named by an ``evidence_refs`` locator
actually exists in the cited file.  It is deliberately *not* a semantic check:
``verified`` means the field, value, row, line, cell, or text exists, not that
the cited material supports the audit judgment (that remains L3/L4).

Status meanings
---------------
``verified``
    Every clause was mechanically located.  For CSV/TSV this includes the
    intersection of all row-selecting clauses.
``partial``
    At least one clause was verified, but another clause was coarse
    (``whole_file``) or unsupported (``unparsed``).
``whole_file``
    The locator addresses the whole file or table (``whole file``, ``all``,
    ``all rows``); no specific location was checked.  This is coarse, not a
    precise verification.
``unparsed``
    No clause resolved: the locator is unsupported for this file type.
``failed``
    The locator parsed, but the referenced field, value, row, line, or cell
    does not exist (or the file is missing, unreadable, or unsafe).

CSV/TSV semantics
-----------------
Rows are 1-based record numbers with the header on row 1.  Clauses separated
by ``;`` are ANDed.  ``field=value`` selects data rows whose cell equals the
value; ``field=a/b`` accepts any slash-separated alternative (the literal
``a/b`` is accepted too); ``field=prefix1..4`` expands an inclusive numeric
range.  ``columns=a,b`` checks header names.  ``row=N``/``rows=N-M`` select
record numbers.  Text locators on a table use ``text=...`` or ``contains=...``;
bare text such as ``compatible`` is reported as ``unparsed``.

Text/code semantics
-------------------
``line=N``, ``lines=N-M``, and plain ``N``/``N-M`` check 1-based physical
lines.  Any other clause is treated as a case-sensitive literal text search
(for example the demo's ``Round 01``), and its matching lines are reported.

XLSX semantics
--------------
``whole file``, ``sheet=Name``, ``cell=A1`` / ``cell=Sheet!A1`` (the cell must
be non-empty), and ``range=A1:B2`` / ``range=Sheet!A1:B2`` (the range must lie
within the used extent and contain at least one non-empty cell) are supported.
Cell and range values are not evaluated: only existence is checked, and a
range may include empty cells.  When a locator names a single worksheet with
``sheet=Name``, bare ``cell``/``range`` clauses are checked against that
worksheet (an embedded ``Sheet!A1`` reference always wins); several distinct
named worksheets make bare references ambiguous and ``unparsed``.  Without a
``sheet`` clause, bare references use the first worksheet.  Other XLSX locator
forms are ``unparsed``.

Public API
----------
``verify_reference(reference, project_root)`` checks one ``{"path", "locator"}``
reference and ``verify_references(references, project_root)`` checks a sequence.
They return JSON-safe dicts with ``path`` (root-relative), ``locator``,
``kind``, ``status``, ``reason``, ``clauses`` (each with ``text``, ``kind``,
``status``, ``detail``, and optional ``matched``), and ``matched`` (always
``rows``, ``lines``, ``columns``, ``cells``, ``sheets``, ``ranges`` lists).
``summarize_locators(results)`` aggregates status counts and ``all_verified``.
"""

from __future__ import annotations

from . import xlsx_table

import csv
import io
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

VERIFIED = "verified"
PARTIAL = "partial"
WHOLE_FILE = "whole_file"
UNPARSED = "unparsed"
FAILED = "failed"
LOCATOR_STATUSES = (VERIFIED, PARTIAL, WHOLE_FILE, UNPARSED, FAILED)

__all__ = [
    "FAILED",
    "LOCATOR_STATUSES",
    "PARTIAL",
    "UNPARSED",
    "VERIFIED",
    "WHOLE_FILE",
    "summarize_locators",
    "verify_reference",
    "verify_references",
]

# Public result lists are capped so a locator such as ``lines 1-1000000``
# cannot make the manifest enormous.  Clause details still report counts.
_MATCH_LIMIT = 500
_VALUE_RANGE_LIMIT = 1000

_WHOLE_RE = re.compile(r"^(?:whole|entire)[ _-]?(?:file|table)$", re.I)
_ALL_RE = re.compile(
    r"^all(?:\s+(?:the\s+)?(?:data\s+)?(?:rows|columns))?$", re.I
)
_COLUMNS_RE = re.compile(r"^(?:columns?|cols?)\s*(?:=|:)?\s*(.+)$", re.I | re.S)
_ROWS_RE = re.compile(r"^rows?\s*(?:=|:)?\s*(.+)$", re.I | re.S)
_LINES_RE = re.compile(r"^lines?\s*(?:=|:)?\s*(.+)$", re.I | re.S)
_CELLS_RE = re.compile(r"^cells?\s*(?:=|:)?\s*(.+)$", re.I | re.S)
_SHEET_RE = re.compile(r"^sheets?\s*(?:=|:)?\s*(.+)$", re.I | re.S)
_RANGE_RE = re.compile(r"^ranges?\s*(?:=|:)?\s*(.+)$", re.I | re.S)
_TEXT_RE = re.compile(r"^(?:text|contains?|search)\s*(?:=|:)\s*(.+)$", re.I | re.S)
_FIELD_RE = re.compile(r"^([^=]+?)=(.*)$", re.S)
_SPAN_RE = re.compile(r"^(\d+)(?:\s*(?:-|–|—|\.\.|to)\s*(\d+))?$", re.I)
_VALUE_RANGE_RE = re.compile(r"(.*?)(\d+)\.\.(\d+)(.*)", re.S)
_CELL_ADDR_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d+)$")
_CELL_WITH_SHEET_RE = re.compile(r"^(?:(.+)!)?(\$?[A-Za-z]{1,3}\$?\d+)$")
_RANGE_WITH_SHEET_RE = re.compile(
    r"^(?:(.+)!)?(\$?[A-Za-z]{1,3}\$?\d+)(?:\s*:\s*(\$?[A-Za-z]{1,3}\$?\d+))?$"
)

_XLSX_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_XLSX_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"

_TEXT_UNSUPPORTED = {
    "columns": "column locators are only supported for CSV/TSV files",
    "cell": "cell locators are only supported for CSV/TSV and XLSX files",
    "sheet": "sheet locators are only supported for XLSX files",
    "range": "range locators are only supported for XLSX files",
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def verify_reference(
    reference: Mapping[str, Any], project_root: str | Path
) -> dict[str, Any]:
    """Verify one ``{"path", "locator"}`` reference against ``project_root``."""
    return _verify(reference, project_root, {})


def verify_references(
    references: Iterable[Mapping[str, Any]], project_root: str | Path
) -> list[dict[str, Any]]:
    """Verify references in order, sharing a file-content cache per call."""
    cache: dict[str, _View] = {}
    return [_verify(reference, project_root, cache) for reference in references]


def summarize_locators(results: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Return status counts and ``all_verified`` for locator results."""
    counts = {status: 0 for status in LOCATOR_STATUSES}
    total = 0
    for result in results:
        total += 1
        status = result.get("status")
        if status in counts:
            counts[status] += 1
    return {
        "total": total,
        "verified": counts[VERIFIED],
        "partial": counts[PARTIAL],
        "whole_file": counts[WHOLE_FILE],
        "unparsed": counts[UNPARSED],
        "failed": counts[FAILED],
        "all_verified": total == counts[VERIFIED],
    }


# ---------------------------------------------------------------------------
# File access
# ---------------------------------------------------------------------------


@dataclass
class _View:
    kind: str
    text: str | None = None
    lines: list[str] | None = None
    rows: list[list[str]] | None = None
    workbook: _Workbook | None = None
    error: str | None = None


@dataclass
class _Sheet:
    name: str
    cells: dict[tuple[int, int], str]
    max_row: int = 0
    max_col: int = 0


@dataclass
class _Workbook:
    sheets: tuple[_Sheet, ...]

    def first_sheet(self) -> _Sheet | None:
        return self.sheets[0] if self.sheets else None

    def find_sheet(self, name: str) -> _Sheet | None:
        for sheet in self.sheets:
            if sheet.name == name:
                return sheet
        folded = name.casefold()
        for sheet in self.sheets:
            if sheet.name.casefold() == folded:
                return sheet
        return None


def _file_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix in {".tsv", ".tab"}:
        return "tsv"
    if suffix in {".xlsx", ".xlsm"}:
        return "xlsx"
    if suffix == ".xls":
        return "xls"
    try:
        with path.open("rb") as stream:
            sample = stream.read(8192)
    except OSError:
        return "text"
    return "binary" if b"\x00" in sample else "text"


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _load_view(path: Path, kind: str) -> _View:
    try:
        if kind in ("csv", "tsv"):
            text = _read_text(path)
            rows = list(
                csv.reader(
                    io.StringIO(text),
                    delimiter="\t" if kind == "tsv" else ",",
                )
            )
            return _View(kind=kind, text=text, lines=text.splitlines(), rows=rows)
        if kind == "text":
            text = _read_text(path)
            return _View(kind=kind, text=text, lines=text.splitlines())
        if kind == "xlsx":
            return _View(kind=kind, workbook=_read_xlsx(path))
    except (
        OSError,
        csv.Error,
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        ET.ParseError,
        KeyError,
        ValueError,
        IndexError,
        AttributeError,
    ):
        detail = (
            "could not read workbook as XLSX"
            if kind == "xlsx"
            else "could not read file contents"
        )
        return _View(kind=kind, error=detail)
    return _View(kind=kind)


def _read_xlsx(path: Path) -> _Workbook:
    if path.stat().st_size > xlsx_table.MAX_XLSX_BYTES:
        raise ValueError("XLSX file exceeds the size limit")
    with zipfile.ZipFile(path) as archive:
        members = xlsx_table._inspect_archive(archive)
        shared: list[str] = []
        if "xl/sharedStrings.xml" in members:
            shared_root = xlsx_table._read_xml_part(archive, members, "xl/sharedStrings.xml", "evidence")
            for item in shared_root.findall(f"{_XLSX_NS}si"):
                shared.append(
                    "".join(node.text or "" for node in item.iter(f"{_XLSX_NS}t"))
                )
        relationships: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in members:
            rels_root = xlsx_table._read_xml_part(archive, members, "xl/_rels/workbook.xml.rels", "evidence")
            for rel in rels_root.findall(f"{_PKG_REL_NS}Relationship"):
                rel_id = rel.attrib.get("Id")
                target = rel.attrib.get("Target")
                if rel_id and target:
                    relationships[rel_id] = target
        workbook_root = xlsx_table._read_xml_part(archive, members, "xl/workbook.xml", "evidence")
        sheets: list[_Sheet] = []
        seen_parts: set[str] = set()
        for sheet_node in workbook_root.findall(
            f"{_XLSX_NS}sheets/{_XLSX_NS}sheet"
        ):
            name = sheet_node.attrib.get("name", "")
            rel_id = sheet_node.attrib.get(f"{_XLSX_REL_NS}id", "")
            target = relationships.get(rel_id, "")
            if not target:
                sheets.append(_Sheet(name=name, cells={}))
                continue
            if target.startswith("/"):
                member = target.lstrip("/")
            else:
                member = posixpath.normpath(posixpath.join("xl", target))
            if member not in members:
                sheets.append(_Sheet(name=name, cells={}))
                continue
            if member in seen_parts:
                raise ValueError("Duplicate worksheet reference")
            seen_parts.add(member)
            root = xlsx_table._read_xml_part(archive, members, member, "evidence")
            cells: dict[tuple[int, int], str] = {}
            for cell_node in root.iter(f"{_XLSX_NS}c"):
                coordinate = _parse_cell_ref(cell_node.attrib.get("r", ""))
                if coordinate is None:
                    continue
                value = _xlsx_cell_text(cell_node, shared)
                if value:
                    cells[coordinate] = value
            max_row = max((row for row, _ in cells), default=0)
            max_col = max((col for _, col in cells), default=0)
            sheets.append(
                _Sheet(name=name, cells=cells, max_row=max_row, max_col=max_col)
            )
        return _Workbook(tuple(sheets))


def _xlsx_cell_text(cell_node: ET.Element, shared: list[str]) -> str:
    cell_type = cell_node.attrib.get("t")
    if cell_type == "inlineStr":
        inline = cell_node.find(f"{_XLSX_NS}is")
        if inline is None:
            return ""
        return "".join(node.text or "" for node in inline.iter(f"{_XLSX_NS}t"))
    value_node = cell_node.find(f"{_XLSX_NS}v")
    if value_node is None or value_node.text is None:
        return ""
    raw = value_node.text
    if cell_type == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError):
            return ""
    return raw


# ---------------------------------------------------------------------------
# Cell reference helpers
# ---------------------------------------------------------------------------


def _column_index(letters: str) -> int:
    value = 0
    for char in letters.upper():
        value = value * 26 + (ord(char) - ord("A") + 1)
    return value


def _column_letters(index: int) -> str:
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def _parse_cell_ref(ref: str) -> tuple[int, int] | None:
    match = _CELL_ADDR_RE.match(ref)
    if match is None:
        return None
    return int(match.group(2)), _column_index(match.group(1))


def _format_cell(row: int, column: int) -> str:
    return f"{_column_letters(column)}{row}"


def _format_range(
    start_row: int, start_col: int, end_row: int, end_col: int
) -> str:
    start = _format_cell(start_row, start_col)
    end = _format_cell(end_row, end_col)
    return start if start == end else f"{start}:{end}"


# ---------------------------------------------------------------------------
# Clause parsing
# ---------------------------------------------------------------------------


def _parsed(locator: str) -> list[tuple[str, str, Any]]:
    parts = [part.strip() for part in locator.split(";") if part.strip()]
    return [(part, *_parse_clause(part)) for part in parts]


def _parse_clause(text: str) -> tuple[str, Any]:
    stripped = text.strip()
    if _WHOLE_RE.match(stripped):
        return "whole", None
    if _ALL_RE.match(stripped):
        return "all_rows", None
    match = _COLUMNS_RE.match(stripped)
    if match:
        names = _split_columns(match.group(1))
        if names:
            return "columns", names
    match = _TEXT_RE.match(stripped)
    if match:
        needle = match.group(1).strip()
        if needle:
            return "text", needle
    match = _ROWS_RE.match(stripped)
    if match:
        span = _parse_span(match.group(1))
        if span is not None:
            return "rows", span
    match = _LINES_RE.match(stripped)
    if match:
        span = _parse_span(match.group(1))
        if span is not None:
            return "lines", span
    match = _CELLS_RE.match(stripped)
    if match:
        payload = _strip_quotes(match.group(1).strip())
        if ":" in payload and _RANGE_WITH_SHEET_RE.match(payload) is not None:
            return "range", payload
        cells = [
            _strip_quotes(part.strip())
            for part in payload.split(",")
            if part.strip()
        ]
        if cells and all(_CELL_WITH_SHEET_RE.match(cell) for cell in cells):
            return "cell", cells
    match = _SHEET_RE.match(stripped)
    if match:
        name = _strip_quotes(match.group(1).strip())
        if name:
            return "sheet", name
    match = _RANGE_RE.match(stripped)
    if match:
        payload = _strip_quotes(match.group(1).strip())
        if _RANGE_WITH_SHEET_RE.match(payload) is not None:
            return "range", payload
    span = _parse_span(stripped)
    if span is not None:
        return "lines", span
    match = _FIELD_RE.match(stripped)
    if match:
        key = match.group(1).strip()
        if key:
            return "field", (key, match.group(2).strip())
    return "raw", stripped


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1].strip()
    return value


def _split_columns(payload: str) -> list[str]:
    if "," in payload:
        items = payload.split(",")
    else:
        items = re.findall(r'"[^"]*"|\'[^\']*\'|\S+', payload)
    names: list[str] = []
    for item in items:
        name = _strip_quotes(item)
        if name:
            names.append(name)
    return names


def _parse_span(value: str) -> tuple[int, int] | None:
    match = _SPAN_RE.match(value.strip())
    if match is None:
        return None
    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) is not None else start
    return start, end


def _expand_value_token(token: str) -> list[str] | None:
    match = _VALUE_RANGE_RE.fullmatch(token)
    if match is None:
        return [token]
    prefix, start_text, end_text, suffix = match.groups()
    start, end = int(start_text), int(end_text)
    if start > end or end - start + 1 > _VALUE_RANGE_LIMIT:
        return None
    width = len(start_text) if start_text.startswith("0") else 0
    if width:
        return [
            f"{prefix}{value:0{width}d}{suffix}" for value in range(start, end + 1)
        ]
    return [f"{prefix}{value}{suffix}" for value in range(start, end + 1)]


def _expand_values(raw: str) -> tuple[list[str], str | None]:
    raw = raw.strip()
    if not raw:
        return [], "empty value"
    values: list[str] = []
    seen: set[str] = set()

    def add(value: str) -> None:
        if value not in seen:
            seen.add(value)
            values.append(value)

    add(raw)
    for part in raw.split("/"):
        part = part.strip()
        if not part:
            continue
        expanded = _expand_value_token(part)
        if expanded is None:
            return [], f"value range '{part}' is invalid or too large"
        for value in expanded:
            add(value)
    return values, None


# ---------------------------------------------------------------------------
# Result helpers
# ---------------------------------------------------------------------------


def _empty_matched() -> dict[str, list[Any]]:
    return {
        "rows": [],
        "lines": [],
        "columns": [],
        "cells": [],
        "sheets": [],
        "ranges": [],
    }


def _clause(
    text: str,
    kind: str,
    status: str,
    detail: str,
    matched: dict[str, list[Any]] | None = None,
) -> dict[str, Any]:
    clause: dict[str, Any] = {
        "text": text,
        "kind": kind,
        "status": status,
        "detail": detail,
    }
    if matched:
        cleaned = {key: list(values) for key, values in matched.items() if values}
        if cleaned:
            clause["matched"] = cleaned
    return clause


def _whole_clause(text: str, kind: str) -> dict[str, Any]:
    if kind == "all_rows":
        return _clause(
            text,
            "all_rows",
            WHOLE_FILE,
            "addresses all rows; no specific row, line, or cell was selected",
        )
    return _clause(
        text,
        "whole_file",
        WHOLE_FILE,
        "addresses the whole file; no specific row, line, or cell was selected",
    )


def _aggregate(clauses: list[dict[str, Any]]) -> str:
    if not clauses:
        return UNPARSED
    statuses = [clause["status"] for clause in clauses]
    if FAILED in statuses:
        return FAILED
    if all(status == VERIFIED for status in statuses):
        return VERIFIED
    verified = any(status == VERIFIED for status in statuses)
    if UNPARSED in statuses:
        return PARTIAL if verified else UNPARSED
    if WHOLE_FILE in statuses:
        return PARTIAL if verified else WHOLE_FILE
    return PARTIAL if verified else UNPARSED


def _clause_count(count: int) -> str:
    return f"{count} clause" if count == 1 else f"{count} clauses"


def _join_numbers(values: list[int], limit: int = 8) -> str:
    shown = ", ".join(str(value) for value in values[:limit])
    if len(values) > limit:
        shown += f", ... (+{len(values) - limit} more)"
    return shown


def _matched_phrase(matched: dict[str, list[Any]]) -> str:
    pieces: list[str] = []
    if matched["rows"]:
        pieces.append("matched rows: " + _join_numbers(matched["rows"]))
    if matched["lines"]:
        pieces.append("matched lines: " + _join_numbers(matched["lines"]))
    if matched["columns"]:
        pieces.append("columns: " + ", ".join(matched["columns"]))
    if matched["cells"]:
        pieces.append("cells: " + ", ".join(matched["cells"]))
    if matched["ranges"]:
        pieces.append("ranges: " + ", ".join(matched["ranges"]))
    if matched["sheets"]:
        pieces.append("sheets: " + ", ".join(matched["sheets"]))
    return "; ".join(pieces)


def _reason(
    status: str,
    clauses: list[dict[str, Any]],
    matched: dict[str, list[Any]],
) -> str:
    if status == VERIFIED:
        phrase = "all " + _clause_count(len(clauses)) + " verified"
        evidence = _matched_phrase(matched)
        return f"{phrase}; {evidence}" if evidence else phrase
    if status == FAILED:
        details = [
            clause["detail"] for clause in clauses if clause["status"] == FAILED
        ]
        return "locator did not resolve: " + "; ".join(details)
    if status == PARTIAL:
        verified_count = sum(
            1 for clause in clauses if clause["status"] == VERIFIED
        )
        unresolved = [
            clause["text"]
            for clause in clauses
            if clause["status"] != VERIFIED
        ]
        return (
            f"partial: {verified_count} of {len(clauses)} clauses verified; "
            f"not verified: {', '.join(unresolved)}"
        )
    if status == WHOLE_FILE:
        return (
            "whole-file locator: addresses the whole file or table, "
            "not a precise location"
        )
    details = [
        clause["detail"] for clause in clauses if clause["status"] == UNPARSED
    ] or [clause["detail"] for clause in clauses]
    if details:
        return "unsupported or unparsed locator: " + "; ".join(details)
    return "unsupported or unparsed locator"


def _finish(
    path: str,
    locator: str,
    kind: str,
    clauses: list[dict[str, Any]],
    matched: dict[str, list[Any]],
) -> dict[str, Any]:
    truncated = False
    for clause in clauses:
        clause_matched = clause.get("matched")
        if not clause_matched:
            continue
        for key, values in clause_matched.items():
            if len(values) > _MATCH_LIMIT:
                clause_matched[key] = values[:_MATCH_LIMIT]
                truncated = True
    for key, values in matched.items():
        if len(values) > _MATCH_LIMIT:
            matched[key] = values[:_MATCH_LIMIT]
            truncated = True
    status = _aggregate(clauses)
    result: dict[str, Any] = {
        "path": path,
        "locator": locator,
        "kind": kind,
        "status": status,
        "reason": _reason(status, clauses, matched),
        "clauses": clauses,
        "matched": matched,
    }
    if truncated:
        result["matched_truncated"] = True
    return result


def _file_failure(
    path: str, locator: str, kind: str, detail: str
) -> dict[str, Any]:
    clause = _clause(locator, "file", FAILED, detail)
    return _finish(path, locator, kind, [clause], _empty_matched())


def _append_unique(target: list[Any], values: Iterable[Any]) -> None:
    for value in values:
        if value not in target:
            target.append(value)


def _short_list(values: Iterable[str], limit: int = 12) -> str:
    items = list(values)
    shown = ", ".join(items[:limit])
    if len(items) > limit:
        shown += f", ... (+{len(items) - limit} more)"
    return shown


def _matched_value_phrase(raw_value: str) -> str:
    if "/" in raw_value:
        alternatives = [part.strip() for part in raw_value.split("/") if part.strip()]
        if len(alternatives) > 1:
            return " or ".join(f"'{value}'" for value in alternatives)
    return f"'{raw_value}'"


def _count_phrase(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


def _span_clause(
    text: str,
    clause_kind: str,
    start: int,
    end: int,
    total: int,
    noun: str,
    matched_key: str,
) -> tuple[dict[str, Any], set[int]]:
    heading = noun.capitalize()
    if start < 1:
        return (
            _clause(text, clause_kind, FAILED, f"{heading} numbers start at 1"),
            set(),
        )
    if start > end:
        return (
            _clause(
                text,
                clause_kind,
                FAILED,
                f"{heading} range {start}-{end} is reversed",
            ),
            set(),
        )
    if end > total:
        return (
            _clause(
                text,
                clause_kind,
                FAILED,
                f"{heading} {end} is out of range "
                f"(file has {_count_phrase(total, noun)})",
            ),
            set(),
        )
    span = list(range(start, end + 1))
    if start == end:
        detail = f"{heading} {start} exists (file has {_count_phrase(total, noun)})"
    else:
        detail = (
            f"{heading}s {start}-{end} exist "
            f"(file has {_count_phrase(total, noun)})"
        )
    return (
        _clause(text, clause_kind, VERIFIED, detail, {matched_key: span}),
        set(span),
    )


def _text_search_clause(
    text: str,
    needle: str,
    full_text: str,
    lines: list[str],
) -> dict[str, Any]:
    if needle not in full_text:
        return _clause(text, "text", FAILED, f"text {needle!r} not found")
    hits = [
        index + 1 for index, line in enumerate(lines) if needle in line
    ]
    if hits:
        detail = f"text {needle!r} found on line(s) {_join_numbers(hits)}"
    else:
        detail = f"text {needle!r} found across multiple lines"
    return _clause(text, "text", VERIFIED, detail, {"lines": hits})


# ---------------------------------------------------------------------------
# CSV / TSV
# ---------------------------------------------------------------------------


def _verify_table(locator: str, view: _View, path: str) -> dict[str, Any]:
    rows = view.rows or []
    header = [cell.strip() for cell in rows[0]] if rows else []
    total = len(rows)
    header_indices: dict[str, list[int]] = {}
    for index, name in enumerate(header):
        header_indices.setdefault(name, []).append(index)

    clauses: list[dict[str, Any]] = []
    matched = _empty_matched()
    selection_sets: list[set[int]] = []
    selection_texts: list[str] = []
    found_columns: list[str] = []
    found_cells: list[str] = []
    found_lines: set[int] = set()

    for raw, kind, payload in _parsed(locator):
        if kind in ("whole", "all_rows"):
            clauses.append(_whole_clause(raw, kind))
        elif kind == "columns":
            missing = [name for name in payload if name not in header_indices]
            found = [name for name in payload if name in header_indices]
            _append_unique(found_columns, found)
            if missing:
                clauses.append(
                    _clause(
                        raw,
                        "columns",
                        FAILED,
                        f"missing column(s): {', '.join(missing)}; "
                        f"available columns: {_short_list(header) or '(none)'}",
                        {"columns": found},
                    )
                )
            else:
                clauses.append(
                    _clause(
                        raw,
                        "columns",
                        VERIFIED,
                        f"column(s) {', '.join(found)} exist in the header",
                        {"columns": found},
                    )
                )
        elif kind in ("rows", "lines"):
            start, end = payload
            noun = "row" if kind == "rows" else "line"
            clause, span = _span_clause(
                raw, noun, start, end, total, noun, "rows"
            )
            clauses.append(clause)
            selection_sets.append(span)
            selection_texts.append(raw)
        elif kind == "field":
            key, raw_value = payload
            indices = header_indices.get(key)
            if indices is None:
                selection_sets.append(set())
                selection_texts.append(raw)
                clauses.append(
                    _clause(
                        raw,
                        "field",
                        FAILED,
                        f"column '{key}' not found; available columns: "
                        f"{_short_list(header) or '(none)'}",
                    )
                )
                continue
            values, error = _expand_values(raw_value)
            if error is not None:
                selection_sets.append(set())
                selection_texts.append(raw)
                clauses.append(
                    _clause(
                        raw, "field", FAILED, f"column '{key}': {error}"
                    )
                )
                continue
            value_set = set(values)
            matched_rows: list[int] = []
            for row_index in range(1, total):
                row = rows[row_index]
                if any(
                    column_index < len(row)
                    and row[column_index].strip() in value_set
                    for column_index in indices
                ):
                    matched_rows.append(row_index + 1)
            selection_sets.append(set(matched_rows))
            selection_texts.append(raw)
            value_phrase = _matched_value_phrase(raw_value)
            if matched_rows:
                clauses.append(
                    _clause(
                        raw,
                        "field",
                        VERIFIED,
                        f"column '{key}' matches {value_phrase} in "
                        f"{_count_phrase(len(matched_rows), 'row')}",
                        {"rows": matched_rows},
                    )
                )
            else:
                clauses.append(
                    _clause(
                        raw,
                        "field",
                        FAILED,
                        f"column '{key}' exists but no data row matches "
                        f"{value_phrase}",
                    )
                )
        elif kind == "cell":
            clause, cell_rows, cells = _table_cells(
                raw, payload, rows, total, len(header)
            )
            clauses.append(clause)
            if cell_rows is not None:
                selection_sets.append(cell_rows)
                selection_texts.append(raw)
            _append_unique(found_cells, cells)
        elif kind == "text":
            clause = _text_search_clause(
                raw, payload, view.text or "", view.lines or []
            )
            clauses.append(clause)
            if clause["status"] == VERIFIED:
                found_lines.update(clause.get("matched", {}).get("lines", []))
        elif kind == "raw":
            clauses.append(
                _clause(
                    raw,
                    "text",
                    UNPARSED,
                    "unstructured locator on a table; use field=value, "
                    "columns, row, line, cell, or text=...",
                )
            )
        else:
            detail = {
                "sheet": "sheet locators are only supported for XLSX files",
                "range": "range locators are only supported for XLSX files",
            }.get(kind, f"unsupported clause type '{kind}'")
            clauses.append(_clause(raw, kind, UNPARSED, detail))

    if selection_sets:
        intersection = set.intersection(*selection_sets)
        row_clauses = [
            clause
            for clause in clauses
            if clause["kind"] in ("field", "row", "line", "cell")
        ]
        if (
            not intersection
            and row_clauses
            and all(clause["status"] == VERIFIED for clause in row_clauses)
        ):
            clauses.append(
                _clause(
                    " AND ".join(selection_texts),
                    "intersection",
                    FAILED,
                    "no data row matches all row-selecting clauses",
                )
            )
        matched["rows"] = sorted(intersection)
    matched["columns"] = found_columns
    matched["cells"] = found_cells
    matched["lines"] = sorted(found_lines)
    return _finish(path, locator, view.kind, clauses, matched)


def _table_cells(
    text: str,
    items: list[str],
    rows: list[list[str]],
    total: int,
    header_count: int,
) -> tuple[dict[str, Any], set[int] | None, list[str]]:
    found_cells: list[str] = []
    found_rows: set[int] = set()
    problems: list[str] = []
    for item in items:
        match = _CELL_WITH_SHEET_RE.match(item)
        if match is None:
            problems.append(f"invalid cell reference '{item}'")
            continue
        if match.group(1) is not None:
            problems.append(
                f"{item}: sheet-qualified cells are only supported for XLSX"
            )
            continue
        coordinate = _parse_cell_ref(match.group(2))
        if coordinate is None:
            problems.append(f"invalid cell reference '{item}'")
            continue
        row_index, column_index = coordinate
        address = _format_cell(row_index, column_index)
        if row_index < 1 or column_index < 1:
            problems.append(f"cell {address} is outside the table")
            continue
        if row_index > total:
            problems.append(
                f"cell {address} is outside the table "
                f"({_count_phrase(total, 'row')})"
            )
            continue
        row = rows[row_index - 1]
        if (
            column_index > header_count
            or column_index > len(row)
            or not row[column_index - 1].strip()
        ):
            problems.append(f"cell {address} is empty or outside the table")
            continue
        _append_unique(found_cells, [address])
        found_rows.add(row_index)
    if problems:
        return (
            _clause(
                text,
                "cell",
                FAILED,
                "; ".join(problems),
                {"cells": found_cells, "rows": sorted(found_rows)},
            ),
            found_rows,
            found_cells,
        )
    if not found_cells:
        return (
            _clause(text, "cell", FAILED, "no cell reference was given"),
            None,
            [],
        )
    if len(found_cells) == 1:
        detail = f"cell {found_cells[0]} exists and is non-empty"
    else:
        detail = f"cells {', '.join(found_cells)} exist and are non-empty"
    return (
        _clause(
            text,
            "cell",
            VERIFIED,
            detail,
            {"cells": found_cells, "rows": sorted(found_rows)},
        ),
        found_rows,
        found_cells,
    )


# ---------------------------------------------------------------------------
# Text / code
# ---------------------------------------------------------------------------


def _verify_text(locator: str, view: _View, path: str) -> dict[str, Any]:
    text = view.text or ""
    lines = view.lines or []
    total = len(lines)
    clauses: list[dict[str, Any]] = []
    matched = _empty_matched()
    line_hits: set[int] = set()

    for raw, kind, payload in _parsed(locator):
        if kind in ("whole", "all_rows"):
            clauses.append(_whole_clause(raw, kind))
        elif kind in ("rows", "lines"):
            start, end = payload
            clause, span = _span_clause(
                raw, "line", start, end, total, "line", "lines"
            )
            clauses.append(clause)
            if clause["status"] == VERIFIED:
                line_hits.update(span)
        elif kind in ("field", "text", "raw"):
            needle = raw if kind in ("field", "raw") else payload
            clause = _text_search_clause(raw, needle, text, lines)
            clauses.append(clause)
            if clause["status"] == VERIFIED:
                line_hits.update(clause.get("matched", {}).get("lines", []))
        else:
            detail = _TEXT_UNSUPPORTED.get(
                kind, f"unsupported clause type '{kind}'"
            )
            clauses.append(_clause(raw, kind, UNPARSED, detail))

    matched["lines"] = sorted(line_hits)
    return _finish(path, locator, view.kind, clauses, matched)


# ---------------------------------------------------------------------------
# XLSX
# ---------------------------------------------------------------------------


def _sheet_missing(name: str, workbook: _Workbook) -> str:
    available = ", ".join(sheet.name for sheet in workbook.sheets) or "(none)"
    return (
        f"worksheet '{name}' not found; available worksheets: {available}"
    )


def _verify_xlsx(locator: str, view: _View, path: str) -> dict[str, Any]:
    workbook = view.workbook
    assert workbook is not None
    parsed = _parsed(locator)
    named_sheets = [
        payload for _, kind, payload in parsed if kind == "sheet"
    ]
    default_sheet: str | None = None
    ambiguous_sheet = False
    if named_sheets:
        if len({name.casefold() for name in named_sheets}) == 1:
            default_sheet = named_sheets[0]
        else:
            ambiguous_sheet = True
    clauses: list[dict[str, Any]] = []
    matched = _empty_matched()
    found_cells: list[str] = []
    found_sheets: list[str] = []
    found_ranges: list[str] = []

    for raw, kind, payload in parsed:
        if kind in ("whole", "all_rows"):
            clauses.append(_whole_clause(raw, kind))
        elif kind == "sheet":
            sheet = workbook.find_sheet(payload)
            if sheet is None:
                clauses.append(
                    _clause(
                        raw, "sheet", FAILED, _sheet_missing(payload, workbook)
                    )
                )
            else:
                clauses.append(
                    _clause(
                        raw,
                        "sheet",
                        VERIFIED,
                        f"worksheet '{sheet.name}' exists",
                        {"sheets": [sheet.name]},
                    )
                )
                _append_unique(found_sheets, [sheet.name])
        elif kind == "cell":
            clause, cells, sheets = _xlsx_cells(
                raw, payload, workbook, default_sheet, ambiguous_sheet
            )
            clauses.append(clause)
            _append_unique(found_cells, cells)
            _append_unique(found_sheets, sheets)
        elif kind == "range":
            clause, range_ref, sheets = _xlsx_range(
                raw, payload, workbook, default_sheet, ambiguous_sheet
            )
            clauses.append(clause)
            if clause["status"] == VERIFIED and range_ref:
                _append_unique(found_ranges, [range_ref])
                _append_unique(found_sheets, sheets)
        else:
            if kind == "columns":
                detail = "columns locators are only supported for CSV/TSV files"
            elif kind in ("rows", "lines"):
                detail = (
                    "row and line locators are not supported for XLSX; "
                    "use cell or range"
                )
            else:
                detail = (
                    "free-text and field=value locators are not supported "
                    "for XLSX; use sheet, cell, or range"
                )
            clauses.append(_clause(raw, kind, UNPARSED, detail))

    matched["cells"] = found_cells
    matched["sheets"] = found_sheets
    matched["ranges"] = found_ranges
    return _finish(path, locator, view.kind, clauses, matched)


def _xlsx_cells(
    text: str,
    items: list[str],
    workbook: _Workbook,
    default_sheet: str | None,
    ambiguous_sheet: bool,
) -> tuple[dict[str, Any], list[str], list[str]]:
    cells: list[str] = []
    sheets: list[str] = []
    problems: list[str] = []
    ambiguous = False
    for item in items:
        match = _CELL_WITH_SHEET_RE.match(item)
        if match is None:
            problems.append(f"invalid cell reference '{item}'")
            continue
        sheet_name = match.group(1)
        if sheet_name is None:
            if ambiguous_sheet:
                ambiguous = True
                problems.append(
                    "ambiguous worksheet: locator names multiple worksheets; "
                    "qualify the cell with Sheet!A1"
                )
                continue
            target = default_sheet
        else:
            target = sheet_name
        sheet = (
            workbook.find_sheet(target)
            if target is not None
            else workbook.first_sheet()
        )
        if sheet is None:
            problems.append(
                _sheet_missing(target, workbook)
                if target is not None
                else "workbook has no worksheets"
            )
            continue
        coordinate = _parse_cell_ref(match.group(2))
        if coordinate is None:
            problems.append(f"invalid cell reference '{item}'")
            continue
        row, column = coordinate
        address = _format_cell(row, column)
        if row < 1 or column < 1:
            problems.append(f"cell {address} is outside the worksheet")
            continue
        if (row, column) in sheet.cells:
            _append_unique(cells, [address])
            _append_unique(sheets, [sheet.name])
        else:
            problems.append(
                f"cell {address} is empty or missing on worksheet '{sheet.name}'"
            )
    if ambiguous:
        return (
            _clause(
                text,
                "cell",
                UNPARSED,
                "; ".join(dict.fromkeys(problems)),
                {"cells": cells, "sheets": sheets},
            ),
            cells,
            sheets,
        )
    if problems:
        return (
            _clause(
                text,
                "cell",
                FAILED,
                "; ".join(problems),
                {"cells": cells, "sheets": sheets},
            ),
            cells,
            sheets,
        )
    if not cells:
        return _clause(text, "cell", FAILED, "no cell reference was given"), [], []
    if len(cells) == 1:
        detail = f"cell {cells[0]} is non-empty on worksheet '{sheets[0]}'"
    else:
        detail = f"cells {', '.join(cells)} are non-empty"
    return (
        _clause(
            text,
            "cell",
            VERIFIED,
            detail,
            {"cells": cells, "sheets": sheets},
        ),
        cells,
        sheets,
    )


def _xlsx_range(
    text: str,
    payload: str,
    workbook: _Workbook,
    default_sheet: str | None,
    ambiguous_sheet: bool,
) -> tuple[dict[str, Any], str | None, list[str]]:
    match = _RANGE_WITH_SHEET_RE.match(payload)
    if match is None:
        return (
            _clause(text, "range", UNPARSED, f"range '{payload}' is not an A1 range"),
            None,
            [],
        )
    sheet_name, start_ref, end_ref = match.group(1), match.group(2), match.group(3)
    if sheet_name is None:
        if ambiguous_sheet:
            return (
                _clause(
                    text,
                    "range",
                    UNPARSED,
                    "ambiguous worksheet: locator names multiple worksheets; "
                    "qualify the range with Sheet!A1:B2",
                ),
                None,
                [],
            )
        target = default_sheet
    else:
        target = sheet_name
    sheet = (
        workbook.find_sheet(target)
        if target is not None
        else workbook.first_sheet()
    )
    if sheet is None:
        detail = (
            _sheet_missing(target, workbook)
            if target is not None
            else "workbook has no worksheets"
        )
        return _clause(text, "range", FAILED, detail), None, []
    start = _parse_cell_ref(start_ref)
    end = _parse_cell_ref(end_ref or start_ref)
    if start is None or end is None:
        return (
            _clause(text, "range", FAILED, f"invalid range '{payload}'"),
            None,
            [],
        )
    start_row, start_col = start
    end_row, end_col = end
    if start_row < 1 or start_col < 1 or end_row < 1 or end_col < 1:
        return (
            _clause(
                text,
                "range",
                FAILED,
                f"range '{payload}' uses a row or column below 1",
            ),
            None,
            [],
        )
    if end_row < start_row or end_col < start_col:
        return (
            _clause(text, "range", FAILED, f"range '{payload}' is reversed"),
            None,
            [],
        )
    range_ref = _format_range(start_row, start_col, end_row, end_col)
    if not sheet.cells:
        return (
            _clause(
                text,
                "range",
                FAILED,
                f"worksheet '{sheet.name}' is empty",
            ),
            None,
            [],
        )
    if end_row > sheet.max_row or end_col > sheet.max_col:
        used = _format_range(1, 1, sheet.max_row, sheet.max_col)
        return (
            _clause(
                text,
                "range",
                FAILED,
                f"range {range_ref} extends beyond the used range {used} "
                f"on worksheet '{sheet.name}'",
            ),
            None,
            [],
        )
    count = sum(
        1
        for row, column in sheet.cells
        if start_row <= row <= end_row and start_col <= column <= end_col
    )
    if count == 0:
        return (
            _clause(
                text,
                "range",
                FAILED,
                f"range {range_ref} contains no non-empty cells "
                f"on worksheet '{sheet.name}'",
            ),
            None,
            [],
        )
    used = _format_range(1, 1, sheet.max_row, sheet.max_col)
    detail = (
        f"range {range_ref} exists on worksheet '{sheet.name}' "
        f"({count} non-empty cell(s); used range {used})"
    )
    return (
        _clause(
            text,
            "range",
            VERIFIED,
            detail,
            {"ranges": [range_ref], "sheets": [sheet.name]},
        ),
        range_ref,
        [sheet.name],
    )


# ---------------------------------------------------------------------------
# Other file types
# ---------------------------------------------------------------------------


def _verify_opaque(locator: str, kind: str, path: str) -> dict[str, Any]:
    clauses: list[dict[str, Any]] = []
    for raw, clause_kind, _ in _parsed(locator):
        if clause_kind in ("whole", "all_rows"):
            clauses.append(_whole_clause(raw, clause_kind))
        else:
            if kind == "xls":
                detail = (
                    "legacy .xls locators are not supported; cite the whole "
                    "file or convert to .xlsx"
                )
            else:
                detail = (
                    "binary file locators are not supported; cite the whole file"
                )
            clauses.append(_clause(raw, clause_kind, UNPARSED, detail))
    return _finish(path, locator, kind, clauses, _empty_matched())


def _looks_absolute(relative: str) -> bool:
    """Recognize POSIX absolute paths and Windows drive/UNC paths."""
    normalized = relative.replace("\\", "/")
    if PurePosixPath(normalized).is_absolute() or normalized.startswith("//"):
        return True
    return re.match(r"^[A-Za-z]:", normalized) is not None


# ---------------------------------------------------------------------------
# Reference resolution
# ---------------------------------------------------------------------------


def _verify(
    reference: Mapping[str, Any],
    project_root: str | Path,
    cache: dict[str, _View],
) -> dict[str, Any]:
    root = Path(project_root).resolve()
    if not isinstance(reference, Mapping):
        return _file_failure(
            "<missing>", "", "unsafe", "evidence reference is not an object"
        )
    raw_locator = reference.get("locator")
    locator = raw_locator if isinstance(raw_locator, str) else ""
    raw_path = reference.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return _file_failure(
            "<missing>",
            locator,
            "unsafe",
            "evidence path is missing or not a string",
        )
    relative = raw_path
    posix = PurePosixPath(relative.replace("\\", "/"))
    unsafe_display = posix.name or "<unsafe>"
    if _looks_absolute(relative) or ".." in posix.parts:
        return _file_failure(
            unsafe_display, locator, "unsafe", "unsafe evidence path"
        )
    candidate = (root / relative).resolve()
    try:
        resolved_relative = candidate.relative_to(root).as_posix()
    except ValueError:
        return _file_failure(
            unsafe_display,
            locator,
            "unsafe",
            "evidence path resolves outside the project root",
        )
    if not candidate.is_file():
        return _file_failure(
            resolved_relative,
            locator,
            "missing",
            f"missing evidence file: {resolved_relative}",
        )
    try:
        kind = _file_kind(candidate)
    except OSError:
        return _file_failure(
            resolved_relative,
            locator,
            "unreadable",
            "could not read evidence file",
        )
    if not locator.strip():
        return _finish(resolved_relative, locator, kind, [], _empty_matched())

    parsed = _parsed(locator)
    if not parsed:
        return _finish(resolved_relative, locator, kind, [], _empty_matched())
    if all(clause_kind in ("whole", "all_rows") for _, clause_kind, _ in parsed):
        clauses = [
            _whole_clause(raw, clause_kind)
            for raw, clause_kind, _ in parsed
        ]
        return _finish(
            resolved_relative, locator, kind, clauses, _empty_matched()
        )

    cache_key = str(candidate)
    view = cache.get(cache_key)
    if view is None:
        view = _load_view(candidate, kind)
        cache[cache_key] = view
    if view.error is not None:
        clauses = []
        for raw, clause_kind, _ in parsed:
            if clause_kind in ("whole", "all_rows"):
                clauses.append(_whole_clause(raw, clause_kind))
            else:
                clauses.append(
                    _clause(raw, clause_kind, FAILED, view.error)
                )
        return _finish(
            resolved_relative, locator, kind, clauses, _empty_matched()
        )

    if kind in ("csv", "tsv"):
        return _verify_table(locator, view, resolved_relative)
    if kind == "text":
        return _verify_text(locator, view, resolved_relative)
    if kind == "xlsx":
        return _verify_xlsx(locator, view, resolved_relative)
    return _verify_opaque(locator, kind, resolved_relative)
