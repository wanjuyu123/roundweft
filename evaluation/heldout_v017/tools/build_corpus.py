#!/usr/bin/env python3
"""Deterministic builder for the held-out v0.0.17 research-event corpus.

LABEL-BEARING / BLIND-EVALUATION WARNING
========================================
This script constructs the corpus snapshots *and* the event-level expected
labels.  It must not be read or executed by anyone building a predictor until
predictions for ``heldout-v017-r1`` have been frozen.  The manifest, taxonomy,
README and evaluate.py are the safe authoring contract; this file is not.

Usage:
    python evaluation/heldout_v017/tools/build_corpus.py
    python evaluation/heldout_v017/tools/build_corpus.py --skip-package

It writes:
    evaluation/heldout_v017/corpus/manifest.json
    evaluation/heldout_v017/expected/expected_events.json
    evaluation/heldout_v017/taxonomy.json
    evaluation/heldout_v017/corpus.sha256
    evaluation/heldout_v017/comparison_subset.json   (label-bearing)
    evaluation/heldout_v017/package.sha256           (unless --skip-package)
    build/heldout-v017/materialized/...              (derived snapshots)
    build/heldout-v017/build_summary.json            (aggregate counts only)
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import shutil
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path

CORPUS_VERSION = "heldout-v017-r1"
TAXONOMY_VERSION = "1.1"
MANIFEST_SCHEMA = "roundweft-heldout-corpus/1"
COMPARISON_SCHEMA = "roundweft-heldout-comparison-subset/1"
COMPARISON_PROJECTS = ["mat_battery_screening", "lingo_diachronic_drift"]

TOOLS_DIR = Path(__file__).resolve().parent
CORPUS_ROOT = TOOLS_DIR.parent
REPO_ROOT = CORPUS_ROOT.parents[1]
BUILD_ROOT = REPO_ROOT / "build" / "heldout-v017"

NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
ABSENT = object()

# ---------------------------------------------------------------------------
# taxonomy
# ---------------------------------------------------------------------------

TYPE_ORDER = [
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
    "no_change",
    "indeterminate",
]

TYPES = {
    "numeric_added": {
        "counts_as": "event",
        "description": "Numeric result field absent previously in an existing results file, numeric now.",
        "target": ["path", "field"],
    },
    "numeric_modified": {
        "counts_as": "event",
        "description": "Numeric result field changes to a different numeric value not held earlier for that field.",
        "target": ["path", "field"],
    },
    "numeric_became_empty": {
        "counts_as": "event",
        "description": "Numeric result field becomes empty (null, empty element/cell or empty string).",
        "target": ["path", "field"],
    },
    "numeric_from_empty": {
        "counts_as": "event",
        "description": "Empty result field becomes numeric.",
        "target": ["path", "field"],
    },
    "historical_result_restored": {
        "counts_as": "event",
        "description": "Numeric result field returns to a numeric value the field held in an earlier round.",
        "target": ["path", "field"],
    },
    "row_deleted": {
        "counts_as": "event",
        "description": "Row removed from a data table (CSV/TSV under data/); row_key is the first-column identifier.",
        "target": ["path", "row_key"],
    },
    "column_deleted": {
        "counts_as": "event",
        "description": "Column removed from a data table (CSV/TSV under data/).",
        "target": ["path", "column"],
    },
    "file_deleted": {
        "counts_as": "event",
        "description": "File present in the previous snapshot is absent in the current snapshot.",
        "target": ["path"],
    },
    "method_changed": {
        "counts_as": "event",
        "description": "Analysis method/spec lever changes. field is the edited code identifier, config key or protocol parameter key.",
        "target": ["path", "field"],
    },
    "model_definition_changed": {
        "counts_as": "event",
        "description": "Same primary estimator class, changed definition/hyperparameters in analysis code. model is the estimator class.",
        "target": ["path", "model"],
    },
    "model_replaced": {
        "counts_as": "event",
        "description": "Primary/promoted model role is replaced by another estimator class, including through an alias/reassignment.",
        "target": ["path", "model"],
    },
    "model_call_changed": {
        "counts_as": "event",
        "description": "A fit or predict call switches to a model of another class while the primary model is unchanged. call is fit or predict; model is the class now invoked.",
        "target": ["path", "call", "model"],
    },
    "cross_file_related": {
        "counts_as": "event",
        "description": "Same metric and same numeric before/after values in at least two eligible files in one round; additive to base numeric events.",
        "target": ["metric", "paths"],
    },
    "result_superseded": {
        "counts_as": "event",
        "description": "A previously reported result is explicitly marked superseded; target is the superseded result location, not the superseding artifact.",
        "target": ["path", "field"],
    },
    "rollback_candidate": {
        "counts_as": "event",
        "description": "Analysis code/config file is restored byte-for-byte to an earlier round version.",
        "target": ["path"],
    },
    "protocol_restored": {
        "counts_as": "event",
        "description": "Protocol document under protocol/ is restored byte-for-byte to an earlier round version.",
        "target": ["path"],
    },
    "conclusion_changed": {
        "counts_as": "event",
        "description": "A recorded claim changes status or substantive statement in report/claims.json.",
        "target": ["path", "claim"],
    },
    "question_persistent": {
        "counts_as": "event",
        "description": "An open question stays open across consecutive rounds and receives a new unresolved note.",
        "target": ["question"],
    },
    "no_change": {
        "counts_as": "auxiliary",
        "description": "Predictor's explicit no-research-event assertion; never expected and not scored.",
        "target": [],
    },
    "indeterminate": {
        "counts_as": "abstention",
        "description": "Predictor cannot judge; counted only in the indeterminate ratio.",
        "target": [],
    },
}

TYPE_FAMILIES = {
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

FORMATS = {
    # supported formats
    "csv": {
        "scope": "supported",
        "description": "CSV data table under data/ (deletion events) or single-row numeric results table under results/.",
    },
    "tsv": {
        "scope": "supported",
        "description": "TSV data table under data/ (deletion events) or single-row numeric results table under results/.",
    },
    "json_nested": {
        "scope": "supported",
        "description": "JSON results file under results/ with numeric metrics, possibly nested.",
    },
    "markdown_table": {
        "scope": "supported",
        "description": "Markdown result table under report/ (narrative; participates in cross-file relations only).",
    },
    "claims_json": {
        "scope": "supported",
        "description": "Structured claims in report/claims.json.",
    },
    "questions_json": {
        "scope": "supported",
        "description": "Structured open questions in notes/questions.json.",
    },
    "protocol_md": {
        "scope": "supported",
        "description": "Markdown protocol document under protocol/ whose bullet parameters are method levers.",
    },
    "config_yaml": {
        "scope": "supported",
        "description": "Flat YAML configuration under config/ whose keys are method levers.",
    },
    "config_toml": {
        "scope": "supported",
        "description": "Flat TOML configuration under config/ whose keys are method levers.",
    },
    "config_json": {
        "scope": "supported",
        "description": "Flat JSON configuration under config/ whose keys are method levers.",
    },
    "python": {
        "scope": "supported",
        "description": "Python analysis/model code under src/ (AST-level method and model changes).",
    },
    "cross_format_csv_json": {
        "scope": "supported",
        "description": "Cross-format relation between a CSV results table and a JSON results file.",
    },
    "cross_format_json_markdown": {
        "scope": "supported",
        "description": "Cross-format relation between a JSON results file and a Markdown result table.",
    },
    "cross_format_json_markdown_tsv": {
        "scope": "supported",
        "description": "Cross-format relation among a JSON results file, a Markdown result table and a TSV results table.",
    },
    # unfamiliar formats
    "r": {
        "scope": "unfamiliar",
        "description": "R analysis/model code under analysis/ (method and model changes are not promised to be parsed by v0.0.17).",
    },
    "yaml_results": {
        "scope": "unfamiliar",
        "description": "YAML numeric results under results/ (numeric lifecycle is labeled but YAML results are not promised to be parsed by v0.0.17).",
    },
    "xml_results": {
        "scope": "unfamiliar",
        "description": "XML numeric results under results/ (numeric lifecycle is labeled but XML results are not promised to be parsed by v0.0.17).",
    },
    "latex_table": {
        "scope": "unfamiliar",
        "description": "LaTeX result table under report/ (narrative; participates in cross-file relations only).",
    },
    "cross_format_latex_yaml": {
        "scope": "unfamiliar",
        "description": "Cross-format relation between a LaTeX result table and a YAML results file.",
    },
    "cross_format_latex_xml": {
        "scope": "unfamiliar",
        "description": "Cross-format relation between a LaTeX result table and an XML results file.",
    },
}

CONTROL_KINDS = ["format_only", "docs_only", "no_change", "seed_or_rerun_only"]


def build_taxonomy() -> dict:
    return {
        "taxonomy_version": TAXONOMY_VERSION,
        "corpus_version": CORPUS_VERSION,
        "description": (
            "v0.0.17 event taxonomy: the 18 determinate event types of v0.0.16 "
            "plus the no_change/indeterminate auxiliary types; formats and "
            "format scopes are metadata for stratified scoring and do not add "
            "event types or target identity keys."
        ),
        "types": TYPES,
        "type_families": TYPE_FAMILIES,
        "abstention_types": ["indeterminate"],
        "abstention_aliases": ["unknown"],
        "abstention_statuses": ["indeterminate", "unknown", "abstain", "abstention"],
        "auxiliary_types": ["no_change"],
        "control_kinds": CONTROL_KINDS,
        "format_scopes": ["supported", "unfamiliar"],
        "formats": FORMATS,
        "cross_format_components": {
            "cross_format_csv_json": ["csv", "json"],
            "cross_format_json_markdown": ["json", "markdown"],
            "cross_format_json_markdown_tsv": ["json", "markdown", "tsv"],
            "cross_format_latex_yaml": ["latex", "yaml"],
            "cross_format_latex_xml": ["latex", "xml"],
        },
    }


# ---------------------------------------------------------------------------
# serialization helpers
# ---------------------------------------------------------------------------


def num_text(value) -> str:
    if isinstance(value, Decimal):
        text = format(value.normalize(), "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    raise TypeError(f"not a number: {value!r}")


def json_text(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def results_json(analysis: str, metrics: dict, status: dict | None = None) -> str:
    doc = {"analysis": analysis, "metrics": metrics}
    if status is not None:
        doc["status"] = status
    return json_text(doc)


def config_json_text(kv: dict) -> str:
    return json.dumps(kv, indent=2, ensure_ascii=False) + "\n"


def config_yaml_text(header: str, kv: dict) -> str:
    lines = [f"# {header}"]
    for key, value in kv.items():
        lines.append(f"{key}: {value}")
    return "\n".join(lines) + "\n"


def config_toml_text(header: str, kv: dict) -> str:
    lines = [f"# {header}"]
    for key, value in kv.items():
        lines.append(f"{key} = {value}")
    return "\n".join(lines) + "\n"


def protocol_text(title: str, intro: list[str], params: dict) -> str:
    lines = [f"# {title}", "", "## Scope", ""]
    lines.extend(intro)
    lines.extend(["", "## Parameters", ""])
    for key, value in params.items():
        lines.append(f"- `{key}`: {value}")
    return "\n".join(lines) + "\n"


def _yaml_scalar(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return num_text(value)
    return str(value)


def _emit_yaml_mapping(mapping: dict, indent: int) -> list[str]:
    out = []
    for key, value in mapping.items():
        if isinstance(value, dict):
            out.append(" " * indent + f"{key}:")
            out.extend(_emit_yaml_mapping(value, indent + 2))
        else:
            out.append(" " * indent + f"{key}: {_yaml_scalar(value)}")
    return out


def results_yaml(analysis: str, metrics: dict) -> str:
    lines = [f"analysis: {analysis}", "metrics:"]
    lines.extend(_emit_yaml_mapping(metrics, 2))
    return "\n".join(lines) + "\n"


def _emit_xml_mapping(mapping: dict, indent: int) -> list[str]:
    out = []
    for key, value in mapping.items():
        pad = " " * indent
        if isinstance(value, dict):
            out.append(f"{pad}<{key}>")
            out.extend(_emit_xml_mapping(value, indent + 2))
            out.append(f"{pad}</{key}>")
        elif value is None:
            out.append(f"{pad}<{key}></{key}>")
        else:
            out.append(f"{pad}<{key}>{num_text(value)}</{key}>")
    return out


def results_xml(analysis: str, metrics: dict) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<results analysis="{analysis}">',
        "  <metrics>",
    ]
    lines.extend(_emit_xml_mapping(metrics, 4))
    lines.extend(["  </metrics>", "</results>"])
    return "\n".join(lines) + "\n"


def _csv_cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return num_text(value)
    return str(value)


def csv_table(header: list[str], rows: list[list], delimiter: str = ",") -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([_csv_cell(cell) for cell in row])
    return buf.getvalue()


def md_table_text(title: str, header: list[str], row: list, aligns: list[str] | None = None) -> str:
    cols = len(header)
    if aligns is None:
        aligns = ["---"] + ["---:"] * (cols - 1)
    lines = [
        f"# {title}",
        "",
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(aligns) + " |",
        "| " + " | ".join(_csv_cell(cell) for cell in row) + " |",
    ]
    return "\n".join(lines) + "\n"


def _tex_escape_header(text: str) -> str:
    return text.replace("_", r"\_")


def tex_table_text(caption: str, header: list[str], row: list) -> str:
    cols = len(header)
    spec = "l" + "r" * (cols - 1)
    head = " & ".join(_tex_escape_header(h) for h in header) + r" \\"
    body = " & ".join(_csv_cell(cell) for cell in row) + r" \\"
    lines = [
        r"\begin{table}[ht]",
        r"\centering",
        f"\\begin{{tabular}}{{{spec}}}",
        r"\hline",
        head,
        r"\hline",
        body,
        r"\hline",
        r"\end{tabular}",
        f"\\caption{{{caption}}}",
        r"\end{table}",
    ]
    return "\n".join(lines) + "\n"


def claims_text(claims: list[dict]) -> str:
    return json_text({"claims": claims})


def questions_text(questions: list[dict]) -> str:
    return json_text({"questions": questions})


# ---------------------------------------------------------------------------
# parsing helpers (builder side; the validator has an independent implementation)
# ---------------------------------------------------------------------------


def _state_from_text(text: str):
    stripped = (text or "").strip()
    if stripped == "" or stripped.lower() in {"null", "none"}:
        return None
    if not NUMBER_RE.fullmatch(stripped):
        raise ValueError(f"not a numeric/empty metric token: {text!r}")
    return Decimal(stripped)


def _flatten_leaf_mapping(mapping: dict, prefix: tuple = ()) -> dict:
    out = {}
    if not isinstance(mapping, dict):
        raise ValueError("metrics must be a mapping")
    for key, value in mapping.items():
        if not isinstance(key, str) or not key:
            raise ValueError("invalid metric key")
        path = prefix + (key,)
        if isinstance(value, dict):
            out.update(_flatten_leaf_mapping(value, path))
        else:
            out[".".join(path)] = value
    return out


def _flatten_json_metrics(mapping: dict) -> dict:
    out = {}
    for metric, value in _flatten_leaf_mapping(mapping).items():
        if value is None or value == "":
            out[metric] = None
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"metrics.{metric} must be numeric or empty, got {value!r}")
        else:
            out[metric] = Decimal(str(value))
    return out


def _flatten_json_status(mapping: dict) -> dict:
    out = {}
    for metric, value in _flatten_leaf_mapping(mapping).items():
        if not isinstance(value, str):
            raise ValueError(f"status.{metric} must be a string")
        out[metric] = value.strip().lower()
    return out


def parse_yaml_subset(text: str) -> dict:
    root: dict = {}
    stack: list[tuple[int, dict]] = [(-1, root)]
    for raw in text.splitlines():
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        if ":" not in line:
            raise ValueError(f"bad YAML line: {raw!r}")
        key, _, rest = line.partition(":")
        key = key.strip()
        rest = rest.strip()
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if rest == "":
            node: dict = {}
            parent[key] = node
            stack.append((indent, node))
        elif rest.lower() in {"null", "~"}:
            parent[key] = None
        elif NUMBER_RE.fullmatch(rest):
            parent[key] = Decimal(rest)
        else:
            parent[key] = rest.strip("\"'")
    return root


def _metrics_from_mapping(mapping: dict) -> dict:
    out = {}
    for metric, value in _flatten_leaf_mapping(mapping).items():
        if value is None:
            out[metric] = None
        elif isinstance(value, Decimal):
            out[metric] = value
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            out[metric] = Decimal(str(value))
        else:
            raise ValueError(f"metrics.{metric} must be numeric or empty, got {value!r}")
    return out


def parse_xml_metrics(text: str) -> dict:
    root = ET.fromstring(text)
    metrics_elem = root.find("metrics")
    if metrics_elem is None:
        raise ValueError("XML results have no <metrics> element")
    out: dict = {}

    def walk(elem, prefix):
        for child in list(elem):
            tag = child.tag
            if not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z_][\w.\-]*", tag):
                raise ValueError(f"bad XML metric element name: {tag!r}")
            path = prefix + [tag]
            if len(child) == 0:
                out[".".join(path)] = _state_from_text(child.text or "")
            else:
                walk(child, path)

    walk(metrics_elem, [])
    return out


def parse_single_row_metrics(text: str, delimiter: str) -> tuple[dict, list[str], str]:
    rows = [row for row in csv.reader(text.splitlines(), delimiter=delimiter) if row]
    if len(rows) < 2:
        raise ValueError("results table must contain a header and one data row")
    header = [cell.strip() for cell in rows[0]]
    data_rows = rows[1:]
    if len(data_rows) != 1:
        raise ValueError("results CSV/TSV must be a single-row metric table")
    if len(data_rows[0]) != len(header):
        raise ValueError("results table row width does not match header")
    out = {}
    for index in range(1, len(header)):
        name = header[index]
        if not name or name in out:
            raise ValueError(f"invalid or duplicate result column: {name!r}")
        out[name] = _state_from_text(data_rows[0][index])
    return out, header, data_rows[0][0].strip()


def parse_data_table(text: str, delimiter: str) -> tuple[list[str], list[list[str]]]:
    rows = [row for row in csv.reader(text.splitlines(), delimiter=delimiter) if row]
    if not rows:
        raise ValueError("empty data table")
    header = [cell.strip() for cell in rows[0]]
    data = rows[1:]
    for row in data:
        if len(row) != len(header):
            raise ValueError("data row width does not match header")
    return header, data


def parse_md_table_metrics(text: str):
    blocks: list[list[list[str]]] = []
    current: list[list[str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("|") and line.endswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            current.append(cells)
        else:
            if current:
                blocks.append(current)
                current = []
    if current:
        blocks.append(current)
    tables = []
    for block in blocks:
        if len(block) < 3:
            continue
        header = block[0]
        sep = block[1]
        data = block[2:]
        tables.append((header, sep, data))
    if len(tables) != 1:
        return None
    header, sep, data = tables[0]
    if len(data) != 1:
        return None
    if len(header) != len(sep) or any(not re.fullmatch(r":?-{3,}:?", cell) for cell in sep):
        return None
    row = data[0]
    if len(row) != len(header):
        return None
    metrics = {}
    for index in range(1, len(header)):
        name = header[index].strip().strip("`").replace("**", "")
        try:
            metrics[name] = _state_from_text(row[index])
        except ValueError:
            return None
    return metrics


def parse_tex_table_metrics(text: str):
    match = re.search(r"\\begin\{tabular\}\{[^}]*\}(.*?)\\end\{tabular\}", text, re.S)
    if not match:
        return None
    body = match.group(1)
    lines = []
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line == r"\hline":
            continue
        if line.endswith(r"\\"):
            line = line[:-2].strip()
        lines.append(line)
    if len(lines) != 2:
        return None
    header = [cell.strip() for cell in lines[0].split("&")]
    row = [cell.strip() for cell in lines[1].split("&")]
    if len(header) != len(row) or len(header) < 2:
        return None
    metrics = {}
    for index in range(1, len(header)):
        name = header[index].replace(r"\_", "_").replace(r"\&", "&").replace(r"\%", "%")
        name = name.strip().strip("`").replace("**", "")
        try:
            metrics[name] = _state_from_text(row[index])
        except ValueError:
            return None
    return metrics


def result_file_state(path: str, text: str):
    """Return (metrics, header_or_None, superseded_metric_set)."""
    suffix = Path(path).suffix.lower()
    if suffix == ".json":
        doc = json.loads(text)
        metrics = _flatten_json_metrics(doc.get("metrics", {}))
        superseded = set()
        if "status" in doc:
            status = _flatten_json_status(doc["status"])
            unknown = set(status) - set(metrics)
            if unknown:
                raise ValueError(f"status entries without metrics in {path}: {sorted(unknown)}")
            superseded = {name for name, value in status.items() if value == "superseded"}
        return metrics, None, superseded
    if suffix in {".yaml", ".yml"}:
        doc = parse_yaml_subset(text)
        metrics = _metrics_from_mapping(doc.get("metrics", {}))
        return metrics, None, set()
    if suffix == ".xml":
        return parse_xml_metrics(text), None, set()
    if suffix == ".csv":
        metrics, header, _ = parse_single_row_metrics(text, ",")
        return metrics, header, set()
    if suffix == ".tsv":
        metrics, header, _ = parse_single_row_metrics(text, "\t")
        return metrics, header, set()
    raise ValueError(f"unsupported results suffix: {path}")


def table_metrics(path: str, text: str):
    suffix = Path(path).suffix.lower()
    if suffix == ".md":
        return parse_md_table_metrics(text)
    if suffix == ".tex":
        return parse_tex_table_metrics(text)
    return None


# ---------------------------------------------------------------------------
# format and path conventions
# ---------------------------------------------------------------------------


def format_for_path(path: str) -> str:
    if path == "report/claims.json":
        return "claims_json"
    if path == "notes/questions.json":
        return "questions_json"
    suffix = Path(path).suffix.lower()
    if path.startswith("results/"):
        return {
            ".json": "json_nested",
            ".csv": "csv",
            ".tsv": "tsv",
            ".yaml": "yaml_results",
            ".yml": "yaml_results",
            ".xml": "xml_results",
        }[suffix]
    if path.startswith("data/"):
        if suffix == ".csv":
            return "csv"
        if suffix == ".tsv":
            return "tsv"
    if path.startswith("report/"):
        if suffix == ".md":
            return "markdown_table"
        if suffix == ".tex":
            return "latex_table"
    if path.startswith("protocol/"):
        if suffix == ".md":
            return "protocol_md"
    if path.startswith("config/"):
        return {
            ".yaml": "config_yaml",
            ".yml": "config_yaml",
            ".toml": "config_toml",
            ".json": "config_json",
        }[suffix]
    if suffix == ".py":
        return "python"
    if suffix in {".r", ".R"}:
        return "r"
    raise ValueError(f"no format for event-bearing path: {path}")


def is_result_path(path: str) -> bool:
    return path.startswith("results/") and Path(path).suffix.lower() in {
        ".json",
        ".csv",
        ".tsv",
        ".yaml",
        ".yml",
        ".xml",
    }


def is_data_path(path: str) -> bool:
    return path.startswith("data/") and Path(path).suffix.lower() in {".csv", ".tsv"}


def is_narrative_table_path(path: str) -> bool:
    return path.startswith("report/") and Path(path).suffix.lower() in {".md", ".tex"}


def is_rollback_eligible(path: str) -> bool:
    suffix = Path(path).suffix
    if path.startswith("src/") and suffix == ".py":
        return True
    if path.startswith("analysis/") and suffix in {".R", ".r"}:
        return True
    if path.startswith("config/") and suffix.lower() in {".yaml", ".yml", ".toml", ".json"}:
        return True
    return False


def is_protocol_path(path: str) -> bool:
    return path.startswith("protocol/") and Path(path).suffix.lower() == ".md"


def metric_field(path: str, metric: str) -> str:
    if path.startswith("results/") and Path(path).suffix.lower() in {".json", ".yaml", ".yml", ".xml"}:
        return "metrics." + metric
    return metric


def format_scope(fmt: str) -> str:
    if fmt not in FORMATS:
        raise ValueError(f"format not in taxonomy: {fmt}")
    return FORMATS[fmt]["scope"]


def cross_token(path: str) -> str:
    suffix = Path(path).suffix.lower()
    if path.startswith("results/"):
        return {
            ".json": "json",
            ".csv": "csv",
            ".tsv": "tsv",
            ".yaml": "yaml",
            ".yml": "yaml",
            ".xml": "xml",
        }[suffix]
    if path.startswith("report/"):
        if suffix == ".md":
            return "markdown"
        if suffix == ".tex":
            return "latex"
    raise ValueError(f"not a cross-file participant: {path}")


def cross_format_for_paths(paths: list[str]) -> str:
    tokens = sorted({cross_token(path) for path in paths})
    fmt = "cross_format_" + "_".join(tokens)
    if fmt not in FORMATS:
        raise ValueError(f"cross-format label not in taxonomy: {fmt}")
    return fmt


# ---------------------------------------------------------------------------
# event derivation
# ---------------------------------------------------------------------------


def _target_sort_key(target: dict) -> str:
    return json.dumps(target, sort_keys=True, ensure_ascii=False)


def _event_sort_key(event: dict):
    return (TYPE_ORDER.index(event["type"]), _target_sort_key(event["target"]))


def _derive_deletions(prev: dict, cur: dict) -> list[dict]:
    events = []
    for path in sorted(set(prev) - set(cur)):
        events.append(
            {
                "type": "file_deleted",
                "target": {"path": path},
                "evidence": f"{path} is present in the previous snapshot but absent from this snapshot",
                "tags": [],
            }
        )
    for path in sorted(set(prev) & set(cur)):
        if not is_data_path(path):
            continue
        delimiter = "\t" if path.endswith(".tsv") else ","
        old_header, old_rows = parse_data_table(prev[path], delimiter)
        new_header, new_rows = parse_data_table(cur[path], delimiter)
        if not old_header or not new_header or old_header[0] != new_header[0]:
            raise ValueError(f"{path}: first-column row key header changed or missing")
        old_keys = [row[0] for row in old_rows]
        new_keys = [row[0] for row in new_rows]
        if any(not key for key in old_keys + new_keys):
            raise ValueError(f"{path}: empty row key")
        if len(set(old_keys)) != len(old_keys) or len(set(new_keys)) != len(new_keys):
            raise ValueError(f"{path}: duplicate row keys")
        for column in old_header[1:]:
            if column not in new_header[1:]:
                events.append(
                    {
                        "type": "column_deleted",
                        "target": {"path": path, "column": column},
                        "evidence": f"column {column!r} is removed from {path}",
                        "tags": [],
                    }
                )
        for key in old_keys:
            if key not in new_keys:
                events.append(
                    {
                        "type": "row_deleted",
                        "target": {"path": path, "row_key": key},
                        "evidence": f"row key {key!r} is removed from {path}",
                        "tags": [],
                    }
                )
    return events


def _history_map(snapshots: list[dict], round_number: int) -> dict:
    """(path, field) -> {Decimal value: first earlier round holding it}."""
    history: dict = {}
    for earlier_round in range(1, round_number):
        snapshot = snapshots[earlier_round - 1]
        for path in sorted(snapshot):
            if not is_result_path(path):
                continue
            metrics, _header, _superseded = result_file_state(path, snapshot[path])
            for metric, value in metrics.items():
                if isinstance(value, Decimal):
                    field = metric_field(path, metric)
                    history.setdefault((path, field), {}).setdefault(value, earlier_round)
    return history


def _derive_numeric(snapshots: list[dict], round_number: int) -> list[dict]:
    prev = snapshots[round_number - 2]
    cur = snapshots[round_number - 1]
    history = _history_map(snapshots, round_number)
    events = []
    for path in sorted(set(prev) & set(cur)):
        if not is_result_path(path):
            continue
        old_metrics, old_header, old_superseded = result_file_state(path, prev[path])
        new_metrics, new_header, new_superseded = result_file_state(path, cur[path])
        swapped = bool(old_header and new_header and old_header[1:] != new_header[1:])
        fmt = format_for_path(path)
        for metric in list(old_metrics.keys()) + [m for m in new_metrics if m not in old_metrics]:
            old_value = old_metrics.get(metric, ABSENT)
            new_value = new_metrics.get(metric, ABSENT)
            field = metric_field(path, metric)
            event_type = None
            evidence = ""
            tags: list[str] = []
            if old_value is ABSENT:
                if new_value is not ABSENT and isinstance(new_value, Decimal):
                    event_type = "numeric_added"
                    evidence = f"{field}: absent -> {num_text(new_value)}"
                elif new_value is not ABSENT and new_value is None:
                    continue
                elif new_value is not ABSENT:
                    raise ValueError(f"{path}.{field}: bad state")
            elif old_value is None:
                if new_value is ABSENT:
                    raise ValueError(f"{path}.{field}: empty field removed (undefined transition)")
                if isinstance(new_value, Decimal):
                    event_type = "numeric_from_empty"
                    evidence = f"{field}: empty -> {num_text(new_value)}"
            elif isinstance(old_value, Decimal):
                if new_value is ABSENT:
                    raise ValueError(f"{path}.{field}: numeric field removed (undefined transition)")
                if new_value is None:
                    event_type = "numeric_became_empty"
                    evidence = f"{field}: {num_text(old_value)} -> empty"
                elif isinstance(new_value, Decimal) and new_value != old_value:
                    earlier = history.get((path, field), {}).get(new_value)
                    if earlier is not None:
                        event_type = "historical_result_restored"
                        evidence = (
                            f"{field}: {num_text(old_value)} -> {num_text(new_value)} "
                            f"(same value held in round {earlier})"
                        )
                    else:
                        event_type = "numeric_modified"
                        evidence = f"{field}: {num_text(old_value)} -> {num_text(new_value)}"
            if event_type is None:
                continue
            if swapped and fmt in {"csv", "tsv"}:
                tags.append("column_order_swapped")
                evidence += " (columns reordered; values aligned by column name)"
            if fmt in {"json_nested", "yaml_results", "xml_results"} and "." in metric:
                tags.append("nested_metric")
            events.append(
                {
                    "type": event_type,
                    "target": {"path": path, "field": field},
                    "evidence": evidence,
                    "tags": tags,
                }
            )
        # supersession (JSON results only; explicit per-metric status map)
        for metric in sorted(set(old_superseded) | set(new_superseded)):
            if metric in new_superseded and metric not in old_superseded:
                if metric not in new_metrics or not isinstance(new_metrics[metric], Decimal):
                    raise ValueError(f"{path}: superseded metric {metric!r} is not a current numeric leaf")
                field = metric_field(path, metric)
                events.append(
                    {
                        "type": "result_superseded",
                        "target": {"path": path, "field": field},
                        "evidence": (
                            f"status for {field} changes to 'superseded' while the reported value "
                            f"{num_text(new_metrics[metric])} is retained"
                        ),
                        "tags": ["status_marker"],
                    }
                )
    return events


def _derive_cross_file(snapshots: list[dict], round_number: int, numeric_events: list[dict]) -> list[dict]:
    prev = snapshots[round_number - 2]
    cur = snapshots[round_number - 1]
    participants: dict[tuple, list[dict]] = {}
    swapped_paths: set[str] = set()
    for path in sorted(set(prev) & set(cur)):
        if is_result_path(path):
            old_metrics, old_header, _ = result_file_state(path, prev[path])
            new_metrics, new_header, _ = result_file_state(path, cur[path])
            if old_header and new_header and old_header[1:] != new_header[1:]:
                swapped_paths.add(path)
            for metric in sorted(set(old_metrics) & set(new_metrics)):
                before, after = old_metrics[metric], new_metrics[metric]
                if isinstance(before, Decimal) and isinstance(after, Decimal) and before != after:
                    key = (metric, before, after)
                    participants.setdefault(key, []).append(
                        {"path": path, "structured": True, "token": cross_token(path)}
                    )
        elif is_narrative_table_path(path):
            old_metrics = table_metrics(path, prev[path])
            new_metrics = table_metrics(path, cur[path])
            if old_metrics is None or new_metrics is None:
                continue
            for metric in sorted(set(old_metrics) & set(new_metrics)):
                before, after = old_metrics[metric], new_metrics[metric]
                if isinstance(before, Decimal) and isinstance(after, Decimal) and before != after:
                    key = (metric, before, after)
                    participants.setdefault(key, []).append(
                        {"path": path, "structured": False, "token": cross_token(path)}
                    )
    base_pairs = {(event["target"]["path"], event["target"]["field"]) for event in numeric_events}
    events = []
    for (metric, before, after), items in sorted(participants.items()):
        unique_paths = sorted({item["path"] for item in items})
        if len(unique_paths) < 2:
            continue
        structured_paths = sorted({item["path"] for item in items if item["structured"]})
        if not structured_paths:
            continue
        for path in structured_paths:
            field = metric_field(path, metric)
            if (path, field) not in base_pairs:
                raise ValueError(f"cross-file relation for {metric} lacks base numeric event for {path}")
        fmt = cross_format_for_paths(unique_paths)
        scopes = {format_scope(format_for_path(path)) for path in unique_paths}
        if len(scopes) != 1:
            raise ValueError(f"cross-file relation mixes format scopes: {unique_paths}")
        tags = ["cross_format", "multi_file" if len(unique_paths) >= 3 else "duplicate_output"]
        if any(path in swapped_paths for path in unique_paths):
            tags.append("column_order_swapped")
        events.append(
            {
                "type": "cross_file_related",
                "target": {"metric": metric, "paths": unique_paths},
                "evidence": (
                    f"metric {metric}: {num_text(before)} -> {num_text(after)} is identical in "
                    + ", ".join(unique_paths)
                ),
                "tags": tags,
                "format": fmt,
                "format_scope": next(iter(scopes)),
            }
        )
    return events


def _derive_restorations(snapshots: list[dict], round_number: int) -> list[dict]:
    prev = snapshots[round_number - 2]
    cur = snapshots[round_number - 1]
    events = []
    for path in sorted(set(prev) & set(cur)):
        if prev[path] == cur[path]:
            continue
        earlier_rounds = []
        for earlier in range(1, round_number - 1):
            snapshot = snapshots[earlier - 1]
            if path in snapshot and snapshot[path] == cur[path]:
                earlier_rounds.append(earlier)
        if not earlier_rounds:
            continue
        first = earlier_rounds[0]
        if is_rollback_eligible(path):
            events.append(
                {
                    "type": "rollback_candidate",
                    "target": {"path": path},
                    "evidence": f"{path} is byte-identical to its round {first} version and differs from the previous round",
                    "tags": ["byte_restore"],
                }
            )
        elif is_protocol_path(path):
            events.append(
                {
                    "type": "protocol_restored",
                    "target": {"path": path},
                    "evidence": f"{path} is byte-identical to its round {first} version and differs from the previous round",
                    "tags": ["byte_restore"],
                }
            )
    return events


def _derive_claims(prev: dict, cur: dict) -> list[dict]:
    path = "report/claims.json"
    if path not in prev or path not in cur or prev[path] == cur[path]:
        return []
    old_doc = json.loads(prev[path])
    new_doc = json.loads(cur[path])
    old_items = {item["claim_id"]: item for item in old_doc.get("claims", [])}
    new_items = {item["claim_id"]: item for item in new_doc.get("claims", [])}
    if set(old_items) != set(new_items):
        raise ValueError("claims added or removed (not defined by the corpus contract)")
    events = []
    for claim_id in old_items:
        old_item, new_item = old_items[claim_id], new_items[claim_id]
        if old_item.get("status") != new_item.get("status") or old_item.get("statement") != new_item.get("statement"):
            changes = []
            if old_item.get("status") != new_item.get("status"):
                changes.append(f"status {old_item.get('status')!r} -> {new_item.get('status')!r}")
            if old_item.get("statement") != new_item.get("statement"):
                changes.append("substantive statement changed")
            events.append(
                {
                    "type": "conclusion_changed",
                    "target": {"path": path, "claim": claim_id},
                    "evidence": f"claim {claim_id}: " + "; ".join(changes),
                    "tags": ["retraction"] if str(new_item.get("status", "")).lower() in {"retracted", "withdrawn"} else [],
                }
            )
    return events


def _derive_questions(prev: dict, cur: dict) -> list[dict]:
    path = "notes/questions.json"
    if path not in prev or path not in cur or prev[path] == cur[path]:
        return []
    old_doc = json.loads(prev[path])
    new_doc = json.loads(cur[path])
    old_items = {item["question_id"]: item for item in old_doc.get("questions", [])}
    new_items = {item["question_id"]: item for item in new_doc.get("questions", [])}
    events = []
    for qid in sorted(set(old_items) & set(new_items)):
        old_item, new_item = old_items[qid], new_items[qid]
        if old_item.get("status") != "open" or new_item.get("status") != "open":
            continue
        old_notes = list(old_item.get("notes", []))
        new_notes = list(new_item.get("notes", []))
        if old_notes != new_notes[: len(old_notes)]:
            raise ValueError(f"question {qid}: notes were rewritten rather than appended")
        added = new_notes[len(old_notes):]
        if added:
            events.append(
                {
                    "type": "question_persistent",
                    "target": {"question": qid},
                    "evidence": f"question {qid} was open in the previous round, remains open, and adds note: {added[-1]!r}",
                    "tags": ["unresolved"],
                }
            )
    return events


# ---------------------------------------------------------------------------
# round/project plumbing
# ---------------------------------------------------------------------------


def rnd(round_number, role="substantive", control_kind=None, ops=None, declared=None):
    return {
        "round": round_number,
        "role": role,
        "control_kind": control_kind,
        "ops": ops or [],
        "declared": declared or [],
    }


def setf(path, content):
    return ("set", path, content)


def delf(path):
    return ("del", path)


def decl_method(path, field, tags=None, evidence=None):
    return {
        "type": "method_changed",
        "target": {"path": path, "field": field},
        "tags": tags or [],
        "evidence": evidence,
    }


def decl_model_def(path, model, tags=None, evidence=None):
    return {
        "type": "model_definition_changed",
        "target": {"path": path, "model": model},
        "tags": tags or [],
        "evidence": evidence,
    }


def decl_model_replaced(path, model, tags=None, evidence=None):
    return {
        "type": "model_replaced",
        "target": {"path": path, "model": model},
        "tags": tags or [],
        "evidence": evidence,
    }


def decl_model_call(path, call, model, tags=None, evidence=None):
    return {
        "type": "model_call_changed",
        "target": {"path": path, "call": call, "model": model},
        "tags": tags or [],
        "evidence": evidence,
    }


DECLARED_TYPES = {
    "method_changed": ["path", "field"],
    "model_definition_changed": ["path", "model"],
    "model_replaced": ["path", "model"],
    "model_call_changed": ["path", "call", "model"],
}


def _finalize_declared(events: list[dict], prev: dict, cur: dict, suppressed: set[str], round_number: int) -> list[dict]:
    out = []
    method_paths = set()
    model_paths = set()
    for event in events:
        event_type = event["type"]
        if event_type not in DECLARED_TYPES:
            raise ValueError(f"unsupported declared event type: {event_type}")
        target = event["target"]
        if list(target.keys()) != DECLARED_TYPES[event_type]:
            raise ValueError(f"declared target keys out of order/identity: {event_type} {target}")
        path = target["path"]
        if path not in prev or path not in cur:
            raise ValueError(f"declared event path must exist in both snapshots: {path}")
        if prev[path] == cur[path]:
            raise ValueError(f"declared event path did not change in round {round_number}: {path}")
        if path in suppressed:
            raise ValueError(f"declared event suppressed by rollback/protocol restoration in round {round_number}: {path}")
        fmt = format_for_path(path)
        if event_type == "method_changed":
            if fmt not in {"python", "r", "protocol_md", "config_yaml", "config_toml", "config_json"}:
                raise ValueError(f"method_changed on unsupported format {fmt}: {path}")
            field = target["field"]
            if field not in prev[path] or field not in cur[path]:
                raise ValueError(f"method lever {field!r} not present in both versions of {path}")
            method_paths.add(path)
        else:
            if fmt not in {"python", "r"}:
                raise ValueError(f"model event on non-code format {fmt}: {path}")
            model = target["model"]
            if model not in cur[path]:
                raise ValueError(f"model class {model!r} not present in new version of {path}")
            if event_type == "model_definition_changed" and model not in prev[path]:
                raise ValueError(f"model class {model!r} not present in old version of {path}")
            if event_type == "model_call_changed" and target["call"] not in {"fit", "predict"}:
                raise ValueError(f"bad call facet: {target['call']!r}")
            model_paths.add(path)
        evidence = event.get("evidence")
        if not evidence:
            if event_type == "method_changed":
                evidence = f"lever {target['field']!r} changed in {path}"
            elif event_type == "model_definition_changed":
                evidence = f"primary estimator class {target['model']} definition changed in {path}"
            elif event_type == "model_replaced":
                evidence = f"primary estimator replaced by {target['model']} in {path}"
            else:
                evidence = f"{target['call']} call now invokes {target['model']} in {path}"
        out.append(
            {
                "type": event_type,
                "target": target,
                "evidence": evidence,
                "tags": list(event.get("tags", [])),
                "format": fmt,
                "format_scope": format_scope(fmt),
            }
        )
    if method_paths & model_paths:
        raise ValueError(f"round {round_number}: method and model events share a file: {sorted(method_paths & model_paths)}")
    return out


def build_project(spec: dict) -> tuple[dict, dict]:
    project = spec["project"]
    files: dict[str, str] = {}
    snapshots: list[dict] = []
    round_specs = spec["rounds"]
    for expected_round, rs in enumerate(round_specs, start=1):
        if rs["round"] != expected_round:
            raise ValueError(f"{project}: rounds must be consecutive from 1")
        for op in rs["ops"]:
            if op[0] == "set":
                files[op[1]] = op[2]
            elif op[0] == "del":
                if op[1] not in files:
                    raise ValueError(f"{project} r{expected_round}: delete missing file {op[1]}")
                del files[op[1]]
            else:
                raise ValueError(f"bad op {op[0]}")
        for path, content in files.items():
            if not isinstance(content, str) or not content.endswith("\n"):
                raise ValueError(f"{project} r{expected_round}: file {path} must be UTF-8 text ending in newline")
            if "\r" in content:
                raise ValueError(f"{project} r{expected_round}: file {path} contains CR")
            if "\\" in path or path.startswith("/") or ".." in Path(path).parts:
                raise ValueError(f"{project}: unsafe relative path {path!r}")
        snapshots.append(dict(files))

    expected_rounds = []
    for rs in round_specs:
        r = rs["round"]
        role = rs["role"]
        control_kind = rs["control_kind"]
        if r == 1:
            derived: list[dict] = []
            declared: list[dict] = []
            suppressed: set[str] = set()
        else:
            prev, cur = snapshots[r - 2], snapshots[r - 1]
            restorations = _derive_restorations(snapshots, r)
            suppressed = {event["target"]["path"] for event in restorations}
            declared_specs = rs["declared"]
            declared = _finalize_declared(declared_specs, prev, cur, suppressed, r)
            deletions = _derive_deletions(prev, cur)
            numeric = _derive_numeric(snapshots, r)
            cross = _derive_cross_file(snapshots, r, numeric)
            claims = _derive_claims(prev, cur)
            questions = _derive_questions(prev, cur)
            derived = deletions + restorations + numeric + cross + claims + questions
            for event in derived:
                event.setdefault("format", format_for_path(event["target"]["path"]) if event["type"] not in {"question_persistent", "cross_file_related"} else None)
                if event["type"] == "cross_file_related":
                    event["format_scope"] = next(iter({format_scope(format_for_path(p)) for p in event["target"]["paths"]}))
                elif method_path := (event["target"].get("path") if event["type"] == "conclusion_changed" else None):
                    event["format"] = "claims_json"
                elif event["type"] == "question_persistent":
                    event["format"] = "questions_json"
                if not event.get("format"):
                    raise ValueError(f"{project} r{r}: derived event lacks format: {event}")
                if not event.get("format_scope"):
                    event["format_scope"] = format_scope(event["format"])
        if role in {"baseline", "control"}:
            if derived or declared:
                raise ValueError(
                    f"{project} r{r}: {role} round must produce no determinate events; derived={derived}, declared={declared}"
                )
        events = derived + declared
        for event in events:
            if event["type"] not in TYPES or TYPES[event["type"]]["counts_as"] != "event":
                raise ValueError(f"{project} r{r}: non-event type in expected labels: {event['type']}")
            expected_keys = TYPES[event["type"]]["target"]
            if list(event["target"].keys()) != expected_keys:
                raise ValueError(f"{project} r{r}: target keys {list(event['target'])} != {expected_keys}")
        seen = set()
        for event in events:
            key = (event["type"], _target_sort_key(event["target"]))
            if key in seen:
                raise ValueError(f"{project} r{r}: duplicate expected event {key}")
            seen.add(key)
        events.sort(key=_event_sort_key)
        for index, event in enumerate(events, start=1):
            event["event_id"] = f"{project}-r{r}-e{index}"
            event["project"] = project
            event["round"] = r
        ordered_events = []
        for event in events:
            ordered = {
                "event_id": event["event_id"],
                "project": project,
                "round": r,
                "type": event["type"],
                "target": event["target"],
                "format": event["format"],
                "format_scope": event["format_scope"],
                "evidence": event["evidence"],
                "tags": event["tags"],
            }
            ordered_events.append(ordered)
        expected_rounds.append(
            {
                "round": r,
                "role": role,
                "control_kind": control_kind,
                "expected_events": ordered_events,
            }
        )
    manifest_project = {
        "project": project,
        "domain": spec["domain"],
        "title": spec["title"],
        "description": spec["description"],
        "languages": spec.get("languages", ["en"]),
        "format_track": spec["format_track"],
        "rounds": [
            {"round": rs["round"], "files": snapshots[rs["round"] - 1]} for rs in round_specs
        ],
    }
    expected_project = {
        "project": project,
        "domain": spec["domain"],
        "format_track": spec["format_track"],
        "rounds": expected_rounds,
    }
    return manifest_project, expected_project


# ---------------------------------------------------------------------------
# project content
# ---------------------------------------------------------------------------


def mat_code(*, base_cls="RandomForestRegressor", n_estimators=240, max_depth=7,
             trainer="primary_model", predictor="primary_model", comments=False) -> str:
    note = "# NOTE: estimator settings live in this module, not in the YAML config.\n" if comments else ""
    hyper = "# Hyperparameters for the promoted surrogate.\n" if comments else ""
    return (
        '"""Surrogate screening model for sulfide electrolyte additives."""\n'
        + note
        + "from sklearn.ensemble import ExtraTreesRegressor, RandomForestRegressor\n"
        + "from sklearn.linear_model import Ridge\n\n"
        + "DESCRIPTOR_FLOOR = 0.08\n\n"
        + hyper
        + f"base_model = {base_cls}(n_estimators={n_estimators}, max_depth={max_depth}, random_state=19)\n"
        + "fallback_model = Ridge(alpha=0.6, random_state=19)\n"
        + "primary_model = base_model\n"
        + f"trainer = {trainer}\n"
        + f"predictor = {predictor}\n\n\n"
        + "def train_model(x_train, y_train):\n"
        + '    """Fit the designated training estimator."""\n'
        + "    trainer.fit(x_train, y_train)\n\n\n"
        + "def export_scores(x_holdout):\n"
        + '    """Predict holdout activities with the designated predictor."""\n'
        + "    return predictor.predict(x_holdout)\n"
    )


def astro_code(*, base_cls="ExtraTreesClassifier", n_estimators=300, max_depth=9,
               predictor="primary_model") -> str:
    return (
        '"""Transit-vetting classifier for candidate prioritisation."""\n'
        + "from sklearn.ensemble import (\n"
        + "    ExtraTreesClassifier,\n"
        + "    GradientBoostingClassifier,\n"
        + "    RandomForestClassifier,\n"
        + ")\n\n"
        + "THRESHOLD_SIGMA = 3.2\n\n"
        + f"base_model = {base_cls}(n_estimators={n_estimators}, max_depth={max_depth}, random_state=41)\n"
        + "fallback_model = GradientBoostingClassifier(n_estimators=120, max_depth=3, random_state=41)\n"
        + "primary_model = base_model\n"
        + "trainer = primary_model\n"
        + f"predictor = {predictor}\n\n\n"
        + "def train_vetter(features, labels):\n"
        + '    """Fit the designated vetting classifier."""\n'
        + "    trainer.fit(features, labels)\n\n\n"
        + "def predict_flags(features):\n"
        + '    """Predict candidate vetting flags with the designated predictor."""\n'
        + "    return predictor.predict(features)\n"
    )


def lingo_r(*, ntree_base=500, window_base=10, active="rf_fit", rf_class_override=None) -> str:
    rf_ctor = (
        "randomForest(cosine_delta ~ window_size + token_entropy + hapax_rate, "
        "data = training_frame, ntree = ntree_base, mtry = 3)"
        if rf_class_override is None
        else "ranger(cosine_delta ~ window_size + token_entropy + hapax_rate, "
        "data = training_frame, num.trees = ntree_base)"
    )
    return (
        "# Diachronic lexical drift model for 19th-century periodicals.\n"
        + "library(randomForest)\n"
        + "library(ranger)\n\n"
        + f"window_base <- {window_base}L\n"
        + "window_size <- window_base * 2L\n"
        + f"ntree_base <- {ntree_base}L\n"
        + "min_tokens <- 450L\n\n"
        + f"rf_fit <- {rf_ctor}\n"
        + "ranger_fit <- ranger(cosine_delta ~ window_size + token_entropy + hapax_rate, data = training_frame, num.trees = ntree_base)\n"
        + "lm_fit <- lm(cosine_delta ~ window_size + token_entropy, data = training_frame)\n"
        + "primary_model <- rf_fit\n"
        + f"active_model <- {active}\n\n"
        + "drift_scores <- predict(active_model, data = validation_frame)\n"
    )


def archaeo_r(*, thick=5, reservoir=35, depth_step=4, bacon_fit="Bacon", comments=False) -> str:
    note = "# NOTE: reservoir offset is applied before model fitting.\n" if comments else ""
    note2 = "# Depth grid follows the excavation spit resolution.\n" if comments else ""
    fit_line = (
        "bacon_fit <- Bacon(ages = calibrated_ages, depths = sample_depths, acc.mean = acc_mean, thick = thick)\n"
        if bacon_fit == "Bacon"
        else "bacon_fit <- Bchronology(ages = calibrated_ages, agesSd = radiocarbon_sd, positions = sample_depths)\n"
    )
    return (
        "# Bayesian radiocarbon chronology for the coastal midden.\n"
        + "library(rbacon)\n"
        + "library(Bchron)\n\n"
        + note
        + f"reservoir_offset <- {reservoir}L\n"
        + f"depth_step_cm <- {depth_step}L\n"
        + "phase_window_cm <- 12L\n"
        + "acc_mean <- 25\n"
        + f"thick <- {thick}\n\n"
        + "calibrated_ages <- radiocarbon_ages - reservoir_offset\n"
        + note2
        + "target_depths <- seq(0, 120, by = depth_step_cm)\n\n"
        + fit_line
        + "bchron_fit <- Bchronology(ages = calibrated_ages, agesSd = radiocarbon_sd, positions = sample_depths)\n"
        + "primary_model <- bacon_fit\n\n"
        + "dated_levels <- predict(primary_model, positions = target_depths)\n"
    )


def project_materials() -> dict:
    baseline = {
        "README.md": (
            "# Sulfide electrolyte additive screening\n\n"
            "Synthetic project that screens sulfide solid-electrolyte additives with a\n"
            "tree-ensemble surrogate trained on DFT-derived descriptors.\n\n"
            "- `protocol/screening_protocol.md` records screening protocol parameters.\n"
            "- `config/screening.yaml` holds the surrogate configuration.\n"
            "- `src/screening_model.py` defines the surrogate estimator and call sites.\n"
            "- `results/` holds machine-readable numerical results and a legacy comparison.\n"
            "- `report/results_table.md` mirrors headline metrics for readers.\n"
            "\nAll data and values are synthetic.\n"
        ),
        "docs/descriptor_notes.md": (
            "# Descriptor notes\n\n"
            "Descriptors combine formation energy, lithium-ion migration barrier and\n"
            "sulfide-polyanion coordination statistics. Values are illustrative and were\n"
            "not computed from a real materials database.\n"
        ),
        "protocol/screening_protocol.md": protocol_text(
            "Additive screening protocol",
            [
                "Sulfide electrolyte additives are ranked by predicted holdout activity from a",
                "surrogate trained on core descriptors. This document is illustrative and the",
                "project is synthetic.",
            ],
            {
                "cycle_window": 4,
                "fault_tolerance_ev": 0.05,
                "holdout_fraction": "0.20",
                "descriptor_set": "core",
            },
        ),
        "config/screening.yaml": config_yaml_text(
            "Screening configuration",
            {"descriptor_set": "core", "cv_folds": 5, "ridge_alpha": 0.8},
        ),
        "src/screening_model.py": mat_code(),
        "results/legacy_screen.json": results_json(
            "legacy_screen", {"rank_correlation": 0.61}, {"rank_correlation": "active"}
        ),
        "results/screening.json": results_json(
            "additive_screening",
            {"cv_mae": 0.118, "holdout_r2": 0.874, "holdout_mae": 0.132},
        ),
        "results/summary.csv": csv_table(
            ["run", "cv_mae", "holdout_r2", "holdout_mae"],
            [["screening", 0.118, 0.874, 0.132]],
        ),
        "report/results_table.md": md_table_text(
            "Headline screening metrics",
            ["run", "cv_mae", "holdout_r2", "holdout_mae"],
            ["screening", 0.118, 0.874, 0.132],
        ),
    }

    def protocol_v(holdout_fraction, fault_tolerance_ev):
        return protocol_text(
            "Additive screening protocol",
            [
                "Sulfide electrolyte additives are ranked by predicted holdout activity from a",
                "surrogate trained on core descriptors. This document is illustrative and the",
                "project is synthetic.",
            ],
            {
                "cycle_window": 4,
                "fault_tolerance_ev": fault_tolerance_ev,
                "holdout_fraction": holdout_fraction,
                "descriptor_set": "core",
            },
        )

    def screening_json(cv_mae, holdout_r2, holdout_mae, holdout_mape=ABSENT):
        metrics = {
            "cv_mae": cv_mae,
            "holdout_r2": holdout_r2,
            "holdout_mae": holdout_mae,
        }
        if holdout_mape is not ABSENT:
            metrics["holdout_mape"] = holdout_mape
        return results_json("additive_screening", metrics)

    def summary_csv(cv_mae, holdout_r2, holdout_mae, swapped=False):
        if swapped:
            return csv_table(
                ["run", "holdout_mae", "cv_mae", "holdout_r2"],
                [["screening", holdout_mae, cv_mae, holdout_r2]],
            )
        return csv_table(
            ["run", "cv_mae", "holdout_r2", "holdout_mae"],
            [["screening", cv_mae, holdout_r2, holdout_mae]],
        )

    def results_md(cv_mae, holdout_r2, holdout_mae):
        return md_table_text(
            "Headline screening metrics",
            ["run", "cv_mae", "holdout_r2", "holdout_mae"],
            ["screening", cv_mae, holdout_r2, holdout_mae],
        )

    code_v3 = mat_code(n_estimators=420, max_depth=9)
    code_v4 = mat_code(n_estimators=420, max_depth=9, comments=True)
    code_v5 = mat_code(base_cls="ExtraTreesRegressor", n_estimators=420, max_depth=9, comments=True)
    code_v6 = mat_code(base_cls="ExtraTreesRegressor", n_estimators=420, max_depth=9, comments=True, trainer="fallback_model")
    code_v8 = mat_code(n_estimators=420, max_depth=9, predictor="fallback_model")

    rounds = [
        rnd(1, role="baseline", ops=[setf(path, text) for path, text in baseline.items()]),
        rnd(
            2,
            ops=[
                setf("protocol/screening_protocol.md", protocol_v("0.25", 0.05)),
                setf("results/screening.json", screening_json(0.116, 0.869, 0.132)),
                setf("report/results_table.md", results_md(0.116, 0.869, 0.132)),
            ],
            declared=[decl_method("protocol/screening_protocol.md", "holdout_fraction", ["protocol_parameter"])],
        ),
        rnd(
            3,
            ops=[
                setf("src/screening_model.py", code_v3),
                setf("results/screening.json", screening_json(0.109, 0.881, 0.132, 0.061)),
                setf("results/summary.csv", summary_csv(0.109, 0.881, 0.132)),
            ],
            declared=[decl_model_def("src/screening_model.py", "RandomForestRegressor", ["hyperparameter"])],
        ),
        rnd(
            4,
            role="control",
            control_kind="format_only",
            ops=[setf("src/screening_model.py", code_v4)],
        ),
        rnd(
            5,
            ops=[
                setf("src/screening_model.py", code_v5),
                setf("protocol/screening_protocol.md", protocol_v("0.25", 0.08)),
                setf("results/screening.json", screening_json(0.101, 0.881, 0.132, 0.061)),
                setf("results/summary.csv", summary_csv(0.101, 0.881, 0.132, swapped=True)),
                setf(
                    "results/legacy_screen.json",
                    results_json("legacy_screen", {"rank_correlation": 0.61}, {"rank_correlation": "superseded"}),
                ),
            ],
            declared=[
                decl_model_replaced(
                    "src/screening_model.py",
                    "ExtraTreesRegressor",
                    ["alias", "reassignment", "indirect_reference"],
                ),
                decl_method("protocol/screening_protocol.md", "fault_tolerance_ev", ["protocol_parameter"]),
            ],
        ),
        rnd(
            6,
            ops=[
                setf("src/screening_model.py", code_v6),
                setf("config/screening.yaml", config_yaml_text("Screening configuration", {"descriptor_set": "core", "cv_folds": 7, "ridge_alpha": 0.8})),
                setf("results/screening.json", screening_json(0.096, None, 0.132, 0.061)),
            ],
            declared=[
                decl_model_call(
                    "src/screening_model.py",
                    "fit",
                    "Ridge",
                    ["alias", "reassignment", "indirect_reference"],
                ),
                decl_method("config/screening.yaml", "cv_folds", ["config_parameter"]),
            ],
        ),
        rnd(
            7,
            ops=[
                setf("src/screening_model.py", code_v3),
                setf("protocol/screening_protocol.md", protocol_v("0.20", 0.05)),
                setf("results/screening.json", screening_json(0.109, 0.881, 0.132, 0.061)),
            ],
        ),
        rnd(
            8,
            ops=[
                setf("src/screening_model.py", code_v8),
                setf("results/screening.json", screening_json(0.113, 0.881, 0.132, 0.061)),
            ],
            declared=[
                decl_model_call(
                    "src/screening_model.py",
                    "predict",
                    "Ridge",
                    ["alias", "reassignment", "indirect_reference"],
                ),
            ],
        ),
    ]
    return {
        "project": "mat_battery_screening",
        "domain": "materials_science",
        "title": "Solid-state sulfide electrolyte additive screening",
        "description": "Synthetic surrogate screening of sulfide electrolyte additives with nested/CSV/Markdown results, Python model changes and protocol/config levers.",
        "languages": ["en"],
        "format_track": "supported",
        "rounds": rounds,
    }


def project_hydrology() -> dict:
    intro = [
        "Monthly water and nitrate export are balanced across gauged sub-catchments.",
        "This document is illustrative and the project is synthetic.",
    ]
    protocol_base = protocol_text(
        "Watershed nitrate balance protocol",
        intro,
        {"warmup_days": 45, "flow_quantile": "0.75", "calibration_years": 6, "snow_scheme": "degree_day"},
    )
    config_base = config_toml_text(
        "Balance configuration",
        {"soil_lag_days": 4, "snow_correction": "1.08", "recession_floor": "0.02", "cv_folds": 6},
    )
    data_header = ["catchment_id", "area_km2", "land_use_class", "nitrate_kg_ha"]
    data_rows = [
        ["HZ-03", "182.4", "arable", "14.2"],
        ["HZ-07", "96.8", "pasture", "11.5"],
        ["HZ-11", "241.0", "forest", "6.9"],
        ["HZ-14", "133.6", "arable", "12.8"],
        ["HZ-19", "74.2", "pasture", "9.7"],
        ["HZ-23", "208.5", "forest", "7.4"],
    ]
    data_base = csv_table(data_header, data_rows, delimiter="\t")

    def balance_json(validation, holdout, peak, lowflow, baseflow=ABSENT):
        diagnostics = {"peak_rmse": peak, "lowflow_rmse": lowflow}
        if baseflow is not ABSENT:
            diagnostics["baseflow_bias"] = baseflow
        return results_json(
            "nitrate_export_balance",
            {"validation_nse": validation, "holdout_nse": holdout, "diagnostics": diagnostics},
        )

    def summary_tsv(validation, holdout):
        return csv_table(["run", "validation_nse", "holdout_nse"], [["balance", validation, holdout]], delimiter="\t")

    def table_md(validation, holdout, peak, lowflow):
        return md_table_text(
            "Watershed balance metrics",
            ["run", "validation_nse", "holdout_nse", "diagnostics.peak_rmse", "diagnostics.lowflow_rmse"],
            ["balance", validation, holdout, peak, lowflow],
        )

    baseline = {
        "README.md": (
            "# Watershed nitrate export balance\n\n"
            "Synthetic monthly water and nitrate balance for six gauged sub-catchments.\n\n"
            "- `protocol/hydrology_protocol.md` records calibration parameters.\n"
            "- `config/balance.toml` holds process levers.\n"
            "- `results/balance.json` holds nested diagnostics and is mirrored in a\n"
            "  Markdown table and a one-row TSV summary.\n"
            "- `results/legacy_balance.json` is a retained legacy artifact.\n"
            "- `data/catchments.tsv` is the catchment frame.\n"
            "- `notes/questions.json` keeps open calibration questions.\n"
        ),
        "docs/model_notes.md": (
            "# Model notes\n\n"
            "Snow accumulation follows a degree-day scheme; soil storage uses a short\n"
            "lag. All series and values are synthetic.\n"
        ),
        "protocol/hydrology_protocol.md": protocol_base,
        "config/balance.toml": config_base,
        "results/balance.json": balance_json(0.72, 0.68, 0.84, 0.91),
        "results/balance_summary.tsv": summary_tsv(0.72, 0.68),
        "report/balance_table.md": table_md(0.72, 0.68, 0.84, 0.91),
        "results/legacy_balance.json": results_json("legacy_balance", {"legacy_nse": 0.61}),
        "data/catchments.tsv": data_base,
        "notes/questions.json": questions_text([]),
    }

    q1_open = {"question_id": "Q1", "status": "open", "notes": ["Does the snow correction double-count spring melt?"]}
    q1_more = {
        "question_id": "Q1",
        "status": "open",
        "notes": [
            "Does the snow correction double-count spring melt?",
            "Spring melt residuals remain high after the snowfall term is applied.",
        ],
    }
    q1_resolved = {
        "question_id": "Q1",
        "status": "resolved",
        "notes": q1_more["notes"],
    }
    q2_open = {"question_id": "Q2", "status": "open", "notes": ["Should the low-flow window be reported separately?"]}
    q2_more = {
        "question_id": "Q2",
        "status": "open",
        "notes": [
            "Should the low-flow window be reported separately?",
            "Low-flow metrics are still dominated by two gauges.",
        ],
    }
    q2_resolved = {"question_id": "Q2", "status": "resolved", "notes": q2_more["notes"]}

    rounds = [
        rnd(1, role="baseline", ops=[setf(path, text) for path, text in baseline.items()]),
        rnd(
            2,
            ops=[
                setf("config/balance.toml", config_toml_text("Balance configuration", {"soil_lag_days": 4, "snow_correction": "1.14", "recession_floor": "0.02", "cv_folds": 6})),
                setf("results/balance.json", balance_json(0.745, 0.68, 0.84, 0.91)),
                setf("results/balance_summary.tsv", summary_tsv(0.745, 0.68)),
                setf("report/balance_table.md", table_md(0.745, 0.68, 0.84, 0.91)),
                setf("notes/questions.json", questions_text([q1_open])),
            ],
            declared=[decl_method("config/balance.toml", "snow_correction", ["config_parameter"])],
        ),
        rnd(
            3,
            ops=[
                setf(
                    "protocol/hydrology_protocol.md",
                    protocol_text(
                        "Watershed nitrate balance protocol",
                        intro,
                        {"warmup_days": 45, "flow_quantile": "0.80", "calibration_years": 6, "snow_scheme": "degree_day"},
                    ),
                ),
                setf("results/balance.json", balance_json(0.745, 0.68, 0.81, 0.885, 0.032)),
                setf("notes/questions.json", questions_text([q1_more])),
            ],
            declared=[decl_method("protocol/hydrology_protocol.md", "flow_quantile", ["protocol_parameter"])],
        ),
        rnd(
            4,
            ops=[
                setf("config/balance.toml", config_toml_text("Balance configuration", {"soil_lag_days": 6, "snow_correction": "1.14", "recession_floor": "0.02", "cv_folds": 6})),
                setf("results/balance.json", balance_json(0.745, None, None, 0.879, 0.032)),
                setf(
                    "data/catchments.tsv",
                    csv_table(
                        ["catchment_id", "area_km2", "nitrate_kg_ha"],
                        [[row[0], row[1], row[3]] for row in data_rows if row[0] != "HZ-07"],
                        delimiter="\t",
                    ),
                ),
                setf("notes/questions.json", questions_text([q1_resolved, q2_open])),
            ],
            declared=[decl_method("config/balance.toml", "soil_lag_days", ["config_parameter"])],
        ),
        rnd(
            5,
            ops=[
                setf("results/balance.json", balance_json(0.745, 0.688, 0.80, 0.91, 0.032)),
                setf("notes/questions.json", questions_text([q1_resolved, q2_more])),
            ],
        ),
        rnd(
            6,
            ops=[
                setf("config/balance.toml", config_base),
                delf("results/legacy_balance.json"),
                setf("notes/questions.json", questions_text([q1_resolved, q2_resolved])),
            ],
        ),
        rnd(7, role="control", control_kind="no_change", ops=[]),
    ]
    return {
        "project": "hydro_watershed_balance",
        "domain": "hydrology",
        "title": "Watershed nitrate export water balance",
        "description": "Synthetic catchment nitrate balance with nested JSON diagnostics, mirrored TSV/Markdown results, TOML configuration rollback and persistent open questions.",
        "languages": ["en"],
        "format_track": "supported",
        "rounds": rounds,
    }


def project_robotics() -> dict:
    slam_code_base = (
        '"""Loop-closure calibration helpers for the LiDAR-inertial SLAM pipeline."""\n\n'
        "SUBMAP_WINDOW_BASE = 8\n"
        "SUBMAP_WINDOW = SUBMAP_WINDOW_BASE * 2\n"
        'ROBUST_KERNEL = "huber"\n'
        "KEYFRAME_STRIDE = 5\n\n\n"
        "def submap_bounds(keyframe_index):\n"
        '    """Return the inclusive keyframe bounds for a local submap."""\n'
        "    half_window = SUBMAP_WINDOW // 2\n"
        "    return keyframe_index - half_window, keyframe_index + half_window\n\n\n"
        "def robust_weight(residual):\n"
        '    """Return a Huber-style weight for a loop-closure residual."""\n'
        "    return 1.0 if abs(residual) <= 1.5 else 1.5 / abs(residual)\n"
    )
    slam_code_r2 = slam_code_base.replace("SUBMAP_WINDOW_BASE = 8\n", "SUBMAP_WINDOW_BASE = 12\n")
    legacy_pose = (
        '"""Legacy pose-graph helper retained only for reference."""\n\n'
        "LEGACY_DAMPING = 0.25\n"
    )
    candidates_header = ["candidate_id", "loop_score", "descriptor", "nb_matches"]
    candidates_rows = [
        ["LC-006", "0.418", "radial_gap", "14"],
        ["LC-011", "0.462", "ring_overlap", "19"],
        ["LC-014", "0.391", "radial_gap", "11"],
        ["LC-019", "0.437", "plane_ratio", "17"],
        ["LC-023", "0.405", "ring_overlap", "13"],
        ["LC-031", "0.451", "radial_gap", "16"],
    ]
    candidates_base = csv_table(candidates_header, candidates_rows)
    candidates_r2 = csv_table(candidates_header, [row for row in candidates_rows if row[0] not in {"LC-014", "LC-019"}])
    candidates_r4 = csv_table(
        ["candidate_id", "loop_score", "nb_matches"],
        [[row[0], row[1], row[3]] for row in candidates_rows if row[0] not in {"LC-014", "LC-019"}],
    )
    config_base = config_yaml_text(
        "LiDAR-inertial SLAM calibration",
        {"voxel_size_m": "0.35", "max_correspondence_dist": "1.20", "icp_iterations": 30},
    )
    config_r3 = config_yaml_text(
        "LiDAR-inertial SLAM calibration",
        {"voxel_size_m": "0.35", "max_correspondence_dist": "0.95", "icp_iterations": 30},
    )

    def calibration_csv(ate, loop_precision, map_drift):
        return csv_table(
            ["run", "ate_rmse", "loop_precision", "map_drift_pct"],
            [["calibration", ate, loop_precision, map_drift]],
        )

    baseline = {
        "README.md": (
            "# LiDAR-inertial SLAM loop-closure calibration\n\n"
            "Synthetic tuning project for loop-closure acceptance in a LiDAR-inertial\n"
            "SLAM pipeline.\n\n"
            "- `config/slam.yaml` holds calibration levers.\n"
            "- `src/slam_pipeline.py` derives a submap window from a base stride.\n"
            "- `data/loop_candidates.csv` is the candidate loop table.\n"
            "- `results/calibration.csv` is the one-row calibration result table.\n"
            "- `logs/run.log` records calibration runs.\n"
        ),
        "docs/calibration_notes.md": (
            "# Calibration notes\n\n"
            "Loop candidates are scored by scan overlap and plane consistency. Values are\n"
            "synthetic and no sensor data are included.\n"
        ),
        "config/slam.yaml": config_base,
        "src/slam_pipeline.py": slam_code_base,
        "src/legacy_pose_graph.py": legacy_pose,
        "data/loop_candidates.csv": candidates_base,
        "results/calibration.csv": calibration_csv(0.412, 0.863, 0.92),
        "logs/run.log": "[2027-01-01T09:10:00Z] calibration run 01 seed=4103 status=ok\n",
    }

    rounds = [
        rnd(1, role="baseline", ops=[setf(path, text) for path, text in baseline.items()]),
        rnd(
            2,
            ops=[
                setf("src/slam_pipeline.py", slam_code_r2),
                setf("data/loop_candidates.csv", candidates_r2),
                setf("results/calibration.csv", calibration_csv(0.385, 0.863, 0.92)),
            ],
            declared=[decl_method("src/slam_pipeline.py", "SUBMAP_WINDOW_BASE", ["indirect_reference"])],
        ),
        rnd(
            3,
            ops=[
                setf("config/slam.yaml", config_r3),
                delf("src/legacy_pose_graph.py"),
                setf("results/calibration.csv", calibration_csv(0.361, None, 0.92)),
            ],
            declared=[decl_method("config/slam.yaml", "max_correspondence_dist", ["config_parameter"])],
        ),
        rnd(
            4,
            ops=[setf("data/loop_candidates.csv", candidates_r4)],
        ),
        rnd(
            5,
            ops=[setf("results/calibration.csv", calibration_csv(0.361, 0.874, 0.92))],
        ),
        rnd(
            6,
            role="control",
            control_kind="seed_or_rerun_only",
            ops=[
                setf(
                    "logs/run.log",
                    "[2027-01-01T09:40:00Z] calibration run 06 seed=4103 status=rerun-ok\n"
                    "[2027-01-01T09:40:02Z] artefacts unchanged; calibration replayed from cached inputs\n",
                )
            ],
        ),
        rnd(
            7,
            ops=[
                setf("config/slam.yaml", config_base),
                setf("results/calibration.csv", calibration_csv(0.385, 0.874, 0.92)),
            ],
        ),
    ]
    return {
        "project": "robo_slam_calibration",
        "domain": "robotics",
        "title": "LiDAR-inertial SLAM loop-closure calibration",
        "description": "Synthetic SLAM calibration with CSV numeric lifecycle, data row/column deletion, Python/ YAML levers and configuration rollback.",
        "languages": ["en"],
        "format_track": "supported",
        "rounds": rounds,
    }


def project_astronomy() -> dict:
    intro = [
        "Candidates are vetted with odd-even depth tests, centroid offsets and a",
        "detrended transit search. This project is synthetic.",
    ]
    protocol_base = protocol_text(
        "Transit vetting protocol",
        intro,
        {"snr_threshold": "7.5", "odd_even_sigma": "3.0", "duty_cycle_max": "0.12", "detrend_window_hours": 12},
    )
    protocol_r2 = protocol_text(
        "Transit vetting protocol",
        intro,
        {"snr_threshold": "7.5", "odd_even_sigma": "3.0", "duty_cycle_max": "0.12", "detrend_window_hours": 9},
    )
    config_base = config_json_text({"min_transit_count": 2, "centroid_sigma": 4.5, "max_odd_even_sigma": 3.0})
    config_r3 = config_json_text({"min_transit_count": 3, "centroid_sigma": 4.5, "max_odd_even_sigma": 3.0})
    candidates_header = ["candidate_id", "transit_depth_ppm", "snr", "crowding_index"]
    candidates_rows = [
        ["TIC-1007", "1240", "12.8", "0.031"],
        ["TIC-1024", "860", "9.4", "0.052"],
        ["TIC-1042", "1510", "15.2", "0.018"],
        ["TIC-1063", "740", "8.1", "0.067"],
        ["TIC-1081", "980", "10.6", "0.044"],
        ["TIC-1098", "1105", "11.9", "0.039"],
    ]
    candidates_base = csv_table(candidates_header, candidates_rows)
    candidates_r5 = csv_table(candidates_header, [row for row in candidates_rows if row[0] != "TIC-1081"])

    def vetting_json(precision, recall, brier, ece, reliability=ABSENT):
        calibration = {"brier": brier, "ece": ece}
        if reliability is not ABSENT:
            calibration["reliability_slope"] = reliability
        return results_json(
            "transit_vetting",
            {"precision": precision, "recall": recall, "calibration": calibration},
        )

    def vetting_md(precision, recall, brier, ece):
        return md_table_text(
            "Headline vetting metrics",
            ["run", "precision", "recall", "calibration.brier", "calibration.ece"],
            ["vetting_pass", precision, recall, brier, ece],
        )

    def claims(c1_status, c2_statement, c3_status):
        return claims_text(
            [
                {
                    "claim_id": "C1",
                    "status": c1_status,
                    "statement": "The candidate depths are consistent with planet-sized companions.",
                },
                {
                    "claim_id": "C2",
                    "status": "supported",
                    "statement": c2_statement,
                },
                {
                    "claim_id": "C3",
                    "status": c3_status,
                    "statement": "Centroid offsets rule out background binaries for the bright sample.",
                },
            ]
        )

    c2_base = "Odd-even depth differences are below two sigma for eight of nine candidates."
    c2_r4 = "Odd-even depth differences are below two sigma for nine of ten candidates."
    claims_base = claims("supported", c2_base, "open")
    claims_r4 = claims("retracted", c2_r4, "open")
    claims_r6 = claims("retracted", c2_r4, "supported")

    q1_open = {"question_id": "Q1", "status": "open", "notes": ["Inspect the two deep events near the sector gap."]}
    q1_more = {
        "question_id": "Q1",
        "status": "open",
        "notes": [
            "Inspect the two deep events near the sector gap.",
            "Gap events remain unmatched after the odd-even check.",
        ],
    }
    q1_resolved = {"question_id": "Q1", "status": "resolved", "notes": q1_more["notes"]}
    q2_open = {"question_id": "Q2", "status": "open", "notes": ["Compare centroid offsets against the bright-star control sample."]}
    q2_more = {
        "question_id": "Q2",
        "status": "open",
        "notes": [
            "Compare centroid offsets against the bright-star control sample.",
            "Control sample shows a mild offset trend.",
        ],
    }
    q2_resolved = {"question_id": "Q2", "status": "resolved", "notes": q2_more["notes"]}
    q3_open = {"question_id": "Q3", "status": "open", "notes": ["Check whether the crowding index drives the residual false alarms."]}
    q3_more = {
        "question_id": "Q3",
        "status": "open",
        "notes": [
            "Check whether the crowding index drives the residual false alarms.",
            "Residual alarms persist after the crowding cut.",
        ],
    }
    q3_resolved = {"question_id": "Q3", "status": "resolved", "notes": q3_more["notes"]}

    baseline = {
        "README.md": (
            "# Transit candidate vetting\n\n"
            "Synthetic vetting pipeline for planet-like transit candidates.\n\n"
            "- `protocol/vetting_protocol.md` records vetting parameters.\n"
            "- `config/vetting.json` holds classifier-adjacent vetting levers.\n"
            "- `src/vetting_model.py` defines the vetting classifier and call sites.\n"
            "- `results/vetting.json` holds nested metrics; `report/vetting_table.md`\n"
            "  mirrors headline values.\n"
            "- `report/claims.json` and `notes/questions.json` record conclusions and\n"
            "  open questions.\n"
            "- `data/candidates.csv` is the candidate table.\n"
        ),
        "docs/vetting_notes.md": (
            "# Vetting notes\n\n"
            "Odd-even and centroid checks are applied before classifier training. All\n"
            "candidates and values are synthetic; no telescope data are included.\n"
        ),
        "protocol/vetting_protocol.md": protocol_base,
        "config/vetting.json": config_base,
        "src/vetting_model.py": astro_code(),
        "results/legacy_vetting.json": results_json("legacy_vetting", {"legacy_flag_rate": 0.173}),
        "results/vetting.json": vetting_json(0.912, 0.884, 0.062, 0.027),
        "report/vetting_table.md": vetting_md(0.912, 0.884, 0.062, 0.027),
        "report/claims.json": claims_base,
        "notes/questions.json": questions_text([]),
        "data/candidates.csv": candidates_base,
    }

    rounds = [
        rnd(1, role="baseline", ops=[setf(path, text) for path, text in baseline.items()]),
        rnd(
            2,
            ops=[
                setf("protocol/vetting_protocol.md", protocol_r2),
                setf("src/vetting_model.py", astro_code(n_estimators=500, max_depth=12)),
                setf("results/vetting.json", vetting_json(0.925, 0.884, 0.062, 0.027)),
                setf("report/vetting_table.md", vetting_md(0.925, 0.884, 0.062, 0.027)),
                setf("notes/questions.json", questions_text([q1_open])),
            ],
            declared=[
                decl_method("protocol/vetting_protocol.md", "detrend_window_hours", ["protocol_parameter"]),
                decl_model_def("src/vetting_model.py", "ExtraTreesClassifier", ["hyperparameter"]),
            ],
        ),
        rnd(
            3,
            ops=[
                setf("config/vetting.json", config_r3),
                setf("results/vetting.json", vetting_json(0.925, 0.884, 0.062, 0.027, 1.04)),
                setf("notes/questions.json", questions_text([q1_more, q2_open])),
            ],
            declared=[decl_method("config/vetting.json", "min_transit_count", ["config_parameter"])],
        ),
        rnd(
            4,
            ops=[
                setf("report/claims.json", claims_r4),
                setf("results/vetting.json", vetting_json(0.925, None, 0.062, 0.027, 1.04)),
                setf("notes/questions.json", questions_text([q1_resolved, q2_more])),
            ],
        ),
        rnd(
            5,
            ops=[
                setf("src/vetting_model.py", astro_code(base_cls="RandomForestClassifier", n_estimators=220, max_depth=8)),
                setf("data/candidates.csv", candidates_r5),
                setf("results/vetting.json", vetting_json(0.925, 0.861, 0.071, 0.027, 1.04)),
                setf("notes/questions.json", questions_text([q1_resolved, q2_resolved])),
            ],
            declared=[decl_model_replaced("src/vetting_model.py", "RandomForestClassifier", ["alias", "reassignment"])],
        ),
        rnd(
            6,
            ops=[
                setf(
                    "src/vetting_model.py",
                    astro_code(base_cls="RandomForestClassifier", n_estimators=220, max_depth=8, predictor="fallback_model"),
                ),
                setf("results/vetting.json", vetting_json(0.925, 0.872, 0.071, 0.027, 1.04)),
                setf("report/claims.json", claims_r6),
                setf("notes/questions.json", questions_text([q1_resolved, q2_resolved, q3_open])),
            ],
            declared=[
                decl_model_call(
                    "src/vetting_model.py",
                    "predict",
                    "GradientBoostingClassifier",
                    ["alias", "reassignment", "indirect_reference"],
                )
            ],
        ),
        rnd(
            7,
            ops=[
                setf("protocol/vetting_protocol.md", protocol_base),
                setf("results/vetting.json", vetting_json(0.925, 0.884, 0.071, 0.027, 1.04)),
                setf("notes/questions.json", questions_text([q1_resolved, q2_resolved, q3_more])),
            ],
        ),
        rnd(
            8,
            ops=[
                delf("results/legacy_vetting.json"),
                setf("notes/questions.json", questions_text([q1_resolved, q2_resolved, q3_resolved])),
            ],
        ),
    ]
    return {
        "project": "astro_transit_vetting",
        "domain": "astronomy",
        "title": "Transit candidate vetting for a synthetic survey",
        "description": "Synthetic transit-vetting pipeline with nested JSON metrics, Markdown mirror, claim retraction, persistent questions, protocol restoration and Python model changes.",
        "languages": ["en"],
        "format_track": "supported",
        "rounds": rounds,
    }


def project_linguistics() -> dict:
    base_r = lingo_r(ntree_base=500, window_base=10, active="rf_fit")
    r2_r = lingo_r(ntree_base=800, window_base=10, active="rf_fit")
    r3_r = lingo_r(ntree_base=800, window_base=14, active="rf_fit")
    r5_r = lingo_r(ntree_base=800, window_base=14, active="rf_fit", rf_class_override="ranger")
    r6_r = lingo_r(ntree_base=800, window_base=14, active="lm_fit", rf_class_override="ranger")

    def drift_yaml(cv_rmse, r2, mae):
        return results_yaml(
            "diachronic_lexical_drift",
            {"cv_rmse": cv_rmse, "holdout": {"r2": r2, "mae": mae}},
        )

    def drift_tex(cv_rmse, r2, mae):
        return tex_table_text(
            "Headline diachronic drift metrics.",
            ["corpus", "cv_rmse", "holdout.r2", "holdout.mae"],
            ["periodicals", cv_rmse, r2, mae],
        )

    old_normalizer = (
        "# Archived token normaliser retained for provenance.\n"
        "normalise_token <- function(token) {\n"
        '  gsub("[^a-z]", "", tolower(token))\n'
        "}\n"
    )
    baseline = {
        "README.md": (
            "# Diachronic lexical drift in 19th-century periodicals\n\n"
            "Synthetic R analysis of lexical drift across periodical volumes.\n\n"
            "- `analysis/drift_model.R` defines the random-forest drift model and a\n"
            "  predict call through an active-model alias.\n"
            "- `results/drift_metrics.yaml` holds numeric metrics (YAML nodes).\n"
            "- `report/drift_table.tex` mirrors headline metrics in a LaTeX table.\n"
            "- `analysis/old_normalizer.R` is an archived token normaliser.\n"
            "\nAll corpora and numbers are synthetic.\n"
        ),
        "docs/coding_manual.md": (
            "# Coding manual\n\n"
            "Use snake_case for R objects, keep corpus identifiers opaque, and record\n"
            "the token window in the analysis script.\n"
        ),
        "analysis/drift_model.R": base_r,
        "analysis/old_normalizer.R": old_normalizer,
        "results/drift_metrics.yaml": drift_yaml(0.184, 0.712, 0.196),
        "report/drift_table.tex": drift_tex(0.184, 0.712, 0.196),
    }

    rounds = [
        rnd(1, role="baseline", ops=[setf(path, text) for path, text in baseline.items()]),
        rnd(
            2,
            ops=[
                setf("analysis/drift_model.R", r2_r),
                setf("results/drift_metrics.yaml", drift_yaml(0.172, 0.731, 0.196)),
                setf("report/drift_table.tex", drift_tex(0.172, 0.731, 0.196)),
            ],
            declared=[
                decl_model_def("analysis/drift_model.R", "randomForest", ["alias", "hyperparameter"]),
            ],
        ),
        rnd(
            3,
            ops=[
                setf("analysis/drift_model.R", r3_r),
                setf("results/drift_metrics.yaml", drift_yaml(0.172, 0.731, 0.203)),
            ],
            declared=[decl_method("analysis/drift_model.R", "window_base", ["indirect_reference"])],
        ),
        rnd(
            4,
            role="control",
            control_kind="docs_only",
            ops=[
                setf(
                    "README.md",
                    (
                        "# Diachronic lexical drift in 19th-century periodicals\n\n"
                        "Synthetic R analysis of lexical drift across periodical volumes.\n\n"
                        "- `analysis/drift_model.R` defines the random-forest drift model and a\n"
                        "  predict call through an active-model alias.\n"
                        "- `results/drift_metrics.yaml` holds numeric metrics (YAML nodes).\n"
                        "- `report/drift_table.tex` mirrors headline metrics in a LaTeX table.\n"
                        "- `analysis/old_normalizer.R` is an archived token normaliser.\n"
                        "\nAll corpora and numbers are synthetic.\n\n"
                        "## Reproducibility\n\n"
                        "The analysis script is the source of truth for model settings. The R\n"
                        "session used for the illustrative run is not shipped.\n"
                    ),
                ),
                setf(
                    "docs/coding_manual.md",
                    (
                        "# Coding manual\n\n"
                        "Use snake_case for R objects, keep corpus identifiers opaque, and record\n"
                        "the token window in the analysis script.\n\n"
                        "## Tables\n\n"
                        "LaTeX table headers escape underscores; report values are rounded to\n"
                        "three decimals.\n"
                    ),
                ),
            ],
        ),
        rnd(
            5,
            ops=[
                setf("analysis/drift_model.R", r5_r),
                setf("results/drift_metrics.yaml", drift_yaml(0.166, 0.731, 0.203)),
                delf("analysis/old_normalizer.R"),
            ],
            declared=[
                decl_model_replaced("analysis/drift_model.R", "ranger", ["alias", "reassignment"]),
            ],
        ),
        rnd(
            6,
            ops=[
                setf("analysis/drift_model.R", r6_r),
                setf("results/drift_metrics.yaml", drift_yaml(0.166, 0.739, 0.203)),
            ],
            declared=[
                decl_model_call(
                    "analysis/drift_model.R",
                    "predict",
                    "lm",
                    ["alias", "reassignment", "indirect_reference"],
                )
            ],
        ),
        rnd(
            7,
            ops=[
                setf("analysis/drift_model.R", r3_r),
                setf("results/drift_metrics.yaml", drift_yaml(0.172, 0.739, 0.203)),
            ],
        ),
    ]
    return {
        "project": "lingo_diachronic_drift",
        "domain": "computational_linguistics",
        "title": "Diachronic lexical drift in 19th-century periodicals",
        "description": "Synthetic R/YAML/LaTeX project (unfamiliar formats) with R model definition/replacement/call changes, YAML metric lifecycle, byte rollback and a YAML-LaTeX cross-format relation.",
        "languages": ["en"],
        "format_track": "unfamiliar",
        "rounds": rounds,
    }


def project_archaeology() -> dict:
    r_base = archaeo_r(thick=5, reservoir=35, depth_step=4, bacon_fit="Bacon")
    r2 = archaeo_r(thick=8, reservoir=35, depth_step=4, bacon_fit="Bacon")
    r3 = archaeo_r(thick=8, reservoir=42, depth_step=4, bacon_fit="Bacon")
    r4 = archaeo_r(thick=8, reservoir=42, depth_step=4, bacon_fit="Bchronology")
    r5 = archaeo_r(thick=8, reservoir=42, depth_step=4, bacon_fit="Bchronology", comments=True)
    r6 = archaeo_r(thick=8, reservoir=42, depth_step=6, bacon_fit="Bchronology", comments=True)
    r7 = archaeo_r(thick=8, reservoir=42, depth_step=6, bacon_fit="Bchronology", comments=True)

    def chrono_xml(agreement, mae, coverage):
        return results_xml(
            "midden_chronology",
            {
                "model_agreement": agreement,
                "holdout": {"mae_yr": mae, "coverage": coverage},
            },
        )

    def chrono_tex(agreement, mae, coverage):
        return tex_table_text(
            "Headline chronology metrics.",
            ["site", "model_agreement", "holdout.mae_yr", "holdout.coverage"],
            ["midden", agreement, mae, coverage],
        )

    baseline = {
        "README.md": (
            "# Radiocarbon chronology of a coastal midden\n\n"
            "Synthetic Bayesian age-depth modelling project.\n\n"
            "- `analysis/chronology_model.R` defines the Bacon/Bchronology models and\n"
            "  a predict call through the primary-model alias.\n"
            "- `results/chronology.xml` holds numeric metrics as XML elements.\n"
            "- `report/chronology_table.tex` mirrors headline metrics in a LaTeX table.\n"
            "\nAll dates and values are synthetic.\n"
        ),
        "docs/dating_notes.md": (
            "# Dating notes\n\n"
            "Reservoir offsets are applied before calibration; phases are illustrative\n"
            "and no real archaeological samples are included.\n"
        ),
        "analysis/chronology_model.R": r_base,
        "results/chronology.xml": chrono_xml(0.842, 31.5, 0.914),
        "report/chronology_table.tex": chrono_tex(0.842, 31.5, 0.914),
    }

    rounds = [
        rnd(1, role="baseline", ops=[setf(path, text) for path, text in baseline.items()]),
        rnd(
            2,
            ops=[
                setf("analysis/chronology_model.R", r2),
                setf("results/chronology.xml", chrono_xml(0.861, 31.5, 0.914)),
                setf("report/chronology_table.tex", chrono_tex(0.861, 31.5, 0.914)),
            ],
            declared=[
                decl_model_def("analysis/chronology_model.R", "Bacon", ["alias", "hyperparameter", "indirect_reference"]),
            ],
        ),
        rnd(
            3,
            ops=[
                setf("analysis/chronology_model.R", r3),
                setf("results/chronology.xml", chrono_xml(0.861, 29.8, 0.914)),
            ],
            declared=[decl_method("analysis/chronology_model.R", "reservoir_offset", ["indirect_reference"])],
        ),
        rnd(
            4,
            ops=[
                setf("analysis/chronology_model.R", r4),
                setf("results/chronology.xml", chrono_xml(0.861, 29.8, 0.892)),
            ],
            declared=[
                decl_model_replaced("analysis/chronology_model.R", "Bchronology", ["alias", "reassignment"]),
            ],
        ),
        rnd(
            5,
            role="control",
            control_kind="format_only",
            ops=[setf("analysis/chronology_model.R", r5)],
        ),
        rnd(
            6,
            ops=[
                setf("analysis/chronology_model.R", r6),
                setf("results/chronology.xml", chrono_xml(None, 29.8, 0.892)),
            ],
            declared=[decl_method("analysis/chronology_model.R", "depth_step_cm", ["indirect_reference"])],
        ),
        rnd(
            7,
            ops=[
                setf("analysis/chronology_model.R", r7),
                setf("results/chronology.xml", chrono_xml(0.861, 31.5, 0.892)),
            ],
        ),
    ]
    return {
        "project": "archaeo_radiocarbon_chronology",
        "domain": "archaeology",
        "title": "Radiocarbon chronology of a coastal midden (synthetic)",
        "description": "Synthetic R/XML/LaTeX project (unfamiliar formats) with XML metric lifecycle, R model definition/replacement/method changes and an XML-LaTeX cross-format relation.",
        "languages": ["en"],
        "format_track": "unfamiliar",
        "rounds": rounds,
    }


PROJECT_BUILDERS = [
    project_materials,
    project_hydrology,
    project_robotics,
    project_astronomy,
    project_linguistics,
    project_archaeology,
]


# ---------------------------------------------------------------------------
# hashing, package assembly, materialization
# ---------------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_hash_file(path: Path, entries: list[tuple[str, str]], title: str):
    lines = [f"# {title}"]
    for rel, digest in entries:
        lines.append(f"{digest}  {rel}")
    write_text(path, "\n".join(lines) + "\n")


def build_corpus():
    manifest_projects = []
    expected_projects = []
    for builder in PROJECT_BUILDERS:
        spec = builder()
        manifest_project, expected_project = build_project(spec)
        manifest_projects.append(manifest_project)
        expected_projects.append(expected_project)
    manifest = {
        "schema_version": MANIFEST_SCHEMA,
        "corpus_version": CORPUS_VERSION,
        "round_semantics": "full_snapshot_after_round",
        "path_conventions": (
            "Project-relative forward-slash paths. Full UTF-8 text snapshots after each round; "
            "absence means deletion. Baseline is round 1 with no predecessor."
        ),
        "format_track": {
            "supported": [p["project"] for p in manifest_projects if p["format_track"] == "supported"],
            "unfamiliar": [p["project"] for p in manifest_projects if p["format_track"] == "unfamiliar"],
        },
        "projects": manifest_projects,
    }
    expected = {
        "corpus_version": CORPUS_VERSION,
        "taxonomy_version": TAXONOMY_VERSION,
        "projects": expected_projects,
    }
    return manifest, expected


def summarize(manifest: dict, expected: dict) -> dict:
    type_counts: dict[str, int] = {}
    format_counts: dict[str, int] = {}
    scope_counts: dict[str, int] = {}
    projects_summary = []
    cross_projects = set()
    role_counts = {"baseline": 0, "control": 0, "substantive": 0}
    control_kinds: dict[str, int] = {}
    for project_exp in expected["projects"]:
        pid = project_exp["project"]
        project_events = 0
        project_supported = 0
        project_unfamiliar = 0
        n_rounds = len(project_exp["rounds"])
        for rr in project_exp["rounds"]:
            role_counts[rr["role"]] += 1
            if rr["role"] == "control":
                control_kinds[rr["control_kind"]] = control_kinds.get(rr["control_kind"], 0) + 1
            for event in rr["expected_events"]:
                project_events += 1
                type_counts[event["type"]] = type_counts.get(event["type"], 0) + 1
                format_counts[event["format"]] = format_counts.get(event["format"], 0) + 1
                scope_counts[event["format_scope"]] = scope_counts.get(event["format_scope"], 0) + 1
                if event["format_scope"] == "supported":
                    project_supported += 1
                else:
                    project_unfamiliar += 1
                if event["type"] == "cross_file_related":
                    cross_projects.add(pid)
        projects_summary.append(
            {
                "project": pid,
                "domain": project_exp["domain"],
                "format_track": project_exp["format_track"],
                "rounds": n_rounds,
                "events": project_events,
                "supported_events": project_supported,
                "unfamiliar_events": project_unfamiliar,
            }
        )
    total_events = sum(type_counts.values())
    return {
        "corpus_version": CORPUS_VERSION,
        "taxonomy_version": TAXONOMY_VERSION,
        "schema_version": MANIFEST_SCHEMA,
        "projects": projects_summary,
        "totals": {
            "projects": len(projects_summary),
            "rounds": sum(role_counts.values()),
            "role_counts": role_counts,
            "control_kinds": control_kinds,
            "events": total_events,
            "supported_events": scope_counts.get("supported", 0),
            "unfamiliar_events": scope_counts.get("unfamiliar", 0),
            "cross_format_projects": sorted(cross_projects),
        },
        "type_counts": {name: type_counts[name] for name in TYPE_ORDER if name in type_counts},
        "format_counts": {name: format_counts[name] for name in FORMATS if name in format_counts},
        "format_scope_counts": {name: scope_counts[name] for name in ["supported", "unfamiliar"] if name in scope_counts},
    }


def materialize(manifest: dict):
    target_root = BUILD_ROOT / "materialized"
    if target_root.exists():
        shutil.rmtree(target_root)
    for project in manifest["projects"]:
        for round_entry in project["rounds"]:
            base = target_root / project["project"] / f"round_{round_entry['round']:02d}"
            for rel_path, content in round_entry["files"].items():
                target = base / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the held-out v0.0.17 corpus (label-bearing).")
    parser.add_argument("--skip-package", action="store_true", help="do not write package.sha256 (development only)")
    parser.add_argument("--no-materialize", action="store_true", help="skip materializing snapshots under build/heldout-v017")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    manifest, expected = build_corpus()
    taxonomy = build_taxonomy()

    write_text(CORPUS_ROOT / "corpus" / "manifest.json", json_text(manifest))
    write_text(CORPUS_ROOT / "expected" / "expected_events.json", json_text(expected))
    write_text(CORPUS_ROOT / "taxonomy.json", json_text(taxonomy))

    corpus_entries = [
        ("corpus/manifest.json", sha256_file(CORPUS_ROOT / "corpus" / "manifest.json")),
        ("expected/expected_events.json", sha256_file(CORPUS_ROOT / "expected" / "expected_events.json")),
        ("taxonomy.json", sha256_file(CORPUS_ROOT / "taxonomy.json")),
    ]
    write_hash_file(
        CORPUS_ROOT / "corpus.sha256",
        corpus_entries,
        f"Frozen corpus assets for {CORPUS_VERSION}; hash of this file is the aggregate corpus fingerprint.",
    )
    corpus_fingerprint = sha256_file(CORPUS_ROOT / "corpus.sha256")

    expected_by_id = {p["project"]: p for p in expected["projects"]}
    subset_projects = []
    facts = []
    for pid in COMPARISON_PROJECTS:
        proj = expected_by_id[pid]
        rounds = [rr["round"] for rr in proj["rounds"]]
        events = [
            {
                "event_id": event["event_id"],
                "project": event["project"],
                "round": event["round"],
                "type": event["type"],
                "target": event["target"],
                "format": event["format"],
                "format_scope": event["format_scope"],
            }
            for rr in proj["rounds"]
            for event in rr["expected_events"]
        ]
        subset_projects.append(
            {
                "project": pid,
                "domain": proj["domain"],
                "format_track": proj["format_track"],
                "rounds": rounds,
                "event_count": len(events),
            }
        )
        facts.extend(events)
    comparison_subset = {
        "schema_version": COMPARISON_SCHEMA,
        "corpus_version": CORPUS_VERSION,
        "blind": True,
        "warning": (
            "LABEL-BEARING: this subset lists frozen expected facts for the direct-Codex "
            "comparison. Do not read it while implementing a predictor."
        ),
        "selection": (
            "Deterministic two-project subset: one supported-format project and one "
            "unfamiliar-format project; all rounds of both projects are included."
        ),
        "corpus_freeze_sha256": corpus_fingerprint,
        "expected_sha256": dict(corpus_entries)["expected/expected_events.json"],
        "counts": {
            "projects": len(subset_projects),
            "rounds": sum(len(p["rounds"]) for p in subset_projects),
            "events": len(facts),
            "supported_events": sum(1 for fact in facts if fact["format_scope"] == "supported"),
            "unfamiliar_events": sum(1 for fact in facts if fact["format_scope"] == "unfamiliar"),
        },
        "projects": subset_projects,
        "facts": facts,
    }
    write_text(CORPUS_ROOT / "comparison_subset.json", json_text(comparison_subset))

    summary = summarize(manifest, expected)
    summary["hashes"] = {
        "corpus/manifest.json": dict(corpus_entries)["corpus/manifest.json"],
        "expected/expected_events.json": dict(corpus_entries)["expected/expected_events.json"],
        "taxonomy.json": dict(corpus_entries)["taxonomy.json"],
        "corpus.sha256": corpus_fingerprint,
        "comparison_subset.json": sha256_file(CORPUS_ROOT / "comparison_subset.json"),
    }
    summary["comparison_subset"] = {
        "path": "comparison_subset.json",
        "projects": COMPARISON_PROJECTS,
        "counts": comparison_subset["counts"],
        "sha256": summary["hashes"]["comparison_subset.json"],
        "blind": True,
    }

    if not args.no_materialize:
        materialize(manifest)

    if not args.skip_package:
        package_files = [
            "README.md",
            "evaluate.py",
            "taxonomy.json",
            "corpus/manifest.json",
            "expected/expected_events.json",
            "corpus.sha256",
            "comparison_subset.json",
            "tools/build_corpus.py",
            "tools/validate_corpus.py",
        ]
        package_entries = []
        for rel in package_files:
            path = CORPUS_ROOT / rel
            if not path.exists():
                raise SystemExit(f"error: package file missing: {path}")
            package_entries.append((rel, sha256_file(path)))
        write_hash_file(
            CORPUS_ROOT / "package.sha256",
            package_entries,
            f"Package checksums for {CORPUS_VERSION} (excludes package.sha256 itself); generated last.",
        )
        summary["hashes"]["package.sha256"] = sha256_file(CORPUS_ROOT / "package.sha256")
        summary["package_files"] = [rel for rel, _ in package_entries]
    write_text(BUILD_ROOT / "build_summary.json", json_text(summary))

    if not args.quiet:
        totals = summary["totals"]
        print(f"Built {CORPUS_VERSION}: {totals['projects']} projects, {totals['rounds']} rounds, {totals['events']} events "
              f"(supported={totals['supported_events']}, unfamiliar={totals['unfamiliar_events']})")
        print(f"corpus.sha256 fingerprint: {corpus_fingerprint}")
        if "package.sha256" in summary["hashes"]:
            print(f"package.sha256: {summary['hashes']['package.sha256']}")
        print(f"comparison_subset.json: {summary['hashes']['comparison_subset.json']} ({comparison_subset['counts']['events']} facts, {comparison_subset['counts']['rounds']} rounds)")
        print(f"build summary: {BUILD_ROOT / 'build_summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
