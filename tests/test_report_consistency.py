"""Release checks against real local HTML. No remote or model required."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from roundweft.basic_mode import run_basic
from roundweft.table_diff import compare_table_sides, table_side_from_bytes


class ReportConsistency(unittest.TestCase):
    def test_permutation_does_not_modify_the_input(self):
        path = "data.csv"
        old = table_side_from_bytes(b"model,auc,n\nbase,0.72,10\ncontrol,0.6,10\n", path)
        new = table_side_from_bytes(b"n,model,auc\n10,control,0.6\n10,base,0.72\n", path)
        before = json.dumps(old)
        entry, count = compare_table_sides(old, new, path=path, change="modified",
                                           table_keys=["model"])
        self.assertTrue(entry["column_order_changed"])
        self.assertEqual(count, 0)
        self.assertEqual(entry["matching"]["status"], "matched")
        self.assertTrue(entry["matching"]["order_changed"])
        self.assertEqual(entry["matching"]["key_columns"], ["model"])
        self.assertEqual(json.dumps(old), before)

    def test_unreliable_headers_remain_structural(self):
        path = "data.csv"
        for first, second in [(b"a,b,b", b"b,a,b"), (b"a,b,c", b"a,b,d"),
                              (b"a,,b", b"a,b,"), (b"a,b,c", b"c,a")]:
            with self.subTest(first=first, second=second):
                old, new = [table_side_from_bytes(x + b"\n1,2,3\n", path)
                            for x in (first, second)]
                entry, count = compare_table_sides(old, new, path=path, change="modified")
                self.assertFalse(entry.get("column_order_changed"))
                self.assertEqual(count, 0)
                self.assertEqual(entry["matching"]["status"], "not_applicable")

    @unittest.skipUnless(shutil.which("git"), "requires local Git")
    def test_reordered_values_reach_both_reports(self):
        with tempfile.TemporaryDirectory() as root:
            project = Path(root) / "study"
            project.mkdir()
            def git(*args):
                subprocess.run(["git", "-c", "user.name=Fixture", "-c",
                                "user.email=fixture@example.invalid", "-c", "commit.gpgSign=false",
                                *args], cwd=project, capture_output=True, check=True)
            git("init", "-q")
            (project / "results").mkdir()
            for i, data in enumerate(("model,auc,n\nbase,0.72,100\ncontrol,0.60,100\n",
                                      "n,model,auc\n100,base,0.81\n100,control,0.60\n",
                                      "auc,n,model\n0.81,100,base\n0.60,100,control\n")):
                (project / "results/main.csv").write_text(data, encoding="utf-8")
                git("add", "results/main.csv")
                git("commit", "-qm", f"Run {i} <script>alert(1)</script>")
            for language in ("en", "zh"):
                result = run_basic(project, language=language, state_dir=Path(root) / language)
                obs = result["observations"]
                self.assertEqual(obs["summary"]["numeric_change_totals"]["rows"], 1)
                self.assertEqual(obs["summary"]["rounds_with_numeric_changes"], ["02"])
                html = Path(result["report"]).read_text(encoding="utf-8")
                self.assertIn("0.72 → 0.81", html.split('id="round-02"', 1)[1].split("</article>", 1)[0])
                self.assertNotIn("row-by-row comparison was not performed", html)
                self.assertNotIn("<script>alert", html)
                self.assertNotIn('href="#claims"', html)
                self.assertNotIn('href="#verification"', html)
                self.assertFalse(set(re.findall('href="#([^"]+)"', html))
                                 - set(re.findall('id="([^"]+)"', html)))
                self.assertIn('id="round-02"', html)
                if language == "en":
                    self.assertIn('lang="en"', html)
                    self.assertIn("Columns aligned by name", html)
                else:
                    self.assertIn("行的数值发生了变化", html)
