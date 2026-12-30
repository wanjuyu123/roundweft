"""A deterministic, marker-driven external auditor for experiment tests.

The auditor reads ``experiment-labels.json`` from the snapshot when present::

    {
      "labels": {
        "01": {"primary_effect": "spin", "effects": ["spin"]},
        "02": {"primary_effect": "maintain", "effects": ["maintain"]}
      },
      "repeat_claim": true
    }

Missing round labels default to ``maintain``.  ``repeat_claim`` makes the
auditor track one claim across all rounds (introduced first, then unchanged);
otherwise each round introduces its own claim.  ``deepen`` and ``correct`` are
rejected because this fixture never emits the required ``effect_basis``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

MARKER = "experiment-labels.json"
UNSUPPORTED_EFFECTS = {"deepen", "correct"}


def _load(path: Path):
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def _fail(message: str) -> int:
    print(f"experiment auditor: {message}", file=sys.stderr)
    return 2


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    request_path = Path(args.request or os.environ["ROUNDWEFT_REQUEST"])
    output_path = Path(args.output or os.environ["ROUNDWEFT_OUTPUT"])
    workdir = request_path.parent
    request = _load(request_path)
    base = _load(workdir / "base-audit.json")
    manifest = _load(workdir / "snapshot-manifest.json")

    files_root = Path(request["snapshot"]["files_root"])
    marker_path = files_root / MARKER
    marker: dict = {}
    if marker_path.is_file():
        try:
            marker = _load(marker_path)
        except (OSError, ValueError) as error:
            return _fail(f"could not read {MARKER}: {error}")
        if not isinstance(marker, dict):
            return _fail(f"{MARKER} must be a JSON object")

    manifest_files = [
        entry["path"]
        for entry in manifest["files"]
        if isinstance(entry, dict) and isinstance(entry.get("path"), str)
    ]
    evidence_candidates = [path for path in manifest_files if path != MARKER]
    if not evidence_candidates and manifest_files:
        evidence_candidates = [manifest_files[0]]
    if not evidence_candidates:
        return _fail("the snapshot has no file to cite as evidence")
    evidence = [
        {"path": evidence_candidates[0], "locator": "whole file"}
    ]

    protocol = base["protocol"]
    effect_ids = [effect["id"] for effect in protocol["effects"]]
    supported = [
        effect_id
        for effect_id in effect_ids
        if effect_id not in UNSUPPORTED_EFFECTS
    ]
    if not supported:
        return _fail("the protocol has no effect this fixture can emit")
    default_effect = "maintain" if "maintain" in supported else supported[0]

    configured = marker.get("labels", {})
    if not isinstance(configured, dict):
        return _fail("marker labels must be an object")
    repeat_claim = marker.get("repeat_claim", False)
    if not isinstance(repeat_claim, bool):
        return _fail("marker repeat_claim must be a boolean")

    threads = base["threads"] or [
        {"id": "T-audit", "name": "Experiment fixture thread"}
    ]
    thread_id = threads[0]["id"]
    round_ids = list(base["envelope"]["round_ids"])

    claim_state = {
        "evidence": "suggestive",
        "scope": "Fixture scope.",
        "disposition": "proposed",
        "maturity": "provisional",
    }
    initial_state = {
        "evidence": "untested",
        "scope": "Not yet stated.",
        "disposition": "proposed",
        "maturity": "unassessed",
    }

    claims = []
    rounds = []
    if repeat_claim:
        claims.append(
            {
                "id": "C-1",
                "thread_id": thread_id,
                "statement": "Fixture claim tracked across rounds.",
            }
        )

    for round_index, round_id in enumerate(round_ids):
        round_spec = configured.get(round_id, {})
        if not isinstance(round_spec, dict):
            return _fail(f"label for round {round_id!r} must be an object")
        primary = round_spec.get("primary_effect", default_effect)
        effects = round_spec.get("effects", [primary])
        if not isinstance(primary, str) or primary not in effect_ids:
            return _fail(f"round {round_id!r}: invalid primary_effect {primary!r}")
        if (
            not isinstance(effects, list)
            or not effects
            or any(not isinstance(item, str) or item not in effect_ids for item in effects)
        ):
            return _fail(f"round {round_id!r}: invalid effects list")
        if primary not in effects:
            return _fail(f"round {round_id!r}: primary_effect must be in effects")
        if any(item in UNSUPPORTED_EFFECTS for item in effects):
            return _fail(
                f"round {round_id!r}: fixture does not emit effect_basis for "
                f"{sorted(UNSUPPORTED_EFFECTS)}"
            )

        if repeat_claim:
            claim_id = "C-1"
            if round_index == 0:
                change = {
                    "claim_id": claim_id,
                    "change": "introduced",
                    "before": initial_state,
                    "after": claim_state,
                    "note": "The experiment fixture introduced the claim.",
                    "evidence_refs": evidence,
                }
            else:
                change = {
                    "claim_id": claim_id,
                    "change": "unchanged",
                    "before": claim_state,
                    "after": claim_state,
                    "note": "The experiment fixture kept the claim unchanged.",
                    "evidence_refs": evidence,
                }
            claim_changes = [change]
        else:
            claim_id = f"C-{round_id}"
            claims.append(
                {
                    "id": claim_id,
                    "thread_id": thread_id,
                    "statement": f"Fixture claim recorded for round {round_id}.",
                }
            )
            claim_changes = [
                {
                    "claim_id": claim_id,
                    "change": "introduced",
                    "before": initial_state,
                    "after": claim_state,
                    "note": "The experiment fixture introduced the claim.",
                    "evidence_refs": evidence,
                }
            ]

        rounds.append(
            {
                "id": round_id,
                "title": f"Fixture reading of round {round_id}",
                "summary": "The experiment fixture read the snapshot and recorded labels.",
                "primary_effect": primary,
                "effects": list(effects),
                "thread_ids": [thread_id],
                "evidence_refs": evidence,
                "claim_changes": claim_changes,
            }
        )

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
