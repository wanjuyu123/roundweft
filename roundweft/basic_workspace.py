"""Local baseline and Git working-tree observation for Basic mode (v0.0.12).

Basic mode is model-free.  Besides the Git-history rounds produced by
:mod:`roundweft.observations`, it also answers two practical questions that do
not depend on formal Git rounds:

``working_state``
    For a project inside a Git work tree, how does the current working tree
    differ from ``HEAD``?  Staged, unstaged and untracked (non-ignored) visible
    files are compared with the ``HEAD`` commit.  This is not a round and never
    changes the round timeline.

``since_last_run``
    For every project (Git or not), how does the current visible working tree
    differ from the local baseline saved by the previous successful Basic run?
    This is the continuous numeric-monitoring path for non-Git projects.

The module is read-only during comparison.  Baseline files are written only by
:func:`commit_workspace_baseline`, which :func:`roundweft.basic_mode.run_basic`
calls after a successful run has written its report and run record.

State layout
------------

Under ``<state>/basic/baseline/``:

``snapshot.json``
    JSON snapshot of the visible files captured for this baseline: path,
    material category, size, SHA-256, and (when copied) a content-object name.
    It also records the capture caps and any capture limitations.
``objects/<sha256>``
    Content-addressed copies of selected file bytes.  Only copies from the
    current snapshot are kept; unreferenced objects are pruned after the
    snapshot is replaced.

Content copies are deliberately narrow:

* CSV/TSV/TAB, XLSX/XLSM and Stata DTA result tables up to 5 MiB per file;
* text code/config/research_record files up to 1 MiB per file;
* at most 1000 content objects and 32 MiB of object bytes in total.

Other visible files are tracked by SHA-256 only.  Hidden, machinery and
default-sensitive paths are never tracked, the state directory is excluded, and
at most 2000 visible files are snapshotted per baseline.  Files larger than
32 MiB are not hashed and are recorded as limitations.  Sensitive omitted paths
are counted but never named.

ChangeSet schema (``workspace_version = "0.1"``)
-------------------------------------------------

::

    {
      "available": bool,
      "kind": "git_working_tree" | "local_baseline" | null,
      "status": "clean" | "changed" | "baseline_established" | "unavailable",
      "base": {"kind": "head" | "previous_run" | "none",
               "ref": str | null, "subject": str | null,
               "run_id": str | null, "generated_at": str | null},
      "files": {"added": [path], "modified": [path], "removed": [path],
                "renamed": [{"from": path, "to": path}]},
      "categories": {"code": {"count": n, "paths": [path]}, ...},
      "code": {"changed_files": n, "added_lines": n | null,
               "removed_lines": n | null},
      "tables": [Table, ...],
      "summary": {
        "file_change_counts": {"added": n, "modified": n, "removed": n,
                               "renamed": n, "total": n},
        "table_change_totals": {"changed_rows": n, "rows_added": n,
                                "rows_removed": n},
        "numeric_change_totals": {"tables": n, "rows": n, "fields": n},
        "row_matching_totals": {"declared_key": n, "inferred_key": n,
                                "content_multiset": n, "unmatched": n,
                                "not_applicable": n}
      },
      "notes": [str, ...],
      "limitations": [str, ...]
    }

Table entries come from :mod:`roundweft.table_diff` (the shared row-matching
comparator) and keep its schema, including the ``matching`` object.  Numeric
totals count only reliably aligned deltas; order-only and unmatched tables are
reported in ``row_matching_totals`` and excluded from numeric change totals.

Privacy and failure behaviour
-----------------------------

* A baseline is saved only after a successful run.  A low-confidence run that
  asks for round confirmation writes nothing at all.
* A missing baseline yields ``since_last_run.status = "baseline_established"``.
* A corrupt or unreadable baseline yields ``available = false`` and
  ``status = "unavailable"`` with an explicit note and limitation; it is never
  silently treated as "no changes".  A successful run re-establishes it.
* Non-Git projects report ``working_state.available = false`` and point to the
  local baseline instead.
* No model or network calls are made.
"""

from __future__ import annotations

from .boundaries import is_redirect, unsafe_member
from .safety import CREDENTIAL_PATHS, matches_any

import difflib
import hashlib
import json
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from . import statements as _statements
from .basic_statements import (
    charge_budget,
    decode_text_bytes,
    new_budget,
    not_compared_statements,
)
from .material import classify_material
from .table_formats import TABLE_FORMATS
from .observations import (
    MAX_TABLES_PER_ROUND,
    _category_map,
    _commit_info,
    _extension,
    _git_bytes,
    _git_text,
    _inspect_repo,
    _is_visible,
    _ls_tree,
    _map_changed_entries,
    _parse_name_status,
    _parse_numstat,
    _short_list,
    _strip_prefix,
    _walk_visible_files,
)

__all__ = [
    "WORKSPACE_VERSION",
    "BASELINE_SNAPSHOT_VERSION",
    "MAX_SNAPSHOT_FILES",
    "MAX_HASH_BYTES",
    "MAX_TABLE_COPY_BYTES",
    "MAX_TEXT_COPY_BYTES",
    "MAX_TOTAL_OBJECT_BYTES",
    "MAX_TOTAL_OBJECTS",
    "WorkspaceError",
    "prepare_workspace",
    "commit_workspace_baseline",
    "changeset_summary",
]

WORKSPACE_VERSION = "0.1"
BASELINE_SNAPSHOT_VERSION = "0.1"

#: State-relative locations (under ``<state>/basic/``).
BASELINE_RELATIVE_PATH = "basic/baseline"
BASELINE_SNAPSHOT_NAME = "snapshot.json"
BASELINE_OBJECTS_NAME = "objects"

#: Visible files tracked per baseline snapshot (sorted by path).
MAX_SNAPSHOT_FILES = 2000
#: Visible files larger than this are not hashed or tracked.
MAX_HASH_BYTES = 32 * 1024 * 1024
#: Per-file content-copy cap for parseable result tables.
MAX_TABLE_COPY_BYTES = 5 * 1024 * 1024
#: Per-file content-copy cap for text code/config/research_record files.
MAX_TEXT_COPY_BYTES = 1 * 1024 * 1024
#: Total content-copy budget per baseline snapshot.
MAX_TOTAL_OBJECT_BYTES = 32 * 1024 * 1024
MAX_TOTAL_OBJECTS = 1000

_TABLE_CATEGORY = "result_table"
_TEXT_COPY_CATEGORIES = frozenset({"code", "config", "research_record"})
_CODE_CATEGORIES = frozenset({"code", "config"})
_TABLE_FORMATS = frozenset(TABLE_FORMATS)
_ROW_MATCHING_MODES = (
    "declared_key",
    "inferred_key",
    "content_multiset",
    "unmatched",
    "not_applicable",
)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ZERO_CODE = {"changed_files": 0, "added_lines": 0, "removed_lines": 0}
_EMPTY_FILES = {"added": [], "modified": [], "removed": [], "renamed": []}

_STANDARD_BASELINE_LIMITATION = (
    "Local-baseline comparison covers visible files only; hidden/machinery, "
    "sensitive paths and the state directory are excluded. Visible files larger "
    "than 32 MiB are not hashed or tracked. Content copies are limited to "
    "CSV/TSV/TAB, XLSX/XLSM and Stata DTA result tables up to 5 MiB and text "
    "code/config/research_record "
    "files up to 1 MiB per file, with a total budget of 32 MiB / 1000 content "
    "objects; other visible files are tracked by SHA-256 only. Git-ignored "
    "visible files are still captured by the local baseline, although Git "
    "working_state does not list them."
)
_BASELINE_RENAME_LIMITATION = (
    "Local-baseline rename pairing is limited to unambiguous one-to-one "
    "matches by identical SHA-256 content; a rename with modified content is "
    "reported as one removal plus one addition."
)
_BASELINE_CODE_LIMITATION = (
    "Local-baseline code/config line counts are computed from captured text with a "
    "line diff, not from git diff --numstat; files without a captured text copy "
    "yield null added/removed totals."
)


class WorkspaceError(ValueError):
    """Raised when workspace/baseline state cannot be prepared or written."""


class _BaselineCorrupt(ValueError):
    """Internal marker: the saved baseline cannot be trusted."""


# ---------------------------------------------------------------------------
# Small helpers


def _mib(value: int) -> int:
    return value // (1024 * 1024)


def _caps() -> dict[str, int]:
    return {
        "snapshot_files": MAX_SNAPSHOT_FILES,
        "hash_bytes_per_file": MAX_HASH_BYTES,
        "table_copy_bytes_per_file": MAX_TABLE_COPY_BYTES,
        "text_copy_bytes_per_file": MAX_TEXT_COPY_BYTES,
        "total_object_bytes": MAX_TOTAL_OBJECT_BYTES,
        "total_objects": MAX_TOTAL_OBJECTS,
    }


def _safe_relative(value: Any) -> str | None:
    """Return a normalised project-relative path, or None when unsafe."""
    if not isinstance(value, str) or not value or "\x00" in value:
        return None
    text = value.replace("\\", "/")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        return None
    path = PurePosixPath(text)
    if ".." in path.parts:
        return None
    normalized = path.as_posix()
    if normalized in ("", "."):
        return None
    return normalized


def _under_prefix(path: str, prefix: str | None) -> bool:
    if not prefix:
        return False
    return path == prefix or path.startswith(prefix + "/")


def _normalize_state_prefix(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise WorkspaceError("relative_state must be a string or None")
    text = value.strip().replace("\\", "/").strip("/")
    if not text or text == ".":
        return None
    normalized = _safe_relative(text)
    if normalized is None or normalized != text:
        raise WorkspaceError(f"state directory is not a safe project-relative path: {value!r}")
    return normalized


def _resolve_relative_state(project_root: Path, state_root: Path) -> str | None:
    try:
        if state_root.is_relative_to(project_root):
            prefix = state_root.relative_to(project_root).as_posix()
            return None if prefix in ("", ".") else prefix
    except ValueError:
        return None
    return None


def _decode_text(data: bytes) -> str | None:
    """Decode UTF-8/UTF-16 text; return None for binary or invalid bytes."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = data.decode("utf-16")
        except UnicodeError:
            return None
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeError:
            return None
    if "\x00" in text:
        return None
    return text


def _count_lines(data: bytes | None) -> int | None:
    if data is None:
        return None
    text = _decode_text(data)
    if text is None:
        return None
    return len(text.splitlines())


def _diff_line_counts(old_data: bytes | None, new_data: bytes | None) -> tuple[int, int] | None:
    """Return (added_lines, removed_lines) between two text blobs."""
    if old_data is None or new_data is None:
        return None
    old_text = _decode_text(old_data)
    new_text = _decode_text(new_data)
    if old_text is None or new_text is None:
        return None
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    added = 0
    removed = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "replace":
            removed += i2 - i1
            added += j2 - j1
        elif tag == "delete":
            removed += i2 - i1
        elif tag == "insert":
            added += j2 - j1
    return added, removed


def _base_none() -> dict[str, Any]:
    return {
        "kind": "none",
        "ref": None,
        "subject": None,
        "run_id": None,
        "generated_at": None,
    }


def _previous_base(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    run_id = snapshot.get("run_id")
    subject = f"Local baseline from Basic run {run_id}" if run_id else "Local baseline"
    return {
        "kind": "previous_run",
        "ref": "basic/baseline/snapshot.json",
        "subject": subject,
        "run_id": run_id if isinstance(run_id, str) else None,
        "generated_at": snapshot.get("generated_at"),
    }


def _head_base(head: str | None, info: Mapping[str, Any] | None) -> dict[str, Any]:
    if head is None:
        return {
            "kind": "head",
            "ref": None,
            "subject": None,
            "run_id": None,
            "generated_at": None,
        }
    return {
        "kind": "head",
        "ref": head,
        "subject": info.get("subject") if info else None,
        "run_id": None,
        "generated_at": info.get("date") if info else None,
    }


def _nul_paths(data: bytes) -> list[str]:
    return [token.decode("utf-8", "replace") for token in data.split(b"\0") if token]


def _disk_bytes(project_root: Path, relative: str, cap: int) -> tuple[bytes | None, int | None]:
    target = project_root / relative
    try:
        if unsafe_member(project_root, target) or not target.is_file():
            return None, None
        size = target.stat().st_size
        if size > cap:
            return None, size
        return target.read_bytes(), size
    except OSError:
        return None, None


def _disk_statement_doc(
    project_root: Path,
    relative: str,
    *,
    version: str,
    budget: dict[str, int],
) -> dict[str, Any]:
    """Read one disk text side safely for explicit-statement comparison."""
    normalized = _safe_relative(relative)
    if normalized is None or normalized != relative or not _is_visible(relative):
        return {
            "text": None,
            "problem": "blocked_path",
            "provided": True,
            "version": version,
        }
    target = project_root / relative
    try:
        if unsafe_member(project_root, target):
            return {
                "text": None,
                "problem": "symlink",
                "provided": True,
                "version": version,
            }
        resolved = target.resolve()
        resolved.relative_to(project_root.resolve())
        if not resolved.is_file():
            return {
                "text": None,
                "problem": "missing",
                "provided": True,
                "version": version,
            }
        size = resolved.stat().st_size
        if size > _statements.MAX_STATEMENT_BYTES:
            return {
                "text": None,
                "problem": "above_size_cap",
                "provided": True,
                "version": version,
            }
        data = resolved.read_bytes()
    except (OSError, ValueError):
        return {
            "text": None,
            "problem": "unreadable",
            "provided": True,
            "version": version,
        }
    if len(data) > _statements.MAX_STATEMENT_BYTES:
        return {
            "text": None,
            "problem": "above_size_cap",
            "provided": True,
            "version": version,
        }
    if not charge_budget(budget, data):
        return {
            "text": None,
            "problem": "budget_exceeded",
            "provided": True,
            "version": version,
        }
    text, problem = decode_text_bytes(data)
    return {
        "text": text,
        "problem": problem,
        "provided": True,
        "version": version,
    }


# ---------------------------------------------------------------------------
# Shared ChangeSet helpers


def _summarize(
    files: Mapping[str, Any],
    tables: Sequence[Mapping[str, Any]],
    numeric_rows_list: Sequence[int | None],
) -> dict[str, Any]:
    file_counts = {
        "added": len(files.get("added", [])),
        "modified": len(files.get("modified", [])),
        "removed": len(files.get("removed", [])),
        "renamed": len(files.get("renamed", [])),
    }
    file_counts["total"] = sum(file_counts.values())
    changed_rows = 0
    rows_added = 0
    rows_removed = 0
    for table in tables:
        value = table.get("changed_rows")
        if isinstance(value, int) and not isinstance(value, bool):
            changed_rows += value
        value = table.get("rows_added")
        if isinstance(value, int) and not isinstance(value, bool):
            rows_added += value
        value = table.get("rows_removed")
        if isinstance(value, int) and not isinstance(value, bool):
            rows_removed += value

    numeric_tables = 0
    numeric_fields = 0
    for table in tables:
        fields = table.get("fields")
        if not isinstance(fields, list):
            continue
        changed_fields = sum(
            1
            for field in fields
            if isinstance(field, Mapping) and field.get("numeric_changed")
        )
        if changed_fields:
            numeric_tables += 1
            numeric_fields += changed_fields
    numeric_rows = 0
    for value in numeric_rows_list:
        if isinstance(value, int) and not isinstance(value, bool):
            numeric_rows += value

    matching_totals = {mode: 0 for mode in _ROW_MATCHING_MODES}
    for table in tables:
        matching = table.get("matching")
        mode = matching.get("mode") if isinstance(matching, Mapping) else None
        if mode in matching_totals:
            matching_totals[mode] += 1
        else:
            matching_totals["not_applicable"] += 1

    return {
        "file_change_counts": file_counts,
        "table_change_totals": {
            "changed_rows": changed_rows,
            "rows_added": rows_added,
            "rows_removed": rows_removed,
        },
        "numeric_change_totals": {
            "tables": numeric_tables,
            "rows": numeric_rows,
            "fields": numeric_fields,
        },
        "row_matching_totals": matching_totals,
    }


def _empty_changeset(
    *,
    available: bool,
    kind: str | None,
    status: str,
    base: Mapping[str, Any],
    notes: Sequence[str],
    limitations: Sequence[str],
) -> dict[str, Any]:
    return {
        "available": available,
        "kind": kind,
        "status": status,
        "base": dict(base),
        "files": {key: [] for key in ("added", "modified", "removed", "renamed")},
        "categories": {},
        "code": dict(_ZERO_CODE),
        "tables": [],
        "summary": _summarize(_EMPTY_FILES, [], []),
        "notes": list(notes),
        "limitations": list(limitations),
        "statements": not_compared_statements("not_applicable"),
    }


def _table_matching_notes(tables: Sequence[Mapping[str, Any]]) -> list[str]:
    order_only = 0
    unmatched = 0
    for table in tables:
        matching = table.get("matching")
        if not isinstance(matching, Mapping):
            continue
        changed_rows = table.get("changed_rows")
        if matching.get("order_changed") is True and changed_rows == 0:
            order_only += 1
        if matching.get("mode") == "unmatched" or matching.get("status") == "unmatched":
            unmatched += 1
    notes: list[str] = []
    if order_only:
        notes.append(
            f"{order_only} result table(s) changed row order only (content multiset "
            "unchanged); no numeric change is reported for them."
        )
    if unmatched:
        notes.append(
            f"{unmatched} result table(s) could not be reliably matched by key; their "
            "row differences are unverified and excluded from numeric change totals."
        )
    return notes


def changeset_summary(changeset: Any) -> dict[str, Any] | None:
    """Return a compact, JSON-safe summary of one ChangeSet for run records."""
    if not isinstance(changeset, Mapping):
        return None
    return {
        "available": bool(changeset.get("available")),
        "kind": changeset.get("kind"),
        "status": changeset.get("status"),
        "base": changeset.get("base"),
        "summary": changeset.get("summary"),
    }


# ---------------------------------------------------------------------------
# Snapshot capture (read-only)


def _copy_eligible(category: str, path: str, size: int) -> bool:
    if category == _TABLE_CATEGORY:
        return _extension(path) in _TABLE_FORMATS and size <= MAX_TABLE_COPY_BYTES
    if category in _TEXT_COPY_CATEGORIES:
        return size <= MAX_TEXT_COPY_BYTES
    return False


def _capture_snapshot(
    project_root: Path,
    relative_state: str | None,
    generated_at: str,
    run_id: str,
) -> dict[str, Any]:
    visible, hidden_omitted = _walk_visible_files(project_root, ".")
    state_excluded = 0
    if relative_state:
        kept: list[str] = []
        for path in visible:
            if _under_prefix(path, relative_state):
                state_excluded += 1
            else:
                kept.append(path)
        visible = kept
    total_visible = len(visible)
    limitations: list[str] = []
    if hidden_omitted:
        limitations.append(
            f"{hidden_omitted} hidden, machinery, sensitive or non-regular path(s) were "
            "excluded from local-baseline tracking (names are not recorded)."
        )
    if state_excluded:
        limitations.append(
            f"{state_excluded} visible file(s) inside the state directory were excluded "
            "from local-baseline tracking."
        )
    selected = visible[:MAX_SNAPSHOT_FILES]
    if total_visible > MAX_SNAPSHOT_FILES:
        limitations.append(
            f"The local baseline tracks the first {MAX_SNAPSHOT_FILES} of "
            f"{total_visible} visible files (sorted by path); the remaining "
            f"{total_visible - MAX_SNAPSHOT_FILES} file(s) are not tracked and changes "
            "to them will not be detected."
        )

    entries: list[dict[str, Any]] = []
    entry_by_path: dict[str, dict[str, Any]] = {}
    candidate_bytes: dict[str, bytes] = {}
    modification_times = {}
    too_large: list[str] = []
    unreadable: list[str] = []
    hashed = 0
    for path in selected:
        target = project_root / path
        category = classify_material(path)
        size: int | None = None
        sha: str | None = None
        data: bytes | None = None
        try:
            if unsafe_member(project_root, target):
                raise OSError("Linked baseline source")
            metadata = target.stat()
            size = metadata.st_size
            modification_times[path] = metadata.st_mtime
        except OSError:
            unreadable.append(path)
        if size is not None and path not in unreadable:
            if size > MAX_HASH_BYTES:
                too_large.append(path)
            else:
                try:
                    data = target.read_bytes()
                except OSError:
                    unreadable.append(path)
                    data = None
                if data is not None:
                    # The captured bytes, not a possibly stale stat size, define
                    # this snapshot entry.
                    size = len(data)
                    sha = hashlib.sha256(data).hexdigest()
                    hashed += 1
                    if _copy_eligible(category, path, len(data)):
                        candidate_bytes[path] = data
        reason: str | None = None
        if sha is None:
            reason = "unreadable" if path in unreadable else "above_hash_cap"
        entry: dict[str, Any] = {
            "path": path,
            "category": category,
            "size_bytes": size,
            "sha256": sha,
            "content_object": None,
            "content_reason": reason,
        }
        entries.append(entry)
        entry_by_path[path] = entry

    above_table: list[str] = []
    above_text: list[str] = []
    not_text: list[str] = []
    not_copyable: list[str] = []
    for entry in entries:
        if entry["sha256"] is None or entry["content_reason"] is not None:
            continue
        path = entry["path"]
        category = entry["category"]
        size = entry["size_bytes"] or 0
        if path in candidate_bytes:
            continue
        if category == _TABLE_CATEGORY:
            if _extension(path) not in _TABLE_FORMATS:
                entry["content_reason"] = "not_copyable_format"
                not_copyable.append(path)
            elif size > MAX_TABLE_COPY_BYTES:
                entry["content_reason"] = "above_table_copy_cap"
                above_table.append(path)
            else:
                entry["content_reason"] = "category_not_copied"
        elif category in _TEXT_COPY_CATEGORIES:
            if size > MAX_TEXT_COPY_BYTES:
                entry["content_reason"] = "above_text_copy_cap"
                above_text.append(path)
            else:
                entry["content_reason"] = "category_not_copied"
        else:
            entry["content_reason"] = "category_not_copied"

    objects: dict[str, bytes] = {}
    object_bytes = 0
    budget_exceeded: list[str] = []
    candidates: list[tuple[int, str, bytes]] = []
    for path, data in candidate_bytes.items():
        entry = entry_by_path[path]
        if entry["category"] == _TABLE_CATEGORY:
            priority = 0
        else:
            priority = 1
            if _decode_text(data) is None:
                entry["content_reason"] = "not_text"
                not_text.append(path)
                continue
        candidates.append((priority, path, data))
    candidates.sort(key=lambda item: (item[0], item[1]))
    for _, path, data in candidates:
        entry = entry_by_path[path]
        sha = entry["sha256"]
        if sha in objects:
            entry["content_object"] = sha
            entry["content_reason"] = "copied"
            continue
        if (
            len(objects) >= MAX_TOTAL_OBJECTS
            or object_bytes + len(data) > MAX_TOTAL_OBJECT_BYTES
        ):
            entry["content_reason"] = "copy_budget"
            budget_exceeded.append(path)
            continue
        objects[sha] = data
        object_bytes += len(data)
        entry["content_object"] = sha
        entry["content_reason"] = "copied"
    candidate_bytes.clear()

    if unreadable:
        limitations.append(
            f"{len(unreadable)} visible file(s) could not be read; their size or SHA-256 "
            f"is unavailable and they are not tracked: {_short_list(unreadable)}."
        )
    if too_large:
        limitations.append(
            f"{len(too_large)} visible file(s) exceed the {_mib(MAX_HASH_BYTES)} MiB "
            f"SHA-256 hash cap and are not tracked in the local baseline: "
            f"{_short_list(too_large)}; changes to them will not be detected."
        )
    if above_table:
        limitations.append(
            f"{len(above_table)} result-table file(s) exceed the "
            f"{_mib(MAX_TABLE_COPY_BYTES)} MiB table content-copy cap and were hashed "
            f"without a content copy: {_short_list(above_table)}; table comparisons "
            "against the baseline are unavailable for them."
        )
    if above_text:
        limitations.append(
            f"{len(above_text)} code/config/research_record file(s) exceed the "
            f"{_mib(MAX_TEXT_COPY_BYTES)} MiB text content-copy cap and were hashed "
            f"without a content copy: {_short_list(above_text)}; code line counts or "
            "table comparisons against the baseline may be unavailable for them."
        )
    if not_text:
        limitations.append(
            f"{len(not_text)} text-category file(s) are binary or not valid UTF-8/UTF-16 "
            f"text and were not copied: {_short_list(not_text)}."
        )
    if not_copyable:
        limitations.append(
            f"{len(not_copyable)} result-table file(s) use formats without a parser "
            f"(supported: CSV, TSV, TAB, XLSX/XLSM, DTA) and were hashed without a "
            f"content copy: {_short_list(not_copyable)}; their rows are not parsed or "
            "compared."
        )
    if budget_exceeded:
        limitations.append(
            f"Local-baseline content-copy budget ({_mib(MAX_TOTAL_OBJECT_BYTES)} MiB / "
            f"{MAX_TOTAL_OBJECTS} objects) was reached; {len(budget_exceeded)} visible "
            f"file(s) were hashed without a content copy: {_short_list(budget_exceeded)}; "
            "table comparisons and code line counts that need this content are unavailable."
        )

    copied = sum(1 for entry in entries if entry["content_object"])
    content_omitted = sum(
        1 for entry in entries if entry["sha256"] and not entry["content_object"]
    )
    snapshot: dict[str, Any] = {
        "baseline_version": BASELINE_SNAPSHOT_VERSION,
        "kind": "local_baseline",
        "generated_at": generated_at,
        "run_id": run_id,
        "root": project_root.as_posix(),
        "caps": _caps(),
        "counts": {
            "visible_files_considered": total_visible,
            "snapshot_files": len(entries),
            "hashed_files": hashed,
            "too_large_files": len(too_large),
            "unreadable_files": len(unreadable),
            "content_copied_files": copied,
            "content_omitted_files": content_omitted,
            "object_count": len(objects),
            "object_bytes": object_bytes,
            "excluded_hidden_sensitive_paths": hidden_omitted,
            "excluded_state_dir_files": state_excluded,
        },
        "files": entries,
        "limitations": list(limitations),
    }
    return {"snapshot": snapshot, "objects": objects, "limitations": limitations,
            "modification_times": modification_times}


# ---------------------------------------------------------------------------
# Baseline load / validation / commit


def _validate_baseline_snapshot(
    snapshot: Any,
    baseline_dir: Path,
    project_root: Path,
    relative_state: str | None,
) -> dict[str, bytes]:
    """Validate a snapshot and return the bytes of every referenced object."""
    if not isinstance(snapshot, dict):
        raise _BaselineCorrupt("snapshot.json does not contain a JSON object")
    if snapshot.get("baseline_version") != BASELINE_SNAPSHOT_VERSION:
        raise _BaselineCorrupt(
            f"unsupported baseline_version {snapshot.get('baseline_version')!r}"
        )
    root_value = snapshot.get("root")
    if not isinstance(root_value, str) or not root_value:
        raise _BaselineCorrupt("snapshot.json has no project root")
    try:
        stored_root = Path(root_value).resolve()
    except (OSError, ValueError) as error:
        raise _BaselineCorrupt("snapshot.json has an unusable project root") from error
    if os.path.normcase(str(stored_root)) != os.path.normcase(str(project_root.resolve())):
        raise _BaselineCorrupt("the local baseline belongs to a different project root")
    run_id = snapshot.get("run_id")
    if run_id is not None and not isinstance(run_id, str):
        raise _BaselineCorrupt("snapshot.json has an invalid run_id")
    generated_at = snapshot.get("generated_at")
    if not isinstance(generated_at, str) or not generated_at:
        raise _BaselineCorrupt("snapshot.json has no generated_at timestamp")
    files = snapshot.get("files")
    if not isinstance(files, list):
        raise _BaselineCorrupt("snapshot.json files must be a list")

    objects_dir = baseline_dir / BASELINE_OBJECTS_NAME
    objects: dict[str, bytes] = {}
    seen: set[str] = set()
    retained = []
    for index, entry in enumerate(files):
        if not isinstance(entry, dict):
            raise _BaselineCorrupt(f"snapshot.json files[{index}] is not an object")
        path = entry.get("path")
        if not isinstance(path, str) or _safe_relative(path) != path:
            raise _BaselineCorrupt(f"snapshot.json files[{index}] has an unsafe path")
        if path in seen:
            raise _BaselineCorrupt(f"snapshot.json lists duplicate path {path!r}")
        seen.add(path)
        # Skip newly private entries before opening any old content objects.
        # Keep comparable records for the rest of the original project.
        if matches_any(path, CREDENTIAL_PATHS, ignore_case=True):
            continue
        retained.append(entry)
        if not _is_visible(path):
            raise _BaselineCorrupt(
                f"snapshot.json lists a hidden or sensitive path in files[{index}]"
            )
        if relative_state and _under_prefix(path, relative_state):
            raise _BaselineCorrupt(
                f"snapshot.json lists a state-directory path in files[{index}]"
            )
        category = entry.get("category")
        if not isinstance(category, str) or not category:
            raise _BaselineCorrupt(f"snapshot.json files[{index}] has no category")
        size = entry.get("size_bytes")
        if size is not None and (
            not isinstance(size, int) or isinstance(size, bool) or size < 0
        ):
            raise _BaselineCorrupt(f"snapshot.json files[{index}] has an invalid size_bytes")
        sha = entry.get("sha256")
        if sha is not None and not (isinstance(sha, str) and _HEX64.match(sha)):
            raise _BaselineCorrupt(f"snapshot.json files[{index}] has an invalid sha256")
        obj = entry.get("content_object")
        if obj is not None:
            if not (isinstance(obj, str) and _HEX64.match(obj)):
                raise _BaselineCorrupt(
                    f"snapshot.json files[{index}] has an invalid content_object"
                )
            if sha != obj:
                raise _BaselineCorrupt(
                    f"snapshot.json files[{index}] content_object does not match sha256"
                )
            if obj not in objects:
                object_path = objects_dir / obj
                if is_redirect(object_path) or not object_path.is_file():
                    raise _BaselineCorrupt(
                        f"local-baseline content object {obj[:12]} is missing"
                    )
                try:
                    data = object_path.read_bytes()
                except OSError as error:
                    raise _BaselineCorrupt(
                        f"local-baseline content object {obj[:12]} could not be read "
                        f"({error})"
                    ) from error
                if hashlib.sha256(data).hexdigest() != obj:
                    raise _BaselineCorrupt(
                        f"local-baseline content object {obj[:12]} is corrupt"
                    )
                objects[obj] = data
            if isinstance(size, int) and len(objects[obj]) != size:
                raise _BaselineCorrupt(
                    f"snapshot.json files[{index}] size does not match its content object"
                )
        reason = entry.get("content_reason")
        if reason is not None and not isinstance(reason, str):
            raise _BaselineCorrupt(
                f"snapshot.json files[{index}] has an invalid content_reason"
            )
    snapshot["files"] = retained
    return objects


def _load_baseline(
    baseline_dir: Path,
    project_root: Path,
    relative_state: str | None,
) -> tuple[dict[str, Any] | None, dict[str, bytes], str, str | None]:
    """Return ``(snapshot, objects, status, reason)``; status is ok/absent/corrupt."""
    if not baseline_dir.exists():
        return None, {}, "absent", None
    if not baseline_dir.is_dir():
        return None, {}, "corrupt", "the local baseline path is not a directory"
    snapshot_path = baseline_dir / BASELINE_SNAPSHOT_NAME
    if not snapshot_path.is_file():
        try:
            has_content = any(baseline_dir.iterdir())
        except OSError as error:
            return None, {}, "corrupt", f"the local baseline directory could not be read ({error})"
        if not has_content:
            return None, {}, "absent", None
        return (
            None,
            {},
            "corrupt",
            "snapshot.json is missing from the local baseline directory",
        )
    try:
        text = snapshot_path.read_text(encoding="utf-8")
        snapshot = json.loads(text)
    except (OSError, UnicodeError, ValueError) as error:
        return None, {}, "corrupt", f"snapshot.json could not be read as JSON ({error})"
    try:
        objects = _validate_baseline_snapshot(
            snapshot, baseline_dir, project_root, relative_state
        )
    except _BaselineCorrupt as error:
        return None, {}, "corrupt", str(error)
    return snapshot, objects, "ok", None


def commit_workspace_baseline(prepared: Mapping[str, Any]) -> dict[str, Any]:
    """Write the prepared snapshot + content objects, then prune unreferenced objects.

    Call this only after the run's report and run record have been written.
    Objects are written first, then ``snapshot.json`` is atomically replaced,
    and only then are objects not referenced by the new snapshot removed.
    """
    try:
        baseline_dir = Path(prepared["baseline_dir"])
        snapshot = prepared["snapshot"]
        objects = prepared.get("objects") or {}
        objects_dir = baseline_dir / BASELINE_OBJECTS_NAME
        objects_dir.mkdir(parents=True, exist_ok=True)
        for name in sorted(objects):
            data = objects[name]
            target = objects_dir / name
            if is_redirect(target):
                raise WorkspaceError("Refusing a linked baseline object")
            if target.is_file():
                try:
                    if target.read_bytes() == data:
                        continue
                except OSError:
                    pass
            temp = objects_dir / f".{name}.tmp-{os.getpid()}"
            with temp.open("xb") as stream:
                stream.write(data)
            os.replace(temp, target)
        referenced = {
            entry["content_object"]
            for entry in snapshot.get("files", [])
            if entry.get("content_object")
        }
        snapshot_path = baseline_dir / BASELINE_SNAPSHOT_NAME
        temp = baseline_dir / f".{BASELINE_SNAPSHOT_NAME}.tmp-{os.getpid()}"
        with temp.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
        os.replace(temp, snapshot_path)
        pruned = 0
        for entry in list(objects_dir.iterdir()):
            if entry.is_file() and entry.name not in referenced:
                try:
                    entry.unlink()
                    pruned += 1
                except OSError:
                    pass
    except OSError as error:
        raise WorkspaceError(f"could not update the local baseline: {error}") from error
    object_bytes = sum(len(objects[name]) for name in referenced if name in objects)
    return {
        "baseline_dir": str(baseline_dir.resolve()),
        "snapshot": str(snapshot_path.resolve()),
        "objects": len(referenced),
        "object_bytes": object_bytes,
        "pruned_objects": pruned,
        "run_id": snapshot.get("run_id"),
    }


# ---------------------------------------------------------------------------
# Shared table comparison helpers (table_diff is imported lazily so the module
# can be imported before the shared comparator lands)


def _table_api() -> Any:
    from . import table_diff

    return table_diff


def _table_side(data: bytes | None, path: str, size: int | None) -> dict[str, Any]:
    return _table_api().table_side_from_bytes(data, path, size=size)


def _compare_table_sides(
    old_side: Mapping[str, Any] | None,
    new_side: Mapping[str, Any] | None,
    *,
    path: str,
    change: str,
    rename_from: str | None,
    old_oid: str | None,
    new_oid: str | None,
    table_keys: Sequence[str] | None,
    limitations: list[str],
) -> tuple[dict[str, Any], int]:
    return _table_api().compare_table_sides(
        old_side,
        new_side,
        path=path,
        change=change,
        rename_from=rename_from,
        old_oid=old_oid,
        new_oid=new_oid,
        round_id="",
        table_keys=table_keys,
        limitations=limitations,
    )


# ---------------------------------------------------------------------------
# Git working tree vs HEAD


def _git_unavailable(base: Mapping[str, Any], reason: str) -> dict[str, Any]:
    note = f"Git working-tree comparison is unavailable: {reason}."
    result = _empty_changeset(
        available=False,
        kind="git_working_tree",
        status="unavailable",
        base=base,
        notes=[note],
        limitations=[note],
    )
    result["statements"] = not_compared_statements(
        "git_unavailable",
        note="Git working-tree history was unavailable, so no statement comparison was performed.",
    )
    return result


def _filter_state_entries(
    entries: Sequence[Mapping[str, Any]], relative_state: str | None
) -> tuple[list[dict[str, Any]], int, int]:
    """Apply the state-directory exclusion to already-visible tracked entries."""
    if not relative_state:
        return [dict(entry) for entry in entries], 0, 0
    kept: list[dict[str, Any]] = []
    omitted = 0
    crossed = 0
    for entry in entries:
        item = dict(entry)
        change = item["change"]
        if change == "renamed":
            old_in = _under_prefix(str(item["old"]), relative_state)
            new_in = _under_prefix(str(item["new"]), relative_state)
            if old_in and new_in:
                omitted += 1
            elif new_in:
                item.update({"change": "removed", "path": item["old"], "new": None, "new_raw": None})
                kept.append(item)
                crossed += 1
            elif old_in:
                item.update({"change": "added", "path": item["new"], "old": None, "old_raw": None})
                kept.append(item)
                crossed += 1
            else:
                kept.append(item)
        elif _under_prefix(str(item["path"]), relative_state):
            omitted += 1
        else:
            kept.append(item)
    return kept, omitted, crossed


def _build_working_state(
    project_root: Path,
    relative_state: str | None,
    table_keys: Sequence[str] | None,
) -> dict[str, Any]:
    repo = _inspect_repo(project_root)
    if repo is None:
        note = (
            "Not a Git work tree: working_state is unavailable. Use since_last_run "
            "(local baseline) for change monitoring."
        )
        result = _empty_changeset(
            available=False,
            kind=None,
            status="unavailable",
            base=_base_none(),
            notes=[note],
            limitations=[
                "Git working-tree comparison is unavailable because the project root "
                "is not inside a Git work tree (or git is not installed); "
                "since_last_run still covers local-baseline changes."
            ],
        )
        result["statements"] = not_compared_statements(
            "not_a_git_work_tree",
            note="Not a Git work tree; working-state text comparison is unavailable.",
        )
        return result

    top: Path = repo["top"]
    prefix: str = repo["prefix"]
    head_text = _git_text(["rev-parse", "--verify", "--quiet", "HEAD^{commit}"], top)
    head = head_text.strip() if head_text else None
    head_info = _commit_info(repo, head) if head else None
    if head and head_info is None:
        return _git_unavailable(_base_none(), "the HEAD commit could not be read")
    base = _head_base(head, head_info)
    unborn = head is None

    tree_project: dict[str, dict[str, Any]] = {}
    entries: list[dict[str, Any]] = []
    untracked_set: set[str] = set()
    numstat: dict[str, dict[str, tuple[int | None, int | None]]] | None = None
    omitted_hidden = 0
    omitted_state = 0
    omitted_nonregular = 0
    crossed_state = 0
    crossed_hidden = 0
    unverified_readd = 0

    def read_head_file(rel: str, cap: int) -> tuple[bytes | None, int | None, str | None]:
        info = tree_project.get(rel)
        if not info:
            return None, None, None
        size = info.get("size")
        oid = info.get("oid")
        if info.get("type") != "blob" or not isinstance(oid, str):
            return None, size if isinstance(size, int) else None, oid if isinstance(oid, str) else None
        if isinstance(size, int) and size > cap:
            return None, size, oid
        data = _git_bytes(["cat-file", "blob", oid], top)
        return data, size if isinstance(size, int) else None, oid

    if unborn:
        listing = _git_bytes(
            ["ls-files", "-z", "--cached", "--others", "--exclude-standard"], top
        )
        if listing is None:
            return _git_unavailable(base, "git ls-files could not list the working tree")
        for raw in _nul_paths(listing):
            rel = _strip_prefix(raw, prefix)
            if rel is None:
                continue
            if not _is_visible(rel):
                omitted_hidden += 1
                continue
            if _under_prefix(rel, relative_state):
                omitted_state += 1
                continue
            target = project_root / rel
            if not unsafe_member(project_root, target) and not target.exists():
                # Staged in the index but deleted from the working tree: it is
                # absent from both sides of the HEAD (empty) -> working tree
                # comparison, so there is no visible working-tree addition.
                continue
            if unsafe_member(project_root, target) or not target.is_file():
                omitted_nonregular += 1
                continue
            untracked_set.add(rel)
        for rel in sorted(untracked_set):
            entries.append(
                {
                    "change": "added",
                    "path": rel,
                    "old": None,
                    "new": rel,
                    "old_raw": None,
                    "new_raw": None,
                    "origin": "unborn",
                }
            )
    else:
        raw_status = _git_bytes(
            ["diff", "HEAD", "--name-status", "-z", "-M", "--no-ext-diff", "--no-textconv"],
            top,
        )
        if raw_status is None:
            return _git_unavailable(base, "git diff HEAD --name-status failed")
        raw_numstat = _git_bytes(
            ["diff", "HEAD", "--numstat", "-z", "-M", "--no-ext-diff", "--no-textconv"],
            top,
        )
        raw_untracked = _git_bytes(
            ["ls-files", "--others", "--exclude-standard", "-z"], top
        )
        if raw_untracked is None:
            return _git_unavailable(base, "git ls-files --others failed")
        tree = _ls_tree(repo, head)
        if tree is None:
            return _git_unavailable(base, "git ls-tree HEAD failed")
        for raw, info in tree.items():
            rel = _strip_prefix(raw, prefix)
            if rel is not None:
                tree_project[rel] = info
        tracked, omitted_hidden, crossed_hidden = _map_changed_entries(
            _parse_name_status(raw_status), prefix
        )
        tracked, state_omitted, crossed_state2 = _filter_state_entries(
            tracked, relative_state
        )
        omitted_state += state_omitted
        crossed_state += crossed_state2
        numstat = _parse_numstat(raw_numstat) if raw_numstat is not None else None

        for raw in _nul_paths(raw_untracked):
            rel = _strip_prefix(raw, prefix)
            if rel is None:
                continue
            if not _is_visible(rel):
                omitted_hidden += 1
                continue
            if _under_prefix(rel, relative_state):
                omitted_state += 1
                continue
            target = project_root / rel
            if unsafe_member(project_root, target) or not target.is_file():
                omitted_nonregular += 1
                continue
            untracked_set.add(rel)

        # A path removed from the index/HEAD but still on disk as an untracked
        # file is a working-tree state change only if its content differs.
        removed_map = {
            str(item["path"]): item for item in tracked if item["change"] == "removed"
        }
        reconciled: list[dict[str, Any]] = []
        handled_removed: set[str] = set()
        unverified_readd = 0
        for path in sorted(set(removed_map) & untracked_set):
            removed_entry = removed_map[path]
            handled_removed.add(path)
            untracked_set.discard(path)
            old_data, _, _ = read_head_file(path, MAX_HASH_BYTES)
            new_data, _ = _disk_bytes(project_root, path, MAX_HASH_BYTES)
            if (
                old_data is not None
                and new_data is not None
                and hashlib.sha256(old_data).hexdigest()
                == hashlib.sha256(new_data).hexdigest()
            ):
                continue
            if old_data is None or new_data is None:
                unverified_readd += 1
            reconciled.append(
                {
                    "change": "modified",
                    "path": path,
                    "old": path,
                    "new": path,
                    "old_raw": removed_entry.get("old_raw"),
                    "new_raw": None,
                    "origin": "reconciled",
                }
            )
        if reconciled:
            tracked = [
                item
                for item in tracked
                if not (
                    item["change"] == "removed" and str(item["path"]) in handled_removed
                )
            ]
            tracked.extend(reconciled)

        # Untracked files that are exact-content renames of a removed tracked
        # file are paired when the match is one-to-one; Git detects renames only
        # among tracked paths.
        removed_remaining = [
            item for item in tracked if item["change"] == "removed"
        ]
        if removed_remaining and untracked_set:
            removed_by_sha: dict[str, list[str]] = {}
            for item in removed_remaining:
                old_data, _, _ = read_head_file(str(item["old"]), MAX_HASH_BYTES)
                if old_data is not None:
                    digest = hashlib.sha256(old_data).hexdigest()
                    removed_by_sha.setdefault(digest, []).append(str(item["path"]))
            added_by_sha: dict[str, list[str]] = {}
            for path in sorted(untracked_set):
                new_data, _ = _disk_bytes(project_root, path, MAX_HASH_BYTES)
                if new_data is not None:
                    digest = hashlib.sha256(new_data).hexdigest()
                    added_by_sha.setdefault(digest, []).append(path)
            renamed_entries: list[dict[str, Any]] = []
            for digest in sorted(set(removed_by_sha) & set(added_by_sha)):
                old_paths = removed_by_sha[digest]
                new_paths = added_by_sha[digest]
                if len(old_paths) != 1 or len(new_paths) != 1:
                    continue
                old_path = old_paths[0]
                new_path = new_paths[0]
                removed_entry = removed_map[old_path]
                renamed_entries.append(
                    {
                        "change": "renamed",
                        "path": new_path,
                        "old": old_path,
                        "new": new_path,
                        "old_raw": removed_entry.get("old_raw"),
                        "new_raw": None,
                        "origin": "untracked_rename",
                    }
                )
                handled_removed.add(old_path)
                untracked_set.discard(new_path)
            if renamed_entries:
                tracked = [
                    item
                    for item in tracked
                    if not (
                        item["change"] == "removed"
                        and str(item["path"]) in handled_removed
                    )
                ]
                tracked.extend(renamed_entries)

        for path in sorted(untracked_set):
            tracked.append(
                {
                    "change": "added",
                    "path": path,
                    "old": None,
                    "new": path,
                    "old_raw": None,
                    "new_raw": None,
                    "origin": "untracked",
                }
            )
        entries = sorted(
            tracked, key=lambda item: (str(item["path"]), str(item["change"]), str(item.get("old") or ""))
        )

    added = sorted(str(item["path"]) for item in entries if item["change"] == "added")
    modified = sorted(str(item["path"]) for item in entries if item["change"] == "modified")
    removed = sorted(str(item["path"]) for item in entries if item["change"] == "removed")
    renamed = sorted(
        (
            {"from": str(item["old"]), "to": str(item["new"])}
            for item in entries
            if item["change"] == "renamed"
        ),
        key=lambda item: (item["to"], item["from"]),
    )
    files = {
        "added": added,
        "modified": modified,
        "removed": removed,
        "renamed": renamed,
    }
    file_total = len(added) + len(modified) + len(removed) + len(renamed)
    status = "changed" if file_total else "clean"
    short = head[:8] if head else ""
    notes: list[str] = []
    limitations: list[str] = []
    if omitted_hidden or omitted_state or omitted_nonregular:
        notes.append(
            "Excluded from working-state comparison: "
            f"{omitted_hidden + omitted_state + omitted_nonregular} changed path(s) "
            "were hidden/machinery, sensitive, state-directory or non-regular "
            "(names are not shown)."
        )
    if crossed_hidden or crossed_state:
        notes.append(
            f"{crossed_hidden + crossed_state} renamed file(s) crossed the hidden/sensitive "
            "or state-directory filter and were reported as added or removed."
        )
    if unverified_readd:
        notes.append(
            f"{unverified_readd} path(s) were removed from the index but remain on disk "
            "as untracked files; their content could not be hashed, so they are "
            "reported as modified."
        )
        limitations.append(
            f"Working state: {unverified_readd} re-added untracked path(s) exceeded the "
            f"{_mib(MAX_HASH_BYTES)} MiB hash/content cap; they are reported as modified "
            "without a verified content comparison."
        )

    table_candidates = [
        item for item in entries if classify_material(str(item["path"])) == _TABLE_CATEGORY
    ]
    table_candidates.sort(key=lambda item: str(item["path"]))
    tables: list[dict[str, Any]] = []
    numeric_rows_list: list[int] = []
    table_limit_dropped = 0
    if len(table_candidates) > MAX_TABLES_PER_ROUND:
        table_limit_dropped = len(table_candidates) - MAX_TABLES_PER_ROUND
        table_candidates = table_candidates[:MAX_TABLES_PER_ROUND]
        notes.append(
            f"{table_limit_dropped} changed result-table file(s) were not compared "
            f"because the table cap is {MAX_TABLES_PER_ROUND} (sorted by path)."
        )
        limitations.append(
            f"Working state: {table_limit_dropped} changed result-table file(s) beyond "
            f"the first {MAX_TABLES_PER_ROUND} (sorted by path) were not compared."
        )
    for item in table_candidates:
        change = str(item["change"])
        old_rel = str(item["old"]) if change in ("modified", "removed", "renamed") else None
        new_rel = str(item["new"]) if change in ("added", "modified", "renamed") else None
        old_bytes: bytes | None = None
        old_size: int | None = None
        old_oid: str | None = None
        if old_rel is not None:
            old_bytes, old_size, old_oid = read_head_file(old_rel, MAX_TABLE_COPY_BYTES)
        new_bytes: bytes | None = None
        new_size: int | None = None
        if new_rel is not None:
            new_bytes, new_size = _disk_bytes(project_root, new_rel, MAX_TABLE_COPY_BYTES)
        old_side = (
            None
            if change == "added"
            else _table_side(old_bytes, old_rel or str(item["path"]), old_size)
        )
        new_side = (
            None
            if change == "removed"
            else _table_side(new_bytes, new_rel or str(item["path"]), new_size)
        )
        entry, numeric_rows = _compare_table_sides(
            old_side,
            new_side,
            path=str(item["path"]),
            change=change,
            rename_from=old_rel if change == "renamed" else None,
            old_oid=old_oid,
            new_oid=None,
            table_keys=table_keys,
            limitations=limitations,
        )
        tables.append(entry)
        numeric_rows_list.append(numeric_rows)
    notes.extend(_table_matching_notes(tables))

    code_entries = [
        item
        for item in entries
        if classify_material(str(item["path"])) in _CODE_CATEGORIES
    ]
    code_changed = len(code_entries)
    code_added: int | None = 0
    code_removed: int | None = 0
    if code_changed:
        total_added = 0
        total_removed = 0
        missing_stats = 0
        binary_code = 0
        has_tracked = any(item.get("origin", "tracked") == "tracked" for item in code_entries)
        if numstat is None and has_tracked:
            code_added = None
            code_removed = None
            notes.append(
                "git diff --numstat was not available; added/removed line counts for "
                "code/config files are null."
            )
        else:
            for item in code_entries:
                origin = str(item.get("origin", "tracked"))
                change = str(item["change"])
                file_added: int | None = 0
                file_removed: int | None = 0
                if origin == "untracked_rename":
                    pass
                elif origin == "reconciled":
                    old_data, _, _ = read_head_file(str(item["old"]), MAX_HASH_BYTES)
                    new_data, _ = _disk_bytes(project_root, str(item["new"]), MAX_HASH_BYTES)
                    counts = _diff_line_counts(old_data, new_data)
                    if counts is None:
                        missing_stats += 1
                        continue
                    file_added, file_removed = counts
                elif origin in ("untracked", "unborn"):
                    data, _ = _disk_bytes(project_root, str(item["new"]), MAX_HASH_BYTES)
                    if data is None:
                        missing_stats += 1
                        continue
                    lines = _count_lines(data)
                    if lines is None:
                        binary_code += 1
                        continue
                    file_added, file_removed = lines, 0
                else:
                    if numstat is None:
                        missing_stats += 1
                        continue
                    if change == "removed":
                        stats = numstat["old"].get(item.get("old_raw"))
                    else:
                        stats = numstat["new"].get(item.get("new_raw"))
                        if stats is None:
                            stats = numstat["old"].get(item.get("old_raw"))
                    if stats is None:
                        missing_stats += 1
                        continue
                    file_added, file_removed = stats
                    if file_added is None or file_removed is None:
                        binary_code += 1
                        continue
                total_added += file_added or 0
                total_removed += file_removed or 0
            if missing_stats:
                code_added = None
                code_removed = None
                notes.append(
                    f"numstat or file content was unavailable for {missing_stats} of "
                    f"{code_changed} changed code/config file(s); added/removed line "
                    "totals are null."
                )
                limitations.append(
                    f"Working state: line statistics were unavailable for "
                    f"{missing_stats} changed code/config file(s); added/removed line "
                    "totals are null."
                )
            else:
                code_added = total_added
                code_removed = total_removed
            if binary_code:
                notes.append(
                    f"{binary_code} changed code/config file(s) are binary; their "
                    "added/removed line counts are unavailable and contribute 0 to the totals."
                )

    if unborn:
        if status == "changed":
            notes.insert(
                0,
                "The repository has no HEAD commit yet: every visible non-ignored file "
                "is reported as added relative to an empty HEAD.",
            )
        else:
            notes.insert(
                0,
                "The repository has no HEAD commit and no visible non-ignored files; "
                "the working tree is clean relative to an empty HEAD.",
            )
    elif status == "changed":
        notes.insert(
            0,
            f"Git working tree differs from HEAD {short}: {len(added)} added, "
            f"{len(modified)} modified, {len(removed)} removed, {len(renamed)} renamed "
            "visible file(s).",
        )
    else:
        notes.insert(
            0,
            f"Git working tree matches HEAD {short}; no visible staged, unstaged or "
            "untracked changes were detected.",
        )
    limitations.insert(
        0,
        f"Git working-tree comparison uses HEAD ({short or 'no HEAD commit'}) as the "
        "base and covers visible staged, unstaged and untracked non-ignored files; "
        "hidden/machinery, sensitive and state-directory paths are excluded and "
        "Git-ignored files are not included.",
    )
    limitations.append(
        "Code/config line counts use git diff --numstat for tracked changes; untracked "
        "text code/config files are counted as added lines; binary files contribute 0 "
        "and are noted."
    )
    limitations.append(
        "Renames are detected by Git for tracked paths (staged or unstaged); an "
        "untracked destination is paired as a rename only when its content exactly "
        "matches the removed tracked file."
    )
    if unborn:
        statements_block = not_compared_statements(
            "no_baseline",
            note="The repository has no HEAD commit; working-state text comparison has no baseline.",
        )
    else:
        old_version = f"HEAD:{head[:12]}" if head else "HEAD"
        new_version = "working_tree"
        budget = new_budget()
        old_docs: dict[str, Any] = {}
        new_docs: dict[str, Any] = {}
        rename_pairs: list[tuple[str, str]] = []
        old_paths: set[str] = set()
        new_paths: set[str] = set()
        for item in entries:
            change = str(item.get("change"))
            path = str(item.get("path") or "")
            old_rel = (
                str(item.get("old") or path)
                if change in ("modified", "renamed", "removed")
                else None
            )
            new_rel = (
                str(item.get("new") or path)
                if change in ("modified", "renamed", "added")
                else None
            )
            old_ok = bool(
                old_rel
                and _is_visible(old_rel)
                and _statements.is_statement_text_path(old_rel)
            )
            new_ok = bool(
                new_rel
                and _is_visible(new_rel)
                and _statements.is_statement_text_path(new_rel)
            )
            if old_ok and old_rel is not None:
                old_paths.add(old_rel)
            if new_ok and new_rel is not None:
                new_paths.add(new_rel)
            if change == "renamed" and old_ok and new_ok and old_rel and new_rel:
                rename_pairs.append((old_rel, new_rel))
        old_sorted = sorted(old_paths)
        new_sorted = sorted(new_paths)
        dropped = max(
            len(old_sorted) - _statements.MAX_FILES_PER_COMPARE,
            len(new_sorted) - _statements.MAX_FILES_PER_COMPARE,
            0,
        )
        old_sorted = old_sorted[: _statements.MAX_FILES_PER_COMPARE]
        new_sorted = new_sorted[: _statements.MAX_FILES_PER_COMPARE]
        included_old = set(old_sorted)
        included_new = set(new_sorted)
        rename_pairs = [
            (old, new)
            for old, new in rename_pairs
            if old in included_old and new in included_new
        ]
        for rel in old_sorted:
            info = tree_project.get(rel)
            if info is None:
                old_docs[rel] = {
                    "text": None,
                    "problem": "missing",
                    "provided": True,
                    "version": old_version,
                }
                continue
            if info.get("type") != "blob":
                old_docs[rel] = {
                    "text": None,
                    "problem": "not_regular",
                    "provided": True,
                    "version": old_version,
                }
                continue
            size = info.get("size")
            if isinstance(size, int) and size > _statements.MAX_STATEMENT_BYTES:
                old_docs[rel] = {
                    "text": None,
                    "problem": "above_size_cap",
                    "provided": True,
                    "version": old_version,
                }
                continue
            data, size, _ = read_head_file(rel, _statements.MAX_STATEMENT_BYTES)
            if data is None:
                old_docs[rel] = {
                    "text": None,
                    "problem": "unreadable",
                    "provided": True,
                    "version": old_version,
                }
                continue
            if not charge_budget(budget, data):
                old_docs[rel] = {
                    "text": None,
                    "problem": "budget_exceeded",
                    "provided": True,
                    "version": old_version,
                }
                continue
            text, problem = decode_text_bytes(data)
            old_docs[rel] = {
                "text": text,
                "problem": problem,
                "provided": True,
                "version": old_version,
            }
        for rel in new_sorted:
            new_docs[rel] = _disk_statement_doc(
                project_root, rel, version=new_version, budget=budget
            )
        extra_limitations: list[str] = []
        if dropped:
            extra_limitations.append(
                f"Working state: statement comparison was limited to "
                f"{_statements.MAX_FILES_PER_COMPARE} text files per side "
                f"({dropped} path(s) beyond the cap were not read for statements)."
            )
        statements_block = _statements.compare_statement_files(
            old_docs,
            new_docs,
            old_version=old_version,
            new_version=new_version,
            rename_pairs=rename_pairs,
            limitations=extra_limitations,
        )
    dest_paths = sorted(
        set(added) | set(modified) | set(removed) | {item["to"] for item in renamed}
    )
    return {
        "available": True,
        "kind": "git_working_tree",
        "status": status,
        "base": base,
        "files": files,
        "categories": _category_map(dest_paths),
        "code": {
            "changed_files": code_changed,
            "added_lines": code_added,
            "removed_lines": code_removed,
        },
        "tables": tables,
        "summary": _summarize(files, tables, numeric_rows_list),
        "notes": notes,
        "limitations": limitations,
        "statements": statements_block,
    }


# ---------------------------------------------------------------------------
# Local baseline comparison


def _baseline_object(objects: Mapping[str, bytes], entry: Mapping[str, Any] | None) -> bytes | None:
    if not entry:
        return None
    obj = entry.get("content_object")
    if not isinstance(obj, str):
        return None
    return objects.get(obj)


def _current_file_bytes(
    project_root: Path,
    entry: Mapping[str, Any] | None,
    objects: Mapping[str, bytes],
) -> tuple[bytes | None, int | None]:
    if not entry:
        return None, None
    size = entry.get("size_bytes")
    obj = entry.get("content_object")
    if isinstance(obj, str) and obj in objects:
        return objects[obj], size if isinstance(size, int) else None
    sha = entry.get("sha256")
    if not isinstance(sha, str) or not isinstance(size, int):
        return None, size if isinstance(size, int) else None
    category = entry.get("category")
    if category == _TABLE_CATEGORY:
        cap = MAX_TABLE_COPY_BYTES
    elif category in _TEXT_COPY_CATEGORIES:
        cap = MAX_TEXT_COPY_BYTES
    else:
        return None, size
    if size > cap:
        return None, size
    path = entry.get("path")
    if not isinstance(path, str):
        return None, size
    try:
        if unsafe_member(project_root, project_root / path):
            return None, size
        data = (project_root / path).read_bytes()
    except OSError:
        return None, size
    if hashlib.sha256(data).hexdigest() != sha:
        return None, size
    return data, size


def _build_since_last_run(
    project_root: Path,
    baseline_dir: Path,
    relative_state: str | None,
    table_keys: Sequence[str] | None,
    new_snapshot: Mapping[str, Any],
    new_objects: Mapping[str, bytes],
) -> tuple[dict[str, Any], dict[str, Any]]:
    old_snapshot, old_objects, load_status, reason = _load_baseline(
        baseline_dir, project_root, relative_state
    )
    capture_limitations = list(new_snapshot.get("limitations") or [])
    if load_status == "absent":
        notes = [
            "First Basic run: no previous local baseline existed, so no change "
            "comparison was performed.",
            "A local baseline was established by this successful run; later runs "
            "compare the previous baseline with the current working tree.",
        ]
        changeset = _empty_changeset(
            available=True,
            kind="local_baseline",
            status="baseline_established",
            base=_base_none(),
            notes=notes,
            limitations=[
                _STANDARD_BASELINE_LIMITATION,
                *capture_limitations,
            ],
        )
        changeset["statements"] = not_compared_statements(
            "no_baseline",
            note=(
                "First Basic run: there is no previous local text baseline, so no "
                "statement comparison was performed; this run establishes the baseline."
            ),
        )
        return (
            changeset,
            {"status": "absent", "run_id": None, "generated_at": None},
        )
    if load_status == "corrupt":
        notes = [
            f"The previous local baseline could not be used ({reason}); no change "
            "comparison was performed.",
            "This successful run re-establishes the local baseline from the current "
            "working tree.",
        ]
        changeset = _empty_changeset(
            available=False,
            kind="local_baseline",
            status="unavailable",
            base=_base_none(),
            notes=notes,
            limitations=[
                f"Local baseline unavailable: {reason}. No changes were inferred "
                "from it; the baseline was re-established by this run.",
                _STANDARD_BASELINE_LIMITATION,
                *capture_limitations,
            ],
        )
        changeset["statements"] = not_compared_statements(
            "baseline_unavailable",
            note=(
                "The previous local baseline was unavailable, so no statement "
                "comparison was performed; absence of a comparison is not unchanged."
            ),
        )
        return (
            changeset,
            {"status": "corrupt", "run_id": None, "generated_at": None, "reason": reason},
        )
    assert old_snapshot is not None

    old_by_path = {str(entry["path"]): entry for entry in old_snapshot["files"]}
    new_by_path = {str(entry["path"]): entry for entry in new_snapshot["files"]}
    old_paths = set(old_by_path)
    new_paths = set(new_by_path)
    added_paths: list[str] = []
    removed_paths: list[str] = []
    modified_paths: list[str] = []
    unverified: list[str] = []
    for path in sorted(old_paths | new_paths):
        old_entry = old_by_path.get(path)
        new_entry = new_by_path.get(path)
        if old_entry is not None and new_entry is not None:
            old_sha = old_entry.get("sha256")
            new_sha = new_entry.get("sha256")
            if old_sha and new_sha:
                if old_sha != new_sha:
                    modified_paths.append(path)
            else:
                unverified.append(path)
        elif old_entry is not None:
            if old_entry.get("sha256"):
                removed_paths.append(path)
            else:
                unverified.append(path)
        elif new_entry is not None:
            if new_entry.get("sha256"):
                added_paths.append(path)
            else:
                unverified.append(path)

    removed_by_sha: dict[str, list[str]] = {}
    for path in removed_paths:
        removed_by_sha.setdefault(str(old_by_path[path]["sha256"]), []).append(path)
    added_by_sha: dict[str, list[str]] = {}
    for path in added_paths:
        added_by_sha.setdefault(str(new_by_path[path]["sha256"]), []).append(path)
    renamed_pairs: list[tuple[str, str]] = []
    ambiguous_renames = False
    paired_added: set[str] = set()
    paired_removed: set[str] = set()
    for digest in sorted(set(removed_by_sha) & set(added_by_sha)):
        old_list = removed_by_sha[digest]
        new_list = added_by_sha[digest]
        if len(old_list) == 1 and len(new_list) == 1:
            renamed_pairs.append((old_list[0], new_list[0]))
            paired_removed.add(old_list[0])
            paired_added.add(new_list[0])
        else:
            ambiguous_renames = True
    added_paths = [path for path in added_paths if path not in paired_added]
    removed_paths = [path for path in removed_paths if path not in paired_removed]
    renamed_pairs.sort(key=lambda pair: (pair[1], pair[0]))
    files = {
        "added": sorted(added_paths),
        "modified": sorted(modified_paths),
        "removed": sorted(removed_paths),
        "renamed": [{"from": old, "to": new} for old, new in renamed_pairs],
    }
    added = files["added"]
    modified = files["modified"]
    removed = files["removed"]
    renamed = files["renamed"]
    file_total = len(added) + len(modified) + len(removed) + len(renamed)
    status = "changed" if file_total else "clean"
    previous = {
        "status": "ok",
        "run_id": old_snapshot.get("run_id"),
        "generated_at": old_snapshot.get("generated_at"),
    }
    base = _previous_base(old_snapshot)
    prev_run = old_snapshot.get("run_id")
    prev_label = f"Basic run {prev_run}" if prev_run else "the previous Basic run"
    notes = []
    limitations = [
        _STANDARD_BASELINE_LIMITATION,
        _BASELINE_RENAME_LIMITATION,
        _BASELINE_CODE_LIMITATION,
        *capture_limitations,
    ]
    if unverified:
        limitations.append(
            f"{len(unverified)} visible file(s) could not be compared because their "
            f"SHA-256 hash was unavailable in the previous baseline or current tree "
            f"(above the {_mib(MAX_HASH_BYTES)} MiB hash cap or unreadable): "
            f"{_short_list(unverified)}. Changes to them may not be detected."
        )
    if ambiguous_renames:
        limitations.append(
            "Some added and removed files shared identical content in groups that "
            "were not one-to-one; they were reported as additions and removals rather "
            "than renames."
        )
    old_counts = old_snapshot.get("counts")
    if isinstance(old_counts, Mapping):
        old_considered = old_counts.get("visible_files_considered")
        if isinstance(old_considered, int) and old_considered > len(old_snapshot["files"]):
            limitations.append(
                f"The previous local baseline tracked only {len(old_snapshot['files'])} "
                f"of {old_considered} visible files due to the {MAX_SNAPSHOT_FILES}-file "
                "cap; files newly entering the tracked set may appear as added."
            )
    if status == "clean":
        notes.append(
            f"No visible file changes were detected since the local baseline from "
            f"{prev_label}."
        )
        if unverified:
            notes.append(
                f"{len(unverified)} visible file(s) could not be verified; see limitations."
            )
    else:
        notes.append(
            f"Changes since the local baseline from {prev_label}: {len(added)} added, "
            f"{len(modified)} modified, {len(removed)} removed, {len(renamed)} renamed "
            "visible file(s)."
        )

    # --- result tables -----------------------------------------------------
    table_items: list[dict[str, Any]] = []
    for path in added:
        if classify_material(path) == _TABLE_CATEGORY:
            table_items.append({"change": "added", "path": path, "old": None, "new": path})
    for path in modified:
        if classify_material(path) == _TABLE_CATEGORY:
            table_items.append({"change": "modified", "path": path, "old": path, "new": path})
    for path in removed:
        if classify_material(path) == _TABLE_CATEGORY:
            table_items.append({"change": "removed", "path": path, "old": path, "new": None})
    for rename in renamed:
        if classify_material(rename["to"]) == _TABLE_CATEGORY:
            table_items.append(
                {
                    "change": "renamed",
                    "path": rename["to"],
                    "old": rename["from"],
                    "new": rename["to"],
                }
            )
    table_items.sort(key=lambda item: str(item["path"]))
    if len(table_items) > MAX_TABLES_PER_ROUND:
        dropped = len(table_items) - MAX_TABLES_PER_ROUND
        table_items = table_items[:MAX_TABLES_PER_ROUND]
        notes.append(
            f"{dropped} changed result-table file(s) were not compared because the "
            f"table cap is {MAX_TABLES_PER_ROUND} (sorted by path)."
        )
        limitations.append(
            f"Local baseline: {dropped} changed result-table file(s) beyond the first "
            f"{MAX_TABLES_PER_ROUND} (sorted by path) were not compared."
        )
    tables: list[dict[str, Any]] = []
    numeric_rows_list: list[int] = []
    for item in table_items:
        change = str(item["change"])
        old_rel = item["old"]
        new_rel = item["new"]
        old_entry = old_by_path.get(old_rel) if old_rel else None
        new_entry = new_by_path.get(new_rel) if new_rel else None
        old_bytes = _baseline_object(old_objects, old_entry)
        old_size = old_entry.get("size_bytes") if old_entry else None
        if old_entry is not None and old_bytes is None:
            # keep the recorded size so table_diff can explain the missing content
            old_size = old_entry.get("size_bytes")
        new_bytes = new_size = None
        if new_entry is not None:
            new_bytes, new_size = _current_file_bytes(project_root, new_entry, new_objects)
        old_side = (
            None
            if change == "added"
            else _table_side(old_bytes, str(old_rel or item["path"]), old_size)
        )
        new_side = (
            None
            if change == "removed"
            else _table_side(new_bytes, str(new_rel or item["path"]), new_size)
        )
        old_oid = new_oid = None
        if change == "renamed" and old_entry is not None and new_entry is not None:
            old_sha = old_entry.get("sha256")
            if old_sha and old_sha == new_entry.get("sha256"):
                old_oid = new_oid = str(old_sha)
        entry, numeric_rows = _compare_table_sides(
            old_side,
            new_side,
            path=str(item["path"]),
            change=change,
            rename_from=str(old_rel) if change == "renamed" else None,
            old_oid=old_oid,
            new_oid=new_oid,
            table_keys=table_keys,
            limitations=limitations,
        )
        tables.append(entry)
        numeric_rows_list.append(numeric_rows)
    notes.extend(_table_matching_notes(tables))

    # --- code/config line statistics --------------------------------------
    code_items: list[tuple[str, str | None, str | None]] = []
    for path in modified:
        if classify_material(path) in _CODE_CATEGORIES:
            code_items.append(("modified", path, path))
    for path in added:
        if classify_material(path) in _CODE_CATEGORIES:
            code_items.append(("added", None, path))
    for path in removed:
        if classify_material(path) in _CODE_CATEGORIES:
            code_items.append(("removed", path, None))
    for rename in renamed:
        if classify_material(rename["to"]) in _CODE_CATEGORIES:
            code_items.append(("renamed", rename["from"], rename["to"]))
    code_changed = len(code_items)
    code_added: int | None = 0
    code_removed: int | None = 0
    if code_changed:
        total_added = 0
        total_removed = 0
        unknown: list[str] = []
        for change, old_rel, new_rel in code_items:
            if change == "renamed":
                # Baseline renames are identical-content pairs by construction.
                continue
            if change == "added":
                data, _ = _current_file_bytes(
                    project_root, new_by_path.get(str(new_rel)), new_objects
                )
                lines = _count_lines(data)
                if lines is None:
                    unknown.append(str(new_rel))
                    continue
                total_added += lines
            elif change == "removed":
                data = _baseline_object(old_objects, old_by_path.get(str(old_rel)))
                lines = _count_lines(data)
                if lines is None:
                    unknown.append(str(old_rel))
                    continue
                total_removed += lines
            else:
                old_data = _baseline_object(old_objects, old_by_path.get(str(old_rel)))
                new_data, _ = _current_file_bytes(
                    project_root, new_by_path.get(str(new_rel)), new_objects
                )
                counts = _diff_line_counts(old_data, new_data)
                if counts is None:
                    unknown.append(str(new_rel))
                    continue
                total_added += counts[0]
                total_removed += counts[1]
        if unknown:
            code_added = None
            code_removed = None
            limitations.append(
                f"Local baseline: added/removed line counts are null because "
                f"{len(unknown)} changed code/config file(s) had no usable text "
                f"content in the baseline or current tree: {_short_list(unknown)}."
            )
        else:
            code_added = total_added
            code_removed = total_removed

    old_version = (
        f"basic_run:{old_snapshot.get('run_id')}"
        if old_snapshot.get("run_id")
        else "previous_baseline"
    )
    new_version = (
        f"working_tree@run:{new_snapshot.get('run_id')}"
        if new_snapshot.get("run_id")
        else "working_tree"
    )
    budget = new_budget()
    old_docs: dict[str, Any] = {}
    new_docs: dict[str, Any] = {}
    rename_pairs: list[tuple[str, str]] = []
    old_paths: set[str] = set()
    new_paths: set[str] = set()
    extra_statement_limitations: list[str] = []

    def statement_text_path(value: str) -> bool:
        return _is_visible(value) and _statements.is_statement_text_path(value)

    for path in added:
        if statement_text_path(path):
            new_paths.add(path)
    for path in modified:
        if statement_text_path(path):
            old_paths.add(path)
            new_paths.add(path)
    for path in removed:
        if statement_text_path(path):
            old_paths.add(path)
    for rename in renamed:
        old_path = str(rename.get("from") or "")
        new_path = str(rename.get("to") or "")
        if statement_text_path(old_path) and statement_text_path(new_path):
            old_paths.add(old_path)
            new_paths.add(new_path)
            rename_pairs.append((old_path, new_path))
    old_sorted = sorted(old_paths)
    new_sorted = sorted(new_paths)
    dropped = max(
        len(old_sorted) - _statements.MAX_FILES_PER_COMPARE,
        len(new_sorted) - _statements.MAX_FILES_PER_COMPARE,
        0,
    )
    old_sorted = old_sorted[: _statements.MAX_FILES_PER_COMPARE]
    new_sorted = new_sorted[: _statements.MAX_FILES_PER_COMPARE]
    included_old = set(old_sorted)
    included_new = set(new_sorted)
    rename_pairs = [
        (old_path, new_path)
        for old_path, new_path in rename_pairs
        if old_path in included_old and new_path in included_new
    ]
    for rel in old_sorted:
        entry = old_by_path.get(rel)
        if entry is None:
            old_docs[rel] = {
                "text": None,
                "problem": "historical_text_unavailable",
                "provided": True,
                "version": old_version,
            }
            continue
        data = _baseline_object(old_objects, entry)
        if data is None:
            content_reason = entry.get("content_reason") or "no content copy"
            old_docs[rel] = {
                "text": None,
                "problem": "historical_text_unavailable",
                "provided": True,
                "version": old_version,
            }
            extra_statement_limitations.append(
                f"{rel}: the previous local baseline has no text copy "
                f"({content_reason}); the statement comparison for this file is unavailable."
            )
            continue
        if len(data) > _statements.MAX_STATEMENT_BYTES:
            old_docs[rel] = {
                "text": None,
                "problem": "above_size_cap",
                "provided": True,
                "version": old_version,
            }
            continue
        if not charge_budget(budget, data):
            old_docs[rel] = {
                "text": None,
                "problem": "budget_exceeded",
                "provided": True,
                "version": old_version,
            }
            continue
        text, problem = decode_text_bytes(data)
        old_docs[rel] = {
            "text": text,
            "problem": problem,
            "provided": True,
            "version": old_version,
        }
    for rel in new_sorted:
        entry = new_by_path.get(rel)
        if entry is None:
            new_docs[rel] = {
                "text": None,
                "problem": "current_text_unavailable",
                "provided": True,
                "version": new_version,
            }
            continue
        data, size = _current_file_bytes(project_root, entry, new_objects)
        if data is None:
            content_reason = entry.get("content_reason")
            problem = (
                "above_size_cap"
                if (
                    isinstance(size, int)
                    and size > _statements.MAX_STATEMENT_BYTES
                )
                or content_reason in ("above_text_copy_cap",)
                else "current_text_unavailable"
            )
            new_docs[rel] = {
                "text": None,
                "problem": problem,
                "provided": True,
                "version": new_version,
            }
            continue
        if len(data) > _statements.MAX_STATEMENT_BYTES:
            new_docs[rel] = {
                "text": None,
                "problem": "above_size_cap",
                "provided": True,
                "version": new_version,
            }
            continue
        if not charge_budget(budget, data):
            new_docs[rel] = {
                "text": None,
                "problem": "budget_exceeded",
                "provided": True,
                "version": new_version,
            }
            continue
        text, problem = decode_text_bytes(data)
        new_docs[rel] = {
            "text": text,
            "problem": problem,
            "provided": True,
            "version": new_version,
        }
    if dropped:
        extra_statement_limitations.append(
            f"Local baseline: statement comparison was limited to "
            f"{_statements.MAX_FILES_PER_COMPARE} text files per side "
            f"({dropped} path(s) beyond the cap were not read for statements)."
        )
    statements_block = _statements.compare_statement_files(
        old_docs,
        new_docs,
        old_version=old_version,
        new_version=new_version,
        rename_pairs=rename_pairs,
        limitations=extra_statement_limitations,
    )
    dest_paths = sorted(
        set(added) | set(modified) | set(removed) | {item["to"] for item in renamed}
    )
    return (
        {
            "available": True,
            "kind": "local_baseline",
            "status": status,
            "base": base,
            "files": files,
            "categories": _category_map(dest_paths),
            "code": {
                "changed_files": code_changed,
                "added_lines": code_added,
                "removed_lines": code_removed,
            },
            "tables": tables,
            "summary": _summarize(files, tables, numeric_rows_list),
            "notes": notes,
            "limitations": limitations,
            "statements": statements_block,
        },
        previous,
    )


# ---------------------------------------------------------------------------
# Public preparation API


def prepare_workspace(
    project_root: str | Path,
    *,
    state_root: str | Path,
    relative_state: str | None = None,
    generated_at: str,
    run_id: str,
    table_keys: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Capture the current workspace once and compute both ChangeSets.

    This function is read-only.  The returned ``snapshot``, ``objects`` and
    ``baseline_dir`` should be passed to :func:`commit_workspace_baseline` only
    after the Basic run has written its artifacts successfully.
    """
    try:
        root = Path(project_root).resolve()
    except (TypeError, OSError, ValueError) as error:
        raise WorkspaceError(f"project root is not a usable path: {project_root!r}") from error
    if not root.is_dir():
        raise WorkspaceError(f"project root is not a directory: {project_root!r}")
    try:
        state = Path(state_root).resolve()
    except (TypeError, OSError, ValueError) as error:
        raise WorkspaceError(f"state directory is not usable: {state_root!r}") from error
    if state == root:
        raise WorkspaceError("the state directory may not be the project root")
    if relative_state is None:
        prefix = _resolve_relative_state(root, state)
    else:
        prefix = _normalize_state_prefix(relative_state)
    if not isinstance(run_id, str) or not run_id:
        raise WorkspaceError("run_id must be a non-empty string")
    if not isinstance(generated_at, str) or not generated_at:
        raise WorkspaceError("generated_at must be a non-empty string")
    if table_keys is not None:
        if (
            isinstance(table_keys, (str, bytes))
            or not isinstance(table_keys, Sequence)
            or not all(isinstance(item, str) for item in table_keys)
        ):
            raise WorkspaceError("table_keys must be a list of key specifications or None")
        table_keys = list(table_keys)

    baseline_dir = state / "basic" / "baseline"
    capture = _capture_snapshot(root, prefix, generated_at, run_id)
    new_snapshot = capture["snapshot"]
    new_objects = capture["objects"]
    working_state = _build_working_state(root, prefix, table_keys)
    since_last_run, previous = _build_since_last_run(
        root, baseline_dir, prefix, table_keys, new_snapshot, new_objects
    )
    return {
        "project_root": root,
        "state_root": state,
        "relative_state": prefix,
        "baseline_dir": baseline_dir,
        "baseline_snapshot_path": baseline_dir / BASELINE_SNAPSHOT_NAME,
        "snapshot": new_snapshot,
        "objects": new_objects,
        "modification_times": capture["modification_times"],
        "working_state": working_state,
        "since_last_run": since_last_run,
        "previous": previous,
    }
