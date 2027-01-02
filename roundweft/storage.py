"""Storage lifecycle utilities for monitored Roundweft projects.

The monitor keeps one immutable run directory per successful run under
``<state>/runs/NNNN`` and, when deduplication is enabled, a content-addressed
object store under ``<state>/objects/<sha256[:2]>/<sha256>``.  Snapshot files
are hardlinks to those objects when the filesystem supports them.  Over time a
project therefore accumulates run history, snapshot files, object-store bytes
and metadata.  This module provides read-mostly inspection plus two explicit,
opt-in maintenance operations:

``probe_hardlink``
    Actually create a hardlink in a temporary directory (inside the state
    directory when it exists) and clean up.  Returns ``supported``/``reason``
    instead of assuming filesystem behavior.

``state_usage``
    Report run/snapshot/object counts and bytes, actual linked/copied/fallback
    counts recorded in snapshot manifests, unique on-disk bytes (shared inodes
    counted once), the hardlink probe, a conservative estimate of additional
    disk for a first/next run, and retention state.  Read-only.

``verify_state``
    Verify every retained historical snapshot with :func:`roundweft.pack.verify_pack`,
    validate each run's ``audit.json`` with :func:`roundweft.schema.validate_dataset`,
    check every evidence reference and L3 assertion path against that run's
    snapshot manifest, and report missing/corrupt run or state artifacts.
    Snapshots whose ``snapshot/files`` were removed by the documented retention
    policy (recorded in ``retention.json``) are verified as metadata-only and
    are not corruption.  Read-only.

``collect_garbage``
    Compute objects referenced by *retained* snapshots only (pruned metadata
    manifests do not protect objects), list orphans, and with ``apply=True``
    unlink only orphan object files under ``<state>/objects``.  Dry-run is the
    default.  It aborts without deleting anything when retained history is
    missing, unreadable or fails verification.

``prune_snapshots``
    Apply the documented retention policy: always keep the last ``keep_last``
    runs, the latest run and the ``last_audit`` run.  For older runs only
    ``snapshot/files`` is removed; ``snapshot/pack.json``, ``audit.json``,
    ``evidence.json``, ``values.json``, ``report.html``, ``run.json``,
    ``draft.json`` and ``task/`` are kept.  Dry-run is the default; ``apply=True``
    records ``<state>/retention.json``.  ``freed_bytes`` is a logical estimate:
    hardlinked snapshot files release physical space only after
    :func:`collect_garbage` removes the unreferenced objects.

Safety properties
-----------------
* No function edits ``state.json``, run reports, audits, manifests or snapshot
  files.  The only deletions are (a) orphan object files under
  ``<state>/objects`` in ``collect_garbage(apply=True)`` and (b)
  ``<state>/runs/<run>/snapshot/files`` subtrees in ``prune_snapshots(apply=True)``.
  Both are resolved and checked to stay inside the expected directory.
* ``prune_snapshots`` deletes nothing unless the state file is readable and
  valid; a run whose pack manifest is missing or unreadable is skipped with a
  warning rather than deleted or silently recorded as pruned.
* Every public result is JSON-safe: dictionaries, lists, strings, integers,
  booleans and ``None`` only.
"""

from __future__ import annotations

from .boundaries import is_redirect

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Mapping
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from .pack import PackError, verify_pack
from .schema import validate_dataset

STORAGE_VERSION = "0.1"
USAGE_VERSION = "0.1"
VERIFY_VERSION = "0.1"
GC_VERSION = "0.1"
RETENTION_VERSION = "0.1"

DEFAULT_STATE_DIRNAME = ".roundweft"
DEFAULT_KEEP_LAST = 3
RUNS_DIRNAME = "runs"
OBJECTS_DIRNAME = "objects"
RETENTION_FILENAME = "retention.json"
STATE_FILENAME = "state.json"

#: Artifacts every managed run keeps for its conclusions and metadata.  The
#: retention policy removes only ``snapshot/files``; everything listed here
#: (and ``task/``, when present) is preserved.
RUN_ARTIFACTS = (
    "draft.json",
    "audit.json",
    "evidence.json",
    "values.json",
    "report.html",
    "run.json",
)
RUN_JSON_ARTIFACTS = (
    "draft.json",
    "audit.json",
    "evidence.json",
    "values.json",
    "run.json",
)
KEEP_METADATA = (
    "snapshot/pack.json",
    "draft.json",
    "audit.json",
    "evidence.json",
    "values.json",
    "report.html",
    "run.json",
    "task/",
)

_OBJECT_RE = re.compile(r"^([0-9a-f]{2})/([0-9a-f]{64})$")
_SHARD_RE = re.compile(r"^[0-9a-f]{2}$")


class StorageError(ValueError):
    """Raised for invalid arguments or an unusable project/state path."""


# ---------------------------------------------------------------------------
# Shared helpers


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _safe_relative(value: Any) -> bool:
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    member = PurePosixPath(value)
    return not member.is_absolute() and ".." not in member.parts


def _safe_component(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value not in {".", ".."}
        and "/" not in value
        and "\\" not in value
    )


def _parse_clock(now: Any) -> datetime | None:
    if now is None:
        return None
    try:
        if isinstance(now, datetime):
            moment = now
        elif isinstance(now, date):
            moment = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        elif isinstance(now, (int, float)) and not isinstance(now, bool):
            moment = datetime.fromtimestamp(float(now), tz=timezone.utc)
        elif isinstance(now, str):
            text = now.strip()
            if not text:
                raise ValueError("empty timestamp")
            if text.endswith(("Z", "z")):
                text = text[:-1] + "+00:00"
            moment = datetime.fromisoformat(text)
        else:
            raise TypeError("unsupported type")
    except (TypeError, ValueError, OverflowError, OSError) as error:
        raise StorageError(
            "now must be an ISO-8601 timestamp, a datetime, or an epoch number"
        ) from error
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _now_iso(now: Any) -> str:
    moment = _parse_clock(now)
    if moment is None:
        moment = datetime.now(timezone.utc)
    return _iso(moment)


def _is_inside_snapshot(path: Path) -> bool:
    for candidate in (path, *path.parents):
        try:
            if (candidate / "pack.json").is_file() and (candidate / "files").is_dir():
                return True
        except OSError:
            continue
        if candidate == candidate.parent:
            break
    return False


def _resolve_paths(project_root: Any, state_dir: Any) -> tuple[Path, Path]:
    try:
        root = Path(project_root).resolve()
    except (TypeError, OSError, ValueError) as error:
        raise StorageError(
            f"project root is not a usable path: {project_root!r}"
        ) from error
    if not root.is_dir():
        raise StorageError(f"project root is not a directory: {project_root}")
    if state_dir is None:
        state_path = (root / DEFAULT_STATE_DIRNAME).resolve()
    else:
        if isinstance(state_dir, (str, bytes)) and not str(state_dir).strip():
            raise StorageError("state_dir must not be empty")
        try:
            state_path = Path(state_dir).resolve()
        except (TypeError, OSError, ValueError) as error:
            raise StorageError(f"state_dir is not a usable path: {state_dir!r}") from error
    if state_path == root:
        raise StorageError(
            "state directory must not be the project root; use a dedicated "
            "directory such as <project>/.roundweft or an external path"
        )
    if state_path.exists() and not state_path.is_dir():
        raise StorageError(f"state directory exists and is not a directory: {state_path}")
    if _is_inside_snapshot(state_path):
        raise StorageError(
            "state directory must not be inside a snapshot; choose a fresh "
            "--state-dir outside any packed run"
        )
    try:
        relative = state_path.relative_to(root).as_posix()
    except ValueError:
        relative = None
    if relative is not None:
        if relative == "":
            raise StorageError("state directory must not be the project root")
        if relative == ".git" or relative.startswith(".git/"):
            raise StorageError("state directory must not be inside .git")
    return root, state_path


def _resolve_state_member(state_path: Path, relative: Any, what: str) -> Path:
    if not _safe_relative(relative):
        raise StorageError(f"state.json contains an unsafe {what} path: {relative!r}")
    candidate = (state_path / PurePosixPath(relative).as_posix()).resolve()
    try:
        candidate.relative_to(state_path.resolve())
    except ValueError as error:
        raise StorageError(
            f"state.json contains a {what} path outside the state directory: {relative!r}"
        ) from error
    return candidate


def _read_json_file(path: Path) -> tuple[Any, str | None]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        return None, f"could not read {path.name}: {getattr(error, 'strerror', None) or error}"
    try:
        return json.loads(text), None
    except (ValueError, json.JSONDecodeError) as error:
        return None, f"could not parse {path.name} as JSON: {error}"


def _write_json_atomic(path: Path, data: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}-", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            stream.flush()
            try:
                os.fsync(stream.fileno())
            except OSError:
                pass
        os.replace(temporary, path)
    except Exception:
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Manifest, state and retention readers


def _manifest_stats(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Parse a snapshot manifest's file list without reading file contents."""
    files: dict[str, str] = {}
    sizes: dict[str, int] = {}
    digests: set[str] = set()
    errors: list[str] = []
    entries = manifest.get("files")
    if not isinstance(entries, list):
        errors.append("snapshot manifest files must be a list")
        entries = []
    for index, entry in enumerate(entries):
        prefix = f"files[{index}]"
        if not isinstance(entry, Mapping):
            errors.append(f"{prefix} must be an object")
            continue
        relative = entry.get("path")
        digest = entry.get("sha256")
        size = entry.get("size")
        if not _safe_relative(relative):
            errors.append(f"{prefix}.path must be a safe forward-slash relative path")
            continue
        if relative in files:
            errors.append(f"{prefix}.path is duplicated")
            continue
        if not isinstance(digest, str) or not isinstance(size, int) or isinstance(size, bool) or size < 0:
            errors.append(f"{prefix} must contain sha256 and non-negative size")
            continue
        files[relative] = digest
        sizes[relative] = size
        digests.add(digest)
    total_bytes = sum(sizes.values())
    consistency_errors: list[str] = []
    if manifest.get("algorithm") != "sha256":
        consistency_errors.append("snapshot algorithm must be sha256")
    declared_count = manifest.get("file_count")
    if "file_count" in manifest:
        if not _is_int(declared_count) or declared_count < 0:
            consistency_errors.append("snapshot file_count must be a non-negative integer")
        elif declared_count != len(files):
            consistency_errors.append(
                f"snapshot file_count is {declared_count} but the manifest lists {len(files)} file(s)"
            )
    declared_bytes = manifest.get("total_bytes")
    if "total_bytes" in manifest:
        if not _is_int(declared_bytes) or declared_bytes < 0:
            consistency_errors.append("snapshot total_bytes must be a non-negative integer")
        elif declared_bytes != total_bytes:
            consistency_errors.append(
                f"snapshot total_bytes is {declared_bytes} but the listed files total {total_bytes}"
            )
    contents = manifest.get("contents_copied")
    if "contents_copied" in manifest and not isinstance(contents, bool):
        consistency_errors.append("snapshot contents_copied must be a boolean")
    dedup: dict[str, Any] | None = None
    if "dedup" in manifest:
        if isinstance(manifest.get("dedup"), Mapping):
            dedup = dict(manifest["dedup"])
        else:
            consistency_errors.append("snapshot dedup must be an object")
    ok = not errors
    return {
        "ok": ok,
        "valid": ok and not consistency_errors,
        "errors": errors,
        "consistency_errors": consistency_errors,
        "files": files,
        "sizes": sizes,
        "digests": digests,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "contents_copied": contents is True,
        "dedup": dedup,
        "declared_file_count": declared_count if "file_count" in manifest else None,
        "declared_total_bytes": declared_bytes if "total_bytes" in manifest else None,
    }


def _fingerprint_from_manifest(stats: Mapping[str, Any]) -> str:
    """Mirror :func:`roundweft.monitor.snapshot_fingerprint` exactly."""
    digest = hashlib.sha256()
    files = stats["files"]
    for relative in sorted(files):
        digest.update(f"{relative}\0{files[relative]}\n".encode("utf-8"))
    return digest.hexdigest()


def _state_shape_errors(
    state: Mapping[str, Any], state_path: Path
) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    runs = state.get("runs")
    run_ids: list[str] = []
    if not isinstance(runs, list):
        errors.append("state.json runs must be a list")
        runs = []
    elif not runs:
        errors.append("state.json runs must be a non-empty list")
    for index, entry in enumerate(runs):
        prefix = f"state.json runs[{index}]"
        if not isinstance(entry, Mapping):
            errors.append(f"{prefix} must be an object")
            continue
        run_id = entry.get("run_id")
        if not isinstance(run_id, str) or not run_id.strip():
            errors.append(f"{prefix}.run_id must be a non-empty string")
        elif run_id in run_ids:
            errors.append(f"{prefix}.run_id is duplicated: {run_id}")
        else:
            run_ids.append(run_id)
        for key in ("run_dir", "status", "generated_at"):
            value = entry.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{prefix}.{key} must be a non-empty string")
        run_dir = entry.get("run_dir")
        if isinstance(run_dir, str) and run_dir.strip():
            if not _safe_relative(run_dir):
                errors.append(
                    f"{prefix}.run_dir is unsafe: must be a safe relative path inside the state directory"
                )
            else:
                try:
                    _resolve_state_member(state_path, run_dir, "run")
                except StorageError as error:
                    errors.append(f"{prefix}.run_dir: {error}")
        if "snapshot" in entry and not isinstance(entry.get("snapshot"), Mapping):
            warnings.append(
                f"{prefix}.snapshot is not an object; its fingerprint cannot be cross-checked"
            )
    last_audit = state.get("last_audit")
    if run_ids:
        if not isinstance(last_audit, Mapping):
            errors.append("state.json last_audit must be an object")
        else:
            audit_run = last_audit.get("run_id")
            if not isinstance(audit_run, str) or not audit_run.strip():
                errors.append("state.json last_audit.run_id must be a non-empty string")
            elif audit_run not in run_ids:
                errors.append(
                    f"state.json last_audit.run_id {audit_run!r} is not a stored run"
                )
            audit_ref = last_audit.get("audit")
            if not isinstance(audit_ref, str) or not audit_ref.strip():
                errors.append("state.json last_audit.audit must be a non-empty string")
            elif not _safe_relative(audit_ref):
                errors.append(
                    "state.json last_audit.audit is unsafe: must be a safe relative path inside the state directory"
                )
            else:
                try:
                    _resolve_state_member(state_path, audit_ref, "last audit")
                except StorageError as error:
                    errors.append(f"state.json last_audit.audit: {error}")
            audit_snapshot = last_audit.get("snapshot")
            if not isinstance(audit_snapshot, Mapping) or not isinstance(
                audit_snapshot.get("fingerprint"), str
            ):
                errors.append(
                    "state.json last_audit.snapshot.fingerprint must be a string"
                )
    latest_run = state.get("latest_run")
    if latest_run is None:
        if run_ids:
            warnings.append("state.json latest_run is missing; using the last stored run")
    elif not isinstance(latest_run, str) or not latest_run.strip():
        errors.append("state.json latest_run must be a non-empty string or null")
    elif run_ids and latest_run not in run_ids:
        errors.append(f"state.json latest_run {latest_run!r} is not a stored run")
    return errors, warnings


def _load_state(state_path: Path) -> tuple[dict[str, Any] | None, list[str], list[str]]:
    state_file = state_path / STATE_FILENAME
    if not state_file.is_file():
        runs_root = state_path / RUNS_DIRNAME
        try:
            has_runs = runs_root.is_dir() and any(runs_root.iterdir())
        except OSError:
            has_runs = False
        if has_runs:
            return (
                None,
                [
                    "state directory contains runs but no state.json; refusing to guess "
                    "the prior timeline"
                ],
                [],
            )
        return None, [], ["state.json is missing; no monitored history"]
    try:
        text = state_file.read_text(encoding="utf-8")
    except OSError as error:
        return None, [f"could not read state.json: {getattr(error, 'strerror', None) or error}"], []
    try:
        data = json.loads(text)
    except (ValueError, json.JSONDecodeError) as error:
        return None, [f"state.json is not valid JSON: {error}"], []
    if not isinstance(data, dict):
        return None, ["state.json must be a JSON object"], []
    errors, warnings = _state_shape_errors(data, state_path)
    return data, errors, warnings


def _load_retention(state_path: Path) -> dict[str, Any]:
    retention_path = state_path / RETENTION_FILENAME
    result: dict[str, Any] = {
        "path": retention_path,
        "present": False,
        "valid": True,
        "record": None,
        "pruned_run_ids": [],
        "pruned_runs": [],
        "errors": [],
        "warnings": [],
    }
    if not retention_path.exists():
        return result
    result["present"] = True
    if not retention_path.is_file():
        result["valid"] = False
        result["errors"].append("retention.json exists but is not a regular file")
        return result
    data, error = _read_json_file(retention_path)
    if error:
        result["valid"] = False
        result["errors"].append(f"retention.json: {error}")
        return result
    if not isinstance(data, dict):
        result["valid"] = False
        result["errors"].append("retention.json must be a JSON object")
        return result
    errors: list[str] = []
    ids: list[str] = []
    entries: list[dict[str, Any]] = []
    raw_ids = data.get("pruned_run_ids")
    if raw_ids is not None:
        if not isinstance(raw_ids, list):
            errors.append("retention.json pruned_run_ids must be a list")
        else:
            for index, item in enumerate(raw_ids):
                if not isinstance(item, str) or not item.strip():
                    errors.append(
                        f"retention.json pruned_run_ids[{index}] must be a non-empty string"
                    )
                elif item not in ids:
                    ids.append(item)
    raw_entries = data.get("pruned_runs")
    if raw_entries is not None:
        if not isinstance(raw_entries, list):
            errors.append("retention.json pruned_runs must be a list")
        else:
            seen: set[str] = set()
            for index, item in enumerate(raw_entries):
                if not isinstance(item, Mapping):
                    errors.append(f"retention.json pruned_runs[{index}] must be an object")
                    continue
                run_id = item.get("run_id")
                if not isinstance(run_id, str) or not run_id.strip():
                    errors.append(
                        f"retention.json pruned_runs[{index}].run_id must be a non-empty string"
                    )
                    continue
                if run_id in seen:
                    errors.append(
                        f"retention.json pruned_runs has duplicate run_id: {run_id}"
                    )
                    continue
                seen.add(run_id)
                entries.append(dict(item))
                if run_id not in ids:
                    ids.append(run_id)
    policy = data.get("policy")
    if "policy" in data:
        if not isinstance(policy, Mapping):
            errors.append("retention.json policy must be an object")
        else:
            if "keep_last" in policy and (
                not _is_int(policy.get("keep_last")) or policy.get("keep_last") < 0
            ):
                errors.append(
                    "retention.json policy.keep_last must be a non-negative integer"
                )
    result["record"] = dict(data)
    result["pruned_run_ids"] = ids
    result["pruned_runs"] = entries
    result["errors"] = errors
    result["valid"] = not errors
    return result


def _retention_policy(record: Mapping[str, Any] | None) -> tuple[int, str]:
    if isinstance(record, Mapping):
        policy = record.get("policy")
        if isinstance(policy, Mapping):
            keep = policy.get("keep_last")
            if _is_int(keep) and keep >= 0:
                return keep, "recorded"
    return DEFAULT_KEEP_LAST, "default"


def _retention_total_freed(
    record: Mapping[str, Any] | None, entries: list[Mapping[str, Any]]
) -> int:
    entry_total = 0
    for entry in entries:
        value = entry.get("freed_bytes")
        if _is_int(value) and value >= 0:
            entry_total += value
    recorded = record.get("freed_bytes_total") if isinstance(record, Mapping) else None
    if _is_int(recorded) and recorded >= entry_total:
        return recorded
    return entry_total


# ---------------------------------------------------------------------------
# Run discovery and snapshot inspection


def _collect_runs(
    state_path: Path, state: Mapping[str, Any] | None
) -> tuple[list[dict[str, Any]], list[str]]:
    """List managed (state.json) runs and unmanaged numbered run directories."""
    runs: list[dict[str, Any]] = []
    warnings: list[str] = []
    runs_root = state_path / RUNS_DIRNAME
    runs_root_resolved = runs_root.resolve() if runs_root.exists() else runs_root
    managed_paths: set[Path] = set()
    seen: set[str] = set()
    raw_entries = (
        state.get("runs")
        if isinstance(state, Mapping) and isinstance(state.get("runs"), list)
        else []
    )
    for entry in raw_entries:
        if not isinstance(entry, Mapping):
            continue
        run_id = entry.get("run_id")
        if not isinstance(run_id, str) or not run_id.strip():
            continue
        if run_id in seen:
            continue
        seen.add(run_id)
        run_dir: Path | None = None
        run_dir_error: str | None = None
        relative = entry.get("run_dir")
        if isinstance(relative, str) and relative.strip() and _safe_relative(relative):
            try:
                run_dir = _resolve_state_member(state_path, relative, "run")
            except StorageError as error:
                run_dir_error = str(error)
        elif _safe_component(run_id):
            run_dir = state_path / RUNS_DIRNAME / run_id
        else:
            run_dir_error = f"state.json run {run_id!r} has no safe run_dir"
        if run_dir is not None:
            managed_paths.add(run_dir.resolve())
        runs.append(
            {
                "run_id": run_id,
                "managed": True,
                "run_dir": run_dir,
                "entry": entry,
                "run_dir_error": run_dir_error,
            }
        )
    if runs_root.is_dir() and not is_redirect(runs_root):
        try:
            children = sorted(runs_root.iterdir(), key=lambda item: item.name)
        except OSError as error:
            warnings.append(
                f"could not list run directories under runs/: "
                f"{getattr(error, 'strerror', None) or error}"
            )
            children = []
        for child in children:
            if not child.name.isdigit():
                continue
            if is_redirect(child):
                warnings.append(
                    f"ignoring symlinked run directory: runs/{child.name}"
                )
                continue
            if not child.is_dir():
                continue
            try:
                resolved = child.resolve()
            except OSError:
                continue
            if resolved.parent != runs_root_resolved:
                warnings.append(
                    f"ignoring run directory outside runs/: runs/{child.name}"
                )
                continue
            if resolved in managed_paths or child.name in seen:
                continue
            runs.append(
                {
                    "run_id": child.name,
                    "managed": False,
                    "run_dir": child,
                    "entry": None,
                    "run_dir_error": None,
                }
            )
    return runs, warnings


def _lookup_snapshot(
    run: Mapping[str, Any], pruned_ids: set[str]
) -> dict[str, Any]:
    """Classify a run's snapshot without hashing file contents."""
    run_id = run["run_id"]
    recorded = run_id in pruned_ids
    info: dict[str, Any] = {
        "run_id": run_id,
        "recorded_pruned": recorded,
        "run_dir": run.get("run_dir"),
        "snapshot_dir": None,
        "manifest": None,
        "stats": None,
        "manifest_error": None,
        "manifest_path": None,
        "files_present": False,
        "files_dir": None,
        "fingerprint": None,
        "status": "run_missing",
        "restored": False,
        "symlink_errors": [],
    }
    run_dir = run.get("run_dir")
    if run_dir is None:
        info["manifest_error"] = run.get("run_dir_error") or "run directory is unavailable"
        return info
    if not run_dir.is_dir():
        info["manifest_error"] = f"run directory is missing: runs/{run_id}"
        return info
    snapshot_dir = run_dir / "snapshot"
    info["snapshot_dir"] = snapshot_dir
    if is_redirect(snapshot_dir):
        info["symlink_errors"].append(
            f"run {run_id}: snapshot directory must not be a symlink"
        )
        info["manifest_error"] = "snapshot directory must not be a symlink"
        info["status"] = "pruned_metadata_missing" if recorded else "snapshot_missing"
        return info
    if not snapshot_dir.exists():
        info["status"] = "pruned_metadata_missing" if recorded else "snapshot_missing"
        info["manifest_error"] = (
            f"snapshot directory is missing: runs/{run_id}/snapshot"
        )
        return info
    if not snapshot_dir.is_dir():
        info["status"] = "pruned_metadata_missing" if recorded else "snapshot_missing"
        info["manifest_error"] = (
            f"snapshot path is not a directory: runs/{run_id}/snapshot"
        )
        return info
    files_dir = snapshot_dir / "files"
    info["files_dir"] = files_dir
    manifest_path = snapshot_dir / "pack.json"
    info["manifest_path"] = manifest_path
    if is_redirect(files_dir):
        info["symlink_errors"].append(
            f"run {run_id}: snapshot files directory must not be a symlink"
        )
        info["status"] = "unsafe"
        info["manifest_error"] = "snapshot files directory must not be a symlink"
        return info
    if files_dir.is_dir():
        try:
            info["files_present"] = any(files_dir.iterdir())
        except OSError as error:
            info["manifest_error"] = (
                f"could not list snapshot files: {getattr(error, 'strerror', None) or error}"
            )
            info["status"] = "unreadable"
            return info
    # Read and structurally validate the manifest (never file contents here).
    if not manifest_path.is_file():
        info["manifest_error"] = f"snapshot manifest is missing: runs/{run_id}/snapshot/pack.json"
        info["status"] = (
            "pruned_metadata_missing" if recorded and not info["files_present"] else "manifest_missing"
        )
        return info
    raw, error = _read_json_file(manifest_path)
    if error or not isinstance(raw, dict):
        info["manifest_error"] = (
            f"snapshot manifest is unreadable: runs/{run_id}/snapshot/pack.json"
            + (f" ({error})" if error else " (not a JSON object)")
        )
        info["status"] = (
            "pruned_unreadable" if recorded and not info["files_present"] else "manifest_unreadable"
        )
        return info
    info["manifest"] = raw
    stats = _manifest_stats(raw)
    info["stats"] = stats
    if not stats["valid"]:
        detail = "; ".join(stats["errors"] + stats["consistency_errors"])
        info["manifest_error"] = (
            f"snapshot manifest is invalid: runs/{run_id}/snapshot/pack.json ({detail})"
        )
        info["status"] = (
            "pruned_unreadable" if recorded and not info["files_present"] else "manifest_unreadable"
        )
        return info
    info["fingerprint"] = _fingerprint_from_manifest(stats)
    if recorded and not info["files_present"]:
        info["status"] = "pruned"
    elif info["files_present"] and stats["contents_copied"]:
        info["status"] = "retained"
        info["restored"] = recorded
    elif not stats["contents_copied"]:
        info["status"] = "manifest_only"
    else:
        info["status"] = "files_missing"
    return info


def _protected_runs(
    state: Mapping[str, Any] | None, keep_last: int
) -> tuple[list[str], dict[str, list[str]]]:
    """Return protected run ids (state order) and the reasons for each."""
    ordered: list[str] = []
    if isinstance(state, Mapping) and isinstance(state.get("runs"), list):
        for entry in state.get("runs", []):
            if not isinstance(entry, Mapping):
                continue
            run_id = entry.get("run_id")
            if isinstance(run_id, str) and run_id.strip() and run_id not in ordered:
                ordered.append(run_id)
    reasons: dict[str, list[str]] = {}

    def add(run_id: Any, reason: str) -> None:
        if not isinstance(run_id, str) or run_id not in ordered:
            return
        bucket = reasons.setdefault(run_id, [])
        if reason not in bucket:
            bucket.append(reason)

    if keep_last > 0:
        for run_id in ordered[-keep_last:]:
            add(run_id, "last_n")
    latest = state.get("latest_run") if isinstance(state, Mapping) else None
    if isinstance(latest, str) and latest in ordered:
        add(latest, "latest_run")
        if ordered and ordered[-1] != latest:
            add(ordered[-1], "latest_run_entry")
    elif ordered:
        add(ordered[-1], "latest_run")
    if isinstance(state, Mapping):
        last_audit = state.get("last_audit")
        if isinstance(last_audit, Mapping):
            add(last_audit.get("run_id"), "last_audit")
    protected = [run_id for run_id in ordered if run_id in reasons]
    return protected, reasons


def _physical_bytes_estimate(files_dir: Path) -> dict[str, int]:
    """Estimate disk actually released by deleting snapshot/files.

    Files with ``st_nlink <= 1`` own their inode; only those free physical
    space when removed.  Hardlinked snapshot files leave the object in place.
    """
    seen: set[tuple[int, int]] = set()
    info = {"physical_bytes_estimate": 0, "single_link_files": 0, "hardlinked_files": 0}
    try:
        walk = os.walk(files_dir, followlinks=False)
        for current, dirs, filenames in walk:
            dirs[:] = sorted(n for n in dirs if not is_redirect(Path(current) / n))
            filenames.sort()
            current_path = Path(current)
            for name in filenames:
                path = current_path / name
                try:
                    if is_redirect(path):
                        continue
                    st = path.stat()
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                if st.st_nlink <= 1:
                    key = (st.st_dev, st.st_ino)
                    if key not in seen:
                        seen.add(key)
                        info["physical_bytes_estimate"] += st.st_size
                    info["single_link_files"] += 1
                else:
                    info["hardlinked_files"] += 1
    except OSError:
        pass
    return info


def _walk_state_disk(
    state_path: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Walk the state directory once; count each inode once."""
    inode_sizes: dict[tuple[int, int], int] = {}
    category_inodes: dict[str, set[tuple[int, int]]] = {
        "objects": set(),
        "snapshot_files": set(),
        "metadata": set(),
    }
    snapshot_run_inodes: dict[str, set[tuple[int, int]]] = {}
    snapshot_run_files: dict[str, int] = {}
    snapshot_files_seen = 0
    hardlinked_files = 0
    single_link_files = 0
    file_count = 0
    errors: list[str] = []
    try:
        walker = os.walk(state_path, followlinks=False)
        for current, dirs, filenames in walker:
            current_path = Path(current)
            dirs.sort()
            filenames.sort()
            for name in list(dirs):
                candidate = current_path / name
                if is_redirect(candidate):
                    dirs.remove(name)
            for name in filenames:
                path = current_path / name
                try:
                    if is_redirect(path):
                        continue
                    st = path.stat()
                except OSError as error:
                    errors.append(
                        f"could not stat {path.relative_to(state_path).as_posix()}: "
                        f"{getattr(error, 'strerror', None) or error}"
                    )
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                relative = path.relative_to(state_path).as_posix()
                file_count += 1
                key = (st.st_dev, st.st_ino)
                if key not in inode_sizes:
                    inode_sizes[key] = st.st_size
                if relative.startswith(f"{OBJECTS_DIRNAME}/"):
                    category_inodes["objects"].add(key)
                elif relative.startswith(f"{RUNS_DIRNAME}/"):
                    parts = relative.split("/")
                    if len(parts) >= 5 and parts[2] == "snapshot" and parts[3] == "files":
                        category_inodes["snapshot_files"].add(key)
                        run_id = parts[1]
                        snapshot_run_inodes.setdefault(run_id, set()).add(key)
                        snapshot_run_files[run_id] = snapshot_run_files.get(run_id, 0) + 1
                        snapshot_files_seen += 1
                        if st.st_nlink >= 2:
                            hardlinked_files += 1
                        else:
                            single_link_files += 1
                    else:
                        category_inodes["metadata"].add(key)
                else:
                    category_inodes["metadata"].add(key)
    except OSError as error:
        errors.append(
            f"could not walk state directory: {getattr(error, 'strerror', None) or error}"
        )
    category_bytes = {
        category: sum(inode_sizes[key] for key in keys)
        for category, keys in category_inodes.items()
    }
    shared = category_inodes["objects"] & category_inodes["snapshot_files"]
    disk = {
        "unique_bytes": sum(inode_sizes.values()),
        "unique_inodes": len(inode_sizes),
        "files_seen": file_count,
        "objects_bytes": category_bytes["objects"],
        "snapshot_files_bytes": category_bytes["snapshot_files"],
        "snapshot_files_exclusive_bytes": sum(
            inode_sizes[key] for key in category_inodes["snapshot_files"] - category_inodes["objects"]
        ),
        "shared_snapshot_object_bytes": sum(inode_sizes[key] for key in shared),
        "metadata_bytes": category_bytes["metadata"],
        "snapshot_files": snapshot_files_seen,
        "snapshot_files_hardlinked": hardlinked_files,
        "snapshot_files_single_link": single_link_files,
        "errors": errors,
    }
    run_actual = {
        "inodes": snapshot_run_inodes,
        "file_counts": snapshot_run_files,
        "inode_sizes": inode_sizes,
    }
    return disk, run_actual


def _scan_objects(objects_dir: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "exists": objects_dir.is_dir() and not is_redirect(objects_dir),
        "objects": [],
        "unexpected": [],
        "errors": [],
    }
    if not objects_dir.exists():
        return result
    if is_redirect(objects_dir) or not objects_dir.is_dir():
        result["errors"].append("object store path is not a real directory")
        return result
    try:
        walker = os.walk(objects_dir, followlinks=False)
        for current, dirs, filenames in walker:
            current_path = Path(current)
            dirs.sort()
            filenames.sort()
            for name in list(dirs):
                candidate = current_path / name
                relative = candidate.relative_to(objects_dir).as_posix()
                if is_redirect(candidate):
                    result["unexpected"].append(
                        {"path": relative, "kind": "symlink_directory", "bytes": 0}
                    )
                    dirs.remove(name)
                    continue
                if len(relative.split("/")) == 1 and not _SHARD_RE.fullmatch(name):
                    result["unexpected"].append(
                        {"path": relative, "kind": "unexpected_directory", "bytes": 0}
                    )
                    dirs.remove(name)
                elif len(relative.split("/")) > 1:
                    result["unexpected"].append(
                        {"path": relative, "kind": "unexpected_directory", "bytes": 0}
                    )
                    dirs.remove(name)
            for name in filenames:
                path = current_path / name
                relative = path.relative_to(objects_dir).as_posix()
                try:
                    if is_redirect(path):
                        result["unexpected"].append(
                            {"path": relative, "kind": "symlink", "bytes": 0}
                        )
                        continue
                    st = path.stat()
                except OSError:
                    result["unexpected"].append(
                        {"path": relative, "kind": "unreadable", "bytes": 0}
                    )
                    continue
                if not stat.S_ISREG(st.st_mode):
                    result["unexpected"].append(
                        {"path": relative, "kind": "non_regular", "bytes": 0}
                    )
                    continue
                match = _OBJECT_RE.fullmatch(relative)
                if match and match.group(2)[:2] == match.group(1):
                    result["objects"].append(
                        {
                            "digest": match.group(2),
                            "path": relative,
                            "bytes": st.st_size,
                        }
                    )
                else:
                    result["unexpected"].append(
                        {
                            "path": relative,
                            "kind": "unexpected_file",
                            "bytes": st.st_size,
                        }
                    )
    except OSError as error:
        result["errors"].append(
            f"could not scan object store: {getattr(error, 'strerror', None) or error}"
        )
    result["objects"].sort(key=lambda item: item["path"])
    result["unexpected"].sort(key=lambda item: item["path"])
    return result


# ---------------------------------------------------------------------------
# Hardlink capability probe


def probe_hardlink(state_dir: Any = None) -> dict[str, Any]:
    """Test whether ``os.link`` works, inside the state directory when possible.

    A temporary directory is created under ``state_dir`` when it exists and is
    a directory, otherwise under the system temp directory.  A source file is
    linked to a target, the link is checked, and both the files and the
    temporary directory are removed.  Returns a JSON-safe dict with
    ``supported``, ``reason``, ``scope``, ``tested_in``, ``state_dir_tested``,
    ``cleanup_ok``, ``cleanup_error`` and ``method``.
    """
    scope = "system_temp"
    base: Path | None = None
    if state_dir is None:
        try:
            base = Path(tempfile.gettempdir())
        except (OSError, ValueError):
            base = None
    else:
        try:
            candidate = Path(state_dir)
        except (TypeError, ValueError, OSError):
            candidate = None
        if candidate is not None and candidate.exists():
            if candidate.is_dir():
                base = candidate
                scope = "state"
            else:
                return {
                    "supported": False,
                    "reason": f"state directory is not a directory: {candidate}",
                    "scope": "invalid_state_dir",
                    "tested_in": str(candidate),
                    "state_dir_tested": False,
                    "cleanup_ok": True,
                    "cleanup_error": None,
                    "method": "os.link",
                }
        else:
            try:
                base = Path(tempfile.gettempdir())
            except (OSError, ValueError):
                base = None
    tested_in = str(base) if base is not None else ""
    result: dict[str, Any] = {
        "supported": False,
        "reason": None,
        "scope": scope,
        "tested_in": tested_in,
        "state_dir_tested": scope == "state",
        "cleanup_ok": True,
        "cleanup_error": None,
        "method": "os.link",
    }
    temporary: Path | None = None
    try:
        if base is None:
            raise OSError("no usable temporary directory")
        temporary = Path(
            tempfile.mkdtemp(prefix=".roundweft-hardlink-probe-", dir=str(base))
        )
        source = temporary / "source"
        target = temporary / "target"
        payload = b"roundweft hardlink probe\n"
        source.write_bytes(payload)
        os.link(source, target)
        source_stat = source.stat()
        target_stat = target.stat()
        if (source_stat.st_dev, source_stat.st_ino) != (
            target_stat.st_dev,
            target_stat.st_ino,
        ):
            result["reason"] = "os.link succeeded but the linked file has a different inode"
        elif target.read_bytes() != payload:
            result["reason"] = "os.link succeeded but the linked file content differs"
        else:
            result["supported"] = True
            result["reason"] = None
    except (OSError, NotImplementedError) as error:
        result["supported"] = False
        result["reason"] = (
            f"{type(error).__name__}: "
            f"{getattr(error, 'strerror', None) or str(error) or 'hardlink unavailable'}"
        )
    except Exception as error:  # pragma: no cover - defensive probe boundary
        result["supported"] = False
        result["reason"] = f"{type(error).__name__}: {error}"
    finally:
        if temporary is not None:
            try:
                shutil.rmtree(temporary)
                if temporary.exists():
                    result["cleanup_ok"] = False
                    result["cleanup_error"] = f"temporary probe directory still exists: {temporary.name}"
            except OSError as error:
                result["cleanup_ok"] = False
                result["cleanup_error"] = (
                    f"{type(error).__name__}: {getattr(error, 'strerror', None) or error}"
                )
    return result


# Common alias so CLI/integration code can use either name.
hardlink_probe = probe_hardlink


# ---------------------------------------------------------------------------
# State usage / cost reporting


def _usage_skeleton(root: Path, state_path: Path) -> dict[str, Any]:
    return {
        "usage_version": USAGE_VERSION,
        "ok": True,
        "project_root": str(root),
        "state_dir": str(state_path),
        "state_exists": False,
        "state_readable": False,
        "state_errors": [],
        "errors": [],
        "warnings": [],
        "runs": {
            "state_runs": 0,
            "run_dirs": 0,
            "managed": 0,
            "unmanaged": 0,
            "unmanaged_run_ids": [],
            "missing_run_dirs": [],
            "latest_run": None,
            "last_audit_run": None,
            "by_run": [],
        },
        "snapshots": {
            "total": 0,
            "retained": 0,
            "pruned": 0,
            "missing": 0,
            "unreadable": 0,
            "file_count": 0,
            "logical_bytes": 0,
            "actual_file_count": 0,
            "actual_bytes": 0,
            "pruned_logical_bytes": 0,
            "by_run": [],
        },
        "objects": {
            "exists": False,
            "store": str(state_path / OBJECTS_DIRNAME),
            "count": 0,
            "bytes": 0,
            "referenced_count": 0,
            "referenced_bytes": 0,
            "orphan_count": None,
            "orphan_bytes": None,
            "referenced_complete": False,
            "unexpected_count": 0,
            "unexpected_bytes": 0,
            "missing_referenced_count": 0,
            "missing_referenced": [],
        },
        "disk": {
            "unique_bytes": 0,
            "unique_inodes": 0,
            "files_seen": 0,
            "objects_bytes": 0,
            "snapshot_files_bytes": 0,
            "snapshot_files_exclusive_bytes": 0,
            "shared_snapshot_object_bytes": 0,
            "metadata_bytes": 0,
            "snapshot_files": 0,
            "snapshot_files_hardlinked": 0,
            "snapshot_files_single_link": 0,
            "errors": [],
        },
        "dedup": {
            "manifests": 0,
            "retained_manifests": 0,
            "pruned_manifests": 0,
            "snapshots_with_dedup": 0,
            "snapshots_without_dedup": 0,
            "objects_new_total": 0,
            "objects_reused_total": 0,
            "unique_objects_total": 0,
            "files_linked_total": 0,
            "files_copied_total": 0,
            "retained_files_linked_total": 0,
            "retained_files_copied_total": 0,
            "fallback": False,
            "fallback_run_count": 0,
            "fallback_run_ids": [],
            "fallback_reasons": [],
            "fallback_file_count": 0,
            "legacy_run_ids": [],
            "legacy_file_count": 0,
            "malformed_run_ids": [],
            "by_run": [],
        },
        "hardlink": {},
        "estimated_additional": {
            "derivable": False,
            "reason": None,
            "basis_run_id": None,
            "mode": None,
            "assumption": None,
            "metadata_excluded": True,
            "first_run": None,
            "next_run_same_content": None,
            "note": None,
        },
        "retention": {
            "present": False,
            "valid": True,
            "file": RETENTION_FILENAME,
            "policy_source": "default",
            "keep_last": DEFAULT_KEEP_LAST,
            "policy": None,
            "pruned_run_ids": [],
            "protected_run_ids": [],
            "protected_reasons": {},
            "retained_run_ids": [],
            "next_prune_run_ids": [],
            "next_prune_logical_bytes": 0,
            "updated_at": None,
        },
        "summary": {
            "runs": 0,
            "run_dirs": 0,
            "snapshots_retained": 0,
            "snapshots_pruned": 0,
            "snapshot_files": 0,
            "logical_snapshot_bytes": 0,
            "objects": 0,
            "object_bytes": 0,
            "referenced_objects": 0,
            "referenced_bytes": 0,
            "orphan_objects": None,
            "orphan_bytes": None,
            "unique_disk_bytes": 0,
            "dedup_files_linked": 0,
            "dedup_files_copied": 0,
            "dedup_fallback": False,
            "hardlink_supported": False,
            "estimated_next_run_bytes": None,
        },
    }


def _read_dedup_stats(manifest: Mapping[str, Any], stats: Mapping[str, Any]) -> dict[str, Any]:
    """Report actual linked/copied/fallback counts from a manifest's dedup block."""
    info: dict[str, Any] = {
        "enabled": False,
        "objects_new": 0,
        "objects_reused": 0,
        "unique_objects": 0,
        "files_linked": 0,
        "files_copied": 0,
        "fallback": False,
        "fallback_reason": None,
        "error": None,
    }
    dedup = stats.get("dedup")
    if dedup is None:
        # No object store was used for this snapshot: legacy/full copies.
        return info
    if dedup.get("enabled") is not True:
        if dedup.get("enabled") is False:
            return info
        info["error"] = "snapshot dedup.enabled is not a boolean"
        return info
    info["enabled"] = True
    for key in ("objects_new", "objects_reused", "unique_objects", "files_linked", "files_copied"):
        value = dedup.get(key)
        if not _is_int(value) or value < 0:
            info["error"] = f"snapshot dedup.{key} must be a non-negative integer"
            return info
        info[key] = value
    explicit_fallback = dedup.get("fallback")
    if explicit_fallback is not None and not isinstance(explicit_fallback, bool):
        info["error"] = "snapshot dedup.fallback must be a boolean"
        return info
    reason = dedup.get("fallback_reason")
    if reason is not None and not isinstance(reason, str):
        info["error"] = "snapshot dedup.fallback_reason must be a string or null"
        return info
    info["fallback_reason"] = reason
    info["fallback"] = bool(explicit_fallback) or info["files_copied"] > 0
    return info


def state_usage(project_root: Any, state_dir: Any = None) -> dict[str, Any]:
    """Report storage usage and cost for a project's Roundweft state.

    Read-only.  Counts and bytes are derived from ``state.json``, run
    directories, snapshot manifests and one inode-aware walk of the state
    directory.  Shared inodes (hardlinked snapshot files and objects) are
    counted once in ``disk.unique_bytes``.  ``objects.orphan_count`` is
    ``None`` when the retained set cannot be determined safely (for example an
    unreadable retained manifest); it is never guessed.
    """
    root, state_path = _resolve_paths(project_root, state_dir)
    result = _usage_skeleton(root, state_path)
    if not state_path.is_dir():
        result["warnings"].append(f"state directory does not exist: {state_path}")
        result["hardlink"] = probe_hardlink(state_path)
        result["summary"]["hardlink_supported"] = bool(result["hardlink"].get("supported"))
        return result
    result["state_exists"] = True
    state, state_errors, state_warnings = _load_state(state_path)
    retention = _load_retention(state_path)
    errors: list[str] = list(state_errors)
    warnings: list[str] = list(state_warnings) + list(retention["warnings"])
    errors.extend(retention["errors"])
    if state is not None and not state_errors:
        result["state_readable"] = True
    result["state_errors"] = list(state_errors)
    result["errors"] = errors
    pruned_ids = set(retention["pruned_run_ids"]) if retention["valid"] else set()
    runs, run_warnings = _collect_runs(state_path, state)
    warnings.extend(run_warnings)
    ordered_state_ids: list[str] = []
    managed_run_ids: list[str] = []
    state_run_status: dict[str, str] = {}
    for run in runs:
        if run["managed"]:
            managed_run_ids.append(run["run_id"])
            entry = run.get("entry") or {}
            status = entry.get("status")
            if isinstance(status, str):
                state_run_status[run["run_id"]] = status
            ordered_state_ids.append(run["run_id"])

    latest_run = state.get("latest_run") if isinstance(state, Mapping) else None
    if not isinstance(latest_run, str) or not latest_run:
        latest_run = ordered_state_ids[-1] if ordered_state_ids else None
    last_audit_run = None
    if isinstance(state, Mapping) and isinstance(state.get("last_audit"), Mapping):
        candidate = state["last_audit"].get("run_id")
        if isinstance(candidate, str) and candidate:
            last_audit_run = candidate

    # Classify snapshots and aggregate manifest statistics.
    snapshot_infos: list[tuple[dict[str, Any], dict[str, Any]]] = []
    referenced_digests: set[str] = set()
    retained_manifests = 0
    pruned_manifests = 0
    snapshots_total = retained = pruned = missing = unreadable = 0
    file_count = logical_bytes = pruned_logical_bytes = 0
    actual_file_count = 0
    by_run_snapshots: list[dict[str, Any]] = []
    for run in runs:
        info = _lookup_snapshot(run, pruned_ids)
        snapshot_infos.append((run, info))
        status = info["status"]
        stats = info["stats"]
        retained_flag = status == "retained"
        pruned_flag = status in {"pruned", "pruned_metadata_missing", "pruned_unreadable"}
        if retained_flag:
            snapshots_total += 1
            retained += 1
            if stats is not None and stats["valid"]:
                retained_manifests += 1
                file_count += stats["file_count"]
                logical_bytes += stats["total_bytes"]
                referenced_digests.update(stats["digests"])
            else:
                unreadable += 1
                errors.append(
                    f"run {run['run_id']}: retained snapshot manifest is unreadable"
                )
        elif pruned_flag:
            snapshots_total += 1
            pruned += 1
            if stats is not None and stats["valid"]:
                pruned_manifests += 1
                pruned_logical_bytes += stats["total_bytes"]
            if status in {"pruned_metadata_missing", "pruned_unreadable"}:
                warnings.append(
                    f"run {run['run_id']}: recorded as pruned but its snapshot metadata "
                    "is missing or unreadable"
                )
        elif run["managed"]:
            snapshots_total += 1
            if status in {
                "manifest_unreadable",
                "manifest_only",
                "unsafe",
                "unreadable",
                "pruned_metadata_missing",
                "pruned_unreadable",
            }:
                unreadable += 1
            else:
                missing += 1
            errors.append(
                f"run {run['run_id']}: snapshot is not retained and not documented as "
                f"pruned (status: {status})"
            )
        else:
            # An unmanaged run directory without a snapshot is not a snapshot.
            if status not in {"snapshot_missing", "run_missing"}:
                snapshots_total += 1
                missing += 1
                warnings.append(
                    f"run {run['run_id']}: unmanaged snapshot was found with status "
                    f"{status}"
                )
        if info["symlink_errors"]:
            warnings.extend(info["symlink_errors"])
        if info.get("restored"):
            warnings.append(
                f"run {run['run_id']}: recorded as pruned in retention.json but snapshot "
                "files are present; treating the snapshot as retained"
            )
        if info["manifest_error"] and status not in {
            "pruned",
            "pruned_metadata_missing",
            "pruned_unreadable",
        }:
            if run["managed"]:
                warnings.append(f"run {run['run_id']}: {info['manifest_error']}")
        by_run_snapshots.append(
            {
                "run_id": run["run_id"],
                "managed": run["managed"],
                "snapshot_status": status,
                "retained": retained_flag,
                "pruned": pruned_flag,
                "file_count": stats["file_count"] if stats is not None and stats["valid"] else 0,
                "logical_bytes": stats["total_bytes"] if stats is not None and stats["valid"] else 0,
            }
        )
    # A pruned run with unreadable metadata is counted as pruned above.  A
    # managed run whose snapshot is incomplete is counted as missing.
    result["snapshots"]["total"] = snapshots_total
    result["snapshots"]["retained"] = retained
    result["snapshots"]["pruned"] = pruned
    result["snapshots"]["missing"] = missing
    result["snapshots"]["unreadable"] = unreadable
    result["snapshots"]["file_count"] = file_count
    result["snapshots"]["logical_bytes"] = logical_bytes
    result["snapshots"]["pruned_logical_bytes"] = pruned_logical_bytes

    # Dedup/fallback counts, from manifests only (never assumed from policy).
    dedup = result["dedup"]
    dedup_by_run: list[dict[str, Any]] = []
    for run, info in snapshot_infos:
        stats = info["stats"]
        if stats is None or not stats["valid"]:
            continue
        d = _read_dedup_stats(info["manifest"], stats)
        dedup["manifests"] += 1
        is_retained = info["status"] == "retained"
        if is_retained:
            dedup["retained_manifests"] += 1
        elif info["status"] in {"pruned", "pruned_metadata_missing", "pruned_unreadable"}:
            dedup["pruned_manifests"] += 1
        if d["error"]:
            dedup["malformed_run_ids"].append(run["run_id"])
            warnings.append(f"run {run['run_id']}: {d['error']}")
        elif d["enabled"]:
            dedup["snapshots_with_dedup"] += 1
            dedup["objects_new_total"] += d["objects_new"]
            dedup["objects_reused_total"] += d["objects_reused"]
            dedup["unique_objects_total"] += d["unique_objects"]
            dedup["files_linked_total"] += d["files_linked"]
            dedup["files_copied_total"] += d["files_copied"]
            if is_retained:
                dedup["retained_files_linked_total"] += d["files_linked"]
                dedup["retained_files_copied_total"] += d["files_copied"]
            if d["fallback"]:
                dedup["fallback"] = True
                dedup["fallback_run_count"] += 1
                dedup["fallback_run_ids"].append(run["run_id"])
                dedup["fallback_file_count"] += d["files_copied"]
                if d["fallback_reason"] and d["fallback_reason"] not in dedup["fallback_reasons"]:
                    dedup["fallback_reasons"].append(d["fallback_reason"])
        else:
            dedup["snapshots_without_dedup"] += 1
            dedup["legacy_run_ids"].append(run["run_id"])
            dedup["legacy_file_count"] += stats["file_count"]
        dedup_by_run.append(
            {
                "run_id": run["run_id"],
                "managed": run["managed"],
                "retained": is_retained,
                "enabled": d["enabled"],
                "objects_new": d["objects_new"],
                "objects_reused": d["objects_reused"],
                "unique_objects": d["unique_objects"],
                "files_linked": d["files_linked"],
                "files_copied": d["files_copied"],
                "fallback": d["fallback"],
                "fallback_reason": d["fallback_reason"],
                "error": d["error"],
            }
        )
    dedup["by_run"] = dedup_by_run

    # Measured disk usage (inode-aware).
    disk, run_actual = _walk_state_disk(state_path)
    snapshot_run_inodes = run_actual["inodes"]
    inode_sizes = run_actual["inode_sizes"]
    result["disk"] = disk
    warnings.extend(disk["errors"])
    retained_ids = {
        run["run_id"]
        for run, info in snapshot_infos
        if info["status"] == "retained"
    }
    retained_inodes: set[tuple[int, int]] = set()
    for run_id in retained_ids:
        retained_inodes.update(snapshot_run_inodes.get(run_id, set()))
        actual_file_count += run_actual["file_counts"].get(run_id, 0)
    result["snapshots"]["actual_file_count"] = actual_file_count
    result["snapshots"]["actual_bytes"] = sum(
        inode_sizes.get(key, 0) for key in retained_inodes
    )
    result["snapshots"]["by_run"] = by_run_snapshots

    # Runs section.
    run_dirs = sum(1 for run in runs if run["run_dir"] is not None and run["run_dir"].is_dir())
    unmanaged_ids = [run["run_id"] for run in runs if not run["managed"]]
    missing_run_dirs = [
        run["run_id"]
        for run in runs
        if run["managed"] and (run["run_dir"] is None or not run["run_dir"].is_dir())
    ]
    result["runs"] = {
        "state_runs": len(managed_run_ids),
        "run_dirs": run_dirs,
        "managed": len(managed_run_ids),
        "unmanaged": len(unmanaged_ids),
        "unmanaged_run_ids": unmanaged_ids,
        "missing_run_dirs": missing_run_dirs,
        "latest_run": latest_run,
        "last_audit_run": last_audit_run,
        "by_run": [
            {
                "run_id": run["run_id"],
                "managed": run["managed"],
                "run_dir": (
                    run["run_dir"].relative_to(state_path).as_posix()
                    if run["run_dir"] is not None and run["run_dir"].is_dir()
                    else None
                ),
                "exists": run["run_dir"] is not None and run["run_dir"].is_dir(),
                "run_status": state_run_status.get(run["run_id"]),
                "snapshot_status": snapshot_infos[index][1]["status"],
            }
            for index, run in enumerate(runs)
        ],
    }
    for run_id in missing_run_dirs:
        errors.append(f"run {run_id}: run directory is missing")

    # Object store and reference analysis.
    objects_dir = state_path / OBJECTS_DIRNAME
    scan = _scan_objects(objects_dir)
    errors.extend(scan["errors"])
    valid_objects = scan["objects"]
    valid_digests = {item["digest"] for item in valid_objects}
    reference_problem = False
    for run, info in snapshot_infos:
        status = info["status"]
        stats_ok = info["stats"] is not None and info["stats"]["valid"]
        if run["managed"]:
            if status == "retained":
                if not stats_ok:
                    reference_problem = True
            elif status != "pruned":
                reference_problem = True
        else:
            if status in {"snapshot_missing", "run_missing"}:
                continue
            if status == "retained":
                if not stats_ok:
                    reference_problem = True
            elif status != "pruned":
                reference_problem = True
    referenced_complete = bool(
        state is not None
        and not state_errors
        and retention["valid"]
        and not reference_problem
        and not errors
        and not run_warnings
    )
    referenced_objects = [item for item in valid_objects if item["digest"] in referenced_digests]
    referenced_bytes = sum(item["bytes"] for item in referenced_objects)
    missing_referenced = sorted(referenced_digests - valid_digests)
    orphan_objects = [item for item in valid_objects if item["digest"] not in referenced_digests]
    objects_summary: dict[str, Any] = {
        "exists": scan["exists"],
        "store": str(objects_dir),
        "count": len(valid_objects),
        "bytes": sum(item["bytes"] for item in valid_objects),
        "referenced_count": len(referenced_objects),
        "referenced_bytes": referenced_bytes,
        "orphan_count": len(orphan_objects) if referenced_complete else None,
        "orphan_bytes": (
            sum(item["bytes"] for item in orphan_objects) if referenced_complete else None
        ),
        "referenced_complete": referenced_complete,
        "unexpected_count": len(scan["unexpected"]),
        "unexpected_bytes": sum(item["bytes"] for item in scan["unexpected"]),
        "missing_referenced_count": len(missing_referenced),
        "missing_referenced": missing_referenced,
    }
    result["objects"] = objects_summary
    if not referenced_complete and state is not None and not state_errors and retention["valid"]:
        warnings.append(
            "object reference analysis is incomplete; orphan counts are not reported"
        )
    if missing_referenced:
        warnings.append(
            f"{len(missing_referenced)} referenced object(s) are absent from the object store"
        )
    if scan["unexpected"]:
        warnings.append(
            f"{len(scan['unexpected'])} unexpected entry/entries in the object store were left untouched"
        )

    # Hardlink probe (after disk walk; cleans up its temporary directory).
    hardlink_info = probe_hardlink(state_path)
    result["hardlink"] = hardlink_info

    # Estimated additional disk for a first/next run, derived from the latest
    # retained manifest when one is available.
    latest_retained: tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None = None
    for run, info in snapshot_infos:
        if info["status"] != "retained" or info["stats"] is None or not info["stats"]["valid"]:
            continue
        if run["run_id"] == latest_run:
            latest_retained = (run, info, info["stats"])
    if latest_retained is None:
        for run, info in reversed(snapshot_infos):
            if info["status"] == "retained" and info["stats"] is not None and info["stats"]["valid"]:
                latest_retained = (run, info, info["stats"])
                break
    estimated = result["estimated_additional"]
    if latest_retained is None:
        estimated["reason"] = "no retained snapshot manifest is available"
    else:
        run, info, stats = latest_retained
        manifest = info["manifest"]
        dedup_info = _read_dedup_stats(manifest, stats)
        unique_sizes: dict[str, int] = {}
        for relative, digest in stats["files"].items():
            unique_sizes.setdefault(digest, stats["sizes"][relative])
        unique_content_bytes = sum(unique_sizes.values())
        logical = stats["total_bytes"]
        fallback_observed = bool(dedup_info["enabled"] and dedup_info["fallback"])
        dedup_enabled = bool(dedup_info["enabled"])
        link_expected = bool(
            dedup_enabled and hardlink_info.get("supported") and not fallback_observed
        )
        if not dedup_enabled:
            mode = "full-copy"
            first = {
                "object_store_bytes": 0,
                "snapshot_bytes": logical,
                "total_bytes": logical,
            }
            next_run = {
                "object_store_bytes": 0,
                "snapshot_bytes": logical,
                "total_bytes": logical,
            }
        else:
            if link_expected:
                mode = "hardlink-dedup"
            elif fallback_observed:
                mode = "copy-fallback"
            else:
                mode = "copy-no-hardlink"
            snapshot_next = 0 if link_expected else logical
            first = {
                "object_store_bytes": unique_content_bytes,
                "snapshot_bytes": snapshot_next,
                "total_bytes": unique_content_bytes + snapshot_next,
            }
            next_run = {
                "object_store_bytes": 0,
                "snapshot_bytes": snapshot_next,
                "total_bytes": snapshot_next,
            }
        estimated.update(
            {
                "derivable": True,
                "reason": None,
                "basis_run_id": run["run_id"],
                "mode": mode,
                "assumption": (
                    "the first/next snapshot contains the same file content as the "
                    f"latest retained snapshot (run {run['run_id']})"
                ),
                "metadata_excluded": True,
                "first_run": first,
                "next_run_same_content": next_run,
                "note": (
                    "Logical estimate excluding state metadata, audit/report files and "
                    "any new or changed project content; changed content adds each new "
                    "unique object once."
                ),
            }
        )

    # Retention view and next prune plan.
    keep_last, policy_source = _retention_policy(retention["record"])
    protected, reasons = _protected_runs(state, keep_last)
    protected_set = set(protected)
    retained_managed = [
        run["run_id"]
        for run, info in snapshot_infos
        if run["managed"]
        and info["status"] == "retained"
    ]
    next_candidates: list[str] = []
    next_candidate_bytes = 0
    for run, info in snapshot_infos:
        if not run["managed"] or run["run_id"] in protected_set:
            continue
        if info["recorded_pruned"] or info["status"] != "retained":
            continue
        if info["stats"] is None or not info["stats"]["valid"]:
            continue
        next_candidates.append(run["run_id"])
        next_candidate_bytes += info["stats"]["total_bytes"]
    record_policy = retention["record"].get("policy") if isinstance(retention["record"], Mapping) else None
    updated_at = retention["record"].get("updated_at") if isinstance(retention["record"], Mapping) else None
    result["retention"] = {
        "present": retention["present"],
        "valid": retention["valid"],
        "file": RETENTION_FILENAME,
        "policy_source": policy_source,
        "keep_last": keep_last,
        "policy": dict(record_policy) if isinstance(record_policy, Mapping) else None,
        "pruned_run_ids": list(retention["pruned_run_ids"]),
        "protected_run_ids": protected,
        "protected_reasons": {key: list(value) for key, value in reasons.items()},
        "retained_run_ids": retained_managed,
        "next_prune_run_ids": next_candidates,
        "next_prune_logical_bytes": next_candidate_bytes,
        "updated_at": updated_at if isinstance(updated_at, str) else None,
    }

    # Summary for compact CLI output.
    result["summary"] = {
        "runs": len(managed_run_ids),
        "run_dirs": run_dirs,
        "snapshots_retained": retained,
        "snapshots_pruned": pruned,
        "snapshots_missing": missing,
        "snapshots_unreadable": unreadable,
        "snapshot_files": file_count,
        "logical_snapshot_bytes": logical_bytes,
        "objects": objects_summary["count"],
        "object_bytes": objects_summary["bytes"],
        "referenced_objects": objects_summary["referenced_count"],
        "referenced_bytes": objects_summary["referenced_bytes"],
        "orphan_objects": objects_summary["orphan_count"],
        "orphan_bytes": objects_summary["orphan_bytes"],
        "unique_disk_bytes": disk["unique_bytes"],
        "dedup_files_linked": dedup["files_linked_total"],
        "dedup_files_copied": dedup["files_copied_total"],
        "dedup_fallback": dedup["fallback"],
        "hardlink_supported": bool(hardlink_info.get("supported")),
        "estimated_next_run_bytes": (
            estimated["next_run_same_content"]["total_bytes"]
            if estimated.get("derivable")
            else None
        ),
    }
    result["warnings"] = warnings
    result["errors"] = errors
    result["ok"] = not errors
    return result


# ---------------------------------------------------------------------------
# History integrity verification


def _audit_reference_paths(audit: Mapping[str, Any]) -> list[dict[str, str]]:
    """Collect evidence_ref, claim-change evidence and L3 assertion paths."""
    references: list[dict[str, str]] = []
    rounds = audit.get("rounds")
    if not isinstance(rounds, list):
        return references
    for round_item in rounds:
        if not isinstance(round_item, Mapping):
            continue
        round_id = round_item.get("id")
        round_id = round_id if isinstance(round_id, str) else ""
        refs = round_item.get("evidence_refs")
        if isinstance(refs, list):
            for ref in refs:
                if isinstance(ref, Mapping) and isinstance(ref.get("path"), str):
                    references.append(
                        {
                            "kind": "evidence_ref",
                            "path": ref["path"],
                            "round_id": round_id,
                        }
                    )
        changes = round_item.get("claim_changes")
        if isinstance(changes, list):
            for change in changes:
                if not isinstance(change, Mapping):
                    continue
                claim_id = change.get("claim_id")
                claim_id = claim_id if isinstance(claim_id, str) else ""
                change_refs = change.get("evidence_refs")
                if not isinstance(change_refs, list):
                    continue
                for ref in change_refs:
                    if isinstance(ref, Mapping) and isinstance(ref.get("path"), str):
                        references.append(
                            {
                                "kind": "claim_change_evidence_ref",
                                "path": ref["path"],
                                "round_id": round_id,
                                "claim_id": claim_id,
                            }
                        )
        checks = round_item.get("value_checks")
        if isinstance(checks, list):
            for check in checks:
                if not isinstance(check, Mapping):
                    continue
                check_id = check.get("id")
                check_id = check_id if isinstance(check_id, str) else ""
                assertions = check.get("assertions")
                if not isinstance(assertions, list):
                    continue
                for assertion in assertions:
                    if isinstance(assertion, Mapping) and isinstance(assertion.get("path"), str):
                        references.append(
                            {
                                "kind": "value_assertion",
                                "path": assertion["path"],
                                "round_id": round_id,
                                "check_id": check_id,
                            }
                        )
    return references


def verify_state(
    project_root: Any,
    state_dir: Any = None,
    now: Any = None,
) -> dict[str, Any]:
    """Verify historical snapshots, audits, evidence-path coverage and artifacts.

    Returns ``{"ok", "checked_at", "runs", "errors", "summary", ...}``.  A
    retained snapshot is verified with ``verify_pack(require_files=True)``; a
    snapshot recorded as pruned in ``retention.json`` (with its files removed)
    is validated metadata-only with ``verify_pack(require_files=False)`` and
    reported as ``status="pruned_metadata_only"`` rather than corruption.
    """
    root, state_path = _resolve_paths(project_root, state_dir)
    checked_at = _now_iso(now)
    result: dict[str, Any] = {
        "verify_version": VERIFY_VERSION,
        "ok": False,
        "checked_at": checked_at,
        "project_root": str(root),
        "state_dir": str(state_path),
        "state": {
            "present": False,
            "valid": False,
            "errors": [],
            "warnings": [],
            "runs": 0,
            "latest_run": None,
            "last_audit_run": None,
        },
        "retention": {
            "present": False,
            "valid": True,
            "pruned_run_ids": [],
            "errors": [],
        },
        "runs": [],
        "errors": [],
        "warnings": [],
        "summary": {
            "runs": 0,
            "managed_runs": 0,
            "unmanaged_runs": 0,
            "snapshots_retained": 0,
            "snapshots_pruned_metadata_only": 0,
            "snapshots_corrupt": 0,
            "audits_checked": 0,
            "audits_valid": 0,
            "audits_missing": 0,
            "audits_unreadable": 0,
            "audit_validation_errors": 0,
            "evidence_paths_checked": 0,
            "missing_evidence_paths": 0,
            "artifacts_missing": 0,
            "artifacts_invalid": 0,
            "errors": 0,
            "warnings": 0,
        },
    }
    errors: list[str] = []
    warnings: list[str] = []
    if not state_path.is_dir():
        errors.append(f"state directory does not exist: {state_path}")
        result["errors"] = errors
        result["summary"]["errors"] = len(errors)
        return result
    state, state_errors, state_warnings = _load_state(state_path)
    retention = _load_retention(state_path)
    errors.extend(state_errors)
    warnings.extend(state_warnings)
    errors.extend(retention["errors"])
    result["state"].update(
        {
            "present": (state_path / STATE_FILENAME).is_file(),
            "valid": state is not None and not state_errors,
            "errors": list(state_errors),
            "warnings": list(state_warnings),
            "runs": (
                len([entry for entry in state.get("runs", []) if isinstance(entry, Mapping)])
                if isinstance(state, Mapping) and isinstance(state.get("runs"), list)
                else 0
            ),
            "latest_run": state.get("latest_run") if isinstance(state, Mapping) else None,
            "last_audit_run": (
                state.get("last_audit", {}).get("run_id")
                if isinstance(state, Mapping) and isinstance(state.get("last_audit"), Mapping)
                else None
            ),
        }
    )
    result["retention"].update(
        {
            "present": retention["present"],
            "valid": retention["valid"],
            "pruned_run_ids": list(retention["pruned_run_ids"]),
            "errors": list(retention["errors"]),
        }
    )
    state_missing_history = (
        state is None and not state_errors and state_path.is_dir()
    )
    if state_missing_history:
        warnings.append("state.json is missing; no monitored history to verify")
    runs, run_warnings = _collect_runs(state_path, state)
    warnings.extend(run_warnings)
    pruned_ids = set(retention["pruned_run_ids"]) if retention["valid"] else set()
    last_audit_run = result["state"]["last_audit_run"]
    latest_run = state.get("latest_run") if isinstance(state, Mapping) else None
    if not isinstance(latest_run, str) or not latest_run:
        ordered = [
            run["run_id"]
            for run in runs
            if run["managed"]
        ]
        latest_run = ordered[-1] if ordered else None

    summary = result["summary"]
    for run in runs:
        run_id = run["run_id"]
        managed = run["managed"]
        run_errors: list[str] = []
        run_warnings: list[str] = []
        entry = run.get("entry") if isinstance(run.get("entry"), Mapping) else {}
        run_dir = run.get("run_dir")
        info = _lookup_snapshot(run, pruned_ids)
        run_warnings.extend(info["symlink_errors"])
        snapshot_out: dict[str, Any] = {
            "status": "missing",
            "verified": False,
            "metadata_only": False,
            "contents_copied": None,
            "file_count": 0,
            "total_bytes": 0,
            "fingerprint": None,
            "dedup": None,
            "hardlink_fallback": None,
            "errors": [],
            "note": None,
        }
        snapshot_out["file_count"] = (
            info["stats"]["file_count"]
            if info["stats"] is not None and info["stats"]["valid"]
            else 0
        )
        snapshot_out["total_bytes"] = (
            info["stats"]["total_bytes"]
            if info["stats"] is not None and info["stats"]["valid"]
            else 0
        )
        snapshot_out["fingerprint"] = info["fingerprint"]
        if info["stats"] is not None and info["stats"]["valid"]:
            snapshot_out["contents_copied"] = info["stats"]["contents_copied"]
            dedup_raw = info["stats"]["dedup"]
            if isinstance(dedup_raw, Mapping):
                dedup_report = _read_dedup_stats(info["manifest"], info["stats"])
                snapshot_out["dedup"] = {
                    "enabled": dedup_report["enabled"],
                    "objects_new": dedup_report["objects_new"],
                    "objects_reused": dedup_report["objects_reused"],
                    "unique_objects": dedup_report["unique_objects"],
                    "files_linked": dedup_report["files_linked"],
                    "files_copied": dedup_report["files_copied"],
                    "fallback": dedup_report["fallback"],
                    "fallback_reason": dedup_report["fallback_reason"],
                }
                snapshot_out["hardlink_fallback"] = dedup_report["fallback"]
        status = info["status"]
        if managed or status not in {"snapshot_missing", "run_missing"}:
            if status == "retained":
                if info["symlink_errors"]:
                    run_errors.extend(info["symlink_errors"])
                    snapshot_out["status"] = "corrupt"
                else:
                    try:
                        verified_manifest = verify_pack(info["snapshot_dir"], require_files=True)
                    except PackError as error:
                        run_errors.append(
                            f"run {run_id}: snapshot verification failed: {error}"
                        )
                        snapshot_out["status"] = "corrupt"
                    else:
                        snapshot_out["status"] = "retained"
                        snapshot_out["verified"] = True
                        if info["restored"]:
                            run_warnings.append(
                                f"run {run_id}: recorded as pruned in retention.json but "
                                "snapshot files are present; verified as retained"
                            )
                    if info["stats"] is not None and info["stats"]["consistency_errors"]:
                        for detail in info["stats"]["consistency_errors"]:
                            run_errors.append(f"run {run_id}: snapshot manifest: {detail}")
            elif status == "pruned":
                if info["symlink_errors"]:
                    run_errors.extend(info["symlink_errors"])
                    snapshot_out["status"] = "corrupt"
                else:
                    try:
                        verify_pack(info["snapshot_dir"], require_files=False)
                    except PackError as error:
                        run_errors.append(
                            f"run {run_id}: pruned snapshot metadata is invalid: {error}"
                        )
                        snapshot_out["status"] = "corrupt"
                    else:
                        snapshot_out["status"] = "pruned_metadata_only"
                        snapshot_out["metadata_only"] = True
                        snapshot_out["note"] = (
                            "snapshot files were removed by the retention policy; "
                            "pack.json and run metadata are retained"
                        )
                        if run_id in {last_audit_run, latest_run}:
                            run_warnings.append(
                                f"run {run_id}: snapshot files are pruned although this run "
                                "is the latest run or the last audit run"
                            )
            elif status in {"pruned_metadata_missing", "pruned_unreadable"}:
                run_errors.append(
                    f"run {run_id}: recorded as pruned in retention.json but "
                    f"{info['manifest_error'] or 'snapshot metadata is missing'}"
                )
                snapshot_out["status"] = "corrupt"
            elif status == "manifest_only":
                run_errors.append(
                    f"run {run_id}: snapshot is manifest-only and has no retained files"
                )
                snapshot_out["status"] = "corrupt"
            elif status == "unsafe":
                run_errors.append(
                    f"run {run_id}: {info['manifest_error'] or 'unsafe snapshot layout'}"
                )
                snapshot_out["status"] = "corrupt"
            else:
                run_errors.append(
                    f"run {run_id}: {info['manifest_error'] or 'snapshot is missing'}"
                )
                snapshot_out["status"] = "missing" if status in {
                    "snapshot_missing",
                    "run_missing",
                    "manifest_missing",
                    "files_missing",
                } else "corrupt"
        # Unmanaged runs with no snapshot at all are skipped (partial/failed run).
        snapshot_out["errors"] = list(run_errors)
        # --- run artifacts and audit -------------------------------------
        audit_out: dict[str, Any] = {
            "present": False,
            "valid": False,
            "errors": [],
            "references_checked": 0,
            "missing_references": [],
        }
        artifact_out: dict[str, Any] = {
            "present": [],
            "missing": [],
            "invalid": [],
            "note": None,
        }
        audit_obj: Mapping[str, Any] | None = None
        run_record: Mapping[str, Any] | None = None
        audit_unreadable = False
        if managed and run_dir is not None and run_dir.is_dir():
            for name in RUN_ARTIFACTS:
                path = run_dir / name
                if not path.is_file():
                    artifact_out["missing"].append(name)
                    summary["artifacts_missing"] += 1
                    run_errors.append(f"run {run_id}: run artifact is missing: {name}")
                    continue
                artifact_out["present"].append(name)
                if name in RUN_JSON_ARTIFACTS:
                    raw, error = _read_json_file(path)
                    if error:
                        artifact_out["invalid"].append(name)
                        summary["artifacts_invalid"] += 1
                        run_errors.append(f"run {run_id}: {error}")
                        if name == "audit.json":
                            audit_unreadable = True
                            audit_out["present"] = True
                            audit_out["errors"].append(
                                "audit.json is not readable JSON"
                            )
                    elif not isinstance(raw, dict):
                        artifact_out["invalid"].append(name)
                        summary["artifacts_invalid"] += 1
                        run_errors.append(f"run {run_id}: {name} must be a JSON object")
                        if name == "audit.json":
                            audit_unreadable = True
                            audit_out["present"] = True
                            audit_out["errors"].append(
                                "audit.json is not a JSON object"
                            )
                    elif name == "run.json":
                        run_record = raw
                    elif name == "audit.json":
                        audit_obj = raw
                elif name == "report.html":
                    try:
                        if path.stat().st_size == 0:
                            artifact_out["invalid"].append(name)
                            summary["artifacts_invalid"] += 1
                            run_errors.append(f"run {run_id}: report.html is empty")
                    except OSError as error:
                        artifact_out["invalid"].append(name)
                        summary["artifacts_invalid"] += 1
                        run_errors.append(
                            f"run {run_id}: could not inspect report.html: "
                            f"{getattr(error, 'strerror', None) or error}"
                        )
            audit_path = run_dir / "audit.json"
            if audit_obj is not None:
                audit_out["present"] = True
                summary["audits_checked"] += 1
                validation_errors = validate_dataset(audit_obj)
                if validation_errors:
                    audit_out["errors"] = list(validation_errors)
                    summary["audit_validation_errors"] += len(validation_errors)
                    for detail in validation_errors:
                        run_errors.append(f"run {run_id}: audit.json is invalid: {detail}")
                else:
                    audit_out["valid"] = True
                    summary["audits_valid"] += 1
                # Evidence path coverage against this run's snapshot manifest.
                manifest_files: set[str] | None = None
                if (
                    info["stats"] is not None
                    and info["stats"]["valid"]
                ):
                    manifest_files = set(info["stats"]["files"])
                references = _audit_reference_paths(audit_obj)
                if references and manifest_files is None:
                    run_errors.append(
                        f"run {run_id}: cannot check {len(references)} audit evidence path(s) "
                        "because the snapshot manifest is unavailable"
                    )
                elif manifest_files is not None:
                    missing_paths: list[str] = []
                    for reference in references:
                        audit_out["references_checked"] += 1
                        summary["evidence_paths_checked"] += 1
                        path = reference["path"]
                        if path in manifest_files:
                            continue
                        if path not in missing_paths:
                            missing_paths.append(path)
                        where = f"round {reference.get('round_id') or '?'}"
                        if reference["kind"] == "claim_change_evidence_ref":
                            where += f" claim {reference.get('claim_id') or '?'}"
                        elif reference["kind"] == "value_assertion":
                            where += f" check {reference.get('check_id') or '?'}"
                        run_errors.append(
                            f"run {run_id}: audit {reference['kind']} in {where} cites a path "
                            f"not in the snapshot manifest: {path}"
                        )
                    audit_out["missing_references"] = missing_paths
                summary["missing_evidence_paths"] += len(audit_out["missing_references"])
            elif audit_path.is_file():
                audit_out["present"] = True
                if audit_unreadable:
                    summary["audits_unreadable"] += 1
                else:
                    summary["audits_checked"] += 1
                    run_errors.append(f"run {run_id}: audit.json could not be parsed")
            else:
                summary["audits_missing"] += 1
                audit_out["errors"].append("audit.json is missing")
            # Cross-check fingerprints recorded in state.json / run.json.
            manifest_fp = info["fingerprint"]
            if manifest_fp is not None:
                entry_snapshot = entry.get("snapshot") if isinstance(entry, Mapping) else None
                if isinstance(entry_snapshot, Mapping):
                    recorded_fp = entry_snapshot.get("fingerprint")
                    if isinstance(recorded_fp, str) and recorded_fp != manifest_fp:
                        run_errors.append(
                            f"run {run_id}: state.json snapshot fingerprint does not match "
                            "the snapshot manifest"
                        )
                if run_record is not None:
                    if isinstance(run_record.get("run_id"), str) and run_record["run_id"] != run_id:
                        run_errors.append(
                            f"run {run_id}: run.json run_id {run_record['run_id']!r} does not match"
                        )
                    record_snapshot = run_record.get("snapshot")
                    if isinstance(record_snapshot, Mapping):
                        recorded_fp = record_snapshot.get("fingerprint")
                        if isinstance(recorded_fp, str) and recorded_fp != manifest_fp:
                            run_errors.append(
                                f"run {run_id}: run.json snapshot fingerprint does not match "
                                "the snapshot manifest"
                            )
                if run_id == last_audit_run and isinstance(state, Mapping):
                    last_audit = state.get("last_audit")
                    if isinstance(last_audit, Mapping) and isinstance(
                        last_audit.get("snapshot"), Mapping
                    ):
                        recorded_fp = last_audit["snapshot"].get("fingerprint")
                        if isinstance(recorded_fp, str) and recorded_fp != manifest_fp:
                            run_errors.append(
                                f"run {run_id}: state.json last_audit.snapshot fingerprint "
                                "does not match the snapshot manifest"
                            )
        elif not managed:
            audit_out["note"] = "unmanaged run directory; audit artifacts are not required"
            artifact_out["note"] = "unmanaged run directory; step artifacts are not required"
        elif run_dir is not None and not run_dir.is_dir():
            # Managed run whose directory is missing: already reported.
            pass

        if managed:
            if run_errors:
                run_status = "error"
            elif snapshot_out["status"] == "pruned_metadata_only":
                run_status = "pruned_metadata_only"
            else:
                run_status = "verified"
        else:
            run_status = "error" if run_errors else "unmanaged"
        run_result = {
            "run_id": run_id,
            "managed": managed,
            "run_dir": (
                run_dir.relative_to(state_path).as_posix()
                if run_dir is not None
                else None
            ),
            "status": run_status,
            "ok": not run_errors,
            "state_status": entry.get("status") if isinstance(entry, Mapping) else None,
            "snapshot": snapshot_out,
            "audit": audit_out,
            "artifacts": artifact_out,
            "errors": run_errors,
            "warnings": run_warnings,
        }
        result["runs"].append(run_result)
        errors.extend(run_errors)
        warnings.extend(run_warnings)
        summary["runs"] += 1
        if managed:
            summary["managed_runs"] += 1
        else:
            summary["unmanaged_runs"] += 1
        if snapshot_out["status"] == "retained" and snapshot_out["verified"]:
            summary["snapshots_retained"] += 1
        elif snapshot_out["status"] == "pruned_metadata_only":
            summary["snapshots_pruned_metadata_only"] += 1
        elif snapshot_out["status"] in {"corrupt", "missing"} and (managed or info["status"] not in {"snapshot_missing", "run_missing"}):
            summary["snapshots_corrupt"] += 1

    # --- state-level artifact checks ---------------------------------------
    if isinstance(state, Mapping) and not state_errors and summary["managed_runs"]:
        last_audit = state.get("last_audit")
        if isinstance(last_audit, Mapping):
            audit_ref = last_audit.get("audit")
            if _safe_relative(audit_ref):
                try:
                    audit_member = _resolve_state_member(state_path, audit_ref, "last audit")
                except StorageError:
                    audit_member = None
                if audit_member is not None and not audit_member.is_file():
                    errors.append(
                        f"state.json last_audit.audit references a missing file: {audit_ref}"
                    )
                audit_run_id = last_audit.get("run_id")
                audit_run_entry = next(
                    (
                        run
                        for run in runs
                        if run["managed"] and run["run_id"] == audit_run_id
                    ),
                    None,
                )
                if (
                    audit_member is not None
                    and audit_run_entry is not None
                    and audit_run_entry.get("run_dir") is not None
                ):
                    expected = audit_run_entry["run_dir"] / "audit.json"
                    try:
                        if audit_member.resolve() != expected.resolve():
                            errors.append(
                                "state.json last_audit.audit does not point to the last "
                                "audit run's audit.json"
                            )
                    except OSError:
                        pass
        latest_report_rel = state.get("latest_report")
        if not isinstance(latest_report_rel, str) or not latest_report_rel.strip():
            latest_report_rel = "report.html"
        if _safe_relative(latest_report_rel):
            try:
                report_member = _resolve_state_member(state_path, latest_report_rel, "latest report")
            except StorageError as error:
                errors.append(str(error))
                report_member = None
            if report_member is not None:
                if not report_member.is_file():
                    errors.append(
                        f"state report is missing: {latest_report_rel}"
                    )
                else:
                    try:
                        if report_member.stat().st_size == 0:
                            errors.append(f"state report is empty: {latest_report_rel}")
                        latest_entry = next(
                            (
                                run
                                for run in runs
                                if run["managed"] and run["run_id"] == latest_run
                            ),
                            None,
                        )
                        if latest_entry is not None and latest_entry.get("run_dir") is not None:
                            latest_report = latest_entry["run_dir"] / "report.html"
                            if latest_report.is_file() and report_member.read_bytes() != latest_report.read_bytes():
                                errors.append(
                                    f"state report {latest_report_rel} does not match the "
                                    f"latest run report for run {latest_run}"
                                )
                    except OSError as error:
                        errors.append(
                            f"could not compare state report with the latest run report: "
                            f"{getattr(error, 'strerror', None) or error}"
                        )

    result["errors"] = errors
    result["warnings"] = warnings
    summary["errors"] = len(errors)
    summary["warnings"] = len(warnings)
    result["ok"] = not errors
    return result


# ---------------------------------------------------------------------------
# Orphan-object garbage collection


def _gc_abort(
    result: dict[str, Any], errors: list[str], warnings: list[str] | None = None
) -> dict[str, Any]:
    result["ok"] = False
    result["aborted"] = True
    result["applied"] = False
    result["errors"] = errors
    if warnings:
        result["warnings"] = warnings
    result["summary"]["errors"] = len(errors)
    return result


def collect_garbage(
    project_root: Any,
    state_dir: Any = None,
    apply: bool = False,
) -> dict[str, Any]:
    """Remove (or plan removal of) objects not referenced by retained snapshots.

    Dry-run by default.  ``apply=True`` unlinks only regular orphan object
    files whose paths are inside ``<state>/objects``; snapshot files are never
    touched.  Pruned metadata manifests (recorded in ``retention.json`` with
    their files removed) do not protect objects.  The call aborts before any
    deletion when the state file or retention record is invalid, when a
    retained snapshot is missing/unreadable, or when a retained snapshot fails
    ``verify_pack``.
    """
    if not isinstance(apply, bool):
        raise StorageError("apply must be a boolean")
    root, state_path = _resolve_paths(project_root, state_dir)
    result: dict[str, Any] = {
        "gc_version": GC_VERSION,
        "ok": False,
        "applied": False,
        "dry_run": not apply,
        "aborted": False,
        "project_root": str(root),
        "state_dir": str(state_path),
        "errors": [],
        "warnings": [],
        "objects": {
            "store": str(state_path / OBJECTS_DIRNAME),
            "scanned": False,
            "scanned_count": 0,
            "scanned_bytes": 0,
            "referenced_count": 0,
            "referenced_bytes": 0,
            "orphan_count": None,
            "orphan_bytes": None,
            "unexpected_count": 0,
            "unexpected_bytes": 0,
            "missing_referenced_count": 0,
            "missing_referenced": [],
        },
        "snapshots": {
            "retained_run_ids": [],
            "managed_retained_run_ids": [],
            "unmanaged_retained_run_ids": [],
            "pruned_run_ids": [],
            "unmanaged_run_ids": [],
            "referenced_digest_count": 0,
        },
        "orphans": [],
        "unexpected": [],
        "deleted": [],
        "deleted_count": 0,
        "freed_bytes": 0,
        "reclaimable_bytes": None,
        "remaining_orphan_count": None,
        "removed_empty_shard_dirs": [],
        "note": (
            "Only orphan object files under <state>/objects are deleted; snapshot "
            "files, manifests and run metadata are never modified."
        ),
        "summary": {
            "referenced_objects": 0,
            "orphan_objects": None,
            "orphan_bytes": None,
            "deleted_objects": 0,
            "freed_bytes": 0,
            "retained_snapshots": 0,
            "errors": 0,
        },
    }
    if not state_path.is_dir():
        return _gc_abort(result, [f"state directory does not exist: {state_path}"])
    state, state_errors, state_warnings = _load_state(state_path)
    retention = _load_retention(state_path)
    warnings: list[str] = list(state_warnings) + list(retention["warnings"])
    errors: list[str] = list(state_errors) + list(retention["errors"])
    if state is None and not state_errors:
        errors.append("state.json is missing; cannot determine retained snapshots safely")
    if errors:
        return _gc_abort(result, errors, warnings)
    runs, run_warnings = _collect_runs(state_path, state)
    warnings.extend(run_warnings)
    pruned_ids = set(retention["pruned_run_ids"])
    referenced_digests: set[str] = set()
    retained_managed: list[str] = []
    retained_unmanaged: list[str] = []
    pruned_run_ids: list[str] = []
    unmanaged_ids = [run["run_id"] for run in runs if not run["managed"]]
    abort_errors: list[str] = []
    for run in runs:
        run_id = run["run_id"]
        info = _lookup_snapshot(run, pruned_ids)
        status = info["status"]
        managed = run["managed"]
        if info["symlink_errors"]:
            if status in {"pruned", "pruned_metadata_missing", "pruned_unreadable"} or (
                not managed and status in {"snapshot_missing", "run_missing"}
            ):
                warnings.extend(info["symlink_errors"])
            else:
                abort_errors.extend(info["symlink_errors"])
        if status == "retained":
            if info["symlink_errors"]:
                continue
            try:
                manifest = verify_pack(info["snapshot_dir"], require_files=True)
            except PackError as error:
                abort_errors.append(
                    f"retained snapshot for run {run_id} failed verification: {error}"
                )
                continue
            stats = _manifest_stats(manifest if isinstance(manifest, Mapping) else {})
            if not stats["valid"]:
                detail = "; ".join(stats["errors"] + stats["consistency_errors"])
                abort_errors.append(
                    f"retained snapshot manifest for run {run_id} is invalid: {detail}"
                )
                continue
            referenced_digests.update(stats["digests"])
            if managed:
                retained_managed.append(run_id)
            else:
                retained_unmanaged.append(run_id)
        elif status in {"pruned", "pruned_metadata_missing", "pruned_unreadable"}:
            pruned_run_ids.append(run_id)
            if status in {"pruned_metadata_missing", "pruned_unreadable"}:
                warnings.append(
                    f"run {run_id}: recorded as pruned; snapshot metadata is missing or "
                    "unreadable and protects no objects"
                )
        elif not managed and status in {"snapshot_missing", "run_missing"}:
            warnings.append(
                f"run {run_id}: unmanaged run directory has no snapshot; skipped"
            )
        elif managed and status == "run_missing" and run_id in pruned_ids:
            pruned_run_ids.append(run_id)
        else:
            detail = info["manifest_error"] or f"snapshot status is {status}"
            abort_errors.append(
                f"retained snapshot for run {run_id} is missing or unreadable: {detail}"
            )
    if abort_errors:
        return _gc_abort(result, abort_errors, warnings)
    result["snapshots"] = {
        "retained_run_ids": sorted(retained_managed + retained_unmanaged),
        "managed_retained_run_ids": retained_managed,
        "unmanaged_retained_run_ids": retained_unmanaged,
        "pruned_run_ids": pruned_run_ids,
        "unmanaged_run_ids": unmanaged_ids,
        "referenced_digest_count": len(referenced_digests),
    }
    result["summary"]["retained_snapshots"] = len(retained_managed) + len(retained_unmanaged)
    # Scan the object store only after all retained history has verified.
    objects_dir = state_path / OBJECTS_DIRNAME
    scan = _scan_objects(objects_dir)
    abort_errors.extend(scan["errors"])
    if abort_errors:
        return _gc_abort(result, abort_errors, warnings)
    valid_objects = scan["objects"]
    valid_digests = {item["digest"] for item in valid_objects}
    referenced_objects = [item for item in valid_objects if item["digest"] in referenced_digests]
    orphans = [item for item in valid_objects if item["digest"] not in referenced_digests]
    missing_referenced = sorted(referenced_digests - valid_digests)
    result["objects"] = {
        "store": str(objects_dir),
        "scanned": True,
        "scanned_count": len(valid_objects),
        "scanned_bytes": sum(item["bytes"] for item in valid_objects),
        "referenced_count": len(referenced_objects),
        "referenced_bytes": sum(item["bytes"] for item in referenced_objects),
        "orphan_count": len(orphans),
        "orphan_bytes": sum(item["bytes"] for item in orphans),
        "unexpected_count": len(scan["unexpected"]),
        "unexpected_bytes": sum(item["bytes"] for item in scan["unexpected"]),
        "missing_referenced_count": len(missing_referenced),
        "missing_referenced": missing_referenced,
    }
    result["orphans"] = [
        {"path": item["path"], "digest": item["digest"], "bytes": item["bytes"]}
        for item in orphans
    ]
    result["unexpected"] = [dict(item) for item in scan["unexpected"]]
    result["reclaimable_bytes"] = result["objects"]["orphan_bytes"]
    result["summary"]["referenced_objects"] = len(referenced_objects)
    result["summary"]["orphan_objects"] = len(orphans)
    result["summary"]["orphan_bytes"] = result["objects"]["orphan_bytes"]
    if missing_referenced:
        warnings.append(
            f"{len(missing_referenced)} referenced object(s) are absent from the object store; "
            "retained snapshot files still verified"
        )
    if scan["unexpected"]:
        warnings.append(
            f"{len(scan['unexpected'])} unexpected entry/entries in the object store were left untouched"
        )
    if not apply:
        result["remaining_orphan_count"] = len(orphans)
        result["ok"] = True
        result["warnings"] = warnings
        result["summary"]["errors"] = 0
        return result
    # Apply: delete only validated orphan object files under <store>.
    objects_root = objects_dir.resolve()
    deleted: list[dict[str, Any]] = []
    deleted_bytes = 0
    for item in orphans:
        candidate = objects_dir / PurePosixPath(item["path"])
        try:
            resolved = candidate.resolve()
            resolved.relative_to(objects_root)
            if (
                is_redirect(candidate)
                or not candidate.is_file()
                or resolved.parent != (objects_root / PurePosixPath(item["path"]).parent).resolve()
            ):
                warnings.append(
                    f"skipped orphan object with an unexpected layout: {item['path']}"
                )
                continue
            os.unlink(candidate)
        except (OSError, ValueError) as error:
            errors.append(
                f"could not delete orphan object {item['path']}: "
                f"{getattr(error, 'strerror', None) or error}"
            )
            continue
        deleted.append(dict(item))
        deleted_bytes += item["bytes"]
    removed_shards: list[str] = []
    for shard in sorted({item["path"].split("/", 1)[0] for item in deleted}):
        shard_dir = objects_dir / shard
        try:
            if (
                shard_dir.is_dir()
                and not is_redirect(shard_dir)
                and shard_dir.resolve().parent == objects_root
                and not any(shard_dir.iterdir())
            ):
                shard_dir.rmdir()
                removed_shards.append(shard)
        except OSError:
            pass
    result["deleted"] = deleted
    result["deleted_count"] = len(deleted)
    result["freed_bytes"] = deleted_bytes
    result["remaining_orphan_count"] = len(orphans) - len(deleted)
    result["removed_empty_shard_dirs"] = removed_shards
    result["applied"] = True
    result["ok"] = not errors
    result["errors"] = errors
    result["warnings"] = warnings
    result["summary"]["deleted_objects"] = len(deleted)
    result["summary"]["freed_bytes"] = deleted_bytes
    result["summary"]["errors"] = len(errors)
    return result


# ---------------------------------------------------------------------------
# Snapshot retention pruning


def _snapshot_files_for_delete(
    state_path: Path, run: Mapping[str, Any], run_id: str
) -> Path | None:
    """Return the snapshot/files directory only when it is safe to delete."""
    run_dir = run.get("run_dir")
    if run_dir is None:
        return None
    try:
        runs_root = (state_path / RUNS_DIRNAME).resolve()
        run_resolved = run_dir.resolve()
    except OSError:
        return None
    if run_resolved.parent != runs_root or run_resolved.name != run_id:
        return None
    snapshot_dir = run_resolved / "snapshot"
    if is_redirect(snapshot_dir) or not snapshot_dir.is_dir():
        return None
    files_dir = snapshot_dir / "files"
    if is_redirect(files_dir) or not files_dir.is_dir():
        return None
    try:
        resolved = files_dir.resolve()
    except OSError:
        return None
    if resolved.parent != snapshot_dir or not resolved.is_relative_to(run_resolved):
        return None
    return files_dir


def prune_snapshots(
    project_root: Any,
    state_dir: Any = None,
    keep_last: int = DEFAULT_KEEP_LAST,
    apply: bool = False,
    now: Any = None,
) -> dict[str, Any]:
    """Plan or apply snapshot retention pruning.

    The policy always keeps snapshots for the last ``keep_last`` runs, the
    latest run and the last audit run.  For older runs only
    ``runs/<id>/snapshot/files`` is removed; ``snapshot/pack.json`` and all
    audit/evidence/value/report/run metadata are kept.  Dry-run by default;
    ``apply=True`` writes ``<state>/retention.json``.
    """
    if not _is_int(keep_last) or keep_last < 0:
        raise StorageError("keep_last must be a non-negative integer")
    if not isinstance(apply, bool):
        raise StorageError("apply must be a boolean")
    now_iso = _now_iso(now)
    root, state_path = _resolve_paths(project_root, state_dir)
    policy = {
        "keep_last": keep_last,
        "keep_latest_run": True,
        "keep_last_audit": True,
        "keep_metadata": list(KEEP_METADATA),
        "delete": ["snapshot/files"],
    }
    result: dict[str, Any] = {
        "retention_version": RETENTION_VERSION,
        "ok": False,
        "applied": False,
        "dry_run": not apply,
        "project_root": str(root),
        "state_dir": str(state_path),
        "now": now_iso,
        "policy": policy,
        "keep_last": keep_last,
        "protected_run_ids": [],
        "protected_reasons": {},
        "retained_run_ids": [],
        "candidate_run_ids": [],
        "newly_pruned_run_ids": [],
        "pruned_run_ids": [],
        "already_pruned_run_ids": [],
        "unmanaged_run_ids": [],
        "freed_bytes": 0,
        "freed_bytes_logical": 0,
        "freed_bytes_physical_estimate": 0,
        "gc_recommended": False,
        "retention_file": str(state_path / RETENTION_FILENAME),
        "record": None,
        "runs": [],
        "errors": [],
        "warnings": [],
        "note": (
            "freed_bytes is a logical snapshot estimate; hardlinked files release "
            "physical space only after unreferenced objects are collected with "
            "collect_garbage. Only snapshot/files is removed; pack.json, audit, "
            "evidence, values, report, run and draft metadata are kept."
        ),
        "summary": {
            "runs": 0,
            "protected": 0,
            "candidate": 0,
            "pruned": 0,
            "already_pruned": 0,
            "kept": 0,
            "skipped": 0,
            "freed_bytes": 0,
            "errors": 0,
            "warnings": 0,
        },
    }
    if not state_path.is_dir():
        result["errors"] = [f"state directory does not exist: {state_path}"]
        result["summary"]["errors"] = 1
        return result
    state, state_errors, state_warnings = _load_state(state_path)
    retention = _load_retention(state_path)
    errors: list[str] = list(state_errors) + list(retention["errors"])
    warnings: list[str] = list(state_warnings) + list(retention["warnings"])
    if state is None and not state_errors and not retention["present"]:
        # An existing but empty state directory has no history to prune.
        result["ok"] = True
        result["warnings"] = warnings
        result["summary"]["warnings"] = len(warnings)
        return result
    if errors:
        result["errors"] = errors
        result["warnings"] = warnings
        result["summary"]["errors"] = len(errors)
        result["summary"]["warnings"] = len(warnings)
        return result
    runs, run_warnings = _collect_runs(state_path, state)
    warnings.extend(run_warnings)
    pruned_ids = set(retention["pruned_run_ids"])
    protected, reasons = _protected_runs(state, keep_last)
    protected_set = set(protected)
    protected_order = [run["run_id"] for run in runs if run["run_id"] in protected_set]
    result["protected_run_ids"] = protected_order
    result["protected_reasons"] = {key: list(value) for key, value in reasons.items()}
    result["unmanaged_run_ids"] = [run["run_id"] for run in runs if not run["managed"]]

    managed_runs = [run for run in runs if run["managed"]]
    already_entries = [dict(item) for item in retention["pruned_runs"]]
    existing_by_id = {
        item["run_id"]: item for item in already_entries if isinstance(item.get("run_id"), str)
    }
    existing_total = _retention_total_freed(retention["record"], already_entries)
    cumulative_ids = list(retention["pruned_run_ids"])
    new_entries: list[dict[str, Any]] = []
    new_ids: list[str] = []
    newly_pruned_ids: list[str] = []
    candidate_ids: list[str] = []
    already_ids: list[str] = []
    retained_ids: list[str] = []
    freed_logical = 0
    freed_physical = 0
    gc_recommended = False
    run_reports: list[dict[str, Any]] = []

    def record_entry(run_id: str, file_count: int, logical: int, physical: int) -> dict[str, Any]:
        return {
            "run_id": run_id,
            "pruned_at": now_iso,
            "snapshot_files_removed": True,
            "file_count": file_count,
            "freed_bytes": logical,
            "freed_bytes_physical_estimate": physical,
        }

    for run in managed_runs:
        run_id = run["run_id"]
        run_dir = run.get("run_dir")
        report: dict[str, Any] = {
            "run_id": run_id,
            "action": "keep",
            "snapshot_status": "unknown",
            "protected_reasons": list(reasons.get(run_id, [])),
            "file_count": 0,
            "logical_bytes": 0,
            "freed_bytes": 0,
            "freed_bytes_physical_estimate": 0,
            "snapshot_files_removed": False,
            "errors": [],
            "warnings": [],
        }
        info = _lookup_snapshot(run, pruned_ids)
        status = info["status"]
        report["snapshot_status"] = status
        stats = info["stats"]
        if stats is not None and stats["valid"]:
            report["file_count"] = stats["file_count"]
            report["logical_bytes"] = stats["total_bytes"]
        files_present = bool(info["files_present"])
        if run_dir is None or not run_dir.is_dir():
            report["action"] = "skip"
            report["warnings"].append(
                run.get("run_dir_error") or f"run directory is missing: runs/{run_id}"
            )
            warnings.extend(f"run {run_id}: {item}" for item in report["warnings"])
            run_reports.append(report)
            continue
        if info["recorded_pruned"] and not files_present:
            report["action"] = "already_pruned"
            if status in {"pruned_metadata_missing", "pruned_unreadable"}:
                report["warnings"].append(
                    "snapshot files are absent and the run is recorded as pruned, but "
                    "its snapshot metadata is missing or unreadable"
                )
            already_ids.append(run_id)
            warnings.extend(f"run {run_id}: {item}" for item in report["warnings"])
            run_reports.append(report)
            continue
        if run_id in protected_set:
            report["action"] = "keep"
            if status != "retained":
                report["warnings"].append(
                    f"protected run's snapshot is not retained (status: {status})"
                )
            retained_ids.append(run_id)
            warnings.extend(f"run {run_id}: {item}" for item in report["warnings"])
            run_reports.append(report)
            continue
        if info["symlink_errors"] or status == "unsafe":
            report["action"] = "skip"
            report["warnings"].append(
                info["manifest_error"] or "snapshot has an unsafe layout; left untouched"
            )
            warnings.extend(f"run {run_id}: {item}" for item in report["warnings"])
            run_reports.append(report)
            continue
        if not files_present:
            report["action"] = "skip"
            if info["recorded_pruned"]:
                report["action"] = "already_pruned"
                already_ids.append(run_id)
            report["warnings"].append(
                "snapshot files are absent but the run is not recorded as pruned; "
                "left unchanged and not recorded (run verify_state to inspect)"
            )
            warnings.extend(f"run {run_id}: {item}" for item in report["warnings"])
            run_reports.append(report)
            continue
        if status != "retained" or stats is None or not stats["valid"]:
            report["action"] = "skip"
            report["warnings"].append(
                info["manifest_error"]
                or f"snapshot cannot be pruned safely (status: {status})"
            )
            warnings.extend(f"run {run_id}: {item}" for item in report["warnings"])
            run_reports.append(report)
            continue
        # Candidate for pruning.
        files_dir = info["files_dir"]
        if files_dir is None:
            report["action"] = "skip"
            report["warnings"].append("snapshot files directory is unavailable")
            warnings.extend(f"run {run_id}: {item}" for item in report["warnings"])
            run_reports.append(report)
            continue
        physical = _physical_bytes_estimate(files_dir)
        report["action"] = "prune"
        report["logical_bytes"] = stats["total_bytes"]
        report["file_count"] = stats["file_count"]
        report["freed_bytes_physical_estimate"] = physical["physical_bytes_estimate"]
        report["freed_bytes_logical"] = stats["total_bytes"]
        candidate_ids.append(run_id)
        safe_files_dir = _snapshot_files_for_delete(state_path, run, run_id)
        if safe_files_dir is None:
            report["action"] = "skip"
            report["warnings"].append(
                "refusing to delete snapshot files outside the expected run directory"
            )
            warnings.extend(f"run {run_id}: {item}" for item in report["warnings"])
            run_reports.append(report)
            continue
        files_dir = safe_files_dir
        if apply:
            try:
                shutil.rmtree(files_dir)
            except OSError as error:
                report["action"] = "failed"
                report["errors"].append(
                    f"could not remove snapshot files: "
                    f"{getattr(error, 'strerror', None) or error}"
                )
                errors.append(f"run {run_id}: {report['errors'][-1]}")
                run_reports.append(report)
                continue
            report["action"] = "pruned"
            report["snapshot_files_removed"] = True
            report["freed_bytes"] = stats["total_bytes"]
            freed_logical += stats["total_bytes"]
            freed_physical += physical["physical_bytes_estimate"]
            newly_pruned_ids.append(run_id)
            if physical["hardlinked_files"] > 0:
                gc_recommended = True
            entry = record_entry(
                run_id,
                stats["file_count"],
                stats["total_bytes"],
                physical["physical_bytes_estimate"],
            )
            new_entries.append(entry)
            if run_id not in cumulative_ids:
                cumulative_ids.append(run_id)
        else:
            report["freed_bytes"] = stats["total_bytes"]
            freed_logical += stats["total_bytes"]
            freed_physical += physical["physical_bytes_estimate"]
            newly_pruned_ids.append(run_id)
            if physical["hardlinked_files"] > 0:
                gc_recommended = True
            new_entries.append(
                record_entry(
                    run_id,
                    stats["file_count"],
                    stats["total_bytes"],
                    physical["physical_bytes_estimate"],
                )
            )
            if run_id not in cumulative_ids:
                cumulative_ids.append(run_id)
        run_reports.append(report)

    # Runs that remain retained after this plan/application.
    for run in managed_runs:
        run_id = run["run_id"]
        if run_id in newly_pruned_ids or run_id in already_ids:
            continue
        if run_id in protected_set:
            retained_ids.append(run_id)
            continue
        info = next(
            (item for item in run_reports if item["run_id"] == run_id), None
        )
        if info is not None and info["action"] == "skip" and info["snapshot_status"] == "retained":
            retained_ids.append(run_id)
    # Preserve managed order and deduplicate retained ids.
    managed_order = [run["run_id"] for run in managed_runs]
    retained_ids = [run_id for run_id in managed_order if run_id in set(retained_ids)]
    result["runs"] = run_reports
    result["candidate_run_ids"] = candidate_ids
    result["newly_pruned_run_ids"] = newly_pruned_ids
    result["already_pruned_run_ids"] = already_ids
    cumulative_ids = [run_id for run_id in cumulative_ids]
    result["pruned_run_ids"] = cumulative_ids
    result["retained_run_ids"] = retained_ids
    result["freed_bytes"] = freed_logical
    result["freed_bytes_logical"] = freed_logical
    result["freed_bytes_physical_estimate"] = freed_physical
    result["gc_recommended"] = gc_recommended

    # Assemble retention record (cumulative).
    entries_by_id = {item["run_id"]: dict(item) for item in already_entries}
    for item in new_entries:
        entries_by_id[item["run_id"]] = item
    cumulative_entries = [
        entries_by_id[run_id] for run_id in cumulative_ids if run_id in entries_by_id
    ]
    replaced_freed = sum(
        existing_by_id[item["run_id"]].get("freed_bytes", 0)
        for item in new_entries
        if item["run_id"] in existing_by_id
        and _is_int(existing_by_id[item["run_id"]].get("freed_bytes"))
    )
    total_freed = (
        existing_total
        - replaced_freed
        + sum(
            item["freed_bytes"] for item in new_entries if _is_int(item.get("freed_bytes"))
        )
    )
    record = {
        "retention_version": RETENTION_VERSION,
        "updated_at": now_iso,
        "policy": policy,
        "pruned_run_ids": cumulative_ids,
        "pruned_runs": cumulative_entries,
        "retained_run_ids": retained_ids,
        "protected_run_ids": protected_order,
        "freed_bytes_total": total_freed,
        "note": result["note"],
    }
    result["record"] = record
    result["summary"].update(
        {
            "runs": len(managed_runs),
            "protected": len(protected_order),
            "candidate": len(candidate_ids),
            "pruned": len(newly_pruned_ids),
            "already_pruned": len(already_ids),
            "kept": sum(1 for item in run_reports if item["action"] == "keep"),
            "skipped": sum(1 for item in run_reports if item["action"] == "skip"),
            "freed_bytes": freed_logical,
            "errors": len(errors),
            "warnings": len(warnings),
        }
    )
    result["warnings"] = warnings
    result["errors"] = errors
    if errors:
        result["ok"] = False
        return result
    if apply:
        result["applied"] = True
        try:
            _write_json_atomic(state_path / RETENTION_FILENAME, record)
        except OSError as error:
            result["errors"].append(
                f"could not write retention.json: {getattr(error, 'strerror', None) or error}"
            )
            result["summary"]["errors"] = len(result["errors"])
            result["ok"] = False
            return result
        result["ok"] = True
        return result
    result["ok"] = True
    return result
