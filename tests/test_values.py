import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from roundweft.value_checks import (
    AMBIGUOUS,
    DEFAULT_APPROX_TOLERANCE,
    FAILED,
    REPORT_VERSION,
    UNSUPPORTED,
    VALUE_OPS,
    VALUE_STATUSES,
    VERIFIED,
    ValueCheckError,
    build_value_report,
)

XLSX_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def write_xlsx(path: Path) -> None:
    """Write a small workbook covering numeric and non-numeric cell types."""
    workbook = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<workbook xmlns="{XLSX_NS}" xmlns:r="{REL_NS}"><sheets>'
        '<sheet name="Data" sheetId="1" r:id="rId1"/>'
        '<sheet name="Other" sheetId="2" r:id="rId2"/>'
        "</sheets></workbook>"
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Relationships xmlns="{PKG_NS}">'
        f'<Relationship Id="rId1" Type="{REL_NS}/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{REL_NS}/worksheet" '
        'Target="worksheets/sheet2.xml"/>'
        "</Relationships>"
    )
    shared_values = [
        "metric",  # 0
        "value",  # 1
        "p_joint",  # 2
        "coef",  # 3
        "stars",  # 4
        "0.042***",  # 5
        "textnum",  # 6
        "0.042",  # 7
        "flag",  # 8
        "empty",  # 9
        "formula",  # 10
        "problem",  # 11
        "pct",  # 12
        "4.2%",  # 13
        "sci",  # 14
        "dateval",  # 15
    ]
    shared = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<sst xmlns="{XLSX_NS}">'
        + "".join(f"<si><t>{value}</t></si>" for value in shared_values)
        + "</sst>"
    )
    sheet_one = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<worksheet xmlns="{XLSX_NS}"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c>'
        '<c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>2</v></c>'
        '<c r="B2"><v>0.042</v></c></row>'
        '<row r="3"><c r="A3" t="s"><v>3</v></c>'
        '<c r="B3"><v>-0.31</v></c></row>'
        '<row r="4"><c r="A4" t="s"><v>4</v></c>'
        '<c r="B4" t="s"><v>5</v></c></row>'
        '<row r="5"><c r="A5" t="s"><v>6</v></c>'
        '<c r="B5" t="s"><v>7</v></c></row>'
        '<row r="6"><c r="A6" t="s"><v>8</v></c>'
        '<c r="B6" t="b"><v>1</v></c></row>'
        '<row r="7"><c r="A7" t="s"><v>9</v></c></row>'
        '<row r="8"><c r="A8" t="s"><v>10</v></c>'
        '<c r="B8"><f>0.05</f><v>0.05</v></c></row>'
        '<row r="9"><c r="A9" t="s"><v>11</v></c>'
        '<c r="B9" t="e"><v>#DIV/0!</v></c></row>'
        '<row r="10"><c r="A10" t="s"><v>12</v></c>'
        '<c r="B10" t="s"><v>13</v></c></row>'
        '<row r="11"><c r="A11" t="s"><v>14</v></c>'
        '<c r="B11"><v>4.2E-2</v></c></row>'
        '<row r="12"><c r="A12" t="s"><v>15</v></c>'
        '<c r="B12" t="d"><v>2024-01-02T00:00:00</v></c></row>'
        "</sheetData></worksheet>"
    )
    sheet_two = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<worksheet xmlns="{XLSX_NS}"><sheetData>'
        '<row r="1"><c r="A1"><v>0.5</v></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>0.5</t></is></c></row>'
        "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", relationships)
        archive.writestr("xl/sharedStrings.xml", shared)
        archive.writestr("xl/worksheets/sheet1.xml", sheet_one)
        archive.writestr("xl/worksheets/sheet2.xml", sheet_two)


def assertion(
    path="results.csv",
    locator="study=base; spec=main",
    op="lt",
    expected=0.05,
    field="p_joint",
    **extra,
):
    item = {
        "path": path,
        "locator": locator,
        "field": field,
        "op": op,
        "expected": expected,
    }
    item.update(extra)
    return item


def group(assertions, group_id="V-01-1", statement="stated value", **extra):
    item = {
        "id": group_id,
        "statement": statement,
        "assertions": list(assertions),
    }
    item.update(extra)
    return item


def make_audit(
    rounds, project_id="proj-1", envelope_id="env-1", envelope_version=3
):
    return {
        "project": {"id": project_id, "title": "Fixture"},
        "envelope": {"id": envelope_id, "version": envelope_version},
        "rounds": [
            {"id": round_id, "value_checks": checks}
            for round_id, checks in rounds
        ],
    }


class ValueCheckBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "results.csv").write_text(
            "study,spec,p_joint,coef,note\n"
            "base,main,0.042,0.31,main specification\n"
            "base,alt,0.061,0.28,alternative specification\n"
            "pilot,main,0.049,0.12,pilot specification\n"
            "boundary,main,0.05,0.11,at the threshold\n"
            "stars,main,0.042***,0.31,significance markers\n"
            "se,main,(0.042),0.31,parenthesized value\n"
            "blank,main,,0.31,empty cell\n"
            "text,main,not_reported,0.31,text cell\n"
            "sci,main,4.2e-2,0.31,scientific notation\n"
            "neg,main,-0.042,-0.31,negative value\n"
            "percent,main,4.2%,0.31,percent\n"
            "nan,main,nan,0.31,text nan\n"
            'comma,main,"1,234.5",0.31,thousands separator\n',
            encoding="utf-8",
        )
        (self.root / "family.tsv").write_text(
            "family\toutcome\tp_joint\n"
            "change\tprimary\t0.031\n"
            "persistence\tprimary\t0.078\n",
            encoding="utf-8",
        )
        (self.root / "dupes.csv").write_text(
            "study,p_joint,p_joint\nbase,0.042,0.050\n", encoding="utf-8"
        )
        (self.root / "short.csv").write_text(
            "study,p_joint,coef\nbase,0.042,0.31\nshort,0.049\n",
            encoding="utf-8",
        )
        (self.root / "sub").mkdir()
        (self.root / "sub" / "nested.csv").write_text(
            "metric,value\np_joint,0.042\n", encoding="utf-8"
        )
        (self.root / "notes.md").write_text(
            "# Notes\n\n0.042\n", encoding="utf-8"
        )
        (self.root / "legacy.xls").write_bytes(b"\xd0\xcf\x11\xe0old-xls")
        (self.root / "blob.bin").write_bytes(b"\x00\x01\x02binary")
        write_xlsx(self.root / "book.xlsx")
        (self.root / "bad.xlsx").write_bytes(b"not a zip")

    def build(self, checks, round_id="R01"):
        return build_value_report(
            make_audit([(round_id, checks)]), self.root
        )

    def one(self, item):
        report = self.build([group([item])])
        return report["checks"][0]["assertions"][0], report["checks"][0]


class CsvValueTests(ValueCheckBase):
    def test_every_op_can_verify(self):
        cases = [
            ("eq", 0.042),
            ("ne", 0.05),
            ("lt", 0.05),
            ("le", 0.05),
            ("gt", 0.01),
            ("ge", 0.042),
            ("approx", 0.042),
        ]
        for op, expected in cases:
            with self.subTest(op=op):
                result, check = self.one(assertion(op=op, expected=expected))
                self.assertEqual(result["status"], VERIFIED)
                self.assertEqual(result["actual"], 0.042)
                self.assertEqual(check["status"], VERIFIED)
                self.assertIn("row 2", result["reason"])
                self.assertIn("p_joint", result["reason"])

    def test_every_op_can_fail(self):
        cases = [
            ("eq", 0.043),
            ("ne", 0.042),
            ("lt", 0.042),
            ("le", 0.041),
            ("gt", 0.042),
            ("ge", 0.043),
            ("approx", 0.0421),
        ]
        for op, expected in cases:
            with self.subTest(op=op):
                result, check = self.one(assertion(op=op, expected=expected))
                self.assertEqual(result["status"], FAILED)
                self.assertEqual(result["actual"], 0.042)
                self.assertEqual(check["status"], FAILED)
                self.assertTrue(result["reason"])

    def test_negative_values(self):
        locator = "study=neg; spec=main"
        cases = [
            ("eq", -0.042, VERIFIED),
            ("lt", -0.02, VERIFIED),
            ("gt", -0.05, VERIFIED),
            ("le", -0.042, VERIFIED),
            ("ge", -0.042, VERIFIED),
            ("ne", -0.041, VERIFIED),
            ("eq", -0.041, FAILED),
            ("gt", -0.042, FAILED),
        ]
        for op, expected, status in cases:
            with self.subTest(op=op, expected=expected):
                result, _ = self.one(
                    assertion(locator=locator, op=op, expected=expected)
                )
                self.assertEqual(result["status"], status)
                self.assertEqual(result["actual"], -0.042)

    def test_scientific_notation_in_table(self):
        result, _ = self.one(
            assertion(
                locator="study=sci; spec=main",
                op="eq",
                expected=0.042,
            )
        )
        self.assertEqual(result["status"], VERIFIED)
        self.assertEqual(result["actual"], 0.042)

    def test_locator_selects_single_data_row(self):
        cases = [
            ("results.csv", "study=base; spec=main", "p_joint", 0.042),
            ("results.csv", "study=pilot; spec=main", "p_joint", 0.049),
            ("results.csv", "row=2", "p_joint", 0.042),
            ("results.csv", "cell=C2", "p_joint", 0.042),
            (
                "results.csv",
                "columns=p_joint; study=base; spec=alt",
                "p_joint",
                0.061,
            ),
            ("family.tsv", "family=change; outcome=primary", "p_joint", 0.031),
            ("sub/nested.csv", "metric=p_joint", "value", 0.042),
        ]
        for path, locator, field, expected in cases:
            with self.subTest(path=path, locator=locator):
                result, check = self.one(
                    assertion(
                        path=path,
                        locator=locator,
                        field=field,
                        op="eq",
                        expected=expected,
                    )
                )
                self.assertEqual(result["status"], VERIFIED)
                self.assertEqual(result["actual"], expected)
                self.assertEqual(result["path"], path)
                self.assertEqual(check["status"], VERIFIED)

    def test_single_row_resolution_uses_exactly_one_matched_row(self):
        result, _ = self.one(
            assertion(
                path="results.csv",
                locator="study=pilot; spec=main",
                op="eq",
                expected=0.049,
            )
        )
        self.assertEqual(result["status"], VERIFIED)
        self.assertEqual(result["actual"], 0.049)

    def test_match_on_several_rows_is_ambiguous(self):
        result, check = self.one(
            assertion(locator="study=base", op="lt", expected=0.05)
        )
        self.assertEqual(result["status"], AMBIGUOUS)
        self.assertIsNone(result["actual"])
        self.assertIn("2 data rows", result["reason"])
        self.assertIn("2, 3", result["reason"])
        self.assertEqual(check["status"], AMBIGUOUS)

    def test_header_row_and_non_row_locators_are_unsupported(self):
        header, _ = self.one(
            assertion(locator="row=1", op="eq", expected=0.042)
        )
        self.assertEqual(header["status"], UNSUPPORTED)
        self.assertIsNone(header["actual"])
        self.assertIn("header", header["reason"])
        for locator in ("columns=p_joint", "text=0.042"):
            with self.subTest(locator=locator):
                result, _ = self.one(
                    assertion(locator=locator, op="eq", expected=0.042)
                )
                self.assertEqual(result["status"], UNSUPPORTED)
                self.assertIsNone(result["actual"])
                self.assertIn("does not select a data row", result["reason"])

    def test_whole_file_partial_and_unparsed_locators_are_unsupported(self):
        for locator in (
            "whole file",
            "all rows",
            "pilot",
            "columns=p_joint; whole file",
            "",
        ):
            with self.subTest(locator=locator):
                result, check = self.one(
                    assertion(locator=locator, op="eq", expected=0.042)
                )
                self.assertEqual(result["status"], UNSUPPORTED)
                self.assertIsNone(result["actual"])
                self.assertIn("does not resolve a single value", result["reason"])
                self.assertEqual(check["status"], UNSUPPORTED)

    def test_unresolved_locators_and_missing_files_fail(self):
        cases = [
            ("results.csv", "study=nowhere"),
            ("results.csv", "study=base; spec=nowhere"),
            ("results.csv", "study=base; spec=main; row=3"),
            ("results.csv", "missing_column=1"),
            ("no_such.csv", "row=2"),
        ]
        for path, locator in cases:
            with self.subTest(locator=locator):
                result, check = self.one(
                    assertion(path=path, locator=locator)
                )
                self.assertEqual(result["status"], FAILED)
                self.assertIsNone(result["actual"])
                self.assertEqual(check["status"], FAILED)

    def test_missing_file_reason_is_clear(self):
        result, _ = self.one(
            assertion(path="no_such.csv", locator="row=2")
        )
        self.assertEqual(result["status"], FAILED)
        self.assertIn("missing evidence file", result["reason"])
        self.assertIn("no_such.csv", result["reason"])

    def test_missing_field_is_failed(self):
        result, _ = self.one(assertion(field="not_a_column"))
        self.assertEqual(result["status"], FAILED)
        self.assertIn("not a column", result["reason"])
        self.assertIn("available columns", result["reason"])
        for field in (None, ""):
            with self.subTest(field=field):
                item = assertion()
                item["field"] = field
                missing, _ = self.one(item)
                self.assertEqual(missing["status"], FAILED)
                self.assertIn("field is required", missing["reason"])

    def test_empty_and_short_target_cells_fail(self):
        empty, _ = self.one(
            assertion(locator="study=blank; spec=main")
        )
        self.assertEqual(empty["status"], FAILED)
        self.assertIsNone(empty["actual"])
        self.assertIn("is empty", empty["reason"])
        short, _ = self.one(
            assertion(
                path="short.csv",
                locator="study=short",
                field="coef",
            )
        )
        self.assertEqual(short["status"], FAILED)
        self.assertIsNone(short["actual"])
        self.assertIn("has no cell", short["reason"])

    def test_duplicate_header_field_is_ambiguous(self):
        result, _ = self.one(
            assertion(
                path="dupes.csv",
                locator="study=base",
                field="p_joint",
            )
        )
        self.assertEqual(result["status"], AMBIGUOUS)
        self.assertIsNone(result["actual"])
        self.assertIn("2 times", result["reason"])

    def test_non_numeric_display_strings_are_never_coerced(self):
        cases = [
            ("stars", "0.042***"),
            ("se", "(0.042)"),
            ("text", "not_reported"),
            ("percent", "4.2%"),
            ("nan", "nan"),
            ("comma", "1,234.5"),
        ]
        for study, raw in cases:
            with self.subTest(study=study):
                result, check = self.one(
                    assertion(
                        locator=f"study={study}; spec=main",
                        op="eq",
                        expected=0.042,
                    )
                )
                self.assertEqual(result["status"], UNSUPPORTED)
                self.assertEqual(result["actual"], raw)
                self.assertIn("not a plain numeric value", result["reason"])
                self.assertEqual(check["status"], UNSUPPORTED)

    def test_unsupported_ops_and_invalid_expected_or_tolerance(self):
        cases = [
            ({"op": "between", "expected": 0.042}, "unsupported op"),
            ({"op": "EQ", "expected": 0.042}, "unsupported op"),
            ({"op": "eq", "expected": "0.042"}, "expected must be a finite"),
            ({"op": "eq", "expected": True}, "expected must be a finite"),
            (
                {"op": "eq", "expected": 0.042, "tolerance": -0.001},
                "tolerance must be a non-negative finite",
            ),
            (
                {"op": "eq", "expected": 0.042, "tolerance": "0.001"},
                "tolerance must be a non-negative finite",
            ),
            (
                {"op": "eq", "expected": 0.042, "tolerance": float("inf")},
                "tolerance must be a non-negative finite",
            ),
        ]
        for overrides, phrase in cases:
            with self.subTest(overrides=overrides):
                item = assertion(**overrides)
                result, _ = self.one(item)
                self.assertEqual(result["status"], UNSUPPORTED)
                self.assertIsNone(result["actual"])
                self.assertIn(phrase, result["reason"])
        nan_result, _ = self.one(
            assertion(op="eq", expected=float("nan"))
        )
        self.assertEqual(nan_result["status"], UNSUPPORTED)
        self.assertIn("expected must be a finite", nan_result["reason"])
        huge_result, _ = self.one(assertion(op="eq", expected=10**400))
        self.assertEqual(huge_result["status"], UNSUPPORTED)
        self.assertIn("expected must be a finite", huge_result["reason"])

    def test_tolerance_equality_and_approximation(self):
        cases = [
            ({"op": "eq", "expected": 0.0424, "tolerance": 0.0005}, VERIFIED),
            ({"op": "eq", "expected": 0.0426, "tolerance": 0.0005}, FAILED),
            ({"op": "eq", "expected": 0.043, "tolerance": 0.001}, VERIFIED),
            ({"op": "ne", "expected": 0.043, "tolerance": 0.001}, FAILED),
            ({"op": "eq", "expected": 0.0420000001}, FAILED),
            ({"op": "approx", "expected": 0.0420000005}, VERIFIED),
            ({"op": "approx", "expected": 0.042000002}, FAILED),
            ({"op": "ne", "expected": 0.0424, "tolerance": 0.0005}, FAILED),
            ({"op": "ne", "expected": 0.044, "tolerance": 0.0005}, VERIFIED),
        ]
        for overrides, status in cases:
            with self.subTest(overrides=overrides):
                result, _ = self.one(assertion(**overrides))
                self.assertEqual(result["status"], status)
                self.assertEqual(result["actual"], 0.042)

    def test_tolerance_guard_band_for_ordering_ops(self):
        cases = [
            # lt: inside the guard band cannot be verified
            (
                {"op": "lt", "expected": 0.045, "tolerance": 0.005},
                FAILED,
            ),
            # lt: clearly below the band verifies
            (
                {"op": "lt", "expected": 0.0425, "tolerance": 0.0001},
                VERIFIED,
            ),
            # le: within tolerance above the threshold is accepted
            (
                {"op": "le", "expected": 0.0415, "tolerance": 0.001},
                VERIFIED,
            ),
            (
                {"op": "le", "expected": 0.0405, "tolerance": 0.001},
                FAILED,
            ),
            # gt: inside the guard band cannot be verified
            (
                {"op": "gt", "expected": 0.0415, "tolerance": 0.001},
                FAILED,
            ),
            # ge: within tolerance below the threshold is accepted
            (
                {"op": "ge", "expected": 0.0425, "tolerance": 0.001},
                VERIFIED,
            ),
            (
                {"op": "ge", "expected": 0.0435, "tolerance": 0.001},
                FAILED,
            ),
        ]
        for overrides, status in cases:
            with self.subTest(overrides=overrides):
                result, _ = self.one(assertion(**overrides))
                self.assertEqual(result["status"], status)

    def test_strict_boundary_claim_still_fails_with_tolerance(self):
        result, _ = self.one(
            assertion(
                locator="study=boundary; spec=main",
                op="lt",
                expected=0.05,
                tolerance=1e-9,
            )
        )
        self.assertEqual(result["status"], FAILED)
        self.assertEqual(result["actual"], 0.05)
        self.assertIn("not less than expected", result["reason"])

    def test_unsupported_file_kinds(self):
        cases = [
            ("notes.md", "line=3"),
            ("legacy.xls", "whole file"),
            ("blob.bin", "whole file"),
            ("bad.xlsx", "cell=Data!A1"),
        ]
        for path, locator in cases:
            with self.subTest(path=path):
                result, _ = self.one(
                    assertion(
                        path=path,
                        locator=locator,
                        op="eq",
                        expected=0.042,
                    )
                )
                expected_status = (
                    FAILED if path == "bad.xlsx" else UNSUPPORTED
                )
                self.assertEqual(result["status"], expected_status)
                self.assertIsNone(result["actual"])

    def test_text_file_kind_reason(self):
        result, _ = self.one(
            assertion(path="notes.md", locator="line=3")
        )
        self.assertEqual(result["status"], UNSUPPORTED)
        self.assertIn("file kind 'text'", result["reason"])


class XlsxValueTests(ValueCheckBase):
    def xlsx_assertion(self, locator, op="eq", expected=0.042, **extra):
        return assertion(
            path="book.xlsx",
            locator=locator,
            field=None,
            op=op,
            expected=expected,
            **extra,
        )

    def test_numeric_cells_verify(self):
        cases = [
            ("cell=Data!B2", 0.042, "eq", 0.042),
            ("sheet=Data; cell=B2", 0.042, "lt", 0.05),
            ("cell=B2", 0.042, "ge", 0.042),
            ("cell=Data!B3", -0.31, "lt", -0.3),
            ("cell=Data!B8", 0.05, "le", 0.05),
            ("cell=Data!B11", 0.042, "approx", 0.042),
            ("cell=Other!A1", 0.5, "gt", 0.4),
        ]
        for locator, actual, op, expected in cases:
            with self.subTest(locator=locator):
                result, check = self.one(
                    self.xlsx_assertion(locator, op=op, expected=expected)
                )
                self.assertEqual(result["status"], VERIFIED)
                self.assertEqual(result["actual"], actual)
                self.assertIsNone(result["field"])
                self.assertEqual(result["path"], "book.xlsx")
                self.assertEqual(check["status"], VERIFIED)

    def test_field_key_omitted_for_xlsx(self):
        item = {
            "path": "book.xlsx",
            "locator": "cell=Data!B2",
            "op": "eq",
            "expected": 0.042,
        }
        result, _ = self.one(item)
        self.assertEqual(result["status"], VERIFIED)
        self.assertIsNone(result["field"])

    def test_numeric_mismatch_fails_with_actual_value(self):
        result, _ = self.one(
            self.xlsx_assertion("cell=Data!B2", op="eq", expected=0.043)
        )
        self.assertEqual(result["status"], FAILED)
        self.assertEqual(result["actual"], 0.042)
        self.assertIn("does not equal expected 0.043", result["reason"])

    def test_missing_xlsx_targets_fail(self):
        cases = [
            "cell=Data!C99",
            "cell=Data!B7",
            "cell=Nope!A1",
            "cell=Data!A1; cell=Data!C99",
        ]
        for locator in cases:
            with self.subTest(locator=locator):
                result, _ = self.one(
                    self.xlsx_assertion(locator, op="eq", expected=0.042)
                )
                self.assertEqual(result["status"], FAILED)
                self.assertIsNone(result["actual"])

    def test_missing_workbook_fails(self):
        result, _ = self.one(
            assertion(
                path="missing.xlsx",
                locator="cell=Data!A1",
                field=None,
                op="eq",
                expected=0.042,
            )
        )
        self.assertEqual(result["status"], FAILED)
        self.assertIn("missing evidence file", result["reason"])

    def test_non_numeric_cells_are_unsupported(self):
        cases = [
            ("cell=Data!B4", "0.042***", "text cell"),
            ("cell=Data!B5", "0.042", "text cell"),
            ("cell=Data!B6", "1", "boolean cell"),
            ("cell=Data!B9", "#DIV/0!", "error value"),
            ("cell=Data!B12", "2024-01-02T00:00:00", "date cell"),
            ("cell=Other!A2", "0.5", "text cell"),
        ]
        for locator, actual, phrase in cases:
            with self.subTest(locator=locator):
                expected = 0.5 if actual == "0.5" else 0.042
                result, check = self.one(
                    self.xlsx_assertion(locator, expected=expected)
                )
                self.assertEqual(result["status"], UNSUPPORTED)
                self.assertEqual(result["actual"], actual)
                self.assertIn(phrase, result["reason"])
                self.assertEqual(check["status"], UNSUPPORTED)

    def test_locator_forms_are_checked(self):
        range_result, _ = self.one(
            self.xlsx_assertion("range=Data!B2:B3")
        )
        self.assertEqual(range_result["status"], UNSUPPORTED)
        self.assertIn("range locators", range_result["reason"])

        sheet_only, _ = self.one(self.xlsx_assertion("sheet=Data"))
        self.assertEqual(sheet_only["status"], UNSUPPORTED)
        self.assertIn("does not select a cell", sheet_only["reason"])

        multi, _ = self.one(
            self.xlsx_assertion("cells=Data!B2,Data!B3")
        )
        self.assertEqual(multi["status"], AMBIGUOUS)
        self.assertIn("2 cells", multi["reason"])

    def test_embedded_sheet_and_named_sheet_precedence(self):
        cases = [
            ("sheet=Other; cell=Data!B2", 0.042),
            ("sheet=Data; cell=Other!A1", 0.5),
            ("sheet=Other; cell=A1", 0.5),
            ("sheet=Data; sheet=Other; cell=Other!A1", 0.5),
            ("cells=Data!B2,Data!B2", 0.042),
            ("cell=Data!B2; cell=Data!B2", 0.042),
        ]
        for locator, expected in cases:
            with self.subTest(locator=locator):
                result, _ = self.one(
                    self.xlsx_assertion(locator, op="eq", expected=expected)
                )
                self.assertEqual(result["status"], VERIFIED)
                self.assertEqual(result["actual"], expected)

    def test_same_address_on_two_sheets_is_ambiguous(self):
        # Data!A1 and Other!A1 both exist; matched["cells"] dedupes to ["A1"],
        # so the sheet must come from the locator's cell targets instead.
        result, _ = self.one(
            self.xlsx_assertion(
                "cells=Data!A1,Other!A1", op="eq", expected=0.5
            )
        )
        self.assertEqual(result["status"], AMBIGUOUS)
        self.assertIsNone(result["actual"])
        self.assertIn("different cell targets", result["reason"])
        self.assertIn("Data!A1", result["reason"])
        self.assertIn("Other!A1", result["reason"])

    def test_field_must_be_omitted_for_xlsx(self):
        item = assertion(
            path="book.xlsx",
            locator="cell=Data!B2",
            field="p_joint",
            op="eq",
            expected=0.042,
        )
        result, _ = self.one(item)
        self.assertEqual(result["status"], UNSUPPORTED)
        self.assertIn("field must be omitted", result["reason"])

    def test_whole_file_xlsx_locator_is_unsupported(self):
        result, _ = self.one(self.xlsx_assertion("whole file"))
        self.assertEqual(result["status"], UNSUPPORTED)
        self.assertIsNone(result["actual"])


class ReportShapeTests(ValueCheckBase):
    def test_constants(self):
        self.assertEqual(
            VALUE_OPS, ("eq", "ne", "lt", "le", "gt", "ge", "approx")
        )
        self.assertEqual(
            VALUE_STATUSES,
            ("verified", "failed", "ambiguous", "unsupported"),
        )
        self.assertEqual(
            (VERIFIED, FAILED, AMBIGUOUS, UNSUPPORTED), VALUE_STATUSES
        )
        self.assertEqual(REPORT_VERSION, "0.1")
        self.assertEqual(DEFAULT_APPROX_TOLERANCE, 1e-9)

    def test_value_ops_match_schema(self):
        from roundweft.schema import VALUE_OPS as SCHEMA_VALUE_OPS

        self.assertEqual(VALUE_OPS, SCHEMA_VALUE_OPS)

    def test_report_shape_metadata_and_notes(self):
        data = make_audit(
            [
                (
                    "R01",
                    [
                        group(
                            [
                                assertion(
                                    op="lt",
                                    expected=0.05,
                                    tolerance=1e-9,
                                )
                            ],
                            group_id="V-01-1",
                            statement="p_joint is below 0.05",
                            note="main specification, table 2",
                        )
                    ],
                ),
                ("R02", []),
                (
                    "R03",
                    [
                        group(
                            [assertion(op="eq", expected=0.043)],
                            group_id="V-03-1",
                            statement="p_joint equals 0.043",
                        )
                    ],
                ),
            ]
        )
        report = build_value_report(data, self.root)
        self.assertEqual(
            set(report),
            {"report_version", "project_id", "envelope", "checks", "summary"},
        )
        self.assertEqual(report["report_version"], "0.1")
        self.assertEqual(report["project_id"], "proj-1")
        self.assertEqual(report["envelope"], {"id": "env-1", "version": 3})
        self.assertEqual([check["round_id"] for check in report["checks"]], ["R01", "R03"])
        first, second = report["checks"]
        self.assertEqual(
            set(first),
            {"round_id", "id", "statement", "note", "status", "assertions"},
        )
        self.assertEqual(first["id"], "V-01-1")
        self.assertEqual(first["statement"], "p_joint is below 0.05")
        self.assertEqual(first["note"], "main specification, table 2")
        self.assertEqual(first["status"], VERIFIED)
        self.assertEqual(second["status"], FAILED)
        self.assertNotIn("note", second)
        verified_assertion = first["assertions"][0]
        self.assertEqual(
            set(verified_assertion),
            {
                "path",
                "locator",
                "field",
                "op",
                "expected",
                "tolerance",
                "actual",
                "status",
                "reason",
            },
        )
        self.assertEqual(verified_assertion["tolerance"], 1e-9)
        self.assertEqual(verified_assertion["actual"], 0.042)
        failed_assertion = second["assertions"][0]
        self.assertNotIn("tolerance", failed_assertion)
        self.assertEqual(
            set(failed_assertion),
            {
                "path",
                "locator",
                "field",
                "op",
                "expected",
                "actual",
                "status",
                "reason",
            },
        )
        self.assertEqual(
            report["summary"],
            {
                "groups": 2,
                "assertions": 2,
                "verified": 1,
                "failed": 1,
                "ambiguous": 0,
                "unsupported": 0,
                "all_verified": False,
            },
        )
        self.assertEqual(
            json.loads(json.dumps(report)), report
        )
        self.assertNotIn(str(self.root), json.dumps(report))

    def test_group_status_precedence(self):
        cases = [
            ("G-verified", [assertion(op="lt", expected=0.05)], VERIFIED),
            (
                "G-failed",
                [
                    assertion(op="lt", expected=0.05),
                    assertion(op="eq", expected=0.043),
                ],
                FAILED,
            ),
            (
                "G-ambiguous",
                [
                    assertion(op="lt", expected=0.05),
                    assertion(locator="study=base", op="lt", expected=0.05),
                ],
                AMBIGUOUS,
            ),
            (
                "G-unsupported",
                [
                    assertion(op="lt", expected=0.05),
                    assertion(
                        locator="study=stars; spec=main",
                        op="eq",
                        expected=0.042,
                    ),
                ],
                UNSUPPORTED,
            ),
            (
                "G-ambiguous-unsupported",
                [
                    assertion(locator="study=base", op="lt", expected=0.05),
                    assertion(
                        locator="study=stars; spec=main",
                        op="eq",
                        expected=0.042,
                    ),
                ],
                AMBIGUOUS,
            ),
            (
                "G-failed-ambiguous",
                [
                    assertion(locator="study=base", op="lt", expected=0.05),
                    assertion(op="eq", expected=0.043),
                ],
                FAILED,
            ),
            ("G-empty", [], UNSUPPORTED),
        ]
        groups = [
            group(assertions, group_id=group_id, statement=group_id)
            for group_id, assertions, _ in cases
        ]
        report = self.build(groups)
        self.assertEqual(
            [check["status"] for check in report["checks"]],
            [status for _, _, status in cases],
        )
        self.assertEqual(
            report["summary"],
            {
                "groups": 7,
                "assertions": 11,
                "verified": 4,
                "failed": 2,
                "ambiguous": 3,
                "unsupported": 2,
                "all_verified": False,
            },
        )

    def test_all_verified_summary(self):
        report = self.build(
            [
                group(
                    [
                        assertion(op="lt", expected=0.05),
                        assertion(op="ge", expected=0.042),
                    ],
                    group_id="V-01-1",
                ),
                group(
                    [assertion(locator="row=4", op="lt", expected=0.05)],
                    group_id="V-01-2",
                ),
            ]
        )
        self.assertEqual(
            report["summary"],
            {
                "groups": 2,
                "assertions": 3,
                "verified": 3,
                "failed": 0,
                "ambiguous": 0,
                "unsupported": 0,
                "all_verified": True,
            },
        )

    def test_empty_reports_are_vacuously_all_verified(self):
        reports = [
            build_value_report(make_audit([("R01", [])]), self.root),
            build_value_report(
                {
                    "project": {"id": "proj-1"},
                    "envelope": {"id": "env-1", "version": 3},
                    "rounds": [{"id": "R01"}],
                },
                self.root,
            ),
            build_value_report(
                {
                    "project": {"id": "proj-1"},
                    "envelope": {"id": "env-1", "version": 3},
                    "rounds": [],
                },
                self.root,
            ),
        ]
        for report in reports:
            with self.subTest(rounds=len(report["checks"])):
                self.assertEqual(report["checks"], [])
                self.assertEqual(
                    report["summary"],
                    {
                        "groups": 0,
                        "assertions": 0,
                        "verified": 0,
                        "failed": 0,
                        "ambiguous": 0,
                        "unsupported": 0,
                        "all_verified": True,
                    },
                )

    def test_actual_types_are_json_safe(self):
        missing_item = assertion(path="missing.csv", locator="row=2")
        report = self.build(
            [
                group(
                    [
                        assertion(op="eq", expected=0.042),
                        assertion(
                            locator="study=stars; spec=main",
                            op="eq",
                            expected=0.042,
                        ),
                        missing_item,
                    ]
                )
            ]
        )
        verified, unsupported_value, missing = report["checks"][0][
            "assertions"
        ]
        self.assertIsInstance(verified["actual"], float)
        self.assertIsInstance(unsupported_value["actual"], str)
        self.assertIsNone(missing["actual"])
        self.assertEqual(missing["status"], FAILED)
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_unsafe_and_absolute_paths_fail_without_leaking_root(self):
        outside = str((self.root.parent / "outside.csv").resolve())
        for path in ("../outside.csv", outside):
            with self.subTest(path=path):
                result, _ = self.one(
                    assertion(path=path, locator="row=2")
                )
                self.assertEqual(result["status"], FAILED)
                self.assertIsNone(result["actual"])
                self.assertIn("unsafe evidence path", result["reason"])
                self.assertFalse(result["path"].startswith("/"))
                self.assertNotIn(str(self.root), json.dumps(result))

    def test_report_building_is_read_only(self):
        before = {
            item.relative_to(self.root).as_posix(): item.read_bytes()
            for item in self.root.rglob("*")
            if item.is_file()
        }
        report = self.build(
            [
                group(
                    [
                        assertion(op="eq", expected=0.042),
                        assertion(path="book.xlsx", locator="cell=Data!B2", field=None, op="eq", expected=0.042),
                    ]
                )
            ]
        )
        self.assertTrue(report["summary"]["all_verified"])
        after = {
            item.relative_to(self.root).as_posix(): item.read_bytes()
            for item in self.root.rglob("*")
            if item.is_file()
        }
        self.assertEqual(before, after)


class FatalErrorTests(ValueCheckBase):
    def test_value_check_error_is_value_error(self):
        self.assertTrue(issubclass(ValueCheckError, ValueError))

    def test_non_mapping_record(self):
        with self.assertRaises(ValueCheckError):
            build_value_report([], self.root)
        with self.assertRaises(ValueCheckError):
            build_value_report("not a record", self.root)

    def test_project_root_must_be_a_directory(self):
        with self.assertRaises(ValueCheckError) as caught:
            build_value_report(
                make_audit([("R01", [])]), self.root / "no-such-dir"
            )
        self.assertIn("project root is not a directory", str(caught.exception))
        with self.assertRaises(ValueCheckError):
            build_value_report(
                make_audit([("R01", [])]), self.root / "results.csv"
            )

    def test_rounds_must_be_a_list(self):
        with self.assertRaises(ValueCheckError):
            build_value_report({"rounds": "bad"}, self.root)
        with self.assertRaises(ValueCheckError):
            build_value_report({"rounds": [1]}, self.root)

    def test_value_checks_must_be_a_list(self):
        data = {
            "project": {"id": "proj-1"},
            "envelope": {"id": "env-1", "version": 3},
            "rounds": [{"id": "R01", "value_checks": "bad"}],
        }
        with self.assertRaises(ValueCheckError):
            build_value_report(data, self.root)

    def test_malformed_groups_and_assertions(self):
        malformed = [
            make_audit([("R01", ["not-a-group"])]),
            make_audit([("R01", [{"id": "V-1", "statement": "s"}])]),
            make_audit(
                [
                    (
                        "R01",
                        [
                            {
                                "id": "V-1",
                                "statement": "s",
                                "assertions": ["not-an-assertion"],
                            }
                        ],
                    )
                ]
            ),
        ]
        for data in malformed:
            with self.subTest(data=data):
                with self.assertRaises(ValueCheckError):
                    build_value_report(data, self.root)


if __name__ == "__main__":
    unittest.main()
