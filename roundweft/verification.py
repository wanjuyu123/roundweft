"""Collect L2/L3 verification results and derive a report-ready status.

Roundweft keeps three different questions apart:

* L2 (evidence locators) -- does the cited file exist and does the locator
  resolve?  ``build_evidence_manifest`` answers this for every reference.
* L3 (numeric value checks) -- does an explicit numeric assertion hold at the
  cited cell?  ``build_value_report`` answers this for every declared check.
* L4 (research judgment) -- is the audit statement or label correct?  Neither
  of the above answers this, and the report never claims that they do.

``run_verification`` is the only function here that reads project files.  It
is read-only and captures every failure as data: manifest file errors are
returned in ``evidence_errors``, and a fatal value-check collection problem is
returned in ``value_errors``.  It never raises for a failed or unavailable
check, so a report can render a failed result instead of crashing.

``verification_status`` is pure: it takes an audit record and an optional
verification dict and derives counts for the homepage.  It never treats a
vacuous ``all_verified`` flag as success: zero L3 groups means 0/N round
coverage and the overall status is at best ``partial``.

Overall status
--------------
``not_run``
    No verification result was supplied.
``failed``
    Any hard failure: an L2 locator with status ``failed``, an evidence file
    error, an L3 group with status ``failed``/``ambiguous``/``unsupported``,
    a fatal value-check error, or a malformed verification report that cannot
    be trusted.  A stale (out-of-date but structurally valid) verification is
    handled as ``partial`` + ``needs_reaudit``, never as ``verified``.
``verified``
    There is at least one audited round; every L2 reference is ``verified``;
    every audited round has at least one L3 group; every L3 group is
    ``verified``; the verification matches the current audit; and drift does
    not indicate a change.
``partial``
    No hard failure, but something is incomplete or coarse: L2 locators are
    ``partial``/``whole_file``/``unparsed``, some round has no L3 coverage,
    there are no audited rounds, drift says evidence changed, or the supplied
    verification no longer matches the audit (stale).  ``needs_reaudit`` is
    true for drift changes and stale verification.

L2 ``whole_file``/``partial``/``unparsed`` locators are *incomplete*, not hard
failures, but they are never described as verified.

Drift contract
--------------
Monitor metadata is optional.  ``snapshot`` is stored verbatim.  ``drift`` is
normalized to::

    {"status": "unchanged" | "changed" | "unknown",
     "changed_files": [...],
     "removed_files": [...],
     "affected_round_ids": [...],
     "reason": "...",
     "needs_reaudit": bool}

Extra keys are preserved.  ``needs_reaudit`` is true when ``status`` is
``changed``, when the caller supplies ``needs_reaudit: true`` or
``check_only_stale: true``, or when changed files/affected rounds are listed.
A changed drift is *not* a hard failure: on its own it yields ``partial`` with
``needs_reaudit: true``.  A supplied verification that no longer matches the
current audit (different reference list, value-check groups, assertion counts,
project, or envelope) is ``stale``: it can never be ``verified`` and also sets
``needs_reaudit``.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from typing import Any

from .evidence import build_evidence_manifest
from .locators import (
    FAILED as LOCATOR_FAILED,
    LOCATOR_STATUSES,
    PARTIAL as LOCATOR_PARTIAL,
    UNPARSED as LOCATOR_UNPARSED,
    VERIFIED as LOCATOR_VERIFIED,
    WHOLE_FILE as LOCATOR_WHOLE_FILE,
)
from .value_checks import (
    AMBIGUOUS,
    FAILED as VALUE_FAILED,
    UNSUPPORTED,
    VALUE_STATUSES,
    VERIFIED,
    build_value_report,
)

STATUS_NOT_RUN = "not_run"
STATUS_VERIFIED = "verified"
STATUS_PARTIAL = "partial"
STATUS_FAILED = "failed"

DRIFT_UNCHANGED = "unchanged"
DRIFT_CHANGED = "changed"
DRIFT_UNKNOWN = "unknown"
DRIFT_STATUSES = (DRIFT_UNCHANGED, DRIFT_CHANGED, DRIFT_UNKNOWN)

_VERIFICATION_KEYS = ("evidence", "values", "evidence_errors", "value_errors")
_ROUND_ERROR_RE = re.compile(r"^round (.+?)(?: claim change .+?)?: ")

__all__ = [
    "DRIFT_CHANGED",
    "DRIFT_STATUSES",
    "DRIFT_UNCHANGED",
    "DRIFT_UNKNOWN",
    "STATUS_FAILED",
    "STATUS_NOT_RUN",
    "STATUS_PARTIAL",
    "STATUS_VERIFIED",
    "run_verification",
    "verification_status",
]


# ---------------------------------------------------------------------------
# Small defensive helpers
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _rounds(data: Any) -> list[Mapping[str, Any]]:
    if not isinstance(data, Mapping):
        return []
    rounds = data.get("rounds")
    if not isinstance(rounds, list):
        return []
    return [item for item in rounds if isinstance(item, Mapping)]


def _audited_round_ids(data: Any) -> list[str]:
    ids: list[str] = []
    for item in _rounds(data):
        round_id = item.get("id")
        if round_id is None:
            continue
        ids.append(round_id if isinstance(round_id, str) else str(round_id))
    return ids


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [_text(item) for item in value if item is not None]


def _error_list(value: Any, field: str, integrity_errors: list[str]) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [_text(item) for item in value if item is not None]
    integrity_errors.append(f"verification {field} must be a list of strings")
    return []


def _failure_status(statuses: list[str]) -> str:
    """Return the most serious non-verified assertion status."""
    for candidate in (VALUE_FAILED, AMBIGUOUS, UNSUPPORTED):
        if candidate in statuses:
            return candidate
    return UNSUPPORTED


# ---------------------------------------------------------------------------
# Declarations from the audit record
# ---------------------------------------------------------------------------


def _declared_references(data: Any) -> list[dict[str, Any]]:
    """Mirror evidence._collect_references without trusting the record."""
    references: list[dict[str, Any]] = []
    for round_item in _rounds(data):
        round_id = _text(round_item.get("id"))
        round_refs = round_item.get("evidence_refs")
        if isinstance(round_refs, list):
            for ref_index, ref in enumerate(round_refs):
                if isinstance(ref, Mapping):
                    references.append(
                        {
                            "round_id": round_id,
                            "source": "round",
                            "claim_id": None,
                            "ref_index": ref_index,
                            "path": _text(ref.get("path")),
                            "locator": _text(ref.get("locator")),
                        }
                    )
        changes = round_item.get("claim_changes")
        if isinstance(changes, list):
            for change in changes:
                if not isinstance(change, Mapping):
                    continue
                claim_id = _text(change.get("claim_id"))
                change_refs = change.get("evidence_refs")
                if not isinstance(change_refs, list):
                    continue
                for ref_index, ref in enumerate(change_refs):
                    if isinstance(ref, Mapping):
                        references.append(
                            {
                                "round_id": round_id,
                                "source": "claim_change",
                                "claim_id": claim_id,
                                "ref_index": ref_index,
                                "path": _text(ref.get("path")),
                                "locator": _text(ref.get("locator")),
                            }
                        )
    return references


def _declared_checks(data: Any) -> list[dict[str, Any]]:
    """Return value_check declarations from the audit, in audit order."""
    checks: list[dict[str, Any]] = []
    for round_item in _rounds(data):
        round_id = _text(round_item.get("id"))
        groups = round_item.get("value_checks")
        if not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, Mapping):
                continue
            assertions = group.get("assertions")
            count = len(assertions) if isinstance(assertions, list) else 0
            signatures: list[dict[str, Any]] = []
            if isinstance(assertions, list):
                for assertion in assertions:
                    if not isinstance(assertion, Mapping):
                        continue
                    signatures.append(
                        {
                            "path": _text(assertion.get("path")),
                            "locator": _text(assertion.get("locator")),
                            "field": _text(assertion.get("field")),
                            "op": _text(assertion.get("op")),
                            "expected": assertion.get("expected"),
                            "tolerance": (
                                assertion.get("tolerance")
                                if "tolerance" in assertion
                                else None
                            ),
                        }
                    )
            checks.append(
                {
                    "round_id": round_id,
                    "id": _text(group.get("id")),
                    "assertion_count": count,
                    "assertion_signatures": signatures,
                }
            )
    return checks


def _assertion_signature(assertion: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "path": _text(assertion.get("path")),
        "locator": _text(assertion.get("locator")),
        "field": _text(assertion.get("field")),
        "op": _text(assertion.get("op")),
        "expected": assertion.get("expected"),
        "tolerance": (
            assertion.get("tolerance") if "tolerance" in assertion else None
        ),
    }


def _assertion_counts(checks: list[dict[str, Any]]) -> dict[tuple[str, str], list[int]]:
    counts: dict[tuple[str, str], list[int]] = {}
    for check in checks:
        key = (check["round_id"], check["id"])
        counts.setdefault(key, []).append(check["assertion_count"])
    return counts


def _coverage(
    round_ids: list[str], covered_ids: set[str]
) -> dict[str, Any]:
    covered = [round_id for round_id in round_ids if round_id in covered_ids]
    uncovered = [round_id for round_id in round_ids if round_id not in covered_ids]
    total = len(round_ids)
    ratio = (len(covered) / total) if total else 0.0
    return {
        "total_rounds": total,
        "covered_rounds": len(covered),
        "ratio": ratio,
        "percent": round(ratio * 100, 1) if total else 0.0,
        "covered_round_ids": covered,
        "uncovered_round_ids": uncovered,
    }


# ---------------------------------------------------------------------------
# Drift and manifest fingerprint
# ---------------------------------------------------------------------------


def _normalize_drift(drift: Any) -> dict[str, Any] | None:
    if not isinstance(drift, Mapping):
        return None
    changed_files = _string_list(drift.get("changed_files"))
    removed_files = _string_list(drift.get("removed_files"))
    affected_round_ids = _string_list(drift.get("affected_round_ids"))
    explicit_flag = drift.get("needs_reaudit") is True
    check_only_stale = drift.get("check_only_stale") is True
    raw_status = drift.get("status")
    if isinstance(raw_status, str) and raw_status in DRIFT_STATUSES:
        status = raw_status
    elif changed_files or removed_files or affected_round_ids or explicit_flag or check_only_stale:
        status = DRIFT_CHANGED
    else:
        status = DRIFT_UNKNOWN
    needs_reaudit = (
        status == DRIFT_CHANGED
        or explicit_flag
        or check_only_stale
        or bool(changed_files)
        or bool(removed_files)
        or bool(affected_round_ids)
    )
    reason = drift.get("reason")
    if not _is_text(reason):
        reason = drift.get("note", "")
    normalized: dict[str, Any] = {
        key: value
        for key, value in drift.items()
        if key
        not in (
            "status",
            "changed_files",
            "removed_files",
            "affected_round_ids",
            "reason",
            "needs_reaudit",
            "check_only_stale",
        )
    }
    normalized.update(
        {
            "status": status,
            "changed_files": changed_files,
            "removed_files": removed_files,
            "affected_round_ids": affected_round_ids,
            "reason": _text(reason),
            "needs_reaudit": needs_reaudit,
            "check_only_stale": check_only_stale,
        }
    )
    return normalized


def _manifest_fingerprint(files: list[Mapping[str, Any]]) -> str:
    lines = []
    for item in files:
        path = item.get("path")
        sha256 = item.get("sha256")
        if isinstance(path, str) and isinstance(sha256, str):
            lines.append(f"{path}\0{sha256}")
    if not lines:
        return ""
    digest = hashlib.sha256("\n".join(sorted(lines)).encode("utf-8"))
    return digest.hexdigest()


def _envelope_mismatches(
    report: Mapping[str, Any], data: Mapping[str, Any], label: str
) -> list[str]:
    reasons: list[str] = []
    project = data.get("project")
    report_project = report.get("project_id")
    if (
        isinstance(report_project, str)
        and isinstance(project, Mapping)
        and isinstance(project.get("id"), str)
        and report_project != project["id"]
    ):
        reasons.append(f"{label} belongs to a different project")
    envelope = data.get("envelope")
    report_envelope = report.get("envelope")
    if isinstance(report_envelope, Mapping) and isinstance(envelope, Mapping):
        for key in ("id", "version"):
            if (
                key in report_envelope
                and key in envelope
                and report_envelope[key] != envelope[key]
            ):
                reasons.append(f"{label} belongs to a different envelope")
                break
    return reasons


def _round_id_from_error(message: str) -> str:
    match = _ROUND_ERROR_RE.match(message)
    return match.group(1) if match else ""


# ---------------------------------------------------------------------------
# Public API: collect verification
# ---------------------------------------------------------------------------


def run_verification(
    data: Mapping[str, Any],
    project_root: Any,
    *,
    snapshot: Any = None,
    drift: Any = None,
    checked_at: Any = None,
    round_evidence: Any = None,
) -> dict[str, Any]:
    """Run L2 and L3 verification against ``project_root`` and capture results.

    Returns a JSON-serializable dict with exactly ``evidence``, ``values``,
    ``evidence_errors``, ``value_errors``, ``snapshot``, ``drift`` and
    ``checked_at``.  Project files are only read.  A failed or unavailable
    check is recorded as data and never raised; the underlying reports are
    preserved verbatim so the report can link to every failure.

    When ``round_evidence`` (the metadata from
    :func:`roundweft.round_evidence.build_round_evidence`) is given, L2 and L3
    resolve each round's citations against that round's historical view and
    record the current-snapshot result separately.
    """
    evidence: dict[str, Any] = {}
    values: dict[str, Any] = {}
    evidence_errors: list[str] = []
    value_errors: list[str] = []

    try:
        manifest, errors = build_evidence_manifest(
            data, project_root, round_evidence=round_evidence
        )
    except Exception as error:  # pragma: no cover - defensive
        evidence_errors.append(
            f"evidence verification could not run: {error or type(error).__name__}"
        )
    else:
        if isinstance(manifest, Mapping):
            evidence = dict(manifest)
        if isinstance(errors, (list, tuple)):
            evidence_errors = [_text(item) for item in errors if item is not None]
        elif errors:
            evidence_errors = [_text(errors)]

    try:
        value_report = build_value_report(
            data, project_root, round_evidence=round_evidence
        )
    except Exception as error:
        value_errors.append(
            f"value verification could not run: {error or type(error).__name__}"
        )
    else:
        if isinstance(value_report, Mapping):
            values = dict(value_report)

    checked_at_value: Any
    if checked_at is None or isinstance(checked_at, str):
        checked_at_value = checked_at
    elif hasattr(checked_at, "isoformat"):
        checked_at_value = checked_at.isoformat()
    else:
        checked_at_value = str(checked_at)

    return {
        "evidence": evidence,
        "values": values,
        "evidence_errors": evidence_errors,
        "value_errors": value_errors,
        "snapshot": snapshot,
        "drift": drift,
        "checked_at": checked_at_value,
    }


# ---------------------------------------------------------------------------
# Public API: derive status
# ---------------------------------------------------------------------------


def _not_run_status(
    data: Mapping[str, Any],
    drift: Mapping[str, Any] | None,
    snapshot: Any,
    checked_at: Any,
    round_ids: list[str],
    declared_refs: list[dict[str, Any]],
    declared_checks: list[dict[str, Any]],
    declared_coverage: Mapping[str, Any],
) -> dict[str, Any]:
    declared_groups = len(declared_checks)
    declared_assertions = sum(
        check["assertion_count"] for check in declared_checks
    )
    needs_reaudit = bool(drift and drift["needs_reaudit"])
    coverage = dict(declared_coverage)
    coverage["basis"] = "declared"
    empty_coverage = _coverage(round_ids, set())
    l3 = {
        "groups": 0,
        "assertions": 0,
        "verified": 0,
        "failed": 0,
        "ambiguous": 0,
        "unsupported": 0,
        "passed_groups": 0,
        "failed_groups": 0,
        "group_status_counts": {status: 0 for status in VALUE_STATUSES},
        "reported_all_verified": None,
        "all_groups_verified": False,
        "all_verified": False,
        "declared_groups": declared_groups,
        "declared_assertions": declared_assertions,
        "coverage": coverage,
        "coverage_basis": "declared",
        "declared_coverage": dict(declared_coverage),
        "reported_coverage": empty_coverage,
        "value_errors": [],
    }
    l2 = {
        "available": False,
        "declared": len(declared_refs),
        "total": None,
        "verified": None,
        "partial": None,
        "whole_file": None,
        "unparsed": None,
        "failed": None,
        "all_verified": None,
        "non_verified": [],
        "failed_locators": [],
        "file_errors": [],
        "files": 0,
        "manifest_fingerprint": "",
    }
    incomplete = [{"kind": "not_run"}]
    if round_ids:
        incomplete.append(
            {"kind": "l3_coverage_gap", "uncovered_round_ids": list(round_ids)}
        )
    if needs_reaudit and drift is not None:
        incomplete.append(
            {
                "kind": "evidence_drift",
                "changed_files": list(drift["changed_files"]),
                "removed_files": list(drift["removed_files"]),
                "affected_round_ids": list(drift["affected_round_ids"]),
                "reason": drift["reason"],
                "check_only_stale": drift["check_only_stale"],
            }
        )
    notes = [
        "未运行证据核验：报告无法确认引用证据是否仍与当前文件一致。"
    ]
    if declared_groups:
        notes.append(
            f"审计记录声明了 {declared_groups} 组 L3 数值断言，"
            f"覆盖 {declared_coverage['covered_rounds']}/"
            f"{declared_coverage['total_rounds']} 轮；这些断言尚未执行。"
        )
    if needs_reaudit:
        notes.append("监测漂移记录显示证据基线已变化，需要重新审计。")
    return {
        "status": STATUS_NOT_RUN,
        "verification_present": False,
        "needs_reaudit": needs_reaudit,
        "stale": False,
        "stale_reasons": [],
        "drift": drift,
        "snapshot": snapshot,
        "checked_at": checked_at,
        "l2": l2,
        "l3": l3,
        "failures": [],
        "failure_counts": {
            "l3_groups": 0,
            "l3_failed": 0,
            "l3_ambiguous": 0,
            "l3_unsupported": 0,
            "l3_assertions": 0,
            "l2_failed": 0,
            "evidence_file_errors": 0,
            "value_errors": 0,
            "integrity_errors": 0,
            "total": 0,
        },
        "incomplete": incomplete,
        "approved_groups": 0,
        "approved_assertions": 0,
        "failed_groups": 0,
        "failed_assertions": 0,
        "unverified_rounds": list(round_ids),
        "unverified_round_count": len(round_ids),
        "l3_coverage": coverage,
        "declared_l3_coverage": dict(declared_coverage),
        "l3_coverage_ratio": coverage["ratio"],
        "l3_coverage_percent": coverage["percent"],
        "round_count": len(round_ids),
        "declared_groups": declared_groups,
        "declared_assertions": declared_assertions,
        "evidence_errors": [],
        "value_errors": [],
        "integrity_errors": [],
        "notes": notes,
    }


def verification_status(
    data: Mapping[str, Any], verification: Any = None
) -> dict[str, Any]:
    """Summarize L2/L3 verification for the report homepage.  Pure."""
    data_map: Mapping[str, Any] = data if isinstance(data, Mapping) else {}
    round_ids = _audited_round_ids(data_map)
    declared_refs = _declared_references(data_map)
    declared_checks = _declared_checks(data_map)
    declared_group_keys = [
        (check["round_id"], check["id"]) for check in declared_checks
    ]
    declared_group_counts = _assertion_counts(declared_checks)
    declared_covered_ids = {check["round_id"] for check in declared_checks}
    declared_coverage = _coverage(round_ids, declared_covered_ids)

    raw: Any = verification
    malformed_root = False
    if verification is not None and not isinstance(verification, Mapping):
        malformed_root = True
        raw = {}
    if not isinstance(raw, Mapping):
        raw = {}
    attempted = malformed_root or any(key in raw for key in _VERIFICATION_KEYS)

    drift = _normalize_drift(raw.get("drift"))
    snapshot = raw.get("snapshot")
    checked_at = raw.get("checked_at")

    if not attempted:
        return _not_run_status(
            data_map,
            drift,
            snapshot,
            checked_at,
            round_ids,
            declared_refs,
            declared_checks,
            declared_coverage,
        )

    integrity_errors: list[str] = []
    stale_reasons: list[str] = []
    if malformed_root:
        integrity_errors.append("verification result must be an object")

    evidence_errors = _error_list(
        raw.get("evidence_errors"), "evidence_errors", integrity_errors
    )
    value_errors = _error_list(
        raw.get("value_errors"), "value_errors", integrity_errors
    )

    # -- L2: evidence manifest ------------------------------------------------
    manifest_raw = raw.get("evidence")
    manifest: Mapping[str, Any] = {}
    if "evidence" not in raw or manifest_raw is None:
        if not evidence_errors:
            integrity_errors.append(
                "verification is missing the evidence manifest"
            )
    elif not isinstance(manifest_raw, Mapping):
        integrity_errors.append("evidence manifest must be an object")
    elif not manifest_raw:
        if not evidence_errors:
            integrity_errors.append("evidence manifest is empty")
    else:
        manifest = manifest_raw

    round_evidence_rounds: dict[str, dict[str, Any]] = {}
    round_evidence_limitations: list[str] = []
    if manifest:
        raw_round_evidence = manifest.get("round_evidence")
        if isinstance(raw_round_evidence, Mapping):
            raw_rounds = raw_round_evidence.get("rounds")
            if isinstance(raw_rounds, Mapping):
                for rid, entry in raw_rounds.items():
                    if not isinstance(entry, Mapping):
                        continue
                    scope = entry.get("scope")
                    if scope not in (
                        "historical_round",
                        "historical_unavailable",
                        "current_snapshot_fallback",
                    ):
                        continue
                    round_evidence_rounds[str(rid)] = {
                        "scope": scope,
                        "available": bool(entry.get("available")),
                        "reason": _text(entry.get("reason")),
                    }
            raw_limitations = raw_round_evidence.get("limitations")
            if isinstance(raw_limitations, list):
                round_evidence_limitations = [
                    _text(item) for item in raw_limitations
                ]
    historical_unavailable_ids = sorted(
        rid
        for rid, entry in round_evidence_rounds.items()
        if entry["scope"] == "historical_unavailable"
    )
    current_fallback_ids = sorted(
        rid
        for rid, entry in round_evidence_rounds.items()
        if entry["scope"] == "current_snapshot_fallback"
    )
    round_evidence_summary: dict[str, Any] = {}
    if round_evidence_rounds:
        round_evidence_summary = {
            "rounds": round_evidence_rounds,
            "historical_unavailable_round_ids": historical_unavailable_ids,
            "current_snapshot_fallback_round_ids": current_fallback_ids,
            "limitations": round_evidence_limitations,
        }

    locator_entries: list[dict[str, Any]] = []
    locator_counts = {status: 0 for status in LOCATOR_STATUSES}
    locators_present = False
    evidence_file_count = 0
    manifest_fingerprint = ""
    if manifest:
        files_raw = manifest.get("files")
        if isinstance(files_raw, list):
            file_entries = [item for item in files_raw if isinstance(item, Mapping)]
            evidence_file_count = len(file_entries)
            if len(file_entries) != len(files_raw):
                integrity_errors.append(
                    "evidence manifest files contain malformed entries"
                )
            manifest_fingerprint = _manifest_fingerprint(file_entries)
        else:
            integrity_errors.append("evidence manifest has no file list")
        locators_raw = manifest.get("locators")
        if isinstance(locators_raw, list):
            locators_present = True
            for index, entry in enumerate(locators_raw):
                if not isinstance(entry, Mapping):
                    integrity_errors.append(
                        f"evidence manifest locator {index} is malformed"
                    )
                    continue
                round_id = entry.get("round_id")
                path = entry.get("path")
                locator = entry.get("locator")
                status = entry.get("status")
                if (
                    not isinstance(round_id, str)
                    or not round_id
                    or not isinstance(path, str)
                    or not isinstance(locator, str)
                    or status not in LOCATOR_STATUSES
                ):
                    integrity_errors.append(
                        f"evidence manifest locator {index} is malformed"
                    )
                    continue
                source = entry.get("source", "round")
                if source not in ("round", "claim_change"):
                    integrity_errors.append(
                        f"evidence manifest locator {index} has an unknown source"
                    )
                    source = "round"
                normalized_entry: dict[str, Any] = {
                    "round_id": round_id,
                    "source": source,
                    "path": path,
                    "locator": locator,
                    "status": status,
                    "kind": _text(entry.get("kind")),
                    "reason": _text(entry.get("reason")),
                }
                if isinstance(entry.get("claim_id"), str):
                    normalized_entry["claim_id"] = entry["claim_id"]
                if isinstance(entry.get("ref_index"), int):
                    normalized_entry["ref_index"] = entry["ref_index"]
                locator_entries.append(normalized_entry)
                locator_counts[status] += 1
        else:
            integrity_errors.append("evidence manifest has no locator list")
        stale_reasons.extend(
            _envelope_mismatches(manifest, data_map, "evidence manifest")
        )

    if locators_present:
        if len(locator_entries) != len(declared_refs):
            stale_reasons.append(
                f"evidence verification covers {len(locator_entries)} of "
                f"{len(declared_refs)} cited references"
            )
        else:
            mismatch = False
            for declared, reported in zip(declared_refs, locator_entries):
                if (
                    declared["round_id"] != reported["round_id"]
                    or declared["path"] != reported["path"]
                    or declared["locator"] != reported["locator"]
                    or reported["source"] != declared["source"]
                ):
                    mismatch = True
                    break
                if (
                    declared["source"] == "claim_change"
                    and reported.get("claim_id") != declared["claim_id"]
                ):
                    mismatch = True
                    break
                if (
                    "ref_index" in reported
                    and reported["ref_index"] != declared["ref_index"]
                ):
                    mismatch = True
                    break
            if mismatch:
                stale_reasons.append(
                    "evidence verification does not match the current evidence references"
                )

    l2_total = len(locator_entries)
    l2_verified = locator_counts[LOCATOR_VERIFIED]
    l2_partial = locator_counts[LOCATOR_PARTIAL]
    l2_whole = locator_counts[LOCATOR_WHOLE_FILE]
    l2_unparsed = locator_counts[LOCATOR_UNPARSED]
    l2_failed = locator_counts[LOCATOR_FAILED]
    l2_non_verified = [
        dict(entry) for entry in locator_entries if entry["status"] != LOCATOR_VERIFIED
    ]
    l2_failed_entries = [
        entry for entry in locator_entries if entry["status"] == LOCATOR_FAILED
    ]
    evidence_stale = any(
        reason.startswith("evidence verification")
        or reason.startswith("evidence manifest")
        for reason in stale_reasons
    )
    l2_all_verified = (
        locators_present
        and l2_total == len(declared_refs)
        and l2_verified == l2_total
        and not evidence_errors
        and not evidence_stale
    )
    l2 = {
        "available": locators_present,
        "declared": len(declared_refs),
        "total": l2_total if locators_present else None,
        "verified": l2_verified if locators_present else None,
        "partial": l2_partial if locators_present else None,
        "whole_file": l2_whole if locators_present else None,
        "unparsed": l2_unparsed if locators_present else None,
        "failed": l2_failed if locators_present else None,
        "all_verified": l2_all_verified if locators_present else None,
        "non_verified": l2_non_verified,
        "failed_locators": [dict(entry) for entry in l2_failed_entries],
        "file_errors": list(evidence_errors),
        "files": evidence_file_count,
        "manifest_fingerprint": manifest_fingerprint,
    }

    # -- L3: value report -----------------------------------------------------
    values_raw = raw.get("values")
    values: Mapping[str, Any] = {}
    if "values" not in raw or values_raw is None:
        if not value_errors:
            integrity_errors.append("verification is missing the value report")
    elif not isinstance(values_raw, Mapping):
        integrity_errors.append("value report must be an object")
    elif not values_raw:
        if not value_errors:
            integrity_errors.append("value report is empty")
    else:
        values = values_raw

    groups: list[dict[str, Any]] = []
    assertion_counts = {status: 0 for status in VALUE_STATUSES}
    reported_all_verified: bool | None = None
    checks_present = False
    if values:
        checks_raw = values.get("checks")
        if isinstance(checks_raw, list):
            checks_present = True
        else:
            integrity_errors.append("value report has no check list")
            checks_raw = []
        summary = values.get("summary")
        if not isinstance(summary, Mapping):
            integrity_errors.append("value report has no summary")
            summary = {}

        for index, raw_check in enumerate(checks_raw):
            if not isinstance(raw_check, Mapping):
                integrity_errors.append(
                    f"value report check {index} is malformed"
                )
                continue
            round_id = raw_check.get("round_id")
            check_id = raw_check.get("id")
            if not isinstance(round_id, str) or not round_id:
                integrity_errors.append(
                    f"value report check {index} has no round id"
                )
                round_id = _text(round_id)
            if not isinstance(check_id, str) or not check_id:
                integrity_errors.append(
                    f"value report check {index} has no check id"
                )
                check_id = _text(check_id)
            statement = raw_check.get("statement")
            if not isinstance(statement, str):
                statement = _text(statement)
            status = raw_check.get("status")
            if status not in VALUE_STATUSES:
                integrity_errors.append(
                    f"value report check {round_id}/{check_id} has an unknown status"
                )
                status = UNSUPPORTED
            raw_assertions = raw_check.get("assertions")
            if not isinstance(raw_assertions, list):
                integrity_errors.append(
                    f"value report check {round_id}/{check_id} has no assertion list"
                )
                raw_assertions = []
            assertions: list[dict[str, Any]] = []
            failing: list[dict[str, Any]] = []
            for assertion_index, raw_assertion in enumerate(raw_assertions):
                if not isinstance(raw_assertion, Mapping):
                    integrity_errors.append(
                        f"value report check {round_id}/{check_id} "
                        f"assertion {assertion_index} is malformed"
                    )
                    continue
                assertion = dict(raw_assertion)
                assertion_status = assertion.get("status")
                if assertion_status not in VALUE_STATUSES:
                    integrity_errors.append(
                        f"value report check {round_id}/{check_id} "
                        f"assertion {assertion_index} has an unknown status"
                    )
                    assertion_status = UNSUPPORTED
                assertion["status"] = assertion_status
                assertion["reason"] = _text(assertion.get("reason"))
                for key in ("path", "locator", "field", "op"):
                    if key in assertion and not isinstance(assertion[key], str):
                        assertion[key] = _text(assertion[key])
                assertion.setdefault("path", "")
                assertion.setdefault("locator", "")
                assertions.append(assertion)
                assertion_counts[assertion_status] += 1
                if assertion_status != VERIFIED:
                    failing.append(assertion)

            if status == VERIFIED and failing:
                integrity_errors.append(
                    f"value report check {round_id}/{check_id} is marked "
                    "verified but has non-verified assertions"
                )
                status = _failure_status([item["status"] for item in failing])
            elif status != VERIFIED and not failing:
                if assertions or status != UNSUPPORTED:
                    integrity_errors.append(
                        f"value report check {round_id}/{check_id} is marked "
                        f"{status} but has no non-verified assertions"
                    )

            group: dict[str, Any] = {
                "round_id": round_id,
                "check_id": check_id,
                "id": check_id,
                "statement": statement,
                "status": status,
                "assertions": assertions,
                "failing_assertions": failing,
            }
            note = raw_check.get("note")
            if isinstance(note, str):
                group["note"] = note
            groups.append(group)

        group_status_counts = {status: 0 for status in VALUE_STATUSES}
        for group in groups:
            group_status_counts[group["status"]] += 1
        passed_groups = group_status_counts[VERIFIED]
        failed_groups = len(groups) - passed_groups
        assertion_total = sum(assertion_counts.values())
        approved_assertions = assertion_counts[VERIFIED]
        failed_assertions = assertion_total - approved_assertions

        if summary:
            if "all_verified" in summary:
                if isinstance(summary["all_verified"], bool):
                    reported_all_verified = summary["all_verified"]
                else:
                    integrity_errors.append(
                        "value report summary.all_verified must be a boolean"
                    )
            else:
                integrity_errors.append(
                    "value report summary has no all_verified flag"
                )
            computed_summary = {
                "groups": len(groups),
                "assertions": assertion_total,
                "verified": assertion_counts[VERIFIED],
                "failed": assertion_counts[VALUE_FAILED],
                "ambiguous": assertion_counts[AMBIGUOUS],
                "unsupported": assertion_counts[UNSUPPORTED],
            }
            for key, computed in computed_summary.items():
                if key in summary and summary.get(key) != computed:
                    integrity_errors.append(
                        f"value report summary {key} does not match its checks"
                    )
            if reported_all_verified is not None and reported_all_verified != (
                failed_groups == 0
            ):
                if groups or reported_all_verified is False:
                    integrity_errors.append(
                        "value report summary all_verified does not match its checks"
                    )

        reported_group_keys = [
            (group["round_id"], group["check_id"]) for group in groups
        ]
        reported_group_counts = _assertion_counts(
            [
                {
                    "round_id": group["round_id"],
                    "id": group["check_id"],
                    "assertion_count": len(group["assertions"]),
                }
                for group in groups
            ]
        )
        declared_signatures: dict[tuple[str, str], list[list[dict[str, Any]]]] = {}
        for check in declared_checks:
            key = (check["round_id"], check["id"])
            declared_signatures.setdefault(key, []).append(
                check["assertion_signatures"]
            )
        reported_signatures: dict[tuple[str, str], list[list[dict[str, Any]]]] = {}
        for group in groups:
            key = (group["round_id"], group["check_id"])
            reported_signatures.setdefault(key, []).append(
                [_assertion_signature(assertion) for assertion in group["assertions"]]
            )
        if checks_present:
            if reported_group_keys != declared_group_keys:
                stale_reasons.append(
                    f"value verification covers {len(reported_group_keys)} of "
                    f"{len(declared_group_keys)} declared value-check groups"
                )
            elif reported_group_counts != declared_group_counts:
                stale_reasons.append(
                    "value verification assertion counts do not match the current audit declarations"
                )
            elif reported_signatures != declared_signatures:
                stale_reasons.append(
                    "value verification assertions do not match the current audit declarations"
                )
        stale_reasons.extend(
            _envelope_mismatches(values, data_map, "value report")
        )
    else:
        group_status_counts = {status: 0 for status in VALUE_STATUSES}
        passed_groups = 0
        failed_groups = 0
        assertion_total = 0
        approved_assertions = 0
        failed_assertions = 0

    reported_covered_ids: set[str] = {
        group["round_id"] for group in groups
    }
    reported_coverage = _coverage(round_ids, reported_covered_ids)
    coverage = dict(reported_coverage)
    coverage["basis"] = "reported"

    value_stale = any(
        reason.startswith("value verification")
        or reason.startswith("value report")
        for reason in stale_reasons
    )
    l3_all_verified = (
        len(groups) > 0
        and failed_groups == 0
        and len(groups) == len(declared_checks)
        and not value_errors
        and not value_stale
        and reported_coverage["total_rounds"] > 0
        and reported_coverage["covered_rounds"]
        == reported_coverage["total_rounds"]
    )
    l3 = {
        "groups": len(groups),
        "assertions": assertion_total,
        "verified": assertion_counts[VERIFIED],
        "failed": assertion_counts[VALUE_FAILED],
        "ambiguous": assertion_counts[AMBIGUOUS],
        "unsupported": assertion_counts[UNSUPPORTED],
        "passed_groups": passed_groups,
        "failed_groups": failed_groups,
        "group_status_counts": group_status_counts,
        "reported_all_verified": reported_all_verified,
        "all_groups_verified": len(groups) > 0 and failed_groups == 0,
        "all_verified": l3_all_verified,
        "stale": value_stale,
        "declared_groups": len(declared_checks),
        "declared_assertions": sum(
            check["assertion_count"] for check in declared_checks
        ),
        "coverage": coverage,
        "coverage_basis": "reported",
        "declared_coverage": dict(declared_coverage),
        "reported_coverage": dict(reported_coverage),
        "value_errors": list(value_errors),
    }

    # -- Failures and incomplete items ---------------------------------------
    failures: list[dict[str, Any]] = []
    for group in groups:
        if group["status"] == VERIFIED:
            continue
        failing = group["failing_assertions"]
        if failing:
            message = (
                f"{group['status']}: {len(failing)} of {len(group['assertions'])} "
                "assertions not verified"
            )
        else:
            message = (
                f"{group['status']}: value check has no non-verified assertions"
            )
        failure: dict[str, Any] = {
            "kind": "l3_group",
            "status": group["status"],
            "round_id": group["round_id"],
            "check_id": group["check_id"],
            "id": group["check_id"],
            "statement": group["statement"],
            "assertions": [dict(item) for item in failing],
            "failing_assertions": [dict(item) for item in failing],
            "message": message,
        }
        if group.get("note"):
            failure["note"] = group["note"]
        failures.append(failure)
    for entry in l2_failed_entries:
        failure = {
            "kind": "l2_locator",
            "status": LOCATOR_FAILED,
            "round_id": entry["round_id"],
            "source": entry["source"],
            "path": entry["path"],
            "locator": entry["locator"],
            "reason": entry["reason"],
            "locator_kind": entry["kind"],
        }
        if "claim_id" in entry:
            failure["claim_id"] = entry["claim_id"]
        if "ref_index" in entry:
            failure["ref_index"] = entry["ref_index"]
        failures.append(failure)
    for message in evidence_errors:
        failure = {"kind": "evidence_file_error", "message": message}
        round_id = _round_id_from_error(message)
        if round_id:
            failure["round_id"] = round_id
        failures.append(failure)
    for message in value_errors:
        failures.append({"kind": "value_error", "message": message})
    for message in integrity_errors:
        failures.append({"kind": "integrity_error", "message": message})

    failure_counts = {
        "l3_groups": failed_groups,
        "l3_failed": group_status_counts[VALUE_FAILED],
        "l3_ambiguous": group_status_counts[AMBIGUOUS],
        "l3_unsupported": group_status_counts[UNSUPPORTED],
        "l3_assertions": failed_assertions,
        "l2_failed": l2_failed,
        "evidence_file_errors": len(evidence_errors),
        "value_errors": len(value_errors),
        "integrity_errors": len(integrity_errors),
        "total": (
            failed_groups
            + l2_failed
            + len(evidence_errors)
            + len(value_errors)
            + len(integrity_errors)
        ),
    }

    incomplete: list[dict[str, Any]] = []
    for entry in l2_non_verified:
        incomplete.append(
            {
                "kind": "l2_unverified",
                "status": entry["status"],
                "round_id": entry["round_id"],
                "path": entry["path"],
                "locator": entry["locator"],
                "reason": entry["reason"],
            }
        )
    coverage_gap = bool(reported_coverage["uncovered_round_ids"])
    if coverage_gap:
        incomplete.append(
            {
                "kind": "l3_coverage_gap",
                "uncovered_round_ids": list(
                    reported_coverage["uncovered_round_ids"]
                ),
            }
        )
    if historical_unavailable_ids:
        incomplete.append(
            {
                "kind": "historical_evidence_unavailable",
                "round_ids": list(historical_unavailable_ids),
                "reasons": {
                    rid: round_evidence_rounds[rid]["reason"]
                    for rid in historical_unavailable_ids
                },
                "reason": (
                    "historical round evidence could not be materialised; "
                    "the current snapshot is not used as a substitute for the "
                    "historical state"
                ),
            }
        )
    drift_changed = bool(drift and drift["needs_reaudit"])
    if drift_changed and drift is not None:
        incomplete.append(
            {
                "kind": "evidence_drift",
                "changed_files": list(drift["changed_files"]),
                "removed_files": list(drift["removed_files"]),
                "affected_round_ids": list(drift["affected_round_ids"]),
                "reason": drift["reason"],
                "check_only_stale": drift["check_only_stale"],
            }
        )
    stale = bool(stale_reasons)
    if stale:
        incomplete.append(
            {"kind": "stale_verification", "reasons": list(stale_reasons)}
        )
    if not round_ids:
        incomplete.append({"kind": "no_rounds"})

    hard_failure = bool(failures)
    if hard_failure:
        status = STATUS_FAILED
    elif (
        round_ids
        and l2_all_verified is True
        and l3_all_verified
        and not historical_unavailable_ids
        and not stale
        and not drift_changed
    ):
        status = STATUS_VERIFIED
    else:
        status = STATUS_PARTIAL

    unverified_rounds = list(reported_coverage["uncovered_round_ids"])
    needs_reaudit = drift_changed or stale

    notes: list[str] = []
    if current_fallback_ids:
        notes.append(
            f"第 {', '.join(current_fallback_ids)} 轮没有绑定的历史版本"
            "（非 Git 轮次）；L2/L3 以当前快照为回退范围核验，"
            "这些结果不代表当时的历史状态。"
        )
    if historical_unavailable_ids:
        notes.append(
            f"第 {', '.join(historical_unavailable_ids)} 轮的历史证据不可用，"
            "未用当前快照替代历史核验；这些轮次不能视为已验证。"
        )
    if status == STATUS_FAILED:
        notes.append(
            f"证据核验未通过：{failure_counts['total']} 个硬失败项"
            f"（L3 组 {failed_groups}、L2 定位 {l2_failed}、"
            f"文件错误 {len(evidence_errors)}、值检查错误 {len(value_errors)}、"
            f"报告完整性错误 {len(integrity_errors)}）。"
        )
    elif status == STATUS_VERIFIED:
        notes.append(
            "L2 定位与审计记录中声明的 L3 数值断言全部通过；"
            "这不代表研究判断或标签为真。"
        )
    else:
        if coverage_gap:
            notes.append(
                f"L3 仅覆盖 {reported_coverage['covered_rounds']}/"
                f"{reported_coverage['total_rounds']} 轮，"
                f"未覆盖轮次：{', '.join(unverified_rounds)}。"
            )
        if l2_non_verified:
            notes.append(
                f"L2 有 {len(l2_non_verified)} 个引用未精确核验"
                "（整文件/部分/无法解析的定位不算通过）。"
            )
        if not round_ids:
            notes.append("审计记录还没有已审计轮次，无法核验任何数值断言。")
        if drift_changed:
            notes.append("证据基线自上次快照以来发生变化，需要重新审计。")
        if stale:
            notes.append(
                "提供的核验结果与当前审计记录不一致，需要重新运行核验。"
            )
    if needs_reaudit and not drift_changed and stale:
        notes.append("核验结果已过期：请重新运行证据核验。")

    return {
        "status": status,
        "verification_present": True,
        "needs_reaudit": needs_reaudit,
        "stale": stale,
        "stale_reasons": list(stale_reasons),
        "drift": drift,
        "snapshot": snapshot,
        "checked_at": checked_at,
        "l2": l2,
        "l3": l3,
        "failures": failures,
        "failure_counts": failure_counts,
        "incomplete": incomplete,
        "approved_groups": passed_groups,
        "approved_assertions": approved_assertions,
        "failed_groups": failed_groups,
        "failed_assertions": failed_assertions,
        "unverified_rounds": unverified_rounds,
        "unverified_round_count": len(unverified_rounds),
        "l3_coverage": coverage,
        "declared_l3_coverage": dict(declared_coverage),
        "l3_coverage_ratio": coverage["ratio"],
        "l3_coverage_percent": coverage["percent"],
        "round_count": len(round_ids),
        "declared_groups": len(declared_checks),
        "declared_assertions": sum(
            check["assertion_count"] for check in declared_checks
        ),
        "evidence_errors": list(evidence_errors),
        "value_errors": list(value_errors),
        "integrity_errors": list(integrity_errors),
        "round_evidence": round_evidence_summary,
        "historical_unavailable_round_ids": list(historical_unavailable_ids),
        "current_snapshot_fallback_round_ids": list(current_fallback_ids),
        "notes": notes,
    }
