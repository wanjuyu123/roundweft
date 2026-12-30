"""Compare independent (blind) human labels with the recorded AI draft labels.

These helpers are pure and read-only. They are deliberately small: a blind
review stores a frozen snapshot of the AI labels and an independent human
label, and this module only measures where the two agree. It does not produce
an aggregate "progress" score, because agreement between a draft and one
rater is evidence about the instrument, not about research progress.

Missing or malformed label fields never count as agreement: the comparison
returns ``False`` and a Jaccard value of ``0.0`` instead of raising.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

__all__ = [
    "blind_review_complete",
    "compare_labels",
    "summarize_blind_reviews",
]


def _label_map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _id_set(value: Any) -> set[str]:
    """Return the non-empty string ids from a label vector, or an empty set."""
    if not isinstance(value, (list, tuple, set, frozenset)):
        return set()
    return {item for item in value if isinstance(item, str) and item}


def _jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    if not union:
        return 0.0
    return len(left & right) / len(union)


def _sets_agree(left: set[str], right: set[str]) -> bool:
    return bool(left) and left == right


def compare_labels(ai: Any, human: Any) -> dict[str, Any]:
    """Compare an AI label snapshot with one independent human label.

    Primary effects match only when both are the same non-empty effect id.
    Effect and thread vectors are compared as sets (the human sheet does not
    encode an order), with exact match and Jaccard overlap reported separately.
    """
    ai_label = _label_map(ai)
    human_label = _label_map(human)

    ai_primary = ai_label.get("primary_effect")
    human_primary = human_label.get("primary_effect")
    ai_effects = _id_set(ai_label.get("effects"))
    human_effects = _id_set(human_label.get("effects"))
    ai_threads = _id_set(ai_label.get("thread_ids"))
    human_threads = _id_set(human_label.get("thread_ids"))

    return {
        "primary_match": bool(
            isinstance(ai_primary, str)
            and ai_primary
            and isinstance(human_primary, str)
            and human_primary
            and ai_primary == human_primary
        ),
        "effects_exact_match": _sets_agree(ai_effects, human_effects),
        "effects_jaccard": _jaccard(ai_effects, human_effects),
        "threads_exact_match": _sets_agree(ai_threads, human_threads),
        "threads_jaccard": _jaccard(ai_threads, human_threads),
    }


def _round_ids(data: Any) -> list[str]:
    if not isinstance(data, Mapping):
        return []
    rounds = data.get("rounds")
    if not isinstance(rounds, list):
        return []
    ids: list[str] = []
    for round_item in rounds:
        if not isinstance(round_item, Mapping):
            continue
        round_id = round_item.get("id")
        if isinstance(round_id, str) and round_id:
            ids.append(round_id)
    return ids


def _reviews(data: Any) -> list[Mapping[str, Any]]:
    if not isinstance(data, Mapping):
        return []
    reviews = data.get("blind_reviews")
    if not isinstance(reviews, list):
        return []
    return [review for review in reviews if isinstance(review, Mapping)]


def _rate(matches: int, total: int) -> float | None:
    if not total:
        return None
    return matches / total


def summarize_blind_reviews(data: Any) -> dict[str, Any]:
    """Summarize agreement and coverage for the record's blind reviews.

    ``covered_rounds`` counts declared rounds that have at least one blind
    review. Rates and mean Jaccard overlaps are ``None`` when no reviews have
    been recorded, so callers can distinguish "not measured" from "zero
    agreement".
    """
    round_ids = _round_ids(data)
    reviews = _reviews(data)
    total = len(reviews)

    covered = {
        review.get("round_id")
        for review in reviews
        if isinstance(review.get("round_id"), str)
    }
    covered_rounds = len(covered.intersection(round_ids))
    reviewers = {
        review.get("reviewer").strip()
        for review in reviews
        if isinstance(review.get("reviewer"), str) and review.get("reviewer").strip()
    }

    comparisons = [
        compare_labels(review.get("ai"), review.get("human")) for review in reviews
    ]
    primary_matches = sum(1 for item in comparisons if item["primary_match"])
    effects_matches = sum(1 for item in comparisons if item["effects_exact_match"])
    threads_matches = sum(1 for item in comparisons if item["threads_exact_match"])

    return {
        "total_reviews": total,
        "round_count": len(round_ids),
        "covered_rounds": covered_rounds,
        "reviewer_count": len(reviewers),
        "primary_matches": primary_matches,
        "primary_match_rate": _rate(primary_matches, total),
        "effects_exact_matches": effects_matches,
        "effects_exact_rate": _rate(effects_matches, total),
        "threads_exact_matches": threads_matches,
        "threads_exact_rate": _rate(threads_matches, total),
        "mean_effects_jaccard": (
            sum(item["effects_jaccard"] for item in comparisons) / total
            if total
            else None
        ),
        "mean_threads_jaccard": (
            sum(item["threads_jaccard"] for item in comparisons) / total
            if total
            else None
        ),
    }


def blind_review_complete(data: Any) -> bool:
    """True when every declared round has at least one blind review."""
    round_ids = _round_ids(data)
    if not round_ids:
        return False
    covered = {
        review.get("round_id")
        for review in _reviews(data)
        if isinstance(review.get("round_id"), str)
    }
    return set(round_ids).issubset(covered)
