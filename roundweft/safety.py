"""Default sensitive-file protection and project snapshot scope inspection.

Roundweft reads only names and paths here.  No file contents are opened or
scanned for secrets in this module: the defaults are conservative filename and
path globs, and the scope report is a preflight for the same inclusion rules
that :func:`roundweft.pack.pack_project` applies when it builds a snapshot.

The glob rules are deliberately small and explicit rather than relying on
platform-dependent ``pathlib`` matching:

* A pattern without ``/`` matches a file's basename at any depth, so ``.env``
  excludes ``.env``, ``notes/.env`` and ``a/b/.env`` alike.
* A pattern with ``/`` is matched from the project root, segment by segment.
  ``*``, ``?`` and ``[...]`` stay inside one segment; a ``**`` segment matches
  zero or more segments, so ``notes/**`` covers ``notes/a.md`` and
  ``notes/deep/a.md``, and ``**/.ssh/**`` covers ``.ssh/id_rsa`` at any depth.
* Patterns are normalised to forward slashes, so Windows-style ``notes\\**``
  and POSIX-style ``notes/**`` behave identically.

Default sensitive patterns match case-insensitively (``.ENV`` and
``Secrets.YAML`` are excluded on every platform).  User patterns keep the
case-sensitive behaviour of earlier Roundweft versions.
"""

from __future__ import annotations

import subprocess

from .boundaries import is_redirect

import fnmatch
import os
from collections.abc import Callable, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

SCOPE_VERSION = "0.1"

#: Structural defaults kept from earlier packs, plus nested equivalents so
#: submodule metadata, nested tool state and nested bytecode caches are not
#: packed either.  These stay case-sensitive; the sensitive defaults below are
#: case-insensitive.
BASE_EXCLUDES: tuple[str, ...] = (
    ".git/**",
    "**/.git/**",
    ".roundweft/**",
    "**/.roundweft/**",
    "__pycache__/**",
    "**/__pycache__/**",
    "*.pyc",
)

# Keep the new defaults identifiable when reading baselines from older builds.
CREDENTIAL_PATHS = (
    ".huggingface/**", "**/.huggingface/**", ".cache/huggingface/token",
    "**/.cache/huggingface/token", ".cache/huggingface/stored_tokens",
    "**/.cache/huggingface/stored_tokens", ".kaggle/**", "**/.kaggle/**",
    ".conda/**", "**/.conda/**", ".condarc", ".yarnrc", ".yarnrc.yml",
    ".vscode/settings.json", "**/.vscode/settings.json",
    "credentials", "credentials.txt", "credentials.yaml", "credentials.yml",
    "api_keys.txt", "api_key.txt", "api-keys.txt", "api-key.txt",
    "*service-account*.json", "*serviceaccount*.json", "*service_account*.json",
)

#: Conservative filename/path defaults that keep credentials and secret
#: material out of snapshots.  Basename patterns apply at any depth; directory
#: patterns are listed both root-anchored and ``**/``-anchored so nested
#: credential directories are covered too.
DEFAULT_SENSITIVE_EXCLUDES: tuple[str, ...] = (
    # Environment files and common credential/config files (any depth).
    *CREDENTIAL_PATHS,
    ".bash_history", ".zsh_history", ".python_history", ".Rhistory",
    ".lesshst", ".mysql_history", ".psql_history", ".gitconfig",
    ".bashrc", ".zshrc", ".profile", ".bash_profile",
    ".config/**", "**/.config/**", ".local/share/**", "**/.local/share/**",
    ".env",
    ".env.*",
    "*.env",
    ".envrc",
    ".env.local",
    ".netrc",
    ".git-credentials",
    ".npmrc",
    ".pypirc",
    ".pgpass",
    ".my.cnf",
    "credentials.json",
    "credential.json",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "secrets.toml",
    "secrets.ini",
    "service-account*.json",
    "client_secret*.json",
    "token.json",
    "tokens.json",
    "auth.json",
    # Private keys, certificates, password stores and SSH key pairs.
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "*.ppk",
    "*.kdbx",
    "id_rsa*",
    "id_ed25519*",
    "id_ecdsa*",
    "id_dsa*",
    # Credential and agent configuration directories, root and nested.
    ".ssh/**",
    "**/.ssh/**",
    ".aws/**",
    "**/.aws/**",
    ".gnupg/**",
    "**/.gnupg/**",
    ".kube/**",
    "**/.kube/**",
    ".docker/config.json",
    "**/.docker/config.json",
    ".config/gcloud/**",
    "**/.config/gcloud/**",
    ".azure/**",
    "**/.azure/**",
    ".claude/**",
    "**/.claude/**",
    ".codex/**",
    "**/.codex/**",
    ".gemini/**",
    "**/.gemini/**",
    # Common tooling caches and virtual environments (not research data).
    ".venv/**",
    "**/.venv/**",
    "venv/**",
    "**/venv/**",
    "node_modules/**",
    "**/node_modules/**",
    ".pytest_cache/**",
    "**/.pytest_cache/**",
    ".mypy_cache/**",
    "**/.mypy_cache/**",
    ".ipynb_checkpoints/**",
    "**/.ipynb_checkpoints/**",
)

#: Effective pack defaults: the structural defaults followed by the sensitive
#: defaults.  ``.env.example`` and similar templates are intentionally excluded
#: too; a safe default is preferable to shipping a misnamed real ``.env``.
DEFAULT_EXCLUDES: tuple[str, ...] = BASE_EXCLUDES + DEFAULT_SENSITIVE_EXCLUDES

#: Path/name hints that a file is sensitive research material.  These are
#: advisory only: matching files stay in the snapshot and are reported so the
#: researcher can review them before sharing or auditing.
ADVISORY_KEYWORDS: tuple[str, ...] = (
    "private",
    "confidential",
    "unpublished",
    "restricted",
    "participant",
    "interview",
    "transcript",
    "consent",
    "pii",
    "personal",
    "embargo",
    "internal",
    "保密",
    "内部",
    "未发表",
    "访谈",
    "受试者",
    "个人",
    "隐私",
)

_NOTES: tuple[str, ...] = (
    "Filename and path rules only; file contents are never read for secrets "
    "and no content scanning is performed.",
    "Advisory matches are warnings only; those files remain in the snapshot.",
    ".env.example and similar templates are excluded by the safe .env.* default.",
    "Default sensitive patterns match case-insensitively; user include/exclude "
    "patterns stay case-sensitive.",
)


class ScopeError(ValueError):
    """Raised when scope rules or the project root cannot be evaluated."""


# ---------------------------------------------------------------------------
# Glob matching


@lru_cache(maxsize=65536)
def _normalize_relative(relative: str) -> str:
    text = str(relative).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    text = text.lstrip("/")
    return "/".join(part for part in text.split("/") if part not in ("", "."))


@lru_cache(maxsize=8192)
def _normalize_pattern(pattern: str) -> str:
    text = str(pattern).strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    text = text.lstrip("/")
    if not text:
        return ""
    if text.endswith("/"):
        text += "**"
    return "/".join(
        part for part in text.split("/") if part not in ("", ".")
    )


def _match_segments(
    path_parts: tuple[str, ...],
    pattern_parts: tuple[str, ...],
    ignore_case: bool,
) -> bool:
    memo: dict[tuple[int, int], bool] = {}

    def visit(path_index: int, pattern_index: int) -> bool:
        key = (path_index, pattern_index)
        cached = memo.get(key)
        if cached is not None:
            return cached
        if pattern_index == len(pattern_parts):
            result = path_index == len(path_parts)
        elif pattern_parts[pattern_index] == "**":
            result = visit(path_index, pattern_index + 1) or (
                path_index < len(path_parts) and visit(path_index + 1, pattern_index)
            )
        elif path_index == len(path_parts):
            result = False
        else:
            segment = path_parts[path_index]
            pattern_segment = pattern_parts[pattern_index]
            if ignore_case:
                segment = segment.casefold()
                pattern_segment = pattern_segment.casefold()
            result = fnmatch.fnmatchcase(segment, pattern_segment) and visit(
                path_index + 1, pattern_index + 1
            )
        memo[key] = result
        return result

    return visit(0, 0)


_Matcher = Callable[[tuple[str, ...]], bool]


@lru_cache(maxsize=4096)
def _compile_pattern(pattern: str, ignore_case: bool) -> _Matcher:
    """Compile one glob into a fast matcher over normalised path segments.

    The general ``**`` recursion in :func:`_match_segments` remains the
    reference implementation; the common shapes (basename, exact segment
    count, trailing/leading/embedded ``**``) get direct loops to keep large
    scans fast.  All compiled matchers preserve the matching rules in the
    module docstring.
    """
    normalized = _normalize_pattern(pattern)
    if not normalized:
        return lambda path_parts: False
    parts = tuple(normalized.split("/"))
    if len(parts) == 1:
        if ignore_case:
            target = parts[0].casefold()

            def match_single(path_parts: tuple[str, ...], target: str = target) -> bool:
                return fnmatch.fnmatchcase(path_parts[-1].casefold(), target)

        else:

            def match_single(path_parts: tuple[str, ...], target: str = parts[0]) -> bool:
                return fnmatch.fnmatchcase(path_parts[-1], target)

        return match_single

    if "**" not in parts:
        if ignore_case:
            folded = tuple(part.casefold() for part in parts)

            def match_exact(path_parts: tuple[str, ...], folded: tuple[str, ...] = folded) -> bool:
                return len(path_parts) == len(folded) and all(
                    fnmatch.fnmatchcase(path_parts[index].casefold(), folded[index])
                    for index in range(len(folded))
                )

        else:

            def match_exact(path_parts: tuple[str, ...], parts: tuple[str, ...] = parts) -> bool:
                return len(path_parts) == len(parts) and all(
                    fnmatch.fnmatchcase(path_parts[index], parts[index])
                    for index in range(len(parts))
                )

        return match_exact

    if parts[-1] == "**" and "**" not in parts[:-1]:
        prefix = parts[:-1]
        if ignore_case:
            folded_prefix = tuple(part.casefold() for part in prefix)

            def match_prefix(
                path_parts: tuple[str, ...],
                folded_prefix: tuple[str, ...] = folded_prefix,
            ) -> bool:
                if len(path_parts) < len(folded_prefix):
                    return False
                return all(
                    fnmatch.fnmatchcase(
                        path_parts[index].casefold(), folded_prefix[index]
                    )
                    for index in range(len(folded_prefix))
                )

        else:

            def match_prefix(
                path_parts: tuple[str, ...], prefix: tuple[str, ...] = prefix
            ) -> bool:
                if len(path_parts) < len(prefix):
                    return False
                return all(
                    fnmatch.fnmatchcase(path_parts[index], prefix[index])
                    for index in range(len(prefix))
                )

        return match_prefix

    if parts[0] == "**" and "**" not in parts[1:]:
        suffix = parts[1:]
        if ignore_case:
            folded_suffix = tuple(part.casefold() for part in suffix)

            def match_suffix(
                path_parts: tuple[str, ...],
                folded_suffix: tuple[str, ...] = folded_suffix,
            ) -> bool:
                if len(path_parts) < len(folded_suffix):
                    return False
                offset = len(path_parts) - len(folded_suffix)
                return all(
                    fnmatch.fnmatchcase(
                        path_parts[offset + index].casefold(), folded_suffix[index]
                    )
                    for index in range(len(folded_suffix))
                )

        else:

            def match_suffix(
                path_parts: tuple[str, ...], suffix: tuple[str, ...] = suffix
            ) -> bool:
                if len(path_parts) < len(suffix):
                    return False
                offset = len(path_parts) - len(suffix)
                return all(
                    fnmatch.fnmatchcase(path_parts[offset + index], suffix[index])
                    for index in range(len(suffix))
                )

        return match_suffix

    if parts[0] == "**" and parts[-1] == "**" and "**" not in parts[1:-1]:
        middle = parts[1:-1]
        if not middle:
            return lambda path_parts: True
        if ignore_case:
            folded_middle = tuple(part.casefold() for part in middle)

            def match_middle(
                path_parts: tuple[str, ...],
                folded_middle: tuple[str, ...] = folded_middle,
            ) -> bool:
                span = len(folded_middle)
                for start in range(len(path_parts) - span + 1):
                    if all(
                        fnmatch.fnmatchcase(
                            path_parts[start + index].casefold(),
                            folded_middle[index],
                        )
                        for index in range(span)
                    ):
                        return True
                return False

        else:

            def match_middle(
                path_parts: tuple[str, ...], middle: tuple[str, ...] = middle
            ) -> bool:
                span = len(middle)
                for start in range(len(path_parts) - span + 1):
                    if all(
                        fnmatch.fnmatchcase(path_parts[start + index], middle[index])
                        for index in range(span)
                    ):
                        return True
                return False

        return match_middle

    if ignore_case:
        folded_parts = tuple(part.casefold() for part in parts)

        def match_generic(
            path_parts: tuple[str, ...], folded_parts: tuple[str, ...] = folded_parts
        ) -> bool:
            return _match_segments(path_parts, folded_parts, True)

    else:

        def match_generic(
            path_parts: tuple[str, ...], parts: tuple[str, ...] = parts
        ) -> bool:
            return _match_segments(path_parts, parts, False)

    return match_generic


@lru_cache(maxsize=512)
def _compile_patterns(
    patterns: tuple[str, ...], ignore_case: bool
) -> tuple[_Matcher, ...]:
    return tuple(_compile_pattern(pattern, ignore_case) for pattern in patterns)


def matches_pattern(relative: str, pattern: str, *, ignore_case: bool = False) -> bool:
    """Return whether a forward-slash relative path matches one glob pattern.

    See the module docstring for the exact rules.  Both paths and patterns are
    normalised, so POSIX and Windows separators are interchangeable.
    """
    path = _normalize_relative(relative)
    if not path or not _normalize_pattern(pattern):
        return False
    return _compile_pattern(pattern, ignore_case)(tuple(path.split("/")))


def matches_any(
    relative: str, patterns: Sequence[str], *, ignore_case: bool = False
) -> bool:
    """Return whether ``relative`` matches any pattern in ``patterns``."""
    path = _normalize_relative(relative)
    if not path:
        return False
    compiled = _compile_patterns(tuple(patterns), ignore_case)
    if not compiled:
        return False
    path_parts = tuple(path.split("/"))
    return any(matcher(path_parts) for matcher in compiled)


def matches_default_sensitive(relative: str) -> bool:
    """Return whether a path matches the default sensitive exclusion set."""
    return matches_any(relative, DEFAULT_SENSITIVE_EXCLUDES, ignore_case=True)


def advisory_keywords(relative: str) -> list[str]:
    """Return advisory research-sensitivity keywords present in a path."""
    lowered = _normalize_relative(relative).casefold()
    return [keyword for keyword in ADVISORY_KEYWORDS if keyword.casefold() in lowered]


# ---------------------------------------------------------------------------
# Collection and exclude construction


def _normalize_patterns(patterns: Any, name: str) -> list[str]:
    if patterns is None:
        return []
    if isinstance(patterns, (str, bytes)):
        raise ScopeError(f"{name} must be a sequence of glob patterns, not a string")
    try:
        items = list(patterns)
    except TypeError as error:
        raise ScopeError(f"{name} must be a sequence of glob patterns") from error
    normalized: list[str] = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise ScopeError(f"{name} entries must be non-empty strings")
        normalized.append(item)
    return normalized


def _dedupe(patterns: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(patterns))


def state_dir_exclude_pattern(
    project_root: str | Path, state_dir: str | Path | None
) -> str | None:
    """Return the exclude pattern for a state directory inside the project.

    ``None`` means the state directory is outside the project (or not
    supplied).  A relative ``state_dir`` is resolved against ``project_root``;
    an absolute path is recommended.  Passing the project root itself is
    rejected, mirroring the monitor's state-directory rule.
    """
    if state_dir is None:
        return None
    if isinstance(state_dir, (str, bytes)) and not str(state_dir).strip():
        raise ScopeError("state_dir must not be empty")
    root = Path(project_root).resolve()
    candidate = Path(state_dir)
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        state_path = candidate.resolve()
    except (TypeError, OSError) as error:
        raise ScopeError(f"state_dir is not a usable path: {state_dir!r}") from error
    if state_path == root:
        raise ScopeError("state_dir must not be the project root")
    try:
        relative = state_path.relative_to(root).as_posix()
    except ValueError:
        return None
    if not relative or relative == ".":
        raise ScopeError("state_dir must not be the project root")
    return relative + "/**"


def build_excludes(
    project_root: str | Path,
    *,
    exclude: Sequence[str] = (),
    state_dir: str | Path | None = None,
) -> list[str]:
    """Return the effective exclude pattern list for a pack or scope scan.

    The list is ``DEFAULT_EXCLUDES`` + user ``exclude`` patterns + the state
    directory pattern when it is inside the project.  Passing it as
    ``exclude`` to :func:`roundweft.pack.pack_project` is safe: duplicate
    patterns are removed and the resulting manifest list is identical.
    """
    root = Path(project_root).resolve()
    user_excludes = _normalize_patterns(exclude, "exclude")
    patterns = _dedupe(list(DEFAULT_EXCLUDES) + user_excludes)
    state_pattern = state_dir_exclude_pattern(root, state_dir)
    if state_pattern is not None:
        patterns = _dedupe(patterns + [state_pattern])
    return patterns


def _in_worktree(root: Path) -> bool:
    """Find the nearest Git marker even when monitoring a project subfolder."""
    for parent in (root, *root.parents):
        marker = parent / ".git"
        if is_redirect(marker):
            raise ScopeError("Refusing linked Git metadata")
        if marker.is_file() or (marker / "HEAD").is_file():
            return True
    return False


def _walk_project_files(root: Path) -> tuple[list[str], list[str]]:
    """Walk regular files without following symlinks; collect skip warnings."""
    files: list[str] = []
    warnings: list[str] = []
    for current, dirs, filenames in os.walk(root, followlinks=False):
        current_path = Path(current)
        kept_dirs: list[str] = []
        for name in sorted(dirs):
            directory = current_path / name
            relative = directory.relative_to(root).as_posix()
            if is_redirect(directory):
                warnings.append(f"skipped symlink directory: {relative}")
            else:
                kept_dirs.append(name)
        dirs[:] = kept_dirs

        for name in sorted(filenames):
            candidate = current_path / name
            relative = candidate.relative_to(root).as_posix()
            if is_redirect(candidate):
                warnings.append(f"skipped symlink file: {relative}")
                continue
            if not candidate.is_file():
                warnings.append(f"skipped non-regular file: {relative}")
                continue
            files.append(relative)
    if files and _in_worktree(root):
        # Ask Git to apply nested ignore rules, including negation and tracked files.
        payload = b"".join(os.fsencode(name) + b"\0" for name in files
                           if name != ".git" and not name.startswith(".git/"))
        try:
            result = subprocess.run(
                ["git", "-c", "core.fsmonitor=false", "check-ignore", "--stdin", "-z"],
                cwd=root, input=payload, capture_output=True, timeout=60,
                env={k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")},
            )
        except FileNotFoundError as error:
            raise ScopeError(
                "Cannot verify Git ignore rules in this worktree. "
                "Install Git or add it to PATH before creating a semantic snapshot."
            ) from error
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ScopeError("Cannot verify Git ignore rules. Check Git and worktree access.") from error
        if result.returncode not in (0, 1):
            raise ScopeError("Cannot verify Git ignore rules. Check repository access and ownership.")
        ignored = {os.fsdecode(item) for item in result.stdout.split(b"\0") if item}
        files = [name for name in files if name not in ignored and name != ".git"]
    return files, warnings


def _collect_files(
    root: str | Path,
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
    *,
    sensitive_defaults: bool = True,
) -> tuple[list[str], list[str]]:
    """Apply pack inclusion/exclusion rules to a project tree."""
    root_path = Path(root)
    all_files, warnings = _walk_project_files(root_path)
    selected: list[str] = []
    for relative in all_files:
        if include and not matches_any(relative, include):
            continue
        if matches_any(relative, exclude):
            continue
        if sensitive_defaults and matches_default_sensitive(relative):
            continue
        selected.append(relative)
    return sorted(selected), warnings


# ---------------------------------------------------------------------------
# Scope preflight


def scan_scope(
    project_root: str | Path,
    *,
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
    state_dir: str | Path | None = None,
    profile: str = "full",
    max_file_bytes: int | None = None,
    budget_bytes: int | None = None,
    required_paths: Sequence[str] = (),
) -> dict[str, Any]:
    """Describe what a snapshot of ``project_root`` would contain.

    The result is JSON-safe and is computed with the same inclusion and
    exclusion rules as :func:`roundweft.pack.pack_project` (without copying
    or hashing file contents).  Fields:

    ``included_files``
        Sorted forward-slash relative paths that would be packed (the selected
        material, not merely the candidate set).
    ``total_files``, ``total_bytes``
        Count and summed source size of the selected files.
    ``top_level``
        List of ``{name, kind, files, bytes}`` groups by first path segment;
        top-level files are separate groups with ``kind == "file"`` and
        directories have ``kind == "directory"``.
    ``excluded_sensitive``
        Sorted files that would otherwise be included but match
        :data:`DEFAULT_SENSITIVE_EXCLUDES` (and therefore never become
        snapshot files or dedup objects).
    ``advisories``
        Selected files whose path/name suggests sensitive research material;
        each entry is ``{path, keywords, reason}``.  Warnings only.
    ``exclude``
        Effective exclude pattern list, in the same order the pack manifest
        uses.  Pass this list to ``pack_project`` (or pass the same user
        ``exclude``/``state_dir`` values) to guarantee identical scope.
    ``material_scope``
        Summary of the material selection: requested/used profile, reason,
        candidate and selected counts/bytes, index-only metadata
        (``indexed_files`` with path, size, category, reason and ``mtime_ns``),
        forced/required selections, limits, budget use, category counts and
        handoff notes.  See :mod:`roundweft.material` for the policies.
    ``default_excludes``, ``default_sensitive_excludes``, ``advisory_keywords``,
    ``state_dir_exclude``, ``warnings``, ``notes``, ``scope_version``
        Provenance and diagnostics; no absolute project path is included.

    ``profile`` is ``full`` (default, preserves earlier scope), ``research``
    (copy research material within limits and index the rest) or ``auto``
    (``full`` for small candidate sets, ``research`` for large ones).
    ``max_file_bytes`` and ``budget_bytes`` override the research defaults;
    ``required_paths`` names files or directories whose candidate files are
    always selected (for example a monitor round's declared sources).
    Sensitive and excluded files are never selected or re-admitted, and
    index-only files are never read, hashed or copied.
    """
    from .material import (
        MaterialScopeError,
        normalize_profile,
        normalize_required_paths,
        select_material,
        validate_limits,
    )

    root = Path(project_root).resolve()
    if not root.is_dir():
        raise ScopeError(f"project root is not a directory: {project_root}")
    include_patterns = _normalize_patterns(include, "include")
    user_excludes = _normalize_patterns(exclude, "exclude")
    try:
        requested_profile = normalize_profile(profile)
        validate_limits(max_file_bytes, budget_bytes)
        normalized_required = normalize_required_paths(root, required_paths)
    except MaterialScopeError as error:
        raise ScopeError(str(error)) from error

    # Non-sensitive exclusions are what determine whether a sensitive file
    # "would have been included" absent the default protection.  Callers may
    # pass either raw user excludes or the effective list from build_excludes
    # (which already contains the defaults); strip default sensitive patterns
    # either way so they do not hide what they protected.
    sensitive_patterns = set(DEFAULT_SENSITIVE_EXCLUDES)
    user_non_sensitive = [
        pattern for pattern in user_excludes if pattern not in sensitive_patterns
    ]
    state_pattern = state_dir_exclude_pattern(root, state_dir)
    non_sensitive_excludes = list(BASE_EXCLUDES) + user_non_sensitive
    if state_pattern is not None:
        non_sensitive_excludes.append(state_pattern)
    non_sensitive_excludes = _dedupe(non_sensitive_excludes)

    effective_excludes = build_excludes(root, exclude=user_excludes, state_dir=state_dir)

    all_files, warnings = _walk_project_files(root)

    def _filter(patterns: Sequence[str]) -> list[str]:
        matching: list[str] = []
        for relative in all_files:
            if matches_any(relative, patterns):
                continue
            if include_patterns and not matches_any(relative, include_patterns):
                continue
            matching.append(relative)
        return matching

    # A file survives the full scope exactly when it survives the non-sensitive
    # exclusions and does not match the default sensitive set.  Computing those
    # two outcomes in one pass avoids walking the pattern lists twice per file,
    # which matters for large projects (12k+ files).
    candidates = sorted(_filter(non_sensitive_excludes))
    sensitive_matches = {
        relative: matches_default_sensitive(relative) for relative in candidates
    }
    excluded_sensitive = [
        relative for relative in candidates if sensitive_matches[relative]
    ]
    candidate_files = [
        relative for relative in candidates if not sensitive_matches[relative]
    ]

    try:
        included_files, material_scope = select_material(
            root,
            candidate_files,
            include=include_patterns,
            profile=requested_profile,
            max_file_bytes=max_file_bytes,
            budget_bytes=budget_bytes,
            required_paths=normalized_required,
        )
    except MaterialScopeError as error:
        raise ScopeError(str(error)) from error
    warnings = list(warnings) + list(material_scope["warnings"])

    groups: dict[tuple[str, str], dict[str, Any]] = {}
    total_bytes = 0
    for relative in included_files:
        candidate = root / relative
        try:
            size = candidate.stat().st_size
        except OSError as error:
            raise ScopeError(f"could not stat {relative}: {error}") from error
        total_bytes += size
        if "/" in relative:
            name, kind = relative.split("/", 1)[0], "directory"
        else:
            name, kind = relative, "file"
        key = (kind, name)
        group = groups.get(key)
        if group is None:
            group = {"name": name, "kind": kind, "files": 0, "bytes": 0}
            groups[key] = group
        group["files"] += 1
        group["bytes"] += size

    top_level = sorted(
        groups.values(),
        key=lambda item: (0 if item["kind"] == "directory" else 1, item["name"]),
    )

    advisories: list[dict[str, Any]] = []
    for relative in included_files:
        keywords = advisory_keywords(relative)
        if keywords:
            advisories.append(
                {
                    "path": relative,
                    "keywords": keywords,
                    "reason": "path matches sensitive research keyword(s): "
                    + ", ".join(keywords),
                }
            )

    return {
        "scope_version": SCOPE_VERSION,
        "include": include_patterns,
        "exclude": effective_excludes,
        "included_files": included_files,
        "total_files": len(included_files),
        "total_bytes": total_bytes,
        "top_level": top_level,
        "excluded_sensitive": excluded_sensitive,
        "advisories": advisories,
        "default_excludes": list(DEFAULT_EXCLUDES),
        "default_sensitive_excludes": list(DEFAULT_SENSITIVE_EXCLUDES),
        "advisory_keywords": list(ADVISORY_KEYWORDS),
        "state_dir_exclude": state_pattern,
        "material_scope": material_scope,
        "warnings": warnings,
        "notes": list(_NOTES) + list(material_scope["notes"]),
    }
