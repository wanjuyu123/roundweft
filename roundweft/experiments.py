"""Run controlled known-change (metamorphic) experiments on isolated copies.

The harness applies declared file transformations to fresh copies of a research
project, runs a user-supplied external auditor on the baseline and on each case,
and evaluates declared label/claim-change invariants.  It does not judge truth,
run a model itself, or compute majority votes.

Layout under ``out_dir`` (all paths in the report are POSIX paths relative to
``out_dir``)::

    experiments.json
    baseline/
        audit.json
        project/            (fresh, unperturbed copy; omitted when baseline_audit
        snapshot/            is supplied by the caller)
        task/               (run_audit workdir: TASK.md, request.json, ...)
    cases/<case-id>/
        audit.json
        project/            (fresh perturbed copy)
        snapshot/
        task/               (run_audit workdir: TASK.md, request.json, ...)

Each case starts from a fresh copy of the original project; cases are never
cumulative.  The original project is only read.  ``out_dir`` must be outside the
project root and must be absent, an empty directory, or not exist yet.

Transformations that rename or delete a path listed in
``envelope.round_sources`` update a supplied base-draft mapping in place.
Renaming a directory also rewrites listed paths beneath it (``notes`` ->
``archive`` maps ``notes/round-01.md`` to ``archive/round-01.md``); deleting a
directory removes listed paths beneath it.  If a delete leaves any declared
round without a source, the entire ``round_sources`` key is dropped (never left
partially covering the envelope), the delete record carries
``round_sources_dropped: true`` and ``round_sources_affected_round_ids``, and
the auditor reconstructs round boundaries from the snapshot.
"""

from __future__ import annotations

import codecs
import csv
import io
import json
import math
import re
import shutil
from collections.abc import Mapping, MutableMapping, Sequence
from copy import deepcopy
from pathlib import Path, PurePosixPath
from typing import Any

from .handoff import HandoffError, run_audit
from .pack import PackError, pack_project
from .protocol import canonical_protocol, resolve_protocol
from .schema import CLAIM_CHANGE_TYPES, validate_dataset

EXPERIMENT_REPORT_VERSION = "0.1"
SUITE_VERSION = "0.1"
CASE_ID = re.compile(r"^[a-z][a-z0-9_-]*$")

_CASE_KEYS = frozenset({"id", "description", "transformations", "expect"})
_EXPECT_KEYS = ("round_ids", "primary_effect", "effects", "claim_change_types")
_EXPECT_BLOCKS = ("primary_effect", "effects", "claim_change_types")
_TRANSFORMATION_FIELDS: dict[str, tuple[str, ...]] = {
    "rename": ("path", "to"),
    "copy": ("path", "to"),
    "delete": ("path",),
    "append_text": ("path", "text"),
    "replace_text": ("path", "old", "new"),
    "replace_csv_value": ("path", "row", "column", "value"),
    "add_text_file": ("path", "text"),
}
_NO_CHANGE = object()


class ExperimentError(ValueError):
    """Raised when an experiment suite, base, project, or transform is invalid."""


# ---------------------------------------------------------------------------
# Safe paths
# ---------------------------------------------------------------------------


def safe_relative_path(value: Any, *, field: str = "path") -> str:
    """Validate a forward-slash relative path that cannot escape a project root."""
    if not isinstance(value, str) or not value:
        raise ExperimentError(
            f"{field} must be a non-empty forward-slash relative path"
        )
    if value != value.strip():
        raise ExperimentError(
            f"{field} must not start or end with whitespace: {value!r}"
        )
    if "\\" in value or "\x00" in value:
        raise ExperimentError(
            f"{field} must be a safe forward-slash relative path without "
            f"backslashes or NUL bytes: {value!r}"
        )
    if value.startswith("/") or PurePosixPath(value).is_absolute():
        raise ExperimentError(
            f"{field} must be a safe relative path, not absolute: {value!r}"
        )
    parts = value.split("/")
    if any(not part for part in parts):
        raise ExperimentError(
            f"{field} must not contain empty path segments: {value!r}"
        )
    if any(part in (".", "..") for part in parts):
        raise ExperimentError(
            f"{field} must not contain '.' or '..' path segments: {value!r}"
        )
    if any(":" in part for part in parts):
        raise ExperimentError(
            f"{field} must be a safe relative path without drive letters or "
            f"colons: {value!r}"
        )
    return value


def _validated_project_root(project_root: str | Path) -> Path:
    if isinstance(project_root, str) and not project_root.strip():
        raise ExperimentError("project_root must not be empty")
    try:
        root = Path(project_root).resolve()
    except (TypeError, OSError) as error:
        raise ExperimentError(f"invalid project root: {project_root!r}") from error
    if not root.is_dir():
        raise ExperimentError(f"project root is not a directory: {project_root}")
    return root


def _project_candidate(
    project_root: Path, relative: str, field: str
) -> tuple[Path, Path]:
    candidate = project_root.joinpath(*relative.split("/"))
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(project_root)
    except ValueError as error:
        raise ExperimentError(
            f"{field} resolves outside the project root: {relative!r}"
        ) from error
    return candidate, resolved


def resolve_project_path(
    project_root: str | Path, relative: Any, *, field: str = "path"
) -> Path:
    """Return the resolved path for ``relative`` inside ``project_root``.

    Syntax is checked by :func:`safe_relative_path`; the resolved path (including
    symlink targets) must remain inside the project root.
    """
    root = _validated_project_root(project_root)
    path = safe_relative_path(relative, field=field)
    _, resolved = _project_candidate(root, path, field)
    return resolved


# ---------------------------------------------------------------------------
# Transform validation
# ---------------------------------------------------------------------------


def _validate_transformation(raw: Any, where: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ExperimentError(f"{where} must be an object")
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in _TRANSFORMATION_FIELDS:
        raise ExperimentError(
            f"{where}.kind must be one of {tuple(_TRANSFORMATION_FIELDS)}"
        )
    label = f"{where} ({kind})"
    fields = _TRANSFORMATION_FIELDS[kind]
    missing = [name for name in fields if name not in raw]
    if missing:
        raise ExperimentError(
            f"{label} is missing field(s): {', '.join(missing)}"
        )
    extra = sorted(str(name) for name in raw if name not in ("kind", *fields))
    if extra:
        raise ExperimentError(
            f"{label} has unknown field(s): {', '.join(extra)}"
        )

    record: dict[str, Any] = {"kind": kind}
    for name in fields:
        value = raw[name]
        if name in ("path", "to"):
            record[name] = safe_relative_path(value, field=f"{label}.{name}")
        elif name == "text":
            if not isinstance(value, str):
                raise ExperimentError(f"{label}.text must be a string")
            record[name] = value
        elif name in ("old", "new"):
            if not isinstance(value, str):
                raise ExperimentError(f"{label}.{name} must be a string")
            if name == "old" and not value:
                raise ExperimentError(f"{label}.old must be a non-empty string")
            record[name] = value
        elif name == "row":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ExperimentError(f"{label}.row must be an integer")
            if value < 2:
                raise ExperimentError(
                    f"{label}.row must be >= 2 because row 1 is the header row"
                )
            record[name] = value
        elif name == "column":
            if not isinstance(value, str) or not value.strip():
                raise ExperimentError(
                    f"{label}.column must be a non-empty string"
                )
            record[name] = value
        elif name == "value":
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise ExperimentError(
                    f"{label}.value must be a string, integer, or finite float"
                )
            if isinstance(value, float) and not math.isfinite(value):
                raise ExperimentError(f"{label}.value must be finite")
            record[name] = value
    return record


# ---------------------------------------------------------------------------
# Applying transformations
# ---------------------------------------------------------------------------


def _refuse_symlink(candidate: Path, relative: str, field: str) -> None:
    if candidate.is_symlink():
        raise ExperimentError(f"{field} must not be a symbolic link: {relative!r}")


def _require_absent(candidate: Path, relative: str, field: str) -> None:
    if candidate.is_symlink() or candidate.exists():
        raise ExperimentError(f"{field} already exists: {relative!r}")


def _require_file(candidate: Path, relative: str, field: str) -> None:
    _refuse_symlink(candidate, relative, field)
    if not candidate.exists():
        raise ExperimentError(f"{field} does not exist: {relative!r}")
    if candidate.is_dir():
        raise ExperimentError(f"{field} is a directory, not a file: {relative!r}")
    if not candidate.is_file():
        raise ExperimentError(f"{field} is not a regular file: {relative!r}")


def _ensure_parent(candidate: Path, relative: str, field: str) -> None:
    try:
        candidate.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ExperimentError(
            f"could not create the parent directory for {field} {relative!r}: {error}"
        ) from error


def _read_text(candidate: Path, relative: str, field: str) -> tuple[str, bool]:
    try:
        raw = candidate.read_bytes()
    except OSError as error:
        raise ExperimentError(
            f"could not read {field} {relative!r}: {error}"
        ) from error
    bom = raw.startswith(codecs.BOM_UTF8)
    try:
        text = raw.decode("utf-8-sig" if bom else "utf-8")
    except UnicodeDecodeError as error:
        raise ExperimentError(
            f"{field} {relative!r} is not valid UTF-8 text"
        ) from error
    return text, bom


def _write_text(candidate: Path, text: str, bom: bool, relative: str) -> None:
    try:
        payload = (codecs.BOM_UTF8 if bom else b"") + text.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ExperimentError(
            f"text for {relative!r} cannot be encoded as UTF-8"
        ) from error
    try:
        candidate.write_bytes(payload)
    except OSError as error:
        raise ExperimentError(f"could not write {relative!r}: {error}") from error


def _count_occurrences(text: str, needle: str) -> int:
    count = 0
    start = 0
    while True:
        position = text.find(needle, start)
        if position == -1:
            return count
        count += 1
        start = position + 1


def _csv_cell_text(value: Any) -> str:
    return value if isinstance(value, str) else str(value)


def _replace_csv_cell(
    text: str, record: Mapping[str, Any], relative: str
) -> str:
    try:
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error as error:
        raise ExperimentError(
            f"could not parse CSV file {relative!r}: {error}"
        ) from error
    if not rows:
        raise ExperimentError(
            f"CSV file {relative!r} is empty; a header row is required"
        )
    header = [cell.strip() for cell in rows[0]]
    column = record["column"].strip()
    matches = [index for index, name in enumerate(header) if name == column]
    if not matches:
        available = ", ".join(repr(name) for name in header if name) or "(none)"
        raise ExperimentError(
            f"column {column!r} not found in the CSV header of {relative!r}; "
            f"available columns: {available}"
        )
    if len(matches) > 1:
        raise ExperimentError(
            f"column {column!r} is duplicated in the CSV header of {relative!r}"
        )
    column_index = matches[0]
    row = record["row"]
    if row > len(rows):
        raise ExperimentError(
            f"row {row} is out of range for {relative!r}; row 1 is the header and "
            f"the file has {len(rows) - 1} data row(s)"
        )
    data_row = list(rows[row - 1])
    if column_index >= len(data_row):
        raise ExperimentError(
            f"row {row} of {relative!r} has no cell for column {column!r} "
            f"(only {len(data_row)} cell(s))"
        )
    data_row[column_index] = _csv_cell_text(record["value"])
    rows[row - 1] = data_row

    newline = "\r\n" if "\r\n" in text else "\n"
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator=newline)
    try:
        writer.writerows(rows)
    except csv.Error as error:
        raise ExperimentError(
            f"could not write CSV file {relative!r}: {error}"
        ) from error
    output = buffer.getvalue()
    if not text.endswith(("\n", "\r")) and output.endswith(newline):
        output = output[: -len(newline)]
    return output


def _round_sources_state(
    base: MutableMapping[str, Any],
) -> tuple[MutableMapping[str, Any], list[Mapping[str, Any]]]:
    envelope = base.get("envelope")
    if not isinstance(envelope, MutableMapping):
        raise ExperimentError(
            "base.envelope must be an object to update round_sources"
        )
    sources = envelope.get("round_sources")
    if sources is None:
        return envelope, []
    if not isinstance(sources, list):
        raise ExperimentError("base.envelope.round_sources must be a list")
    for index, source in enumerate(sources):
        if not isinstance(source, Mapping):
            raise ExperimentError(
                f"base.envelope.round_sources[{index}] must be an object"
            )
        paths = source.get("paths")
        if not isinstance(paths, list):
            raise ExperimentError(
                f"base.envelope.round_sources[{index}].paths must be a list"
            )
        for path_index, value in enumerate(paths):
            safe_relative_path(
                value,
                field=(
                    f"base.envelope.round_sources[{index}].paths[{path_index}]"
                ),
            )
    return envelope, sources


def _plan_round_sources(
    base: MutableMapping[str, Any] | None,
    kind: str,
    path: str,
    to: str | None = None,
    *,
    directory: bool = False,
) -> Any:
    """Plan the round_sources change for a rename or delete.

    A renamed or deleted directory also affects round_sources paths beneath it;
    a renamed or deleted file matches only its exact listed path.
    """
    if base is None:
        return _NO_CHANGE
    envelope, sources = _round_sources_state(base)
    if not sources:
        return _NO_CHANGE

    if kind == "rename":
        if to is None:
            raise ExperimentError(
                "rename round_sources updates require a destination path"
            )
        updated: list[dict[str, Any]] = []
        changed = False
        for source in sources:
            old_paths = list(source["paths"])
            new_paths = []
            for item in old_paths:
                if item == path:
                    new_paths.append(to)
                elif directory and item.startswith(path + "/"):
                    new_paths.append(to + item[len(path):])
                else:
                    new_paths.append(item)
            if new_paths != old_paths:
                changed = True
            if len(set(new_paths)) != len(new_paths):
                raise ExperimentError(
                    f"rename destination {to!r} would duplicate a round_sources "
                    f"path in round {source.get('id')!r}"
                )
            new_source = dict(source)
            new_source["paths"] = new_paths
            updated.append(new_source)
        if not changed:
            return _NO_CHANGE
        return {"sources": updated, "dropped": False, "affected_round_ids": []}

    # delete
    updated = []
    removed_ids: list[str] = []
    changed = False
    for source in sources:
        old_paths = list(source["paths"])
        new_paths = [
            item
            for item in old_paths
            if item != path
            and not (directory and item.startswith(path + "/"))
        ]
        if new_paths != old_paths:
            changed = True
        if new_paths:
            new_source = dict(source)
            new_source["paths"] = new_paths
            updated.append(new_source)
        else:
            source_id = source.get("id")
            if isinstance(source_id, str):
                removed_ids.append(source_id)
    if not changed:
        return _NO_CHANGE

    remaining_ids = {source.get("id") for source in updated}
    declared = envelope.get("round_ids")
    declared_ids = (
        [rid for rid in declared if isinstance(rid, str)]
        if isinstance(declared, list)
        else []
    )
    coverage_lost = bool(declared_ids) and any(
        rid not in remaining_ids for rid in declared_ids
    )
    if not updated or coverage_lost:
        if declared_ids:
            affected = [
                rid for rid in declared_ids if rid not in remaining_ids
            ]
        else:
            affected = removed_ids
        affected = list(dict.fromkeys(affected))
        return {"sources": None, "dropped": True, "affected_round_ids": affected}
    return {"sources": updated, "dropped": False, "affected_round_ids": []}


def _commit_round_sources(
    base: MutableMapping[str, Any] | None, plan: Any
) -> None:
    if plan is _NO_CHANGE or base is None:
        return
    envelope = base["envelope"]
    if plan["sources"] is None:
        envelope.pop("round_sources", None)
    else:
        envelope["round_sources"] = plan["sources"]


def _apply_one(
    root: Path, record: dict[str, Any], base: MutableMapping[str, Any] | None
) -> None:
    kind = record["kind"]
    path = record["path"]
    candidate, resolved = _project_candidate(root, path, "path")

    if kind == "rename":
        to = record["to"]
        target, target_resolved = _project_candidate(root, to, "to")
        _refuse_symlink(candidate, path, "source path")
        if not candidate.exists():
            raise ExperimentError(f"source path does not exist: {path!r}")
        if not (candidate.is_file() or candidate.is_dir()):
            raise ExperimentError(
                f"source path is not a regular file or directory: {path!r}"
            )
        _require_absent(target, to, "rename destination")
        if candidate.is_dir():
            try:
                target_resolved.relative_to(resolved)
            except ValueError:
                pass
            else:
                raise ExperimentError(
                    f"rename destination {to!r} must not be inside the source "
                    f"directory {path!r}"
                )
        is_directory = candidate.is_dir()
        plan = _plan_round_sources(
            base, "rename", path, to, directory=is_directory
        )
        _ensure_parent(target, to, "rename destination")
        try:
            candidate.rename(target)
        except OSError as error:
            raise ExperimentError(
                f"could not rename {path!r} to {to!r}: {error}"
            ) from error
        _commit_round_sources(base, plan)
        return

    if kind == "copy":
        to = record["to"]
        target, _ = _project_candidate(root, to, "to")
        _refuse_symlink(candidate, path, "source path")
        if not candidate.exists():
            raise ExperimentError(f"source path does not exist: {path!r}")
        if candidate.is_dir():
            raise ExperimentError(
                f"copy source must be a regular file, not a directory: {path!r}"
            )
        if not candidate.is_file():
            raise ExperimentError(f"copy source is not a regular file: {path!r}")
        _require_absent(target, to, "copy destination")
        _ensure_parent(target, to, "copy destination")
        try:
            shutil.copyfile(candidate, target)
        except OSError as error:
            raise ExperimentError(
                f"could not copy {path!r} to {to!r}: {error}"
            ) from error
        return

    if kind == "delete":
        _refuse_symlink(candidate, path, "delete path")
        if not candidate.exists():
            raise ExperimentError(f"delete path does not exist: {path!r}")
        is_directory = candidate.is_dir()
        if not is_directory and not candidate.is_file():
            raise ExperimentError(
                f"delete path is not a regular file or directory: {path!r}"
            )
        plan = _plan_round_sources(
            base, "delete", path, directory=is_directory
        )
        try:
            if is_directory:
                shutil.rmtree(candidate)
            else:
                candidate.unlink()
        except OSError as error:
            raise ExperimentError(f"could not delete {path!r}: {error}") from error
        if isinstance(plan, dict) and plan["dropped"]:
            record["round_sources_dropped"] = True
            record["round_sources_affected_round_ids"] = list(
                plan["affected_round_ids"]
            )
        _commit_round_sources(base, plan)
        return

    if kind == "append_text":
        _require_file(candidate, path, "text file")
        text, bom = _read_text(candidate, path, "text file")
        _write_text(candidate, text + record["text"], bom, path)
        return

    if kind == "replace_text":
        _require_file(candidate, path, "text file")
        text, bom = _read_text(candidate, path, "text file")
        old = record["old"]
        occurrences = _count_occurrences(text, old)
        if occurrences != 1:
            raise ExperimentError(
                f"old text in {path!r} occurs {occurrences} time(s); "
                "exactly one occurrence is required"
            )
        position = text.find(old)
        updated = text[:position] + record["new"] + text[position + len(old):]
        _write_text(candidate, updated, bom, path)
        return

    if kind == "replace_csv_value":
        _require_file(candidate, path, "CSV file")
        text, bom = _read_text(candidate, path, "CSV file")
        updated = _replace_csv_cell(text, record, path)
        _write_text(candidate, updated, bom, path)
        return

    if kind == "add_text_file":
        _require_absent(candidate, path, "new text file")
        _ensure_parent(candidate, path, "new text file")
        _write_text(candidate, record["text"], False, path)
        return

    raise ExperimentError(f"unsupported transformation kind: {kind!r}")


def apply_transformations(
    project_root: str | Path,
    transformations: Sequence[Mapping[str, Any]],
    *,
    base: MutableMapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Mutate one isolated project copy and return records for what was applied.

    All transformations are structurally validated before any file is touched.
    ``base``, when supplied, is a per-case base-draft mapping whose
    ``envelope.round_sources`` paths are updated in place for rename and delete.
    The caller is responsible for passing only an isolated project copy.
    """
    root = _validated_project_root(project_root)
    if isinstance(transformations, (str, bytes)) or not isinstance(
        transformations, Sequence
    ):
        raise ExperimentError(
            "transformations must be a list of transformation objects"
        )
    records = [
        _validate_transformation(raw, f"transformation {index}")
        for index, raw in enumerate(transformations)
    ]
    if base is not None and not isinstance(base, MutableMapping):
        raise ExperimentError(
            "base must be a mutable mapping when supplied for round_sources updates"
        )
    applied: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        prefix = f"transformation {index} ({record['kind']})"
        try:
            _apply_one(root, record, base)
        except ExperimentError as error:
            message = str(error)
            if message.startswith(prefix):
                raise
            raise ExperimentError(f"{prefix}: {message}") from error
        except OSError as error:
            raise ExperimentError(f"{prefix}: {error}") from error
        applied.append(deepcopy(record))
    return applied


# ---------------------------------------------------------------------------
# Suite validation
# ---------------------------------------------------------------------------


def _effect_id_list(value: Any, where: str, effect_ids: set[str]) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ExperimentError(
            f"invalid suite: {where} must be a non-empty list of effect ids"
        )
    if any(not isinstance(item, str) or not item for item in value):
        raise ExperimentError(
            f"invalid suite: {where} must contain non-empty effect id strings"
        )
    unknown = [item for item in value if item not in effect_ids]
    if unknown:
        raise ExperimentError(
            f"invalid suite: {where} contains unknown effect id(s): "
            + ", ".join(unknown)
        )
    return list(value)


def _claim_type_list(value: Any, where: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ExperimentError(
            f"invalid suite: {where} must be a non-empty list of claim change types"
        )
    if any(not isinstance(item, str) or not item for item in value):
        raise ExperimentError(
            f"invalid suite: {where} must contain non-empty claim change type strings"
        )
    allowed = set(CLAIM_CHANGE_TYPES)
    unknown = [item for item in value if item not in allowed]
    if unknown:
        raise ExperimentError(
            f"invalid suite: {where} contains unknown claim change type(s): "
            + ", ".join(unknown)
        )
    return list(value)


def _validate_expect(
    raw: Any,
    where: str,
    effect_ids: set[str],
    round_ids: list[str],
) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ExperimentError(f"invalid suite: {where} must be an object")
    unknown = sorted(str(key) for key in raw if key not in _EXPECT_KEYS)
    if unknown:
        raise ExperimentError(
            f"invalid suite: {where} has unknown field(s): " + ", ".join(unknown)
        )

    normalized: dict[str, Any] = {}
    if "round_ids" in raw:
        targets = raw["round_ids"]
        if not isinstance(targets, list) or not targets:
            raise ExperimentError(
                f"invalid suite: {where}.round_ids must be a non-empty list"
            )
        if any(not isinstance(item, str) or not item for item in targets):
            raise ExperimentError(
                f"invalid suite: {where}.round_ids must contain non-empty strings"
            )
        if len(set(targets)) != len(targets):
            raise ExperimentError(
                f"invalid suite: {where}.round_ids must not contain duplicates"
            )
        unknown_rounds = [item for item in targets if item not in round_ids]
        if unknown_rounds:
            raise ExperimentError(
                f"invalid suite: {where}.round_ids contains unknown round id(s): "
                + ", ".join(unknown_rounds)
            )
        wanted = set(targets)
        normalized["round_ids"] = [
            rid for rid in round_ids if rid in wanted
        ]
    else:
        normalized["round_ids"] = list(round_ids)

    if not any(block in raw for block in _EXPECT_BLOCKS):
        raise ExperimentError(
            f"invalid suite: {where} must declare at least one of "
            "primary_effect, effects, or claim_change_types"
        )

    if "primary_effect" in raw:
        spec = raw["primary_effect"]
        block_where = f"{where}.primary_effect"
        if not isinstance(spec, Mapping):
            raise ExperimentError(
                f"invalid suite: {block_where} must be an object"
            )
        unknown = sorted(
            str(key)
            for key in spec
            if key not in ("in", "not_in", "equals_baseline")
        )
        if unknown:
            raise ExperimentError(
                f"invalid suite: {block_where} has unknown field(s): "
                + ", ".join(unknown)
            )
        if not spec:
            raise ExperimentError(
                f"invalid suite: {block_where} must declare at least one of "
                "in, not_in, or equals_baseline"
            )
        primary: dict[str, Any] = {}
        for key in ("in", "not_in"):
            if key in spec:
                primary[key] = _effect_id_list(
                    spec[key], f"{block_where}.{key}", effect_ids
                )
        if "equals_baseline" in spec:
            if not isinstance(spec["equals_baseline"], bool):
                raise ExperimentError(
                    f"invalid suite: {block_where}.equals_baseline must be a boolean"
                )
            primary["equals_baseline"] = spec["equals_baseline"]
        normalized["primary_effect"] = primary

    if "effects" in raw:
        spec = raw["effects"]
        block_where = f"{where}.effects"
        if not isinstance(spec, Mapping):
            raise ExperimentError(
                f"invalid suite: {block_where} must be an object"
            )
        unknown = sorted(
            str(key) for key in spec if key not in ("include", "not_include")
        )
        if unknown:
            raise ExperimentError(
                f"invalid suite: {block_where} has unknown field(s): "
                + ", ".join(unknown)
            )
        if not spec:
            raise ExperimentError(
                f"invalid suite: {block_where} must declare at least one of "
                "include or not_include"
            )
        effects: dict[str, Any] = {}
        for key in ("include", "not_include"):
            if key in spec:
                effects[key] = _effect_id_list(
                    spec[key], f"{block_where}.{key}", effect_ids
                )
        normalized["effects"] = effects

    if "claim_change_types" in raw:
        spec = raw["claim_change_types"]
        block_where = f"{where}.claim_change_types"
        if not isinstance(spec, Mapping):
            raise ExperimentError(
                f"invalid suite: {block_where} must be an object"
            )
        unknown = sorted(
            str(key) for key in spec if key not in ("include", "not_include")
        )
        if unknown:
            raise ExperimentError(
                f"invalid suite: {block_where} has unknown field(s): "
                + ", ".join(unknown)
            )
        if not spec:
            raise ExperimentError(
                f"invalid suite: {block_where} must declare at least one of "
                "include or not_include"
            )
        changes: dict[str, Any] = {}
        for key in ("include", "not_include"):
            if key in spec:
                changes[key] = _claim_type_list(
                    spec[key], f"{block_where}.{key}"
                )
        normalized["claim_change_types"] = changes

    return normalized


def _validate_suite(
    suite: Any, effect_ids: set[str], round_ids: list[str]
) -> list[dict[str, Any]]:
    if not isinstance(suite, Mapping):
        raise ExperimentError("invalid suite: suite must be a JSON object")
    unknown = sorted(
        str(key)
        for key in suite
        if key not in ("suite_version", "cases")
    )
    if unknown:
        raise ExperimentError(
            "invalid suite: unknown top-level field(s): " + ", ".join(unknown)
        )
    if suite.get("suite_version") != SUITE_VERSION:
        raise ExperimentError(
            f"invalid suite: suite_version must be {SUITE_VERSION!r} "
            f"(got {suite.get('suite_version')!r})"
        )
    raw_cases = suite.get("cases")
    if not isinstance(raw_cases, list):
        raise ExperimentError("invalid suite: cases must be a list")
    if not raw_cases:
        raise ExperimentError(
            "invalid suite: cases must contain at least one case"
        )

    cases: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw_case in enumerate(raw_cases):
        where = f"cases[{index}]"
        if not isinstance(raw_case, Mapping):
            raise ExperimentError(f"invalid suite: {where} must be an object")
        unknown = sorted(
            str(key) for key in raw_case if key not in _CASE_KEYS
        )
        if unknown:
            raise ExperimentError(
                f"invalid suite: {where} has unknown field(s): "
                + ", ".join(unknown)
            )
        case_id = raw_case.get("id")
        if not isinstance(case_id, str) or not CASE_ID.fullmatch(case_id):
            raise ExperimentError(
                f"invalid suite: {where}.id must be a slug-like name starting "
                "with a lowercase letter and using only lowercase letters, "
                "digits, '_' or '-'"
            )
        if case_id in seen_ids:
            raise ExperimentError(
                f"invalid suite: duplicate case id: {case_id!r}"
            )
        seen_ids.add(case_id)
        where = f"cases[{index}] ({case_id!r})"

        description = raw_case.get("description")
        if not isinstance(description, str) or not description.strip():
            raise ExperimentError(
                f"invalid suite: {where}.description must be a non-empty string"
            )

        raw_transformations = raw_case.get("transformations")
        if not isinstance(raw_transformations, list):
            raise ExperimentError(
                f"invalid suite: {where}.transformations must be a list"
            )
        transformations: list[dict[str, Any]] = []
        for t_index, raw_transform in enumerate(raw_transformations):
            try:
                transformations.append(
                    _validate_transformation(
                        raw_transform,
                        f"{where} transformation {t_index}",
                    )
                )
            except ExperimentError as error:
                raise ExperimentError("invalid suite: " + str(error)) from error

        if "expect" not in raw_case:
            raise ExperimentError(
                f"invalid suite: {where}.expect is required"
            )
        expect = _validate_expect(
            raw_case["expect"],
            f"{where}.expect",
            effect_ids,
            round_ids,
        )
        cases.append(
            {
                "id": case_id,
                "description": description,
                "transformations": transformations,
                "expect": expect,
            }
        )
    return cases


# ---------------------------------------------------------------------------
# Audit labels and expectation evaluation
# ---------------------------------------------------------------------------


def _copy_base(base: Any) -> dict[str, Any]:
    if not isinstance(base, Mapping):
        raise ExperimentError("base must be a JSON object")
    data = deepcopy(dict(base))
    errors = validate_dataset(data)
    if errors:
        raise ExperimentError("invalid base: " + "; ".join(errors))
    if data["rounds"]:
        raise ExperimentError(
            "base must be an unlabeled draft; remove the audited rounds before "
            "running experiments"
        )
    if not data["envelope"]["round_ids"]:
        raise ExperimentError(
            "base envelope must declare round_ids before running experiments"
        )
    return data


def _validate_baseline_audit(
    baseline_audit: Any,
    base: Mapping[str, Any],
    canonical_base_protocol: Mapping[str, Any],
) -> dict[str, Any]:
    if not isinstance(baseline_audit, Mapping):
        raise ExperimentError("baseline_audit must be a JSON object")
    audit = deepcopy(dict(baseline_audit))
    errors = validate_dataset(audit)
    if errors:
        raise ExperimentError(
            "invalid baseline_audit: " + "; ".join(errors)
        )
    problems: list[str] = []
    if audit["project"]["id"] != base["project"]["id"]:
        problems.append("project id does not match the base")
    for key in ("id", "version"):
        if audit["envelope"][key] != base["envelope"][key]:
            problems.append(f"envelope {key} does not match the base")
    if audit["envelope"]["extends_future"] != base["envelope"]["extends_future"]:
        problems.append("envelope extends_future does not match the base")
    if set(audit["envelope"]["round_ids"]) != set(base["envelope"]["round_ids"]):
        problems.append("round ids do not match the base envelope")
    if canonical_protocol(resolve_protocol(audit)) != canonical_base_protocol:
        problems.append("protocol does not match the base")
    if problems:
        raise ExperimentError(
            "baseline_audit does not match the base: " + "; ".join(problems)
        )
    return audit


def _labels_from_audit(
    audit: Mapping[str, Any], round_ids: list[str]
) -> dict[str, dict[str, Any]]:
    by_id = {item["id"]: item for item in audit["rounds"]}
    labels: dict[str, dict[str, Any]] = {}
    for round_id in round_ids:
        item = by_id.get(round_id)
        if item is None:
            raise ExperimentError(
                f"audit does not contain a label for round {round_id!r}"
            )
        change_types: list[str] = []
        for change in item.get("claim_changes", []):
            change_type = change.get("change")
            if change_type not in change_types:
                change_types.append(change_type)
        labels[round_id] = {
            "primary_effect": item["primary_effect"],
            "effects": list(item["effects"]),
            "thread_ids": list(item["thread_ids"]),
            "claim_change_types": change_types,
        }
    return labels


def _evaluate_expectations(
    expect: Mapping[str, Any],
    labels: Mapping[str, Mapping[str, Any]],
    baseline_labels: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    targeted = list(expect["round_ids"])
    checks: list[dict[str, Any]] = []

    for round_id in targeted:
        actual = labels.get(round_id)
        if actual is None:
            raise ExperimentError(
                f"case audit has no label for targeted round {round_id!r}"
            )
        primary = actual["primary_effect"]
        primary_spec = expect.get("primary_effect", {})
        if "in" in primary_spec:
            allowed = primary_spec["in"]
            passed = primary in allowed
            detail = (
                f"round {round_id}: primary_effect {primary!r} "
                f"{'in' if passed else 'not in'} {allowed!r}"
            )
            checks.append(
                {
                    "check": f"round[{round_id}].primary_effect.in",
                    "passed": passed,
                    "detail": detail,
                }
            )
        if "not_in" in primary_spec:
            disallowed = primary_spec["not_in"]
            is_disallowed = primary in disallowed
            passed = not is_disallowed
            detail = (
                f"round {round_id}: primary_effect {primary!r} is "
                f"{'in' if is_disallowed else 'not in'} disallowed {disallowed!r}"
            )
            checks.append(
                {
                    "check": f"round[{round_id}].primary_effect.not_in",
                    "passed": passed,
                    "detail": detail,
                }
            )
        if "equals_baseline" in primary_spec:
            expected = primary_spec["equals_baseline"]
            baseline = baseline_labels.get(round_id)
            if baseline is None:
                raise ExperimentError(
                    f"baseline labels are missing round {round_id!r}"
                )
            baseline_primary = baseline["primary_effect"]
            same = primary == baseline_primary
            passed = same == expected
            if expected:
                detail = (
                    f"round {round_id}: primary_effect {primary!r} "
                    f"{'equals' if same else 'differs from'} baseline "
                    f"{baseline_primary!r}"
                )
            else:
                detail = (
                    f"round {round_id}: primary_effect {primary!r} "
                    f"{'differs from' if not same else 'equals'} baseline "
                    f"{baseline_primary!r} (expected a difference)"
                )
            checks.append(
                {
                    "check": (
                        f"round[{round_id}].primary_effect.equals_baseline"
                    ),
                    "passed": passed,
                    "detail": detail,
                }
            )

        effects_spec = expect.get("effects", {})
        actual_effects = actual["effects"]
        if "include" in effects_spec:
            required = effects_spec["include"]
            missing = [item for item in required if item not in actual_effects]
            passed = not missing
            if passed:
                detail = (
                    f"round {round_id}: effects {actual_effects!r} "
                    f"include {required!r}"
                )
            else:
                detail = (
                    f"round {round_id}: effects {actual_effects!r} "
                    f"do not include {missing!r}"
                )
            checks.append(
                {
                    "check": f"round[{round_id}].effects.include",
                    "passed": passed,
                    "detail": detail,
                }
            )
        if "not_include" in effects_spec:
            disallowed_effects = effects_spec["not_include"]
            present = [
                item for item in disallowed_effects if item in actual_effects
            ]
            passed = not present
            if passed:
                detail = (
                    f"round {round_id}: effects {actual_effects!r} do not include "
                    f"disallowed {disallowed_effects!r}"
                )
            else:
                detail = (
                    f"round {round_id}: effects {actual_effects!r} include "
                    f"disallowed {present!r}"
                )
            checks.append(
                {
                    "check": f"round[{round_id}].effects.not_include",
                    "passed": passed,
                    "detail": detail,
                }
            )

    claim_spec = expect.get("claim_change_types", {})
    if claim_spec:
        observed: list[str] = []
        for round_id in targeted:
            for change_type in labels[round_id]["claim_change_types"]:
                if change_type not in observed:
                    observed.append(change_type)
        scope = ", ".join(targeted)
        if "include" in claim_spec:
            required = claim_spec["include"]
            missing = [item for item in required if item not in observed]
            passed = not missing
            if passed:
                detail = (
                    f"claim change types across rounds [{scope}]: {observed!r} "
                    f"include {required!r}"
                )
            else:
                detail = (
                    f"claim change types across rounds [{scope}]: {observed!r} "
                    f"do not include {missing!r}"
                )
            checks.append(
                {
                    "check": "claim_change_types.include",
                    "passed": passed,
                    "detail": detail,
                }
            )
        if "not_include" in claim_spec:
            disallowed_types = claim_spec["not_include"]
            present = [
                item for item in disallowed_types if item in observed
            ]
            passed = not present
            if passed:
                detail = (
                    f"claim change types across rounds [{scope}]: {observed!r} "
                    f"do not include disallowed {disallowed_types!r}"
                )
            else:
                detail = (
                    f"claim change types across rounds [{scope}]: {observed!r} "
                    f"include disallowed {present!r}"
                )
            checks.append(
                {
                    "check": "claim_change_types.not_include",
                    "passed": passed,
                    "detail": detail,
                }
            )
    return checks


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def _validate_runner(runner: Any) -> list[str]:
    if isinstance(runner, (str, bytes)) or not isinstance(runner, Sequence):
        raise ExperimentError(
            "runner must be a non-empty list of command arguments"
        )
    command = list(runner)
    if not command:
        raise ExperimentError(
            "runner must be a non-empty list of command arguments"
        )
    for index, part in enumerate(command):
        if not isinstance(part, str) or not part:
            raise ExperimentError(
                f"runner[{index}] must be a non-empty string"
            )
    return command


def _validate_timeout(timeout: Any) -> None:
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ExperimentError(
            "timeout must be a positive number of seconds"
        )


def _validated_out_dir(out_dir: str | Path, project_root: Path) -> Path:
    if isinstance(out_dir, str) and not out_dir.strip():
        raise ExperimentError("out_dir must not be empty")
    try:
        out = Path(out_dir).resolve()
    except (TypeError, OSError) as error:
        raise ExperimentError(f"invalid out_dir: {out_dir!r}") from error
    if out == project_root or out.is_relative_to(project_root):
        raise ExperimentError(
            "out_dir must be outside the project root so the original project "
            "is never modified"
        )
    if project_root.is_relative_to(out):
        raise ExperimentError("project_root must not be inside out_dir")
    try:
        if out.exists():
            if not out.is_dir():
                raise ExperimentError(
                    f"out_dir exists and is not a directory: {out}"
                )
            if any(out.iterdir()):
                raise ExperimentError(f"refusing to use non-empty out_dir: {out}")
    except OSError as error:
        raise ExperimentError(
            f"could not inspect out_dir {out}: {error}"
        ) from error
    return out


def _ignore_copy(_directory: str, names: list[str]) -> list[str]:
    ignored: list[str] = []
    for name in names:
        if name in {".git", "__pycache__"} or name.endswith(".pyc"):
            ignored.append(name)
    return ignored


def _copy_project(source: Path, destination: Path) -> None:
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            source,
            destination,
            symlinks=True,
            ignore=_ignore_copy,
        )
    except (OSError, shutil.Error) as error:
        raise ExperimentError(
            f"could not copy project into {destination}: {error}"
        ) from error


def _pack_snapshot(
    project_copy: Path, snapshot: Path, case_id: str
) -> None:
    try:
        pack_project(project_copy, snapshot, case_id=case_id)
    except (PackError, OSError) as error:
        raise ExperimentError(
            f"could not pack snapshot for {case_id!r}: {error}"
        ) from error


def _write_json(path: Path, data: Mapping[str, Any]) -> None:
    try:
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as error:
        raise ExperimentError(f"could not write {path}: {error}") from error


def _relative(out_root: Path, path: Path) -> str:
    return path.relative_to(out_root).as_posix()


def run_experiments(
    base: Mapping[str, Any],
    project_root: str | Path,
    suite: Mapping[str, Any],
    runner: Sequence[str],
    out_dir: str | Path,
    timeout: int = 1800,
    baseline_audit: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Run baseline and perturbed cases and evaluate declared invariants.

    Invalid suites, bases, projects, paths, or a supplied baseline audit raise
    :class:`ExperimentError` before ``out_dir`` is created.  Errors from the
    external auditor itself (or a case whose derived base still fails validation)
    propagate as :class:`~roundweft.handoff.HandoffError` or
    :class:`ExperimentError`; cases that merely fail an expectation are reported
    with ``status`` ``"failed"`` and do not stop later cases.
    """
    base_copy = _copy_base(base)
    root = _validated_project_root(project_root)
    command = _validate_runner(runner)
    _validate_timeout(timeout)
    out = _validated_out_dir(out_dir, root)

    protocol = resolve_protocol(base_copy)
    canonical_base_protocol = canonical_protocol(protocol)
    effect_ids = {effect["id"] for effect in protocol["effects"]}
    round_ids = list(base_copy["envelope"]["round_ids"])
    cases = _validate_suite(suite, effect_ids, round_ids)

    supplied_baseline: dict[str, Any] | None = None
    if baseline_audit is not None:
        supplied_baseline = _validate_baseline_audit(
            baseline_audit, base_copy, canonical_base_protocol
        )

    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ExperimentError(
            f"could not create out_dir {out}: {error}"
        ) from error

    baseline_dir = out / "baseline"
    baseline_audit_path = baseline_dir / "audit.json"
    try:
        baseline_dir.mkdir(parents=True, exist_ok=False)
    except OSError as error:
        raise ExperimentError(
            f"could not create baseline directory {baseline_dir}: {error}"
        ) from error

    baseline_task: Path | None = None
    baseline_snapshot: Path | None = None
    baseline_project: Path | None = None
    if supplied_baseline is not None:
        baseline_source = "supplied"
        baseline_audit_data = supplied_baseline
        _write_json(baseline_audit_path, baseline_audit_data)
    else:
        baseline_source = "runner"
        baseline_project = baseline_dir / "project"
        baseline_snapshot = baseline_dir / "snapshot"
        baseline_task = baseline_dir / "task"
        _copy_project(root, baseline_project)
        _pack_snapshot(baseline_project, baseline_snapshot, "baseline")
        try:
            baseline_audit_data = run_audit(
                deepcopy(base_copy),
                baseline_snapshot,
                baseline_audit_path,
                command,
                timeout=timeout,
                workdir=baseline_task,
            )
        except HandoffError as error:
            raise HandoffError(f"baseline audit failed: {error}") from error

    baseline_labels = _labels_from_audit(baseline_audit_data, round_ids)
    baseline_report: dict[str, Any] = {
        "source": baseline_source,
        "audit_path": _relative(out, baseline_audit_path),
        "task_dir": (
            _relative(out, baseline_task)
            if baseline_task is not None
            else None
        ),
        "snapshot_path": (
            _relative(out, baseline_snapshot)
            if baseline_snapshot is not None
            else None
        ),
        "project_path": (
            _relative(out, baseline_project)
            if baseline_project is not None
            else None
        ),
        "labels": baseline_labels,
    }

    cases_report: list[dict[str, Any]] = []
    for case in cases:
        case_id = case["id"]
        case_dir = out / "cases" / case_id
        case_project = case_dir / "project"
        try:
            case_dir.mkdir(parents=True, exist_ok=False)
        except OSError as error:
            raise ExperimentError(
                f"could not create case directory {case_dir}: {error}"
            ) from error
        _copy_project(root, case_project)

        case_base = deepcopy(base_copy)
        try:
            applied = apply_transformations(
                case_project, case["transformations"], base=case_base
            )
        except ExperimentError as error:
            raise ExperimentError(f"case {case_id!r}: {error}") from error
        errors = validate_dataset(case_base)
        if errors:
            raise ExperimentError(
                f"case {case_id!r} produced an invalid base draft after "
                "transformations: " + "; ".join(errors)
            )

        case_snapshot = case_dir / "snapshot"
        _pack_snapshot(case_project, case_snapshot, case_id)
        case_task = case_dir / "task"
        case_audit_path = case_dir / "audit.json"
        try:
            case_audit = run_audit(
                deepcopy(case_base),
                case_snapshot,
                case_audit_path,
                command,
                timeout=timeout,
                workdir=case_task,
            )
        except HandoffError as error:
            raise HandoffError(
                f"case {case_id!r} audit failed: {error}"
            ) from error

        labels = _labels_from_audit(case_audit, round_ids)
        checks = _evaluate_expectations(
            case["expect"], labels, baseline_labels
        )
        status = (
            "passed"
            if all(check["passed"] for check in checks)
            else "failed"
        )
        cases_report.append(
            {
                "id": case_id,
                "description": case["description"],
                "status": status,
                "transformations": applied,
                "audit_path": _relative(out, case_audit_path),
                "task_dir": _relative(out, case_task),
                "snapshot_path": _relative(out, case_snapshot),
                "project_path": _relative(out, case_project),
                "checks": checks,
                "labels": labels,
            }
        )

    passed = sum(
        1 for case_report in cases_report if case_report["status"] == "passed"
    )
    report: dict[str, Any] = {
        "report_version": EXPERIMENT_REPORT_VERSION,
        "project_id": base_copy["project"]["id"],
        "envelope": {
            "id": base_copy["envelope"]["id"],
            "version": base_copy["envelope"]["version"],
        },
        "baseline": baseline_report,
        "cases": cases_report,
        "summary": {
            "cases": len(cases_report),
            "passed": passed,
            "failed": len(cases_report) - passed,
        },
    }
    _write_json(out / "experiments.json", report)
    return report
