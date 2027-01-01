#!/usr/bin/env python3
"""Held-out v0.0.16 prediction adapter (core and extended modes).

This script reads only the public held-out *input* material:

* ``evaluation/heldout_v016/corpus/manifest.json`` (complete per-round snapshots),
* the event contract documented in ``evaluation/heldout_v016/README.md`` and
  ``taxonomy.json``, and
* Roundweft's own ``round_history`` / ``python_static`` modules.

It deliberately never reads ``expected/expected_events.json``,
``tools/build_corpus.py``, scorer reports, ``.scratch`` material or
``evaluate.py``.  It does not score predictions.

Two prediction files are produced:

``build/heldout-v016/runs/roundweft-core.json``
    Events derived only from visible Roundweft v0.0.16 core capabilities
    (``round_history.build_round_history`` result lifecycles, restored files,
    model changes, code specification changes, removed files and
    ``python_static`` model analysis).

``build/heldout-v016/runs/roundweft-extended.json``
    The core events plus generic handlers for the full README event contract:
    structured JSON result lifecycles, data CSV row/column deletion, Markdown
    report-table cross-file relations, direct method-lever edits, protocol
    parameter changes, whole-file restoration suppression, superseded result
    markers, claims and open-question persistence.

Both prediction files use the README section 5 format::

    {"events": [{"project": ..., "round": ..., "type": ..., "target": {...},
                 "source": ..., "evidence": {...}}]}

Only determinate event types from the README taxonomy are emitted.  No
``no_change`` or abstention markers are produced: in this corpus the inputs
parsed cleanly and ``python_static`` reported no unresolved model constructs.
Any parser/AST limitations are recorded in the companion diagnostics file.

Usage (from the repository root or anywhere)::

    python evaluation/heldout_predict_v016.py
    python evaluation/heldout_predict_v016.py --mode core
    python evaluation/heldout_predict_v016.py --mode extended
"""

from __future__ import annotations

import argparse
import ast
import copy
import csv
import hashlib
import io
import json
import math
import re
import shutil
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

EVALUATION_DIR = Path(__file__).resolve().parent
DEFAULT_MANIFEST = EVALUATION_DIR / "heldout_v016" / "corpus" / "manifest.json"
DEFAULT_TAXONOMY = EVALUATION_DIR / "heldout_v016" / "taxonomy.json"
DEFAULT_WORK_ROOT = REPO_ROOT / "build" / "heldout-v016" / "work"
DEFAULT_RUNS_DIR = REPO_ROOT / "build" / "heldout-v016" / "runs"
DEFAULT_DIAGNOSTICS = REPO_ROOT / "build" / "heldout-v016" / "diagnostics.json"

NUMERIC_TOLERANCE = 1e-9

# README section 4.1 order.  The order is only for deterministic output; matching
# in the scorer is order-stable within a bucket but target-based.
TYPE_ORDER = {
    name: index
    for index, name in enumerate(
        (
            "numeric_added",
            "numeric_modified",
            "numeric_became_empty",
            "numeric_from_empty",
            "historical_result_restored",
            "row_deleted",
            "column_deleted",
            "file_deleted",
            "method_changed",
            "model_definition_changed",
            "model_replaced",
            "model_call_changed",
            "cross_file_related",
            "result_superseded",
            "rollback_candidate",
            "protocol_restored",
            "conclusion_changed",
            "question_persistent",
        )
    )
}

# README section 4.1 canonical identity keys (fallback when taxonomy.json is not
# available).  The optional taxonomy file is used for validation when present.
TARGET_KEYS = {
    "numeric_added": ("path", "field"),
    "numeric_modified": ("path", "field"),
    "numeric_became_empty": ("path", "field"),
    "numeric_from_empty": ("path", "field"),
    "historical_result_restored": ("path", "field"),
    "row_deleted": ("path", "row_key"),
    "column_deleted": ("path", "column"),
    "file_deleted": ("path",),
    "method_changed": ("path", "field"),
    "model_definition_changed": ("path", "model"),
    "model_replaced": ("path", "model"),
    "model_call_changed": ("path", "call", "model"),
    "cross_file_related": ("metric", "paths"),
    "result_superseded": ("path", "field"),
    "rollback_candidate": ("path",),
    "protocol_restored": ("path",),
    "conclusion_changed": ("path", "claim"),
    "question_persistent": ("question",),
}

CODE_EXTENSIONS = frozenset(
    {
        "py",
        "pyw",
        "ipynb",
        "r",
        "rmd",
        "qmd",
        "do",
        "ado",
        "jl",
        "m",
        "mat",
        "sas",
        "stata",
        "sql",
    }
)
CONFIG_EXTENSIONS = frozenset({"yaml", "yml", "toml", "ini", "cfg", "conf"})
REPORT_MARKDOWN_EXTENSIONS = frozenset({"md", "markdown", "mdx"})

_NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_R_ASSIGN_RE = re.compile(
    r"^([A-Za-z.][A-Za-z0-9_.]*)\s*(?:<-|=(?!=))\s*(.+)$"
)
_PROTOCOL_PARAM_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_.-]*)\s*[:=]\s*(.+?)\s*$"
)
_MARKDOWN_SEPARATOR_CELL_RE = re.compile(r"^:?-{3,}:?$")

# Names that are never treated as a directly edited method lever even if their
# literal value changes.  This list is deliberately about bookkeeping / output
# containers and path plumbing, not about research levers such as ``alpha``,
# ``formula``, ``controls``, ``adjust_for_pre`` or ``use_trend``.
_NON_LEVER_NAMES = frozenset(
    {
        "results",
        "result",
        "metrics",
        "metric",
        "scores",
        "score",
        "summary",
        "output",
        "out",
        "payload",
        "data",
        "dataset",
        "datasets",
        "df",
        "panel",
        "table",
        "tables",
        "rows",
        "row",
        "columns",
        "cols",
        "claims",
        "claim",
        "questions",
        "question",
        "report",
        "reports",
        "paper",
        "notes",
        "record",
        "records",
        "log",
        "logs",
        "path",
        "paths",
        "file",
        "files",
        "filename",
        "filenames",
        "filepath",
        "filepaths",
        "input",
        "inputs",
        "output_path",
        "data_path",
        "results_path",
        "report_path",
        "root",
        "base_dir",
        "out_dir",
        "output_dir",
        "workdir",
        "work_dir",
        "model",
        "models",
        "primary",
        "baseline",
        "fit",
        "pred",
        "preds",
        "prediction",
        "predictions",
        "risk_score",
        "test",
        "train",
        "train_data",
        "test_data",
        "title",
        "subtitle",
        "label",
        "labels",
        "color",
        "colors",
        "colour",
        "colours",
        "figsize",
        "fontsize",
        "dpi",
        "caption",
        "legend",
        "xlabel",
        "ylabel",
        "xlim",
        "ylim",
        "format",
        "output_format",
    }
)
_SEED_NAME_RE = re.compile(
    r"(?i)(?:^|_)(?:seed|random|rng|rand|replicate|replicates|rep|bootstrap|"
    r"bootstraps|n_boot|resample|resamples|permutation|permutations)(?:$|_)"
)
_PATH_LIKE_NAME_RE = re.compile(
    r"(?i)(?:_path|_paths|_file|_files|_dir|_dirs|_root|_url|_uri)$"
)


class PredictorError(RuntimeError):
    """Raised when the manifest cannot be validated or predictions fail checks."""


@dataclass(frozen=True)
class Event:
    project: str
    round: int
    type: str
    target: dict[str, Any]
    source: str
    evidence: dict[str, Any] | None = None

    def dedupe_key(self) -> tuple[Any, ...]:
        return (
            self.project,
            self.round,
            self.type,
            json.dumps(self.target, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
        )

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "project": self.project,
            "round": int(self.round),
            "type": self.type,
            "target": _json_safe(copy.deepcopy(self.target)),
            "source": self.source,
        }
        if self.evidence:
            result["evidence"] = _json_safe(copy.deepcopy(self.evidence))
        return result


# ---------------------------------------------------------------------------
# Generic small helpers
# ---------------------------------------------------------------------------


def _json_safe(value: Any) -> Any:
    """Return a deterministic JSON-safe copy (no tuples, sets, Paths or NaN)."""

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [_json_safe(item) for item in sorted(value, key=lambda item: str(item))]
    if isinstance(value, Path):
        return value.as_posix()
    return str(value)


def _numbers_close(left: float, right: float, tolerance: float = NUMERIC_TOLERANCE) -> bool:
    return math.isfinite(left) and math.isfinite(right) and abs(left - right) <= tolerance


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except (TypeError, OverflowError):
            return None
        return number if math.isfinite(number) else None
    return None


def _parse_number_text(text: Any) -> float | None:
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    if not stripped or not _NUMBER_RE.fullmatch(stripped):
        return None
    try:
        number = float(stripped)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _normalize_path(value: Any) -> str:
    text = str(value or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    parts = [part for part in text.split("/") if part not in ("", ".")]
    return "/".join(parts)


def _path_is_under(path: str, directory: str) -> bool:
    low = path.casefold()
    prefix = directory.casefold().strip("/")
    return low == prefix or low.startswith(prefix + "/")


def _extension(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[-1].casefold()


def _is_code_path(path: str) -> bool:
    return _extension(path) in CODE_EXTENSIONS


def _is_config_path(path: str) -> bool:
    if _extension(path) not in CONFIG_EXTENSIONS:
        return False
    return not any(_path_is_under(path, directory) for directory in ("results", "data", "report", "reports"))


def _is_protocol_path(path: str) -> bool:
    return _path_is_under(path, "protocol")


def _is_results_path(path: str) -> bool:
    return _path_is_under(path, "results")


def _is_results_json(path: str) -> bool:
    return _is_results_path(path) and _extension(path) == "json"


def _is_data_csv(path: str) -> bool:
    return _path_is_under(path, "data") and _extension(path) == "csv"


def _is_report_markdown(path: str) -> bool:
    return _path_is_under(path, "report") and _extension(path) in REPORT_MARKDOWN_EXTENSIONS


def _restoration_kind(path: str) -> str:
    """Classify a byte-restored file as protocol, analysis code/config or other."""

    if _is_protocol_path(path):
        return "protocol"
    if _is_code_path(path) or _is_config_path(path):
        return "code"
    return ""


def _line_assigns_name(command: str, name: str) -> bool:
    if not command or not name:
        return False
    pattern = r"(?<![A-Za-z0-9_.])" + re.escape(name) + r"\s*(?:=|<-|:=)(?!=)"
    return re.search(pattern, command) is not None


def _looks_like_lever_name(name: str) -> bool:
    if not name or not _IDENTIFIER_RE.fullmatch(name):
        return False
    low = name.casefold()
    if low in _NON_LEVER_NAMES:
        return False
    if _SEED_NAME_RE.search(low):
        return False
    if _PATH_LIKE_NAME_RE.search(low):
        return False
    return True


# ---------------------------------------------------------------------------
# Manifest loading / materialisation
# ---------------------------------------------------------------------------


def _validate_manifest_path(value: Any) -> str:
    if not isinstance(value, str):
        raise PredictorError(f"manifest file path must be a string, got {type(value).__name__}")
    text = value.replace("\\", "/").strip()
    if not text or text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise PredictorError(f"unsafe manifest file path: {value!r}")
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        raise PredictorError(f"unsafe manifest file path: {value!r}")
    return "/".join(parts)


def load_manifest(path: str | Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    """Load and validate the frozen input manifest (never the expected labels)."""

    manifest_path = Path(path)
    try:
        raw = manifest_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise PredictorError(f"cannot read manifest {manifest_path}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PredictorError(f"manifest is not valid JSON: {exc}") from exc
    if not isinstance(data, Mapping):
        raise PredictorError("manifest root must be a JSON object")
    projects_raw = data.get("projects")
    if not isinstance(projects_raw, list) or not projects_raw:
        raise PredictorError("manifest.projects must be a non-empty list")
    projects: list[dict[str, Any]] = []
    seen_projects: set[str] = set()
    for project_raw in projects_raw:
        if not isinstance(project_raw, Mapping):
            raise PredictorError("each manifest project must be an object")
        project_id = str(project_raw.get("project") or "").strip()
        if not project_id or not _PROJECT_ID_RE.fullmatch(project_id):
            raise PredictorError(f"unsafe or missing project id: {project_raw.get('project')!r}")
        if project_id in seen_projects:
            raise PredictorError(f"duplicate project id: {project_id}")
        seen_projects.add(project_id)
        rounds_raw = project_raw.get("rounds")
        if not isinstance(rounds_raw, list) or not rounds_raw:
            raise PredictorError(f"project {project_id}: rounds must be a non-empty list")
        rounds: list[dict[str, Any]] = []
        for index, round_raw in enumerate(rounds_raw, start=1):
            if not isinstance(round_raw, Mapping):
                raise PredictorError(f"project {project_id}: round entry must be an object")
            number = round_raw.get("round")
            if isinstance(number, bool) or not isinstance(number, int) or number != index:
                raise PredictorError(
                    f"project {project_id}: round numbers must be consecutive from 1; got {number!r} at position {index}"
                )
            files_raw = round_raw.get("files")
            if not isinstance(files_raw, Mapping) or not files_raw:
                raise PredictorError(f"project {project_id} round {number}: files must be a non-empty object")
            files: dict[str, str] = {}
            for rel_raw, content in files_raw.items():
                rel = _validate_manifest_path(rel_raw)
                if not isinstance(content, str):
                    raise PredictorError(
                        f"project {project_id} round {number}: file {rel} content must be a string"
                    )
                if rel in files:
                    raise PredictorError(
                        f"project {project_id} round {number}: duplicate path after normalisation: {rel}"
                    )
                files[rel] = content
            rounds.append({"round": number, "files": files})
        projects.append(
            {
                "project": project_id,
                "domain": str(project_raw.get("domain") or ""),
                "title": str(project_raw.get("title") or ""),
                "rounds": rounds,
            }
        )
    result = {
        "schema_version": str(data.get("schema_version") or ""),
        "corpus_version": str(data.get("corpus_version") or ""),
        "round_semantics": str(data.get("round_semantics") or ""),
        "projects": projects,
    }
    return result


def materialize_manifest(
    manifest: Mapping[str, Any], work_root: str | Path = DEFAULT_WORK_ROOT
) -> Path:
    """Materialise every round as a complete UTF-8 snapshot under ``work_root``."""

    root = Path(work_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    for project in manifest["projects"]:
        project_id = project["project"]
        project_root = (root / project_id).resolve()
        # Guard against path traversal before removing a previous materialisation.
        if project_root.parent != root:
            raise PredictorError(f"unsafe materialisation target for project {project_id}")
        if project_root.exists():
            if not project_root.is_dir():
                raise PredictorError(f"materialisation target is not a directory: {project_root}")
            shutil.rmtree(project_root)
        project_root.mkdir(parents=True)
        for round_entry in project["rounds"]:
            round_dir = project_root / f"round_{round_entry['round']:02d}"
            round_dir.mkdir(parents=True, exist_ok=True)
            for rel_path, content in round_entry["files"].items():
                target = round_dir / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content.encode("utf-8"))
    return root


def _round_files(project: Mapping[str, Any]) -> dict[int, dict[str, str]]:
    return {int(entry["round"]): dict(entry["files"]) for entry in project["rounds"]}


# ---------------------------------------------------------------------------
# Results JSON numeric lifecycle
# ---------------------------------------------------------------------------


def _json_number(value: Any) -> float | None:
    return _finite_number(value)


def _json_value_state(value: Any) -> tuple[str, Any]:
    number = _json_number(value)
    if number is not None:
        return ("numeric", number)
    if value is None:
        return ("empty", None)
    if isinstance(value, str) and value.strip() == "":
        return ("empty", None)
    return ("other", value)


def _flatten_json_fields(data: Any) -> dict[str, Any]:
    """Flatten a JSON object to dotted field names for numeric lifecycle scans."""

    fields: dict[str, Any] = {}

    def walk(value: Any, prefix: str) -> None:
        if isinstance(value, Mapping):
            for key, item in value.items():
                name = str(key)
                child = f"{prefix}.{name}" if prefix else name
                walk(item, child)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                child = f"{prefix}[{index}]" if prefix else f"[{index}]"
                walk(item, child)
        else:
            if prefix:
                fields[prefix] = value

    walk(data, "")
    return fields


def _lookup_json_field(data: Any, field: str) -> bool:
    """Return whether a (possibly dotted) field exists in a JSON object."""

    current = data
    for part in field.split("."):
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        else:
            return False
    return True


def _load_json_mapping(text: str) -> tuple[dict[str, Any] | None, str | None]:
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except (json.JSONDecodeError, TypeError) as exc:
        return None, f"json parse error: {exc}"
    if not isinstance(data, Mapping):
        return None, "JSON root is not an object"
    return dict(data), None


def collect_results_json_events(
    project: Mapping[str, Any],
) -> tuple[list[Event], dict[str, Any], list[dict[str, Any]]]:
    """Numeric lifecycle and superseded markers for ``results/*.json``."""

    project_id = str(project["project"])
    round_map = _round_files(project)
    round_numbers = sorted(round_map)
    events: list[Event] = []
    diagnostics: dict[str, Any] = {
        "parse_errors": [],
        "uncovered_transitions": [],
    }
    observations: list[dict[str, Any]] = []
    # (path, field) -> [(round_no, numeric_value), ...] for all earlier rounds.
    numeric_history: dict[tuple[str, str], list[tuple[int, float]]] = {}

    def parse_round_json(round_no: int, paths: Iterable[str]) -> dict[str, dict[str, Any]]:
        parsed: dict[str, dict[str, Any]] = {}
        files = round_map[round_no]
        for path in sorted(paths):
            data, error = _load_json_mapping(files[path])
            if data is None:
                diagnostics["parse_errors"].append(
                    {"round": round_no, "path": path, "error": error}
                )
                continue
            parsed[path] = data
        return parsed

    def record_history(round_no: int, parsed: Mapping[str, Mapping[str, Any]]) -> None:
        for path, data in parsed.items():
            flat = _flatten_json_fields(data)
            for field, value in flat.items():
                number = _json_number(value)
                if number is not None:
                    numeric_history.setdefault((path, field), []).append((round_no, number))

    # Seed round 1 (no events for a baseline).
    first_round = round_numbers[0]
    first_paths = sorted(path for path in round_map[first_round] if _is_results_json(path))
    record_history(first_round, parse_round_json(first_round, first_paths))

    previous_round = first_round
    for round_no in round_numbers[1:]:
        prev_files = round_map[previous_round]
        cur_files = round_map[round_no]
        prev_results = {path for path in prev_files if _is_results_json(path)}
        cur_results = {path for path in cur_files if _is_results_json(path)}
        both = sorted(prev_results & cur_results)
        added = sorted(cur_results - prev_results)
        removed = sorted(prev_results - cur_results)
        parsed_prev = parse_round_json(previous_round, both)
        parsed_cur = parse_round_json(round_no, both)
        # Newly created files do not get numeric lifecycle events, but their
        # numeric values enter history for later "restored" checks.
        added_parsed = parse_round_json(round_no, added)
        record_history(round_no, added_parsed)

        for path in both:
            prev_data = parsed_prev.get(path)
            cur_data = parsed_cur.get(path)
            if prev_data is None or cur_data is None:
                data_for_history = {p: d for p, d in parsed_cur.items() if p == path}
                record_history(round_no, data_for_history)
                continue
            prev_flat = _flatten_json_fields(prev_data)
            cur_flat = _flatten_json_fields(cur_data)
            for field in sorted(set(prev_flat) | set(cur_flat)):
                prev_present = field in prev_flat
                cur_present = field in cur_flat
                prev_state, prev_value = (
                    _json_value_state(prev_flat[field])
                    if prev_present
                    else ("absent", None)
                )
                cur_state, cur_value = (
                    _json_value_state(cur_flat[field])
                    if cur_present
                    else ("absent", None)
                )
                event_type: str | None = None
                evidence: dict[str, Any] = {
                    "before_state": prev_state,
                    "after_state": cur_state,
                    "before": prev_value,
                    "after": cur_value,
                    "path": path,
                    "field": field,
                }
                if cur_state == "numeric":
                    if prev_state == "absent":
                        event_type = "numeric_added"
                    elif prev_state == "empty":
                        event_type = "numeric_from_empty"
                    elif prev_state == "numeric":
                        before_number = float(prev_value)
                        after_number = float(cur_value)
                        if not _numbers_close(before_number, after_number):
                            earlier_matches = [
                                earlier_round
                                for earlier_round, earlier_value in numeric_history.get(
                                    (path, field), []
                                )
                                if _numbers_close(earlier_value, after_number)
                            ]
                            if earlier_matches:
                                event_type = "historical_result_restored"
                                evidence["earlier_rounds"] = earlier_matches
                            else:
                                event_type = "numeric_modified"
                            evidence["before"] = before_number
                            evidence["after"] = after_number
                            observations.append(
                                {
                                    "round": round_no,
                                    "metric": field,
                                    "before": before_number,
                                    "after": after_number,
                                    "path": path,
                                    "kind": "results_json",
                                }
                            )
                    # prev_state == "other": numeric appeared from a non-empty
                    # non-numeric value; the contract does not define this as a
                    # numeric lifecycle transition, so it is left unlabelled.
                    elif prev_state == "other":
                        diagnostics["uncovered_transitions"].append(
                            {
                                "round": round_no,
                                "path": path,
                                "field": field,
                                "from": "non_numeric",
                                "to": "numeric",
                            }
                        )
                elif cur_state == "empty" and prev_state == "numeric":
                    event_type = "numeric_became_empty"
                elif cur_state == "absent" and prev_state == "numeric":
                    diagnostics["uncovered_transitions"].append(
                        {
                            "round": round_no,
                            "path": path,
                            "field": field,
                            "from": "numeric",
                            "to": "absent",
                        }
                    )
                elif cur_state in ("other", "absent") and prev_state == "numeric":
                    diagnostics["uncovered_transitions"].append(
                        {
                            "round": round_no,
                            "path": path,
                            "field": field,
                            "from": "numeric",
                            "to": cur_state,
                        }
                    )
                elif cur_state == "numeric" and prev_state == "other":
                    # handled above (kept for clarity)
                    pass
                if event_type:
                    events.append(
                        Event(
                            project=project_id,
                            round=round_no,
                            type=event_type,
                            target={"path": path, "field": field},
                            source="extended.results_json_lifecycle",
                            evidence=evidence,
                        )
                    )
            record_history(round_no, {path: cur_data})
        # Results paths deleted this round only yield file_deleted (handled by
        # the general file-deletion handler); no numeric lifecycle expansion.
        _ = removed
        previous_round = round_no

    return events, diagnostics, observations


def extract_superseded_markers(data: Any) -> dict[str, dict[str, Any]]:
    """Return explicit superseded field markers found in a results JSON object.

    Supported shapes:

    * ``{"superseded": {"metric": true, "superseded_by": "..."}}``
    * ``{"superseded": {"metric": {"superseded": true, "superseded_by": "..."}}}``
    * ``{"superseded": ["metric"]}`` or ``{"superseded_fields": ["metric"]}``

    Metadata keys such as ``superseded_by`` or ``reason`` are never mistaken for
    result fields.  Only markers on *this* file are considered; the target is the
    location of the superseded result, not the superseding artifact.
    """

    markers: dict[str, dict[str, Any]] = {}
    if not isinstance(data, Mapping):
        return markers
    metadata_keys = {
        "by",
        "superseded_by",
        "replaced_by",
        "reason",
        "note",
        "notes",
        "status",
        "artifact",
        "path",
        "source",
        "round",
    }

    def register(field: str, detail: dict[str, Any]) -> None:
        name = str(field).strip()
        if name and name not in metadata_keys:
            markers[name] = detail

    raw = data.get("superseded")
    if isinstance(raw, Mapping):
        shared_by = raw.get("superseded_by") or raw.get("replaced_by") or raw.get("by")
        for key, value in raw.items():
            name = str(key)
            if name in metadata_keys:
                continue
            if value is True:
                register(name, {"marker": True, "superseded_by": shared_by})
            elif isinstance(value, Mapping):
                flag = value.get("superseded", value.get("status"))
                if flag is True or (
                    isinstance(flag, str)
                    and flag.strip().casefold() in {"true", "yes", "superseded"}
                ):
                    register(
                        name,
                        {
                            "marker": flag,
                            "superseded_by": value.get("superseded_by")
                            or value.get("by")
                            or shared_by,
                        },
                    )
            elif isinstance(value, str) and value.strip().casefold() in {
                "true",
                "yes",
                "superseded",
            }:
                register(name, {"marker": value, "superseded_by": shared_by})
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                register(item, {"marker": True})
            elif isinstance(item, Mapping) and item.get("field"):
                register(
                    str(item["field"]),
                    {"marker": True, "superseded_by": item.get("superseded_by")},
                )
    for list_key in ("superseded_fields", "supersededFields"):
        values = data.get(list_key)
        if isinstance(values, list):
            for item in values:
                if isinstance(item, str):
                    register(item, {"marker": True})
                elif isinstance(item, Mapping) and item.get("field"):
                    register(
                        str(item["field"]),
                        {"marker": True, "superseded_by": item.get("superseded_by")},
                    )
    return markers


def collect_superseded_events(
    project: Mapping[str, Any],
) -> tuple[list[Event], dict[str, Any]]:
    """Emit ``result_superseded`` when an explicit marker newly appears."""

    project_id = str(project["project"])
    round_map = _round_files(project)
    round_numbers = sorted(round_map)
    events: list[Event] = []
    diagnostics: dict[str, Any] = {"parse_errors": [], "unmarked_or_added_files": []}
    for index in range(1, len(round_numbers)):
        previous_round, round_no = round_numbers[index - 1], round_numbers[index]
        prev_files, cur_files = round_map[previous_round], round_map[round_no]
        for path in sorted(
            p for p in set(prev_files) & set(cur_files) if _is_results_json(p)
        ):
            prev_data, prev_error = _load_json_mapping(prev_files[path])
            cur_data, cur_error = _load_json_mapping(cur_files[path])
            if prev_data is None or cur_data is None:
                diagnostics["parse_errors"].append(
                    {"round": round_no, "path": path, "error": cur_error or prev_error}
                )
                continue
            prev_markers = extract_superseded_markers(prev_data)
            cur_markers = extract_superseded_markers(cur_data)
            new_fields = sorted(set(cur_markers) - set(prev_markers))
            for field in new_fields:
                if not _lookup_json_field(prev_data, field):
                    diagnostics["unmarked_or_added_files"].append(
                        {
                            "round": round_no,
                            "path": path,
                            "field": field,
                            "reason": "marked field not present in previous snapshot",
                        }
                    )
                    continue
                detail = cur_markers[field]
                events.append(
                    Event(
                        project=project_id,
                        round=round_no,
                        type="result_superseded",
                        target={"path": path, "field": field},
                        source="extended.results_json_superseded",
                        evidence={
                            "marker": detail.get("marker"),
                            "superseded_by": detail.get("superseded_by"),
                        },
                    )
                )
    return events, diagnostics


# ---------------------------------------------------------------------------
# Data CSV deletions
# ---------------------------------------------------------------------------


def _parse_csv_table(text: str) -> dict[str, Any] | None:
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        return None
    if not rows:
        return {"header": [], "rows": [], "line_numbers": []}
    header = [str(cell).strip() for cell in rows[0]]
    data: list[list[str]] = []
    line_numbers: list[int] = []
    for line_no, row in enumerate(rows[1:], start=2):
        if not row or all(str(cell).strip() == "" for cell in row):
            continue
        data.append([str(cell) for cell in row])
        line_numbers.append(line_no)
    return {"header": header, "rows": data, "line_numbers": line_numbers}


def _csv_row_key(row: Sequence[str]) -> str:
    return str(row[0]).strip() if row else ""


def csv_deletion_events(
    project_id: str,
    round_no: int,
    path: str,
    previous_text: str,
    current_text: str,
) -> tuple[list[Event], list[dict[str, Any]]]:
    """Return row/column deletions for one data CSV present in both snapshots."""

    events: list[Event] = []
    diagnostics: list[dict[str, Any]] = []
    previous = _parse_csv_table(previous_text)
    current = _parse_csv_table(current_text)
    if previous is None or current is None:
        diagnostics.append({"round": round_no, "path": path, "error": "csv parse error"})
        return events, diagnostics
    prev_header = previous["header"]
    cur_header = current["header"]
    # Column deletions (multiset difference; duplicate headers are supported).
    prev_counts = Counter(name for name in prev_header if name)
    cur_counts = Counter(name for name in cur_header if name)
    removed_columns: list[str] = []
    for name in sorted(prev_counts):
        extra = prev_counts[name] - cur_counts.get(name, 0)
        if extra > 0:
            removed_columns.extend([name] * extra)
    for column in sorted(removed_columns):
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type="column_deleted",
                target={"path": path, "column": column},
                source="extended.data_csv_deletion",
                evidence={
                    "header_before": prev_header,
                    "header_after": cur_header,
                },
            )
        )
    # Row deletions keyed by the first-column identifier.
    prev_key_counts: Counter[str] = Counter()
    prev_key_line: dict[str, int] = {}
    for row, line_no in zip(previous["rows"], previous["line_numbers"]):
        key = _csv_row_key(row)
        if not key:
            continue
        prev_key_counts[key] += 1
        prev_key_line.setdefault(key, line_no)
    cur_key_counts: Counter[str] = Counter()
    for row in current["rows"]:
        key = _csv_row_key(row)
        if key:
            cur_key_counts[key] += 1
    removed_keys: list[str] = []
    for key in sorted(prev_key_counts):
        extra = prev_key_counts[key] - cur_key_counts.get(key, 0)
        if extra > 0:
            removed_keys.extend([key] * extra)
    for row_key in sorted(removed_keys):
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type="row_deleted",
                target={"path": path, "row_key": row_key},
                source="extended.data_csv_deletion",
                evidence={
                    "locator": f"row={prev_key_line.get(row_key, '')}",
                    "rows_before": len(previous["rows"]),
                    "rows_after": len(current["rows"]),
                },
            )
        )
    return events, diagnostics


def collect_file_deletion_events(project: Mapping[str, Any]) -> list[Event]:
    project_id = str(project["project"])
    round_map = _round_files(project)
    round_numbers = sorted(round_map)
    events: list[Event] = []
    for index in range(1, len(round_numbers)):
        previous_round, round_no = round_numbers[index - 1], round_numbers[index]
        prev_files, cur_files = round_map[previous_round], round_map[round_no]
        for path in sorted(set(prev_files) - set(cur_files)):
            events.append(
                Event(
                    project=project_id,
                    round=round_no,
                    type="file_deleted",
                    target={"path": path},
                    source="extended.file_deletion",
                )
            )
    return events


def collect_data_csv_events(
    project: Mapping[str, Any],
) -> tuple[list[Event], list[dict[str, Any]]]:
    project_id = str(project["project"])
    round_map = _round_files(project)
    round_numbers = sorted(round_map)
    events: list[Event] = []
    diagnostics: list[dict[str, Any]] = []
    for index in range(1, len(round_numbers)):
        previous_round, round_no = round_numbers[index - 1], round_numbers[index]
        prev_files, cur_files = round_map[previous_round], round_map[round_no]
        for path in sorted(
            p for p in set(prev_files) & set(cur_files) if _is_data_csv(p)
        ):
            pair_events, pair_diags = csv_deletion_events(
                project_id,
                round_no,
                path,
                prev_files[path],
                cur_files[path],
            )
            events.extend(pair_events)
            diagnostics.extend(pair_diags)
    return events, diagnostics


# ---------------------------------------------------------------------------
# Whole-file restoration
# ---------------------------------------------------------------------------


def collect_restoration_events(
    project: Mapping[str, Any],
) -> tuple[list[Event], dict[int, set[str]], dict[str, Any]]:
    """Detect byte-for-byte restoration to any earlier round's version."""

    project_id = str(project["project"])
    round_map = _round_files(project)
    round_numbers = sorted(round_map)
    events: list[Event] = []
    restored_by_round: dict[int, set[str]] = defaultdict(set)
    diagnostics: dict[str, Any] = {"restorations": []}
    for index in range(1, len(round_numbers)):
        previous_round, round_no = round_numbers[index - 1], round_numbers[index]
        prev_files, cur_files = round_map[previous_round], round_map[round_no]
        for path in sorted(cur_files):
            kind = _restoration_kind(path)
            if not kind:
                continue
            current_bytes = cur_files[path].encode("utf-8")
            previous_present = path in prev_files
            previous_bytes = (
                prev_files[path].encode("utf-8") if previous_present else None
            )
            if previous_present and previous_bytes == current_bytes:
                continue
            matching_rounds: list[int] = []
            for earlier_round in round_numbers:
                if earlier_round >= round_no:
                    break
                files = round_map[earlier_round]
                if path in files and files[path].encode("utf-8") == current_bytes:
                    matching_rounds.append(earlier_round)
            if not matching_rounds:
                continue
            restored_by_round[round_no].add(path)
            event_type = "protocol_restored" if kind == "protocol" else "rollback_candidate"
            target_round = max(matching_rounds)
            events.append(
                Event(
                    project=project_id,
                    round=round_no,
                    type=event_type,
                    target={"path": path},
                    source="extended.byte_restoration",
                    evidence={
                        "sha256": hashlib.sha256(current_bytes).hexdigest(),
                        "previous_sha256": (
                            hashlib.sha256(previous_bytes).hexdigest()
                            if previous_bytes is not None
                            else None
                        ),
                        "target_round_id": f"{target_round:02d}",
                        "matching_round_ids": [f"{item:02d}" for item in matching_rounds],
                        "kind": kind,
                        "locator": "whole file",
                    },
                )
            )
            diagnostics["restorations"].append(
                {
                    "round": round_no,
                    "path": path,
                    "kind": kind,
                    "matching_rounds": matching_rounds,
                }
            )
    return events, restored_by_round, diagnostics


# ---------------------------------------------------------------------------
# Markdown report tables and cross-file relations
# ---------------------------------------------------------------------------


def _split_markdown_row(line: str) -> list[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [cell.strip() for cell in text.split("|")]


def _clean_markdown_header_cell(text: str) -> str:
    value = text.strip()
    while len(value) >= 2 and value[0] == value[-1] and value[0] in ("*", "`", "_"):
        value = value[1:-1].strip()
    return value


def _is_markdown_separator(cells: Sequence[str]) -> bool:
    return bool(cells) and all(
        _MARKDOWN_SEPARATOR_CELL_RE.fullmatch(cell.strip()) for cell in cells
    )


def parse_markdown_tables(text: str) -> list[dict[str, Any]]:
    """Parse pipe tables in Markdown text (header + separator + data rows)."""

    lines = text.splitlines()
    tables: list[dict[str, Any]] = []
    index = 0
    while index < len(lines):
        if not lines[index].lstrip().startswith("|"):
            index += 1
            continue
        block: list[str] = []
        while index < len(lines) and lines[index].lstrip().startswith("|"):
            block.append(lines[index])
            index += 1
        if len(block) < 2:
            continue
        rows = [_split_markdown_row(line) for line in block]
        if len(rows) < 2 or not _is_markdown_separator(rows[1]):
            continue
        header = [_clean_markdown_header_cell(cell) for cell in rows[0]]
        data_rows = [row for row in rows[2:] if any(cell.strip() for cell in row)]
        if not header or not data_rows:
            continue
        normalized_rows: list[list[str]] = []
        for row in data_rows:
            padded = list(row[: len(header)]) + [""] * max(0, len(header) - len(row))
            normalized_rows.append(padded)
        tables.append({"header": header, "rows": normalized_rows})
    return tables


def report_table_observations(
    project_id: str,
    round_no: int,
    path: str,
    previous_text: str,
    current_text: str,
) -> list[dict[str, Any]]:
    """Derive numeric before/after observations from report Markdown tables.

    Report tables never produce numeric lifecycle events.  They only contribute
    to ``cross_file_related``.  Tables are paired across adjacent snapshots by
    header signature.  Rows are paired by their first-column key; when both
    tables have exactly one data row, that single summary row is paired even if
    its label changed (for example a relabelled headline specification).
    """

    observations: list[dict[str, Any]] = []
    prev_tables = parse_markdown_tables(previous_text)
    cur_tables = parse_markdown_tables(current_text)
    if not prev_tables or not cur_tables:
        return observations
    prev_groups: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    cur_groups: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    for table in prev_tables:
        prev_groups[tuple(table["header"])].append(table)
    for table in cur_tables:
        cur_groups[tuple(table["header"])].append(table)
    for signature in sorted(prev_groups):
        cur_list = cur_groups.get(signature)
        if not cur_list:
            continue
        for prev_table, cur_table in zip(prev_groups[signature], cur_list):
            header = list(prev_table["header"])
            prev_rows = prev_table["rows"]
            cur_rows = cur_table["rows"]
            row_pairs: list[tuple[list[str], list[str]]] = []
            if len(prev_rows) == 1 and len(cur_rows) == 1:
                row_pairs.append((prev_rows[0], cur_rows[0]))
            else:
                prev_by_key = {row[0]: row for row in prev_rows if row}
                cur_by_key = {row[0]: row for row in cur_rows if row}
                for key in sorted(set(prev_by_key) & set(cur_by_key)):
                    row_pairs.append((prev_by_key[key], cur_by_key[key]))
            for prev_row, cur_row in row_pairs:
                for column_index in range(1, len(header)):
                    metric = header[column_index]
                    if not metric:
                        continue
                    before = _parse_number_text(prev_row[column_index])
                    after = _parse_number_text(cur_row[column_index])
                    if before is None or after is None:
                        continue
                    if _numbers_close(before, after):
                        continue
                    observations.append(
                        {
                            "round": round_no,
                            "metric": metric,
                            "before": before,
                            "after": after,
                            "path": path,
                            "kind": "markdown_table",
                            "row_before": prev_row[0].strip() if prev_row else "",
                            "row_after": cur_row[0].strip() if cur_row else "",
                        }
                    )
    _ = project_id
    return observations


def collect_report_table_observations(
    project: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    round_map = _round_files(project)
    round_numbers = sorted(round_map)
    observations: list[dict[str, Any]] = []
    diagnostics: dict[str, Any] = {"parse_errors": []}
    for index in range(1, len(round_numbers)):
        previous_round, round_no = round_numbers[index - 1], round_numbers[index]
        prev_files, cur_files = round_map[previous_round], round_map[round_no]
        for path in sorted(
            p for p in set(prev_files) & set(cur_files) if _is_report_markdown(p)
        ):
            observations.extend(
                report_table_observations(
                    str(project["project"]),
                    round_no,
                    path,
                    prev_files[path],
                    cur_files[path],
                )
            )
    return observations, diagnostics


def collect_cross_file_events(
    project: Mapping[str, Any],
    observations: Sequence[Mapping[str, Any]],
) -> list[Event]:
    """Group identical numeric metric changes across at least two files."""

    project_id = str(project["project"])
    grouped: dict[tuple[int, str], list[Mapping[str, Any]]] = defaultdict(list)
    for observation in observations:
        grouped[(int(observation["round"]), str(observation["metric"]))].append(
            observation
        )
    events: list[Event] = []
    for (round_no, metric), items in sorted(grouped.items()):
        ordered = sorted(
            items,
            key=lambda item: (
                float(item["before"]),
                float(item["after"]),
                str(item["path"]),
                str(item.get("kind") or ""),
                str(item.get("row_before") or ""),
                str(item.get("row_after") or ""),
            ),
        )
        clusters: list[dict[str, Any]] = []
        for observation in ordered:
            before = float(observation["before"])
            after = float(observation["after"])
            placed = False
            for cluster in clusters:
                if _numbers_close(before, cluster["before"]) and _numbers_close(
                    after, cluster["after"]
                ):
                    cluster["items"].append(observation)
                    placed = True
                    break
            if not placed:
                clusters.append(
                    {"before": before, "after": after, "items": [observation]}
                )
        for cluster in clusters:
            paths = sorted({str(item["path"]) for item in cluster["items"]})
            if len(paths) < 2:
                continue
            # A report table mirrors a structured result; the relation requires
            # at least one structured results/ file and at least two files.
            if not any(_is_results_path(path) for path in paths):
                continue
            if not all(
                _is_results_path(path) or _is_report_markdown(path) for path in paths
            ):
                continue
            events.append(
                Event(
                    project=project_id,
                    round=round_no,
                    type="cross_file_related",
                    target={"metric": metric, "paths": paths},
                    source="extended.cross_file_observation",
                    evidence={
                        "before": cluster["before"],
                        "after": cluster["after"],
                        "paths": paths,
                        "observations": [
                            {
                                "path": item["path"],
                                "kind": item.get("kind"),
                                "row_before": item.get("row_before"),
                                "row_after": item.get("row_after"),
                            }
                            for item in cluster["items"]
                        ],
                    },
                )
            )
    return events


# ---------------------------------------------------------------------------
# Direct method-lever edits (Python/R literals) and protocol parameters
# ---------------------------------------------------------------------------


class _NotConstant:
    pass


_NOT_CONSTANT = _NotConstant()


def _python_constant(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        value = node.value
        if value is None:
            return ["none", None]
        if isinstance(value, bool):
            return ["bool", value]
        if isinstance(value, (int, float)):
            number = float(value)
            if not math.isfinite(number):
                return _NOT_CONSTANT
            return ["num", number]
        if isinstance(value, str):
            return ["str", value]
        return _NOT_CONSTANT
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        inner = _python_constant(node.operand)
        if inner is not _NOT_CONSTANT and inner[0] == "num":
            return ["num", -inner[1] if isinstance(node.op, ast.USub) else inner[1]]
        return _NOT_CONSTANT
    if isinstance(node, (ast.List, ast.Tuple)):
        values = [_python_constant(item) for item in node.elts]
        if any(value is _NOT_CONSTANT for value in values):
            return _NOT_CONSTANT
        return ["list", values]
    if isinstance(node, ast.Dict):
        pairs = []
        for key_node, value_node in zip(node.keys, node.values):
            if key_node is None:
                return _NOT_CONSTANT
            key = _python_constant(key_node)
            value = _python_constant(value_node)
            if key is _NOT_CONSTANT or value is _NOT_CONSTANT:
                return _NOT_CONSTANT
            pairs.append([key, value])
        return ["dict", pairs]
    return _NOT_CONSTANT


def python_literal_bindings(text: str) -> tuple[dict[str, dict[str, Any]] | None, str | None]:
    """Return module-level constant bindings (identifier -> value) or an error."""

    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return None, f"syntax error at line {exc.lineno}: {exc.msg}"
    bindings: dict[str, dict[str, Any]] = {}
    for node in tree.body:
        targets: list[ast.expr] = []
        value_node: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
            value_node = node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
            value_node = node.value
        else:
            continue
        if value_node is None:
            continue
        canonical = _python_constant(value_node)
        if canonical is _NOT_CONSTANT:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                bindings[target.id] = {
                    "value": canonical,
                    "line": int(getattr(node, "lineno", 0) or 0),
                }
    return bindings, None


def _strip_r_comment(line: str) -> str:
    quote: str | None = None
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote is not None:
            escaped = True
            continue
        if quote is not None:
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            continue
        if char == "#":
            return line[:index]
    return line


def _brace_delta(line: str) -> int:
    quote: str | None = None
    escaped = False
    delta = 0
    for char in line:
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote is not None:
            escaped = True
            continue
        if quote is not None:
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            continue
        if char == "{":
            delta += 1
        elif char == "}":
            delta -= 1
    return delta


def _r_constant(expression: str) -> Any:
    text = expression.strip()
    if not text:
        return _NOT_CONSTANT
    if text in ("TRUE", "T"):
        return ["bool", True]
    if text in ("FALSE", "F"):
        return ["bool", False]
    if text in ("NULL", "NA"):
        return ["none", None] if text == "NULL" else _NOT_CONSTANT
    if _NUMBER_RE.fullmatch(text):
        try:
            number = float(text)
        except ValueError:
            return _NOT_CONSTANT
        return ["num", number] if math.isfinite(number) else _NOT_CONSTANT
    if (text.startswith('"') and text.endswith('"')) or (
        text.startswith("'") and text.endswith("'")
    ):
        try:
            value = ast.literal_eval(text)
        except (SyntaxError, ValueError):
            return _NOT_CONSTANT
        if isinstance(value, str):
            return ["str", value]
        return _NOT_CONSTANT
    if text.startswith("c(") and text.endswith(")"):
        inner = text[2:-1]
        parts: list[str] = []
        depth = 0
        quote: str | None = None
        current: list[str] = []
        for char in inner:
            if quote is not None:
                current.append(char)
                if char == quote:
                    quote = None
                continue
            if char in ("'", '"'):
                quote = char
                current.append(char)
                continue
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            if char == "," and depth == 0:
                parts.append("".join(current))
                current = []
            else:
                current.append(char)
        parts.append("".join(current))
        values = [_r_constant(part) for part in parts if part.strip()]
        if any(value is _NOT_CONSTANT for value in values):
            return _NOT_CONSTANT
        return ["list", values]
    return _NOT_CONSTANT


def r_literal_bindings(text: str) -> dict[str, dict[str, Any]]:
    """Return top-level constant R bindings (identifier -> value)."""

    bindings: dict[str, dict[str, Any]] = {}
    depth = 0
    for index, raw_line in enumerate(text.splitlines(), start=1):
        clean = _strip_r_comment(raw_line)
        if depth == 0:
            match = _R_ASSIGN_RE.match(clean.strip())
            if match:
                name = match.group(1)
                canonical = _r_constant(match.group(2))
                if canonical is not _NOT_CONSTANT:
                    bindings[name] = {"value": canonical, "line": index}
        depth = max(0, depth + _brace_delta(clean))
    return bindings


def _render_canonical(value: Any) -> str:
    if not isinstance(value, list) or len(value) != 2:
        return str(value)
    kind, item = value
    if kind == "num":
        return f"{float(item):g}"
    if kind == "bool":
        return "true" if item else "false"
    if kind == "none":
        return "null"
    if kind == "str":
        return json.dumps(item, ensure_ascii=False)
    if kind == "list":
        return "[" + ", ".join(_render_canonical(element) for element in item) + "]"
    if kind == "dict":
        return "{" + ", ".join(
            f"{_render_canonical(key)}: {_render_canonical(val)}" for key, val in item
        ) + "}"
    return str(item)


def _python_model_variable_names(text: str) -> set[str]:
    try:
        from roundweft.python_static import analyze_python_source

        analysis = analyze_python_source(text)
    except Exception:
        return set()
    names: set[str] = set()
    for model in analysis.get("defined_models") or []:
        if not isinstance(model, Mapping):
            continue
        variable = model.get("variable")
        if isinstance(variable, str) and variable:
            names.add(variable)
        for binding in model.get("bindings") or []:
            if isinstance(binding, str) and binding:
                names.add(binding)
    return names


def protocol_parameters(text: str) -> dict[str, str]:
    """Extract ``key: value`` / ``key = value`` parameters from a protocol doc.

    Fenced code blocks are preferred (the corpus convention); if a document has
    no parameter-like lines inside fences, parameter-like top-level lines are
    used as a fallback.
    """

    fenced: dict[str, str] = {}
    fallback: dict[str, str] = {}
    in_fence = False

    def parse_line(line: str, target: dict[str, str]) -> None:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//", ";")):
            return
        if stripped.startswith(("- ", "* ")):
            stripped = stripped[2:].strip()
        match = _PROTOCOL_PARAM_RE.match(stripped)
        if not match:
            return
        key, value = match.group(1), match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        value = re.sub(r"\s+", " ", value).strip()
        target[key] = value

    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            parse_line(line, fenced)
        else:
            parse_line(line, fallback)
    return fenced or fallback


def collect_method_events(
    project: Mapping[str, Any],
    restored_by_round: Mapping[int, set[str]],
) -> tuple[list[Event], dict[str, Any]]:
    """Find directly edited method/spec levers in code and protocol documents."""

    project_id = str(project["project"])
    round_map = _round_files(project)
    round_numbers = sorted(round_map)
    events: list[Event] = []
    diagnostics: dict[str, Any] = {
        "parse_errors": [],
        "unsupported_code_changes": [],
        "non_literal_binding_changes": [],
    }
    for index in range(1, len(round_numbers)):
        previous_round, round_no = round_numbers[index - 1], round_numbers[index]
        prev_files, cur_files = round_map[previous_round], round_map[round_no]
        restored_paths = restored_by_round.get(round_no, set())
        for path in sorted(set(prev_files) & set(cur_files)):
            previous_text, current_text = prev_files[path], cur_files[path]
            if previous_text == current_text or path in restored_paths:
                continue
            if _is_protocol_path(path):
                prev_params = protocol_parameters(previous_text)
                cur_params = protocol_parameters(current_text)
                for key in sorted(set(prev_params) & set(cur_params)):
                    if prev_params[key] == cur_params[key]:
                        continue
                    events.append(
                        Event(
                            project=project_id,
                            round=round_no,
                            type="method_changed",
                            target={"path": path, "field": key},
                            source="extended.protocol_parameter_change",
                            evidence={
                                "before": prev_params[key],
                                "after": cur_params[key],
                                "mechanism": "protocol_parameter",
                            },
                        )
                    )
                continue
            if not _is_code_path(path):
                continue
            extension = _extension(path)
            if extension in ("py", "pyw"):
                previous_bindings, prev_error = python_literal_bindings(previous_text)
                current_bindings, cur_error = python_literal_bindings(current_text)
                if previous_bindings is None or current_bindings is None:
                    diagnostics["parse_errors"].append(
                        {
                            "round": round_no,
                            "path": path,
                            "error": cur_error or prev_error,
                        }
                    )
                    continue
                excluded_names = _python_model_variable_names(
                    previous_text
                ) | _python_model_variable_names(current_text)
                for name in sorted(set(previous_bindings) & set(current_bindings)):
                    before = previous_bindings[name]["value"]
                    after = current_bindings[name]["value"]
                    if before == after:
                        continue
                    if name in excluded_names or not _looks_like_lever_name(name):
                        diagnostics["non_literal_binding_changes"].append(
                            {
                                "round": round_no,
                                "path": path,
                                "field": name,
                                "reason": "filtered non-lever or model binding",
                            }
                        )
                        continue
                    events.append(
                        Event(
                            project=project_id,
                            round=round_no,
                            type="method_changed",
                            target={"path": path, "field": name},
                            source="extended.python_literal_lever",
                            evidence={
                                "before": _render_canonical(before),
                                "after": _render_canonical(after),
                                "before_line": previous_bindings[name]["line"],
                                "after_line": current_bindings[name]["line"],
                                "mechanism": "direct_literal_binding",
                            },
                        )
                    )
            elif extension in ("r", "rmd", "qmd"):
                previous_bindings = r_literal_bindings(previous_text)
                current_bindings = r_literal_bindings(current_text)
                for name in sorted(set(previous_bindings) & set(current_bindings)):
                    before = previous_bindings[name]["value"]
                    after = current_bindings[name]["value"]
                    if before == after:
                        continue
                    if not _looks_like_lever_name(name):
                        diagnostics["non_literal_binding_changes"].append(
                            {
                                "round": round_no,
                                "path": path,
                                "field": name,
                                "reason": "filtered non-lever binding",
                            }
                        )
                        continue
                    events.append(
                        Event(
                            project=project_id,
                            round=round_no,
                            type="method_changed",
                            target={"path": path, "field": name},
                            source="extended.r_literal_lever",
                            evidence={
                                "before": _render_canonical(before),
                                "after": _render_canonical(after),
                                "before_line": previous_bindings[name]["line"],
                                "after_line": current_bindings[name]["line"],
                                "mechanism": "direct_literal_binding",
                            },
                        )
                    )
            else:
                diagnostics["unsupported_code_changes"].append(
                    {"round": round_no, "path": path, "extension": extension}
                )
    return events, diagnostics


# ---------------------------------------------------------------------------
# Model events from python_static adjacent-round analysis
# ---------------------------------------------------------------------------


def _canonical_call_name(value: Any) -> str:
    text = str(value or "").strip().casefold()
    if not text:
        return ""
    if text in {"fit", "train", "fit_transform", "partial_fit"}:
        return "fit"
    if text in {
        "predict",
        "predict_proba",
        "predict_log_proba",
        "decision_function",
        "score",
        "evaluate",
        "predictions",
    }:
        return "predict"
    if text.startswith("predict"):
        return "predict"
    if text.startswith("fit"):
        return "fit"
    return ""


def _param_signature(params: Mapping[str, Any]) -> str:
    return json.dumps(
        _json_safe(dict(params)), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )


def python_model_events(
    previous_text: str,
    current_text: str,
    *,
    project_id: str,
    round_no: int,
    path: str,
    source: str,
) -> tuple[list[Event], dict[str, Any]]:
    """Compare two Python sources with ``roundweft.python_static``.

    Mechanism precedence follows the README: a changed estimator class bound to
    a model variable is ``model_replaced`` (including through aliases); a fit or
    predict call whose receiver still resolves to that same replaced model is a
    consequence of the replacement, not a separate call change.  Calls whose
    receiver/class relation changes to another class are ``model_call_changed``.
    Unresolved/dynamic constructs are not guessed into events.
    """

    diagnostics: dict[str, Any] = {
        "ok": True,
        "unresolved": [],
        "uncertainties": [],
        "skipped": [],
    }
    try:
        from roundweft.python_static import analyze_python_source
    except Exception as exc:  # pragma: no cover - core import failure
        diagnostics["ok"] = False
        diagnostics["unresolved"].append(f"python_static import failed: {exc}")
        return [], diagnostics

    try:
        previous = analyze_python_source(previous_text, path=path)
        current = analyze_python_source(current_text, path=path)
    except Exception as exc:  # pragma: no cover - defensive
        diagnostics["ok"] = False
        diagnostics["unresolved"].append(f"python_static raised {type(exc).__name__}: {exc}")
        return [], diagnostics

    if not previous.get("ok") or not current.get("ok"):
        diagnostics["ok"] = False
        diagnostics["unresolved"].append(
            {
                "previous_ok": bool(previous.get("ok")),
                "current_ok": bool(current.get("ok")),
                "previous_error": previous.get("syntax_error") or previous.get("error"),
                "current_error": current.get("syntax_error") or current.get("error"),
            }
        )
        return [], diagnostics

    for label, analysis in (("previous", previous), ("current", current)):
        for item in analysis.get("unresolved") or []:
            diagnostics["unresolved"].append({"side": label, "item": item})
        for item in analysis.get("uncertainties") or []:
            diagnostics["uncertainties"].append({"side": label, "item": item})

    events: list[Event] = []

    def model_key(model: Mapping[str, Any]) -> tuple[str, str]:
        variable = str(model.get("variable") or "")
        if not variable:
            bindings = [str(item) for item in model.get("bindings") or [] if str(item)]
            variable = bindings[0] if bindings else f"id:{model.get('id')}"
        return (str(model.get("scope") or ""), variable)

    def defined_models(analysis: Mapping[str, Any]) -> dict[tuple[str, str], Mapping[str, Any]]:
        result: dict[tuple[str, str], Mapping[str, Any]] = {}
        for model in analysis.get("defined_models") or []:
            if isinstance(model, Mapping):
                result[model_key(model)] = model
        return result

    previous_models = defined_models(previous)
    current_models = defined_models(current)
    replacements: list[dict[str, Any]] = []
    for key in sorted(set(previous_models) & set(current_models)):
        previous_model = previous_models[key]
        current_model = current_models[key]
        previous_class = str(previous_model.get("class") or "")
        current_class = str(current_model.get("class") or "")
        if not previous_class or not current_class:
            diagnostics["skipped"].append(
                {"mechanism": "model_binding", "variable": key[1], "reason": "unknown class"}
            )
            continue
        if previous_class != current_class:
            event = Event(
                project=project_id,
                round=round_no,
                type="model_replaced",
                target={"path": path, "model": current_class},
                source=source,
                evidence={
                    "previous_model": previous_class,
                    "previous_qualified_name": previous_model.get("qualified_name"),
                    "qualified_name": current_model.get("qualified_name"),
                    "variable": current_model.get("variable"),
                    "bindings": list(current_model.get("bindings") or []),
                    "locator": current_model.get("locator"),
                    "mechanism": "defined_model_class_changed",
                    "execution_confirmed": False,
                },
            )
            events.append(event)
            replacements.append(
                {
                    "previous_class": previous_class,
                    "current_class": current_class,
                    "key": key,
                }
            )
        else:
            previous_params = previous_model.get("params") or {}
            current_params = current_model.get("params") or {}
            if not isinstance(previous_params, Mapping) or not isinstance(
                current_params, Mapping
            ):
                continue
            changed_params: list[dict[str, Any]] = []
            for param in sorted(set(previous_params) | set(current_params)):
                if param in previous_params and param in current_params:
                    if _param_signature({param: previous_params[param]}) == _param_signature(
                        {param: current_params[param]}
                    ):
                        continue
                changed_params.append(
                    {
                        "parameter": param,
                        "before": _json_safe(previous_params.get(param)),
                        "after": _json_safe(current_params.get(param)),
                    }
                )
            if changed_params:
                events.append(
                    Event(
                        project=project_id,
                        round=round_no,
                        type="model_definition_changed",
                        target={"path": path, "model": current_class},
                        source=source,
                        evidence={
                            "variable": current_model.get("variable"),
                            "bindings": list(current_model.get("bindings") or []),
                            "locator": current_model.get("locator"),
                            "changed_params": changed_params,
                            "dynamic": bool(current_model.get("dynamic")),
                            "mechanism": "same_class_constructor_params_changed",
                            "execution_confirmed": False,
                        },
                    )
                )

    def call_records(analysis: Mapping[str, Any]) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for key, canonical in (("training_calls", "fit"), ("prediction_calls", "predict")):
            by_scope: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
            for call in analysis.get(key) or []:
                if isinstance(call, Mapping):
                    by_scope[str(call.get("scope") or "")].append(call)
            for scope in sorted(by_scope):
                ordered = sorted(
                    by_scope[scope],
                    key=lambda item: (
                        int(item.get("line") or 0),
                        str(item.get("method") or ""),
                        str(item.get("receiver") or ""),
                    ),
                )
                for ordinal, call in enumerate(ordered):
                    records.append(
                        {
                            "kind": canonical,
                            "scope": scope,
                            "ordinal": ordinal,
                            "receiver": str(call.get("receiver") or ""),
                            "method": str(call.get("method") or ""),
                            "class": str(call.get("class") or ""),
                            "variable": str(
                                call.get("model_variable") or call.get("variable") or ""
                            ),
                            "line": call.get("line"),
                            "locator": call.get("locator") or call.get("call_site_locator"),
                            "resolution": call.get("resolution"),
                        }
                    )
        return records

    previous_calls = {
        (record["kind"], record["scope"], record["ordinal"]): record
        for record in call_records(previous)
    }
    current_calls = {
        (record["kind"], record["scope"], record["ordinal"]): record
        for record in call_records(current)
    }
    replacement_pairs = {
        (item["previous_class"], item["current_class"]) for item in replacements
    }
    replaced_variables = {item["key"][1] for item in replacements if item["key"][1]}
    for call_key in sorted(current_calls):
        current_call = current_calls[call_key]
        previous_call = previous_calls.get(call_key)
        if previous_call is None:
            diagnostics["skipped"].append(
                {
                    "mechanism": "model_call",
                    "call": current_call["kind"],
                    "reason": "call added or not comparable",
                }
            )
            continue
        previous_class = previous_call["class"]
        current_class = current_call["class"]
        if not previous_class or not current_class:
            diagnostics["skipped"].append(
                {
                    "mechanism": "model_call",
                    "call": current_call["kind"],
                    "reason": "unresolved model class",
                }
            )
            continue
        if previous_class == current_class:
            continue
        receiver_changed = previous_call["receiver"] != current_call["receiver"]
        if not receiver_changed and (
            (previous_class, current_class) in replacement_pairs
            or current_call["variable"] in replaced_variables
        ):
            # The call receiver is unchanged; its resolved class changed only
            # because the bound primary/alias model was replaced.  Replacement
            # takes precedence over a separate call-change label.
            continue
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type="model_call_changed",
                target={
                    "path": path,
                    "call": current_call["kind"],
                    "model": current_class,
                },
                source=source,
                evidence={
                    "previous_model": previous_class,
                    "previous_receiver": previous_call["receiver"],
                    "receiver": current_call["receiver"],
                    "method": current_call["method"],
                    "previous_method": previous_call["method"],
                    "locator": current_call["locator"],
                    "resolution": current_call["resolution"],
                    "mechanism": "same_call_site_receiver_or_class_changed",
                    "execution_confirmed": False,
                },
            )
        )

    events.sort(key=lambda event: (event.type, event.target.get("line", 0), json.dumps(event.target, sort_keys=True)))
    return events, diagnostics


def collect_model_events(
    project: Mapping[str, Any],
    restored_by_round: Mapping[int, set[str]],
) -> tuple[list[Event], dict[str, Any]]:
    """Compare changed Python sources between adjacent rounds."""

    project_id = str(project["project"])
    round_map = _round_files(project)
    round_numbers = sorted(round_map)
    events: list[Event] = []
    diagnostics: dict[str, Any] = {"files": {}}
    for index in range(1, len(round_numbers)):
        previous_round, round_no = round_numbers[index - 1], round_numbers[index]
        prev_files, cur_files = round_map[previous_round], round_map[round_no]
        restored_paths = restored_by_round.get(round_no, set())
        for path in sorted(
            p
            for p in set(prev_files) & set(cur_files)
            if _extension(p) in ("py", "pyw")
        ):
            if prev_files[path] == cur_files[path] or path in restored_paths:
                continue
            file_events, file_diagnostics = python_model_events(
                prev_files[path],
                cur_files[path],
                project_id=project_id,
                round_no=round_no,
                path=path,
                source="extended.python_static",
            )
            events.extend(file_events)
            diagnostics["files"][f"{round_no:02d}:{path}"] = file_diagnostics
    return events, diagnostics


# ---------------------------------------------------------------------------
# Claims and open-question persistence
# ---------------------------------------------------------------------------


def _normalize_statement(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def claims_changes(
    project_id: str,
    round_no: int,
    previous_text: str,
    current_text: str,
    path: str,
) -> tuple[list[Event], dict[str, Any]]:
    diagnostics: dict[str, Any] = {"skipped": []}
    try:
        previous = json.loads(previous_text.lstrip("\ufeff"))
        current = json.loads(current_text.lstrip("\ufeff"))
    except json.JSONDecodeError as exc:
        diagnostics["skipped"].append(f"json parse error: {exc}")
        return [], diagnostics
    if not isinstance(previous, Mapping) or not isinstance(current, Mapping):
        diagnostics["skipped"].append("claims root is not an object")
        return [], diagnostics
    previous_claims = previous.get("claims")
    current_claims = current.get("claims")
    if not isinstance(previous_claims, list) or not isinstance(current_claims, list):
        diagnostics["skipped"].append("claims must be lists")
        return [], diagnostics

    def index(claims: list[Any]) -> dict[str, Mapping[str, Any]]:
        result: dict[str, Mapping[str, Any]] = {}
        for claim in claims:
            if not isinstance(claim, Mapping):
                continue
            identifier = claim.get("claim_id", claim.get("id"))
            if identifier is None or str(identifier).strip() == "":
                continue
            result[str(identifier).strip()] = claim
        return result

    prev_by_id = index(previous_claims)
    cur_by_id = index(current_claims)
    events: list[Event] = []
    for claim_id in sorted(set(prev_by_id) & set(cur_by_id)):
        before = prev_by_id[claim_id]
        after = cur_by_id[claim_id]
        before_status = str(before.get("status") or "").strip()
        after_status = str(after.get("status") or "").strip()
        before_statement = _normalize_statement(before.get("statement"))
        after_statement = _normalize_statement(after.get("statement"))
        if before_status == after_status and before_statement == after_statement:
            continue
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type="conclusion_changed",
                target={"path": path, "claim": claim_id},
                source="extended.claims_status_or_statement",
                evidence={
                    "status_before": before_status,
                    "status_after": after_status,
                    "statement_before": before_statement,
                    "statement_after": after_statement,
                },
            )
        )
    for claim_id in sorted(set(prev_by_id) ^ set(cur_by_id)):
        diagnostics["skipped"].append(
            {
                "claim": claim_id,
                "reason": "claim added or removed; contract labels status/statement changes only",
            }
        )
    return events, diagnostics


def collect_claim_events(
    project: Mapping[str, Any],
) -> tuple[list[Event], dict[str, Any]]:
    project_id = str(project["project"])
    round_map = _round_files(project)
    round_numbers = sorted(round_map)
    events: list[Event] = []
    diagnostics: dict[str, Any] = {"rounds": {}}
    path = "report/claims.json"
    for index in range(1, len(round_numbers)):
        previous_round, round_no = round_numbers[index - 1], round_numbers[index]
        prev_files, cur_files = round_map[previous_round], round_map[round_no]
        if path not in prev_files or path not in cur_files:
            continue
        if prev_files[path] == cur_files[path]:
            continue
        round_events, round_diag = claims_changes(
            project_id,
            round_no,
            prev_files[path],
            cur_files[path],
            path,
        )
        events.extend(round_events)
        if round_diag.get("skipped"):
            diagnostics["rounds"][f"{round_no:02d}"] = round_diag
    return events, diagnostics


def _notes_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _added_notes(previous_notes: Sequence[str], current_notes: Sequence[str]) -> list[str]:
    remaining = list(previous_notes)
    added: list[str] = []
    for note in current_notes:
        if note in remaining:
            remaining.remove(note)
        else:
            added.append(note)
    return added


def question_persistence_events(
    project_id: str,
    round_no: int,
    previous_text: str,
    current_text: str,
) -> tuple[list[Event], dict[str, Any]]:
    diagnostics: dict[str, Any] = {"skipped": []}
    try:
        previous = json.loads(previous_text.lstrip("\ufeff"))
        current = json.loads(current_text.lstrip("\ufeff"))
    except json.JSONDecodeError as exc:
        diagnostics["skipped"].append(f"json parse error: {exc}")
        return [], diagnostics
    if not isinstance(previous, Mapping) or not isinstance(current, Mapping):
        diagnostics["skipped"].append("questions root is not an object")
        return [], diagnostics
    previous_questions = previous.get("questions")
    current_questions = current.get("questions")
    if not isinstance(previous_questions, list) or not isinstance(current_questions, list):
        diagnostics["skipped"].append("questions must be lists")
        return [], diagnostics

    def index(questions: list[Any]) -> dict[str, Mapping[str, Any]]:
        result: dict[str, Mapping[str, Any]] = {}
        for question in questions:
            if not isinstance(question, Mapping):
                continue
            identifier = question.get("question_id", question.get("id"))
            if identifier is None or str(identifier).strip() == "":
                continue
            result[str(identifier).strip()] = question
        return result

    prev_by_id = index(previous_questions)
    cur_by_id = index(current_questions)
    events: list[Event] = []
    for question_id in sorted(set(prev_by_id) & set(cur_by_id)):
        before = prev_by_id[question_id]
        after = cur_by_id[question_id]
        before_status = str(before.get("status") or "").strip().casefold()
        after_status = str(after.get("status") or "").strip().casefold()
        if before_status != "open" or after_status != "open":
            continue
        if str(after.get("resolution") or "").strip():
            continue
        added = _added_notes(_notes_list(before.get("notes")), _notes_list(after.get("notes")))
        if not added:
            continue
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type="question_persistent",
                target={"question": question_id},
                source="extended.question_open_with_unresolved_note",
                evidence={
                    "status_before": before_status,
                    "status_after": after_status,
                    "added_notes": added,
                    "previous_note_count": len(_notes_list(before.get("notes"))),
                    "note_count": len(_notes_list(after.get("notes"))),
                },
            )
        )
    return events, diagnostics


def collect_question_events(
    project: Mapping[str, Any],
) -> tuple[list[Event], dict[str, Any]]:
    project_id = str(project["project"])
    round_map = _round_files(project)
    round_numbers = sorted(round_map)
    events: list[Event] = []
    diagnostics: dict[str, Any] = {"rounds": {}}
    path = "notes/questions.json"
    for index in range(1, len(round_numbers)):
        previous_round, round_no = round_numbers[index - 1], round_numbers[index]
        prev_files, cur_files = round_map[previous_round], round_map[round_no]
        if path not in prev_files or path not in cur_files:
            continue
        if prev_files[path] == cur_files[path]:
            continue
        round_events, round_diag = question_persistence_events(
            project_id,
            round_no,
            prev_files[path],
            cur_files[path],
        )
        events.extend(round_events)
        if round_diag.get("skipped"):
            diagnostics["rounds"][f"{round_no:02d}"] = round_diag
    return events, diagnostics


# ---------------------------------------------------------------------------
# Core-mode collector: round_history + python_static
# ---------------------------------------------------------------------------


def _core_row_key(event: Mapping[str, Any], previous_text: str | None) -> str:
    """Map a Roundweft formatted row key back to the CSV first-column value."""

    locator = str(event.get("locator") or event.get("before_locator") or "")
    match = re.fullmatch(r"row=(\d+)", locator.strip())
    if match and previous_text is not None:
        line_no = int(match.group(1))
        lines = previous_text.splitlines()
        if 2 <= line_no <= len(lines):
            try:
                row = next(csv.reader([lines[line_no - 1]]))
            except (csv.Error, StopIteration):
                row = []
            if row and str(row[0]).strip():
                return str(row[0]).strip()
    row_key = str(event.get("row_key") or "").strip()
    if not row_key:
        return ""
    first_part = row_key.split("; ", 1)[0]
    if "=" in first_part:
        return first_part.split("=", 1)[1].strip()
    return row_key


def _core_model_events_from_changes(
    project_id: str,
    round_no: int,
    changes: Iterable[Mapping[str, Any]],
    restored_paths: set[str],
) -> tuple[list[Event], dict[str, int]]:
    events: list[Event] = []
    skipped: dict[str, int] = Counter()
    for change in changes:
        if not isinstance(change, Mapping):
            skipped["non_mapping"] += 1
            continue
        event_type = str(change.get("type") or "").strip()
        path = _normalize_path(change.get("path") or "")
        if event_type in {"model_added", "model_removed"}:
            skipped[event_type] += 1
            continue
        if event_type not in {
            "model_definition_changed",
            "model_replaced",
            "model_call_changed",
        }:
            skipped[event_type or "unknown"] += 1
            continue
        if not path:
            skipped["missing_path"] += 1
            continue
        if path in restored_paths:
            skipped["restored_file_suppressed"] += 1
            continue
        model = str(change.get("model") or change.get("class") or "").strip()
        if not model:
            skipped["missing_model"] += 1
            continue
        if event_type == "model_call_changed":
            call = _canonical_call_name(
                change.get("call") or change.get("method") or change.get("kind")
            )
            if not call:
                skipped["missing_call"] += 1
                continue
            target = {"path": path, "call": call, "model": model}
        else:
            target = {"path": path, "model": model}
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type=event_type,
                target=target,
                source="core.round_history.model_changes",
                evidence={
                    "previous_model": change.get("previous_model"),
                    "variable": change.get("variable"),
                    "call": change.get("call"),
                    "method": change.get("method"),
                    "locator": change.get("locator"),
                    "changed_params": change.get("changed_params"),
                    "basis": change.get("basis"),
                    "certainty": change.get("certainty"),
                    "execution_confirmed": False,
                },
            )
        )
    return events, dict(skipped)


def _core_specification_method_events(
    project_id: str,
    round_no: int,
    changes: Iterable[Mapping[str, Any]],
    restored_paths: set[str],
) -> tuple[list[Event], dict[str, int]]:
    events: list[Event] = []
    skipped: dict[str, int] = Counter()
    for change in changes:
        if not isinstance(change, Mapping):
            skipped["non_mapping"] += 1
            continue
        kind = str(change.get("kind") or "").strip()
        path = _normalize_path(
            change.get("path") or change.get("after_path") or change.get("before_path") or ""
        )
        if path in restored_paths:
            skipped["restored_file_suppressed"] += 1
            continue
        if change.get("before") is None or change.get("after") is None:
            # A one-sided signal is often a line-based scanner artefact (for
            # example a call reformatted across lines).  The README target is a
            # directly edited lever, so require evidence on both sides.
            skipped["unmatched_before_after"] += 1
            continue
        if kind not in {"python_features", "numeric_parameter"}:
            skipped[f"kind_{kind or 'unknown'}"] += 1
            continue
        family = str(change.get("family") or "").strip()
        if not family or not _IDENTIFIER_RE.fullmatch(family):
            skipped["non_identifier_family"] += 1
            continue
        if family.casefold() == "condition" or not _looks_like_lever_name(family):
            skipped["non_lever_family"] += 1
            continue
        commands = [
            str(change.get("command_after") or ""),
            str(change.get("command_before") or ""),
        ]
        if not any(_line_assigns_name(command, family) for command in commands):
            skipped["family_not_lhs_identifier"] += 1
            continue
        if not path:
            skipped["missing_path"] += 1
            continue
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type="method_changed",
                target={"path": path, "field": family},
                source="core.round_history.specification_changes",
                evidence={
                    "kind": kind,
                    "family": family,
                    "before": change.get("before"),
                    "after": change.get("after"),
                    "added": change.get("added"),
                    "removed": change.get("removed"),
                    "before_locator": change.get("before_locator"),
                    "after_locator": change.get("after_locator"),
                    "mechanism": "directly_edited_code_identifier",
                },
            )
        )
    return events, dict(skipped)


def _core_method_change_events(
    project_id: str,
    round_no: int,
    changes: Iterable[Mapping[str, Any]],
    restored_paths: set[str],
) -> tuple[list[Event], dict[str, int]]:
    events: list[Event] = []
    skipped: dict[str, int] = Counter()
    for change in changes:
        if not isinstance(change, Mapping):
            skipped["non_mapping"] += 1
            continue
        path = _normalize_path(
            change.get("path") or change.get("after_path") or change.get("before_path") or ""
        )
        if path in restored_paths:
            skipped["restored_file_suppressed"] += 1
            continue
        field = str(change.get("field") or "").strip()
        if not path or not field or not _IDENTIFIER_RE.fullmatch(field):
            # Core method signals usually name method families (e.g. OLS ->
            # IV/2SLS) rather than a directly edited identifier; only map them
            # when the core entry explicitly exposes a canonical field.
            skipped["missing_direct_field"] += 1
            continue
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type="method_changed",
                target={"path": path, "field": field},
                source="core.round_history.method_changes",
                evidence={
                    "before": change.get("before"),
                    "after": change.get("after"),
                    "command_before": change.get("command_before"),
                    "command_after": change.get("command_after"),
                    "before_locator": change.get("before_locator"),
                    "after_locator": change.get("after_locator"),
                },
            )
        )
    return events, dict(skipped)


def _core_related_events(
    project_id: str,
    history: Mapping[str, Any],
    round_map: Mapping[int, Mapping[str, str]],
) -> tuple[list[Event], dict[str, int]]:
    events: list[Event] = []
    skipped: dict[str, int] = Counter()
    groups: list[Mapping[str, Any]] = []
    top = history.get("related_results")
    if isinstance(top, Mapping) and isinstance(top.get("groups"), list):
        groups.extend(group for group in top["groups"] if isinstance(group, Mapping))
    else:
        for item in history.get("rounds") or []:
            if not isinstance(item, Mapping):
                continue
            for group in item.get("related_result_groups") or []:
                if isinstance(group, Mapping):
                    merged = dict(group)
                    merged.setdefault("round_id", item.get("id"))
                    groups.append(merged)
    for group in groups:
        try:
            round_no = int(str(group.get("round_id") or "").strip())
        except ValueError:
            skipped["invalid_round"] += 1
            continue
        if round_no < 2:
            skipped["baseline_round"] += 1
            continue
        prev_files = round_map.get(round_no - 1)
        cur_files = round_map.get(round_no)
        if prev_files is None or cur_files is None:
            skipped["missing_round"] += 1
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
        before = _finite_number(group.get("before"))
        after = _finite_number(group.get("after"))
        if not metric or len(paths) < 2 or before is None or after is None:
            skipped["invalid_group"] += 1
            continue
        if _numbers_close(before, after):
            skipped["unchanged_value_group"] += 1
            continue
        if any(path not in prev_files or path not in cur_files for path in paths):
            skipped["added_or_deleted_file"] += 1
            continue
        if not any(_is_results_path(path) for path in paths):
            skipped["no_structured_result_path"] += 1
            continue
        if not all(
            _is_results_path(path) or _is_report_markdown(path) for path in paths
        ):
            skipped["out_of_scope_path"] += 1
            continue
        events.append(
            Event(
                project=project_id,
                round=round_no,
                type="cross_file_related",
                target={"metric": metric, "paths": paths},
                source="core.round_history.related_results",
                evidence={
                    "before": before,
                    "after": after,
                    "candidate": True,
                    "basis": ["same_metric", "same_before_after"],
                    "long_format": bool(group.get("long_format")),
                },
            )
        )
    return events, dict(skipped)


def build_core_history(
    project: Mapping[str, Any], work_root: str | Path
) -> dict[str, Any]:
    try:
        from roundweft.round_history import build_round_history
    except Exception as exc:  # pragma: no cover - core import failure
        raise PredictorError(f"cannot import roundweft.round_history: {exc}") from exc
    project_id = str(project["project"])
    rounds = project["rounds"]
    round_ids = [f"{int(entry['round']):02d}" for entry in rounds]
    root = Path(work_root).resolve() / project_id
    round_evidence = {
        "rounds": {
            round_id: {
                "available": True,
                "files_root": str((root / f"round_{round_id}").resolve()),
            }
            for round_id in round_ids
        }
    }
    audit = {
        "project": {"id": project_id, "title": str(project.get("title") or project_id)},
        "envelope": {
            "id": f"heldout-{project_id}",
            "version": 1,
            "round_ids": round_ids,
        },
        "claims": [],
        "threads": [],
        "rounds": [
            {
                "id": round_id,
                "title": f"Round {round_id}",
                "summary": "",
                "claim_changes": [],
            }
            for round_id in round_ids
        ],
    }
    try:
        history = build_round_history(
            audit=audit,
            round_evidence=round_evidence,
            observations=None,
        )
    except Exception as exc:
        raise PredictorError(
            f"roundweft.round_history.build_round_history failed for {project_id}: "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    if not isinstance(history, Mapping):
        raise PredictorError("build_round_history returned a non-mapping result")
    return dict(history)


def _core_lifecycle_event_to_readme(
    project_id: str,
    round_no: int,
    event: Mapping[str, Any],
    prev_files: Mapping[str, str],
    cur_files: Mapping[str, str],
) -> tuple[Event | None, str | None]:
    path = _normalize_path(event.get("path") or "")
    if not path:
        return None, "missing_path"
    event_type = str(event.get("type") or "").strip().casefold()
    source = str(event.get("source") or "").strip().casefold()
    prev_present = path in prev_files
    cur_present = path in cur_files

    if event_type == "file_deleted":
        if cur_present:
            return None, "file_deleted_but_present"
        return (
            Event(
                project=project_id,
                round=round_no,
                type="file_deleted",
                target={"path": path},
                source="core.round_history.result_lifecycle",
                evidence={"core_type": event_type, "core_source": source},
            ),
            None,
        )

    if event_type in {"row_deleted", "column_deleted"}:
        if not (prev_present and cur_present):
            return None, "deletion_event_for_added_or_deleted_file"
        if _extension(path) != "csv":
            return None, "row_or_column_event_on_non_csv"
        if event_type == "row_deleted":
            row_key = _core_row_key(event, prev_files.get(path))
            if not row_key:
                return None, "row_key_unresolved"
            return (
                Event(
                    project=project_id,
                    round=round_no,
                    type="row_deleted",
                    target={"path": path, "row_key": row_key},
                    source="core.round_history.result_lifecycle",
                    evidence={
                        "core_row_key": event.get("row_key"),
                        "key_columns": event.get("key_columns"),
                        "locator": event.get("locator"),
                        "core_source": source,
                    },
                ),
                None,
            )
        column = str(event.get("column") or event.get("field") or "").strip()
        if not column:
            return None, "column_missing"
        return (
            Event(
                project=project_id,
                round=round_no,
                type="column_deleted",
                target={"path": path, "column": column},
                source="core.round_history.result_lifecycle",
                evidence={
                    "core_source": source,
                    "locator": event.get("locator"),
                },
            ),
            None,
        )

    numeric_map = {
        "numeric_added": "numeric_added",
        "numeric_modified": "numeric_modified",
        "numeric_removed": "numeric_became_empty",
        "numeric_from_empty": "numeric_from_empty",
        "historical_result_restored": "historical_result_restored",
    }
    if event_type in numeric_map:
        # README numeric lifecycle is scoped to structured result files under
        # results/ present in both adjacent snapshots.  Core's numeric events on
        # data/ tables (including row/column deletion expansions) are filtered.
        if not _is_results_path(path):
            return None, "numeric_event_not_under_results"
        if not (prev_present and cur_present):
            return None, "numeric_event_file_not_present_both"
        if source and source not in {"matched_cell", "from_non_numeric"}:
            return None, f"numeric_event_source_{source}"
        field = str(event.get("field") or "").strip()
        if not field:
            return None, "numeric_event_missing_field"
        return (
            Event(
                project=project_id,
                round=round_no,
                type=numeric_map[event_type],
                target={"path": path, "field": field},
                source="core.round_history.result_lifecycle",
                evidence={
                    "core_type": event_type,
                    "core_source": source,
                    "before": event.get("before"),
                    "after": event.get("after"),
                    "before_state": event.get("before_state"),
                    "after_state": event.get("after_state"),
                    "locator": event.get("locator"),
                },
            ),
            None,
        )
    return None, f"lifecycle_type_{event_type or 'unknown'}"


def collect_core_events(
    project: Mapping[str, Any],
    work_root: str | Path,
    round_map: Mapping[int, Mapping[str, str]],
) -> tuple[list[Event], dict[str, Any]]:
    """Collect events using only visible Roundweft core capabilities."""

    project_id = str(project["project"])
    history = build_core_history(project, work_root)
    diagnostics: dict[str, Any] = {
        "rounds": {},
        "skipped": Counter(),
        "restored_files": [],
        "model_fallback_used": False,
    }
    events: list[Event] = []
    history_rounds: dict[int, Mapping[str, Any]] = {}
    for item in history.get("rounds") or []:
        if not isinstance(item, Mapping):
            continue
        try:
            round_no = int(str(item.get("id") or "").strip())
        except ValueError:
            continue
        history_rounds[round_no] = item

    # Restored files: byte-for-byte restorations to an earlier round.
    restored_entries: list[dict[str, Any]] = []
    seen_restored: set[tuple[int, str, str]] = set()

    def register_restored(item: Mapping[str, Any]) -> None:
        try:
            round_no = int(str(item.get("round_id") or "").strip())
        except ValueError:
            return
        path = _normalize_path(item.get("path") or "")
        if not path:
            return
        kind = str(item.get("kind") or item.get("category") or _restoration_kind(path)).strip()
        if kind not in {"code", "protocol"}:
            kind = _restoration_kind(path)
        if not kind:
            return
        key = (round_no, path, kind)
        if key in seen_restored:
            return
        seen_restored.add(key)
        restored_entries.append({"round": round_no, "path": path, "kind": kind, "item": dict(item)})

    for item in history.get("restored_files") or []:
        if isinstance(item, Mapping):
            register_restored(item)
    for round_no, round_item in history_rounds.items():
        for item in round_item.get("restored_files") or []:
            if isinstance(item, Mapping):
                merged = dict(item)
                merged.setdefault("round_id", round_item.get("id") or f"{round_no:02d}")
                register_restored(merged)

    restored_paths_by_round: dict[int, set[str]] = defaultdict(set)
    for entry in sorted(restored_entries, key=lambda item: (item["round"], item["path"])):
        round_no = entry["round"]
        if round_no < 2:
            continue
        path = entry["path"]
        restored_paths_by_round[round_no].add(path)
        event_type = "protocol_restored" if entry["kind"] == "protocol" else "rollback_candidate"
        item = entry["item"]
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
                    "kind": entry["kind"],
                    "sha256": item.get("sha256"),
                    "previous_sha256": item.get("previous_sha256"),
                    "target_round_id": item.get("target_round_id"),
                    "matching_round_ids": matching,
                    "locator": item.get("locator") or "whole file",
                },
            )
        )
        diagnostics["restored_files"].append(
            {"round": round_no, "path": path, "kind": entry["kind"]}
        )

    # Result lifecycle events (top-level list when available, else per round).
    lifecycle_events: list[Mapping[str, Any]] = []
    top_lifecycle = history.get("result_lifecycle")
    if isinstance(top_lifecycle, Mapping) and isinstance(top_lifecycle.get("events"), list):
        lifecycle_events.extend(
            event for event in top_lifecycle["events"] if isinstance(event, Mapping)
        )
    else:
        for round_no, round_item in sorted(history_rounds.items()):
            round_lifecycle = round_item.get("result_lifecycle")
            if not isinstance(round_lifecycle, Mapping):
                continue
            for event in round_lifecycle.get("events") or []:
                if isinstance(event, Mapping):
                    merged = dict(event)
                    merged.setdefault("round_id", f"{round_no:02d}")
                    lifecycle_events.append(merged)
    for event in lifecycle_events:
        try:
            round_no = int(str(event.get("round_id") or event.get("round") or "").strip())
        except ValueError:
            diagnostics["skipped"]["lifecycle_invalid_round"] += 1
            continue
        if round_no < 2:
            diagnostics["skipped"]["lifecycle_baseline_round"] += 1
            continue
        prev_files = round_map.get(round_no - 1)
        cur_files = round_map.get(round_no)
        if prev_files is None or cur_files is None:
            diagnostics["skipped"]["lifecycle_missing_round_snapshot"] += 1
            continue
        mapped, reason = _core_lifecycle_event_to_readme(
            project_id, round_no, event, prev_files, cur_files
        )
        if mapped is not None:
            events.append(mapped)
        else:
            diagnostics["skipped"][f"lifecycle_{reason or 'unmapped'}"] += 1

    # Removed files (any file type; tables may also be reported by lifecycle).
    for round_no, round_item in sorted(history_rounds.items()):
        if round_no < 2:
            continue
        prev_files = round_map.get(round_no - 1)
        cur_files = round_map.get(round_no)
        if prev_files is None or cur_files is None:
            continue
        for raw_path in round_item.get("files_removed") or []:
            path = _normalize_path(raw_path)
            if not path:
                continue
            if path in prev_files and path not in cur_files:
                events.append(
                    Event(
                        project=project_id,
                        round=round_no,
                        type="file_deleted",
                        target={"path": path},
                        source="core.round_history.files_removed",
                    )
                )

    # Model events: use the integrated round_history result; if the running
    # core does not expose model_changes, fall back to python_static directly.
    for round_no, round_item in sorted(history_rounds.items()):
        if round_no < 2:
            continue
        prev_files = round_map.get(round_no - 1)
        cur_files = round_map.get(round_no)
        if prev_files is None or cur_files is None:
            continue
        restored_paths = restored_paths_by_round.get(round_no, set())
        if "model_changes" in round_item:
            mapped, skipped = _core_model_events_from_changes(
                project_id,
                round_no,
                round_item.get("model_changes") or [],
                restored_paths,
            )
            events.extend(mapped)
            for key, count in skipped.items():
                diagnostics["skipped"][f"model_{key}"] += count
        else:
            diagnostics["model_fallback_used"] = True
            for path in sorted(
                p
                for p in set(prev_files) & set(cur_files)
                if _extension(p) in ("py", "pyw")
            ):
                if prev_files[path] == cur_files[path] or path in restored_paths:
                    continue
                fallback_events, _ = python_model_events(
                    prev_files[path],
                    cur_files[path],
                    project_id=project_id,
                    round_no=round_no,
                    path=path,
                    source="core.python_static",
                )
                events.extend(fallback_events)

    # Method/spec events from core's code specification and method scans.
    for round_no, round_item in sorted(history_rounds.items()):
        if round_no < 2:
            continue
        restored_paths = restored_paths_by_round.get(round_no, set())
        mapped, skipped = _core_specification_method_events(
            project_id,
            round_no,
            round_item.get("specification_changes") or [],
            restored_paths,
        )
        events.extend(mapped)
        for key, count in skipped.items():
            diagnostics["skipped"][f"specification_{key}"] += count
        mapped, skipped = _core_method_change_events(
            project_id,
            round_no,
            round_item.get("method_changes") or [],
            restored_paths,
        )
        events.extend(mapped)
        for key, count in skipped.items():
            diagnostics["skipped"][f"method_{key}"] += count

    # Cross-file relation candidates from core's table-change grouping.
    related_events, related_skipped = _core_related_events(
        project_id, history, round_map
    )
    events.extend(related_events)
    for key, count in related_skipped.items():
        diagnostics["skipped"][f"related_{key}"] += count

    diagnostics["skipped"] = dict(sorted(diagnostics["skipped"].items()))
    return dedupe_events(events), diagnostics


# ---------------------------------------------------------------------------
# Extended collector and merging
# ---------------------------------------------------------------------------


def collect_extended_own_events(
    project: Mapping[str, Any],
) -> tuple[list[Event], dict[str, Any]]:
    project_id = str(project["project"])
    diagnostics: dict[str, Any] = {}
    events: list[Event] = []

    restoration_events, restored_by_round, restoration_diag = collect_restoration_events(project)
    events.extend(restoration_events)
    diagnostics["restoration"] = restoration_diag

    json_events, json_diag, json_observations = collect_results_json_events(project)
    events.extend(json_events)
    diagnostics["results_json"] = json_diag

    superseded_events, superseded_diag = collect_superseded_events(project)
    events.extend(superseded_events)
    diagnostics["results_superseded"] = superseded_diag

    csv_events, csv_diag = collect_data_csv_events(project)
    events.extend(csv_events)
    diagnostics["data_csv"] = {"parse_errors": csv_diag}

    events.extend(collect_file_deletion_events(project))

    report_observations, report_diag = collect_report_table_observations(project)
    diagnostics["report_tables"] = report_diag
    events.extend(
        collect_cross_file_events(
            project, list(json_observations) + list(report_observations)
        )
    )

    method_events, method_diag = collect_method_events(project, restored_by_round)
    events.extend(method_events)
    diagnostics["method_levers"] = method_diag

    model_events, model_diag = collect_model_events(project, restored_by_round)
    events.extend(model_events)
    diagnostics["models"] = model_diag

    claim_events, claim_diag = collect_claim_events(project)
    events.extend(claim_events)
    diagnostics["claims"] = claim_diag

    question_events, question_diag = collect_question_events(project)
    events.extend(question_events)
    diagnostics["questions"] = question_diag

    return dedupe_events(events), diagnostics


def dedupe_events(events: Iterable[Event]) -> list[Event]:
    seen: set[tuple[Any, ...]] = set()
    result: list[Event] = []
    for event in events:
        key = event.dedupe_key()
        if key in seen:
            continue
        seen.add(key)
        result.append(event)
    return result


def sort_events(
    events: Iterable[Event], project_order: Mapping[str, int] | None = None
) -> list[Event]:
    order = dict(project_order or {})

    def key(event: Event) -> tuple[Any, ...]:
        return (
            order.get(event.project, len(order)),
            event.project,
            int(event.round),
            TYPE_ORDER.get(event.type, len(TYPE_ORDER)),
            event.type,
            json.dumps(event.target, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
            event.source,
        )

    return sorted(events, key=key)


# ---------------------------------------------------------------------------
# Validation / self-check
# ---------------------------------------------------------------------------


def load_taxonomy(path: str | Path | None = DEFAULT_TAXONOMY) -> dict[str, Any] | None:
    if path is None:
        return None
    taxonomy_path = Path(path)
    try:
        data = json.loads(taxonomy_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, Mapping):
        return None
    return dict(data)


def validate_prediction_events(
    events: Sequence[Event],
    taxonomy: Mapping[str, Any] | None = None,
) -> list[str]:
    errors: list[str] = []
    target_keys: dict[str, tuple[str, ...]] = dict(TARGET_KEYS)
    known_types: set[str] = set(TARGET_KEYS)
    if isinstance(taxonomy, Mapping) and isinstance(taxonomy.get("types"), Mapping):
        for name, spec in taxonomy["types"].items():
            known_types.add(str(name))
            if isinstance(spec, Mapping) and isinstance(spec.get("target"), list):
                target_keys[str(name)] = tuple(str(key) for key in spec["target"])
    seen: set[tuple[Any, ...]] = set()
    for index, event in enumerate(events):
        label = f"event[{index}] {event.project}/{event.round}/{event.type}"
        if not isinstance(event, Event):
            errors.append(f"{label}: not an Event")
            continue
        if not event.project or not isinstance(event.project, str):
            errors.append(f"{label}: invalid project")
        if isinstance(event.round, bool) or not isinstance(event.round, int) or event.round < 2:
            errors.append(f"{label}: round must be an integer >= 2 (baseline round 1 emits nothing)")
        if event.type not in TARGET_KEYS:
            errors.append(f"{label}: not a determinate README event type")
        elif event.type not in known_types:
            errors.append(f"{label}: type not present in taxonomy")
        if not isinstance(event.target, dict) or not event.target:
            errors.append(f"{label}: target must be a non-empty object")
        else:
            required = target_keys.get(event.type, ())
            missing = [key for key in required if key not in event.target]
            if missing:
                errors.append(f"{label}: target missing {missing}")
        if event.type == "cross_file_related":
            paths = event.target.get("paths")
            if (
                not isinstance(paths, list)
                or len(paths) < 2
                or paths != sorted(set(paths))
                or not all(isinstance(path, str) and path for path in paths)
            ):
                errors.append(f"{label}: paths must be a sorted list of at least two files")
            metric = event.target.get("metric")
            if not isinstance(metric, str) or not metric:
                errors.append(f"{label}: metric must be a non-empty string")
        if event.type == "model_call_changed" and event.target.get("call") not in {
            "fit",
            "predict",
        }:
            errors.append(f"{label}: call must be canonical 'fit' or 'predict'")
        key = event.dedupe_key()
        if key in seen:
            errors.append(f"{label}: duplicate event")
        seen.add(key)
        try:
            json.dumps(event.to_dict(), ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as exc:
            errors.append(f"{label}: not JSON-safe: {exc}")
    return errors


def _event_type_counts(events: Sequence[Event]) -> dict[str, int]:
    counts = Counter(event.type for event in events)
    ordered = {
        name: counts[name]
        for name in TYPE_ORDER
        if counts.get(name, 0)
    }
    for name in sorted(counts):
        if name not in ordered:
            ordered[name] = counts[name]
    return ordered


# ---------------------------------------------------------------------------
# Orchestration and CLI
# ---------------------------------------------------------------------------


def build_predictions(
    manifest_path: str | Path = DEFAULT_MANIFEST,
    work_root: str | Path = DEFAULT_WORK_ROOT,
    modes: Sequence[str] = ("core", "extended"),
    taxonomy_path: str | Path | None = DEFAULT_TAXONOMY,
) -> tuple[dict[str, list[Event]], dict[str, Any]]:
    manifest = load_manifest(manifest_path)
    materialized_root = materialize_manifest(manifest, work_root)
    taxonomy = load_taxonomy(taxonomy_path)
    project_order = {
        str(project["project"]): index
        for index, project in enumerate(manifest["projects"])
    }
    core_by_project: dict[str, tuple[list[Event], dict[str, Any]]] = {}
    round_maps: dict[str, dict[int, dict[str, str]]] = {}
    for project in manifest["projects"]:
        project_id = str(project["project"])
        round_map = _round_files(project)
        round_maps[project_id] = round_map
        core_by_project[project_id] = collect_core_events(
            project, materialized_root, round_map
        )

    results: dict[str, list[Event]] = {}
    diagnostics: dict[str, Any] = {
        "manifest": {
            "schema_version": manifest.get("schema_version"),
            "corpus_version": manifest.get("corpus_version"),
            "round_semantics": manifest.get("round_semantics"),
            "projects": [project["project"] for project in manifest["projects"]],
        },
        "modes": {},
    }
    for mode in modes:
        events: list[Event] = []
        mode_diagnostics: dict[str, Any] = {}
        for project in manifest["projects"]:
            project_id = str(project["project"])
            core_events, core_diag = core_by_project[project_id]
            if mode == "core":
                project_events = core_events
                mode_diagnostics[project_id] = {"core": core_diag}
            else:
                own_events, own_diag = collect_extended_own_events(project)
                # Extended is the union: richer extended evidence is preferred
                # for duplicate targets, while core-only detections are kept.
                project_events = dedupe_events(own_events + core_events)
                mode_diagnostics[project_id] = {
                    "extended": own_diag,
                    "core": core_diag,
                }
            events.extend(project_events)
        ordered = sort_events(events, project_order)
        errors = validate_prediction_events(ordered, taxonomy)
        if errors:
            raise PredictorError(
                f"{mode} predictions failed validation:\n" + "\n".join(errors[:20])
            )
        results[mode] = ordered
        mode_diagnostics["_counts"] = {
            "total": len(ordered),
            "by_type": _event_type_counts(ordered),
            "by_project": {
                project_id: sum(1 for event in ordered if event.project == project_id)
                for project_id in project_order
            },
        }
        diagnostics["modes"][mode] = mode_diagnostics
    diagnostics["assumptions"] = [
        "Predictions are derived only from evaluation/heldout_v016/corpus/manifest.json, the README/taxonomy contract and Roundweft core modules.",
        "Expected labels, build_corpus.py, scorer reports and evaluate.py were never read; no scoring was run by this adapter.",
        "Core mode maps only round_history result_lifecycle, restored_files, model_changes, specification_changes, files_removed and related_results; it does not parse JSON results, Markdown tables, claims/questions or protocol parameters.",
        "Extended mode adds generic README-contract handlers; it treats report Markdown tables as cross-file relation sources only, never as numeric lifecycle sources.",
        "Numeric lifecycle is scoped to results/*.json present in both adjacent snapshots; data CSV deletions produce only row/column events; whole-file deletions produce only file_deleted.",
        "A whole-file byte restoration suppresses method/model events for that path in that round; protocol restoration emits protocol_restored and suppresses protocol method_changed.",
        "Direct method levers are detected from changed literal module-level bindings in Python and top-level literal assignments in R, plus protocol parameter keys; derived downstream aliases are not targets.",
        "Model events use roundweft.python_static adjacent-round analysis; replacement takes precedence over a call change when the same replaced binding is invoked.",
        "Numeric transitions not defined by the README (e.g. numeric -> absent JSON key, numeric -> non-numeric string) are left unlabelled and recorded in diagnostics.",
        "No no_change or indeterminate prediction entries are emitted; python_static reported no unresolved model constructs on this corpus.",
    ]
    return results, diagnostics


def write_predictions(
    results: Mapping[str, Sequence[Event]],
    runs_dir: str | Path = DEFAULT_RUNS_DIR,
) -> dict[str, Path]:
    directory = Path(runs_dir)
    directory.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for mode, events in results.items():
        path = directory / f"roundweft-{mode}.json"
        payload = {"events": [event.to_dict() for event in events]}
        text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")
        paths[mode] = path
    return paths


def _write_diagnostics(diagnostics: Mapping[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = (
        json.dumps(_json_safe(diagnostics), ensure_ascii=False, indent=2, allow_nan=False)
        + "\n"
    )
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def _print_summary(results: Mapping[str, Sequence[Event]], paths: Mapping[str, Path]) -> None:
    for mode in ("core", "extended"):
        if mode not in results:
            continue
        events = results[mode]
        counts = _event_type_counts(events)
        print(f"[{mode}] events: {len(events)}")
        for name, count in counts.items():
            print(f"  {name}: {count}")
        if mode in paths:
            print(f"  file: {paths[mode]}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build Roundweft v0.0.16 held-out predictions from the public manifest "
            "(never reads expected labels; never scores)."
        )
    )
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--work-root", default=str(DEFAULT_WORK_ROOT))
    parser.add_argument("--runs-dir", default=str(DEFAULT_RUNS_DIR))
    parser.add_argument(
        "--diagnostics", default=str(DEFAULT_DIAGNOSTICS)
    )
    parser.add_argument(
        "--mode",
        choices=["core", "extended", "both"],
        default="both",
        help="prediction mode(s) to write",
    )
    args = parser.parse_args(argv)
    modes = ("core", "extended") if args.mode == "both" else (args.mode,)
    try:
        results, diagnostics = build_predictions(
            manifest_path=args.manifest,
            work_root=args.work_root,
            modes=modes,
        )
        paths = write_predictions(results, args.runs_dir)
        diagnostics_path = _write_diagnostics(diagnostics, args.diagnostics)
    except PredictorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _print_summary(results, paths)
    print(f"diagnostics: {diagnostics_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
