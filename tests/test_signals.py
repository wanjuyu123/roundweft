import copy
import hashlib
import json
import pathlib
import tempfile
import unittest

from roundweft.signals import (
    HIGH,
    MEDIUM,
    SIGNAL_VERSION,
    analyze_documentation_changes,
    has_high_risk_signal,
    is_documentation_path,
)


def write_files(root, files):
    for relative, content in files.items():
        path = pathlib.Path(root) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_bytes(content.encode("utf-8"))


def sha256_bytes(content):
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class SignalAnalysisTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(self._tmp.name)
        self.old = self.base / "old"
        self.project = self.base / "project"
        self.old.mkdir()
        self.project.mkdir()

    def analyze(self, ignored, *, old=True, project=True):
        return analyze_documentation_changes(
            ignored,
            old_snapshot_root=self.old if old else None,
            project_root=self.project if project else None,
        )

    def test_plain_typo_fix_yields_no_signal(self):
        write_files(
            self.old,
            {"README.md": "# Demo\nThis repo recieves notes about the baseline.\n"},
        )
        write_files(
            self.project,
            {
                "README.md": (
                    "# Demo\nThis repo receives notes about the baseline.\n"
                    "Fixed a typo and grammar in the README.\n"
                )
            },
        )
        signals = self.analyze([{"path": "README.md", "change": "modified"}])
        self.assertEqual(signals, [])

        # A typo fixed on the same line that already mentions "data leakage"
        # must not repeat the existing term.
        write_files(self.old, {"README.md": "# Demo\nThis project studies data leakage in surveys.\n"})
        write_files(
            self.project,
            {"README.md": "# Demo\nThis project studies data leakage in survey work.\n"},
        )
        self.assertEqual(
            self.analyze([{"path": "README.md", "change": "modified"}]), []
        )

    def test_english_retraction_sentence_is_high(self):
        write_files(self.old, {"README.md": "# Demo\nBaseline results.\n"})
        write_files(
            self.project,
            {
                "README.md": (
                    "# Demo\nBaseline results.\n"
                    "Due to sample leakage, the baseline conclusion is withdrawn (retracted).\n"
                )
            },
        )
        signals = self.analyze([{"path": "README.md", "change": "modified"}])
        self.assertEqual(len(signals), 1)
        signal = signals[0]
        self.assertEqual(
            set(signal),
            {"path", "change", "severity", "terms", "matched_lines", "note"},
        )
        self.assertEqual(signal["path"], "README.md")
        self.assertEqual(signal["change"], "modified")
        self.assertEqual(signal["severity"], HIGH)
        self.assertIn("sample leakage", signal["terms"])
        self.assertIn("withdrawn", signal["terms"])
        self.assertIn("retracted", signal["terms"])
        self.assertEqual(len(signal["matched_lines"]), 1)
        line = signal["matched_lines"][0]
        self.assertEqual(line["line"], 3)
        self.assertIn("baseline conclusion is withdrawn", line["text"])
        self.assertEqual(line["terms"], signal["terms"])
        self.assertIn("未调用模型", signal["note"])
        self.assertIn("未重新审计", signal["note"])
        self.assertIn("人工核对", signal["note"])
        self.assertIn("strict/full", signal["note"])
        self.assertIn("不代表相关语义结论成立", signal["note"])
        self.assertEqual(SIGNAL_VERSION, "0.1")
        json.loads(json.dumps(signals, ensure_ascii=False))

    def test_chinese_retraction_sentence_is_high(self):
        write_files(self.old, {"README.md": "# 演示\n普通说明。\n"})
        write_files(
            self.project,
            {"README.md": "# 演示\n普通说明。\n由于样本泄漏，原有基准结论被撤回。\n"},
        )
        signals = self.analyze([{"path": "README.md", "change": "modified"}])
        self.assertEqual(len(signals), 1)
        signal = signals[0]
        self.assertEqual(signal["severity"], HIGH)
        self.assertEqual(signal["terms"], ["样本泄漏", "撤回"])
        self.assertEqual(signal["matched_lines"][0]["line"], 3)
        self.assertIn("原有基准结论被撤回", signal["matched_lines"][0]["text"])

    def test_new_file_with_high_risk_text_triggers(self):
        write_files(self.old, {"README.md": "# Existing\n"})
        write_files(
            self.project,
            {"README.md": "We retract the baseline conclusion because of sample leakage.\n"},
        )
        signals = self.analyze([{"path": "README.md", "change": "added"}])
        self.assertEqual(len(signals), 1)
        signal = signals[0]
        self.assertEqual(signal["change"], "added")
        self.assertEqual(signal["severity"], HIGH)
        self.assertEqual(signal["matched_lines"][0]["line"], 1)
        self.assertEqual(signal["matched_lines"][0]["terms"], ["retract", "sample leakage"])

    def test_medium_terms_are_medium_and_not_certain(self):
        write_files(self.old, {"README.md": "# Demo\n"})
        write_files(
            self.project,
            {
                "README.md": (
                    "# Demo\n"
                    "There is an error in Table 2; the estimate is not robust and has limitations. "
                    "A correction was posted.\n"
                )
            },
        )
        signals = self.analyze([{"path": "README.md", "change": "modified"}])
        self.assertEqual(len(signals), 1)
        signal = signals[0]
        self.assertEqual(signal["severity"], MEDIUM)
        for term in ("error", "not robust", "limitations", "correction"):
            self.assertIn(term, signal["terms"])
        self.assertIn("中风险词", signal["note"])
        self.assertNotIn("高风险词", signal["note"])
        self.assertIn("不代表相关语义结论成立", signal["note"])

        write_files(self.old, {"README.md": "# 演示\n"})
        write_files(
            self.project,
            {"README.md": "# 演示\n结果有错误，需要更正；该结论不稳健，存在局限。\n"},
        )
        signals = self.analyze([{"path": "README.md", "change": "modified"}])
        self.assertEqual(signals[0]["severity"], MEDIUM)
        self.assertEqual(signals[0]["terms"], ["错误", "更正", "不稳健", "局限"])

    def test_high_terms_dominate_and_medium_terms_are_kept(self):
        write_files(self.old, {"README.md": "# Demo\n"})
        write_files(
            self.project,
            {
                "README.md": (
                    "# Demo\n"
                    "Due to sample leakage the result was retracted; a correction was issued.\n"
                )
            },
        )
        signal = self.analyze([{"path": "README.md", "change": "modified"}])[0]
        self.assertEqual(signal["severity"], HIGH)
        self.assertIn("sample leakage", signal["terms"])
        self.assertIn("retracted", signal["terms"])
        self.assertIn("correction", signal["terms"])
        self.assertIn("高风险词", signal["note"])
        self.assertIn("中风险词", signal["note"])

    def test_required_terms_are_detected_with_expected_severity(self):
        high_examples = [
            "The analysis has data leakage.",
            "We retract the claim.",
            "A retraction notice was posted.",
            "We withdraw the paper.",
            "An erratum was issued.",
            "The data were fabricated.",
            "The result is invalid.",
            "这是撤回声明。",
            "公告已勘误。",
            "由于样本泄漏，结论不再成立。",
        ]
        medium_examples = [
            "An error occurred in the analysis.",
            "This was a mistake in the analysis.",
            "A correction was issued for the results.",
            "The estimate is not robust.",
            "A limitation of the analysis.",
            "结果有错误。",
            "我们已完成更正。",
            "该结论不稳健。",
            "存在局限。",
        ]
        for example in high_examples:
            with self.subTest(example=example, expected=HIGH):
                write_files(self.old, {"README.md": "Old README.\n"})
                write_files(self.project, {"README.md": f"Old README.\n{example}\n"})
                signals = self.analyze([{"path": "README.md", "change": "modified"}])
                self.assertEqual(len(signals), 1, example)
                self.assertEqual(signals[0]["severity"], HIGH, example)
                self.assertTrue(signals[0]["terms"], example)
                self.assertTrue(signals[0]["matched_lines"], example)
        for example in medium_examples:
            with self.subTest(example=example, expected=MEDIUM):
                write_files(self.old, {"README.md": "Old README.\n"})
                write_files(self.project, {"README.md": f"Old README.\n{example}\n"})
                signals = self.analyze([{"path": "README.md", "change": "modified"}])
                self.assertEqual(len(signals), 1, example)
                self.assertEqual(signals[0]["severity"], MEDIUM, example)

    def test_benign_contexts_do_not_alert(self):
        write_files(self.old, {"README.md": "# Demo\n"})
        benign_lines = (
            "Participants may withdraw consent at any time.\n"
            "The helper raises an error for invalid inputs.\n"
            "We report standard errors and apply a Bonferroni correction.\n"
            "A common mistake is to use an error bar instead of a standard error.\n"
            "Fixed a typo, spelling, and grammar in the README.\n"
            "Correction of a typo in the README.\n"
            "Participants have the right to withdraw from the study.\n"
            "The cache was invalidated after the request.\n"
            "更正拼写错误，并修正错别字和语法错误。\n"
        )
        write_files(self.project, {"README.md": "# Demo\n" + benign_lines})
        self.assertEqual(
            self.analyze([{"path": "README.md", "change": "modified"}]), []
        )

        # Consent/participation context does not exempt withdrawing a paper.
        write_files(self.old, {"README.md": "# Demo\n"})
        write_files(
            self.project,
            {"README.md": "# Demo\nParticipants may withdraw the paper after review.\n"},
        )
        signals = self.analyze([{"path": "README.md", "change": "modified"}])
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["severity"], HIGH)
        self.assertEqual(signals[0]["terms"], ["withdraw"])

    def test_technical_invalid_vs_semantic_invalid(self):
        write_files(self.old, {"README.md": "# Demo\n"})
        write_files(self.project, {"README.md": "# Demo\nAn invalid input is rejected.\n"})
        self.assertEqual(self.analyze([{"path": "README.md", "change": "modified"}]), [])
        write_files(self.project, {"README.md": "# Demo\nThe analysis is invalid.\n"})
        signal = self.analyze([{"path": "README.md", "change": "modified"}])[0]
        self.assertEqual(signal["severity"], HIGH)
        self.assertEqual(signal["terms"], ["invalid"])
        write_files(
            self.project,
            {"README.md": "# Demo\nThe analysis was invalidated by the new results.\n"},
        )
        signal = self.analyze([{"path": "README.md", "change": "modified"}])[0]
        self.assertEqual(signal["severity"], HIGH)
        self.assertEqual(signal["terms"], ["invalidated"])

    def test_existing_terms_in_unchanged_lines_do_not_trigger(self):
        write_files(
            self.old,
            {
                "README.md": (
                    "# Demo\n"
                    "Due to sample leakage, the baseline conclusion is withdrawn.\n"
                )
            },
        )
        write_files(
            self.project,
            {
                "README.md": (
                    "# Demo\n"
                    "Due to sample leakage, the baseline conclusion is withdrawn.\n"
                    "New setup instructions were added.\n"
                )
            },
        )
        self.assertEqual(
            self.analyze([{"path": "README.md", "change": "modified"}]), []
        )

    def test_term_new_to_an_edited_line_is_reported_but_old_term_is_not_repeated(self):
        write_files(
            self.old,
            {"README.md": "# Demo\nThe baseline conclusion is withdrawn.\n"},
        )
        write_files(
            self.project,
            {
                "README.md": (
                    "# Demo\nThe baseline conclusion is withdrawn and retracted after review.\n"
                )
            },
        )
        signal = self.analyze([{"path": "README.md", "change": "modified"}])[0]
        self.assertEqual(signal["severity"], HIGH)
        self.assertEqual(signal["terms"], ["retracted"])
        self.assertEqual(signal["matched_lines"][0]["line"], 2)
        self.assertEqual(signal["matched_lines"][0]["terms"], ["retracted"])

    def test_multiple_added_lines_are_ordered_by_line_number(self):
        write_files(self.old, {"README.md": "# Demo\n"})
        write_files(
            self.project,
            {
                "README.md": (
                    "# Demo\n"
                    "There is a limitation in the pilot.\n"
                    "Due to sample leakage, the baseline conclusion is withdrawn.\n"
                )
            },
        )
        signal = self.analyze([{"path": "README.md", "change": "modified"}])[0]
        self.assertEqual(signal["severity"], HIGH)
        self.assertEqual([line["line"] for line in signal["matched_lines"]], [2, 3])
        self.assertEqual(signal["matched_lines"][0]["terms"], ["limitation"])
        self.assertEqual(
            signal["matched_lines"][1]["terms"], ["sample leakage", "withdrawn"]
        )
        self.assertEqual(signal["terms"], ["limitation", "sample leakage", "withdrawn"])

    def test_old_snapshot_unavailable_scans_full_content_with_uncertainty(self):
        write_files(
            self.project,
            {"README.md": "# Demo\nWe retract the results because of data leakage.\n"},
        )
        signals = analyze_documentation_changes(
            [{"path": "README.md", "change": "modified"}],
            old_snapshot_root=None,
            project_root=self.project,
        )
        self.assertEqual(len(signals), 1)
        signal = signals[0]
        self.assertEqual(signal["severity"], HIGH)
        self.assertIn("旧快照", signal["note"])
        self.assertIn("不确定", signal["note"])
        self.assertIn("当前全文", signal["note"])
        self.assertIn("未调用模型", signal["note"])

        # If the full current text has no risk term, the superset check is
        # sound and no signal is emitted.
        write_files(self.project, {"README.md": "# Demo\nClean documentation.\n"})
        self.assertEqual(
            analyze_documentation_changes(
                [{"path": "README.md", "change": "modified"}],
                old_snapshot_root=None,
                project_root=self.project,
            ),
            [],
        )

    def test_old_snapshot_missing_file_is_uncertain(self):
        write_files(self.old, {"OTHER.md": "other\n"})
        write_files(
            self.project,
            {"README.md": "Due to sample leakage the baseline was retracted.\n"},
        )
        signals = self.analyze([{"path": "README.md", "change": "modified"}])
        self.assertEqual(len(signals), 1)
        self.assertIn("旧快照中没有该文件", signals[0]["note"])
        self.assertIn("不确定", signals[0]["note"])

    def test_snapshot_directory_layout_with_files_subdir_is_accepted(self):
        snapshot = self.base / "snapshot"
        write_files(snapshot, {"files/README.md": "# Demo\n"})
        write_files(
            self.project,
            {"README.md": "# Demo\nDue to sample leakage the baseline was withdrawn.\n"},
        )
        signals = analyze_documentation_changes(
            [{"path": "README.md", "change": "modified"}],
            old_snapshot_root=snapshot,
            project_root=self.project,
        )
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["severity"], HIGH)
        self.assertNotIn("旧快照", signals[0]["note"])

    def test_rename_with_old_snapshot_does_not_reflag_existing_text(self):
        content = "# Demo\nThis project was retracted because of data leakage.\n"
        write_files(self.old, {"README.md": content})
        write_files(self.project, {"README-v2.md": content})
        rename = {
            "removed_path": "README.md",
            "added_path": "README-v2.md",
            "sha256": sha256_bytes(content),
        }
        ignored = [
            {"path": "README.md", "change": "removed", "rename": rename},
            {"path": "README-v2.md", "change": "added", "rename": rename},
        ]
        self.assertEqual(self.analyze(ignored), [])

    def test_rename_without_old_snapshot_uses_matching_sha_or_scans_uncertain(self):
        content = "# Demo\nThis project was retracted because of data leakage.\n"
        write_files(self.project, {"README-v2.md": content})
        digest = hashlib.sha256((self.project / "README-v2.md").read_bytes()).hexdigest()
        rename = {
            "removed_path": "README.md",
            "added_path": "README-v2.md",
            "sha256": digest,
        }
        ignored = [{"path": "README-v2.md", "change": "added", "rename": rename}]
        self.assertEqual(self.analyze(ignored, old=False), [])

        rename["sha256"] = "0" * 64
        signals = self.analyze(ignored, old=False)
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["severity"], HIGH)
        self.assertIn("不确定", signals[0]["note"])

    def test_sensitive_and_excluded_paths_are_not_read(self):
        write_files(
            self.project,
            {
                "private/README.md": "We retract the findings because of data leakage.\n",
                "notes/confidential/README.md": "The results were fabricated.\n",
                "private-archive/README.md": "A retraction notice is attached.\n",
                ".git/README.md": "We retract the findings.\n",
            },
        )
        for path in (
            "private/README.md",
            "notes/confidential/README.md",
            "private-archive/README.md",
            ".git/README.md",
        ):
            with self.subTest(path=path):
                self.assertEqual(
                    self.analyze([{"path": path, "change": "added"}]), []
                )
        # A non-sensitive nested README is still analyzed.
        write_files(
            self.project,
            {"docs/README.md": "We retract the findings because of data leakage.\n"},
        )
        signals = self.analyze([{"path": "docs/README.md", "change": "added"}])
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["severity"], HIGH)

    def test_removed_non_documentation_and_unsafe_entries_are_skipped(self):
        write_files(
            self.old,
            {
                "README.md": "We retract the findings because of data leakage.\n",
                "a.csv": "note\nretracted due to data leakage\n",
            },
        )
        write_files(
            self.project,
            {
                "a.csv": "note\nretracted due to data leakage\n",
                "README.md": "We retract the findings because of data leakage.\n",
            },
        )
        ignored = [
            {"path": "README.md", "change": "removed"},
            {"path": "a.csv", "change": "modified"},
            {"path": "../README.md", "change": "modified"},
            {"path": "C:/tmp/README.md", "change": "modified"},
            {"path": "https://example.com/README.md", "change": "added"},
            "not-a-mapping-but-a-path.md",
            42,
            None,
        ]
        self.assertEqual(self.analyze(ignored), [])

    def test_unreadable_current_content_is_medium_uncertainty_not_silent(self):
        write_files(self.old, {"README.md": "# Demo\n"})
        # Recognized document exists only in the old snapshot: current missing.
        signals = self.analyze([{"path": "README.md", "change": "modified"}], project=False)
        self.assertEqual(len(signals), 1)
        signal = signals[0]
        self.assertEqual(signal["severity"], MEDIUM)
        self.assertEqual(signal["terms"], [])
        self.assertEqual(signal["matched_lines"], [])
        self.assertIn("未能检查新增行", signal["note"])
        self.assertIn("未调用模型", signal["note"])
        self.assertIn("未重新审计", signal["note"])

        # Missing file under a supplied project root.
        write_files(self.old, {"README.md": "# Demo\n"})
        signals = self.analyze([{"path": "README.md", "change": "modified"}])
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["severity"], MEDIUM)
        self.assertIn("未找到该文件", signals[0]["note"])

        # Binary/non-text documents cannot be compared; report uncertainty.
        write_files(self.project, {"README.pdf": b"%PDF-1.4\x00\x01retract data leakage"})
        signals = self.analyze([{"path": "README.pdf", "change": "added"}])
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["severity"], MEDIUM)
        self.assertIn("纯文本", signals[0]["note"])

    def test_mapping_roots_are_supported_and_inputs_are_not_mutated(self):
        old = {"README.md": "# Demo\nBaseline has data leakage.\n"}
        new = {
            "README.md": (
                "# Demo\nBaseline has data leakage.\n"
                "We retract the baseline conclusion due to sample leakage.\n"
            )
        }
        ignored = [
            {
                "path": "README.md",
                "change": "modified",
                "reason": "documentation_metadata",
                "replicas": ["<keep>"],
            }
        ]
        ignored_before = copy.deepcopy(ignored)
        old_before = copy.deepcopy(old)
        new_before = copy.deepcopy(new)
        first = analyze_documentation_changes(
            ignored, old_snapshot_root=old, project_root=new
        )
        second = analyze_documentation_changes(
            ignored, old_snapshot_root=old, project_root=new
        )
        self.assertEqual(first, second)
        self.assertEqual(ignored, ignored_before)
        self.assertEqual(old, old_before)
        self.assertEqual(new, new_before)
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["severity"], HIGH)
        # The pre-existing "data leakage" line is unchanged and not repeated;
        # only the new "sample leakage" line is reported.
        self.assertEqual([line["line"] for line in first[0]["matched_lines"]], [3])
        self.assertEqual(first[0]["matched_lines"][0]["terms"], ["retract", "sample leakage"])
        json.loads(json.dumps(first, ensure_ascii=False))

    def test_helpers(self):
        self.assertTrue(is_documentation_path("README.md"))
        self.assertTrue(is_documentation_path("docs/README.md"))
        self.assertTrue(is_documentation_path("CHANGELOG.md"))
        self.assertTrue(is_documentation_path(".github/workflows/ci.yml"))
        self.assertTrue(is_documentation_path(".gitignore"))
        self.assertFalse(is_documentation_path("a.csv"))
        self.assertFalse(is_documentation_path("notes/round-01.md"))
        self.assertFalse(is_documentation_path("../README.md"))
        self.assertFalse(is_documentation_path("https://example.com/README.md"))

        high = [{"severity": "high"}]
        self.assertTrue(has_high_risk_signal(high))
        self.assertFalse(has_high_risk_signal([{"severity": "medium"}]))
        self.assertFalse(has_high_risk_signal([]))
        self.assertFalse(has_high_risk_signal("bad"))
        self.assertTrue(has_high_risk_signal({"signals": high}))


if __name__ == "__main__":
    unittest.main()
