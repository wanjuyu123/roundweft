"""L3 numeric value-check verification for Roundweft ``value_checks``.

L2 locator verification only proves that a cited location exists.  This module
checks explicit, structured numeric assertions against the value at that
location: for example ``{"path": "results.csv", "locator": "study=base;
spec=main", "field": "p_joint", "op": "lt", "expected": 0.05}``.  It never
parses the human ``statement`` text.  A ``verified`` result therefore means
only "the named cell matches the explicit numeric relation", not that the
audit statement or judgment is correct (that remains L4).

Statuses
--------
``verified``
    The assertion resolved to exactly one value and the relation holds.
``failed``
    The assertion could not be satisfied: a numeric mismatch, a missing file,
    a locator that does not resolve, a missing or empty target value, or a
    malformed target such as an unknown header field.  A missing target is a
    failure, not an ambiguity.
``ambiguous``
    The target does not resolve to one value: the locator matched several data
    rows (or cells), or a CSV/TSV header repeats the asserted field name.
``unsupported``
    The assertion cannot be checked mechanically: an unsupported file kind,
    op, locator form, or a non-numeric actual value.  In particular,
    significance stars, parentheses, percent signs, thousands separators, and
    ``nan``/``inf`` text are never parsed, so those cells are ``unsupported``
    rather than silently coerced.  A non-numeric actual is reported with the
    raw (trimmed) cell text in ``actual``.

A group check is ``verified`` only when every one of its assertions is
``verified``.  Otherwise it takes the first applicable status in the order
``failed``, ``ambiguous``, ``unsupported``.  A group with no assertions is
``unsupported`` (it is never vacuously verified).

CSV / TSV
---------
The locator is resolved with :func:`roundweft.locators.verify_reference`.
Only a ``verified`` CSV/TSV locator that selects exactly one *data* row can
supply a value; row 1 is the header, so ``row=1`` is ``unsupported``.  A
locator that only checks columns or matches free text does not select a data
row and is ``unsupported``.  A locator that matches several rows is
``ambiguous``.  The asserted ``field`` must name exactly one column; it is
read from the matched row and parsed as a plain decimal number (optional
sign, decimal point, and scientific notation are accepted after trimming
spaces).  The locator selects the row; the ``field`` selects the value column.

XLSX
----
A single-cell assertion is supported: the locator must resolve to exactly one
cell (``cell=Sheet!A1``, or ``sheet=Sheet; cell=A1``) and ``field`` must be
omitted.  Cell values are read directly from the workbook XML with the
standard library.  Only numeric cells (including formula cells with a cached
numeric result) are compared; text, boolean, error, and date cells are
``unsupported`` even when their text looks numeric.  As in L2 locator
verification, an embedded ``Sheet!A1`` wins over a ``sheet=`` clause; a
locator that names the same address on two worksheets is ``ambiguous`` rather
than resolved to one of them.  Range locators, sheet-only locators, and
multi-cell locators are not value targets.

Tolerance
---------
``tolerance`` is a non-negative absolute numeric slack around ``expected``.
For ``eq``, ``ne``, and ``approx`` it widens the equality band
(``abs(actual - expected) <= tolerance``).  For ordering ops it is a guard band
around the threshold: inside the band a strict comparison (``lt``/``gt``)
cannot be verified, while a non-strict comparison (``le``/``ge``) is accepted.

==========  ============================  ==========================
op          verified when                 default
==========  ============================  ==========================
``eq``      ``abs(a - e) <= tol``         ``tol = 0``
``ne``      ``abs(a - e) > tol``          ``tol = 0``
``lt``      ``a < e - tol``               ``tol = 0``
``le``      ``a <= e + tol``              ``tol = 0``
``gt``      ``a > e + tol``               ``tol = 0``
``ge``      ``a >= e - tol``              ``tol = 0``
``approx``  ``abs(a - e) <= tol``         ``tol = 1e-9``
==========  ============================  ==========================

Tolerance never makes a strict boundary claim easier to pass: with
``expected = 0.05``, ``tolerance = 1e-9`` and ``op = lt``, an actual value of
``0.05`` or ``0.0499999995`` is not verified.

Public API
----------
``VALUE_OPS`` lists the supported ops.  ``build_value_report(data,
project_root)`` returns a JSON-safe dict with ``report_version``,
``project_id``, ``envelope`` (``{"id", "version"}``), ``checks``, and
``summary``.  Each check has ``round_id``, ``id``, ``statement``, ``status``,
and ``assertions`` (plus ``note`` when the group declares one).  Each
assertion has ``path``, ``locator``, ``field`` (``None`` when omitted, as for
XLSX), ``op``, ``expected``, ``actual``, ``status``, and ``reason`` (plus
``tolerance`` when given).  ``summary`` has ``groups``, ``assertions``,
assertion counts per status, and ``all_verified`` (``True`` when every group
is verified; vacuously ``True`` when no groups are declared).
``ValueCheckError`` is raised only for fatal collection problems, such as a
non-object record or a project root that is not a directory; every
per-assertion problem is reported in the report.

The module is read-only and uses only the standard library plus
:mod:`roundweft.locators`.  Optional ``round_evidence`` metadata from
:mod:`roundweft.round_evidence` binds each round to its historical evidence
view; the current-snapshot check is still reported alongside it.
"""

from __future__ import annotations

from . import xlsx_table

import csv
import io
import math
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from .locators import verify_reference
from .round_evidence import (
    round_roots,
    round_scope_map,
    validate_round_evidence_binding,
    verify_round_evidence_files,
)

VERIFIED = "verified"
FAILED = "failed"
AMBIGUOUS = "ambiguous"
UNSUPPORTED = "unsupported"
VALUE_STATUSES = (VERIFIED, FAILED, AMBIGUOUS, UNSUPPORTED)
VALUE_OPS = ("eq", "ne", "lt", "le", "gt", "ge", "approx")
DEFAULT_APPROX_TOLERANCE = 1e-9
REPORT_VERSION = "0.1"

__all__ = [
    "AMBIGUOUS",
    "DEFAULT_APPROX_TOLERANCE",
    "FAILED",
    "REPORT_VERSION",
    "UNSUPPORTED",
    "VALUE_OPS",
    "VALUE_STATUSES",
    "VERIFIED",
    "ValueCheckError",
    "build_value_report",
]

_NUMBER_RE = re.compile(
    r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$"
)
_A1_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d+)$")
_CELL_CLAUSE_RE = re.compile(r"^cells?\s*(?:=|:)?\s*(.+)$", re.I | re.S)
_SHEET_CLAUSE_RE = re.compile(r"^sheets?\s*(?:=|:)?\s*(.+)$", re.I | re.S)
_CELL_ITEM_RE = re.compile(r"^(?:(.+)!)?(\$?[A-Za-z]{1,3}\$?\d+)$")

_XLSX_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_XLSX_REL_NS = (
    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
)
_PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"


class ValueCheckError(ValueError):
    """Raised when a value report cannot be collected at all."""


def _round_evidence_summary(
    metadata: Any, round_ids: Sequence[Any]
) -> dict[str, Any]:
    """Return the round-scope summary recorded in new-mode reports."""
    rounds_map = metadata.get("rounds") if isinstance(metadata, Mapping) else None
    scopes = round_scope_map(metadata, round_ids)
    rounds_summary: dict[str, dict[str, Any]] = {}
    historical_unavailable: list[str] = []
    current_fallback: list[str] = []
    seen: set[str] = set()
    for rid in round_ids:
        key = str(rid)
        if key in seen:
            continue
        seen.add(key)
        entry = rounds_map.get(key) if isinstance(rounds_map, Mapping) else None
        scope = scopes.get(key, "current_snapshot_fallback")
        rounds_summary[key] = {
            "scope": scope,
            "available": bool(
                isinstance(entry, Mapping) and entry.get("available")
            ),
            "reason": entry.get("reason") if isinstance(entry, Mapping) else None,
        }
        if scope == "historical_unavailable":
            historical_unavailable.append(key)
        elif scope == "current_snapshot_fallback":
            current_fallback.append(key)
    limitations = (
        metadata.get("limitations") if isinstance(metadata, Mapping) else None
    )
    return {
        "version": (
            metadata.get("round_evidence_version")
            if isinstance(metadata, Mapping)
            else None
        ),
        "rounds": rounds_summary,
        "historical_unavailable_round_ids": historical_unavailable,
        "current_snapshot_fallback_round_ids": current_fallback,
        "limitations": list(limitations) if isinstance(limitations, list) else [],
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def build_value_report(
    data: Mapping[str, Any],
    project_root: str | Path,
    *,
    round_evidence: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify every explicit numeric assertion in ``value_checks``.

    When ``round_evidence`` metadata is supplied, assertions are evaluated
    against each round's historical evidence view, and the current-snapshot
    result is retained as ``current_*``.  A round whose history could not be
    materialised is reported as ``unsupported`` and is never silently checked
    against the current snapshot.  Without metadata the legacy behavior is
    unchanged.

    Raises :class:`ValueCheckError` only when the record cannot be collected
    at all.  Missing files and unresolved targets are reported per assertion.
    """
    if not isinstance(data, Mapping):
        raise ValueCheckError("audit record must be a JSON object")
    try:
        root = Path(project_root).resolve()
    except (TypeError, OSError) as error:
        raise ValueCheckError("project root must be a filesystem path") from error
    if not root.is_dir():
        raise ValueCheckError(
            f"project root is not a directory: {project_root}"
        )
    rounds = data.get("rounds")
    if not isinstance(rounds, list):
        raise ValueCheckError("audit record rounds must be a list")

    project = data.get("project")
    envelope = data.get("envelope")
    round_evidence_mode = round_evidence is not None
    round_ids: list[Any] = []
    historical_roots: dict[str, Path] = {}
    round_scopes: dict[str, str] = {}
    if round_evidence_mode:
        for round_index, round_item in enumerate(rounds):
            if not isinstance(round_item, Mapping):
                raise ValueCheckError(f"rounds[{round_index}] must be an object")
        round_ids = [round_item.get("id") for round_item in rounds]
        binding_errors = validate_round_evidence_binding(
            round_evidence,
            project_id=project.get("id") if isinstance(project, Mapping) else None,
            envelope_id=(
                envelope.get("id") if isinstance(envelope, Mapping) else None
            ),
            envelope_version=(
                envelope.get("version") if isinstance(envelope, Mapping) else None
            ),
            round_ids=round_ids,
        )
        if binding_errors:
            raise ValueCheckError(
                "round evidence binding error: " + "; ".join(binding_errors)
            )
        integrity_errors = verify_round_evidence_files(round_evidence)
        if integrity_errors:
            raise ValueCheckError(
                "round evidence integrity error: " + "; ".join(integrity_errors)
            )
        historical_roots = round_roots(round_evidence)
        round_scopes = round_scope_map(round_evidence, round_ids)

    checks: list[dict[str, Any]] = []
    counts = {status: 0 for status in VALUE_STATUSES}
    assertion_count = 0

    for round_index, round_item in enumerate(rounds):
        if not isinstance(round_item, Mapping):
            raise ValueCheckError(f"rounds[{round_index}] must be an object")
        round_id = round_item.get("id")
        scope: str | None = None
        effective_root = root
        unavailable_reason = ""
        if round_evidence_mode:
            round_key = str(round_id)
            scope = round_scopes.get(round_key, "current_snapshot_fallback")
            effective_root = historical_roots.get(round_key, root)
            if scope == "historical_unavailable":
                raw_rounds = round_evidence.get("rounds")
                entry = (
                    raw_rounds.get(round_key)
                    if isinstance(raw_rounds, Mapping)
                    else None
                )
                raw_reason = (
                    entry.get("reason") if isinstance(entry, Mapping) else None
                )
                unavailable_reason = (
                    raw_reason
                    if isinstance(raw_reason, str) and raw_reason
                    else "no reason recorded"
                )
        raw_checks = round_item.get("value_checks", [])
        if not isinstance(raw_checks, list):
            raise ValueCheckError(
                f"round {round_id!r} value_checks must be a list"
            )
        for check_index, group in enumerate(raw_checks):
            if not isinstance(group, Mapping):
                raise ValueCheckError(
                    f"round {round_id!r} value_checks[{check_index}] "
                    "must be an object"
                )
            group_id = group.get("id")
            raw_assertions = group.get("assertions")
            if not isinstance(raw_assertions, list):
                raise ValueCheckError(
                    f"round {round_id!r} value check {group_id!r} "
                    "assertions must be a list"
                )
            assertions: list[dict[str, Any]] = []
            for assertion_index, assertion in enumerate(raw_assertions):
                if not isinstance(assertion, Mapping):
                    raise ValueCheckError(
                        f"round {round_id!r} value check {group_id!r} "
                        f"assertions[{assertion_index}] must be an object"
                    )
                if not round_evidence_mode:
                    result = _check_assertion(assertion, root)
                elif scope == "historical_unavailable":
                    current_result = _check_assertion(assertion, root)
                    result = dict(current_result)
                    result["actual"] = None
                    result["status"] = UNSUPPORTED
                    result["reason"] = (
                        f"historical evidence for round {round_id} is "
                        f"unavailable: {unavailable_reason}; the current "
                        "snapshot cannot establish the historical value"
                    )
                    result["evidence_scope"] = scope
                    result["current_actual"] = current_result.get("actual")
                    result["current_status"] = current_result.get("status")
                    result["current_reason"] = current_result.get("reason")
                else:
                    result = _check_assertion(assertion, effective_root)
                    current_result = _check_assertion(assertion, root)
                    result["evidence_scope"] = scope
                    result["current_actual"] = current_result.get("actual")
                    result["current_status"] = current_result.get("status")
                    result["current_reason"] = current_result.get("reason")
                assertions.append(result)
                assertion_count += 1
                status_value = result.get("status")
                if status_value in counts:
                    counts[status_value] += 1

            check: dict[str, Any] = {
                "round_id": round_id,
                "id": group_id,
                "statement": group.get("statement"),
            }
            if "note" in group:
                check["note"] = group.get("note")
            check["status"] = _group_status(assertions)
            check["assertions"] = assertions
            if round_evidence_mode:
                check["evidence_scope"] = scope
                check["current_status"] = _group_status(
                    [
                        {"status": assertion["current_status"]}
                        for assertion in assertions
                    ]
                )
            checks.append(check)

    report = {
        "report_version": REPORT_VERSION,
        "project_id": project.get("id") if isinstance(project, Mapping) else None,
        "envelope": {
            "id": envelope.get("id") if isinstance(envelope, Mapping) else None,
            "version": (
                envelope.get("version") if isinstance(envelope, Mapping) else None
            ),
        },
        "checks": checks,
        "summary": {
            "groups": len(checks),
            "assertions": assertion_count,
            "verified": counts[VERIFIED],
            "failed": counts[FAILED],
            "ambiguous": counts[AMBIGUOUS],
            "unsupported": counts[UNSUPPORTED],
            "all_verified": all(
                check["status"] == VERIFIED for check in checks
            ),
        },
    }
    if round_evidence_mode:
        report["round_evidence"] = _round_evidence_summary(
            round_evidence, round_ids
        )
    return report


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def _is_finite_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        # An integer too large for float is not a usable finite value.
        return False


def _format_number(value: float) -> str:
    return f"{float(value):.12g}"


def _preview(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[:limit] + "..."


def _short_list(values: Iterable[Any], limit: int = 12) -> str:
    items = [str(value) for value in values]
    shown = ", ".join(items[:limit])
    if len(items) > limit:
        shown += f", ... (+{len(items) - limit} more)"
    return shown


def _parse_numeric_text(raw: str) -> float | None:
    """Parse a trimmed plain decimal/scientific number, or return ``None``."""
    text = raw.strip()
    if _NUMBER_RE.fullmatch(text) is None:
        return None
    try:
        value = float(text)
    except ValueError:  # defensive: the pattern already constrains the syntax
        return None
    return value if math.isfinite(value) else None


# ---------------------------------------------------------------------------
# Comparison semantics
# ---------------------------------------------------------------------------


def _compare(
    op: str, actual: float, expected: float, tolerance: float
) -> tuple[bool, str]:
    """Return ``(passed, relation)`` using the documented tolerance model."""
    a = _format_number(actual)
    e = _format_number(expected)
    t = _format_number(tolerance)

    if op == "eq":
        delta = abs(actual - expected)
        if delta <= tolerance:
            if tolerance:
                return True, f"actual {a} is within tolerance {t} of expected {e}"
            return True, f"actual {a} equals expected {e}"
        if tolerance:
            return (
                False,
                f"actual {a} does not equal expected {e} "
                f"(difference {_format_number(delta)} exceeds tolerance {t})",
            )
        return (
            False,
            f"actual {a} does not equal expected {e} "
            f"(difference {_format_number(delta)})",
        )

    if op == "ne":
        delta = abs(actual - expected)
        if delta > tolerance:
            if tolerance:
                return (
                    True,
                    f"actual {a} differs from expected {e} by "
                    f"{_format_number(delta)}, more than tolerance {t}",
                )
            return True, f"actual {a} differs from expected {e}"
        if tolerance:
            return (
                False,
                f"actual {a} is within tolerance {t} of expected {e}; "
                "ne requires a difference greater than tolerance",
            )
        return (
            False,
            f"actual {a} equals expected {e}; ne requires a difference",
        )

    if op == "approx":
        delta = abs(actual - expected)
        if delta <= tolerance:
            return True, f"actual {a} is within tolerance {t} of expected {e}"
        return (
            False,
            f"actual {a} differs from expected {e} by "
            f"{_format_number(delta)}, exceeding tolerance {t}",
        )

    if op == "lt":
        if actual < expected - tolerance:
            if tolerance:
                return (
                    True,
                    f"actual {a} is less than expected {e} by more than "
                    f"tolerance {t}",
                )
            return True, f"actual {a} is less than expected {e}"
        if tolerance:
            return (
                False,
                f"actual {a} is not less than expected {e} by more than "
                f"tolerance {t}",
            )
        return False, f"actual {a} is not less than expected {e}"

    if op == "le":
        if actual <= expected + tolerance:
            if tolerance:
                return (
                    True,
                    f"actual {a} is at most expected {e} (within tolerance {t})",
                )
            return True, f"actual {a} is at most expected {e}"
        if tolerance:
            return (
                False,
                f"actual {a} is greater than expected {e} beyond tolerance {t}",
            )
        return False, f"actual {a} is greater than expected {e}"

    if op == "gt":
        if actual > expected + tolerance:
            if tolerance:
                return (
                    True,
                    f"actual {a} is greater than expected {e} by more than "
                    f"tolerance {t}",
                )
            return True, f"actual {a} is greater than expected {e}"
        if tolerance:
            return (
                False,
                f"actual {a} is not greater than expected {e} by more than "
                f"tolerance {t}",
            )
        return False, f"actual {a} is not greater than expected {e}"

    if op == "ge":
        if actual >= expected - tolerance:
            if tolerance:
                return (
                    True,
                    f"actual {a} is at least expected {e} (within tolerance {t})",
                )
            return True, f"actual {a} is at least expected {e}"
        if tolerance:
            return (
                False,
                f"actual {a} is less than expected {e} beyond tolerance {t}",
            )
        return False, f"actual {a} is less than expected {e}"

    raise AssertionError(f"unhandled value op: {op!r}")


# ---------------------------------------------------------------------------
# CSV / TSV reading
# ---------------------------------------------------------------------------


def _resolve_in_root(root: Path, relative: str) -> Path:
    return root.joinpath(*PurePosixPath(relative).parts)


def _read_table(path: Path, kind: str) -> list[list[str]]:
    """Read a CSV/TSV table exactly as the locator module does."""
    data = path.read_bytes()
    text: str | None = None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = data.decode("utf-8", errors="replace")
    return list(
        csv.reader(
            io.StringIO(text),
            delimiter="\t" if kind == "tsv" else ",",
        )
    )


# ---------------------------------------------------------------------------
# XLSX reading
# ---------------------------------------------------------------------------


def _parse_a1(ref: str) -> tuple[int, int] | None:
    match = _A1_RE.fullmatch(ref.strip())
    if match is None:
        return None
    column = 0
    for char in match.group(1).upper():
        column = column * 26 + (ord(char) - ord("A") + 1)
    return int(match.group(2)), column


def _column_letters(index: int) -> str:
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def _format_a1(row: int, column: int) -> str:
    return f"{_column_letters(column)}{row}"


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1].strip()
    return value


def _xlsx_cell_targets(
    locator: str, fallback_sheets: list[str]
) -> tuple[list[tuple[str, int, int]], str | None]:
    """Return the distinct ``(sheet, row, column)`` targets named by a locator.

    A verified single-cell XLSX locator can contain only ``cell``/``cells``
    and ``sheet``/``sheets`` clauses (every other clause kind is unparsed for
    XLSX).  This mirrors the locator grammar's precedence: an embedded
    ``Sheet!A1`` wins over any ``sheet=`` clause, while a bare cell uses the
    one named sheet, or the first worksheet when no sheet is named.  Resolving
    targets ourselves avoids trusting ``matched["sheets"]`` ordering, which
    lists the sheets named by clauses rather than the sheet of the cell.
    """
    named_sheets: list[str] = []
    cell_items: list[tuple[str | None, int, int]] = []
    for raw_clause in locator.split(";"):
        clause = raw_clause.strip()
        if not clause:
            continue
        match = _CELL_CLAUSE_RE.match(clause)
        if match is not None:
            payload = _strip_quotes(match.group(1).strip())
            if ":" in payload:
                # Cell payloads containing ":" are range forms in the
                # locator grammar; ranges are rejected before this helper.
                continue
            for part in payload.split(","):
                item = _strip_quotes(part.strip())
                if not item:
                    continue
                item_match = _CELL_ITEM_RE.fullmatch(item)
                if item_match is None:
                    continue
                coordinate = _parse_a1(item_match.group(2))
                if coordinate is None:
                    continue
                cell_items.append((item_match.group(1), *coordinate))
            continue
        match = _SHEET_CLAUSE_RE.match(clause)
        if match is not None:
            name = _strip_quotes(match.group(1).strip())
            if name and name not in named_sheets:
                named_sheets.append(name)
    if not cell_items:
        return [], "could not interpret the cited XLSX cell locator"
    default_sheet = (
        named_sheets[0]
        if len({name.casefold() for name in named_sheets}) == 1
        else None
    )
    targets: list[tuple[str, int, int]] = []
    for sheet_name, row, column in cell_items:
        if sheet_name is not None:
            effective = sheet_name
        elif default_sheet is not None:
            effective = default_sheet
        elif fallback_sheets:
            effective = fallback_sheets[0]
        else:
            return [], "could not determine the worksheet for the cited cell"
        target = (effective, row, column)
        if target not in targets:
            targets.append(target)
    return targets, None


def _read_xlsx_cell(
    path: Path, sheet_name: str, cell_ref: str
) -> tuple[str, str]:
    """Return ``(kind, text)`` for one XLSX cell.

    ``kind`` is ``numeric`` for untyped numeric cells and formula cells with a
    cached numeric result, or ``text``/``boolean``/``error``/``date``/
    ``unsupported:<type>`` for other cells.  ``text`` is the cell's displayed
    value; shared strings are resolved.  This is a small read-only reader so
    value checks never depend on private locator helpers or third-party
    packages.
    """
    coordinate = _parse_a1(cell_ref)
    if coordinate is None:
        raise ValueError(f"invalid cell reference: {cell_ref!r}")
    if path.stat().st_size > xlsx_table.MAX_XLSX_BYTES:
        raise ValueError("XLSX file exceeds the size limit")
    with zipfile.ZipFile(path) as archive:
        members = xlsx_table._inspect_archive(archive)
        if "xl/workbook.xml" not in members:
            raise LookupError("workbook part is missing")
        relationships: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in members:
            rels_root = xlsx_table._read_xml_part(archive, members, "xl/_rels/workbook.xml.rels", "evidence")
            for rel in rels_root.findall(f"{_PKG_REL_NS}Relationship"):
                rel_id = rel.attrib.get("Id")
                target = rel.attrib.get("Target")
                if rel_id and target:
                    relationships[rel_id] = target
        workbook_root = xlsx_table._read_xml_part(archive, members, "xl/workbook.xml", "evidence")
        member: str | None = None
        folded_member: str | None = None
        for sheet_node in workbook_root.findall(
            f"{_XLSX_NS}sheets/{_XLSX_NS}sheet"
        ):
            name = sheet_node.attrib.get("name", "")
            target = relationships.get(
                sheet_node.attrib.get(f"{_XLSX_REL_NS}id", ""), ""
            )
            if not target:
                continue
            if target.startswith("/"):
                candidate = target.lstrip("/")
            else:
                candidate = posixpath.normpath(posixpath.join("xl", target))
            if name == sheet_name:
                member = candidate
                break
            if (
                folded_member is None
                and name.casefold() == sheet_name.casefold()
            ):
                folded_member = candidate
        if member is None:
            member = folded_member
        if member is None or member not in members:
            raise LookupError("worksheet part is missing")

        shared: list[str] | None = None
        sheet_root = xlsx_table._read_xml_part(archive, members, member, "evidence")
        target_node: ET.Element | None = None
        for cell_node in sheet_root.iter(f"{_XLSX_NS}c"):
            # The locator reader keeps the last entry for a duplicated
            # coordinate; match that behavior instead of taking the first.
            if _parse_a1(cell_node.attrib.get("r", "")) == coordinate:
                target_node = cell_node
        if target_node is None:
            raise LookupError("cell is missing from the worksheet")
        cell_type = target_node.attrib.get("t", "n")
        if cell_type == "inlineStr":
            inline = target_node.find(f"{_XLSX_NS}is")
            text = (
                ""
                if inline is None
                else "".join(
                    node.text or "" for node in inline.iter(f"{_XLSX_NS}t")
                )
            )
            return "text", text
        value_node = target_node.find(f"{_XLSX_NS}v")
        raw = (
            ""
            if value_node is None or value_node.text is None
            else value_node.text
        )
        if cell_type == "s":
            if shared is None:
                shared = []
                if "xl/sharedStrings.xml" in members:
                    shared_root = xlsx_table._read_xml_part(archive, members, "xl/sharedStrings.xml", "evidence")
                    for item in shared_root.findall(f"{_XLSX_NS}si"):
                        shared.append(
                            "".join(
                                node.text or ""
                                for node in item.iter(f"{_XLSX_NS}t")
                            )
                        )
            try:
                text = shared[int(raw)]
            except (ValueError, IndexError):
                text = ""
            return "text", text
        if cell_type in ("", "n"):
            return "numeric", raw
        if cell_type == "b":
            return "boolean", raw
        if cell_type == "e":
            return "error", raw
        if cell_type == "str":
            return "text", raw
        if cell_type == "d":
            return "date", raw
        return f"unsupported:{cell_type}", raw


# ---------------------------------------------------------------------------
# Per-format value extraction
# ---------------------------------------------------------------------------


def _check_csv_value(
    resolved: Mapping[str, Any],
    root: Path,
    field: Any,
    op: str,
    expected: float,
    tolerance: float,
) -> tuple[str, Any, str]:
    if not isinstance(field, str) or not field:
        return FAILED, None, "field is required for a CSV/TSV value assertion"
    rows = resolved.get("matched", {}).get("rows", [])
    if not rows:
        return (
            UNSUPPORTED,
            None,
            "locator does not select a data row; add field=value, row=N, "
            "or cell=A1",
        )
    if len(rows) > 1:
        return (
            AMBIGUOUS,
            None,
            f"locator matched {len(rows)} data rows ({_short_list(rows)}); "
            "value assertions need exactly one",
        )
    row_number = rows[0]
    if not isinstance(row_number, int) or row_number < 2:
        return (
            UNSUPPORTED,
            None,
            f"locator matched row {row_number}, which is the table header, "
            "not a data row",
        )
    path = resolved.get("path")
    if not isinstance(path, str):
        return FAILED, None, "cited table path is missing"
    try:
        table = _read_table(
            _resolve_in_root(root, path), resolved.get("kind", "csv")
        )
    except (OSError, csv.Error):
        return FAILED, None, "could not read the cited table"
    if not table:
        return FAILED, None, "cited table is empty"
    header = [cell.strip() for cell in table[0]]
    matches = [index for index, name in enumerate(header) if name == field]
    if not matches:
        available = _short_list(header) or "(none)"
        return (
            FAILED,
            None,
            f"field {field!r} is not a column in the cited table; "
            f"available columns: {available}",
        )
    if len(matches) > 1:
        return (
            AMBIGUOUS,
            None,
            f"field {field!r} appears {len(matches)} times in the table "
            "header; cannot resolve a single column",
        )
    if row_number > len(table):
        return FAILED, None, f"matched row {row_number} is outside the cited table"
    row = table[row_number - 1]
    column = matches[0]
    if column >= len(row):
        return FAILED, None, f"row {row_number} has no cell for field {field!r}"
    raw = row[column].strip()
    if not raw:
        return FAILED, None, f"row {row_number}, field {field!r} is empty"
    actual = _parse_numeric_text(raw)
    if actual is None:
        return (
            UNSUPPORTED,
            raw,
            f"row {row_number}, field {field!r} contains {raw!r}, which is "
            "not a plain numeric value; significance markers, parentheses, "
            "percent signs, and thousands separators are not parsed",
        )
    passed, relation = _compare(op, actual, float(expected), tolerance)
    return (
        VERIFIED if passed else FAILED,
        actual,
        f"row {row_number}, field {field!r}: {relation}",
    )


def _check_xlsx_value(
    resolved: Mapping[str, Any],
    root: Path,
    field: Any,
    op: str,
    expected: float,
    tolerance: float,
) -> tuple[str, Any, str]:
    if field is not None:
        return (
            UNSUPPORTED,
            None,
            "field must be omitted for an XLSX single-cell assertion; "
            "the cell itself is the target",
        )
    matched = resolved.get("matched", {})
    if matched.get("ranges"):
        return (
            UNSUPPORTED,
            None,
            "XLSX range locators are not supported for value assertions; "
            "cite a single cell as cell=Sheet!A1",
        )
    cells = matched.get("cells", [])
    if not cells:
        return (
            UNSUPPORTED,
            None,
            "locator does not select a cell; use cell=Sheet!A1",
        )
    if len(cells) > 1:
        return (
            AMBIGUOUS,
            None,
            f"locator matched {len(cells)} cells ({_short_list(cells)}); "
            "value assertions need exactly one",
        )
    cell_ref = cells[0]
    sheets = list(matched.get("sheets", []))
    targets, target_error = _xlsx_cell_targets(
        resolved.get("locator", ""), sheets
    )
    if target_error is not None:
        return UNSUPPORTED, None, target_error
    if len(targets) > 1:
        labels = [
            f"{sheet}!{_format_a1(row, column)}"
            for sheet, row, column in targets
        ]
        return (
            AMBIGUOUS,
            None,
            f"locator names {len(targets)} different cell targets "
            f"({_short_list(labels)}); value assertions need exactly one",
        )
    sheet_name, target_row, target_column = targets[0]
    if _parse_a1(cell_ref) != (target_row, target_column):
        return (
            FAILED,
            None,
            f"could not match locator cell {cell_ref} to a single target",
        )
    path = resolved.get("path")
    if not isinstance(path, str):
        return FAILED, None, "cited workbook path is missing"
    try:
        cell_kind, raw = _read_xlsx_cell(
            _resolve_in_root(root, path), sheet_name, cell_ref
        )
    except (
        OSError,
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        ET.ParseError,
        LookupError,
        ValueError,
        AttributeError,
    ):
        return (
            FAILED,
            None,
            f"could not read cell {cell_ref} on worksheet {sheet_name!r} "
            "from the cited workbook",
        )
    location = f"cell {cell_ref} on worksheet {sheet_name!r}"
    if cell_kind == "numeric":
        trimmed = raw.strip()
        if not trimmed:
            return FAILED, None, f"{location} is empty"
        actual = _parse_numeric_text(trimmed)
        if actual is None:
            return (
                UNSUPPORTED,
                trimmed,
                f"{location} contains {trimmed!r}, which is not a plain "
                "numeric value",
            )
        passed, relation = _compare(op, actual, float(expected), tolerance)
        return (
            VERIFIED if passed else FAILED,
            actual,
            f"{location}: {relation}",
        )
    if cell_kind == "text":
        return (
            UNSUPPORTED,
            raw,
            f"{location} is a text cell ({_preview(raw)!r}), not a numeric "
            "cell; XLSX value assertions read numeric cells only",
        )
    if cell_kind == "boolean":
        return (
            UNSUPPORTED,
            raw,
            f"{location} is a boolean cell, not a numeric value",
        )
    if cell_kind == "error":
        return (
            UNSUPPORTED,
            raw,
            f"{location} contains an error value ({_preview(raw)!r}), not a "
            "numeric value",
        )
    if cell_kind == "date":
        return (
            UNSUPPORTED,
            raw,
            f"{location} is a date cell, not a numeric value",
        )
    return (
        UNSUPPORTED,
        raw,
        f"{location} has unsupported cell type {cell_kind!r}",
    )


# ---------------------------------------------------------------------------
# Assertion / group evaluation
# ---------------------------------------------------------------------------


def _check_assertion(
    assertion: Mapping[str, Any], root: Path
) -> dict[str, Any]:
    reference = {
        "path": assertion.get("path"),
        "locator": assertion.get("locator"),
    }
    resolved = verify_reference(reference, root)
    raw_field = assertion.get("field")
    field = raw_field.strip() if isinstance(raw_field, str) else raw_field
    op = assertion.get("op")
    expected = assertion.get("expected")
    tolerance_given = assertion.get("tolerance")
    has_tolerance = "tolerance" in assertion and tolerance_given is not None
    raw_locator = assertion.get("locator")

    entry: dict[str, Any] = {
        "path": resolved.get("path", "<missing>"),
        "locator": raw_locator if isinstance(raw_locator, str) else "",
        "field": field,
        "op": op,
        "expected": expected,
    }
    if has_tolerance:
        entry["tolerance"] = tolerance_given
    entry["actual"] = None
    entry["status"] = UNSUPPORTED
    entry["reason"] = ""

    def finish(status: str, reason: str, actual: Any = None) -> dict[str, Any]:
        entry["actual"] = actual
        entry["status"] = status
        entry["reason"] = reason
        return entry

    if not isinstance(op, str) or op not in VALUE_OPS:
        return finish(
            UNSUPPORTED,
            f"unsupported op {op!r}; expected one of {', '.join(VALUE_OPS)}",
        )
    if not _is_finite_number(expected):
        return finish(
            UNSUPPORTED,
            f"expected must be a finite number, got {expected!r}",
        )
    if has_tolerance:
        if not _is_finite_number(tolerance_given) or tolerance_given < 0:
            return finish(
                UNSUPPORTED,
                "tolerance must be a non-negative finite number, "
                f"got {tolerance_given!r}",
            )
        tolerance = float(tolerance_given)
    else:
        tolerance = DEFAULT_APPROX_TOLERANCE if op == "approx" else 0.0

    kind = resolved.get("kind")
    if kind in ("missing", "unreadable", "unsafe"):
        return finish(
            FAILED, resolved.get("reason", "cited file could not be read")
        )
    if kind not in ("csv", "tsv", "xlsx"):
        return finish(
            UNSUPPORTED,
            f"unsupported cited file kind {kind!r}; value assertions support "
            "only CSV/TSV tables and single-cell XLSX",
        )

    status = resolved.get("status")
    if status == "failed":
        return finish(FAILED, resolved.get("reason", "locator did not resolve"))
    if status != "verified":
        detail = resolved.get("reason", "")
        suffix = f": {detail}" if detail else ""
        return finish(
            UNSUPPORTED,
            f"locator status {status!r} does not resolve a single value"
            f"{suffix}",
        )

    if kind in ("csv", "tsv"):
        result_status, actual, reason = _check_csv_value(
            resolved, root, field, op, float(expected), tolerance
        )
    else:
        result_status, actual, reason = _check_xlsx_value(
            resolved, root, field, op, float(expected), tolerance
        )
    return finish(result_status, reason, actual)


def _group_status(assertions: list[dict[str, Any]]) -> str:
    if not assertions:
        return UNSUPPORTED
    statuses = {assertion["status"] for assertion in assertions}
    for status in (FAILED, AMBIGUOUS, UNSUPPORTED):
        if status in statuses:
            return status
    return VERIFIED
