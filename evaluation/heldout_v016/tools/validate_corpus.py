#!/usr/bin/env python3
"""Independent consistency checks for the frozen held-out v0.0.16 corpus.

This validator is an audit aid for the corpus author. It mechanically re-derives
all event families that can be derived from snapshot diffs (numeric lifecycle,
row/column/file deletion, full-file restorations, claims, persistent questions,
superseded results and cross-file numeric associations), and checks those
derived events against expected/expected_events.json. It also checks control
round semantics, target anchors, type/tag/control coverage and freeze hashes.

It does not score predictions and it does not contain any prediction oracle.

Usage:
    python evaluation/heldout_v016/tools/validate_corpus.py
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EVENT_TYPES = [
    "numeric_added",
    "numeric_modified",
    "numeric_became_empty",
    "numeric_from_empty",
    "row_deleted",
    "column_deleted",
    "file_deleted",
    "historical_result_restored",
    "method_changed",
    "model_definition_changed",
    "model_call_changed",
    "model_replaced",
    "cross_file_related",
    "result_superseded",
    "rollback_candidate",
    "protocol_restored",
    "conclusion_changed",
    "question_persistent",
]
NUMERIC_TYPES = {
    "numeric_added",
    "numeric_modified",
    "numeric_became_empty",
    "numeric_from_empty",
    "historical_result_restored",
}
CODE_DIRS = ("src/", "analysis/", "scripts/")
PROTOCOL_DIR = "protocol/"
DERIVED_TYPES = {
    "numeric_added",
    "numeric_modified",
    "numeric_became_empty",
    "numeric_from_empty",
    "historical_result_restored",
    "row_deleted",
    "column_deleted",
    "file_deleted",
    "protocol_restored",
    "rollback_candidate",
    "result_superseded",
    "conclusion_changed",
    "question_persistent",
    "cross_file_related",
}

errors: list[str] = []
checks = 0


def check(condition: bool, message: str) -> None:
    global checks
    checks += 1
    if not condition:
        errors.append(message)


def fail(message: str) -> None:
    errors.append(message)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


# ---------------------------------------------------------------------------
# diffs and derived events
# ---------------------------------------------------------------------------


def leaf_map(obj, prefix: str = "") -> dict[str, tuple[str, object]]:
    """Flatten nested dicts into dotted field paths with value kinds."""
    out: dict[str, tuple[str, object]] = {}
    if isinstance(obj, dict):
        for key, value in obj.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            out.update(leaf_map(value, name))
        return out
    if isinstance(obj, list):
        out[prefix] = ("other", obj)
        return out
    if obj is None or obj == "":
        out[prefix] = ("empty", obj)
    elif isinstance(obj, bool):
        out[prefix] = ("other", obj)
    elif isinstance(obj, (int, float)):
        out[prefix] = ("num", obj)
    else:
        out[prefix] = ("other", obj)
    return out


def parse_csv(text: str):
    lines = text.splitlines()
    rows = [line.split(",") for line in lines]
    return rows[0], rows[1:]


def parse_md_numeric_tables(text: str) -> dict[str, set[float]]:
    """Extract numeric values from markdown tables that have a header row."""
    values: dict[str, set[float]] = {}
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        if not lines[index].strip().startswith("|"):
            index += 1
            continue
        block = []
        while index < len(lines) and lines[index].strip().startswith("|"):
            block.append(lines[index].strip())
            index += 1
        if len(block) < 2:
            continue
        header = [cell.strip() for cell in block[0].strip("|").split("|")]
        for row in block[2:]:
            cells = [cell.strip() for cell in row.strip("|").split("|")]
            if len(cells) != len(header):
                continue
            for column, cell in zip(header, cells):
                try:
                    number = float(cell)
                except ValueError:
                    continue
                values.setdefault(column, set()).add(number)
    return values


def derive_round(
    project: str,
    round_number: int,
    prev: dict[str, str],
    curr: dict[str, str],
    snapshots: list[dict[str, str]],
) -> list[tuple[str, dict]]:
    """Derive all mechanically derivable expected events for round_number."""
    derived: list[tuple[str, dict]] = []
    prev_paths = set(prev)
    curr_paths = set(curr)

    # file deletions
    for path in sorted(prev_paths - curr_paths):
        derived.append(("file_deleted", {"path": path}))

    # numeric lifecycle and superseded results
    prev_numeric_maps: dict[str, dict[str, tuple[str, object]]] = {}
    curr_numeric_maps: dict[str, dict[str, tuple[str, object]]] = {}
    history_maps: list[dict[str, dict[str, tuple[str, object]]]] = []
    for snapshot in snapshots:
        maps = {}
        for path, text in snapshot.items():
            if path.startswith("results/") and path.endswith(".json"):
                try:
                    maps[path] = leaf_map(json.loads(text))
                except json.JSONDecodeError:
                    fail(f"{project}: results JSON {path} is not valid JSON")
                    maps[path] = {}
        history_maps.append(maps)
    for path in sorted(prev_paths & curr_paths):
        if path.startswith("results/") and path.endswith(".json"):
            try:
                prev_numeric_maps[path] = leaf_map(json.loads(prev[path]))
                curr_numeric_maps[path] = leaf_map(json.loads(curr[path]))
            except json.JSONDecodeError:
                fail(f"{project} round {round_number}: results JSON {path} is not valid JSON")
    for path in sorted(set(prev_numeric_maps) & set(curr_numeric_maps)):
        before = prev_numeric_maps[path]
        after = curr_numeric_maps[path]
        for field in sorted(set(before) | set(after)):
            prev_kind, prev_value = before.get(field, ("absent", None))
            curr_kind, curr_value = after.get(field, ("absent", None))
            # field-removal transitions are not used by this corpus
            if prev_kind in {"num", "empty"} and curr_kind == "absent":
                fail(
                    f"{project} round {round_number}: numeric/empty field {path}:{field} disappeared without empty marker"
                )
                continue
            if prev_kind == "num" and curr_kind == "other":
                fail(
                    f"{project} round {round_number}: numeric field {path}:{field} became non-numeric"
                )
                continue
            if prev_kind == "other" and curr_kind in {"num", "empty"}:
                fail(
                    f"{project} round {round_number}: non-numeric field {path}:{field} became numeric/empty"
                )
                continue
            if prev_kind == "num" and curr_kind == "num" and prev_value != curr_value:
                earlier_numeric = []
                for earlier_round, maps in enumerate(history_maps[: round_number - 2], start=1):
                    candidate = maps.get(path, {}).get(field)
                    if candidate and candidate[0] == "num":
                        earlier_numeric.append(candidate[1])
                if curr_value in earlier_numeric:
                    derived.append(
                        ("historical_result_restored", {"path": path, "field": field})
                    )
                else:
                    derived.append(("numeric_modified", {"path": path, "field": field}))
            elif prev_kind == "num" and curr_kind == "empty":
                derived.append(("numeric_became_empty", {"path": path, "field": field}))
            elif prev_kind == "empty" and curr_kind == "num":
                derived.append(("numeric_from_empty", {"path": path, "field": field}))
            elif prev_kind == "absent" and curr_kind == "num":
                derived.append(("numeric_added", {"path": path, "field": field}))
        # generic superseded map: inspect direct top-level nested dicts
        try:
            before_obj = json.loads(prev[path])
            after_obj = json.loads(curr[path])
        except (KeyError, json.JSONDecodeError):
            before_obj = after_obj = {}
        if isinstance(before_obj, dict) and isinstance(after_obj, dict):
            before_sup = before_obj.get("superseded")
            after_sup = after_obj.get("superseded")
            if isinstance(after_sup, dict):
                before_sup = before_sup if isinstance(before_sup, dict) else {}
                for result_field, marker in after_sup.items():
                    if marker is True and before_sup.get(result_field) is not True:
                        derived.append(
                            ("result_superseded", {"path": path, "field": result_field})
                        )

    # row / column deletions in data CSVs
    for path in sorted(prev_paths & curr_paths):
        if not (path.startswith("data/") and path.endswith(".csv")):
            continue
        prev_header, prev_rows = parse_csv(prev[path])
        curr_header, curr_rows = parse_csv(curr[path])
        check(len(prev_header) == len(set(prev_header)), f"{project}: duplicate columns in {path}")
        check(len(curr_header) == len(set(curr_header)), f"{project}: duplicate columns in {path}")
        removed_columns = [name for name in prev_header if name not in curr_header]
        added_columns = [name for name in curr_header if name not in prev_header]
        if added_columns:
            fail(f"{project} round {round_number}: unlabeled added columns {added_columns} in {path}")
        for column in removed_columns:
            derived.append(("column_deleted", {"path": path, "column": column}))
        prev_keys = [row[0] for row in prev_rows]
        curr_keys = [row[0] for row in curr_rows]
        check(len(prev_keys) == len(set(prev_keys)), f"{project}: duplicate row keys in {path}")
        check(len(curr_keys) == len(set(curr_keys)), f"{project}: duplicate row keys in {path}")
        removed_rows = [key for key in prev_keys if key not in set(curr_keys)]
        added_rows = [key for key in curr_keys if key not in set(prev_keys)]
        if added_rows:
            fail(f"{project} round {round_number}: unlabeled added rows {added_rows} in {path}")
        for key in removed_rows:
            derived.append(("row_deleted", {"path": path, "row_key": key}))

    # byte-identical full-file restorations: protocol docs and analysis code
    for path in sorted(prev_paths & curr_paths):
        if prev[path] == curr[path]:
            continue
        earlier_versions = []
        for earlier_round, snapshot in enumerate(snapshots[: round_number - 2], start=1):
            if path in snapshot:
                earlier_versions.append((earlier_round, snapshot[path]))
        matches = [r for r, content in earlier_versions if content == curr[path]]
        if not matches:
            continue
        if path.startswith(PROTOCOL_DIR):
            derived.append(("protocol_restored", {"path": path}))
        elif path.startswith(CODE_DIRS):
            derived.append(("rollback_candidate", {"path": path}))

    # claims
    for path in sorted(prev_paths & curr_paths):
        if path == "report/claims.json":
            before_claims = {
                item["claim_id"]: item
                for item in json.loads(prev[path]).get("claims", [])
            }
            after_claims = {
                item["claim_id"]: item
                for item in json.loads(curr[path]).get("claims", [])
            }
            for claim_id in sorted(set(before_claims) | set(after_claims)):
                before_claim = before_claims.get(claim_id)
                after_claim = after_claims.get(claim_id)
                if before_claim is None or after_claim is None:
                    fail(
                        f"{project} round {round_number}: claim {claim_id} added/removed in {path}; unsupported"
                    )
                    continue
                if (
                    before_claim.get("status") != after_claim.get("status")
                    or before_claim.get("statement") != after_claim.get("statement")
                ):
                    derived.append(
                        ("conclusion_changed", {"path": path, "claim": claim_id})
                    )

    # persistent questions
    for path in sorted(prev_paths & curr_paths):
        if path == "notes/questions.json":
            before_questions = {
                item["question_id"]: item
                for item in json.loads(prev[path]).get("questions", [])
            }
            after_questions = {
                item["question_id"]: item
                for item in json.loads(curr[path]).get("questions", [])
            }
            for question_id in sorted(set(before_questions) & set(after_questions)):
                before_question = before_questions[question_id]
                after_question = after_questions[question_id]
                before_notes = before_question.get("notes", [])
                after_notes = after_question.get("notes", [])
                new_note = any(note not in before_notes for note in after_notes)
                if (
                    before_question.get("status") == "open"
                    and after_question.get("status") == "open"
                    and new_note
                ):
                    derived.append(
                        ("question_persistent", {"question": question_id})
                    )

    # cross-file numeric associations: same metric and same before/after in >=2 files
    structured_occurrences: dict[str, dict[str, tuple[float, float]]] = {}
    for path in sorted(prev_paths & curr_paths):
        if not (path.startswith("results/") and path.endswith(".json")):
            continue
        before = prev_numeric_maps.get(path, {})
        after = curr_numeric_maps.get(path, {})
        for field in sorted(set(before) & set(after)):
            b_kind, b_value = before[field]
            a_kind, a_value = after[field]
            if b_kind == "num" and a_kind == "num" and b_value != a_value:
                structured_occurrences.setdefault(field, {})[path] = (
                    float(b_value),
                    float(a_value),
                )
    markdown_occurrences: dict[str, dict[str, tuple[float, float]]] = {}
    for path in sorted(prev_paths & curr_paths):
        if not (path.startswith("report/") and path.endswith(".md")):
            continue
        before_table = parse_md_numeric_tables(prev[path])
        after_table = parse_md_numeric_tables(curr[path])
        for metric in set(before_table) & set(after_table):
            if len(before_table[metric]) != 1 or len(after_table[metric]) != 1:
                fail(
                    f"{project} round {round_number}: markdown metric {metric} in {path} has multiple numeric cells"
                )
                continue
            b_value = next(iter(before_table[metric]))
            a_value = next(iter(after_table[metric]))
            if b_value != a_value:
                markdown_occurrences.setdefault(metric, {})[path] = (b_value, a_value)
    for metric in sorted(set(structured_occurrences) | set(markdown_occurrences)):
        occurrences: dict[str, tuple[float, float]] = {}
        occurrences.update(structured_occurrences.get(metric, {}))
        occurrences.update(markdown_occurrences.get(metric, {}))
        if len(occurrences) < 2:
            continue
        before_values = {value[0] for value in occurrences.values()}
        after_values = {value[1] for value in occurrences.values()}
        if len(before_values) == 1 and len(after_values) == 1:
            derived.append(
                (
                    "cross_file_related",
                    {"metric": metric, "paths": sorted(occurrences)},
                )
            )

    return derived


# ---------------------------------------------------------------------------
# main audit
# ---------------------------------------------------------------------------


def main() -> int:
    manifest_path = ROOT / "corpus" / "manifest.json"
    expected_path = ROOT / "expected" / "expected_events.json"
    taxonomy_path = ROOT / "taxonomy.json"
    for path in (manifest_path, expected_path, taxonomy_path):
        if not path.exists():
            print(f"error: missing {path}", file=sys.stderr)
            return 1

    manifest = load_json(manifest_path)
    expected = load_json(expected_path)
    taxonomy = load_json(taxonomy_path)

    # ---- structural checks ------------------------------------------------
    check(manifest.get("corpus_version") == expected.get("corpus_version"), "corpus_version mismatch")
    check(manifest.get("corpus_version") == "heldout-v016-r1", "unexpected corpus_version")
    check(4 <= len(manifest["projects"]) <= 6, "project count outside 4..6")
    check(5 <= len(expected["projects"]) <= 6, "expected project count outside 4..6")
    check(
        [p["project"] for p in manifest["projects"]]
        == [p["project"] for p in expected["projects"]],
        "manifest/expected project order differs",
    )
    domains = [p["domain"] for p in expected["projects"]]
    check(len(set(domains)) == len(domains), "project domains are not distinct")
    check(len(domains) >= 4, "fewer than four distinct domains")

    type_event_counts = {name: 0 for name in EVENT_TYPES}
    all_event_ids: set[str] = set()
    all_tags: dict[str, int] = {}
    control_kind_counts: dict[str, int] = {}
    total_events = 0
    total_rounds = 0
    expected_by_project: dict[str, dict] = {}

    for project in expected["projects"]:
        pid = project["project"]
        rounds = project["rounds"]
        check(5 <= len(rounds) <= 8, f"{pid}: round count outside 5..8")
        check(rounds[0]["role"] == "baseline", f"{pid}: round 1 is not baseline")
        check(rounds[0]["expected_events"] == [], f"{pid}: baseline has expected events")
        expected_by_project[pid] = project
        total_rounds += len(rounds)
        for index, rr in enumerate(rounds, start=1):
            check(rr["round"] == index, f"{pid}: rounds are not numbered consecutively from 1")
            role = rr["role"]
            events = rr["expected_events"]
            if role in {"baseline", "control"}:
                check(events == [], f"{pid} r{index}: {role} round has expected events")
                check(
                    (rr.get("control_kind") is None) if role == "baseline" else (rr.get("control_kind") in taxonomy["control_kinds"]),
                    f"{pid} r{index}: bad control_kind",
                )
                if role == "control":
                    control_kind_counts[rr["control_kind"]] = (
                        control_kind_counts.get(rr["control_kind"], 0) + 1
                    )
            else:
                check(role == "substantive", f"{pid} r{index}: bad role {role!r}")
                check(events != [], f"{pid} r{index}: substantive round has no expected events")
                check(rr.get("control_kind") is None, f"{pid} r{index}: control_kind on substantive round")
            for event in events:
                total_events += 1
                event_type = event["type"]
                check(event_type in type_event_counts, f"{pid} r{index}: unknown event type {event_type}")
                if event_type in type_event_counts:
                    type_event_counts[event_type] += 1
                check(event["event_id"] not in all_event_ids, f"duplicate event_id {event['event_id']}")
                all_event_ids.add(event["event_id"])
                check(event["project"] == pid, f"{event['event_id']}: project mismatch")
                check(event["round"] == index, f"{event['event_id']}: round mismatch")
                check(bool(event.get("evidence")), f"{event['event_id']}: missing evidence")
                check(isinstance(event.get("tags"), list) and event["tags"], f"{event['event_id']}: missing tags")
                for tag in event.get("tags", []):
                    all_tags[tag] = all_tags.get(tag, 0) + 1
                identity = taxonomy["types"][event_type]["target"]
                check(
                    set(event["target"]) == set(identity),
                    f"{event['event_id']}: target keys {sorted(event['target'])} != {sorted(identity)}",
                )
                check(
                    taxonomy["types"][event_type]["counts_as"] == "event",
                    f"{event['event_id']}: expected uses non-event type",
                )

    check(
        sorted(type_event_counts)
        == sorted(name for name, meta in taxonomy["types"].items() if meta["counts_as"] == "event"),
        "taxonomy event types and expected coverage differ",
    )
    for name, count in type_event_counts.items():
        check(count > 0, f"event type {name} has no expected occurrence")
    for kind in taxonomy["control_kinds"]:
        check(control_kind_counts.get(kind, 0) > 0, f"control kind {kind} not covered")
    required_tags = {
        "indirect_reference",
        "alias",
        "reassignment",
        "train_predict_relation",
        "rollback",
        "historical_restore",
        "protocol_restore",
        "result_invalidation",
        "result_restore",
        "data_deletion",
        "file_deletion",
        "cross_file_association",
        "superseded",
        "result_added",
        "conclusion_retraction",
        "question_persistence",
    }
    for tag in sorted(required_tags):
        check(all_tags.get(tag, 0) > 0, f"required mechanism tag {tag} not covered")

    # ---- manifest indexing -------------------------------------------------
    manifest_projects = {p["project"]: p for p in manifest["projects"]}
    check(set(manifest_projects) == set(expected_by_project), "manifest/expected project sets differ")
    for pid, project in expected_by_project.items():
        m_project = manifest_projects.get(pid)
        if m_project is None:
            continue
        check(len(m_project["rounds"]) == len(project["rounds"]), f"{pid}: round count mismatch")
        for m_round, e_round in zip(m_project["rounds"], project["rounds"]):
            check(m_round["round"] == e_round["round"], f"{pid}: round number mismatch")
            for path, content in m_round["files"].items():
                check(isinstance(content, str), f"{pid} r{m_round['round']}: non-text file {path}")
                check(content.endswith("\n"), f"{pid} r{m_round['round']}: file {path} lacks trailing newline")
                check(
                    path == path.replace("\\", "/") and not path.startswith("/") and ".." not in path.split("/"),
                    f"{pid} r{m_round['round']}: unsafe path {path!r}",
                )

    # ---- per-project round diffs and derived-event comparisons -------------
    derived_types = DERIVED_TYPES
    for pid, project in expected_by_project.items():
        m_rounds = manifest_projects[pid]["rounds"]
        snapshots = [r["files"] for r in m_rounds]
        for round_number in range(2, len(snapshots) + 1):
            prev = snapshots[round_number - 2]
            curr = snapshots[round_number - 1]
            e_round = project["rounds"][round_number - 1]
            role = e_round["role"]
            control_kind = e_round.get("control_kind")
            changed = {path for path in set(prev) | set(curr) if prev.get(path) != curr.get(path)}
            declared = e_round["expected_events"]

            # control-round semantics
            if role == "control":
                if control_kind == "no_change":
                    check(not changed, f"{pid} r{round_number}: no_change control changed {sorted(changed)}")
                elif control_kind == "format_only":
                    check(bool(changed), f"{pid} r{round_number}: format_only control changed nothing")
                    check(
                        all(path.endswith(".py") for path in changed),
                        f"{pid} r{round_number}: format_only touched non-python files {sorted(p for p in changed if not p.endswith('.py'))}",
                    )
                    for path in sorted(changed):
                        if path.endswith(".py") and path in prev and path in curr:
                            try:
                                before_ast = ast.dump(ast.parse(prev[path]), include_attributes=False)
                                after_ast = ast.dump(ast.parse(curr[path]), include_attributes=False)
                            except SyntaxError as exc:
                                fail(f"{pid} r{round_number}: cannot parse {path}: {exc}")
                                continue
                            check(before_ast == after_ast, f"{pid} r{round_number}: format_only changed AST of {path}")
                elif control_kind == "docs_only":
                    check(bool(changed), f"{pid} r{round_number}: docs_only control changed nothing")
                    allowed = [p for p in changed if p == "README.md" or p.startswith("docs/")]
                    check(len(allowed) == len(changed), f"{pid} r{round_number}: docs_only changed non-doc files {sorted(set(changed) - set(allowed))}")
                elif control_kind == "seed_or_rerun_only":
                    check(bool(changed), f"{pid} r{round_number}: rerun control changed nothing")
                    allowed = [p for p in changed if p.startswith("logs/")]
                    check(len(allowed) == len(changed), f"{pid} r{round_number}: rerun control changed non-log files {sorted(set(changed) - set(allowed))}")
                else:
                    fail(f"{pid} r{round_number}: unsupported control kind {control_kind}")

            # derive and compare mechanically derivable events
            derived = derive_round(pid, round_number, prev, curr, snapshots)
            derived_set = {(event_type, canonical(target)) for event_type, target in derived}
            declared_set = {
                (event["type"], canonical(event["target"]))
                for event in declared
                if event["type"] in derived_types
            }
            missing = derived_set - declared_set
            extra = declared_set - derived_set
            check(
                not missing,
                f"{pid} r{round_number}: derived events missing from expected: {sorted(missing)}",
            )
            check(
                not extra,
                f"{pid} r{round_number}: declared events not supported by derivation: {sorted(extra)}",
            )

            # events must target changed paths (file deletion is the only exception)
            for event in declared:
                event_type = event["type"]
                target = event["target"]
                event_paths = []
                if "path" in target:
                    event_paths.append(target["path"])
                event_paths.extend(target.get("paths", []))
                for event_path in event_paths:
                    if event_path not in prev and event_path not in curr:
                        fail(f"{event['event_id']}: target path {event_path} missing from both snapshots")
                    elif event_path not in curr:
                        check(
                            event_type == "file_deleted",
                            f"{event['event_id']}: target path {event_path} absent after round but type is {event_type}",
                        )
                    elif event_path not in prev:
                        fail(f"{event['event_id']}: event targets a newly created file {event_path}")
                    else:
                        check(
                            prev[event_path] != curr[event_path],
                            f"{event['event_id']}: target path {event_path} is unchanged in round {round_number}",
                        )

            # anchors for code / model / protocol method events
            for event in declared:
                event_type = event["type"]
                target = event["target"]
                if event_type in {
                    "method_changed",
                    "model_definition_changed",
                    "model_replaced",
                    "model_call_changed",
                }:
                    path = target["path"]
                    if event_type == "method_changed" and path.startswith(PROTOCOL_DIR):
                        pass
                    else:
                        check(
                            path.startswith(CODE_DIRS),
                            f"{event['event_id']}: {event_type} target path {path} is not analysis code",
                        )
                    text = prev.get(path, "") + "\n" + curr.get(path, "")
                    for key in ("field", "model"):
                        if key in target:
                            check(
                                target[key] in text,
                                f"{event['event_id']}: target {key}={target[key]!r} not found in {path}",
                            )
                    if event_type == "model_call_changed":
                        call = target["call"]
                        expected_token = "predict" if call == "predict" else call
                        check(
                            expected_token in text,
                            f"{event['event_id']}: call token {expected_token!r} not found in {path}",
                        )
                    if event_type == "method_changed":
                        check(
                            path in changed,
                            f"{event['event_id']}: method_changed target {path} was not edited in this round",
                        )
                    if event_type in {"model_definition_changed", "model_replaced", "model_call_changed"}:
                        check(
                            path in changed,
                            f"{event['event_id']}: {event_type} target {path} was not edited in this round",
                        )
                    if event_type == "model_replaced":
                        check(
                            target["model"] in curr.get(path, ""),
                            f"{event['event_id']}: replacement model {target['model']} not in current code",
                        )

            # suppression: protocol restoration must not also be labeled method_changed
            # for that protocol path; rollback must not also carry method/model events
            # for the restored code path.
            for event in declared:
                if event["type"] == "protocol_restored":
                    path = event["target"]["path"]
                    check(
                        not any(
                            other["type"] == "method_changed"
                            and other["target"].get("path") == path
                            for other in declared
                        ),
                        f"{event['event_id']}: protocol_restored co-labeled with method_changed for {path}",
                    )
                if event["type"] == "rollback_candidate":
                    path = event["target"]["path"]
                    check(
                        not any(
                            other["type"]
                            in {
                                "method_changed",
                                "model_definition_changed",
                                "model_replaced",
                                "model_call_changed",
                            }
                            and other["target"].get("path") == path
                            for other in declared
                        ),
                        f"{event['event_id']}: rollback_candidate co-labeled with code-derived events for {path}",
                    )

    # ---- hash checks -------------------------------------------------------
    freeze_path = ROOT / "corpus.sha256"
    if freeze_path.exists():
        freeze_lines = [
            line.strip()
            for line in freeze_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        listed = {}
        for line in freeze_lines:
            match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+)", line)
            if not match:
                fail(f"corpus.sha256: malformed line {line!r}")
                continue
            rel = match.group(2).strip()
            listed[rel] = match.group(1).lower()
        for required in ("corpus/manifest.json", "expected/expected_events.json", "taxonomy.json"):
            check(required in listed, f"corpus.sha256 missing {required}")
        for rel, digest in listed.items():
            target = ROOT / rel
            check(target.exists(), f"corpus.sha256 lists missing file {rel}")
            if target.exists():
                check(sha256_file(target) == digest, f"corpus.sha256 hash mismatch for {rel}")
        freeze_sha = sha256_file(freeze_path)
    else:
        fail("corpus.sha256 missing")
        freeze_sha = None

    readme_path = ROOT / "README.md"
    if freeze_sha and readme_path.exists():
        readme = readme_path.read_text(encoding="utf-8")
        for rel in ("corpus/manifest.json", "expected/expected_events.json", "taxonomy.json"):
            if rel in listed:
                check(
                    listed[rel] in readme,
                    f"README.md does not contain sha256 for {rel}",
                )
        check(freeze_sha in readme, "README.md does not contain corpus freeze fingerprint")

    package_path = ROOT / "package.sha256"
    if package_path.exists():
        for line in package_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+)", line)
            if not match:
                fail(f"package.sha256: malformed line {line!r}")
                continue
            target = ROOT / match.group(2).strip()
            check(target.exists(), f"package.sha256 lists missing file {match.group(2).strip()}")
            if target.exists():
                check(
                    sha256_file(target) == match.group(1).lower(),
                    f"package.sha256 hash mismatch for {match.group(2).strip()}",
                )

    # ---- output ------------------------------------------------------------
    if errors:
        print(f"VALIDATION FAILED ({len(errors)} errors, {checks} checks)")
        for error in errors:
            print(f"  - {error}")
        return 1
    print("VALIDATION OK")
    print(f"projects={len(expected['projects'])} rounds={total_rounds} events={total_events}")
    print("event_types=" + ", ".join(f"{name}:{type_event_counts[name]}" for name in EVENT_TYPES))
    print(
        "controls="
        + ", ".join(f"{kind}:{control_kind_counts[kind]}" for kind in taxonomy["control_kinds"])
    )
    print(f"checks={checks}")
    if freeze_sha:
        print(f"corpus_freeze_sha256={freeze_sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
