"""Material scope policy: separate candidate research material from copied files.

A snapshot has two layers of scope:

* The **candidate** set is what :func:`roundweft.safety.scan_scope` and
  :func:`roundweft.pack.pack_project` would copy with the full profile.  It is
  the project tree after include/exclude rules, the structural defaults, and
  the default sensitive-file protection have been applied.
* The **selected** set is what is actually hashed, copied and handed to an
  audit agent.  Under the ``research`` profile only research material within
  the per-file and total budget limits is selected.  Every other candidate is
  **index-only**: its path, size, category, reason and ``mtime_ns`` are
  recorded in ``material_scope.indexed_files`` (for the researcher's
  traceability) but its contents are never read, hashed or copied.

Profiles
--------

``full``
    Select every candidate.  This is the default for :func:`scan_scope` and
    preserves the pre-0.0.10 pack scope exactly.  Explicit ``max_file_bytes``
    or ``budget_bytes`` values still limit selection if supplied.
``research``
    Select research records, code/config/notebooks, result tables and small
    figures/documents.  Bulk/raw data, archives, media, binaries and
    unclassified files are index-only, as are files over the per-file limit or
    the remaining budget.  Defaults: :data:`RESEARCH_MAX_FILE_BYTES` (25 MiB) per
    file and :data:`RESEARCH_BUDGET_BYTES` (256 MiB) in total.  Files that are
    explicitly included or required are selected regardless of category,
    per-file limit and budget; sensitive/excluded files are never re-admitted.
``auto``
    Choose ``full`` when the candidate set is at most
    :data:`AUTO_FULL_MAX_FILES` files and :data:`AUTO_FULL_MAX_BYTES` bytes,
    otherwise choose ``research``.

Classification uses paths and extensions only.  No file content is opened to
classify material, which is what makes it safe to classify index-only files
without reading them.
"""

from __future__ import annotations

import stat as stat_module
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from .safety import matches_any

MATERIAL_SCOPE_VERSION = "1.0"

#: Supported material profiles, in documentation order.
PROFILES: tuple[str, ...] = ("full", "research", "auto")

#: Profile used when callers do not ask for one.
DEFAULT_PROFILE = "full"

#: Research profile default per-file limit (25 MiB).
RESEARCH_MAX_FILE_BYTES = 25 * 1024 * 1024

#: Research profile default total selection budget (256 MiB).
RESEARCH_BUDGET_BYTES = 256 * 1024 * 1024

#: ``auto`` selects ``full`` when there are at most this many candidate files.
AUTO_FULL_MAX_FILES = 2000

#: ``auto`` selects ``full`` when the candidates total at most this many bytes
#: (256 MiB).  This is deliberately independent of the research budget so the
#: decision only depends on the project's candidate material.
AUTO_FULL_MAX_BYTES = 256 * 1024 * 1024

#: Categories copied by the research profile when within the limits.
RESEARCH_INCLUDED_CATEGORIES: tuple[str, ...] = (
    "research_record",
    "code",
    "config",
    "result_table",
    "figure",
)

#: Categories that are always index-only under the research profile.
RESEARCH_INDEX_ONLY_CATEGORIES: tuple[str, ...] = (
    "archive",
    "media",
    "raw",
    "binary",
    "unknown",
)

ALL_CATEGORIES: tuple[str, ...] = (
    RESEARCH_INCLUDED_CATEGORIES + RESEARCH_INDEX_ONLY_CATEGORIES
)

#: Human-readable explanation recorded for required selections.
REQUIRED_REASON = (
    "required_paths: files equal to or under a required path are always "
    "selected, even in the research profile; required selections are exempt "
    "from the per-file limit and budget, but sensitive and excluded files "
    "are still never selected"
)

_RECORD_EXTENSIONS = frozenset(
    {
        "md",
        "markdown",
        "mdx",
        "rst",
        "txt",
        "tex",
        "latex",
        "bib",
        "sty",
        "cls",
        "doc",
        "docx",
        "odt",
        "rtf",
        "pdf",
        "epub",
        "ppt",
        "pptx",
        "key",
        "pages",
        "html",
        "htm",
        "xhtml",
    }
)

_CODE_EXTENSIONS = frozenset(
    {
        "py",
        "pyw",
        "pyi",
        "pyx",
        "ipynb",
        "qmd",
        "rmd",
        "r",
        "do",
        "ado",
        "jl",
        "m",
        "sql",
        "sh",
        "bash",
        "zsh",
        "ps1",
        "bat",
        "cmd",
        "js",
        "jsx",
        "mjs",
        "cjs",
        "ts",
        "tsx",
        "java",
        "kt",
        "kts",
        "c",
        "h",
        "cc",
        "cpp",
        "cxx",
        "hpp",
        "hh",
        "cs",
        "go",
        "rs",
        "rb",
        "php",
        "pl",
        "pm",
        "lua",
        "swift",
        "scala",
        "sas",
        "sps",
        "f",
        "f90",
        "f95",
        "for",
        "stan",
        "vue",
        "svelte",
    }
)

_CONFIG_EXTENSIONS = frozenset(
    {
        "yaml",
        "yml",
        "json",
        "jsonc",
        "json5",
        "toml",
        "ini",
        "cfg",
        "conf",
        "properties",
        "xml",
        "plist",
        "rproj",
        "sln",
        "csproj",
        "vcxproj",
        "gradle",
        "lock",
        "mod",
        "sum",
        "cmake",
        "mk",
        "mak",
        "dockerignore",
        "gitignore",
        "gitattributes",
        "editorconfig",
    }
)

_RESULT_TABLE_EXTENSIONS = frozenset(
    {
        "csv",
        "tsv",
        "tab",
        "xlsx",
        "xlsm",
        "xls",
        "ods",
        "parquet",
        "feather",
        "arrow",
        "dta",
        "sav",
        "por",
        "rds",
        "rdata",
        "rda",
        "jsonl",
        "ndjson",
        "sas7bdat",
        "xpt",
        "orc",
        "avro",
    }
)

_FIGURE_EXTENSIONS = frozenset(
    {
        "png",
        "jpg",
        "jpeg",
        "gif",
        "svg",
        "tif",
        "tiff",
        "webp",
        "bmp",
        "eps",
        "ps",
        "emf",
        "wmf",
    }
)

_ARCHIVE_EXTENSIONS = frozenset(
    {
        "zip",
        "tar",
        "gz",
        "tgz",
        "bz2",
        "tbz",
        "tbz2",
        "xz",
        "txz",
        "7z",
        "rar",
        "zst",
        "lz4",
        "cab",
        "iso",
        "whl",
        "egg",
    }
)

_MEDIA_EXTENSIONS = frozenset(
    {
        "mp4",
        "m4v",
        "mov",
        "avi",
        "mkv",
        "webm",
        "wmv",
        "flv",
        "mpg",
        "mpeg",
        "mp3",
        "wav",
        "flac",
        "aac",
        "ogg",
        "oga",
        "m4a",
        "wma",
        "opus",
        "aiff",
        "aif",
        "mid",
        "midi",
    }
)

_RAW_EXTENSIONS = frozenset(
    {
        "bin",
        "dat",
        "raw",
        "h5",
        "hdf5",
        "he5",
        "nc",
        "nc4",
        "npy",
        "npz",
        "pkl",
        "pickle",
        "joblib",
        "pt",
        "pth",
        "ckpt",
        "safetensors",
        "onnx",
        "model",
        "weights",
        "db",
        "sqlite",
        "sqlite3",
        "mdb",
        "accdb",
        "mat",
        "fits",
        "fit",
        "fst",
        "pbf",
        "osm",
        "las",
        "laz",
        "shp",
        "shx",
        "dbf",
        "gpkg",
        "dcm",
        "nii",
        "pcd",
        "ply",
        "stl",
    }
)

_BINARY_EXTENSIONS = frozenset(
    {
        "exe",
        "dll",
        "so",
        "dylib",
        "o",
        "obj",
        "a",
        "lib",
        "class",
        "jar",
        "war",
        "ear",
        "wasm",
        "pyd",
        "msi",
        "dmg",
        "pkg",
        "apk",
        "ipa",
        "deb",
        "rpm",
        "appimage",
        "sys",
        "com",
        "elf",
    }
)

_CONFIG_BASENAMES = frozenset(
    {
        "makefile",
        "gnumakefile",
        "dockerfile",
        "containerfile",
        "justfile",
        "rakefile",
        "gemfile",
        "pipfile",
        "pyproject.toml",
        "poetry.lock",
        "package.json",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "cargo.toml",
        "cargo.lock",
        "go.mod",
        "go.sum",
        "cmakelists.txt",
        "setup.cfg",
        "environment.yml",
        "environment.yaml",
        "requirements.txt",
        "constraints.txt",
        ".gitignore",
        ".gitattributes",
        ".gitmodules",
        ".dockerignore",
        ".editorconfig",
        ".flake8",
        ".pylintrc",
        ".prettierrc",
        ".python-version",
        ".nvmrc",
        ".coveragerc",
        ".babelrc",
        ".npmrc",
        ".yarnrc",
        ".tool-versions",
    }
)

_RECORD_BASENAMES = frozenset(
    {
        "readme",
        "readme.txt",
        "license",
        "licence",
        "license.txt",
        "licence.txt",
        "copying",
        "copying.txt",
        "notice",
        "notice.txt",
        "authors",
        "contributors",
        "changelog",
        "changes",
        "contributing",
        "code_of_conduct",
    }
)


class MaterialScopeError(ValueError):
    """Raised when material-scope options, candidates or required paths are invalid."""


# ---------------------------------------------------------------------------
# Classification


def classify_material(relative: str) -> str:
    """Return the research-material category for a forward-slash relative path.

    Only the file name and extension are inspected; no file content is read.
    The result is always one of :data:`ALL_CATEGORIES`.
    """
    name = str(relative).replace("\\", "/").rsplit("/", 1)[-1].strip().casefold()
    if not name:
        return "unknown"
    if (
        name in _CONFIG_BASENAMES
        or (name.startswith("requirements") and name.endswith(".txt"))
        or (name.startswith("constraints") and name.endswith(".txt"))
        or name.startswith("dockerfile")
        or name.startswith("makefile")
    ):
        return "config"
    if name in _RECORD_BASENAMES:
        return "research_record"
    suffix = PurePosixPath(name).suffix
    extension = suffix[1:] if suffix.startswith(".") else suffix
    if extension in _RECORD_EXTENSIONS:
        return "research_record"
    if extension in _CODE_EXTENSIONS:
        return "code"
    if extension in _CONFIG_EXTENSIONS:
        return "config"
    if extension in _RESULT_TABLE_EXTENSIONS:
        return "result_table"
    if extension in _FIGURE_EXTENSIONS:
        return "figure"
    if extension in _ARCHIVE_EXTENSIONS:
        return "archive"
    if extension in _MEDIA_EXTENSIONS:
        return "media"
    if extension in _RAW_EXTENSIONS:
        return "raw"
    if extension in _BINARY_EXTENSIONS:
        return "binary"
    return "unknown"


# ---------------------------------------------------------------------------
# Option validation and normalisation


def normalize_profile(profile: str | None) -> str:
    """Validate a material profile; ``None`` means :data:`DEFAULT_PROFILE`."""
    if profile is None:
        return DEFAULT_PROFILE
    if not isinstance(profile, str):
        raise MaterialScopeError(
            "profile must be one of "
            + ", ".join(repr(name) for name in PROFILES)
            + f"; got {profile!r}"
        )
    normalized = profile.strip().lower()
    if normalized not in PROFILES:
        raise MaterialScopeError(
            "profile must be one of "
            + ", ".join(repr(name) for name in PROFILES)
            + f"; got {profile!r}"
        )
    return normalized


def validate_limits(
    max_file_bytes: int | None = None,
    budget_bytes: int | None = None,
) -> tuple[int | None, int | None]:
    """Validate material limits and return them unchanged.

    ``None`` means "not supplied".  Supplied values must be positive integers
    (booleans are rejected).  Both values are read as ``int`` at call time, so
    module constants can be overridden for a single run.
    """

    def check(value: Any, name: str) -> int | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise MaterialScopeError(f"{name} must be a positive integer or None")
        if value <= 0:
            raise MaterialScopeError(f"{name} must be a positive integer or None")
        return value

    return check(max_file_bytes, "max_file_bytes"), check(budget_bytes, "budget_bytes")


def normalize_required_paths(
    project_root: str | Path, required_paths: Sequence[str] | None = ()
) -> list[str]:
    """Normalise required project paths to sorted, project-relative POSIX paths.

    A required path may name a file or a directory (any candidate equal to or
    under it is required).  ``"."`` requires the whole project.  Absolute
    paths are accepted only when they resolve inside the project root; paths
    outside the root are rejected so a monitor configuration mistake cannot
    silently point at unrelated files.  No path is read or stat-ed here.
    """
    if required_paths is None:
        return []
    if isinstance(required_paths, (str, bytes)):
        raise MaterialScopeError(
            "required_paths must be a sequence of paths, not a single string"
        )
    try:
        items = list(required_paths)
    except TypeError as error:
        raise MaterialScopeError(
            "required_paths must be a sequence of paths"
        ) from error
    root = Path(project_root).resolve()
    normalized: list[str] = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise MaterialScopeError("required_paths entries must be non-empty strings")
        text = item.strip().replace("\\", "/")
        try:
            candidate = Path(text)
            if not candidate.is_absolute():
                candidate = root / candidate
            resolved = candidate.resolve()
        except (OSError, ValueError) as error:
            raise MaterialScopeError(
                f"required path is not a usable project path: {item!r}"
            ) from error
        try:
            relative = resolved.relative_to(root).as_posix()
        except ValueError as error:
            raise MaterialScopeError(
                f"required path is outside the project root: {item!r}"
            ) from error
        normalized.append(relative or ".")
    return sorted(dict.fromkeys(normalized))


def _normalize_candidate(relative: str) -> str:
    if not isinstance(relative, str):
        raise MaterialScopeError("candidate paths must be strings")
    text = relative.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if not text or text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        raise MaterialScopeError(
            f"candidate path must be a safe project-relative path: {relative!r}"
        )
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or ".." in parts:
        raise MaterialScopeError(
            f"candidate path must be a safe project-relative path: {relative!r}"
        )
    return "/".join(parts)


def _normalize_include(include: Sequence[str] | None) -> list[str]:
    if include is None:
        return []
    if isinstance(include, (str, bytes)):
        raise MaterialScopeError(
            "include must be a sequence of glob patterns, not a single string"
        )
    try:
        items = list(include)
    except TypeError as error:
        raise MaterialScopeError(
            "include must be a sequence of glob patterns"
        ) from error
    normalized: list[str] = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise MaterialScopeError("include entries must be non-empty strings")
        normalized.append(item)
    return normalized


def _required_match(relative: str, required: Sequence[str]) -> bool:
    for prefix in required:
        if prefix == "." or relative == prefix or relative.startswith(prefix + "/"):
            return True
    return False


# ---------------------------------------------------------------------------
# Selection


def select_material(
    project_root: str | Path,
    candidates: Sequence[str],
    *,
    include: Sequence[str] = (),
    profile: str | None = DEFAULT_PROFILE,
    max_file_bytes: int | None = None,
    budget_bytes: int | None = None,
    required_paths: Sequence[str] = (),
) -> tuple[list[str], dict[str, Any]]:
    """Split candidates into selected files and index-only metadata.

    ``candidates`` are project-relative paths that already survived the
    include/exclude rules and sensitive-file protection.  This function never
    re-admits an excluded or sensitive file: overrides only apply to the
    candidates it is given.

    Returns ``(selected_files, material_scope)`` where ``selected_files`` is
    sorted and ``material_scope`` is the JSON-safe summary written to
    ``pack.json`` and returned by :func:`roundweft.safety.scan_scope`.

    Candidate and selected totals are computed from ``lstat`` metadata only;
    index-only files are never opened.  Required matches (``required_paths``)
    and explicit-include matches are selected ahead of category, per-file and
    budget rules and do not consume the research budget.
    """
    root = Path(project_root).resolve()
    if not root.is_dir():
        raise MaterialScopeError(f"project root is not a directory: {project_root}")
    requested_profile = normalize_profile(profile)
    provided_max, provided_budget = validate_limits(max_file_bytes, budget_bytes)
    include_patterns = _normalize_include(include)
    required = normalize_required_paths(root, required_paths)

    normalized_candidates: list[str] = []
    for candidate in candidates:
        normalized_candidates.append(_normalize_candidate(candidate))
    candidate_paths = sorted(dict.fromkeys(normalized_candidates))

    sizes: dict[str, int] = {}
    mtimes: dict[str, int] = {}
    for relative in candidate_paths:
        path = root / relative
        try:
            info = path.lstat()
        except OSError as error:
            raise MaterialScopeError(
                f"could not stat candidate {relative}: {error.strerror or error}"
            ) from error
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            raise MaterialScopeError(
                f"candidate is not a regular file: {relative}"
            )
        sizes[relative] = int(info.st_size)
        mtimes[relative] = int(info.st_mtime_ns)

    candidate_count = len(candidate_paths)
    candidate_bytes = sum(sizes.values())

    auto_max_files = AUTO_FULL_MAX_FILES
    auto_max_bytes = AUTO_FULL_MAX_BYTES
    if requested_profile == "auto":
        over_files = candidate_count > auto_max_files
        over_bytes = candidate_bytes > auto_max_bytes
        if not over_files and not over_bytes:
            profile_used = "full"
            reason = (
                f"auto selected 'full': {candidate_count} candidate file(s) and "
                f"{candidate_bytes} candidate byte(s) are within the auto "
                f"thresholds ({auto_max_files} files, {auto_max_bytes} bytes)"
            )
        else:
            profile_used = "research"
            conditions: list[str] = []
            if over_files:
                conditions.append(
                    f"{candidate_count} candidate file(s) exceed the auto "
                    f"threshold of {auto_max_files}"
                )
            if over_bytes:
                conditions.append(
                    f"{candidate_bytes} candidate byte(s) exceed the auto "
                    f"threshold of {auto_max_bytes}"
                )
            reason = (
                "auto selected 'research': "
                + " and ".join(conditions)
                + "; only research material is copied and the rest is index-only"
            )
    else:
        profile_used = requested_profile
        if profile_used == "research":
            reason = (
                "profile 'research' requested: research material is selected "
                "within the per-file and budget limits; remaining candidates "
                "are index-only"
            )
        else:
            reason = "profile 'full' requested: all candidate files are selected"

    if profile_used == "research":
        effective_max = (
            provided_max if provided_max is not None else RESEARCH_MAX_FILE_BYTES
        )
        effective_budget = (
            provided_budget if provided_budget is not None else RESEARCH_BUDGET_BYTES
        )
    else:
        effective_max = provided_max
        effective_budget = provided_budget
    if profile_used == "full" and (
        effective_max is not None or effective_budget is not None
    ):
        reason += "; explicit per-file/budget limits apply"

    categories = {relative: classify_material(relative) for relative in candidate_paths}
    required_set = {
        relative
        for relative in candidate_paths
        if _required_match(relative, required)
    }
    forced_set = (
        {
            relative
            for relative in candidate_paths
            if matches_any(relative, include_patterns)
        }
        if include_patterns
        else set()
    )

    selected: list[str] = []
    indexed: list[dict[str, Any]] = []
    budget_used = 0
    remaining = effective_budget
    included_categories = set(RESEARCH_INCLUDED_CATEGORIES)

    for relative in candidate_paths:
        size = sizes[relative]
        category = categories[relative]
        exempt = relative in required_set or relative in forced_set
        if exempt:
            selected.append(relative)
            continue
        if profile_used == "research" and category not in included_categories:
            indexed.append(
                {
                    "path": relative,
                    "size": size,
                    "category": category,
                    "reason": (
                        f"category_index_only: category '{category}' is "
                        "index-only in the research profile"
                    ),
                    "mtime_ns": mtimes[relative],
                }
            )
            continue
        if effective_max is not None and size > effective_max:
            indexed.append(
                {
                    "path": relative,
                    "size": size,
                    "category": category,
                    "reason": (
                        f"per_file_limit: size {size} bytes exceeds the "
                        f"{effective_max}-byte per-file limit"
                    ),
                    "mtime_ns": mtimes[relative],
                }
            )
            continue
        if effective_budget is not None and remaining is not None and size > remaining:
            indexed.append(
                {
                    "path": relative,
                    "size": size,
                    "category": category,
                    "reason": (
                        f"budget_limit: size {size} bytes does not fit the "
                        f"remaining {remaining}-byte budget (used "
                        f"{budget_used} bytes)"
                    ),
                    "mtime_ns": mtimes[relative],
                }
            )
            continue
        selected.append(relative)
        budget_used += size
        if remaining is not None:
            remaining -= size

    selected_set = set(selected)
    required_files = sorted(required_set & selected_set)
    forced_files = sorted(forced_set & selected_set)
    required_bytes = sum(sizes[relative] for relative in required_files)
    forced_bytes = sum(sizes[relative] for relative in forced_files)
    selected_bytes = sum(sizes[relative] for relative in selected)
    indexed_bytes = sum(item["size"] for item in indexed)

    category_counts: dict[str, dict[str, int]] = {}
    for category in ALL_CATEGORIES:
        category_counts[category] = {
            "candidate_files": 0,
            "candidate_bytes": 0,
            "selected_files": 0,
            "selected_bytes": 0,
            "indexed_count": 0,
            "indexed_bytes": 0,
        }
    for relative in candidate_paths:
        entry = category_counts[categories[relative]]
        entry["candidate_files"] += 1
        entry["candidate_bytes"] += sizes[relative]
    for relative in selected:
        entry = category_counts[categories[relative]]
        entry["selected_files"] += 1
        entry["selected_bytes"] += sizes[relative]
    for item in indexed:
        entry = category_counts[item["category"]]
        entry["indexed_count"] += 1
        entry["indexed_bytes"] += item["size"]

    notes = [
        "Material scope separates candidate material from what is copied: only "
        "selected files are hashed, copied, and visible to the audit agent.",
        "Indexed-only files are metadata entries only (path, size, category, "
        "reason, mtime_ns); their contents are never read, hashed, or copied.",
    ]
    if forced_files:
        notes.append(
            f"Explicit include patterns force-selected {len(forced_files)} "
            f"file(s) ({forced_bytes} byte(s)) ahead of research rules; "
            "sensitive and excluded files are still never selected."
        )
    if required_files:
        notes.append(
            f"required_paths selected {len(required_files)} file(s) "
            f"({required_bytes} byte(s)) regardless of research category, "
            "per-file limit and budget; sensitive and excluded files are still "
            "never selected."
        )
    if indexed:
        notes.append(
            f"Indexed-only material: {len(indexed)} file(s), {indexed_bytes} "
            "byte(s) are recorded in material_scope.indexed_files and are not "
            "part of snapshot/files, the object store, or the agent handoff."
        )
    budget_exceeded = (
        effective_budget is not None and selected_bytes > effective_budget
    )
    if budget_exceeded:
        notes.append(
            f"Selected bytes ({selected_bytes}) exceed the {effective_budget}-byte "
            "budget because required and forced selections are exempt from the "
            "budget."
        )

    warnings: list[str] = []
    if indexed:
        warnings.append(
            f"material scope ({profile_used}): {len(indexed)} file(s), "
            f"{indexed_bytes} byte(s) are index-only; their contents were not "
            "copied, hashed, or exposed to the audit agent (see "
            "material_scope.indexed_files)"
        )

    material_scope: dict[str, Any] = {
        "version": MATERIAL_SCOPE_VERSION,
        "profile_requested": requested_profile,
        "profile_used": profile_used,
        "reason": reason,
        "candidate_files": candidate_count,
        "candidate_bytes": candidate_bytes,
        "selected_files": len(selected),
        "selected_bytes": selected_bytes,
        "indexed_count": len(indexed),
        # Additive alias used by monitor/insights consumers that name the
        # count after material_scope.indexed_files.
        "indexed_files_count": len(indexed),
        "indexed_bytes": indexed_bytes,
        "indexed_files": indexed,
        "forced_files": forced_files,
        "forced_count": len(forced_files),
        "forced_bytes": forced_bytes,
        "required_paths": required,
        "required_files": required_files,
        "required_count": len(required_files),
        "required_bytes": required_bytes,
        "required_reason": REQUIRED_REASON,
        "limits": {
            "max_file_bytes": effective_max,
            "budget_bytes": effective_budget,
            "auto_full_max_files": auto_max_files,
            "auto_full_max_bytes": auto_max_bytes,
        },
        "budget_used_bytes": budget_used,
        "budget_exceeded": budget_exceeded,
        "category_counts": category_counts,
        "handoff": {
            "agent_visible": "selected_files_only",
            "selected_files_in_snapshot": True,
            "indexed_files_in_snapshot": False,
            "indexed_files_visible_to_agent": False,
            "note": (
                "The audit agent can only read the selected files copied into "
                "snapshot/files; indexed-only files are researcher-side metadata "
                "and are never handed to the agent."
            ),
        },
        "notes": notes,
        "warnings": warnings,
    }
    return selected, material_scope
