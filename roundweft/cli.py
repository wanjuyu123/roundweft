"""Command-line interface for local research audit records."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .agreement import AgreementError, compare_audits
from .blind import summarize_blind_reviews
from .calibration import (
    build_blind_dataset,
    build_calibrated_dataset,
    parse_blind_tsv,
    parse_calibration_tsv,
    write_calibration_tsv,
)
from .consistency import claim_change_warnings, warning_messages
from .evidence import build_evidence_manifest
from .experiments import ExperimentError, run_experiments
from .handoff import HandoffError, build_brief, run_audit
from .locators import VERIFIED
from .merge import MergeError, merge_audit
from .pack import PackError, pack_project
from .protocol import validate_protocol
from .repeat import RepeatError, run_repeat_audit
from .report import render_report
from .scaffold import build_initial_dataset
from .schema import validate_dataset
from .value_checks import ValueCheckError, build_value_report


def _load(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError("top-level JSON value must be an object")
    return data


def _load_round_evidence(path: str | None) -> dict[str, Any] | None:
    if path is None:
        return None
    return _load(path)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _print_validation_errors(prefix: str, errors: list[str]) -> None:
    print(prefix, file=sys.stderr)
    for error in errors:
        print(f"- {error}", file=sys.stderr)


def _print_locator_summary(summary: dict[str, Any]) -> None:
    print(
        "Evidence locators: "
        f"{summary['total']} total, "
        f"{summary['verified']} verified, "
        f"{summary['partial']} partial, "
        f"{summary['whole_file']} whole_file, "
        f"{summary['unparsed']} unparsed, "
        f"{summary['failed']} failed"
    )


def _print_unverified_locators(manifest: dict[str, Any]) -> None:
    unverified = [
        entry
        for entry in manifest.get("locators", [])
        if entry.get("status") != VERIFIED
    ]
    print(
        f"Strict locator check failed: {len(unverified)} evidence "
        "reference(s) are not verified.",
        file=sys.stderr,
    )
    for entry in unverified:
        round_id = entry.get("round_id", "?")
        if entry.get("source") == "claim_change":
            where = f"round {round_id} claim change {entry.get('claim_id', '?')}"
        else:
            where = f"round {round_id}"
        print(
            f"- {where}: {entry.get('path', '?')} "
            f"[{entry.get('locator', '')}]: {entry.get('status')} - "
            f"{entry.get('reason', '')}",
            file=sys.stderr,
        )


def _format_optional(value: float | None, spec: str) -> str:
    return "n/a" if value is None else format(value, spec)


def _print_blind_summary(summary: dict[str, Any]) -> None:
    print(
        "Blind agreement: "
        f"{summary['total_reviews']} review(s) from "
        f"{summary['reviewer_count']} reviewer(s); "
        f"{summary['covered_rounds']}/{summary['round_count']} round(s) covered; "
        f"primary exact {_format_optional(summary['primary_match_rate'], '.1%')}, "
        f"effects exact {_format_optional(summary['effects_exact_rate'], '.1%')}, "
        f"threads exact {_format_optional(summary['threads_exact_rate'], '.1%')}, "
        "mean effects Jaccard "
        f"{_format_optional(summary['mean_effects_jaccard'], '.2f')}, "
        "mean threads Jaccard "
        f"{_format_optional(summary['mean_threads_jaccard'], '.2f')}"
    )


def _print_value_report(report: dict[str, Any]) -> None:
    checks = report.get("checks", [])
    summary = report.get("summary", {})
    if not checks:
        print("L3 value checks: none declared.")
        return
    group_statuses = [check.get("status") for check in checks]
    groups = {
        status: group_statuses.count(status)
        for status in ("verified", "failed", "ambiguous", "unsupported")
    }
    print(
        f"L3 value checks: {len(checks)} group(s) "
        f"({groups['verified']} verified, {groups['failed']} failed, "
        f"{groups['ambiguous']} ambiguous, {groups['unsupported']} unsupported); "
        f"{summary.get('assertions', 0)} assertion(s): "
        f"{summary.get('verified', 0)} verified, {summary.get('failed', 0)} failed, "
        f"{summary.get('ambiguous', 0)} ambiguous, "
        f"{summary.get('unsupported', 0)} unsupported."
    )
    for check in checks:
        if check.get("status") == "verified":
            continue
        print(
            f"- round {check.get('round_id', '?')} {check.get('id', '?')}: "
            f"{check.get('status')} - {check.get('statement', '')}"
        )
        for assertion in check.get("assertions", []):
            if assertion.get("status") == "verified":
                continue
            print(
                f"  {assertion.get('path', '?')} [{assertion.get('locator', '')}] "
                f"{assertion.get('field') or 'value'}: {assertion.get('status')} - "
                f"{assertion.get('reason', '')}"
            )


def _print_verification_summary(state: dict[str, Any]) -> None:
    l2 = state.get("l2", {}) or {}
    l3 = state.get("l3", {}) or {}
    coverage = state.get("l3_coverage") or l3.get("coverage") or {}
    print(
        f"Verification: {state.get('status', 'unknown')}; "
        f"L2 locators {l2.get('verified', 0)}/{l2.get('total', 0)} verified; "
        f"L3 groups {l3.get('passed_groups', 0)}/{l3.get('groups', 0)} passed; "
        f"L3 round coverage {coverage.get('covered_rounds', 0)}/"
        f"{coverage.get('total_rounds', 0)}; "
        f"re-audit needed: {'yes' if state.get('needs_reaudit') else 'no'}"
    )
    for failure in state.get("failures", [])[:10]:
        if not isinstance(failure, dict):
            continue
        text = (
            failure.get("message")
            or failure.get("detail")
            or failure.get("reason")
            or failure.get("statement")
        )
        if text:
            print(f"- {text}")
    round_evidence = state.get("round_evidence") or {}
    rounds = (
        round_evidence.get("rounds")
        if isinstance(round_evidence, dict)
        else {}
    ) or {}
    for round_id in state.get("historical_unavailable_round_ids") or []:
        entry = rounds.get(round_id) if isinstance(rounds, dict) else None
        reason = entry.get("reason") if isinstance(entry, dict) else None
        print(
            f"- historical evidence unavailable for round {round_id}: "
            f"{reason or 'not materialised'}; current snapshot was not used as "
            "a historical substitute"
        )
    fallback = state.get("current_snapshot_fallback_round_ids") or []
    if fallback:
        print(
            "- current-snapshot fallback (no Git-bound historical version) for "
            "round(s) " + ", ".join(str(item) for item in fallback)
        )


def _format_bytes(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{value} B"


def _print_snapshot_scope(scope: dict[str, Any]) -> None:
    print(
        f"Snapshot scope (preflight): {scope.get('total_files', 0)} file(s), "
        f"{_format_bytes(int(scope.get('total_bytes', 0)))}."
    )
    material_scope = scope.get("material_scope")
    if isinstance(material_scope, dict):
        profile_used = material_scope.get("profile_used")
        profile_requested = material_scope.get("profile_requested")
        print(
            f"  Material profile: {profile_used} (requested {profile_requested}). "
            f"{material_scope.get('reason', '')}"
        )
        print(
            "  Candidate material: "
            f"{material_scope.get('candidate_files', 0)} file(s), "
            f"{_format_bytes(int(material_scope.get('candidate_bytes', 0)))}; "
            "selected for snapshot: "
            f"{material_scope.get('selected_files', 0)} file(s), "
            f"{_format_bytes(int(material_scope.get('selected_bytes', 0)))}."
        )
        indexed_count = int(material_scope.get("indexed_count", 0) or 0)
        if indexed_count:
            print(
                "  Indexed-only: "
                f"{indexed_count} file(s), "
                f"{_format_bytes(int(material_scope.get('indexed_bytes', 0)))}; "
                "contents are not read, copied, or sent to the agent."
            )
            categories = material_scope.get("indexed_by_category") or {}
            if not categories and isinstance(material_scope.get("category_counts"), dict):
                categories = {
                    name: {
                        "count": info.get("indexed_count", 0),
                        "bytes": info.get("indexed_bytes", 0),
                    }
                    for name, info in material_scope["category_counts"].items()
                    if isinstance(info, dict) and info.get("indexed_count")
                }
            if isinstance(categories, dict) and categories:
                parts = [
                    f"{name} ({info.get('count', 0)} files, "
                    f"{_format_bytes(int(info.get('bytes', 0)))})"
                    for name, info in sorted(
                        categories.items(),
                        key=lambda item: -int((item[1] or {}).get("bytes", 0)),
                    )[:8]
                    if isinstance(info, dict)
                ]
                if parts:
                    print("  Indexed-only categories: " + "; ".join(parts) + ".")
            preview = material_scope.get("indexed_preview") or []
            if not preview and isinstance(material_scope.get("indexed_files"), list):
                preview = material_scope["indexed_files"][:6]
            if isinstance(preview, list) and preview:
                names = [
                    str(item.get("path", "?"))
                    for item in preview[:6]
                    if isinstance(item, dict)
                ]
                print("  Index-only examples: " + ", ".join(names) + " ...")
            print(
                "  Full index with per-file reasons: material_scope.indexed_files "
                "in the snapshot manifest after the run."
            )
        limits = material_scope.get("limits") or {}
        if isinstance(limits, dict) and profile_used == "research":
            print(
                "  Research limits: "
                f"per-file {_format_bytes(int(limits.get('max_file_bytes') or 0))}, "
                f"budget {_format_bytes(int(limits.get('budget_bytes') or 0))}."
            )
        required_count = int(material_scope.get("required_count", 0) or 0)
        forced_count = int(material_scope.get("forced_count", 0) or 0)
        if required_count or forced_count:
            print(
                "  Forced selections: "
                f"{forced_count} explicit include file(s), "
                f"{required_count} required file(s) (round sources or prior evidence)."
            )
        if indexed_count:
            print(
                "  Snapshot data cost: up to "
                f"{_format_bytes(int(material_scope.get('selected_bytes', 0)))} "
                "before content dedup; unchanged objects may be reused across runs."
            )
    included = list(scope.get("included_files", []))
    if len(included) <= 40:
        print("  Included files: " + (", ".join(included) if included else "(none)"))
    else:
        groups = scope.get("top_level", [])
        parts = []
        for group in groups[:20]:
            name = str(group.get("name", "?"))
            suffix = "/" if group.get("kind") == "directory" else ""
            parts.append(
                f"{name}{suffix} ({group.get('files', 0)} files, "
                f"{_format_bytes(int(group.get('bytes', 0)))})"
            )
        if len(groups) > 20:
            parts.append(f"... and {len(groups) - 20} more top-level groups")
        print("  Included scope: " + ("; ".join(parts) if parts else "(none)"))
        print("  Full file list is recorded in the snapshot manifest after the run.")
    excluded = list(scope.get("excluded_sensitive", []))
    if excluded:
        shown = ", ".join(excluded[:30])
        more = f" ... and {len(excluded) - 30} more" if len(excluded) > 30 else ""
        print(f"  Excluded sensitive files ({len(excluded)}): {shown}{more}")
    advisories = list(scope.get("advisories", []))
    if advisories:
        print(
            f"  Sensitive research-material advisories ({len(advisories)} included):"
        )
        for item in advisories[:30]:
            keywords = ", ".join(item.get("keywords", []))
            print(f"    - {item.get('path', '?')} [{keywords}]")
        if len(advisories) > 30:
            print(f"    ... and {len(advisories) - 30} more")
        print(
            "    These files remain in the snapshot. Review them or add --exclude "
            "before sending to an external agent."
        )


def _print_storage_usage(result: dict[str, Any]) -> None:
    summary = result.get("summary") or {}
    hardlink = result.get("hardlink") or {}
    dedup = result.get("dedup") or {}
    retention = result.get("retention") or {}
    print(f"Storage state: {result.get('state_dir')}")
    if not result.get("state_exists"):
        print("  No monitoring state found; nothing has been monitored yet.")
        print("  Hardlink probe: " + ("supported" if hardlink.get("supported") else "not supported")
              + (f" ({hardlink.get('reason')})" if hardlink.get("reason") else ""))
        return
    print(
        f"  Runs: {summary.get('runs', 0)}; snapshots retained "
        f"{summary.get('snapshots_retained', 0)}, pruned metadata-only "
        f"{summary.get('snapshots_pruned', 0)}, missing "
        f"{summary.get('snapshots_missing', 0)}."
    )
    print(
        "  Snapshot files: "
        f"{summary.get('snapshot_files', 0)} "
        f"({_format_bytes(int(summary.get('logical_snapshot_bytes', 0)))} logical)."
    )
    orphan_objects = summary.get("orphan_objects")
    orphan_bytes = summary.get("orphan_bytes")
    print(
        "  Object store: "
        f"{summary.get('objects', 0)} object(s), "
        f"{_format_bytes(int(summary.get('object_bytes', 0)))}; "
        "orphan objects: "
        + ("unknown" if orphan_objects is None else str(orphan_objects))
        + (" / " + _format_bytes(int(orphan_bytes)) if isinstance(orphan_bytes, int) else "")
        + "."
    )
    print(
        "  Actual state footprint: "
        f"{_format_bytes(int(summary.get('unique_disk_bytes', 0)))} unique bytes "
        "(hardlinked content counted once)."
    )
    print(
        "  Snapshot dedup: "
        f"{dedup.get('retained_files_linked_total', 0)} linked, "
        f"{dedup.get('retained_files_copied_total', 0)} copied; "
        f"hardlink probe {'supported' if hardlink.get('supported') else 'not supported'}"
        + (f" ({hardlink.get('reason')})" if hardlink.get("reason") else "")
        + "."
    )
    if dedup.get("fallback"):
        reasons = dedup.get("fallback_reasons") or []
        print(
            "  Hardlink fallback observed in "
            f"{dedup.get('fallback_run_count', 0)} run(s)"
            + (": " + "; ".join(str(item) for item in reasons[:3]) if reasons else "")
            + "; those snapshot files were copied."
        )
    estimated = summary.get("estimated_next_run_bytes")
    if isinstance(estimated, int):
        print(
            "  Estimated additional bytes on an unchanged next run: "
            f"{_format_bytes(estimated)}."
        )
    print(
        f"  Retention: keep_last={retention.get('keep_last', 'n/a')}, "
        f"pruned runs: {len(retention.get('pruned_run_ids', []) or [])}."
    )
    for warning in result.get("warnings", []):
        print(f"  Warning: {warning}")
    for error in result.get("errors", []):
        print(f"  Error: {error}")


def _print_storage_verify(result: dict[str, Any]) -> None:
    summary = result.get("summary") or {}
    print("Storage verification: " + ("OK" if result.get("ok") else "FAILED"))
    print(
        f"  Retained snapshots verified: {summary.get('snapshots_retained', 0)}; "
        f"pruned metadata-only: {summary.get('snapshots_pruned_metadata_only', 0)}; "
        f"corrupt snapshots: {summary.get('snapshots_corrupt', 0)}."
    )
    print(
        f"  Audits: {summary.get('audits_valid', 0)} valid of "
        f"{summary.get('audits_checked', 0)} checked; "
        f"evidence paths checked: {summary.get('evidence_paths_checked', 0)}, "
        f"missing: {summary.get('missing_evidence_paths', 0)}."
    )
    print(
        f"  Artifacts missing/invalid: {summary.get('artifacts_missing', 0)} / "
        f"{summary.get('artifacts_invalid', 0)}."
    )
    for warning in result.get("warnings", []):
        print(f"  Warning: {warning}")
    for error in result.get("errors", []):
        print(f"  Error: {error}")


def _print_storage_gc(result: dict[str, Any]) -> None:
    summary = result.get("summary") or {}
    mode = "applied" if result.get("applied") else "plan only (dry-run)"
    print(f"Object garbage collection: {mode}")
    print(
        f"  Referenced objects: {summary.get('referenced_objects', 0)}; "
        f"orphan objects: {summary.get('orphan_objects')}; "
        f"orphan bytes: "
        + (
            "unknown"
            if summary.get("orphan_bytes") is None
            else _format_bytes(int(summary.get("orphan_bytes", 0)))
        )
        + "."
    )
    if result.get("applied"):
        print(
            f"  Deleted: {summary.get('deleted_objects', 0)} object(s), "
            f"freed {_format_bytes(int(summary.get('freed_bytes', 0)))}."
        )
    else:
        print(
            "  Add --apply to delete only unreferenced objects under "
            "<state>/objects; snapshot files and manifests are never deleted."
        )
    for error in result.get("errors", []):
        print(f"  Error: {error}")


def _print_storage_prune(result: dict[str, Any]) -> None:
    summary = result.get("summary") or {}
    mode = "applied" if result.get("applied") else "plan only (dry-run)"
    print(f"Snapshot retention: {mode}")
    print(
        f"  keep_last={result.get('keep_last')}; protected runs: "
        f"{summary.get('protected', 0)}; candidates: {summary.get('candidate', 0)}; "
        f"newly pruned: {summary.get('pruned', 0)}; already pruned: "
        f"{summary.get('already_pruned', 0)}."
    )
    print(
        f"  Freed logical bytes: "
        f"{_format_bytes(int(result.get('freed_bytes', 0)))}; run object GC "
        "after pruning to reclaim hardlinked object space."
    )
    if not result.get("applied"):
        print(
            "  Add --apply to remove snapshot/files for runs older than the retained "
            "set; audit.json, evidence.json, values.json, report.html, run.json and "
            "snapshot/pack.json remain."
        )
    for warning in result.get("warnings", []):
        print(f"  Warning: {warning}")
    for error in result.get("errors", []):
        print(f"  Error: {error}")


def _print_agreement_report(report: dict[str, Any]) -> None:
    summary = report.get("summary", {})
    counts = summary.get("unanimous_counts", {})
    rates = summary.get("unanimous_rates", {})
    round_count = report.get("round_count", 0)
    parts = []
    for key, label in (
        ("primary", "primary"),
        ("effects", "effects"),
        ("threads", "threads"),
        ("claim_changes", "claim changes"),
        ("evidence", "evidence"),
    ):
        if key not in counts:
            continue
        rate = rates.get(key)
        rate_text = "n/a" if rate is None else f"{rate:.0%}"
        parts.append(f"{label} {counts[key]}/{round_count} ({rate_text})")
    print(
        f"Agreement: {report.get('run_count', 0)} run(s), "
        f"{round_count} round(s); unanimous rounds: " + ", ".join(parts)
    )
    disagreement = report.get("disagreement_rounds", [])
    if disagreement:
        print("Disagreement rounds: " + ", ".join(str(item) for item in disagreement))
    else:
        print("No round-level disagreement on the compared fields.")


def _same_path(first: str | Path, second: str | Path) -> bool:
    return Path(first).resolve() == Path(second).resolve()


def _refuse_existing_output(path: Path, label: str = "output") -> bool:
    if path.exists():
        print(
            f"Refusing to overwrite existing {label}: {path}. "
            "Use a new path to preserve the earlier record.",
            file=sys.stderr,
        )
        return True
    return False


def _load_valid(path: str | Path) -> tuple[dict[str, Any] | None, int]:
    try:
        data = _load(path)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Could not read audit record: {error}", file=sys.stderr)
        return None, 1
    errors = validate_dataset(data)
    if errors:
        _print_validation_errors("Invalid audit record:", errors)
        return None, 1
    return data, 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="roundweft",
        description=(
            "Create, snapshot, brief, audit, calibrate, and render research audit records."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_parser = subparsers.add_parser("validate", help="validate one JSON audit record")
    validate_parser.add_argument("input", help="path to audit JSON")
    validate_parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="exit 1 when advisory claim-direction warnings are present",
    )

    init_parser = subparsers.add_parser(
        "init", help="create an empty audit draft with a declared envelope"
    )
    init_parser.add_argument("directory", help="directory that will contain audit.json")
    init_parser.add_argument("--project-id", required=True, help="stable project identifier")
    init_parser.add_argument("--title", required=True, help="project title")
    init_parser.add_argument(
        "--round-id",
        action="append",
        default=None,
        help="declare a planned round id; repeat for each round",
    )
    init_parser.add_argument(
        "--rounds-file",
        default=None,
        help="JSON list of round-source hints: [{id, paths, note?}, ...]",
    )
    init_parser.add_argument(
        "--goals-file",
        default=None,
        help="JSON list of goal records (ultimate/stage, existing/pending)",
    )
    init_parser.add_argument("--envelope-id", default="env-1", help="envelope identifier")
    init_parser.add_argument(
        "--envelope-name",
        default=None,
        help="human-readable envelope name (defaults to the project title)",
    )
    init_parser.add_argument(
        "--extends-future",
        action="store_true",
        help="allow the envelope to be extended with later rounds",
    )
    init_parser.add_argument(
        "--protocol",
        default=None,
        help="path to a protocol JSON file to embed (default: built-in protocol)",
    )

    brief_parser = subparsers.add_parser(
        "brief", help="write an auditor handoff packet for a draft and snapshot"
    )
    brief_parser.add_argument("base", help="path to the unlabeled draft JSON")
    brief_parser.add_argument("--snapshot", required=True, help="path to a packed snapshot")
    brief_parser.add_argument("--out", required=True, help="new or empty packet directory")

    run_parser = subparsers.add_parser(
        "run-audit",
        help="run a user-supplied external auditor and import its validated record",
    )
    run_parser.add_argument("base", help="path to the unlabeled draft JSON")
    run_parser.add_argument("--snapshot", required=True, help="path to a packed snapshot")
    run_parser.add_argument("--out", required=True, help="new merged audit JSON path")
    run_parser.add_argument(
        "--workdir",
        default=None,
        help="optional new or empty task directory to keep after the run",
    )
    run_parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="runner timeout in seconds (default: 1800)",
    )
    run_parser.add_argument(
        "--runner",
        nargs=argparse.REMAINDER,
        default=None,
        help=(
            "external command to run; must be last. Mutually exclusive with "
            "--agent. Arguments may contain "
            "{task}, {request}, {base}, {manifest}, {snapshot}, {output}, or {workdir}."
        ),
    )
    run_parser.add_argument(
        "--agent",
        default=None,
        help=(
            "built-in agent adapter to run instead of --runner "
            "(see `roundweft agents`)"
        ),
    )

    pack_parser = subparsers.add_parser(
        "pack", help="snapshot a research project and/or write its file manifest"
    )
    pack_parser.add_argument("project_root", help="research project directory to read")
    pack_parser.add_argument("--out", required=True, help="new or empty output directory")
    pack_parser.add_argument(
        "--include",
        action="append",
        default=[],
        help="glob pattern to include (repeatable; default: all non-excluded files)",
    )
    pack_parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="extra glob pattern to exclude (repeatable); exclusions win",
    )
    pack_parser.add_argument(
        "--manifest-only",
        action="store_true",
        help="write hashes and paths without copying file contents",
    )
    pack_parser.add_argument(
        "--scope-profile",
        choices=("auto", "full", "research"),
        default="auto",
        help=(
            "material scope: auto uses research for large projects; research "
            "indexes bulk data instead of copying it (default: auto)"
        ),
    )
    pack_parser.add_argument(
        "--scope-budget-mb",
        type=int,
        default=None,
        help="research-profile total selected-material budget in MiB (default: 256)",
    )
    pack_parser.add_argument(
        "--scope-max-file-mb",
        type=int,
        default=None,
        help="research-profile per-file size limit in MiB (default: 25)",
    )
    pack_parser.add_argument("--case-id", default=None, help="identifier for this snapshot")

    calibration_parser = subparsers.add_parser(
        "calibration",
        help="write a blank full calibration TSV, or a blind label sheet with --blind",
    )
    calibration_parser.add_argument("input", help="path to audit JSON")
    calibration_parser.add_argument("--out", required=True, help="output TSV path")
    calibration_parser.add_argument(
        "--blind",
        action="store_true",
        help=(
            "write the blind first-pass label sheet: round ids, researcher-declared "
            "round sources, and shared thread/effect vocabularies only; no AI labels, "
            "summaries, titles, or AI-selected evidence refs. Fill human_* columns "
            "and record with blind-review, not calibrate"
        ),
    )

    calibrate_parser = subparsers.add_parser(
        "calibrate",
        help="apply a filled full adjudication TSV without changing the input",
    )
    calibrate_parser.add_argument("input", help="path to audit JSON")
    calibrate_parser.add_argument("review", help="path to the filled TSV")
    calibrate_parser.add_argument("--out", required=True, help="new calibrated audit JSON path")
    calibrate_parser.add_argument("--reviewer", required=True, help="name of the calibrating reviewer")
    calibrate_parser.add_argument(
        "--reviewed-at",
        default=None,
        help="optional date or timestamp to record with every decision",
    )

    blind_review_parser = subparsers.add_parser(
        "blind-review",
        help=(
            "record independent human labels from a filled blind TSV without "
            "marking the record human_reviewed"
        ),
    )
    blind_review_parser.add_argument("input", help="path to audit JSON")
    blind_review_parser.add_argument("review", help="path to the filled blind TSV")
    blind_review_parser.add_argument(
        "--out", required=True, help="new audit JSON path with blind reviews appended"
    )
    blind_review_parser.add_argument(
        "--reviewer", required=True, help="name of the independent human reviewer"
    )
    blind_review_parser.add_argument(
        "--reviewed-at",
        default=None,
        help="optional date or timestamp to record with every review",
    )

    import_parser = subparsers.add_parser(
        "import-audit",
        help="merge a validated independent audit into an unlabeled draft",
    )
    import_parser.add_argument("incoming", help="path to the independent audit JSON")
    import_parser.add_argument("--base", required=True, help="path to the unlabeled draft JSON")
    import_parser.add_argument("--out", required=True, help="new merged audit JSON path")

    render_parser = subparsers.add_parser("render", help="write the local HTML report")
    render_parser.add_argument("input", help="path to audit JSON")
    render_parser.add_argument("--out", required=True, help="output HTML path")
    render_parser.add_argument(
        "--project-root",
        default=None,
        help=(
            "verify cited files, locators, and declared L3 assertions against "
            "this project and include the results in the report"
        ),
    )
    render_parser.add_argument(
        "--round-evidence",
        default=None,
        help=(
            "path to a round-evidence index.json from a monitor run; verify each "
            "round against its own historical view instead of the current tree"
        ),
    )

    agents_parser = subparsers.add_parser(
        "agents", help="list built-in external agent adapters and whether they are installed"
    )
    agents_parser.set_defaults(command="agents")

    monitor_parser = subparsers.add_parser(
        "monitor",
        help=(
            "infer rounds, audit a research folder with an external agent, verify "
            "evidence, and write a report; rerun to pick up new rounds"
        ),
    )
    monitor_parser.add_argument("project_root", help="research project directory to monitor")
    monitor_parser.add_argument(
        "--state-dir",
        default=None,
        help="local monitoring state directory (default: <project>/.roundweft)",
    )
    monitor_parser.add_argument(
        "--agent",
        default=None,
        help="built-in agent adapter to use (see `roundweft agents`)",
    )
    monitor_parser.add_argument(
        "--runner",
        nargs=argparse.REMAINDER,
        default=None,
        help=(
            "custom external auditor command; must be last. Mutually exclusive "
            "with --agent."
        ),
    )
    monitor_parser.add_argument(
        "--rounds-file",
        default=None,
        help="optional explicit round declarations; overrides automatic inference",
    )
    monitor_parser.add_argument(
        "--round-strategy",
        choices=("auto", "git", "round-paths", "dated-workdirs", "mtime"),
        default="auto",
        help=(
            "boundary inference strategy (default: auto: declared, git history, "
            "round-named paths, date-stamped work directories, then modification dates)"
        ),
    )
    monitor_parser.add_argument(
        "--max-rounds",
        type=int,
        default=200,
        help=(
            "maximum inferred rounds; auto falls back to explicit round paths if "
            "Git history exceeds this (default: 200)"
        ),
    )
    monitor_parser.add_argument(
        "--accept-inferred",
        action="store_true",
        help="accept low-confidence inferred round boundaries instead of asking for confirmation",
    )
    monitor_parser.add_argument(
        "--title",
        default=None,
        help="project title for the first run (default: inferred from the folder)",
    )
    monitor_parser.add_argument(
        "--table-key",
        action="append",
        default=[],
        metavar="[PATH=]COL[,COL...]",
        help=(
            "Basic mode: declared row key for result tables (repeatable). Use "
            "PATH=col1,col2 for one table or col1,col2 for any table containing "
            "those columns; keys must be unique and non-empty"
        ),
    )
    monitor_parser.add_argument(
        "--goals-file",
        default=None,
        help=(
            "JSON list of researcher-owned goals (ultimate/stage, existing/pending); "
            "omit on later runs to keep the prior goals"
        ),
    )
    monitor_parser.add_argument(
        "--include",
        action="append",
        default=[],
        help="glob pattern to include in snapshots (repeatable)",
    )
    monitor_parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="extra glob pattern to exclude from snapshots (repeatable)",
    )
    monitor_parser.add_argument(
        "--no-dedup",
        action="store_true",
        help=(
            "copy every snapshot file instead of sharing unchanged content "
            "through the state object store"
        ),
    )
    monitor_parser.add_argument(
        "--scope-profile",
        choices=("auto", "full", "research"),
        default="auto",
        help=(
            "material scope: auto copies small projects fully and uses the "
            "research profile for large projects; research copies notes, code, "
            "result tables and small figures, and index-only records bulk data"
        ),
    )
    monitor_parser.add_argument(
        "--scope-budget-mb",
        type=int,
        default=None,
        help="research-profile total selected-material budget in MiB (default: 256)",
    )
    monitor_parser.add_argument(
        "--scope-max-file-mb",
        type=int,
        default=None,
        help="research-profile per-file size limit in MiB (default: 25)",
    )
    monitor_parser.add_argument(
        "--strict-impact",
        action="store_true",
        help=(
            "re-audit on any changed snapshot file, including unmonitored "
            "documentation or line-ending-only changes"
        ),
    )
    monitor_parser.add_argument(
        "--verify-history",
        action="store_true",
        help=(
            "verify all retained historical snapshots, audits and evidence paths "
            "before this run; stop on corruption"
        ),
    )
    monitor_parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="timeout per audit in seconds (default: 1800)",
    )
    monitor_parser.add_argument(
        "--check-only",
        action="store_true",
        help=(
            "do not run the agent; re-verify the current snapshot against the "
            "last audit and regenerate the report"
        ),
    )
    monitor_parser.add_argument(
        "--force",
        action="store_true",
        help="re-run the agent even when no files or rounds changed",
    )
    monitor_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show inferred rounds and exit without writing state or calling an agent",
    )
    monitor_parser.add_argument(
        "--language", choices=("en", "zh"), default=None,
        help="Basic HTML report language: en (English) or zh (Chinese, default)",
    )
    monitor_parser.add_argument(
        "--basic",
        action="store_true",
        help=(
            "Basic mode: model-free mechanical observation report from Git history "
            "and current files; no agent, API, or prior audit is required"
        ),
    )
    monitor_parser.add_argument(
        "--reaudit-risky-docs",
        action="store_true",
        help=(
            "when unmapped documentation changed with high-impact review terms, "
            "re-audit with the model instead of only warning"
        ),
    )
    monitor_parser.add_argument(
        "--allow-historical-model-access",
        action="store_true",
        default=None,
        help=(
            "allow the external auditor to read original historical Git content "
            "materialised as round evidence (default: deny unless "
            "ROUNDWEFT_ALLOW_HISTORICAL_MODEL_ACCESS is 1/true/yes). Reuse, "
            "--check-only, --basic and --dry-run never need it; local historical "
            "L2/L3 verification stays on either way"
        ),
    )
    monitor_parser.add_argument(
        "--allow-sensitive-history",
        action="store_true",
        default=None,
        help=(
            "with --allow-historical-model-access, also allow sending historical "
            "files flagged by the sensitive-content scan (default: deny unless "
            "ROUNDWEFT_ALLOW_SENSITIVE_HISTORY is 1/true/yes). Has no effect "
            "without general historical model access"
        ),
    )

    storage_parser = subparsers.add_parser(
        "storage",
        help=(
            "inspect storage cost, verify historical snapshots, collect orphan "
            "objects, or prune old snapshot files"
        ),
    )
    storage_parser.add_argument("project_root", help="research project directory")
    storage_parser.add_argument(
        "--state-dir",
        default=None,
        help="monitoring state directory (default: <project>/.roundweft)",
    )
    storage_parser.add_argument(
        "--verify",
        action="store_true",
        help="verify retained snapshots, audits and evidence paths",
    )
    storage_parser.add_argument(
        "--gc",
        action="store_true",
        help="plan or apply collection of unreferenced object-store files",
    )
    storage_parser.add_argument(
        "--prune-keep",
        type=int,
        default=None,
        metavar="N",
        help=(
            "plan or apply snapshot pruning: keep snapshots for the last N runs, "
            "the latest run and the last audit run"
        ),
    )
    storage_parser.add_argument(
        "--apply",
        action="store_true",
        help="apply --gc or --prune-keep changes (without it, only a plan is printed)",
    )
    storage_parser.add_argument(
        "--json",
        action="store_true",
        help="print the machine-readable JSON result",
    )

    evidence_parser = subparsers.add_parser(
        "evidence",
        help="check cited files and locators and write a SHA-256 evidence manifest",
    )
    evidence_parser.add_argument("input", help="path to audit JSON")
    evidence_parser.add_argument(
        "--project-root", required=True, help="root containing the cited research files"
    )
    evidence_parser.add_argument("--out", required=True, help="output manifest JSON path")
    evidence_parser.add_argument(
        "--round-evidence",
        default=None,
        help=(
            "path to a round-evidence index.json from a monitor run; check each "
            "round against its own historical view"
        ),
    )
    evidence_parser.add_argument(
        "--strict-locators",
        action="store_true",
        help=(
            "fail unless every evidence reference resolves to a verified "
            "locator (the manifest is still written)"
        ),
    )

    values_parser = subparsers.add_parser(
        "values", help="verify explicit L3 numeric assertions against cited data"
    )
    values_parser.add_argument("input", help="path to audit JSON")
    values_parser.add_argument(
        "--project-root", required=True, help="root containing the cited research files"
    )
    values_parser.add_argument("--out", required=True, help="output report JSON path")
    values_parser.add_argument(
        "--round-evidence",
        default=None,
        help=(
            "path to a round-evidence index.json from a monitor run; check each "
            "round's numeric assertions against its own historical view"
        ),
    )

    compare_parser = subparsers.add_parser(
        "compare-audits",
        help="compare two or more audits of the same envelope without majority voting",
    )
    compare_parser.add_argument("inputs", nargs="+", help="two or more audit JSON files")
    compare_parser.add_argument("--out", required=True, help="output agreement report JSON path")

    repeat_parser = subparsers.add_parser(
        "repeat-audit",
        help="run an external auditor several times on one snapshot and report agreement",
    )
    repeat_parser.add_argument("base", help="path to the unlabeled audit draft")
    repeat_parser.add_argument("--snapshot", required=True, help="path to the packed snapshot")
    repeat_parser.add_argument(
        "--runs", type=int, default=3, help="number of independent runs (at least 2; default: 3)"
    )
    repeat_parser.add_argument(
        "--out-dir", required=True, help="new or empty directory for runs and agreement report"
    )
    repeat_parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="timeout per run in seconds (default: 1800)",
    )
    repeat_parser.add_argument(
        "--runner",
        nargs=argparse.REMAINDER,
        required=True,
        help=(
            "external auditor command to run for every audit; must be last. "
            "Arguments may contain {task}, {request}, {base}, {manifest}, "
            "{snapshot}, {output}, or {workdir}."
        ),
    )

    experiments_parser = subparsers.add_parser(
        "experiments",
        help=(
            "apply controlled perturbations to isolated copies and evaluate "
            "declared invariants on external-auditor results"
        ),
    )
    experiments_parser.add_argument("base", help="path to the unlabeled audit draft")
    experiments_parser.add_argument(
        "--project-root", required=True, help="research project directory to copy and perturb"
    )
    experiments_parser.add_argument(
        "--suite", required=True, help="path to a JSON control-experiment suite"
    )
    experiments_parser.add_argument(
        "--out-dir", required=True, help="new or empty directory for cases and report"
    )
    experiments_parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="timeout per audit in seconds (default: 1800)",
    )
    experiments_parser.add_argument(
        "--baseline-audit",
        default=None,
        help="optional existing baseline audit JSON; otherwise the runner audits an unperturbed copy",
    )
    experiments_parser.add_argument(
        "--runner",
        nargs=argparse.REMAINDER,
        required=True,
        help=(
            "external auditor command used for baseline and every case; must be last. "
            "Arguments may contain {task}, {request}, {base}, {manifest}, "
            "{snapshot}, {output}, or {workdir}."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "init":
        if args.round_id and args.rounds_file:
            print(
                "Use either --round-id or --rounds-file, not both.",
                file=sys.stderr,
            )
            return 1
        protocol: dict[str, Any] | None = None
        if args.protocol:
            try:
                protocol = _load(args.protocol)
            except (OSError, ValueError, json.JSONDecodeError) as error:
                print(f"Could not read protocol: {error}", file=sys.stderr)
                return 1
            protocol_errors = validate_protocol(protocol)
            if protocol_errors:
                _print_validation_errors("Invalid protocol:", protocol_errors)
                return 1
        round_sources = None
        if args.rounds_file:
            try:
                round_sources = json.loads(
                    Path(args.rounds_file).read_text(encoding="utf-8")
                )
            except (OSError, ValueError, json.JSONDecodeError) as error:
                print(f"Could not read round sources: {error}", file=sys.stderr)
                return 1
            if not isinstance(round_sources, list):
                print("Round sources file must contain a JSON list.", file=sys.stderr)
                return 1
        goals = None
        if args.goals_file:
            try:
                goals = json.loads(Path(args.goals_file).read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError) as error:
                print(f"Could not read goals: {error}", file=sys.stderr)
                return 1
            if not isinstance(goals, list):
                print("Goals file must contain a JSON list.", file=sys.stderr)
                return 1
        try:
            data = build_initial_dataset(
                project_id=args.project_id,
                title=args.title,
                round_ids=args.round_id,
                envelope_id=args.envelope_id,
                envelope_name=args.envelope_name,
                extends_future=args.extends_future,
                protocol=protocol,
                round_sources=round_sources,
                goals=goals,
            )
        except ValueError as error:
            print(f"Invalid draft arguments: {error}", file=sys.stderr)
            return 1
        output = Path(args.directory) / "audit.json"
        if _refuse_existing_output(output, "audit draft"):
            return 1
        output.parent.mkdir(parents=True, exist_ok=True)
        _write_json(output, data)
        print(f"Initialized audit draft at {output}")
        return 0

    if args.command in ("brief", "run-audit"):
        data, exit_code = _load_valid(args.base)
        if data is None:
            return exit_code
        if args.command == "brief":
            if _same_path(args.base, args.out):
                print("Refusing to overwrite the draft with a brief.", file=sys.stderr)
                return 1
            try:
                build_brief(data, args.snapshot, args.out)
            except (HandoffError, OSError) as error:
                print(f"Could not build auditor brief: {error}", file=sys.stderr)
                return 1
            print(f"Wrote auditor brief to {args.out}")
            return 0

        output = Path(args.out)
        if _refuse_existing_output(output, "merged audit"):
            return 1
        if _same_path(args.base, output) or _same_path(args.snapshot, output):
            print("Refusing to overwrite an input with the merged audit.", file=sys.stderr)
            return 1
        if args.agent and args.runner:
            print("Use either --agent or --runner, not both.", file=sys.stderr)
            return 1
        runner = args.runner
        if args.agent:
            try:
                from .adapters import adapter_command

                runner = adapter_command(args.agent)
            except ValueError as error:
                print(f"Unknown agent adapter: {error}", file=sys.stderr)
                return 1
        if not runner:
            print(
                "An external auditor is required: pass --agent <name> "
                "(see `roundweft agents`) or --runner <command...>.",
                file=sys.stderr,
            )
            return 1
        try:
            merged = run_audit(
                data,
                args.snapshot,
                output,
                runner=runner,
                timeout=args.timeout,
                workdir=args.workdir,
            )
        except (HandoffError, OSError) as error:
            print(f"External audit failed: {error}", file=sys.stderr)
            if args.workdir:
                print(f"Task workdir was kept at {args.workdir}", file=sys.stderr)
            return 1
        print(
            f"Imported {len(merged['rounds'])} audited round(s) from the external runner; "
            f"review status is {merged['review']['status']}; wrote {output}"
        )
        if args.workdir:
            print(f"Task workdir kept at {args.workdir}")
        return 0

    if args.command == "pack":
        if args.scope_budget_mb is not None and args.scope_budget_mb <= 0:
            print("--scope-budget-mb must be positive.", file=sys.stderr)
            return 1
        if args.scope_max_file_mb is not None and args.scope_max_file_mb <= 0:
            print("--scope-max-file-mb must be positive.", file=sys.stderr)
            return 1
        try:
            manifest = pack_project(
                args.project_root,
                args.out,
                include=args.include,
                exclude=args.exclude,
                manifest_only=args.manifest_only,
                case_id=args.case_id,
                profile=args.scope_profile,
                max_file_bytes=(
                    args.scope_max_file_mb * 1024 * 1024
                    if args.scope_max_file_mb is not None
                    else None
                ),
                budget_bytes=(
                    args.scope_budget_mb * 1024 * 1024
                    if args.scope_budget_mb is not None
                    else None
                ),
            )
        except PackError as error:
            print(f"Pack failed: {error}", file=sys.stderr)
            return 1
        print(
            f"Packed {manifest['file_count']} files ({manifest['total_bytes']} bytes) "
            f"to {args.out}"
        )
        scope = manifest.get("material_scope")
        if isinstance(scope, dict):
            print(
                f"Material scope: {scope.get('profile_used')} "
                f"(requested {scope.get('profile_requested')}); candidate "
                f"{scope.get('candidate_files', 0)} file(s), indexed-only "
                f"{scope.get('indexed_count', 0)} file(s)."
            )
        return 0

    if args.command in (
        "validate",
        "calibration",
        "render",
        "evidence",
        "values",
        "calibrate",
        "blind-review",
    ):
        data, exit_code = _load_valid(args.input)
        if data is None:
            return exit_code

        if args.command == "validate":
            print(f"OK: {len(data['rounds'])} rounds")
            warnings = claim_change_warnings(data)
            if warnings:
                print(
                    f"Advisory claim-change warnings: {len(warnings)} "
                    "(record is still valid)"
                )
                for line in warning_messages(warnings):
                    print(f"- {line}")
                if args.strict_warnings:
                    return 1
            return 0

        if args.command == "calibration":
            output = Path(args.out)
            if _same_path(args.input, output):
                print("Refusing to overwrite the audit record with a TSV.", file=sys.stderr)
                return 1
            if args.blind and (
                data.get("calibrations")
                or data.get("review", {}).get("status") == "human_reviewed"
            ):
                print(
                    "Refusing to export a blind sheet from an adjudicated record; "
                    "blind labeling must be recorded before calibration decisions.",
                    file=sys.stderr,
                )
                return 1
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("w", encoding="utf-8", newline="") as stream:
                write_calibration_tsv(data, stream, blind=args.blind)
            if args.blind:
                print(
                    f"Wrote {len(data['rounds'])} blind review rows to {output}. "
                    "Fill human_primary_effect, human_effects, human_thread_ids, and "
                    "the required human_note for each round you label, then record "
                    "the sheet with `blind-review` (not `calibrate`)."
                )
            else:
                print(f"Wrote {len(data['rounds'])} calibration rows to {output}")
            return 0

        if args.command == "render":
            output = Path(args.out)
            if _same_path(args.input, output):
                print("Refusing to overwrite the audit record with a report.", file=sys.stderr)
                return 1
            verification = None
            verification_state = None
            if args.project_root:
                from .verification import run_verification, verification_status

                try:
                    round_evidence = _load_round_evidence(args.round_evidence)
                except (OSError, ValueError) as error:
                    print(
                        f"Could not read round evidence metadata: {error}",
                        file=sys.stderr,
                    )
                    return 1
                verification = run_verification(
                    data,
                    args.project_root,
                    checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    round_evidence=round_evidence,
                )
                verification_state = verification_status(data, verification)
            output.parent.mkdir(parents=True, exist_ok=True)
            if verification is None:
                report_html = render_report(data)
            else:
                report_html = render_report(data, verification=verification)
            output.write_text(report_html, encoding="utf-8")
            print(f"Wrote report to {output}")
            if verification_state is None:
                print(
                    "Verification not run. Pass --project-root to check current "
                    "evidence and L3 assertions in the report."
                )
            else:
                _print_verification_summary(verification_state)
                if verification_state.get("status") == "failed" or verification_state.get(
                    "needs_reaudit"
                ):
                    return 1
            return 0

        if args.command == "evidence":
            output = Path(args.out)
            if _same_path(args.input, output):
                print(
                    "Refusing to overwrite the audit record with an evidence manifest.",
                    file=sys.stderr,
                )
                return 1
            try:
                round_evidence = _load_round_evidence(args.round_evidence)
            except (OSError, ValueError) as error:
                print(
                    f"Could not read round evidence metadata: {error}",
                    file=sys.stderr,
                )
                return 1
            manifest, evidence_errors = build_evidence_manifest(
                data,
                args.project_root,
                round_evidence=round_evidence,
            )
            if evidence_errors:
                _print_validation_errors(
                    "Evidence files could not be verified:", evidence_errors
                )
                return 1
            output.parent.mkdir(parents=True, exist_ok=True)
            _write_json(output, manifest)
            summary = manifest["locator_summary"]
            print(
                f"Verified {len(manifest['files'])} evidence files; "
                f"wrote manifest to {output}"
            )
            _print_locator_summary(summary)
            if args.strict_locators and not summary["all_verified"]:
                _print_unverified_locators(manifest)
                return 1
            return 0

        if args.command == "values":
            output = Path(args.out)
            if _same_path(args.input, output):
                print(
                    "Refusing to overwrite the audit record with a value report.",
                    file=sys.stderr,
                )
                return 1
            try:
                round_evidence = _load_round_evidence(args.round_evidence)
                report = build_value_report(
                    data,
                    args.project_root,
                    round_evidence=round_evidence,
                )
            except (ValueCheckError, OSError, ValueError) as error:
                print(f"Could not verify L3 value checks: {error}", file=sys.stderr)
                return 1
            output.parent.mkdir(parents=True, exist_ok=True)
            _write_json(output, report)
            print(f"Wrote L3 value report to {output}")
            _print_value_report(report)
            return 0 if report["summary"]["all_verified"] else 1

        if args.command == "calibrate":
            output = Path(args.out)
            if _refuse_existing_output(output, "calibrated audit"):
                return 1
            if _same_path(args.review, output) or _same_path(args.input, output):
                print("Refusing to overwrite an input with the calibrated audit.", file=sys.stderr)
                return 1
            try:
                with Path(args.review).open(
                    "r", encoding="utf-8-sig", newline=""
                ) as stream:
                    entries = parse_calibration_tsv(
                        data,
                        stream,
                        reviewer=args.reviewer,
                        reviewed_at=args.reviewed_at,
                    )
                calibrated = build_calibrated_dataset(data, entries)
            except (OSError, ValueError) as error:
                print(f"Could not calibrate audit record: {error}", file=sys.stderr)
                return 1
            errors = validate_dataset(calibrated)
            if errors:
                _print_validation_errors("Calibrated audit is invalid:", errors)
                return 1
            output.parent.mkdir(parents=True, exist_ok=True)
            _write_json(output, calibrated)
            print(
                f"Applied {len(entries)} calibration decision(s); "
                f"review status is {calibrated['review']['status']}; wrote {output}"
            )
            return 0

        if args.command == "blind-review":
            output = Path(args.out)
            if _same_path(args.review, output) or _same_path(args.input, output):
                print(
                    "Refusing to overwrite an input with the blind-reviewed audit.",
                    file=sys.stderr,
                )
                return 1
            if _refuse_existing_output(output, "blind-reviewed audit"):
                return 1
            try:
                with Path(args.review).open(
                    "r", encoding="utf-8-sig", newline=""
                ) as stream:
                    entries = parse_blind_tsv(
                        data,
                        stream,
                        reviewer=args.reviewer,
                        reviewed_at=args.reviewed_at,
                    )
                updated = build_blind_dataset(data, entries)
            except (OSError, ValueError) as error:
                print(f"Could not record blind review: {error}", file=sys.stderr)
                return 1
            errors = validate_dataset(updated)
            if errors:
                _print_validation_errors("Blind-reviewed audit is invalid:", errors)
                return 1
            output.parent.mkdir(parents=True, exist_ok=True)
            _write_json(output, updated)
            print(
                f"Recorded {len(entries)} blind review(s); "
                f"review status is {updated['review']['status']}; wrote {output}"
            )
            _print_blind_summary(summarize_blind_reviews(updated))
            return 0

    if args.command == "agents":
        from .adapters import available_adapters

        adapters = available_adapters()
        if not adapters:
            print("No built-in agent adapters are registered.")
            return 0
        for name in sorted(adapters):
            info = adapters[name] if isinstance(adapters[name], dict) else {}
            label = info.get("label") or name
            installed = info.get("available")
            status = "available" if installed else "not found"
            print(f"{name}: {label} ({status})")
            if info.get("description"):
                print(f"  {info['description']}")
            if info.get("install_hint") and not installed:
                print(f"  {info['install_hint']}")
        return 0

    if args.command == "monitor":
        if args.language and not args.basic:
            print("--language requires --basic. No auditor was started.", file=sys.stderr)
            return 1
        if args.basic:
            incompatible = []
            for flag, enabled in (
                ("--agent", args.agent is not None),
                ("--runner", args.runner is not None),
                ("--check-only", args.check_only),
                ("--force", args.force),
                ("--dry-run", args.dry_run),
                ("--goals-file", args.goals_file is not None),
                ("--strict-impact", args.strict_impact),
                ("--verify-history", args.verify_history),
                ("--reaudit-risky-docs", args.reaudit_risky_docs),
                (
                    "--allow-historical-model-access",
                    args.allow_historical_model_access,
                ),
                ("--allow-sensitive-history", args.allow_sensitive_history),
                ("--include", bool(args.include)),
                ("--exclude", bool(args.exclude)),
                ("--no-dedup", args.no_dedup),
                ("--scope-profile", args.scope_profile != "auto"),
                ("--scope-budget-mb", args.scope_budget_mb is not None),
                ("--scope-max-file-mb", args.scope_max_file_mb is not None),
            ):
                if enabled:
                    incompatible.append(flag)
            if incompatible:
                print(
                    "Basic mode does not use semantic-audit or snapshot options: "
                    + ", ".join(incompatible)
                    + ". Run `roundweft monitor <project> --basic` with only "
                    "--rounds-file/--round-strategy/--max-rounds/--accept-inferred/"
                    "--table-key/--title/--state-dir.",
                    file=sys.stderr,
                )
                return 1
            if args.max_rounds <= 0:
                print("--max-rounds must be positive.", file=sys.stderr)
                return 1
            from .basic_mode import BasicModeError, run_basic
            from .discovery import DiscoveryError

            try:
                basic_options = {
                    "rounds_file": args.rounds_file,
                    "strategy": args.round_strategy,
                    "max_rounds": args.max_rounds,
                    "accept_inferred": args.accept_inferred,
                    "title": args.title,
                    "state_dir": args.state_dir,
                }
                if args.language:
                    basic_options["language"] = args.language
                if args.table_key:
                    basic_options["table_keys"] = args.table_key
                result = run_basic(args.project_root, **basic_options)
            except (BasicModeError, DiscoveryError, OSError, ValueError) as error:
                print(f"Basic mode failed: {error}", file=sys.stderr)
                return 1
            for message in result.get("messages", []):
                print(message)
            return int(result.get("exit_code", 0))

        from .adapters import adapter_command, available_adapters
        from .monitor import (
            AuditorRequiredError,
            MonitorError,
            load_preferred_agent,
            run_monitor,
        )

        if args.agent and args.runner:
            print("Use either --agent or --runner, not both.", file=sys.stderr)
            return 1
        if args.table_key:
            print(
                "--table-key applies only to Basic mode (--basic).",
                file=sys.stderr,
            )
            return 1
        if args.timeout <= 0:
            print("--timeout must be positive.", file=sys.stderr)
            return 1
        if args.max_rounds <= 0:
            print("--max-rounds must be positive.", file=sys.stderr)
            return 1
        if args.reaudit_risky_docs and (args.check_only or args.dry_run):
            print(
                "--reaudit-risky-docs cannot be combined with --check-only or "
                "--dry-run: no semantic audit is run in those modes.",
                file=sys.stderr,
            )
            return 1
        if args.scope_budget_mb is not None and args.scope_budget_mb <= 0:
            print("--scope-budget-mb must be positive.", file=sys.stderr)
            return 1
        if args.scope_max_file_mb is not None and args.scope_max_file_mb <= 0:
            print("--scope-max-file-mb must be positive.", file=sys.stderr)
            return 1
        scope_budget_bytes = (
            args.scope_budget_mb * 1024 * 1024
            if args.scope_budget_mb is not None
            else None
        )
        scope_max_file_bytes = (
            args.scope_max_file_mb * 1024 * 1024
            if args.scope_max_file_mb is not None
            else None
        )
        goals = None
        if args.goals_file:
            try:
                goals = json.loads(Path(args.goals_file).read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError) as error:
                print(f"Could not read goals: {error}", file=sys.stderr)
                return 1
            if not isinstance(goals, list):
                print("Goals file must contain a JSON list.", file=sys.stderr)
                return 1
        try:
            from .safety import ScopeError, scan_scope

            scan_state = (
                Path(args.state_dir).resolve()
                if args.state_dir
                else Path(args.project_root).resolve() / ".roundweft"
            )
            scope = scan_scope(
                args.project_root,
                include=args.include,
                exclude=list(args.exclude) + [".roundweft/**"],
                state_dir=scan_state,
                profile=args.scope_profile,
                max_file_bytes=scope_max_file_bytes,
                budget_bytes=scope_budget_bytes,
            )
            _print_snapshot_scope(scope)
            if goals is not None:
                existing = sum(
                    1
                    for goal in goals
                    if isinstance(goal, dict) and goal.get("status") == "existing"
                )
                print(
                    f"Declared goals: {len(goals)} ({existing} existing). "
                    "They are researcher-owned and preserved by the audit."
                )
        except (ScopeError, OSError, ValueError) as error:
            print(f"Could not inspect snapshot scope: {error}", file=sys.stderr)
            return 1
        needs_auditor = not (args.dry_run or args.check_only)
        runner = None
        agent_name = None
        if args.agent:
            agent_name = args.agent
            try:
                runner = adapter_command(agent_name)
            except ValueError as error:
                print(f"Unknown agent adapter: {error}", file=sys.stderr)
                return 1
        elif args.runner:
            runner = list(args.runner)
        elif needs_auditor:
            preferred = None
            try:
                preferred = load_preferred_agent(args.project_root, args.state_dir)
            except (OSError, ValueError):
                preferred = None
            if preferred:
                try:
                    runner = adapter_command(preferred)
                    agent_name = preferred
                    print(f"Using saved auditor: {preferred}")
                except ValueError:
                    runner = None

        def _run_monitor():
            return run_monitor(
                args.project_root,
                runner=runner,
                agent_name=agent_name,
                state_dir=args.state_dir,
                rounds_file=args.rounds_file,
                strategy=args.round_strategy,
                accept_inferred=args.accept_inferred,
                title=args.title,
                include=args.include,
                exclude=args.exclude,
                timeout=args.timeout,
                check_only=args.check_only,
                force=args.force,
                dry_run=args.dry_run,
                deduplicate=not args.no_dedup,
                goals=goals,
                max_rounds=args.max_rounds,
                scope_profile=args.scope_profile,
                scope_max_file_bytes=scope_max_file_bytes,
                scope_budget_bytes=scope_budget_bytes,
                strict_impact=args.strict_impact,
                verify_history=args.verify_history,
                reaudit_risky_docs=args.reaudit_risky_docs,
                allow_historical_model_access=args.allow_historical_model_access,
                allow_sensitive_history=args.allow_sensitive_history,
            )

        try:
            result = _run_monitor()
        except AuditorRequiredError:
            available = {
                name: info
                for name, info in available_adapters().items()
                if isinstance(info, dict) and info.get("available")
            }
            if not (available and sys.stdin.isatty()):
                if available:
                    choices = ", ".join(sorted(available))
                    hint = f"--agent {sorted(available)[0]}"
                else:
                    choices = "none installed"
                    hint = "--runner <command...>"
                print(
                    "An audit is needed, but no auditor is configured. "
                    f"Built-in adapters: {choices}. Re-run with {hint}.",
                    file=sys.stderr,
                )
                return 2
            names = sorted(available)
            print("Available built-in auditor agents:")
            for index, name in enumerate(names, 1):
                label = available[name].get("label") or name
                print(f"  {index}. {name} — {label}")
            try:
                choice = input(
                    f"Choose an auditor [1] {names[0]}, or press Enter to cancel: "
                ).strip()
            except EOFError:
                choice = ""
            if choice.isdigit() and 1 <= int(choice) <= len(names):
                agent_name = names[int(choice) - 1]
            elif choice in available:
                agent_name = choice
            else:
                print(
                    "No auditor selected. Re-run with --agent <name> or "
                    "--runner <command...>.",
                    file=sys.stderr,
                )
                return 2
            runner = adapter_command(agent_name)
            try:
                result = _run_monitor()
            except (MonitorError, HandoffError, ValueError, OSError) as error:
                print(f"Monitoring failed: {error}", file=sys.stderr)
                return 1
        except (MonitorError, HandoffError, ValueError, OSError) as error:
            print(f"Monitoring failed: {error}", file=sys.stderr)
            return 1
        for message in result.get("messages", []):
            print(message)
        if result.get("status") == "needs_confirmation":
            return int(result.get("exit_code", 2))
        if result.get("run_dir"):
            print(f"Run directory: {result['run_dir']}")
        return int(result.get("exit_code", 0))

    if args.command == "storage":
        from .storage import (
            StorageError,
            collect_garbage,
            prune_snapshots,
            state_usage,
            verify_state,
        )

        action_count = sum(
            1
            for enabled in (
                args.verify,
                args.gc,
                args.prune_keep is not None,
            )
            if enabled
        )
        if action_count > 1:
            print(
                "Use at most one of --verify, --gc, and --prune-keep per invocation.",
                file=sys.stderr,
            )
            return 1
        if args.apply and action_count == 0:
            print("--apply requires --gc or --prune-keep N.", file=sys.stderr)
            return 1
        if args.prune_keep is not None and args.prune_keep < 0:
            print("--prune-keep must be non-negative.", file=sys.stderr)
            return 1
        try:
            if args.verify:
                result = verify_state(args.project_root, args.state_dir)
            elif args.gc:
                result = collect_garbage(
                    args.project_root, args.state_dir, apply=args.apply
                )
            elif args.prune_keep is not None:
                result = prune_snapshots(
                    args.project_root,
                    args.state_dir,
                    keep_last=args.prune_keep,
                    apply=args.apply,
                )
            else:
                result = state_usage(args.project_root, args.state_dir)
        except StorageError as error:
            print(f"Storage operation failed: {error}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            if args.verify:
                _print_storage_verify(result)
            elif args.gc:
                _print_storage_gc(result)
            elif args.prune_keep is not None:
                _print_storage_prune(result)
            else:
                _print_storage_usage(result)
        if args.verify:
            return 0 if result.get("ok") else 1
        if args.gc:
            return 1 if (result.get("aborted") or result.get("errors")) else 0
        return 1 if result.get("errors") else 0

    if args.command == "compare-audits":
        if len(args.inputs) < 2:
            print("compare-audits needs at least two audit records.", file=sys.stderr)
            return 1
        output = Path(args.out)
        audits = []
        for input_path in args.inputs:
            if _same_path(input_path, output):
                print(
                    "Refusing to overwrite an input with the agreement report.",
                    file=sys.stderr,
                )
                return 1
            data, exit_code = _load_valid(input_path)
            if data is None:
                return exit_code
            audits.append(data)
        try:
            report = compare_audits(audits)
        except (AgreementError, ValueError) as error:
            print(f"Could not compare audits: {error}", file=sys.stderr)
            return 1
        for run_entry, input_path in zip(report.get("runs", []), args.inputs):
            if isinstance(run_entry, dict):
                run_entry["input"] = str(input_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        _write_json(output, report)
        print(f"Wrote audit agreement report to {output}")
        _print_agreement_report(report)
        return 0

    if args.command == "repeat-audit":
        data, exit_code = _load_valid(args.base)
        if data is None:
            return exit_code
        try:
            report = run_repeat_audit(
                data,
                args.snapshot,
                args.runner,
                runs=args.runs,
                out_dir=args.out_dir,
                timeout=args.timeout,
            )
        except (HandoffError, OSError, ValueError) as error:
            print(f"Repeated audit failed: {error}", file=sys.stderr)
            if args.out_dir:
                print(f"Output directory was kept at {args.out_dir}", file=sys.stderr)
            return 1
        print(
            f"Repeated audit complete: wrote {report.get('run_count', 0)} run(s) and "
            f"{report.get('agreement_file', 'agreement.json')} under {report.get('out_dir')}"
        )
        _print_agreement_report(report)
        return 0

    if args.command == "experiments":
        base, exit_code = _load_valid(args.base)
        if base is None:
            return exit_code
        try:
            suite = _load(args.suite)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            print(f"Could not read experiment suite: {error}", file=sys.stderr)
            return 1
        baseline = None
        if args.baseline_audit:
            baseline, exit_code = _load_valid(args.baseline_audit)
            if baseline is None:
                return exit_code
        try:
            report = run_experiments(
                base,
                args.project_root,
                suite,
                args.runner,
                args.out_dir,
                timeout=args.timeout,
                baseline_audit=baseline,
            )
        except (ExperimentError, HandoffError, OSError, ValueError) as error:
            print(f"Control experiments failed: {error}", file=sys.stderr)
            if args.out_dir:
                print(f"Output directory was kept at {args.out_dir}", file=sys.stderr)
            return 1
        summary = report.get("summary", {})
        print(
            f"Control experiments: {summary.get('cases', 0)} case(s), "
            f"{summary.get('passed', 0)} passed, {summary.get('failed', 0)} failed; "
            f"report at {Path(args.out_dir) / 'experiments.json'}"
        )
        for case in report.get("cases", []):
            if case.get("status") == "passed":
                continue
            print(f"- case {case.get('id', '?')} failed:")
            for check in case.get("checks", []):
                if check.get("passed"):
                    continue
                print(f"  {check.get('check', '?')}: {check.get('detail', '')}")
        return 0 if summary.get("failed", 0) == 0 else 1

    if args.command == "import-audit":
        output = Path(args.out)
        if _refuse_existing_output(output, "merged audit"):
            return 1
        if _same_path(args.base, output) or _same_path(args.incoming, output):
            print("Refusing to overwrite an input with the merged audit.", file=sys.stderr)
            return 1
        try:
            base = _load(args.base)
            incoming = _load(args.incoming)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            print(f"Could not read audit record: {error}", file=sys.stderr)
            return 1
        try:
            merged = merge_audit(base, incoming)
        except MergeError as error:
            print(f"Import failed: {error}", file=sys.stderr)
            return 1
        output.parent.mkdir(parents=True, exist_ok=True)
        _write_json(output, merged)
        print(
            f"Imported {len(merged['rounds'])} audited rounds into "
            f"envelope {merged['envelope']['id']} / v{merged['envelope']['version']}; "
            f"wrote {output}"
        )
        return 0

    parser.error(f"unknown command: {args.command}")
    return 2
