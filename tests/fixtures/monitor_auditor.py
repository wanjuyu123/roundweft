"""A deterministic external auditor used only by the monitor test suite.

This is a test double, not a real auditor.  It emits a valid Roundweft audit
for whatever base draft it is handed, citing every round's declared source
paths with precise L2 locators.  When the project contains the monitor test
fixture's ``results.csv`` (``metric,value`` with an ``estimate`` row), it also
asserts that the estimate is positive.  Flipping that value negative makes the
L3 value check fail while keeping the audit itself valid.

Options:
    --request PATH   request.json written by the handoff (default: env)
    --output PATH    where to write the incoming audit (default: env)
    --counter PATH   append one line per invocation (lets tests count runs)
    --mode MODE      "ok" (default) or "fail" (exit 2 without writing output)
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
from pathlib import Path

RESULTS_PATH = "results.csv"
RESULTS_LOCATOR = "metric=estimate"
TEXT_SUFFIXES = (".md", ".markdown", ".txt", ".rst", ".py", ".json", ".yaml", ".yml", ".toml", ".tex", ".log")
TABLE_SUFFIXES = (".csv", ".tsv")


def _load(path: Path):
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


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


def _results_table(files_root: Path) -> tuple[bool, list[dict[str, str]]]:
    """Whether results.csv has the fixture shape (metric=estimate and a value)."""
    path = files_root / RESULTS_PATH
    if not path.is_file():
        return False, []
    rows = list(csv.reader(io.StringIO(_read_text(path))))
    if not rows:
        return False, []
    header = [cell.strip().lower() for cell in rows[0]]
    if "metric" not in header or "value" not in header:
        return False, []
    metric_index = header.index("metric")
    value_index = header.index("value")
    records: list[dict[str, str]] = []
    has_estimate = False
    for row in rows[1:]:
        if len(row) <= max(metric_index, value_index):
            continue
        record = {
            "metric": row[metric_index].strip(),
            "value": row[value_index].strip(),
        }
        records.append(record)
        if record["metric"] == "estimate" and record["value"]:
            has_estimate = True
    return has_estimate, records


def _choose_source(
    manifest_paths: list[str], source_paths: list[dict], files_root: Path
) -> tuple[str, str] | None:
    candidates: list[str] = []
    for source in source_paths:
        value = source.get("path", "")
        if value == ".":
            candidates.extend(manifest_paths)
        elif value in manifest_paths:
            candidates.append(value)
        else:
            prefix = value.rstrip("/") + "/"
            candidates.extend(path for path in manifest_paths if path.startswith(prefix))
    candidates = sorted(set(candidates))
    candidates = [path for path in candidates if path != RESULTS_PATH] or candidates
    if not candidates:
        return None
    candidates.sort(
        key=lambda path: (
            0 if Path(path).suffix.lower() in TEXT_SUFFIXES else 1,
            0 if Path(path).suffix.lower() in TABLE_SUFFIXES else 1,
            path,
        )
    )
    chosen = candidates[0]
    return chosen, _precise_locator(files_root, chosen)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", default=None)
    parser.add_argument("--output", default=None)
    parser.add_argument("--counter", default=None)
    parser.add_argument("--mode", default="ok")
    args = parser.parse_args()

    if args.counter:
        counter_path = Path(args.counter)
        counter_path.parent.mkdir(parents=True, exist_ok=True)
        with counter_path.open("a", encoding="utf-8") as stream:
            stream.write("run\n")

    if args.mode == "fail":
        print("monitor test auditor was asked to fail", file=sys.stderr)
        return 2

    request_path = Path(args.request or os.environ["ROUNDWEFT_REQUEST"])
    output_path = Path(args.output or os.environ["ROUNDWEFT_OUTPUT"])
    workdir = request_path.parent
    request = _load(request_path)
    base = _load(workdir / "base-audit.json")
    manifest = _load(workdir / "snapshot-manifest.json")

    files_root = Path(request["snapshot"]["files_root"])
    manifest_paths = [
        entry["path"]
        for entry in manifest.get("files", [])
        if isinstance(entry, dict) and isinstance(entry.get("path"), str)
    ]
    results_ok, _ = _results_table(files_root)

    source_map: dict[str, list[dict]] = {}
    for source in base["envelope"].get("round_sources", []):
        source_map[str(source["id"])] = list(source.get("paths", []))

    protocol = base["protocol"]
    effects = protocol["effects"]
    effect = next(
        (
            item["id"]
            for item in effects
            if item["id"] == "expand" and item.get("requires_evidence", True)
        ),
        None,
    )
    if effect is None:
        effect = next(
            (item["id"] for item in effects if item.get("requires_evidence", True)),
            effects[0]["id"],
        )

    base_threads = list(base.get("threads") or [])
    if base_threads:
        threads = base_threads
        thread_id = threads[0]["id"]
    else:
        thread_id = "T-monitor"
        threads = [{"id": thread_id, "name": "Monitored research"}]

    claims: list[dict] = []
    rounds: list[dict] = []
    for round_id in base["envelope"]["round_ids"]:
        source_paths = [
            {"path": path} for path in source_map.get(round_id, [])
        ]
        chosen = _choose_source(manifest_paths, source_paths, files_root)
        evidence: list[dict] = []
        if results_ok:
            evidence.append({"path": RESULTS_PATH, "locator": RESULTS_LOCATOR})
        if chosen is not None and (chosen[0], chosen[1]) not in [
            (item["path"], item["locator"]) for item in evidence
        ]:
            evidence.append({"path": chosen[0], "locator": chosen[1]})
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
        round_item: dict = {
            "id": round_id,
            "title": f"Fixture audit of round {round_id}",
            "summary": (
                f"The monitor test auditor inspected {len(evidence)} cited "
                f"location(s) for round {round_id}."
            ),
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
                    "note": (
                        "The monitor test auditor introduced a claim to exercise "
                        "the monitor workflow."
                    ),
                    "evidence_refs": evidence,
                }
            ],
        }
        if results_ok:
            round_item["value_checks"] = [
                {
                    "id": f"V-{round_id}-estimate",
                    "statement": (
                        "The fixture estimate in results.csv is greater than zero."
                    ),
                    "assertions": [
                        {
                            "path": RESULTS_PATH,
                            "locator": RESULTS_LOCATOR,
                            "field": "value",
                            "op": "gt",
                            "expected": 0,
                        }
                    ],
                }
            ]
        rounds.append(round_item)

    incremental = request.get("mode") == "incremental" or "new_round_ids" in request
    if incremental:
        # The incremental brief gives base-audit.json only the newly appended
        # rounds. Emit the strict delta shape for those rounds; prior rounds,
        # claims, threads and human records remain in previous-audit.json.
        incoming = {
            "delta_version": request.get("delta_version", "0.1"),
            "project_id": request["project"]["id"],
            "envelope_id": request["envelope"]["id"],
            "envelope_version": request["envelope"]["version"],
            "new_round_ids": list(base["envelope"]["round_ids"]),
            "threads": threads,
            "claims": claims,
            "rounds": rounds,
        }
    else:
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

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(incoming, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
