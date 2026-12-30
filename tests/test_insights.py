import copy
import json
import pathlib
import tempfile
import unittest

from roundweft.insights import build_insights
from roundweft.schema import validate_dataset
from roundweft.verification import run_verification
from tests.test_schema import valid_dataset

ROOT = pathlib.Path(__file__).resolve().parents[1]


def checked_dataset():
    """valid_dataset with one passing L3 group in each round."""
    data = valid_dataset()
    data["rounds"][0]["value_checks"] = [
        {
            "id": "V-01-1",
            "statement": "The base estimate in a.csv is positive.",
            "assertions": [
                {
                    "path": "a.csv",
                    "locator": "group=base",
                    "field": "estimate",
                    "op": "gt",
                    "expected": 0,
                }
            ],
        }
    ]
    data["rounds"][1]["value_checks"] = [
        {
            "id": "V-02-1",
            "statement": "The base estimate in b.csv is positive.",
            "assertions": [
                {
                    "path": "b.csv",
                    "locator": "group=base",
                    "field": "estimate",
                    "op": "gt",
                    "expected": 0,
                }
            ],
        }
    ]
    return data


def narrative_change_dataset():
    """valid_dataset with a new claim, a weakened claim and two unresolved states."""
    data = valid_dataset()
    data["claims"].extend(
        [
            {
                "id": "C2",
                "thread_id": "T1",
                "statement": "Prior attainment explains the retrieval-practice association.",
            },
            {
                "id": "C3",
                "thread_id": "T1",
                "statement": "Retrieval difficulty drives the retrieval-practice advantage.",
            },
        ]
    )
    untested = {
        "evidence": "untested",
        "scope": "Not yet stated.",
        "disposition": "proposed",
        "maturity": "unassessed",
    }
    supported = {
        "evidence": "supported",
        "scope": "Main comparison, delayed recall.",
        "disposition": "active",
        "maturity": "tested",
    }
    data["rounds"][0]["claim_changes"].append(
        {
            "claim_id": "C2",
            "change": "introduced",
            "before": dict(untested),
            "after": dict(supported),
            "note": "Introduced as a rival explanation.",
            "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
        }
    )
    data["rounds"][1]["claim_changes"].extend(
        [
            {
                "claim_id": "C2",
                "change": "weakened",
                "before": dict(supported),
                "after": {
                    "evidence": "insufficient",
                    "scope": "Prior-attainment subsample.",
                    "disposition": "narrowed",
                    "maturity": "provisional",
                },
                "note": "Prior-attainment adjustment weakens the association.",
                "evidence_refs": [{"path": "b.csv", "locator": "row 3"}],
            },
            {
                "claim_id": "C3",
                "change": "introduced",
                "before": dict(untested),
                "after": {
                    "evidence": "contested",
                    "scope": "Mechanism pilot.",
                    "disposition": "disputed",
                    "maturity": "provisional",
                },
                "note": "The mechanism question opens with conflicting evidence.",
                "evidence_refs": [{"path": "b.csv", "locator": "row 3"}],
            },
        ]
    )
    return data


def uncertain_claims_dataset():
    data = valid_dataset()
    data["threads"].append({"id": "T2", "name": "Secondary"})
    data["claims"].extend(
        [
            {
                "id": "C2",
                "thread_id": "T2",
                "statement": "Claim with insufficient evidence.",
            },
            {
                "id": "C3",
                "thread_id": "T2",
                "statement": "Claim with contested evidence.",
            },
        ]
    )
    data["rounds"][0]["thread_ids"].append("T2")
    data["rounds"][0]["claim_changes"].append(
        {
            "claim_id": "C2",
            "change": "introduced",
            "before": {
                "evidence": "untested",
                "scope": "Not yet stated.",
                "disposition": "proposed",
                "maturity": "unassessed",
            },
            "after": {
                "evidence": "insufficient",
                "scope": "Pilot only.",
                "disposition": "proposed",
                "maturity": "provisional",
            },
            "note": "Introduced with insufficient evidence.",
            "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
        }
    )
    data["rounds"][1]["thread_ids"].append("T2")
    data["rounds"][1]["claim_changes"].append(
        {
            "claim_id": "C3",
            "change": "introduced",
            "before": {
                "evidence": "untested",
                "scope": "Not yet stated.",
                "disposition": "proposed",
                "maturity": "unassessed",
            },
            "after": {
                "evidence": "contested",
                "scope": "Disputed scope.",
                "disposition": "disputed",
                "maturity": "provisional",
            },
            "note": "Introduced as contested.",
            "evidence_refs": [{"path": "b.csv", "locator": "row 3"}],
        }
    )
    return data


def stalled_dataset():
    data = valid_dataset()
    data["envelope"]["round_ids"] += ["03", "04"]
    for number, effect in (("03", "spin"), ("04", "unclear")):
        data["rounds"].append(
            {
                "id": number,
                "title": f"Round {number}",
                "primary_effect": effect,
                "effects": [effect],
                "thread_ids": ["T1"],
                "summary": f"Round {number} summary.",
                "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
                "claim_changes": [],
            }
        )
    return data


def peripheral_thread_dataset():
    data = valid_dataset()
    data["threads"].append({"id": "T2", "name": "Peripheral"})
    data["rounds"][1]["thread_ids"].append("T2")
    return data


class InsightsTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = pathlib.Path(self._tmp.name)
        (self.root / "a.csv").write_text(
            "group,estimate\nbase,0.42\nother,0.10\n", encoding="utf-8"
        )
        (self.root / "b.csv").write_text(
            "group,estimate\nbase,0.52\nother,0.10\nextra,0.20\n",
            encoding="utf-8",
        )


class DemoStyleInsightsTests(InsightsTestBase):
    def test_examples_demo_overview_recent_attention_direction(self):
        data = json.loads(
            (ROOT / "examples" / "demo" / "audit.json").read_text(encoding="utf-8")
        )
        self.assertEqual(validate_dataset(data), [])
        verification = run_verification(
            data,
            ROOT / "examples" / "demo" / "research",
            checked_at="2026-12-30T12:00:00Z",
        )
        insights = build_insights(data, verification=verification)
        stats = insights["stats"]
        self.assertEqual(stats["rounds"], 12)
        self.assertEqual(stats["threads"], 3)
        self.assertEqual(stats["claims"], 3)
        self.assertEqual(stats["corrections"], 2)
        self.assertEqual(stats["insufficient_claims"], 1)
        self.assertEqual(stats["mixed_claims"], 1)
        self.assertEqual(stats["contested_claims"], 0)
        self.assertEqual(stats["claim_changes"], 11)
        self.assertEqual(stats["claims_without_state"], 0)
        self.assertEqual(stats["dominant_primary_count"], 4)
        self.assertEqual(stats["dominant_primary_labels"], ["深化"])

        overview = insights["overview"]
        self.assertIn("headline", overview)
        self.assertEqual(len(overview["paragraphs"]), 2)
        first, second = overview["paragraphs"]
        self.assertIn("12 个已审计轮次", first)
        self.assertIn("3 个线程", first)
        self.assertIn("3 条主张", first)
        self.assertIn("主标签最多的是“深化”（4 轮）", first)
        self.assertIn("2 轮", first)
        self.assertIn("最近 5 轮主标签", first)
        self.assertIn("修正", first)
        self.assertIn("证据不足 1 条", second)
        self.assertIn("混合 1 条", second)
        self.assertIn("不等于主张为假", second)
        self.assertIn("证据核验部分通过", second)
        self.assertIn("1/12", second)

        recent = insights["recent_rounds"]
        self.assertEqual(recent["order"], "chronological")
        self.assertEqual(
            [item["round_id"] for item in recent["items"]],
            ["08", "09", "10", "11", "12"],
        )
        last = recent["items"][-1]
        self.assertEqual(last["title"], "Change the outcome definition")
        self.assertEqual(last["primary_effect"], "correct")
        self.assertEqual(last["primary_label"], "修正")
        self.assertEqual(last["claim_summary"], "C-main 范围收窄")
        self.assertEqual(last["claim_changes"][0]["claim_id"], "C-main")
        stalled_round = recent["items"][2]
        self.assertEqual(stalled_round["round_id"], "10")
        self.assertEqual(stalled_round["claim_summary"], "无主张状态变化")
        self.assertFalse(stalled_round["has_claim_changes"])

        coverage = insights["l3_coverage"]
        self.assertEqual(coverage["verification_status"], "partial")
        self.assertEqual(coverage["covered_rounds"], 1)
        self.assertEqual(coverage["total_rounds"], 12)
        self.assertEqual(coverage["approved_groups"], 1)
        self.assertEqual(coverage["failed_groups"], 0)
        self.assertFalse(coverage["needs_reaudit"])

        attention = insights["attention_all"]
        kinds = {item["kind"] for item in attention}
        self.assertIn("l3_coverage_gap", kinds)
        self.assertIn("claim_evidence_insufficient", kinds)
        self.assertIn("claim_evidence_mixed", kinds)
        gap = next(item for item in attention if item["kind"] == "l3_coverage_gap")
        self.assertEqual(gap["category"], "coverage_gap")
        self.assertIn("1/12 轮", gap["text"])
        self.assertIn("01", gap["round_ids"])
        insufficient = next(
            item for item in attention if item["kind"] == "claim_evidence_insufficient"
        )
        self.assertEqual(insufficient["category"], "claim_uncertainty")
        self.assertEqual(insufficient["claim_id"], "C-mechanism")
        self.assertEqual(insufficient["round_id"], "08")
        self.assertIn("不等于主张为假", insufficient["text"])
        self.assertEqual(insights["attention_counts"]["total"], len(attention))
        self.assertEqual(
            insights["attention_counts"]["by_category"]["claim_uncertainty"], 2
        )
        self.assertEqual(
            insights["attention_counts"]["by_category"]["coverage_gap"], 1
        )
        self.assertLessEqual(len(insights["attention"]), 6)

        direction = insights["direction"]
        self.assertIn("不是研究真值", direction["disclaimer"])
        self.assertIn("需要研究者", direction["disclaimer"])
        self.assertEqual(
            [row["thread_name"] for row in direction["main_threads"]],
            [
                "Retrieval practice effect",
                "Robustness and measurement",
                "Mechanism: retrieval difficulty",
            ],
        )
        self.assertEqual(direction["main_threads"][0]["claim_change_count"], 6)
        self.assertEqual(direction["side_branches"], [])
        self.assertIsNone(direction["stalled_run"])
        # C-mechanism was introduced in round 07, outside the last-five window.
        self.assertEqual(direction["recent_new_claims"], [])
        signal_kinds = {signal["kind"] for signal in direction["signals"]}
        self.assertIn("main_threads", signal_kinds)
        self.assertNotIn("recent_new_claims", signal_kinds)
        self.assertNotIn("stalled_run", signal_kinds)
        # Evolution data is additive and does not disturb the demo direction data.
        evolution = insights["evolution"]
        self.assertEqual(evolution["kind"], "research_evolution")
        self.assertEqual(
            [item["claim_id"] for item in evolution["claim_timelines"]],
            ["C-main", "C-robustness", "C-mechanism"],
        )
        self.assertFalse(evolution["goal_association"]["available"])

    def test_demo_narrative_is_extractive_and_grounded(self):
        data = json.loads(
            (ROOT / "examples" / "demo" / "audit.json").read_text(encoding="utf-8")
        )
        narrative = build_insights(data)["narrative"]

        self.assertEqual(narrative["kind"], "extractive_record_summary")
        self.assertEqual(narrative["window"], 5)
        self.assertEqual(
            narrative["window_round_ids"], ["08", "09", "10", "11", "12"]
        )
        self.assertEqual(narrative["sentence_count"], len(narrative["sentences"]))
        self.assertGreaterEqual(narrative["sentence_count"], 2)
        self.assertLessEqual(narrative["sentence_count"], 4)

        text = narrative["text"]
        self.assertTrue(text.startswith("最近 5 轮（08–12）"))
        for title in (
            "Add a feedback-timing manipulation",
            "Repeat a scoring specification",
            "Check the six-month follow-up",
            "Recover the follow-up sample",
            "Change the outcome definition",
        ):
            self.assertIn(title, text)
        self.assertIn("C-main", text)
        self.assertIn("C-mechanism", text)
        self.assertIn("范围收窄", text)
        self.assertIn("支持增强", text)
        self.assertIn("证据不足", text)
        self.assertIn("混合", text)
        self.assertIn("不等于主张为假", text)
        self.assertIn("Retrieval practice effect", text)
        self.assertIn("Robustness and measurement", text)
        self.assertIn("结构化记录的抽取", narrative["disclaimer"])
        self.assertIn("不是新的科研判断", narrative["disclaimer"])

        self.assertEqual(narrative["goal"]["level_label"], "终极目标")
        self.assertEqual(
            narrative["goal"]["statement"],
            "Does retrieval practice improve delayed exam performance relative to rereading?",
        )
        self.assertEqual(
            [theme["round_id"] for theme in narrative["themes"]],
            ["08", "09", "10", "11", "12"],
        )
        self.assertEqual(
            narrative["themes"][0]["title"], "Add a feedback-timing manipulation"
        )
        self.assertIn(
            "The mechanism thread gains a first test",
            narrative["themes"][0]["summary"],
        )
        # C-mechanism was introduced in round 07, outside the recent window.
        self.assertEqual(narrative["new_claims"], [])
        self.assertEqual(
            [(item["claim_id"], item["change"]) for item in narrative["weakened_claims"]],
            [("C-mechanism", "narrowed"), ("C-main", "narrowed")],
        )
        self.assertEqual(
            [(item["claim_id"], item["evidence"]) for item in narrative["uncertain_claims"]],
            [("C-main", "mixed"), ("C-mechanism", "insufficient")],
        )
        self.assertEqual(
            [point["kind"] for point in narrative["changed_points"]],
            ["themes", "claims", "evidence"],
        )
        self.assertEqual(len(narrative["changed_points"]), 3)
        self.assertIn("C-main", narrative["changed_points"][1]["text"])
        self.assertIn("C-mechanism", narrative["changed_points"][1]["text"])
        self.assertIn("最新证据状态待定", narrative["changed_points"][2]["text"])

    def test_zero_l3_coverage_is_not_described_as_verified(self):
        data = valid_dataset()
        verification = run_verification(data, self.root)
        insights = build_insights(data, verification=verification)
        coverage = insights["l3_coverage"]
        self.assertEqual(coverage["verification_status"], "partial")
        self.assertEqual(coverage["covered_rounds"], 0)
        self.assertEqual(coverage["total_rounds"], 2)
        self.assertEqual(coverage["percent"], 0.0)
        self.assertEqual(insights["stats"]["l3_covered_rounds"], 0)
        overview = " ".join(insights["overview"]["paragraphs"])
        self.assertIn("证据核验部分通过", overview)
        self.assertIn("L3 覆盖 0/2 轮", overview)
        self.assertNotIn("证据核验通过", overview)
        gap = next(
            item
            for item in insights["attention_all"]
            if item["kind"] == "l3_coverage_gap"
        )
        self.assertIn("0/2 轮", gap["text"])
        self.assertEqual(sorted(gap["round_ids"]), ["01", "02"])
        # A warning, not a claim that the claims are false.
        self.assertIn("不等于主张为假", gap["text"])

    def test_failed_l3_verification_is_evidence_conflict_attention(self):
        data = checked_dataset()
        data["rounds"][1]["value_checks"][0]["assertions"][0]["expected"] = 99
        verification = run_verification(data, self.root)
        insights = build_insights(data, verification=verification)
        self.assertEqual(insights["l3_coverage"]["verification_status"], "failed")
        failed = [
            item for item in insights["attention_all"] if item["kind"] == "l3_failed"
        ]
        self.assertEqual(len(failed), 1)
        item = failed[0]
        self.assertEqual(item["category"], "evidence_conflict")
        self.assertEqual(item["severity"], "critical")
        self.assertEqual(item["round_id"], "02")
        self.assertEqual(item["check_id"], "V-02-1")
        self.assertIn("未通过", item["text"])
        self.assertIn("base estimate in b.csv is positive", item["text"])
        self.assertIn("not greater than expected 99", item["text"])
        self.assertEqual(insights["attention"][0]["kind"], "l3_failed")
        # A failed L3 group is a conflict; it is not a coverage gap item.
        self.assertNotIn(
            "l3_coverage_gap",
            {entry["kind"] for entry in insights["attention_all"]},
        )
        self.assertIn("证据核验未通过", insights["overview"]["paragraphs"][1])

    def test_unverified_rounds_are_not_called_false_claims(self):
        data = checked_dataset()
        data["rounds"][1]["value_checks"] = []
        verification = run_verification(data, self.root)
        insights = build_insights(data, verification=verification)
        gap = next(
            item
            for item in insights["attention_all"]
            if item["kind"] == "l3_coverage_gap"
        )
        self.assertEqual(gap["category"], "coverage_gap")
        self.assertEqual(gap["round_ids"], ["02"])
        self.assertIn("1/2 轮", gap["text"])
        self.assertIn("尚未核验 1 轮", gap["text"])
        self.assertIn("尚未核验", gap["text"])
        self.assertNotIn("证据核验通过", " ".join(insights["overview"]["paragraphs"]))


class ClaimAndDirectionInsightsTests(InsightsTestBase):
    def test_insufficient_and_contested_claims_are_flagged_honestly(self):
        data = uncertain_claims_dataset()
        self.assertEqual(validate_dataset(data), [])
        insights = build_insights(data)
        stats = insights["stats"]
        self.assertEqual(stats["claims"], 3)
        self.assertEqual(stats["insufficient_claims"], 1)
        self.assertEqual(stats["contested_claims"], 1)
        self.assertEqual(stats["mixed_claims"], 0)
        self.assertIn("证据不足 1 条", insights["overview"]["paragraphs"][1])
        self.assertIn("有争议 1 条", insights["overview"]["paragraphs"][1])
        items = {
            item["kind"]: item
            for item in insights["attention_all"]
            if item["kind"].startswith("claim_evidence_")
        }
        self.assertEqual(
            set(items), {"claim_evidence_insufficient", "claim_evidence_contested"}
        )
        self.assertEqual(items["claim_evidence_insufficient"]["claim_id"], "C2")
        self.assertEqual(items["claim_evidence_contested"]["claim_id"], "C3")
        for item in items.values():
            self.assertEqual(item["category"], "claim_uncertainty")
            self.assertIn("不等于主张为假", item["text"])
            self.assertIn("需研究者复核", item["text"])

    def test_claim_change_warnings_are_advisory_attention(self):
        data = valid_dataset()
        data["rounds"][0]["claim_changes"][0]["after"]["evidence"] = "supported"
        data["rounds"][1]["claim_changes"][0]["before"]["evidence"] = "supported"
        data["rounds"][1]["claim_changes"][0]["after"]["evidence"] = "insufficient"
        self.assertEqual(validate_dataset(data), [])
        insights = build_insights(data)
        self.assertEqual(insights["stats"]["claim_warnings"], 1)
        warnings = [
            item
            for item in insights["attention_all"]
            if item["kind"] == "claim_warning"
        ]
        self.assertEqual(len(warnings), 1)
        warning = warnings[0]
        self.assertEqual(warning["category"], "claim_uncertainty")
        self.assertEqual(warning["round_id"], "02")
        self.assertEqual(warning["claim_id"], "C1")
        self.assertIn("方向提醒", warning["text"])
        self.assertIn("strengthened but evidence moved", warning["detail"])
        self.assertIn("方向提醒", insights["overview"]["paragraphs"][1])

    def test_narrative_reports_new_weakened_and_uncertain_claims(self):
        data = narrative_change_dataset()
        self.assertEqual(validate_dataset(data), [])
        insights = build_insights(data)
        narrative = insights["narrative"]
        text = narrative["text"]

        self.assertEqual(narrative["window"], 2)
        self.assertEqual(
            [item["claim_id"] for item in narrative["new_claims"]],
            ["C1", "C2", "C3"],
        )
        self.assertEqual(
            [(item["claim_id"], item["change"]) for item in narrative["weakened_claims"]],
            [("C2", "weakened")],
        )
        self.assertIn("新提出", text)
        self.assertIn("支持削弱", text)
        self.assertIn(
            "Prior-attainment adjustment weakens the association.", text
        )
        self.assertIn("C3", text)
        self.assertIn("证据不足", text)
        self.assertIn("有争议", text)
        self.assertEqual(
            [(item["claim_id"], item["evidence"]) for item in narrative["uncertain_claims"]],
            [("C2", "insufficient"), ("C3", "contested")],
        )
        self.assertGreaterEqual(narrative["sentence_count"], 2)
        self.assertLessEqual(narrative["sentence_count"], 4)

        points = narrative["changed_points"]
        self.assertEqual([point["kind"] for point in points], ["themes", "claims", "evidence"])
        self.assertIn("C2：第 01 轮新提出、第 02 轮支持削弱", points[1]["text"])
        self.assertIn("C3：第 02 轮新提出", points[1]["text"])
        self.assertIn("C2（证据不足，第 02 轮）", points[2]["text"])
        self.assertIn("C3（有争议，第 02 轮）", points[2]["text"])
        self.assertEqual(points[1]["claim_ids"], ["C1", "C2", "C3"])

    def test_narrative_cites_last_recorded_change_when_recent_window_is_quiet(self):
        data = valid_dataset()
        data["envelope"]["round_ids"] += ["03", "04", "05", "06"]
        data["rounds"][1]["primary_effect"] = "maintain"
        data["rounds"][1]["effects"] = ["maintain"]
        data["rounds"][1]["effect_basis"] = []
        data["rounds"][1]["claim_changes"] = []
        for number in ("03", "04", "05", "06"):
            data["rounds"].append(
                {
                    "id": number,
                    "title": f"Maintenance check {number}",
                    "primary_effect": "maintain",
                    "effects": ["maintain"],
                    "thread_ids": ["T1"],
                    "summary": (
                        f"Maintenance check {number} recorded no new claim state."
                    ),
                    "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
                    "claim_changes": [],
                }
            )
        self.assertEqual(validate_dataset(data), [])
        narrative = build_insights(data)["narrative"]

        self.assertEqual(
            narrative["window_round_ids"], ["02", "03", "04", "05", "06"]
        )
        self.assertEqual(narrative["new_claims"], [])
        self.assertEqual(narrative["weakened_claims"], [])
        self.assertIn("最近 5 轮没有记录主张状态变化", narrative["text"])
        self.assertIn("最近一次已记录的主张变化是第 01 轮 C1 提出", narrative["text"])
        self.assertIn("The first pilot suggests", narrative["text"])
        claims_point = narrative["changed_points"][1]
        self.assertEqual(claims_point["kind"], "claims")
        self.assertIn(
            "最近一次已记录的主张变化：C1 在第 01 轮提出", claims_point["text"]
        )
        self.assertEqual(claims_point["round_ids"], ["01"])
        self.assertEqual(claims_point["claim_ids"], ["C1"])
        self.assertLessEqual(narrative["sentence_count"], 4)

    def test_stalled_rounds_signal_is_structural_but_not_attention(self):
        data = stalled_dataset()
        self.assertEqual(validate_dataset(data), [])
        insights = build_insights(data)
        stalled = insights["direction"]["stalled_run"]
        self.assertIsNotNone(stalled)
        self.assertEqual(stalled["round_ids"], ["03", "04"])
        self.assertEqual(stalled["round_count"], 2)
        self.assertEqual(stalled["labels"], ["打转", "无法判断"])
        self.assertIn("记录层面没有状态变化", stalled["note"])
        self.assertIn("不构成停滞、低效或方向判断", stalled["note"])
        self.assertEqual(insights["stats"]["trailing_low_yield_rounds"], 2)
        self.assertEqual(insights["stats"]["recent_spin"], 1)
        self.assertEqual(insights["stats"]["recent_unclear"], 1)
        signal = next(
            item for item in insights["direction"]["signals"] if item["kind"] == "stalled_run"
        )
        self.assertEqual(signal["round_ids"], ["03", "04"])
        attention = [
            item
            for item in insights["attention_all"]
            if item["category"] == "direction"
        ]
        self.assertEqual(attention, [])
        self.assertEqual(
            insights["attention_counts"]["by_category"]["direction"], 0
        )
        # Direction / no-state-change clues live in the evolution + direction
        # views, not in the user-facing attention list.
        repetition = insights["evolution"]["repetition"]
        self.assertEqual(repetition["candidate_round_ids"], ["03", "04"])
        self.assertEqual(
            repetition["no_state_change_runs"][0]["round_ids"], ["03", "04"]
        )
        for candidate in repetition["candidates"]:
            self.assertIn("no_claim_changes", candidate["reasons"])
            self.assertIn("low_yield_tone", candidate["reasons"])
        self.assertIn("复现", repetition["disclaimer"])
        self.assertIn("不是研究真值", insights["direction"]["disclaimer"])
        self.assertIn("行动指引", insights["direction"]["disclaimer"])

    def test_peripheral_thread_is_a_side_branch_not_the_main_thread(self):
        data = peripheral_thread_dataset()
        self.assertEqual(validate_dataset(data), [])
        insights = build_insights(data)
        side = insights["direction"]["side_branches"]
        self.assertEqual(len(side), 1)
        self.assertEqual(side[0]["thread_id"], "T2")
        self.assertEqual(side[0]["thread_name"], "Peripheral")
        self.assertEqual(side[0]["rounds_involved"], ["02"])
        self.assertEqual(side[0]["claim_change_count"], 0)
        self.assertEqual(side[0]["claim_count"], 0)
        self.assertNotIn(
            "T2", [row["thread_id"] for row in insights["direction"]["main_threads"]]
        )
        signal = next(
            item
            for item in insights["direction"]["signals"]
            if item["kind"] == "side_branches"
        )
        self.assertIn("Peripheral", signal["text"])
        self.assertIn("02", signal["text"])
        self.assertIn("没有记录任何主张状态变化", signal["text"])
        self.assertEqual(insights["stats"]["threads"], 2)
        # Side branches are structural clues, not headline attention conflicts.
        self.assertNotIn(
            "side_branches",
            {item["kind"] for item in insights["attention_all"]},
        )

    def test_recent_low_yield_run_moves_to_evolution_candidates(self):
        data = stalled_dataset()
        data["envelope"]["round_ids"].append("05")
        data["rounds"].append(
            {
                "id": "05",
                "title": "Return to the main claim",
                "primary_effect": "deepen",
                "effects": ["deepen"],
                "thread_ids": ["T1"],
                "summary": "Recorded a new claim state after two low-yield rounds.",
                "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
                "effect_basis": [
                    {
                        "effect": "deepen",
                        "basis": "support_gained",
                        "claim_id": "C1",
                        "note": "The main claim returned after two low-yield rounds.",
                    }
                ],
                "claim_changes": [
                    {
                        "claim_id": "C1",
                        "change": "strengthened",
                        "before": {
                            "evidence": "supported",
                            "scope": "Synthetic main comparison, immediate recall.",
                            "disposition": "active",
                            "maturity": "tested",
                        },
                        "after": {
                            "evidence": "supported",
                            "scope": "Synthetic main comparison, immediate recall.",
                            "disposition": "active",
                            "maturity": "replicated",
                        },
                        "note": "A replication strengthens the main claim after two low-yield rounds.",
                        "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
                    }
                ],
            }
        )
        self.assertEqual(validate_dataset(data), [])
        insights = build_insights(data)
        # The low-yield run is recent but no longer trails the record.
        self.assertIsNone(insights["direction"]["stalled_run"])
        attention = [
            item
            for item in insights["attention_all"]
            if item["category"] == "direction"
        ]
        self.assertEqual(attention, [])
        repetition = insights["evolution"]["repetition"]
        self.assertEqual(repetition["candidate_round_ids"], ["03", "04"])
        self.assertEqual(
            repetition["no_state_change_runs"],
            [{"round_ids": ["03", "04"], "round_count": 2, "recent": True}],
        )
        self.assertIn("no_claim_changes", repetition["candidates"][0]["reasons"])
        self.assertIn(
            "不是停滞、低效或方向判断", repetition["non_judgment_note"]
        )

    def test_recent_new_claims_and_expand_pattern(self):
        data = valid_dataset()
        data["envelope"]["round_ids"].append("03")
        data["rounds"][1]["primary_effect"] = "expand"
        data["rounds"][1]["effects"] = ["expand", "maintain"]
        data["rounds"][1]["effect_basis"] = []
        data["rounds"].append(
            {
                "id": "03",
                "title": "Open another question",
                "primary_effect": "expand",
                "effects": ["expand"],
                "thread_ids": ["T1"],
                "summary": "Opened a follow-up question.",
                "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
                "claim_changes": [
                    {
                        "claim_id": "C1",
                        "change": "unchanged",
                        "before": {
                            "evidence": "supported",
                            "scope": "Synthetic main comparison, immediate recall.",
                            "disposition": "active",
                            "maturity": "tested",
                        },
                        "after": {
                            "evidence": "supported",
                            "scope": "Synthetic main comparison, immediate recall.",
                            "disposition": "active",
                            "maturity": "tested",
                        },
                        "note": "No state change recorded while opening a new question.",
                        "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
                    }
                ],
            }
        )
        self.assertEqual(validate_dataset(data), [])
        insights = build_insights(data)
        pattern = insights["direction"]["recent_expand_pattern"]
        self.assertEqual(pattern["window"], 3)
        self.assertEqual(pattern["count"], 3)
        self.assertTrue(pattern["dominant"])
        self.assertEqual(pattern["expand_round_ids"], ["01", "02", "03"])
        kinds = {signal["kind"] for signal in insights["direction"]["signals"]}
        self.assertIn("recent_expand_pattern", kinds)
        self.assertEqual(insights["stats"]["recent_expansions"], 3)
        self.assertEqual(insights["stats"]["recent_window"], 3)
        new_claims = insights["direction"]["recent_new_claims"]
        self.assertEqual([entry["claim_id"] for entry in new_claims], ["C1"])


class EmptyAndMonitorInsightsTests(InsightsTestBase):
    def test_empty_draft_is_handled(self):
        data = valid_dataset()
        data["rounds"] = []
        data["threads"] = []
        data["claims"] = []
        data["envelope"]["round_ids"] = ["01", "02"]
        insights = build_insights(data)
        self.assertEqual(insights["stats"]["rounds"], 0)
        self.assertEqual(insights["stats"]["threads"], 0)
        self.assertEqual(insights["stats"]["claims"], 0)
        self.assertEqual(insights["recent_rounds"]["items"], [])
        self.assertEqual(insights["recent_rounds"]["label"], "")
        overview = " ".join(insights["overview"]["paragraphs"])
        self.assertIn("尚无已审计轮次", overview)
        self.assertIn("计划轮次", overview)
        self.assertIn("证据核验尚未运行", overview)
        self.assertEqual(insights["l3_coverage"]["total_rounds"], 0)
        self.assertEqual(insights["l3_coverage"]["verification_status"], "not_run")
        self.assertEqual(insights["direction"]["main_threads"], [])
        self.assertEqual(insights["direction"]["side_branches"], [])
        self.assertEqual(insights["direction"]["signals"], [])
        self.assertIn("不足以形成方向性线索", insights["direction"]["empty_note"])
        evolution = insights["evolution"]
        self.assertTrue(evolution["empty"])
        self.assertEqual(evolution["claim_timelines"], [])
        self.assertEqual(evolution["thread_evolution"]["threads"], [])
        self.assertFalse(evolution["goal_association"]["available"])
        self.assertEqual(evolution["convergence"]["series"], [])
        self.assertEqual(evolution["repetition"]["candidates"], [])
        kinds = {item["kind"] for item in insights["attention_all"]}
        self.assertIn("verification_not_run", kinds)
        self.assertIn("no_audited_rounds", kinds)
        self.assertEqual(insights["monitor"]["available"], False)
        self.assertEqual(insights["monitor"]["summary"], [])
        self.assertFalse(insights["monitor"]["change_impact"]["available"])
        self.assertFalse(insights["monitor"]["material_scope"]["available"])
        self.assertFalse(insights["monitor"]["storage"]["available"])

    def test_empty_and_claimless_narratives_do_not_fabricate(self):
        empty = valid_dataset()
        empty["rounds"] = []
        empty["threads"] = []
        empty["claims"] = []
        empty["envelope"]["round_ids"] = ["01", "02"]
        narrative = build_insights(empty)["narrative"]
        self.assertTrue(narrative["empty"])
        self.assertEqual(narrative["themes"], [])
        self.assertEqual(narrative["new_claims"], [])
        self.assertEqual(narrative["weakened_claims"], [])
        self.assertEqual(narrative["uncertain_claims"], [])
        self.assertEqual(narrative["changed_points"], [])
        self.assertEqual(narrative["sentence_count"], 1)
        self.assertIn("尚无已审计轮次", narrative["text"])
        self.assertIn("暂无可抽取", narrative["text"])
        self.assertNotIn("C1", narrative["text"])
        self.assertNotIn("新提出", narrative["text"])

        claimless = valid_dataset()
        claimless["claims"] = []
        for round_item in claimless["rounds"]:
            round_item["claim_changes"] = []
            round_item["effect_basis"] = []
        narrative = build_insights(claimless)["narrative"]
        self.assertFalse(narrative["empty"])
        self.assertIn("First", narrative["text"])
        self.assertIn("Second", narrative["text"])
        self.assertIn("尚无主张级状态", narrative["text"])
        self.assertNotIn("C1", narrative["text"])
        self.assertNotIn("新提出", narrative["text"])
        self.assertEqual(narrative["new_claims"], [])
        self.assertEqual(narrative["uncertain_claims"], [])
        self.assertEqual(
            [point["kind"] for point in narrative["changed_points"]],
            ["themes", "claims"],
        )
        self.assertIn(
            "尚无主张级状态", narrative["changed_points"][1]["text"]
        )

    def test_monitor_first_run(self):
        monitor_info = {
            "monitor_version": "0.1",
            "run_id": "run-1",
            "run_index": 1,
            "is_first_run": True,
            "generated_at": "2026-12-30T10:00:00Z",
            "reused_audit": False,
            "check_only": False,
            "force_audit": False,
            "round_inference": {
                "method": "audit-round-ids",
                "confidence": 0.9,
                "assumptions": ["round ids are ordered"],
            },
            "new_round_ids": [],
            "changed_files": [],
            "affected_round_ids": [],
            "changes_since_previous": [],
            "previous_run": None,
            "agent": "codex",
            "snapshot": {
                "case_id": "demo",
                "file_count": 3,
                "fingerprint": "abcdef0123456789",
                "created_at": "2026-12-30T09:59:00Z",
            },
        }
        insights = build_insights(valid_dataset(), monitor_info=monitor_info)
        monitor = insights["monitor"]
        self.assertTrue(monitor["available"])
        self.assertTrue(monitor["is_first_run"])
        self.assertEqual(monitor["run_index"], 1)
        self.assertEqual(monitor["run_label"], "首次监测")
        first = monitor["summary"][0]
        self.assertIn("首次监测运行", first)
        self.assertIn("没有上次运行可比较", first)
        self.assertEqual(monitor["new_round_ids"], [])
        self.assertEqual(monitor["snapshot_short"], "abcdef012345")
        self.assertEqual(monitor["snapshot"]["file_count"], 3)
        self.assertIn("abcdef012345", monitor["snapshot_summary"])
        self.assertIn("3 个文件", monitor["snapshot_summary"])
        self.assertIn("2026-12-30T09:59:00Z", monitor["snapshot_summary"])
        inference = monitor["round_inference"]
        self.assertEqual(inference["method"], "audit-round-ids")
        self.assertEqual(inference["confidence"], 0.9)
        self.assertEqual(inference["assumptions"], ["round ids are ordered"])
        self.assertIn("audit-round-ids", monitor["round_inference_summary"])
        self.assertIn("round ids are ordered", monitor["round_inference_summary"])
        self.assertEqual(monitor["agent"], "codex")
        self.assertTrue(any("审计智能体：codex" in line for line in monitor["summary"]))

    def test_monitor_incremental_changes(self):
        monitor_info = {
            "run_id": "run-2",
            "run_index": 2,
            "is_first_run": False,
            "generated_at": "2026-12-31T10:00:00Z",
            "reused_audit": True,
            "check_only": True,
            "force_audit": False,
            "round_inference": {
                "method": "audit-round-ids",
                "confidence": "high",
                "assumptions": ["new round ids sort after existing ids"],
            },
            "new_round_ids": ["03", "04"],
            "changed_files": ["results/main.csv", "notes/rounds.md"],
            "affected_round_ids": ["02"],
            "changes_since_previous": {
                "labels": ["round 02: deepen -> maintain"],
                "claims": ["C-main: supported -> insufficient"],
            },
            "previous_run": {"run_index": 1, "generated_at": "2026-12-30T10:00:00Z"},
            "agent": "codex",
            "snapshot": {
                "case_id": "demo",
                "file_count": 4,
                "fingerprint": "0011223344556677",
                "created_at": "2026-12-31T09:59:00Z",
            },
        }
        insights = build_insights(valid_dataset(), monitor_info=monitor_info)
        monitor = insights["monitor"]
        self.assertTrue(monitor["available"])
        self.assertFalse(monitor["is_first_run"])
        self.assertEqual(monitor["run_label"], "自上次监测")
        self.assertEqual(monitor["new_round_ids"], ["03", "04"])
        self.assertEqual(monitor["new_round_count"], 2)
        self.assertEqual(monitor["changed_files"], ["results/main.csv", "notes/rounds.md"])
        self.assertEqual(monitor["changed_file_count"], 2)
        self.assertEqual(monitor["affected_round_ids"], ["02"])
        self.assertEqual(monitor["affected_round_count"], 1)
        self.assertTrue(monitor["reused_audit"])
        self.assertTrue(monitor["check_only"])
        self.assertEqual(monitor["audit_mode"], "check-only：仅检查证据与快照，未重新审计")
        joined = "\n".join(monitor["summary"])
        self.assertIn("自上次监测：新增 2 轮（03、04）", joined)
        self.assertIn("变更 2 个文件", joined)
        self.assertIn("results/main.csv", joined)
        self.assertIn("受影响既有轮次 1 个（02）", joined)
        self.assertIn("自上次监测的变化记录", joined)
        self.assertIn("round 02: deepen -> maintain", joined)
        self.assertIn("C-main: supported -> insufficient", joined)
        self.assertIn("上次运行", joined)
        changes = monitor["changes_since_previous"]
        self.assertTrue(changes["present"])
        self.assertEqual(changes["total"], 2)
        self.assertEqual(changes["labels"], ["round 02: deepen -> maintain"])
        self.assertEqual(changes["claims"], ["C-main: supported -> insufficient"])
        self.assertEqual(monitor["snapshot_short"], "001122334455")
        self.assertEqual(insights["stats"]["monitor_new_rounds"], 2)
        self.assertEqual(insights["stats"]["monitor_changed_files"], 2)
        self.assertEqual(insights["stats"]["monitor_affected_rounds"], 1)
        self.assertEqual(insights["stats"]["monitor_changes_since_previous"], 2)
        self.assertIn("假设", monitor["round_inference_summary"])

    def test_monitor_incremental_audit_reuse(self):
        monitor_info = {
            "run_index": 2,
            "is_first_run": False,
            "reused_audit": False,
            "check_only": False,
            "force_audit": False,
            "incremental_audit": True,
            "reused_round_ids": ["01", "02"],
            "new_round_ids": ["03"],
            "changed_files": [],
            "affected_round_ids": [],
            "changes_since_previous": [],
        }
        monitor = build_insights(valid_dataset(), monitor_info=monitor_info)["monitor"]
        self.assertTrue(monitor["incremental_audit"])
        self.assertEqual(monitor["reused_round_ids"], ["01", "02"])
        self.assertEqual(monitor["reused_round_count"], 2)
        self.assertEqual(
            monitor["summary"][0],
            "增量审计：复用旧 2 轮（01、02），仅审计新增 1 轮（03）。",
        )
        self.assertEqual(
            monitor["audit_mode"], "增量审计：复用既有轮次，仅审计新增轮次"
        )
        joined = "\n".join(monitor["summary"])
        self.assertNotIn("增量审计：复用既有轮次，仅审计新增轮次", joined)
        self.assertNotIn("已重新运行审计", joined)
        self.assertNotIn("强制重新审计", joined)

        absent = build_insights(valid_dataset())["monitor"]
        self.assertFalse(absent["incremental_audit"])
        self.assertEqual(absent["reused_round_ids"], [])
        self.assertEqual(absent["reused_round_count"], 0)

    def test_monitor_none_and_malformed_are_handled(self):
        insights = build_insights(valid_dataset())
        monitor = insights["monitor"]
        self.assertFalse(monitor["available"])
        self.assertIn("未提供监测运行信息", monitor["note"])
        self.assertEqual(monitor["summary"], [])
        self.assertIsNone(monitor["round_inference"])
        self.assertEqual(monitor["new_round_ids"], [])
        self.assertFalse(monitor["changes_since_previous"]["present"])
        for malformed in ("not-a-dict", 42, []):
            result = build_insights(valid_dataset(), monitor_info=malformed)
            self.assertFalse(result["monitor"]["available"])

    def test_check_only_drift_from_monitor_is_critical_reaudit_attention(self):
        data = checked_dataset()
        verification = run_verification(
            data,
            self.root,
            drift={
                "status": "changed",
                "changed_files": ["a.csv"],
                "affected_round_ids": ["01"],
            },
        )
        monitor_info = {
            "run_index": 2,
            "is_first_run": False,
            "check_only": True,
            "reused_audit": True,
        }
        insights = build_insights(
            data, verification=verification, monitor_info=monitor_info
        )
        drift_items = [
            item
            for item in insights["attention_all"]
            if item["kind"] == "evidence_drift"
        ]
        self.assertEqual(len(drift_items), 1)
        item = drift_items[0]
        self.assertEqual(item["category"], "reaudit")
        self.assertEqual(item["severity"], "critical")
        self.assertIn("仅检查（check-only）快照与当前证据不一致", item["text"])
        self.assertTrue(item["check_only_stale"])
        self.assertTrue(insights["l3_coverage"]["needs_reaudit"])
        # The audit itself passed its checks; only the check-only baseline is stale.
        self.assertEqual(insights["l3_coverage"]["verification_status"], "partial")

    def test_insights_are_deterministic_and_do_not_mutate_inputs(self):
        from roundweft.insights import build_insights as build

        data = uncertain_claims_dataset()
        before = copy.deepcopy(data)
        monitor_info = {"run_index": 2, "new_round_ids": ["03"], "changed_files": ["a.csv"]}
        monitor_before = copy.deepcopy(monitor_info)
        first = build(data, monitor_info=monitor_info)
        second = build(data, monitor_info=monitor_info)
        self.assertEqual(first, second)
        self.assertEqual(data, before)
        self.assertEqual(monitor_info, monitor_before)
        json.dumps(first)


def documentation_signal(
    path="README.md",
    change="modified",
    severity="high",
    terms=None,
    matched_lines=None,
    note="关键词线索，未调用模型，未重新审计。",
):
    if terms is None:
        terms = ["sample leakage", "withdrawn"] if severity == "high" else ["error"]
    if matched_lines is None:
        matched_lines = [
            {
                "line": 12,
                "text": "Due to sample leakage, the baseline conclusion is withdrawn.",
                "terms": list(terms),
            }
        ]
    return {
        "path": path,
        "change": change,
        "severity": severity,
        "terms": list(terms),
        "matched_lines": matched_lines,
        "note": note,
    }


class DocumentationSignalInsightsTests(unittest.TestCase):
    def monitor_info(self, signals):
        return {
            "run_id": "run-2",
            "run_index": 2,
            "is_first_run": False,
            "generated_at": "2026-12-31T10:00:00Z",
            "reused_audit": True,
            "change_impact": {
                "summary": ["README.md 修改仅涉及文档，按策略复用上次审计。"],
                "model_called": False,
                "model_call_reason": "仅文档变更，按策略复用上次审计",
                "reused_round_ids": ["01", "02"],
                "reaudited_round_ids": [],
                "ignored_changes": [
                    {
                        "path": "README.md",
                        "change": "modified",
                        "reason": "documentation_metadata",
                    }
                ],
                "relevant_changes": [],
                "documentation_signals": signals,
            },
        }

    def attention_for(self, insights, kind="unmapped_documentation_risk"):
        return [
            item
            for item in insights["attention_all"]
            if item["kind"] == kind
        ]

    def test_high_signal_is_normalized_and_becomes_warning_monitoring_attention(self):
        raw = documentation_signal()
        monitor_info = self.monitor_info([raw])
        insights = build_insights(valid_dataset(), monitor_info=monitor_info)
        impact = insights["monitor"]["change_impact"]
        self.assertTrue(impact["available"])
        self.assertTrue(impact["documentation_signal_counts"]["available"])
        self.assertEqual(impact["documentation_signal_counts"]["total"], 1)
        self.assertEqual(impact["documentation_signal_counts"]["high"], 1)
        self.assertEqual(impact["documentation_signal_counts"]["medium"], 0)
        self.assertEqual(impact["documentation_signal_counts"]["high_paths"], ["README.md"])
        self.assertEqual(impact["documentation_signal_counts"]["medium_paths"], [])
        signal = impact["documentation_signals"][0]
        self.assertEqual(signal["path"], "README.md")
        self.assertEqual(signal["change"], "modified")
        self.assertEqual(signal["change_label"], "修改")
        self.assertEqual(signal["severity"], "high")
        self.assertEqual(signal["terms"], ["sample leakage", "withdrawn"])
        self.assertEqual(signal["matched_lines"][0]["line"], 12)
        self.assertIn("baseline conclusion is withdrawn", signal["matched_lines"][0]["text"])
        self.assertEqual(signal["note"], raw["note"])
        # Raw lines passed to attention text, not the whole old summary.
        self.assertEqual(insights["stats"]["monitor_documentation_signals"], 1)
        self.assertEqual(insights["stats"]["monitor_documentation_high"], 1)
        self.assertEqual(insights["stats"]["monitor_documentation_medium"], 0)

        items = self.attention_for(insights)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["category"], "monitoring")
        self.assertEqual(item["severity"], "warning")
        self.assertEqual(item["signal_severity"], "high")
        self.assertEqual(item["signal_paths"], ["README.md"])
        self.assertEqual(item["signal_terms"], ["sample leakage", "withdrawn"])
        self.assertEqual(item["signal_count"], 1)
        text = item["text"]
        for needle in (
            "未映射文档发生变更",
            "README.md",
            "sample leakage",
            "withdrawn",
            "可能影响语义",
            "本次未调用模型，也未重新审计",
            "不代表相关语义结论成立",
            "不构成 Roundweft 的判断",
            "请人工核对原文",
            "strict/full 重新审计",
        ):
            self.assertIn(needle, text)
        self.assertEqual(insights["attention_counts"]["by_category"]["monitoring"], 1)
        # Still limited to evidence / monitoring categories.
        allowed = {
            "evidence_conflict",
            "reaudit",
            "claim_uncertainty",
            "coverage_gap",
            "monitoring",
        }
        self.assertTrue(
            {entry["category"] for entry in insights["attention_all"]} <= allowed
        )
        self.assertNotIn("direction", {entry["category"] for entry in insights["attention_all"]})
        json.loads(json.dumps(insights, ensure_ascii=False))

    def test_medium_signal_is_info_and_plain_typo_has_no_alert(self):
        medium = documentation_signal(
            path="CHANGELOG.md",
            change="added",
            severity="medium",
            terms=["error", "limitation"],
            matched_lines=[
                {
                    "line": 3,
                    "text": "Fix an error and note a limitation in the baseline analysis.",
                    "terms": ["error", "limitation"],
                }
            ],
        )
        insights = build_insights(valid_dataset(), monitor_info=self.monitor_info([medium]))
        impact = insights["monitor"]["change_impact"]
        self.assertEqual(impact["documentation_signal_counts"]["high"], 0)
        self.assertEqual(impact["documentation_signal_counts"]["medium"], 1)
        self.assertEqual(impact["documentation_signal_counts"]["medium_paths"], ["CHANGELOG.md"])
        self.assertEqual(impact["documentation_signals"][0]["change_label"], "新增")
        self.assertEqual(insights["stats"]["monitor_documentation_medium"], 1)
        items = self.attention_for(insights)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["severity"], "info")
        self.assertEqual(items[0]["category"], "monitoring")
        self.assertEqual(items[0]["signal_severity"], "medium")
        self.assertIn("CHANGELOG.md", items[0]["text"])
        self.assertIn("error", items[0]["text"])
        self.assertIn("中风险", items[0]["text"])
        self.assertIn("本次未调用模型，也未重新审计", items[0]["text"])
        self.assertIn("请人工核对原文", items[0]["text"])
        self.assertFalse(
            any(
                item["kind"] == "unmapped_documentation_risk"
                and item["severity"] == "warning"
                for item in insights["attention_all"]
            )
        )

        # A clean README typo/grammar fix produces no signal and no alert.
        for empty in ([], None):
            with self.subTest(empty=empty):
                clean = build_insights(
                    valid_dataset(), monitor_info=self.monitor_info(empty)
                )
                clean_impact = clean["monitor"]["change_impact"]
                self.assertEqual(clean_impact["documentation_signals"], [])
                self.assertEqual(
                    clean_impact["documentation_signal_counts"],
                    {
                        "available": False,
                        "total": 0,
                        "high": 0,
                        "medium": 0,
                        "high_paths": [],
                        "medium_paths": [],
                    },
                )
                self.assertEqual(clean["stats"]["monitor_documentation_signals"], 0)
                self.assertEqual(self.attention_for(clean), [])

    def test_high_and_medium_group_into_two_attention_items(self):
        high = documentation_signal(path="README.md")
        medium = documentation_signal(
            path="CHANGELOG.md",
            change="added",
            severity="medium",
            terms=["correction"],
            matched_lines=[
                {
                    "line": 1,
                    "text": "A correction was issued for the baseline table.",
                    "terms": ["correction"],
                }
            ],
        )
        insights = build_insights(
            valid_dataset(), monitor_info=self.monitor_info([medium, high])
        )
        counts = insights["monitor"]["change_impact"]["documentation_signal_counts"]
        self.assertEqual((counts["total"], counts["high"], counts["medium"]), (2, 1, 1))
        self.assertEqual(counts["high_paths"], ["README.md"])
        self.assertEqual(counts["medium_paths"], ["CHANGELOG.md"])
        items = self.attention_for(insights)
        self.assertEqual([item["severity"] for item in items], ["warning", "info"])
        self.assertIn("README.md", items[0]["text"])
        self.assertNotIn("CHANGELOG.md", items[0]["text"])
        self.assertIn("CHANGELOG.md", items[1]["text"])
        self.assertNotIn("README.md", items[1]["text"])
        self.assertEqual(insights["attention_counts"]["by_category"]["monitoring"], 2)

    def test_unreadable_content_medium_signal_is_not_silent(self):
        unreadable = documentation_signal(
            path="README.md",
            severity="medium",
            terms=[],
            matched_lines=[],
            note="当前文件不可读，未能检查新增行；未调用模型，未重新审计。",
        )
        insights = build_insights(
            valid_dataset(), monitor_info=self.monitor_info([unreadable])
        )
        signal = insights["monitor"]["change_impact"]["documentation_signals"][0]
        self.assertEqual(signal["severity"], "medium")
        self.assertEqual(signal["terms"], [])
        self.assertEqual(signal["matched_lines"], [])
        self.assertIn("不可读", signal["note"])
        item = self.attention_for(insights)[0]
        self.assertEqual(item["severity"], "info")
        self.assertIn("未能读取检查", item["text"])
        self.assertIn("未调用模型", item["text"])

    def test_malformed_documentation_signals_are_handled_defensively(self):
        for malformed in ("not-a-list", 42, {"signals": "bad"}):
            with self.subTest(malformed=malformed):
                info = self.monitor_info(malformed)
                insights = build_insights(valid_dataset(), monitor_info=info)
                impact = insights["monitor"]["change_impact"]
                self.assertEqual(impact["documentation_signals"], [])
                self.assertFalse(impact["documentation_signal_counts"]["available"])
                self.assertEqual(self.attention_for(insights), [])
                json.loads(json.dumps(insights, ensure_ascii=False))

        info = self.monitor_info(
            [
                "bad-entry",
                {"path": "README.md", "severity": "unexpected", "terms": ["sample leakage"]},
                {"path": "CHANGELOG.md", "severity": "high", "matched_lines": [{"line": "7", "text": "retracted", "terms": ["retracted"]}]},
                {"note": "only a note"},
            ]
        )
        insights = build_insights(valid_dataset(), monitor_info=info)
        signals = insights["monitor"]["change_impact"]["documentation_signals"]
        self.assertEqual(len(signals), 3)
        # Unknown severity is treated as medium, never silently dropped.
        self.assertEqual(signals[0]["severity"], "medium")
        self.assertEqual(signals[0]["path"], "README.md")
        # String line numbers are coerced; terms are derived from matched lines.
        self.assertEqual(signals[1]["severity"], "high")
        self.assertEqual(signals[1]["terms"], ["retracted"])
        self.assertEqual(signals[1]["matched_lines"][0]["line"], 7)
        # A note-only entry keeps a placeholder path and remains inspectable.
        self.assertEqual(signals[2]["path"], "")
        self.assertIn("only a note", signals[2]["note"])
        self.assertEqual(
            [item["severity"] for item in self.attention_for(insights)],
            ["warning", "info"],
        )
        # Wrapper mappings are accepted as well.
        wrapped = build_insights(
            valid_dataset(),
            monitor_info=self.monitor_info({"signals": [documentation_signal()]}),
        )
        self.assertEqual(len(wrapped["monitor"]["change_impact"]["documentation_signals"]), 1)

    def test_old_monitor_without_documentation_signals_is_unchanged(self):
        old_info = {
            "run_index": 2,
            "is_first_run": False,
            "change_impact": {
                "summary": ["README 修改仅涉及文档，未触发重新审计。"],
                "model_called": False,
                "ignored_changes": [
                    {"path": "README.md", "change": "modified", "reason": "documentation_metadata"}
                ],
                "relevant_changes": [],
            },
        }
        insights = build_insights(valid_dataset(), monitor_info=old_info)
        impact = insights["monitor"]["change_impact"]
        self.assertTrue(impact["available"])
        self.assertEqual(impact["documentation_signals"], [])
        self.assertEqual(impact["documentation_signal_counts"]["total"], 0)
        self.assertEqual(impact["lines"][0], "README 修改仅涉及文档，未触发重新审计。")
        self.assertNotIn("未映射文档", " ".join(impact["lines"]))
        self.assertEqual(self.attention_for(insights), [])
        self.assertEqual(insights["stats"]["monitor_documentation_signals"], 0)
        absent = build_insights(valid_dataset())["monitor"]["change_impact"]
        self.assertFalse(absent["available"])
        self.assertEqual(absent["documentation_signals"], [])
        self.assertEqual(absent["documentation_signal_counts"]["total"], 0)

    def test_plain_readme_typo_fix_end_to_end_produces_no_attention(self):
        from roundweft.signals import analyze_documentation_changes

        with tempfile.TemporaryDirectory() as directory:
            base = pathlib.Path(directory)
            old = base / "old"
            new = base / "new"
            old.mkdir()
            new.mkdir()
            (old / "README.md").write_text(
                "# Demo\nThis repo recieves notes about the baseline.\n",
                encoding="utf-8",
            )
            (new / "README.md").write_text(
                "# Demo\nThis repo receives notes about the baseline.\n"
                "Fixed a typo and grammar in the README.\n",
                encoding="utf-8",
            )
            signals = analyze_documentation_changes(
                [{"path": "README.md", "change": "modified"}],
                old_snapshot_root=old,
                project_root=new,
            )
            self.assertEqual(signals, [])
            insights = build_insights(
                valid_dataset(), monitor_info=self.monitor_info(signals)
            )
            self.assertEqual(
                insights["monitor"]["change_impact"]["documentation_signals"], []
            )
            self.assertEqual(self.attention_for(insights), [])
            self.assertEqual(insights["stats"]["monitor_documentation_signals"], 0)

    def test_documentation_signal_inputs_are_not_mutated(self):
        data = valid_dataset()
        data_before = copy.deepcopy(data)
        monitor_info = self.monitor_info([documentation_signal()])
        monitor_before = copy.deepcopy(monitor_info)
        first = build_insights(data, monitor_info=monitor_info)
        second = build_insights(data, monitor_info=monitor_info)
        self.assertEqual(first, second)
        self.assertEqual(data, data_before)
        self.assertEqual(monitor_info, monitor_before)
        json.dumps(first, ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
