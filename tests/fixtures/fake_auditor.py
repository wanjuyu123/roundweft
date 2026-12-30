"""A deterministic external auditor used only by the test suite."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _load(path: Path):
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="ok")
    parser.add_argument("--request", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    request_path = Path(args.request or os.environ["ROUNDWEFT_REQUEST"])
    output_path = Path(args.output or os.environ["ROUNDWEFT_OUTPUT"])
    workdir = request_path.parent
    request = _load(request_path)
    base = _load(workdir / "base-audit.json")
    manifest = _load(workdir / "snapshot-manifest.json")

    if args.mode == "fail":
        print("fake auditor was asked to fail", file=sys.stderr)
        return 2
    if args.mode == "no-output":
        return 0
    if args.mode == "corrupt-snapshot":
        files = manifest["files"]
        if files:
            relative = files[0]["path"]
            with (Path(request["snapshot"]["root"]) / "files" / relative).open(
                "ab"
            ) as stream:
                stream.write(b"\nmodified by the runner\n")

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
    threads = base["threads"] or [{"id": "T-audit", "name": "Audited thread"}]
    thread_id = threads[0]["id"]
    files = manifest["files"]
    evidence = (
        [{"path": files[0]["path"], "locator": "whole file"}] if files else []
    )
    if args.mode == "missing-ref":
        evidence = [{"path": "not-in-the-snapshot.txt", "locator": "whole file"}]
    claims = []
    rounds = []
    for round_id in base["envelope"]["round_ids"]:
        claim_id = f"C-{round_id}"
        claims.append(
            {
                "id": claim_id,
                "thread_id": thread_id,
                "statement": f"Fake claim recorded for round {round_id}.",
            }
        )
        rounds.append(
            {
                "id": round_id,
                "title": f"Auditor reading of round {round_id}",
                "summary": "The fake auditor inspected the snapshot and recorded a finding.",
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
                            "scope": f"Fake auditor scope for round {round_id}.",
                            "disposition": "proposed",
                            "maturity": "provisional",
                        },
                        "note": "The fake auditor introduced a claim to exercise the workflow.",
                        "evidence_refs": evidence,
                    }
                ],
            }
        )
    incoming = {
        "schema_version": base["schema_version"],
        "project": base["project"],
        "review": {
            "status": "human_reviewed" if args.mode == "human" else "ai_draft"
        },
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
    if args.mode == "calibrations":
        incoming["calibrations"] = [
            {
                "round_id": rounds[0]["id"],
                "decision": "confirm",
                "reviewer": "Fake runner",
                "note": "",
            }
        ]
    if args.mode == "blind" and rounds:
        first_round = rounds[0]
        incoming["blind_reviews"] = [
            {
                "round_id": first_round["id"],
                "reviewer": "Fake runner",
                "ai": {
                    "primary_effect": first_round["primary_effect"],
                    "effects": first_round["effects"],
                    "thread_ids": first_round["thread_ids"],
                },
                "human": {
                    "primary_effect": first_round["primary_effect"],
                    "effects": first_round["effects"],
                    "thread_ids": first_round["thread_ids"],
                },
                "note": "A runner must not add human blind labels.",
            }
        ]
    if args.mode == "invalid" and rounds:
        rounds[0]["primary_effect"] = "not-an-effect"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(incoming, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
