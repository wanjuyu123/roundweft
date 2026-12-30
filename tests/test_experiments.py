import json
import shutil
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from roundweft.experiments import (
    ExperimentError,
    apply_transformations,
    resolve_project_path,
    run_experiments,
    safe_relative_path,
)
from roundweft.handoff import HandoffError, run_audit
from roundweft.pack import pack_project
from roundweft.scaffold import build_initial_dataset
from roundweft.schema import validate_dataset

ROOT = Path(__file__).resolve().parents[1]
FAKE_AUDITOR = ROOT / "tests" / "fixtures" / "fake_auditor.py"
EXPERIMENT_AUDITOR = ROOT / "tests" / "fixtures" / "experiment_auditor.py"
MARKER = "experiment-labels.json"


def write_file(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def snapshot_tree(root: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            files[path.relative_to(root).as_posix()] = path.read_bytes()
    return files


def make_research(root: Path) -> Path:
    research = root / "research"
    write_file(
        research / "notes" / "round-01.md",
        "# Round 1\n\nInitial evidence.\n",
    )
    write_file(research / "notes" / "extra-01.md", "Extra evidence.\n")
    write_file(
        research / "results.csv",
        "metric,value\naccuracy,0.72\nloss,0.31\n",
    )
    write_file(research / "README.md", "# Research\n\nProject notes.\n")
    return research


def make_draft() -> dict:
    return build_initial_dataset(
        "demo",
        "Demo",
        envelope_id="env-a",
        round_sources=[
            {
                "id": "01",
                "paths": ["notes/round-01.md", "notes/extra-01.md"],
                "note": "Opening notes.",
            },
            {"id": "02", "paths": ["results.csv"], "note": "Result table."},
        ],
    )


def make_single_source_draft() -> dict:
    return build_initial_dataset(
        "demo",
        "Demo",
        envelope_id="env-a",
        round_sources=[
            {"id": "01", "paths": ["notes/round-01.md"], "note": "Opening notes."},
            {"id": "02", "paths": ["results.csv"], "note": "Result table."},
        ],
    )


def fake_runner(*args: str) -> list[str]:
    return [sys.executable, str(FAKE_AUDITOR), *args]


def marker_runner() -> list[str]:
    return [sys.executable, str(EXPERIMENT_AUDITOR)]


def base_case() -> dict:
    return {
        "id": "case-1",
        "description": "A valid case.",
        "transformations": [],
        "expect": {"primary_effect": {"in": ["expand"]}},
    }


def suite_with(*cases: dict) -> dict:
    return {"suite_version": "0.1", "cases": list(cases)}


def marker_case(
    case_id: str,
    marker: dict,
    expect: dict,
    description: str = "Marker-driven case.",
) -> dict:
    return {
        "id": case_id,
        "description": description,
        "transformations": [
            {
                "kind": "add_text_file",
                "path": MARKER,
                "text": json.dumps(marker, ensure_ascii=False) + "\n",
            }
        ],
        "expect": expect,
    }


def build_baseline_audit(
    root: Path,
    research: Path,
    base: dict,
    runner: list[str] | None = None,
) -> dict:
    snapshot = root / "helper-snapshot"
    audit_path = root / "helper-audit.json"
    task = root / "helper-task"
    for path in (snapshot, task):
        if path.exists():
            shutil.rmtree(path)
    if audit_path.exists():
        audit_path.unlink()
    pack_project(research, snapshot)
    return run_audit(
        base,
        snapshot,
        audit_path,
        list(runner or fake_runner()),
        workdir=task,
    )


class SafePathTests(unittest.TestCase):
    def test_accepts_safe_relative_paths_and_resolves_inside_project(self):
        for value in (
            "notes/round-01.md",
            "a/b c/d.txt",
            "archive.tar.gz",
            "new/deep/note.txt",
        ):
            self.assertEqual(safe_relative_path(value), value)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_file(root / "notes" / "x.txt", "x")
            self.assertEqual(
                resolve_project_path(root, "notes/x.txt"),
                (root / "notes" / "x.txt").resolve(),
            )

    def test_rejects_escaping_absolute_and_malformed_paths(self):
        bad_values = (
            "",
            " ",
            " notes/x",
            "notes/x ",
            "notes\\x",
            "/etc/passwd",
            "../x",
            "a/../../x",
            "a/./b",
            "a//b",
            "a/",
            ".",
            "..",
            "C:/Windows/x",
            "C:x",
            "a\x00b",
            123,
            None,
        )
        for value in bad_values:
            with self.subTest(value=value), self.assertRaises(ExperimentError):
                safe_relative_path(value)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for value in ("../escape.txt", "a/../../escape.txt", "/tmp/x"):
                with self.subTest(resolve=value), self.assertRaises(ExperimentError):
                    resolve_project_path(root, value)
            self.assertTrue(resolve_project_path(root, "missing.txt").is_relative_to(root.resolve()))


class TransformationTests(unittest.TestCase):
    def test_rename_file_updates_direct_round_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            original_second = deepcopy(base["envelope"]["round_sources"][1])
            transformation = {
                "kind": "rename",
                "path": "notes/round-01.md",
                "to": "notes/round-01-renamed.md",
            }
            records = apply_transformations(
                research, [transformation], base=base
            )
            self.assertEqual(records, [transformation])
            self.assertTrue(
                (research / "notes" / "round-01-renamed.md").is_file()
            )
            self.assertFalse((research / "notes" / "round-01.md").exists())
            self.assertEqual(
                base["envelope"]["round_sources"][0]["paths"],
                ["notes/round-01-renamed.md", "notes/extra-01.md"],
            )
            self.assertEqual(
                base["envelope"]["round_sources"][0]["note"], "Opening notes."
            )
            self.assertEqual(
                base["envelope"]["round_sources"][1], original_second
            )

    def test_rename_directory_updates_round_source_and_creates_target_parents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = build_initial_dataset(
                "demo",
                "Demo",
                envelope_id="env-dir",
                round_sources=[
                    {"id": "01", "paths": ["notes"], "note": "Bundle."},
                    {"id": "02", "paths": ["results.csv"]},
                ],
            )
            records = apply_transformations(
                research,
                [{"kind": "rename", "path": "notes", "to": "archive/notes"}],
                base=base,
            )
            self.assertEqual(
                records,
                [{"kind": "rename", "path": "notes", "to": "archive/notes"}],
            )
            self.assertTrue(
                (research / "archive" / "notes" / "round-01.md").is_file()
            )
            self.assertFalse((research / "notes").exists())
            self.assertEqual(
                base["envelope"]["round_sources"][0]["paths"],
                ["archive/notes"],
            )

    def test_rename_directory_rewrites_child_round_source_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            records = apply_transformations(
                research,
                [{"kind": "rename", "path": "notes", "to": "archive"}],
                base=base,
            )
            self.assertEqual(
                records,
                [{"kind": "rename", "path": "notes", "to": "archive"}],
            )
            self.assertEqual(
                base["envelope"]["round_sources"][0]["paths"],
                ["archive/round-01.md", "archive/extra-01.md"],
            )
            self.assertEqual(
                base["envelope"]["round_sources"][1]["paths"],
                ["results.csv"],
            )
            self.assertEqual(validate_dataset(base), [])
            self.assertTrue(
                (research / "archive" / "round-01.md").is_file()
            )
            self.assertFalse((research / "notes").exists())

    def test_rename_file_does_not_rewrite_child_like_round_source_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = build_initial_dataset(
                "demo",
                "Demo",
                envelope_id="env-file",
                round_sources=[
                    {
                        "id": "01",
                        "paths": ["README.md", "README.md.bak"],
                    }
                ],
            )
            apply_transformations(
                research,
                [{"kind": "rename", "path": "README.md", "to": "readme-old.md"}],
                base=base,
            )
            self.assertEqual(
                base["envelope"]["round_sources"][0]["paths"],
                ["readme-old.md", "README.md.bak"],
            )

    def test_rename_errors_for_missing_source_existing_target_and_self_nesting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            original = snapshot_tree(research)
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [
                        {
                            "kind": "rename",
                            "path": "notes/missing.md",
                            "to": "notes/new.md",
                        }
                    ],
                )
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [
                        {
                            "kind": "rename",
                            "path": "README.md",
                            "to": "results.csv",
                        }
                    ],
                )
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [{"kind": "rename", "path": "notes", "to": "notes/inside"}],
                )
            self.assertEqual(snapshot_tree(research), original)
            self.assertFalse((research / "notes" / "inside").exists())

    def test_delete_updates_round_sources_and_drops_partial_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            first = apply_transformations(
                research,
                [{"kind": "delete", "path": "notes/extra-01.md"}],
                base=base,
            )
            self.assertEqual(
                first, [{"kind": "delete", "path": "notes/extra-01.md"}]
            )
            self.assertEqual(
                base["envelope"]["round_sources"][0]["paths"],
                ["notes/round-01.md"],
            )
            second = apply_transformations(
                research,
                [{"kind": "delete", "path": "README.md"}],
                base=base,
            )
            self.assertEqual(
                second, [{"kind": "delete", "path": "README.md"}]
            )
            self.assertEqual(len(base["envelope"]["round_sources"]), 2)

            third = apply_transformations(
                research,
                [{"kind": "delete", "path": "results.csv"}],
                base=base,
            )
            self.assertEqual(
                third,
                [
                    {
                        "kind": "delete",
                        "path": "results.csv",
                        "round_sources_dropped": True,
                        "round_sources_affected_round_ids": ["02"],
                    }
                ],
            )
            self.assertNotIn("round_sources", base["envelope"])
            self.assertEqual(base["envelope"]["round_ids"], ["01", "02"])
            self.assertTrue((research / "notes" / "round-01.md").is_file())
            self.assertFalse((research / "results.csv").exists())
            self.assertEqual(validate_dataset(base), [])

    def test_delete_drops_round_sources_when_all_paths_are_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_single_source_draft()
            records = apply_transformations(
                research,
                [
                    {"kind": "delete", "path": "notes/round-01.md"},
                    {"kind": "delete", "path": "results.csv"},
                ],
                base=base,
            )
            self.assertEqual(
                records[0],
                {
                    "kind": "delete",
                    "path": "notes/round-01.md",
                    "round_sources_dropped": True,
                    "round_sources_affected_round_ids": ["01"],
                },
            )
            self.assertEqual(
                records[1], {"kind": "delete", "path": "results.csv"}
            )
            self.assertNotIn("round_sources", base["envelope"])
            self.assertEqual(validate_dataset(base), [])
            self.assertFalse((research / "notes" / "round-01.md").exists())
            self.assertFalse((research / "results.csv").exists())

    def test_single_round_delete_removes_round_sources_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = build_initial_dataset(
                "demo",
                "Demo",
                envelope_id="env-single",
                round_sources=[{"id": "01", "paths": ["notes/round-01.md"]}],
            )
            records = apply_transformations(
                research,
                [{"kind": "delete", "path": "notes/round-01.md"}],
                base=base,
            )
            self.assertEqual(
                records,
                [
                    {
                        "kind": "delete",
                        "path": "notes/round-01.md",
                        "round_sources_dropped": True,
                        "round_sources_affected_round_ids": ["01"],
                    }
                ],
            )
            self.assertNotIn("round_sources", base["envelope"])
            self.assertEqual(validate_dataset(base), [])

    def test_delete_directory_removes_child_round_source_paths_and_drops_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            records = apply_transformations(
                research,
                [{"kind": "delete", "path": "notes"}],
                base=base,
            )
            self.assertEqual(
                records,
                [
                    {
                        "kind": "delete",
                        "path": "notes",
                        "round_sources_dropped": True,
                        "round_sources_affected_round_ids": ["01"],
                    }
                ],
            )
            self.assertNotIn("round_sources", base["envelope"])
            self.assertEqual(base["envelope"]["round_ids"], ["01", "02"])
            self.assertEqual(validate_dataset(base), [])
            self.assertFalse((research / "notes").exists())
            self.assertTrue((research / "results.csv").is_file())

    def test_delete_directory_keeps_round_sources_when_coverage_remains(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = build_initial_dataset(
                "demo",
                "Demo",
                envelope_id="env-dir-delete",
                round_sources=[
                    {
                        "id": "01",
                        "paths": ["notes/round-01.md", "README.md"],
                    },
                    {"id": "02", "paths": ["README.md"]},
                ],
            )
            records = apply_transformations(
                research,
                [{"kind": "delete", "path": "notes"}],
                base=base,
            )
            self.assertEqual(records, [{"kind": "delete", "path": "notes"}])
            self.assertEqual(
                base["envelope"]["round_sources"][0]["paths"], ["README.md"]
            )
            self.assertEqual(
                base["envelope"]["round_sources"][1]["paths"], ["README.md"]
            )
            self.assertEqual(validate_dataset(base), [])
            self.assertFalse((research / "notes").exists())
            self.assertTrue((research / "README.md").is_file())

    def test_rename_and_delete_without_base_do_not_require_round_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            records = apply_transformations(
                research,
                [
                    {"kind": "rename", "path": "README.md", "to": "docs/README.md"},
                    {"kind": "delete", "path": "notes/extra-01.md"},
                ],
            )
            self.assertEqual(
                records,
                [
                    {"kind": "rename", "path": "README.md", "to": "docs/README.md"},
                    {"kind": "delete", "path": "notes/extra-01.md"},
                ],
            )
            self.assertTrue((research / "docs" / "README.md").is_file())
            self.assertFalse((research / "notes" / "extra-01.md").exists())

    def test_copy_append_text_and_add_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            original_readme = (research / "README.md").read_bytes()
            records = apply_transformations(
                research,
                [
                    {
                        "kind": "copy",
                        "path": "README.md",
                        "to": "variants/readme-copy.md",
                    },
                    {
                        "kind": "append_text",
                        "path": "notes/round-01.md",
                        "text": "Appended line.\n",
                    },
                    {
                        "kind": "add_text_file",
                        "path": "new/deep/note.txt",
                        "text": "hello\n",
                    },
                ],
            )
            self.assertEqual(len(records), 3)
            self.assertEqual(
                (research / "variants" / "readme-copy.md").read_bytes(),
                original_readme,
            )
            self.assertEqual(
                (research / "notes" / "round-01.md").read_bytes(),
                b"# Round 1\n\nInitial evidence.\nAppended line.\n",
            )
            self.assertEqual(
                (research / "new" / "deep" / "note.txt").read_bytes(),
                b"hello\n",
            )

            before = snapshot_tree(research)
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [{"kind": "copy", "path": "README.md", "to": "README.md"}],
                )
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research, [{"kind": "copy", "path": "notes", "to": "notes-copy"}]
                )
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [{"kind": "append_text", "path": "missing.txt", "text": "x"}],
                )
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [
                        {
                            "kind": "add_text_file",
                            "path": "new/deep/note.txt",
                            "text": "replacement\n",
                        }
                    ],
                )
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [
                        {
                            "kind": "add_text_file",
                            "path": "README.md/child.txt",
                            "text": "x",
                        }
                    ],
                )
            self.assertEqual(snapshot_tree(research), before)

    def test_replace_text_requires_exactly_one_occurrence_and_preserves_newlines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            target = research / "notes" / "replace.txt"
            write_file(target, "one TARGET two\r\nlast line\r\n")
            records = apply_transformations(
                research,
                [
                    {
                        "kind": "replace_text",
                        "path": "notes/replace.txt",
                        "old": "TARGET",
                        "new": "REPLACED",
                    }
                ],
            )
            self.assertEqual(
                records,
                [
                    {
                        "kind": "replace_text",
                        "path": "notes/replace.txt",
                        "old": "TARGET",
                        "new": "REPLACED",
                    }
                ],
            )
            self.assertEqual(
                target.read_bytes(), b"one REPLACED two\r\nlast line\r\n"
            )

            write_file(target, "no match here\n")
            before = target.read_bytes()
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [
                        {
                            "kind": "replace_text",
                            "path": "notes/replace.txt",
                            "old": "TARGET",
                            "new": "REPLACED",
                        }
                    ],
                )
            self.assertEqual(target.read_bytes(), before)

            write_file(target, "x x\n")
            before = target.read_bytes()
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [
                        {
                            "kind": "replace_text",
                            "path": "notes/replace.txt",
                            "old": "x",
                            "new": "y",
                        }
                    ],
                )
            self.assertEqual(target.read_bytes(), before)

            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [
                        {
                            "kind": "replace_text",
                            "path": "missing.txt",
                            "old": "x",
                            "new": "y",
                        }
                    ],
                )

    def test_append_text_rejects_binary_and_append_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            binary = research / "notes" / "blob.bin"
            binary.write_bytes(b"\xff\xfe\x00")
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [
                        {
                            "kind": "append_text",
                            "path": "notes/blob.bin",
                            "text": "x",
                        }
                    ],
                )
            self.assertEqual(binary.read_bytes(), b"\xff\xfe\x00")

    def test_replace_csv_value_updates_rows_with_header_row_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            csv_path = research / "results.csv"
            records = apply_transformations(
                research,
                [
                    {
                        "kind": "replace_csv_value",
                        "path": "results.csv",
                        "row": 2,
                        "column": "value",
                        "value": "0.80",
                    },
                    {
                        "kind": "replace_csv_value",
                        "path": "results.csv",
                        "row": 3,
                        "column": "value",
                        "value": 0.25,
                    },
                ],
            )
            self.assertEqual(
                records,
                [
                    {
                        "kind": "replace_csv_value",
                        "path": "results.csv",
                        "row": 2,
                        "column": "value",
                        "value": "0.80",
                    },
                    {
                        "kind": "replace_csv_value",
                        "path": "results.csv",
                        "row": 3,
                        "column": "value",
                        "value": 0.25,
                    },
                ],
            )
            self.assertEqual(
                csv_path.read_bytes(),
                b"metric,value\naccuracy,0.80\nloss,0.25\n",
            )

    def test_replace_csv_value_preserves_crlf_and_missing_trailing_newline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            crlf = research / "crlf.csv"
            crlf.write_bytes(b"metric,value\r\naccuracy,0.72\r\n")
            apply_transformations(
                research,
                [
                    {
                        "kind": "replace_csv_value",
                        "path": "crlf.csv",
                        "row": 2,
                        "column": "value",
                        "value": "0.80",
                    }
                ],
            )
            self.assertEqual(
                crlf.read_bytes(), b"metric,value\r\naccuracy,0.80\r\n"
            )
            no_trailing = research / "no-trailing.csv"
            no_trailing.write_bytes(b"a,b\n1,2")
            apply_transformations(
                research,
                [
                    {
                        "kind": "replace_csv_value",
                        "path": "no-trailing.csv",
                        "row": 2,
                        "column": "b",
                        "value": "3",
                    }
                ],
            )
            self.assertEqual(no_trailing.read_bytes(), b"a,b\n1,3")

    def test_replace_csv_value_rejects_bad_rows_columns_and_shapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            original = snapshot_tree(research)
            bad_calls = [
                {
                    "kind": "replace_csv_value",
                    "path": "results.csv",
                    "row": 1,
                    "column": "value",
                    "value": "0.80",
                },
                {
                    "kind": "replace_csv_value",
                    "path": "results.csv",
                    "row": 4,
                    "column": "value",
                    "value": "0.80",
                },
                {
                    "kind": "replace_csv_value",
                    "path": "results.csv",
                    "row": 2,
                    "column": "missing",
                    "value": "0.80",
                },
                {
                    "kind": "replace_csv_value",
                    "path": "missing.csv",
                    "row": 2,
                    "column": "value",
                    "value": "0.80",
                },
            ]
            for record in bad_calls:
                with self.subTest(record=record), self.assertRaises(ExperimentError):
                    apply_transformations(research, [record])
            self.assertEqual(snapshot_tree(research), original)

            duplicate = research / "duplicate.csv"
            write_file(duplicate, "a,b,b\n1,2,3\n")
            short = research / "short.csv"
            write_file(short, "a,b\n1\n")
            empty = research / "empty.csv"
            write_file(empty, "")
            for name, column in (
                ("duplicate.csv", "b"),
                ("short.csv", "b"),
                ("empty.csv", "a"),
            ):
                with self.subTest(file=name), self.assertRaises(ExperimentError):
                    apply_transformations(
                        research,
                        [
                            {
                                "kind": "replace_csv_value",
                                "path": name,
                                "row": 2,
                                "column": column,
                                "value": "x",
                            }
                        ],
                    )

    def test_all_transformations_are_validated_before_any_file_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            before = snapshot_tree(research)
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [
                        {
                            "kind": "rename",
                            "path": "README.md",
                            "to": "README-moved.md",
                        },
                        {
                            "kind": "add_text_file",
                            "path": "../escape.txt",
                            "text": "x",
                        },
                    ],
                )
            self.assertEqual(snapshot_tree(research), before)

    def test_apply_rejects_bad_transformations_and_bad_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            before = snapshot_tree(research)
            bad_transform = [
                {"kind": "move", "path": "README.md", "to": "x"},
                {"kind": "rename", "path": "README.md"},
                {"kind": "rename", "path": "README.md", "to": "x", "note": "extra"},
                {"kind": "append_text", "path": "README.md", "text": 5},
                {"kind": "replace_text", "path": "README.md", "old": "", "new": "x"},
                {
                    "kind": "replace_csv_value",
                    "path": "results.csv",
                    "row": 2,
                    "column": "value",
                    "value": True,
                },
                {
                    "kind": "replace_csv_value",
                    "path": "results.csv",
                    "row": 2,
                    "column": "value",
                    "value": float("nan"),
                },
                {"kind": "delete", "path": "../outside.txt"},
                {"kind": "add_text_file", "path": "C:/outside.txt", "text": "x"},
                "rename",
                5,
            ]
            for record in bad_transform:
                with self.subTest(record=record), self.assertRaises(ExperimentError):
                    apply_transformations(research, [record])
            self.assertEqual(snapshot_tree(research), before)
            with self.assertRaises(ExperimentError):
                apply_transformations(research, "not a list")
            self.assertEqual(
                apply_transformations(research, []), []
            )
            with self.assertRaises(ExperimentError):
                apply_transformations(root / "missing", [])

    def test_escape_attempts_do_not_create_files_outside_the_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            original = snapshot_tree(research)
            outside = root / "outside"
            attempts = [
                {
                    "kind": "add_text_file",
                    "path": "../outside/file.txt",
                    "text": "x",
                },
                {
                    "kind": "copy",
                    "path": "README.md",
                    "to": "../outside/copy.md",
                },
                {
                    "kind": "rename",
                    "path": "README.md",
                    "to": "../outside/moved.md",
                },
                {"kind": "delete", "path": "../outside/file.txt"},
            ]
            for record in attempts:
                with self.subTest(record=record), self.assertRaises(ExperimentError):
                    apply_transformations(research, [record])
            self.assertFalse(outside.exists())
            self.assertEqual(snapshot_tree(research), original)

    def test_bad_base_is_rejected_before_mutating_the_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            before = snapshot_tree(research)
            with self.assertRaises(ExperimentError):
                apply_transformations(
                    research,
                    [{"kind": "rename", "path": "README.md", "to": "moved.md"}],
                    base={"envelope": []},
                )
            self.assertEqual(snapshot_tree(research), before)
            for bad_base in ([], "base"):
                with self.subTest(base=bad_base), self.assertRaises(ExperimentError):
                    apply_transformations(
                        research,
                        [{"kind": "rename", "path": "README.md", "to": "moved.md"}],
                        base=bad_base,
                    )
            self.assertEqual(snapshot_tree(research), before)


class SuiteValidationTests(unittest.TestCase):
    def test_invalid_suites_are_rejected_before_out_dir_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            out = root / "experiments-out"

            def case_with(**changes):
                case = base_case()
                case.update(changes)
                return case

            def expect_case(expect):
                return case_with(expect=expect)

            duplicate_a = base_case()
            duplicate_b = base_case()
            duplicate_b["description"] = "Second case."
            missing_expect = base_case()
            missing_expect.pop("expect")
            missing_description = base_case()
            missing_description.pop("description")

            bad_suites = [
                ("not-an-object", []),
                ("none", None),
                ("string-suite", "suite"),
                ("missing-version", {"cases": [base_case()]}),
                ("wrong-version", {"suite_version": "0.2", "cases": [base_case()]}),
                ("numeric-version", {"suite_version": 0.1, "cases": [base_case()]}),
                (
                    "unknown-top-level",
                    {"suite_version": "0.1", "cases": [base_case()], "extra": 1},
                ),
                ("missing-cases", {"suite_version": "0.1"}),
                ("cases-not-list", {"suite_version": "0.1", "cases": "x"}),
                ("cases-empty", {"suite_version": "0.1", "cases": []}),
                ("case-not-object", suite_with("case")),
                ("unknown-case-field", suite_with(case_with(note="extra"))),
                ("missing-description", suite_with(missing_description)),
                ("empty-description", suite_with(case_with(description=""))),
                ("bad-description", suite_with(case_with(description=5))),
                ("missing-expect", suite_with(missing_expect)),
                ("expect-not-object", suite_with(expect_case([]))),
                ("expect-empty", suite_with(expect_case({}))),
                (
                    "expect-round-ids-only",
                    suite_with(expect_case({"round_ids": ["01"]})),
                ),
                (
                    "unknown-expect-field",
                    suite_with(
                        expect_case(
                            {"primary_effect": {"in": ["expand"]}, "extra": 1}
                        )
                    ),
                ),
                (
                    "unknown-primary-field",
                    suite_with(
                        expect_case({"primary_effect": {"within": ["expand"]}})
                    ),
                ),
                (
                    "empty-primary-block",
                    suite_with(expect_case({"primary_effect": {}})),
                ),
                (
                    "empty-primary-in",
                    suite_with(
                        expect_case({"primary_effect": {"in": []}})
                    ),
                ),
                (
                    "unknown-effect-id",
                    suite_with(
                        expect_case({"primary_effect": {"in": ["not-an-effect"]}})
                    ),
                ),
                (
                    "primary-in-wrong-type",
                    suite_with(
                        expect_case({"primary_effect": {"in": "expand"}})
                    ),
                ),
                (
                    "equals-baseline-not-bool",
                    suite_with(
                        expect_case({"primary_effect": {"equals_baseline": "yes"}})
                    ),
                ),
                (
                    "empty-effects-include",
                    suite_with(expect_case({"effects": {"include": []}})),
                ),
                (
                    "unknown-effects-field",
                    suite_with(
                        expect_case({"effects": {"must_include": ["expand"]}})
                    ),
                ),
                (
                    "unknown-effects-value",
                    suite_with(
                        expect_case({"effects": {"not_include": ["bogus"]}})
                    ),
                ),
                (
                    "unknown-claim-type",
                    suite_with(
                        expect_case(
                            {"claim_change_types": {"include": ["bogus"]}}
                        )
                    ),
                ),
                (
                    "empty-claim-types",
                    suite_with(
                        expect_case({"claim_change_types": {"include": []}})
                    ),
                ),
                (
                    "unknown-target-round",
                    suite_with(
                        expect_case(
                            {
                                "round_ids": ["99"],
                                "primary_effect": {"in": ["expand"]},
                            }
                        )
                    ),
                ),
                (
                    "empty-target-rounds",
                    suite_with(
                        expect_case(
                            {
                                "round_ids": [],
                                "primary_effect": {"in": ["expand"]},
                            }
                        )
                    ),
                ),
                (
                    "duplicate-target-rounds",
                    suite_with(
                        expect_case(
                            {
                                "round_ids": ["01", "01"],
                                "primary_effect": {"in": ["expand"]},
                            }
                        )
                    ),
                ),
                (
                    "target-round-not-string",
                    suite_with(
                        expect_case(
                            {
                                "round_ids": [1],
                                "primary_effect": {"in": ["expand"]},
                            }
                        )
                    ),
                ),
                ("transformations-not-list", suite_with(case_with(transformations="x"))),
                (
                    "bad-transformation",
                    suite_with(
                        case_with(
                            transformations=[
                                {
                                    "kind": "add_text_file",
                                    "path": "../escape.txt",
                                    "text": "x",
                                }
                            ]
                        )
                    ),
                ),
                (
                    "unknown-transformation-kind",
                    suite_with(
                        case_with(
                            transformations=[
                                {"kind": "touch", "path": "new.txt"}
                            ]
                        )
                    ),
                ),
                (
                    "bad-transform-field",
                    suite_with(
                        case_with(
                            transformations=[
                                {
                                    "kind": "replace_csv_value",
                                    "path": "results.csv",
                                    "row": 1,
                                    "column": "value",
                                    "value": "1",
                                }
                            ]
                        )
                    ),
                ),
                ("bad-case-id-upper", suite_with(case_with(id="Bad"))),
                ("bad-case-id-space", suite_with(case_with(id="with space"))),
                ("bad-case-id-slash", suite_with(case_with(id="a/b"))),
                ("bad-case-id-start", suite_with(case_with(id="1case"))),
                ("empty-case-id", suite_with(case_with(id=""))),
                ("duplicate-case-ids", suite_with(duplicate_a, duplicate_b)),
            ]
            for label, suite in bad_suites:
                with self.subTest(label=label):
                    with self.assertRaises(ExperimentError) as context:
                        run_experiments(
                            base,
                            research,
                            suite,
                            fake_runner(),
                            out,
                        )
                    self.assertIn("invalid suite", str(context.exception))
                    self.assertFalse(out.exists())


class RunExperimentsTests(unittest.TestCase):
    def test_fake_auditor_baseline_cases_isolation_and_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            suite = {
                "suite_version": "0.1",
                "cases": [
                    {
                        "id": "rename-round-01",
                        "description": "Rename a declared round source.",
                        "transformations": [
                            {
                                "kind": "rename",
                                "path": "notes/round-01.md",
                                "to": "notes/round-01-renamed.md",
                            }
                        ],
                        "expect": {
                            "round_ids": ["01"],
                            "primary_effect": {
                                "in": ["expand"],
                                "not_in": ["maintain"],
                                "equals_baseline": True,
                            },
                            "effects": {
                                "include": ["expand"],
                                "not_include": ["maintain"],
                            },
                            "claim_change_types": {
                                "include": ["introduced"],
                                "not_include": ["strengthened"],
                            },
                        },
                    },
                    {
                        "id": "fresh-copy",
                        "description": "Add a file only in this case.",
                        "transformations": [
                            {
                                "kind": "add_text_file",
                                "path": "scratch.txt",
                                "text": "scratch\n",
                            }
                        ],
                        "expect": {"primary_effect": {"in": ["expand"]}},
                    },
                    {
                        "id": "delete-unlisted",
                        "description": "Delete a file not listed in round_sources.",
                        "transformations": [
                            {"kind": "delete", "path": "README.md"}
                        ],
                        "expect": {
                            "round_ids": ["02"],
                            "primary_effect": {
                                "in": ["expand"],
                                "equals_baseline": True,
                            },
                            "effects": {"include": ["expand"]},
                        },
                    },
                ],
            }
            original = snapshot_tree(research)
            out = root / "experiments"
            runner = fake_runner(
                "--mode",
                "ok",
                "--request",
                "{request}",
                "--output",
                "{output}",
            )
            base_before = deepcopy(base)
            suite_before = deepcopy(suite)
            report = run_experiments(base, research, suite, runner, out)

            self.assertEqual(snapshot_tree(research), original)
            self.assertEqual(base, base_before)
            self.assertEqual(suite, suite_before)
            self.assertEqual(
                json.loads((out / "experiments.json").read_text(encoding="utf-8")),
                report,
            )
            self.assertNotIn(str(root.resolve()), json.dumps(report))

            self.assertEqual(report["report_version"], "0.1")
            self.assertEqual(report["project_id"], "demo")
            self.assertEqual(
                report["envelope"], {"id": "env-a", "version": 1}
            )
            self.assertEqual(report["summary"], {"cases": 3, "passed": 3, "failed": 0})

            baseline = report["baseline"]
            self.assertEqual(baseline["source"], "runner")
            self.assertEqual(baseline["audit_path"], "baseline/audit.json")
            self.assertEqual(baseline["task_dir"], "baseline/task")
            self.assertEqual(baseline["snapshot_path"], "baseline/snapshot")
            self.assertEqual(baseline["project_path"], "baseline/project")
            for round_id in ("01", "02"):
                self.assertEqual(
                    baseline["labels"][round_id],
                    {
                        "primary_effect": "expand",
                        "effects": ["expand"],
                        "thread_ids": ["T-audit"],
                        "claim_change_types": ["introduced"],
                    },
                )
            baseline_task = out / baseline["task_dir"]
            for name in (
                "TASK.md",
                "request.json",
                "base-audit.json",
                "snapshot-manifest.json",
                "incoming.json",
            ):
                self.assertTrue((baseline_task / name).is_file(), name)
            self.assertTrue((out / baseline["audit_path"]).is_file())
            baseline_request = json.loads(
                (baseline_task / "request.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                baseline_request["round_sources"][0]["paths"],
                ["notes/round-01.md", "notes/extra-01.md"],
            )
            self.assertTrue(
                (out / "baseline" / "snapshot" / "files" / "notes" / "round-01.md").is_file()
            )
            self.assertFalse(
                (out / "baseline" / "project" / "scratch.txt").exists()
            )

            by_id = {case["id"]: case for case in report["cases"]}
            self.assertEqual(
                [case["id"] for case in report["cases"]],
                ["rename-round-01", "fresh-copy", "delete-unlisted"],
            )
            for case in report["cases"]:
                self.assertEqual(case["status"], "passed")
                self.assertFalse(Path(case["audit_path"]).is_absolute())
                self.assertNotIn("\\", case["audit_path"])
                self.assertTrue((out / case["audit_path"]).is_file())
                case_task = out / case["task_dir"]
                self.assertTrue((case_task / "TASK.md").is_file())
                self.assertTrue((case_task / "incoming.json").is_file())
                self.assertTrue((out / case["snapshot_path"] / "pack.json").is_file())
                self.assertTrue((out / case["project_path"]).is_dir())
                for check in case["checks"]:
                    self.assertEqual(
                        set(check), {"check", "passed", "detail"}
                    )
                    self.assertIsInstance(check["passed"], bool)
                    self.assertIsInstance(check["detail"], str)

            rename_case = by_id["rename-round-01"]
            self.assertEqual(
                rename_case["checks"],
                [
                    {
                        "check": "round[01].primary_effect.in",
                        "passed": True,
                        "detail": "round 01: primary_effect 'expand' in ['expand']",
                    },
                    {
                        "check": "round[01].primary_effect.not_in",
                        "passed": True,
                        "detail": "round 01: primary_effect 'expand' is not in disallowed ['maintain']",
                    },
                    {
                        "check": "round[01].primary_effect.equals_baseline",
                        "passed": True,
                        "detail": "round 01: primary_effect 'expand' equals baseline 'expand'",
                    },
                    {
                        "check": "round[01].effects.include",
                        "passed": True,
                        "detail": "round 01: effects ['expand'] include ['expand']",
                    },
                    {
                        "check": "round[01].effects.not_include",
                        "passed": True,
                        "detail": "round 01: effects ['expand'] do not include disallowed ['maintain']",
                    },
                    {
                        "check": "claim_change_types.include",
                        "passed": True,
                        "detail": "claim change types across rounds [01]: ['introduced'] include ['introduced']",
                    },
                    {
                        "check": "claim_change_types.not_include",
                        "passed": True,
                        "detail": "claim change types across rounds [01]: ['introduced'] do not include disallowed ['strengthened']",
                    },
                ],
            )
            self.assertEqual(
                rename_case["transformations"],
                [
                    {
                        "kind": "rename",
                        "path": "notes/round-01.md",
                        "to": "notes/round-01-renamed.md",
                    }
                ],
            )
            rename_task = out / rename_case["task_dir"]
            rename_request = json.loads(
                (rename_task / "request.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                rename_request["round_sources"][0]["paths"],
                ["notes/round-01-renamed.md", "notes/extra-01.md"],
            )
            rename_base = json.loads(
                (rename_task / "base-audit.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                rename_base["envelope"]["round_sources"][0]["paths"],
                ["notes/round-01-renamed.md", "notes/extra-01.md"],
            )
            rename_files = {
                entry["path"]
                for entry in json.loads(
                    (out / rename_case["snapshot_path"] / "pack.json").read_text(
                        encoding="utf-8"
                    )
                )["files"]
            }
            self.assertIn("notes/round-01-renamed.md", rename_files)
            self.assertNotIn("notes/round-01.md", rename_files)
            self.assertNotIn("scratch.txt", rename_files)

            fresh_case = by_id["fresh-copy"]
            self.assertTrue(
                (out / fresh_case["snapshot_path"] / "files" / "scratch.txt").is_file()
            )
            self.assertEqual(
                (out / fresh_case["snapshot_path"] / "files" / "scratch.txt").read_bytes(),
                b"scratch\n",
            )
            self.assertTrue((out / fresh_case["project_path"] / "scratch.txt").is_file())
            self.assertFalse(
                (out / "cases" / "rename-round-01" / "project" / "scratch.txt").exists()
            )
            self.assertFalse(
                (out / "baseline" / "project" / "scratch.txt").exists()
            )

            delete_case = by_id["delete-unlisted"]
            self.assertFalse((out / delete_case["project_path"] / "README.md").exists())
            self.assertFalse(
                (out / delete_case["snapshot_path"] / "files" / "README.md").exists()
            )
            self.assertTrue(
                (out / "baseline" / "project" / "README.md").is_file()
            )

    def test_delete_of_sole_round_source_drops_mapping_and_case_still_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            original = snapshot_tree(research)
            suite = suite_with(
                {
                    "id": "delete-sole-source",
                    "description": "Delete the only source declared for round 02.",
                    "transformations": [
                        {"kind": "delete", "path": "results.csv"}
                    ],
                    "expect": {
                        "round_ids": ["01", "02"],
                        "primary_effect": {
                            "in": ["expand"],
                            "equals_baseline": True,
                        },
                        "claim_change_types": {"include": ["introduced"]},
                    },
                }
            )
            out = root / "experiments"
            report = run_experiments(base, research, suite, fake_runner(), out)

            self.assertEqual(snapshot_tree(research), original)
            case = report["cases"][0]
            self.assertEqual(case["status"], "passed")
            self.assertEqual(
                case["transformations"],
                [
                    {
                        "kind": "delete",
                        "path": "results.csv",
                        "round_sources_dropped": True,
                        "round_sources_affected_round_ids": ["02"],
                    }
                ],
            )
            task = out / case["task_dir"]
            case_base = json.loads(
                (task / "base-audit.json").read_text(encoding="utf-8")
            )
            self.assertNotIn("round_sources", case_base["envelope"])
            self.assertEqual(case_base["envelope"]["round_ids"], ["01", "02"])
            request = json.loads(
                (task / "request.json").read_text(encoding="utf-8")
            )
            self.assertEqual(request["round_sources"], [])
            task_text = (task / "TASK.md").read_text(encoding="utf-8")
            self.assertIn("declares no `round_sources`", task_text)
            self.assertIn("Reconstruct round boundaries", task_text)
            self.assertFalse((out / case["project_path"] / "results.csv").exists())
            self.assertTrue(
                (out / case["project_path"] / "notes" / "extra-01.md").is_file()
            )
            self.assertFalse(
                (out / case["snapshot_path"] / "files" / "results.csv").exists()
            )
            self.assertTrue(
                (out / "baseline" / "snapshot" / "files" / "results.csv").is_file()
            )
            baseline_request = json.loads(
                (out / "baseline" / "task" / "request.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(
                baseline_request["round_sources"][1]["paths"], ["results.csv"]
            )
            self.assertEqual(report["summary"], {"cases": 1, "passed": 1, "failed": 0})

    def test_all_sourced_paths_deleted_drops_round_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_single_source_draft()
            suite = suite_with(
                {
                    "id": "delete-all-sources",
                    "description": "Delete every declared round source file.",
                    "transformations": [
                        {"kind": "delete", "path": "notes/round-01.md"},
                        {"kind": "delete", "path": "results.csv"},
                    ],
                    "expect": {"primary_effect": {"in": ["expand"]}},
                }
            )
            out = root / "experiments"
            report = run_experiments(base, research, suite, fake_runner(), out)
            case = report["cases"][0]
            self.assertEqual(case["status"], "passed")
            self.assertEqual(
                case["transformations"],
                [
                    {
                        "kind": "delete",
                        "path": "notes/round-01.md",
                        "round_sources_dropped": True,
                        "round_sources_affected_round_ids": ["01"],
                    },
                    {"kind": "delete", "path": "results.csv"},
                ],
            )
            case_base = json.loads(
                (out / case["task_dir"] / "base-audit.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertNotIn("round_sources", case_base["envelope"])
            self.assertTrue(
                (out / case["snapshot_path"] / "files" / "README.md").is_file()
            )

    def test_directory_rename_rewrites_child_sources_and_case_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            original = snapshot_tree(research)
            suite = suite_with(
                {
                    "id": "rename-notes-dir",
                    "description": "Rename the notes directory and its child sources.",
                    "transformations": [
                        {"kind": "rename", "path": "notes", "to": "archive"}
                    ],
                    "expect": {
                        "round_ids": ["01"],
                        "primary_effect": {
                            "in": ["expand"],
                            "equals_baseline": True,
                        },
                        "effects": {"include": ["expand"]},
                    },
                }
            )
            out = root / "experiments"
            report = run_experiments(base, research, suite, fake_runner(), out)
            self.assertEqual(snapshot_tree(research), original)
            case = report["cases"][0]
            self.assertEqual(case["status"], "passed")
            self.assertEqual(case["transformations"], [
                {"kind": "rename", "path": "notes", "to": "archive"}
            ])
            task = out / case["task_dir"]
            request = json.loads(
                (task / "request.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                request["round_sources"][0]["paths"],
                ["archive/round-01.md", "archive/extra-01.md"],
            )
            self.assertEqual(
                request["round_sources"][1]["paths"], ["results.csv"]
            )
            case_base = json.loads(
                (task / "base-audit.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                case_base["envelope"]["round_sources"][0]["paths"],
                ["archive/round-01.md", "archive/extra-01.md"],
            )
            self.assertTrue(
                (out / case["project_path"] / "archive" / "round-01.md").is_file()
            )
            self.assertFalse((out / case["project_path"] / "notes").exists())
            self.assertTrue(
                (out / case["snapshot_path"] / "files" / "archive" / "round-01.md").is_file()
            )
            self.assertFalse(
                (out / case["snapshot_path"] / "files" / "notes").exists()
            )

    def test_directory_delete_of_round_source_drops_mapping_and_case_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            original = snapshot_tree(research)
            suite = suite_with(
                {
                    "id": "delete-notes-dir",
                    "description": "Delete the directory holding round 01 sources.",
                    "transformations": [
                        {"kind": "delete", "path": "notes"}
                    ],
                    "expect": {
                        "primary_effect": {
                            "in": ["expand"],
                            "equals_baseline": True,
                        },
                        "claim_change_types": {"include": ["introduced"]},
                    },
                }
            )
            out = root / "experiments"
            report = run_experiments(base, research, suite, fake_runner(), out)
            self.assertEqual(snapshot_tree(research), original)
            case = report["cases"][0]
            self.assertEqual(case["status"], "passed")
            self.assertEqual(
                case["transformations"],
                [
                    {
                        "kind": "delete",
                        "path": "notes",
                        "round_sources_dropped": True,
                        "round_sources_affected_round_ids": ["01"],
                    }
                ],
            )
            task = out / case["task_dir"]
            case_base = json.loads(
                (task / "base-audit.json").read_text(encoding="utf-8")
            )
            self.assertNotIn("round_sources", case_base["envelope"])
            request = json.loads(
                (task / "request.json").read_text(encoding="utf-8")
            )
            self.assertEqual(request["round_sources"], [])
            self.assertIn(
                "declares no `round_sources`",
                (task / "TASK.md").read_text(encoding="utf-8"),
            )
            self.assertFalse((out / case["project_path"] / "notes").exists())
            self.assertTrue(
                (out / case["project_path"] / "results.csv").is_file()
            )
            self.assertFalse(
                (out / case["snapshot_path"] / "files" / "notes").exists()
            )
            self.assertTrue(
                (out / case["snapshot_path"] / "files" / "results.csv").is_file()
            )
            self.assertTrue(
                (out / "baseline" / "snapshot" / "files" / "notes" / "round-01.md").is_file()
            )
            self.assertEqual(report["summary"], {"cases": 1, "passed": 1, "failed": 0})

    def test_failing_expectations_are_reported_and_other_cases_still_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            suite = {
                "suite_version": "0.1",
                "cases": [
                    {
                        "id": "failing-case",
                        "description": "Every declared expectation is false.",
                        "transformations": [],
                        "expect": {
                            "round_ids": ["01"],
                            "primary_effect": {
                                "in": ["maintain"],
                                "not_in": ["expand"],
                                "equals_baseline": False,
                            },
                            "effects": {
                                "include": ["maintain"],
                                "not_include": ["expand"],
                            },
                            "claim_change_types": {
                                "include": ["unchanged"],
                                "not_include": ["introduced"],
                            },
                        },
                    },
                    {
                        "id": "passing-case",
                        "description": "Still runs after a failed case.",
                        "transformations": [],
                        "expect": {
                            "primary_effect": {"in": ["expand"]},
                            "claim_change_types": {
                                "not_include": ["strengthened"]
                            },
                        },
                    },
                ],
            }
            out = root / "experiments"
            report = run_experiments(base, research, suite, fake_runner(), out)
            failing, passing = report["cases"]
            self.assertEqual(failing["status"], "failed")
            self.assertEqual(passing["status"], "passed")
            self.assertEqual(
                report["summary"], {"cases": 2, "passed": 1, "failed": 1}
            )
            self.assertEqual(len(failing["checks"]), 7)
            for check in failing["checks"]:
                self.assertFalse(check["passed"], check["check"])
                self.assertTrue(check["detail"])
            self.assertIn("expand", failing["checks"][0]["detail"])
            self.assertIn("introduced", failing["checks"][5]["detail"])
            self.assertEqual(
                [check["check"] for check in failing["checks"]],
                [
                    "round[01].primary_effect.in",
                    "round[01].primary_effect.not_in",
                    "round[01].primary_effect.equals_baseline",
                    "round[01].effects.include",
                    "round[01].effects.not_include",
                    "claim_change_types.include",
                    "claim_change_types.not_include",
                ],
            )
            self.assertTrue(all(check["passed"] for check in passing["checks"]))
            self.assertTrue((out / failing["audit_path"]).is_file())
            self.assertTrue((out / passing["audit_path"]).is_file())
            self.assertTrue((out / failing["task_dir"] / "TASK.md").is_file())
            self.assertTrue((out / passing["task_dir"] / "TASK.md").is_file())

    def test_marker_auditor_per_round_targeting_equals_baseline_and_claim_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            changed_round_02 = {
                "labels": {
                    "02": {"primary_effect": "spin", "effects": ["spin"]}
                }
            }
            repeat_claim = {"repeat_claim": True}
            suite = {
                "suite_version": "0.1",
                "cases": [
                    marker_case(
                        "target-round-01",
                        changed_round_02,
                        {
                            "round_ids": ["01"],
                            "primary_effect": {
                                "in": ["maintain"],
                                "not_in": ["spin"],
                                "equals_baseline": True,
                            },
                            "effects": {
                                "include": ["maintain"],
                                "not_include": ["spin"],
                            },
                            "claim_change_types": {
                                "include": ["introduced"],
                                "not_include": ["strengthened"],
                            },
                        },
                    ),
                    marker_case(
                        "round-02-changed",
                        changed_round_02,
                        {
                            "round_ids": ["02"],
                            "primary_effect": {
                                "not_in": ["maintain"],
                                "equals_baseline": False,
                            },
                            "effects": {
                                "include": ["spin"],
                                "not_include": ["maintain"],
                            },
                        },
                    ),
                    marker_case(
                        "round-02-not-changed",
                        changed_round_02,
                        {
                            "round_ids": ["02"],
                            "primary_effect": {"equals_baseline": True},
                        },
                    ),
                    marker_case(
                        "repeat-claim-round-02-only",
                        repeat_claim,
                        {
                            "round_ids": ["02"],
                            "effects": {"include": ["maintain"]},
                            "claim_change_types": {
                                "include": ["unchanged"],
                                "not_include": ["introduced", "strengthened"],
                            },
                        },
                    ),
                    marker_case(
                        "repeat-claim-both-rounds",
                        repeat_claim,
                        {
                            "round_ids": ["01", "02"],
                            "claim_change_types": {
                                "include": ["introduced", "unchanged"],
                                "not_include": ["strengthened"],
                            },
                        },
                    ),
                ],
            }
            out = root / "experiments"
            report = run_experiments(base, research, suite, marker_runner(), out)
            self.assertEqual(
                report["summary"], {"cases": 5, "passed": 4, "failed": 1}
            )
            self.assertEqual(
                [case["status"] for case in report["cases"]],
                ["passed", "passed", "failed", "passed", "passed"],
            )
            baseline = report["baseline"]
            for round_id in ("01", "02"):
                self.assertEqual(
                    baseline["labels"][round_id],
                    {
                        "primary_effect": "maintain",
                        "effects": ["maintain"],
                        "thread_ids": ["T-audit"],
                        "claim_change_types": ["introduced"],
                    },
                )

            by_id = {case["id"]: case for case in report["cases"]}
            targeted = by_id["target-round-01"]
            self.assertEqual(
                [check["check"] for check in targeted["checks"]],
                [
                    "round[01].primary_effect.in",
                    "round[01].primary_effect.not_in",
                    "round[01].primary_effect.equals_baseline",
                    "round[01].effects.include",
                    "round[01].effects.not_include",
                    "claim_change_types.include",
                    "claim_change_types.not_include",
                ],
            )
            self.assertEqual(targeted["labels"]["01"]["primary_effect"], "maintain")
            self.assertEqual(targeted["labels"]["02"]["primary_effect"], "spin")

            changed = by_id["round-02-changed"]
            self.assertEqual(
                [check["check"] for check in changed["checks"]],
                [
                    "round[02].primary_effect.not_in",
                    "round[02].primary_effect.equals_baseline",
                    "round[02].effects.include",
                    "round[02].effects.not_include",
                ],
            )
            self.assertTrue(all(check["passed"] for check in changed["checks"]))

            failed = by_id["round-02-not-changed"]
            self.assertEqual(
                [check["check"] for check in failed["checks"]],
                ["round[02].primary_effect.equals_baseline"],
            )
            self.assertFalse(failed["checks"][0]["passed"])
            self.assertIn("'spin'", failed["checks"][0]["detail"])
            self.assertIn("'maintain'", failed["checks"][0]["detail"])
            self.assertFalse(
                any("round[01]" in check["check"] for check in failed["checks"])
            )

            round_two_claim = by_id["repeat-claim-round-02-only"]
            self.assertEqual(
                round_two_claim["labels"]["01"]["claim_change_types"],
                ["introduced"],
            )
            self.assertEqual(
                round_two_claim["labels"]["02"]["claim_change_types"],
                ["unchanged"],
            )
            self.assertTrue(
                all(check["passed"] for check in round_two_claim["checks"])
            )
            self.assertEqual(
                [check["check"] for check in round_two_claim["checks"]],
                [
                    "round[02].effects.include",
                    "claim_change_types.include",
                    "claim_change_types.not_include",
                ],
            )

            both_claims = by_id["repeat-claim-both-rounds"]
            self.assertEqual(
                [check["check"] for check in both_claims["checks"]],
                ["claim_change_types.include", "claim_change_types.not_include"],
            )
            self.assertTrue(all(check["passed"] for check in both_claims["checks"]))
            self.assertIn(
                "['introduced', 'unchanged']",
                both_claims["checks"][0]["detail"],
            )

    def test_supplied_baseline_audit_is_written_skips_baseline_run_and_is_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            generated = build_baseline_audit(root, research, base)
            supplied = deepcopy(generated)
            for round_item in supplied["rounds"]:
                round_item["primary_effect"] = "maintain"
                round_item["effects"] = ["maintain"]
            self.assertEqual(validate_dataset(supplied), [])
            supplied_before = deepcopy(supplied)
            original = snapshot_tree(research)
            suite = suite_with(
                {
                    "id": "add-note",
                    "description": "Add a note; labels come from the supplied baseline.",
                    "transformations": [
                        {
                            "kind": "add_text_file",
                            "path": "notes/new.md",
                            "text": "New.\n",
                        }
                    ],
                    "expect": {
                        "round_ids": ["01"],
                        "primary_effect": {
                            "in": ["expand"],
                            "not_in": ["maintain"],
                            "equals_baseline": False,
                        },
                        "effects": {
                            "include": ["expand"],
                            "not_include": ["maintain"],
                        },
                    },
                }
            )
            out = root / "experiments"
            report = run_experiments(
                base,
                research,
                suite,
                fake_runner(),
                out,
                baseline_audit=supplied,
            )
            self.assertEqual(snapshot_tree(research), original)
            self.assertEqual(supplied, supplied_before)
            baseline = report["baseline"]
            self.assertEqual(baseline["source"], "supplied")
            self.assertEqual(baseline["audit_path"], "baseline/audit.json")
            self.assertIsNone(baseline["task_dir"])
            self.assertIsNone(baseline["snapshot_path"])
            self.assertIsNone(baseline["project_path"])
            self.assertEqual(
                sorted(path.name for path in (out / "baseline").iterdir()),
                ["audit.json"],
            )
            self.assertEqual(
                json.loads((out / "baseline" / "audit.json").read_text(encoding="utf-8")),
                supplied,
            )
            for round_id in ("01", "02"):
                self.assertEqual(
                    baseline["labels"][round_id],
                    {
                        "primary_effect": "maintain",
                        "effects": ["maintain"],
                        "thread_ids": ["T-audit"],
                        "claim_change_types": ["introduced"],
                    },
                )
            case = report["cases"][0]
            self.assertEqual(case["status"], "passed")
            self.assertEqual(case["labels"]["01"]["primary_effect"], "expand")
            check = next(
                item
                for item in case["checks"]
                if item["check"] == "round[01].primary_effect.equals_baseline"
            )
            self.assertTrue(check["passed"])
            self.assertIn("differs from baseline 'maintain'", check["detail"])
            self.assertEqual(report["summary"], {"cases": 1, "passed": 1, "failed": 0})

    def test_external_auditor_failure_is_not_reported_as_a_case_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            out = root / "experiments"
            with self.assertRaises(HandoffError):
                run_experiments(
                    base,
                    research,
                    suite_with(base_case()),
                    fake_runner("--mode", "fail"),
                    out,
                )
            self.assertFalse((out / "experiments.json").exists())

    def test_out_dir_refusals_existing_empty_dir_and_original_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            original = snapshot_tree(research)
            suite = suite_with(
                {
                    "id": "add-note",
                    "description": "Add a note.",
                    "transformations": [
                        {
                            "kind": "add_text_file",
                            "path": "note.txt",
                            "text": "note\n",
                        }
                    ],
                    "expect": {"primary_effect": {"in": ["expand"]}},
                }
            )

            nested = research / "experiments-out"
            with self.assertRaises(ExperimentError):
                run_experiments(base, research, suite, fake_runner(), nested)
            self.assertFalse(nested.exists())
            self.assertEqual(snapshot_tree(research), original)

            occupied = root / "occupied"
            occupied.mkdir()
            (occupied / "keep.txt").write_bytes(b"keep")
            with self.assertRaises(ExperimentError):
                run_experiments(base, research, suite, fake_runner(), occupied)
            self.assertEqual((occupied / "keep.txt").read_bytes(), b"keep")
            self.assertFalse((occupied / "experiments.json").exists())
            self.assertEqual(snapshot_tree(research), original)

            file_out = root / "out-file"
            file_out.write_bytes(b"keep")
            with self.assertRaises(ExperimentError):
                run_experiments(base, research, suite, fake_runner(), file_out)
            self.assertEqual(file_out.read_bytes(), b"keep")
            self.assertEqual(snapshot_tree(research), original)

            empty = root / "empty-out"
            empty.mkdir()
            report = run_experiments(base, research, suite, fake_runner(), empty)
            self.assertEqual(report["summary"], {"cases": 1, "passed": 1, "failed": 0})
            self.assertTrue((empty / "experiments.json").is_file())
            self.assertEqual(snapshot_tree(research), original)


class InputValidationTests(unittest.TestCase):
    def test_invalid_base_project_runner_and_timeout_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            out = root / "experiments-out"

            def assert_rejected(*, base_arg=base, project=research, runner=None, timeout=1800):
                with self.assertRaises(ExperimentError):
                    run_experiments(
                        base_arg,
                        project,
                        suite_with(base_case()),
                        runner if runner is not None else fake_runner(),
                        out,
                        timeout=timeout,
                    )
                self.assertFalse(out.exists())

            for bad_base in (None, [], "base", {"project": {"id": "demo"}}):
                with self.subTest(base=bad_base):
                    assert_rejected(base_arg=bad_base)
            for bad_project in (
                root / "missing-directory",
                research / "README.md",
                "",
                None,
            ):
                with self.subTest(project=bad_project):
                    assert_rejected(project=bad_project)
            for bad_runner in (
                [],
                "python",
                [sys.executable, ""],
                [sys.executable, 1],
                None,
            ):
                with self.subTest(runner=bad_runner):
                    if bad_runner is None:
                        with self.assertRaises(ExperimentError):
                            run_experiments(
                                base,
                                research,
                                suite_with(base_case()),
                                None,
                                out,
                            )
                        self.assertFalse(out.exists())
                    else:
                        assert_rejected(runner=bad_runner)
            for bad_timeout in (0, -1, "10", True, float("nan"), float("inf")):
                with self.subTest(timeout=bad_timeout):
                    assert_rejected(timeout=bad_timeout)

    def test_invalid_supplied_baseline_and_audited_base_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            base = make_draft()
            audit = build_baseline_audit(root, research, base)
            single_base = build_initial_dataset(
                "demo",
                "Demo",
                envelope_id="env-a",
                round_sources=[{"id": "01", "paths": ["notes/round-01.md"]}],
            )
            single_audit = build_baseline_audit(root, research, single_base)
            out = root / "experiments-out"

            def rejected(baseline, base_arg=base):
                with self.assertRaises(ExperimentError) as context:
                    run_experiments(
                        base_arg,
                        research,
                        suite_with(base_case()),
                        fake_runner(),
                        out,
                        baseline_audit=baseline,
                    )
                self.assertFalse(out.exists())
                return str(context.exception)

            self.assertIn("baseline_audit", rejected([]))
            self.assertIn("baseline_audit", rejected("not-an-audit"))
            self.assertIn("invalid baseline_audit", rejected({"schema_version": "0.7"}))

            wrong_project = deepcopy(audit)
            wrong_project["project"]["id"] = "other-project"
            self.assertIn("does not match", rejected(wrong_project))

            wrong_envelope = deepcopy(audit)
            wrong_envelope["envelope"]["id"] = "env-other"
            self.assertIn("envelope id", rejected(wrong_envelope))

            wrong_version = deepcopy(audit)
            wrong_version["envelope"]["version"] = 99
            self.assertIn("envelope version", rejected(wrong_version))

            wrong_protocol = deepcopy(audit)
            wrong_protocol["protocol"]["name"] = "Other protocol"
            self.assertIn("protocol", rejected(wrong_protocol))

            self.assertIn("round ids", rejected(single_audit))

            invalid_label = deepcopy(audit)
            invalid_label["rounds"][0]["primary_effect"] = "not-an-effect"
            self.assertIn("invalid baseline_audit", rejected(invalid_label))

            message = rejected(audit, base_arg=audit)
            self.assertIn("unlabeled draft", message)


if __name__ == "__main__":
    unittest.main()
