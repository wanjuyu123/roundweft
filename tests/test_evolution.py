"""v0.0.10 research-evolution insights, reports and optional monitor fields."""

import copy
import json
import pathlib
import unittest

from roundweft.insights import build_insights
from roundweft.report import render_report
from roundweft.schema import validate_dataset
from roundweft.verification import run_verification

ROOT = pathlib.Path(__file__).resolve().parents[1]


def demo_audit():
    return json.loads(
        (ROOT / "examples" / "demo" / "audit.json").read_text(encoding="utf-8")
    )


def _state(evidence, scope, disposition="proposed", maturity="unassessed"):
    return {
        "evidence": evidence,
        "scope": scope,
        "disposition": disposition,
        "maturity": maturity,
    }


UNTESTED = _state("untested", "Not yet stated.")
SUGGESTIVE = _state("suggestive", "Pilot sample.", "proposed", "provisional")
SUPPORTED = _state("supported", "Synthetic main comparison.", "active", "tested")
SUPPORTED_NARROW = _state(
    "supported", "Synthetic narrower scope after adjustment.", "narrowed", "replicated"
)
INSUFFICIENT = _state(
    "insufficient", "Subsample only.", "narrowed", "provisional"
)
MIXED = _state("mixed", "Broader outcome definition.", "disputed", "provisional")
SUGGESTIVE_NARROW = _state(
    "suggestive", "Pilot subsample.", "narrowed", "provisional"
)
SUGGESTIVE_ALT = _state(
    "suggestive", "Alternative scoring rule.", "proposed", "provisional"
)


def _change(claim_id, change, before, after, note):
    return {
        "claim_id": claim_id,
        "change": change,
        "before": copy.deepcopy(before),
        "after": copy.deepcopy(after),
        "note": note,
        "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
    }


def _round(round_id, title, primary, effects, thread_ids, changes, basis=None):
    item = {
        "id": round_id,
        "title": title,
        "primary_effect": primary,
        "effects": list(effects),
        "thread_ids": list(thread_ids),
        "summary": f"Round {round_id} recorded activity.",
        "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
        "claim_changes": list(changes),
    }
    if basis:
        item["effect_basis"] = list(basis)
    return item


def green_like_dataset():
    """Synthetic 14-round / 9-thread / 10-claim record resembling a long audit.

    It is deliberately synthetic (no private case content) and includes
    multi-thread rounds, dormant threads and claims, two reopened claims,
    recorded goal mappings, a no-change round, an unchanged-only round and
    repeated ``unchanged`` entries.
    """
    goals = [
        {
            "id": "U1",
            "level": "ultimate",
            "status": "existing",
            "statement": "Does the main effect generalize?",
            "success_conditions": [],
        },
        {
            "id": "U2",
            "level": "ultimate",
            "status": "existing",
            "statement": "Does the effect replicate in a second setting?",
            "success_conditions": [],
        },
        {
            "id": "S1",
            "level": "stage",
            "status": "existing",
            "statement": "Complete the pilot stage.",
            "success_conditions": [],
        },
        {
            "id": "P1",
            "level": "stage",
            "status": "pending",
            "statement": None,
            "success_conditions": [],
        },
    ]
    threads = [
        {"id": "T1", "name": "Main", "goal_ids": ["U1"]},
        {"id": "T2", "name": "Replication", "goal_ids": ["U1"]},
        {"id": "T3", "name": "Pilot stage", "goal_ids": ["S1"]},
        {"id": "T4", "name": "Secondary outcome", "goal_ids": ["U2"]},
        {"id": "T5", "name": "Mechanism", "goal_ids": ["U1", "S1"]},
        {"id": "T6", "name": "Pending stage", "goal_ids": ["P1"]},
        {"id": "T7", "name": "Exploration A"},
        {"id": "T8", "name": "Exploration B"},
        {"id": "T9", "name": "Exploration C"},
    ]
    claims = [
        {"id": f"C{index}", "thread_id": f"T{index}", "statement": f"Claim C{index} statement."}
        for index in range(1, 10)
    ]
    claims.append({"id": "C10", "thread_id": "T1", "statement": "Claim C10 statement."})
    rounds = [
        _round(
            "01",
            "Open the two main threads",
            "expand",
            ["expand"],
            ["T1", "T2"],
            [
                _change("C1", "introduced", UNTESTED, SUGGESTIVE, "C1 opens the main question."),
                _change("C2", "introduced", UNTESTED, UNTESTED, "C2 opens the replication question."),
            ],
        ),
        _round(
            "02",
            "Main claim gains support",
            "deepen",
            ["deepen", "maintain"],
            ["T1", "T3"],
            [
                _change("C1", "strengthened", SUGGESTIVE, SUPPORTED, "Main comparison supports C1."),
                _change("C3", "introduced", UNTESTED, SUGGESTIVE, "Pilot opens C3."),
            ],
            [
                {
                    "effect": "deepen",
                    "basis": "support_gained",
                    "claim_id": "C1",
                    "note": "C1 gained support.",
                }
            ],
        ),
        _round(
            "03",
            "Secondary outcome opens supported",
            "expand",
            ["expand"],
            ["T4"],
            [_change("C4", "introduced", UNTESTED, SUPPORTED, "C4 opens with a supported state.")],
        ),
        _round(
            "04",
            "Replication thread gets suggestive evidence",
            "maintain",
            ["maintain"],
            ["T2"],
            [_change("C2", "strengthened", UNTESTED, SUGGESTIVE, "Pilot replication weak but suggestive.")],
        ),
        _round(
            "05",
            "Pilot narrows and mechanism opens",
            "expand",
            ["expand"],
            ["T3", "T5"],
            [
                _change("C3", "narrowed", SUGGESTIVE, SUGGESTIVE_ALT, "C3 scope narrowed."),
                _change("C5", "introduced", UNTESTED, INSUFFICIENT, "C5 opens with insufficient evidence."),
            ],
        ),
        _round(
            "06",
            "Main claim weakens after boundary check",
            "correct",
            ["correct"],
            ["T1", "T6"],
            [
                _change("C1", "weakened", SUPPORTED, INSUFFICIENT, "Boundary check weakens C1."),
                _change("C6", "introduced", UNTESTED, SUGGESTIVE, "Pending-stage claim C6 opens."),
            ],
            [
                {
                    "effect": "correct",
                    "basis": "counterevidence",
                    "claim_id": "C1",
                    "note": "Counterevidence weakens C1.",
                }
            ],
        ),
        _round(
            "07",
            "Secondary outcome weakens",
            "unclear",
            ["unclear"],
            ["T4", "T7"],
            [
                _change("C4", "weakened", SUPPORTED, MIXED, "C4 evidence becomes mixed."),
                _change("C7", "introduced", UNTESTED, UNTESTED, "Unmapped exploration C7 opens."),
            ],
        ),
        _round(
            "08",
            "Mechanism evidence improves",
            "expand",
            ["expand"],
            ["T5", "T8"],
            [
                _change("C5", "strengthened", INSUFFICIENT, SUGGESTIVE_NARROW, "C5 gains suggestive evidence."),
                _change("C8", "introduced", UNTESTED, SUGGESTIVE, "Unmapped exploration C8 opens."),
            ],
        ),
        _round(
            "09",
            "Replication unchanged and exploration opens",
            "spin",
            ["spin"],
            ["T6", "T9"],
            [
                _change("C6", "unchanged", SUGGESTIVE, SUGGESTIVE, "No change for C6."),
                _change("C9", "introduced", UNTESTED, SUPPORTED, "C9 opens with a supported state."),
            ],
        ),
        _round(
            "10",
            "Main claim recovers support",
            "deepen",
            ["deepen"],
            ["T1", "T7"],
            [
                _change("C1", "strengthened", INSUFFICIENT, SUPPORTED, "Recovered sample supports C1 again."),
                _change("C7", "narrowed", UNTESTED, INSUFFICIENT, "C7 scope narrows."),
            ],
            [
                {
                    "effect": "deepen",
                    "basis": "support_gained",
                    "claim_id": "C1",
                    "note": "C1 regained support.",
                }
            ],
        ),
        _round(
            "11",
            "Open a follow-up claim",
            "expand",
            ["expand"],
            ["T1"],
            [_change("C10", "introduced", UNTESTED, SUGGESTIVE, "C10 opens as a follow-up.")],
        ),
        _round(
            "12",
            "Maintenance round without claim state changes",
            "maintain",
            ["maintain"],
            ["T9"],
            [],
        ),
        _round(
            "13",
            "Replication unchanged again",
            "spin",
            ["spin"],
            ["T2"],
            [_change("C2", "unchanged", SUGGESTIVE, SUGGESTIVE, "No state change for C2.")],
        ),
        _round(
            "14",
            "Close scope and strengthen follow-up",
            "deepen",
            ["deepen", "maintain"],
            ["T1", "T2", "T5"],
            [
                _change("C1", "narrowed", SUPPORTED, SUPPORTED_NARROW, "C1 scope narrowed after adjustment."),
                _change("C2", "unchanged", SUGGESTIVE, SUGGESTIVE, "No state change for C2."),
                _change("C5", "strengthened", SUGGESTIVE_NARROW, SUPPORTED, "C5 reaches a supported state."),
                _change("C10", "strengthened", SUGGESTIVE, SUPPORTED, "C10 reaches a supported state."),
            ],
            [
                {
                    "effect": "deepen",
                    "basis": "support_gained",
                    "claim_id": "C5",
                    "note": "C5 gained support.",
                }
            ],
        ),
    ]
    return {
        "schema_version": "0.7",
        "project": {"id": "green-like", "title": "Green-like synthetic record"},
        "review": {"status": "ai_draft"},
        "envelope": {
            "id": "env-green",
            "version": 1,
            "name": "Fourteen synthetic rounds",
            "round_ids": [f"{index:02d}" for index in range(1, 15)],
            "extends_future": True,
        },
        "goals": goals,
        "target_axis": {"status": "not_assessed", "reason": "Synthetic."},
        "threads": threads,
        "claims": claims,
        "blind_reviews": [],
        "rounds": rounds,
    }


def trailing_quiet_dataset():
    data = {
        "schema_version": "0.7",
        "project": {"id": "quiet", "title": "Quiet tail"},
        "review": {"status": "ai_draft"},
        "envelope": {
            "id": "env-quiet",
            "version": 1,
            "name": "Quiet tail",
            "round_ids": ["01", "02", "03", "04"],
            "extends_future": False,
        },
        "goals": [
            {
                "id": "g1",
                "level": "ultimate",
                "status": "existing",
                "statement": "Does the effect exist?",
                "success_conditions": [],
            }
        ],
        "target_axis": {"status": "not_assessed", "reason": "Synthetic."},
        "threads": [{"id": "T1", "name": "Main"}],
        "claims": [
            {
                "id": "C1",
                "thread_id": "T1",
                "statement": "The effect exists.",
            }
        ],
        "blind_reviews": [],
        "rounds": [
            _round(
                "01",
                "First",
                "expand",
                ["expand"],
                ["T1"],
                [_change("C1", "introduced", UNTESTED, SUGGESTIVE, "C1 introduced.")],
            ),
            _round(
                "02",
                "Second",
                "deepen",
                ["deepen"],
                ["T1"],
                [_change("C1", "strengthened", SUGGESTIVE, SUPPORTED, "C1 reaches supported.")],
                [
                    {
                        "effect": "deepen",
                        "basis": "support_gained",
                        "claim_id": "C1",
                        "note": "C1 gained support.",
                    }
                ],
            ),
            _round("03", "Spin without change", "spin", ["spin"], ["T1"], []),
            _round("04", "Unclear without change", "unclear", ["unclear"], ["T1"], []),
        ],
    }
    return data


class EvolutionInsightsTests(unittest.TestCase):
    def test_demo_claim_timelines_are_extractive(self):
        insights = build_insights(demo_audit())
        evolution = insights["evolution"]
        timelines = evolution["claim_timelines"]
        self.assertEqual(
            [timeline["claim_id"] for timeline in timelines],
            ["C-main", "C-robustness", "C-mechanism"],
        )
        by_id = {timeline["claim_id"]: timeline for timeline in timelines}

        main = by_id["C-main"]
        self.assertEqual(main["thread_name"], "Retrieval practice effect")
        self.assertIn("Retrieval practice improves delayed exam performance", main["statement"])
        self.assertEqual(main["change_count"], 6)
        self.assertEqual(main["substantive_change_count"], 5)
        self.assertEqual(main["first_change_round"], "01")
        self.assertEqual(main["last_change_round"], "12")
        self.assertEqual(main["dormant_rounds"], 0)
        self.assertEqual(main["activity"], "recent")
        self.assertEqual(main["latest_state"]["evidence"], "mixed")
        self.assertEqual(main["latest_state"]["evidence_label"], "混合")
        main_changes = main["changes"]
        self.assertEqual(
            [entry["round_id"] for entry in main_changes],
            ["01", "02", "05", "06", "11", "12"],
        )
        self.assertEqual(
            [entry["round_title"] for entry in main_changes],
            [
                "Open the retrieval-practice question",
                "Pilot the primary outcome",
                "Revise the main outcome for prior attainment",
                "Clean the pipeline and rerun",
                "Recover the follow-up sample",
                "Change the outcome definition",
            ],
        )
        self.assertEqual(main_changes[1]["change"], "strengthened")
        self.assertEqual(main_changes[1]["change_label"], "支持增强")
        self.assertEqual(main_changes[1]["before"]["evidence"], "untested")
        self.assertEqual(main_changes[1]["before"]["evidence_label"], "未检验")
        self.assertEqual(main_changes[1]["after"]["evidence"], "suggestive")
        self.assertIn("scope", main_changes[1]["changed_fields"])
        self.assertIn("maturity", main_changes[1]["changed_fields"])
        self.assertIn("A small pilot estimate", main_changes[1]["note"])
        self.assertEqual(main_changes[1]["before"]["scope"], main_changes[0]["after"]["scope"])
        self.assertEqual(main_changes[1]["evidence_ref_count"], 1)
        # Every change carries all four recorded before/after fields.
        for entry in main_changes:
            for side in ("before", "after"):
                for field in ("evidence", "scope", "disposition", "maturity"):
                    self.assertIn(field, entry[side])
            self.assertTrue(entry["round_title"])

        robustness = by_id["C-robustness"]
        self.assertEqual(robustness["change_count"], 3)
        self.assertEqual(robustness["last_change_round"], "09")
        self.assertEqual(robustness["dormant_rounds"], 3)
        self.assertEqual(robustness["dormant_round_ids"], ["10", "11", "12"])
        self.assertEqual(robustness["latest_state"]["evidence"], "suggestive")
        self.assertIn("unchanged", [entry["change"] for entry in robustness["changes"]])
        # Round 09 recorded only an "unchanged" entry, so the claim is not
        # counted as having a recent state change even though it was recorded.
        self.assertTrue(robustness["recorded_in_recent_window"])
        self.assertFalse(robustness["changed_in_recent_window"])
        self.assertEqual(robustness["activity"], "earlier")

        mechanism = by_id["C-mechanism"]
        self.assertEqual(mechanism["change_count"], 2)
        self.assertEqual(mechanism["last_change_round"], "08")
        self.assertEqual(mechanism["dormant_rounds"], 4)
        self.assertEqual(mechanism["dormant_round_ids"], ["09", "10", "11", "12"])
        self.assertEqual(mechanism["latest_state"]["evidence"], "insufficient")

    def test_demo_thread_evolution_and_branching(self):
        evolution = build_insights(demo_audit())["evolution"]
        thread_data = evolution["thread_evolution"]
        rows = {row["thread_id"]: row for row in thread_data["threads"]}
        self.assertEqual(
            [row["thread_id"] for row in thread_data["threads"]],
            ["T-main", "T-robustness", "T-mechanism"],
        )
        main = rows["T-main"]
        self.assertEqual(main["first_active_round"], "01")
        self.assertEqual(main["last_active_round"], "12")
        self.assertEqual(main["rounds_involved"], ["01", "02", "05", "06", "10", "11", "12"])
        self.assertEqual(main["change_round_ids"], ["01", "02", "05", "06", "11", "12"])
        self.assertEqual(main["claim_change_count"], 6)
        self.assertEqual(main["dormant_rounds"], 0)
        self.assertEqual(main["overlap_count"], 0)
        self.assertEqual(main["cooccurrence"], [])
        self.assertEqual(main["branching_count"], 2)
        self.assertEqual(
            [entry["thread_id"] for entry in main["branching_threads"]],
            ["T-robustness", "T-mechanism"],
        )
        self.assertIn("时间先后", main["branching_note"])
        self.assertEqual(main["current_claims"][0]["claim_id"], "C-main")
        self.assertEqual(main["current_claims"][0]["evidence"], "mixed")
        self.assertEqual(main["unresolved_claim_ids"], ["C-main"])

        robustness = rows["T-robustness"]
        self.assertEqual(robustness["dormant_rounds"], 3)
        self.assertEqual(robustness["dormant_round_ids"], ["10", "11", "12"])
        self.assertEqual(robustness["branching_count"], 1)
        self.assertEqual(robustness["unresolved_claim_ids"], ["C-robustness"])

        mechanism = rows["T-mechanism"]
        self.assertEqual(mechanism["dormant_rounds"], 4)
        self.assertEqual(mechanism["dormant_round_ids"], ["09", "10", "11", "12"])
        self.assertEqual(mechanism["branching_count"], 0)
        self.assertEqual(mechanism["unresolved_claim_ids"], ["C-mechanism"])

        self.assertEqual(thread_data["overlap_round_count"], 0)
        self.assertEqual(thread_data["cooccurrence_pairs"], [])
        self.assertEqual(thread_data["overlap_round_ids"], [])
        self.assertIn("不表示依赖", thread_data["note"])

    def test_demo_goal_association_unavailable_is_explicit(self):
        goal_data = build_insights(demo_audit())["evolution"]["goal_association"]
        self.assertFalse(goal_data["available"])
        self.assertIn("没有显式的线程-目标映射", goal_data["note"])
        self.assertIn("thread.goal_ids", goal_data["note"])
        self.assertIn("不作语义推断", goal_data["note"])
        self.assertIn("需要研究者复核", goal_data["review_note"])
        self.assertEqual(goal_data["mapped_thread_count"], 0)
        self.assertEqual(goal_data["unmapped_thread_count"], 3)
        self.assertEqual(goal_data["unmapped_thread_ids"], ["T-main", "T-robustness", "T-mechanism"])
        self.assertEqual(goal_data["mapped_goal_count"], 0)
        self.assertEqual([goal["mapped"] for goal in goal_data["goals"]], [False, False])
        self.assertEqual(goal_data["totals"]["total_changes"], 11)
        self.assertEqual(goal_data["totals"]["unmapped_changes"], 11)
        self.assertEqual(goal_data["totals"]["direct_ultimate_changes"], 0)
        self.assertEqual(goal_data["totals"]["stage_or_other_changes"], 0)
        self.assertEqual(goal_data["recent_window"]["window"], 5)
        self.assertEqual(goal_data["recent_window"]["unmapped_changes"], 4)
        self.assertEqual(goal_data["recent_window"]["no_claim_change_round_count"], 1)
        # No drift / recommendation style keys are produced.
        serialized = json.dumps(goal_data, ensure_ascii=False)
        self.assertNotIn("off_course", serialized)
        self.assertNotIn("drift", serialized)

    def test_demo_convergence_counts_and_reopened(self):
        convergence = build_insights(demo_audit())["evolution"]["convergence"]
        totals = convergence["totals"]
        self.assertEqual(totals["introduced_count"], 3)
        self.assertEqual(totals["introduced_claim_ids"], ["C-main", "C-robustness", "C-mechanism"])
        self.assertEqual(totals["supported_transition_count"], 1)
        self.assertEqual(totals["supported_transition_claim_ids"], ["C-main"])
        self.assertEqual(totals["unresolved_claim_count"], 3)
        self.assertEqual(totals["supported_claim_count"], 0)
        self.assertEqual(totals["claims_without_state"], 0)
        self.assertEqual(totals["reopened_event_count"], 1)
        self.assertEqual(totals["reopened_claim_count"], 1)
        self.assertEqual(totals["reopened_claim_ids"], ["C-main"])
        self.assertEqual(
            convergence["unresolved"]["by_evidence"],
            {"mixed": 1, "insufficient": 1, "suggestive": 1},
        )
        self.assertEqual(
            [row["claim_id"] for row in convergence["unresolved"]["claims"]],
            ["C-main", "C-robustness", "C-mechanism"],
        )
        self.assertEqual(convergence["supported_transitions"]["events"][0]["round_id"], "11")
        event = convergence["reopened"]["events"][0]
        self.assertEqual(event["claim_id"], "C-main")
        self.assertEqual(event["round_id"], "12")
        self.assertEqual(event["change"], "narrowed")
        self.assertEqual(event["previous_supported_round_id"], "11")
        self.assertEqual(event["evidence_after"], "mixed")
        active_dormant = convergence["active_dormant"]
        self.assertEqual(active_dormant["window"], 5)
        self.assertEqual(active_dormant["claims"]["active"]["claim_ids"], ["C-main", "C-mechanism"])
        self.assertEqual(active_dormant["claims"]["dormant"]["claim_ids"], ["C-robustness"])
        self.assertEqual(active_dormant["claims"]["dormant"]["count"], 1)
        self.assertEqual(active_dormant["threads"]["active"]["count"], 3)
        self.assertEqual(active_dormant["threads"]["dormant"]["count"], 0)

        by_round = {entry["round_id"]: entry for entry in convergence["series"]}
        self.assertEqual(by_round["01"]["introduced_count"], 1)
        self.assertEqual(by_round["11"]["supported_transition_count"], 1)
        self.assertEqual(by_round["11"]["supported_transition_claim_ids"], ["C-main"])
        self.assertEqual(by_round["12"]["reopened_count"], 1)
        self.assertEqual(by_round["09"]["no_claim_changes"], False)
        self.assertEqual(by_round["10"]["no_claim_changes"], True)
        self.assertEqual(by_round["10"]["active_thread_ids"], ["T-main"])
        # Precision of definitions: unresolved is not false; supported is not truth.
        self.assertIn("不等于主张为假", convergence["disclaimer"])
        self.assertIn("不等于研究真值", convergence["disclaimer"])
        self.assertIn("supported", convergence["definitions"]["supported_transition"])

    def test_demo_repetition_candidates_have_caveats(self):
        repetition = build_insights(demo_audit())["evolution"]["repetition"]
        self.assertEqual(repetition["no_claim_change_round_ids"], ["10"])
        self.assertEqual(repetition["unchanged_only_round_ids"], ["06", "09"])
        self.assertEqual(repetition["no_state_change_round_ids"], ["06", "09", "10"])
        self.assertEqual(repetition["candidate_round_ids"], ["06", "09", "10"])
        self.assertEqual(
            repetition["no_state_change_runs"],
            [
                {"round_ids": ["06"], "round_count": 1, "recent": False},
                {"round_ids": ["09", "10"], "round_count": 2, "recent": True},
            ],
        )
        by_round = {candidate["round_id"]: candidate for candidate in repetition["candidates"]}
        self.assertEqual(
            by_round["06"]["reasons"], ["unchanged_only", "low_yield_tone"]
        )
        self.assertEqual(
            by_round["09"]["reasons"], ["unchanged_only", "low_yield_tone"]
        )
        self.assertEqual(
            by_round["10"]["reasons"], ["no_claim_changes", "low_yield_tone"]
        )
        self.assertFalse(by_round["06"]["has_substantive_change"])
        self.assertEqual(len(repetition["unchanged_entries"]), 2)
        self.assertEqual(
            [(entry["round_id"], entry["claim_id"]) for entry in repetition["unchanged_entries"]],
            [("06", "C-main"), ("09", "C-robustness")],
        )
        self.assertEqual(repetition["repeated_unchanged_claims"], [])
        self.assertIn("不构成停滞、低效", repetition["disclaimer"])
        self.assertIn("复现", repetition["disclaimer"])
        self.assertIn("稳健性检验", repetition["disclaimer"])
        self.assertIn("阴性结果", repetition["disclaimer"])
        self.assertIn("文档整理", repetition["disclaimer"])
        self.assertIn("证据阈值", repetition["disclaimer"])
        joined_caveats = " ".join(repetition["caveats"])
        self.assertIn("不读取文件增减", joined_caveats)
        self.assertIn("不能证明停滞", joined_caveats)
        self.assertIn("分支增长属于正常探索", joined_caveats)
        self.assertGreaterEqual(len(repetition["alternatives"]), 4)
        for candidate in repetition["candidates"]:
            self.assertNotIn("低产出", candidate["note"])

    def test_demo_homepage_summary_covers_state_changes_direction_uncertainty_conflict(self):
        summary = build_insights(demo_audit())["evolution"]["summary"]
        self.assertEqual(
            [item["label"] for item in summary["items"]],
            ["当前状态", "最近变化", "线程与共现", "目标关联", "核对状态"],
        )
        text = summary["text"]
        self.assertIn("3 条主张中", text)
        self.assertIn("最新记录证据状态", text)
        self.assertIn("“混合” 1 条", text)
        self.assertIn("“证据不足” 1 条", text)
        self.assertIn(
            "最近 5 轮（08–12）记录 4 条主张变化条目，其中 3 次为状态变化", text
        )
        self.assertIn("另有 1 条“状态未变”", text)
        self.assertIn("达到“支持” 1 次", text)
        self.assertIn("重新打开 1 次", text)
        self.assertIn("3 个线程中，3 个在最近 5 轮有活动", text)
        self.assertIn("没有显式的线程-目标映射", text)
        self.assertIn("不作语义推断", text)
        self.assertIn("证据核验：", text)
        self.assertIn("需要关注 3 条", text)
        metric_keys = [metric["key"] for metric in summary["metrics"]]
        self.assertEqual(
            metric_keys,
            [
                "introduced",
                "supported",
                "unresolved",
                "reopened",
                "active_claims",
                "goal_mapped",
            ],
        )
        metrics = {metric["key"]: metric for metric in summary["metrics"]}
        self.assertEqual(metrics["introduced"]["value"], 3)
        self.assertEqual(metrics["supported"]["value"], 1)
        self.assertEqual(metrics["unresolved"]["value"], 3)
        self.assertEqual(metrics["reopened"]["value"], 1)
        self.assertEqual(metrics["active_claims"]["value"], 2)
        self.assertEqual(metrics["goal_mapped"]["value"], 0)
        self.assertIn("未记录 thread.goal_ids", metrics["goal_mapped"]["detail"])
        self.assertIn("不评价研究质量", summary["caveat"])
        self.assertFalse(summary["goal_mapping_available"])

    def test_green_like_structure_is_valid_and_scales(self):
        data = green_like_dataset()
        self.assertEqual(validate_dataset(data), [])
        insights = build_insights(data)
        evolution = insights["evolution"]
        self.assertEqual(len(evolution["claim_timelines"]), 10)
        self.assertEqual(len(evolution["thread_evolution"]["threads"]), 9)
        self.assertEqual(len(evolution["convergence"]["series"]), 14)
        self.assertEqual(len(evolution["goal_association"]["goals"]), 4)

    def test_green_like_claim_timelines_dormancy_and_reopening(self):
        evolution = build_insights(green_like_dataset())["evolution"]
        timelines = {timeline["claim_id"]: timeline for timeline in evolution["claim_timelines"]}
        self.assertEqual(timelines["C1"]["change_count"], 5)
        self.assertEqual(timelines["C1"]["dormant_rounds"], 0)
        self.assertEqual(timelines["C1"]["latest_state"]["evidence"], "supported")
        self.assertEqual(
            [entry["round_id"] for entry in timelines["C1"]["changes"]],
            ["01", "02", "06", "10", "14"],
        )
        self.assertEqual(timelines["C2"]["change_count"], 4)
        self.assertEqual(timelines["C2"]["dormant_rounds"], 0)
        self.assertEqual(timelines["C3"]["dormant_rounds"], 9)
        self.assertEqual(timelines["C3"]["dormant_round_ids"][0], "06")
        self.assertEqual(timelines["C4"]["dormant_rounds"], 7)
        self.assertEqual(timelines["C6"]["dormant_rounds"], 5)
        self.assertEqual(timelines["C7"]["dormant_rounds"], 4)
        self.assertEqual(timelines["C8"]["dormant_rounds"], 6)
        self.assertEqual(timelines["C9"]["dormant_rounds"], 5)
        self.assertEqual(timelines["C10"]["change_count"], 2)
        self.assertEqual(timelines["C10"]["dormant_rounds"], 0)
        convergence = evolution["convergence"]
        self.assertEqual(convergence["totals"]["claim_changes"], 24)
        self.assertEqual(convergence["totals"]["introduced_count"], 10)
        self.assertEqual(convergence["totals"]["supported_transition_count"], 6)
        self.assertEqual(
            convergence["totals"]["supported_transition_claim_ids"],
            ["C1", "C4", "C5", "C9", "C10"],
        )
        self.assertEqual(convergence["totals"]["unresolved_claim_count"], 6)
        self.assertEqual(convergence["totals"]["supported_claim_count"], 4)
        self.assertEqual(convergence["totals"]["reopened_event_count"], 3)
        self.assertEqual(convergence["totals"]["reopened_claim_count"], 2)
        self.assertEqual(convergence["totals"]["reopened_claim_ids"], ["C1", "C4"])
        self.assertEqual(
            [(event["claim_id"], event["round_id"], event["change"]) for event in convergence["reopened"]["events"]],
            [("C1", "06", "weakened"), ("C1", "14", "narrowed"), ("C4", "07", "weakened")],
        )
        self.assertEqual(
            convergence["unresolved"]["by_evidence"],
            {"suggestive": 4, "mixed": 1, "insufficient": 1},
        )

    def test_green_like_active_dormant_and_thread_cooccurrence(self):
        evolution = build_insights(green_like_dataset())["evolution"]
        convergence = evolution["convergence"]
        active_dormant = convergence["active_dormant"]
        self.assertEqual(
            active_dormant["claims"]["active"]["claim_ids"],
            ["C1", "C5", "C7", "C10"],
        )
        self.assertEqual(
            active_dormant["claims"]["dormant"]["claim_ids"],
            ["C2", "C3", "C4", "C6", "C8", "C9"],
        )
        self.assertEqual(active_dormant["threads"]["active"]["thread_ids"], ["T1", "T2", "T5", "T7", "T9"])
        self.assertEqual(active_dormant["threads"]["dormant"]["thread_ids"], ["T3", "T4", "T6", "T8"])
        self.assertEqual(active_dormant["threads"]["no_recorded_activity"]["count"], 0)

        thread_data = evolution["thread_evolution"]
        rows = {row["thread_id"]: row for row in thread_data["threads"]}
        self.assertEqual(
            thread_data["overlap_round_ids"],
            ["01", "02", "05", "06", "07", "08", "09", "10", "14"],
        )
        self.assertEqual(thread_data["overlap_round_count"], 9)
        main = rows["T1"]
        self.assertEqual(main["overlap_count"], 5)
        self.assertEqual(
            [(item["thread_id"], item["shared_round_ids"]) for item in main["cooccurrence"]],
            [
                ("T2", ["01", "14"]),
                ("T3", ["02"]),
                ("T5", ["14"]),
                ("T6", ["06"]),
                ("T7", ["10"]),
            ],
        )
        self.assertEqual(main["branching_count"], 7)
        self.assertEqual(rows["T2"]["overlap_count"], 2)
        self.assertEqual(rows["T2"]["cooccurrence"][0]["thread_id"], "T1")
        self.assertEqual(rows["T3"]["dormant_rounds"], 9)
        self.assertEqual(rows["T4"]["dormant_rounds"], 7)
        self.assertEqual(rows["T6"]["dormant_rounds"], 5)
        self.assertEqual(rows["T8"]["dormant_rounds"], 6)
        self.assertEqual(rows["T9"]["dormant_rounds"], 2)
        # Same-round co-occurrence is not dependency or genealogy.
        self.assertIn("不表示依赖", thread_data["note"])
        self.assertEqual(len(thread_data["cooccurrence_pairs"]), 10)
        pair = next(
            item
            for item in thread_data["cooccurrence_pairs"]
            if {item["thread_id"], item["other_thread_id"]} == {"T1", "T2"}
        )
        self.assertEqual(pair["shared_round_ids"], ["01", "14"])
        self.assertEqual(pair["shared_round_count"], 2)
        self.assertEqual(
            [entry["round_id"] for entry in thread_data["branching_by_round"]],
            ["01", "02", "03", "05", "06", "07", "08", "09"],
        )

    def test_green_like_goal_association_available_split(self):
        goal_data = build_insights(green_like_dataset())["evolution"]["goal_association"]
        self.assertTrue(goal_data["available"])
        self.assertIn("需要研究者复核", goal_data["note"])
        self.assertIn("不是研究者认证的事实", goal_data["note"])
        self.assertEqual(goal_data["mapped_thread_count"], 6)
        self.assertEqual(goal_data["unmapped_thread_count"], 3)
        self.assertEqual(goal_data["unmapped_thread_ids"], ["T7", "T8", "T9"])
        self.assertEqual(goal_data["mapped_goal_count"], 4)
        goals = {goal["goal_id"]: goal for goal in goal_data["goals"]}
        self.assertEqual(set(goals), {"U1", "U2", "S1", "P1"})
        self.assertTrue(goals["U1"]["existing_ultimate"])
        self.assertTrue(goals["U2"]["existing_ultimate"])
        self.assertFalse(goals["S1"]["existing_ultimate"])
        self.assertFalse(goals["P1"]["existing_ultimate"])
        self.assertEqual(goals["U1"]["mapped_thread_ids"], ["T1", "T2", "T5"])
        self.assertEqual(goals["U1"]["claim_change_count"], 14)
        self.assertEqual(goals["U1"]["recent_change_count"], 7)
        self.assertEqual(goals["S1"]["mapped_thread_ids"], ["T3", "T5"])
        self.assertEqual(goals["S1"]["claim_change_count"], 5)
        self.assertEqual(goals["P1"]["mapped_thread_ids"], ["T6"])
        self.assertEqual(goals["P1"]["claim_change_count"], 2)
        self.assertEqual(goals["P1"]["status_label"], "待定")
        self.assertEqual(goals["P1"]["statement"], "")

        totals = goal_data["totals"]
        self.assertEqual(totals["total_changes"], 24)
        self.assertEqual(totals["direct_ultimate_changes"], 16)
        self.assertEqual(totals["stage_or_other_changes"], 4)
        self.assertEqual(totals["unmapped_changes"], 4)
        self.assertEqual(totals["no_claim_change_round_ids"], ["12"])
        recent = goal_data["recent_window"]
        self.assertEqual(recent["window"], 5)
        self.assertEqual(recent["total_changes"], 8)
        self.assertEqual(recent["direct_ultimate_changes"], 7)
        self.assertEqual(recent["stage_or_other_changes"], 0)
        self.assertEqual(recent["unmapped_changes"], 1)
        self.assertEqual(recent["no_claim_change_round_ids"], ["12"])
        by_round = {row["round_id"]: row for row in goal_data["rounds"]}
        self.assertEqual(by_round["01"]["direct_ultimate_count"], 2)
        self.assertEqual(by_round["02"]["direct_ultimate_count"], 1)
        self.assertEqual(by_round["02"]["stage_or_other_count"], 1)
        self.assertEqual(by_round["07"]["direct_ultimate_count"], 1)
        self.assertEqual(by_round["07"]["unmapped_count"], 1)
        self.assertEqual(by_round["10"]["direct_ultimate_count"], 1)
        self.assertEqual(by_round["10"]["unmapped_count"], 1)
        self.assertTrue(by_round["12"]["no_claim_changes"])
        self.assertEqual(by_round["14"]["direct_ultimate_count"], 4)
        # A thread mapped to both an existing ultimate goal and a stage goal is
        # counted once, in the direct-ultimate bucket, for the per-round split.
        self.assertEqual(
            by_round["05"]["direct_ultimate_count"], 1
        )  # C5 (T5) is direct; C3 (T3) is stage
        self.assertEqual(by_round["05"]["stage_or_other_count"], 1)
        self.assertEqual(by_round["08"]["direct_ultimate_count"], 1)
        self.assertEqual(by_round["08"]["unmapped_count"], 1)
        self.assertEqual(goal_data["unknown_goal_ids"], [])
        self.assertEqual(goal_data["malformed_thread_ids"], [])
        self.assertNotIn("off_course", json.dumps(goal_data, ensure_ascii=False))

    def test_green_like_repetition_runs_and_repeated_unchanged(self):
        repetition = build_insights(green_like_dataset())["evolution"]["repetition"]
        self.assertEqual(repetition["no_claim_change_round_ids"], ["12"])
        self.assertEqual(repetition["unchanged_only_round_ids"], ["13"])
        self.assertEqual(repetition["no_state_change_round_ids"], ["12", "13"])
        self.assertEqual(
            repetition["no_state_change_runs"],
            [{"round_ids": ["12", "13"], "round_count": 2, "recent": True}],
        )
        self.assertEqual(repetition["no_claim_change_runs"], [{"round_ids": ["12"], "round_count": 1, "recent": True}])
        self.assertEqual(repetition["low_yield_tone_round_ids"], ["04", "07", "09", "12", "13"])
        self.assertEqual(repetition["candidate_round_ids"], ["04", "07", "09", "12", "13"])
        by_round = {candidate["round_id"]: candidate for candidate in repetition["candidates"]}
        self.assertEqual(by_round["04"]["reasons"], ["low_yield_tone"])
        self.assertTrue(by_round["04"]["has_substantive_change"])
        self.assertIn("不表示没有变化", by_round["04"]["note"])
        self.assertEqual(by_round["12"]["reasons"], ["no_claim_changes", "low_yield_tone"])
        self.assertEqual(by_round["13"]["reasons"], ["unchanged_only", "low_yield_tone"])
        self.assertEqual(len(repetition["unchanged_entries"]), 3)
        self.assertEqual(
            [(entry["round_id"], entry["claim_id"]) for entry in repetition["unchanged_entries"]],
            [("09", "C6"), ("13", "C2"), ("14", "C2")],
        )
        self.assertEqual(
            [
                (item["claim_id"], item["count"], item["round_ids"])
                for item in repetition["repeated_unchanged_claims"]
            ],
            [("C2", 2, ["13", "14"])],
        )
        self.assertTrue(repetition["alternatives"])
        self.assertIn("不能证明停滞", " ".join(repetition["caveats"]))

    def test_goal_mapping_malformed_and_unknown_goal_ids_are_defensive(self):
        data = green_like_dataset()
        threads = data["threads"]
        for thread in threads:
            if thread["id"] == "T1":
                thread["goal_ids"] = "U1"  # wrong type
            elif thread["id"] == "T2":
                thread["goal_ids"] = ["", 3]  # invalid entries only
            elif thread["id"] == "T3":
                thread["goal_ids"] = ["missing-goal"]  # unknown declared goal
            elif thread["id"] == "T4":
                thread["goal_ids"] = {"bad": "mapping"}  # wrong type
            elif thread["id"] == "T5":
                thread["goal_ids"] = ["U1", "U1"]  # duplicate collapses
            elif thread["id"] == "T6":
                thread["goal_ids"] = []
            else:
                thread.pop("goal_ids", None)
        before = copy.deepcopy(data)
        insights = build_insights(data)
        goal_data = insights["evolution"]["goal_association"]
        self.assertEqual(data, before)
        self.assertTrue(goal_data["available"])
        self.assertEqual(goal_data["unknown_goal_ids"], ["missing-goal"])
        self.assertEqual(goal_data["malformed_thread_ids"], ["T1", "T2", "T4"])
        self.assertEqual(goal_data["mapped_thread_ids"], ["T5"])
        self.assertEqual(goal_data["mapped_goal_count"], 1)
        self.assertEqual(goal_data["totals"]["direct_ultimate_changes"], 3)
        self.assertEqual(goal_data["totals"]["stage_or_other_changes"], 0)
        self.assertEqual(goal_data["totals"]["unmapped_changes"], 21)
        notes = " ".join(goal_data["notes"])
        self.assertIn("不是有效的非空字符串列表", notes)
        self.assertIn("未声明的目标", notes)
        mapped_t5 = next(row for row in goal_data["threads"] if row["thread_id"] == "T5")
        self.assertEqual(mapped_t5["goal_ids"], ["U1"])
        self.assertEqual(mapped_t5["declared_goal_ids"], ["U1"])
        # Malformed mappings are handled by insights; the report still requires
        # a schema-valid record (unknown/malformed goal ids are schema errors).
        self.assertNotEqual(validate_dataset(data), [])

        # No valid mapping at all: available=false and everything unmapped.
        bare = green_like_dataset()
        for thread in bare["threads"]:
            thread.pop("goal_ids", None)
        self.assertEqual(validate_dataset(bare), [])
        goal_bare = build_insights(bare)["evolution"]["goal_association"]
        self.assertFalse(goal_bare["available"])
        self.assertEqual(goal_bare["totals"]["unmapped_changes"], 24)
        self.assertEqual(goal_bare["mapped_thread_count"], 0)
        report = render_report(bare)
        self.assertIn("需要研究者复核", report)
        self.assertIn("记录中没有显式的线程-目标映射", report)
        self.assertNotIn("http://", report)

        malformed_only = green_like_dataset()
        for thread in malformed_only["threads"]:
            thread["goal_ids"] = "not-a-list"
        goal_malformed = build_insights(malformed_only)["evolution"]["goal_association"]
        self.assertFalse(goal_malformed["available"])
        self.assertEqual(goal_malformed["totals"]["unmapped_changes"], 24)
        self.assertEqual(len(goal_malformed["malformed_thread_ids"]), 9)
        self.assertIn("没有显式的线程-目标映射", goal_malformed["note"])

    def test_attention_is_limited_to_conflicts_uncertainty_coverage_monitoring(self):
        data = trailing_quiet_dataset()
        self.assertEqual(validate_dataset(data), [])
        insights = build_insights(data)
        allowed = {
            "evidence_conflict",
            "reaudit",
            "claim_uncertainty",
            "coverage_gap",
            "monitoring",
        }
        for item in insights["attention_all"]:
            self.assertIn(item["category"], allowed)
        self.assertEqual(insights["attention_counts"]["by_category"]["direction"], 0)
        self.assertNotIn(
            "direction", {item["category"] for item in insights["attention_all"]}
        )
        # The trailing quiet rounds are still described by direction/evolution.
        self.assertIsNotNone(insights["direction"]["stalled_run"])
        repetition = insights["evolution"]["repetition"]
        self.assertEqual(repetition["candidate_round_ids"], ["03", "04"])
        report = render_report(data)
        attention_slice = report[report.index('id="attention"') : report.index('id="direction"')]
        self.assertNotIn("连续 2 轮", attention_slice)
        self.assertNotIn("结构性线索", attention_slice)
        self.assertIn("仅列出证据冲突", attention_slice)
        direction_slice = report[report.index('id="direction"') : report.index('id="evolution"')]
        self.assertIn("连续 2 轮", direction_slice)
        self.assertIn("不构成停滞、低效或方向判断", direction_slice)
        evolution_slice = report[report.index('id="evolution"') :]
        self.assertIn("无状态变化候选", evolution_slice)
        self.assertIn("第 03 轮", evolution_slice)
        # Old low-yield / stalled attention wording is gone from user-facing text.
        for banned in ("低产出", "可能是停滞或循环", "低产出片段"):
            self.assertNotIn(banned, report)

    def test_monitor_change_impact_material_scope_and_storage(self):
        monitor_info = {
            "run_index": 2,
            "is_first_run": False,
            "generated_at": "2026-12-31T10:00:00Z",
            "new_round_ids": ["15"],
            "changed_files": ["README.md"],
            "affected_round_ids": [],
            "change_impact": {
                "summary": [
                    "README 修改仅涉及文档，未触发重新审计。",
                    "按策略复用上次审计的轮次记录。",
                ],
                "model_called": False,
                "model_call_reason": "仅文档变更，按策略复用上次审计",
                "affected_claim_ids": ["C1"],
                "reused_round_ids": ["01", "02"],
                "reaudited_round_ids": [],
                "ignored_changes": [
                    {
                        "path": "README.md",
                        "change": "modified",
                        "reason": "documentation/metadata",
                    }
                ],
                "relevant_changes": [
                    {
                        "path": "results/main.csv",
                        "change": "modified",
                        "reason": "evidence",
                    }
                ],
            },
            "snapshot": {
                "case_id": "green-like",
                "file_count": 30,
                "fingerprint": "abcdef0123456789",
                "created_at": "2026-12-31T09:59:00Z",
                "material_scope": {
                    "profile_used": "research",
                    "profile_requested": "auto",
                    "reason": "candidate size above auto budget",
                    "candidate_files": 40,
                    "candidate_bytes": 50_000_000,
                    "selected_files": 30,
                    "selected_bytes": 20_000_000,
                    "indexed_files_count": 10,
                    "indexed_bytes": 30_000_000,
                    "indexed_by_category": {
                        "raw": {"count": 7, "bytes": 20_000_000},
                        "media": {"count": 3, "bytes": 10_000_000},
                    },
                    "indexed_preview": [
                        {
                            "path": "raw/big.csv",
                            "size": 1000,
                            "category": "raw",
                            "reason": "bulk",
                        },
                        {
                            "path": "media/video.mp4",
                            "size": 2000,
                            "category": "media",
                            "reason": "media",
                        },
                    ],
                    "limits": {"max_file_bytes": 26_214_400},
                    "required_count": 2,
                    "forced_count": 1,
                },
                "dedup": {
                    "enabled": True,
                    "objects_new": 3,
                    "objects_reused": 5,
                    "unique_objects": 8,
                    "files_linked": 7,
                    "files_copied": 1,
                    "bytes_new": 12345,
                    "bytes_written": 12345,
                    "bytes_avoided": 99000,
                    "fallback": False,
                    "hardlink_probe": {"supported": True},
                },
            },
        }
        insights = build_insights(green_like_dataset(), monitor_info=monitor_info)
        monitor = insights["monitor"]
        impact = monitor["change_impact"]
        self.assertTrue(impact["available"])
        self.assertEqual(impact["model_called"], False)
        self.assertIn("仅文档变更", impact["model_call_reason"])
        self.assertEqual(impact["affected_claim_ids"], ["C1"])
        self.assertEqual(impact["reused_round_ids"], ["01", "02"])
        self.assertEqual(impact["reaudited_round_ids"], [])
        self.assertEqual(impact["ignored_count"], 1)
        self.assertEqual(impact["relevant_count"], 1)
        self.assertEqual(impact["ignored_changes"][0]["change_label"], "修改")
        self.assertIn("README 修改仅涉及文档", " ".join(impact["lines"]))
        self.assertIn("相关变更 1 项", " ".join(impact["lines"]))
        self.assertEqual(insights["stats"]["monitor_ignored_changes"], 1)
        self.assertEqual(insights["stats"]["monitor_relevant_changes"], 1)
        self.assertTrue(insights["stats"]["monitor_change_impact_available"])

        scope = monitor["material_scope"]
        self.assertTrue(scope["available"])
        self.assertEqual(scope["profile_used"], "research")
        self.assertEqual(scope["profile_requested"], "auto")
        self.assertEqual(scope["candidate_files"], 40)
        self.assertEqual(scope["selected_files"], 30)
        self.assertEqual(scope["indexed_files_count"], 10)
        self.assertEqual(scope["indexed_bytes"], 30_000_000)
        self.assertEqual(
            [(item["category"], item["count"]) for item in scope["indexed_by_category"]],
            [("raw", 7), ("media", 3)],
        )
        self.assertEqual(len(scope["indexed_preview"]), 2)
        self.assertEqual(scope["limits"], {"max_file_bytes": 26_214_400})
        self.assertEqual(scope["required_count"], 2)
        self.assertEqual(scope["forced_count"], 1)
        self.assertTrue(scope["indexed_only"])
        self.assertEqual(insights["stats"]["monitor_indexed_files"], 10)

        storage = monitor["storage"]
        self.assertTrue(storage["available"])
        self.assertEqual(storage["bytes_new"], 12345)
        self.assertEqual(storage["bytes_avoided"], 99000)
        self.assertTrue(storage["hardlink_probe"]["supported"])

        categories = {item["kind"]: item for item in insights["attention_all"]}
        self.assertIn("material_scope_indexed", categories)
        self.assertEqual(categories["material_scope_indexed"]["category"], "monitoring")
        self.assertIn("10 个候选文件", categories["material_scope_indexed"]["text"])
        self.assertIn("证据核验与审计结论只覆盖已选入的文件", categories["material_scope_indexed"]["text"])
        self.assertIn("change_impact_unreaudited", categories)
        self.assertEqual(categories["change_impact_unreaudited"]["category"], "monitoring")
        self.assertEqual(categories["change_impact_unreaudited"]["severity"], "warning")
        self.assertIn("results/main.csv", categories["change_impact_unreaudited"]["text"])

        report = render_report(
            green_like_dataset(), monitor_info=monitor_info
        )
        for needle in (
            'data-monitor-impact="true"',
            'data-monitor-scope="true"',
            "监测变化",
            "材料范围与索引",
            "README 修改仅涉及文档",
            "本次未调用模型",
            "相关变更 1 项",
            "忽略的变更 1 项",
            "results/main.csv",
            "候选 40 个文件",
            "仅索引 10 个文件",
            "仅索引类别",
            "raw <strong>7</strong>",
            "仅索引样例 2 项",
            "raw/big.csv",
            "媒体视频".replace("媒体视频", "media/video.mp4"),
            "快照存储：按内容去重",
            "避免写入字节 99000",
            "请求 profile auto，实际使用 research",
            "candidate size above auto budget",
        ):
            self.assertIn(needle, report)
        # No huge full index list is emitted; only the preview is rendered.
        self.assertNotIn("raw/all-other-file.csv", report)
        self.assertNotIn("http://", report)

    def test_monitor_fields_are_escaped_and_old_records_still_render(self):
        monitor_info = {
            "run_index": 2,
            "is_first_run": False,
            "change_impact": {
                "summary": ['<script>alert("impact")</script>'],
                "model_called": False,
                "model_call_reason": "<b>reason</b>",
                "ignored_changes": [
                    {
                        "path": "<bad>.csv",
                        "change": "modified",
                        "reason": "<i>ignored</i>",
                    }
                ],
                "relevant_changes": [],
            },
            "snapshot": {
                "case_id": "<case>",
                "file_count": 1,
                "fingerprint": "0011223344556677",
                "material_scope": {
                    "profile_used": "research",
                    "candidate_files": 1,
                    "selected_files": 0,
                    "indexed_files_count": 1,
                    "indexed_bytes": 10,
                    "indexed_preview": [
                        {
                            "path": "<script>preview()</script>",
                            "size": 10,
                            "category": "<cat>",
                            "reason": "<b>why</b>",
                        }
                    ],
                },
            },
        }
        report = render_report(green_like_dataset(), monitor_info=monitor_info)
        self.assertIn("&lt;script&gt;alert(&quot;impact&quot;)&lt;/script&gt;", report)
        self.assertNotIn('<script>alert("impact")</script>', report)
        self.assertIn("&lt;b&gt;reason&lt;/b&gt;", report)
        self.assertNotIn("<b>reason</b>", report)
        self.assertIn("&lt;bad&gt;.csv", report)
        self.assertNotIn("<bad>.csv", report)
        self.assertIn("&lt;i&gt;ignored&lt;/i&gt;", report)
        self.assertIn("&lt;script&gt;preview()&lt;/script&gt;", report)
        self.assertNotIn("<script>preview()</script>", report)
        self.assertIn("&lt;cat&gt;", report)
        self.assertNotIn("<case>", report)

        # Old monitor records without the optional fields keep working.
        old_report = render_report(
            green_like_dataset(),
            monitor_info={
                "run_index": 1,
                "is_first_run": True,
                "new_round_ids": [],
                "changed_files": [],
                "affected_round_ids": [],
                "changes_since_previous": [],
            },
        )
        self.assertIn("首次监测运行", old_report)
        self.assertNotIn('data-monitor-impact="true"', old_report)
        self.assertNotIn('data-monitor-scope="true"', old_report)
        self.assertNotIn("材料范围与索引", old_report)
        old_insights = build_insights(
            green_like_dataset(),
            monitor_info={"run_index": 1, "is_first_run": True},
        )
        self.assertFalse(old_insights["monitor"]["change_impact"]["available"])
        self.assertFalse(old_insights["monitor"]["material_scope"]["available"])
        self.assertFalse(old_insights["monitor"]["storage"]["available"])
        self.assertEqual(old_insights["monitor"]["material_scope"]["lines"], [])

    def test_evolution_is_deterministic_and_does_not_mutate_inputs(self):
        data = green_like_dataset()
        before = copy.deepcopy(data)
        monitor_info = {
            "change_impact": {"summary": ["doc only"], "model_called": False},
            "snapshot": {"material_scope": {"indexed_files_count": 1}},
        }
        monitor_before = copy.deepcopy(monitor_info)
        first = build_insights(data, monitor_info=monitor_info)
        second = build_insights(data, monitor_info=monitor_info)
        self.assertEqual(first, second)
        self.assertEqual(data, before)
        self.assertEqual(monitor_info, monitor_before)
        json.dumps(first)

    def test_user_facing_wording_avoids_recommendations_and_quality_scores(self):
        insights = build_insights(green_like_dataset())
        evolution = insights["evolution"]
        texts = [
            evolution["disclaimer"],
            evolution["claim_note"],
            evolution["thread_note"],
            evolution["summary"]["text"],
            evolution["summary"]["caveat"],
            evolution["convergence"]["disclaimer"],
            evolution["goal_association"]["note"],
            evolution["goal_association"]["review_note"],
            evolution["goal_association"]["review_note"],
            " ".join(evolution["goal_association"]["caveats"]),
            evolution["repetition"]["disclaimer"],
            " ".join(evolution["repetition"]["caveats"]),
            evolution["repetition"]["non_judgment_note"],
            insights["direction"]["disclaimer"],
        ]
        texts.extend(item["text"] for item in insights["attention_all"])
        joined = " ".join(texts).lower()
        for banned in (
            "should",
            "recommend",
            "next step",
            "low-yield",
            "off-course",
            "低产出",
            "低效率",
            "建议",
            "下一步",
            "优先级",
            "偏离目标",
            "off_course",
        ):
            self.assertNotIn(banned, joined, banned)
        # Terms that are allowed only as explicit non-judgment caveats.
        self.assertIn("不等于主张为假", evolution["convergence"]["disclaimer"])
        self.assertIn("不构成停滞", evolution["repetition"]["disclaimer"])
        self.assertIn("需要研究者复核", evolution["goal_association"]["note"])
        report = render_report(green_like_dataset())
        self.assertNotIn("低产出", report)
        self.assertNotIn("可能是停滞或循环", report)
        self.assertNotIn("低产出片段", report)
        self.assertNotIn("should", report.lower())
        self.assertNotIn("off-course", report.lower())


class EvolutionReportTests(unittest.TestCase):
    def test_demo_report_renders_evolution_section_and_offline(self):
        data = demo_audit()
        self.assertEqual(validate_dataset(data), [])
        verification = run_verification(
            data,
            ROOT / "examples" / "demo" / "research",
            checked_at="2026-12-30T12:00:00Z",
        )
        html = render_report(data, verification=verification)
        self.assertIn('id="evolution"', html)
        self.assertIn('id="evolution-summary"', html)
        self.assertIn('href="#evolution"', html)
        self.assertIn("研究演化", html)
        self.assertIn("研究演化摘要", html)
        self.assertIn("查看演化时间线", html)
        self.assertIn('class="section-number">05</span><div><h2>研究演化</h2>', html)
        self.assertLess(html.index('id="claims"'), html.index('id="evolution"'))
        self.assertLess(html.index('id="evolution"'), html.index('id="blind"'))
        self.assertLess(html.index('id="blind"'), html.index('id="threads"'))
        # TOC order.
        self.assertLess(html.index('href="#claims"'), html.index('href="#evolution"'))
        self.assertLess(html.index('href="#evolution"'), html.index('href="#blind"'))
        self.assertIn('<span class="toc-num">05</span><span class="toc-cn">研究演化</span>', html)
        self.assertIn('<span class="toc-num">09</span><span class="toc-cn">审计协议</span>', html)
        # Homepage summary answers current state / recent changes / direction /
        # uncertainty / evidence conflict.
        for needle in (
            "当前状态",
            "最近变化",
            "线程与共现",
            "目标关联",
            "核对状态",
            "最新记录证据状态",
            "最近 5 轮（08–12）记录 4 条主张变化条目，其中 3 次为状态变化",
            "重新打开 1 次",
            "3 个线程中，3 个在最近 5 轮有活动",
            "没有显式的线程-目标映射",
            "需要关注 3 条",
        ):
            self.assertIn(needle, html)
        # Claim timelines and every recorded change's before/after fields.
        self.assertIn('<details class="evo-claim" data-claim-id="C-main">', html)
        self.assertIn('<details class="evo-claim" data-claim-id="C-mechanism">', html)
        self.assertIn("主张时间线", html)
        self.assertIn("Pilot the primary outcome", html)
        self.assertIn("未检验", html)
        self.assertIn("提示性", html)
        self.assertIn("evo-state-row is-changed", html)
        self.assertIn("evo-state-row is-same", html)
        self.assertIn("A first manipulation narrows the mechanism question", html)
        self.assertIn("此后 3 轮无变化记录", html)
        self.assertIn("此后 4 轮无变化记录", html)
        # Threads, goals, repetition.
        self.assertIn("线程演化与同轮共现", html)
        self.assertIn("同轮共现只表示两个线程在同一轮同时出现", html)
        self.assertIn("其后首次出现", html)
        self.assertIn("无状态变化候选", html)
        self.assertIn("第 06 轮", html)
        self.assertIn("这些线索的替代解释", html)
        self.assertIn("复现或稳健性检验", html)
        self.assertIn("不构成停滞、低效", html)
        self.assertIn("记录中没有显式的线程-目标映射", html)
        self.assertIn("目标由研究者所有", html)
        self.assertIn("这些候选不是停滞、低效或方向判断", html)
        self.assertIn("不表示依赖、派生、父子关系或因果", html)
        # Offline / no external assets / no JS requirement for core content.
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("<link", html)
        self.assertNotIn("<script src", html)
        self.assertIn("<section class=\"section\" id=\"evolution\">", html)
        # Attention panel still exists and no longer contains direction clues.
        self.assertIn('id="attention"', html)
        self.assertIn('id="direction"', html)
        self.assertIn("按核对严重度排列", html)
        self.assertIn("仅列出证据冲突", html)

    def test_green_like_report_goal_available_cooccurrence_and_repetition(self):
        data = green_like_dataset()
        self.assertEqual(validate_dataset(data), [])
        html = render_report(data)
        self.assertIn("6/9 个线程显式映射到 4/4 个已声明目标", html)
        self.assertIn("记录映射 · 需研究者复核", html)
        self.assertIn("直接关联既有终极目标", html)
        self.assertIn("Does the main effect generalize?", html)
        self.assertIn("（目标待定）", html)
        self.assertIn("关联阶段/其他目标", html)
        self.assertIn("按轮次的活动拆分", html)
        self.assertIn("无主张变化", html)
        self.assertIn("T7", html)
        self.assertIn("Exploration A", html)
        # Co-occurrence and branching are rendered directionally, not as dependencies.
        self.assertIn("同轮共现对", html)
        self.assertIn("Main", html)
        self.assertIn("Replication", html)
        self.assertIn("线程首次出现序列", html)
        self.assertIn("仅按首次活动轮次的时间先后列出", html)
        self.assertIn("只表示时间先后，不表示派生", html)
        # Repeated unchanged entries and no-state-change runs.
        self.assertIn("“状态未变”条目 3 条", html)
        self.assertIn("同一主张重复出现“状态未变”的轮次", html)
        self.assertIn("C2 2 次", html)
        self.assertIn("连续无状态变化片段", html)
        self.assertIn("第 12 轮", html)
        self.assertIn("第 13 轮", html)
        # Summary metrics reflect the recorded counts.
        for needle in (
            "近 5 轮有变化主张",
            "近 5 轮活跃线程",
            "目标映射线程",
            "达到“支持”",
            "未达“支持”",
            "重新打开",
            "共 10 条主张",
            "共 9 个线程 · 需研究者复核",
        ):
            self.assertIn(needle, html)
        self.assertIn("6 次", html)  # six recorded transitions to supported
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    def test_report_has_evolution_css_hooks_mobile_and_print_rules(self):
        html = render_report(green_like_dataset())
        css = html.split("<style>", 1)[1].split("</style>", 1)[0]
        for selector in (
            ".evo-summary-lines",
            ".evo-metrics",
            ".evo-series",
            ".evo-claim-head",
            ".evo-state-grid",
            ".evo-thread-head",
            ".evo-goal-head",
            ".evo-candidate-list",
            ".evo-caveat-box",
            ".evo-drill",
            ".monitor-blocks",
            ".monitor-block",
        ):
            self.assertIn(selector, css)
        mobile = css[
            css.index("@media (max-width: 680px)") : css.index(
                "@media (max-width: 420px)"
            )
        ]
        self.assertIn(".evo-claim-head", mobile)
        self.assertIn(".evo-claim-body", mobile)
        self.assertIn(".evo-metrics", mobile)
        self.assertIn(".evo-thread-head", mobile)
        self.assertIn(".evo-summary-line", mobile)
        self.assertIn(".evo-split-row", mobile)
        self.assertIn(".monitor-block", mobile)
        print_block = css[css.index("@media print") :]
        self.assertIn(".evo-claim", print_block)
        self.assertIn(".evo-change", print_block)
        self.assertIn(".evo-series-cell", print_block)
        self.assertIn(".evo-claim-head::after", print_block)
        self.assertIn(".monitor-block", print_block)
        # Print beforeprint script opens the evolution drilldowns too.
        self.assertIn(".evo-claim, .evo-thread, .evo-drill", html)
        self.assertIn("@page { size: A4", css)

    def test_empty_record_evolution_renders_honestly(self):
        data = {
            "schema_version": "0.7",
            "project": {"id": "empty", "title": "Empty"},
            "review": {"status": "ai_draft"},
            "envelope": {
                "id": "env-empty",
                "version": 1,
                "name": "Empty envelope",
                "round_ids": ["01"],
                "extends_future": False,
            },
            "goals": [
                {
                    "id": "g1",
                    "level": "ultimate",
                    "status": "existing",
                    "statement": "Does anything exist?",
                    "success_conditions": [],
                }
            ],
            "target_axis": {"status": "not_assessed", "reason": "Synthetic."},
            "threads": [],
            "claims": [],
            "blind_reviews": [],
            "rounds": [],
        }
        self.assertEqual(validate_dataset(data), [])
        insights = build_insights(data)
        self.assertTrue(insights["evolution"]["empty"])
        self.assertEqual(insights["evolution"]["summary"]["items"][0]["text"], "尚无主张级状态记录。")
        html = render_report(data)
        self.assertIn("本记录尚无已审计轮次、线程或主张，暂无可展示的研究演化。", html)
        self.assertIn("主张级状态尚未记录", html)
        self.assertNotIn("http://", html)


if __name__ == "__main__":
    unittest.main()
