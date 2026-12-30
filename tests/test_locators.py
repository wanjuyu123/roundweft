import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from roundweft.locators import (
    FAILED,
    PARTIAL,
    UNPARSED,
    VERIFIED,
    WHOLE_FILE,
    summarize_locators,
    verify_reference,
    verify_references,
)

XLSX_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def write_xlsx(path: Path) -> None:
    workbook = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<workbook xmlns="{XLSX_NS}" xmlns:r="{REL_NS}"><sheets>'
        '<sheet name="Data" sheetId="1" r:id="rId1"/>'
        '<sheet name="Other" sheetId="2" r:id="rId2"/>'
        "</sheets></workbook>"
    )
    relationships = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<Relationships xmlns="{PKG_NS}">'
        f'<Relationship Id="rId1" Type="{REL_NS}/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{REL_NS}/worksheet" '
        'Target="worksheets/sheet2.xml"/>'
        "</Relationships>"
    )
    shared = (
        f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{XLSX_NS}">'
        "<si><t>wave</t></si><si><t>outcome</t></si><si><t>pilot</t></si>"
        "<si><t>delayed_recall</t></si><si><t>followup</t></si></sst>"
    )
    sheet_one = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<worksheet xmlns="{XLSX_NS}"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c>'
        '<c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>2</v></c>'
        '<c r="B2" t="s"><v>3</v></c><c r="C2"><v>0.42</v></c></row>'
        '<row r="3"><c r="A3" t="s"><v>4</v></c>'
        '<c r="B3" t="s"><v>3</v></c></row>'
        "</sheetData></worksheet>"
    )
    sheet_two = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<worksheet xmlns="{XLSX_NS}"><sheetData>'
        '<row r="1"><c r="A1" t="inlineStr"><is><t>extra</t></is></c></row>'
        "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", relationships)
        archive.writestr("xl/sharedStrings.xml", shared)
        archive.writestr("xl/worksheets/sheet1.xml", sheet_one)
        archive.writestr("xl/worksheets/sheet2.xml", sheet_two)


class LocatorTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "results.csv").write_text(
            "wave,outcome,model,spec,note\n"
            "pilot,delayed_recall,M1,base,adjusted for prior attainment\n"
            "pilot,immediate_recall,M2,base,secondary outcome\n"
            "followup,delayed_recall,M3,alt,6-month follow-up\n"
            "followup,delayed_recall,M4,alt,secondary outcome\n",
            encoding="utf-8",
        )
        (self.root / "estimates.csv").write_text(
            "spec,estimate\nannual,0.42\nbase,0.31\n", encoding="utf-8"
        )
        (self.root / "models.csv").write_text(
            "model,outcome\nAR1,3\nboth,0\n", encoding="utf-8"
        )
        (self.root / "family.tsv").write_text(
            "family\toutcome\tspec\n"
            "change\tprimary_outcome\th3\n"
            "persistence\tprimary_outcome\th2\n",
            encoding="utf-8",
        )
        (self.root / "notes.md").write_text(
            "# Notes\n\n## Round 01\nline four\nline five\n", encoding="utf-8"
        )
        (self.root / "script.py").write_text(
            "\n".join(f"value = {index}" for index in range(1, 61)) + "\n",
            encoding="utf-8",
        )
        (self.root / "blob.bin").write_bytes(b"\x00\x01\x02binary")
        (self.root / "legacy.xls").write_bytes(b"\xd0\xcf\x11\xe0old-xls")
        write_xlsx(self.root / "book.xlsx")
        (self.root / "bad.xlsx").write_bytes(b"not a zip")

    def check(self, path: str, locator: str) -> dict:
        return verify_reference({"path": path, "locator": locator}, self.root)

    # -- CSV / TSV ---------------------------------------------------------

    def test_field_clauses_are_anded(self):
        result = self.check("results.csv", "wave=pilot; outcome=delayed_recall")
        self.assertEqual(result["status"], VERIFIED)
        self.assertEqual(result["kind"], "csv")
        self.assertEqual(result["matched"]["rows"], [2])
        self.assertEqual(len(result["clauses"]), 2)
        self.assertTrue(all(c["status"] == VERIFIED for c in result["clauses"]))
        self.assertEqual(result["clauses"][0]["kind"], "field")

    def test_field_intersection_and_missing_value(self):
        result = self.check("results.csv", "wave=pilot; outcome=immediate_recall")
        self.assertEqual(result["status"], VERIFIED)
        self.assertEqual(result["matched"]["rows"], [3])

        missing = self.check(
            "results.csv", "wave=followup; outcome=immediate_recall"
        )
        self.assertEqual(missing["status"], FAILED)
        self.assertEqual(missing["matched"]["rows"], [])
        self.assertTrue(
            any("no data row matches" in c["detail"] for c in missing["clauses"])
        )

    def test_bad_field_reports_available_columns(self):
        result = self.check("estimates.csv", "model=annual")
        self.assertEqual(result["status"], FAILED)
        self.assertEqual(result["clauses"][0]["status"], FAILED)
        self.assertIn("column 'model' not found", result["reason"])
        self.assertIn("spec", result["reason"])
        self.assertEqual(result["matched"]["rows"], [])

    def test_missing_value_and_empty_value(self):
        result = self.check("results.csv", "wave=missing")
        self.assertEqual(result["status"], FAILED)
        self.assertIn("column 'wave' exists but no data row matches", result["reason"])

        empty = self.check("results.csv", "wave=")
        self.assertEqual(empty["status"], FAILED)
        self.assertIn("empty value", empty["reason"])

    def test_slash_alternatives_and_range_tokens(self):
        range_result = self.check("results.csv", "model=M1..4; spec=base")
        self.assertEqual(range_result["status"], VERIFIED)
        self.assertEqual(range_result["matched"]["rows"], [2, 3])

        slash_result = self.check("results.csv", "wave=pilot/followup; spec=base")
        self.assertEqual(slash_result["status"], VERIFIED)
        self.assertEqual(slash_result["matched"]["rows"], [2, 3])

        values = self.check("results.csv", "spec=base/alt")
        self.assertEqual(values["status"], VERIFIED)
        self.assertEqual(values["matched"]["rows"], [2, 3, 4, 5])

    def test_note_value_with_spaces(self):
        result = self.check("results.csv", "note=adjusted for prior attainment")
        self.assertEqual(result["status"], VERIFIED)
        self.assertEqual(result["matched"]["rows"], [2])

    def test_row_locators(self):
        single = self.check("results.csv", "row=2")
        self.assertEqual(single["status"], VERIFIED)
        self.assertEqual(single["matched"]["rows"], [2])

        span = self.check("results.csv", "rows=2-3")
        self.assertEqual(span["status"], VERIFIED)
        self.assertEqual(span["matched"]["rows"], [2, 3])

        outside = self.check("results.csv", "row=9")
        self.assertEqual(outside["status"], FAILED)
        self.assertIn("out of range", outside["reason"])

    def test_column_existence_clauses(self):
        result = self.check("results.csv", "columns wave, outcome")
        self.assertEqual(result["status"], VERIFIED)
        self.assertEqual(result["matched"]["columns"], ["wave", "outcome"])
        self.assertEqual(result["matched"]["rows"], [])

        compact = self.check("results.csv", "columns=wave,outcome")
        self.assertEqual(compact["status"], VERIFIED)

        missing = self.check("results.csv", "columns wave, missing")
        self.assertEqual(missing["status"], FAILED)
        self.assertIn("missing column(s): missing", missing["reason"])
        self.assertEqual(missing["matched"]["columns"], ["wave"])

    def test_tsv_field_clauses(self):
        result = self.check(
            "family.tsv", "family=change; outcome=primary_outcome; spec=h3"
        )
        self.assertEqual(result["status"], VERIFIED)
        self.assertEqual(result["kind"], "tsv")
        self.assertEqual(result["matched"]["rows"], [2])

    def test_csv_cell_locator(self):
        result = self.check("results.csv", "cell=B2")
        self.assertEqual(result["status"], VERIFIED)
        self.assertEqual(result["matched"]["cells"], ["B2"])
        self.assertEqual(result["matched"]["rows"], [2])

        outside = self.check("results.csv", "cell=Z2")
        self.assertEqual(outside["status"], FAILED)

        qualified = self.check("results.csv", "cell=Data!B2")
        self.assertEqual(qualified["status"], FAILED)
        self.assertIn("only supported for XLSX", qualified["reason"])

    def test_whole_file_and_all_rows_are_coarse(self):
        whole = self.check("results.csv", "whole file")
        self.assertEqual(whole["status"], WHOLE_FILE)
        self.assertEqual(whole["matched"]["rows"], [])
        self.assertEqual(whole["clauses"][0]["kind"], "whole_file")

        all_rows = self.check("results.csv", "all rows")
        self.assertEqual(all_rows["status"], WHOLE_FILE)
        self.assertEqual(all_rows["clauses"][0]["kind"], "all_rows")

        alias = self.check("results.csv", "all")
        self.assertEqual(alias["status"], WHOLE_FILE)

    def test_partial_when_one_clause_is_unparsed(self):
        result = self.check("models.csv", "model=AR1/both; outcome 8项")
        self.assertEqual(result["status"], PARTIAL)
        self.assertEqual(
            [clause["status"] for clause in result["clauses"]],
            [VERIFIED, UNPARSED],
        )
        self.assertEqual(result["clauses"][0]["kind"], "field")
        self.assertIn("1 of 2 clauses verified", result["reason"])

    def test_bare_text_on_table_is_unparsed_but_text_clause_works(self):
        bare = self.check("results.csv", "compatible")
        self.assertEqual(bare["status"], UNPARSED)
        self.assertEqual(bare["clauses"][0]["status"], UNPARSED)

        explicit = self.check("results.csv", "text=delayed_recall")
        self.assertEqual(explicit["status"], VERIFIED)
        self.assertEqual(explicit["matched"]["lines"], [2, 4, 5])

        missing = self.check("results.csv", "text=nonexistent")
        self.assertEqual(missing["status"], FAILED)

    # -- Text / code -------------------------------------------------------

    def test_text_line_locators(self):
        plain = self.check("script.py", "45")
        self.assertEqual(plain["status"], VERIFIED)
        self.assertEqual(plain["matched"]["lines"], [45])

        span = self.check("script.py", "59-60")
        self.assertEqual(span["status"], VERIFIED)
        self.assertEqual(span["matched"]["lines"], [59, 60])

        keyword = self.check("script.py", "lines=1-3")
        self.assertEqual(keyword["status"], VERIFIED)
        self.assertEqual(keyword["matched"]["lines"], [1, 2, 3])

        single = self.check("script.py", "line=2")
        self.assertEqual(single["status"], VERIFIED)
        self.assertEqual(single["matched"]["lines"], [2])

    def test_out_of_range_line_fails(self):
        result = self.check("notes.md", "lines 1-20")
        self.assertEqual(result["status"], FAILED)
        self.assertIn("out of range", result["reason"])
        self.assertIn("5 lines", result["reason"])

        beyond = self.check("script.py", "61")
        self.assertEqual(beyond["status"], FAILED)

        zero = self.check("script.py", "line=0")
        self.assertEqual(zero["status"], FAILED)

    def test_text_literal_search(self):
        result = self.check("notes.md", "Round 01")
        self.assertEqual(result["status"], VERIFIED)
        self.assertEqual(result["matched"]["lines"], [3])
        self.assertEqual(result["clauses"][0]["kind"], "text")

        explicit = self.check("notes.md", "text=Round 01")
        self.assertEqual(explicit["status"], VERIFIED)

        missing = self.check("notes.md", "Round 09")
        self.assertEqual(missing["status"], FAILED)
        self.assertIn("not found", missing["reason"])

        wrong_case = self.check("notes.md", "round 01")
        self.assertEqual(wrong_case["status"], FAILED)

    def test_unsupported_clauses_on_text_are_unparsed(self):
        columns = self.check("notes.md", "columns a, b")
        self.assertEqual(columns["status"], UNPARSED)
        self.assertIn("only supported for CSV/TSV", columns["reason"])

        sheet = self.check("notes.md", "sheet=Data")
        self.assertEqual(sheet["status"], UNPARSED)

    def test_whole_file_text(self):
        result = self.check("notes.md", "whole file")
        self.assertEqual(result["status"], WHOLE_FILE)

    # -- XLSX --------------------------------------------------------------

    def test_xlsx_sheet_and_cell_locators(self):
        sheet = self.check("book.xlsx", "sheet=Data")
        self.assertEqual(sheet["status"], VERIFIED)
        self.assertEqual(sheet["matched"]["sheets"], ["Data"])

        missing_sheet = self.check("book.xlsx", "sheet=Nope")
        self.assertEqual(missing_sheet["status"], FAILED)
        self.assertIn("available worksheets: Data, Other", missing_sheet["reason"])

        cell = self.check("book.xlsx", "cell=B2")
        self.assertEqual(cell["status"], VERIFIED)
        self.assertEqual(cell["matched"]["cells"], ["B2"])
        self.assertEqual(cell["matched"]["sheets"], ["Data"])

        qualified = self.check("book.xlsx", "cell=Other!A1")
        self.assertEqual(qualified["status"], VERIFIED)
        self.assertEqual(qualified["matched"]["sheets"], ["Other"])

        empty = self.check("book.xlsx", "cell=C1")
        self.assertEqual(empty["status"], FAILED)
        self.assertIn("empty or missing", empty["reason"])

        combined = self.check("book.xlsx", "sheet=Data; cell=B2")
        self.assertEqual(combined["status"], VERIFIED)

    def test_xlsx_range_locators(self):
        inside = self.check("book.xlsx", "range=A1:B2")
        self.assertEqual(inside["status"], VERIFIED)
        self.assertEqual(inside["matched"]["ranges"], ["A1:B2"])

        qualified = self.check("book.xlsx", "range=Data!A1:C3")
        self.assertEqual(qualified["status"], VERIFIED)

        beyond = self.check("book.xlsx", "range=A1:C9")
        self.assertEqual(beyond["status"], FAILED)
        self.assertIn("extends beyond the used range", beyond["reason"])

        outside = self.check("book.xlsx", "range=D1:D2")
        self.assertEqual(outside["status"], FAILED)

        reversed_range = self.check("book.xlsx", "range=B2:A1")
        self.assertEqual(reversed_range["status"], FAILED)

    def test_xlsx_sheet_clause_scopes_bare_cell_and_range(self):
        scoped_valid = self.check("book.xlsx", "sheet=Data; range=A1:B2")
        self.assertEqual(scoped_valid["status"], VERIFIED)

        # Other only has A1.  Both of these would have passed by falling back
        # to the first sheet (Data, used range A1:C3).
        scoped_range = self.check("book.xlsx", "sheet=Other; range=A1:B2")
        self.assertEqual(scoped_range["status"], FAILED)
        self.assertIn("worksheet 'Other'", scoped_range["reason"])

        scoped_cell = self.check("book.xlsx", "sheet=Other; cell=B2")
        self.assertEqual(scoped_cell["status"], FAILED)
        self.assertIn("worksheet 'Other'", scoped_cell["reason"])

        existing = self.check("book.xlsx", "sheet=Other; cell=A1")
        self.assertEqual(existing["status"], VERIFIED)

        # Clause order must not change which worksheet a bare reference uses.
        reversed_order = self.check("book.xlsx", "range=A1:B2; sheet=Other")
        self.assertEqual(reversed_order["status"], FAILED)
        self.assertIn("worksheet 'Other'", reversed_order["reason"])

        # An embedded Sheet! reference still wins over the sheet clause.
        embedded = self.check("book.xlsx", "sheet=Other; cell=Data!B2")
        self.assertEqual(embedded["status"], VERIFIED)
        self.assertEqual(embedded["matched"]["cells"], ["B2"])
        self.assertEqual(embedded["matched"]["sheets"], ["Other", "Data"])

    def test_xlsx_multiple_named_sheets_make_bare_references_ambiguous(self):
        cell = self.check("book.xlsx", "sheet=Data; sheet=Other; cell=B2")
        self.assertEqual(cell["status"], PARTIAL)
        cell_clause = cell["clauses"][-1]
        self.assertEqual(cell_clause["status"], UNPARSED)
        self.assertIn("ambiguous worksheet", cell_clause["detail"])

        span = self.check("book.xlsx", "sheet=Data; sheet=Other; range=A1:B2")
        self.assertEqual(span["status"], PARTIAL)
        range_clause = span["clauses"][-1]
        self.assertEqual(range_clause["status"], UNPARSED)
        self.assertIn("ambiguous worksheet", range_clause["detail"])

        # A fully qualified reference stays checkable despite multiple sheets.
        explicit = self.check(
            "book.xlsx", "sheet=Data; sheet=Other; cell=Other!A1"
        )
        self.assertEqual(explicit["status"], VERIFIED)

    def test_xlsx_unsupported_forms_and_bad_workbook(self):
        rows = self.check("book.xlsx", "rows=1")
        self.assertEqual(rows["status"], UNPARSED)

        field = self.check("book.xlsx", "field=wave")
        self.assertEqual(field["status"], UNPARSED)

        bad_cell = verify_reference(
            {"path": "bad.xlsx", "locator": "cell=A1"}, self.root
        )
        self.assertEqual(bad_cell["status"], FAILED)
        self.assertIn("could not read workbook as XLSX", bad_cell["reason"])

        bad_whole = verify_reference(
            {"path": "bad.xlsx", "locator": "whole file"}, self.root
        )
        self.assertEqual(bad_whole["status"], WHOLE_FILE)

    # -- Whole-file, binary, safety, helpers -------------------------------

    def test_binary_and_legacy_xls_only_support_whole_file(self):
        whole = self.check("blob.bin", "whole file")
        self.assertEqual(whole["status"], WHOLE_FILE)
        self.assertEqual(whole["kind"], "binary")

        line = self.check("blob.bin", "line=1")
        self.assertEqual(line["status"], UNPARSED)
        self.assertIn("binary file locators are not supported", line["reason"])

        legacy = self.check("legacy.xls", "line=1")
        self.assertEqual(legacy["status"], UNPARSED)
        self.assertIn("legacy .xls", legacy["reason"])

        legacy_whole = self.check("legacy.xls", "whole file")
        self.assertEqual(legacy_whole["status"], WHOLE_FILE)

    def test_missing_and_unsafe_paths_do_not_leak_root(self):
        missing = self.check("missing.csv", "whole file")
        self.assertEqual(missing["status"], FAILED)
        self.assertEqual(missing["path"], "missing.csv")
        self.assertIn("missing evidence file", missing["reason"])

        unsafe = self.check("../outside.csv", "whole file")
        self.assertEqual(unsafe["status"], FAILED)
        self.assertEqual(unsafe["path"], "outside.csv")
        self.assertIn("unsafe evidence path", unsafe["reason"])

        absolute = verify_reference(
            {"path": str(self.root / "results.csv"), "locator": "whole file"},
            self.root,
        )
        self.assertEqual(absolute["status"], FAILED)
        self.assertEqual(absolute["path"], "results.csv")

        for result in (missing, unsafe, absolute):
            self.assertNotIn(str(self.root), json.dumps(result, ensure_ascii=False))

    def test_verify_references_returns_results_in_order(self):
        references = [
            {"path": "results.csv", "locator": "whole file"},
            {"path": "results.csv", "locator": "wave=pilot; outcome=delayed_recall"},
            {"path": "estimates.csv", "locator": "model=annual"},
            {"path": "models.csv", "locator": "model=AR1/both; outcome 8项"},
        ]
        results = verify_references(references, self.root)
        self.assertEqual(len(results), 4)
        self.assertEqual(
            [result["status"] for result in results],
            [WHOLE_FILE, VERIFIED, FAILED, PARTIAL],
        )
        self.assertEqual(
            [result["locator"] for result in results],
            [reference["locator"] for reference in references],
        )
        self.assertTrue(all("matched" in result for result in results))

    def test_summarize_locators(self):
        results = [
            self.check("results.csv", "whole file"),
            self.check("results.csv", "wave=pilot; outcome=delayed_recall"),
            self.check("estimates.csv", "model=annual"),
            self.check("results.csv", "compatible"),
            self.check("models.csv", "model=AR1/both; outcome 8项"),
        ]
        summary = summarize_locators(results)
        self.assertEqual(
            summary,
            {
                "total": 5,
                "verified": 1,
                "partial": 1,
                "whole_file": 1,
                "unparsed": 1,
                "failed": 1,
                "all_verified": False,
            },
        )
        empty = summarize_locators([])
        self.assertEqual(empty["total"], 0)
        self.assertTrue(empty["all_verified"])


if __name__ == "__main__":
    unittest.main()
