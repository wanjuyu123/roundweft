"""Append-only researcher calibration and TSV import/export."""

from __future__ import annotations

import csv
import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any, TextIO

from .protocol import resolve_protocol
from .schema import validate_dataset

HEADER = [
    "round_id",
    "title",
    "primary_effect",
    "effects",
    "evidence_refs",
    "human_decision",
    "human_note",
    "corrected_primary_effect",
    "corrected_effects",
    "corrected_summary",
    "corrected_thread_ids",
]
BLIND_HEADER = [
    "round_id",
    "round_sources",
    "available_threads",
    "available_effects",
    "human_primary_effect",
    "human_effects",
    "human_thread_ids",
    "human_note",
]

DECISION_ALIASES = {
    "confirm": "confirm",
    "confirmed": "confirm",
    "agree": "confirm",
    "同意": "confirm",
    "确认": "confirm",
    "revise": "revise",
    "revised": "revise",
    "disagree": "revise",
    "修改": "revise",
    "不同意": "revise",
    "更正": "revise",
    "uncertain": "uncertain",
    "unsure": "uncertain",
    "不确定": "uncertain",
    "不清楚": "uncertain",
}


def _cell(value: Any) -> str:
    text = " ".join(str(value).splitlines())
    return text.replace("\t", " ").strip()


def _format_ref(ref: Mapping[str, Any]) -> str:
    return f"{ref['path']} [{ref['locator']}]"


def _format_round_source(source: Mapping[str, Any] | None) -> str:
    """Describe a researcher-declared round source as paths plus its note."""
    if not isinstance(source, Mapping):
        return "not declared"
    raw_paths = source.get("paths")
    paths = (
        [path for path in raw_paths if isinstance(path, str) and path]
        if isinstance(raw_paths, list)
        else []
    )
    note = source.get("note")
    note_text = note.strip() if isinstance(note, str) else ""
    paths_text = "; ".join(paths)
    if note_text and paths_text:
        return f"{paths_text} | note: {note_text}"
    if note_text:
        return f"note: {note_text}"
    return paths_text or "not declared"


def _thread_vocabulary(data: Mapping[str, Any]) -> str:
    """Return the record's declared thread vocabulary as ``id=name`` pairs."""
    pairs: list[str] = []
    threads = data.get("threads")
    if isinstance(threads, list):
        for thread in threads:
            if not isinstance(thread, Mapping):
                continue
            thread_id = thread.get("id")
            name = thread.get("name")
            if isinstance(thread_id, str) and thread_id:
                pairs.append(
                    f"{thread_id}={name}"
                    if isinstance(name, str) and name
                    else thread_id
                )
    return "; ".join(pairs)


def _effect_vocabulary(data: Mapping[str, Any]) -> str:
    """Return the protocol effect vocabulary as ``id=label`` pairs."""
    protocol = resolve_protocol(data)
    return "; ".join(
        f"{effect['id']}={effect['label']}" for effect in protocol["effects"]
    )


def latest_calibration(
    data: Mapping[str, Any], round_id: str
) -> Mapping[str, Any] | None:
    latest: Mapping[str, Any] | None = None
    for entry in data.get("calibrations", []):
        if entry.get("round_id") == round_id:
            latest = entry
    return latest


def apply_calibrations(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy with every revise correction applied in ledger order."""
    result = deepcopy(data)
    rounds = {item["id"]: item for item in result["rounds"]}
    for entry in result.get("calibrations", []):
        if entry["decision"] != "revise":
            continue
        round_item = rounds[entry["round_id"]]
        round_item.update(entry["corrections"])
    return result


def calibration_complete(data: Mapping[str, Any]) -> bool:
    """True when every round's latest decision is confirm or revise."""
    if not data["rounds"]:
        return False
    return all(
        (entry := latest_calibration(data, round_item["id"])) is not None
        and entry["decision"] in ("confirm", "revise")
        for round_item in data["rounds"]
    )


def write_calibration_tsv(
    data: Mapping[str, Any], stream: TextIO, blind: bool = False
) -> None:
    """Write a blank full adjudication sheet or a blind review sheet.

    The full sheet shows the round title, AI labels, and AI-selected evidence
    refs and is imported with ``calibrate``. The blind sheet shows only round
    ids, researcher-declared round sources, and the shared thread and effect
    vocabularies; its ``human_*`` columns are filled independently and imported
    with ``blind-review``.
    """
    errors = validate_dataset(data)
    if errors:
        raise ValueError("; ".join(errors))

    writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
    if blind:
        raw_sources = data["envelope"].get("round_sources") or []
        sources = {
            source["id"]: source
            for source in raw_sources
            if isinstance(source, Mapping) and isinstance(source.get("id"), str)
        }
        threads_cell = _cell(_thread_vocabulary(data))
        effects_cell = _cell(_effect_vocabulary(data))
        writer.writerow(BLIND_HEADER)
        for round_item in data["rounds"]:
            writer.writerow(
                [
                    _cell(round_item["id"]),
                    _cell(_format_round_source(sources.get(round_item["id"]))),
                    threads_cell,
                    effects_cell,
                    "",
                    "",
                    "",
                    "",
                ]
            )
        return

    effective = apply_calibrations(data)
    writer.writerow(HEADER)
    for round_item in effective["rounds"]:
        writer.writerow(
            [
                _cell(round_item["id"]),
                _cell(round_item["title"]),
                _cell(round_item["primary_effect"]),
                _cell("; ".join(round_item["effects"])),
                _cell("; ".join(_format_ref(ref) for ref in round_item["evidence_refs"])),
                "",
                "",
                "",
                "",
                "",
                "",
            ]
        )


def _normalize_decision(value: str) -> str | None:
    return DECISION_ALIASES.get(value.strip().casefold())


def _split_ids(value: str) -> list[str]:
    return [item.strip() for item in re.split(r"[;,]", value) if item.strip()]


def parse_calibration_tsv(
    data: Mapping[str, Any],
    stream: TextIO,
    reviewer: str,
    reviewed_at: str | None = None,
) -> list[dict[str, Any]]:
    """Read full-sheet human decisions into calibration ledger entries.

    Blind review sheets are not adjudication sheets: they carry independent
    labels and a rationale, not confirm/revise/uncertain decisions. They must be
    imported with ``parse_blind_tsv`` (the ``blind-review`` command).
    """
    if not reviewer.strip():
        raise ValueError("reviewer must be a non-empty name")

    reader = csv.DictReader(stream, delimiter="\t")
    if reader.fieldnames is None:
        raise ValueError("calibration TSV has no header")
    fieldnames = list(reader.fieldnames)
    missing = [name for name in HEADER if name not in fieldnames]
    blind_markers = set(BLIND_HEADER) - set(HEADER)
    if missing and set(fieldnames) & blind_markers:
        raise ValueError(
            "this is a blind review sheet, not a full calibration sheet; "
            "regenerate it with `calibration --blind` and record it with "
            "`blind-review` (parse_blind_tsv)"
        )
    if missing:
        raise ValueError(f"calibration TSV is missing columns: {', '.join(missing)}")

    rounds = {round_item["id"]: round_item for round_item in data["rounds"]}
    corrections = [
        "corrected_primary_effect",
        "corrected_effects",
        "corrected_summary",
        "corrected_thread_ids",
    ]
    seen: set[str] = set()
    entries: list[dict[str, Any]] = []
    for line_number, row in enumerate(reader, start=2):
        values = {
            key: (row.get(key) or "").strip()
            for key in HEADER
            if key in reader.fieldnames
        }
        decision_text = values["human_decision"]
        has_corrections = any(values[field] for field in corrections)
        if not decision_text and not has_corrections:
            if values["human_note"]:
                raise ValueError(
                    f"line {line_number}: a decision is required when a note is supplied"
                )
            continue

        round_id = values["round_id"]
        if round_id not in rounds:
            raise ValueError(f"line {line_number}: unknown round id {round_id!r}")
        if round_id in seen:
            raise ValueError(f"line {line_number}: duplicate decision for round {round_id}")
        seen.add(round_id)

        decision = _normalize_decision(decision_text)
        if decision is None:
            if not decision_text:
                raise ValueError(
                    f"line {line_number}: a decision is required when corrections are supplied"
                )
            raise ValueError(
                f"line {line_number}: unknown decision {decision_text!r}; "
                "use confirm, revise, or uncertain"
            )

        note = values["human_note"]
        entry: dict[str, Any] = {
            "round_id": round_id,
            "decision": decision,
            "reviewer": reviewer.strip(),
            "note": note,
        }
        if reviewed_at:
            entry["reviewed_at"] = reviewed_at

        if decision == "revise":
            primary = values["corrected_primary_effect"]
            effects = _split_ids(values["corrected_effects"])
            if not primary or not effects:
                raise ValueError(
                    f"line {line_number}: revise needs corrected_primary_effect "
                    "and corrected_effects"
                )
            if not note:
                raise ValueError(f"line {line_number}: revise needs human_note")
            correction: dict[str, Any] = {
                "primary_effect": primary,
                "effects": effects,
            }
            if values["corrected_summary"]:
                correction["summary"] = values["corrected_summary"]
            if values["corrected_thread_ids"]:
                correction["thread_ids"] = _split_ids(values["corrected_thread_ids"])
            entry["corrections"] = correction
        else:
            if has_corrections:
                raise ValueError(
                    f"line {line_number}: corrections are only allowed for revise"
                )
            if decision == "uncertain" and not note:
                raise ValueError(f"line {line_number}: uncertain needs human_note")

        entries.append(entry)

    if not entries:
        raise ValueError("calibration TSV contains no filled decisions")
    return entries


def build_calibrated_dataset(
    data: Mapping[str, Any], entries: list[dict[str, Any]]
) -> dict[str, Any]:
    """Append entries without changing the original record, then recompute status."""
    result = deepcopy(data)
    result["calibrations"] = list(data.get("calibrations", [])) + list(entries)
    result["review"] = dict(result["review"])
    result["review"]["status"] = (
        "human_reviewed" if calibration_complete(result) else "ai_draft"
    )
    return result


def _ai_label_snapshot(round_item: Mapping[str, Any]) -> dict[str, Any]:
    """Copy the current raw round labels exactly as recorded."""
    return {
        "primary_effect": deepcopy(round_item.get("primary_effect")),
        "effects": deepcopy(round_item.get("effects")),
        "thread_ids": deepcopy(round_item.get("thread_ids")),
    }


def parse_blind_tsv(
    data: Mapping[str, Any],
    stream: TextIO,
    reviewer: str,
    reviewed_at: str | None = None,
) -> list[dict[str, Any]]:
    """Read independent human labels from a blind review sheet.

    Each entry snapshots the AI label from the record's current raw round
    labels at import time and stores the human label separately with its
    required rationale. Blank rows are skipped, so a reviewer may label only
    some rounds; every row with human input must fill round_id, both effect
    columns, thread ids, and human_note.
    """
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty name")

    reader = csv.DictReader(stream, delimiter="\t")
    if reader.fieldnames is None:
        raise ValueError("blind review TSV has no header")
    fieldnames = list(reader.fieldnames)
    if fieldnames != BLIND_HEADER:
        if all(name in fieldnames for name in HEADER):
            raise ValueError(
                "this is a full calibration sheet, not a blind review sheet; "
                "record it with `calibrate` (parse_calibration_tsv)"
            )
        missing = [name for name in BLIND_HEADER if name not in fieldnames]
        unexpected = [
            str(name) for name in fieldnames if name not in BLIND_HEADER
        ]
        details: list[str] = []
        if missing:
            details.append(f"missing: {', '.join(missing)}")
        if unexpected:
            details.append(f"unexpected: {', '.join(unexpected)}")
        if not details:
            details.append("columns are out of order")
        raise ValueError(
            "blind review TSV must have exactly the blind sheet columns ("
            + "; ".join(details)
            + ")"
        )

    protocol = resolve_protocol(data)
    effect_ids = [effect["id"] for effect in protocol["effects"]]
    effect_id_set = set(effect_ids)
    thread_ids: list[str] = []
    threads = data.get("threads")
    if isinstance(threads, list):
        for thread in threads:
            if isinstance(thread, Mapping) and isinstance(thread.get("id"), str):
                thread_ids.append(thread["id"])
    thread_id_set = set(thread_ids)
    rounds = {
        round_item["id"]: round_item
        for round_item in data.get("rounds", [])
        if isinstance(round_item, Mapping) and isinstance(round_item.get("id"), str)
    }
    human_fields = [
        "human_primary_effect",
        "human_effects",
        "human_thread_ids",
        "human_note",
    ]
    seen: set[str] = set()
    entries: list[dict[str, Any]] = []
    for line_number, row in enumerate(reader, start=2):
        values = {key: (row.get(key) or "").strip() for key in BLIND_HEADER}
        if not any(values[field] for field in human_fields):
            continue

        round_id = values["round_id"]
        if not round_id:
            raise ValueError(f"line {line_number}: round_id is required")
        if round_id not in rounds:
            raise ValueError(f"line {line_number}: unknown round id {round_id!r}")
        if round_id in seen:
            raise ValueError(
                f"line {line_number}: duplicate blind review row for round {round_id}"
            )
        seen.add(round_id)

        primary = values["human_primary_effect"]
        effects = _split_ids(values["human_effects"])
        human_threads = _split_ids(values["human_thread_ids"])
        note = values["human_note"]
        missing_fields = [
            field
            for field, value in (
                ("human_primary_effect", primary),
                ("human_effects", effects),
                ("human_thread_ids", human_threads),
                ("human_note", note),
            )
            if not value
        ]
        if missing_fields:
            raise ValueError(
                f"line {line_number}: incomplete blind review for round {round_id}; "
                f"missing {', '.join(missing_fields)}"
            )

        unknown_effects = [effect for effect in effects if effect not in effect_id_set]
        if unknown_effects:
            raise ValueError(
                f"line {line_number}: unknown effect id(s) for round {round_id}: "
                f"{', '.join(unknown_effects)}; available: {', '.join(effect_ids)}"
            )
        if len(set(effects)) != len(effects):
            raise ValueError(
                f"line {line_number}: human_effects contains duplicate effect ids"
            )
        if primary not in effects:
            raise ValueError(
                f"line {line_number}: human_primary_effect {primary!r} must be "
                "included in human_effects"
            )

        unknown_threads = [
            thread_id for thread_id in human_threads if thread_id not in thread_id_set
        ]
        if unknown_threads:
            raise ValueError(
                f"line {line_number}: unknown thread id(s) for round {round_id}: "
                f"{', '.join(unknown_threads)}; available: {', '.join(thread_ids)}"
            )
        if len(set(human_threads)) != len(human_threads):
            raise ValueError(
                f"line {line_number}: human_thread_ids contains duplicate thread ids"
            )

        entry: dict[str, Any] = {
            "round_id": round_id,
            "reviewer": reviewer.strip(),
        }
        if reviewed_at:
            entry["reviewed_at"] = reviewed_at
        entry["ai"] = _ai_label_snapshot(rounds[round_id])
        entry["human"] = {
            "primary_effect": primary,
            "effects": effects,
            "thread_ids": human_threads,
        }
        entry["note"] = note
        entries.append(entry)

    if not entries:
        raise ValueError("blind review TSV contains no filled rows")
    return entries


def _review_key(entry: Any) -> tuple[str, str] | None:
    if not isinstance(entry, Mapping):
        return None
    round_id = entry.get("round_id")
    reviewer = entry.get("reviewer")
    if isinstance(round_id, str) and isinstance(reviewer, str):
        return (round_id, reviewer)
    return None


def build_blind_dataset(
    data: Mapping[str, Any], entries: list[dict[str, Any]]
) -> dict[str, Any]:
    """Append blind review entries to a copy without starting adjudication.

    Blind labels must precede adjudication, so the record is rejected when it
    already contains calibration decisions or is marked ``human_reviewed``.
    Existing blind reviews are preserved so another reviewer can add their own
    sheet; a repeated (round_id, reviewer) pair is rejected. ``review.status``
    is left as recorded (``ai_draft``).
    """
    if data.get("calibrations"):
        raise ValueError(
            "record already contains calibration decisions; blind reviews must "
            "be recorded before adjudication"
        )
    raw_review = data.get("review")
    if isinstance(raw_review, Mapping) and raw_review.get("status") == "human_reviewed":
        raise ValueError(
            "record is already marked human_reviewed; blind reviews must be "
            "recorded before adjudication"
        )

    result = deepcopy(data)
    existing = result.get("blind_reviews", [])
    if not isinstance(existing, list):
        raise ValueError("blind_reviews must be a list")
    seen = {key for key in (_review_key(item) for item in existing) if key is not None}
    for entry in entries:
        key = _review_key(entry)
        if key is None:
            continue
        if key in seen:
            raise ValueError(
                f"duplicate blind review for round {key[0]} by {key[1]}"
            )
        seen.add(key)

    result["blind_reviews"] = list(existing) + deepcopy(list(entries))
    if isinstance(result.get("review"), Mapping):
        result["review"] = dict(result["review"])
    errors = validate_dataset(result)
    if errors:
        raise ValueError("blind review record is invalid: " + "; ".join(errors))
    return result
