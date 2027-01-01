"""Only generated fixtures. No project code, model or network access."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from roundweft.basic_mode import run_basic
from roundweft.folder_history import build_folder_history
from roundweft.english_report import render_english_report


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class FolderHistoryTests(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.root = Path(base.name) / "storage study"
        self.root.mkdir()
        self.state = self.root.parent / "outside"
        no_git = patch.dict("os.environ", {"PATH": ""})
        no_git.start()
        self.addCleanup(no_git.stop)

    def write(self, path, text):
        f = self.root / path
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_bytes(text.encode("utf-8"))

    def scan(self, **kwargs):
        return run_basic(self.root, state_dir=self.state, accept_inferred=True, **kwargs)

    def test_one_marker_cannot_hide_other_work_or_claim_a_comparison(self):
        self.write("stage3_2025-01-10/notes.md", "earlier")
        self.write("field visit_2025.02.15/info.md", "scope")
        self.write("校对_2025-02-15/nested_2025-03-20/a.md", "notes")
        self.write("20250303 inventory.txt", "sample")
        self.write("2025-02-30.md", "invalid")
        self.write("2019-04-01_2022-04-01.md", "range")
        self.write("scores.csv", "model,auc\nbase,0.75\ntest,0.68\n")
        self.write(".env", "private")
        pending = run_basic(self.root, state_dir=self.state)
        self.assertEqual(pending["status"], "needs_confirmation")
        self.assertFalse(self.state.exists())
        first = self.scan(title="<script>untrusted</script>")
        obs = first["observations"]
        self.assertEqual(obs["method"], "round-paths")
        info = obs["folder_history"]
        self.assertEqual((info["files"], info["dated_files"]), (7, 4))
        self.assertEqual(sum(g["day"] == "2025-02-15" for g in info["groups"]), 2)
        paths = [p for g in info["groups"] for p in g["files"]]
        self.assertEqual(len(set(paths)), len(paths))
        self.assertEqual(sum(map(len, info["modified_utc"].values())), 7)
        self.assertNotIn(".env", paths)
        zh = Path(first["report"]).read_text(encoding="utf8")
        en = render_english_report(obs, generated_at="", round_history=None)
        for page in [zh, en]:
            self.assertIn("field visit_2025.02.15", page)
            self.assertIn("校对_2025-02-15", page)
            self.assertNotIn("<script>", page)
            self.assertNotIn("1 rounds", page)
            self.assertNotIn("未记录数值增减", page)
        self.assertIn("还没有上一次记录", zh)
        self.assertIn("First baseline saved", en)
        self.write("scores.csv", "auc,model\n0.85,base\n0.68,test\n")
        second = self.scan(language="en")
        self.assertEqual(second["since_last_run"]["summary"]["numeric_change_totals"]["rows"], 1)
        self.assertIn("See comparison", Path(second["report"]).read_text(encoding="utf8"))
        third = self.scan()
        self.assertEqual(third["since_last_run"]["status"], "clean")
        self.assertIn("可比文件未发现变化", Path(third["report"]).read_text(encoding="utf8"))
        self.assertEqual(zh, Path(first["report_run"]).read_text(encoding="utf8"))

    def test_scope_does_not_count_as_content_change_and_unknown_paths_stay_private(self):
        self.write("measurements/current.py", "v2")
        self.write("notes.md", "new")
        self.write("review_ledger.csv", "checked_at,note\n2026-03-01,private\ninvalid,ignore\n")
        self.write("pricing.csv", "date,price\n2025-02-15,22\n")
        self.write("audit.tsv", "date\tnote\n2025-02-15\tignore\n")
        rows = [
            {"utc": "2026-03-03T09:00:00Z", "sha256": {"current.py": sha("v2"), "../notes.md": sha("old")}},
            {"utc": "2026-03-01T09:00:00Z", "sha256": {"current.py": sha("v1"),
             "../../outside-secret": sha("hidden"), "/absolute": sha("x"), r"C:\secrets": sha("x")}},
            {"utc": "2026-03-02T09:00:00Z", "sha256": {"current.py": sha("v1"), "../notes.md": sha("old")}},
            {"utc": "bogus", "sha256": {"current.py": sha("not valid")}},
        ]
        self.write("measurements/snapshots.json", json.dumps({"snapshots": rows}))
        self.write("manifest.json", "{broken")
        self.write("checksums.json", '{"a":1,"a":2}')
        result = self.scan(strategy="mtime")
        info = result["observations"]["folder_history"]
        self.assertEqual(info["unread_sources"], 3)
        self.assertEqual(len(info["ledgers"]), 1)
        self.assertEqual(info["ledgers"][0]["days"], {"2026-03-01": 1})
        manifest, = info["manifests"]
        self.assertEqual(manifest["records"], 3)
        self.assertEqual(manifest["states"], 3)
        self.assertEqual(manifest["latest"], {"match": 1, "different": 1})
        self.assertEqual(manifest["versions"], {"measurements/current.py": 2, "notes.md": 1})
        self.assertEqual([r["different"] for r in manifest["transitions"]], [[], ["measurements/current.py"]])
        page = Path(result["report"]).read_text(encoding="utf8")
        for secret in ("outside-secret", "secrets", "/absolute", "private", sha("v1")):
            self.assertNotIn(secret, page)
        self.assertIn("逐次查看清单差异", page)

    def test_ambiguous_latest_skipped_and_uncopied_source_not_reopened(self):
        entry = {"path": "notes.md", "sha256": sha("a")}
        data = json.dumps([{"utc": "2026-01-01T00:00Z", "sha256": {"notes.md": sha(s)}}
                           for s in ["a", "b"]]).encode()
        prepared = {"snapshot": {"files": [entry, {"path": "manifest.json", "sha256": "x", "content_object": "x"},
                                             {"path": "log.csv", "sha256": None}],
                                 "counts": {"hashed_files": 2, "visible_files_considered": 4}},
                    "objects": {"x": data}}
        with patch("builtins.open", side_effect=AssertionError), patch("pathlib.Path.open", side_effect=AssertionError):
            info = build_folder_history(prepared)
        self.assertIsNone(info["manifests"][0]["latest"])
        self.assertEqual(info["unread_sources"], 1)
        self.assertEqual(info["outside_cap"], 1)

    def test_dated_folders_without_numbered_marker(self):
        for d in ("2025-01-03", "2025-03-04"):
            self.write(f"analysis_{d}/table.csv", "id,value\na,5\n")
        result = self.scan(strategy="dated-workdirs")
        page = Path(result["report"]).read_text(encoding="utf8")
        self.assertIn("首次记录已保存", page)
        self.assertEqual(result["observations"]["folder_history"]["dated_files"], 2)
        self.assertNotIn("未记录数值增减", page)
