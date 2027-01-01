"""Integration tests for v0.0.17 structured formats and narrative candidates."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.test_round_history import (
    HAS_GIT,
    LIFECYCLE_DO,
    LIFECYCLE_NOTES,
    assert_history_narrative_consistent,
    build_round_evidence,
    git,
    infer_rounds,
    round_by_id,
    write_files,
)
from roundweft.round_history import build_round_history, render_round_history_html


def _json_metrics(accuracy, auc):
    def _value(text):
        return None if text in ("null", "", None) else float(text)

    return json.dumps(
        {"metrics": {"accuracy": _value(accuracy), "auc": _value(auc)}, "n": 12},
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def _csv_metrics(accuracy, auc):
    return (
        "metric,value\n"
        f"accuracy,{accuracy}\n"
        f"auc,{auc}\n"
    )


def _md_metrics(accuracy, auc, f1="0.80", *, reordered=False):
    if reordered:
        return (
            "# Results\n\n"
            "| value | metric |\n"
            "| ---: | --- |\n"
            f"| {accuracy} | accuracy |\n"
            f"| {auc} | auc |\n"
            f"| {f1} | f1 |\n"
        )
    return (
        "# Results\n\n"
        "| metric | value |\n"
        "| --- | ---: |\n"
        f"| accuracy | {accuracy} |\n"
        f"| auc | {auc} |\n"
        f"| f1 | {f1} |\n"
    )


@unittest.skipUnless(HAS_GIT, "git is not available")
class StructuredResultHistoryTests(unittest.TestCase):
    """JSON nested results, Markdown tables and cross-format related groups.

    01 baseline: accuracy 0.94, auc 0.70 in JSON, CSV and Markdown.
    02 accuracy 0.94 -> 0.41 in all three formats (cross-format candidate).
    03 accuracy becomes null/empty in JSON and CSV (removal candidate).
    04 accuracy returns to 0.94 from empty (historical restore + addition).
    05 Markdown columns reorder; auc 0.70 -> 0.56 in all formats; MD f1 0.80 -> 0.60.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-formats-history-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        project = root / "format-project"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "core.autocrlf", "false")
        git(project, "config", "core.eol", "lf")
        specs = [
            ("Round 01: baseline", _json_metrics("0.94", "0.70"), _csv_metrics("0.94", "0.70"), _md_metrics("0.94", "0.70")),
            ("Round 02: accuracy falls", _json_metrics("0.41", "0.70"), _csv_metrics("0.41", "0.70"), _md_metrics("0.41", "0.70")),
            ("Round 03: accuracy becomes empty", _json_metrics("null", "0.70"), _csv_metrics("", "0.70"), _md_metrics("", "0.70")),
            ("Round 04: accuracy restored", _json_metrics("0.94", "0.70"), _csv_metrics("0.94", "0.70"), _md_metrics("0.94", "0.70")),
            ("Round 05: reorder columns and change auc/f1", _json_metrics("0.94", "0.56"), _csv_metrics("0.94", "0.56"), _md_metrics("0.94", "0.56", "0.60", reordered=True)),
        ]
        for index, (message, json_text, csv_text, md_text) in enumerate(specs, start=1):
            write_files(
                project,
                {
                    "analysis/analysis.do": LIFECYCLE_DO,
                    "notes/research-log.md": LIFECYCLE_NOTES,
                    "results/metrics.json": json_text,
                    "results/scores.csv": csv_text,
                    "report/tables.md": md_text,
                },
            )
            git(project, "add", "-A")
            date = f"2026-10-0{index}T09:00:00+00:00"
            git(
                project,
                "commit",
                "-qm",
                message,
                env_extra={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
            )
        cls.audit = {
            "project": {"id": "proj-formats-history", "title": "Formats history fixture"},
            "envelope": {
                "id": "env-formats-history",
                "version": 1,
                "round_ids": [f"{index:02d}" for index in range(1, len(specs) + 1)],
            },
            "claims": [],
            "rounds": [
                {
                    "id": f"{index:02d}",
                    "title": spec[0],
                    "summary": "Fixture audit summary (model interpretation).",
                    "claim_changes": [],
                }
                for index, spec in enumerate(specs, start=1)
            ],
        }
        cls.inference = infer_rounds(project)
        cls.round_evidence = build_round_evidence(
            project,
            cls.inference["rounds"],
            [
                "analysis/analysis.do",
                "notes/research-log.md",
                "results/metrics.json",
                "results/scores.csv",
                "report/tables.md",
            ],
            root / "round-evidence",
            project_id="proj-formats-history",
            envelope_id="env-formats-history",
            envelope_version=1,
            snapshot_fingerprint="formats-history-fingerprint",
        )
        cls.history = build_round_history(
            audit=cls.audit,
            round_evidence=cls.round_evidence,
            observations=None,
        )
        cls.html = render_round_history_html(cls.history)

    def test_json_nested_lifecycle_and_cross_format_group(self) -> None:
        history = self.history
        json.dumps(history, ensure_ascii=False, allow_nan=False)
        round_two = round_by_id(history, "02")
        self.assertEqual(len(round_two["json_result_changes"]), 1)
        event = round_two["json_result_changes"][0]
        self.assertEqual(event["type"], "numeric_modified")
        self.assertEqual(event["field"], "metrics.accuracy")
        self.assertEqual(event["before"], 0.94)
        self.assertEqual(event["after"], 0.41)
        self.assertEqual(event["locator"], "pointer=/metrics/accuracy")
        self.assertTrue(round_two["numeric_changed"])
        self.assertTrue(round_two["result_changed"])
        self.assertEqual(len(round_two["markdown_table_changes"]), 1)
        md_event = round_two["markdown_table_changes"][0]
        self.assertEqual(md_event["field"], "value")
        self.assertEqual(md_event["row_key"], "metric=accuracy")
        self.assertEqual(md_event["source"], "markdown_table")
        self.assertEqual(round_two["result_lifecycle"]["counts_total"].get("numeric_modified"), 3)
        groups = round_two["related_result_groups"]
        self.assertEqual(len(groups), 1)
        group = groups[0]
        self.assertEqual(group["metric"], "accuracy")
        self.assertEqual(group["direction"], "decreased")
        self.assertEqual(
            group["paths"],
            ["report/tables.md", "results/metrics.json", "results/scores.csv"],
        )
        self.assertEqual(group["source_count"], 3)
        self.assertTrue(group["candidate"])
        narrative = " ".join(round_two["narrative"])
        self.assertIn("0.94 → 0.41", narrative)
        self.assertIn("3 个文件", narrative)
        self.assertIn("1 处数值变化", narrative)
        self.assertIn("首页要点（由底层事件综合）", self.html)
        self.assertIn("跨文件关联结果（候选）", self.html)
        self.assertIn("results/metrics.json", self.html)
        self.assertIn("report/tables.md", self.html)

    def test_json_removal_and_restore_cross_format(self) -> None:
        history = self.history
        round_three = round_by_id(history, "03")
        json_events = round_three["json_result_changes"]
        self.assertEqual([event["type"] for event in json_events], ["numeric_removed"])
        removed = json_events[0]
        self.assertEqual(removed["field"], "metrics.accuracy")
        self.assertEqual(removed["after_state"], "empty")
        self.assertIsNone(removed["after"])
        group = round_three["related_result_groups"][0]
        self.assertEqual(group["metric"], "accuracy")
        self.assertEqual(group["direction"], "removed")
        self.assertIsNone(group["after"])
        self.assertEqual(
            group["paths"], ["results/metrics.json", "results/scores.csv"]
        )
        self.assertEqual(
            round_three["result_lifecycle"]["counts_total"].get("numeric_removed"),
            2,
        )
        narrative_three = " ".join(round_three["narrative"])
        self.assertIn("空值/缺失", narrative_three)
        self.assertIn("2 个文件", narrative_three)
        self.assertIn("空值/缺失（数据缺失，不是删除）", self.html)

        round_four = round_by_id(history, "04")
        types = [event["type"] for event in round_four["json_result_changes"]]
        self.assertIn("numeric_from_empty", types)
        self.assertEqual(
            round_four["result_lifecycle"]["counts_total"].get("historical_result_restored"),
            2,
        )
        restores = [
            event
            for event in round_four["result_lifecycle"]["events"]
            if event["type"] == "historical_result_restored"
        ]
        self.assertEqual({event["path"] for event in restores}, {
            "results/metrics.json",
            "results/scores.csv",
        })
        self.assertTrue(all(event["target_round_id"] == "01" for event in restores))
        group_four = round_four["related_result_groups"][0]
        self.assertEqual(group_four["metric"], "accuracy")
        self.assertEqual(group_four["direction"], "added")
        self.assertEqual(
            group_four["paths"], ["results/metrics.json", "results/scores.csv"]
        )

    def test_markdown_reorder_and_dedup_narrative(self) -> None:
        history = self.history
        round_five = round_by_id(history, "05")
        md_changes = round_five["markdown_table_changes"]
        self.assertEqual(len(md_changes), 2)
        by_row = {change["row_key"]: change for change in md_changes}
        self.assertEqual(by_row["metric=auc"]["field"], "value")
        self.assertEqual(by_row["metric=auc"]["before"], 0.7)
        self.assertEqual(by_row["metric=auc"]["after"], 0.56)
        self.assertEqual(by_row["metric=auc"]["locator"], "line=6")
        self.assertEqual(by_row["metric=f1"]["before"], 0.8)
        self.assertEqual(by_row["metric=f1"]["after"], 0.6)
        self.assertEqual(by_row["metric=f1"]["locator"], "line=7")
        group = round_five["related_result_groups"][0]
        self.assertEqual(group["metric"], "auc")
        self.assertEqual(
            group["paths"],
            ["report/tables.md", "results/metrics.json", "results/scores.csv"],
        )
        narrative = " ".join(round_five["narrative"])
        self.assertIn("0.70 → 0.56", narrative)
        self.assertIn("3 个文件", narrative)
        self.assertIn("列顺序", " ".join(round_five["uncertainty_details"]))

    def test_narrative_matches_extracted_evidence(self) -> None:
        assert_history_narrative_consistent(self, self.history)


@unittest.skipUnless(HAS_GIT, "git is not available")
class StructuredResearchHistoryTests(unittest.TestCase):
    """Structured claims/questions, protocol parameters and narrative candidates."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-structured-history-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        project = root / "structured-project"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "core.autocrlf", "false")
        git(project, "config", "core.eol", "lf")
        claims_supported = json.dumps(
            {
                "claims": [
                    {
                        "claim_id": "c1",
                        "status": "supported",
                        "statement": "The model generalizes to unseen patients.",
                    }
                ]
            },
            indent=2,
        ) + "\n"
        claims_retracted = json.dumps(
            {
                "claims": [
                    {
                        "claim_id": "c1",
                        "status": "retracted",
                        "statement": "The model fails on unseen patients.",
                    }
                ]
            },
            indent=2,
        ) + "\n"
        q_open = json.dumps(
            {"questions": [{"question_id": "q1", "status": "open", "notes": ["Initial question opened."]}]},
            indent=2,
        ) + "\n"
        q_updated = json.dumps(
            {
                "questions": [
                    {
                        "question_id": "q1",
                        "status": "open",
                        "notes": ["Initial question opened.", "New unresolved note about generalization."],
                    }
                ]
            },
            indent=2,
        ) + "\n"
        protocol_low = "# Analysis plan\n\n```\nfdr_threshold: 0.05\n```\n"
        protocol_high = "# Analysis plan\n\n```\nfdr_threshold: 0.10\n```\n"
        notes_base = (
            "# Research log\n\n"
            "## Conclusion\n\n"
            "The model generalizes to unseen patients.\n"
        )
        notes_reversed = (
            "# Research log\n\n"
            "## Conclusion\n\n"
            "The model fails on unseen patients. We can no longer rely on these predictions.\n"
        )
        specs = [
            ("Round 01: baseline", claims_supported, q_open, protocol_low, notes_base),
            ("Round 02: claim retracted", claims_retracted, q_open, protocol_low, notes_base),
            ("Round 03: protocol threshold changes", claims_retracted, q_open, protocol_high, notes_base),
            ("Round 04: question note added", claims_retracted, q_updated, protocol_high, notes_base),
            ("Round 05: conclusion phrasing reverses", claims_retracted, q_updated, protocol_high, notes_reversed),
            ("Round 06: protocol restored", claims_retracted, q_updated, protocol_low, notes_reversed),
        ]
        for index, (message, claims, questions, protocol, notes) in enumerate(specs, start=1):
            write_files(
                project,
                {
                    "analysis/analysis.do": LIFECYCLE_DO,
                    "report/claims.json": claims,
                    "notes/questions.json": questions,
                    "protocol/analysis_plan.md": protocol,
                    "notes/research-log.md": notes,
                },
            )
            git(project, "add", "-A")
            date = f"2026-11-0{index}T09:00:00+00:00"
            git(
                project,
                "commit",
                "-qm",
                message,
                env_extra={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
            )
        cls.audit = {
            "project": {"id": "proj-structured-history", "title": "Structured history fixture"},
            "envelope": {
                "id": "env-structured-history",
                "version": 1,
                "round_ids": [f"{index:02d}" for index in range(1, len(specs) + 1)],
            },
            "claims": [],
            "rounds": [
                {
                    "id": f"{index:02d}",
                    "title": spec[0],
                    "summary": "Fixture audit summary (model interpretation).",
                    "claim_changes": [],
                }
                for index, spec in enumerate(specs, start=1)
            ],
        }
        cls.inference = infer_rounds(project)
        cls.round_evidence = build_round_evidence(
            project,
            cls.inference["rounds"],
            [
                "analysis/analysis.do",
                "notes/research-log.md",
                "notes/questions.json",
                "protocol/analysis_plan.md",
                "report/claims.json",
            ],
            root / "round-evidence",
            project_id="proj-structured-history",
            envelope_id="env-structured-history",
            envelope_version=1,
            snapshot_fingerprint="structured-history-fingerprint",
        )
        cls.history = build_round_history(
            audit=cls.audit,
            round_evidence=cls.round_evidence,
            observations=None,
        )
        cls.html = render_round_history_html(cls.history)

    def test_claims_question_and_parameter_rounds(self) -> None:
        history = self.history
        json.dumps(history, ensure_ascii=False, allow_nan=False)
        round_two = round_by_id(history, "02")
        self.assertEqual(round_two["event_type"], "conclusion_change")
        self.assertEqual(len(round_two["claims_changes"]), 1)
        claim = round_two["claims_changes"][0]
        self.assertEqual(claim["claim_id"], "c1")
        self.assertEqual(claim["before_status"], "supported")
        self.assertEqual(claim["after_status"], "retracted")
        self.assertIn("结构化主张", " ".join(round_two["narrative"]))
        self.assertIn("structured_claims", round_two["event_basis"])

        round_three = round_by_id(history, "03")
        self.assertEqual(round_three["event_type"], "method_change")
        self.assertEqual(len(round_three["parameter_changes"]), 1)
        parameter = round_three["parameter_changes"][0]
        self.assertEqual(parameter["parameter"], "fdr_threshold")
        self.assertEqual(parameter["before"], 0.05)
        self.assertEqual(parameter["after"], 0.1)
        self.assertIn("protocol_parameters", round_three["event_basis"])
        self.assertIn("参数/样本条件调整", " ".join(round_three["narrative"]))

        round_four = round_by_id(history, "04")
        self.assertEqual(round_four["event_type"], "question_or_hypothesis_change")
        self.assertEqual(len(round_four["structured_questions"]), 1)
        question = round_four["structured_questions"][0]
        self.assertEqual(question["question_id"], "q1")
        self.assertEqual(question["added_notes"], ["New unresolved note about generalization."])
        self.assertIn("结构化研究问题", " ".join(round_four["narrative"]))
        self.assertIn("structured_questions", round_four["event_basis"])

        round_six = round_by_id(history, "06")
        self.assertEqual(
            [(item["path"], item["kind"]) for item in round_six["restored_files"]],
            [("protocol/analysis_plan.md", "protocol")],
        )
        self.assertEqual(round_six["parameter_changes"], [])
        self.assertNotIn("protocol_parameters", round_six["event_basis"])

    def test_narrative_reversal_candidate(self) -> None:
        round_five = round_by_id(self.history, "05")
        self.assertIn(
            round_five["event_type"],
            {"narrative_change_candidate", "conclusion_change_candidate", "conclusion_change"},
        )
        candidates = round_five["narrative_changes"]
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate["kind"], "conclusion_reversal")
        self.assertIn("generalizes", candidate["before"])
        self.assertIn("fails", candidate["after"])
        self.assertIn("antonym:generalizes→fails", candidate["cues"])
        self.assertTrue(round_five["narrative_high_signal"])
        narrative = " ".join(round_five["narrative"])
        self.assertIn("文字变化", narrative)
        self.assertIn("核对原文", narrative)
        self.assertIn("研究文字变化候选（前后文对照）", self.html)
        self.assertIn("结论反转候选", self.html)
        self.assertIn("The model fails on unseen patients", self.html)
        self.assertIn("结构化研究记录（claims / questions / protocol）", self.html)
        self.assertIn("首页要点（由底层事件综合）", self.html)

    def test_narrative_matches_extracted_evidence(self) -> None:
        assert_history_narrative_consistent(self, self.history)


if __name__ == "__main__":
    unittest.main()
