"""Resolve cited evidence against a research project and hash the cited files.

Both round-level and claim-change-level ``evidence_refs`` are verified.  Files
are hashed once no matter how many references cite them.  File-level problems
(missing, unreadable, or escaping paths) are returned in the error list; locator
problems are recorded per reference and in the locator summary instead, so the
default CLI exit behavior stays tied to file existence.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .locators import summarize_locators, verify_references
from .round_evidence import (
    round_roots,
    round_scope_map,
    validate_round_evidence_binding,
    verify_round_evidence_files,
)
from .schema import validate_dataset


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _collect_references(
    data: Mapping[str, Any],
) -> list[tuple[str, str, str | None, int, Mapping[str, Any]]]:
    """Return refs in audit order: round refs, then claim-change refs."""
    references: list[tuple[str, str, str | None, int, Mapping[str, Any]]] = []
    for round_item in data["rounds"]:
        round_id = round_item["id"]
        for ref_index, ref in enumerate(round_item["evidence_refs"]):
            references.append((round_id, "round", None, ref_index, ref))
        for change in round_item.get("claim_changes", []):
            claim_id = change["claim_id"]
            for ref_index, ref in enumerate(change.get("evidence_refs", [])):
                references.append(
                    (round_id, "claim_change", claim_id, ref_index, ref)
                )
    return references


def _error_prefix(
    round_id: str,
    source: str,
    claim_id: str | None,
    *,
    round_level_prefix: bool = False,
) -> str:
    if source == "claim_change":
        return f"round {round_id} claim change {claim_id}: "
    if round_level_prefix:
        return f"round {round_id}: "
    return ""


def _round_evidence_summary(
    metadata: Any, round_ids: Sequence[Any]
) -> dict[str, Any]:
    """Return the round-scope summary recorded in new-mode manifests."""
    rounds_map = metadata.get("rounds") if isinstance(metadata, Mapping) else None
    scopes = round_scope_map(metadata, round_ids)
    rounds_summary: dict[str, dict[str, Any]] = {}
    historical_unavailable: list[str] = []
    current_fallback: list[str] = []
    seen: set[str] = set()
    for rid in round_ids:
        key = str(rid)
        if key in seen:
            continue
        seen.add(key)
        entry = rounds_map.get(key) if isinstance(rounds_map, Mapping) else None
        scope = scopes.get(key, "current_snapshot_fallback")
        rounds_summary[key] = {
            "scope": scope,
            "available": bool(
                isinstance(entry, Mapping) and entry.get("available")
            ),
            "reason": entry.get("reason") if isinstance(entry, Mapping) else None,
        }
        if scope == "historical_unavailable":
            historical_unavailable.append(key)
        elif scope == "current_snapshot_fallback":
            current_fallback.append(key)
    limitations = (
        metadata.get("limitations") if isinstance(metadata, Mapping) else None
    )
    return {
        "version": (
            metadata.get("round_evidence_version")
            if isinstance(metadata, Mapping)
            else None
        ),
        "rounds": rounds_summary,
        "historical_unavailable_round_ids": historical_unavailable,
        "current_snapshot_fallback_round_ids": current_fallback,
        "limitations": list(limitations) if isinstance(limitations, list) else [],
    }


def build_evidence_manifest(
    data: Mapping[str, Any],
    project_root: str | Path,
    *,
    round_evidence: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Check every cited file and locator inside project_root and hash files.

    When ``round_evidence`` metadata is supplied, each round is checked against
    its own historical view (or an explicitly labelled fallback), and the
    current-snapshot result is recorded alongside it.  Without metadata the
    legacy single-snapshot behavior is unchanged.
    """
    errors = validate_dataset(data)
    if errors:
        return {}, errors

    root = Path(project_root).resolve()
    if not root.is_dir():
        return {}, [f"project root is not a directory: {project_root}"]

    references = _collect_references(data)
    if round_evidence is not None:
        return _build_round_bound_manifest(data, root, references, round_evidence)

    files: dict[str, dict[str, Any]] = {}
    for round_id, source, claim_id, _, ref in references:
        relative = ref["path"]
        prefix = _error_prefix(round_id, source, claim_id)
        candidate = (root / relative).resolve()
        try:
            resolved_relative = candidate.relative_to(root).as_posix()
        except ValueError:
            errors.append(f"{prefix}{relative} resolves outside the project root")
            continue
        if not candidate.is_file():
            errors.append(f"{prefix}missing evidence file: {relative}")
            continue
        if resolved_relative in files:
            continue
        try:
            files[resolved_relative] = {
                "path": resolved_relative,
                "sha256": _sha256(candidate),
                "size": candidate.stat().st_size,
            }
        except OSError as error:
            errors.append(
                f"{prefix}could not read evidence file {relative}: {error}"
            )

    results = verify_references([ref for *_, ref in references], root)
    locators: list[dict[str, Any]] = []
    for (round_id, source, claim_id, ref_index, _), result in zip(
        references, results
    ):
        entry: dict[str, Any] = {"round_id": round_id, "source": source}
        if claim_id is not None:
            entry["claim_id"] = claim_id
        entry["ref_index"] = ref_index
        entry.update(result)
        locators.append(entry)

    manifest = {
        "manifest_version": "0.1",
        "project_id": data["project"]["id"],
        "envelope": {
            "id": data["envelope"]["id"],
            "version": data["envelope"]["version"],
        },
        "algorithm": "sha256",
        "files": [files[path] for path in sorted(files)],
        "locators": locators,
        "locator_summary": summarize_locators(results),
    }
    return manifest, errors


def _build_round_bound_manifest(
    data: Mapping[str, Any],
    root: Path,
    references: list[tuple[str, str, str | None, int, Mapping[str, Any]]],
    metadata: Mapping[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Build the manifest for the opt-in per-round evidence mode."""
    round_ids = [round_item["id"] for round_item in data["rounds"]]
    binding_errors = validate_round_evidence_binding(
        metadata,
        project_id=data["project"]["id"],
        envelope_id=data["envelope"]["id"],
        envelope_version=data["envelope"]["version"],
        round_ids=round_ids,
    )
    if binding_errors:
        return {}, [
            "round evidence binding error: " + "; ".join(binding_errors)
        ]

    integrity_errors = verify_round_evidence_files(metadata)
    if integrity_errors:
        return {}, [
            "round evidence integrity error: " + "; ".join(integrity_errors)
        ]

    roots = round_roots(metadata)
    scopes = round_scope_map(metadata, round_ids)
    round_keys = [str(round_id) for round_id in round_ids]
    effective_roots = {
        key: roots.get(key, root) for key in round_keys
    }

    errors: list[str] = []
    files: dict[tuple[str, str], dict[str, Any]] = {}
    for round_id, source, claim_id, _, ref in references:
        round_key = str(round_id)
        round_root = effective_roots[round_key]
        scope = scopes.get(round_key, "current_snapshot_fallback")
        relative = ref["path"]
        prefix = _error_prefix(
            round_id, source, claim_id, round_level_prefix=True
        )
        candidate = (round_root / relative).resolve()
        try:
            resolved_relative = candidate.relative_to(round_root).as_posix()
        except ValueError:
            errors.append(f"{prefix}{relative} resolves outside the project root")
            continue
        if not candidate.is_file():
            errors.append(f"{prefix}missing evidence file: {relative}")
            continue
        key = (round_id, resolved_relative)
        if key in files:
            continue
        try:
            files[key] = {
                "path": resolved_relative,
                "sha256": _sha256(candidate),
                "size": candidate.stat().st_size,
                "round_id": round_id,
                "evidence_scope": scope,
            }
        except OSError as error:
            errors.append(
                f"{prefix}could not read evidence file {relative}: {error}"
            )

    results_by_index: dict[int, dict[str, Any]] = {}
    references_by_root: dict[Path, list[tuple[int, Mapping[str, Any]]]] = {}
    for index, (round_id, _source, _claim_id, _ref_index, ref) in enumerate(
        references
    ):
        round_root = effective_roots[str(round_id)]
        references_by_root.setdefault(round_root, []).append((index, ref))
    for round_root, items in references_by_root.items():
        results = verify_references([ref for _, ref in items], round_root)
        for (index, _), result in zip(items, results):
            results_by_index[index] = result
    current_results = verify_references(
        [ref for *_, ref in references], root
    )

    locators: list[dict[str, Any]] = []
    for index, (round_id, source, claim_id, ref_index, _) in enumerate(references):
        round_key = str(round_id)
        scope = scopes.get(round_key, "current_snapshot_fallback")
        current = current_results[index]
        entry: dict[str, Any] = {"round_id": round_id, "source": source}
        if claim_id is not None:
            entry["claim_id"] = claim_id
        entry["ref_index"] = ref_index
        entry.update(results_by_index[index])
        entry["evidence_scope"] = scope
        entry["current_status"] = current.get("status")
        entry["current_reason"] = current.get("reason")
        locators.append(entry)

    primary_results = [results_by_index[index] for index in range(len(references))]
    summary = _round_evidence_summary(metadata, round_ids)
    manifest = {
        "manifest_version": "0.1",
        "project_id": data["project"]["id"],
        "envelope": {
            "id": data["envelope"]["id"],
            "version": data["envelope"]["version"],
        },
        "algorithm": "sha256",
        "files": [files[key] for key in sorted(files)],
        "locators": locators,
        "locator_summary": summarize_locators(primary_results),
        "round_scopes": dict(scopes),
        "round_evidence": summary,
        "current_locator_summary": summarize_locators(current_results),
    }
    return manifest, errors
