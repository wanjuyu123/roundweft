"""Preflight privacy inspection for historical round evidence.

The Semantic monitor materialises each Git round's selected material at that
round's commit (``round-evidence.json``).  Those views are what make L2/L3
verification round-specific, but they also mean that content which was later
changed or deleted from the working tree can still be sent to an external
auditor.  This module keeps two things separate:

``summarize_history_scope(round_evidence)``
    Report *what* material the historical views contain: rounds, file counts,
    total bytes and the material categories ``code``, ``notes-paper``,
    ``tables`` and ``config-other``.  The summary is path/extension based and
    never reads file content.
``scan_round_evidence(round_evidence)``
    Run a pattern-based sensitive-content scan over every text-like file in
    the available historical views (plus their paths), returning masked
    findings only.  Raw matched values are never returned, written or logged.

The module is intentionally pure with respect to disclosure policy: it does
not decide whether historical evidence may be sent to an external model.  The
monitor resolves authorization flags/environment variables and applies that
policy before invoking an auditor; local L2/L3 verification keeps using the
full historical views either way.

Scan scope and limits
---------------------
* Only files that actually exist inside each available round's ``files_root``
  are read; paths are re-checked to stay inside that root.  Symlinks are
  skipped.
* Files larger than :data:`SCAN_MAX_BYTES` (2 MiB) are scanned only up to the
  cap and listed in ``truncated_files``.
* Obvious binary files (known binary extensions or a NUL byte in the first
  8 KiB) are not content-scanned; they are listed in ``skipped_binary_files``.
  Path-based checks still apply to them.
* Findings are aggregated per file.  Repeated matches on the same line are
  deduplicated, at most :data:`MAX_FINDING_MATCHES` match previews are stored
  per file, and at most :data:`MAX_LINE_NUMBERS` line numbers are listed;
  ``truncated`` and ``finding_truncations`` report any cap.
* This is a heuristic preflight, not a data-loss-prevention system.  It does
  not detect every secret, PII or confidential term, and it cannot inspect
  images, PDFs or other binaries.
"""

from __future__ import annotations

from .boundaries import is_redirect

import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from .material import classify_material
from .safety import advisory_keywords, matches_default_sensitive

HISTORY_PRIVACY_VERSION = "0.1"
KIND = "history_privacy"
SCAN_KIND = "history_privacy_scan"
SCOPE_KIND = "history_privacy_scope"

#: Environment overrides for the two disclosure flags.  Truthy values are
#: ``1``, ``true`` and ``yes`` (case-insensitive); production leaves them unset.
ENV_ALLOW_HISTORICAL_MODEL_ACCESS = "ROUNDWEFT_ALLOW_HISTORICAL_MODEL_ACCESS"
ENV_ALLOW_SENSITIVE_HISTORY = "ROUNDWEFT_ALLOW_SENSITIVE_HISTORY"

#: Material categories reported in the preflight scope.
MATERIAL_CATEGORIES = ("code", "notes-paper", "tables", "config-other")

#: Sensitive-content categories reported by the scan.
SENSITIVE_CATEGORIES = ("credentials", "personal_data", "confidential")

#: Per-file scanning cap and finding cap.
SCAN_MAX_BYTES = 2 * 1024 * 1024
MAX_FINDING_MATCHES = 20
MAX_LINE_NUMBERS = 8
MAX_PREVIEWS_IN_SUMMARY = 5
MAX_DISCLOSED_PATHS = 10

#: Path advisory keywords from :mod:`roundweft.safety` that describe people or
#: personal material (in addition to ordinary confidential keywords).
_PERSONAL_PATH_KEYWORDS = frozenset(
    {
        "participant",
        "interview",
        "transcript",
        "consent",
        "pii",
        "personal",
        "隐私",
        "访谈",
        "受试者",
        "个人",
    }
)

#: Obvious binary extensions; content is never scanned for these.  They still
#: participate in path-based checks and in the material-scope counts.
_BINARY_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".webp",
        ".tif",
        ".tiff",
        ".ico",
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".odt",
        ".ods",
        ".odp",
        ".zip",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".tar",
        ".jar",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".bin",
        ".dat",
        ".pickle",
        ".pkl",
        ".joblib",
        ".npy",
        ".npz",
        ".parquet",
        ".feather",
        ".arrow",
        ".sqlite",
        ".sqlite3",
        ".db",
        ".h5",
        ".hdf5",
        ".mat",
        ".sav",
        ".dta",
        ".rds",
        ".rdata",
        ".rda",
        ".mp3",
        ".wav",
        ".flac",
        ".mp4",
        ".mov",
        ".avi",
        ".mkv",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
    }
)

#: Static limitations carried by every scan report.  Dynamic limitations about
#: truncated/unreadable files are appended when they occur.
SCAN_LIMITATIONS: tuple[str, ...] = (
    "Pattern-based scan, not exhaustive: it does not detect all secrets, PII or "
    "confidential material, and a clean report does not prove content is safe to disclose.",
    "Only text-like files in the available historical round views are scanned; "
    "obvious binary files and NUL-containing content are skipped.",
    "Files are scanned only up to the first 2 MiB; matches after the cap are not seen.",
    "Only files materialised in the available historical round views are inspected; "
    "indexed-only, excluded and non-selected paths are not read.",
    "Path-based matches use the default sensitive-name patterns and advisory keywords "
    "from roundweft.safety; a path match alone does not prove the file contains a secret.",
    "Masked previews show at most the first three characters of a matched token and "
    "are not sufficient to reconstruct it; findings are review hints, not judgments.",
)

SCOPE_LIMITATIONS: tuple[str, ...] = (
    "Counts cover files materialised in available historical round views only; "
    "current-snapshot fallback and unavailable rounds have no historical files.",
    "Material categories are path/extension based: code, notes-paper, tables and "
    "config-other (configuration, figures, archives, media, binaries and unclassified files).",
)


class HistoryPrivacyError(ValueError):
    """Raised when history scope or scan input is malformed."""


# ---------------------------------------------------------------------------
# Path and file helpers

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _safe_relative(value: Any) -> str | None:
    """Return a clean forward-slash relative path, or ``None`` when unsafe."""
    if not isinstance(value, str):
        return None
    text = value.strip().replace("\\", "/")
    if not text or any(ord(ch) < 32 for ch in text):
        return None
    while text.startswith("./"):
        text = text[2:]
    if (
        not text
        or text.startswith("/")
        or _DRIVE_RE.match(text)
        or _SCHEME_RE.match(text)
        or "://" in text
    ):
        return None
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return None
    return "/".join(parts)


def _requested_round_ids(
    rounds_map: Mapping[str, Any], round_ids: Sequence[str] | None
) -> list[str]:
    if round_ids is None:
        return [str(key) for key in rounds_map]
    if isinstance(round_ids, str):
        values = [round_ids]
    else:
        values = [str(item) for item in round_ids]
    return list(dict.fromkeys(values))


def _round_map(round_evidence: Any) -> Mapping[str, Any]:
    if not isinstance(round_evidence, Mapping):
        return {}
    rounds = round_evidence.get("rounds")
    return rounds if isinstance(rounds, Mapping) else {}


def _iter_round_files(root: Path) -> list[tuple[str, Path, int]]:
    """List regular files under ``root`` as ``(relative, resolved, size)``.

    Symlinks are skipped so a historical view cannot point the scanner outside
    its own ``files_root``.  The returned paths are sorted by relative path.
    """
    try:
        if is_redirect(root):
            return []
        root_resolved = root.resolve()
    except OSError:
        return []
    if not root_resolved.is_dir():
        return []
    found: list[tuple[str, Path, int]] = []
    for dirpath, dirnames, filenames in os.walk(root_resolved, followlinks=False):
        dirnames[:] = sorted(n for n in dirnames if not is_redirect(Path(dirpath) / n))
        for name in sorted(filenames):
            candidate = Path(dirpath) / name
            try:
                if is_redirect(candidate):
                    continue
                relative = candidate.relative_to(root_resolved).as_posix()
                safe = _safe_relative(relative)
                if safe is None:
                    continue
                target = candidate.resolve()
                target.relative_to(root_resolved)
                if not target.is_file():
                    continue
                size = target.stat().st_size
            except (OSError, ValueError):
                continue
            found.append((safe, target, int(size)))
    found.sort(key=lambda item: item[0])
    return found


def _material_category(relative: str) -> str:
    material = classify_material(relative)
    if material == "code":
        return "code"
    if material == "research_record":
        return "notes-paper"
    if material == "result_table":
        return "tables"
    return "config-other"


def _empty_category_counts() -> dict[str, int]:
    return {category: 0 for category in SENSITIVE_CATEGORIES}


def _empty_category_sizes() -> dict[str, dict[str, int]]:
    return {
        category: {"files": 0, "bytes": 0} for category in MATERIAL_CATEGORIES
    }


# ---------------------------------------------------------------------------
# Material scope

def summarize_history_scope(
    round_evidence: Any, *, round_ids: Sequence[str] | None = None
) -> dict[str, Any]:
    """Summarize the material in available historical round views.

    ``round_ids`` restricts the summary to the rounds that would actually be
    sent to an external auditor (incremental audits send only the new suffix).
    The result is JSON-safe and path/extension based; no file content is read.
    """
    rounds_map = _round_map(round_evidence)
    requested = _requested_round_ids(rounds_map, round_ids)
    categories = _empty_category_sizes()
    rounds_out: dict[str, Any] = {}
    available: list[str] = []
    unavailable: list[str] = []
    total_files = 0
    total_bytes = 0

    for rid in requested:
        entry = rounds_map.get(rid)
        if not isinstance(entry, Mapping) or not entry.get("available"):
            unavailable.append(rid)
            reason = (
                entry.get("reason")
                if isinstance(entry, Mapping)
                else "round is not present in the round evidence"
            )
            rounds_out[rid] = {
                "available": False,
                "reason": reason,
                "files": 0,
                "bytes": 0,
                "categories": _empty_category_sizes(),
            }
            continue
        raw_root = entry.get("files_root")
        root = Path(raw_root) if isinstance(raw_root, str) and raw_root else None
        files = _iter_round_files(root) if root is not None else []
        if root is None or not root.is_dir():
            # A marked-available view whose files root is missing cannot be
            # summarized; report it as unavailable rather than as empty.
            unavailable.append(rid)
            rounds_out[rid] = {
                "available": False,
                "reason": "historical files_root is missing or not a directory",
                "files": 0,
                "bytes": 0,
                "categories": _empty_category_sizes(),
            }
            continue
        per_round = _empty_category_sizes()
        round_bytes = 0
        for relative, _target, size in files:
            category = _material_category(relative)
            per_round[category]["files"] += 1
            per_round[category]["bytes"] += size
            categories[category]["files"] += 1
            categories[category]["bytes"] += size
            round_bytes += size
        available.append(rid)
        total_files += len(files)
        total_bytes += round_bytes
        rounds_out[rid] = {
            "available": True,
            "reason": None,
            "files": len(files),
            "bytes": round_bytes,
            "categories": per_round,
        }

    return {
        "scope_version": HISTORY_PRIVACY_VERSION,
        "kind": SCOPE_KIND,
        "round_ids": list(requested),
        "available_round_ids": available,
        "unavailable_round_ids": unavailable,
        "file_count": total_files,
        "total_bytes": total_bytes,
        "categories": categories,
        "rounds": rounds_out,
        "limitations": list(SCOPE_LIMITATIONS),
    }


# ---------------------------------------------------------------------------
# Sensitive-content patterns

# (kind, category, compiled regex).  Every match is masked before it is
# exposed; the raw matched text is used only as an in-memory deduplication key.
_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    # -- credentials -----------------------------------------------------
    (
        "private_key_header",
        "credentials",
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"),
    ),
    (
        "aws_access_key",
        "credentials",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ),
    (
        "github_token",
        "credentials",
        re.compile(
            r"\b(?:ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|"
            r"ghu_[A-Za-z0-9]{20,}|ghs_[A-Za-z0-9]{20,}|"
            r"ghr_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"
        ),
    ),
    (
        "slack_token",
        "credentials",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    ),
    (
        "google_api_key",
        "credentials",
        re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    ),
    (
        "authorization_bearer",
        "credentials",
        re.compile(
            r"(?i)\bAuthorization\s*:\s*Bearer\s+[A-Za-z0-9._~+/=-]{8,}"
        ),
    ),
    (
        "credential_assignment",
        "credentials",
        re.compile(
            r"""(?ix)
            ["']?
            \b
            [A-Za-z0-9_.-]{0,64}
            (?:password|passwd|secret|api[_-]?key|access[_-]?key|token)
            ["']?
            \s*(?:=|:|=>|:=)\s*
            ["']?
            (?P<value>[^\s"'`,;]{8,})
            """
        ),
    ),
    # -- personal data ---------------------------------------------------
    (
        "email_address",
        "personal_data",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "cn_mobile_phone",
        "personal_data",
        re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    ),
    (
        "cn_resident_id",
        "personal_data",
        re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
    ),
    (
        "phone_international",
        "personal_data",
        re.compile(
            r"(?<![\d+])\+\d{1,3}[\s.-]?(?:\(\d{1,4}\)[\s.-]?)?"
            r"\d{2,4}[\s.-]\d{3,4}(?:[\s.-]\d{2,4})?(?!\d)"
        ),
    ),
    (
        "phone_local",
        "personal_data",
        re.compile(
            r"(?<!\d)(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?!\d)"
        ),
    ),
    (
        "phone_cn_landline",
        "personal_data",
        re.compile(r"(?<!\d)0\d{2,3}[\s-]\d{7,8}(?!\d)"),
    ),
    (
        "cn_id_term",
        "personal_data",
        re.compile(r"身份证"),
    ),
    (
        "cn_phone_term",
        "personal_data",
        re.compile(r"手机号"),
    ),
    (
        "cn_address_term",
        "personal_data",
        re.compile(r"住址"),
    ),
    (
        "participant_term",
        "personal_data",
        re.compile(r"(?i)\bparticipants?\b"),
    ),
    (
        "interview_transcript_term",
        "personal_data",
        re.compile(r"(?i)\binterview\s+transcripts?\b"),
    ),
    (
        "consent_form_term",
        "personal_data",
        re.compile(r"(?i)\bconsent\s+forms?\b"),
    ),
    (
        "ssn_term",
        "personal_data",
        re.compile(r"(?i)\bSSN\b"),
    ),
    (
        "social_security_number_term",
        "personal_data",
        re.compile(r"(?i)\bsocial\s+security\s+numbers?\b"),
    ),
    # -- confidential / internal ----------------------------------------
    (
        "confidential_term",
        "confidential",
        re.compile(r"(?i)\bconfidential\b"),
    ),
    (
        "private_term",
        "confidential",
        re.compile(r"(?i)\bprivate\b"),
    ),
    (
        "do_not_distribute",
        "confidential",
        re.compile(r"(?i)\bdo[\s-]+not[\s-]+distribute\b"),
    ),
    (
        "internal_use_only",
        "confidential",
        re.compile(r"(?i)\binternal[\s-]+use[\s-]+only\b"),
    ),
    (
        "not_for_distribution",
        "confidential",
        re.compile(r"(?i)\bnot[\s-]+for[\s-]+distribution\b"),
    ),
    (
        "embargo_term",
        "confidential",
        re.compile(r"(?i)\bembargo(?:ed)?\b"),
    ),
    (
        "unpublished_term",
        "confidential",
        re.compile(r"(?i)\bunpublished\b"),
    ),
    (
        "secret_term",
        "confidential",
        re.compile(r"(?i)\bsecret\b"),
    ),
    (
        "cn_privacy_term",
        "confidential",
        re.compile(r"隐私"),
    ),
    (
        "cn_confidential_term",
        "confidential",
        re.compile(r"保密|机密"),
    ),
    (
        "cn_internal_term",
        "confidential",
        re.compile(r"内部"),
    ),
    (
        "cn_unpublished_term",
        "confidential",
        re.compile(r"未发表"),
    ),
    (
        "cn_sensitive_term",
        "confidential",
        re.compile(r"敏感"),
    ),
)


def _mask_token(token: str) -> str:
    """Mask a matched token: first three characters plus an ellipsis.

    Tokens of three characters or fewer become only an ellipsis, so no full
    short token (for example ``SSN``) is ever echoed back.
    """
    cleaned = token.strip()
    if len(cleaned) <= 3:
        return "…"
    return cleaned[:3] + "…"


def _binary_suffix(relative: str) -> bool:
    return PurePosixPath(relative).suffix.casefold() in _BINARY_EXTENSIONS


def _looks_binary(data: bytes, relative: str) -> bool:
    if _binary_suffix(relative):
        return True
    return b"\x00" in data[:8192]


def _path_match_records(relative: str) -> list[dict[str, Any]]:
    """Return path-based match records for one historical file path."""
    records: list[dict[str, Any]] = []
    if matches_default_sensitive(relative):
        records.append(
            {
                "line": None,
                "category": "credentials",
                "kind": "sensitive_path_name",
                "masked": "path:default-sensitive-name",
            }
        )
    keywords = advisory_keywords(relative)
    if keywords:
        categories = {"confidential"}
        if any(keyword.casefold() in _PERSONAL_PATH_KEYWORDS for keyword in keywords):
            categories.add("personal_data")
        for category in SENSITIVE_CATEGORIES:
            if category in categories:
                records.append(
                    {
                        "line": None,
                        "category": category,
                        "kind": "advisory_path_keyword",
                        "masked": "path:advisory-keyword",
                    }
                )
    return records


def _scan_text(relative: str, text: str) -> list[dict[str, Any]]:
    """Return deduplicated content match records for one decoded file."""
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), 1):
        seen_on_line: set[tuple[str, str]] = set()
        for kind, category, pattern in _PATTERNS:
            for match in pattern.finditer(line):
                token = match.group(0)
                key = (kind, token)
                if key in seen_on_line:
                    continue
                seen_on_line.add(key)
                records.append(
                    {
                        "line": line_number,
                        "category": category,
                        "kind": kind,
                        "masked": _mask_token(token),
                    }
                )
    return records


def _build_finding(
    round_id: str,
    relative: str,
    records: Sequence[Mapping[str, Any]],
    *,
    content_scanned: bool,
) -> dict[str, Any]:
    categories = {
        str(record.get("category"))
        for record in records
        if record.get("category") in SENSITIVE_CATEGORIES
    }
    kinds: set[str] = set()
    line_numbers: list[int] = []
    line_numbers_truncated = False
    previews: list[dict[str, Any]] = []
    seen_masked: list[str] = []
    total_matches = 0
    for record in records:
        total_matches += 1
        kind = str(record.get("kind") or "match")
        kinds.add(kind)
        line = record.get("line")
        if isinstance(line, int):
            if line not in line_numbers:
                if len(line_numbers) < MAX_LINE_NUMBERS:
                    line_numbers.append(line)
                else:
                    line_numbers_truncated = True
        masked = str(record.get("masked") or "…")
        if len(previews) < MAX_FINDING_MATCHES:
            previews.append(
                {
                    "line": line if isinstance(line, int) else None,
                    "category": record.get("category"),
                    "kind": kind,
                    "masked": masked,
                }
            )
        if len(seen_masked) < MAX_PREVIEWS_IN_SUMMARY and masked not in seen_masked:
            seen_masked.append(masked)

    ordered_categories = [
        category for category in SENSITIVE_CATEGORIES if category in categories
    ]
    return {
        "round_id": round_id,
        "path": relative,
        "categories": ordered_categories,
        "kinds": sorted(kinds),
        "line_numbers": sorted(line_numbers),
        "line_numbers_truncated": line_numbers_truncated,
        "masked_preview": " | ".join(seen_masked) if seen_masked else "…",
        "previews": previews,
        "total_matches": total_matches,
        "reported_matches": len(previews),
        "truncated": total_matches > MAX_FINDING_MATCHES,
        "content_scanned": bool(content_scanned),
    }


# ---------------------------------------------------------------------------
# Sensitive-content scan

def scan_round_evidence(
    round_evidence: Any, *, round_ids: Sequence[str] | None = None
) -> dict[str, Any]:
    """Scan historical round views for sensitive content; return masked data.

    ``round_ids`` restricts the scan to the rounds that would actually be sent
    to an external auditor.  Findings are aggregated per file and contain only
    the round id, safe relative path, categories, kinds, first line numbers,
    masked previews and match counts.  The full matched text is never returned.
    """
    rounds_map = _round_map(round_evidence)
    requested = _requested_round_ids(rounds_map, round_ids)

    scanned_rounds: list[str] = []
    skipped_rounds: list[str] = []
    findings: list[dict[str, Any]] = []
    rounds_out: dict[str, Any] = {}
    category_counts = _empty_category_counts()
    category_match_counts = _empty_category_counts()
    skipped_binary: list[dict[str, str]] = []
    truncated_files: list[dict[str, Any]] = []
    unreadable_files: list[dict[str, str]] = []
    finding_truncations: list[dict[str, Any]] = []
    scanned_files = 0
    scanned_bytes = 0

    for rid in requested:
        entry = rounds_map.get(rid)
        if not isinstance(entry, Mapping) or not entry.get("available"):
            skipped_rounds.append(rid)
            continue
        raw_root = entry.get("files_root")
        if not isinstance(raw_root, str) or not raw_root:
            skipped_rounds.append(rid)
            continue
        root = Path(raw_root)
        if not root.is_dir():
            skipped_rounds.append(rid)
            continue

        scanned_rounds.append(rid)
        round_files_scanned = 0
        round_bytes_scanned = 0
        round_findings = 0
        round_categories = _empty_category_counts()
        files = _iter_round_files(root)
        for relative, target, _size in files:
            records = _path_match_records(relative)
            content_scanned = False
            data: bytes | None = None
            truncated = False
            if _binary_suffix(relative):
                skipped_binary.append({"round_id": rid, "path": relative})
            else:
                try:
                    with target.open("rb") as stream:
                        data = stream.read(SCAN_MAX_BYTES + 1)
                except OSError:
                    unreadable_files.append({"round_id": rid, "path": relative})
                    data = None
                if data is not None:
                    truncated = len(data) > SCAN_MAX_BYTES
                    if truncated:
                        data = data[:SCAN_MAX_BYTES]
                        truncated_files.append(
                            {
                                "round_id": rid,
                                "path": relative,
                                "scanned_bytes": len(data),
                                "limit_bytes": SCAN_MAX_BYTES,
                            }
                        )
                    if _looks_binary(data, relative):
                        skipped_binary.append({"round_id": rid, "path": relative})
                    else:
                        text = data.decode("utf-8-sig", errors="replace")
                        records.extend(_scan_text(relative, text))
                        content_scanned = True
                        scanned_files += 1
                        scanned_bytes += len(data)
                        round_files_scanned += 1
                        round_bytes_scanned += len(data)

            if not records:
                continue
            finding = _build_finding(
                rid, relative, records, content_scanned=content_scanned
            )
            findings.append(finding)
            round_findings += 1
            for category in finding["categories"]:
                category_counts[category] += 1
                round_categories[category] += 1
            for record in records:
                category = record.get("category")
                if category in category_match_counts:
                    category_match_counts[str(category)] += 1
            if finding["truncated"]:
                finding_truncations.append(
                    {
                        "round_id": rid,
                        "path": relative,
                        "total_matches": finding["total_matches"],
                        "reported_matches": finding["reported_matches"],
                    }
                )

        rounds_out[rid] = {
            "files": round_files_scanned,
            "total_files": len(files),
            "scanned_bytes": round_bytes_scanned,
            "findings": round_findings,
            "categories": round_categories,
        }

    limitations = list(SCAN_LIMITATIONS)
    if truncated_files:
        limitations.append(
            f"{len(truncated_files)} historical file(s) exceeded the "
            f"{SCAN_MAX_BYTES}-byte scan cap and were scanned only up to the cap."
        )
    if unreadable_files:
        limitations.append(
            f"{len(unreadable_files)} historical file(s) could not be read and were "
            "not content-scanned."
        )
    if finding_truncations:
        limitations.append(
            f"{len(finding_truncations)} finding(s) exceeded the "
            f"{MAX_FINDING_MATCHES}-match cap; total_matches records the full count."
        )

    return {
        "privacy_version": HISTORY_PRIVACY_VERSION,
        "kind": SCAN_KIND,
        "round_ids": list(requested),
        "scanned_rounds": scanned_rounds,
        "skipped_rounds": skipped_rounds,
        "scanned_files": scanned_files,
        "scanned_bytes": scanned_bytes,
        "categories": category_counts,
        "match_counts": category_match_counts,
        "findings": findings,
        "rounds": rounds_out,
        "skipped_binary_files": skipped_binary,
        "truncated_files": truncated_files,
        "unreadable_files": unreadable_files,
        "finding_truncations": finding_truncations,
        "limitations": limitations,
    }


# ---------------------------------------------------------------------------
# Human-readable preflight formatting (never includes raw matched values)

def _category_counts_text(counts: Mapping[str, Any], keys: Sequence[str]) -> str:
    return ", ".join(f"{key}={int(counts.get(key, 0) or 0)}" for key in keys)


def format_scope_summary(scope: Mapping[str, Any]) -> str:
    """Format a history scope for a user-facing preflight or error message."""
    rounds = scope.get("rounds") if isinstance(scope.get("rounds"), Mapping) else {}
    details: list[str] = []
    for rid, item in rounds.items():
        if isinstance(item, Mapping) and item.get("available"):
            details.append(f"{rid} ({int(item.get('files', 0) or 0)} file(s))")
    categories = scope.get("categories")
    categories = categories if isinstance(categories, Mapping) else {}
    category_text = ", ".join(
        f"{category}={int((categories.get(category) or {}).get('files', 0) or 0)}"
        if isinstance(categories.get(category), Mapping)
        else f"{category}=0"
        for category in MATERIAL_CATEGORIES
    )
    parts: list[str] = []
    if details:
        parts.append("round(s) " + ", ".join(details))
    parts.append(
        f"{int(scope.get('file_count', 0) or 0)} file(s), "
        f"{int(scope.get('total_bytes', 0) or 0)} byte(s)"
    )
    parts.append("material categories: " + category_text)
    return "; ".join(parts)


def format_scan_summary(
    scan: Mapping[str, Any], *, path_limit: int = MAX_DISCLOSED_PATHS
) -> str:
    """Format a masked scan summary for a user-facing preflight/error message.

    Only paths, categories, line numbers and counts are included; matched text
    (even masked previews) is deliberately left to the JSON artifact.
    """
    findings = scan.get("findings") if isinstance(scan.get("findings"), list) else []
    categories = scan.get("categories")
    categories = categories if isinstance(categories, Mapping) else {}
    category_text = _category_counts_text(categories, SENSITIVE_CATEGORIES)
    scanned_files = int(scan.get("scanned_files", 0) or 0)
    scanned_bytes = int(scan.get("scanned_bytes", 0) or 0)
    summary = (
        f"{len(findings)} finding(s) in {len(findings)} file(s); "
        f"scanned {scanned_files} text file(s), {scanned_bytes} byte(s); "
        f"categories: {category_text}. "
        f"Skipped binary files: {len(scan.get('skipped_binary_files') or [])}, "
        f"truncated: {len(scan.get('truncated_files') or [])}, "
        f"unreadable: {len(scan.get('unreadable_files') or [])}, "
        f"skipped rounds: {len(scan.get('skipped_rounds') or [])}"
    )
    limit = max(1, int(path_limit))
    incomplete = []
    for key, reason in (("skipped_binary_files", "binary"), ("truncated_files", "truncated"),
                        ("unreadable_files", "unreadable")):
        for entry in scan.get(key) or []:
            if isinstance(entry, Mapping):
                rid = str(entry.get("round_id") or "?")
                path = str(entry.get("path") or "?")
                # A filename may contain line breaks or terminal control characters.
                display = "".join(c if c.isprintable() else "?" for c in f"{rid}/{path}")
                incomplete.append(f"{display} [{reason}]")
    if incomplete:
        summary += ". Incomplete scans (round/path): " + ", ".join(incomplete[:limit])
        if len(incomplete) > limit:
            summary += f" (+{len(incomplete) - limit} more)"
    if not findings:
        return summary
    paths: list[str] = []
    for finding in findings[:limit]:
        if not isinstance(finding, Mapping):
            continue
        path = str(finding.get("path") or "?")
        cats = finding.get("categories")
        cat_text = "/".join(str(item) for item in cats) if isinstance(cats, list) else "?"
        lines = finding.get("line_numbers")
        line_text = ""
        if isinstance(lines, list) and lines:
            rendered = ", ".join(str(item) for item in lines)
            line_text = f"; lines {rendered}"
            if finding.get("line_numbers_truncated"):
                line_text += ", ..."
        paths.append(f"{path} [{cat_text}{line_text}]")
    if len(findings) > limit:
        paths.append(f"... (+{len(findings) - limit} more file(s))")
    return summary + "; paths: " + "; ".join(paths)


__all__ = [
    "HISTORY_PRIVACY_VERSION",
    "KIND",
    "SCAN_KIND",
    "SCOPE_KIND",
    "ENV_ALLOW_HISTORICAL_MODEL_ACCESS",
    "ENV_ALLOW_SENSITIVE_HISTORY",
    "MATERIAL_CATEGORIES",
    "SENSITIVE_CATEGORIES",
    "SCAN_MAX_BYTES",
    "MAX_FINDING_MATCHES",
    "MAX_LINE_NUMBERS",
    "SCAN_LIMITATIONS",
    "SCOPE_LIMITATIONS",
    "HistoryPrivacyError",
    "summarize_history_scope",
    "scan_round_evidence",
    "format_scope_summary",
    "format_scan_summary",
]
