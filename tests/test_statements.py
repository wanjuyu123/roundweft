"""Unit tests for model-free explicit-statement extraction and comparison."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from roundweft import statements
from roundweft.statements import (
    STATEMENT_VERSION,
    classify_conclusion_support,
    classify_hypothesis_polarity,
    compare_statement_files,
    compare_text_sides,
    extract_statements,
)


OLD_DOC = """# Round notes

## Research question
RQ1: Does the treatment improve the outcome?

## Hypothesis
H1: The treatment has a positive effect on the outcome.

## Method
M1: We estimate the model using OLS.

## Conclusion
C1: The evidence supports the hypothesis.

## Evidence citation
E1: Table 2 reports the main estimate.
"""

NEW_DOC = """# Round notes

## Research question
RQ1: Does the treatment improve the outcome?

## Hypothesis
H1: The treatment has a negative effect on the outcome.

## Method
M1: We estimate the model using IV.

## Conclusion
C1: The evidence does not support the hypothesis.

## Evidence citation
E1: Table 3 reports the main estimate.
"""


def by_id(changes, ident):
    return next(item for item in changes if item.get("id") == ident)


class StatementExtractionTests(unittest.TestCase):
    def test_english_and_chinese_labelled_headings_and_fields(self):
        text = """# 笔记

## 研究问题
研究问题1：处理是否改善结果？

## 假设
假设 H1：处理有正向影响。

### 方法
方法：使用 OLS 回归。

## 结论
结论：证据支持该假设。

## 证据引用
证据引用：表2
"""
        extracted = extract_statements(text, path="notes/round-01.md")
        categories = [entry["category"] for entry in extracted["entries"]]
        self.assertEqual(
            categories,
            [
                "research_question",
                "hypothesis",
                "method",
                "conclusion",
                "evidence_citation",
            ],
        )
        ids = [entry["id"] for entry in extracted["entries"]]
        self.assertEqual(ids[0], "RQ1")
        self.assertEqual(ids[1], "H1")
        self.assertIsNone(ids[2])
        self.assertIsNone(ids[3])
        self.assertIsNone(ids[4])
        self.assertTrue(
            all(entry["context_key"].startswith("ctx:") for entry in extracted["entries"])
        )
        hypothesis = extracted["entries"][1]
        self.assertEqual(hypothesis["polarity"], "positive")
        conclusion = extracted["entries"][3]
        self.assertEqual(conclusion["support_status"], "supported")
        evidence = extracted["entries"][4]
        self.assertEqual(evidence["citation_targets"], ["table 2"])
        self.assertEqual(extracted["entries"][0]["line"], 4)

    def test_rule_sources_and_before_after_are_preserved(self):
        result = compare_text_sides(
            OLD_DOC,
            NEW_DOC,
            path="notes/round-01.md",
            old_version="commit-a",
            new_version="commit-b",
        )
        self.assertEqual(result["version"], STATEMENT_VERSION)
        self.assertEqual(result["status"], "compared")
        changes = result["changes"]
        hypothesis = by_id(changes, "H1")
        self.assertEqual(hypothesis["status"], "modified")
        self.assertEqual(hypothesis["category"], "hypothesis")
        self.assertEqual(hypothesis["rule"]["id"], "hypothesis.polarity")
        self.assertEqual(hypothesis["rule"]["source"], "roundweft/statements.py")
        self.assertEqual(hypothesis["before"]["version"], "commit-a")
        self.assertEqual(hypothesis["after"]["version"], "commit-b")
        self.assertEqual(hypothesis["before"]["path"], "notes/round-01.md")
        self.assertIn("positive", hypothesis["before"]["text"].lower())
        self.assertIn("negative", hypothesis["after"]["text"].lower())
        self.assertEqual(
            hypothesis["changes"][0],
            {
                "aspect": "polarity",
                "before": "positive",
                "after": "negative",
                "rule_id": "hypothesis.polarity",
            },
        )
        self.assertIsInstance(hypothesis["before"]["line"], int)
        self.assertGreater(hypothesis["before"]["line"], 0)

        method = by_id(changes, "M1")
        self.assertEqual(method["status"], "modified")
        self.assertEqual(method["rule"]["id"], "method.terms")
        self.assertEqual(method["changes"][0]["before"], ["OLS"])
        self.assertEqual(method["changes"][0]["after"], ["IV"])

        conclusion = by_id(changes, "C1")
        self.assertEqual(conclusion["status"], "modified")
        self.assertEqual(conclusion["rule"]["id"], "conclusion.support_status")
        self.assertEqual(conclusion["changes"][0]["before"], "supported")
        self.assertEqual(conclusion["changes"][0]["after"], "not_supported")

        evidence = by_id(changes, "E1")
        self.assertEqual(evidence["status"], "modified")
        self.assertEqual(evidence["rule"]["id"], "evidence.citation_targets")
        self.assertEqual(evidence["changes"][0]["before"], ["table 2"])
        self.assertEqual(evidence["changes"][0]["after"], ["table 3"])

        self.assertFalse(any(item.get("id") == "RQ1" for item in changes))


class StatementConservativeTests(unittest.TestCase):
    def test_removed_statement_is_not_a_retraction_verdict(self):
        old = "## Hypothesis\nH1: The treatment has a positive effect.\n"
        new = "## Hypothesis\n"
        result = compare_text_sides(
            old, new, path="notes/round-01.md", old_version="a", new_version="b"
        )
        removed = by_id(result["changes"], "H1")
        self.assertEqual(removed["status"], "removed")
        self.assertEqual(removed["rule"]["id"], "statement.removed")
        self.assertIn("not a retraction", removed["note"])
        self.assertIsNone(removed["after"])

    def test_reordering_and_line_wrapping_are_not_changes(self):
        old = """## Research question
Does the treatment improve
the outcome?

## Method
M1: We use OLS.
"""
        new = """## Method
M1: We use OLS.

## Research question
Does the treatment improve the outcome?
"""
        result = compare_text_sides(
            old, new, path="notes/round-01.md", old_version="a", new_version="b"
        )
        self.assertEqual(result["status"], "compared")
        self.assertEqual(result["changes"], [])
        self.assertGreaterEqual(result["counts"]["unchanged"], 1)

    def test_unmarked_quote_code_and_template_are_not_extracted(self):
        text = """This sentence has no label.
> H1: Quoted text must be ignored.

```
H1: Code fence must be ignored.
```

## Hypothesis
H1: TODO

## Conclusion
C1: {{placeholder}}

<!--
C1: The evidence supports the hypothesis.
-->
"""
        extracted = extract_statements(text, path="notes/round-01.md")
        self.assertEqual(extracted["entries"], [])
        self.assertGreaterEqual(extracted["template_skipped"], 2)
        self.assertGreaterEqual(extracted["quoted_skipped"], 1)
        self.assertGreaterEqual(extracted["code_skipped"], 1)
        self.assertGreaterEqual(extracted["unmarked_lines"], 1)

    def test_negation_is_not_read_as_positive_or_supported(self):
        self.assertEqual(classify_hypothesis_polarity("not a positive effect"), "negated")
        self.assertEqual(classify_hypothesis_polarity("negative effect"), "negative")
        self.assertEqual(classify_hypothesis_polarity("positive effect"), "positive")
        self.assertEqual(classify_conclusion_support("not supported by the data"), "not_supported")
        self.assertEqual(classify_conclusion_support("unsupported"), "not_supported")
        self.assertEqual(classify_conclusion_support("不支持该假设"), "not_supported")
        self.assertEqual(classify_conclusion_support("支持该假设"), "supported")
        result = compare_text_sides(
            "H1: The treatment has a positive effect.\n",
            "H1: The treatment does not have a positive effect.\n",
            path="notes/round-01.md",
            old_version="a",
            new_version="b",
        )
        changed = by_id(result["changes"], "H1")
        self.assertEqual(changed["status"], "modified")
        self.assertEqual(changed["changes"][0]["before"], "positive")
        self.assertEqual(changed["changes"][0]["after"], "negated")

    def test_duplicate_ids_are_unknown_with_conflict_not_modified(self):
        old = "H1: positive effect\nH1: negative effect\n"
        new = "H1: positive effect\nH1: no effect\n"
        result = compare_text_sides(
            old, new, path="notes/round-01.md", old_version="a", new_version="b"
        )
        self.assertTrue(
            any(item.get("reason") == "duplicate_id" and item["status"] == "unknown"
                for item in result["changes"])
        )
        self.assertFalse(
            any(item.get("status") == "modified" for item in result["changes"])
        )
        self.assertTrue(
            any(item.get("kind") == "duplicate_id" for item in result["coverage"]["conflicts"])
        )

    def test_changed_rename_without_ids_is_conservative_unknown(self):
        old_docs = {"notes/a.md": "## Method\nWe use OLS.\n"}
        new_docs = {"notes/b.md": "## Method\nWe use IV.\n"}
        result = compare_statement_files(
            old_docs,
            new_docs,
            old_version="a",
            new_version="b",
        )
        self.assertTrue(result["changes"])
        self.assertTrue(
            all(item["status"] == "unknown" and item["reason"] == "rename_unclear"
                for item in result["changes"])
        )

    def test_stable_id_aligns_across_file_rename(self):
        old_docs = {"notes/a.md": "H1: positive effect\n"}
        new_docs = {"notes/b.md": "H1: negative effect\n"}
        result = compare_statement_files(
            old_docs, new_docs, old_version="a", new_version="b"
        )
        changed = by_id(result["changes"], "H1")
        self.assertEqual(changed["status"], "modified")
        self.assertTrue(changed.get("path_changed"))
        self.assertEqual(changed["before"]["path"], "notes/a.md")
        self.assertEqual(changed["after"]["path"], "notes/b.md")

    def test_missing_baseline_and_unavailable_history_are_not_compared(self):
        no_baseline = compare_statement_files(
            None,
            {"notes/round-01.md": "H1: positive effect\n"},
            old_available=False,
            reason="no_baseline",
        )
        self.assertEqual(no_baseline["status"], "not_compared")
        self.assertEqual(no_baseline["reason"], "no_baseline")
        self.assertEqual(no_baseline["changes"][0]["status"], "not_compared")
        self.assertFalse(
            any(item["status"] == "added" for item in no_baseline["changes"])
        )
        old_unavailable = compare_text_sides(
            None,
            "H1: positive effect\n",
            path="notes/round-01.md",
            old_version="run-1",
            new_version="run-2",
            old_problem="historical_text_unavailable",
        )
        self.assertEqual(old_unavailable["status"], "not_compared")
        self.assertEqual(old_unavailable["reason"], "historical_text_unavailable")
        self.assertEqual(old_unavailable["changes"][0]["status"], "not_compared")

    def test_truncation_and_unsafe_paths_are_conservative(self):
        with mock.patch.object(statements, "MAX_ENTRIES_PER_FILE", 1):
            result = compare_text_sides(
                "H1: positive\nH2: negative\n",
                "H1: positive\nH2: positive\n",
                path="notes/round-01.md",
                old_version="a",
                new_version="b",
            )
        self.assertEqual(result["status"], "not_compared")
        self.assertEqual(result["reason"], "truncated_source")

        unsafe = compare_statement_files(
            {"notes/a.md": "H1: positive\n"},
            {"../secret.md": "H1: changed\n"},
            old_version="a",
            new_version="b",
        )
        self.assertNotIn("../secret.md", json.dumps(unsafe))


if __name__ == "__main__":
    unittest.main()
