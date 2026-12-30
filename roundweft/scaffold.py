"""Create an empty, self-describing audit draft."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .protocol import DEFAULT_PROTOCOL, normalize_protocol, validate_protocol
from .schema import SCHEMA_VERSION, validate_dataset

NOT_ASSESSED_REASON = "No target assessment has been recorded yet."


def build_initial_dataset(
    project_id: str,
    title: str,
    round_ids: list[str] | None = None,
    envelope_id: str = "env-1",
    envelope_name: str | None = None,
    extends_future: bool = False,
    protocol: dict[str, Any] | None = None,
    round_sources: list[dict[str, Any]] | None = None,
    goals: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a valid draft; rounds are intentionally empty until an audit arrives."""
    if protocol is not None:
        protocol_errors = validate_protocol(protocol)
        if protocol_errors:
            raise ValueError("; ".join(protocol_errors))
        protocol_object = normalize_protocol(protocol)
    else:
        protocol_object = deepcopy(DEFAULT_PROTOCOL)

    if round_sources is not None:
        if not isinstance(round_sources, list):
            raise ValueError("round_sources must be a list")
        source_ids = []
        for index, source in enumerate(round_sources):
            source_id = source.get("id") if isinstance(source, dict) else None
            if not isinstance(source_id, str) or not source_id.strip():
                raise ValueError(
                    f"round_sources[{index}].id must be a non-empty string"
                )
            source_ids.append(source_id)
        if round_ids:
            if set(round_ids) != set(source_ids):
                raise ValueError(
                    "round_ids and round_sources must declare the same rounds"
                )
        else:
            round_ids = source_ids

    envelope: dict[str, Any] = {
        "id": envelope_id,
        "version": 1,
        "name": envelope_name or title,
        "round_ids": list(round_ids or []),
        "extends_future": extends_future,
    }
    if round_sources is not None:
        envelope["round_sources"] = round_sources

    data: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "project": {"id": project_id, "title": title},
        "review": {"status": "ai_draft"},
        "protocol": protocol_object,
        "envelope": envelope,
        "goals": list(goals or []),
        "target_axis": {
            "status": "not_assessed",
            "reason": NOT_ASSESSED_REASON,
        },
        "threads": [],
        "claims": [],
        "blind_reviews": [],
        "rounds": [],
    }
    errors = validate_dataset(data)
    if errors:
        raise ValueError("; ".join(errors))
    return data
