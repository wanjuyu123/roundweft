"""Infer research-round boundaries for a project that was not instrumented.

The monitor should not require a project to be re-initialised before it can be
audited.  This module derives the round timeline from the artifacts that are
already present, using one of several methods:

``declared``
    A rounds file in the existing ``roundweft init`` shape.  Highest priority;
    its ids, order and paths are used as declared.
``git-history``
    One commit affecting the project is treated as one research round (an
    explicit assumption).  Two or more commits are medium confidence; a single
    commit is low confidence.  Commits are activity evidence, not verified
    research boundaries: one round can contain several commits and one commit
    can contain several rounds.
``round-paths``
    Round-like directories or files (``round-01/``, ``rounds/02-baseline/``,
    ``notes/round-01.md``, ``week-03.md`` ...).  Two or more candidates are
    medium confidence; a single candidate is low confidence.
``dated-workdirs``
    Top-level date-stamped research directories (``explore_20250116_joint/``,
    ``analysis-2025-01-16/`` ...).  Two or more are medium confidence when
    same-date ordering by directory modification time is unambiguous; a single
    directory or tied same-date mtimes are low confidence.
``mtime``
    Files are grouped by modification date and top-level folder.  Always low
    confidence and only used when no better source exists.

The returned ``rounds`` list can be converted directly into
``envelope.round_sources`` using only its ``id``, ``paths`` and ``note``
entries.  Ids are ``01``, ``02``, ... in declared/chronological order; ids are
never derived from a round title.

Confidence and confirmation
--------------------------
``confidence`` and ``requires_confirmation`` are independent of the caller's
acceptance.  A low-confidence timeline (mtime, a single commit, a single
round-like path) is returned with ``requires_confirmation=True`` unless the
caller passes ``accept_inferred=True``.  High and medium confidence timelines
never require confirmation.  ``infer_rounds`` itself always returns candidates
when it can; :mod:`roundweft.monitor` is responsible for refusing to audit a
low-confidence timeline that was not explicitly accepted.

No network access is used.  Git is only consulted if it is installed and the
project root is inside a work tree.

Public API
----------
``DiscoveryError``, ``infer_rounds(project_root, *, rounds_file=None,
accept_inferred=False, max_rounds=200, strategy="auto", now=None,
exclude_paths=())``.  ``exclude_paths`` is an additive extension used by the
monitor to keep a custom state directory, including one that is not hidden,
out of inferred rounds.  ``strategy`` pins a method (``auto``, ``declared``,
``round-paths``, ``dated-workdirs``, ``git`` or ``mtime``); with ``auto`` a
``rounds_file`` always wins.  With ``auto`` the order is: declared, git history
with at least two commits, explicit round paths with at least two candidates,
date-stamped work directories with at least two candidates, a single explicit
round path, a single git commit, then mtime.
"""

from __future__ import annotations

from .boundaries import is_redirect, unsafe_member
from .safety import matches_default_sensitive

import json
import os
import re
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

DEFAULT_MAX_ROUNDS = 200
STRATEGIES = (
    "auto",
    "declared",
    "round-paths",
    "dated-workdirs",
    "git",
    "mtime",
)
CONFIDENCE_LEVELS = ("high", "medium", "low")

# Names that are build/test machinery rather than research artifacts.  Hidden
# files and directories (anything whose name starts with a dot, including
# .git, .roundweft and .venv) are excluded separately.
_MACHINERY_NAMES = frozenset({"__pycache__", "node_modules", "venv"})

# A round-like directory name: an explicit unit, a number, and an optional
# suffix ("round-01", "rounds_2-baseline", "week-03", "session 4").  The regex
# is deliberately conservative: "roundtable" or "weekend" do not match.
_ROUND_TOKEN = re.compile(
    r"^(?P<unit>rounds?|iterations?|iters?|loops?|cycles?|weeks?|wks?|days?|"
    r"sessions?|sess?|passes?|stages?|trials?|experiments?)"
    r"[-_ ]?(?P<number>\d{1,3})(?:[-_ ].+)?$",
    re.IGNORECASE,
)
# A round-like file stem is stricter: "round-01.md" and "week-2.md" qualify,
# "round-01-notes.md" does not (it is treated as an ordinary note).
_ROUND_FILE_STEM = re.compile(
    r"^(?P<unit>rounds?|iterations?|iters?|loops?|cycles?|weeks?|wks?|days?|"
    r"sessions?|sess?|passes?|stages?|trials?|experiments?)"
    r"[-_ ]?(?P<number>\d{1,3})$",
    re.IGNORECASE,
)
# Children of an explicit rounds container ("rounds/", "iterations/", ...).
_CONTAINER_NAMES = frozenset(
    {
        "round",
        "rounds",
        "iteration",
        "iterations",
        "iter",
        "iters",
        "loop",
        "loops",
        "cycle",
        "cycles",
        "week",
        "weeks",
        "day",
        "days",
        "session",
        "sessions",
        "pass",
        "passes",
        "stage",
        "stages",
        "trial",
        "trials",
        "experiment",
        "experiments",
    }
)
_CONTAINER_CHILD = re.compile(r"^(?P<number>\d{1,3})(?:[-_ ].+)?$")

# Date-stamped working directories are a common research convention, for
# example "explore_20250116_joint", "analysis-2025-01-16" or "experiment_3_20250116".
# Only top-level directories with a research-activity prefix are considered so
# that dated data snapshots, backups and nested artifacts do not become rounds.
_DATED_WORKDIR = re.compile(
    r"^(?P<unit>explore|exploration|experiment|experiments|analysis|analyse|"
    r"analyze|run|runs|trial|trials|session|sessions|iter|iteration|iterations|"
    r"step|steps|pilot|pilots|study|studies)"
    r"[-_]?(?:\d{1,3}[-_])?(?P<date>\d{8}|\d{4}-\d{2}-\d{2})(?:[-_ ].+)?$",
    re.IGNORECASE,
)

_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


class DiscoveryError(ValueError):
    """Raised when round boundaries cannot be inferred or declared safely."""


# ---------------------------------------------------------------------------
# Small filesystem helpers


def _validate_root(project_root: str | Path) -> Path:
    try:
        root = Path(project_root).resolve()
    except (TypeError, OSError) as error:
        raise DiscoveryError(f"project root is not a usable path: {project_root}") from error
    if not root.is_dir():
        raise DiscoveryError(f"project root is not a directory: {project_root}")
    return root


def _normalize_exclusions(exclude_paths: Sequence[str]) -> tuple[str, ...]:
    if isinstance(exclude_paths, (str, bytes)) or exclude_paths is None:
        raise DiscoveryError("exclude_paths must be a sequence of relative paths")
    normalized: list[str] = []
    for item in exclude_paths:
        if not isinstance(item, str) or not item.strip():
            raise DiscoveryError("exclude_paths entries must be non-empty strings")
        value = item.strip().replace("\\", "/").strip("/")
        if not value or value == ".":
            raise DiscoveryError("exclude_paths entries must name a path below the project root")
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or _DRIVE_PREFIX.match(value):
            raise DiscoveryError(
                f"exclude_paths entry must be a safe relative path: {item!r}"
            )
        normalized.append(path.as_posix())
    return tuple(dict.fromkeys(normalized))


def _is_excluded(relative: str, exclude_prefixes: Sequence[str] = ()) -> bool:
    """Return True for hidden/machinery paths and explicit exclusion prefixes."""
    if not relative or relative == ".":
        return False
    path = PurePosixPath(relative)
    for part in path.parts:
        if part in ("", "."):
            continue
        if part.startswith("."):
            return True
        if part in _MACHINERY_NAMES:
            return True
    if path.name.endswith(".pyc"):
        return True
    for prefix in exclude_prefixes:
        prefix_path = PurePosixPath(prefix)
        if path == prefix_path or prefix_path in path.parents:
            return True
    return False


def _list_files(root: Path, exclude_prefixes: Sequence[str]) -> list[str]:
    """List regular, non-symlink files that may be research evidence."""
    files: list[str] = []
    for current, dirs, filenames in os.walk(root, followlinks=False):
        current_path = Path(current)
        kept_dirs = []
        for name in sorted(dirs):
            directory = current_path / name
            relative = directory.relative_to(root).as_posix()
            if is_redirect(directory) or _is_excluded(relative, exclude_prefixes):
                continue
            kept_dirs.append(name)
        dirs[:] = kept_dirs
        for name in sorted(filenames):
            candidate = current_path / name
            relative = candidate.relative_to(root).as_posix()
            if is_redirect(candidate) or not candidate.is_file():
                continue
            if _is_excluded(relative, exclude_prefixes):
                continue
            files.append(relative)
    return sorted(files)


def _natural_key(value: str) -> tuple[Any, ...]:
    return tuple(
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", value)
    )


def _coerce_now(now: Any) -> datetime | None:
    if now is None:
        return None
    try:
        if isinstance(now, datetime):
            moment = now
        elif isinstance(now, date):
            moment = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        elif isinstance(now, (int, float)) and not isinstance(now, bool):
            moment = datetime.fromtimestamp(float(now), tz=timezone.utc)
        elif isinstance(now, str):
            text = now.strip()
            if not text:
                raise ValueError("empty timestamp")
            if text.endswith(("Z", "z")):
                text = text[:-1] + "+00:00"
            moment = datetime.fromisoformat(text)
        else:
            raise TypeError("unsupported type")
    except (TypeError, ValueError, OverflowError, OSError) as error:
        raise DiscoveryError(
            "now must be an ISO-8601 timestamp, a datetime, or an epoch number"
        ) from error
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _validate_max_rounds(max_rounds: Any) -> int:
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int) or max_rounds < 1:
        raise DiscoveryError("max_rounds must be a positive integer")
    return max_rounds


def _validate_strategy(strategy: Any) -> str:
    if not isinstance(strategy, str) or strategy not in STRATEGIES:
        raise DiscoveryError(
            f"strategy must be one of {', '.join(STRATEGIES)}"
        )
    return strategy


def _too_many(count: int, max_rounds: int, method: str) -> DiscoveryError:
    return DiscoveryError(
        f"{method} produced {count} round(s), which exceeds max_rounds={max_rounds}; "
        "reduce the candidate set, pass max_rounds with a higher limit, or declare "
        "the rounds explicitly with a rounds file"
    )


def _format_ids(count: int) -> list[str]:
    # Fixed width keeps earlier ids stable when the timeline grows past 99.
    return [f"{index:02d}" for index in range(1, count + 1)]


# ---------------------------------------------------------------------------
# Declared rounds file


def _resolve_rounds_file(root: Path, rounds_file: str | Path) -> Path:
    try:
        raw = Path(rounds_file)
    except (TypeError, OSError) as error:
        raise DiscoveryError(f"invalid rounds file path: {rounds_file!r}") from error
    candidates = [raw] if raw.is_absolute() else [Path.cwd() / raw, root / raw]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise DiscoveryError(
        f"rounds file not found: {rounds_file} (a relative path is resolved against "
        "the current directory and then the project root)"
    )


def _declared_source_ref(root: Path, resolved: Path) -> str:
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError:
        return resolved.as_posix()


def _normalize_declared_path(
    root: Path,
    value: Any,
    *,
    where: str,
    exclude_prefixes: Sequence[str],
) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DiscoveryError(f"{where} must be a non-empty string path")
    if "\x00" in value:
        raise DiscoveryError(f"{where} must not contain a NUL character")
    if "\\" in value:
        raise DiscoveryError(f"{where} must use forward slashes: {value!r}")
    if value.startswith("/") or _DRIVE_PREFIX.match(value):
        raise DiscoveryError(f"{where} must be relative to the project root: {value!r}")
    path = PurePosixPath(value)
    if ".." in path.parts:
        raise DiscoveryError(f"{where} must stay inside the project root: {value!r}")
    normalized = path.as_posix()
    if normalized == "":
        raise DiscoveryError(f"{where} must be a non-empty path")
    parts = path.parts
    if ".roundweft" in parts or ".git" in parts:
        raise DiscoveryError(
            f"{where} points into excluded state or git machinery: {value!r}"
        )
    if "__pycache__" in parts or normalized.endswith(".pyc"):
        raise DiscoveryError(
            f"{where} points into build machinery that is never packed: {value!r}"
        )
    for prefix in exclude_prefixes:
        prefix_path = PurePosixPath(prefix)
        if path == prefix_path or prefix_path in path.parents:
            raise DiscoveryError(
                f"{where} points into an excluded directory ({prefix}): {value!r}"
            )
    candidate = root / normalized
    try:
        resolved = candidate.resolve()
    except OSError as error:
        raise DiscoveryError(f"{where} could not be resolved: {value!r}") from error
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise DiscoveryError(
            f"{where} resolves outside the project root: {value!r}"
        ) from error
    if unsafe_member(root, candidate):
        raise DiscoveryError(
            f"{where} is a symlink and would not exist in a packed snapshot: {value!r}"
        )
    if not candidate.exists():
        raise DiscoveryError(f"{where} does not exist in the project: {value!r}")
    if candidate.is_dir():
        if not _packable_directory(root, normalized):
            raise DiscoveryError(
                f"{where} is a directory with no packable files: {value!r}"
            )
    elif not candidate.is_file():
        raise DiscoveryError(f"{where} is not a regular file or directory: {value!r}")
    return normalized


def _packable_directory(root: Path, relative: str) -> bool:
    """Whether a declared directory has at least one file a snapshot would keep."""
    base = root / relative if relative != "." else root
    for current, dirs, filenames in os.walk(base, followlinks=False):
        current_path = Path(current)
        dirs[:] = sorted(
            name
            for name in dirs
            if not is_redirect((current_path / name))
            and name not in (".git", "__pycache__")
            and name != ".roundweft"
        )
        for name in filenames:
            candidate = current_path / name
            if is_redirect(candidate) or not candidate.is_file():
                continue
            file_rel = candidate.relative_to(root).as_posix()
            parts = PurePosixPath(file_rel).parts
            if ".git" in parts or ".roundweft" in parts or "__pycache__" in parts:
                continue
            if file_rel.endswith(".pyc"):
                continue
            return True
    return False


def _declared_rounds(
    root: Path,
    rounds_file: str | Path,
    *,
    exclude_prefixes: Sequence[str],
    max_rounds: int,
) -> dict[str, Any]:
    resolved = _resolve_rounds_file(root, rounds_file)
    try:
        raw_text = resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise DiscoveryError(f"could not read rounds file {resolved}: {error}") from error
    try:
        raw = json.loads(raw_text)
    except json.JSONDecodeError as error:
        raise DiscoveryError(
            f"rounds file is not valid JSON ({resolved}): {error}"
        ) from error
    if isinstance(raw, Mapping) and isinstance(raw.get("rounds"), list):
        raw = raw["rounds"]
    if not isinstance(raw, list):
        raise DiscoveryError(
            "rounds file must contain a JSON list of "
            '{"id", "paths", "note"?} objects'
        )
    if not raw:
        raise DiscoveryError("rounds file declares no rounds")
    if len(raw) > max_rounds:
        raise _too_many(len(raw), max_rounds, "declared rounds file")
    source_ref = _declared_source_ref(root, resolved)

    rounds: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw):
        where = f"rounds_file[{index}]"
        if not isinstance(item, Mapping):
            raise DiscoveryError(f"{where} must be an object")
        raw_id = item.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise DiscoveryError(f"{where}.id must be a non-empty string")
        round_id = raw_id.strip()
        if round_id in seen_ids:
            raise DiscoveryError(f"rounds_file declares duplicate round id: {round_id!r}")
        seen_ids.add(round_id)
        raw_paths = item.get("paths")
        if not isinstance(raw_paths, list) or not raw_paths:
            raise DiscoveryError(f"{where}.paths must be a non-empty list")
        paths: list[str] = []
        seen_paths: set[str] = set()
        for path_index, raw_path in enumerate(raw_paths):
            path_where = f"{where}.paths[{path_index}]"
            normalized = _normalize_declared_path(
                root, raw_path, where=path_where, exclude_prefixes=exclude_prefixes
            )
            if normalized in seen_paths:
                raise DiscoveryError(
                    f"{where}.paths contains a duplicate path: {normalized!r}"
                )
            seen_paths.add(normalized)
            paths.append(normalized)
        note = item.get("note", "")
        if note is None:
            note = ""
        if not isinstance(note, str):
            raise DiscoveryError(f"{where}.note must be a string")
        raw_title = item.get("title")
        title = (
            raw_title.strip()
            if isinstance(raw_title, str) and raw_title.strip()
            else f"Declared round {round_id}"
        )
        rounds.append(
            {
                "id": round_id,
                "title": title,
                "paths": paths,
                "note": note,
                "source": {"kind": "declared", "ref": source_ref},
            }
        )

    return {
        "method": "declared",
        "confidence": "high",
        "requires_confirmation": False,
        "rounds": rounds,
        "warnings": [],
        "assumptions": [
            "Round ids, order, titles and paths are taken from the declared rounds file.",
            "Declared paths are used as written; a declared directory is not expanded.",
        ],
        "summary": f"Using {len(rounds)} declared round(s) from {source_ref}.",
    }


# ---------------------------------------------------------------------------
# Explicit round-like paths


def _round_path_marker(
    name: str, *, is_dir: bool
) -> tuple[int, tuple[str, ...]] | None:
    """Return ``(number, grouping key)`` for a token-named round path.

    The grouping key keeps ``round-04.md`` and ``round-04.csv`` in different
    directories together, while keeping unrelated conventions apart: ``week-01``
    and ``round-01`` remain different rounds even though they share a number.
    """
    if is_dir:
        match = _ROUND_TOKEN.match(name)
        if match:
            number = int(match.group("number"))
            return number, ("token", match.group("unit").lower(), str(number))
        return None
    path = PurePosixPath(name)
    stem = path.stem
    match = _ROUND_FILE_STEM.match(stem)
    if match:
        number = int(match.group("number"))
        return number, ("token", match.group("unit").lower(), str(number))
    return None


def _detect_round_paths(
    root: Path, files: Sequence[str]
) -> list[dict[str, Any]]:
    """Return candidate round markers in natural numeric order.

    Each candidate is ``{"ref", "number", "kind", "paths", "markers"}`` where
    ``kind`` is ``dir`` or ``file``.  Markers nested inside another round marker
    are discarded so that ``round-01/notes/round-02.md`` is not a separate
    round.  Multiple markers for the same round (for example
    ``notes/round-04.md`` and ``results/round-04.csv``) are grouped into one
    candidate with a merged path list.
    """
    file_set = set(files)
    directory_set: set[str] = set()
    for relative in files:
        parent = PurePosixPath(relative).parent
        while parent.as_posix() not in ("", "."):
            directory_set.add(parent.as_posix())
            parent = parent.parent

    markers: dict[str, tuple[int, str, tuple[str, ...]]] = {}
    for directory in directory_set:
        name = PurePosixPath(directory).name
        found = _round_path_marker(name, is_dir=True)
        if found is not None:
            number, group_key = found
            markers[directory] = (number, "dir", group_key)
    for relative in files:
        path = PurePosixPath(relative)
        found = _round_path_marker(path.name, is_dir=False)
        if found is not None:
            number, group_key = found
            markers[relative] = (number, "file", group_key)

    # Children of an explicit container ("rounds/01-baseline/", "rounds/02/").
    containers = [
        directory
        for directory in directory_set
        if PurePosixPath(directory).name.lower() in _CONTAINER_NAMES
    ]
    for container in containers:
        container_path = PurePosixPath(container)
        container_key = ("container", container_path.name.lower(), "")
        for directory in directory_set:
            path = PurePosixPath(directory)
            if path.parent != container_path:
                continue
            name = path.name
            match = _ROUND_TOKEN.match(name) or _CONTAINER_CHILD.match(name)
            if match:
                number = int(match.group("number"))
                key = ("container", container_key[1], str(number))
                markers.setdefault(directory, (number, "dir", key))
        for relative in files:
            path = PurePosixPath(relative)
            if path.parent != container_path:
                continue
            stem = path.stem
            match = _ROUND_FILE_STEM.match(stem) or _CONTAINER_CHILD.match(stem)
            if match:
                number = int(match.group("number"))
                key = ("container", container_key[1], str(number))
                markers.setdefault(relative, (number, "file", key))

    # Drop markers nested inside a round directory.
    dir_markers = {
        marker for marker, (_, kind, _) in markers.items() if kind == "dir"
    }
    kept_markers: list[tuple[str, int, str, tuple[str, ...]]] = []
    for marker, (number, kind, group_key) in markers.items():
        ancestor = PurePosixPath(marker).parent
        nested = False
        while ancestor.as_posix() not in ("", "."):
            if ancestor.as_posix() in dir_markers:
                nested = True
                break
            ancestor = ancestor.parent
        if nested:
            continue
        kept_markers.append((marker, number, kind, group_key))

    groups: dict[tuple[str, ...], list[tuple[str, int, str]]] = {}
    for marker, number, kind, group_key in kept_markers:
        groups.setdefault(group_key, []).append((marker, number, kind))

    candidates: list[dict[str, Any]] = []
    for members in groups.values():
        # Prefer a shallow directory marker, then a shallow file marker, as the
        # candidate's stable reference.  The other markers contribute paths.
        members.sort(
            key=lambda item: (
                item[0].count("/"),
                0 if item[2] == "dir" else 1,
                _natural_key(item[0]),
            )
        )
        marker, number, kind = members[0]
        path_set: set[str] = set()
        for member, _, member_kind in members:
            if member_kind == "dir":
                prefix = member + "/"
                path_set.update(path for path in files if path.startswith(prefix))
            elif member in file_set:
                path_set.add(member)
        if not path_set:
            continue
        candidates.append(
            {
                "ref": marker,
                "number": number,
                "kind": kind,
                "paths": sorted(path_set),
                "markers": [item[0] for item in members],
            }
        )
    candidates.sort(key=lambda item: (item["number"], _natural_key(item["ref"])))
    return candidates


def _round_paths_result(
    candidates: Sequence[Mapping[str, Any]],
    *,
    root: Path,
    accept_inferred: bool,
    max_rounds: int,
) -> dict[str, Any]:
    if not candidates:
        raise DiscoveryError(
            "no round-like directories or files were found (for example round-01/, "
            "rounds/02-baseline/, notes/round-01.md, week-03.md). Use --rounds-file, "
            "initialize a git repository with one commit per round, or rename the "
            "round folders/files so they carry a round number."
        )
    if len(candidates) > max_rounds:
        raise _too_many(len(candidates), max_rounds, "round-like paths")
    ids = _format_ids(len(candidates))
    rounds: list[dict[str, Any]] = []
    warnings: list[str] = [
        "Round boundaries were inferred from round-like path names; verify that the "
        "detected rounds match the actual research timeline."
    ]
    for round_id, candidate in zip(ids, candidates):
        ref = str(candidate["ref"])
        paths = list(candidate["paths"])
        kind = candidate["kind"]
        marker_list = [str(item) for item in candidate.get("markers", [ref])]
        if len(marker_list) > 1:
            shown = ", ".join(marker_list[:6])
            if len(marker_list) > 6:
                shown += f", ... (+{len(marker_list) - 6} more)"
            note = (
                f"Round boundary inferred from path names: {shown} "
                f"({len(paths)} file(s) across {len(marker_list)} markers)."
            )
        elif kind == "dir":
            detail = f"directory containing {len(paths)} file(s)"
            title = ref
            note = f"Round boundary inferred from path name: {ref} ({detail})."
        else:
            detail = "single file"
            title = _file_round_title(root, ref)
            note = f"Round boundary inferred from path name: {ref} ({detail})."
        if kind == "dir" and len(marker_list) > 1:
            title = ref
        elif kind != "dir":
            title = _file_round_title(root, ref)
        rounds.append(
            {
                "id": round_id,
                "title": title,
                "paths": paths,
                "note": note,
                "source": {"kind": "round-path", "ref": ref},
            }
        )
    low_confidence = len(rounds) == 1
    requires_confirmation = low_confidence and not accept_inferred
    if low_confidence:
        warnings.append(
            "Only one round-like path was found; confirm that it represents a "
            "complete research round."
        )
    assumptions = [
        "Each round-like directory or file is one research round.",
        "Round-like paths with the same marker and number are grouped into one "
        "round (for example notes/round-04.md and results/round-04.csv).",
        "Rounds are ordered by their natural numeric marker (round-2 before round-10).",
    ]
    if low_confidence and accept_inferred:
        assumptions.append(
            "The low-confidence inferred timeline was accepted explicitly "
            "(accept_inferred=True)."
        )
    return {
        "method": "round-paths",
        "confidence": "low" if low_confidence else "medium",
        "requires_confirmation": requires_confirmation,
        "rounds": rounds,
        "warnings": warnings,
        "assumptions": assumptions,
        "summary": (
            f"Inferred {len(rounds)} round(s) from round-like paths: "
            + ", ".join(str(candidate["ref"]) for candidate in candidates)
            + "."
        ),
    }


def _dated_workdir_markers(
    root: Path, files: Sequence[str]
) -> list[dict[str, Any]]:
    """Return top-level, date-stamped work directories in candidate order."""
    directories: set[str] = set()
    for relative in files:
        parent = PurePosixPath(relative).parent
        if parent.as_posix() not in ("", "."):
            # Only directories directly beneath the project root are considered.
            directories.add(parent.parts[0])
    markers: list[dict[str, Any]] = []
    for directory in sorted(directories):
        match = _DATED_WORKDIR.match(directory)
        if match is None:
            continue
        compact = match.group("date").replace("-", "")
        try:
            marker_date = datetime.strptime(compact, "%Y%m%d").date()
        except ValueError:
            continue
        try:
            mtime_ns = (root / directory).stat().st_mtime_ns
        except OSError:
            continue
        prefix = directory + "/"
        paths = sorted(path for path in files if path.startswith(prefix))
        if not paths:
            continue
        markers.append(
            {
                "ref": directory,
                "date": marker_date.isoformat(),
                "date_key": marker_date.toordinal(),
                "mtime_ns": mtime_ns,
                "paths": paths,
            }
        )
    markers.sort(
        key=lambda item: (
            item["date_key"],
            item["mtime_ns"],
            _natural_key(item["ref"]),
        )
    )
    return markers


def _dated_workdirs_result(
    candidates: Sequence[Mapping[str, Any]],
    *,
    accept_inferred: bool,
    max_rounds: int,
) -> dict[str, Any]:
    if not candidates:
        raise DiscoveryError(
            "no date-stamped work directories were found (for example "
            "explore_20250116_joint/ or analysis-2025-01-16/). Use --rounds-file, "
            "explicit round folders, or git history."
        )
    if len(candidates) > max_rounds:
        raise _too_many(len(candidates), max_rounds, "date-stamped work directories")

    by_date: dict[str, list[Mapping[str, Any]]] = {}
    for candidate in candidates:
        by_date.setdefault(str(candidate["date"]), []).append(candidate)
    ambiguous_order = any(
        len({item["mtime_ns"] for item in group}) != len(group)
        for group in by_date.values()
        if len(group) > 1
    )
    low_confidence = len(candidates) == 1 or ambiguous_order
    requires_confirmation = low_confidence and not accept_inferred
    ids = _format_ids(len(candidates))
    rounds: list[dict[str, Any]] = []
    for round_id, candidate in zip(ids, candidates):
        ref = str(candidate["ref"])
        paths = list(candidate["paths"])
        rounds.append(
            {
                "id": round_id,
                "title": ref,
                "paths": paths,
                "note": (
                    "Round boundary inferred from date-stamped work directory: "
                    f"{ref} (date {candidate['date']}; directory containing "
                    f"{len(paths)} file(s))."
                ),
                "source": {
                    "kind": "dated-workdir",
                    "ref": ref,
                    "date": candidate["date"],
                },
            }
        )

    warnings: list[str] = [
        "Round boundaries were inferred from date-stamped work directories; verify "
        "that each directory represents one complete research round."
    ]
    if ambiguous_order:
        warnings.append(
            "Some date-stamped directories share both a date and a directory "
            "modification time; their relative order cannot be inferred reliably."
        )
    if len(candidates) == 1:
        warnings.append(
            "Only one date-stamped work directory was found; confirm that it "
            "represents a complete research round."
        )
    assumptions = [
        "Each top-level date-stamped work directory is one research round.",
        "Rounds are ordered by date, then by directory modification time for "
        "directories sharing a date.",
        "A copied or checked-out tree can reset directory modification times.",
    ]
    if low_confidence and accept_inferred:
        assumptions.append(
            "The low-confidence inferred timeline was accepted explicitly "
            "(accept_inferred=True)."
        )
    return {
        "method": "dated-workdirs",
        "confidence": "low" if low_confidence else "medium",
        "requires_confirmation": requires_confirmation,
        "rounds": rounds,
        "warnings": warnings,
        "assumptions": assumptions,
        "summary": (
            f"Inferred {len(rounds)} round(s) from date-stamped work directories: "
            + ", ".join(str(candidate["ref"]) for candidate in candidates)
            + "."
        ),
    }


_HEADING = re.compile(r"^#{1,6}\s+(?P<title>\S.*?)\s*#*\s*$")


def _file_round_title(root: Path, relative: str) -> str:
    """Use a Markdown heading for a round file's title, else its stem."""
    path = root / relative
    stem = PurePosixPath(relative).stem
    if matches_default_sensitive(relative) or unsafe_member(root, path):
        return stem
    if path.suffix.lower() in (".md", ".markdown", ".txt", ".rst"):
        try:
            with path.open("r", encoding="utf-8", errors="replace") as stream:
                for _ in range(80):
                    line = stream.readline()
                    if not line:
                        break
                    match = _HEADING.match(line.strip())
                    if match:
                        title = match.group("title").strip()
                        if title:
                            return title[:160]
        except OSError:
            pass
    return stem


# ---------------------------------------------------------------------------
# Git history


def _run_git(
    args: Sequence[str], cwd: Path, timeout: int = 60
) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", "--no-pager", "-c", "core.quotepath=false", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _git_output(args: Sequence[str], cwd: Path) -> str | None:
    result = _run_git(args, cwd)
    if result is None or result.returncode != 0:
        return None
    return result.stdout


_LOG_RECORD = "\x1e"
_LOG_FIELD = "\x1f"


def _inspect_git(root: Path) -> dict[str, Any] | None:
    """Return git history metadata, or None when git cannot provide history."""
    if shutil.which("git") is None:
        return None
    inside = _git_output(["rev-parse", "--is-inside-work-tree"], root)
    if inside is None or inside.strip() != "true":
        return None
    if _git_output(["rev-parse", "--verify", "HEAD"], root) is None:
        return None
    top_text = _git_output(["rev-parse", "--show-toplevel"], root)
    prefix_text = _git_output(["rev-parse", "--show-prefix"], root)
    if not top_text or prefix_text is None:
        return None
    top = Path(top_text.strip()).resolve()
    prefix = prefix_text.strip().replace("\\", "/")
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    pathspec = prefix.rstrip("/") or "."
    log_text = _git_output(
        [
            "log",
            "--reverse",
            f"--format=%H{_LOG_FIELD}%cI{_LOG_FIELD}%s{_LOG_RECORD}",
            "--",
            pathspec,
        ],
        top,
    )
    if log_text is None:
        return None
    commits: list[dict[str, str]] = []
    for chunk in log_text.split(_LOG_RECORD):
        text = chunk.strip("\r\n")
        if not text:
            continue
        fields = text.split(_LOG_FIELD)
        if len(fields) != 3:
            continue
        commit_hash, date_text, subject = fields
        commits.append(
            {
                "hash": commit_hash.strip(),
                "date": date_text.strip(),
                "subject": subject.strip(),
            }
        )
    if not commits:
        return None
    return {"top": top, "prefix": prefix, "commits": commits}


def _commit_changed_paths(
    repo: dict[str, Any], commit_hash: str
) -> list[str] | None:
    """Changed paths of one commit, relative to the project root."""
    output = _git_output(
        [
            "diff-tree",
            "--no-commit-id",
            "--name-only",
            "-r",
            "-m",
            "--root",
            "--no-renames",
            commit_hash,
        ],
        repo["top"],
    )
    if output is None:
        return None
    prefix = repo["prefix"]
    project_paths: list[str] = []
    for line in output.splitlines():
        name = line.strip()
        if not name:
            continue
        if prefix:
            if not name.startswith(prefix):
                continue
            name = name[len(prefix) :]
        if not name or name == ".":
            continue
        project_paths.append(name)
    return sorted(set(project_paths))


def _git_rounds_result(
    repo: Mapping[str, Any],
    root: Path,
    files: Sequence[str],
    *,
    exclude_prefixes: Sequence[str],
    accept_inferred: bool,
    max_rounds: int,
    force_warnings: Sequence[str] = (),
) -> dict[str, Any] | None:
    file_set = set(files)
    rounds: list[dict[str, Any]] = []
    warnings: list[str] = list(force_warnings)
    skipped = 0
    extra_assumptions: list[str] = []
    for commit in repo["commits"]:
        commit_hash = commit["hash"]
        changed = _commit_changed_paths(repo, commit_hash)
        if changed is None:
            skipped += 1
            continue
        eligible = [
            path for path in changed if not _is_excluded(path, exclude_prefixes)
        ]
        if not eligible:
            # A commit that only touches hidden/machinery/state paths (for
            # example .roundweft) is not a research round.
            skipped += 1
            continue
        if len(rounds) >= max_rounds:
            raise DiscoveryError(
                f"git history has more than {max_rounds} round(s) affecting this "
                "project; raise max_rounds or declare the rounds explicitly with a "
                "rounds file"
            )
        surviving = sorted(
            {path for path in eligible if path in file_set}
        )
        short = commit_hash[:8]
        subject = commit["subject"]
        date_text = commit["date"]
        title = subject or f"Commit {short}"
        note = (
            f"Git commit {short} dated {date_text}; one commit is treated as one "
            "research round."
        )
        if not surviving:
            surviving = ["."]
            note += (
                " No changed file from this commit survives in the current snapshot; "
                "the whole project is used as the round source."
            )
            extra_assumptions.append(
                f"Round for commit {short} had no surviving changed files, so its "
                "source is '.' (the whole snapshot)."
            )
        else:
            note += " Source paths are the changed files that still exist."
        rounds.append(
            {
                "id": "",
                "title": title,
                "paths": surviving,
                "note": note,
                "source": {
                    "kind": "git",
                    "ref": commit_hash,
                    "date": date_text,
                    "subject": subject,
                },
            }
        )

    if not rounds:
        return None
    ids = _format_ids(len(rounds))
    for round_id, round_item in zip(ids, rounds):
        round_item["id"] = round_id
        if round_item["paths"] == ["."]:
            warnings.append(
                f"Round {round_id}: git commit {round_item['source']['ref'][:8]} has "
                "no changed files that survive in the current snapshot; using '.' as "
                "the round source."
            )
    if skipped:
        warnings.append(
            f"Skipped {skipped} git commit(s) that did not touch any packable project "
            "path (hidden, state, or machinery paths only)."
        )

    if len(rounds) >= 2:
        warnings.append(
            "Git commits are activity evidence, not verified research boundaries: one "
            "round may contain several commits, and one commit may contain several "
            "rounds. Review the proposed timeline, or pin another strategy with "
            "--round-strategy."
        )

    low_confidence = len(rounds) == 1
    requires_confirmation = low_confidence and not accept_inferred
    if low_confidence:
        warnings.append(
            "Only one commit affects this project; treating it as one round requires "
            "confirmation."
        )
    assumptions = [
        "One git commit affecting this project is treated as one research round; this "
        "is an assumption, not a confirmed boundary.",
        "Rounds are ordered oldest to newest by git history.",
        "Only changed paths that still exist in the current snapshot are round "
        "sources; a commit with no surviving changed files uses '.'.",
    ]
    assumptions.extend(extra_assumptions)
    if low_confidence and accept_inferred:
        assumptions.append(
            "The low-confidence inferred timeline was accepted explicitly "
            "(accept_inferred=True)."
        )
    return {
        "method": "git-history",
        "confidence": "low" if low_confidence else "medium",
        "requires_confirmation": requires_confirmation,
        "rounds": rounds,
        "warnings": warnings,
        "assumptions": assumptions,
        "summary": (
            f"Inferred {len(rounds)} round(s) from git history "
            "(one commit treated as one round; commit boundaries are activity "
            "evidence, not confirmed research rounds)."
        ),
    }


# ---------------------------------------------------------------------------
# Modification-time fallback


def _mtime_rounds(
    root: Path,
    files: Sequence[str],
    *,
    now: datetime | None,
    accept_inferred: bool,
    max_rounds: int,
) -> dict[str, Any]:
    if not files:
        raise DiscoveryError(
            "no candidate files were found for a modification-time fallback. "
            "Provide a rounds file (--rounds-file), make the project a git "
            "repository with commits, or add round folders such as round-01/."
        )
    reference = now.timestamp() if now is not None else None
    groups: dict[tuple[str, str], list[str]] = {}
    for relative in files:
        try:
            mtime = (root / relative).stat().st_mtime
        except OSError:
            continue
        if reference is not None and mtime > reference:
            mtime = reference
        day = datetime.fromtimestamp(mtime, tz=timezone.utc).date().isoformat()
        parts = PurePosixPath(relative).parts
        anchor = parts[0] if len(parts) > 1 else "."
        groups.setdefault((day, anchor), []).append(relative)
    if not groups:
        raise DiscoveryError(
            "no candidate files could be read for a modification-time fallback. "
            "Provide a rounds file (--rounds-file), use git history, or add round "
            "folders such as round-01/."
        )
    if len(groups) > max_rounds:
        raise _too_many(len(groups), max_rounds, "modification-time grouping")
    ordered = sorted(groups.items(), key=lambda item: (item[0][0], item[0][1]))
    ids = _format_ids(len(ordered))
    rounds: list[dict[str, Any]] = []
    for round_id, ((day, anchor), paths) in zip(ids, ordered):
        where = "the project root" if anchor == "." else f"folder '{anchor}'"
        title = (
            f"Files modified {day}"
            if anchor == "."
            else f"Files modified {day} in {anchor}"
        )
        rounds.append(
            {
                "id": round_id,
                "title": title,
                "paths": sorted(paths),
                "note": (
                    f"Modification-time fallback: {len(paths)} file(s) in {where} "
                    f"last modified on {day}."
                ),
                "source": {"kind": "mtime", "ref": anchor, "date": day},
            }
        )
    warnings = [
        "Round boundaries were inferred from file modification times; copied or "
        "checked-out files can reset those times, so the timeline may not reflect "
        "the research order.",
        "The inferred timeline is low confidence and requires explicit confirmation "
        "before an audit will run.",
    ]
    if accept_inferred:
        warnings[-1] = (
            "The low-confidence modification-time timeline was accepted explicitly "
            "(accept_inferred=True)."
        )
    assumptions = [
        "Files sharing a modification date and top-level folder belong to the same "
        "research round.",
        "Rounds are ordered by those modification dates.",
    ]
    if accept_inferred:
        assumptions.append(
            "The low-confidence inferred timeline was accepted explicitly "
            "(accept_inferred=True)."
        )
    return {
        "method": "mtime",
        "confidence": "low",
        "requires_confirmation": not accept_inferred,
        "rounds": rounds,
        "warnings": warnings,
        "assumptions": assumptions,
        "summary": (
            f"Inferred {len(rounds)} round(s) from file modification dates "
            "(low confidence)."
        ),
    }


# ---------------------------------------------------------------------------
# Public entry point


def infer_rounds(
    project_root: str | Path,
    *,
    rounds_file: str | Path | None = None,
    accept_inferred: bool = False,
    max_rounds: int = DEFAULT_MAX_ROUNDS,
    strategy: str = "auto",
    now: Any = None,
    exclude_paths: Sequence[str] = (),
) -> dict[str, Any]:
    """Infer the research-round timeline for ``project_root``.

    Returns a JSON-safe dict with ``method``, ``confidence``,
    ``requires_confirmation``, ``rounds``, ``warnings``, ``assumptions`` and
    ``summary``.  Each round has ``id``, ``title``, ``paths``, ``note`` and
    ``source``; only ``id``, ``paths`` and ``note`` belong in an envelope's
    ``round_sources``.

    ``accept_inferred`` clears ``requires_confirmation`` for low-confidence
    timelines only (mtime, a single commit, a single round-like path, or
    ambiguously ordered date-stamped work directories); it never promotes the
    confidence level.  ``infer_rounds`` itself returns
    candidates even when confirmation is required; the monitor decides whether
    to audit them.

    Raises :class:`DiscoveryError` when no candidates can be inferred, a
    rounds file is invalid, or a limit is exceeded.
    """
    root = _validate_root(project_root)
    max_rounds_value = _validate_max_rounds(max_rounds)
    chosen_strategy = _validate_strategy(strategy)
    current = _coerce_now(now)
    exclude_prefixes = _normalize_exclusions(exclude_paths)

    # A declared rounds file is the highest-priority source, regardless of the
    # strategy; the strategy only chooses among inferred methods.
    if rounds_file is not None:
        return _declared_rounds(
            root,
            rounds_file,
            exclude_prefixes=exclude_prefixes,
            max_rounds=max_rounds_value,
        )
    if chosen_strategy == "declared":
        raise DiscoveryError(
            "strategy='declared' requires a rounds file; pass rounds_file=... "
            "or use strategy='auto'"
        )

    if chosen_strategy == "git":
        repo = _inspect_git(root)
        if repo is None:
            raise DiscoveryError(
                "no usable git history was found for this project (git may be "
                "unavailable, the directory may not be a work tree, or it may have "
                "no commits). Initialize a git repository and commit once per round, "
                "or use --rounds-file / explicit round folders."
            )
        files = _list_files(root, exclude_prefixes)
        result = _git_rounds_result(
            repo,
            root,
            files,
            exclude_prefixes=exclude_prefixes,
            accept_inferred=accept_inferred,
            max_rounds=max_rounds_value,
        )
        if result is None:
            raise DiscoveryError(
                "the git history contains no research round (every commit only "
                "touched excluded or hidden paths). Use --rounds-file or explicit "
                "round folders."
            )
        return result

    if chosen_strategy == "round-paths":
        files = _list_files(root, exclude_prefixes)
        candidates = _detect_round_paths(root, files)
        return _round_paths_result(
            candidates,
            root=root,
            accept_inferred=accept_inferred,
            max_rounds=max_rounds_value,
        )

    if chosen_strategy == "dated-workdirs":
        files = _list_files(root, exclude_prefixes)
        dated = _dated_workdir_markers(root, files)
        return _dated_workdirs_result(
            dated,
            accept_inferred=accept_inferred,
            max_rounds=max_rounds_value,
        )

    if chosen_strategy == "mtime":
        files = _list_files(root, exclude_prefixes)
        return _mtime_rounds(
            root,
            files,
            now=current,
            accept_inferred=accept_inferred,
            max_rounds=max_rounds_value,
        )

    # Auto mode, in approved priority order.
    files = _list_files(root, exclude_prefixes)
    repo = _inspect_git(root)
    candidates = _detect_round_paths(root, files)
    dated = _dated_workdir_markers(root, files)

    if repo is not None and len(repo["commits"]) >= 2:
        extra_warnings: list[str] = []
        if len(repo["commits"]) > max_rounds_value:
            # A very large commit history can hide an explicit research-round
            # structure (for example round_01..round_05 directories in a repo
            # with hundreds of housekeeping commits).  Prefer an explicit
            # round-path or dated-workdir timeline when one is available rather
            # than failing on the Git commit cap.
            if len(candidates) >= 2:
                result = _round_paths_result(
                    candidates,
                    root=root,
                    accept_inferred=accept_inferred,
                    max_rounds=max_rounds_value,
                )
                result["warnings"].append(
                    f"Git history has more than {max_rounds_value} commit(s), which "
                    f"exceeds max_rounds={max_rounds_value}; using "
                    f"{len(candidates)} explicit round-like path(s) instead. "
                    "Pass --round-strategy git with a higher max_rounds or a "
                    "--rounds-file to inspect the commit timeline."
                )
                return result
            if len(dated) >= 2:
                result = _dated_workdirs_result(
                    dated,
                    root=root,
                    accept_inferred=accept_inferred,
                    max_rounds=max_rounds_value,
                )
                result["warnings"].append(
                    f"Git history has more than {max_rounds_value} commit(s), which "
                    f"exceeds max_rounds={max_rounds_value}; using "
                    f"{len(dated)} date-stamped work director(ies) instead. "
                    "Pass --round-strategy git with a higher max_rounds or a "
                    "--rounds-file to inspect the commit timeline."
                )
                return result
            raise _too_many(
                max_rounds_value + 1,
                max_rounds_value,
                "git history",
            )
        if candidates:
            extra_warnings.append(
                f"Both git history ({len(repo['commits'])} commit(s)) and "
                f"{len(candidates)} round-like path(s) were detected; using git "
                "history because commits provide an explicit chronological activity "
                "record. Review the proposed boundaries; commits may not equal "
                "research rounds."
            )
        result = _git_rounds_result(
            repo,
            root,
            files,
            exclude_prefixes=exclude_prefixes,
            accept_inferred=accept_inferred,
            max_rounds=max_rounds_value,
            force_warnings=extra_warnings,
        )
        if result is not None:
            return result

    if len(candidates) >= 2:
        result = _round_paths_result(
            candidates,
            root=root,
            accept_inferred=accept_inferred,
            max_rounds=max_rounds_value,
        )
        if repo is not None:
            result["warnings"].append(
                "A git repository with a single commit was also found; using the "
                "explicit round-like paths instead."
            )
        return result

    if len(dated) >= 2:
        result = _dated_workdirs_result(
            dated,
            accept_inferred=accept_inferred,
            max_rounds=max_rounds_value,
        )
        if candidates:
            result["warnings"].append(
                "A single round-like path was also found; using the date-stamped "
                "work directories instead."
            )
        if repo is not None:
            result["warnings"].append(
                "A git repository with a single commit was also found; using the "
                "date-stamped work directories instead."
            )
        return result

    if len(candidates) == 1:
        result = _round_paths_result(
            candidates,
            root=root,
            accept_inferred=accept_inferred,
            max_rounds=max_rounds_value,
        )
        if repo is not None:
            result["warnings"].append(
                "A git repository with a single commit was also found; using the "
                "single round-like path instead."
            )
        return result

    if repo is not None:
        result = _git_rounds_result(
            repo,
            root,
            files,
            exclude_prefixes=exclude_prefixes,
            accept_inferred=accept_inferred,
            max_rounds=max_rounds_value,
        )
        if result is not None:
            return result

    if not files:
        raise DiscoveryError(
            f"no rounds could be inferred for {root}: no declared rounds file, no "
            "round-like paths, no git history, and no packable files for a "
            "modification-time fallback. Provide --rounds-file (JSON list of "
            '{"id", "paths", "note"?}), initialize a git repository with one commit '
            "per research round, or organize files into round folders such as "
            "round-01/."
        )
    return _mtime_rounds(
        root,
        files,
        now=current,
        accept_inferred=accept_inferred,
        max_rounds=max_rounds_value,
    )
