import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roundweft import material as material_module
from roundweft.material import (
    ALL_CATEGORIES,
    AUTO_FULL_MAX_BYTES,
    AUTO_FULL_MAX_FILES,
    DEFAULT_PROFILE,
    MATERIAL_SCOPE_VERSION,
    PROFILES,
    REQUIRED_REASON,
    RESEARCH_BUDGET_BYTES,
    RESEARCH_INCLUDED_CATEGORIES,
    RESEARCH_INDEX_ONLY_CATEGORIES,
    RESEARCH_MAX_FILE_BYTES,
    MaterialScopeError,
    classify_material,
    normalize_profile,
    normalize_required_paths,
    select_material,
    validate_limits,
)

SCOPE_KEYS = {
    "version",
    "profile_requested",
    "profile_used",
    "reason",
    "candidate_files",
    "candidate_bytes",
    "selected_files",
    "selected_bytes",
    "indexed_count",
    "indexed_files_count",
    "indexed_bytes",
    "indexed_files",
    "forced_files",
    "forced_count",
    "forced_bytes",
    "required_paths",
    "required_files",
    "required_count",
    "required_bytes",
    "required_reason",
    "limits",
    "budget_used_bytes",
    "budget_exceeded",
    "category_counts",
    "handoff",
    "notes",
    "warnings",
}

INDEXED_KEYS = {"path", "size", "category", "reason", "mtime_ns"}

# A project containing every category.  Sizes are small so tests can exercise
# custom limits and budgets without writing large files.
MATERIAL_FILES = {
    "README.md": b"# Readme\n",
    "notes/round-01.md": b"Round one\n",
    "analysis.py": b"print('analysis')\n",
    "config.yml": b"seed: 1\n",
    "results/table.csv": b"x,y\n1,2\n",
    "results/large.csv": b"L" * 60,
    "results/results.xlsx": b"PK\x03\x04" + b"x" * 20,
    "figures/plot.png": b"\x89PNG\r\n\x1a\n" + b"p" * 12,
    "paper.pdf": b"%PDF-1.4\n",
    "data/raw.bin": b"R" * 100,
    "data/archive.zip": b"Z" * 60,
    "data/talk.mp4": b"M" * 40,
    "data/tool.exe": b"E" * 30,
    "misc/blob.xyz": b"U" * 20,
    "private/notes.md": b"private notes\n",
    "private/raw.dat": b"P" * 50,
}

RESEARCH_SELECTED = sorted(
    [
        "README.md",
        "notes/round-01.md",
        "analysis.py",
        "config.yml",
        "results/table.csv",
        "results/large.csv",
        "results/results.xlsx",
        "figures/plot.png",
        "paper.pdf",
        "private/notes.md",
    ]
)

RESEARCH_INDEXED = sorted(
    [
        "data/raw.bin",
        "data/archive.zip",
        "data/talk.mp4",
        "data/tool.exe",
        "misc/blob.xyz",
        "private/raw.dat",
    ]
)


def write_bytes_tree(root: Path, files: dict[str, bytes]) -> None:
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


class ScopeAssertionsMixin:
    def assert_scope_invariants(
        self, scope: dict, selected: list[str], project: Path | None = None
    ) -> None:
        self.assertEqual(set(scope), SCOPE_KEYS)
        self.assertEqual(scope["version"], MATERIAL_SCOPE_VERSION)
        self.assertIn(scope["profile_requested"], PROFILES)
        self.assertIn(scope["profile_used"], ("full", "research"))
        self.assertIsInstance(scope["reason"], str)
        self.assertTrue(scope["reason"])
        self.assertEqual(
            scope["candidate_files"],
            scope["selected_files"] + scope["indexed_count"],
        )
        self.assertEqual(
            scope["candidate_bytes"],
            scope["selected_bytes"] + scope["indexed_bytes"],
        )
        self.assertEqual(scope["selected_files"], len(selected))
        self.assertEqual(scope["indexed_count"], len(scope["indexed_files"]))
        self.assertEqual(
            scope["indexed_files_count"], scope["indexed_count"]
        )
        self.assertEqual(
            scope["indexed_bytes"],
            sum(item["size"] for item in scope["indexed_files"]),
        )
        self.assertEqual(scope["forced_count"], len(scope["forced_files"]))
        self.assertEqual(scope["required_count"], len(scope["required_files"]))
        self.assertEqual(scope["required_count"], len(scope["required_files"]))
        self.assertEqual(scope["required_reason"], REQUIRED_REASON)
        # No file can be both selected and indexed.
        indexed_paths = [item["path"] for item in scope["indexed_files"]]
        self.assertEqual(indexed_paths, sorted(indexed_paths))
        self.assertFalse(set(indexed_paths) & set(selected))
        self.assertEqual(len(indexed_paths), len(set(indexed_paths)))
        # Category counts add up to the scope totals.
        self.assertEqual(set(scope["category_counts"]), set(ALL_CATEGORIES))
        for stats in scope["category_counts"].values():
            self.assertEqual(
                set(stats),
                {
                    "candidate_files",
                    "candidate_bytes",
                    "selected_files",
                    "selected_bytes",
                    "indexed_count",
                    "indexed_bytes",
                },
            )
            self.assertEqual(
                stats["candidate_files"], stats["selected_files"] + stats["indexed_count"]
            )
            self.assertEqual(
                stats["candidate_bytes"], stats["selected_bytes"] + stats["indexed_bytes"]
            )
        for key in (
            "candidate_files",
            "candidate_bytes",
            "selected_files",
            "selected_bytes",
            "indexed_count",
            "indexed_bytes",
        ):
            self.assertEqual(
                sum(stats[key] for stats in scope["category_counts"].values()),
                scope[key],
                key,
            )
        # Indexed metadata is traceable and never carries content.
        for item in scope["indexed_files"]:
            self.assertEqual(set(item), INDEXED_KEYS)
            self.assertGreaterEqual(item["size"], 0)
            self.assertIn(item["category"], ALL_CATEGORIES)
            self.assertIsInstance(item["reason"], str)
            self.assertTrue(item["reason"])
            self.assertIsInstance(item["mtime_ns"], int)
            if project is not None:
                self.assertEqual(
                    item["mtime_ns"],
                    os.stat(project / item["path"]).st_mtime_ns,
                )
                self.assertEqual(item["size"], (project / item["path"]).stat().st_size)
        # Handoff safety: the agent only sees selected files.
        self.assertEqual(scope["handoff"]["agent_visible"], "selected_files_only")
        self.assertIs(scope["handoff"]["selected_files_in_snapshot"], True)
        self.assertIs(scope["handoff"]["indexed_files_in_snapshot"], False)
        self.assertIs(scope["handoff"]["indexed_files_visible_to_agent"], False)
        self.assertTrue(scope["handoff"]["note"])
        # Human-readable notes/warnings about indexed material.
        if scope["indexed_count"]:
            self.assertEqual(len(scope["warnings"]), 1)
            self.assertIn("index-only", scope["warnings"][0])
            self.assertIn(str(scope["indexed_count"]), scope["warnings"][0])
            self.assertTrue(any("Indexed-only material" in note for note in scope["notes"]))
        else:
            self.assertEqual(scope["warnings"], [])
        # Limits block shape.
        self.assertEqual(
            set(scope["limits"]),
            {
                "max_file_bytes",
                "budget_bytes",
                "auto_full_max_files",
                "auto_full_max_bytes",
            },
        )
        # JSON-safe and free of absolute paths.
        text = json.dumps(scope, ensure_ascii=False)
        if project is not None:
            self.assertNotIn(str(project), text)
            self.assertNotIn(str(project.resolve()), text)
        self.assertEqual(json.loads(json.dumps(scope, ensure_ascii=False)), scope)


class ConstantsAndClassificationTests(unittest.TestCase):
    def test_exported_defaults_document_the_policy(self):
        self.assertEqual(PROFILES, ("full", "research", "auto"))
        self.assertEqual(DEFAULT_PROFILE, "full")
        self.assertEqual(MATERIAL_SCOPE_VERSION, "1.0")
        self.assertEqual(RESEARCH_MAX_FILE_BYTES, 25 * 1024 * 1024)
        self.assertEqual(RESEARCH_BUDGET_BYTES, 256 * 1024 * 1024)
        self.assertEqual(AUTO_FULL_MAX_FILES, 2000)
        self.assertEqual(AUTO_FULL_MAX_BYTES, 256 * 1024 * 1024)
        self.assertEqual(
            RESEARCH_INCLUDED_CATEGORIES,
            ("research_record", "code", "config", "result_table", "figure"),
        )
        self.assertEqual(
            RESEARCH_INDEX_ONLY_CATEGORIES,
            ("archive", "media", "raw", "binary", "unknown"),
        )
        self.assertFalse(
            set(RESEARCH_INCLUDED_CATEGORIES) & set(RESEARCH_INDEX_ONLY_CATEGORIES)
        )
        self.assertEqual(
            ALL_CATEGORIES,
            RESEARCH_INCLUDED_CATEGORIES + RESEARCH_INDEX_ONLY_CATEGORIES,
        )

    def test_classification_table_covers_every_category(self):
        cases = {
            "research_record": [
                "README.md",
                "notes/round-01.md",
                "paper.tex",
                "refs.bib",
                "report.docx",
                "slides.pptx",
                "paper.pdf",
                "index.html",
                "README",
                "LICENSE",
                "CHANGELOG.md",
                "private/notes.md",
            ],
            "code": [
                "analysis.py",
                "scripts/run.R",
                "model.do",
                "notebook.ipynb",
                "analysis.qmd",
                "Notebook.Rmd",
                "query.sql",
                "main.go",
                "app.ts",
                "run.sh",
                "replication.do",
            ],
            "config": [
                "config.yml",
                "settings.json",
                "pyproject.toml",
                "requirements.txt",
                "requirements-dev.txt",
                "constraints.txt",
                "Makefile",
                "Dockerfile",
                "Dockerfile.prod",
                "CMakeLists.txt",
                "go.mod",
                "environment.yml",
                ".gitignore",
                ".github/workflows/ci.yml",
                "package.json",
            ],
            "result_table": [
                "results/table.csv",
                "results/results.xlsx",
                "data.tsv",
                "panel.dta",
                "survey.sav",
                "results.parquet",
                "results.jsonl",
                "data.rds",
                "DATA.CSV",
            ],
            "figure": [
                "figures/plot.png",
                "fig.svg",
                "scan.jpg",
                "plot.tiff",
                "photo.webp",
            ],
            "archive": [
                "data/archive.zip",
                "raw.tar.gz",
                "bundle.7z",
                "package.whl",
                "data.tar",
            ],
            "media": [
                "data/talk.mp4",
                "clip.mov",
                "audio.mp3",
                "sound.wav",
                "video.webm",
            ],
            "raw": [
                "data/raw.bin",
                "chunk.dat",
                "model.h5",
                "arrays.npy",
                "checkpoint.pt",
                "store.sqlite",
                "private/raw.dat",
                "model.pkl",
            ],
            "binary": [
                "data/tool.exe",
                "lib.so",
                "app.jar",
                "module.pyd",
                "setup.msi",
            ],
            "unknown": [
                "misc/blob.xyz",
                "notes.log",
                "data.abc",
                "noextension",
                "README.unknown",
            ],
        }
        self.assertEqual(set(cases), set(ALL_CATEGORIES))
        for category, names in cases.items():
            for name in names:
                self.assertEqual(classify_material(name), category, name)

    def test_classification_ignores_directory_names_and_is_case_insensitive(self):
        self.assertEqual(classify_material("data/final.csv"), "result_table")
        self.assertEqual(classify_material("notes/final.CSV"), "result_table")
        self.assertEqual(classify_material("Archives/REPORT.PDF"), "research_record")
        self.assertEqual(classify_material("tools/BUILD.EXE"), "binary")
        self.assertEqual(classify_material("data\\raw.bin"), "raw")
        # A sensitive name is not special to classification; the sensitive
        # exclusion layer removes it before material selection sees it.
        self.assertEqual(classify_material(".env"), "unknown")


class OptionValidationTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.project = self.root / "project"
        self.project.mkdir()

    def test_normalize_profile_accepts_supported_names_and_rejects_others(self):
        self.assertEqual(normalize_profile(None), "full")
        self.assertEqual(normalize_profile("full"), "full")
        self.assertEqual(normalize_profile("research"), "research")
        self.assertEqual(normalize_profile("auto"), "auto")
        self.assertEqual(normalize_profile(" AUTO "), "auto")
        for bad in ("bogus", "", " ", "FULLISH", 123, ["full"], True):
            with self.assertRaises(MaterialScopeError):
                normalize_profile(bad)

    def test_validate_limits_requires_positive_integers(self):
        self.assertEqual(validate_limits(), (None, None))
        self.assertEqual(validate_limits(10, 20), (10, 20))
        self.assertEqual(validate_limits(None, 5), (None, 5))
        for arguments in ((0, None), (-1, None), (None, 0), (None, -5),
                          ("10", None), (1.5, None), (True, None), (None, False)):
            with self.assertRaises(MaterialScopeError):
                validate_limits(*arguments)

    def test_normalize_required_paths_file_directory_root_and_absolute(self):
        (self.project / "notes").mkdir()
        (self.project / "data").mkdir()
        self.assertEqual(
            normalize_required_paths(
                self.project,
                ("notes/", "./notes", "data/raw.bin", "notes", "notes\\deep"),
            ),
            ["data/raw.bin", "notes", "notes/deep"],
        )
        self.assertEqual(normalize_required_paths(self.project, ("notes",)), ["notes"])
        self.assertEqual(normalize_required_paths(self.project, (".",)), ["."])
        self.assertEqual(
            normalize_required_paths(self.project, (str(self.project),)), ["."]
        )
        self.assertEqual(
            normalize_required_paths(
                self.project, (str(self.project / "data" / "raw.bin"),)
            ),
            ["data/raw.bin"],
        )
        self.assertEqual(normalize_required_paths(self.project, ()), [])
        self.assertEqual(normalize_required_paths(self.project, None), [])
        for bad in (
            "notes",
            ["notes", ""],
            ["notes", 3],
            [Path("notes")],
            [str(self.root / "outside")],
            [str(self.root)],
            ["../outside"],
        ):
            with self.assertRaises(MaterialScopeError, msg=repr(bad)):
                normalize_required_paths(self.project, bad)

    def test_select_material_rejects_unsafe_or_non_regular_candidates(self):
        write_bytes_tree(self.project, {"ok.csv": b"x\n"})
        (self.project / "adir").mkdir()
        for bad in ("../escape.csv", "/abs.csv", "C:/abs.csv", "", ".", "a/../b.csv"):
            with self.assertRaises(MaterialScopeError, msg=bad):
                select_material(self.project, [bad], profile="research")
        with self.assertRaises(MaterialScopeError):
            select_material(self.project, ["missing.csv"], profile="research")
        with self.assertRaises(MaterialScopeError):
            select_material(self.project, ["adir"], profile="research")
        with self.assertRaises(MaterialScopeError):
            select_material(self.project, [123], profile="research")  # type: ignore[list-item]
        with self.assertRaises(MaterialScopeError):
            select_material(self.project, ["ok.csv"], include="*.csv")
        with self.assertRaises(MaterialScopeError):
            select_material(self.project, ["ok.csv"], required_paths="ok.csv")


class SelectionProfileTests(ScopeAssertionsMixin, unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        write_bytes_tree(self.project, MATERIAL_FILES)
        self.all_candidates = sorted(MATERIAL_FILES)

    def test_research_profile_selects_small_evidence_and_indexes_bulk(self):
        selected, scope = select_material(
            self.project, list(reversed(self.all_candidates)), profile="research"
        )
        self.assertEqual(selected, RESEARCH_SELECTED)
        self.assertEqual(
            [item["path"] for item in scope["indexed_files"]], RESEARCH_INDEXED
        )
        self.assert_scope_invariants(scope, selected, self.project)
        self.assertEqual(scope["profile_requested"], "research")
        self.assertEqual(scope["profile_used"], "research")
        self.assertEqual(scope["candidate_files"], len(MATERIAL_FILES))
        self.assertEqual(
            scope["candidate_bytes"], sum(len(v) for v in MATERIAL_FILES.values())
        )
        self.assertEqual(scope["selected_files"], len(RESEARCH_SELECTED))
        self.assertEqual(scope["indexed_count"], len(RESEARCH_INDEXED))
        self.assertEqual(
            scope["selected_bytes"], sum(len(MATERIAL_FILES[p]) for p in RESEARCH_SELECTED)
        )
        self.assertEqual(scope["indexed_bytes"], 300)
        self.assertEqual(scope["forced_files"], [])
        self.assertEqual(scope["required_files"], [])
        self.assertEqual(scope["required_paths"], [])
        self.assertEqual(scope["budget_used_bytes"], scope["selected_bytes"])
        self.assertIs(scope["budget_exceeded"], False)
        self.assertEqual(scope["limits"]["max_file_bytes"], RESEARCH_MAX_FILE_BYTES)
        self.assertEqual(scope["limits"]["budget_bytes"], RESEARCH_BUDGET_BYTES)
        self.assertEqual(scope["limits"]["auto_full_max_files"], AUTO_FULL_MAX_FILES)
        self.assertEqual(scope["limits"]["auto_full_max_bytes"], AUTO_FULL_MAX_BYTES)
        # Research evidence explicitly mentioned by the review: small CSV, PY,
        # and XLSX files must be selected by the research profile.
        for evidence in (
            "results/table.csv",
            "analysis.py",
            "results/results.xlsx",
        ):
            self.assertIn(evidence, selected)
        # Bulk/raw/archive/media/binary/unknown categories are index-only, with
        # the category recorded and a machine-readable reason prefix.
        reasons = {
            item["path"]: (item["category"], item["reason"])
            for item in scope["indexed_files"]
        }
        self.assertTrue(reasons["data/archive.zip"][1].startswith("category_index_only:"))
        self.assertEqual(reasons["data/talk.mp4"][0], "media")
        self.assertEqual(reasons["data/tool.exe"][0], "binary")
        self.assertEqual(reasons["misc/blob.xyz"][0], "unknown")
        self.assertEqual(reasons["private/raw.dat"][0], "raw")
        # Category counts show where the material is.
        counts = scope["category_counts"]
        self.assertEqual(counts["research_record"]["selected_files"], 4)
        self.assertEqual(counts["result_table"]["selected_files"], 3)
        self.assertEqual(counts["archive"]["indexed_count"], 1)
        self.assertEqual(counts["raw"]["indexed_count"], 2)
        self.assertEqual(counts["unknown"]["selected_files"], 0)

    def test_full_profile_selects_every_candidate_and_never_indexes(self):
        selected, scope = select_material(
            self.project, self.all_candidates, profile="full"
        )
        self.assertEqual(selected, self.all_candidates)
        self.assert_scope_invariants(scope, selected, self.project)
        self.assertEqual(scope["profile_requested"], "full")
        self.assertEqual(scope["profile_used"], "full")
        self.assertEqual(scope["indexed_count"], 0)
        self.assertEqual(scope["indexed_bytes"], 0)
        self.assertEqual(scope["indexed_files"], [])
        self.assertEqual(scope["selected_files"], len(MATERIAL_FILES))
        self.assertIsNone(scope["limits"]["max_file_bytes"])
        self.assertIsNone(scope["limits"]["budget_bytes"])
        self.assertIn("profile 'full' requested", scope["reason"])
        self.assertEqual(scope["warnings"], [])

    def test_research_default_limits_are_read_at_call_time(self):
        with mock.patch.object(material_module, "RESEARCH_MAX_FILE_BYTES", 50), mock.patch.object(
            material_module, "RESEARCH_BUDGET_BYTES", 10_000
        ):
            selected, scope = select_material(
                self.project, self.all_candidates, profile="research"
            )
        self.assertEqual(scope["limits"]["max_file_bytes"], 50)
        self.assertEqual(scope["limits"]["budget_bytes"], 10_000)
        # results/large.csv (60 bytes) is over the 50-byte per-file limit.
        self.assertNotIn("results/large.csv", selected)
        indexed = {item["path"]: item["reason"] for item in scope["indexed_files"]}
        self.assertIn("results/large.csv", indexed)
        self.assertTrue(indexed["results/large.csv"].startswith("per_file_limit:"))
        self.assertIn("60 bytes", indexed["results/large.csv"])
        self.assertIn("50-byte", indexed["results/large.csv"])
        self.assert_scope_invariants(scope, selected, self.project)

    def test_explicit_limits_override_research_defaults(self):
        selected, scope = select_material(
            self.project,
            self.all_candidates,
            profile="research",
            max_file_bytes=1_000,
            budget_bytes=1_200,
        )
        self.assertEqual(scope["limits"]["max_file_bytes"], 1_000)
        self.assertEqual(scope["limits"]["budget_bytes"], 1_200)
        self.assertEqual(scope["limits"]["auto_full_max_files"], AUTO_FULL_MAX_FILES)
        # All research files fit inside 1200 bytes; the larger archive/raw
        # material is still index-only by category.
        self.assertEqual(selected, RESEARCH_SELECTED)
        self.assert_scope_invariants(scope, selected, self.project)

    def test_auto_selects_full_for_small_project_and_uses_additive_reason(self):
        selected, scope = select_material(
            self.project, self.all_candidates, profile="auto"
        )
        self.assertEqual(selected, self.all_candidates)
        self.assertEqual(scope["profile_requested"], "auto")
        self.assertEqual(scope["profile_used"], "full")
        self.assertIn("auto selected 'full'", scope["reason"])
        self.assertIn(str(len(MATERIAL_FILES)), scope["reason"])
        self.assert_scope_invariants(scope, selected, self.project)

    def test_auto_switches_to_research_on_file_count_threshold(self):
        with mock.patch.object(material_module, "AUTO_FULL_MAX_FILES", 15):
            # 16 candidates: exactly at the threshold would still be full.
            selected, scope = select_material(
                self.project, self.all_candidates, profile="auto"
            )
        self.assertEqual(scope["profile_used"], "research")
        self.assertIn("auto selected 'research'", scope["reason"])
        self.assertIn("candidate file(s) exceed", scope["reason"])
        self.assertEqual(selected, RESEARCH_SELECTED)
        self.assert_scope_invariants(scope, selected, self.project)
        # Boundary: equal to the threshold still selects full.
        boundary = self.root / "boundary"
        boundary.mkdir()
        write_bytes_tree(
            boundary, {"a.csv": b"a", "b.csv": b"b", "c.raw": b"c"}
        )
        with mock.patch.object(material_module, "AUTO_FULL_MAX_FILES", 3):
            selected, scope = select_material(
                boundary, ["a.csv", "b.csv", "c.raw"], profile="auto"
            )
        self.assertEqual(scope["profile_used"], "full")
        self.assertEqual(selected, ["a.csv", "b.csv", "c.raw"])

    def test_auto_switches_to_research_on_byte_threshold(self):
        total = sum(len(v) for v in MATERIAL_FILES.values())
        with mock.patch.object(material_module, "AUTO_FULL_MAX_BYTES", total - 1):
            selected, scope = select_material(
                self.project, self.all_candidates, profile="auto"
            )
        self.assertEqual(scope["profile_used"], "research")
        self.assertIn("candidate byte(s) exceed", scope["reason"])
        self.assertEqual(selected, RESEARCH_SELECTED)
        self.assert_scope_invariants(scope, selected, self.project)
        # Boundary: exactly at the byte threshold selects full.
        with mock.patch.object(material_module, "AUTO_FULL_MAX_BYTES", total):
            selected, scope = select_material(
                self.project, self.all_candidates, profile="auto"
            )
        self.assertEqual(scope["profile_used"], "full")
        self.assertEqual(selected, self.all_candidates)

    def test_explicit_full_is_not_overridden_by_auto_thresholds(self):
        with mock.patch.object(material_module, "AUTO_FULL_MAX_FILES", 1):
            selected, scope = select_material(
                self.project, self.all_candidates, profile="full"
            )
        self.assertEqual(scope["profile_used"], "full")
        self.assertEqual(selected, self.all_candidates)
        self.assertEqual(scope["indexed_count"], 0)

    def test_research_include_patterns_force_matching_files_only(self):
        include = ("data/archive.zip", "data/raw.bin", "missing/file.bin")
        selected, scope = select_material(
            self.project, self.all_candidates, profile="research", include=include
        )
        # Forced files bypass the index-only category rule; normal research
        # material is still selected and the rest is still indexed.
        self.assertIn("data/archive.zip", selected)
        self.assertIn("data/raw.bin", selected)
        self.assertEqual(selected, sorted(RESEARCH_SELECTED + ["data/archive.zip", "data/raw.bin"]))
        self.assertEqual(scope["forced_files"], ["data/archive.zip", "data/raw.bin"])
        self.assertEqual(scope["forced_count"], 2)
        self.assertEqual(scope["forced_bytes"], 60 + 100)
        self.assertEqual(
            [item["path"] for item in scope["indexed_files"]],
            ["data/talk.mp4", "data/tool.exe", "misc/blob.xyz", "private/raw.dat"],
        )
        self.assertTrue(any("force-selected" in note for note in scope["notes"]))
        self.assert_scope_invariants(scope, selected, self.project)

    def test_include_force_bypasses_per_file_budget_and_takes_no_budget(self):
        files = {
            "a.csv": b"A" * 10,
            "b.csv": b"B" * 10,
            "forced.zip": b"Z" * 60,
            "required.raw": b"R" * 100,
        }
        project = self.root / "force"
        project.mkdir()
        write_bytes_tree(project, files)
        selected, scope = select_material(
            project,
            sorted(files),
            profile="research",
            include=("forced.zip",),
            required_paths=("required.raw",),
            budget_bytes=10,
        )
        self.assertEqual(selected, ["a.csv", "forced.zip", "required.raw"])
        # b.csv does not fit the remaining budget; forced/required files are
        # exempt and do not consume it.
        self.assertEqual(scope["forced_files"], ["forced.zip"])
        self.assertEqual(scope["forced_bytes"], 60)
        self.assertEqual(scope["required_files"], ["required.raw"])
        self.assertEqual(scope["required_bytes"], 100)
        self.assertEqual(scope["budget_used_bytes"], 10)
        self.assertEqual(scope["selected_bytes"], 10 + 60 + 100)
        self.assertIs(scope["budget_exceeded"], True)
        indexed = {item["path"]: item for item in scope["indexed_files"]}
        self.assertEqual(list(indexed), ["b.csv"])
        self.assertTrue(indexed["b.csv"]["reason"].startswith("budget_limit:"))
        self.assertIn("remaining 0-byte budget", indexed["b.csv"]["reason"])
        self.assert_scope_invariants(scope, selected, project)

    def test_required_paths_match_equal_or_under_path_with_segment_boundary(self):
        files = {
            "data/a.csv": b"a",
            "data/deep/b.bin": b"b" * 3,
            "database/c.csv": b"c" * 2,
            "datax/d.csv": b"d" * 2,
        }
        project = self.root / "required"
        project.mkdir()
        write_bytes_tree(project, files)
        selected, scope = select_material(
            project,
            sorted(files),
            profile="research",
            required_paths=("data",),
            budget_bytes=1,
        )
        self.assertEqual(selected, ["data/a.csv", "data/deep/b.bin"])
        self.assertEqual(scope["required_paths"], ["data"])
        self.assertEqual(scope["required_files"], ["data/a.csv", "data/deep/b.bin"])
        self.assertEqual(scope["required_count"], 2)
        self.assertEqual(scope["required_bytes"], 4)
        # "database" and "datax" do not lie under "data".
        self.assertEqual(
            [item["path"] for item in scope["indexed_files"]],
            ["database/c.csv", "datax/d.csv"],
        )
        # Both indexed files are over the one-byte budget (category alone would
        # also exclude database/c.csv as a table, but budget is what stops it).
        self.assertTrue(
            all(
                item["reason"].startswith("budget_limit:")
                for item in scope["indexed_files"]
            )
        )
        self.assert_scope_invariants(scope, selected, project)

    def test_required_dot_selects_every_candidate_even_over_budget(self):
        selected, scope = select_material(
            self.project,
            self.all_candidates,
            profile="research",
            required_paths=(".",),
            budget_bytes=1,
        )
        self.assertEqual(selected, self.all_candidates)
        self.assertEqual(scope["indexed_count"], 0)
        self.assertEqual(scope["required_paths"], ["."])
        self.assertEqual(scope["required_files"], self.all_candidates)
        self.assertEqual(
            scope["required_bytes"], sum(len(v) for v in MATERIAL_FILES.values())
        )
        self.assertEqual(scope["budget_used_bytes"], 0)
        self.assertIs(scope["budget_exceeded"], True)
        self.assertEqual(scope["warnings"], [])
        self.assert_scope_invariants(scope, selected, self.project)

    def test_required_paths_absolute_inside_root_are_recorded_relative(self):
        selected, scope = select_material(
            self.project,
            self.all_candidates,
            profile="research",
            required_paths=(str(self.project / "data" / "raw.bin"),),
            budget_bytes=1,
        )
        self.assertEqual(
            scope["required_paths"], ["data/raw.bin"]
        )
        self.assertEqual(scope["required_files"], ["data/raw.bin"])
        self.assertIn("data/raw.bin", selected)
        self.assertNotIn(str(self.project), json.dumps(scope, ensure_ascii=False))

    def test_budget_is_greedy_in_sorted_path_order(self):
        files = {"a.csv": b"A" * 10, "b.csv": b"B" * 15, "c.csv": b"C" * 5}
        project = self.root / "budget"
        project.mkdir()
        write_bytes_tree(project, files)
        selected, scope = select_material(
            project, sorted(files), profile="research", budget_bytes=20
        )
        # a.csv (10) fits; b.csv (15) does not fit the remaining 10; c.csv (5)
        # still fits the remaining budget.
        self.assertEqual(selected, ["a.csv", "c.csv"])
        self.assertEqual(scope["budget_used_bytes"], 15)
        self.assertEqual(scope["selected_bytes"], 15)
        self.assertIs(scope["budget_exceeded"], False)
        indexed = {item["path"]: item for item in scope["indexed_files"]}
        self.assertEqual(list(indexed), ["b.csv"])
        self.assertTrue(indexed["b.csv"]["reason"].startswith("budget_limit:"))
        self.assertIn("15 bytes", indexed["b.csv"]["reason"])
        self.assertIn("remaining 10-byte budget", indexed["b.csv"]["reason"])
        self.assertIn("used 10 bytes", indexed["b.csv"]["reason"])
        self.assert_scope_invariants(scope, selected, project)
        # Exactly exhausting the budget is allowed.
        selected, scope = select_material(
            project, sorted(files), profile="research", budget_bytes=15
        )
        self.assertEqual(selected, ["a.csv", "c.csv"])
        self.assertEqual(scope["budget_used_bytes"], 15)
        self.assertIs(scope["budget_exceeded"], False)

    def test_full_profile_with_explicit_limits_ignores_categories_but_honours_sizes(self):
        files = {
            "a.csv": b"A" * 10,
            "c.csv": b"C" * 6,
            "large.csv": b"L" * 60,
            "archive.zip": b"Z" * 10,
        }
        project = self.root / "full-limits"
        project.mkdir()
        write_bytes_tree(project, files)
        selected, scope = select_material(
            project,
            sorted(files),
            profile="full",
            max_file_bytes=50,
            budget_bytes=25,
        )
        # a.csv (10) and archive.zip (10) fit; c.csv (6) exceeds the remaining
        # 5 bytes; large.csv (60) exceeds the per-file limit; archive.zip is
        # selected because the full profile does not apply category rules.
        self.assertEqual(sorted(selected), ["a.csv", "archive.zip"])
        self.assertEqual(scope["limits"]["max_file_bytes"], 50)
        self.assertEqual(scope["limits"]["budget_bytes"], 25)
        self.assertEqual(scope["budget_used_bytes"], 20)
        self.assertIn("explicit per-file/budget limits apply", scope["reason"])
        indexed = {item["path"]: item for item in scope["indexed_files"]}
        self.assertEqual(set(indexed), {"c.csv", "large.csv"})
        self.assertTrue(indexed["c.csv"]["reason"].startswith("budget_limit:"))
        self.assertTrue(indexed["large.csv"]["reason"].startswith("per_file_limit:"))
        self.assertIn("archive.zip", selected)
        self.assert_scope_invariants(scope, selected, project)

    def test_per_file_limit_is_checked_before_budget(self):
        files = {"a.csv": b"A" * 10, "large.csv": b"L" * 60}
        project = self.root / "order"
        project.mkdir()
        write_bytes_tree(project, files)
        selected, scope = select_material(
            project,
            sorted(files),
            profile="research",
            max_file_bytes=50,
            budget_bytes=5,
        )
        self.assertEqual(selected, [])
        indexed = {item["path"]: item["reason"] for item in scope["indexed_files"]}
        self.assertTrue(indexed["a.csv"].startswith("budget_limit:"))
        self.assertTrue(indexed["large.csv"].startswith("per_file_limit:"))
        self.assertEqual(scope["budget_used_bytes"], 0)

    def test_selection_never_opens_or_reads_candidates(self):
        real_open = Path.open

        def forbidden_open(path_self, *args, **kwargs):
            raise AssertionError(f"material selection opened a candidate: {path_self}")

        with mock.patch.object(Path, "open", forbidden_open):
            selected, scope = select_material(
                self.project,
                self.all_candidates,
                profile="research",
                include=("data/archive.zip",),
                required_paths=("data/raw.bin",),
            )
        self.assertIn("data/archive.zip", selected)
        self.assertIn("data/raw.bin", selected)
        self.assertEqual(scope["indexed_count"], 4)
        self.assertTrue(callable(real_open))


if __name__ == "__main__":
    unittest.main()
