"""Validation for the deliberately explicit audit record."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any

from .protocol import (
    DEFAULT_PROTOCOL,
    GATE_STATUSES,
    normalize_protocol,
    validate_protocol,
)

SCHEMA_VERSION = "0.7"
GOAL_LEVELS = ("ultimate", "stage")
GOAL_STATUSES = ("existing", "pending")
REVIEW_STATUSES = ("ai_draft", "human_reviewed")
CALIBRATION_DECISIONS = ("confirm", "revise", "uncertain")
CORRECTION_KEYS = ("primary_effect", "effects", "summary", "thread_ids")
CLAIM_EVIDENCE_STATES = (
    "untested",
    "insufficient",
    "suggestive",
    "mixed",
    "supported",
    "contested",
)
CLAIM_DISPOSITIONS = ("proposed", "active", "narrowed", "disputed", "retired")
CLAIM_MATURITY_STATES = ("unassessed", "provisional", "tested", "replicated")
CLAIM_CHANGE_TYPES = (
    "introduced",
    "strengthened",
    "weakened",
    "narrowed",
    "unchanged",
    "withdrawn",
)
CLAIM_STATE_KEYS = ("evidence", "scope", "disposition", "maturity")
CLAIM_BASIS_KINDS = (
    "support_gained",
    "counterevidence",
    "boundary_identified",
    "question_resolved",
)
GATE_BASIS_KINDS = ("maturity_check", "alternative_excluded")
EFFECT_BASIS_KINDS = CLAIM_BASIS_KINDS + GATE_BASIS_KINDS
VALUE_OPS = ("eq", "ne", "lt", "le", "gt", "ge", "approx")


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _safe_relative_path(value: Any) -> bool:
    if not _nonempty_str(value) or "\\" in value:
        return False
    path = PurePosixPath(value)
    return not path.is_absolute() and ".." not in path.parts


def _validate_claim_state(
    state: Any, prefix: str, errors: list[str]
) -> dict[str, str] | None:
    if not isinstance(state, Mapping):
        errors.append(f"{prefix} must be an object")
        return None
    valid = True
    if state.get("evidence") not in CLAIM_EVIDENCE_STATES:
        errors.append(
            f"{prefix}.evidence must be one of {CLAIM_EVIDENCE_STATES}"
        )
        valid = False
    if not _nonempty_str(state.get("scope")):
        errors.append(f"{prefix}.scope must be a non-empty string")
        valid = False
    if state.get("disposition") not in CLAIM_DISPOSITIONS:
        errors.append(
            f"{prefix}.disposition must be one of {CLAIM_DISPOSITIONS}"
        )
        valid = False
    if state.get("maturity") not in CLAIM_MATURITY_STATES:
        errors.append(
            f"{prefix}.maturity must be one of {CLAIM_MATURITY_STATES}"
        )
        valid = False
    if not valid:
        return None
    return {key: state[key] for key in CLAIM_STATE_KEYS}


def _claim_state_tuple(state: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(state[key] for key in CLAIM_STATE_KEYS)


def _validate_label(
    label: Any,
    prefix: str,
    effect_ids: set[str],
    thread_ids: set[str],
    errors: list[str],
) -> dict[str, Any] | None:
    if not isinstance(label, Mapping):
        errors.append(f"{prefix} must be an object")
        return None
    primary = label.get("primary_effect")
    effects = label.get("effects")
    threads = label.get("thread_ids")
    valid = True
    if not isinstance(primary, str) or primary not in effect_ids:
        errors.append(f"{prefix}.primary_effect is not a valid effect")
        valid = False
    if not isinstance(effects, list) or not effects:
        errors.append(f"{prefix}.effects must be a non-empty list")
        valid = False
    else:
        if any(not isinstance(effect, str) for effect in effects):
            errors.append(f"{prefix}.effects must contain effect ids")
            valid = False
        elif any(effect not in effect_ids for effect in effects):
            errors.append(f"{prefix}.effects contains an unknown effect")
            valid = False
        if all(isinstance(effect, str) for effect in effects) and len(
            set(effects)
        ) != len(effects):
            errors.append(f"{prefix}.effects must not contain duplicates")
            valid = False
        if isinstance(primary, str) and primary not in effects:
            errors.append(f"{prefix}.primary_effect must be in effects")
            valid = False
    if not isinstance(threads, list) or not threads:
        errors.append(f"{prefix}.thread_ids must be a non-empty list")
        valid = False
    else:
        if any(not _nonempty_str(tid) for tid in threads):
            errors.append(f"{prefix}.thread_ids must contain non-empty strings")
            valid = False
        elif any(tid not in thread_ids for tid in threads):
            errors.append(f"{prefix}.thread_ids contains an unknown thread")
            valid = False
    if not valid:
        return None
    return {
        "primary_effect": primary,
        "effects": list(effects),
        "thread_ids": list(threads),
    }


def _validate_effect_basis(
    round_item: Mapping[str, Any],
    prefix: str,
    round_effects: list[Any],
    round_claim_changes: Mapping[str, Mapping[str, Any]],
    gate_statuses: Mapping[str, str],
    effect_ids: set[str],
    errors: list[str],
) -> None:
    raw_basis = round_item.get("effect_basis", [])
    if not isinstance(raw_basis, list):
        errors.append(f"{prefix}.effect_basis must be a list")
        return
    verified: list[tuple[str, str]] = []
    for index, item in enumerate(raw_basis):
        item_prefix = f"{prefix}.effect_basis[{index}]"
        if not isinstance(item, Mapping):
            errors.append(f"{item_prefix} must be an object")
            continue
        effect = item.get("effect")
        basis = item.get("basis")
        note = item.get("note")
        item_valid = True
        if not isinstance(effect, str) or effect not in effect_ids:
            errors.append(f"{item_prefix}.effect is not a valid effect")
            item_valid = False
        elif effect not in round_effects:
            errors.append(f"{item_prefix}.effect must be in this round's effects")
            item_valid = False
        if basis not in EFFECT_BASIS_KINDS:
            errors.append(
                f"{item_prefix}.basis must be one of {EFFECT_BASIS_KINDS}"
            )
            item_valid = False
        if not _nonempty_str(note):
            errors.append(f"{item_prefix}.note must be a non-empty string")
            item_valid = False

        if basis in CLAIM_BASIS_KINDS:
            claim_id = item.get("claim_id")
            if not _nonempty_str(claim_id):
                errors.append(
                    f"{item_prefix}.claim_id must be a non-empty string for {basis}"
                )
                item_valid = False
            else:
                change = round_claim_changes.get(claim_id)
                if change is None:
                    errors.append(
                        f"{item_prefix}.claim_id must name a claim change in this round"
                    )
                    item_valid = False
                else:
                    change_type = change.get("change")
                    before = change.get("before")
                    after = change.get("after")
                    if basis == "support_gained" and change_type != "strengthened":
                        errors.append(
                            f"{item_prefix} is support_gained but claim {claim_id} "
                            "is not strengthened in this round"
                        )
                        item_valid = False
                    elif basis == "counterevidence" and change_type not in (
                        "weakened",
                        "withdrawn",
                    ):
                        errors.append(
                            f"{item_prefix} is counterevidence but claim {claim_id} "
                            "is not weakened or withdrawn in this round"
                        )
                        item_valid = False
                    elif basis == "boundary_identified" and change_type != "narrowed":
                        errors.append(
                            f"{item_prefix} is boundary_identified but claim {claim_id} "
                            "is not narrowed in this round"
                        )
                        item_valid = False
                    elif basis == "question_resolved":
                        if change_type != "strengthened":
                            errors.append(
                                f"{item_prefix} is question_resolved but claim "
                                f"{claim_id} is not strengthened in this round"
                            )
                            item_valid = False
                        elif not (
                            isinstance(before, Mapping)
                            and isinstance(after, Mapping)
                            and before.get("disposition") in ("proposed", "disputed")
                            and after.get("disposition") == "active"
                        ):
                            errors.append(
                                f"{item_prefix} is question_resolved but claim "
                                f"{claim_id} does not move from proposed/disputed to active"
                            )
                            item_valid = False
        elif basis in GATE_BASIS_KINDS:
            gate_id = item.get("gate_id")
            if not _nonempty_str(gate_id):
                errors.append(
                    f"{item_prefix}.gate_id must be a non-empty string for {basis}"
                )
                item_valid = False
            elif gate_statuses.get(gate_id) != "passed":
                errors.append(
                    f"{item_prefix}.gate_id must name a passed gate in this round"
                )
                item_valid = False

        if item_valid:
            verified.append((effect, basis))

    for effect in ("deepen", "correct"):
        if effect not in round_effects:
            continue
        matching = [basis for item_effect, basis in verified if item_effect == effect]
        if not matching:
            errors.append(
                f"{prefix} has effect '{effect}' but no verified effect_basis entry"
            )
        elif effect == "correct" and not any(
            basis in ("counterevidence", "boundary_identified") for basis in matching
        ):
            errors.append(
                f"{prefix} has effect 'correct' but no counterevidence or "
                "boundary_identified basis"
            )


def _finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _validate_value_checks(
    round_item: Mapping[str, Any],
    prefix: str,
    errors: list[str],
    allowed_paths: set[str] | None = None,
) -> None:
    raw_checks = round_item.get("value_checks", [])
    if not isinstance(raw_checks, list):
        errors.append(f"{prefix}.value_checks must be a list")
        return
    seen_ids: set[str] = set()
    for check_index, check in enumerate(raw_checks):
        check_prefix = f"{prefix}.value_checks[{check_index}]"
        if not isinstance(check, Mapping):
            errors.append(f"{check_prefix} must be an object")
            continue
        check_id = check.get("id")
        if not _nonempty_str(check_id):
            errors.append(f"{check_prefix}.id must be a non-empty string")
        elif check_id in seen_ids:
            errors.append(f"{check_prefix}.id is duplicated in this round")
        else:
            seen_ids.add(check_id)
        if not _nonempty_str(check.get("statement")):
            errors.append(f"{check_prefix}.statement must be a non-empty string")
        if "note" in check and not isinstance(check["note"], str):
            errors.append(f"{check_prefix}.note must be a string")
        assertions = check.get("assertions")
        if not isinstance(assertions, list) or not assertions:
            errors.append(f"{check_prefix}.assertions must be a non-empty list")
            continue
        for assertion_index, assertion in enumerate(assertions):
            assertion_prefix = f"{check_prefix}.assertions[{assertion_index}]"
            if not isinstance(assertion, Mapping):
                errors.append(f"{assertion_prefix} must be an object")
                continue
            if not _safe_relative_path(assertion.get("path")):
                errors.append(
                    f"{assertion_prefix}.path must be a safe forward-slash relative path"
                )
            elif (
                allowed_paths is not None
                and assertion["path"] not in allowed_paths
            ):
                errors.append(
                    f"{assertion_prefix}.path must also be cited in this round's "
                    "evidence_refs or claim_changes"
                )
            if not _nonempty_str(assertion.get("locator")):
                errors.append(f"{assertion_prefix}.locator must be a non-empty string")
            if "field" in assertion and not _nonempty_str(assertion["field"]):
                errors.append(f"{assertion_prefix}.field must be a non-empty string")
            if assertion.get("op") not in VALUE_OPS:
                errors.append(
                    f"{assertion_prefix}.op must be one of {VALUE_OPS}"
                )
            if not _finite_number(assertion.get("expected")):
                errors.append(
                    f"{assertion_prefix}.expected must be a finite number"
                )
            if "tolerance" in assertion:
                tolerance = assertion["tolerance"]
                if not _finite_number(tolerance) or tolerance < 0:
                    errors.append(
                        f"{assertion_prefix}.tolerance must be a non-negative finite number"
                    )


def validate_dataset(data: Mapping[str, Any]) -> list[str]:
    """Return all validation errors. Empty list means the record is usable."""
    if not isinstance(data, Mapping):
        return ["dataset must be a JSON object"]

    errors: list[str] = []
    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION!r}")

    protocol = DEFAULT_PROTOCOL
    if "protocol" in data:
        protocol_errors = validate_protocol(data["protocol"])
        errors.extend(protocol_errors)
        if not protocol_errors:
            protocol = normalize_protocol(data["protocol"])
    effect_ids = {effect["id"] for effect in protocol["effects"]}
    evidence_required = {
        effect["id"]: effect["requires_evidence"] for effect in protocol["effects"]
    }
    gate_ids = {gate["id"] for gate in protocol["maturity_gates"]}

    project = data.get("project")
    if not isinstance(project, Mapping):
        errors.append("project must be an object")
    else:
        for key in ("id", "title"):
            if not _nonempty_str(project.get(key)):
                errors.append(f"project.{key} must be a non-empty string")

    review = data.get("review")
    if not isinstance(review, Mapping) or review.get("status") not in REVIEW_STATUSES:
        errors.append("review.status must be 'ai_draft' or 'human_reviewed'")

    envelope = data.get("envelope")
    envelope_ids: list[str] = []
    if not isinstance(envelope, Mapping):
        errors.append("envelope must be an object")
    else:
        for key in ("id", "name"):
            if not _nonempty_str(envelope.get(key)):
                errors.append(f"envelope.{key} must be a non-empty string")
        if not isinstance(envelope.get("version"), int) or envelope.get("version", 0) < 1:
            errors.append("envelope.version must be a positive integer")
        if not isinstance(envelope.get("extends_future"), bool):
            errors.append("envelope.extends_future must be a boolean")
        raw_ids = envelope.get("round_ids")
        if not isinstance(raw_ids, list):
            errors.append("envelope.round_ids must be a list")
        elif any(not _nonempty_str(item) for item in raw_ids):
            errors.append("envelope.round_ids must contain only non-empty strings")
        else:
            envelope_ids = raw_ids
            if len(set(envelope_ids)) != len(envelope_ids):
                errors.append("envelope.round_ids contains duplicates")

        raw_sources = envelope.get("round_sources")
        if raw_sources is not None:
            if not isinstance(raw_sources, list):
                errors.append("envelope.round_sources must be a list")
            else:
                source_ids: list[str] = []
                for index, source in enumerate(raw_sources):
                    prefix = f"envelope.round_sources[{index}]"
                    if not isinstance(source, Mapping):
                        errors.append(f"{prefix} must be an object")
                        continue
                    source_id = source.get("id")
                    if not _nonempty_str(source_id):
                        errors.append(f"{prefix}.id must be a non-empty string")
                    elif source_id in source_ids:
                        errors.append(f"duplicate round source id: {source_id}")
                    else:
                        source_ids.append(source_id)
                        if source_id not in envelope_ids:
                            errors.append(
                                f"{prefix}.id must name a round in envelope.round_ids"
                            )
                    paths = source.get("paths")
                    if not isinstance(paths, list) or not paths:
                        errors.append(f"{prefix}.paths must be a non-empty list")
                    else:
                        seen_paths: set[str] = set()
                        for path_index, path in enumerate(paths):
                            path_prefix = f"{prefix}.paths[{path_index}]"
                            if not _safe_relative_path(path):
                                errors.append(
                                    f"{path_prefix} must be a safe forward-slash relative path"
                                )
                            elif path in seen_paths:
                                errors.append(f"{path_prefix} is duplicated")
                            else:
                                seen_paths.add(path)
                    if "note" in source and not isinstance(source["note"], str):
                        errors.append(f"{prefix}.note must be a string")
                if envelope_ids and set(source_ids) != set(envelope_ids):
                    errors.append(
                        "envelope.round_sources must cover every declared round id"
                    )

    declared_goal_ids: set[str] = set()
    goals = data.get("goals")
    if not isinstance(goals, list):
        errors.append("goals must be a list")
    else:
        for index, goal in enumerate(goals):
            prefix = f"goals[{index}]"
            if not isinstance(goal, Mapping):
                errors.append(f"{prefix} must be an object")
                continue
            gid = goal.get("id")
            if not _nonempty_str(gid):
                errors.append(f"{prefix}.id must be a non-empty string")
            elif gid in declared_goal_ids:
                errors.append(f"duplicate goal id: {gid}")
            else:
                declared_goal_ids.add(gid)
            if goal.get("level") not in GOAL_LEVELS:
                errors.append(f"{prefix}.level must be one of {GOAL_LEVELS}")
            if goal.get("status") not in GOAL_STATUSES:
                errors.append(f"{prefix}.status must be one of {GOAL_STATUSES}")
            if goal.get("status") == "existing" and not _nonempty_str(goal.get("statement")):
                errors.append(f"{prefix}.statement is required for an existing goal")
            if not isinstance(goal.get("success_conditions"), list):
                errors.append(f"{prefix}.success_conditions must be a list")

    threads = data.get("threads")
    thread_ids: set[str] = set()
    if not isinstance(threads, list):
        errors.append("threads must be a list")
    else:
        for index, thread in enumerate(threads):
            prefix = f"threads[{index}]"
            if not isinstance(thread, Mapping):
                errors.append(f"{prefix} must be an object")
                continue
            tid = thread.get("id")
            if not _nonempty_str(tid):
                errors.append(f"{prefix}.id must be a non-empty string")
            elif tid in thread_ids:
                errors.append(f"duplicate thread id: {tid}")
            else:
                thread_ids.add(tid)
            if not _nonempty_str(thread.get("name")):
                errors.append(f"{prefix}.name must be a non-empty string")
            if "goal_ids" in thread:
                raw_goal_ids = thread["goal_ids"]
                if not isinstance(raw_goal_ids, list) or not raw_goal_ids:
                    errors.append(
                        f"{prefix}.goal_ids must be a non-empty list of goal ids"
                    )
                elif any(not _nonempty_str(goal_id) for goal_id in raw_goal_ids):
                    errors.append(
                        f"{prefix}.goal_ids must contain only non-empty strings"
                    )
                else:
                    seen_goal_ids: set[str] = set()
                    for goal_id in raw_goal_ids:
                        if goal_id in seen_goal_ids:
                            errors.append(
                                f"{prefix}.goal_ids contains duplicate goal id: "
                                f"{goal_id}"
                            )
                            continue
                        seen_goal_ids.add(goal_id)
                        if goal_id not in declared_goal_ids:
                            errors.append(
                                f"{prefix}.goal_ids references an unknown goal id: "
                                f"{goal_id}"
                            )

    claims = data.get("claims")
    claim_threads: dict[str, str] = {}
    if not isinstance(claims, list):
        errors.append("claims must be a list")
    else:
        for index, claim in enumerate(claims):
            prefix = f"claims[{index}]"
            if not isinstance(claim, Mapping):
                errors.append(f"{prefix} must be an object")
                continue
            claim_id = claim.get("id")
            if not _nonempty_str(claim_id):
                errors.append(f"{prefix}.id must be a non-empty string")
            elif claim_id in claim_threads:
                errors.append(f"duplicate claim id: {claim_id}")
            else:
                claim_threads[claim_id] = claim.get("thread_id", "")
            if not _nonempty_str(claim.get("statement")):
                errors.append(f"{prefix}.statement must be a non-empty string")
            claim_thread = claim.get("thread_id")
            if not _nonempty_str(claim_thread):
                errors.append(f"{prefix}.thread_id must be a non-empty string")
            elif claim_thread not in thread_ids:
                errors.append(f"{prefix}.thread_id names an unknown thread")

    rounds = data.get("rounds")
    round_ids: list[str] = []
    rounds_by_id: dict[str, Mapping[str, Any]] = {}
    previous_claim_states: dict[str, tuple[str, ...]] = {}
    changed_claim_ids: set[str] = set()
    if not isinstance(rounds, list):
        errors.append("rounds must be a list")
    else:
        for index, round_item in enumerate(rounds):
            prefix = f"rounds[{index}]"
            if not isinstance(round_item, Mapping):
                errors.append(f"{prefix} must be an object")
                continue
            rid = round_item.get("id")
            if not _nonempty_str(rid):
                errors.append(f"{prefix}.id must be a non-empty string")
            elif rid in round_ids:
                errors.append(f"duplicate round id: {rid}")
            else:
                round_ids.append(rid)
                rounds_by_id[rid] = round_item
            if not _nonempty_str(round_item.get("title")):
                errors.append(f"{prefix}.title must be a non-empty string")
            if not _nonempty_str(round_item.get("summary")):
                errors.append(f"{prefix}.summary must be a non-empty string")
            effects = round_item.get("effects")
            primary = round_item.get("primary_effect")
            if not isinstance(effects, list) or not effects:
                errors.append(f"{prefix}.effects must be a non-empty list")
            else:
                if any(not isinstance(effect, str) for effect in effects):
                    errors.append(f"{prefix}.effects must contain effect ids")
                elif any(effect not in effect_ids for effect in effects):
                    errors.append(f"{prefix}.effects contains an unknown effect")
                if all(isinstance(effect, str) for effect in effects) and len(
                    set(effects)
                ) != len(effects):
                    errors.append(f"{prefix}.effects must not contain duplicates")
                if primary not in effects:
                    errors.append(f"{prefix}.primary_effect must be in effects")
            primary_is_valid = isinstance(primary, str) and primary in effect_ids
            if not primary_is_valid:
                errors.append(f"{prefix}.primary_effect is not a valid effect")
            round_effects = effects if isinstance(effects, list) else []
            round_gate_statuses: dict[str, str] = {}
            round_claim_changes: dict[str, Mapping[str, Any]] = {}
            round_evidence_paths: set[str] = set()
            refs = round_item.get("evidence_refs")
            if not isinstance(refs, list):
                errors.append(f"{prefix}.evidence_refs must be a list")
            else:
                if (
                    primary_is_valid
                    and primary in evidence_required
                    and evidence_required[primary]
                    and not refs
                ):
                    errors.append(f"{prefix} needs at least one evidence reference")
                for ref_index, ref in enumerate(refs):
                    ref_prefix = f"{prefix}.evidence_refs[{ref_index}]"
                    if not isinstance(ref, Mapping):
                        errors.append(f"{ref_prefix} must be an object")
                        continue
                    if not _safe_relative_path(ref.get("path")):
                        errors.append(
                            f"{ref_prefix}.path must be a safe forward-slash relative path"
                        )
                    if not _nonempty_str(ref.get("locator")):
                        errors.append(f"{ref_prefix}.locator must be a non-empty string")
                    if isinstance(ref, Mapping) and isinstance(ref.get("path"), str):
                        round_evidence_paths.add(ref["path"])

            gates = round_item.get("gates")
            if gates is not None:
                if not isinstance(gates, list):
                    errors.append(f"{prefix}.gates must be a list")
                else:
                    seen_gates: set[str] = set()
                    has_assessment = False
                    for gate_index, assessment in enumerate(gates):
                        gate_prefix = f"{prefix}.gates[{gate_index}]"
                        if not isinstance(assessment, Mapping):
                            errors.append(f"{gate_prefix} must be an object")
                            continue
                        gid = assessment.get("id")
                        if not isinstance(gid, str) or gid not in gate_ids:
                            errors.append(f"{gate_prefix}.id is not a protocol maturity gate")
                        elif gid in seen_gates:
                            errors.append(f"{gate_prefix}.id is duplicated")
                        else:
                            seen_gates.add(gid)
                        status = assessment.get("status")
                        if status not in GATE_STATUSES:
                            errors.append(
                                f"{gate_prefix}.status must be one of {GATE_STATUSES}"
                            )
                        elif status != "not_assessed":
                            has_assessment = True
                        if (
                            isinstance(gid, str)
                            and gid in gate_ids
                            and status in GATE_STATUSES
                        ):
                            round_gate_statuses[gid] = status
                        if "note" in assessment and not isinstance(assessment["note"], str):
                            errors.append(f"{gate_prefix}.note must be a string")
                    if has_assessment and isinstance(refs, list) and not refs:
                        errors.append(
                            f"{prefix} needs evidence before a maturity gate can be assessed"
                        )

            round_threads = round_item.get("thread_ids")
            if not isinstance(round_threads, list) or not round_threads:
                errors.append(f"{prefix}.thread_ids must be a non-empty list")
            else:
                if any(not _nonempty_str(tid) for tid in round_threads):
                    errors.append(f"{prefix}.thread_ids must contain non-empty strings")
                elif any(tid not in thread_ids for tid in round_threads):
                    errors.append(f"{prefix}.thread_ids contains an unknown thread")

            raw_changes = round_item.get("claim_changes", [])
            if not isinstance(raw_changes, list):
                errors.append(f"{prefix}.claim_changes must be a list")
            else:
                seen_in_round: set[str] = set()
                for change_index, change in enumerate(raw_changes):
                    change_prefix = f"{prefix}.claim_changes[{change_index}]"
                    if not isinstance(change, Mapping):
                        errors.append(f"{change_prefix} must be an object")
                        continue
                    claim_id = change.get("claim_id")
                    if not _nonempty_str(claim_id):
                        errors.append(
                            f"{change_prefix}.claim_id must be a non-empty string"
                        )
                        claim_id = None
                    elif claim_id not in claim_threads:
                        errors.append(
                            f"{change_prefix}.claim_id names an unknown claim"
                        )
                    else:
                        changed_claim_ids.add(claim_id)
                        round_claim_changes[claim_id] = change
                        if claim_id in seen_in_round:
                            errors.append(
                                f"{change_prefix}.claim_id is duplicated in this round"
                            )
                        seen_in_round.add(claim_id)
                        if (
                            isinstance(round_threads, list)
                            and claim_threads[claim_id] not in round_threads
                        ):
                            errors.append(
                                f"{change_prefix}.claim_id belongs to a thread not "
                                "listed in this round's thread_ids"
                            )

                    change_type = change.get("change")
                    if change_type not in CLAIM_CHANGE_TYPES:
                        errors.append(
                            f"{change_prefix}.change must be one of {CLAIM_CHANGE_TYPES}"
                        )
                    before = _validate_claim_state(
                        change.get("before"), f"{change_prefix}.before", errors
                    )
                    after = _validate_claim_state(
                        change.get("after"), f"{change_prefix}.after", errors
                    )
                    note = change.get("note", "")
                    if not isinstance(note, str):
                        errors.append(f"{change_prefix}.note must be a string")
                        note = ""
                    if change_type in (
                        "introduced",
                        "strengthened",
                        "weakened",
                        "narrowed",
                        "withdrawn",
                    ) and not note.strip():
                        errors.append(
                            f"{change_prefix}.note is required for a {change_type} change"
                        )

                    change_refs = change.get("evidence_refs")
                    if not isinstance(change_refs, list) or not change_refs:
                        errors.append(
                            f"{change_prefix}.evidence_refs must be a non-empty list"
                        )
                    else:
                        for ref_index, ref in enumerate(change_refs):
                            ref_prefix = (
                                f"{change_prefix}.evidence_refs[{ref_index}]"
                            )
                            if not isinstance(ref, Mapping):
                                errors.append(f"{ref_prefix} must be an object")
                                continue
                            if not _safe_relative_path(ref.get("path")):
                                errors.append(
                                    f"{ref_prefix}.path must be a safe forward-slash "
                                    "relative path"
                                )
                            if not _nonempty_str(ref.get("locator")):
                                errors.append(
                                    f"{ref_prefix}.locator must be a non-empty string"
                                )
                            if isinstance(ref, Mapping) and isinstance(
                                ref.get("path"), str
                            ):
                                round_evidence_paths.add(ref["path"])

                    if before is not None and after is not None:
                        before_tuple = _claim_state_tuple(before)
                        after_tuple = _claim_state_tuple(after)
                        previous = previous_claim_states.get(claim_id or "")
                        if change_type == "introduced" and previous is not None:
                            errors.append(
                                f"{change_prefix} introduces a claim that already has "
                                "an earlier recorded state"
                            )
                        if (
                            change_type not in ("introduced", "unchanged")
                            and before_tuple == after_tuple
                        ):
                            errors.append(
                                f"{change_prefix} marks a change but before and after "
                                "are identical"
                            )
                        if change_type == "unchanged" and before_tuple != after_tuple:
                            errors.append(
                                f"{change_prefix} is 'unchanged' but before and after "
                                "differ"
                            )
                        if (
                            change_type != "introduced"
                            and previous is not None
                            and before_tuple != previous
                        ):
                            errors.append(
                                f"{change_prefix}.before does not match the previous "
                                f"recorded state of claim {claim_id}"
                            )
                        if (
                            change_type == "withdrawn"
                            and after["disposition"] != "retired"
                        ):
                            errors.append(
                                f"{change_prefix}.after.disposition must be 'retired' "
                                "for a withdrawn claim"
                            )
                        if (
                            change_type == "introduced"
                            and after["disposition"] == "retired"
                        ):
                            errors.append(
                                f"{change_prefix} cannot introduce a retired claim"
                            )
                        previous_claim_states[claim_id or ""] = after_tuple

            _validate_effect_basis(
                round_item,
                prefix,
                round_effects,
                round_claim_changes,
                round_gate_statuses,
                effect_ids,
                errors,
            )
            _validate_value_checks(
                round_item, prefix, errors, round_evidence_paths
            )

        if round_ids:
            if set(envelope_ids) != set(round_ids):
                errors.append("envelope.round_ids must match the round ids")

    if isinstance(claims, list):
        for claim_id in claim_threads:
            if claim_id not in changed_claim_ids:
                errors.append(
                    f"claim {claim_id} has no recorded claim_changes in any round"
                )
        if round_ids and not claim_threads:
            errors.append(
                "claims must contain at least one claim when rounds are recorded"
            )

    blind_reviews = data.get("blind_reviews")
    if not isinstance(blind_reviews, list):
        errors.append("blind_reviews must be a list")
    else:
        known_rounds = set(round_ids)
        seen_reviews: set[tuple[str, str]] = set()
        for index, review in enumerate(blind_reviews):
            prefix = f"blind_reviews[{index}]"
            if not isinstance(review, Mapping):
                errors.append(f"{prefix} must be an object")
                continue
            rid = review.get("round_id")
            round_item = rounds_by_id.get(rid) if isinstance(rid, str) else None
            if not isinstance(rid, str) or rid not in known_rounds:
                errors.append(f"{prefix}.round_id is not a known round")
            reviewer = review.get("reviewer")
            if not _nonempty_str(reviewer):
                errors.append(f"{prefix}.reviewer must be a non-empty string")
            if isinstance(rid, str) and isinstance(reviewer, str):
                key = (rid, reviewer)
                if key in seen_reviews:
                    errors.append(
                        f"{prefix} duplicates a blind review for round {rid} "
                        f"by {reviewer}"
                    )
                seen_reviews.add(key)
            if "reviewed_at" in review and not isinstance(
                review["reviewed_at"], str
            ):
                errors.append(f"{prefix}.reviewed_at must be a string")
            if not _nonempty_str(review.get("note")):
                errors.append(f"{prefix}.note must be a non-empty string")
            ai_label = _validate_label(
                review.get("ai"),
                f"{prefix}.ai",
                effect_ids,
                thread_ids,
                errors,
            )
            _validate_label(
                review.get("human"),
                f"{prefix}.human",
                effect_ids,
                thread_ids,
                errors,
            )
            if ai_label is not None and round_item is not None:
                if ai_label["primary_effect"] != round_item.get("primary_effect"):
                    errors.append(
                        f"{prefix}.ai.primary_effect does not match the recorded "
                        "AI draft label"
                    )
                if ai_label["effects"] != round_item.get("effects"):
                    errors.append(
                        f"{prefix}.ai.effects does not match the recorded AI draft label"
                    )
                if ai_label["thread_ids"] != round_item.get("thread_ids"):
                    errors.append(
                        f"{prefix}.ai.thread_ids does not match the recorded AI draft label"
                    )

    calibrations = data.get("calibrations", [])
    if not isinstance(calibrations, list):
        errors.append("calibrations must be a list")
    else:
        known_rounds = set(round_ids)
        for index, entry in enumerate(calibrations):
            prefix = f"calibrations[{index}]"
            if not isinstance(entry, Mapping):
                errors.append(f"{prefix} must be an object")
                continue
            rid = entry.get("round_id")
            if not isinstance(rid, str) or rid not in known_rounds:
                errors.append(f"{prefix}.round_id is not a known round")
            decision = entry.get("decision")
            if decision not in CALIBRATION_DECISIONS:
                errors.append(
                    f"{prefix}.decision must be one of {CALIBRATION_DECISIONS}"
                )
            if not _nonempty_str(entry.get("reviewer")):
                errors.append(f"{prefix}.reviewer must be a non-empty string")
            if "reviewed_at" in entry and not isinstance(entry["reviewed_at"], str):
                errors.append(f"{prefix}.reviewed_at must be a string")
            note_is_string = isinstance(entry.get("note", ""), str)
            if not note_is_string:
                errors.append(f"{prefix}.note must be a string")
            note = entry.get("note", "") if note_is_string else ""
            if decision in ("revise", "uncertain") and not note.strip():
                errors.append(f"{prefix}.note is required for a {decision} calibration")

            corrections = entry.get("corrections")
            if decision != "revise":
                if corrections not in (None, {}):
                    errors.append(
                        f"{prefix}.corrections are only allowed for a revise calibration"
                    )
                continue
            if not isinstance(corrections, Mapping):
                errors.append(f"{prefix}.corrections must be an object for a revise calibration")
                continue
            unknown_keys = set(corrections) - set(CORRECTION_KEYS)
            if unknown_keys:
                errors.append(
                    f"{prefix}.corrections contains unsupported keys: "
                    f"{', '.join(sorted(unknown_keys))}"
                )
            corrected_primary = corrections.get("primary_effect")
            corrected_effects = corrections.get("effects")
            if not isinstance(corrected_primary, str) or corrected_primary not in effect_ids:
                errors.append(f"{prefix}.corrections.primary_effect is not a valid effect")
            if not isinstance(corrected_effects, list) or not corrected_effects:
                errors.append(f"{prefix}.corrections.effects must be a non-empty list")
            else:
                if any(not isinstance(effect, str) for effect in corrected_effects):
                    errors.append(
                        f"{prefix}.corrections.effects must contain effect ids"
                    )
                elif any(effect not in effect_ids for effect in corrected_effects):
                    errors.append(
                        f"{prefix}.corrections.effects contains an unknown effect"
                    )
                if all(
                    isinstance(effect, str) for effect in corrected_effects
                ) and len(set(corrected_effects)) != len(corrected_effects):
                    errors.append(f"{prefix}.corrections.effects must not contain duplicates")
                if corrected_primary not in corrected_effects:
                    errors.append(
                        f"{prefix}.corrections.primary_effect must be in corrected effects"
                    )
            if "summary" in corrections and not _nonempty_str(corrections["summary"]):
                errors.append(f"{prefix}.corrections.summary must be a non-empty string")
            if "thread_ids" in corrections:
                corrected_threads = corrections["thread_ids"]
                if not isinstance(corrected_threads, list) or not corrected_threads:
                    errors.append(
                        f"{prefix}.corrections.thread_ids must be a non-empty list"
                    )
                elif any(not _nonempty_str(tid) for tid in corrected_threads):
                    errors.append(
                        f"{prefix}.corrections.thread_ids must contain non-empty strings"
                    )
                elif any(tid not in thread_ids for tid in corrected_threads):
                    errors.append(
                        f"{prefix}.corrections.thread_ids contains an unknown thread"
                    )
                else:
                    round_item = rounds_by_id.get(rid)
                    if round_item is not None:
                        round_claim_changes = round_item.get("claim_changes", [])
                        if not isinstance(round_claim_changes, list):
                            round_claim_changes = []
                        for change in round_claim_changes:
                            change_claim_id = change.get("claim_id")
                            if not isinstance(change_claim_id, str):
                                continue
                            claim_thread = claim_threads.get(change_claim_id)
                            if (
                                claim_thread
                                and claim_thread not in corrected_threads
                            ):
                                errors.append(
                                    f"{prefix}.corrections.thread_ids would remove "
                                    f"thread {claim_thread} used by claim "
                                    f"{change_claim_id}"
                                )

    return errors
