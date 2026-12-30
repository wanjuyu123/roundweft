"""A deterministic incremental/full external auditor used only by tests.

This is a test double, not an auditor, and it is never used automatically in
production.  It reads the task files written by the incremental brief
(``request.json``, ``previous-audit.json``, ``base-audit.json``,
``snapshot-manifest.json``) and emits a valid delta for the new rounds, or a
valid full audit when the request is a normal (non-incremental) handoff
request.  It cites each round's declared source with a precise L2 locator and,
when the snapshot contains the fixture ``results.csv`` (``metric,value`` with
an ``estimate`` row), adds a valid L3 ``value_checks`` group asserting that the
estimate is positive.

Incremental modes:
    ok (default)      One introduced new claim per new round, using an existing
                      thread when the previous audit has one.
    update            The first new round updates the first existing claim
                      (``strengthened`` when possible, otherwise ``unchanged``);
                      later new rounds introduce new claims.
    invalid           A delta with a stale ``before`` state for an existing
                      claim (or an invalid primary effect when there are no
                      existing claims), which the merge must reject.
    fail              Exit 2 with a message on stderr and write nothing.
    no-output         Exit 0 without writing ``incoming.json``.
    corrupt-snapshot  Append bytes to the first snapshot file before writing an
                      otherwise valid output.
    calibrations      Add a ``calibrations`` entry to the output (rejected).
    old-round         Include a prior round in the delta's ``rounds`` (rejected).

With a full (non-incremental) handoff request, the fixture emits a normal full
audit for every round in ``base-audit.json``; ``ok`` introduces one new claim
per round.  ``fail``, ``no-output``, ``corrupt-snapshot``, ``invalid``, and
``calibrations`` behave analogously for full audits.

Options:
    --request PATH   request.json written by the handoff (default: env)
    --output PATH    where to write incoming.json (default: env)
    --counter PATH   append one line per invocation (lets tests count runs)
    --mode MODE      one of the modes listed above (default: ok)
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
TEXT_SUFFIXES = (
    ".md",
    ".markdown",
    ".txt",
    ".rst",
    ".py",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".tex",
    ".log",
)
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
        return "line=1" if _read_text(path).splitlines() else "whole file"
    if suffix in TABLE_SUFFIXES:
        rows = list(csv.reader(io.StringIO(_read_text(path))))
        if rows and any(cell.strip() for cell in rows[0]):
            return "row=1"
        return "whole file"
    return "whole file"


def _results_table(files_root: Path) -> bool:
    """Whether results.csv has the fixture shape (an estimate row with a value)."""
    path = files_root / RESULTS_PATH
    if not path.is_file():
        return False
    rows = list(csv.reader(io.StringIO(_read_text(path))))
    if not rows:
        return False
    header = [cell.strip().lower() for cell in rows[0]]
    if "metric" not in header or "value" not in header:
        return False
    metric_index = header.index("metric")
    value_index = header.index("value")
    for row in rows[1:]:
        if len(row) <= max(metric_index, value_index):
            continue
        if row[metric_index].strip() == "estimate" and row[value_index].strip():
            return True
    return False


def _choose_source(
    manifest_paths: list[str], source_paths: list[str], files_root: Path
) -> tuple[str, str] | None:
    candidates: list[str] = []
    for value in source_paths:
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


def _evidence(
    files_root: Path,
    manifest_paths: list[str],
    source_paths: list[str],
    results_ok: bool,
) -> list[dict[str, str]]:
    evidence: list[dict[str, str]] = []
    if results_ok and RESULTS_PATH in manifest_paths:
        evidence.append({"path": RESULTS_PATH, "locator": RESULTS_LOCATOR})
    chosen = _choose_source(manifest_paths, source_paths, files_root)
    if chosen is not None and (chosen[0], chosen[1]) not in [
        (item["path"], item["locator"]) for item in evidence
    ]:
        evidence.append({"path": chosen[0], "locator": chosen[1]})
    if not evidence and manifest_paths:
        evidence.append({"path": manifest_paths[0], "locator": "whole file"})
    return evidence


def _effect_ids(protocol: dict) -> list[str]:
    return [item["id"] for item in protocol["effects"]]


def _effect_available(protocol: dict, effect_id: str) -> bool:
    return effect_id in _effect_ids(protocol)


def _evidence_effect(protocol: dict, preferred: str) -> str:
    effects = protocol["effects"]
    for item in effects:
        if item["id"] == preferred and item.get("requires_evidence", True):
            return preferred
    for item in effects:
        if item.get("requires_evidence", True):
            return item["id"]
    return effects[0]["id"]


def _add_value_check(round_item: dict, round_id: str, results_ok: bool) -> None:
    if not results_ok:
        return
    round_item["value_checks"] = [
        {
            "id": f"V-{round_id}-estimate",
            "statement": "The fixture estimate in results.csv is greater than zero.",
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


def _introduced_round(
    round_id: str,
    thread_id: str,
    claim_id: str,
    evidence: list[dict[str, str]],
    protocol: dict,
) -> tuple[dict, dict]:
    effect = _evidence_effect(protocol, "expand")
    claim = {
        "id": claim_id,
        "thread_id": thread_id,
        "statement": f"Fixture claim recorded for round {round_id}.",
    }
    round_item = {
        "id": round_id,
        "title": f"Fixture audit of round {round_id}",
        "summary": (
            f"The incremental test auditor inspected {len(evidence)} cited "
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
                    "The incremental test auditor introduced a claim to exercise "
                    "the incremental workflow."
                ),
                "evidence_refs": evidence,
            }
        ],
    }
    return round_item, claim


def _fresh_id(base: str, taken: set[str]) -> str:
    candidate = base
    suffix = 2
    while candidate in taken:
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def _latest_states(previous: dict) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    rounds_by_id = {item["id"]: item for item in previous["rounds"]}
    for round_id in previous["envelope"]["round_ids"]:
        round_item = rounds_by_id.get(round_id)
        if round_item is None:
            continue
        for change in round_item.get("claim_changes", []) or []:
            claim_id = change.get("claim_id")
            after = change.get("after")
            if isinstance(claim_id, str) and isinstance(after, dict):
                latest[claim_id] = dict(after)
    return latest


def _build_full_audit(
    base: dict,
    manifest_paths: list[str],
    files_root: Path,
    results_ok: bool,
) -> dict:
    protocol = base["protocol"]
    threads = list(base.get("threads") or [])
    if threads:
        thread_id = threads[0]["id"]
    else:
        thread_id = "T-incremental"
        threads = [{"id": thread_id, "name": "Incremental fixture thread"}]
    source_map = {
        str(source["id"]): list(source.get("paths", []))
        for source in base["envelope"].get("round_sources", [])
    }
    claims: list[dict] = []
    rounds: list[dict] = []
    for round_id in base["envelope"]["round_ids"]:
        evidence = _evidence(
            files_root, manifest_paths, source_map.get(round_id, []), results_ok
        )
        claim_id = f"C-{round_id}"
        round_item, claim = _introduced_round(
            round_id, thread_id, claim_id, evidence, protocol
        )
        _add_value_check(round_item, round_id, results_ok)
        claims.append(claim)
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
    return incoming


def _build_incremental_delta(
    request: dict,
    previous: dict,
    base: dict,
    manifest_paths: list[str],
    files_root: Path,
    results_ok: bool,
    mode: str,
) -> dict:
    protocol = base.get("protocol") or previous.get("protocol")
    new_ids = list(
        request.get("new_round_ids") or base["envelope"].get("round_ids", [])
    )
    source_map = {
        str(source["id"]): list(source.get("paths", []))
        for source in (
            request.get("new_round_sources")
            or base["envelope"].get("round_sources", [])
        )
    }
    existing_threads = list(previous.get("threads") or [])
    existing_claims = list(previous.get("claims") or [])
    latest = _latest_states(previous)

    new_threads: list[dict] = []
    if existing_threads:
        default_thread = existing_threads[0]["id"]
    else:
        default_thread = "T-incremental"
        new_threads.append(
            {"id": default_thread, "name": "Incremental fixture thread"}
        )

    new_claims: list[dict] = []
    claims_taken = {claim["id"] for claim in existing_claims}
    rounds: list[dict] = []

    update_claim = None
    if mode == "update":
        update_claim = next(
            (claim for claim in existing_claims if claim["id"] in latest), None
        )
    effective_mode = "ok" if mode == "invalid" else mode

    for position, round_id in enumerate(new_ids):
        evidence = _evidence(
            files_root, manifest_paths, source_map.get(round_id, []), results_ok
        )
        if (
            effective_mode == "update"
            and position == 0
            and update_claim is not None
        ):
            claim_id = update_claim["id"]
            thread_id = update_claim["thread_id"]
            before = dict(latest[claim_id])
            candidate = dict(before)
            candidate["evidence"] = "supported"
            candidate["disposition"] = "active"
            candidate["maturity"] = "replicated"
            if (
                candidate != before
                and _effect_available(protocol, "deepen")
                and evidence
            ):
                effect = "deepen"
                change_type = "strengthened"
                effect_basis = [
                    {
                        "effect": "deepen",
                        "basis": "support_gained",
                        "claim_id": claim_id,
                        "note": (
                            "The fixture update adds support to the existing claim."
                        ),
                    }
                ]
                after = candidate
                note = (
                    "The fixture update mode strengthened the existing claim."
                )
            else:
                change_type = "unchanged"
                after = dict(before)
                note = "The fixture update mode kept the claim state unchanged."
                effect_basis = []
                if _effect_available(protocol, "maintain") and evidence:
                    effect = "maintain"
                else:
                    effect = _evidence_effect(protocol, "expand")
            round_item = {
                "id": round_id,
                "title": f"Fixture incremental update of round {round_id}",
                "summary": (
                    f"The incremental test auditor updated existing claim "
                    f"{claim_id} for round {round_id}."
                ),
                "primary_effect": effect,
                "effects": [effect],
                "thread_ids": [thread_id],
                "evidence_refs": evidence,
                "claim_changes": [
                    {
                        "claim_id": claim_id,
                        "change": change_type,
                        "before": before,
                        "after": after,
                        "note": note,
                        "evidence_refs": evidence,
                    }
                ],
            }
            if effect_basis:
                round_item["effect_basis"] = effect_basis
        else:
            claim_id = _fresh_id(f"C-{round_id}", claims_taken)
            claims_taken.add(claim_id)
            round_item, claim = _introduced_round(
                round_id, default_thread, claim_id, evidence, protocol
            )
            new_claims.append(claim)
        _add_value_check(round_item, round_id, results_ok)
        rounds.append(round_item)

    delta: dict = {
        "delta_version": request.get("delta_version", "0.1"),
        "project_id": previous["project"]["id"],
        "envelope_id": previous["envelope"]["id"],
        "envelope_version": previous["envelope"]["version"],
        "new_round_ids": list(new_ids),
        "threads": new_threads,
        "claims": new_claims,
        "rounds": rounds,
    }

    if mode == "invalid":
        if existing_claims:
            claim = existing_claims[0]
            claim_id = claim["id"]
            before = dict(
                latest.get(
                    claim_id,
                    {
                        "evidence": "untested",
                        "scope": "Not yet stated.",
                        "disposition": "proposed",
                        "maturity": "unassessed",
                    },
                )
            )
            before["scope"] = "Conflicting before state from the fixture."
            if before == latest.get(claim_id):
                before["scope"] = "Conflicting before state from the fixture!"
            after = dict(before)
            after["evidence"] = (
                "contested" if before["evidence"] == "supported" else "supported"
            )
            first = rounds[0]
            if claim["thread_id"] not in first["thread_ids"]:
                first["thread_ids"].append(claim["thread_id"])
            first.setdefault("claim_changes", []).append(
                {
                    "claim_id": claim_id,
                    "change": "strengthened",
                    "before": before,
                    "after": after,
                    "note": (
                        "Fixture invalid mode: this before state conflicts with "
                        "the prior audit."
                    ),
                    "evidence_refs": list(first["evidence_refs"]),
                }
            )
        elif rounds:
            rounds[0]["primary_effect"] = "not-an-effect"
    elif mode == "calibrations":
        delta["calibrations"] = [
            {
                "round_id": new_ids[0] if new_ids else "",
                "decision": "confirm",
                "reviewer": "Fixture runner",
                "note": "",
            }
        ]
    elif mode == "old-round" and previous["rounds"]:
        delta["rounds"].append(previous["rounds"][0])
    return delta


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
        print("incremental test auditor was asked to fail", file=sys.stderr)
        return 2
    if args.mode == "no-output":
        return 0

    request_path = Path(args.request or os.environ["ROUNDWEFT_REQUEST"])
    output_path = Path(args.output or os.environ["ROUNDWEFT_OUTPUT"])
    workdir = request_path.parent
    request = _load(request_path)
    manifest = _load(workdir / "snapshot-manifest.json")
    manifest_paths = [
        entry["path"]
        for entry in manifest.get("files", [])
        if isinstance(entry, dict) and isinstance(entry.get("path"), str)
    ]
    files_root = Path(request["snapshot"]["files_root"])
    results_ok = _results_table(files_root)

    if args.mode == "corrupt-snapshot":
        snapshot_root = Path(request["snapshot"]["root"])
        if manifest_paths:
            with (snapshot_root / "files" / manifest_paths[0]).open("ab") as stream:
                stream.write(b"\ncorrupted by the incremental test auditor\n")

    incremental = (
        request.get("mode") == "incremental" or "new_round_ids" in request
    )
    if incremental:
        previous = _load(workdir / "previous-audit.json")
        base = _load(workdir / "base-audit.json")
        output = _build_incremental_delta(
            request,
            previous,
            base,
            manifest_paths,
            files_root,
            results_ok,
            args.mode,
        )
    else:
        base = _load(workdir / "base-audit.json")
        output = _build_full_audit(
            base, manifest_paths, files_root, results_ok
        )
        if args.mode == "invalid" and output["rounds"]:
            output["rounds"][0]["primary_effect"] = "not-an-effect"
        elif args.mode == "calibrations" and output["rounds"]:
            output["calibrations"] = [
                {
                    "round_id": output["rounds"][0]["id"],
                    "decision": "confirm",
                    "reviewer": "Fixture runner",
                    "note": "",
                }
            ]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
