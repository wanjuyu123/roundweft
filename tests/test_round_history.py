"""Tests for the deterministic research-history brief.

The fixture is a four-round Git project:

01  baseline OLS estimate (0.15) and a baseline research log;
02  the OLS command is replaced by an IV/2SLS command and a notes paragraph
    about reverse causality is added (the result tables stay byte-identical);
03  only the coefficient table changes (0.15 -> -0.23, SE 0.04 -> 0.06);
04  only the conclusion paragraph of the paper is rewritten.

All extraction is deterministic and pattern-based; these tests pin both the
useful findings and the limits (no invented execution, no fabricated numeric
change when historical views are unavailable).
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from roundweft.discovery import infer_rounds
from roundweft.locators import verify_reference
from roundweft.observations import build_observations
from roundweft.round_evidence import build_round_evidence
from roundweft.round_history import (
    _scan_code_specifications,
    _specification_changes,
    build_round_history,
    render_round_history_html,
)

HAS_GIT = shutil.which("git") is not None

ROUND_ONE_DO = (
    "* Baseline specification for the take-up study\n"
    'use "data/analysis.dta", clear\n'
    "reg y treatment x1 x2, robust\n"
    "estimates store baseline\n"
)

ROUND_TWO_DO = (
    "* Identification strategy: lottery instrument for take-up\n"
    'use "data/analysis.dta", clear\n'
    "ivregress 2sls y x1 x2 (treatment = z), robust\n"
    "estimates store iv_main\n"
)

COEFFICIENTS_ONE = (
    "term,coefficient,std_error\n"
    "treatment,0.15,0.04\n"
    "x1,0.02,0.01\n"
    "x2,0.01,0.01\n"
)

COEFFICIENTS_TWO = (
    "term,coefficient,std_error\n"
    "treatment,-0.23,0.06\n"
    "x1,0.01,0.01\n"
    "x2,0.01,0.01\n"
)

SUMMARY_CSV = "statistic,value\nn_obs,12480\nr2,0.31\n"

LOG_ONE = (
    "# Research log\n"
    "\n"
    "This project asks whether the job-training program raises employment among "
    "applicants. The baseline sample covers 12,480 workers.\n"
    "\n"
    "The first pass fits a linear model with two covariates and reports robust "
    "standard errors. Take-up may be related to unobserved motivation, which we "
    "plan to examine before drawing causal conclusions.\n"
)

REVERSE_CAUSALITY_NOTE = (
    "A remaining concern is reverse causality and endogeneity: employment may "
    "select workers into the program, so we now use the lottery draw z as an "
    "instrument for treatment.\n"
    "The exclusion restriction is an assumption; no first stage table is saved "
    "yet.\n"
)

LOG_TWO = LOG_ONE + "\n" + REVERSE_CAUSALITY_NOTE

PAPER_ONE = (
    "# Training take-up and employment\n"
    "\n"
    "## Abstract\n"
    "\n"
    "We study whether participation in a job-training program changes employment. "
    "The analysis uses administrative records for 12,480 applicants.\n"
    "\n"
    "## Methods\n"
    "\n"
    "The baseline specification is a linear regression of employment on program "
    "participation and two covariates. Standard errors are robust to "
    "heteroskedasticity.\n"
    "\n"
    "## Conclusion\n"
    "\n"
    "The baseline estimates suggest a modest positive association between program "
    "participation and employment.\n"
)

PAPER_TWO = PAPER_ONE.replace(
    "The baseline estimates suggest a modest positive association between program "
    "participation and employment.\n",
    "After accounting for reverse causality with the lottery instrument, the "
    "estimates indicate that program participation lowers employment by 0.23 in "
    "the baseline sample. This conclusion is provisional because the exclusion "
    "restriction cannot be tested directly.\n",
)

ROUNDS = (
    {
        "id": "01",
        "message": "Round 01: baseline OLS estimates",
        "files": {
            "analysis/analysis.do": ROUND_ONE_DO,
            "results/coefficients.csv": COEFFICIENTS_ONE,
            "results/summary.csv": SUMMARY_CSV,
            "notes/research-log.md": LOG_ONE,
            "paper/draft.md": PAPER_ONE,
        },
    },
    {
        "id": "02",
        "message": "Round 02: IV design after endogeneity concerns",
        "files": {
            "analysis/analysis.do": ROUND_TWO_DO,
            "results/coefficients.csv": COEFFICIENTS_ONE,
            "results/summary.csv": SUMMARY_CSV,
            "notes/research-log.md": LOG_TWO,
            "paper/draft.md": PAPER_ONE,
        },
    },
    {
        "id": "03",
        "message": "Round 03: revised IV estimates",
        "files": {
            "analysis/analysis.do": ROUND_TWO_DO,
            "results/coefficients.csv": COEFFICIENTS_TWO,
            "results/summary.csv": SUMMARY_CSV,
            "notes/research-log.md": LOG_TWO,
            "paper/draft.md": PAPER_ONE,
        },
    },
    {
        "id": "04",
        "message": "Round 04: revise conclusion for IV estimates",
        "files": {
            "analysis/analysis.do": ROUND_TWO_DO,
            "results/coefficients.csv": COEFFICIENTS_TWO,
            "results/summary.csv": SUMMARY_CSV,
            "notes/research-log.md": LOG_TWO,
            "paper/draft.md": PAPER_TWO,
        },
    },
)

PROJECT_TITLE = "Training take-up and employment"
ROUND_IDS = ["01", "02", "03", "04"]


def git(repo: Path, *args: str, env_extra: dict[str, str] | None = None) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if env_extra:
        env.update(env_extra)
    result = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Roundweft Tests",
            "-c",
            "user.email=tests@example.invalid",
            "-c",
            "core.autocrlf=false",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def write_files(project: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        target = project / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))


def build_project(root: Path) -> Path:
    project = root / "history-brief-project"
    project.mkdir(parents=True)
    git(project, "init", "-q")
    git(project, "config", "core.autocrlf", "false")
    git(project, "config", "core.eol", "lf")
    for index, spec in enumerate(ROUNDS, start=1):
        write_files(project, spec["files"])
        git(project, "add", "-A")
        date = f"2026-01-0{index}T09:00:00+00:00"
        git(
            project,
            "commit",
            "-qm",
            spec["message"],
            env_extra={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
        )
    return project


def state(evidence: str, scope: str, disposition: str, maturity: str) -> dict[str, str]:
    return {
        "evidence": evidence,
        "scope": scope,
        "disposition": disposition,
        "maturity": maturity,
    }


INITIAL_STATE = state("untested", "Not yet stated.", "proposed", "unassessed")
ROUND_ONE_STATE = state(
    "suggestive",
    "Baseline OLS association between program participation and employment.",
    "active",
    "provisional",
)
ROUND_TWO_STATE = state(
    "insufficient",
    "Association only; causal interpretation awaits an IV design.",
    "active",
    "provisional",
)
ROUND_THREE_STATE = state(
    "suggestive",
    "IV estimate of -0.23 for program participation.",
    "active",
    "provisional",
)
ROUND_FOUR_STATE = state(
    "mixed",
    "IV estimate of -0.23 is provisional; conclusion reworded.",
    "narrowed",
    "provisional",
)


def build_audit() -> dict:
    """A minimal audit record with realistic claim changes, not schema-complete."""
    return {
        "project": {"id": "proj-history-brief", "title": PROJECT_TITLE},
        "envelope": {"id": "env-history-brief", "version": 1, "round_ids": ROUND_IDS},
        "claims": [
            {
                "id": "C-1",
                "thread_id": "T-1",
                "statement": (
                    "Program participation is positively associated with employment."
                ),
            },
            {
                "id": "C-2",
                "thread_id": "T-1",
                "statement": (
                    "Instrumental-variables estimates show a negative effect of "
                    "program participation on employment."
                ),
            },
        ],
        "threads": [{"id": "T-1", "title": "Effect of training on employment"}],
        "rounds": [
            {
                "id": "01",
                "title": "Baseline OLS estimate is 0.15",
                "summary": "Audit model summary: baseline relationship looks positive.",
                "claim_changes": [
                    {
                        "claim_id": "C-1",
                        "change": "introduced",
                        "before": dict(INITIAL_STATE),
                        "after": dict(ROUND_ONE_STATE),
                        "note": "Audit introduces the baseline association claim.",
                    }
                ],
            },
            {
                "id": "02",
                "title": "IV design adopted to address endogeneity",
                "summary": "Audit model summary: endogeneity concerns motivate IV.",
                "claim_changes": [
                    {
                        "claim_id": "C-1",
                        "change": "narrowed",
                        "before": dict(ROUND_ONE_STATE),
                        "after": dict(ROUND_TWO_STATE),
                        "note": (
                            "Audit limits the claim to an association while the "
                            "identification strategy is under revision."
                        ),
                    }
                ],
            },
            {
                "id": "03",
                "title": "Revised estimate is -0.23",
                "summary": "Audit model summary: the estimate changed sign.",
                "claim_changes": [
                    {
                        "claim_id": "C-1",
                        "change": "weakened",
                        "before": dict(ROUND_TWO_STATE),
                        "after": dict(ROUND_THREE_STATE),
                        "note": "Audit records that the positive association is weakened.",
                    },
                    {
                        "claim_id": "C-2",
                        "change": "introduced",
                        "before": dict(INITIAL_STATE),
                        "after": dict(ROUND_THREE_STATE),
                        "note": "Audit introduces the negative IV effect claim.",
                    },
                ],
            },
            {
                "id": "04",
                "title": "Conclusion revised <script>alert('history')</script>",
                "summary": "Audit model summary: <img src=x onerror=alert(1)>.",
                "claim_changes": [
                    {
                        "claim_id": "C-2",
                        "change": "narrowed",
                        "before": dict(ROUND_THREE_STATE),
                        "after": dict(ROUND_FOUR_STATE),
                        "note": (
                            "Audit reworded the conclusion to call the IV estimate "
                            "provisional; <img src=x onerror=alert(1)>."
                        ),
                    }
                ],
            },
        ],
    }


class RoundHistoryFixture:
    """Build the Git project, observations, per-round views and audit once."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.project = build_project(root)
        self.audit = build_audit()
        self.inference = infer_rounds(self.project)
        self.observations = build_observations(
            self.project,
            self.inference,
            title=PROJECT_TITLE,
            generated_at="2026-01-10T00:00:00Z",
        )
        selected = sorted(
            {
                relative
                for spec in ROUNDS
                for relative in spec["files"]
            }
        )
        self.selected = selected
        self.evidence_root = root / "round-evidence"
        self.round_evidence = build_round_evidence(
            self.project,
            self.inference["rounds"],
            selected,
            self.evidence_root,
            project_id=self.audit["project"]["id"],
            envelope_id=self.audit["envelope"]["id"],
            envelope_version=self.audit["envelope"]["version"],
            snapshot_fingerprint="test-snapshot-fingerprint",
        )
        self.view_roots = {
            rid: Path(entry["files_root"])
            for rid, entry in self.round_evidence["rounds"].items()
            if entry.get("available")
        }

    def build(self, **overrides) -> dict:
        arguments = {
            "audit": self.audit,
            "round_evidence": self.round_evidence,
            "observations": self.observations,
            "verification": None,
            "max_recent": 4,
        }
        arguments.update(overrides)
        return build_round_history(**arguments)


def round_by_id(history: dict, round_id: str) -> dict:
    return next(item for item in history["rounds"] if item["id"] == round_id)


@unittest.skipUnless(HAS_GIT, "git is not available")
class RoundHistoryTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-history-brief-")
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.fixture = RoundHistoryFixture(Path(cls._tmp.name))
        cls.history = cls.fixture.build()

    # -- structure ---------------------------------------------------------

    def test_schema_and_timeline(self) -> None:
        history = self.history
        self.assertEqual(history["history_version"], "0.1")
        self.assertTrue(history["available"])
        self.assertEqual(history["project_title"], PROJECT_TITLE)
        self.assertEqual(history["round_count"], 4)
        self.assertEqual(history["recent_round_ids"], ROUND_IDS)
        self.assertEqual(len(history["rounds"]), 4)
        self.assertEqual(len(history["timeline"]), 4)
        self.assertEqual([item["id"] for item in history["timeline"]], ROUND_IDS)
        for item in history["timeline"]:
            self.assertEqual(
                set(item),
                {
                    "id",
                    "date",
                    "title",
                    "event_type",
                    "event_label_zh",
                    "event_label_en",
                    "headline",
                },
            )
            self.assertTrue(item["headline"])
            self.assertTrue(item["event_label_en"])
        # JSON-safe: no tuples, sets, Paths or non-finite numbers.
        json.dumps(history, ensure_ascii=False, allow_nan=False)
        for item in history["rounds"]:
            self.assertGreaterEqual(len(item["narrative"]), 2)
            self.assertLessEqual(len(item["narrative"]), 4)
            for sentence in item["narrative"]:
                self.assertIsInstance(sentence, str)
                self.assertTrue(sentence.strip())

    def test_round_one_is_baseline_with_initial_results(self) -> None:
        round_one = round_by_id(self.history, "01")
        self.assertEqual(round_one["event_type"], "baseline")
        self.assertEqual(round_one["event_label_en"], "Baseline")
        self.assertEqual(round_one["methods_after"], ["OLS"])
        self.assertEqual(round_one["methods_before"], [])
        self.assertEqual(round_one["method_changes"], [])
        self.assertEqual(round_one["table_changes"], [])
        initial = self.history["initial_results"]
        self.assertTrue(initial)
        self.assertTrue(all(item["round_id"] == "01" for item in initial))
        values = {(item["path"], item["row_key"], item["field"]): item["value"] for item in initial}
        self.assertEqual(
            values[("results/coefficients.csv", "term=treatment", "coefficient")], 0.15
        )
        self.assertEqual(
            values[("results/summary.csv", "statistic=n_obs", "value")], 12480.0
        )
        for item in initial:
            self.assertEqual(item["locator"].split("=")[0], "row")
            self.assertIn(item["path"], self.fixture.selected)

    # -- round 02: method change ------------------------------------------

    def test_round_two_detects_method_change_and_notes(self) -> None:
        round_two = round_by_id(self.history, "02")
        self.assertEqual(round_two["event_type"], "method_change")
        self.assertEqual(round_two["event_label_zh"], "方法调整")
        self.assertEqual(round_two["event_label_en"], "Method change")
        self.assertEqual(round_two["methods_before"], ["OLS"])
        self.assertEqual(round_two["methods_after"], ["IV/2SLS"])
        self.assertEqual(len(round_two["method_changes"]), 1)
        change = round_two["method_changes"][0]
        self.assertEqual(change["before"], "OLS")
        self.assertEqual(change["after"], "IV/2SLS")
        self.assertIn("reg y treatment", change["command_before"])
        self.assertIn("ivregress 2sls", change["command_after"])
        self.assertEqual(change["path"], "analysis/analysis.do")
        self.assertEqual(round_two["table_changes"], [])
        self.assertFalse(round_two["code_changed"] is False)
        self.assertTrue(round_two["code_changed"])
        self.assertTrue(round_two["documentation_changed"])
        self.assertTrue(round_two["notes_changed"])
        excerpts = " ".join(item["excerpt"] for item in round_two["notes_changed"])
        self.assertIn("reverse causality", excerpts)
        self.assertIn("endogeneity", excerpts)
        self.assertTrue(all(len(item["excerpt"]) <= 200 for item in round_two["notes_changed"]))
        self.assertFalse(round_two["execution_evidence"]["found"])
        self.assertEqual(round_two["execution_evidence"]["paths"], [])
        self.assertTrue(
            any("executed" in item and "result" in item for item in round_two["uncertainties"])
        )
        self.assertIn("尚无执行记录", round_two["uncertainty_summary"])
        self.assertEqual(round_two["uncertainty_details"], [])
        self.assertNotIn("0.15", " ".join(round_two["narrative"]))
        self.assertNotIn("-0.23", " ".join(round_two["narrative"]))
        # Evidence references resolve inside this round's view.
        for reference in round_two["evidence_refs"]:
            result = verify_reference(
                {"path": reference["path"], "locator": reference["locator"]},
                self.fixture.view_roots[reference["round_id"]],
            )
            self.assertIn(result["status"], {"verified", "whole_file"}, result)
        # The before/after code lines are cited in the method change object.
        self.assertEqual(change["before_round_id"], "01")
        self.assertEqual(change["after_round_id"], "02")
        self.assertEqual(
            verify_reference(
                {"path": change["before_path"], "locator": change["before_locator"]},
                self.fixture.view_roots["01"],
            )["status"],
            "verified",
        )
        self.assertEqual(
            verify_reference(
                {"path": change["after_path"], "locator": change["after_locator"]},
                self.fixture.view_roots["02"],
            )["status"],
            "verified",
        )

    # -- round 03: numeric result change ----------------------------------

    def test_round_three_detects_numeric_changes_without_method_change(self) -> None:
        round_three = round_by_id(self.history, "03")
        self.assertEqual(round_three["event_type"], "result_change")
        self.assertEqual(round_three["event_label_en"], "Result change")
        self.assertEqual(round_three["methods_before"], ["IV/2SLS"])
        self.assertEqual(round_three["methods_after"], ["IV/2SLS"])
        self.assertEqual(round_three["method_changes"], [])
        self.assertFalse(round_three["code_changed"])
        self.assertEqual(round_three["notes_changed"], [])
        changes = {
            (item["row_key"], item["field"]): item for item in round_three["table_changes"]
        }
        coefficient = changes[("term=treatment", "coefficient")]
        self.assertEqual(coefficient["before"], 0.15)
        self.assertEqual(coefficient["after"], -0.23)
        self.assertEqual(coefficient["path"], "results/coefficients.csv")
        self.assertEqual(coefficient["locator"], "row=2")
        self.assertEqual(coefficient["previous_round_id"], "02")
        self.assertEqual(coefficient["matching"], "key")
        self.assertEqual(coefficient["key_columns"], ["term"])
        self.assertEqual(changes[("term=treatment", "std_error")]["before"], 0.04)
        self.assertEqual(changes[("term=treatment", "std_error")]["after"], 0.06)
        self.assertEqual(changes[("term=x1", "coefficient")]["before"], 0.02)
        self.assertEqual(changes[("term=x1", "coefficient")]["after"], 0.01)
        # Unchanged cells are not reported (x1 std_error is 0.01 on both sides).
        self.assertNotIn(("term=x1", "std_error"), changes)
        self.assertNotIn(("term=x2", "coefficient"), changes)
        self.assertEqual(len(round_three["table_changes"]), 3)
        for item in round_three["table_changes"]:
            result = verify_reference(
                {"path": item["path"], "locator": item["locator"]},
                self.fixture.view_roots["03"],
            )
            self.assertEqual(result["status"], "verified", result)
        self.assertFalse(round_three["execution_evidence"]["found"])
        self.assertTrue(round_three["uncertainties"])
        self.assertIn("0.15", " ".join(round_three["narrative"]))
        self.assertIn("-0.23", " ".join(round_three["narrative"]))

    def test_key_result_changes_and_initial_results(self) -> None:
        key_changes = self.history["key_result_changes"]
        self.assertTrue(key_changes)
        self.assertLessEqual(len(key_changes), 12)
        treatment = next(
            item
            for item in key_changes
            if item["field"] == "coefficient" and item["row_key"] == "term=treatment"
        )
        self.assertEqual(treatment["round_id"], "03")
        self.assertEqual(treatment["before"], 0.15)
        self.assertEqual(treatment["after"], -0.23)
        self.assertEqual(treatment["path"], "results/coefficients.csv")
        self.assertEqual(treatment["locator"], "row=2")
        self.assertEqual(treatment["previous_round_id"], "02")
        result = verify_reference(
            {"path": treatment["path"], "locator": treatment["locator"]},
            self.fixture.view_roots["03"],
        )
        self.assertEqual(result["status"], "verified", result)
        # The coefficients table is prioritised over the summary table.
        self.assertEqual(
            {item["path"] for item in key_changes}, {"results/coefficients.csv"}
        )
        initial = self.history["initial_results"]
        self.assertLessEqual(len(initial), 30)
        baseline = {
            (item["row_key"], item["field"]): item["value"] for item in initial
        }
        self.assertEqual(baseline[("term=treatment", "coefficient")], 0.15)
        self.assertEqual(baseline[("statistic=n_obs", "value")], 12480.0)

    # -- round 04: conclusion change --------------------------------------

    def test_round_four_detects_conclusion_change_only(self) -> None:
        round_four = round_by_id(self.history, "04")
        self.assertEqual(round_four["event_type"], "conclusion_change")
        self.assertEqual(round_four["event_label_en"], "Conclusion change")
        self.assertEqual(round_four["table_changes"], [])
        self.assertEqual(round_four["method_changes"], [])
        self.assertFalse(round_four["code_changed"])
        self.assertTrue(round_four["documentation_changed"])
        self.assertTrue(round_four["conclusion_changed"])
        self.assertFalse(round_four["question_changed"])
        self.assertTrue(round_four["notes_changed"])
        self.assertTrue(
            all(item["path"] == "paper/draft.md" for item in round_four["notes_changed"])
        )
        self.assertTrue(
            all(item["section"].lower() == "conclusion" for item in round_four["notes_changed"])
        )
        self.assertTrue(
            any("provisional" in item["excerpt"] for item in round_four["notes_changed"])
        )
        self.assertEqual(round_four["methods_after"], ["IV/2SLS"])
        self.assertEqual(round_four["execution_evidence"]["found"], False)
        for item in round_four["notes_changed"]:
            result = verify_reference(
                {"path": item["path"], "locator": f"line={item['line']}"},
                self.fixture.view_roots["04"],
            )
            self.assertEqual(result["status"], "verified", result)

    # -- claims and evidence summary --------------------------------------

    def test_claim_changes_and_question_conclusion_evolution(self) -> None:
        round_four = round_by_id(self.history, "04")
        self.assertEqual(len(round_four["claim_changes"]), 1)
        claim_change = round_four["claim_changes"][0]
        self.assertEqual(claim_change["claim_id"], "C-2")
        self.assertEqual(claim_change["change"], "narrowed")
        self.assertIn("Instrumental-variables", claim_change["statement"])
        self.assertEqual(claim_change["before"]["evidence"], "suggestive")
        self.assertEqual(claim_change["after"]["evidence"], "mixed")
        evolution = self.history["question_and_conclusion_changes"]
        self.assertEqual(len(evolution), 5)
        self.assertEqual(evolution[-1]["round_id"], "04")
        self.assertEqual(evolution[-1]["claim_id"], "C-2")
        self.assertTrue(evolution[-1]["statement"])
        self.assertTrue(all(item["note"] for item in evolution))

    def test_evidence_summary_reflects_round_evidence_scopes(self) -> None:
        summary = self.history["evidence_summary"]
        self.assertEqual(summary["historical_round_ids"], ROUND_IDS)
        self.assertEqual(summary["unavailable_round_ids"], [])
        self.assertEqual(summary["current_fallback_round_ids"], [])
        self.assertEqual(summary["verified_assertions"], 0)
        self.assertEqual(summary["failed_assertions"], 0)
        self.assertEqual(summary["unsupported_assertions"], 0)
        for rid in ROUND_IDS:
            self.assertEqual(summary["rounds"][rid]["scope"], "historical_round")
            self.assertEqual(
                round_by_id(self.history, rid)["evidence"]["scope"], "historical_round"
            )
            self.assertEqual(round_by_id(self.history, rid)["evidence"]["verified"], 0)
        self.assertIn("deterministic", " ".join(self.history["limitations"]).lower())
        self.assertIn(
            "history views unavailable",
            " ".join(
                build_round_history(audit=self.fixture.audit)["limitations"]
            ).lower(),
        )

    # -- HTML -------------------------------------------------------------

    def test_html_contains_story_links_and_escapes_untrusted_text(self) -> None:
        html = render_round_history_html(self.history)
        self.assertIn('id="research-history"', html)
        self.assertIn('class="rh-section"', html)
        self.assertIn('lang="zh-CN"', html)
        self.assertIn("<style>", html)
        self.assertIn(".rh-", html)
        self.assertIn("研究历程 / Research history", html)
        self.assertIn("最近 4 轮", html)
        self.assertIn("研究迭代时间线", html)
        self.assertIn("关键结果变化", html)
        self.assertIn("研究问题与结论演化", html)
        self.assertIn("证据一致性", html)
        self.assertIn("阅读边界", html)
        self.assertIn("0.15", html)
        self.assertIn("-0.23", html)
        self.assertIn("方法调整", html)
        self.assertIn("Method change", html)
        self.assertIn("OLS", html)
        self.assertIn("IV/2SLS", html)
        self.assertIn("reverse causality", html)
        self.assertIn("尚无法确认", html)
        self.assertIn('href="#round-03"', html)
        self.assertIn('href="#claims"', html)
        self.assertIn('href="#verification"', html)
        self.assertIn("已核验", html)
        self.assertIn("无法核验", html)
        # Cards lead with the deterministic headline; the audit title is hidden
        # behind a closed details block, and only one concise uncertainty line
        # is visible (the long generic caveats live in 阅读边界).
        card_two = html.split('id="rh-card-02"', 1)[1].split("</article>", 1)[0]
        self.assertIn(
            '<h3 class="rh-card-title">第 02 轮：方法 OLS → IV/2SLS</h3>', card_two
        )
        visible_card_two = re.sub(r"<details.*?</details>", "", card_two, flags=re.S)
        self.assertIn('class="rh-uncertainty-line"', visible_card_two)
        self.assertIn("尚无法确认", visible_card_two)
        self.assertIn("尚无执行记录", visible_card_two)
        self.assertNotIn("the code was executed", visible_card_two)
        self.assertNotIn("IV design adopted to address endogeneity", visible_card_two)
        self.assertNotIn("审计标题（模型解读）", card_two)
        self.assertIn('class="rh-card-details"', card_two)
        self.assertIn("审计标题", card_two)
        self.assertIn('class="rh-narrative"', visible_card_two)
        # Raw audit summaries and hostile markup are never emitted unescaped.
        self.assertNotIn("<script>alert('history')</script>", html)
        self.assertNotIn("<img src=x onerror=alert(1)>", html)
        self.assertNotIn("Audit model summary: baseline relationship", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("&lt;img", html)
        # Baseline initial values and conclusion change appear.
        self.assertIn("基线初始结果", html)
        self.assertIn("结论调整", html)
        self.assertIn("C-2", html)
        # A recent limit is honoured and the timeline still covers every round.
        partial = render_round_history_html(self.history, recent_limit=2)
        self.assertIn("最近 2 轮", partial)
        self.assertIn("第 04 轮", partial)
        self.assertIn('href="#round-01"', partial)
        self.assertNotIn("rh-card-01", partial)
        self.assertIn("rh-card-03", partial)
        self.assertIn("rh-card-04", partial)

    def test_html_empty_state(self) -> None:
        empty = build_round_history(audit={"rounds": []})
        self.assertFalse(empty["available"])
        html = render_round_history_html(empty)
        self.assertIn('id="research-history"', html)
        self.assertIn("没有可用的轮次历史", html)
        self.assertNotIn('id="rh-card-', html)
        self.assertEqual(empty["timeline"], [])
        self.assertEqual(empty["key_result_changes"], [])
        no_audit = build_round_history(audit=None)
        self.assertFalse(no_audit["available"])
        self.assertIn("没有可用的轮次历史", render_round_history_html(no_audit))

    # -- audit-only fallback ----------------------------------------------

    def test_audit_only_fallback_does_not_fabricate_changes(self) -> None:
        history = build_round_history(audit=self.fixture.audit)
        self.assertTrue(history["available"])
        self.assertFalse(history["views_available"])
        self.assertEqual([item["id"] for item in history["rounds"]], ROUND_IDS)
        self.assertEqual([item["id"] for item in history["timeline"]], ROUND_IDS)
        self.assertEqual(round_by_id(history, "01")["event_type"], "baseline")
        for rid in ("02", "03", "04"):
            self.assertEqual(round_by_id(history, rid)["event_type"], "unknown")
        for item in history["rounds"]:
            self.assertEqual(item["table_changes"], [])
            self.assertEqual(item["method_changes"], [])
            self.assertEqual(item["notes_changed"], [])
            self.assertEqual(item["methods_after"], [])
            self.assertFalse(item["execution_evidence"]["found"])
            self.assertFalse(item["view_available"])
            self.assertEqual(item["evidence"]["scope"], "unavailable")
        self.assertEqual(history["initial_results"], [])
        self.assertEqual(history["key_result_changes"], [])
        summary = history["evidence_summary"]
        self.assertEqual(summary["historical_round_ids"], [])
        self.assertEqual(summary["unavailable_round_ids"], ROUND_IDS)
        self.assertEqual(summary["current_fallback_round_ids"], [])
        self.assertEqual(summary["verified_assertions"], 0)
        limitations = " ".join(history["limitations"]).lower()
        self.assertIn("history views unavailable", limitations)
        self.assertIn("round_evidence=none", limitations)
        # Audit claim changes still come from the audit; they are not invented.
        self.assertEqual(len(round_by_id(history, "03")["claim_changes"]), 2)
        html = render_round_history_html(history)
        self.assertIn("研究历程 / Research history", html)
        self.assertIn("历史视图不可用", html)
        self.assertNotIn("关键结果变化：", html)  # section heading stays static
        # No fabricated numeric change rows from baseline values.
        self.assertIn("未提取到跨轮数值变化", html)

    # -- unavailable / skipped comparisons --------------------------------

    def test_unavailable_round_is_tolerated_and_recorded(self) -> None:
        metadata = copy.deepcopy(self.fixture.round_evidence)
        metadata["rounds"]["04"]["available"] = False
        metadata["rounds"]["04"]["files_root"] = None
        metadata["rounds"]["04"]["reason"] = "simulated missing historical view"
        history = self.fixture.build(round_evidence=metadata)
        self.assertTrue(history["available"])
        self.assertEqual(history["round_count"], 4)
        round_four = round_by_id(history, "04")
        self.assertFalse(round_four["view_available"])
        self.assertEqual(round_four["event_type"], "unknown")
        self.assertEqual(round_four["table_changes"], [])
        self.assertEqual(round_four["method_changes"], [])
        self.assertEqual(round_four["notes_changed"], [])
        self.assertEqual(round_four["methods_after"], [])
        self.assertFalse(round_four["execution_evidence"]["found"])
        self.assertTrue(
            any("simulated missing historical view" in item for item in round_four["uncertainties"])
        )
        self.assertEqual(
            round_four["evidence"]["scope"], "historical_unavailable"
        )
        summary = history["evidence_summary"]
        self.assertEqual(summary["historical_round_ids"], ["01", "02", "03"])
        self.assertEqual(summary["unavailable_round_ids"], ["04"])
        self.assertEqual(summary["current_fallback_round_ids"], [])
        self.assertEqual(summary["rounds"]["04"]["scope"], "historical_unavailable")
        limitations = " ".join(history["limitations"])
        self.assertIn("simulated missing historical view", limitations)
        html = render_round_history_html(history)
        self.assertIn("无法核验", html)
        self.assertIn("历史视图不可用", html)
        json.dumps(history, ensure_ascii=False, allow_nan=False)

    def test_gap_skips_comparison_for_following_round(self) -> None:
        metadata = copy.deepcopy(self.fixture.round_evidence)
        metadata["rounds"]["02"]["available"] = False
        metadata["rounds"]["02"]["files_root"] = None
        metadata["rounds"]["02"]["reason"] = "round 02 view unavailable"
        history = self.fixture.build(round_evidence=metadata)
        round_two = round_by_id(history, "02")
        round_three = round_by_id(history, "03")
        self.assertFalse(round_two["view_available"])
        self.assertEqual(round_two["event_type"], "unknown")
        self.assertEqual(round_three["comparison"], "skipped_previous_unavailable")
        self.assertIsNone(round_three["compared_to_round_id"])
        self.assertEqual(round_three["event_type"], "unknown")
        self.assertEqual(round_three["table_changes"], [])
        self.assertEqual(round_three["method_changes"], [])
        self.assertEqual(round_three["notes_changed"], [])
        # The current view is still read, but no before/after claim is made.
        self.assertEqual(round_three["methods_after"], ["IV/2SLS"])
        self.assertTrue(
            any("previous round" in item.lower() or "上一轮" in item for item in round_three["uncertainties"])
        )
        # Round 04 compares against round 03 (both views available).
        round_four = round_by_id(history, "04")
        self.assertEqual(round_four["comparison"], "compared")
        self.assertEqual(round_four["compared_to_round_id"], "03")
        self.assertEqual(round_four["event_type"], "conclusion_change")
        self.assertEqual(history["key_result_changes"], [])
        self.assertTrue(history["initial_results"])
        summary = history["evidence_summary"]
        self.assertEqual(summary["historical_round_ids"], ["01", "03", "04"])
        self.assertEqual(summary["unavailable_round_ids"], ["02"])
        self.assertIn("round 02 view unavailable", " ".join(history["limitations"]))
        json.dumps(history, ensure_ascii=False, allow_nan=False)

    def test_works_without_observations_by_comparing_views(self) -> None:
        history = self.fixture.build(observations=None)
        self.assertEqual(
            [item["event_type"] for item in history["rounds"]],
            ["baseline", "method_change", "result_change", "conclusion_change"],
        )
        round_one = round_by_id(history, "01")
        round_two = round_by_id(history, "02")
        round_three = round_by_id(history, "03")
        self.assertEqual(round_one["file_change_source"], "view_history")
        self.assertEqual(
            round_one["files_added"],
            sorted(self.fixture.selected),
        )
        self.assertEqual(round_two["file_change_source"], "view_comparison")
        self.assertEqual(round_two["files_modified"], ["analysis/analysis.do", "notes/research-log.md"])
        self.assertTrue(round_two["code_changed"])
        self.assertEqual(round_two["code_stats"]["source"], "computed_from_views")
        self.assertGreater(round_two["code_stats"]["added"], 0)
        self.assertGreater(round_two["code_stats"]["removed"], 0)
        self.assertEqual(round_three["files_modified"], ["results/coefficients.csv"])
        self.assertEqual(round_three["event_type"], "result_change")
        self.assertEqual(
            round_three["table_changes"][0]["row_key"], "term=treatment"
        )
        self.assertEqual(len(history["key_result_changes"]), 3)
        self.assertIn(
            "observations=None", " ".join(history["limitations"])
        )

    # -- fallback scope and verification shape ----------------------------

    def test_current_snapshot_fallback_scope(self) -> None:
        metadata = copy.deepcopy(self.fixture.round_evidence)
        entry = metadata["rounds"]["01"]
        entry.update(
            {
                "available": False,
                "source_kind": "mtime",
                "reason": "round source is not a Git commit",
                "files_root": None,
            }
        )
        # Round 01 becomes a current-snapshot fallback; round 02 now has no
        # immediately preceding available view, so its comparison is skipped.
        history = self.fixture.build(round_evidence=metadata)
        summary = history["evidence_summary"]
        # Round 02's own view is still available; only round 01 is a fallback.
        self.assertEqual(summary["historical_round_ids"], ["02", "03", "04"])
        self.assertEqual(summary["current_fallback_round_ids"], ["01"])
        self.assertEqual(summary["unavailable_round_ids"], [])
        round_one = round_by_id(history, "01")
        self.assertEqual(round_one["evidence"]["scope"], "current_snapshot_fallback")
        self.assertEqual(round_one["event_type"], "baseline")
        self.assertEqual(round_one["comparison"], "view_unavailable")
        round_two = round_by_id(history, "02")
        self.assertEqual(round_two["comparison"], "skipped_previous_unavailable")
        self.assertEqual(round_two["event_type"], "unknown")
        html = render_round_history_html(history)
        self.assertIn("当前快照回退", html)

    def test_verification_shapes_are_summarized_per_round(self) -> None:
        verification = {
            "evidence": {
                "locators": [
                    {
                        "round_id": "01",
                        "status": "verified",
                        "evidence_scope": "historical_round",
                    },
                    {
                        "round_id": "02",
                        "status": "failed",
                        "evidence_scope": "historical_round",
                    },
                    {
                        "round_id": "03",
                        "status": "verified",
                        "evidence_scope": "historical_round",
                    },
                    {
                        "round_id": "04",
                        "status": "unparsed",
                        "evidence_scope": "historical_round",
                    },
                ],
                "round_scopes": {rid: "historical_round" for rid in ROUND_IDS},
            },
            "values": {
                "checks": [
                    {
                        "round_id": "01",
                        "status": "verified",
                        "assertions": [
                            {
                                "status": "verified",
                                "actual": 0.15,
                                "current_actual": 0.15,
                                "evidence_scope": "historical_round",
                            },
                            {
                                "status": "failed",
                                "actual": 0.14,
                                "current_actual": -0.23,
                                "evidence_scope": "historical_round",
                            },
                        ],
                    },
                    {
                        "round_id": "02",
                        "status": "ambiguous",
                        "assertions": [
                            {
                                "status": "ambiguous",
                                "actual": None,
                                "current_actual": None,
                                "evidence_scope": "historical_round",
                            }
                        ],
                    },
                    {
                        "round_id": "03",
                        "status": "verified",
                        "assertions": [
                            {
                                "status": "verified",
                                "actual": -0.23,
                                "current_actual": -0.23,
                                "evidence_scope": "historical_round",
                            }
                        ],
                    },
                ]
            },
            "evidence_errors": [],
            "value_errors": [],
        }
        history = self.fixture.build(verification=verification)
        summary = history["evidence_summary"]
        self.assertEqual(summary["rounds"]["01"]["verified"], 2)
        self.assertEqual(summary["rounds"]["01"]["failed"], 1)
        self.assertEqual(summary["rounds"]["01"]["unsupported"], 0)
        self.assertEqual(summary["rounds"]["02"]["verified"], 0)
        self.assertEqual(summary["rounds"]["02"]["failed"], 1)
        self.assertEqual(summary["rounds"]["02"]["unsupported"], 1)
        self.assertEqual(summary["rounds"]["02"]["ambiguous"], 1)
        self.assertEqual(summary["rounds"]["03"]["verified"], 2)
        self.assertEqual(summary["rounds"]["04"]["unsupported"], 1)
        self.assertEqual(summary["verified_assertions"], 4)
        self.assertEqual(summary["failed_assertions"], 2)
        self.assertEqual(summary["unsupported_assertions"], 2)
        self.assertEqual(summary["ambiguous_assertions"], 1)
        html = render_round_history_html(history)
        self.assertIn("已核验 2", html)
        self.assertIn("冲突", html)
        self.assertIn("无法核验", html)
        self.assertIn("ambiguous", html.lower())
        json.dumps(history, ensure_ascii=False, allow_nan=False)

    def test_unavailable_scope_moves_counts_to_unsupported(self) -> None:
        metadata = copy.deepcopy(self.fixture.round_evidence)
        metadata["rounds"]["02"]["available"] = False
        metadata["rounds"]["02"]["files_root"] = None
        metadata["rounds"]["02"]["reason"] = "round 02 view unavailable"
        verification = {
            "evidence": {
                "locators": [
                    {
                        "round_id": "02",
                        "status": "failed",
                        "evidence_scope": "historical_unavailable",
                        "current_status": "verified",
                    }
                ]
            },
            "values": {
                "checks": [
                    {
                        "round_id": "02",
                        "status": "unsupported",
                        "assertions": [
                            {
                                "status": "unsupported",
                                "actual": None,
                                "current_actual": 0.15,
                                "evidence_scope": "historical_unavailable",
                            }
                        ],
                    }
                ]
            },
        }
        history = self.fixture.build(round_evidence=metadata, verification=verification)
        evidence = history["evidence_summary"]["rounds"]["02"]
        self.assertEqual(evidence["scope"], "historical_unavailable")
        self.assertEqual(evidence["verified"], 0)
        self.assertEqual(evidence["failed"], 0)
        self.assertEqual(evidence["unsupported"], 2)
        self.assertEqual(evidence["current_only"], 0)
        self.assertIn("02", history["evidence_summary"]["unavailable_round_ids"])
        self.assertIn("当前快照", " ".join(history["limitations"]) + " " + " ".join(
            round_by_id(history, "02")["uncertainties"]
        ))


class RoundHistoryPureFunctionTests(unittest.TestCase):
    """Small checks that do not need Git."""

    def test_safe_on_malformed_inputs(self) -> None:
        history = build_round_history(audit="not-a-mapping")  # type: ignore[arg-type]
        self.assertFalse(history["available"])
        self.assertEqual(history["rounds"], [])
        html = render_round_history_html(None)  # type: ignore[arg-type]
        self.assertIn("没有可用的轮次历史", html)
        html2 = render_round_history_html({"available": True, "rounds": [{"id": "<x>"}]})
        self.assertNotIn("<x>", html2)
        self.assertIn("&lt;x&gt;", html2)

    def test_no_round_evidence_limitations_are_explicit(self) -> None:
        history = build_round_history(
            audit={
                "project": {"title": "Demo"},
                "rounds": [
                    {"id": "01", "title": "First", "summary": "s"},
                    {"id": "02", "title": "Second", "summary": "s"},
                ],
            }
        )
        self.assertTrue(history["available"])
        self.assertEqual(history["project_title"], "Demo")
        limitations = " ".join(history["limitations"]).lower()
        self.assertIn("history views unavailable", limitations)
        self.assertIn("deterministic", limitations)
        for item in history["rounds"]:
            self.assertFalse(item["view_available"])
            self.assertEqual(item["event_type"], "baseline" if item["id"] == "01" else "unknown")
            self.assertEqual(item["evidence"]["scope"], "unavailable")
            self.assertEqual(item["files_added"], [])
            self.assertEqual(item["table_changes"], [])
        self.assertEqual(history["initial_results"], [])
        self.assertEqual(history["key_result_changes"], [])
        self.assertIn("最近 2 轮", render_round_history_html(history))

    def test_spec_detection_python_r_threshold_and_seed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="roundweft-history-spec-") as tmp:
            root = Path(tmp)

            def view(name: str, files: dict[str, str]) -> dict:
                mapping = {}
                for relative, text in files.items():
                    target = root / name / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(text, encoding="utf-8")
                    mapping[relative] = {
                        "path": relative,
                        "abs": target,
                        "size": target.stat().st_size,
                        "ext": relative.rsplit(".", 1)[-1].lower(),
                    }
                return {"round_id": name, "root": root / name, "files": mapping}

            def changes_for(prev_files: dict[str, str], cur_files: dict[str, str]) -> list[dict]:
                prev_view = view("prev", prev_files)
                cur_view = view("cur", cur_files)
                prev_scan = _scan_code_specifications(prev_view, "01", [])
                cur_scan = _scan_code_specifications(cur_view, "02", [])
                return _specification_changes(prev_scan, cur_scan, "01", "02")

            python_changes = changes_for(
                {
                    "analysis/spec.py": (
                        "import statsmodels.api as sm\n"
                        'X = df[["x1", "x2"]]\n'
                        "model = sm.OLS(y, X).fit()\n"
                    )
                },
                {
                    "analysis/spec.py": (
                        "import statsmodels.api as sm\n"
                        'X = df[["x1", "x2", "x3"]]\n'
                        "model = sm.OLS(y, X).fit()\n"
                    )
                },
            )
            self.assertTrue(
                any(
                    change["kind"] == "python_features"
                    and change["family"] == "x"
                    and "x3" in change["added"]
                    for change in python_changes
                ),
                python_changes,
            )

            r_changes = changes_for(
                {"analysis/spec.R": "fit <- lm(y ~ x1 + x2, data=df)\n"},
                {"analysis/spec.R": "fit <- lm(y ~ x1 + x2 + x3, data=df)\n"},
            )
            self.assertTrue(
                any(
                    change["kind"] == "r_formula"
                    and change["family"] == "lm"
                    and "x3" in change["added"]
                    for change in r_changes
                ),
                r_changes,
            )

            threshold_changes = changes_for(
                {"analysis/run.py": "threshold = 0.50\n"},
                {"analysis/run.py": "threshold = 0.60\n"},
            )
            self.assertTrue(
                any(
                    change["kind"] == "numeric_parameter"
                    and "0.60" in change["added"]
                    and "0.50" in change["removed"]
                    for change in threshold_changes
                ),
                threshold_changes,
            )

            seed_changes = changes_for(
                {
                    "analysis/run.py": (
                        "np.random.seed(42)\n"
                        'X = df[["x1", "x2"]]\n'
                        "model = sm.OLS(y, X).fit()\n"
                    )
                },
                {
                    "analysis/run.py": (
                        "np.random.seed(7)\n"
                        'X = df[["x1", "x2"]]\n'
                        "model = sm.OLS(y, X).fit()\n"
                    )
                },
            )
            self.assertEqual(seed_changes, [])

    def test_spec_only_and_new_table_only_rounds(self) -> None:
        def build_views(root: Path, rounds: dict[str, dict[str, str]]) -> dict:
            metadata: dict = {"rounds": {}}
            for rid, files in rounds.items():
                view_root = root / f"view-{rid}"
                write_files(view_root, files)
                metadata["rounds"][rid] = {
                    "available": True,
                    "files_root": str(view_root),
                }
            return metadata

        audit = {
            "project": {"title": "Pure view fixture"},
            "rounds": [
                {"id": "01", "title": "Round 01", "summary": "s", "claim_changes": []},
                {"id": "02", "title": "Round 02", "summary": "s", "claim_changes": []},
            ],
        }
        with tempfile.TemporaryDirectory(prefix="roundweft-history-views-") as tmp:
            root = Path(tmp)
            spec_metadata = build_views(
                root / "spec",
                {
                    "01": {
                        "analysis/analysis.do": "reg y treatment x1 x2, robust\n",
                    },
                    "02": {
                        "analysis/analysis.do": "reg y treatment x1 x2 x3, robust\n",
                    },
                },
            )
            spec_history = build_round_history(
                audit=audit, round_evidence=spec_metadata, observations=None
            )
            spec_round = round_by_id(spec_history, "02")
            self.assertEqual(spec_round["event_type"], "method_change")
            self.assertTrue(spec_round["specification_changed"])
            self.assertFalse(spec_round["methods_changed"])
            self.assertEqual(spec_round["methods_before"], ["OLS"])
            self.assertEqual(spec_round["methods_after"], ["OLS"])
            self.assertEqual(spec_round["method_changes"], [])
            self.assertEqual(spec_round["table_changes"], [])
            self.assertIn("分析设定调整", spec_round["headline"])
            self.assertIn("x3", " ".join(spec_round["narrative"]))
            self.assertTrue(
                any("pattern-based" in item or "候选" in item for item in spec_round["uncertainties"])
            )
            self.assertTrue(
                any(item["kind"] == "specification" for item in spec_round["evidence_refs"])
            )
            self.assertEqual(spec_round["new_tables"], [])

            table_metadata = build_views(
                root / "table",
                {
                    "01": {
                        "results/main.csv": "term,coefficient\nx1,0.50\n",
                    },
                    "02": {
                        "results/main.csv": "term,coefficient\nx1,0.50\n",
                        "results/robustness.csv": "term,coefficient\nz2,0.21\n",
                    },
                },
            )
            table_history = build_round_history(
                audit=audit, round_evidence=table_metadata, observations=None
            )
            table_round = round_by_id(table_history, "02")
            self.assertEqual(table_round["event_type"], "result_change")
            self.assertTrue(table_round["new_tables"])
            self.assertTrue(table_round["result_changed"])
            self.assertFalse(table_round["numeric_changed"])
            self.assertFalse(table_round["code_changed"])
            self.assertFalse(table_round["specification_changed"])
            self.assertEqual(table_round["table_changes"], [])
            new_table = table_round["new_tables"][0]
            self.assertEqual(new_table["path"], "results/robustness.csv")
            self.assertEqual(new_table["initial_values"][0]["value"], 0.21)
            narrative = " ".join(table_round["narrative"])
            self.assertIn("新增结果表", narrative)
            self.assertIn("0.21", narrative)
            self.assertNotIn("结果表数值与上一轮相同", narrative)
            self.assertNotIn("结果表未发现数值变化", narrative)
            self.assertIn("新增结果表", table_round["headline"])
            self.assertEqual(table_history["new_tables"][0]["round_id"], "02")
            html = render_round_history_html(table_history)
            self.assertIn("新增结果表", html)
            self.assertIn("0.21", html)

    def test_seed_limitation_and_replication_labels(self) -> None:
        def history_from_views(label: str, rounds: dict[str, dict[str, str]]) -> dict:
            with tempfile.TemporaryDirectory(prefix=f"roundweft-history-{label}-") as tmp:
                root = Path(tmp)
                metadata: dict = {"rounds": {}}
                for rid, files in rounds.items():
                    view_root = root / f"view-{rid}"
                    write_files(view_root, files)
                    metadata["rounds"][rid] = {
                        "available": True,
                        "files_root": str(view_root),
                    }
                audit = {
                    "project": {"title": f"{label} fixture"},
                    "rounds": [
                        {
                            "id": rid,
                            "title": f"Round {rid}",
                            "summary": "s",
                            "claim_changes": [],
                        }
                        for rid in rounds
                    ],
                }
                # Build while files still exist; the returned dict is pure JSON.
                return build_round_history(
                    audit=audit, round_evidence=metadata, observations=None
                )

        # 1) A random_state-only edit is not a specification or method change.
        seed_history = history_from_views(
            "seed",
            {
                "01": {
                    "src/train.py": (
                        "from sklearn.linear_model import LinearRegression\n"
                        "model = LinearRegression(fit_intercept=True)\n"
                        'features = ["x1", "x2"]\n'
                    ),
                    "results/metrics.csv": "metric,value\nrmse,0.50\nr2,0.40\n",
                },
                "02": {
                    "src/train.py": (
                        "from sklearn.linear_model import LinearRegression\n"
                        "model = LinearRegression(fit_intercept=True, random_state=42)\n"
                        'features = ["x1", "x2"]\n'
                    ),
                    "results/metrics.csv": "metric,value\nrmse,0.50\nr2,0.40\n",
                },
            },
        )
        seed_round = round_by_id(seed_history, "02")
        self.assertEqual(seed_round["methods_before"], ["OLS"])
        self.assertEqual(seed_round["methods_after"], ["OLS"])
        self.assertFalse(seed_round["specification_changed"])
        self.assertEqual(seed_round["specification_changes"], [])
        self.assertFalse(seed_round["methods_changed"])
        self.assertEqual(seed_round["table_changes"], [])
        self.assertIn(seed_round["event_type"], {"repeat", "code_change"})
        self.assertNotEqual(seed_round["event_type"], "method_change")

        # 2) Limitations and Interpretation notes are documentation changes,
        # not conclusion changes.
        limitation_history = history_from_views(
            "limitation",
            {
                "01": {"notes/log.md": "# Log\n\nBaseline notes.\n"},
                "02": {
                    "notes/log.md": (
                        "# Log\n\nBaseline notes.\n\n"
                        "## Limitations\n\nMissing data is a limitation of the pilot.\n"
                    )
                },
            },
        )
        limitation_round = round_by_id(limitation_history, "02")
        self.assertEqual(limitation_round["event_type"], "documentation_change")
        self.assertTrue(limitation_round["limitation_changed"])
        self.assertFalse(limitation_round["conclusion_changed"])
        self.assertIn("limitation_note", limitation_round["event_basis"])
        self.assertIn("局限", limitation_round["headline"])
        self.assertIn("局限", " ".join(limitation_round["narrative"]))
        self.assertIn("局限", limitation_round["uncertainty_summary"])
        self.assertTrue(
            any(item["kind"] == "limitation" for item in limitation_round["headings_changed"])
        )

        missing_history = history_from_views(
            "missing-data",
            {
                "01": {"notes/log.md": "# Log\n\nBaseline notes.\n"},
                "02": {
                    "notes/log.md": (
                        "# Log\n\nBaseline notes.\n\n"
                        "## Missing data limitation\n\nMissing outcomes weaken the estimate.\n\n"
                        "## Remaining gaps\n\nLong-run follow-up remains open.\n"
                    )
                },
            },
        )
        missing_round = round_by_id(missing_history, "02")
        self.assertEqual(missing_round["event_type"], "documentation_change")
        self.assertTrue(missing_round["limitation_changed"])
        self.assertFalse(missing_round["conclusion_changed"])
        self.assertEqual(
            {item["kind"] for item in missing_round["headings_changed"]},
            {"limitation"},
        )

        interpretation_history = history_from_views(
            "interpretation",
            {
                "01": {
                    "notes/log.md": (
                        "# Log\n\n## Interpretation\n\nThe initial reading was descriptive.\n"
                    )
                },
                "02": {
                    "notes/log.md": (
                        "# Log\n\n## Interpretation\n\nThe revised reading focuses on effect size.\n"
                    )
                },
            },
        )
        interpretation_round = round_by_id(interpretation_history, "02")
        self.assertEqual(interpretation_round["event_type"], "documentation_change")
        self.assertTrue(interpretation_round["limitation_changed"])
        self.assertFalse(interpretation_round["conclusion_changed"])
        self.assertIn("解释说明", interpretation_round["headline"])

        # 3) A replication-count-only change is a robustness/replication setting
        # change, not a substantive result change.
        replication_history = history_from_views(
            "replication",
            {
                "01": {
                    "sim/run.py": "reps = 200\nmean = 0.5\n",
                    "results/summary.csv": (
                        "statistic,value\nreplications,200\nmean,0.50\nstd,0.10\n"
                    ),
                },
                "02": {
                    "sim/run.py": "reps = 1000\nmean = 0.5\n",
                    "results/summary.csv": (
                        "statistic,value\nreplications,1000\nmean,0.50\nstd,0.10\n"
                    ),
                },
            },
        )
        replication_round = round_by_id(replication_history, "02")
        self.assertEqual(replication_round["event_type"], "replication_change")
        self.assertEqual(
            replication_round["event_label_en"],
            "Robustness / replication setting change",
        )
        self.assertTrue(replication_round["replication_changed"])
        self.assertFalse(replication_round["result_changed"])
        self.assertFalse(replication_round["methods_changed"])
        self.assertFalse(replication_round["specification_changed"])
        self.assertEqual(len(replication_round["replication_table_changes"]), 1)
        replication_change = replication_round["replication_table_changes"][0]
        self.assertEqual(replication_change["row_key"], "statistic=replications")
        self.assertEqual(replication_change["before"], 200.0)
        self.assertEqual(replication_change["after"], 1000.0)
        self.assertTrue(replication_round["replication_code_changes"])
        self.assertEqual(replication_history["key_result_changes"], [])
        narrative = " ".join(replication_round["narrative"])
        self.assertIn("稳健性设置", narrative)
        self.assertIn("200 → 1000", narrative)
        self.assertNotIn("结果数值变化", narrative)
        self.assertIn("重复/模拟", replication_round["uncertainty_summary"])
        html = render_round_history_html(replication_history)
        self.assertIn("稳健性/重复设置调整", html)
        self.assertIn("不作结果变化", html)
        self.assertIn("statistic=replications", html)

        # A changed numeric loop count is also a replication setting, not a
        # method/specification or result change.
        loop_history = history_from_views(
            "loop-count",
            {
                "01": {
                    "sim/run.py": "for rep in range(200):\n    total += 1\n",
                    "results/summary.csv": "statistic,value\nmean,0.50\nstd,0.10\n",
                },
                "02": {
                    "sim/run.py": "for rep in range(1000):\n    total += 1\n",
                    "results/summary.csv": "statistic,value\nmean,0.50\nstd,0.10\n",
                },
            },
        )
        loop_round = round_by_id(loop_history, "02")
        self.assertEqual(loop_round["event_type"], "replication_change")
        self.assertTrue(loop_round["replication_changed"])
        self.assertFalse(loop_round["specification_changed"])
        self.assertFalse(loop_round["result_changed"])
        self.assertTrue(loop_round["replication_code_changes"])
        self.assertIn("replication_setting", [r["kind"] for r in loop_round["evidence_refs"]])


CLASSIFICATION_ROUNDS = (
    {
        "id": "01",
        "message": "Round 01: baseline linear specification",
        "files": {
            "analysis/analysis.do": (
                "* Baseline linear specification\n"
                "reg y x1 x2, robust\n"
                "estimates store main\n"
            ),
            "results/main.csv": "term,estimate,se\nx1,0.50,0.10\nx2,0.20,0.05\n",
            "results/summary.tsv": "statistic\tvalue\nn_obs\t100\nr2\t0.20\n",
            "results/raw.csv": "value,weight\n1.00,2.0\n3.00,4.0\n",
            "notes/log.md": (
                "# Project log\n"
                "\n"
                "The first pass stores a baseline regression and a small summary table.\n"
            ),
            "README.md": "# Classification fixture\n",
        },
    },
    {
        "id": "02",
        "message": "Round 02: analysis sample shrinks",
        "files": {
            "analysis/analysis.do": (
                "* Baseline linear specification\n"
                "reg y x1 x2, robust\n"
                "estimates store main\n"
            ),
            "results/main.csv": "term,estimate,se\nx1,0.50,0.10\nx2,0.20,0.05\n",
            "results/summary.tsv": "statistic\tvalue\nn_obs\t90\nr2\t0.20\n",
            "results/raw.csv": "value,weight\n1.00,2.0\n3.00,4.0\n",
            "notes/log.md": (
                "# Project log\n"
                "\n"
                "The first pass stores a baseline regression and a small summary table.\n"
            ),
            "README.md": "# Classification fixture\n",
        },
    },
    {
        "id": "03",
        "message": "Round 03: switch to IV and update raw values",
        "files": {
            "analysis/analysis.do": (
                "* Instrumental-variables specification\n"
                "ivregress 2sls y x1 x2 (x1 = z), robust\n"
                "estimates store main\n"
            ),
            "results/main.csv": "term,estimate,se\nx1,0.50,0.10\nx2,0.20,0.05\n",
            "results/summary.tsv": "statistic\tvalue\nn_obs\t90\nr2\t0.20\n",
            "results/raw.csv": "value,weight\n1.50,2.0\n3.00,4.0\n",
            "notes/log.md": (
                "# Project log\n"
                "\n"
                "The first pass stores a baseline regression and a small summary table.\n"
            ),
            "README.md": "# Classification fixture\n",
        },
    },
    {
        "id": "04",
        "message": "Round 04: state the research question explicitly",
        "files": {
            "analysis/analysis.do": (
                "* Instrumental-variables specification\n"
                "ivregress 2sls y x1 x2 (x1 = z), robust\n"
                "estimates store main\n"
            ),
            "results/main.csv": "term,estimate,se\nx1,0.50,0.10\nx2,0.20,0.05\n",
            "results/summary.tsv": "statistic\tvalue\nn_obs\t90\nr2\t0.20\n",
            "results/raw.csv": "value,weight\n1.50,2.0\n3.00,4.0\n",
            "notes/log.md": (
                "# Project log\n"
                "\n"
                "The first pass stores a baseline regression and a small summary table.\n"
                "\n"
                "## Research question\n"
                "\n"
                "The research question is whether the programme changes the primary outcome.\n"
            ),
            "README.md": "# Classification fixture\n",
        },
    },
    {
        "id": "05",
        "message": "Round 05: README wording only",
        "files": {
            "analysis/analysis.do": (
                "* Instrumental-variables specification\n"
                "ivregress 2sls y x1 x2 (x1 = z), robust\n"
                "estimates store main\n"
            ),
            "results/main.csv": "term,estimate,se\nx1,0.50,0.10\nx2,0.20,0.05\n",
            "results/summary.tsv": "statistic\tvalue\nn_obs\t90\nr2\t0.20\n",
            "results/raw.csv": "value,weight\n1.50,2.0\n3.00,4.0\n",
            "notes/log.md": (
                "# Project log\n"
                "\n"
                "The first pass stores a baseline regression and a small summary table.\n"
                "\n"
                "## Research question\n"
                "\n"
                "The research question is whether the programme changes the primary outcome.\n"
            ),
            "README.md": "# Classification fixture\n\nUpdated readme only.\n",
        },
    },
    {
        "id": "06",
        "message": "Round 06: add administrative notes",
        "files": {
            "analysis/analysis.do": (
                "* Instrumental-variables specification\n"
                "ivregress 2sls y x1 x2 (x1 = z), robust\n"
                "estimates store main\n"
            ),
            "results/main.csv": "term,estimate,se\nx1,0.50,0.10\nx2,0.20,0.05\n",
            "results/summary.tsv": "statistic\tvalue\nn_obs\t90\nr2\t0.20\n",
            "results/raw.csv": "value,weight\n1.50,2.0\n3.00,4.0\n",
            "notes/log.md": (
                "# Project log\n"
                "\n"
                "The first pass stores a baseline regression and a small summary table.\n"
                "\n"
                "## Research question\n"
                "\n"
                "The research question is whether the programme changes the primary outcome.\n"
            ),
            "notes/admin.md": (
                "# Admin notes\n"
                "\n"
                "The weekly meeting notes now include the data-management checklist and "
                "the folder layout.\n"
            ),
            "README.md": "# Classification fixture\n\nUpdated readme only.\n",
        },
    },
    {
        "id": "07",
        "message": "Round 07: annotate the code and set a reproducibility seed",
        "files": {
            "analysis/analysis.do": (
                "* Instrumental-variables specification\n"
                "ivregress 2sls y x1 x2 (x1 = z), robust\n"
                "estimates store main\n"
                "* Archived output for the project log\n"
                "set seed 12345\n"
            ),
            "results/main.csv": "term,estimate,se\nx1,0.50,0.10\nx2,0.20,0.05\n",
            "results/summary.tsv": "statistic\tvalue\nn_obs\t90\nr2\t0.20\n",
            "results/raw.csv": "value,weight\n1.50,2.0\n3.00,4.0\n",
            "notes/log.md": (
                "# Project log\n"
                "\n"
                "The first pass stores a baseline regression and a small summary table.\n"
                "\n"
                "## Research question\n"
                "\n"
                "The research question is whether the programme changes the primary outcome.\n"
            ),
            "notes/admin.md": (
                "# Admin notes\n"
                "\n"
                "The weekly meeting notes now include the data-management checklist and "
                "the folder layout.\n"
            ),
            "README.md": "# Classification fixture\n\nUpdated readme only.\n",
        },
    },
)


@unittest.skipUnless(HAS_GIT, "git is not available")
class RoundHistoryClassificationTests(unittest.TestCase):
    """Pin the remaining event heuristics and row-matching modes."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-history-classify-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        project = root / "classification-project"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "core.autocrlf", "false")
        git(project, "config", "core.eol", "lf")
        for index, spec in enumerate(CLASSIFICATION_ROUNDS, start=1):
            write_files(project, spec["files"])
            git(project, "add", "-A")
            date = f"2026-02-0{index}T09:00:00+00:00"
            git(
                project,
                "commit",
                "-qm",
                spec["message"],
                env_extra={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
            )
        cls.project = project
        cls.inference = infer_rounds(project)
        cls.selected = [
            "analysis/analysis.do",
            "results/main.csv",
            "results/summary.tsv",
            "results/raw.csv",
            "notes/log.md",
            "notes/admin.md",
        ]
        cls.audit = {
            "project": {"id": "proj-classify", "title": "Classification fixture"},
            "rounds": [
                {
                    "id": spec["id"],
                    "title": spec["message"],
                    "summary": "Fixture round summary (model interpretation).",
                    "claim_changes": [],
                }
                for spec in CLASSIFICATION_ROUNDS
            ],
            "claims": [],
        }
        cls.round_evidence = build_round_evidence(
            project,
            cls.inference["rounds"],
            cls.selected,
            root / "round-evidence",
            project_id="proj-classify",
            envelope_id="env-classify",
            envelope_version=1,
            snapshot_fingerprint="classification-fingerprint",
        )
        cls.history = build_round_history(
            audit=cls.audit,
            round_evidence=cls.round_evidence,
            observations=None,
        )

    def test_eight_rounds_are_classified(self) -> None:
        self.assertEqual(self.history["round_count"], 7)
        self.assertEqual(
            [item["id"] for item in self.history["rounds"]],
            ["01", "02", "03", "04", "05", "06", "07"],
        )
        self.assertEqual(
            [item["event_type"] for item in self.history["rounds"]],
            [
                "baseline",
                "sample_change",
                "mixed",
                "question_or_hypothesis_change",
                "repeat",
                "documentation_change",
                "code_change",
            ],
        )
        # TSV baseline values are extracted.
        baseline = {
            (item["path"], item["row_key"], item["field"]): item["value"]
            for item in self.history["initial_results"]
        }
        self.assertEqual(
            baseline[("results/summary.tsv", "statistic=n_obs", "value")], 100.0
        )

    def test_sample_change_uses_tsv_and_row_key(self) -> None:
        round_two = round_by_id(self.history, "02")
        self.assertEqual(round_two["event_type"], "sample_change")
        self.assertEqual(round_two["event_label_en"], "Sample change")
        self.assertEqual(len(round_two["table_changes"]), 1)
        change = round_two["table_changes"][0]
        self.assertEqual(change["path"], "results/summary.tsv")
        self.assertEqual(change["row_key"], "statistic=n_obs")
        self.assertEqual(change["field"], "value")
        self.assertEqual(change["before"], 100.0)
        self.assertEqual(change["after"], 90.0)
        self.assertEqual(change["locator"], "row=2")
        self.assertTrue(round_two["sample_changed"])
        self.assertFalse(round_two["result_changed"])
        self.assertFalse(round_two["code_changed"])
        self.assertIn("样本", " ".join(round_two["narrative"]))
        result = verify_reference(
            {"path": change["path"], "locator": change["locator"]},
            Path(self.round_evidence["rounds"]["02"]["files_root"]),
        )
        self.assertEqual(result["status"], "verified", result)

    def test_mixed_method_and_row_order_result_change(self) -> None:
        round_three = round_by_id(self.history, "03")
        self.assertEqual(round_three["event_type"], "mixed")
        self.assertEqual(round_three["event_label_en"], "Mixed changes")
        self.assertEqual(round_three["methods_before"], ["OLS"])
        self.assertEqual(round_three["methods_after"], ["IV/2SLS"])
        self.assertTrue(round_three["method_changes"])
        self.assertTrue(round_three["result_changed"])
        self.assertEqual(len(round_three["table_changes"]), 1)
        change = round_three["table_changes"][0]
        self.assertEqual(change["path"], "results/raw.csv")
        self.assertEqual(change["matching"], "row_order")
        self.assertEqual(change["key_columns"], [])
        self.assertEqual(change["row_key"], "row=2")
        self.assertEqual(change["before"], 1.0)
        self.assertEqual(change["after"], 1.5)
        self.assertEqual(change["locator"], "row=2")
        self.assertTrue(
            any("行序" in item for item in round_three["uncertainties"])
        )
        self.assertTrue(
            any(
                item["round_id"] == "03" and item["matching"] == "row_order"
                for item in self.history["key_result_changes"]
            )
        )
        self.assertEqual(round_three["tables_compared"], 3)
        html = render_round_history_html(self.history)
        self.assertIn("按行序匹配", html)
        self.assertIn("多项变化", html)

    def test_question_docs_repeat_code_events(self) -> None:
        round_four = round_by_id(self.history, "04")
        self.assertEqual(round_four["event_type"], "question_or_hypothesis_change")
        self.assertTrue(round_four["question_changed"])
        self.assertFalse(round_four["conclusion_changed"])
        self.assertTrue(round_four["headings_changed"])
        self.assertTrue(
            any(
                item["kind"] == "question" and item["change"] == "added"
                for item in round_four["headings_changed"]
            )
        )
        self.assertIn("研究问题", round_four["headline"])

        round_five = round_by_id(self.history, "05")
        self.assertEqual(round_five["event_type"], "repeat")
        self.assertEqual(round_five["event_label_en"], "Repeat (no substantive file change)")
        self.assertEqual(round_five["table_changes"], [])
        self.assertEqual(round_five["method_changes"], [])
        self.assertTrue(round_five["view_available"])
        self.assertTrue(
            any("哈希" in item or "内容相同" in item for item in round_five["uncertainties"])
        )

        round_six = round_by_id(self.history, "06")
        self.assertEqual(round_six["event_type"], "documentation_change")
        self.assertTrue(round_six["documentation_changed"])
        self.assertFalse(round_six["code_changed"])
        self.assertFalse(round_six["conclusion_changed"])
        self.assertFalse(round_six["question_changed"])
        self.assertEqual(round_six["files_added"], ["notes/admin.md"])
        self.assertTrue(round_six["notes_changed"])

        # A comment/seed-only code edit is not a specification or method change.
        round_seven = round_by_id(self.history, "07")
        self.assertEqual(round_seven["event_type"], "code_change")
        self.assertTrue(round_seven["code_changed"])
        self.assertFalse(round_seven["specification_changed"])
        self.assertEqual(round_seven["specification_changes"], [])
        self.assertFalse(round_seven["methods_changed"])
        self.assertEqual(round_seven["methods_before"], ["IV/2SLS"])
        self.assertEqual(round_seven["methods_after"], ["IV/2SLS"])
        self.assertEqual(round_seven["method_changes"], [])
        self.assertFalse(round_seven["numeric_changed"])
        self.assertTrue(round_seven["execution_evidence"]["found"] is False)


def six_round_demo_specs() -> list[dict]:
    """A six-round economics demo: controls, sample, IV, robustness, conclusion."""
    notes_one = (
        "# Research log\n"
        "\n"
        "This project asks whether the training programme raises employment among applicants.\n"
        "\n"
        "The baseline sample covers 12,480 workers and reports robust standard errors.\n"
    )
    notes_three = notes_one + (
        "\nWe now restrict the sample to observations from 2010 onward, leaving 10,240 workers.\n"
    )
    notes_four = notes_three + (
        "\nA remaining concern is reverse causality and endogeneity: employment may select "
        "workers into the programme, so we use the lottery draw z as an instrument for "
        "treatment. No first stage table is saved yet.\n"
    )
    paper_one = (
        "# Training take-up and employment\n"
        "\n"
        "## Abstract\n"
        "\n"
        "We study whether participation in a job-training programme changes employment. "
        "The analysis uses administrative records for 12,480 applicants.\n"
        "\n"
        "## Methods\n"
        "\n"
        "The baseline specification is a linear regression of employment on programme "
        "participation and two covariates. Standard errors are robust.\n"
        "\n"
        "## Conclusion\n"
        "\n"
        "The baseline estimates suggest a modest positive association between programme "
        "participation and employment.\n"
    )
    paper_six = paper_one.replace(
        "The baseline estimates suggest a modest positive association between programme "
        "participation and employment.\n",
        "After accounting for reverse causality with the lottery instrument, the estimates "
        "indicate that programme participation raises employment by 0.23 in the baseline "
        "sample. This conclusion is provisional because the exclusion restriction cannot be "
        "tested directly.\n",
    )

    analysis_one = (
        "* Baseline linear specification\n"
        'use "data/panel.dta", clear\n'
        "reg y treatment x1 x2, robust\n"
        "estimates store main\n"
    )
    analysis_two = (
        "* Add pre-treatment controls\n"
        'use "data/panel.dta", clear\n'
        "reg y treatment x1 x2 x3 x4, robust\n"
        "estimates store main\n"
    )
    analysis_three = (
        "* Restrict to the post-reform sample\n"
        'use "data/panel.dta", clear\n'
        "keep if year >= 2010\n"
        "reg y treatment x1 x2 x3 x4, robust\n"
        "estimates store main\n"
    )
    analysis_four = (
        "* Instrumental-variables specification\n"
        'use "data/panel.dta", clear\n'
        "keep if year >= 2010\n"
        "ivregress 2sls y x1 x2 x3 x4 (treatment = z), robust\n"
        "estimates store main\n"
    )
    analysis_five = (
        "* Instrumental-variables specification\n"
        'use "data/panel.dta", clear\n'
        "keep if year >= 2010\n"
        "ivregress 2sls y x1 x2 x3 x4 (treatment = z), robust\n"
        "estimates store main\n"
        "* Robustness: control for z2\n"
        "ivregress 2sls y x1 x2 x3 x4 z2 (treatment = z), robust\n"
        "estimates store robustness\n"
    )
    coefficients = [
        "term,coefficient,std_error\ntreatment,0.15,0.04\nx1,0.02,0.01\nx2,0.01,0.01\n",
        "term,coefficient,std_error\ntreatment,0.14,0.04\nx1,0.02,0.01\nx2,0.01,0.01\n",
        "term,coefficient,std_error\ntreatment,0.13,0.04\nx1,0.02,0.01\nx2,0.01,0.01\n",
        "term,coefficient,std_error\ntreatment,0.23,0.05\nx1,0.02,0.01\nx2,0.01,0.01\n",
        "term,coefficient,std_error\ntreatment,0.23,0.05\nx1,0.02,0.01\nx2,0.01,0.01\n",
        "term,coefficient,std_error\ntreatment,0.23,0.05\nx1,0.02,0.01\nx2,0.01,0.01\n",
    ]
    summaries = [
        "statistic,value\nn_obs,12480\nr2,0.31\n",
        "statistic,value\nn_obs,12480\nr2,0.31\n",
        "statistic,value\nn_obs,10240\nr2,0.31\n",
        "statistic,value\nn_obs,10240\nr2,0.31\n",
        "statistic,value\nn_obs,10240\nr2,0.31\n",
        "statistic,value\nn_obs,10240\nr2,0.31\n",
    ]
    notes = [notes_one, notes_one, notes_three, notes_four, notes_four, notes_four]
    papers = [paper_one, paper_one, paper_one, paper_one, paper_one, paper_six]
    analysis = [analysis_one, analysis_two, analysis_three, analysis_four, analysis_five, analysis_five]
    robustness = "term,coefficient,std_error\nz2,0.21,0.05\n"
    messages = [
        "Round 01: baseline OLS estimates",
        "Round 02: add x3 and x4 controls",
        "Round 03: restrict sample to 2010 onward",
        "Round 04: IV design after endogeneity concerns",
        "Round 05: add robustness z2 and robustness.csv",
        "Round 06: revise conclusion wording",
    ]
    specs: list[dict] = []
    for index in range(6):
        files = {
            "analysis/analysis.do": analysis[index],
            "results/coefficients.csv": coefficients[index],
            "results/summary.csv": summaries[index],
            "notes/research-log.md": notes[index],
            "paper/draft.md": papers[index],
        }
        if index >= 4:
            files["results/robustness.csv"] = robustness
        specs.append({"id": f"{index + 1:02d}", "message": messages[index], "files": files})
    return specs


@unittest.skipUnless(HAS_GIT, "git is not available")
class SixRoundDemoTests(unittest.TestCase):
    """The lead's six-round economics demo: controls, sample, IV, new table, conclusion."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-history-demo6-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        project = root / "six-round-demo"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "core.autocrlf", "false")
        git(project, "config", "core.eol", "lf")
        cls.specs = six_round_demo_specs()
        for index, spec in enumerate(cls.specs, start=1):
            write_files(project, spec["files"])
            git(project, "add", "-A")
            date = f"2026-03-0{index}T09:00:00+00:00"
            git(
                project,
                "commit",
                "-qm",
                spec["message"],
                env_extra={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
            )
        cls.project = project
        cls.inference = infer_rounds(project)
        cls.audit = {
            "project": {"id": "proj-demo6", "title": "Training take-up and employment"},
            "envelope": {
                "id": "env-demo6",
                "version": 1,
                "round_ids": [spec["id"] for spec in cls.specs],
            },
            "claims": [],
            "rounds": [
                {
                    "id": spec["id"],
                    "title": spec["message"],
                    "summary": "Demo audit model summary (interpretation).",
                    "claim_changes": [],
                }
                for spec in cls.specs
            ],
        }
        cls.selected = [
            "analysis/analysis.do",
            "results/coefficients.csv",
            "results/summary.csv",
            "results/robustness.csv",
            "notes/research-log.md",
            "paper/draft.md",
        ]
        cls.round_evidence = build_round_evidence(
            project,
            cls.inference["rounds"],
            cls.selected,
            root / "round-evidence",
            project_id="proj-demo6",
            envelope_id="env-demo6",
            envelope_version=1,
            snapshot_fingerprint="six-round-demo-fingerprint",
        )
        cls.history = build_round_history(
            audit=cls.audit,
            round_evidence=cls.round_evidence,
            observations=None,
        )

    def test_all_six_rounds_and_initial_values(self) -> None:
        history = self.history
        self.assertEqual(history["round_count"], 6)
        self.assertEqual(history["recent_round_ids"], ["03", "04", "05", "06"])
        self.assertEqual(
            [item["id"] for item in history["rounds"]],
            ["01", "02", "03", "04", "05", "06"],
        )
        baseline = {
            (item["row_key"], item["field"]): item["value"]
            for item in history["initial_results"]
        }
        self.assertEqual(baseline[("term=treatment", "coefficient")], 0.15)
        self.assertEqual(baseline[("statistic=n_obs", "value")], 12480.0)
        self.assertTrue(all(item["round_id"] == "01" for item in history["initial_results"]))
        json.dumps(history, ensure_ascii=False, allow_nan=False)

    def test_adding_controls_is_a_specification_change(self) -> None:
        round_two = round_by_id(self.history, "02")
        self.assertTrue(round_two["specification_changed"])
        self.assertFalse(round_two["methods_changed"])
        self.assertEqual(round_two["methods_before"], ["OLS"])
        self.assertEqual(round_two["methods_after"], ["OLS"])
        self.assertEqual(round_two["method_changes"], [])
        self.assertEqual(round_two["event_type"], "mixed")
        added = {
            token
            for change in round_two["specification_changes"]
            for token in (change.get("added") or [])
        }
        self.assertIn("x3", added)
        self.assertIn("x4", added)
        regression_changes = [
            change
            for change in round_two["specification_changes"]
            if change["kind"] == "regression_variables"
            and change.get("before")
            and change.get("after")
        ]
        self.assertEqual(len(regression_changes), 1)
        self.assertIn("x1 x2", regression_changes[0]["before"])
        self.assertIn("x3 x4", regression_changes[0]["after"])
        coefficient = next(
            change
            for change in round_two["table_changes"]
            if change["row_key"] == "term=treatment" and change["field"] == "coefficient"
        )
        self.assertEqual(coefficient["before"], 0.15)
        self.assertAlmostEqual(coefficient["after"], 0.14)
        narrative = " ".join(round_two["narrative"])
        self.assertIn("x3", narrative)
        self.assertIn("x4", narrative)
        self.assertIn("结果数值变化", narrative)
        self.assertTrue(
            any("pattern-based" in item or "候选" in item for item in round_two["uncertainties"])
        )
        for reference in round_two["evidence_refs"]:
            result = verify_reference(
                {"path": reference["path"], "locator": reference["locator"]},
                Path(self.round_evidence["rounds"][reference["round_id"]]["files_root"]),
            )
            self.assertIn(result["status"], {"verified", "whole_file"}, result)

    def test_sample_restriction_round(self) -> None:
        round_three = round_by_id(self.history, "03")
        self.assertEqual(round_three["event_type"], "mixed")
        self.assertTrue(round_three["sample_changed"])
        self.assertTrue(round_three["result_changed"])
        self.assertTrue(round_three["specification_changed"])
        sample = next(
            change
            for change in round_three["table_changes"]
            if change["row_key"] == "statistic=n_obs"
        )
        self.assertEqual(sample["before"], 12480.0)
        self.assertEqual(sample["after"], 10240.0)
        coefficient = next(
            change
            for change in round_three["table_changes"]
            if change["row_key"] == "term=treatment" and change["field"] == "coefficient"
        )
        self.assertAlmostEqual(coefficient["before"], 0.14)
        self.assertAlmostEqual(coefficient["after"], 0.13)
        parameter_changes = [
            change
            for change in round_three["specification_changes"]
            if change["kind"] == "numeric_parameter"
        ]
        self.assertTrue(
            any("keep if year >= 2010" in str(change.get("after")) for change in parameter_changes)
        )
        narrative = " ".join(round_three["narrative"])
        self.assertIn("样本", narrative)
        self.assertIn("keep if year >= 2010", narrative)

    def test_iv_round_keeps_notes_and_method_change(self) -> None:
        round_four = round_by_id(self.history, "04")
        self.assertEqual(round_four["methods_before"], ["OLS"])
        self.assertEqual(round_four["methods_after"], ["IV/2SLS"])
        self.assertTrue(round_four["method_changes"])
        self.assertTrue(round_four["specification_changed"])
        self.assertEqual(round_four["event_type"], "mixed")
        coefficient = next(
            change
            for change in round_four["table_changes"]
            if change["row_key"] == "term=treatment" and change["field"] == "coefficient"
        )
        self.assertAlmostEqual(coefficient["before"], 0.13)
        self.assertAlmostEqual(coefficient["after"], 0.23)
        excerpts = " ".join(item["excerpt"] for item in round_four["notes_changed"])
        self.assertIn("reverse causality", excerpts)
        self.assertIn("endogeneity", excerpts)
        self.assertTrue(any("executed" in item for item in round_four["uncertainties"]))
        self.assertFalse(round_four["execution_evidence"]["found"])

    def test_new_result_table_is_visible_and_classified(self) -> None:
        round_five = round_by_id(self.history, "05")
        self.assertIn(round_five["event_type"], {"result_change", "mixed"})
        self.assertTrue(round_five["new_tables"])
        self.assertTrue(round_five["result_changed"])
        self.assertTrue(round_five["specification_changed"])
        self.assertFalse(round_five["methods_changed"])
        self.assertFalse(round_five["numeric_changed"])
        self.assertEqual(round_five["table_changes"], [])
        table = round_five["new_tables"][0]
        self.assertEqual(table["path"], "results/robustness.csv")
        self.assertEqual(table["rows"], 1)
        self.assertEqual(table["columns"], 3)
        values = {
            (item["row_key"], item["field"]): item["value"]
            for item in table["initial_values"]
        }
        self.assertEqual(values[("term=z2", "coefficient")], 0.21)
        self.assertEqual(values[("term=z2", "std_error")], 0.05)
        self.assertIn("results/robustness.csv", table["summary"])
        self.assertIn("0.21", table["summary"])
        narrative = " ".join(round_five["narrative"])
        self.assertIn("新增结果表", narrative)
        self.assertIn("0.21", narrative)
        self.assertNotIn("结果表数值与上一轮相同", narrative)
        self.assertNotIn("结果表未发现数值变化", narrative)
        self.assertIn("尚无执行记录", round_five["uncertainty_summary"])
        self.assertIn("新增表数值来自文件", round_five["uncertainty_summary"])
        # Top-level first values make the new table visible outside the round card.
        top = next(
            item for item in self.history["new_tables"] if item["path"] == "results/robustness.csv"
        )
        self.assertEqual(top["round_id"], "05")
        self.assertEqual(
            top["initial_values"][0]["value"],
            0.21,
        )
        for reference in round_five["evidence_refs"]:
            if reference["kind"] == "new_table":
                result = verify_reference(
                    {"path": reference["path"], "locator": reference["locator"]},
                    Path(self.round_evidence["rounds"]["05"]["files_root"]),
                )
                self.assertEqual(result["status"], "verified", result)

    def test_new_table_html_and_conclusion_round(self) -> None:
        html = render_round_history_html(self.history)
        self.assertIn("新增结果表", html)
        self.assertIn("results/robustness.csv", html)
        self.assertIn("0.21", html)
        self.assertIn("首次数值", html)
        self.assertIn("分析设定调整", html)
        card_five = html.split('id="rh-card-05"', 1)[1].split("</article>", 1)[0]
        self.assertIn("新增结果表", card_five)
        self.assertIn("0.21", card_five)
        self.assertNotIn("结果表数值与上一轮相同", card_five)
        self.assertNotIn("结果表未发现数值变化", card_five)
        visible_card_five = re.sub(r"<details.*?</details>", "", card_five, flags=re.S)
        self.assertNotIn("Round 05: add robustness", visible_card_five)
        self.assertIn("审计标题", card_five)
        self.assertNotIn("the code was executed", visible_card_five)
        round_six = round_by_id(self.history, "06")
        self.assertEqual(round_six["event_type"], "conclusion_change")
        self.assertEqual(round_six["table_changes"], [])
        self.assertEqual(round_six["new_tables"], [])
        self.assertFalse(round_six["code_changed"])
        self.assertTrue(round_six["conclusion_changed"])
        self.assertIn("结论调整", html)
        self.assertIn('href="#round-03"', html)
        self.assertEqual(html.count("<article"), 4)
        self.assertEqual(html.count('class="rh-tl-row"'), 6)


if __name__ == "__main__":
    unittest.main()
