"""Model-free Basic facts computed from a semantic-monitor snapshot.

The optional semantic monitor path must not invent its own view of mechanical
changes.  This module derives factual material directly from the *same*
snapshot that is handed to an external auditor:

* identity and scope are bound to the project id, envelope id/version, snapshot
  fingerprint and material-scope fingerprint;
* only files listed in the snapshot manifest's selected ``files`` layer are
  read; indexed-only, excluded, hidden and sensitive paths are never read;
* result tables are parsed with the shared Basic table comparator;
* explicit statement changes reuse :mod:`roundweft.statements`;
* no local project working tree, cached facts from another project, or old
  snapshot excerpt outside the current selected manifest is mixed in.

The report panel separates directly checkable facts, rule-identified explicit
statement findings, and agent interpretations.  When an agent assertion and a
Basic numeric fact disagree, both sides are retained and marked as a conflict;
Roundweft does not choose between them.
"""

from __future__ import annotations

from .boundaries import is_redirect, unsafe_member

import hashlib
import html
import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from . import statements as _statements
from . import table_diff as _table_diff

BASIC_FACTS_VERSION = "0.1"
KIND = "basic_snapshot_facts"
MAX_FACT_TEXT_FILES = 200
MAX_FACT_TEXT_TOTAL_BYTES = _statements.MAX_TOTAL_BYTES_PER_COMPARE
MAX_FACT_TABLES = 50
MAX_FACT_TABLE_TOTAL_BYTES = 16 * 1024 * 1024
MAX_FACT_TABLE_FIELDS = 120

__all__ = [
    "BASIC_FACTS_VERSION",
    "KIND",
    "snapshot_fingerprint_from_manifest",
    "scope_fingerprint_from_manifest",
    "build_basic_facts",
    "validate_basic_facts_identity",
    "detect_conflicts",
    "render_basic_facts_panel",
]

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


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


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


def _decode_text(data: bytes) -> tuple[str | None, str]:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = data.decode("utf-16")
        except UnicodeError:
            return None, "undecodable"
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeError:
            return None, "undecodable"
    if "\x00" in text:
        return None, "binary"
    return text, ""


def _manifest_entries(manifest: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    raw_files = manifest.get("files")
    if not isinstance(raw_files, list):
        return entries
    for index, entry in enumerate(raw_files):
        if not isinstance(entry, Mapping):
            continue
        normalized = _safe_relative(entry.get("path"))
        if normalized is None:
            continue
        sha = entry.get("sha256")
        entries[normalized] = {
            "path": normalized,
            "sha256": sha.lower() if isinstance(sha, str) else "",
            "size": entry.get("size") if isinstance(entry.get("size"), int) else None,
            "category": entry.get("category"),
            "index": index,
        }
    return entries


def snapshot_fingerprint_from_manifest(manifest: Mapping[str, Any]) -> str:
    files = _manifest_entries(manifest)
    digest = hashlib.sha256()
    for relative in sorted(files):
        digest.update(f"{relative}\0{files[relative].get('sha256', '')}\n".encode("utf-8"))
    return digest.hexdigest()


def scope_fingerprint_from_manifest(manifest: Mapping[str, Any]) -> str:
    files = _manifest_entries(manifest)
    material_scope = _mapping(manifest.get("material_scope"))
    indexed_paths: list[str] = []
    for item in _list(material_scope.get("indexed_files")):
        if isinstance(item, Mapping):
            normalized = _safe_relative(item.get("path"))
            if normalized is not None:
                indexed_paths.append(normalized)
    payload = {
        "profile_used": material_scope.get("profile_used"),
        "profile_requested": material_scope.get("profile_requested"),
        "selected": [
            [path, files[path].get("sha256", "")] for path in sorted(files)
        ],
        "indexed": sorted(indexed_paths),
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()


def _read_manifest(snapshot_root: Path) -> dict[str, Any] | None:
    path = snapshot_root / "pack.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None
    return data if isinstance(data, dict) else None


def _read_snapshot_file(
    files_root: Path,
    relative: str,
    expected_sha: str,
    cap: int,
) -> tuple[bytes | None, str]:
    if _safe_relative(relative) != relative:
        return None, "unsafe_path"
    target = files_root / relative
    try:
        if is_redirect(files_root) or unsafe_member(files_root, target):
            return None, "symlink"
        resolved = target.resolve()
        resolved.relative_to(files_root.resolve())
        if not resolved.is_file():
            return None, "missing"
        size = resolved.stat().st_size
        if size > cap:
            return None, "above_size_cap"
        data = resolved.read_bytes()
    except (OSError, ValueError):
        return None, "unreadable"
    if len(data) > cap:
        return None, "above_size_cap"
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha and digest != expected_sha.lower():
        return None, "integrity_mismatch"
    return data, ""


def _table_summary(path: str, data: bytes) -> dict[str, Any]:
    side = _table_diff.table_side_from_bytes(data, path, size=len(data))
    if side.get("error"):
        return {
            "path": path,
            "format": side.get("format"),
            "error": str(side.get("error")),
            "rows": None,
            "columns": None,
            "fields": [],
            "citation": {"path": path, "locator": "whole file"},
        }
    header = [str(item) for item in side.get("header", [])]
    rows = side.get("rows", [])
    fields: list[dict[str, Any]] = []
    for index, name in enumerate(header):
        numbers: list[float] = []
        for row in rows:
            if index >= len(row):
                continue
            text = str(row[index]).strip().replace(",", "")
            if not text:
                continue
            try:
                number = float(text)
            except ValueError:
                continue
            if math.isfinite(number):
                numbers.append(number)
        if numbers:
            fields.append(
                {
                    "name": name,
                    "numeric_count": len(numbers),
                    "mean": sum(numbers) / len(numbers),
                    "min": min(numbers),
                    "max": max(numbers),
                }
            )
            if len(fields) >= MAX_FACT_TABLE_FIELDS:
                break
    if side.get("format") in ("xlsx", "xlsm", "dta") or not header:
        # Column locators are defined for delimited text only; binary table
        # facts point at the whole file rather than inventing an unsupported
        # locator.
        locator = "whole file"
    else:
        locator = "columns=" + ",".join(header[:16])
    return {
        "path": path,
        "format": side.get("format"),
        "rows": len(rows),
        "columns": len(header),
        "header": header[:32],
        "fields": fields,
        "citation": {"path": path, "locator": locator},
    }


def _table_change_compact(
    entry: Mapping[str, Any],
    *,
    path: str,
    change: str,
) -> dict[str, Any]:
    fields = []
    for field in _list(entry.get("fields")):
        if not isinstance(field, Mapping):
            continue
        if not field.get("changed") and not field.get("numeric_changed"):
            continue
        fields.append(
            {
                key: field.get(key)
                for key in (
                    "name",
                    "changed",
                    "numeric_changed",
                    "mean_before",
                    "mean_after",
                    "median_before",
                    "median_after",
                    "direction",
                    "values_increased",
                    "values_decreased",
                    "min_delta",
                    "max_delta",
                )
            }
        )
    return {
        "path": path,
        "change": change,
        "format": entry.get("format"),
        "rows_before": entry.get("rows_before"),
        "rows_after": entry.get("rows_after"),
        "columns_before": entry.get("columns_before"),
        "columns_after": entry.get("columns_after"),
        "changed_rows": entry.get("changed_rows"),
        "changed_fields": list(entry.get("changed_fields") or []),
        "rows_added": entry.get("rows_added"),
        "rows_removed": entry.get("rows_removed"),
        "matching": entry.get("matching"),
        "fields": fields[:MAX_FACT_TABLE_FIELDS],
        "numeric_changed_rows": entry.get("_numeric_changed_rows", 0),
        "citation": {
            "path": path,
            "locator": "columns="
            + ",".join(str(item) for item in (entry.get("changed_fields") or [])[:16])
            if entry.get("changed_fields")
            else "whole file",
        },
    }


def _previous_available(
    previous_root: Path | None,
    project_id: str,
) -> tuple[bool, str | None, dict[str, Any] | None, Path | None]:
    if previous_root is None:
        return False, "no_baseline", None, None
    if not previous_root.is_dir():
        return False, "baseline_unavailable", None, None
    manifest = _read_manifest(previous_root)
    if manifest is None:
        return False, "baseline_unavailable", None, None
    case_id = manifest.get("case_id")
    if isinstance(case_id, str) and case_id and case_id != project_id:
        return False, "identity_mismatch", manifest, None
    files_root = previous_root / "files"
    if not files_root.is_dir():
        return False, "baseline_unavailable", manifest, None
    return True, None, manifest, files_root


def build_basic_facts(
    snapshot_root: str | Path,
    *,
    project_id: str,
    envelope_id: str,
    envelope_version: int,
    previous_snapshot_root: str | Path | None = None,
    snapshot_fingerprint: str | None = None,
) -> dict[str, Any]:
    """Build Basic facts for one monitor snapshot."""
    root = Path(snapshot_root).resolve()
    files_root = root / "files"
    manifest = _read_manifest(root)
    limitations: list[str] = [
        "Basic facts are computed only from files in this snapshot's selected "
        "manifest layer; indexed-only, excluded, hidden and sensitive paths are "
        "not read or mixed in.",
        "Explicit statement extraction recognises only labelled Markdown/plain-text "
        "headings or fields; unmarked prose, quotes, code fences and template "
        "values are ignored. Rule output is not a truth or quality judgment.",
        "A missing fact or missing comparison is not evidence of absence or of no change.",
    ]
    if manifest is None or not files_root.is_dir():
        return {
            "facts_version": BASIC_FACTS_VERSION,
            "kind": KIND,
            "identity": {
                "project_id": project_id,
                "envelope_id": envelope_id,
                "envelope_version": envelope_version,
                "snapshot_fingerprint": snapshot_fingerprint or "",
                "scope_fingerprint": "",
                "manifest_case_id": None,
                "fact_scope": "snapshot-selected-files",
            },
            "snapshot": {"fingerprint": snapshot_fingerprint or "", "file_count": 0},
            "scope": {},
            "files": {"changed": [], "added": [], "modified": [], "removed": [], "unchanged_count": 0},
            "tables": [],
            "table_changes": [],
            "table_coverage": {"status": "not_compared", "reason": "snapshot_unavailable"},
            "statements": _statements.compare_statement_files(
                None, None, old_available=False, reason="snapshot_unavailable"
            ),
            "direct_facts": [],
            "observed_statements": [],
            "rule_findings": [],
            "conflicts": [],
            "limitations": limitations
            + ["The snapshot manifest or files layer was unavailable; no facts were built."],
        }
    selected = _manifest_entries(manifest)
    computed_snapshot_fp = snapshot_fingerprint or snapshot_fingerprint_from_manifest(manifest)
    scope_fp = scope_fingerprint_from_manifest(manifest)
    material_scope = _mapping(manifest.get("material_scope"))
    scope_info = {
        "profile_used": material_scope.get("profile_used"),
        "profile_requested": material_scope.get("profile_requested"),
        "selected_files": material_scope.get("selected_files", len(selected)),
        "candidate_files": material_scope.get("candidate_files"),
        "indexed_count": material_scope.get("indexed_count"),
        "scope_fingerprint": scope_fp,
    }
    previous_root = (
        Path(previous_snapshot_root).resolve()
        if previous_snapshot_root is not None
        else None
    )
    prev_ok, prev_reason, prev_manifest, prev_files_root = _previous_available(
        previous_root, project_id
    )
    prev_selected: dict[str, dict[str, Any]] = (
        _manifest_entries(prev_manifest) if prev_ok and prev_manifest is not None else {}
    )
    prev_snapshot_fp = (
        snapshot_fingerprint_from_manifest(prev_manifest)
        if prev_ok and prev_manifest is not None
        else None
    )
    current_sha = {path: entry.get("sha256", "") for path, entry in selected.items()}
    previous_sha = {
        path: entry.get("sha256", "") for path, entry in prev_selected.items()
    } if prev_ok else {}
    if prev_ok:
        added_files = sorted(set(current_sha) - set(previous_sha))
        removed_files = sorted(set(previous_sha) - set(current_sha))
        modified_files = sorted(
            path
            for path in set(current_sha) & set(previous_sha)
            if current_sha[path] != previous_sha[path]
        )
        changed_files = sorted(set(added_files) | set(modified_files) | set(removed_files))
    else:
        added_files = []
        removed_files = []
        modified_files = []
        changed_files = []
    file_facts = {
        "changed": changed_files,
        "added": added_files,
        "modified": modified_files,
        "removed": removed_files,
        "unchanged_count": (
            len(set(current_sha) & set(previous_sha) - set(modified_files))
            if prev_ok
            else 0
        ),
    }

    # --- explicit statements (only paths present in the current selected manifest)
    text_budget = {"limit": MAX_FACT_TEXT_TOTAL_BYTES, "used": 0}
    cur_docs: dict[str, Any] = {}
    prev_docs: dict[str, Any] = {}
    cur_version = f"snapshot:{computed_snapshot_fp[:12]}"
    prev_version = f"snapshot:{prev_snapshot_fp[:12]}" if prev_snapshot_fp else "previous_snapshot"
    text_paths = sorted(
        path
        for path in selected
        if _statements.is_statement_text_path(path)
    )
    if len(text_paths) > MAX_FACT_TEXT_FILES:
        limitations.append(
            f"Statement fact extraction was limited to the first {MAX_FACT_TEXT_FILES} "
            f"of {len(text_paths)} selected text files (sorted by path)."
        )
        text_paths = text_paths[:MAX_FACT_TEXT_FILES]
    for path in text_paths:
        data, problem = _read_snapshot_file(
            files_root,
            path,
            current_sha.get(path, ""),
            _statements.MAX_STATEMENT_BYTES,
        )
        if data is None:
            cur_docs[path] = {
                "text": None,
                "problem": problem,
                "provided": True,
                "version": cur_version,
            }
            continue
        if text_budget["used"] + len(data) > text_budget["limit"]:
            cur_docs[path] = {
                "text": None,
                "problem": "budget_exceeded",
                "provided": True,
                "version": cur_version,
            }
            continue
        text_budget["used"] += len(data)
        text, problem = _decode_text(data)
        cur_docs[path] = {
            "text": text,
            "problem": problem,
            "provided": True,
            "version": cur_version,
        }
        # Only compare a previous version when the same path is in the
        # current selected scope; this prevents old/outside-scope excerpts
        # from being sent to an external agent.
        if prev_ok and prev_files_root is not None and path in prev_selected:
            old_data, old_problem = _read_snapshot_file(
                prev_files_root,
                path,
                previous_sha.get(path, ""),
                _statements.MAX_STATEMENT_BYTES,
            )
            if old_data is None:
                prev_docs[path] = {
                    "text": None,
                    "problem": (
                        "historical_text_unavailable"
                        if old_problem in ("missing", "above_size_cap")
                        else old_problem
                    ),
                    "provided": True,
                    "version": prev_version,
                }
            elif text_budget["used"] + len(old_data) > text_budget["limit"]:
                prev_docs[path] = {
                    "text": None,
                    "problem": "budget_exceeded",
                    "provided": True,
                    "version": prev_version,
                }
            else:
                text_budget["used"] += len(old_data)
                old_text, old_problem = _decode_text(old_data)
                prev_docs[path] = {
                    "text": old_text,
                    "problem": old_problem,
                    "provided": True,
                    "version": prev_version,
                }
    statement_block = _statements.compare_statement_files(
        prev_docs,
        cur_docs,
        old_version=prev_version,
        new_version=cur_version,
        old_available=bool(prev_ok),
        reason=prev_reason,
        rename_pairs=[],
        limitations=[
            line
            for line in limitations
            if "selected manifest" in line or "not evidence" in line
        ],
    )
    observed_statements: list[dict[str, Any]] = []
    observed_truncated = False
    for path in sorted(cur_docs):
        doc = cur_docs[path]
        if doc.get("problem") or not isinstance(doc.get("text"), str):
            continue
        extracted = _statements.extract_statements(doc["text"], path=path)
        if extracted.get("truncated"):
            observed_truncated = True
        for entry in extracted.get("entries", []):
            if len(observed_statements) >= 120:
                observed_truncated = True
                break
            observed_statements.append(
                {
                    "category": entry.get("category"),
                    "id": entry.get("id"),
                    "path": entry.get("path"),
                    "line": entry.get("line"),
                    "source_line": entry.get("source_line"),
                    "end_line": entry.get("end_line"),
                    "text": entry.get("text"),
                    "version": cur_version,
                    "rule": entry.get("rule"),
                    "label": entry.get("label"),
                }
            )
        if len(observed_statements) >= 120:
            break
    if observed_truncated:
        limitations.append(
            "Observed baseline statement extraction was capped; see the snapshot "
            "files for the complete text."
        )

    # --- result tables (current selected manifest only)
    table_paths = sorted(
        path
        for path in selected
        if PurePosixPath(path).suffix.lower().lstrip(".")
        in _table_diff.TABLE_FORMATS
    )
    if len(table_paths) > MAX_FACT_TABLES:
        limitations.append(
            f"Table fact extraction was limited to the first {MAX_FACT_TABLES} "
            f"of {len(table_paths)} selected result tables (sorted by path)."
        )
        table_paths = table_paths[:MAX_FACT_TABLES]
    table_budget = {"used": 0}
    tables: list[dict[str, Any]] = []
    table_entries_by_path: dict[str, dict[str, Any]] = {}
    table_bytes_by_path: dict[str, bytes | None] = {}
    for path in table_paths:
        expected_sha = current_sha.get(path, "")
        cap = _table_diff.MAX_TABLE_BLOB_BYTES
        data, problem = _read_snapshot_file(files_root, path, expected_sha, cap)
        if data is None:
            tables.append(
                {
                    "path": path,
                    "format": PurePosixPath(path).suffix.lower().lstrip("."),
                    "error": problem,
                    "rows": None,
                    "columns": None,
                    "fields": [],
                    "citation": {"path": path, "locator": "whole file"},
                }
            )
            limitations.append(
                f"{path}: table could not be read for Basic facts ({problem})."
            )
            continue
        if table_budget["used"] + len(data) > MAX_FACT_TABLE_TOTAL_BYTES:
            tables.append(
                {
                    "path": path,
                    "format": PurePosixPath(path).suffix.lower().lstrip("."),
                    "error": "budget_exceeded",
                    "rows": None,
                    "columns": None,
                    "fields": [],
                    "citation": {"path": path, "locator": "whole file"},
                }
            )
            limitations.append(
                f"{path}: table was not parsed because the Basic-facts table read "
                "budget was reached."
            )
            continue
        table_budget["used"] += len(data)
        table_bytes_by_path[path] = data
        summary = _table_summary(path, data)
        tables.append(summary)
        if not summary.get("error"):
            table_entries_by_path[path] = summary

    table_changes: list[dict[str, Any]] = []
    if prev_ok and prev_files_root is not None:
        for path in table_paths:
            if path not in prev_selected:
                change = "added"
            elif current_sha.get(path) == previous_sha.get(path):
                continue
            else:
                change = "modified"
            current_data = table_bytes_by_path.get(path)
            old_data: bytes | None = None
            if change == "modified":
                old_cap = _table_diff.MAX_TABLE_BLOB_BYTES
                old_data, old_problem = _read_snapshot_file(
                    prev_files_root,
                    path,
                    previous_sha.get(path, ""),
                    old_cap,
                )
                if old_data is None:
                    limitations.append(
                        f"{path}: previous snapshot table could not be read ({old_problem}); "
                        "table change is not compared."
                    )
                    continue
            old_side = (
                None
                if change == "added"
                else _table_diff.table_side_from_bytes(old_data, path, size=len(old_data or b""))
            )
            new_side = (
                _table_diff.table_side_from_bytes(current_data, path, size=len(current_data or b""))
                if current_data is not None
                else None
            )
            entry, numeric_rows = _table_diff.compare_table_sides(
                old_side,
                new_side,
                path=path,
                change=change,
                limitations=limitations,
            )
            entry["_numeric_changed_rows"] = numeric_rows
            change_entry = _table_change_compact(entry, path=path, change=change)
            change_entry.pop("_numeric_changed_rows", None)
            table_changes.append(change_entry)
        table_coverage = {"status": "compared", "reason": None}
    else:
        table_coverage = {
            "status": "not_compared",
            "reason": prev_reason or "no_baseline",
        }

    direct_facts: list[dict[str, Any]] = [
        {
            "kind": "file_changes",
            "fact": (
                f"{len(file_facts['added'])} added, {len(file_facts['modified'])} modified, "
                f"{len(file_facts['removed'])} removed selected snapshot file(s)"
                if prev_ok
                else "No previous snapshot baseline; change counts are not computed."
            ),
            "status": "compared" if prev_ok else "not_compared",
            "reason": None if prev_ok else (prev_reason or "no_baseline"),
        }
    ]
    for table in tables:
        if table.get("error"):
            direct_facts.append(
                {
                    "kind": "table_summary",
                    "path": table.get("path"),
                    "status": "not_compared",
                    "reason": table.get("error"),
                    "citation": table.get("citation"),
                    "fact": "Table not parsed.",
                }
            )
            continue
        direct_facts.append(
            {
                "kind": "table_summary",
                "path": table.get("path"),
                "status": "observed",
                "fact": (
                    f"{table.get('rows')} row(s), {table.get('columns')} column(s), "
                    f"{len(table.get('fields') or [])} numeric field(s) with parseable values"
                ),
                "rows": table.get("rows"),
                "columns": table.get("columns"),
                "fields": len(table.get("fields") or []),
                "citation": table.get("citation"),
            }
        )
    for change in table_changes:
        direct_facts.append(
            {
                "kind": "table_change",
                "path": change.get("path"),
                "change": change.get("change"),
                "status": "observed",
                "fact": (
                    f"rows {change.get('rows_before')} -> {change.get('rows_after')}; "
                    f"changed rows: {change.get('changed_rows')}; "
                    f"changed fields: {', '.join(str(x) for x in (change.get('changed_fields') or [])) or 'none'}"
                ),
                "rows_before": change.get("rows_before"),
                "rows_after": change.get("rows_after"),
                "changed_rows": change.get("changed_rows"),
                "changed_fields": change.get("changed_fields"),
                "matching": change.get("matching"),
                "citation": change.get("citation"),
            }
        )

    rule_findings = []
    for change in _list(statement_block.get("changes")):
        if not isinstance(change, Mapping):
            continue
        if change.get("status") == "not_compared":
            continue
        rule_findings.append(
            {
                "status": change.get("status"),
                "category": change.get("category"),
                "id": change.get("id"),
                "path": change.get("path"),
                "before": change.get("before"),
                "after": change.get("after"),
                "aspects": change.get("changes"),
                "rule": change.get("rule"),
                "reason": change.get("reason"),
                "note": change.get("note"),
            }
        )
    return {
        "facts_version": BASIC_FACTS_VERSION,
        "kind": KIND,
        "identity": {
            "project_id": project_id,
            "envelope_id": envelope_id,
            "envelope_version": envelope_version,
            "snapshot_fingerprint": computed_snapshot_fp,
            "scope_fingerprint": scope_fp,
            "manifest_case_id": manifest.get("case_id"),
            "fact_scope": "snapshot-selected-files",
        },
        "snapshot": {
            "fingerprint": computed_snapshot_fp,
            "file_count": len(selected),
            "previous_fingerprint": prev_snapshot_fp,
            "previous_available": prev_ok,
            "previous_reason": prev_reason,
        },
        "scope": scope_info,
        "files": file_facts,
        "tables": tables,
        "table_changes": table_changes,
        "table_coverage": table_coverage,
        "statements": statement_block,
        "observed_statements": observed_statements,
        "direct_facts": direct_facts,
        "rule_findings": rule_findings,
        "conflicts": [],
        "limitations": limitations,
    }


def validate_basic_facts_identity(
    facts: Any,
    *,
    project_id: Any,
    envelope_id: Any,
    envelope_version: Any,
    snapshot_fingerprint: Any,
    scope_fingerprint: Any = None,
    manifest_files: Any = None,
) -> list[str]:
    """Validate that Basic facts belong to the current project/envelope/snapshot."""
    errors: list[str] = []
    if not isinstance(facts, Mapping):
        return ["basic facts must be a JSON object"]
    if facts.get("kind") != KIND:
        errors.append(f"basic facts kind must be {KIND!r}")
    if facts.get("facts_version") != BASIC_FACTS_VERSION:
        errors.append(
            f"basic facts version must be {BASIC_FACTS_VERSION!r}, got "
            f"{facts.get('facts_version')!r}"
        )
    identity = facts.get("identity")
    if not isinstance(identity, Mapping):
        errors.append("basic facts identity must be an object")
        return errors
    checks = (
        ("project_id", project_id),
        ("envelope_id", envelope_id),
        ("envelope_version", envelope_version),
        ("snapshot_fingerprint", snapshot_fingerprint),
    )
    for key, expected in checks:
        if expected is not None and identity.get(key) != expected:
            errors.append(
                f"basic facts {key} does not match the current scope "
                f"({identity.get(key)!r} != {expected!r})"
            )
    if scope_fingerprint is not None and identity.get("scope_fingerprint") != scope_fingerprint:
        errors.append("basic facts scope_fingerprint does not match the current scope")
    if not isinstance(identity.get("scope_fingerprint"), str) or not identity.get("scope_fingerprint"):
        errors.append("basic facts scope_fingerprint is missing")
    manifest_case_id = identity.get("manifest_case_id")
    if (
        isinstance(manifest_case_id, str)
        and manifest_case_id
        and project_id is not None
        and manifest_case_id != project_id
    ):
        errors.append("basic facts manifest_case_id belongs to a different project")
    if manifest_files is not None:
        allowed = set(manifest_files)
        citation_errors: list[str] = []

        def check_path(path: Any, label: str) -> None:
            if path is None:
                return
            normalized = _safe_relative(path)
            if normalized is None:
                citation_errors.append(f"{label} has an unsafe path: {path!r}")
            elif normalized not in allowed:
                citation_errors.append(f"{label} cites a path outside the snapshot manifest: {normalized}")

        for table in _list(facts.get("tables")):
            if isinstance(table, Mapping):
                check_path(table.get("path"), "table fact")
                citation = table.get("citation")
                if isinstance(citation, Mapping):
                    check_path(citation.get("path"), "table citation")
        for change in _list(facts.get("table_changes")):
            if isinstance(change, Mapping):
                check_path(change.get("path"), "table change")
                citation = change.get("citation")
                if isinstance(citation, Mapping):
                    check_path(citation.get("path"), "table change citation")
        statements = facts.get("statements")
        if isinstance(statements, Mapping):
            for change in _list(statements.get("changes")):
                if not isinstance(change, Mapping):
                    continue
                check_path(change.get("path"), "statement finding")
                for side_name in ("before", "after"):
                    side = change.get(side_name)
                    if isinstance(side, Mapping):
                        check_path(side.get("path"), f"statement {side_name}")
        for fact in _list(facts.get("direct_facts")):
            if isinstance(fact, Mapping):
                citation = fact.get("citation")
                if isinstance(citation, Mapping):
                    check_path(citation.get("path"), "direct fact citation")
        for observed in _list(facts.get("observed_statements")):
            if isinstance(observed, Mapping):
                check_path(observed.get("path"), "observed statement")
        errors.extend(citation_errors)
    return errors


# ---------------------------------------------------------------------------
# Conflict detection (retain both sides; never adjudicate)
# ---------------------------------------------------------------------------


def _iter_verification_checks(verification: Any) -> list[Mapping[str, Any]]:
    if not isinstance(verification, Mapping):
        return []
    values = verification.get("values")
    if not isinstance(values, Mapping):
        return []
    checks = values.get("checks")
    if not isinstance(checks, list):
        return []
    return [item for item in checks if isinstance(item, Mapping)]


def _audit_round_text(round_item: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key in ("title", "summary"):
        value = round_item.get(key)
        if isinstance(value, str):
            parts.append(value)
    for change in _list(round_item.get("claim_changes")):
        if isinstance(change, Mapping):
            for key in ("note",):
                value = change.get(key)
                if isinstance(value, str):
                    parts.append(value)
            for side_name in ("before", "after"):
                side = change.get(side_name)
                if isinstance(side, Mapping):
                    scope = side.get("scope")
                    if isinstance(scope, str):
                        parts.append(scope)
    return " ".join(parts)


def detect_conflicts(
    facts: Mapping[str, Any],
    audit: Mapping[str, Any],
    verification: Any = None,
) -> list[dict[str, Any]]:
    """Return conflicts between agent assertions and Basic facts.

    Both the agent side and the Basic side are preserved.  No winner is chosen.
    """
    conflicts: list[dict[str, Any]] = []
    identity = _mapping(facts.get("identity"))
    snapshot_fp = str(identity.get("snapshot_fingerprint") or "")
    # 1. L3 numeric assertions that did not verify against the snapshot cells.
    for check in _iter_verification_checks(verification):
        check_status = str(check.get("status") or "")
        round_id = str(check.get("round_id") or "")
        check_id = str(check.get("id") or "")
        statement = str(check.get("statement") or "")
        for assertion in _list(check.get("assertions")):
            if not isinstance(assertion, Mapping):
                continue
            assertion_status = str(assertion.get("status") or "")
            if assertion_status == "verified":
                continue
            actual = assertion.get("actual")
            if actual is None:
                continue
            conflicts.append(
                {
                    "kind": "agent_vs_numeric_fact",
                    "status": "conflict",
                    "round_id": round_id,
                    "check_id": check_id,
                    "agent_side": {
                        "kind": "agent_interpretation",
                        "statement": statement,
                        "path": assertion.get("path"),
                        "locator": assertion.get("locator"),
                        "field": assertion.get("field"),
                        "op": assertion.get("op"),
                        "expected": assertion.get("expected"),
                        "tolerance": assertion.get("tolerance"),
                        "status": assertion_status,
                        "reason": assertion.get("reason"),
                    },
                    "fact_side": {
                        "kind": "directly_checkable_fact",
                        "source": "basic_facts",
                        "snapshot_fingerprint": snapshot_fp,
                        "path": assertion.get("path"),
                        "locator": assertion.get("locator"),
                        "field": assertion.get("field"),
                        "actual": actual,
                        "verification_status": assertion_status,
                    },
                    "note": (
                        "The agent's explicit numeric assertion and the snapshot cell "
                        "value disagree (or the assertion could not be verified). Both "
                        "sides are retained; Roundweft does not decide which scientific "
                        "interpretation is right."
                    ),
                }
            )
    # 2. Explicit rule wording findings versus agent round wording.
    findings = [
        item
        for item in _list(facts.get("rule_findings"))
        if isinstance(item, Mapping)
    ]
    for round_item in _list(_mapping(audit).get("rounds")):
        if not isinstance(round_item, Mapping):
            continue
        round_id = str(round_item.get("id") or "")
        agent_text = _audit_round_text(round_item)
        if not agent_text:
            continue
        for finding in findings:
            aspects = [
                item for item in _list(finding.get("aspects")) if isinstance(item, Mapping)
            ]
            for aspect in aspects:
                aspect_name = str(aspect.get("aspect") or "")
                after = aspect.get("after")
                agent_reading: str | None = None
                if aspect_name == "support_status":
                    agent_reading = _statements.classify_conclusion_support(agent_text)
                elif aspect_name == "polarity":
                    agent_reading = _statements.classify_hypothesis_polarity(agent_text)
                else:
                    continue
                if agent_reading in (None, "mixed", "negated", "null"):
                    continue
                if isinstance(after, str) and agent_reading != after:
                    conflicts.append(
                        {
                            "kind": "agent_vs_rule_wording",
                            "status": "conflict",
                            "round_id": round_id,
                            "agent_side": {
                                "kind": "agent_interpretation",
                                "summary": str(round_item.get("summary") or ""),
                                "reading": agent_reading,
                            },
                            "fact_side": {
                                "kind": "rule_identified",
                                "source": "basic_facts",
                                "rule": finding.get("rule"),
                                "category": finding.get("category"),
                                "id": finding.get("id"),
                                "path": finding.get("path"),
                                "before": (finding.get("before") or {}).get("text")
                                if isinstance(finding.get("before"), Mapping)
                                else None,
                                "after": (finding.get("after") or {}).get("text")
                                if isinstance(finding.get("after"), Mapping)
                                else None,
                                "aspect": aspect,
                            },
                            "note": (
                                "The agent's wording and the rule-identified explicit "
                                "statement wording differ. Both sides are retained; "
                                "Roundweft does not adjudicate the interpretation."
                            ),
                        }
                    )
    return conflicts


# ---------------------------------------------------------------------------
# Semantic report panel
# ---------------------------------------------------------------------------


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value).strip()


def _plain_value(value: Any) -> str:
    if isinstance(value, Mapping):
        return " · ".join(
            f"{key}: {_plain_value(item)}" for key, item in value.items() if _plain_value(item)
        )
    if isinstance(value, (list, tuple)):
        return " · ".join(_plain_value(item) for item in value if _plain_value(item))
    return _text(value)


def _safe_path_html(value: Any) -> str:
    normalized = _safe_relative(value)
    if normalized is None:
        return "—"
    return _esc(normalized)


def _format_number(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if not math.isfinite(number):
            return _esc(value)
        if number == int(number) and abs(number) < 1e15:
            return str(int(number))
        return f"{number:.6g}"
    return _esc(_text(value))


def render_basic_facts_panel(
    monitor_info: Any,
    audit: Mapping[str, Any],
    verification: Any = None,
) -> str:
    """Render Basic facts, rule findings, agent interpretation and conflicts."""
    monitor = _mapping(monitor_info)
    facts = monitor.get("basic_facts")
    if not isinstance(facts, Mapping):
        return ""
    audit_mapping = _mapping(audit)
    project = _mapping(audit_mapping.get("project"))
    envelope = _mapping(audit_mapping.get("envelope"))
    snapshot = _mapping(monitor.get("snapshot"))
    snapshot_fp = snapshot.get("fingerprint") or _mapping(facts.get("identity")).get(
        "snapshot_fingerprint"
    )
    errors = validate_basic_facts_identity(
        facts,
        project_id=project.get("id"),
        envelope_id=envelope.get("id"),
        envelope_version=envelope.get("version"),
        snapshot_fingerprint=snapshot_fp,
        scope_fingerprint=None,
        manifest_files=None,
    )
    identity = _mapping(facts.get("identity"))
    parts: list[str] = [
        '<section class="panel basic-facts-panel" id="basic-facts" '
        'aria-labelledby="basic-facts-title">',
        '<div class="panel-head"><h3 id="basic-facts-title">Basic 事实与代理判断 '
        '<span class="panel-kicker">Basic facts and agent interpretation</span></h3>'
        '<span class="panel-kicker">Same-snapshot · model-free facts</span></div>',
    ]
    if errors:
        parts.append(
            '<div class="verification-alert is-failed" role="alert">'
            "<strong>Basic facts were not used:</strong> "
            + _esc("; ".join(errors))
            + "</div>"
        )
    else:
        parts.append(
            '<p class="panel-note">事实校验 / Identity check: '
            f"facts v{_esc(facts.get('facts_version'))} · project <code>{_esc(identity.get('project_id'))}</code>"
            f" · envelope <code>{_esc(identity.get('envelope_id'))}</code> v{_esc(identity.get('envelope_version'))}"
            f" · snapshot <code>{_esc(str(snapshot_fp or '')[:16])}</code>"
            f" · scope <code>{_esc(str(identity.get('scope_fingerprint') or '')[:16])}</code>"
            " · 已与当前快照和版本核对 / validated against the current snapshot and version.</p>"
        )
    if isinstance(facts.get("limitations"), list) and facts.get("limitations"):
        parts.append(
            '<p class="panel-note">覆盖限制 / Coverage limits: '
            + " ".join(
                f"<span>{_esc(item)}</span>"
                for item in facts.get("limitations", [])[:8]
                if isinstance(item, str)
            )
            + "</p>"
        )
    if errors:
        parts.append("</section>")
        return "".join(parts)

    parts.append('<div class="layout">')
    parts.append(
        '<section class="card" id="basic-facts-direct" aria-labelledby="basic-facts-direct-title">'
        '<div class="card-head"><h3 id="basic-facts-direct-title">可直接核对的事实 '
        '<span class="micro">Directly checkable facts</span></h3></div>'
        '<p class="panel-note">由同一快照中的选中文件机械计算，不调用模型；引用相对路径可追溯。</p>'
    )
    direct_facts = [
        item for item in _list(facts.get("direct_facts")) if isinstance(item, Mapping)
    ]
    if direct_facts:
        rows: list[str] = []
        for fact in direct_facts[:60]:
            citation = _mapping(fact.get("citation"))
            cite = ""
            if citation:
                cite = (
                    ' <code>'
                    + _safe_path_html(citation.get("path"))
                    + (" · " + _esc(citation.get("locator")) if citation.get("locator") else "")
                    + "</code>"
                )
            rows.append(
                "<li>"
                f"<strong>{_esc(fact.get('kind'))}</strong>"
                + (
                    f" <code>{_safe_path_html(fact.get('path'))}</code>"
                    if fact.get("path")
                    else ""
                )
                + f": {_esc(fact.get('fact'))}"
                + (
                    f" <span class=\"micro\">status: {_esc(fact.get('status'))}</span>"
                    if fact.get("status")
                    else ""
                )
                + cite
                + "</li>"
            )
        parts.append(f'<ul class="note-list">{"".join(rows)}</ul>')
    else:
        parts.append('<p class="empty-state">未记录直接事实。</p>')
    file_facts = _mapping(facts.get("files"))
    if file_facts:
        parts.append(
            '<p class="panel-note">选中文件变化 / Selected-file changes: '
            f"added {len(_list(file_facts.get('added')))} · "
            f"modified {len(_list(file_facts.get('modified')))} · "
            f"removed {len(_list(file_facts.get('removed')))} · "
            f"unchanged {_esc(file_facts.get('unchanged_count', 0))}</p>"
        )
    table_coverage = _mapping(facts.get("table_coverage"))
    if table_coverage.get("status") == "not_compared":
        parts.append(
            '<p class="panel-note">表变更未比较 / Table changes not compared: '
            f"{_esc(table_coverage.get('reason'))}</p>"
        )
    parts.append("</section>")

    parts.append(
        '<section class="card" id="basic-facts-rules" aria-labelledby="basic-facts-rules-title">'
        '<div class="card-head"><h3 id="basic-facts-rules-title">规则识别 '
        '<span class="micro">Rule-identified</span></h3></div>'
        '<p class="panel-note">只识别明确标注的标题或字段，并保留原文前后、行号与规则来源；'
        "规则输出不等于研究质量或真实性判断。</p>"
    )
    statements = _mapping(facts.get("statements"))
    statement_changes = [
        item for item in _list(statements.get("changes")) if isinstance(item, Mapping)
    ]
    rule_findings = [
        item for item in _list(facts.get("rule_findings")) if isinstance(item, Mapping)
    ]
    if rule_findings:
        finding_rows: list[str] = []
        for finding in rule_findings[:60]:
            status = _esc(finding.get("status"))
            category = _esc(finding.get("category"))
            explicit_id = _esc(finding.get("id")) if finding.get("id") else ""
            rule = _mapping(finding.get("rule"))
            before = _mapping(finding.get("before"))
            after = _mapping(finding.get("after"))
            aspect_bits: list[str] = []
            for aspect in _list(finding.get("aspects")):
                if isinstance(aspect, Mapping):
                    aspect_bits.append(
                        f"{_esc(aspect.get('aspect'))}: "
                        f"{_esc(_plain_value(aspect.get('before')))} → "
                        f"{_esc(_plain_value(aspect.get('after')))}"
                    )
            finding_rows.append(
                "<li>"
                f"<strong>{status}</strong> · {category}"
                + (f" · <code>{explicit_id}</code>" if explicit_id else "")
                + (
                    f" · <code>{_safe_path_html(finding.get('path'))}"
                    + (
                        f":{_esc(after.get('line') or before.get('line'))}"
                        if (after.get("line") or before.get("line"))
                        else ""
                    )
                    + "</code>"
                    if finding.get("path")
                    else ""
                )
                + (
                    f"<br>before: {_esc(before.get('text'))}"
                    if before
                    else ""
                )
                + (
                    f"<br>after: {_esc(after.get('text'))}"
                    if after
                    else ""
                )
                + (
                    f"<br>rule: <code>{_esc(rule.get('id'))}</code> "
                    f"<code>{_esc(rule.get('source'))}</code>"
                    if rule
                    else ""
                )
                + (
                    f"<br>{' ; '.join(aspect_bits)}"
                    if aspect_bits
                    else ""
                )
                + "</li>"
            )
        parts.append(f'<ul class="note-list">{"".join(finding_rows)}</ul>')
    else:
        statement_status = _text(statements.get("status"))
        statement_reason = _text(statements.get("reason"))
        parts.append(
            '<p class="empty-state">未检测到规则识别的明确陈述变化。 '
            f"<span>Status: {_esc(statement_status or 'not_recorded')}"
            + (
                f" · reason: {_esc(statement_reason)}"
                if statement_reason
                else ""
            )
            + "</span></p>"
        )
        observed_statements = [
            item
            for item in _list(facts.get("observed_statements"))
            if isinstance(item, Mapping)
        ]
        if observed_statements:
            observed_rows: list[str] = []
            for item in observed_statements[:60]:
                rule = _mapping(item.get("rule"))
                observed_rows.append(
                    "<li>"
                    f"<strong>{_esc(item.get('category'))}</strong>"
                    + (
                        f" · <code>{_esc(item.get('id'))}</code>"
                        if item.get("id")
                        else ""
                    )
                    + f" · <code>{_safe_path_html(item.get('path'))}"
                    + (
                        f":{_esc(item.get('line'))}"
                        if item.get("line")
                        else ""
                    )
                    + "</code>"
                    + f"<br>{_esc(item.get('text'))}"
                    + (
                        f"<br>rule: <code>{_esc(rule.get('id'))}</code> "
                        f"<code>{_esc(rule.get('source'))}</code>"
                        if rule
                        else ""
                    )
                    + "</li>"
                )
            parts.append(
                '<p class="panel-note">当前快照中明确标注的陈述 / Explicitly labelled '
                "statements in this snapshot:</p>"
                f'<ul class="note-list">{"".join(observed_rows)}</ul>'
            )
    if statement_changes:
        parts.append(
            f'<p class="panel-note">Statement findings: <strong>{len(statement_changes)}</strong>'
            f" · coverage status: <code>{_esc(statements.get('status'))}</code>"
            + (
                f" · reason: <code>{_esc(statements.get('reason'))}</code>"
                if statements.get("reason")
                else ""
            )
            + "</p>"
        )
    statement_limitations = _list(statements.get("limitations")) or _list(
        _mapping(statements.get("coverage")).get("limitations")
    )
    if statement_limitations:
        parts.append(
            '<p class="panel-note">覆盖限制 / Statement coverage: '
            + " ".join(
                f"<span>{_esc(item)}</span>"
                for item in statement_limitations[:8]
                if isinstance(item, str)
            )
            + "</p>"
        )
    parts.append("</section>")

    parts.append(
        '<section class="card" id="basic-facts-agent" aria-labelledby="basic-facts-agent-title">'
        '<div class="card-head"><h3 id="basic-facts-agent-title">代理解释 '
        '<span class="micro">Agent interpretation</span></h3></div>'
        '<p class="panel-note">以下标签与摘要由外部代理产生，依赖模型/上下文，'
        "不是可直接核对的事实；保留引用供追溯。</p>"
    )
    agent_rounds = [
        item for item in _list(audit_mapping.get("rounds")) if isinstance(item, Mapping)
    ]
    if agent_rounds:
        agent_rows: list[str] = []
        for round_item in agent_rounds[:40]:
            refs = [
                ref
                for ref in _list(round_item.get("evidence_refs"))
                if isinstance(ref, Mapping)
            ]
            ref_bits = []
            for ref in refs[:4]:
                ref_bits.append(
                    f'{_safe_path_html(ref.get("path"))}'
                    + (f' · {_esc(ref.get("locator"))}' if ref.get("locator") else "")
                )
            summary = _text(round_item.get("summary"))
            if len(summary) > 360:
                summary = summary[:360] + "…"
            agent_rows.append(
                "<li>"
                f"Round <strong>{_esc(round_item.get('id'))}</strong> · "
                f"{_esc(round_item.get('primary_effect'))} · "
                f"{_esc(round_item.get('title'))}"
                f"<br>{_esc(summary)}"
                + (
                    f"<br>citations: {'; '.join(ref_bits)}"
                    if ref_bits
                    else ""
                )
                + "</li>"
            )
        parts.append(f'<ul class="note-list">{"".join(agent_rows)}</ul>')
    else:
        parts.append('<p class="empty-state">审计记录中没有轮次解释。</p>')
    claims = [
        item for item in _list(audit_mapping.get("claims")) if isinstance(item, Mapping)
    ]
    if claims:
        claim_rows = [
            "<li><code>"
            + _esc(claim.get("id"))
            + "</code>: "
            + _esc(claim.get("statement"))
            + "</li>"
            for claim in claims[:30]
        ]
        parts.append(
            '<p class="panel-note">代理记录的主张 / Agent-recorded claims:</p>'
            f'<ul class="note-list">{"".join(claim_rows)}</ul>'
        )
    parts.append("</section>")
    parts.append("</div>")

    conflicts = [
        item for item in _list(facts.get("conflicts")) + _list(monitor.get("basic_conflicts"))
        if isinstance(item, Mapping)
    ]
    deduped: list[Mapping[str, Any]] = []
    seen_conflicts: set[str] = set()
    for item in conflicts:
        marker = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
        if marker in seen_conflicts:
            continue
        seen_conflicts.add(marker)
        deduped.append(item)
    parts.append(
        '<section class="card" id="basic-facts-conflicts" aria-labelledby="basic-facts-conflicts-title">'
        '<div class="card-head"><h3 id="basic-facts-conflicts-title">冲突保留 '
        '<span class="micro">Conflicts kept side by side</span></h3></div>'
    )
    if deduped:
        conflict_rows: list[str] = []
        for conflict in deduped[:40]:
            agent_side = _mapping(conflict.get("agent_side"))
            fact_side = _mapping(conflict.get("fact_side"))
            conflict_rows.append(
                "<li>"
                f"<strong>{_esc(conflict.get('kind'))}</strong> · status "
                f"<code>{_esc(conflict.get('status'))}</code>"
                + (
                    f" · round <code>{_esc(conflict.get('round_id'))}</code>"
                    if conflict.get("round_id")
                    else ""
                )
                + "<br><strong>代理 / Agent:</strong> "
                + _esc(_plain_value(agent_side))
                + "<br><strong>Basic fact / 事实或规则:</strong> "
                + _esc(_plain_value(fact_side))
                + (
                    f"<br><span class=\"panel-note\">{_esc(conflict.get('note'))}</span>"
                    if conflict.get("note")
                    else ""
                )
                + "</li>"
            )
        parts.append(f'<ul class="note-list">{"".join(conflict_rows)}</ul>')
        parts.append(
            '<p class="panel-note">双方并列保留；Roundweft 不替用户裁决哪一方正确。'
            " Both sides are retained; Roundweft does not decide which side is right.</p>"
        )
    else:
        parts.append(
            '<p class="empty-state">未检测到代理判断与 Basic 事实的明确冲突。</p>'
        )
    parts.append("</section></section>")
    return "".join(parts)
