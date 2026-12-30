"""Pure documentation-risk signals for ignored / unmapped documentation changes.

Why this module exists
----------------------
Roundweft's change-impact layer deliberately ignores changes to recognized
documentation and project metadata (for example ``README.md``, ``CHANGELOG*``,
``CITATION*``, ``.github/**``) so that fixing a typo does not trigger an audit
model call.  That is a useful default, but a README can also gain a sentence
such as "due to sample leakage the baseline conclusion is retracted".  Such a
change is *unmapped*: no audited round source, cited evidence or claim state
refers to it, so the semantic layer would silently stay unchanged.

This module adds a model-free, read-only heuristic layer over the paths the
impact analysis already classified as ignored.  It does not decide whether a
research conclusion is true.  It only reports that newly added documentation
lines contain terms that a researcher may want to review, so that the report
can surface the semantic-layer gap and a caller (monitor / CLI) can offer a
strict/full re-audit.  No model, network or third-party dependency is used.

Public API
----------
``SIGNAL_VERSION``
    Schema version string for the returned entries (``"0.1"``).
``HIGH`` / ``MEDIUM`` / ``SEVERITIES``
    Severity constants: ``"high"`` and ``"medium"``.
``analyze_documentation_changes(ignored_changes, *, old_snapshot_root=None,
project_root=None) -> list[dict]``
    Analyze *only* the entries passed in.  ``ignored_changes`` is normally the
    ``ignored_changes`` list from :func:`roundweft.impact.analyze_change_impact`
    (each entry has at least ``path``, ``change``, ``reason``; entries may also
    carry ``rename`` metadata).  String entries are treated as ``modified``.
    Only entries whose path is recognized documentation/metadata (the same
    naming rules as the impact layer) and whose ``change`` is ``added`` or
    ``modified`` are read.  ``removed`` documentation is skipped because there
    are no newly added lines to inspect; a rename supplied as an added path
    plus ``rename`` metadata is compared with the renamed old file.
``is_documentation_path(path) -> bool``
    Whether a relative path is recognized documentation/metadata.
``has_high_risk_signal(signals) -> bool``
    Convenience predicate: ``True`` if any entry has severity ``"high"``.
    The CLI can use it to decide whether to force a full re-audit.

Returned entry shape (JSON-safe, deterministic order = input order)
-------------------------------------------------------------------
``{
    "path": "README.md",              # normalized forward-slash relative path
    "change": "added" | "modified",   # unknown/missing is treated as modified
    "severity": "high" | "medium",    # max severity among the matched terms
    "terms": ["sample leakage", ...], # matched surface forms, first-seen order
    "matched_lines": [
        {"line": 12, "text": "...", "terms": ["sample leakage", "withdrawn"]}
    ],
    "note": "...",                    # Chinese user-facing explanation/caveat
}``

Line numbers are 1-based in the *new* file.  Text is the stripped added line,
capped at ``MAX_LINE_CHARS`` characters.  ``matched_lines`` is empty only for
the uncertainty entry emitted when a recognized document's current content
cannot be read at all (severity ``"medium"``, ``terms == []``).

Diff semantics
--------------
For ``added`` files the whole current file is treated as added lines.  For
``modified`` files the old content is read from ``old_snapshot_root`` and a
line diff (:class:`difflib.SequenceMatcher`) selects only inserted lines and
the new side of replaced lines.  Terms already present in the old side of a
replaced line are not reported again, so fixing a typo on an existing
retraction sentence does not repeat the old terms.  This is still line based:
a phrase split across two new lines is not matched, and a semantic change
made only by *removing* a negation (for example "not invalid" -> "invalid")
can be missed because the term itself is not new.  See "Limitations".

If the old snapshot is unavailable, the old file is missing/unreadable, or
the old snapshot root is not supplied, a *modified* document is scanned in
full and any hit carries an explicit uncertainty note: existing text may be
re-flagged.  This is intentional: absence of an old snapshot must never be
silently treated as "no risky documentation change".  An ``added`` file needs
no old version.  For a same-content rename, when the old snapshot is absent,
a matching current SHA-256 and ``rename.sha256`` lets the analyzer skip the
file without re-flagging pre-existing text; a mismatch falls back to the full
scan with the uncertainty note.

Term detection
--------------
Matching is case-insensitive for English and literal for Chinese, with ASCII
word boundaries for English tokens.  Two severities are reported:

``high`` (material semantic-risk hints)
    ``sample leakage`` / ``data leakage`` (and ``leak``/``leaks``), ``retract``
    / ``retraction``, ``withdraw`` / ``withdrawn`` / ``withdrawal`` (with
    benign-usage exclusions), ``erratum`` / ``errata``, ``corrigendum`` /
    ``corrigenda``, ``fabricat*``, ``falsif*``, ``fraud*``, ``plagiar*``,
    ``misconduct``, ``invalid`` / ``invalidat*`` (technical-object exclusions),
    "not reproducible"/"failed to replicate" style phrases, and the Chinese
    terms ``样本泄漏/样本泄露``, ``数据泄漏/数据泄露``, ``撤回/撤稿``,
    ``勘误``, ``造假/伪造/篡改/抄袭/剽窃/学术不端/科研不端``, semantic
    ``结论无效/结果无效``-style phrases and ``无法复现/不可复现/复现失败``.
    ``数据泄漏`` in a machine-learning README is intentionally still high: the
    signal is a review prompt, not a judgment that the text is a retraction.
``medium`` (needs manual checking, not an established semantic error)
    ``error(s)``, ``mistake(s)``, ``correction(s)``, ``corrected`` (with a
    semantic target), ``not robust``/``non-robust``, ``limitation(s)``,
    ``incorrect``/``wrong`` with a semantic target, ``erroneous``, and the
    Chinese terms ``错误``, ``更正``, ``不稳健``, ``局限``, semantic
    ``...有误``.

Context exclusions are deliberately narrow and documented so that ordinary
typo/grammar edits do not alert:

* ``withdraw``: ``withdraw consent``, ``withdrawal of consent``, ``withdraw
  from the study``, ``right to withdraw``, ``participants may withdraw``,
  ``withdraw at any time`` and similar consent/participation phrases are not
  treated as retraction risk.
* ``error`` / ``mistake`` / ``correction``: statistical/technical compounds
  (``standard error``, ``error bars``, ``error term``, ``error handling``,
  ``error message``, ``Bonferroni correction``, ``multiple testing
  correction``, ``bias correction``, ...) and editorial phrases (``spelling
  error``, ``error in the README``, ``typo``/``grammar`` mentions, ``更正拼写``
  and ``拼写错误``) are excluded.  The words ``typo``, ``spelling``, ``grammar``
  and ``修正`` are not signal terms at all.
* ``invalid``: technical objects (``invalid input``, ``invalid argument``,
  ``invalid JSON``, ``invalid value``, ...) are excluded; semantic targets and
  bare "this is invalid" remain high.  ``invalidat*`` requires a semantic
  target in the line.
* ``corrected``: only medium when a semantic target (results, analysis,
  estimates, table, data, ...) is present.
* ``错误`` / ``更正``: technical/editorial compounds (``错误处理``, ``错误码``,
  ``拼写错误``, ``更正错别字``, ...) are excluded.

The term vocabulary is a small, explicit heuristic.  It will miss paraphrases,
other languages, slang, images/PDF content and subtle semantic edits, and it
can over-flag legitimate uses (a README *about* data leakage).  Severity
``medium`` explicitly does not mean an error is established.  These limits are
reported in each entry's ``note`` and documented here rather than hidden.

Safety / privacy
----------------
* Only the entries passed in are considered; the project tree is never walked.
* Paths must be safe relative forward-slash paths (no absolute paths, drive
  prefixes, URL schemes or ``..`` segments).
* Paths matching the default sensitive exclusions (``roundweft.safety``) or
  structural excludes, and paths whose names carry advisory sensitivity
  keywords (private, confidential, internal, participant, consent, ...), are
  never opened and produce no entry.  This is deliberate, not a "safe" verdict.
* File reads are confined (via resolved paths) to the supplied roots, are
  capped at ``MAX_READ_BYTES`` and accept only recognized text documents.
* Nothing is written, nothing is mutated, and inputs are copied only for
  local normalization.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .safety import (
    BASE_EXCLUDES,
    advisory_keywords,
    matches_any,
    matches_default_sensitive,
)

SIGNAL_VERSION = "0.1"
HIGH = "high"
MEDIUM = "medium"
SEVERITIES = (HIGH, MEDIUM)

#: Maximum bytes read from one document.  Larger files are analyzed only up to
#: this prefix and carry an uncertainty note.
MAX_READ_BYTES = 4 * 1024 * 1024
#: Maximum characters kept for one matched line in the returned entry.
MAX_LINE_CHARS = 2000

__all__ = [
    "SIGNAL_VERSION",
    "HIGH",
    "MEDIUM",
    "SEVERITIES",
    "analyze_documentation_changes",
    "has_high_risk_signal",
    "is_documentation_path",
]


# ---------------------------------------------------------------------------
# Recognized documentation / metadata paths
#
# Kept in sync with the impact layer's documentation classifier
# (roundweft.impact._is_documentation).  So that this module can be imported
# and tested independently, the small naming tables are duplicated here on
# purpose; callers still pass only ignored_changes entries, so what is analyzed
# is exactly what the impact layer ignored.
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
_BINARY_DOC_EXTENSIONS = frozenset(
    {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".zip", ".gz", ".tgz"}
)
_TEXT_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _normalize_relative_path(value: Any) -> str | None:
    """Return a safe forward-slash relative path, or ``None``."""
    if not isinstance(value, str):
        return None
    text = value.strip().replace("\\", "/")
    if not text or any(ord(char) < 32 for char in text):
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


def is_documentation_path(path: Any) -> bool:
    """Whether ``path`` is recognized documentation/metadata (impact rules)."""
    normalized = _normalize_relative_path(path)
    if normalized is None:
        return False
    lowered_parts = [part.lower() for part in normalized.split("/")]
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
    return any(
        stem == token
        or stem.startswith(token + ".")
        or stem.startswith(token + "_")
        or stem.startswith(token + "-")
        for token in _DOC_TOKENS
    )


def _is_blocked_path(path: str) -> bool:
    """Sensitive/excluded paths are never opened or reported."""
    if matches_default_sensitive(path):
        return True
    if matches_any(path, BASE_EXCLUDES):
        return True
    if advisory_keywords(path):
        return True
    return False


# ---------------------------------------------------------------------------
# Risk-term vocabulary
# ---------------------------------------------------------------------------

_EN_START = r"(?<![A-Za-z0-9_])"
_EN_END = r"(?![A-Za-z0-9_])"


def _en(pattern: str) -> re.Pattern[str]:
    return re.compile(_EN_START + pattern + _EN_END, re.IGNORECASE)


# Context predicates (benign intervals).  A match is suppressed when it lies
# inside an interval matched by one of these patterns.
_WITHDRAW_BENIGN = (
    re.compile(
        r"\bwithdraw\w*\s+(?:of\s+|from\s+)?(?:their\s+|your\s+|his\s+|her\s+|its\s+|the\s+|a\s+|an\s+|this\s+)?"
        r"(?:consent|authori[sz]ation|approval|application|applications|request|requests|offer|offers|"
        r"participation|enrolment|enrollment)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bwithdraw\w*\s+from\s+(?:the\s+|this\s+|a\s+|an\s+)?"
        r"(?:study|studies|trial|trials|survey|surveys|program|programme|course|experiment|experiments|"
        r"interview|interviews|analysis|analyses|dataset|datasets|sample|samples|treatment|treatments|therapy)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:right|freedom|free)\s+to\s+withdraw\w*\b"
        r"(?!\s+(?:the\s+|this\s+|a\s+|an\s+|our\s+|its\s+|their\s+|my\s+|your\s+)?"
        r"(?:papers?|articles?|manuscripts?|submissions?|preprints?|results?|findings?|conclusions?|"
        r"claims?|analys(?:is|es)|stud(?:y|ies)|publications?|evidence|estimates?|statistics?|baseline))",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:participants?|subjects?|respondents?|patients?|users?|they|you|individuals?)\s+"
        r"(?:may|can|could|might|are\s+free\s+to|were\s+free\s+to|have\s+the\s+right\s+to|had\s+the\s+right\s+to|"
        r"wish\s+to|want\s+to|choose\s+to|decide\s+to)\s+withdraw\w*\b"
        r"(?!\s+(?:the\s+|this\s+|a\s+|an\s+|our\s+|its\s+|their\s+|my\s+|your\s+)?"
        r"(?:papers?|articles?|manuscripts?|submissions?|preprints?|results?|findings?|conclusions?|"
        r"claims?|analys(?:is|es)|stud(?:y|ies)|publications?|evidence|estimates?|statistics?|baseline))",
        re.IGNORECASE,
    ),
    re.compile(r"\bwithdraw\w*\s+at\s+any\s+time\b", re.IGNORECASE),
    re.compile(r"\bwithdraw\w*\s+without\s+(?:penalty|giving\s+a\s+reason|reason)\b", re.IGNORECASE),
)

_INVALID_TECH_OBJECT = (
    r"inputs?|arguments?|args?|values?|json|yaml|xml|csv|tsv|urls?|uris?|syntax|options?|requests?|formats?|"
    r"files?|paths?|code|codes|tokens?|credentials?|states?|types?|responses?|characters?|chars?|ids?|keys?|"
    r"commands?|flags?|queries|query|parameters?|params?|fields?|expressions?|regex|regular\s+expressions?|"
    r"configuration|config|environment\s+variables?|links?|references?|citations?|locators?|rows?|columns?|"
    r"cells?|headers?|indices|index|entries|entry|names?|emails?|addresses?|address|numbers?|dates?|times?|"
    r"instructions?|operators?|permissions?|sessions?|certificates?|cert|payloads?|messages?|signatures?|"
    r"hashes?|secrets?|cookies?|hosts?|ports?|domains?|datasets?|dataframes?|schemas?|plugins?|packages?|"
    r"modules?|imports?|dependencies?|scripts?|calls?|formats?|configurations?"
)
_INVALID_BENIGN = (
    re.compile(rf"\binvalid\s+(?:{_INVALID_TECH_OBJECT})\b", re.IGNORECASE),
)

_INVALIDATE_BENIGN_OBJECT = (
    r"cache|caches|token|tokens|session|sessions|state|states|config|configuration|input|inputs|form|forms|"
    r"field|fields|entry|entries|record|records|object|objects|pointer|pointers|reference|references|handle|"
    r"handles|connection|connections|request|requests|response|responses|client|clients|server|servers|file|"
    r"files|path|paths|schema|schemas|option|options|flag|flags|argument|arguments|parameter|parameters|"
    r"variable|variables|value|values|key|keys|index|indices|hash|hashes|table|tables|row|rows|cell|cells|"
    r"column|columns|format|formats|url|urls|uri|uris|code|codes|id|ids|name|names|address|addresses"
)
_INVALIDATE_BENIGN = (
    re.compile(
        rf"\binvalidat(?:e|es|ed|ing)\s+(?:the\s+|a\s+|an\s+|this\s+|its\s+|your\s+|our\s+)?(?:{_INVALIDATE_BENIGN_OBJECT})\b",
        re.IGNORECASE,
    ),
)
_INVALIDATE_SEMANTIC_TARGET = re.compile(
    r"\b(?:results?|conclusions?|findings?|claims?|analysis|analyses|evidence|estimates?|inferences?|"
    r"papers?|manuscripts?|stud(?:y|ies)|baseline|robustness|statistics?|p[- ]?values?|regressions?|"
    r"specifications?|tables?|figures?|numbers?)\b",
    re.IGNORECASE,
)

_ERROR_BENIGN = (
    re.compile(r"\bstandard\s+errors?\b", re.IGNORECASE),
    re.compile(r"\berrors?\s+bars?\b", re.IGNORECASE),
    re.compile(r"\berrors?\s+(?:terms?|rates?|variances?|bounds?|controls?)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:measurement|sampling|rounding|systematic|random|residual|prediction|classification|"
        r"type\s+(?:i|ii|1|2)|type\s+(?:i|ii|1|2)[- ]error)\s+errors?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bmargin\s+of\s+error\b", re.IGNORECASE),
    re.compile(r"\berrors?\s+correct(?:ing|ion|ions|ed)\b", re.IGNORECASE),
    re.compile(r"\berror[- ]correcting\b", re.IGNORECASE),
    re.compile(
        r"\berrors?\s+(?:handling|messages?|codes?|logs?|pages?|responses?|status|reporting|checks?|"
        r"diagnostics?|outputs?|streams?|objects?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:runtime|syntax|compile|compiler|import|module|lint|parse|parsing|server|network|connection|"
        r"permission|installation|build|test|format|file|io|http|404|500|database|query|type|value|name|"
        r"attribute|key|index|assertion|validation|serialization|encoding|decoding)\s+errors?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\berrors?\s+(?:(?:is|was|are|were)\s+)?in\s+(?:the\s+)?"
        r"(?:readme|docs?|documentation|comments?|docstrings?|typos?|spelling|grammar)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:typo|typos|spelling|grammar|documentation|readme|docstring|formatting|wording|punctuation|"
        r"link|links|hyperlink)\s+errors?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:raised|raises|raise|throws?|threw|returns?|returned|causes?|caused)\s+(?:an?\s+)?errors?\b",
        re.IGNORECASE,
    ),
)

_MISTAKE_BENIGN = (
    re.compile(r"\bby\s+mistakes?\b", re.IGNORECASE),
    re.compile(r"\bcommon\s+mistakes?\b", re.IGNORECASE),
    re.compile(
        r"\bmistakes?\s+in\s+(?:the\s+)?(?:readme|docs?|documentation|comments?|typos?|spelling|grammar)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:typo|spelling|grammar|documentation|readme)\s+mistakes?\b", re.IGNORECASE),
)

_CORRECTION_BENIGN = (
    re.compile(
        r"\b(?:bonferroni|holm|benjamini[- ]?hochberg|sidak|šidák|tukey|scheffé|scheffe|dunnett|"
        r"multiple[- ](?:comparisons?|testing|tests?|test)|continuity|finite\s+population|bias|error|"
        r"degrees?\s+of\s+freedom|df|p[- ]?value|sample\s+size|attenuation|measurement[- ]error|"
        r"misclassification|selection)\s+corrections?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bcorrections?\s+(?:for|of)\s+multiple\s+(?:comparisons?|testing|tests?)\b", re.IGNORECASE),
    re.compile(r"\bcorrection\s+factors?\b", re.IGNORECASE),
    re.compile(
        r"\bcorrections?\s+(?:of|to|for)\s+(?:a\s+|an\s+|the\s+)?(?:typos?|spelling|grammar|wording|"
        r"punctuation|formatting|docs?|documentation|readme|link|links)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:typo|spelling|grammar|wording|punctuation|formatting)\s+corrections?\b",
        re.IGNORECASE,
    ),
)
_CORRECTED_BENIGN = (
    re.compile(
        r"\b(?:bonferroni|holm|benjamini[- ]?hochberg|sidak|šidák|tukey|scheffé|scheffe|dunnett|"
        r"multiple[- ](?:comparisons?|testing|tests?|test)|continuity|bias|error|measurement[- ]error|"
        r"misclassification|selection)\s+corrected\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:bias|error)[- ]corrected\b", re.IGNORECASE),
)
_SEMANTIC_TARGET = re.compile(
    r"\b(?:results?|conclusions?|findings?|analysis|analyses|evidence|estimates?|claims?|tables?|figures?|"
    r"numbers?|values?|p[- ]?values?|baseline|statistics?|regressions?|specifications?|data)\b",
    re.IGNORECASE,
)

_ERROR_BENIGN_ZH = (
    re.compile(r"错误(?:码|处理|信息|提示|日志|类型|率|页面|报告|检查|状态|堆栈)"),
    re.compile(r"(?:拼写|语法|格式|排版|标点|文档|注释|笔误)错误"),
    re.compile(r"错误(?:的)?(?:拼写|语法|格式|排版|标点)"),
)
_CORRECTION_BENIGN_ZH = (
    re.compile(r"更正(?:了)?\s*(?:拼写|错别字|错字|笔误|语法|格式|排版|标点|文档|typo|spelling|grammar)", re.IGNORECASE),
    re.compile(r"(?:拼写|错别字|错字|笔误|语法|格式|排版|标点|文档)(?:的)?更正"),
)
_MISTAKE_BENIGN_ZH = (
    re.compile(r"更正(?:了)?\s*(?:拼写|错别字|错字|笔误|语法|格式|排版|标点|文档)"),
    re.compile(r"(?:拼写|语法|格式|排版|标点|文档)(?:的)?(?:错误|有误)"),
)
_WITHDRAW_BENIGN_ZH = (
    re.compile(r"撤回(?:了)?\s*(?:知情)?(?:同意|授权|申请|报名|参与)"),
)
_INVALID_SEMANTIC_ZH = (
    re.compile(r"(?:结果|结论|发现|证据|数值|估计|分析|论文|研究|基线|模型)(?:已|被)?(?:无效|失效|作废|被推翻|不成立)"),
    re.compile(r"(?:无效|失效)(?:的)?(?:结果|结论|证据|分析|基线)"),
)


def _rule(
    severity: str,
    pattern: re.Pattern[str],
    *,
    benign: tuple[re.Pattern[str], ...] = (),
    requires_target: re.Pattern[str] | None = None,
    applies_to: str = "any",
) -> dict[str, Any]:
    return {
        "severity": severity,
        "pattern": pattern,
        "benign": benign,
        "requires_target": requires_target,
        "applies_to": applies_to,
    }


# The order of rules only breaks ties for equal start positions; terms are
# otherwise emitted in first-occurrence order.
_RULES: tuple[dict[str, Any], ...] = (
    # --- high: leakage / retraction / integrity -------------------------
    _rule(HIGH, _en(r"sample\s+(?:data\s+)?leak(?:age|ages|s)?")),
    _rule(HIGH, _en(r"data\s+leak(?:age|ages|s)?")),
    _rule(HIGH, _en(r"retract(?:s|ed|ing|ion|ions)?")),
    _rule(HIGH, _en(r"withdraw(?:s|n|ing|al|als)?"), benign=_WITHDRAW_BENIGN),
    _rule(HIGH, _en(r"errat(?:um|a)")),
    _rule(HIGH, _en(r"corrigend(?:um|a)")),
    _rule(HIGH, _en(r"fabricat(?:e|es|ed|ing|ion|ions)")),
    _rule(HIGH, _en(r"falsif(?:y|ies|ied|ying|ication|ications)")),
    _rule(HIGH, _en(r"fraud(?:s|ulent|ulently)?")),
    _rule(HIGH, _en(r"plagiar(?:ism|ized|ised|ize|ise|izing|ising)")),
    _rule(HIGH, _en(r"(?:scientific\s+|research\s+|academic\s+)?misconduct")),
    _rule(HIGH, _en(r"invalid"), benign=_INVALID_BENIGN),
    _rule(
        HIGH,
        _en(r"invalidat(?:e|es|ed|ing)"),
        benign=_INVALIDATE_BENIGN,
        requires_target=_INVALIDATE_SEMANTIC_TARGET,
    ),
    _rule(HIGH, _en(r"fake\s+(?:data|results?|findings?|numbers?)")),
    _rule(HIGH, _en(r"(?:made[- ]up|invented)\s+(?:data|results?|findings?)")),
    _rule(
        HIGH,
        _en(
            r"(?:not\s+reproducible|non[- ]?reproducible|irreproducible|not\s+replicable|non[- ]?replicable|"
            r"irreplicable)"
        ),
    ),
    _rule(
        HIGH,
        re.compile(
            r"\b(?:cannot|can\s+not|could\s+not|unable\s+to|failed\s+to)\s+(?:be\s+)?"
            r"(?:reproduc(?:e|ed)|replicat(?:e|ed))\b",
            re.IGNORECASE,
        ),
    ),
    _rule(
        HIGH,
        re.compile(
            r"\b(?:replication|reproducibility)\s+(?:failure|failed|fails)\b",
            re.IGNORECASE,
        ),
    ),
    # --- high: Chinese ---------------------------------------------------
    _rule(HIGH, re.compile(r"样本(?:数据)?(?:泄漏|泄露)")),
    _rule(HIGH, re.compile(r"数据(?:泄漏|泄露|外泄)")),
    _rule(
        HIGH,
        re.compile(r"撤回|撤稿|撤销(?:论文|稿件|文章|发表|结论|结果)"),
        benign=_WITHDRAW_BENIGN_ZH,
    ),
    _rule(HIGH, re.compile(r"勘误")),
    _rule(HIGH, re.compile(r"造假|伪造|篡改|抄袭|剽窃|学术不端|科研不端|数据不端")),
    _rule(HIGH, re.compile(r"虚假数据|编造数据|伪造数据|数据造假|结果造假|论文造假|学术造假")),
    _rule(HIGH, re.compile(r"无法复现|不能复现|不可复现|无法重复|不可重复|复现失败|重复失败|复现不了")),
    *(_rule(HIGH, pattern) for pattern in _INVALID_SEMANTIC_ZH),
    # --- medium: English --------------------------------------------------
    _rule(MEDIUM, _en(r"errors?"), benign=_ERROR_BENIGN),
    _rule(MEDIUM, _en(r"mistakes?"), benign=_MISTAKE_BENIGN),
    _rule(MEDIUM, _en(r"corrections?"), benign=_CORRECTION_BENIGN),
    _rule(
        MEDIUM,
        _en(r"corrected"),
        benign=_CORRECTED_BENIGN,
        requires_target=_SEMANTIC_TARGET,
    ),
    _rule(
        MEDIUM,
        _en(r"(?:(?:not|no\s+longer)\s+(?:statistically\s+)?robust|non[- ]?robust)"),
    ),
    _rule(MEDIUM, _en(r"limitations?")),
    _rule(
        MEDIUM,
        _en(r"(?:incorrect|wrong)\s+(?:results?|conclusions?|findings?|analysis|analyses|estimates?|claims?|numbers?|values?|statistics?|baseline)"),
    ),
    _rule(
        MEDIUM,
        _en(
            r"(?:results?|conclusions?|findings?|analysis|estimates?|claims?|numbers?|values?|statistics?|baseline)\s+"
            r"(?:(?:may|might|could|can|is|are|was|were)\s+)?(?:be\s+)?(?:incorrect|wrong)"
        ),
    ),
    _rule(MEDIUM, _en(r"erroneous")),
    # --- medium: Chinese --------------------------------------------------
    _rule(MEDIUM, re.compile(r"错误"), benign=_ERROR_BENIGN_ZH),
    _rule(MEDIUM, re.compile(r"更正"), benign=_CORRECTION_BENIGN_ZH),
    _rule(MEDIUM, re.compile(r"不稳健")),
    _rule(MEDIUM, re.compile(r"局限")),
    _rule(
        MEDIUM,
        re.compile(r"(?:数据|结果|结论|数值|表格|分析|估计|基线)(?:可能)?有误"),
        benign=_MISTAKE_BENIGN_ZH,
    ),
)


def _term_applies_to(rule: Mapping[str, Any], surface: str) -> bool:
    """Whether a rule's script requirement matches its surface form."""
    applies = rule.get("applies_to", "any")
    has_cjk = any("\u4e00" <= char <= "\u9fff" for char in surface)
    if applies == "en":
        return not has_cjk
    if applies == "zh":
        return has_cjk
    return True


def _display_term(surface: str) -> str:
    return re.sub(r"\s+", " ", surface).strip().lower()


def _find_matches(text: str) -> list[dict[str, Any]]:
    """Find risk terms in one line, resolving overlaps and benign contexts."""
    candidates: list[dict[str, Any]] = []
    for rule in _RULES:
        pattern: re.Pattern[str] = rule["pattern"]
        for match in pattern.finditer(text):
            surface = match.group(0)
            if not _term_applies_to(rule, surface):
                continue
            if _is_benign(rule, text, match):
                continue
            target = rule.get("requires_target")
            if target is not None and not target.search(text):
                continue
            candidates.append(
                {
                    "start": match.start(),
                    "end": match.end(),
                    "term": _display_term(surface),
                    "severity": rule["severity"],
                }
            )
    if not candidates:
        return []
    # Prefer the longest match when one candidate contains another, e.g.
    # "sample data leakage" supersedes "data leakage"; then order by position.
    candidates.sort(key=lambda item: (item["start"], -(item["end"] - item["start"])))
    kept: list[dict[str, Any]] = []
    for item in candidates:
        if any(
            other["start"] <= item["start"] and item["end"] <= other["end"]
            for other in kept
        ):
            continue
        kept.append(item)
    kept.sort(key=lambda item: (item["start"], 0 if item["severity"] == HIGH else 1))
    return kept


def _is_benign(rule: Mapping[str, Any], text: str, match: re.Match[str]) -> bool:
    for pattern in rule["benign"]:
        for benign in pattern.finditer(text):
            if benign.start() <= match.start() < benign.end():
                return True
    return False


def _dedupe_terms(items: list[dict[str, Any]]) -> list[str]:
    terms: list[str] = []
    for item in items:
        term = item["term"]
        if term and term not in terms:
            terms.append(term)
    return terms


# ---------------------------------------------------------------------------
# Reading roots (filesystem or in-memory mappings)
# ---------------------------------------------------------------------------


class _Root:
    """A read-only file source: a directory root or a Mapping[str, str]."""

    def __init__(self, value: Any, *, allow_files_subdir: bool = False) -> None:
        self.mapping: dict[str, str] | None = None
        self.root: Path | None = None
        self.available = False
        self.reason = ""
        self.allow_files_subdir = allow_files_subdir
        if value is None:
            self.reason = "未提供目录"
            return
        if isinstance(value, Mapping):
            mapping: dict[str, str] = {}
            for key, content in value.items():
                relative = _normalize_relative_path(key)
                if relative is not None and isinstance(content, str):
                    mapping[relative] = content
            self.mapping = mapping
            self.available = True
            return
        if isinstance(value, (str, Path)):
            try:
                path = Path(value)
                if not path.is_dir():
                    self.reason = "目录不存在或不可用"
                    return
                self.root = path.resolve()
                self.available = True
            except (OSError, TypeError, ValueError):
                self.reason = "目录路径不可用"
                return
            return
        self.reason = "目录类型不可用"


def _contained_candidate(root: Path, relative: str) -> Path | None:
    """Resolve ``root / relative`` and require it to stay inside ``root``."""
    try:
        candidate = (root / relative).resolve()
        candidate.relative_to(root)
    except (OSError, ValueError):
        return None
    return candidate


def _decode_bytes(raw: bytes) -> str | None:
    if b"\x00" in raw[:4096]:
        return None
    for encoding in _TEXT_ENCODINGS:
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return None


def _read_text(source: _Root, relative: str) -> dict[str, Any]:
    """Read one relative path from a root.

    Returns ``{"text": str|None, "problem": str, "sha256": str}`` where problem
    is ``""`` (ok), ``"truncated"`` (partial text + note), or a failure code
    (``missing``, ``unreadable``, ``binary``, ``undecodable``, ``blocked``,
    ``unavailable``).  ``sha256`` is the hex digest of the bytes (or of the
    UTF-8 encoding of a mapping value) when available.
    """
    if not source.available:
        return {"text": None, "problem": "unavailable", "sha256": ""}
    if source.mapping is not None:
        if relative not in source.mapping:
            return {"text": None, "problem": "missing", "sha256": ""}
        text = source.mapping[relative]
        return {
            "text": text,
            "problem": "",
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
    root = source.root
    if root is None:
        return {"text": None, "problem": "unavailable", "sha256": ""}
    candidates: list[Path] = []
    direct = _contained_candidate(root, relative)
    if direct is not None:
        candidates.append(direct)
    if source.allow_files_subdir:
        nested = _contained_candidate(root, "files/" + relative)
        if nested is not None and nested != direct:
            candidates.append(nested)
    if not candidates:
        return {"text": None, "problem": "blocked", "sha256": ""}
    target = next((candidate for candidate in candidates if candidate.is_file()), None)
    if target is None:
        return {"text": None, "problem": "missing", "sha256": ""}
    suffix = target.suffix.lower()
    if suffix in _BINARY_DOC_EXTENSIONS:
        return {"text": None, "problem": "binary", "sha256": ""}
    try:
        with target.open("rb") as handle:
            raw = handle.read(MAX_READ_BYTES + 1)
    except OSError:
        return {"text": None, "problem": "unreadable", "sha256": ""}
    truncated = len(raw) > MAX_READ_BYTES
    if truncated:
        raw = raw[:MAX_READ_BYTES]
    digest = hashlib.sha256(raw).hexdigest()
    text = _decode_bytes(raw)
    if text is None:
        return {"text": None, "problem": "binary" if b"\x00" in raw[:4096] else "undecodable", "sha256": digest}
    return {"text": text, "problem": "truncated" if truncated else "", "sha256": digest}


# ---------------------------------------------------------------------------
# Diffing added lines
# ---------------------------------------------------------------------------


def _added_lines(
    old_text: str | None, new_text: str
) -> list[dict[str, Any]]:
    """Return new-side lines to analyze, with the old block for replaced lines."""
    new_lines = new_text.splitlines()
    if old_text is None:
        return [{"line": index + 1, "text": line, "old_block": None} for index, line in enumerate(new_lines)]
    old_lines = old_text.splitlines()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    added: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or tag == "delete":
            continue
        old_block = "\n".join(old_lines[i1:i2]) if tag == "replace" else None
        for index in range(j1, j2):
            added.append({"line": index + 1, "text": new_lines[index], "old_block": old_block})
    return added


def _match_lines(
    old_text: str | None, new_text: str
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Analyze added lines; return (matched_lines, high_terms, medium_terms)."""
    matched: list[dict[str, Any]] = []
    all_terms: list[str] = []
    high_terms: list[str] = []
    medium_terms: list[str] = []
    for entry in _added_lines(old_text, new_text):
        text = entry["text"]
        if not text.strip():
            continue
        old_block = entry["old_block"]
        if old_block is not None:
            old_normalized = re.sub(r"\s+", " ", old_block).lower()
        else:
            old_normalized = ""
        matches = _find_matches(text)
        if old_normalized:
            # Do not repeat terms that already existed on the replaced old line.
            matches = [item for item in matches if item["term"] not in old_normalized]
        if not matches:
            continue
        line_terms = _dedupe_terms(matches)
        for item in matches:
            term = item["term"]
            if term not in all_terms:
                all_terms.append(term)
            if item["severity"] == HIGH:
                if term not in high_terms:
                    high_terms.append(term)
            else:
                if term not in medium_terms:
                    medium_terms.append(term)
        stripped = text.strip()
        capped = stripped if len(stripped) <= MAX_LINE_CHARS else stripped[:MAX_LINE_CHARS] + "…"
        matched.append({"line": entry["line"], "text": capped, "terms": line_terms})
    matched.sort(key=lambda item: item["line"])
    return matched, high_terms, medium_terms


# ---------------------------------------------------------------------------
# Entry normalization / notes
# ---------------------------------------------------------------------------

_PROBLEM_TEXT = {
    "unavailable": "未提供可用的目录",
    "missing": "当前项目中未找到该文件",
    "unreadable": "当前文件不可读",
    "binary": "该文件不是可比较的纯文本格式",
    "undecodable": "当前文件无法按文本解码",
    "blocked": "路径不在允许读取的目录内",
    "truncated": "文件超过读取上限，仅分析了开头部分",
}


def _uncertainty_note(old_problem: str, *, truncated: bool = False) -> str:
    if old_problem == "unavailable":
        reason = "未提供旧快照目录"
    elif old_problem == "missing":
        reason = "旧快照中没有该文件"
    elif old_problem == "binary":
        reason = "旧版本不是可比较的纯文本"
    elif old_problem == "undecodable":
        reason = "旧版本无法按文本解码"
    elif old_problem == "blocked":
        reason = "旧版本路径不在允许读取的目录内"
    elif old_problem == "unreadable":
        reason = "旧版本不可读"
    else:
        reason = "旧版本不可用"
    note = (
        f"{reason}，已改为检查当前全文；无法区分新增行与原有行，"
        "命中可能来自旧文本，结果不确定。"
    )
    if truncated:
        note += "当前内容超过读取上限，仅分析了开头部分。"
    return note


def _normal_note(
    change: str,
    high_terms: list[str],
    medium_terms: list[str],
    *,
    renamed_from: str = "",
    truncated: bool = False,
    full_scan: bool = False,
) -> str:
    bits: list[str] = []
    if full_scan:
        bits.append("按当前全文检查所有行")
    elif change == "added":
        if renamed_from:
            bits.append(f"重命名自 {renamed_from}，按重命名前的旧文件比较，仅检查新增或修改的行")
        else:
            bits.append("新增文档，按当前全文检查新增行")
    else:
        bits.append("仅检查与旧版本相比新增或修改的行")
    if high_terms:
        bits.append("命中高风险词：" + "、".join(high_terms))
    if medium_terms:
        bits.append("命中中风险词：" + "、".join(medium_terms))
    if truncated:
        bits.append("当前内容超过读取上限，仅分析了开头部分")
    bits.append(
        "关键词仅为文本线索，不代表相关语义结论成立；本次未调用模型，也未重新审计，需人工核对原文"
    )
    note = "；".join(bits)
    if high_terms:
        note += "；如确属实质性修改，可使用 strict/full 重新审计"
    return note + "。"


def _base_entry(path: str, change: str) -> dict[str, Any]:
    return {
        "path": path,
        "change": change,
        "severity": MEDIUM,
        "terms": [],
        "matched_lines": [],
        "note": "",
    }


def _entry_for_path(
    entry: Mapping[str, Any],
    *,
    old_source: _Root,
    project_source: _Root,
) -> dict[str, Any] | None:
    normalized = _normalize_relative_path(entry.get("path"))
    if normalized is None or not is_documentation_path(normalized):
        return None
    if _is_blocked_path(normalized):
        return None
    raw_change = entry.get("change")
    change = raw_change.strip().lower() if isinstance(raw_change, str) else ""
    if change == "removed":
        return None
    if change not in ("added", "modified"):
        change = "modified"
    rename = entry.get("rename")
    rename = rename if isinstance(rename, Mapping) else None

    # Path of the old version for this document.  For a modified document it is
    # the same path; for an added path carrying same-content rename metadata it
    # is the removed path.
    old_relative = normalized
    renamed_from = ""
    if change == "added" and rename is not None:
        candidate = _normalize_relative_path(rename.get("removed_path"))
        if candidate is not None and is_documentation_path(candidate) and not _is_blocked_path(candidate):
            old_relative = candidate
            renamed_from = candidate

    current = _read_text(project_source, normalized)
    if current["text"] is None:
        uncertainty = _base_entry(normalized, change)
        reason = _PROBLEM_TEXT.get(current["problem"], "当前内容不可用")
        uncertainty["note"] = (
            f"{reason}，未能检查新增行；本次未调用模型，也未重新审计，"
            "请人工核对原文；如确属实质性修改，可使用 strict/full 重新审计。"
        )
        return uncertainty

    new_text = current["text"]
    current_truncated = current["problem"] == "truncated"
    old_text: str | None = None
    old_problem = ""

    if change == "modified":
        old = _read_text(old_source, old_relative)
        if old["text"] is not None:
            old_text = old["text"]
        else:
            old_problem = old["problem"] or "unavailable"
    elif renamed_from:
        old = _read_text(old_source, old_relative)
        if old["text"] is not None:
            old_text = old["text"]
        else:
            old_problem = old["problem"] or "available"
            expected_sha = rename.get("sha256") if rename is not None else None
            current_sha = current["sha256"]
            if (
                isinstance(expected_sha, str)
                and expected_sha
                and current_sha
                and expected_sha.lower() == current_sha.lower()
            ):
                # Same-content rename confirmed by the current digest; there
                # are no added lines, so do not re-flag pre-existing text.
                return None

    matched_lines, high_terms, medium_terms = _match_lines(old_text, new_text)
    if not matched_lines:
        return None
    result = _base_entry(normalized, change)
    result["severity"] = HIGH if high_terms else MEDIUM
    # Preserve first-occurrence order from matched_lines rather than grouping.
    ordered_terms: list[str] = []
    for line in matched_lines:
        for term in line["terms"]:
            if term not in ordered_terms:
                ordered_terms.append(term)
    result["terms"] = ordered_terms
    result["matched_lines"] = matched_lines
    if old_problem:
        note = _uncertainty_note(old_problem, truncated=current_truncated)
        note += _normal_note(
            change,
            high_terms,
            medium_terms,
            renamed_from=renamed_from,
            truncated=False,
            full_scan=True,
        )
    else:
        note = _normal_note(
            change, high_terms, medium_terms, renamed_from=renamed_from, truncated=current_truncated
        )
    result["note"] = note
    return result


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def analyze_documentation_changes(
    ignored_changes: Any,
    *,
    old_snapshot_root: Any = None,
    project_root: Any = None,
) -> list[dict[str, Any]]:
    """Return high/medium risk signals for ignored documentation changes.

    Parameters
    ----------
    ignored_changes:
        Entries from :func:`roundweft.impact.analyze_change_impact`'s
        ``ignored_changes`` list (mappings with ``path`` and ``change``;
        optional ``rename`` metadata from the impact layer).  String entries
        are treated as ``modified``.  Other values are skipped.
    old_snapshot_root:
        Directory containing the old project tree (the impact layer's
        ``old_snapshot_root``, typically ``<run>/snapshot/files``).  The parent
        snapshot directory (containing ``files/``) is also accepted.  A
        ``Mapping[str, str]`` of relative path -> old text may be passed for
        pure in-memory use.
    project_root:
        Current project directory (or ``Mapping[str, str]`` of relative path ->
        current text).  Without it, recognized added/modified documents yield a
        medium uncertainty entry rather than being silently ignored.

    Returns
    -------
    list[dict]
        JSON-safe entries in input order.  Only high/medium signals (and
        unreadable-content uncertainty entries) are returned; clean
        documentation changes return an empty list.
    """
    if isinstance(ignored_changes, (str, bytes, Mapping)) or ignored_changes is None:
        entries: list[Any] = []
    else:
        try:
            entries = list(ignored_changes)
        except TypeError:
            entries = []

    old_source = _Root(old_snapshot_root, allow_files_subdir=True)
    project_source = _Root(project_root)

    signals: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for raw in entries:
        if isinstance(raw, str):
            entry: Mapping[str, Any] = {"path": raw, "change": "modified"}
        elif isinstance(raw, Mapping):
            entry = raw
        else:
            continue
        normalized = _normalize_relative_path(entry.get("path"))
        raw_change = entry.get("change")
        change = raw_change.strip().lower() if isinstance(raw_change, str) else "modified"
        key = (normalized or "", change)
        if normalized is not None and key in seen:
            continue
        if normalized is not None:
            seen.add(key)
        signal = _entry_for_path(entry, old_source=old_source, project_source=project_source)
        if signal is not None:
            signals.append(signal)
    return signals


def has_high_risk_signal(signals: Any) -> bool:
    """Whether any normalized/raw signal entry has severity ``"high"``."""
    if isinstance(signals, Mapping):
        signals = signals.get("signals") or signals.get("entries") or []
    if not isinstance(signals, (list, tuple)):
        return False
    for item in signals:
        if isinstance(item, Mapping):
            severity = item.get("severity")
            if isinstance(severity, str) and severity.strip().lower() == HIGH:
                return True
    return False
