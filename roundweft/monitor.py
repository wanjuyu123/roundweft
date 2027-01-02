"""One-command incremental monitoring for an existing research project.

``run_monitor`` ties round discovery, a persistent local timeline, snapshot
auditing, verification-aware report generation and drift detection together.
It is designed to be called by the CLI (``roundweft monitor <project>``), but
it is also a complete public API on its own.

What one invocation does
------------------------
1. Infer the round timeline with :func:`roundweft.discovery.infer_rounds`.
   A low-confidence timeline (mtime, a single commit, or a single round-like
   path) requires explicit acceptance.  Without it, the call returns
   ``status="needs_confirmation"`` and ``exit_code=2`` and writes nothing.
2. Load ``<state>/state.json``.  The stored rounds must be an unchanged prefix
   of the new inference, compared by round id, source kind and source ref.  If
   git history was rewritten, rounds were removed or reordered, or a declared
   rounds file renamed a round, the call stops with :class:`MonitorError`: the
   old audit is never silently relabelled.  Start a new ``--state-dir`` to
   deliberately begin a new timeline.
3. Pack a fresh snapshot, reconcile round paths with the snapshot (so
   ``--include``/``--exclude`` and the state directory never leak into round
   sources), and decide the run mode:

   ``audited``
       New rounds, changed snapshot files, a changed round-source mapping, or
       ``force=True``.  A fresh draft is written and the external runner is
       invoked through :func:`roundweft.handoff.run_audit`.
   ``reused``
       Nothing changed (same snapshot file hashes, same rounds and sources) and
       ``force`` is false.  The prior audit is copied into a new run directory
       and the runner is not called; verification and the report still run.
   ``checked``
       ``check_only=True``.  Requires a prior audit covering the current round
       set.  No runner is called; the audit is copied and the current files are
       verified against it.  New rounds raise :class:`MonitorError`.

Every actual run gets a new ``<state>/runs/NNNN`` directory; old reports are
never overwritten.  A run contains ``snapshot/``, ``draft.json``, (for fresh
audits) ``task/``, ``audit.json``, ``evidence.json``, ``values.json``,
``report.html`` and ``run.json``.  After every successful audit/reuse/check
the latest report is also copied atomically to the stable path
``<state>/report.html`` (never on a failed run); the per-run report remains the
immutable record.

Exit codes and return value
---------------------------
``run_monitor`` returns a JSON-safe dict with ``status``, ``exit_code``,
``run_id``, ``run_dir``, ``report``, ``audit``, ``snapshot``, ``verification``,
``monitor_info``, ``latest_report`` (the stable ``<state>/report.html`` path),
``rounds`` (the inference, with merged rounds for completed runs) and
``messages`` (human-readable lines for the CLI to print).

* ``status="needs_confirmation"`` -> exit code ``2`` and no writes.  The
  inference (including candidate rounds) is in ``rounds``; the CLI should show
  it and ask for ``--accept-inferred`` or ``--rounds-file``.
* ``status="dry_run"`` -> exit code ``0`` and no writes.
* ``status="audited" | "reused" | "checked"`` -> exit code ``1`` when
  ``verification_status(...)["status"] == "failed"`` or when
  ``verification_status(...)["needs_reaudit"]`` is true (for example, evidence
  changed since the audited snapshot), otherwise ``0``.

Operational errors (no usable runner when an audit is required, a failed
runner, a corrupt state directory, missing prior audit, new rounds in
check-only mode, etc.) raise :class:`MonitorError`; :class:`DiscoveryError`
from round inference is allowed to propagate.  A failed runner keeps the new
run directory for diagnosis but never updates ``state.json`` or earlier run
reports.

State and safety
----------------
The default state directory is ``<project>/.roundweft``; ``state_dir`` may
point anywhere else.  The state directory may not be the project root or live
inside a snapshot.  When it lives inside the project it is always excluded
from the snapshot and from round inference, and ``.roundweft/**`` is always
excluded from the snapshot.  ``state.json`` stores project id/title, envelope
id, the inferred rounds and source refs, the preferred agent label (never a
runner command or secret), run history and timestamps.  It is written
atomically after a successful audit/reuse/check.  Project and envelope ids are
derived once from the title and resolved project path and stay stable.

Public API
----------
``MonitorError``, ``AuditorRequiredError``, ``run_monitor``,
``load_preferred_agent`` and ``snapshot_fingerprint``.
"""

from __future__ import annotations

from collections.abc import Callable

from .boundaries import is_redirect, protect_local_state, unsafe_member

import hashlib
import inspect
import json
import os
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from .discovery import DEFAULT_MAX_ROUNDS, infer_rounds
from .basic_facts import (
    build_basic_facts,
    detect_conflicts,
    scope_fingerprint_from_manifest,
    validate_basic_facts_identity,
)
from .handoff import HandoffError, run_audit
from .history_privacy import (
    ENV_ALLOW_HISTORICAL_MODEL_ACCESS,
    ENV_ALLOW_SENSITIVE_HISTORY,
    HISTORY_PRIVACY_VERSION,
    format_scan_summary,
    format_scope_summary,
    scan_round_evidence,
    summarize_history_scope,
)
from .impact import ImpactError, analyze_change_impact
from .incremental import IncrementalError, run_incremental_audit
from .material import (
    MaterialScopeError,
    normalize_profile,
    validate_limits,
)
from .observations import ObservationError, build_observations
from .pack import PackError, pack_project, verify_pack
from .report import render_report
from .round_evidence import (
    RoundEvidenceError,
    build_round_evidence,
    round_scope_map,
    validate_round_evidence_identity,
    verify_round_evidence_files,
)
from .round_history import build_round_history
from .scaffold import build_initial_dataset
from .schema import validate_dataset
from .safety import scan_scope
from .signals import analyze_documentation_changes, has_high_risk_signal
from .verification import run_verification, verification_status

MONITOR_VERSION = "0.1"
STATE_VERSION = 1
DEFAULT_STATE_DIRNAME = ".roundweft"
DEFAULT_EXCLUDE_PATTERNS = (".roundweft/**",)
RUN_STATUS = {"audit": "audited", "reuse": "reused", "check": "checked"}
_ROUND_KEYS = ("id", "title", "paths", "note", "source")


class MonitorError(ValueError):
    """Raised when a monitor run cannot be started or completed safely."""


class AuditorRequiredError(MonitorError):
    """Raised when a fresh audit is needed but no runner was supplied."""


# ---------------------------------------------------------------------------
# Shared helpers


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
        raise MonitorError(
            "now must be an ISO-8601 timestamp, a datetime, or an epoch number"
        ) from error
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _resolve_access_flag(
    value: bool | None, env_name: str, name: str
) -> tuple[bool, str]:
    """Resolve one historical-disclosure flag; an explicit bool wins over env.

    Environment values are truthy only for ``1``, ``true`` and ``yes``
    (case-insensitive).  Any other value, including ``0``/``false``, is a
    denial.  Unset variables are the production default (deny).
    """
    if value is not None:
        if not isinstance(value, bool):
            raise MonitorError(f"{name} must be a boolean")
        return value, "flag"
    raw = os.environ.get(env_name)
    if raw is None:
        return False, "default"
    return raw.strip().casefold() in {"1", "true", "yes"}, "env"


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _derive_project_id(title: str, root: Path) -> str:
    payload = f"{title}\0{root.resolve().as_posix()}"
    return "proj-" + _sha256_text(payload)[:12]


def _derive_envelope_id(project_id: str, root: Path) -> str:
    payload = f"envelope\0{project_id}\0{root.resolve().as_posix()}"
    return "env-" + _sha256_text(payload)[:12]


def _validate_root(project_root: Any) -> Path:
    try:
        root = Path(project_root).resolve()
    except (TypeError, OSError) as error:
        raise MonitorError(f"project root is not a usable path: {project_root}") from error
    if not root.is_dir():
        raise MonitorError(f"project root is not a directory: {project_root}")
    return root


def _normalize_patterns(value: Any, name: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, bytes)):
        raise MonitorError(f"{name} must be a sequence of glob patterns, not a string")
    try:
        items = list(value)
    except TypeError as error:
        raise MonitorError(f"{name} must be a sequence of glob patterns") from error
    patterns: list[str] = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise MonitorError(f"{name} entries must be non-empty strings")
        patterns.append(item)
    return patterns


def _normalize_runner(runner: Any) -> list[str] | None:
    if runner is None:
        return None
    if isinstance(runner, (str, bytes)):
        raise MonitorError("runner must be a sequence of command arguments, not a string")
    try:
        items = list(runner)
    except TypeError as error:
        raise MonitorError("runner must be a sequence of command arguments") from error
    if not items:
        raise MonitorError("runner must not be empty")
    if any(not isinstance(item, str) or not item for item in items):
        raise MonitorError("runner arguments must be non-empty strings")
    return items


def _validate_agent_name(agent_name: Any) -> str | None:
    if agent_name is None:
        return None
    if not isinstance(agent_name, str) or not agent_name.strip():
        raise MonitorError("agent_name must be a non-empty string or None")
    return agent_name.strip()


def _validate_title(title: Any) -> str | None:
    if title is None:
        return None
    if not isinstance(title, str) or not title.strip():
        raise MonitorError("title must be a non-empty string or None")
    return title.strip()


def _validate_timeout(timeout: Any) -> int:
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise MonitorError("timeout must be a positive integer number of seconds")
    return timeout


def _normalize_monitor_goals(goals: Any) -> list[dict[str, Any]] | None:
    """Validate optional researcher-owned goals for a monitor run.

    ``None`` means "keep whatever the prior audit recorded" (or no goals on a
    first run).  An explicit list, including an empty list, is validated as a
    goals change and replaces the prior goal set after a successful audit.
    """
    if goals is None:
        return None
    if isinstance(goals, (str, bytes)) or not isinstance(goals, Sequence):
        raise MonitorError("goals must be a JSON list of goal records or None")
    normalized: list[dict[str, Any]] = []
    for index, goal in enumerate(goals):
        if not isinstance(goal, Mapping):
            raise MonitorError(f"goals[{index}] must be a goal record object")
        normalized.append(deepcopy(dict(goal)))
    try:
        build_initial_dataset(
            "goal-check",
            "Goal check",
            goals=normalized,
        )
    except ValueError as error:
        raise MonitorError(f"invalid goals: {error}") from error
    return normalized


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


def _resolve_state_dir(
    root: Path, state_dir: Any
) -> tuple[Path, str | None]:
    raw_state = root / ".roundweft" if state_dir is None else Path(state_dir).absolute()
    if is_redirect(raw_state) or (raw_state.is_relative_to(root) and unsafe_member(root, raw_state)):
        raise MonitorError("State directory must not be a link or junction")
    if state_dir is None:
        state_path = (root / DEFAULT_STATE_DIRNAME).resolve()
    else:
        if isinstance(state_dir, (str, bytes)) and not str(state_dir).strip():
            raise MonitorError("state_dir must not be empty")
        try:
            state_path = Path(state_dir).resolve()
        except (TypeError, OSError) as error:
            raise MonitorError(f"state_dir is not a usable path: {state_dir!r}") from error
    if state_path == root:
        raise MonitorError(
            "state directory must not be the project root; use a dedicated "
            "directory such as <project>/.roundweft or an external path"
        )
    if state_path.exists() and not state_path.is_dir():
        raise MonitorError(f"state directory exists and is not a directory: {state_path}")
    if _is_inside_snapshot(state_path):
        raise MonitorError(
            "state directory must not be inside a snapshot; choose a fresh "
            "--state-dir outside any packed run"
        )
    relative: str | None = None
    try:
        relative = state_path.relative_to(root).as_posix()
    except ValueError:
        relative = None
    if relative is not None:
        if relative == "":
            raise MonitorError("state directory must not be the project root")
        if relative == ".git" or relative.startswith(".git/"):
            raise MonitorError("state directory must not be inside .git")
    return state_path, relative


def _staging_parent(root: Path, state_path: Path) -> Path | None:
    """Pick an existing directory outside the project, preferably on the state volume."""
    parent = state_path.parent
    if parent != root:
        try:
            if not parent.is_relative_to(root):
                return parent
        except ValueError:
            return parent
    candidate = root.parent
    return candidate if candidate != root else None


def _resolve_state_member(state_path: Path, relative: Any, what: str) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise MonitorError(f"state.json contains an unsafe {what} path: {relative!r}")
    member = PurePosixPath(relative)
    if member.is_absolute() or ".." in member.parts:
        raise MonitorError(f"state.json contains an unsafe {what} path: {relative!r}")
    if unsafe_member(state_path, state_path / member.as_posix()):
        raise MonitorError(f"state.json contains an unsafe {what} path: {relative!r}")
    candidate = (state_path / member.as_posix()).resolve()
    try:
        candidate.relative_to(state_path.resolve())
    except ValueError as error:
        raise MonitorError(
            f"state.json contains a {what} path outside the state directory: {relative!r}"
        ) from error
    return candidate


# ---------------------------------------------------------------------------
# Snapshot helpers


def _manifest_file_map(manifest: Mapping[str, Any]) -> dict[str, str]:
    entries = manifest.get("files")
    if not isinstance(entries, list):
        raise MonitorError("snapshot manifest has no file list")
    files: dict[str, str] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise MonitorError(f"snapshot manifest files[{index}] must be an object")
        relative = entry.get("path")
        digest = entry.get("sha256")
        if not isinstance(relative, str) or not relative or not isinstance(digest, str):
            raise MonitorError(
                f"snapshot manifest files[{index}] must contain a path and sha256"
            )
        files[relative] = digest
    return files


def _fingerprint_from_manifest(manifest: Mapping[str, Any]) -> str:
    files = _manifest_file_map(manifest)
    digest = hashlib.sha256()
    for relative in sorted(files):
        digest.update(f"{relative}\0{files[relative]}\n".encode("utf-8"))
    return digest.hexdigest()


def snapshot_fingerprint(snapshot_dir: str | Path) -> str:
    """Return the deterministic fingerprint of a packed snapshot directory.

    The fingerprint is SHA-256 over the sorted lines ``path NUL sha256 LF``
    taken from the snapshot's ``pack.json``.  It changes whenever any included
    file is added, removed or edited.
    """
    root = Path(snapshot_dir)
    manifest_path = root / "pack.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise MonitorError(
            f"could not read snapshot manifest at {manifest_path}: {error}"
        ) from error
    if not isinstance(manifest, Mapping):
        raise MonitorError(f"snapshot manifest is not an object: {manifest_path}")
    return _fingerprint_from_manifest(manifest)


_MATERIAL_SCOPE_SUMMARY_KEYS = (
    "version",
    "profile_requested",
    "profile_used",
    "reason",
    "candidate_files",
    "candidate_bytes",
    "selected_files",
    "selected_bytes",
    "indexed_count",
    "indexed_files_count",
    "indexed_bytes",
    "forced_count",
    "forced_bytes",
    "required_count",
    "required_bytes",
    "limits",
    "budget_used_bytes",
    "budget_exceeded",
    "handoff",
)


def _material_scope_summary(scope: Any) -> dict[str, Any] | None:
    """A compact, JSON-safe material-scope block for state and reports.

    The complete index (including every indexed-only path and its reason)
    remains in the snapshot's ``pack.json``; embedding it in every state entry
    would make long-run state and reports needlessly large.
    """
    if not isinstance(scope, Mapping):
        return None
    summary = {
        key: deepcopy(scope[key])
        for key in _MATERIAL_SCOPE_SUMMARY_KEYS
        if key in scope
    }
    indexed_by_category: dict[str, dict[str, int]] = {}
    raw_categories = scope.get("category_counts")
    if isinstance(raw_categories, Mapping):
        for category, counts in raw_categories.items():
            if not isinstance(counts, Mapping):
                continue
            count = int(counts.get("indexed_count", 0) or 0)
            if count:
                indexed_by_category[str(category)] = {
                    "count": count,
                    "bytes": int(counts.get("indexed_bytes", 0) or 0),
                }
    summary["indexed_by_category"] = indexed_by_category
    indexed_files = scope.get("indexed_files")
    if isinstance(indexed_files, Sequence) and not isinstance(
        indexed_files, (str, bytes)
    ):
        preview: list[dict[str, Any]] = []
        for item in indexed_files[:12]:
            if isinstance(item, Mapping):
                preview.append(
                    {
                        "path": item.get("path"),
                        "size": item.get("size"),
                        "category": item.get("category"),
                        "reason": item.get("reason"),
                    }
                )
        summary["indexed_preview"] = preview
    return summary


def _snapshot_info(
    manifest: Mapping[str, Any], snapshot_root: Path, created_at: str
) -> dict[str, Any]:
    files = _manifest_file_map(manifest)
    info: dict[str, Any] = {
        "case_id": manifest.get("case_id"),
        "file_count": manifest.get("file_count", len(files)),
        "fingerprint": _fingerprint_from_manifest(manifest),
        "created_at": created_at,
        "root": str(snapshot_root.resolve()),
    }
    if isinstance(manifest.get("dedup"), Mapping):
        info["dedup"] = deepcopy(dict(manifest["dedup"]))
    material_scope = _material_scope_summary(manifest.get("material_scope"))
    if material_scope is not None:
        info["material_scope"] = material_scope
    return info


def _read_manifest(snapshot_root: Path) -> dict[str, Any] | None:
    manifest_path = snapshot_root / "pack.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    return manifest if isinstance(manifest, dict) else None


def _diff_manifests(
    baseline: Mapping[str, str], current: Mapping[str, str]
) -> dict[str, list[str]]:
    added = sorted(path for path in current if path not in baseline)
    removed = sorted(path for path in baseline if path not in current)
    modified = sorted(
        path
        for path in current
        if path in baseline and baseline[path] != current[path]
    )
    changed = sorted(set(added) | set(removed) | set(modified))
    return {
        "changed_files": changed,
        "added_files": added,
        "modified_files": modified,
        "removed_files": removed,
    }


def _affected_round_ids(
    rounds: Sequence[Mapping[str, Any]], changed_files: Sequence[str]
) -> list[str]:
    if not changed_files:
        return []
    changed = set(changed_files)
    affected: list[str] = []
    for round_item in rounds:
        hit = False
        for source_path in round_item["paths"]:
            if source_path == ".":
                hit = bool(changed)
            elif source_path in changed:
                hit = True
            else:
                prefix = source_path.rstrip("/") + "/"
                hit = any(path.startswith(prefix) for path in changed)
            if hit:
                break
        if hit:
            affected.append(round_item["id"])
    return affected


def _added_files_touch_old_sources(
    added_files: Sequence[str],
    round_sources: Sequence[Mapping[str, Any]],
) -> bool:
    """Whether any added file lies under a previously mapped round source."""
    if not added_files:
        return False
    if not round_sources:
        return True
    for added in added_files:
        for source in round_sources:
            for source_path in source.get("paths", []):
                if source_path == ".":
                    return True
                prefix = str(source_path).rstrip("/") + "/"
                if added == source_path or added.startswith(prefix):
                    return True
    return False


def _cited_audit_paths(audit: Mapping[str, Any] | None) -> list[str]:
    """All evidence and value-check paths cited by a validated audit record."""
    if not isinstance(audit, Mapping):
        return []
    paths: set[str] = set()

    def _add_refs(value: Any) -> None:
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
            return
        for ref in value:
            if isinstance(ref, Mapping) and isinstance(ref.get("path"), str):
                path = ref["path"].strip().replace("\\", "/")
                if path:
                    paths.add(path)

    rounds = audit.get("rounds")
    if isinstance(rounds, Sequence) and not isinstance(rounds, (str, bytes)):
        for round_item in rounds:
            if not isinstance(round_item, Mapping):
                continue
            _add_refs(round_item.get("evidence_refs"))
            changes = round_item.get("claim_changes")
            if isinstance(changes, Sequence) and not isinstance(changes, (str, bytes)):
                for change in changes:
                    if isinstance(change, Mapping):
                        _add_refs(change.get("evidence_refs"))
            value_checks = round_item.get("value_checks")
            if isinstance(value_checks, Sequence) and not isinstance(
                value_checks, (str, bytes)
            ):
                for group in value_checks:
                    if not isinstance(group, Mapping):
                        continue
                    assertions = group.get("assertions")
                    if isinstance(assertions, Sequence) and not isinstance(
                        assertions, (str, bytes)
                    ):
                        for assertion in assertions:
                            if isinstance(assertion, Mapping) and isinstance(
                                assertion.get("path"), str
                            ):
                                path = assertion["path"].strip().replace("\\", "/")
                                if path:
                                    paths.add(path)
    return sorted(paths)


def _path_is_selected(path: str, selected: set[str]) -> bool:
    if path in selected:
        return True
    if path == ".":
        return bool(selected)
    prefix = path.rstrip("/") + "/"
    return any(candidate.startswith(prefix) for candidate in selected)


def _required_scope_paths(
    project_root: Path,
    previous_audit: Mapping[str, Any] | None,
    rounds: Sequence[Mapping[str, Any]],
    scope: Mapping[str, Any],
) -> tuple[list[str], list[str]]:
    """Files that must stay in the snapshot for audit continuity.

    Returns ``(required_paths, unresolved_round_ids)``.  Previously cited
    evidence stays selected so an incremental/reuse run can verify its old
    citations.  If a research-profile selection would leave a round with no
    source file at all, the smallest indexed candidate under that round is
    promoted so the round boundary is not silently dropped.
    """
    required: set[str] = set()
    for relative in _cited_audit_paths(previous_audit):
        try:
            candidate = (project_root / relative).resolve()
            candidate.relative_to(project_root)
        except (OSError, ValueError):
            continue
        if candidate.is_file():
            required.add(relative)

    selected = {
        str(item)
        for item in scope.get("included_files", [])
        if isinstance(item, str)
    }
    indexed = scope.get("material_scope", {})
    indexed_entries = (
        indexed.get("indexed_files", [])
        if isinstance(indexed, Mapping)
        else []
    )
    unresolved: list[str] = []
    for round_item in rounds:
        raw_paths = round_item.get("paths", [])
        round_paths = [
            str(path) for path in raw_paths if isinstance(path, str) and path
        ]
        if not round_paths or any(
            _path_is_selected(path, selected) for path in round_paths
        ):
            continue
        candidates: list[Mapping[str, Any]] = []
        for entry in indexed_entries:
            if not isinstance(entry, Mapping):
                continue
            path = entry.get("path")
            if not isinstance(path, str):
                continue
            if any(
                path == source or path.startswith(source.rstrip("/") + "/")
                for source in round_paths
            ):
                candidates.append(entry)
        if candidates:
            chosen = min(
                candidates,
                key=lambda item: (
                    int(item.get("size", 0) or 0),
                    str(item.get("path", "")),
                ),
            )
            required.add(str(chosen["path"]))
        else:
            unresolved.append(str(round_item.get("id", "?")))
    return sorted(required), unresolved


def _compact_impact_entry(entry: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: deepcopy(entry[key])
        for key in (
            "path",
            "change",
            "reason",
            "reasons",
            "detail",
            "relevant",
            "ignored",
            "old_audit_impact",
            "affected_round_ids",
            "evidence_round_ids",
            "evidence_claim_ids",
            "direct_claim_ids",
            "new_round_ids",
            "claim_ids",
            "thread_ids",
            "content_check",
            "rename",
        )
        if key in entry
    }


def _documentation_signal_summary(signals: Sequence[Mapping[str, Any]]) -> str:
    parts: list[str] = []
    for signal in signals:
        path = str(signal.get("path") or "?")
        severity = str(signal.get("severity") or "medium")
        terms = [str(term) for term in signal.get("terms", []) if str(term)]
        shown = ", ".join(terms[:5])
        if len(terms) > 5:
            shown += ", ..."
        parts.append(f"{path} ({severity}" + (f": {shown}" if shown else "") + ")")
    return "; ".join(parts)


def _attach_documentation_signals(
    impact_result: dict[str, Any],
    signals: list[dict[str, Any]],
    *,
    reaudit_risky_docs: bool,
    round_ids: Sequence[str],
) -> None:
    """Attach documentation-risk signals and optionally force a full re-audit.

    The default behavior is to disclose only.  With ``reaudit_risky_docs`` a
    high-severity signal disables reuse/incremental auditing and asks for a
    full audit of the prior envelope.  Medium signals (including the
    uncertainty entry produced when a changed document could not be read) are
    still disclosed and shown as warnings, but do not by themselves force a
    model call; use ``--strict-impact`` for an unconditional policy.  The
    objective signal is kept separate from this policy decision and from the
    semantic audit result.
    """
    impact_result["documentation_signals"] = [dict(signal) for signal in signals]
    if not (reaudit_risky_docs and has_high_risk_signal(signals)):
        impact_result["documentation_reaudit"] = False
        return
    impact_result["documentation_reaudit"] = True
    if impact_result.get("mode") == "full":
        return
    detail = _documentation_signal_summary(signals)
    reason = (
        "Model call required: --reaudit-risky-docs forced a full re-audit because "
        "unmapped documentation changed with review terms ("
        + detail
        + "). No prior round or claim judgment was reused."
    )
    impact_result["mode"] = "full"
    impact_result["recommendation"] = "full"
    impact_result["decision_reason"] = "risky_documentation_reaudit"
    existing_codes = [
        str(code) for code in impact_result.get("reason_codes", []) or []
    ]
    impact_result["reason_codes"] = list(
        dict.fromkeys(["risky_documentation_reaudit", *existing_codes])
    )
    impact_result["reaudit_required"] = True
    impact_result["full_audit_required"] = True
    impact_result["audit_required"] = True
    impact_result["model_call_required"] = True
    impact_result["incremental_eligible"] = False
    impact_result["reuse_allowed"] = False
    impact_result["reused_round_ids"] = []
    impact_result["reaudited_round_ids"] = [str(item) for item in round_ids]
    impact_result["model_call_reason"] = reason
    impact_result["reasons"] = [
        reason,
        "Unmapped documentation risk signals: " + detail + ".",
        "These are review prompts, not a finding that the documentation or the "
        "research claim is true or false. The full audit must judge the record.",
    ]
    impact_result["summary"] = [
        reason,
        "Documentation risk signals: " + detail + ".",
    ]
    impact_result["disclosure"] = [
        "Reuse and incremental audit were disabled by --reaudit-risky-docs; "
        "the prior audit's semantic judgments were not silently carried forward."
    ]
    flags = impact_result.get("flags")
    if isinstance(flags, dict):
        flags["risky_documentation_reaudit"] = True


def _change_impact_summary(
    impact_result: Mapping[str, Any] | None,
    *,
    mode: str,
    check_only: bool,
    first_run: bool,
    incremental_audit: bool,
    goals_changed: bool,
    round_ids: Sequence[str],
    new_round_ids: Sequence[str],
    previous_audit: Mapping[str, Any] | None,
    audit: Mapping[str, Any],
    changed_files: Sequence[str],
) -> dict[str, Any]:
    """Build the compact change/impact record used by state and report."""
    prior_claim_ids: list[str] = []
    if isinstance(previous_audit, Mapping):
        claims = previous_audit.get("claims")
        if isinstance(claims, Sequence) and not isinstance(claims, (str, bytes)):
            for claim in claims:
                if isinstance(claim, Mapping) and isinstance(claim.get("id"), str):
                    prior_claim_ids.append(claim["id"])

    new_round_set = set(new_round_ids)
    new_claim_ids: list[str] = []
    new_thread_ids: list[str] = []
    rounds = audit.get("rounds")
    if isinstance(rounds, Sequence) and not isinstance(rounds, (str, bytes)):
        for round_item in rounds:
            if not isinstance(round_item, Mapping) or round_item.get("id") not in new_round_set:
                continue
            changes = round_item.get("claim_changes")
            if isinstance(changes, Sequence) and not isinstance(changes, (str, bytes)):
                for change in changes:
                    if not isinstance(change, Mapping):
                        continue
                    claim_id = change.get("claim_id")
                    if isinstance(claim_id, str) and claim_id not in new_claim_ids:
                        new_claim_ids.append(claim_id)
            thread_ids = round_item.get("thread_ids")
            if isinstance(thread_ids, Sequence) and not isinstance(
                thread_ids, (str, bytes)
            ):
                for thread_id in thread_ids:
                    if isinstance(thread_id, str) and thread_id not in new_thread_ids:
                        new_thread_ids.append(thread_id)

    affected_round_ids: list[str] = []
    affected_claim_ids: list[str] = []
    affected_thread_ids: list[str] = []
    if isinstance(impact_result, Mapping):
        for key, target in (
            ("affected_round_ids", affected_round_ids),
            ("affected_claim_ids", affected_claim_ids),
            ("affected_thread_ids", affected_thread_ids),
        ):
            values = impact_result.get(key)
            if isinstance(values, Sequence) and not isinstance(values, (str, bytes)):
                target.extend(str(value) for value in values)
        impact_changed = impact_result.get("changed_files")
        if isinstance(impact_changed, Sequence) and not isinstance(
            impact_changed, (str, bytes)
        ):
            changed_files = [str(path) for path in impact_changed]

    for round_id in new_round_ids:
        if round_id not in affected_round_ids:
            affected_round_ids.append(round_id)
    for claim_id in new_claim_ids:
        if claim_id not in affected_claim_ids:
            affected_claim_ids.append(claim_id)
    for thread_id in new_thread_ids:
        if thread_id not in affected_thread_ids:
            affected_thread_ids.append(thread_id)

    if first_run:
        mode_label = "first_run"
        model_call_reason = "First audit: no prior audit existed, so a full audit was required."
        reused_round_ids: list[str] = []
        reaudited_round_ids = list(round_ids)
        reused_claim_ids: list[str] = []
        reasons = [model_call_reason]
        reasons.append(
            "All current rounds and claims were produced by this audit; no prior "
            "judgment was reused."
        )
        disclosure: list[str] = []
    elif mode == "check":
        mode_label = "check_only"
        model_call_reason = (
            "No model call: check-only re-verifies current files against the last "
            "audit."
        )
        reused_round_ids = list(round_ids)
        reaudited_round_ids = []
        reused_claim_ids = prior_claim_ids
        reasons = [model_call_reason]
        disclosure = []
    elif mode == "reuse":
        if changed_files:
            mode_label = "reuse_with_ignored_changes"
        else:
            mode_label = "reuse_no_change"
        reused_round_ids = list(round_ids)
        reaudited_round_ids = []
        reused_claim_ids = prior_claim_ids
        if isinstance(impact_result, Mapping):
            model_call_reason = str(
                impact_result.get("model_call_reason")
                or "No model call required; the prior audit is reused."
            )
            reasons = [str(item) for item in impact_result.get("reasons", [])]
            disclosure = [str(item) for item in impact_result.get("disclosure", [])]
        else:
            model_call_reason = (
                "No model call required: current snapshot and round sources match "
                "the audited baseline."
            )
            reasons = [model_call_reason]
            disclosure = []
    elif incremental_audit:
        mode_label = "incremental"
        reused_round_ids = list(round_ids[: max(0, len(round_ids) - len(new_round_ids))])
        reaudited_round_ids = list(new_round_ids)
        reused_claim_ids = [
            claim_id for claim_id in prior_claim_ids if claim_id not in new_claim_ids
        ]
        if isinstance(impact_result, Mapping):
            model_call_reason = str(
                impact_result.get("model_call_reason")
                or "Model call required for the appended round(s)."
            )
            reasons = [str(item) for item in impact_result.get("reasons", [])]
            disclosure = [str(item) for item in impact_result.get("disclosure", [])]
        else:
            model_call_reason = (
                "Model call required: appended round(s) "
                + ", ".join(new_round_ids)
                + " were audited incrementally."
            )
            reasons = [model_call_reason]
            disclosure = []
    else:
        mode_label = "full_reaudit"
        reused_round_ids = []
        reaudited_round_ids = list(round_ids)
        reused_claim_ids = []
        if isinstance(impact_result, Mapping):
            model_call_reason = str(
                impact_result.get("model_call_reason")
                or "Model call required for a full re-audit."
            )
            reasons = [str(item) for item in impact_result.get("reasons", [])]
            disclosure = [str(item) for item in impact_result.get("disclosure", [])]
        else:
            model_call_reason = (
                "Model call required: an existing prior snapshot could not be used "
                "for safe reuse, so a full re-audit was run."
            )
            reasons = [model_call_reason]
            disclosure = []
        if goals_changed and not any("goal" in line.lower() for line in reasons):
            reasons.append(
                "Research goals changed since the previous audit; all rounds were "
                "re-audited against the new goal set."
            )

    model_called = (mode == "audit") or first_run
    summary = [
        model_call_reason,
        (
            "Reused round(s): "
            + (", ".join(reused_round_ids) if reused_round_ids else "none")
            + "; re-audited round(s): "
            + (", ".join(reaudited_round_ids) if reaudited_round_ids else "none")
            + "."
        ),
    ]
    if affected_round_ids or affected_claim_ids or affected_thread_ids:
        summary.append(
            "Affected prior round(s): "
            + (", ".join(affected_round_ids) or "none")
            + "; affected prior claim(s): "
            + (", ".join(affected_claim_ids) or "none")
            + "; affected prior thread(s): "
            + (", ".join(affected_thread_ids) or "none")
            + "."
        )
    if isinstance(impact_result, Mapping) and mode != "check":
        impact_summary = impact_result.get("summary")
        if isinstance(impact_summary, Sequence) and not isinstance(
            impact_summary, (str, bytes)
        ):
            summary = [str(item) for item in impact_summary] + summary
        # Keep concise output readable.
        summary = list(dict.fromkeys(summary))

    result = {
        "impact_version": (
            impact_result.get("impact_version")
            if isinstance(impact_result, Mapping)
            else None
        ),
        "mode": mode_label,
        "impact_mode": impact_result.get("mode") if isinstance(impact_result, Mapping) else None,
        "model_called": bool(model_called),
        "model_call_reason": model_call_reason,
        "model_call_required": bool(model_called),
        "reaudit_required": bool(mode == "audit"),
        "incremental_audit": bool(incremental_audit),
        "goals_changed": bool(goals_changed),
        "first_run": bool(first_run),
        "check_only": bool(check_only),
        "changed_files": [str(path) for path in changed_files],
        "affected_round_ids": affected_round_ids,
        "affected_claim_ids": affected_claim_ids,
        "affected_thread_ids": affected_thread_ids,
        "reused_round_ids": reused_round_ids,
        "reaudited_round_ids": reaudited_round_ids,
        "reused_claim_ids": reused_claim_ids,
        "new_claim_ids": new_claim_ids,
        "new_thread_ids": new_thread_ids,
        "reasons": reasons,
        "summary": summary,
        "disclosure": disclosure,
    }
    if isinstance(impact_result, Mapping):
        if mode == "check":
            result["decision_reason"] = "check_only"
            result["reason_codes"] = ["check_only"]
        else:
            result["decision_reason"] = impact_result.get("decision_reason")
            result["reason_codes"] = list(impact_result.get("reason_codes", []))
        for key in ("added_files", "modified_files", "removed_files"):
            values = impact_result.get(key)
            result[key] = (
                [str(value) for value in values]
                if isinstance(values, Sequence) and not isinstance(values, (str, bytes))
                else []
            )
        result["ignored_changes"] = [
            _compact_impact_entry(entry)
            for entry in impact_result.get("ignored_changes", [])
            if isinstance(entry, Mapping)
        ]
        result["relevant_changes"] = [
            _compact_impact_entry(entry)
            for entry in impact_result.get("relevant_changes", [])
            if isinstance(entry, Mapping)
        ]
        result["renamed_files"] = list(impact_result.get("renamed_files", []))
        result["classification_counts"] = {
            "ignored": len(impact_result.get("ignored_changes", []) or []),
            "relevant": len(impact_result.get("relevant_changes", []) or []),
            "new_round": len(impact_result.get("new_round_changes", []) or []),
        }
        raw_signals = impact_result.get("documentation_signals", [])
        documentation_signals = (
            [dict(item) for item in raw_signals if isinstance(item, Mapping)]
            if isinstance(raw_signals, Sequence)
            and not isinstance(raw_signals, (str, bytes))
            else []
        )
        result["documentation_signals"] = documentation_signals
        result["documentation_signal_counts"] = {
            "total": len(documentation_signals),
            "high": sum(
                1 for item in documentation_signals if item.get("severity") == "high"
            ),
            "medium": sum(
                1
                for item in documentation_signals
                if item.get("severity") == "medium"
            ),
        }
        result["documentation_reaudit"] = bool(
            impact_result.get("documentation_reaudit")
        )
    else:
        result["added_files"] = []
        result["modified_files"] = []
        result["removed_files"] = []
        result["ignored_changes"] = []
        result["relevant_changes"] = []
        result["renamed_files"] = []
        result["classification_counts"] = {"ignored": 0, "relevant": 0, "new_round": 0}
        result["documentation_signals"] = []
        result["documentation_signal_counts"] = {"total": 0, "high": 0, "medium": 0}
        result["documentation_reaudit"] = False
    return result


# ---------------------------------------------------------------------------
# Round helpers


def _round_sources(rounds: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"id": round_item["id"], "paths": list(round_item["paths"]), "note": round_item.get("note", "")}
        for round_item in rounds
    ]


def _source_identity(sources: Sequence[Mapping[str, Any]]) -> list[tuple[str, tuple[str, ...]]]:
    return [
        (str(source["id"]), tuple(str(path) for path in source["paths"]))
        for source in sources
    ]


def _verify_prefix(
    stored_rounds: Sequence[Mapping[str, Any]],
    new_rounds: Sequence[Mapping[str, Any]],
) -> None:
    for index, stored in enumerate(stored_rounds):
        stored_id = stored["id"]
        stored_source = stored.get("source", {})
        stored_ref = stored_source.get("ref")
        stored_kind = stored_source.get("kind")
        if index >= len(new_rounds):
            raise MonitorError(
                f"Prior round timeline changed: stored round {stored_id} "
                f"({stored_kind}: {stored_ref}) can no longer be inferred "
                f"(only {len(new_rounds)} round(s) are available now). Roundweft "
                "will not silently relabel or drop prior audited rounds. If git "
                "history was rewritten or removed, start a new timeline with a "
                "fresh --state-dir <path>."
            )
        new = new_rounds[index]
        new_source = new.get("source", {})
        if (
            new["id"] != stored_id
            or new_source.get("kind") != stored_kind
            or new_source.get("ref") != stored_ref
        ):
            raise MonitorError(
                "Prior round timeline changed: stored round "
                f"{stored_id} ({stored_kind}: {stored_ref}) now lines up with round "
                f"{new['id']} ({new_source.get('kind')}: {new_source.get('ref')}). "
                "Rounds were rewritten, removed, reordered or renumbered. Roundweft "
                "will not silently relabel prior audits: restore the previous "
                "timeline, or start a new timeline with a fresh --state-dir <path>."
            )


def _merge_rounds(
    stored_rounds: Sequence[Mapping[str, Any]],
    new_rounds: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for index, new in enumerate(new_rounds):
        if index < len(stored_rounds):
            stored = stored_rounds[index]
            merged.append(
                {
                    "id": stored["id"],
                    "title": stored["title"],
                    "paths": list(new["paths"]),
                    "note": new.get("note", ""),
                    "source": dict(stored["source"]),
                }
            )
        else:
            merged.append(dict(new))
    return merged


def _reconcile_rounds(
    rounds: Sequence[Mapping[str, Any]],
    manifest_paths: Sequence[str],
) -> list[dict[str, Any]]:
    manifest_set = set(manifest_paths)
    reconciled: list[dict[str, Any]] = []
    for round_item in rounds:
        kept: list[str] = []
        for path in round_item["paths"]:
            if path == ".":
                if manifest_paths:
                    kept.append(".")
            elif path in manifest_set or any(
                candidate.startswith(path.rstrip("/") + "/")
                for candidate in manifest_paths
            ):
                kept.append(path)
        if not kept:
            raise MonitorError(
                f"round {round_item['id']} has no source paths left in the "
                f"snapshot (declared: {', '.join(round_item['paths'])}). This "
                "usually means --include/--exclude or the state directory excluded "
                "all of the round's files. Adjust the filters, pass an explicit "
                "--rounds-file, or audit with a different --state-dir."
            )
        updated = dict(round_item)
        updated["paths"] = kept
        reconciled.append(updated)
    return reconciled


# ---------------------------------------------------------------------------
# State persistence


def _state_errors(state: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    project = state.get("project")
    if not isinstance(project, Mapping):
        errors.append("project must be an object")
    else:
        for key in ("id", "title", "root"):
            if not isinstance(project.get(key), str) or not project.get(key, "").strip():
                errors.append(f"project.{key} must be a non-empty string")
    rounds = state.get("rounds")
    round_ids: list[str] = []
    if not isinstance(rounds, list) or not rounds:
        errors.append("rounds must be a non-empty list")
        rounds = []
    for index, round_item in enumerate(rounds):
        prefix = f"rounds[{index}]"
        if not isinstance(round_item, Mapping):
            errors.append(f"{prefix} must be an object")
            continue
        round_id = round_item.get("id")
        if not isinstance(round_id, str) or not round_id.strip():
            errors.append(f"{prefix}.id must be a non-empty string")
        else:
            round_ids.append(round_id)
        for key in ("title", "note"):
            if not isinstance(round_item.get(key), str):
                errors.append(f"{prefix}.{key} must be a string")
        paths = round_item.get("paths")
        if not isinstance(paths, list) or not paths or any(
            not isinstance(path, str) or not path for path in paths
        ):
            errors.append(f"{prefix}.paths must be a non-empty list of paths")
        source = round_item.get("source")
        if not isinstance(source, Mapping):
            errors.append(f"{prefix}.source must be an object")
        else:
            for key in ("kind", "ref"):
                if not isinstance(source.get(key), str) or not source.get(key, "").strip():
                    errors.append(f"{prefix}.source.{key} must be a non-empty string")
    envelope = state.get("envelope")
    if not isinstance(envelope, Mapping):
        errors.append("envelope must be an object")
        envelope = {}
    if not isinstance(envelope.get("id"), str) or not envelope.get("id", "").strip():
        errors.append("envelope.id must be a non-empty string")
    if list(envelope.get("round_ids", []) or []) != round_ids and round_ids:
        errors.append("envelope.round_ids must match the stored rounds")
    runs = state.get("runs")
    if not isinstance(runs, list) or not runs:
        errors.append("runs must be a non-empty list")
        runs = []
    for index, entry in enumerate(runs):
        prefix = f"runs[{index}]"
        if not isinstance(entry, Mapping):
            errors.append(f"{prefix} must be an object")
            continue
        for key in ("run_id", "run_dir", "status", "generated_at"):
            if not isinstance(entry.get(key), str) or not entry.get(key, "").strip():
                errors.append(f"{prefix}.{key} must be a non-empty string")
    last_audit = state.get("last_audit")
    if not isinstance(last_audit, Mapping):
        errors.append("last_audit must be an object")
    else:
        if not isinstance(last_audit.get("run_id"), str) or not last_audit.get("run_id", "").strip():
            errors.append("last_audit.run_id must be a non-empty string")
        if not isinstance(last_audit.get("audit"), str) or not last_audit.get("audit", "").strip():
            errors.append("last_audit.audit must be a non-empty string")
        snapshot = last_audit.get("snapshot")
        if not isinstance(snapshot, Mapping) or not isinstance(snapshot.get("fingerprint"), str):
            errors.append("last_audit.snapshot.fingerprint must be a string")
        audit_round_ids = last_audit.get("round_ids")
        if not isinstance(audit_round_ids, list) or audit_round_ids != round_ids:
            errors.append("last_audit.round_ids must match the stored rounds")
        audit_sources = last_audit.get("round_sources")
        if not isinstance(audit_sources, list):
            errors.append("last_audit.round_sources must be a list")
        else:
            for index, source in enumerate(audit_sources):
                if (
                    not isinstance(source, Mapping)
                    or not isinstance(source.get("id"), str)
                    or not isinstance(source.get("paths"), list)
                    or not source.get("paths")
                ):
                    errors.append(
                        f"last_audit.round_sources[{index}] must have an id and paths"
                    )
    agent = state.get("preferred_agent")
    if agent is not None and (not isinstance(agent, str) or not agent.strip()):
        errors.append("preferred_agent must be a non-empty string or null")
    return errors


def _load_state(state_path: Path) -> dict[str, Any] | None:
    if any(is_redirect(state_path / part) for part in ("state.json", "runs", "objects")):
        raise MonitorError("Refusing linked state files or directories")
    state_file = state_path / "state.json"
    if not state_file.is_file():
        runs_dir = state_path / "runs"
        if runs_dir.is_dir() and any(runs_dir.iterdir()):
            raise MonitorError(
                f"state directory {state_path} contains runs but no state.json. "
                "Refusing to guess the prior timeline; restore state.json or use a "
                "fresh --state-dir."
            )
        return None
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise MonitorError(
            f"state.json at {state_file} is not valid JSON ({error}). Restore it "
            "or start a new timeline with a fresh --state-dir."
        ) from error
    if not isinstance(state, dict):
        raise MonitorError(
            f"state.json at {state_file} must be a JSON object. Restore it or "
            "start a new timeline with a fresh --state-dir."
        )
    errors = _state_errors(state)
    if errors:
        raise MonitorError(
            f"state.json at {state_file} is invalid ({'; '.join(errors)}). Restore "
            "it or start a new timeline with a fresh --state-dir."
        )
    return state


def _write_state_atomic(state_path: Path, state: Mapping[str, Any]) -> None:
    try:
        state_path.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise MonitorError(f"could not create state directory {state_path}: {error}") from error
    target = state_path / "state.json"
    handle, temporary_name = tempfile.mkstemp(
        prefix=".state-", suffix=".json", dir=state_path
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
            stream.flush()
            try:
                os.fsync(stream.fileno())
            except OSError:
                pass
        os.replace(temporary_name, target)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def _new_state(
    project_id: str, title: str, root: Path, envelope_id: str, created_at: str
) -> dict[str, Any]:
    return {
        "state_version": STATE_VERSION,
        "monitor_version": MONITOR_VERSION,
        "project": {"id": project_id, "title": title, "root": root.as_posix()},
        "project_id": project_id,
        "title": title,
        "envelope": {
            "id": envelope_id,
            "name": title,
            "version": 1,
            "extends_future": True,
            "round_ids": [],
            "round_sources": [],
        },
        "envelope_id": envelope_id,
        "rounds": [],
        "round_inference": {},
        "goals": [],
        "preferred_agent": None,
        "runs": [],
        "last_audit": None,
        "latest_run": None,
        "latest_report": None,
        "created_at": created_at,
        "updated_at": created_at,
    }


def load_preferred_agent(
    project_root: str | Path, state_dir: str | Path | None = None
) -> str | None:
    """Return the stored preferred agent label for a project, if any.

    The label is informational (for example ``"claude-code"``); no runner
    command is stored.  A missing, unreadable or malformed state file returns
    ``None`` so callers can still fall back to asking the user; the stricter
    :func:`run_monitor` reports corrupt state as an error instead of resetting
    it.  This helper is intentionally read-only and side-effect free.
    """
    try:
        root = Path(project_root).resolve()
        state_path = (
            (root / DEFAULT_STATE_DIRNAME).resolve()
            if state_dir is None
            else Path(state_dir).resolve()
        )
    except (TypeError, OSError, ValueError):
        return None
    if not root.is_dir():
        return None
    if any(is_redirect(state_path / part) for part in ("state.json", "runs", "objects")):
        raise MonitorError("Refusing linked state files or directories")
    state_file = state_path / "state.json"
    if not state_file.is_file():
        return None
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(state, Mapping):
        return None
    value = state.get("preferred_agent")
    return value.strip() if isinstance(value, str) and value.strip() else None


# ---------------------------------------------------------------------------
# Run-directory helpers


def _run_indices(state: Mapping[str, Any] | None, runs_root: Path) -> set[int]:
    indices: set[int] = set()
    if state is not None:
        for entry in state.get("runs", []) or []:
            if not isinstance(entry, Mapping):
                continue
            index = entry.get("run_index")
            if isinstance(index, int) and not isinstance(index, bool) and index > 0:
                indices.add(index)
            run_id = entry.get("run_id")
            if isinstance(run_id, str) and run_id.isdigit():
                indices.add(int(run_id))
    if runs_root.is_dir():
        try:
            children = list(runs_root.iterdir())
        except OSError:
            children = []
        for child in children:
            if child.is_dir() and child.name.isdigit():
                indices.add(int(child.name))
    return indices


def _allocate_run(
    state_path: Path, state: Mapping[str, Any] | None
) -> tuple[int, str, Path]:
    runs_root = state_path / "runs"
    used = _run_indices(state, runs_root)
    index = max(used, default=0) + 1
    while True:
        run_id = f"{index:04d}"
        run_dir = runs_root / run_id
        if not run_dir.exists():
            return index, run_id, run_dir
        index += 1


def _write_new_text(path: Path, text: str) -> None:
    try:
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
    except FileExistsError as error:
        raise MonitorError(f"refusing to overwrite an existing artifact: {path}") from error
    except OSError as error:
        raise MonitorError(f"could not write {path}: {error}") from error


def _write_new_json(path: Path, data: Any) -> None:
    _write_new_text(
        path, json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    )


def _write_text_atomic(path: Path, text: str) -> None:
    """Atomically replace ``path`` with ``text`` (for the stable report pointer)."""
    handle, temporary_name = tempfile.mkstemp(
        prefix=".report-", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            try:
                os.fsync(stream.fileno())
            except OSError:
                pass
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Audit delta (labels and claims changed since the prior audit)


def _claim_states(audit: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    states: dict[str, dict[str, Any]] = {}
    rounds = audit.get("rounds")
    if not isinstance(rounds, list):
        return states
    for round_item in rounds:
        if not isinstance(round_item, Mapping):
            continue
        changes = round_item.get("claim_changes")
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, Mapping):
                continue
            claim_id = change.get("claim_id")
            after = change.get("after")
            if isinstance(claim_id, str) and isinstance(after, Mapping):
                states[claim_id] = dict(after)
    return states


def _audit_delta(
    previous_audit: Mapping[str, Any] | None, current_audit: Mapping[str, Any]
) -> list[str] | None:
    """List label/claim changes between two audits; None when no prior audit."""
    if previous_audit is None:
        return None
    changes: list[str] = []
    previous_rounds = {
        item["id"]: item
        for item in previous_audit.get("rounds", []) or []
        if isinstance(item, Mapping) and isinstance(item.get("id"), str)
    }
    current_rounds = {
        item["id"]: item
        for item in current_audit.get("rounds", []) or []
        if isinstance(item, Mapping) and isinstance(item.get("id"), str)
    }
    for round_id, current in current_rounds.items():
        if round_id not in previous_rounds:
            changes.append(
                f"Round {round_id}: new audited round (primary effect "
                f"'{current.get('primary_effect')}')."
            )
            continue
        previous = previous_rounds[round_id]
        old_primary = previous.get("primary_effect")
        new_primary = current.get("primary_effect")
        if old_primary != new_primary:
            changes.append(
                f"Round {round_id}: primary effect changed from '{old_primary}' "
                f"to '{new_primary}'."
            )
        old_effects = list(previous.get("effects", []) or [])
        new_effects = list(current.get("effects", []) or [])
        if old_effects != new_effects:
            changes.append(
                f"Round {round_id}: effect vector changed from {old_effects} to "
                f"{new_effects}."
            )
    for round_id in previous_rounds:
        if round_id not in current_rounds:
            changes.append(
                f"Round {round_id}: no longer present in the current audit."
            )

    previous_claims = {
        item["id"]: item
        for item in previous_audit.get("claims", []) or []
        if isinstance(item, Mapping) and isinstance(item.get("id"), str)
    }
    current_claims = {
        item["id"]: item
        for item in current_audit.get("claims", []) or []
        if isinstance(item, Mapping) and isinstance(item.get("id"), str)
    }
    for claim_id, current_claim in current_claims.items():
        if claim_id not in previous_claims:
            changes.append(f"Claim {claim_id}: introduced in this audit.")
        elif previous_claims[claim_id].get("statement") != current_claim.get("statement"):
            changes.append(f"Claim {claim_id}: statement revised.")
    for claim_id in previous_claims:
        if claim_id not in current_claims:
            changes.append(f"Claim {claim_id}: no longer present in the current audit.")

    previous_states = _claim_states(previous_audit)
    current_states = _claim_states(current_audit)
    for claim_id in sorted(set(previous_states) | set(current_states)):
        old_state = previous_states.get(claim_id)
        new_state = current_states.get(claim_id)
        if claim_id not in previous_claims:
            # Newly introduced claims were already reported above.
            continue
        if claim_id not in current_claims:
            # Removed claims were already reported above.
            continue
        if old_state is None:
            changes.append(
                f"Claim {claim_id}: recorded state "
                f"{new_state.get('evidence')}/{new_state.get('disposition')}/"
                f"{new_state.get('maturity')}."
            )
            continue
        if new_state is None:
            changes.append(f"Claim {claim_id}: no recorded state in the current audit.")
            continue
        if old_state == new_state:
            continue
        details = [
            f"{field} '{old_state.get(field)}' -> '{new_state.get(field)}'"
            for field in ("evidence", "scope", "disposition", "maturity")
            if old_state.get(field) != new_state.get(field)
        ]
        if details:
            changes.append(f"Claim {claim_id}: " + "; ".join(details) + ".")
    return changes


# ---------------------------------------------------------------------------
# Reporting


def _render_monitor_report(
    audit: Mapping[str, Any],
    verification: Mapping[str, Any],
    monitor_info: Mapping[str, Any],
) -> str:
    """Call the report renderer with verification/monitor kwargs when supported."""
    try:
        parameters = inspect.signature(render_report).parameters
    except (TypeError, ValueError):
        parameters = {}
    accepts_any = any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    )
    kwargs: dict[str, Any] = {}
    if accepts_any or "verification" in parameters:
        kwargs["verification"] = verification
    if accepts_any or "monitor_info" in parameters:
        kwargs["monitor_info"] = monitor_info
    return render_report(audit, **kwargs)


# ---------------------------------------------------------------------------
# Result builders


def _round_inference_info(
    inference: Mapping[str, Any], strategy: str
) -> dict[str, Any]:
    return {
        "method": inference["method"],
        "confidence": inference["confidence"],
        "requires_confirmation": inference["requires_confirmation"],
        "assumptions": list(inference.get("assumptions", [])),
        "warnings": list(inference.get("warnings", [])),
        "summary": inference["summary"],
        "strategy": strategy,
    }


def _candidate_lines(rounds: Sequence[Mapping[str, Any]]) -> list[str]:
    lines: list[str] = []
    for round_item in rounds:
        paths = ", ".join(round_item["paths"])
        lines.append(
            f"  {round_item['id']}: {round_item['title']} [{paths}] "
            f"({round_item['source'].get('kind')}: {round_item['source'].get('ref')})"
        )
    return lines


def _finished_result(
    *,
    status: str,
    exit_code: int,
    run_id: str,
    run_dir: Path,
    report_path: Path,
    audit: Mapping[str, Any],
    snapshot_info: Mapping[str, Any],
    verification: Mapping[str, Any],
    monitor_info: Mapping[str, Any],
    inference: Mapping[str, Any],
    merged_rounds: Sequence[Mapping[str, Any]],
    messages: list[str],
    latest_report: str,
) -> dict[str, Any]:
    return {
        "status": status,
        "exit_code": exit_code,
        "run_id": run_id,
        "run_dir": str(run_dir),
        "report": str(report_path),
        "audit": dict(audit),
        "snapshot": dict(snapshot_info),
        "verification": dict(verification),
        "monitor_info": dict(monitor_info),
        "latest_report": latest_report,
        "rounds": {**inference, "rounds": [dict(item) for item in merged_rounds]},
        "messages": messages,
    }


def _empty_result(
    *,
    status: str,
    exit_code: int,
    inference: Mapping[str, Any],
    messages: list[str],
    monitor_info: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "status": status,
        "exit_code": exit_code,
        "run_id": None,
        "run_dir": None,
        "report": None,
        "audit": None,
        "snapshot": None,
        "verification": None,
        "monitor_info": monitor_info,
        "latest_report": None,
        "rounds": inference,
        "messages": messages,
    }


def _needs_confirmation_response(
    inference: Mapping[str, Any],
    round_inference: Mapping[str, Any],
    *,
    dry_run: bool,
    check_only: bool,
    generated_at: str,
    agent_name: str | None,
    runner_present: bool,
    extra_messages: Sequence[str] = (),
) -> dict[str, Any]:
    messages = [
        f"Round inference ({inference['method']}, {inference['confidence']} "
        "confidence) needs confirmation before an audit will run.",
        inference["summary"],
        "Candidate rounds:",
        *_candidate_lines(inference["rounds"]),
    ]
    for warning in inference.get("warnings", []):
        messages.append(f"Warning: {warning}")
    messages.extend(extra_messages)
    messages.extend(
        [
            "No audit was run; no state, run directory or report was written.",
            "Rerun with --accept-inferred (accept_inferred=True) to use these "
            "inferred rounds, or pass an explicit rounds file with --rounds-file.",
        ]
    )
    monitor_info = {
        "monitor_version": MONITOR_VERSION,
        "dry_run": bool(dry_run),
        "check_only": bool(check_only),
        "generated_at": generated_at,
        "round_inference": dict(round_inference),
        "requires_confirmation": True,
        "agent": agent_name or ("custom runner" if runner_present else None),
    }
    return _empty_result(
        status="needs_confirmation",
        exit_code=2,
        inference=inference,
        messages=messages,
        monitor_info=monitor_info,
    )


# ---------------------------------------------------------------------------
# Public entry point


def run_monitor(
    project_root: str | Path,
    *,
    runner: Sequence[str] | None = None,
    agent_name: str | None = None,
    state_dir: str | Path | None = None,
    rounds_file: str | Path | None = None,
    accept_inferred: bool = False,
    title: str | None = None,
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
    timeout: int = 1800,
    check_only: bool = False,
    force: bool = False,
    dry_run: bool = False,
    scope_callback: Callable[[dict[str, Any]], None] | None = None,
    now: Any = None,
    strategy: str = "auto",
    deduplicate: bool = True,
    goals: Sequence[Mapping[str, Any]] | None = None,
    max_rounds: int = DEFAULT_MAX_ROUNDS,
    scope_profile: str = "auto",
    scope_max_file_bytes: int | None = None,
    scope_budget_bytes: int | None = None,
    strict_impact: bool = False,
    verify_history: bool = False,
    reaudit_risky_docs: bool = False,
    allow_historical_model_access: bool | None = None,
    allow_sensitive_history: bool | None = None,
) -> dict[str, Any]:
    """Infer, audit (or reuse/check) and report on a research project.

    See the module docstring for the full contract, state layout, exit codes
    and the confirmation rule.  ``strategy`` is passed to
    :func:`roundweft.discovery.infer_rounds`; a declared ``rounds_file`` always
    wins, and the default ``"auto"`` prefers git history with at least two
    commits over round-like paths.  ``now`` fixes timestamps (and the mtime
    reference) for deterministic runs.  ``goals`` is an optional
    researcher-owned goal list; passing it on a later run is compared with the
    prior audit and triggers a full re-audit if it changed.  Omitting it keeps
    the prior goals.  ``scope_profile`` controls material selection
    (``auto``, ``full`` or ``research``); ``strict_impact`` disables the safe
    reuse of an audit when only unmonitored documentation or line-ending
    changes occurred.  ``verify_history`` verifies all retained historical
    snapshots before starting.  ``reaudit_risky_docs`` keeps the cheap reuse
    default for ordinary documentation edits but forces a full audit when
    unmapped documentation changes contain high-severity review terms from
    :mod:`roundweft.signals`; those signals are always disclosed in the
    change-impact record.

    Per-round historical evidence is verified locally by default.  Only an
    external audit that would receive historical Git views needs
    ``allow_historical_model_access`` (explicit bool, or the
    ``ROUNDWEFT_ALLOW_HISTORICAL_MODEL_ACCESS`` environment variable); if the
    sensitive-content scan flags a file or cannot scan it fully,
    ``allow_sensitive_history`` (or ``ROUNDWEFT_ALLOW_SENSITIVE_HISTORY``) is
    also required.  Reuse, check-only, Basic and dry-run runs never need either
    authorization: they do not send historical files to an external model.
    Before an authorized audit calls the runner, the monitor records the
    material scope, file counts, bytes, material categories and masked scan
    summary in ``history-privacy.json`` and includes the preflight in
    ``messages``.  A denied run raises :class:`MonitorError` before invoking
    the auditor and does not change ``state.json``; a failed run directory may
    remain for diagnosis.
    """
    root = _validate_root(project_root)
    clock = _parse_clock(now)
    generated_at = _iso(clock or datetime.now(timezone.utc))
    runner_command = _normalize_runner(runner)
    agent_label_input = _validate_agent_name(agent_name)
    title_input = _validate_title(title)
    timeout_value = _validate_timeout(timeout)
    include_patterns = _normalize_patterns(include, "include")
    exclude_patterns = _normalize_patterns(exclude, "exclude")
    if dry_run and check_only:
        raise MonitorError("dry_run cannot be combined with check_only")
    if dry_run and verify_history:
        raise MonitorError("dry_run cannot be combined with verify_history")
    if not isinstance(accept_inferred, bool):
        raise MonitorError("accept_inferred must be a boolean")
    if not isinstance(force, bool):
        raise MonitorError("force must be a boolean")
    if not isinstance(check_only, bool):
        raise MonitorError("check_only must be a boolean")
    if not isinstance(dry_run, bool):
        raise MonitorError("dry_run must be a boolean")
    if not isinstance(deduplicate, bool):
        raise MonitorError("deduplicate must be a boolean")
    try:
        scope_profile_value = normalize_profile(scope_profile)
        validate_limits(scope_max_file_bytes, scope_budget_bytes)
    except MaterialScopeError as error:
        raise MonitorError(str(error)) from error
    if not isinstance(strict_impact, bool):
        raise MonitorError("strict_impact must be a boolean")
    if not isinstance(verify_history, bool):
        raise MonitorError("verify_history must be a boolean")
    if not isinstance(reaudit_risky_docs, bool):
        raise MonitorError("reaudit_risky_docs must be a boolean")
    if reaudit_risky_docs and dry_run:
        raise MonitorError("reaudit_risky_docs cannot be combined with dry_run")
    if reaudit_risky_docs and check_only:
        raise MonitorError("reaudit_risky_docs cannot be combined with check_only")
    allow_historical_model_access_value, historical_access_source = (
        _resolve_access_flag(
            allow_historical_model_access,
            ENV_ALLOW_HISTORICAL_MODEL_ACCESS,
            "allow_historical_model_access",
        )
    )
    allow_sensitive_history_value, sensitive_access_source = _resolve_access_flag(
        allow_sensitive_history,
        ENV_ALLOW_SENSITIVE_HISTORY,
        "allow_sensitive_history",
    )
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int) or max_rounds < 1:
        raise MonitorError("max_rounds must be a positive integer")
    goals_input = _normalize_monitor_goals(goals)

    state_path, rel_state = _resolve_state_dir(root, state_dir)
    state_exclude_patterns = list(DEFAULT_EXCLUDE_PATTERNS)
    if rel_state and rel_state not in (DEFAULT_STATE_DIRNAME,):
        state_exclude_patterns.append(rel_state + "/**")
    state_exclude_patterns = list(dict.fromkeys(state_exclude_patterns))
    pack_excludes = list(dict.fromkeys(exclude_patterns + state_exclude_patterns))
    discovery_excludes = [rel_state] if rel_state else []

    inference = infer_rounds(
        root,
        rounds_file=rounds_file,
        accept_inferred=accept_inferred,
        now=clock,
        max_rounds=max_rounds,
        strategy=strategy,
        exclude_paths=discovery_excludes,
    )
    round_inference = _round_inference_info(inference, strategy)

    # ------------------------------------------------------------------
    # State and timeline integrity.
    messages: list[str] = []
    state = _load_state(state_path)
    is_first_run = state is None
    previous_run_entry: Mapping[str, Any] | None = None
    previous_audit_data: dict[str, Any] | None = None
    stored_preferred: str | None = None
    previous_agent_label: str | None = None
    if state is not None:
        stored_root = state["project"]["root"]
        if Path(stored_root).resolve() != root:
            raise MonitorError(
                f"state directory {state_path} belongs to a different project root "
                f"({stored_root}); use a fresh --state-dir for {root}"
            )
        project_id = state["project"]["id"]
        title = state["project"]["title"]
        envelope_id = state["envelope"]["id"]
        if title_input is not None and title_input != title:
            messages.append(
                f"Warning: state.json already records title '{title}'; keeping it "
                f"instead of '{title_input}'."
            )
        stored_rounds = state["rounds"]
        _verify_prefix(stored_rounds, inference["rounds"])
        new_round_ids = [
            item["id"] for item in inference["rounds"][len(stored_rounds):]
        ]
        merged_rounds = _merge_rounds(stored_rounds, inference["rounds"])
        last_audit = state["last_audit"]
        audit_file = _resolve_state_member(
            state_path, last_audit["audit"], "last audit"
        )
        if not audit_file.is_file():
            raise MonitorError(
                f"state.json references the last audit at {last_audit['audit']}, "
                "but that file is missing. Roundweft will not silently relabel prior "
                "rounds: restore the audit, or start a new timeline with a fresh "
                "--state-dir <path>."
            )
        try:
            audit_data = json.loads(audit_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as error:
            raise MonitorError(
                f"could not read the prior audit at {audit_file}: {error}"
            ) from error
        if not isinstance(audit_data, dict):
            raise MonitorError(f"the prior audit at {audit_file} is not a JSON object")
        audit_errors = validate_dataset(audit_data)
        if audit_errors:
            raise MonitorError(
                "the prior audit is not valid: " + "; ".join(audit_errors)
            )
        previous_audit_data = audit_data
        previous_run_entry = state["runs"][-1]
        stored_preferred = state.get("preferred_agent")
        previous_agent_label = previous_run_entry.get("agent")
    else:
        title = title_input or root.name or "project"
        project_id = _derive_project_id(title, root)
        envelope_id = _derive_envelope_id(project_id, root)
        new_round_ids = [item["id"] for item in inference["rounds"]]
        merged_rounds = [dict(item) for item in inference["rounds"]]
        last_audit = None

    base_required = _cited_audit_paths(previous_audit_data)
    if scope_profile_value == "full":
        runtime_required = base_required
    else:
        try:
            pre_scope = scan_scope(
                root,
                include=include_patterns,
                exclude=pack_excludes,
                profile=scope_profile_value,
                max_file_bytes=scope_max_file_bytes,
                budget_bytes=scope_budget_bytes,
                required_paths=base_required,
            )
        except (MaterialScopeError, OSError, ValueError) as error:
            raise MonitorError(f"could not plan the material scope: {error}") from error
        runtime_required, unresolved_rounds = _required_scope_paths(
            root,
            previous_audit_data,
            merged_rounds,
            pre_scope,
        )
        if unresolved_rounds:
            messages.append(
                "Warning: round(s) "
                + ", ".join(unresolved_rounds)
                + " have no selectable source file under the current scope; "
                "they may need --include or a different scope."
            )

    planned_scope = None
    if dry_run or scope_callback is not None:
        try:
            planned_scope = scan_scope(
                root, include=include_patterns, exclude=pack_excludes,
                profile=scope_profile_value, max_file_bytes=scope_max_file_bytes,
                budget_bytes=scope_budget_bytes, required_paths=runtime_required,
            )
        except (MaterialScopeError, OSError, ValueError) as error:
            raise MonitorError(f"could not preview the material scope: {error}") from error
        if scope_callback is not None:
            scope_callback(planned_scope)

    # A dry run can read prior citations, but must never write state.
    if dry_run and inference["requires_confirmation"]:
        return _needs_confirmation_response(
            inference,
            round_inference,
            dry_run=True,
            check_only=False,
            generated_at=generated_at,
            agent_name=agent_label_input,
            runner_present=runner_command is not None,
        )

    # ------------------------------------------------------------------
    if dry_run:
        goals_summary = {
            "declared": len(goals_input) if goals_input is not None else 0,
            "provided": goals_input is not None,
        }
        messages += [
            f"Dry run: inferred {len(inference['rounds'])} round(s) with method "
            f"'{inference['method']}' ({inference['confidence']} confidence).",
            inference["summary"],
            "Candidate rounds:",
            *_candidate_lines(inference["rounds"]),
        ]
        for warning in inference.get("warnings", []):
            messages.append(f"Warning: {warning}")
        for assumption in inference.get("assumptions", []):
            messages.append(f"Assumption: {assumption}")
        messages.append(
            "Dry run: no state, run directory, audit or report was written."
        )
        monitor_info = {
            "monitor_version": MONITOR_VERSION,
            "generated_at": generated_at,
            "dry_run": True,
            "check_only": False,
            "reused_audit": False,
            "force_audit": False,
            "is_first_run": None,
            "round_inference": round_inference,
            "new_round_ids": [],
            "changed_files": [],
            "removed_files": [],
            "affected_round_ids": [],
            "changes_since_previous": None,
            "previous_run": None,
            "agent": agent_label_input or ("custom runner" if runner_command else None),
            "snapshot": None,
            "planned_scope": planned_scope,
            "goals": goals_summary,
        }
        return _empty_result(
            status="dry_run",
            exit_code=0,
            inference=inference,
            messages=messages,
            monitor_info=monitor_info,
        )

    # ------------------------------------------------------------------
    if state is None:
        monitoring_goals = deepcopy(goals_input) if goals_input is not None else []
        goals_changed = False
    else:
        prior_goals = (
            deepcopy(previous_audit_data.get("goals", []))
            if previous_audit_data is not None
            else []
        )
        if goals_input is None:
            monitoring_goals = prior_goals
            goals_changed = False
        else:
            monitoring_goals = deepcopy(goals_input)
            goals_changed = monitoring_goals != prior_goals
    if check_only and goals_changed:
        raise MonitorError(
            "check_only does not change research goals; rerun without --check-only "
            "and with the new --goals-file to audit the changed goal set."
        )
    if verify_history and state is not None:
        from .storage import StorageError, verify_state as verify_history_state

        try:
            history_report = verify_history_state(root, state_path)
        except StorageError as error:
            raise MonitorError(
                f"could not verify historical state before this run: {error}"
            ) from error
        if not history_report.get("ok"):
            details = list(history_report.get("errors", []))[:6]
            raise MonitorError(
                "historical state verification failed before this run: "
                + ("; ".join(str(item) for item in details) or "unknown error")
                + ". Run `roundweft storage <project> --verify` for the full report "
                "and repair or restore the affected run before continuing."
            )
        summary = history_report.get("summary", {})
        messages.append(
            "History verification: "
            f"{summary.get('snapshots_retained', 0)} retained snapshot(s), "
            f"{summary.get('snapshots_pruned_metadata_only', 0)} pruned metadata-only "
            f"snapshot(s), {summary.get('audits_valid', 0)} valid audit(s)."
        )

    # Timeline integrity is checked above even for low-confidence inference, so
    # a rewritten/removed history is reported as an error rather than merely
    # asking for confirmation.  Confirmation itself still writes nothing.
    if inference["requires_confirmation"]:
        return _needs_confirmation_response(
            inference,
            round_inference,
            dry_run=False,
            check_only=bool(check_only),
            generated_at=generated_at,
            agent_name=agent_label_input,
            runner_present=runner_command is not None,
            extra_messages=messages,
        )

    if (
        state is None
        and runner_command is None
        and not check_only
        and not dry_run
    ):
        raise AuditorRequiredError(
            "an external auditor runner is required for the first audit. Pass "
            "runner=[...] / configure an agent on the CLI."
        )

    if check_only and (state is None or last_audit is None):
        raise MonitorError(
            "check_only requires an existing prior audit; run `roundweft monitor "
            "<project>` (without --check-only) first"
        )
    if check_only:
        audit_ids = list(last_audit["round_ids"])
        current_ids = [item["id"] for item in merged_rounds]
        if current_ids != audit_ids:
            extra = [round_id for round_id in current_ids if round_id not in audit_ids]
            if extra or len(current_ids) > len(audit_ids):
                raise MonitorError(
                    "check_only cannot audit new round(s) "
                    f"{', '.join(extra) if extra else '(renumbered)'}: the last audit "
                    f"covers {len(audit_ids)} round(s) but {len(current_ids)} are "
                    "inferred now. Run a normal monitor run (without --check-only) "
                    "so the new rounds are audited first."
                )
            raise MonitorError(
                "the inferred round set no longer matches the last audit. Roundweft "
                "will not silently relabel prior rounds: start a new timeline with "
                "a fresh --state-dir <path>."
            )

    # ------------------------------------------------------------------
    # Pack the current snapshot outside the project, then reconcile rounds.
    staging_parent = (
        _staging_parent(root, state_path) if deduplicate else None
    )
    try:
        temp_root = Path(
            tempfile.mkdtemp(
                prefix=".roundweft-monitor-",
                dir=str(staging_parent) if staging_parent is not None else None,
            )
        )
    except OSError:
        # A read-only parent or unusual file system must not prevent monitoring;
        # cross-volume staging simply falls back to copies in pack_project.
        temp_root = Path(tempfile.mkdtemp(prefix="roundweft-monitor-"))
    temp_snapshot = temp_root / "snapshot"
    try:
        try:
            raw_manifest = pack_project(
                root,
                temp_snapshot,
                include=include_patterns,
                exclude=pack_excludes,
                case_id=project_id,
                object_store=(state_path / "objects") if deduplicate else None,
                profile=scope_profile_value,
                max_file_bytes=scope_max_file_bytes,
                budget_bytes=scope_budget_bytes,
                required_paths=runtime_required,
            )
            manifest = verify_pack(temp_snapshot, require_files=True)
        except PackError as error:
            raise MonitorError(f"could not snapshot the project: {error}") from error
        manifest_files = _manifest_file_map(manifest)
        manifest_paths = sorted(manifest_files)
        if planned_scope is not None and sorted(planned_scope["included_files"]) != manifest_paths:
            raise MonitorError("Snapshot selection changed after preflight. Review the scope again.")
        if not manifest_paths:
            raise MonitorError(
                "the snapshot contains no files, so there is nothing to audit. "
                "Check --include/--exclude; the state directory and .git are always "
                "excluded."
            )
        dedup_info = manifest.get("dedup")
        if isinstance(dedup_info, Mapping):
            messages.append(
                "Snapshot storage: "
                f"{dedup_info.get('objects_new', 0)} new object(s), "
                f"{dedup_info.get('objects_reused', 0)} reused, "
                f"{dedup_info.get('files_linked', 0)} linked, "
                f"{dedup_info.get('files_copied', 0)} copied"
                + (
                    " (hardlink fallback: "
                    + str(dedup_info.get("fallback_reason") or "copy")
                    + ")"
                    if dedup_info.get("fallback")
                    else ""
                )
                + "."
            )
        material_scope_info = manifest.get("material_scope")
        if isinstance(material_scope_info, Mapping):
            messages.append(
                "Material scope: "
                f"{material_scope_info.get('profile_used', '?')} "
                f"(requested {material_scope_info.get('profile_requested', '?')}); "
                f"selected {material_scope_info.get('selected_files', 0)} of "
                f"{material_scope_info.get('candidate_files', 0)} candidate file(s), "
                f"{material_scope_info.get('selected_bytes', 0)} byte(s) selected; "
                f"{material_scope_info.get('indexed_count', 0)} indexed-only file(s), "
                f"{material_scope_info.get('indexed_bytes', 0)} byte(s)."
            )
        merged_rounds = _reconcile_rounds(merged_rounds, manifest_paths)
        sources = _round_sources(merged_rounds)
        round_ids = [item["id"] for item in merged_rounds]
        current_fingerprint = _fingerprint_from_manifest(manifest)

        previous_manifest_files: dict[str, str] | None = None
        if previous_run_entry is not None:
            previous_run_dir = _resolve_state_member(
                state_path, previous_run_entry["run_dir"], "previous run"
            )
            previous_manifest = _read_manifest(previous_run_dir / "snapshot")
            if previous_manifest is not None:
                try:
                    previous_manifest_files = _manifest_file_map(previous_manifest)
                except MonitorError:
                    previous_manifest_files = None

        last_audit_files: dict[str, str] | None = None
        last_audit_manifest_error: str | None = None
        baseline_run_dir: Path | None = None
        if last_audit is not None:
            baseline_run_dir = _resolve_state_member(
                state_path, f"runs/{last_audit['run_id']}", "baseline run"
            )
            baseline_manifest = _read_manifest(baseline_run_dir / "snapshot")
            if baseline_manifest is None:
                last_audit_manifest_error = (
                    f"the snapshot for the last audit (run {last_audit['run_id']}) "
                    "is missing or unreadable"
                )
            else:
                try:
                    last_audit_files = _manifest_file_map(baseline_manifest)
                except MonitorError as error:
                    last_audit_manifest_error = (
                        f"the snapshot manifest for run {last_audit['run_id']} is "
                        f"invalid: {error}"
                    )

        impact_result: dict[str, Any] | None = None
        if (
            last_audit is not None
            and last_audit_files is not None
            and previous_audit_data is not None
        ):
            previous_round_ids_for_impact = [
                item["id"]
                for item in previous_audit_data.get("rounds", [])
                if isinstance(item, Mapping) and isinstance(item.get("id"), str)
            ]
            old_snapshot_files = (
                baseline_run_dir / "snapshot" / "files"
                if baseline_run_dir is not None
                else None
            )
            try:
                impact_result = analyze_change_impact(
                    last_audit_files,
                    manifest_files,
                    previous_audit_data,
                    previous_round_ids=previous_round_ids_for_impact,
                    current_round_ids=round_ids,
                    previous_round_sources=last_audit.get("round_sources") or [],
                    current_round_sources=sources,
                    goals_changed=bool(goals_changed),
                    force=bool(force),
                    strict=bool(
                        strict_impact
                        and bool(
                            _diff_manifests(last_audit_files, manifest_files)[
                                "changed_files"
                            ]
                        )
                    ),
                    old_snapshot_root=(
                        old_snapshot_files
                        if old_snapshot_files is not None and old_snapshot_files.is_dir()
                        else None
                    ),
                    project_root=root,
                )
            except ImpactError as error:
                raise MonitorError(f"could not analyze changes: {error}") from error

            documentation_signals: list[dict[str, Any]] = []
            try:
                documentation_signals = analyze_documentation_changes(
                    impact_result.get("ignored_changes", []),
                    old_snapshot_root=(
                        old_snapshot_files
                        if old_snapshot_files is not None
                        and old_snapshot_files.is_dir()
                        else None
                    ),
                    project_root=root,
                )
            except (OSError, ValueError) as error:
                raise MonitorError(
                    f"could not check changed documentation for risk terms: {error}"
                ) from error
            _attach_documentation_signals(
                impact_result,
                documentation_signals,
                reaudit_risky_docs=bool(reaudit_risky_docs),
                round_ids=round_ids,
            )

        incremental_audit = False
        incremental_reused_round_ids: list[str] = []
        baseline_files: dict[str, str]
        if check_only:
            baseline_run = last_audit["run_id"]
            if last_audit_files is None:
                raise MonitorError(
                    f"cannot run check_only: "
                    f"{last_audit_manifest_error or 'the last audit snapshot is unavailable'}. "
                    "Run a normal monitor run to create a fresh audited baseline."
                )
            baseline_files = last_audit_files
            mode = "check"
        elif last_audit is None:
            baseline_run = ""
            baseline_files = manifest_files
            mode = "audit"
        else:
            baseline_run = last_audit["run_id"]
            baseline_sources = last_audit["round_sources"]
            if impact_result is not None:
                decision = impact_result.get("mode")
                if decision == "reuse":
                    mode = "reuse"
                    baseline_files = manifest_files
                elif decision == "incremental":
                    mode = "audit"
                    baseline_files = manifest_files
                    incremental_audit = True
                    incremental_reused_round_ids = [
                        str(round_id)
                        for round_id in impact_result.get("reused_round_ids", [])
                    ]
                else:
                    mode = "audit"
                    baseline_files = manifest_files
            else:
                unchanged = (
                    current_fingerprint == last_audit["snapshot"]["fingerprint"]
                    and _source_identity(sources) == _source_identity(baseline_sources)
                    and not force
                    and not goals_changed
                )
                mode = "reuse" if unchanged else "audit"
                baseline_files = manifest_files

        if mode == "audit" and runner_command is None:
            raise AuditorRequiredError(
                "an external auditor runner is required for this run "
                f"({len(new_round_ids)} new round(s), changed files, changed round "
                "sources, changed goals, or --force). Pass runner=[...] / configure an agent on the "
                "CLI, or rerun without changes to reuse the previous audit."
            )

        # Run-directory allocation happens only after all preflight checks pass.
        run_index, run_id, run_dir = _allocate_run(state_path, state)
        try:
            protect_local_state(state_path)
            run_dir.mkdir(parents=True, exist_ok=False)
        except OSError as error:
            raise MonitorError(f"could not create run directory {run_dir}: {error}") from error
        final_snapshot = run_dir / "snapshot"
        try:
            shutil.move(str(temp_snapshot), str(final_snapshot))
        except OSError as error:
            shutil.rmtree(run_dir, ignore_errors=True)
            raise MonitorError(
                f"could not move the new snapshot into {final_snapshot}: {error}"
            ) from error

        snapshot_info = _snapshot_info(manifest, final_snapshot, generated_at)

        # Per-round historical evidence: materialise selected material at each
        # Git round's commit so the auditor and L2/L3 verification can work
        # against the version the round actually produced.  Rounds whose
        # source is not a resolvable Git commit are recorded as unavailable;
        # the current snapshot is never substituted for them.
        try:
            round_evidence = build_round_evidence(
                root,
                merged_rounds,
                manifest_paths,
                run_dir / "round-evidence",
                project_id=project_id,
                envelope_id=envelope_id,
                envelope_version=1,
                snapshot_fingerprint=snapshot_info["fingerprint"],
            )
        except (RoundEvidenceError, OSError) as error:
            raise MonitorError(
                "could not prepare per-round historical evidence: "
                f"{error}. The run was not audited and no state was changed."
            ) from error
        evidence_identity_errors = validate_round_evidence_identity(
            round_evidence,
            project_id=project_id,
            envelope_id=envelope_id,
            envelope_version=1,
            snapshot_fingerprint=snapshot_info["fingerprint"],
            manifest_files=manifest_paths,
            round_ids=round_ids,
        )
        if evidence_identity_errors:
            raise MonitorError(
                "per-round historical evidence failed identity validation: "
                + "; ".join(evidence_identity_errors)
            )
        evidence_file_errors = verify_round_evidence_files(round_evidence)
        if evidence_file_errors:
            raise MonitorError(
                "per-round historical evidence failed integrity validation: "
                + "; ".join(evidence_file_errors)
            )
        round_scopes = round_scope_map(round_evidence, round_ids)
        round_evidence_summary: dict[str, Any] = {
            "index": str((run_dir / "round-evidence" / "index.json").resolve()),
            "round_evidence_version": round_evidence.get("round_evidence_version"),
            "selected_file_count": round_evidence.get("selected_file_count"),
            "rounds": {},
            "historical_round_ids": [],
            "historical_unavailable_round_ids": [],
            "current_snapshot_fallback_round_ids": [],
            "limitations": list(round_evidence.get("limitations") or []),
        }
        for rid in round_ids:
            entry = round_evidence.get("rounds", {}).get(rid, {})
            if not isinstance(entry, Mapping):
                entry = {}
            scope = round_scopes.get(rid, "current_snapshot_fallback")
            round_evidence_summary["rounds"][rid] = {
                "scope": scope,
                "available": bool(entry.get("available")),
                "reason": entry.get("reason"),
                "ref": entry.get("ref"),
                "files_root": entry.get("files_root"),
                "manifest": entry.get("manifest"),
                "file_count": entry.get("file_count", 0),
            }
            if scope == "historical_round":
                round_evidence_summary["historical_round_ids"].append(rid)
            elif scope == "historical_unavailable":
                round_evidence_summary["historical_unavailable_round_ids"].append(
                    rid
                )
            else:
                round_evidence_summary[
                    "current_snapshot_fallback_round_ids"
                ].append(rid)
        messages.append(
            "Historical round evidence: "
            f"{len(round_evidence_summary['historical_round_ids'])} of "
            f"{len(round_ids)} round(s) bound to their own Git commit version"
            + (
                f" (rounds {', '.join(round_evidence_summary['historical_round_ids'])})"
                if round_evidence_summary["historical_round_ids"]
                else ""
            )
            + "."
        )
        if round_evidence_summary["historical_unavailable_round_ids"]:
            messages.append(
                "Warning: historical evidence is unavailable for round(s) "
                + ", ".join(
                    round_evidence_summary["historical_unavailable_round_ids"]
                )
                + "; they will be reported as unverifiable, not checked against "
                "the current snapshot."
            )
        if round_evidence_summary["current_snapshot_fallback_round_ids"]:
            messages.append(
                "Note: round(s) "
                + ", ".join(
                    round_evidence_summary["current_snapshot_fallback_round_ids"]
                )
                + " have no Git-bound historical version; their checks use the "
                "current snapshot as an explicit fallback scope."
            )

        # ------------------------------------------------------------------
        # Historical evidence disclosure preflight and authorization gate.
        # Local L2/L3 verification always uses the full historical views; the
        # gate applies only when an external auditor would receive them.  An
        # incremental audit sends only the new rounds' views, so only those
        # rounds are in scope here.
        target_round_ids = (
            list(new_round_ids) if incremental_audit else list(round_ids)
        )
        history_scope = summarize_history_scope(
            round_evidence, round_ids=target_round_ids
        )
        privacy_scan = scan_round_evidence(
            round_evidence, round_ids=target_round_ids
        )
        available_target_round_ids = list(
            history_scope.get("available_round_ids") or []
        )
        findings_count = len(privacy_scan.get("findings") or [])
        historical_access_required = (
            mode == "audit" and bool(available_target_round_ids)
        )
        incomplete_scan = any(
            privacy_scan.get(key)
            for key in ("skipped_binary_files", "truncated_files", "unreadable_files")
        ) or bool(set(available_target_round_ids).intersection(privacy_scan.get("skipped_rounds", [])))
        sensitive_access_required = historical_access_required and (
            findings_count > 0 or incomplete_scan
        )
        denied_reason: str | None = None
        if historical_access_required and not allow_historical_model_access_value:
            denied_reason = "historical_model_access_not_authorized"
        elif sensitive_access_required and not allow_sensitive_history_value:
            denied_reason = "sensitive_history_not_authorized"
        if not historical_access_required:
            gate_status = "not_required"
        elif denied_reason is not None:
            gate_status = "denied"
        else:
            gate_status = "allowed"
        authorization = {
            "allow_historical_model_access": allow_historical_model_access_value,
            "allow_sensitive_history": allow_sensitive_history_value,
            "historical_access_source": historical_access_source,
            "sensitive_access_source": sensitive_access_source,
            "historical_access_required": historical_access_required,
            "sensitive_access_required": sensitive_access_required,
            "gate_status": gate_status,
            "denied_reason": denied_reason,
        }
        gate = {
            "status": gate_status,
            "reason": (
                "no external audit with available historical views"
                if not historical_access_required
                else (
                    "historical model access authorized"
                    if gate_status == "allowed"
                    else denied_reason
                )
            ),
            "historical_access_required": historical_access_required,
            "sensitive_access_required": sensitive_access_required,
            "denied_reason": denied_reason,
        }

        preflight_messages: list[str] = []
        if (
            mode == "audit"
            and available_target_round_ids
            and gate_status == "allowed"
        ):
            scope_text = format_scope_summary(history_scope)
            if incremental_audit:
                intro = (
                    "Historical evidence preflight (incremental): external model "
                    "access is authorized only for the new historical round(s); "
                    "previous rounds are reused from the prior audit and their "
                    "historical files are not sent. Scope: "
                )
            else:
                intro = (
                    "Historical evidence preflight: external model access is "
                    "authorized for the historical round(s) that will be sent "
                    "to the external auditor. Scope: "
                )
            preflight_messages.append(
                intro
                + scope_text
                + ". The external auditor will receive the original historical "
                "content of these files (not redacted) in addition to the "
                "current snapshot."
            )
            scan_text = format_scan_summary(privacy_scan, path_limit=10)
            if findings_count or incomplete_scan:
                preflight_messages.append(
                    "Sensitive history scan: "
                    + scan_text
                    + ". External model access to flagged or incompletely scanned historical files "
                    "is authorized by --allow-historical-model-access and "
                    "--allow-sensitive-history; the full original files will be sent."
                )
            else:
                preflight_messages.append(
                    "Sensitive history scan: "
                    + scan_text
                    + ". No sensitive-content patterns were detected in the "
                    "scanned historical text files (pattern-based, not exhaustive); "
                    "the full original historical files will still be sent."
                )

        history_privacy_summary = {
            "privacy_version": HISTORY_PRIVACY_VERSION,
            "artifact": "history-privacy.json",
            "model_audience": mode == "audit",
            "incremental_audit": bool(incremental_audit),
            "target_round_ids": list(target_round_ids),
            "historical_round_ids": list(available_target_round_ids),
            "scope": history_scope,
            "scan": privacy_scan,
            "authorization": authorization,
            "gate": gate,
            "preflight_messages": list(preflight_messages),
        }
        history_privacy_artifact = {
            "privacy_version": HISTORY_PRIVACY_VERSION,
            "kind": "history_privacy",
            "run_id": run_id,
            "generated_at": generated_at,
            "mode": mode,
            "model_audience": mode == "audit",
            "incremental_audit": bool(incremental_audit),
            "target_round_ids": list(target_round_ids),
            "historical_round_ids": list(available_target_round_ids),
            "scope": history_scope,
            "scan": privacy_scan,
            "authorization": authorization,
            "gate": gate,
            "preflight_messages": list(preflight_messages),
            "note": (
                "Preflight record for historical Git evidence. The external "
                "auditor receives the normal round-evidence views; this file "
                "is not sent to the model. Matched values are masked and no "
                "raw secret, email or PII text is stored here. Local L2/L3 "
                "verification always uses the full historical views, with or "
                "without disclosure authorization."
            ),
        }
        _write_new_json(run_dir / "history-privacy.json", history_privacy_artifact)

        # A first-run denial must not leave an orphan run directory behind: no
        # state.json exists yet, and the next run would otherwise be refused as
        # a corrupt state directory instead of being able to apply the flag the
        # error tells the user to pass.  With an existing timeline the denied
        # run directory is kept for diagnosis (state.json is still untouched).
        denied_artifact_retained = denied_reason is None or state is not None
        if denied_reason is not None and state is None:
            shutil.rmtree(run_dir, ignore_errors=True)
            try:
                if run_dir.parent.is_dir() and not any(run_dir.parent.iterdir()):
                    run_dir.parent.rmdir()
            except OSError:
                pass
        denied_record_hint = (
            f"the preflight record is at {run_dir / 'history-privacy.json'}."
            if denied_artifact_retained
            else "no state or run artifacts were kept for this first-run denial."
        )

        if denied_reason == "historical_model_access_not_authorized":
            scope_text = format_scope_summary(history_scope)
            parts = [
                "Historical evidence is available for the rounds that would be "
                "sent to the external model: " + scope_text + ".",
                "External model reading of original historical content requires "
                "explicit authorization: rerun with --allow-historical-model-access "
                f"(or set {ENV_ALLOW_HISTORICAL_MODEL_ACCESS}=1).",
            ]
            if findings_count or incomplete_scan:
                scan_text = format_scan_summary(privacy_scan, path_limit=10)
                if allow_sensitive_history_value:
                    parts.append(
                        "The sensitive-content scan found "
                        + scan_text
                        + "; --allow-sensitive-history is already enabled for when "
                        "general historical access is granted."
                    )
                else:
                    parts.append(
                        "The sensitive-content scan found "
                        + scan_text
                        + "; sending flagged or incompletely scanned history also requires "
                        "--allow-sensitive-history (or set "
                        f"{ENV_ALLOW_SENSITIVE_HISTORY}=1)."
                    )
            parts.append(
                "For local-only historical verification without an external model, "
                "use --basic. The auditor was not invoked and state.json was not "
                "changed; " + denied_record_hint
            )
            raise MonitorError(" ".join(parts))
        if denied_reason == "sensitive_history_not_authorized":
            record_hint = (
                f"masked previews are in {run_dir / 'history-privacy.json'}"
                if denied_artifact_retained
                else "no state or run artifacts were kept for this first-run denial"
            )
            raise MonitorError(
                ("Sensitive content was found in historical evidence that would be "
                 if findings_count else "Historical evidence could not be fully scanned and would be ")
                + "sent to the external model ("
                + format_scope_summary(history_scope)
                + "): "
                + format_scan_summary(privacy_scan, path_limit=10)
                + ". Sending flagged or incompletely scanned historical content requires "
                "--allow-sensitive-history (or set "
                f"{ENV_ALLOW_SENSITIVE_HISTORY}=1), in addition to "
                "--allow-historical-model-access. No raw matched values are shown "
                "here; "
                + record_hint
                + ". The auditor was not invoked "
                "and state.json was not changed."
            )
        if preflight_messages:
            messages.extend(preflight_messages)

        # Model-free Basic facts from the exact snapshot being audited.  The
        # previous comparison source is the last audited snapshot of this same
        # state timeline; no cached facts from another project/run are read.
        previous_facts_snapshot: Path | None = None
        if last_audit is not None and baseline_run_dir is not None:
            candidate = baseline_run_dir / "snapshot"
            if candidate.is_dir():
                previous_facts_snapshot = candidate
        try:
            basic_facts = build_basic_facts(
                final_snapshot,
                project_id=project_id,
                envelope_id=envelope_id,
                envelope_version=1,
                previous_snapshot_root=previous_facts_snapshot,
                snapshot_fingerprint=snapshot_info["fingerprint"],
            )
        except (OSError, ValueError) as error:
            raise MonitorError(
                f"could not build Basic facts for the current snapshot: {error}"
            ) from error
        fact_identity_errors = validate_basic_facts_identity(
            basic_facts,
            project_id=project_id,
            envelope_id=envelope_id,
            envelope_version=1,
            snapshot_fingerprint=snapshot_info["fingerprint"],
            scope_fingerprint=scope_fingerprint_from_manifest(manifest),
            manifest_files=set(manifest_paths),
        )
        if fact_identity_errors:
            raise MonitorError(
                "Basic facts failed same-scope/snapshot/version validation: "
                + "; ".join(fact_identity_errors)
            )
        messages.append(
            "Basic facts: computed from the current snapshot for "
            f"{len(basic_facts.get('rule_findings') or [])} rule-identified statement "
            f"finding(s), {len(basic_facts.get('tables') or [])} table(s), and "
            f"{len(basic_facts.get('table_changes') or [])} table change(s); "
            "identity validated against project, envelope, version and snapshot."
        )

        # Changed files since the previous run (or since the baseline for a check).
        if previous_manifest_files is not None:
            changed_info = _diff_manifests(previous_manifest_files, manifest_files)
        elif mode == "check":
            changed_info = _diff_manifests(baseline_files, manifest_files)
        else:
            changed_info = {
                "changed_files": [],
                "added_files": [],
                "modified_files": [],
                "removed_files": [],
            }
        if previous_run_entry is not None and previous_manifest_files is None:
            messages.append(
                "Warning: the previous run's snapshot manifest is missing; changed "
                "files since the previous run could not be computed."
            )

        # Drift relative to the audit's own baseline snapshot.
        if mode == "check":
            diff = _diff_manifests(baseline_files, manifest_files)
            baseline_identity = _source_identity(last_audit["round_sources"])
            current_identity = _source_identity(sources)
            baseline_paths = dict(baseline_identity)
            remapped_rounds = [
                round_id
                for round_id, paths in current_identity
                if baseline_paths.get(round_id) != paths
            ]
            sources_changed = current_identity != baseline_identity
            drift_affected = set(
                _affected_round_ids(merged_rounds, diff["changed_files"])
            )
            drift_affected.update(remapped_rounds)
            drift_affected_ordered = [
                item["id"] for item in merged_rounds if item["id"] in drift_affected
            ]
            if diff["changed_files"] or sources_changed:
                reasons = []
                if diff["changed_files"]:
                    reasons.append(
                        "Current files differ from the snapshot used for the last "
                        f"audit (run {baseline_run})."
                    )
                if sources_changed:
                    reasons.append(
                        "Round source paths differ from those recorded for the last "
                        f"audit (run {baseline_run})."
                    )
                reasons.append("A fresh audit is needed.")
                drift: dict[str, Any] = {
                    "status": "changed",
                    "check_only_stale": True,
                    "changed_files": diff["changed_files"],
                    "removed_files": diff["removed_files"],
                    "added_files": diff["added_files"],
                    "modified_files": diff["modified_files"],
                    "affected_round_ids": drift_affected_ordered,
                    "reason": " ".join(reasons),
                }
            else:
                drift = {
                    "status": "unchanged",
                    "check_only_stale": False,
                    "changed_files": [],
                    "removed_files": [],
                    "added_files": [],
                    "modified_files": [],
                    "affected_round_ids": [],
                    "reason": (
                        "Current files match the snapshot used for the last audit "
                        f"(run {baseline_run})."
                    ),
                }
        elif mode == "reuse":
            ignored_impact = (
                impact_result.get("changed_files", [])
                if isinstance(impact_result, Mapping)
                else []
            )
            if ignored_impact:
                drift = {
                    "status": "unchanged",
                    "check_only_stale": False,
                    "changed_files": [],
                    "removed_files": [],
                    "added_files": [],
                    "modified_files": [],
                    "affected_round_ids": [],
                    "reason": (
                        "Only unmonitored documentation/metadata or line-ending-only "
                        "changes differ from the last audited snapshot: "
                        + ", ".join(str(path) for path in ignored_impact[:12])
                        + (" ..." if len(ignored_impact) > 12 else "")
                        + f". Cited evidence and round sources match run {baseline_run}; "
                        "the prior audit is reused without a model call."
                    ),
                }
            else:
                drift = {
                    "status": "unchanged",
                    "check_only_stale": False,
                    "changed_files": [],
                    "removed_files": [],
                    "added_files": [],
                    "modified_files": [],
                    "affected_round_ids": [],
                    "reason": (
                        "Current files and rounds match the snapshot used for the last "
                        f"audit (run {baseline_run})."
                    ),
                }
        else:
            baseline_run = run_id
            drift = {
                "status": "unchanged",
                "check_only_stale": False,
                "changed_files": [],
                "removed_files": [],
                "added_files": [],
                "modified_files": [],
                "affected_round_ids": [],
                "reason": "The audit was produced from the current snapshot.",
            }
        drift["baseline_run"] = baseline_run
        drift["current_run"] = run_id

        # Draft (constructed from the merged timeline).
        try:
            draft = build_initial_dataset(
                project_id,
                title,
                round_ids=round_ids,
                envelope_id=envelope_id,
                envelope_name=title,
                extends_future=True,
                round_sources=sources,
                goals=monitoring_goals,
            )
        except ValueError as error:
            raise MonitorError(f"could not build the auditor draft: {error}") from error
        _write_new_json(run_dir / "draft.json", draft)

        # Audit, or copy the prior audit for reuse/check.
        if mode == "audit":
            assert runner_command is not None
            try:
                # Only the current, selected snapshot is in scope for the runner.
                # Keep prior excerpts and historical table deltas in the local
                # comparison panel, including when the user narrows the scope.
                runner_facts = basic_facts
                if previous_facts_snapshot is not None:
                    runner_facts = build_basic_facts(
                        final_snapshot,
                        project_id=project_id,
                        envelope_id=envelope_id,
                        envelope_version=1,
                        snapshot_fingerprint=snapshot_info["fingerprint"],
                    )
                if incremental_audit:
                    assert previous_audit_data is not None
                    audit = run_incremental_audit(
                        previous_audit_data,
                        draft,
                        new_round_ids,
                        final_snapshot,
                        run_dir / "audit.json",
                        runner=runner_command,
                        timeout=timeout_value,
                        workdir=run_dir / "task",
                        basic_facts=runner_facts,
                        round_evidence=round_evidence,
                    )
                else:
                    audit = run_audit(
                        draft,
                        final_snapshot,
                        run_dir / "audit.json",
                        runner=runner_command,
                        timeout=timeout_value,
                        workdir=run_dir / "task",
                        basic_facts=runner_facts,
                        round_evidence=round_evidence,
                    )
            except (HandoffError, IncrementalError, OSError) as error:
                label = (
                    "incremental audit failed"
                    if incremental_audit
                    else "external audit failed"
                )
                raise MonitorError(
                    f"{label}: {error}. The failed run was kept at "
                    f"{run_dir} for diagnosis; state.json and earlier run reports "
                    "were not changed."
                ) from error
        else:
            assert previous_audit_data is not None
            audit = deepcopy(previous_audit_data)
            if list(audit["envelope"]["round_ids"]) != round_ids:
                raise MonitorError(
                    "the prior audit covers a different round set than the current "
                    "inference; run a normal monitor run or start a new --state-dir."
                )
            _write_new_json(run_dir / "audit.json", audit)

        # Detect changes made to the project while the monitor was running.
        post_error: str | None = None
        post_files: dict[str, str] | None = None
        post_root = Path(tempfile.mkdtemp(prefix="roundweft-monitor-check-"))
        try:
            post_manifest = pack_project(
                root,
                post_root / "snapshot",
                include=include_patterns,
                exclude=pack_excludes,
                manifest_only=True,
                case_id=project_id,
                profile=scope_profile_value,
                max_file_bytes=scope_max_file_bytes,
                budget_bytes=scope_budget_bytes,
                required_paths=runtime_required,
            )
            post_files = _manifest_file_map(post_manifest)
        except PackError as error:
            post_error = str(error)
        finally:
            shutil.rmtree(post_root, ignore_errors=True)
        if post_files is not None:
            post_diff = _diff_manifests(manifest_files, post_files)
            if post_diff["changed_files"]:
                combined_changed = sorted(
                    set(drift.get("changed_files", [])) | set(post_diff["changed_files"])
                )
                combined_removed = sorted(
                    set(drift.get("removed_files", [])) | set(post_diff["removed_files"])
                )
                reason = drift.get("reason", "")
                reason = (
                    reason + " Project files changed while the monitor was running; "
                    "the report reflects the snapshot above, so a re-audit is needed."
                ).strip()
                drift = {
                    "status": "changed",
                    "check_only_stale": bool(check_only),
                    "changed_files": combined_changed,
                    "removed_files": combined_removed,
                    "added_files": sorted(
                        set(drift.get("added_files", [])) | set(post_diff["added_files"])
                    ),
                    "modified_files": sorted(
                        set(drift.get("modified_files", []))
                        | set(post_diff["modified_files"])
                    ),
                    "affected_round_ids": _affected_round_ids(
                        merged_rounds, combined_changed
                    ),
                    "reason": reason,
                    "baseline_run": baseline_run,
                    "current_run": run_id,
                    "post_run_changes": post_diff["changed_files"],
                }
        elif post_error:
            messages.append(
                "Warning: could not re-check the project for changes made during the "
                f"run: {post_error}"
            )

        affected_round_ids = _affected_round_ids(
            merged_rounds, changed_info["changed_files"]
        )

        # Labels/claims changed relative to the prior audit.
        changes_since_previous = (
            None
            if previous_audit_data is None
            else _audit_delta(previous_audit_data, audit)
        )

        # Agent label and preferred-agent state.
        if mode == "audit":
            new_preferred = agent_label_input
            agent_label = agent_label_input or "custom runner"
        else:
            new_preferred = agent_label_input or stored_preferred
            agent_label = (
                agent_label_input
                or (new_preferred if new_preferred else None)
                or previous_agent_label
                or ("custom runner" if runner_command else None)
            )

        reused_audit = mode != "audit"
        force_audit = bool(force and mode == "audit")
        status = RUN_STATUS[mode]
        previous_run = (
            previous_run_entry["run_dir"] if previous_run_entry is not None else None
        )
        change_impact = _change_impact_summary(
            impact_result,
            mode=mode,
            check_only=bool(check_only),
            first_run=is_first_run,
            incremental_audit=bool(incremental_audit),
            goals_changed=bool(goals_changed),
            round_ids=round_ids,
            new_round_ids=new_round_ids,
            previous_audit=previous_audit_data,
            audit=audit,
            changed_files=changed_info["changed_files"],
        )

        monitor_info: dict[str, Any] = {
            "monitor_version": MONITOR_VERSION,
            "run_id": run_id,
            "run_index": run_index,
            "is_first_run": is_first_run,
            "generated_at": generated_at,
            "reused_audit": reused_audit,
            "check_only": bool(check_only),
            "force_audit": force_audit,
            "incremental_audit": bool(incremental_audit),
            "reused_round_ids": list(incremental_reused_round_ids),
            "goals_changed": bool(goals_changed),
            "goals": {
                "declared": len(monitoring_goals),
                "existing": sum(
                    1
                    for goal in monitoring_goals
                    if isinstance(goal, Mapping) and goal.get("status") == "existing"
                ),
            },
            "round_inference": round_inference,
            "new_round_ids": list(new_round_ids),
            "changed_files": list(changed_info["changed_files"]),
            "removed_files": list(changed_info["removed_files"]),
            "affected_round_ids": list(affected_round_ids),
            "changes_since_previous": changes_since_previous,
            "change_impact": change_impact,
            "previous_run": previous_run,
            "agent": agent_label,
            "snapshot": snapshot_info,
            "latest_report": str((state_path / "report.html").resolve()),
            "basic_facts": None,
            "basic_conflicts": [],
            "round_evidence": deepcopy(round_evidence_summary),
            "history_privacy": deepcopy(history_privacy_summary),
        }
        _write_new_json(
            run_dir / "impact.json",
            {
                "impact_version": change_impact.get("impact_version"),
                "change_impact": change_impact,
                "analysis": deepcopy(impact_result) if impact_result is not None else None,
                "note": (
                    "change_impact is the compact decision used by state/report; "
                    "analysis is the full pre-audit classifier output when a prior "
                    "audit existed. It explains why the model was or was not called."
                ),
            },
        )

        # Verification always runs against the current run snapshot, with the
        # audit's own baseline expressed through drift.
        verification = run_verification(
            audit,
            final_snapshot / "files",
            snapshot=snapshot_info,
            drift=drift,
            checked_at=generated_at,
            round_evidence=round_evidence,
        )
        status_info = verification_status(audit, verification)
        verification_state = status_info.get("status")
        needs_reaudit = bool(status_info.get("needs_reaudit"))
        exit_code = 1 if (verification_state == "failed" or needs_reaudit) else 0

        evidence_payload = verification.get("evidence", {})
        values_payload = verification.get("values", {})
        _write_new_json(run_dir / "evidence.json", evidence_payload)
        _write_new_json(run_dir / "values.json", values_payload)
        try:
            basic_conflicts = detect_conflicts(basic_facts, audit, verification)
        except (TypeError, ValueError):
            basic_conflicts = []
        basic_facts_for_report = deepcopy(basic_facts)
        basic_facts_for_report["conflicts"] = basic_conflicts
        monitor_info["basic_facts"] = basic_facts_for_report
        monitor_info["basic_conflicts"] = basic_conflicts
        if mode != "check":
            _write_new_json(run_dir / "basic-facts.json", basic_facts_for_report)

        # Deterministic per-round change facts and the user-facing research
        # history section.  These are computed from local Git/round views only
        # and are never sent to the external auditor.
        round_observations: dict[str, Any] | None = None
        try:
            round_observations = build_observations(
                root,
                {
                    "method": round_inference.get("method"),
                    "confidence": round_inference.get("confidence"),
                    "rounds": merged_rounds,
                },
                title=title,
                generated_at=generated_at,
            )
            _write_new_json(run_dir / "round-observations.json", round_observations)
        except (ObservationError, OSError, ValueError) as error:
            messages.append(
                "Round-level change observations were unavailable for the history "
                f"brief: {error}"
            )
        try:
            round_history = build_round_history(
                audit=audit,
                round_evidence=round_evidence,
                observations=round_observations,
                verification=verification,
            )
        except Exception as error:  # keep the report available; record the gap
            round_history = {
                "available": False,
                "rounds": [],
                "limitations": [f"research history brief failed: {error}"],
            }
            messages.append(f"Research history brief failed: {error}")
        monitor_info["round_history"] = round_history
        _write_new_json(run_dir / "round-history.json", round_history)
        if round_history.get("available"):
            messages.append(
                "Research history brief: "
                f"{round_history.get('round_count', 0)} round(s) summarized from "
                "per-round artifacts; recent rounds "
                + ", ".join(round_history.get("recent_round_ids") or [])
                + "."
            )
        else:
            messages.append(
                "Research history brief: no round views were available; the "
                "report will show the audit-only fallback and its limitations."
            )

        try:
            report_html = _render_monitor_report(audit, verification, monitor_info)
        except (ValueError, TypeError) as error:
            raise MonitorError(
                f"could not render the report for run {run_id}: {error}. The run "
                f"artifacts were kept at {run_dir}; state.json was not updated."
            ) from error
        report_path = run_dir / "report.html"
        _write_new_text(report_path, report_html)
        stable_report_path = (state_path / "report.html").resolve()
        try:
            _write_text_atomic(stable_report_path, report_html)
        except OSError as error:
            raise MonitorError(
                f"could not update the latest report at {stable_report_path}: {error}. "
                f"The run artifacts were kept at {run_dir}; state.json was not updated."
            ) from error

        # Human-readable messages for the CLI (also stored in run.json).
        messages.insert(
            0,
            f"{status.capitalize()} run {run_id}: {len(audit['rounds'])} round(s), "
            f"agent {agent_label or 'external runner'}.",
        )
        if is_first_run:
            messages.append(
                f"First monitor run for this state directory; started at {run_dir}."
            )
            messages.append(
                "Initialized state at " + str(state_path / "state.json") + "."
            )
        else:
            if mode == "reuse":
                if change_impact.get("changed_files"):
                    messages.append(
                        "Reused the prior audit without calling the runner: only "
                        "unmonitored documentation/metadata or line-ending-only "
                        "changes were found ("
                        + ", ".join(change_impact["changed_files"][:12])
                        + (" ..." if len(change_impact["changed_files"]) > 12 else "")
                        + ")."
                    )
                else:
                    messages.append(
                        "No snapshot, round or source changes since the last audit; "
                        "reused the prior audit and snapshot without calling the runner."
                    )
            elif mode == "check":
                messages.append(
                    "Check-only: did not call the runner; verified current files "
                    "against the last audit."
                )
            else:
                if new_round_ids:
                    messages.append(
                        "New round(s): " + ", ".join(new_round_ids) + "."
                    )
                if changed_info["changed_files"]:
                    messages.append(
                        "Changed since the previous run: "
                        + ", ".join(changed_info["changed_files"])
                        + "."
                    )
                if (
                    force_audit
                    and not new_round_ids
                    and not changed_info["changed_files"]
                ):
                    messages.append("Forced a fresh audit (--force).")
        if incremental_audit:
            messages.append(
                "Incremental audit: reused "
                f"{len(incremental_reused_round_ids)} prior round(s); audited only "
                "new round(s) " + ", ".join(new_round_ids) + "."
            )
        elif last_audit is not None and new_round_ids and mode == "audit":
            if change_impact.get("documentation_reaudit"):
                messages.append(
                    "Full re-audit: new round(s) were added and "
                    "--reaudit-risky-docs required auditing the whole envelope "
                    "instead of an incremental delta."
                )
            else:
                messages.append(
                    "Full re-audit: new round(s) were added, but prior files, prior "
                    "round sources, or --force required auditing the whole envelope."
                )
        if goals_changed:
            messages.append(
                "Research goals changed since the previous audit; a full re-audit "
                "was run with the new goal set."
            )
        messages.append(
            "Model call: "
            + ("yes" if change_impact.get("model_called") else "no")
            + " - "
            + str(change_impact.get("model_call_reason", ""))
        )
        documentation_signals = change_impact.get("documentation_signals") or []
        if documentation_signals:
            signal_summary = _documentation_signal_summary(documentation_signals)
            if change_impact.get("documentation_reaudit"):
                messages.append(
                    "Documentation risk review: "
                    + signal_summary
                    + ". --reaudit-risky-docs forced a full semantic re-audit."
                )
            else:
                messages.append(
                    "Warning: unmapped documentation changed with review terms ("
                    + signal_summary
                    + "). The semantic audit was not updated and these are only "
                    "textual clues; review them manually or rerun with "
                    "--reaudit-risky-docs."
                )
        if affected_round_ids:
            messages.append(
                "Affected round(s): " + ", ".join(affected_round_ids) + "."
            )
        if drift.get("status") == "changed":
            messages.append(
                "Evidence drift: "
                + ", ".join(drift.get("changed_files", []))
                + " differ from the audited snapshot; re-audit needed."
            )
        messages.append(
            f"Verification: {verification_state}"
            + (" (re-audit needed)" if needs_reaudit else "")
            + "."
        )
        if basic_conflicts:
            messages.append(
                f"Basic fact conflicts: {len(basic_conflicts)} conflict(s) retained side "
                "by side (agent interpretation vs Basic fact); no automatic adjudication."
            )
        if verification_state == "failed":
            counts = status_info.get("failure_counts") or {}
            messages.append(
                "Verification failures: "
                f"{counts.get('l3_failed', 0)} failed L3 group(s), "
                f"{counts.get('l2_failed', 0)} failed L2 locator(s), "
                f"{counts.get('total', 0)} total failure(s)."
            )
        messages.append(f"Report: {report_path}")
        messages.append(f"Latest report: {stable_report_path}")
        for warning in inference.get("warnings", []):
            messages.append(f"Warning: {warning}")

        run_entry: dict[str, Any] = {
            "run_id": run_id,
            "run_index": run_index,
            "run_dir": f"runs/{run_id}",
            "status": status,
            "generated_at": generated_at,
            "audit": f"runs/{run_id}/audit.json",
            "report": f"runs/{run_id}/report.html",
            "latest_report": "report.html",
            "reused_audit": reused_audit,
            "check_only": bool(check_only),
            "force_audit": force_audit,
            "incremental_audit": bool(incremental_audit),
            "reused_round_ids": list(incremental_reused_round_ids),
            "goals_changed": bool(goals_changed),
            "model_called": bool(change_impact.get("model_called")),
            "change_impact_mode": change_impact.get("mode"),
            "affected_claim_ids": list(change_impact.get("affected_claim_ids", [])),
            "ignored_file_count": len(change_impact.get("ignored_changes", []) or []),
            "new_round_ids": list(new_round_ids),
            "round_ids": list(round_ids),
            "changed_files": list(changed_info["changed_files"]),
            "removed_files": list(changed_info["removed_files"]),
            "affected_round_ids": list(affected_round_ids),
            "agent": agent_label,
            "snapshot": snapshot_info,
            "round_evidence": deepcopy(round_evidence_summary),
            "history_privacy": {
                "artifact": "history-privacy.json",
                "model_audience": mode == "audit",
                "historical_round_ids": list(available_target_round_ids),
                "findings_count": findings_count,
                "categories": dict(privacy_scan.get("categories") or {}),
                "gate_status": gate_status,
                "preflight_shown": bool(preflight_messages),
            },
            "audit_baseline_run": baseline_run,
            "verification_status": verification_state,
            "needs_reaudit": needs_reaudit,
            "exit_code": exit_code,
        }

        run_record: dict[str, Any] = {
            "monitor_version": MONITOR_VERSION,
            "run_id": run_id,
            "run_index": run_index,
            "status": status,
            "generated_at": generated_at,
            "is_first_run": is_first_run,
            "reused_audit": reused_audit,
            "check_only": bool(check_only),
            "force_audit": force_audit,
            "incremental_audit": bool(incremental_audit),
            "reused_round_ids": list(incremental_reused_round_ids),
            "goals_changed": bool(goals_changed),
            "project": {"id": project_id, "title": title, "root": root.as_posix()},
            "envelope": {
                "id": envelope_id,
                "name": title,
                "version": 1,
                "extends_future": True,
                "round_ids": list(round_ids),
                "round_sources": deepcopy(sources),
            },
            "rounds": deepcopy(merged_rounds),
            "round_inference": round_inference,
            "monitor_info": deepcopy(monitor_info),
            "round_sources": deepcopy(sources),
            "new_round_ids": list(new_round_ids),
            "changed_files": list(changed_info["changed_files"]),
            "removed_files": list(changed_info["removed_files"]),
            "affected_round_ids": list(affected_round_ids),
            "changes_since_previous": changes_since_previous,
            "change_impact": deepcopy(change_impact),
            "previous_run": previous_run,
            "agent": agent_label,
            "runner_invoked": mode == "audit",
            "latest_report": str(stable_report_path),
            "snapshot": snapshot_info,
            "round_evidence": deepcopy(round_evidence_summary),
            "history_privacy": deepcopy(history_privacy_summary),
            "audit_baseline_run": baseline_run,
            "drift": drift,
            "verification": {
                "status": verification_state,
                "needs_reaudit": needs_reaudit,
                "stale": bool(status_info.get("stale")),
                "failure_counts": status_info.get("failure_counts"),
                "l3_coverage": status_info.get("l3_coverage"),
                "historical_unavailable_round_ids": list(
                    status_info.get("historical_unavailable_round_ids") or []
                ),
                "current_snapshot_fallback_round_ids": list(
                    status_info.get("current_snapshot_fallback_round_ids") or []
                ),
                "checked_at": verification.get("checked_at"),
            },
            "exit_code": exit_code,
            "artifacts": {
                "snapshot": "snapshot",
                "draft": "draft.json",
                "audit": "audit.json",
                "evidence": "evidence.json",
                "values": "values.json",
                "round_evidence": "round-evidence/index.json",
                "history_privacy": "history-privacy.json",
                "round_observations": "round-observations.json",
                "round_history": "round-history.json",
                "impact": "impact.json",
                "report": "report.html",
                "run": "run.json",
                "task": "task" if mode == "audit" else None,
            },
            "messages": list(messages),
        }
        _write_new_json(run_dir / "run.json", run_record)

        # Atomic state update only after every artifact has been written.
        new_state = deepcopy(state) if state is not None else _new_state(
            project_id, title, root, envelope_id, generated_at
        )
        new_state["state_version"] = STATE_VERSION
        new_state["monitor_version"] = MONITOR_VERSION
        new_state["project"] = {
            "id": project_id,
            "title": title,
            "root": root.as_posix(),
        }
        new_state["project_id"] = project_id
        new_state["title"] = title
        new_state["envelope"] = {
            "id": envelope_id,
            "name": title,
            "version": 1,
            "extends_future": True,
            "round_ids": list(round_ids),
            "round_sources": deepcopy(sources),
        }
        new_state["envelope_id"] = envelope_id
        new_state["rounds"] = deepcopy(merged_rounds)
        new_state["round_inference"] = round_inference
        new_state["goals"] = deepcopy(monitoring_goals)
        new_state["preferred_agent"] = new_preferred
        new_state["runs"] = list(state["runs"]) if state is not None else []
        new_state["runs"].append(run_entry)
        new_state["latest_run"] = run_id
        new_state["latest_report"] = "report.html"
        new_state["created_at"] = (
            state["created_at"] if state is not None else generated_at
        )
        new_state["updated_at"] = generated_at
        if mode == "audit":
            new_state["last_audit"] = {
                "run_id": run_id,
                "audit": f"runs/{run_id}/audit.json",
                "snapshot": snapshot_info,
                "round_ids": list(round_ids),
                "round_sources": deepcopy(sources),
                "created_at": generated_at,
            }
        else:
            new_state["last_audit"] = deepcopy(state["last_audit"])
        try:
            _write_state_atomic(state_path, new_state)
        except (MonitorError, OSError) as error:
            raise MonitorError(
                f"run {run_id} completed and its artifacts are at {run_dir}, but "
                f"state.json could not be updated: {error}"
            ) from error

        return _finished_result(
            status=status,
            exit_code=exit_code,
            run_id=run_id,
            run_dir=run_dir,
            report_path=report_path,
            audit=audit,
            snapshot_info=snapshot_info,
            verification=verification,
            monitor_info=monitor_info,
            inference=inference,
            merged_rounds=merged_rounds,
            messages=messages,
            latest_report=str(stable_report_path),
        )
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)
