"""Privacy and report regressions using only disposable synthetic projects."""
import html
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from roundweft import __version__, xlsx_table
from roundweft.agent_adapter import runner_environment
from roundweft.basic_mode import run_basic, BasicModeError
from roundweft.english_report import _means
from roundweft.locators import _read_xlsx
from roundweft.monitor import MonitorError, run_monitor
from roundweft.pack import pack_project
from roundweft.safety import scan_scope
from roundweft.value_checks import _read_xlsx_cell


class PrivacyAndReports(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.temp = Path(scratch.name).resolve()
        self.root = self.temp / "project"
        self.root.mkdir()

    def write(self, name, body="synthetic"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=Tester", "-c", "user.email=test@example.invalid", *args],
            cwd=self.root, capture_output=True, check=True,
        ).stdout

    def test_preflight_matches_real_snapshot_even_for_round_sources(self):
        for n in ("01", "02"):
            self.write(f"round-{n}/sample.pkl")
        shown = []
        run_monitor(self.root, scope_profile="research", dry_run=True, scope_callback=shown.append)
        self.assertFalse((self.root / ".roundweft").exists())
        self.assertEqual(shown[0]["included_files"], ["round-01/sample.pkl", "round-02/sample.pkl"])
        actual = []
        runner = [sys.executable, str(Path(__file__).resolve().parent / "fixtures/monitor_auditor.py")]
        result = run_monitor(self.root, scope_profile="research", runner=runner,
                             scope_callback=actual.append)
        self.assertEqual(shown[0]["included_files"], actual[0]["included_files"])
        packed = Path(result["run_dir"]) / "snapshot" / "pack.json"
        files = json.loads(packed.read_text("utf8"))["files"]
        self.assertEqual(shown[0]["included_files"], [item["path"] for item in files])

    def test_task_manifest_keeps_individual_index_details_local(self):
        from roundweft.handoff import build_brief
        from roundweft.scaffold import build_initial_dataset

        self.write("notes.md")
        self.write("data/synthetic.pkl")
        base = build_initial_dataset(
            "demo", "Demo", envelope_id="demo",
            round_sources=[{"id": "01", "paths": ["notes.md"], "note": "Test."}],
        )
        snap = self.temp / "snap"
        packet = self.temp / "task"
        original = pack_project(self.root, snap, profile="research")
        self.assertEqual(original["material_scope"]["indexed_count"], 1)
        build_brief(base, snap, packet)
        for path in packet.iterdir():
            if path.is_file():
                self.assertNotIn("synthetic.pkl", path.read_text("utf8"))
        self.assertIn("data/synthetic.pkl", (snap / "pack.json").read_text("utf8"))

    def test_scope_change_after_preview_is_refused(self):
        self.write("round-01/notes.md")
        self.write("round-02/notes.md")
        with self.assertRaisesRegex(MonitorError, "selection changed after preflight"):
            run_monitor(self.root, accept_inferred=True, runner=[sys.executable, "-c", "exit(1)"],
                        scope_callback=lambda scope: self.write("round-01/new.md"))
        self.assertFalse((self.root / ".roundweft/runs").exists())

    def test_linked_state_is_rejected_before_creating_outputs(self):
        self.write("notes.md")
        original = Path.lstat

        def lstat(path):
            if path == self.root / ".roundweft":
                return type("Info", (), dict(st_mode=stat.S_IFDIR,
                                             st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
                                             st_reparse_tag=0xA0000003))()
            return original(path)

        with patch.object(Path, "lstat", lstat):
            with self.assertRaises(BasicModeError):
                run_basic(self.root, accept_inferred=True)
            with self.assertRaises(MonitorError):
                run_monitor(self.root, dry_run=True)
        self.assertFalse((self.root / ".roundweft").exists())

    def test_exclusions_and_git_rules(self):
        self.git("init")
        self.write(".gitignore", "*.local\n!keep.local\n")
        for path in (".bash_history", "nested/.config/gh/hosts.yml", ".ZSH_HISTORY",
                     "nested/skip.local", "keep.local", "notes.md"):
            self.write(path)
        expected = [".gitignore", "keep.local", "notes.md"]
        self.assertEqual(scan_scope(self.root)["included_files"], expected)
        manifest = pack_project(self.root, self.temp / "snap")
        self.assertEqual([f["path"] for f in manifest["files"]], expected)

    def test_windows_reparse_tag_without_symlink_flag(self):
        self.write("notes.md")
        self.write("linked/outside.txt")
        actual = Path.lstat

        def lstat(path):
            if path == self.root / "linked":
                return type("Info", (), dict(st_mode=stat.S_IFDIR,
                                             st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
                                             st_reparse_tag=0xA0000003))()
            return actual(path)

        with patch.object(Path, "lstat", lstat):
            self.check_boundary()

    @unittest.skipUnless(os.name == "nt", "Windows junction")
    def test_native_junction(self):
        import _winapi
        self.write("notes.md")
        target = self.temp / "sample"
        target.mkdir()
        (target / "outside.txt").write_text("synthetic")
        link = self.root / "linked"
        try:
            _winapi.CreateJunction(str(target), str(link))
        except (OSError, AttributeError) as exc:
            if os.environ.get("ROUNDWEFT_REQUIRE_JUNCTION") == "1":
                raise
            self.skipTest(f"Windows junction creation unavailable: {exc}")
        try:
            self.check_boundary()
        finally:
            link.rmdir()

    def check_boundary(self):
        self.assertEqual(scan_scope(self.root)["included_files"], ["notes.md"])
        manifest = pack_project(self.root, self.temp / "snap")
        self.assertEqual([item["path"] for item in manifest["files"]], ["notes.md"])
        run_basic(self.root, accept_inferred=True)
        for rel in ("report.html", "observations.json", "baseline/snapshot.json"):
            self.assertNotIn("outside.txt", (self.root / ".roundweft/basic" / rel).read_text("utf8"))

    def test_incomplete_history_blocks_runner(self):
        self.git("init")
        for i in (1, 2):
            self.write("scores.xlsx", f"synthetic workbook {i}\0")
            self.write("notes.md", f"test {i}")
            self.git("add", "notes.md", "scores.xlsx")
            self.git("commit", "-m", f"test {i}")
        marker = self.temp / "invoked"
        runner = [sys.executable, "-c", "from pathlib import Path; Path(%r).touch()" % str(marker)]
        with self.assertRaisesRegex(MonitorError, "--allow-sensitive-history") as caught:
            run_monitor(self.root, runner=runner, allow_historical_model_access=True,
                        allow_sensitive_history=False, accept_inferred=True)
        self.assertIn("Skipped binary files: 2", str(caught.exception))
        self.assertIn("01/scores.xlsx [binary]", str(caught.exception))
        self.assertIn("02/scores.xlsx [binary]", str(caught.exception))
        self.assertFalse(marker.exists())

    def test_current_runner_and_adapter_environment(self):
        env = {"PATH": "system", "PROJECT_TOKEN": "dummy", "OTHER": "synthetic",
               "ROUNDWEFT_RUNNER_ENV": "OTHER", "ROUNDWEFT_BASIC_FACTS": "old"}
        first = runner_environment(env)
        self.assertNotIn("PROJECT_TOKEN", first)
        self.assertNotIn("ROUNDWEFT_BASIC_FACTS", first)
        first["ROUNDWEFT_TASK"] = "test"
        second = runner_environment(first, task=True)
        self.assertEqual(second["ROUNDWEFT_TASK"], "test")
        self.assertEqual(second["OTHER"], "synthetic")
        self.assertNotIn("PROJECT_TOKEN", second)

    def test_both_excel_readers_apply_archive_and_xml_limits(self):
        path = self.root / "test.xlsx"
        with zipfile.ZipFile(path, "w") as book:
            book.writestr("xl/workbook.xml", "<workbook/>")
        for limit in ("MAX_ZIP_MEMBERS", "MAX_XML_PART_BYTES"):
            with patch.object(xlsx_table, limit, 0):
                for reader, args in ((_read_xlsx, ()), (_read_xlsx_cell, ("Sheet1", "A1"))):
                    with self.assertRaises(xlsx_table.XlsxTableError):
                        reader(path, *args)

    def test_folder_html_distinguishes_reorder_from_numeric_change(self):
        for i, body in enumerate(("id,auc\na,0.7\nb,0.74\n", "id,auc\nb,0.74\na,0.7\n",
                                  "auc,id\n0.76,a\n0.74,b\n")):
            self.write("scores.csv", body)
            run_basic(self.root, accept_inferred=True)
            base = self.root / ".roundweft/basic"
            report = (base / "report.html").read_text("utf8")
            obs = json.loads((base / "observations.json").read_text("utf8"))
            text = re.sub(r"\s+", " ", html.unescape(re.sub("<[^>]+>", " ", report)))
            for limit in obs["limitations"]:
                self.assertIn(limit, html.unescape(report))
            if i > 0:
                self.assertIn(f"\u4ec5\u987a\u5e8f\u53d8\u5316 {2-i} \u5f20", text)
                self.assertIn(f"\u6570\u503c\u53d8\u5316\u884c {i-1}", text)
        self.assertEqual((self.root / ".roundweft/.gitignore").read_text(), "*\n")
        self.assertIn("0.75", report)
        self.assertIn(__version__, report)
        self.assertEqual(_means({"mean_before": 0.7200000000000001, "mean_after": 0.75}),
                         "0.72 \u2192 0.75")
