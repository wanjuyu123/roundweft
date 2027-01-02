"""Path checks shared by the project and snapshot readers."""
from __future__ import annotations

import stat
from pathlib import Path


def is_redirect(path: Path) -> bool:
    """Reject symlinks and Windows name surrogates, including junctions on 3.11."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(info.st_mode):
        return True
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        tag = getattr(info, "st_reparse_tag", 0)
        return not tag or bool(tag & 0x20000000)
    return False


def unsafe_member(root: Path, path: Path) -> bool:
    """Check each component, including parents of explicit and Git paths."""
    try:
        parts = path.relative_to(root).parts
        current = root
        for part in parts:
            current = current / part
            if part == ".." or is_redirect(current):
                return True
        return not path.resolve().is_relative_to(root.resolve())
    except (OSError, ValueError, RuntimeError):
        return True


def protect_local_state(state: Path) -> None:
    """Keep generated private state out of normal Git adds, without editing the project."""
    if state.name != ".roundweft":
        return
    if is_redirect(state):
        raise OSError("Refusing a linked state directory")
    state.mkdir(parents=True, exist_ok=True)
    ignore = state / ".gitignore"
    try:
        with ignore.open("x", encoding="ascii", newline="\n") as f:
            f.write("*\n")
    except FileExistsError:
        if is_redirect(ignore) or not ignore.is_file():
            raise OSError("Invalid state ignore file")
