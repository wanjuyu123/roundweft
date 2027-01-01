"""Stable row matching and table comparison for Roundweft Basic mode.

This module is the public table-diff API used by :mod:`roundweft.observations`
and by the continuous baseline / working-state layer.  It never reads files or
calls Git itself: callers pass parsed ``side`` dictionaries produced by
:func:`table_side_from_bytes`, and receive a complete table observation entry
plus the number of reliably aligned rows with a numeric delta.

Schema version
--------------
``TABLE_SCHEMA_VERSION`` is the matching/table schema version (``"0.2"``).  It
is embedded in unsupported-format notes and mirrored by the observation record's
``observation_version``.  ``MAX_TABLE_BLOB_BYTES`` is the byte cap used by
:func:`table_side_from_bytes`; observations keeps the same public constant and
passes its own (monkeypatchable) caps to the internal parser.

Public API
----------
``TABLE_SCHEMA_VERSION``
    Matching/table schema version string (``"0.2"``).
``MAX_TABLE_BLOB_BYTES``, ``MAX_TABLE_ROWS``, ``MAX_TABLE_COLUMNS``
    Parsing caps for :func:`table_side_from_bytes`.
``TABLE_FORMATS``, ``DELIMITED_FORMATS``
    Formats that can be parsed (``csv``, ``tsv``, ``tab``, ``xlsx``, ``xlsm``,
    ``dta``) and the delimiters of the text formats.  Binary formats are read by
    :mod:`roundweft.table_formats`; the first XLSX worksheet is used.
``table_side_from_bytes(data, path, *, size=None) -> dict``
    Parse one side of a table.  ``data`` is the raw blob or ``None`` when the
    side does not exist / could not be read; ``path`` determines the format;
    ``size`` optionally supplies the blob size (for example from a Git tree
    entry) so the byte cap can be applied without reading the blob.
``compare_table_sides(old_side, new_side, *, path, change, rename_from=None,
old_oid=None, new_oid=None, round_id="", table_keys=None, limitations=None)
-> tuple[dict, int]``
    Compare two sides.  ``change`` is one of ``added``, ``removed``,
    ``modified`` or ``renamed``.  For ``added`` tables ``old_side`` may be
    ``None``; for ``removed`` tables ``new_side`` may be ``None``.  The return
    value is ``(table_entry, numeric_changed_rows)`` where
    ``numeric_changed_rows`` counts reliably matched rows containing at least
    one nonzero paired numeric delta (always 0 for unreliable/unparsed tables).
``parse_table_keys(table_keys) -> dict``
    Normalize raw ``--table-key`` specifications.  This is a small helper for
    callers that want to validate specs early; :func:`compare_table_sides`
    parses the same raw value itself.

Side dictionary
---------------
A successfully parsed side is::

    {"format": "csv", "error": None,
     "header": ["id", "value"], "rows": [["a", "1"], ["b", "2"]],
     "blank": 0, "size": 17}

A side that cannot be parsed is::

    {"format": "parquet", "error": "format 'parquet' is not parsed ..."}

Successful binary sides may also carry format metadata: XLSX sides include
``sheet``, ``sheet_count``, ``header_row`` and ``row_numbers``; DTA sides
include ``version``, ``byteorder`` and ``row_numbers``.  Consumers that only
need the table cells can ignore these keys.

Consumers should test ``side.get("error")``; only successful sides carry
``header``/``rows``/``blank``/``size``.  ``table_side_from_bytes(None, path)``
returns an error side (``"table content is not available"``), except that a
known oversized ``size`` produces the byte-cap error first.

Declared keys
-------------
``table_keys`` accepts a raw string, a sequence of raw strings, or a mapping
from path (or ``""``/``"*"`` for global) to a column name or column-name
sequence.  A raw spec is ``col1,col2`` (global) or ``PATH=col1,col2``
(path-specific).  Forward slashes are normalized and a leading ``./`` is
ignored.  Later path-specific specs replace earlier ones for the same path.

Resolution for a table is layered:

1. a path-specific spec for the table path (or, for a renamed table, its
   previous path) always applies, even when it is invalid;
2. otherwise the first global spec whose columns all occur in the table header
   applies (so a global ``ID`` applies to any table that has an ``ID`` column
   and is ignored for tables that do not);
3. otherwise no key is declared and automatic inference is attempted.

Malformed global specs (for example ``"ID,"``) make every table that would
otherwise fall back to inference ``unmatched`` with an explicit note; malformed
path-specific specs make only that table ``unmatched``.  A declared key is
validated on the table: every named column must exist exactly once in the
header, every key cell must be non-empty after trimming, and the key tuple
(trimmed, case-sensitive) must be unique on both sides.  A declared key is
never silently replaced by inference when it fails these checks.

Automatic key inference
-----------------------
Without a declared key, inference looks for a key that is unique and non-empty
on both sides, trying in order:

* a single column whose name is identifier-like (``id``, ``key``, ``code``,
  ``name``, ``country``, ``year``, ``firm``, ``wave``, ``model``, ``group``,
  ``n_obs``, ``t_eval``, ...) and which is unique on both sides;
* otherwise a greedy composite of eligible columns, ordered by increasing
  cardinality (ties by header position), skipping columns that add no new
  distinct tuple.  A column is eligible when its name is identifier-like or
  when it is a non-measure column with low enough cardinality
  (``<= 25%`` of rows for mostly numeric columns, ``<= 50%`` for other columns),
  has actual repetition, and has the same value multiset on both sides.  Thus a
  changing low-cardinality result column is not pressed into service as a key.
  Result-like names (``*_mean``, ``*_std``, ``estimate``, ``coefficient``,
  ``se``, ``p_value``, ``ci``, bare ``r2``, ``mcfadden``, ...) are excluded.
  One exception keeps long-format result tables comparable: a result-like
  column whose cells contain no numbers is a label column (for example
  ``statistic,value`` with rows ``n_obs,12480`` and ``r2,0.31``).  Such a
  column is eligible when its non-empty labels are stable across the two sides,
  and it may be unique.

Inferred composite keys are bounded to :data:`MAX_INFERRED_KEY_COLUMNS`
columns.  A candidate is rejected if it matches no rows while both sides are
non-empty, or if it leaves more than 25% of rows unmatched on *both* sides while
matching fewer than 75% of the smaller side (a strong sign that a changing
result column was included).  Rejection falls back to multiset comparison; the
chosen key is never hidden: it is stored in ``matching.key_columns``.

Matching outcomes
-----------------
``declared_key`` / ``inferred_key``
    Rows are aligned by key.  ``status`` is ``"matched"``; ``order_changed``
    reports whether the common-key sequence differs (a key alignment is still
    reliable, so it is not ``order_only``).  ``changed_rows`` counts matched
    rows whose raw cells differ; fields, paired numeric deltas and
    ``changed_fields`` use matched rows only (means/medians still describe all
    parseable numeric cells on each side).  ``rows_added`` / ``rows_removed``
    count key tuples present only after / only before.
``content_multiset``
    No reliable key, but the exact row multiset is equal.  Same order gives
    ``status="matched"``; a different order gives ``status="order_only"`` with
    ``changed_rows=0`` and ``order_changed=true``.  No numeric change is
    claimed.
``unmatched``
    No reliable key and the row multiset differs.  ``changed_rows`` and
    ``changed_rows_ratio`` are ``null``, ``fields`` and ``changed_fields`` are
    empty, and ``rows_added`` / ``rows_removed`` are exact-row multiset counts.
    Positional differences are computed only as warning data
    (``matching.positional_diff_rows`` / ``positional_changed_fields``) and are
    never counted as numeric changes.
``declared_key`` with ``status="unmatched"``
    A declared key was applicable but invalid, duplicated, empty, or named a
    missing/ambiguous column.  Same null/empty outcome as above with an explicit
    reason; no automatic fallback is attempted.
``not_applicable``
    Added/removed tables, unsupported formats, cap-limited blobs, header
    changes and inconsistent row widths.  Existing table behaviour is preserved
    (added/removed keep ``changed_rows=0`` and row counts; structural failures
    keep null counts).

Every table entry starts with a ``matching`` object::

    {"mode": "declared_key|inferred_key|content_multiset|unmatched|not_applicable",
     "status": "matched|order_only|unmatched|not_applicable",
     "key_columns": [...], "key_source": "declared|inferred"|None,
     "reliable": bool, "order_changed": bool|None,
     "rows_matched": int|None, "rows_unmatched_before": int|None,
     "rows_unmatched_after": int|None, "positional_diff_rows": int|None,
     "positional_changed_fields": [...], "note": "..."}

``reliable`` is true exactly when rows were aligned by a valid key or an equal
content multiset; it is false for unmatched and not-applicable entries.
``positional_diff_rows`` / ``positional_changed_fields`` are populated only for
``status="unmatched"`` entries (warning data); they are ``null`` / ``[]``
elsewhere.  ``rows_unmatched_before`` / ``rows_unmatched_after`` are key counts
for key modes, ``0`` for equal content multisets, and exact-row multiset counts
for unmatched entries.

Caps and disclosures
--------------------
CSV, TSV, TAB, XLSX/XLSM and DTA tables are parsed.  Blobs larger than
``MAX_TABLE_BLOB_BYTES``,
tables above ``MAX_TABLE_ROWS`` / ``MAX_TABLE_COLUMNS``, unsupported formats,
headers that differ (including the same names in a different order) and rows
whose width differs from the header are structural: they are recorded and
noted, never silently aligned.  Blank lines are skipped and counted; duplicate
column names are matched by position and noted.  Matching establishes record
alignment only: it is not evidence about scientific meaning or correctness,
and identical rows do not prove semantic equivalence.
"""

from __future__ import annotations

import csv
import io
import math
import re
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from .table_formats import (
    BINARY_TABLE_FORMATS,
    DELIMITED_FORMATS,
    TABLE_FORMATS,
    parse_binary_table,
)

__all__ = [
    "TABLE_SCHEMA_VERSION",
    "MAX_TABLE_BLOB_BYTES",
    "MAX_TABLE_ROWS",
    "MAX_TABLE_COLUMNS",
    "MAX_INFERRED_KEY_COLUMNS",
    "TABLE_FORMATS",
    "DELIMITED_FORMATS",
    "table_side_from_bytes",
    "compare_table_sides",
    "parse_table_keys",
]

#: Table/matching schema version recorded as ``observation_version`` in v0.0.12.
TABLE_SCHEMA_VERSION = "0.2"
#: Tables whose blob exceeds this many bytes are recorded but not parsed.
MAX_TABLE_BLOB_BYTES = 5 * 1024 * 1024
#: Tables with more data rows than this are recorded but not parsed.
MAX_TABLE_ROWS = 200_000
#: Tables with more columns than this are recorded but not parsed.
MAX_TABLE_COLUMNS = 1_000
#: Upper bound on inferred composite key width (greedy, low-cardinality first).
MAX_INFERRED_KEY_COLUMNS = 8

#: Formats that can be parsed into header + rows and the delimited separators
#: are defined once in :mod:`roundweft.table_formats` and re-exported here.

_EMPTY_KEY_ERROR = (
    "a table key must list one or more non-empty column names separated by commas"
)
_DUPLICATE_KEY_ERROR = "a table key must not repeat a column name"

# ---------------------------------------------------------------------------
# Token vocabularies used by automatic key inference.
#
# Identifier/design-like names may be used as keys even when their cardinality
# is high or their values change between versions (for example an ID column
# that gains a new record).  Other columns are only key candidates when they
# are non-measure, low-cardinality and have the same value multiset on both
# sides.  Measure-like names are never key candidates (even when stable).
# ---------------------------------------------------------------------------

_IDENTIFIER_TOKENS = frozenset(
    {
        "id",
        "key",
        "seq",
        "seqid",
        "sequence",
        "uid",
        "guid",
        "index",
        "idx",
        "row",
        "rowid",
        "name",
        "label",
        "code",
        "symbol",
        "ticker",
        "slug",
        "group",
        "category",
        "class",
        "metric",
        "variable",
        "term",
        "parameter",
        "param",
        "observation",
        "obs",
        "unit",
        "item",
        "record",
        "case",
        "subject",
        "participant",
        "sample",
        "run",
        "seed",
        "rep",
        "replicate",
        "round",
        "wave",
        "country",
        "state",
        "region",
        "city",
        "site",
        "center",
        "centre",
        "lab",
        "firm",
        "company",
        "industry",
        "sector",
        "year",
        "date",
        "time",
        "period",
        "quarter",
        "month",
        "week",
        "day",
        "session",
        "visit",
        "arm",
        "treatment",
        "control",
        "cohort",
        "batch",
        "block",
        "model",
        "spec",
        "scenario",
        "variant",
        "dgp",
        "type",
        "nuisance",
        "source",
        "method",
        "assignment",
        "eval",
        "pre",
        "post",
        "input",
        "n",
    }
)

_MEASURE_TOKENS = frozenset(
    {
        "mean",
        "std",
        "stdev",
        "sd",
        "median",
        "min",
        "max",
        "sum",
        "count",
        "total",
        "se",
        "sem",
        "ci",
        "lower",
        "upper",
        "p",
        "pvalue",
        "pval",
        "estimate",
        "coef",
        "coefficient",
        "effect",
        "value",
        "values",
        "result",
        "results",
        "score",
        "scores",
        "stat",
        "statistic",
        "mse",
        "rmse",
        "mae",
        "loss",
        "delta",
        "change",
        "diff",
        "ratio",
        "percent",
        "pct",
        "auc",
        "accuracy",
        "precision",
        "recall",
        "f1",
        "slope",
        "intercept",
        "variance",
        "var",
        "mcfadden",
    }
)

# ---------------------------------------------------------------------------
# Small helpers


def _extension(relative: str) -> str:
    """Return the lower-case extension of a POSIX-style relative path."""
    name = str(relative).replace("\\", "/").rsplit("/", 1)[-1]
    if "." not in name or name.startswith(".") and name.count(".") == 1:
        return "unknown"
    suffix = name.rsplit(".", 1)[-1].lower()
    return suffix or "unknown"


def _name_tokens(name: str) -> list[str]:
    """Split a column name into lower-case word tokens (camelCase aware)."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return [token for token in re.split(r"[^a-z0-9]+", text.lower()) if token]


def _is_measure_name(name: str) -> bool:
    """Whether a column name looks like a measured result rather than a design factor."""
    tokens = _name_tokens(name)
    if not tokens:
        return False
    if any(token in _MEASURE_TOKENS for token in tokens):
        return True
    # Bare ``r2`` (or a prefix label ending in ``r2``) is a result measure.  A
    # design factor such as ``r2_alpha_source`` keeps its trailing context token
    # and is therefore not treated as a measure.
    if tokens[-1] == "r2":
        return True
    return False


def _is_identifier_name(name: str) -> bool:
    """Whether a column name is identifier/design-like for key inference."""
    if _is_measure_name(name):
        return False
    return any(token in _IDENTIFIER_TOKENS for token in _name_tokens(name))


def _to_number(value: str) -> float | None:
    """Return a finite float for a numeric cell, else None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _mean_median(
    rows: Sequence[Sequence[str]] | None, index: int
) -> tuple[float | None, float | None]:
    if rows is None:
        return None, None
    values: list[float] = []
    for row in rows:
        if index < len(row):
            number = _to_number(row[index])
            if number is not None:
                values.append(number)
    if not values:
        return None, None
    return float(statistics.fmean(values)), float(statistics.median(values))


def _format_names(names: Sequence[str], limit: int = 12) -> str:
    shown = ", ".join(repr(name) for name in names[:limit])
    if len(names) > limit:
        shown += f", ... (+{len(names) - limit} more)"
    return "[" + shown + "]"


def _add_limitation(limitations: Any, text: str) -> None:
    if limitations is None:
        return
    try:
        if text not in limitations:
            limitations.append(text)
    except (AttributeError, TypeError):
        return


def _round_prefix(round_id: str) -> str:
    text = str(round_id) if round_id is not None else ""
    return f"Round {text}: " if text else ""


# ---------------------------------------------------------------------------
# Parsing


def _decode_table_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    return data.decode("utf-8-sig")


def parse_delimited(
    data: bytes,
    extension: str,
    *,
    max_rows: int = MAX_TABLE_ROWS,
    max_columns: int = MAX_TABLE_COLUMNS,
) -> dict[str, Any]:
    """Parse CSV/TSV/TAB bytes into ``header``/``rows``/``blank``.

    Raises ``ValueError`` (or ``UnicodeError``/``csv.Error``) with a reason.
    The caps are explicit so :mod:`roundweft.observations` can keep its
    monkeypatchable module constants authoritative for its own runs.
    """

    if extension not in DELIMITED_FORMATS:
        raise ValueError(
            f"format '{extension}' is not parsed by mechanical observation "
            f"{TABLE_SCHEMA_VERSION} (parse_delimited accepts csv, tsv and tab only)"
        )
    text = _decode_table_text(data)
    delimiter = DELIMITED_FORMATS[extension]
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    records: list[list[str]] = []
    blank = 0
    try:
        for row in reader:
            if len(row) == 0:
                blank += 1
                continue
            records.append(row)
    except csv.Error as error:
        raise ValueError(f"delimited text could not be parsed ({error})") from error
    header = records[0] if records else []
    rows = records[1:] if records else []
    if len(header) > max_columns:
        raise ValueError(
            f"table has {len(header)} columns, above the {max_columns}-column cap"
        )
    if len(rows) > max_rows:
        raise ValueError(
            f"table has {len(rows)} data rows, above the {max_rows}-row cap"
        )
    return {"header": header, "rows": rows, "blank": blank}


def _table_side_from_bytes(
    data: bytes | None,
    path: str,
    *,
    size: int | None = None,
    max_blob_bytes: int = MAX_TABLE_BLOB_BYTES,
    max_rows: int = MAX_TABLE_ROWS,
    max_columns: int = MAX_TABLE_COLUMNS,
) -> dict[str, Any]:
    extension = _extension(path)
    if extension not in TABLE_FORMATS:
        supported = ", ".join(TABLE_FORMATS)
        return {
            "format": extension,
            "error": (
                f"format '{extension}' is not parsed by mechanical observation "
                f"{TABLE_SCHEMA_VERSION} (supported: {supported})"
            ),
        }
    effective_size = size if isinstance(size, int) else None
    if data is None:
        if effective_size is not None and effective_size > max_blob_bytes:
            return {
                "format": extension,
                "error": (
                    f"blob size is {effective_size} bytes, above the "
                    f"{max_blob_bytes}-byte table cap; content was not parsed"
                ),
            }
        return {"format": extension, "error": "table content is not available"}
    if isinstance(data, (bytearray, memoryview)):
        data = bytes(data)
    if not isinstance(data, bytes):
        return {"format": extension, "error": "table content is not bytes"}
    if effective_size is None:
        effective_size = len(data)
    if effective_size > max_blob_bytes:
        return {
            "format": extension,
            "error": (
                f"blob size is {effective_size} bytes, above the "
                f"{max_blob_bytes}-byte table cap; content was not parsed"
            ),
        }
    try:
        if extension in BINARY_TABLE_FORMATS:
            parsed = parse_binary_table(
                data,
                extension,
                max_rows=max_rows,
                max_columns=max_columns,
            )
        else:
            parsed = parse_delimited(
                data,
                extension,
                max_rows=max_rows,
                max_columns=max_columns,
            )
    except (UnicodeError, ValueError, csv.Error) as error:
        return {"format": extension, "error": str(error)}
    side = {
        "format": extension,
        "error": None,
        "header": parsed["header"],
        "rows": parsed["rows"],
        "blank": parsed["blank"],
        "size": effective_size,
    }
    for key in (
        "sheet",
        "sheet_count",
        "header_row",
        "row_numbers",
        "version",
        "byteorder",
    ):
        if key in parsed:
            side[key] = parsed[key]
    return side


def table_side_from_bytes(
    data: bytes | None, path: str, *, size: int | None = None
) -> dict[str, Any]:
    """Parse one side of a table into a side dictionary.

    ``data`` is the raw file/blob content, or ``None`` when the side does not
    exist or could not be read.  ``path`` selects the format from its extension
    (``csv``, ``tsv`` or ``tab``); any other format returns an error side
    without parsing.  ``size`` may carry a known blob size (for example from a
    Git tree entry) so an oversized blob can be rejected without reading it.

    A successful side has keys ``format``, ``error`` (``None``), ``header``,
    ``rows``, ``blank`` and ``size``; binary formats add the metadata keys
    described in the module docstring.  A failed side has ``format`` and a
    non-empty ``error`` string.  The same parser is used for every comparison
    in :func:`compare_table_sides`.
    """

    return _table_side_from_bytes(data, path, size=size)


# ---------------------------------------------------------------------------
# Key specification parsing


def _normalize_spec_path(text: str) -> str:
    value = str(text).strip().replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    if value.startswith("/"):
        value = value.lstrip("/")
    return value


def _parse_column_text(text: str) -> tuple[list[str] | None, str | None]:
    parts = [part.strip() for part in text.split(",")]
    if not parts or any(not part for part in parts):
        return None, _EMPTY_KEY_ERROR
    if len(set(parts)) != len(parts):
        return None, _DUPLICATE_KEY_ERROR
    return parts, None


def _parse_column_value(value: Any) -> tuple[list[str] | None, str | None]:
    if isinstance(value, str):
        return _parse_column_text(value)
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        parts: list[str] = []
        for item in value:
            if not isinstance(item, str):
                return None, _EMPTY_KEY_ERROR
            parts.append(item.strip())
        if not parts or any(not part for part in parts):
            return None, _EMPTY_KEY_ERROR
        if len(set(parts)) != len(parts):
            return None, _DUPLICATE_KEY_ERROR
        return parts, None
    return None, _EMPTY_KEY_ERROR


def _empty_key_spec() -> dict[str, Any]:
    return {"global_specs": [], "path_specs": {}, "malformed": []}


def _parse_table_keys(table_keys: Any) -> dict[str, Any]:
    """Normalize raw declared-key specifications.

    Returns a small internal structure::

        {"global_specs": [{"columns": [...]|None, "error": str|None}, ...],
         "path_specs": {path: {"columns": [...]|None, "error": str|None}},
         "malformed": [str, ...]}

    ``malformed`` holds global-level problems (unsupported container type or a
    non-string item) that should make tables without a valid fitting key
    ``unmatched`` rather than silently inferred.
    """

    spec = _empty_key_spec()
    if table_keys is None:
        return spec

    if isinstance(table_keys, Mapping):
        for raw_path, raw_columns in table_keys.items():
            columns, error = _parse_column_value(raw_columns)
            path_text = "" if raw_path is None else str(raw_path)
            normalized = _normalize_spec_path(path_text)
            if normalized in ("", "*"):
                spec["global_specs"].append({"columns": columns, "error": error})
            else:
                spec["path_specs"][normalized] = {"columns": columns, "error": error}
        return spec

    if isinstance(table_keys, str):
        raw_items: list[Any] = [table_keys]
    elif isinstance(table_keys, Sequence) and not isinstance(
        table_keys, (bytes, bytearray)
    ):
        raw_items = list(table_keys)
    else:
        spec["malformed"].append(
            "table_keys must be a string, a sequence of strings, or a mapping"
        )
        return spec

    for raw in raw_items:
        if not isinstance(raw, str):
            spec["malformed"].append(
                "each table-key specification must be a string of the form "
                "'PATH=col1,col2' or 'col1,col2'"
            )
            continue
        text = raw.strip()
        if not text:
            spec["malformed"].append("table-key specification is empty")
            continue
        if "=" not in text:
            columns, error = _parse_column_text(text)
            spec["global_specs"].append({"columns": columns, "error": error})
            continue
        raw_path, raw_columns = text.split("=", 1)
        normalized = _normalize_spec_path(raw_path)
        columns, error = _parse_column_text(raw_columns)
        if normalized == "*":
            spec["global_specs"].append({"columns": columns, "error": error})
        elif not normalized:
            # ``=col1,col2`` has no table path; treat it as an explicit global
            # declaration error rather than silently applying it everywhere.
            spec["global_specs"].append(
                {"columns": None, "error": "table-key specification has an empty table path"}
            )
        else:
            spec["path_specs"][normalized] = {"columns": columns, "error": error}
    return spec


def parse_table_keys(table_keys: Any) -> dict[str, Any]:
    """Normalize raw declared-key specs into a JSON-safe summary dictionary.

    The return value has ``global_specs`` (ordered list of
    ``{"columns", "error"}``), ``path_specs`` (mapping path ->
    ``{"columns", "error"}``) and ``malformed`` (global-level error strings).
    Callers normally do not need this helper: pass the raw value straight to
    :func:`compare_table_sides`.
    """

    return _parse_table_keys(table_keys)


def _resolve_declared_key(
    spec: Mapping[str, Any], path: str, rename_from: str | None, header: Sequence[str]
) -> dict[str, Any] | None:
    """Return the applicable declared-key spec for one table, or ``None``."""
    paths: Mapping[str, Any] = spec["path_specs"]
    for candidate in (path, rename_from):
        if candidate is not None and candidate in paths:
            entry = paths[candidate]
            return {
                "columns": list(entry["columns"] or []),
                "error": entry["error"],
                "source": "declared",
            }
    for entry in spec["global_specs"]:
        columns = entry["columns"]
        if entry["error"] is None and columns and all(col in header for col in columns):
            return {"columns": list(columns), "error": None, "source": "declared"}
    errors = [entry["error"] for entry in spec["global_specs"] if entry["error"]]
    errors.extend(spec["malformed"])
    if errors:
        return {"columns": [], "error": errors[0], "source": "declared"}
    return None


# ---------------------------------------------------------------------------
# Matching record and entry construction


def _matching(
    mode: str,
    status: str,
    *,
    key_columns: Sequence[str] = (),
    key_source: str | None = None,
    reliable: bool = False,
    order_changed: bool | None = None,
    rows_matched: int | None = None,
    rows_unmatched_before: int | None = None,
    rows_unmatched_after: int | None = None,
    positional_diff_rows: int | None = None,
    positional_changed_fields: Sequence[str] = (),
    note: str = "",
) -> dict[str, Any]:
    return {
        "mode": mode,
        "status": status,
        "key_columns": list(key_columns),
        "key_source": key_source,
        "reliable": bool(reliable),
        "order_changed": order_changed,
        "rows_matched": rows_matched,
        "rows_unmatched_before": rows_unmatched_before,
        "rows_unmatched_after": rows_unmatched_after,
        "positional_diff_rows": positional_diff_rows,
        "positional_changed_fields": list(positional_changed_fields),
        "note": note,
    }


def _table_entry(
    *,
    matching: Mapping[str, Any],
    path: str,
    change: str,
    fmt: str,
    old_side: Mapping[str, Any] | None,
    new_side: Mapping[str, Any] | None,
) -> dict[str, Any]:
    old_ok = old_side is not None and old_side.get("error") is None
    new_ok = new_side is not None and new_side.get("error") is None
    return {
        "matching": dict(matching),
        "path": path,
        "change": change,
        "format": fmt,
        "rows_before": len(old_side["rows"]) if old_ok else None,
        "rows_after": len(new_side["rows"]) if new_ok else None,
        "columns_before": len(old_side["header"]) if old_ok else None,
        "columns_after": len(new_side["header"]) if new_ok else None,
        "changed_rows": None,
        "changed_rows_ratio": None,
        "changed_fields": [],
        "fields": [],
        "rows_added": None,
        "rows_removed": None,
        "note": "",
    }


def _blank_note(*sides: Mapping[str, Any] | None) -> str:
    blank = sum(
        int(side.get("blank", 0))
        for side in sides
        if side and side.get("error") is None
    )
    if not blank:
        return ""
    return f"Skipped {blank} blank line(s) while reading the table."


def _duplicate_header_note(header: Sequence[str]) -> str:
    seen: set[str] = set()
    duplicates: list[str] = []
    for name in header:
        if name in seen and name not in duplicates:
            duplicates.append(name)
        seen.add(name)
    if not duplicates:
        return ""
    return (
        "Header contains duplicate column name(s) "
        + _format_names(duplicates)
        + "; fields are reported per column position and changed_fields lists "
        "each changed name once."
    )


def _rename_note(change: str, path: str, rename_from: str | None) -> str:
    if change == "renamed" and rename_from:
        return f"Table was renamed from '{rename_from}' to '{path}'."
    return ""


def _identical_rename_note(
    change: str, old_oid: str | None, new_oid: str | None
) -> str:
    if change == "renamed" and old_oid is not None and old_oid == new_oid:
        return "Content is identical across the rename."
    return ""


def _row_count_note(old_count: int, new_count: int, detail: str) -> str:
    if old_count == new_count:
        return ""
    return f"Row counts differ (before {old_count}, after {new_count}); {detail}"


def _join_note(*parts: str) -> str:
    return " ".join(part for part in parts if part)


# ---------------------------------------------------------------------------
# Field summaries


def _field_entry(
    name: str,
    old_rows: Sequence[Sequence[str]] | None,
    new_rows: Sequence[Sequence[str]] | None,
    index: int,
    *,
    changed: bool,
    increased: int,
    decreased: int,
    deltas: Sequence[float],
) -> dict[str, Any]:
    mean_before, median_before = _mean_median(old_rows, index)
    mean_after, median_after = _mean_median(new_rows, index)
    numeric_changed = increased + decreased > 0
    if increased and decreased:
        direction = "mixed"
    elif increased:
        direction = "increased"
    elif decreased:
        direction = "decreased"
    else:
        direction = "unchanged"
    return {
        "name": name,
        "changed": bool(changed),
        "numeric_changed": numeric_changed,
        "mean_before": mean_before,
        "mean_after": mean_after,
        "median_before": median_before,
        "median_after": median_after,
        "direction": direction,
        "values_increased": increased,
        "values_decreased": decreased,
        "min_delta": float(min(deltas)) if deltas else None,
        "max_delta": float(max(deltas)) if deltas else None,
    }


def _unchanged_fields(
    header: Sequence[str],
    old_rows: Sequence[Sequence[str]] | None,
    new_rows: Sequence[Sequence[str]] | None,
) -> list[dict[str, Any]]:
    return [
        _field_entry(
            name,
            old_rows,
            new_rows,
            column,
            changed=False,
            increased=0,
            decreased=0,
            deltas=(),
        )
        for column, name in enumerate(header)
    ]


# ---------------------------------------------------------------------------
# Positional warning data (only ever informational)


def _positional_diff(
    old_rows: Sequence[Sequence[str]],
    new_rows: Sequence[Sequence[str]],
    header: Sequence[str],
) -> tuple[int, list[str]]:
    common = min(len(old_rows), len(new_rows))
    diff_rows = 0
    changed_columns = [False] * len(header)
    for row_index in range(common):
        old_row = old_rows[row_index]
        new_row = new_rows[row_index]
        if old_row == new_row:
            continue
        diff_rows += 1
        width = min(len(header), len(old_row), len(new_row))
        for column in range(width):
            if old_row[column] != new_row[column]:
                changed_columns[column] = True
    names: list[str] = []
    seen: set[str] = set()
    for column, name in enumerate(header):
        if changed_columns[column] and name not in seen:
            names.append(name)
            seen.add(name)
    return diff_rows, names


def _multiset_diff(
    old_rows: Sequence[Sequence[str]], new_rows: Sequence[Sequence[str]]
) -> tuple[int, int, bool]:
    """Return ``(rows_added, rows_removed, equal)`` by exact raw-row multiset."""
    old_counter = Counter(tuple(row) for row in old_rows)
    new_counter = Counter(tuple(row) for row in new_rows)
    added = new_counter - old_counter
    removed = old_counter - new_counter
    added_rows = sum(added.values())
    removed_rows = sum(removed.values())
    return added_rows, removed_rows, added_rows == 0 and removed_rows == 0


# ---------------------------------------------------------------------------
# Key validation / inference


def _validate_declared_key(
    header: Sequence[str],
    old_rows: Sequence[Sequence[str]],
    new_rows: Sequence[Sequence[str]],
    columns: Sequence[str],
) -> tuple[list[int] | None, str | None]:
    """Validate a declared key; return ``(key column indexes, error)``."""
    if not columns:
        return None, "declared table key does not name any columns"
    header_counts = Counter(header)
    missing = [column for column in columns if header_counts.get(column, 0) == 0]
    if missing:
        return None, (
            "declared key column(s) "
            + _format_names(missing)
            + " were not found in the table header"
        )
    ambiguous = [column for column in columns if header_counts[column] > 1]
    if ambiguous:
        return None, (
            "declared key column(s) "
            + _format_names(ambiguous)
            + " occur more than once in the table header and cannot be used unambiguously"
        )
    indexes = [header.index(column) for column in columns]
    for label, rows in (("before", old_rows), ("after", new_rows)):
        empty_rows = 0
        duplicate_group_count = 0
        duplicate_row_count = 0
        seen: dict[tuple[str, ...], int] = {}
        for row in rows:
            key = tuple(row[index].strip() for index in indexes)
            if any(part == "" for part in key):
                empty_rows += 1
                continue
            seen[key] = seen.get(key, 0) + 1
        for count in seen.values():
            if count > 1:
                duplicate_group_count += 1
                duplicate_row_count += count
        if empty_rows:
            return None, (
                f"declared key {_format_names(columns)} has empty key cell(s) on the "
                f"{label} side ({empty_rows} row(s)); every key cell must be non-empty"
            )
        if duplicate_group_count:
            return None, (
                f"declared key {_format_names(columns)} is not unique on the {label} "
                f"side ({duplicate_group_count} key value(s) repeated across "
                f"{duplicate_row_count} row(s))"
            )
    return indexes, None


def _column_profile(
    header: Sequence[str],
    old_rows: Sequence[Sequence[str]],
    new_rows: Sequence[Sequence[str]],
    index: int,
) -> dict[str, Any]:
    old_values = [row[index] for row in old_rows]
    new_values = [row[index] for row in new_rows]
    all_values = old_values + new_values
    stripped = [value.strip() for value in all_values]
    name = header[index]
    numeric_count = sum(1 for value in all_values if _to_number(value) is not None)
    distinct_all = len(set(stripped))
    return {
        "index": index,
        "name": name,
        "empty": any(value == "" for value in stripped),
        "distinct": distinct_all,
        "distinct_old": len({value.strip() for value in old_values}),
        "distinct_new": len({value.strip() for value in new_values}),
        "numeric_ratio": (
            numeric_count / len(all_values) if all_values else 0.0
        ),
        "stable": Counter(value.strip() for value in old_values)
        == Counter(value.strip() for value in new_values),
        "identifier": _is_identifier_name(name),
        "measure": _is_measure_name(name),
    }


def _candidate_eligible(profile: Mapping[str, Any], row_count: int) -> bool:
    if profile["empty"] or profile["distinct"] <= 1:
        return False
    if profile["measure"]:
        # A measure-named column that contains no numeric cells is a label
        # column, not a measure.  Long-format result summaries such as
        # ``statistic,value`` put the statistic name in ``statistic`` and the
        # number in ``value``; without this rule every column looks like a
        # measure and the table falls back to positional comparison.  Stable
        # non-empty labels may be unique (they identify rows, like an id).
        if profile["numeric_ratio"] > 0:
            return False
        return bool(profile["stable"])
    if profile["identifier"]:
        return True
    if not profile["stable"]:
        return False
    # Non-identifier columns must be low-cardinality and actually repeat.  A
    # changing or almost-unique numeric/text column is not pressed into service
    # as an identity key.
    if profile["numeric_ratio"] >= 0.8:
        cap = max(2, math.ceil(row_count * 0.25))
    else:
        cap = max(4, math.ceil(row_count * 0.5))
    return profile["distinct"] <= cap and profile["distinct"] < row_count


def _distinct_with(rows: Sequence[Sequence[str]], indexes: Sequence[int]) -> int:
    return len({tuple(row[index].strip() for index in indexes) for row in rows})


def _infer_key(
    header: Sequence[str],
    old_rows: Sequence[Sequence[str]],
    new_rows: Sequence[Sequence[str]],
) -> tuple[list[int] | None, list[str] | None, str]:
    """Infer a unique non-empty key on both sides; return ``(indexes, names, reason)``."""
    if not old_rows or not new_rows:
        return None, None, "one side has no data rows, so no key can be inferred"
    row_count = max(len(old_rows), len(new_rows))
    header_counts = Counter(header)
    profiles: list[dict[str, Any]] = []
    for index, name in enumerate(header):
        if header_counts[name] > 1:
            # Ambiguous duplicate header names cannot be named reliably as a key.
            continue
        profile = _column_profile(header, old_rows, new_rows, index)
        if _candidate_eligible(profile, row_count):
            profiles.append(profile)
    if not profiles:
        return None, None, "no identifier-like or stable low-cardinality non-measure column was available"

    # Prefer a single identifier-like column that is already unique on both sides.
    single = [
        profile
        for profile in profiles
        if profile["identifier"]
        and profile["distinct_old"] == len(old_rows)
        and profile["distinct_new"] == len(new_rows)
    ]
    if single:
        single.sort(key=lambda profile: (profile["distinct"], profile["index"]))
        chosen = [single[0]]
        return (
            [chosen[0]["index"]],
            [chosen[0]["name"]],
            "",
        )

    # Greedy composite, low cardinality first (ties by header position),
    # skipping columns that add no new distinct tuple on either side.
    ordered = sorted(
        profiles,
        key=lambda profile: (profile["distinct"], profile["index"]),
    )
    chosen = []
    chosen_indexes: list[int] = []
    for profile in ordered:
        if len(chosen_indexes) >= MAX_INFERRED_KEY_COLUMNS:
            break
        candidate_indexes = chosen_indexes + [profile["index"]]
        old_distinct = _distinct_with(old_rows, candidate_indexes)
        new_distinct = _distinct_with(new_rows, candidate_indexes)
        previous_old = _distinct_with(old_rows, chosen_indexes) if chosen_indexes else 0
        previous_new = _distinct_with(new_rows, chosen_indexes) if chosen_indexes else 0
        if old_distinct == previous_old and new_distinct == previous_new:
            continue
        chosen.append(profile)
        chosen_indexes = candidate_indexes
        if old_distinct == len(old_rows) and new_distinct == len(new_rows):
            break

    names = [profile["name"] for profile in chosen]
    if not chosen_indexes:
        return None, None, "no candidate column added any discriminating power"
    old_distinct = _distinct_with(old_rows, chosen_indexes)
    new_distinct = _distinct_with(new_rows, chosen_indexes)
    if old_distinct != len(old_rows) or new_distinct != len(new_rows):
        if len(chosen_indexes) >= MAX_INFERRED_KEY_COLUMNS:
            return (
                None,
                None,
                f"candidate columns {_format_names(names)} did not identify all rows "
                f"within the {MAX_INFERRED_KEY_COLUMNS}-column inference limit",
            )
        return None, None, "candidate columns did not uniquely identify rows on both sides"

    # Quality guard for heuristic (non-identifier) composite keys: a key that
    # is partly a changed result column shows up as large symmetric orphan sets
    # with few matched rows.  Pure identifier keys are trusted: a changed key
    # value is a removed record plus an added record, exactly as documented,
    # not a reason to discard the key and fall back to multiset comparison.
    if any(not profile["identifier"] for profile in chosen):
        old_keys = {
            tuple(row[index].strip() for index in chosen_indexes) for row in old_rows
        }
        new_keys = {
            tuple(row[index].strip() for index in chosen_indexes) for row in new_rows
        }
        matched = len(old_keys & new_keys)
        before_only = len(old_keys) - matched
        after_only = len(new_keys) - matched
        smaller = min(len(old_rows), len(new_rows))
        if matched == 0:
            return (
                None,
                None,
                f"candidate key {_format_names(names)} matched no rows between the two sides",
            )
        if (
            matched * 4 < smaller * 3
            and before_only * 4 > len(old_rows)
            and after_only * 4 > len(new_rows)
        ):
            return (
                None,
                None,
                f"candidate key {_format_names(names)} was rejected after leaving "
                f"{before_only} row(s) only before and {after_only} row(s) only after "
                f"({matched} matched), which suggests a changing result column was included",
            )
    return chosen_indexes, names, ""


# ---------------------------------------------------------------------------
# Comparison paths


def _not_applicable_note(reason: str) -> str:
    return f"Not applicable: {reason}"


def _unparsed_entry(
    *,
    path: str,
    change: str,
    fmt: str,
    old_side: Mapping[str, Any] | None,
    new_side: Mapping[str, Any] | None,
    round_id: str,
    limitations: Any,
) -> tuple[dict[str, Any], int]:
    reasons: list[str] = []
    for label, side in (("before", old_side), ("after", new_side)):
        if side is not None and side.get("error"):
            reasons.append(f"{label}: {side['error']}")
    if not reasons:
        for label, side in (("before", old_side), ("after", new_side)):
            if side is None and (
                (change == "added" and label == "after")
                or (change == "removed" and label == "before")
                or change in ("modified", "renamed")
            ):
                reasons.append(f"{label}: table content is not available")
    if not reasons:
        reasons.append("table could not be compared")
    matching = _matching(
        "not_applicable",
        "not_applicable",
        note=_not_applicable_note(
            "table content could not be parsed or compared; row matching was not performed."
        ),
    )
    entry = _table_entry(
        matching=matching,
        path=path,
        change=change,
        fmt=fmt,
        old_side=old_side,
        new_side=new_side,
    )
    entry["note"] = "; ".join(reasons) + ". Row-by-row comparison was not performed."
    prefix = _round_prefix(round_id)
    for reason in reasons:
        _add_limitation(
            limitations,
            f"{prefix}table '{path}' was not compared ({reason}).",
        )
    return entry, 0


def _structural_header_entry(
    *,
    old_side: Mapping[str, Any],
    new_side: Mapping[str, Any],
    path: str,
    change: str,
    fmt: str,
    rename_from: str | None,
    old_oid: str | None,
    new_oid: str | None,
    round_id: str,
    limitations: Any,
) -> tuple[dict[str, Any], int]:
    old_header = old_side["header"]
    new_header = new_side["header"]
    matching = _matching(
        "not_applicable",
        "not_applicable",
        note=_not_applicable_note(
            "the column header changed, so rows were not matched by key or position."
        ),
    )
    entry = _table_entry(
        matching=matching,
        path=path,
        change=change,
        fmt=fmt,
        old_side=old_side,
        new_side=new_side,
    )
    note_parts = [
        _rename_note(change, path, rename_from),
        _identical_rename_note(change, old_oid, new_oid),
        f"Column header changed from {_format_names(old_header)} to "
        f"{_format_names(new_header)}; row-by-row comparison was not performed.",
        _blank_note(old_side, new_side),
    ]
    entry["note"] = _join_note(*note_parts)
    _add_limitation(
        limitations,
        f"{_round_prefix(round_id)}table '{path}' had a column-header change; no "
        "row-by-row or field-level comparison was performed.",
    )
    return entry, 0


def _structural_width_entry(
    *,
    old_side: Mapping[str, Any],
    new_side: Mapping[str, Any],
    path: str,
    change: str,
    fmt: str,
    rename_from: str | None,
    old_oid: str | None,
    new_oid: str | None,
    round_id: str,
    limitations: Any,
) -> tuple[dict[str, Any], int]:
    matching = _matching(
        "not_applicable",
        "not_applicable",
        note=_not_applicable_note(
            "some rows differ in width from the header, so rows were not matched by "
            "key or position."
        ),
    )
    entry = _table_entry(
        matching=matching,
        path=path,
        change=change,
        fmt=fmt,
        old_side=old_side,
        new_side=new_side,
    )
    note_parts = [
        _rename_note(change, path, rename_from),
        _identical_rename_note(change, old_oid, new_oid),
        "Some rows have a different number of cells than the header; row-by-row "
        "comparison was not performed.",
        _blank_note(old_side, new_side),
    ]
    entry["note"] = _join_note(*note_parts)
    _add_limitation(
        limitations,
        f"{_round_prefix(round_id)}table '{path}' had rows whose width differs from the "
        "header; no row-by-row or field-level comparison was performed.",
    )
    return entry, 0


def _added_removed_entry(
    *,
    old_side: Mapping[str, Any] | None,
    new_side: Mapping[str, Any] | None,
    path: str,
    change: str,
    fmt: str,
    round_id: str,
    limitations: Any,
) -> tuple[dict[str, Any], int]:
    side = new_side if change == "added" else old_side
    other = old_side if change == "added" else new_side
    assert side is not None
    header = side["header"]
    rows = side["rows"]
    width_ok = all(len(row) == len(header) for row in rows)
    notes: list[str] = []
    if not header and not rows:
        notes.append(
            "Table is empty (no header row); "
            + ("0 rows were added." if change == "added" else "0 rows were removed.")
        )
        fields: list[dict[str, Any]] = []
    elif not width_ok:
        notes.append(
            "Some rows have a different number of cells than the header; field "
            "statistics were not computed."
        )
        fields = []
        _add_limitation(
            limitations,
            f"{_round_prefix(round_id)}table '{path}' was added/removed with inconsistent "
            "row widths; field statistics were not computed.",
        )
    else:
        fields = [
            _field_entry(
                name,
                rows if change == "removed" else None,
                rows if change == "added" else None,
                index,
                changed=False,
                increased=0,
                decreased=0,
                deltas=(),
            )
            for index, name in enumerate(header)
        ]
        if change == "added":
            notes.append(
                f"Table was added; all {len(rows)} data row(s) are new. Field "
                "statistics describe the added table; no numeric change is claimed."
            )
        else:
            notes.append(
                f"Table was removed; all {len(rows)} data row(s) are gone. Field "
                "statistics describe the removed table; no numeric change is claimed."
            )
    if not notes:
        notes.append(
            "Table was added; no row-by-row comparison was performed."
            if change == "added"
            else "Table was removed; no row-by-row comparison was performed."
        )
    matching = _matching(
        "not_applicable",
        "not_applicable",
        note=_not_applicable_note(
            "the table was added, so there is no before/after version to match against."
            if change == "added"
            else "the table was removed, so there is no before/after version to match against."
        ),
    )
    entry = _table_entry(
        matching=matching,
        path=path,
        change=change,
        fmt=fmt,
        old_side=old_side,
        new_side=new_side,
    )
    entry["fields"] = fields
    entry["changed_rows"] = 0
    entry["changed_rows_ratio"] = None
    entry["changed_fields"] = []
    entry["rows_added"] = len(rows) if change == "added" else 0
    entry["rows_removed"] = len(rows) if change == "removed" else 0
    entry["note"] = _join_note(
        *notes,
        _blank_note(side, other),
        _duplicate_header_note(header),
    )
    return entry, 0


def _declared_unmatched_entry(
    *,
    old_side: Mapping[str, Any],
    new_side: Mapping[str, Any],
    path: str,
    change: str,
    fmt: str,
    rename_from: str | None,
    old_oid: str | None,
    new_oid: str | None,
    round_id: str,
    limitations: Any,
    key_columns: Sequence[str],
    error: str,
) -> tuple[dict[str, Any], int]:
    old_header = old_side["header"]
    old_rows = old_side["rows"]
    new_rows = new_side["rows"]
    added, removed, _equal = _multiset_diff(old_rows, new_rows)
    positional_rows, positional_fields = _positional_diff(
        old_rows, new_rows, old_header
    )
    reason = f"Declared table key was invalid: {error}."
    matching_note = (
        f"{reason} Rows were not aligned; changed_rows is null and fields are empty. "
        "Positional differences are informational only and are not counted as numeric "
        "changes."
    )
    if positional_rows or positional_fields:
        matching_note += (
            f" Positional comparison would show {positional_rows} differing row(s)"
            + (
                f" in fields {_format_names(positional_fields)}"
                if positional_fields
                else ""
            )
            + "."
        )
    matching = _matching(
        "declared_key",
        "unmatched",
        key_columns=key_columns,
        key_source="declared",
        reliable=False,
        order_changed=None,
        rows_matched=None,
        rows_unmatched_before=removed,
        rows_unmatched_after=added,
        positional_diff_rows=positional_rows,
        positional_changed_fields=positional_fields,
        note=matching_note,
    )
    entry = _table_entry(
        matching=matching,
        path=path,
        change=change,
        fmt=fmt,
        old_side=old_side,
        new_side=new_side,
    )
    table_note = (
        f"{reason} Rows were not aligned, so changed_rows is null and fields are empty; "
        "positional differences are informational only and are not counted as numeric "
        "changes."
    )
    if positional_rows or positional_fields:
        table_note += (
            f" Positional comparison would show {positional_rows} differing row(s)"
            + (
                f" in fields {_format_names(positional_fields)}"
                if positional_fields
                else ""
            )
            + "."
        )
    entry["note"] = _join_note(
        _rename_note(change, path, rename_from),
        _identical_rename_note(change, old_oid, new_oid),
        _row_count_note(len(old_rows), len(new_rows), "rows were not aligned."),
        table_note,
        _duplicate_header_note(old_header),
        _blank_note(old_side, new_side),
    )
    entry["rows_added"] = added
    entry["rows_removed"] = removed
    _add_limitation(
        limitations,
        f"{_round_prefix(round_id)}table '{path}' had an invalid declared table key "
        f"({error}); rows were not aligned and no numeric change is claimed.",
    )
    return entry, 0


def _key_entry(
    *,
    old_side: Mapping[str, Any],
    new_side: Mapping[str, Any],
    path: str,
    change: str,
    fmt: str,
    rename_from: str | None,
    old_oid: str | None,
    new_oid: str | None,
    key_indexes: Sequence[int],
    key_columns: Sequence[str],
    key_source: str,
    mode: str,
) -> tuple[dict[str, Any], int]:
    header = old_side["header"]
    old_rows = old_side["rows"]
    new_rows = new_side["rows"]
    column_count = len(header)
    old_keys = [
        tuple(row[index].strip() for index in key_indexes) for row in old_rows
    ]
    new_keys = [
        tuple(row[index].strip() for index in key_indexes) for row in new_rows
    ]
    old_map = {key: row for key, row in zip(old_keys, old_rows)}
    new_map = {key: row for key, row in zip(new_keys, new_rows)}
    common_old = [key for key in old_keys if key in new_map]
    common_new = [key for key in new_keys if key in old_map]
    pairs = [(old_map[key], new_map[key]) for key in common_old]
    order_changed = common_old != common_new
    rows_matched = len(pairs)
    rows_removed = len(old_keys) - rows_matched
    rows_added = len(new_keys) - rows_matched

    changed_rows = 0
    numeric_rows = 0
    field_changed = [False] * column_count
    field_increased = [0] * column_count
    field_decreased = [0] * column_count
    field_deltas: list[list[float]] = [[] for _ in range(column_count)]
    for old_row, new_row in pairs:
        if old_row != new_row:
            changed_rows += 1
        row_numeric = False
        for column in range(column_count):
            old_cell = old_row[column]
            new_cell = new_row[column]
            if old_cell != new_cell:
                field_changed[column] = True
            old_number = _to_number(old_cell)
            new_number = _to_number(new_cell)
            if old_number is not None and new_number is not None:
                delta = new_number - old_number
                if delta != 0.0:
                    field_deltas[column].append(delta)
                    if delta > 0:
                        field_increased[column] += 1
                        row_numeric = True
                    else:
                        field_decreased[column] += 1
                        row_numeric = True
        if row_numeric:
            numeric_rows += 1

    fields = [
        _field_entry(
            name,
            old_rows,
            new_rows,
            column,
            changed=field_changed[column],
            increased=field_increased[column],
            decreased=field_decreased[column],
            deltas=field_deltas[column],
        )
        for column, name in enumerate(header)
    ]
    changed_fields: list[str] = []
    seen_names: set[str] = set()
    for column, name in enumerate(header):
        if field_changed[column] and name not in seen_names:
            changed_fields.append(name)
            seen_names.add(name)

    key_label = "declared" if key_source == "declared" else "inferred"
    matching_note = (
        f"Rows matched by {key_label} key {_format_names(key_columns)}; "
        f"{changed_rows} matched row(s) changed."
    )
    if rows_removed or rows_added:
        matching_note += (
            f" Keys only before: {rows_removed}; only after: {rows_added} "
            "(reported as rows_removed/rows_added)."
        )
    if order_changed:
        matching_note += " Common-key row order changed."
    if rows_matched == 0 and (old_rows or new_rows):
        matching_note += " No key tuples overlap between the two sides."
    matching = _matching(
        mode,
        "matched",
        key_columns=key_columns,
        key_source=key_source,
        reliable=True,
        order_changed=order_changed,
        rows_matched=rows_matched,
        rows_unmatched_before=rows_removed,
        rows_unmatched_after=rows_added,
        positional_diff_rows=None,
        positional_changed_fields=[],
        note=matching_note,
    )
    entry = _table_entry(
        matching=matching,
        path=path,
        change=change,
        fmt=fmt,
        old_side=old_side,
        new_side=new_side,
    )
    entry["changed_rows"] = changed_rows
    entry["changed_rows_ratio"] = (
        changed_rows / len(old_rows) if len(old_rows) > 0 else None
    )
    entry["changed_fields"] = changed_fields
    entry["fields"] = fields
    entry["rows_added"] = rows_added
    entry["rows_removed"] = rows_removed
    entry["note"] = _join_note(
        _rename_note(change, path, rename_from),
        _identical_rename_note(change, old_oid, new_oid),
        _row_count_note(
            len(old_rows),
            len(new_rows),
            f"rows were aligned by {key_label} key and rows_added/rows_removed count "
            "unmatched keys.",
        ),
        (
            "Common-key row order changed; rows were aligned by key, not by position."
            if order_changed
            else ""
        ),
        _duplicate_header_note(header),
        _blank_note(old_side, new_side),
    )
    return entry, numeric_rows


def _content_multiset_entry(
    *,
    old_side: Mapping[str, Any],
    new_side: Mapping[str, Any],
    path: str,
    change: str,
    fmt: str,
    rename_from: str | None,
    old_oid: str | None,
    new_oid: str | None,
    rejection_note: str,
) -> tuple[dict[str, Any], int]:
    header = old_side["header"]
    old_rows = old_side["rows"]
    new_rows = new_side["rows"]
    order_changed = list(old_rows) != list(new_rows)
    status = "order_only" if order_changed else "matched"
    fields = _unchanged_fields(header, old_rows, new_rows)
    # Distinguish "no key was available" from "key inference tried and rejected
    # a candidate"; both are reported so a reader can inspect the assumption.
    no_key = "No reliable row key was declared or inferred"
    if rejection_note:
        no_key += f" ({rejection_note})"
    if order_changed:
        matching_note = (
            f"{no_key}; rows match as an unordered content multiset but their order "
            "changed. changed_rows is 0 and no numeric change is claimed."
        )
        table_note = (
            "No reliable row key was declared or inferred; row order changed but rows "
            "are the same unordered multiset, so changed_rows is 0 and no numeric change "
            "is claimed."
        )
    else:
        matching_note = (
            f"{no_key}; rows match as an unordered content multiset in the same order, "
            "so no row or numeric change is claimed."
        )
        table_note = (
            "No reliable row key was declared or inferred; row contents match as an "
            "unordered multiset in the same order, so no row or numeric change is claimed."
        )
    matching = _matching(
        "content_multiset",
        status,
        reliable=True,
        order_changed=order_changed,
        rows_matched=len(old_rows),
        rows_unmatched_before=0,
        rows_unmatched_after=0,
        positional_diff_rows=None,
        positional_changed_fields=[],
        note=matching_note,
    )
    entry = _table_entry(
        matching=matching,
        path=path,
        change=change,
        fmt=fmt,
        old_side=old_side,
        new_side=new_side,
    )
    entry["changed_rows"] = 0
    entry["changed_rows_ratio"] = 0.0 if len(old_rows) > 0 else None
    entry["changed_fields"] = []
    entry["fields"] = fields
    entry["rows_added"] = 0
    entry["rows_removed"] = 0
    entry["note"] = _join_note(
        _rename_note(change, path, rename_from),
        _identical_rename_note(change, old_oid, new_oid),
        table_note,
        "Table has no header row (empty file); there are no fields to compare."
        if not header
        else "",
        _duplicate_header_note(header),
        _blank_note(old_side, new_side),
    )
    return entry, 0


def _unmatched_entry(
    *,
    old_side: Mapping[str, Any],
    new_side: Mapping[str, Any],
    path: str,
    change: str,
    fmt: str,
    rename_from: str | None,
    old_oid: str | None,
    new_oid: str | None,
    round_id: str,
    limitations: Any,
    rejection_note: str,
) -> tuple[dict[str, Any], int]:
    header = old_side["header"]
    old_rows = old_side["rows"]
    new_rows = new_side["rows"]
    added, removed, _equal = _multiset_diff(old_rows, new_rows)
    positional_rows, positional_fields = _positional_diff(old_rows, new_rows, header)
    no_key = "No reliable row key was declared or inferred"
    if rejection_note:
        no_key += f" ({rejection_note})"
    matching_note = (
        f"{no_key}; row multiset differs ({removed} row(s) only before, {added} row(s) "
        "only after). Rows were not aligned: changed_rows is null, fields are empty, "
        "and positional differences are informational only and are not counted as "
        "numeric changes."
    )
    if positional_rows or positional_fields:
        matching_note += (
            f" Positional comparison would show {positional_rows} differing row(s)"
            + (
                f" in fields {_format_names(positional_fields)}"
                if positional_fields
                else ""
            )
            + "."
        )
    matching = _matching(
        "unmatched",
        "unmatched",
        reliable=False,
        order_changed=None,
        rows_matched=None,
        rows_unmatched_before=removed,
        rows_unmatched_after=added,
        positional_diff_rows=positional_rows,
        positional_changed_fields=positional_fields,
        note=matching_note,
    )
    entry = _table_entry(
        matching=matching,
        path=path,
        change=change,
        fmt=fmt,
        old_side=old_side,
        new_side=new_side,
    )
    entry["changed_rows"] = None
    entry["changed_rows_ratio"] = None
    entry["changed_fields"] = []
    entry["fields"] = []
    entry["rows_added"] = added
    entry["rows_removed"] = removed
    table_note = (
        f"{no_key}; row multisets differ ({removed} row(s) only before, {added} row(s) "
        "only after), so rows were not aligned. changed_rows is null and fields are "
        "empty; positional differences are informational only and are not counted as "
        "numeric changes."
    )
    if positional_rows or positional_fields:
        table_note += (
            f" Positional comparison would show {positional_rows} differing row(s)"
            + (
                f" in fields {_format_names(positional_fields)}"
                if positional_fields
                else ""
            )
            + "."
        )
    entry["note"] = _join_note(
        _rename_note(change, path, rename_from),
        _identical_rename_note(change, old_oid, new_oid),
        _row_count_note(
            len(old_rows), len(new_rows), "rows were not aligned by position."
        ),
        table_note,
        "Table has no header row (empty file); there are no fields to compare."
        if not header
        else "",
        _duplicate_header_note(header),
        _blank_note(old_side, new_side),
    )
    _add_limitation(
        limitations,
        f"{_round_prefix(round_id)}table '{path}' rows could not be aligned because no "
        "reliable row key was found; positional differences are informational only and "
        "no numeric change is claimed.",
    )
    return entry, 0


# ---------------------------------------------------------------------------
# Public comparison API


def column_permutation(before, after):
    """Return source indexes in destination order for a safe header reorder."""
    if before == after or len(before) != len(after) or not all(s.strip() for s in before):
        return None
    indexes = {name: i for i, name in enumerate(before)}
    if len(indexes) != len(before) or set(indexes) != set(after):
        return None
    return [indexes[name] for name in after]


def compare_table_sides(
    old_side: Mapping[str, Any] | None,
    new_side: Mapping[str, Any] | None,
    *,
    path: str,
    change: str,
    rename_from: str | None = None,
    old_oid: str | None = None,
    new_oid: str | None = None,
    round_id: str = "",
    table_keys: Any = None,
    limitations: Any = None,
) -> tuple[dict[str, Any], int]:
    """Compare two table sides and return ``(table_entry, numeric_changed_rows)``.

    ``path`` is the table's destination path (the old path for a removed table);
    it determines ``format`` and the path-specific declared-key lookup.
    ``change`` must be ``added``, ``removed``, ``modified`` or ``renamed``.
    ``rename_from`` is the old path of a renamed table.  ``old_oid`` / ``new_oid``
    are optional Git blob ids, used only to note that a rename kept identical
    content.  ``round_id`` prefixes limitation messages.  ``table_keys`` is the
    raw declared-key specification (see :func:`parse_table_keys`).
    ``limitations``, when a list is supplied, receives deduplicated limitation
    messages for structural failures and unalignable tables.

    The returned entry contains the pre-v0.2 table keys plus ``matching`` as its
    first key.  ``numeric_changed_rows`` counts matched rows with at least one
    nonzero paired numeric delta among reliably aligned rows; it is 0 for
    order-only, unmatched and not-applicable outcomes.
    """

    change_text = str(change).strip().lower()
    if change_text not in {"added", "removed", "modified", "renamed"}:
        raise ValueError(
            f"change must be added, removed, modified or renamed, not {change!r}"
        )
    fmt = _extension(path)
    old = old_side if isinstance(old_side, Mapping) else None
    new = new_side if isinstance(new_side, Mapping) else None

    if change_text == "added":
        if new is None or new.get("error"):
            return _unparsed_entry(
                path=path,
                change=change_text,
                fmt=fmt,
                old_side=old,
                new_side=new,
                round_id=round_id,
                limitations=limitations,
            )
        return _added_removed_entry(
            old_side=old,
            new_side=new,
            path=path,
            change=change_text,
            fmt=fmt,
            round_id=round_id,
            limitations=limitations,
        )

    if change_text == "removed":
        if old is None or old.get("error"):
            return _unparsed_entry(
                path=path,
                change=change_text,
                fmt=fmt,
                old_side=old,
                new_side=new,
                round_id=round_id,
                limitations=limitations,
            )
        return _added_removed_entry(
            old_side=old,
            new_side=new,
            path=path,
            change=change_text,
            fmt=fmt,
            round_id=round_id,
            limitations=limitations,
        )

    # modified or renamed: both sides must exist and parse
    if (
        old is None
        or new is None
        or old.get("error")
        or new.get("error")
    ):
        return _unparsed_entry(
            path=path,
            change=change_text,
            fmt=fmt,
            old_side=old,
            new_side=new,
            round_id=round_id,
            limitations=limitations,
        )

    old_header = old["header"]
    new_header = new["header"]
    old_rows = old["rows"]
    new_rows = new["rows"]
    order = column_permutation(old_header, new_header)
    if order is not None and all(
        len(row) == len(order) for rows in (old_rows, new_rows) for row in rows
    ):
        # Keep original sides intact for the baseline and callers reusing them.
        aligned = dict(old, header=new_header,
                       rows=[[row[i] for i in order] for row in old_rows])
        entry, changed = compare_table_sides(
            aligned, new, path=path, change=change_text, rename_from=rename_from,
            old_oid=old_oid, new_oid=new_oid, round_id=round_id,
            table_keys=table_keys, limitations=limitations,
        )
        entry["column_order_changed"] = True
        entry["note"] = "Columns aligned by name after a reorder. " + (entry.get("note") or "")
        return entry, changed
    if old_header != new_header:
        return _structural_header_entry(
            old_side=old,
            new_side=new,
            path=path,
            change=change_text,
            fmt=fmt,
            rename_from=rename_from,
            old_oid=old_oid,
            new_oid=new_oid,
            round_id=round_id,
            limitations=limitations,
        )
    column_count = len(old_header)
    bad_width = any(len(row) != column_count for row in old_rows) or any(
        len(row) != column_count for row in new_rows
    )
    if bad_width:
        return _structural_width_entry(
            old_side=old,
            new_side=new,
            path=path,
            change=change_text,
            fmt=fmt,
            rename_from=rename_from,
            old_oid=old_oid,
            new_oid=new_oid,
            round_id=round_id,
            limitations=limitations,
        )

    spec = _parse_table_keys(table_keys)
    declared = _resolve_declared_key(spec, path, rename_from, old_header)
    if declared is not None:
        if declared["error"]:
            return _declared_unmatched_entry(
                old_side=old,
                new_side=new,
                path=path,
                change=change_text,
                fmt=fmt,
                rename_from=rename_from,
                old_oid=old_oid,
                new_oid=new_oid,
                round_id=round_id,
                limitations=limitations,
                key_columns=declared["columns"],
                error=declared["error"],
            )
        key_indexes, error = _validate_declared_key(
            old_header, old_rows, new_rows, declared["columns"]
        )
        if error is not None or key_indexes is None:
            return _declared_unmatched_entry(
                old_side=old,
                new_side=new,
                path=path,
                change=change_text,
                fmt=fmt,
                rename_from=rename_from,
                old_oid=old_oid,
                new_oid=new_oid,
                round_id=round_id,
                limitations=limitations,
                key_columns=declared["columns"],
                error=error or "declared table key could not be validated",
            )
        return _key_entry(
            old_side=old,
            new_side=new,
            path=path,
            change=change_text,
            fmt=fmt,
            rename_from=rename_from,
            old_oid=old_oid,
            new_oid=new_oid,
            key_indexes=key_indexes,
            key_columns=declared["columns"],
            key_source="declared",
            mode="declared_key",
        )

    key_indexes, key_names, rejection_note = _infer_key(
        old_header, old_rows, new_rows
    )
    if key_indexes is not None and key_names is not None:
        return _key_entry(
            old_side=old,
            new_side=new,
            path=path,
            change=change_text,
            fmt=fmt,
            rename_from=rename_from,
            old_oid=old_oid,
            new_oid=new_oid,
            key_indexes=key_indexes,
            key_columns=key_names,
            key_source="inferred",
            mode="inferred_key",
        )

    _added, _removed, equal = _multiset_diff(old_rows, new_rows)
    if equal:
        return _content_multiset_entry(
            old_side=old,
            new_side=new,
            path=path,
            change=change_text,
            fmt=fmt,
            rename_from=rename_from,
            old_oid=old_oid,
            new_oid=new_oid,
            rejection_note=rejection_note,
        )
    return _unmatched_entry(
        old_side=old,
        new_side=new,
        path=path,
        change=change_text,
        fmt=fmt,
        rename_from=rename_from,
        old_oid=old_oid,
        new_oid=new_oid,
        round_id=round_id,
        limitations=limitations,
        rejection_note=rejection_note,
    )
