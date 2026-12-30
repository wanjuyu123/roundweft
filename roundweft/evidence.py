"""Resolve cited evidence against a research project and hash the cited files.

Both round-level and claim-change-level ``evidence_refs`` are verified.  Files
are hashed once no matter how many references cite them.  File-level problems
(missing, unreadable, or escaping paths) are returned in the error list; locator
problems are recorded per reference and in the locator summary instead, so the
default CLI exit behavior stays tied to file existence.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .locators import summarize_locators, verify_references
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


def _error_prefix(round_id: str, source: str, claim_id: str | None) -> str:
    if source == "claim_change":
        return f"round {round_id} claim change {claim_id}: "
    return ""


def build_evidence_manifest(
    data: Mapping[str, Any], project_root: str | Path
) -> tuple[dict[str, Any], list[str]]:
    """Check every cited file and locator inside project_root and hash files."""
    errors = validate_dataset(data)
    if errors:
        return {}, errors

    root = Path(project_root).resolve()
    if not root.is_dir():
        return {}, [f"project root is not a directory: {project_root}"]

    references = _collect_references(data)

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
