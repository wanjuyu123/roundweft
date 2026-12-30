"""Change-impact analysis for incremental monitoring (v0.0.10).

This is a pure classification module.  It compares the snapshot manifest of a
prior audit with the current snapshot, inspects the prior audit record, and
decides whether the prior audit can be reused, whether only newly appended
rounds may be audited incrementally, or whether a full re-audit is required.

The central v0.0.10 scenario is that editing an unmapped, uncited ``README.md``
must not trigger a model call or a full re-audit.  A README that *is* a round
source or cited evidence is relevant.  Changed unmapped code, data, notes and
tables remain conservatively relevant, as do removed evidence, changed prior
round sources, changed round source mappings, changed round timelines, changed
goals, ``force`` and ``strict`` runs.

Public API
----------
``analyze_change_impact(...) -> dict``
    ``classify_change_impact`` is an alias.  Positional arguments are
    ``previous_files``, ``current_files`` and ``previous_audit``; everything
    else is keyword-only:

    ``previous_files`` / ``current_files``
        Forward-slash relative-path -> SHA-256 mappings from the prior and
        current packed snapshot manifests.  A raw ``pack.json`` manifest (a
        mapping with a ``files`` list) is also accepted.  ``previous_files=None``
        means the prior manifest is unavailable and forces a conservative full
        audit.
    ``previous_audit``
        The validated prior audit record (the JSON object with ``rounds``,
        ``claims``, ``threads`` and ``envelope``), not ``state.json``'s
        ``last_audit`` metadata pointer.  If it is absent or has no ``rounds``
        list, reuse/incremental is refused and the impact is conservative.
    ``previous_round_ids`` / ``current_round_ids``
        Ordered prior and current round ids.  They default to the prior
        audit's ``envelope.round_ids`` (or rounds / source order) and, for
        current ids, to the current round-source order or the prior ids.
    ``previous_round_sources`` / ``current_round_sources``
        Round id -> source path mappings.  Either the monitor/state shape
        ``[{"id": "...", "paths": [...], "note": "..."}]`` or a mapping
        ``{"id": ["path", ...]}`` is accepted.  Prior sources default to the
        prior audit's ``round_sources`` (top-level or ``envelope``); current
        sources default to the prior sources for the prior round ids.
    ``goals_changed`` / ``force`` / ``strict``
        Boolean flags.  Any one forces a full re-audit.  ``strict`` disables
        all reuse and incremental shortcuts, even on a clean project.
    ``old_snapshot_root`` / ``project_root``
        Optional directories used to verify whether a modified file changed
        only in line endings.  The old snapshot root is the packed snapshot
        directory (containing ``files/`` and ``pack.json``); passing the
        snapshot's ``files`` directory also works.  Old and new bytes must
        match the corresponding manifest SHA-256 before a formatting-only
        change is accepted.

Output
------
The return value is a JSON-safe dict.  The key fields are::

    mode: "reuse" | "incremental" | "full"
    recommendation: same value as mode (alias)
    reaudit_required: bool      # a FULL audit of the prior envelope is required
    full_audit_required: bool   # alias of reaudit_required
    audit_required: bool        # any audit is required (full or incremental)
    model_call_required: bool   # any external auditor/model call is required
    incremental_eligible: bool  # mode == "incremental"
    reuse_allowed: bool         # mode == "reuse"
    decision_reason: str        # one machine-readable primary code
    reason_codes: [str]         # all applicable machine-readable codes
    reasons: [str]              # detailed human-readable explanation lines
    summary: [str]              # concise display lines for report/monitor
    disclosure: [str]           # explicit reuse/ignore/no-rewrite disclosure
    model_call_reason: str      # why a model call is or is not required
    reused_round_ids: [str]
    reaudited_round_ids: [str]
    new_round_ids: [str]
    removed_round_ids: [str]
    affected_round_ids: [str]   # prior round ids only
    affected_claim_ids: [str]   # prior claim ids only
    affected_thread_ids: [str]
    changed_files / added_files / modified_files / removed_files: [str]
    ignored_files / relevant_files / old_audit_relevant_files: [str]
    ignored_changes: [entry]    # each has path, change ("added"/"modified"/"removed"), reason
    relevant_changes: [entry]
    new_round_changes: [entry]  # relevant entries that only concern new rounds
    classifications: [entry]    # every changed path, sorted by path
    renamed_files: [pair]       # same-content rename metadata
    affected_claim_mapping: {claim_id: {...}}
    affected_round_mapping: {round_id: {...}}
    rounds / flags / checks: summary sub-objects

Every classification entry also carries ``old_sha256``, ``new_sha256``,
``reason``, ``reasons``, ``underlying_reason``, ``underlying_reasons``,
``relevant``, ``ignored``, ``old_audit_impact``, ``old_source_round_ids``,
``evidence_round_ids``, ``direct_claim_ids``, ``new_round_ids``,
``affected_round_ids``, ``claim_ids``, ``thread_ids``, ``content_check``,
``rename``, ``detail`` and ``role``-like id lists.  ``ignored_changes`` and
``relevant_changes`` partition the changed paths (apart from entries that are
relevant only to new rounds, which are still in ``relevant_changes`` with
``old_audit_impact: false`` and in ``new_round_changes``).

Decision rules
--------------
A full audit is required when any of the following holds:

* ``force``, ``strict`` or ``goals_changed`` is set;
* the prior audit or prior manifest is unavailable (or the prior audit has no
  usable ``rounds`` list);
* prior round ids are not an unchanged prefix of current round ids (removed,
  reordered, renumbered, overlapped or inconsistent with the prior audit);
* any prior round's source paths differ from its current source paths, or a
  prior round is missing from the current source mapping;
* a prior-round-relevant change exists: a removed/modified cited evidence path
  (round evidence, claim-change evidence or L3 assertion path), a changed or
  added file under a prior round source, changed unmapped research material,
  changed unknown material, a same-content rename of monitored/research
  material, or a modified file whose content could not be verified; or
* new rounds were added but there are no prior audited rounds to reuse.

Otherwise, new rounds -> ``incremental``; no new rounds -> ``reuse``.

Classification rules and precedence
-----------------------------------
For a changed path, the prior-audit role is evaluated first:

1. prior round source (previous or current source paths of a prior round);
2. cited evidence (round ``evidence_refs``, ``claim_changes[].evidence_refs``
   and ``value_checks[].assertions[].path``);
3. source material for a newly appended round;
4. recognized documentation/metadata (``README*``, ``CHANGELOG*``,
   ``LICENSE*``, ``CITATION*``, ``CONTRIBUTING*``, ``.gitignore``,
   ``.gitattributes``, ``.editorconfig``, ``.github/**`` and similar project
   metadata);
5. unmapped research material (common code/data/notes/tables extensions or
   research directories) -> conservatively relevant;
6. unknown/other -> conservatively relevant.

An added file that is only a source of a new round is a ``round_source`` that
is relevant to the new audit but has ``old_audit_impact: false``: it does not
make prior evidence stale, so incremental auditing remains eligible.  A
modified non-documentation file is conservatively prior-audit-relevant even if
a new round also declares it, because the prior audit may have relied on it.

Line-ending-only changes are a *safe formatting change*: when the old snapshot
file and current project file both hash-match their manifests and their bytes
are identical after normalizing CRLF and lone CR to LF, the path is classified
``line_endings_only`` (ignored) even if it was a prior round source or cited
evidence.  This is deliberately content-based, not name-based; it preserves
line structure and leaves the prior audit's locators valid.  Binary or
non-text formats are never treated as line-ending-only.  If the old snapshot
or current bytes are unavailable or fail hash verification, a modified
non-documentation file is conservatively relevant; documentation/metadata is
still ignorable by name.  Content checks are capped at
``MAX_CONTENT_CHECK_BYTES``.

Same-content renames (an added path and a removed path with the same SHA-256)
are reported in ``renamed_files`` and are never applied to the prior audit:
prior audit paths and labels are not rewritten or relabelled.  A rename of
documentation/metadata only is ignored; a rename of monitored material
(prior round source or cited evidence) or of unmapped research/unknown material
conservatively requires a full re-audit.  A rename that only involves new-round
material remains incremental.  Pairing within one SHA group is deterministic
and prefers similar file names/paths.

Affected claims
---------------
For every affected prior round, all claims touched by that round's
``claim_changes`` are affected; in addition, claims whose own
``claim_changes[].evidence_refs`` cite a changed path are affected.  The
``affected_claim_mapping`` explains, per claim, the affected round ids, changed
paths, direct evidence paths, reasons and recorded change types.  New-round
claims are not in the prior audit; only ``new_round_ids`` (and
``new_round_changes``) are reported before the incremental audit runs.

Safety
------
The function does not write anything and never mutates its inputs.  It reads
only the optional old snapshot / current project files needed for line-ending
verification.  It does not load state files, resolve monitor state members or
rewrite audit records.  Callers remain responsible for check-only semantics,
state-directory safety and invoking the appropriate full or incremental audit.
"""

from __future__ import annotations

import difflib
import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

IMPACT_VERSION = "0.1"

MODE_REUSE = "reuse"
MODE_INCREMENTAL = "incremental"
MODE_FULL = "full"
MODES = (MODE_REUSE, MODE_INCREMENTAL, MODE_FULL)

REASON_ROUND_SOURCE = "round_source"
REASON_EVIDENCE = "evidence"
REASON_DOCUMENTATION = "documentation_metadata"
REASON_RESEARCH = "research_material"
REASON_LINE_ENDINGS = "line_endings_only"
REASON_RENAME = "rename_same_content"
REASON_UNKNOWN = "unknown"
CHANGE_REASONS = (
    REASON_ROUND_SOURCE,
    REASON_EVIDENCE,
    REASON_DOCUMENTATION,
    REASON_RESEARCH,
    REASON_LINE_ENDINGS,
    REASON_RENAME,
    REASON_UNKNOWN,
)

#: Largest file, in bytes, that is read for a line-ending-only content check.
MAX_CONTENT_CHECK_BYTES = 64 * 1024 * 1024

_SUMMARY_PATH_LIMIT = 8
_REASON_PATH_LIMIT = 30

__all__ = [
    "CHANGE_REASONS",
    "IMPACT_VERSION",
    "MAX_CONTENT_CHECK_BYTES",
    "MODE_FULL",
    "MODE_INCREMENTAL",
    "MODE_REUSE",
    "MODES",
    "REASON_DOCUMENTATION",
    "REASON_EVIDENCE",
    "REASON_LINE_ENDINGS",
    "REASON_RENAME",
    "REASON_RESEARCH",
    "REASON_ROUND_SOURCE",
    "REASON_UNKNOWN",
    "ImpactError",
    "analyze_change_impact",
    "classify_change_impact",
]


class ImpactError(ValueError):
    """Raised for malformed manifests, round ids or round-source mappings."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

_DOC_TOKENS = (
    "readme",
    "changelog",
    "changes",
    "history",
    "license",
    "licence",
    "copying",
    "notice",
    "citation",
    "contributing",
    "code_of_conduct",
    "authors",
    "maintainers",
    "governance",
    "support",
    "security",
)

_DOC_EXTENSIONS = frozenset(
    {
        "",
        ".md",
        ".markdown",
        ".rst",
        ".txt",
        ".adoc",
        ".asciidoc",
        ".org",
        ".html",
        ".htm",
        ".pdf",
        ".cff",
        ".yml",
        ".yaml",
        ".bib",
    }
)

_METADATA_FILENAMES = frozenset(
    {
        ".gitignore",
        ".gitattributes",
        ".editorconfig",
        ".mailmap",
        ".gitmodules",
        ".dockerignore",
        ".npmignore",
        ".prettierignore",
        ".eslintignore",
        ".ds_store",
        "thumbs.db",
        ".gitkeep",
        ".keep",
        ".travis.yml",
        ".gitlab-ci.yml",
        ".appveyor.yml",
        "azure-pipelines.yml",
        ".codecov.yml",
        "codecov.yml",
        ".readthedocs.yml",
        ".readthedocs.yaml",
        ".pre-commit-config.yaml",
        ".flake8",
        ".pylintrc",
        ".coveragerc",
        ".isort.cfg",
    }
)

_METADATA_DIRS = frozenset({".github", ".circleci", ".vscode", ".idea"})

_RESEARCH_EXTENSIONS = frozenset(
    {
        ".py",
        ".pyi",
        ".ipynb",
        ".r",
        ".rmd",
        ".jl",
        ".m",
        ".mat",
        ".do",
        ".ado",
        ".sas",
        ".sql",
        ".csv",
        ".tsv",
        ".tab",
        ".xlsx",
        ".xls",
        ".xlsm",
        ".parquet",
        ".feather",
        ".arrow",
        ".orc",
        ".dta",
        ".sav",
        ".sas7bdat",
        ".rds",
        ".rdata",
        ".pkl",
        ".pickle",
        ".joblib",
        ".npy",
        ".npz",
        ".h5",
        ".hdf5",
        ".nc",
        ".json",
        ".jsonl",
        ".ndjson",
        ".xml",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".conf",
        ".env",
        ".txt",
        ".md",
        ".markdown",
        ".rst",
        ".tex",
        ".bib",
        ".org",
        ".log",
        ".out",
        ".err",
        ".sh",
        ".bash",
        ".zsh",
        ".bat",
        ".ps1",
        ".js",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".jsx",
        ".html",
        ".htm",
        ".css",
        ".scss",
        ".svg",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".pdf",
        ".docx",
        ".doc",
        ".pptx",
        ".ppt",
        ".odt",
        ".rtf",
        ".drawio",
        ".mmd",
        ".dot",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".7z",
        ".rar",
    }
)

_RESEARCH_DIRS = frozenset(
    {
        "notes",
        "note",
        "results",
        "result",
        "data",
        "raw",
        "raw_data",
        "processed",
        "src",
        "code",
        "scripts",
        "script",
        "analysis",
        "analyses",
        "experiments",
        "experiment",
        "exp",
        "figures",
        "figure",
        "figs",
        "tables",
        "table",
        "outputs",
        "output",
        "logs",
        "log",
        "notebooks",
        "notebook",
        "models",
        "model",
        "artifacts",
        "paper",
        "manuscript",
        "reports",
        "report",
        "supplement",
        "supplementary",
        "build",
        "tests",
    }
)

_RESEARCH_BASENAMES = frozenset(
    {
        "makefile",
        "dockerfile",
        "containerfile",
        "justfile",
        "rakefile",
        "gemfile",
        "procfile",
    }
)

_TEXT_EXTENSIONS = frozenset(
    {
        ".py",
        ".pyi",
        ".ipynb",
        ".r",
        ".rmd",
        ".jl",
        ".m",
        ".do",
        ".ado",
        ".sas",
        ".sql",
        ".csv",
        ".tsv",
        ".tab",
        ".json",
        ".jsonl",
        ".ndjson",
        ".xml",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".conf",
        ".txt",
        ".md",
        ".markdown",
        ".rst",
        ".tex",
        ".bib",
        ".org",
        ".log",
        ".out",
        ".err",
        ".sh",
        ".bash",
        ".zsh",
        ".bat",
        ".ps1",
        ".js",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".jsx",
        ".html",
        ".htm",
        ".css",
        ".scss",
        ".svg",
        ".cff",
    }
)


def _unique(values: Sequence[Any]) -> list[Any]:
    seen: set[Any] = set()
    result: list[Any] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _ordered_subset(values: set[str] | Sequence[str], order: Sequence[str]) -> list[str]:
    wanted = set(values)
    ordered = [item for item in order if item in wanted]
    extras = sorted(wanted - set(order))
    return ordered + extras


def _canon_relative(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ImpactError(f"{what} must contain non-empty relative path strings")
    normalized = value.replace("\\", "/").strip()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if normalized.startswith("/") or (
        len(normalized) >= 2 and normalized[1] == ":" and normalized[0].isalpha()
    ):
        raise ImpactError(f"{what} contains an absolute path: {value!r}")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        raise ImpactError(f"{what} contains an unsafe relative path: {value!r}")
    return "/".join(parts)


def _canon_source(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ImpactError(f"{what} must contain non-empty round source paths")
    normalized = value.replace("\\", "/").strip()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if normalized in ("", "."):
        return "."
    normalized = normalized.rstrip("/")
    if normalized.startswith("/") or (
        len(normalized) >= 2 and normalized[1] == ":" and normalized[0].isalpha()
    ):
        raise ImpactError(f"{what} contains an absolute round source path: {value!r}")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ImpactError(f"{what} contains an unsafe round source path: {value!r}")
    return "/".join(parts) if parts else "."


def _audit_path(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.replace("\\", "/").strip()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized or "."


def _optional_root(value: Any, what: str) -> Path | None:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        return Path(value)
    except (TypeError, ValueError) as error:
        raise ImpactError(f"{what} is not a usable directory path") from error


def _covered_by(path: str, source: str) -> bool:
    normalized = _canon_source(source, "round source path")
    if normalized == ".":
        return True
    return path == normalized or path.startswith(normalized + "/")


def _path_parts(path: str) -> list[str]:
    return [part for part in path.split("/") if part]


def _extension(path: str) -> str:
    name = path.rsplit("/", 1)[-1].lower()
    if "." not in name:
        return ""
    if name.startswith(".") and name.count(".") == 1:
        return ""
    return "." + name.rsplit(".", 1)[1]


def _is_documentation(path: str) -> bool:
    parts = _path_parts(path)
    if not parts:
        return False
    lowered_parts = [part.lower() for part in parts]
    if any(part in _METADATA_DIRS for part in lowered_parts[:-1]):
        return True
    name = lowered_parts[-1]
    if name in _METADATA_FILENAMES:
        return True
    if "." in name:
        stem, suffix = name.rsplit(".", 1)
        extension = "." + suffix
    else:
        stem, extension = name, ""
    if extension not in _DOC_EXTENSIONS:
        return False
    for token in _DOC_TOKENS:
        if (
            stem == token
            or stem.startswith(token + ".")
            or stem.startswith(token + "_")
            or stem.startswith(token + "-")
        ):
            return True
    return False


def _is_research(path: str) -> bool:
    parts = _path_parts(path)
    if not parts:
        return False
    name = parts[-1].lower()
    if _extension(path) in _RESEARCH_EXTENSIONS:
        return True
    if parts[0].lower() in _RESEARCH_DIRS:
        return True
    if name in _RESEARCH_BASENAMES:
        return True
    return False


def _is_text_candidate(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    if name in _METADATA_FILENAMES:
        return True
    return _extension(path) in _TEXT_EXTENSIONS


# ---------------------------------------------------------------------------
# Input coercion
# ---------------------------------------------------------------------------


def _coerce_file_map(value: Any, what: str) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ImpactError(f"{what} must be a mapping of relative path to sha256")
    raw_items: list[tuple[Any, Any]] = []
    raw_files = value.get("files")
    if isinstance(raw_files, list):
        for index, entry in enumerate(raw_files):
            if (
                not isinstance(entry, Mapping)
                or not isinstance(entry.get("path"), str)
                or not isinstance(entry.get("sha256"), str)
            ):
                raise ImpactError(
                    f"{what}.files[{index}] must contain a path and sha256"
                )
            raw_items.append((entry["path"], entry["sha256"]))
    else:
        raw_items = list(value.items())
    files: dict[str, str] = {}
    for raw_path, raw_digest in raw_items:
        if not isinstance(raw_digest, str) or not raw_digest.strip():
            raise ImpactError(f"{what} contains an empty or invalid sha256 value")
        path = _canon_relative(raw_path, what)
        if path in files:
            raise ImpactError(f"{what} contains a duplicate path: {path!r}")
        files[path] = raw_digest
    return files


def _coerce_round_ids(value: Any, what: str) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ImpactError(f"{what} must be a list of round ids")
    ids: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ImpactError(f"{what} must contain only non-empty strings")
        ids.append(item)
    return ids


def _coerce_round_sources(value: Any, what: str) -> dict[str, list[str]] | None:
    if value is None:
        return None
    raw_items: list[tuple[Any, Any]] = []
    if isinstance(value, Mapping):
        for round_id, raw in value.items():
            if isinstance(raw, Mapping):
                if "paths" not in raw:
                    raise ImpactError(
                        f"{what}[{round_id!r}] must contain a paths list"
                    )
                raw_paths = raw.get("paths")
            else:
                raw_paths = raw
            raw_items.append((round_id, raw_paths))
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, entry in enumerate(value):
            if not isinstance(entry, Mapping):
                raise ImpactError(f"{what}[{index}] must be an object")
            if "id" not in entry or "paths" not in entry:
                raise ImpactError(f"{what}[{index}] must contain id and paths")
            raw_items.append((entry.get("id"), entry.get("paths")))
    else:
        raise ImpactError(f"{what} must be a list or mapping of round sources")
    sources: dict[str, list[str]] = {}
    for raw_id, raw_paths in raw_items:
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ImpactError(f"{what} round ids must be non-empty strings")
        if isinstance(raw_paths, str):
            raw_paths = [raw_paths]
        if isinstance(raw_paths, (str, bytes)) or not isinstance(raw_paths, Sequence):
            raise ImpactError(f"{what}[{raw_id!r}].paths must be a list")
        paths: list[str] = []
        for item in raw_paths:
            # Validate safely, but preserve the caller's exact string for
            # source-mapping identity comparison and disclosure.  Matching
            # normalizes trailing slashes and "./" separately.
            _canon_source(item, f"{what}[{raw_id!r}].paths")
            paths.append(item)
        if raw_id in sources:
            raise ImpactError(f"{what} declares duplicate round id: {raw_id!r}")
        sources[raw_id] = paths
    return sources


# ---------------------------------------------------------------------------
# Content checks (optional, read-only, hash-verified)
# ---------------------------------------------------------------------------


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalize_line_endings(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _old_snapshot_file(root: Path | None, relative: str) -> Path | None:
    if root is None:
        return None
    try:
        if not root.is_dir():
            return None
    except OSError:
        return None
    candidates = [root / "files" / relative, root / relative]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _project_file(root: Path | None, relative: str) -> Path | None:
    if root is None:
        return None
    try:
        if not root.is_dir():
            return None
        candidate = root / relative
        if candidate.is_file():
            return candidate
    except OSError:
        return None
    return None


def _read_verified(
    path: Path | None, expected_sha: str, label: str
) -> tuple[bytes | None, str]:
    if path is None:
        return None, f"{label} file is unavailable"
    try:
        size = path.stat().st_size
    except OSError:
        return None, f"{label} file is missing or unreadable"
    if size > MAX_CONTENT_CHECK_BYTES:
        return (
            None,
            f"{label} file exceeds the {MAX_CONTENT_CHECK_BYTES}-byte "
            "content-check limit",
        )
    try:
        data = path.read_bytes()
    except OSError:
        return None, f"{label} file could not be read"
    if _sha256(data) != expected_sha:
        return None, f"{label} file does not match its manifest sha256"
    return data, ""


def _line_ending_check(
    path: str,
    old_sha: str,
    new_sha: str,
    old_root: Path | None,
    project_root: Path | None,
) -> dict[str, str]:
    if not _is_text_candidate(path):
        return {
            "status": "not_text",
            "detail": (
                "file type is not treated as line-ending text; a formatting-only "
                "change cannot be proven"
            ),
        }
    old_file = _old_snapshot_file(old_root, path)
    if old_file is None:
        root_note = (
            "old snapshot root is unavailable"
            if old_root is None or not old_root.is_dir()
            else "old snapshot file is missing"
        )
        return {
            "status": "unavailable",
            "detail": root_note + "; a line-ending-only change cannot be proven",
        }
    old_bytes, old_why = _read_verified(old_file, old_sha, "old snapshot")
    if old_bytes is None:
        return {
            "status": "unavailable",
            "detail": old_why + "; a line-ending-only change cannot be proven",
        }
    new_file = _project_file(project_root, path)
    if new_file is None:
        root_note = (
            "project root is unavailable"
            if project_root is None or not project_root.is_dir()
            else "current project file is missing"
        )
        return {
            "status": "unavailable",
            "detail": root_note + "; a line-ending-only change cannot be proven",
        }
    new_bytes, new_why = _read_verified(new_file, new_sha, "current project")
    if new_bytes is None:
        return {
            "status": "unavailable",
            "detail": new_why + "; a line-ending-only change cannot be proven",
        }
    if _normalize_line_endings(old_bytes) == _normalize_line_endings(new_bytes):
        return {
            "status": "line_endings_only",
            "detail": (
                "hash-verified old snapshot and current file differ only in line "
                "endings (CRLF/CR normalized to LF)"
            ),
        }
    return {
        "status": "content_changed",
        "detail": (
            "hash-verified old snapshot and current file differ after line-ending "
            "normalization"
        ),
    }


# ---------------------------------------------------------------------------
# Prior audit index
# ---------------------------------------------------------------------------


def _prior_index(previous_audit: Any, old_round_ids: Sequence[str]) -> dict[str, Any]:
    index: dict[str, Any] = {
        "available": False,
        "audit_round_ids": [],
        "claim_order": [],
        "claim_thread": {},
        "thread_order": [],
        "round_claim_ids": {},
        "round_claim_types": {},
        "round_thread_ids": {},
        "claim_paths": {},
        "evidence": {},
    }
    audit = previous_audit if isinstance(previous_audit, Mapping) else None
    if audit is None or not isinstance(audit.get("rounds"), list):
        return index
    index["available"] = True

    claim_order: list[str] = []
    claim_thread: dict[str, str] = {}
    raw_claims = audit.get("claims")
    if isinstance(raw_claims, list):
        for claim in raw_claims:
            if not isinstance(claim, Mapping):
                continue
            claim_id = claim.get("id")
            if not isinstance(claim_id, str) or not claim_id:
                continue
            if claim_id not in claim_thread:
                claim_order.append(claim_id)
                claim_thread[claim_id] = ""
            thread_id = claim.get("thread_id")
            if isinstance(thread_id, str):
                claim_thread[claim_id] = thread_id

    thread_order: list[str] = []
    raw_threads = audit.get("threads")
    if isinstance(raw_threads, list):
        for thread in raw_threads:
            if (
                isinstance(thread, Mapping)
                and isinstance(thread.get("id"), str)
                and thread["id"]
                and thread["id"] not in thread_order
            ):
                thread_order.append(thread["id"])

    evidence_rounds: dict[str, list[str]] = {}
    evidence_claims: dict[str, list[str]] = {}
    evidence_via: dict[str, set[str]] = {}
    claim_paths: dict[str, set[str]] = {}
    round_claim_ids: dict[str, list[str]] = {}
    round_claim_types: dict[str, dict[str, str]] = {}
    round_thread_ids: dict[str, list[str]] = {}
    audit_round_ids: list[str] = []

    def _record(
        raw_path: Any, round_id: str, claim_id: str | None, via: str
    ) -> None:
        path = _audit_path(raw_path)
        if path is None:
            return
        if round_id not in evidence_rounds.setdefault(path, []):
            evidence_rounds[path].append(round_id)
        if claim_id is not None:
            if claim_id not in evidence_claims.setdefault(path, []):
                evidence_claims[path].append(claim_id)
            claim_paths.setdefault(claim_id, set()).add(path)
        evidence_via.setdefault(path, set()).add(via)

    for round_item in audit["rounds"]:
        if not isinstance(round_item, Mapping):
            continue
        round_id = round_item.get("id")
        if not isinstance(round_id, str) or not round_id:
            continue
        if round_id in audit_round_ids:
            continue
        audit_round_ids.append(round_id)

        refs = round_item.get("evidence_refs")
        if isinstance(refs, list):
            for ref in refs:
                if isinstance(ref, Mapping):
                    _record(ref.get("path"), round_id, None, "round")

        changes = round_item.get("claim_changes")
        if isinstance(changes, list):
            touched = round_claim_ids.setdefault(round_id, [])
            types = round_claim_types.setdefault(round_id, {})
            for change in changes:
                if not isinstance(change, Mapping):
                    continue
                claim_id = change.get("claim_id")
                if not isinstance(claim_id, str) or not claim_id:
                    continue
                if claim_id not in claim_thread:
                    claim_thread[claim_id] = ""
                    claim_order.append(claim_id)
                if claim_id not in touched:
                    touched.append(claim_id)
                change_type = change.get("change")
                if isinstance(change_type, str):
                    types[claim_id] = change_type
                change_refs = change.get("evidence_refs")
                if isinstance(change_refs, list):
                    for ref in change_refs:
                        if isinstance(ref, Mapping):
                            _record(ref.get("path"), round_id, claim_id, "claim_change")

        checks = round_item.get("value_checks")
        if isinstance(checks, list):
            for check in checks:
                if not isinstance(check, Mapping):
                    continue
                assertions = check.get("assertions")
                if isinstance(assertions, list):
                    for assertion in assertions:
                        if isinstance(assertion, Mapping):
                            _record(
                                assertion.get("path"),
                                round_id,
                                None,
                                "l3_assertion",
                            )

        raw_threads = round_item.get("thread_ids")
        if isinstance(raw_threads, list):
            round_thread_ids[round_id] = [
                item for item in raw_threads if isinstance(item, str) and item
            ]
        else:
            round_thread_ids[round_id] = []

    def _round_key(round_id: str) -> tuple[int, Any]:
        if round_id in old_round_ids:
            return (0, old_round_ids.index(round_id))
        if round_id in audit_round_ids:
            return (1, audit_round_ids.index(round_id))
        return (2, round_id)

    evidence: dict[str, dict[str, Any]] = {}
    for path in sorted(set(evidence_rounds) | set(evidence_claims) | set(evidence_via)):
        evidence[path] = {
            "round_ids": sorted(set(evidence_rounds.get(path, [])), key=_round_key),
            "claim_ids": [
                claim_id
                for claim_id in claim_order
                if claim_id in set(evidence_claims.get(path, []))
            ],
            "via": sorted(evidence_via.get(path, set())),
        }

    index.update(
        {
            "audit_round_ids": audit_round_ids,
            "claim_order": claim_order,
            "claim_thread": claim_thread,
            "thread_order": thread_order,
            "round_claim_ids": round_claim_ids,
            "round_claim_types": round_claim_types,
            "round_thread_ids": round_thread_ids,
            "claim_paths": claim_paths,
            "evidence": evidence,
        }
    )
    return index


# ---------------------------------------------------------------------------
# Round/source derivation and state
# ---------------------------------------------------------------------------


def _derive_round_inputs(
    previous_audit: Any,
    previous_round_ids: Any,
    current_round_ids: Any,
    previous_round_sources: Any,
    current_round_sources: Any,
) -> dict[str, Any]:
    audit = previous_audit if isinstance(previous_audit, Mapping) else None
    audit_available = audit is not None and isinstance(audit.get("rounds"), list)
    envelope = (
        audit.get("envelope")
        if audit is not None and isinstance(audit.get("envelope"), Mapping)
        else {}
    )
    inconsistencies: list[str] = []

    audit_round_ids: list[str] = []
    malformed_rounds = False
    duplicate_rounds = False
    if audit_available:
        for item in audit["rounds"]:
            if not isinstance(item, Mapping):
                malformed_rounds = True
                continue
            raw_id = item.get("id")
            if not isinstance(raw_id, str) or not raw_id:
                malformed_rounds = True
                continue
            if raw_id in audit_round_ids:
                duplicate_rounds = True
                continue
            audit_round_ids.append(raw_id)
        if malformed_rounds:
            inconsistencies.append("prior audit rounds contain malformed entries")
        if duplicate_rounds:
            inconsistencies.append("prior audit contains duplicate round ids")

    env_ids: list[str] | None = None
    raw_env_ids = envelope.get("round_ids")
    if isinstance(raw_env_ids, list):
        if all(isinstance(item, str) and item for item in raw_env_ids):
            env_ids = list(raw_env_ids)
        else:
            inconsistencies.append("prior audit envelope.round_ids is malformed")
    elif raw_env_ids is not None:
        inconsistencies.append("prior audit envelope.round_ids is not a list")

    if previous_round_sources is not None:
        prev_sources = _coerce_round_sources(
            previous_round_sources, "previous_round_sources"
        )
    else:
        raw_sources: Any = None
        if audit is not None:
            if isinstance(audit.get("round_sources"), (list, Mapping)):
                raw_sources = audit.get("round_sources")
            elif isinstance(envelope.get("round_sources"), (list, Mapping)):
                raw_sources = envelope.get("round_sources")
        prev_sources = (
            _coerce_round_sources(raw_sources, "previous audit round_sources")
            if raw_sources is not None
            else None
        )

    explicit_prev = _coerce_round_ids(previous_round_ids, "previous_round_ids")
    if explicit_prev is not None:
        prev_ids = explicit_prev
    elif env_ids is not None:
        prev_ids = list(env_ids)
    elif audit_available:
        prev_ids = list(audit_round_ids)
    elif prev_sources is not None:
        prev_ids = list(prev_sources)
    else:
        prev_ids = []

    if (
        explicit_prev is not None
        and audit_available
        and explicit_prev != audit_round_ids
    ):
        inconsistencies.append(
            "previous_round_ids differ from the prior audit's round ids"
        )
    if env_ids is not None and audit_available and env_ids != audit_round_ids:
        inconsistencies.append(
            "prior audit envelope.round_ids differ from its rounds"
        )

    explicit_curr = _coerce_round_ids(current_round_ids, "current_round_ids")
    explicit_curr_sources = (
        _coerce_round_sources(current_round_sources, "current_round_sources")
        if current_round_sources is not None
        else None
    )
    if explicit_curr is not None:
        curr_ids = explicit_curr
    elif explicit_curr_sources is not None:
        curr_ids = list(explicit_curr_sources)
    else:
        curr_ids = list(prev_ids)

    if explicit_curr_sources is not None:
        curr_sources = explicit_curr_sources
    elif prev_sources is not None:
        curr_sources = {
            round_id: list(prev_sources[round_id])
            for round_id in prev_ids
            if round_id in prev_sources
        }
    else:
        curr_sources = None

    return {
        "audit_available": audit_available,
        "audit_round_ids": audit_round_ids,
        "prev_ids": prev_ids,
        "curr_ids": curr_ids,
        "prev_sources": prev_sources,
        "curr_sources": curr_sources,
        "inconsistencies": inconsistencies,
    }


def _round_state(
    prev_ids: Sequence[str],
    curr_ids: Sequence[str],
    inconsistencies: Sequence[str],
) -> dict[str, Any]:
    prev_set = set(prev_ids)
    curr_set = set(curr_ids)
    prefix_preserved = (
        len(curr_ids) >= len(prev_ids) and list(curr_ids[: len(prev_ids)]) == list(prev_ids)
    )
    removed = [round_id for round_id in prev_ids if round_id not in curr_set]
    if prefix_preserved:
        new = list(curr_ids[len(prev_ids) :])
    else:
        new = [round_id for round_id in curr_ids if round_id not in prev_set]
    overlap = [round_id for round_id in new if round_id in prev_set]
    duplicates = len(prev_ids) != len(prev_set) or len(curr_ids) != len(curr_set)
    timeline_changed = (
        not prefix_preserved
        or bool(removed)
        or bool(overlap)
        or duplicates
        or bool(inconsistencies)
    )
    return {
        "prefix_preserved": prefix_preserved,
        "removed_round_ids": removed,
        "new_round_ids": new,
        "overlap_new_round_ids": overlap,
        "duplicate_round_ids": duplicates,
        "timeline_changed": timeline_changed,
    }


def _source_changes(
    old_round_ids: Sequence[str],
    prev_sources: Mapping[str, list[str]] | None,
    curr_sources: Mapping[str, list[str]] | None,
) -> dict[str, dict[str, list[str] | None]]:
    changes: dict[str, dict[str, list[str] | None]] = {}
    for round_id in old_round_ids:
        prev_paths = (
            list(prev_sources[round_id])
            if prev_sources is not None and round_id in prev_sources
            else None
        )
        curr_paths = (
            list(curr_sources[round_id])
            if curr_sources is not None and round_id in curr_sources
            else None
        )
        if prev_paths is None and curr_paths is None:
            continue
        if prev_paths is not None and curr_paths is not None and prev_paths == curr_paths:
            continue
        changes[round_id] = {"previous": prev_paths, "current": curr_paths}
    return changes


# ---------------------------------------------------------------------------
# Path roles and classification
# ---------------------------------------------------------------------------


def _path_roles(
    path: str,
    old_round_ids: Sequence[str],
    new_round_ids: Sequence[str],
    prev_sources: Mapping[str, list[str]] | None,
    curr_sources: Mapping[str, list[str]] | None,
    evidence: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    old_source_rounds: list[str] = []
    for round_id in old_round_ids:
        sources: list[str] = []
        if prev_sources is not None and round_id in prev_sources:
            sources.extend(prev_sources[round_id])
        if curr_sources is not None and round_id in curr_sources:
            sources.extend(curr_sources[round_id])
        if any(_covered_by(path, source) for source in sources):
            old_source_rounds.append(round_id)

    new_source_rounds: list[str] = []
    for round_id in new_round_ids:
        sources = (
            curr_sources.get(round_id, []) if curr_sources is not None else []
        )
        if any(_covered_by(path, source) for source in sources):
            new_source_rounds.append(round_id)

    old_id_set = set(old_round_ids)
    evidence_entry = evidence.get(path)
    evidence_round_ids: list[str] = []
    evidence_claim_ids: list[str] = []
    evidence_via: list[str] = []
    if evidence_entry is not None:
        evidence_round_ids = [
            round_id
            for round_id in evidence_entry.get("round_ids", [])
            if round_id in old_id_set
        ]
        evidence_claim_ids = list(evidence_entry.get("claim_ids", []))
        evidence_via = list(evidence_entry.get("via", []))
    return {
        "old_source_round_ids": old_source_rounds,
        "new_source_round_ids": new_source_rounds,
        "evidence_round_ids": evidence_round_ids,
        "evidence_claim_ids": evidence_claim_ids,
        "evidence_via": evidence_via,
    }


def _base_role(
    path: str, change: str, roles: Mapping[str, Any]
) -> dict[str, Any]:
    old_source = roles["old_source_round_ids"]
    evidence_rounds = roles["evidence_round_ids"]
    evidence_claims = roles["evidence_claim_ids"]
    new_source = roles["new_source_round_ids"]
    is_docs = _is_documentation(path)
    is_research = _is_research(path)
    tags: list[str] = []

    if old_source:
        reason = REASON_ROUND_SOURCE
        old_impact = True
        tags.append(REASON_ROUND_SOURCE)
        if evidence_rounds or evidence_claims:
            tags.append(REASON_EVIDENCE)
    elif evidence_rounds or evidence_claims:
        reason = REASON_EVIDENCE
        old_impact = True
        tags.append(REASON_EVIDENCE)
    elif change == "added" and new_source:
        reason = REASON_ROUND_SOURCE
        old_impact = False
        tags.append(REASON_ROUND_SOURCE)
    elif is_docs and change == "modified" and new_source:
        # A doc declared as source of a new round is relevant to that new
        # round, but it does not make the prior audit stale.
        reason = REASON_ROUND_SOURCE
        old_impact = False
        tags.append(REASON_ROUND_SOURCE)
    elif is_docs:
        reason = REASON_DOCUMENTATION
        old_impact = False
        tags.append(REASON_DOCUMENTATION)
    else:
        reason = REASON_RESEARCH if is_research else REASON_UNKNOWN
        old_impact = True
        tags.append(reason)

    return {
        "reason": reason,
        "reasons": list(_unique(tags)),
        "old_audit_impact": old_impact,
        "is_docs": is_docs,
    }


def _pair_renames(
    removed: Sequence[str],
    added: Sequence[str],
    previous_files: Mapping[str, str],
    current_files: Mapping[str, str],
) -> list[tuple[str, str, str]]:
    removed_by_sha: dict[str, list[str]] = {}
    added_by_sha: dict[str, list[str]] = {}
    for path in removed:
        removed_by_sha.setdefault(previous_files[path], []).append(path)
    for path in added:
        added_by_sha.setdefault(current_files[path], []).append(path)
    pairs: list[tuple[str, str, str]] = []
    for digest in sorted(set(removed_by_sha) & set(added_by_sha)):
        removed_group = sorted(removed_by_sha[digest])
        added_group = sorted(added_by_sha[digest])
        candidates: list[tuple[float, str, str]] = []
        for removed_path in removed_group:
            for added_path in added_group:
                removed_name = removed_path.rsplit("/", 1)[-1]
                added_name = added_path.rsplit("/", 1)[-1]
                score = (
                    2.0
                    * difflib.SequenceMatcher(
                        None, removed_name, added_name
                    ).ratio()
                    + difflib.SequenceMatcher(
                        None, removed_path, added_path
                    ).ratio()
                )
                candidates.append((-score, removed_path, added_path))
        candidates.sort()
        used_removed: set[str] = set()
        used_added: set[str] = set()
        for _, removed_path, added_path in candidates:
            if removed_path in used_removed or added_path in used_added:
                continue
            used_removed.add(removed_path)
            used_added.add(added_path)
            pairs.append((removed_path, added_path, digest))
    pairs.sort(key=lambda item: item[0])
    return pairs


# ---------------------------------------------------------------------------
# Main API
# ---------------------------------------------------------------------------


def analyze_change_impact(
    previous_files: Any,
    current_files: Any,
    previous_audit: Any = None,
    *,
    previous_round_ids: Any = None,
    current_round_ids: Any = None,
    previous_round_sources: Any = None,
    current_round_sources: Any = None,
    goals_changed: bool = False,
    force: bool = False,
    strict: bool = False,
    old_snapshot_root: str | Path | None = None,
    project_root: str | Path | None = None,
) -> dict[str, Any]:
    """Classify snapshot changes and recommend reuse, incremental or full audit.

    See the module docstring for the full contract.  Inputs are never mutated;
    no files are written.  The optional ``old_snapshot_root`` / ``project_root``
    are only read to verify line-ending-only changes.
    """

    prev_files = _coerce_file_map(previous_files, "previous_files")
    curr_files = _coerce_file_map(current_files, "current_files")
    if curr_files is None:
        raise ImpactError("current_files is required")
    old_root = _optional_root(old_snapshot_root, "old_snapshot_root")
    new_root = _optional_root(project_root, "project_root")

    derived = _derive_round_inputs(
        previous_audit,
        previous_round_ids,
        current_round_ids,
        previous_round_sources,
        current_round_sources,
    )
    old_round_ids: list[str] = derived["prev_ids"]
    curr_round_ids: list[str] = derived["curr_ids"]
    prev_sources = derived["prev_sources"]
    curr_sources = derived["curr_sources"]
    inconsistencies: list[str] = derived["inconsistencies"]
    audit_available: bool = derived["audit_available"]

    state = _round_state(old_round_ids, curr_round_ids, inconsistencies)
    new_round_ids: list[str] = state["new_round_ids"]
    removed_round_ids: list[str] = state["removed_round_ids"]
    timeline_changed: bool = state["timeline_changed"]
    prefix_preserved: bool = state["prefix_preserved"]

    source_changes = _source_changes(old_round_ids, prev_sources, curr_sources)
    mapping_changed = bool(source_changes)

    index = _prior_index(previous_audit, old_round_ids)
    claim_order: list[str] = index["claim_order"]
    claim_thread: dict[str, str] = index["claim_thread"]
    round_claim_ids: dict[str, list[str]] = index["round_claim_ids"]
    round_claim_types: dict[str, dict[str, str]] = index["round_claim_types"]
    round_thread_ids: dict[str, list[str]] = index["round_thread_ids"]
    evidence: dict[str, dict[str, Any]] = index["evidence"]

    thread_order: list[str] = list(index["thread_order"])
    for round_id in _unique(list(old_round_ids) + list(index["audit_round_ids"])):
        for thread_id in round_thread_ids.get(round_id, []):
            if thread_id not in thread_order:
                thread_order.append(thread_id)
    for claim_id in claim_order:
        thread_id = claim_thread.get(claim_id, "")
        if thread_id and thread_id not in thread_order:
            thread_order.append(thread_id)

    # ------------------------------------------------------------------
    # Manifest diff
    # ------------------------------------------------------------------
    if prev_files is None:
        added: list[str] = []
        modified: list[str] = []
        removed: list[str] = []
    else:
        added = sorted(path for path in curr_files if path not in prev_files)
        removed = sorted(path for path in prev_files if path not in curr_files)
        modified = sorted(
            path
            for path in curr_files
            if path in prev_files and prev_files[path] != curr_files[path]
        )
    changed = sorted(set(added) | set(modified) | set(removed))

    # ------------------------------------------------------------------
    # Per-path classification
    # ------------------------------------------------------------------
    entries: dict[str, dict[str, Any]] = {}
    for path in changed:
        if path in added:
            change = "added"
        elif path in removed:
            change = "removed"
        else:
            change = "modified"
        old_sha = prev_files.get(path) if prev_files is not None else None
        new_sha = curr_files.get(path) if path in curr_files else None
        roles = _path_roles(
            path,
            old_round_ids,
            new_round_ids,
            prev_sources,
            curr_sources,
            evidence,
        )
        base = _base_role(path, change, roles)
        entry: dict[str, Any] = {
            "path": path,
            "change": change,
            "old_sha256": old_sha,
            "new_sha256": new_sha,
            "reason": base["reason"],
            "reasons": list(base["reasons"]),
            "underlying_reason": None,
            "underlying_reasons": [],
            "relevant": base["reason"] != REASON_DOCUMENTATION,
            "ignored": base["reason"] == REASON_DOCUMENTATION,
            "old_audit_impact": base["old_audit_impact"],
            "old_source_round_ids": list(roles["old_source_round_ids"]),
            "evidence_round_ids": list(roles["evidence_round_ids"]),
            "evidence_claim_ids": list(roles["evidence_claim_ids"]),
            "evidence_via": list(roles["evidence_via"]),
            "direct_claim_ids": list(roles["evidence_claim_ids"]),
            "new_round_ids": list(roles["new_source_round_ids"]),
            "affected_round_ids": [],
            "claim_ids": [],
            "thread_ids": [],
            "content_check": None,
            "rename": None,
            "detail": "",
        }
        if change == "modified":
            if old_sha is None or new_sha is None:
                check = {
                    "status": "unavailable",
                    "detail": "manifest digest is missing for the modified path",
                }
            else:
                check = _line_ending_check(
                    path, old_sha, new_sha, old_root, new_root
                )
            entry["content_check"] = check
            if check["status"] == "line_endings_only":
                entry["underlying_reason"] = base["reason"]
                entry["underlying_reasons"] = list(base["reasons"])
                entry["reason"] = REASON_LINE_ENDINGS
                entry["reasons"] = list(
                    _unique(list(base["reasons"]) + [REASON_LINE_ENDINGS])
                )
                entry["relevant"] = False
                entry["ignored"] = True
                entry["old_audit_impact"] = False
        entries[path] = entry

    # ------------------------------------------------------------------
    # Same-content renames
    # ------------------------------------------------------------------
    rename_pairs = _pair_renames(removed, added, prev_files or {}, curr_files)
    pair_meta: list[dict[str, Any]] = []
    for removed_path, added_path, digest in rename_pairs:
        old_entry = entries[removed_path]
        new_entry = entries[added_path]
        old_base_reasons = list(old_entry["reasons"])
        new_base_reasons = list(new_entry["reasons"])
        pair_ignored = old_entry["ignored"] and new_entry["ignored"]
        pair_old_impact = (
            old_entry["old_audit_impact"] or new_entry["old_audit_impact"]
        )
        pair_relevant = not pair_ignored
        monitored = bool(
            old_entry["old_source_round_ids"]
            or old_entry["evidence_round_ids"]
            or old_entry["evidence_claim_ids"]
            or new_entry["old_source_round_ids"]
            or new_entry["evidence_round_ids"]
            or new_entry["evidence_claim_ids"]
        )
        if pair_ignored:
            note = (
                "Same-content rename of documentation/metadata; ignored for "
                "audit purposes; prior audit paths and labels are not rewritten."
            )
        elif monitored:
            note = (
                "Same-content rename of monitored material (prior round source "
                "or cited evidence); prior audit paths and labels are not "
                "rewritten, so a full re-audit is required."
            )
        elif pair_old_impact:
            note = (
                "Same-content rename of unmapped research or unknown material; "
                "conservatively requires a full re-audit; prior audit paths and "
                "labels are not rewritten."
            )
        else:
            note = (
                "Same-content rename of new-round material; prior rounds remain "
                "reusable and an incremental audit is eligible."
            )
        pair_new_rounds = _ordered_subset(
            set(old_entry["new_round_ids"]) | set(new_entry["new_round_ids"]),
            curr_round_ids,
        )
        meta = {
            "removed_path": removed_path,
            "added_path": added_path,
            "sha256": digest,
            "relevant": pair_relevant,
            "ignored": pair_ignored,
            "old_audit_impact": pair_old_impact if pair_relevant else False,
            "monitored": monitored,
            "new_round_ids": pair_new_rounds,
            "underlying_reasons": list(
                _unique(old_base_reasons + new_base_reasons)
            ),
            "note": note,
        }
        rename_meta = {
            "removed_path": removed_path,
            "added_path": added_path,
            "sha256": digest,
            "relevant": pair_relevant,
            "ignored": pair_ignored,
            "old_audit_impact": pair_old_impact if pair_relevant else False,
            "monitored": monitored,
            "new_round_ids": pair_new_rounds,
            "note": note,
        }
        for entry, own_reasons, other_reasons in (
            (old_entry, old_base_reasons, new_base_reasons),
            (new_entry, new_base_reasons, old_base_reasons),
        ):
            entry["underlying_reason"] = entry["reason"]
            entry["underlying_reasons"] = list(own_reasons)
            entry["reason"] = REASON_RENAME
            entry["reasons"] = list(
                _unique([REASON_RENAME] + list(own_reasons) + list(other_reasons))
            )
            entry["relevant"] = pair_relevant
            entry["ignored"] = pair_ignored
            entry["old_audit_impact"] = pair_old_impact if pair_relevant else False
            entry["rename"] = rename_meta
        pair_meta.append(meta)

    # ------------------------------------------------------------------
    # Per-entry affected prior rounds/claims/threads
    # ------------------------------------------------------------------
    for entry in entries.values():
        if not entry["relevant"]:
            entry["affected_round_ids"] = []
            entry["claim_ids"] = []
            entry["thread_ids"] = []
            continue
        role_rounds = set(entry["old_source_round_ids"]) | set(
            entry["evidence_round_ids"]
        )
        affected_rounds = _ordered_subset(role_rounds, old_round_ids)
        direct_claims = list(entry["evidence_claim_ids"])
        touched: list[str] = []
        for round_id in affected_rounds:
            touched.extend(round_claim_ids.get(round_id, []))
        claims = _ordered_subset(set(touched) | set(direct_claims), claim_order)
        threads: list[str] = []
        for round_id in affected_rounds:
            threads.extend(round_thread_ids.get(round_id, []))
        for claim_id in claims:
            thread_id = claim_thread.get(claim_id, "")
            if thread_id:
                threads.append(thread_id)
        entry["affected_round_ids"] = affected_rounds
        entry["claim_ids"] = claims
        entry["thread_ids"] = _ordered_subset(set(threads), thread_order)

    # ------------------------------------------------------------------
    # Global affected mapping
    # ------------------------------------------------------------------
    affected_round_set: set[str] = set()
    for entry in entries.values():
        if entry["relevant"]:
            affected_round_set.update(entry["affected_round_ids"])
    affected_round_set.update(source_changes)
    if timeline_changed:
        affected_round_set.update(old_round_ids)
    affected_round_ids = _ordered_subset(affected_round_set, old_round_ids)

    affected_claim_set: set[str] = set()
    for round_id in affected_round_ids:
        affected_claim_set.update(round_claim_ids.get(round_id, []))
    for entry in entries.values():
        if entry["relevant"]:
            affected_claim_set.update(entry["direct_claim_ids"])
    affected_claim_ids = _ordered_subset(affected_claim_set, claim_order)

    affected_thread_set: set[str] = set()
    for round_id in affected_round_ids:
        affected_thread_set.update(round_thread_ids.get(round_id, []))
    for claim_id in affected_claim_ids:
        thread_id = claim_thread.get(claim_id, "")
        if thread_id:
            affected_thread_set.add(thread_id)
    affected_thread_ids = _ordered_subset(affected_thread_set, thread_order)

    # Ordered entries for mapping/report.
    ignored_entries = [entries[path] for path in changed if entries[path]["ignored"]]
    relevant_entries = [entries[path] for path in changed if entries[path]["relevant"]]
    old_impact_entries = [
        entry for entry in relevant_entries if entry["old_audit_impact"]
    ]
    new_round_entries = [
        entry
        for entry in relevant_entries
        if entry["new_round_ids"] and not entry["old_audit_impact"]
    ]

    round_mapping: dict[str, dict[str, Any]] = {}
    for round_id in affected_round_ids:
        paths: set[str] = set()
        reasons: list[str] = []
        for entry in relevant_entries:
            if round_id not in entry["affected_round_ids"]:
                continue
            paths.add(entry["path"])
            for tag in entry["reasons"]:
                if tag in (
                    REASON_ROUND_SOURCE,
                    REASON_EVIDENCE,
                    REASON_RESEARCH,
                    REASON_UNKNOWN,
                    REASON_RENAME,
                ) and tag not in reasons:
                    reasons.append(tag)
        mapping = source_changes.get(round_id)
        if mapping:
            previous_paths = mapping["previous"] or []
            current_paths = mapping["current"] or []
            paths.update(set(previous_paths) ^ set(current_paths))
            if "round_sources_changed" not in reasons:
                reasons.append("round_sources_changed")
        if timeline_changed and "round_timeline_changed" not in reasons:
            reasons.append("round_timeline_changed")
        if round_id in removed_round_ids and "round_removed" not in reasons:
            reasons.append("round_removed")
        round_mapping[round_id] = {
            "round_id": round_id,
            "paths": sorted(paths),
            "claim_ids": list(round_claim_ids.get(round_id, [])),
            "thread_ids": list(round_thread_ids.get(round_id, [])),
            "reasons": reasons,
            "source_mapping_changes": (
                {
                    "previous": mapping["previous"],
                    "current": mapping["current"],
                }
                if mapping
                else None
            ),
            "removed": round_id in removed_round_ids,
        }

    changed_set = set(changed)
    claim_mapping: dict[str, dict[str, Any]] = {}
    for claim_id in affected_claim_ids:
        rounds = [
            round_id
            for round_id in affected_round_ids
            if claim_id in round_claim_ids.get(round_id, [])
        ]
        direct_paths = sorted(
            path
            for path in index["claim_paths"].get(claim_id, set())
            if path in changed_set
        )
        paths: set[str] = set(direct_paths)
        reasons: list[str] = []
        for round_id in rounds:
            paths.update(round_mapping[round_id]["paths"])
            for tag in round_mapping[round_id]["reasons"]:
                if tag not in reasons:
                    reasons.append(tag)
        if direct_paths and "claim_evidence_changed" not in reasons:
            reasons.append("claim_evidence_changed")
        recorded_changes: list[dict[str, str]] = []
        change_types: list[str] = []
        for round_id in rounds:
            change_type = round_claim_types.get(round_id, {}).get(claim_id)
            if change_type:
                recorded_changes.append(
                    {"round_id": round_id, "change": change_type}
                )
                if change_type not in change_types:
                    change_types.append(change_type)
        thread_id = claim_thread.get(claim_id, "")
        claim_mapping[claim_id] = {
            "claim_id": claim_id,
            "thread_id": thread_id,
            "thread_ids": [thread_id] if thread_id else [],
            "round_ids": rounds,
            "paths": sorted(paths),
            "direct_evidence_paths": direct_paths,
            "reasons": reasons,
            "via": (["affected_round"] if rounds else [])
            + (["claim_evidence"] if direct_paths else []),
            "recorded_changes": recorded_changes,
            "change_types": change_types,
        }

    renamed_files: list[dict[str, Any]] = []
    for meta in pair_meta:
        old_entry = entries[meta["removed_path"]]
        new_entry = entries[meta["added_path"]]
        if meta["relevant"]:
            agg_rounds: list[str] = []
            agg_claims: list[str] = []
            agg_threads: list[str] = []
            for entry in (old_entry, new_entry):
                if not entry["relevant"]:
                    continue
                agg_rounds.extend(entry["affected_round_ids"])
                agg_claims.extend(entry["claim_ids"])
                agg_threads.extend(entry["thread_ids"])
            agg_rounds = _ordered_subset(set(agg_rounds), old_round_ids)
            for round_id in agg_rounds:
                agg_claims.extend(round_claim_ids.get(round_id, []))
                agg_threads.extend(round_thread_ids.get(round_id, []))
            agg_claims = _ordered_subset(set(agg_claims), claim_order)
            for claim_id in agg_claims:
                thread_id = claim_thread.get(claim_id, "")
                if thread_id:
                    agg_threads.append(thread_id)
            agg_threads = _ordered_subset(set(agg_threads), thread_order)
        else:
            agg_rounds = []
            agg_claims = []
            agg_threads = []
        renamed_files.append(
            {
                "removed_path": meta["removed_path"],
                "added_path": meta["added_path"],
                "sha256": meta["sha256"],
                "relevant": meta["relevant"],
                "ignored": meta["ignored"],
                "old_audit_impact": meta["old_audit_impact"],
                "monitored": meta["monitored"],
                "new_round_ids": list(meta["new_round_ids"]),
                "affected_round_ids": agg_rounds,
                "affected_claim_ids": agg_claims,
                "affected_thread_ids": agg_threads,
                "underlying_reasons": list(meta["underlying_reasons"]),
                "note": meta["note"],
            }
        )

    # ------------------------------------------------------------------
    # Detail strings
    # ------------------------------------------------------------------
    for entry in entries.values():
        path = entry["path"]
        change = entry["change"]
        if entry["reason"] == REASON_LINE_ENDINGS:
            detail = (
                f"{path} {change}: hash-verified line-ending-only change; "
                f"ignored (underlying: {entry['underlying_reason']})."
            )
        elif entry["reason"] == REASON_RENAME and entry["rename"] is not None:
            detail = entry["rename"]["note"]
        elif entry["reason"] == REASON_DOCUMENTATION:
            detail = (
                f"{path} {change}: recognized documentation/metadata and not a "
                "prior round source or cited evidence; ignored."
            )
        elif entry["reason"] == REASON_ROUND_SOURCE:
            if entry["old_source_round_ids"]:
                ids = ", ".join(entry["old_source_round_ids"])
                detail = (
                    f"{path} {change}: under prior round source(s) {ids}; "
                    f"affects prior round(s) {ids}."
                )
            else:
                ids = ", ".join(entry["new_round_ids"]) or "(none)"
                detail = (
                    f"{path} {change}: source material for new round(s) {ids}; "
                    "no prior audited round or evidence is affected."
                )
        elif entry["reason"] == REASON_EVIDENCE:
            round_ids = ", ".join(entry["evidence_round_ids"]) or "(none)"
            claim_ids = ", ".join(entry["evidence_claim_ids"]) or "(none)"
            detail = (
                f"{path} {change}: cited evidence for prior round(s) "
                f"{round_ids} and claim(s) {claim_ids}; affects prior round(s) "
                f"{round_ids}."
            )
        elif entry["reason"] == REASON_RESEARCH:
            detail = (
                f"{path} {change}: unmapped research material; conservatively "
                "treated as relevant to prior audit reuse"
            )
            if entry["new_round_ids"]:
                detail += (
                    " (also source material for new round(s) "
                    + ", ".join(entry["new_round_ids"])
                    + ")"
                )
            detail += "."
        else:
            detail = (
                f"{path} {change}: unmapped file type; conservatively treated as "
                "relevant material."
            )
        check = entry.get("content_check")
        if (
            change == "modified"
            and entry["relevant"]
            and entry["reason"] != REASON_LINE_ENDINGS
            and isinstance(check, dict)
            and check.get("status") in ("unavailable", "not_text")
        ):
            detail += f" Content check: {check['detail']}."
        entry["detail"] = detail

    # ------------------------------------------------------------------
    # Triggers and decision
    # ------------------------------------------------------------------
    flags = {
        "force": bool(force),
        "strict": bool(strict),
        "goals_changed": bool(goals_changed),
    }
    triggers: list[str] = []

    def add_trigger(code: str) -> None:
        if code not in triggers:
            triggers.append(code)

    if flags["force"]:
        add_trigger("force_requested")
    if flags["strict"]:
        add_trigger("strict_mode")
    if flags["goals_changed"]:
        add_trigger("goals_changed")
    if previous_audit is None:
        add_trigger("no_previous_audit")
    elif not audit_available:
        add_trigger("previous_audit_unavailable")
    if prev_files is None:
        add_trigger("baseline_manifest_unavailable")
    if timeline_changed:
        add_trigger("round_timeline_changed")
    if mapping_changed:
        add_trigger("round_sources_changed")
    if new_round_ids and not old_round_ids:
        add_trigger("no_previous_rounds")

    for entry in old_impact_entries:
        if entry["old_source_round_ids"]:
            add_trigger("old_round_source_changed")
        if entry["evidence_round_ids"] or entry["direct_claim_ids"]:
            add_trigger("old_evidence_changed")
        for tag in entry["reasons"]:
            if tag == REASON_RENAME:
                add_trigger("rename_same_content_changed")
            elif tag == REASON_RESEARCH:
                add_trigger("research_material_changed")
            elif tag == REASON_UNKNOWN:
                add_trigger("unknown_material_changed")
        check = entry.get("content_check")
        if isinstance(check, dict) and check.get("status") in (
            "unavailable",
            "not_text",
        ):
            add_trigger("content_unverified")

    trigger_priority = [
        "force_requested",
        "strict_mode",
        "goals_changed",
        "no_previous_audit",
        "previous_audit_unavailable",
        "baseline_manifest_unavailable",
        "round_timeline_changed",
        "round_sources_changed",
        "no_previous_rounds",
        "old_evidence_changed",
        "old_round_source_changed",
        "rename_same_content_changed",
        "research_material_changed",
        "unknown_material_changed",
        "content_unverified",
    ]
    ordered_triggers = [code for code in trigger_priority if code in triggers]

    full_required = bool(
        flags["force"]
        or flags["strict"]
        or flags["goals_changed"]
        or previous_audit is None
        or not audit_available
        or prev_files is None
        or timeline_changed
        or mapping_changed
        or old_impact_entries
        or (new_round_ids and not old_round_ids)
    )

    if full_required:
        mode = MODE_FULL
    elif new_round_ids:
        mode = MODE_INCREMENTAL
    else:
        mode = MODE_REUSE

    reason_codes: list[str] = []
    if mode == MODE_FULL:
        decision_reason = ordered_triggers[0] if ordered_triggers else "full_reaudit_required"
        reason_codes = ["full_reaudit_required"] + list(ordered_triggers)
    elif mode == MODE_INCREMENTAL:
        decision_reason = "new_rounds"
        reason_codes = ["incremental_eligible", "new_rounds"]
        if new_round_entries:
            reason_codes.append("new_round_source_material")
        line_ignored = [entry for entry in ignored_entries if entry["reason"] == REASON_LINE_ENDINGS]
        doc_ignored = [entry for entry in ignored_entries if entry["reason"] != REASON_LINE_ENDINGS]
        if line_ignored:
            reason_codes.append("line_endings_only")
        if doc_ignored:
            reason_codes.append("documentation_only")
    else:
        if not changed:
            decision_reason = "no_change"
            reason_codes = ["no_change"]
        else:
            line_ignored = [
                entry for entry in ignored_entries if entry["reason"] == REASON_LINE_ENDINGS
            ]
            doc_ignored = [
                entry for entry in ignored_entries if entry["reason"] != REASON_LINE_ENDINGS
            ]
            reason_codes = ["reuse_ignorable_changes"]
            if line_ignored:
                reason_codes.append("line_endings_only")
            if doc_ignored:
                reason_codes.append("documentation_only")
            if line_ignored and doc_ignored:
                decision_reason = "ignorable_changes_only"
            elif line_ignored:
                decision_reason = "line_endings_only"
            elif doc_ignored:
                decision_reason = "documentation_only"
            else:
                decision_reason = "ignorable_changes_only"

    reaudit_required = mode == MODE_FULL
    model_call_required = mode in (MODE_FULL, MODE_INCREMENTAL)
    incremental_eligible = mode == MODE_INCREMENTAL
    reuse_allowed = mode == MODE_REUSE

    if mode == MODE_FULL:
        reused_round_ids: list[str] = []
        reaudited_round_ids = list(curr_round_ids)
    elif mode == MODE_INCREMENTAL:
        reused_round_ids = list(old_round_ids)
        reaudited_round_ids = list(new_round_ids)
    else:
        reused_round_ids = list(old_round_ids)
        reaudited_round_ids = []

    # ------------------------------------------------------------------
    # Human-readable phrases, summary, disclosure, reasons
    # ------------------------------------------------------------------
    trigger_phrases = {
        "force_requested": "force was requested",
        "strict_mode": "strict mode disables reuse and incremental audits",
        "goals_changed": "research goals changed since the prior audit",
        "no_previous_audit": "no prior audit is available",
        "previous_audit_unavailable": "the prior audit record is unavailable or malformed",
        "baseline_manifest_unavailable": "the prior snapshot manifest is unavailable",
        "round_timeline_changed": "prior round ids are not an unchanged prefix of current rounds",
        "round_sources_changed": "prior round source mappings changed",
        "no_previous_rounds": "new rounds were added but no prior audited rounds are available to reuse",
        "old_evidence_changed": "cited prior evidence changed",
        "old_round_source_changed": "files under prior round sources changed",
        "rename_same_content_changed": "monitored or research material was renamed with identical content",
        "research_material_changed": "unmapped research material changed",
        "unknown_material_changed": "unmapped material of unknown type changed",
        "content_unverified": "modified files could not be verified against the old snapshot",
    }

    def _fmt_entries(items: Sequence[Mapping[str, Any]], limit: int) -> str:
        parts = [
            f"{item['path']} ({item['change']}; {item['reason']})"
            for item in items[:limit]
        ]
        text = "; ".join(parts)
        if len(items) > limit:
            text += f"; ... and {len(items) - limit} more"
        return text

    summary: list[str] = []
    disclosure: list[str] = []
    reasons: list[str] = []

    if mode == MODE_FULL:
        headline = (
            "Full re-audit required: "
            + "; ".join(trigger_phrases[code] for code in ordered_triggers)
            + "."
            if ordered_triggers
            else "Full re-audit required."
        )
        summary.append(headline)
        if old_impact_entries:
            summary.append(
                f"Relevant changes ({len(old_impact_entries)}): "
                + _fmt_entries(old_impact_entries, _SUMMARY_PATH_LIMIT)
                + "."
            )
        if affected_round_ids or affected_claim_ids:
            summary.append(
                "Affected prior round(s): "
                + (", ".join(affected_round_ids) or "none")
                + "; affected prior claim(s): "
                + (", ".join(affected_claim_ids) or "none")
                + "."
            )
        if ignored_entries:
            summary.append(
                f"Ignored changes ({len(ignored_entries)}): "
                + _fmt_entries(ignored_entries, _SUMMARY_PATH_LIMIT)
                + "."
            )
        summary.append(
            "Disclosure: prior audit paths and labels are not rewritten; a full "
            "re-audit is required."
        )
        disclosure.append(
            "Prior audit paths and labels were not rewritten or relabelled; a "
            "full re-audit is required."
        )
        if ignored_entries:
            disclosure.append(
                "Ignored changes (not the cause of the re-audit): "
                + _fmt_entries(ignored_entries, _SUMMARY_PATH_LIMIT)
                + "."
            )
        if affected_round_ids or affected_claim_ids:
            disclosure.append(
                "Affected prior round(s): "
                + (", ".join(affected_round_ids) or "none")
                + "; affected prior claim(s): "
                + (", ".join(affected_claim_ids) or "none")
                + "."
            )
        for code in ordered_triggers:
            reasons.append(trigger_phrases[code].capitalize() + ".")
        if not ordered_triggers:
            reasons.append("A full re-audit is required.")
    elif mode == MODE_INCREMENTAL:
        old_text = ", ".join(old_round_ids)
        new_text = ", ".join(new_round_ids)
        summary.append(
            f"Incremental audit eligible: new round(s) {new_text} can be audited "
            f"while prior round(s) {old_text} are reused unchanged."
        )
        if new_round_entries:
            summary.append(
                f"New-round material ({len(new_round_entries)}): "
                + _fmt_entries(new_round_entries, _SUMMARY_PATH_LIMIT)
                + "."
            )
        if ignored_entries:
            summary.append(
                f"Ignored changes ({len(ignored_entries)}): "
                + _fmt_entries(ignored_entries, _SUMMARY_PATH_LIMIT)
                + "."
            )
        summary.append(
            f"Disclosure: prior round ids and labels are reused unchanged; only "
            f"new round(s) {new_text} are audited."
        )
        disclosure.append(
            f"Prior round ids and labels are reused unchanged for round(s) "
            f"{old_text}; only new round(s) {new_text} are audited."
        )
        disclosure.append(
            "Prior round source mappings for reused rounds are unchanged and no "
            "relevant prior evidence or round-source change was found."
        )
        if ignored_entries:
            disclosure.append(
                "Ignored changes were disclosed and are not treated as relevant "
                "to the prior or new audit: "
                + _fmt_entries(ignored_entries, _SUMMARY_PATH_LIMIT)
                + "."
            )
        reasons.append(
            f"New round(s) {new_text} were appended while prior round ids "
            f"{old_text} and their source mappings remain unchanged."
        )
        reasons.append(
            "No prior round source, cited evidence or unmapped research material "
            "was found relevant to prior audit reuse."
        )
    else:
        if not changed:
            summary.append(
                "Reused the prior audit without a model call: no snapshot, round "
                "or round-source changes."
            )
        else:
            summary.append(
                "Reused the prior audit without a model call: only ignorable "
                f"changes were found ({len(ignored_entries)}: "
                + _fmt_entries(ignored_entries, _SUMMARY_PATH_LIMIT)
                + ")."
            )
        summary.append(
            "Disclosure: prior round ids and labels are preserved unchanged; "
            "ignored changes are not treated as audit-relevant."
        )
        disclosure.append(
            "Prior round ids and labels were reused unchanged; no model call was "
            "required."
        )
        if ignored_entries:
            disclosure.append(
                "Ignored changes were disclosed and are not treated as relevant: "
                + _fmt_entries(ignored_entries, _SUMMARY_PATH_LIMIT)
                + "."
            )
        disclosure.append(
            "Prior round source mappings are unchanged; affected prior rounds: "
            "none; affected prior claims: none."
        )
        if not changed:
            reasons.append("No files, rounds or round sources changed.")
        else:
            reasons.append(
                "Only ignorable documentation/metadata or line-ending-only "
                "changes were found; no prior round source, source mapping or "
                "cited evidence content is affected."
            )

    for entry in ignored_entries[:_REASON_PATH_LIMIT]:
        reasons.append(entry["detail"])
    if len(ignored_entries) > _REASON_PATH_LIMIT:
        reasons.append(
            f"... and {len(ignored_entries) - _REASON_PATH_LIMIT} more ignored "
            "change(s) not listed here."
        )
    if mode == MODE_FULL:
        for entry in old_impact_entries[:_REASON_PATH_LIMIT]:
            reasons.append(entry["detail"])
        if len(old_impact_entries) > _REASON_PATH_LIMIT:
            reasons.append(
                f"... and {len(old_impact_entries) - _REASON_PATH_LIMIT} more "
                "relevant change(s) not listed here."
            )
    for entry in new_round_entries[:_REASON_PATH_LIMIT]:
        reasons.append(entry["detail"])
    if len(new_round_entries) > _REASON_PATH_LIMIT:
        reasons.append(
            f"... and {len(new_round_entries) - _REASON_PATH_LIMIT} more "
            "new-round material change(s) not listed here."
        )
    for round_id in old_round_ids:
        if round_id not in source_changes:
            continue
        mapping = source_changes[round_id]
        reasons.append(
            f"Round {round_id} source mapping changed: previous "
            f"{mapping['previous']!r} -> current {mapping['current']!r}."
        )
    if timeline_changed:
        reasons.append(
            f"Round timeline changed: previous={list(old_round_ids)!r}, "
            f"current={list(curr_round_ids)!r}, prefix_preserved="
            f"{prefix_preserved}, removed={list(removed_round_ids)!r}, "
            f"new={list(new_round_ids)!r}."
        )
    for note in inconsistencies:
        reasons.append(f"Prior audit consistency note: {note}.")
    if affected_round_ids or affected_claim_ids or affected_thread_ids:
        reasons.append(
            "Affected prior round(s): "
            + (", ".join(affected_round_ids) or "none")
            + "; affected prior claim(s): "
            + (", ".join(affected_claim_ids) or "none")
            + "; affected prior thread(s): "
            + (", ".join(affected_thread_ids) or "none")
            + "."
        )

    if mode == MODE_REUSE:
        if not changed:
            model_call_reason = (
                "No model call required: no snapshot, round or round-source "
                "changes; the prior audit is reused."
            )
        else:
            model_call_reason = (
                "No model call required: only ignorable changes were found ("
                + _fmt_entries(ignored_entries, _SUMMARY_PATH_LIMIT)
                + "); the prior audit is reused with disclosure."
            )
    elif mode == MODE_INCREMENTAL:
        model_call_reason = (
            "Model call required: incremental audit of new round(s) "
            + ", ".join(new_round_ids)
            + "; prior round(s) "
            + ", ".join(old_round_ids)
            + " are reused unchanged."
        )
    else:
        model_call_reason = (
            "Model call required: full re-audit because "
            + "; ".join(trigger_phrases[code] for code in ordered_triggers)
            + "."
            if ordered_triggers
            else "Model call required: full re-audit."
        )

    # ------------------------------------------------------------------
    # Assemble JSON-safe result
    # ------------------------------------------------------------------
    old_audit_relevant_files = sorted(
        entry["path"] for entry in old_impact_entries
    )
    result = {
        "impact_version": IMPACT_VERSION,
        "mode": mode,
        "recommendation": mode,
        "decision_reason": decision_reason,
        "reason_codes": list(reason_codes),
        "reasons": list(reasons),
        "summary": list(summary),
        "disclosure": list(disclosure),
        "model_call_required": bool(model_call_required),
        "model_call_reason": model_call_reason,
        "reaudit_required": bool(reaudit_required),
        "full_audit_required": bool(reaudit_required),
        "audit_required": bool(model_call_required),
        "incremental_eligible": bool(incremental_eligible),
        "reuse_allowed": bool(reuse_allowed),
        "reused_round_ids": list(reused_round_ids),
        "reaudited_round_ids": list(reaudited_round_ids),
        "new_round_ids": list(new_round_ids),
        "removed_round_ids": list(removed_round_ids),
        "affected_round_ids": list(affected_round_ids),
        "affected_claim_ids": list(affected_claim_ids),
        "affected_thread_ids": list(affected_thread_ids),
        "changed_files": list(changed),
        "added_files": list(added),
        "modified_files": list(modified),
        "removed_files": list(removed),
        "changed_files_known": prev_files is not None,
        "ignored_files": sorted(entry["path"] for entry in ignored_entries),
        "relevant_files": sorted(entry["path"] for entry in relevant_entries),
        "old_audit_relevant_files": old_audit_relevant_files,
        "ignored_changes": [dict(entry) for entry in ignored_entries],
        "relevant_changes": [dict(entry) for entry in relevant_entries],
        "new_round_changes": [dict(entry) for entry in new_round_entries],
        "classifications": [dict(entries[path]) for path in changed],
        "renamed_files": list(renamed_files),
        "affected_claim_mapping": dict(claim_mapping),
        "affected_round_mapping": dict(round_mapping),
        "rounds": {
            "previous_round_ids": list(old_round_ids),
            "current_round_ids": list(curr_round_ids),
            "new_round_ids": list(new_round_ids),
            "removed_round_ids": list(removed_round_ids),
            "prefix_preserved": bool(prefix_preserved),
            "previous_audit_round_ids": list(index["audit_round_ids"]),
            "timeline_changed": bool(timeline_changed),
            "old_sources_unchanged": not mapping_changed,
            "source_mapping_changes": {
                round_id: {
                    "previous": source_changes[round_id]["previous"],
                    "current": source_changes[round_id]["current"],
                }
                for round_id in old_round_ids
                if round_id in source_changes
            },
            "inconsistencies": list(inconsistencies),
        },
        "flags": flags,
        "checks": {
            "previous_manifest_available": prev_files is not None,
            "previous_audit_available": bool(audit_available),
            "old_snapshot_root_available": bool(
                old_root is not None and old_root.is_dir()
            ),
            "project_root_available": bool(
                new_root is not None and new_root.is_dir()
            ),
            "content_checked_files": sorted(
                path
                for path, entry in entries.items()
                if isinstance(entry.get("content_check"), dict)
                and entry["content_check"].get("status")
                in ("line_endings_only", "content_changed")
            ),
            "line_endings_only_files": sorted(
                path
                for path, entry in entries.items()
                if entry["reason"] == REASON_LINE_ENDINGS
            ),
            "content_unverified_relevant_files": sorted(
                path
                for path, entry in entries.items()
                if entry["change"] == "modified"
                and entry["relevant"]
                and entry["reason"] != REASON_LINE_ENDINGS
                and isinstance(entry.get("content_check"), dict)
                and entry["content_check"].get("status")
                in ("unavailable", "not_text")
            ),
            "non_text_modified_files": sorted(
                path
                for path, entry in entries.items()
                if entry["change"] == "modified"
                and isinstance(entry.get("content_check"), dict)
                and entry["content_check"].get("status") == "not_text"
            ),
        },
    }
    return result


#: Alias for callers that prefer a classification-oriented name.
classify_change_impact = analyze_change_impact
