import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roundweft import material as material_module
from roundweft import pack as pack_module
from roundweft.pack import PackError, pack_project, verify_pack
from roundweft.safety import ScopeError, build_excludes, scan_scope

OLD_MANIFEST_KEYS = {
    "pack_version",
    "case_id",
    "algorithm",
    "file_count",
    "total_bytes",
    "contents_copied",
    "include",
    "exclude",
    "warnings",
    "files",
}

LEGACY_DEDUP_KEYS = {
    "enabled",
    "store_inside_project",
    "store_relative",
    "objects_new",
    "objects_reused",
    "unique_objects",
    "files_linked",
    "files_copied",
    "fallback",
    "fallback_reason",
}

DEDUP_COST_KEYS = {
    "hardlink_probe",
    "bytes_new",
    "bytes_reused",
    "bytes_linked",
    "bytes_copied",
    "bytes_written",
    "bytes_avoided",
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_tree(root: Path, files: dict[str, bytes]) -> None:
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def snapshot_files(bundle: Path) -> list[str]:
    root = bundle / "files"
    if not root.is_dir():
        return []
    return sorted(
        path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
    )


def store_files(store: Path) -> list[str]:
    if not store.exists():
        return []
    return sorted(
        path.relative_to(store).as_posix()
        for path in store.rglob("*")
        if path.is_file()
    )


DEFAULT_FILES = {
    "README.md": b"# Readme\n",
    "analysis.py": b"print('x')\n",
    "data.csv": b"x,y\n1,2\n",
    "notes/round-01.md": b"Round one\n",
    "archive.zip": b"Z" * 20,
    "node_modules/pkg/index.js": b"module.exports = 1\n",
    ".env": b"TOKEN=secret\n",
}

DEFAULT_SELECTED = sorted(
    ["README.md", "analysis.py", "data.csv", "notes/round-01.md", "archive.zip"]
)

PARITY_FILES = {
    "README.md": b"# Research\n",
    "notes/round-01.md": b"Round one\n",
    "analysis.py": b"print('analysis')\n",
    "results/table.csv": b"x,y\n1,2\n",
    "results/evidence.xlsx": b"PK\x03\x04" + b"e" * 20,
    "results/large.csv": b"L" * 30,
    "data/raw.bin": b"R" * 100,
    "data/archive.zip": b"Z" * 50,
    "data/small.csv": b"s" * 5,
    "private/raw.dat": b"P" * 40,
    "private/note.md": b"n" * 7,
    "notes/scratch.tmp": b"tmp\n",
    ".env": b"TOKEN=super-secret\n",
}

PARITY_SELECTED = sorted(
    [
        "README.md",
        "analysis.py",
        "data/raw.bin",
        "data/small.csv",
        "notes/round-01.md",
        "private/note.md",
        "results/evidence.xlsx",
        "results/large.csv",
        "results/table.csv",
    ]
)
PARITY_INDEXED = ["data/archive.zip", "private/raw.dat"]


class ScopeTestCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)

    def make_project(self, name: str, files: dict[str, bytes]) -> Path:
        project = self.root / name
        project.mkdir()
        write_tree(project, files)
        return project

    def assert_scan_pack_parity(
        self,
        project: Path,
        out: str,
        **kwargs: object,
    ) -> tuple[dict, dict]:
        """Run scan_scope and pack_project with identical options and compare."""
        scan = scan_scope(project, **kwargs)
        manifest = pack_project(project, self.root / out, **kwargs)
        self.assertEqual(
            [entry["path"] for entry in manifest["files"]], scan["included_files"]
        )
        self.assertEqual(manifest["file_count"], scan["total_files"])
        self.assertEqual(manifest["total_bytes"], scan["total_bytes"])
        self.assertEqual(manifest["exclude"], scan["exclude"])
        self.assertEqual(manifest["warnings"], scan["warnings"])
        self.assertEqual(manifest["material_scope"], scan["material_scope"])
        self.assertEqual(manifest["material_scope"]["selected_files"], manifest["file_count"])
        self.assertEqual(manifest["material_scope"]["selected_bytes"], manifest["total_bytes"])
        self.assertEqual(snapshot_files(self.root / out), scan["included_files"])
        verify_pack(self.root / out)
        return scan, manifest


class DefaultAndFullScopeTests(ScopeTestCase):
    def test_default_pack_shape_is_unchanged_and_explicit_full_is_additive(self):
        project = self.make_project("project", DEFAULT_FILES)

        legacy = pack_project(project, self.root / "legacy")
        self.assertEqual(set(legacy), OLD_MANIFEST_KEYS)
        self.assertEqual([entry["path"] for entry in legacy["files"]], DEFAULT_SELECTED)
        self.assertEqual(legacy["file_count"], len(DEFAULT_SELECTED))
        self.assertEqual(
            legacy["total_bytes"], sum(len(DEFAULT_FILES[p]) for p in DEFAULT_SELECTED)
        )
        self.assertEqual(legacy["warnings"], [])
        self.assertNotIn("material_scope", legacy)
        verify_pack(self.root / "legacy")

        explicit = pack_project(project, self.root / "explicit-full", profile="full")
        self.assertEqual(set(explicit), OLD_MANIFEST_KEYS | {"material_scope"})
        self.assertEqual(
            [entry["path"] for entry in explicit["files"]], DEFAULT_SELECTED
        )
        self.assertEqual(explicit["file_count"], len(DEFAULT_SELECTED))
        self.assertEqual(explicit["total_bytes"], legacy["total_bytes"])
        self.assertEqual(explicit["warnings"], [])
        scope = explicit["material_scope"]
        self.assertEqual(scope["profile_requested"], "full")
        self.assertEqual(scope["profile_used"], "full")
        self.assertEqual(scope["candidate_files"], len(DEFAULT_SELECTED))
        self.assertEqual(scope["candidate_bytes"], legacy["total_bytes"])
        self.assertEqual(scope["selected_files"], len(DEFAULT_SELECTED))
        self.assertEqual(scope["indexed_count"], 0)
        self.assertEqual(scope["indexed_files"], [])
        self.assertEqual(scope["forced_files"], [])
        self.assertEqual(scope["required_files"], [])
        self.assertIsNone(scope["limits"]["max_file_bytes"])
        self.assertIsNone(scope["limits"]["budget_bytes"])
        self.assertEqual(scope["warnings"], [])
        verify_pack(self.root / "explicit-full")

        # scan_scope() defaults to the same full scope and adds material_scope
        # as additive data while preserving every pre-existing key.
        scan = scan_scope(project)
        self.assertEqual(scan["scope_version"], "0.1")
        for key in (
            "include",
            "exclude",
            "included_files",
            "total_files",
            "total_bytes",
            "top_level",
            "excluded_sensitive",
            "advisories",
            "default_excludes",
            "default_sensitive_excludes",
            "advisory_keywords",
            "state_dir_exclude",
            "warnings",
            "notes",
        ):
            self.assertIn(key, scan)
        self.assertEqual(scan["included_files"], DEFAULT_SELECTED)
        self.assertEqual(scan["total_files"], len(DEFAULT_SELECTED))
        self.assertEqual(scan["total_bytes"], legacy["total_bytes"])
        self.assertEqual(scan["warnings"], legacy["warnings"])
        self.assertEqual(scan["material_scope"]["profile_used"], "full")
        self.assertEqual(
            scan["material_scope"], explicit["material_scope"]
        )
        self.assertEqual(
            sorted(scan["excluded_sensitive"]), [".env", "node_modules/pkg/index.js"]
        )
        self.assertEqual(scan["exclude"], list(legacy["exclude"]))
        self.assertEqual(scan["include"], [])
        self.assertEqual(
            sum(group["files"] for group in scan["top_level"]), scan["total_files"]
        )
        self.assertEqual(
            sum(group["bytes"] for group in scan["top_level"]), scan["total_bytes"]
        )
        # The default scan material_scope is JSON-safe and path-free.
        text = json.dumps(scan, ensure_ascii=False)
        self.assertNotIn(str(project), text)
        self.assertNotIn(str(self.root), text)

    def test_explicit_full_is_not_switched_to_research_by_large_counts(self):
        project = self.make_project("large", DEFAULT_FILES)
        with mock.patch.object(material_module, "AUTO_FULL_MAX_FILES", 1):
            scan, manifest = self.assert_scan_pack_parity(
                project, "large-full", profile="full"
            )
        self.assertEqual(scan["material_scope"]["profile_used"], "full")
        self.assertEqual(manifest["file_count"], len(DEFAULT_SELECTED))
        self.assertEqual(manifest["material_scope"]["indexed_count"], 0)

    def test_limits_or_required_paths_enable_scope_without_a_profile(self):
        project = self.make_project(
            "opt-in",
            {"notes/a.md": b"a" * 10, "data/raw.bin": b"R" * 100},
        )
        # required_paths alone opts into material_scope while keeping the full
        # selection (the required file is already selected; it is recorded).
        scan, manifest = self.assert_scan_pack_parity(
            project, "opt-in-required", required_paths=("data/raw.bin",)
        )
        self.assertEqual(set(manifest), OLD_MANIFEST_KEYS | {"material_scope"})
        scope = manifest["material_scope"]
        self.assertEqual(scope["profile_requested"], "full")
        self.assertEqual(scope["profile_used"], "full")
        self.assertEqual(scope["required_paths"], ["data/raw.bin"])
        self.assertEqual(scope["required_files"], ["data/raw.bin"])
        self.assertEqual(scope["indexed_count"], 0)
        self.assertEqual(manifest["file_count"], 2)
        self.assertEqual(scan["material_scope"], scope)

        # An explicit limit alone also opts in; the full profile then indexes
        # only the file that exceeds the limit.
        scan2, manifest2 = self.assert_scan_pack_parity(
            project, "opt-in-limit", max_file_bytes=50
        )
        scope2 = manifest2["material_scope"]
        self.assertEqual(set(manifest2), OLD_MANIFEST_KEYS | {"material_scope"})
        self.assertEqual(scope2["profile_requested"], "full")
        self.assertEqual(scope2["profile_used"], "full")
        self.assertEqual(scope2["limits"]["max_file_bytes"], 50)
        self.assertEqual(scope2["indexed_count"], 1)
        self.assertEqual(scope2["indexed_files"][0]["path"], "data/raw.bin")
        self.assertTrue(
            scope2["indexed_files"][0]["reason"].startswith("per_file_limit:")
        )
        self.assertEqual([entry["path"] for entry in manifest2["files"]], ["notes/a.md"])
        self.assertEqual(scan2["material_scope"], scope2)


class ResearchPackParityTests(ScopeTestCase):
    def test_research_pack_and_scan_parity_with_required_paths_and_advisories(self):
        project = self.make_project("project", PARITY_FILES)
        scan, manifest = self.assert_scan_pack_parity(
            project,
            "bundle",
            profile="research",
            max_file_bytes=35,
            budget_bytes=200,
            required_paths=("data/raw.bin",),
            exclude=("*.tmp",),
        )
        scope = manifest["material_scope"]
        self.assertEqual(scope["profile_requested"], "research")
        self.assertEqual(scope["profile_used"], "research")
        self.assertEqual(scope["candidate_files"], 11)
        self.assertEqual(scope["candidate_bytes"], 303)
        self.assertEqual(scope["selected_files"], 9)
        self.assertEqual(scope["selected_bytes"], 213)
        self.assertEqual(scope["indexed_count"], 2)
        self.assertEqual(scope["indexed_bytes"], 90)
        self.assertEqual(
            [entry["path"] for entry in manifest["files"]], PARITY_SELECTED
        )
        self.assertEqual(
            [item["path"] for item in scope["indexed_files"]], PARITY_INDEXED
        )
        self.assertEqual(scope["required_paths"], ["data/raw.bin"])
        self.assertEqual(scope["required_files"], ["data/raw.bin"])
        self.assertEqual(scope["required_count"], 1)
        self.assertEqual(scope["required_bytes"], 100)
        self.assertEqual(scope["forced_files"], [])
        self.assertEqual(scope["budget_used_bytes"], 113)
        # Non-forced selections consume 113 of the 200-byte budget; the
        # required raw file (100 bytes) is exempt but still counts toward
        # selected_bytes, so the selected total (213) exceeds the budget.
        self.assertIs(scope["budget_exceeded"], True)
        self.assertEqual(scope["limits"]["max_file_bytes"], 35)
        self.assertEqual(scope["limits"]["budget_bytes"], 200)

        # Sensitive and user-excluded files are reported/omitted correctly.
        self.assertEqual(scan["excluded_sensitive"], [".env"])
        self.assertNotIn("notes/scratch.tmp", scan["included_files"])
        self.assertNotIn(".env", [entry["path"] for entry in manifest["files"]])
        self.assertNotIn(".env", [item["path"] for item in scope["indexed_files"]])
        self.assertNotIn("TOKEN=super-secret", (self.root / "bundle" / "pack.json").read_text(encoding="utf-8"))

        # Advisories and top-level groups describe selected files only:
        # private/note.md is selected and advisory; private/raw.dat is indexed
        # and therefore not an advisory or part of top_level.
        self.assertEqual(
            [item["path"] for item in scan["advisories"]], ["private/note.md"]
        )
        groups = {(item["kind"], item["name"]): item for item in scan["top_level"]}
        self.assertEqual(
            groups[("directory", "data")],
            {"name": "data", "kind": "directory", "files": 2, "bytes": 105},
        )
        self.assertEqual(
            groups[("directory", "private")],
            {"name": "private", "kind": "directory", "files": 1, "bytes": 7},
        )
        self.assertEqual(
            groups[("directory", "results")],
            {"name": "results", "kind": "directory", "files": 3, "bytes": 62},
        )
        self.assertEqual(
            groups[("file", "README.md")]["files"], 1
        )
        self.assertEqual(
            sum(item["files"] for item in scan["top_level"]), len(PARITY_SELECTED)
        )
        self.assertEqual(scan["total_bytes"], 213)

        # Indexed metadata is traceable but absent from snapshot and manifest files.
        self.assertEqual(
            [item["category"] for item in scope["indexed_files"]],
            ["archive", "raw"],
        )
        self.assertTrue(
            all(
                item["reason"].startswith("category_index_only:")
                for item in scope["indexed_files"]
            )
        )
        for item in scope["indexed_files"]:
            self.assertEqual(
                set(item), {"path", "size", "category", "reason", "mtime_ns"}
            )
            self.assertEqual(
                item["size"], (project / item["path"]).stat().st_size
            )
            self.assertEqual(
                item["mtime_ns"], os.stat(project / item["path"]).st_mtime_ns
            )
            self.assertNotIn(item["path"], snapshot_files(self.root / "bundle"))
        self.assertEqual(
            manifest["warnings"],
            [
                "material scope (research): 2 file(s), 90 byte(s) are index-only; "
                "their contents were not copied, hashed, or exposed to the audit "
                "agent (see material_scope.indexed_files)"
            ],
        )
        self.assertEqual(scan["warnings"], manifest["warnings"])
        self.assertTrue(
            any("Indexed-only material" in note for note in scan["notes"])
        )
        handoff = scope["handoff"]
        self.assertEqual(handoff["agent_visible"], "selected_files_only")
        self.assertIs(handoff["indexed_files_visible_to_agent"], False)

    def test_include_forces_selection_and_sensitive_or_excluded_files_still_win(self):
        files = {
            "data/archive.zip": b"Z" * 50,
            "data/raw.bin": b"R" * 100,
            "notes/a.md": b"a" * 10,
            "notes/debug.log": b"log\n",
            ".env": b"TOKEN=secret\n",
            ".git/config": b"[core]\n",
            "secrets.yaml": b"token: secret\n",
        }
        project = self.make_project("include", files)
        scan, manifest = self.assert_scan_pack_parity(
            project,
            "include-bundle",
            profile="research",
            include=("data/**", ".env", ".git/config", "secrets.yaml"),
            exclude=("*.log",),
            budget_bytes=1,
        )
        scope = manifest["material_scope"]
        # The include whitelist selects only data files; both are forced even
        # though research would index them and the budget is one byte.
        self.assertEqual(
            scan["included_files"], ["data/archive.zip", "data/raw.bin"]
        )
        self.assertEqual(scope["forced_files"], ["data/archive.zip", "data/raw.bin"])
        self.assertEqual(scope["forced_count"], 2)
        self.assertEqual(scope["forced_bytes"], 150)
        self.assertEqual(scope["indexed_count"], 0)
        self.assertEqual(scope["budget_used_bytes"], 0)
        self.assertEqual(scope["selected_bytes"], 150)
        self.assertIs(scope["budget_exceeded"], True)
        self.assertEqual(scope["warnings"], [])
        # Sensitive files matched by include are reported as excluded-sensitive,
        # never selected, indexed or forced; .git/config is a structural default.
        self.assertEqual(sorted(scope["forced_files"]), sorted(scan["included_files"]))
        self.assertEqual(scan["excluded_sensitive"], [".env", "secrets.yaml"])
        self.assertNotIn(".git/config", scan["excluded_sensitive"])
        self.assertNotIn(".git/config", scan["included_files"])
        self.assertNotIn("TOKEN=secret", (self.root / "include-bundle" / "pack.json").read_text(encoding="utf-8"))
        self.assertEqual(
            snapshot_files(self.root / "include-bundle"),
            ["data/archive.zip", "data/raw.bin"],
        )

        # User exclude wins over include and over forced selection.
        scan2 = scan_scope(
            project,
            profile="research",
            include=("data/**",),
            exclude=("data/*.zip",),
        )
        self.assertEqual(scan2["included_files"], ["data/raw.bin"])
        self.assertEqual(scan2["material_scope"]["forced_files"], ["data/raw.bin"])
        self.assertEqual(scan2["excluded_sensitive"], [])
        manifest2 = pack_project(
            project,
            self.root / "exclude-bundle",
            profile="research",
            include=("data/**",),
            exclude=("data/*.zip",),
        )
        self.assertEqual(manifest2["material_scope"], scan2["material_scope"])
        verify_pack(self.root / "exclude-bundle")

        # Include remains a whitelist: non-matching evidence is not a candidate.
        scan3 = scan_scope(project, profile="research", include=("notes/a.md",))
        self.assertEqual(scan3["included_files"], ["notes/a.md"])
        self.assertEqual(scan3["material_scope"]["candidate_files"], 1)
        self.assertEqual(scan3["material_scope"]["indexed_count"], 0)

    def test_required_paths_budget_exemption_and_sensitive_paths(self):
        files = {
            "data/raw.bin": b"R" * 30,
            "data/a.csv": b"A" * 10,
            "data/b.csv": b"B" * 20,
            "notes/n.md": b"n" * 5,
            ".env": b"TOKEN=secret\n",
        }
        project = self.make_project("required", files)
        scan, manifest = self.assert_scan_pack_parity(
            project,
            "required-bundle",
            profile="research",
            budget_bytes=15,
            required_paths=("data/raw.bin", ".env"),
        )
        scope = manifest["material_scope"]
        self.assertEqual(
            scan["included_files"], ["data/a.csv", "data/raw.bin", "notes/n.md"]
        )
        self.assertEqual(scope["required_paths"], [".env", "data/raw.bin"])
        # .env is sensitive: never a candidate, never required, never indexed.
        self.assertEqual(scope["required_files"], ["data/raw.bin"])
        self.assertEqual(scope["required_bytes"], 30)
        self.assertEqual(scope["required_count"], 1)
        self.assertEqual(scan["excluded_sensitive"], [".env"])
        self.assertEqual(
            [item["path"] for item in scope["indexed_files"]], ["data/b.csv"]
        )
        self.assertTrue(
            scope["indexed_files"][0]["reason"].startswith("budget_limit:")
        )
        self.assertEqual(scope["budget_used_bytes"], 15)
        self.assertEqual(scope["selected_bytes"], 45)
        self.assertIs(scope["budget_exceeded"], True)
        self.assertNotIn("TOKEN=secret", (self.root / "required-bundle" / "pack.json").read_text(encoding="utf-8"))
        self.assertEqual(snapshot_files(self.root / "required-bundle"), scan["included_files"])

        # A required directory selects every candidate under it, even over the
        # budget, while non-required candidates still obey the budget.
        scan2, manifest2 = self.assert_scan_pack_parity(
            project,
            "required-dir-bundle",
            profile="research",
            budget_bytes=1,
            required_paths=("data",),
        )
        scope2 = manifest2["material_scope"]
        self.assertEqual(
            scan2["included_files"],
            ["data/a.csv", "data/b.csv", "data/raw.bin"],
        )
        self.assertEqual(
            scope2["required_files"],
            ["data/a.csv", "data/b.csv", "data/raw.bin"],
        )
        self.assertEqual(scope2["required_bytes"], 60)
        self.assertEqual(
            [item["path"] for item in scope2["indexed_files"]], ["notes/n.md"]
        )
        self.assertEqual(scope2["budget_used_bytes"], 0)
        self.assertIs(scope2["budget_exceeded"], True)

        # Required "." selects every candidate (a round may declare the root).
        scan3, manifest3 = self.assert_scan_pack_parity(
            project,
            "required-root-bundle",
            profile="research",
            budget_bytes=1,
            required_paths=(".",),
        )
        scope3 = manifest3["material_scope"]
        self.assertEqual(scope3["indexed_count"], 0)
        self.assertEqual(scope3["required_paths"], ["."])
        self.assertEqual(
            scope3["required_files"], ["data/a.csv", "data/b.csv", "data/raw.bin", "notes/n.md"]
        )
        self.assertEqual(scope3["required_bytes"], 65)
        self.assertIs(scope3["budget_exceeded"], True)
        self.assertEqual(manifest3["file_count"], 4)

    def test_research_budget_and_per_file_limits_match_between_scan_and_pack(self):
        files = {
            "a.csv": b"A" * 10,
            "b.csv": b"B" * 20,
            "c.raw": b"R" * 30,
            "d.csv": b"D" * 30,
        }
        project = self.make_project("budget", files)
        scan, manifest = self.assert_scan_pack_parity(
            project,
            "budget-bundle",
            profile="research",
            max_file_bytes=25,
            budget_bytes=15,
        )
        scope = manifest["material_scope"]
        # a.csv (10) fits; b.csv (20) does not fit the remaining 5; c.raw is a
        # raw category; d.csv (30) exceeds the 25-byte per-file limit.
        self.assertEqual(scan["included_files"], ["a.csv"])
        self.assertEqual(manifest["file_count"], 1)
        self.assertEqual(manifest["total_bytes"], 10)
        reasons = {item["path"]: item["reason"] for item in scope["indexed_files"]}
        self.assertTrue(reasons["b.csv"].startswith("budget_limit:"))
        self.assertTrue(reasons["c.raw"].startswith("category_index_only:"))
        self.assertTrue(reasons["d.csv"].startswith("per_file_limit:"))
        self.assertEqual(scope["budget_used_bytes"], 10)
        self.assertEqual(scope["selected_bytes"], 10)
        self.assertIs(scope["budget_exceeded"], False)

    def test_research_manifest_only_has_no_files_or_objects(self):
        project = self.make_project(
            "manifest-only",
            {
                "notes/a.md": b"a" * 10,
                "data/raw.bin": b"R" * 100,
                ".env": b"TOKEN=secret\n",
            },
        )
        store = self.root / "manifest-only-store"
        bundle = self.root / "manifest-only-bundle"
        manifest = pack_project(
            project,
            bundle,
            manifest_only=True,
            profile="research",
            object_store=store,
        )
        self.assertIs(manifest["contents_copied"], False)
        self.assertEqual([entry["path"] for entry in manifest["files"]], ["notes/a.md"])
        self.assertEqual(manifest["material_scope"]["indexed_count"], 1)
        self.assertEqual(
            manifest["material_scope"]["indexed_files"][0]["path"], "data/raw.bin"
        )
        self.assertFalse((bundle / "files").exists())
        self.assertFalse(store.exists())
        dedup = manifest["dedup"]
        self.assertEqual(set(dedup), LEGACY_DEDUP_KEYS | DEDUP_COST_KEYS)
        for key in (
            "bytes_new",
            "bytes_reused",
            "bytes_linked",
            "bytes_copied",
            "bytes_written",
            "bytes_avoided",
        ):
            self.assertEqual(dedup[key], 0, key)
        self.assertEqual(set(dedup["hardlink_probe"]), {"supported", "reason"})
        self.assertIsInstance(dedup["hardlink_probe"]["supported"], bool)
        self.assertEqual(dedup["objects_new"], 0)
        verify_pack(bundle, require_files=False)
        with self.assertRaises(PackError):
            verify_pack(bundle, require_files=True)


class ResearchPackSafetyTests(ScopeTestCase):
    def test_indexed_files_are_never_read_hashed_copied_or_stored(self):
        files = {
            "README.md": b"# Readme\n",
            "results/table.csv": b"x,y\n1,2\n",
            "notes/private_notes.md": b"private note\n",
            "data/raw.bin": b"INDEXED_RAW_PAYLOAD_9f3a" * 20,
            "data/archive.zip": b"INDEXED_ARCHIVE_PAYLOAD_7b2c" * 20,
            "data/clip.mp4": b"INDEXED_MEDIA_PAYLOAD_4d1e" * 20,
            "misc/blob.xyz": b"INDEXED_UNKNOWN_PAYLOAD_5a6f" * 20,
            ".env": b"TOKEN=SECRET_ENV_PAYLOAD\n",
        }
        project = self.make_project("project", files)
        store = self.root / "store"
        bundle = self.root / "bundle"

        opened: list[Path] = []
        hashed: list[Path] = []
        real_open = Path.open

        def tracking_open(path_self, *args, **kwargs):
            opened.append(Path(path_self))
            return real_open(path_self, *args, **kwargs)

        original_sha256 = pack_module._sha256

        def tracking_sha256(path):
            hashed.append(Path(path))
            return original_sha256(path)

        with mock.patch.object(Path, "open", tracking_open), mock.patch.object(
            pack_module, "_sha256", side_effect=tracking_sha256
        ):
            manifest = pack_project(
                project, bundle, profile="research", object_store=store
            )

        scope = manifest["material_scope"]
        selected = [entry["path"] for entry in manifest["files"]]
        indexed_paths = [item["path"] for item in scope["indexed_files"]]
        self.assertEqual(selected, ["README.md", "notes/private_notes.md", "results/table.csv"])
        self.assertEqual(
            indexed_paths,
            ["data/archive.zip", "data/clip.mp4", "data/raw.bin", "misc/blob.xyz"],
        )
        self.assertEqual(scope["indexed_count"], 4)
        self.assertEqual(snapshot_files(bundle), selected)
        self.assertFalse((bundle / "files" / "data").exists())
        self.assertFalse((bundle / "files" / ".env").exists())

        # Neither indexed-only files nor the sensitive file were opened or
        # hashed.  (Opening is how pack reads content; every content read in
        # this deduplicating pack goes through Path.open or _sha256.)
        opened_resolved = {path.resolve() for path in opened}
        hashed_resolved = {path.resolve() for path in hashed}
        for relative in indexed_paths + [".env"]:
            target = (project / relative).resolve()
            self.assertNotIn(target, opened_resolved, relative)
            self.assertNotIn(target, hashed_resolved, relative)
            self.assertEqual(hashed.count(project / relative), 0, relative)
        for relative in selected:
            target = (project / relative).resolve()
            self.assertIn(target, hashed_resolved, relative)
            self.assertIn(target, opened_resolved, relative)

        # Only selected content reaches the object store.
        expected_objects = sorted(
            f"{sha256(files[relative])[:2]}/{sha256(files[relative])}"
            for relative in selected
        )
        self.assertEqual(store_files(store), expected_objects)
        self.assertEqual(len(expected_objects), 3)
        for object_rel in store_files(store):
            payload = (store / object_rel).read_bytes()
            for marker in (
                b"INDEXED_RAW_PAYLOAD_9f3a",
                b"INDEXED_ARCHIVE_PAYLOAD_7b2c",
                b"INDEXED_MEDIA_PAYLOAD_4d1e",
                b"INDEXED_UNKNOWN_PAYLOAD_5a6f",
                b"SECRET_ENV_PAYLOAD",
            ):
                self.assertNotIn(marker, payload)

        # Indexed metadata is traceable, and no payload or secret leaks into
        # pack.json or the snapshot.
        pack_json_text = (bundle / "pack.json").read_text(encoding="utf-8")
        for marker in (
            "INDEXED_RAW_PAYLOAD_9f3a",
            "INDEXED_ARCHIVE_PAYLOAD_7b2c",
            "INDEXED_MEDIA_PAYLOAD_4d1e",
            "INDEXED_UNKNOWN_PAYLOAD_5a6f",
            "SECRET_ENV_PAYLOAD",
        ):
            self.assertNotIn(marker, pack_json_text)
        for item in scope["indexed_files"]:
            self.assertEqual(
                set(item), {"path", "size", "category", "reason", "mtime_ns"}
            )
            self.assertEqual(item["size"], len(files[item["path"]]))
            self.assertEqual(
                item["mtime_ns"], os.stat(project / item["path"]).st_mtime_ns
            )
            self.assertNotIn(item["path"], selected)
        self.assertTrue(any("index-only" in warning for warning in manifest["warnings"]))
        self.assertTrue(scope["handoff"]["indexed_files_visible_to_agent"] is False)
        verify_pack(bundle)
        self.assertEqual(manifest["dedup"]["unique_objects"], 3)
        self.assertEqual(manifest["dedup"]["files_linked"], 3)
        self.assertEqual(manifest["dedup"]["objects_new"], 3)

    def test_green_case_small_csv_py_xlsx_evidence_is_included(self):
        evidence = {
            "results/table.csv": b"x,y\n" + b"1,2\n" * 150_000,
            "analysis.py": b"print('analysis')\n" * 18_000,
            "results/results.xlsx": b"PK\x03\x04" + b"x" * 345_994,
        }
        self.assertEqual(sum(len(v) for v in evidence.values()), 1_270_002)
        bulk = {
            "data/raw.bin": b"R" * 400_000,
            "data/archive.zip": b"Z" * 200_000,
            "data/talk.mp4": b"M" * 100_000,
        }
        project = self.make_project("green", {**evidence, **bulk})
        scan, manifest = self.assert_scan_pack_parity(
            project, "green-bundle", profile="research"
        )
        scope = manifest["material_scope"]
        # The ~1.27 MB CSV/PY/XLSX evidence files are all selected; the bulk
        # 700 KB of raw/archive/media material is index-only.
        self.assertEqual(
            scan["included_files"],
            ["analysis.py", "results/results.xlsx", "results/table.csv"],
        )
        self.assertEqual(manifest["file_count"], 3)
        self.assertEqual(manifest["total_bytes"], 1_270_002)
        self.assertEqual(scope["candidate_files"], 6)
        self.assertEqual(scope["candidate_bytes"], 1_970_002)
        self.assertEqual(scope["selected_files"], 3)
        self.assertEqual(scope["selected_bytes"], 1_270_002)
        self.assertEqual(scope["indexed_count"], 3)
        self.assertEqual(scope["indexed_bytes"], 700_000)
        self.assertEqual(scope["profile_used"], "research")
        self.assertEqual(
            [item["path"] for item in scope["indexed_files"]],
            ["data/archive.zip", "data/raw.bin", "data/talk.mp4"],
        )
        self.assertEqual(scope["limits"]["max_file_bytes"], 25 * 1024 * 1024)
        self.assertEqual(scope["limits"]["budget_bytes"], 256 * 1024 * 1024)
        self.assertEqual(
            snapshot_files(self.root / "green-bundle"),
            ["analysis.py", "results/results.xlsx", "results/table.csv"],
        )
        self.assertTrue(any("index-only" in warning for warning in manifest["warnings"]))
        verify_pack(self.root / "green-bundle")

    def test_auto_profile_pack_switches_small_to_full_and_large_to_research(self):
        small = self.make_project(
            "small-auto",
            {"notes/a.md": b"a" * 10, "data/archive.zip": b"Z" * 50},
        )
        scan, manifest = self.assert_scan_pack_parity(
            small, "small-auto-bundle", profile="auto"
        )
        scope = manifest["material_scope"]
        self.assertEqual(scope["profile_requested"], "auto")
        self.assertEqual(scope["profile_used"], "full")
        self.assertIn("auto selected 'full'", scope["reason"])
        self.assertEqual(manifest["file_count"], 2)
        self.assertEqual(scope["indexed_count"], 0)
        self.assertEqual(scope["warnings"], [])

        with mock.patch.object(material_module, "AUTO_FULL_MAX_FILES", 1):
            scan2, manifest2 = self.assert_scan_pack_parity(
                small, "large-auto-bundle", profile="auto"
            )
            scope2 = manifest2["material_scope"]
            self.assertEqual(scope2["profile_used"], "research")
            self.assertIn("auto selected 'research'", scope2["reason"])
            self.assertEqual(scan2["included_files"], ["notes/a.md"])
            self.assertEqual(
                [item["path"] for item in scope2["indexed_files"]],
                ["data/archive.zip"],
            )
            self.assertFalse((self.root / "large-auto-bundle" / "files" / "data").exists())

            # Explicit full ignores the auto threshold.
            scan3, manifest3 = self.assert_scan_pack_parity(
                small, "forced-full-bundle", profile="full"
            )
            self.assertEqual(scan3["material_scope"]["profile_used"], "full")
            self.assertEqual(manifest3["file_count"], 2)
            self.assertEqual(scan3["material_scope"]["indexed_count"], 0)

        # Byte threshold with only an archive candidate: auto -> research and
        # nothing is selected; the pack is still well-formed and verifiable.
        archive_only = self.make_project(
            "archive-only", {"data/archive.zip": b"Z" * 50}
        )
        with mock.patch.object(material_module, "AUTO_FULL_MAX_BYTES", 1):
            scan4, manifest4 = self.assert_scan_pack_parity(
                archive_only, "archive-only-bundle", profile="auto"
            )
        scope4 = manifest4["material_scope"]
        self.assertEqual(scope4["profile_used"], "research")
        self.assertIn("candidate byte(s) exceed", scope4["reason"])
        self.assertEqual(manifest4["file_count"], 0)
        self.assertEqual(scope4["selected_files"], 0)
        self.assertEqual(scope4["indexed_count"], 1)
        self.assertFalse((self.root / "archive-only-bundle" / "files").exists())
        self.assertTrue(any("index-only" in warning for warning in manifest4["warnings"]))

    def test_verify_pack_rejects_indexed_file_marked_as_copied(self):
        project = self.make_project(
            "tamper",
            {"notes/a.md": b"a" * 10, "data/raw.bin": b"R" * 100},
        )
        bundle = self.root / "tamper-bundle"
        manifest = pack_project(project, bundle, profile="research")
        indexed = manifest["material_scope"]["indexed_files"][0]
        self.assertEqual(indexed["path"], "data/raw.bin")
        pack_json = json.loads((bundle / "pack.json").read_text(encoding="utf-8"))
        pack_json["files"].append(
            {"path": indexed["path"], "sha256": "0" * 64, "size": indexed["size"]}
        )
        (bundle / "pack.json").write_text(
            json.dumps(pack_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        with self.assertRaises(PackError) as caught:
            verify_pack(bundle)
        self.assertIn("indexed-only", str(caught.exception))


class DedupCostTests(ScopeTestCase):
    def test_dedup_byte_cost_fields_and_hardlink_probe(self):
        files = {"a.txt": b"aaaa", "b.txt": b"aaaa", "c.txt": b"bb"}
        project = self.make_project("dedup", files)
        store = self.root / "store"
        first = self.root / "snapshot-1"
        manifest = pack_project(
            project, first, object_store=store, profile="full"
        )
        self.assertEqual(
            set(manifest), OLD_MANIFEST_KEYS | {"dedup", "material_scope"}
        )
        dedup = manifest["dedup"]
        self.assertEqual(set(dedup), LEGACY_DEDUP_KEYS | DEDUP_COST_KEYS)
        # Existing dedup semantics are untouched.
        self.assertEqual(dedup["objects_new"], 2)
        self.assertEqual(dedup["objects_reused"], 0)
        self.assertEqual(dedup["unique_objects"], 2)
        self.assertEqual(dedup["files_linked"], 3)
        self.assertEqual(dedup["files_copied"], 0)
        self.assertIs(dedup["fallback"], False)
        self.assertIsNone(dedup["fallback_reason"])
        # New byte-cost fields: two unique objects (4 + 2 bytes) are written,
        # all three logical files (10 bytes) are linked; 4 duplicate bytes are
        # avoided.
        self.assertEqual(dedup["bytes_new"], 6)
        self.assertEqual(dedup["bytes_reused"], 0)
        self.assertEqual(dedup["bytes_linked"], 10)
        self.assertEqual(dedup["bytes_copied"], 0)
        self.assertEqual(dedup["bytes_written"], 6)
        self.assertEqual(dedup["bytes_avoided"], 4)
        self.assertEqual(set(dedup["hardlink_probe"]), {"supported", "reason"})
        self.assertIs(dedup["hardlink_probe"]["supported"], True)
        self.assertIsNone(dedup["hardlink_probe"]["reason"])
        verify_pack(first)

        # A second snapshot reuses every object: nothing is written.
        second = self.root / "snapshot-2"
        manifest2 = pack_project(
            project, second, object_store=store, profile="full"
        )
        dedup2 = manifest2["dedup"]
        self.assertEqual(dedup2["objects_new"], 0)
        self.assertEqual(dedup2["objects_reused"], 2)
        self.assertEqual(dedup2["files_linked"], 3)
        self.assertEqual(dedup2["bytes_new"], 0)
        self.assertEqual(dedup2["bytes_reused"], 6)
        self.assertEqual(dedup2["bytes_linked"], 10)
        self.assertEqual(dedup2["bytes_copied"], 0)
        self.assertEqual(dedup2["bytes_written"], 0)
        self.assertEqual(dedup2["bytes_avoided"], 10)
        self.assertIs(dedup2["hardlink_probe"]["supported"], True)
        verify_pack(second)

        # Manifest-only mode reports zeros and probes without creating the store.
        fresh_store = self.root / "fresh-store"
        manifest_only = self.root / "snapshot-manifest-only"
        manifest3 = pack_project(
            project,
            manifest_only,
            object_store=fresh_store,
            manifest_only=True,
            profile="full",
        )
        dedup3 = manifest3["dedup"]
        self.assertFalse(fresh_store.exists())
        for key in (
            "bytes_new",
            "bytes_reused",
            "bytes_linked",
            "bytes_copied",
            "bytes_written",
            "bytes_avoided",
        ):
            self.assertEqual(dedup3[key], 0, key)
        self.assertEqual(set(dedup3["hardlink_probe"]), {"supported", "reason"})
        self.assertIsInstance(dedup3["hardlink_probe"]["supported"], bool)
        verify_pack(manifest_only, require_files=False)

    def test_dedup_copy_fallback_reports_negative_avoided_bytes(self):
        files = {"a.txt": b"aaaa", "b.txt": b"aaaa", "c.txt": b"bb"}
        project = self.make_project("fallback", files)
        store = self.root / "fallback-store"
        snapshot = self.root / "fallback-snapshot"
        failure = OSError(1, "operation not permitted")
        with mock.patch.object(pack_module.os, "link", side_effect=failure):
            manifest = pack_project(
                project, snapshot, object_store=store, profile="full"
            )
        dedup = manifest["dedup"]
        self.assertEqual(dedup["objects_new"], 2)
        self.assertEqual(dedup["files_linked"], 0)
        self.assertEqual(dedup["files_copied"], 3)
        self.assertIs(dedup["fallback"], True)
        self.assertEqual(dedup["bytes_new"], 6)
        self.assertEqual(dedup["bytes_reused"], 0)
        self.assertEqual(dedup["bytes_linked"], 0)
        self.assertEqual(dedup["bytes_copied"], 10)
        self.assertEqual(dedup["bytes_written"], 16)  # 6 object + 10 copied
        self.assertEqual(dedup["bytes_avoided"], -6)  # logical 10 - written 16
        self.assertIs(dedup["hardlink_probe"]["supported"], False)
        self.assertTrue(
            str(dedup["hardlink_probe"]["reason"]).endswith("operation not permitted")
        )
        self.assertEqual(len(manifest["warnings"]), 3)
        self.assertTrue(
            all("hardlink unavailable" in warning for warning in manifest["warnings"])
        )
        verify_pack(snapshot)
        # The store still contains only the two unique objects.
        self.assertEqual(len(store_files(store)), 2)


class ScopeErrorTests(ScopeTestCase):
    def test_invalid_scope_options_raise_scope_and_pack_errors(self):
        project = self.make_project("project", {"notes/a.md": b"a" * 10})
        outside = self.root / "outside"
        outside.mkdir()
        bad_options = (
            {"profile": "bogus"},
            {"profile": ""},
            {"profile": 3},
            {"max_file_bytes": 0},
            {"max_file_bytes": -1},
            {"max_file_bytes": True},
            {"budget_bytes": 0},
            {"budget_bytes": "10"},
            {"required_paths": "notes"},
            {"required_paths": ("notes", "")},
            {"required_paths": (str(outside),)},
        )
        for index, options in enumerate(bad_options):
            with self.subTest(options=options):
                with self.assertRaises(ScopeError):
                    scan_scope(project, **options)
                output = self.root / f"bad-{index}"
                with self.assertRaises(PackError):
                    pack_project(project, output, **options)
                self.assertFalse(output.exists())
                self.assertEqual(
                    list(self.root.glob(f"bad-{index}*")), []
                )

    def test_required_paths_outside_project_error_is_reported(self):
        project = self.make_project("project", {"notes/a.md": b"a" * 10})
        outside = self.root / "outside"
        outside.mkdir()
        with self.assertRaises(ScopeError) as scan_error:
            scan_scope(project, required_paths=(str(outside),))
        self.assertIn("outside the project root", str(scan_error.exception))
        with self.assertRaises(PackError) as pack_error:
            pack_project(
                project, self.root / "bundle", required_paths=(str(outside),)
            )
        self.assertIn("outside the project root", str(pack_error.exception))
        self.assertFalse((self.root / "bundle").exists())


class LargeProjectScopeTests(ScopeTestCase):
    def test_12k_files_auto_research_is_fully_representable_in_manifest(self):
        evidence = {
            "analysis.py": b"print('green')\n",
            "results/table.csv": b"x,y\n1,2\n",
            "results/results.xlsx": b"PK\x03\x04" + b"x" * 20,
        }
        project = self.make_project("twelve-k", evidence)
        bulk_dir = project / "bulk"
        bulk_dir.mkdir()
        bulk_names = [f"chunk-{index:05d}.raw" for index in range(12_000)]
        for name in bulk_names:
            (bulk_dir / name).write_bytes(b"R")
        bulk_paths = [f"bulk/{name}" for name in bulk_names]

        scan = scan_scope(project, profile="auto")
        scope = scan["material_scope"]
        self.assertEqual(scope["profile_requested"], "auto")
        self.assertEqual(scope["profile_used"], "research")
        self.assertIn("auto selected 'research'", scope["reason"])
        self.assertIn("12003 candidate file(s) exceed", scope["reason"])
        self.assertEqual(scope["candidate_files"], 12_003)
        self.assertEqual(scope["selected_files"], 3)
        self.assertEqual(scope["indexed_count"], 12_000)
        self.assertEqual(len(scope["indexed_files"]), 12_000)
        self.assertEqual(scope["indexed_bytes"], 12_000)
        self.assertEqual(
            [item["path"] for item in scope["indexed_files"]], bulk_paths
        )
        self.assertEqual(scope["category_counts"]["raw"]["candidate_files"], 12_000)
        self.assertEqual(scope["category_counts"]["raw"]["indexed_count"], 12_000)
        self.assertEqual(
            scope["category_counts"]["code"]["selected_files"], 1
        )
        self.assertEqual(
            scope["category_counts"]["result_table"]["selected_files"], 2
        )
        self.assertEqual(scan["included_files"], sorted(evidence))
        self.assertEqual(scan["total_files"], 3)
        self.assertEqual(
            scan["total_bytes"], sum(len(value) for value in evidence.values())
        )
        self.assertEqual(
            scope["candidate_bytes"],
            12_000 + sum(len(value) for value in evidence.values()),
        )
        # Metadata for every indexed file is present and traceable.
        first = scope["indexed_files"][0]
        self.assertEqual(first["path"], bulk_paths[0])
        self.assertEqual(first["size"], 1)
        self.assertEqual(first["category"], "raw")
        self.assertTrue(first["reason"].startswith("category_index_only:"))
        self.assertEqual(
            first["mtime_ns"], os.stat(project / bulk_paths[0]).st_mtime_ns
        )
        self.assertEqual(len(scope["warnings"]), 1)
        self.assertIn("12000 file(s)", scope["warnings"][0])

        bundle = self.root / "twelve-k-bundle"
        manifest = pack_project(project, bundle, profile="auto")
        self.assertEqual(
            [entry["path"] for entry in manifest["files"]], sorted(evidence)
        )
        self.assertEqual(manifest["file_count"], 3)
        self.assertEqual(
            manifest["total_bytes"], sum(len(value) for value in evidence.values())
        )
        self.assertEqual(manifest["material_scope"], scope)
        self.assertEqual(len(manifest["material_scope"]["indexed_files"]), 12_000)
        self.assertEqual(manifest["warnings"], scan["warnings"])
        self.assertEqual(snapshot_files(bundle), sorted(evidence))
        self.assertFalse((bundle / "files" / "bulk").exists())
        self.assertGreater((bundle / "pack.json").stat().st_size, 1_000_000)
        verify_pack(bundle)


if __name__ == "__main__":
    unittest.main()
