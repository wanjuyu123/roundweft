"""Advisory semantic-consistency warnings for recorded claim changes.

The audit record already validates mechanical state transitions.  This module
adds a small, deliberately incomplete layer of *semantic* reminders: an obvious
contradiction between a change label (``strengthened``, ``weakened``,
``narrowed``) and the structured before/after states supplied by the author.

It is read-only and never rejects a record.  Returned warnings are plain dicts
that a report or CLI can display; callers decide whether to show them.

Rules (only obvious conflicts are checked):

1. ``strengthened`` while evidence falls from supported/suggestive to
   untested/insufficient, or disposition moves from active/narrowed to
   disputed/retired.
2. ``weakened`` while evidence rises from untested/insufficient/suggestive to
   supported, or disposition moves from proposed/disputed to active.
3. ``narrowed`` while both scope and disposition are unchanged (evidence and
   maturity may have changed).
4. Identical before/after states under strengthened/weakened are a schema
   error and are not reported here; the directional rules cannot fire on an
   unchanged state.
5. ``unchanged``, ``introduced`` and ``withdrawn`` are never warned about.
6. ``mixed`` and ``contested`` are ambiguous and never participate in the
   monotonic evidence comparisons.

Malformed input is ignored rather than rejected: a round or change without a
usable id or valid before/after claim state is skipped, and malformed fields
are never raised.  Each warning compares one dimension, so a change that
contradicts both evidence and disposition yields two warnings (evidence first).

The module uses only the standard library, performs no I/O and never mutates
its input.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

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

CODE_STRENGTHENED_EVIDENCE_DOWNGRADE = "strengthened-evidence-downgrade"
CODE_STRENGTHENED_DISPOSITION_DOWNGRADE = "strengthened-disposition-downgrade"
CODE_WEAKENED_EVIDENCE_UPGRADE = "weakened-evidence-upgrade"
CODE_WEAKENED_DISPOSITION_UPGRADE = "weakened-disposition-upgrade"
CODE_NARROWED_WITHOUT_SCOPE_OR_DISPOSITION_CHANGE = (
    "narrowed-without-scope-or-disposition-change"
)
WARNING_CODES = (
    CODE_STRENGTHENED_EVIDENCE_DOWNGRADE,
    CODE_STRENGTHENED_DISPOSITION_DOWNGRADE,
    CODE_WEAKENED_EVIDENCE_UPGRADE,
    CODE_WEAKENED_DISPOSITION_UPGRADE,
    CODE_NARROWED_WITHOUT_SCOPE_OR_DISPOSITION_CHANGE,
)

# (before set, after set, code) for each directional change type.
_EVIDENCE_RULES = {
    "strengthened": (
        frozenset({"supported", "suggestive"}),
        frozenset({"untested", "insufficient"}),
        CODE_STRENGTHENED_EVIDENCE_DOWNGRADE,
    ),
    "weakened": (
        frozenset({"untested", "insufficient", "suggestive"}),
        frozenset({"supported"}),
        CODE_WEAKENED_EVIDENCE_UPGRADE,
    ),
}
_DISPOSITION_RULES = {
    "strengthened": (
        frozenset({"active", "narrowed"}),
        frozenset({"disputed", "retired"}),
        CODE_STRENGTHENED_DISPOSITION_DOWNGRADE,
    ),
    "weakened": (
        frozenset({"proposed", "disputed"}),
        frozenset({"active"}),
        CODE_WEAKENED_DISPOSITION_UPGRADE,
    ),
}
_EVIDENCE_VALUES = frozenset(CLAIM_EVIDENCE_STATES)
_DISPOSITION_VALUES = frozenset(CLAIM_DISPOSITIONS)
_MATURITY_VALUES = frozenset(CLAIM_MATURITY_STATES)


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _claim_state(value: Any) -> dict[str, str] | None:
    """Return a normalized state, or None when any schema field is malformed."""
    if not isinstance(value, Mapping):
        return None
    evidence = value.get("evidence")
    scope = value.get("scope")
    disposition = value.get("disposition")
    maturity = value.get("maturity")
    if (
        evidence not in _EVIDENCE_VALUES
        or not _nonempty_str(scope)
        or disposition not in _DISPOSITION_VALUES
        or maturity not in _MATURITY_VALUES
    ):
        return None
    return {
        "evidence": evidence,
        "scope": scope,
        "disposition": disposition,
        "maturity": maturity,
    }


def _note(change: Mapping[str, Any]) -> str:
    note = change.get("note", "")
    return note if isinstance(note, str) else ""


def claim_change_warnings(data: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return advisory warnings in round order, then claim_change order.

    Each warning has ``round_id``, ``claim_id``, ``change``, ``code``,
    ``message`` and ``note`` (the change's own note, unchanged).  Malformed
    rounds, changes and states are skipped.  The input is never modified.
    """
    if not isinstance(data, Mapping):
        return []
    rounds = data.get("rounds")
    if not isinstance(rounds, list):
        return []

    warnings: list[dict[str, Any]] = []
    for round_item in rounds:
        if not isinstance(round_item, Mapping):
            continue
        round_id = round_item.get("id")
        if not _nonempty_str(round_id):
            continue
        changes = round_item.get("claim_changes")
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, Mapping):
                continue
            claim_id = change.get("claim_id")
            change_type = change.get("change")
            if not _nonempty_str(claim_id) or not isinstance(change_type, str):
                continue
            if change_type not in ("strengthened", "weakened", "narrowed"):
                continue
            before = _claim_state(change.get("before"))
            after = _claim_state(change.get("after"))
            if before is None or after is None:
                continue

            note = _note(change)
            base = {
                "round_id": round_id,
                "claim_id": claim_id,
                "change": change_type,
                "note": note,
            }

            if change_type == "narrowed":
                if (
                    before["scope"] == after["scope"]
                    and before["disposition"] == after["disposition"]
                ):
                    warnings.append(
                        {
                            **base,
                            "code": CODE_NARROWED_WITHOUT_SCOPE_OR_DISPOSITION_CHANGE,
                            "message": "narrowed but scope and disposition are unchanged",
                        }
                    )
                continue

            # Rule 4: identical states cannot trigger either directional rule.
            # The directional sets below are disjoint on the reported moves, so
            # an unchanged state (already a schema error) is never duplicated.
            evidence_before, evidence_after, evidence_code = _EVIDENCE_RULES[
                change_type
            ]
            if (
                before["evidence"] in evidence_before
                and after["evidence"] in evidence_after
            ):
                warnings.append(
                    {
                        **base,
                        "code": evidence_code,
                        "message": (
                            f"{change_type} but evidence moved from "
                            f"{before['evidence']} to {after['evidence']}"
                        ),
                    }
                )
            disposition_before, disposition_after, disposition_code = (
                _DISPOSITION_RULES[change_type]
            )
            if (
                before["disposition"] in disposition_before
                and after["disposition"] in disposition_after
            ):
                warnings.append(
                    {
                        **base,
                        "code": disposition_code,
                        "message": (
                            f"{change_type} but disposition moved from "
                            f"{before['disposition']} to {after['disposition']}"
                        ),
                    }
                )
    return warnings


def warning_messages(
    warnings: Iterable[Mapping[str, Any]] | None,
) -> list[str]:
    """Format warnings as concise ``round_id / claim_id: message`` lines.

    Malformed warning entries are skipped; a missing id simply drops its part
    of the prefix.  Messages are returned in the order given.
    """
    if warnings is None:
        return []
    try:
        iterator = iter(warnings)
    except TypeError:
        return []
    lines: list[str] = []
    for warning in iterator:
        if not isinstance(warning, Mapping):
            continue
        message = warning.get("message")
        if not _nonempty_str(message):
            continue
        parts = [
            value
            for value in (warning.get("round_id"), warning.get("claim_id"))
            if _nonempty_str(value)
        ]
        prefix = " / ".join(parts)
        lines.append(f"{prefix}: {message}" if prefix else message)
    return lines
