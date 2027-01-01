"""Regression tests for conservative statement ambiguity handling."""

from __future__ import annotations

import copy
import unittest

from roundweft.statements import (
    classify_conclusion_support,
    compare_statement_files,
    compare_text_sides,
    extract_statements,
)


class ConclusionSupportRegressionTests(unittest.TestCase):
    def test_insufficient_evidence_is_never_supported(self):
        for text in (
            "Insufficient evidence to support H2",
            "Insufficient evidence supports H2",
            "Limited evidence supports H2",
            "Weak evidence supports H2",
        ):
            with self.subTest(text=text):
                self.assertIsNone(classify_conclusion_support(text))

    def test_hedged_or_uncertain_support_is_unknown(self):
        for text in (
            "There is little support for H1",
            "无法判断是否支持 H1",
            "不能断言支持 H1",
            "不确定是否支持 H1",
            "证据不足支持 H1",
            "没有明确证据支持 H1",
            "证据不足以支持 H1",
            "It is unclear whether H1 is supported",
            "We cannot determine whether H1 is supported",
        ):
            with self.subTest(text=text):
                self.assertIsNone(classify_conclusion_support(text))

    def test_double_negation_is_not_clear_negative(self):
        for text in (
            "We cannot reject the null",
            "We cannot say whether H1 is supported",
            "Results do not rule out support for H1",
            "Results do not reject H1",
            "Results do not contradict H1",
            "We fail to reject H1",
            "不能排除支持 H1",
            "不能否定支持 H1",
            "并非不支持 H1",
            "未必不支持 H1",
            "不能不支持 H1",
        ):
            with self.subTest(text=text):
                self.assertIsNone(classify_conclusion_support(text))

    def test_explicit_positive_and_negative_support_preserved(self):
        positive = (
            "We support H1",
            "We strongly support H1",
            "The results support H1",
            "This supports H1",
            "H1 is supported",
            "The evidence confirms H1",
            "Results are consistent with H1",
            "There is strong support for H1",
            "我们支持 H1",
            "支持 H1",
            "结果支持 H1",
            "研究表明支持 H1",
            "证据证实 H1",
            "假设 H1 得到支持",
            "本研究验证 H1",
        )
        for text in positive:
            with self.subTest(text=text):
                self.assertEqual(classify_conclusion_support(text), "supported")

        negative = (
            "We do not support H1",
            "We don't support H1",
            "The results do not support H1",
            "H1 is not supported",
            "H1 is unsupported",
            "There is no support for H1",
            "We reject H1",
            "Results contradict H1",
            "我们不支持 H1",
            "不支持 H1",
            "结果不支持 H1",
            "H1 未得到支持",
            "H1 未获支持",
            "无法证实 H1",
        )
        for text in negative:
            with self.subTest(text=text):
                self.assertEqual(
                    classify_conclusion_support(text), "not_supported"
                )

    def test_explicit_mixed_support_is_mixed(self):
        for text in (
            "We support H1 but do not support H2",
            "结果支持 H1，但不支持 H2",
        ):
            with self.subTest(text=text):
                self.assertEqual(classify_conclusion_support(text), "mixed")

    def test_ordinary_text_has_no_support_direction(self):
        for text in (
            "The analysis uses a sample of 100 firms.",
            "结果见正文第三节。",
            "We describe the data source in Section 2.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(classify_conclusion_support(text))


class ExtractionRegressionTests(unittest.TestCase):
    def test_four_space_indented_code_is_excluded(self):
        text = (
            "Method: OLS\n\n"
            "    Method: fake\n"
            "\tMethod: tab-fake\n\n"
            "Conclusion: We support H1\n"
        )
        extracted = extract_statements(text, path="paper.md")
        self.assertEqual(
            [(entry["category"], entry["text"]) for entry in extracted["entries"]],
            [("method", "OLS"), ("conclusion", "We support H1")],
        )
        self.assertGreaterEqual(extracted["code_skipped"], 2)

    def test_indented_code_after_heading_is_excluded(self):
        text = (
            "## Method\n"
            "    Method: fake\n\n"
            "Method: OLS\n\n"
            "## Conclusion\n"
            "    Conclusion: fake support\n\n"
            "Conclusion: We support H1\n"
        )
        extracted = extract_statements(text, path="paper.md")
        self.assertEqual(
            [(entry["category"], entry["text"]) for entry in extracted["entries"]],
            [("method", "OLS"), ("conclusion", "We support H1")],
        )
        self.assertGreaterEqual(extracted["code_skipped"], 2)

    def test_template_placeholders_are_excluded(self):
        text = (
            "Method: [insert here]\n"
            "Method: [placeholder]\n"
            "Conclusion: [待补充]\n"
            "Hypothesis: TBD\n"
            "## Method\n"
            "[insert here]\n"
            "\n"
            "Method: OLS\n"
        )
        extracted = extract_statements(text, path="paper.md")
        self.assertEqual(
            [(entry["category"], entry["text"]) for entry in extracted["entries"]],
            [("method", "OLS")],
        )
        self.assertEqual(extracted["template_skipped"], 5)

    def test_user_text_is_preserved_verbatim(self):
        source = "Method: OLS with [robust] standard errors\n"
        extracted = extract_statements(source, path="paper.md")
        self.assertEqual(extracted["entries"][0]["text"], "OLS with [robust] standard errors")
        self.assertIn("[robust]", source)

        old_docs = {
            "paper.md": {
                "text": "Conclusion: We support H1\n",
                "version": "v1",
                "provided": True,
            }
        }
        new_docs = {
            "paper.md": {
                "text": "Conclusion: We do not support H1\n",
                "version": "v2",
                "provided": True,
            }
        }
        old_snapshot = copy.deepcopy(old_docs)
        new_snapshot = copy.deepcopy(new_docs)
        compare_statement_files(
            old_docs, new_docs, old_version="v1", new_version="v2"
        )
        self.assertEqual(old_docs, old_snapshot)
        self.assertEqual(new_docs, new_snapshot)

    def test_html_comments_ignored_and_html_like_text_kept_as_data(self):
        # This module returns plain structured data and has no HTML rendering
        # step; it must not rewrite user text, and comment markup is ignored.
        text = (
            "<!--\n"
            "Conclusion: We support H1\n"
            "-->\n"
            "Conclusion: <b>We support H1</b> & note\n"
        )
        extracted = extract_statements(text, path="paper.md")
        self.assertEqual(len(extracted["entries"]), 1)
        self.assertEqual(
            extracted["entries"][0]["text"],
            "<b>We support H1</b> & note",
        )
        self.assertEqual(extracted["quoted_skipped"], 3)

    def test_unmarked_prose_is_not_mapped_to_conclusion(self):
        text = (
            "We support H1.\n"
            "The conclusion is that we support H1.\n"
            "Results support H1, but this sentence is not labelled.\n"
        )
        extracted = extract_statements(text, path="notes.md")
        self.assertEqual(extracted["entries"], [])
        self.assertEqual(extracted["unmarked_lines"], 3)

        result = compare_text_sides(
            text,
            text.replace("H1", "H2"),
            path="notes.md",
        )
        self.assertEqual(result["status"], "compared")
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["files"][0]["entries_before"], 0)
        self.assertEqual(result["files"][0]["entries_after"], 0)

    def test_ordinary_and_ambiguous_conclusions_only_report_text_change(self):
        for old, new in (
            (
                "Conclusion: The analysis uses data from 100 firms.\n",
                "Conclusion: The analysis uses data from 200 firms.\n",
            ),
            (
                "Conclusion: There is little support for H1.\n",
                "Conclusion: There is little support for H2.\n",
            ),
            (
                "Conclusion: We cannot reject the null.\n",
                "Conclusion: We cannot say whether H1 is supported.\n",
            ),
        ):
            with self.subTest(old=old):
                result = compare_text_sides(old, new, path="paper.md")
                self.assertEqual(result["status"], "compared")
                self.assertEqual(result["counts"]["modified"], 1)
                change = result["changes"][0]
                self.assertEqual(change["status"], "modified")
                self.assertEqual(change["changes"], [])
                self.assertEqual(change["rule"]["id"], "statement.text_changed")

    def test_explicit_support_change_reports_direction(self):
        result = compare_text_sides(
            "Conclusion: We support H1.\n",
            "Conclusion: We do not support H1.\n",
            path="paper.md",
        )
        change = result["changes"][0]
        self.assertEqual(change["status"], "modified")
        self.assertEqual(len(change["changes"]), 1)
        aspect = change["changes"][0]
        self.assertEqual(aspect["aspect"], "support_status")
        self.assertEqual(aspect["before"], "supported")
        self.assertEqual(aspect["after"], "not_supported")
        self.assertEqual(change["rule"]["id"], "conclusion.support_status")

    def test_ambiguity_does_not_pollute_later_results(self):
        for _ in range(3):
            self.assertIsNone(
                classify_conclusion_support("Insufficient evidence to support H2")
            )
            self.assertIsNone(classify_conclusion_support("无法判断是否支持 H1"))
        self.assertEqual(classify_conclusion_support("We support H1"), "supported")
        self.assertEqual(classify_conclusion_support("我们支持 H1"), "supported")
        self.assertEqual(
            classify_conclusion_support("We do not support H1"), "not_supported"
        )

        first = extract_statements("Conclusion: We support H1\n", path="paper.md")
        first["entries"][0]["rule"]["description"] = "mutated"
        second = extract_statements("Conclusion: We support H1\n", path="paper.md")
        self.assertNotEqual(second["entries"][0]["rule"]["description"], "mutated")
        self.assertEqual(second["entries"][0]["support_status"], "supported")


if __name__ == "__main__":
    unittest.main()
