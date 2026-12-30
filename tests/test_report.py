import pathlib
import tempfile
import unittest

from roundweft.report import render_report
from roundweft.verification import run_verification
from tests.test_schema import (
    custom_dataset,
    reviewed_dataset,
    sourced_dataset,
    valid_dataset,
)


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


def whole_file_dataset():
    data = checked_dataset()
    for round_item in data["rounds"]:
        for ref in round_item["evidence_refs"]:
            ref["locator"] = "whole file"
        for change in round_item.get("claim_changes", []):
            for ref in change.get("evidence_refs", []):
                ref["locator"] = "whole file"
    return data


class ReportTests(unittest.TestCase):
    def test_report_contains_scope_goal_and_rounds(self):
        data = valid_dataset()
        data["goals"][0]["statement"] = "<unsafe>"
        html = render_report(data)
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn("env-a", html)
        self.assertIn("AI 初稿", html)
        self.assertIn("目标轴不评估", html)
        self.assertIn("First", html)
        self.assertIn("&lt;unsafe&gt;", html)
        self.assertNotIn("<unsafe>", html)
        self.assertNotIn("<script src", html)
        self.assertNotIn("<link", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertIn('<html lang="zh-CN" data-theme="light">', html)
        self.assertIn('id="theme-toggle"', html)

    def test_primary_effect_counts(self):
        html = render_report(valid_dataset())
        self.assertIn('data-effect="expand" data-count="1"', html)
        self.assertIn('data-effect="deepen" data-count="1"', html)

    def test_every_round_appears(self):
        data = valid_dataset()
        for number in ("03", "04", "05"):
            claim_id = f"C-{number}"
            data["claims"].append(
                {
                    "id": claim_id,
                    "thread_id": "T1",
                    "statement": f"Claim recorded in round {number}.",
                }
            )
            item = dict(data["rounds"][1])
            item["id"] = number
            item["title"] = f"Round {number}"
            item["primary_effect"] = "expand"
            item["effects"] = ["expand"]
            item["effect_basis"] = []
            item["claim_changes"] = [
                {
                    "claim_id": claim_id,
                    "change": "introduced",
                    "before": {
                        "evidence": "untested",
                        "scope": "Not yet stated.",
                        "disposition": "proposed",
                        "maturity": "unassessed",
                    },
                    "after": {
                        "evidence": "suggestive",
                        "scope": f"Scope recorded in round {number}.",
                        "disposition": "proposed",
                        "maturity": "provisional",
                    },
                    "note": "Introduced while checking that every round appears.",
                    "evidence_refs": [{"path": "b.csv", "locator": "row 3"}],
                }
            ]
            data["rounds"].append(item)
            data["envelope"]["round_ids"].append(number)
        html = render_report(data)
        for number in ("01", "02", "03", "04", "05"):
            self.assertIn(f"round-{number}", html)

    def test_effects_have_tally_filters_and_no_thread_composition(self):
        html = render_report(valid_dataset())
        self.assertIn('class="effect-table"', html)
        self.assertIn('class="panel effect-panel"', html)
        self.assertIn('data-filter="all"', html)
        self.assertIn('data-filter="expand"', html)
        self.assertIn('id="ledger-search"', html)
        self.assertIn('id="ledger-status"', html)
        self.assertNotIn("Primary effect share by thread", html)
        self.assertNotIn("A round counts in each thread it touches", html)

    def test_custom_protocol_drives_labels_tones_and_gates(self):
        html = render_report(custom_dataset())
        self.assertIn("Lab audit protocol", html)
        self.assertIn("v2.1", html)
        self.assertIn("推进", html)
        self.assertIn("停滞", html)
        self.assertIn('data-effect="advance" data-count="1"', html)
        self.assertIn("tone-deepen", html)
        self.assertIn("范围确定", html)
        self.assertIn("独立复现", html)
        self.assertIn("通过", html)
        self.assertNotIn("data-effect=\"deepen\"", html)

    def test_calibration_overrides_labels_without_hiding_original_ledger(self):
        html = render_report(reviewed_dataset())
        self.assertIn("研究者已审阅", html)
        self.assertIn('data-effect="maintain" data-count="1"', html)
        self.assertIn('data-effect="expand" data-count="0"', html)
        self.assertIn("Reclassified after checking the repository.", html)
        self.assertIn("Only the pipeline was cleaned.", html)
        self.assertIn("Researcher", html)
        self.assertIn("已修改", html)

    def test_blind_section_is_explicit_when_no_reviews_exist(self):
        html = render_report(valid_dataset())
        self.assertIn('id="blind"', html)
        self.assertIn("尚未记录盲评", html)
        self.assertIn("覆盖 0/2 轮", html)
        self.assertIn("calibration --blind", html)

    def test_blind_section_compares_ai_and_human_labels(self):
        data = valid_dataset()
        data["blind_reviews"] = [
            {
                "round_id": "02",
                "reviewer": "Researcher",
                "reviewed_at": "2026-12-30",
                "ai": {
                    "primary_effect": "deepen",
                    "effects": ["deepen", "maintain"],
                    "thread_ids": ["T1"],
                },
                "human": {
                    "primary_effect": "deepen",
                    "effects": ["deepen"],
                    "thread_ids": ["T1"],
                },
                "note": "I read the comparison as deepening the main claim only.",
            }
        ]
        html = render_report(data)
        self.assertIn("盲评对照", html)
        self.assertIn("Researcher", html)
        self.assertIn("主效果一致", html)
        self.assertIn("效果向量分歧", html)
        self.assertIn("人工理由", html)
        self.assertIn("I read the comparison as deepening the main claim only.", html)
        self.assertIn("覆盖 1/2 轮", html)

    def test_effect_basis_is_shown_in_the_round(self):
        html = render_report(valid_dataset())
        self.assertIn("判定依据", html)
        self.assertIn("既有主张获得支持", html)
        self.assertIn('href="#claim-C1"', html)

    def test_claim_conflict_warning_is_rendered_but_not_rejected(self):
        data = valid_dataset()
        first = data["rounds"][0]["claim_changes"][0]
        second = data["rounds"][1]["claim_changes"][0]
        first["after"]["evidence"] = "supported"
        second["before"]["evidence"] = "supported"
        second["after"]["evidence"] = "insufficient"
        html = render_report(data)
        self.assertIn("方向提醒", html)
        self.assertIn("strengthened but evidence moved from supported to insufficient", html)
        self.assertIn("claim-warning", html)

    def test_empty_draft_renders(self):
        data = valid_dataset()
        data["rounds"] = []
        data["threads"] = []
        data["claims"] = []
        html = render_report(data)
        self.assertIn("no audited rounds yet", html)
        self.assertIn('data-effect="unclear" data-count="0"', html)
        self.assertIn("主张级状态尚未记录", html)

    def test_round_sources_are_shown_in_the_envelope_card(self):
        html = render_report(sourced_dataset())
        self.assertIn("轮次来源 / Round sources", html)
        self.assertIn("notes/round-01.md", html)
        self.assertIn("Opening notes.", html)
        self.assertIn("results", html)

    def test_claims_render_before_after_states_and_evidence(self):
        html = render_report(valid_dataset())
        self.assertIn('id="claims"', html)
        self.assertIn("Retrieval practice improves delayed recall.", html)
        self.assertIn("支持增强", html)
        self.assertIn("提示性", html)
        self.assertIn("已检验", html)
        self.assertIn("claim-change", html)
        self.assertIn("claim-refs", html)
        self.assertIn('href="#round-02"', html)

    def test_claim_statement_is_escaped(self):
        data = valid_dataset()
        data["claims"][0]["statement"] = "<unsafe-claim>"
        html = render_report(data)
        self.assertIn("&lt;unsafe-claim&gt;", html)
        self.assertNotIn("<unsafe-claim>", html)

    def test_thread_matrix_is_neutral_and_does_not_encode_effects(self):
        html = render_report(valid_dataset())
        self.assertIn("matrix-node is-involved", html)
        self.assertIn("节点只表示该轮涉及此线程", html)
        self.assertIn("不表示深化、拓展或任何进展", html)
        self.assertNotIn("主效果 / primary effect", html.lower())
        self.assertNotIn('matrix-node tone-', html)

    def test_homepage_research_summary_is_content_grounded_and_labelled(self):
        html = render_report(valid_dataset())
        self.assertIn('id="research-narrative"', html)
        self.assertIn('data-research-narrative="extractive"', html)
        self.assertIn("结构化记录摘要", html)
        self.assertIn("结构化抽取 · 非新判断", html)
        self.assertIn("阅读边界", html)
        self.assertIn("是对结构化记录的抽取，不是新的科研判断", html)
        self.assertIn("终极目标", html)
        self.assertIn("Does the effect exist?", html)
        self.assertIn("最近 2 轮（01–02）", html)
        self.assertIn("C1 在第 01 轮新提出", html)
        self.assertIn("Retrieval practice improves delayed recall.", html)
        self.assertIn('class="change-points"', html)
        self.assertEqual(html.count('class="change-point"'), 3)
        self.assertIn("最近 2 轮依次为：“First”、“Second”。", html)
        self.assertIn('class="change-link" href="#claim-C1">C1</a>', html)

    def test_recent_rounds_include_recorded_summaries(self):
        html = render_report(valid_dataset())
        self.assertIn(
            '<span class="recent-summary">Opened a thread.</span>', html
        )
        self.assertIn('<span class="recent-summary">Tested it.</span>', html)

    def test_empty_record_narrative_is_honest(self):
        data = valid_dataset()
        data["rounds"] = []
        data["threads"] = []
        data["claims"] = []
        html = render_report(data)
        self.assertIn('data-research-narrative="extractive"', html)
        self.assertIn(
            "本记录尚无已审计轮次与主张，暂无可抽取的研究主题或主张变化。", html
        )
        self.assertIn("结构化抽取 · 非新判断", html)
        self.assertNotIn('class="change-points"', html)

    def test_offprint_stylesheet_has_dark_theme_and_print_rules(self):
        html = render_report(valid_dataset())
        self.assertIn(':root[data-theme="dark"]', html)
        self.assertIn("--desk:", html)
        self.assertIn("--signal:", html)
        self.assertIn("@media print", html)
        self.assertIn("@page { size: A4", html)
        self.assertNotIn("radial-gradient", html)
        self.assertNotIn("backdrop-filter", html)
        self.assertIn('class="verification-badge" data-verdict="not_run"', html)


class ReportVerificationTests(unittest.TestCase):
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

    def run_checked(self, data=None, **kwargs):
        data = checked_dataset() if data is None else data
        return data, run_verification(data, self.root, **kwargs)

    def assert_self_contained(self, html):
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("<link", html)
        self.assertNotIn("<script src", html)

    def test_no_verification_warns_and_never_claims_success(self):
        data = valid_dataset()
        html = render_report(data)
        self.assertIn('data-verification-status="not_run"', html)
        self.assertIn('<strong class="verification-status-label">未运行证据核验</strong>', html)
        self.assertIn("报告无法确认引用证据是否仍与当前文件一致", html)
        self.assertIn("审计记录未声明 L3 数值断言（0/2 轮覆盖）", html)
        self.assertIn("render --project-root", html)
        self.assertIn("monitor", html)
        self.assertIn("声明 L3 覆盖 0/2 轮", html)
        self.assertIn("0/2 轮 · 0.0%", html)
        self.assertIn("未运行核验", html)
        self.assertNotIn('data-verification-status="verified"', html)
        self.assertNotIn('<strong class="verification-status-label">核验通过</strong>', html)
        self.assertNotIn("全部精确通过", html)
        self.assertNotIn("证据核验未通过", html)
        self.assertIn("未提供监测运行信息，无法比较上次监测", html)
        self.assert_self_contained(html)

    def test_not_run_still_shows_declared_l3_coverage(self):
        html = render_report(checked_dataset())
        self.assertIn('data-verification-status="not_run"', html)
        self.assertIn("审计记录声明了 2 组 / 2 条 L3 数值断言", html)
        self.assertIn("按声明覆盖 2/2 轮（100.0%）", html)
        self.assertIn("声明值，尚未执行", html)
        # Declared coverage does not approve anything.
        self.assertIn("尚未核验", html)
        self.assertNotIn("全部精确通过", html)

    def test_verified_report_scope_and_attention_empty_state(self):
        data, verification = self.run_checked(
            checked_at="2026-12-30T12:00:00Z"
        )
        html = render_report(data, verification=verification)
        self.assertIn('data-verification-status="verified"', html)
        self.assertIn('<strong class="verification-status-label">核验通过</strong>', html)
        self.assertIn("L2 定位 4/4 全部精确通过", html)
        self.assertIn("L3 已声明 2 组 / 2 条数值断言全部通过", html)
        self.assertIn("2/2 轮 · 100.0%", html)
        self.assertIn("核验只说明引用位置与显式数值断言匹配，不代表研究判断或标签为真", html)
        self.assertIn("已通过数值断言", html)
        self.assertIn("未发现硬失败项", html)
        self.assertIn('snapshot-verification is-verified', html)
        self.assertIn("证据核验：核验通过", html)
        self.assertNotIn("证据核验未通过", html)
        self.assertNotIn("未运行证据核验", html)
        self.assertIn(
            "当前没有从结构化记录中识别出的证据冲突、需重新审计事项、"
            "主张不确定性、核验覆盖缺口或监测/范围不确定性。",
            html,
        )
        self.assertIn("方向与收敛线索", html)
        self.assertIn("不是研究真值", html)
        self.assertIn("需要研究者", html)
        self.assertIn("未提供监测运行信息，无法比较上次监测", html)
        self.assert_self_contained(html)

    def test_failed_l3_report_differs_and_contains_reason_and_round_link(self):
        data = checked_dataset()
        data["rounds"][1]["value_checks"][0]["assertions"][0]["expected"] = 99
        clean = checked_dataset()
        _, clean_verification = self.run_checked(clean)
        clean_html = render_report(clean, verification=clean_verification)
        no_html = render_report(data)
        _, failed_verification = self.run_checked(data)
        failed_html = render_report(data, verification=failed_verification)
        self.assertNotEqual(failed_html, clean_html)
        self.assertNotEqual(failed_html, no_html)
        self.assertIn('data-verification-status="failed"', failed_html)
        self.assertIn(
            '<strong class="verification-status-label">证据核验未通过</strong>',
            failed_html,
        )
        self.assertIn("证据核验未通过：共 1 个硬失败项", failed_html)
        self.assertIn("L3 数值断言未通过", failed_html)
        self.assertIn("The base estimate in b.csv is positive.", failed_html)
        self.assertIn("V-02-1", failed_html)
        self.assertIn('href="#round-02"', failed_html)
        self.assertIn("not greater than expected 99", failed_html)
        self.assertIn("<dt>expected</dt><dd>99</dd>", failed_html)
        self.assertIn("<dt>actual</dt><dd>0.52</dd>", failed_html)
        self.assertIn("未通过", failed_html)
        self.assertIn("核验失败项 / Failures", failed_html)
        # A failed report must not reuse the verified label or the empty state.
        self.assertNotIn(
            '<strong class="verification-status-label">核验通过</strong>', failed_html
        )
        self.assertNotIn(
            "当前没有从结构化记录中识别出的证据冲突、需重新审计事项", failed_html
        )
        self.assertIn("已通过数值断言", failed_html)
        self.assertIn("核验失败", failed_html)
        self.assertIn('data-verification-status="verified"', clean_html)
        self.assertNotIn('data-verification-status="verified"', failed_html)
        self.assertNotIn('data-verification-status="verified"', no_html)
        self.assert_self_contained(failed_html)

    def test_verdict_stamps_and_numbered_exhibits_distinguish_states(self):
        no_html = render_report(valid_dataset())
        self.assertIn('data-verdict="not_run"', no_html)
        self.assertIn('<span class="stamp-en">NOT RUN</span>', no_html)

        data, verification = self.run_checked(checked_dataset())
        verified_html = render_report(data, verification=verification)
        self.assertIn('data-verdict="verified"', verified_html)
        self.assertIn('<span class="stamp-en">VERIFIED</span>', verified_html)
        self.assertNotIn('<span class="stamp-en">FAILED</span>', verified_html)

        partial = checked_dataset()
        partial["rounds"][0]["value_checks"] = []
        _, partial_verification = self.run_checked(partial)
        partial_html = render_report(partial, verification=partial_verification)
        self.assertIn('data-verdict="partial"', partial_html)
        self.assertIn('<span class="stamp-en">PARTIAL</span>', partial_html)
        self.assertNotIn('data-verdict="verified"', partial_html)

        failed = checked_dataset()
        failed["rounds"][0]["value_checks"][0]["assertions"][0]["expected"] = 99
        failed["rounds"][1]["value_checks"][0]["assertions"][0]["expected"] = 99
        _, failed_verification = self.run_checked(failed)
        failed_html = render_report(failed, verification=failed_verification)
        self.assertIn('data-verdict="failed"', failed_html)
        self.assertIn('<span class="stamp-en">FAILED</span>', failed_html)
        self.assertIn('class="exhibit-no"', failed_html)
        self.assertIn("Exhibit 01", failed_html)
        self.assertIn("Exhibit 02", failed_html)
        self.assertLess(
            failed_html.index("Exhibit 01"), failed_html.index("Exhibit 02")
        )
        self.assertNotIn('data-verdict="verified"', failed_html)

    def test_l3_failed_report_also_shows_coverage_gap(self):
        data = checked_dataset()
        data["rounds"][0]["value_checks"] = []
        data["rounds"][1]["value_checks"][0]["assertions"][0]["expected"] = 99
        _, verification = self.run_checked(data)
        html = render_report(data, verification=verification)
        self.assertIn('data-verification-status="failed"', html)
        # Coverage is 1/2 even though a check failed; it is not 100%.
        self.assertIn("1/2 轮 · 50.0%", html)
        self.assertIn("未覆盖轮次", html)
        self.assertIn('<a class="round-chip" href="#round-01">01</a>', html)
        self.assertIn("尚未核验", html)
        self.assertIn("not greater than expected 99", html)
        self.assertIn('href="#round-02"', html)
        self.assertNotIn("全部精确通过", html)

    def test_l3_partial_coverage_is_not_all_verified(self):
        data = checked_dataset()
        data["rounds"][0]["value_checks"] = []
        _, verification = self.run_checked(data)
        html = render_report(data, verification=verification)
        self.assertIn('data-verification-status="partial"', html)
        self.assertIn(
            '<strong class="verification-status-label">部分核验通过</strong>', html
        )
        self.assertIn("L3 已执行 1 组 / 1 条数值断言", html)
        self.assertIn("1/2 轮 · 50.0%", html)
        self.assertIn("未覆盖轮次", html)
        self.assertIn('<a class="round-chip" href="#round-01">01</a>', html)
        self.assertIn("无 L3 覆盖的轮次", html)
        self.assertIn("因此只视为部分核验通过，不表示全部通过", html)
        self.assertNotIn(
            '<strong class="verification-status-label">核验通过</strong>', html
        )
        self.assertNotIn("全部精确通过", html)
        self.assertNotIn('data-verification-status="verified"', html)

    def test_zero_l3_groups_with_vacuous_flag_is_not_reported_as_passed(self):
        data = valid_dataset()
        _, verification = self.run_checked(data)
        html = render_report(data, verification=verification)
        self.assertIn('data-verification-status="partial"', html)
        self.assertIn(
            '<strong class="verification-status-label">部分核验通过</strong>', html
        )
        self.assertIn("L3 数值断言 0 组", html)
        self.assertIn("尚未核验任何数值断言", html)
        self.assertIn("0/2 轮 · 0.0%", html)
        self.assertIn("无 L3 覆盖的轮次", html)
        self.assertIn("L3 数值覆盖", html)
        self.assertNotIn(
            '<strong class="verification-status-label">核验通过</strong>', html
        )
        self.assertNotIn("全部精确通过", html)
        self.assertNotIn('data-verification-status="verified"', html)
        self.assertNotIn("已通过数值断言 2", html)

    def test_l2_whole_file_is_partial_and_lists_coarse_locators(self):
        data = whole_file_dataset()
        _, verification = self.run_checked(data)
        html = render_report(data, verification=verification)
        self.assertIn('data-verification-status="partial"', html)
        self.assertIn(
            '<strong class="verification-status-label">部分核验通过</strong>', html
        )
        self.assertIn("<strong>L2 定位：</strong>0/4 精确通过；整文件 4", html)
        self.assertIn("整文件定位", html)
        self.assertIn("未精确核验的引用 / Incomplete locators", html)
        self.assertIn("整文件、部分或无法解析的定位不计为通过", html)
        self.assertIn("L2 只证明文件与定位存在", html)
        self.assertNotIn("L2 定位 4/4 全部精确通过", html)
        self.assertNotIn("全部精确通过", html)
        self.assertNotIn("证据核验未通过", html)
        self.assertNotIn('data-verification-status="verified"', html)

    def test_l2_failed_locator_is_rendered_with_round_link(self):
        data = checked_dataset()
        data["rounds"][0]["evidence_refs"][0]["locator"] = "row 99"
        data["rounds"][0]["claim_changes"][0]["evidence_refs"][0]["locator"] = "row 99"
        _, verification = self.run_checked(data)
        html = render_report(data, verification=verification)
        self.assertIn('data-verification-status="failed"', html)
        self.assertIn(
            '<strong class="verification-status-label">证据核验未通过</strong>', html
        )
        self.assertIn("L2 定位失败", html)
        self.assertIn('href="#round-01"', html)
        self.assertIn("<code>a.csv</code>", html)
        self.assertIn("row 99", html)
        self.assertIn(
            "<strong>L2 定位：</strong>2/4 精确通过；整文件 0、部分 0、无法解析 0、失败 2",
            html,
        )
        self.assertIn("核验失败项 / Failures", html)
        self.assertIn("L2 只证明文件与定位存在", html)
        self.assert_self_contained(html)

    def test_evidence_drift_and_check_only_stale_show_reaudit(self):
        data = checked_dataset()
        drift = {
            "status": "changed",
            "changed_files": ["a.csv"],
            "affected_round_ids": ["01"],
            "reason": "a.csv was rewritten after the audit",
        }
        _, verification = self.run_checked(data, drift=drift)
        html = render_report(data, verification=verification)
        self.assertIn('data-verification-status="partial"', html)
        self.assertIn('data-reaudit="true"', html)
        self.assertIn("需重新审计 / Re-audit needed", html)
        self.assertIn("证据基线自上次监测快照以来已变化", html)
        self.assertIn("变更文件 1 个：<code>a.csv</code>", html)
        self.assertIn("受影响既有轮次", html)
        self.assertIn('href="#round-01"', html)
        self.assertIn("a.csv was rewritten after the audit", html)
        self.assertIn("证据基线或核验结果已过期，需重新审计", html)
        self.assertIn("需重新审计", html)
        self.assertNotIn("证据核验未通过", html)
        self.assertNotIn('data-verification-status="verified"', html)

        check_only = {
            "status": "changed",
            "check_only_stale": True,
            "changed_files": ["b.csv"],
            "affected_round_ids": ["02"],
        }
        _, stale_verification = self.run_checked(data, drift=check_only)
        stale_html = render_report(data, verification=stale_verification)
        self.assertIn("仅检查（check-only）快照与当前证据不一致", stale_html)
        self.assertIn("check-only 快照不一致", stale_html)
        self.assertIn("需重新审计 / Re-audit needed", stale_html)
        self.assertIn('data-reaudit="true"', stale_html)
        self.assertIn('data-verification-status="partial"', stale_html)
        self.assertIn("漂移：有变化，需重新审计（check-only 快照不一致）", stale_html)

        # Monitor metadata alone (check_only + changed drift) also marks it as
        # check-only stale, even if the drift payload omitted the flag.
        _, inferred = self.run_checked(
            data,
            drift={
                "status": "changed",
                "changed_files": ["a.csv"],
                "affected_round_ids": ["01"],
            },
        )
        inferred_html = render_report(
            data,
            verification=inferred,
            monitor_info={
                "run_index": 2,
                "is_first_run": False,
                "check_only": True,
                "reused_audit": True,
            },
        )
        self.assertIn("仅检查（check-only）快照与当前证据不一致", inferred_html)
        self.assertIn("check-only 快照不一致", inferred_html)
        self.assertIn('data-reaudit="true"', inferred_html)

    def test_failure_statement_and_monitor_metadata_are_escaped(self):
        data = checked_dataset()
        data["rounds"][1]["value_checks"][0]["statement"] = (
            '<script>alert("pwn")</script> & <b>bad</b>'
        )
        data["rounds"][1]["value_checks"][0]["assertions"][0]["expected"] = 99
        verification = run_verification(data, self.root)
        monitor_info = {
            "run_id": '<run&"1">',
            "run_index": 2,
            "is_first_run": False,
            "agent": '<img src=x onerror="alert(1)">',
            "round_inference": {
                "method": "<b>method</b>",
                "confidence": 0.5,
                "assumptions": ["<i>assumption</i>"],
            },
            "new_round_ids": ["<03>"],
            "changed_files": ["<bad>.csv"],
            "affected_round_ids": ["<02>"],
            "changes_since_previous": {
                "labels": ["<script>label()</script>"],
                "claims": ["<claim>"],
            },
            "snapshot": {
                "case_id": "<case>",
                "file_count": 1,
                "fingerprint": '"><svg/onload=1>',
                "created_at": "<time>",
            },
            "previous_run": {"run_index": 1, "generated_at": "<prev>"},
        }
        html = render_report(data, verification=verification, monitor_info=monitor_info)
        self.assertIn(
            "&lt;script&gt;alert(&quot;pwn&quot;)&lt;/script&gt;", html
        )
        self.assertNotIn('<script>alert("pwn")</script>', html)
        self.assertIn("&lt;b&gt;bad&lt;/b&gt;", html)
        self.assertNotIn("<b>bad</b>", html)
        self.assertIn('&lt;img src=x onerror=&quot;alert(1)&quot;&gt;', html)
        self.assertNotIn("<img src=x onerror=", html)
        self.assertIn("&lt;b&gt;method&lt;/b&gt;", html)
        self.assertNotIn("<b>method</b>", html)
        self.assertIn("&lt;i&gt;assumption&lt;/i&gt;", html)
        self.assertNotIn("<i>assumption</i>", html)
        self.assertIn("&lt;bad&gt;.csv", html)
        self.assertNotIn("<bad>.csv", html)
        self.assertIn("&lt;script&gt;label()&lt;/script&gt;", html)
        self.assertNotIn("<script>label()</script>", html)
        self.assertIn("&lt;claim&gt;", html)
        self.assertNotIn("<claim>", html)
        self.assertIn("&lt;svg/onloa", html)
        self.assertNotIn('"><svg/onload=1>', html)
        self.assertNotIn("<time>", html)
        self.assertNotIn("<case>", html)
        self.assertNotIn("<prev>", html)
        self.assertIn("not greater than expected 99", html)
        self.assertIn('href="#round-02"', html)
        self.assert_self_contained(html)

    def test_monitor_first_run_and_incremental_changes_are_rendered(self):
        data = checked_dataset()
        verification = run_verification(data, self.root)
        first = {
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
                "file_count": 2,
                "fingerprint": "abcdef0123456789",
                "created_at": "2026-12-30T09:59:00Z",
            },
        }
        first_html = render_report(data, verification=verification, monitor_info=first)
        self.assertIn("首次监测运行", first_html)
        self.assertIn("没有上次运行可比较", first_html)
        self.assertIn("首次监测", first_html)
        self.assertIn("audit-round-ids", first_html)
        self.assertIn("round ids are ordered", first_html)
        self.assertIn("abcdef012345", first_html)
        self.assertIn("2 个文件", first_html)
        self.assertIn("2026-12-30T09:59:00Z", first_html)
        self.assertIn("审计智能体：codex", first_html)
        self.assertNotIn("未提供监测运行信息", first_html)

        incremental = {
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
            "new_round_ids": ["03"],
            "changed_files": ["results/main.csv"],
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
        html = render_report(data, verification=verification, monitor_info=incremental)
        self.assertIn("自上次监测：新增 1 轮（03）", html)
        self.assertIn("变更 1 个文件", html)
        self.assertIn("results/main.csv", html)
        self.assertIn("受影响既有轮次 1 个（02）", html)
        self.assertIn("自上次监测的变化记录", html)
        self.assertIn("round 02: deepen -&gt; maintain", html)
        self.assertIn("C-main: supported -&gt; insufficient", html)
        self.assertIn("check-only：仅检查证据与快照，未重新审计", html)
        self.assertIn("上次运行", html)
        self.assertIn("001122334455", html)
        self.assertIn("4 个文件", html)
        self.assertIn("2026-12-31T09:59:00Z", html)
        self.assertIn("new round ids sort after existing ids", html)
        self.assertNotIn("首次监测运行", html)
        # Homepage dashboard landmarks and existing content coexist.
        for anchor in (
            'id="research-overview"',
            'id="verification"',
            'id="attention"',
            'id="direction"',
            'id="claims"',
            'id="ledger"',
            'id="blind"',
        ):
            self.assertIn(anchor, html)
        self.assertIn("研究概况", html)
        self.assertIn("需要关注", html)
        self.assertIn("方向与收敛线索", html)
        self.assertIn("最近 2 轮", html)
        self.assertIn("按轮次顺序 · 旧→新", html)
        self.assert_self_contained(html)

    def test_incremental_audit_monitor_strip_is_surfaced(self):
        html = render_report(
            valid_dataset(),
            monitor_info={
                "run_index": 2,
                "is_first_run": False,
                "incremental_audit": True,
                "reused_round_ids": ["01", "02"],
                "new_round_ids": ["03"],
                "changed_files": [],
                "affected_round_ids": [],
                "changes_since_previous": [],
            },
        )
        self.assertIn(
            "增量审计：复用旧 2 轮（01、02），仅审计新增 1 轮（03）。", html
        )
        self.assertNotIn("已重新运行审计", html)

    def test_attention_priorities_are_rendered_and_capped(self):
        data = checked_dataset()
        # One failing group plus an uncovered round produces two priority classes.
        data["rounds"][0]["value_checks"][0]["assertions"][0]["expected"] = 99
        data["rounds"][1]["value_checks"] = []
        verification = run_verification(data, self.root)
        html = render_report(data, verification=verification)
        self.assertIn('<section class="panel home-attention" id="attention"', html)
        self.assertIn("证据冲突", html)
        self.assertIn("按核对严重度排列", html)
        self.assertIn("第 01 轮", html)
        self.assertIn("第 02 轮", html)
        self.assertIn("失败详情", html)
        self.assertIn("覆盖缺口", html)
        self.assertIn("severity-critical", html)
        self.assertIn("severity-warning", html)


def documentation_monitor_info(signals):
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


def attention_item_html(html, marker):
    """Return the rendered attention <li> containing ``marker``."""
    index = html.index(marker)
    start = html.rfind('<li class="attention-item', 0, index)
    end = html.find("</li>", index)
    return html[start:end]


class DocumentationSignalReportTests(unittest.TestCase):
    def assert_offline(self, html):
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("<link", html)
        self.assertNotIn("<script src", html)

    def test_high_signal_block_and_warning_attention_are_rendered(self):
        signal = {
            "path": "README <draft>.md",
            "change": "modified",
            "severity": "high",
            "terms": ["sample leakage", "<withdrawn>"],
            "matched_lines": [
                {
                    "line": 12,
                    "text": (
                        'Due to sample leakage <script>alert("pwn")</script> & <b>bad</b> '
                        "see https://example.com/e?x=1&y=2"
                    ),
                    "terms": ["sample leakage", "<withdrawn>"],
                }
            ],
            "note": "<i>note</i> not a semantic verdict",
        }
        html = render_report(
            valid_dataset(), monitor_info=documentation_monitor_info([signal])
        )
        # Dedicated, clearly labelled block.
        self.assertIn('id="documentation-signals"', html)
        self.assertIn('data-documentation-signals="true"', html)
        self.assertIn("未映射文档 — 语义审阅未更新", html)
        self.assertIn("unmapped docs — semantic review not updated", html)
        self.assertIn("高风险 1 项 · 中风险 0 项", html)
        self.assertIn("<h5>高风险 <span class=\"count\">1</span></h5>", html)
        self.assertNotIn("<h5>中风险", html)
        # Paths, terms, line numbers and snippets are shown and escaped.
        self.assertIn("README &lt;draft&gt;.md", html)
        self.assertNotIn("README <draft>.md", html)
        self.assertIn("修改", html)
        self.assertIn("sample leakage", html)
        self.assertIn("&lt;withdrawn&gt;", html)
        self.assertNotIn("<withdrawn>", html)
        self.assertIn("第 12 行", html)
        self.assertIn(
            "&lt;script&gt;alert(&quot;pwn&quot;)&lt;/script&gt;", html
        )
        self.assertNotIn('<script>alert("pwn")</script>', html)
        self.assertIn("&lt;b&gt;bad&lt;/b&gt;", html)
        self.assertNotIn("<b>bad</b>", html)
        # URLs in documentation snippets are plain text and never a live scheme.
        self.assertIn("https&#58;//example.com/e?x=1&amp;y=2", html)
        self.assertIn("&lt;i&gt;note&lt;/i&gt; not a semantic verdict", html)
        self.assertNotIn("<i>note</i>", html)

        # Warning attention item, limited to monitoring, with honest wording.
        item_html = attention_item_html(html, "未映射文档发生变更")
        self.assertIn("attention-item severity-warning category-monitoring", item_html)
        self.assertIn("未映射文档发生变更：README &lt;draft&gt;.md", item_html)
        self.assertIn("sample leakage", item_html)
        self.assertIn("本次未调用模型，也未重新审计", item_html)
        self.assertIn("不代表相关语义结论成立", item_html)
        self.assertIn("请人工核对原文", item_html)
        self.assertIn("strict/full 重新审计", item_html)
        self.assertIn('href="#documentation-signals"', item_html)

        # The snippets stay in the dedicated block, not in evidence verification
        # or the attention list.
        docs_start = html.index('id="documentation-signals"')
        verification_start = html.index('id="verification"')
        attention_start = html.index('id="attention"')
        self.assertLess(docs_start, verification_start)
        self.assertLess(verification_start, attention_start)
        docs_slice = html[docs_start:verification_start]
        verification_slice = html[verification_start:attention_start]
        attention_slice = html[attention_start:]
        self.assertIn("第 12 行", docs_slice)
        self.assertIn("&lt;script&gt;alert(&quot;pwn&quot;)", docs_slice)
        self.assertNotIn("第 12 行", verification_slice)
        self.assertNotIn("第 12 行", attention_slice)
        self.assertNotIn("&lt;script&gt;alert(&quot;pwn&quot;)", attention_slice)
        self.assert_offline(html)

    def test_medium_signal_is_info_and_not_a_warning(self):
        signal = {
            "path": "CHANGELOG.md",
            "change": "added",
            "severity": "medium",
            "terms": ["error", "limitation"],
            "matched_lines": [
                {
                    "line": 3,
                    "text": "Fix an error and note a limitation in the baseline analysis.",
                    "terms": ["error", "limitation"],
                }
            ],
            "note": "中风险线索，需人工核对。",
        }
        html = render_report(
            valid_dataset(), monitor_info=documentation_monitor_info([signal])
        )
        self.assertIn("高风险 0 项 · 中风险 1 项", html)
        self.assertIn("<h5>中风险 <span class=\"count\">1</span></h5>", html)
        self.assertIn("CHANGELOG.md", html)
        self.assertIn("第 3 行", html)
        self.assertIn("Fix an error and note a limitation in the baseline analysis.", html)
        item_html = attention_item_html(html, "未映射文档发生变更")
        self.assertIn("attention-item severity-info category-monitoring", item_html)
        self.assertIn("CHANGELOG.md", item_html)
        self.assertIn("error", item_html)
        self.assertIn("中风险", item_html)
        self.assertIn("本次未调用模型，也未重新审计", item_html)
        self.assertIn("请人工核对原文", item_html)
        self.assertNotIn("severity-warning category-monitoring", item_html)
        self.assert_offline(html)

    def test_high_and_medium_groups_render_high_first(self):
        high = {
            "path": "README.md",
            "change": "modified",
            "severity": "high",
            "terms": ["retracted"],
            "matched_lines": [
                {"line": 4, "text": "The baseline was retracted.", "terms": ["retracted"]}
            ],
            "note": "高风险线索。",
        }
        medium = {
            "path": "CHANGELOG.md",
            "change": "added",
            "severity": "medium",
            "terms": ["correction"],
            "matched_lines": [
                {"line": 2, "text": "A correction was issued.", "terms": ["correction"]}
            ],
            "note": "中风险线索。",
        }
        html = render_report(
            valid_dataset(), monitor_info=documentation_monitor_info([medium, high])
        )
        self.assertIn("高风险 1 项 · 中风险 1 项", html)
        docs_slice = html[
            html.index('id="documentation-signals"') : html.index('id="verification"')
        ]
        self.assertLess(docs_slice.index("<h5>高风险"), docs_slice.index("<h5>中风险"))
        self.assertIn("README.md", docs_slice)
        self.assertIn("CHANGELOG.md", docs_slice)
        high_item = attention_item_html(html, "未映射文档发生变更：README.md")
        medium_item = attention_item_html(html, "未映射文档发生变更：CHANGELOG.md")
        self.assertIn("severity-warning", high_item)
        self.assertIn("severity-info", medium_item)
        self.assert_offline(html)

    def test_old_monitor_and_empty_or_malformed_signals_render_no_block(self):
        old_html = render_report(
            valid_dataset(),
            monitor_info={"run_index": 1, "is_first_run": True},
        )
        self.assertIn("首次监测运行", old_html)
        self.assertNotIn("data-documentation-signals", old_html)
        self.assertNotIn("未映射文档 — 语义审阅未更新", old_html)
        self.assertNotIn("未映射文档发生变更", old_html)

        for signals in ([], "not-a-list", [{"path": "README.md", "note": ""}]):
            with self.subTest(signals=signals):
                html = render_report(
                    valid_dataset(),
                    monitor_info=documentation_monitor_info(signals),
                )
                self.assertNotIn("data-documentation-signals", html)
                self.assertNotIn("未映射文档 — 语义审阅未更新", html)
                self.assertNotIn("未映射文档发生变更", html)
                self.assert_offline(html)

    def test_unreadable_doc_signal_shows_note_without_snippets(self):
        signal = {
            "path": "README.md",
            "change": "modified",
            "severity": "medium",
            "terms": [],
            "matched_lines": [],
            "note": "当前文件不可读，未能检查新增行；未调用模型，未重新审计。",
        }
        html = render_report(
            valid_dataset(), monitor_info=documentation_monitor_info([signal])
        )
        docs_slice = html[
            html.index('id="documentation-signals"') : html.index('id="verification"')
        ]
        self.assertIn("README.md", docs_slice)
        self.assertIn("当前文件不可读，未能检查新增行", docs_slice)
        self.assertNotIn('<ul class="monitor-change-list doc-signal-lines">', docs_slice)
        item_html = attention_item_html(html, "未映射文档发生变更")
        self.assertIn("未能读取检查", item_html)
        self.assert_offline(html)


if __name__ == "__main__":
    unittest.main()
