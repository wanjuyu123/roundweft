"""Attach explicit-statement comparisons to Basic observations.

The extraction and comparison rules live in :mod:`roundweft.statements`.  This
module contains the small, read-only adapters used by Basic mode:

* Git-history rounds compare a commit tree with its first-parent tree, using
  only visible changed Markdown/plain-text paths that are already part of the
  round's filtered file list.
* Disk/Git-tree readers enforce hidden/sensitive filters, safe relative paths,
  symlink/escape rejection, per-file size caps and a total byte budget.
* Non-Git inventory rounds and root commits have no previous text baseline and
  are reported as ``not_compared`` with an explicit reason.

Nothing in this module writes files or calls a model.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import statements as _statements
from .observations import (
    _git_bytes,
    _inspect_repo,
    _is_visible,
    _ls_tree,
    _resolve_commit,
)

__all__ = [
    "not_compared_statements",
    "decode_text_bytes",
    "new_budget",
    "charge_budget",
    "attach_round_statements",
    "statement_summary",
]


def not_compared_statements(
    reason: str, *, note: str = ""
) -> dict[str, Any]:
    """Return a complete statement block with an explicit not-compared reason."""
    block = _statements.compare_statement_files(
        None,
        None,
        old_available=False,
        reason=reason,
    )
    if note:
        for entry in block.get("changes", []):
            if entry.get("status") == "not_compared":
                entry["note"] = note
        coverage = block.setdefault("coverage", {})
        limitations = list(coverage.get("limitations") or [])
        if note not in limitations:
            limitations.append(note)
        coverage["limitations"] = limitations
        block["limitations"] = limitations
    return block


def decode_text_bytes(data: bytes | None) -> tuple[str | None, str]:
    """Decode UTF-8/UTF-16 text; return ``(text, problem)``."""
    if data is None:
        return None, "unreadable"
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


def new_budget(limit: int | None = None) -> dict[str, int]:
    return {"limit": limit if limit is not None else _statements.MAX_TOTAL_BYTES_PER_COMPARE, "used": 0}


def charge_budget(budget: dict[str, int], data: bytes) -> bool:
    size = len(data)
    if budget["used"] + size > budget["limit"]:
        return False
    budget["used"] += size
    return True


def _tree_doc(
    repo: Mapping[str, Any],
    tree: Mapping[str, Mapping[str, Any]],
    relative: str,
    *,
    version: str,
    budget: dict[str, int],
) -> dict[str, Any]:
    prefix = str(repo.get("prefix") or "")
    entry = tree.get(prefix + relative)
    if entry is None:
        return {
            "text": None,
            "problem": "missing",
            "provided": True,
            "version": version,
        }
    if entry.get("type") != "blob":
        return {
            "text": None,
            "problem": "not_regular",
            "provided": True,
            "version": version,
        }
    size = entry.get("size")
    if isinstance(size, int) and size > _statements.MAX_STATEMENT_BYTES:
        return {
            "text": None,
            "problem": "above_size_cap",
            "provided": True,
            "version": version,
        }
    oid = entry.get("oid")
    if not isinstance(oid, str) or not oid:
        return {
            "text": None,
            "problem": "unreadable",
            "provided": True,
            "version": version,
        }
    data = _git_bytes(["cat-file", "blob", oid], repo["top"])
    if data is None:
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


def _round_entries(round_item: Mapping[str, Any]) -> tuple[dict[str, list[str]], list[tuple[str, str]]]:
    files = round_item.get("files")
    files = files if isinstance(files, Mapping) else {}
    added = [str(path) for path in files.get("added", []) if isinstance(path, str)]
    modified = [str(path) for path in files.get("modified", []) if isinstance(path, str)]
    removed = [str(path) for path in files.get("removed", []) if isinstance(path, str)]
    renamed_pairs: list[tuple[str, str]] = []
    for item in files.get("renamed", []):
        if isinstance(item, Mapping):
            old = item.get("from")
            new = item.get("to")
            if isinstance(old, str) and isinstance(new, str):
                renamed_pairs.append((old, new))
    return (
        {"added": added, "modified": modified, "removed": removed},
        renamed_pairs,
    )


def attach_round_statements(
    observations: Mapping[str, Any],
    project_root: str | Path,
) -> None:
    """Attach ``statements`` to each round of a Basic observation in place."""
    rounds = observations.get("rounds")
    if not isinstance(rounds, list):
        return
    try:
        root = Path(project_root).resolve()
    except (OSError, TypeError, ValueError):
        root = None
    repo = None
    if root is not None:
        try:
            repo = _inspect_repo(root)
        except (OSError, ValueError):
            repo = None

    for round_item in rounds:
        if not isinstance(round_item, dict):
            continue
        source = round_item.get("source")
        source = source if isinstance(source, Mapping) else {}
        if source.get("kind") != "git" or repo is None:
            round_item["statements"] = not_compared_statements(
                "git_unavailable"
                if source.get("kind") == "git"
                else "no_baseline",
                note=(
                    "Git history is unavailable, so no historical text comparison was performed."
                    if source.get("kind") == "git"
                    else "This round has no historical diff baseline; Basic reports an inventory only."
                ),
            )
            continue
        commit = _resolve_commit(repo, source.get("ref"))
        parent_ref = round_item.get("parent")
        parent = (
            _resolve_commit(repo, parent_ref.get("ref"))
            if isinstance(parent_ref, Mapping)
            else None
        )
        if commit is None or parent is None:
            round_item["statements"] = not_compared_statements(
                "no_baseline",
                note=(
                    "Root commit or unresolved parent: there is no previous text version, "
                    "so this commit establishes a baseline rather than a statement comparison."
                ),
            )
            continue
        old_tree = _ls_tree(repo, parent)
        new_tree = _ls_tree(repo, commit)
        if old_tree is None or new_tree is None:
            round_item["statements"] = not_compared_statements(
                "git_history_unavailable",
                note="The parent or commit tree could not be read from Git.",
            )
            continue
        files_info, renamed_pairs = _round_entries(round_item)
        budget = new_budget()
        old_docs: dict[str, Any] = {}
        new_docs: dict[str, Any] = {}
        rename_pairs: list[tuple[str, str]] = []

        def visible_text(path: str) -> bool:
            return _is_visible(path) and _statements.is_statement_text_path(path)

        old_paths: set[str] = set()
        new_paths: set[str] = set()
        for path in files_info["modified"]:
            if visible_text(path):
                old_paths.add(path)
                new_paths.add(path)
        for path in files_info["removed"]:
            if visible_text(path):
                old_paths.add(path)
        for path in files_info["added"]:
            if visible_text(path):
                new_paths.add(path)
        for old_path, new_path in renamed_pairs:
            if visible_text(old_path) and visible_text(new_path):
                old_paths.add(old_path)
                new_paths.add(new_path)
                rename_pairs.append((old_path, new_path))
        # Respect the per-comparison file cap without reading beyond it.
        old_paths_sorted = sorted(old_paths)
        new_paths_sorted = sorted(new_paths)
        over_cap = max(
            len(old_paths_sorted) - _statements.MAX_FILES_PER_COMPARE,
            len(new_paths_sorted) - _statements.MAX_FILES_PER_COMPARE,
            0,
        )
        old_paths_sorted = old_paths_sorted[: _statements.MAX_FILES_PER_COMPARE]
        new_paths_sorted = new_paths_sorted[: _statements.MAX_FILES_PER_COMPARE]
        for path in old_paths_sorted:
            old_docs[path] = _tree_doc(
                repo, old_tree, path, version=parent, budget=budget
            )
        for path in new_paths_sorted:
            new_docs[path] = _tree_doc(
                repo, new_tree, path, version=commit, budget=budget
            )
        extra_limitations = []
        if over_cap:
            extra_limitations.append(
                f"Round {round_item.get('id')}: statement comparison was limited to "
                f"{_statements.MAX_FILES_PER_COMPARE} text files per side."
            )
        if not old_docs and not new_docs:
            block = not_compared_statements(
                "no_text_changes",
                note="No visible changed Markdown/plain-text file was part of this round.",
            )
            # A round with a known parent and no changed text files did compare
            # (there were simply no eligible files).
            block["status"] = "compared"
            block["reason"] = None
            block["changes"] = []
            block["counts"] = {
                "added": 0,
                "modified": 0,
                "removed": 0,
                "unknown": 0,
                "not_compared": 0,
                "unchanged": 0,
            }
            block["coverage"] = {
                "status": "compared",
                "reason": None,
                "compared_files": [],
                "not_compared_files": [],
                "conflicts": [],
                "limitations": [
                    "No visible changed Markdown/plain-text file was part of this round; "
                    "only explicitly labelled headings/fields are extracted."
                ],
            }
            block["limitations"] = block["coverage"]["limitations"]
            round_item["statements"] = block
            continue
        block = _statements.compare_statement_files(
            old_docs,
            new_docs,
            old_version=parent,
            new_version=commit,
            rename_pairs=rename_pairs,
            limitations=extra_limitations,
        )
        round_item["statements"] = block


def statement_summary(observations: Mapping[str, Any]) -> dict[str, Any]:
    """Build a compact JSON-safe summary of statement comparisons."""
    rounds_with_changes: list[str] = []
    rounds_with_unknown: list[str] = []
    rounds_without_comparison: list[str] = []
    total_counts = {
        "added": 0,
        "modified": 0,
        "removed": 0,
        "unknown": 0,
        "not_compared": 0,
        "unchanged": 0,
    }
    limitations: list[str] = []

    def add_limitation(text: str) -> None:
        if text and text not in limitations:
            limitations.append(text)

    rounds = observations.get("rounds")
    if isinstance(rounds, list):
        for round_item in rounds:
            if not isinstance(round_item, Mapping):
                continue
            rid = str(round_item.get("id"))
            block = round_item.get("statements")
            if not isinstance(block, Mapping):
                continue
            counts = block.get("counts")
            if isinstance(counts, Mapping):
                for key in total_counts:
                    value = counts.get(key)
                    if isinstance(value, int) and not isinstance(value, bool):
                        total_counts[key] += value
            changes = block.get("changes")
            if isinstance(changes, list):
                if any(
                    isinstance(item, Mapping)
                    and item.get("status") in ("added", "modified", "removed")
                    for item in changes
                ):
                    rounds_with_changes.append(rid)
                if any(
                    isinstance(item, Mapping) and item.get("status") == "unknown"
                    for item in changes
                ):
                    rounds_with_unknown.append(rid)
            if block.get("status") in ("not_compared",):
                rounds_without_comparison.append(rid)
            for item in block.get("limitations", []) if isinstance(block.get("limitations"), list) else []:
                if isinstance(item, str):
                    add_limitation(item)

    workspace_counts: dict[str, Any] = {}
    for key in ("working_state", "since_last_run"):
        change_set = observations.get(key)
        if isinstance(change_set, Mapping):
            block = change_set.get("statements")
            if isinstance(block, Mapping):
                workspace_counts[key] = {
                    "status": block.get("status"),
                    "reason": block.get("reason"),
                    "counts": block.get("counts"),
                }
                for item in block.get("limitations", []) if isinstance(block.get("limitations"), list) else []:
                    if isinstance(item, str):
                        add_limitation(item)
    return {
        "version": _statements.STATEMENT_VERSION,
        "rounds_with_statement_changes": rounds_with_changes,
        "rounds_with_unknown_statements": rounds_with_unknown,
        "rounds_without_statement_comparison": rounds_without_comparison,
        "round_counts": total_counts,
        "workspace": workspace_counts,
        "limitations": limitations[:24],
    }
