"""A deterministic auditor double that reads per-round historical evidence.

This is a test fixture, not a real auditor.  It is used by
``tests/test_round_evidence.py`` for the counterfactual in which two projects
end with identical current trees (round 02 overwrote every file with an IV
estimate of -0.23) while their round 01 histories differ (project A recorded an
OLS estimate of 0.15; project B recorded a Poisson estimate of 0.87).

The fixture deliberately never opens the current snapshot's ``results.csv``.
For every round it reads the round's own ``files_root`` from the task's
``round-evidence.json`` (or ``ROUNDWEFT_ROUND_EVIDENCE``), takes the
``estimate`` row from that view's ``results.csv``, and emits:

* an ``evidence_refs`` citation to ``results.csv`` with the precise locator
  ``metric=estimate``;
* a ``value_checks`` group asserting that ``estimate`` equals the value found
  in that round's historical view;
* one claim per round, introduced by a claim change that cites the same
  historical location.

It writes the files root and observed estimate for every round to
``.history-auditor-observations.json`` in the task directory so tests can
assert where the historical values came from.

Invocation::

    python -X utf8 tests/fixtures/history_auditor.py \
        --request <task/request.json> --output <incoming.json>

``--request`` and ``--output`` fall back to ``ROUNDWEFT_REQUEST`` and
``ROUNDWEFT_OUTPUT``.  ``--observations`` overrides the observations path.
The fixture exits non-zero, without writing an audit, when a round has no
available historical view (rather than falling back to the current snapshot)
or when the historical view is not a Git-backed ``historical_round``.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

RESULTS_PATH = "results.csv"
RESULTS_LOCATOR = "metric=estimate"
OBSERVATIONS_NAME = ".history-auditor-observations.json"


class AuditorError(RuntimeError):
    """The task cannot be answered from the per-round historical evidence."""


def _load(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _resolve_round_evidence(
    workdir: Path, request: Mapping[str, Any]
) -> tuple[Mapping[str, Any], Path | None]:
    """Return the per-round evidence metadata and the file it came from.

    The task's ``round-evidence.json`` wins.  The environment variable and the
    request's ``round_evidence`` entry are accepted fallbacks so the fixture
    also works when invoked with only the documented environment contract.
    """
    task_file = workdir / "round-evidence.json"
    if task_file.is_file():
        metadata = _load(task_file)
        if isinstance(metadata, Mapping):
            return metadata, task_file.resolve()
        raise AuditorError(f"{task_file} is not a JSON object")

    env_value = os.environ.get("ROUNDWEFT_ROUND_EVIDENCE")
    if env_value:
        env_path = Path(env_value)
        if not env_path.is_absolute() and not env_path.is_file():
            env_path = workdir / env_path
        if env_path.is_file():
            metadata = _load(env_path)
            if isinstance(metadata, Mapping):
                return metadata, env_path.resolve()

    request_evidence = request.get("round_evidence")
    if isinstance(request_evidence, Mapping):
        if isinstance(request_evidence.get("rounds"), Mapping):
            return request_evidence, None
        file_name = request_evidence.get("file")
        if isinstance(file_name, str):
            candidate = workdir / file_name
            if candidate.is_file():
                metadata = _load(candidate)
                if isinstance(metadata, Mapping):
                    return metadata, candidate.resolve()

    raise AuditorError(
        "no per-round historical evidence found: expected task "
        "round-evidence.json, ROUNDWEFT_ROUND_EVIDENCE, or request.json "
        "round_evidence"
    )


def _round_entry(
    metadata: Mapping[str, Any], round_id: str
) -> Mapping[str, Any]:
    rounds = metadata.get("rounds")
    if not isinstance(rounds, Mapping):
        raise AuditorError("round-evidence metadata has no rounds map")
    entry = rounds.get(round_id)
    if entry is None:
        entry = rounds.get(str(round_id))
    if not isinstance(entry, Mapping):
        raise AuditorError(f"round {round_id}: no entry in round-evidence metadata")
    return entry


def _resolve_files_root(
    entry: Mapping[str, Any],
    round_id: str,
    workdir: Path,
    evidence_path: Path | None,
) -> Path:
    """Resolve the round's own historical files root, never the snapshot."""
    raw_root = entry.get("files_root")
    candidates: list[Path] = []
    if isinstance(raw_root, str) and raw_root.strip():
        given = Path(raw_root)
        if given.is_absolute():
            candidates.append(given)
        else:
            candidates.append(workdir / given)
            if evidence_path is not None:
                candidates.append(evidence_path.parent / given)
    manifest = entry.get("manifest")
    if isinstance(manifest, str) and manifest.strip():
        manifest_path = Path(manifest)
        if not manifest_path.is_absolute():
            manifest_path = workdir / manifest_path
        candidates.append(manifest_path.parent / "files")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate.resolve()
    raise AuditorError(
        f"round {round_id}: historical files_root is missing or not a "
        f"directory (round-evidence files_root={raw_root!r})"
    )


def _read_estimate(files_root: Path, round_id: str) -> tuple[str, float]:
    """Read ``estimate`` from that round's historical ``results.csv``."""
    path = files_root / RESULTS_PATH
    if not path.is_file():
        raise AuditorError(
            f"round {round_id}: historical view {files_root} has no {RESULTS_PATH}"
        )
    text = path.read_bytes().decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        raise AuditorError(
            f"round {round_id}: historical {RESULTS_PATH} in {files_root} is empty"
        )
    header = [cell.strip().lower() for cell in rows[0]]
    if "metric" not in header or "value" not in header:
        raise AuditorError(
            f"round {round_id}: historical {RESULTS_PATH} in {files_root} does not "
            "have metric,value columns"
        )
    metric_index = header.index("metric")
    value_index = header.index("value")
    observed: list[str] = []
    for row in rows[1:]:
        if len(row) <= max(metric_index, value_index):
            continue
        if row[metric_index].strip() == "estimate":
            observed.append(row[value_index].strip())
    if len(observed) != 1:
        raise AuditorError(
            f"round {round_id}: historical {RESULTS_PATH} in {files_root} has "
            f"{len(observed)} estimate row(s); expected exactly one"
        )
    raw = observed[0]
    try:
        value = float(raw)
    except ValueError as error:
        raise AuditorError(
            f"round {round_id}: estimate {raw!r} in historical {path} is not numeric"
        ) from error
    if not math.isfinite(value):
        raise AuditorError(
            f"round {round_id}: estimate {raw!r} in historical {path} is not finite"
        )
    return raw, value


def _choose_effect(protocol: Mapping[str, Any]) -> str:
    effects = protocol.get("effects") if isinstance(protocol, Mapping) else None
    if not isinstance(effects, list):
        raise AuditorError("base protocol has no effects list")
    effect = next(
        (
            item["id"]
            for item in effects
            if isinstance(item, Mapping)
            and item.get("id") == "expand"
            and item.get("requires_evidence", True)
        ),
        None,
    )
    if effect is None:
        effect = next(
            (
                item["id"]
                for item in effects
                if isinstance(item, Mapping)
                and item.get("requires_evidence", True)
            ),
            None,
        )
    if effect is None:
        effect = next(
            (
                item.get("id")
                for item in effects
                if isinstance(item, Mapping)
                and isinstance(item.get("id"), str)
            ),
            None,
        )
    if effect is None:
        raise AuditorError("base protocol has no usable effect id")
    return str(effect)


def _snapshot_files_root(request: Mapping[str, Any]) -> Path | None:
    snapshot = request.get("snapshot")
    if not isinstance(snapshot, Mapping):
        return None
    raw = snapshot.get("files_root")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return Path(raw).resolve()
    except OSError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", default=None)
    parser.add_argument("--output", default=None)
    parser.add_argument("--observations", default=None)
    args = parser.parse_args()

    try:
        request_path = Path(args.request or os.environ["ROUNDWEFT_REQUEST"])
        output_path = Path(args.output or os.environ["ROUNDWEFT_OUTPUT"])
        workdir = request_path.parent
        request = _load(request_path)
        base = _load(workdir / "base-audit.json")
        # Parsed only so a broken task packet fails here; its results.csv is
        # never read.  Historical expectations come from round-evidence.json.
        _load(workdir / "snapshot-manifest.json")

        round_ids = [str(item) for item in base["envelope"]["round_ids"]]
        if not round_ids:
            raise AuditorError("base envelope declares no round ids")
        metadata, evidence_source = _resolve_round_evidence(workdir, request)
        snapshot_root = _snapshot_files_root(request)

        effect = _choose_effect(base["protocol"])
        base_threads = list(base.get("threads") or [])
        if base_threads:
            threads = base_threads
            thread_id = threads[0]["id"]
        else:
            thread_id = "T-history"
            threads = [{"id": thread_id, "name": "Historical estimates"}]

        observations: dict[str, Any] = {
            "auditor": "history_auditor",
            "observations_version": "0.1",
            "task_dir": str(workdir.resolve()),
            "request": str(request_path.resolve()),
            "round_evidence_source": (
                str(evidence_source)
                if evidence_source is not None
                else "request.json#round_evidence"
            ),
            "round_evidence_version": metadata.get("round_evidence_version"),
            "snapshot_fingerprint": metadata.get("snapshot_fingerprint"),
            "snapshot_files_root": (
                str(snapshot_root) if snapshot_root is not None else None
            ),
            # The current snapshot's results.csv is never opened or parsed.
            "current_snapshot_results_read": False,
            "round_order": round_ids,
            "rounds": {},
        }
        claims: list[dict[str, Any]] = []
        rounds: list[dict[str, Any]] = []

        for round_id in round_ids:
            entry = _round_entry(metadata, round_id)
            if entry.get("available") is not True:
                raise AuditorError(
                    f"round {round_id}: no available historical evidence view "
                    f"(reason: {entry.get('reason')!r})"
                )
            scope = entry.get("scope")
            if isinstance(scope, str) and scope != "historical_round":
                raise AuditorError(
                    f"round {round_id}: round-evidence scope is {scope!r}, not "
                    "'historical_round'; the history auditor will not substitute "
                    "the current snapshot for a historical round"
                )
            files_root = _resolve_files_root(
                entry, round_id, workdir, evidence_source
            )
            if snapshot_root is not None and files_root == snapshot_root:
                raise AuditorError(
                    f"round {round_id}: historical files_root resolves to the "
                    f"current snapshot ({files_root}); no per-round historical "
                    "view was supplied"
                )
            raw, estimate = _read_estimate(files_root, round_id)
            observations["rounds"][round_id] = {
                "round_id": round_id,
                "files_root": str(files_root),
                "results_path": str((files_root / RESULTS_PATH).resolve()),
                "locator": RESULTS_LOCATOR,
                "field": "value",
                "estimate": estimate,
                "estimate_raw": raw,
                "scope": (
                    scope if isinstance(scope, str) else "historical_round"
                ),
                "ref": entry.get("ref"),
                "manifest": entry.get("manifest"),
                "available": True,
            }

            evidence_refs = [{"path": RESULTS_PATH, "locator": RESULTS_LOCATOR}]
            claim_id = f"C-{round_id}"
            claims.append(
                {
                    "id": claim_id,
                    "thread_id": thread_id,
                    "statement": (
                        f"Round {round_id} reports an estimate of {raw} in its own "
                        "historical evidence view."
                    ),
                }
            )
            rounds.append(
                {
                    "id": round_id,
                    "title": f"Round {round_id} historical estimate: {raw}",
                    "summary": (
                        f"The history auditor read round {round_id}'s own "
                        f"historical evidence view at {files_root} and recorded "
                        f"results.csv estimate {raw}.  The current working tree "
                        "was not used to decide this round's expected value."
                    ),
                    "primary_effect": effect,
                    "effects": [effect],
                    "thread_ids": [thread_id],
                    "evidence_refs": evidence_refs,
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
                                "scope": (
                                    f"Historical round {round_id} estimate "
                                    f"{raw} read from that round's evidence view."
                                ),
                                "disposition": "proposed",
                                "maturity": "provisional",
                            },
                            "note": (
                                f"The history auditor introduced a claim for round "
                                f"{round_id} from that round's historical view."
                            ),
                            "evidence_refs": [
                                {
                                    "path": RESULTS_PATH,
                                    "locator": RESULTS_LOCATOR,
                                }
                            ],
                        }
                    ],
                    "value_checks": [
                        {
                            "id": f"V-{round_id}-estimate",
                            "statement": (
                                f"Round {round_id}'s historical results.csv "
                                f"reports estimate {raw}."
                            ),
                            "note": (
                                "Expected value comes from this round's historical "
                                "evidence view, not the current working tree."
                            ),
                            "assertions": [
                                {
                                    "path": RESULTS_PATH,
                                    "locator": RESULTS_LOCATOR,
                                    "field": "value",
                                    "op": "eq",
                                    "expected": estimate,
                                }
                            ],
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

        observations_path = (
            Path(args.observations)
            if args.observations
            else workdir / OBSERVATIONS_NAME
        )
        _write_json(observations_path, observations)
        _write_json(output_path, incoming)
        return 0
    except (AuditorError, KeyError, OSError, TypeError, ValueError) as error:
        print(f"history_auditor: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
