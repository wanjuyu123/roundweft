"""A deterministic-but-varying external auditor used only by the test suite.

This fixture exists to exercise disagreement detection in repeated audits.  It
reads the run number from the ``run-NN`` component of its task workdir (created
by :func:`roundweft.repeat.run_repeat_audit`), so a single runner command can be
reused for every independent context.  ``--run`` overrides the derived number
for direct use.

Odd runs record reading A: an ``expand`` round with round-level evidence and a
new claim of "suggestive" evidence.  Even runs record reading B: an ``unclear``
round without round-level evidence (when the protocol's chosen effect does not
require it) and a new claim of "insufficient" evidence.  Round titles, summaries
and claim notes include the run number, so the repeated A run (run 1 and run 3)
differs in prose while its structured labels and structured claim state match.

``--corrupt-on-run N`` appends to the first snapshot file when run N executes,
so tests can check that run_audit rejects a snapshot mutated mid-repeat.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


def _load(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def _run_number(workdir: Path, explicit: str | None) -> int:
    if explicit:
        return int(explicit)
    for part in reversed(workdir.parts):
        match = re.fullmatch(r"run-(\d+)", part)
        if match:
            return int(match.group(1))
    return 1


def _pick_effect(
    effects: list[dict[str, Any]], preferred: str, require_evidence: bool
) -> str:
    by_id = {effect["id"]: effect for effect in effects}
    if preferred in by_id:
        return preferred
    for effect in effects:
        if bool(effect.get("requires_evidence", True)) == require_evidence:
            return effect["id"]
    return effects[0]["id"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", default=None)
    parser.add_argument("--output", default=None)
    parser.add_argument("--run", default=None)
    parser.add_argument("--corrupt-on-run", type=int, default=None)
    args = parser.parse_args()

    request_path = Path(args.request or os.environ["ROUNDWEFT_REQUEST"])
    output_path = Path(args.output or os.environ["ROUNDWEFT_OUTPUT"])
    workdir = request_path.parent
    request = _load(request_path)
    base = _load(workdir / "base-audit.json")
    manifest = _load(workdir / "snapshot-manifest.json")
    run_no = _run_number(workdir, args.run)

    if args.corrupt_on_run is not None and run_no == args.corrupt_on_run:
        files = manifest["files"]
        if files:
            target = (
                Path(request["snapshot"]["root"]) / "files" / files[0]["path"]
            )
            with target.open("ab") as stream:
                stream.write(b"\nmodified by the varying runner\n")

    reading = "a" if run_no % 2 == 1 else "b"
    protocol = base["protocol"]
    effects = protocol["effects"]
    if reading == "a":
        primary = _pick_effect(effects, "expand", True)
    else:
        primary = _pick_effect(effects, "unclear", False)
    effect_entry = next(item for item in effects if item["id"] == primary)
    requires_evidence = bool(effect_entry.get("requires_evidence", True))

    declared_threads = base["threads"]
    if declared_threads:
        slot = 0 if reading == "a" else min(1, len(declared_threads) - 1)
        thread_id = declared_threads[slot]["id"]
        threads = declared_threads
    else:
        thread_id = f"T-reading-{reading}"
        threads = [{"id": thread_id, "name": f"Reading {reading.upper()} thread"}]

    files = manifest["files"]
    if not files:
        print(
            "varying auditor needs at least one snapshot file to cite",
            file=sys.stderr,
        )
        return 2

    first_path = files[0]["path"]
    evidence: list[dict[str, str]] = []
    if reading == "a":
        evidence = [{"path": first_path, "locator": "whole file"}]
    elif requires_evidence:
        # Keep the audit schema-valid for protocols without an evidence-free
        # effect: reading B then cites the last snapshot file instead of none.
        evidence = [{"path": files[-1]["path"], "locator": "whole file"}]
    claim_evidence = [{"path": first_path, "locator": "whole file"}]

    claims: list[dict[str, Any]] = []
    rounds: list[dict[str, Any]] = []
    for round_id in base["envelope"]["round_ids"]:
        claim_id = f"C-{reading.upper()}-{round_id}"
        claims.append(
            {
                "id": claim_id,
                "thread_id": thread_id,
                "statement": (
                    f"Reading {reading.upper()} claim recorded for round {round_id}."
                ),
            }
        )
        if reading == "a":
            after = {
                "evidence": "suggestive",
                "scope": f"Reading A scope for round {round_id}.",
                "disposition": "proposed",
                "maturity": "provisional",
            }
        else:
            after = {
                "evidence": "insufficient",
                "scope": f"Reading B scope for round {round_id}.",
                "disposition": "proposed",
                "maturity": "unassessed",
            }
        rounds.append(
            {
                "id": round_id,
                "title": f"Run {run_no} reading {reading.upper()} of round {round_id}",
                "summary": (
                    f"Run {run_no} applied reading {reading.upper()} to round {round_id}."
                ),
                "primary_effect": primary,
                "effects": [primary],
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
                        "after": after,
                        "note": (
                            f"Run {run_no} introduced the reading "
                            f"{reading.upper()} claim."
                        ),
                        "evidence_refs": claim_evidence,
                    }
                ],
            }
        )

    incoming: dict[str, Any] = {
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
