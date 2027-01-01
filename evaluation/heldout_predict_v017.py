#!/usr/bin/env python3
"""Held-out v0.0.17 prediction adapter (Roundweft core only).

This script reads only the public held-out *input* material:

* ``evaluation/heldout_v017/corpus/manifest.json`` (complete per-round snapshots),
* the event contract documented in ``evaluation/heldout_v017/README.md`` and
  ``taxonomy.json``, and
* Roundweft's own ``round_history`` / ``python_static`` modules.

It never reads ``expected/expected_events.json``, ``comparison_subset.json``,
``tools/build_corpus.py``, scorer reports or ``.scratch`` material, and it does
not score predictions.

The adapter deliberately maps **only what v0.0.17 core actually exposes**:

* structured result lifecycles from ``round_history.rounds[*].result_lifecycle``
  (CSV/TSV tables, nested JSON results, historical restorations);
* data-table row/column deletions, deleted files and byte-level file
  restorations;
* Python AST model events and directly edited Python / protocol / config
  levers as exposed by ``specification_changes`` and ``parameter_changes``;
* structured claims/questions changes;
* cross-file relation candidates from core ``related_result_groups``.

The v0.0.16 extended collectors are **not** called: no adapter-side YAML, XML,
LaTeX, R or supersession parser exists here.  R/YAML/XML/LaTeX files are outside
the v0.0.17 promised format range, so a round whose changed files include those
formats receives an explicit ``indeterminate`` entry.  When a round has no file
changes or only documentation/log changes, an explicit ``no_change`` entry is
emitted.  Neither auxiliary entry is scored as a determinate event.

Only the generic manifest loader, ``Event`` type, validation helpers and
``round_history`` invocation are reused from ``heldout_predict_v016.py``.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

EVALUATION_DIR = Path(__file__).resolve().parent
DEFAULT_MANIFEST = EVALUATION_DIR / "heldout_v017" / "corpus" / "manifest.json"
DEFAULT_TAXONOMY = EVALUATION_DIR / "heldout_v017" / "taxonomy.json"
DEFAULT_WORK_ROOT = REPO_ROOT / "build" / "heldout-v017" / "work"
DEFAULT_RUNS_DIR = REPO_ROOT / "build" / "heldout-v017" / "runs"
DEFAULT_DIAGNOSTICS = REPO_ROOT / "build" / "heldout-v017" / "diagnostics.json"


def _load_v016_helpers() -> Any:
    """Load only generic helpers and Event validation from the v0.0.16 adapter."""

    path = EVALUATION_DIR / "heldout_predict_v016.py"
    spec = importlib.util.spec_from_file_location("roundweft_heldout_predict_v016", path)
    if spec is None or spec.loader is None:  # pragma: no cover - import failure
        raise RuntimeError(f"cannot load helper module: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


H = _load_v016_helpers()
Event = H.Event
PredictorError = H.PredictorError

SUPPORTED_RESULT_EXTENSIONS = frozenset({"json", "csv", "tsv"})
DATA_TABLE_EXTENSIONS = frozenset({"csv", "tsv"})
PYTHON_EXTENSIONS = frozenset({"py", "pyw", "ipynb", "qmd"})
UNFAMILIAR_RESULT_EXTENSIONS = frozenset({"yaml", "yml", "xml"})
AUX_TYPE_ORDER = {"no_change": 90, "indeterminate": 91}


def _normalize_path(value: Any) -> str:
    return H._normalize_path(value)


def _extension(path: str) -> str:
    return H._extension(path)


def _finite(value: Any) -> float | None:
    return H._finite_number(value)


def _numbers_close(left: float, right: float) -> bool:
    return H._numbers_close(left, right)


def _is_supported_result(path: str) -> bool:
    return (
        H._is_results_path(path)
        and _extension(path) in SUPPORTED_RESULT_EXTENSIONS
    )


def _is_data_table(path: str) -> bool:
    return (
        H._path_is_under(path, "data")
        and _extension(path) in DATA_TABLE_EXTENSIONS
    )


def _is_python_code(path: str) -> bool:
    return _extension(path) in PYTHON_EXTENSIONS


def _is_config_document(path: str) -> bool:
    return H._path_is_under(path, "config") and _extension(path) in {
        "yaml",
        "yml",
        "toml",
        "json",
        "ini",
        "cfg",
        "conf",
    }


def _is_nonresearch_path(path: str) -> bool:
    """Documentation/log paths that carry no research event in the contract."""

    low = path.casefold()
    name = low.rsplit("/", 1)[-1]
    if H._path_is_under(low, "logs") or H._path_is_under(low, "docs"):
        return True
    return name.startswith(
        (
            "readme",
            "license",
            "licence",
            "changelog",
            "changes",
            "contributing",
            "citation",
            "authors",
            "contributors",
            "notice",
        )
    )


def _changed_files(
    previous: Mapping[str, str], current: Mapping[str, str]
) -> list[str]:
    return sorted(
        path
        for path in set(previous) | set(current)
        if previous.get(path) != current.get(path)
    )


def _unfamiliar_changed_files(paths: Iterable[str]) -> list[str]:
    """Files whose format v0.0.17 explicitly does not promise to parse."""

    unfamiliar: list[str] = []
    for path in paths:
        ext = _extension(path)
        if ext == "r":
            unfamiliar.append(path)
        elif H._is_results_path(path) and ext in UNFAMILIAR_RESULT_EXTENSIONS:
            unfamiliar.append(path)
        elif H._path_is_under(path, "report") and ext in {"tex", "latex"}:
            unfamiliar.append(path)
    return sorted(dict.fromkeys(unfamiliar))


def _event_type_counts(events: Sequence[Event]) -> dict[str, int]:
    counts = Counter(event.type for event in events)
    ordered = {
        name: counts[name] for name in H.TYPE_ORDER if counts.get(name, 0)
    }
    for name in sorted(counts):
        if name not in ordered:
            ordered[name] = counts[name]
    return ordered


# ---------------------------------------------------------------------------
# Restored files
# ---------------------------------------------------------------------------


def _collect_restored_events(
    project_id: str,
    history: Mapping[str, Any],
    rounds: Mapping[int, Mapping[str, Any]],
) -> tuple[list[Event], dict[int, set[str]], list[dict[str, Any]], Counter[str]]:
    events: list[Event] = []
    by_round: dict[int, set[str]] = defaultdict(set)
    diag: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    seen: set[tuple[int, str, str]] = set()

    def add(item: Mapping[str, Any], default_round: int | None = None) -> None:
        raw_round = item.get("round_id")
        if raw_round is None and default_round is not None:
            raw_round = default_round
        try:
            round_no = int(str(raw_round).strip())
        except (TypeError, ValueError):
            skipped["restored_invalid_round"] += 1
            return
        if round_no < 2:
            skipped["restored_baseline_round"] += 1
            return
        path = _normalize_path(item.get("path") or "")
        if not path:
            skipped["restored_missing_path"] += 1
            return
        kind = str(item.get("kind") or item.get("category") or "").strip()
        actual = H._restoration_kind(path)
        if kind not in {"code", "protocol"} or not actual:
            kind = actual
        if kind not in {"code", "protocol"} or (actual and kind != actual):
            skipped["restored_out_of_scope"] += 1
            return
        key = (round_no, path, kind)
        if key in seen:
            return
        seen.add(key)
        by_round[round_no].add(path)
        event_type = "protocol_restored" if kind == "protocol" else "rollback_candidate"
        matching = item.get("matching_round_ids")
        if not isinstance(matching, list):
            matching = [item.get("target_round_id")] if item.get("target_round_id") else []
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type=event_type,
                target={"path": path},
                source="core.round_history.restored_files",
                evidence={
                    "kind": kind,
                    "sha256": item.get("sha256"),
                    "previous_sha256": item.get("previous_sha256"),
                    "target_round_id": item.get("target_round_id"),
                    "matching_round_ids": matching,
                    "locator": item.get("locator") or "whole file",
                },
            )
        )
        diag.append(
            {"round": round_no, "path": path, "kind": kind, "event": event_type}
        )

    top = history.get("restored_files")
    if isinstance(top, list):
        for item in top:
            if isinstance(item, Mapping):
                add(item)
    for round_no, round_item in sorted(rounds.items()):
        for item in round_item.get("restored_files") or []:
            if isinstance(item, Mapping):
                add(item, default_round=round_no)
    return events, dict(by_round), diag, skipped


# ---------------------------------------------------------------------------
# Claims and persistent questions
# ---------------------------------------------------------------------------


def _collect_claim_question_events(
    project_id: str,
    rounds: Mapping[int, Mapping[str, Any]],
) -> tuple[list[Event], dict[str, Any]]:
    events: list[Event] = []
    diag: dict[str, Any] = {
        "claims_changes": 0,
        "questions_persistent": 0,
        "skipped": Counter(),
    }
    for round_no, round_item in sorted(rounds.items()):
        if round_no < 2:
            continue
        for item in round_item.get("claims_changes") or []:
            if not isinstance(item, Mapping):
                diag["skipped"]["claim_non_mapping"] += 1
                continue
            claim_id = str(
                item.get("claim_id") or item.get("id") or item.get("claim") or ""
            ).strip()
            path = _normalize_path(item.get("path") or "report/claims.json")
            if not claim_id or not path:
                diag["skipped"]["claim_missing_identity"] += 1
                continue
            events.append(
                Event(
                    project=project_id,
                    round=round_no,
                    type="conclusion_changed",
                    target={"path": path, "claim": claim_id},
                    source="core.round_history.claims_changes",
                    evidence={
                        "change": item.get("change"),
                        "before_status": item.get("before_status"),
                        "after_status": item.get("after_status"),
                        "before_statement": item.get("before_statement"),
                        "after_statement": item.get("after_statement"),
                        "locator": item.get("locator"),
                        "previous_locator": item.get("previous_locator"),
                    },
                )
            )
            diag["claims_changes"] += 1
        for item in round_item.get("structured_questions") or []:
            if not isinstance(item, Mapping):
                diag["skipped"]["question_non_mapping"] += 1
                continue
            question_id = str(
                item.get("question_id") or item.get("id") or item.get("question") or ""
            ).strip()
            added_notes = item.get("added_notes")
            if not isinstance(added_notes, list):
                added_notes = item.get("added_unresolved_notes")
            if not isinstance(added_notes, list):
                added_notes = []
            before = str(
                item.get("status_before") or item.get("before_status") or "open"
            ).strip().casefold()
            after = str(
                item.get("status_after") or item.get("after_status") or "open"
            ).strip().casefold()
            if not question_id or not added_notes or before != "open" or after != "open":
                diag["skipped"]["question_not_persistent"] += 1
                continue
            events.append(
                Event(
                    project=project_id,
                    round=round_no,
                    type="question_persistent",
                    target={"question": question_id},
                    source="core.round_history.structured_questions",
                    evidence={
                        "added_notes": [str(note) for note in added_notes[:3]],
                        "note_count_before": item.get("note_count_before"),
                        "note_count_after": item.get("note_count_after"),
                        "locator": item.get("locator"),
                        "previous_locator": item.get("previous_locator"),
                    },
                )
            )
            diag["questions_persistent"] += 1
    diag["skipped"] = dict(sorted(diag["skipped"].items()))
    return events, diag


# ---------------------------------------------------------------------------
# Result lifecycle mapping
# ---------------------------------------------------------------------------


def _map_lifecycle_events(
    project_id: str,
    round_no: int,
    round_item: Mapping[str, Any],
    previous_files: Mapping[str, str],
    current_files: Mapping[str, str],
) -> tuple[list[Event], Counter[str]]:
    events: list[Event] = []
    skipped: Counter[str] = Counter()
    lifecycle = round_item.get("result_lifecycle")
    raw_events = (
        [
            item
            for item in (lifecycle.get("events") or [])
            if isinstance(item, Mapping)
        ]
        if isinstance(lifecycle, Mapping)
        else []
    )

    # A historical result return takes precedence over a plain numeric
    # modification.  Core emits both the historical candidate and the
    # underlying numeric change for the same path/field; only the historical
    # event is labelled by the README contract.
    historical_keys: set[tuple[str, str]] = set()
    for item in raw_events:
        event_type = str(item.get("type") or "").strip().casefold()
        source = str(item.get("source") or "").strip().casefold()
        if event_type != "historical_result_restored" and source != "historical_value":
            continue
        path = _normalize_path(item.get("path") or "")
        field = str(item.get("field") or "").strip()
        before = _finite(item.get("before"))
        after = _finite(item.get("after"))
        if (
            path
            and field
            and _is_supported_result(path)
            and path in previous_files
            and path in current_files
            and before is not None
            and after is not None
            and not _numbers_close(before, after)
        ):
            historical_keys.add((path, field))
        elif path and field:
            skipped["historical_without_numeric_before_after"] += 1

    for item in raw_events:
        event_type = str(item.get("type") or "").strip().casefold()
        source = str(item.get("source") or "").strip().casefold()
        path = _normalize_path(item.get("path") or "")
        field = str(item.get("field") or "").strip()
        if not path:
            skipped["lifecycle_missing_path"] += 1
            continue

        if source == "markdown_table":
            # Markdown narrative tables never receive numeric lifecycle events;
            # they participate only through cross-file relation targets.
            skipped["markdown_table_non_lifecycle"] += 1
            continue

        if event_type in {"file_deleted", "file_added", "table_added", "table_deleted"}:
            skipped[f"structural_{event_type}"] += 1
            continue

        if event_type in {"row_deleted", "column_deleted"}:
            if not _is_data_table(path):
                skipped[f"{event_type}_outside_data"] += 1
                continue
            if path not in previous_files or path not in current_files:
                skipped[f"{event_type}_file_not_present_both"] += 1
                continue
            if event_type == "row_deleted":
                row_key = H._core_row_key(item, previous_files.get(path))
                if not row_key:
                    skipped["row_deleted_missing_row_key"] += 1
                    continue
                target = {"path": path, "row_key": row_key}
                evidence = {
                    "core_row_key": item.get("row_key"),
                    "key_columns": item.get("key_columns"),
                    "locator": item.get("locator"),
                }
            else:
                column = str(item.get("column") or field or "").strip()
                if not column:
                    skipped["column_deleted_missing_column"] += 1
                    continue
                target = {"path": path, "column": column}
                evidence = {
                    "core_source": source,
                    "locator": item.get("locator"),
                }
            events.append(
                Event(
                    project=project_id,
                    round=round_no,
                    type=event_type,
                    target=target,
                    source="core.round_history.result_lifecycle",
                    evidence=evidence,
                )
            )
            continue

        if event_type == "historical_result_restored" or source == "historical_value":
            before = _finite(item.get("before"))
            after = _finite(item.get("after"))
            if (
                not field
                or (path, field) not in historical_keys
                or before is None
                or after is None
                or _numbers_close(before, after)
            ):
                skipped["historical_not_emit"] += 1
                continue
            events.append(
                Event(
                    project=project_id,
                    round=round_no,
                    type="historical_result_restored",
                    target={"path": path, "field": field},
                    source="core.round_history.historical_value",
                    evidence={
                        "before": before,
                        "after": after,
                        "before_state": item.get("before_state"),
                        "after_state": item.get("after_state"),
                        "target_round_id": item.get("target_round_id"),
                        "locator": item.get("locator"),
                        "before_locator": item.get("before_locator"),
                    },
                )
            )
            continue

        numeric_map = {
            "numeric_added": "numeric_added",
            "numeric_modified": "numeric_modified",
            "numeric_removed": "numeric_became_empty",
            "numeric_from_empty": "numeric_from_empty",
        }
        if event_type in numeric_map:
            if source not in {"json_result", "matched_cell", "from_non_numeric"}:
                skipped[f"numeric_source_{source or 'unknown'}"] += 1
                continue
            if source == "json_result":
                if not (
                    H._is_results_path(path) and _extension(path) == "json"
                ):
                    skipped["json_numeric_outside_results_json"] += 1
                    continue
            elif not (
                H._is_results_path(path)
                and _extension(path) in DATA_TABLE_EXTENSIONS
            ):
                skipped["table_numeric_outside_results_table"] += 1
                continue
            if not field:
                skipped["numeric_missing_field"] += 1
                continue
            if path not in previous_files or path not in current_files:
                skipped["numeric_file_not_present_both"] += 1
                continue
            if event_type == "numeric_modified" and (path, field) in historical_keys:
                skipped["historical_duplicate_suppressed"] += 1
                continue
            events.append(
                Event(
                    project=project_id,
                    round=round_no,
                    type=numeric_map[event_type],
                    target={"path": path, "field": field},
                    source="core.round_history.result_lifecycle",
                    evidence={
                        "core_type": event_type,
                        "core_source": source,
                        "before": item.get("before"),
                        "after": item.get("after"),
                        "before_text": item.get("before_text"),
                        "after_text": item.get("after_text"),
                        "before_state": item.get("before_state"),
                        "after_state": item.get("after_state"),
                        "locator": item.get("locator"),
                        "before_locator": item.get("before_locator"),
                        "matching": item.get("matching"),
                    },
                )
            )
            continue

        skipped[f"unmapped_{event_type or 'unknown'}"] += 1
    return events, skipped


# ---------------------------------------------------------------------------
# Method levers, model events and removed files
# ---------------------------------------------------------------------------


def _map_parameter_events(
    project_id: str,
    round_no: int,
    round_item: Mapping[str, Any],
    restored_paths: set[str],
) -> tuple[list[Event], Counter[str]]:
    events: list[Event] = []
    skipped: Counter[str] = Counter()
    for item in round_item.get("parameter_changes") or []:
        if not isinstance(item, Mapping):
            skipped["parameter_non_mapping"] += 1
            continue
        path = _normalize_path(
            item.get("path")
            or item.get("after_path")
            or item.get("before_path")
            or ""
        )
        field = str(
            item.get("parameter") or item.get("key") or item.get("field") or ""
        ).strip()
        if not path or not field:
            skipped["parameter_missing_identity"] += 1
            continue
        if path in restored_paths:
            skipped["parameter_restored_file_suppressed"] += 1
            continue
        if not (H._is_protocol_path(path) or _is_config_document(path)):
            skipped["parameter_outside_protocol_config"] += 1
            continue
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type="method_changed",
                target={"path": path, "field": field},
                source="core.round_history.parameter_changes",
                evidence={
                    "before": item.get("before"),
                    "after": item.get("after"),
                    "before_text": item.get("before_text"),
                    "after_text": item.get("after_text"),
                    "source": item.get("source"),
                    "locator": item.get("locator"),
                    "before_locator": item.get("before_locator"),
                },
            )
        )
    return events, skipped


def _map_specification_events(
    project_id: str,
    round_no: int,
    round_item: Mapping[str, Any],
    restored_paths: set[str],
    model_paths: set[str],
) -> tuple[list[Event], Counter[str]]:
    skipped: Counter[str] = Counter()
    filtered: list[Mapping[str, Any]] = []
    for change in round_item.get("specification_changes") or []:
        if not isinstance(change, Mapping):
            skipped["spec_non_mapping"] += 1
            continue
        path = _normalize_path(
            change.get("path")
            or change.get("after_path")
            or change.get("before_path")
            or ""
        )
        if not path or not _is_python_code(path):
            skipped["spec_outside_supported_python"] += 1
            continue
        if path in restored_paths:
            skipped["spec_restored_file_suppressed"] += 1
            continue
        if path in model_paths:
            # README rule 5: a model event is not duplicated as method_changed
            # on the same file.
            skipped["spec_on_model_file_suppressed"] += 1
            continue
        filtered.append(change)
    events, helper_skipped = H._core_specification_method_events(
        project_id, round_no, filtered, restored_paths
    )
    for key, count in helper_skipped.items():
        skipped[f"spec_{key}"] += count
    return events, skipped


def _collect_removed_file_events(
    project_id: str,
    round_no: int,
    round_item: Mapping[str, Any],
    previous_files: Mapping[str, str],
    current_files: Mapping[str, str],
) -> list[Event]:
    paths: set[str] = set()
    for raw in round_item.get("files_removed") or []:
        path = _normalize_path(raw)
        if path:
            paths.add(path)
    lifecycle = round_item.get("result_lifecycle")
    if isinstance(lifecycle, Mapping):
        for item in lifecycle.get("events") or []:
            if (
                isinstance(item, Mapping)
                and str(item.get("type") or "").strip().casefold() == "file_deleted"
            ):
                path = _normalize_path(item.get("path") or "")
                if path:
                    paths.add(path)
    return [
        Event(
            project=project_id,
            round=round_no,
            type="file_deleted",
            target={"path": path},
            source="core.round_history.files_removed",
        )
        for path in sorted(paths)
        if path in previous_files and path not in current_files
    ]


# ---------------------------------------------------------------------------
# Cross-file relation candidates
# ---------------------------------------------------------------------------


def _map_related_events(
    project_id: str,
    round_no: int,
    round_item: Mapping[str, Any],
    previous_files: Mapping[str, str],
    current_files: Mapping[str, str],
) -> tuple[list[Event], Counter[str]]:
    events: list[Event] = []
    skipped: Counter[str] = Counter()
    for group in round_item.get("related_result_groups") or []:
        if not isinstance(group, Mapping):
            skipped["related_non_mapping"] += 1
            continue
        try:
            group_round = int(str(group.get("round_id") or round_no).strip())
        except (TypeError, ValueError):
            skipped["related_invalid_round"] += 1
            continue
        if group_round != round_no:
            continue
        metric = str(group.get("metric") or group.get("field") or "").strip()
        raw_paths = group.get("paths")
        if not isinstance(raw_paths, list) or not raw_paths:
            raw_paths = [
                source.get("path")
                for source in group.get("sources") or []
                if isinstance(source, Mapping)
            ]
        paths = sorted(
            {_normalize_path(path) for path in raw_paths if _normalize_path(path)}
        )
        before = _finite(group.get("before"))
        after = _finite(group.get("after"))
        if (
            not metric
            or len(paths) < 2
            or before is None
            or after is None
            or _numbers_close(before, after)
        ):
            skipped["related_invalid_numeric_group"] += 1
            continue
        if any(path not in previous_files or path not in current_files for path in paths):
            skipped["related_file_not_present_both"] += 1
            continue
        if not any(_is_supported_result(path) for path in paths):
            skipped["related_no_structured_result"] += 1
            continue
        if not all(
            _is_supported_result(path) or H._is_report_markdown(path)
            for path in paths
        ):
            skipped["related_out_of_scope_path"] += 1
            continue
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type="cross_file_related",
                target={"metric": metric, "paths": paths},
                source="core.round_history.related_result_groups",
                evidence={
                    "before": before,
                    "after": after,
                    "source_count": group.get("source_count"),
                    "candidate": True,
                    "direction": group.get("direction"),
                    "long_format": bool(group.get("long_format")),
                },
            )
        )
    return events, skipped


# ---------------------------------------------------------------------------
# Per-project collection
# ---------------------------------------------------------------------------


def collect_core_events(
    project: Mapping[str, Any],
    work_root: str | Path,
    round_map: Mapping[int, Mapping[str, str]],
) -> tuple[list[Event], list[dict[str, Any]], dict[str, Any]]:
    """Collect determinate core events and explicit auxiliary entries."""

    project_id = str(project["project"])
    history = H.build_core_history(project, work_root)
    rounds: dict[int, Mapping[str, Any]] = {}
    for item in history.get("rounds") or []:
        if not isinstance(item, Mapping):
            continue
        try:
            rounds[int(str(item.get("id") or "").strip())] = item
        except ValueError:
            continue

    events: list[Event] = []
    aux: list[dict[str, Any]] = []
    diagnostics: dict[str, Any] = {
        "rounds": {},
        "skipped": Counter(),
        "unfamiliar_rounds": [],
        "no_change_rounds": [],
    }

    restored_events, restored_by_round, restored_diag, restored_skipped = (
        _collect_restored_events(project_id, history, rounds)
    )
    events.extend(restored_events)
    diagnostics["restored_files"] = restored_diag
    for key, count in restored_skipped.items():
        diagnostics["skipped"][key] += count

    claim_events, claim_diag = _collect_claim_question_events(project_id, rounds)
    events.extend(claim_events)
    diagnostics["claims_questions"] = claim_diag
    for key, count in (claim_diag.get("skipped") or {}).items():
        diagnostics["skipped"][f"claims_{key}"] += count

    for round_no in sorted(rounds):
        if round_no < 2:
            continue
        round_item = rounds[round_no]
        previous_files = round_map.get(round_no - 1)
        current_files = round_map.get(round_no)
        if previous_files is None or current_files is None:
            diagnostics["skipped"]["missing_round_snapshot"] += 1
            continue
        restored_paths = restored_by_round.get(round_no, set())

        model_events, model_skipped = H._core_model_events_from_changes(
            project_id,
            round_no,
            round_item.get("model_changes") or [],
            restored_paths,
        )
        model_paths = {
            _normalize_path(event.target.get("path") or "") for event in model_events
        }
        events.extend(model_events)
        for key, count in model_skipped.items():
            diagnostics["skipped"][f"model_{key}"] += count

        spec_events, spec_skipped = _map_specification_events(
            project_id,
            round_no,
            round_item,
            restored_paths,
            model_paths,
        )
        events.extend(spec_events)
        parameter_events, parameter_skipped = _map_parameter_events(
            project_id, round_no, round_item, restored_paths
        )
        events.extend(parameter_events)
        for prefix, skipped in (
            ("specification", spec_skipped),
            ("parameter", parameter_skipped),
        ):
            for key, count in skipped.items():
                diagnostics["skipped"][f"{prefix}_{key}"] += count

        lifecycle_events, lifecycle_skipped = _map_lifecycle_events(
            project_id,
            round_no,
            round_item,
            previous_files,
            current_files,
        )
        events.extend(lifecycle_events)
        for key, count in lifecycle_skipped.items():
            diagnostics["skipped"][f"lifecycle_{key}"] += count

        removed_events = _collect_removed_file_events(
            project_id,
            round_no,
            round_item,
            previous_files,
            current_files,
        )
        events.extend(removed_events)

        related_events, related_skipped = _map_related_events(
            project_id,
            round_no,
            round_item,
            previous_files,
            current_files,
        )
        events.extend(related_events)
        for key, count in related_skipped.items():
            diagnostics["skipped"][key] += count

        changed = _changed_files(previous_files, current_files)
        unfamiliar = _unfamiliar_changed_files(changed)
        round_diag: dict[str, Any] = {
            "changed_files": len(changed),
            "unfamiliar_changed_files": unfamiliar,
            "restored_paths": sorted(restored_paths),
            "model_events": len(model_events),
            "method_events": len(spec_events) + len(parameter_events),
            "lifecycle_events": len(lifecycle_events),
            "related_events": len(related_events),
            "removed_files": len(removed_events),
            "auxiliary": [],
        }
        if unfamiliar:
            target = {
                "paths": unfamiliar,
                "reason": "outside_promised_format_scope",
                "core_limit": "no_yaml_xml_latex_r_parser",
            }
            aux.append(
                {
                    "project": project_id,
                    "round": round_no,
                    "type": "indeterminate",
                    "target": target,
                    "indeterminate": True,
                    "status": "indeterminate",
                    "source": "core.v017.limit.unfamiliar_formats",
                }
            )
            diagnostics["unfamiliar_rounds"].append(round_no)
            round_diag["auxiliary"].append("indeterminate")
        elif not changed or all(_is_nonresearch_path(path) for path in changed):
            aux.append(
                {
                    "project": project_id,
                    "round": round_no,
                    "type": "no_change",
                    "target": {},
                    "source": "core.v017.no_research_file_change",
                }
            )
            diagnostics["no_change_rounds"].append(round_no)
            round_diag["auxiliary"].append("no_change")
        diagnostics["rounds"][f"{round_no:02d}"] = round_diag

    events = H.dedupe_events(events)
    diagnostics["skipped"] = dict(sorted(diagnostics["skipped"].items()))
    diagnostics["event_counts"] = _event_type_counts(events)
    diagnostics["determinate_events"] = len(events)
    diagnostics["auxiliary_counts"] = dict(
        sorted(Counter(item["type"] for item in aux).items())
    )
    return events, aux, diagnostics


# ---------------------------------------------------------------------------
# Orchestration and CLI
# ---------------------------------------------------------------------------


def _prediction_entry_key(
    entry: Mapping[str, Any], project_order: Mapping[str, int]
) -> tuple[Any, ...]:
    project = str(entry.get("project") or "")
    event_type = str(entry.get("type") or "")
    if event_type in H.TYPE_ORDER:
        type_order = H.TYPE_ORDER[event_type]
    else:
        type_order = AUX_TYPE_ORDER.get(event_type, 99)
    return (
        project_order.get(project, len(project_order)),
        project,
        int(entry.get("round") or 0),
        type_order,
        event_type,
        json.dumps(
            entry.get("target") or {},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    )


def build_predictions(
    manifest_path: str | Path = DEFAULT_MANIFEST,
    work_root: str | Path = DEFAULT_WORK_ROOT,
    taxonomy_path: str | Path = DEFAULT_TAXONOMY,
) -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = H.load_manifest(manifest_path)
    materialized_root = H.materialize_manifest(manifest, work_root)
    taxonomy = H.load_taxonomy(taxonomy_path)
    project_order = {
        str(project["project"]): index
        for index, project in enumerate(manifest["projects"])
    }
    determinate: list[Event] = []
    auxiliary: list[dict[str, Any]] = []
    project_diagnostics: dict[str, Any] = {}
    for project in manifest["projects"]:
        project_id = str(project["project"])
        round_map = H._round_files(project)
        events, aux, diagnostics = collect_core_events(
            project, materialized_root, round_map
        )
        determinate.extend(events)
        auxiliary.extend(aux)
        project_diagnostics[project_id] = diagnostics

    ordered_determinate = H.sort_events(determinate, project_order)
    errors = H.validate_prediction_events(ordered_determinate, taxonomy)
    if errors:
        raise PredictorError(
            "v0.0.17 core predictions failed validation:\n"
            + "\n".join(errors[:20])
        )
    entries: list[dict[str, Any]] = [event.to_dict() for event in ordered_determinate]
    entries.extend(auxiliary)
    entries.sort(key=lambda entry: _prediction_entry_key(entry, project_order))
    payload = {"events": entries}
    diagnostic_payload: dict[str, Any] = {
        "adapter": {
            "name": "roundweft-heldout-predict-v017",
            "version": "1.0.0",
            "mode": "core-only",
        },
        "manifest": {
            "schema_version": manifest.get("schema_version"),
            "corpus_version": manifest.get("corpus_version"),
            "round_semantics": manifest.get("round_semantics"),
            "projects": [project["project"] for project in manifest["projects"]],
        },
        "assumptions": [
            "Predictions are derived only from evaluation/heldout_v017/corpus/manifest.json, the README/taxonomy contract and Roundweft core modules.",
            "Expected labels, comparison_subset.json, build_corpus.py, scorer reports and evaluate.py were never read; no scoring was run by this adapter.",
            "Only v0.0.17 core round_history outputs are mapped: result_lifecycle (CSV/TSV tables and nested JSON results), historical_value restorations, files_removed, restored_files, model_changes, Python specification levers, protocol/config parameter changes, claims_changes, structured_questions and related_result_groups.",
            "No adapter-side YAML, XML, LaTeX, R or JSON-status supersession parser exists. A round whose changed files include R/YAML/XML/LaTeX receives one indeterminate entry; those formats remain unscored misses where expected events exist.",
            "Markdown report tables are used only through core cross-file relation groups, never as numeric lifecycle sources.",
            "Numeric lifecycle is scoped to results/*.json, results/*.csv and results/*.tsv present in both adjacent snapshots. Data-table deletions produce row/column events; deleted files produce only file_deleted.",
            "A historical numeric return suppresses the duplicate numeric_modified emitted by core; empty -> numeric stays numeric_from_empty even when the value existed earlier.",
            "Whole-file byte restorations suppress method/model/parameter events on that path in that round, including R code restorations detected by core hashing.",
            "Python model events come from roundweft.python_static via round_history; protocol/config levers come from parameter_changes and Python constant levers from specification_changes (Python paths only).",
            "no_change is emitted only when all changed files are documentation/logs or the snapshot is byte-identical. Rounds with unsupported-format changes receive indeterminate instead, never a no-change claim.",
            "No target is invented: every target path/field/claim/question/model/call comes from a core output record.",
        ],
        "projects": project_diagnostics,
        "counts": {
            "total_entries": len(entries),
            "determinate": len(ordered_determinate),
            "auxiliary": dict(sorted(Counter(item["type"] for item in auxiliary).items())),
            "by_type": _event_type_counts(ordered_determinate),
            "by_project": {
                project_id: sum(
                    1 for event in ordered_determinate if event.project == project_id
                )
                for project_id in project_order
            },
            "unfamiliar_rounds": [
                {"project": project_id, "round": round_no}
                for project_id in project_order
                for round_no in project_diagnostics[project_id].get(
                    "unfamiliar_rounds", []
                )
            ],
            "no_change_rounds": [
                {"project": project_id, "round": round_no}
                for project_id in project_order
                for round_no in project_diagnostics[project_id].get(
                    "no_change_rounds", []
                )
            ],
        },
    }
    return payload, diagnostic_payload


def write_predictions(
    payload: Mapping[str, Any], runs_dir: str | Path = DEFAULT_RUNS_DIR
) -> Path:
    directory = Path(runs_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "roundweft-core-v017.json"
    text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _write_diagnostics(diagnostics: Mapping[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = (
        json.dumps(
            diagnostics, ensure_ascii=False, indent=2, allow_nan=False, default=str
        )
        + "\n"
    )
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build Roundweft v0.0.17 held-out predictions from the public manifest "
            "using core outputs only (never reads expected labels; never scores)."
        )
    )
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--work-root", default=str(DEFAULT_WORK_ROOT))
    parser.add_argument("--taxonomy", default=str(DEFAULT_TAXONOMY))
    parser.add_argument("--runs-dir", default=str(DEFAULT_RUNS_DIR))
    parser.add_argument("--diagnostics", default=str(DEFAULT_DIAGNOSTICS))
    args = parser.parse_args(argv)
    try:
        payload, diagnostics = build_predictions(
            manifest_path=args.manifest,
            work_root=args.work_root,
            taxonomy_path=args.taxonomy,
        )
        path = write_predictions(payload, args.runs_dir)
        diagnostics["prediction_file"] = {
            "path": str(path),
            "sha256": _sha256(path),
            "events": len(payload.get("events") or []),
        }
        diagnostics_path = _write_diagnostics(diagnostics, args.diagnostics)
    except PredictorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    counts = diagnostics["counts"]
    print(f"events: {counts['total_entries']} (determinate {counts['determinate']})")
    for name, count in counts["by_type"].items():
        print(f"  {name}: {count}")
    for name, count in counts["auxiliary"].items():
        print(f"  auxiliary {name}: {count}")
    print(f"predictions: {path}")
    print(f"sha256: {diagnostics['prediction_file']['sha256']}")
    print(f"diagnostics: {diagnostics_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
