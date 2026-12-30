"""Assemble an independently labelled audit into a researcher-defined draft."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .protocol import canonical_protocol, resolve_protocol
from .schema import validate_dataset


class MergeError(ValueError):
    """Raised when an imported audit does not belong to the draft envelope."""


def merge_audit(
    base: dict[str, Any], incoming: dict[str, Any]
) -> dict[str, Any]:
    """Combine draft scope with auditor-supplied labels.

    The base must be an unlabeled draft with a declared envelope. Project,
    envelope, goals and protocol come from the base; labels come from the
    incoming record. Existing audited rounds are never overwritten.
    """
    for label, data in (("base", base), ("incoming", incoming)):
        errors = validate_dataset(data)
        if errors:
            raise MergeError(f"invalid {label} record: " + "; ".join(errors))

    if base["rounds"]:
        raise MergeError(
            "base record already contains audited rounds; import into an unlabeled draft"
        )
    if base.get("blind_reviews"):
        raise MergeError("base record contains blind reviews; import into an unlabeled draft")
    if incoming.get("blind_reviews"):
        raise MergeError(
            "incoming audit contains blind reviews; independent import must not add "
            "human blind labels"
        )
    if base["project"]["id"] != incoming["project"]["id"]:
        raise MergeError("project ids do not match")
    if incoming["goals"] != base["goals"]:
        raise MergeError("goals do not match the base record")
    base_envelope = base["envelope"]
    incoming_envelope = incoming["envelope"]
    for key in ("id", "version"):
        if base_envelope[key] != incoming_envelope[key]:
            raise MergeError(f"envelope {key} does not match")
    if base_envelope["extends_future"] != incoming_envelope["extends_future"]:
        raise MergeError("envelope extends_future does not match")
    if not base_envelope["round_ids"]:
        raise MergeError(
            "base envelope must declare round_ids before an audit can be imported"
        )
    if set(base_envelope["round_ids"]) != set(incoming_envelope["round_ids"]):
        raise MergeError("incoming rounds do not match the declared envelope")

    base_protocol = resolve_protocol(base)
    incoming_protocol = resolve_protocol(incoming)
    if canonical_protocol(base_protocol) != canonical_protocol(incoming_protocol):
        raise MergeError("incoming audit uses a different protocol")

    if base["threads"]:
        base_threads = {thread["id"] for thread in base["threads"]}
        for round_item in incoming["rounds"]:
            if any(tid not in base_threads for tid in round_item["thread_ids"]):
                raise MergeError(
                    "incoming audit uses a thread that the base record does not define"
                )
        threads = base["threads"]
    else:
        threads = incoming["threads"]

    labels_by_id = {
        round_item["id"]: round_item for round_item in incoming["rounds"]
    }
    merged = deepcopy(incoming)
    merged["project"] = deepcopy(base["project"])
    merged["envelope"] = deepcopy(base["envelope"])
    merged["protocol"] = deepcopy(base_protocol)
    merged["goals"] = deepcopy(base["goals"])
    merged["threads"] = deepcopy(threads)
    merged["rounds"] = [
        deepcopy(labels_by_id[round_id])
        for round_id in base_envelope["round_ids"]
    ]
    if "target_axis" in incoming:
        merged["target_axis"] = deepcopy(incoming["target_axis"])
    elif "target_axis" in base:
        merged["target_axis"] = deepcopy(base["target_axis"])
    else:
        merged.pop("target_axis", None)

    errors = validate_dataset(merged)
    if errors:
        raise MergeError("merged record is invalid: " + "; ".join(errors))
    return merged
