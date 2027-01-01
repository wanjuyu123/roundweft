"""Tests for the mechanical observation layer (roundweft.observations, v0.0.12).

The real public regression lives in tests/test_public_case_regression.py.
These tests use small synthetic Git repositories and plain folders so every
comparison rule and every fallback/limitation path is exercised cheaply.
"""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roundweft import observations as observations_module
from roundweft.discovery import infer_rounds
from roundweft.observations import (
    OBSERVATION_VERSION,
    ObservationError,
    build_observations,
    observe_project,
)

HAS_GIT = shutil.which("git") is not None
GENERATED_AT = "2026-12-30T12:00:00Z"
GENERATED_AT_ISO = "2026-12-30T12:00:00+00:00"

TOP_KEYS = {
    "observation_version",
    "kind",
    "generated_at",
    "project",
    "method",
    "confidence",
    "rounds",
    "summary",
    "limitations",
    "semantic_layer",
}
ROUND_KEYS = {
    "id",
    "title",
    "source",
    "parent",
    "date",
    "files",
    "categories",
    "code",
    "tables",
    "repetition",
    "notes",
    "inventory",
}
TABLE_KEYS = {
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
FIELD_KEYS = {
    "name",
    "changed",
    "numeric_changed",
    "mean_before",
    "mean_after",
    "median_before",
    "median_after",
    "direction",
    "values_increased",
    "values_decreased",
    "min_delta",
    "max_delta",
}
SUMMARY_KEYS = {
    "round_count",
    "file_change_counts",
    "rounds_with_research_changes",
    "rounds_with_code_changes",
    "rounds_with_table_changes",
    "rounds_with_numeric_changes",
    "rounds_with_row_order_changes",
    "rounds_with_unmatched_tables",
    "numeric_change_totals",
    "table_change_totals",
    "row_matching_totals",
    "repetition_candidate_ids",
    "exact_duplicate_count",
    "exact_duplicate_round_ids",
    "inventory_only_round_ids",
    "limitations",
}


def write(path: Path, text: str) -> Path:
    """Write UTF-8 text with LF newlines (independent of platform newline)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def write_bytes(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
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
    """Map relative path -> (sha256, size, mtime_ns) for every file under root."""
    result: dict[str, tuple[str, int, int]] = {}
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


class ObservationSyntaxTests(unittest.TestCase):
    """Schema shape, validation and read-only behaviour on a small Git repo."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self._repo = init_repo(self.root / "repo")

    def _two_commit_repo(self) -> tuple[Path, dict]:
        repo = self._repo
        write(repo / "src" / "analysis.py", "VALUE = 1\n")
        write(repo / "results" / "metrics.csv", "metric,value\nloss,0.5\nloss,0.4\n")
        write(repo / "notes.md", "# Notes\n\nFirst round.\n")
        write(repo / ".env", "TOKEN=not-a-real-token\n")
        commit_all(repo, "round 01: initial analysis")
        write(repo / "src" / "analysis.py", "VALUE = 2\nprint(VALUE)\n")
        write(repo / "results" / "metrics.csv", "metric,value\nloss,0.4\nloss,0.2\n")
        write(repo / "notes.md", "# Notes\n\nSecond round.\n")
        commit_all(repo, "round 02: update analysis")
        return repo, infer_rounds(repo)

    def test_schema_keys_and_core_values(self):
        repo, inference = self._two_commit_repo()
        result = build_observations(
            repo, inference, title="Demo Project", generated_at=GENERATED_AT
        )
        self.assertEqual(set(result), TOP_KEYS)
        self.assertEqual(result["observation_version"], OBSERVATION_VERSION)
        self.assertEqual(result["observation_version"], "0.2")
        self.assertEqual(result["kind"], "mechanical_observation")
        self.assertEqual(result["generated_at"], GENERATED_AT_ISO)
        self.assertEqual(result["method"], "git-history")
        self.assertEqual(result["confidence"], "medium")
        self.assertEqual(
            result["project"],
            {
                "id": result["project"]["id"],
                "title": "Demo Project",
                "root": repo.resolve().as_posix(),
            },
        )
        self.assertTrue(result["project"]["id"].startswith("proj-"))
        self.assertEqual(len(result["project"]["id"]), len("proj-") + 12)
        self.assertFalse(result["semantic_layer"]["included"])
        self.assertIn("No semantic labels", result["semantic_layer"]["note"])
        self.assertEqual(result["summary"]["limitations"], result["limitations"])
        self.assertEqual(set(result["summary"]), SUMMARY_KEYS)
        self.assertGreaterEqual(len(result["limitations"]), 8)
        self.assertTrue(any("not verdicts" in item for item in result["limitations"]))
        self.assertTrue(any("not parsed" in item for item in result["limitations"]))

        self.assertEqual([item["id"] for item in result["rounds"]], ["01", "02"])
        for round_item in result["rounds"]:
            self.assertEqual(set(round_item), ROUND_KEYS)
            self.assertEqual(
                set(round_item["files"]), {"added", "modified", "removed", "renamed"}
            )
            self.assertEqual(
                set(round_item["code"]), {"changed_files", "added_lines", "removed_lines"}
            )
            self.assertEqual(
                set(round_item["repetition"]),
                {"candidate", "signals", "exact_duplicate_files", "note"},
            )
            for table in round_item["tables"]:
                self.assertEqual(set(table), TABLE_KEYS)
                self.assertEqual(set(table["matching"]), MATCHING_KEYS)
                self.assertEqual(list(table)[0], "matching")
                for field in table["fields"]:
                    self.assertEqual(set(field), FIELD_KEYS)
        # JSON-serialisable, no absolute path except project.root.
        json.dumps(result)

    def test_round_metadata_sources_parents_and_dates(self):
        repo, inference = self._two_commit_repo()
        result = build_observations(repo, inference, generated_at=GENERATED_AT)
        first, second = result["rounds"]
        self.assertEqual(first["parent"], None)
        self.assertEqual(second["parent"]["ref"], first["source"]["ref"])
        self.assertEqual(second["parent"]["subject"], "round 01: initial analysis")
        self.assertEqual(second["source"]["kind"], "git")
        self.assertEqual(second["source"]["subject"], "round 02: update analysis")
        self.assertEqual(second["title"], "round 02: update analysis")
        self.assertEqual(second["source"]["date"], second["date"])
        self.assertIn("T", second["date"])
        self.assertEqual(len(second["source"]["ref"]), 40)
        self.assertEqual(second["parent"]["ref"], first["source"]["ref"])
        self.assertTrue(any("Root commit" in note for note in first["notes"]))
        self.assertEqual(
            first["files"],
            {
                "added": ["notes.md", "results/metrics.csv", "src/analysis.py"],
                "modified": [],
                "removed": [],
                "renamed": [],
            },
        )
        self.assertEqual(
            sorted(first["categories"]),
            ["code", "research_record", "result_table"],
        )
        self.assertEqual(first["categories"]["code"]["paths"], ["src/analysis.py"])
        self.assertEqual(first["categories"]["code"]["count"], 1)
        self.assertEqual(
            second["files"]["modified"],
            ["notes.md", "results/metrics.csv", "src/analysis.py"],
        )
        self.assertEqual(
            second["code"],
            {"changed_files": 1, "added_lines": 2, "removed_lines": 1},
        )
        # .env is hidden and sensitive: it must not appear anywhere.
        self.assertNotIn(".env", json.dumps(result))
        self.assertTrue(
            any("omitted by the default hidden/machinery" in note for note in first["notes"])
        )

    def test_deterministic_json_and_no_project_mutation(self):
        repo, inference = self._two_commit_repo()
        before = snapshot(repo)
        first = build_observations(
            repo, inference, title="Demo Project", generated_at=GENERATED_AT
        )
        second = build_observations(
            repo, inference, title="Demo Project", generated_at=GENERATED_AT
        )
        after = snapshot(repo)
        self.assertEqual(
            json.dumps(first, ensure_ascii=False, sort_keys=True),
            json.dumps(second, ensure_ascii=False, sort_keys=True),
        )
        self.assertEqual(before, after)
        self.assertEqual(
            sorted(path for path in after if not path.startswith(".git/")),
            sorted(path for path in before if not path.startswith(".git/")),
        )

    def test_inventory_lists_every_visible_file_with_hash_and_size(self):
        repo, inference = self._two_commit_repo()
        result = build_observations(
            repo, inference, title="Demo Project", generated_at=GENERATED_AT
        )
        second = result["rounds"][1]
        inventory = {entry["path"]: entry for entry in second["inventory"]}
        self.assertEqual(
            sorted(inventory),
            ["notes.md", "results/metrics.csv", "src/analysis.py"],
        )
        for path, entry in inventory.items():
            self.assertEqual(entry["change"], "modified")
            self.assertEqual(entry["category"], observations_module.classify_material(path))
            self.assertEqual(entry["size_bytes"], (repo / path).stat().st_size)
            self.assertEqual(
                entry["sha256"],
                hashlib.sha256((repo / path).read_bytes()).hexdigest(),
            )
        self.assertEqual(
            inventory["results/metrics.csv"]["table"],
            {"format": "csv", "rows": 2, "columns": 2},
        )
        self.assertIsNone(inventory["notes.md"]["table"])
        self.assertEqual(inventory["notes.md"]["category"], "research_record")

    def test_validation_errors(self):
        repo, inference = self._two_commit_repo()
        with self.assertRaises(ObservationError):
            build_observations(self.root / "missing", inference)
        with self.assertRaises(ObservationError):
            build_observations(repo, "not-a-mapping")
        with self.assertRaises(ObservationError):
            build_observations(repo, {"method": "git-history", "rounds": "nope"})
        with self.assertRaises(ObservationError):
            build_observations(repo, {"method": "git-history", "rounds": [{}]})
        with self.assertRaises(ObservationError):
            build_observations(repo, {"method": "x", "rounds": [{"id": "01"}, {"id": "01"}]})
        with self.assertRaises(ObservationError):
            build_observations(repo, inference, title=123)
        with self.assertRaises(ObservationError):
            build_observations(repo, inference, generated_at="not-a-timestamp")

    def test_observe_project_is_a_convenience_wrapper(self):
        repo, _ = self._two_commit_repo()
        inference = infer_rounds(repo)
        expected = build_observations(
            repo, inference, title="Wrapped", generated_at=GENERATED_AT
        )
        actual = observe_project(
            repo, title="Wrapped", generated_at=GENERATED_AT
        )
        self.assertEqual(
            json.dumps(actual, ensure_ascii=False, sort_keys=True),
            json.dumps(expected, ensure_ascii=False, sort_keys=True),
        )

    def test_empty_round_list_is_handled(self):
        result = build_observations(
            self._repo,
            {"method": "declared", "confidence": "high", "rounds": []},
            generated_at=GENERATED_AT,
        )
        self.assertEqual(result["rounds"], [])
        self.assertEqual(result["summary"]["round_count"], 0)
        self.assertEqual(result["summary"]["inventory_only_round_ids"], [])
        self.assertEqual(result["summary"]["file_change_counts"]["total"], 0)


@unittest.skipUnless(HAS_GIT, "git is not available")
class TableObservationTests(unittest.TestCase):
    """CSV/TSV comparison, structure, caps and unsupported formats."""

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
            title="Tables",
            generated_at=GENERATED_AT,
            **kwargs,
        )

    def test_csv_numeric_directions_means_medians_and_deltas(self):
        write(
            self.repo / "results" / "metrics.csv",
            "label,up,down,mixed,stable,note\n"
            "a,1,10,5,2.0,first\n"
            "b,2,20,6,3.0,second\n",
        )
        commit_all(self.repo, "round 01: baseline metrics")
        write(
            self.repo / "results" / "metrics.csv",
            "label,up,down,mixed,stable,note\n"
            "a,2,9,7,2.0,first!\n"
            "b,3,18,5,3.0,second\n",
        )
        commit_all(self.repo, "round 02: update metrics")
        result = self._observe()
        first, second = result["rounds"]

        added_table = first["tables"][0]
        self.assertEqual(added_table["change"], "added")
        self.assertIsNone(added_table["rows_before"])
        self.assertEqual(added_table["rows_after"], 2)
        self.assertIsNone(added_table["columns_before"])
        self.assertEqual(added_table["columns_after"], 6)
        self.assertEqual(added_table["changed_rows"], 0)
        self.assertIsNone(added_table["changed_rows_ratio"])
        self.assertEqual(added_table["rows_added"], 2)
        self.assertEqual(added_table["rows_removed"], 0)
        self.assertEqual(added_table["changed_fields"], [])
        self.assertTrue(all(not field["changed"] for field in added_table["fields"]))
        self.assertIn("Table was added", added_table["note"])
        self.assertEqual(added_table["matching"]["mode"], "not_applicable")
        self.assertEqual(added_table["matching"]["status"], "not_applicable")
        self.assertFalse(added_table["matching"]["reliable"])
        self.assertEqual(added_table["matching"]["key_columns"], [])
        self.assertIsNone(added_table["matching"]["order_changed"])
        self.assertIn("Not applicable", added_table["matching"]["note"])

        table = second["tables"][0]
        self.assertEqual(table["path"], "results/metrics.csv")
        self.assertEqual(table["change"], "modified")
        self.assertEqual(table["format"], "csv")
        self.assertEqual(
            (table["rows_before"], table["rows_after"]), (2, 2)
        )
        self.assertEqual(
            (table["columns_before"], table["columns_after"]), (6, 6)
        )
        self.assertEqual(table["changed_rows"], 2)
        self.assertAlmostEqual(table["changed_rows_ratio"], 1.0)
        self.assertEqual(table["rows_added"], 0)
        self.assertEqual(table["rows_removed"], 0)
        self.assertEqual(table["changed_fields"], ["up", "down", "mixed", "note"])
        self.assertEqual(table["note"], "")
        matching = table["matching"]
        self.assertEqual(matching["mode"], "inferred_key")
        self.assertEqual(matching["status"], "matched")
        self.assertEqual(matching["key_columns"], ["label"])
        self.assertEqual(matching["key_source"], "inferred")
        self.assertTrue(matching["reliable"])
        self.assertFalse(matching["order_changed"])
        self.assertEqual(matching["rows_matched"], 2)
        self.assertEqual(matching["rows_unmatched_before"], 0)
        self.assertEqual(matching["rows_unmatched_after"], 0)
        self.assertIsNone(matching["positional_diff_rows"])
        self.assertEqual(matching["positional_changed_fields"], [])
        self.assertEqual(
            matching["note"],
            "Rows matched by inferred key ['label']; 2 matched row(s) changed.",
        )
        fields = {field["name"]: field for field in table["fields"]}
        self.assertEqual(
            [field["name"] for field in table["fields"]],
            ["label", "up", "down", "mixed", "stable", "note"],
        )

        up = fields["up"]
        self.assertTrue(up["changed"])
        self.assertTrue(up["numeric_changed"])
        self.assertEqual(up["direction"], "increased")
        self.assertEqual((up["values_increased"], up["values_decreased"]), (2, 0))
        self.assertAlmostEqual(up["mean_before"], 1.5)
        self.assertAlmostEqual(up["mean_after"], 2.5)
        self.assertAlmostEqual(up["median_before"], 1.5)
        self.assertAlmostEqual(up["median_after"], 2.5)
        self.assertAlmostEqual(up["min_delta"], 1.0)
        self.assertAlmostEqual(up["max_delta"], 1.0)

        down = fields["down"]
        self.assertEqual(down["direction"], "decreased")
        self.assertEqual((down["values_increased"], down["values_decreased"]), (0, 2))
        self.assertAlmostEqual(down["mean_before"], 15.0)
        self.assertAlmostEqual(down["mean_after"], 13.5)
        self.assertAlmostEqual(down["min_delta"], -2.0)
        self.assertAlmostEqual(down["max_delta"], -1.0)

        mixed = fields["mixed"]
        self.assertEqual(mixed["direction"], "mixed")
        self.assertEqual((mixed["values_increased"], mixed["values_decreased"]), (1, 1))
        self.assertAlmostEqual(mixed["mean_before"], 5.5)
        self.assertAlmostEqual(mixed["mean_after"], 6.0)
        self.assertAlmostEqual(mixed["min_delta"], -1.0)
        self.assertAlmostEqual(mixed["max_delta"], 2.0)

        stable = fields["stable"]
        self.assertFalse(stable["changed"])
        self.assertFalse(stable["numeric_changed"])
        self.assertEqual(stable["direction"], "unchanged")
        self.assertEqual((stable["values_increased"], stable["values_decreased"]), (0, 0))
        self.assertAlmostEqual(stable["mean_before"], 2.5)
        self.assertAlmostEqual(stable["mean_after"], 2.5)
        self.assertIsNone(stable["min_delta"])
        self.assertIsNone(stable["max_delta"])

        note = fields["note"]
        self.assertTrue(note["changed"])
        self.assertFalse(note["numeric_changed"])
        self.assertEqual(note["direction"], "unchanged")
        self.assertEqual((note["values_increased"], note["values_decreased"]), (0, 0))
        self.assertIsNone(note["mean_before"])
        self.assertIsNone(note["mean_after"])
        self.assertIsNone(note["min_delta"])
        self.assertIsNone(note["max_delta"])

        label = fields["label"]
        self.assertFalse(label["changed"])
        self.assertFalse(label["numeric_changed"])

        self.assertEqual(second["code"], {"changed_files": 0, "added_lines": 0, "removed_lines": 0})
        # A single-file round that repeats the previous changed-file set.
        self.assertEqual(second["repetition"]["signals"], ["repeated_changed_file_set"])
        self.assertTrue(second["repetition"]["candidate"])
        self.assertIn("not a verdict of stagnation", second["repetition"]["note"])
        self.assertFalse(first["repetition"]["candidate"])
        self.assertEqual(first["repetition"]["signals"], [])

        summary = result["summary"]
        self.assertEqual(summary["round_count"], 2)
        self.assertEqual(
            summary["file_change_counts"],
            {"added": 1, "modified": 1, "removed": 0, "renamed": 0, "total": 2},
        )
        self.assertEqual(summary["rounds_with_research_changes"], [])
        self.assertEqual(summary["rounds_with_code_changes"], [])
        self.assertEqual(summary["rounds_with_table_changes"], ["01", "02"])
        self.assertEqual(summary["rounds_with_numeric_changes"], ["02"])
        self.assertEqual(summary["rounds_with_row_order_changes"], [])
        self.assertEqual(summary["rounds_with_unmatched_tables"], [])
        self.assertEqual(
            summary["numeric_change_totals"], {"tables": 1, "rows": 2, "fields": 3}
        )
        self.assertEqual(
            summary["table_change_totals"],
            {"changed_rows": 2, "rows_added": 2, "rows_removed": 0},
        )
        self.assertEqual(
            summary["row_matching_totals"],
            {
                "declared_key": 0,
                "inferred_key": 1,
                "content_multiset": 0,
                "unmatched": 0,
                "not_applicable": 1,
            },
        )
        self.assertEqual(summary["exact_duplicate_count"], 0)

    def test_tsv_and_text_only_reformatting(self):
        write(self.repo / "data" / "metrics.tsv", "id\tvalue\nr1\t1.0\nr2\t2.0\n")
        commit_all(self.repo, "round 01: add tsv")
        write(self.repo / "data" / "metrics.tsv", "id\tvalue\nr1\t1.00\nr2\t2.50\n")
        commit_all(self.repo, "round 02: update tsv")
        result = self._observe()
        table = result["rounds"][1]["tables"][0]
        self.assertEqual(table["format"], "tsv")
        self.assertEqual(table["changed_rows"], 2)
        self.assertAlmostEqual(table["changed_rows_ratio"], 1.0)
        self.assertEqual(table["changed_fields"], ["value"])
        fields = {field["name"]: field for field in table["fields"]}
        value = fields["value"]
        self.assertTrue(value["changed"])
        self.assertTrue(value["numeric_changed"])
        self.assertEqual(value["direction"], "increased")
        self.assertEqual((value["values_increased"], value["values_decreased"]), (1, 0))
        self.assertAlmostEqual(value["mean_before"], 1.5)
        self.assertAlmostEqual(value["mean_after"], 1.75)
        self.assertAlmostEqual(value["median_before"], 1.5)
        self.assertAlmostEqual(value["median_after"], 1.75)
        self.assertAlmostEqual(value["min_delta"], 0.5)
        self.assertAlmostEqual(value["max_delta"], 0.5)
        ident = fields["id"]
        self.assertFalse(ident["changed"])
        self.assertEqual(ident["direction"], "unchanged")
        self.assertIsNone(ident["mean_before"])
        matching = table["matching"]
        self.assertEqual(matching["mode"], "inferred_key")
        self.assertEqual(matching["key_columns"], ["id"])
        self.assertEqual(matching["key_source"], "inferred")
        self.assertTrue(matching["reliable"])
        self.assertFalse(matching["order_changed"])
        self.assertEqual(matching["rows_matched"], 2)
        self.assertEqual(
            matching["note"],
            "Rows matched by inferred key ['id']; 2 matched row(s) changed.",
        )

    def test_rows_added_then_removed_without_key_are_unmatched_multiset_diffs(self):
        """No reliable key: row additions/removals come from the exact multiset.

        Round 02 appends a row and round 03 removes it again.  Neither table has
        an identifier column, so positional alignment is informational only and
        ``changed_rows`` stays null (v0.0.12 intentional matching change).
        """
        write(self.repo / "results" / "rows.csv", "x,y\n1,2\n3,4\n")
        commit_all(self.repo, "round 01: two rows")
        write(self.repo / "results" / "rows.csv", "x,y\n1,2\n3,4\n5,6\n")
        commit_all(self.repo, "round 02: append row")
        write(self.repo / "results" / "rows.csv", "x,y\n1,2\n3,4\n")
        commit_all(self.repo, "round 03: drop appended row")
        result = self._observe()
        added = result["rounds"][1]["tables"][0]
        self.assertEqual((added["rows_before"], added["rows_after"]), (2, 3))
        self.assertIsNone(added["changed_rows"])
        self.assertIsNone(added["changed_rows_ratio"])
        self.assertEqual(added["rows_added"], 1)
        self.assertEqual(added["rows_removed"], 0)
        self.assertEqual(added["changed_fields"], [])
        self.assertEqual(added["fields"], [])
        self.assertIn("Row counts differ", added["note"])
        self.assertIn("No reliable row key", added["note"])
        self.assertIn("positional differences are informational only", added["note"])
        matching = added["matching"]
        self.assertEqual(matching["mode"], "unmatched")
        self.assertEqual(matching["status"], "unmatched")
        self.assertFalse(matching["reliable"])
        self.assertEqual(matching["key_columns"], [])
        self.assertIsNone(matching["key_source"])
        self.assertIsNone(matching["order_changed"])
        self.assertIsNone(matching["rows_matched"])
        self.assertEqual(matching["rows_unmatched_before"], 0)
        self.assertEqual(matching["rows_unmatched_after"], 1)
        # Position-only warning data: the common prefix happens to be identical.
        self.assertEqual(matching["positional_diff_rows"], 0)
        self.assertEqual(matching["positional_changed_fields"], [])
        self.assertIn("row multiset differs", matching["note"])

        removed = result["rounds"][2]["tables"][0]
        self.assertEqual((removed["rows_before"], removed["rows_after"]), (3, 2))
        self.assertIsNone(removed["changed_rows"])
        self.assertIsNone(removed["changed_rows_ratio"])
        self.assertEqual(removed["rows_added"], 0)
        self.assertEqual(removed["rows_removed"], 1)
        self.assertEqual(removed["fields"], [])
        self.assertEqual(removed["matching"]["mode"], "unmatched")
        self.assertEqual(removed["matching"]["status"], "unmatched")
        self.assertEqual(removed["matching"]["rows_unmatched_before"], 1)
        self.assertEqual(removed["matching"]["rows_unmatched_after"], 0)
        # Round 03 restores round 01's exact bytes: an honest exact duplicate.
        repetition = result["rounds"][2]["repetition"]
        self.assertEqual(repetition["exact_duplicate_files"], ["results/rows.csv"])
        self.assertEqual(
            repetition["signals"],
            ["exact_duplicate_content", "repeated_changed_file_set"],
        )
        self.assertEqual(result["summary"]["exact_duplicate_count"], 1)
        self.assertEqual(result["summary"]["exact_duplicate_round_ids"], ["03"])
        self.assertEqual(
            result["summary"]["numeric_change_totals"],
            {"tables": 0, "rows": 0, "fields": 0},
        )
        self.assertEqual(
            result["summary"]["table_change_totals"],
            {"changed_rows": 0, "rows_added": 3, "rows_removed": 1},
        )
        summary = result["summary"]
        self.assertEqual(summary["rounds_with_row_order_changes"], [])
        self.assertEqual(summary["rounds_with_unmatched_tables"], ["02", "03"])
        self.assertEqual(
            summary["row_matching_totals"],
            {
                "declared_key": 0,
                "inferred_key": 0,
                "content_multiset": 0,
                "unmatched": 2,
                "not_applicable": 1,
            },
        )

    def test_added_and_removed_tables(self):
        write(self.repo / "notes.md", "# Notes\n")
        commit_all(self.repo, "round 01: notes")
        write(self.repo / "results" / "added.csv", "a,b\n1,2\n3,4\n")
        commit_all(self.repo, "round 02: add table")
        (self.repo / "results" / "added.csv").unlink()
        commit_all(self.repo, "round 03: remove table")
        result = self._observe()
        added = result["rounds"][1]["tables"][0]
        self.assertEqual(added["change"], "added")
        self.assertIsNone(added["rows_before"])
        self.assertEqual(added["rows_after"], 2)
        self.assertEqual(added["columns_after"], 2)
        self.assertEqual(added["changed_rows"], 0)
        self.assertIsNone(added["changed_rows_ratio"])
        self.assertEqual(added["rows_added"], 2)
        self.assertEqual(added["rows_removed"], 0)
        self.assertEqual(added["changed_fields"], [])
        fields = {field["name"]: field for field in added["fields"]}
        self.assertEqual(set(fields), {"a", "b"})
        self.assertFalse(fields["a"]["numeric_changed"])
        self.assertEqual(fields["a"]["direction"], "unchanged")
        self.assertIsNone(fields["a"]["mean_before"])
        self.assertAlmostEqual(fields["a"]["mean_after"], 2.0)
        self.assertIn("Table was added", added["note"])
        self.assertEqual(result["rounds"][1]["files"]["added"], ["results/added.csv"])

        removed = result["rounds"][2]["tables"][0]
        self.assertEqual(removed["change"], "removed")
        self.assertEqual(removed["rows_before"], 2)
        self.assertIsNone(removed["rows_after"])
        self.assertEqual(removed["columns_before"], 2)
        self.assertEqual(removed["changed_rows"], 0)
        self.assertIsNone(removed["changed_rows_ratio"])
        self.assertEqual(removed["rows_added"], 0)
        self.assertEqual(removed["rows_removed"], 2)
        fields = {field["name"]: field for field in removed["fields"]}
        self.assertAlmostEqual(fields["a"]["mean_before"], 2.0)
        self.assertIsNone(fields["a"]["mean_after"])
        self.assertIn("Table was removed", removed["note"])
        self.assertEqual(result["rounds"][2]["files"]["removed"], ["results/added.csv"])
        for entry in (added, removed):
            self.assertEqual(entry["matching"]["mode"], "not_applicable")
            self.assertEqual(entry["matching"]["status"], "not_applicable")
            self.assertFalse(entry["matching"]["reliable"])
            self.assertIsNone(entry["matching"]["order_changed"])
            self.assertIsNone(entry["matching"]["rows_matched"])
            self.assertIn("Not applicable", entry["matching"]["note"])

        summary = result["summary"]
        self.assertEqual(summary["rounds_with_table_changes"], ["02", "03"])
        self.assertEqual(summary["rounds_with_numeric_changes"], [])
        self.assertEqual(summary["rounds_with_row_order_changes"], [])
        self.assertEqual(summary["rounds_with_unmatched_tables"], [])
        self.assertEqual(
            summary["row_matching_totals"],
            {
                "declared_key": 0,
                "inferred_key": 0,
                "content_multiset": 0,
                "unmatched": 0,
                "not_applicable": 2,
            },
        )
        self.assertEqual(
            summary["table_change_totals"],
            {"changed_rows": 0, "rows_added": 2, "rows_removed": 2},
        )

    def test_header_change_and_row_width_mismatch_are_structural(self):
        write(self.repo / "results" / "shape.csv", "a,b\n1,2\n")
        commit_all(self.repo, "round 01: base")
        write(self.repo / "results" / "shape.csv", "a,c\n1,2\n")
        commit_all(self.repo, "round 02: rename column")
        write(self.repo / "results" / "shape.csv", "a,c\n1,2,3\n")
        commit_all(self.repo, "round 03: ragged row")
        result = self._observe()

        header_change = result["rounds"][1]["tables"][0]
        self.assertEqual(header_change["change"], "modified")
        self.assertEqual(
            (header_change["rows_before"], header_change["rows_after"]), (1, 1)
        )
        self.assertEqual(
            (header_change["columns_before"], header_change["columns_after"]), (2, 2)
        )
        self.assertIsNone(header_change["changed_rows"])
        self.assertIsNone(header_change["changed_rows_ratio"])
        self.assertEqual(header_change["fields"], [])
        self.assertEqual(header_change["changed_fields"], [])
        self.assertIsNone(header_change["rows_added"])
        self.assertIsNone(header_change["rows_removed"])
        self.assertIn("Column header changed", header_change["note"])
        self.assertIn("['a', 'b']", header_change["note"])
        self.assertIn("['a', 'c']", header_change["note"])
        self.assertEqual(header_change["matching"]["mode"], "not_applicable")
        self.assertEqual(header_change["matching"]["status"], "not_applicable")
        self.assertIn("column header changed", header_change["matching"]["note"])
        self.assertTrue(
            any(
                "Round 02: table 'results/shape.csv' had a column-header change" in item
                for item in result["limitations"]
            )
        )

        ragged = result["rounds"][2]["tables"][0]
        self.assertEqual(
            (ragged["rows_before"], ragged["rows_after"]), (1, 1)
        )
        self.assertEqual(
            (ragged["columns_before"], ragged["columns_after"]), (2, 2)
        )
        self.assertIsNone(ragged["changed_rows"])
        self.assertEqual(ragged["fields"], [])
        self.assertIn("different number of cells", ragged["note"])
        self.assertEqual(ragged["matching"]["mode"], "not_applicable")
        self.assertEqual(ragged["matching"]["status"], "not_applicable")
        self.assertIn("width", ragged["matching"]["note"])
        self.assertTrue(
            any(
                "Round 03: table 'results/shape.csv' had rows whose width differs" in item
                for item in result["limitations"]
            )
        )
        self.assertEqual(result["summary"]["rounds_with_numeric_changes"], [])
        self.assertEqual(
            result["summary"]["numeric_change_totals"],
            {"tables": 0, "rows": 0, "fields": 0},
        )
        self.assertEqual(
            result["summary"]["rounds_with_unmatched_tables"], []
        )

    def test_unsupported_format_is_noted_not_parsed(self):
        write_bytes(self.repo / "results" / "book.parquet", b"not a real parquet\x00\x01")
        commit_all(self.repo, "round 01: add workbook")
        write_bytes(self.repo / "results" / "book.parquet", b"still not a real parquet\x00\x02")
        commit_all(self.repo, "round 02: update workbook")
        result = self._observe()
        for round_item in result["rounds"]:
            table = round_item["tables"][0]
            self.assertEqual(table["format"], "parquet")
            self.assertEqual(table["change"], "added" if round_item["id"] == "01" else "modified")
            self.assertIsNone(table["rows_before"])
            self.assertIsNone(table["rows_after"])
            self.assertIsNone(table["columns_before"])
            self.assertIsNone(table["columns_after"])
            self.assertIsNone(table["changed_rows"])
            self.assertIsNone(table["changed_rows_ratio"])
            self.assertIsNone(table["rows_added"])
            self.assertIsNone(table["rows_removed"])
            self.assertEqual(table["fields"], [])
            self.assertEqual(table["changed_fields"], [])
            self.assertIn("format 'parquet' is not parsed", table["note"])
            self.assertIn("Row-by-row comparison was not performed", table["note"])
            self.assertEqual(table["matching"]["mode"], "not_applicable")
            self.assertEqual(table["matching"]["status"], "not_applicable")
            self.assertFalse(table["matching"]["reliable"])
            self.assertIsNone(table["matching"]["order_changed"])
            self.assertIn("Not applicable", table["matching"]["note"])
            self.assertEqual(
                round_item["inventory"][0]["table"],
                {"format": "parquet", "rows": None, "columns": None},
            )
        self.assertTrue(
            any("format 'parquet'" in item and "was not compared" in item for item in result["limitations"])
        )
        self.assertEqual(result["summary"]["rounds_with_table_changes"], ["01", "02"])
        self.assertEqual(result["summary"]["rounds_with_numeric_changes"], [])

    def test_large_blob_cap_is_recorded(self):
        write(
            self.repo / "results" / "big.csv",
            "a,b\n" + "".join(f"{index},{index * 2}\n" for index in range(1, 60)),
        )
        commit_all(self.repo, "round 01: add big table")
        write(
            self.repo / "results" / "big.csv",
            "a,b\n" + "".join(f"{index},{index * 2 + 1}\n" for index in range(1, 60)),
        )
        commit_all(self.repo, "round 02: update big table")
        with mock.patch.object(observations_module, "MAX_TABLE_BLOB_BYTES", 256):
            result = self._observe()
        table = result["rounds"][1]["tables"][0]
        self.assertEqual(table["format"], "csv")
        self.assertIsNone(table["rows_before"])
        self.assertIsNone(table["rows_after"])
        self.assertIsNone(table["changed_rows"])
        self.assertEqual(table["changed_fields"], [])
        self.assertEqual(table["fields"], [])
        self.assertIn("256-byte table cap", table["note"])
        self.assertIn("not parsed", table["note"])
        self.assertEqual(table["matching"]["mode"], "not_applicable")
        self.assertEqual(table["matching"]["status"], "not_applicable")
        self.assertTrue(
            any(
                "table 'results/big.csv' was not compared" in item
                and "256-byte table cap" in item
                for item in result["limitations"]
            )
        )
        self.assertEqual(result["summary"]["rounds_with_numeric_changes"], [])
        # The inventory still hashes the file even though the table was not parsed.
        self.assertIsNotNone(result["rounds"][1]["inventory"][0]["sha256"])
        self.assertEqual(
            result["rounds"][1]["inventory"][0]["table"],
            {"format": "csv", "rows": None, "columns": None},
        )

    def test_row_count_cap_is_recorded(self):
        write(self.repo / "results" / "rows.csv", "a\n1\n2\n3\n")
        commit_all(self.repo, "round 01: three rows")
        write(self.repo / "results" / "rows.csv", "a\n1\n2\n4\n")
        commit_all(self.repo, "round 02: change one row")
        with mock.patch.object(observations_module, "MAX_TABLE_ROWS", 2):
            result = self._observe()
        table = result["rounds"][1]["tables"][0]
        self.assertIsNone(table["changed_rows"])
        self.assertIn("2-row cap", table["note"])
        self.assertEqual(table["matching"]["mode"], "not_applicable")
        self.assertEqual(table["matching"]["status"], "not_applicable")
        self.assertTrue(
            any("2-row cap" in item for item in result["limitations"])
        )

    def test_table_count_cap_per_round_is_recorded(self):
        write(self.repo / "notes.md", "# Notes\n")
        commit_all(self.repo, "round 01: notes")
        write(self.repo / "results" / "a.csv", "x\n1\n")
        write(self.repo / "results" / "b.csv", "y\n2\n")
        commit_all(self.repo, "round 02: two tables")
        with mock.patch.object(observations_module, "MAX_TABLES_PER_ROUND", 1):
            result = self._observe()
        round_item = result["rounds"][1]
        self.assertEqual([table["path"] for table in round_item["tables"]], ["results/a.csv"])
        self.assertEqual(
            round_item["files"]["added"], ["results/a.csv", "results/b.csv"]
        )
        self.assertEqual(round_item["categories"]["result_table"]["count"], 2)
        self.assertTrue(any("per-round table cap is 1" in note for note in round_item["notes"]))
        self.assertTrue(
            any(
                "beyond the first 1 (sorted by path) were not compared" in item
                for item in result["limitations"]
            )
        )
        self.assertEqual(result["summary"]["rounds_with_table_changes"], ["02"])


@unittest.skipUnless(HAS_GIT, "git is not available")
class RepetitionAndCodeTests(unittest.TestCase):
    """Repetition signals, code statistics, root commits and renames."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.repo = init_repo(self.root / "repo")

    def _observe(self) -> dict:
        inference = infer_rounds(self.repo)
        return build_observations(
            self.repo, inference, title="Repetition", generated_at=GENERATED_AT
        )

    def test_no_file_change_docs_only_and_no_research_artifacts(self):
        write(self.repo / "src" / "core.py", "VALUE = 1\n")
        commit_all(self.repo, "round 01: add core module")
        write(self.repo / "README.md", "# Demo\n\nFirst version.\n")
        commit_all(self.repo, "round 02: document")
        write(self.repo / "README.md", "# Demo\n\nSecond version.\n")
        commit_all(self.repo, "round 03: expand docs")
        write(self.repo / "secrets.json", '{"token": "not-a-real-token"}\n')
        commit_all(self.repo, "round 04: local config")
        result = self._observe()
        first, second, third, fourth = result["rounds"]

        self.assertEqual(first["repetition"]["signals"], ["no_research_artifacts"])
        self.assertTrue(first["repetition"]["candidate"])
        self.assertEqual(second["repetition"]["signals"], ["docs_metadata_only"])
        self.assertEqual(
            third["repetition"]["signals"],
            ["docs_metadata_only", "repeated_changed_file_set"],
        )
        self.assertEqual(fourth["repetition"]["signals"], ["no_file_change"])
        self.assertTrue(fourth["repetition"]["candidate"])
        self.assertEqual(fourth["files"], {"added": [], "modified": [], "removed": [], "renamed": []})
        self.assertEqual(fourth["tables"], [])
        self.assertEqual(fourth["inventory"], [])
        self.assertEqual(fourth["categories"], {})
        self.assertTrue(any("1 changed path(s) were omitted" in note for note in fourth["notes"]))
        for round_item in result["rounds"]:
            self.assertIn("Mechanical repetition candidate only", round_item["repetition"]["note"])
        # The sensitive filename never appears in the observation.
        self.assertNotIn("secrets.json", json.dumps(result))
        self.assertEqual(
            result["summary"]["repetition_candidate_ids"], ["01", "02", "03", "04"]
        )
        self.assertEqual(result["summary"]["exact_duplicate_count"], 0)
        self.assertEqual(result["summary"]["rounds_with_research_changes"], ["02", "03"])
        self.assertEqual(result["summary"]["rounds_with_code_changes"], ["01"])

    def test_exact_duplicate_content_and_repeated_changed_file_set(self):
        write(self.repo / "data.csv", "x,y\n1,2\n")
        write(self.repo / "src" / "a.py", "A = 1\n")
        write(self.repo / "src" / "b.py", "B = 1\n")
        write(self.repo / "notes.md", "# Notes\n")
        commit_all(self.repo, "round 01: baseline")
        write(self.repo / "data.csv", "x,y\n1,3\n")
        write(self.repo / "src" / "a.py", "A = 2\n")
        write(self.repo / "src" / "b.py", "B = 2\n")
        commit_all(self.repo, "round 02: revise")
        write(self.repo / "data.csv", "x,y\n1,2\n")
        write(self.repo / "src" / "a.py", "A = 3\n")
        write(self.repo / "src" / "b.py", "B = 3\n")
        commit_all(self.repo, "round 03: revise again")
        result = self._observe()
        first, second, third = result["rounds"]

        self.assertFalse(first["repetition"]["candidate"])
        self.assertEqual(first["repetition"]["signals"], [])
        self.assertEqual(first["repetition"]["note"], observations_module._NO_SIGNAL_NOTE)
        self.assertFalse(second["repetition"]["candidate"])
        self.assertEqual(second["repetition"]["signals"], [])

        repetition = third["repetition"]
        self.assertTrue(repetition["candidate"])
        self.assertEqual(
            repetition["signals"],
            ["exact_duplicate_content", "repeated_changed_file_set"],
        )
        self.assertEqual(repetition["exact_duplicate_files"], ["data.csv"])
        self.assertTrue(
            any("first seen in round 01" in note for note in third["notes"])
        )
        self.assertTrue(
            any("identical to round(s) 02" in note for note in third["notes"])
        )

        table = third["tables"][0]
        self.assertEqual(table["path"], "data.csv")
        # ``x,y`` is a single row with no identifier/composite key.  A changed
        # value therefore changes the whole-row multiset: unmatched, not a
        # numeric change (v0.0.12 intentional matching change).
        self.assertIsNone(table["changed_rows"])
        self.assertEqual(table["fields"], [])
        self.assertEqual(table["changed_fields"], [])
        self.assertEqual(table["rows_added"], 1)
        self.assertEqual(table["rows_removed"], 1)
        self.assertEqual(table["matching"]["mode"], "unmatched")
        self.assertEqual(table["matching"]["status"], "unmatched")
        self.assertFalse(table["matching"]["reliable"])
        self.assertEqual(table["matching"]["rows_unmatched_before"], 1)
        self.assertEqual(table["matching"]["rows_unmatched_after"], 1)
        # The position-only comparison is retained as warning data only.
        self.assertEqual(table["matching"]["positional_diff_rows"], 1)
        self.assertEqual(table["matching"]["positional_changed_fields"], ["y"])
        self.assertIn("No reliable row key", table["note"])

        second_table = second["tables"][0]
        self.assertIsNone(second_table["changed_rows"])
        self.assertEqual(second_table["matching"]["mode"], "unmatched")
        self.assertEqual(second_table["matching"]["positional_diff_rows"], 1)
        self.assertEqual(second_table["matching"]["positional_changed_fields"], ["y"])

        summary = result["summary"]
        self.assertEqual(summary["repetition_candidate_ids"], ["03"])
        self.assertEqual(summary["exact_duplicate_count"], 1)
        self.assertEqual(summary["exact_duplicate_round_ids"], ["03"])
        self.assertEqual(
            summary["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0}
        )
        self.assertEqual(summary["rounds_with_numeric_changes"], [])
        self.assertEqual(summary["rounds_with_unmatched_tables"], ["02", "03"])
        self.assertEqual(summary["rounds_with_row_order_changes"], [])
        self.assertEqual(
            summary["row_matching_totals"],
            {
                "declared_key": 0,
                "inferred_key": 0,
                "content_multiset": 0,
                "unmatched": 2,
                "not_applicable": 1,
            },
        )

    def test_root_commit_code_numstat(self):
        write(self.repo / "README.md", "# Demo\n\nA demonstration.\n")
        write(self.repo / "notes.md", "First note.\n")
        write(self.repo / "src" / "run.py", "def main():\n    return 0\n")
        write(self.repo / "config.yaml", "alpha: 1\nbeta: 2\n")
        commit = commit_all(self.repo, "round 01: initial project")
        inference = infer_rounds(self.repo, accept_inferred=True)
        result = build_observations(
            self.repo, inference, title="Root", generated_at=GENERATED_AT
        )
        round_item = result["rounds"][0]
        self.assertEqual(round_item["id"], "01")
        self.assertIsNone(round_item["parent"])
        self.assertEqual(round_item["source"]["ref"], commit)
        self.assertEqual(
            round_item["files"]["added"],
            ["README.md", "config.yaml", "notes.md", "src/run.py"],
        )
        self.assertEqual(round_item["files"]["modified"], [])
        self.assertEqual(
            round_item["code"],
            {"changed_files": 2, "added_lines": 4, "removed_lines": 0},
        )
        self.assertEqual(sorted(round_item["categories"]), ["code", "config", "research_record"])
        self.assertEqual(round_item["categories"]["research_record"]["count"], 2)
        self.assertTrue(any("Root commit" in note for note in round_item["notes"]))
        self.assertEqual(round_item["tables"], [])
        for entry in round_item["inventory"]:
            self.assertEqual(entry["change"], "added")
            self.assertEqual(entry["category"], observations_module.classify_material(entry["path"]))
        self.assertEqual(
            result["summary"]["rounds_with_code_changes"], ["01"]
        )
        self.assertEqual(
            result["summary"]["rounds_with_research_changes"], ["01"]
        )
        self.assertEqual(result["summary"]["file_change_counts"]["added"], 4)

    def test_renamed_code_and_table(self):
        write(self.repo / "src" / "old.py", "VALUE = 1\n")
        write(
            self.repo / "results" / "table.csv",
            "x,y\n" + "".join(f"{index},{index * 2}\n" for index in range(1, 12)),
        )
        commit_all(self.repo, "round 01: baseline files")
        git(self.repo, "mv", "src/old.py", "src/new.py")
        git(self.repo, "mv", "results/table.csv", "results/renamed.csv")
        write(
            self.repo / "results" / "renamed.csv",
            "x,y\n"
            + "".join(f"{index},{index * 2}\n" for index in range(1, 12))
            + "12,24\n",
        )
        commit_all(self.repo, "round 02: rename files")
        result = self._observe()
        second = result["rounds"][1]
        self.assertEqual(
            second["files"],
            {
                "added": [],
                "modified": [],
                "removed": [],
                "renamed": [
                    {"from": "results/table.csv", "to": "results/renamed.csv"},
                    {"from": "src/old.py", "to": "src/new.py"},
                ],
            },
        )
        self.assertEqual(
            second["categories"],
            {
                "code": {"count": 1, "paths": ["src/new.py"]},
                "result_table": {"count": 1, "paths": ["results/renamed.csv"]},
            },
        )
        self.assertEqual(
            second["code"],
            {"changed_files": 1, "added_lines": 0, "removed_lines": 0},
        )
        table = second["tables"][0]
        self.assertEqual(table["path"], "results/renamed.csv")
        self.assertEqual(table["change"], "renamed")
        self.assertEqual((table["rows_before"], table["rows_after"]), (11, 12))
        # ``x,y`` has no identifier or low-cardinality design columns, so the
        # extra row is an exact-row multiset addition and the table is
        # unmatched rather than positionally compared (v0.0.12 intentional
        # matching change).
        self.assertIsNone(table["changed_rows"])
        self.assertIsNone(table["changed_rows_ratio"])
        self.assertEqual(table["rows_added"], 1)
        self.assertEqual(table["rows_removed"], 0)
        self.assertEqual(table["fields"], [])
        self.assertEqual(table["changed_fields"], [])
        matching = table["matching"]
        self.assertEqual(matching["mode"], "unmatched")
        self.assertEqual(matching["status"], "unmatched")
        self.assertFalse(matching["reliable"])
        self.assertEqual(matching["key_columns"], [])
        self.assertIsNone(matching["key_source"])
        self.assertIsNone(matching["order_changed"])
        self.assertIsNone(matching["rows_matched"])
        self.assertEqual(matching["rows_unmatched_before"], 0)
        self.assertEqual(matching["rows_unmatched_after"], 1)
        # The 11 common rows have identical positions; the new row is appended.
        self.assertEqual(matching["positional_diff_rows"], 0)
        self.assertEqual(matching["positional_changed_fields"], [])
        self.assertIn(
            "Table was renamed from 'results/table.csv' to 'results/renamed.csv'.",
            table["note"],
        )
        self.assertIn("Row counts differ", table["note"])
        self.assertIn("No reliable row key", table["note"])
        # A pure rename is not an exact duplicate of earlier *changed* content.
        self.assertEqual(second["repetition"]["signals"], [])
        self.assertFalse(second["repetition"]["candidate"])
        self.assertEqual(second["repetition"]["exact_duplicate_files"], [])
        summary = result["summary"]
        self.assertEqual(
            summary["file_change_counts"],
            {"added": 2, "modified": 0, "removed": 0, "renamed": 2, "total": 4},
        )
        self.assertEqual(summary["rounds_with_code_changes"], ["01", "02"])
        self.assertEqual(summary["rounds_with_table_changes"], ["01", "02"])
        self.assertEqual(summary["rounds_with_numeric_changes"], [])
        self.assertEqual(
            summary["table_change_totals"],
            {"changed_rows": 0, "rows_added": 12, "rows_removed": 0},
        )
        self.assertEqual(summary["rounds_with_unmatched_tables"], ["02"])
        self.assertEqual(summary["rounds_with_row_order_changes"], [])
        self.assertEqual(
            summary["row_matching_totals"],
            {
                "declared_key": 0,
                "inferred_key": 0,
                "content_multiset": 0,
                "unmatched": 1,
                "not_applicable": 1,
            },
        )

    def test_hidden_and_sensitive_paths_are_not_revealed(self):
        write(self.repo / "README.md", "# Demo\n")
        write(self.repo / "analysis" / "notes.md", "# Notes\n")
        write(self.repo / "secrets.json", '{"token": "not-a-real-token"}\n')
        commit_all(self.repo, "round 01: notes and local files")
        write(self.repo / ".env", "TOKEN=not-a-real-token\n")
        write(self.repo / "analysis" / "results.csv", "a,b\n1,2\n")
        commit_all(self.repo, "round 02: add results")
        write(self.repo / "secrets.json", '{"token": "still-not-real"}\n')
        commit_all(self.repo, "round 03: rotate local value")
        result = self._observe()
        first, second, third = result["rounds"]
        self.assertEqual(first["files"]["added"], ["README.md", "analysis/notes.md"])
        self.assertTrue(any("1 changed path(s) were omitted" in note for note in first["notes"]))
        self.assertEqual(second["files"]["added"], ["analysis/results.csv"])
        self.assertTrue(any("1 changed path(s) were omitted" in note for note in second["notes"]))
        self.assertEqual(third["files"], {"added": [], "modified": [], "removed": [], "renamed": []})
        self.assertEqual(third["repetition"]["signals"], ["no_file_change"])
        self.assertTrue(any("1 changed path(s) were omitted" in note for note in third["notes"]))
        serialized = json.dumps(result)
        self.assertNotIn("secrets.json", serialized)
        self.assertNotIn(".env", serialized)
        self.assertEqual(result["summary"]["rounds_with_research_changes"], ["01"])
        self.assertEqual(result["summary"]["rounds_with_code_changes"], [])
        self.assertEqual(result["summary"]["rounds_with_table_changes"], ["02"])

    def test_unresolvable_git_ref_falls_back_to_inventory(self):
        write(self.repo / "notes.md", "# First\n")
        commit_all(self.repo, "round 01: first")
        write(self.repo / "results" / "t.csv", "x\n1\n")
        commit_all(self.repo, "round 02: second")
        inference = infer_rounds(self.repo)
        inference["rounds"][1]["source"]["ref"] = "f" * 40
        result = build_observations(
            self.repo, inference, title="Broken", generated_at=GENERATED_AT
        )
        second = result["rounds"][1]
        self.assertEqual(
            second["files"], {"added": [], "modified": [], "removed": [], "renamed": []}
        )
        self.assertEqual(second["tables"], [])
        self.assertEqual(
            second["code"], {"changed_files": 0, "added_lines": None, "removed_lines": None}
        )
        self.assertEqual(
            [entry["path"] for entry in second["inventory"]], ["results/t.csv"]
        )
        self.assertEqual(second["inventory"][0]["change"], "present")
        self.assertEqual(
            second["inventory"][0]["table"], {"format": "csv", "rows": 1, "columns": 1}
        )
        self.assertFalse(second["repetition"]["candidate"])
        self.assertIn("Non-Git fallback", second["repetition"]["note"])
        self.assertTrue(any("could not be observed as a commit diff" in item for item in result["limitations"]))
        self.assertEqual(result["summary"]["inventory_only_round_ids"], ["02"])
        self.assertTrue(
            any("Round(s) 02 were observed from a current-file inventory only" in item for item in result["limitations"])
        )


class NonGitInventoryTests(unittest.TestCase):
    """Current-file inventory fallback and declared/round-path timelines."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_round_path_inventory_fallback_is_honest(self):
        project = self.root / "plain"
        write(project / "round-01" / "notes.md", "# Round 01\n")
        write(project / "round-01" / "results.csv", "a,b\n1,2\n3,4\n")
        write(project / "round-01" / "secrets.json", '{"token": "not-a-real-token"}\n')
        write(project / "round-02" / "analysis.py", "print('round two')\n")
        inference = infer_rounds(project, strategy="round-paths")
        self.assertEqual(inference["method"], "round-paths")
        before = snapshot(project)
        result = build_observations(
            project, inference, title="Plain", generated_at=GENERATED_AT
        )
        after = snapshot(project)
        self.assertEqual(before, after)
        self.assertEqual(result["method"], "round-paths")
        self.assertEqual(result["confidence"], "medium")
        self.assertEqual(result["summary"]["inventory_only_round_ids"], ["01", "02"])
        first, second = result["rounds"]
        self.assertEqual(first["source"]["kind"], "round-path")
        self.assertIsNone(first["parent"])
        self.assertIsNone(first["date"])
        self.assertEqual(
            first["files"], {"added": [], "modified": [], "removed": [], "renamed": []}
        )
        self.assertEqual(first["tables"], [])
        self.assertEqual(
            first["code"], {"changed_files": 0, "added_lines": None, "removed_lines": None}
        )
        self.assertEqual(
            [entry["path"] for entry in first["inventory"]],
            ["round-01/notes.md", "round-01/results.csv"],
        )
        self.assertEqual(
            sorted(first["categories"]),
            ["research_record", "result_table"],
        )
        self.assertEqual(first["categories"]["result_table"]["count"], 1)
        inventory = {entry["path"]: entry for entry in first["inventory"]}
        for path, entry in inventory.items():
            self.assertEqual(entry["change"], "present")
            self.assertEqual(entry["category"], observations_module.classify_material(path))
            self.assertEqual(
                entry["sha256"], hashlib.sha256((project / path).read_bytes()).hexdigest()
            )
            self.assertEqual(entry["size_bytes"], (project / path).stat().st_size)
        self.assertEqual(
            inventory["round-01/results.csv"]["table"],
            {"format": "csv", "rows": 2, "columns": 2},
        )
        self.assertIsNone(inventory["round-01/notes.md"]["table"])
        self.assertTrue(any("Non-Git fallback: no historical diff" in note for note in first["notes"]))
        self.assertTrue(any("1 path(s) under the round source were omitted" in note for note in first["notes"]))
        self.assertFalse(first["repetition"]["candidate"])
        self.assertEqual(first["repetition"]["signals"], [])
        self.assertEqual(first["repetition"]["exact_duplicate_files"], [])
        self.assertIn("Non-Git fallback", first["repetition"]["note"])

        self.assertEqual(
            [entry["path"] for entry in second["inventory"]], ["round-02/analysis.py"]
        )
        self.assertEqual(second["inventory"][0]["category"], "code")
        self.assertIsNone(second["inventory"][0]["table"])
        self.assertEqual(sorted(second["categories"]), ["code"])

        summary = result["summary"]
        self.assertEqual(summary["round_count"], 2)
        self.assertEqual(
            summary["file_change_counts"],
            {"added": 0, "modified": 0, "removed": 0, "renamed": 0, "total": 0},
        )
        self.assertEqual(summary["rounds_with_research_changes"], [])
        self.assertEqual(summary["rounds_with_code_changes"], [])
        self.assertEqual(summary["rounds_with_table_changes"], [])
        self.assertEqual(summary["rounds_with_numeric_changes"], [])
        self.assertEqual(
            summary["numeric_change_totals"], {"tables": 0, "rows": 0, "fields": 0}
        )
        self.assertEqual(summary["exact_duplicate_count"], 0)
        self.assertEqual(summary["repetition_candidate_ids"], [])
        self.assertTrue(
            any("No round was compared from Git history (inference method 'round-paths')" in item for item in result["limitations"])
        )
        self.assertNotIn("secrets.json", json.dumps(result))

    def test_declared_round_directory_is_expanded_for_inventory(self):
        project = self.root / "declared"
        write(project / "analysis" / "notes.md", "# Analysis\n")
        write(project / "analysis" / "results.csv", "a,b\n1,2\n")
        write(project / "analysis" / ".hidden", "hidden\n")
        write(project / "analysis" / "secrets.json", '{"token": "x"}\n')
        rounds_file = self.root / "rounds.json"
        write(
            rounds_file,
            json.dumps(
                [
                    {
                        "id": "r1",
                        "title": "Declared analysis",
                        "paths": ["analysis"],
                        "note": "declared for test",
                    }
                ]
            ),
        )
        inference = infer_rounds(project, rounds_file=rounds_file)
        self.assertEqual(inference["method"], "declared")
        result = build_observations(
            project, inference, title="Declared", generated_at=GENERATED_AT
        )
        self.assertEqual(result["method"], "declared")
        self.assertEqual(result["confidence"], "high")
        round_item = result["rounds"][0]
        self.assertEqual(round_item["id"], "r1")
        self.assertEqual(round_item["title"], "Declared analysis")
        self.assertEqual(round_item["source"]["kind"], "declared")
        self.assertIsNone(round_item["parent"])
        self.assertIsNone(round_item["date"])
        self.assertEqual(
            [entry["path"] for entry in round_item["inventory"]],
            ["analysis/notes.md", "analysis/results.csv"],
        )
        self.assertEqual(
            round_item["inventory"][1]["table"],
            {"format": "csv", "rows": 1, "columns": 2},
        )
        self.assertTrue(any("Declared directory source(s) were expanded" in note for note in round_item["notes"]))
        self.assertTrue(any("2 path(s) under the round source were omitted" in note for note in round_item["notes"]))
        serialized = json.dumps(result)
        self.assertNotIn("secrets.json", serialized)
        self.assertNotIn(".hidden", serialized)
        self.assertEqual(result["summary"]["inventory_only_round_ids"], ["r1"])

    def test_non_git_inference_on_a_git_repo_still_uses_inventory(self):
        repo = init_repo(self.root / "repo_rounds")
        write(repo / "round-01" / "notes.md", "# Round 01\n")
        write(repo / "round-01" / "results.csv", "a\n1\n")
        commit_all(repo, "first round")
        write(repo / "round-02" / "notes.md", "# Round 02\n")
        write(repo / "round-02" / "results.csv", "a\n2\n")
        commit_all(repo, "second round")
        inference = infer_rounds(repo, strategy="round-paths")
        self.assertEqual(inference["method"], "round-paths")
        result = build_observations(
            repo, inference, title="Mixed", generated_at=GENERATED_AT
        )
        self.assertEqual(result["summary"]["inventory_only_round_ids"], ["01", "02"])
        for round_item in result["rounds"]:
            self.assertEqual(round_item["tables"], [])
            self.assertEqual(round_item["files"]["added"], [])
            self.assertTrue(round_item["inventory"])
            self.assertFalse(round_item["repetition"]["candidate"])
        self.assertTrue(
            any("No round was compared from Git history (inference method 'round-paths')" in item for item in result["limitations"])
        )


if __name__ == "__main__":
    unittest.main()
