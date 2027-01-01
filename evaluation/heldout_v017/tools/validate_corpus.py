#!/usr/bin/env python3
"""Independent read-only consistency audit for the held-out v0.0.17 corpus.

This script does NOT import ``build_corpus.py`` and contains no prediction
oracle.  It re-derives every snapshot-verifiable event family from
``corpus/manifest.json`` according to the README contract, compares the result
against ``expected/expected_events.json``, audits declared method/model events
against code/config diffs, checks control-round invariants and coverage
requirements, and verifies ``corpus.sha256`` / ``package.sha256``.

Usage:
    python evaluation/heldout_v017/tools/validate_corpus.py

Exit code 0 with ``VALIDATION OK`` on success; non-zero with a diagnostic on
failure.  Read-only: it writes no files.
"""

from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")

EVENT_TYPES = [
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
]
DECLARED_TYPES = {
    "method_changed",
    "model_definition_changed",
    "model_replaced",
    "model_call_changed",
}
AUTO_TYPES = set(EVENT_TYPES) - DECLARED_TYPES
NUMERIC_TYPES = {
    "numeric_added",
    "numeric_modified",
    "numeric_became_empty",
    "numeric_from_empty",
    "historical_result_restored",
}
IDENTITY_KEYS = {
    "numeric_added": ["path", "field"],
    "numeric_modified": ["path", "field"],
    "numeric_became_empty": ["path", "field"],
    "numeric_from_empty": ["path", "field"],
    "historical_result_restored": ["path", "field"],
    "row_deleted": ["path", "row_key"],
    "column_deleted": ["path", "column"],
    "file_deleted": ["path"],
    "method_changed": ["path", "field"],
    "model_definition_changed": ["path", "model"],
    "model_replaced": ["path", "model"],
    "model_call_changed": ["path", "call", "model"],
    "cross_file_related": ["metric", "paths"],
    "result_superseded": ["path", "field"],
    "rollback_candidate": ["path"],
    "protocol_restored": ["path"],
    "conclusion_changed": ["path", "claim"],
    "question_persistent": ["question"],
}
CROSS_TOKEN = {
    "json_nested": "json",
    "csv": "csv",
    "tsv": "tsv",
    "yaml_results": "yaml",
    "xml_results": "xml",
    "markdown_table": "markdown",
    "latex_table": "latex",
}

CHECKS = 0


class ValidationError(Exception):
    pass


def check(condition, message):
    global CHECKS
    CHECKS += 1
    if not condition:
        raise ValidationError(message)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def pathsort(path: str) -> str:
    text = path.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return re.sub(r"/{2,}", "/", text)


# ---------------------------------------------------------------------------
# independent format/table parsers
# ---------------------------------------------------------------------------


def dec_or_none(token: str):
    token = (token or "").strip()
    if token == "" or token.lower() in {"null", "none"}:
        return None
    if not NUMBER_RE.fullmatch(token):
        raise ValidationError(f"non-numeric metric token: {token!r}")
    return Decimal(token)


def flatten_leaves(mapping, prefix=()):
    if not isinstance(mapping, dict):
        raise ValidationError("metrics block is not an object")
    out = {}
    for key, value in mapping.items():
        joined = prefix + (str(key),)
        if isinstance(value, dict):
            out.update(flatten_leaves(value, joined))
        else:
            out[".".join(joined)] = value
    return out


def yaml_subset(text: str) -> dict:
    root = {}
    stack = [(-1, root)]
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        if ":" not in line:
            raise ValidationError(f"invalid YAML line: {raw!r}")
        key, _, rest = line.partition(":")
        key = key.strip()
        rest = rest.strip()
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if rest == "":
            child = {}
            parent[key] = child
            stack.append((indent, child))
        elif rest.lower() in {"null", "~"}:
            parent[key] = None
        elif NUMBER_RE.fullmatch(rest):
            parent[key] = Decimal(rest)
        else:
            parent[key] = rest.strip("\"'")
    return root


def results_state(path: str, text: str):
    suffix = Path(path).suffix.lower()
    if suffix == ".json":
        doc = json.loads(text)
        raw_metrics = flatten_leaves(doc.get("metrics", {}))
        metrics = {}
        for key, value in raw_metrics.items():
            if value is None or value == "":
                metrics[key] = None
            elif isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValidationError(f"{path}: metrics.{key} is not numeric/empty: {value!r}")
            else:
                metrics[key] = Decimal(str(value))
        superseded = set()
        if "status" in doc:
            raw_status = flatten_leaves(doc["status"])
            for key, value in raw_status.items():
                check(isinstance(value, str), f"{path}: status.{key} must be a string")
                if value.strip().lower() == "superseded":
                    check(key in metrics, f"{path}: superseded status for missing metric {key!r}")
                    superseded.add(key)
        return metrics, None, superseded
    if suffix in {".yaml", ".yml"}:
        doc = yaml_subset(text)
        metrics = {}
        for key, value in flatten_leaves(doc.get("metrics", {})).items():
            if value is None:
                metrics[key] = None
            elif isinstance(value, Decimal):
                metrics[key] = value
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                metrics[key] = Decimal(str(value))
            else:
                raise ValidationError(f"{path}: metrics.{key} is not numeric/empty: {value!r}")
        return metrics, None, set()
    if suffix == ".xml":
        root = ET.fromstring(text)
        holder = root.find("metrics")
        check(holder is not None, f"{path}: XML has no <metrics> element")
        metrics = {}

        def walk(elem, prefix):
            for child in list(elem):
                joined = prefix + [child.tag]
                if len(child) == 0:
                    metrics[".".join(joined)] = dec_or_none(child.text or "")
                else:
                    walk(child, joined)

        walk(holder, [])
        return metrics, None, set()
    if suffix in {".csv", ".tsv"}:
        delimiter = "\t" if suffix == ".tsv" else ","
        rows = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter) if row]
        check(len(rows) == 2, f"{path}: results table must have exactly one data row")
        header = [cell.strip() for cell in rows[0]]
        check(len(rows[1]) == len(header), f"{path}: results row width mismatch")
        metrics = {}
        for idx in range(1, len(header)):
            metrics[header[idx]] = dec_or_none(rows[1][idx])
        return metrics, header, set()
    raise ValidationError(f"unsupported results path: {path}")


def table_state(path: str, text: str):
    suffix = Path(path).suffix.lower()
    if suffix == ".md":
        blocks = []
        current = []
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith("|") and line.endswith("|"):
                current.append([cell.strip() for cell in line.strip("|").split("|")])
            elif current:
                blocks.append(current)
                current = []
        if current:
            blocks.append(current)
        if len(blocks) != 1:
            return None
        block = blocks[0]
        if len(block) != 3:
            return None
        header, sep, row = block
        if len(header) != len(sep) or len(row) != len(header):
            return None
        metrics = {}
        for idx in range(1, len(header)):
            name = header[idx].strip().strip("`").replace("**", "")
            try:
                metrics[name] = dec_or_none(row[idx])
            except ValidationError:
                return None
        return metrics
    if suffix == ".tex":
        match = re.search(r"\\begin\{tabular\}\{[^}]*\}(.*?)\\end\{tabular\}", text, re.S)
        if not match:
            return None
        lines = []
        for raw in match.group(1).splitlines():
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
        for idx in range(1, len(header)):
            name = header[idx].replace(r"\_", "_").replace(r"\&", "&").replace(r"\%", "%").strip()
            try:
                metrics[name] = dec_or_none(row[idx])
            except ValidationError:
                return None
        return metrics
    return None


def is_result(path: str) -> bool:
    return path.startswith("results/") and Path(path).suffix.lower() in {".json", ".csv", ".tsv", ".yaml", ".yml", ".xml"}


def is_data(path: str) -> bool:
    return path.startswith("data/") and Path(path).suffix.lower() in {".csv", ".tsv"}


def is_table(path: str) -> bool:
    return path.startswith("report/") and Path(path).suffix.lower() in {".md", ".tex"}


def is_code(path: str) -> bool:
    return Path(path).suffix in {".py", ".R", ".r"} and (path.startswith("src/") or path.startswith("analysis/"))


def is_config(path: str) -> bool:
    return path.startswith("config/") and Path(path).suffix.lower() in {".yaml", ".yml", ".toml", ".json"}


def is_protocol(path: str) -> bool:
    return path.startswith("protocol/") and Path(path).suffix.lower() == ".md"


def metric_field(path: str, metric: str) -> str:
    return "metrics." + metric if Path(path).suffix.lower() in {".json", ".yaml", ".yml", ".xml"} else metric


def infer_format(path: str):
    if path == "report/claims.json":
        return "claims_json"
    if path == "notes/questions.json":
        return "questions_json"
    suffix = Path(path).suffix.lower()
    if path.startswith("results/"):
        return {".json": "json_nested", ".csv": "csv", ".tsv": "tsv", ".yaml": "yaml_results", ".yml": "yaml_results", ".xml": "xml_results"}.get(suffix)
    if path.startswith("data/"):
        return {".csv": "csv", ".tsv": "tsv"}.get(suffix)
    if path.startswith("report/"):
        return {".md": "markdown_table", ".tex": "latex_table"}.get(suffix)
    if path.startswith("protocol/"):
        return "protocol_md" if suffix == ".md" else None
    if path.startswith("config/"):
        return {".yaml": "config_yaml", ".yml": "config_yaml", ".toml": "config_toml", ".json": "config_json"}.get(suffix)
    if suffix == ".py":
        return "python"
    if suffix == ".r":
        return "r"
    return None


def cross_format(paths: list[str]):
    tokens = set()
    for p in paths:
        fmt = infer_format(p)
        if fmt not in CROSS_TOKEN:
            return None
        tokens.add(CROSS_TOKEN[fmt])
    if len(tokens) < 2:
        return None
    return "cross_format_" + "_".join(sorted(tokens))


# ---------------------------------------------------------------------------
# independent event derivation
# ---------------------------------------------------------------------------


def deletion_events(prev: dict, cur: dict):
    out = []
    for path in sorted(set(prev) - set(cur)):
        out.append(("file_deleted", {"path": path}))
    for path in sorted(set(prev) & set(cur)):
        if not is_data(path):
            continue
        delimiter = "\t" if path.endswith(".tsv") else ","
        old_rows = [r for r in csv.reader(io.StringIO(prev[path]), delimiter=delimiter) if r]
        new_rows = [r for r in csv.reader(io.StringIO(cur[path]), delimiter=delimiter) if r]
        old_header = [c.strip() for c in old_rows[0]]
        new_header = [c.strip() for c in new_rows[0]]
        check(old_header[0] == new_header[0], f"{path}: data table first column header changed")
        old_keys = [r[0].strip() for r in old_rows[1:]]
        new_keys = [r[0].strip() for r in new_rows[1:]]
        for column in old_header[1:]:
            if column not in new_header[1:]:
                out.append(("column_deleted", {"path": path, "column": column}))
        for key in old_keys:
            if key not in new_keys:
                out.append(("row_deleted", {"path": path, "row_key": key}))
        # every remaining difference must be explained by the derived deletions
        kept_cols = [c for c in old_header if c in new_header]
        keep_idx = [old_header.index(c) for c in kept_cols]
        pruned = [[row[i].strip() for i in keep_idx] for row in old_rows[1:] if row[0].strip() in set(new_keys)]
        expected_rows = [[cell.strip() for cell in row] for row in new_rows[1:]]
        check(
            pruned == expected_rows,
            f"{path}: data table changed beyond row/column deletion (undeclared data change)",
        )
    return out


def result_pairs(prev: dict, cur: dict):
    """Return [(metric, before, after, files)] for structured results and eligible tables."""
    participants = {}

    def add(path, metrics_old, metrics_new):
        for metric in sorted(set(metrics_old) & set(metrics_new)):
            before, after = metrics_old[metric], metrics_new[metric]
            if isinstance(before, Decimal) and isinstance(after, Decimal) and before != after:
                participants.setdefault((metric, before, after), []).append(path)

    for path in sorted(set(prev) & set(cur)):
        if is_result(path):
            old_metrics, _, _ = results_state(path, prev[path])
            new_metrics, _, _ = results_state(path, cur[path])
            add(path, old_metrics, new_metrics)
        elif is_table(path):
            old_metrics = table_state(path, prev[path])
            new_metrics = table_state(path, cur[path])
            if old_metrics is not None and new_metrics is not None:
                add(path, old_metrics, new_metrics)
    return participants


def numeric_events(snapshots: list[dict], round_number: int):
    prev = snapshots[round_number - 2]
    cur = snapshots[round_number - 1]
    history: dict[tuple[str, str], set] = {}
    for earlier in range(1, round_number):
        snapshot = snapshots[earlier - 1]
        for path in sorted(snapshot):
            if is_result(path):
                metrics, _, _ = results_state(path, snapshot[path])
                for metric, value in metrics.items():
                    if isinstance(value, Decimal):
                        history.setdefault((path, metric_field(path, metric)), set()).add(value)
    out = []
    for path in sorted(set(prev) & set(cur)):
        if not is_result(path):
            continue
        old_metrics, old_header, old_superseded = results_state(path, prev[path])
        new_metrics, new_header, new_superseded = results_state(path, cur[path])
        for metric in list(old_metrics.keys()) + [m for m in new_metrics if m not in old_metrics]:
            old_value = old_metrics.get(metric, "ABSENT")
            new_value = new_metrics.get(metric, "ABSENT")
            field = metric_field(path, metric)
            event_type = None
            if old_value == "ABSENT":
                if isinstance(new_value, Decimal):
                    event_type = "numeric_added"
                elif new_value is not None and new_value != "ABSENT":
                    raise ValidationError(f"{path}.{field}: unclassifiable old-absent transition")
            elif old_value is None:
                check(new_value != "ABSENT", f"{path}.{field}: empty field removed")
                if isinstance(new_value, Decimal):
                    event_type = "numeric_from_empty"
            elif isinstance(old_value, Decimal):
                check(new_value != "ABSENT", f"{path}.{field}: numeric field removed")
                if new_value is None:
                    event_type = "numeric_became_empty"
                elif isinstance(new_value, Decimal) and new_value != old_value:
                    if new_value in history.get((path, field), set()):
                        event_type = "historical_result_restored"
                    else:
                        event_type = "numeric_modified"
            if event_type:
                out.append((event_type, {"path": path, "field": field}))
        for metric in sorted(new_superseded - old_superseded):
            check(isinstance(new_metrics.get(metric), Decimal), f"{path}: superseded metric {metric} not numeric now")
            out.append(("result_superseded", {"path": path, "field": metric_field(path, metric)}))
    return out


def cross_events(snapshots: list[dict], round_number: int, numeric):
    prev = snapshots[round_number - 2]
    cur = snapshots[round_number - 1]
    base_pairs = {(target["path"], target["field"]) for event_type, target in numeric if event_type in NUMERIC_TYPES}
    participants = result_pairs(prev, cur)
    out = []
    for (metric, before, after), paths in sorted(participants.items()):
        unique = sorted(set(paths))
        if len(unique) < 2:
            continue
        structured = [p for p in unique if is_result(p)]
        if not structured:
            continue
        for p in structured:
            check((p, metric_field(p, metric)) in base_pairs, f"cross relation for {metric} lacks base numeric event at {p}")
        fmt = cross_format(unique)
        check(fmt is not None, f"cross relation for {metric} has no composite format: {unique}")
        out.append(("cross_file_related", {"metric": metric, "paths": unique}))
    return out


def restoration_events(snapshots: list[dict], round_number: int):
    prev = snapshots[round_number - 2]
    cur = snapshots[round_number - 1]
    out = []
    for path in sorted(set(prev) & set(cur)):
        if prev[path] == cur[path]:
            continue
        earlier_match = any(
            path in snapshots[k - 1] and snapshots[k - 1][path] == cur[path]
            for k in range(1, round_number - 1)
        )
        if not earlier_match:
            continue
        rollback_ok = (
            (path.startswith("src/") and Path(path).suffix == ".py")
            or (path.startswith("analysis/") and Path(path).suffix in {".R", ".r"})
            or is_config(path)
        )
        if rollback_ok:
            out.append(("rollback_candidate", {"path": path}))
        elif is_protocol(path):
            out.append(("protocol_restored", {"path": path}))
    return out


def claim_events(prev: dict, cur: dict):
    path = "report/claims.json"
    if path not in prev or path not in cur or prev[path] == cur[path]:
        return []
    old_doc = json.loads(prev[path])
    new_doc = json.loads(cur[path])
    old_items = {item["claim_id"]: item for item in old_doc.get("claims", [])}
    new_items = {item["claim_id"]: item for item in new_doc.get("claims", [])}
    check(set(old_items) == set(new_items), "claims were added or removed")
    out = []
    for cid in old_items:
        if old_items[cid].get("status") != new_items[cid].get("status") or old_items[cid].get("statement") != new_items[cid].get("statement"):
            out.append(("conclusion_changed", {"path": path, "claim": cid}))
    return out


def question_events(prev: dict, cur: dict):
    path = "notes/questions.json"
    if path not in prev or path not in cur or prev[path] == cur[path]:
        return []
    old_doc = json.loads(prev[path])
    new_doc = json.loads(cur[path])
    old_items = {item["question_id"]: item for item in old_doc.get("questions", [])}
    new_items = {item["question_id"]: item for item in new_doc.get("questions", [])}
    out = []
    for qid in sorted(set(old_items) & set(new_items)):
        old_item, new_item = old_items[qid], new_items[qid]
        if old_item.get("status") != "open" or new_item.get("status") != "open":
            continue
        old_notes = list(old_item.get("notes", []))
        new_notes = list(new_item.get("notes", []))
        check(new_notes[: len(old_notes)] == old_notes, f"question {qid}: notes rewritten rather than appended")
        if len(new_notes) > len(old_notes):
            out.append(("question_persistent", {"question": qid}))
    return out


def derive_auto(snapshots: list[dict], round_number: int):
    prev = snapshots[round_number - 2]
    cur = snapshots[round_number - 1]
    numeric = numeric_events(snapshots, round_number)
    events = deletion_events(prev, cur)
    events += numeric
    events += cross_events(snapshots, round_number, numeric)
    events += restoration_events(snapshots, round_number)
    events += claim_events(prev, cur)
    events += question_events(prev, cur)
    return events


# ---------------------------------------------------------------------------
# code/config parsing for declared method/model auditing
# ---------------------------------------------------------------------------


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def py_objects(code: str):
    text = "\n".join(line.split("#", 1)[0].rstrip() for line in code.splitlines())
    assignments = {}
    for line in text.splitlines():
        if not line[:1].isalpha() and not line.startswith("_"):
            continue
        match = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.+)$", line.strip())
        if match:
            assignments[match.group(1)] = normalize(match.group(2))
    objects, aliases = {}, {}
    for name, rhs in assignments.items():
        ctor = re.match(r"^([A-Za-z_]\w*)\((.*)\)$", rhs)
        if ctor:
            objects[name] = {"class": ctor.group(1), "ctor": rhs, "args": ctor.group(2)}
        elif re.fullmatch(r"[A-Za-z_]\w*", rhs):
            aliases[name] = rhs

    def resolve(name):
        seen = set()
        while name in aliases and name not in seen:
            seen.add(name)
            name = aliases[name]
        return name

    calls = []
    for line in text.splitlines():
        for match in re.finditer(r"\b([A-Za-z_]\w*)\.(fit|predict|predict_proba|predict_log_proba|fit_transform|train)\s*\(", line):
            kind = "fit" if match.group(2) in {"fit", "fit_transform", "train"} else "predict"
            calls.append({"kind": kind, "receiver": match.group(1), "object": resolve(match.group(1))})
    primary = resolve("primary_model") if ("primary_model" in aliases or "primary_model" in objects) else None
    return {"assignments": assignments, "objects": objects, "aliases": aliases, "resolve": resolve, "primary": primary, "calls": calls}


def r_strip_comments(code: str) -> str:
    pattern = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|#.*')

    def repl(match):
        token = match.group(0)
        return token if token.startswith(('"', "'")) else ""

    return pattern.sub(repl, code)


def r_tokens(code: str):
    stripped = r_strip_comments(code)
    token_re = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_.][\w.]*|\d+(?:\.\d+)?L?|<-|==|!=|<=|>=|&&|\|\||[^\s]')
    return token_re.findall(stripped)


def r_objects(code: str):
    text = r_strip_comments(code)
    assignments = {}
    for line in text.splitlines():
        match = re.match(r"^([A-Za-z_.][\w.]*)\s*<-\s*(.+)$", line.strip())
        if match:
            assignments[match.group(1)] = normalize(match.group(2))
    objects, aliases = {}, {}
    for name, rhs in assignments.items():
        ctor = re.match(r"^([A-Za-z_.][\w.]*)\((.*)\)$", rhs)
        if ctor:
            objects[name] = {"class": ctor.group(1), "ctor": rhs, "args": ctor.group(2)}
        elif re.fullmatch(r"[A-Za-z_.][\w.]*", rhs):
            aliases[name] = rhs

    def resolve(name):
        seen = set()
        while name in aliases and name not in seen:
            seen.add(name)
            name = aliases[name]
        return name

    calls = []
    for match in re.finditer(r"\bpredict\s*\(\s*([A-Za-z_.][\w.]*)", text):
        receiver = match.group(1)
        calls.append({"kind": "predict", "receiver": receiver, "object": resolve(receiver)})
    primary = resolve("primary_model") if ("primary_model" in aliases or "primary_model" in objects) else None
    return {"assignments": assignments, "objects": objects, "aliases": aliases, "resolve": resolve, "primary": primary, "calls": calls}


def split_args(args_text: str) -> list[str]:
    parts, current, depth, quote = [], [], 0, None
    for char in args_text:
        if quote:
            current.append(char)
            if char == quote:
                quote = None
            continue
        if char in {'"', "'"}:
            quote = char
            current.append(char)
        elif char in "([{":
            depth += 1
            current.append(char)
        elif char in ")]}":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if current or args_text.strip():
        parts.append("".join(current).strip())
    return [part for part in parts if part]


def ctor_arg_exprs(args_text: str) -> list[str]:
    exprs = []
    for part in split_args(args_text):
        if "=" in part:
            exprs.append(part.split("=", 1)[1].strip())
        else:
            exprs.append(part.strip())
    return exprs


def identifiers(expr: str) -> list[str]:
    cleaned = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', " ", expr)
    return re.findall(r"[A-Za-z_][\w.]*", cleaned)


def model_detected(old_code: str, new_code: str, language: str):
    """Return sorted list of detected model event tuples for one code file change."""
    old = py_objects(old_code) if language == "python" else r_objects(old_code)
    new = py_objects(new_code) if language == "python" else r_objects(new_code)
    detected = []
    old_primary, new_primary = old["primary"], new["primary"]
    replaced = False
    if old_primary is not None and new_primary is not None:
        old_obj = old["objects"].get(old_primary)
        new_obj = new["objects"].get(new_primary)
        if old_obj and new_obj:
            old_class, new_class = old_obj["class"], new_obj["class"]
            if old_class != new_class:
                replaced = True
                detected.append(("model_replaced", new_class))
            else:
                changed = old_obj["ctor"] != new_obj["ctor"]
                if not changed:
                    ids = set()
                    for expr in ctor_arg_exprs(old_obj["args"]) + ctor_arg_exprs(new_obj["args"]):
                        ids.update(identifiers(expr))
                    for ident in ids:
                        if old["assignments"].get(ident) != new["assignments"].get(ident):
                            changed = True
                            break
                if changed:
                    detected.append(("model_definition_changed", old_class))
    # calls
    kinds = sorted({c["kind"] for c in old["calls"]} | {c["kind"] for c in new["calls"]})
    for kind in kinds:
        old_map = {c["receiver"]: c for c in old["calls"] if c["kind"] == kind}
        new_map = {c["receiver"]: c for c in new["calls"] if c["kind"] == kind}
        for receiver in sorted(set(old_map) | set(new_map)):
            old_call, new_call = old_map.get(receiver), new_map.get(receiver)
            if old_call is None or new_call is None:
                continue
            old_cls = old["objects"].get(old_call["object"], {}).get("class")
            new_cls = new["objects"].get(new_call["object"], {}).get("class")
            if old_cls == new_cls:
                continue
            explained = (
                replaced
                and old_call["object"] == old_primary
                and new_call["object"] == new_primary
            )
            if not explained:
                detected.append(("model_call_changed", kind, new_cls))
    return sorted(detected)


def parse_config_params(path: str, text: str) -> dict:
    suffix = Path(path).suffix.lower()
    if suffix == ".json":
        doc = json.loads(text)
        check(isinstance(doc, dict), f"{path}: config JSON must be a flat object")
        return {str(k): str(v) for k, v in doc.items()}
    if suffix in {".yaml", ".yml"}:
        params = {}
        for raw in text.splitlines():
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            match = re.match(r"^([A-Za-z_][\w]*):\s*(.+?)\s*$", raw.strip())
            if match:
                params[match.group(1)] = match.group(2)
        return params
    if suffix == ".toml":
        params = {}
        for raw in text.splitlines():
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            match = re.match(r"^([A-Za-z_][\w]*)\s*=\s*(.+?)\s*$", raw.strip())
            if match:
                params[match.group(1)] = match.group(2)
        return params
    raise ValidationError(f"not a config file: {path}")


def parse_protocol_params(text: str) -> dict:
    params = {}
    for raw in text.splitlines():
        match = re.match(r"^-\s*`([A-Za-z_][\w]*)`:\s*(.+?)\s*$", raw.strip())
        if match:
            params[match.group(1)] = match.group(2)
    return params


def validate_method(path: str, field: str, old: str, new: str):
    if is_protocol(path):
        old_params, new_params = parse_protocol_params(old), parse_protocol_params(new)
        check(field in old_params and field in new_params, f"{path}: protocol field {field!r} missing")
        check(old_params[field] != new_params[field], f"{path}: protocol field {field!r} did not change")
        return
    if is_config(path):
        old_params, new_params = parse_config_params(path, old), parse_config_params(path, new)
        check(field in old_params and field in new_params, f"{path}: config field {field!r} missing")
        check(old_params[field] != new_params[field], f"{path}: config field {field!r} did not change")
        return
    check(is_code(path), f"method_changed target is not code/config/protocol: {path}")
    pattern = re.compile(rf"\b{re.escape(field)}\b")
    old_lines = [line.strip() for line in old.splitlines() if pattern.search(line)]
    new_lines = [line.strip() for line in new.splitlines() if pattern.search(line)]
    check(bool(old_lines) and bool(new_lines), f"{path}: method lever {field!r} not present in both versions")
    check(old_lines != new_lines, f"{path}: lines mentioning method lever {field!r} did not change")


# ---------------------------------------------------------------------------
# structural and semantic validation
# ---------------------------------------------------------------------------


def verify_hashes(root: Path):
    freeze_path = root / "corpus.sha256"
    check(freeze_path.exists(), "corpus.sha256 is missing")
    entries = {}
    for line in freeze_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+)", line)
        check(match is not None, f"bad corpus.sha256 line: {line!r}")
        entries[match.group(2).strip()] = match.group(1).lower()
    required = {"corpus/manifest.json", "expected/expected_events.json", "taxonomy.json"}
    check(set(entries) == required, f"corpus.sha256 must list exactly {sorted(required)}")
    for rel, digest in entries.items():
        target = root / rel
        check(target.exists(), f"frozen corpus file missing: {rel}")
        check(sha256_file(target) == digest, f"corpus.sha256 mismatch for {rel}")
    fingerprint = sha256_file(freeze_path)
    package_path = root / "package.sha256"
    check(package_path.exists(), "package.sha256 is missing")
    package_entries = {}
    for line in package_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+)", line)
        check(match is not None, f"bad package.sha256 line: {line!r}")
        package_entries[match.group(2).strip()] = match.group(1).lower()
    expected_package = {
        "README.md",
        "evaluate.py",
        "taxonomy.json",
        "corpus/manifest.json",
        "expected/expected_events.json",
        "corpus.sha256",
        "comparison_subset.json",
        "tools/build_corpus.py",
        "tools/validate_corpus.py",
    }
    check(set(package_entries) == expected_package, f"package.sha256 file set mismatch: {sorted(package_entries)}")
    for rel, digest in package_entries.items():
        target = root / rel
        check(target.exists(), f"package file missing: {rel}")
        check(sha256_file(target) == digest, f"package.sha256 mismatch for {rel}")
    check("package.sha256" not in package_entries, "package.sha256 must not list itself")
    return fingerprint, package_entries, package_path


def validate_expected_event(event: dict, taxonomy_formats: dict, context: str):
    event_type = event.get("type")
    check(event_type in EVENT_TYPES, f"{context}: unknown/non-event type {event_type!r}")
    target = event.get("target")
    check(isinstance(target, dict), f"{context}: target must be an object")
    check(set(target) == set(IDENTITY_KEYS[event_type]), f"{context}: target keys mismatch")
    check(list(target.keys()) == IDENTITY_KEYS[event_type], f"{context}: target key order mismatch")
    fmt, scope = event.get("format"), event.get("format_scope")
    check(isinstance(fmt, str) and fmt in taxonomy_formats, f"{context}: unknown format {fmt!r}")
    check(isinstance(scope, str) and scope in {"supported", "unfamiliar"}, f"{context}: bad format_scope {scope!r}")
    check(taxonomy_formats[fmt] == scope, f"{context}: format {fmt} scope mismatch")
    if event_type == "question_persistent":
        check(fmt == "questions_json", f"{context}: question format must be questions_json")
    elif event_type == "conclusion_changed":
        check(fmt == "claims_json", f"{context}: conclusion format must be claims_json")
    elif event_type == "cross_file_related":
        paths = target["paths"]
        check(isinstance(paths, list) and len(paths) >= 2 and paths == sorted(set(paths)), f"{context}: cross paths must be sorted unique >=2")
        check(fmt == cross_format(paths), f"{context}: composite format {fmt} does not match paths {paths}")
        check(fmt.startswith("cross_format_"), f"{context}: cross format must be composite")
    else:
        check(fmt not in {"claims_json", "questions_json"} and not fmt.startswith("cross_format_"), f"{context}: format {fmt} invalid for {event_type}")
        path = target.get("path")
        check(infer_format(path) == fmt, f"{context}: format {fmt} does not match path {path!r}")


def validate_structure(taxonomy: dict, manifest: dict, expected: dict, root: Path):
    check(taxonomy.get("corpus_version") == expected.get("corpus_version") == manifest.get("corpus_version"), "corpus_version mismatch across assets")
    check(taxonomy.get("corpus_version") == "heldout-v017-r1", "unexpected corpus_version")
    check(taxonomy.get("taxonomy_version") == expected.get("taxonomy_version") == "1.1", "taxonomy_version mismatch")
    check(manifest.get("schema_version") == "roundweft-heldout-corpus/1", "manifest schema_version mismatch")
    check(manifest.get("round_semantics") == "full_snapshot_after_round", "round semantics mismatch")
    types = taxonomy["types"]
    check(set(EVENT_TYPES) <= set(types), "taxonomy must include all 18 v0.0.16 event types")
    check(types.get("no_change", {}).get("counts_as") == "auxiliary", "no_change must be auxiliary")
    check(types.get("indeterminate", {}).get("counts_as") == "abstention", "indeterminate must be abstention")
    check(len(types) == 20, f"taxonomy must contain exactly 18 events + 2 auxiliary types, got {len(types)}")
    formats = {name: meta["scope"] for name, meta in taxonomy["formats"].items()}
    check(set(formats.values()) == {"supported", "unfamiliar"}, "formats must cover both scopes")
    check(taxonomy.get("control_kinds") == ["format_only", "docs_only", "no_change", "seed_or_rerun_only"], "control kinds mismatch")

    projects = manifest.get("projects", [])
    expected_projects = expected.get("projects", [])
    check(len(projects) == len(expected_projects), "manifest/expected project count mismatch")
    check(5 <= len(projects) <= 6, f"expected 5-6 projects, got {len(projects)}")
    project_ids = [p["project"] for p in projects]
    check(len(set(project_ids)) == len(project_ids), "duplicate project ids")
    check(project_ids == [p["project"] for p in expected_projects], "project order mismatch")
    check(len(project_ids) == 6, f"expected 6 projects, got {len(project_ids)}")

    all_events = []
    snapshots = {}
    rounds_total = 0
    control_kind_counts = {}
    project_tracks = {}
    for project, exp_project in zip(projects, expected_projects):
        pid = project["project"]
        check(project["domain"] == exp_project["domain"], f"{pid}: domain mismatch")
        check(project.get("format_track") == exp_project.get("format_track"), f"{pid}: format_track mismatch")
        check(project["format_track"] in {"supported", "unfamiliar"}, f"{pid}: bad format_track")
        project_tracks[pid] = project["format_track"]
        check(isinstance(project.get("title"), str) and project["title"].strip(), f"{pid}: missing title")
        check(isinstance(project.get("description"), str) and project["description"].strip(), f"{pid}: missing description")
        rounds = project.get("rounds", [])
        exp_rounds = exp_project.get("rounds", [])
        check(6 <= len(rounds) <= 8, f"{pid}: expected 6-8 rounds, got {len(rounds)}")
        check([r["round"] for r in rounds] == list(range(1, len(rounds) + 1)), f"{pid}: rounds must be consecutive from 1")
        check(len(rounds) == len(exp_rounds), f"{pid}: round count mismatch")
        rounds_total += len(rounds)
        project_snapshots = []
        for r_index, (round_entry, exp_round) in enumerate(zip(rounds, exp_rounds), start=1):
            files = round_entry.get("files")
            check(isinstance(files, dict) and files, f"{pid} r{r_index}: missing files")
            for rel_path, content in files.items():
                check(isinstance(rel_path, str) and rel_path and "\\" not in rel_path, f"{pid} r{r_index}: unsafe path {rel_path!r}")
                check(not rel_path.startswith("/") and ".." not in Path(rel_path).parts, f"{pid} r{r_index}: unsafe path {rel_path!r}")
                check(isinstance(content, str) and content.endswith("\n") and "\r" not in content, f"{pid} r{r_index}: {rel_path} must be LF text ending in newline")
            project_snapshots.append(dict(files))
            check(exp_round["round"] == r_index, f"{pid}: expected round order mismatch")
            role = exp_round.get("role")
            check(role in {"baseline", "control", "substantive"}, f"{pid} r{r_index}: bad role")
            if r_index == 1:
                check(role == "baseline", f"{pid} r1 must be baseline")
            else:
                check(role != "baseline", f"{pid} r{r_index} must not be baseline")
            control_kind = exp_round.get("control_kind")
            if role == "control":
                check(control_kind in taxonomy["control_kinds"], f"{pid} r{r_index}: bad control_kind {control_kind!r}")
                control_kind_counts[control_kind] = control_kind_counts.get(control_kind, 0) + 1
            else:
                check(control_kind is None, f"{pid} r{r_index}: control_kind on non-control round")
            events = exp_round.get("expected_events", [])
            check(isinstance(events, list), f"{pid} r{r_index}: expected_events must be a list")
            if role in {"baseline", "control"}:
                check(events == [], f"{pid} r{r_index}: baseline/control must have no expected events")
            for event in events:
                context = f"{pid} r{r_index} {event.get('event_id')}"
                validate_expected_event(event, formats, context)
                check(event["project"] == pid, f"{context}: project mismatch")
                check(event["round"] == r_index, f"{context}: round mismatch")
                check(str(event["format_scope"]) == project["format_track"], f"{context}: event scope does not match project track")
                check(isinstance(event.get("evidence"), str) and event["evidence"].strip(), f"{context}: missing evidence")
                check(isinstance(event.get("tags"), list) and all(isinstance(t, str) for t in event["tags"]), f"{context}: tags must be list[str]")
                all_events.append(event)
        snapshots[pid] = project_snapshots

    check(40 <= rounds_total <= 48, f"expected 40-48 rounds, got {rounds_total}")
    check(96 <= len(all_events) <= 115, f"expected about 100 events, got {len(all_events)}")
    check(len({e["event_id"] for e in all_events}) == len(all_events), "event_ids must be unique")
    type_counts = {}
    format_counts = {}
    scope_counts = {"supported": 0, "unfamiliar": 0}
    for event in all_events:
        type_counts[event["type"]] = type_counts.get(event["type"], 0) + 1
        format_counts[event["format"]] = format_counts.get(event["format"], 0) + 1
        scope_counts[event["format_scope"]] += 1
    check(set(type_counts) == set(EVENT_TYPES), f"all 18 event types must occur; missing {sorted(set(EVENT_TYPES) - set(type_counts))}")
    check(scope_counts["supported"] > 0 and scope_counts["unfamiliar"] > 0, "both format scopes must have expected events")
    check(sum(1 for t in project_tracks.values() if t == "unfamiliar") >= 2, "at least two unfamiliar-format projects required")
    check(scope_counts["unfamiliar"] >= 15, f"unfamiliar-format event support too small: {scope_counts['unfamiliar']}")
    check(control_kind_counts.keys() == {"format_only", "docs_only", "no_change", "seed_or_rerun_only"}, f"control kinds coverage incomplete: {control_kind_counts}")
    check(sum(1 for p in expected_projects for r in p["rounds"] if r["role"] == "control") >= 4, "at least four control rounds required")
    check(sum(1 for p in expected_projects for r in p["rounds"] if r["role"] == "substantive") >= 25, "expected at least 25 substantive rounds")
    # required format coverage
    for fmt in ["csv", "tsv", "json_nested", "claims_json", "questions_json", "protocol_md", "config_yaml", "config_toml", "config_json", "python",
                "r", "yaml_results", "xml_results", "cross_format_csv_json", "cross_format_json_markdown",
                "cross_format_json_markdown_tsv", "cross_format_latex_yaml", "cross_format_latex_xml"]:
        check(format_counts.get(fmt, 0) > 0, f"required format has no expected events: {fmt}")
    check(format_counts.get("markdown_table", 0) == 0 and format_counts.get("latex_table", 0) == 0,
          "narrative tables must participate only via composite cross-format labels")
    # cross projects
    cross_projects = {e["project"] for e in all_events if e["type"] == "cross_file_related"}
    check(len(cross_projects) >= 2, f"cross-format relations must occur in >=2 projects, got {len(cross_projects)}")
    multi_file_cross = [e for e in all_events if e["type"] == "cross_file_related" and len(e["target"]["paths"]) >= 3]
    check(bool(multi_file_cross), "a >=3-file duplicate-output cross relation is required")
    csv_swap_rounds = []
    for pid, project_exp in zip(project_ids, expected_projects):
        snaps = snapshots[pid]
        for r in range(2, len(snaps) + 1):
            prev, cur = snaps[r - 2], snaps[r - 1]
            for path in sorted(set(prev) & set(cur)):
                if is_result(path) and Path(path).suffix.lower() == ".csv":
                    _, old_header, _ = results_state(path, prev[path])
                    _, new_header, _ = results_state(path, cur[path])
                    if old_header and new_header and old_header[1:] != new_header[1:]:
                        loc_events = project_exp["rounds"][r - 1]["expected_events"]
                        has_numeric = any(e["type"] in NUMERIC_TYPES and e["target"].get("path") == path for e in loc_events)
                        has_cross = any(e["type"] == "cross_file_related" and path in e["target"]["paths"] for e in loc_events)
                        if has_numeric and has_cross:
                            csv_swap_rounds.append((pid, r, path))
    check(bool(csv_swap_rounds), "CSV column-order swap with numeric changes + cross-file relation not found")
    # nested JSON metric lifecycle coverage
    nested_types = set()
    for event in all_events:
        if event["type"] in NUMERIC_TYPES and event["format"] == "json_nested":
            field = event["target"]["field"]
            if field.startswith("metrics.") and field.count(".") >= 2:
                nested_types.add(event["type"])
    check(nested_types == NUMERIC_TYPES, f"nested JSON metrics must cover all numeric lifecycle types; got {sorted(nested_types)}")
    # tags describing indirect references / aliases
    indirect_tags = [e for e in all_events if "indirect_reference" in e.get("tags", [])]
    check(len(indirect_tags) >= 5, f"expected indirect_reference-tagged events, got {len(indirect_tags)}")
    check(any(e["type"] == "model_replaced" and "alias" in e.get("tags", []) for e in all_events), "model replacement through an alias must be tagged")
    # rollback/config restoration surface
    rollback_formats = {e["format"] for e in all_events if e["type"] == "rollback_candidate"}
    check({"config_toml", "config_yaml", "python", "r"} <= rollback_formats, f"rollback coverage incomplete: {rollback_formats}")
    check(any(e["type"] == "protocol_restored" for e in all_events), "protocol_restored missing")
    check(any(e["type"] == "result_superseded" for e in all_events), "result_superseded missing")
    # claims retraction and persistent question checkpoints
    check(any(e["type"] == "conclusion_changed" and "retraction" in e.get("tags", []) for e in all_events), "claim retraction missing")
    check(len([e for e in all_events if e["type"] == "conclusion_changed"]) >= 2, "at least two conclusion changes expected")
    check(len([e for e in all_events if e["type"] == "question_persistent"]) >= 3, "at least three persistent-question checkpoints expected")
    return {
        "manifest": manifest,
        "expected": expected,
        "snapshots": snapshots,
        "all_events": all_events,
        "type_counts": type_counts,
        "format_counts": format_counts,
        "scope_counts": scope_counts,
        "project_tracks": project_tracks,
        "control_kind_counts": control_kind_counts,
        "rounds_total": rounds_total,
        "formats": formats,
    }


def validate_controls(ctx):
    expected = ctx["expected"]
    snapshots = ctx["snapshots"]
    for project_exp in expected["projects"]:
        pid = project_exp["project"]
        snaps = snapshots[pid]
        for r_index, rr in enumerate(project_exp["rounds"], start=1):
            role = rr["role"]
            if role == "control":
                prev, cur = snaps[r_index - 2], snaps[r_index - 1]
                changed = {p for p in set(prev) | set(cur) if prev.get(p) != cur.get(p)}
                kind = rr["control_kind"]
                if kind == "no_change":
                    check(not changed, f"{pid} r{r_index} no_change: snapshot changed: {sorted(changed)}")
                elif kind == "docs_only":
                    check(bool(changed), f"{pid} r{r_index} docs_only: nothing changed")
                    for p in changed:
                        check(p == "README.md" or p.startswith("docs/"), f"{pid} r{r_index} docs_only: non-doc change {p}")
                elif kind == "seed_or_rerun_only":
                    check(bool(changed), f"{pid} r{r_index} seed_or_rerun_only: nothing changed")
                    for p in changed:
                        check(p.startswith("logs/"), f"{pid} r{r_index} seed_or_rerun_only: non-log change {p}")
                elif kind == "format_only":
                    check(bool(changed), f"{pid} r{r_index} format_only: nothing changed")
                    for p in changed:
                        check(p in prev and p in cur, f"{pid} r{r_index} format_only: file added/deleted {p}")
                        check(is_code(p), f"{pid} r{r_index} format_only: non-code change {p}")
                        if p.endswith(".py"):
                            try:
                                old_ast = ast.dump(ast.parse(prev[p]), include_attributes=False)
                                new_ast = ast.dump(ast.parse(cur[p]), include_attributes=False)
                            except SyntaxError as exc:
                                raise ValidationError(f"{pid} r{r_index} format_only: Python syntax error in {p}: {exc}")
                            check(old_ast == new_ast, f"{pid} r{r_index} format_only: Python AST changed in {p}")
                        else:
                            check(r_tokens(prev[p]) == r_tokens(cur[p]), f"{pid} r{r_index} format_only: R token stream changed in {p}")
                else:
                    raise ValidationError(f"{pid} r{r_index}: unsupported control kind {kind!r}")
            elif role == "baseline":
                check(r_index == 1, f"{pid}: baseline must be round 1")
                # no predecessor; expected events already checked empty
            else:
                # substantive rounds may legitimately change any research artifact
                pass


def validate_changes_and_declarations(ctx):
    expected = ctx["expected"]
    snapshots = ctx["snapshots"]
    formats = ctx["formats"]
    question_checkpoints = {}
    for project_exp in expected["projects"]:
        pid = project_exp["project"]
        snaps = snapshots[pid]
        for r_index, rr in enumerate(project_exp["rounds"], start=1):
            if r_index == 1:
                continue
            prev, cur = snaps[r_index - 2], snaps[r_index - 1]
            changed = {p for p in set(prev) | set(cur) if prev.get(p) != cur.get(p)}
            events = rr["expected_events"]
            role = rr["role"]
            if role == "control":
                check(not events, f"{pid} r{r_index}: control round has expected events")
                # control artifacts already validated; no declared method/model allowed
                check(not [e for e in events if e["type"] in DECLARED_TYPES], f"{pid} r{r_index}: declared event in control")
                continue
            # restoration-derived populations
            restorations = restoration_events(snaps, r_index)
            restored_paths = {t["path"] for _, t in restorations}
            declared_events = [e for e in events if e["type"] in DECLARED_TYPES]
            declared_by_path = {}
            for e in declared_events:
                declared_by_path.setdefault(e["target"]["path"], []).append(e)
            for path in restored_paths:
                check(not declared_by_path.get(path), f"{pid} r{r_index}: declared event on restored path {path}")
            # every declared target must be a changed file
            for path in declared_by_path:
                check(path in changed, f"{pid} r{r_index}: declared event on unchanged path {path}")
            # auto-derived comparison
            derived = derive_auto(snaps, r_index)
            derived_set = {(t, canonical(target)) for t, target in derived}
            expected_auto = {
                (e["type"], canonical(e["target"]))
                for e in events
                if e["type"] in AUTO_TYPES
            }
            check(
                derived_set == expected_auto,
                f"{pid} r{r_index}: auto-derived labels differ from expected.\n"
                f"  missing from expected: {sorted(derived_set - expected_auto)}\n"
                f"  unexpected in expected: {sorted(expected_auto - derived_set)}",
            )
            # auto events must carry the correct format/scope (already validated for expected; assert derived has label)
            # attribute changed files
            for path in sorted(changed):
                if path in restored_paths:
                    continue
                if path not in prev or path not in cur:
                    # added or deleted file: only file_deleted can be labeled, never method/model events
                    check(not declared_by_path.get(path), f"{pid} r{r_index}: declared event on added/deleted path {path}")
                    continue
                if is_code(path):
                    declared_here = declared_by_path.get(path, [])
                    check(bool(declared_here), f"{pid} r{r_index}: code file changed without declared method/model event: {path}")
                    model_declared = sorted(
                        (
                            (e["type"], e["target"]["model"])
                            if e["type"] in {"model_definition_changed", "model_replaced"}
                            else (e["type"], e["target"]["call"], e["target"]["model"])
                        )
                        for e in declared_here
                        if e["type"] != "method_changed"
                    )
                    method_declared = [e for e in declared_here if e["type"] == "method_changed"]
                    check(not (model_declared and method_declared), f"{pid} r{r_index}: {path} mixes method and model events")
                    if model_declared:
                        language = "python" if path.endswith(".py") else "r"
                        detected = model_detected(prev[path], cur[path], language)
                        check(
                            detected == model_declared,
                            f"{pid} r{r_index}: model-detection mismatch for {path}: detected={detected}, declared={model_declared}",
                        )
                    else:
                        check(not model_detected(prev[path], cur[path], "python" if path.endswith(".py") else "r"),
                              f"{pid} r{r_index}: undeclared model change in {path}")
                    for e in method_declared:
                        validate_method(path, e["target"]["field"], prev[path], cur[path])
                elif is_config(path) or is_protocol(path):
                    declared_here = declared_by_path.get(path, [])
                    methods = [e for e in declared_here if e["type"] == "method_changed"]
                    check(bool(methods), f"{pid} r{r_index}: config/protocol changed without method_changed: {path}")
                    check(all(e["type"] == "method_changed" for e in declared_here), f"{pid} r{r_index}: model event on config/protocol {path}")
                    for e in methods:
                        validate_method(path, e["target"]["field"], prev[path], cur[path])
                elif path == "report/claims.json":
                    declared_here = declared_by_path.get(path, [])
                    check(not declared_here, f"{pid} r{r_index}: declared method/model event on claims file")
                elif path == "notes/questions.json":
                    declared_here = declared_by_path.get(path, [])
                    check(not declared_here, f"{pid} r{r_index}: declared method/model event on questions file")
                elif is_result(path):
                    declared_here = declared_by_path.get(path, [])
                    check(not declared_here, f"{pid} r{r_index}: declared method/model event on results file {path}")
                    if path in prev and path in cur:
                        has_event = any(
                            e["type"] in NUMERIC_TYPES | {"result_superseded"}
                            and (e["target"].get("path") == path)
                            for e in events
                        )
                        check(has_event, f"{pid} r{r_index}: results file changed without numeric/supersession event: {path}")
                elif is_data(path):
                    declared_here = declared_by_path.get(path, [])
                    check(not declared_here, f"{pid} r{r_index}: declared method/model event on data file {path}")
                    has_event = any(e["type"] in {"row_deleted", "column_deleted"} and e["target"].get("path") == path for e in events)
                    check(has_event, f"{pid} r{r_index}: data table changed without deletion event: {path}")
                elif is_table(path):
                    declared_here = declared_by_path.get(path, [])
                    check(not declared_here, f"{pid} r{r_index}: declared method/model event on table {path}")
                    has_cross = any(
                        e["type"] == "cross_file_related" and path in e["target"]["paths"] for e in events
                    )
                    check(has_cross, f"{pid} r{r_index}: report table changed without cross-file event: {path}")
                elif path == "README.md" or path.startswith("docs/"):
                    raise ValidationError(f"{pid} r{r_index}: documentation changed in substantive round: {path}")
                elif path.startswith("logs/"):
                    raise ValidationError(f"{pid} r{r_index}: log changed in substantive round: {path}")
                else:
                    raise ValidationError(f"{pid} r{r_index}: unclassified changed file: {path}")
            # declared events must not point at paths outside changed set (checked) or at auto-only file kinds
            for e in declared_events:
                check(not (e["type"] == "model_call_changed" and e["target"]["call"] not in {"fit", "predict"}),
                      f"{pid} r{r_index}: bad model call facet")
            # question persistence checkpoints: at most one per question; open->open with new note
            for e in events:
                if e["type"] == "question_persistent":
                    qid = e["target"]["question"]
                    question_checkpoints.setdefault((pid, qid), []).append(r_index)
    for (pid, qid), rounds in question_checkpoints.items():
        check(len(rounds) == 1, f"{pid} question {qid}: more than one persistence checkpoint: {rounds}")
    # count question persistence vs open-question snapshots
    for project_exp in expected["projects"]:
        pid = project_exp["project"]
        snaps = snapshots[pid]
        open_prev = set()
        for r_index, rr in enumerate(project_exp["rounds"], start=1):
            if r_index == 1:
                open_prev = set()
                continue
            prev_doc = json.loads(snaps[r_index - 2].get("notes/questions.json", '{"questions": []}'))
            cur_doc = json.loads(snaps[r_index - 1].get("notes/questions.json", '{"questions": []}'))
            old_map = {q["question_id"]: q for q in prev_doc.get("questions", [])}
            new_map = {q["question_id"]: q for q in cur_doc.get("questions", [])}
            expected_q = {
                e["target"]["question"]
                for e in rr["expected_events"]
                if e["type"] == "question_persistent"
            }
            derived_q = set()
            for qid in set(old_map) & set(new_map):
                if old_map[qid].get("status") == "open" and new_map[qid].get("status") == "open" and len(new_map[qid].get("notes", [])) > len(old_map[qid].get("notes", [])):
                    derived_q.add(qid)
            check(expected_q == derived_q, f"{pid} r{r_index}: question persistence mismatch")
    # claims coverage: retraction + status transitions verified by auto derivation; also require a statement-only change
    statement_only = False
    retraction_happened = False
    for project_exp in expected["projects"]:
        pid = project_exp["project"]
        snaps = snapshots[pid]
        for r_index in range(2, len(snaps) + 1):
            prev_path, cur_path = snaps[r_index - 2].get("report/claims.json"), snaps[r_index - 1].get("report/claims.json")
            if not prev_path or not cur_path or prev_path == cur_path:
                continue
            old_map = {c["claim_id"]: c for c in json.loads(prev_path)["claims"]}
            new_map = {c["claim_id"]: c for c in json.loads(cur_path)["claims"]}
            for cid in old_map:
                if old_map[cid]["status"] == new_map[cid]["status"] and old_map[cid]["statement"] != new_map[cid]["statement"]:
                    statement_only = True
                if new_map[cid]["status"] == "retracted" and old_map[cid]["status"] != "retracted":
                    retraction_happened = True
    check(statement_only, "a statement-only claim change is required")
    check(retraction_happened, "a claim retraction transition is required")


def validate_comparison_subset(root: Path, ctx, package_entries: dict, fingerprint: str):
    path = root / "comparison_subset.json"
    check(path.exists(), "comparison_subset.json is missing")
    subset = read_json(path)
    check(subset.get("schema_version") == "roundweft-heldout-comparison-subset/1", "comparison subset schema mismatch")
    check(subset.get("corpus_version") == ctx["expected"]["corpus_version"], "comparison subset corpus version mismatch")
    check(subset.get("blind") is True, "comparison subset must be marked blind")
    check(subset.get("corpus_freeze_sha256") == fingerprint, "comparison subset freeze fingerprint mismatch")
    check(subset.get("expected_sha256") == package_entries["expected/expected_events.json"], "comparison subset expected hash mismatch")
    check(subset.get("counts", {}).get("projects") == 2, "comparison subset must contain 2 projects")
    check(len(subset.get("projects", [])) == 2, "comparison subset project list mismatch")
    facts = subset.get("facts", [])
    check(len(facts) == subset["counts"]["events"], "comparison subset fact count mismatch")
    check(len(facts) == 41, f"expected 41 comparison facts, got {len(facts)}")
    expected_by_id = {e["event_id"]: e for e in ctx["all_events"]}
    subset_ids = [f["event_id"] for f in facts]
    check(len(set(subset_ids)) == len(subset_ids), "duplicate fact ids in comparison subset")
    wanted_projects = {p["project"] for p in subset["projects"]}
    for fact in facts:
        ev = expected_by_id.get(fact["event_id"])
        check(ev is not None, f"comparison fact references unknown event {fact['event_id']!r}")
        check(fact["project"] == ev["project"] and fact["project"] in wanted_projects, "comparison fact project mismatch")
        check(fact["round"] == ev["round"] and fact["type"] == ev["type"], "comparison fact round/type mismatch")
        check(fact["target"] == ev["target"], "comparison fact target mismatch")
        check(fact["format"] == ev["format"] and fact["format_scope"] == ev["format_scope"], "comparison fact format mismatch")
    for pid in wanted_projects:
        ids_for_project = {e["event_id"] for e in ctx["all_events"] if e["project"] == pid}
        check(ids_for_project <= set(subset_ids), f"comparison subset misses events for {pid}")
        check({f["event_id"] for f in facts if f["project"] == pid} == ids_for_project, f"comparison subset has extra facts for {pid}")
    # link in package hash already verified by verify_hashes
    check("comparison_subset.json" in package_entries, "comparison_subset.json must be in package.sha256")


def main() -> int:
    try:
        root = ROOT
        taxonomy = read_json(root / "taxonomy.json")
        manifest = read_json(root / "corpus" / "manifest.json")
        expected = read_json(root / "expected" / "expected_events.json")
        fingerprint, package_entries, package_path = verify_hashes(root)
        ctx = validate_structure(taxonomy, manifest, expected, root)
        validate_controls(ctx)
        validate_changes_and_declarations(ctx)
        validate_comparison_subset(root, ctx, package_entries, fingerprint)
        print(f"Projects: {len(ctx['expected']['projects'])}; rounds: {ctx['rounds_total']}; events: {len(ctx['all_events'])}")
        print(f"Format scopes: supported={ctx['scope_counts']['supported']} unfamiliar={ctx['scope_counts']['unfamiliar']}")
        print("Type counts: " + ", ".join(f"{k}={ctx['type_counts'][k]}" for k in EVENT_TYPES))
        print("Format counts: " + ", ".join(f"{k}={v}" for k, v in ctx["format_counts"].items()))
        print("Controls: " + json.dumps(ctx["control_kind_counts"], sort_keys=True))
        print(f"corpus.sha256 fingerprint: {fingerprint}")
        print(f"package.sha256: {sha256_file(package_path)}")
        print(f"VALIDATION OK ({CHECKS} checks)")
        return 0
    except ValidationError as exc:
        print(f"VALIDATION FAILED: {exc}", file=sys.stderr)
        return 1
    except (KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"VALIDATION FAILED (unexpected {type(exc).__name__}): {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
