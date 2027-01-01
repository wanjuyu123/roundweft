#!/usr/bin/env python3
"""Event-level scorer for the held-out v0.0.17 research-event corpus.

Standard library only.  See README.md in this directory for the prediction
format, target-matching definitions, attribution rules, abstention policy,
format/format-scope attribution and breakdown semantics.

The v0.0.17 scorer keeps the v0.0.16 primary metric definitions
(precision = accuracy = matched / predicted, recall, F1, error attribution,
indeterminate ratio, control-round diagnostics, multi-prediction comparison)
and adds first-class breakdowns by ``format_scope`` (supported / unfamiliar),
``format``, ``domain`` and ``project``.

Typical use (from anywhere):

    python evaluation/heldout_v017/evaluate.py \
        --predictions runs/A.json runs/B.json --labels A B \
        --json-out runs/report.json --summary-out runs/summary.txt

Exit codes:
    0  evaluation completed (misses / false positives do not change the code)
    2  usage, schema or expected-file validation error
    3  corpus freeze verification failure
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

EVALUATOR_VERSION = "1.1.0"
REPORT_SCHEMA = "roundweft-heldout-report/2"
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_EXPECTED = SCRIPT_DIR / "expected" / "expected_events.json"
DEFAULT_TAXONOMY = SCRIPT_DIR / "taxonomy.json"

ABSTENTION_TYPES_DEFAULT = ["indeterminate", "unknown"]
ABSTENTION_STATUSES_DEFAULT = ["indeterminate", "unknown", "abstain", "abstention"]
AUXILIARY_TYPES_DEFAULT = ["no_change"]
FALLBACK_TYPE_FAMILIES = {
    "numeric_result": [
        "numeric_added",
        "numeric_modified",
        "numeric_became_empty",
        "numeric_from_empty",
        "historical_result_restored",
    ],
    "data_deletion": ["row_deleted", "column_deleted", "file_deleted"],
    "model_change": ["model_definition_changed", "model_call_changed", "model_replaced"],
    "specification_change": ["method_changed", "protocol_restored", "rollback_candidate"],
    "result_status": ["result_superseded", "historical_result_restored", "conclusion_changed"],
    "narrative_status": ["conclusion_changed", "question_persistent"],
    "cross_file": ["cross_file_related"],
}
FALLBACK_TYPES = {
    "numeric_added": "event",
    "numeric_modified": "event",
    "numeric_became_empty": "event",
    "numeric_from_empty": "event",
    "row_deleted": "event",
    "column_deleted": "event",
    "file_deleted": "event",
    "historical_result_restored": "event",
    "method_changed": "event",
    "model_definition_changed": "event",
    "model_call_changed": "event",
    "model_replaced": "event",
    "cross_file_related": "event",
    "result_superseded": "event",
    "rollback_candidate": "event",
    "protocol_restored": "event",
    "conclusion_changed": "event",
    "question_persistent": "event",
    "no_change": "auxiliary",
    "indeterminate": "abstention",
    "unknown": "abstention",
}
FALLBACK_IDENTITY_KEYS = {
    "numeric_added": ["path", "field"],
    "numeric_modified": ["path", "field"],
    "numeric_became_empty": ["path", "field"],
    "numeric_from_empty": ["path", "field"],
    "row_deleted": ["path", "row_key"],
    "column_deleted": ["path", "column"],
    "file_deleted": ["path"],
    "historical_result_restored": ["path", "field"],
    "method_changed": ["path", "field"],
    "model_definition_changed": ["path", "model"],
    "model_call_changed": ["path", "call", "model"],
    "model_replaced": ["path", "model"],
    "cross_file_related": ["metric", "paths"],
    "result_superseded": ["path", "field"],
    "rollback_candidate": ["path"],
    "protocol_restored": ["path"],
    "conclusion_changed": ["path", "claim"],
    "question_persistent": ["question"],
    "no_change": [],
    "indeterminate": [],
    "unknown": [],
}
FALLBACK_FORMATS = {
    "csv": "supported",
    "tsv": "supported",
    "json_nested": "supported",
    "markdown_table": "supported",
    "claims_json": "supported",
    "questions_json": "supported",
    "protocol_md": "supported",
    "config_yaml": "supported",
    "config_toml": "supported",
    "config_json": "supported",
    "python": "supported",
    "cross_format_csv_json": "supported",
    "cross_format_json_markdown": "supported",
    "cross_format_json_markdown_tsv": "supported",
    "r": "unfamiliar",
    "yaml_results": "unfamiliar",
    "xml_results": "unfamiliar",
    "latex_table": "unfamiliar",
    "cross_format_latex_yaml": "unfamiliar",
    "cross_format_latex_xml": "unfamiliar",
}
FORMAT_SCOPES = ("supported", "unfamiliar")


class EvalError(Exception):
    """User-facing schema or usage error (exit code 2)."""


class FreezeError(EvalError):
    """Corpus freeze verification failure (exit code 3)."""


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def jdump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def read_json(path: Path, what: str):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise EvalError(f"{what} not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise EvalError(f"{what} is not valid JSON ({path}): {exc}") from exc
    except UnicodeDecodeError as exc:
        raise EvalError(f"{what} is not valid UTF-8 ({path}): {exc}") from exc


def parse_round(value, context: str) -> int:
    if isinstance(value, bool):
        raise EvalError(f"{context}: 'round' must be an integer, not a boolean")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        raise EvalError(f"{context}: 'round' must be an integer, got {value!r}")
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        return int(value.strip())
    raise EvalError(f"{context}: 'round' must be an integer, got {value!r}")


def scalar_text(value, context: str = "target value") -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return repr(value)
        if value.is_integer():
            return str(int(value))
        return repr(value)
    if isinstance(value, str):
        return value.strip()
    raise EvalError(
        f"{context}: expected a string or number, got {type(value).__name__}"
    )


def path_list(value, context: str) -> list[str]:
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        if not value:
            raise EvalError(f"{context}: 'paths' must not be empty")
        items = value
    else:
        raise EvalError(
            f"{context}: 'paths' must be a list of strings (or a single string)"
        )
    return [scalar_text(item, context + " path") for item in items]


def ratio(numerator: int, denominator: int):
    if denominator == 0:
        return None
    return round(numerator / denominator, 6)


def metric_block(expected: int, predicted: int, matched: int) -> dict:
    precision = ratio(matched, predicted) if predicted > 0 else (0.0 if expected > 0 else None)
    recall = ratio(matched, expected) if expected > 0 else None
    f1 = ratio(2 * matched, expected + predicted) if expected + predicted > 0 else None
    return {
        "expected": expected,
        "predicted": predicted,
        "matched": matched,
        "precision": precision,
        "accuracy": precision,  # event-level accuracy = matched / predicted
        "recall": recall,
        "f1": f1,
        "false_positives": predicted - matched,
        "missed": expected - matched,
    }


# ---------------------------------------------------------------------------
# path conventions and format attribution
# ---------------------------------------------------------------------------


def norm_path_strict(value) -> str:
    text = scalar_text(value, "path").replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    text = re.sub(r"/{2,}", "/", text)
    return text


def path_equal(a, b, mode: str) -> bool:
    sa, sb = norm_path_strict(a), norm_path_strict(b)
    if mode == "strict":
        return sa == sb
    la, lb = sa.casefold(), sb.casefold()
    if la == lb:
        return True
    if not la or not lb:
        return False
    return la.endswith("/" + lb) or lb.endswith("/" + la)


CROSS_TOKEN_BY_FORMAT = {
    "json_nested": "json",
    "csv": "csv",
    "tsv": "tsv",
    "yaml_results": "yaml",
    "xml_results": "xml",
    "markdown_table": "markdown",
    "latex_table": "latex",
}


def infer_format_from_path(path) -> str | None:
    """Infer the event-bearing format of a project-relative path (v0.0.17 layout)."""
    try:
        p = norm_path_strict(path)
    except EvalError:
        return None
    if p == "report/claims.json":
        return "claims_json"
    if p == "notes/questions.json":
        return "questions_json"
    suffix = Path(p).suffix.lower()
    if p.startswith("results/"):
        return {
            ".json": "json_nested",
            ".csv": "csv",
            ".tsv": "tsv",
            ".yaml": "yaml_results",
            ".yml": "yaml_results",
            ".xml": "xml_results",
        }.get(suffix)
    if p.startswith("data/"):
        return {".csv": "csv", ".tsv": "tsv"}.get(suffix)
    if p.startswith("report/"):
        return {".md": "markdown_table", ".tex": "latex_table"}.get(suffix)
    if p.startswith("protocol/"):
        return {".md": "protocol_md"}.get(suffix)
    if p.startswith("config/"):
        return {
            ".yaml": "config_yaml",
            ".yml": "config_yaml",
            ".toml": "config_toml",
            ".json": "config_json",
        }.get(suffix)
    if suffix == ".py":
        return "python"
    if suffix == ".r":
        return "r"
    return None


def infer_cross_format(paths: list[str]) -> str | None:
    tokens = set()
    for path in paths:
        fmt = infer_format_from_path(path)
        token = CROSS_TOKEN_BY_FORMAT.get(fmt) if fmt else None
        if token is None:
            return None
        tokens.add(token)
    if len(tokens) < 2:
        return None
    return "cross_format_" + "_".join(sorted(tokens))


def infer_prediction_attrs(entry: dict, taxonomy: dict, project_scopes: dict) -> tuple[str, str]:
    """Attribute an unmatched prediction to a (format, format_scope) bucket.

    Matched predictions inherit the matched expected event's labels (handled by
    the caller).  For unmatched predictions we infer from the target:
    question_persistent -> questions_json; conclusion_changed -> claims_json;
    cross_file_related -> composite format from target paths; otherwise the
    single target path.  If no format can be inferred, fall back to the
    project's track (or "unknown" for out-of-scope projects).
    """
    event_type = entry["type"]
    target = entry.get("target") if isinstance(entry.get("target"), dict) else {}
    formats = taxonomy["formats"]
    fallback_scope = project_scopes.get(entry["project"], "unknown")

    def known(fmt: str | None):
        if fmt is not None and fmt in formats:
            return fmt, formats[fmt]
        return None

    if event_type == "question_persistent":
        found = known("questions_json")
        if found:
            return found
    if event_type == "conclusion_changed":
        found = known("claims_json")
        if found:
            return found
    if event_type == "cross_file_related" and target.get("paths") is not None:
        try:
            paths = path_list(target.get("paths"), "prediction paths")
        except EvalError:
            paths = []
        if paths:
            found = known(infer_cross_format(paths))
            if found:
                return found
    path = target.get("path")
    if path is not None:
        found = known(infer_format_from_path(path))
        if found:
            return found
    return "unknown", fallback_scope


# ---------------------------------------------------------------------------
# taxonomy
# ---------------------------------------------------------------------------


def load_taxonomy(path: Path, explicit: bool) -> dict:
    if path.exists():
        raw = read_json(path, "taxonomy")
        if not isinstance(raw, dict) or not isinstance(raw.get("types"), dict):
            raise EvalError(f"taxonomy has no 'types' object: {path}")
        types = {}
        for name, meta in raw["types"].items():
            if not isinstance(meta, dict):
                raise EvalError(f"taxonomy type {name!r} must be an object")
            counts_as = meta.get("counts_as", "event")
            if counts_as not in {"event", "auxiliary", "abstention"}:
                raise EvalError(f"taxonomy type {name!r} has bad counts_as")
            types[str(name).strip().lower()] = counts_as
        families = {}
        raw_families = raw.get("type_families", {})
        if not isinstance(raw_families, dict):
            raise EvalError("taxonomy 'type_families' must be an object")
        for family, members in raw_families.items():
            if not isinstance(members, list) or not all(isinstance(m, str) for m in members):
                raise EvalError(f"taxonomy family {family!r} must be a list of type names")
            families[str(family)] = [m.strip().lower() for m in members]
        abstention_types = {
            name for name, counts_as in types.items() if counts_as == "abstention"
        }
        abstention_types.update(
            str(a).strip().lower() for a in raw.get("abstention_aliases", [])
        )
        auxiliary_types = {
            name for name, counts_as in types.items() if counts_as == "auxiliary"
        }
        auxiliary_types.update(
            str(a).strip().lower() for a in raw.get("auxiliary_types", [])
        )
        abstention_statuses = {
            str(s).strip().lower()
            for s in raw.get("abstention_statuses", ABSTENTION_STATUSES_DEFAULT)
        }
        control_kinds = {
            str(k).strip().lower() for k in raw.get("control_kinds", [])
        }
        raw_formats = raw.get("formats")
        if not isinstance(raw_formats, dict) or not raw_formats:
            raise EvalError("taxonomy has no 'formats' object (required by the v0.0.17 scorer)")
        formats = {}
        for fmt, meta in raw_formats.items():
            if not isinstance(meta, dict):
                raise EvalError(f"taxonomy format {fmt!r} must be an object")
            scope = str(meta.get("scope", "")).strip().lower()
            if scope not in FORMAT_SCOPES:
                raise EvalError(f"taxonomy format {fmt!r} has bad scope {scope!r}")
            formats[str(fmt)] = scope
        return {
            "raw": raw,
            "types": types,
            "families": families,
            "abstention_types": abstention_types,
            "auxiliary_types": auxiliary_types,
            "abstention_statuses": abstention_statuses,
            "control_kinds": control_kinds,
            "formats": formats,
            "identity_keys": {
                name: list(meta.get("target", []))
                for name, meta in raw["types"].items()
            },
            "source": str(path),
            "sha256": sha256_file(path),
        }
    if explicit:
        raise EvalError(f"taxonomy not found: {path}")
    return {
        "raw": None,
        "types": dict(FALLBACK_TYPES),
        "families": FALLBACK_TYPE_FAMILIES,
        "abstention_types": set(ABSTENTION_TYPES_DEFAULT),
        "auxiliary_types": set(AUXILIARY_TYPES_DEFAULT),
        "abstention_statuses": set(ABSTENTION_STATUSES_DEFAULT),
        "control_kinds": {"format_only", "docs_only", "no_change", "seed_or_rerun_only"},
        "formats": dict(FALLBACK_FORMATS),
        "identity_keys": FALLBACK_IDENTITY_KEYS,
        "source": "<builtin>",
        "sha256": None,
    }


def family_membership(taxonomy: dict) -> dict[str, set[str]]:
    membership: dict[str, set[str]] = {}
    for family, members in taxonomy["families"].items():
        for member in members:
            membership.setdefault(member, set()).add(family)
    return membership


# ---------------------------------------------------------------------------
# target matching (identical to v0.0.16 semantics)
# ---------------------------------------------------------------------------


def canonical_call(value) -> str:
    text = scalar_text(value, "call").casefold()
    if text in {"predict", "predict_proba", "predict_log_proba", "predictions"}:
        return "predict"
    if text in {"fit", "fit_transform", "train"}:
        return "fit"
    return text


def strip_module_prefix(text: str) -> str:
    return text.rsplit(".", 1)[-1]


def canonical_column(value) -> str:
    return re.sub(r"[\s\-]+", "_", scalar_text(value, "column").casefold())


def facet_equal(key: str, expected_value, predicted_value, mode: str) -> bool:
    """Compare one canonical identity facet under strict or lenient semantics."""
    if key == "paths":
        expected_paths = path_list(expected_value, "expected paths")
        predicted_paths = path_list(predicted_value, "prediction paths")
        if mode == "strict":
            expected_set = {norm_path_strict(p) for p in expected_paths}
            predicted_set = {norm_path_strict(p) for p in predicted_paths}
            return expected_set == predicted_set
        if len(predicted_paths) < 2:
            return False
        return all(
            any(path_equal(e, p, "lenient") for p in predicted_paths)
            for e in expected_paths
        )
    expected_text = scalar_text(expected_value, f"expected {key}")
    predicted_text = scalar_text(predicted_value, f"prediction {key}")
    if mode == "strict":
        if key == "path":
            return norm_path_strict(expected_text) == norm_path_strict(predicted_text)
        return expected_text == predicted_text
    if key == "path":
        return path_equal(expected_text, predicted_text, "lenient")
    expected_fold = expected_text.casefold()
    predicted_fold = predicted_text.casefold()
    if key == "field":
        if not expected_fold or not predicted_fold:
            return expected_fold == predicted_fold
        return (
            expected_fold == predicted_fold
            or expected_fold.endswith("." + predicted_fold)
            or predicted_fold.endswith("." + expected_fold)
        )
    if key == "call":
        return canonical_call(expected_text) == canonical_call(predicted_text)
    if key == "model":
        return strip_module_prefix(expected_fold) == strip_module_prefix(predicted_fold)
    if key == "column":
        return canonical_column(expected_text) == canonical_column(predicted_text)
    return expected_fold == predicted_fold


def target_match(predicted_target, expected_target: dict, mode: str) -> bool:
    if not isinstance(predicted_target, dict):
        return False
    for key, expected_value in expected_target.items():
        if key not in predicted_target:
            return False
        try:
            if not facet_equal(key, expected_value, predicted_target[key], mode):
                return False
        except EvalError:
            return False
    return True


def target_overlap(predicted_target, expected_target: dict, mode: str) -> int:
    if not isinstance(predicted_target, dict):
        return 0
    score = 0
    for key, expected_value in expected_target.items():
        if key not in predicted_target:
            continue
        predicted_value = predicted_target[key]
        try:
            if key == "paths":
                expected_paths = path_list(expected_value, "expected paths")
                predicted_paths = path_list(predicted_value, "prediction paths")
                if mode == "strict":
                    shared = {norm_path_strict(p) for p in expected_paths} & {
                        norm_path_strict(p) for p in predicted_paths
                    }
                else:
                    shared = [
                        e
                        for e in expected_paths
                        if any(path_equal(e, p, "lenient") for p in predicted_paths)
                    ]
                if shared:
                    score += 1
            elif facet_equal(key, expected_value, predicted_value, mode):
                score += 1
        except EvalError:
            continue
    return score


# ---------------------------------------------------------------------------
# expected file
# ---------------------------------------------------------------------------


def validate_expected_target(target, identity_keys: list[str], context: str) -> None:
    if not isinstance(target, dict):
        raise EvalError(f"{context}: expected target must be an object")
    expected_keys = set(identity_keys)
    if set(target) != expected_keys:
        raise EvalError(
            f"{context}: expected target keys {sorted(target)} do not match taxonomy identity keys {sorted(expected_keys)}"
        )
    for key, value in target.items():
        if key == "paths":
            path_list(value, context)
        else:
            scalar_text(value, f"{context} {key}")


def validate_expected_format(event_type: str, target: dict, fmt, scope, taxonomy: dict, context: str) -> None:
    if not isinstance(fmt, str) or not fmt.strip():
        raise EvalError(f"{context}: expected event needs a non-empty 'format'")
    fmt = fmt.strip()
    if fmt not in taxonomy["formats"]:
        raise EvalError(f"{context}: unknown event format {fmt!r}")
    if scope not in FORMAT_SCOPES:
        raise EvalError(f"{context}: bad format_scope {scope!r}")
    if taxonomy["formats"][fmt] != scope:
        raise EvalError(
            f"{context}: format {fmt!r} has scope {taxonomy['formats'][fmt]!r} but event says {scope!r}"
        )
    if event_type == "question_persistent":
        if fmt != "questions_json":
            raise EvalError(f"{context}: question_persistent must use questions_json, got {fmt!r}")
        return
    if event_type == "conclusion_changed":
        if fmt != "claims_json":
            raise EvalError(f"{context}: conclusion_changed must use claims_json, got {fmt!r}")
        return
    if event_type == "cross_file_related":
        if not fmt.startswith("cross_format_"):
            raise EvalError(f"{context}: cross_file_related needs a composite cross_format_* label, got {fmt!r}")
        try:
            paths = path_list(target.get("paths"), context + " paths")
        except EvalError as exc:
            raise EvalError(f"{context}: {exc}") from exc
        inferred = infer_cross_format(paths)
        if inferred != fmt:
            raise EvalError(
                f"{context}: format {fmt!r} does not match target paths {paths!r} (inferred {inferred!r})"
            )
        return
    if fmt in {"claims_json", "questions_json"} or fmt.startswith("cross_format_"):
        raise EvalError(f"{context}: format {fmt!r} is not valid for event type {event_type!r}")
    path = target.get("path")
    if path is None:
        raise EvalError(f"{context}: event type {event_type!r} has no path in target")
    inferred = infer_format_from_path(path)
    if inferred != fmt:
        raise EvalError(
            f"{context}: format {fmt!r} does not match target path {path!r} (inferred {inferred!r})"
        )


def load_expected(path: Path, taxonomy: dict) -> dict:
    raw = read_json(path, "expected file")
    if not isinstance(raw, dict) or not isinstance(raw.get("projects"), list):
        raise EvalError("expected file must be an object with a 'projects' list")
    buckets: dict[tuple[str, int], dict] = {}
    order: list[tuple[str, int]] = []
    project_order: list[str] = []
    project_domains: dict[str, str] = {}
    project_scopes: dict[str, str] = {}
    event_ids: set[str] = set()
    control_kinds = taxonomy["control_kinds"]
    for p_index, project in enumerate(raw["projects"], start=1):
        if not isinstance(project, dict):
            raise EvalError(f"expected project #{p_index} must be an object")
        project_id = project.get("project")
        if not isinstance(project_id, str) or not project_id.strip():
            raise EvalError(f"expected project #{p_index} has no valid 'project' id")
        project_id = project_id.strip()
        if project_id in project_order:
            raise EvalError(f"duplicate expected project id: {project_id}")
        project_order.append(project_id)
        domain = project.get("domain")
        if not isinstance(domain, str) or not domain.strip():
            raise EvalError(f"expected project {project_id!r} must have a non-empty 'domain'")
        project_domains[project_id] = domain.strip()
        rounds = project.get("rounds")
        if not isinstance(rounds, list) or not rounds:
            raise EvalError(f"expected project {project_id!r} must have a non-empty 'rounds' list")
        seen_rounds: set[int] = set()
        scopes_seen: set[str] = set()
        for r_index, rr in enumerate(rounds, start=1):
            if not isinstance(rr, dict):
                raise EvalError(f"expected {project_id} round entry #{r_index} must be an object")
            round_number = parse_round(
                rr.get("round"), f"expected {project_id} round entry #{r_index}"
            )
            if round_number in seen_rounds:
                raise EvalError(f"expected {project_id}: duplicate round {round_number}")
            seen_rounds.add(round_number)
            role = rr.get("role", "substantive")
            if role not in {"baseline", "control", "substantive"}:
                raise EvalError(
                    f"expected {project_id} round {round_number}: bad role {role!r}"
                )
            control_kind = rr.get("control_kind")
            if role == "control":
                if control_kind is None:
                    raise EvalError(
                        f"expected {project_id} round {round_number}: control round needs control_kind"
                    )
                control_kind = str(control_kind).strip().lower()
                if control_kinds and control_kind not in control_kinds:
                    raise EvalError(
                        f"expected {project_id} round {round_number}: unknown control_kind {control_kind!r}"
                    )
            elif control_kind is not None:
                raise EvalError(
                    f"expected {project_id} round {round_number}: control_kind on non-control round"
                )
            events = rr.get("expected_events")
            if not isinstance(events, list):
                raise EvalError(
                    f"expected {project_id} round {round_number}: 'expected_events' must be a list"
                )
            if role in {"baseline", "control"} and events:
                raise EvalError(
                    f"expected {project_id} round {round_number}: {role} rounds must have expected_events=[]"
                )
            stored_events = []
            for e_index, event in enumerate(events, start=1):
                if not isinstance(event, dict):
                    raise EvalError(
                        f"expected {project_id} round {round_number} event #{e_index} must be an object"
                    )
                event_type = event.get("type")
                if not isinstance(event_type, str) or not event_type.strip():
                    raise EvalError(
                        f"expected {project_id} round {round_number} event #{e_index}: missing type"
                    )
                event_type = event_type.strip().lower()
                counts_as = taxonomy["types"].get(event_type)
                if counts_as is None:
                    raise EvalError(
                        f"expected {project_id} round {round_number} event #{e_index}: unknown type {event_type!r}"
                    )
                if counts_as != "event":
                    raise EvalError(
                        f"expected {project_id} round {round_number} event #{e_index}: type {event_type!r} is not an event type"
                    )
                identity_keys = taxonomy["identity_keys"].get(event_type)
                if identity_keys is None:
                    raise EvalError(
                        f"taxonomy has no identity keys for expected type {event_type!r}"
                    )
                context = f"expected {project_id} round {round_number} event #{e_index}"
                validate_expected_target(event.get("target"), identity_keys, context)
                validate_expected_format(
                    event_type,
                    event["target"],
                    event.get("format"),
                    event.get("format_scope"),
                    taxonomy,
                    context,
                )
                fmt = str(event["format"]).strip()
                scope = str(event["format_scope"]).strip()
                scopes_seen.add(scope)
                if "project" in event and event["project"] != project_id:
                    raise EvalError(
                        f"{context}: event project {event['project']!r} does not match containing project {project_id!r}"
                    )
                if "round" in event and parse_round(event["round"], context) != round_number:
                    raise EvalError(
                        f"{context}: event round {event['round']!r} does not match containing round {round_number}"
                    )
                raw_event_id = event.get("event_id")
                if raw_event_id is None:
                    event_id = f"{project_id}-r{round_number}-e{e_index}"
                elif isinstance(raw_event_id, str) and raw_event_id.strip():
                    event_id = raw_event_id.strip()
                else:
                    raise EvalError(f"{context}: invalid event_id")
                if event_id in event_ids:
                    raise EvalError(f"duplicate expected event_id: {event_id}")
                event_ids.add(event_id)
                stored = {
                    "event_id": event_id,
                    "project": project_id,
                    "round": round_number,
                    "type": event_type,
                    "target": event["target"],
                    "format": fmt,
                    "format_scope": scope,
                }
                if isinstance(event.get("evidence"), str):
                    stored["evidence"] = event["evidence"]
                if isinstance(event.get("tags"), list):
                    stored["tags"] = event["tags"]
                stored_events.append(stored)
            key = (project_id, round_number)
            if key in buckets:
                raise EvalError(f"duplicate expected project/round bucket: {key}")
            buckets[key] = {
                "project": project_id,
                "round": round_number,
                "domain": project_domains[project_id],
                "role": role,
                "control_kind": control_kind,
                "expected": stored_events,
                "order": len(order),
            }
            order.append(key)
        if len(scopes_seen) == 1:
            project_scopes[project_id] = next(iter(scopes_seen))
        else:
            project_scopes[project_id] = "unknown"
    if not order:
        raise EvalError("expected file contains no rounds")
    return {
        "raw": raw,
        "buckets": buckets,
        "order": order,
        "project_order": project_order,
        "project_domains": project_domains,
        "project_scopes": project_scopes,
        "corpus_version": raw.get("corpus_version"),
        "taxonomy_version": raw.get("taxonomy_version"),
        "path": path,
        "sha256": sha256_file(path),
    }


# ---------------------------------------------------------------------------
# predictions
# ---------------------------------------------------------------------------


def load_predictions(path: Path, taxonomy: dict) -> dict:
    raw = read_json(path, "predictions file")
    if not isinstance(raw, dict) or not isinstance(raw.get("events"), list):
        raise EvalError(
            f"predictions file {path} must be an object with an 'events' list"
        )
    known_types = set(taxonomy["types"]) | set(taxonomy["abstention_types"])
    entries = []
    unknown_types: set[str] = set()
    for index, item in enumerate(raw["events"], start=1):
        context = f"{path.name} event #{index}"
        if not isinstance(item, dict):
            raise EvalError(f"{context}: prediction entry must be an object")
        project = item.get("project")
        if not isinstance(project, str) or not project.strip():
            raise EvalError(f"{context}: missing or invalid 'project'")
        project = project.strip()
        round_number = parse_round(item.get("round"), context)
        raw_type = item.get("type")
        if not isinstance(raw_type, str) or not raw_type.strip():
            raise EvalError(f"{context}: missing or invalid 'type'")
        event_type = raw_type.strip().lower()
        target = item.get("target")
        if target is not None and not isinstance(target, dict):
            raise EvalError(f"{context}: 'target' must be an object when present")
        indeterminate_flag = item.get("indeterminate", False)
        if not isinstance(indeterminate_flag, bool):
            raise EvalError(f"{context}: 'indeterminate' must be a boolean when present")
        status = item.get("status")
        status_norm = None
        if status is not None:
            if not isinstance(status, str):
                raise EvalError(f"{context}: 'status' must be a string when present")
            status_norm = status.strip().lower()
        is_abstention = (
            event_type in taxonomy["abstention_types"]
            or indeterminate_flag
            or (status_norm in taxonomy["abstention_statuses"])
        )
        if is_abstention:
            classification = "indeterminate"
        elif event_type in taxonomy["auxiliary_types"]:
            classification = "no_change"
        else:
            classification = "determinate"
        if classification == "determinate":
            if target is None or not target:
                raise EvalError(
                    f"{context}: determinate events require a non-empty target object"
                )
            if event_type not in known_types:
                unknown_types.add(event_type)
        entries.append(
            {
                "prediction_event": index,
                "project": project,
                "round": round_number,
                "type": event_type,
                "raw_type": raw_type,
                "target": target,
                "source": item.get("source"),
                "classification": classification,
                "indeterminate_flag": indeterminate_flag,
                "status": status_norm,
            }
        )
    warnings = []
    if unknown_types:
        warnings.append(
            "prediction types outside the taxonomy (scored as determinate events): "
            + ", ".join(sorted(unknown_types))
        )
    return {
        "raw": raw,
        "entries": entries,
        "warnings": warnings,
        "path": path,
        "sha256": sha256_file(path),
    }


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------


def target_sort_key(target) -> str:
    try:
        return json.dumps(target, sort_keys=True, ensure_ascii=False, default=str)
    except TypeError:
        return repr(target)


def duplicate_key(entry: dict) -> str:
    return entry["type"] + "\x00" + target_sort_key(entry.get("target"))


def build_buckets(expected: dict, entries: list[dict]) -> tuple[list[tuple[str, int]], dict]:
    buckets: dict[tuple[str, int], dict] = {}
    order: list[tuple[str, int]] = []
    for key in expected["order"]:
        bucket = expected["buckets"][key]
        buckets[key] = {
            "project": bucket["project"],
            "round": bucket["round"],
            "domain": bucket["domain"],
            "role": bucket["role"],
            "control_kind": bucket["control_kind"],
            "expected": bucket["expected"],
            "order": len(order),
            "out_of_scope": False,
        }
        order.append(key)
    extra_keys = sorted(
        {(e["project"], e["round"]) for e in entries} - set(buckets),
        key=lambda k: (k[0], k[1]),
    )
    for key in extra_keys:
        buckets[key] = {
            "project": key[0],
            "round": key[1],
            "domain": "unknown",
            "role": "out_of_scope",
            "control_kind": None,
            "expected": [],
            "order": len(order),
            "out_of_scope": True,
        }
        order.append(key)
    return order, buckets


def score_mode(
    buckets: dict,
    order: list[tuple[str, int]],
    entries: list[dict],
    mode: str,
    taxonomy: dict,
    project_scopes: dict,
) -> dict:
    membership = family_membership(taxonomy)

    def related_types(a: str, b: str) -> bool:
        return bool(membership.get(a, set()) & membership.get(b, set()))

    det_by_bucket: dict[tuple[str, int], list[dict]] = {}
    for entry in entries:
        if entry["classification"] != "determinate":
            continue
        det_by_bucket.setdefault((entry["project"], entry["round"]), []).append(entry)

    by_type_counts: dict[str, dict[str, int]] = {}
    by_project_counts: dict[str, dict[str, int]] = {}
    by_domain_counts: dict[str, dict[str, int]] = {}
    by_format_counts: dict[str, dict[str, int]] = {}
    by_scope_counts: dict[str, dict[str, int]] = {}
    by_round_rows: list[dict] = []
    missed_items: list[dict] = []
    fp_items: list[dict] = []
    fp_by_attribution = {
        "type_error": 0,
        "target_error": 0,
        "type_and_target_error": 0,
        "false_positive": 0,
    }
    fp_reasons = {
        "control_round": 0,
        "baseline_round": 0,
        "out_of_scope": 0,
        "duplicate": 0,
        "no_corresponding_expected": 0,
    }
    miss_reasons = {
        "type_error": 0,
        "target_error": 0,
        "type_and_target_error": 0,
        "omitted": 0,
    }

    def bump(table: dict, key: str) -> dict:
        return table.setdefault(key, {"expected": 0, "predicted": 0, "matched": 0})

    for key in order:
        bucket = buckets[key]
        expected_events = bucket["expected"]
        det_preds = det_by_bucket.get(key, [])
        project = bucket["project"]
        domain = bucket["domain"]

        # 1) exact event matches: same type + target match, one-to-one, order-stable
        matched_expected_ids: set[str] = set()
        matched_pred_ids: set[int] = set()
        matched_pairs: list[tuple[dict, dict]] = []
        for expected_event in expected_events:
            for prediction in det_preds:
                if prediction["prediction_event"] in matched_pred_ids:
                    continue
                if prediction["type"] == expected_event["type"] and target_match(
                    prediction.get("target"), expected_event["target"], mode
                ):
                    matched_expected_ids.add(expected_event["event_id"])
                    matched_pred_ids.add(prediction["prediction_event"])
                    matched_pairs.append((expected_event, prediction))
                    break

        unmatched_expected = [
            e for e in expected_events if e["event_id"] not in matched_expected_ids
        ]
        unmatched_preds = [
            p for p in det_preds if p["prediction_event"] not in matched_pred_ids
        ]

        # duplicate flags: an earlier identical (type, target) prediction in same bucket
        seen_keys: set[str] = set()
        duplicate_flags: dict[int, bool] = {}
        for prediction in det_preds:
            dkey = duplicate_key(prediction)
            duplicate_flags[prediction["prediction_event"]] = dkey in seen_keys
            seen_keys.add(dkey)

        # format/scope attribution: matched inherit expected labels; FPs are inferred
        matched_expected_by_pred: dict[int, dict] = {
            prediction["prediction_event"]: expected_event
            for expected_event, prediction in matched_pairs
        }
        pred_attrs: dict[int, tuple[str, str]] = {}
        for prediction in det_preds:
            event_no = prediction["prediction_event"]
            if event_no in matched_expected_by_pred:
                expected_event = matched_expected_by_pred[event_no]
                pred_attrs[event_no] = (
                    expected_event["format"],
                    expected_event["format_scope"],
                )
            else:
                pred_attrs[event_no] = infer_prediction_attrs(
                    prediction, taxonomy, project_scopes
                )

        # 2) attribution pairing among still-unmatched events in this bucket
        paired_expected: dict[str, tuple[dict, str, int]] = {}
        paired_preds: dict[int, tuple[dict, str, int]] = {}

        def pair_category(label: str, eligible, score) -> None:
            candidates = []
            for ei, expected_event in enumerate(unmatched_expected):
                if expected_event["event_id"] in paired_expected:
                    continue
                for pi, prediction in enumerate(unmatched_preds):
                    if prediction["prediction_event"] in paired_preds:
                        continue
                    if not eligible(expected_event, prediction):
                        continue
                    overlap = score(expected_event, prediction)
                    candidates.append((-overlap, ei, pi, overlap))
            candidates.sort()
            for _, ei, pi, overlap in candidates:
                expected_event = unmatched_expected[ei]
                prediction = unmatched_preds[pi]
                if (
                    expected_event["event_id"] in paired_expected
                    or prediction["prediction_event"] in paired_preds
                ):
                    continue
                paired_expected[expected_event["event_id"]] = (
                    prediction,
                    label,
                    overlap,
                )
                paired_preds[prediction["prediction_event"]] = (
                    expected_event,
                    label,
                    overlap,
                )

        def full_target(e, p):
            return target_match(p.get("target"), e["target"], mode)

        def overlap(e, p):
            return target_overlap(p.get("target"), e["target"], mode)

        pair_category(
            "type_error",
            lambda e, p: p["type"] != e["type"] and full_target(e, p),
            overlap,
        )
        pair_category(
            "target_error",
            lambda e, p: p["type"] == e["type"] and not full_target(e, p),
            overlap,
        )
        pair_category(
            "type_and_target_error",
            lambda e, p: p["type"] != e["type"]
            and related_types(e["type"], p["type"])
            and overlap(e, p) > 0,
            overlap,
        )
        pair_category(
            "type_and_target_error",
            lambda e, p: p["type"] != e["type"] and overlap(e, p) > 0,
            overlap,
        )

        # 3) aggregation: expected, predictions and matches across all dimensions
        for expected_event in expected_events:
            bump(by_type_counts, expected_event["type"])["expected"] += 1
            bump(by_project_counts, project)["expected"] += 1
            bump(by_domain_counts, domain)["expected"] += 1
            bump(by_format_counts, expected_event["format"])["expected"] += 1
            bump(by_scope_counts, expected_event["format_scope"])["expected"] += 1
        for prediction in det_preds:
            event_no = prediction["prediction_event"]
            fmt, scope = pred_attrs[event_no]
            bump(by_type_counts, prediction["type"])["predicted"] += 1
            bump(by_project_counts, project)["predicted"] += 1
            bump(by_domain_counts, domain)["predicted"] += 1
            bump(by_format_counts, fmt)["predicted"] += 1
            bump(by_scope_counts, scope)["predicted"] += 1
        for expected_event, prediction in matched_pairs:
            bump(by_type_counts, expected_event["type"])["matched"] += 1
            bump(by_project_counts, project)["matched"] += 1
            bump(by_domain_counts, domain)["matched"] += 1
            bump(by_format_counts, expected_event["format"])["matched"] += 1
            bump(by_scope_counts, expected_event["format_scope"])["matched"] += 1

        # 4) emit false-positive records for this bucket
        for prediction in unmatched_preds:
            event_no = prediction["prediction_event"]
            fmt, scope = pred_attrs[event_no]
            if event_no in paired_preds:
                expected_event, attribution, overlap_value = paired_preds[event_no]
                reason = None
                paired_expected_id = expected_event["event_id"]
            else:
                attribution = "false_positive"
                paired_expected_id = None
                overlap_value = None
                if bucket["role"] == "out_of_scope":
                    reason = "out_of_scope"
                elif bucket["role"] == "control":
                    reason = "control_round"
                elif bucket["role"] == "baseline":
                    reason = "baseline_round"
                elif duplicate_flags.get(event_no, False):
                    reason = "duplicate"
                else:
                    reason = "no_corresponding_expected"
            fp_by_attribution[attribution] += 1
            if reason is not None:
                fp_reasons[reason] += 1
            record = {
                "prediction_event": event_no,
                "project": prediction["project"],
                "round": prediction["round"],
                "type": prediction["type"],
                "target": prediction.get("target"),
                "format": fmt,
                "format_scope": scope,
                "attribution": attribution,
                "reason": reason,
                "paired_expected_id": paired_expected_id,
                "target_overlap": overlap_value,
            }
            if prediction.get("source") is not None:
                record["source"] = prediction.get("source")
            fp_items.append(record)

        # 5) emit missed records for this bucket
        for expected_event in expected_events:
            if expected_event["event_id"] in matched_expected_ids:
                continue
            if expected_event["event_id"] in paired_expected:
                prediction, miss_reason, overlap_value = paired_expected[
                    expected_event["event_id"]
                ]
                paired_prediction_event = prediction["prediction_event"]
                paired_prediction_type = prediction["type"]
            else:
                miss_reason = "omitted"
                paired_prediction_event = None
                paired_prediction_type = None
                overlap_value = None
            miss_reasons[miss_reason] += 1
            missed_items.append(
                {
                    "expected_event_id": expected_event["event_id"],
                    "project": expected_event["project"],
                    "round": expected_event["round"],
                    "type": expected_event["type"],
                    "target": expected_event["target"],
                    "format": expected_event["format"],
                    "format_scope": expected_event["format_scope"],
                    "miss_reason": miss_reason,
                    "paired_prediction_event": paired_prediction_event,
                    "paired_prediction_type": paired_prediction_type,
                    "target_overlap": overlap_value,
                }
            )

        # 6) round row
        matched_count = len(matched_pairs)
        expected_count = len(expected_events)
        predicted_count = len(det_preds)
        assert expected_count - matched_count == len(unmatched_expected)
        assert predicted_count - matched_count == len(unmatched_preds)
        assert len(matched_pairs) == len(matched_expected_ids)
        round_row = {
            "project": bucket["project"],
            "round": bucket["round"],
            "role": bucket["role"],
            "control_kind": bucket["control_kind"],
        }
        round_row.update(metric_block(expected_count, predicted_count, matched_count))
        by_round_rows.append(round_row)

    # global metrics
    total_expected = sum(len(b["expected"]) for b in buckets.values())
    total_predicted = sum(
        1 for e in entries if e["classification"] == "determinate"
    )
    total_matched = sum(row["matched"] for row in by_round_rows)
    metrics = metric_block(total_expected, total_predicted, total_matched)

    # attribution partition assertions
    assert sum(fp_by_attribution.values()) == total_predicted - total_matched
    assert sum(fp_reasons.values()) == fp_by_attribution["false_positive"]
    assert sum(miss_reasons.values()) == total_expected - total_matched
    # dimensional partition assertions (all determinate predictions attributed once)
    assert sum(row["predicted"] for row in by_scope_counts.values()) == total_predicted
    assert sum(row["predicted"] for row in by_format_counts.values()) == total_predicted
    assert sum(row["predicted"] for row in by_domain_counts.values()) == total_predicted
    assert sum(row["matched"] for row in by_scope_counts.values()) == total_matched
    assert sum(row["matched"] for row in by_format_counts.values()) == total_matched
    assert sum(row["expected"] for row in by_scope_counts.values()) == total_expected
    assert sum(row["expected"] for row in by_format_counts.values()) == total_expected

    # by-type ordered as in taxonomy, then any unknown predicted types
    type_order = []
    for type_name in taxonomy["types"]:
        if type_name in by_type_counts:
            type_order.append(type_name)
    for type_name in sorted(by_type_counts):
        if type_name not in type_order:
            type_order.append(type_name)
    by_type = {
        type_name: metric_block(
            by_type_counts[type_name]["expected"],
            by_type_counts[type_name]["predicted"],
            by_type_counts[type_name]["matched"],
        )
        for type_name in type_order
    }

    # by-format in taxonomy order, then any extra inferred format labels
    format_order = [name for name in taxonomy["formats"] if name in by_format_counts]
    for name in sorted(by_format_counts):
        if name not in format_order:
            format_order.append(name)
    by_format = {
        name: metric_block(
            by_format_counts[name]["expected"],
            by_format_counts[name]["predicted"],
            by_format_counts[name]["matched"],
        )
        for name in format_order
    }

    # by format scope: supported / unfamiliar / unknown (only nonzero rows)
    scope_order = [name for name in FORMAT_SCOPES if name in by_scope_counts]
    for name in sorted(by_scope_counts):
        if name not in scope_order:
            scope_order.append(name)
    by_format_scope = {
        name: metric_block(
            by_scope_counts[name]["expected"],
            by_scope_counts[name]["predicted"],
            by_scope_counts[name]["matched"],
        )
        for name in scope_order
    }

    # by domain: expected domain order, then extras (e.g. "unknown")
    domain_order = []
    for bucket in buckets.values():
        domain = bucket["domain"]
        if domain not in domain_order:
            domain_order.append(domain)
    for name in sorted(by_domain_counts):
        if name not in domain_order:
            domain_order.append(name)
    by_domain = {
        name: metric_block(
            by_domain_counts.get(name, {"expected": 0, "predicted": 0, "matched": 0})["expected"],
            by_domain_counts.get(name, {"expected": 0, "predicted": 0, "matched": 0})["predicted"],
            by_domain_counts.get(name, {"expected": 0, "predicted": 0, "matched": 0})["matched"],
        )
        for name in domain_order
        if name in by_domain_counts
    }

    # by project: expected project order, then out-of-scope projects
    project_order = []
    for bucket in buckets.values():
        if bucket["project"] not in project_order:
            project_order.append(bucket["project"])
    by_project = {}
    for project_name in project_order:
        counts = by_project_counts.get(
            project_name, {"expected": 0, "predicted": 0, "matched": 0}
        )
        by_project[project_name] = metric_block(
            counts["expected"], counts["predicted"], counts["matched"]
        )

    return {
        "target_mode": mode,
        "metrics": metrics,
        "attribution": {
            "false_positives_by_attribution": fp_by_attribution,
            "false_positive_reasons": fp_reasons,
            "miss_reasons": miss_reasons,
        },
        "by_type": by_type,
        "by_project": by_project,
        "by_domain": by_domain,
        "by_format": by_format,
        "by_format_scope": by_format_scope,
        "by_round": by_round_rows,
        "missed": missed_items,
        "false_positives": fp_items,
    }


def round_diagnostics(buckets: dict, order: list[tuple[str, int]], entries: list[dict]) -> dict:
    det_by_bucket: dict[tuple[str, int], int] = {}
    for entry in entries:
        if entry["classification"] == "determinate":
            key = (entry["project"], entry["round"])
            det_by_bucket[key] = det_by_bucket.get(key, 0) + 1

    control_keys = [
        key
        for key in order
        if not buckets[key]["out_of_scope"] and buckets[key]["role"] == "control"
    ]
    baseline_keys = [
        key
        for key in order
        if not buckets[key]["out_of_scope"] and buckets[key]["role"] == "baseline"
    ]

    def count_fp(keys) -> tuple[int, int, int]:
        with_fp = sum(1 for key in keys if det_by_bucket.get(key, 0) > 0)
        total_fp = sum(det_by_bucket.get(key, 0) for key in keys)
        clean = len(keys) - with_fp
        return with_fp, total_fp, clean

    c_with, c_fp, c_clean = count_fp(control_keys)
    b_with, b_fp, b_clean = count_fp(baseline_keys)
    return {
        "control_rounds": len(control_keys),
        "control_rounds_with_false_positives": c_with,
        "control_false_positives": c_fp,
        "control_clean_rounds": c_clean,
        "control_clean_rate": ratio(c_clean, len(control_keys))
        if control_keys
        else None,
        "baseline_rounds": len(baseline_keys),
        "baseline_rounds_with_false_positives": b_with,
        "baseline_false_positives": b_fp,
        "baseline_clean_rounds": b_clean,
    }


def classify_entry_counts(entries: list[dict]) -> dict:
    counts = {"total": len(entries), "determinate": 0, "indeterminate": 0, "no_change": 0}
    for entry in entries:
        counts[entry["classification"]] += 1
    return counts


def build_indeterminate_summary(entries: list[dict], order: list[tuple[str, int]]) -> dict:
    indeterminates = [e for e in entries if e["classification"] == "indeterminate"]
    total = len(entries)
    by_project: dict[str, dict] = {}
    totals_by_project: dict[str, int] = {}
    for entry in entries:
        totals_by_project[entry["project"]] = totals_by_project.get(entry["project"], 0) + 1
    for entry in indeterminates:
        row = by_project.setdefault(
            entry["project"],
            {
                "count": 0,
                "total_entries": totals_by_project.get(entry["project"], 0),
            },
        )
        row["count"] += 1
    for row in by_project.values():
        row["ratio"] = ratio(row["count"], row["total_entries"])
    by_round: list[dict] = []
    totals_by_round: dict[tuple[str, int], int] = {}
    for entry in entries:
        key = (entry["project"], entry["round"])
        totals_by_round[key] = totals_by_round.get(key, 0) + 1
    for key in order:
        subset = [
            e
            for e in indeterminates
            if (e["project"], e["round"]) == key
        ]
        if not subset:
            continue
        by_round.append(
            {
                "project": key[0],
                "round": key[1],
                "count": len(subset),
                "total_entries": totals_by_round.get(key, 0),
            }
        )
    return {
        "count": len(indeterminates),
        "total_entries": total,
        "ratio": ratio(len(indeterminates), total) if total else None,
        "denominator": "all prediction entries (determinate + no_change + abstentions)",
        "by_project": by_project,
        "by_round": by_round,
        "entries": [
            {
                "prediction_event": e["prediction_event"],
                "project": e["project"],
                "round": e["round"],
                "type": e["type"],
                "target": e.get("target"),
                "source": e.get("source"),
                "indeterminate_flag": e["indeterminate_flag"],
                "status": e["status"],
            }
            for e in indeterminates
        ],
    }


def build_no_change_summary(entries: list[dict], buckets: dict, order: list[tuple[str, int]]) -> dict:
    no_change_entries = [e for e in entries if e["classification"] == "no_change"]
    roles = {"control": 0, "baseline": 0, "substantive": 0, "out_of_scope": 0}
    for entry in no_change_entries:
        bucket = buckets.get((entry["project"], entry["round"]))
        role = bucket["role"] if bucket else "out_of_scope"
        roles[role] = roles.get(role, 0) + 1
    control_keys = [
        key
        for key in order
        if not buckets[key]["out_of_scope"] and buckets[key]["role"] == "control"
    ]
    control_rounds_with_claim = {
        (e["project"], e["round"]) for e in no_change_entries
    } & set(control_keys)
    return {
        "count": len(no_change_entries),
        "on_control_rounds": roles.get("control", 0),
        "on_baseline_rounds": roles.get("baseline", 0),
        "on_substantive_rounds": roles.get("substantive", 0),
        "on_out_of_scope_rounds": roles.get("out_of_scope", 0),
        "control_rounds_with_no_change_claim": len(control_rounds_with_claim),
        "control_no_change_coverage": ratio(
            len(control_rounds_with_claim), len(control_keys)
        )
        if control_keys
        else None,
        "scored_in_precision_recall": False,
        "entries": [
            {
                "prediction_event": e["prediction_event"],
                "project": e["project"],
                "round": e["round"],
                "target": e.get("target"),
                "source": e.get("source"),
            }
            for e in no_change_entries
        ],
    }


def evaluate_prediction(
    entries: list[dict],
    warnings: list[str],
    expected: dict,
    taxonomy: dict,
    modes: list[str],
) -> dict:
    order, buckets = build_buckets(expected, entries)
    out_of_scope_keys = {key for key in order if buckets[key]["out_of_scope"]}
    out_of_scope_entries = [
        e for e in entries if (e["project"], e["round"]) in out_of_scope_keys
    ]
    all_warnings = list(warnings)
    if out_of_scope_entries:
        all_warnings.append(
            f"{len(out_of_scope_entries)} prediction entries reference project/round buckets not present in expected; determinate entries among them are false positives with reason 'out_of_scope'"
        )
    result = {
        "warnings": all_warnings,
        "entry_counts": classify_entry_counts(entries),
        "scope": {
            "out_of_scope_entries": len(out_of_scope_entries),
            "out_of_scope_buckets": [
                {"project": key[0], "round": key[1]}
                for key in order
                if buckets[key]["out_of_scope"]
            ],
        },
        "round_diagnostics": round_diagnostics(buckets, order, entries),
        "indeterminate": build_indeterminate_summary(entries, order),
        "no_change": build_no_change_summary(entries, buckets, order),
    }
    for mode in modes:
        result[mode] = score_mode(
            buckets,
            order,
            entries,
            mode,
            taxonomy,
            expected["project_scopes"],
        )
    return result


# ---------------------------------------------------------------------------
# freeze verification and inputs
# ---------------------------------------------------------------------------


def expected_root(expected_path: Path) -> Path:
    if expected_path.parent.name == "expected":
        return expected_path.parent.parent
    return expected_path.parent


def parse_freeze_file(freeze_path: Path) -> list[tuple[str, str]]:
    entries = []
    try:
        lines = freeze_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise FreezeError(f"cannot read freeze file {freeze_path}: {exc}") from exc
    for line_number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+)", stripped)
        if not match:
            raise FreezeError(
                f"{freeze_path} line {line_number}: expected '<sha256>  <relative-path>'"
            )
        entries.append((match.group(1).lower(), match.group(2).strip()))
    if not entries:
        raise FreezeError(f"freeze file {freeze_path} lists no files")
    return entries


def inspect_freeze(expected_path: Path, no_verify: bool) -> dict:
    root = expected_root(expected_path)
    freeze_path = root / "corpus.sha256"
    expected_rel = None
    try:
        expected_rel = expected_path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        expected_rel = None
    if not freeze_path.exists():
        return {
            "found": False,
            "verified": False,
            "skipped": True,
            "reason": f"corpus.sha256 not found next to expected root {root}",
            "freeze_file": None,
            "freeze_sha256": None,
            "files": {},
            "expected_listed": False,
        }
    entries = parse_freeze_file(freeze_path)
    freeze_sha = sha256_file(freeze_path)
    files = {}
    mismatches = []
    for declared_hash, rel_path in entries:
        rel = Path(rel_path)
        if rel.is_absolute() or ".." in rel.parts:
            raise FreezeError(
                f"freeze file {freeze_path} lists unsafe path: {rel_path!r}"
            )
        target = (root / rel).resolve()
        try:
            target.relative_to(root.resolve())
        except ValueError as exc:
            raise FreezeError(
                f"freeze file {freeze_path} lists path outside corpus root: {rel_path!r}"
            ) from exc
        files[rel_path] = declared_hash
        if not target.exists():
            mismatches.append(
                f"{rel_path}: listed in freeze file but missing"
            )
            continue
        actual = sha256_file(target)
        if actual != declared_hash:
            mismatches.append(
                f"{rel_path}: frozen {declared_hash}, actual {actual}"
            )
    expected_listed = expected_rel in files if expected_rel else False
    info = {
        "found": True,
        "verified": False,
        "skipped": bool(no_verify),
        "freeze_file": str(freeze_path),
        "freeze_sha256": freeze_sha,
        "files": files,
        "expected_listed": expected_listed,
        "expected_relative_path": expected_rel,
    }
    if no_verify:
        info["reason"] = "verification skipped by --no-verify-freeze"
        return info
    if mismatches:
        raise FreezeError(
            "corpus freeze verification failed:\n  " + "\n  ".join(mismatches)
        )
    if expected_rel and not expected_listed:
        raise FreezeError(
            f"expected file {expected_rel} is not listed in {freeze_path}; refusing to score against an unfrozen expected file"
        )
    info["verified"] = True
    return info


def build_inputs(expected: dict, expected_path: Path, taxonomy: dict, freeze: dict) -> dict:
    root = expected_root(expected_path)
    manifest_path = root / "corpus" / "manifest.json"
    comparison_path = root / "comparison_subset.json"
    return {
        "expected_file": str(expected_path),
        "expected_sha256": expected["sha256"],
        "corpus_version": expected.get("corpus_version"),
        "taxonomy_version": expected.get("taxonomy_version"),
        "corpus_freeze": freeze,
        "manifest_file": str(manifest_path) if manifest_path.exists() else None,
        "manifest_sha256": sha256_file(manifest_path) if manifest_path.exists() else None,
        "taxonomy_file": taxonomy["source"],
        "taxonomy_sha256": taxonomy["sha256"],
        "comparison_subset_file": str(comparison_path) if comparison_path.exists() else None,
        "comparison_subset_sha256": sha256_file(comparison_path) if comparison_path.exists() else None,
        "evaluator_file": str(Path(__file__).resolve()),
        "evaluator_sha256": sha256_file(Path(__file__).resolve()),
    }


# ---------------------------------------------------------------------------
# comparison and readable summary
# ---------------------------------------------------------------------------


def build_comparison(results: dict[str, dict], modes: list[str]) -> dict:
    labels = list(results)
    comparison = {"labels": labels, "first_label": labels[0] if labels else None}
    for mode in modes:
        metrics_by_label = {
            label: dict(results[label][mode]["metrics"]) for label in labels
        }
        delta_vs_first = {}
        if labels:
            base = metrics_by_label[labels[0]]
            for label in labels[1:]:
                current = metrics_by_label[label]
                delta = {}
                for metric in ("precision", "recall", "f1"):
                    base_value = base.get(metric)
                    current_value = current.get(metric)
                    delta[metric] = (
                        round(current_value - base_value, 6)
                        if base_value is not None and current_value is not None
                        else None
                    )
                delta_vs_first[label] = delta
        best_label = None
        best_value = None
        for label in labels:
            value = metrics_by_label[label].get("f1")
            if value is not None and (best_value is None or value > best_value):
                best_label = label
                best_value = value
        all_types: list[str] = []
        for label in labels:
            for type_name in results[label][mode]["by_type"]:
                if type_name not in all_types:
                    all_types.append(type_name)
        by_type_f1 = {
            type_name: {
                label: results[label][mode]["by_type"]
                .get(type_name, {})
                .get("f1")
                for label in labels
            }
            for type_name in all_types
        }
        all_scopes: list[str] = []
        for label in labels:
            for scope_name in results[label][mode]["by_format_scope"]:
                if scope_name not in all_scopes:
                    all_scopes.append(scope_name)
        by_scope_f1 = {
            scope_name: {
                label: results[label][mode]["by_format_scope"]
                .get(scope_name, {})
                .get("f1")
                for label in labels
            }
            for scope_name in all_scopes
        }
        comparison[mode] = {
            "metrics": metrics_by_label,
            "delta_vs_first": delta_vs_first,
            "best_by_f1": best_label,
            "by_type_f1": by_type_f1,
            "by_format_scope_f1": by_scope_f1,
        }
    return comparison


def fmt_num(value, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}"


def fmt_delta(value, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    return f"{value:+.{digits}f}"


def fmt_target(target) -> str:
    return json.dumps(target, ensure_ascii=False, sort_keys=True)


def limited(items: list, max_list: int) -> tuple[list, int]:
    if max_list and len(items) > max_list:
        return items[:max_list], len(items) - max_list
    return items, 0


def _print_metric_table(lines: list[str], title: str, rows: dict, key_header: str, width: int) -> None:
    lines.append(f"  {title}:")
    lines.append(
        f"    {key_header:<{width}} {'expected':>8} {'predicted':>9} {'matched':>7} "
        f"{'precision':>9} {'recall':>7} {'F1':>7} {'FP':>4} {'missed':>6}"
    )
    for key, row in rows.items():
        lines.append(
            f"    {key:<{width}} {row['expected']:>8} {row['predicted']:>9} {row['matched']:>7} "
            f"{fmt_num(row['precision']):>9} {fmt_num(row['recall']):>7} {fmt_num(row['f1']):>7} "
            f"{row['false_positives']:>4} {row['missed']:>6}"
        )


def format_summary(report: dict, max_list: int) -> str:
    lines: list[str] = []
    lines.append("Held-out research-event evaluation (event-level, v0.0.17)")
    lines.append("=" * 58)
    evaluator = report["evaluator"]
    lines.append(f"Evaluator: {evaluator['version']} (sha256 {evaluator['sha256']})")
    inputs = report["inputs"]
    lines.append(f"Corpus: {inputs.get('corpus_version') or 'n/a'}")
    lines.append(f"Expected: {inputs['expected_file']} (sha256 {inputs['expected_sha256']})")
    freeze = inputs["corpus_freeze"]
    if freeze.get("verified"):
        lines.append(
            f"Freeze: VERIFIED (corpus.sha256, fingerprint {freeze['freeze_sha256']})"
        )
    elif freeze.get("found"):
        lines.append(
            f"Freeze: NOT VERIFIED ({freeze.get('reason', 'unknown reason')}; fingerprint {freeze.get('freeze_sha256')})"
        )
    else:
        lines.append(f"Freeze: NOT VERIFIED ({freeze.get('reason', 'corpus.sha256 not found')})")
    if inputs.get("comparison_subset_sha256"):
        lines.append(
            f"Comparison subset: {inputs['comparison_subset_file']} (sha256 {inputs['comparison_subset_sha256']})"
        )
    lines.append(f"Target modes: {', '.join(report['modes'])}")
    for label, result in report["predictions"].items():
        lines.append(f"  {label}: {result['file']} (sha256 {result['sha256']})")
    lines.append("")

    # comparison
    comparison = report["comparison"]
    lines.append("Comparison (mode = strict or lenient)")
    lines.append("-" * 58)
    for mode in report["modes"]:
        mode_comp = comparison[mode]
        lines.append(f"[{mode}]")
        lines.append(
            f"  {'label':<10} {'expected':>8} {'predicted':>9} {'matched':>7} {'precision':>9} {'accuracy':>8} {'recall':>7} {'F1':>7}"
        )
        for label in comparison["labels"]:
            metrics = mode_comp["metrics"][label]
            lines.append(
                f"  {label:<10} {metrics['expected']:>8} {metrics['predicted']:>9} {metrics['matched']:>7} "
                f"{fmt_num(metrics['precision']):>9} {fmt_num(metrics['accuracy']):>8} {fmt_num(metrics['recall']):>7} {fmt_num(metrics['f1']):>7}"
            )
        if len(comparison["labels"]) > 1:
            first = comparison["first_label"]
            lines.append(f"  delta vs first ({first}):")
            for label, delta in mode_comp["delta_vs_first"].items():
                lines.append(
                    f"    {label}: precision {fmt_delta(delta['precision'])}, recall {fmt_delta(delta['recall'])}, F1 {fmt_delta(delta['f1'])}"
                )
        lines.append(f"  best_by_f1: {mode_comp['best_by_f1']}")
        lines.append(f"  by format scope F1: {json.dumps(mode_comp['by_format_scope_f1'], ensure_ascii=False)}")
    lines.append("")

    for label, result in report["predictions"].items():
        lines.append(f"=== Prediction {label} ===")
        lines.append(f"file: {result['file']}")
        counts = result["entry_counts"]
        lines.append(
            f"entries: total={counts['total']} determinate={counts['determinate']} indeterminate={counts['indeterminate']} no_change={counts['no_change']}"
        )
        if result["warnings"]:
            for warning in result["warnings"]:
                lines.append(f"WARNING: {warning}")
        diag = result["round_diagnostics"]
        lines.append(
            "round diagnostics: "
            f"control_rounds={diag['control_rounds']} "
            f"control_clean={diag['control_clean_rounds']}/{diag['control_rounds']} "
            f"(rate {fmt_num(diag['control_clean_rate'])}), "
            f"control_false_positives={diag['control_false_positives']}, "
            f"baseline_false_positives={diag['baseline_false_positives']}"
        )
        ind = result["indeterminate"]
        lines.append(
            f"indeterminate: {ind['count']}/{ind['total_entries']} entries = {fmt_num(ind['ratio'])} (denominator: all prediction entries)"
        )
        if ind["by_round"]:
            detail = ", ".join(
                f"{row['project']} r{row['round']}: {row['count']}/{row['total_entries']}"
                for row in ind["by_round"]
            )
            lines.append(f"  by round: {detail}")
        nc = result["no_change"]
        lines.append(
            "no_change (auxiliary, excluded from precision/recall): "
            f"count={nc['count']} control={nc['on_control_rounds']} baseline={nc['on_baseline_rounds']} "
            f"substantive={nc['on_substantive_rounds']} out_of_scope={nc['on_out_of_scope_rounds']} "
            f"control_coverage={fmt_num(nc['control_no_change_coverage'])}"
        )
        lines.append("")

        for mode in report["modes"]:
            scored = result[mode]
            metrics = scored["metrics"]
            attr = scored["attribution"]
            lines.append(f"[{label} / {mode}]")
            lines.append(
                f"  metrics: expected={metrics['expected']} predicted={metrics['predicted']} matched={metrics['matched']} "
                f"precision={fmt_num(metrics['precision'])} accuracy={fmt_num(metrics['accuracy'])} "
                f"recall={fmt_num(metrics['recall'])} F1={fmt_num(metrics['f1'])}"
            )
            fpa = attr["false_positives_by_attribution"]
            fpr = attr["false_positive_reasons"]
            mr = attr["miss_reasons"]
            lines.append(
                "  attribution: "
                f"type_error={fpa['type_error']} target_error={fpa['target_error']} "
                f"type_and_target_error={fpa['type_and_target_error']} false_positive={fpa['false_positive']}"
            )
            lines.append(
                "  false-positive reasons: "
                f"control_round={fpr['control_round']} baseline_round={fpr['baseline_round']} "
                f"out_of_scope={fpr['out_of_scope']} duplicate={fpr['duplicate']} "
                f"no_corresponding_expected={fpr['no_corresponding_expected']}"
            )
            lines.append(
                "  misses by reason: "
                f"type_error={mr['type_error']} target_error={mr['target_error']} "
                f"type_and_target_error={mr['type_and_target_error']} omitted={mr['omitted']}"
            )
            _print_metric_table(lines, "by format scope", scored["by_format_scope"], "scope", 12)
            _print_metric_table(lines, "by format", scored["by_format"], "format", 34)
            _print_metric_table(lines, "by domain", scored["by_domain"], "domain", 25)
            _print_metric_table(lines, "by type", scored["by_type"], "type", 27)
            _print_metric_table(lines, "by project", scored["by_project"], "project", 25)
            lines.append(
                "  rounds with false positives/misses, plus baseline/control rounds (full table in JSON):"
            )
            lines.append(
                f"    {'project':<25} {'rnd':>3} {'role':<11} {'exp':>4} {'pred':>4} {'match':>5} {'FP':>3} {'miss':>4} {'precision':>9} {'recall':>7} {'F1':>6}"
            )
            for row in scored["by_round"]:
                if (
                    row["false_positives"] == 0
                    and row["missed"] == 0
                    and row["role"] == "substantive"
                ):
                    continue
                lines.append(
                    f"    {row['project']:<25} {row['round']:>3} {row['role']:<11} {row['expected']:>4} {row['predicted']:>4} "
                    f"{row['matched']:>5} {row['false_positives']:>3} {row['missed']:>4} "
                    f"{fmt_num(row['precision']):>9} {fmt_num(row['recall']):>7} {fmt_num(row['f1']):>6}"
                )

            missed = scored["missed"]
            lines.append(f"  missed expected events ({len(missed)}):")
            shown, hidden = limited(missed, max_list)
            for item in shown:
                paired = (
                    f"#{item['paired_prediction_event']} ({item['paired_prediction_type']})"
                    if item["paired_prediction_event"] is not None
                    else "-"
                )
                lines.append(
                    f"    - {item['expected_event_id']} | {item['type']} | {item['format_scope']}/{item['format']} | "
                    f"target={fmt_target(item['target'])} | reason={item['miss_reason']} | paired_prediction={paired}"
                )
            if hidden:
                lines.append(f"    ... {hidden} more (see JSON)")

            fps = scored["false_positives"]
            lines.append(f"  false-positive predictions ({len(fps)}):")
            shown, hidden = limited(fps, max_list)
            for item in shown:
                paired = item["paired_expected_id"] or "-"
                reason = item["reason"] or "-"
                lines.append(
                    f"    - #{item['prediction_event']} | {item['project']} r{item['round']} | {item['type']} | "
                    f"{item['format_scope']}/{item['format']} | target={fmt_target(item['target'])} | "
                    f"attribution={item['attribution']} | reason={reason} | paired_expected={paired}"
                )
            if hidden:
                lines.append(f"    ... {hidden} more (see JSON)")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def derive_labels(paths: list[Path], explicit: list[str] | None) -> list[str]:
    if explicit is not None:
        if len(explicit) != len(paths):
            raise EvalError(
                f"--labels count ({len(explicit)}) must equal --predictions count ({len(paths)})"
            )
        labels = [label.strip() for label in explicit]
        if any(not label for label in labels):
            raise EvalError("--labels must not contain empty labels")
        if len(set(labels)) != len(labels):
            raise EvalError("--labels must be unique")
        return labels
    labels: list[str] = []
    seen: set[str] = set()
    for path in paths:
        base = path.stem or "prediction"
        candidate = base
        counter = 2
        while candidate in seen:
            candidate = f"{base}-{counter}"
            counter += 1
        seen.add(candidate)
        labels.append(candidate)
    return labels


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Score event-level predictions against the held-out v0.0.17 corpus.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Output: a readable summary is printed to stdout by default; the full JSON report is\n"
            "written with --json-out. If --json-out is omitted, the JSON report is printed to stdout\n"
            "after the summary; use --quiet to print only the JSON. Missed/false-positive lists expose\n"
            "expected labels, so score only after predictions are final. The report adds breakdowns by\n"
            "format_scope (supported/unfamiliar), format, domain and project to the v0.0.16 metrics."
        ),
    )
    parser.add_argument(
        "--expected",
        default=str(DEFAULT_EXPECTED),
        help=f"expected events JSON (default: {DEFAULT_EXPECTED})",
    )
    parser.add_argument(
        "--predictions",
        nargs="+",
        required=True,
        metavar="PATH",
        help="one or more predictions JSON files (A/B/C or versions)",
    )
    parser.add_argument(
        "--labels",
        nargs="+",
        metavar="LABEL",
        help="optional labels for the prediction files (default: file stems)",
    )
    parser.add_argument(
        "--mode",
        choices=["strict", "lenient", "both"],
        default="both",
        help="target matching mode (default: both)",
    )
    parser.add_argument(
        "--taxonomy",
        default=str(DEFAULT_TAXONOMY),
        help=f"taxonomy JSON (default: {DEFAULT_TAXONOMY})",
    )
    parser.add_argument(
        "--json-out",
        metavar="PATH",
        help="write the full JSON report to PATH",
    )
    parser.add_argument(
        "--summary-out",
        metavar="PATH",
        help="write the readable summary to PATH",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="suppress the readable summary on stdout",
    )
    parser.add_argument(
        "--max-list",
        type=int,
        default=30,
        metavar="N",
        help="max missed/false-positive items printed per list in the summary; 0 = unlimited (default: 30)",
    )
    parser.add_argument(
        "--no-verify-freeze",
        action="store_true",
        help="skip corpus.sha256 verification (the report still records the freeze fingerprint)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.max_list < 0:
        print("error: --max-list must be >= 0", file=sys.stderr)
        return 2
    expected_path = Path(args.expected)
    prediction_paths = [Path(p) for p in args.predictions]
    explicit_taxonomy = args.taxonomy != str(DEFAULT_TAXONOMY)
    try:
        labels = derive_labels(prediction_paths, args.labels)
        taxonomy = load_taxonomy(Path(args.taxonomy), explicit_taxonomy)
        expected = load_expected(expected_path, taxonomy)
        freeze = inspect_freeze(expected_path, args.no_verify_freeze)
        modes = ["strict", "lenient"] if args.mode == "both" else [args.mode]
        results: dict[str, dict] = {}
        for label, path in zip(labels, prediction_paths):
            loaded = load_predictions(path, taxonomy)
            evaluated = evaluate_prediction(
                loaded["entries"],
                loaded["warnings"],
                expected,
                taxonomy,
                modes,
            )
            results[label] = {
                "label": label,
                "file": str(path),
                "sha256": loaded["sha256"],
                **evaluated,
            }
        report = {
            "schema_version": REPORT_SCHEMA,
            "evaluator": {
                "name": "evaluate.py",
                "version": EVALUATOR_VERSION,
                "sha256": sha256_file(Path(__file__).resolve()),
            },
            "inputs": build_inputs(expected, expected_path, taxonomy, freeze),
            "modes": modes,
            "scoring": {
                "target_matching": {
                    "strict": "exact type and exact canonical identity facets",
                    "lenient": "exact type and lenient identity facets (path suffix, field suffix, call/model/column normalization, paths superset)",
                },
                "precision_accuracy": "matched / predicted",
                "recall": "matched / expected",
                "f1": "2 * matched / (expected + predicted)",
                "indeterminate_ratio_denominator": "all prediction entries",
                "no_change": "auxiliary; excluded from precision/recall",
                "format_attribution": (
                    "matched predictions inherit the matched expected event's format and format_scope; "
                    "unmatched predictions are inferred from target (question -> questions_json, "
                    "claim -> claims_json, cross_file -> composite from paths, otherwise target path), "
                    "falling back to the project track and then 'unknown'"
                ),
                "breakdowns": (
                    "by_type, by_project, by_domain, by_format, by_format_scope; every determinate "
                    "prediction is attributed to exactly one format/scope/domain/project bucket, so "
                    "predicted/matched totals partition across each breakdown"
                ),
            },
            "predictions": results,
            "comparison": build_comparison(results, modes),
        }
        summary = format_summary(report, args.max_list)
        if args.summary_out:
            summary_path = Path(args.summary_out)
            summary_path.parent.mkdir(parents=True, exist_ok=True)
            summary_path.write_text(summary, encoding="utf-8", newline="\n")
        if args.json_out:
            json_path = Path(args.json_out)
            json_path.parent.mkdir(parents=True, exist_ok=True)
            json_path.write_text(jdump(report) + "\n", encoding="utf-8", newline="\n")
        if not args.quiet:
            print(summary, end="")
        if not args.json_out:
            if not args.quiet:
                print("\n=== JSON REPORT ===")
            print(jdump(report))
        return 0
    except FreezeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    except EvalError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
