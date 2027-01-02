"""Model-free Basic monitoring orchestration (v0.0.12).

Basic mode turns an existing research folder into objective mechanical
observations and an offline report without calling an agent, an API, or
requiring a prior audit.  It writes under ``<state>/basic/`` so it does not
disturb the semantic monitor's ``state.json``/``runs`` layout.

Besides Git-history rounds, each successful run attaches two workspace
ChangeSets to the observation record: ``working_state`` (Git working tree
versus ``HEAD``; unavailable outside Git) and ``since_last_run`` (current
working tree versus the local baseline saved by the previous Basic run).  The
local baseline is updated only after the run artifacts have been written.
"""

from __future__ import annotations

from .boundaries import is_redirect, protect_local_state, unsafe_member

import json
import shutil
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .basic_report import render_basic_report
from .basic_statements import attach_round_statements, statement_summary
from .statements import STATEMENT_VERSION
from .basic_workspace import (
    WORKSPACE_VERSION,
    WorkspaceError,
    changeset_summary,
    commit_workspace_baseline,
    prepare_workspace,
)
from .discovery import infer_rounds
from .folder_history import build_folder_history
from .observations import build_observations
from .round_evidence import RoundEvidenceError, build_round_evidence
from .round_history import build_round_history

BASIC_VERSION = "0.1"


class BasicModeError(ValueError):
    """Raised when Basic mode cannot start safely."""


def _history_selected_paths(observations: Mapping[str, Any]) -> list[str]:
    """Collect current/relevant paths from Basic observations for round views."""
    selected: set[str] = set()
    rounds = observations.get("rounds")
    if not isinstance(rounds, list):
        return []
    for round_item in rounds:
        if not isinstance(round_item, Mapping):
            continue
        files = round_item.get("files")
        if isinstance(files, Mapping):
            for key in ("added", "modified", "renamed"):
                entries = files.get(key)
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if isinstance(entry, str):
                        selected.add(entry)
                    elif isinstance(entry, Mapping):
                        for name in ("path", "to", "after", "from"):
                            value = entry.get(name)
                            if isinstance(value, str) and value:
                                selected.add(value)
        tables = round_item.get("tables")
        if isinstance(tables, list):
            for table in tables:
                if isinstance(table, Mapping) and isinstance(table.get("path"), str):
                    selected.add(table["path"])
    result: list[str] = []
    for path in sorted(selected):
        normalized = path.replace("\\", "/").lstrip("./")
        if normalized and ".." not in normalized.split("/"):
            result.append(normalized)
    return result


def _parse_clock(now: Any) -> datetime | None:
    if now is None:
        return None
    if isinstance(now, datetime):
        return now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    if isinstance(now, str):
        text = now.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as error:
            raise BasicModeError(f"now is not a valid ISO timestamp: {now!r}") from error
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    raise BasicModeError("now must be an ISO timestamp or datetime")


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _resolve_paths(
    project_root: str | Path, state_dir: str | Path | None
) -> tuple[Path, Path, str | None]:
    try:
        root = Path(project_root).resolve()
    except (TypeError, OSError, ValueError) as error:
        raise BasicModeError(f"project root is not a usable path: {project_root}") from error
    if not root.is_dir():
        raise BasicModeError(f"project root is not a directory: {project_root}")
    raw_state = root / ".roundweft" if state_dir is None else Path(state_dir).absolute()
    if is_redirect(raw_state) or (raw_state.is_relative_to(root) and unsafe_member(root, raw_state)):
        raise BasicModeError("State directory must not be a link or junction")
    if state_dir is None:
        state_path = (root / ".roundweft").resolve()
    else:
        try:
            state_path = Path(state_dir).resolve()
        except (TypeError, OSError, ValueError) as error:
            raise BasicModeError(f"state directory is not usable: {state_dir}") from error
    if state_path == root:
        raise BasicModeError("the state directory may not be the project root")
    if state_path.exists() and not state_path.is_dir():
        raise BasicModeError(f"state path exists and is not a directory: {state_path}")
    relative: str | None = None
    try:
        if state_path.is_relative_to(root):
            relative = state_path.relative_to(root).as_posix()
    except ValueError:
        relative = None
    return root, state_path, relative


def _next_run_index(runs_root: Path) -> int:
    indices: list[int] = []
    if runs_root.is_dir():
        for entry in runs_root.iterdir():
            if entry.is_dir() and entry.name.isdigit():
                indices.append(int(entry.name))
    return max(indices, default=0) + 1


def _candidate_lines(rounds: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for item in rounds:
        paths = [str(path) for path in item.get("paths", [])]
        shown = ", ".join(paths[:4])
        if len(paths) > 4:
            shown += f", ... (+{len(paths) - 4} more)"
        lines.append(f"  {item.get('id')}: {item.get('title')} [{shown}]")
    return lines


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _write_json(path: Path, data: Any) -> None:
    _write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _numeric_change_note(summary: dict[str, Any]) -> str:
    totals = summary.get("numeric_change_totals") or {}
    tables = totals.get("tables") or 0
    if tables:
        return f"; {tables} result table(s) with numeric changes"
    return ""


def _workspace_messages(observations: dict[str, Any]) -> list[str]:
    """User-facing one-line summaries for the two workspace ChangeSets."""
    lines: list[str] = []
    working_state = observations.get("working_state") or {}
    summary = working_state.get("summary") or {}
    counts = summary.get("file_change_counts") or {}
    base = working_state.get("base") or {}
    ref = base.get("ref")
    if working_state.get("available"):
        head_label = f"HEAD {ref[:8]}" if isinstance(ref, str) and ref else "the empty HEAD"
        if working_state.get("status") == "changed":
            lines.append(
                f"Git working tree: changed vs {head_label} "
                f"({counts.get('total', 0)} visible file change(s)"
                f"{_numeric_change_note(summary)})."
            )
        else:
            lines.append(f"Git working tree: clean (matches {head_label}).")
    else:
        lines.append(
            "Git working tree: unavailable (not a Git work tree); local baseline "
            "monitoring applies."
        )

    since = observations.get("since_last_run") or {}
    since_summary = since.get("summary") or {}
    since_counts = since_summary.get("file_change_counts") or {}
    since_base = since.get("base") or {}
    previous_run = since_base.get("run_id")
    previous_label = (
        f"Basic run {previous_run}"
        if isinstance(previous_run, str) and previous_run
        else "the previous run"
    )
    status = since.get("status")
    if status == "baseline_established":
        lines.append(
            "Since last run: baseline established (first Basic run; no previous "
            "local baseline)."
        )
    elif status == "clean":
        lines.append(
            f"Since last run: clean (matches local baseline from {previous_label})."
        )
    elif status == "changed":
        lines.append(
            f"Since last run: changed since local baseline from {previous_label} "
            f"({since_counts.get('total', 0)} visible file change(s)"
            f"{_numeric_change_note(since_summary)})."
        )
    elif status == "unavailable":
        lines.append(
            "Since last run: baseline unavailable; no comparison was performed and "
            "this run re-established the local baseline."
        )
    return lines


def _statement_messages(observations: dict[str, Any]) -> list[str]:
    summary = observations.get("statement_summary")
    if not isinstance(summary, dict):
        return []
    rounds = summary.get("rounds_with_statement_changes") or []
    round_unknown = summary.get("rounds_with_unknown_statements") or []
    not_compared = summary.get("rounds_without_statement_comparison") or []
    lines: list[str] = []
    if rounds:
        lines.append(
            "Explicit statement changes in round(s): "
            + ", ".join(str(item) for item in rounds)
            + "."
        )
    if round_unknown:
        lines.append(
            "Explicit statements with unknown alignment in round(s): "
            + ", ".join(str(item) for item in round_unknown)
            + "."
        )
    if not_compared:
        lines.append(
            "Explicit statement comparison not performed for round(s): "
            + ", ".join(str(item) for item in not_compared)
            + "."
        )
    workspace = summary.get("workspace") or {}
    for key, label in (
        ("working_state", "working tree"),
        ("since_last_run", "since last run"),
    ):
        info = workspace.get(key)
        if not isinstance(info, dict):
            continue
        status = info.get("status")
        reason = info.get("reason")
        if status == "not_compared":
            lines.append(
                f"Explicit statements ({label}): not compared"
                + (f" ({reason})." if reason else ".")
            )
        elif status in ("compared", "partial"):
            counts = info.get("counts") or {}
            lines.append(
                f"Explicit statements ({label}): "
                f"{counts.get('added', 0)} added, {counts.get('modified', 0)} modified, "
                f"{counts.get('removed', 0)} removed, {counts.get('unknown', 0)} unknown"
                + (f", reason: {reason}" if reason else "")
                + "."
            )
    return lines


def run_basic(
    project_root: str | Path,
    *,
    rounds_file: str | Path | None = None,
    strategy: str = "auto",
    max_rounds: int = 200,
    accept_inferred: bool = False,
    title: str | None = None,
    state_dir: str | Path | None = None,
    now: Any = None,
    table_keys: Sequence[str] | None = None,
    language: str = "zh",
) -> dict[str, Any]:
    """Observe a project mechanically and write a Basic report.

    No external model, API, audit record, or semantic labels are used.  A
    low-confidence round timeline is returned as ``needs_confirmation`` and
    nothing is written until the caller accepts it or supplies a rounds file.
    ``table_keys`` are the same ``[PATH=]COL[,COL...]`` row-key specifications
    used by :func:`roundweft.observations.build_observations`; they are
    forwarded to both the round observations and the workspace comparator.
    """
    if not isinstance(accept_inferred, bool):
        raise BasicModeError("accept_inferred must be a boolean")
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int) or max_rounds < 1:
        raise BasicModeError("max_rounds must be a positive integer")
    if table_keys is not None:
        if (
            isinstance(table_keys, (str, bytes))
            or not isinstance(table_keys, Sequence)
            or not all(isinstance(item, str) for item in table_keys)
        ):
            raise BasicModeError(
                "table_keys must be a list of key specifications (strings) or None"
            )
        table_keys = list(table_keys)
    clock = _parse_clock(now)
    generated_at = _iso(clock or datetime.now(timezone.utc))
    root, state_path, relative_state = _resolve_paths(project_root, state_dir)
    title_value = title.strip() if isinstance(title, str) and title.strip() else root.name
    exclude_paths = [relative_state] if relative_state else []

    inference = infer_rounds(
        root,
        rounds_file=rounds_file,
        accept_inferred=accept_inferred,
        max_rounds=max_rounds,
        strategy=strategy,
        now=clock,
        exclude_paths=exclude_paths,
    )
    if inference["requires_confirmation"]:
        messages = [
            f"Basic mode: inferred {len(inference['rounds'])} round(s) with method "
            f"'{inference['method']}' ({inference['confidence']} confidence).",
            inference.get("summary", ""),
            "Low-confidence round boundaries need confirmation before a Basic report is written.",
            "Candidate rounds:",
            *_candidate_lines(inference["rounds"]),
            "Re-run with --accept-inferred, a --rounds-file, or a pinned --round-strategy.",
            "No report or state was written.",
        ]
        return {
            "status": "needs_confirmation",
            "exit_code": 2,
            "rounds": inference["rounds"],
            "inference": inference,
            "messages": [line for line in messages if line],
        }

    basic_root = state_path / "basic"
    if any(unsafe_member(state_path, basic_root / part) for part in (
        "", "runs", "round-evidence", "baseline/objects", "baseline/snapshot.json",
        "report.html", "observations.json",
    )):
        raise BasicModeError("Refusing a linked Basic state path")
    runs_root = basic_root / "runs"
    run_index = _next_run_index(runs_root)
    run_id = f"{run_index:04d}"
    if is_redirect(basic_root / "round-evidence" / run_id):
        raise BasicModeError("Refusing a linked evidence directory")

    observations = build_observations(
        root,
        inference,
        title=title_value,
        generated_at=generated_at,
        table_keys=table_keys,
    )
    attach_round_statements(observations, root)
    try:
        prepared = prepare_workspace(
            root,
            state_root=state_path,
            relative_state=relative_state,
            generated_at=generated_at,
            run_id=run_id,
            table_keys=table_keys,
        )
    except WorkspaceError as error:
        raise BasicModeError(str(error)) from error
    observations["workspace_version"] = WORKSPACE_VERSION
    observations["working_state"] = prepared["working_state"]
    observations["since_last_run"] = prepared["since_last_run"]
    observations["statement_version"] = STATEMENT_VERSION
    observations["statement_summary"] = statement_summary(observations)
    inventory_ids = observations["summary"].get("inventory_only_round_ids") or []
    if inventory_ids and len(inventory_ids) == len(observations["rounds"]):
        observations["folder_history"] = build_folder_history(prepared)
    try:
        protect_local_state(state_path)
    except OSError as error:
        raise BasicModeError(f"Cannot protect the Basic state directory: {error}") from error
    round_history: dict[str, Any] | None = None
    round_evidence_meta: dict[str, Any] | None = None
    history_error: str | None = None
    try:
        selected_paths = _history_selected_paths(observations)
        if selected_paths:
            evidence_root = basic_root / "round-evidence" / run_id
            if evidence_root.exists():
                shutil.rmtree(evidence_root, ignore_errors=True)
            round_evidence_meta = build_round_evidence(
                root,
                inference["rounds"],
                selected_paths,
                evidence_root,
                project_id=str(
                    (observations.get("project") or {}).get("id") or "basic"
                ),
                envelope_id="basic",
                envelope_version=1,
                snapshot_fingerprint=generated_at,
            )
        round_history = build_round_history(
            audit=None,
            round_evidence=round_evidence_meta,
            observations=observations,
        )
    except (RoundEvidenceError, OSError, ValueError, TypeError) as error:
        history_error = str(error)
        round_history = build_round_history(audit=None, observations=observations)
    if language not in ("zh", "en"):
        raise BasicModeError("Unknown report language")
    render = render_basic_report
    if language == "en":
        from .english_report import render_english_report
        render = render_english_report
    report_html = render(
        observations,
        generated_at=generated_at,
        round_history=round_history,
    )

    run_dir = runs_root / run_id
    try:
        run_dir.mkdir(parents=True, exist_ok=False)
    except OSError as error:
        raise BasicModeError(f"could not create Basic run directory {run_dir}: {error}") from error

    observations_path = run_dir / "observations.json"
    report_path = run_dir / "report.html"
    history_path = run_dir / "round-history.json"
    _write_json(observations_path, observations)
    _write_text(report_path, report_html)
    _write_json(history_path, round_history)
    workspace_record = {
        "workspace_version": WORKSPACE_VERSION,
        "working_state": changeset_summary(observations.get("working_state")),
        "since_last_run": changeset_summary(observations.get("since_last_run")),
        "baseline": {
            "snapshot": "basic/baseline/snapshot.json",
            "objects": "basic/baseline/objects",
        },
    }
    run_record = {
        "basic_version": BASIC_VERSION,
        "workspace_version": WORKSPACE_VERSION,
        "run_id": run_id,
        "generated_at": generated_at,
        "project": observations.get("project"),
        "method": observations.get("method"),
        "confidence": observations.get("confidence"),
        "round_count": len(observations.get("rounds", [])),
        "model_calls": 0,
        "semantic_layer": observations.get("semantic_layer"),
        "statement_version": observations.get("statement_version"),
        "statement_summary": observations.get("statement_summary"),
        "workspace": workspace_record,
        "history_error": history_error,
        "history_available": bool(round_history.get("available")),
        "artifacts": {
            "report": "report.html",
            "observations": "observations.json",
            "round_history": "round-history.json",
            "round_evidence": (
                f"basic/round-evidence/{run_id}/index.json"
                if round_evidence_meta is not None
                else None
            ),
        },
    }
    _write_json(run_dir / "run.json", run_record)

    stable_report = basic_root / "report.html"
    stable_observations = basic_root / "observations.json"
    _write_text(stable_report, report_html)
    _write_json(stable_observations, observations)

    # The baseline is updated only after every run artifact was written.
    try:
        baseline_info = commit_workspace_baseline(prepared)
    except (WorkspaceError, OSError) as error:
        raise BasicModeError(
            "Basic run artifacts were written, but the local baseline could not be "
            f"updated: {error}"
        ) from error

    summary = observations.get("summary") or {}
    messages = [
        f"Basic mode: {len(observations.get('rounds', []))} round(s) observed with "
        f"'{observations.get('method')}' ({observations.get('confidence')} confidence).",
        "No model or API calls: this report contains mechanical observations only.",
        (
            "Research history: "
            + (
                f"{round_history.get('round_count', 0)} round(s), latest "
                + ", ".join(round_history.get("recent_round_ids") or [])
                + "."
                if round_history.get("available")
                else "no historical views available (limitations recorded)."
            )
        ),
        *_workspace_messages(observations),
        *_statement_messages(observations),
        "Report: " + str(stable_report.resolve()),
        "Observations: " + str(stable_observations.resolve()),
        "Run directory: " + str(run_dir.resolve()),
    ]
    if "folder_history" in observations:
        folder = observations["folder_history"]
        messages[0] = (
            f"Basic mode: {folder['files']} files in the current inventory. "
            f"{folder['dated_files']} have dates in their paths. "
            "File groups are not verified revisions."
        )
    if summary.get("rounds_with_numeric_changes"):
        messages.append(
            "Rounds with numeric result-table changes: "
            + ", ".join(str(item) for item in summary["rounds_with_numeric_changes"])
            + "."
        )
    for limitation in observations.get("limitations", [])[:6]:
        messages.append(f"Note: {limitation}")
    return {
        "status": "observed",
        "exit_code": 0,
        "run_id": run_id,
        "run_dir": str(run_dir.resolve()),
        "report": str(stable_report.resolve()),
        "report_run": str(report_path.resolve()),
        "observations_path": str(stable_observations.resolve()),
        "round_history_path": str(history_path.resolve()),
        "round_history": round_history,
        "observations": observations,
        "rounds": inference["rounds"],
        "inference": inference,
        "workspace_version": WORKSPACE_VERSION,
        "working_state": observations.get("working_state"),
        "since_last_run": observations.get("since_last_run"),
        "statement_summary": observations.get("statement_summary"),
        "workspace": {
            "version": WORKSPACE_VERSION,
            "working_state": changeset_summary(observations.get("working_state")),
            "since_last_run": changeset_summary(observations.get("since_last_run")),
            "baseline": {
                "directory": baseline_info["baseline_dir"],
                "snapshot": baseline_info["snapshot"],
                "updated": True,
                "run_id": baseline_info["run_id"],
                "objects": baseline_info["objects"],
                "object_bytes": baseline_info["object_bytes"],
                "pruned_objects": baseline_info["pruned_objects"],
            },
        },
        "messages": messages,
    }
