"""Tests for the stdlib-only Stata ``.dta`` table reader (formats 117/118).

Every byte string used here is assembled by the small pure-Python builder in
this module.  The builder follows StataCorp's published format descriptions
(``dta_117`` and ``dta``/118): XML markers and a 14-entry 8-byte file map, then
typed sections, data, strL GSO records, and the closing marker.  No pandas,
numpy, Stata, or external sample file is required; the tests run offline and do
not touch the filesystem.
"""

from __future__ import annotations

import inspect
import struct
import unittest
from typing import Any

from roundweft.dta_table import (
    DEFAULT_MAX_COLUMNS,
    DEFAULT_MAX_ROWS,
    SUPPORTED_VERSIONS,
    DtaTableError,
    parse_dta_table,
)

_MAGIC = b"<stata_dta>"
_CLOSE = b"</stata_dta>"
_MAP_ENTRIES = 14

_TYPE_CODES = {
    "byte": 65530,
    "int": 65529,
    "long": 65528,
    "float": 65527,
    "double": 65526,
    "strL": 32768,
}
_NUMERIC_WIDTHS = {"byte": 1, "int": 2, "long": 4, "float": 4, "double": 8}
_INTEGER_WIDTHS = {"byte": 1, "int": 2, "long": 4}
_MISSING_BASES = {"byte": 101, "int": 32741, "long": 2147483621}


class _Bits:
    """Exact IEEE bit pattern for a float/double data cell."""

    __slots__ = ("value",)

    def __init__(self, value: int) -> None:
        self.value = value


def _type_code(spec: str) -> int:
    if spec in _TYPE_CODES:
        return _TYPE_CODES[spec]
    if spec.startswith("str") and spec[3:].isdigit():
        width = int(spec[3:])
        if not 1 <= width <= 2045:
            raise AssertionError(f"bad str width in {spec!r}")
        return width
    raise AssertionError(f"unknown variable type spec {spec!r}")


def _field(raw: bytes, width: int) -> bytes:
    if len(raw) > width:
        raise AssertionError(f"value of {len(raw)} bytes does not fit field of {width}")
    return raw + b"\0" * (width - len(raw))


def _missing_index(marker: Any) -> int:
    if marker == ".":
        return 0
    if (
        isinstance(marker, str)
        and len(marker) == 2
        and marker[0] == "."
        and "a" <= marker[1] <= "z"
    ):
        return ord(marker[1]) - ord("a") + 1
    raise AssertionError(f"bad missing marker {marker!r}")


def _encode_number(spec: str, cell: Any, order: str) -> bytes:
    endian = "little" if order == "<" else "big"
    if isinstance(cell, _Bits):
        width = _NUMERIC_WIDTHS[spec]
        return cell.value.to_bytes(width, endian)
    if cell is None or isinstance(cell, str):
        index = _missing_index("." if cell is None else cell)
        if spec == "float":
            return (0x7F000000 | (index << 11)).to_bytes(4, endian)
        if spec == "double":
            return (0x7FE0000000000000 | (index << 40)).to_bytes(8, endian)
        return int(_MISSING_BASES[spec] + index).to_bytes(
            _INTEGER_WIDTHS[spec], endian, signed=True
        )
    if spec in _INTEGER_WIDTHS:
        return int(cell).to_bytes(_INTEGER_WIDTHS[spec], endian, signed=True)
    return struct.pack(order + ("f" if spec == "float" else "d"), float(cell))


def _pack_int(value: int, width: int, byteorder: str) -> bytes:
    endian = "little" if byteorder == "LSF" else "big"
    return int(value).to_bytes(width, endian)


def _pack_vo(version: int, byteorder: str, v: int, o: int) -> bytes:
    endian = "little" if byteorder == "LSF" else "big"
    if version == 117:
        return int(v).to_bytes(4, endian) + int(o).to_bytes(4, endian)
    return int(v).to_bytes(2, endian) + int(o).to_bytes(6, endian)


def _gso_record(
    version: int,
    byteorder: str,
    v: int,
    o: int,
    gso_type: int,
    content: bytes,
) -> bytes:
    endian = "little" if byteorder == "LSF" else "big"
    o_width = 4 if version == 117 else 8
    return (
        b"GSO"
        + int(v).to_bytes(4, endian)
        + int(o).to_bytes(o_width, endian)
        + bytes([gso_type])
        + len(content).to_bytes(4, endian)
        + content
    )


def build_dta(
    version: int,
    variables: list[tuple[str, str]],
    rows: list[list[Any]],
    *,
    byteorder: str = "LSF",
    encoding: str | None = None,
    share_strl: bool = False,
    label: str = "",
    timestamp: bytes | None = b"01 Jan 2027 12:00",
    trailing_newline: bool = False,
    zero_variable_labels_map: bool = False,
) -> bytes:
    """Assemble a minimal format-117/118 ``.dta`` byte string by hand.

    ``variables`` is a list of ``(name, type)`` where type is one of ``byte``,
    ``int``, ``long``, ``float``, ``double``, ``str<N>`` or ``strL``.  Numeric
    cells are numbers, ``_Bits`` patterns, or missing markers ``"."`` /
    ``".a"`` ... ``".z"``.  ``strL`` cells are text (type 130 GSO with trailing
    NUL), ``bytes`` (type 129 binary GSO), or empty.  ``share_strl=True``
    cross-links later equal cells to the first GSO instead of defining a new
    one, exercising cross-linked references.
    """

    if version not in (117, 118):
        raise AssertionError("builder supports 117 and 118 only")
    if byteorder not in ("LSF", "MSF"):
        raise AssertionError("bad byteorder")
    if encoding is None:
        encoding = "utf-8" if version == 118 else "latin-1"
    order = "<" if byteorder == "LSF" else ">"

    type_codes = [_type_code(spec) for _, spec in variables]
    nvars = len(variables)
    nobs = len(rows)
    for row in rows:
        if len(row) != nvars:
            raise AssertionError("row width does not match variables")

    data = bytearray()
    gso_records: list[bytes] = []
    gso_targets: dict[tuple[str, Any], tuple[int, int]] = {}
    for obs_index, row in enumerate(rows, start=1):
        for var_index, ((_, spec), cell) in enumerate(
            zip(variables, row, strict=True), start=1
        ):
            if spec == "strL":
                if cell is None or cell == "" or cell == b"":
                    v, o = 0, 0
                else:
                    binary = isinstance(cell, (bytes, bytearray))
                    key = ("bytes", bytes(cell)) if binary else ("text", cell)
                    if share_strl and key in gso_targets:
                        v, o = gso_targets[key]
                    else:
                        v, o = var_index, obs_index
                        gso_targets[key] = (v, o)
                        if binary:
                            gso_type, content = 129, bytes(cell)
                        else:
                            gso_type = 130
                            content = str(cell).encode(encoding) + b"\0"
                        gso_records.append(
                            _gso_record(version, byteorder, v, o, gso_type, content)
                        )
                data += _pack_vo(version, byteorder, v, o)
            elif spec.startswith("str"):
                width = int(spec[3:])
                text = "" if cell is None else str(cell)
                data += _field(text.encode(encoding), width)
            else:
                data += _encode_number(spec, cell, order)

    label_bytes = label.encode(encoding)
    timestamp_bytes = b"" if timestamp is None else bytes(timestamp)

    out = bytearray()
    out += _MAGIC
    out += b"<header>"
    out += b"<release>" + str(version).encode("ascii") + b"</release>"
    out += b"<byteorder>" + byteorder.encode("ascii") + b"</byteorder>"
    out += b"<K>" + _pack_int(nvars, 2, byteorder) + b"</K>"
    out += b"<N>" + _pack_int(nobs, 4 if version == 117 else 8, byteorder) + b"</N>"
    out += b"<label>"
    out += _pack_int(len(label_bytes), 1 if version == 117 else 2, byteorder)
    out += label_bytes + b"</label>"
    out += b"<timestamp>" + _pack_int(len(timestamp_bytes), 1, byteorder)
    out += timestamp_bytes + b"</timestamp>"
    out += b"</header>"

    map_pos = len(out)
    out += b"<map>" + b"\0" * (_MAP_ENTRIES * 8) + b"</map>"

    positions: dict[str, int] = {}

    def section(name: str, payload: bytes) -> None:
        positions[name] = len(out)
        out.extend(payload)

    section(
        "types",
        b"<variable_types>"
        + b"".join(_pack_int(code, 2, byteorder) for code in type_codes)
        + b"</variable_types>",
    )

    name_width = 129 if version == 118 else 33
    name_blob = bytearray()
    for name, _ in variables:
        encoded = name.encode(encoding)
        if len(encoded) >= name_width:
            raise AssertionError("variable name does not fit its field")
        name_blob += _field(encoded, name_width)
    section("varnames", b"<varnames>" + bytes(name_blob) + b"</varnames>")

    section(
        "sortlist",
        b"<sortlist>" + b"\0" * (2 * (nvars + 1)) + b"</sortlist>",
    )

    fmt_width = 49 if version == 117 else 57
    section(
        "formats",
        b"<formats>"
        + b"".join(_field(b"%9.0g", fmt_width) for _ in range(nvars))
        + b"</formats>",
    )

    vl_width = 33 if version == 117 else 129
    section(
        "value_label_names",
        b"<value_label_names>"
        + b"\0" * (vl_width * nvars)
        + b"</value_label_names>",
    )

    vlab_width = 81 if version == 117 else 321
    section(
        "variable_labels",
        b"<variable_labels>"
        + b"\0" * (vlab_width * nvars)
        + b"</variable_labels>",
    )

    section("characteristics", b"<characteristics></characteristics>")
    section("data", b"<data>" + bytes(data) + b"</data>")
    section("strls", b"<strls>" + b"".join(gso_records) + b"</strls>")
    section("value_labels", b"<value_labels></value_labels>")
    positions["close"] = len(out)
    out += _CLOSE
    eof = len(out)

    offsets = [
        0,
        map_pos,
        positions["types"],
        positions["varnames"],
        positions["sortlist"],
        positions["formats"],
        positions["value_label_names"],
        0 if zero_variable_labels_map else positions["variable_labels"],
        positions["characteristics"],
        positions["data"],
        positions["strls"],
        positions["value_labels"],
        positions["close"],
        eof,
    ]
    map_blob = b"".join(_pack_int(offset, 8, byteorder) for offset in offsets)
    if len(map_blob) != _MAP_ENTRIES * 8:
        raise AssertionError("map size error")
    out[map_pos + len(b"<map>") : map_pos + len(b"<map>") + len(map_blob)] = map_blob
    if trailing_newline:
        out += b"\n"
    return bytes(out)


# ---------------------------------------------------------------------------
# Byte-level inspection and corruption helpers (tests only)


def _version_of(data: bytes) -> int:
    start = data.index(b"<release>") + len(b"<release>")
    return int(data[start : start + 3])


def _byteorder_of(data: bytes) -> str:
    start = data.index(b"<byteorder>") + len(b"<byteorder>")
    return data[start : start + 3].decode("ascii")


def _offsets_of(data: bytes) -> list[int]:
    endian = "little" if _byteorder_of(data) == "LSF" else "big"
    start = data.index(b"<map>") + len(b"<map>")
    return [
        int.from_bytes(data[start + 8 * index : start + 8 * index + 8], endian)
        for index in range(_MAP_ENTRIES)
    ]


def _patched(data: bytes, pos: int, replacement: bytes) -> bytes:
    buf = bytearray(data)
    buf[pos : pos + len(replacement)] = replacement
    return bytes(buf)


def _replace_once(data: bytes, old: bytes, new: bytes) -> bytes:
    if len(old) != len(new):
        raise AssertionError("replacement must keep the file length")
    if old not in data:
        raise AssertionError(f"pattern {old!r} not found")
    return data.replace(old, new, 1)


def _with_map_offset(data: bytes, index: int, value: int) -> bytes:
    endian = "little" if _byteorder_of(data) == "LSF" else "big"
    start = data.index(b"<map>") + len(b"<map>")
    return _patched(
        data, start + 8 * index, int(value).to_bytes(8, endian)
    )


def _with_header_count(data: bytes, tag: str, value: int) -> bytes:
    endian = "little" if _byteorder_of(data) == "LSF" else "big"
    if tag == "K":
        pos = data.index(b"<K>") + len(b"<K>")
        width = 2
    else:
        pos = data.index(b"</K><N>") + len(b"</K><N>")
        width = 4 if _version_of(data) == 117 else 8
    return _patched(data, pos, int(value).to_bytes(width, endian))


def _with_type_code(data: bytes, index: int, code: int) -> bytes:
    endian = "little" if _byteorder_of(data) == "LSF" else "big"
    pos = _offsets_of(data)[2] + len(b"<variable_types>") + 2 * index
    return _patched(data, pos, int(code).to_bytes(2, endian))


def _fill_varname_field(data: bytes, index: int = 0) -> bytes:
    version = _version_of(data)
    width = 129 if version == 118 else 33
    pos = _offsets_of(data)[3] + len(b"<varnames>") + index * width
    return _patched(data, pos, b"X" * width)


def _gso_slices(data: bytes) -> list[dict[str, int]]:
    """Return header offsets for every GSO record inside ``<strls>``."""

    version = _version_of(data)
    endian = "little" if _byteorder_of(data) == "LSF" else "big"
    o_width = 4 if version == 117 else 8
    offsets = _offsets_of(data)
    pos = offsets[10] + len(b"<strls>")
    end = offsets[11] - len(b"</strls>")
    records: list[dict[str, int]] = []
    while pos < end:
        if data[pos : pos + 3] != b"GSO":
            raise AssertionError("builder emitted a non-GSO record")
        o_pos = pos + 3 + 4
        type_pos = o_pos + o_width
        len_pos = type_pos + 1
        content_pos = len_pos + 4
        length = int.from_bytes(data[len_pos:content_pos], endian)
        records.append(
            {
                "start": pos,
                "v_pos": pos + 3,
                "o_pos": o_pos,
                "type_pos": type_pos,
                "len_pos": len_pos,
                "content_pos": content_pos,
                "content_len": length,
            }
        )
        pos = content_pos + length
    return records


def _data_content_pos(data: bytes) -> int:
    return _offsets_of(data)[9] + len(b"<data>")


# ---------------------------------------------------------------------------
# Tests


class DtaTableTests(unittest.TestCase):
    def test_117_all_types_lsf(self) -> None:
        variables = [
            ("b", "byte"),
            ("i", "int"),
            ("l", "long"),
            ("f", "float"),
            ("d", "double"),
            ("s1", "str1"),
            ("s6", "str6"),
            ("big", "str244"),
        ]
        rows = [
            [1, 32000, 2147483000, 1.5, 3.25, "A", "Bob", "x" * 244],
            [-127, -32767, -2147483647, -2.5, -0.5, "Z", "Mary", "short"],
            [".", ".a", ".z", ".", ".z", "", "", ""],
        ]
        data = build_dta(
            117, variables, rows, byteorder="LSF", encoding="ascii", label="Sample Data"
        )
        result = parse_dta_table(data)

        self.assertEqual(result["header"], [name for name, _ in variables])
        self.assertEqual(
            result["rows"],
            [
                ["1", "32000", "2147483000", "1.5", "3.25", "A", "Bob", "x" * 244],
                ["-127", "-32767", "-2147483647", "-2.5", "-0.5", "Z", "Mary", "short"],
                ["", "", "", "", "", "", "", ""],
            ],
        )
        self.assertEqual(result["blank"], 0)
        self.assertEqual(result["format"], "dta")
        self.assertEqual(result["version"], 117)
        self.assertEqual(result["release"], 117)
        self.assertEqual(result["byteorder"], "LSF")
        self.assertEqual(result["row_numbers"], [1, 2, 3])

    def test_118_all_types_utf8(self) -> None:
        variables = [
            ("id", "int"),
            ("score", "float"),
            ("amount", "double"),
            ("地区", "str12"),
            ("note", "strL"),
            ("extra", "strL"),
        ]
        rows = [
            [1, 0.1, 1 / 3, "北京", "世界你好", "shared"],
            [2, 1 / 3, 0.1, "café", "héllo", "shared"],
            [".a", ".", ".z", "", "", ""],
        ]
        data = build_dta(
            118,
            variables,
            rows,
            byteorder="LSF",
            encoding="utf-8",
            share_strl=True,
            label="样本数据",
        )
        # Unique non-empty strLs are "世界你好", "shared" and "héllo";
        # the second "shared" cross-links to the first GSO.
        self.assertEqual(len(_gso_slices(data)), 3)
        result = parse_dta_table(data)

        self.assertEqual(
            result["header"], ["id", "score", "amount", "地区", "note", "extra"]
        )
        self.assertEqual(
            result["rows"],
            [
                ["1", "0.1", "0.3333333333333333", "北京", "世界你好", "shared"],
                ["2", "0.33333334", "0.1", "café", "héllo", "shared"],
                ["", "", "", "", "", ""],
            ],
        )
        self.assertEqual(result["blank"], 0)
        self.assertEqual(result["format"], "dta")
        self.assertEqual(result["version"], 118)
        self.assertEqual(result["release"], 118)
        self.assertEqual(result["byteorder"], "LSF")
        self.assertEqual(result["row_numbers"], [1, 2, 3])

    def test_msf_and_lsf_decode_identically(self) -> None:
        variables = [
            ("b", "byte"),
            ("i", "int"),
            ("l", "long"),
            ("f", "float"),
            ("d", "double"),
            ("s", "str5"),
            ("t", "strL"),
        ]
        rows = [
            [1, -2, 2147483000, 0.1, 1 / 3, "café", "héllo"],
            [".", ".a", ".z", ".", ".z", "", ""],
        ]
        expected_rows = [
            ["1", "-2", "2147483000", "0.1", "0.3333333333333333", "café", "héllo"],
            ["", "", "", "", "", "", ""],
        ]
        for version in (117, 118):
            encoding = "utf-8" if version == 118 else "latin-1"
            results = {}
            for byteorder in ("LSF", "MSF"):
                with self.subTest(version=version, byteorder=byteorder):
                    data = build_dta(
                        version,
                        variables,
                        rows,
                        byteorder=byteorder,
                        encoding=encoding,
                        share_strl=True,
                    )
                    result = parse_dta_table(data)
                    results[byteorder] = result
                    self.assertEqual(result["byteorder"], byteorder)
                    self.assertEqual(result["version"], version)
                    self.assertEqual(result["header"], [n for n, _ in variables])
                    self.assertEqual(result["rows"], expected_rows)
                    self.assertEqual(result["row_numbers"], [1, 2])
            self.assertEqual(
                {**results["LSF"], "byteorder": "MSF"}, results["MSF"]
            )

    def test_missing_codes_for_all_numeric_types(self) -> None:
        variables = [
            ("b", "byte"),
            ("i", "int"),
            ("l", "long"),
            ("f", "float"),
            ("d", "double"),
        ]
        markers = ["."] + ["." + chr(ord("a") + offset) for offset in range(26)]
        rows = [[marker] * 5 for marker in markers]
        rows.append([1, -2, 3, 1.5, 2.5])
        for version, byteorder in ((117, "LSF"), (118, "MSF")):
            with self.subTest(version=version, byteorder=byteorder):
                data = build_dta(
                    version, variables, rows, byteorder=byteorder, encoding="ascii"
                )
                result = parse_dta_table(data)
                self.assertEqual(result["rows"][:-1], [[""] * 5] * 27)
                self.assertEqual(result["rows"][-1], ["1", "-2", "3", "1.5", "2.5"])
                self.assertEqual(len(result["rows"]), 28)
                self.assertEqual(result["row_numbers"], list(range(1, 29)))

    def test_strings_keep_blanks_and_literal_missing_markers(self) -> None:
        variables = [("s1", "str1"), ("s3", "str3"), ("s5", "str5")]
        rows = [
            ["A", "Bob", " x "],
            ["B", ".a", "Mary"],
            ["C", ".", "."],
        ]
        data = build_dta(118, variables, rows, encoding="utf-8")
        result = parse_dta_table(data)
        self.assertEqual(
            result["rows"],
            [
                ["A", "Bob", " x "],
                ["B", ".a", "Mary"],
                ["C", ".", "."],
            ],
        )

    def test_extended_strf_width_up_to_2045(self) -> None:
        variables = [("s", "str2045")]
        rows = [["z" * 2045], ["short"], [""]]
        for version in (117, 118):
            with self.subTest(version=version):
                data = build_dta(
                    version,
                    variables,
                    rows,
                    encoding="ascii" if version == 117 else "utf-8",
                )
                result = parse_dta_table(data)
                self.assertEqual(result["rows"], [["z" * 2045], ["short"], [""]])

    def test_no_observations(self) -> None:
        variables = [("id", "int"), ("note", "strL"), ("x", "double")]
        for version in (117, 118):
            with self.subTest(version=version):
                data = build_dta(
                    version,
                    variables,
                    [],
                    encoding="ascii" if version == 117 else "utf-8",
                    label="",
                    timestamp=None,
                )
                result = parse_dta_table(data, max_rows=0, max_columns=3)
                self.assertEqual(result["header"], ["id", "note", "x"])
                self.assertEqual(result["rows"], [])
                self.assertEqual(result["row_numbers"], [])
                self.assertEqual(result["blank"], 0)
                self.assertEqual(result["version"], version)

    def test_result_contract(self) -> None:
        data = build_dta(118, [("a", "int"), ("b", "strL")], [[1, "x"], [2, ""]])
        result = parse_dta_table(data)
        self.assertEqual(
            set(result),
            {
                "header",
                "rows",
                "blank",
                "format",
                "version",
                "release",
                "byteorder",
                "row_numbers",
            },
        )
        self.assertIsInstance(result["header"], list)
        self.assertTrue(all(isinstance(name, str) for name in result["header"]))
        self.assertTrue(
            all(
                isinstance(cell, str)
                for row in result["rows"]
                for cell in row
            )
        )
        self.assertTrue(all(len(row) == len(result["header"]) for row in result["rows"]))
        self.assertIs(type(result["blank"]), int)
        self.assertEqual(result["blank"], 0)
        self.assertEqual(result["format"], "dta")
        self.assertIs(type(result["version"]), int)
        self.assertIs(type(result["release"]), int)
        self.assertIsInstance(result["byteorder"], str)
        self.assertIsInstance(result["row_numbers"], list)
        self.assertTrue(all(type(number) is int for number in result["row_numbers"]))
        self.assertEqual(len(result["row_numbers"]), len(result["rows"]))

        self.assertEqual(DEFAULT_MAX_ROWS, 200_000)
        self.assertEqual(DEFAULT_MAX_COLUMNS, 1_000)
        self.assertEqual(SUPPORTED_VERSIONS, (117, 118))
        parameters = inspect.signature(parse_dta_table).parameters
        self.assertEqual(parameters["max_rows"].default, 200_000)
        self.assertEqual(parameters["max_columns"].default, 1_000)
        self.assertEqual(parameters["max_rows"].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertEqual(parameters["max_columns"].kind, inspect.Parameter.KEYWORD_ONLY)

    def test_row_and_column_caps(self) -> None:
        for version in (117, 118):
            with self.subTest(version=version):
                data = build_dta(
                    version, [("a", "int"), ("b", "float")], [[1, 1.5], [2, 2.5]]
                )
                self.assertEqual(len(parse_dta_table(data)["rows"]), 2)
                at_limit = parse_dta_table(data, max_rows=2, max_columns=2)
                self.assertEqual(len(at_limit["rows"]), 2)
                with self.assertRaises(DtaTableError) as row_ctx:
                    parse_dta_table(data, max_rows=1)
                self.assertIn("row cap", str(row_ctx.exception))
                self.assertIn("1-row cap", str(row_ctx.exception))
                with self.assertRaises(DtaTableError) as col_ctx:
                    parse_dta_table(data, max_columns=1)
                self.assertIn("column cap", str(col_ctx.exception))
                self.assertIn("1-column cap", str(col_ctx.exception))
                with self.assertRaises(DtaTableError) as zero_row_ctx:
                    parse_dta_table(data, max_rows=0)
                self.assertIn("0-row cap", str(zero_row_ctx.exception))
                with self.assertRaises(DtaTableError) as zero_col_ctx:
                    parse_dta_table(data, max_columns=0)
                self.assertIn("0-column cap", str(zero_col_ctx.exception))
                self.assertIsInstance(row_ctx.exception, ValueError)

    def test_caps_apply_from_header_before_sections(self) -> None:
        for version in (117, 118):
            with self.subTest(version=version):
                data = build_dta(version, [("a", "int"), ("b", "int")], [[1, 2], [3, 4]])
                huge_nobs = 10**9 if version == 117 else 10**12
                bad_rows = _with_header_count(data, "N", huge_nobs)
                with self.assertRaises(DtaTableError) as row_ctx:
                    parse_dta_table(bad_rows)
                self.assertIn("row cap", str(row_ctx.exception))
                self.assertIn(str(huge_nobs), str(row_ctx.exception))

                bad_cols = _with_header_count(data, "K", 5000)
                with self.assertRaises(DtaTableError) as col_ctx:
                    parse_dta_table(bad_cols)
                self.assertIn("column cap", str(col_ctx.exception))
                self.assertIn("5000", str(col_ctx.exception))

    def test_invalid_caps_rejected(self) -> None:
        data = build_dta(118, [("a", "int")], [[1]])
        bad_caps = [
            {"max_rows": -1},
            {"max_columns": -1},
            {"max_rows": "5"},
            {"max_columns": 1.5},
            {"max_rows": True},
            {"max_columns": None},
        ]
        for kwargs in bad_caps:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(data, **kwargs)
                self.assertIn("non-negative integer", str(ctx.exception))

    def test_accepts_bytes_bytearray_memoryview_and_rejects_other_types(self) -> None:
        data = build_dta(118, [("a", "int")], [[7]])
        expected = parse_dta_table(data)
        for mutable in (bytearray(data), memoryview(data)):
            with self.subTest(kind=type(mutable).__name__):
                self.assertEqual(parse_dta_table(mutable), expected)
        for bad in ("not bytes", 123, None, ["a"]):
            with self.subTest(kind=type(bad).__name__):
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("must be bytes", str(ctx.exception))

    def test_empty_and_non_dta_payloads_rejected(self) -> None:
        cases = [
            (b"", "empty"),
            (b"<stata_dt", "truncated"),
            (b"<stata_dta", "truncated"),
            (b"XYZ is not a dta", "not a Stata"),
            (b"\x00\x01\x02\x03", "not a Stata"),
        ]
        for payload, snippet in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(payload)
                self.assertIn(snippet, str(ctx.exception))
                self.assertIsInstance(ctx.exception, ValueError)

    def test_unsupported_xml_versions_rejected(self) -> None:
        base = build_dta(118, [("a", "int")], [[1]])
        for version in ("119", "120", "121", "114", "116", "999"):
            with self.subTest(version=version):
                bad = _replace_once(
                    base,
                    b"<release>118</release>",
                    f"<release>{version}</release>".encode("ascii"),
                )
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                message = str(ctx.exception)
                self.assertIn("unsupported Stata dta version", message)
                self.assertIn(version, message)
                self.assertIn("117 and 118", message)
                self.assertIsInstance(ctx.exception, ValueError)

        malformed = _replace_once(
            base, b"<release>118</release>", b"<release>11x</release>"
        )
        with self.assertRaises(DtaTableError) as ctx:
            parse_dta_table(malformed)
        self.assertIn("three-digit", str(ctx.exception))

    def test_legacy_binary_versions_rejected(self) -> None:
        for version in (102, 113, 114, 115, 116):
            with self.subTest(version=version):
                payload = bytes([version]) + b"\x01\x00" + b"\x00" * 60
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(payload)
                message = str(ctx.exception)
                self.assertIn("unsupported Stata dta version", message)
                self.assertIn(str(version), message)
                self.assertIn("legacy", message)
                self.assertIsInstance(ctx.exception, ValueError)

    def test_truncation_at_every_prefix_point(self) -> None:
        for version in (117, 118):
            variables = [("id", "int"), ("name", "str4"), ("note", "strL")]
            rows = [[1, "Ann", "hi"], [2, "Bob", ""]]
            data = build_dta(
                version,
                variables,
                rows,
                encoding="ascii" if version == 117 else "utf-8",
            )
            self.assertEqual(len(parse_dta_table(data)["rows"]), 2)
            for cut in range(len(data)):
                with self.subTest(version=version, cut=cut):
                    with self.assertRaises(DtaTableError):
                        parse_dta_table(data[:cut])

    def test_trailing_newline_and_real_stata_map_quirks(self) -> None:
        variables = [("id", "int"), ("v", "float")]
        rows = [[1, 1.5], [2, 2.5]]
        for version in (117, 118):
            with self.subTest(version=version):
                plain = build_dta(version, variables, rows)
                expected = parse_dta_table(plain)

                # Stata writes a newline after </stata_dta> while the recorded
                # end-of-file map entry still points immediately after the tag.
                newline = build_dta(
                    version,
                    variables,
                    rows,
                    trailing_newline=True,
                    zero_variable_labels_map=(version == 117),
                )
                self.assertEqual(parse_dta_table(newline), expected)
                self.assertEqual(parse_dta_table(newline[:-1]), expected)
                self.assertEqual(parse_dta_table(plain + b"\r\n"), expected)

                # Stata 13 stores 0 for the variable_labels map entry; the
                # reader ignores unused intermediate entries.
                self.assertEqual(
                    parse_dta_table(_with_map_offset(plain, 7, 0)), expected
                )
                self.assertEqual(len(_gso_slices(plain)), 0)

                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(plain + b"junk")
                self.assertIn("trailing data", str(ctx.exception))
                with self.assertRaises(DtaTableError):
                    parse_dta_table(newline + b"x")

    def test_bad_xml_markers_rejected(self) -> None:
        base = build_dta(
            118,
            [("id", "int"), ("name", "str5"), ("note", "strL")],
            [[1, "Ann", "hi"]],
            encoding="utf-8",
        )
        replacements = [
            (b"<release>118</release>", b"<release>11x</release>"),
            (b"<byteorder>LSF</byteorder>", b"<byteorder>ABC</byteorder>"),
            (b"<header><release>", b"<header><releasX>"),
            (b"<variable_types>", b"<variable_typeX>"),
            (b"</variable_types>", b"</variable_typeX>"),
            (b"<varnames>", b"<varnameX>"),
            (b"</varnames>", b"</varnameX>"),
            (b"<data>", b"<datX>"),
            (b"</data>", b"</datX>"),
            (b"<strls>", b"<strlX>"),
            (b"</strls>", b"</strlX>"),
            (b"<value_labels>", b"<value_labelX>"),
            (b"</stata_dta>", b"</stata_dtx>"),
            (b"<timestamp>", b"<timestamX>"),
            (b"<map>", b"<maX>"),
        ]
        for old, new in replacements:
            with self.subTest(old=old):
                bad = _replace_once(base, old, new)
                with self.assertRaises(DtaTableError):
                    parse_dta_table(bad)

    def test_count_inconsistencies_rejected(self) -> None:
        for version in (117, 118):
            with self.subTest(version=version):
                data = build_dta(
                    version, [("id", "int"), ("v", "byte")], [[1, 2], [3, 4]]
                )
                for nobs in (0, 1, 3, 9):
                    with self.subTest(version=version, nobs=nobs):
                        bad = _with_header_count(data, "N", nobs)
                        with self.assertRaises(DtaTableError):
                            parse_dta_table(bad)
                for nvars in (0, 3, 4):
                    with self.subTest(version=version, nvars=nvars):
                        bad = _with_header_count(data, "K", nvars)
                        with self.assertRaises(DtaTableError):
                            parse_dta_table(bad)

    def test_corrupt_map_offsets_rejected(self) -> None:
        base = build_dta(
            118,
            [("id", "int"), ("note", "strL")],
            [[1, "hi"], [2, "bye"]],
            encoding="utf-8",
        )
        offsets = _offsets_of(base)
        corruptions = [
            ("map[0] nonzero", 0, 1),
            ("map[1] shifted", 1, offsets[1] + 1),
            ("map[2] shifted", 2, offsets[2] + 1),
            ("map[2] beyond eof", 2, len(base) + 10),
            ("map[3] shifted", 3, offsets[3] + 1),
            ("map[4] shifted", 4, offsets[4] + 1),
            ("map[9] zero", 9, 0),
            ("map[9] sortlist", 9, offsets[4]),
            ("map[9] shifted", 9, offsets[9] + 1),
            ("map[10] shifted back", 10, offsets[10] - 1),
            ("map[10] data marker", 10, offsets[9]),
            ("map[11] shifted back", 11, offsets[11] - 1),
            ("map[11] beyond eof", 11, len(base) + 1),
            ("map[12] shifted", 12, offsets[12] + 1),
            ("map[13] shifted back", 13, offsets[13] - 1),
            ("map[13] beyond eof", 13, len(base) + 5),
        ]
        for label, index, value in corruptions:
            with self.subTest(case=label):
                bad = _with_map_offset(base, index, value)
                with self.assertRaises(DtaTableError):
                    parse_dta_table(bad)

    def test_unknown_type_codes_rejected(self) -> None:
        base = build_dta(
            118, [("a", "int"), ("b", "str5")], [[1, "x"]], encoding="utf-8"
        )
        for index, code in (
            (0, 0),
            (0, 2046),
            (0, 3000),
            (0, 32767),
            (1, 32769),
            (1, 65531),
            (1, 65535),
        ):
            with self.subTest(index=index, code=code):
                bad = _with_type_code(base, index, code)
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("unsupported Stata dta variable type code", str(ctx.exception))
                self.assertIn(str(code), str(ctx.exception))

    def test_varname_field_must_be_nul_terminated(self) -> None:
        for version in (117, 118):
            with self.subTest(version=version):
                base = build_dta(
                    version,
                    [("a", "int")],
                    [[1]],
                    encoding="ascii" if version == 117 else "utf-8",
                )
                bad = _fill_varname_field(base, 0)
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("missing NUL terminator", str(ctx.exception))

                longest = "v" * 32
                ok = parse_dta_table(
                    build_dta(
                        version,
                        [(longest, "int")],
                        [[1]],
                        encoding="ascii" if version == 117 else "utf-8",
                    )
                )
                self.assertEqual(ok["header"], [longest])

    def test_encoding_rules(self) -> None:
        # Format 118: UTF-8 (including 4-byte characters) in names, data, strL.
        utf8_rows = [["中文🚀", "世界🌍"]]
        valid = build_dta(
            118,
            [("文本", "str12"), ("note", "strL")],
            utf8_rows,
            encoding="utf-8",
        )
        self.assertEqual(
            parse_dta_table(valid)["rows"], [["中文🚀", "世界🌍"]]
        )

        # A multibyte UTF-8 value can fill the whole strf field without a NUL.
        full_width = build_dta(
            118, [("text", "str6"), ("note", "strL")], [["中文", "字"]],
            encoding="utf-8",
        )
        self.assertEqual(
            parse_dta_table(full_width)["rows"], [["中文", "字"]]
        )

        # Format 117: Latin-1 bytes (not valid UTF-8) fall back to Latin-1.
        latin_rows = [["café", "naïve"]]
        latin117 = build_dta(
            117,
            [("text", "str8"), ("note", "strL")],
            latin_rows,
            encoding="latin-1",
        )
        self.assertEqual(
            parse_dta_table(latin117)["rows"], [["café", "naïve"]]
        )

        # Format 117: UTF-8 bytes in a 117 file are decoded as UTF-8 when valid.
        utf8_in_117 = build_dta(
            117,
            [("text", "str8"), ("note", "strL")],
            [["中文", "世界"]],
            encoding="utf-8",
        )
        self.assertEqual(
            parse_dta_table(utf8_in_117)["rows"], [["中文", "世界"]]
        )

        # Format 118 is strict UTF-8 for fixed strings...
        bad_str = build_dta(
            118,
            [("text", "str8"), ("note", "strL")],
            [["café", "ok"]],
            encoding="latin-1",
        )
        with self.assertRaises(DtaTableError) as ctx:
            parse_dta_table(bad_str)
        self.assertIn("UTF-8", str(ctx.exception))

        # ... for strL text GSOs ...
        bad_strl = build_dta(
            118,
            [("text", "str8"), ("note", "strL")],
            [["ok", "café"]],
            encoding="latin-1",
        )
        with self.assertRaises(DtaTableError) as ctx:
            parse_dta_table(bad_strl)
        self.assertIn("UTF-8", str(ctx.exception))

        # ... and for variable names.
        bad_name = build_dta(
            118,
            [("café", "int")],
            [[1]],
            encoding="latin-1",
        )
        with self.assertRaises(DtaTableError) as ctx:
            parse_dta_table(bad_name)
        self.assertIn("variable name", str(ctx.exception))
        self.assertIn("UTF-8", str(ctx.exception))

    def test_strl_117_text_and_crosslinks(self) -> None:
        variables = [("id", "int"), ("a", "strL"), ("b", "strL")]
        rows = [[1, "same", "same"], [2, "same", "other"]]
        data = build_dta(
            117, variables, rows, encoding="ascii", share_strl=True
        )
        # "same" is defined once and shared across variables and observations.
        self.assertEqual(len(_gso_slices(data)), 2)
        result = parse_dta_table(data)
        self.assertEqual(
            result["rows"],
            [["1", "same", "same"], ["2", "same", "other"]],
        )

    def test_strl_binary_utf8_and_invalid_binary(self) -> None:
        for version in (117, 118):
            with self.subTest(version=version):
                encoding = "utf-8" if version == 118 else "latin-1"
                variables = [("id", "int"), ("blob", "strL")]
                rows = [
                    [1, b"raw-bytes"],
                    [2, b"utf8-\xe4\xb8\xad"],
                    [3, b""],
                ]
                data = build_dta(version, variables, rows, encoding=encoding)
                self.assertEqual(
                    parse_dta_table(data)["rows"],
                    [["1", "raw-bytes"], ["2", "utf8-中"], ["3", ""]],
                )

                invalid = build_dta(
                    version, variables, [[1, b"\xff\xfe"]], encoding=encoding
                )
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(invalid)
                message = str(ctx.exception)
                self.assertIn("binary strL", message)
                self.assertIn("UTF-8", message)

    def test_strl_malformed_records_rejected(self) -> None:
        for version in (117, 118):
            encoding = "utf-8" if version == 118 else "latin-1"
            endian = "little"
            o_width = 4 if version == 117 else 8
            base = build_dta(
                version,
                [("id", "int"), ("t", "strL")],
                [[1, "hello"]],
                byteorder="LSF",
                encoding=encoding,
            )

            with self.subTest(version=version, case="bad GSO signature"):
                gso = _gso_slices(base)[0]
                bad = _patched(base, gso["start"], b"GSX")
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("expected a GSO record", str(ctx.exception))

            with self.subTest(version=version, case="bad GSO type"):
                gso = _gso_slices(base)[0]
                bad = _patched(base, gso["type_pos"], b"\x83")
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("strL storage type 131", str(ctx.exception))

            with self.subTest(version=version, case="GSO length overflow"):
                gso = _gso_slices(base)[0]
                bad = _patched(base, gso["len_pos"], (999).to_bytes(4, endian))
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("declares 999 content", str(ctx.exception))

            with self.subTest(version=version, case="text GSO without NUL"):
                gso = _gso_slices(base)[0]
                last = gso["content_pos"] + gso["content_len"] - 1
                bad = _patched(base, last, b"X")
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("trailing NUL", str(ctx.exception))

            with self.subTest(version=version, case="GSO on non-strL variable"):
                gso = _gso_slices(base)[0]
                bad = _patched(base, gso["v_pos"], (1).to_bytes(4, endian))
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("which is not strL", str(ctx.exception))

            with self.subTest(version=version, case="GSO (0,0) definition"):
                gso = _gso_slices(base)[0]
                bad = _patched(base, gso["v_pos"], (0).to_bytes(4, endian))
                bad = _patched(bad, gso["o_pos"], (0).to_bytes(o_width, endian))
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("(0, 0)", str(ctx.exception))

            with self.subTest(version=version, case="GSO observation out of range"):
                gso = _gso_slices(base)[0]
                bad = _patched(
                    base, gso["o_pos"], (2).to_bytes(o_width, endian)
                )
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("references observation 2", str(ctx.exception))

            with self.subTest(version=version, case="undefined GSO reference"):
                ref_pos = _data_content_pos(base) + 2  # skip the int id cell
                bad = _patched(
                    base, ref_pos, _pack_vo(version, "LSF", 2, 2)
                )
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("undefined GSO (2, 2)", str(ctx.exception))

            with self.subTest(version=version, case="duplicate GSO definition"):
                two = build_dta(
                    version,
                    [("id", "int"), ("t", "strL")],
                    [[1, "one"], [2, "two"]],
                    encoding=encoding,
                )
                records = _gso_slices(two)
                self.assertEqual(len(records), 2)
                second = records[1]
                bad = _patched(
                    two, second["o_pos"], (1).to_bytes(o_width, endian)
                )
                with self.assertRaises(DtaTableError) as ctx:
                    parse_dta_table(bad)
                self.assertIn("duplicate GSO for (2, 1)", str(ctx.exception))

    def test_numeric_formatting(self) -> None:
        variables = [
            ("f", "float"),
            ("d", "double"),
            ("i", "int"),
            ("l", "long"),
        ]
        rows = [
            [0.1, 0.1, 42, -1],
            [1.0, 1.0, 0, 0],
            [1 / 3, 1 / 3, 7, 8],
            [1e20, 1e20, 1, 1],
            [1e-5, 1e-5, 2, 2],
            [1e16, 1e16, 3, 3],
            [0.0, 0.0, 4, 4],
            [-0.0, -0.0, 5, 5],
            [1234567.0, 1234567.0, 6, 6],
        ]
        data = build_dta(118, variables, rows, encoding="utf-8")
        expected = [
            ["0.1", "0.1", "42", "-1"],
            ["1.0", "1.0", "0", "0"],
            ["0.33333334", "0.3333333333333333", "7", "8"],
            ["1e+20", "1e+20", "1", "1"],
            ["1e-05", "1e-05", "2", "2"],
            ["1e+16", "1e+16", "3", "3"],
            ["0.0", "0.0", "4", "4"],
            ["-0.0", "-0.0", "5", "5"],
            ["1234567.0", "1234567.0", "6", "6"],
        ]
        self.assertEqual(parse_dta_table(data)["rows"], expected)

    def test_float_missing_boundaries(self) -> None:
        variables = [("f", "float"), ("d", "double")]
        rows = [
            [_Bits(0x7EFFFFFF), _Bits(0x7FDFFFFFFFFFFFFF)],
            [_Bits(0x7F000000), _Bits(0x7FE0000000000000)],
            [_Bits(0x7F800000), _Bits(0x7FF0000000000000)],
        ]
        for byteorder in ("LSF", "MSF"):
            with self.subTest(byteorder=byteorder):
                data = build_dta(
                    118, variables, rows, byteorder=byteorder, encoding="utf-8"
                )
                result = parse_dta_table(data)
                self.assertEqual(result["rows"][1:], [["", ""], ["", ""]])
                float_text, double_text = result["rows"][0]
                self.assertNotEqual(float_text, "")
                self.assertNotEqual(double_text, "")
                self.assertEqual(
                    struct.pack("<f", float(float_text)),
                    (0x7EFFFFFF).to_bytes(4, "little"),
                )
                self.assertEqual(
                    float(double_text),
                    struct.unpack(
                        "<d", (0x7FDFFFFFFFFFFFFF).to_bytes(8, "little")
                    )[0],
                )
                self.assertEqual(float_text, "1.7014117e+38")
                self.assertEqual(double_text, "8.988465674311579e+307")


if __name__ == "__main__":
    unittest.main()
