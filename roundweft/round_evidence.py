"""Per-round historical evidence views for Semantic monitoring.

The semantic monitor snapshots the project's *current* working tree.  A single
snapshot is enough to check what is true now, but it cannot answer what a
round's result was before later rounds overwrote the same files.  This module
materialises a read-only view of the selected project material at each inferred
Git round's version, so the auditor and the verifier can work against the right
historical files.

Public API
----------
``ROUND_EVIDENCE_VERSION``
    Schema version of the metadata written by :func:`build_round_evidence`.
``build_round_evidence(project_root, rounds, selected_paths, out_root, *,
project_id, envelope_id, envelope_version, snapshot_fingerprint)``
    Materialise one view per round under ``out_root/<round_id>/files``.  Only
    paths in ``selected_paths`` (the current snapshot's selected material
    layer) are included, so indexed-only, excluded, hidden and sensitive paths
    never enter a round view.  Rounds whose source is not a resolvable Git
    commit, or whose committed files cannot be materialised completely, are
    marked ``available: false``; they are never silently replaced with
    current files.
``validate_round_evidence_identity(...)``
    Verify project/envelope/snapshot/selected-path/round-id binding.
``verify_round_evidence_files(metadata)``
    Re-hash every materialised round view.  Used before and after an external
    auditor runs, so a runner cannot alter historical evidence unnoticed.
``round_roots(metadata)``
    Mapping of available round ids to their historical file roots.
``round_allowed_paths(metadata, fallback_paths)``
    Mapping of round ids to the paths that may be cited for that round.
``round_scope_map(metadata, round_ids)``
    Map each round to ``historical_round`` or ``current_snapshot_fallback``.

The module is read-only with respect to the project and Git repository.  It
uses only the local Git executable to read committed trees and blobs directly
(no working-tree checkout, EOL conversion or archive filters).
"""

from __future__ import annotations

import os
from .boundaries import is_redirect, unsafe_member

import hashlib
import json
import re
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from .observations import (
    _commit_info,
    _commit_parents,
    _git,
    _inspect_repo,
    _ls_tree,
    _resolve_commit,
)

ROUND_EVIDENCE_VERSION = "0.1"
KIND = "round_evidence"

#: A historical file larger than this is not copied into a round view.
MAX_ROUND_FILE_BYTES = 25 * 1024 * 1024
#: Total copied bytes across all round views in one run.
MAX_ROUND_TOTAL_BYTES = 512 * 1024 * 1024
#: Maximum selected files requested from a single round tree.
MAX_ROUND_FILES = 2000
#: Blob OIDs passed to one ``git cat-file --batch`` invocation.
_BLOB_BATCH = 200

__all__ = [
    "ROUND_EVIDENCE_VERSION",
    "KIND",
    "RoundEvidenceError",
    "build_round_evidence",
    "validate_round_evidence_identity",
    "validate_round_evidence_binding",
    "verify_round_evidence_files",
    "round_roots",
    "round_allowed_paths",
    "round_scope_map",
]

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


class RoundEvidenceError(ValueError):
    """Raised when round evidence cannot be prepared safely."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relative(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().replace("\\", "/")
    if not text or any(ord(ch) < 32 for ch in text):
        return None
    while text.startswith("./"):
        text = text[2:]
    if (
        not text
        or text.startswith("/")
        or _DRIVE_RE.match(text)
        or _SCHEME_RE.match(text)
        or "://" in text
    ):
        return None
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return None
    return "/".join(parts)


def _selected_paths_digest(selected: Sequence[str]) -> str:
    payload = "\n".join(sorted(set(selected))).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _normalise_selected(paths: Sequence[Any]) -> list[str]:
    result: set[str] = set()
    for raw in paths:
        safe = _safe_relative(raw)
        if safe is not None:
            result.add(safe)
    return sorted(result)


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _unavailable_entry(
    *,
    round_id: str,
    reason: str,
    source_kind: str | None,
    ref: str | None = None,
    parent: str | None = None,
    subject: str | None = None,
    date: str | None = None,
    limitations: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "round_id": round_id,
        "available": False,
        "reason": reason,
        "source_kind": source_kind,
        "ref": ref,
        "parent": parent,
        "subject": subject,
        "date": date,
        "files_root": None,
        "manifest": None,
        "file_count": 0,
        "limitations": list(limitations),
    }


def _read_git_blobs(
    repo: Mapping[str, Any], oids: Sequence[str]
) -> tuple[dict[str, bytes], list[str]]:
    """Read exact committed blob bytes, without checkout/EOL conversion.

    ``git archive`` applies working-tree conversion (for example
    ``core.autocrlf``) to archived contents on some hosts.  The historical
    round view must match the committed version byte-for-byte, so read the
    blobs directly from the object database.
    """
    result: dict[str, bytes] = {}
    problems: list[str] = []
    unique = list(dict.fromkeys(oids))
    for start in range(0, len(unique), _BLOB_BATCH):
        batch = unique[start : start + _BLOB_BATCH]
        completed = _git(
            ["cat-file", "--batch"],
            repo["top"],
            timeout=300,
            stdin=("\n".join(batch) + "\n").encode("ascii"),
        )
        if completed is None or completed.returncode != 0:
            detail = ""
            if completed is not None:
                detail = (completed.stderr or b"").decode("utf-8", "replace").strip()
            problems.append(
                "git cat-file --batch failed" + (f": {detail[:400]}" if detail else "")
            )
            continue
        data = completed.stdout
        position = 0
        for oid in batch:
            newline = data.find(b"\n", position)
            if newline < 0:
                problems.append(f"truncated git cat-file output at {oid[:12]}")
                return result, problems
            header = data[position:newline].decode("ascii", "replace").split()
            position = newline + 1
            if len(header) >= 2 and header[1] == "missing":
                problems.append(f"Git object {oid[:12]} is missing")
                continue
            if len(header) != 3 or header[0] != oid or header[1] != "blob":
                problems.append(
                    f"unexpected git cat-file header for {oid[:12]}: "
                    + " ".join(header[:3])
                )
                return result, problems
            try:
                size = int(header[2])
            except ValueError:
                problems.append(f"invalid blob size for {oid[:12]}")
                return result, problems
            content = data[position : position + size]
            if len(content) != size:
                problems.append(f"truncated Git blob {oid[:12]}")
                return result, problems
            position += size
            if data[position : position + 1] == b"\n":
                position += 1
            result[oid] = content
    return result, problems


def build_round_evidence(
    project_root: str | Path,
    rounds: Sequence[Mapping[str, Any]],
    selected_paths: Sequence[str],
    out_root: str | Path,
    *,
    project_id: str,
    envelope_id: str,
    envelope_version: int,
    snapshot_fingerprint: str,
) -> dict[str, Any]:
    """Materialise per-round historical evidence views for Git rounds.

    Returns JSON-safe metadata.  It writes only under ``out_root`` and reads
    the project's Git history read-only.  Rounds that are not Git commits, or
    whose committed files cannot be materialised completely, are recorded as
    unavailable rather than being filled from the current working tree.
    """
    try:
        root = Path(project_root).resolve()
    except (TypeError, OSError, ValueError) as error:
        raise RoundEvidenceError("project root is not a usable path") from error
    if not root.is_dir():
        raise RoundEvidenceError(f"project root is not a directory: {project_root}")
    try:
        out = Path(out_root).resolve()
    except (TypeError, OSError, ValueError) as error:
        raise RoundEvidenceError("round evidence output is not usable") from error
    if out.exists() and any(out.iterdir()):
        raise RoundEvidenceError(f"round evidence output directory is not empty: {out}")
    out.mkdir(parents=True, exist_ok=True)

    selected = _normalise_selected(selected_paths)
    selected_digest = _selected_paths_digest(selected)
    limitations: list[str] = []
    rounds_meta: dict[str, dict[str, Any]] = {}

    def _source_kind(round_item: Mapping[str, Any]) -> str | None:
        source = round_item.get("source")
        if isinstance(source, Mapping) and isinstance(source.get("kind"), str):
            return source["kind"]
        return None

    if len(selected) > MAX_ROUND_FILES:
        reason = (
            f"selected material has {len(selected)} file(s), above the "
            f"{MAX_ROUND_FILES}-file round-evidence cap; historical round "
            "versions cannot be materialised completely"
        )
        for round_item in rounds:
            rid = str(round_item.get("id", ""))
            if rid:
                rounds_meta[rid] = _unavailable_entry(
                    round_id=rid, reason=reason, source_kind=_source_kind(round_item)
                )
        metadata = {
            "round_evidence_version": ROUND_EVIDENCE_VERSION,
            "kind": KIND,
            "project_id": project_id,
            "envelope_id": envelope_id,
            "envelope_version": envelope_version,
            "snapshot_fingerprint": snapshot_fingerprint,
            "selected_paths_sha256": selected_digest,
            "selected_file_count": len(selected),
            "rounds": rounds_meta,
            "limitations": [reason],
        }
        _write_json(out / "index.json", metadata)
        return metadata

    selected_for_views = selected
    repo = _inspect_repo(root)
    if repo is None:
        reason = (
            "project is not a Git work tree; no historical round versions are "
            "available for this round"
        )
        for round_item in rounds:
            rid = str(round_item.get("id", ""))
            if rid:
                rounds_meta[rid] = _unavailable_entry(
                    round_id=rid,
                    reason=reason,
                    source_kind=_source_kind(round_item),
                )
        metadata = {
            "round_evidence_version": ROUND_EVIDENCE_VERSION,
            "kind": KIND,
            "project_id": project_id,
            "envelope_id": envelope_id,
            "envelope_version": envelope_version,
            "snapshot_fingerprint": snapshot_fingerprint,
            "selected_paths_sha256": selected_digest,
            "selected_file_count": len(selected),
            "rounds": rounds_meta,
            "limitations": [reason],
        }
        _write_json(out / "index.json", metadata)
        return metadata

    prefix = str(repo.get("prefix") or "")
    tree_cache: dict[str, dict[str, Any] | None] = {}
    total_bytes_limit = MAX_ROUND_TOTAL_BYTES
    total_bytes_used = 0
    for round_item in rounds:
        rid = str(round_item.get("id", ""))
        if not rid:
            continue
        source = round_item.get("source")
        source = source if isinstance(source, Mapping) else {}
        kind = source.get("kind")
        if kind != "git":
            rounds_meta[rid] = _unavailable_entry(
                round_id=rid,
                reason=f"round source kind is {kind!r}, not a Git commit",
                source_kind=kind if isinstance(kind, str) else None,
            )
            continue
        commit = _resolve_commit(repo, source.get("ref"))
        if commit is None:
            rounds_meta[rid] = _unavailable_entry(
                round_id=rid,
                reason=f"could not resolve Git commit {source.get('ref')!r}",
                source_kind="git",
            )
            continue
        parents = _commit_parents(repo, commit)
        parent = parents[0] if parents else None
        info = _commit_info(repo, commit) or {}
        subject = str(info.get("subject") or source.get("subject") or "")
        date = str(info.get("date") or source.get("date") or "")

        if commit not in tree_cache:
            tree_cache[commit] = _ls_tree(repo, commit)
        tree = tree_cache[commit]
        if tree is None:
            rounds_meta[rid] = _unavailable_entry(
                round_id=rid,
                reason=f"could not read Git tree for {commit[:12]}",
                source_kind="git",
                ref=commit,
                parent=parent,
                subject=subject,
                date=date,
            )
            continue

        accepted: list[str] = []
        absent: list[str] = []
        skipped: list[str] = []
        round_limitations: list[str] = []
        expected_bytes = 0
        for relative in selected_for_views:
            repo_path = prefix + relative
            entry = tree.get(repo_path)
            if entry is None:
                absent.append(relative)
                continue
            if entry.get("type") != "blob" or entry.get("mode") not in (
                "100644",
                "100755",
            ):
                skipped.append(
                    f"{relative}: Git entry is not a regular file "
                    f"(mode {entry.get('mode')!r}, type {entry.get('type')!r})"
                )
                continue
            size = entry.get("size")
            if not isinstance(size, int):
                skipped.append(f"{relative}: Git tree size is unavailable")
                continue
            if size > MAX_ROUND_FILE_BYTES:
                skipped.append(
                    f"{relative}: {size} bytes exceeds the "
                    f"{MAX_ROUND_FILE_BYTES}-byte historical round-view cap"
                )
                continue
            if total_bytes_used + expected_bytes + size > total_bytes_limit:
                round_limitations.append(
                    f"round evidence budget ({total_bytes_limit} bytes) was reached; "
                    "remaining files were omitted"
                )
                break
            accepted.append(relative)
            expected_bytes += size

        if skipped or round_limitations:
            reasons: list[str] = []
            if skipped:
                reasons.append(
                    "existing selected file(s) could not be materialised: "
                    + "; ".join(skipped)
                )
            reasons.extend(round_limitations)
            rounds_meta[rid] = _unavailable_entry(
                round_id=rid,
                reason="historical round view is incomplete: " + "; ".join(reasons),
                source_kind="git",
                ref=commit,
                parent=parent,
                subject=subject,
                date=date,
                limitations=round_limitations,
            )
            continue

        if not accepted:
            reasons = list(round_limitations)
            if not selected_for_views:
                reasons.append("the current material scope selected no files")
            elif not skipped and len(absent) == len(selected_for_views):
                reasons.append("none of the selected paths exist in this round's Git tree")
            if skipped:
                reasons.append("all existing files were skipped by caps/type rules")
            rounds_meta[rid] = _unavailable_entry(
                round_id=rid,
                reason="; ".join(reasons) or "no historical files were materialised",
                source_kind="git",
                ref=commit,
                parent=parent,
                subject=subject,
                date=date,
                limitations=round_limitations,
            )
            continue

        round_dir = out / rid
        files_dir = round_dir / "files"
        files_dir.mkdir(parents=True, exist_ok=True)
        extracted: dict[str, dict[str, Any]] = {}
        entries = [(relative, tree[prefix + relative]) for relative in accepted]
        blobs, blob_problems = _read_git_blobs(
            repo, [entry["oid"] for _, entry in entries]
        )
        for relative, entry in entries:
            oid = entry.get("oid")
            content = blobs.get(oid) if isinstance(oid, str) else None
            if content is None:
                blob_problems.append(
                    f"{relative}: committed Git blob could not be read"
                )
                continue
            expected_size = entry.get("size")
            if isinstance(expected_size, int) and len(content) != expected_size:
                blob_problems.append(
                    f"{relative}: committed blob size does not match the Git tree"
                )
                continue
            if len(content) > MAX_ROUND_FILE_BYTES:
                blob_problems.append(
                    f"{relative}: historical file exceeds the "
                    f"{MAX_ROUND_FILE_BYTES}-byte per-file cap"
                )
                continue
            target = (files_dir / relative).resolve()
            try:
                target.relative_to(files_dir.resolve())
            except ValueError:
                blob_problems.append(f"{relative}: unsafe historical path")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            extracted[relative] = {
                "path": relative,
                "sha256": _sha256_bytes(content),
                "size": len(content),
            }

        missing = sorted(set(accepted) - set(extracted))
        if blob_problems:
            round_limitations.extend(blob_problems)
        if missing:
            round_limitations.append(
                f"{len(missing)} expected file(s) could not be read from the commit"
            )
        if blob_problems or missing:
            # Do not expose a partial historical view as if it were complete.
            rounds_meta[rid] = _unavailable_entry(
                round_id=rid,
                reason="historical round view could not be materialised completely",
                source_kind="git",
                ref=commit,
                parent=parent,
                subject=subject,
                date=date,
                limitations=round_limitations,
            )
            # Remove partial files; the unavailable metadata is the honest result.
            shutil.rmtree(round_dir, ignore_errors=True)
            continue

        materialised_bytes = sum(item["size"] for item in extracted.values())
        total_bytes_used += materialised_bytes
        files = [extracted[path] for path in sorted(extracted)]
        manifest = {
            "round_evidence_version": ROUND_EVIDENCE_VERSION,
            "round_id": rid,
            "ref": commit,
            "parent": parent,
            "subject": subject,
            "date": date,
            "complete": True,
            "selected_file_count": len(selected_for_views),
            "files": files,
            "absent_paths": sorted(absent),
            "skipped": skipped,
            "limitations": round_limitations,
        }
        _write_json(round_dir / "manifest.json", manifest)
        rounds_meta[rid] = {
            "round_id": rid,
            "available": True,
            "reason": None,
            "ref": commit,
            "parent": parent,
            "subject": subject,
            "date": date,
            "source_kind": "git",
            "complete": True,
            "files_root": str(files_dir.resolve()),
            "manifest": str((round_dir / "manifest.json").resolve()),
            "file_count": len(files),
            "absent_paths": sorted(absent),
            "skipped": skipped,
            "limitations": round_limitations,
        }

    limitations.extend(
        f"Round {rid}: {entry.get('reason')}"
        for rid, entry in rounds_meta.items()
        if not entry.get("available")
    )
    metadata = {
        "round_evidence_version": ROUND_EVIDENCE_VERSION,
        "kind": KIND,
        "project_id": project_id,
        "envelope_id": envelope_id,
        "envelope_version": envelope_version,
        "snapshot_fingerprint": snapshot_fingerprint,
        "selected_paths_sha256": selected_digest,
        "selected_file_count": len(selected),
        "rounds": rounds_meta,
        "limitations": limitations,
    }
    _write_json(out / "index.json", metadata)
    return metadata


def validate_round_evidence_identity(
    metadata: Any,
    *,
    project_id: Any,
    envelope_id: Any,
    envelope_version: Any,
    snapshot_fingerprint: Any,
    manifest_files: Sequence[str],
    round_ids: Sequence[str],
) -> list[str]:
    """Return identity/binding errors for round evidence metadata."""
    errors: list[str] = []
    if not isinstance(metadata, Mapping):
        return ["round evidence metadata must be an object"]
    if metadata.get("round_evidence_version") != ROUND_EVIDENCE_VERSION:
        errors.append("round evidence version does not match")
    if metadata.get("kind") != KIND:
        errors.append("round evidence kind does not match")
    if metadata.get("project_id") != project_id:
        errors.append("round evidence belongs to a different project")
    if metadata.get("envelope_id") != envelope_id:
        errors.append("round evidence belongs to a different envelope")
    if metadata.get("envelope_version") != envelope_version:
        errors.append("round evidence envelope version does not match")
    if metadata.get("snapshot_fingerprint") != snapshot_fingerprint:
        errors.append("round evidence belongs to a different snapshot")
    selected = _normalise_selected(list(manifest_files))
    if metadata.get("selected_paths_sha256") != _selected_paths_digest(selected):
        errors.append("round evidence selected-path scope does not match the snapshot")
    rounds_map = metadata.get("rounds")
    if not isinstance(rounds_map, Mapping):
        errors.append("round evidence has no round map")
    else:
        recorded = {str(key) for key in rounds_map}
        expected = {str(item) for item in round_ids}
        if recorded != expected:
            errors.append(
                "round evidence round ids do not match the envelope: "
                f"recorded={sorted(recorded)}, expected={sorted(expected)}"
            )
    return errors


def validate_round_evidence_binding(
    metadata: Any,
    *,
    project_id: Any,
    envelope_id: Any,
    envelope_version: Any,
    round_ids: Sequence[str],
) -> list[str]:
    """Return identity errors that do not depend on the current snapshot."""
    errors: list[str] = []
    if not isinstance(metadata, Mapping):
        return ["round evidence metadata must be an object"]
    if metadata.get("round_evidence_version") != ROUND_EVIDENCE_VERSION:
        errors.append("round evidence version does not match")
    if metadata.get("kind") != KIND:
        errors.append("round evidence kind does not match")
    if metadata.get("project_id") != project_id:
        errors.append("round evidence belongs to a different project")
    if metadata.get("envelope_id") != envelope_id:
        errors.append("round evidence belongs to a different envelope")
    if metadata.get("envelope_version") != envelope_version:
        errors.append("round evidence envelope version does not match")
    rounds_map = metadata.get("rounds")
    if not isinstance(rounds_map, Mapping):
        errors.append("round evidence has no round map")
    else:
        recorded = {str(key) for key in rounds_map}
        expected = {str(item) for item in round_ids}
        if recorded != expected:
            errors.append(
                "round evidence round ids do not match the envelope: "
                f"recorded={sorted(recorded)}, expected={sorted(expected)}"
            )
    return errors


def verify_round_evidence_files(metadata: Any) -> list[str]:
    """Re-hash every available round view; return integrity errors."""
    errors: list[str] = []
    if not isinstance(metadata, Mapping):
        return ["round evidence metadata must be an object"]
    rounds_map = metadata.get("rounds")
    if not isinstance(rounds_map, Mapping):
        return ["round evidence has no round map"]
    for rid, entry in rounds_map.items():
        if not isinstance(entry, Mapping) or not entry.get("available"):
            continue
        manifest_path = entry.get("manifest")
        files_root = entry.get("files_root")
        if not isinstance(manifest_path, str) or not isinstance(files_root, str):
            errors.append(f"round {rid}: available view is missing its manifest/files root")
            continue
        try:
            manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            errors.append(f"round {rid}: could not read round manifest ({error})")
            continue
        files = manifest.get("files") if isinstance(manifest, Mapping) else None
        if not isinstance(files, list):
            errors.append(f"round {rid}: round manifest has no file list")
            continue
        root = Path(files_root)
        if is_redirect(root):
            errors.append(f"round {rid}: linked historical root")
            continue
        expected_paths: set[str] = set()
        for item in files:
            if not isinstance(item, Mapping):
                errors.append(f"round {rid}: malformed round manifest file entry")
                continue
            relative = _safe_relative(item.get("path"))
            expected_sha = item.get("sha256")
            expected_size = item.get("size")
            if relative is None or not isinstance(expected_sha, str):
                errors.append(f"round {rid}: malformed round manifest file entry")
                continue
            expected_paths.add(relative)
            if unsafe_member(root, root / relative):
                errors.append(f"round {rid}: unsafe historical path {relative}")
                continue
            target = (root / relative).resolve()
            try:
                target.relative_to(root.resolve())
            except ValueError:
                errors.append(f"round {rid}: unsafe historical path {relative}")
                continue
            if not target.is_file():
                errors.append(f"round {rid}: missing historical file {relative}")
                continue
            try:
                actual_sha = _sha256_file(target)
                actual_size = target.stat().st_size
            except OSError as error:
                errors.append(f"round {rid}: could not read historical file {relative} ({error})")
                continue
            if actual_sha != expected_sha or (
                isinstance(expected_size, int) and actual_size != expected_size
            ):
                errors.append(f"round {rid}: historical file changed: {relative}")
        if root.is_dir():
            actual_paths = set()
            for current, dirs, names in os.walk(root, followlinks=False):
                base = Path(current)
                linked = [name for name in dirs if is_redirect(base / name)]
                if linked:
                    errors.append(f"round {rid}: linked historical directory")
                    dirs[:] = [name for name in dirs if name not in linked]
                actual_paths.update((base / name).relative_to(root).as_posix() for name in names)
            extra = sorted(actual_paths - expected_paths)
            if extra:
                errors.append(
                    f"round {rid}: unexpected file(s) in historical view: "
                    + ", ".join(extra[:5])
                )
        else:
            errors.append(f"round {rid}: historical files root is missing")
    return errors


def round_roots(metadata: Any) -> dict[str, Path]:
    """Return ``{round_id: files_root}`` for available historical round views."""
    result: dict[str, Path] = {}
    if not isinstance(metadata, Mapping):
        return result
    rounds_map = metadata.get("rounds")
    if not isinstance(rounds_map, Mapping):
        return result
    for rid, entry in rounds_map.items():
        if not isinstance(entry, Mapping) or not entry.get("available"):
            continue
        root = entry.get("files_root")
        if isinstance(root, str) and Path(root).is_dir():
            result[str(rid)] = Path(root)
    return result


def round_allowed_paths(
    metadata: Any, fallback_paths: Sequence[str]
) -> dict[str, set[str]]:
    """Return allowed evidence paths per round (historical or current fallback)."""
    fallback = set(_normalise_selected(list(fallback_paths)))
    result: dict[str, set[str]] = {}
    rounds_map = metadata.get("rounds") if isinstance(metadata, Mapping) else None
    if not isinstance(rounds_map, Mapping):
        return result
    for rid, entry in rounds_map.items():
        allowed: set[str] | None = None
        if isinstance(entry, Mapping) and entry.get("available"):
            manifest_path = entry.get("manifest")
            if isinstance(manifest_path, str):
                try:
                    manifest = json.loads(
                        Path(manifest_path).read_text(encoding="utf-8")
                    )
                    files = manifest.get("files") if isinstance(manifest, Mapping) else None
                    if isinstance(files, list):
                        allowed = {
                            safe
                            for item in files
                            if isinstance(item, Mapping)
                            for safe in [_safe_relative(item.get("path"))]
                            if safe is not None
                        }
                except (OSError, ValueError):
                    allowed = None
        result[str(rid)] = allowed if allowed is not None else set(fallback)
    return result


def round_scope_map(metadata: Any, round_ids: Sequence[str]) -> dict[str, str]:
    """Map each round to historical or current-snapshot fallback scope."""
    result: dict[str, str] = {}
    rounds_map = metadata.get("rounds") if isinstance(metadata, Mapping) else None
    for rid in round_ids:
        key = str(rid)
        entry = rounds_map.get(key) if isinstance(rounds_map, Mapping) else None
        if isinstance(entry, Mapping) and entry.get("available"):
            result[key] = "historical_round"
        elif isinstance(entry, Mapping) and entry.get("source_kind") == "git":
            result[key] = "historical_unavailable"
        else:
            result[key] = "current_snapshot_fallback"
    return result
