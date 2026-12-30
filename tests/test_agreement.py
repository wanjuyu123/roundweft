"""Tests for descriptive agreement comparison across independent audits."""

from __future__ import annotations

import copy
import json
import unittest

from roundweft.agreement import (
    PAIRWISE_KEYS,
    UNANIMITY_KEYS,
    AgreementError,
    compare_audits,
)
from roundweft.schema import validate_dataset
from roundweft.scaffold import build_initial_dataset

THREADS = [
    {"id": "T1", "name": "Main thread"},
    {"id": "T2", "name": "Secondary thread"},
    {"id": "T3", "name": "Exploratory thread"},
]
NOTES_REF = {"path": "notes/round-01.md", "locator": "whole file"}
RESULTS_REF = {"path": "results.csv", "locator": "whole file"}
DEFAULT_EVIDENCE = [NOTES_REF]


def introduced_change(
    claim_id: str,
    *,
    thread_id: str = "T1",
    after_evidence: str = "suggestive",
    after_scope: str | None = None,
    after_maturity: str = "provisional",
    before_evidence: str = "untested",
    note: str = "Recorded for the agreement test.",
    evidence_refs: list[dict[str, str]] | None = None,
) -> dict:
    """Build a schema-valid introduced claim change for one round."""
    return {
        "claim_id": claim_id,
        "change": "introduced",
        "before": {
            "evidence": before_evidence,
            "scope": "Not yet stated.",
            "disposition": "proposed",
            "maturity": "unassessed",
        },
        "after": {
            "evidence": after_evidence,
            "scope": after_scope or f"Scope for {claim_id}.",
            "disposition": "proposed",
            "maturity": after_maturity,
        },
        "note": note,
        "evidence_refs": copy.deepcopy(
            DEFAULT_EVIDENCE if evidence_refs is None else evidence_refs
        ),
        "_thread_id": thread_id,
    }


def make_audit(
    round_specs: list[dict],
    *,
    project_id: str = "demo",
    project_title: str = "Demo",
    envelope_id: str = "env-a",
    envelope_version: int = 1,
) -> dict:
    """Build a complete, validated audit record from compact round specs.

    Each round spec needs ``id`` and ``primary``.  Optional keys are ``effects``
    (defaults to ``[primary]``), ``threads`` (defaults to ``["T1"]``),
    ``evidence`` (defaults to the notes file), ``claims`` (defaults to one
    introduced claim for the round), ``title``, ``summary`` and
    ``claim_statement``.  Claim-change specs are built with
    :func:`introduced_change`; its private ``_thread_id`` selects the claim's
    owning thread and is stripped before validation.
    """
    claims: list[dict] = []
    claimed: set[str] = set()
    rounds: list[dict] = []
    for spec in round_specs:
        round_id = spec["id"]
        round_threads = list(spec.get("threads", ["T1"]))
        if "claims" in spec:
            change_specs = spec["claims"]
        else:
            change_specs = [
                introduced_change(f"C-{round_id}", thread_id=round_threads[0])
            ]
        changes = []
        for change_spec in change_specs:
            change = copy.deepcopy(change_spec)
            claim_thread = change.pop("_thread_id", round_threads[0])
            claim_id = change["claim_id"]
            if claim_id not in claimed:
                claimed.add(claim_id)
                claims.append(
                    {
                        "id": claim_id,
                        "thread_id": claim_thread,
                        "statement": spec.get(
                            "claim_statement", f"Claim {claim_id} statement."
                        ),
                    }
                )
            changes.append(change)
        primary = spec["primary"]
        rounds.append(
            {
                "id": round_id,
                "title": spec.get("title", f"Round {round_id} title"),
                "summary": spec.get("summary", f"Round {round_id} summary."),
                "primary_effect": primary,
                "effects": list(spec.get("effects", [primary])),
                "thread_ids": round_threads,
                "evidence_refs": copy.deepcopy(
                    spec.get("evidence", DEFAULT_EVIDENCE)
                ),
                "claim_changes": changes,
            }
        )

    data = build_initial_dataset(
        project_id,
        project_title,
        round_ids=[spec["id"] for spec in round_specs],
        envelope_id=envelope_id,
    )
    data["envelope"]["version"] = envelope_version
    data["threads"] = copy.deepcopy(THREADS)
    data["claims"] = claims
    data["rounds"] = rounds
    errors = validate_dataset(data)
    if errors:
        raise AssertionError(f"test helper built an invalid audit: {errors}")
    return data


def first_reading() -> dict:
    return make_audit(
        [
            {"id": "01", "primary": "expand"},
            {"id": "02", "primary": "maintain", "effects": ["maintain"]},
        ]
    )


def second_reading() -> dict:
    return make_audit(
        [
            {"id": "01", "primary": "maintain", "effects": ["maintain"]},
            {"id": "02", "primary": "maintain", "effects": ["maintain"]},
        ]
    )


class UnanimousAgreementTests(unittest.TestCase):
    def test_identical_audits_are_fully_unanimous(self):
        audit = first_reading()
        untouched = copy.deepcopy(audit)
        report = compare_audits([audit, copy.deepcopy(audit)])

        self.assertEqual(audit, untouched)
        self.assertEqual(report["report_version"], "0.1")
        self.assertEqual(report["tool"], "roundweft")
        self.assertEqual(report["report"], "audit-agreement")
        self.assertEqual(report["project_id"], "demo")
        self.assertEqual(report["project_title"], "Demo")
        self.assertEqual(report["envelope"], {"id": "env-a", "version": 1})
        self.assertEqual(report["round_ids"], ["01", "02"])
        self.assertEqual(report["run_count"], 2)
        self.assertEqual(report["round_count"], 2)
        self.assertEqual(report["runs"], [{"run": 0}, {"run": 1}])
        self.assertEqual(report["disagreement_rounds"], [])

        summary = report["summary"]
        self.assertEqual(summary["run_count"], 2)
        self.assertEqual(summary["round_count"], 2)
        self.assertEqual(summary["pair_count"], 2)
        self.assertEqual(
            summary["unanimous_counts"], {key: 2 for key in UNANIMITY_KEYS}
        )
        self.assertEqual(
            summary["unanimous_rates"], {key: 1.0 for key in UNANIMITY_KEYS}
        )
        self.assertEqual(set(summary["pairwise_means"]), set(PAIRWISE_KEYS))
        for key in PAIRWISE_KEYS:
            self.assertEqual(summary["pairwise_means"][key], 1.0, key)

        self.assertEqual(len(report["per_round"]), 2)
        for entry in report["per_round"]:
            self.assertEqual(
                entry["unanimous"], {key: True for key in UNANIMITY_KEYS}
            )
            self.assertEqual(entry["pairwise"]["pair_count"], 1)
            for key in PAIRWISE_KEYS:
                self.assertEqual(entry["pairwise"][key], 1.0, key)
            self.assertEqual([run["run"] for run in entry["runs"]], [0, 1])

        first_round = report["per_round"][0]
        run0 = first_round["runs"][0]
        self.assertEqual(
            run0["label"],
            {
                "primary_effect": "expand",
                "effects": ["expand"],
                "thread_ids": ["T1"],
            },
        )
        self.assertEqual(run0["evidence_refs"], [NOTES_REF])
        self.assertEqual(
            set(run0["claim_changes"][0]), {"claim_id", "change", "before", "after"}
        )
        self.assertEqual(run0["claim_changes"][0]["claim_id"], "C-01")
        self.assertEqual(
            report["per_round"][1]["runs"][0]["label"]["primary_effect"], "maintain"
        )
        self.assertEqual(
            run0["claim_changes"][0]["after"]["scope"], "Scope for C-01."
        )

        # JSON-safe: a round trip must reproduce the report unchanged.
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_empty_claim_change_sets_agree_within_a_round(self):
        spec = [
            {"id": "01", "primary": "expand"},
            {
                "id": "02",
                "primary": "maintain",
                "effects": ["maintain"],
                "claims": [],
            },
        ]
        report = compare_audits([make_audit(spec), make_audit(spec)])
        entry = report["per_round"][1]
        self.assertEqual(entry["runs"][0]["claim_changes"], [])
        self.assertEqual(entry["runs"][1]["claim_changes"], [])
        self.assertTrue(entry["unanimous"]["claim_changes"])
        self.assertEqual(entry["pairwise"]["claims_exact_match"], 1.0)
        self.assertEqual(entry["pairwise"]["claims_jaccard"], 1.0)
        self.assertEqual(report["summary"]["unanimous_counts"]["claim_changes"], 2)


class ThreeRunAgreementTests(unittest.TestCase):
    def test_three_runs_expose_disagreement_without_consensus(self):
        report = compare_audits(
            [first_reading(), second_reading(), first_reading()]
        )

        self.assertEqual(report["run_count"], 3)
        self.assertEqual(report["round_count"], 2)
        self.assertEqual(report["runs"], [{"run": 0}, {"run": 1}, {"run": 2}])
        self.assertEqual(report["disagreement_rounds"], ["01"])

        summary = report["summary"]
        self.assertEqual(summary["pair_count"], 6)
        self.assertEqual(
            summary["unanimous_counts"],
            {
                "primary": 1,
                "effects": 1,
                "threads": 2,
                "claim_changes": 2,
                "evidence": 2,
            },
        )
        self.assertEqual(
            summary["unanimous_rates"],
            {
                "primary": 0.5,
                "effects": 0.5,
                "threads": 1.0,
                "claim_changes": 1.0,
                "evidence": 1.0,
            },
        )
        means = summary["pairwise_means"]
        self.assertAlmostEqual(means["primary_match"], 2 / 3)
        self.assertAlmostEqual(means["effects_exact_match"], 2 / 3)
        self.assertAlmostEqual(means["effects_jaccard"], 2 / 3)
        self.assertEqual(means["threads_exact_match"], 1.0)
        self.assertEqual(means["threads_jaccard"], 1.0)
        self.assertEqual(means["claims_exact_match"], 1.0)
        self.assertEqual(means["claims_jaccard"], 1.0)
        self.assertEqual(means["evidence_exact_match"], 1.0)
        self.assertEqual(means["evidence_jaccard"], 1.0)

        disagreeing = report["per_round"][0]
        self.assertEqual(
            disagreeing["unanimous"],
            {
                "primary": False,
                "effects": False,
                "threads": True,
                "claim_changes": True,
                "evidence": True,
            },
        )
        self.assertEqual(disagreeing["pairwise"]["pair_count"], 3)
        self.assertAlmostEqual(disagreeing["pairwise"]["primary_match"], 1 / 3)
        self.assertAlmostEqual(disagreeing["pairwise"]["effects_exact_match"], 1 / 3)
        self.assertAlmostEqual(disagreeing["pairwise"]["effects_jaccard"], 1 / 3)
        self.assertEqual(disagreeing["pairwise"]["threads_exact_match"], 1.0)
        self.assertEqual(disagreeing["pairwise"]["claims_exact_match"], 1.0)
        self.assertEqual(disagreeing["pairwise"]["evidence_exact_match"], 1.0)

        # All three runs remain inspectable; the two matching runs are not
        # collapsed into a chosen or majority label.
        self.assertEqual(
            [run["label"]["primary_effect"] for run in disagreeing["runs"]],
            ["expand", "maintain", "expand"],
        )
        self.assertEqual([run["run"] for run in disagreeing["runs"]], [0, 1, 2])
        for run in disagreeing["runs"]:
            self.assertEqual(
                set(run), {"run", "label", "claim_changes", "evidence_refs"}
            )
        self.assertEqual(
            [run["label"]["primary_effect"] for run in report["per_round"][1]["runs"]],
            ["maintain", "maintain", "maintain"],
        )

        serialized = json.dumps(report).lower()
        for word in (
            "consensus",
            "majority",
            "vote",
            "progress",
            "truth",
            "winner",
            "selected",
        ):
            self.assertNotIn(word, serialized)

    def test_all_five_dimensions_can_disagree_in_three_runs(self):
        round_one_run0 = {
            "id": "01",
            "primary": "expand",
            "threads": ["T1"],
            "claims": [
                introduced_change(
                    "C-A", after_scope="Scope A.", evidence_refs=[NOTES_REF]
                )
            ],
            "evidence": [NOTES_REF],
        }
        round_one_run1 = {
            "id": "01",
            "primary": "maintain",
            "effects": ["maintain"],
            "threads": ["T1", "T2"],
            "claims": [
                introduced_change(
                    "C-B",
                    thread_id="T2",
                    after_evidence="insufficient",
                    after_scope="Scope B.",
                    after_maturity="unassessed",
                    evidence_refs=[RESULTS_REF],
                )
            ],
            "evidence": [NOTES_REF, RESULTS_REF],
        }
        round_one_run2 = {
            "id": "01",
            "primary": "unclear",
            "effects": ["unclear"],
            "threads": ["T2"],
            "claims": [
                introduced_change(
                    "C-C",
                    thread_id="T2",
                    after_evidence="mixed",
                    after_scope="Scope C.",
                    evidence_refs=[NOTES_REF],
                )
            ],
            "evidence": [],
        }
        agreeing_round = {
            "id": "02",
            "primary": "maintain",
            "effects": ["maintain"],
        }
        report = compare_audits(
            [
                make_audit([round_one_run0, agreeing_round]),
                make_audit([round_one_run1, agreeing_round]),
                make_audit([round_one_run2, agreeing_round]),
            ]
        )

        summary = report["summary"]
        self.assertEqual(summary["pair_count"], 6)
        self.assertEqual(
            summary["unanimous_counts"], {key: 1 for key in UNANIMITY_KEYS}
        )
        self.assertEqual(
            summary["unanimous_rates"], {key: 0.5 for key in UNANIMITY_KEYS}
        )
        means = summary["pairwise_means"]
        self.assertEqual(means["primary_match"], 0.5)
        self.assertEqual(means["effects_exact_match"], 0.5)
        self.assertEqual(means["effects_jaccard"], 0.5)
        self.assertEqual(means["threads_exact_match"], 0.5)
        self.assertAlmostEqual(means["threads_jaccard"], 2 / 3)
        self.assertEqual(means["claims_exact_match"], 0.5)
        self.assertEqual(means["claims_jaccard"], 0.5)
        self.assertEqual(means["evidence_exact_match"], 0.5)
        self.assertAlmostEqual(means["evidence_jaccard"], 7 / 12)

        self.assertEqual(report["disagreement_rounds"], ["01"])
        disagreeing = report["per_round"][0]
        self.assertEqual(
            disagreeing["unanimous"], {key: False for key in UNANIMITY_KEYS}
        )
        pairwise = disagreeing["pairwise"]
        self.assertEqual(pairwise["pair_count"], 3)
        self.assertEqual(pairwise["primary_match"], 0.0)
        self.assertEqual(pairwise["effects_exact_match"], 0.0)
        self.assertEqual(pairwise["effects_jaccard"], 0.0)
        self.assertEqual(pairwise["threads_exact_match"], 0.0)
        self.assertAlmostEqual(pairwise["threads_jaccard"], 1 / 3)
        self.assertEqual(pairwise["claims_exact_match"], 0.0)
        self.assertEqual(pairwise["claims_jaccard"], 0.0)
        self.assertEqual(pairwise["evidence_exact_match"], 0.0)
        self.assertAlmostEqual(pairwise["evidence_jaccard"], 1 / 6)

        agreeing = report["per_round"][1]
        self.assertEqual(agreeing["round_id"], "02")
        self.assertEqual(
            agreeing["unanimous"], {key: True for key in UNANIMITY_KEYS}
        )
        for key in PAIRWISE_KEYS:
            self.assertEqual(agreeing["pairwise"][key], 1.0, key)

        runs = disagreeing["runs"]
        self.assertEqual([run["run"] for run in runs], [0, 1, 2])
        self.assertEqual(
            [run["label"] for run in runs],
            [
                {
                    "primary_effect": "expand",
                    "effects": ["expand"],
                    "thread_ids": ["T1"],
                },
                {
                    "primary_effect": "maintain",
                    "effects": ["maintain"],
                    "thread_ids": ["T1", "T2"],
                },
                {
                    "primary_effect": "unclear",
                    "effects": ["unclear"],
                    "thread_ids": ["T2"],
                },
            ],
        )
        self.assertEqual(
            [change["claim_id"] for change in runs[0]["claim_changes"]], ["C-A"]
        )
        self.assertEqual(runs[0]["claim_changes"][0]["after"]["scope"], "Scope A.")
        self.assertEqual(
            [change["claim_id"] for change in runs[1]["claim_changes"]], ["C-B"]
        )
        self.assertEqual(
            runs[1]["claim_changes"][0]["after"]["evidence"], "insufficient"
        )
        self.assertEqual(
            [change["claim_id"] for change in runs[2]["claim_changes"]], ["C-C"]
        )
        for run in runs:
            for change in run["claim_changes"]:
                self.assertEqual(
                    set(change), {"claim_id", "change", "before", "after"}
                )
        self.assertEqual(runs[0]["evidence_refs"], [NOTES_REF])
        self.assertEqual(runs[1]["evidence_refs"], [NOTES_REF, RESULTS_REF])
        self.assertEqual(runs[2]["evidence_refs"], [])

        self.assertEqual(json.loads(json.dumps(report)), report)


class DimensionAgreementTests(unittest.TestCase):
    def test_primary_disagreement_with_identical_effect_sets(self):
        first = make_audit(
            [
                {
                    "id": "01",
                    "primary": "expand",
                    "effects": ["expand", "maintain"],
                }
            ]
        )
        second = make_audit(
            [
                {
                    "id": "01",
                    "primary": "maintain",
                    "effects": ["expand", "maintain"],
                }
            ]
        )
        report = compare_audits([first, second])
        entry = report["per_round"][0]
        self.assertEqual(
            entry["unanimous"],
            {
                "primary": False,
                "effects": True,
                "threads": True,
                "claim_changes": True,
                "evidence": True,
            },
        )
        self.assertEqual(entry["pairwise"]["primary_match"], 0.0)
        self.assertEqual(entry["pairwise"]["effects_exact_match"], 1.0)
        self.assertEqual(entry["pairwise"]["effects_jaccard"], 1.0)
        self.assertEqual(report["summary"]["unanimous_counts"]["primary"], 0)
        self.assertEqual(report["summary"]["unanimous_counts"]["effects"], 1)
        self.assertEqual(report["summary"]["pairwise_means"]["primary_match"], 0.0)
        self.assertEqual(
            [run["label"]["primary_effect"] for run in entry["runs"]],
            ["expand", "maintain"],
        )

    def test_effect_disagreement_uses_exact_set_and_jaccard(self):
        narrow = make_audit(
            [{"id": "01", "primary": "expand", "effects": ["expand"]}]
        )
        wide = make_audit(
            [
                {
                    "id": "01",
                    "primary": "expand",
                    "effects": ["expand", "maintain"],
                }
            ]
        )
        reordered = make_audit(
            [
                {
                    "id": "01",
                    "primary": "expand",
                    "effects": ["maintain", "expand"],
                }
            ]
        )
        entry = compare_audits([narrow, wide])["per_round"][0]
        self.assertEqual(
            entry["unanimous"],
            {
                "primary": True,
                "effects": False,
                "threads": True,
                "claim_changes": True,
                "evidence": True,
            },
        )
        self.assertEqual(entry["pairwise"]["primary_match"], 1.0)
        self.assertEqual(entry["pairwise"]["effects_exact_match"], 0.0)
        self.assertEqual(entry["pairwise"]["effects_jaccard"], 0.5)
        self.assertEqual(entry["runs"][0]["label"]["effects"], ["expand"])
        self.assertEqual(
            entry["runs"][1]["label"]["effects"], ["expand", "maintain"]
        )

        ordered = compare_audits([wide, reordered])["per_round"][0]
        self.assertTrue(ordered["unanimous"]["effects"])
        self.assertEqual(ordered["pairwise"]["effects_exact_match"], 1.0)
        self.assertEqual(ordered["pairwise"]["effects_jaccard"], 1.0)

    def test_thread_disagreement_uses_sets_and_jaccard(self):
        narrow = make_audit(
            [{"id": "01", "primary": "expand", "threads": ["T1"]}]
        )
        wide = make_audit(
            [{"id": "01", "primary": "expand", "threads": ["T1", "T2"]}]
        )
        reordered = make_audit(
            [{"id": "01", "primary": "expand", "threads": ["T2", "T1"]}]
        )
        entry = compare_audits([narrow, wide])["per_round"][0]
        self.assertEqual(
            entry["unanimous"],
            {
                "primary": True,
                "effects": True,
                "threads": False,
                "claim_changes": True,
                "evidence": True,
            },
        )
        self.assertEqual(entry["pairwise"]["threads_exact_match"], 0.0)
        self.assertEqual(entry["pairwise"]["threads_jaccard"], 0.5)
        self.assertEqual(entry["runs"][0]["label"]["thread_ids"], ["T1"])
        self.assertEqual(entry["runs"][1]["label"]["thread_ids"], ["T1", "T2"])

        ordered = compare_audits([wide, reordered])["per_round"][0]
        self.assertTrue(ordered["unanimous"]["threads"])
        self.assertEqual(ordered["pairwise"]["threads_exact_match"], 1.0)
        self.assertEqual(ordered["pairwise"]["threads_jaccard"], 1.0)

    def test_claim_changes_compare_structured_semantics_only(self):
        first_spec = {
            "id": "01",
            "primary": "expand",
            "threads": ["T1", "T2"],
            "title": "First title",
            "summary": "First summary that is not compared.",
            "claims": [
                introduced_change(
                    "C1",
                    thread_id="T1",
                    after_scope="Shared scope one.",
                    note="Run A note one.",
                    evidence_refs=[NOTES_REF],
                ),
                introduced_change(
                    "C2",
                    thread_id="T2",
                    after_scope="Shared scope two.",
                    note="Run A note two.",
                    evidence_refs=[NOTES_REF],
                ),
            ],
        }
        second_spec = {
            "id": "01",
            "primary": "expand",
            "threads": ["T2", "T1"],
            "title": "Second title",
            "summary": "Second summary that is not compared.",
            "claims": [
                introduced_change(
                    "C2",
                    thread_id="T2",
                    after_scope="Shared scope two.",
                    note="Run B note two.",
                    evidence_refs=[RESULTS_REF],
                ),
                introduced_change(
                    "C1",
                    thread_id="T1",
                    after_scope="Shared scope one.",
                    note="Run B note one.",
                    evidence_refs=[RESULTS_REF],
                ),
            ],
        }
        first = make_audit([first_spec])
        second = make_audit([second_spec])
        entry = compare_audits([first, second])["per_round"][0]
        self.assertEqual(entry["unanimous"], {key: True for key in UNANIMITY_KEYS})
        self.assertEqual(entry["pairwise"]["claims_exact_match"], 1.0)
        self.assertEqual(entry["pairwise"]["claims_jaccard"], 1.0)
        self.assertEqual(entry["pairwise"]["threads_exact_match"], 1.0)
        for run in entry["runs"]:
            self.assertEqual(
                [change["claim_id"] for change in run["claim_changes"]],
                ["C1", "C2"],
            )
            for change in run["claim_changes"]:
                self.assertEqual(
                    set(change), {"claim_id", "change", "before", "after"}
                )
        self.assertEqual(
            entry["runs"][0]["claim_changes"], entry["runs"][1]["claim_changes"]
        )

        # Changing only the structured after-state must break agreement.
        changed_after = copy.deepcopy(first_spec)
        changed_after["claims"][1]["after"]["scope"] = "A different scope two."
        changed = make_audit([changed_after])
        mismatch = compare_audits([first, changed])["per_round"][0]
        self.assertFalse(mismatch["unanimous"]["claim_changes"])
        self.assertTrue(mismatch["unanimous"]["primary"])
        self.assertTrue(mismatch["unanimous"]["effects"])
        self.assertTrue(mismatch["unanimous"]["threads"])
        self.assertTrue(mismatch["unanimous"]["evidence"])
        self.assertEqual(mismatch["pairwise"]["claims_exact_match"], 0.0)
        # C1 matches; C2 has two distinct structured versions in the union.
        self.assertAlmostEqual(mismatch["pairwise"]["claims_jaccard"], 1 / 3)

        # Changing only a structured before-state must also break agreement.
        changed_before = copy.deepcopy(first_spec)
        changed_before["claims"][1]["before"]["evidence"] = "insufficient"
        before_report = compare_audits(
            [first, make_audit([changed_before])]
        )["per_round"][0]
        self.assertFalse(before_report["unanimous"]["claim_changes"])
        self.assertEqual(before_report["pairwise"]["claims_exact_match"], 0.0)

        # A different claim id is a different structured change.
        renamed = copy.deepcopy(first_spec)
        renamed["claims"][1]["claim_id"] = "C-other"
        renamed_report = compare_audits(
            [first, make_audit([renamed])]
        )["per_round"][0]
        self.assertFalse(renamed_report["unanimous"]["claim_changes"])
        self.assertEqual(renamed_report["pairwise"]["claims_exact_match"], 0.0)

    def test_partial_claim_coverage_reports_graded_jaccard(self):
        first = make_audit(
            [
                {
                    "id": "01",
                    "primary": "expand",
                    "threads": ["T1", "T2"],
                    "claims": [
                        introduced_change("C1", thread_id="T1"),
                        introduced_change("C2", thread_id="T2"),
                    ],
                }
            ]
        )
        second = make_audit(
            [
                {
                    "id": "01",
                    "primary": "expand",
                    "threads": ["T1", "T2"],
                    "claims": [introduced_change("C1", thread_id="T1")],
                }
            ]
        )
        entry = compare_audits([first, second])["per_round"][0]
        self.assertFalse(entry["unanimous"]["claim_changes"])
        self.assertEqual(entry["pairwise"]["claims_exact_match"], 0.0)
        self.assertEqual(entry["pairwise"]["claims_jaccard"], 0.5)
        self.assertEqual(
            [change["claim_id"] for change in entry["runs"][0]["claim_changes"]],
            ["C1", "C2"],
        )
        self.assertEqual(
            [change["claim_id"] for change in entry["runs"][1]["claim_changes"]],
            ["C1"],
        )

    def test_evidence_refs_are_sets_with_jaccard(self):
        first = make_audit(
            [
                {
                    "id": "01",
                    "primary": "expand",
                    "evidence": [NOTES_REF, RESULTS_REF],
                }
            ]
        )
        reordered = make_audit(
            [
                {
                    "id": "01",
                    "primary": "expand",
                    "evidence": [RESULTS_REF, NOTES_REF],
                }
            ]
        )
        subset = make_audit(
            [{"id": "01", "primary": "expand", "evidence": [NOTES_REF]}]
        )

        pair = compare_audits([first, reordered])["per_round"][0]
        self.assertTrue(pair["unanimous"]["evidence"])
        self.assertEqual(pair["pairwise"]["evidence_exact_match"], 1.0)
        self.assertEqual(pair["pairwise"]["evidence_jaccard"], 1.0)
        self.assertEqual(
            pair["runs"][0]["evidence_refs"], [NOTES_REF, RESULTS_REF]
        )

        report = compare_audits([first, reordered, subset])
        entry = report["per_round"][0]
        self.assertEqual(
            entry["unanimous"],
            {
                "primary": True,
                "effects": True,
                "threads": True,
                "claim_changes": True,
                "evidence": False,
            },
        )
        self.assertAlmostEqual(entry["pairwise"]["evidence_exact_match"], 1 / 3)
        self.assertAlmostEqual(entry["pairwise"]["evidence_jaccard"], 2 / 3)
        self.assertEqual(report["summary"]["unanimous_counts"]["evidence"], 0)
        self.assertEqual(report["summary"]["unanimous_rates"]["evidence"], 0.0)
        self.assertAlmostEqual(
            report["summary"]["pairwise_means"]["evidence_jaccard"], 2 / 3
        )
        self.assertEqual(entry["runs"][0]["evidence_refs"], [NOTES_REF, RESULTS_REF])
        self.assertEqual(entry["runs"][1]["evidence_refs"], [NOTES_REF, RESULTS_REF])
        self.assertEqual(entry["runs"][2]["evidence_refs"], [NOTES_REF])

    def test_empty_evidence_agrees_only_with_empty_evidence(self):
        empty = make_audit(
            [
                {
                    "id": "01",
                    "primary": "unclear",
                    "effects": ["unclear"],
                    "evidence": [],
                }
            ]
        )
        cited = make_audit(
            [
                {
                    "id": "01",
                    "primary": "unclear",
                    "effects": ["unclear"],
                    "evidence": [NOTES_REF],
                }
            ]
        )
        other = make_audit(
            [
                {
                    "id": "01",
                    "primary": "unclear",
                    "effects": ["unclear"],
                    "evidence": [RESULTS_REF],
                }
            ]
        )

        same = compare_audits([empty, copy.deepcopy(empty)])["per_round"][0]
        self.assertTrue(same["unanimous"]["evidence"])
        self.assertEqual(same["pairwise"]["evidence_exact_match"], 1.0)
        self.assertEqual(same["pairwise"]["evidence_jaccard"], 1.0)
        self.assertEqual(same["runs"][0]["evidence_refs"], [])
        self.assertEqual(same["runs"][1]["evidence_refs"], [])

        entry = compare_audits([empty, cited, other])["per_round"][0]
        self.assertEqual(
            entry["unanimous"],
            {
                "primary": True,
                "effects": True,
                "threads": True,
                "claim_changes": True,
                "evidence": False,
            },
        )
        self.assertEqual(entry["pairwise"]["evidence_exact_match"], 0.0)
        self.assertEqual(entry["pairwise"]["evidence_jaccard"], 0.0)
        self.assertEqual(entry["runs"][0]["evidence_refs"], [])
        self.assertEqual(entry["runs"][1]["evidence_refs"], [NOTES_REF])
        self.assertEqual(entry["runs"][2]["evidence_refs"], [RESULTS_REF])


class ScopeAndInputValidationTests(unittest.TestCase):
    def _audit(self, **overrides) -> dict:
        return make_audit([{"id": "01", "primary": "expand"}], **overrides)

    def _two_round_audit(self, **overrides) -> dict:
        return make_audit(
            [
                {"id": "01", "primary": "expand"},
                {"id": "02", "primary": "maintain", "effects": ["maintain"]},
            ],
            **overrides,
        )

    def test_requires_a_sequence_of_at_least_two_valid_audits(self):
        audit = self._audit()
        for invalid in ([], [audit], None, "not audits", {"audit": audit}):
            with self.subTest(invalid=type(invalid).__name__):
                with self.assertRaises(AgreementError):
                    compare_audits(invalid)
        with self.assertRaises(AgreementError):
            compare_audits([audit, "not an audit"])
        report = compare_audits(iter([audit, copy.deepcopy(audit)]))
        self.assertEqual(report["run_count"], 2)

    def test_malformed_audits_raise_agreement_error(self):
        valid = self._audit()
        malformed = copy.deepcopy(valid)
        malformed["rounds"][0]["primary_effect"] = "not-an-effect"
        malformed["rounds"][0]["effects"] = ["not-an-effect"]
        with self.assertRaises(AgreementError) as caught:
            compare_audits([valid, malformed])
        self.assertIn("audit 1", str(caught.exception))
        self.assertIn("not a valid audit record", str(caught.exception))

        for broken in ({}, {"schema_version": "0.6"}):
            with self.subTest(broken=broken):
                with self.assertRaises(AgreementError) as caught:
                    compare_audits([valid, broken])
                self.assertIn("audit 1", str(caught.exception))
        with self.assertRaises(AgreementError):
            compare_audits([valid, None])

    def test_mismatched_project_envelope_and_rounds_raise(self):
        first = self._two_round_audit()

        with self.assertRaises(AgreementError) as caught:
            compare_audits([first, self._two_round_audit(project_id="other")])
        self.assertIn("project id", str(caught.exception))

        with self.assertRaises(AgreementError) as caught:
            compare_audits([first, self._two_round_audit(envelope_id="env-b")])
        self.assertIn("envelope id", str(caught.exception))

        with self.assertRaises(AgreementError) as caught:
            compare_audits([first, self._two_round_audit(envelope_version=2)])
        self.assertIn("envelope version", str(caught.exception))

        one_round = self._audit()
        with self.assertRaises(AgreementError) as caught:
            compare_audits([first, one_round])
        self.assertIn("round ids", str(caught.exception))
        self.assertIn("missing '02'", str(caught.exception))

        with self.assertRaises(AgreementError) as caught:
            compare_audits([one_round, first])
        self.assertIn("extra '02'", str(caught.exception))

    def test_only_scope_key_fields_must_match(self):
        first = self._two_round_audit()
        retitled = self._two_round_audit(project_title="Another title")
        report = compare_audits([first, retitled])
        self.assertEqual(report["project_id"], "demo")
        self.assertEqual(report["project_title"], "Demo")
        self.assertEqual(report["disagreement_rounds"], [])

    def test_round_order_may_differ_and_follows_the_first_audit(self):
        specs = [
            {"id": "01", "primary": "expand"},
            {"id": "02", "primary": "maintain", "effects": ["maintain"]},
        ]
        first = make_audit(specs)
        reordered = make_audit([specs[1], specs[0]])
        self.assertEqual(reordered["envelope"]["round_ids"], ["02", "01"])
        report = compare_audits([first, reordered])
        self.assertEqual(report["round_ids"], ["01", "02"])
        self.assertEqual(
            [entry["round_id"] for entry in report["per_round"]], ["01", "02"]
        )
        self.assertEqual(
            [
                run["label"]["primary_effect"]
                for run in report["per_round"][0]["runs"]
            ],
            ["expand", "expand"],
        )
        self.assertEqual(
            [
                run["label"]["primary_effect"]
                for run in report["per_round"][1]["runs"]
            ],
            ["maintain", "maintain"],
        )
        self.assertEqual(report["disagreement_rounds"], [])

    def test_no_rounds_yields_an_empty_comparison(self):
        first = build_initial_dataset("demo", "Demo", envelope_id="env-a")
        second = build_initial_dataset("demo", "Demo", envelope_id="env-a")
        self.assertEqual(validate_dataset(first), [])
        report = compare_audits([first, second])
        self.assertEqual(report["round_count"], 0)
        self.assertEqual(report["per_round"], [])
        self.assertEqual(report["disagreement_rounds"], [])
        self.assertEqual(report["summary"]["pair_count"], 0)
        self.assertEqual(
            report["summary"]["unanimous_counts"],
            {key: 0 for key in UNANIMITY_KEYS},
        )
        self.assertEqual(
            report["summary"]["unanimous_rates"],
            {key: None for key in UNANIMITY_KEYS},
        )
        self.assertEqual(
            report["summary"]["pairwise_means"],
            {key: None for key in PAIRWISE_KEYS},
        )
        self.assertEqual(json.loads(json.dumps(report)), report)


if __name__ == "__main__":
    unittest.main()
