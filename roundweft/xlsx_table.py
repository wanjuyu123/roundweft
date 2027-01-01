"""Safe, stdlib-only reading of the first worksheet of an XLSX/XLSM workbook.

This module exists so Basic mode and research-history code can turn an
untrusted ``.xlsx``/``.xlsm`` blob into a plain table without third-party
packages and without trusting the archive.  It is deliberately independent of
:mod:`roundweft.locators`: the locator reader is tolerant and only checks that
cells exist, while this reader is a restricted, bounded table parser with
stable failures.

Public API
----------
``parse_xlsx_table(data, *, max_rows=200_000, max_columns=1_000)`` returns::

    {
        "header": list[str],          # first non-empty row, padded to width
        "rows": list[list[str]],      # remaining non-empty rows, padded
        "blank": int,                 # empty physical rows skipped
        "sheet": str,                 # name of the first sheet
        "sheet_count": int,           # sheets declared in the workbook
        "header_row": int,            # physical 1-based row of the header
        "row_numbers": list[int],     # physical 1-based row per data row
    }

Cells are always strings.  Shared strings, inline strings (including rich-text
runs; phonetic ``rPh`` runs are ignored), cached formula values, numbers (kept
as their raw cached text, never reformatted or coerced), booleans (``TRUE`` /
``FALSE``), and error cells (their raw error text, e.g. ``#DIV/0!``) are
supported.  Dates are also returned as raw cached text; no date conversion is
performed.  Styles, number formats, formulas themselves, and cached values that
are absent are not evaluated.  Missing, sparse, and merged cells are filled
with ``""``; a merged range is *not* expanded and only its anchor cell carries
a value.  The table width is the highest column that contains a non-empty cell,
so a header shorter than the data is padded with ``""`` and vice versa.

Row model
---------
Rows are read in worksheet order, which must be ascending; out-of-order or
duplicate ``<row r>`` values raise ``XlsxTableError``.  The first row with at
least one non-empty cell is the header.  Every all-empty physical row is
skipped and counted in ``blank``: explicit empty ``<row>`` elements, leading
empty rows, and gaps in row numbers between non-empty rows (Excel often omits
empty rows entirely).  Rows with only empty strings are empty.  ``row_numbers``
and ``header_row`` are the physical worksheet row numbers from ``<row r>``
(or the sequential position when ``r`` is omitted), so ``row=<N>`` evidence
locators still point at the real worksheet row after blank rows are skipped.

Limits
------
``max_rows`` caps data rows (the header is excluded); ``max_columns`` caps the
highest column containing a non-empty cell.  Exceeding either raises
``XlsxTableError`` naming the cap.  The module also enforces fixed safety
limits, all checked before or while reading:

* input: :data:`MAX_XLSX_BYTES` bytes; at most :data:`MAX_ZIP_MEMBERS` ZIP
  entries, with duplicate member names rejected;
* entries: at most :data:`MAX_ZIP_ENTRY_BYTES` uncompressed bytes each,
  :data:`MAX_ZIP_TOTAL_BYTES` declared uncompressed bytes in total, only
  stored/deflate compression, no encrypted or strong/AES-encrypted entries, and
  a compression ratio at most :data:`MAX_COMPRESSION_RATIO`:1 for entries of at
  least :data:`COMPRESSION_RATIO_MIN_BYTES` uncompressed bytes;
* XML: each parsed part is at most :data:`MAX_XML_PART_BYTES` bytes; payload
  reads are bounded and checked against the declared size; XML containing a
  ``DOCTYPE`` or ``ENTITY`` declaration is rejected outright;
* cells: at most :data:`MAX_SHARED_STRINGS` shared strings, references inside
  the XLSX grid (``1..XLSX_MAX_ROWS``, ``1..XLSX_MAX_COLUMNS``), and only the
  first worksheet plus the shared string table are parsed (other sheets are
  never read).

Only parts needed for the first sheet are read.  No filesystem access, external
entity resolution, macro execution, or network access occurs.  ``data`` is
never modified.  All structural, archive, and limit failures are reported as
``XlsxTableError``, a ``ValueError`` subclass with deterministic messages.
Legacy ``.xls`` compound files and encrypted workbooks are rejected with a
clear message; macros in ``.xlsm`` workbooks are ignored, never executed.

Workbook relationships are resolved through ``xl/_rels/workbook.xml.rels``:
relative targets are resolved from ``xl/``, absolute targets from the package
root, and targets may not escape the package.  When relationships are absent,
the conventional ``xl/worksheets/sheet1.xml`` part is used as a fallback.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any

__all__ = [
    "COMPRESSION_RATIO_MIN_BYTES",
    "DEFAULT_MAX_COLUMNS",
    "DEFAULT_MAX_ROWS",
    "MAX_COMPRESSION_RATIO",
    "MAX_SHARED_STRINGS",
    "MAX_XLSX_BYTES",
    "MAX_XML_PART_BYTES",
    "MAX_ZIP_ENTRY_BYTES",
    "MAX_ZIP_MEMBERS",
    "MAX_ZIP_TOTAL_BYTES",
    "XLSX_MAX_COLUMNS",
    "XLSX_MAX_ROWS",
    "XlsxTableError",
    "parse_xlsx_table",
]

#: Default row cap; counts data rows only, never the header.
DEFAULT_MAX_ROWS = 200_000
#: Default column cap; counts the highest column holding a non-empty cell.
DEFAULT_MAX_COLUMNS = 1_000

#: Largest input blob accepted (the caller may already hold the bytes).
MAX_XLSX_BYTES = 32 * 1024 * 1024
#: Most ZIP members accepted in one workbook archive.
MAX_ZIP_MEMBERS = 256
#: Largest declared uncompressed size for any single ZIP member.
MAX_ZIP_ENTRY_BYTES = 16 * 1024 * 1024
#: Largest declared uncompressed size summed over all ZIP members.
MAX_ZIP_TOTAL_BYTES = 64 * 1024 * 1024
#: Compression-ratio ceiling (uncompressed / compressed) for large entries.
MAX_COMPRESSION_RATIO = 100
#: Entries below this uncompressed size are exempt from the ratio check,
#: because tiny XML parts can have huge ratios without being dangerous.
COMPRESSION_RATIO_MIN_BYTES = 1 * 1024 * 1024
#: Largest XML part accepted for parsing (workbook, rels, shared strings, sheet).
MAX_XML_PART_BYTES = 16 * 1024 * 1024
#: Most shared-string entries accepted.
MAX_SHARED_STRINGS = 1_000_000
#: SpreadsheetML worksheet grid bounds (Excel .xlsx limits).
XLSX_MAX_ROWS = 1_048_576
XLSX_MAX_COLUMNS = 16_384

_XLSX_WORKBOOK_PART = "xl/workbook.xml"
_XLSX_RELS_PART = "xl/_rels/workbook.xml.rels"
_XLSX_SHARED_STRINGS_PART = "xl/sharedStrings.xml"
_XLSX_FIRST_SHEET_PART = "xl/worksheets/sheet1.xml"

_ALLOWED_COMPRESSION = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_AES_COMPRESSION = 99
_ENCRYPTED_FLAGS = 0x1 | 0x40
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

#: DTD/entity declarations are rejected before parsing.  The markers are
#: encoded for every byte-oriented encoding Expat accepts (plus UTF-32) so that
#: a UTF-16 XML part cannot smuggle a DTD past this check.  XML keywords are
#: case-sensitive, so only the uppercase spellings are needed.
_XML_DTD_MARKERS = tuple(
    declaration.encode(encoding)
    for declaration in ("<!DOCTYPE", "<!ENTITY")
    for encoding in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be")
)

_CELL_REF_RE = re.compile(r"([A-Za-z]{1,3})([1-9][0-9]{0,6})")
_ROW_REF_RE = re.compile(r"[1-9][0-9]{0,6}")

_TEXT_SKIPPED_TAGS = frozenset({"rPh", "phoneticPr"})


class XlsxTableError(ValueError):
    """Stable failure for unreadable, malformed, or unsafe XLSX input."""


@dataclass(frozen=True)
class _Relationship:
    rel_id: str
    rel_type: str
    target: str | None
    external: bool


class _SharedStrings:
    """Lazily parse only the shared strings table when a cell actually uses it."""

    def __init__(
        self,
        archive: zipfile.ZipFile,
        members: dict[str, zipfile.ZipInfo],
        part_name: str | None,
    ) -> None:
        self._archive = archive
        self._members = members
        self._part_name = part_name
        self._values: list[str] | None = None

    def get(self, index: int, cell_ref: str) -> str:
        values = self._values
        if values is None:
            values = self._load(cell_ref)
        if index < 0 or index >= len(values):
            raise XlsxTableError(
                f"XLSX cell {cell_ref} references shared string {index}, but "
                f"the shared string table has {len(values)} entries"
            )
        return values[index]

    def _load(self, cell_ref: str) -> list[str]:
        part = self._part_name
        if part is None:
            raise XlsxTableError(
                f"XLSX cell {cell_ref} references a shared string, but the "
                "workbook has no shared strings part"
            )
        if part not in self._members:
            raise XlsxTableError(
                f"XLSX shared strings part {_brief(part)} is missing but cell "
                f"{cell_ref} references it"
            )
        root = _read_xml_part(self._archive, self._members, part, "shared strings")
        if _local_name(root.tag) != "sst":
            raise XlsxTableError(
                f"XLSX shared strings part {_brief(part)} is not a Shared "
                "String Table document"
            )
        values: list[str] = []
        for node in root:
            if _local_name(node.tag) != "si":
                continue
            if len(values) >= MAX_SHARED_STRINGS:
                raise XlsxTableError(
                    "XLSX shared string table exceeds the shared string cap of "
                    f"{MAX_SHARED_STRINGS} entries"
                )
            values.append(_rich_text(node))
        self._values = values
        return values


def parse_xlsx_table(
    data: bytes,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_columns: int = DEFAULT_MAX_COLUMNS,
) -> dict[str, Any]:
    """Parse the first worksheet of an ``.xlsx``/``.xlsm`` byte string.

    ``max_rows`` limits data rows (excluding the header); ``max_columns``
    limits the highest column with a non-empty cell.  Exceeding a cap raises
    :class:`XlsxTableError` (a ``ValueError``) whose message names the cap.
    See the module docstring for the returned keys, cell semantics, and the
    fixed safety limits.  Any malformed, encrypted, or oversized input also
    raises :class:`XlsxTableError` with a stable message.  ``data`` may be
    ``bytes``, ``bytearray``, or ``memoryview`` and is never modified.
    """

    if isinstance(data, memoryview):
        try:
            payload = data.tobytes()
        except (TypeError, ValueError) as error:
            raise XlsxTableError("XLSX data must be a byte buffer") from error
    elif isinstance(data, bytearray):
        payload = bytes(data)
    elif isinstance(data, bytes):
        payload = data
    else:
        raise XlsxTableError("XLSX data must be bytes")

    max_rows = _check_cap("max_rows", max_rows)
    max_columns = _check_cap("max_columns", max_columns)
    if len(payload) > MAX_XLSX_BYTES:
        raise XlsxTableError(
            f"XLSX data is {len(payload)} bytes, above the {MAX_XLSX_BYTES}-byte "
            "input cap"
        )
    if not payload:
        raise XlsxTableError("XLSX data is empty")
    if payload.startswith(_OLE_MAGIC):
        raise XlsxTableError(
            "XLSX data is an OLE compound file (a legacy .xls workbook or an "
            "encrypted XLSX); only unencrypted .xlsx/.xlsm ZIP packages are "
            "supported"
        )
    try:
        return _parse_package(payload, max_rows=max_rows, max_columns=max_columns)
    except XlsxTableError:
        raise
    except Exception as error:  # noqa: BLE001 - never leak parser exceptions
        raise XlsxTableError(
            "XLSX workbook could not be read (corrupt archive or unsupported "
            "XML structure)"
        ) from error


# ---------------------------------------------------------------------------
# Package and archive layer


def _check_cap(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise XlsxTableError(f"{name} must be a non-negative integer")
    return value


def _brief(value: object, limit: int = 60) -> str:
    """Return a bounded ``repr`` for use in stable error messages."""

    text = str(value)
    if len(text) > limit:
        text = text[:limit] + "..."
    return repr(text)


def _parse_package(
    payload: bytes, *, max_rows: int, max_columns: int
) -> dict[str, Any]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except (zipfile.BadZipFile, zipfile.LargeZipFile) as error:
        raise XlsxTableError("XLSX data is not a valid ZIP archive") from error
    with archive:
        members = _inspect_archive(archive)
        workbook = _read_xml_part(
            archive, members, _XLSX_WORKBOOK_PART, "workbook"
        )
        if _local_name(workbook.tag) != "workbook":
            raise XlsxTableError(
                "XLSX workbook part is not a Workbook document"
            )
        sheet_nodes = _workbook_sheet_nodes(workbook)
        if not sheet_nodes:
            raise XlsxTableError(
                "XLSX workbook is empty: it contains no worksheets"
            )
        first_sheet = sheet_nodes[0]
        sheet_name = first_sheet.attrib.get("name", "")
        sheet_rel_id = _relationship_id(first_sheet)
        relationships = _load_relationships(archive, members)
        sheet_part = _resolve_first_worksheet(
            members, relationships, sheet_name, sheet_rel_id
        )
        shared_target = _resolve_shared_strings_target(members, relationships)
        worksheet = _read_xml_part(
            archive, members, sheet_part, "first worksheet"
        )
        if _local_name(worksheet.tag) != "worksheet":
            raise XlsxTableError(
                f"XLSX first sheet {_brief(sheet_name)} is not a Worksheet "
                "document"
            )
        shared = _SharedStrings(archive, members, shared_target)
        header, rows, blank, header_row, row_numbers = _read_worksheet(
            worksheet,
            sheet_name=sheet_name,
            shared=shared,
            max_rows=max_rows,
            max_columns=max_columns,
        )
        return {
            "header": header,
            "rows": rows,
            "blank": blank,
            "sheet": sheet_name,
            "sheet_count": len(sheet_nodes),
            "header_row": header_row,
            "row_numbers": row_numbers,
        }


def _inspect_archive(
    archive: zipfile.ZipFile,
) -> dict[str, zipfile.ZipInfo]:
    infos = archive.infolist()
    if len(infos) > MAX_ZIP_MEMBERS:
        raise XlsxTableError(
            f"XLSX archive has {len(infos)} members, above the "
            f"{MAX_ZIP_MEMBERS}-member cap"
        )
    members: dict[str, zipfile.ZipInfo] = {}
    total = 0
    for info in infos:
        name = info.filename
        if name in members:
            raise XlsxTableError(
                f"XLSX archive contains duplicate member {_brief(name)}"
            )
        members[name] = info
        if info.flag_bits & _ENCRYPTED_FLAGS:
            raise XlsxTableError(
                f"XLSX ZIP entry {_brief(name)} is encrypted; encrypted "
                "workbooks are not supported"
            )
        if info.compress_type == _AES_COMPRESSION:
            raise XlsxTableError(
                f"XLSX ZIP entry {_brief(name)} uses AES encryption; encrypted "
                "workbooks are not supported"
            )
        if info.compress_type not in _ALLOWED_COMPRESSION:
            raise XlsxTableError(
                f"XLSX ZIP entry {_brief(name)} uses unsupported compression "
                f"method {info.compress_type}; only stored and deflate entries "
                "are supported"
            )
        if info.file_size > MAX_ZIP_ENTRY_BYTES:
            raise XlsxTableError(
                f"XLSX ZIP entry {_brief(name)} declares {info.file_size} "
                f"uncompressed bytes, above the {MAX_ZIP_ENTRY_BYTES}-byte "
                "entry cap"
            )
        if info.file_size >= COMPRESSION_RATIO_MIN_BYTES:
            compressed = info.compress_size if info.compress_size > 0 else 1
            if info.file_size > compressed * MAX_COMPRESSION_RATIO:
                raise XlsxTableError(
                    f"XLSX ZIP entry {_brief(name)} compression ratio exceeds "
                    f"the {MAX_COMPRESSION_RATIO}:1 cap"
                )
        total += info.file_size
        if total > MAX_ZIP_TOTAL_BYTES:
            raise XlsxTableError(
                f"XLSX archive declares {total} uncompressed bytes across its "
                f"entries, above the {MAX_ZIP_TOTAL_BYTES}-byte total cap"
            )
    return members


def _read_xml_part(
    archive: zipfile.ZipFile,
    members: dict[str, zipfile.ZipInfo],
    part_name: str,
    label: str,
) -> ET.Element:
    info = members.get(part_name)
    if info is None:
        raise XlsxTableError(
            f"XLSX {label} part {_brief(part_name)} is missing"
        )
    if info.file_size > MAX_XML_PART_BYTES:
        raise XlsxTableError(
            f"XLSX XML part {_brief(part_name)} declares {info.file_size} "
            f"bytes, above the {MAX_XML_PART_BYTES}-byte XML part cap"
        )
    limit = MAX_XML_PART_BYTES
    # Do not decompress more than the declared size (plus one byte to detect
    # a member whose real payload is larger than its directory entry claims).
    allowed = min(limit, info.file_size)
    try:
        with archive.open(info, "r") as stream:
            chunk = stream.read(allowed + 1)
    except Exception as error:  # noqa: BLE001 - zip/libz errors vary by version
        raise XlsxTableError(
            f"XLSX XML part {_brief(part_name)} could not be read from the "
            "archive"
        ) from error
    if len(chunk) > limit:
        raise XlsxTableError(
            f"XLSX XML part {_brief(part_name)} exceeds the "
            f"{MAX_XML_PART_BYTES}-byte XML part cap"
        )
    if len(chunk) != info.file_size:
        raise XlsxTableError(
            f"XLSX XML part {_brief(part_name)} is truncated or does not match "
            "its declared size"
        )
    if any(marker in chunk for marker in _XML_DTD_MARKERS):
        raise XlsxTableError(
            f"XLSX XML part {_brief(part_name)} contains a DOCTYPE or ENTITY "
            "declaration, which is not allowed"
        )
    try:
        return ET.fromstring(chunk)
    except (ET.ParseError, LookupError, ValueError) as error:
        raise XlsxTableError(
            f"XLSX XML part {_brief(part_name)} is not well-formed XML"
        ) from error


# ---------------------------------------------------------------------------
# Workbook relationships


def _load_relationships(
    archive: zipfile.ZipFile,
    members: dict[str, zipfile.ZipInfo],
) -> list[_Relationship]:
    if _XLSX_RELS_PART not in members:
        return []
    root = _read_xml_part(
        archive, members, _XLSX_RELS_PART, "workbook relationships"
    )
    if _local_name(root.tag) != "Relationships":
        raise XlsxTableError(
            "XLSX workbook relationships part is not a Relationships document"
        )
    relationships: list[_Relationship] = []
    seen_ids: set[str] = set()
    for node in root:
        if _local_name(node.tag) != "Relationship":
            continue
        rel_id = node.attrib.get("Id", "")
        if rel_id:
            if rel_id in seen_ids:
                raise XlsxTableError(
                    f"XLSX workbook relationships repeat Id {_brief(rel_id)}"
                )
            seen_ids.add(rel_id)
        external = (
            node.attrib.get("TargetMode", "").strip().lower() == "external"
        )
        target = None
        if not external:
            target = _resolve_relationship_target(
                node.attrib.get("Target", ""), rel_id
            )
        relationships.append(
            _Relationship(
                rel_id=rel_id,
                rel_type=node.attrib.get("Type", ""),
                target=target,
                external=external,
            )
        )
    return relationships


def _resolve_relationship_target(target: str, rel_id: str) -> str:
    value = target.strip()
    if not value or "\\" in value or "\x00" in value:
        raise XlsxTableError(
            f"XLSX workbook relationship {_brief(rel_id)} has an invalid target"
        )
    if value.startswith("/"):
        path = posixpath.normpath(value.lstrip("/"))
    else:
        path = posixpath.normpath(posixpath.join("xl", value))
    if (
        not path
        or path in (".", "..")
        or path.startswith("../")
        or path.startswith("/")
    ):
        raise XlsxTableError(
            f"XLSX workbook relationship {_brief(rel_id)} targets a part "
            "outside the package"
        )
    return path


def _find_relationship(
    relationships: list[_Relationship], rel_id: str
) -> _Relationship | None:
    for relationship in relationships:
        if relationship.rel_id == rel_id:
            return relationship
    return None


def _resolve_first_worksheet(
    members: dict[str, zipfile.ZipInfo],
    relationships: list[_Relationship],
    sheet_name: str,
    rel_id: str,
) -> str:
    if rel_id:
        relationship = _find_relationship(relationships, rel_id)
        if relationship is not None:
            if relationship.external:
                raise XlsxTableError(
                    f"XLSX first sheet {_brief(sheet_name)} is linked to an "
                    "external workbook; external sheets are not supported"
                )
            target = relationship.target or ""
            if target not in members:
                raise XlsxTableError(
                    f"XLSX first worksheet part {_brief(target)} is missing"
                )
            return target
    for relationship in relationships:
        if relationship.external:
            continue
        if not relationship.rel_type.endswith("/worksheet"):
            continue
        if relationship.target and relationship.target in members:
            return relationship.target
    if _XLSX_FIRST_SHEET_PART in members:
        return _XLSX_FIRST_SHEET_PART
    raise XlsxTableError(
        f"XLSX first sheet {_brief(sheet_name)} has no readable worksheet part"
    )


def _resolve_shared_strings_target(
    members: dict[str, zipfile.ZipInfo],
    relationships: list[_Relationship],
) -> str | None:
    for relationship in relationships:
        if not relationship.rel_type.endswith("/sharedStrings"):
            continue
        if relationship.external:
            raise XlsxTableError(
                "XLSX shared strings relationship is external; external "
                "shared strings are not supported"
            )
        if relationship.target is None:
            raise XlsxTableError(
                "XLSX shared strings relationship has an invalid target"
            )
        return relationship.target
    if _XLSX_SHARED_STRINGS_PART in members:
        return _XLSX_SHARED_STRINGS_PART
    return None


# ---------------------------------------------------------------------------
# Worksheet layer


def _workbook_sheet_nodes(workbook: ET.Element) -> list[ET.Element]:
    sheets = _first_child(workbook, "sheets")
    if sheets is None:
        return []
    return [child for child in sheets if _local_name(child.tag) == "sheet"]


def _relationship_id(node: ET.Element) -> str:
    for key, value in node.attrib.items():
        namespace = key[1:].split("}", 1)[0] if key.startswith("{") else ""
        if _local_name(key) == "id" and namespace.endswith("/relationships"):
            return value
    return node.attrib.get("id", "")


def _read_worksheet(
    worksheet: ET.Element,
    *,
    sheet_name: str,
    shared: _SharedStrings,
    max_rows: int,
    max_columns: int,
) -> tuple[list[str], list[list[str]], int, int, list[int]]:
    sheet_data = _first_child(worksheet, "sheetData")
    records: list[tuple[int, list[str]]] = []
    blank = 0
    last_row = 0
    if sheet_data is not None:
        for row_node in sheet_data:
            if _local_name(row_node.tag) != "row":
                continue
            row_index = _row_number(row_node.attrib.get("r"), last_row)
            if row_index <= last_row:
                raise XlsxTableError(
                    f"XLSX worksheet {_brief(sheet_name)} has row {row_index} "
                    "out of ascending order"
                )
            blank += row_index - last_row - 1
            last_row = row_index
            values: dict[int, str] = {}
            column = 0
            for cell_node in row_node:
                if _local_name(cell_node.tag) != "c":
                    continue
                raw_ref = cell_node.attrib.get("r")
                if raw_ref is None:
                    column += 1
                    if column > XLSX_MAX_COLUMNS:
                        raise XlsxTableError(
                            f"XLSX worksheet {_brief(sheet_name)} has more than "
                            f"{XLSX_MAX_COLUMNS} columns in row {row_index}"
                        )
                else:
                    column = _parse_cell_column(raw_ref)
                cell_ref = f"{_column_letters(column)}{row_index}"
                value = _cell_text(cell_node, shared, cell_ref)
                if value == "":
                    continue
                if column > max_columns:
                    raise XlsxTableError(
                        f"XLSX worksheet {_brief(sheet_name)} exceeds the "
                        f"max_columns cap of {max_columns} (cell {cell_ref} has "
                        "data)"
                    )
                values[column] = value
            if not values:
                blank += 1
                continue
            if records and len(records) - 1 >= max_rows:
                raise XlsxTableError(
                    f"XLSX worksheet {_brief(sheet_name)} exceeds the max_rows "
                    f"cap of {max_rows} (more than {max_rows} data rows)"
                )
            width = max(values)
            records.append(
                (row_index, [values.get(col, "") for col in range(1, width + 1)])
            )
    if not records:
        raise XlsxTableError(
            f"XLSX first worksheet {_brief(sheet_name)} is empty: it has no "
            "non-empty rows"
        )
    header_row, header_values = records[0]
    width = max(len(values) for _, values in records)
    header = header_values + [""] * (width - len(header_values))
    rows: list[list[str]] = []
    row_numbers: list[int] = []
    for row_index, values in records[1:]:
        rows.append(values + [""] * (width - len(values)))
        row_numbers.append(row_index)
    return header, rows, blank, header_row, row_numbers


def _row_number(raw: str | None, previous: int) -> int:
    if raw is None:
        index = previous + 1
        if index > XLSX_MAX_ROWS:
            raise XlsxTableError(
                f"XLSX worksheet has more than {XLSX_MAX_ROWS} rows, outside "
                "the worksheet grid"
            )
        return index
    text = raw.strip()
    if not _ROW_REF_RE.fullmatch(text):
        raise XlsxTableError(f"XLSX row reference {_brief(raw)} is invalid")
    index = int(text)
    if index > XLSX_MAX_ROWS:
        raise XlsxTableError(
            f"XLSX row reference {_brief(raw)} is outside the worksheet grid "
            f"(1-{XLSX_MAX_ROWS})"
        )
    return index


def _parse_cell_column(raw: str) -> int:
    text = raw.strip()
    match = _CELL_REF_RE.fullmatch(text)
    if match is None:
        raise XlsxTableError(f"XLSX cell reference {_brief(raw)} is invalid")
    column = _column_index(match.group(1))
    row = int(match.group(2))
    if column > XLSX_MAX_COLUMNS or row > XLSX_MAX_ROWS:
        raise XlsxTableError(
            f"XLSX cell reference {_brief(raw)} is outside the worksheet grid"
        )
    return column


def _cell_text(
    cell: ET.Element, shared: _SharedStrings, cell_ref: str
) -> str:
    cell_type = cell.attrib.get("t", "")
    if cell_type == "inlineStr":
        inline = _first_child(cell, "is")
        if inline is None:
            return ""
        return _rich_text(inline)
    value_node = _first_child(cell, "v")
    raw = value_node.text if value_node is not None and value_node.text else ""
    if cell_type == "s":
        token = raw.strip()
        if not token:
            return ""
        if not (token.isascii() and token.isdigit()):
            raise XlsxTableError(
                f"XLSX cell {cell_ref} has invalid shared string index "
                f"{_brief(raw)}"
            )
        try:
            index = int(token)
        except ValueError:
            # Extremely long digit strings hit Python's integer-string limit.
            raise XlsxTableError(
                f"XLSX cell {cell_ref} has invalid shared string index "
                f"{_brief(raw)}"
            ) from None
        return shared.get(index, cell_ref)
    if cell_type == "b":
        token = raw.strip().casefold()
        if token in ("1", "true"):
            return "TRUE"
        if token in ("0", "false"):
            return "FALSE"
        return raw
    # Numbers, cached formula strings (t="str"), errors (t="e"), ISO dates
    # (t="d"), and unknown types keep their raw cached text unchanged.
    return raw


# ---------------------------------------------------------------------------
# XML and cell-reference helpers


def _local_name(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _first_child(node: ET.Element, name: str) -> ET.Element | None:
    for child in node:
        if _local_name(child.tag) == name:
            return child
    return None


def _rich_text(root: ET.Element) -> str:
    """Join all ``<t>`` runs under ``<si>``/``<is>``, skipping phonetic runs."""

    pieces: list[str] = []
    stack = [root]
    while stack:
        node = stack.pop()
        name = _local_name(node.tag)
        if name in _TEXT_SKIPPED_TAGS:
            continue
        if name == "t":
            pieces.append(node.text or "")
            continue
        for child in reversed(list(node)):
            stack.append(child)
    return "".join(pieces)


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
