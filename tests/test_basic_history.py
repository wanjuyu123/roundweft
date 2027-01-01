"""Acceptance tests for Basic research history and retraction/rollback language."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from roundweft.basic_mode import run_basic
from roundweft.round_evidence import build_round_evidence
from roundweft.round_history import build_round_history


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            *args,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return result.stdout.strip()


def _write(repo: Path, relative: str, text: str) -> None:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)


def build_retraction_project(root: Path) -> Path:
    repo = root / "retraction-project"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q")
    _write(repo, "README.md", "# Synthetic employment record\n\nNo human subjects.\n")
    ols = (
        'use "data/employment.dta", clear\n'
        "reg y treatment x1 x2, robust\n"
    )
    iv = (
        'use "data/employment.dta", clear\n'
        "ivregress 2sls y x1 x2 (treatment = z), robust\n"
    )
    base_coef = (
        "term,coefficient,std_error\n"
        "treatment,0.15,0.04\n"
        "x1,0.02,0.01\n"
        "x2,0.01,0.01\n"
    )
    notes = "# Research log\n\n我们认为该政策提高了就业率。\n"

    _write(repo, "analysis/main.do", ols)
    _write(repo, "results/coefficients.csv", base_coef)
    _write(repo, "notes/research-log.md", notes)
    _commit(repo, "round 01: OLS baseline")

    commented = (
        "* 备选命令：ivregress 2sls y x1 x2 (treatment = z), robust\n"
        + ols
    )
    notes += "\n我们考虑过工具变量法，但本轮仍使用 OLS；代码中只是注释。\n"
    _write(repo, "analysis/main.do", commented)
    _write(repo, "notes/research-log.md", notes)
    _commit(repo, "round 02: IV command in comment only")

    notes += "\n本轮正式将 OLS 替换为工具变量法（IV/2SLS）。\n"
    _write(repo, "analysis/main.do", iv)
    _write(repo, "notes/research-log.md", notes)
    _commit(repo, "round 03: switch to IV")

    notes += "\n使用工具变量后，核心系数变为 -0.23（标准误 0.06）。\n"
    shuffled = (
        "term,coefficient,std_error\n"
        "x2,0.01,0.01\n"
        "treatment,-0.23,0.06\n"
        "x1,0.01,0.01\n"
    )
    _write(repo, "results/coefficients.csv", shuffled)
    _write(repo, "notes/research-log.md", notes)
    _commit(repo, "round 04: IV estimate and row shuffle")

    notes += "\n我们撤回此前关于政策提高就业率的结论。现有证据不足以支持正向作用。\n"
    _write(repo, "notes/research-log.md", notes)
    _commit(repo, "round 05: retract prior conclusion")

    _write(repo, "analysis/main.do", ols)
    _write(repo, "results/coefficients.csv", base_coef)
    notes += "\n我们恢复了原来的 OLS 分析和估计结果，以便与第 01 轮基线对照。\n"
    _write(repo, "notes/research-log.md", notes)
    _commit(repo, "round 06: restore baseline OLS and estimates")
    return repo


class BasicHistoryIntegrationTests(unittest.TestCase):
    def test_basic_report_contains_research_history_retraction_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory(prefix="roundweft-basic-history-") as tmp:
            root = Path(tmp)
            repo = build_retraction_project(root)
            result = run_basic(repo, state_dir=root / "state", now="2027-01-01T00:00:00Z")
            self.assertEqual(result["exit_code"], 0)
            self.assertEqual(result["status"], "observed")
            history = result["round_history"]
            self.assertTrue(history["available"])
            self.assertEqual(history["round_count"], 6)
            rounds = {item["id"]: item for item in history["rounds"]}
            self.assertEqual(rounds["01"]["event_type"], "baseline")
            # A commented-out IV command is not a method change.
            self.assertNotEqual(rounds["02"]["event_type"], "method_change")
            self.assertEqual(rounds["03"]["event_type"], "method_change")
            self.assertEqual(rounds["04"]["event_type"], "result_change")
            self.assertTrue(
                any(
                    item["field"] == "coefficient"
                    and item["before"] == 0.15
                    and item["after"] == -0.23
                    for item in rounds["04"]["table_changes"]
                )
            )
            self.assertEqual(rounds["05"]["event_type"], "conclusion_change")
            self.assertTrue(rounds["05"]["conclusion_changed"])
            self.assertIn("撤回", " ".join(rounds["05"]["narrative"]))
            self.assertTrue(rounds["06"]["rollback_candidate"])
            self.assertEqual(rounds["06"]["event_type"], "mixed")
            # Baseline rollback semantics stay unchanged, while rollback_targets
            # generalises to every earlier round with a method or value match.
            self.assertEqual(
                rounds["06"]["rollback_basis"],
                ["methods_match_first_round", "results_match_first_round:3"],
            )
            targets = rounds["06"]["rollback_targets"]
            self.assertEqual([item["round_id"] for item in targets], ["01", "02", "03"])
            baseline = targets[0]
            self.assertTrue(baseline["is_baseline"])
            self.assertTrue(baseline["methods_match"])
            self.assertTrue(baseline["methods_return"])
            self.assertEqual(baseline["matched_value_count"], 3)
            self.assertEqual(
                baseline["basis"],
                ["methods_return_to_round", "results_match_round:3"],
            )
            self.assertEqual(len(baseline["matched_values"]), 3)
            coefficient_match = next(
                item
                for item in baseline["matched_values"]
                if item["row_key"] == "term=treatment"
                and item["field"] == "coefficient"
            )
            self.assertEqual(coefficient_match["value"], 0.15)
            self.assertEqual(coefficient_match["previous_value"], -0.23)
            self.assertEqual(coefficient_match["previous_round_id"], "05")
            self.assertEqual(coefficient_match["target_locator"], "row=2")
            self.assertEqual(coefficient_match["current_locator"], "row=2")
            later_method_target = targets[1]
            self.assertFalse(later_method_target["is_baseline"])
            self.assertTrue(later_method_target["methods_match"])
            self.assertIn("methods_return_to_round", later_method_target["basis"])
            self.assertEqual(later_method_target["matched_value_count"], 3)
            value_only_target = targets[2]
            self.assertFalse(value_only_target["methods_match"])
            self.assertFalse(value_only_target["methods_return"])
            self.assertEqual(value_only_target["basis"], ["results_match_round:3"])
            self.assertEqual(value_only_target["matched_value_count"], 3)
            # Returning to the same numeric values as round 01 is a rollback
            # candidate, not a repeated attempt.
            self.assertEqual(rounds["06"]["repeated_attempts"], [])
            self.assertEqual(rounds["06"]["result_state"]["available"], True)
            self.assertEqual(rounds["06"]["result_state"]["value_count"], 6)
            # Chained result updates: rounds 04 and 06 each changed the same
            # coefficient (plus SE and x1 coefficient).
            superseded = history["superseded_results"]
            self.assertEqual(len(superseded), 6)
            chain = [
                item
                for item in superseded
                if item["row_key"] == "term=treatment"
                and item["field"] == "coefficient"
            ]
            self.assertEqual([item["round_id"] for item in chain], ["04", "06"])
            first_step, second_step = chain
            self.assertEqual(first_step["previous_value"], 0.15)
            self.assertEqual(first_step["current_value"], -0.23)
            self.assertIsNone(first_step["previous_change_round_id"])
            self.assertTrue(first_step["previous_value_superseded"])
            self.assertTrue(first_step["superseded"])
            self.assertEqual(first_step["superseded_by_round_id"], "06")
            self.assertEqual(first_step["superseded_by_value"], 0.15)
            self.assertEqual(second_step["previous_value"], -0.23)
            self.assertEqual(second_step["current_value"], 0.15)
            self.assertEqual(second_step["previous_change_round_id"], "04")
            self.assertFalse(second_step["superseded"])
            self.assertIsNone(second_step["superseded_by_round_id"])
            self.assertEqual(second_step["change_index"], 2)
            self.assertEqual(second_step["change_count"], 2)
            self.assertEqual(second_step["latest_round_id"], "06")
            self.assertEqual(second_step["latest_value"], 0.15)
            self.assertTrue(
                all(
                    item["round_id"] == "04"
                    for item in rounds["04"]["superseded_results"]
                )
            )
            self.assertTrue(
                all(
                    item["round_id"] == "06"
                    for item in rounds["06"]["superseded_results"]
                )
            )
            # The retraction notes never state a research question/hypothesis.
            self.assertEqual(history["question_persistence"], [])
            self.assertIsNone(rounds["06"]["question_persistence"])
            self.assertFalse(rounds["06"]["question_state"]["detected"])

            html = Path(result["report"]).read_text(encoding="utf-8")
            self.assertIn('id="research-history"', html)
            self.assertIn("研究历程 / Research history", html)
            self.assertIn("0.15", html)
            self.assertIn("-0.23", html)
            self.assertIn("IV/2SLS", html)
            self.assertIn("撤回", html)
            self.assertIn("回退候选", html)
            self.assertIn("更早轮次对照", html)
            self.assertIn("回退候选（任意更早轮次）", html)
            self.assertIn("重复尝试候选", html)
            self.assertIn("结果替代链", html)
            self.assertIn("研究问题/假设持续", html)
            self.assertIn("已替代", html)
            card_six = html.split('id="rh-card-06"', 1)[1].split("</article>", 1)[0]
            self.assertIn("回退候选", card_six)
            self.assertIn("替代", card_six)
            self.assertIn('href="#round-02"', card_six)
            self.assertIn('href="#round-03"', card_six)
            self.assertNotIn("不构成结论变化", html)
            run_record = json.loads(
                (Path(result["run_dir"]) / "run.json").read_text(encoding="utf-8")
            )
            self.assertTrue(run_record["history_available"])
            self.assertEqual(run_record["artifacts"]["round_history"], "round-history.json")
            self.assertTrue((Path(result["run_dir"]) / "round-history.json").is_file())


class NegativeClaimSemanticsTests(unittest.TestCase):
    def test_candidate_and_limitation_notes_do_not_claim_no_change(self) -> None:
        with tempfile.TemporaryDirectory(prefix="roundweft-negative-claims-") as tmp:
            root = Path(tmp)
            repo = root / "notes-project"
            repo.mkdir()
            _git(repo, "init", "-q")
            _write(repo, "README.md", "# Notes\n")
            _write(repo, "notes.md", "# Notes\n\nInitial background.\n")
            _commit(repo, "round 01")
            _write(
                repo,
                "notes.md",
                "# Notes\n\nInitial background.\n\n关于结论的证据仍需进一步核对。\n",
            )
            _commit(repo, "round 02 candidate")
            _write(
                repo,
                "notes.md",
                "# Notes\n\nInitial background.\n\n关于结论的证据仍需进一步核对。\n\n"
                "## Limitations\n\nOnly one period is available.\n",
            )
            _commit(repo, "round 03 limitation")
            inference = {
                "method": "git-history",
                "confidence": "medium",
                "rounds": [
                    {
                        "id": f"{index + 1:02d}",
                        "title": _git(repo, "log", "-1", "--format=%s", f"HEAD~{2 - index}"),
                        "paths": ["notes.md"],
                        "note": "test round",
                        "source": {
                            "kind": "git",
                            "ref": _git(repo, "rev-parse", f"HEAD~{2 - index}"),
                        },
                    }
                    for index in range(3)
                ],
            }
            evidence_root = root / "views"
            metadata = build_round_evidence(
                repo,
                inference["rounds"],
                ["notes.md"],
                evidence_root,
                project_id="p",
                envelope_id="env",
                envelope_version=1,
                snapshot_fingerprint="fp",
            )
            history = build_round_history(
                audit=None,
                round_evidence=metadata,
                max_recent=4,
            )
            rounds = {item["id"]: item for item in history["rounds"]}
            self.assertEqual(rounds["02"]["event_type"], "conclusion_change_candidate")
            self.assertFalse(rounds["02"]["conclusion_changed"])
            self.assertTrue(rounds["02"]["conclusion_candidate"])
            self.assertIn("候选", rounds["02"]["headline"])
            self.assertIn(
                "未能可靠确定结论变化类型",
                " ".join(rounds["02"]["narrative"]),
            )
            self.assertEqual(rounds["03"]["event_type"], "documentation_change")
            self.assertIn("未识别不等于未发生", rounds["03"]["uncertainty_summary"])
            self.assertNotIn("不构成结论变化", " ".join(rounds["03"]["narrative"]))
            from roundweft.round_history import render_round_history_html

            html = render_round_history_html(history)
            self.assertNotIn("不构成结论变化", html)
            self.assertIn("结论变化候选", html)


if __name__ == "__main__":
    unittest.main()
