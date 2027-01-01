"""Integration tests for binary table formats in Basic mode (v0.0.15).

Covers the XLSX/XLSM and Stata DTA readers through the shared table side,
row matching, Git observations, working-state and local-baseline paths.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.discovery import infer_rounds
from roundweft.observations import build_observations
from roundweft.round_evidence import build_round_evidence
from roundweft.round_history import build_round_history, render_round_history_html
from roundweft.table_diff import compare_table_sides, table_side_from_bytes
from tests.test_dta_table import build_dta
from tests.test_xlsx_table import (
    build_book,
    number_cell,
    row_xml,
    shared_cell,
)

ROOT = Path(__file__).resolve().parents[1]
HAS_GIT = shutil.which("git") is not None

XLSX_SHARED = (
    "<si><t>statistic</t></si><si><t>value</t></si>"
    "<si><t>n_obs</t></si><si><t>coef</t></si>"
)


def xlsx_bytes(n_obs: int, coef: str, *, sheet_name: str = "Data") -> bytes:
    """Build a two-column long-format workbook: statistic,value."""

    rows = "".join(
        [
            row_xml(1, shared_cell("A1", 0) + shared_cell("B1", 1)),
            row_xml(2, shared_cell("A2", 2) + number_cell("B2", str(n_obs))),
            row_xml(3, shared_cell("A3", 3) + number_cell("B3", coef)),
        ]
    )
    return build_book(rows, sheet_name=sheet_name, shared_inner=XLSX_SHARED)


def dta_bytes(coef: float) -> bytes:
    return build_dta(
        118,
        [("term", "str16"), ("coefficient", "double")],
        [["treatment", coef], ["x1", 0.02]],
    )


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Roundweft Tests",
            "-c",
            "user.email=tests@example.invalid",
            "-c",
            "core.autocrlf=false",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {result.stderr or result.stdout}"
        )
    return result.stdout.strip()


def commit_all(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)


def run_basic(project: Path, state: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-m",
            "roundweft",
            "monitor",
            str(project),
            "--basic",
            "--state-dir",
            str(state),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"},
    )


class BinaryTableComparisonTests(unittest.TestCase):
    def test_basic_facts_summary_reads_binary_tables_and_uses_whole_file_locator(self):
        from roundweft.basic_facts import _table_summary

        workbook = _table_summary("results/summary.xlsx", xlsx_bytes(10240, "0.14"))
        self.assertEqual(workbook["format"], "xlsx")
        self.assertEqual((workbook["rows"], workbook["columns"]), (2, 2))
        self.assertEqual(workbook["citation"], {"path": "results/summary.xlsx", "locator": "whole file"})
        self.assertEqual(
            [(field["name"], field["numeric_count"]) for field in workbook["fields"]],
            [("value", 2)],
        )
        stata = _table_summary("results/regression.dta", dta_bytes(0.13))
        self.assertEqual(stata["format"], "dta")
        self.assertEqual((stata["rows"], stata["columns"]), (2, 2))
        self.assertEqual(stata["citation"]["locator"], "whole file")
        self.assertEqual(
            [field["name"] for field in stata["fields"]], ["coefficient"]
        )

    def test_xlsx_side_metadata_and_long_format_key(self):
        old = table_side_from_bytes(xlsx_bytes(12480, "0.15"), "results/summary.xlsx")
        new = table_side_from_bytes(xlsx_bytes(10240, "0.14"), "results/summary.xlsx")
        self.assertIsNone(old["error"])
        self.assertIsNone(new["error"])
        self.assertEqual(old["format"], "xlsx")
        self.assertEqual(old["sheet"], "Data")
        self.assertEqual(old["sheet_count"], 1)
        self.assertEqual(old["header_row"], 1)
        self.assertEqual(old["row_numbers"], [2, 3])
        self.assertEqual(old["header"], ["statistic", "value"])
        self.assertEqual(old["rows"], [["n_obs", "12480"], ["coef", "0.15"]])

        entry, numeric_rows = compare_table_sides(
            old, new, path="results/summary.xlsx", change="modified"
        )
        matching = entry["matching"]
        self.assertEqual(matching["mode"], "inferred_key")
        self.assertEqual(matching["key_columns"], ["statistic"])
        self.assertTrue(matching["reliable"])
        self.assertEqual(entry["changed_rows"], 2)
        self.assertEqual(entry["changed_fields"], ["value"])
        self.assertEqual(numeric_rows, 2)
        fields = {field["name"]: field for field in entry["fields"]}
        self.assertTrue(fields["value"]["numeric_changed"])
        self.assertEqual(
            (fields["value"]["values_increased"], fields["value"]["values_decreased"]),
            (0, 2),
        )

    def test_xlsx_first_sheet_only_and_bad_bytes(self):
        rows = "".join(
            [
                row_xml(1, shared_cell("A1", 0) + shared_cell("B1", 1)),
                row_xml(2, shared_cell("A2", 2) + number_cell("B2", "1")),
            ]
        )
        data = build_book(
            rows,
            sheet_name="Results",
            shared_inner="<si><t>statistic</t></si><si><t>value</t></si><si><t>n</t></si>",
            extra_parts={
                "xl/worksheets/sheet2.xml": (
                    '<worksheet xmlns="http://schemas.openxmlformats.org/'
                    'spreadsheetml/2006/main"><sheetData/></worksheet>'
                )
            },
            workbook_xml=(
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="Results" sheetId="1" r:id="rId1"/>'
                '<sheet name="Hidden" sheetId="2" r:id="rId2"/></sheets></workbook>'
            ),
            rels_xml=(
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                'officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/'
                'officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
                "</Relationships>"
            ),
        )
        side = table_side_from_bytes(data, "results/book.xlsx")
        self.assertIsNone(side["error"])
        self.assertEqual(side["sheet"], "Results")
        self.assertEqual(side["sheet_count"], 2)
        self.assertEqual(side["header"], ["statistic", "value"])
        self.assertEqual(side["rows"], [["n", "1"]])

        bad = table_side_from_bytes(b"not a zip", "results/book.xlsx")
        self.assertEqual(bad["format"], "xlsx")
        self.assertIn("XLSX", bad["error"])

    def test_dta_side_metadata_and_comparison(self):
        old = table_side_from_bytes(dta_bytes(0.15), "results/regression.dta")
        new = table_side_from_bytes(dta_bytes(0.13), "results/regression.dta")
        self.assertIsNone(old["error"])
        self.assertEqual(old["format"], "dta")
        self.assertEqual(old["version"], 118)
        self.assertEqual(old["byteorder"], "LSF")
        self.assertEqual(old["header"], ["term", "coefficient"])
        self.assertEqual(old["rows"], [["treatment", "0.15"], ["x1", "0.02"]])
        self.assertEqual(old["row_numbers"], [1, 2])

        entry, numeric_rows = compare_table_sides(
            old, new, path="results/regression.dta", change="modified"
        )
        self.assertEqual(entry["matching"]["mode"], "inferred_key")
        self.assertEqual(entry["matching"]["key_columns"], ["term"])
        self.assertEqual(entry["changed_rows"], 1)
        self.assertEqual(entry["changed_fields"], ["coefficient"])
        self.assertEqual(numeric_rows, 1)
        self.assertEqual(
            {field["name"]: field for field in entry["fields"]}["coefficient"][
                "direction"
            ],
            "decreased",
        )

        bad = table_side_from_bytes(b"not a dta", "results/regression.dta")
        self.assertEqual(bad["format"], "dta")
        self.assertIn("DTA", bad["error"].upper())


@unittest.skipUnless(HAS_GIT, "git is not available")
class BinaryTableObservationsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="roundweft-binary-tables-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        git(self.project, "init", "-q")

    def test_git_rounds_compare_workbook_and_stata_tables(self):
        write_bytes(self.project / "results" / "summary.xlsx", xlsx_bytes(12480, "0.15"))
        write_bytes(self.project / "results" / "regression.dta", dta_bytes(0.15))
        commit_all(self.project, "Round 01: baseline")
        write_bytes(self.project / "results" / "summary.xlsx", xlsx_bytes(10240, "0.14"))
        write_bytes(self.project / "results" / "regression.dta", dta_bytes(0.13))
        commit_all(self.project, "Round 02: revised sample and estimates")

        inference = infer_rounds(self.project)
        result = build_observations(
            self.project,
            inference,
            title="Binary format test",
            generated_at="2027-01-01T00:00:00Z",
        )
        self.assertEqual([item["id"] for item in result["rounds"]], ["01", "02"])
        second = result["rounds"][1]
        tables = {table["path"]: table for table in second["tables"]}
        self.assertEqual(set(tables), {"results/regression.dta", "results/summary.xlsx"})
        workbook = tables["results/summary.xlsx"]
        self.assertEqual(workbook["format"], "xlsx")
        self.assertEqual(workbook["matching"]["mode"], "inferred_key")
        self.assertEqual(workbook["matching"]["key_columns"], ["statistic"])
        self.assertEqual(workbook["changed_rows"], 2)
        self.assertEqual(workbook["changed_fields"], ["value"])
        stata = tables["results/regression.dta"]
        self.assertEqual(stata["format"], "dta")
        self.assertEqual(stata["matching"]["key_columns"], ["term"])
        self.assertEqual(stata["changed_rows"], 1)
        self.assertEqual(stata["changed_fields"], ["coefficient"])
        self.assertEqual(result["summary"]["rounds_with_numeric_changes"], ["02"])
        self.assertTrue(
            any("first worksheet" in text for text in result["limitations"])
        )
        self.assertTrue(any("Stata DTA" in text for text in result["limitations"]))

    def test_basic_working_state_and_baseline_compare_binary_tables(self):
        write_bytes(self.project / "results" / "summary.xlsx", xlsx_bytes(12480, "0.15"))
        write_bytes(self.project / "results" / "regression.dta", dta_bytes(0.15))
        commit_all(self.project, "Round 01: baseline")
        write_bytes(self.project / "results" / "summary.xlsx", xlsx_bytes(10240, "0.14"))
        write_bytes(self.project / "results" / "regression.dta", dta_bytes(0.13))
        commit_all(self.project, "Round 02: revised estimates")
        state = self.root / "state"

        first = run_basic(self.project, state)
        self.assertEqual(first.returncode, 0, first.stderr or first.stdout)
        # Uncommitted edits after the baseline was captured.
        write_bytes(self.project / "results" / "summary.xlsx", xlsx_bytes(10240, "0.12"))
        write_bytes(self.project / "results" / "regression.dta", dta_bytes(0.11))
        second = run_basic(self.project, state)
        self.assertEqual(second.returncode, 0, second.stderr or second.stdout)

        observations = json.loads(
            (state / "basic" / "runs" / "0002" / "observations.json").read_text(
                encoding="utf-8"
            )
        )
        for section_name in ("working_state", "since_last_run"):
            section = observations[section_name]
            self.assertEqual(section["status"], "changed")
            tables = {table["path"]: table for table in section["tables"]}
            self.assertEqual(
                set(tables), {"results/regression.dta", "results/summary.xlsx"}
            )
            workbook = tables["results/summary.xlsx"]
            self.assertEqual(workbook["matching"]["key_columns"], ["statistic"])
            self.assertEqual(workbook["changed_fields"], ["value"])
            stata = tables["results/regression.dta"]
            self.assertEqual(stata["matching"]["key_columns"], ["term"])
            self.assertEqual(stata["changed_fields"], ["coefficient"])

    def test_research_history_reads_xlsx_and_dta_from_round_views(self):
        write_bytes(self.project / "results" / "summary.xlsx", xlsx_bytes(12480, "0.15"))
        write_bytes(self.project / "results" / "regression.dta", dta_bytes(0.15))
        commit_all(self.project, "Round 01: baseline")
        write_bytes(self.project / "results" / "summary.xlsx", xlsx_bytes(10240, "0.14"))
        write_bytes(self.project / "results" / "regression.dta", dta_bytes(0.13))
        commit_all(self.project, "Round 02: revised estimates")

        inference = infer_rounds(self.project)
        observations = build_observations(
            self.project,
            inference,
            title="Binary history test",
            generated_at="2027-01-01T00:00:00Z",
        )
        round_evidence = build_round_evidence(
            self.project,
            inference["rounds"],
            ["results/summary.xlsx", "results/regression.dta"],
            self.root / "round-evidence",
            project_id="proj-binary-history",
            envelope_id="env-binary-history",
            envelope_version=1,
            snapshot_fingerprint="binary-history-fingerprint",
        )
        history = build_round_history(
            audit=None,
            round_evidence=round_evidence,
            observations=observations,
        )
        second = next(item for item in history["rounds"] if item["id"] == "02")
        self.assertTrue(second["numeric_changed"])
        changes = {
            (item["path"], item["row_key"], item["field"]): item
            for item in second["table_changes"]
        }
        workbook = changes[("results/summary.xlsx", "statistic=coef", "value")]
        self.assertEqual((workbook["before"], workbook["after"]), (0.15, 0.14))
        self.assertEqual(workbook["locator"], "row=3")
        self.assertEqual(workbook["matching"], "key")
        nobs = changes[("results/summary.xlsx", "statistic=n_obs", "value")]
        self.assertEqual((nobs["before"], nobs["after"]), (12480.0, 10240.0))
        self.assertEqual(nobs["locator"], "row=2")
        stata = changes[("results/regression.dta", "term=treatment", "coefficient")]
        self.assertEqual((stata["before"], stata["after"]), (0.15, 0.13))
        self.assertEqual(stata["locator"], "row=1")

        initial = {
            (item["path"], item["row_key"], item["field"]): item
            for item in history["initial_results"]
        }
        self.assertIn(("results/summary.xlsx", "statistic=n_obs", "value"), initial)
        self.assertIn(("results/regression.dta", "term=treatment", "coefficient"), initial)
        html = render_round_history_html(history)
        self.assertIn("results/summary.xlsx", html)
        self.assertIn("results/regression.dta", html)
        self.assertIn("statistic=n_obs", html)


if __name__ == "__main__":
    unittest.main()
