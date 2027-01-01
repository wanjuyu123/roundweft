"""Tests for Markdown pipe-table extraction and adjacent-round comparison.

All cases are pure in-memory text; no file, network or subprocess access is
used.  Extraction tests cover GFM syntax, escapes, fences, physical line
numbers and caps.  Comparison tests cover pairing by header column set,
column alignment by name, first-column key matching, candidate row-order
fallback, unresolved cases, numeric parsing/tolerance, caps and JSON safety.
"""

import copy
import json
import unittest

from roundweft.markdown_tables import (
    MAX_CHANGES,
    MAX_COLUMNS,
    MAX_ROWS,
    MAX_TABLES,
    MARKDOWN_TABLES_VERSION,
    NUMERIC_TOLERANCE,
    compare_markdown_tables,
    extract_markdown_tables,
)

CHANGE_KEYS = {
    "path",
    "previous_round_id",
    "row_key",
    "field",
    "before",
    "after",
    "before_text",
    "after_text",
    "locator",
    "before_locator",
    "matching",
    "key_columns",
    "source",
    "table_index",
    "header",
    "certainty",
    "basis",
    "note",
}

EXTRACT_KEYS = {"ok", "tables", "table_count", "truncated", "notes"}
TABLE_KEYS = {"index", "line", "header", "rows", "alignments", "column_count"}
COMPARE_KEYS = {
    "ok",
    "version",
    "tables_compared",
    "changes",
    "unresolved",
    "notes",
    "table_metadata",
}


def md_table(header, rows, *, align=None):
    if align is None:
        align = ["---"] * len(header)
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(align) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def compare(previous, current, **overrides):
    kwargs = {
        "path": "results/notes.md",
        "previous_round_id": "01",
        "current_round_id": "02",
    }
    kwargs.update(overrides)
    return compare_markdown_tables(previous, current, **kwargs)


class MarkdownExtractionTests(unittest.TestCase):
    def test_basic_table_with_alignments_and_lines(self):
        text = (
            "# Results\n"
            "\n"
            "| model | accuracy | loss |\n"
            "| :--- | ---: | :---: |\n"
            "| baseline | 0.80 | 0.45 |\n"
            "| proposed | 0.85 | 0.40 |\n"
        )
        result = extract_markdown_tables(text)
        self.assertEqual(set(result), EXTRACT_KEYS)
        self.assertTrue(result["ok"])
        self.assertEqual(result["table_count"], 1)
        self.assertFalse(result["truncated"])
        self.assertEqual(result["notes"], [])
        table = result["tables"][0]
        self.assertEqual(set(table), TABLE_KEYS)
        self.assertEqual(table["index"], 0)
        self.assertEqual(table["line"], 3)
        self.assertEqual(table["header"], ["model", "accuracy", "loss"])
        self.assertEqual(table["alignments"], ["left", "right", "center"])
        self.assertEqual(table["column_count"], 3)
        self.assertEqual(
            table["rows"],
            [
                (["baseline", "0.80", "0.45"], 5),
                (["proposed", "0.85", "0.40"], 6),
            ],
        )
        self.assertIsInstance(table["rows"][0], tuple)
        self.assertIsInstance(table["rows"][0][0], list)

    def test_table_without_leading_or_trailing_pipes(self):
        text = "model | accuracy\n--- | ---:\nbaseline | 0.80\nproposed | 0.85\n"
        result = extract_markdown_tables(text)
        table = result["tables"][0]
        self.assertEqual(table["line"], 1)
        self.assertEqual(table["header"], ["model", "accuracy"])
        self.assertEqual(table["alignments"], ["none", "right"])
        self.assertEqual(
            table["rows"],
            [(["baseline", "0.80"], 3), (["proposed", "0.85"], 4)],
        )

        leading_only = "| model | accuracy\n| --- | ---\n| baseline | 0.80\n"
        table = extract_markdown_tables(leading_only)["tables"][0]
        self.assertEqual(table["header"], ["model", "accuracy"])
        self.assertEqual(table["rows"], [(["baseline", "0.80"], 3)])

        trailing_only = "model | accuracy |\n--- | --- |\nbaseline | 0.80 |\n"
        table = extract_markdown_tables(trailing_only)["tables"][0]
        self.assertEqual(table["header"], ["model", "accuracy"])
        self.assertEqual(table["rows"], [(["baseline", "0.80"], 3)])

    def test_all_delimiter_alignment_forms(self):
        text = (
            "| a | b | c | d |\n"
            "| --- | :--- | ---: | :---: |\n"
            "| 1 | 2 | 3 | 4 |\n"
        )
        table = extract_markdown_tables(text)["tables"][0]
        self.assertEqual(table["alignments"], ["none", "left", "right", "center"])
        self.assertEqual(table["column_count"], 4)

    def test_escaped_pipes_and_cell_whitespace(self):
        text = (
            "|  label  |  value  | note |\n"
            "| --- | --- | --- |\n"
            "| a \\| b |   1,234.50   | x |\n"
            "| c | 2 | d \\| e |\n"
            "| f | 3 | g \\|\n"
        )
        table = extract_markdown_tables(text)["tables"][0]
        self.assertEqual(table["header"], ["label", "value", "note"])
        self.assertEqual(
            table["rows"],
            [
                (["a | b", "1,234.50", "x"], 3),
                (["c", "2", "d | e"], 4),
                (["f", "3", "g |"], 5),
            ],
        )

    def test_fenced_code_blocks_are_skipped(self):
        text = (
            "```markdown\n"
            "| fake | value |\n"
            "| --- | --- |\n"
            "| a | 1 |\n"
            "```\n"
            "\n"
            "| real | value |\n"
            "| --- | --- |\n"
            "| b | 2 |\n"
            "\n"
            "~~~\n"
            "| tilde | value |\n"
            "| --- | --- |\n"
            "| c | 3 |\n"
            "~~~\n"
            "\n"
            "````md\n"
            "```\n"
            "| nested | value |\n"
            "| --- | --- |\n"
            "| d | 4 |\n"
            "```\n"
            "````\n"
            "\n"
            "| final | value |\n"
            "| --- | --- |\n"
            "| e | 5 |\n"
        )
        result = extract_markdown_tables(text)
        self.assertEqual(result["table_count"], 2)
        self.assertEqual(
            [table["header"] for table in result["tables"]],
            [["real", "value"], ["final", "value"]],
        )
        self.assertEqual([table["line"] for table in result["tables"]], [7, 25])
        self.assertEqual(result["tables"][0]["rows"], [(["b", "2"], 9)])
        self.assertEqual(result["tables"][1]["rows"], [(["e", "5"], 27)])

    def test_unclosed_fence_hides_following_tables(self):
        for fence in ("```", "~~~"):
            text = f"{fence}\n| a | b |\n| --- | --- |\n| 1 | 2 |\n"
            result = extract_markdown_tables(text)
            self.assertEqual(result["tables"], [])
            self.assertEqual(result["table_count"], 0)
            self.assertTrue(result["ok"])

    def test_multiple_tables_and_physical_lines(self):
        text = (
            "| model | score |\n"
            "| --- | --- |\n"
            "| a | 1 |\n"
            "\n"
            "Some text.\n"
            "\n"
            "| run | metric | value |\n"
            "| --- | --- | ---: |\n"
            "| r1 | acc | 0.9 |\n"
        )
        result = extract_markdown_tables(text)
        self.assertEqual(result["table_count"], 2)
        self.assertEqual([table["index"] for table in result["tables"]], [0, 1])
        self.assertEqual([table["line"] for table in result["tables"]], [1, 7])
        self.assertEqual(result["tables"][0]["rows"], [(["a", "1"], 3)])
        self.assertEqual(result["tables"][1]["header"], ["run", "metric", "value"])
        self.assertEqual(result["tables"][1]["alignments"], ["none", "none", "right"])
        self.assertEqual(result["tables"][1]["rows"], [(["r1", "acc", "0.9"], 9)])

    def test_malformed_rows_are_skipped_and_noted(self):
        text = (
            "| a | b |\n"
            "| --- | --- |\n"
            "| 1 | 2 |\n"
            "| 3 |\n"
            "| 4 | 5 | 6 |\n"
            "| 7 | 8 |\n"
        )
        result = extract_markdown_tables(text)
        table = result["tables"][0]
        self.assertEqual(table["rows"], [(["1", "2"], 3), (["7", "8"], 6)])
        self.assertEqual(len(result["notes"]), 2)
        self.assertTrue(
            any("第 4 行" in note and "1 列" in note and "2 列" in note for note in result["notes"])
        )
        self.assertTrue(
            any("第 5 行" in note and "3 列" in note for note in result["notes"])
        )
        self.assertFalse(result["truncated"])

    def test_empty_header_ignored_but_header_only_table_kept(self):
        empty = "|  |  |\n| --- | --- |\n| 1 | 2 |\n"
        result = extract_markdown_tables(empty)
        self.assertEqual(result["tables"], [])
        self.assertEqual(result["table_count"], 0)
        self.assertTrue(any("表头为空" in note for note in result["notes"]))
        self.assertFalse(result["truncated"])

        header_only = "| model | score |\n| --- | --- |\n"
        result = extract_markdown_tables(header_only)
        self.assertEqual(result["table_count"], 1)
        table = result["tables"][0]
        self.assertEqual(table["header"], ["model", "score"])
        self.assertEqual(table["rows"], [])
        self.assertEqual(table["column_count"], 2)
        self.assertEqual(result["notes"], [])

    def test_bad_delimiter_rows_and_non_tables_are_ignored(self):
        mismatch = "| a | b |\n| --- | --- | --- |\n| 1 | 2 |\n"
        result = extract_markdown_tables(mismatch)
        self.assertEqual(result["tables"], [])
        self.assertEqual(len(result["notes"]), 1)
        self.assertIn("分隔行有 3 列", result["notes"][0])

        bad_cells = "| a | b |\n| --- | === |\n"
        result = extract_markdown_tables(bad_cells)
        self.assertEqual(result["tables"], [])
        self.assertEqual(len(result["notes"]), 1)
        self.assertIn("分隔行无效", result["notes"][0])

        no_delimiter = "a | b\nnot a delimiter\n"
        self.assertEqual(extract_markdown_tables(no_delimiter)["tables"], [])
        self.assertEqual(extract_markdown_tables(no_delimiter)["notes"], [])
        self.assertEqual(extract_markdown_tables("Title\n---\n")["tables"], [])
        self.assertEqual(extract_markdown_tables("| lonely | row |\n")["tables"], [])

    def test_caps_are_enforced(self):
        text = (
            "| a | b | c |\n"
            "| --- | --- | --- |\n"
            "| 1 | 2 | 3 |\n"
            "| 4 | 5 | 6 |\n"
            "| 7 | 8 | 9 |\n"
            "\n"
            "| x | y |\n"
            "| --- | --- |\n"
            "| 10 | 11 |\n"
        )
        full = extract_markdown_tables(text)
        self.assertEqual(full["table_count"], 2)
        self.assertFalse(full["truncated"])
        self.assertEqual(len(full["tables"][0]["rows"]), 3)

        capped_tables = extract_markdown_tables(text, max_tables=1)
        self.assertEqual(capped_tables["table_count"], 1)
        self.assertTrue(capped_tables["truncated"])
        self.assertTrue(any("max_tables=1" in note for note in capped_tables["notes"]))

        zero_tables = extract_markdown_tables(text, max_tables=0)
        self.assertEqual(zero_tables["tables"], [])
        self.assertTrue(zero_tables["truncated"])
        self.assertTrue(any("max_tables=0" in note for note in zero_tables["notes"]))

        capped_rows = extract_markdown_tables(text, max_rows=2)
        self.assertEqual(capped_rows["table_count"], 2)
        self.assertTrue(capped_rows["truncated"])
        self.assertEqual(
            capped_rows["tables"][0]["rows"],
            [(["1", "2", "3"], 3), (["4", "5", "6"], 4)],
        )
        self.assertEqual(capped_rows["tables"][1]["rows"], [(["10", "11"], 9)])
        self.assertTrue(
            any("max_rows=2" in note and "省略后续 1 行" in note for note in capped_rows["notes"])
        )

        zero_rows = extract_markdown_tables(text, max_rows=0)
        self.assertEqual(zero_rows["tables"][0]["rows"], [])
        self.assertEqual(zero_rows["tables"][1]["rows"], [])
        self.assertTrue(zero_rows["truncated"])

        capped_columns = extract_markdown_tables(text, max_columns=2)
        self.assertEqual(capped_columns["table_count"], 1)
        self.assertTrue(capped_columns["truncated"])
        self.assertEqual(capped_columns["tables"][0]["header"], ["x", "y"])
        self.assertTrue(
            any("max_columns=2" in note and "整表已跳过" in note for note in capped_columns["notes"])
        )

    def test_line_numbers_with_crlf(self):
        text = "Intro\r\n\r\n| a | b |\r\n| --- | --- |\r\n| 1 | 2 |\r\n\r\nTail"
        table = extract_markdown_tables(text)["tables"][0]
        self.assertEqual(table["line"], 3)
        self.assertEqual(table["header"], ["a", "b"])
        self.assertEqual(table["rows"], [(["1", "2"], 5)])

    def test_blocks_end_table_body(self):
        text = (
            "| a | b |\n"
            "| --- | --- |\n"
            "| 1 | 2 |\n"
            "> | q | r |\n"
            "| 3 | 4 |\n"
            "- item | x\n"
            "\n"
            "| c | d |\n"
            "| --- | --- |\n"
            "| 5 | 6 |\n"
        )
        result = extract_markdown_tables(text)
        self.assertEqual(
            [table["header"] for table in result["tables"]], [["a", "b"], ["c", "d"]]
        )
        self.assertEqual([table["line"] for table in result["tables"]], [1, 8])
        self.assertEqual(result["tables"][0]["rows"], [(["1", "2"], 3)])
        self.assertEqual(result["tables"][1]["rows"], [(["5", "6"], 10)])

    def test_extraction_is_deterministic_json_safe_and_isolated(self):
        text = (
            "| name | value |\n"
            "| --- | ---: |\n"
            "| a \\| b | 1.5 |\n"
        )
        first = extract_markdown_tables(text)
        second = extract_markdown_tables(text)
        self.assertEqual(first, second)
        payload = json.dumps(first, ensure_ascii=False, allow_nan=False)
        decoded = json.loads(payload)
        self.assertEqual(decoded["table_count"], 1)
        self.assertEqual(decoded["tables"][0]["header"], ["name", "value"])
        self.assertEqual(decoded["tables"][0]["rows"], [[["a | b", "1.5"], 3]])

        first["tables"][0]["header"].append("mutated")
        first["tables"][0]["rows"][0][0].append("mutated")
        fresh = extract_markdown_tables(text)
        self.assertEqual(fresh["tables"][0]["header"], ["name", "value"])
        self.assertEqual(fresh["tables"][0]["rows"], [(["a | b", "1.5"], 3)])
        self.assertEqual(
            text,
            "| name | value |\n| --- | ---: |\n| a \\| b | 1.5 |\n",
        )

    def test_non_string_input_returns_not_ok(self):
        for value in (None, b"| a | b |\n| --- | --- |\n", 42):
            result = extract_markdown_tables(value)
            self.assertEqual(set(result), EXTRACT_KEYS)
            self.assertFalse(result["ok"])
            self.assertEqual(result["tables"], [])
            self.assertEqual(result["table_count"], 0)
            self.assertFalse(result["truncated"])
            self.assertTrue(result["notes"])
            json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_public_defaults_and_constants(self):
        self.assertEqual(MARKDOWN_TABLES_VERSION, "0.1")
        self.assertEqual((MAX_TABLES, MAX_ROWS, MAX_COLUMNS), (40, 500, 60))
        self.assertEqual(MAX_CHANGES, 200)
        self.assertEqual(NUMERIC_TOLERANCE, 1e-9)


class MarkdownComparisonTests(unittest.TestCase):
    def test_key_matched_numeric_change_and_change_fields(self):
        previous = (
            "Intro\n"
            "| model | accuracy | loss |\n"
            "| --- | ---: | ---: |\n"
            "| baseline | 0.80 | 0.45 |\n"
            "| proposed | 0.85 | 0.40 |\n"
        )
        current = (
            "Intro\n"
            "| model | accuracy | loss |\n"
            "| --- | ---: | ---: |\n"
            "| baseline | 0.90 | 0.45 |\n"
            "| proposed | 0.85 | 0.40 |\n"
        )
        result = compare(previous, current)
        self.assertEqual(set(result), COMPARE_KEYS)
        self.assertTrue(result["ok"])
        self.assertEqual(result["version"], MARKDOWN_TABLES_VERSION)
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(result["notes"], [])
        self.assertEqual(len(result["changes"]), 1)

        change = result["changes"][0]
        self.assertEqual(set(change), CHANGE_KEYS)
        self.assertNotIn("current_round_id", change)
        self.assertEqual(change["path"], "results/notes.md")
        self.assertEqual(change["previous_round_id"], "01")
        self.assertEqual(change["row_key"], "model=baseline")
        self.assertEqual(change["field"], "accuracy")
        self.assertEqual(change["before"], 0.8)
        self.assertEqual(change["after"], 0.9)
        self.assertEqual(change["before_text"], "0.80")
        self.assertEqual(change["after_text"], "0.90")
        self.assertEqual(change["locator"], "line=4")
        self.assertEqual(change["before_locator"], "line=4")
        self.assertEqual(change["matching"], "key")
        self.assertEqual(change["key_columns"], ["model"])
        self.assertEqual(change["source"], "markdown_table")
        self.assertEqual(change["table_index"], 0)
        self.assertEqual(change["header"], ["model", "accuracy", "loss"])
        self.assertEqual(change["certainty"], "observed")
        self.assertEqual(change["basis"], ["same_row_key", "numeric_value_changed"])
        self.assertIn("model", change["note"])
        self.assertIn("数值发生变化", change["note"])

        self.assertEqual(len(result["table_metadata"]), 1)
        metadata = result["table_metadata"][0]
        self.assertEqual(metadata["path"], "results/notes.md")
        self.assertEqual(metadata["previous_round_id"], "01")
        self.assertEqual(metadata["current_round_id"], "02")
        self.assertEqual(metadata["table_index"], 0)
        self.assertEqual(metadata["previous_table_index"], 0)
        self.assertEqual(metadata["line"], 2)
        self.assertEqual(metadata["previous_line"], 2)
        self.assertEqual(metadata["rows_before"], 2)
        self.assertEqual(metadata["rows_after"], 2)
        self.assertEqual(metadata["status"], "compared")
        self.assertEqual(metadata["matching"], "key")
        self.assertEqual(metadata["key_columns"], ["model"])
        self.assertEqual(metadata["certainty"], "observed")
        self.assertEqual(metadata["matched_rows"], 2)
        self.assertEqual(metadata["rows_unmatched_before"], 0)
        self.assertEqual(metadata["rows_unmatched_after"], 0)
        self.assertFalse(metadata["column_order_changed"])
        self.assertEqual(metadata["changes"], 1)
        self.assertEqual(metadata["changes_omitted"], 0)

    def test_long_row_key_is_bounded_with_digest_suffix(self):
        label = "L" * 200
        previous = md_table(["model", "accuracy"], [[label, "0.80"]], align=["---", "---:"])
        current = md_table(["model", "accuracy"], [[label, "0.90"]], align=["---", "---:"])
        result = compare(previous, current)
        self.assertEqual(len(result["changes"]), 1)
        row_key = result["changes"][0]["row_key"]
        self.assertEqual(len(row_key), 120)
        self.assertTrue(row_key.startswith("model="))
        self.assertIn("… [", row_key)
        self.assertTrue(row_key.endswith("]"))
        self.assertEqual(row_key.count("["), 1)
        self.assertEqual(
            row_key, compare(previous, current)["changes"][0]["row_key"]
        )

    def test_column_reorder_with_numeric_change(self):
        previous = md_table(
            ["model", "accuracy", "loss"],
            [["baseline", "0.80", "0.45"], ["proposed", "0.85", "0.40"]],
            align=["---", "---:", "---:"],
        )
        current = md_table(
            ["model", "loss", "accuracy"],
            [["baseline", "0.45", "0.90"], ["proposed", "0.40", "0.85"]],
            align=["---", "---:", "---:"],
        )
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "model=baseline")
        self.assertEqual(change["field"], "accuracy")
        self.assertEqual(change["before"], 0.8)
        self.assertEqual(change["after"], 0.9)
        self.assertEqual(change["before_text"], "0.80")
        self.assertEqual(change["after_text"], "0.90")
        self.assertEqual(change["locator"], "line=3")
        self.assertEqual(change["before_locator"], "line=3")
        self.assertEqual(change["matching"], "key")
        self.assertEqual(change["key_columns"], ["model"])
        self.assertEqual(change["header"], ["model", "loss", "accuracy"])
        self.assertEqual(change["certainty"], "observed")
        self.assertEqual(
            change["basis"],
            ["same_row_key", "numeric_value_changed", "columns_aligned_by_name"],
        )
        metadata = result["table_metadata"][0]
        self.assertTrue(metadata["column_order_changed"])
        self.assertEqual(metadata["status"], "compared")
        self.assertEqual(metadata["matching"], "key")
        self.assertEqual(metadata["changes"], 1)
        self.assertTrue(any("列顺序与上一轮不同" in note for note in result["notes"]))

    def test_column_reorder_without_numeric_change(self):
        previous = md_table(
            ["model", "accuracy", "loss"],
            [["baseline", "0.80", "0.45"], ["proposed", "0.85", "0.40"]],
        )
        current = md_table(
            ["model", "loss", "accuracy"],
            [["baseline", "0.45", "0.80"], ["proposed", "0.40", "0.85"]],
        )
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["table_metadata"]), 1)
        metadata = result["table_metadata"][0]
        self.assertEqual(metadata["status"], "compared")
        self.assertEqual(metadata["matched_rows"], 2)
        self.assertEqual(metadata["changes"], 0)
        self.assertTrue(metadata["column_order_changed"])
        self.assertTrue(any("列顺序与上一轮不同" in note for note in result["notes"]))

    def test_label_column_moved_by_reorder_is_still_used_as_key(self):
        previous = md_table(
            ["model", "accuracy"],
            [["baseline", "0.80"], ["proposed", "0.85"]],
            align=["---", "---:"],
        )
        current = md_table(
            ["accuracy", "model"],
            [["0.90", "baseline"], ["0.85", "proposed"]],
            align=["---:", "---"],
        )
        result = compare(previous, current)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "model=baseline")
        self.assertEqual(change["field"], "accuracy")
        self.assertEqual(change["before"], 0.8)
        self.assertEqual(change["after"], 0.9)
        self.assertEqual(change["locator"], "line=3")
        self.assertEqual(change["before_locator"], "line=3")
        self.assertEqual(change["matching"], "key")
        self.assertEqual(change["key_columns"], ["model"])
        self.assertEqual(change["header"], ["accuracy", "model"])
        self.assertEqual(change["certainty"], "observed")
        metadata = result["table_metadata"][0]
        self.assertTrue(metadata["column_order_changed"])
        self.assertEqual(metadata["matching"], "key")
        self.assertEqual(metadata["key_columns"], ["model"])
        self.assertEqual(metadata["matched_rows"], 2)

    def test_added_and_removed_columns_are_unresolved(self):
        previous = md_table(["model", "accuracy"], [["baseline", "0.80"]], align=["---", "---:"])
        current = md_table(
            ["model", "accuracy", "loss"],
            [["baseline", "0.80", "0.45"]],
            align=["---", "---:", "---:"],
        )
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["tables_compared"], 0)
        self.assertEqual(result["changes"], [])
        self.assertEqual(len(result["unresolved"]), 2)
        added, removed = result["unresolved"]
        self.assertEqual(added["status"], "table_added")
        self.assertEqual(added["reason"], "table_added")
        self.assertEqual(added["side"], "current")
        self.assertEqual(added["table_index"], 0)
        self.assertIsNone(added["previous_table_index"])
        self.assertEqual(added["header"], ["model", "accuracy", "loss"])
        self.assertEqual(removed["status"], "table_removed")
        self.assertEqual(removed["reason"], "table_removed")
        self.assertEqual(removed["side"], "previous")
        self.assertIsNone(removed["table_index"])
        self.assertEqual(removed["previous_table_index"], 0)
        self.assertEqual(removed["previous_header"], ["model", "accuracy"])
        self.assertEqual(removed["header"], [])
        self.assertEqual(
            [metadata["status"] for metadata in result["table_metadata"]],
            ["added", "removed"],
        )
        self.assertTrue(
            any("没有列集合一致" in note and "未做数值比较" in note for note in result["notes"])
        )

    def test_added_table_only_and_removed_table_only(self):
        table = md_table(["model", "accuracy"], [["a", "0.80"]], align=["---", "---:"])
        added = compare("", table)
        self.assertTrue(added["ok"])
        self.assertEqual(added["tables_compared"], 0)
        self.assertEqual(added["changes"], [])
        self.assertEqual(len(added["unresolved"]), 1)
        self.assertEqual(added["unresolved"][0]["status"], "table_added")
        self.assertEqual(added["table_metadata"][0]["status"], "added")
        self.assertEqual(added["table_metadata"][0]["rows_before"], 0)
        self.assertEqual(added["table_metadata"][0]["rows_after"], 1)

        removed = compare(table, "")
        self.assertEqual(removed["tables_compared"], 0)
        self.assertEqual(len(removed["unresolved"]), 1)
        self.assertEqual(removed["unresolved"][0]["status"], "table_removed")
        self.assertEqual(removed["table_metadata"][0]["status"], "removed")
        self.assertEqual(removed["table_metadata"][0]["rows_before"], 1)
        self.assertEqual(removed["table_metadata"][0]["rows_after"], 0)

        empty = compare("", "")
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["tables_compared"], 0)
        self.assertEqual(empty["changes"], [])
        self.assertEqual(empty["unresolved"], [])
        self.assertEqual(empty["notes"], [])
        self.assertEqual(empty["table_metadata"], [])

    def test_duplicate_header_sets_pair_in_order_of_appearance(self):
        previous = (
            "| model | accuracy |\n"
            "| --- | ---: |\n"
            "| a | 0.80 |\n"
            "| b | 0.70 |\n"
            "\n"
            "| model | accuracy |\n"
            "| --- | ---: |\n"
            "| c | 0.60 |\n"
            "| d | 0.50 |\n"
        )
        current = (
            "| model | accuracy |\n"
            "| --- | ---: |\n"
            "| a | 0.80 |\n"
            "| b | 0.70 |\n"
            "\n"
            "| model | accuracy |\n"
            "| --- | ---: |\n"
            "| c | 0.65 |\n"
            "| d | 0.50 |\n"
        )
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 2)
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "model=c")
        self.assertEqual(change["field"], "accuracy")
        self.assertEqual(change["before"], 0.6)
        self.assertEqual(change["after"], 0.65)
        self.assertEqual(change["table_index"], 1)
        self.assertEqual(change["locator"], "line=8")
        self.assertEqual(change["before_locator"], "line=8")
        self.assertEqual(
            [metadata["table_index"] for metadata in result["table_metadata"]], [0, 1]
        )
        self.assertEqual(
            [metadata["previous_table_index"] for metadata in result["table_metadata"]],
            [0, 1],
        )
        self.assertEqual(
            [metadata["changes"] for metadata in result["table_metadata"]], [0, 1]
        )

    def test_tables_pair_by_header_set_not_by_position(self):
        previous = (
            "| model | accuracy |\n"
            "| --- | ---: |\n"
            "| a | 0.80 |\n"
            "\n"
            "| run | loss |\n"
            "| --- | ---: |\n"
            "| r1 | 0.45 |\n"
        )
        current = (
            "| run | loss |\n"
            "| --- | ---: |\n"
            "| r1 | 0.40 |\n"
            "\n"
            "| model | accuracy |\n"
            "| --- | ---: |\n"
            "| a | 0.80 |\n"
        )
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 2)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "run=r1")
        self.assertEqual(change["field"], "loss")
        self.assertEqual(change["before"], 0.45)
        self.assertEqual(change["after"], 0.4)
        self.assertEqual(change["table_index"], 0)
        self.assertEqual(change["header"], ["run", "loss"])
        self.assertEqual(change["locator"], "line=3")
        self.assertEqual(change["before_locator"], "line=7")
        self.assertEqual(
            [metadata["table_index"] for metadata in result["table_metadata"]], [0, 1]
        )
        self.assertEqual(
            [metadata["previous_table_index"] for metadata in result["table_metadata"]],
            [1, 0],
        )
        self.assertEqual(
            [metadata["status"] for metadata in result["table_metadata"]],
            ["compared", "compared"],
        )

    def test_duplicate_first_column_keys_fall_back_to_row_order(self):
        previous = md_table(
            ["group", "value"], [["A", "0.10"], ["A", "0.20"]], align=["---", "---:"]
        )
        current = md_table(
            ["group", "value"], [["A", "0.15"], ["A", "0.20"]], align=["---", "---:"]
        )
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "row=3")
        self.assertEqual(change["field"], "value")
        self.assertEqual(change["before"], 0.1)
        self.assertEqual(change["after"], 0.15)
        self.assertEqual(change["before_text"], "0.10")
        self.assertEqual(change["after_text"], "0.15")
        self.assertEqual(change["locator"], "line=3")
        self.assertEqual(change["before_locator"], "line=3")
        self.assertEqual(change["matching"], "row_order")
        self.assertEqual(change["key_columns"], [])
        self.assertEqual(change["certainty"], "candidate")
        self.assertEqual(change["basis"], ["same_row_order", "numeric_value_changed"])
        self.assertIn("candidate", change["note"])
        metadata = result["table_metadata"][0]
        self.assertEqual(metadata["status"], "compared")
        self.assertEqual(metadata["matching"], "row_order")
        self.assertEqual(metadata["key_columns"], [])
        self.assertEqual(metadata["certainty"], "candidate")
        self.assertEqual(metadata["matched_rows"], 2)
        self.assertTrue(any("按行序" in note and "candidate" in note for note in result["notes"]))

    def test_empty_first_column_keys_fall_back_to_row_order(self):
        previous = md_table(["label", "value"], [["", "0.10"], ["", "0.20"]], align=["---", "---:"])
        current = md_table(["label", "value"], [["", "0.25"], ["", "0.20"]], align=["---", "---:"])
        result = compare(previous, current)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["matching"], "row_order")
        self.assertEqual(change["key_columns"], [])
        self.assertEqual(change["certainty"], "candidate")
        self.assertEqual(change["row_key"], "row=3")
        self.assertEqual(change["before"], 0.1)
        self.assertEqual(change["after"], 0.25)
        self.assertTrue(any("按行序" in note for note in result["notes"]))

    def test_row_count_change_without_usable_key_is_unresolved(self):
        previous = md_table(
            ["group", "value"], [["A", "0.10"], ["A", "0.20"]], align=["---", "---:"]
        )
        current = md_table(
            ["group", "value"],
            [["A", "0.15"], ["A", "0.20"], ["A", "0.30"]],
            align=["---", "---:"],
        )
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["changes"], [])
        self.assertEqual(len(result["unresolved"]), 1)
        unresolved = result["unresolved"][0]
        self.assertEqual(unresolved["status"], "comparison_incomplete")
        self.assertEqual(unresolved["reason"], "no_row_key")
        self.assertEqual(unresolved["side"], "both")
        self.assertEqual(unresolved["table_index"], 0)
        self.assertEqual(unresolved["previous_table_index"], 0)
        self.assertIn("2 行", unresolved["detail"])
        self.assertIn("3 行", unresolved["detail"])
        metadata = result["table_metadata"][0]
        self.assertEqual(metadata["status"], "unresolved")
        self.assertEqual(metadata["reason"], "no_row_key")
        self.assertEqual(metadata["matching"], "")
        self.assertEqual(metadata["matched_rows"], 0)
        self.assertEqual(metadata["rows_unmatched_before"], 2)
        self.assertEqual(metadata["rows_unmatched_after"], 3)
        self.assertTrue(any("未按行序做数值比较" in note for note in result["notes"]))

    def test_key_match_with_added_and_removed_rows_compares_matched_only(self):
        previous = md_table(
            ["model", "accuracy"],
            [["a", "0.80"], ["b", "0.70"], ["d", "0.50"]],
            align=["---", "---:"],
        )
        current = md_table(
            ["model", "accuracy"],
            [["a", "0.85"], ["b", "0.70"], ["c", "0.60"]],
            align=["---", "---:"],
        )
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "model=a")
        self.assertEqual(change["before"], 0.8)
        self.assertEqual(change["after"], 0.85)
        self.assertEqual(change["locator"], "line=3")
        self.assertEqual(change["before_locator"], "line=3")
        metadata = result["table_metadata"][0]
        self.assertEqual(metadata["status"], "compared")
        self.assertEqual(metadata["matched_rows"], 2)
        self.assertEqual(metadata["rows_unmatched_before"], 1)
        self.assertEqual(metadata["rows_unmatched_after"], 1)
        self.assertEqual(metadata["changes"], 1)
        self.assertTrue(
            any(
                "上一轮 1 行、本轮 1 行未参与数值比较" in note
                for note in result["notes"]
            )
        )

    def test_zero_matched_keys_is_unresolved_not_row_order(self):
        previous = md_table(["model", "accuracy"], [["a", "0.80"], ["b", "0.70"]])
        current = md_table(["model", "accuracy"], [["c", "0.85"], ["d", "0.75"]])
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["changes"], [])
        self.assertEqual(len(result["unresolved"]), 1)
        unresolved = result["unresolved"][0]
        self.assertEqual(unresolved["status"], "comparison_incomplete")
        self.assertEqual(unresolved["reason"], "no_matched_row_key")
        self.assertEqual(unresolved["side"], "both")
        self.assertIn("匹配到 0 行", unresolved["detail"])
        metadata = result["table_metadata"][0]
        self.assertEqual(metadata["status"], "unresolved")
        self.assertEqual(metadata["reason"], "no_matched_row_key")
        self.assertEqual(metadata["matching"], "key")
        self.assertEqual(metadata["key_columns"], ["model"])
        self.assertEqual(metadata["matched_rows"], 0)
        self.assertEqual(metadata["rows_unmatched_before"], 2)
        self.assertEqual(metadata["rows_unmatched_after"], 2)
        self.assertTrue(any("匹配到 0 行" in note for note in result["notes"]))

    def test_header_only_previous_table_is_compared_without_changes(self):
        previous = md_table(["model", "accuracy"], [])
        current = md_table(["model", "accuracy"], [["a", "0.80"]], align=["---", "---:"])
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["unresolved"], [])
        metadata = result["table_metadata"][0]
        self.assertEqual(metadata["status"], "compared")
        self.assertEqual(metadata["matching"], "key")
        self.assertEqual(metadata["matched_rows"], 0)
        self.assertEqual(metadata["rows_unmatched_before"], 0)
        self.assertEqual(metadata["rows_unmatched_after"], 1)
        self.assertTrue(any("未参与数值比较" in note for note in result["notes"]))

    def test_non_numeric_and_empty_cells_are_ignored(self):
        previous = md_table(
            ["model", "accuracy", "status"],
            [
                ["a", "0.80", "pending"],
                ["b", "", "open"],
                ["c", "n/a", "closed"],
                ["d", "0.70", "pending"],
            ],
            align=["---", "---:", "---"],
        )
        current = md_table(
            ["model", "accuracy", "status"],
            [
                ["a", "0.85", "done"],
                ["b", "0.50", "open"],
                ["c", "n/a", "closed"],
                ["d", "0.70*", "done"],
            ],
            align=["---", "---:", "---"],
        )
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "model=a")
        self.assertEqual(change["field"], "accuracy")
        self.assertEqual(change["before"], 0.8)
        self.assertEqual(change["after"], 0.85)
        self.assertEqual({item["field"] for item in result["changes"]}, {"accuracy"})
        self.assertEqual({item["row_key"] for item in result["changes"]}, {"model=a"})

    def test_numeric_formats_thousands_scientific_and_tolerance(self):
        previous = md_table(
            ["model", "accuracy", "loss"],
            [
                ["a", "1,000.0", "1e-3"],
                ["b", "-0.50", ".5"],
                ["c", "0.80", "2"],
            ],
            align=["---", "---:", "---:"],
        )
        current = md_table(
            ["model", "accuracy", "loss"],
            [
                ["a", "1000", "0.001"],
                ["b", "-0.5000000005", "0.5"],
                ["c", "0.800000002", "2.0"],
            ],
            align=["---", "---:", "---:"],
        )
        result = compare(previous, current)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "model=c")
        self.assertEqual(change["field"], "accuracy")
        self.assertEqual(change["before_text"], "0.80")
        self.assertEqual(change["after_text"], "0.800000002")
        self.assertEqual(change["before"], 0.8)
        self.assertEqual(change["after"], 0.800000002)
        self.assertEqual(change["locator"], "line=5")
        self.assertEqual(change["before_locator"], "line=5")
        self.assertIsInstance(change["before"], float)
        self.assertIsInstance(change["after"], float)
        self.assertGreater(abs(change["after"] - change["before"]), NUMERIC_TOLERANCE)

    def test_locators_use_after_and_before_row_physical_lines(self):
        previous = md_table(
            ["model", "accuracy"], [["a", "0.80"], ["b", "0.70"]], align=["---", "---:"]
        )
        current = "# Round 2\n\n" + md_table(
            ["model", "accuracy"], [["a", "0.85"], ["b", "0.70"]], align=["---", "---:"]
        )
        result = compare(previous, current)
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "model=a")
        self.assertEqual(change["locator"], "line=5")
        self.assertEqual(change["before_locator"], "line=3")
        self.assertEqual(change["table_index"], 0)
        metadata = result["table_metadata"][0]
        self.assertEqual(metadata["line"], 3)
        self.assertEqual(metadata["previous_line"], 1)

    def test_max_changes_caps_changes_and_reports_omitted(self):
        previous = md_table(
            ["model", "a", "b"],
            [["x", "1", "10"], ["y", "2", "20"]],
            align=["---", "---:", "---:"],
        )
        current = md_table(
            ["model", "a", "b"],
            [["x", "3", "30"], ["y", "4", "40"]],
            align=["---", "---:", "---:"],
        )
        full = compare(previous, current)
        self.assertEqual(len(full["changes"]), 4)
        self.assertEqual(
            [(item["row_key"], item["field"]) for item in full["changes"]],
            [("model=x", "a"), ("model=x", "b"), ("model=y", "a"), ("model=y", "b")],
        )

        capped = compare(previous, current, max_changes=2)
        self.assertEqual(len(capped["changes"]), 2)
        self.assertEqual(
            [(item["row_key"], item["field"]) for item in capped["changes"]],
            [("model=x", "a"), ("model=x", "b")],
        )
        self.assertTrue(
            any(
                "max_changes=2" in note and "另有 2 条未列出" in note
                for note in capped["notes"]
            )
        )
        metadata = capped["table_metadata"][0]
        self.assertEqual(metadata["changes"], 2)
        self.assertEqual(metadata["changes_omitted"], 2)

        none = compare(previous, current, max_changes=0)
        self.assertEqual(none["changes"], [])
        self.assertTrue(
            any(
                "max_changes=0" in note and "另有 4 条未列出" in note
                for note in none["notes"]
            )
        )
        self.assertEqual(none["table_metadata"][0]["changes_omitted"], 4)

    def test_non_text_inputs_return_not_ok(self):
        table = md_table(["model", "accuracy"], [["a", "0.80"]])
        cases = [
            (None, table, "previous"),
            (table, None, "current"),
            (None, None, "both"),
            (b"| a |\n| --- |\n| 1 |\n", table, "previous"),
        ]
        for previous, current, expected_side in cases:
            result = compare(previous, current)
            self.assertEqual(set(result), COMPARE_KEYS)
            self.assertFalse(result["ok"])
            self.assertEqual(result["version"], MARKDOWN_TABLES_VERSION)
            self.assertEqual(result["tables_compared"], 0)
            self.assertEqual(result["changes"], [])
            self.assertEqual(result["table_metadata"], [])
            self.assertEqual(len(result["unresolved"]), 1)
            unresolved = result["unresolved"][0]
            self.assertEqual(unresolved["status"], "comparison_incomplete")
            self.assertEqual(unresolved["reason"], "input_not_text")
            self.assertEqual(unresolved["side"], expected_side)
            self.assertIsNone(unresolved["table_index"])
            self.assertIsNone(unresolved["previous_table_index"])
            self.assertTrue(result["notes"])
            json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_parse_notes_from_both_sides_are_propagated(self):
        previous = (
            "```\n"
            "| fake | value |\n"
            "| --- | --- |\n"
            "| x | 1 |\n"
            "```\n"
            "\n"
            "| model | accuracy |\n"
            "| --- | ---: |\n"
            "| a | 0.80 |\n"
            "| broken |\n"
            "| b | 0.90 |\n"
        )
        current = previous.replace("| a | 0.80 |", "| a | 0.85 |")
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "model=a")
        self.assertEqual(change["before"], 0.8)
        self.assertEqual(change["after"], 0.85)
        self.assertEqual(change["locator"], "line=9")
        self.assertEqual(change["before_locator"], "line=9")
        self.assertTrue(any(note.startswith("上一轮解析：") for note in result["notes"]))
        self.assertTrue(any(note.startswith("本轮解析：") for note in result["notes"]))
        self.assertTrue(
            any("第 10 行" in note and "已跳过该行" in note for note in result["notes"])
        )

    def test_duplicate_column_names_are_unresolved(self):
        previous = md_table(
            ["model", "accuracy", "accuracy"],
            [["a", "0.80", "0.70"]],
            align=["---", "---:", "---:"],
        )
        current = md_table(
            ["model", "accuracy", "accuracy"],
            [["a", "0.85", "0.70"]],
            align=["---", "---:", "---:"],
        )
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["tables_compared"], 0)
        self.assertEqual(result["changes"], [])
        self.assertEqual(len(result["unresolved"]), 2)
        current_issue, previous_issue = result["unresolved"]
        self.assertEqual(current_issue["side"], "current")
        self.assertEqual(current_issue["status"], "comparison_incomplete")
        self.assertEqual(current_issue["reason"], "duplicate_column_names")
        self.assertEqual(current_issue["table_index"], 0)
        self.assertEqual(current_issue["header"], ["model", "accuracy", "accuracy"])
        self.assertIn("重复列名", current_issue["detail"])
        self.assertIn("「accuracy」", current_issue["detail"])
        self.assertEqual(previous_issue["side"], "previous")
        self.assertEqual(previous_issue["reason"], "duplicate_column_names")
        self.assertEqual(previous_issue["previous_table_index"], 0)
        self.assertEqual(
            [metadata["status"] for metadata in result["table_metadata"]],
            ["unresolved", "unresolved"],
        )
        self.assertEqual(
            [metadata["reason"] for metadata in result["table_metadata"]],
            ["duplicate_column_names", "duplicate_column_names"],
        )
        self.assertTrue(any("重复列名" in note for note in result["notes"]))

    def test_single_unnamed_column_is_compared_with_fallback_name(self):
        previous = md_table(
            ["", "baseline", "proposed"],
            [["accuracy", "0.80", "0.85"], ["loss", "0.45", "0.40"]],
            align=["---", "---:", "---:"],
        )
        current = md_table(
            ["", "baseline", "proposed"],
            [["accuracy", "0.90", "0.85"], ["loss", "0.45", "0.35"]],
            align=["---", "---:", "---:"],
        )
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 2)
        first, second = result["changes"]
        self.assertEqual(first["row_key"], "column_1=accuracy")
        self.assertEqual(first["field"], "baseline")
        self.assertEqual(first["before"], 0.8)
        self.assertEqual(first["after"], 0.9)
        self.assertEqual(first["key_columns"], ["column_1"])
        self.assertEqual(first["header"], ["", "baseline", "proposed"])
        self.assertEqual(first["locator"], "line=3")
        self.assertEqual(second["row_key"], "column_1=loss")
        self.assertEqual(second["field"], "proposed")
        self.assertEqual(second["before"], 0.4)
        self.assertEqual(second["after"], 0.35)
        self.assertEqual(second["locator"], "line=4")
        metadata = result["table_metadata"][0]
        self.assertEqual(metadata["status"], "compared")
        self.assertEqual(metadata["matching"], "key")
        self.assertEqual(metadata["key_columns"], ["column_1"])
        self.assertEqual(metadata["matched_rows"], 2)

    def test_unnamed_non_key_column_uses_fallback_field(self):
        previous = md_table(
            ["label", ""], [["A", "0.10"], ["A", "0.20"]], align=["---", "---:"]
        )
        current = md_table(
            ["label", ""], [["A", "0.15"], ["A", "0.20"]], align=["---", "---:"]
        )
        result = compare(previous, current)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["matching"], "row_order")
        self.assertEqual(change["row_key"], "row=3")
        self.assertEqual(change["field"], "column_2")
        self.assertEqual(change["before"], 0.1)
        self.assertEqual(change["after"], 0.15)

    def test_multiple_unnamed_columns_are_unresolved(self):
        previous = md_table(["model", "", ""], [["a", "0.80", "0.70"]])
        current = md_table(["model", "", ""], [["a", "0.85", "0.70"]])
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 0)
        self.assertEqual(result["changes"], [])
        self.assertEqual(len(result["unresolved"]), 2)
        reasons = {item["reason"] for item in result["unresolved"]}
        self.assertEqual(reasons, {"empty_column_name"})
        for item in result["unresolved"]:
            self.assertEqual(item["status"], "comparison_incomplete")
            self.assertIn("同时为空", item["detail"])
        self.assertTrue(any("同时为空" in note for note in result["notes"]))

    def test_deterministic_json_safe_and_inputs_unchanged(self):
        previous = (
            "| model | accuracy |\n"
            "| --- | ---: |\n"
            "| a | 0.80 |\n"
            "| b | 0.70 |\n"
            "\n"
            "| note | value |\n"
            "| --- | --- |\n"
            "| x | 1 |\n"
        )
        current = (
            "| model | accuracy |\n"
            "| --- | ---: |\n"
            "| a | 0.85 |\n"
            "| b | 0.70 |\n"
            "\n"
            "| note | value |\n"
            "| --- | --- |\n"
            "| x | 2 |\n"
            "\n"
            "| extra | count |\n"
            "| --- | ---: |\n"
            "| z | 3 |\n"
        )
        previous_original = copy.deepcopy(previous)
        current_original = copy.deepcopy(current)
        first = compare(previous, current, max_changes=10)
        second = compare(previous, current, max_changes=10)
        self.assertEqual(first, second)
        self.assertEqual(previous, previous_original)
        self.assertEqual(current, current_original)

        payload = json.dumps(first, ensure_ascii=False, allow_nan=False)
        decoded = json.loads(payload)
        self.assertEqual(decoded, first)
        self.assertEqual(len(first["changes"]), 2)
        self.assertEqual(
            [(item["row_key"], item["field"]) for item in first["changes"]],
            [("model=a", "accuracy"), ("note=x", "value")],
        )
        self.assertEqual([item["table_index"] for item in first["changes"]], [0, 1])
        self.assertEqual(
            [item["status"] for item in first["unresolved"]], ["table_added"]
        )
        self.assertEqual(
            [metadata["status"] for metadata in first["table_metadata"]],
            ["compared", "compared", "added"],
        )
        self.assertEqual(first["tables_compared"], 2)

        first["changes"][0]["header"].append("mutated")
        first["table_metadata"][0]["key_columns"].append("mutated")
        fresh = compare(previous, current, max_changes=10)
        self.assertEqual(fresh, second)

    def test_extraction_row_cap_notes_reach_comparison(self):
        rows = [[f"r{index}", str(index)] for index in range(501)]
        previous = md_table(["model", "value"], rows, align=["---", "---:"])
        changed_rows = [["r0", "999"]] + rows[1:]
        current = md_table(["model", "value"], changed_rows, align=["---", "---:"])
        result = compare(previous, current)
        self.assertEqual(result["tables_compared"], 1)
        self.assertEqual(len(result["changes"]), 1)
        change = result["changes"][0]
        self.assertEqual(change["row_key"], "model=r0")
        self.assertEqual(change["before"], 0.0)
        self.assertEqual(change["after"], 999.0)
        self.assertEqual(change["locator"], "line=3")
        self.assertEqual(change["before_locator"], "line=3")
        self.assertTrue(
            any("上一轮解析：" in note and "max_rows=500" in note for note in result["notes"])
        )
        self.assertTrue(
            any("本轮解析：" in note and "max_rows=500" in note for note in result["notes"])
        )
        metadata = result["table_metadata"][0]
        self.assertEqual(metadata["rows_before"], 500)
        self.assertEqual(metadata["rows_after"], 500)
        self.assertEqual(metadata["matched_rows"], 500)


if __name__ == "__main__":
    unittest.main()
