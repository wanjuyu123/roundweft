"""Release guard: tracked public files must not contain private material.

The local development checkout keeps private case material and internal review
notes outside the public tree.  This test is a safety net for the public export:
it scans the tracked file list for absolute local paths, private project terms,
and internal-only directories.  It is skipped when Git metadata is unavailable.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BINARY_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".pdf",
    ".zip",
    ".pyc",
    ".gz",
    ".whl",
}
INTERNAL_PREFIXES = (
    "docs/research/",
    "docs/superpowers/",
    "docs/validation/",
    "private-" + "data/",
)
DISALLOWED = (
    ("absolute Windows user path", re.compile(r"[A-Za-z]:[\\/]Users[\\/]", re.IGNORECASE)),
    ("absolute Unix home path", re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+/")),
    ("local workspace name", re.compile(r"default[-]workspace", re.IGNORECASE)),
    ("private data directory", re.compile(r"private[-]data", re.IGNORECASE)),
)
# Supply private patterns at release time, outside the distributed source.
LOCAL_RULE = os.environ.get("ROUNDWEFT_PRIVATE_PATTERN")
if LOCAL_RULE:
    DISALLOWED += (("private identifier", re.compile(LOCAL_RULE, re.IGNORECASE)),)


def tracked_files() -> list[str]:
    git = shutil.which("git")
    if git is None or not (ROOT / ".git").exists():
        return []
    result = subprocess.run(
        [git, "ls-files", "-z"],
        cwd=ROOT,
        capture_output=True,
        timeout=60,
    )
    if result.returncode != 0:
        return []
    return [item for item in result.stdout.decode("utf-8").split("\0") if item]


class PublicTreePrivacyTests(unittest.TestCase):
    def setUp(self):
        self.files = tracked_files()
        if not self.files:
            self.skipTest("tracked file list is unavailable (not a Git checkout)")

    def test_no_internal_research_or_validation_directories_are_tracked(self):
        tracked_internal = [
            path
            for path in self.files
            if any(path.startswith(prefix) for prefix in INTERNAL_PREFIXES)
        ]
        self.assertEqual(
            tracked_internal,
            [],
            "internal review/research material must stay outside the public tree",
        )

    def test_no_absolute_local_paths_or_private_terms_in_tracked_text(self):
        findings: list[str] = []
        for relative in self.files:
            if Path(relative).suffix.lower() in BINARY_SUFFIXES:
                continue
            path = ROOT / relative
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for label, pattern in DISALLOWED:
                for match in pattern.finditer(text):
                    line = text.count("\n", 0, match.start()) + 1
                    findings.append(f"{relative}:{line}: {label}")
                    break
        self.assertEqual(
            findings,
            [],
            "tracked public files contain local/private material:\n"
            + "\n".join(findings[:30]),
        )


if __name__ == "__main__":
    unittest.main()
