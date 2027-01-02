"""Pack a research project into a read-only, hash-addressed evidence bundle."""

from __future__ import annotations

from .boundaries import is_redirect, unsafe_member

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from .material import (
    MaterialScopeError,
    normalize_profile,
    normalize_required_paths,
    select_material,
    validate_limits,
)
from .safety import (
    DEFAULT_EXCLUDES,
    ScopeError,
    DEFAULT_SENSITIVE_EXCLUDES,
    _collect_files,
    matches_any,
)

PACK_VERSION = "0.1"


class PackError(ValueError):
    """Raised when a project cannot be packed safely and completely."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _matches(relative: str, patterns: Sequence[str]) -> bool:
    return matches_any(relative, patterns)


def _collect(root: Path, include: Sequence[str], exclude: Sequence[str]) -> tuple[list[str], list[str]]:
    try:
        return _collect_files(root, include, exclude)
    except ScopeError as error:
        raise PackError(str(error)) from error


def _resolve_object_store(
    root: Path, output: Path, object_store: str | Path
) -> tuple[Path, str | None]:
    """Resolve and validate the dedup store path; return (path, project-relative)."""
    if isinstance(object_store, (str, bytes)) and not str(object_store).strip():
        raise PackError("object store path must not be empty")
    try:
        if is_redirect(Path(object_store)):
            raise PackError("Refusing a linked object store")
        store = Path(object_store).resolve()
    except (TypeError, OSError, ValueError) as error:
        raise PackError(f"object store is not a usable path: {object_store!r}") from error
    if store == root:
        raise PackError("object store must not be the project root")
    if store == output or output.is_relative_to(store) or store.is_relative_to(output):
        raise PackError(
            "pack output and object store must not overlap or contain each other"
        )
    if store.exists() and not store.is_dir():
        raise PackError(f"object store exists and is not a directory: {store}")
    relative = store.relative_to(root).as_posix() if store.is_relative_to(root) else None
    return store, relative


def _store_object(
    store: Path,
    digest: str,
    source: Path,
    expected_size: int,
    relative: str,
) -> bool:
    """Ensure a valid content-addressed object exists; return True if new.

    Existing objects are verified by size and SHA-256 before reuse.  A corrupt
    or non-regular entry is an error rather than something the snapshot could
    serve.  New objects are written to a temporary file in the same shard
    directory, verified, and atomically replaced into place.
    """
    shard = store / digest[:2]
    if is_redirect(shard):
        raise PackError("Refusing a linked object store shard")
    object_path = shard / digest
    if object_path.exists() or is_redirect(object_path):
        if is_redirect(object_path) or not object_path.is_file():
            raise PackError(
                f"object store entry is not a regular file: {digest[:12]}..."
            )
        try:
            actual_size = object_path.stat().st_size
            actual_digest = _sha256(object_path)
        except OSError as error:
            raise PackError(
                f"could not read object store entry for {relative}: "
                f"{error.strerror or error}"
            ) from error
        if actual_size != expected_size or actual_digest != digest:
            raise PackError(
                f"object store entry is corrupt for {relative}: expected sha256 "
                f"{digest} and size {expected_size}, found sha256 {actual_digest} "
                f"and size {actual_size}"
            )
        return False

    try:
        shard.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise PackError(
            f"could not create object store directory for {relative}: "
            f"{error.strerror or error}"
        ) from error

    handle, temporary_name = tempfile.mkstemp(
        prefix=f".{digest[:12]}-", suffix=".tmp", dir=shard
    )
    temporary = Path(temporary_name)
    try:
        try:
            stream = os.fdopen(handle, "wb")
        except OSError as error:
            os.close(handle)
            raise PackError(
                f"could not write object for {relative}: {error.strerror or error}"
            ) from error
        with stream:
            try:
                with source.open("rb") as input_stream:
                    for chunk in iter(lambda: input_stream.read(1024 * 1024), b""):
                        try:
                            stream.write(chunk)
                        except OSError as error:
                            raise PackError(
                                f"could not store object for {relative}: "
                                f"{error.strerror or error}"
                            ) from error
            except OSError as error:
                raise PackError(f"could not read {relative}: {error}") from error
            try:
                stream.flush()
                try:
                    os.fsync(stream.fileno())
                except OSError:
                    pass
            except OSError as error:
                raise PackError(
                    f"could not store object for {relative}: "
                    f"{error.strerror or error}"
                ) from error
        try:
            size = temporary.stat().st_size
            actual_digest = _sha256(temporary)
        except OSError as error:
            raise PackError(
                f"could not verify object for {relative}: "
                f"{error.strerror or error}"
            ) from error
        if size != expected_size or actual_digest != digest:
            raise PackError(f"source file changed while packing: {relative}")
        try:
            os.replace(temporary, object_path)
        except OSError as error:
            raise PackError(
                f"could not store object for {relative}: {error.strerror or error}"
            ) from error
        return True
    finally:
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass


def _probe_hardlinks(directory: Path) -> dict[str, object]:
    """Probe whether ``os.link`` works on the filesystem holding ``directory``.

    A tiny temporary file is created and linked inside a private temporary
    directory under ``directory``; everything is removed before returning.
    The probe result is informational and never changes pack behavior.
    """
    probe_dir: Path | None = None
    try:
        probe_dir = Path(
            tempfile.mkdtemp(prefix=".roundweft-link-probe-", dir=directory)
        )
        source = probe_dir / "source"
        target = probe_dir / "target"
        with source.open("wb") as stream:
            stream.write(b"roundweft hardlink probe\n")
        os.link(source, target)
        if not target.is_file() or target.stat().st_size != source.stat().st_size:
            raise OSError("hardlink probe target did not match the source")
    except (OSError, NotImplementedError, ValueError) as error:
        reason = (
            f"{type(error).__name__}: "
            f"{getattr(error, 'strerror', None) or error}"
        )
        return {"supported": False, "reason": reason}
    finally:
        if probe_dir is not None:
            shutil.rmtree(probe_dir, ignore_errors=True)
    return {"supported": True, "reason": None}


def _link_or_copy(
    object_path: Path, destination: Path, relative: str
) -> tuple[bool, str | None]:
    """Hardlink ``destination`` to the store object, falling back to a copy."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(object_path, destination)
        return True, None
    except (OSError, NotImplementedError) as error:
        try:
            shutil.copyfile(object_path, destination)
        except OSError as copy_error:
            raise PackError(
                f"could not copy snapshot file {relative}: "
                f"{copy_error.strerror or copy_error}"
            ) from copy_error
        reason = (
            f"{type(error).__name__}: "
            f"{getattr(error, 'strerror', None) or 'hardlink unavailable'}"
        )
        return False, reason


def _pack_deduplicated(
    root: Path,
    staging: Path,
    entries: Sequence[dict[str, object]],
    store: Path,
    warnings: list[str],
) -> dict[str, object]:
    """Store unique contents once and link snapshot files to store objects."""
    unique: dict[str, dict[str, object]] = {}
    for entry in entries:
        unique.setdefault(str(entry["sha256"]), entry)

    object_paths: dict[str, Path] = {}
    objects_new = 0
    objects_reused = 0
    bytes_new = 0
    bytes_reused = 0
    for digest, first in unique.items():
        relative = str(first["path"])
        created = _store_object(
            store,
            digest,
            root / relative,
            int(first["size"]),
            relative,
        )
        if created:
            objects_new += 1
            bytes_new += int(first["size"])
        else:
            objects_reused += 1
            bytes_reused += int(first["size"])
        object_paths[digest] = store / digest[:2] / digest

    files_linked = 0
    files_copied = 0
    bytes_linked = 0
    bytes_copied = 0
    fallback_reason: str | None = None
    for entry in entries:
        digest = str(entry["sha256"])
        relative = str(entry["path"])
        size = int(entry["size"])
        destination = staging / "files" / relative
        linked, reason = _link_or_copy(object_paths[digest], destination, relative)
        try:
            actual_size = destination.stat().st_size
            actual_digest = _sha256(destination)
        except OSError as error:
            raise PackError(
                f"could not verify snapshot file {relative}: "
                f"{error.strerror or error}"
            ) from error
        if actual_size != entry["size"] or actual_digest != digest:
            raise PackError(f"snapshot file hash mismatch while packing: {relative}")
        if linked:
            files_linked += 1
            bytes_linked += size
        else:
            files_copied += 1
            bytes_copied += size
            if fallback_reason is None:
                fallback_reason = reason
            warnings.append(
                f"hardlink unavailable for {relative}; stored a copy instead ({reason})"
            )

    logical_bytes = bytes_linked + bytes_copied
    bytes_written = bytes_new + bytes_copied
    return {
        "objects_new": objects_new,
        "objects_reused": objects_reused,
        "unique_objects": len(unique),
        "files_linked": files_linked,
        "files_copied": files_copied,
        "fallback": files_copied > 0,
        "fallback_reason": fallback_reason,
        "bytes_new": bytes_new,
        "bytes_reused": bytes_reused,
        "bytes_linked": bytes_linked,
        "bytes_copied": bytes_copied,
        "bytes_written": bytes_written,
        "bytes_avoided": logical_bytes - bytes_written,
    }


def pack_project(
    project_root: str | Path,
    out: str | Path,
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
    manifest_only: bool = False,
    case_id: str | None = None,
    object_store: str | Path | None = None,
    *,
    profile: str | None = None,
    max_file_bytes: int | None = None,
    budget_bytes: int | None = None,
    required_paths: Sequence[str] = (),
) -> dict[str, object]:
    """Copy selected project files and write a deterministic pack manifest.

    Source files are only read. Symlinks are skipped. The output directory must
    be outside the project root and either absent or empty.

    Material scope is opt-in for compatibility with earlier manifests: when
    ``profile``, ``max_file_bytes``, ``budget_bytes`` or ``required_paths`` is
    supplied, the selection rules of :mod:`roundweft.material` apply, only
    selected files are read, hashed and copied, and a ``material_scope`` block
    (with ``indexed_files`` metadata and handoff notes) is written to
    ``pack.json``.  Without those arguments the pre-0.0.10 scope and manifest
    key set are unchanged.

    ``profile`` is ``full`` (default when scope is active), ``research`` or
    ``auto``.  ``max_file_bytes`` and ``budget_bytes`` override the research
    defaults.  ``required_paths`` names files/directories (for example the
    monitor's declared round sources) whose candidate files are always
    selected even in the research profile; like explicit ``include`` matches,
    they are exempt from category, per-file and budget rules but never bypass
    sensitive, structural or user exclusions.

    When ``object_store`` is supplied, each distinct file content is stored
    once under ``<store>/<sha256[:2]>/<sha256>`` and snapshot files under
    ``out/files`` are hardlinks to those objects when the platform supports
    them; otherwise the snapshot file is copied and the fallback is recorded in
    ``warnings`` and ``manifest["dedup"]``.  The store and the output must not
    contain one another, and a store inside the project root must already be
    excluded by the effective exclude patterns (``.roundweft/**`` covers the
    default state directory, so ``<project>/.roundweft/objects`` is fine).

    The ``dedup`` block also reports storage cost: ``bytes_new`` (new unique
    object bytes), ``bytes_reused`` (existing object bytes reused),
    ``bytes_linked`` / ``bytes_copied`` (logical snapshot bytes served by
    hardlinks / copies), ``bytes_written`` (``bytes_new + bytes_copied``),
    ``bytes_avoided`` (logical snapshot bytes minus bytes written, which may
    be negative when copies were required) and ``hardlink_probe``
    (``{supported, reason}`` from a temporary probe on the staging filesystem,
    updated from the actual link outcome when files were packed).

    Dedup snapshots share inodes with store objects, so snapshot files must be
    treated as read-only: editing one in place also edits the store object and
    its other snapshots.  ``verify_pack`` and the next pack detect that as a
    corrupt object rather than serving altered bytes silently.
    """
    root = Path(project_root).resolve()
    if not root.is_dir():
        raise PackError(f"project root is not a directory: {project_root}")

    output = Path(out).resolve()
    if output == root or output.is_relative_to(root):
        raise PackError("pack output must be outside the research project root")
    if output.exists():
        if not output.is_dir():
            raise PackError(f"pack output exists and is not a directory: {output}")
        if any(output.iterdir()):
            raise PackError(f"pack output directory is not empty: {output}")

    try:
        requested_profile = normalize_profile(profile)
        validate_limits(max_file_bytes, budget_bytes)
        normalized_required = normalize_required_paths(root, required_paths)
    except MaterialScopeError as error:
        raise PackError(str(error)) from error
    scope_enabled = (
        profile is not None
        or max_file_bytes is not None
        or budget_bytes is not None
        or bool(normalized_required)
    )

    exclude_patterns = list(dict.fromkeys(list(DEFAULT_EXCLUDES) + list(exclude)))

    store_path: Path | None = None
    store_relative: str | None = None
    dedup: dict[str, object] | None = None
    if object_store is not None:
        store_path, store_relative = _resolve_object_store(root, output, object_store)
        if store_relative is not None:
            probe = f"{store_relative}/__roundweft_object_probe__"
            if not matches_any(probe, exclude_patterns):
                raise PackError(
                    "object store inside the project root must be excluded from "
                    "the snapshot; add an exclude pattern such as "
                    f"'{store_relative}/**'"
                )
        dedup = {
            "enabled": True,
            "store_inside_project": store_relative is not None,
            "store_relative": store_relative,
            "objects_new": 0,
            "objects_reused": 0,
            "unique_objects": 0,
            "files_linked": 0,
            "files_copied": 0,
            "fallback": False,
            "fallback_reason": None,
            "hardlink_probe": {
                "supported": False,
                "reason": "hardlink probe has not run",
            },
            "bytes_new": 0,
            "bytes_reused": 0,
            "bytes_linked": 0,
            "bytes_copied": 0,
            "bytes_written": 0,
            "bytes_avoided": 0,
        }

    include_patterns = list(include)
    files, warnings = _collect(root, include_patterns, exclude_patterns)
    material_scope: dict[str, object] | None = None
    if scope_enabled:
        try:
            files, material_scope = select_material(
                root,
                files,
                include=include_patterns,
                profile=requested_profile,
                max_file_bytes=max_file_bytes,
                budget_bytes=budget_bytes,
                required_paths=normalized_required,
            )
        except MaterialScopeError as error:
            raise PackError(str(error)) from error
        warnings = list(warnings) + list(material_scope["warnings"])

    entries: list[dict[str, object]] = []
    total_bytes = 0
    for relative in files:
        source = root / relative
        if unsafe_member(root, source):
            raise PackError(f"unsafe source path: {relative}")
        try:
            size = source.stat().st_size
            digest = _sha256(source)
        except OSError as error:
            raise PackError(f"could not read {relative}: {error}") from error
        entries.append({"path": relative, "sha256": digest, "size": size})
        total_bytes += size

    manifest: dict[str, object] = {
        "pack_version": PACK_VERSION,
        "case_id": case_id or root.name,
        "algorithm": "sha256",
        "file_count": len(entries),
        "total_bytes": total_bytes,
        "contents_copied": not manifest_only,
        "include": include_patterns,
        "exclude": exclude_patterns,
        "warnings": warnings,
        "files": entries,
    }
    if dedup is not None:
        manifest["dedup"] = dedup
    if material_scope is not None:
        manifest["material_scope"] = material_scope

    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}-", dir=output.parent))
    try:
        if store_path is not None:
            assert dedup is not None
            dedup["hardlink_probe"] = _probe_hardlinks(staging)
        if not manifest_only:
            if store_path is None:
                for entry in entries:
                    relative = str(entry["path"])
                    source = root / relative
                    destination = staging / "files" / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, destination)
                    if _sha256(destination) != entry["sha256"]:
                        raise PackError(f"copied file changed while packing: {relative}")
            else:
                assert dedup is not None
                dedup.update(
                    _pack_deduplicated(root, staging, entries, store_path, warnings)
                )
                if dedup["files_copied"]:
                    dedup["hardlink_probe"] = {
                        "supported": False,
                        "reason": dedup["fallback_reason"],
                    }
                elif dedup["files_linked"]:
                    dedup["hardlink_probe"] = {"supported": True, "reason": None}
        (staging / "pack.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if output.exists():
            output.rmdir()
        staging.replace(output)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return manifest


def verify_pack(
    pack_dir: str | Path, require_files: bool = True
) -> dict[str, object]:
    """Verify a snapshot and optionally require that the files were copied."""
    root = Path(pack_dir).resolve()
    if not root.is_dir():
        raise PackError(f"snapshot directory does not exist: {pack_dir}")
    manifest_path = root / "pack.json"
    if not manifest_path.is_file():
        raise PackError(f"snapshot has no pack.json: {pack_dir}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise PackError(f"could not read snapshot manifest: {error}") from error
    if not isinstance(manifest, dict):
        raise PackError("snapshot manifest must be a JSON object")

    errors: list[str] = []
    if manifest.get("algorithm") != "sha256":
        errors.append("snapshot algorithm must be sha256")
    entries = manifest.get("files")
    if not isinstance(entries, list):
        errors.append("snapshot manifest files must be a list")
        entries = []
    if require_files and manifest.get("contents_copied") is not True:
        errors.append(
            "snapshot is manifest-only; create a snapshot with file contents before auditing"
        )

    files_root = root / "files"
    expected: dict[str, dict[str, object]] = {}
    for index, entry in enumerate(entries):
        prefix = f"files[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{prefix} must be an object")
            continue
        relative = entry.get("path")
        digest = entry.get("sha256")
        size = entry.get("size")
        if not isinstance(relative, str) or not relative or relative.startswith("/") or "\\" in relative:
            errors.append(f"{prefix}.path must be a safe forward-slash relative path")
            continue
        if PurePosixPath(relative).is_absolute() or ".." in PurePosixPath(relative).parts:
            errors.append(f"{prefix}.path must stay inside the snapshot")
            continue
        if relative in expected:
            errors.append(f"{prefix}.path is duplicated")
            continue
        if not isinstance(digest, str) or not isinstance(size, int) or size < 0:
            errors.append(f"{prefix} must contain sha256 and non-negative size")
            continue
        expected[relative] = entry

    indexed_paths: set[str] = set()
    material_scope = manifest.get("material_scope")
    if material_scope is not None:
        if not isinstance(material_scope, dict):
            errors.append("snapshot material_scope must be an object")
        else:
            indexed_entries = material_scope.get("indexed_files", [])
            if not isinstance(indexed_entries, list):
                errors.append("snapshot material_scope.indexed_files must be a list")
            else:
                for index, item in enumerate(indexed_entries):
                    if not isinstance(item, dict) or not isinstance(
                        item.get("path"), str
                    ):
                        errors.append(
                            f"material_scope.indexed_files[{index}] must contain a path"
                        )
                        continue
                    indexed_paths.add(item["path"])
    for relative in sorted(indexed_paths & set(expected)):
        errors.append(
            f"material_scope marks an indexed-only file as copied: {relative}"
        )

    if require_files:
        actual: set[str] = set()
        if is_redirect(files_root):
            raise PackError("snapshot files root is a link")
        if files_root.is_dir():
            for current, dirs, filenames in os.walk(files_root, followlinks=False):
                current_path = Path(current)
                for name in dirs:
                    if is_redirect((current_path / name)):
                        errors.append(
                            "snapshot contains a symlink directory: "
                            + (current_path / name).relative_to(files_root).as_posix()
                        )
                dirs[:] = [n for n in dirs if not is_redirect(current_path / n)]
                for name in filenames:
                    candidate = current_path / name
                    relative = candidate.relative_to(files_root).as_posix()
                    if is_redirect(candidate):
                        errors.append(f"snapshot contains a symlink file: {relative}")
                        continue
                    actual.add(relative)
        elif expected:
            errors.append("snapshot has no files directory")

        for relative, entry in expected.items():
            if unsafe_member(files_root, files_root / relative):
                errors.append(f"snapshot file resolves outside files/ or crosses a link: {relative}")
                continue
            candidate = (files_root / relative).resolve()
            try:
                candidate.relative_to(files_root.resolve())
            except ValueError:
                errors.append(f"snapshot file resolves outside files/: {relative}")
                continue
            if not candidate.is_file():
                errors.append(f"snapshot file is missing: {relative}")
                continue
            try:
                actual_size = candidate.stat().st_size
                actual_digest = _sha256(candidate)
            except OSError as error:
                errors.append(f"could not read snapshot file {relative}: {error}")
                continue
            if actual_size != entry["size"]:
                errors.append(f"snapshot file size changed: {relative}")
            if actual_digest != entry["sha256"]:
                errors.append(f"snapshot file hash changed: {relative}")

        unexpected = sorted(actual - set(expected))
        for relative in unexpected:
            errors.append(f"snapshot contains an unlisted file: {relative}")

    if errors:
        raise PackError("snapshot verification failed: " + "; ".join(errors))
    return manifest
