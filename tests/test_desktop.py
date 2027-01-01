import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from roundweft.desktop import generate, storage


class DesktopTests(unittest.TestCase):
    def test_plain_folder_without_git(self):
        for lang in ("en", "zh"):
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "练习 project"
                root.mkdir()
                table = root / "scores.csv"
                table.write_text("model,auc\nbase,0.72\nother,0.63\n")
                with patch.dict(os.environ, {"LOCALAPPDATA": tmp, "PATH": ""}):
                    pending = generate(root, lang)
                    self.assertEqual(pending["status"], "needs_confirmation")
                    self.assertFalse(storage(root).exists())
                    first = generate(root, lang, True)
                    first_page = Path(first["report"]).read_text(encoding="utf-8")
                    self.assertIn("First baseline saved" if lang == "en" else "首次记录已保存", first_page)
                    table.write_text("auc,model\n0.81,base\n0.63,other\n")
                    second = generate(root, lang, True)
                    page = Path(second["report"]).read_text(encoding="utf-8")
                    self.assertIn("See comparison" if lang == "en" else "查看本次对比", page)
                    self.assertEqual(second["since_last_run"]["summary"]["numeric_change_totals"]["rows"], 1)
                    self.assertEqual(Path(first["report_run"]).read_text(encoding="utf-8"), first_page)
                    self.assertEqual(list(root.iterdir()), [table])
                    self.assertTrue(Path(second["report"]).is_relative_to(storage(root)))

    def test_refuses_unsafe_roots(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
            with self.assertRaises(ValueError):
                storage(tmp)
            with self.assertRaises(ValueError):
                storage(Path.home())
