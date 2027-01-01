"""Deterministic JSON numeric-result parsing and adjacent-round comparison.

Research projects often store numeric results in JSON instead of (or beside)
CSV tables, for example ``results/metrics.json`` with nested metric groups or
arrays of per-seed values.  This module provides the text-only building block
for such results:

* :func:`is_json_result_path` recognizes generic JSON result paths;
* :func:`parse_json_result_text` flattens a JSON document into a deterministic
  list of leaf fields with dotted display names and RFC 6901 JSON Pointers;
* :func:`compare_json_result_texts` derives numeric lifecycle events between
  two rounds from two JSON texts.

The module is pure standard library.  It never reads files, never executes
code, never imports project modules, and never mutates its inputs.  Callers
pass the text they already read; deciding which files exist, which round a text
belongs to, and what an added/deleted file means is left to the caller.

Field flattening
----------------
Objects and arrays are traversed recursively.  A leaf is any scalar value:
number, string, boolean or ``null``.  Empty objects and empty arrays contain no
leaves and therefore produce no fields.  Display names are dot paths, with
arrays using ``[i]`` (``metrics.accuracy``, ``seeds[2].value``,
``ci[0][1]``); the root may be an object, or an array whose fields start with
``[0]``.  A scalar document root is rejected with ``unsupported_root`` because
it has no field name to report.

The companion ``pointer`` is the canonical RFC 6901 JSON Pointer (``/a/b/0``),
escaping ``~`` as ``~0`` and ``/`` as ``~1``.  Dotted display names are only
labels: keys containing dots or empty keys can make them ambiguous, while the
pointer stays unique.  Comparison therefore matches fields by pointer, and an
event keeps the display name for readability.

Leaf states
-----------
``numeric``
    A JSON number that is not a boolean and is finite: ``int`` of any size, or
    a finite ``float``.  Strings such as ``"0.5"`` are not numbers.
``empty``
    ``null`` or a blank/whitespace-only string.
``missing``
    A present string naming a missing value: ``"."``, ``"NA"``, ``"N/A"``,
    ``"NaN"``, ``"null"``, ``"None"``, ``"missing"``, ``"-"`` and the other
    tokens in :data:`MISSING_TOKENS`.  ``NaN`` as a *string* is a missing
    marker; ``NaN``/``Infinity`` as unquoted JSON numbers are not valid finite
    numbers and are rejected (see below).
``non_numeric``
    Any other present scalar: booleans, ordinary strings, ``"Infinity"`` text,
    etc.

``value`` holds the parsed number for ``numeric``, the raw boolean or text for
``non_numeric``, and ``None`` for ``empty``/``missing``.  ``value_text`` is
the display text: canonical JSON number text for numeric values, ``"true"`` /
``"false"`` for booleans, ``"null"`` for ``null`` and the raw string for string
values.

Invalid input and non-finite numbers
------------------------------------
``parse_json_result_text`` returns ``ok=False`` with an ``error`` dictionary
(``{"kind", "message"}``) and no fields for:

* ``invalid_input``: the argument is not a string;
* ``too_large``: the UTF-8 text exceeds :data:`MAX_JSON_RESULT_BYTES`;
* ``empty``: the text is empty or whitespace-only;
* ``invalid_json``: the text is not valid JSON (after stripping one leading
  UTF-8 BOM);
* ``unsupported_root``: the JSON root is a scalar;
* ``non_finite_number``: the document contains an unquoted non-finite number
  (``NaN``, ``Infinity``, ``-Infinity`` or an overflowing literal such as
  ``1e999``); the message names the first offending pointer;
* ``too_deep``: nesting exceeds :data:`MAX_JSON_RESULT_DEPTH`.

A rejected document yields no fields at all rather than a partial comparison:
a JSON document containing a non-finite number is not reliable numeric input.

Ordering and limits
-------------------
Traversal is deterministic (object keys sorted, arrays in index order), and
returned fields are sorted by ``(field, pointer)``.  At most
:data:`MAX_JSON_RESULT_FIELDS` fields are returned; flattening also stops after
:data:`MAX_JSON_RESULT_SCAN_FIELDS` leaves as a safety bound.  ``field_count``
is ``len(fields)`` (the retained count), ``numeric_field_count`` counts retained
numeric fields, and ``truncated=True`` means at least one leaf was omitted.
Duplicate JSON object keys follow the Python parser's last-one-wins rule.

Comparison rules
----------------
``compare_json_result_texts(previous_text, current_text, *, path,
previous_round_id, current_round_id, max_events=240)`` only compares fields when
both texts are present (not ``None``) and both parse successfully.  Presence is
reported separately in ``file_state``:

* ``both`` / ``added`` / ``deleted`` / ``missing`` describe whether each side's
  text is ``None``.  An empty or malformed text is still *present*.
* ``ok`` is ``True`` only when ``file_state == "both"`` and both texts parsed;
  added/deleted/missing files yield ``ok=False`` with an explanatory note and no
  per-field events.  Parse errors on any present side are recorded in
  ``unresolved`` even when no comparison runs.
* ``fields_before`` / ``fields_after`` report the retained parsed field counts
  for each present, parseable side (``0`` otherwise), including for a newly
  added or deleted file.

Fields are matched by JSON Pointer.  The transitions are:

==========================================  ======================  ==============================
previous -> current                         event ``type``           notes
==========================================  ======================  ==============================
absent -> numeric                           ``numeric_added``        
empty/missing -> numeric                    ``numeric_from_empty``  
non_numeric -> numeric                      ``numeric_added``       from non-numeric text/bool
numeric -> missing/empty                    ``numeric_removed``      key remains
numeric -> absent                           ``numeric_removed``     ``after_state="absent"``
numeric -> numeric, |delta| > 1e-9          ``numeric_modified``     
numeric -> numeric, |delta| <= 1e-9         no event                
numeric -> non_numeric                      ``indeterminate``       also in ``unresolved``
any other transition                        no event                e.g. text -> text
==========================================  ======================  ==============================

For ``numeric -> non_numeric`` an event of type ``indeterminate`` is emitted
and a corresponding unresolved record is added with ``status="parse_error"``
and ``reason="numeric_to_non_numeric"``.  The numeric-to-non-numeric transition
is never silently treated as removal or modification.

Every event carries ``round_id`` (current), ``previous_round_id``, ``type``,
``path``, ``row_key=""``, ``field``, ``pointer``, ``before``/``after`` (numbers
only for numeric sides, otherwise ``None``), ``before_text``/``after_text``,
``before_state``/``after_state``, ``locator``/``before_locator`` (both
``"pointer=<pointer>"`` because the pointer is the matched location; absence is
expressed by the state), ``source="json_result"``, ``category="result"``,
``certainty`` (``"observed"`` or ``"indeterminate"``), ``basis`` and a Chinese
``note``.  Notes distinguish a key/pointer that no longer exists from a key
that is still present with a null/blank/missing-marker value.

Returned comparison keys are ``ok``, ``version``, ``events``, ``unresolved``,
``notes``, ``file_state``, ``fields_before``, ``fields_after``,
``events_omitted``, ``unresolved_omitted`` and ``truncated``.  ``events`` is
sorted by ``(field, pointer, type)`` and truncated to ``max_events`` (default
:data:`MAX_JSON_RESULT_EVENTS`); ``unresolved`` is capped at
:data:`MAX_JSON_RESULT_UNRESOLVED`.  Omitted counts are reported and
``truncated`` is true when events, unresolved records or parsed fields were
omitted.  ``notes`` are deterministic diagnostics about file state, parse
errors and truncation.  Everything returned is JSON-safe (no ``NaN`` or
infinities).

Known limits
------------
* Arrays are matched by index, so reordering array elements looks like value
  changes at those indices.  Long-format arrays of records have the same
  index-based behavior.
* Numeric tolerance is absolute (1e-9).  Very large values are compared as
  floats; two ``int`` values are compared exactly before the tolerance check.
* Dotted field labels are display strings; JSON Pointers are the identity.
* Flattening stops at the configured field / scan / depth limits.  Fields
  beyond the limits are not observed, which can hide changes in oversized
  documents; ``truncated`` and notes record that limit.
* JSON comments, trailing commas and duplicate-key detection are not supported.

Path recognition
----------------
:func:`is_json_result_path` is intentionally generic and heuristic.  A path is
recognized when it ends in ``.json`` (case-insensitive, ``/`` or ``\\``
separators) and either a directory segment is result-like (``results``,
``result``, ``metrics``, ``scores``, ``evaluation``, ``robustness``,
``benchmark``, ``summary``, ``outputs`` ...) or the file stem contains a
result-like word (``results``, ``metrics``, ``scores``, ``evaluation``,
``robustness``, ``summary``, ``benchmark``, ``estimates``, ``performance``,
``accuracy`` ...).  Non-result artifacts win: any segment or stem naming
claims/questions, config/protocol/package, manifest/metadata/schema/settings
or packaging files is rejected even when it sits under ``results/``.  This is
a recognition helper, not a guarantee: callers still decide which files are
in scope.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

__all__ = [
    "JSON_RESULTS_VERSION",
    "MAX_JSON_RESULT_BYTES",
    "MAX_JSON_RESULT_DEPTH",
    "MAX_JSON_RESULT_EVENTS",
    "MAX_JSON_RESULT_FIELDS",
    "MAX_JSON_RESULT_SCAN_FIELDS",
    "MAX_JSON_RESULT_UNRESOLVED",
    "MISSING_TOKENS",
    "NUMERIC_TOLERANCE",
    "compare_json_result_texts",
    "is_json_result_path",
    "parse_json_result_text",
]

#: Version recorded in comparison output.
JSON_RESULTS_VERSION = "0.1"
#: Largest UTF-8 JSON text accepted (5 MiB).
MAX_JSON_RESULT_BYTES = 5 * 1024 * 1024
#: Most fields returned by one parse (and compared).
MAX_JSON_RESULT_FIELDS = 2000
#: Default cap on lifecycle events in one comparison.
MAX_JSON_RESULT_EVENTS = 240
#: Cap on unresolved records in one comparison.
MAX_JSON_RESULT_UNRESOLVED = 240
#: Safety bound on leaves collected before sorting; at least
#: :data:`MAX_JSON_RESULT_FIELDS`.
MAX_JSON_RESULT_SCAN_FIELDS = 50_000
#: Maximum container nesting depth accepted.
MAX_JSON_RESULT_DEPTH = 100
#: Absolute tolerance for numeric comparison.
NUMERIC_TOLERANCE = 1e-9

#: String tokens that mark a present JSON string as a missing value.
MISSING_TOKENS = frozenset(
    {
        "",
        ".",
        "-",
        "—",
        "–",
        "?",
        "na",
        "n/a",
        "n.a.",
        "n.a",
        "nan",
        "null",
        "none",
        "missing",
        "not available",
        "not applicable",
    }
)

_RESULT_DIR_TOKENS = frozenset(
    {
        "result",
        "results",
        "metric",
        "metrics",
        "score",
        "scores",
        "evaluation",
        "evaluations",
        "eval",
        "evals",
        "robustness",
        "robust",
        "benchmark",
        "benchmarks",
        "summary",
        "summaries",
        "output",
        "outputs",
    }
)
_RESULT_NAME_TOKENS = frozenset(
    {
        "result",
        "results",
        "metric",
        "metrics",
        "score",
        "scores",
        "evaluation",
        "evaluations",
        "eval",
        "evals",
        "robustness",
        "robust",
        "benchmark",
        "benchmarks",
        "summary",
        "summaries",
        "estimate",
        "estimates",
        "performance",
        "accuracy",
        "statistics",
        "stats",
        "coefficient",
        "coefficients",
        "coef",
        "coefs",
    }
)
_EXCLUDED_TOKENS = frozenset(
    {
        "claim",
        "claims",
        "question",
        "questions",
        "config",
        "configs",
        "configuration",
        "configurations",
        "protocol",
        "protocols",
        "package",
        "packages",
        "manifest",
        "manifests",
        "metadata",
        "schema",
        "schemas",
        "settings",
        "pyproject",
        "requirements",
        "lock",
        "locks",
    }
)
#: Exclusion fragments catch compound names such as ``run_config.json``,
#: ``protocol_params.json`` and ``package-lock.json``.
_EXCLUDED_FRAGMENTS = ("config", "protocol", "package")

_PATH_TOKEN_RE = re.compile(r"[^a-z0-9]+")

_TOO_DEEP_MESSAGE = f"JSON nesting exceeds depth limit {MAX_JSON_RESULT_DEPTH}"


class _FlattenError(Exception):
    """Internal control-flow error raised while flattening a JSON tree."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


# ---------------------------------------------------------------------------
# Path recognition


def _path_segments(path: str) -> list[str]:
    """Split a relative path, resolving ``.``/``..`` lexically (no filesystem)."""

    normalized = path.strip().replace("\\", "/")
    segments: list[str] = []
    for segment in normalized.split("/"):
        if segment in ("", "."):
            continue
        if segment == "..":
            if segments:
                segments.pop()
            continue
        segments.append(segment)
    return segments


def _tokens(text: str) -> list[str]:
    return [token for token in _PATH_TOKEN_RE.split(text.lower()) if token]


def is_json_result_path(path: str) -> bool:
    """Return whether ``path`` looks like a JSON numeric-result file.

    Recognition is generic (no project names): a ``.json`` file under a
    result-like directory or with a result-like file stem.  Claims, questions,
    config, protocol, package and manifest/metadata/schema/settings paths are
    excluded.  Non-strings, non-``.json`` suffixes and unrelated paths return
    ``False``.  See the module docstring for the full rules.
    """

    if not isinstance(path, str):
        return False
    segments = _path_segments(path)
    if not segments:
        return False
    filename = segments[-1].lower()
    if not filename.endswith(".json"):
        return False
    stem = filename[: -len(".json")]

    # Exclusions win, even when a result keyword is also present.
    for segment in segments[:-1]:
        lowered = segment.lower()
        if any(token in _EXCLUDED_TOKENS for token in _tokens(lowered)):
            return False
        if any(fragment in lowered for fragment in _EXCLUDED_FRAGMENTS):
            return False
    if any(token in _EXCLUDED_TOKENS for token in _tokens(stem)):
        return False
    if any(fragment in stem for fragment in _EXCLUDED_FRAGMENTS):
        return False

    for segment in segments[:-1]:
        if any(token in _RESULT_DIR_TOKENS for token in _tokens(segment.lower())):
            return True
    return any(token in _RESULT_NAME_TOKENS for token in _tokens(stem))


# ---------------------------------------------------------------------------
# Scalar classification and flattening


def _shorten(text: Any, limit: int = 300) -> str:
    value = str(text)
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def _error(kind: str, message: str) -> dict[str, str]:
    return {"kind": kind, "message": message}


def _parse_failure(error: dict[str, str]) -> dict[str, Any]:
    return {
        "ok": False,
        "error": error,
        "fields": [],
        "field_count": 0,
        "numeric_field_count": 0,
        "truncated": False,
    }


def _json_type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _escape_pointer_token(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def _number_text(value: int | float) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _classify_scalar(value: Any) -> tuple[str, Any, str]:
    """Return ``(state, value, value_text)`` for one JSON scalar."""

    if value is None:
        return "empty", None, "null"
    if isinstance(value, bool):
        return "non_numeric", value, "true" if value else "false"
    if isinstance(value, int):
        return "numeric", value, _number_text(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            # Pre-scan rejects non-finite numbers before flattening; kept as a
            # defensive guard so they can never be classified as numeric.
            raise _FlattenError(
                "non_finite_number", "non-finite JSON number cannot be classified"
            )
        return "numeric", value, _number_text(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return "empty", None, value
        if stripped.casefold() in MISSING_TOKENS:
            return "missing", None, value
        return "non_numeric", value, value
    # JSON decoding only produces the scalar types handled above.
    return "non_numeric", value, str(value)


def _first_non_finite_pointer(data: Any) -> str | None:
    """Find the first non-finite float in deterministic traversal order."""

    stack: list[tuple[Any, str]] = [(data, "")]
    while stack:
        item, pointer = stack.pop()
        if isinstance(item, dict):
            for key in sorted(item.keys(), reverse=True):
                stack.append((item[key], pointer + "/" + _escape_pointer_token(key)))
        elif isinstance(item, list):
            for index in range(len(item) - 1, -1, -1):
                stack.append((item[index], pointer + "/" + str(index)))
        elif isinstance(item, float) and not math.isfinite(item):
            return pointer
    return None


def _flatten_fields(
    data: Any,
) -> tuple[list[tuple[str, str, str, Any, str]], bool]:
    """Flatten a JSON object/array into leaf tuples and a truncation flag."""

    scan_limit = max(MAX_JSON_RESULT_FIELDS, MAX_JSON_RESULT_SCAN_FIELDS)
    leaves: list[tuple[str, str, str, Any, str]] = []
    truncated = False
    # (value, field, field_started, pointer, container_depth)
    stack: list[tuple[Any, str, bool, str, int]] = [(data, "", False, "", 0)]
    while stack:
        value, field, started, pointer, depth = stack.pop()
        if isinstance(value, dict):
            if value and depth + 1 > MAX_JSON_RESULT_DEPTH:
                raise _FlattenError("too_deep", _TOO_DEEP_MESSAGE)
            for key in sorted(value.keys(), reverse=True):
                child_field = f"{field}.{key}" if started else key
                child_pointer = pointer + "/" + _escape_pointer_token(key)
                stack.append((value[key], child_field, True, child_pointer, depth + 1))
        elif isinstance(value, list):
            if value and depth + 1 > MAX_JSON_RESULT_DEPTH:
                raise _FlattenError("too_deep", _TOO_DEEP_MESSAGE)
            for index in range(len(value) - 1, -1, -1):
                child_field = f"{field}[{index}]" if started else f"[{index}]"
                child_pointer = pointer + "/" + str(index)
                stack.append((value[index], child_field, True, child_pointer, depth + 1))
        else:
            if len(leaves) >= scan_limit:
                truncated = True
                break
            state, normalized, text = _classify_scalar(value)
            leaves.append((field, pointer, state, normalized, text))
    return leaves, truncated


def parse_json_result_text(text: str) -> dict[str, Any]:
    """Parse and flatten one JSON numeric-result text.

    Returns ``{"ok", "error", "fields", "field_count",
    "numeric_field_count", "truncated"}``.  See the module docstring for the
    field shape, state rules, limits and failure kinds.  The input is treated
    as read-only text; no file is opened and no code is executed.
    """

    if not isinstance(text, str):
        return _parse_failure(
            _error(
                "invalid_input",
                f"JSON result text must be a string, got {type(text).__name__}",
            )
        )

    cleaned = text[1:] if text.startswith("\ufeff") else text
    try:
        byte_count = len(cleaned.encode("utf-8"))
    except UnicodeEncodeError:
        byte_count = len(cleaned.encode("utf-8", errors="surrogatepass"))
    if byte_count > MAX_JSON_RESULT_BYTES:
        return _parse_failure(
            _error(
                "too_large",
                f"JSON result text is {byte_count} bytes (UTF-8); "
                f"limit is {MAX_JSON_RESULT_BYTES} bytes",
            )
        )
    if not cleaned.strip():
        return _parse_failure(_error("empty", "JSON result text is empty or whitespace-only"))

    try:
        data = json.loads(cleaned)
    except RecursionError:
        return _parse_failure(
            _error("too_deep", "JSON nesting exceeds the parser recursion limit")
        )
    except (json.JSONDecodeError, ValueError) as exc:
        return _parse_failure(_error("invalid_json", f"invalid JSON: {_shorten(exc)}"))

    if not isinstance(data, (dict, list)):
        return _parse_failure(
            _error(
                "unsupported_root",
                "JSON root must be an object or array, got " + _json_type_name(data),
            )
        )

    non_finite = _first_non_finite_pointer(data)
    if non_finite is not None:
        location = f"JSON pointer {non_finite}" if non_finite else "document root"
        return _parse_failure(
            _error(
                "non_finite_number",
                f"non-finite JSON number (NaN/Infinity) at {location}",
            )
        )

    try:
        leaves, truncated = _flatten_fields(data)
    except _FlattenError as exc:
        return _parse_failure(_error(exc.kind, exc.message))

    leaves.sort(key=lambda item: (item[0], item[1]))
    if len(leaves) > MAX_JSON_RESULT_FIELDS:
        truncated = True
    kept = leaves[:MAX_JSON_RESULT_FIELDS]
    fields = [
        {
            "field": field,
            "pointer": pointer,
            "state": state,
            "value": normalized,
            "value_text": value_text,
        }
        for field, pointer, state, normalized, value_text in kept
    ]
    return {
        "ok": True,
        "error": None,
        "fields": fields,
        "field_count": len(fields),
        "numeric_field_count": sum(1 for item in fields if item["state"] == "numeric"),
        "truncated": bool(truncated),
    }


# ---------------------------------------------------------------------------
# Adjacent-round comparison


def _label(value: Any) -> str:
    return "" if value is None else str(value)


def _event_limit(max_events: Any) -> int:
    if max_events is None or isinstance(max_events, bool):
        return MAX_JSON_RESULT_EVENTS
    try:
        limit = int(max_events)
    except (TypeError, ValueError):
        return MAX_JSON_RESULT_EVENTS
    return max(0, limit)


def _numbers_differ(before: int | float, after: int | float) -> bool:
    """Return whether two finite values differ by more than the tolerance."""

    if isinstance(before, int) and isinstance(after, int):
        return abs(before - after) > NUMERIC_TOLERANCE
    try:
        left = float(before)
        right = float(after)
    except (OverflowError, ValueError):
        # A huge integer that cannot be represented as a float cannot be within
        # 1e-9 of any finite float.
        return True
    return abs(left - right) > NUMERIC_TOLERANCE


def _base_event(
    *,
    round_id: str,
    previous_round_id: str,
    event_type: str,
    path: str,
    field: str,
    pointer: str,
    before: Any,
    after: Any,
    before_text: str,
    after_text: str,
    before_state: str,
    after_state: str,
    certainty: str,
    basis: list[str],
    note: str,
) -> dict[str, Any]:
    locator = f"pointer={pointer}"
    return {
        "round_id": round_id,
        "previous_round_id": previous_round_id,
        "type": event_type,
        "path": path,
        "row_key": "",
        "field": field,
        "pointer": pointer,
        "before": before,
        "after": after,
        "before_text": before_text,
        "after_text": after_text,
        "before_state": before_state,
        "after_state": after_state,
        "locator": locator,
        "before_locator": locator,
        "source": "json_result",
        "category": "result",
        "certainty": certainty,
        "basis": basis,
        "note": note,
    }


def _indeterminate_unresolved(
    *,
    round_id: str,
    previous_round_id: str,
    path: str,
    field: str,
    pointer: str,
    before: int | float,
    before_text: str,
    after_text: str,
) -> dict[str, Any]:
    locator = f"pointer={pointer}"
    return {
        "round_id": round_id,
        "previous_round_id": previous_round_id,
        "path": path,
        "row_key": "",
        "field": field,
        "pointer": pointer,
        "before": before,
        "after": None,
        "before_text": before_text,
        "after_text": after_text,
        "before_state": "numeric",
        "after_state": "non_numeric",
        "locator": locator,
        "before_locator": locator,
        "status": "parse_error",
        "reason": "numeric_to_non_numeric",
        "detail": (
            "数值在本轮变为非数值；无法判断是格式变化还是解析失败，"
            "未按数值删除或修改处理，保留原文供核对。"
        ),
        "source": "json_result",
        "category": "result",
        "certainty": "indeterminate",
    }


def _file_unresolved(
    *,
    round_id: str,
    previous_round_id: str,
    path: str,
    side: str,
    error: dict[str, str],
) -> dict[str, Any]:
    kind = str(error.get("kind") or "parse_error")
    status = "material_unavailable" if kind == "too_large" else "parse_error"
    return {
        "round_id": round_id,
        "previous_round_id": previous_round_id,
        "path": path,
        "side": side,
        "row_key": "",
        "field": "",
        "pointer": "",
        "before": None,
        "after": None,
        "before_text": "",
        "after_text": "",
        "before_state": "",
        "after_state": "",
        "locator": "",
        "before_locator": "",
        "status": status,
        "reason": kind,
        "detail": str(error.get("message") or ""),
        "source": "json_result",
        "category": "result",
        "certainty": "indeterminate",
    }


def _compare_fields(
    previous_parse: dict[str, Any],
    current_parse: dict[str, Any],
    *,
    path: str,
    previous_round_id: str,
    round_id: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    previous_by_pointer = {
        item["pointer"]: item for item in previous_parse.get("fields") or []
    }
    current_by_pointer = {
        item["pointer"]: item for item in current_parse.get("fields") or []
    }
    pointers = sorted(
        set(previous_by_pointer) | set(current_by_pointer),
        key=lambda pointer: (
            (current_by_pointer.get(pointer) or previous_by_pointer[pointer])["field"],
            pointer,
        ),
    )
    events: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []

    for pointer in pointers:
        before_field = previous_by_pointer.get(pointer)
        after_field = current_by_pointer.get(pointer)
        field = (after_field or before_field)["field"]
        before_state = before_field["state"] if before_field is not None else "absent"
        after_state = after_field["state"] if after_field is not None else "absent"
        before_value = (
            before_field["value"]
            if before_field is not None and before_state == "numeric"
            else None
        )
        after_value = (
            after_field["value"]
            if after_field is not None and after_state == "numeric"
            else None
        )
        before_text = before_field["value_text"] if before_field is not None else ""
        after_text = after_field["value_text"] if after_field is not None else ""

        event_type: str
        basis: list[str]
        note: str
        certainty = "observed"

        if after_state == "numeric":
            if before_state == "absent":
                event_type = "numeric_added"
                basis = ["field_present_only_after", "absent_to_numeric"]
                note = "该字段仅在本轮 JSON 中出现，且为数值；按数值新增记录。"
            elif before_state in ("empty", "missing"):
                event_type = "numeric_from_empty"
                if before_state == "empty":
                    basis = ["same_path_pointer", "empty_to_numeric"]
                    note = "该字段上一轮为空值（null 或空字符串），本轮成为数值。"
                else:
                    basis = ["same_path_pointer", "missing_to_numeric"]
                    note = "该字段上一轮为缺失标记（如 NA、NaN、.），本轮成为数值。"
            elif before_state == "numeric":
                if not _numbers_differ(before_value, after_value):
                    continue
                event_type = "numeric_modified"
                basis = ["same_path_pointer", "numeric_value_changed"]
                note = "同一 JSON 指针位置的数值发生变化（差值超过数值容差）。"
            else:  # non_numeric -> numeric
                event_type = "numeric_added"
                basis = ["same_path_pointer", "non_numeric_to_numeric"]
                note = "该字段上一轮不是数值（文本或布尔等），本轮成为数值；按数值新增记录。"
        elif before_state == "numeric":
            if after_state in ("empty", "missing"):
                event_type = "numeric_removed"
                if after_state == "empty":
                    basis = ["same_path_pointer", "numeric_to_empty"]
                    note = "数值在本轮变为空值（null 或空字符串）；键仍存在，未按键删除处理。"
                else:
                    basis = ["same_path_pointer", "numeric_to_missing"]
                    note = "数值在本轮变为缺失标记（如 NA、NaN、.）；键仍存在，未按键删除处理。"
            elif after_state == "absent":
                event_type = "numeric_removed"
                basis = ["field_present_only_before", "numeric_to_absent"]
                note = "数值字段在当前 JSON 中不存在（键缺失或结构变化）；按数值移除记录，不推断原因。"
            else:  # numeric -> non_numeric
                event_type = "indeterminate"
                basis = ["same_path_pointer", "numeric_to_non_numeric"]
                note = (
                    "数值在本轮变为非数值（文本或布尔等）；无法判断是格式变化还是解析失败，"
                    "未按数值删除或修改处理，保留原文供核对。"
                )
                certainty = "indeterminate"
        else:
            # Both sides are empty/missing/non_numeric (or a non-numeric field
            # appeared/disappeared): no numeric lifecycle claim.
            continue

        events.append(
            _base_event(
                round_id=round_id,
                previous_round_id=previous_round_id,
                event_type=event_type,
                path=path,
                field=field,
                pointer=pointer,
                before=before_value,
                after=after_value,
                before_text=before_text,
                after_text=after_text,
                before_state=before_state,
                after_state=after_state,
                certainty=certainty,
                basis=basis,
                note=note,
            )
        )
        if event_type == "indeterminate":
            unresolved.append(
                _indeterminate_unresolved(
                    round_id=round_id,
                    previous_round_id=previous_round_id,
                    path=path,
                    field=field,
                    pointer=pointer,
                    before=before_value,
                    before_text=before_text,
                    after_text=after_text,
                )
            )

    return events, unresolved


def _event_sort_key(event: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(event.get("field") or ""),
        str(event.get("pointer") or ""),
        str(event.get("type") or ""),
    )


def _unresolved_sort_key(item: dict[str, Any]) -> tuple[int, int, str, str, str]:
    side_order = {"previous": 0, "current": 1}
    is_field_level = bool(item.get("field"))
    return (
        1 if is_field_level else 0,
        side_order.get(str(item.get("side") or ""), 2),
        str(item.get("field") or ""),
        str(item.get("pointer") or ""),
        str(item.get("reason") or ""),
    )


def compare_json_result_texts(
    previous_text: str | None,
    current_text: str | None,
    *,
    path: str,
    previous_round_id: str,
    current_round_id: str,
    max_events: int = MAX_JSON_RESULT_EVENTS,
) -> dict[str, Any]:
    """Compare two rounds' JSON numeric-result texts.

    ``None`` means the file is absent from that round; any string (including an
    empty or malformed one) is a present text.  ``file_state`` reports
    ``both``/``added``/``deleted``/``missing``, while ``ok`` is true only when
    both texts are present, parse successfully and were compared.  Added and
    deleted files produce no per-field events; parse errors and
    numeric-to-non-numeric transitions are reported in ``unresolved``.

    See the module docstring for the full rules, output keys and limits.
    """

    path_text = _label(path)
    previous_round = _label(previous_round_id)
    round_id = _label(current_round_id)
    event_limit = _event_limit(max_events)

    previous_present = previous_text is not None
    current_present = current_text is not None
    if previous_present and current_present:
        file_state = "both"
    elif current_present:
        file_state = "added"
    elif previous_present:
        file_state = "deleted"
    else:
        file_state = "missing"

    previous_parse = parse_json_result_text(previous_text) if previous_present else None
    current_parse = parse_json_result_text(current_text) if current_present else None
    previous_ok = previous_parse is not None and bool(previous_parse["ok"])
    current_ok = current_parse is not None and bool(current_parse["ok"])
    fields_before = int(previous_parse["field_count"]) if previous_ok else 0
    fields_after = int(current_parse["field_count"]) if current_ok else 0

    events: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    notes: list[str] = []

    if file_state == "added":
        notes.append(
            "当前轮新增 JSON 结果文件（file_state=added）；按文件新增处理，不产生逐字段事件。"
        )
    elif file_state == "deleted":
        notes.append(
            "JSON 结果文件仅上一轮存在（file_state=deleted）；按文件删除处理，不产生逐字段事件。"
        )
    elif file_state == "missing":
        notes.append("两轮均未提供 JSON 结果文本（file_state=missing）；未比较字段。")

    for side, present, parse_result in (
        ("previous", previous_present, previous_parse),
        ("current", current_present, current_parse),
    ):
        if not present or parse_result is None or parse_result["ok"]:
            continue
        error = parse_result["error"] or {
            "kind": "parse_error",
            "message": "unknown parse error",
        }
        unresolved.append(
            _file_unresolved(
                round_id=round_id,
                previous_round_id=previous_round,
                path=path_text,
                side=side,
                error=error,
            )
        )
        side_label = "上一轮" if side == "previous" else "当前轮"
        notes.append(
            f"{side_label} JSON 结果文本无法解析（{error['kind']}）；未比较字段。"
        )

    if previous_parse is not None and previous_parse["ok"] and previous_parse["truncated"]:
        notes.append(
            f"上一轮 JSON 字段超过上限 {MAX_JSON_RESULT_FIELDS}，仅比较保留字段；"
            "截断侧未保留的字段不会被观测，字段缺失可能只是截断。"
        )
    if current_parse is not None and current_parse["ok"] and current_parse["truncated"]:
        notes.append(
            f"当前轮 JSON 字段超过上限 {MAX_JSON_RESULT_FIELDS}，仅比较保留字段；"
            "截断侧未保留的字段不会被观测，字段缺失可能只是截断。"
        )

    if file_state == "both" and previous_ok and current_ok:
        field_events, field_unresolved = _compare_fields(
            previous_parse,
            current_parse,
            path=path_text,
            previous_round_id=previous_round,
            round_id=round_id,
        )
        events.extend(field_events)
        unresolved.extend(field_unresolved)

    events.sort(key=_event_sort_key)
    unresolved.sort(key=_unresolved_sort_key)
    kept_events = events[:event_limit]
    kept_unresolved = unresolved[:MAX_JSON_RESULT_UNRESOLVED]
    events_omitted = len(events) - len(kept_events)
    unresolved_omitted = len(unresolved) - len(kept_unresolved)
    if events_omitted:
        notes.append(
            f"事件超过上限，已截断：保留 {len(kept_events)}/{len(events)} 条"
            f"（max_events={event_limit}）。"
        )
    if unresolved_omitted:
        notes.append(
            f"无法判断记录超过上限，已截断：保留 {len(kept_unresolved)}/{len(unresolved)} 条"
            f"（上限 {MAX_JSON_RESULT_UNRESOLVED}）。"
        )

    ok = file_state == "both" and previous_ok and current_ok
    truncated = bool(
        events_omitted
        or unresolved_omitted
        or (previous_parse is not None and previous_parse["truncated"])
        or (current_parse is not None and current_parse["truncated"])
    )
    return {
        "ok": ok,
        "version": JSON_RESULTS_VERSION,
        "events": kept_events,
        "unresolved": kept_unresolved,
        "notes": notes,
        "file_state": file_state,
        "fields_before": fields_before,
        "fields_after": fields_after,
        "events_omitted": events_omitted,
        "unresolved_omitted": unresolved_omitted,
        "truncated": truncated,
    }
