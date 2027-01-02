"""Mechanical observation engine for Roundweft (v0.0.12).

This module is the model-free observation layer.  It turns a round timeline
returned by :func:`roundweft.discovery.infer_rounds` into an objective,
JSON-safe record of what changed: files, material categories, code line counts,
result-table row/column/numeric changes with explicit row matching, and
mechanical repetition candidates.  It never calls a model, never uses the
network, never copies a snapshot and never modifies the observed project.

Schema (observation v0.2)
-------------------------

``build_observations(project_root, inference, *, title=None, generated_at=None,
table_keys=None)`` returns a dictionary with this shape::

    {
      "observation_version": "0.2",
      "kind": "mechanical_observation",
      "generated_at": "<ISO-8601 UTC>",
      "project": {"id": "proj-...", "title": "...", "root": "<absolute path>"},
      "method": "git-history | declared | round-paths | dated-workdirs | mtime",
      "confidence": "high | medium | low",
      "rounds": [Round, ...],
      "summary": Summary,
      "limitations": ["..."],
      "semantic_layer": {"included": false, "note": "Basic mode: ..."}
    }

``project.id`` is derived exactly like the semantic monitor's project id
(``proj-`` + first 12 hex digits of SHA-256 over ``title + "\\0" + root``), so a
Basic run and a monitored run of the same folder agree.  ``method`` and
``confidence`` are copied from ``inference``.  ``generated_at`` is normalised
to UTC; when it is omitted the current time is used, so pass an explicit stamp
for byte-identical output across calls.

Round
~~~~~

::

    {
      "id": "09",
      "title": "...",
      "source": {"kind": "...", "ref": "...", "date": "..."|null, "subject": "..."|null},
      "parent": null | {"ref": "...", "date": "..."|null, "subject": "..."|null},
      "date": "..."|null,
      "files": {"added": [...], "modified": [...], "removed": [...],
                "renamed": [{"from": "...", "to": "..."}]},
      "categories": {"code": {"count": n, "paths": [...]}, ...},
      "code": {"changed_files": n, "added_lines": n|null, "removed_lines": n|null},
      "tables": [Table, ...],
      "repetition": {"candidate": bool, "signals": [...],
                     "exact_duplicate_files": [...], "note": "..."},
      "notes": ["..."],
      "inventory": [{"path": "...", "change": "added|modified|removed|renamed|present",
                     "category": "...", "sha256": "..."|null, "size_bytes": n|null,
                     "table": {"format": "...", "rows": n|null, "columns": n|null}|null}]
    }

``files`` lists root-relative forward-slash paths visible after the default
hidden/machinery and sensitive-file filters (the same defaults used by
:mod:`roundweft.safety` and :mod:`roundweft.material`).  ``categories`` contains
only categories that occur, keyed by the :func:`roundweft.material.classify_material`
names; a renamed file is counted under its destination path.  ``inventory`` is
always present: for a Git round it lists the visible changed files (with the
SHA-256 of the new content, or of the old content for a removal); for a
non-Git fallback it lists the round's current source files.  ``parent`` is
null for a root commit and for non-Git rounds.  Merge commits are compared
against their first parent only.

Table
~~~~~

::

    {
      "matching": {
        "mode": "declared_key|inferred_key|content_multiset|unmatched|not_applicable",
        "status": "matched|order_only|unmatched|not_applicable",
        "key_columns": ["..."], "key_source": "declared|inferred"|null,
        "reliable": bool, "order_changed": bool|null,
        "rows_matched": n|null, "rows_unmatched_before": n|null,
        "rows_unmatched_after": n|null, "positional_diff_rows": n|null,
        "positional_changed_fields": ["..."], "note": "..."
      },
      "path": "...", "change": "added|modified|removed|renamed",
      "format": "csv|tsv|tab|xlsx|...",
      "rows_before": n|null, "rows_after": n|null,
      "columns_before": n|null, "columns_after": n|null,
      "changed_rows": n|null, "changed_rows_ratio": float|null,
      "changed_fields": ["..."],
      "fields": [{
        "name": "...", "changed": bool, "numeric_changed": bool,
        "mean_before": float|null, "mean_after": float|null,
        "median_before": float|null, "median_after": float|null,
        "direction": "increased|decreased|mixed|unchanged",
        "values_increased": n, "values_decreased": n,
        "min_delta": float|null, "max_delta": float|null
      }],
      "rows_added": n|null, "rows_removed": n|null,
      "note": "..."
    }

Row-matching rules (v0.0.12; see :mod:`roundweft.table_diff` for the full
contract and public API):

* Tables are compared by :func:`roundweft.table_diff.compare_table_sides`.
  Every entry starts with ``matching`` and otherwise keeps the v0.1 keys.
* Declared keys come from ``table_keys`` (raw ``--table-key`` specs): a global
  ``col1,col2`` applies to the first global spec whose columns all occur in the
  table header, and a path-specific ``PATH=col1,col2`` applies to that table and
  overrides a global key.  A declared key must name columns that exist exactly
  once in the header, have non-empty key cells, and be unique on both sides;
  otherwise the table is ``declared_key`` / ``unmatched`` with an explicit note
  and no automatic fallback.
* Without an applicable declared key, a unique identifier-like column is used
  when one exists; otherwise a greedy low-cardinality composite of
  non-measure columns is inferred (for example the public ``nuisance_r2``
  design factors).  Result-like columns (``*_mean``, ``*_std``, ``estimate``,
  ``value``, bare ``r2``, ``mcfadden``, ...) are never key candidates, and
  low-cardinality candidates must have the same value multiset on both sides.
* Key modes align rows by the trimmed, case-sensitive key tuple, count changed
  matched rows, and count unmatched keys as ``rows_added`` / ``rows_removed``.
  A key-based reorder keeps ``status="matched"`` with ``order_changed=true``
  and ``changed_rows=0``.
* Without a reliable key, exact raw rows are compared as an unordered multiset.
  Equal multisets in a different order are ``content_multiset`` / ``order_only``
  with ``changed_rows=0`` and ``order_changed=true``.  Unequal multisets are
  ``unmatched``: ``changed_rows`` / ``changed_rows_ratio`` are null,
  ``fields`` / ``changed_fields`` are empty, ``rows_added`` / ``rows_removed``
  are exact-row multiset counts, and positional differences appear only as
  warning data in ``matching.positional_diff_rows`` /
  ``matching.positional_changed_fields``.  Positional differences are never
  reported as numeric change.  The same outcome applies to an invalid declared
  key (with ``mode="declared_key"`` and an explicit reason).
* ``numeric_changed_rows`` (used by summary numeric totals) counts matched rows
  with at least one nonzero paired numeric delta; it is 0 for order-only,
  unmatched and not-applicable outcomes.  Numeric change claims therefore only
  come from reliably aligned rows.
* Added/removed tables and structurally unparsed tables (unsupported format,
  cap, header change, inconsistent row width) keep their previous behaviour and
  get ``matching.mode="not_applicable"`` / ``status="not_applicable"``.

Comparison rules (deliberately narrow and disclosed):

* ``.csv``, ``.tsv``, ``.tab``, ``.xlsx``/``.xlsm`` and ``.dta`` are parsed.
  CSV uses ``","``; TSV/TAB use tab; UTF-8 (with optional BOM) and
  UTF-16-with-BOM are accepted.  Excel workbooks use the first worksheet;
  Stata files use the header's variable names and observations.  Other
  result-table formats (Parquet, SAS, SPSS, R data, ...) are recorded with
  null counts and a note.
* The first non-blank row is the header; completely blank lines are skipped
  and counted in the note.  Position is never used as record identity:
  informational position warnings use index order only and are never counted
  as numeric change.
* With identical headers and consistent row widths, reliably aligned rows are
  compared cell-by-cell as raw strings.  ``changed_rows`` counts rows in which
  any cell differs; ``changed_rows_ratio`` is ``changed_rows / rows_before``
  (null when there were no before rows or no reliable count exists).
* A changed header (same columns in a different order counts as changed) or
  inconsistent row widths are structural: counts are reported, but
  ``changed_rows``, ``fields`` and row additions/removals stay null/empty and
  the note explains why.  Row matching is not attempted.
* Added/removed tables are not compared with anything: ``rows_added`` or
  ``rows_removed`` carries the row count on the side that exists, ``fields``
  describes that side, and nothing is claimed about numeric change.  Their
  ``matching`` object is ``not_applicable``.
* ``fields`` has one entry per column position.  ``mean_*`` and ``median_*``
  describe all parseable finite numeric cells of that column on the respective
  side (non-numeric cells such as labels or "NA" are skipped for these
  statistics).  ``values_increased`` / ``values_decreased`` count paired cells
  from reliably aligned rows (matched keys, or the same content multiset) where
  both old and new values parse as finite numbers and the new value is
  larger/smaller.  ``min_delta`` / ``max_delta`` are the extremes of those
  paired numeric deltas that are nonzero (null when no numeric value changed).
  ``direction`` is derived only from those paired numeric deltas:
  ``increased`` (only increases), ``decreased`` (only
  decreases), ``mixed`` (both) or ``unchanged`` (no numeric change).  A
  text-only cell change therefore has ``changed: true``,
  ``numeric_changed: false`` and ``direction: "unchanged"``.
* Duplicate column names are matched positionally and noted.
* Blobs larger than :data:`MAX_TABLE_BLOB_BYTES`, tables with more than
  :data:`MAX_TABLE_ROWS` rows or :data:`MAX_TABLE_COLUMNS` columns, and any
  table beyond the first :data:`MAX_TABLES_PER_ROUND` changed result tables of
  a round are not parsed; the note and top-level ``limitations`` say so.

Non-Git fallback
~~~~~~~~~~~~~~~~

When a round has no usable Git commit (git is unavailable, the project is not
a work tree, the round came from a declared/round-path/dated-workdir/mtime
timeline, or a commit cannot be resolved), the round is reported from a
**current-file inventory only**.  ``files`` stays empty, ``tables`` stays
empty, ``code`` has ``changed_files: 0`` and null line counts, and
``inventory`` lists the round's source files with SHA-256, category and table
row/column counts.  No historical diff is fabricated.  Repetition signals are
not computed for inventory-only rounds, and ``summary.inventory_only_round_ids``
names them.

Repetition candidates
~~~~~~~~~~~~~~~~~~~~~

Each Git round gets ``repetition.candidate`` and zero or more mechanical
``signals`` from this closed vocabulary:

``no_file_change``
    No visible file changed (for example a commit that only touched hidden or
    sensitive paths that were filtered out).
``docs_metadata_only``
    At least one visible change, and every visible touched path is Markdown /
    reStructuredText / plain-text documentation or a README / LICENSE / CITATION
    / CHANGELOG-style metadata file.
``no_research_artifacts``
    At least one visible change, and no visible touched path is a research
    record, result table, figure, or raw-data file (code/config/tooling-only
    rounds fall here).
``exact_duplicate_content``
    A file added, modified, or renamed with changed content has the same
    SHA-256 as content recorded for a visible changed file in an earlier round
    (a pure rename is not counted).
``repeated_changed_file_set``
    The set of visible touched paths is identical to the touched set of an
    earlier round.

These are candidates, not verdicts: ``note`` always carries the caveat, and
the module never emits labels such as stagnation, stuttering, progress or
spin.  Absence of a signal is not evidence of progress either.

Summary
~~~~~~~

``summary`` contains exactly:

``round_count``
    Number of rounds.
``file_change_counts``
    ``{added, modified, removed, renamed, total}`` summed over Git rounds.
``rounds_with_research_changes``
    Ids of Git rounds that changed a research record, figure or raw-data file.
``rounds_with_code_changes``
    Ids of Git rounds that changed a code or config file.
``rounds_with_table_changes``
    Ids of Git rounds that changed a result-table file.
``rounds_with_numeric_changes``
    Ids of Git rounds with at least one reliably aligned numeric table-field
    change.
``rounds_with_row_order_changes``
    Ids of Git rounds where at least one table reports ``order_changed: true``
    (key-based or content-multiset reorder).
``rounds_with_unmatched_tables``
    Ids of Git rounds containing at least one table with ``status="unmatched"``
    (no reliable key and an unequal multiset, or an invalid declared key).
``numeric_change_totals``
    ``{tables, rows, fields}``: tables with at least one ``numeric_changed``
    field; rows in which at least one numeric value changed after reliable
    alignment; fields with ``numeric_changed: true``.  Unmatched and
    not-applicable tables contribute nothing.
``table_change_totals``
    ``{changed_rows, rows_added, rows_removed}`` summed over reported tables
    (null values contribute 0).
``row_matching_totals``
    ``{declared_key, inferred_key, content_multiset, unmatched,
    not_applicable}``: number of reported table entries by ``matching.mode``.
    Invalid declared keys count under ``declared_key`` (their status is
    ``unmatched``); no-key unequal multisets count under ``unmatched``.
``repetition_candidate_ids``
    Ids of rounds where ``repetition.candidate`` is true.
``exact_duplicate_count``
    Total number of file entries across rounds' ``exact_duplicate_files``.
``exact_duplicate_round_ids``
    Ids of rounds with at least one exact duplicate file.
``inventory_only_round_ids``
    Ids of rounds reported from a current-file inventory (no Git diff).
``limitations``
    The same list as the top-level ``limitations``.

Files are never written, no snapshot is copied, and no project file is
touched.  Git is invoked read-only (``rev-parse``, ``show -s``, ``diff-tree``,
``ls-tree``, ``cat-file``) with ``GIT_OPTIONAL_LOCKS=0``.

Public API
----------

``OBSERVATION_VERSION``, ``ObservationError``, ``build_observations(project_root,
inference, *, title=None, generated_at=None, table_keys=None)`` and the
convenience ``observe_project(project_root, *, table_keys=None,
**inference_options)``.  ``table_keys`` accepts raw ``--table-key`` specs (see
:mod:`roundweft.table_diff`).  The table comparison API itself lives in
:mod:`roundweft.table_diff`.
"""

from __future__ import annotations

from .boundaries import is_redirect, unsafe_member

import csv
import hashlib
import os
import re
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from . import table_diff as _table_diff
from .material import ALL_CATEGORIES, classify_material
from .safety import matches_default_sensitive
from .table_formats import BINARY_TABLE_FORMATS, parse_binary_table

__all__ = [
    "OBSERVATION_VERSION",
    "MAX_TABLE_BLOB_BYTES",
    "MAX_TABLE_ROWS",
    "MAX_TABLE_COLUMNS",
    "MAX_TABLES_PER_ROUND",
    "MAX_INVENTORY_FILES",
    "MAX_HASH_BYTES",
    "ObservationError",
    "build_observations",
    "observe_project",
]

OBSERVATION_VERSION = "0.2"
KIND = "mechanical_observation"

SEMANTIC_LAYER_NOTE = (
    "Basic mode: mechanical observation only. File changes, counts and numeric "
    "table summaries are computed from Git history and table files. No semantic "
    "labels (for example claim, effect, progress, stagnation or significance) "
    "are inferred, no claims are evaluated, and no model or network calls are made."
)

#: Tables whose blob exceeds this many bytes are recorded but not parsed.
#: The values mirror :mod:`roundweft.table_diff`; observations keeps its own
#: module attributes so existing cap tests can monkeypatch them.
MAX_TABLE_BLOB_BYTES = _table_diff.MAX_TABLE_BLOB_BYTES
#: Tables with more data rows than this are recorded but not parsed.
MAX_TABLE_ROWS = _table_diff.MAX_TABLE_ROWS
#: Tables with more columns than this are recorded but not parsed.
MAX_TABLE_COLUMNS = _table_diff.MAX_TABLE_COLUMNS
#: Changed result tables compared per round (sorted by path); the rest are noted.
MAX_TABLES_PER_ROUND = 50
#: Inventory entries per round (sorted by path); the rest are counted and noted.
MAX_INVENTORY_FILES = 1_000
#: Files larger than this are not hashed (SHA-256) for inventory/duplicates.
MAX_HASH_BYTES = 32 * 1024 * 1024
#: Total blob bytes that may be fetched in one batch when hashing a round.
_MAX_PREFETCH_BYTES = 64 * 1024 * 1024

# Material categories (see roundweft.material.classify_material).
#: Research record / figure / raw data changes ("research changes" in summary).
_RESEARCH_CHANGE_CATEGORIES = frozenset({"research_record", "figure", "raw"})
#: Code and config changes.
_CODE_CHANGE_CATEGORIES = frozenset({"code", "config"})
#: Result-table changes.
_TABLE_CHANGE_CATEGORIES = frozenset({"result_table"})
#: Files that count as carrying research artifacts for the "no research
#: artifacts" repetition signal.  Code/config/tooling-only rounds are flagged.
_RESEARCH_ARTIFACT_CATEGORIES = frozenset(
    {"research_record", "result_table", "figure", "raw"}
)

# Paths that discovery treats as hidden machinery (kept in sync deliberately;
# discovery's helpers are private and this module must not depend on them).
_MACHINERY_NAMES = frozenset({"__pycache__", "node_modules", "venv"})

# Documentation / metadata paths for the docs-metadata-only signal.
_DOC_TEXT_EXTENSIONS = frozenset({"md", "markdown", "mdx", "rst", "txt"})
_METADATA_BASENAMES = frozenset(
    {
        "readme",
        "readme.txt",
        "license",
        "license.txt",
        "licence",
        "licence.txt",
        "copying",
        "copying.txt",
        "notice",
        "notice.txt",
        "changelog",
        "changes",
        "authors",
        "contributors",
        "contributing",
        "code_of_conduct",
        "citation",
        "citation.cff",
        "citation.bib",
        "codemeta.json",
        ".gitignore",
        ".gitattributes",
        ".editorconfig",
    }
)
_METADATA_PREFIXES = (
    "readme",
    "license",
    "licence",
    "changelog",
    "citation",
    "copying",
    "notice",
    "contributing",
    "code_of_conduct",
)

# Formats that can be parsed into header + rows.
_TABLE_FORMATS = frozenset(_table_diff.TABLE_FORMATS)
_HEX_REF = re.compile(r"^[0-9a-fA-F]{4,64}$")

_SIGNAL_ORDER = (
    "no_file_change",
    "docs_metadata_only",
    "no_research_artifacts",
    "exact_duplicate_content",
    "repeated_changed_file_set",
)

_REPETITION_CAVEAT = (
    "Mechanical repetition candidate only; this is not a verdict of stagnation, "
    "stuttering, low value, or wasted effort. Legitimate explanations include "
    "replication, robustness checks, negative or non-significant results, "
    "documentation or code cleanup, a changed evidence threshold, or exploring "
    "a new branch."
)
_NO_SIGNAL_NOTE = (
    "No mechanical repetition signal detected; absence of a signal is not "
    "evidence of progress or novelty."
)
_INVENTORY_REPETITION_NOTE = (
    "Non-Git fallback: repetition signals are not computed because no historical "
    "change set is available."
)
_GIT_ROUND_CAVEAT = (
    "Round boundaries come from roundweft.discovery.infer_rounds; one commit is "
    "treated as one round. Commit boundaries are activity evidence, not verified "
    "research boundaries."
)


class ObservationError(ValueError):
    """Raised when observation input (root, inference, title, clock) is invalid."""


# ---------------------------------------------------------------------------
# Small helpers


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _coerce_generated_at(value: Any) -> str:
    """Return an ISO-8601 UTC timestamp; ``None`` means the current time."""
    if value is None:
        return _iso(datetime.now(timezone.utc))
    try:
        if isinstance(value, datetime):
            moment = value
        elif isinstance(value, date):
            moment = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            moment = datetime.fromtimestamp(float(value), tz=timezone.utc)
        elif isinstance(value, str):
            text = value.strip()
            if not text:
                raise ValueError("empty timestamp")
            if text.endswith(("Z", "z")):
                text = text[:-1] + "+00:00"
            moment = datetime.fromisoformat(text)
        else:
            raise TypeError("unsupported type")
    except (TypeError, ValueError, OverflowError, OSError) as error:
        raise ObservationError(
            "generated_at must be an ISO-8601 timestamp, a datetime, a date, "
            "or an epoch number"
        ) from error
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return _iso(moment)


def _validate_root(project_root: Any) -> Path:
    try:
        root = Path(project_root).resolve()
    except (TypeError, OSError, ValueError) as error:
        raise ObservationError(f"project root is not a usable path: {project_root!r}") from error
    if not root.is_dir():
        raise ObservationError(f"project root is not a directory: {project_root!r}")
    return root


def _derive_project_id(title: str, root: Path) -> str:
    payload = f"{title}\0{root.as_posix()}"
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return "proj-" + digest[:12]


def _normalize_title(title: Any, root: Path) -> str:
    if title is None:
        return root.name or "project"
    if not isinstance(title, str):
        raise ObservationError("title must be a string or None")
    stripped = title.strip()
    return stripped or root.name or "project"


def _normalize_rel(value: str) -> str:
    text = str(value).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def _validate_relative(value: Any) -> str | None:
    """Normalise a round-source path; return None when it escapes the project."""
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        return None
    text = value.strip().replace("\\", "/")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":") or not text:
        return None
    path = PurePosixPath(text)
    if ".." in path.parts:
        return None
    normalized = path.as_posix()
    if normalized in ("", "."):
        return "."
    return normalized


def _is_hidden_or_machinery(relative: str) -> bool:
    """Hidden/dot paths and build/test machinery (mirrors discovery's defaults)."""
    path = PurePosixPath(_normalize_rel(relative))
    for part in path.parts:
        if part in ("", "."):
            continue
        if part.startswith("."):
            return True
        if part in _MACHINERY_NAMES:
            return True
    name = path.name
    return name.endswith(".pyc")


def _is_visible(relative: str) -> bool:
    """Whether a project-relative path may appear in an observation."""
    return not _is_hidden_or_machinery(relative) and not matches_default_sensitive(relative)


def _extension(relative: str) -> str:
    suffix = PurePosixPath(relative).suffix.lower()
    if suffix.startswith("."):
        suffix = suffix[1:]
    return suffix or "unknown"


def _is_docs_or_metadata(relative: str) -> bool:
    name = PurePosixPath(_normalize_rel(relative)).name.lower()
    if not name:
        return False
    stem = PurePosixPath(name).stem
    if name in _METADATA_BASENAMES:
        return True
    for prefix in _METADATA_PREFIXES:
        if name.startswith(prefix) or stem.startswith(prefix):
            return True
    suffix = PurePosixPath(name).suffix.lower()
    return suffix.startswith(".") and suffix[1:] in _DOC_TEXT_EXTENSIONS


def _short_list(items: Sequence[str], limit: int = 6) -> str:
    shown = ", ".join(str(item) for item in items[:limit])
    if len(items) > limit:
        shown += f", ... (+{len(items) - limit} more)"
    return shown


def _limitation(limitations: list[str], text: str) -> None:
    if text not in limitations:
        limitations.append(text)


def _category_map(paths: Sequence[str]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[str]] = {}
    for relative in paths:
        grouped.setdefault(classify_material(relative), []).append(relative)
    result: dict[str, dict[str, Any]] = {}
    for category in ALL_CATEGORIES:
        entries = grouped.get(category)
        if entries:
            result[category] = {"count": len(entries), "paths": sorted(entries)}
    return result


# ---------------------------------------------------------------------------
# Git helpers (read-only)


def _git(
    args: Sequence[str],
    cwd: Path,
    timeout: int = 120,
    *,
    stdin: bytes | None = None,
) -> subprocess.CompletedProcess[bytes] | None:
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        # Do not refresh the index or take optional locks while observing.
        "GIT_OPTIONAL_LOCKS": "0",
    }
    try:
        return subprocess.run(
            [
                "git",
                "--no-pager",
                "-c",
                "core.quotepath=false",
                "-c",
                "diff.renames=true",
                "-c",
                "core.fsmonitor=false",
                *args,
            ],
            cwd=str(cwd),
            input=stdin,
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _git_bytes(args: Sequence[str], cwd: Path, *, stdin: bytes | None = None) -> bytes | None:
    result = _git(args, cwd, stdin=stdin)
    if result is None or result.returncode != 0:
        return None
    return result.stdout


def _git_text(args: Sequence[str], cwd: Path) -> str | None:
    data = _git_bytes(args, cwd)
    if data is None:
        return None
    return data.decode("utf-8", "replace")


def _inspect_repo(root: Path) -> dict[str, Any] | None:
    """Return ``{"top": Path, "prefix": str}`` when root is in a Git work tree."""
    if shutil.which("git") is None:
        return None
    inside = _git_text(["rev-parse", "--is-inside-work-tree"], root)
    if inside is None or inside.strip() != "true":
        return None
    top_text = _git_text(["rev-parse", "--show-toplevel"], root)
    prefix_text = _git_text(["rev-parse", "--show-prefix"], root)
    if not top_text or prefix_text is None:
        return None
    try:
        top = Path(top_text.strip()).resolve()
    except (OSError, ValueError):
        return None
    prefix = prefix_text.strip().replace("\\", "/")
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    return {"top": top, "prefix": prefix}


def _strip_prefix(path: str | None, prefix: str) -> str | None:
    if path is None:
        return None
    if not prefix:
        return path
    if path.startswith(prefix) and len(path) > len(prefix):
        return path[len(prefix) :]
    return None


def _resolve_commit(repo: Mapping[str, Any], ref: Any) -> str | None:
    if not isinstance(ref, str) or not _HEX_REF.match(ref):
        return None
    output = _git_text(
        ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], repo["top"]
    )
    if output is None:
        return None
    resolved = output.strip()
    if not re.fullmatch(r"[0-9a-fA-F]{7,64}", resolved):
        return None
    return resolved


def _commit_parents(repo: Mapping[str, Any], commit: str) -> list[str] | None:
    output = _git_text(["show", "-s", "--format=%P", commit], repo["top"])
    if output is None:
        return None
    return output.strip().split()


def _commit_info(repo: Mapping[str, Any], commit: str) -> dict[str, str] | None:
    output = _git_text(["show", "-s", "--format=%cI%x1f%s", commit], repo["top"])
    if output is None:
        return None
    text = output.rstrip("\r\n")
    parts = text.split("\x1f", 1)
    subject = parts[1].strip() if len(parts) > 1 else ""
    return {"ref": commit, "date": parts[0].strip(), "subject": subject}


def _ls_tree(repo: Mapping[str, Any], commit: str) -> dict[str, dict[str, Any]] | None:
    """Map repository-relative path -> {mode, type, oid, size} for a commit tree."""
    output = _git_bytes(["ls-tree", "-r", "-l", "-z", commit], repo["top"])
    if output is None:
        return None
    tree: dict[str, dict[str, Any]] = {}
    for record in output.split(b"\0"):
        if not record:
            continue
        try:
            meta, path_bytes = record.split(b"\t", 1)
        except ValueError:
            continue
        parts = meta.split()
        if len(parts) < 4:
            continue
        mode = parts[0].decode("ascii", "replace")
        obj_type = parts[1].decode("ascii", "replace")
        oid = parts[2].decode("ascii", "replace")
        size_text = parts[3].decode("ascii", "replace")
        try:
            size: int | None = int(size_text)
        except ValueError:
            size = None
        path = path_bytes.decode("utf-8", "replace")
        tree[path] = {"mode": mode, "type": obj_type, "oid": oid, "size": size}
    return tree


def _diff_tree_raw(repo: Mapping[str, Any], parent: str | None, commit: str, flag: str) -> bytes | None:
    args = [
        "diff-tree",
        "--no-commit-id",
        "-r",
        "-M",
        "--no-ext-diff",
        "--no-textconv",
        "-z",
        flag,
    ]
    if parent is None:
        args.extend(["--root", commit])
    else:
        args.extend([parent, commit])
    return _git_bytes(args, repo["top"])


def _parse_name_status(data: bytes) -> list[dict[str, Any]]:
    tokens = data.split(b"\0")
    entries: list[dict[str, Any]] = []
    index = 0
    while index < len(tokens):
        status_raw = tokens[index]
        index += 1
        if not status_raw:
            continue
        status = status_raw.decode("ascii", "replace")
        code = status[:1]
        if code in ("R", "C"):
            if index + 1 >= len(tokens):
                break
            old = tokens[index].decode("utf-8", "replace")
            new = tokens[index + 1].decode("utf-8", "replace")
            index += 2
            entries.append({"status": code, "old": old, "new": new})
        else:
            if index >= len(tokens):
                break
            path = tokens[index].decode("utf-8", "replace")
            index += 1
            entries.append(
                {
                    "status": code,
                    "old": path if code != "A" else None,
                    "new": path if code != "D" else None,
                }
            )
    return entries


def _numstat_count(raw: bytes) -> int | None:
    text = raw.decode("ascii", "replace").strip()
    if text == "-" or not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _parse_numstat(data: bytes) -> dict[str, dict[str, tuple[int | None, int | None]]]:
    """Return numstat lookups by destination path and by source path."""
    by_new: dict[str, tuple[int | None, int | None]] = {}
    by_old: dict[str, tuple[int | None, int | None]] = {}
    tokens = data.split(b"\0")
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if not token:
            continue
        parts = token.split(b"\t", 2)
        if len(parts) != 3:
            continue
        added = _numstat_count(parts[0])
        removed = _numstat_count(parts[1])
        path_bytes = parts[2]
        if path_bytes == b"":
            if index + 1 >= len(tokens):
                break
            old = tokens[index].decode("utf-8", "replace")
            new = tokens[index + 1].decode("utf-8", "replace")
            index += 2
            by_new[new] = (added, removed)
            by_old[old] = (added, removed)
        else:
            path = path_bytes.decode("utf-8", "replace")
            by_new[path] = (added, removed)
            by_old[path] = (added, removed)
    return {"new": by_new, "old": by_old}


def _map_changed_entries(
    raw_entries: Sequence[Mapping[str, Any]], prefix: str
) -> tuple[list[dict[str, Any]], int, int]:
    """Map repository paths to project-relative changed entries.

    Returns ``(entries, omitted, crossed)`` where ``entries`` are visible
    changes, ``omitted`` counts project-internal changes removed by the
    hidden/machinery/sensitive filters (names are never returned), and
    ``crossed`` counts renames whose other side was filtered out (reported as
    added or removed).
    """
    mapped: list[dict[str, Any]] = []
    for raw in raw_entries:
        code = str(raw.get("status", ""))[:1]
        old_raw = raw.get("old")
        new_raw = raw.get("new")
        if code == "R":
            old_rel = _strip_prefix(old_raw, prefix)
            new_rel = _strip_prefix(new_raw, prefix)
            if old_rel is not None and new_rel is not None:
                mapped.append(
                    {
                        "change": "renamed",
                        "path": new_rel,
                        "old": old_rel,
                        "new": new_rel,
                        "old_raw": old_raw,
                        "new_raw": new_raw,
                    }
                )
            elif new_rel is not None:
                mapped.append(
                    {
                        "change": "added",
                        "path": new_rel,
                        "old": None,
                        "new": new_rel,
                        "old_raw": None,
                        "new_raw": new_raw,
                    }
                )
            elif old_rel is not None:
                mapped.append(
                    {
                        "change": "removed",
                        "path": old_rel,
                        "old": old_rel,
                        "new": None,
                        "old_raw": old_raw,
                        "new_raw": None,
                    }
                )
        elif code == "C":
            new_rel = _strip_prefix(new_raw, prefix)
            if new_rel is not None:
                mapped.append(
                    {
                        "change": "added",
                        "path": new_rel,
                        "old": None,
                        "new": new_rel,
                        "old_raw": None,
                        "new_raw": new_raw,
                    }
                )
        elif code == "A":
            rel = _strip_prefix(new_raw, prefix)
            if rel is not None:
                mapped.append(
                    {
                        "change": "added",
                        "path": rel,
                        "old": None,
                        "new": rel,
                        "old_raw": None,
                        "new_raw": new_raw,
                    }
                )
        elif code == "D":
            rel = _strip_prefix(old_raw, prefix)
            if rel is not None:
                mapped.append(
                    {
                        "change": "removed",
                        "path": rel,
                        "old": rel,
                        "new": None,
                        "old_raw": old_raw,
                        "new_raw": None,
                    }
                )
        else:
            raw_path = new_raw or old_raw
            rel = _strip_prefix(raw_path, prefix)
            if rel is not None:
                mapped.append(
                    {
                        "change": "modified",
                        "path": rel,
                        "old": rel,
                        "new": rel,
                        "old_raw": old_raw or raw_path,
                        "new_raw": new_raw or raw_path,
                    }
                )

    visible: list[dict[str, Any]] = []
    omitted = 0
    crossed = 0
    for entry in mapped:
        if entry["change"] == "renamed":
            old_visible = _is_visible(entry["old"])
            new_visible = _is_visible(entry["new"])
            if old_visible and new_visible:
                visible.append(entry)
            elif new_visible:
                visible.append(
                    {
                        **entry,
                        "change": "added",
                        "old": None,
                        "old_raw": None,
                    }
                )
                crossed += 1
            elif old_visible:
                visible.append(
                    {
                        **entry,
                        "change": "removed",
                        "path": entry["old"],
                        "new": None,
                        "new_raw": None,
                    }
                )
                crossed += 1
            else:
                omitted += 1
        elif _is_visible(entry["path"]):
            visible.append(entry)
        else:
            omitted += 1
    visible.sort(key=lambda item: (item["path"], item["change"], item["old"] or ""))
    return visible, omitted, crossed


class _GitReader:
    """Read-only blob access with per-build SHA-256 memoisation."""

    def __init__(self, repo: Mapping[str, Any]) -> None:
        self.repo = repo
        self._sha_by_oid: dict[str, str | None] = {}

    def blob(self, oid: str) -> bytes | None:
        return _git_bytes(["cat-file", "blob", oid], self.repo["top"])

    def remember_sha(self, oid: str, data: bytes | None) -> str | None:
        digest = hashlib.sha256(data).hexdigest() if data is not None else None
        self._sha_by_oid[oid] = digest
        return digest

    def sha256(self, oid: str | None, size: int | None) -> str | None:
        if not oid:
            return None
        if oid in self._sha_by_oid:
            return self._sha_by_oid[oid]
        if size is not None and size > MAX_HASH_BYTES:
            self._sha_by_oid[oid] = None
            return None
        data = self.blob(oid)
        if data is None:
            self._sha_by_oid[oid] = None
            return None
        return self.remember_sha(oid, data)

    def prefetch(self, targets: Sequence[tuple[str | None, int | None]]) -> None:
        """Hash several blobs in one ``git cat-file --batch`` call when cheap.

        This is a speed optimisation only: every value it fills is identical
        to what :meth:`sha256` would compute one blob at a time.  Very large
        sets fall back to per-blob reads.
        """
        pending: dict[str, int | None] = {}
        total = 0
        for oid, size in targets:
            if not isinstance(oid, str) or oid in self._sha_by_oid or oid in pending:
                continue
            if size is not None and size > MAX_HASH_BYTES:
                continue
            pending[oid] = size
            total += size or 0
        if len(pending) < 2 or total > _MAX_PREFETCH_BYTES:
            return
        output = _git_bytes(
            ["cat-file", "--batch"],
            self.repo["top"],
            stdin=("\n".join(pending) + "\n").encode("ascii"),
        )
        if output is None:
            return
        offset = 0
        for oid in pending:
            end = output.find(b"\n", offset)
            if end < 0:
                return
            header = output[offset:end]
            offset = end + 1
            parts = header.split()
            if len(parts) < 3 or parts[1] != b"blob":
                self._sha_by_oid[oid] = None
                continue
            try:
                size = int(parts[2])
            except ValueError:
                self._sha_by_oid[oid] = None
                continue
            content = output[offset : offset + size]
            offset += size
            if output[offset : offset + 1] == b"\n":
                offset += 1
            self.remember_sha(oid, content)


# ---------------------------------------------------------------------------
# Table comparison


def _decode_table_text(data: bytes) -> str:
    """Decode delimited table bytes (thin compatibility wrapper)."""
    return _table_diff._decode_table_text(data)


def _parse_delimited(data: bytes, extension: str) -> dict[str, Any]:
    """Parse delimited bytes using the observation module's current caps.

    Inventory parsing uses this wrapper so ``MAX_TABLE_ROWS`` and
    ``MAX_TABLE_COLUMNS`` remain monkeypatchable on this module.  Table
    comparison delegates to :mod:`roundweft.table_diff` with the same caps.
    """
    return _table_diff.parse_delimited(
        data,
        extension,
        max_rows=MAX_TABLE_ROWS,
        max_columns=MAX_TABLE_COLUMNS,
    )


def _parse_table(data: bytes, extension: str) -> dict[str, Any]:
    """Parse delimited or binary table bytes with this module's current caps."""

    if extension in BINARY_TABLE_FORMATS:
        return parse_binary_table(
            data,
            extension,
            max_rows=MAX_TABLE_ROWS,
            max_columns=MAX_TABLE_COLUMNS,
        )
    return _parse_delimited(data, extension)


def _load_table_side(
    reader: _GitReader,
    relative: str,
    tree_entry: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Load and parse one side of a table from a Git tree entry.

    Returns None when the side does not exist; otherwise a table_diff side
    dictionary: either parsed ``header``/``rows``/``blank``/``size`` or an
    ``error`` explanation.  Unsupported formats, non-blob entries, oversized
    blobs and unparseable content are all recorded as error sides rather than
    raised.
    """
    extension = _extension(relative)
    if extension not in _TABLE_FORMATS:
        # Format is checked before the tree entry, as in v0.0.11.
        return _table_diff.table_side_from_bytes(None, relative)
    if tree_entry is None:
        return {"format": extension, "error": "file does not exist in the Git tree"}
    if tree_entry.get("type") != "blob":
        return {
            "format": extension,
            "error": (
                f"Git entry is of type '{tree_entry.get('type')}' (for example a "
                "submodule) and has no readable file content"
            ),
        }
    size = tree_entry.get("size")
    if size is None or (isinstance(size, int) and size > MAX_TABLE_BLOB_BYTES):
        shown = "unknown" if size is None else f"{size} bytes"
        return {
            "format": extension,
            "error": (
                f"blob size is {shown}, above the {MAX_TABLE_BLOB_BYTES}-byte "
                "table cap; content was not parsed"
            ),
        }
    oid = tree_entry.get("oid")
    data = reader.blob(oid) if isinstance(oid, str) else None
    if data is None:
        return {"format": extension, "error": "blob could not be read from Git"}
    reader.remember_sha(oid, data)
    return _table_diff._table_side_from_bytes(
        data,
        relative,
        size=size if isinstance(size, int) else None,
        max_blob_bytes=MAX_TABLE_BLOB_BYTES,
        max_rows=MAX_TABLE_ROWS,
        max_columns=MAX_TABLE_COLUMNS,
    )


def _build_table_entry(
    *,
    change: str,
    path: str,
    rename_from: str | None,
    old_rel: str | None,
    new_rel: str | None,
    old_tree_entry: Mapping[str, Any] | None,
    new_tree_entry: Mapping[str, Any] | None,
    reader: _GitReader,
    round_id: str,
    limitations: list[str],
    table_keys: Any = None,
) -> tuple[dict[str, Any], int]:
    """Load a changed table's sides and delegate to table_diff.

    Returns ``(entry, numeric_changed_rows)`` where ``numeric_changed_rows``
    counts reliably aligned rows with at least one nonzero numeric delta.
    """
    old_side = (
        _load_table_side(reader, old_rel, old_tree_entry) if old_rel is not None else None
    )
    new_side = (
        _load_table_side(reader, new_rel, new_tree_entry) if new_rel is not None else None
    )
    old_oid = old_tree_entry.get("oid") if old_tree_entry else None
    new_oid = new_tree_entry.get("oid") if new_tree_entry else None
    return _table_diff.compare_table_sides(
        old_side,
        new_side,
        path=path,
        change=change,
        rename_from=rename_from,
        old_oid=old_oid if isinstance(old_oid, str) else None,
        new_oid=new_oid if isinstance(new_oid, str) else None,
        round_id=round_id,
        table_keys=table_keys,
        limitations=limitations,
    )


# ---------------------------------------------------------------------------
# Round observation: Git history


def _category_paths_for_entries(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    return [str(entry["path"]) for entry in entries]


def _observe_git_round(
    *,
    repo: Mapping[str, Any],
    reader: _GitReader,
    round_item: Mapping[str, Any],
    round_id: str,
    source: Mapping[str, Any],
    limitations: list[str],
    table_keys: Any = None,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Observe one Git-history round.

    Returns ``(round_dict, meta)`` or ``None`` when the commit cannot be
    resolved/diffed (the caller then falls back to a current-file inventory).
    Repetition signals are filled in by :func:`build_observations` because they
    depend on earlier rounds.
    """
    commit = _resolve_commit(repo, source.get("ref"))
    if commit is None:
        return None
    parents = _commit_parents(repo, commit)
    if parents is None:
        return None
    parent = parents[0] if parents else None
    new_tree = _ls_tree(repo, commit)
    if new_tree is None:
        return None
    old_tree: dict[str, dict[str, Any]] = {}
    if parent is not None:
        parent_tree = _ls_tree(repo, parent)
        if parent_tree is None:
            return None
        old_tree = parent_tree
    raw_entries = _diff_tree_raw(repo, parent, commit, "--name-status")
    if raw_entries is None:
        return None
    raw_numstat = _diff_tree_raw(repo, parent, commit, "--numstat")
    numstat = _parse_numstat(raw_numstat) if raw_numstat is not None else None

    info = _commit_info(repo, commit) or {
        "ref": commit,
        "date": str(source.get("date") or ""),
        "subject": str(source.get("subject") or ""),
    }
    if parent is not None:
        parent_info = _commit_info(repo, parent)
        parent_ref: dict[str, Any] | None = {
            "ref": parent,
            "date": parent_info["date"] if parent_info else None,
            "subject": parent_info["subject"] if parent_info else None,
        }
    else:
        parent_ref = None

    entries, omitted, crossed = _map_changed_entries(
        _parse_name_status(raw_entries), repo["prefix"]
    )
    added = sorted(item["path"] for item in entries if item["change"] == "added")
    modified = sorted(item["path"] for item in entries if item["change"] == "modified")
    removed = sorted(item["path"] for item in entries if item["change"] == "removed")
    renamed = sorted(
        (
            {"from": item["old"], "to": item["new"]}
            for item in entries
            if item["change"] == "renamed"
        ),
        key=lambda item: (item["to"], item["from"]),
    )
    files = {
        "added": added,
        "modified": modified,
        "removed": removed,
        "renamed": renamed,
    }
    touched_paths = sorted(
        set(added)
        | set(modified)
        | set(removed)
        | {item["from"] for item in renamed}
        | {item["to"] for item in renamed}
    )
    category_source_paths = _category_paths_for_entries(entries)
    categories = _category_map(category_source_paths)

    notes: list[str] = []
    if parent is None:
        notes.append(
            "Root commit (no parent): every visible file in the commit is reported as added."
        )
    elif len(parents) > 1:
        notes.append(
            "Merge commit: changes are compared against the first parent only; other "
            "parents are ignored."
        )
        _limitation(
            limitations,
            f"Round {round_id} is a merge commit; changes were compared against its "
            "first parent only.",
        )
    if omitted:
        notes.append(
            f"{omitted} changed path(s) were omitted by the default hidden/machinery "
            "and sensitive-file filters (names are not shown)."
        )
    if crossed:
        notes.append(
            f"{crossed} renamed file(s) crossed the hidden/sensitive filter and were "
            "reported as added or removed."
        )

    # --- result tables -----------------------------------------------------
    table_entries = [
        item
        for item in entries
        if classify_material(item["path"]) in _TABLE_CHANGE_CATEGORIES
    ]
    table_entries.sort(key=lambda item: item["path"])
    table_limit_hit = 0
    if len(table_entries) > MAX_TABLES_PER_ROUND:
        table_limit_hit = len(table_entries) - MAX_TABLES_PER_ROUND
        table_entries = table_entries[:MAX_TABLES_PER_ROUND]
        notes.append(
            f"{table_limit_hit} changed result-table file(s) were not compared because "
            f"the per-round table cap is {MAX_TABLES_PER_ROUND} (sorted by path)."
        )
        _limitation(
            limitations,
            f"Round {round_id}: {table_limit_hit} changed result-table file(s) beyond "
            f"the first {MAX_TABLES_PER_ROUND} (sorted by path) were not compared.",
        )

    hash_targets: list[tuple[str | None, int | None]] = []
    for item in entries[:MAX_INVENTORY_FILES]:
        if item["change"] == "removed":
            target = old_tree.get(item["old_raw"])
        else:
            target = new_tree.get(item["new_raw"])
        if target is not None and target.get("type") == "blob":
            hash_targets.append((target.get("oid"), target.get("size")))
    reader.prefetch(hash_targets)

    tables: list[dict[str, Any]] = []
    numeric_rows_total = 0
    numeric_tables = 0
    numeric_fields_total = 0
    for item in table_entries:
        old_full = item["old_raw"] if item["change"] in ("modified", "renamed", "removed") else None
        new_full = item["new_raw"] if item["change"] in ("modified", "renamed", "added") else None
        old_tree_entry = old_tree.get(old_full) if old_full is not None else None
        new_tree_entry = new_tree.get(new_full) if new_full is not None else None
        entry, numeric_rows = _build_table_entry(
            change=item["change"],
            path=item["path"],
            rename_from=item["old"] if item["change"] == "renamed" else None,
            old_rel=item["old"],
            new_rel=item["new"],
            old_tree_entry=old_tree_entry,
            new_tree_entry=new_tree_entry,
            reader=reader,
            round_id=round_id,
            limitations=limitations,
            table_keys=table_keys,
        )
        tables.append(entry)
        numeric_rows_total += numeric_rows
        numeric_fields = sum(1 for field in entry["fields"] if field["numeric_changed"])
        if numeric_fields:
            numeric_tables += 1
            numeric_fields_total += numeric_fields

    table_by_path = {entry["path"]: entry for entry in tables}

    # --- inventory + hashes ------------------------------------------------
    inventory: list[dict[str, Any]] = []
    new_hashes: list[tuple[str, str | None]] = []
    duplicate_candidates: list[tuple[str, str]] = []
    inventory_limited = max(0, len(entries) - MAX_INVENTORY_FILES)
    hash_skipped = 0
    contentless = 0
    for item in entries[:MAX_INVENTORY_FILES]:
        change = item["change"]
        old_full = item["old_raw"] if change in ("modified", "renamed", "removed") else None
        new_full = item["new_raw"] if change in ("modified", "renamed", "added") else None
        old_tree_entry = old_tree.get(old_full) if old_full is not None else None
        new_tree_entry = new_tree.get(new_full) if new_full is not None else None
        target_entry = old_tree_entry if change == "removed" else new_tree_entry
        size_bytes: int | None = None
        digest: str | None = None
        if target_entry is None or target_entry.get("type") != "blob":
            contentless += 1
        else:
            size_bytes = target_entry.get("size")
            digest = reader.sha256(target_entry.get("oid"), size_bytes)
            if digest is None:
                hash_skipped += 1
        if change == "added":
            old_oid = None
        elif change == "removed":
            old_oid = old_tree_entry.get("oid") if old_tree_entry else None
        else:
            old_oid = old_tree_entry.get("oid") if old_tree_entry else None
            new_oid = new_tree_entry.get("oid") if new_tree_entry else None
            if digest is not None and new_oid != old_oid:
                duplicate_candidates.append((item["path"], digest))
        if change in ("added", "modified", "renamed"):
            new_hashes.append((item["path"], digest))

        category = classify_material(item["path"])
        table_info: dict[str, Any] | None = None
        if category in _TABLE_CHANGE_CATEGORIES:
            table_entry = table_by_path.get(item["path"])
            fmt = _extension(item["path"])
            if table_entry is not None:
                rows = (
                    table_entry["rows_before"]
                    if change == "removed"
                    else table_entry["rows_after"]
                )
                columns = (
                    table_entry["columns_before"]
                    if change == "removed"
                    else table_entry["columns_after"]
                )
                table_info = {"format": fmt, "rows": rows, "columns": columns}
            else:
                table_info = {"format": fmt, "rows": None, "columns": None}
        inventory.append(
            {
                "path": item["path"],
                "change": change,
                "category": category,
                "sha256": digest,
                "size_bytes": size_bytes,
                "table": table_info,
            }
        )

    if inventory_limited:
        notes.append(
            f"Inventory lists the first {MAX_INVENTORY_FILES} of {len(entries)} visible "
            "changed files; content hashes and exact-duplicate checks cover only those."
        )
        _limitation(
            limitations,
            f"Round {round_id}: the inventory was limited to the first "
            f"{MAX_INVENTORY_FILES} of {len(entries)} visible changed files; hashes and "
            "exact-duplicate checks cover only the listed files.",
        )
    if hash_skipped:
        notes.append(
            f"{hash_skipped} changed file(s) exceed the {MAX_HASH_BYTES}-byte content-hash "
            "cap; their sha256 is null."
        )
        _limitation(
            limitations,
            f"Round {round_id}: {hash_skipped} changed file(s) exceed the "
            f"{MAX_HASH_BYTES}-byte content-hash cap and were not hashed.",
        )
    if contentless:
        notes.append(
            f"{contentless} changed path(s) had no readable file content (for example a "
            "submodule/gitlink); their sha256 and size are null."
        )

    # --- code/config line statistics --------------------------------------
    code_items = [
        item for item in entries if classify_material(item["path"]) in _CODE_CHANGE_CATEGORIES
    ]
    code_changed = len(code_items)
    code_added: int | None = 0
    code_removed: int | None = 0
    binary_code = 0
    missing_stats = 0
    if code_changed:
        if numstat is None:
            code_added = None
            code_removed = None
            notes.append(
                "git diff --numstat was not available; added/removed line counts for "
                "code/config files are null."
            )
        else:
            total_added = 0
            total_removed = 0
            for item in code_items:
                if item["change"] == "removed":
                    stats = numstat["old"].get(item["old_raw"])
                else:
                    stats = numstat["new"].get(item["new_raw"])
                    if stats is None:
                        stats = numstat["old"].get(item["old_raw"])
                if stats is None:
                    missing_stats += 1
                    continue
                file_added, file_removed = stats
                if file_added is None or file_removed is None:
                    binary_code += 1
                    continue
                total_added += file_added
                total_removed += file_removed
            if missing_stats:
                code_added = None
                code_removed = None
                notes.append(
                    f"numstat was unavailable for {missing_stats} of {code_changed} changed "
                    "code/config file(s); added/removed line totals are null."
                )
                _limitation(
                    limitations,
                    f"Round {round_id}: numstat was unavailable for {missing_stats} changed "
                    "code/config file(s); line totals are null.",
                )
            else:
                code_added = total_added
                code_removed = total_removed
            if binary_code:
                notes.append(
                    f"{binary_code} changed code/config file(s) are binary according to "
                    "git numstat; their added/removed line counts are unavailable and "
                    "contribute 0 to the totals."
                )

    round_dict: dict[str, Any] = {
        "id": round_id,
        "title": _round_title(round_item, info["subject"], commit),
        "source": {
            "kind": "git",
            "ref": commit,
            "date": info["date"],
            "subject": info["subject"],
        },
        "parent": parent_ref,
        "date": info["date"],
        "files": files,
        "categories": categories,
        "code": {
            "changed_files": code_changed,
            "added_lines": code_added,
            "removed_lines": code_removed,
        },
        "tables": tables,
        "repetition": {
            "candidate": False,
            "signals": [],
            "exact_duplicate_files": [],
            "note": "",
        },
        "notes": notes,
        "inventory": inventory,
    }
    meta = {
        "git": True,
        "numeric_rows": numeric_rows_total,
        "numeric_tables": numeric_tables,
        "numeric_fields": numeric_fields_total,
        "new_hashes": new_hashes,
        "duplicate_candidates": duplicate_candidates,
        "touched_paths": touched_paths,
    }
    return round_dict, meta


# ---------------------------------------------------------------------------
# Round observation: current-file inventory fallback


def _round_title(
    round_item: Mapping[str, Any], subject: str, commit: str, round_id: str = ""
) -> str:
    title = round_item.get("title")
    if isinstance(title, str) and title.strip():
        return title.strip()
    if subject.strip():
        return subject.strip()
    if commit:
        return f"Commit {commit[:8]}"
    return f"Round {round_id}" if round_id else "Round"


def _round_source_paths(round_item: Mapping[str, Any]) -> tuple[list[str], int]:
    raw = round_item.get("paths")
    if not isinstance(raw, (list, tuple)):
        return [], 0
    paths: list[str] = []
    invalid = 0
    seen: set[str] = set()
    for item in raw:
        normalized = _validate_relative(item)
        if normalized is None:
            invalid += 1
            continue
        if normalized not in seen:
            seen.add(normalized)
            paths.append(normalized)
    return paths, invalid


def _walk_visible_files(root: Path, relative: str = ".") -> tuple[list[str], int]:
    """Walk regular files under a project-relative directory, applying filters."""
    base = root if relative in ("", ".") else root / relative
    files: list[str] = []
    omitted = 0
    if unsafe_member(root, base):
        return [], 1
    if base.is_file():
        rel = base.relative_to(root).as_posix()
        return ([rel], 0) if _is_visible(rel) else ([], 1)
    if not base.is_dir():
        return [], 0
    for current, dirs, filenames in os.walk(base, followlinks=False):
        current_path = Path(current)
        kept: list[str] = []
        for name in sorted(dirs):
            directory = current_path / name
            rel_dir = directory.relative_to(root).as_posix()
            if rel_dir == ".roundweft" and not is_redirect(directory):
                continue  # Our own state is never a project input or a warning.
            if is_redirect(directory) or _is_hidden_or_machinery(rel_dir):
                omitted += 1
                continue
            kept.append(name)
        dirs[:] = kept
        for name in sorted(filenames):
            candidate = current_path / name
            rel = candidate.relative_to(root).as_posix()
            if is_redirect(candidate) or not candidate.is_file():
                omitted += 1
                continue
            if not _is_visible(rel):
                omitted += 1
                continue
            files.append(rel)
    return sorted(files), omitted


def _observe_inventory_round(
    *,
    root: Path,
    round_item: Mapping[str, Any],
    round_id: str,
    source: Mapping[str, Any],
    limitations: list[str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    paths, invalid_paths = _round_source_paths(round_item)
    notes: list[str] = [
        "Non-Git fallback: no historical diff was computed for this round. The "
        "inventory lists the round's current source files (SHA-256, category and "
        "table row/column counts) only."
    ]
    candidates: list[str] = []
    omitted = 0
    missing = 0
    expanded_dirs: list[str] = []
    if not paths or paths == ["."]:
        expanded, omitted = _walk_visible_files(root, ".")
        candidates.extend(expanded)
        notes.append(
            f"Round source is the whole project; inventory covers {len(expanded)} "
            "visible file(s)."
        )
    else:
        for relative in paths:
            target = root / relative
            if unsafe_member(root, target):
                omitted += 1
                continue
            if target.is_dir():
                expanded, dir_omitted = _walk_visible_files(root, relative)
                candidates.extend(expanded)
                omitted += dir_omitted
                expanded_dirs.append(relative)
            elif target.is_file():
                if _is_visible(relative):
                    candidates.append(relative)
                else:
                    omitted += 1
            else:
                missing += 1
    if expanded_dirs:
        notes.append(
            "Declared directory source(s) were expanded recursively for inventory: "
            + _short_list(expanded_dirs)
            + "."
        )
    if invalid_paths:
        notes.append(
            f"{invalid_paths} round source path(s) were invalid or escaped the project "
            "root and were skipped."
        )
    if missing:
        notes.append(
            f"{missing} round source path(s) were not found on disk; no inventory was "
            "recorded for them."
        )
    if omitted:
        notes.append(
            f"{omitted} path(s) under the round source were omitted by the default "
            "hidden/machinery and sensitive-file filters (names are not shown)."
        )

    unique = sorted(dict.fromkeys(candidates))
    if len(unique) > MAX_INVENTORY_FILES:
        notes.append(
            f"Inventory lists the first {MAX_INVENTORY_FILES} of {len(unique)} visible "
            "source files (sorted by path)."
        )
        _limitation(
            limitations,
            f"Round {round_id}: the inventory was limited to the first "
            f"{MAX_INVENTORY_FILES} of {len(unique)} source files.",
        )
        unique = unique[:MAX_INVENTORY_FILES]

    inventory: list[dict[str, Any]] = []
    unreadable = 0
    large_unhashed = 0
    for relative in unique:
        file_path = root / relative
        category = classify_material(relative)
        size_bytes: int | None = None
        digest: str | None = None
        try:
            size_bytes = file_path.stat().st_size
        except OSError:
            unreadable += 1
        if size_bytes is not None and size_bytes <= MAX_HASH_BYTES:
            try:
                data = file_path.read_bytes()
            except OSError:
                unreadable += 1
                data = None
            if data is not None:
                digest = hashlib.sha256(data).hexdigest()
        elif size_bytes is not None:
            large_unhashed += 1

        table_info: dict[str, Any] | None = None
        if category in _TABLE_CHANGE_CATEGORIES:
            fmt = _extension(relative)
            if fmt not in _TABLE_FORMATS:
                table_info = {"format": fmt, "rows": None, "columns": None}
                message = (
                    f"Round {round_id}: inventory table '{relative}' has format '{fmt}', "
                    "which is not parsed; only its path and category are recorded."
                )
                notes.append(message)
                _limitation(limitations, message)
            elif size_bytes is not None and size_bytes > MAX_TABLE_BLOB_BYTES:
                table_info = {"format": fmt, "rows": None, "columns": None}
                message = (
                    f"Round {round_id}: inventory table '{relative}' is {size_bytes} "
                    f"bytes, above the {MAX_TABLE_BLOB_BYTES}-byte table cap; only its "
                    "path and category are recorded."
                )
                notes.append(message)
                _limitation(limitations, message)
            else:
                try:
                    data = file_path.read_bytes()
                    parsed = _parse_table(data, fmt)
                    table_info = {
                        "format": fmt,
                        "rows": len(parsed["rows"]),
                        "columns": len(parsed["header"]),
                    }
                except (OSError, UnicodeError, ValueError, csv.Error) as error:
                    table_info = {"format": fmt, "rows": None, "columns": None}
                    message = (
                        f"Round {round_id}: inventory table '{relative}' could not be "
                        f"parsed ({error}); only its path and category are recorded."
                    )
                    notes.append(message)
                    _limitation(limitations, message)
        inventory.append(
            {
                "path": relative,
                "change": "present",
                "category": category,
                "sha256": digest,
                "size_bytes": size_bytes,
                "table": table_info,
            }
        )
    if unreadable:
        notes.append(
            f"{unreadable} source file(s) could not be read; their size or sha256 is null."
        )
    if large_unhashed:
        notes.append(
            f"{large_unhashed} source file(s) exceed the {MAX_HASH_BYTES}-byte content-hash "
            "cap; their sha256 is null."
        )
        _limitation(
            limitations,
            f"Round {round_id}: {large_unhashed} inventory file(s) exceed the "
            f"{MAX_HASH_BYTES}-byte content-hash cap and were not hashed.",
        )

    inventory_paths = [entry["path"] for entry in inventory]
    round_dict: dict[str, Any] = {
        "id": round_id,
        "title": _round_title(round_item, "", "", round_id),
        "source": dict(source),
        "parent": None,
        "date": source.get("date") or None,
        "files": {"added": [], "modified": [], "removed": [], "renamed": []},
        "categories": _category_map(inventory_paths),
        "code": {"changed_files": 0, "added_lines": None, "removed_lines": None},
        "tables": [],
        "repetition": {
            "candidate": False,
            "signals": [],
            "exact_duplicate_files": [],
            "note": _INVENTORY_REPETITION_NOTE,
        },
        "notes": notes,
        "inventory": inventory,
    }
    meta = {
        "git": False,
        "numeric_rows": 0,
        "numeric_tables": 0,
        "numeric_fields": 0,
        "new_hashes": [],
        "duplicate_candidates": [],
        "touched_paths": [],
    }
    return round_dict, meta


# ---------------------------------------------------------------------------
# Base limitations and repetition evaluation


def _base_limitations() -> list[str]:
    return [
        SEMANTIC_LAYER_NOTE,
        _GIT_ROUND_CAVEAT,
        "Git rounds compare each commit with its first parent; a root commit has no "
        "parent and everything visible in it is reported as added. Merge commits use "
        "the first parent only.",
        "Default hidden/machinery and sensitive-file rules are applied to changed "
        "paths; omitted paths are counted in round notes but are never named.",
        "CSV, TSV/TAB, XLSX/XLSM (first worksheet) and Stata DTA tables align unique columns by "
        "name when reordered, then use header equality and explicit row matching: a declared table key, an inferred "
        "unique identifier/composite key, or (without a reliable key) exact-row content "
        "multiset comparison. Pure reorders are order-only; unequal multisets without a "
        "reliable key are unmatched and positional differences are warning data only, "
        "never numeric change. Missing values are not imputed. Field means and medians "
        "use all parseable numeric cells in the column; direction derives only from "
        "paired numeric deltas on reliably aligned rows.",
        "XLSX/XLSM tables use the first worksheet only and formulas use cached values; "
        "other worksheets are not compared. Stata DTA value labels and formats are not "
        "applied. Parquet, SAS, SPSS, R data and other unparsed result-table formats are "
        "recorded but not parsed; unsupported or oversized tables are noted, not "
        "silently parsed.",
        f"Tables larger than {MAX_TABLE_BLOB_BYTES} bytes, {MAX_TABLE_ROWS} rows or "
        f"{MAX_TABLE_COLUMNS} columns are not parsed; at most {MAX_TABLES_PER_ROUND} "
        f"result-table files are compared per round, and inventories list at most "
        f"{MAX_INVENTORY_FILES} files per round.",
        f"Inventory and exact-duplicate checks use SHA-256 of file bytes; files larger "
        f"than {MAX_HASH_BYTES} bytes are not hashed.",
        "Code/config line counts come from git diff --numstat over visible code/config "
        "files only; binary files are noted and contribute 0 lines.",
        "Repetition candidates are mechanical signals only; they are not verdicts about "
        "stagnation, stuttering, value or research progress, and absence of a signal is "
        "not evidence of progress.",
    ]


def _apply_repetition(
    *,
    round_dict: dict[str, Any],
    meta: Mapping[str, Any],
    prior_hashes: dict[str, tuple[str, str]],
    prior_sets: Sequence[tuple[str, frozenset[str]]],
) -> None:
    touched = list(meta.get("touched_paths") or [])
    touched_set = frozenset(touched)
    signals: list[str] = []
    duplicate_files: list[str] = []
    duplicate_details: list[str] = []

    if not touched:
        signals.append("no_file_change")
    else:
        if all(_is_docs_or_metadata(path) for path in touched):
            signals.append("docs_metadata_only")
        if all(
            classify_material(path) not in _RESEARCH_ARTIFACT_CATEGORIES
            for path in touched
        ):
            signals.append("no_research_artifacts")

    for path, digest in sorted(meta.get("duplicate_candidates") or []):
        first = prior_hashes.get(digest)
        if first is not None:
            duplicate_files.append(path)
            duplicate_details.append(f"{path} (first seen in round {first[0]})")
    if duplicate_files:
        signals.append("exact_duplicate_content")

    repeated_with: list[str] = []
    if touched_set:
        repeated_with = [rid for rid, earlier in prior_sets if earlier == touched_set]
        if repeated_with:
            signals.append("repeated_changed_file_set")

    signals = [signal for signal in _SIGNAL_ORDER if signal in signals]
    candidate = bool(signals)
    note = _REPETITION_CAVEAT if candidate else _NO_SIGNAL_NOTE
    notes = round_dict["notes"]
    if duplicate_details:
        notes.append(
            f"Exact duplicate content against earlier round(s): "
            f"{_short_list(duplicate_details)}."
        )
    if repeated_with:
        notes.append(
            "Changed-file set is identical to round(s) "
            + _short_list(repeated_with)
            + "."
        )
    round_dict["repetition"] = {
        "candidate": candidate,
        "signals": signals,
        "exact_duplicate_files": sorted(duplicate_files),
        "note": note,
    }


def _update_histories(
    *,
    round_id: str,
    meta: Mapping[str, Any],
    prior_hashes: dict[str, tuple[str, str]],
    prior_sets: list[tuple[str, frozenset[str]]],
) -> None:
    for path, digest in meta.get("new_hashes") or []:
        if digest is not None and digest not in prior_hashes:
            prior_hashes[digest] = (round_id, path)
    touched = frozenset(meta.get("touched_paths") or [])
    if touched:
        prior_sets.append((round_id, touched))


# ---------------------------------------------------------------------------
# Summary


def _build_summary(
    rounds: Sequence[Mapping[str, Any]],
    metas: Sequence[Mapping[str, Any]],
    limitations: Sequence[str],
) -> dict[str, Any]:
    file_counts = {"added": 0, "modified": 0, "removed": 0, "renamed": 0, "total": 0}
    research: list[str] = []
    code: list[str] = []
    tables: list[str] = []
    numeric: list[str] = []
    repetition: list[str] = []
    duplicate_rounds: list[str] = []
    inventory_only: list[str] = []
    duplicate_count = 0
    numeric_tables = 0
    numeric_rows = 0
    numeric_fields = 0
    table_changed_rows = 0
    table_rows_added = 0
    table_rows_removed = 0
    row_matching_totals = {
        "declared_key": 0,
        "inferred_key": 0,
        "content_multiset": 0,
        "unmatched": 0,
        "not_applicable": 0,
    }
    order_rounds: list[str] = []
    unmatched_rounds: list[str] = []

    for round_dict, meta in zip(rounds, metas):
        round_id = str(round_dict["id"])
        files = round_dict["files"]
        for key in ("added", "modified", "removed", "renamed"):
            file_counts[key] += len(files[key])
        duplicates = round_dict["repetition"]["exact_duplicate_files"]
        duplicate_count += len(duplicates)
        if duplicates:
            duplicate_rounds.append(round_id)
        if round_dict["repetition"]["candidate"]:
            repetition.append(round_id)
        round_order_changed = False
        round_has_unmatched = False
        for table in round_dict["tables"]:
            matching = table.get("matching")
            if not isinstance(matching, Mapping):
                continue
            mode = matching.get("mode")
            if mode in row_matching_totals:
                row_matching_totals[mode] += 1
            if matching.get("order_changed") is True:
                round_order_changed = True
            if matching.get("status") == "unmatched":
                round_has_unmatched = True
        if round_order_changed:
            order_rounds.append(round_id)
        if round_has_unmatched:
            unmatched_rounds.append(round_id)
        if not meta.get("git"):
            inventory_only.append(round_id)
            continue
        category_names = set(round_dict["categories"])
        if category_names & _RESEARCH_CHANGE_CATEGORIES:
            research.append(round_id)
        if category_names & _CODE_CHANGE_CATEGORIES:
            code.append(round_id)
        if (category_names & _TABLE_CHANGE_CATEGORIES) or round_dict["tables"]:
            tables.append(round_id)
        if meta.get("numeric_tables"):
            numeric.append(round_id)
        numeric_tables += int(meta.get("numeric_tables", 0))
        numeric_rows += int(meta.get("numeric_rows", 0))
        numeric_fields += int(meta.get("numeric_fields", 0))
        for table in round_dict["tables"]:
            if table["changed_rows"] is not None:
                table_changed_rows += table["changed_rows"]
            if table["rows_added"] is not None:
                table_rows_added += table["rows_added"]
            if table["rows_removed"] is not None:
                table_rows_removed += table["rows_removed"]

    file_counts["total"] = (
        file_counts["added"]
        + file_counts["modified"]
        + file_counts["removed"]
        + file_counts["renamed"]
    )
    return {
        "round_count": len(rounds),
        "file_change_counts": file_counts,
        "rounds_with_research_changes": research,
        "rounds_with_code_changes": code,
        "rounds_with_table_changes": tables,
        "rounds_with_numeric_changes": numeric,
        "rounds_with_row_order_changes": order_rounds,
        "rounds_with_unmatched_tables": unmatched_rounds,
        "numeric_change_totals": {
            "tables": numeric_tables,
            "rows": numeric_rows,
            "fields": numeric_fields,
        },
        "table_change_totals": {
            "changed_rows": table_changed_rows,
            "rows_added": table_rows_added,
            "rows_removed": table_rows_removed,
        },
        "row_matching_totals": row_matching_totals,
        "repetition_candidate_ids": repetition,
        "exact_duplicate_count": duplicate_count,
        "exact_duplicate_round_ids": duplicate_rounds,
        "inventory_only_round_ids": inventory_only,
        "limitations": list(limitations),
    }


# ---------------------------------------------------------------------------
# Public API


def _validate_inference(inference: Any) -> tuple[str, str, list[Mapping[str, Any]]]:
    if not isinstance(inference, Mapping):
        raise ObservationError(
            "inference must be the dictionary returned by roundweft.discovery.infer_rounds"
        )
    raw_rounds = inference.get("rounds")
    if not isinstance(raw_rounds, list):
        raise ObservationError("inference['rounds'] must be a list")
    method = inference.get("method")
    method_text = method.strip() if isinstance(method, str) and method.strip() else "unknown"
    confidence = inference.get("confidence")
    confidence_text = (
        confidence.strip()
        if isinstance(confidence, str) and confidence.strip()
        else "unknown"
    )
    rounds: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw_rounds):
        if not isinstance(item, Mapping):
            raise ObservationError(f"inference['rounds'][{index}] must be an object")
        raw_id = item.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ObservationError(
                f"inference['rounds'][{index}].id must be a non-empty string"
            )
        round_id = raw_id.strip()
        if round_id in seen:
            raise ObservationError(f"duplicate round id in inference: {round_id!r}")
        seen.add(round_id)
        rounds.append(item)
    return method_text, confidence_text, rounds


def build_observations(
    project_root: str | Path,
    inference: Mapping[str, Any],
    *,
    title: str | None = None,
    generated_at: Any = None,
    table_keys: Any = None,
) -> dict[str, Any]:
    """Build the mechanical observation for ``project_root`` and its round timeline.

    ``inference`` is the JSON-safe dictionary returned by
    :func:`roundweft.discovery.infer_rounds`; its round order, ids, titles and
    source references are preserved.  ``title`` defaults to the project folder
    name and determines the deterministic project id.  ``generated_at`` is
    normalised to a UTC ISO-8601 string; when omitted the current time is used.
    Pass an explicit value for byte-identical output across calls.
    ``table_keys`` carries raw declared table-key specifications
    (``PATH=col1,col2`` or global ``col1,col2``; see
    :mod:`roundweft.table_diff`).  Without a declared key, table rows are
    matched by an inferred unique key or by exact-row content multiset; see
    the module docstring and :mod:`roundweft.table_diff` for the full rules.

    The function is read-only: it writes nothing, copies nothing, never mutates
    the project, makes no model or network calls, and emits no semantic labels.
    Raises :class:`ObservationError` for an unusable root or malformed inference.
    """
    root = _validate_root(project_root)
    method, confidence, rounds_input = _validate_inference(inference)
    title_value = _normalize_title(title, root)
    generated = _coerce_generated_at(generated_at)
    limitations = _base_limitations()

    repo = _inspect_repo(root)
    reader = _GitReader(repo) if repo is not None else None

    rounds: list[dict[str, Any]] = []
    metas: list[dict[str, Any]] = []
    prior_hashes: dict[str, tuple[str, str]] = {}
    prior_sets: list[tuple[str, frozenset[str]]] = []
    git_failure_rounds: list[str] = []

    for round_item in rounds_input:
        round_id = str(round_item["id"]).strip()
        source = _normalize_source(round_item)
        observed: tuple[dict[str, Any], dict[str, Any]] | None = None
        if source["kind"] == "git" and repo is not None and reader is not None:
            observed = _observe_git_round(
                repo=repo,
                reader=reader,
                round_item=round_item,
                round_id=round_id,
                source=source,
                limitations=limitations,
                table_keys=table_keys,
            )
            if observed is None:
                git_failure_rounds.append(round_id)
                _limitation(
                    limitations,
                    f"Round {round_id}: Git commit {source.get('ref')!r} could not be "
                    "observed as a commit diff; only a current-file inventory is reported.",
                )
        if observed is None:
            round_dict, meta = _observe_inventory_round(
                root=root,
                round_item=round_item,
                round_id=round_id,
                source=source,
                limitations=limitations,
            )
            if source["kind"] == "git":
                round_dict["notes"].append(
                    "Git commit diff was not available for this round; the observation "
                    "is a current-file inventory only."
                )
            rounds.append(round_dict)
            metas.append(meta)
            continue
        round_dict, meta = observed
        _apply_repetition(
            round_dict=round_dict,
            meta=meta,
            prior_hashes=prior_hashes,
            prior_sets=prior_sets,
        )
        _update_histories(
            round_id=round_id,
            meta=meta,
            prior_hashes=prior_hashes,
            prior_sets=prior_sets,
        )
        rounds.append(round_dict)
        metas.append(meta)

    inventory_only = [
        round_dict["id"]
        for round_dict, meta in zip(rounds, metas)
        if not meta.get("git")
    ]
    git_rounds = [round_dict["id"] for round_dict, meta in zip(rounds, metas) if meta.get("git")]
    if not git_rounds and rounds:
        _limitation(
            limitations,
            f"No round was compared from Git history (inference method '{method}'); no "
            "before/after diffs, code line counts or numeric changes were computed, and "
            "rounds list only current-file inventories.",
        )
    elif inventory_only:
        _limitation(
            limitations,
            "Round(s) "
            + ", ".join(inventory_only)
            + " were observed from a current-file inventory only; no code line counts "
            "or numeric changes are reported for them.",
        )
    if git_failure_rounds:
        _limitation(
            limitations,
            "Git diff was unavailable for round(s) " + ", ".join(git_failure_rounds) + ".",
        )

    summary = _build_summary(rounds, metas, limitations)
    return {
        "observation_version": OBSERVATION_VERSION,
        "kind": KIND,
        "generated_at": generated,
        "project": {
            "id": _derive_project_id(title_value, root),
            "title": title_value,
            "root": root.as_posix(),
        },
        "method": method,
        "confidence": confidence,
        "rounds": rounds,
        "summary": summary,
        "limitations": list(limitations),
        "semantic_layer": {"included": False, "note": SEMANTIC_LAYER_NOTE},
    }


def _normalize_source(round_item: Mapping[str, Any]) -> dict[str, Any]:
    raw = round_item.get("source")
    if not isinstance(raw, Mapping):
        return {"kind": "unknown", "ref": "", "date": None, "subject": None}
    kind = raw.get("kind")
    kind_text = kind.strip() if isinstance(kind, str) and kind.strip() else "unknown"
    ref = raw.get("ref")
    if isinstance(ref, str):
        ref_text = ref
    elif ref is None:
        ref_text = ""
    else:
        ref_text = str(ref)
    date_value = raw.get("date")
    subject_value = raw.get("subject")
    return {
        "kind": kind_text,
        "ref": ref_text,
        "date": date_value if isinstance(date_value, str) else None,
        "subject": subject_value if isinstance(subject_value, str) else None,
    }


def observe_project(
    project_root: str | Path,
    *,
    title: str | None = None,
    generated_at: Any = None,
    table_keys: Any = None,
    rounds_file: str | Path | None = None,
    accept_inferred: bool = False,
    max_rounds: int = 200,
    strategy: str = "auto",
    now: Any = None,
    exclude_paths: Sequence[str] = (),
) -> dict[str, Any]:
    """Convenience wrapper: infer rounds, then build the observation.

    Returns only the observation dictionary (see :func:`build_observations`).
    Round-inference diagnostics are not embedded; call
    :func:`roundweft.discovery.infer_rounds` directly when warnings or the
    ``requires_confirmation`` flag are needed.  Like the semantic monitor, this
    wrapper does not decide whether a low-confidence timeline may be used.
    """
    from .discovery import infer_rounds

    root = _validate_root(project_root)
    inference = infer_rounds(
        root,
        rounds_file=rounds_file,
        accept_inferred=accept_inferred,
        max_rounds=max_rounds,
        strategy=strategy,
        now=now,
        exclude_paths=exclude_paths,
    )
    return build_observations(
        root,
        inference,
        title=title,
        generated_at=generated_at,
        table_keys=table_keys,
    )
