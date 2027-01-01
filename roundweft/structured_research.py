"""Structured research records and protocol/configuration parameters.

This module parses *text* only; it never opens files, executes code, or calls a
model.  It covers three families of machine-readable research material:

* **Claims** (``claims.json`` / ``claim_records.json``): a JSON object with a
  ``claims`` list or a top-level JSON list of claim objects.  Each claim needs
  an id (``claim_id``/``id``/``key``), an optional status
  (``status``/``state``) and an optional statement
  (``statement``/``text``/``claim``/``description``).  :func:`compare_claims`
  pairs claims by id in two revisions and reports status and statement
  changes, plus added and removed claim ids.
* **Questions** (``questions.json``): a JSON object with a ``questions`` list
  or a top-level JSON list of question objects.  Each question needs an id
  (``question_id``/``id``/``key``), has an open/closed state and an ordered
  note history.  :func:`compare_questions` reports questions that stayed open
  and gained notes (``persistent``), status/open transitions, newly opened
  questions and resolved questions.
* **Parameter documents** (protocols, analysis plans, preregistrations,
  configuration, experiment parameter files): JSON, TOML, a small YAML subset,
  and Markdown key/value lines.  :func:`compare_parameters` compares the
  flattened parameter maps of two revisions.

Nothing here maps findings onto Roundweft's event taxonomy: outputs are
deterministic, JSON-safe dictionaries for the caller (the lead) to integrate.
All comparisons are *mechanical*; they do not judge whether a claim is true.

Error and unresolved policy
---------------------------
Parsing never raises for malformed text.  A document that cannot be parsed
returns ``ok=False`` with an ``error`` object (``kind``, ``message`` and
optional location fields) and a matching entry in ``unresolved``.  A document
that parses but contains individual unusable entries returns ``ok=True`` and
lists those entries in ``unresolved`` (for claims/questions: missing or
duplicate ids, non-object entries) or in a question's ``unresolved_notes``
(for notes).  Comparisons return ``ok=False`` and no diff when either side
fails to parse; unresolved entries are combined and tagged with
``side="previous"`` or ``side="current"``.

Limits
------
Input is capped at :data:`MAX_DOCUMENT_CHARS`; list sizes, change lists,
unresolved lists, note counts, note/statement text and ``value_text`` are
capped by the ``MAX_*`` constants below.  Lists that are truncated are
flagged with ``truncated=True`` and an ``unresolved`` entry.  Values are
clipped only for display (``value_text``); comparisons use the parsed values.

Parameter flattening
--------------------
JSON, TOML and the supported YAML subset flatten nested mappings into dot
paths (``model.params.learning_rate``) and pair each key with a JSON Pointer
(``/model/params/learning_rate`` plus ``locator="pointer=..."``).  A list or
array is kept as one leaf parameter value (canonical JSON ``value_text``);
empty mappings are skipped.  Markdown uses ``locator="line=N"`` with a 1-based
physical line and ``pointer=None``.  Bookkeeping-only changes -- key
re-ordering, whitespace, comments, equivalent numeric spellings such as
``0.05``/``5e-2``/``0.050`` -- produce no parameter changes.  Comparison is
type sensitive: a quoted string ``"0.05"`` is not the number ``0.05`` and a
boolean is not the integer ``1``; numbers (int/float) compare with an absolute
tolerance of :data:`NUMERIC_TOLERANCE`.  In Markdown body text only keys
containing ``_`` or ``.`` are treated as parameters; fenced code blocks accept
any key matching ``[A-Za-z_][A-Za-z0-9_.-]*`` with ``:`` or ``=``.  Ordinary
``Note:``-style labels, headings, lists, tables, HTML and URLs are skipped.

Question comparison details
---------------------------
``compare_questions`` reports ``persistent`` only for questions open in both
revisions that gained at least one note (or unresolved note); ``changes``
records status/open transitions plus added and removed question ids
(``resolved``, ``reopened``, ``status_changed``, ``added``, ``removed``).
``resolved`` lists open-to-not-open ids and ``opened`` lists open ids that were
new or previously not open.  ``unresolved_notes`` accepts both an explicit
input field and notes emitted by the parser for unusable note entries; both
participate in new-note detection.

Determinism and ordering
------------------------
Outputs preserve source document order (lists) and key order (JSON/TOML/YAML).
Comparisons iterate previous-document order for changes/removals and
current-document order for additions.  Every output is JSON-safe: no
datetimes, sets, tuples or non-finite floats.  TOML datetimes are rendered as
ISO-8601 strings (with a ``notes`` entry) and non-finite numbers as text (with
an ``unresolved`` entry).  JSON constants ``NaN``/``Infinity`` are rejected as
a parse error because they are not valid JSON.

Path recognition
----------------
:func:`is_claims_path`, :func:`is_questions_path` and
:func:`is_parameter_document_path` classify relative paths without touching
disk.  Parameter documents are the supported text formats under
``protocol(s)/``, ``config(s)/``, ``experiments/``, ``params/`` (and a few
close synonyms), or files whose name mentions protocol, analysis_plan,
preregistration, config, params or settings; claims, questions, results,
metrics and scores paths are excluded.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import os
import re
import tomllib
from collections import Counter
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any

__all__ = [
    "STRUCTURED_RESEARCH_VERSION",
    "NUMERIC_TOLERANCE",
    "OPEN_QUESTION_STATUSES",
    "MAX_DOCUMENT_CHARS",
    "MAX_CLAIMS",
    "MAX_QUESTIONS",
    "MAX_NOTES_PER_QUESTION",
    "MAX_PARAMETERS",
    "MAX_TEXT_LENGTH",
    "MAX_NOTE_LENGTH",
    "MAX_ADDED_NOTES",
    "MAX_CHANGES",
    "MAX_UNRESOLVED",
    "MAX_MESSAGE_LENGTH",
    "MAX_VALUE_TEXT_LENGTH",
    "MAX_NESTING_DEPTH",
    "is_claims_path",
    "is_questions_path",
    "is_parameter_document_path",
    "extract_claims",
    "compare_claims",
    "extract_questions",
    "compare_questions",
    "extract_parameters",
    "compare_parameters",
]

STRUCTURED_RESEARCH_VERSION = "0.1"
NUMERIC_TOLERANCE = 1e-9

MAX_DOCUMENT_CHARS = 2_000_000
MAX_CLAIMS = 500
MAX_QUESTIONS = 500
MAX_NOTES_PER_QUESTION = 100
MAX_PARAMETERS = 1_000
MAX_TEXT_LENGTH = 2_000
MAX_NOTE_LENGTH = 500
MAX_ADDED_NOTES = 20
MAX_CHANGES = 300
MAX_UNRESOLVED = 100
MAX_MESSAGE_LENGTH = 300
MAX_VALUE_TEXT_LENGTH = 500
MAX_NESTING_DEPTH = 32

#: Status labels (normalised to lower case, spaces/hyphens -> ``_``) that
#: count as an open question.  The first four are the contract from the task;
#: the rest are common clear synonyms for "not resolved yet".  Any unknown
#: status is treated as closed.
OPEN_QUESTION_STATUSES = frozenset(
    {
        "open",
        "unresolved",
        "pending",
        "active",
        "in_progress",
        "ongoing",
        "investigating",
        "todo",
        "to_do",
        "new",
        "blocked",
        "waiting",
        "under_review",
        "in_review",
    }
)

# ---------------------------------------------------------------------------
# Path recognition
# ---------------------------------------------------------------------------

_CLAIMS_EXCLUDE_TOKENS = {"question", "questions", "schema", "template", "templates"}
_QUESTIONS_EXCLUDE_TOKENS = {"claim", "claims", "schema", "template", "templates"}
_PARAMETER_EXCLUDE_TOKENS = {
    "claim",
    "claims",
    "question",
    "questions",
    "result",
    "results",
    "metric",
    "metrics",
    "score",
    "scores",
}
_PARAMETER_EXTENSIONS = {".md", ".markdown", ".json", ".yaml", ".yml", ".toml"}
_PARAMETER_DIRECTORIES = {
    "protocol",
    "protocols",
    "config",
    "configs",
    "configuration",
    "configurations",
    "experiments",
    "experiment",
    "params",
    "parameters",
    "param",
    "settings",
    "setting",
    "preregistration",
    "analysis_plan",
    "analysis-plan",
    "pre_registration",
    "pre-registration",
    "spec",
    "specs",
}
_PARAMETER_FILENAME_SUBSTRINGS = (
    "protocol",
    "analysis_plan",
    "preregistration",
    "pre_registration",
    "prereg",
    "config",
)
_PARAMETER_FILENAME_TOKENS = {"param", "params", "parameter", "parameters", "setting", "settings"}


def _path_string(path: Any) -> str:
    """Return a POSIX-style path string without touching the filesystem."""

    if path is None:
        return ""
    if isinstance(path, str):
        return path.replace("\\", "/")
    if isinstance(path, os.PathLike):
        try:
            value = os.fspath(path)
        except TypeError:
            return ""
        if isinstance(value, str):
            return value.replace("\\", "/")
    return ""


def _path_name_tokens(stem: str) -> list[str]:
    return [token for token in re.split(r"[^a-z0-9]+", stem.lower()) if token]


def _path_parts(path: Any) -> list[str]:
    raw = _path_string(path)
    return [part for part in raw.split("/") if part not in ("", ".")]


def is_claims_path(path: Any) -> bool:
    """True for a ``.json`` claims/claim-records style path (not questions)."""

    parts = _path_parts(path)
    if not parts:
        return False
    name = parts[-1]
    if not name.lower().endswith(".json"):
        return False
    tokens = _path_name_tokens(name[:-5])
    if not tokens:
        return False
    if any(token in _CLAIMS_EXCLUDE_TOKENS for token in tokens):
        return False
    return "claim" in tokens or "claims" in tokens


def is_questions_path(path: Any) -> bool:
    """True for a ``.json`` questions/research-questions style path."""

    parts = _path_parts(path)
    if not parts:
        return False
    name = parts[-1]
    if not name.lower().endswith(".json"):
        return False
    tokens = _path_name_tokens(name[:-5])
    if not tokens:
        return False
    if any(token in _QUESTIONS_EXCLUDE_TOKENS for token in tokens):
        return False
    return "question" in tokens or "questions" in tokens


def is_parameter_document_path(path: Any) -> bool:
    """True for a supported parameter/protocol document path."""

    parts = _path_parts(path)
    if not parts:
        return False
    name = parts[-1]
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in _PARAMETER_EXTENSIONS:
        return False
    directory_tokens = [
        token for part in parts[:-1] for token in _path_name_tokens(part)
    ]
    file_tokens = _path_name_tokens(name[: -len(suffix)] if suffix else name)
    all_tokens = directory_tokens + file_tokens
    if any(token in _PARAMETER_EXCLUDE_TOKENS for token in all_tokens):
        return False
    if any(part.lower() in _PARAMETER_DIRECTORIES for part in parts[:-1]):
        return True
    stem = name[: -len(suffix)] if suffix else name
    stem_normalised = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_")
    if any(fragment in stem_normalised for fragment in _PARAMETER_FILENAME_SUBSTRINGS):
        return True
    if any(token in _PARAMETER_FILENAME_TOKENS for token in file_tokens):
        return True
    return False


# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------

_MISSING = object()
_WS_RE = re.compile(r"\s+")


def _clip_text(value: str | None, limit: int) -> str | None:
    """Clip display text to ``limit`` characters, marking the cut with an ellipsis."""

    if value is None:
        return None
    if limit <= 0:
        return ""
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def _norm_text(value: str | None) -> str:
    """Whitespace-normalised text used for comparisons (never for output)."""

    if not value:
        return ""
    return _WS_RE.sub(" ", value).strip()


def _issue(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    """Build a JSON-safe issue/error object."""

    item: dict[str, Any] = {
        "kind": str(kind),
        "message": _clip_text(str(message), MAX_MESSAGE_LENGTH) or "",
    }
    for key, value in extra.items():
        if value is None:
            continue
        if isinstance(value, bool):
            item[key] = value
        elif isinstance(value, int):
            item[key] = value
        elif isinstance(value, float):
            item[key] = value if math.isfinite(value) else repr(value)
        else:
            item[key] = _clip_text(str(value), MAX_TEXT_LENGTH) or ""
    return item


def _cap_issues(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(issues) <= MAX_UNRESOLVED:
        return issues
    capped = issues[:MAX_UNRESOLVED]
    capped.append(
        _issue(
            "unresolved_truncated",
            f"{len(issues) - MAX_UNRESOLVED} additional unresolved item(s) omitted",
        )
    )
    return capped


def _combine_issues(
    previous: list[dict[str, Any]], current: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    combined: list[dict[str, Any]] = []
    for side, items in (("previous", previous), ("current", current)):
        for item in items:
            entry = dict(item)
            entry["side"] = side
            combined.append(entry)
    return combined


def _cap_list(items: list[Any], limit: int) -> tuple[list[Any], bool]:
    if len(items) <= limit:
        return items, False
    return items[:limit], True


def _coerce_path(path: Any) -> str:
    return _path_string(path)


def _coerce_round_id(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _value_text(value)
    return str(value)


def _jsonable(value: Any) -> Any:
    """Convert a parsed leaf to a strictly JSON-safe structure."""

    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else repr(value)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(child) for child in value]
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    return str(value)


def _value_text(value: Any) -> str:
    """Deterministic display text for a parsed parameter value.

    Strings are shown unquoted (the ``value`` field is authoritative for the
    type); booleans, null, numbers and containers are rendered JSON-style.
    """

    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return repr(value)
        return json.dumps(value, allow_nan=False)
    if isinstance(value, str):
        return value
    try:
        return json.dumps(
            _jsonable(value),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError):
        return repr(value)


def _values_equal(before: Any, after: Any) -> bool:
    """Compare parameter values; numbers use an absolute 1e-9 tolerance."""

    if isinstance(before, Mapping) and isinstance(after, Mapping):
        if set(before.keys()) != set(after.keys()):
            return False
        return all(_values_equal(before[key], after[key]) for key in before)
    if isinstance(before, (list, tuple)) and isinstance(after, (list, tuple)):
        if len(before) != len(after):
            return False
        return all(_values_equal(left, right) for left, right in zip(before, after))
    if isinstance(before, bool) or isinstance(after, bool):
        return isinstance(before, bool) and isinstance(after, bool) and before == after
    if isinstance(before, (int, float)) and isinstance(after, (int, float)):
        if isinstance(before, int) and isinstance(after, int):
            return before == after
        try:
            return abs(float(before) - float(after)) <= NUMERIC_TOLERANCE
        except (OverflowError, ValueError):
            return False
    if type(before) is not type(after):
        return False
    return before == after


# ---------------------------------------------------------------------------
# Shared JSON helpers
# ---------------------------------------------------------------------------


def _reject_json_constant(name: str) -> Any:
    raise ValueError(f"non-finite JSON constant {name!r} is not supported")


def _load_json_text(text: str) -> tuple[Any, dict[str, Any] | None]:
    cleaned = text.lstrip("\ufeff")
    try:
        return json.loads(cleaned, parse_constant=_reject_json_constant), None
    except json.JSONDecodeError as exc:
        return None, _issue(
            "json_parse_error",
            f"{exc.msg} (line {exc.lineno}, column {exc.colno})",
            line=exc.lineno,
            column=exc.colno,
        )
    except RecursionError:
        return None, _issue("json_nesting_too_deep", "JSON document is nested too deeply")
    except ValueError as exc:
        return None, _issue("json_parse_error", str(exc))


def _load_list_container(
    text: Any, list_key: str
) -> tuple[list[Any] | None, str, dict[str, Any] | None]:
    """Load ``{"<list_key>": [...]}`` or a top-level list; return base pointer."""

    if not isinstance(text, str):
        return (
            None,
            "",
            _issue("invalid_text", f"expected a str document, got {type(text).__name__}"),
        )
    if len(text) > MAX_DOCUMENT_CHARS:
        return (
            None,
            "",
            _issue(
                "document_too_large",
                f"document has {len(text)} characters; limit is {MAX_DOCUMENT_CHARS}",
            ),
        )
    data, error = _load_json_text(text)
    if error is not None:
        return None, "", error
    if isinstance(data, list):
        return data, "", None
    if isinstance(data, Mapping):
        if list_key not in data:
            return (
                None,
                "",
                _issue(
                    f"missing_{list_key}",
                    f"JSON object has no {list_key!r} list",
                ),
            )
        items = data[list_key]
        if not isinstance(items, list):
            return (
                None,
                "",
                _issue(
                    f"{list_key}_not_a_list",
                    f"JSON {list_key!r} must be a list, got {type(items).__name__}",
                ),
            )
        return items, "/" + _ptr_escape(list_key), None
    return (
        None,
        "",
        _issue(
            "top_level_not_list_or_object",
            f"expected a JSON list or object, got {type(data).__name__}",
        ),
    )


def _ptr_escape(token: Any) -> str:
    return str(token).replace("~", "~0").replace("/", "~1")


def _first_present(mapping: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in mapping:
            return mapping[key]
    return _MISSING


def _coerce_id(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and math.isfinite(value):
        return _value_text(value)
    return None


def _coerce_label(value: Any) -> tuple[str | None, str | None]:
    """Coerce a status value to a trimmed string (or None) plus a problem note."""

    if value is None:
        return None, None
    if isinstance(value, str):
        text = value.strip()
        return (text or None), None
    if isinstance(value, bool):
        return ("true" if value else "false"), None
    if isinstance(value, (int, float)) and math.isfinite(value):
        return _value_text(value), None
    return None, f"expected a string, got {type(value).__name__}"


def _coerce_statement(value: Any) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, str):
        return value.strip(), None
    if isinstance(value, bool):
        return ("true" if value else "false"), "non-string statement converted to text"
    if isinstance(value, (int, float)) and math.isfinite(value):
        return _value_text(value), "non-string statement converted to text"
    return None, f"expected a string, got {type(value).__name__}"


# ---------------------------------------------------------------------------
# Claims
# ---------------------------------------------------------------------------


def _extract_claims_full(text: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "error": None,
        "claims": [],
        "unresolved": [],
        "truncated": False,
    }
    items, base_pointer, error = _load_list_container(text, "claims")
    if error is not None:
        result["error"] = error
        result["unresolved"] = [dict(error)]
        return result
    assert items is not None
    result["ok"] = True
    seen: set[str] = set()
    for index, entry in enumerate(items):
        pointer = f"{base_pointer}/{index}"
        if len(result["claims"]) >= MAX_CLAIMS:
            result["truncated"] = True
            result["unresolved"].append(
                _issue(
                    "claims_truncated",
                    f"only the first {MAX_CLAIMS} valid claims were extracted "
                    f"(list has {len(items)} entries)",
                    index=index,
                    pointer=pointer,
                )
            )
            break
        if not isinstance(entry, Mapping):
            result["unresolved"].append(
                _issue(
                    "invalid_claim_entry",
                    f"claim entry must be an object, got {type(entry).__name__}",
                    index=index,
                    pointer=pointer,
                )
            )
            continue
        raw_id = _first_present(entry, ("claim_id", "id", "key"))
        claim_id = _coerce_id(raw_id) if raw_id is not _MISSING else None
        if not claim_id:
            result["unresolved"].append(
                _issue(
                    "missing_claim_id",
                    f"claim entry at {pointer} has no usable claim_id/id/key",
                    index=index,
                    pointer=pointer,
                )
            )
            continue
        if claim_id in seen:
            result["unresolved"].append(
                _issue(
                    "duplicate_claim_id",
                    f"duplicate claim_id {claim_id!r} at {pointer}; keeping the first occurrence",
                    claim_id=claim_id,
                    index=index,
                    pointer=pointer,
                )
            )
            continue
        seen.add(claim_id)
        raw_status = _first_present(entry, ("status", "state"))
        status, status_problem = (
            _coerce_label(raw_status) if raw_status is not _MISSING else (None, None)
        )
        if status_problem:
            result["unresolved"].append(
                _issue(
                    "invalid_claim_status",
                    f"claim {claim_id!r} status: {status_problem}",
                    claim_id=claim_id,
                    index=index,
                    pointer=pointer,
                )
            )
        raw_statement = _first_present(
            entry, ("statement", "text", "claim", "description")
        )
        statement, statement_problem = (
            _coerce_statement(raw_statement)
            if raw_statement is not _MISSING
            else (None, None)
        )
        if statement_problem:
            result["unresolved"].append(
                _issue(
                    "invalid_claim_statement",
                    f"claim {claim_id!r} statement: {statement_problem}",
                    claim_id=claim_id,
                    index=index,
                    pointer=pointer,
                )
            )
        result["claims"].append(
            {
                "claim_id": claim_id,
                "status": status,
                "statement": statement,
                "pointer": pointer,
                "locator": f"pointer={pointer}",
            }
        )
    return result


def extract_claims(text: Any) -> dict[str, Any]:
    """Extract claims from claims JSON.

    Returns ``{"ok", "error", "claims", "count", "unresolved", "truncated"}``;
    each claim is ``{"claim_id", "status", "statement", "pointer", "locator"}``.
    """

    full = _extract_claims_full(text)
    claims: list[dict[str, Any]] = []
    clipped = False
    for claim in full["claims"]:
        statement = claim["statement"]
        clipped_statement = _clip_text(statement, MAX_TEXT_LENGTH)
        if clipped_statement != statement:
            clipped = True
        claims.append(
            {
                "claim_id": claim["claim_id"],
                "status": claim["status"],
                "statement": clipped_statement,
                "pointer": claim["pointer"],
                "locator": claim["locator"],
            }
        )
    return {
        "ok": full["ok"],
        "error": full["error"],
        "claims": claims,
        "count": len(claims),
        "unresolved": _cap_issues(full["unresolved"]),
        "truncated": bool(full["truncated"] or clipped),
    }


def compare_claims(
    previous_text: Any,
    current_text: Any,
    *,
    path: Any = "",
    previous_round_id: Any = "",
    current_round_id: Any = "",
) -> dict[str, Any]:
    """Compare claims by ``claim_id`` between two revisions of one file."""

    path_text = _coerce_path(path)
    previous_round = _coerce_round_id(previous_round_id)
    current_round = _coerce_round_id(current_round_id)
    previous = _extract_claims_full(previous_text)
    current = _extract_claims_full(current_text)
    unresolved = _combine_issues(previous["unresolved"], current["unresolved"])
    result: dict[str, Any] = {
        "ok": bool(previous["ok"] and current["ok"]),
        "version": STRUCTURED_RESEARCH_VERSION,
        "path": path_text,
        "previous_round_id": previous_round,
        "current_round_id": current_round,
        "changes": [],
        "added_claims": [],
        "removed_claims": [],
        "unresolved": [],
        "truncated": bool(previous["truncated"] or current["truncated"]),
        "count_before": len(previous["claims"]),
        "count_after": len(current["claims"]),
    }
    if not result["ok"]:
        result["unresolved"] = _cap_issues(unresolved)
        return result

    previous_map = {claim["claim_id"]: claim for claim in previous["claims"]}
    current_map = {claim["claim_id"]: claim for claim in current["claims"]}
    changes: list[dict[str, Any]] = []
    clipped = False
    for claim_id, before in previous_map.items():
        after = current_map.get(claim_id)
        if after is None:
            continue
        status_changed = before["status"] != after["status"]
        statement_changed = _norm_text(before["statement"]) != _norm_text(
            after["statement"]
        )
        if not (status_changed or statement_changed):
            continue
        if status_changed and statement_changed:
            change = "status_and_statement_changed"
        elif status_changed:
            change = "status_changed"
        else:
            change = "statement_changed"
        before_statement = _clip_text(before["statement"], MAX_TEXT_LENGTH)
        after_statement = _clip_text(after["statement"], MAX_TEXT_LENGTH)
        if before_statement != before["statement"] or after_statement != after["statement"]:
            clipped = True
        changes.append(
            {
                "claim_id": claim_id,
                "change": change,
                "before_status": before["status"],
                "after_status": after["status"],
                "before_statement": before_statement,
                "after_statement": after_statement,
                "path": path_text,
                "locator": after["locator"],
                "previous_locator": before["locator"],
                "source": "structured_claims",
                "previous_round_id": previous_round,
                "current_round_id": current_round,
            }
        )
    added = [cid for cid in current_map if cid not in previous_map]
    removed = [cid for cid in previous_map if cid not in current_map]
    compare_issues: list[dict[str, Any]] = []
    changes, change_capped = _cap_list(changes, MAX_CHANGES)
    added, added_capped = _cap_list(added, MAX_CHANGES)
    removed, removed_capped = _cap_list(removed, MAX_CHANGES)
    if change_capped or added_capped or removed_capped:
        result["truncated"] = True
        compare_issues.append(
            _issue(
                "claim_diff_truncated",
                f"claim comparison lists are capped at {MAX_CHANGES} entries",
            )
        )
    result["changes"] = changes
    result["added_claims"] = added
    result["removed_claims"] = removed
    result["truncated"] = bool(result["truncated"] or clipped)
    result["unresolved"] = _cap_issues(unresolved + compare_issues)
    return result


# ---------------------------------------------------------------------------
# Questions
# ---------------------------------------------------------------------------


def _note_text(entry: Any) -> tuple[str | None, str | None]:
    """Return ``(text, problem)`` for one note entry."""

    if isinstance(entry, str):
        return entry.strip(), None
    if isinstance(entry, Mapping):
        for key in ("text", "note", "statement"):
            if key in entry:
                value = entry[key]
                if isinstance(value, str):
                    return value.strip(), None
                if value is None:
                    return None, f"object {key!r} is null"
                return None, f"object {key!r} must be a string, got {type(value).__name__}"
        return None, "note object has no text/note/statement field"
    if isinstance(entry, bool):
        return None, f"unsupported note value {_value_text(entry)!r}"
    if isinstance(entry, (int, float)):
        return None, f"unsupported note value {_preview_scalar(entry)}"
    if entry is None:
        return None, "unsupported note value null"
    return None, f"unsupported note value of type {type(entry).__name__}"


def _preview_scalar(value: Any) -> str:
    try:
        text = _value_text(value)
    except Exception:  # pragma: no cover - defensive
        text = repr(value)
    return _clip_text(text, 80) or ""


def _extract_note_entries(value: Any, *, field: str) -> tuple[list[str], list[str]]:
    """Split a notes/unresolved_notes field into texts and parse problems."""

    notes: list[str] = []
    problems: list[str] = []
    prefix = field
    if value is None:
        return notes, problems
    if isinstance(value, list):
        entries = value
    elif isinstance(value, (str, Mapping)):
        entries = [value]
    else:
        problems.append(f"{prefix} field has unsupported type {type(value).__name__}")
        return notes, problems
    for index, entry in enumerate(entries):
        text, problem = _note_text(entry)
        if text is not None:
            if text:
                notes.append(text)
            continue
        problems.append(f"{prefix}[{index}]: {problem}")
    return notes, problems


def _extract_question_notes(entry: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    notes: list[str] = []
    unresolved_notes: list[str] = []
    notes_value = _first_present(entry, ("notes", "updates", "history"))
    if notes_value is not _MISSING:
        parsed, problems = _extract_note_entries(notes_value, field="notes")
        notes.extend(parsed)
        unresolved_notes.extend(problems)
    if "unresolved_notes" in entry:
        parsed, problems = _extract_note_entries(
            entry["unresolved_notes"], field="unresolved_notes"
        )
        unresolved_notes.extend(parsed)
        unresolved_notes.extend(problems)
    return notes, unresolved_notes


def _normalised_status(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"[\s-]+", "_", value.strip().lower())


def _question_is_open(entry: Mapping[str, Any], status: str | None) -> bool:
    if status is not None:
        return _normalised_status(status) in OPEN_QUESTION_STATUSES
    resolved = entry.get("resolved", _MISSING)
    if isinstance(resolved, bool):
        return not resolved
    open_flag = entry.get("open", _MISSING)
    if isinstance(open_flag, bool):
        return open_flag
    return False


def _extract_questions_full(text: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "error": None,
        "questions": [],
        "unresolved": [],
        "truncated": False,
    }
    items, base_pointer, error = _load_list_container(text, "questions")
    if error is not None:
        result["error"] = error
        result["unresolved"] = [dict(error)]
        return result
    assert items is not None
    result["ok"] = True
    seen: set[str] = set()
    for index, entry in enumerate(items):
        pointer = f"{base_pointer}/{index}"
        if len(result["questions"]) >= MAX_QUESTIONS:
            result["truncated"] = True
            result["unresolved"].append(
                _issue(
                    "questions_truncated",
                    f"only the first {MAX_QUESTIONS} valid questions were extracted "
                    f"(list has {len(items)} entries)",
                    index=index,
                    pointer=pointer,
                )
            )
            break
        if not isinstance(entry, Mapping):
            result["unresolved"].append(
                _issue(
                    "invalid_question_entry",
                    f"question entry must be an object, got {type(entry).__name__}",
                    index=index,
                    pointer=pointer,
                )
            )
            continue
        raw_id = _first_present(entry, ("question_id", "id", "key"))
        question_id = _coerce_id(raw_id) if raw_id is not _MISSING else None
        if not question_id:
            result["unresolved"].append(
                _issue(
                    "missing_question_id",
                    f"question entry at {pointer} has no usable question_id/id/key",
                    index=index,
                    pointer=pointer,
                )
            )
            continue
        if question_id in seen:
            result["unresolved"].append(
                _issue(
                    "duplicate_question_id",
                    f"duplicate question_id {question_id!r} at {pointer}; keeping the first occurrence",
                    question_id=question_id,
                    index=index,
                    pointer=pointer,
                )
            )
            continue
        seen.add(question_id)
        raw_status = _first_present(entry, ("status", "state"))
        status, status_problem = (
            _coerce_label(raw_status) if raw_status is not _MISSING else (None, None)
        )
        if status_problem:
            result["unresolved"].append(
                _issue(
                    "invalid_question_status",
                    f"question {question_id!r} status: {status_problem}",
                    question_id=question_id,
                    index=index,
                    pointer=pointer,
                )
            )
        is_open = _question_is_open(entry, status)
        notes, unresolved_notes = _extract_question_notes(entry)
        if len(notes) > MAX_NOTES_PER_QUESTION:
            omitted = len(notes) - MAX_NOTES_PER_QUESTION
            notes = notes[:MAX_NOTES_PER_QUESTION]
            unresolved_notes.append(
                f"note cap: {omitted} additional note(s) beyond {MAX_NOTES_PER_QUESTION} omitted"
            )
            result["truncated"] = True
        result["questions"].append(
            {
                "question_id": question_id,
                "status": status,
                "open": is_open,
                "notes": notes,
                "unresolved_notes": unresolved_notes,
                "pointer": pointer,
                "locator": f"pointer={pointer}",
            }
        )
    return result


def extract_questions(text: Any) -> dict[str, Any]:
    """Extract questions and their note histories from questions JSON."""

    full = _extract_questions_full(text)
    questions: list[dict[str, Any]] = []
    clipped = False
    for question in full["questions"]:
        notes: list[str] = []
        for note in question["notes"]:
            clipped_note = _clip_text(note, MAX_NOTE_LENGTH)
            if clipped_note != note:
                clipped = True
            notes.append(clipped_note or "")
        unresolved_notes: list[str] = []
        for note in question["unresolved_notes"]:
            clipped_note = _clip_text(note, MAX_NOTE_LENGTH)
            if clipped_note != note:
                clipped = True
            unresolved_notes.append(clipped_note or "")
        questions.append(
            {
                "question_id": question["question_id"],
                "status": question["status"],
                "open": question["open"],
                "notes": notes,
                "unresolved_notes": unresolved_notes,
                "pointer": question["pointer"],
                "locator": question["locator"],
            }
        )
    return {
        "ok": full["ok"],
        "error": full["error"],
        "questions": questions,
        "count": len(questions),
        "unresolved": _cap_issues(full["unresolved"]),
        "truncated": bool(full["truncated"] or clipped),
    }


def _added_texts(previous: list[str], current: list[str]) -> list[str]:
    """Multiset difference preserving current order (whitespace-normalised)."""

    remaining = Counter(_norm_text(text) for text in previous)
    added: list[str] = []
    for text in current:
        key = _norm_text(text)
        if remaining.get(key, 0) > 0:
            remaining[key] -= 1
        else:
            added.append(text)
    return added


def _question_change_entry(
    question_id: str,
    change: str,
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
    *,
    path: str,
    previous_round: str,
    current_round: str,
) -> dict[str, Any]:
    return {
        "question_id": question_id,
        "change": change,
        "status_before": before["status"] if before is not None else None,
        "status_after": after["status"] if after is not None else None,
        "open_before": before["open"] if before is not None else None,
        "open_after": after["open"] if after is not None else None,
        "path": path,
        "locator": after["locator"] if after is not None else None,
        "previous_locator": before["locator"] if before is not None else None,
        "source": "structured_questions",
        "previous_round_id": previous_round,
        "current_round_id": current_round,
    }


def compare_questions(
    previous_text: Any,
    current_text: Any,
    *,
    path: Any = "",
    previous_round_id: Any = "",
    current_round_id: Any = "",
) -> dict[str, Any]:
    """Compare two revisions of a questions file.

    ``persistent`` lists questions that are open in both revisions and gained at
    least one note (or unresolved note) in the current revision.  ``resolved``
    lists ids that moved from open to not open; ``opened`` lists current open
    ids that were absent or not open before.  ``changes`` records status/open
    transitions plus added/removed question ids.  Newly opened questions are
    never ``persistent``, and resolved questions are never ``persistent``.
    """

    path_text = _coerce_path(path)
    previous_round = _coerce_round_id(previous_round_id)
    current_round = _coerce_round_id(current_round_id)
    previous = _extract_questions_full(previous_text)
    current = _extract_questions_full(current_text)
    unresolved = _combine_issues(previous["unresolved"], current["unresolved"])
    result: dict[str, Any] = {
        "ok": bool(previous["ok"] and current["ok"]),
        "version": STRUCTURED_RESEARCH_VERSION,
        "path": path_text,
        "previous_round_id": previous_round,
        "current_round_id": current_round,
        "persistent": [],
        "changes": [],
        "resolved": [],
        "opened": [],
        "unresolved": [],
        "truncated": bool(previous["truncated"] or current["truncated"]),
        "count_before": len(previous["questions"]),
        "count_after": len(current["questions"]),
    }
    if not result["ok"]:
        result["unresolved"] = _cap_issues(unresolved)
        return result

    previous_map = {item["question_id"]: item for item in previous["questions"]}
    current_map = {item["question_id"]: item for item in current["questions"]}
    persistent: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    clipped = False
    for question_id, before in previous_map.items():
        after = current_map.get(question_id)
        if after is None:
            changes.append(
                _question_change_entry(
                    question_id,
                    "removed",
                    before,
                    None,
                    path=path_text,
                    previous_round=previous_round,
                    current_round=current_round,
                )
            )
            continue
        added_notes = _added_texts(before["notes"], after["notes"])
        added_unresolved = _added_texts(
            before["unresolved_notes"], after["unresolved_notes"]
        )
        if before["open"] and after["open"] and (added_notes or added_unresolved):
            shown_notes, notes_cut = _clip_text_list(added_notes, MAX_ADDED_NOTES, MAX_NOTE_LENGTH)
            shown_unresolved, unresolved_cut = _clip_text_list(
                added_unresolved, MAX_ADDED_NOTES, MAX_NOTE_LENGTH
            )
            if notes_cut or unresolved_cut:
                clipped = True
            persistent.append(
                {
                    "question_id": question_id,
                    "status_before": before["status"],
                    "status_after": after["status"],
                    "added_notes": shown_notes,
                    "note_count_before": len(before["notes"]),
                    "note_count_after": len(after["notes"]),
                    "added_unresolved_notes": shown_unresolved,
                    "truncated": bool(notes_cut or unresolved_cut),
                    "path": path_text,
                    "locator": after["locator"],
                    "previous_locator": before["locator"],
                    "source": "structured_questions",
                    "previous_round_id": previous_round,
                    "current_round_id": current_round,
                }
            )
        open_changed = before["open"] != after["open"]
        status_changed = before["status"] != after["status"]
        if open_changed or status_changed:
            if before["open"] and not after["open"]:
                change = "resolved"
            elif not before["open"] and after["open"]:
                change = "reopened"
            else:
                change = "status_changed"
            changes.append(
                _question_change_entry(
                    question_id,
                    change,
                    before,
                    after,
                    path=path_text,
                    previous_round=previous_round,
                    current_round=current_round,
                )
            )
    for question_id, after in current_map.items():
        if question_id not in previous_map:
            changes.append(
                _question_change_entry(
                    question_id,
                    "added",
                    None,
                    after,
                    path=path_text,
                    previous_round=previous_round,
                    current_round=current_round,
                )
            )
    resolved = [
        question_id
        for question_id, before in previous_map.items()
        if question_id in current_map
        and before["open"]
        and not current_map[question_id]["open"]
    ]
    opened: list[str] = []
    for question_id, after in current_map.items():
        if not after["open"]:
            continue
        if question_id not in previous_map or not previous_map[question_id]["open"]:
            opened.append(question_id)

    compare_issues: list[dict[str, Any]] = []
    persistent, persistent_capped = _cap_list(persistent, MAX_CHANGES)
    changes, changes_capped = _cap_list(changes, MAX_CHANGES)
    resolved, resolved_capped = _cap_list(resolved, MAX_CHANGES)
    opened, opened_capped = _cap_list(opened, MAX_CHANGES)
    if persistent_capped or changes_capped or resolved_capped or opened_capped:
        result["truncated"] = True
        compare_issues.append(
            _issue(
                "question_diff_truncated",
                f"question comparison lists are capped at {MAX_CHANGES} entries",
            )
        )
    result["persistent"] = persistent
    result["changes"] = changes
    result["resolved"] = resolved
    result["opened"] = opened
    result["truncated"] = bool(result["truncated"] or clipped)
    result["unresolved"] = _cap_issues(unresolved + compare_issues)
    return result


def _clip_text_list(texts: list[str], max_count: int, max_len: int) -> tuple[list[str], bool]:
    truncated = len(texts) > max_count
    clipped: list[str] = []
    for text in texts[:max_count]:
        clipped_text = _clip_text(text, max_len)
        if clipped_text != text:
            truncated = True
        clipped.append(clipped_text or "")
    return clipped, truncated


# ---------------------------------------------------------------------------
# Parameter documents: shared pieces
# ---------------------------------------------------------------------------

_FORMAT_BY_SUFFIX = {
    ".json": "json",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".md": "markdown",
    ".markdown": "markdown",
}


class _ParameterSink:
    def __init__(self) -> None:
        self.parameters: list[dict[str, Any]] = []
        self.unresolved: list[dict[str, Any]] = []
        self.notes: list[dict[str, Any]] = []
        self.truncated = False
        self._overflow_reported = False

    def add(
        self,
        key: str,
        value: Any,
        *,
        pointer: str | None,
        locator: str,
        line: int | None,
    ) -> None:
        if len(self.parameters) >= MAX_PARAMETERS:
            self.truncated = True
            if not self._overflow_reported:
                self._overflow_reported = True
                self.unresolved.append(
                    _issue(
                        "parameters_truncated",
                        f"only the first {MAX_PARAMETERS} parameters were extracted",
                    )
                )
            return
        safe_value = _jsonable(value)
        value_text = _value_text(safe_value)
        clipped = _clip_text(value_text, MAX_VALUE_TEXT_LENGTH)
        if clipped != value_text:
            self.notes.append(
                _issue(
                    "value_text_truncated",
                    f"value_text for parameter {key!r} was clipped to "
                    f"{MAX_VALUE_TEXT_LENGTH} characters",
                    key=key,
                )
            )
        self.parameters.append(
            {
                "key": key,
                "value": safe_value,
                "value_text": clipped,
                "pointer": pointer,
                "locator": locator,
                "line": line,
            }
        )


def _parameter_result(
    fmt: str,
    *,
    ok: bool,
    parameters: list[dict[str, Any]] | None = None,
    unresolved: list[dict[str, Any]] | None = None,
    error: dict[str, Any] | None = None,
    truncated: bool = False,
    notes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    params = parameters or []
    return {
        "ok": bool(ok),
        "format": fmt,
        "parameters": params,
        "count": len(params),
        "unresolved": _cap_issues(unresolved or []),
        "error": error,
        "truncated": bool(truncated),
        "notes": _cap_issues(notes or []),
    }


def _sanitize_leaf(value: Any, *, key: str, depth: int = 0) -> tuple[Any, list[dict[str, Any]], list[dict[str, Any]]]:
    """Make a list/array parameter JSON-safe, collecting notes and issues."""

    notes: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    def walk(item: Any, level: int) -> Any:
        if level > MAX_NESTING_DEPTH:
            issues.append(
                _issue(
                    "nesting_too_deep",
                    f"parameter {key!r} exceeds nesting depth {MAX_NESTING_DEPTH}",
                    key=key,
                )
            )
            return None
        if item is None or isinstance(item, (bool, int, str)):
            return item
        if isinstance(item, float):
            if math.isfinite(item):
                return item
            issues.append(
                _issue(
                    "non_finite_number",
                    f"parameter {key!r} contains a non-finite number; kept as text",
                    key=key,
                )
            )
            return repr(item)
        if isinstance(item, (_dt.datetime, _dt.date, _dt.time)):
            notes.append(
                _issue(
                    "datetime_stringified",
                    f"parameter {key!r} contains a date/time value rendered as ISO-8601 text",
                    key=key,
                )
            )
            return item.isoformat()
        if isinstance(item, Mapping):
            return {str(k): walk(child, level + 1) for k, child in item.items()}
        if isinstance(item, (list, tuple)):
            return [walk(child, level + 1) for child in item]
        issues.append(
            _issue(
                "unsupported_value_type",
                f"parameter {key!r} contains unsupported value type {type(item).__name__}",
                key=key,
            )
        )
        return None

    if isinstance(value, Mapping):
        safe: Any = {str(k): walk(child, depth + 1) for k, child in value.items()}
    elif isinstance(value, (list, tuple)):
        safe = [walk(child, depth + 1) for child in value]
    else:
        safe = walk(value, depth + 1)
    return safe, notes, issues


def _flatten_structured(
    value: Mapping[str, Any],
    sink: _ParameterSink,
    *,
    key_prefix: str = "",
    pointer_prefix: str = "",
    depth: int = 0,
) -> None:
    """Flatten nested mappings to dot paths; lists are leaf parameter values."""

    if depth > MAX_NESTING_DEPTH:
        sink.unresolved.append(
            _issue(
                "nesting_too_deep",
                f"mapping at {pointer_prefix or '/'} exceeds nesting depth {MAX_NESTING_DEPTH}",
                pointer=pointer_prefix or "/",
            )
        )
        return
    for raw_key, child in value.items():
        key_name = str(raw_key)
        key = f"{key_prefix}.{key_name}" if key_prefix else key_name
        pointer = f"{pointer_prefix}/{_ptr_escape(key_name)}"
        if isinstance(child, Mapping):
            if not child:
                continue
            _flatten_structured(
                child,
                sink,
                key_prefix=key,
                pointer_prefix=pointer,
                depth=depth + 1,
            )
            continue
        safe_value, notes, issues = _sanitize_leaf(child, key=key)
        sink.notes.extend(notes)
        sink.unresolved.extend(issues)
        sink.add(
            key,
            safe_value,
            pointer=pointer or "/",
            locator=f"pointer={pointer or '/'}",
            line=None,
        )


def _detect_format(text: str, path: str) -> str:
    name = PurePosixPath(path).name if path else ""
    suffix = PurePosixPath(name).suffix.lower() if name else ""
    if suffix in _FORMAT_BY_SUFFIX:
        return _FORMAT_BY_SUFFIX[suffix]
    if not name or not suffix:
        return _sniff_format(text)
    return "unknown"


def _looks_tomlish(text: str) -> bool:
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.match(r"^\[\[?[A-Za-z0-9_.\-\"' ]+\]\]?\s*(?:#.*)?$", stripped):
            return True
        if re.match(r"^[A-Za-z0-9_.\-\"']+\s*=", stripped):
            return True
    return False


def _looks_yaml_mapping(text: str) -> bool:
    has_mapping = False
    for raw in text.splitlines():
        line = raw.lstrip("\ufeff")
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped in ("---", "..."):
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            return False
        if stripped.startswith("- ") or stripped == "-":
            continue
        if _split_yaml_key(stripped)[0] is not None:
            has_mapping = True
            continue
        return False
    return has_mapping


def _sniff_format(text: str) -> str:
    stripped = text.lstrip("\ufeff").strip()
    if not stripped:
        return "unknown"
    if stripped[0] in "{[":
        try:
            json.loads(stripped, parse_constant=_reject_json_constant)
            return "json"
        except (ValueError, RecursionError):
            pass
        if _looks_tomlish(stripped):
            try:
                parsed = tomllib.loads(stripped)
            except (tomllib.TOMLDecodeError, ValueError, RecursionError):
                parsed = None
            if isinstance(parsed, dict) and parsed:
                return "toml"
        return "json"
    parsed_toml: Any = None
    try:
        parsed_toml = tomllib.loads(stripped)
    except (tomllib.TOMLDecodeError, ValueError, RecursionError):
        parsed_toml = None
    if isinstance(parsed_toml, dict) and parsed_toml and _looks_tomlish(stripped):
        return "toml"
    if _looks_yaml_mapping(stripped):
        return "yaml"
    return "markdown"


# ---------------------------------------------------------------------------
# Parameter documents: Markdown key/value lines
# ---------------------------------------------------------------------------

_FENCE_OPEN_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")
_MD_FENCE_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.-]*)\s*(?::|=)\s*(.*)$")
_MD_BODY_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.-]*)\s*:\s*(.*)$")
_MD_LIST_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
_MD_PARAM_BULLET_RE = re.compile(
    r"^(?:[-*+]|\d+[.)])\s+"
    r"(?:`(?P<code>[A-Za-z_][A-Za-z0-9_.-]*)`"
    r"|\*\*(?P<bold>[A-Za-z_][A-Za-z0-9_.-]*)\*\*"
    r"|(?P<plain>[A-Za-z_][A-Za-z0-9_.-]*))"
    r"\s*[:=]\s*(?P<value>.+?)\s*$"
)
_MD_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_IGNORED_MD_KEYS = {
    "note",
    "notes",
    "nb",
    "n.b.",
    "todo",
    "fixme",
    "warning",
    "caution",
    "tip",
    "important",
    "example",
    "examples",
    "e.g.",
    "i.e.",
    "etc.",
    "vs.",
    "cf.",
}


def _strip_comment(text: str) -> str:
    """Strip an unquoted trailing ``#`` comment (requires leading whitespace)."""

    out: list[str] = []
    in_single = False
    in_double = False
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if in_double:
            if char == "\\" and index + 1 < length:
                out.append(char)
                out.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_double = False
            out.append(char)
            index += 1
            continue
        if in_single:
            if char == "'":
                if index + 1 < length and text[index + 1] == "'":
                    out.append("''")
                    index += 2
                    continue
                in_single = False
            out.append(char)
            index += 1
            continue
        if char == '"':
            in_double = True
            out.append(char)
            index += 1
            continue
        if char == "'":
            in_single = True
            out.append(char)
            index += 1
            continue
        if char == "#" and (index == 0 or text[index - 1] in " \t"):
            break
        out.append(char)
        index += 1
    return "".join(out)


def _ignored_md_key(key: str) -> bool:
    lowered = key.lower()
    if lowered in _IGNORED_MD_KEYS:
        return True
    if re.fullmatch(r"(?:notes?|todo|fixme)[_-]?\d+", lowered):
        return True
    return False


def _match_fence_open(raw: str) -> tuple[str, int] | None:
    match = _FENCE_OPEN_RE.match(raw)
    if not match:
        return None
    fence = match.group(2)
    char = fence[0]
    if char == "`" and "`" in match.group(3):
        return None
    return char, len(fence)


def _match_fence_close(raw: str, fence: tuple[str, int]) -> bool:
    char, length = fence
    stripped = raw.strip()
    if not stripped:
        return False
    if stripped[0] != char:
        return False
    if set(stripped) != {char}:
        return False
    return len(stripped) >= length


def _skip_markdown_body_line(stripped: str) -> bool:
    if stripped.startswith("#"):
        return True
    if stripped.startswith(">"):
        return True
    if stripped.startswith("<"):
        return True
    if "|" in stripped:
        return True
    if _MD_LIST_RE.match(stripped):
        return True
    if _MD_SCHEME_RE.match(stripped):
        return True
    if stripped.lower().startswith("www."):
        return True
    if stripped.startswith(("//", "mailto:")):
        return True
    if re.fullmatch(r"[-*_]{3,}", stripped.replace(" ", "")):
        return True
    if stripped.startswith("[^"):
        return True
    return False


def _try_single_quoted(text: str) -> str | None:
    if not text or text[0] != "'":
        return None
    out: list[str] = []
    index = 1
    closed = False
    while index < len(text):
        char = text[index]
        if char == "'":
            if index + 1 < len(text) and text[index + 1] == "'":
                out.append("'")
                index += 2
                continue
            closed = True
            index += 1
            break
        out.append(char)
        index += 1
    if not closed or text[index:].strip():
        return None
    return "".join(out)


def _parse_markdown_scalar(text: str) -> tuple[Any, str | None]:
    """Parse a Markdown parameter value; returns ``(value, problem_kind)``."""

    if text == "":
        return None, None
    first = text[0]
    if first == '"':
        try:
            value, end = json.JSONDecoder().raw_decode(text)
        except json.JSONDecodeError:
            return text, None
        if isinstance(value, str) and not text[end:].strip():
            return value, None
        return text, None
    if first == "'":
        parsed = _try_single_quoted(text)
        if parsed is not None:
            return parsed, None
        return text, None
    lowered = text.lower()
    if lowered == "true":
        return True, None
    if lowered == "false":
        return False, None
    if lowered in ("null", "~"):
        return None, None
    if _INT_RE.match(text):
        return int(text), None
    if _FLOAT_RE.match(text):
        value = float(text)
        if math.isfinite(value):
            return value, None
        return text, "non_finite_number"
    return text, None


def _add_markdown_parameter(
    sink: _ParameterSink,
    seen: dict[str, int],
    key: str,
    raw_value: str,
    line: int,
) -> None:
    if key in seen:
        sink.unresolved.append(
            _issue(
                "duplicate_parameter_key",
                f"parameter {key!r} at line {line} duplicates line {seen[key]}; "
                "keeping the first occurrence",
                key=key,
                line=line,
                first_line=seen[key],
            )
        )
        return
    value_text = _strip_comment(raw_value).strip()
    value, problem = _parse_markdown_scalar(value_text)
    if problem:
        sink.unresolved.append(
            _issue(
                problem,
                f"parameter {key!r} at line {line} has a non-finite numeric "
                "literal; kept as text",
                key=key,
                line=line,
            )
        )
    seen[key] = line
    sink.add(key, value, pointer=None, locator=f"line={line}", line=line)


def _extract_markdown_parameters(text: str) -> dict[str, Any]:
    sink = _ParameterSink()
    seen: dict[str, int] = {}
    fence: tuple[str, int] | None = None
    fence_line = 0
    for lineno, raw in enumerate(text.splitlines(), start=1):
        if lineno == 1:
            raw = raw.lstrip("\ufeff")
        if fence is not None:
            if _match_fence_close(raw, fence):
                fence = None
                continue
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                continue
            match = _MD_FENCE_KEY_RE.match(stripped)
            if match:
                key = match.group(1)
                if _ignored_md_key(key):
                    continue
                _add_markdown_parameter(sink, seen, key, match.group(2), lineno)
            continue
        opened = _match_fence_open(raw)
        if opened is not None:
            fence = opened
            fence_line = lineno
            continue
        stripped = raw.strip()
        if not stripped:
            continue
        bullet = _MD_PARAM_BULLET_RE.match(stripped)
        if bullet:
            key = (
                bullet.group("code")
                or bullet.group("bold")
                or bullet.group("plain")
                or ""
            )
            explicit = bool(bullet.group("code") or bullet.group("bold"))
            if key and explicit:
                if not _ignored_md_key(key):
                    _add_markdown_parameter(
                        sink, seen, key, bullet.group("value"), lineno
                    )
                continue
        if _skip_markdown_body_line(stripped):
            continue
        match = _MD_BODY_KEY_RE.match(stripped)
        if not match:
            continue
        key = match.group(1)
        if "_" not in key and "." not in key:
            continue
        if _ignored_md_key(key):
            continue
        _add_markdown_parameter(sink, seen, key, match.group(2), lineno)
    if fence is not None:
        sink.unresolved.append(
            _issue(
                "unclosed_code_fence",
                f"code fence started at line {fence_line} was not closed; "
                "remaining lines were parsed as fenced content",
                line=fence_line,
            )
        )
    return _parameter_result(
        "markdown",
        ok=True,
        parameters=sink.parameters,
        unresolved=sink.unresolved,
        notes=sink.notes,
        truncated=sink.truncated,
    )


# ---------------------------------------------------------------------------
# Parameter documents: JSON / TOML
# ---------------------------------------------------------------------------


def _extract_json_parameters(text: str) -> dict[str, Any]:
    data, error = _load_json_text(text)
    if error is not None:
        return _parameter_result("json", ok=False, unresolved=[error], error=error)
    if not isinstance(data, Mapping):
        error = _issue(
            "top_level_not_object",
            f"parameter JSON must be an object, got {type(data).__name__}",
        )
        return _parameter_result("json", ok=False, unresolved=[error], error=error)
    sink = _ParameterSink()
    _flatten_structured(data, sink)
    return _parameter_result(
        "json",
        ok=True,
        parameters=sink.parameters,
        unresolved=sink.unresolved,
        notes=sink.notes,
        truncated=sink.truncated,
    )


def _extract_toml_parameters(text: str) -> dict[str, Any]:
    try:
        data = tomllib.loads(text.lstrip("\ufeff"))
    except tomllib.TOMLDecodeError as exc:
        extra: dict[str, Any] = {}
        line = getattr(exc, "lineno", None)
        column = getattr(exc, "colno", None)
        if isinstance(line, int):
            extra["line"] = line
        if isinstance(column, int):
            extra["column"] = column
        error = _issue("toml_parse_error", str(exc), **extra)
        return _parameter_result("toml", ok=False, unresolved=[error], error=error)
    except (ValueError, RecursionError) as exc:
        error = _issue("toml_parse_error", str(exc))
        return _parameter_result("toml", ok=False, unresolved=[error], error=error)
    sink = _ParameterSink()
    if isinstance(data, Mapping):
        _flatten_structured(data, sink)
    return _parameter_result(
        "toml",
        ok=True,
        parameters=sink.parameters,
        unresolved=sink.unresolved,
        notes=sink.notes,
        truncated=sink.truncated,
    )


# ---------------------------------------------------------------------------
# Parameter documents: minimal YAML subset
# ---------------------------------------------------------------------------

_INT_RE = re.compile(r"^[-+]?\d+$")
_HEX_RE = re.compile(r"^[-+]?0x[0-9a-fA-F]+$")
_OCT_RE = re.compile(r"^[-+]?0o[0-7]+$")
_FLOAT_RE = re.compile(
    r"^[-+]?(?:(?:\d+\.\d*|\.\d+)(?:[eE][-+]?\d+)?|\d+[eE][-+]?\d+)$"
)


class _YamlError(Exception):
    def __init__(self, kind: str, message: str, line: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.line = line
        self.message = message


def _num_token(text: str, *, allow_hex: bool) -> tuple[Any, str | None]:
    """Parse a YAML numeric token; returns ``(value, kind)``."""

    if _INT_RE.match(text):
        return int(text), None
    if allow_hex and _HEX_RE.match(text):
        return int(text, 16), None
    if allow_hex and _OCT_RE.match(text):
        return int(text, 8), None
    if _FLOAT_RE.match(text):
        value = float(text)
        if math.isfinite(value):
            return value, None
        return None, "non_finite"
    return None, "not_numeric"


def _split_flow_items(inner: str, lineno: int) -> list[str]:
    items: list[str] = []
    buffer: list[str] = []
    depth = 0
    in_single = False
    in_double = False
    index = 0
    length = len(inner)
    while index < length:
        char = inner[index]
        if in_double:
            buffer.append(char)
            if char == "\\" and index + 1 < length:
                buffer.append(inner[index + 1])
                index += 2
                continue
            if char == '"':
                in_double = False
            index += 1
            continue
        if in_single:
            buffer.append(char)
            if char == "'":
                if index + 1 < length and inner[index + 1] == "'":
                    buffer.append("'")
                    index += 2
                    continue
                in_single = False
            index += 1
            continue
        if char == '"':
            in_double = True
            buffer.append(char)
        elif char == "'":
            in_single = True
            buffer.append(char)
        elif char in "[{":
            depth += 1
            buffer.append(char)
        elif char in "]}":
            depth -= 1
            if depth < 0:
                raise _YamlError(
                    "yaml_invalid_flow_list",
                    f"unbalanced flow sequence at line {lineno}",
                    lineno,
                )
            buffer.append(char)
        elif char == "," and depth == 0:
            items.append("".join(buffer))
            buffer = []
        else:
            buffer.append(char)
        index += 1
    if in_single or in_double:
        raise _YamlError(
            "yaml_invalid_quoted_scalar",
            f"unterminated quoted scalar in flow sequence at line {lineno}",
            lineno,
        )
    if depth != 0:
        raise _YamlError(
            "yaml_invalid_flow_list",
            f"unbalanced flow sequence at line {lineno}",
            lineno,
        )
    items.append("".join(buffer))
    if items and items[-1].strip() == "":
        items.pop()  # YAML allows a trailing comma in flow sequences.
    if any(not item.strip() for item in items):
        raise _YamlError(
            "yaml_invalid_flow_list",
            f"empty item in flow sequence at line {lineno}",
            lineno,
        )
    return items


def _parse_single_quoted(text: str, lineno: int) -> str:
    if not text or text[0] != "'":
        raise _YamlError(
            "yaml_invalid_quoted_scalar",
            f"invalid single-quoted scalar at line {lineno}",
            lineno,
        )
    out: list[str] = []
    index = 1
    closed = False
    while index < len(text):
        char = text[index]
        if char == "'":
            if index + 1 < len(text) and text[index + 1] == "'":
                out.append("'")
                index += 2
                continue
            closed = True
            index += 1
            break
        out.append(char)
        index += 1
    if not closed:
        raise _YamlError(
            "yaml_invalid_quoted_scalar",
            f"unterminated single-quoted scalar at line {lineno}",
            lineno,
        )
    if text[index:].strip():
        raise _YamlError(
            "yaml_trailing_content",
            f"unexpected text after single-quoted scalar at line {lineno}",
            lineno,
        )
    return "".join(out)


def _parse_flow_list(text: str, lineno: int, *, depth: int) -> list[Any]:
    if not text.endswith("]"):
        raise _YamlError(
            "yaml_invalid_flow_list",
            f"unterminated flow sequence at line {lineno}",
            lineno,
        )
    if depth > MAX_NESTING_DEPTH:
        raise _YamlError(
            "yaml_nesting_too_deep",
            f"flow sequence at line {lineno} exceeds nesting depth {MAX_NESTING_DEPTH}",
            lineno,
        )
    inner = text[1:-1].strip()
    if inner == "":
        return []
    values: list[Any] = []
    for raw_item in _split_flow_items(inner, lineno):
        item = raw_item.strip()
        if item.startswith("{"):
            raise _YamlError(
                "yaml_unsupported_flow_mapping",
                f"flow mappings are not supported (line {lineno})",
                lineno,
            )
        if item and item[0] not in "\"'[":
            key_part, _value_part = _split_yaml_key(item)
            if key_part is not None:
                raise _YamlError(
                    "yaml_unsupported_flow_mapping",
                    f"mapping items in flow sequences are not supported (line {lineno})",
                    lineno,
                )
        values.append(_parse_yaml_scalar(item, lineno, depth=depth + 1))
    return values


def _parse_yaml_scalar(raw: str, lineno: int, *, depth: int = 0) -> Any:
    text = _strip_comment(raw).strip()
    if text == "":
        return None
    first = text[0]
    if first in "&*!":
        raise _YamlError(
            "yaml_unsupported_anchor_alias_tag",
            f"anchors, aliases and tags are not supported (line {lineno})",
            lineno,
        )
    if first in "|>":
        raise _YamlError(
            "yaml_unsupported_block_scalar",
            f"block scalars are not supported (line {lineno})",
            lineno,
        )
    if first == "{":
        raise _YamlError(
            "yaml_unsupported_flow_mapping",
            f"flow mappings are not supported (line {lineno})",
            lineno,
        )
    if first == "[":
        return _parse_flow_list(text, lineno, depth=depth)
    if first == '"':
        try:
            value, end = json.JSONDecoder().raw_decode(text)
        except json.JSONDecodeError as exc:
            raise _YamlError(
                "yaml_invalid_quoted_scalar",
                f"invalid double-quoted scalar at line {lineno}: {exc.msg}",
                lineno,
            ) from exc
        if not isinstance(value, str) or text[end:].strip():
            raise _YamlError(
                "yaml_invalid_quoted_scalar",
                f"invalid double-quoted scalar at line {lineno}",
                lineno,
            )
        return value
    if first == "'":
        return _parse_single_quoted(text, lineno)
    if first in "@`%":
        raise _YamlError(
            "yaml_unsupported_scalar",
            f"plain scalar cannot start with {first!r} (line {lineno})",
            lineno,
        )
    if first in "]},":
        raise _YamlError(
            "yaml_unsupported_scalar",
            f"unexpected flow indicator {first!r} at line {lineno}",
            lineno,
        )
    if ": " in text:
        raise _YamlError(
            "yaml_unsupported_mapping_value",
            f"plain scalar contains ': ' at line {lineno}; quote the value",
            lineno,
        )
    lowered = text.lower()
    if lowered in ("null", "~"):
        return None
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if lowered in (".nan", ".inf", "+.inf", "-.inf"):
        raise _YamlError(
            "yaml_unsupported_non_finite",
            f"non-finite numbers are not supported (line {lineno})",
            lineno,
        )
    value, kind = _num_token(text, allow_hex=True)
    if kind is None:
        return value
    if kind == "non_finite":
        raise _YamlError(
            "yaml_unsupported_non_finite",
            f"non-finite numbers are not supported (line {lineno})",
            lineno,
        )
    return text


def _split_yaml_key(text: str) -> tuple[str | None, str | None]:
    """Split ``key: value`` at the first unquoted colon followed by space/EOL."""

    in_single = False
    in_double = False
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if in_double:
            if char == "\\" and index + 1 < length:
                index += 2
                continue
            if char == '"':
                in_double = False
            index += 1
            continue
        if in_single:
            if char == "'":
                if index + 1 < length and text[index + 1] == "'":
                    index += 2
                    continue
                in_single = False
            index += 1
            continue
        if char == '"':
            in_double = True
        elif char == "'":
            in_single = True
        elif char == "#" and (index == 0 or text[index - 1] in " \t"):
            return None, None
        elif char == ":" and (index + 1 == length or text[index + 1] in " \t"):
            return text[:index], text[index + 1 :]
        index += 1
    return None, None


def _parse_yaml_key(key_part: str, lineno: int) -> str:
    key_text = key_part.strip()
    if not key_text:
        raise _YamlError(
            "yaml_empty_key", f"empty mapping key at line {lineno}", lineno
        )
    if key_text.startswith("<<"):
        raise _YamlError(
            "yaml_unsupported_merge_key",
            f"merge keys are not supported (line {lineno})",
            lineno,
        )
    if key_text[0] in "?&*![{":
        raise _YamlError(
            "yaml_unsupported_key",
            f"complex, anchored or flow keys are not supported (line {lineno})",
            lineno,
        )
    if key_text[0] in "\"'":
        value = _parse_yaml_scalar(key_text, lineno)
        if not isinstance(value, str):
            raise _YamlError(
                "yaml_unsupported_key",
                f"non-string mapping key at line {lineno}",
                lineno,
            )
        return value
    return key_text


def _parse_yaml_mapping(
    lines: list[tuple[int, int, str]], index: int, indent: int, depth: int
) -> tuple[dict[str, Any], int]:
    if depth > MAX_NESTING_DEPTH:
        raise _YamlError(
            "yaml_nesting_too_deep",
            f"mapping exceeds nesting depth {MAX_NESTING_DEPTH}",
            lines[index][0] if index < len(lines) else None,
        )
    result: dict[str, Any] = {}
    while index < len(lines):
        lineno, line_indent, content = lines[index]
        if line_indent < indent:
            break
        if line_indent > indent:
            raise _YamlError(
                "yaml_unexpected_indentation",
                f"unexpected indentation at line {lineno}",
                lineno,
            )
        if content == "-" or content.startswith("- "):
            raise _YamlError(
                "yaml_unexpected_sequence",
                f"unexpected sequence entry at line {lineno}",
                lineno,
            )
        key_part, value_part = _split_yaml_key(content)
        if key_part is None or value_part is None:
            raise _YamlError(
                "yaml_unsupported_line",
                f"line {lineno} is not a supported 'key: value' mapping entry",
                lineno,
            )
        key = _parse_yaml_key(key_part, lineno)
        if key in result:
            raise _YamlError(
                "yaml_duplicate_key",
                f"duplicate key {key!r} at line {lineno}",
                lineno,
            )
        raw_value = value_part.strip()
        if raw_value == "" or raw_value.startswith("#"):
            next_index = index + 1
            if next_index < len(lines):
                next_lineno, next_indent, next_content = lines[next_index]
                if next_indent > indent:
                    if next_content == "-" or next_content.startswith("- "):
                        value, index = _parse_yaml_sequence(
                            lines, next_index, next_indent, depth + 1
                        )
                    else:
                        value, index = _parse_yaml_mapping(
                            lines, next_index, next_indent, depth + 1
                        )
                    result[key] = value
                    continue
                if next_indent == indent and (
                    next_content == "-" or next_content.startswith("- ")
                ):
                    value, index = _parse_yaml_sequence(
                        lines, next_index, indent, depth + 1
                    )
                    result[key] = value
                    continue
            result[key] = None
            index += 1
            continue
        result[key] = _parse_yaml_scalar(raw_value, lineno, depth=depth + 1)
        index += 1
    return result, index


def _parse_yaml_sequence(
    lines: list[tuple[int, int, str]], index: int, indent: int, depth: int
) -> tuple[list[Any], int]:
    if depth > MAX_NESTING_DEPTH:
        raise _YamlError(
            "yaml_nesting_too_deep",
            f"sequence exceeds nesting depth {MAX_NESTING_DEPTH}",
            lines[index][0] if index < len(lines) else None,
        )
    items: list[Any] = []
    while index < len(lines):
        lineno, line_indent, content = lines[index]
        if line_indent < indent:
            break
        if line_indent > indent:
            raise _YamlError(
                "yaml_unexpected_indentation",
                f"unexpected indentation at line {lineno}",
                lineno,
            )
        if not (content == "-" or content.startswith("- ")):
            break
        item_text = content[1:].strip()
        if item_text == "" or item_text.startswith("#"):
            raise _YamlError(
                "yaml_unsupported_list_item",
                f"nested or empty list items are not supported (line {lineno})",
                lineno,
            )
        if item_text.startswith("- "):
            raise _YamlError(
                "yaml_unsupported_list_item",
                f"nested list items are not supported (line {lineno})",
                lineno,
            )
        if item_text[0] not in "\"'[":
            key_part, _value_part = _split_yaml_key(item_text)
            if key_part is not None:
                raise _YamlError(
                    "yaml_unsupported_list_item",
                    f"mapping items in lists are not supported (line {lineno})",
                    lineno,
                )
        items.append(_parse_yaml_scalar(item_text, lineno, depth=depth + 1))
        index += 1
    return items, index


def _parse_yaml_mapping_text(text: str) -> dict[str, Any]:
    entries: list[tuple[int, int, str]] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        if lineno == 1:
            raw = raw.lstrip("\ufeff")
        if not raw.strip():
            continue
        leading = raw[: len(raw) - len(raw.lstrip(" \t"))]
        if "\t" in leading:
            raise _YamlError(
                "yaml_tab_indentation",
                f"tab indentation is not supported (line {lineno})",
                lineno,
            )
        indent = len(leading)
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        entries.append((lineno, indent, stripped))

    lines: list[tuple[int, int, str]] = []
    ended = False
    for lineno, indent, content in entries:
        if content.startswith("%"):
            raise _YamlError(
                "yaml_unsupported_directive",
                f"YAML directives are not supported (line {lineno})",
                lineno,
            )
        bare = _strip_comment(content).strip()
        if bare in ("---", "..."):
            if bare == "---":
                if lines or ended:
                    raise _YamlError(
                        "yaml_multiple_documents",
                        f"multiple YAML documents are not supported (line {lineno})",
                        lineno,
                    )
                continue
            ended = True
            continue
        if ended:
            raise _YamlError(
                "yaml_multiple_documents",
                f"content after the end-of-document marker at line {lineno} is not supported",
                lineno,
            )
        lines.append((lineno, indent, content))

    if not lines:
        return {}
    first_lineno, first_indent, first_content = lines[0]
    if first_indent != 0:
        raise _YamlError(
            "yaml_unexpected_indentation",
            f"top-level mapping must start at column 1 (line {first_lineno})",
            first_lineno,
        )
    if first_content == "-" or first_content.startswith("- "):
        raise _YamlError(
            "yaml_top_level_not_mapping",
            "top-level YAML sequence is not a parameter mapping",
            first_lineno,
        )
    data, index = _parse_yaml_mapping(lines, 0, 0, 0)
    if index != len(lines):
        lineno = lines[index][0]
        raise _YamlError(
            "yaml_unexpected_content",
            f"could not parse YAML content at line {lineno}",
            lineno,
        )
    return data


def _extract_yaml_parameters(text: str) -> dict[str, Any]:
    try:
        data = _parse_yaml_mapping_text(text)
    except _YamlError as exc:
        extra: dict[str, Any] = {}
        if exc.line is not None:
            extra["line"] = exc.line
        error = _issue(exc.kind, exc.message, **extra)
        return _parameter_result("yaml", ok=False, unresolved=[error], error=error)
    except RecursionError:
        error = _issue(
            "yaml_nesting_too_deep", "YAML document is nested too deeply"
        )
        return _parameter_result("yaml", ok=False, unresolved=[error], error=error)
    sink = _ParameterSink()
    _flatten_structured(data, sink)
    return _parameter_result(
        "yaml",
        ok=True,
        parameters=sink.parameters,
        unresolved=sink.unresolved,
        notes=sink.notes,
        truncated=sink.truncated,
    )


# ---------------------------------------------------------------------------
# Public parameter API
# ---------------------------------------------------------------------------


def extract_parameters(text: Any, *, path: Any = "") -> dict[str, Any]:
    """Extract flattened parameters from a JSON/TOML/YAML/Markdown document.

    Returns ``{"ok", "format", "parameters", "count", "unresolved", "error",
    "truncated", "notes"}``.  Structured formats use ``pointer`` /
    ``locator="pointer=..."`` with ``line=None``; Markdown uses
    ``pointer=None`` / ``locator="line=N"`` with a 1-based physical line.
    """

    path_text = _coerce_path(path)
    if not isinstance(text, str):
        error = _issue(
            "invalid_text", f"expected a str document, got {type(text).__name__}"
        )
        fmt = _detect_format("", path_text) if path_text else "unknown"
        return _parameter_result(fmt, ok=False, unresolved=[error], error=error)
    if len(text) > MAX_DOCUMENT_CHARS:
        # Avoid sniffing/parsing an oversized path-less document; the suffix
        # alone still tells us the intended format when it is known.
        fmt = _detect_format("", path_text) if path_text else "unknown"
        error = _issue(
            "document_too_large",
            f"document has {len(text)} characters; limit is {MAX_DOCUMENT_CHARS}",
        )
        return _parameter_result(
            fmt, ok=False, unresolved=[error], error=error, truncated=True
        )
    fmt = _detect_format(text, path_text)
    if fmt == "json":
        return _extract_json_parameters(text)
    if fmt == "toml":
        return _extract_toml_parameters(text)
    if fmt == "yaml":
        return _extract_yaml_parameters(text)
    if fmt == "markdown":
        return _extract_markdown_parameters(text)
    error = _issue(
        "unknown_format",
        "could not determine a supported parameter format from the path or content",
    )
    return _parameter_result("unknown", ok=False, unresolved=[error], error=error)


def compare_parameters(
    previous_text: Any,
    current_text: Any,
    *,
    path: Any = "",
    previous_round_id: Any = "",
    current_round_id: Any = "",
) -> dict[str, Any]:
    """Compare flattened parameters of two revisions of one document.

    Only value changes (absolute tolerance :data:`NUMERIC_TOLERANCE` for
    numbers) are reported; unchanged values, key re-ordering and formatting
    changes produce no ``changes``.  Added/removed keys are listed separately.
    Values are compared by parsed value, so ``0.05`` equals ``5e-2`` but a
    quoted string ``"0.05"`` is not equal to the number ``0.05``.
    """

    path_text = _coerce_path(path)
    previous_round = _coerce_round_id(previous_round_id)
    current_round = _coerce_round_id(current_round_id)
    previous = extract_parameters(previous_text, path=path_text)
    current = extract_parameters(current_text, path=path_text)
    unresolved = _combine_issues(previous["unresolved"], current["unresolved"])
    result: dict[str, Any] = {
        "ok": bool(previous["ok"] and current["ok"]),
        "version": STRUCTURED_RESEARCH_VERSION,
        "path": path_text,
        "previous_round_id": previous_round,
        "current_round_id": current_round,
        "changes": [],
        "added_parameters": [],
        "removed_parameters": [],
        "unresolved": [],
        "format_before": previous["format"],
        "format_after": current["format"],
        "truncated": bool(previous["truncated"] or current["truncated"]),
        "count_before": previous["count"],
        "count_after": current["count"],
    }
    if not result["ok"]:
        result["unresolved"] = _cap_issues(unresolved)
        return result

    previous_map = {item["key"]: item for item in previous["parameters"]}
    current_map = {item["key"]: item for item in current["parameters"]}
    changes: list[dict[str, Any]] = []
    for key, before in previous_map.items():
        after = current_map.get(key)
        if after is None:
            continue
        if _values_equal(before["value"], after["value"]):
            continue
        changes.append(
            {
                "parameter": key,
                "before": before["value"],
                "after": after["value"],
                "before_text": before["value_text"],
                "after_text": after["value_text"],
                "path": path_text,
                "locator": after["locator"],
                "before_locator": before["locator"],
                "source": "protocol_parameter",
                "previous_round_id": previous_round,
                "current_round_id": current_round,
            }
        )
    added = [key for key in current_map if key not in previous_map]
    removed = [key for key in previous_map if key not in current_map]
    compare_issues: list[dict[str, Any]] = []
    changes, changes_capped = _cap_list(changes, MAX_CHANGES)
    added, added_capped = _cap_list(added, MAX_CHANGES)
    removed, removed_capped = _cap_list(removed, MAX_CHANGES)
    if changes_capped or added_capped or removed_capped:
        result["truncated"] = True
        compare_issues.append(
            _issue(
                "parameter_diff_truncated",
                f"parameter comparison lists are capped at {MAX_CHANGES} entries",
            )
        )
    result["changes"] = changes
    result["added_parameters"] = added
    result["removed_parameters"] = removed
    result["unresolved"] = _cap_issues(unresolved + compare_issues)
    return result
