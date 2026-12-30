"""Compare repeated independent audits of the same snapshot.

The helpers here are pure and read-only.  They measure agreement between two or
more audit records that were produced independently -- for example by
different models or runners, or by running the same auditor several times in
separate contexts against one snapshot.  They never choose a majority label, a
consensus label, a "best" run, or a progress score: every disagreement stays
visible under the summary alongside each run's raw labels, structured claim
changes and evidence references.

Two runs are compared only on these audit labels and structured state records:

- primary effect: exact non-empty effect id;
- effect vector and thread vector: sets (order is ignored), with exact-set
  agreement and Jaccard overlap reported separately;
- claim changes: the structured tuple ``(claim_id, change, before, after)``
  where ``before`` and ``after`` contain ``evidence``, ``scope``,
  ``disposition`` and ``maturity``.  Notes and claim-level evidence references
  are not part of that semantic comparison: they are prose and justification,
  not the recorded state transition;
- evidence references: each round's own ``evidence_refs`` as a set of
  ``(path, locator)`` pairs.  Claim-level evidence references are not mixed
  into this round-level set.

Records are validated with the same schema validator used elsewhere before
anything is compared.  A malformed record, or records that do not share a
project id, envelope id/version, and round ids, raises :class:`AgreementError`.

Jaccard values for claim changes and evidence references treat two empty sets
as fully agreeing (``1.0``): both runs recorded nothing on that dimension.  The
label Jaccard values come from :func:`roundweft.blind.compare_labels`, where
valid effect and thread vectors are always non-empty sets.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import combinations
from typing import Any

from .blind import compare_labels
from .schema import CLAIM_STATE_KEYS, validate_dataset

__all__ = ["AgreementError", "compare_audits"]

REPORT_VERSION = "0.1"

UNANIMITY_KEYS = ("primary", "effects", "threads", "claim_changes", "evidence")

PAIRWISE_KEYS = (
    "primary_match",
    "effects_exact_match",
    "effects_jaccard",
    "threads_exact_match",
    "threads_jaccard",
    "claims_exact_match",
    "claims_jaccard",
    "evidence_exact_match",
    "evidence_jaccard",
)


class AgreementError(ValueError):
    """Raised when audits cannot be compared or an audit is malformed."""


def _state_tuple(state: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(state[key] for key in CLAIM_STATE_KEYS)


def _label(round_item: Mapping[str, Any]) -> dict[str, Any]:
    """Return the comparison-relevant labels of one round in one run."""
    return {
        "primary_effect": round_item["primary_effect"],
        "effects": list(round_item["effects"]),
        "thread_ids": list(round_item["thread_ids"]),
    }


def _structured_claim_changes(
    round_item: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], frozenset[tuple[Any, ...]]]:
    """Return displayable claim changes and their set key.

    The key keeps only the structured state transition: claim id, change type,
    and the four schema state fields before and after.  Notes, evidence
    references and the order in which changes were written do not affect it.
    """
    items: list[dict[str, Any]] = []
    for change in round_item.get("claim_changes", []):
        before = {key: change["before"][key] for key in CLAIM_STATE_KEYS}
        after = {key: change["after"][key] for key in CLAIM_STATE_KEYS}
        items.append(
            {
                "claim_id": change["claim_id"],
                "change": change["change"],
                "before": before,
                "after": after,
            }
        )
    items.sort(key=lambda item: (item["claim_id"], item["change"]))
    keys = frozenset(
        (
            item["claim_id"],
            item["change"],
            _state_tuple(item["before"]),
            _state_tuple(item["after"]),
        )
        for item in items
    )
    return items, keys


def _evidence_refs(
    round_item: Mapping[str, Any],
) -> tuple[list[dict[str, str]], frozenset[tuple[str, str]]]:
    """Return unique round-level evidence refs and their set key."""
    unique: dict[tuple[str, str], dict[str, str]] = {}
    for ref in round_item["evidence_refs"]:
        key = (ref["path"], ref["locator"])
        if key not in unique:
            unique[key] = {"path": key[0], "locator": key[1]}
    items = [unique[key] for key in sorted(unique)]
    return items, frozenset(unique)


def _jaccard(
    left: frozenset[Any], right: frozenset[Any]
) -> float:
    """Jaccard overlap; two empty sets agree completely."""
    if not left and not right:
        return 1.0
    union = left | right
    return len(left & right) / len(union)


def _mean(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def _validate_audits(audits: Any) -> list[Mapping[str, Any]]:
    if isinstance(audits, (str, bytes, bytearray, Mapping)):
        raise AgreementError("audits must be a sequence of audit records")
    try:
        records = list(audits)
    except TypeError as error:
        raise AgreementError("audits must be a sequence of audit records") from error
    if len(records) < 2:
        raise AgreementError("at least two audit records are required")
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            raise AgreementError(f"audit {index} must be a JSON object")
        errors = validate_dataset(record)
        if errors:
            raise AgreementError(
                f"audit {index} is not a valid audit record: " + "; ".join(errors)
            )
    return records


def _check_scope(
    records: Sequence[Mapping[str, Any]],
) -> tuple[str, str, str, int, list[str]]:
    """Require one project, envelope and round set; return the shared scope."""
    reference = records[0]
    project_id = reference["project"]["id"]
    project_title = reference["project"].get("title", "")
    envelope = reference["envelope"]
    envelope_id = envelope["id"]
    envelope_version = envelope["version"]
    round_ids = list(envelope["round_ids"])
    round_id_set = set(round_ids)

    for index, record in enumerate(records[1:], start=1):
        other_project = record["project"]["id"]
        if other_project != project_id:
            raise AgreementError(
                f"audit {index} project id {other_project!r} does not match "
                f"audit 0 project id {project_id!r}"
            )
        other_envelope = record["envelope"]
        if other_envelope["id"] != envelope_id:
            raise AgreementError(
                f"audit {index} envelope id {other_envelope['id']!r} does not match "
                f"audit 0 envelope id {envelope_id!r}"
            )
        if other_envelope["version"] != envelope_version:
            raise AgreementError(
                f"audit {index} envelope version {other_envelope['version']!r} does "
                f"not match audit 0 envelope version {envelope_version!r}"
            )
        other_round_ids = set(other_envelope["round_ids"])
        if other_round_ids != round_id_set:
            missing = sorted(round_id_set - other_round_ids)
            extra = sorted(other_round_ids - round_id_set)
            parts = []
            if missing:
                parts.append("missing " + ", ".join(repr(item) for item in missing))
            if extra:
                parts.append("extra " + ", ".join(repr(item) for item in extra))
            raise AgreementError(
                f"audit {index} round ids do not match audit 0: " + "; ".join(parts)
            )

    return project_id, project_title, envelope_id, envelope_version, round_ids


def _compare_round(
    round_id: str,
    round_items: Sequence[Mapping[str, Any]],
    labels: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, list[float]]]:
    """Compare one round across runs; return its report entry and pair samples."""
    claim_items: list[list[dict[str, Any]]] = []
    claim_keys: list[frozenset[tuple[Any, ...]]] = []
    evidence_items: list[list[dict[str, str]]] = []
    evidence_sets: list[frozenset[tuple[str, str]]] = []
    for round_item in round_items:
        changes, change_key = _structured_claim_changes(round_item)
        refs, ref_set = _evidence_refs(round_item)
        claim_items.append(changes)
        claim_keys.append(change_key)
        evidence_items.append(refs)
        evidence_sets.append(ref_set)

    primaries = [label["primary_effect"] for label in labels]
    effect_sets = [frozenset(label["effects"]) for label in labels]
    thread_sets = [frozenset(label["thread_ids"]) for label in labels]

    unanimous = {
        "primary": len(set(primaries)) == 1,
        "effects": len(set(effect_sets)) == 1,
        "threads": len(set(thread_sets)) == 1,
        "claim_changes": len(set(claim_keys)) == 1,
        "evidence": len(set(evidence_sets)) == 1,
    }

    pair_values: dict[str, list[float]] = {key: [] for key in PAIRWISE_KEYS}
    for left, right in combinations(range(len(round_items)), 2):
        label_cmp = compare_labels(labels[left], labels[right])
        pair_values["primary_match"].append(
            1.0 if label_cmp["primary_match"] else 0.0
        )
        pair_values["effects_exact_match"].append(
            1.0 if label_cmp["effects_exact_match"] else 0.0
        )
        pair_values["effects_jaccard"].append(float(label_cmp["effects_jaccard"]))
        pair_values["threads_exact_match"].append(
            1.0 if label_cmp["threads_exact_match"] else 0.0
        )
        pair_values["threads_jaccard"].append(float(label_cmp["threads_jaccard"]))
        pair_values["claims_exact_match"].append(
            1.0 if claim_keys[left] == claim_keys[right] else 0.0
        )
        pair_values["claims_jaccard"].append(
            _jaccard(claim_keys[left], claim_keys[right])
        )
        pair_values["evidence_exact_match"].append(
            1.0 if evidence_sets[left] == evidence_sets[right] else 0.0
        )
        pair_values["evidence_jaccard"].append(
            _jaccard(evidence_sets[left], evidence_sets[right])
        )

    pair_count = len(pair_values["primary_match"])
    pairwise = {
        "pair_count": pair_count,
        **{key: _mean(pair_values[key]) for key in PAIRWISE_KEYS},
    }
    entry = {
        "round_id": round_id,
        "runs": [
            {
                "run": index,
                "label": dict(labels[index]),
                "claim_changes": claim_items[index],
                "evidence_refs": evidence_items[index],
            }
            for index in range(len(round_items))
        ],
        "unanimous": unanimous,
        "pairwise": pairwise,
    }
    return entry, pair_values


def compare_audits(audits: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Compare two or more validated audit records of the same envelope.

    The records must share a project id, envelope id and version, and round
    ids (round order may differ; the first record's order is used for the
    report).  Returned values are JSON-safe plain dicts, lists, strings,
    integers, floats and booleans.  No majority vote, consensus label, chosen
    "truth" run, or progress score is computed or returned.
    """
    records = _validate_audits(audits)
    project_id, project_title, envelope_id, envelope_version, round_ids = _check_scope(
        records
    )
    round_maps = [
        {round_item["id"]: round_item for round_item in record["rounds"]}
        for record in records
    ]
    run_count = len(records)
    labels_by_round = [
        [_label(round_maps[run][round_id]) for run in range(run_count)]
        for round_id in round_ids
    ]

    per_round: list[dict[str, Any]] = []
    totals: dict[str, list[float]] = {key: [] for key in PAIRWISE_KEYS}
    unanimous_counts = {key: 0 for key in UNANIMITY_KEYS}
    for round_index, round_id in enumerate(round_ids):
        round_items = [round_maps[run][round_id] for run in range(run_count)]
        entry, pair_values = _compare_round(
            round_id, round_items, labels_by_round[round_index]
        )
        per_round.append(entry)
        for key in PAIRWISE_KEYS:
            totals[key].extend(pair_values[key])
        for key in UNANIMITY_KEYS:
            if entry["unanimous"][key]:
                unanimous_counts[key] += 1

    round_count = len(round_ids)
    unanimous_rates = {
        key: (
            unanimous_counts[key] / round_count if round_count else None
        )
        for key in UNANIMITY_KEYS
    }
    pair_count = len(totals["primary_match"])
    report: dict[str, Any] = {
        "report_version": REPORT_VERSION,
        "tool": "roundweft",
        "report": "audit-agreement",
        "project_id": project_id,
        "project_title": project_title,
        "envelope": {"id": envelope_id, "version": envelope_version},
        "round_ids": list(round_ids),
        "run_count": run_count,
        "round_count": round_count,
        "runs": [{"run": index} for index in range(run_count)],
        "summary": {
            "run_count": run_count,
            "round_count": round_count,
            "pair_count": pair_count,
            "unanimous_counts": unanimous_counts,
            "unanimous_rates": unanimous_rates,
            "pairwise_means": {key: _mean(totals[key]) for key in PAIRWISE_KEYS},
        },
        "per_round": per_round,
        "disagreement_rounds": [
            entry["round_id"]
            for entry in per_round
            if not all(entry["unanimous"].values())
        ],
    }
    return report
