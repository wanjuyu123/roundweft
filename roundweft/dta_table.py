"""Safe, stdlib-only reading of Stata ``.dta`` table files (formats 117 and 118).

Basic mode and research-history code need to turn a Stata dataset into a plain
table without third-party packages and without trusting the blob.  This module
is a restricted, bounded reader for the XML-framed Stata formats 117 (Stata 13)
and 118 (Stata 14 through 19).  It is deliberately independent of
:mod:`roundweft.locators`: locators only check that cells exist, while this
reader parses a complete table with stable failures.

Layout was implemented from StataCorp's official format descriptions
(``https://www.stata.com/help.cgi?dta_117`` for 117 and
``https://www.stata.com/help.cgi?dta`` for 118) and cross-checked against
Stata-written files.  Some real-world deviations are handled on purpose:

* Stata 13 (117) writes ``variable_labels`` in the file map as ``0``; intermediate
  map entries other than those the reader uses are therefore not validated.
* Stata writes a trailing newline after ``</stata_dta>``; trailing ASCII
  whitespace after that marker is tolerated, while the recorded end-of-file map
  entry still has to point immediately after ``</stata_dta>``.
* In 117 the variable-label field is documented as 81 bytes but the reader never
  touches it, so either layout is accepted.

Public API
----------
``parse_dta_table(data, *, max_rows=200_000, max_columns=1_000)`` returns::

    {
        "header": list[str],          # variable names from <varnames>
        "rows": list[list[str]],      # N observations, one cell per variable
        "blank": 0,                   # .dta has no physical blank rows
        "format": "dta",
        "version": 117 | 118,         # value of <release>
        "release": 117 | 118,         # same value, explicit metadata key
        "byteorder": "LSF" | "MSF",
        "row_numbers": list[int],     # 1..N, one per observation
    }

``row_numbers`` are 1-based observation numbers (Stata's ``_n``).  A Stata
dataset has no physical text lines, so these observation numbers are the
honest row identifiers for evidence locators; they always pair positionally
with ``rows`` (``len(row_numbers) == len(rows)``).  ``data`` may be ``bytes``,
``bytearray``, or ``memoryview`` and is never modified.

Supported content
-----------------
* LSF and MSF byte order for every multi-byte field (header counts, map
  offsets, type codes, numeric data, strL ``(v, o)`` references and GSO
  headers).
* Numeric types ``byte`` (1-byte signed), ``int`` (2-byte signed), ``long``
  (4-byte signed), ``float`` (4-byte IEEE) and ``double`` (8-byte IEEE).
* Fixed strings ``str1`` through ``str2045`` (the full type range of formats
  117/118; the task only required up to ``str244``).  A value ends at its first
  binary NUL; leading and trailing blanks are significant and preserved.
  Full-width values without a NUL terminator are supported.
* ``strL`` values through the 8-byte ``(v, o)`` reference and the ``<strls>``
  GSO table, including cross-linked references where several cells share one
  earlier GSO.  Text GSOs (type 130, trailing NUL required) are decoded.
  Binary GSOs (type 129) are returned only when their bytes are valid UTF-8;
  other binary payloads raise :class:`DtaTableError` because a binary string
  cannot be represented faithfully in the string table.  Text GSOs with a
  missing NUL terminator, unknown GSO types, duplicate definitions, and
  references to undefined GSOs are rejected.
* Missing values: numeric codes for ``.`` and ``.a`` ... ``.z`` become ``""``
  (empty string), as do empty strings and empty strL values.  For the integer
  types a missing code is any value above the largest nonmissing value
  (``byte`` > 100, ``int`` > 32740, ``long`` > 2147483620); for ``float`` the
  positive IEEE bit patterns from ``0x7f000000`` upward are missing, and for
  ``double`` those from ``0x7fe0000000000000`` upward (which covers ``.``,
  ``.a`` ... ``.z`` and all larger positive values the format calls missing).
  Value labels and display formats are not applied: numeric cells stay numeric
  codes, and a literal ``"."`` in a string column stays ``"."``.

Cell formatting
---------------
Every non-missing cell is a string:

* integer types: base-10 integer text (``-127`` ... ``2147483620``);
* ``double``: Python's shortest round-trip ``repr`` (``3.25``, ``0.1``,
  ``0.3333333333333333``, ``1e+16``);
* ``float``: widened to Python float and rendered with the fewest decimal
  places that round-trips to the same 32-bit value (``float32(0.1)`` displays
  ``"0.1"`` rather than ``"0.10000000149011612"``; ``float32(1/3)`` displays
  ``"0.33333334"``).  Integral values keep a ``.0`` suffix and magnitudes at or
  above ``1e16`` (or below ``1e-4``) use scientific notation.  Non-finite
  results from malformed data are shown as ``nan``/``inf``/``-inf``;
* strings: exact text, with no trimming.

Encodings
---------
Format 118 strings are UTF-8 and are decoded strictly; invalid UTF-8 raises
:class:`DtaTableError`.  Format 117 is documented as ASCII.  For compatibility
with files Stata or other tools saved with UTF-8 bytes, 117 text is decoded as
UTF-8 when the bytes are valid and falls back to Latin-1 otherwise.  Other
legacy code pages (for example GB18030) are not detected and will appear as
Latin-1 text in 117 files; format 118 has no such ambiguity.

Limits and validation
---------------------
``max_rows`` caps observations (``N``) and ``max_columns`` caps variables
(``K``); both are checked from the header before the variable, data or strL
sections are decoded.  Exceeding a cap raises :class:`DtaTableError` naming the
cap.  The default caps (200,000 rows and 1,000 columns) match the surrounding
Basic-mode table limits; this module intentionally has no separate input-byte
cap because the caller already holds the blob.

All structural failures raise :class:`DtaTableError`, a ``ValueError``
subclass, with a deterministic message: unsupported versions, missing or
malformed markers, truncated headers or sections, map entries outside the
file or out of order, overlapping sections, variable-count or observation-count
inconsistencies, unexpected trailing data, invalid type codes, unterminated
variable names, invalid UTF-8 in 118, and malformed strL records.  No read is
performed outside the supplied buffer, and a broad guard converts any
unexpected parser exception into :class:`DtaTableError` rather than leaking
``struct.error``/``IndexError``.

Not supported / deliberately ignored
------------------------------------
* Legacy binary formats 114, 115, 116 and earlier are rejected with a clear
  unsupported-version error; formats 119, 120 and 121 are also rejected by
  version.  Only 117 and 118 are parsed.
* Dataset label, timestamp, display formats, value-label names/definitions,
  characteristics, variable labels and sort order are skipped, not returned.
* No value-label decoding, date conversion, or encoding guessing for legacy
  code pages is attempted.  The reader is read-only and makes no network or
  filesystem access.
"""

from __future__ import annotations

import math
import struct
from typing import Any

__all__ = [
    "DEFAULT_MAX_COLUMNS",
    "DEFAULT_MAX_ROWS",
    "DtaTableError",
    "SUPPORTED_VERSIONS",
    "parse_dta_table",
]

#: Default observation (row) cap.
DEFAULT_MAX_ROWS = 200_000
#: Default variable (column) cap.
DEFAULT_MAX_COLUMNS = 1_000
#: XML-framed Stata formats this reader understands.
SUPPORTED_VERSIONS = (117, 118)

_MAGIC = b"<stata_dta>"
_CLOSE_TAG = b"</stata_dta>"
_MAP_ENTRIES = 14
_MAP_BYTES = _MAP_ENTRIES * 8

_TYPES_OPEN = b"<variable_types>"
_TYPES_CLOSE = b"</variable_types>"
_VARNAMES_OPEN = b"<varnames>"
_VARNAMES_CLOSE = b"</varnames>"
_DATA_OPEN = b"<data>"
_DATA_CLOSE = b"</data>"
_STRLS_OPEN = b"<strls>"
_STRLS_CLOSE = b"</strls>"
_VALUE_LABELS_OPEN = b"<value_labels>"

#: The 14 file-map positions, in spec order.  Only the entries used for safe
#: random access and layout checks are validated; Stata 13 writes 0 for
#: ``variable_labels`` (index 7), so unused intermediate entries are ignored.
_MAP_LABELS = (
    "the <stata_dta> start",
    "the <map> marker",
    "the <variable_types> marker",
    "the <varnames> marker",
    "the <sortlist> marker",
    "the <formats> marker",
    "the <value_label_names> marker",
    "the <variable_labels> marker",
    "the <characteristics> marker",
    "the <data> marker",
    "the <strls> marker",
    "the <value_labels> marker",
    "the </stata_dta> marker",
    "end-of-file",
)
_REQUIRED_MAP_ENTRIES = (0, 1, 2, 3, 4, 9, 10, 11, 12, 13)

_STRL_TYPE = 32768
_STR_MAX_WIDTH = 2045
_NUMERIC_TYPES = {
    65530: ("byte", 1, "b"),
    65529: ("int", 2, "h"),
    65528: ("long", 4, "i"),
    65527: ("float", 4, "f"),
    65526: ("double", 8, "d"),
}

# Upper bounds for non-missing integer values; anything above is a missing code.
_BYTE_MAX = 100
_INT_MAX = 32740
_LONG_MAX = 2147483620

# Positive IEEE bit patterns treated as missing by Stata.  For float these are
# the finite values 1.7014118e38 and above (including . and .a-.z); for double
# they are 8.98846567431158e307 and above.
_FLOAT_MISSING_MIN = 0x7F000000
_DOUBLE_MISSING_MIN = 0x7FE0000000000000
_FLOAT_MAX_BITS = 0x7FFFFFFF
_DOUBLE_MAX_BITS = 0x7FFFFFFFFFFFFFFF

# Versions 102-116 use a binary header whose first byte is the format number.
_LEGACY_BINARY_VERSIONS = frozenset(
    {102, 103, 104, 105, 108, 110, 111, 113, 114, 115, 116}
)

_TRAILING_WHITESPACE = b" \t\r\n"


class DtaTableError(ValueError):
    """Stable failure for unreadable, malformed, or unsupported Stata .dta data."""


# ---------------------------------------------------------------------------
# Public entry point


def parse_dta_table(
    data: bytes,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_columns: int = DEFAULT_MAX_COLUMNS,
) -> dict[str, Any]:
    """Parse a Stata ``.dta`` blob (formats 117/118) into header and rows.

    ``max_rows`` caps observations and ``max_columns`` caps variables; exceeding
    either raises :class:`DtaTableError` naming the cap.  See the module
    docstring for supported storage types, missing-value handling, cell
    formatting, encodings, and limitations.  Every malformed, truncated,
    inconsistent, or unsupported input raises :class:`DtaTableError` (a
    ``ValueError``) with a stable message.
    """

    payload = _coerce_payload(data)
    max_rows = _check_cap("max_rows", max_rows)
    max_columns = _check_cap("max_columns", max_columns)
    try:
        return _parse_payload(payload, max_rows=max_rows, max_columns=max_columns)
    except DtaTableError:
        raise
    except Exception as error:  # noqa: BLE001 - never leak parser exceptions
        raise DtaTableError(
            "Stata dta file could not be read (corrupt or unsupported structure)"
        ) from error


def _coerce_payload(data: Any) -> bytes:
    if isinstance(data, memoryview):
        try:
            return data.tobytes()
        except (TypeError, ValueError) as error:
            raise DtaTableError("Stata dta data must be a byte buffer") from error
    if isinstance(data, bytearray):
        return bytes(data)
    if isinstance(data, bytes):
        return data
    raise DtaTableError("Stata dta data must be bytes")


def _check_cap(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise DtaTableError(f"{name} must be a non-negative integer")
    return value


def _parse_payload(
    payload: bytes, *, max_rows: int, max_columns: int
) -> dict[str, Any]:
    _require_magic(payload)
    cursor = _Cursor(payload)
    version, byteorder, order, nvars, nobs = _read_header(cursor)

    if nvars > max_columns:
        raise DtaTableError(
            f"Stata dta has {nvars} variables, above the {max_columns}-column cap "
            f"(max_columns={max_columns})"
        )
    if nobs > max_rows:
        raise DtaTableError(
            f"Stata dta has {nobs} observations, above the {max_rows}-row cap "
            f"(max_rows={max_rows})"
        )

    offsets, map_pos, map_end = _read_map(cursor, version, order)
    _validate_map(payload, offsets, map_pos, map_end)

    descriptors = _read_variable_types(payload, offsets, order, nvars)
    names = _read_varnames(payload, offsets, version, nvars)
    names_end = offsets[4]
    data_start, data_end, strls_start, strls_end = _validate_sections(
        payload, offsets, names_end
    )

    record_size = sum(size for _, size, _ in descriptors)
    expected_data = nobs * record_size
    actual_data = data_end - data_start
    if actual_data != expected_data:
        raise DtaTableError(
            "Stata dta data size mismatch: "
            f"{nobs} observations x {record_size} bytes per observation "
            f"= {expected_data} bytes, but the <data> region holds {actual_data} bytes"
        )

    gso_table = _read_gso_table(
        payload,
        strls_start,
        strls_end,
        version=version,
        order=order,
        descriptors=descriptors,
        nobs=nobs,
    )
    rows = _read_rows(
        payload,
        data_start,
        nobs=nobs,
        descriptors=descriptors,
        version=version,
        order=order,
        names=names,
        gso_table=gso_table,
    )
    return {
        "header": names,
        "rows": rows,
        "blank": 0,
        "format": "dta",
        "version": version,
        "release": version,
        "byteorder": byteorder,
        "row_numbers": list(range(1, nobs + 1)),
    }


# ---------------------------------------------------------------------------
# Header and file map


def _require_magic(payload: bytes) -> None:
    if not payload:
        raise DtaTableError("Stata dta data is empty")
    if payload.startswith(_MAGIC):
        return
    if len(payload) < len(_MAGIC) and _MAGIC.startswith(payload):
        raise DtaTableError(
            "truncated Stata dta file: incomplete <stata_dta> start marker"
        )
    lead = payload[0]
    if lead in _LEGACY_BINARY_VERSIONS:
        raise DtaTableError(
            f"unsupported Stata dta version {lead}: legacy binary formats "
            "(114, 115, 116 and earlier) are not supported; only the "
            "XML-framed formats 117 and 118 are parsed"
        )
    raise DtaTableError(
        "not a Stata .dta file: missing the <stata_dta> start marker"
    )


class _Cursor:
    """Bounded sequential reader for the textual header region."""

    __slots__ = ("data", "pos")

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def read(self, count: int, what: str) -> bytes:
        end = self.pos + count
        if count < 0 or end > len(self.data):
            remaining = len(self.data) - self.pos
            raise DtaTableError(
                f"truncated Stata dta file: needed {count} byte(s) for {what} "
                f"at offset {self.pos}, but only {remaining} remain"
            )
        chunk = self.data[self.pos : end]
        self.pos = end
        return chunk

    def expect(self, marker: bytes, what: str) -> None:
        start = self.pos
        actual = self.read(len(marker), what)
        if actual != marker:
            raise DtaTableError(
                f"malformed Stata dta file: expected {what} ({marker!r}) at "
                f"offset {start}, found {actual!r}"
            )


def _read_header(
    cursor: _Cursor,
) -> tuple[int, str, str, int, int]:
    """Read ``<stata_dta>...<N>`` and return release, byteorder, order, K, N."""

    cursor.expect(_MAGIC, "the <stata_dta> start marker")
    cursor.expect(b"<header><release>", "the <header><release> marker")
    release_raw = cursor.read(3, "the <release> version")
    cursor.expect(b"</release>", "the </release> marker")
    if not release_raw.isdigit():
        raise DtaTableError(
            f"malformed Stata dta header: release {release_raw!r} is not a "
            "three-digit format version"
        )
    version = int(release_raw)
    if version not in SUPPORTED_VERSIONS:
        raise DtaTableError(
            f"unsupported Stata dta version {version}: only formats 117 and 118 "
            "are supported (legacy 114/115/116 and formats 119/120/121 are not)"
        )

    cursor.expect(b"<byteorder>", "the <byteorder> marker")
    byteorder_raw = cursor.read(3, "the byteorder")
    cursor.expect(b"</byteorder>", "the </byteorder> marker")
    if byteorder_raw == b"LSF":
        byteorder, order = "LSF", "<"
    elif byteorder_raw == b"MSF":
        byteorder, order = "MSF", ">"
    else:
        raise DtaTableError(
            "malformed Stata dta header: byteorder must be LSF or MSF, found "
            f"{byteorder_raw!r}"
        )

    endian = "little" if order == "<" else "big"
    cursor.expect(b"<K>", "the <K> marker")
    nvars = int.from_bytes(cursor.read(2, "the variable count K"), endian)
    cursor.expect(b"</K><N>", "the </K><N> markers")
    nobs_width = 4 if version == 117 else 8
    nobs = int.from_bytes(
        cursor.read(nobs_width, "the observation count N"), endian
    )
    cursor.expect(b"</N><label>", "the </N><label> markers")
    return version, byteorder, order, nvars, nobs


def _read_map(
    cursor: _Cursor, version: int, order: str
) -> tuple[list[int], int, int]:
    """Read label, timestamp, and the 14-offset map; return offsets and positions."""

    endian = "little" if order == "<" else "big"
    label_width = 1 if version == 117 else 2
    label_len = int.from_bytes(
        cursor.read(label_width, "the dataset label length"), endian
    )
    cursor.read(label_len, "the dataset label")
    cursor.expect(b"</label><timestamp>", "the </label><timestamp> marker")
    timestamp_len = cursor.read(1, "the timestamp length")[0]
    cursor.read(timestamp_len, "the timestamp")
    cursor.expect(b"</timestamp></header>", "the </timestamp></header> marker")

    map_pos = cursor.pos
    cursor.expect(b"<map>", "the <map> marker")
    map_payload = cursor.read(_MAP_BYTES, "the file map")
    offsets = [
        int.from_bytes(map_payload[index * 8 : (index + 1) * 8], endian)
        for index in range(_MAP_ENTRIES)
    ]
    cursor.expect(b"</map>", "the </map> marker")
    return offsets, map_pos, cursor.pos


def _validate_map(
    payload: bytes, offsets: list[int], map_pos: int, map_end: int
) -> None:
    size = len(payload)
    for index in _REQUIRED_MAP_ENTRIES:
        value = offsets[index]
        if value > size:
            raise DtaTableError(
                f"malformed Stata dta file map: offset for "
                f"{_MAP_LABELS[index]} is {value}, beyond the {size}-byte file"
            )
    if offsets[0] != 0:
        raise DtaTableError(
            "malformed Stata dta file map: the <stata_dta> offset must be 0, "
            f"found {offsets[0]}"
        )
    if offsets[1] != map_pos:
        raise DtaTableError(
            "malformed Stata dta file map: the <map> offset "
            f"{offsets[1]} does not match its actual position {map_pos}"
        )
    if offsets[2] != map_end:
        raise DtaTableError(
            "malformed Stata dta file map: the <variable_types> offset "
            f"{offsets[2]} does not immediately follow </map> at {map_end}"
        )


# ---------------------------------------------------------------------------
# Variable metadata


def _expect_at(payload: bytes, pos: int, marker: bytes, what: str) -> None:
    if pos < 0 or pos + len(marker) > len(payload):
        raise DtaTableError(
            f"malformed Stata dta file: {what} marker at offset {pos} is "
            f"outside the {len(payload)}-byte file"
        )
    actual = payload[pos : pos + len(marker)]
    if actual != marker:
        raise DtaTableError(
            f"malformed Stata dta file: expected {what} ({marker!r}) at offset "
            f"{pos}, found {actual!r}"
        )


def _read_variable_types(
    payload: bytes, offsets: list[int], order: str, nvars: int
) -> list[tuple[str, int, str]]:
    endian = "little" if order == "<" else "big"
    start = offsets[2]
    _expect_at(payload, start, _TYPES_OPEN, "<variable_types>")
    content = start + len(_TYPES_OPEN)
    end = content + 2 * nvars
    close_end = end + len(_TYPES_CLOSE)
    if close_end > len(payload):
        raise DtaTableError(
            "truncated Stata dta file: the <variable_types> section ends "
            f"beyond the {len(payload)}-byte file"
        )
    if payload[end:close_end] != _TYPES_CLOSE:
        raise DtaTableError(
            f"malformed Stata dta file: expected </variable_types> at offset "
            f"{end}, found {payload[end:close_end]!r} (K={nvars})"
        )
    if offsets[3] != close_end:
        raise DtaTableError(
            "malformed Stata dta file map: the <varnames> offset "
            f"{offsets[3]} does not immediately follow </variable_types> at {close_end}"
        )
    descriptors: list[tuple[str, int, str]] = []
    for index in range(nvars):
        code = int.from_bytes(
            payload[content + index * 2 : content + index * 2 + 2], endian
        )
        descriptors.append(_describe_type(code, index + 1))
    return descriptors


def _describe_type(code: int, position: int) -> tuple[str, int, str]:
    if 1 <= code <= _STR_MAX_WIDTH:
        return ("str", code, "")
    if code == _STRL_TYPE:
        return ("strl", 8, "")
    descriptor = _NUMERIC_TYPES.get(code)
    if descriptor is None:
        raise DtaTableError(
            f"unsupported Stata dta variable type code {code} for variable "
            f"{position} (formats 117/118 allow str1-str{_STR_MAX_WIDTH}, "
            "strL, byte, int, long, float and double)"
        )
    return descriptor


def _read_varnames(
    payload: bytes, offsets: list[int], version: int, nvars: int
) -> list[str]:
    start = offsets[3]
    _expect_at(payload, start, _VARNAMES_OPEN, "<varnames>")
    width = 129 if version == 118 else 33
    content = start + len(_VARNAMES_OPEN)
    end = content + width * nvars
    close_end = end + len(_VARNAMES_CLOSE)
    if close_end > len(payload):
        raise DtaTableError(
            "truncated Stata dta file: the <varnames> section ends beyond "
            f"the {len(payload)}-byte file"
        )
    if payload[end:close_end] != _VARNAMES_CLOSE:
        raise DtaTableError(
            f"malformed Stata dta file: expected </varnames> at offset {end}, "
            f"found {payload[end:close_end]!r} (K={nvars})"
        )
    if offsets[4] != close_end:
        raise DtaTableError(
            "malformed Stata dta file map: the <sortlist> offset "
            f"{offsets[4]} does not immediately follow </varnames> at {close_end}"
        )
    names: list[str] = []
    for index in range(nvars):
        field = payload[content + index * width : content + (index + 1) * width]
        nul = field.find(b"\0")
        if nul < 0:
            raise DtaTableError(
                f"malformed Stata dta variable name field for variable "
                f"{index + 1}: missing NUL terminator"
            )
        name_bytes = field[:nul]
        if version == 118:
            names.append(
                _decode_utf8(
                    name_bytes, f"variable name for variable {index + 1}"
                )
            )
        else:
            names.append(_decode_legacy(name_bytes))
    return names


# ---------------------------------------------------------------------------
# Data, strL and value sections


def _validate_sections(
    payload: bytes, offsets: list[int], names_end: int
) -> tuple[int, int, int, int]:
    """Validate data/strL/value-label/closing markers; return content bounds."""

    data_marker = offsets[9]
    strls_marker = offsets[10]
    value_labels_marker = offsets[11]
    close_marker = offsets[12]
    eof_marker = offsets[13]

    if data_marker < names_end:
        raise DtaTableError(
            "malformed Stata dta file map: the <data> offset "
            f"{data_marker} falls before the end of <varnames> at {names_end}"
        )
    _expect_at(payload, data_marker, _DATA_OPEN, "<data>")
    data_start = data_marker + len(_DATA_OPEN)
    if strls_marker < data_start + len(_DATA_CLOSE):
        raise DtaTableError(
            "malformed Stata dta file map: the <strls> offset "
            f"{strls_marker} leaves no room for </data> after offset {data_start}"
        )
    _expect_at(payload, strls_marker - len(_DATA_CLOSE), _DATA_CLOSE, "</data>")
    _expect_at(payload, strls_marker, _STRLS_OPEN, "<strls>")
    data_end = strls_marker - len(_DATA_CLOSE)

    strls_start = strls_marker + len(_STRLS_OPEN)
    if value_labels_marker < strls_start + len(_STRLS_CLOSE):
        raise DtaTableError(
            "malformed Stata dta file map: the <value_labels> offset "
            f"{value_labels_marker} leaves no room for </strls> after offset "
            f"{strls_start}"
        )
    _expect_at(payload, value_labels_marker - len(_STRLS_CLOSE), _STRLS_CLOSE, "</strls>")
    _expect_at(payload, value_labels_marker, _VALUE_LABELS_OPEN, "<value_labels>")
    strls_end = value_labels_marker - len(_STRLS_CLOSE)

    if close_marker < value_labels_marker + len(_VALUE_LABELS_OPEN):
        raise DtaTableError(
            "malformed Stata dta file map: the </stata_dta> offset "
            f"{close_marker} falls before the <value_labels> section at "
            f"{value_labels_marker}"
        )
    _expect_at(payload, close_marker, _CLOSE_TAG, "</stata_dta>")
    expected_eof = close_marker + len(_CLOSE_TAG)
    if eof_marker != expected_eof:
        raise DtaTableError(
            "malformed Stata dta file map: the end-of-file offset "
            f"{eof_marker} does not match the position after </stata_dta> at "
            f"{expected_eof}"
        )
    trailing = payload[eof_marker:]
    if trailing.strip(_TRAILING_WHITESPACE):
        raise DtaTableError(
            "malformed Stata dta file: unexpected trailing data after "
            f"</stata_dta> ({len(trailing)} byte(s))"
        )
    return data_start, data_end, strls_start, strls_end


def _read_gso_table(
    payload: bytes,
    start: int,
    end: int,
    *,
    version: int,
    order: str,
    descriptors: list[tuple[str, int, str]],
    nobs: int,
) -> dict[tuple[int, int], str]:
    """Parse the ``<strls>`` GSO records into ``{(v, o): text}``."""

    endian = "little" if order == "<" else "big"
    gso_width = 4 if version == 117 else 8
    table: dict[tuple[int, int], str] = {}
    pos = start
    while pos < end:
        if end - pos < 3:
            raise DtaTableError(
                "malformed Stata dta <strls> section: "
                f"{end - pos} trailing byte(s) at offset {pos} are not a GSO record"
            )
        if payload[pos : pos + 3] != b"GSO":
            raise DtaTableError(
                "malformed Stata dta <strls> section: expected a GSO record at "
                f"offset {pos}, found {payload[pos : pos + 3]!r}"
            )
        pos += 3
        if end - pos < 4:
            raise DtaTableError(
                f"truncated Stata dta <strls> section: GSO variable number at offset {pos}"
            )
        v = int.from_bytes(payload[pos : pos + 4], endian)
        pos += 4
        if end - pos < gso_width + 1 + 4:
            raise DtaTableError(
                f"truncated Stata dta <strls> section: incomplete GSO header at offset {pos}"
            )
        o = int.from_bytes(payload[pos : pos + gso_width], endian)
        pos += gso_width
        gso_type = payload[pos]
        pos += 1
        length = int.from_bytes(payload[pos : pos + 4], endian)
        pos += 4
        if length > end - pos:
            raise DtaTableError(
                "malformed Stata dta <strls> section: GSO "
                f"({v}, {o}) declares {length} content byte(s) but only "
                f"{end - pos} remain in <strls>"
            )
        content = payload[pos : pos + length]
        pos += length

        if v == 0 or o == 0:
            raise DtaTableError(
                "malformed Stata dta <strls> section: GSO "
                f"({v}, {o}) is not allowed; (0, 0) marks an empty strL and "
                "may not be defined"
            )
        if v > len(descriptors):
            raise DtaTableError(
                "malformed Stata dta <strls> section: GSO "
                f"({v}, {o}) references variable {v} but the dataset has "
                f"{len(descriptors)} variables"
            )
        if descriptors[v - 1][0] != "strl":
            raise DtaTableError(
                "malformed Stata dta <strls> section: GSO "
                f"({v}, {o}) references variable {v}, which is not strL"
            )
        if o > nobs:
            raise DtaTableError(
                "malformed Stata dta <strls> section: GSO "
                f"({v}, {o}) references observation {o} but the dataset has "
                f"{nobs} observations"
            )
        key = (v, o)
        if key in table:
            raise DtaTableError(
                "malformed Stata dta <strls> section: duplicate GSO for "
                f"({v}, {o})"
            )
        if gso_type == 130:
            if not content or content[-1] != 0:
                raise DtaTableError(
                    "malformed Stata dta <strls> section: text GSO "
                    f"({v}, {o}) lacks the required trailing NUL terminator"
                )
            text_payload = content[:-1]
            if version == 118:
                text = _decode_utf8(text_payload, f"strL value at GSO ({v}, {o})")
            else:
                text = _decode_legacy(text_payload)
        elif gso_type == 129:
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError as error:
                raise DtaTableError(
                    f"unsupported binary strL value at GSO ({v}, {o}): the "
                    "payload is not valid UTF-8 text and cannot be represented "
                    "in a string table"
                ) from error
        else:
            raise DtaTableError(
                f"unsupported Stata dta strL storage type {gso_type} at GSO "
                f"({v}, {o}) (expected 129 for binary or 130 for text)"
            )
        table[key] = text
    return table


def _read_rows(
    payload: bytes,
    start: int,
    *,
    nobs: int,
    descriptors: list[tuple[str, int, str]],
    version: int,
    order: str,
    names: list[str],
    gso_table: dict[tuple[int, int], str],
) -> list[list[str]]:
    unpack_from = struct.unpack_from
    endian = "little" if order == "<" else "big"
    rows: list[list[str]] = []
    pos = start
    for obs_index in range(1, nobs + 1):
        row: list[str] = []
        for var_index, (kind, size, fmt) in enumerate(descriptors, start=1):
            if kind == "str":
                field = payload[pos : pos + size]
                pos += size
                text_bytes = field.split(b"\0", 1)[0]
                if version == 118:
                    row.append(
                        _decode_utf8(
                            text_bytes,
                            f"string value in variable {var_index} "
                            f"({names[var_index - 1]}) observation {obs_index}",
                        )
                    )
                else:
                    row.append(_decode_legacy(text_bytes))
            elif kind == "strl":
                ref = payload[pos : pos + 8]
                pos += 8
                row.append(
                    _resolve_strl(
                        ref,
                        version=version,
                        order=order,
                        gso_table=gso_table,
                        var_index=var_index,
                        var_name=names[var_index - 1],
                        obs_index=obs_index,
                    )
                )
            elif kind == "byte":
                value = unpack_from(order + fmt, payload, pos)[0]
                pos += size
                row.append("" if value > _BYTE_MAX else str(value))
            elif kind == "int":
                value = unpack_from(order + fmt, payload, pos)[0]
                pos += size
                row.append("" if value > _INT_MAX else str(value))
            elif kind == "long":
                value = unpack_from(order + fmt, payload, pos)[0]
                pos += size
                row.append("" if value > _LONG_MAX else str(value))
            elif kind == "float":
                bits = unpack_from(order + "I", payload, pos)[0]
                if _FLOAT_MISSING_MIN <= bits <= _FLOAT_MAX_BITS:
                    row.append("")
                else:
                    row.append(
                        _format_float32(unpack_from(order + "f", payload, pos)[0])
                    )
                pos += size
            else:  # double
                bits = unpack_from(order + "Q", payload, pos)[0]
                if _DOUBLE_MISSING_MIN <= bits <= _DOUBLE_MAX_BITS:
                    row.append("")
                else:
                    row.append(
                        _format_float64(unpack_from(order + "d", payload, pos)[0])
                    )
                pos += size
        rows.append(row)
    return rows


def _resolve_strl(
    ref: bytes,
    *,
    version: int,
    order: str,
    gso_table: dict[tuple[int, int], str],
    var_index: int,
    var_name: str,
    obs_index: int,
) -> str:
    endian = "little" if order == "<" else "big"
    if version == 117:
        v = int.from_bytes(ref[:4], endian)
        o = int.from_bytes(ref[4:8], endian)
    else:
        v = int.from_bytes(ref[:2], endian)
        o = int.from_bytes(ref[2:8], endian)
    if v == 0 and o == 0:
        return ""
    text = gso_table.get((v, o))
    if text is None:
        raise DtaTableError(
            "malformed Stata dta <data> section: strL variable "
            f"{var_index} ({var_name}) observation {obs_index} references "
            f"undefined GSO ({v}, {o})"
        )
    return text


# ---------------------------------------------------------------------------
# Text decoding


def _decode_legacy(payload: bytes) -> str:
    """Decode 117 text: UTF-8 when valid, otherwise a lossless Latin-1 fallback."""

    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError:
        return payload.decode("latin-1")


def _decode_utf8(payload: bytes, what: str) -> str:
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError as error:
        raise DtaTableError(
            f"malformed Stata dta {what}: bytes are not valid UTF-8 "
            "(format 118 strings are UTF-8)"
        ) from error


# ---------------------------------------------------------------------------
# Numeric formatting


def _format_float64(value: float) -> str:
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return repr(value)


def _format_float32(value: float) -> str:
    """Format a float32-widened value without float32 round-trip noise.

    ``float32(0.1)`` widens to ``0.10000000149011612`` as a double.  Printing
    that verbatim would make an unchanged value look different from a CSV
    export of ``0.1``.  This uses the fewest decimal places that round-trips to
    the same 32-bit bit pattern, with Python-repr-like fixed/scientific
    thresholds (fixed for decimal exponents -4..15, scientific otherwise).
    """

    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    if value == 0.0:
        return "-0.0" if math.copysign(1.0, value) < 0 else "0.0"

    bits = struct.pack("<f", value)
    magnitude = abs(value)
    exponent = math.floor(math.log10(magnitude))
    fixed: str | None = None
    for precision in range(1, 10):
        decimals = max(precision - 1 - exponent, 0)
        text = format(value, f".{decimals}f")
        if "." in text:
            text = text.rstrip("0")
            if text.endswith("."):
                text += "0"
        else:
            text += ".0"
        if _float32_round_trips(text, bits):
            fixed = text
            break
    if fixed is not None and -4 <= _decimal_exponent(fixed) < 16:
        return fixed

    for precision in range(1, 10):
        text = format(value, f".{precision - 1}e")
        mantissa, _, exponent_part = text.partition("e")
        if "." in mantissa:
            mantissa = mantissa.rstrip("0").rstrip(".")
        candidate = mantissa + "e" + exponent_part
        if _float32_round_trips(candidate, bits):
            return candidate
    return repr(value)


def _float32_round_trips(text: str, bits: bytes) -> bool:
    try:
        return struct.pack("<f", float(text)) == bits
    except (OverflowError, ValueError):
        return False


def _decimal_exponent(text: str) -> int:
    """Return the base-10 exponent of the first significant digit of ``text``."""

    unsigned = text.lstrip("-")
    if "e" in unsigned or "E" in unsigned:
        return int(unsigned.lower().split("e", 1)[1])
    whole, _, fraction = unsigned.partition(".")
    stripped = whole.lstrip("0")
    if stripped:
        return len(stripped) - 1
    leading_zeros = len(fraction) - len(fraction.lstrip("0"))
    return -(leading_zeros + 1)
