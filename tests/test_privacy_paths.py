"""Offline regressions for credential paths, nested projects and history notices."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from roundweft.basic_mode import run_basic
from roundweft.history_privacy import format_scan_summary
from roundweft.pack import pack_project, PackError
from roundweft.safety import scan_scope, ScopeError

PRIVATE = (
    ".huggingface/token", ".kaggle/kaggle.json", ".condarc", ".yarnrc.yml",
    ".vscode/settings.json", "credentials", "serviceAccountKey.json",
    "api_keys.txt", "gcp-service-account.json",
)
CONTROL = "example-only-private-control-3197"


class PrivacyPaths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "sample"
        self.root.mkdir()
        self.write("notes.md", "Sample notes")

    def write(self, name, body=CONTROL):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf8")
        return path

    def seed(self):
        for name in PRIVATE:
            self.write(name)
            self.write("nested/" + name.upper())

    def test_preflight_snapshot_and_index_agree_for_all_profiles(self):
        self.seed()
        self.write("analysis/api_usage.csv", "name,count\nmodel,1\n")
        self.write("nested/credentials-study.md", "Public example")
        for profile in ("auto", "research", "full"):
            with self.subTest(profile=profile):
                scope = scan_scope(self.root, profile=profile)
                pack = pack_project(self.root, self.base / profile, profile=profile)
                self.assertEqual(scope["included_files"], [
                    "analysis/api_usage.csv", "nested/credentials-study.md", "notes.md"])
                self.assertEqual([item["path"] for item in pack["files"]], scope["included_files"])
                self.assertFalse(pack["material_scope"]["indexed_files"])

    def test_include_or_required_cannot_reintroduce_secrets(self):
        self.seed()
        opts = dict(include=["*.txt", "*.md"], required_paths=["api_keys.txt"], profile="research")
        self.assertEqual(scan_scope(self.root, **opts)["included_files"], ["notes.md"])
        actual = pack_project(self.root, self.base / "selected", **opts)
        self.assertEqual([item["path"] for item in actual["files"]], ["notes.md"])

    def test_basic_both_languages_and_saved_objects(self):
        self.seed()
        for language in ("zh", "en"):
            run_basic(self.root, accept_inferred=True, language=language)
            basic = self.root / ".roundweft/basic"
            meta = json.loads((basic / "baseline/snapshot.json").read_text("utf8"))
            self.assertEqual([f["path"] for f in meta["files"]], ["notes.md"])
            for path in basic.rglob("*"):
                if path.is_file():
                    self.assertNotIn(CONTROL.encode(), path.read_bytes(), path.name)

    def test_second_pass_does_not_count_own_state(self):
        for _ in range(2):
            run_basic(self.root, accept_inferred=True)
            snap = json.loads((self.root / ".roundweft/basic/baseline/snapshot.json").read_text("utf8"))
            self.assertNotIn("hidden, machinery", str(snap["limitations"]))
        self.write(".unrelated/data.txt")
        run_basic(self.root, accept_inferred=True)
        snap = json.loads((self.root / ".roundweft/basic/baseline/snapshot.json").read_text("utf8"))
        self.assertIn("1 hidden, machinery", str(snap["limitations"]))

    def test_private_text_is_never_used_as_a_round_heading(self):
        from roundweft.discovery import _file_round_title
        self.write("round-01/api_keys.txt", "# " + CONTROL)
        self.assertEqual(_file_round_title(self.root, "round-01/api_keys.txt"), "api_keys")
        self.write("round-01/record.md", "# Example heading")
        self.assertEqual(_file_round_title(self.root, "round-01/record.md"), "Example heading")

    def test_prior_baseline_does_not_expose_newly_excluded_file(self):
        # Emulate an older baseline by renaming a previously saved text record.
        self.write("old.txt")
        run_basic(self.root, accept_inferred=True)
        basic = self.root / ".roundweft/basic"
        path = basic / "baseline/snapshot.json"
        path.write_text(path.read_text("utf8").replace("old.txt", "api_keys.txt"), encoding="utf8")
        (self.root / "old.txt").rename(self.root / "api_keys.txt")
        self.write("notes.md", "Revised notes")
        run_basic(self.root, accept_inferred=True)
        observation = json.loads((basic / "observations.json").read_text("utf8"))
        self.assertEqual(observation["since_last_run"]["status"], "changed")
        self.assertNotIn("api_keys.txt", path.read_text("utf8"))
        self.assertNotIn(CONTROL, (basic / "report.html").read_text("utf8"))
        self.assertFalse(any(CONTROL.encode() in f.read_bytes() for f in (basic / "baseline/objects").iterdir()))

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_subproject_inherits_parent_and_own_rules(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        self.write(".gitignore", "*.private\n")
        sub = self.write("work area/.gitignore", "*.local\n!keep.local\n").parent
        for path in ("one.private", "ignored.local", "keep.local", "tracked.private", "notes.md"):
            self.write("work area/" + path, "Test")
        subprocess.run(["git", "add", "-f", "tracked.private"], cwd=sub, check=True)
        expected = [".gitignore", "keep.local", "notes.md", "tracked.private"]
        self.assertEqual(scan_scope(sub)["included_files"], expected)
        self.assertEqual([x["path"] for x in pack_project(sub, self.base / "snapshot")["files"]], expected)

    def test_git_missing_only_blocks_worktrees(self):
        with patch("roundweft.safety.subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(scan_scope(self.root)["included_files"], ["notes.md"])
            self.write(".git/HEAD", "ref: refs/heads/main\n")
            self.write("sub/notes.md")
            for project in [self.root, self.root / "sub"]:
                with self.assertRaisesRegex(ScopeError, "Install Git"):
                    scan_scope(project)
                with self.assertRaisesRegex(PackError, "Install Git"):
                    pack_project(project, self.base / "no-git")

    def test_unscanned_paths_are_bounded_and_do_not_print_contents(self):
        scan = {key: [{"path": name, "round_id": "02", "preview": CONTROL}]
                for key, name in (("skipped_binary_files", "scores.xlsx"),
                                  ("truncated_files", "paper.md"), ("unreadable_files", "data.txt"))}
        summary = format_scan_summary(scan)
        for name in ("scores.xlsx", "paper.md", "data.txt", "02"):
            self.assertIn(name, summary)
        self.assertNotIn(CONTROL, summary)
        limited = format_scan_summary(scan, path_limit=1)
        self.assertIn("scores.xlsx", limited)
        self.assertNotIn("paper.md", limited)
        self.assertIn("+2", limited)
