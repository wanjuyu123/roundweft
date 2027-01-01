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
    _build_superseded_results,
    _question_persistence_spans,
    _repeated_attempts_for_round,
    _rollback_targets_for_round,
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


NUMERIC_LIFECYCLE_TYPES = {
    "numeric_added",
    "numeric_modified",
    "numeric_removed",
    "numeric_from_empty",
    "historical_result_restored",
}


def assert_history_narrative_consistent(test: unittest.TestCase, history: dict) -> None:
    """Cross-check per-round narrative and flags against underlying evidence.

    The report may say a change was not found only when the corresponding
    extracted evidence list is empty.  This covers the v0.0.16 review finding
    that a round could extract new note lines and still claim no new text was
    identified, as well as lifecycle-only result changes.
    """

    for item in history.get("rounds") or []:
        if not isinstance(item, dict):
            continue
        rid = item.get("id")
        where = f"round {rid}"
        text = " ".join(str(sentence) for sentence in (item.get("narrative") or []))
        event_type = item.get("event_type")
        notes = item.get("notes_changed") or []
        tables = item.get("table_changes") or []
        new_tables = item.get("new_tables") or []
        lifecycle = item.get("result_lifecycle")
        if not isinstance(lifecycle, dict):
            lifecycle = {}
        events = [event for event in (lifecycle.get("events") or []) if isinstance(event, dict)]
        numeric_events = [
            event for event in events if event.get("type") in NUMERIC_LIFECYCLE_TYPES
        ]
        result_events = [
            event for event in events if event.get("category") in ("result", "structure")
        ]
        extra_result_events = [
            event for event in result_events if event.get("type") != "numeric_modified"
        ]
        cell_numeric_events = [
            event for event in numeric_events if event.get("source") == "matched_cell"
        ]
        unresolved = lifecycle.get("unresolved") or []
        uncertainty_summary = str(item.get("uncertainty_summary") or "")
        uncertainty_details = " ".join(
            str(detail) for detail in (item.get("uncertainty_details") or [])
        )
        uncertainty_text = uncertainty_summary + " " + uncertainty_details

        if notes:
            for phrase in (
                "未识别到新增笔记",
                "未解析到笔记/论文新增文字",
                "未解析到可引用的新增正文行",
                "未识别到方法变化、数值表变化或笔记/论文新增文字",
                "未识别到方法变化或新增笔记文字",
            ):
                test.assertNotIn(
                    phrase,
                    text,
                    f"{where}: extracted {len(notes)} new note lines but narrative says {phrase!r}",
                )
        if tables:
            for phrase in (
                "未检测到数值变化",
                "未发现可报告的数值变化",
                "结果表未发现数值变化",
            ):
                test.assertNotIn(
                    phrase,
                    text,
                    f"{where}: {len(tables)} numeric changes but narrative says {phrase!r}",
                )
        if extra_result_events:
            for phrase in (
                "未检测到数值变化",
                "未检测到数值表或代码文件改动",
                "未检测到代码或结果表改动",
                "没有可比较的既有",
            ):
                test.assertNotIn(
                    phrase,
                    text,
                    f"{where}: lifecycle-only result events {len(extra_result_events)} but narrative says {phrase!r}",
                )
            test.assertTrue(
                "结果生命周期" in text
                or any(
                    term in text
                    for term in ("结果行", "结果列", "结果文件", "历史结果恢复", "结果生命周期")
                ),
                f"{where}: lifecycle result events are not mentioned in narrative: {text!r}",
            )
        if numeric_events:
            test.assertTrue(item.get("lifecycle_changed"), f"{where}: lifecycle flag missing")
        if cell_numeric_events:
            test.assertTrue(
                item.get("numeric_changed"),
                f"{where}: matched-cell numeric lifecycle events but numeric_changed is false",
            )
        if result_events:
            test.assertTrue(
                item.get("result_changed"),
                f"{where}: lifecycle result events but result_changed is false",
            )
        if events:
            test.assertTrue(item.get("lifecycle_changed"), f"{where}: lifecycle flag missing")
        if unresolved:
            test.assertTrue(
                any(
                    term in uncertainty_text
                    for term in ("解析失败", "材料不可用", "比较未完成")
                ),
                f"{where}: unresolved lifecycle items are not exposed in uncertainty text",
            )
        if any(event.get("type") == "indeterminate" for event in events):
            test.assertIn(
                "无法判断",
                uncertainty_summary,
                f"{where}: indeterminate lifecycle item missing from uncertainty summary",
            )
        if item.get("methods_changed"):
            for phrase in (
                "未识别到方法变化",
                "未识别到方法集合变化",
                "未识别到方法或设定变化",
                "方法集合未变",
                "方法集合保持不变",
            ):
                test.assertNotIn(
                    phrase,
                    text,
                    f"{where}: methods changed but narrative says {phrase!r}",
                )
        if notes and event_type == "unknown":
            test.assertTrue(
                ("新增" in text or "提取到" in text) and ("笔记" in text or "文字" in text),
                f"{where}: unknown event type with extracted notes does not mention them: {text!r}",
            )

        if event_type == "repeat":
            test.assertFalse(
                notes or tables or new_tables or events,
                f"{where}: repeat round has extracted changes: {text!r}",
            )
        elif event_type == "result_change":
            test.assertTrue(
                tables or new_tables or result_events,
                f"{where}: result_change without result evidence",
            )
        elif event_type == "method_change":
            test.assertTrue(
                item.get("methods_changed") or item.get("specification_changed"),
                f"{where}: method_change without method/specification evidence",
            )
        elif event_type == "mixed":
            components = sum(
                bool(value)
                for value in (
                    item.get("methods_changed") or item.get("specification_changed"),
                    item.get("model_changed"),
                    tables or new_tables or result_events,
                    item.get("sample_changed"),
                    item.get("question_changed"),
                    item.get("conclusion_changed"),
                )
            )
            test.assertGreaterEqual(
                components, 2, f"{where}: mixed event type with fewer than two components"
            )
        elif event_type == "documentation_change":
            test.assertFalse(
                tables
                or new_tables
                or result_events
                or item.get("methods_changed")
                or item.get("specification_changed"),
                f"{where}: documentation_change has result or method evidence",
            )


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

    # -- earlier-round depth on a normal adjacent progression --------------

    def test_question_persistence_span_and_no_spurious_earlier_round_matches(self) -> None:
        history = self.history
        spans = history["question_persistence"]
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span["stable_since_round_id"], "01")
        self.assertEqual(span["stable_through_round_id"], "04")
        self.assertEqual(span["stable_round_count"], 4)
        self.assertEqual(span["round_ids"], ROUND_IDS)
        self.assertEqual(span["question_title"], "")
        self.assertIn("job-training program", span["question_excerpt"])
        self.assertEqual(span["question_path"], "notes/research-log.md")
        self.assertEqual(span["question_locator"], "line=3")
        self.assertEqual(span["question_source"], "question_prose")
        self.assertTrue(span["methods_changed"])
        self.assertTrue(span["results_changed"])
        self.assertEqual(span["method_change_round_ids"], ["02"])
        # The OLS -> IV command also changes the detected regression variable
        # list, so round 02 is both a method and a specification change.
        self.assertEqual(span["specification_change_round_ids"], ["02"])
        self.assertEqual(span["result_change_round_ids"], ["03"])
        self.assertEqual(span["change_round_ids"], ["02", "03"])
        self.assertTrue(span["candidate"])
        self.assertIn("不代表研究判断", span["note"])
        self.assertIsNone(round_by_id(history, "01")["question_persistence"])
        round_two = round_by_id(history, "02")
        self.assertEqual(round_two["question_persistence"]["stable_since_round_id"], "01")
        self.assertEqual(round_two["question_persistence"]["stable_round_count"], 2)
        self.assertEqual(round_two["question_persistence"]["change_round_ids"], ["02"])
        self.assertEqual(
            round_by_id(history, "03")["question_persistence"]["stable_round_count"], 3
        )
        round_four = round_by_id(history, "04")
        self.assertEqual(round_four["question_persistence"]["stable_round_count"], 4)
        self.assertEqual(round_four["question_persistence"]["change_round_ids"], ["02", "03"])
        for item in round_two["question_persistence"]["evidence"]:
            result = verify_reference(
                {"path": item["path"], "locator": item["locator"]},
                self.fixture.view_roots[item["round_id"]],
            )
            self.assertEqual(result["status"], "verified", result)
        # A normal adjacent method change + result change is not a rollback,
        # repeated attempt or multi-round supersession.
        for rid in ROUND_IDS:
            item = round_by_id(history, rid)
            self.assertEqual(item["rollback_targets"], [])
            self.assertEqual(item["repeated_attempts"], [])
            self.assertEqual(item["superseded_results"], [])
            self.assertEqual(item["result_state"]["available"], True)
        self.assertEqual(history["superseded_results"], [])
        self.assertFalse(round_two["rollback_candidate"])
        html = render_round_history_html(history)
        self.assertIn("研究问题/假设持续", html)
        self.assertIn("问题/假设持续", html)
        self.assertNotIn("<script>alert('q')</script>", html)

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

    def test_narrative_matches_extracted_evidence(self) -> None:
        assert_history_narrative_consistent(self, self.history)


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

            window_changes = changes_for(
                {"src/run.py": "SUBMAP_WINDOW_BASE = 8\n"},
                {"src/run.py": "SUBMAP_WINDOW_BASE = 12\n"},
            )
            self.assertTrue(
                any(
                    change["kind"] == "numeric_parameter"
                    and change["family"] == "SUBMAP_WINDOW_BASE"
                    and "8" in change["removed"]
                    and "12" in change["added"]
                    for change in window_changes
                ),
                window_changes,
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

    def test_narrative_matches_extracted_evidence(self) -> None:
        assert_history_narrative_consistent(self, self.history)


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

    def test_question_persistence_and_superseded_result_chain(self) -> None:
        history = self.history
        spans = history["question_persistence"]
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span["stable_since_round_id"], "01")
        self.assertEqual(span["stable_through_round_id"], "06")
        self.assertEqual(span["stable_round_count"], 6)
        self.assertEqual(span["round_ids"], ["01", "02", "03", "04", "05", "06"])
        self.assertEqual(span["question_title"], "")
        self.assertIn("training programme raises employment", span["question_excerpt"])
        self.assertTrue(span["methods_changed"])
        self.assertTrue(span["specification_changed"])
        self.assertTrue(span["results_changed"])
        self.assertEqual(span["method_change_round_ids"], ["04"])
        self.assertEqual(
            span["specification_change_round_ids"], ["02", "03", "04", "05"]
        )
        self.assertEqual(span["result_change_round_ids"], ["02", "03", "04", "05"])
        self.assertEqual(span["change_round_ids"], ["02", "03", "04", "05"])
        self.assertEqual(
            round_by_id(history, "02")["question_persistence"]["stable_round_count"], 2
        )
        self.assertEqual(
            round_by_id(history, "06")["question_persistence"]["stable_round_count"], 6
        )
        self.assertIsNone(round_by_id(history, "01")["question_persistence"])
        # Continuous IV work in rounds 04-06 is not a repeated attempt.
        for rid in ("05", "06"):
            round_item = round_by_id(history, rid)
            self.assertEqual(round_item["repeated_attempts"], [])
            self.assertEqual(round_item["rollback_targets"], [])

        superseded = history["superseded_results"]
        coefficient = [
            item
            for item in superseded
            if item["path"] == "results/coefficients.csv"
            and item["row_key"] == "term=treatment"
            and item["field"] == "coefficient"
        ]
        self.assertEqual(
            [item["round_id"] for item in coefficient], ["02", "03", "04"]
        )
        self.assertEqual([item["change_index"] for item in coefficient], [1, 2, 3])
        self.assertTrue(all(item["change_count"] == 3 for item in coefficient))
        self.assertTrue(all(item["initial_value"] == 0.15 for item in coefficient))
        self.assertTrue(all(item["initial_round_id"] == "01" for item in coefficient))
        self.assertTrue(all(item["first_change_round_id"] == "02" for item in coefficient))
        self.assertTrue(all(item["latest_round_id"] == "04" for item in coefficient))
        self.assertEqual(
            [item["previous_value"] for item in coefficient], [0.15, 0.14, 0.13]
        )
        self.assertEqual(
            [item["current_value"] for item in coefficient], [0.14, 0.13, 0.23]
        )
        self.assertEqual(
            [item["previous_change_round_id"] for item in coefficient],
            [None, "02", "03"],
        )
        self.assertTrue(all(item["previous_value_superseded"] for item in coefficient))
        self.assertEqual(
            [item["superseded"] for item in coefficient], [True, True, False]
        )
        self.assertEqual(
            [item["superseded_by_round_id"] for item in coefficient],
            ["03", "04", None],
        )
        self.assertEqual(
            [item["superseded_by_value"] for item in coefficient],
            [0.13, 0.23, None],
        )
        self.assertTrue(all(item["matching"] == "key" for item in coefficient))
        self.assertTrue(all(item["chain_truncated"] is False for item in coefficient))
        self.assertEqual(
            [len(round_by_id(history, rid)["superseded_results"]) for rid in ("01", "02", "03", "04", "05", "06")],
            [0, 1, 1, 1, 0, 0],
        )
        for item in coefficient:
            for evidence in item["evidence"]:
                result = verify_reference(
                    {"path": evidence["path"], "locator": evidence["locator"]},
                    Path(
                        self.round_evidence["rounds"][evidence["round_id"]]["files_root"]
                    ),
                )
                self.assertEqual(result["status"], "verified", result)
        html = render_round_history_html(history)
        self.assertIn("结果替代链", html)
        self.assertIn("研究问题/假设持续", html)
        self.assertIn("连续 6 轮", html)
        self.assertIn("此前变化轮", html)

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

    def test_narrative_matches_extracted_evidence(self) -> None:
        assert_history_narrative_consistent(self, self.history)


DEPTH_NOTES = (
    "# Research log\n"
    "\n"
    "## Research question\n"
    "\n"
    "This project asks whether the <script>alert('q')</script> training programme "
    "raises employment.\n"
)

DEPTH_BASE_TABLE = (
    "term,coefficient,std_error\n"
    "treatment,{c},{s}\n"
    "x1,0.02,0.01\n"
    "x2,0.01,0.01\n"
)

DEPTH_RENAMED_TABLE = (
    "term,estimate,stderr\n"
    "treatment,{c},{s}\n"
    "x1,0.02,0.01\n"
    "x2,0.01,0.01\n"
)

DEPTH_OLS_DO = (
    "* Baseline linear specification\n"
    'use "data/panel.dta", clear\n'
    "reg y treatment x1 x2, robust\n"
)

DEPTH_IV_DO = (
    "* Instrumental variables\n"
    'use "data/panel.dta", clear\n'
    "ivregress 2sls y x1 x2 (treatment = z), robust\n"
)


@unittest.skipUnless(HAS_GIT, "git is not available")
class HistoryDepthTests(unittest.TestCase):
    """Earlier-round rollback, repeated attempts, supersession and persistence.

    01  OLS baseline (0.15);
    02  OLS continuous iteration (0.14), not a repeated attempt;
    03  switch to IV (0.23);
    04  return to OLS with a new estimate (0.42): repeated attempts versus
        rounds 02 and 01 (different results) and method rollback targets;
    05  return to IV with renamed result columns: a non-baseline rollback
        target (round 03) and an incomparable repeated attempt.
    """

    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-history-depth-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        project = root / "history-depth-project"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "core.autocrlf", "false")
        git(project, "config", "core.eol", "lf")
        specs = [
            ("01", "Round 01: baseline OLS", DEPTH_OLS_DO, DEPTH_BASE_TABLE.format(c="0.15", s="0.04")),
            ("02", "Round 02: OLS continuous iteration", DEPTH_OLS_DO, DEPTH_BASE_TABLE.format(c="0.14", s="0.04")),
            ("03", "Round 03: switch to IV", DEPTH_IV_DO, DEPTH_BASE_TABLE.format(c="0.23", s="0.05")),
            ("04", "Round 04: return to OLS with new estimate", DEPTH_OLS_DO, DEPTH_BASE_TABLE.format(c="0.42", s="0.05")),
            ("05", "Round 05: return to IV with renamed columns", DEPTH_IV_DO, DEPTH_RENAMED_TABLE.format(c="0.42", s="0.05")),
        ]
        selected = [
            "analysis/analysis.do",
            "results/coefficients.csv",
            "notes/research-log.md",
        ]
        for index, (_rid, message, code, table) in enumerate(specs, start=1):
            write_files(
                project,
                {
                    "analysis/analysis.do": code,
                    "results/coefficients.csv": table,
                    "notes/research-log.md": DEPTH_NOTES,
                },
            )
            git(project, "add", "-A")
            date = f"2026-04-0{index}T09:00:00+00:00"
            git(
                project,
                "commit",
                "-qm",
                message,
                env_extra={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
            )
        cls.project = project
        cls.inference = infer_rounds(project)
        cls.audit = {
            "project": {"id": "proj-history-depth", "title": "History depth fixture"},
            "envelope": {
                "id": "env-history-depth",
                "version": 1,
                "round_ids": [spec[0] for spec in specs],
            },
            "claims": [],
            "rounds": [
                {
                    "id": spec[0],
                    "title": spec[1],
                    "summary": "Fixture audit summary (model interpretation).",
                    "claim_changes": [],
                }
                for spec in specs
            ],
        }
        cls.round_evidence = build_round_evidence(
            project,
            cls.inference["rounds"],
            selected,
            root / "round-evidence",
            project_id="proj-history-depth",
            envelope_id="env-history-depth",
            envelope_version=1,
            snapshot_fingerprint="history-depth-fingerprint",
        )
        cls.history = build_round_history(
            audit=cls.audit,
            round_evidence=cls.round_evidence,
            observations=None,
        )
        cls.view_roots = {
            rid: Path(entry["files_root"])
            for rid, entry in cls.round_evidence["rounds"].items()
            if entry.get("available")
        }
        cls.html = render_round_history_html(cls.history)

    def test_result_and_question_state_recorded_per_round(self) -> None:
        history = self.history
        json.dumps(history, ensure_ascii=False, allow_nan=False)
        self.assertEqual(
            [item["id"] for item in history["rounds"]],
            ["01", "02", "03", "04", "05"],
        )
        for round_id in ("01", "02", "03", "04", "05"):
            item = round_by_id(history, round_id)
            self.assertEqual(
                item["result_state"],
                {
                    "available": True,
                    "value_count": 6,
                    "keyed_value_count": 6,
                    "row_order_value_count": 0,
                    "tables_read": 1,
                    "truncated": False,
                },
            )
            self.assertTrue(item["question_state"]["detected"])
            self.assertEqual(item["question_state"]["title"], "Research question")
            self.assertEqual(item["question_state"]["path"], "notes/research-log.md")
            self.assertEqual(item["question_state"]["locator"], "line=5")
            self.assertEqual(item["question_state"]["source"], "heading_and_prose")
            self.assertIn("training programme raises employment", item["question_state"]["excerpt"])
            self.assertIn("<script>alert('q')</script>", item["question_state"]["excerpt"])
            self.assertFalse(item["question_state"]["truncated"])

    def test_rollback_targets_cover_baseline_and_arbitrary_earlier_round(self) -> None:
        history = self.history
        for round_id in ("01", "02", "03"):
            self.assertEqual(round_by_id(history, round_id)["rollback_targets"], [])
        round_four = round_by_id(history, "04")
        # Existing baseline rollback semantics trigger on the OLS method return,
        # even though the value 0.42 does not match the baseline.
        self.assertTrue(round_four["rollback_candidate"])
        self.assertEqual(round_four["rollback_basis"], ["methods_match_first_round"])
        targets = round_four["rollback_targets"]
        self.assertEqual([item["round_id"] for item in targets], ["01", "02"])
        for target in targets:
            self.assertTrue(target["methods_match"])
            self.assertTrue(target["methods_return"])
            self.assertEqual(target["basis"], ["methods_return_to_round"])
            self.assertEqual(target["matched_value_count"], 0)
            self.assertEqual(target["matched_values"], [])
            self.assertTrue(target["candidate"])
        self.assertTrue(targets[0]["is_baseline"])
        self.assertFalse(targets[1]["is_baseline"])
        self.assertEqual(targets[0]["methods"], ["OLS"])
        self.assertEqual(targets[0]["distance"], 3)
        self.assertEqual(targets[1]["distance"], 2)

        round_five = round_by_id(history, "05")
        # Returning to IV (round 03) is a rollback candidate, but not a
        # baseline rollback: rollback_candidate stays False.
        self.assertFalse(round_five["rollback_candidate"])
        self.assertEqual(round_five["rollback_basis"], [])
        targets = round_five["rollback_targets"]
        self.assertEqual([item["round_id"] for item in targets], ["03"])
        target = targets[0]
        self.assertFalse(target["is_baseline"])
        self.assertTrue(target["methods_match"])
        self.assertTrue(target["methods_return"])
        self.assertEqual(target["methods"], ["IV/2SLS"])
        self.assertEqual(target["basis"], ["methods_return_to_round"])
        self.assertEqual(target["matched_value_count"], 0)
        self.assertEqual(target["matched_values"], [])
        self.assertEqual(target["distance"], 2)
        self.assertEqual(target["method_basis"][0]["method"], "IV/2SLS")
        self.assertEqual(
            target["method_basis"][0]["current"]["round_id"], "05"
        )
        self.assertEqual(
            target["method_basis"][0]["target"]["round_id"], "03"
        )
        self.assertEqual(target["method_basis"][0]["current"]["locator"], "line=3")
        self.assertEqual(target["method_basis"][0]["target"]["locator"], "line=3")
        for evidence in target["evidence"]:
            result = verify_reference(
                {"path": evidence["path"], "locator": evidence["locator"]},
                self.view_roots[evidence["round_id"]],
            )
            self.assertEqual(result["status"], "verified", result)

    def test_repeated_attempts_different_and_incomparable(self) -> None:
        history = self.history
        # Round 02 continues OLS from round 01; round 03 has no earlier IV use.
        self.assertEqual(round_by_id(history, "02")["repeated_attempts"], [])
        self.assertEqual(round_by_id(history, "03")["repeated_attempts"], [])
        round_four = round_by_id(history, "04")
        attempts = round_four["repeated_attempts"]
        self.assertEqual([item["round_id"] for item in attempts], ["02", "01"])
        self.assertEqual([item["distance"] for item in attempts], [2, 3])
        by_target = {item["round_id"]: item for item in attempts}
        for target_round, target_coefficient in (("02", 0.14), ("01", 0.15)):
            attempt = by_target[target_round]
            self.assertEqual(attempt["methods"], ["OLS"])
            self.assertTrue(attempt["candidate"])
            difference = attempt["result_difference"]
            self.assertEqual(difference["status"], "different")
            self.assertEqual(difference["reason"], "numeric_values_differ")
            self.assertEqual(difference["shared_value_count"], 6)
            self.assertEqual(difference["different_value_count"], 2)
            self.assertTrue(difference["examples_truncated"] is False)
            self.assertIn("2 个数值不同", difference["summary"])
            examples = {
                (item["row_key"], item["field"]): item
                for item in difference["examples"]
            }
            coefficient = examples[("term=treatment", "coefficient")]
            self.assertEqual(coefficient["target_value"], target_coefficient)
            self.assertEqual(coefficient["current_value"], 0.42)
            self.assertEqual(coefficient["target_round_id"], target_round)
            self.assertEqual(coefficient["current_round_id"], "04")
            self.assertEqual(coefficient["target_locator"], "row=2")
            self.assertEqual(coefficient["current_locator"], "row=2")
            self.assertEqual(coefficient["matching"], "key")
            std_error = examples[("term=treatment", "std_error")]
            self.assertEqual(std_error["target_value"], 0.04)
            self.assertEqual(std_error["current_value"], 0.05)
            basis = attempt["method_basis"][0]
            self.assertEqual(basis["method"], "OLS")
            self.assertEqual(basis["current"]["round_id"], "04")
            self.assertEqual(basis["current"]["path"], "analysis/analysis.do")
            self.assertEqual(basis["current"]["locator"], "line=3")
            self.assertEqual(basis["target"]["round_id"], target_round)
            self.assertEqual(basis["target"]["locator"], "line=3")
            self.assertIn("reg y treatment", basis["current"]["command"])
            for evidence in attempt["evidence"]:
                result = verify_reference(
                    {"path": evidence["path"], "locator": evidence["locator"]},
                    self.view_roots[evidence["round_id"]],
                )
                self.assertEqual(result["status"], "verified", result)

        round_five = round_by_id(history, "05")
        attempts = round_five["repeated_attempts"]
        self.assertEqual([item["round_id"] for item in attempts], ["03"])
        attempt = attempts[0]
        self.assertEqual(attempt["methods"], ["IV/2SLS"])
        difference = attempt["result_difference"]
        self.assertEqual(difference["status"], "incomparable")
        self.assertEqual(difference["reason"], "no_shared_result_keys")
        self.assertEqual(difference["shared_value_count"], 0)
        self.assertEqual(difference["different_value_count"], 0)
        self.assertEqual(difference["examples"], [])
        self.assertEqual(difference["summary"], "两轮没有同名的可比值字段（表结构或主键可能已变化），结果不可比")
        self.assertEqual(attempt["method_basis"][0]["current"]["round_id"], "05")
        self.assertEqual(attempt["method_basis"][0]["target"]["round_id"], "03")
        self.assertIn("不可比较", attempt["note"])
        for evidence in attempt["evidence"]:
            result = verify_reference(
                {"path": evidence["path"], "locator": evidence["locator"]},
                self.view_roots[evidence["round_id"]],
            )
            self.assertEqual(result["status"], "verified", result)

    def test_superseded_result_chain(self) -> None:
        history = self.history
        superseded = history["superseded_results"]
        coefficient = [
            item
            for item in superseded
            if item["path"] == "results/coefficients.csv"
            and item["row_key"] == "term=treatment"
            and item["field"] == "coefficient"
        ]
        self.assertEqual([item["round_id"] for item in coefficient], ["02", "03", "04"])
        self.assertEqual([item["change_index"] for item in coefficient], [1, 2, 3])
        self.assertTrue(all(item["change_count"] == 3 for item in coefficient))
        self.assertEqual(
            [item["previous_round_id"] for item in coefficient], ["01", "02", "03"]
        )
        self.assertEqual(
            [item["previous_value"] for item in coefficient], [0.15, 0.14, 0.23]
        )
        self.assertEqual(
            [item["current_value"] for item in coefficient], [0.14, 0.23, 0.42]
        )
        self.assertEqual(
            [item["previous_text"] for item in coefficient], ["0.15", "0.14", "0.23"]
        )
        self.assertEqual(
            [item["current_text"] for item in coefficient], ["0.14", "0.23", "0.42"]
        )
        self.assertEqual(
            [item["previous_change_round_id"] for item in coefficient],
            [None, "02", "03"],
        )
        self.assertEqual(
            [item["previous_change_locator"] for item in coefficient],
            [None, "row=2", "row=2"],
        )
        self.assertTrue(all(item["previous_value_superseded"] for item in coefficient))
        self.assertEqual(
            [item["superseded"] for item in coefficient], [True, True, False]
        )
        self.assertEqual(
            [item["superseded_by_round_id"] for item in coefficient],
            ["03", "04", None],
        )
        self.assertEqual(
            [item["superseded_by_value"] for item in coefficient],
            [0.23, 0.42, None],
        )
        self.assertEqual(
            [item["superseded_by_locator"] for item in coefficient],
            ["row=2", "row=2", None],
        )
        self.assertTrue(all(item["initial_value"] == 0.15 for item in coefficient))
        self.assertTrue(all(item["initial_round_id"] == "01" for item in coefficient))
        self.assertTrue(all(item["first_change_round_id"] == "02" for item in coefficient))
        self.assertTrue(all(item["latest_round_id"] == "04" for item in coefficient))
        self.assertTrue(all(item["latest_value"] == 0.42 for item in coefficient))
        self.assertTrue(
            all(item["chain_round_ids"] == ["02", "03", "04"] for item in coefficient)
        )
        self.assertTrue(all(item["chain_truncated"] is False for item in coefficient))
        self.assertTrue(all(item["omitted_change_count"] == 0 for item in coefficient))
        self.assertTrue(all(item["matching"] == "key" for item in coefficient))
        self.assertTrue(all(item["current_locator"] == "row=2" for item in coefficient))
        self.assertTrue(all(item["previous_locator"] == "row=2" for item in coefficient))
        self.assertTrue(all(item["evidence"][0]["locator"] == "row=2" for item in coefficient))
        self.assertEqual(
            [len(round_by_id(history, rid)["superseded_results"]) for rid in ("01", "02", "03", "04", "05")],
            [0, 1, 1, 1, 0],
        )
        for item in coefficient:
            for evidence in item["evidence"]:
                result = verify_reference(
                    {"path": evidence["path"], "locator": evidence["locator"]},
                    self.view_roots[evidence["round_id"]],
                )
                self.assertEqual(result["status"], "verified", result)

    def test_question_persistence_spans_and_html_escaping(self) -> None:
        history = self.history
        spans = history["question_persistence"]
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span["stable_since_round_id"], "01")
        self.assertEqual(span["stable_through_round_id"], "05")
        self.assertEqual(span["stable_round_count"], 5)
        self.assertEqual(span["round_ids"], ["01", "02", "03", "04", "05"])
        self.assertEqual(span["question_title"], "Research question")
        self.assertIn("training programme raises employment", span["question_excerpt"])
        self.assertIn("<script>alert('q')</script>", span["question_excerpt"])
        self.assertEqual(span["question_path"], "notes/research-log.md")
        self.assertEqual(span["question_locator"], "line=5")
        self.assertEqual(span["stable_since_locator"], "line=5")
        self.assertEqual(span["question_source"], "heading_and_prose")
        self.assertTrue(span["methods_changed"])
        self.assertTrue(span["specification_changed"])
        self.assertTrue(span["results_changed"])
        self.assertEqual(
            span["method_change_round_ids"], ["03", "04", "05"]
        )
        self.assertEqual(
            span["specification_change_round_ids"], ["03", "04", "05"]
        )
        self.assertEqual(
            span["result_change_round_ids"], ["02", "03", "04", "05"]
        )
        self.assertEqual(span["change_round_ids"], ["02", "03", "04", "05"])
        self.assertTrue(span["candidate"])
        self.assertTrue(
            all(item["kind"].startswith("question_stable") for item in span["evidence"])
        )
        for evidence in span["evidence"]:
            result = verify_reference(
                {"path": evidence["path"], "locator": evidence["locator"]},
                self.view_roots[evidence["round_id"]],
            )
            self.assertEqual(result["status"], "verified", result)

        self.assertIsNone(round_by_id(history, "01")["question_persistence"])
        round_two = round_by_id(history, "02")
        self.assertEqual(round_two["question_persistence"]["stable_since_round_id"], "01")
        self.assertEqual(round_two["question_persistence"]["stable_round_count"], 2)
        self.assertEqual(round_two["question_persistence"]["result_change_round_ids"], ["02"])
        self.assertEqual(round_two["question_persistence"]["change_round_ids"], ["02"])
        round_five = round_by_id(history, "05")
        persistence = round_five["question_persistence"]
        self.assertEqual(persistence["stable_round_count"], 5)
        self.assertEqual(persistence["change_round_ids"], ["02", "03", "04", "05"])
        self.assertTrue(persistence["methods_changed"])
        self.assertTrue(persistence["results_changed"])
        self.assertEqual(persistence["question_locator"], "line=5")
        self.assertIn("<script>alert('q')</script>", persistence["question_excerpt"])

        html = self.html
        self.assertNotIn("<script>alert('q')</script>", html)
        self.assertIn("&lt;script&gt;alert(&#x27;q&#x27;)&lt;/script&gt;", html)
        self.assertIn("更早轮次对照", html)
        self.assertIn("回退候选（任意更早轮次）", html)
        self.assertIn("重复尝试候选", html)
        self.assertIn("结果替代链", html)
        self.assertIn("研究问题/假设持续", html)
        self.assertIn("连续 5 轮", html)
        self.assertIn("替代第", html)
        self.assertIn("已替代", html)
        self.assertIn("尚未被后续轮次替代", html)
        self.assertIn("结果不可比", html)
        self.assertIn("此前变化轮", html)
        self.assertEqual(html.count("<article"), 4)
        self.assertEqual(html.count('class="rh-tl-row"'), 5)
        self.assertIn('id="research-history"', html)
        self.assertIn('.rh-', html)


    def test_narrative_matches_extracted_evidence(self) -> None:
        assert_history_narrative_consistent(self, self.history)


class HistoryDepthCapTests(unittest.TestCase):
    """Caps and edge cases for the additive earlier-round history helpers."""

    maxDiff = None

    def test_rollback_matched_values_cap(self) -> None:
        target_values: dict[tuple[str, str, str], dict[str, object]] = {}
        table_changes: list[dict[str, object]] = []
        values_for_state: dict[tuple[str, str, str], dict[str, object]] = {}
        for index in range(9):
            key = ("results/coefficients.csv", f"term=x{index}", "coefficient")
            target_values[key] = {
                "path": key[0],
                "row_key": key[1],
                "field": key[2],
                "value": float(index),
                "value_text": str(index),
                "locator": f"row={index + 2}",
                "matching": "key",
                "key_columns": ["term"],
            }
            values_for_state[key] = {
                "value": float(index + 100),
                "value_text": str(index + 100),
                "locator": f"row={index + 2}",
                "matching": "key",
            }
            table_changes.append(
                {
                    "path": key[0],
                    "row_key": key[1],
                    "field": key[2],
                    "before": float(index + 100),
                    "after": float(index),
                    "before_text": str(index + 100),
                    "after_text": str(index),
                    "locator": f"row={index + 2}",
                    "before_locator": f"row={index + 2}",
                    "previous_round_id": "02",
                    "matching": "key",
                }
            )
        earlier = [
            (
                "01",
                0,
                {
                    "available": True,
                    "methods": ["OLS"],
                    "values": target_values,
                    "method_evidence_by_method": {
                        "OLS": [
                            {
                                "path": "analysis/analysis.do",
                                "line": 3,
                                "command": "reg y treatment x1 x2, robust",
                            }
                        ]
                    },
                    "truncated": False,
                },
            )
        ]
        targets, meta = _rollback_targets_for_round(
            round_id="03",
            round_index=2,
            methods_after=["OLS"],
            methods_before=["IV/2SLS"],
            methods_changed=True,
            table_changes=table_changes,
            earlier_states=earlier,
            current_method_evidence_by_method={
                "OLS": [
                    {
                        "path": "analysis/analysis.do",
                        "line": 3,
                        "command": "reg y treatment x1 x2, robust",
                    }
                ]
            },
        )
        self.assertFalse(meta["truncated"])
        target = targets[0]
        self.assertEqual(target["matched_value_count"], 9)
        self.assertEqual(len(target["matched_values"]), 5)
        self.assertTrue(target["matched_values_truncated"])
        self.assertIn("results_match_round:9", target["basis"])
        self.assertIn("methods_return_to_round", target["basis"])
        self.assertEqual(target["matched_values"][0]["current_locator"], "row=2")
        self.assertEqual(target["matched_values"][0]["target_locator"], "row=2")
        self.assertTrue(target["method_basis"][0]["current"]["command"].startswith("reg y"))
        self.assertLessEqual(len(target["evidence"]), 12)

    def test_repeated_attempt_caps_and_same_result_exclusion(self) -> None:
        def state(value: float, methods: list[str]) -> dict[str, object]:
            return {
                "available": True,
                "methods": methods,
                "values": {
                    ("results/coefficients.csv", "term=treatment", "coefficient"): {
                        "value": value,
                        "value_text": str(value),
                        "locator": "row=2",
                        "matching": "key",
                    }
                },
                "method_evidence_by_method": {
                    "OLS": [
                        {
                            "path": "analysis/analysis.do",
                            "line": 3,
                            "command": "reg y treatment x1 x2, robust",
                        }
                    ]
                },
                "truncated": False,
            }

        earlier_states: list[tuple[str, int, dict[str, object]]] = []
        for index in range(6):
            earlier_states.append(
                (f"{index + 1:02d}", index, state(0.1 + index * 0.1, ["OLS"]))
            )
        earlier_states.append(
            ("07", 6, state(0.9, ["IV/2SLS"]))
        )
        attempts, meta = _repeated_attempts_for_round(
            round_id="08",
            round_index=7,
            methods_after=["OLS"],
            methods_before=["IV/2SLS"],
            methods_changed=True,
            current_state=state(0.9, ["OLS"]),
            earlier_states=earlier_states,
        )
        self.assertEqual([item["round_id"] for item in attempts], ["06", "05", "04", "03"])
        self.assertTrue(meta["truncated"])
        self.assertEqual(meta["candidate_count"], 6)
        self.assertEqual(meta["kept"], 4)
        self.assertEqual(meta["omitted"], 2)
        for attempt in attempts:
            self.assertEqual(attempt["result_difference"]["status"], "different")
            self.assertEqual(attempt["result_difference"]["examples"][0]["current_value"], 0.9)
            self.assertEqual(attempt["method_basis"][0]["method"], "OLS")
            self.assertEqual(attempt["method_basis"][0]["target"]["round_id"], attempt["round_id"])

        # Continuous same-method iteration is not a repeated attempt.
        continuous, continuous_meta = _repeated_attempts_for_round(
            round_id="08",
            round_index=7,
            methods_after=["OLS"],
            methods_before=["OLS"],
            methods_changed=False,
            current_state=state(0.9, ["OLS"]),
            earlier_states=earlier_states,
        )
        self.assertEqual(continuous, [])
        self.assertEqual(continuous_meta["candidate_count"], 0)

        # Returning to the same numeric result is excluded (rollback instead).
        same_result, same_meta = _repeated_attempts_for_round(
            round_id="03",
            round_index=2,
            methods_after=["OLS"],
            methods_before=["IV/2SLS"],
            methods_changed=True,
            current_state=state(0.6, ["OLS"]),
            earlier_states=[("01", 0, state(0.6, ["OLS"]))],
        )
        self.assertEqual(same_result, [])
        self.assertEqual(same_meta["candidate_count"], 0)

    def test_superseded_results_caps_exclusions_and_sample_fields(self) -> None:
        changes: list[dict[str, object]] = []
        for index in range(1, 11):
            changes.append(
                {
                    "path": "results/a.csv",
                    "row_key": "term=x",
                    "field": "coefficient",
                    "round_id": f"{index:02d}",
                    "round_index": index - 1,
                    "previous_round_id": f"{index - 1:02d}" if index > 1 else None,
                    "before": float(index - 1),
                    "after": float(index),
                    "before_text": str(index - 1),
                    "after_text": str(index),
                    "locator": "row=2",
                    "before_locator": "row=2",
                    "matching": "key",
                }
            )
        for path, field, values in (
            ("results/b.csv", "std_error", (0.1, 0.2, 0.3)),
            ("results/c.csv", "n_obs", (100.0, 90.0, 80.0)),
        ):
            for step in range(2):
                changes.append(
                    {
                        "path": path,
                        "row_key": "term=y",
                        "field": field,
                        "round_id": f"{step + 2:02d}",
                        "round_index": step + 1,
                        "previous_round_id": f"{step + 1:02d}",
                        "before": values[step],
                        "after": values[step + 1],
                        "before_text": str(values[step]),
                        "after_text": str(values[step + 1]),
                        "locator": "row=2",
                        "before_locator": "row=2",
                        "matching": "key",
                    }
                )
        for step in range(2):
            changes.append(
                {
                    "path": "results/d.csv",
                    "row_key": "stat=replications",
                    "field": "replications",
                    "round_id": f"{step + 2:02d}",
                    "round_index": step + 1,
                    "previous_round_id": f"{step + 1:02d}",
                    "before": 100.0 + step,
                    "after": 101.0 + step,
                    "before_text": str(100 + step),
                    "after_text": str(101 + step),
                    "locator": "row=2",
                    "before_locator": "row=2",
                    "matching": "key",
                }
            )
        records, meta = _build_superseded_results(
            changes, max_results=10, max_steps_per_key=4
        )
        self.assertEqual(meta["multi_change_keys"], 3)
        self.assertTrue(meta["per_key_truncated"])
        self.assertEqual(meta["per_key_truncated_keys"], 1)
        self.assertEqual(meta["omitted_per_key_records"], 6)
        self.assertFalse(meta["truncated"])
        self.assertNotIn("replications", {item["field"] for item in records})
        self.assertIn("n_obs", {item["field"] for item in records})
        self.assertEqual(len(records), 8)
        chain = [item for item in records if item["path"] == "results/a.csv"]
        self.assertEqual([item["change_index"] for item in chain], [7, 8, 9, 10])
        self.assertTrue(all(item["change_count"] == 10 for item in chain))
        self.assertTrue(all(item["chain_truncated"] for item in chain))
        self.assertTrue(all(item["omitted_change_count"] == 6 for item in chain))
        self.assertTrue(all(item["first_change_round_id"] == "01" for item in chain))
        self.assertTrue(all(item["latest_round_id"] == "10" for item in chain))
        self.assertEqual(chain[0]["previous_change_round_id"], "06")
        self.assertEqual(chain[0]["initial_value"], 0.0)
        self.assertIsNone(chain[0]["initial_round_id"])
        self.assertEqual([item["superseded"] for item in chain], [True, True, True, False])
        self.assertEqual(
            [item["superseded_by_round_id"] for item in chain],
            ["08", "09", "10", None],
        )

        capped, capped_meta = _build_superseded_results(
            changes, max_results=6, max_steps_per_key=4
        )
        self.assertEqual(len(capped), 6)
        self.assertTrue(capped_meta["truncated"])
        self.assertEqual(capped_meta["records_before_total_cap"], 8)
        self.assertEqual(capped_meta["kept"], 6)
        self.assertEqual(capped_meta["omitted_records"], 2)
        self.assertEqual(
            {item["path"] for item in capped},
            {"results/a.csv", "results/b.csv"},
        )
        self.assertNotIn(
            "results/c.csv", {item["path"] for item in capped}
        )
        # Results are returned in round order, not key-priority order.
        self.assertEqual(
            [item["round_id"] for item in capped],
            ["02", "03", "07", "08", "09", "10"],
        )

    def test_question_persistence_span_cap_and_per_round_objects(self) -> None:
        rounds: list[dict[str, object]] = []
        question_states: dict[str, dict[str, object]] = {}
        for index in range(30):
            rid = f"{index + 1:02d}"
            pair = index // 2
            rounds.append(
                {
                    "id": rid,
                    "view_available": True,
                    "methods_changed": index % 2 == 1,
                    "specification_changed": False,
                    "result_changed": False,
                    "numeric_changed": False,
                }
            )
            question_states[rid] = {
                "available": True,
                "detected": True,
                "content": (f"question-{pair}",),
                "title": f"Question {pair}",
                "excerpt": f"Question {pair}?",
                "path": "notes/research-log.md",
                "locator": "line=5",
                "source": "question_prose",
            }
        spans, per_round, meta = _question_persistence_spans(
            rounds, question_states, max_spans=12
        )
        self.assertEqual(meta["total_spans"], 15)
        self.assertEqual(meta["kept"], 12)
        self.assertTrue(meta["truncated"])
        self.assertEqual(meta["omitted"], 3)
        self.assertEqual(len(spans), 12)
        self.assertEqual(len(per_round), 15)
        self.assertEqual(spans[0]["stable_since_round_id"], "07")
        self.assertEqual(spans[0]["stable_through_round_id"], "08")
        self.assertEqual(spans[0]["stable_round_count"], 2)
        self.assertEqual(spans[0]["question_title"], "Question 3")
        self.assertEqual(spans[-1]["stable_through_round_id"], "30")
        self.assertEqual(per_round["02"]["stable_round_count"], 2)
        self.assertEqual(per_round["02"]["change_round_ids"], ["02"])
        self.assertEqual(per_round["30"]["stable_since_round_id"], "29")
        self.assertEqual(per_round["30"]["stable_round_count"], 2)
        self.assertNotIn("01", per_round)
        for round_id in ("02", "04", "06"):
            self.assertTrue(per_round[round_id]["methods_changed"])


class PublicProjectFalsePositiveTests(unittest.TestCase):
    """Regression cases exposed by the v0.0.15 public-repository runs."""

    def _history_from_views(
        self, label: str, rounds: dict[str, dict[str, str]]
    ) -> dict:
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
            history = build_round_history(
                audit=audit, round_evidence=metadata, observations=None
            )
            assert_history_narrative_consistent(self, history)
            return history

    def test_withdrawal_in_non_research_context_is_not_a_retraction(self) -> None:
        from roundweft.round_history import (
            _CONCLUSION_MENTION_RE,
            _CONCLUSION_PROSE_RE,
        )

        news = "Biden's withdrawal, the September debate, and the October whale trades"
        self.assertIsNone(_CONCLUSION_PROSE_RE.search(news))
        self.assertIsNone(_CONCLUSION_MENTION_RE.search("Biden's withdrawal from the race"))

        self.assertIsNotNone(_CONCLUSION_PROSE_RE.search("We withdraw our conclusion."))
        self.assertIsNotNone(
            _CONCLUSION_PROSE_RE.search("The paper was withdrawn by the journal.")
        )
        self.assertIsNotNone(
            _CONCLUSION_MENTION_RE.search("the conclusion we withdraw")
        )
        self.assertIsNotNone(_CONCLUSION_PROSE_RE.search("我们撤回此前结论。"))

        history = self._history_from_views(
            "withdrawal",
            {
                "01": {
                    "notes/research-log.md": (
                        "# Log\n\nThis round studies the 2024 election market.\n"
                    )
                },
                "02": {
                    "notes/research-log.md": (
                        "# Log\n\nThis round studies the 2024 election market.\n\n"
                        "The introduction now mentions Biden's withdrawal from the race.\n"
                    )
                },
            },
        )
        round_two = round_by_id(history, "02")
        self.assertFalse(round_two["conclusion_changed"])
        self.assertFalse(round_two["conclusion_candidate"])

    def test_logit_title_and_iter_call_are_not_method_or_replication_signals(self) -> None:
        from roundweft.round_history import (
            _REPLICATION_CODE_RE,
            _method_hits,
        )

        self.assertNotIn(
            "Logit",
            _method_hits('#@title ImageNet logit-to-class-name dictionary'),
        )
        self.assertNotIn("Logit", _method_hits("logits = model(x)"))
        self.assertIn("Logit", _method_hits("logit y x1 x2"))
        self.assertIn("Logit", _method_hits('"logit y x1 x2\\n",'))
        self.assertIn("Probit", _method_hits("probit y x1 x2"))

        self.assertIsNone(
            _REPLICATION_CODE_RE.search(
                "imgs = next(iter(ds_test.map(pp).batch(4)))['image']"
            )
        )
        self.assertIsNone(_REPLICATION_CODE_RE.search("iters = len(values)"))
        self.assertIsNotNone(_REPLICATION_CODE_RE.search("reps = 200"))
        self.assertIsNotNone(_REPLICATION_CODE_RE.search("n_iterations = 1000"))

    def test_notebook_title_and_progress_output_are_skipped(self) -> None:
        from roundweft.round_history import _is_notebook_non_code_line

        self.assertTrue(
            _is_notebook_non_code_line(
                '"#@title ImageNet logit-to-class-name dictionary"', "ipynb"
            )
        )
        self.assertTrue(
            _is_notebook_non_code_line(
                '"100%|##########| 10/10 [06:56<00:00, 4.17s/it]"', "ipynb"
            )
        )
        self.assertFalse(_is_notebook_non_code_line('"model.fit(X, y)"', "ipynb"))
        # Only notebook-like sources get this filter.
        self.assertFalse(_is_notebook_non_code_line("#@title header", "py"))

    def test_empty_baseline_methods_do_not_make_removal_a_rollback(self) -> None:
        history = self._history_from_views(
            "empty-baseline",
            {
                "01": {
                    "results/coefficients.csv": "term,coefficient\ntreatment,0.15\n",
                    "notes/research-log.md": "# Log\n\nRound 01.\n",
                },
                "02": {
                    "analysis/analysis.do": "logit y x1 x2\n",
                    "results/coefficients.csv": "term,coefficient\ntreatment,0.15\n",
                    "notes/research-log.md": "# Log\n\nRound 01.\n\nRound 02.\n",
                },
                "03": {
                    "results/coefficients.csv": "term,coefficient\ntreatment,0.15\n",
                    "notes/research-log.md": "# Log\n\nRound 01.\n\nRound 02.\n\nRound 03.\n",
                },
            },
        )
        round_two = round_by_id(history, "02")
        self.assertTrue(round_two["methods_changed"])
        round_three = round_by_id(history, "03")
        self.assertTrue(round_three["methods_changed"])
        self.assertEqual(round_three["methods_after"], [])
        self.assertFalse(round_three["rollback_candidate"])
        self.assertEqual(round_three["rollback_basis"], [])
        self.assertEqual(round_three["rollback_targets"], [])

    def test_numeric_identifier_column_is_used_as_row_key(self) -> None:
        history = self._history_from_views(
            "numeric-id",
            {
                "01": {
                    "results/scores.csv": (
                        "seqid,score\n1,0.10\n2,0.20\n3,0.30\n"
                    )
                },
                "02": {
                    "results/scores.csv": (
                        "seqid,score\n3,0.30\n1,0.10\n2,0.25\n"
                    )
                },
            },
        )
        round_two = round_by_id(history, "02")
        self.assertTrue(round_two["numeric_changed"])
        self.assertEqual(len(round_two["table_changes"]), 1)
        change = round_two["table_changes"][0]
        self.assertEqual(change["row_key"], "seqid=2")
        self.assertEqual(change["field"], "score")
        self.assertEqual((change["before"], change["after"]), (0.20, 0.25))
        self.assertEqual(change["matching"], "key")
        self.assertEqual(change["key_columns"], ["seqid"])
        self.assertEqual(change["locator"], "row=4")
        self.assertEqual(change["before_locator"], "row=3")

    def test_sample_dimension_in_composite_key_keeps_result_change_label(self) -> None:
        history = self._history_from_views(
            "composite-sample-dimension",
            {
                "01": {
                    "results/table.csv": (
                        "n_obs,t_eval,score\n500,1,0.10\n500,2,0.20\n"
                    )
                },
                "02": {
                    "results/table.csv": (
                        "n_obs,t_eval,score\n500,1,0.15\n500,2,0.20\n"
                    )
                },
            },
        )
        round_two = round_by_id(history, "02")
        self.assertTrue(round_two["result_changed"])
        self.assertFalse(round_two["sample_changed"])
        self.assertEqual(round_two["event_type"], "result_change")
        change = round_two["table_changes"][0]
        self.assertEqual(change["field"], "score")
        self.assertEqual(change["key_columns"], ["n_obs", "t_eval"])
        self.assertEqual(change["row_key"], "n_obs=500; t_eval=1")

        long_history = self._history_from_views(
            "long-sample-row",
            {
                "01": {
                    "results/summary.csv": "statistic,value\nn_obs,12480\nscore,0.30\n"
                },
                "02": {
                    "results/summary.csv": "statistic,value\nn_obs,10240\nscore,0.30\n"
                },
            },
        )
        long_round = round_by_id(long_history, "02")
        self.assertTrue(long_round["sample_changed"])
        self.assertFalse(long_round["result_changed"])
        self.assertEqual(long_round["event_type"], "sample_change")
        self.assertEqual(long_round["table_changes"][0]["row_key"], "statistic=n_obs")

    def test_truncated_wide_composite_keys_remain_distinct(self) -> None:
        from roundweft.round_history import _format_row_key

        header = [
            "dgp_type",
            "assignment_method",
            "control_group",
            "nuisance",
            "n_obs",
            "sensitivity_input",
            "r2_alpha_source",
            "g",
            "t_pre",
            "t_eval",
            "mcfadden_mean",
        ]
        key_columns = list(range(len(header) - 1))
        first = [
            "1", "simultaneous", "never_treated", "linear", "500",
            "a_very_long_sensitivity_input_label_that_forces_truncation",
            "0.8", "1", "0.5", "0.5", "0.1",
        ]
        second = list(first)
        second[9] = "0.52"
        first_key = _format_row_key(header, key_columns, first)
        second_key = _format_row_key(header, key_columns, second)
        self.assertNotEqual(first_key, second_key)
        self.assertLessEqual(len(first_key), 120)
        self.assertTrue(first_key.endswith("]"))
        self.assertTrue(first_key.startswith("dgp_type=1; assignment_method=simultaneous"))
        # Short keys keep their readable, hash-free form.
        self.assertEqual(
            _format_row_key(["term", "coefficient"], [0], ["treatment"]),
            "term=treatment",
        )


LIFECYCLE_DO = (
    "* OLS specification for the result lifecycle fixture\n"
    "regress y treated x1, robust\n"
)

LIFECYCLE_NOTES = (
    "# Research log\n\n"
    "## Research question\n"
    "Does participation in the training programme raise employment?\n\n"
    "## Notes\n"
    "Stable notes for the lifecycle fixture; only result tables change.\n"
)

LIFECYCLE_HEADER = "term,coefficient,std_error"


def lifecycle_table(rows: list[str], header: str = LIFECYCLE_HEADER) -> str:
    return header + "\n" + "\n".join(rows) + "\n"


def lifecycle_main(rows: list[str], header: str = LIFECYCLE_HEADER) -> str:
    return lifecycle_table(rows, header)


@unittest.skipUnless(HAS_GIT, "git is not available")
class ResultLifecycleTests(unittest.TestCase):
    """Result lifecycle: numeric transitions, rows/columns/files, restore.

    01  baseline: main and robustness tables with identical values;
    02  both tables change treatment coefficient 0.15 -> 0.20;
    03  main treatment coefficient becomes an empty cell;
    04  main coefficient returns from empty to 0.15 (earlier round 01 value);
        main x1 std_error becomes the missing marker NA;
    05  main adds the z2 row;
    06  main deletes the x1 row;
    07  main adds the p_value column (header change);
    08  main removes the p_value column (header change);
    09  robustness.csv is deleted;
    10  results/extra.csv is added;
    11  main treatment coefficient becomes the non-numeric text "pending".
    """

    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-result-lifecycle-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        project = root / "lifecycle-project"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "core.autocrlf", "false")
        git(project, "config", "core.eol", "lf")
        base_rows = ["treatment,0.15,0.04", "x1,0.02,0.01"]
        changed_rows = ["treatment,0.20,0.04", "x1,0.02,0.01"]
        specs = [
            ("Round 01: baseline", lifecycle_main(base_rows), lifecycle_table(base_rows), None),
            ("Round 02: coefficient rises", lifecycle_main(changed_rows), lifecycle_table(changed_rows), None),
            ("Round 03: coefficient becomes empty", lifecycle_main(["treatment,,0.04", "x1,0.02,0.01"]), lifecycle_table(changed_rows), None),
            ("Round 04: coefficient restored, std_error missing", lifecycle_main(["treatment,0.15,0.04", "x1,0.02,NA"]), lifecycle_table(changed_rows), None),
            ("Round 05: add z2 row", lifecycle_main(["treatment,0.15,0.04", "x1,0.02,NA", "z2,0.30,0.10"]), lifecycle_table(changed_rows), None),
            ("Round 06: delete x1 row", lifecycle_main(["treatment,0.15,0.04", "z2,0.30,0.10"]), lifecycle_table(changed_rows), None),
            (
                "Round 07: add p_value column",
                lifecycle_main(
                    ["treatment,0.15,0.04,0.03", "z2,0.30,0.10,0.02"],
                    LIFECYCLE_HEADER + ",p_value",
                ),
                lifecycle_table(changed_rows),
                None,
            ),
            (
                "Round 08: remove p_value column",
                lifecycle_main(["treatment,0.15,0.04", "z2,0.30,0.10"]),
                lifecycle_table(changed_rows),
                None,
            ),
            (
                "Round 09: delete robustness table",
                lifecycle_main(["treatment,0.15,0.04", "z2,0.30,0.10"]),
                None,
                None,
            ),
            (
                "Round 10: add extra table",
                lifecycle_main(["treatment,0.15,0.04", "z2,0.30,0.10"]),
                None,
                lifecycle_table(["treatment,0.25,0.06"]),
            ),
            (
                "Round 11: coefficient becomes non-numeric text",
                lifecycle_main(["treatment,pending,0.04", "z2,0.30,0.10"]),
                None,
                lifecycle_table(["treatment,0.25,0.06"]),
            ),
        ]
        results_dir = project / "results"
        for index, (_message, main_text, robustness_text, extra_text) in enumerate(specs, start=1):
            write_files(
                project,
                {
                    "analysis/analysis.do": LIFECYCLE_DO,
                    "notes/research-log.md": LIFECYCLE_NOTES,
                },
            )
            results_dir.mkdir(parents=True, exist_ok=True)
            (results_dir / "main.csv").write_bytes(main_text.encode("utf-8"))
            for name, text in (
                ("robustness.csv", robustness_text),
                ("extra.csv", extra_text),
            ):
                target = results_dir / name
                if text is None:
                    if target.exists():
                        target.unlink()
                else:
                    target.write_bytes(text.encode("utf-8"))
            git(project, "add", "-A")
            date = f"2026-05-{index:02d}T09:00:00+00:00"
            git(
                project,
                "commit",
                "-qm",
                _message,
                env_extra={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
            )
        cls.project = project
        cls.inference = infer_rounds(project)
        cls.audit = {
            "project": {"id": "proj-result-lifecycle", "title": "Result lifecycle fixture"},
            "envelope": {
                "id": "env-result-lifecycle",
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
        cls.round_evidence = build_round_evidence(
            project,
            cls.inference["rounds"],
            [
                "analysis/analysis.do",
                "notes/research-log.md",
                "results/main.csv",
                "results/robustness.csv",
                "results/extra.csv",
            ],
            root / "round-evidence",
            project_id="proj-result-lifecycle",
            envelope_id="env-result-lifecycle",
            envelope_version=1,
            snapshot_fingerprint="result-lifecycle-fingerprint",
        )
        cls.history = build_round_history(
            audit=cls.audit,
            round_evidence=cls.round_evidence,
            observations=None,
        )
        cls.html = render_round_history_html(cls.history)

    def test_numeric_removed_from_empty_and_restore(self) -> None:
        history = self.history
        json.dumps(history, ensure_ascii=False, allow_nan=False)
        self.assertEqual(len(history["rounds"]), 11)
        round_two = round_by_id(history, "02")
        self.assertEqual(round_two["result_lifecycle"]["counts_total"], {"numeric_modified": 2})
        round_three = round_by_id(history, "03")
        self.assertEqual(round_three["result_lifecycle"]["counts_total"], {"numeric_removed": 1})
        removed = round_three["result_lifecycle"]["events"][0]
        self.assertEqual(removed["type"], "numeric_removed")
        self.assertEqual(removed["path"], "results/main.csv")
        self.assertEqual(removed["row_key"], "term=treatment")
        self.assertEqual(removed["field"], "coefficient")
        self.assertEqual(removed["before"], 0.2)
        self.assertIsNone(removed["after"])
        self.assertEqual(removed["after_state"], "empty")
        self.assertIn("数据缺失", removed["note"])
        self.assertTrue(round_three["numeric_changed"])
        self.assertTrue(round_three["result_changed"])
        self.assertIn("数值转为空值", " ".join(round_three["narrative"]))
        self.assertNotIn("未检测到数值变化", " ".join(round_three["narrative"]))

        round_four = round_by_id(history, "04")
        self.assertEqual(
            round_four["result_lifecycle"]["counts_total"],
            {
                "numeric_removed": 1,
                "numeric_from_empty": 1,
                "historical_result_restored": 1,
            },
        )
        events = round_four["result_lifecycle"]["events"]
        restore = [item for item in events if item["type"] == "historical_result_restored"][0]
        self.assertEqual(restore["path"], "results/main.csv")
        self.assertEqual(restore["row_key"], "term=treatment")
        self.assertEqual(restore["field"], "coefficient")
        self.assertEqual(restore["after"], 0.15)
        self.assertEqual(restore["target_round_id"], "01")
        self.assertIn("候选", restore["note"])
        missing = [
            item
            for item in events
            if item["type"] == "numeric_removed" and item["field"] == "std_error"
        ][0]
        self.assertEqual(missing["after_state"], "missing")
        self.assertIn("数据缺失", missing["note"])
        self.assertIn("历史结果恢复", self.html)
        self.assertIn("空值恢复为有效值", self.html)

    def test_row_column_file_events(self) -> None:
        history = self.history
        round_five = round_by_id(history, "05")
        self.assertEqual(
            round_five["result_lifecycle"]["counts_total"],
            {"row_added": 1, "numeric_added": 1},
        )
        row_added = [
            item
            for item in round_five["result_lifecycle"]["events"]
            if item["type"] == "row_added"
        ][0]
        self.assertEqual(row_added["row_key"], "term=z2")
        self.assertEqual(row_added["numeric_value_count"], 2)
        self.assertTrue(round_five["result_changed"])
        self.assertIn("新增行中的数值", " ".join(round_five["narrative"]))

        round_six = round_by_id(history, "06")
        self.assertEqual(
            round_six["result_lifecycle"]["counts_total"],
            {"row_deleted": 1, "numeric_removed": 1},
        )
        row_deleted = [
            item
            for item in round_six["result_lifecycle"]["events"]
            if item["type"] == "row_deleted"
        ][0]
        self.assertEqual(row_deleted["row_key"], "term=x1")
        self.assertEqual(row_deleted["numeric_value_count"], 1)
        self.assertIn("随行删除的数值", " ".join(round_six["narrative"]))

        round_seven = round_by_id(history, "07")
        round_seven_tables = round_seven["result_lifecycle"]["tables"]
        main_seven = [item for item in round_seven_tables if item["path"] == "results/main.csv"][0]
        self.assertEqual(main_seven["status"], "header_changed")
        self.assertEqual(
            round_seven["result_lifecycle"]["counts_total"],
            {"column_added": 1, "numeric_added": 1},
        )
        column_added = [
            item
            for item in round_seven["result_lifecycle"]["events"]
            if item["type"] == "column_added"
        ][0]
        self.assertEqual(column_added["column"], "p_value")
        self.assertEqual(column_added["numeric_value_count"], 2)
        self.assertIn("新增列中的数值", " ".join(round_seven["narrative"]))

        round_eight = round_by_id(history, "08")
        self.assertEqual(
            round_eight["result_lifecycle"]["counts_total"],
            {"column_deleted": 1, "numeric_removed": 1},
        )
        column_deleted = [
            item
            for item in round_eight["result_lifecycle"]["events"]
            if item["type"] == "column_deleted"
        ][0]
        self.assertEqual(column_deleted["column"], "p_value")
        self.assertIn("随列删除的数值", " ".join(round_eight["narrative"]))

        round_nine = round_by_id(history, "09")
        self.assertEqual(
            round_nine["result_lifecycle"]["counts_total"],
            {"file_deleted": 1, "numeric_removed": 1},
        )
        file_deleted = [
            item
            for item in round_nine["result_lifecycle"]["events"]
            if item["type"] == "file_deleted"
        ][0]
        self.assertEqual(file_deleted["path"], "results/robustness.csv")
        self.assertEqual(file_deleted["numeric_value_count"], 4)
        self.assertTrue(file_deleted["parsed"])
        self.assertIn("随文件删除的数值", " ".join(round_nine["narrative"]))

        round_ten = round_by_id(history, "10")
        self.assertEqual(
            round_ten["result_lifecycle"]["counts_total"],
            {"file_added": 1, "numeric_added": 1},
        )
        self.assertEqual(
            [table["path"] for table in round_ten["new_tables"]],
            ["results/extra.csv"],
        )
        file_added = [
            item
            for item in round_ten["result_lifecycle"]["events"]
            if item["type"] == "file_added"
        ][0]
        self.assertEqual(file_added["path"], "results/extra.csv")
        self.assertEqual(file_added["numeric_value_count"], 2)
        self.assertIn("新增文件中的数值", " ".join(round_ten["narrative"]))
        html = self.html
        for label in (
            "新增行中的数值",
            "随行删除的数值",
            "新增列中的数值",
            "随列删除的数值",
            "随文件删除的数值",
            "新增文件中的数值",
        ):
            self.assertIn(label, html)

    def test_indeterminate_and_partial_status(self) -> None:
        history = self.history
        round_eleven = round_by_id(history, "11")
        lifecycle = round_eleven["result_lifecycle"]
        self.assertEqual(lifecycle["counts_total"], {"indeterminate": 1})
        self.assertEqual(lifecycle["status"], "partial")
        event = lifecycle["events"][0]
        self.assertEqual(event["type"], "indeterminate")
        self.assertEqual(event["before_text"], "0.15")
        self.assertEqual(event["after_text"], "pending")
        self.assertEqual(event["certainty"], "indeterminate")
        self.assertEqual(lifecycle["unresolved"][0]["status"], "parse_error")
        self.assertEqual(lifecycle["unresolved"][0]["reason"], "numeric_to_non_numeric")
        self.assertIn("无法判断", round_eleven["uncertainty_summary"])
        self.assertIn("result_lifecycle", round_eleven["event_basis"])
        self.assertIn("11", history["result_lifecycle"]["rounds_with_parse_errors"])
        self.assertIn("11", history["result_lifecycle"]["rounds_with_indeterminate"])

    def test_top_level_lifecycle_aggregate(self) -> None:
        history = self.history
        top = history["result_lifecycle"]
        self.assertEqual(top["counts_total"], {
            "numeric_added": 3,
            "numeric_modified": 2,
            "numeric_removed": 5,
            "numeric_from_empty": 1,
            "row_added": 1,
            "row_deleted": 1,
            "column_added": 1,
            "column_deleted": 1,
            "file_added": 1,
            "file_deleted": 1,
            "historical_result_restored": 1,
            "indeterminate": 1,
        })
        self.assertEqual(len(top["events"]), 19)
        self.assertEqual(top["events_omitted"], 0)
        self.assertEqual(top["rounds_without_views"], [])
        self.assertEqual(top["rounds_with_parse_errors"], ["11"])
        self.assertEqual(top["rounds_with_indeterminate"], ["11"])
        self.assertEqual(round_by_id(history, "01")["result_lifecycle"]["status"], "baseline")
        self.assertEqual(round_by_id(history, "02")["result_lifecycle"]["status"], "compared")
        self.assertTrue(round_by_id(history, "11")["lifecycle_changed"])
        limitations = " ".join(history["limitations"])
        self.assertIn("数据缺失", limitations)
        self.assertIn("材料不可用", limitations)
        self.assertIn("真实删除", limitations)
        self.assertIn("historical_result_restored", limitations)

    def test_lifecycle_html_and_key_change_items(self) -> None:
        html = self.html
        self.assertIn("结果生命周期（新增、修改、失效、删除与恢复）", html)
        self.assertIn('class="rh-lifecycle-table"', html)
        self.assertIn("结果行删除", html)
        self.assertIn("结果列删除", html)
        self.assertIn("结果文件删除", html)
        self.assertIn("历史结果恢复", html)
        self.assertIn("未解决项：解析失败、材料不可用与无法判断", html)
        self.assertIn("数值变为非数值文本", html)
        self.assertIn("各轮结果生命周期状态", html)
        round_eleven = round_by_id(self.history, "11")
        self.assertIn("结果生命周期", " ".join(round_eleven["narrative"]))
        self.assertIn("无法判断", round_eleven["uncertainty_summary"])
        # XSS-safe rendering: lifecycle values are HTML-escaped.
        crafted = copy.deepcopy(self.history)
        crafted["rounds"][2]["result_lifecycle"]["events"][0]["row_key"] = "<script>alert(1)</script>"
        crafted["result_lifecycle"]["events"][0]["row_key"] = "<script>alert(1)</script>"
        rendered = render_round_history_html(crafted)
        self.assertNotIn("<script>alert(1)</script>", rendered)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)

    def test_related_results_are_candidates_without_merging(self) -> None:
        history = self.history
        json.dumps(history, ensure_ascii=False, allow_nan=False)
        related = history["related_results"]
        groups = related["groups"]
        self.assertEqual(len(groups), 1)
        group = groups[0]
        self.assertEqual(group["round_id"], "02")
        self.assertEqual(group["previous_round_id"], "01")
        self.assertEqual(group["field"], "coefficient")
        self.assertEqual(group["before"], 0.15)
        self.assertEqual(group["after"], 0.2)
        self.assertEqual(
            group["paths"], ["results/main.csv", "results/robustness.csv"]
        )
        self.assertEqual(group["path_count"], 2)
        self.assertEqual(group["source_count"], 2)
        self.assertTrue(group["candidate"])
        self.assertFalse(group["long_format"])
        self.assertIn("独立实验", group["note"])
        self.assertIn("未确认同源", group["note"])
        self.assertEqual(
            sorted(source["row_key"] for source in group["sources"]),
            ["term=treatment", "term=treatment"],
        )
        # The original table_changes are neither merged nor removed.
        round_two = round_by_id(history, "02")
        self.assertEqual(len(round_two["table_changes"]), 2)
        self.assertEqual(
            sorted(change["path"] for change in round_two["table_changes"]),
            ["results/main.csv", "results/robustness.csv"],
        )
        self.assertEqual(len(round_two["related_result_groups"]), 1)
        self.assertEqual(round_by_id(history, "03")["related_result_groups"], [])
        limitations = " ".join(history["limitations"])
        self.assertIn("related_results", limitations)
        self.assertIn("未确认同源", limitations)
        html = self.html
        self.assertIn("跨文件关联结果（候选）", html)
        self.assertIn("候选，未确认同源", html)
        self.assertIn("全部来源（2）", html)
        self.assertIn("跨文件关联候选", html)
        self.assertIn("涉及 2 张结果表", html)


    def test_narrative_matches_extracted_evidence(self) -> None:
        assert_history_narrative_consistent(self, self.history)


@unittest.skipUnless(HAS_GIT, "git is not available")
class ResultLifecycleAvailabilityTests(unittest.TestCase):
    """Distinguish real deletion, parse failure and material unavailability."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-lifecycle-availability-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        project = root / "availability-project"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "core.autocrlf", "false")
        git(project, "config", "core.eol", "lf")
        write_files(
            project,
            {
                "analysis/analysis.do": LIFECYCLE_DO,
                "notes/research-log.md": LIFECYCLE_NOTES,
            },
        )
        (project / "results").mkdir(parents=True, exist_ok=True)
        (project / "results/a.csv").write_bytes(
            lifecycle_table(["treatment,1.0,0.1"]).encode("utf-8")
        )
        (project / "results/b.csv").write_bytes(
            lifecycle_table(["treatment,2.0,0.2"]).encode("utf-8")
        )
        (project / "results/broken.xlsx").write_bytes(b"not a zip workbook")
        git(project, "add", "-A")
        git(
            project,
            "commit",
            "-qm",
            "Round 01: baseline with unparsable workbook",
            env_extra={"GIT_AUTHOR_DATE": "2026-06-01T09:00:00+00:00", "GIT_COMMITTER_DATE": "2026-06-01T09:00:00+00:00"},
        )
        (project / "results/a.csv").write_bytes(
            lifecycle_table(["treatment,1.5,0.1"]).encode("utf-8")
        )
        (project / "results/b.csv").unlink()
        git(project, "add", "-A")
        git(
            project,
            "commit",
            "-qm",
            "Round 02: numeric change and table deletion",
            env_extra={"GIT_AUTHOR_DATE": "2026-06-02T09:00:00+00:00", "GIT_COMMITTER_DATE": "2026-06-02T09:00:00+00:00"},
        )
        write_files(project, {"docs/design.md": "Unselected design notes.\n"})
        git(project, "add", "-A")
        git(
            project,
            "commit",
            "-qm",
            "Round 03: unselected design note",
            env_extra={"GIT_AUTHOR_DATE": "2026-06-03T09:00:00+00:00", "GIT_COMMITTER_DATE": "2026-06-03T09:00:00+00:00"},
        )
        write_files(project, {"notes/research-log.md": LIFECYCLE_NOTES + "\nFollow-up note.\n"})
        git(project, "add", "-A")
        git(
            project,
            "commit",
            "-qm",
            "Round 04: view available again",
            env_extra={"GIT_AUTHOR_DATE": "2026-06-04T09:00:00+00:00", "GIT_COMMITTER_DATE": "2026-06-04T09:00:00+00:00"},
        )
        cls.project = project
        cls.audit = {
            "project": {"id": "proj-lifecycle-availability", "title": "Lifecycle availability fixture"},
            "envelope": {
                "id": "env-lifecycle-availability",
                "version": 1,
                "round_ids": ["01", "02", "03", "04"],
            },
            "claims": [],
            "rounds": [
                {
                    "id": rid,
                    "title": f"Round {rid}",
                    "summary": "Fixture audit summary (model interpretation).",
                    "claim_changes": [],
                }
                for rid in ("01", "02", "03", "04")
            ],
        }
        inference = infer_rounds(project)
        evidence = build_round_evidence(
            project,
            inference["rounds"],
            [
                "analysis/analysis.do",
                "notes/research-log.md",
                "results/a.csv",
                "results/b.csv",
                "results/broken.xlsx",
            ],
            root / "round-evidence",
            project_id="proj-lifecycle-availability",
            envelope_id="env-lifecycle-availability",
            envelope_version=1,
            snapshot_fingerprint="lifecycle-availability-fingerprint",
        )
        cls.round_evidence = copy.deepcopy(evidence)
        cls.round_evidence["rounds"]["03"]["available"] = False
        cls.round_evidence["rounds"]["03"]["reason"] = "material was not retained for this round"
        cls.history = build_round_history(
            audit=cls.audit,
            round_evidence=cls.round_evidence,
            observations=None,
        )
        cls.html = render_round_history_html(cls.history)

    def test_parse_failure_is_not_reported_as_deletion(self) -> None:
        history = self.history
        round_one = round_by_id(history, "01")
        unresolved = round_one["result_lifecycle"]["unresolved"]
        self.assertEqual(len(unresolved), 1)
        self.assertEqual(unresolved[0]["path"], "results/broken.xlsx")
        self.assertEqual(unresolved[0]["status"], "parse_error")
        self.assertEqual(round_one["result_lifecycle"]["counts_total"], {})
        round_two = round_by_id(history, "02")
        self.assertEqual(
            round_two["result_lifecycle"]["counts_total"],
            {"numeric_modified": 1, "file_deleted": 1, "numeric_removed": 1},
        )
        events = round_two["result_lifecycle"]["events"]
        self.assertEqual(
            [item["path"] for item in events if item["type"] == "file_deleted"],
            ["results/b.csv"],
        )
        self.assertFalse(
            any(item.get("path") == "results/broken.xlsx" for item in events)
        )
        self.assertIn("01", history["result_lifecycle"]["rounds_with_parse_errors"])
        self.assertNotIn("02", history["result_lifecycle"]["rounds_with_parse_errors"])

    def test_material_unavailability_is_not_real_deletion(self) -> None:
        history = self.history
        round_three = round_by_id(history, "03")
        self.assertFalse(round_three["view_available"])
        self.assertEqual(round_three["result_lifecycle"]["status"], "view_unavailable")
        self.assertEqual(round_three["result_lifecycle"]["events"], [])
        self.assertEqual(
            [item["status"] for item in round_three["result_lifecycle"]["unresolved"]],
            ["material_unavailable"],
        )
        round_four = round_by_id(history, "04")
        self.assertEqual(
            round_four["result_lifecycle"]["status"], "previous_view_unavailable"
        )
        self.assertEqual(round_four["result_lifecycle"]["events"], [])
        self.assertEqual(
            [item["status"] for item in round_four["result_lifecycle"]["unresolved"]],
            ["material_unavailable"],
        )
        self.assertEqual(history["result_lifecycle"]["rounds_without_views"], ["03", "04"])
        self.assertEqual(
            history["result_lifecycle"]["rounds_with_material_problems"], ["03", "04"]
        )
        self.assertEqual(
            sum(
                1
                for round_item in history["rounds"]
                for event in round_item["result_lifecycle"]["events"]
                if event["type"] == "file_deleted"
            ),
            1,
        )
        self.assertIn("material was not retained", " ".join(history["limitations"]))
        self.assertIn("未解决项：解析失败、材料不可用与无法判断", self.html)

    def test_narrative_matches_extracted_evidence(self) -> None:
        assert_history_narrative_consistent(self, self.history)


@unittest.skipUnless(HAS_GIT, "git is not available")
class FileRestorationTests(unittest.TestCase):
    """Byte-identical code and protocol restorations are separate candidates.

    01  OLS code, protocol fdr_threshold 0.05, stable docs;
    02  IV code, protocol 0.10, docs changed;
    03  code and protocol return to round 01 content; docs also revert;
    04  unchanged.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-restoration-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        project = root / "restoration-project"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "core.autocrlf", "false")
        git(project, "config", "core.eol", "lf")
        protocol_one = "# Analysis plan\n\n```\nfdr_threshold: 0.05\n```\n"
        protocol_two = "# Analysis plan\n\n```\nfdr_threshold: 0.10\n```\n"
        specs = [
            ("Round 01: baseline", DEPTH_OLS_DO, protocol_one, "Docs version one.\n"),
            ("Round 02: switch to IV and raise threshold", DEPTH_IV_DO, protocol_two, "Docs version two.\n"),
            ("Round 03: restore code, protocol and docs", DEPTH_OLS_DO, protocol_one, "Docs version one.\n"),
            ("Round 04: docs note updated", DEPTH_OLS_DO, protocol_one, "Docs version three.\n"),
        ]
        for index, (message, code, protocol, docs) in enumerate(specs, start=1):
            write_files(
                project,
                {
                    "analysis/analysis.do": code,
                    "protocol/analysis_plan.md": protocol,
                    "README.md": docs,
                    "notes/research-log.md": LIFECYCLE_NOTES,
                    "results/table.csv": lifecycle_table(["treatment,0.15,0.04"]),
                },
            )
            git(project, "add", "-A")
            date = f"2026-07-0{index}T09:00:00+00:00"
            git(
                project,
                "commit",
                "-qm",
                message,
                env_extra={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
            )
        cls.audit = {
            "project": {"id": "proj-restoration", "title": "Restoration fixture"},
            "envelope": {
                "id": "env-restoration",
                "version": 1,
                "round_ids": ["01", "02", "03", "04"],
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
                "README.md",
                "analysis/analysis.do",
                "notes/research-log.md",
                "protocol/analysis_plan.md",
                "results/table.csv",
            ],
            root / "round-evidence",
            project_id="proj-restoration",
            envelope_id="env-restoration",
            envelope_version=1,
            snapshot_fingerprint="restoration-fingerprint",
        )
        cls.history = build_round_history(
            audit=cls.audit,
            round_evidence=cls.round_evidence,
            observations=None,
        )
        cls.html = render_round_history_html(cls.history)

    def test_restored_files_are_code_and_protocol_only(self) -> None:
        history = self.history
        json.dumps(history, ensure_ascii=False, allow_nan=False)
        self.assertEqual(round_by_id(history, "01")["restored_files"], [])
        self.assertEqual(round_by_id(history, "02")["restored_files"], [])
        round_three = round_by_id(history, "03")
        restored = round_three["restored_files"]
        self.assertEqual(
            [(item["path"], item["kind"]) for item in restored],
            [
                ("analysis/analysis.do", "code"),
                ("protocol/analysis_plan.md", "protocol"),
            ],
        )
        self.assertTrue(all(item["target_round_id"] == "01" for item in restored))
        self.assertTrue(all(item["matching_round_ids"] == ["01"] for item in restored))
        self.assertTrue(all(item["locator"] == "whole file" for item in restored))
        self.assertFalse(any(item["path"] == "README.md" for item in restored))
        self.assertEqual(len(history["restored_files"]), 2)
        self.assertEqual(round_by_id(history, "04")["restored_files"], [])
        # Method changes are not suppressed: code restoration is an additional
        # byte-level candidate, not a replacement for method analysis.
        self.assertTrue(round_three["methods_changed"])
        self.assertTrue(round_three["method_changes"])
        self.assertIn("文件字节级恢复候选", " ".join(round_three["narrative"]))
        self.assertIn("restored_files", " ".join(history["limitations"]))

    def test_restoration_rendering(self) -> None:
        html = self.html
        self.assertIn("文件恢复候选（字节级）", html)
        self.assertIn("恢复候选 2", html)
        self.assertIn("analysis/analysis.do", html)
        self.assertIn("protocol/analysis_plan.md", html)
        self.assertIn("代码/配置", html)
        self.assertIn("方案文件", html)
        self.assertIn("回到更早轮次", html)
        # The README restoration is not presented as a research event.
        card_three = html.split('id="rh-card-03"', 1)[1].split("</article>", 1)[0]
        self.assertIn("文件恢复候选", card_three)
        self.assertNotIn("README.md</code> 回到第", card_three)


MODEL_HISTORY_BASE = """\
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression

SEED = 23
primary = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.06, random_state=SEED)
baseline = LogisticRegression(C=1.0, max_iter=1000, random_state=SEED)
model = primary
model.fit(train_x, train_y)
risk = model.predict_proba(test_x)
"""


@unittest.skipUnless(HAS_GIT, "git is not available")
class PythonModelHistoryTests(unittest.TestCase):
    """Python AST model tracking is integrated into the research history."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-model-history-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        project = root / "model-history-project"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "core.autocrlf", "false")
        git(project, "config", "core.eol", "lf")
        changed = MODEL_HISTORY_BASE.replace("max_depth=3", "max_depth=5").replace(
            "learning_rate=0.06", "learning_rate=0.04"
        )
        svc = MODEL_HISTORY_BASE.replace(
            "from sklearn.ensemble import HistGradientBoostingClassifier",
            "from sklearn.svm import SVC",
        ).replace(
            "primary = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.06, random_state=SEED)",
            "primary = SVC(probability=True, C=2.0, random_state=SEED)",
        )
        call_baseline = svc.replace(
            "risk = model.predict_proba(test_x)",
            "risk = baseline.predict_proba(test_x)",
        )
        call_model_again = svc.replace(
            "risk = model.predict_proba(test_x)",
            "risk = model.predict_proba(test_x)  # promoted model restored",
        )
        specs = [
            ("Round 01: baseline HistGradientBoosting", MODEL_HISTORY_BASE),
            ("Round 02: tune HistGradientBoosting", changed),
            ("Round 03: replace primary with SVC", svc),
            ("Round 04: predict with baseline", call_baseline),
            ("Round 05: predict with primary alias", call_model_again),
        ]
        for index, (message, code) in enumerate(specs, start=1):
            write_files(
                project,
                {
                    "analysis/train.py": code,
                    "notes/research-log.md": LIFECYCLE_NOTES,
                    "results/scores.csv": lifecycle_table(["treatment,0.15,0.04"]),
                },
            )
            git(project, "add", "-A")
            date = f"2026-08-0{index}T09:00:00+00:00"
            git(
                project,
                "commit",
                "-qm",
                message,
                env_extra={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
            )
        cls.audit = {
            "project": {"id": "proj-model-history", "title": "Model history fixture"},
            "envelope": {
                "id": "env-model-history",
                "version": 1,
                "round_ids": ["01", "02", "03", "04", "05"],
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
                "analysis/train.py",
                "notes/research-log.md",
                "results/scores.csv",
            ],
            root / "round-evidence",
            project_id="proj-model-history",
            envelope_id="env-model-history",
            envelope_version=1,
            snapshot_fingerprint="model-history-fingerprint",
        )
        cls.history = build_round_history(
            audit=cls.audit,
            round_evidence=cls.round_evidence,
            observations=None,
        )
        cls.html = render_round_history_html(cls.history)

    def test_inventory_and_static_execution_boundary(self) -> None:
        history = self.history
        json.dumps(history, ensure_ascii=False, allow_nan=False)
        baseline = round_by_id(history, "01")
        analysis = baseline["model_analysis"]
        self.assertTrue(analysis["files_analyzed"] >= 1)
        self.assertEqual(
            sorted(item["class"] for item in analysis["defined_models"]),
            ["HistGradientBoostingClassifier", "LogisticRegression"],
        )
        self.assertEqual(
            [item["class"] for item in analysis["called_models"]],
            ["HistGradientBoostingClassifier"],
        )
        self.assertEqual(len(analysis["training_calls"]), 1)
        self.assertEqual(len(analysis["prediction_calls"]), 1)
        self.assertFalse(analysis["execution"]["confirmed"])
        self.assertEqual(analysis["execution"]["reason"], "static_analysis_only")
        self.assertEqual(baseline["model_changes"], [])
        self.assertFalse(baseline["model_changed"])
        tracking = history["model_tracking"]
        self.assertEqual(tracking["version"], "0.1")
        self.assertFalse(tracking["execution"]["confirmed"])
        self.assertEqual(
            tracking["counts"],
            {
                "model_call_changed": 2,
                "model_definition_changed": 1,
                "model_replaced": 1,
            },
        )
        self.assertEqual(len(tracking["events"]), 4)
        self.assertEqual(tracking["rounds_with_events"], ["02", "03", "04", "05"])

    def test_definition_replacement_and_call_changes(self) -> None:
        history = self.history
        round_two = round_by_id(history, "02")
        self.assertEqual(
            [event["type"] for event in round_two["model_changes"]],
            ["model_definition_changed"],
        )
        definition = round_two["model_changes"][0]
        self.assertEqual(definition["model"], "HistGradientBoostingClassifier")
        self.assertEqual(
            sorted(item["parameter"] for item in definition["changed_params"]),
            ["learning_rate", "max_depth"],
        )
        round_three = round_by_id(history, "03")
        self.assertEqual(
            [event["type"] for event in round_three["model_changes"]],
            ["model_replaced"],
        )
        replacement = round_three["model_changes"][0]
        self.assertEqual(replacement["model"], "SVC")
        self.assertEqual(
            replacement["previous_model"], "HistGradientBoostingClassifier"
        )
        self.assertEqual(
            sorted(item["call"] for item in round_three["model_analysis"]["suppressed_call_changes"]),
            ["fit", "predict"],
        )
        round_four = round_by_id(history, "04")
        self.assertEqual(
            [event["type"] for event in round_four["model_changes"]],
            ["model_call_changed"],
        )
        call = round_four["model_changes"][0]
        self.assertEqual(call["call"], "predict")
        self.assertEqual(call["model"], "LogisticRegression")
        self.assertEqual(call["previous_model"], "SVC")
        round_five = round_by_id(history, "05")
        self.assertEqual(
            [event["type"] for event in round_five["model_changes"]],
            ["model_call_changed"],
        )
        self.assertEqual(
            round_five["model_changes"][0]["model"],
            "SVC",
        )
        for rid in ("02", "03", "04", "05"):
            round_item = round_by_id(history, rid)
            self.assertTrue(round_item["model_changed"])
            self.assertIn("model_static_analysis", round_item["event_basis"])
            self.assertIn("模型", " ".join(round_item["narrative"]))
            self.assertIn(
                "execution.confirmed=False",
                " ".join(round_item["uncertainty_details"]),
            )

    def test_model_rendering(self) -> None:
        html = self.html
        self.assertIn("模型与调用（Python AST 静态分析）", html)
        self.assertIn("已定义模型（静态）", html)
        self.assertIn("被调用模型（静态）", html)
        self.assertIn("已执行：未确认（静态分析）", html)
        self.assertIn("模型替换", html)
        self.assertIn("模型定义调整", html)
        self.assertIn("模型调用变化", html)
        self.assertIn("HistGradientBoostingClassifier", html)
        card_three = html.split('id="rh-card-03"', 1)[1].split("</article>", 1)[0]
        self.assertIn("模型静态分析", card_three)
        self.assertIn("不能证明已执行", card_three)

    def test_narrative_matches_extracted_evidence(self) -> None:
        assert_history_narrative_consistent(self, self.history)


@unittest.skipUnless(HAS_GIT, "git is not available")
class ColumnReorderTests(unittest.TestCase):
    """Pure column reorders are aligned by column name before comparison."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-column-reorder-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        project = root / "column-reorder-project"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "core.autocrlf", "false")
        git(project, "config", "core.eol", "lf")
        specs = [
            ("Round 01: baseline", "metric,value\n" "auc,0.70\n" "f1,0.80\n"),
            (
                "Round 02: reorder columns and change AUC",
                "value,metric\n" "0.56,auc\n" "0.80,f1\n",
            ),
            (
                "Round 03: add a column, making comparison incomplete",
                "value,metric,note\n" "0.56,auc,revised\n" "0.80,f1,stable\n",
            ),
        ]
        for index, (message, table) in enumerate(specs, start=1):
            write_files(
                project,
                {
                    "analysis/analysis.do": LIFECYCLE_DO,
                    "notes/research-log.md": LIFECYCLE_NOTES,
                    "results/table.csv": table,
                },
            )
            git(project, "add", "-A")
            date = f"2026-09-0{index}T09:00:00+00:00"
            git(
                project,
                "commit",
                "-qm",
                message,
                env_extra={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
            )
        cls.audit = {
            "project": {"id": "proj-column-reorder", "title": "Column reorder fixture"},
            "envelope": {
                "id": "env-column-reorder",
                "version": 1,
                "round_ids": ["01", "02", "03"],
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
                "results/table.csv",
            ],
            root / "round-evidence",
            project_id="proj-column-reorder",
            envelope_id="env-column-reorder",
            envelope_version=1,
            snapshot_fingerprint="column-reorder-fingerprint",
        )
        cls.history = build_round_history(
            audit=cls.audit,
            round_evidence=cls.round_evidence,
            observations=None,
        )
        cls.html = render_round_history_html(cls.history)

    def test_reorder_is_realigned_by_column_name(self) -> None:
        history = self.history
        json.dumps(history, ensure_ascii=False, allow_nan=False)
        round_two = round_by_id(history, "02")
        self.assertEqual(len(round_two["table_changes"]), 1)
        change = round_two["table_changes"][0]
        self.assertEqual(change["field"], "value")
        self.assertEqual(change["row_key"], "metric=auc")
        self.assertEqual(change["before"], 0.7)
        self.assertEqual(change["after"], 0.56)
        self.assertTrue(round_two["numeric_changed"])
        self.assertTrue(round_two["result_changed"])
        self.assertIn("0.56", " ".join(round_two["narrative"]))
        self.assertNotIn("未检测到数值变化", " ".join(round_two["narrative"]))
        lifecycle = round_two["result_lifecycle"]
        self.assertEqual(lifecycle["counts_total"], {"numeric_modified": 1})
        main_table = [
            item
            for item in lifecycle["tables"]
            if item["path"] == "results/table.csv"
        ][0]
        self.assertEqual(main_table["status"], "reordered_compared")
        self.assertTrue(main_table["column_order_changed"])
        self.assertFalse(main_table["comparison_incomplete"])
        self.assertNotIn("column_added", lifecycle["counts_total"])
        self.assertNotIn("column_deleted", lifecycle["counts_total"])
        self.assertIn(
            "列顺序发生变化，已按列名重新对齐后比较数值",
            " ".join(round_two["uncertainty_details"]),
        )
        self.assertIn("0.56", self.html)

    def test_non_reorder_header_change_is_marked_incomplete(self) -> None:
        history = self.history
        round_three = round_by_id(history, "03")
        self.assertEqual(round_three["table_changes"], [])
        lifecycle = round_three["result_lifecycle"]
        main_table = [
            item
            for item in lifecycle["tables"]
            if item["path"] == "results/table.csv"
        ][0]
        self.assertEqual(main_table["status"], "header_changed")
        self.assertTrue(main_table["comparison_incomplete"])
        unresolved = lifecycle["unresolved"]
        self.assertTrue(
            any(
                item.get("status") == "comparison_incomplete"
                and item.get("reason") == "header_changed"
                for item in unresolved
            )
        )
        self.assertIn("comparison_incomplete", json.dumps(lifecycle, ensure_ascii=False))
        top = history["result_lifecycle"]
        self.assertIn("03", top["rounds_with_incomplete_comparisons"])
        self.assertIn("含比较未完成 1 轮", self.html)
        self.assertIn("比较未完成", self.html)

    def test_narrative_matches_extracted_evidence(self) -> None:
        assert_history_narrative_consistent(self, self.history)


if __name__ == "__main__":
    unittest.main()
