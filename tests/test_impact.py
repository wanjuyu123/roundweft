"""Tests for change-impact analysis and audit-reuse decisions."""

from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from roundweft.impact import (
    MAX_CONTENT_CHECK_BYTES,
    MODE_FULL,
    MODE_INCREMENTAL,
    MODE_REUSE,
    REASON_DOCUMENTATION,
    REASON_EVIDENCE,
    REASON_LINE_ENDINGS,
    REASON_RENAME,
    REASON_RESEARCH,
    REASON_ROUND_SOURCE,
    REASON_UNKNOWN,
    ImpactError,
    analyze_change_impact,
)
from roundweft.schema import SCHEMA_VERSION, validate_dataset

UNTESTED = {
    "evidence": "untested",
    "scope": "Not yet stated.",
    "disposition": "proposed",
    "maturity": "unassessed",
}
SUGGESTIVE = {
    "evidence": "suggestive",
    "scope": "Pilot sample.",
    "disposition": "proposed",
    "maturity": "provisional",
}
SUPPORTED = {
    "evidence": "supported",
    "scope": "Main sample.",
    "disposition": "active",
    "maturity": "tested",
}

BASE_TEXT = {
    "README.md": b"# Demo\n\nA readme.\n",
    "a.csv": b"metric,value\nx,1\n",
    "b.csv": b"metric,value\nx,2\n",
    "results.csv": b"metric,value\nestimate,0.85\n",
    "analysis.py": b"print('analysis')\n",
    "notes/round-01.md": b"# Round 01\n\nNotes.\n",
    "notes/round-02.md": b"# Round 02\n\nNotes.\n",
}

_DEFAULT = object()


def make_audit() -> dict:
    """A schema-valid two-round prior audit used by most tests."""
    return {
        "schema_version": SCHEMA_VERSION,
        "project": {"id": "demo", "title": "Demo"},
        "review": {"status": "ai_draft"},
        "envelope": {
            "id": "env-a",
            "version": 1,
            "name": "Two rounds",
            "round_ids": ["01", "02"],
            "extends_future": False,
            "round_sources": [
                {
                    "id": "01",
                    "paths": ["notes/round-01.md"],
                    "note": "Round 1 notes.",
                },
                {
                    "id": "02",
                    "paths": ["notes/round-02.md"],
                    "note": "Round 2 notes.",
                },
            ],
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
        "target_axis": {
            "status": "not_assessed",
            "reason": "No fixed success conditions.",
        },
        "threads": [
            {"id": "T1", "name": "Main"},
            {"id": "T2", "name": "Robustness"},
        ],
        "claims": [
            {"id": "C1", "thread_id": "T1", "statement": "Main claim."},
            {"id": "C2", "thread_id": "T1", "statement": "Secondary claim."},
            {"id": "C3", "thread_id": "T2", "statement": "Robustness claim."},
        ],
        "blind_reviews": [],
        "rounds": [
            {
                "id": "01",
                "title": "First",
                "primary_effect": "expand",
                "effects": ["expand"],
                "thread_ids": ["T1"],
                "summary": "Opened the threads.",
                "evidence_refs": [
                    {"path": "a.csv", "locator": "row 2"},
                    {"path": "b.csv", "locator": "row 3"},
                ],
                "claim_changes": [
                    {
                        "claim_id": "C1",
                        "change": "introduced",
                        "before": copy.deepcopy(UNTESTED),
                        "after": copy.deepcopy(SUGGESTIVE),
                        "note": "First pilot.",
                        "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
                    },
                    {
                        "claim_id": "C2",
                        "change": "introduced",
                        "before": copy.deepcopy(UNTESTED),
                        "after": copy.deepcopy(UNTESTED),
                        "note": "Secondary claim introduced.",
                        "evidence_refs": [{"path": "a.csv", "locator": "row 2"}],
                    },
                ],
            },
            {
                "id": "02",
                "title": "Second",
                "primary_effect": "deepen",
                "effects": ["deepen", "maintain"],
                "thread_ids": ["T1", "T2"],
                "summary": "Tested it.",
                "evidence_refs": [
                    {"path": "results.csv", "locator": "row=2"},
                    {"path": "notes/round-02.md", "locator": "line=1"},
                ],
                "effect_basis": [
                    {
                        "effect": "deepen",
                        "basis": "support_gained",
                        "claim_id": "C1",
                        "note": "Larger comparison supports C1.",
                    }
                ],
                "claim_changes": [
                    {
                        "claim_id": "C1",
                        "change": "strengthened",
                        "before": copy.deepcopy(SUGGESTIVE),
                        "after": copy.deepcopy(SUPPORTED),
                        "note": "Larger comparison supports C1.",
                        "evidence_refs": [
                            {"path": "results.csv", "locator": "row=2"}
                        ],
                    },
                    {
                        "claim_id": "C2",
                        "change": "unchanged",
                        "before": copy.deepcopy(UNTESTED),
                        "after": copy.deepcopy(UNTESTED),
                        "note": "No new evidence for C2.",
                        "evidence_refs": [
                            {"path": "notes/round-02.md", "locator": "line=1"}
                        ],
                    },
                    {
                        "claim_id": "C3",
                        "change": "introduced",
                        "before": copy.deepcopy(UNTESTED),
                        "after": copy.deepcopy(SUGGESTIVE),
                        "note": "Robustness claim introduced.",
                        "evidence_refs": [
                            {"path": "notes/round-02.md", "locator": "line=1"}
                        ],
                    },
                ],
            },
        ],
    }


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def base_manifest() -> dict[str, str]:
    return {
        "README.md": digest("readme v1"),
        "a.csv": digest("a v1"),
        "b.csv": digest("b v1"),
        "results.csv": digest("results v1"),
        "analysis.py": digest("analysis v1"),
        "notes/round-01.md": digest("round 01"),
        "notes/round-02.md": digest("round 02"),
    }


def content_manifest(contents: dict[str, bytes]) -> dict[str, str]:
    return {
        path: hashlib.sha256(data).hexdigest() for path, data in contents.items()
    }


def make_trees(
    temp_root: str | Path,
    old_contents: dict[str, bytes],
    new_contents: dict[str, bytes],
) -> tuple[Path, Path, dict[str, str], dict[str, str]]:
    root = Path(temp_root)
    old_root = root / "old-snapshot"
    new_root = root / "project"
    for path, data in old_contents.items():
        target = old_root / "files" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    for path, data in new_contents.items():
        target = new_root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return (
        old_root,
        new_root,
        content_manifest(old_contents),
        content_manifest(new_contents),
    )


def crlf(data: bytes) -> bytes:
    return data.replace(b"\n", b"\r\n")


def cr(data: bytes) -> bytes:
    return data.replace(b"\n", b"\r")


def new_round_setup(
    previous: dict[str, str],
    audit: dict | None = None,
    label: str = "03",
    source: str = "notes/round-03.md",
) -> tuple[dict[str, str], list[str], list[dict]]:
    audit = make_audit() if audit is None else audit
    current = dict(previous)
    current[source] = digest(f"round {label}")
    sources = copy.deepcopy(audit["envelope"]["round_sources"])
    sources.append(
        {"id": label, "paths": [source], "note": f"Round {label} notes."}
    )
    round_ids = [round_item["id"] for round_item in audit["rounds"]] + [label]
    return current, round_ids, sources


def run_impact(
    previous: dict[str, str] | None = None,
    current: dict[str, str] | None = None,
    audit: object = _DEFAULT,
    **overrides,
) -> dict:
    if audit is _DEFAULT:
        audit = make_audit()
    if previous is None:
        previous = base_manifest()
    if current is None:
        current = dict(previous)
    rounds = audit.get("rounds") if isinstance(audit, dict) else []
    round_ids = (
        [round_item["id"] for round_item in rounds]
        if isinstance(rounds, list)
        and all(isinstance(item, dict) and "id" in item for item in rounds)
        else []
    )
    sources = None
    if isinstance(audit, dict):
        envelope = audit.get("envelope")
        if isinstance(envelope, dict):
            sources = copy.deepcopy(envelope.get("round_sources"))
    defaults = {
        "previous_round_ids": list(round_ids),
        "current_round_ids": list(round_ids),
        "previous_round_sources": copy.deepcopy(sources),
        "current_round_sources": copy.deepcopy(sources),
    }
    defaults.update(overrides)
    return analyze_change_impact(previous, current, audit, **defaults)


class ImpactTestCase(unittest.TestCase):
    def assert_json_safe(self, result: dict) -> None:
        self.assertEqual(json.loads(json.dumps(result)), result)

    def assert_mode(self, result: dict, mode: str) -> None:
        self.assertEqual(result["mode"], mode)
        self.assertEqual(result["recommendation"], mode)
        self.assertEqual(result["reaudit_required"], mode == MODE_FULL)
        self.assertEqual(result["full_audit_required"], mode == MODE_FULL)
        self.assertEqual(result["incremental_eligible"], mode == MODE_INCREMENTAL)
        self.assertEqual(result["reuse_allowed"], mode == MODE_REUSE)
        self.assertEqual(result["model_call_required"], mode != MODE_REUSE)
        self.assertEqual(result["audit_required"], mode != MODE_REUSE)

    def reason_codes(self, result: dict) -> set[str]:
        return set(result["reason_codes"])

    def ignored(self, result: dict) -> dict[str, dict]:
        return {entry["path"]: entry for entry in result["ignored_changes"]}

    def relevant(self, result: dict) -> dict[str, dict]:
        return {entry["path"]: entry for entry in result["relevant_changes"]}


class ChangeImpactTests(ImpactTestCase):
    def test_audit_fixture_is_schema_valid(self):
        self.assertEqual(validate_dataset(make_audit()), [])

    # ------------------------------------------------------------------
    # Critical README scenario and no-change reuse
    # ------------------------------------------------------------------

    def test_readme_only_change_reuses_prior_audit_without_model_call(self):
        previous = base_manifest()
        current = dict(previous)
        current["README.md"] = digest("readme v2")
        result = analyze_change_impact(previous, current, make_audit())
        self.assert_mode(result, MODE_REUSE)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "documentation_only")
        self.assertTrue(
            {"reuse_ignorable_changes", "documentation_only"}
            <= self.reason_codes(result)
        )
        self.assertEqual(result["changed_files"], ["README.md"])
        self.assertEqual(result["modified_files"], ["README.md"])
        self.assertEqual(result["ignored_files"], ["README.md"])
        self.assertEqual(result["relevant_files"], [])
        self.assertEqual(result["affected_round_ids"], [])
        self.assertEqual(result["affected_claim_ids"], [])
        self.assertEqual(result["affected_thread_ids"], [])
        ignored = self.ignored(result)
        self.assertEqual(len(ignored), 1)
        self.assertEqual(ignored["README.md"]["change"], "modified")
        self.assertEqual(ignored["README.md"]["reason"], REASON_DOCUMENTATION)
        self.assertFalse(ignored["README.md"]["old_audit_impact"])
        self.assertTrue(ignored["README.md"]["ignored"])
        self.assertEqual(result["relevant_changes"], [])
        self.assertTrue(result["summary"])
        self.assertTrue(
            any("without a model call" in line for line in result["summary"])
        )
        self.assertTrue(any("README.md" in line for line in result["summary"]))
        self.assertTrue(result["disclosure"])
        self.assertTrue(result["disclosure"][0].startswith("Prior round ids"))
        self.assertTrue(result["model_call_reason"].startswith("No model call required"))
        self.assertEqual(result["reused_round_ids"], ["01", "02"])
        self.assertEqual(result["reaudited_round_ids"], [])

    def test_no_change_reuses_prior_audit(self):
        previous = base_manifest()
        result = analyze_change_impact(previous, dict(previous), make_audit())
        self.assert_mode(result, MODE_REUSE)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "no_change")
        self.assertEqual(result["reason_codes"], ["no_change"])
        self.assertEqual(result["changed_files"], [])
        self.assertEqual(result["ignored_changes"], [])
        self.assertEqual(result["relevant_changes"], [])
        self.assertEqual(result["affected_round_ids"], [])
        self.assertEqual(result["affected_claim_ids"], [])
        self.assertEqual(result["renamed_files"], [])
        self.assertTrue(
            any("no snapshot" in line for line in result["summary"])
        )
        self.assertEqual(result["reused_round_ids"], ["01", "02"])
        self.assertEqual(result["reaudited_round_ids"], [])

    def test_documentation_and_metadata_changes_are_ignored(self):
        previous = base_manifest()
        doc_paths = [
            "README.md",
            "README_zh.md",
            "CHANGELOG.md",
            "LICENSE",
            "CITATION.cff",
            "CONTRIBUTING.md",
            ".gitignore",
            ".gitattributes",
            ".editorconfig",
            ".github/workflows/ci.yml",
            "docs/README.md",
            "nested/README.rst",
        ]
        for path in doc_paths:
            previous.setdefault(path, digest(f"{path} v1"))
        current = dict(previous)
        for path in (
            "README.md",
            "README_zh.md",
            "CHANGELOG.md",
            "LICENSE",
            "CITATION.cff",
            ".gitignore",
            ".gitattributes",
            ".editorconfig",
            "docs/README.md",
        ):
            current[path] = digest(f"{path} v2")
        current[".github/workflows/ci.yml"] = digest("ci v2")
        current["CONTRIBUTING.md"] = digest("contributing new")
        current["nested/README.rst"] = digest("nested readme new")
        result = run_impact(previous, current)
        self.assert_mode(result, MODE_REUSE)
        self.assert_json_safe(result)
        self.assertEqual(
            set(result["ignored_files"]),
            {path for path in current if current[path] != previous.get(path)},
        )
        self.assertEqual(result["relevant_files"], [])
        self.assertEqual(result["decision_reason"], "documentation_only")
        for entry in result["ignored_changes"]:
            self.assertEqual(entry["reason"], REASON_DOCUMENTATION)
            self.assertTrue(entry["ignored"])
        self.assertEqual(result["affected_claim_ids"], [])

    def test_documentation_like_code_and_unrecognized_files_remain_relevant(self):
        cases = [
            ("README_helper.py", REASON_RESEARCH, "research_material_changed"),
            ("docs/guide.md", REASON_RESEARCH, "research_material_changed"),
            ("Makefile", REASON_RESEARCH, "research_material_changed"),
            ("mystery.xyz", REASON_UNKNOWN, "unknown_material_changed"),
        ]
        for path, expected_reason, expected_code in cases:
            with self.subTest(path=path):
                previous = base_manifest()
                previous[path] = digest(f"{path} v1")
                current = dict(previous)
                current[path] = digest(f"{path} v2")
                result = run_impact(previous, current)
                self.assert_mode(result, MODE_FULL)
                self.assertIn(expected_code, self.reason_codes(result))
                entry = self.relevant(result)[path]
                self.assertEqual(entry["reason"], expected_reason)
                self.assertTrue(entry["old_audit_impact"])
                self.assertEqual(self.ignored(result), {})
                self.assertEqual(result["affected_claim_ids"], [])
                self.assertIn(path, result["old_audit_relevant_files"])
                self.assert_json_safe(result)

    # ------------------------------------------------------------------
    # README as monitored material
    # ------------------------------------------------------------------

    def test_readme_as_prior_round_source_requires_full_reaudit(self):
        audit = make_audit()
        audit["envelope"]["round_sources"][0]["paths"] = ["README.md"]
        previous = base_manifest()
        current = dict(previous)
        current["README.md"] = digest("readme v2")
        result = run_impact(previous, current, audit)
        self.assert_mode(result, MODE_FULL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "old_round_source_changed")
        self.assertIn("old_round_source_changed", self.reason_codes(result))
        self.assertNotIn("old_evidence_changed", self.reason_codes(result))
        entry = self.relevant(result)["README.md"]
        self.assertEqual(entry["reason"], REASON_ROUND_SOURCE)
        self.assertEqual(entry["old_source_round_ids"], ["01"])
        self.assertEqual(entry["evidence_round_ids"], [])
        self.assertEqual(result["affected_round_ids"], ["01"])
        self.assertEqual(result["affected_claim_ids"], ["C1", "C2"])
        self.assertEqual(result["affected_thread_ids"], ["T1"])
        self.assertEqual(result["affected_round_mapping"]["01"]["paths"], ["README.md"])
        self.assertEqual(
            result["affected_claim_mapping"]["C1"]["round_ids"], ["01"]
        )
        self.assertEqual(result["reused_round_ids"], [])
        self.assertEqual(result["reaudited_round_ids"], ["01", "02"])

    def test_readme_cited_by_round_claim_or_l3_assertion_requires_full_reaudit(self):
        scenarios = ("round", "claim", "l3")
        for via in scenarios:
            with self.subTest(via=via):
                audit = make_audit()
                if via == "round":
                    audit["rounds"][1]["evidence_refs"].append(
                        {"path": "README.md", "locator": "line=1"}
                    )
                elif via == "claim":
                    audit["rounds"][1]["claim_changes"][1]["evidence_refs"] = [
                        {"path": "README.md", "locator": "line=1"}
                    ]
                else:
                    audit["rounds"][1]["value_checks"] = [
                        {
                            "id": "V-02-1",
                            "statement": "Check the readme value.",
                            "assertions": [
                                {
                                    "path": "README.md",
                                    "locator": "line=1",
                                    "field": "value",
                                    "op": "approx",
                                    "expected": 1.0,
                                }
                            ],
                        }
                    ]
                previous = base_manifest()
                current = dict(previous)
                current["README.md"] = digest("readme v2")
                result = run_impact(previous, current, audit)
                self.assert_mode(result, MODE_FULL)
                self.assert_json_safe(result)
                self.assertEqual(result["decision_reason"], "old_evidence_changed")
                self.assertIn("old_evidence_changed", self.reason_codes(result))
                self.assertNotIn("old_round_source_changed", self.reason_codes(result))
                entry = self.relevant(result)["README.md"]
                self.assertEqual(entry["reason"], REASON_EVIDENCE)
                self.assertEqual(entry["evidence_round_ids"], ["02"])
                self.assertEqual(result["affected_round_ids"], ["02"])
                self.assertEqual(
                    result["affected_claim_ids"], ["C1", "C2", "C3"]
                )
                if via == "round":
                    self.assertEqual(entry["evidence_via"], ["round"])
                    self.assertEqual(entry["direct_claim_ids"], [])
                elif via == "claim":
                    self.assertEqual(entry["evidence_via"], ["claim_change"])
                    self.assertEqual(entry["evidence_claim_ids"], ["C2"])
                    self.assertEqual(entry["direct_claim_ids"], ["C2"])
                    self.assertEqual(
                        result["affected_claim_mapping"]["C2"][
                            "direct_evidence_paths"
                        ],
                        ["README.md"],
                    )
                else:
                    self.assertEqual(entry["evidence_via"], ["l3_assertion"])
                    self.assertEqual(entry["direct_claim_ids"], [])

    def test_readme_as_new_round_source_is_relevant_but_incremental(self):
        audit = make_audit()
        previous = base_manifest()
        current = dict(previous)
        current["README.md"] = digest("readme v2")
        sources = copy.deepcopy(audit["envelope"]["round_sources"])
        sources.append({"id": "03", "paths": ["README.md"], "note": "README round."})
        result = analyze_change_impact(
            previous,
            current,
            audit,
            previous_round_ids=["01", "02"],
            current_round_ids=["01", "02", "03"],
            previous_round_sources=audit["envelope"]["round_sources"],
            current_round_sources=sources,
        )
        self.assert_mode(result, MODE_INCREMENTAL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "new_rounds")
        entry = self.relevant(result)["README.md"]
        self.assertEqual(entry["reason"], REASON_ROUND_SOURCE)
        self.assertEqual(entry["old_audit_impact"], False)
        self.assertEqual(entry["new_round_ids"], ["03"])
        self.assertEqual(result["new_round_changes"][0]["path"], "README.md")
        self.assertEqual(result["affected_round_ids"], [])
        self.assertEqual(result["affected_claim_ids"], [])
        self.assertEqual(result["reused_round_ids"], ["01", "02"])
        self.assertEqual(result["reaudited_round_ids"], ["03"])

    # ------------------------------------------------------------------
    # New rounds
    # ------------------------------------------------------------------

    def test_new_round_only_is_incremental(self):
        previous = base_manifest()
        current, current_ids, current_sources = new_round_setup(previous)
        result = run_impact(
            previous,
            current,
            current_round_ids=current_ids,
            current_round_sources=current_sources,
        )
        self.assert_mode(result, MODE_INCREMENTAL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "new_rounds")
        self.assertEqual(
            result["reason_codes"],
            ["incremental_eligible", "new_rounds", "new_round_source_material"],
        )
        self.assertEqual(result["new_round_ids"], ["03"])
        self.assertEqual(result["removed_round_ids"], [])
        self.assertEqual(result["reused_round_ids"], ["01", "02"])
        self.assertEqual(result["reaudited_round_ids"], ["03"])
        self.assertEqual(result["affected_round_ids"], [])
        self.assertEqual(result["affected_claim_ids"], [])
        self.assertEqual(result["relevant_files"], ["notes/round-03.md"])
        self.assertEqual(result["ignored_files"], [])
        entry = self.relevant(result)["notes/round-03.md"]
        self.assertEqual(entry["reason"], REASON_ROUND_SOURCE)
        self.assertFalse(entry["old_audit_impact"])
        self.assertEqual(entry["new_round_ids"], ["03"])
        self.assertEqual([item["path"] for item in result["new_round_changes"]], ["notes/round-03.md"])
        self.assertEqual(result["affected_claim_mapping"], {})
        self.assertEqual(result["affected_round_mapping"], {})
        self.assertTrue(result["disclosure"])
        self.assertIn("new round(s) 03", result["model_call_reason"])
        self.assertIn("reused unchanged", result["model_call_reason"])

    def test_new_round_with_readme_change_is_incremental(self):
        previous = base_manifest()
        current, current_ids, current_sources = new_round_setup(previous)
        current["README.md"] = digest("readme v2")
        result = run_impact(
            previous,
            current,
            current_round_ids=current_ids,
            current_round_sources=current_sources,
        )
        self.assert_mode(result, MODE_INCREMENTAL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "new_rounds")
        self.assertTrue(
            {"incremental_eligible", "new_rounds", "documentation_only"}
            <= self.reason_codes(result)
        )
        ignored = self.ignored(result)
        self.assertEqual(list(ignored), ["README.md"])
        self.assertEqual(ignored["README.md"]["reason"], REASON_DOCUMENTATION)
        self.assertEqual(result["relevant_files"], ["notes/round-03.md"])
        self.assertTrue(
            any("README.md" in line for line in result["summary"])
        )
        self.assertEqual(result["affected_claim_ids"], [])

    def test_new_round_with_modified_old_evidence_requires_full_reaudit(self):
        previous = base_manifest()
        current, current_ids, current_sources = new_round_setup(previous)
        current["results.csv"] = digest("results v2")
        result = run_impact(
            previous,
            current,
            current_round_ids=current_ids,
            current_round_sources=current_sources,
        )
        self.assert_mode(result, MODE_FULL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "old_evidence_changed")
        self.assertIn("old_evidence_changed", self.reason_codes(result))
        self.assertEqual(result["new_round_ids"], ["03"])
        self.assertEqual(result["reused_round_ids"], [])
        self.assertEqual(result["reaudited_round_ids"], ["01", "02", "03"])
        self.assertEqual(result["affected_round_ids"], ["02"])
        self.assertEqual(result["affected_claim_ids"], ["C1", "C2", "C3"])
        relevant = self.relevant(result)
        self.assertEqual(relevant["results.csv"]["old_audit_impact"], True)
        self.assertEqual(relevant["notes/round-03.md"]["old_audit_impact"], False)

    def test_new_round_with_readme_cited_evidence_requires_full_reaudit(self):
        audit = make_audit()
        audit["rounds"][0]["evidence_refs"].append(
            {"path": "README.md", "locator": "line=1"}
        )
        previous = base_manifest()
        current, current_ids, current_sources = new_round_setup(previous, audit)
        current["README.md"] = digest("readme v2")
        result = run_impact(
            previous,
            current,
            audit,
            current_round_ids=current_ids,
            current_round_sources=current_sources,
        )
        self.assert_mode(result, MODE_FULL)
        self.assertEqual(result["decision_reason"], "old_evidence_changed")
        self.assertEqual(result["affected_round_ids"], ["01"])
        self.assertEqual(result["affected_claim_ids"], ["C1", "C2"])
        self.assertEqual(result["reaudited_round_ids"], ["01", "02", "03"])

    def test_new_round_with_added_file_under_prior_source_requires_full_reaudit(self):
        audit = make_audit()
        audit["envelope"]["round_sources"][1]["paths"] = ["notes/"]
        previous = base_manifest()
        current, current_ids, current_sources = new_round_setup(previous, audit)
        result = run_impact(
            previous,
            current,
            audit,
            current_round_ids=current_ids,
            current_round_sources=current_sources,
        )
        self.assert_mode(result, MODE_FULL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "old_round_source_changed")
        self.assertIn("old_round_source_changed", self.reason_codes(result))
        entry = self.relevant(result)["notes/round-03.md"]
        self.assertEqual(entry["old_source_round_ids"], ["02"])
        self.assertTrue(entry["old_audit_impact"])
        self.assertEqual(result["affected_round_ids"], ["02"])
        self.assertEqual(result["affected_claim_ids"], ["C1", "C2", "C3"])
        self.assertEqual(result["reaudited_round_ids"], ["01", "02", "03"])

    def test_new_round_with_changed_round_sources_requires_full_reaudit(self):
        audit = make_audit()
        previous = base_manifest()
        current, current_ids, current_sources = new_round_setup(previous, audit)
        current_sources[1]["paths"] = ["notes/"]
        result = run_impact(
            previous,
            current,
            audit,
            current_round_ids=current_ids,
            current_round_sources=current_sources,
        )
        self.assert_mode(result, MODE_FULL)
        self.assertEqual(result["decision_reason"], "round_sources_changed")
        self.assertIn("round_sources_changed", self.reason_codes(result))
        self.assertEqual(result["affected_round_ids"], ["02"])
        self.assertEqual(result["affected_claim_ids"], ["C1", "C2", "C3"])
        self.assertEqual(
            result["affected_round_mapping"]["02"]["source_mapping_changes"],
            {"previous": ["notes/round-02.md"], "current": ["notes/"]},
        )
        self.assertEqual(result["reaudited_round_ids"], ["01", "02", "03"])

    def test_new_round_with_no_prior_rounds_requires_full_audit(self):
        audit = make_audit()
        audit["rounds"] = []
        audit["envelope"]["round_ids"] = []
        audit["envelope"]["round_sources"] = []
        audit["claims"] = []
        previous = base_manifest()
        current = dict(previous)
        current["notes/round-01-new.md"] = digest("round 01 new")
        result = analyze_change_impact(
            previous,
            current,
            audit,
            previous_round_ids=[],
            current_round_ids=["01"],
            previous_round_sources={},
            current_round_sources={"01": ["notes/round-01-new.md"]},
        )
        self.assert_mode(result, MODE_FULL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "no_previous_rounds")
        self.assertIn("no_previous_rounds", self.reason_codes(result))
        self.assertEqual(result["new_round_ids"], ["01"])
        self.assertEqual(result["reused_round_ids"], [])
        self.assertEqual(result["reaudited_round_ids"], ["01"])
        entry = self.relevant(result)["notes/round-01-new.md"]
        self.assertEqual(entry["reason"], REASON_ROUND_SOURCE)
        self.assertFalse(entry["old_audit_impact"])

    # ------------------------------------------------------------------
    # Old sources, evidence and claims
    # ------------------------------------------------------------------

    def test_old_round_source_modified_or_removed_forces_full_reaudit(self):
        for change in ("modified", "removed"):
            with self.subTest(change=change):
                previous = base_manifest()
                current = dict(previous)
                if change == "modified":
                    current["notes/round-01.md"] = digest("round 01 v2")
                else:
                    del current["notes/round-01.md"]
                result = run_impact(previous, current)
                self.assert_mode(result, MODE_FULL)
                self.assert_json_safe(result)
                self.assertEqual(result["decision_reason"], "old_round_source_changed")
                self.assertIn("old_round_source_changed", self.reason_codes(result))
                self.assertNotIn("old_evidence_changed", self.reason_codes(result))
                entry = self.relevant(result)["notes/round-01.md"]
                self.assertEqual(entry["change"], change)
                self.assertEqual(entry["reason"], REASON_ROUND_SOURCE)
                self.assertEqual(entry["old_source_round_ids"], ["01"])
                self.assertEqual(result["affected_round_ids"], ["01"])
                self.assertEqual(result["affected_claim_ids"], ["C1", "C2"])
                self.assertEqual(result["affected_thread_ids"], ["T1"])

    def test_old_evidence_modified_or_removed_forces_full_reaudit(self):
        cases = [
            ("results.csv", "modified", ["02"], ["C1", "C2", "C3"]),
            ("results.csv", "removed", ["02"], ["C1", "C2", "C3"]),
            ("a.csv", "removed", ["01"], ["C1", "C2"]),
        ]
        for path, change, rounds, claims in cases:
            with self.subTest(path=path, change=change):
                previous = base_manifest()
                current = dict(previous)
                if change == "modified":
                    current[path] = digest(f"{path} v2")
                else:
                    del current[path]
                result = run_impact(previous, current)
                self.assert_mode(result, MODE_FULL)
                self.assert_json_safe(result)
                self.assertEqual(result["decision_reason"], "old_evidence_changed")
                self.assertIn("old_evidence_changed", self.reason_codes(result))
                entry = self.relevant(result)[path]
                self.assertEqual(entry["change"], change)
                self.assertEqual(entry["reason"], REASON_EVIDENCE)
                self.assertTrue(entry["old_audit_impact"])
                self.assertEqual(result["affected_round_ids"], rounds)
                self.assertEqual(result["affected_claim_ids"], claims)

    def test_round_only_evidence_change_ripples_to_claims_touched_by_round(self):
        previous = base_manifest()
        current = dict(previous)
        current["b.csv"] = digest("b v2")
        result = run_impact(previous, current)
        self.assert_mode(result, MODE_FULL)
        self.assert_json_safe(result)
        entry = self.relevant(result)["b.csv"]
        self.assertEqual(entry["reason"], REASON_EVIDENCE)
        self.assertEqual(entry["evidence_round_ids"], ["01"])
        self.assertEqual(entry["evidence_claim_ids"], [])
        self.assertEqual(result["affected_round_ids"], ["01"])
        self.assertEqual(result["affected_claim_ids"], ["C1", "C2"])
        self.assertEqual(result["affected_thread_ids"], ["T1"])
        mapping = result["affected_claim_mapping"]
        self.assertEqual(mapping["C1"]["round_ids"], ["01"])
        self.assertEqual(mapping["C1"]["direct_evidence_paths"], [])
        self.assertEqual(mapping["C1"]["paths"], ["b.csv"])
        self.assertEqual(mapping["C1"]["via"], ["affected_round"])
        self.assertEqual(mapping["C1"]["reasons"], ["evidence"])
        self.assertEqual(mapping["C2"]["recorded_changes"], [{"round_id": "01", "change": "introduced"}])
        self.assertNotIn("C3", mapping)
        self.assertEqual(
            result["affected_round_mapping"]["01"]["claim_ids"], ["C1", "C2"]
        )

    def test_affected_claim_mapping_for_direct_evidence(self):
        previous = base_manifest()
        current = dict(previous)
        current["a.csv"] = digest("a v2")
        result = run_impact(previous, current)
        mapping = result["affected_claim_mapping"]
        self.assertEqual(list(mapping), ["C1", "C2"])
        self.assertEqual(mapping["C1"]["round_ids"], ["01"])
        self.assertEqual(mapping["C1"]["paths"], ["a.csv"])
        self.assertEqual(mapping["C1"]["direct_evidence_paths"], ["a.csv"])
        self.assertEqual(mapping["C1"]["via"], ["affected_round", "claim_evidence"])
        self.assertEqual(
            mapping["C1"]["reasons"], ["evidence", "claim_evidence_changed"]
        )
        self.assertEqual(
            mapping["C1"]["recorded_changes"],
            [{"round_id": "01", "change": "introduced"}],
        )
        self.assertEqual(mapping["C1"]["thread_id"], "T1")
        self.assertNotIn("C3", mapping)
        self.assertEqual(result["affected_thread_ids"], ["T1"])

    def test_affected_claim_mapping_ripples_through_round_02(self):
        previous = base_manifest()
        current = dict(previous)
        current["results.csv"] = digest("results v2")
        result = run_impact(previous, current)
        mapping = result["affected_claim_mapping"]
        self.assertEqual(list(mapping), ["C1", "C2", "C3"])
        self.assertEqual(result["affected_round_ids"], ["02"])
        self.assertEqual(result["affected_thread_ids"], ["T1", "T2"])
        self.assertEqual(mapping["C1"]["direct_evidence_paths"], ["results.csv"])
        self.assertEqual(
            mapping["C1"]["recorded_changes"],
            [{"round_id": "02", "change": "strengthened"}],
        )
        self.assertEqual(mapping["C2"]["direct_evidence_paths"], [])
        self.assertEqual(mapping["C2"]["via"], ["affected_round"])
        self.assertEqual(
            mapping["C2"]["recorded_changes"],
            [{"round_id": "02", "change": "unchanged"}],
        )
        self.assertEqual(mapping["C3"]["direct_evidence_paths"], [])
        self.assertEqual(mapping["C3"]["thread_id"], "T2")
        self.assertEqual(
            mapping["C3"]["recorded_changes"],
            [{"round_id": "02", "change": "introduced"}],
        )
        self.assertEqual(
            result["affected_round_mapping"]["02"]["claim_ids"],
            ["C1", "C2", "C3"],
        )
        self.assertEqual(
            result["affected_round_mapping"]["02"]["thread_ids"],
            ["T1", "T2"],
        )
        self.assertEqual(
            result["affected_round_mapping"]["02"]["paths"],
            ["results.csv"],
        )

    def test_round_source_mapping_change_forces_full_reaudit(self):
        audit = make_audit()
        current_sources = copy.deepcopy(audit["envelope"]["round_sources"])
        current_sources[1]["paths"] = ["notes/"]
        previous = base_manifest()
        result = run_impact(
            previous,
            dict(previous),
            audit,
            current_round_sources=current_sources,
        )
        self.assert_mode(result, MODE_FULL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "round_sources_changed")
        self.assertIn("round_sources_changed", self.reason_codes(result))
        self.assertEqual(result["changed_files"], [])
        self.assertEqual(result["affected_round_ids"], ["02"])
        self.assertEqual(result["affected_claim_ids"], ["C1", "C2", "C3"])
        self.assertEqual(
            result["affected_round_mapping"]["02"]["source_mapping_changes"],
            {"previous": ["notes/round-02.md"], "current": ["notes/"]},
        )
        self.assertEqual(
            result["affected_round_mapping"]["02"]["paths"],
            ["notes/", "notes/round-02.md"],
        )
        self.assertEqual(result["reaudited_round_ids"], ["01", "02"])

    def test_round_source_mapping_removed_for_old_round_forces_full_reaudit(self):
        audit = make_audit()
        current_sources = [copy.deepcopy(audit["envelope"]["round_sources"][0])]
        previous = base_manifest()
        result = run_impact(
            previous,
            dict(previous),
            audit,
            current_round_sources=current_sources,
        )
        self.assert_mode(result, MODE_FULL)
        self.assertEqual(result["decision_reason"], "round_sources_changed")
        self.assertEqual(result["affected_round_ids"], ["02"])
        self.assertEqual(
            result["affected_round_mapping"]["02"]["source_mapping_changes"],
            {"previous": ["notes/round-02.md"], "current": None},
        )
        self.assertEqual(result["affected_claim_ids"], ["C1", "C2", "C3"])

    def test_round_timeline_change_forces_full_reaudit(self):
        cases = [
            (["01"], [{"id": "01", "paths": ["notes/round-01.md"]}], ["02"], []),
            (
                ["02", "01"],
                [
                    {"id": "02", "paths": ["notes/round-02.md"]},
                    {"id": "01", "paths": ["notes/round-01.md"]},
                ],
                [],
                [],
            ),
        ]
        for current_ids, current_sources, removed, new in cases:
            with self.subTest(current_ids=current_ids):
                audit = make_audit()
                previous = base_manifest()
                result = run_impact(
                    previous,
                    dict(previous),
                    audit,
                    current_round_ids=current_ids,
                    current_round_sources=current_sources,
                )
                self.assert_mode(result, MODE_FULL)
                self.assert_json_safe(result)
                self.assertEqual(result["decision_reason"], "round_timeline_changed")
                self.assertIn("round_timeline_changed", self.reason_codes(result))
                self.assertFalse(result["rounds"]["prefix_preserved"])
                self.assertEqual(result["removed_round_ids"], removed)
                self.assertEqual(result["new_round_ids"], new)
                self.assertEqual(result["affected_round_ids"], ["01", "02"])
                self.assertEqual(result["affected_claim_ids"], ["C1", "C2", "C3"])
                self.assertEqual(result["reaudited_round_ids"], current_ids)
                for round_id in ("01", "02"):
                    self.assertIn(
                        "round_timeline_changed",
                        result["affected_round_mapping"][round_id]["reasons"],
                    )

    # ------------------------------------------------------------------
    # Flags
    # ------------------------------------------------------------------

    def test_force_strict_and_goals_changed_force_full_reaudit(self):
        previous = base_manifest()
        for flag in ("force", "strict", "goals_changed"):
            with self.subTest(flag=flag):
                result = run_impact(
                    previous, dict(previous), **{flag: True}
                )
                self.assert_mode(result, MODE_FULL)
                self.assert_json_safe(result)
                expected = {
                    "force": "force_requested",
                    "strict": "strict_mode",
                    "goals_changed": "goals_changed",
                }[flag]
                self.assertEqual(result["decision_reason"], expected)
                self.assertIn(expected, self.reason_codes(result))
                self.assertTrue(result["flags"][flag])
                self.assertEqual(result["affected_round_ids"], [])
                self.assertEqual(result["affected_claim_ids"], [])
                self.assertEqual(result["changed_files"], [])
                self.assertEqual(result["reused_round_ids"], [])
                self.assertEqual(result["reaudited_round_ids"], ["01", "02"])

    def test_flags_force_full_even_with_only_readme_changed(self):
        previous = base_manifest()
        current = dict(previous)
        current["README.md"] = digest("readme v2")
        for flag in ("force", "strict", "goals_changed"):
            with self.subTest(flag=flag):
                result = run_impact(previous, current, **{flag: True})
                self.assert_mode(result, MODE_FULL)
                self.assertEqual(result["ignored_files"], ["README.md"])
                self.assertEqual(result["relevant_files"], [])
                self.assertEqual(
                    result["decision_reason"],
                    {
                        "force": "force_requested",
                        "strict": "strict_mode",
                        "goals_changed": "goals_changed",
                    }[flag],
                )

    # ------------------------------------------------------------------
    # Line endings and content checks
    # ------------------------------------------------------------------

    def test_line_endings_only_change_is_ignored_for_cited_evidence(self):
        variants = (("crlf", crlf), ("cr", cr))
        for name, transform in variants:
            with self.subTest(variant=name):
                old_contents = dict(BASE_TEXT)
                new_contents = dict(BASE_TEXT)
                new_contents["results.csv"] = transform(old_contents["results.csv"])
                with tempfile.TemporaryDirectory() as temp_root:
                    old_root, new_root, previous, current = make_trees(
                        temp_root, old_contents, new_contents
                    )
                    result = run_impact(
                        previous,
                        current,
                        old_snapshot_root=old_root,
                        project_root=new_root,
                    )
                    self.assert_mode(result, MODE_REUSE)
                    self.assert_json_safe(result)
                    self.assertEqual(result["decision_reason"], "line_endings_only")
                    self.assertTrue(
                        {"reuse_ignorable_changes", "line_endings_only"}
                        <= self.reason_codes(result)
                    )
                    entry = self.ignored(result)["results.csv"]
                    self.assertEqual(entry["reason"], REASON_LINE_ENDINGS)
                    self.assertEqual(entry["underlying_reason"], REASON_EVIDENCE)
                    self.assertEqual(
                        entry["content_check"]["status"], "line_endings_only"
                    )
                    self.assertFalse(entry["old_audit_impact"])
                    self.assertEqual(result["relevant_changes"], [])
                    self.assertEqual(result["affected_round_ids"], [])
                    self.assertEqual(result["affected_claim_ids"], [])
                    self.assertEqual(result["affected_thread_ids"], [])
                    self.assertEqual(
                        result["checks"]["line_endings_only_files"], ["results.csv"]
                    )
                    self.assertTrue(result["checks"]["old_snapshot_root_available"])
                    self.assertTrue(result["checks"]["project_root_available"])

    def test_line_endings_check_accepts_snapshot_files_directory_as_root(self):
        old_contents = dict(BASE_TEXT)
        new_contents = dict(BASE_TEXT)
        new_contents["analysis.py"] = crlf(old_contents["analysis.py"])
        with tempfile.TemporaryDirectory() as temp_root:
            old_root, new_root, previous, current = make_trees(
                temp_root, old_contents, new_contents
            )
            result = run_impact(
                previous,
                current,
                old_snapshot_root=old_root / "files",
                project_root=new_root,
            )
            self.assert_mode(result, MODE_REUSE)
            entry = self.ignored(result)["analysis.py"]
            self.assertEqual(entry["reason"], REASON_LINE_ENDINGS)
            self.assertEqual(
                entry["content_check"]["status"], "line_endings_only"
            )

    def test_line_endings_only_change_coexists_with_incremental_audit(self):
        old_contents = dict(BASE_TEXT)
        new_contents = dict(BASE_TEXT)
        new_contents["results.csv"] = crlf(old_contents["results.csv"])
        new_contents["README.md"] = b"# Demo\n\nChanged readme.\n"
        new_contents["notes/round-03.md"] = b"# Round 03\n\nNew notes.\n"
        with tempfile.TemporaryDirectory() as temp_root:
            old_root, new_root, previous, current = make_trees(
                temp_root, old_contents, new_contents
            )
            audit = make_audit()
            sources = copy.deepcopy(audit["envelope"]["round_sources"])
            sources.append(
                {"id": "03", "paths": ["notes/round-03.md"], "note": "Round 3."}
            )
            result = run_impact(
                previous,
                current,
                audit,
                current_round_ids=["01", "02", "03"],
                current_round_sources=sources,
                old_snapshot_root=old_root,
                project_root=new_root,
            )
            self.assert_mode(result, MODE_INCREMENTAL)
            self.assert_json_safe(result)
            self.assertEqual(result["decision_reason"], "new_rounds")
            self.assertTrue(
                {
                    "incremental_eligible",
                    "new_rounds",
                    "new_round_source_material",
                    "documentation_only",
                    "line_endings_only",
                }
                <= self.reason_codes(result)
            )
            ignored = self.ignored(result)
            self.assertEqual(set(ignored), {"README.md", "results.csv"})
            self.assertEqual(ignored["README.md"]["reason"], REASON_DOCUMENTATION)
            self.assertEqual(ignored["results.csv"]["reason"], REASON_LINE_ENDINGS)
            self.assertEqual(result["relevant_files"], ["notes/round-03.md"])
            self.assertEqual(result["affected_round_ids"], [])
            self.assertEqual(result["affected_claim_ids"], [])
            self.assertEqual(result["reused_round_ids"], ["01", "02"])
            self.assertEqual(result["reaudited_round_ids"], ["03"])
            self.assertEqual(
                {entry["path"] for entry in result["new_round_changes"]},
                {"notes/round-03.md"},
            )

    def test_unverified_modified_research_material_is_relevant(self):
        previous = base_manifest()
        current = dict(previous)
        current["analysis.py"] = digest("analysis v2")
        # No roots: the change cannot be proven to be formatting-only.
        result = run_impact(previous, current)
        self.assert_mode(result, MODE_FULL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "research_material_changed")
        self.assertIn("content_unverified", self.reason_codes(result))
        entry = self.relevant(result)["analysis.py"]
        self.assertEqual(entry["reason"], REASON_RESEARCH)
        self.assertEqual(entry["content_check"]["status"], "unavailable")
        self.assertEqual(
            result["checks"]["content_unverified_relevant_files"], ["analysis.py"]
        )
        self.assertFalse(result["checks"]["old_snapshot_root_available"])

    def test_missing_old_snapshot_file_or_hash_mismatch_is_conservative(self):
        old_contents = dict(BASE_TEXT)
        new_contents = dict(BASE_TEXT)
        new_contents["analysis.py"] = crlf(old_contents["analysis.py"])
        with tempfile.TemporaryDirectory() as temp_root:
            old_root, new_root, previous, current = make_trees(
                temp_root, old_contents, new_contents
            )
            # Missing old snapshot file.
            old_file = old_root / "files" / "analysis.py"
            saved = old_file.read_bytes()
            old_file.unlink()
            missing = run_impact(
                previous,
                current,
                old_snapshot_root=old_root,
                project_root=new_root,
            )
            self.assert_mode(missing, MODE_FULL)
            entry = self.relevant(missing)["analysis.py"]
            self.assertEqual(entry["content_check"]["status"], "unavailable")
            self.assertIn("missing", entry["content_check"]["detail"])
            self.assertEqual(entry["reason"], REASON_RESEARCH)
            # Corrupt hash: the snapshot no longer matches the prior manifest.
            old_file.write_bytes(saved + b"tampered\n")
            tampered = run_impact(
                previous,
                current,
                old_snapshot_root=old_root,
                project_root=new_root,
            )
            self.assert_mode(tampered, MODE_FULL)
            entry = self.relevant(tampered)["analysis.py"]
            self.assertEqual(entry["content_check"]["status"], "unavailable")
            self.assertIn("does not match", entry["content_check"]["detail"])
            self.assertEqual(
                tampered["checks"]["content_unverified_relevant_files"],
                ["analysis.py"],
            )

    def test_missing_project_root_is_conservative(self):
        old_contents = dict(BASE_TEXT)
        new_contents = dict(BASE_TEXT)
        new_contents["analysis.py"] = crlf(old_contents["analysis.py"])
        with tempfile.TemporaryDirectory() as temp_root:
            old_root, _new_root, previous, current = make_trees(
                temp_root, old_contents, new_contents
            )
            result = run_impact(
                previous,
                current,
                old_snapshot_root=old_root,
                project_root=None,
            )
            self.assert_mode(result, MODE_FULL)
            entry = self.relevant(result)["analysis.py"]
            self.assertEqual(entry["content_check"]["status"], "unavailable")
            self.assertIn("project root is unavailable", entry["content_check"]["detail"])

    def test_binary_files_are_not_treated_as_line_endings_only(self):
        old_contents = dict(BASE_TEXT)
        old_contents["data/table.xlsx"] = b"PK\x03\x04\r\nbinary\r\n"
        new_contents = dict(old_contents)
        new_contents["data/table.xlsx"] = b"PK\x03\x04\nbinary\n"
        with tempfile.TemporaryDirectory() as temp_root:
            old_root, new_root, previous, current = make_trees(
                temp_root, old_contents, new_contents
            )
            result = run_impact(
                previous,
                current,
                old_snapshot_root=old_root,
                project_root=new_root,
            )
            self.assert_mode(result, MODE_FULL)
            entry = self.relevant(result)["data/table.xlsx"]
            self.assertEqual(entry["reason"], REASON_RESEARCH)
            self.assertEqual(entry["content_check"]["status"], "not_text")
            self.assertIn(
                "content_unverified", self.reason_codes(result)
            )
            self.assertEqual(
                result["checks"]["non_text_modified_files"], ["data/table.xlsx"]
            )

    # ------------------------------------------------------------------
    # Renames
    # ------------------------------------------------------------------

    def test_same_content_rename_of_documentation_is_ignored(self):
        previous = base_manifest()
        current = dict(previous)
        del current["README.md"]
        current["README.rst"] = previous["README.md"]
        result = run_impact(previous, current)
        self.assert_mode(result, MODE_REUSE)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "documentation_only")
        self.assertEqual(
            result["changed_files"], ["README.md", "README.rst"]
        )
        self.assertEqual(len(result["renamed_files"]), 1)
        pair = result["renamed_files"][0]
        self.assertEqual(pair["removed_path"], "README.md")
        self.assertEqual(pair["added_path"], "README.rst")
        self.assertEqual(pair["sha256"], previous["README.md"])
        self.assertFalse(pair["relevant"])
        self.assertTrue(pair["ignored"])
        self.assertFalse(pair["monitored"])
        self.assertFalse(pair["old_audit_impact"])
        self.assertEqual(pair["affected_round_ids"], [])
        ignored = self.ignored(result)
        self.assertEqual(set(ignored), {"README.md", "README.rst"})
        for entry in ignored.values():
            self.assertEqual(entry["reason"], REASON_RENAME)
            self.assertEqual(entry["underlying_reason"], REASON_DOCUMENTATION)
            self.assertFalse(entry["old_audit_impact"])
        self.assertEqual(result["relevant_changes"], [])

    def test_same_content_rename_of_monitored_material_is_reported_and_full(self):
        previous = base_manifest()
        current = dict(previous)
        del current["results.csv"]
        current["data/results.csv"] = previous["results.csv"]
        audit_before = make_audit()
        result = run_impact(previous, current, audit_before)
        self.assert_mode(result, MODE_FULL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "old_evidence_changed")
        self.assertTrue(
            {"old_evidence_changed", "rename_same_content_changed"}
            <= self.reason_codes(result)
        )
        self.assertEqual(len(result["renamed_files"]), 1)
        pair = result["renamed_files"][0]
        self.assertEqual(pair["removed_path"], "results.csv")
        self.assertEqual(pair["added_path"], "data/results.csv")
        self.assertTrue(pair["monitored"])
        self.assertTrue(pair["relevant"])
        self.assertFalse(pair["ignored"])
        self.assertTrue(pair["old_audit_impact"])
        self.assertEqual(pair["affected_round_ids"], ["02"])
        self.assertEqual(pair["affected_claim_ids"], ["C1", "C2", "C3"])
        self.assertIn("not rewritten", pair["note"])
        relevant = self.relevant(result)
        self.assertEqual(set(relevant), {"results.csv", "data/results.csv"})
        self.assertEqual(relevant["results.csv"]["reason"], REASON_RENAME)
        self.assertEqual(
            relevant["results.csv"]["underlying_reason"], REASON_EVIDENCE
        )
        self.assertEqual(
            relevant["results.csv"]["old_source_round_ids"], []
        )
        self.assertEqual(relevant["data/results.csv"]["reason"], REASON_RENAME)
        self.assertEqual(result["ignored_changes"], [])
        # The prior audit cites the old path; the new path is never substituted.
        mapping = result["affected_claim_mapping"]
        self.assertEqual(mapping["C1"]["direct_evidence_paths"], ["results.csv"])
        self.assertNotIn("data/results.csv", mapping["C1"]["paths"])
        self.assertEqual(mapping["C2"]["direct_evidence_paths"], [])
        # Inputs were not rewritten.
        self.assertEqual(audit_before, make_audit())

    def test_same_content_rename_of_old_round_source_is_monitored(self):
        previous = base_manifest()
        current = dict(previous)
        del current["notes/round-01.md"]
        current["notes/round-01-renamed.md"] = previous["notes/round-01.md"]
        result = run_impact(previous, current)
        self.assert_mode(result, MODE_FULL)
        self.assertEqual(result["decision_reason"], "old_round_source_changed")
        self.assertTrue(
            {"old_round_source_changed", "rename_same_content_changed"}
            <= self.reason_codes(result)
        )
        pair = result["renamed_files"][0]
        self.assertTrue(pair["monitored"])
        self.assertEqual(pair["affected_round_ids"], ["01"])
        self.assertEqual(pair["affected_claim_ids"], ["C1", "C2"])
        self.assertEqual(result["affected_round_ids"], ["01"])
        self.assertEqual(result["affected_claim_ids"], ["C1", "C2"])

    def test_same_content_rename_of_unmapped_research_forces_full(self):
        previous = base_manifest()
        current = dict(previous)
        del current["analysis.py"]
        current["analysis_final.py"] = previous["analysis.py"]
        result = run_impact(previous, current)
        self.assert_mode(result, MODE_FULL)
        self.assert_json_safe(result)
        self.assertEqual(result["decision_reason"], "rename_same_content_changed")
        self.assertTrue(
            {"rename_same_content_changed", "research_material_changed"}
            <= self.reason_codes(result)
        )
        pair = result["renamed_files"][0]
        self.assertFalse(pair["monitored"])
        self.assertTrue(pair["old_audit_impact"])
        self.assertEqual(pair["affected_round_ids"], [])
        self.assertEqual(result["affected_round_ids"], [])
        self.assertEqual(
            result["affected_claim_ids"], []
        )
        self.assertEqual(result["ignored_changes"], [])

    def test_same_content_rename_reflected_in_relevant_changes(self):
        previous = base_manifest()
        current = dict(previous)
        del current["analysis.py"]
        current["analysis_final.py"] = previous["analysis.py"]
        result = run_impact(previous, current)
        relevant = self.relevant(result)
        self.assertEqual(set(relevant), {"analysis.py", "analysis_final.py"})
        for entry in relevant.values():
            self.assertEqual(entry["reason"], REASON_RENAME)
            self.assertTrue(entry["old_audit_impact"])
            self.assertTrue(entry["rename"] is not None)
        self.assertEqual(result["ignored_changes"], [])
        self.assert_json_safe(result)

    def test_documentation_rename_coexists_with_new_round_incremental(self):
        previous = base_manifest()
        current = dict(previous)
        del current["README.md"]
        current["README.rst"] = previous["README.md"]
        current["notes/round-03.md"] = digest("round 03")
        audit = make_audit()
        sources = copy.deepcopy(audit["envelope"]["round_sources"])
        sources.append(
            {"id": "03", "paths": ["notes/round-03.md"], "note": "Round 3."}
        )
        result = run_impact(
            previous,
            current,
            audit,
            current_round_ids=["01", "02", "03"],
            current_round_sources=sources,
        )
        self.assert_mode(result, MODE_INCREMENTAL)
        self.assert_json_safe(result)
        pair = result["renamed_files"][0]
        self.assertTrue(pair["ignored"])
        self.assertFalse(pair["relevant"])
        self.assertEqual(result["relevant_files"], ["notes/round-03.md"])
        self.assertEqual(
            set(result["ignored_files"]), {"README.md", "README.rst"}
        )
        self.assertEqual(result["affected_claim_ids"], [])
        self.assertEqual(result["new_round_ids"], ["03"])

    # ------------------------------------------------------------------
    # Missing baselines
    # ------------------------------------------------------------------

    def test_missing_previous_manifest_forces_conservative_full_audit(self):
        audit = make_audit()
        current = base_manifest()
        result = analyze_change_impact(None, current, audit)
        self.assert_mode(result, MODE_FULL)
        self.assert_json_safe(result)
        self.assertEqual(
            result["decision_reason"], "baseline_manifest_unavailable"
        )
        self.assertIn("baseline_manifest_unavailable", self.reason_codes(result))
        self.assertFalse(result["changed_files_known"])
        self.assertEqual(result["changed_files"], [])
        self.assertEqual(result["ignored_changes"], [])
        self.assertEqual(result["relevant_changes"], [])
        self.assertTrue(result["checks"]["previous_manifest_available"] is False)
        self.assertTrue(result["checks"]["previous_audit_available"] is True)
        self.assertEqual(result["reused_round_ids"], [])
        self.assertEqual(result["reaudited_round_ids"], ["01", "02"])

    def test_missing_or_malformed_previous_audit_blocks_reuse(self):
        previous = base_manifest()
        current = dict(previous)
        current["README.md"] = digest("readme v2")
        missing = run_impact(previous, current, audit=None)
        self.assert_mode(missing, MODE_FULL)
        self.assert_json_safe(missing)
        self.assertEqual(missing["decision_reason"], "no_previous_audit")
        self.assertIn("no_previous_audit", self.reason_codes(missing))
        self.assertEqual(missing["ignored_files"], ["README.md"])
        self.assertEqual(missing["affected_claim_ids"], [])
        self.assertEqual(missing["reused_round_ids"], [])
        malformed = run_impact(previous, current, audit={})
        self.assert_mode(malformed, MODE_FULL)
        self.assertEqual(
            malformed["decision_reason"], "previous_audit_unavailable"
        )
        self.assertIn("previous_audit_unavailable", malformed["reason_codes"])
        self.assertFalse(malformed["checks"]["previous_audit_available"])

    # ------------------------------------------------------------------
    # Shapes, packaging and boundaries
    # ------------------------------------------------------------------

    def test_pack_manifest_shape_and_mapping_round_sources_are_accepted(self):
        previous = base_manifest()
        current = dict(previous)
        current["README.md"] = digest("readme v2")
        previous_manifest = {
            "files": [
                {"path": path, "sha256": value}
                for path, value in previous.items()
            ]
        }
        current_manifest = {
            "files": [
                {"path": path, "sha256": value}
                for path, value in current.items()
            ]
        }
        audit = make_audit()
        sources = {
            source["id"]: list(source["paths"])
            for source in audit["envelope"]["round_sources"]
        }
        result = analyze_change_impact(
            previous_manifest,
            current_manifest,
            audit,
            previous_round_ids=["01", "02"],
            current_round_ids=["01", "02"],
            previous_round_sources=sources,
            current_round_sources=sources,
        )
        self.assert_mode(result, MODE_REUSE)
        self.assertEqual(result["ignored_files"], ["README.md"])
        self.assert_json_safe(result)

    def test_inputs_are_not_mutated_and_result_is_json_safe(self):
        previous = base_manifest()
        current = dict(previous)
        current["README.md"] = digest("readme v2")
        current["analysis.py"] = digest("analysis v2")
        audit = make_audit()
        previous_before = copy.deepcopy(previous)
        current_before = copy.deepcopy(current)
        audit_before = copy.deepcopy(audit)
        result = run_impact(previous, current, audit, strict=True)
        self.assertEqual(previous, previous_before)
        self.assertEqual(current, current_before)
        self.assertEqual(audit, audit_before)
        self.assertEqual(json.loads(json.dumps(result)), result)
        expected_keys = {
            "impact_version",
            "mode",
            "recommendation",
            "decision_reason",
            "reason_codes",
            "reasons",
            "summary",
            "disclosure",
            "model_call_required",
            "model_call_reason",
            "reaudit_required",
            "full_audit_required",
            "audit_required",
            "incremental_eligible",
            "reuse_allowed",
            "reused_round_ids",
            "reaudited_round_ids",
            "new_round_ids",
            "removed_round_ids",
            "affected_round_ids",
            "affected_claim_ids",
            "affected_thread_ids",
            "changed_files",
            "added_files",
            "modified_files",
            "removed_files",
            "ignored_files",
            "relevant_files",
            "old_audit_relevant_files",
            "ignored_changes",
            "relevant_changes",
            "new_round_changes",
            "classifications",
            "renamed_files",
            "affected_claim_mapping",
            "affected_round_mapping",
            "rounds",
            "flags",
            "checks",
        }
        self.assertTrue(expected_keys <= set(result))
        self.assertIsInstance(result["summary"], list)
        self.assertTrue(all(isinstance(line, str) for line in result["summary"]))
        self.assertIsInstance(result["reasons"], list)
        self.assertTrue(all(isinstance(line, str) for line in result["reasons"]))
        for entry in result["classifications"]:
            self.assertIn("path", entry)
            self.assertIn("change", entry)
            self.assertIn("reason", entry)
            self.assertIsInstance(entry["relevant"], bool)
            self.assertIsInstance(entry["ignored"], bool)
            self.assertIsInstance(entry["old_audit_impact"], bool)

    def test_invalid_inputs_raise_impact_error(self):
        previous = base_manifest()
        audit = make_audit()
        with self.assertRaises(ImpactError):
            analyze_change_impact(previous, None, audit)
        with self.assertRaises(ImpactError):
            analyze_change_impact({"../escape.csv": "x"}, dict(previous), audit)
        with self.assertRaises(ImpactError):
            analyze_change_impact(
                {"C:\\absolute\\path.csv": "x"}, dict(previous), audit
            )
        with self.assertRaises(ImpactError):
            analyze_change_impact(
                previous,
                dict(previous),
                audit,
                previous_round_sources=[
                    {"id": "01", "paths": ["a"]},
                    {"id": "01", "paths": ["b"]},
                ],
            )

    def test_content_check_limit_constant_is_positive(self):
        self.assertGreater(MAX_CONTENT_CHECK_BYTES, 0)
        self.assertIsInstance(MAX_CONTENT_CHECK_BYTES, int)


if __name__ == "__main__":
    unittest.main()
