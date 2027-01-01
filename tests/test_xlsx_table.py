"""Tests for the safe, stdlib-only XLSX table reader.

Every workbook here is constructed in memory with :mod:`zipfile` so the tests
exercise the parser without third-party packages, Excel, or filesystem input.
"""

import inspect
import io
import struct
import unittest
import warnings
import zipfile
from unittest import mock
from xml.sax.saxutils import escape

from roundweft import xlsx_table
from roundweft.xlsx_table import XlsxTableError, parse_xlsx_table

XLSX_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

RETURN_KEYS = {
    "header",
    "rows",
    "blank",
    "sheet",
    "sheet_count",
    "header_row",
    "row_numbers",
}


def _attr(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def make_worksheet(rows: str, *, tail: str = "") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<worksheet xmlns="{XLSX_NS}"><sheetData>{rows}</sheetData>'
        f"{tail}</worksheet>"
    )


def make_workbook_xml(sheets: list[tuple[str, str]]) -> str:
    nodes = "".join(
        f'<sheet name="{_attr(name)}" sheetId="{index}" r:id="{_attr(rel_id)}"/>'
        for index, (name, rel_id) in enumerate(sheets, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<workbook xmlns="{XLSX_NS}" xmlns:r="{REL_NS}">'
        f"<sheets>{nodes}</sheets></workbook>"
    )


def make_relationships(items: list[tuple[str, str, str]]) -> str:
    nodes = "".join(
        f'<Relationship Id="{_attr(rel_id)}" '
        f'Type="{_attr(REL_NS + "/" + kind)}" Target="{_attr(target)}"/>'
        for rel_id, kind, target in items
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Relationships xmlns="{PKG_NS}">{nodes}</Relationships>'
    )


def make_shared_strings(inner: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<sst xmlns="{XLSX_NS}">{inner}</sst>'
    )


def make_zip(
    parts: dict[str, str | bytes],
    *,
    compression: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return stream.getvalue()


def build_book(
    rows: str,
    *,
    sheet_name: str = "Data",
    shared_inner: str | None = None,
    include_relationships: bool = True,
    target: str = "worksheets/sheet1.xml",
    extra_parts: dict[str, str | bytes] | None = None,
    workbook_xml: str | None = None,
    rels_xml: str | None = None,
    sheet_xml: str | None = None,
    sheet_tail: str = "",
) -> bytes:
    parts: dict[str, str | bytes] = {
        "xl/workbook.xml": (
            workbook_xml
            if workbook_xml is not None
            else make_workbook_xml([(sheet_name, "rId1")])
        ),
        "xl/worksheets/sheet1.xml": (
            sheet_xml
            if sheet_xml is not None
            else make_worksheet(rows, tail=sheet_tail)
        ),
    }
    if include_relationships:
        parts["xl/_rels/workbook.xml.rels"] = (
            rels_xml
            if rels_xml is not None
            else make_relationships([("rId1", "worksheet", target)])
        )
    if shared_inner is not None:
        parts["xl/sharedStrings.xml"] = make_shared_strings(shared_inner)
    if extra_parts:
        parts.update(extra_parts)
    return make_zip(parts)


def row_xml(number: int | None, cells: str = "") -> str:
    if number is None:
        return f"<row>{cells}</row>"
    return f'<row r="{number}">{cells}</row>'


def shared_cell(ref: str, index: int) -> str:
    return f'<c r="{ref}" t="s"><v>{index}</v></c>'


def inline_cell(ref: str, text: str, *, preserve: bool = False) -> str:
    space = ' xml:space="preserve"' if preserve else ""
    return (
        f'<c r="{ref}" t="inlineStr"><is><t{space}>{escape(text)}</t></is></c>'
    )


def number_cell(ref: str, raw: str) -> str:
    return f'<c r="{ref}"><v>{raw}</v></c>'


def patch_single_entry(
    data: bytes, *, flag_bits: int = 0, method: int | None = None
) -> bytes:
    """Patch flags/method in a one-entry ZIP's local and central headers."""

    raw = bytearray(data)
    local = raw.find(b"PK\x03\x04")
    central = raw.rfind(b"PK\x01\x02")
    if local < 0 or central < 0:
        raise AssertionError("helper expects one local and one central header")
    if struct.unpack_from("<I", raw, central + 42)[0] != local:
        raise AssertionError("helper expects a single-entry ZIP")
    if flag_bits:
        current = struct.unpack_from("<H", raw, local + 6)[0] | flag_bits
        struct.pack_into("<H", raw, local + 6, current)
        current = struct.unpack_from("<H", raw, central + 8)[0] | flag_bits
        struct.pack_into("<H", raw, central + 8, current)
    if method is not None:
        struct.pack_into("<H", raw, local + 8, method)
        struct.pack_into("<H", raw, central + 10, method)
    return bytes(raw)


class XlsxTableTestCase(unittest.TestCase):
    simple_book = build_book(row_xml(1, inline_cell("A1", "id")))

    def assertRejected(self, data: bytes, *needles: str, **kwargs) -> str:
        with self.assertRaises(ValueError) as caught:
            parse_xlsx_table(data, **kwargs)
        self.assertIsInstance(caught.exception, XlsxTableError)
        message = str(caught.exception)
        for needle in needles:
            self.assertIn(needle, message)
        return message

    # -- Basic value handling ----------------------------------------------

    def test_shared_strings_numbers_and_cached_formulas(self):
        shared = (
            "<si><t>id</t></si><si><t>value</t></si>"
            "<si><t>a</t></si><si><t>b</t></si>"
        )
        rows = (
            row_xml(
                1,
                shared_cell("A1", 0) + shared_cell("B1", 1),
            )
            + row_xml(
                2,
                shared_cell("A2", 2) + number_cell("B2", "0.4200"),
            )
            + row_xml(
                3,
                shared_cell("A3", 3) + '<c r="B3"><f>1+2</f><v>3</v></c>',
            )
        )
        result = parse_xlsx_table(build_book(rows, shared_inner=shared))
        self.assertEqual(result["header"], ["id", "value"])
        self.assertEqual(result["rows"], [["a", "0.4200"], ["b", "3"]])
        self.assertEqual(result["blank"], 0)
        self.assertEqual(result["sheet"], "Data")
        self.assertEqual(result["sheet_count"], 1)
        self.assertEqual(result["header_row"], 1)
        self.assertEqual(result["row_numbers"], [2, 3])
        self.assertEqual(set(result), RETURN_KEYS)
        for row in [result["header"], *result["rows"]]:
            self.assertTrue(all(isinstance(value, str) for value in row))

    def test_inline_strings_formulas_booleans_and_error_cells(self):
        rows = (
            row_xml(
                1,
                inline_cell("A1", "名称")
                + inline_cell("B1", "flag")
                + inline_cell("C1", "formula")
                + inline_cell("D1", "error")
                + inline_cell("E1", "number"),
            )
            + row_xml(
                2,
                inline_cell("A2", "中文")
                + '<c r="B2" t="b"><v>1</v></c>'
                + '<c r="C2"><f>SUM(1,2)</f><v>3.5</v></c>'
                + '<c r="D2" t="e"><v>#DIV/0!</v></c>'
                + '<c r="E2"><v>1E-05</v></c>',
            )
            + row_xml(
                3,
                '<c r="A3" t="inlineStr"><is><r><t>富</t></r>'
                '<r><t>文本</t></r>'
                '<rPh sb="0" eb="1"><t>フ</t></rPh></is></c>'
                + '<c r="B3" t="b"><v>0</v></c>'
                + '<c r="C3" t="str"><f>CONCAT()</f><v>cached</v></c>'
                + '<c r="D3" t="e"><v>#N/A</v></c>'
                + number_cell("E3", "42"),
            )
            + row_xml(
                4,
                '<c r="A4"><f>1+1</f></c>' + inline_cell("B4", "kept"),
            )
        )
        result = parse_xlsx_table(build_book(rows))
        self.assertEqual(
            result["header"], ["名称", "flag", "formula", "error", "number"]
        )
        self.assertEqual(
            result["rows"],
            [
                ["中文", "TRUE", "3.5", "#DIV/0!", "1E-05"],
                ["富文本", "FALSE", "cached", "#N/A", "42"],
                ["", "kept", "", "", ""],
            ],
        )
        self.assertEqual(result["row_numbers"], [2, 3, 4])
        self.assertEqual(result["blank"], 0)

    def test_shared_string_rich_text_unicode_and_whitespace(self):
        shared = (
            "<si><t>指标</t></si>"
            '<si><t xml:space="preserve">  留白  </t></si>'
            "<si><r><t>富</t></r><r><t>文本</t></r>"
            '<rPh sb="0" eb="1"><t>フ</t></rPh></si>'
            "<si><t>情绪&amp;波动 &lt;显著&gt; 😀</t></si>"
        )
        rows = (
            row_xml(1, shared_cell("A1", 0) + shared_cell("B1", 1))
            + row_xml(2, shared_cell("A2", 2) + shared_cell("B2", 3))
        )
        result = parse_xlsx_table(build_book(rows, shared_inner=shared))
        self.assertEqual(result["header"], ["指标", "  留白  "])
        self.assertEqual(
            result["rows"], [["富文本", "情绪&波动 <显著> 😀"]]
        )
        self.assertEqual(result["header_row"], 1)
        self.assertEqual(result["row_numbers"], [2])

    # -- Sparse cells, merged ranges, width, and physical rows ------------

    def test_sparse_rows_and_merged_cells_are_padded(self):
        rows = (
            row_xml(1, inline_cell("A1", "id") + inline_cell("C1", "value"))
            + row_xml(
                2, inline_cell("A2", "a") + number_cell("C2", "1")
            )
            + row_xml(3, inline_cell("A3", "merged"))
            + row_xml(4, inline_cell("B4", "middle"))
        )
        tail = '<mergeCells count="1"><mergeCell ref="A3:C3"/></mergeCells>'
        result = parse_xlsx_table(build_book(rows, sheet_tail=tail))
        self.assertEqual(result["header"], ["id", "", "value"])
        self.assertEqual(
            result["rows"],
            [
                ["a", "", "1"],
                ["merged", "", ""],
                ["", "middle", ""],
            ],
        )
        self.assertEqual(result["row_numbers"], [2, 3, 4])
        self.assertEqual(result["blank"], 0)

    def test_table_width_pads_both_header_and_rows(self):
        rows = (
            row_xml(1, inline_cell("A1", "id"))
            + row_xml(2, inline_cell("A2", "a") + inline_cell("C2", "extra"))
            + row_xml(3, inline_cell("A3", "b"))
        )
        result = parse_xlsx_table(build_book(rows))
        self.assertEqual(result["header"], ["id", "", ""])
        self.assertEqual(
            result["rows"], [["a", "", "extra"], ["b", "", ""]]
        )

    def test_blank_rows_gaps_and_physical_row_numbers(self):
        rows = (
            '<row r="1"/>'
            + row_xml(2, inline_cell("A2", "h"))
            + row_xml(3, number_cell("A3", "1"))
            + row_xml(
                4, '<c r="A4" t="inlineStr"><is><t></t></is></c>'
            )
            + row_xml(6, number_cell("A6", "2"))
            + row_xml(7, '<c r="A7"><f>1+1</f></c>')
            + row_xml(8, inline_cell("A8", " ", preserve=True))
            + '<row r="9"/>'
        )
        result = parse_xlsx_table(build_book(rows))
        self.assertEqual(result["header"], ["h"])
        self.assertEqual(result["rows"], [["1"], ["2"], [" "]])
        self.assertEqual(result["header_row"], 2)
        self.assertEqual(result["row_numbers"], [3, 6, 8])
        self.assertEqual(len(result["row_numbers"]), len(result["rows"]))
        # Empty rows: r=1 (explicit), r=4 (empty cell), gap r=5, r=7 (formula
        # without a cached value), r=9 (explicit trailing).
        self.assertEqual(result["blank"], 5)

    def test_header_only_table_has_no_data_rows(self):
        rows = (
            '<row r="2"></row>'
            + row_xml(3, inline_cell("A3", "only"))
            + '<row r="5"/>'
        )
        result = parse_xlsx_table(build_book(rows))
        self.assertEqual(result["header"], ["only"])
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["row_numbers"], [])
        self.assertEqual(result["header_row"], 3)
        # gap r=1, explicit empty r=2, gap r=4, explicit empty r=5.
        self.assertEqual(result["blank"], 4)

    def test_implicit_row_and_cell_references(self):
        rows = (
            "<row>"
            '<c t="inlineStr"><is><t>h1</t></is></c>'
            '<c t="inlineStr"><is><t>h2</t></is></c>'
            "</row>"
            "<row>"
            '<c t="inlineStr"><is><t>a</t></is></c>'
            "<c><v>1</v></c>"
            "</row>"
            '<row><c r="B3"><v>2</v></c></row>'
        )
        result = parse_xlsx_table(build_book(rows))
        self.assertEqual(result["header"], ["h1", "h2"])
        self.assertEqual(result["rows"], [["a", "1"], ["", "2"]])
        self.assertEqual(result["header_row"], 1)
        self.assertEqual(result["row_numbers"], [2, 3])
        self.assertEqual(result["blank"], 0)

    # -- Workbook/sheet selection ------------------------------------------

    def test_only_the_first_sheet_is_read(self):
        parts: dict[str, str | bytes] = {
            "xl/workbook.xml": make_workbook_xml(
                [("结果 & 备注", "rId1"), ("Other", "rId2")]
            ),
            "xl/_rels/workbook.xml.rels": make_relationships(
                [
                    ("rId1", "worksheet", "worksheets/sheet1.xml"),
                    ("rId2", "worksheet", "worksheets/sheet2.xml"),
                ]
            ),
            "xl/worksheets/sheet1.xml": make_worksheet(
                row_xml(1, inline_cell("A1", "值"))
                + row_xml(2, number_cell("A2", "1"))
            ),
            # Malformed on purpose: the second sheet must never be parsed.
            "xl/worksheets/sheet2.xml": b"<worksheet",
        }
        result = parse_xlsx_table(make_zip(parts))
        self.assertEqual(result["sheet"], "结果 & 备注")
        self.assertEqual(result["sheet_count"], 2)
        self.assertEqual(result["header"], ["值"])
        self.assertEqual(result["rows"], [["1"]])

    def test_xlsm_macro_part_is_ignored(self):
        data = build_book(
            row_xml(1, inline_cell("A1", "h"))
            + row_xml(2, number_cell("A2", "1")),
            sheet_name="Macros",
            extra_parts={"xl/vbaProject.bin": b"\x00\x01macro-bytes"},
        )
        result = parse_xlsx_table(data)
        self.assertEqual(result["sheet"], "Macros")
        self.assertEqual(result["rows"], [["1"]])

    # -- Empty / missing workbook structure --------------------------------

    def test_workbook_without_sheets_is_rejected(self):
        parts = {
            "xl/workbook.xml": (
                f'<workbook xmlns="{XLSX_NS}"><sheets/></workbook>'
            ),
            "xl/_rels/workbook.xml.rels": (
                f'<Relationships xmlns="{PKG_NS}"/>'
            ),
        }
        self.assertRejected(
            make_zip(parts), "workbook is empty", "no worksheets"
        )

    def test_empty_first_sheet_is_rejected(self):
        with self.subTest("no sheetData rows"):
            self.assertRejected(
                build_book(""), "first worksheet", "empty", "no non-empty rows"
            )
        with self.subTest("only blank rows"):
            self.assertRejected(
                build_book('<row r="1"/><row r="4"><c r="A4" s="1"/></row>'),
                "no non-empty rows",
            )
        with self.subTest("first sheet empty, second has data"):
            parts: dict[str, str | bytes] = {
                "xl/workbook.xml": make_workbook_xml(
                    [("Empty", "rId1"), ("Data", "rId2")]
                ),
                "xl/_rels/workbook.xml.rels": make_relationships(
                    [
                        ("rId1", "worksheet", "worksheets/sheet1.xml"),
                        ("rId2", "worksheet", "worksheets/sheet2.xml"),
                    ]
                ),
                "xl/worksheets/sheet1.xml": make_worksheet(""),
                "xl/worksheets/sheet2.xml": make_worksheet(
                    row_xml(1, inline_cell("A1", "ignored"))
                ),
            }
            self.assertRejected(
                make_zip(parts), "first worksheet", "no non-empty rows"
            )

    def test_missing_workbook_part_is_rejected(self):
        self.assertRejected(
            make_zip({"xl/worksheets/sheet1.xml": make_worksheet("")}),
            "workbook part",
            "missing",
        )
        self.assertRejected(make_zip({}), "workbook part", "missing")

    def test_missing_worksheet_part_is_rejected(self):
        data = build_book(
            row_xml(1, inline_cell("A1", "h")),
            target="worksheets/missing.xml",
        )
        self.assertRejected(
            data, "first worksheet part", "xl/worksheets/missing.xml", "missing"
        )

    def test_missing_relationships_fall_back_to_sheet1(self):
        data = build_book(
            row_xml(1, inline_cell("A1", "h"))
            + row_xml(2, number_cell("A2", "1")),
            include_relationships=False,
        )
        result = parse_xlsx_table(data)
        self.assertEqual(result["rows"], [["1"]])

    def test_absolute_relationship_target_is_resolved(self):
        data = build_book(
            row_xml(1, inline_cell("A1", "h")),
            rels_xml=make_relationships(
                [("rId1", "worksheet", "/xl/worksheets/sheet1.xml")]
            ),
        )
        result = parse_xlsx_table(data)
        self.assertEqual(result["header"], ["h"])

    def test_relationship_target_outside_package_is_rejected(self):
        data = build_book(
            row_xml(1, inline_cell("A1", "h")),
            target="../../../evil.xml",
        )
        self.assertRejected(data, "relationship", "outside the package")

    # -- Archives, XML, and document structure -----------------------------

    def test_bad_zip_inputs_raise_stable_value_error(self):
        valid = build_book(row_xml(1, inline_cell("A1", "h")))
        cases = {
            "not a zip": (b"not a zip archive at all", "not a valid ZIP archive"),
            "truncated": (valid[:-10], "not a valid ZIP archive"),
            "empty": (b"", "empty"),
            "ole/xls": (OLE_MAGIC + b"legacy-xls-bytes", "OLE compound file"),
        }
        for label, (data, needle) in cases.items():
            with self.subTest(case=label):
                self.assertRejected(data, needle)

    def test_malformed_xml_parts_are_rejected(self):
        self.assertRejected(
            build_book("", workbook_xml="<workbook"),
            "workbook",
            "not well-formed XML",
        )
        self.assertRejected(
            build_book("", sheet_xml="<worksheet"),
            "xl/worksheets/sheet1.xml",
            "not well-formed XML",
        )
        self.assertRejected(
            build_book(row_xml(1, inline_cell("A1", "h")), rels_xml="<Relationships"),
            "xl/_rels/workbook.xml.rels",
            "not well-formed XML",
        )
        self.assertRejected(
            build_book(
                row_xml(1, shared_cell("A1", 0)),
                extra_parts={"xl/sharedStrings.xml": b"<sst"},
            ),
            "xl/sharedStrings.xml",
            "not well-formed XML",
        )

    def test_wrong_document_roots_are_rejected(self):
        self.assertRejected(
            build_book("", workbook_xml=f'<notworkbook xmlns="{XLSX_NS}"/>'),
            "not a Workbook document",
        )
        self.assertRejected(
            build_book("", sheet_xml=f'<chartsheet xmlns="{XLSX_NS}"/>'),
            "not a Worksheet document",
        )
        self.assertRejected(
            build_book(
                row_xml(1, inline_cell("A1", "h")),
                rels_xml=f'<NotRelationships xmlns="{PKG_NS}"/>',
            ),
            "not a Relationships document",
        )
        self.assertRejected(
            build_book(
                row_xml(1, shared_cell("A1", 0)),
                extra_parts={
                    "xl/sharedStrings.xml": (
                        f'<notsst xmlns="{XLSX_NS}"><si><t>x</t></si></notsst>'
                    )
                },
            ),
            "not a Shared String Table document",
        )

    def test_doctype_and_entity_declarations_are_rejected(self):
        doctype = (
            '<!DOCTYPE worksheet ['
            '<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        )
        utf8_sheet = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            + doctype
            + f'<worksheet xmlns="{XLSX_NS}"><sheetData><row r="1">'
            '<c r="A1" t="inlineStr"><is><t>&xxe;</t></is></c>'
            "</row></sheetData></worksheet>"
        )
        self.assertRejected(
            build_book("", sheet_xml=utf8_sheet),
            "DOCTYPE or ENTITY",
            "xl/worksheets/sheet1.xml",
        )
        # A UTF-16 XML part must not smuggle the same declaration past the
        # byte-level check.
        utf16_sheet = (
            '<?xml version="1.0" encoding="UTF-16"?>'
            + doctype
            + f'<worksheet xmlns="{XLSX_NS}"><sheetData><row r="1">'
            '<c r="A1" t="inlineStr"><is><t>plain</t></is></c>'
            "</row></sheetData></worksheet>"
        ).encode("utf-16")
        self.assertRejected(
            build_book("", sheet_xml=utf16_sheet), "DOCTYPE or ENTITY"
        )

    # -- Shared strings ----------------------------------------------------

    def test_shared_string_reference_errors(self):
        shared = "<si><t>a</t></si><si><t>b</t></si>"
        with self.subTest("out of range"):
            data = build_book(
                row_xml(1, shared_cell("A1", 5)), shared_inner=shared
            )
            self.assertRejected(
                data,
                "cell A1 references shared string 5",
                "has 2 entries",
            )
        with self.subTest("non-numeric index"):
            data = build_book(
                row_xml(1, '<c r="A1" t="s"><v>abc</v></c>'),
                shared_inner=shared,
            )
            self.assertRejected(data, "invalid shared string index")
        with self.subTest("negative index"):
            data = build_book(
                row_xml(1, '<c r="A1" t="s"><v>-1</v></c>'),
                shared_inner=shared,
            )
            self.assertRejected(data, "invalid shared string index")
        with self.subTest("oversized numeric index"):
            data = build_book(
                row_xml(1, f'<c r="A1" t="s"><v>{"9" * 5000}</v></c>'),
                shared_inner=shared,
            )
            self.assertRejected(data, "invalid shared string index")
        with self.subTest("no shared strings part"):
            data = build_book(
                row_xml(1, shared_cell("A1", 0)),
                include_relationships=False,
            )
            self.assertRejected(data, "no shared strings part")
        with self.subTest("declared shared strings part is missing"):
            data = build_book(
                row_xml(1, shared_cell("A1", 0)),
                rels_xml=make_relationships(
                    [
                        ("rId1", "worksheet", "worksheets/sheet1.xml"),
                        ("rId2", "sharedStrings", "sharedStrings.xml"),
                    ]
                ),
            )
            self.assertRejected(
                data,
                "shared strings part",
                "xl/sharedStrings.xml",
                "missing",
            )

    def test_shared_string_count_cap(self):
        shared = (
            "<si><t>a</t></si><si><t>b</t></si><si><t>c</t></si>"
        )
        data = build_book(row_xml(1, shared_cell("A1", 0)), shared_inner=shared)
        with mock.patch.object(xlsx_table, "MAX_SHARED_STRINGS", 2):
            self.assertRejected(
                data, "shared string", "cap of 2 entries"
            )

    # -- Row / column caps --------------------------------------------------

    def test_max_rows_cap_excludes_header_and_blank_rows(self):
        rows = (
            row_xml(1, inline_cell("A1", "h"))
            + row_xml(2, number_cell("A2", "1"))
            + '<row r="3"/>'
            + row_xml(4, number_cell("A4", "2"))
        )
        data = build_book(rows)
        result = parse_xlsx_table(data, max_rows=2)
        self.assertEqual(result["rows"], [["1"], ["2"]])
        self.assertEqual(result["row_numbers"], [2, 4])
        self.assertEqual(result["blank"], 1)
        self.assertRejected(data, "max_rows cap", "cap of 1", max_rows=1)

        header_only = build_book(row_xml(1, inline_cell("A1", "h")))
        result = parse_xlsx_table(header_only, max_rows=0)
        self.assertEqual(result["header"], ["h"])
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["row_numbers"], [])
        with_data = build_book(
            row_xml(1, inline_cell("A1", "h"))
            + row_xml(2, number_cell("A2", "1"))
        )
        self.assertRejected(with_data, "max_rows cap of 0", max_rows=0)

    def test_max_columns_cap_and_empty_far_cells(self):
        rows = (
            row_xml(
                1,
                inline_cell("A1", "a")
                + inline_cell("B1", "b")
                + inline_cell("C1", "c"),
            )
            + row_xml(
                2,
                number_cell("A2", "1")
                + number_cell("B2", "2")
                + number_cell("C2", "3"),
            )
        )
        data = build_book(rows)
        result = parse_xlsx_table(data, max_columns=3)
        self.assertEqual(len(result["header"]), 3)
        self.assertRejected(data, "max_columns cap of 2", max_columns=2)

        styled_empty = build_book(
            row_xml(1, inline_cell("A1", "a") + '<c r="Z1" s="1"/>')
        )
        result = parse_xlsx_table(styled_empty, max_columns=2)
        self.assertEqual(result["header"], ["a"])
        self.assertEqual(result["rows"], [])

    def test_invalid_caps_are_rejected(self):
        cases = [
            {"max_rows": -1},
            {"max_rows": "5"},
            {"max_rows": True},
            {"max_columns": -1},
            {"max_columns": None},
            {"max_columns": True},
        ]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                name = next(iter(kwargs))
                self.assertRejected(
                    self.simple_book, name, "non-negative integer", **kwargs
                )

    # -- API shape and input handling --------------------------------------

    def test_default_api_and_return_shape(self):
        signature = inspect.signature(parse_xlsx_table)
        self.assertEqual(
            list(signature.parameters), ["data", "max_rows", "max_columns"]
        )
        self.assertEqual(signature.parameters["max_rows"].default, 200_000)
        self.assertEqual(signature.parameters["max_columns"].default, 1_000)
        self.assertEqual(
            signature.parameters["max_rows"].kind,
            inspect.Parameter.KEYWORD_ONLY,
        )
        self.assertEqual(
            signature.parameters["max_columns"].kind,
            inspect.Parameter.KEYWORD_ONLY,
        )
        self.assertEqual(xlsx_table.DEFAULT_MAX_ROWS, 200_000)
        self.assertEqual(xlsx_table.DEFAULT_MAX_COLUMNS, 1_000)
        # Locked safety envelope (documented in the module docstring).
        self.assertEqual(xlsx_table.MAX_XLSX_BYTES, 32 * 1024 * 1024)
        self.assertEqual(xlsx_table.MAX_ZIP_MEMBERS, 256)
        self.assertEqual(xlsx_table.MAX_ZIP_ENTRY_BYTES, 16 * 1024 * 1024)
        self.assertEqual(xlsx_table.MAX_ZIP_TOTAL_BYTES, 64 * 1024 * 1024)
        self.assertEqual(xlsx_table.MAX_COMPRESSION_RATIO, 100)
        self.assertEqual(xlsx_table.MAX_XML_PART_BYTES, 16 * 1024 * 1024)
        self.assertEqual(xlsx_table.MAX_SHARED_STRINGS, 1_000_000)
        self.assertEqual(xlsx_table.XLSX_MAX_ROWS, 1_048_576)
        self.assertEqual(xlsx_table.XLSX_MAX_COLUMNS, 16_384)
        self.assertGreaterEqual(
            xlsx_table.MAX_ZIP_TOTAL_BYTES,
            xlsx_table.MAX_ZIP_ENTRY_BYTES,
        )

        original = bytes(self.simple_book)
        first = parse_xlsx_table(self.simple_book)
        second = parse_xlsx_table(self.simple_book)
        self.assertEqual(first, second)
        self.assertEqual(self.simple_book, original)
        self.assertEqual(set(first), RETURN_KEYS)
        self.assertEqual(first["header"], ["id"])
        self.assertEqual(first["rows"], [])
        self.assertEqual(first["row_numbers"], [])
        self.assertEqual(first["header_row"], 1)
        self.assertEqual(first["blank"], 0)
        self.assertEqual(first["sheet"], "Data")
        self.assertEqual(first["sheet_count"], 1)

    def test_bytes_like_inputs_are_accepted_and_other_types_rejected(self):
        book = build_book(
            row_xml(1, inline_cell("A1", "h"))
            + row_xml(2, number_cell("A2", "1"))
        )
        expected = parse_xlsx_table(book)
        self.assertEqual(parse_xlsx_table(bytearray(book)), expected)
        self.assertEqual(parse_xlsx_table(memoryview(book)), expected)
        for bad in ("text", None, 123, ["not", "bytes"]):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError) as caught:
                    parse_xlsx_table(bad)  # type: ignore[arg-type]
                self.assertIsInstance(caught.exception, XlsxTableError)
                self.assertIn("must be bytes", str(caught.exception))

    # -- Fixed ZIP/XML safety limits ---------------------------------------

    def test_zip_member_cap(self):
        too_many = make_zip({f"m{index}.txt": b"x" for index in range(257)})
        self.assertRejected(
            too_many, "has 257 members", "256-member cap"
        )
        at_limit = make_zip({f"m{index}.txt": b"x" for index in range(256)})
        self.assertRejected(at_limit, "workbook part", "missing")

    def test_compression_ratio_cap(self):
        bomb = make_zip(
            {"xl/worksheets/sheet1.xml": b"0" * (2 * 1024 * 1024)},
            compression=zipfile.ZIP_DEFLATED,
        )
        self.assertRejected(
            bomb, "compression ratio", "100:1 cap", "xl/worksheets/sheet1.xml"
        )

    def test_zip_entry_size_cap(self):
        data = make_zip(
            {"xl/worksheets/sheet1.xml": b"x" * 600},
            compression=zipfile.ZIP_STORED,
        )
        with mock.patch.object(xlsx_table, "MAX_ZIP_ENTRY_BYTES", 512):
            self.assertRejected(
                data, "600 uncompressed bytes", "512-byte entry cap"
            )

    def test_zip_total_size_cap(self):
        data = make_zip(
            {"a.bin": b"x" * 600, "b.bin": b"y" * 600},
            compression=zipfile.ZIP_STORED,
        )
        with mock.patch.object(xlsx_table, "MAX_ZIP_TOTAL_BYTES", 1000):
            self.assertRejected(
                data, "1200 uncompressed bytes", "1000-byte total cap"
            )

    def test_input_size_cap(self):
        book = build_book(row_xml(1, inline_cell("A1", "h")))
        cap = len(book) - 1
        self.assertGreater(cap, 0)
        with mock.patch.object(xlsx_table, "MAX_XLSX_BYTES", cap):
            self.assertRejected(
                book, f"{len(book)} bytes", f"{cap}-byte input cap"
            )

    def test_xml_part_size_cap(self):
        data = build_book(
            row_xml(1, inline_cell("A1", "x" * 2000))
        )
        with mock.patch.object(xlsx_table, "MAX_XML_PART_BYTES", 1024):
            self.assertRejected(
                data,
                "xl/worksheets/sheet1.xml",
                "XML part cap",
                "1024-byte",
            )

    def test_encrypted_zip_entries_are_rejected(self):
        base = make_zip(
            {"xl/workbook.xml": b"<workbook/>"},
            compression=zipfile.ZIP_STORED,
        )
        cases = [
            ("standard encryption", {"flag_bits": 0x1}, "encrypted"),
            ("strong encryption", {"flag_bits": 0x40}, "encrypted"),
            ("AES method", {"method": 99}, "AES encryption"),
        ]
        for label, changes, needle in cases:
            with self.subTest(case=label):
                self.assertRejected(
                    patch_single_entry(base, **changes), needle, "not supported"
                )

    def test_unsupported_compression_method_is_rejected(self):
        base = make_zip(
            {"xl/workbook.xml": b"<workbook/>"},
            compression=zipfile.ZIP_STORED,
        )
        self.assertRejected(
            patch_single_entry(base, method=12),
            "unsupported compression method 12",
            "stored and deflate",
        )

    def test_duplicate_zip_members_are_rejected(self):
        stream = io.BytesIO()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with zipfile.ZipFile(stream, "w") as archive:
                archive.writestr("xl/workbook.xml", "<workbook/>")
                archive.writestr("xl/workbook.xml", "<workbook/>")
        self.assertRejected(
            stream.getvalue(), "duplicate member", "xl/workbook.xml"
        )

    # -- Cell and row reference validation ---------------------------------

    def test_invalid_cell_references_are_rejected(self):
        cases = {
            "A0": "is invalid",
            "1A": "is invalid",
            "AAAA1": "is invalid",
            "XFE1": "outside the worksheet grid",
            "A1048577": "outside the worksheet grid",
        }
        for ref, needle in cases.items():
            with self.subTest(ref=ref):
                rows = row_xml(
                    1,
                    f'<c r="{ref}" t="inlineStr"><is><t>x</t></is></c>',
                )
                self.assertRejected(
                    build_book(rows), f"cell reference '{ref}'", needle
                )

    def test_invalid_row_references_are_rejected(self):
        with self.subTest("zero row"):
            self.assertRejected(
                build_book(row_xml(0, inline_cell("A1", "x"))),
                "row reference '0'",
                "is invalid",
            )
        with self.subTest("row beyond grid"):
            self.assertRejected(
                build_book(row_xml(1_048_577, inline_cell("A1", "x"))),
                "row reference '1048577'",
                "outside the worksheet grid",
            )

    def test_out_of_order_or_duplicate_rows_are_rejected(self):
        with self.subTest("descending"):
            rows = row_xml(2, inline_cell("A2", "h")) + row_xml(
                1, inline_cell("A1", "x")
            )
            self.assertRejected(
                build_book(rows), "row 1", "out of ascending order"
            )
        with self.subTest("duplicate"):
            rows = row_xml(1, inline_cell("A1", "h")) + row_xml(
                1, inline_cell("A1", "again")
            )
            self.assertRejected(
                build_book(rows), "row 1", "out of ascending order"
            )


if __name__ == "__main__":
    unittest.main()
