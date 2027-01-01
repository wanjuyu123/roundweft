"""Deterministic fake auditor that actually consumes same-snapshot Basic facts.

This fixture is a test double, not a real auditor.  It exits nonzero unless the
handoff contains a valid ``basic-facts.json`` whose identity matches the base
draft and the snapshot manifest's fingerprint.  It writes a marker derived from
the facts into every round summary so tests can prove consumption.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path

TEXT_SUFFIXES = (".md", ".markdown", ".txt", ".rst", ".py", ".json", ".yaml", ".yml", ".toml", ".tex", ".log")
TABLE_SUFFIXES = (".csv", ".tsv", ".tab")


def _load(path: Path):
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _fingerprint(manifest) -> str:
    files = {}
    for entry in manifest.get("files", []):
        if isinstance(entry, dict) and isinstance(entry.get("path"), str):
            files[entry["path"]] = entry.get("sha256", "")
    digest = hashlib.sha256()
    for relative in sorted(files):
        digest.update(f"{relative}\0{files[relative]}\n".encode("utf-8"))
    return digest.hexdigest()


def _precise_locator(files_root: Path, relative: str) -> str:
    path = files_root / relative
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        text = _read_text(path)
        return "line=1" if text.splitlines() else "whole file"
    if suffix in TABLE_SUFFIXES:
        text = _read_text(path)
        rows = list(csv.reader(io.StringIO(text)))
        if rows and any(cell.strip() for cell in rows[0]):
            return "row=1"
        return "whole file"
    return "whole file"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", default=None)
    parser.add_argument("--output", default=None)
    parser.add_argument("--wording-positive", action="store_true")
    args = parser.parse_args()

    request_path = Path(args.request or os.environ["ROUNDWEFT_REQUEST"])
    output_path = Path(args.output or os.environ["ROUNDWEFT_OUTPUT"])
    workdir = request_path.parent
    request = _load(request_path)
    base = _load(workdir / "base-audit.json")
    manifest = _load(workdir / "snapshot-manifest.json")

    facts_info = request.get("basic_facts")
    if not isinstance(facts_info, dict):
        raise SystemExit("basic-facts auditor: request has no basic_facts block")
    facts_file = workdir / str(facts_info.get("file") or "basic-facts.json")
    if not facts_file.is_file():
        raise SystemExit("basic-facts auditor: basic-facts.json is missing")
    facts = _load(facts_file)
    if facts.get("kind") != "basic_snapshot_facts":
        raise SystemExit("basic-facts auditor: wrong facts kind")
    identity = facts.get("identity") or {}
    if identity.get("project_id") != base["project"]["id"]:
        raise SystemExit("basic-facts auditor: facts project id mismatch")
    if identity.get("envelope_id") != base["envelope"]["id"]:
        raise SystemExit("basic-facts auditor: facts envelope id mismatch")
    if identity.get("envelope_version") != base["envelope"]["version"]:
        raise SystemExit("basic-facts auditor: facts envelope version mismatch")
    expected_fp = _fingerprint(manifest)
    if identity.get("snapshot_fingerprint") != expected_fp:
        raise SystemExit("basic-facts auditor: facts snapshot fingerprint mismatch")

    files_root = Path(request["snapshot"]["files_root"])
    manifest_paths = [
        entry["path"]
        for entry in manifest.get("files", [])
        if isinstance(entry, dict) and isinstance(entry.get("path"), str)
    ]
    table_paths = [
        entry.get("path")
        for entry in facts.get("tables", [])
        if isinstance(entry, dict) and entry.get("path")
    ] if isinstance(facts.get("tables"), list) else []
    marker = (
        f"basic-facts:{facts.get('facts_version')}:"
        f"{expected_fp[:8]}:{len(table_paths)}tables"
    )

    results_ok = False
    results_path = "results.csv"
    if results_path in manifest_paths:
        text = _read_text(files_root / results_path)
        rows = list(csv.reader(io.StringIO(text)))
        if rows:
            header = [cell.strip().lower() for cell in rows[0]]
            if "metric" in header and "value" in header:
                results_ok = True

    effect = next(
        (
            item["id"]
            for item in base["protocol"]["effects"]
            if item["id"] == "expand" and item.get("requires_evidence", True)
        ),
        None,
    )
    if effect is None:
        effect = base["protocol"]["effects"][0]["id"]
    base_threads = list(base.get("threads") or [])
    if base_threads:
        threads = base_threads
        thread_id = threads[0]["id"]
    else:
        thread_id = "T-basic-facts"
        threads = [{"id": thread_id, "name": "Basic facts fixture"}]

    claims = []
    rounds = []
    for round_id in base["envelope"]["round_ids"]:
        chosen = None
        for candidate in sorted(manifest_paths):
            if candidate == results_path:
                continue
            if chosen is None:
                chosen = candidate
        evidence = []
        if results_ok:
            evidence.append({"path": results_path, "locator": "metric=estimate"})
        if chosen is not None:
            locator = _precise_locator(files_root, chosen)
            if (chosen, locator) not in [(e["path"], e["locator"]) for e in evidence]:
                evidence.append({"path": chosen, "locator": locator})
        if not evidence and manifest_paths:
            evidence.append({"path": manifest_paths[0], "locator": "whole file"})
        claim_id = f"C-{round_id}"
        claims.append(
            {
                "id": claim_id,
                "thread_id": thread_id,
                "statement": f"Fixture claim recorded for round {round_id}.",
            }
        )
        summary = (
            f"Consumed {marker} for round {round_id}."
        )
        if args.wording_positive:
            summary += " The conclusion is supported."
        round_item = {
            "id": round_id,
            "title": f"Fixture audit of round {round_id}",
            "summary": summary,
            "primary_effect": effect,
            "effects": [effect],
            "thread_ids": [thread_id],
            "evidence_refs": evidence,
            "claim_changes": [
                {
                    "claim_id": claim_id,
                    "change": "introduced",
                    "before": {
                        "evidence": "untested",
                        "scope": "Not yet stated.",
                        "disposition": "proposed",
                        "maturity": "unassessed",
                    },
                    "after": {
                        "evidence": "suggestive",
                        "scope": f"Fixture scope for round {round_id}.",
                        "disposition": "proposed",
                        "maturity": "provisional",
                    },
                    "note": "The Basic facts fixture introduced a claim.",
                    "evidence_refs": evidence,
                }
            ],
        }
        if results_ok:
            round_item["value_checks"] = [
                {
                    "id": f"V-{round_id}-estimate",
                    "statement": "The fixture estimate in results.csv is greater than zero.",
                    "assertions": [
                        {
                            "path": results_path,
                            "locator": "metric=estimate",
                            "field": "value",
                            "op": "gt",
                            "expected": 0,
                        }
                    ],
                }
            ]
        rounds.append(round_item)

    incoming = {
        "schema_version": base["schema_version"],
        "project": base["project"],
        "review": {"status": "ai_draft"},
        "envelope": base["envelope"],
        "protocol": base["protocol"],
        "goals": base["goals"],
        "threads": threads,
        "claims": claims,
        "blind_reviews": [],
        "rounds": rounds,
    }
    if "target_axis" in base:
        incoming["target_axis"] = base["target_axis"]
    _write_json(output_path, incoming)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
