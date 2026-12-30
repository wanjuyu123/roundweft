"""Tests for append-only incremental auditing."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roundweft.handoff import run_audit
from roundweft.incremental import (
    DELTA_VERSION,
    IncrementalError,
    build_incremental_brief,
    merge_incremental,
    run_incremental_audit,
)
from roundweft.locators import verify_reference
from roundweft.pack import pack_project, verify_pack
from roundweft.protocol import DEFAULT_PROTOCOL
from roundweft.scaffold import build_initial_dataset
from roundweft.schema import validate_dataset
from roundweft.verification import run_verification, verification_status
from tests.test_schema import custom_protocol, reviewed_dataset, valid_dataset

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tests" / "fixtures" / "incremental_auditor.py"

SOURCE_PATHS = {
    "01": ["a.csv"],
    "02": ["b.csv"],
    "03": ["notes/round-03.md"],
    "04": ["results.csv"],
    "05": ["notes/round-05.md"],
}

STATE_BEFORE = {
    "evidence": "untested",
    "scope": "Not yet stated.",
    "disposition": "proposed",
    "maturity": "unassessed",
}

STATE_AFTER = {
    "evidence": "suggestive",
    "scope": "New scope.",
    "disposition": "proposed",
    "maturity": "provisional",
}


# ---------------------------------------------------------------------------
# Fixture helpers


def previous_audit() -> dict:
    data = valid_dataset()
    data["protocol"] = copy.deepcopy(DEFAULT_PROTOCOL)
    return data


def sourced_previous_audit() -> dict:
    data = previous_audit()
    data["envelope"]["round_sources"] = [
        {"id": "01", "paths": ["a.csv"], "note": "First table."},
        {"id": "02", "paths": ["b.csv"], "note": "Second table."},
    ]
    return data


def reviewed_previous() -> dict:
    data = reviewed_dataset()
    data["protocol"] = copy.deepcopy(DEFAULT_PROTOCOL)
    data["blind_reviews"] = [
        {
            "round_id": "01",
            "reviewer": "Blind reviewer",
            "reviewed_at": "2026-12-30",
            "note": "Independent blind label.",
            "ai": {
                "primary_effect": "expand",
                "effects": ["expand"],
                "thread_ids": ["T1"],
            },
            "human": {
                "primary_effect": "expand",
                "effects": ["expand"],
                "thread_ids": ["T1"],
            },
        }
    ]
    return data


def make_draft(
    round_ids=("01", "02", "03", "04"),
    previous: dict | None = None,
    include_sources: bool = True,
) -> dict:
    base_previous = previous if previous is not None else previous_audit()
    round_sources = [
        {"id": round_id, "paths": list(SOURCE_PATHS[round_id])}
        for round_id in round_ids
    ]
    return build_initial_dataset(
        "demo",
        "Demo",
        round_ids=list(round_ids),
        envelope_id="env-a",
        envelope_name="Two rounds",
        extends_future=False,
        protocol=copy.deepcopy(DEFAULT_PROTOCOL),
        round_sources=round_sources if include_sources else None,
        goals=copy.deepcopy(base_previous["goals"]),
    )


def make_project(root: Path, with_round_05: bool = False) -> Path:
    research = root / "research"
    files = {
        "a.csv": "metric,value\naccuracy,0.72\n",
        "b.csv": "metric,value\nestimate,0.4\nrobustness,0.5\n",
        "notes/round-01.md": "# Round 1\n\nInitial evidence.\n",
        "notes/round-02.md": "# Round 2\n\nFollow-up.\n",
        "notes/round-03.md": "# Round 3\n\nNew evidence.\n",
        "results.csv": "metric,value\nestimate,0.55\n",
    }
    if with_round_05:
        files["notes/round-05.md"] = "# Round 5\n\nFinal evidence.\n"
    for relative, text in files.items():
        path = research / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return research


def ref(path: str, locator: str) -> dict:
    return {"path": path, "locator": locator}


def new_thread(thread_id: str = "T2", name: str = "Extension") -> dict:
    return {"id": thread_id, "name": name}


def new_claim(
    claim_id: str = "C2",
    thread_id: str = "T2",
    statement: str = "A newly audited claim.",
) -> dict:
    return {"id": claim_id, "thread_id": thread_id, "statement": statement}


def make_delta(
    rounds: list,
    new_round_ids=("03", "04"),
    threads: list | None = None,
    claims: list | None = None,
    **overrides,
) -> dict:
    delta = {
        "delta_version": DELTA_VERSION,
        "project_id": "demo",
        "envelope_id": "env-a",
        "envelope_version": 1,
        "new_round_ids": list(new_round_ids),
        "threads": list(threads or []),
        "claims": list(claims or []),
        "rounds": rounds,
    }
    delta.update(overrides)
    return delta


def introduced_round(
    round_id: str,
    claim_id: str,
    thread_ids: list,
    refs: list,
    effect: str = "expand",
) -> dict:
    return {
        "id": round_id,
        "title": f"Round {round_id}",
        "summary": f"Summary for round {round_id}.",
        "primary_effect": effect,
        "effects": [effect],
        "thread_ids": list(thread_ids),
        "evidence_refs": refs,
        "claim_changes": [
            {
                "claim_id": claim_id,
                "change": "introduced",
                "before": copy.deepcopy(STATE_BEFORE),
                "after": copy.deepcopy(STATE_AFTER),
                "note": "The new round introduces a claim.",
                "evidence_refs": refs,
            }
        ],
    }


def unchanged_round(
    round_id: str,
    thread_ids: list,
    refs: list,
    effect: str = "maintain",
) -> dict:
    return {
        "id": round_id,
        "title": f"Round {round_id}",
        "summary": f"Summary for round {round_id}.",
        "primary_effect": effect,
        "effects": [effect],
        "thread_ids": list(thread_ids),
        "evidence_refs": refs,
    }


def good_delta() -> dict:
    """Round 03 adds thread T2 and claim C2; round 04 is maintenance."""
    return make_delta(
        [
            introduced_round(
                "03", "C2", ["T2"], [ref("notes/round-03.md", "line=1")]
            ),
            unchanged_round(
                "04", ["T2"], [ref("results.csv", "row=1")], effect="maintain"
            ),
        ],
        threads=[new_thread()],
        claims=[new_claim()],
    )


def update_delta() -> dict:
    """Round 03 strengthens existing claim C1; round 04 is maintenance."""
    latest = previous_audit()["rounds"][1]["claim_changes"][0]["after"]
    after = dict(latest)
    after["maturity"] = "replicated"
    r03 = {
        "id": "03",
        "title": "Round 03 update",
        "summary": "Updated an existing claim with new evidence.",
        "primary_effect": "deepen",
        "effects": ["deepen"],
        "thread_ids": ["T1"],
        "evidence_refs": [ref("notes/round-03.md", "line=1")],
        "effect_basis": [
            {
                "effect": "deepen",
                "basis": "support_gained",
                "claim_id": "C1",
                "note": "The same claim is now replicated.",
            }
        ],
        "claim_changes": [
            {
                "claim_id": "C1",
                "change": "strengthened",
                "before": copy.deepcopy(latest),
                "after": after,
                "note": "The claim's maturity improves to replicated.",
                "evidence_refs": [ref("notes/round-03.md", "line=1")],
            }
        ],
    }
    r04 = unchanged_round(
        "04", ["T1"], [ref("results.csv", "row=1")], effect="maintain"
    )
    return make_delta([r03, r04])


def two_step_delta() -> dict:
    """Round 03 introduces C2; round 04 strengthens the same new claim."""
    r03 = introduced_round(
        "03", "C2", ["T2"], [ref("notes/round-03.md", "line=1")]
    )
    state03 = r03["claim_changes"][0]["after"]
    state04 = dict(state03)
    state04.update(evidence="supported", disposition="active", maturity="tested")
    r04 = {
        "id": "04",
        "title": "Round 04 strengthen",
        "summary": "Strengthened the new claim.",
        "primary_effect": "deepen",
        "effects": ["deepen"],
        "thread_ids": ["T2"],
        "evidence_refs": [ref("results.csv", "row=1")],
        "effect_basis": [
            {
                "effect": "deepen",
                "basis": "support_gained",
                "claim_id": "C2",
                "note": "New evidence supports the new claim.",
            }
        ],
        "claim_changes": [
            {
                "claim_id": "C2",
                "change": "strengthened",
                "before": copy.deepcopy(state03),
                "after": state04,
                "note": "The new claim gained support.",
                "evidence_refs": [ref("results.csv", "row=1")],
            }
        ],
    }
    return make_delta(
        [r03, r04], threads=[new_thread()], claims=[new_claim()]
    )


def no_change_delta() -> dict:
    """Two new rounds under an existing thread without any claim changes."""
    return make_delta(
        [
            unchanged_round(
                "03", ["T1"], [ref("notes/round-03.md", "line=1")], effect="maintain"
            ),
            unchanged_round(
                "04", ["T1"], [ref("results.csv", "row=1")], effect="spin"
            ),
        ]
    )


def all_refs(audit: dict) -> list[dict]:
    refs: list[dict] = []
    for round_item in audit["rounds"]:
        refs.extend(round_item.get("evidence_refs", []))
        for change in round_item.get("claim_changes", []) or []:
            refs.extend(change.get("evidence_refs", []))
    return refs


# ---------------------------------------------------------------------------
# Brief tests


class BriefTests(unittest.TestCase):
    def _setup(self, root: Path):
        research = make_project(root)
        snapshot = root / "snapshot"
        pack_project(research, snapshot)
        previous = sourced_previous_audit()
        draft = make_draft(previous=previous)
        return snapshot, previous, draft

    def test_brief_writes_self_contained_delta_packet(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._setup(root)
            packet = root / "packet"
            request = build_incremental_brief(
                previous, draft, ["03", "04"], snapshot, packet
            )

            for name in (
                "TASK.md",
                "request.json",
                "previous-audit.json",
                "base-audit.json",
                "snapshot-manifest.json",
                "delta-context.json",
            ):
                self.assertTrue((packet / name).is_file(), name)

            self.assertEqual(
                json.loads((packet / "request.json").read_text(encoding="utf-8")),
                request,
            )
            self.assertEqual(request["mode"], "incremental")
            self.assertEqual(request["delta_version"], "0.1")
            self.assertEqual(request["schema_version"], "0.7")
            self.assertEqual(request["project"], {"id": "demo", "title": "Demo"})
            self.assertEqual(
                request["envelope"],
                {
                    "id": "env-a",
                    "name": "Two rounds",
                    "version": 1,
                    "extends_future": False,
                    "round_ids": ["01", "02", "03", "04"],
                },
            )
            self.assertEqual(request["previous_round_ids"], ["01", "02"])
            self.assertEqual(request["new_round_ids"], ["03", "04"])
            self.assertEqual(request["previous_audit"], "previous-audit.json")
            self.assertEqual(request["base_record"], "base-audit.json")
            self.assertEqual(request["delta_context"], "delta-context.json")
            self.assertEqual(
                request["snapshot"],
                {
                    "root": str(snapshot.resolve()),
                    "files_root": str((snapshot / "files").resolve()),
                    "manifest": "snapshot-manifest.json",
                    "case_id": "research",
                    "file_count": 6,
                },
            )
            self.assertEqual(request["output"]["path"], "incoming.json")
            self.assertEqual(request["output"]["shape"], "delta")
            self.assertEqual(request["output"]["delta_version"], "0.1")
            self.assertEqual(
                request["output"]["must_match"],
                {
                    "project_id": "demo",
                    "envelope": {"id": "env-a", "version": 1},
                    "previous_round_ids": ["01", "02"],
                    "new_round_ids": ["03", "04"],
                    "protocol": copy.deepcopy(DEFAULT_PROTOCOL),
                    "goals": previous["goals"],
                },
            )
            expected_new_sources = [
                {"id": "03", "paths": ["notes/round-03.md"]},
                {"id": "04", "paths": ["results.csv"]},
            ]
            self.assertEqual(request["round_sources"], expected_new_sources)
            self.assertEqual(request["new_round_sources"], expected_new_sources)
            self.assertEqual(
                list(request["environment"]), [
                    "ROUNDWEFT_TASK",
                    "ROUNDWEFT_REQUEST",
                    "ROUNDWEFT_BASE",
                    "ROUNDWEFT_PREVIOUS",
                    "ROUNDWEFT_DELTA_CONTEXT",
                    "ROUNDWEFT_MANIFEST",
                    "ROUNDWEFT_SNAPSHOT",
                    "ROUNDWEFT_OUTPUT",
                    "ROUNDWEFT_WORKDIR",
                    "ROUNDWEFT_MODE",
                ]
            )
            environment = request["environment"]
            self.assertEqual(environment["ROUNDWEFT_MODE"], "incremental")
            self.assertEqual(
                environment["ROUNDWEFT_PREVIOUS"],
                str((packet / "previous-audit.json").resolve()),
            )
            self.assertEqual(
                environment["ROUNDWEFT_DELTA_CONTEXT"],
                str((packet / "delta-context.json").resolve()),
            )
            self.assertEqual(
                environment["ROUNDWEFT_OUTPUT"],
                str((packet / "incoming.json").resolve()),
            )
            self.assertEqual(
                environment["ROUNDWEFT_SNAPSHOT"], str(snapshot.resolve())
            )

            self.assertEqual(
                json.loads((packet / "previous-audit.json").read_text(encoding="utf-8")),
                previous,
            )
            self.assertEqual(
                json.loads((packet / "snapshot-manifest.json").read_text(encoding="utf-8")),
                verify_pack(snapshot, require_files=True),
            )
            context = json.loads(
                (packet / "delta-context.json").read_text(encoding="utf-8")
            )
            self.assertEqual(context["previous_round_ids"], ["01", "02"])
            self.assertEqual(context["new_round_ids"], ["03", "04"])
            self.assertEqual(context["threads"], previous["threads"])
            self.assertEqual(context["new_round_sources"], expected_new_sources)
            self.assertEqual(len(context["claims"]), 1)
            context_claim = context["claims"][0]
            self.assertEqual(context_claim["id"], "C1")
            self.assertEqual(context_claim["thread_id"], "T1")
            self.assertEqual(context_claim["statement"], previous["claims"][0]["statement"])
            self.assertEqual(
                context_claim["latest_state"],
                previous["rounds"][1]["claim_changes"][0]["after"],
            )
            self.assertEqual(context_claim["last_changed_in_round"], "02")

            task = (packet / "TASK.md").read_text(encoding="utf-8")
            for needle in (
                "INCREMENTAL (delta) audit",
                "not a full audit",
                "previous-audit.json",
                "base-audit.json",
                "delta-context.json",
                "request.json",
                "`01`, `02`",
                "`03`, `04`",
                "delta_version",
                "new_round_ids",
                "calibrations",
                "blind_reviews",
                "latest_state",
                "before",
                "ROUNDWEFT_PREVIOUS",
                "ROUNDWEFT_MODE",
                "incoming.json",
                "re-audit, relabel, rewrite, or return the previous rounds",
                "Do not emit `calibrations`",
            ):
                self.assertIn(needle, task, needle)
            self.assertIn('"delta_version": "0.1"', task)
            self.assertIn('"new_round_ids": [\n    "03",\n    "04"\n  ]', task)

    def test_brief_base_audit_is_a_valid_new_round_only_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._setup(root)
            packet = root / "packet"
            build_incremental_brief(previous, draft, ["03", "04"], snapshot, packet)
            base = json.loads(
                (packet / "base-audit.json").read_text(encoding="utf-8")
            )
            self.assertEqual(validate_dataset(base), [])
            self.assertEqual(base["envelope"]["round_ids"], ["03", "04"])
            self.assertEqual(
                base["envelope"]["round_sources"],
                [
                    {"id": "03", "paths": ["notes/round-03.md"]},
                    {"id": "04", "paths": ["results.csv"]},
                ],
            )
            self.assertEqual(base["envelope"]["version"], 1)
            self.assertEqual(base["envelope"]["extends_future"], False)
            self.assertEqual(base["rounds"], [])
            self.assertEqual(base["threads"], [])
            self.assertEqual(base["claims"], [])
            self.assertEqual(base["project"], {"id": "demo", "title": "Demo"})
            self.assertEqual(base["goals"], previous["goals"])
            self.assertEqual(base["protocol"], DEFAULT_PROTOCOL)

    def test_brief_rejects_bad_new_round_ids(self):
        cases = (
            ([], "empty"),
            (["03"], "missing"),
            (["04", "03"], "order"),
            (["02", "03", "04"], "old"),
            (["03", "04", "05"], "extra"),
            (["03", "03"], "duplicate"),
            ("03", "not-a-list"),
            ([3, 4], "non-string"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._setup(root)
            for index, (ids, label) in enumerate(cases):
                with self.subTest(label=label):
                    with self.assertRaises(IncrementalError):
                        build_incremental_brief(
                            previous,
                            draft,
                            ids,
                            snapshot,
                            root / f"packet-{index}",
                        )
                    self.assertFalse((root / f"packet-{index}").exists())

    def test_brief_rejects_changed_prior_rounds_and_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_project(root)
            snapshot = root / "snapshot"
            pack_project(research, snapshot)
            previous = sourced_previous_audit()

            def draft_with_rounds(round_ids):
                return build_initial_dataset(
                    "demo",
                    "Demo",
                    round_ids=list(round_ids),
                    envelope_id="env-a",
                    envelope_name="Two rounds",
                    extends_future=False,
                    protocol=copy.deepcopy(DEFAULT_PROTOCOL),
                    round_sources=[
                        {"id": rid, "paths": list(SOURCE_PATHS[rid])}
                        for rid in round_ids
                    ],
                    goals=copy.deepcopy(previous["goals"]),
                )

            reordered = draft_with_rounds(("02", "01", "03", "04"))
            self.assertEqual(validate_dataset(reordered), [])
            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    previous, reordered, ["03", "04"], snapshot, root / "p-reordered"
                )
            self.assertIn("unchanged prefix", str(context.exception))

            removed = draft_with_rounds(("01", "03", "04"))
            self.assertEqual(validate_dataset(removed), [])
            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    previous, removed, ["03", "04"], snapshot, root / "p-removed"
                )
            self.assertIn("unchanged prefix", str(context.exception))

            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    previous, previous, ["03", "04"], snapshot, root / "p-audited"
                )
            self.assertIn("unlabeled", str(context.exception))

            changed_sources = make_draft(previous=previous)
            changed_sources["envelope"]["round_sources"][0]["paths"] = ["other.csv"]
            self.assertEqual(validate_dataset(changed_sources), [])
            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    previous,
                    changed_sources,
                    ["03", "04"],
                    snapshot,
                    root / "p-sources",
                )
            self.assertIn("sources changed", str(context.exception))

            no_sources = make_draft(previous=previous, include_sources=False)
            self.assertEqual(validate_dataset(no_sources), [])
            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    previous, no_sources, ["03", "04"], snapshot, root / "p-no-sources"
                )
            self.assertIn("envelope.round_sources", str(context.exception))

    def test_brief_rejects_incompatible_or_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._setup(root)

            bad_previous = copy.deepcopy(previous)
            bad_previous["rounds"][0]["primary_effect"] = "nope"
            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    bad_previous, draft, ["03", "04"], snapshot, root / "p1"
                )
            self.assertIn("invalid previous audit", str(context.exception))

            bad_draft = copy.deepcopy(draft)
            bad_draft["project"]["id"] = ""
            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    previous, bad_draft, ["03", "04"], snapshot, root / "p2"
                )
            self.assertIn("invalid draft", str(context.exception))

            variants = {}
            other_project = make_draft(previous=previous)
            other_project["project"]["id"] = "other"
            variants["project"] = other_project
            other_envelope = make_draft(previous=previous)
            other_envelope["envelope"]["id"] = "env-b"
            variants["envelope id"] = other_envelope
            other_version = make_draft(previous=previous)
            other_version["envelope"]["version"] = 2
            variants["envelope version"] = other_version
            other_future = make_draft(previous=previous)
            other_future["envelope"]["extends_future"] = True
            variants["extends_future"] = other_future
            other_goals = make_draft(previous=previous)
            other_goals["goals"] = []
            variants["goals"] = other_goals
            other_protocol = make_draft(previous=previous)
            other_protocol["protocol"] = custom_protocol()
            variants["protocol"] = other_protocol
            for index, (label, variant) in enumerate(variants.items()):
                with self.subTest(label=label):
                    self.assertEqual(validate_dataset(variant), [])
                    with self.assertRaises(IncrementalError):
                        build_incremental_brief(
                            previous,
                            variant,
                            ["03", "04"],
                            snapshot,
                            root / f"pv-{index}",
                        )

    def test_brief_requires_a_copied_snapshot_and_valid_out_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_project(root)
            previous = sourced_previous_audit()
            draft = make_draft(previous=previous)

            manifest_only = root / "manifest-only"
            pack_project(research, manifest_only, manifest_only=True)
            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    previous, draft, ["03", "04"], manifest_only, root / "p-manifest"
                )
            self.assertIn("manifest-only", str(context.exception))

            with self.assertRaises(IncrementalError):
                build_incremental_brief(
                    previous, draft, ["03", "04"], root / "missing", root / "p-missing"
                )

            snapshot = root / "snapshot"
            pack_project(research, snapshot)

            occupied = root / "occupied"
            occupied.mkdir()
            (occupied / "keep.txt").write_text("keep", encoding="utf-8")
            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    previous, draft, ["03", "04"], snapshot, occupied
                )
            self.assertIn("not empty", str(context.exception))
            self.assertTrue((occupied / "keep.txt").is_file())

            inside = snapshot / "task"
            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    previous, draft, ["03", "04"], snapshot, inside
                )
            self.assertIn("outside the snapshot", str(context.exception))

            missing_source = make_draft(previous=previous)
            missing_source["envelope"]["round_sources"][2]["paths"] = [
                "notes/missing.md"
            ]
            self.assertEqual(validate_dataset(missing_source), [])
            with self.assertRaises(IncrementalError) as context:
                build_incremental_brief(
                    previous,
                    missing_source,
                    ["03", "04"],
                    snapshot,
                    root / "p-missing-source",
                )
            self.assertIn("not present in the snapshot", str(context.exception))


# ---------------------------------------------------------------------------
# Merge tests


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.previous = previous_audit()
        self.draft = make_draft(previous=self.previous)

    def test_merge_appends_new_round_thread_and_claim(self):
        merged = merge_incremental(self.previous, good_delta(), self.draft)
        self.assertEqual(validate_dataset(merged), [])
        self.assertEqual([r["id"] for r in merged["rounds"]], ["01", "02", "03", "04"])
        self.assertEqual(merged["rounds"][:2], self.previous["rounds"])
        self.assertEqual(merged["threads"], self.previous["threads"] + [new_thread()])
        self.assertEqual(
            merged["claims"],
            self.previous["claims"]
            + [
                {
                    "id": "C2",
                    "thread_id": "T2",
                    "statement": "A newly audited claim.",
                }
            ],
        )
        self.assertEqual(merged["envelope"]["round_ids"], ["01", "02", "03", "04"])
        self.assertEqual(
            merged["envelope"]["round_sources"],
            self.draft["envelope"]["round_sources"],
        )
        self.assertEqual(merged["project"], self.previous["project"])
        self.assertEqual(merged["protocol"], self.previous["protocol"])
        self.assertEqual(merged["goals"], self.previous["goals"])
        self.assertEqual(merged["review"]["status"], "ai_draft")
        self.assertEqual(merged["blind_reviews"], [])
        r03 = merged["rounds"][2]
        self.assertEqual(r03["id"], "03")
        change = r03["claim_changes"][0]
        self.assertEqual(change["claim_id"], "C2")
        self.assertEqual(change["change"], "introduced")
        self.assertEqual(change["before"], STATE_BEFORE)
        self.assertEqual(change["after"], STATE_AFTER)
        r04 = merged["rounds"][3]
        self.assertEqual(r04["id"], "04")
        self.assertNotIn("claim_changes", r04)

    def test_merge_existing_claim_update_uses_previous_latest_state(self):
        merged = merge_incremental(self.previous, update_delta(), self.draft)
        self.assertEqual(validate_dataset(merged), [])
        latest = self.previous["rounds"][1]["claim_changes"][0]["after"]
        r03 = merged["rounds"][2]
        change = r03["claim_changes"][0]
        self.assertEqual(change["claim_id"], "C1")
        self.assertEqual(change["change"], "strengthened")
        self.assertEqual(change["before"], latest)
        self.assertEqual(change["after"]["maturity"], "replicated")
        self.assertEqual(r03["primary_effect"], "deepen")
        self.assertEqual(r03["effect_basis"][0]["basis"], "support_gained")
        self.assertEqual(merged["claims"], self.previous["claims"])
        self.assertEqual(merged["threads"], self.previous["threads"])
        self.assertEqual(merged["rounds"][3]["primary_effect"], "maintain")

    def test_merge_chains_states_for_new_claim_across_new_rounds(self):
        merged = merge_incremental(self.previous, two_step_delta(), self.draft)
        self.assertEqual(validate_dataset(merged), [])
        r03, r04 = merged["rounds"][2:]
        state03 = r03["claim_changes"][0]["after"]
        self.assertEqual(state03, STATE_AFTER)
        change04 = r04["claim_changes"][0]
        self.assertEqual(change04["claim_id"], "C2")
        self.assertEqual(change04["change"], "strengthened")
        self.assertEqual(change04["before"], state03)
        self.assertEqual(change04["after"]["evidence"], "supported")
        self.assertEqual(change04["after"]["disposition"], "active")

    def test_merge_allows_new_rounds_without_claim_changes(self):
        merged = merge_incremental(self.previous, no_change_delta(), self.draft)
        self.assertEqual(validate_dataset(merged), [])
        self.assertEqual(merged["claims"], self.previous["claims"])
        self.assertEqual(merged["threads"], self.previous["threads"])
        self.assertEqual(merged["rounds"][2]["primary_effect"], "maintain")
        self.assertEqual(merged["rounds"][3]["primary_effect"], "spin")
        self.assertNotIn("claim_changes", merged["rounds"][2])
        self.assertNotIn("claim_changes", merged["rounds"][3])

    def test_merge_tolerates_identical_duplicates_and_rejects_conflicts(self):
        delta = good_delta()
        delta["threads"] = [
            copy.deepcopy(self.previous["threads"][0]),
            new_thread(),
        ]
        delta["claims"] = [
            copy.deepcopy(self.previous["claims"][0]),
            new_claim(),
        ]
        merged = merge_incremental(self.previous, delta, self.draft)
        self.assertEqual(validate_dataset(merged), [])
        self.assertEqual(merged["threads"], self.previous["threads"] + [new_thread()])
        self.assertEqual(
            merged["claims"],
            self.previous["claims"]
            + [
                {
                    "id": "C2",
                    "thread_id": "T2",
                    "statement": "A newly audited claim.",
                }
            ],
        )

        thread_conflict = good_delta()
        thread_conflict["threads"] = [{"id": "T1", "name": "Renamed thread"}]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, thread_conflict, self.draft)
        self.assertIn("redefines existing thread", str(context.exception))

        claim_conflict = good_delta()
        claim_conflict["claims"] = [
            {"id": "C1", "thread_id": "T1", "statement": "Rewritten claim."}
        ]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, claim_conflict, self.draft)
        self.assertIn("redefines existing claim", str(context.exception))

        duplicate_thread = good_delta()
        duplicate_thread["threads"] = [new_thread(), new_thread()]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, duplicate_thread, self.draft)
        self.assertIn("duplicates thread id", str(context.exception))

        duplicate_claim = good_delta()
        duplicate_claim["claims"] = [new_claim(), new_claim()]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, duplicate_claim, self.draft)
        self.assertIn("duplicates claim id", str(context.exception))

    def test_merge_preserves_calibrations_and_blind_reviews(self):
        previous = reviewed_previous()
        self.assertEqual(validate_dataset(previous), [])
        self.assertEqual(previous["review"]["status"], "human_reviewed")
        draft = make_draft(previous=previous)
        merged = merge_incremental(previous, good_delta(), draft)
        self.assertEqual(validate_dataset(merged), [])
        self.assertEqual(merged["review"]["status"], "ai_draft")
        self.assertEqual(merged["calibrations"], previous["calibrations"])
        self.assertEqual(merged["blind_reviews"], previous["blind_reviews"])
        self.assertEqual(merged["rounds"][:2], previous["rounds"])
        self.assertEqual(merged["envelope"]["round_ids"], ["01", "02", "03", "04"])
        self.assertEqual(merged["claims"], previous["claims"] + [new_claim()])
        # The prior audit is untouched.
        self.assertEqual(previous["review"]["status"], "human_reviewed")

    def test_merge_keeps_ai_draft_status_when_prior_was_ai_draft(self):
        merged = merge_incremental(self.previous, good_delta(), self.draft)
        self.assertEqual(merged["review"]["status"], "ai_draft")
        self.assertNotIn("calibrations", merged)

    def test_merge_does_not_modify_inputs(self):
        delta = good_delta()
        previous_before = copy.deepcopy(self.previous)
        delta_before = copy.deepcopy(delta)
        draft_before = copy.deepcopy(self.draft)
        merge_incremental(self.previous, delta, self.draft)
        self.assertEqual(self.previous, previous_before)
        self.assertEqual(delta, delta_before)
        self.assertEqual(self.draft, draft_before)

    def test_merge_preserves_target_axis_and_checks_identity(self):
        previous = previous_audit()
        previous["target_axis"] = {
            "status": "on_track",
            "reason": "Prior target judgment.",
        }
        draft = make_draft(previous=previous)
        draft["target_axis"] = {
            "status": "not_assessed",
            "reason": "Draft placeholder.",
        }
        merged = merge_incremental(previous, good_delta(), draft)
        self.assertEqual(merged["target_axis"], previous["target_axis"])
        self.assertEqual(validate_dataset(merged), [])

        variants = {}
        variant = make_draft(previous=self.previous)
        variant["project"]["id"] = "other"
        variants["project"] = variant
        variant = make_draft(previous=self.previous)
        variant["envelope"]["id"] = "env-b"
        variants["envelope id"] = variant
        variant = make_draft(previous=self.previous)
        variant["envelope"]["version"] = 2
        variants["envelope version"] = variant
        variant = make_draft(previous=self.previous)
        variant["envelope"]["extends_future"] = True
        variants["extends_future"] = variant
        variant = make_draft(previous=self.previous)
        variant["goals"] = []
        variants["goals"] = variant
        variant = make_draft(previous=self.previous)
        variant["protocol"] = custom_protocol()
        variants["protocol"] = variant
        for label, variant in variants.items():
            with self.subTest(label=label):
                self.assertEqual(validate_dataset(variant), [])
                with self.assertRaises(IncrementalError):
                    merge_incremental(self.previous, good_delta(), variant)

        bad_previous = copy.deepcopy(self.previous)
        bad_previous["rounds"][0]["primary_effect"] = "nope"
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(bad_previous, good_delta(), self.draft)
        self.assertIn("invalid previous audit", str(context.exception))

        bad_draft = make_draft(previous=self.previous)
        bad_draft["project"]["id"] = ""
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, good_delta(), bad_draft)
        self.assertIn("invalid draft", str(context.exception))

        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, good_delta(), previous)
        self.assertIn("unlabeled", str(context.exception))

    def test_merge_round_sources_from_draft_or_previous(self):
        previous = sourced_previous_audit()
        draft = make_draft(previous=previous)
        merged = merge_incremental(previous, good_delta(), draft)
        self.assertEqual(validate_dataset(merged), [])
        self.assertEqual(
            merged["envelope"]["round_sources"],
            draft["envelope"]["round_sources"],
        )
        self.assertEqual(
            [source["id"] for source in merged["envelope"]["round_sources"]],
            ["01", "02", "03", "04"],
        )

        plain_previous = previous_audit()
        plain_draft = make_draft(previous=plain_previous, include_sources=False)
        merged_plain = merge_incremental(plain_previous, good_delta(), plain_draft)
        self.assertEqual(validate_dataset(merged_plain), [])
        self.assertNotIn("round_sources", merged_plain["envelope"])

        no_source_draft = make_draft(previous=previous, include_sources=False)
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(previous, good_delta(), no_source_draft)
        self.assertIn("envelope.round_sources", str(context.exception))

        changed_sources = make_draft(previous=previous)
        changed_sources["envelope"]["round_sources"][1]["paths"] = ["other.csv"]
        self.assertEqual(validate_dataset(changed_sources), [])
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(previous, good_delta(), changed_sources)
        self.assertIn("sources changed", str(context.exception))

    def test_merge_rejects_wrong_or_old_round_ids(self):
        r03, r04 = good_delta()["rounds"]
        cases = {
            "missing new id": make_delta(
                [r03], new_round_ids=["03"], threads=[new_thread()], claims=[new_claim()]
            ),
            "missing round": make_delta(
                [r03], threads=[new_thread()], claims=[new_claim()]
            ),
            "extra new id": make_delta(
                [r03, r04],
                new_round_ids=["03", "04", "05"],
                threads=[new_thread()],
                claims=[new_claim()],
            ),
            "duplicate new id": make_delta(
                [r03, r04],
                new_round_ids=["03", "04", "04"],
                threads=[new_thread()],
                claims=[new_claim()],
            ),
            "old id in new_round_ids": make_delta(
                [r03, r04],
                new_round_ids=["02", "03", "04"],
                threads=[new_thread()],
                claims=[new_claim()],
            ),
            "wrong order": make_delta(
                [r04, r03],
                new_round_ids=["04", "03"],
                threads=[new_thread()],
                claims=[new_claim()],
            ),
            "empty new ids": make_delta(
                [r03, r04],
                new_round_ids=[],
                threads=[new_thread()],
                claims=[new_claim()],
            ),
            "old round repeated": make_delta(
                [r03, r04, copy.deepcopy(self.previous["rounds"][1])],
                threads=[new_thread()],
                claims=[new_claim()],
            ),
            "rounds missing id": make_delta(
                [r03, r04],
                new_round_ids=["03", "04", "05"],
                threads=[new_thread()],
                claims=[new_claim()],
            ),
            "old id as new round": make_delta(
                [copy.deepcopy(self.previous["rounds"][0]), r03],
                new_round_ids=["01", "03"],
                threads=[new_thread()],
                claims=[new_claim()],
            ),
        }
        for label, delta in cases.items():
            with self.subTest(label=label):
                with self.assertRaises(IncrementalError):
                    merge_incremental(self.previous, delta, self.draft)

    def test_merge_rejects_bad_claim_continuity(self):
        delta = update_delta()
        delta["rounds"][0]["claim_changes"][0]["before"]["maturity"] = "provisional"
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        message = str(context.exception)
        self.assertIn("merged audit is invalid", message)
        self.assertIn("before does not match", message)

        delta = two_step_delta()
        delta["rounds"][1]["claim_changes"][0]["before"]["evidence"] = "insufficient"
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("before does not match", str(context.exception))

    def test_merge_rejects_invalid_effect_basis_value_check_and_evidence(self):
        delta = good_delta()
        r03 = delta["rounds"][0]
        r03["primary_effect"] = "deepen"
        r03["effects"] = ["deepen"]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("effect_basis", str(context.exception))

        delta = good_delta()
        delta["rounds"][0]["value_checks"] = [
            {
                "id": "V-bad",
                "statement": "A numeric claim whose path is not cited.",
                "assertions": [
                    {
                        "path": "results.csv",
                        "locator": "row=1",
                        "field": "value",
                        "op": "gt",
                        "expected": 0,
                    }
                ],
            }
        ]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("must also be cited", str(context.exception))

        delta = good_delta()
        delta["rounds"][0]["value_checks"] = [
            {
                "id": "V-bad-op",
                "statement": "A numeric claim with an unsupported operator.",
                "assertions": [
                    {
                        "path": "notes/round-03.md",
                        "locator": "line=1",
                        "op": "bogus",
                        "expected": 0,
                    }
                ],
            }
        ]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("op must be one of", str(context.exception))

        delta = good_delta()
        bad_ref = [ref("../outside.csv", "line=1")]
        delta["rounds"][0]["evidence_refs"] = bad_ref
        delta["rounds"][0]["claim_changes"][0]["evidence_refs"] = bad_ref
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("safe forward-slash relative path", str(context.exception))

        delta = good_delta()
        delta["rounds"][0]["primary_effect"] = "expand"
        delta["rounds"][0]["effects"] = ["expand", "expand"]
        with self.assertRaises(IncrementalError):
            merge_incremental(self.previous, delta, self.draft)

    def test_merge_rejects_undeclared_claims_and_threads(self):
        delta = good_delta()
        delta["claims"] = []
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("declared in delta.claims", str(context.exception))

        delta = good_delta()
        delta["threads"] = []
        delta["claims"] = [new_claim(thread_id="T2")]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("declared in delta.threads", str(context.exception))

        delta = good_delta()
        delta["threads"] = []
        delta["claims"] = []
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("declared in delta.threads", str(context.exception))

        delta = good_delta()
        delta["claims"] = [new_claim(), new_claim(claim_id="C3"), new_claim(claim_id="C3")]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("duplicates claim id", str(context.exception))

        delta = good_delta()
        delta["claims"] = [new_claim(), new_claim(claim_id="C3")]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("no recorded claim_changes", str(context.exception))

        delta = good_delta()
        delta["rounds"][0]["claim_changes"][0]["claim_id"] = "C9"
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("declared in delta.claims", str(context.exception))

        delta = good_delta()
        delta["rounds"][0]["thread_ids"] = ["T9"]
        delta["rounds"][0]["claim_changes"][0]["claim_id"] = "C9"
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("declared in delta.threads", str(context.exception))

    def test_merge_rejects_human_records_and_unknown_or_bad_shape(self):
        delta = good_delta()
        delta["calibrations"] = [
            {
                "round_id": "03",
                "decision": "confirm",
                "reviewer": "Fixture runner",
                "note": "",
            }
        ]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("calibrations", str(context.exception))

        delta = good_delta()
        delta["blind_reviews"] = []
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("blind_reviews", str(context.exception))

        delta = good_delta()
        delta["review"] = {"status": "ai_draft"}
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("unsupported top-level keys", str(context.exception))

        delta = good_delta()
        del delta["threads"]
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("missing required keys", str(context.exception))

        for key, value in (
            ("delta_version", "9.9"),
            ("project_id", "other"),
            ("envelope_id", "env-b"),
            ("envelope_version", 2),
            ("new_round_ids", "03"),
            ("threads", {}),
            ("claims", {}),
            ("rounds", {}),
        ):
            with self.subTest(key=key):
                delta = good_delta()
                delta[key] = value
                with self.assertRaises(IncrementalError):
                    merge_incremental(self.previous, delta, self.draft)

        delta = good_delta()
        delta["schema_version"] = "0.1"
        with self.assertRaises(IncrementalError) as context:
            merge_incremental(self.previous, delta, self.draft)
        self.assertIn("schema_version", str(context.exception))

        delta = good_delta()
        delta["schema_version"] = "0.7"
        self.assertEqual(validate_dataset(merge_incremental(self.previous, delta, self.draft)), [])

        with self.assertRaises(IncrementalError):
            merge_incremental(self.previous, [], self.draft)

        delta = good_delta()
        delta["threads"] = [{"id": "", "name": "Empty id"}]
        with self.assertRaises(IncrementalError):
            merge_incremental(self.previous, delta, self.draft)

        delta = good_delta()
        delta["claims"] = [{"id": "C2", "thread_id": "T2", "statement": ""}]
        with self.assertRaises(IncrementalError):
            merge_incremental(self.previous, delta, self.draft)

        delta = good_delta()
        delta["rounds"] = ["not-an-object"]
        with self.assertRaises(IncrementalError):
            merge_incremental(self.previous, delta, self.draft)

    def test_merge_delta_threads_and_claims_may_reference_existing_ids(self):
        delta = no_change_delta()
        self.assertEqual(delta["threads"], [])
        merged = merge_incremental(self.previous, delta, self.draft)
        self.assertEqual(validate_dataset(merged), [])
        self.assertEqual(merged["threads"], self.previous["threads"])


# ---------------------------------------------------------------------------
# Runner tests


class RunnerTests(unittest.TestCase):
    def _prepare(self, root: Path):
        research = make_project(root)
        snapshot = root / "snapshot"
        pack_project(research, snapshot)
        previous = previous_audit()
        draft = make_draft(previous=previous)
        return snapshot, previous, draft

    def test_run_incremental_audit_end_to_end_with_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._prepare(root)
            out = root / "audit.json"
            workdir = root / "task"
            counter = root / "counter.txt"
            runner = [
                sys.executable,
                str(RUNNER),
                "--mode",
                "ok",
                "--counter",
                str(counter),
                "--request",
                "{request}",
                "--output",
                "{output}",
            ]
            merged = run_incremental_audit(
                previous,
                draft,
                ["03", "04"],
                snapshot,
                out,
                runner,
                timeout=120,
                workdir=workdir,
            )
            self.assertEqual(validate_dataset(merged), [])
            self.assertTrue(out.is_file())
            self.assertEqual(
                json.loads(out.read_text(encoding="utf-8")), merged
            )
            self.assertEqual(counter.read_text(encoding="utf-8"), "run\n")
            self.assertEqual(
                [r["id"] for r in merged["rounds"]], ["01", "02", "03", "04"]
            )
            self.assertEqual(merged["rounds"][:2], previous["rounds"])
            self.assertEqual(merged["review"]["status"], "ai_draft")
            self.assertEqual(
                [c["id"] for c in merged["claims"]], ["C1", "C-03", "C-04"]
            )
            # The fixture reuses the existing thread T1 for the new claims.
            self.assertEqual(merged["threads"], previous["threads"])
            self.assertEqual(
                merged["envelope"]["round_sources"],
                draft["envelope"]["round_sources"],
            )

            # The prior audit and inputs were not modified.
            self.assertEqual(previous, previous_audit())
            self.assertEqual(draft, make_draft(previous=previous_audit()))

            # The kept task directory holds the delta brief and delta output.
            for name in (
                "TASK.md",
                "request.json",
                "previous-audit.json",
                "base-audit.json",
                "snapshot-manifest.json",
                "delta-context.json",
                "incoming.json",
            ):
                self.assertTrue((workdir / name).is_file(), name)
            delta = json.loads(
                (workdir / "incoming.json").read_text(encoding="utf-8")
            )
            self.assertEqual(delta["new_round_ids"], ["03", "04"])
            self.assertEqual([r["id"] for r in delta["rounds"]], ["03", "04"])
            self.assertNotIn("schema_version", delta)
            request = json.loads(
                (workdir / "request.json").read_text(encoding="utf-8")
            )
            self.assertEqual(request["mode"], "incremental")
            self.assertEqual(
                json.loads((workdir / "base-audit.json").read_text(encoding="utf-8"))[
                    "envelope"
                ]["round_ids"],
                ["03", "04"],
            )

            # Every evidence locator in the merged full audit verifies (L2), and
            # the fixture's value checks verify (L3).
            for round_item in merged["rounds"]:
                for item in all_refs({"rounds": [round_item]}):
                    result = verify_reference(item, snapshot / "files")
                    self.assertEqual(
                        result["status"], "verified", (round_item["id"], item, result)
                    )
            verification = run_verification(merged, snapshot / "files")
            self.assertEqual(verification["evidence_errors"], [])
            self.assertEqual(verification["value_errors"], [])
            self.assertTrue(
                verification["evidence"]["locator_summary"]["all_verified"]
            )
            self.assertTrue(verification["values"]["summary"]["all_verified"])
            summary = verification_status(merged, verification)
            self.assertNotEqual(summary["status"], "failed")

            from roundweft.report import render_report

            html = render_report(merged)
            self.assertIsInstance(html, str)
            self.assertIn("Fixture audit of round 03", html)
            self.assertIn("Fixture audit of round 04", html)

    def test_run_incremental_audit_update_mode_keeps_existing_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._prepare(root)
            out = root / "audit.json"
            workdir = root / "task"
            merged = run_incremental_audit(
                previous,
                draft,
                ["03", "04"],
                snapshot,
                out,
                [
                    sys.executable,
                    str(RUNNER),
                    "--mode",
                    "update",
                    "--request",
                    "{request}",
                    "--output",
                    "{output}",
                ],
                timeout=120,
                workdir=workdir,
            )
            self.assertEqual(validate_dataset(merged), [])
            latest = previous["rounds"][1]["claim_changes"][0]["after"]
            r03 = merged["rounds"][2]
            change = r03["claim_changes"][0]
            self.assertEqual(change["claim_id"], "C1")
            self.assertEqual(change["change"], "strengthened")
            self.assertEqual(change["before"], latest)
            self.assertEqual(change["after"]["maturity"], "replicated")
            self.assertEqual(r03["primary_effect"], "deepen")
            self.assertEqual(r03["effect_basis"][0]["basis"], "support_gained")
            r04 = merged["rounds"][3]
            self.assertEqual(r04["claim_changes"][0]["change"], "introduced")
            self.assertEqual(r04["claim_changes"][0]["claim_id"], "C-04")
            self.assertEqual([c["id"] for c in merged["claims"]], ["C1", "C-04"])
            self.assertEqual(merged["threads"], previous["threads"])
            delta = json.loads(
                (workdir / "incoming.json").read_text(encoding="utf-8")
            )
            self.assertEqual(delta["threads"], [])
            self.assertEqual(
                delta["claims"],
                [
                    {
                        "id": "C-04",
                        "thread_id": "T1",
                        "statement": "Fixture claim recorded for round 04.",
                    }
                ],
            )

    def test_run_incremental_audit_rejects_snapshot_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._prepare(root)
            out = root / "audit.json"
            workdir = root / "task"
            with self.assertRaises(IncrementalError) as context:
                run_incremental_audit(
                    previous,
                    draft,
                    ["03", "04"],
                    snapshot,
                    out,
                    [
                        sys.executable,
                        str(RUNNER),
                        "--mode",
                        "corrupt-snapshot",
                        "--request",
                        "{request}",
                        "--output",
                        "{output}",
                    ],
                    timeout=120,
                    workdir=workdir,
                )
            self.assertIn("snapshot changed", str(context.exception))
            self.assertFalse(out.exists())
            self.assertTrue((workdir / "incoming.json").is_file())

    def test_run_incremental_audit_rejects_runner_failures(self):
        cases = (
            ("fail", "asked to fail"),
            ("no-output", "did not write"),
            ("invalid", "merged audit is invalid"),
            ("calibrations", "calibrations"),
            ("old-round", "already-audited round ids"),
        )
        for mode, needle in cases:
            with self.subTest(mode=mode):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    snapshot, previous, draft = self._prepare(root)
                    out = root / "audit.json"
                    workdir = root / "task"
                    counter = root / "counter.txt"
                    with self.assertRaises(IncrementalError) as context:
                        run_incremental_audit(
                            previous,
                            draft,
                            ["03", "04"],
                            snapshot,
                            out,
                            [
                                sys.executable,
                                str(RUNNER),
                                "--mode",
                                mode,
                                "--counter",
                                str(counter),
                                "--request",
                                "{request}",
                                "--output",
                                "{output}",
                            ],
                            timeout=120,
                            workdir=workdir,
                        )
                    self.assertIn(needle, str(context.exception))
                    self.assertFalse(out.exists())
                    self.assertTrue(workdir.is_dir())
                    self.assertTrue((workdir / "TASK.md").is_file())
                    self.assertEqual(counter.read_text(encoding="utf-8"), "run\n")

    def test_run_incremental_audit_enforces_timeout_and_start_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._prepare(root)
            out = root / "audit.json"
            workdir = root / "task"
            slow = [sys.executable, "-c", "import time; time.sleep(30)"]
            with self.assertRaises(IncrementalError) as context:
                run_incremental_audit(
                    previous,
                    draft,
                    ["03", "04"],
                    snapshot,
                    out,
                    slow,
                    timeout=1,
                    workdir=workdir,
                )
            self.assertIn("timeout", str(context.exception))
            self.assertFalse(out.exists())
            self.assertTrue((workdir / "TASK.md").is_file())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._prepare(root)
            out = root / "audit.json"
            workdir = root / "task"
            with self.assertRaises(IncrementalError) as context:
                run_incremental_audit(
                    previous,
                    draft,
                    ["03", "04"],
                    snapshot,
                    out,
                    ["roundweft-definitely-not-a-real-executable-xyz"],
                    timeout=120,
                    workdir=workdir,
                )
            self.assertIn("could not start external auditor", str(context.exception))
            self.assertFalse(out.exists())

    def test_run_incremental_audit_refuses_existing_or_inside_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._prepare(root)
            counter = root / "counter.txt"
            runner = [
                sys.executable,
                str(RUNNER),
                "--mode",
                "ok",
                "--counter",
                str(counter),
                "--request",
                "{request}",
                "--output",
                "{output}",
            ]

            existing = root / "existing.json"
            existing.write_text("keep", encoding="utf-8")
            with self.assertRaises(IncrementalError) as context:
                run_incremental_audit(
                    previous, draft, ["03", "04"], snapshot, existing, runner,
                    timeout=120, workdir=root / "task-existing",
                )
            self.assertIn("output already exists", str(context.exception))
            self.assertEqual(existing.read_text(encoding="utf-8"), "keep")
            self.assertFalse(counter.exists())

            inside_snapshot = snapshot / "audit.json"
            with self.assertRaises(IncrementalError) as context:
                run_incremental_audit(
                    previous, draft, ["03", "04"], snapshot, inside_snapshot, runner,
                    timeout=120, workdir=root / "task-snapshot",
                )
            self.assertIn("outside the snapshot", str(context.exception))
            self.assertFalse(counter.exists())
            self.assertFalse(inside_snapshot.exists())

            workdir = root / "task-inside"
            workdir.mkdir()
            sentinel = workdir / "keep.txt"
            sentinel.write_text("keep", encoding="utf-8")
            inside_work = workdir / "audit.json"
            with self.assertRaises(IncrementalError) as context:
                run_incremental_audit(
                    previous, draft, ["03", "04"], snapshot, inside_work, runner,
                    timeout=120, workdir=workdir,
                )
            self.assertIn("outside the task workdir", str(context.exception))
            self.assertFalse(counter.exists())
            self.assertFalse(inside_work.exists())
            self.assertTrue(sentinel.is_file())

    def test_run_incremental_audit_cleans_temporary_workdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._prepare(root)
            out = root / "audit.json"
            counter = root / "counter.txt"
            task_path = root / "temp-task"

            def fake_mkdtemp(*args, **kwargs):
                task_path.mkdir(parents=True, exist_ok=True)
                return str(task_path)

            runner = [
                sys.executable,
                str(RUNNER),
                "--mode",
                "ok",
                "--counter",
                str(counter),
                "--request",
                "{request}",
                "--output",
                "{output}",
            ]
            with mock.patch(
                "roundweft.incremental.tempfile.mkdtemp", side_effect=fake_mkdtemp
            ):
                merged = run_incremental_audit(
                    previous,
                    draft,
                    ["03", "04"],
                    snapshot,
                    out,
                    runner,
                    timeout=120,
                )
            self.assertTrue(out.is_file())
            self.assertFalse(task_path.exists())
            self.assertEqual(counter.read_text(encoding="utf-8"), "run\n")
            self.assertEqual(len(merged["rounds"]), 4)
            self.assertEqual(validate_dataset(merged), [])

    def test_run_incremental_audit_uses_environment_contract_without_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot, previous, draft = self._prepare(root)
            out = root / "audit.json"
            workdir = root / "task"
            runner = [sys.executable, str(RUNNER), "--mode", "ok"]
            merged = run_incremental_audit(
                previous,
                draft,
                ["03", "04"],
                snapshot,
                out,
                runner,
                timeout=120,
                workdir=workdir,
            )
            self.assertEqual(validate_dataset(merged), [])
            self.assertEqual(
                [r["id"] for r in merged["rounds"]], ["01", "02", "03", "04"]
            )
            self.assertTrue((workdir / "incoming.json").is_file())

    def test_full_audit_then_incremental_round_with_same_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_project(root)
            snapshot_one = root / "snapshot-1"
            pack_project(research, snapshot_one)
            draft_four = make_draft(
                round_ids=("01", "02", "03", "04"), previous=previous_audit()
            )
            full_out = root / "full-audit.json"
            full = run_audit(
                draft_four,
                snapshot_one,
                full_out,
                runner=[
                    sys.executable,
                    str(RUNNER),
                    "--mode",
                    "ok",
                    "--request",
                    "{request}",
                    "--output",
                    "{output}",
                ],
                timeout=120,
                workdir=root / "full-task",
            )
            self.assertEqual(validate_dataset(full), [])
            self.assertEqual(len(full["rounds"]), 4)
            self.assertEqual(
                [claim["id"] for claim in full["claims"]],
                ["C-01", "C-02", "C-03", "C-04"],
            )
            self.assertEqual(
                full["threads"],
                [{"id": "T-incremental", "name": "Incremental fixture thread"}],
            )

            (research / "notes" / "round-05.md").write_text(
                "# Round 5\n\nFinal evidence.\n", encoding="utf-8"
            )
            snapshot_two = root / "snapshot-2"
            pack_project(research, snapshot_two)
            previous = json.loads(full_out.read_text(encoding="utf-8"))
            draft_five = make_draft(
                round_ids=("01", "02", "03", "04", "05"), previous=previous
            )
            incremental_out = root / "incremental-audit.json"
            merged = run_incremental_audit(
                previous,
                draft_five,
                ["05"],
                snapshot_two,
                incremental_out,
                [
                    sys.executable,
                    str(RUNNER),
                    "--mode",
                    "ok",
                    "--request",
                    "{request}",
                    "--output",
                    "{output}",
                ],
                timeout=120,
                workdir=root / "incremental-task",
            )
            self.assertEqual(validate_dataset(merged), [])
            self.assertEqual(
                [r["id"] for r in merged["rounds"]],
                ["01", "02", "03", "04", "05"],
            )
            self.assertEqual(merged["rounds"][:4], previous["rounds"])
            self.assertEqual(
                [claim["id"] for claim in merged["claims"]],
                ["C-01", "C-02", "C-03", "C-04", "C-05"],
            )
            self.assertEqual(merged["threads"], previous["threads"])
            self.assertEqual(merged["review"]["status"], "ai_draft")
            self.assertEqual(
                merged["envelope"]["round_sources"],
                draft_five["envelope"]["round_sources"],
            )
            self.assertEqual(
                incremental_out.read_text(encoding="utf-8"),
                json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
            )
            for round_item in merged["rounds"]:
                for item in all_refs({"rounds": [round_item]}):
                    result = verify_reference(item, snapshot_two / "files")
                    self.assertEqual(
                        result["status"], "verified", (round_item["id"], item, result)
                    )
            verification = run_verification(merged, snapshot_two / "files")
            self.assertEqual(verification["evidence_errors"], [])
            self.assertEqual(verification["value_errors"], [])
            self.assertTrue(
                verification["evidence"]["locator_summary"]["all_verified"]
            )
            self.assertTrue(verification["values"]["summary"]["all_verified"])
            self.assertEqual(
                verification_status(merged, verification)["status"], "verified"
            )
            from roundweft.report import render_report

            html = render_report(merged)
            self.assertIn("Fixture audit of round 05", html)

    def test_monitor_style_draft_with_deduplicated_snapshots(self):
        """Mirror the monitor's draft shape and pack_project(object_store=...)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_project(root)
            object_store = root / "objects"
            title = "Monitored project"
            project_id = "proj-monitor"
            envelope_id = "env-monitor"
            sources_four = [
                {"id": "01", "paths": ["a.csv"], "note": ""},
                {"id": "02", "paths": ["b.csv"], "note": ""},
                {"id": "03", "paths": ["notes/round-03.md"], "note": ""},
                {"id": "04", "paths": ["results.csv"], "note": ""},
            ]

            def monitor_draft(round_ids, sources):
                return build_initial_dataset(
                    project_id,
                    title,
                    round_ids=list(round_ids),
                    envelope_id=envelope_id,
                    envelope_name=title,
                    extends_future=True,
                    round_sources=sources,
                    goals=[],
                )

            snapshot_one = root / "snapshot-1"
            manifest_one = pack_project(
                research,
                snapshot_one,
                case_id=project_id,
                object_store=object_store,
            )
            self.assertIn("dedup", manifest_one)
            verified_one = verify_pack(snapshot_one, require_files=True)
            self.assertEqual(verified_one["dedup"], manifest_one["dedup"])

            draft_four = monitor_draft(["01", "02", "03", "04"], sources_four)
            full_out = root / "full.json"
            full = run_audit(
                draft_four,
                snapshot_one,
                full_out,
                runner=[sys.executable, str(RUNNER), "--mode", "ok"],
                timeout=120,
                workdir=root / "full-task",
            )
            self.assertEqual(validate_dataset(full), [])
            self.assertTrue(full["envelope"]["extends_future"])
            self.assertEqual(full["goals"], [])

            (research / "notes" / "round-05.md").write_text(
                "# Round 5\n\nFinal evidence.\n", encoding="utf-8"
            )
            snapshot_two = root / "snapshot-2"
            manifest_two = pack_project(
                research,
                snapshot_two,
                case_id=project_id,
                object_store=object_store,
            )
            self.assertIn("dedup", manifest_two)
            sources_five = sources_four + [
                {"id": "05", "paths": ["notes/round-05.md"], "note": ""}
            ]
            draft_five = monitor_draft(
                ["01", "02", "03", "04", "05"], sources_five
            )
            previous = json.loads(full_out.read_text(encoding="utf-8"))
            out = root / "incremental-audit.json"
            merged = run_incremental_audit(
                previous,
                draft_five,
                ["05"],
                snapshot_two,
                out,
                [sys.executable, str(RUNNER), "--mode", "ok"],
                timeout=120,
                workdir=root / "task",
            )
            self.assertEqual(validate_dataset(merged), [])
            self.assertEqual(
                [r["id"] for r in merged["rounds"]],
                ["01", "02", "03", "04", "05"],
            )
            self.assertEqual(merged["rounds"][:4], previous["rounds"])
            self.assertTrue(merged["envelope"]["extends_future"])
            self.assertEqual(merged["goals"], [])
            self.assertEqual(merged["project"]["id"], project_id)
            self.assertEqual(
                merged["envelope"]["round_sources"], sources_five
            )
            self.assertEqual(merged["review"]["status"], "ai_draft")
            for round_item in merged["rounds"]:
                for item in all_refs({"rounds": [round_item]}):
                    result = verify_reference(item, snapshot_two / "files")
                    self.assertEqual(
                        result["status"], "verified", (round_item["id"], item, result)
                    )
            verification = run_verification(merged, snapshot_two / "files")
            self.assertEqual(verification["evidence_errors"], [])
            self.assertEqual(verification["value_errors"], [])
            self.assertTrue(
                verification["evidence"]["locator_summary"]["all_verified"]
            )
            self.assertTrue(verification["values"]["summary"]["all_verified"])


if __name__ == "__main__":
    unittest.main()
