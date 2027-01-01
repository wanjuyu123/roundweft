"""Tests for stable table row matching (v0.0.12, observation/table schema 0.2).

Two layers are covered:

* ``roundweft.table_diff`` directly: side parsing, declared/inferred keys,
  content-multiset comparison, unmatched warnings, structural cases and the
  public entry schema.
* ``roundweft.observations`` end-to-end on small temporary Git repositories:
  the four-round reorder/insert/change P0 scenario, declared keys through
  ``build_observations``/``observe_project``, summary counters and read-only
  deterministic output.

The real public regression lives in ``tests/test_public_case_regression.py``.
"""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from roundweft import table_diff
from roundweft.discovery import infer_rounds
from roundweft.observations import OBSERVATION_VERSION, build_observations, observe_project
from roundweft.table_diff import (
    MAX_TABLE_BLOB_BYTES,
    TABLE_FORMATS,
    TABLE_SCHEMA_VERSION,
    compare_table_sides,
    parse_table_keys,
    table_side_from_bytes,
)

HAS_GIT = shutil.which("git") is not None
GENERATED_AT = "2026-12-30T12:00:00Z"
GENERATED_AT_ISO = "2026-12-30T12:00:00+00:00"

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "public_case" / "sensitivity-for-did"

TABLE_ENTRY_KEYS = {
    "matching",
    "path",
    "change",
    "format",
    "rows_before",
    "rows_after",
    "columns_before",
    "columns_after",
    "changed_rows",
    "changed_rows_ratio",
    "changed_fields",
    "fields",
    "rows_added",
    "rows_removed",
    "note",
}
MATCHING_KEYS = {
    "mode",
    "status",
    "key_columns",
    "key_source",
    "reliable",
    "order_changed",
    "rows_matched",
    "rows_unmatched_before",
    "rows_unmatched_after",
    "positional_diff_rows",
    "positional_changed_fields",
    "note",
}
MODE_TOTALS_KEYS = {
    "declared_key",
    "inferred_key",
    "content_multiset",
    "unmatched",
    "not_applicable",
}
RESULT_COLUMNS = {
    "r2_y_dx_mean",
    "r2_y_dx_std",
    "r2_d_x_mean",
    "r2_d_x_std",
    "mcfadden_mean",
    "mcfadden_std",
}


def side(text: str, path: str = "results/t.csv") -> dict:
    return table_side_from_bytes(text.encode("utf-8"), path)


def compare(old_text: str, new_text: str, **kwargs) -> tuple[dict, int]:
    kwargs.setdefault("path", "results/t.csv")
    kwargs.setdefault("change", "modified")
    old = side(old_text, kwargs["path"])
    new = side(new_text, kwargs["path"])
    return compare_table_sides(old, new, **kwargs)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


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
            "-c",
            "diff.renames=true",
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
            f"git {' '.join(args)} failed ({result.returncode}): {result.stderr}"
        )
    return result.stdout


def init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q")
    return path


def commit_all(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD").strip()


def snapshot(root: Path) -> dict[str, tuple[str, int, int]]:
    result = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        stat = path.stat()
        result[relative] = (
            hashlib.sha256(path.read_bytes()).hexdigest(),
            stat.st_size,
            stat.st_mtime_ns,
        )
    return result


class TableDiffApiTests(unittest.TestCase):
    """Public table_diff API: sides, matching modes, entry shape and warnings."""

    def test_constants_and_side_contract(self):
        self.assertEqual(TABLE_SCHEMA_VERSION, "0.2")
        self.assertEqual(MAX_TABLE_BLOB_BYTES, 5 * 1024 * 1024)
        self.assertEqual(TABLE_FORMATS, ("csv", "tsv", "tab", "xlsx", "xlsm", "dta"))

        parsed = table_side_from_bytes(
            b"\xef\xbb\xbfID,value\nA,1\n\nB,2\n", "results/t.csv"
        )
        self.assertEqual(
            set(parsed),
            {"format", "error", "header", "rows", "blank", "size"},
        )
        self.assertIsNone(parsed["error"])
        self.assertEqual(parsed["format"], "csv")
        self.assertEqual(parsed["header"], ["ID", "value"])
        self.assertEqual(parsed["rows"], [["A", "1"], ["B", "2"]])
        self.assertEqual(parsed["blank"], 1)
        self.assertEqual(parsed["size"], len(b"\xef\xbb\xbfID,value\nA,1\n\nB,2\n"))

        tsv = table_side_from_bytes(
            "ID\tvalue\r\nA\t1\r\n".encode("utf-16"), "results/t.tsv"
        )
        self.assertIsNone(tsv["error"])
        self.assertEqual(tsv["header"], ["ID", "value"])
        self.assertEqual(tsv["rows"], [["A", "1"]])

        unsupported = table_side_from_bytes(b"whatever", "results/book.parquet")
        self.assertEqual(unsupported["format"], "parquet")
        self.assertIn("format 'parquet' is not parsed", unsupported["error"])
        self.assertIn("0.2", unsupported["error"])
        self.assertEqual(set(unsupported), {"format", "error"})

        missing = table_side_from_bytes(None, "results/missing.csv")
        self.assertEqual(missing, {"format": "csv", "error": "table content is not available"})

        oversized = table_side_from_bytes(
            None, "results/big.csv", size=MAX_TABLE_BLOB_BYTES + 1
        )
        self.assertIn("table cap", oversized["error"])
        self.assertIn("not parsed", oversized["error"])

        malformed = table_side_from_bytes(b'a,b\n"unterminated,1\n', "results/t.csv")
        self.assertEqual(malformed["format"], "csv")
        self.assertIn("could not be parsed", malformed["error"])

    def test_parse_table_keys_helper(self):
        self.assertEqual(
            parse_table_keys("ID"),
            {
                "global_specs": [{"columns": ["ID"], "error": None}],
                "path_specs": {},
                "malformed": [],
            },
        )
        parsed = parse_table_keys(
            ["ID", "results/a.csv=region,year", "results/b.csv=ID,ID"]
        )
        self.assertEqual(parsed["global_specs"], [{"columns": ["ID"], "error": None}])
        self.assertEqual(
            parsed["path_specs"]["results/a.csv"], {"columns": ["region", "year"], "error": None}
        )
        self.assertIsNotNone(parsed["path_specs"]["results/b.csv"]["error"])
        mapping = parse_table_keys({"*": "ID", "results/a.csv": ["region", "year"]})
        self.assertEqual(mapping["global_specs"], [{"columns": ["ID"], "error": None}])
        self.assertEqual(
            mapping["path_specs"]["results/a.csv"], {"columns": ["region", "year"], "error": None}
        )
        self.assertTrue(parse_table_keys(123)["malformed"])

    def test_entry_shape_is_stable_and_matching_is_first(self):
        entry, numeric_rows = compare(
            "ID,value\nA,1\nB,2\n", "ID,value\nA,2\nB,2\n"
        )
        self.assertEqual(set(entry), TABLE_ENTRY_KEYS)
        self.assertEqual(list(entry)[0], "matching")
        self.assertEqual(set(entry["matching"]), MATCHING_KEYS)
        self.assertEqual(
            list(entry["matching"]),
            [
                "mode",
                "status",
                "key_columns",
                "key_source",
                "reliable",
                "order_changed",
                "rows_matched",
                "rows_unmatched_before",
                "rows_unmatched_after",
                "positional_diff_rows",
                "positional_changed_fields",
                "note",
            ],
        )
        self.assertEqual(numeric_rows, 1)
        self.assertEqual(entry["changed_rows"], 1)
        self.assertEqual(entry["changed_fields"], ["value"])
        again, again_numeric = compare(
            "ID,value\nA,1\nB,2\n", "ID,value\nA,2\nB,2\n"
        )
        self.assertEqual(
            json.dumps(entry, ensure_ascii=False, sort_keys=True),
            json.dumps(again, ensure_ascii=False, sort_keys=True),
        )
        self.assertEqual(numeric_rows, again_numeric)

    def test_inferred_key_reorder_insert_and_true_change(self):
        r1 = "ID,value\nA,1\nB,2\nC,3\n"
        r2 = "ID,value\nC,3\nA,1\nB,2\n"
        r3 = "ID,value\nZ,0\nC,3\nA,1\nB,2\n"
        r4 = "ID,value\nZ,0\nC,3\nA,-1\nB,2\n"

        reorder, numeric_rows = compare(r1, r2, round_id="02")
        matching = reorder["matching"]
        self.assertEqual(matching["mode"], "inferred_key")
        self.assertEqual(matching["status"], "matched")
        self.assertEqual(matching["key_columns"], ["ID"])
        self.assertEqual(matching["key_source"], "inferred")
        self.assertTrue(matching["reliable"])
        self.assertTrue(matching["order_changed"])
        self.assertEqual(matching["rows_matched"], 3)
        self.assertEqual((matching["rows_unmatched_before"], matching["rows_unmatched_after"]), (0, 0))
        self.assertIsNone(matching["positional_diff_rows"])
        self.assertEqual(matching["positional_changed_fields"], [])
        self.assertEqual(reorder["changed_rows"], 0)
        self.assertEqual(reorder["changed_rows_ratio"], 0.0)
        self.assertEqual(reorder["changed_fields"], [])
        self.assertEqual((reorder["rows_added"], reorder["rows_removed"]), (0, 0))
        self.assertTrue(all(not field["changed"] for field in reorder["fields"]))
        self.assertEqual(numeric_rows, 0)
        self.assertIn("Common-key row order changed", reorder["note"])
        self.assertIn("0 matched row(s) changed", matching["note"])

        inserted, numeric_rows = compare(r2, r3, round_id="03")
        matching = inserted["matching"]
        self.assertEqual(matching["mode"], "inferred_key")
        self.assertEqual(matching["status"], "matched")
        self.assertFalse(matching["order_changed"])
        self.assertEqual(matching["rows_matched"], 3)
        self.assertEqual(matching["rows_unmatched_before"], 0)
        self.assertEqual(matching["rows_unmatched_after"], 1)
        self.assertEqual(inserted["changed_rows"], 0)
        self.assertEqual(inserted["changed_rows_ratio"], 0.0)
        self.assertEqual(inserted["changed_fields"], [])
        self.assertEqual(inserted["fields"][0]["changed"], False)
        self.assertEqual(inserted["fields"][1]["changed"], False)
        self.assertEqual((inserted["rows_added"], inserted["rows_removed"]), (1, 0))
        self.assertEqual(numeric_rows, 0)
        self.assertIn("Row counts differ (before 3, after 4)", inserted["note"])
        self.assertIn("1", matching["note"])

        changed, numeric_rows = compare(r3, r4, round_id="04")
        self.assertEqual(changed["changed_rows"], 1)
        self.assertEqual(changed["changed_rows_ratio"], 0.25)
        self.assertEqual(changed["changed_fields"], ["value"])
        self.assertEqual((changed["rows_added"], changed["rows_removed"]), (0, 0))
        self.assertEqual(changed["note"], "")
        fields = {field["name"]: field for field in changed["fields"]}
        self.assertFalse(fields["ID"]["changed"])
        self.assertFalse(fields["ID"]["numeric_changed"])
        value = fields["value"]
        self.assertTrue(value["changed"])
        self.assertTrue(value["numeric_changed"])
        self.assertEqual(value["direction"], "decreased")
        self.assertEqual((value["values_increased"], value["values_decreased"]), (0, 1))
        self.assertEqual((value["min_delta"], value["max_delta"]), (-2.0, -2.0))
        self.assertEqual(numeric_rows, 1)
        self.assertEqual(changed["matching"]["mode"], "inferred_key")
        self.assertFalse(changed["matching"]["order_changed"])

    def test_long_format_statistic_label_column_is_inferred_as_key(self):
        old = "statistic,value\nn_obs,12480\nr2,0.31\nreplications,200\n"
        new = "statistic,value\nreplications,200\nn_obs,10240\nr2,0.31\n"
        entry, numeric_rows = compare(old, new)
        matching = entry["matching"]
        self.assertEqual(matching["mode"], "inferred_key")
        self.assertEqual(matching["status"], "matched")
        self.assertEqual(matching["key_columns"], ["statistic"])
        self.assertTrue(matching["reliable"])
        self.assertTrue(matching["order_changed"])
        self.assertEqual(entry["changed_rows"], 1)
        self.assertEqual(entry["changed_fields"], ["value"])
        self.assertEqual((entry["rows_added"], entry["rows_removed"]), (0, 0))
        self.assertEqual(numeric_rows, 1)
        fields = {field["name"]: field for field in entry["fields"]}
        self.assertFalse(fields["statistic"]["changed"])
        self.assertTrue(fields["value"]["changed"])
        self.assertTrue(fields["value"]["numeric_changed"])
        self.assertEqual(
            (fields["value"]["values_increased"], fields["value"]["values_decreased"]),
            (0, 1),
        )

    def test_long_format_label_columns_must_be_stable_and_unique(self):
        # Duplicate labels do not identify rows: no inferred key, no row matching.
        duplicate, _ = compare(
            "statistic,value\nmean,1\nmean,2\n", "statistic,value\nmean,1\nmean,3\n"
        )
        self.assertNotEqual(duplicate["matching"]["mode"], "inferred_key")
        self.assertEqual(duplicate["matching"]["key_columns"], [])

        # Changed labels are not treated as a stable key.
        renamed, _ = compare(
            "statistic,value\nn_obs,100\nr2,0.2\n",
            "statistic,value\nn,100\nr2,0.2\n",
        )
        self.assertNotEqual(renamed["matching"]["mode"], "inferred_key")
        self.assertEqual(renamed["matching"]["key_columns"], [])

    def test_numeric_measure_column_is_not_pressed_into_service_as_label_key(self):
        numeric, _ = compare(
            "statistic,value\n1,5\n2,6\n", "statistic,value\n2,6\n1,7\n"
        )
        self.assertNotEqual(numeric["matching"]["mode"], "inferred_key")
        self.assertEqual(numeric["matching"]["key_columns"], [])

    def test_key_values_are_trimmed_and_case_sensitive(self):
        entry, numeric_rows = compare(
            "ID,value\n A ,1\nB,2\n", "ID,value\nA,1\nB,2\n"
        )
        self.assertEqual(entry["matching"]["mode"], "inferred_key")
        self.assertEqual(entry["matching"]["key_columns"], ["ID"])
        self.assertEqual(entry["changed_rows"], 1)
        self.assertEqual(entry["changed_fields"], ["ID"])
        self.assertEqual((entry["rows_added"], entry["rows_removed"]), (0, 0))
        self.assertEqual(numeric_rows, 0)

        case_change, numeric_rows = compare(
            "ID,value\nA,1\nB,2\n", "ID,value\na,1\nB,2\n"
        )
        self.assertEqual(case_change["matching"]["rows_matched"], 1)
        self.assertEqual(case_change["changed_rows"], 0)
        self.assertEqual(case_change["rows_added"], 1)
        self.assertEqual(case_change["rows_removed"], 1)
        self.assertEqual(case_change["changed_fields"], [])
        self.assertFalse(case_change["matching"]["order_changed"])
        self.assertEqual(numeric_rows, 0)

    def test_changed_key_value_is_removed_plus_added_not_numeric_change(self):
        # Changing an inferred key value means the record no longer matches by
        # key: one removed key and one added key, not a numeric change.
        entry, numeric_rows = compare(
            "ID,value\nA,1\nB,2\nC,3\n", "ID,value\nA,1\nB,2\nD,3\n", round_id="05"
        )
        matching = entry["matching"]
        self.assertEqual(matching["mode"], "inferred_key")
        self.assertEqual(matching["status"], "matched")
        self.assertEqual(matching["key_columns"], ["ID"])
        self.assertEqual(matching["rows_matched"], 2)
        self.assertEqual(matching["rows_unmatched_before"], 1)
        self.assertEqual(matching["rows_unmatched_after"], 1)
        self.assertFalse(matching["order_changed"])
        self.assertEqual(entry["changed_rows"], 0)
        self.assertEqual(entry["changed_fields"], [])
        self.assertEqual((entry["rows_added"], entry["rows_removed"]), (1, 1))
        self.assertEqual(numeric_rows, 0)
        self.assertIn("Keys only before: 1; only after: 1", matching["note"])

        declared, numeric_rows = compare(
            "ID,value\nA,1\nB,2\nC,3\n",
            "ID,value\nA,1\nB,2\nD,3\n",
            table_keys="ID",
        )
        self.assertEqual(declared["matching"]["mode"], "declared_key")
        self.assertEqual(declared["matching"]["status"], "matched")
        self.assertEqual((declared["rows_added"], declared["rows_removed"]), (1, 1))
        self.assertEqual(declared["changed_rows"], 0)
        self.assertEqual(numeric_rows, 0)

    def test_composite_key_and_non_key_result_change(self):
        old = "region,year,score\nnorth,2020,1.0\nnorth,2021,2.0\nsouth,2020,3.0\nsouth,2021,4.0\n"
        new_reorder = (
            "region,year,score\nsouth,2021,4.0\nnorth,2020,1.0\nsouth,2020,3.0\nnorth,2021,2.0\n"
        )
        reorder, numeric_rows = compare(old, new_reorder)
        matching = reorder["matching"]
        self.assertEqual(matching["mode"], "inferred_key")
        self.assertEqual(matching["key_columns"], ["region", "year"])
        self.assertTrue(matching["order_changed"])
        self.assertEqual(reorder["changed_rows"], 0)
        self.assertEqual(numeric_rows, 0)

        new_change = (
            "region,year,score\nnorth,2020,9.0\nnorth,2021,2.0\nsouth,2020,3.0\nsouth,2021,4.0\n"
        )
        changed, numeric_rows = compare(old, new_change)
        matching = changed["matching"]
        self.assertEqual(matching["key_columns"], ["region", "year"])
        self.assertFalse(matching["order_changed"])
        self.assertEqual(changed["changed_rows"], 1)
        self.assertEqual(changed["changed_fields"], ["score"])
        self.assertEqual((changed["rows_added"], changed["rows_removed"]), (0, 0))
        self.assertEqual(numeric_rows, 1)
        self.assertEqual(changed["fields"][2]["direction"], "increased")

    def test_result_like_columns_are_not_used_as_keys(self):
        # ``label`` is the identifier; the numeric result columns are not keys.
        entry, _ = compare(
            "label,value,score_mean\nr1,1.0,0.5\nr2,2.0,0.6\n",
            "label,value,score_mean\nr1,1.0,0.5\nr2,2.0,0.7\n",
        )
        self.assertEqual(entry["matching"]["key_columns"], ["label"])
        self.assertEqual(entry["changed_rows"], 1)
        self.assertEqual(entry["changed_fields"], ["score_mean"])

        # No identifier and only high-cardinality/result-like columns: unmatched.
        old = "x,score_mean\n1,0.10\n2,0.20\n3,0.30\n"
        new = "x,score_mean\n1,0.10\n2,0.25\n3,0.30\n"
        entry, numeric_rows = compare(old, new)
        self.assertEqual(entry["matching"]["mode"], "unmatched")
        self.assertEqual(entry["matching"]["status"], "unmatched")
        self.assertEqual(entry["matching"]["key_columns"], [])
        self.assertIsNone(entry["changed_rows"])
        self.assertEqual(entry["fields"], [])
        self.assertEqual(entry["rows_added"], 1)
        self.assertEqual(entry["rows_removed"], 1)
        self.assertEqual(numeric_rows, 0)

    def test_declared_key_path_global_precedence_and_fallbacks(self):
        old = "ID,group,value\nA,g1,1\nB,g2,2\nC,g3,3\n"
        new = "ID,group,value\nC,g3,3\nA,g1,1\nB,g2,2\n"

        path_specific, _ = compare(old, new, table_keys="results/t.csv=ID")
        self.assertEqual(path_specific["matching"]["mode"], "declared_key")
        self.assertEqual(path_specific["matching"]["key_columns"], ["ID"])
        self.assertEqual(path_specific["matching"]["key_source"], "declared")
        self.assertTrue(path_specific["matching"]["reliable"])
        self.assertTrue(path_specific["matching"]["order_changed"])

        global_key, _ = compare(old, new, table_keys=["ID"])
        self.assertEqual(global_key["matching"]["mode"], "declared_key")
        self.assertEqual(global_key["matching"]["key_source"], "declared")

        # A path-specific key wins over a global key.
        override, _ = compare(old, new, table_keys=["ID", "results/t.csv=group"])
        self.assertEqual(override["matching"]["mode"], "declared_key")
        self.assertEqual(override["matching"]["key_columns"], ["group"])
        self.assertEqual(override["changed_rows"], 0)

        # A global key whose columns are absent does not apply; inference runs.
        other_global, _ = compare(old, new, table_keys=["region,year"])
        self.assertEqual(other_global["matching"]["mode"], "inferred_key")
        self.assertEqual(other_global["matching"]["key_columns"], ["ID"])

        # Mapping form is accepted, including a global wildcard.
        mapping, _ = compare(
            old, new, table_keys={"*": "ID", "results/t.csv": ["group"]}
        )
        self.assertEqual(mapping["matching"]["key_columns"], ["group"])
        self.assertEqual(mapping["matching"]["key_source"], "declared")

    def test_invalid_declared_keys_are_unmatched_without_fallback(self):
        old = "ID,value\nA,1\nB,2\nC,3\n"
        new = "ID,value\nC,3\nA,1\nB,2\n"
        expectations = [
            ("results/t.csv=missing", ["missing"], "not found"),
            ("results/t.csv=ID,ID", [], "repeat"),
            ("results/t.csv=ID,", [], "non-empty column names"),
            ("ID,", [], "non-empty column names"),
            ("results/t.csv=,ID", [], "non-empty column names"),
            (123, [], "string"),
        ]
        for table_keys, key_columns, phrase in expectations:
            entry, numeric_rows = compare(old, new, table_keys=table_keys, round_id="02")
            matching = entry["matching"]
            self.assertEqual(matching["mode"], "declared_key", table_keys)
            self.assertEqual(matching["status"], "unmatched", table_keys)
            self.assertEqual(matching["key_columns"], key_columns, table_keys)
            self.assertEqual(matching["key_source"], "declared", table_keys)
            self.assertFalse(matching["reliable"], table_keys)
            self.assertIsNone(matching["order_changed"], table_keys)
            self.assertIsNone(matching["rows_matched"], table_keys)
            self.assertIsNone(entry["changed_rows"], table_keys)
            self.assertIsNone(entry["changed_rows_ratio"], table_keys)
            self.assertEqual(entry["fields"], [], table_keys)
            self.assertEqual(entry["changed_fields"], [], table_keys)
            self.assertIn(phrase, matching["note"], table_keys)
            self.assertIn("Positional differences are informational only", matching["note"])
            self.assertEqual(numeric_rows, 0, table_keys)
            # Declared-invalid tables still disclose position-only differences.
            self.assertEqual(matching["positional_diff_rows"], 3, table_keys)
            self.assertEqual(
                matching["positional_changed_fields"], ["ID", "value"], table_keys
            )
            # Multiset is equal, so no rows are added/removed.
            self.assertEqual((entry["rows_added"], entry["rows_removed"]), (0, 0))

        # Duplicate key values and empty key cells are invalid declared keys.
        duplicate_old = "ID,value\nA,1\nA,2\nB,3\n"
        duplicate_new = "ID,value\nA,1\nA,2\nB,3\n"
        entry, numeric_rows = compare(
            duplicate_old, duplicate_new, table_keys="ID"
        )
        self.assertEqual(entry["matching"]["mode"], "declared_key")
        self.assertEqual(entry["matching"]["status"], "unmatched")
        self.assertIn("not unique on the before side", entry["matching"]["note"])
        self.assertEqual((entry["rows_added"], entry["rows_removed"]), (0, 0))
        self.assertEqual(numeric_rows, 0)

        empty_old = "ID,value\n,1\nB,2\n"
        entry, _ = compare(empty_old, "ID,value\nA,1\nB,2\n", table_keys="ID")
        self.assertEqual(entry["matching"]["mode"], "declared_key")
        self.assertEqual(entry["matching"]["status"], "unmatched")
        self.assertIn("empty key cell", entry["matching"]["note"])

        # A declared key that is ambiguous because the header repeats the name.
        duplicated_header = "ID,value,ID\nA,1,x\nB,2,y\n"
        entry, _ = compare(duplicated_header, duplicated_header, table_keys="ID")
        self.assertEqual(entry["matching"]["mode"], "declared_key")
        self.assertEqual(entry["matching"]["status"], "unmatched")
        self.assertIn("more than once", entry["matching"]["note"])

    def test_declared_key_rename_uses_new_then_old_path(self):
        old = "ID,value\nA,1\nB,2\n"
        new = "ID,value\nA,1\nB,3\n"
        from_old_path, _ = compare(
            old,
            new,
            path="results/new.csv",
            change="renamed",
            rename_from="results/old.csv",
            table_keys="results/old.csv=ID",
        )
        self.assertEqual(from_old_path["matching"]["mode"], "declared_key")
        self.assertEqual(from_old_path["matching"]["key_columns"], ["ID"])
        self.assertIn(
            "Table was renamed from 'results/old.csv' to 'results/new.csv'.",
            from_old_path["note"],
        )
        self.assertEqual(from_old_path["changed_rows"], 1)

        new_path_wins, _ = compare(
            old,
            new,
            path="results/new.csv",
            change="renamed",
            rename_from="results/old.csv",
            table_keys=["results/old.csv=value", "results/new.csv=ID"],
        )
        self.assertEqual(new_path_wins["matching"]["key_columns"], ["ID"])
        self.assertEqual(new_path_wins["changed_rows"], 1)

    def test_no_key_multiset_reorder_is_order_only(self):
        old = "x,y\n1,2\n3,4\n5,6\n"
        reordered = "x,y\n3,4\n1,2\n5,6\n"
        entry, numeric_rows = compare(old, reordered)
        matching = entry["matching"]
        self.assertEqual(matching["mode"], "content_multiset")
        self.assertEqual(matching["status"], "order_only")
        self.assertTrue(matching["reliable"])
        self.assertTrue(matching["order_changed"])
        self.assertEqual(matching["key_columns"], [])
        self.assertIsNone(matching["key_source"])
        self.assertEqual(matching["rows_matched"], 3)
        self.assertEqual((matching["rows_unmatched_before"], matching["rows_unmatched_after"]), (0, 0))
        self.assertIsNone(matching["positional_diff_rows"])
        self.assertEqual(entry["changed_rows"], 0)
        self.assertEqual(entry["changed_rows_ratio"], 0.0)
        self.assertEqual(entry["changed_fields"], [])
        self.assertEqual((entry["rows_added"], entry["rows_removed"]), (0, 0))
        self.assertEqual(len(entry["fields"]), 2)
        self.assertTrue(all(not field["changed"] for field in entry["fields"]))
        self.assertTrue(all(not field["numeric_changed"] for field in entry["fields"]))
        self.assertEqual(numeric_rows, 0)
        self.assertIn("row order changed", entry["note"])
        self.assertIn("order changed", matching["note"])

        same, numeric_rows = compare(old, old)
        self.assertEqual(same["matching"]["mode"], "content_multiset")
        self.assertEqual(same["matching"]["status"], "matched")
        self.assertFalse(same["matching"]["order_changed"])
        self.assertEqual(same["changed_rows"], 0)
        self.assertEqual(numeric_rows, 0)
        self.assertIn("same order", same["matching"]["note"])

    def test_no_key_unequal_multiset_is_unmatched_with_position_warning(self):
        old = "x,y\n1,2\n3,4\n5,6\n"
        changed = "x,y\n1,2\n3,9\n5,6\n"
        entry, numeric_rows = compare(old, changed, round_id="03")
        matching = entry["matching"]
        self.assertEqual(matching["mode"], "unmatched")
        self.assertEqual(matching["status"], "unmatched")
        self.assertFalse(matching["reliable"])
        self.assertEqual(matching["key_columns"], [])
        self.assertIsNone(matching["key_source"])
        self.assertIsNone(matching["order_changed"])
        self.assertIsNone(matching["rows_matched"])
        self.assertEqual(matching["rows_unmatched_before"], 1)
        self.assertEqual(matching["rows_unmatched_after"], 1)
        self.assertIsNone(entry["changed_rows"])
        self.assertIsNone(entry["changed_rows_ratio"])
        self.assertEqual(entry["changed_fields"], [])
        self.assertEqual(entry["fields"], [])
        self.assertEqual(entry["rows_added"], 1)
        self.assertEqual(entry["rows_removed"], 1)
        self.assertEqual(numeric_rows, 0)
        # Only the positional warning knows about the modified ``y`` cell.
        self.assertEqual(matching["positional_diff_rows"], 1)
        self.assertEqual(matching["positional_changed_fields"], ["y"])
        self.assertIn("No reliable row key", matching["note"])
        self.assertIn("informational only", matching["note"])
        self.assertIn("not counted", matching["note"])
        self.assertIn("No reliable row key", entry["note"])
        self.assertIn("changed_rows is null", entry["note"])

        appended, numeric_rows = compare(
            "x,y\n1,2\n3,4\n", "x,y\n1,2\n3,4\n5,6\n"
        )
        matching = appended["matching"]
        self.assertEqual(matching["mode"], "unmatched")
        self.assertEqual(matching["rows_unmatched_before"], 0)
        self.assertEqual(matching["rows_unmatched_after"], 1)
        self.assertEqual(matching["positional_diff_rows"], 0)
        self.assertEqual(matching["positional_changed_fields"], [])
        self.assertEqual((appended["rows_added"], appended["rows_removed"]), (1, 0))
        self.assertEqual(appended["fields"], [])
        self.assertIsNone(appended["changed_rows"])
        self.assertEqual(numeric_rows, 0)

    def test_added_and_removed_tables_are_not_applicable(self):
        parsed = side("a,b\n1,2\n3,4\n")
        added, numeric_rows = compare_table_sides(
            None, parsed, path="results/new.csv", change="added", round_id="02"
        )
        self.assertEqual(added["matching"]["mode"], "not_applicable")
        self.assertEqual(added["matching"]["status"], "not_applicable")
        self.assertFalse(added["matching"]["reliable"])
        self.assertIsNone(added["matching"]["order_changed"])
        self.assertIsNone(added["matching"]["rows_matched"])
        self.assertEqual(added["changed_rows"], 0)
        self.assertIsNone(added["changed_rows_ratio"])
        self.assertEqual((added["rows_added"], added["rows_removed"]), (2, 0))
        self.assertEqual(len(added["fields"]), 2)
        self.assertEqual(numeric_rows, 0)

        removed, numeric_rows = compare_table_sides(
            parsed, None, path="results/old.csv", change="removed", round_id="03"
        )
        self.assertEqual(removed["matching"]["mode"], "not_applicable")
        self.assertEqual(removed["matching"]["status"], "not_applicable")
        self.assertEqual((removed["rows_added"], removed["rows_removed"]), (0, 2))
        self.assertEqual(numeric_rows, 0)

        error_side = table_side_from_bytes(None, "results/new.csv")
        unparsed, numeric_rows = compare_table_sides(
            None, error_side, path="results/new.csv", change="added"
        )
        self.assertEqual(unparsed["matching"]["mode"], "not_applicable")
        self.assertEqual(unparsed["matching"]["status"], "not_applicable")
        self.assertIsNone(unparsed["changed_rows"])
        self.assertIn("table content is not available", unparsed["note"])
        self.assertIn("Row-by-row comparison was not performed", unparsed["note"])
        self.assertEqual(numeric_rows, 0)

    def test_structural_header_and_width_changes_are_not_applicable(self):
        header_old = side("a,b\n1,2\n")
        header_new = side("a,c\n1,2\n")
        limitations: list[str] = []
        entry, numeric_rows = compare_table_sides(
            header_old,
            header_new,
            path="results/shape.csv",
            change="modified",
            round_id="02",
            limitations=limitations,
        )
        self.assertEqual(entry["matching"]["mode"], "not_applicable")
        self.assertEqual(entry["matching"]["status"], "not_applicable")
        self.assertIsNone(entry["changed_rows"])
        self.assertIsNone(entry["rows_added"])
        self.assertIsNone(entry["rows_removed"])
        self.assertEqual(entry["fields"], [])
        self.assertIn("Column header changed", entry["note"])
        self.assertIn("column header changed", entry["matching"]["note"])
        self.assertTrue(
            any("Round 02: table 'results/shape.csv' had a column-header change" in item for item in limitations)
        )
        self.assertEqual(numeric_rows, 0)

        wide_old = side("a,b\n1,2\n")
        wide_new = side("a,b\n1,2,3\n")
        limitations = []
        entry, numeric_rows = compare_table_sides(
            wide_old,
            wide_new,
            path="results/shape.csv",
            change="modified",
            round_id="03",
            limitations=limitations,
        )
        self.assertEqual(entry["matching"]["mode"], "not_applicable")
        self.assertEqual(entry["matching"]["status"], "not_applicable")
        self.assertIsNone(entry["changed_rows"])
        self.assertIn("different number of cells", entry["note"])
        self.assertTrue(
            any("rows whose width differs" in item for item in limitations)
        )
        self.assertEqual(numeric_rows, 0)

    def test_public_nuisance_fixture_infers_design_key(self):
        old_bytes = (FIXTURE_DIR / "nuisance_r2_old.csv").read_bytes()
        new_bytes = (FIXTURE_DIR / "nuisance_r2_new.csv").read_bytes()
        path = "results/sweep_dgp1/nuisance_r2.csv"
        old = table_side_from_bytes(old_bytes, path)
        new = table_side_from_bytes(new_bytes, path)
        entry, numeric_rows = compare_table_sides(
            old, new, path=path, change="modified", round_id="09"
        )
        matching = entry["matching"]
        self.assertEqual(matching["mode"], "inferred_key")
        self.assertEqual(matching["status"], "matched")
        self.assertEqual(
            matching["key_columns"],
            ["nuisance", "n_obs", "r2_alpha_source", "g", "t_eval"],
        )
        self.assertEqual(matching["key_source"], "inferred")
        self.assertTrue(matching["reliable"])
        self.assertFalse(matching["order_changed"])
        self.assertEqual(matching["rows_matched"], 96)
        self.assertEqual((matching["rows_unmatched_before"], matching["rows_unmatched_after"]), (0, 0))
        self.assertIsNone(matching["positional_diff_rows"])
        self.assertTrue(RESULT_COLUMNS.isdisjoint(matching["key_columns"]))
        self.assertEqual(entry["changed_rows"], 46)
        self.assertEqual(entry["changed_fields"], ["mcfadden_mean", "mcfadden_std"])
        self.assertEqual((entry["rows_added"], entry["rows_removed"]), (0, 0))
        self.assertEqual(entry["note"], "")
        self.assertEqual(numeric_rows, 46)
        fields = {field["name"]: field for field in entry["fields"]}
        self.assertEqual(fields["mcfadden_mean"]["direction"], "increased")
        self.assertEqual(fields["mcfadden_std"]["direction"], "decreased")


@unittest.skipUnless(HAS_GIT, "git is not available")
class ObservationMatchingTests(unittest.TestCase):
    """End-to-end row matching through build_observations on temp Git repos."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.repo = init_repo(self.root / "repo")

    def _observe(self, **kwargs) -> dict:
        inference = infer_rounds(self.repo)
        return build_observations(
            self.repo,
            inference,
            title="Matching",
            generated_at=GENERATED_AT,
            **kwargs,
        )

    def _write_rounds(self):
        write(self.repo / "results" / "table.csv", "ID,value\nA,1\nB,2\nC,3\n")
        commit_all(self.repo, "round 01: baseline keyed table")
        write(
            self.repo / "results" / "table.csv",
            "ID,value\nC,3\nA,1\nB,2\n",
        )
        commit_all(self.repo, "round 02: reorder rows only")
        write(
            self.repo / "results" / "table.csv",
            "ID,value\nZ,0\nC,3\nA,1\nB,2\n",
        )
        commit_all(self.repo, "round 03: prepend a new record")
        write(
            self.repo / "results" / "table.csv",
            "ID,value\nZ,0\nC,3\nA,-1\nB,2\n",
        )
        commit_all(self.repo, "round 04: change A value")

    def test_four_round_reorder_insert_change_p0(self):
        self._write_rounds()
        before = snapshot(self.repo)
        first = self._observe()
        second = build_observations(
            self.repo,
            infer_rounds(self.repo),
            title="Matching",
            generated_at=GENERATED_AT,
        )
        after = snapshot(self.repo)
        self.assertEqual(before, after)
        self.assertEqual(
            json.dumps(first, ensure_ascii=False, sort_keys=True),
            json.dumps(second, ensure_ascii=False, sort_keys=True),
        )
        self.assertEqual(first["observation_version"], OBSERVATION_VERSION)
        self.assertEqual(first["observation_version"], "0.2")

        r1, r2, r3, r4 = first["rounds"]
        added = r1["tables"][0]
        self.assertEqual(added["change"], "added")
        self.assertEqual(added["matching"]["mode"], "not_applicable")
        self.assertEqual(added["matching"]["status"], "not_applicable")
        self.assertEqual(added["rows_added"], 3)

        # Round 02: reorder only.  changed_rows is 0 even though positions differ.
        reordered = r2["tables"][0]
        self.assertEqual(reordered["changed_rows"], 0)
        self.assertEqual(reordered["rows_added"], 0)
        self.assertEqual(reordered["rows_removed"], 0)
        self.assertEqual(reordered["changed_fields"], [])
        self.assertEqual(reordered["matching"]["mode"], "inferred_key")
        self.assertEqual(reordered["matching"]["status"], "matched")
        self.assertEqual(reordered["matching"]["key_columns"], ["ID"])
        self.assertTrue(reordered["matching"]["order_changed"])
        self.assertEqual(reordered["matching"]["rows_matched"], 3)

        # Round 03: prepend Z.  Exactly one added row; the common-key order is
        # unchanged (C, A, B both sides), so A/B/C are not counted as changed.
        inserted = r3["tables"][0]
        self.assertEqual(inserted["rows_added"], 1)
        self.assertEqual(inserted["rows_removed"], 0)
        self.assertEqual(inserted["changed_rows"], 0)
        self.assertEqual(inserted["changed_rows_ratio"], 0.0)
        self.assertEqual(inserted["changed_fields"], [])
        self.assertEqual(inserted["matching"]["mode"], "inferred_key")
        self.assertEqual(inserted["matching"]["status"], "matched")
        self.assertFalse(inserted["matching"]["order_changed"])
        self.assertEqual(inserted["matching"]["rows_matched"], 3)
        self.assertEqual(inserted["matching"]["rows_unmatched_before"], 0)
        self.assertEqual(inserted["matching"]["rows_unmatched_after"], 1)
        self.assertIsNone(inserted["matching"]["positional_diff_rows"])
        self.assertTrue(all(not field["changed"] for field in inserted["fields"]))

        # Round 04: A 1 -> -1.  One changed row with a numeric decrease.
        changed = r4["tables"][0]
        self.assertEqual(changed["changed_rows"], 1)
        self.assertEqual(changed["changed_fields"], ["value"])
        self.assertEqual((changed["rows_added"], changed["rows_removed"]), (0, 0))
        fields = {field["name"]: field for field in changed["fields"]}
        self.assertTrue(fields["value"]["changed"])
        self.assertTrue(fields["value"]["numeric_changed"])
        self.assertEqual(fields["value"]["direction"], "decreased")
        self.assertEqual((fields["value"]["values_increased"], fields["value"]["values_decreased"]), (0, 1))
        self.assertFalse(fields["ID"]["changed"])
        self.assertEqual(changed["matching"]["key_columns"], ["ID"])
        self.assertFalse(changed["matching"]["order_changed"])

        summary = first["summary"]
        self.assertEqual(summary["rounds_with_table_changes"], ["01", "02", "03", "04"])
        self.assertEqual(summary["rounds_with_numeric_changes"], ["04"])
        self.assertEqual(summary["rounds_with_row_order_changes"], ["02"])
        self.assertEqual(summary["rounds_with_unmatched_tables"], [])
        self.assertEqual(
            summary["numeric_change_totals"], {"tables": 1, "rows": 1, "fields": 1}
        )
        self.assertEqual(
            summary["table_change_totals"],
            {"changed_rows": 1, "rows_added": 4, "rows_removed": 0},
        )
        self.assertEqual(
            summary["row_matching_totals"],
            {
                "declared_key": 0,
                "inferred_key": 3,
                "content_multiset": 0,
                "unmatched": 0,
                "not_applicable": 1,
            },
        )

    def test_declared_table_keys_through_build_and_observe_project(self):
        write(self.repo / "results" / "table.csv", "ID,group,value\nA,g1,1\nB,g2,2\nC,g3,3\n")
        commit_all(self.repo, "round 01: baseline")
        write(self.repo / "results" / "table.csv", "ID,group,value\nC,g3,4\nA,g1,1\nB,g2,2\n")
        commit_all(self.repo, "round 02: reorder and change C's value")

        by_path = self._observe(table_keys=["results/table.csv=ID"])
        table = by_path["rounds"][1]["tables"][0]
        self.assertEqual(table["matching"]["mode"], "declared_key")
        self.assertEqual(table["matching"]["key_source"], "declared")
        self.assertEqual(table["matching"]["key_columns"], ["ID"])
        self.assertTrue(table["matching"]["order_changed"])
        self.assertEqual(table["changed_rows"], 1)
        self.assertEqual(table["changed_fields"], ["value"])

        by_global = self._observe(table_keys=["ID"])
        self.assertEqual(
            by_global["rounds"][1]["tables"][0]["matching"]["mode"], "declared_key"
        )
        self.assertEqual(
            by_global["summary"]["row_matching_totals"],
            {
                "declared_key": 1,
                "inferred_key": 0,
                "content_multiset": 0,
                "unmatched": 0,
                "not_applicable": 1,
            },
        )

        # observe_project forwards table_keys to build_observations.
        observed = observe_project(
            self.repo,
            title="Matching",
            generated_at=GENERATED_AT,
            table_keys=["results/table.csv=ID"],
        )
        self.assertEqual(
            json.dumps(observed, ensure_ascii=False, sort_keys=True),
            json.dumps(by_path, ensure_ascii=False, sort_keys=True),
        )

        # Invalid path-specific declared key: unmatched, explicit note, no
        # automatic key fallback even though ID would be a valid inferred key.
        invalid = self._observe(table_keys=["results/table.csv=missing"])
        table = invalid["rounds"][1]["tables"][0]
        self.assertEqual(table["matching"]["mode"], "declared_key")
        self.assertEqual(table["matching"]["status"], "unmatched")
        self.assertFalse(table["matching"]["reliable"])
        self.assertIsNone(table["changed_rows"])
        self.assertEqual(table["fields"], [])
        self.assertEqual(table["rows_added"], 1)
        self.assertEqual(table["rows_removed"], 1)
        self.assertEqual(table["matching"]["positional_diff_rows"], 3)
        self.assertEqual(
            table["matching"]["positional_changed_fields"], ["ID", "group", "value"]
        )
        self.assertIn("not found", table["matching"]["note"])
        self.assertEqual(invalid["summary"]["rounds_with_unmatched_tables"], ["02"])
        self.assertEqual(invalid["summary"]["rounds_with_numeric_changes"], [])
        self.assertEqual(
            invalid["summary"]["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0}
        )
        self.assertEqual(invalid["summary"]["row_matching_totals"]["declared_key"], 1)
        self.assertEqual(invalid["summary"]["row_matching_totals"]["inferred_key"], 0)
        self.assertTrue(
            any("invalid declared table key" in item for item in invalid["limitations"])
        )

    def test_no_key_reorder_and_value_change_summary(self):
        write(self.repo / "results" / "table.csv", "x,y\n1,2\n3,4\n")
        commit_all(self.repo, "round 01: baseline")
        write(self.repo / "results" / "table.csv", "x,y\n3,4\n1,2\n")
        commit_all(self.repo, "round 02: reorder only")
        write(self.repo / "results" / "table.csv", "x,y\n3,9\n1,2\n")
        commit_all(self.repo, "round 03: change y without a key")
        result = self._observe()
        r1, r2, r3 = result["rounds"]

        self.assertEqual(r1["tables"][0]["matching"]["mode"], "not_applicable")
        order_only = r2["tables"][0]
        self.assertEqual(order_only["matching"]["mode"], "content_multiset")
        self.assertEqual(order_only["matching"]["status"], "order_only")
        self.assertTrue(order_only["matching"]["order_changed"])
        self.assertEqual(order_only["changed_rows"], 0)
        self.assertEqual(order_only["rows_added"], 0)
        self.assertEqual(order_only["rows_removed"], 0)
        self.assertEqual(order_only["fields"][0]["changed"], False)
        self.assertEqual(order_only["fields"][1]["changed"], False)

        unmatched = r3["tables"][0]
        self.assertEqual(unmatched["matching"]["mode"], "unmatched")
        self.assertEqual(unmatched["matching"]["status"], "unmatched")
        self.assertIsNone(unmatched["changed_rows"])
        self.assertEqual(unmatched["fields"], [])
        self.assertEqual((unmatched["rows_added"], unmatched["rows_removed"]), (1, 1))
        self.assertEqual(unmatched["matching"]["positional_diff_rows"], 1)
        self.assertEqual(unmatched["matching"]["positional_changed_fields"], ["y"])

        summary = result["summary"]
        self.assertEqual(summary["rounds_with_table_changes"], ["01", "02", "03"])
        self.assertEqual(summary["rounds_with_numeric_changes"], [])
        self.assertEqual(
            summary["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0}
        )
        self.assertEqual(summary["rounds_with_row_order_changes"], ["02"])
        self.assertEqual(summary["rounds_with_unmatched_tables"], ["03"])
        self.assertEqual(
            summary["table_change_totals"],
            {"changed_rows": 0, "rows_added": 3, "rows_removed": 1},
        )
        self.assertEqual(
            summary["row_matching_totals"],
            {
                "declared_key": 0,
                "inferred_key": 0,
                "content_multiset": 1,
                "unmatched": 1,
                "not_applicable": 1,
            },
        )


if __name__ == "__main__":
    unittest.main()
