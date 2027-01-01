"""Explicit-statement extraction and comparison for Roundweft Basic mode.

This module is deliberately narrow.  It extracts only statements that are
explicitly labelled in Markdown or plain text as one of five kinds:

``research_question``
    Research question / 研究问题 headings or fields.
``hypothesis``
    Hypothesis / 假设 headings or fields, including optional stable ids such as
    ``H1`` or ``假设1``.
``method``
    Method / 方法 headings or fields.
``conclusion``
    Conclusion / 结论 headings or fields.
``evidence_citation``
    Evidence citation / 证据引用 / 引用 headings or fields.

It never infers an unlabelled sentence as a claim, never decides whether a
hypothesis is scientifically true, and never turns a removed sentence into a
retraction verdict.  Rules may recognise explicit polarity/support wording,
method identifiers and table/figure citation targets to make a text change
easier to inspect; the before/after text is always retained and rule output is
labelled as rule-identified, not as truth.

Conservative behaviour
----------------------

* Unmarked prose, fenced or indented code, blockquotes, HTML comments and
  template placeholders are ignored and counted; they are not extracted.
* User text is preserved as data; this module does not render HTML, so callers
  that display text in HTML must escape it at that boundary.
* Alignment uses an explicit stable id when it is unique on both sides, or a
  unique context (category + relative path + heading context + label).  Duplicate
  ids or duplicate contexts are reported as conflicts instead of guessed.
* A removed statement is reported as ``removed``, never as a withdrawn claim.
  Deleting text is not treated as a retraction or as a change of support.
* Reordering lines or sections without changing a statement's whitespace-
  normalised text is not reported as a change.
* Rewrapped whitespace is normalised for comparison, so Markdown line wrapping
  is not a pseudo-change.
* Files are capped, must be safe relative paths, and reject absolute paths,
  drive/URL schemes, symlinks/escapes and binary/undecodable content.  Truncated
  or unreadable sides are reported as ``not_compared`` with a reason.
* A missing baseline is ``not_compared`` with ``reason="no_baseline"``; absence
  of text is never treated as "unchanged".

Public API
----------
``STATEMENT_VERSION``, ``STATEMENT_CATEGORIES``, ``STATEMENT_STATUSES``,
``MAX_STATEMENT_BYTES``, ``MAX_STATEMENT_CHARS``, ``TEXT_EXTENSIONS``,
``is_statement_text_path``, ``extract_statements``, ``compare_statement_files``,
``compare_text_sides``, ``classify_hypothesis_polarity``,
``classify_conclusion_support``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any

STATEMENT_VERSION = "0.1"
STATEMENT_CATEGORIES = (
    "research_question",
    "hypothesis",
    "method",
    "conclusion",
    "evidence_citation",
)
STATEMENT_STATUSES = ("added", "modified", "removed", "unknown", "not_compared")
CHANGE_STATUSES = ("added", "modified", "removed", "unknown")

#: Maximum bytes accepted for one text side.
MAX_STATEMENT_BYTES = 1024 * 1024
#: Maximum characters retained for one before/after text value in output.
MAX_STATEMENT_CHARS = 1200
#: Maximum entries extracted from one document.
MAX_ENTRIES_PER_FILE = 200
#: Maximum files compared in one operation.
MAX_FILES_PER_COMPARE = 200
#: Total text bytes read across one comparison.
MAX_TOTAL_BYTES_PER_COMPARE = 8 * 1024 * 1024

TEXT_EXTENSIONS = frozenset({"md", "markdown", "mdx", "rst", "txt", "text"})

CATEGORY_LABELS_EN = {
    "research_question": "Research question",
    "hypothesis": "Hypothesis",
    "method": "Method",
    "conclusion": "Conclusion",
    "evidence_citation": "Evidence citation",
}
CATEGORY_LABELS_ZH = {
    "research_question": "研究问题",
    "hypothesis": "假设",
    "method": "方法",
    "conclusion": "结论",
    "evidence_citation": "证据引用",
}

__all__ = [
    "STATEMENT_VERSION",
    "STATEMENT_CATEGORIES",
    "STATEMENT_STATUSES",
    "CHANGE_STATUSES",
    "MAX_STATEMENT_BYTES",
    "MAX_STATEMENT_CHARS",
    "MAX_ENTRIES_PER_FILE",
    "MAX_FILES_PER_COMPARE",
    "MAX_TOTAL_BYTES_PER_COMPARE",
    "TEXT_EXTENSIONS",
    "CATEGORY_LABELS_EN",
    "CATEGORY_LABELS_ZH",
    "is_statement_text_path",
    "extract_statements",
    "compare_statement_files",
    "compare_text_sides",
    "classify_hypothesis_polarity",
    "classify_conclusion_support",
]


# ---------------------------------------------------------------------------
# Rule registry.  Descriptions avoid claiming that a rule proves truth.
# ---------------------------------------------------------------------------


def _rule(rule_id: str, description: str) -> dict[str, str]:
    return {
        "id": rule_id,
        "source": "roundweft/statements.py",
        "version": STATEMENT_VERSION,
        "description": description,
    }


_RULES: dict[str, dict[str, str]] = {
    "field.research_question": _rule(
        "field.research_question",
        "Explicitly labelled research-question heading or field.",
    ),
    "field.hypothesis": _rule(
        "field.hypothesis",
        "Explicitly labelled hypothesis heading or field.",
    ),
    "field.method": _rule(
        "field.method",
        "Explicitly labelled method heading or field.",
    ),
    "field.conclusion": _rule(
        "field.conclusion",
        "Explicitly labelled conclusion heading or field.",
    ),
    "field.evidence_citation": _rule(
        "field.evidence_citation",
        "Explicitly labelled evidence-citation heading or field.",
    ),
    "statement.added": _rule(
        "statement.added",
        "The labelled statement appears on the new side but not on the old side.",
    ),
    "statement.removed": _rule(
        "statement.removed",
        "The labelled statement appears on the old side but not the new side; "
        "removal from text does not by itself mean retraction or a support change.",
    ),
    "statement.text_changed": _rule(
        "statement.text_changed",
        "The labelled statement text changed after whitespace normalisation.",
    ),
    "hypothesis.polarity": _rule(
        "hypothesis.polarity",
        "Explicit hypothesis polarity wording changed (for example positive to "
        "negative); negation is handled conservatively and the rule does not "
        "establish truth.",
    ),
    "conclusion.support_status": _rule(
        "conclusion.support_status",
        "Explicit conclusion support wording changed; negation is handled "
        "conservatively and the rule does not establish scientific validity.",
    ),
    "evidence.citation_targets": _rule(
        "evidence.citation_targets",
        "Explicit table/figure citation targets changed in the evidence field.",
    ),
    "method.terms": _rule(
        "method.terms",
        "Recognised explicit method identifiers changed in the method field; "
        "this is a label check, not an assessment of method quality.",
    ),
    "alignment.id": _rule(
        "alignment.id",
        "Aligned by an explicit unique statement id.",
    ),
    "alignment.context": _rule(
        "alignment.context",
        "Aligned by a unique category/path/heading/label context.",
    ),
    "alignment.rename_context": _rule(
        "alignment.rename_context",
        "Aligned by a unique context across an explicitly paired file rename.",
    ),
    "statement.unknown": _rule(
        "statement.unknown",
        "Alignment or interpretation is ambiguous; the entry is kept as unknown "
        "instead of guessing.",
    ),
    "statement.not_compared": _rule(
        "statement.not_compared",
        "The side could not be compared safely; the reason is recorded and "
        "absence of a comparison is not treated as unchanged.",
    ),
}


# ---------------------------------------------------------------------------
# Basic helpers
# ---------------------------------------------------------------------------


_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _safe_relative_path(value: Any) -> str | None:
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


def is_statement_text_path(path: Any) -> bool:
    """Whether a relative path is an eligible Markdown/plain-text document."""
    normalized = _safe_relative_path(path)
    if normalized is None:
        return False
    suffix = PurePosixPath(normalized).suffix.lower().lstrip(".")
    return suffix in TEXT_EXTENSIONS


def _norm_compare(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _cap_text(text: str) -> tuple[str, bool]:
    if len(text) <= MAX_STATEMENT_CHARS:
        return text, False
    return text[:MAX_STATEMENT_CHARS] + "…", True


def _strip_markdown_emphasis(value: str) -> str:
    text = value.strip()
    while True:
        changed = False
        for token in ("**", "__", "*", "_", "`"):
            if text.startswith(token) and len(text) > len(token):
                text = text[len(token) :].lstrip()
                changed = True
            if text.endswith(token) and len(text) > len(token):
                text = text[: -len(token)].rstrip()
                changed = True
        if not changed:
            break
    return text.strip()


def _clean_label_text(value: str) -> str:
    text = _strip_markdown_emphasis(value)
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip("*_`~:：-—– ")


# ---------------------------------------------------------------------------
# Label / heading / field parsing
# ---------------------------------------------------------------------------


_CATEGORY_PATTERNS: dict[str, tuple[re.Pattern[str], re.Pattern[str], str]] = {
    "research_question": (
        re.compile(
            r"^(?:research\s+question|study\s+question|question|rq)"
            r"(?:\s*[-_:#]?\s*(?P<id>[A-Za-z]?[-_ ]?\d+[A-Za-z]?))?"
            r"(?=$|[\s:：\-—.])",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:研究问题|研究课题|问题)"
            r"(?:\s*[-_ :：]?\s*(?P<id>[A-Za-z]?[-_ ]?\d+[A-Za-z]?))?"
            r"(?=$|[\s:：\-—.])"
        ),
        "RQ",
    ),
    "hypothesis": (
        re.compile(
            r"^(?:research\s+hypothes[ie]s|hypothes[ie]s|hypothesis|hyp)"
            r"(?:\s*[-_:#]?\s*(?P<id>[A-Za-z]?[-_ ]?\d+[A-Za-z]?))?"
            r"(?=$|[\s:：\-—.])",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:研究假设|假设|假说)"
            r"(?:\s*[-_ :：]?\s*(?P<id>[A-Za-z]?[-_ ]?\d+[A-Za-z]?))?"
            r"(?=$|[\s:：\-—.])"
        ),
        "H",
    ),
    "method": (
        re.compile(
            r"^(?:methods?|methodology|empirical\s+strategy|identification\s+strategy|approach)"
            r"(?:\s*[-_:#]?\s*(?P<id>[A-Za-z]?[-_ ]?\d+[A-Za-z]?))?"
            r"(?=$|[\s:：\-—.])",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:研究方法|方法论|方法)"
            r"(?:\s*[-_ :：]?\s*(?P<id>[A-Za-z]?[-_ ]?\d+[A-Za-z]?))?"
            r"(?=$|[\s:：\-—.])"
        ),
        "M",
    ),
    "conclusion": (
        re.compile(
            r"^(?:conclusions?|findings?|main\s+conclusion)"
            r"(?:\s*[-_:#]?\s*(?P<id>[A-Za-z]?[-_ ]?\d+[A-Za-z]?))?"
            r"(?=$|[\s:：\-—.])",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:主要结论|结论)"
            r"(?:\s*[-_ :：]?\s*(?P<id>[A-Za-z]?[-_ ]?\d+[A-Za-z]?))?"
            r"(?=$|[\s:：\-—.])"
        ),
        "C",
    ),
    "evidence_citation": (
        re.compile(
            r"^(?:evidence\s+citation|evidence|citations?|citation)"
            r"(?:\s*[-_:#]?\s*(?P<id>[A-Za-z]?[-_ ]?\d+[A-Za-z]?))?"
            r"(?=$|[\s:：\-—.])",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:证据引用|引用|证据)"
            r"(?:\s*[-_ :：]?\s*(?P<id>[A-Za-z]?[-_ ]?\d+[A-Za-z]?))?"
            r"(?=$|[\s:：\-—.])"
        ),
        "E",
    ),
}

_ID_ONLY_RE = re.compile(
    r"^(?P<prefix>RQ|H|M|C|E|Q)(?P<sep>[-_ ]?)(?P<num>\d+[A-Za-z]?)"
    r"(?=$|[\s:：\-—.])",
    re.IGNORECASE,
)
_ZH_ID_ONLY_RE = re.compile(
    r"^(?P<prefix>研究问题|问题|研究假设|假设|假说|研究方法|方法|主要结论|结论|证据引用|引用|证据)"
    r"\s*[-_ :：]?\s*(?P<num>\d+[A-Za-z]?)(?=$|[\s:：\-—.])"
)


def _canonical_id(category: str, raw_id: str | None) -> str | None:
    if not raw_id:
        return None
    token = re.sub(r"[\s_-]+", "", raw_id).upper()
    match = re.fullmatch(r"(RQ|H|M|C|E|Q)?(\d+[A-Z]?)", token)
    if not match:
        return None
    prefix = match.group(1)
    number = match.group(2)
    if prefix == "Q":
        prefix = "RQ"
    if prefix is None:
        prefix = {
            "research_question": "RQ",
            "hypothesis": "H",
            "method": "M",
            "conclusion": "C",
            "evidence_citation": "E",
        }[category]
    return prefix + number


def _parse_label(raw_label: str) -> dict[str, str] | None:
    """Parse a label into category/id/remainder, or None when not labelled."""
    label = _clean_label_text(raw_label)
    if not label:
        return None
    for category, (en_pattern, zh_pattern, _prefix) in _CATEGORY_PATTERNS.items():
        for pattern in (en_pattern, zh_pattern):
            match = pattern.match(label)
            if match is None:
                continue
            raw_id = match.groupdict().get("id")
            if raw_id is None:
                # Chinese label followed directly by a number, e.g. 假设1
                rest = label[match.end() :]
                id_match = re.match(r"^[-_ :：]?\s*([A-Za-z]?[-_ ]?\d+[A-Za-z]?)", rest)
                if id_match and match.end() == len(label):
                    raw_id = id_match.group(1)
            normalized_id = _canonical_id(category, raw_id)
            return {
                "category": category,
                "id": normalized_id or "",
                "label": label,
            }
    id_match = _ID_ONLY_RE.match(label)
    if id_match is not None:
        prefix = id_match.group("prefix").upper()
        num = id_match.group("num").upper()
        category = {
            "RQ": "research_question",
            "Q": "research_question",
            "H": "hypothesis",
            "M": "method",
            "C": "conclusion",
            "E": "evidence_citation",
        }[prefix]
        if prefix == "Q":
            prefix = "RQ"
        return {"category": category, "id": prefix + num, "label": label}
    zh_match = _ZH_ID_ONLY_RE.match(label)
    if zh_match is not None:
        raw = zh_match.group("prefix")
        if raw in ("研究问题", "问题"):
            category = "research_question"
        elif raw in ("研究假设", "假设", "假说"):
            category = "hypothesis"
        elif raw in ("研究方法", "方法"):
            category = "method"
        elif raw in ("主要结论", "结论"):
            category = "conclusion"
        else:
            category = "evidence_citation"
        cid = _canonical_id(category, zh_match.group("num"))
        return {"category": category, "id": cid or "", "label": label}
    return None


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FIELD_SPLIT_RE = re.compile(r"^(?P<label>[^:：]{1,80}?)\s*[:：]\s*(?P<value>.*)$")
_BULLET_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+")

_TEMPLATE_FULL_RE = re.compile(
    r"^(?:todo|tbd|tba|待填|待补充?|待定|待确认|占位|示例模板|模板|placeholder|"
    r"insert\s+here|fill\s+(?:in|here)|to\s+be\s+(?:added|completed|determined|confirmed)|"
    r"\.\.\.+|…+|xxx+|n/?a|none|null|-+|\?+)$",
    re.IGNORECASE,
)
_TEMPLATE_MARKER_RE = re.compile(r"(?:\{\{.*?\}\}|\$\{.*?\}|<[^<>\n]+>)")
_TEMPLATE_BRACKET_RE = re.compile(
    r"^\[\s*(?:insert(?:\s+[^\[\]\n]{1,60})?|fill(?:\s+[^\[\]\n]{1,60})?|"
    r"placeholder|todo|tbd|tba|待填|待补充?|待定|待确认|占位|示例|模板|"
    r"\.\.\.+|…+|xxx+|-+|\?+)\s*\][.。]?$",
    re.IGNORECASE,
)


def _is_template(value: str) -> bool:
    text = value.strip()
    if not text:
        return True
    if _TEMPLATE_FULL_RE.match(text):
        return True
    if _TEMPLATE_MARKER_RE.fullmatch(text):
        return True
    if _TEMPLATE_BRACKET_RE.fullmatch(text):
        return True
    if re.match(r"^(?:todo|tbd|待补充?|待填|待定|待确认)\b", text, re.IGNORECASE):
        return True
    if not any(ch.isalnum() or "\u4e00" <= ch <= "\u9fff" for ch in text):
        return True
    return False


def _parse_field_line(line: str) -> dict[str, Any] | None:
    stripped = line.strip()
    if not stripped:
        return None
    candidate = _BULLET_RE.sub("", stripped, count=1).strip()
    candidate = re.sub(r"^[*_`~]+\s*", "", candidate)
    match = _FIELD_SPLIT_RE.match(candidate)
    if match is None:
        return None
    raw_label = match.group("label")
    parsed = _parse_label(raw_label)
    if parsed is None:
        return None
    value = _strip_markdown_emphasis(match.group("value").strip())
    return {**parsed, "value": value}


def _heading_parse(content: str) -> dict[str, Any] | None:
    text = _strip_markdown_emphasis(content)
    field = _parse_field_line(text)
    if field is not None:
        return {**field, "has_colon": True}
    # A heading can start with a label/id and continue with a title, e.g.
    # "## H1 Treatment effect" or "## Hypothesis".
    parsed = _parse_label(text)
    if parsed is None:
        return None
    remainder = text
    # Strip the matched prefix using the matched label length heuristically.
    for category, (en_pattern, zh_pattern, _prefix) in _CATEGORY_PATTERNS.items():
        if category != parsed["category"]:
            continue
        for pattern in (en_pattern, zh_pattern):
            match = pattern.match(text)
            if match is not None:
                remainder = text[match.end() :].strip(" -—–:：")
                break
        break
    if remainder == text:
        id_match = _ID_ONLY_RE.match(text)
        if id_match is not None:
            remainder = text[id_match.end() :].strip(" -—–:：")
        else:
            zh_match = _ZH_ID_ONLY_RE.match(text)
            if zh_match is not None:
                remainder = text[zh_match.end() :].strip(" -—–:：")
    return {**parsed, "value": remainder, "has_colon": False}


# ---------------------------------------------------------------------------
# Rule classifiers (explicit surface wording only)
# ---------------------------------------------------------------------------


_NEG_EN = re.compile(
    r"\b(?:not|no|never|without|neither|nor|does\s+not|do\s+not|did\s+not|"
    r"cannot|can\s+not|could\s+not|fails?\s+to|failed\s+to|unable\s+to|"
    r"no\s+longer)\b",
    re.IGNORECASE,
)
_NEG_ZH = re.compile(r"(?:不|未|没有|无法|未能|不能|并未|并不|并非|不是|不存在)")

_HYP_POS_EN = re.compile(
    r"\b(?:positive(?:ly)?|positive\s+(?:effect|association|relationship|impact)|"
    r"increases?|higher|increased|enhances?|improves?)\b",
    re.IGNORECASE,
)
_HYP_NEG_EN = re.compile(
    r"\b(?:negative(?:ly)?|negative\s+(?:effect|association|relationship|impact)|"
    r"decreases?|lower|decreased|reduces?|diminishes?)\b",
    re.IGNORECASE,
)
_HYP_POS_ZH = re.compile(r"(?:正向|正相关|为正|提高|增加|上升|增强|促进|显著为正)")
_HYP_NEG_ZH = re.compile(r"(?:负向|负相关|为负|降低|减少|下降|减弱|抑制|显著为负)")
_HYP_NULL_EN = re.compile(r"\b(?:no\s+(?:effect|association|relationship)|null\s+effect|zero\s+effect)\b", re.IGNORECASE)
_HYP_NULL_ZH = re.compile(r"(?:无(?:显著)?影响|没有(?:显著)?影响|零效应|无效应)")


def _has_negation_before(text: str, start: int) -> bool:
    prefix = text[max(0, start - 48) : start]
    if _NEG_EN.search(prefix) and re.search(r"[.;!?]\s*$", prefix) is None:
        return True
    if _NEG_ZH.search(prefix):
        return True
    return False


def classify_hypothesis_polarity(text: Any) -> str | None:
    """Return ``positive``/``negative``/``null``/``negated``/``mixed`` or None.

    This only classifies explicit wording.  A negated positive term becomes
    ``negated`` rather than ``positive``; conflicting explicit terms become
    ``mixed``.  It never decides whether a hypothesis is true.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    raw = text
    positive = False
    negative = False
    negated = False
    for pattern, kind in ((_HYP_POS_EN, "pos"), (_HYP_NEG_EN, "neg")):
        for match in pattern.finditer(raw):
            if _has_negation_before(raw, match.start()):
                negated = True
                continue
            if kind == "pos":
                positive = True
            else:
                negative = True
    for pattern, kind in ((_HYP_POS_ZH, "pos"), (_HYP_NEG_ZH, "neg")):
        for match in pattern.finditer(raw):
            if _has_negation_before(raw, match.start()):
                negated = True
                continue
            if kind == "pos":
                positive = True
            else:
                negative = True
    if positive and negative:
        return "mixed"
    if positive:
        return "positive"
    if negative:
        return "negative"
    if _HYP_NULL_EN.search(raw) or _HYP_NULL_ZH.search(raw):
        return "null"
    if negated:
        return "negated"
    return None


_SUP_UNCERTAIN_EN = re.compile(
    r"(?:"
    r"\b(?:insufficient|inadequate|limited|little|scant|sparse|weak|unclear|"
    r"inconclusive|ambiguous|uncertain|unknown|mixed|conflicting)\s+"
    r"(?:\w+\s+){0,2}(?:evidence|support|results?|findings?|data)\b"
    r"|\b(?:evidence|support|data|results?|findings?)\s+"
    r"(?:(?:is|are|was|were|seems?|remains?)\s+)?"
    r"(?:insufficient|inadequate|limited|little|weak|unclear|inconclusive|"
    r"ambiguous|uncertain|unknown|mixed|conflicting|not\s+enough|too\s+weak)\b"
    r"|\b(?:unclear|unknown|uncertain|ambiguous|inconclusive|undetermined|"
    r"unresolved)\b"
    r"|\b(?:cannot|can\s+not|could\s+not|unable\s+to|not\s+able\s+to)\s+"
    r"(?:say|tell|determine|know|decide|conclude|judge|assess|ascertain)\b"
    r"|\b(?:not|never|cannot|can\s+not|could\s+not|do\s+not|does\s+not|"
    r"did\s+not|will\s+not|would\s+not|should\s+not|fail(?:s|ed)?\s+to|"
    r"unable\s+to)\s+"
    r"(?:rule\s+out|reject|exclude|dismiss|deny|refute|contradict)\b"
    r"|\bnot\s+(?:necessarily|always|clearly|definitively|conclusively)\b"
    r"|\bnot\s+(?:inconsistent|contradictory|unsupported)\b"
    r"|\bno\s+(?:clear\s+|direct\s+|empirical\s+|statistical\s+)?"
    r"(?:evidence|data|results?|findings?)\b"
    r"|\bno\s+(?:clear|definitive|conclusive|firm)\s+"
    r"(?:conclusion|answer|verdict|evidence|support)\b"
    r"|\b(?:fail(?:s|ed)?|unable)\s+to\s+(?:reach|draw|form)\s+"
    r"(?:a\s+)?(?:clear\s+|definitive\s+)?conclusion\b"
    r"|\bwhether\b[^.?!;]{0,80}\b(?:support(?:s|ed|ing)?|confirm(?:s|ed)?|"
    r"true|valid|hold(?:s)?)\b"
    r")",
    re.IGNORECASE,
)
_SUP_UNCERTAIN_ZH = re.compile(
    r"(?:"
    r"(?:证据不足|证据不充分|证据有限|证据薄弱|证据不够|缺乏证据|缺少证据|"
    r"没有(?:明确|充分|足够|有力)?(?:的)?(?:证据|依据|数据)|"
    r"缺乏(?:明确|充分|足够|有力)?(?:的)?(?:证据|依据|数据)|"
    r"无(?:明确|充分|足够|有力)?(?:的)?(?:证据|依据|数据)|"
    r"支持不足|支持有限|支持不够|依据不足|资料不足|数据不足|"
    r"尚未明确|尚不明确|不清楚|不确定|不明确|未知|无定论|尚无定论|"
    r"难以判断|难以确定|难以断定|难以评估|"
    r"无法判断|不能判断|无法确定|不能确定|无法断定|不能断定|"
    r"无法评估|不能评估|未能得出(?:明确)?结论|没有(?:明确)?结论|"
    r"有待(?:确认|验证|检验|证实)|"
    r"不足以\s*(?:支持|证实|验证|确认)|难以\s*(?:支持|证实|验证|确认))"
    r"|(?:是否|能否)[^。；;\n]{0,24}(?:支持|证实|验证|确认|成立)"
    r"|(?:不能|无法|难以|不可|不应)\s*(?:断言|断定|确定|认为|声称)"
    r"|(?:无法|不能|难以|未能|没有|不)\s*(?:排除|否定|拒绝)"
    r"|(?:并非|并不是|不是|未必|没有)\s*(?:不|未|没有|无)\s*(?:支持|证实|验证|确认|成立)?"
    r"|(?:不无|不能不|不可不|未尝不)\s*(?:支持|证实|验证|确认|成立)?"
    r"|(?:不能|无法|难以)\s*不\s*(?:支持|证实|验证|确认)"
    r")"
)
_SUP_NEG_EN = re.compile(
    r"(?:"
    r"\b(?:do\s+not|does\s+not|did\s+not|can\s+not|cannot|could\s+not|"
    r"will\s+not|would\s+not|should\s+not|never|no\s+longer|"
    r"fail(?:s|ed)?\s+to|unable\s+to)\s+"
    r"(?:be\s+)?(?:statistically\s+|empirically\s+)?"
    r"(?:support(?:s|ed|ing)?|confirm(?:s|ed)?|corroborat(?:e|es|ed)|"
    r"validat(?:e|es|ed)|verif(?:y|ies|ied))\b"
    r"|\bnot\s+(?!only\b)(?:be\s+)?(?:statistically\s+|empirically\s+)?"
    r"(?:support(?:s|ed|ing)?|confirm(?:s|ed)?|corroborat(?:e|es|ed)|"
    r"validat(?:e|es|ed)|verif(?:y|ies|ied))\b"
    r"|\bunsupported\b"
    r"|\bno\s+(?:statistical\s+|empirical\s+|clear\s+|direct\s+)?support\b"
    r"|\bwithout\s+(?:any\s+)?(?:clear\s+|statistical\s+|empirical\s+)?support\b"
    r"|\b(?:reject|rejects|rejected|refute|refutes|refuted|"
    r"contradict|contradicts|contradicted)\s+"
    r"(?:the\s+|this\s+|our\s+)?(?:hypothes[ie]s|h(?!0\b)\d+[a-z]?|"
    r"claim|conclusion)\b"
    r"|\b(?:inconsistent|not\s+consistent|not\s+in\s+line)\s+with\b"
    r")",
    re.IGNORECASE,
)
_SUP_POS_EN = re.compile(
    r"(?:"
    r"\b(?:we|i|this|these|"
    r"our\s+(?:results?|findings?|data|evidence|analysis|study|tests?|models?)|"
    r"the\s+(?:results?|findings?|data|evidence|analysis|study|tests?|models?|approach)|"
    r"results?|findings?|data|evidence|analysis|study)\s+"
    r"(?:(?:strongly|clearly|consistently|directly|fully|statistically|"
    r"empirically|robustly)\s+){0,3}"
    r"(?:support(?:s|ed)?|confirm(?:s|ed)?|corroborat(?:e|es|ed)|"
    r"validat(?:e|es|ed)|verif(?:y|ies|ied))\b"
    r"|\b(?:is|are|was|were|has\s+been|have\s+been|had\s+been)\s+"
    r"(?:(?:strongly|clearly|consistently|directly|fully|statistically|"
    r"empirically|robustly)\s+){0,3}"
    r"(?:supported|confirmed|corroborated|validated|verified)\b"
    r"|\b(?:provide[sd]?|offer(?:s|ed)?|lend(?:s|ed)?|find(?:s)?|found|"
    r"show(?:s|ed)?|demonstrate[sd]?|give[s]?|gives|yield(?:s|ed)?)\s+"
    r"(?:(?:strong|clear|consistent|substantial|robust|direct|empirical|"
    r"statistical)\s+){0,2}support\s+(?:for|to)\b"
    r"|\bthere\s+(?:is|was)\s+"
    r"(?:(?:strong|clear|consistent|substantial|robust|direct)\s+)?"
    r"support\s+(?:for|of)\b"
    r"|\b(?:is|are|was|were)\s+(?:consistent|in\s+line)\s+with\b"
    r"|\b(?:results?|findings?|data|evidence)\s+(?:are|is|were|was)?\s*"
    r"(?:consistent|in\s+line)\s+with\b"
    r"|^\s*(?:(?:strong|clear|consistent|substantial|robust|direct)\s+)?"
    r"support(?:s|ed)?\s+(?:for|of)\b"
    r"|^\s*(?:consistent|in\s+line)\s+with\b"
    r"|^\s*(?:(?:clearly|strongly|fully)\s+)?"
    r"(?:supported|confirmed|corroborated|validated|verified)\b"
    r")",
    re.IGNORECASE,
)
_SUP_NEG_ZH = re.compile(
    r"(?:"
    r"(?:不|未|没有|无法|未能|不能|并未|并不|并非|无从)\s*"
    r"(?:能|可|被|得到|获得|获|受到)?\s*"
    r"(?:明确|充分|有力|直接|实证|显著|统计|经验|任何|有效)?\s*"
    r"(?:支持|证实|验证|确认)(?![率者度性])"
    r"|(?:拒绝|反驳|推翻|证伪|否定)\s*(?:了)?\s*"
    r"(?:假设|假说|该假设|[Hh]\d+[a-z]?)"
    r")"
)
_SUP_POS_ZH = re.compile(
    r"(?:"
    r"(?:^|[，。；、,;:：]|我们|本研究|本文|研究|结果|研究发现|证据|数据|分析|"
    r"结论|该结论|这一结论|假设|假说|调查|检验|文献|实验|作者)"
    r"(?:表明|显示|说明|发现|指出|认为)?\s*"
    r"(?:明确|清楚|显著|充分|一致|直接|有力|进一步|统计上)?\s*"
    r"(?:支持|证实|验证|确认)(?![率者度性])"
    r"|(?:得到|获得|获|受到)\s*(?:了)?\s*"
    r"(?:明确|充分|有力|直接|实证|显著|经验)?\s*"
    r"(?:支持|证实|验证|确认)(?![率者度性])"
    r")"
)
_SUP_ZH_POS_NEG_PREFIX_RE = re.compile(
    r"(?:不|未|没有|无法|未能|不能|并未|并不|并非|无从|难以)\s*"
    r"(?:能|可|被|得到|获得|获|受到|明确|充分|有力|直接|实证|显著|经验|再|完全|真正)?\s*$"
)
_SUP_CONTRACTIONS = (
    (re.compile(r"\bcan't\b", re.IGNORECASE), "cannot"),
    (re.compile(r"\bcouldn't\b", re.IGNORECASE), "could not"),
    (re.compile(r"\bwon't\b", re.IGNORECASE), "will not"),
    (re.compile(r"\bwouldn't\b", re.IGNORECASE), "would not"),
    (re.compile(r"\bshouldn't\b", re.IGNORECASE), "should not"),
    (re.compile(r"\bdon't\b", re.IGNORECASE), "do not"),
    (re.compile(r"\bdoesn't\b", re.IGNORECASE), "does not"),
    (re.compile(r"\bdidn't\b", re.IGNORECASE), "did not"),
    (re.compile(r"\bisn't\b", re.IGNORECASE), "is not"),
    (re.compile(r"\baren't\b", re.IGNORECASE), "are not"),
    (re.compile(r"\bwasn't\b", re.IGNORECASE), "was not"),
    (re.compile(r"\bweren't\b", re.IGNORECASE), "were not"),
    (re.compile(r"\bhasn't\b", re.IGNORECASE), "has not"),
    (re.compile(r"\bhaven't\b", re.IGNORECASE), "have not"),
)


def _normalize_support_text(text: str) -> str:
    normalized = text.replace("\u2019", "'").replace("\u2018", "'")
    for pattern, replacement in _SUP_CONTRACTIONS:
        normalized = pattern.sub(replacement, normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def classify_conclusion_support(text: Any) -> str | None:
    """Return ``supported``/``not_supported``/``mixed`` or None.

    Only explicit affirmative or negative support wording returns a direction.
    Hedged, insufficient, questioning, uncertain or double-negated wording
    returns None instead of being generalised from a single keyword; negation
    is checked before positive wording, so ``not supported`` and ``不支持`` are
    never read as support.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    raw = _normalize_support_text(text)
    stripped = raw.strip()
    if stripped.endswith(("?", "？", "吗")):
        return None
    if re.match(
        r"^(?:does|do|did|is|are|was|were|can|could|should|would|will)\b",
        stripped,
        re.IGNORECASE,
    ):
        return None
    if _SUP_UNCERTAIN_EN.search(stripped) or _SUP_UNCERTAIN_ZH.search(stripped):
        return None
    neg = bool(_SUP_NEG_EN.search(stripped) or _SUP_NEG_ZH.search(stripped))
    pos = bool(_SUP_POS_EN.search(stripped))
    if not pos:
        for match in _SUP_POS_ZH.finditer(stripped):
            prefix = stripped[max(0, match.start() - 16) : match.start()]
            if _SUP_ZH_POS_NEG_PREFIX_RE.search(prefix):
                continue
            pos = True
            break
    if pos and neg:
        return "mixed"
    if neg:
        return "not_supported"
    if pos:
        return "supported"
    return None


_METHOD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OLS", re.compile(r"(?<![A-Za-z0-9])OLS(?![A-Za-z0-9])", re.IGNORECASE)),
    ("IV", re.compile(r"(?<![A-Za-z0-9])IV(?![A-Za-z0-9])", re.IGNORECASE)),
    ("2SLS", re.compile(r"(?<![A-Za-z0-9])2SLS(?![A-Za-z0-9])", re.IGNORECASE)),
    ("DID", re.compile(r"(?<![A-Za-z0-9])(?:DID|DiD|diff(?:erence)?[- ]in[- ]diff(?:erence)?s?)(?![A-Za-z0-9])", re.IGNORECASE)),
    ("RDD", re.compile(r"(?<![A-Za-z0-9])RDD(?![A-Za-z0-9])", re.IGNORECASE)),
    ("RCT", re.compile(r"(?<![A-Za-z0-9])RCT(?![A-Za-z0-9])", re.IGNORECASE)),
    ("MLE", re.compile(r"(?<![A-Za-z0-9])MLE(?![A-Za-z0-9])", re.IGNORECASE)),
    ("GMM", re.compile(r"(?<![A-Za-z0-9])GMM(?![A-Za-z0-9])", re.IGNORECASE)),
    ("fixed_effects", re.compile(r"\b(?:fixed\s+effects?|FE)\b", re.IGNORECASE)),
    ("random_effects", re.compile(r"\brandom\s+effects?\b", re.IGNORECASE)),
    ("logistic", re.compile(r"\b(?:logistic|logit)\b", re.IGNORECASE)),
    ("probit", re.compile(r"\bprobit\b", re.IGNORECASE)),
    ("matching", re.compile(r"\b(?:matching|matched)\b", re.IGNORECASE)),
    ("bayesian", re.compile(r"\bbayesian\b", re.IGNORECASE)),
    ("machine_learning", re.compile(r"\b(?:machine\s+learning|机器学习)\b", re.IGNORECASE)),
    ("双重差分", re.compile(r"双重差分|双差法")),
    ("工具变量", re.compile(r"工具变量")),
    ("断点回归", re.compile(r"断点回归")),
    ("随机对照", re.compile(r"随机对照")),
    ("固定效应", re.compile(r"固定效应")),
    ("匹配", re.compile(r"匹配")),
)


def _method_terms(text: str) -> list[str]:
    if not text.strip():
        return []
    found: list[str] = []
    for name, pattern in _METHOD_PATTERNS:
        if pattern.search(text) and name not in found:
            found.append(name)
    return found


_CITATION_RE = re.compile(
    r"(?:(?:extended\s+data|appendix|supplementary|online)\s+)?"
    r"(?P<kind>table|tab\.?|figure|fig\.?|图|表)\s*\.?\s*"
    r"(?P<num>[A-Za-z]?\d+[A-Za-z]?)",
    re.IGNORECASE,
)


def _citation_targets(text: str) -> list[str]:
    targets: list[str] = []
    for match in _CITATION_RE.finditer(text):
        raw_kind = match.group("kind").lower().strip(".")
        if raw_kind in ("table", "tab", "表"):
            kind = "table"
        elif raw_kind in ("figure", "fig", "图"):
            kind = "figure"
        else:
            kind = raw_kind
        target = f"{kind} {match.group('num').upper()}"
        if target not in targets:
            targets.append(target)
    return targets


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


def _line_is_quoted_or_comment(lines: Sequence[str], index: int) -> bool:
    stripped = lines[index].strip()
    if stripped.startswith(">"):
        return True
    if stripped.startswith("<!--") and "-->" not in stripped:
        return True
    return False


def _is_indented_code_line(line: str) -> bool:
    """Whether a non-blank Markdown line is indented as a code block."""
    if not line or not line.strip():
        return False
    leading = line[: len(line) - len(line.lstrip(" \t"))]
    if "\t" in leading:
        return True
    return len(leading) >= 4


def extract_statements(text: str, *, path: str = "") -> dict[str, Any]:
    """Extract explicitly labelled statements from one text document.

    Returns a JSON-safe dictionary with ``entries``, ``unmarked_lines``,
    ``template_skipped``, ``quoted_skipped``, ``code_skipped`` and
    ``truncated``.  Entries carry category, optional stable id, key, label,
    text, line/source_line/end_line, heading context, and a rule source.
    """
    normalized_path = _safe_relative_path(path) or ""
    entries: list[dict[str, Any]] = []
    template_skipped = 0
    quoted_skipped = 0
    code_skipped = 0
    unmarked_lines = 0
    truncated = False
    if not isinstance(text, str):
        text = ""
    lines = text.splitlines()
    if len(lines) > 50_000:
        lines = lines[:50_000]
        truncated = True

    in_fence = False
    fence_char = ""
    in_html_comment = False
    headings: list[tuple[int, str]] = []

    def current_heading_path(level: int | None = None) -> str:
        active = [
            title
            for hlevel, title in headings
            if level is None or hlevel < level
        ]
        return " > ".join(re.sub(r"\s+", " ", item).strip().lower() for item in active)

    def heading_stack_reset(level: int) -> None:
        nonlocal headings
        headings = [(hlevel, title) for hlevel, title in headings if hlevel < level]

    index = 0
    while index < len(lines):
        raw_line = lines[index]
        stripped = raw_line.strip()
        indented_code = _is_indented_code_line(raw_line)
        if in_fence:
            if (
                not indented_code
                and (stripped.startswith("```") or stripped.startswith("~~~"))
                and stripped[:3] == fence_char
            ):
                in_fence = False
                fence_char = ""
            code_skipped += 1
            index += 1
            continue
        if indented_code:
            code_skipped += 1
            index += 1
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = True
            fence_char = stripped[:3]
            code_skipped += 1
            index += 1
            continue
        if in_html_comment:
            if "-->" in stripped:
                in_html_comment = False
            quoted_skipped += 1
            index += 1
            continue
        if "<!--" in stripped and "-->" not in stripped[stripped.find("<!--") + 4 :]:
            in_html_comment = True
            quoted_skipped += 1
            index += 1
            continue
        if stripped.startswith("<!--"):
            quoted_skipped += 1
            index += 1
            continue
        if not stripped:
            index += 1
            continue
        if stripped.startswith(">"):
            quoted_skipped += 1
            index += 1
            continue

        heading_match = _HEADING_RE.match(raw_line)
        if heading_match is not None:
            level = len(heading_match.group(1))
            content = _strip_markdown_emphasis(heading_match.group(2))
            heading_stack_reset(level)
            parsed_heading = _heading_parse(content)
            if parsed_heading is not None and parsed_heading["category"] in STATEMENT_CATEGORIES:
                category = parsed_heading["category"]
                inline_value = parsed_heading.get("value") or ""
                has_inline = bool(parsed_heading.get("has_colon") and inline_value)
                body_lines: list[tuple[int, str]] = []
                body_start_index = index + 1
                if not has_inline:
                    scan = index + 1
                    found_field = False
                    while scan < len(lines):
                        candidate = lines[scan].strip()
                        if not candidate:
                            if body_lines:
                                break
                            scan += 1
                            continue
                        if _is_indented_code_line(lines[scan]):
                            break
                        if candidate.startswith("<!--"):
                            break
                        if candidate.startswith("```") or candidate.startswith("~~~"):
                            break
                        if candidate.startswith(">"):
                            break
                        if _HEADING_RE.match(lines[scan]):
                            break
                        if _parse_field_line(candidate) is not None:
                            found_field = True
                            break
                        body_lines.append((scan + 1, lines[scan].strip()))
                        scan += 1
                    if found_field:
                        body_lines = []
                value = inline_value
                value_line = index + 1
                end_line = index + 1
                if body_lines:
                    joined = "\n".join(line_text for _, line_text in body_lines)
                    value = (value + "\n" + joined).strip() if value else joined
                    value_line = body_lines[0][0]
                    end_line = body_lines[-1][0]
                if not value and not inline_value:
                    # A plain "## Hypothesis" heading without a body is a
                    # heading only; fields underneath are parsed on their own.
                    headings.append((level, content))
                    index += 1
                    continue
                if _is_template(value):
                    template_skipped += 1
                    headings.append((level, content))
                    index += 1
                    continue
                context_path = current_heading_path(level)
                context_label = _clean_label_text(content)
                entries.append(
                    _make_entry(
                        category=category,
                        explicit_id=parsed_heading["id"] or None,
                        label=parsed_heading["label"],
                        text_value=value,
                        path=normalized_path,
                        line=value_line,
                        source_line=index + 1,
                        end_line=end_line,
                        heading_context=context_path,
                        context_label=context_label,
                        rule_id=f"field.{category}",
                        kind="heading",
                    )
                )
                headings.append((level, content))
                if body_lines:
                    index = end_line
                else:
                    index += 1
                continue
            headings.append((level, content))
            index += 1
            continue

        field = _parse_field_line(raw_line)
        if field is not None:
            value = field["value"]
            category = field["category"]
            if category in STATEMENT_CATEGORIES:
                if _is_template(value):
                    template_skipped += 1
                    index += 1
                    continue
                context_path = current_heading_path()
                entries.append(
                    _make_entry(
                        category=category,
                        explicit_id=field["id"] or None,
                        label=field["label"],
                        text_value=value,
                        path=normalized_path,
                        line=index + 1,
                        source_line=index + 1,
                        end_line=index + 1,
                        heading_context=context_path,
                        context_label=field["label"],
                        rule_id=f"field.{category}",
                        kind="field",
                    )
                )
            index += 1
            continue

        unmarked_lines += 1
        index += 1

    if len(entries) > MAX_ENTRIES_PER_FILE:
        entries = entries[:MAX_ENTRIES_PER_FILE]
        truncated = True
    # Mark duplicates within this document/context (ids are resolved across
    # files later; this is only a local ambiguity marker).
    id_counts: dict[str, int] = {}
    ctx_counts: dict[str, int] = {}
    for entry in entries:
        if entry["id"]:
            id_counts[entry["id"]] = id_counts.get(entry["id"], 0) + 1
        ctx_counts[entry["context_key"]] = ctx_counts.get(entry["context_key"], 0) + 1
    for entry in entries:
        entry["local_duplicate_id"] = bool(
            entry["id"] and id_counts.get(entry["id"], 0) > 1
        )
        entry["local_duplicate_context"] = ctx_counts.get(entry["context_key"], 0) > 1
    return {
        "entries": entries,
        "unmarked_lines": unmarked_lines,
        "template_skipped": template_skipped,
        "quoted_skipped": quoted_skipped,
        "code_skipped": code_skipped,
        "truncated": truncated,
    }


def _normalize_context_label(value: str) -> str:
    return re.sub(r"\s+", " ", _clean_label_text(value)).lower()


def _make_entry(
    *,
    category: str,
    explicit_id: str | None,
    label: str,
    text_value: str,
    path: str,
    line: int,
    source_line: int,
    end_line: int,
    heading_context: str,
    context_label: str,
    rule_id: str,
    kind: str,
) -> dict[str, Any]:
    context_parts = [
        category,
        path,
        heading_context or "-",
        _normalize_context_label(context_label) or "-",
    ]
    context_key = "ctx:" + "|".join(context_parts)
    value_text, capped = _cap_text(text_value.strip())
    entry: dict[str, Any] = {
        "category": category,
        "category_en": CATEGORY_LABELS_EN[category],
        "category_zh": CATEGORY_LABELS_ZH[category],
        "id": explicit_id,
        "key": f"id:{explicit_id}" if explicit_id else context_key,
        "context_key": context_key,
        "label": label.strip(),
        "text": value_text,
        "text_truncated": capped,
        "normalized_text": _norm_compare(text_value),
        "path": path,
        "line": line,
        "source_line": source_line,
        "end_line": end_line,
        "heading_context": heading_context,
        "kind": kind,
        "rule": dict(_RULES.get(rule_id, _RULES["field.research_question"])),
        "local_duplicate_id": False,
        "local_duplicate_context": False,
    }
    if category == "hypothesis":
        entry["polarity"] = classify_hypothesis_polarity(text_value)
    elif category == "conclusion":
        entry["support_status"] = classify_conclusion_support(text_value)
    elif category == "method":
        entry["method_terms"] = _method_terms(text_value)
    elif category == "evidence_citation":
        entry["citation_targets"] = _citation_targets(text_value)
    return entry


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def _normalize_doc(
    raw: Any,
    *,
    path: str,
    version: str,
) -> dict[str, Any]:
    if isinstance(raw, str):
        return {
            "path": path,
            "version": version,
            "text": raw,
            "problem": "",
            "provided": True,
        }
    if isinstance(raw, Mapping):
        problem = raw.get("problem")
        text = raw.get("text")
        provided = bool(raw.get("provided", True))
        if provided and not isinstance(problem, str):
            problem = ""
        if provided and not isinstance(text, str):
            text = None
        return {
            "path": path,
            "version": str(raw.get("version") or version),
            "text": text if isinstance(text, str) else None,
            "problem": problem or "",
            "provided": provided,
        }
    return {
        "path": path,
        "version": version,
        "text": None,
        "problem": "missing" if raw is None else "unreadable",
        "provided": raw is not None,
    }


def _side_ref(
    entry: Mapping[str, Any] | None,
    *,
    path: str | None,
    version: str,
    line: int | None = None,
) -> dict[str, Any] | None:
    if entry is None:
        return None
    ref: dict[str, Any] = {
        "path": path if path is not None else entry.get("path", ""),
        "line": line if line is not None else entry.get("line"),
        "source_line": entry.get("source_line"),
        "end_line": entry.get("end_line"),
        "text": entry.get("text", ""),
        "version": version,
    }
    if entry.get("text_truncated"):
        ref["text_truncated"] = True
    return ref


def _not_compared_entry(
    reason: str,
    *,
    path: str | None = None,
    category: str | None = None,
    rule_id: str = "statement.not_compared",
    note: str = "",
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "status": "not_compared",
        "category": category,
        "category_en": CATEGORY_LABELS_EN.get(category or ""),
        "category_zh": CATEGORY_LABELS_ZH.get(category or ""),
        "id": None,
        "path": path,
        "before": None,
        "after": None,
        "changes": [],
        "reason": reason,
        "rule": dict(_RULES.get(rule_id, _RULES["statement.not_compared"])),
        "note": note or "The comparison was not performed; absence of a comparison is not unchanged.",
    }
    return entry


def _unknown_entry(
    reason: str,
    *,
    category: str | None,
    explicit_id: str | None,
    old_entry: Mapping[str, Any] | None = None,
    new_entry: Mapping[str, Any] | None = None,
    old_path: str | None = None,
    new_path: str | None = None,
    old_version: str = "",
    new_version: str = "",
    note: str = "",
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "unknown",
        "category": category,
        "category_en": CATEGORY_LABELS_EN.get(category or ""),
        "category_zh": CATEGORY_LABELS_ZH.get(category or ""),
        "id": explicit_id,
        "path": new_path or old_path,
        "before": _side_ref(old_entry, path=old_path, version=old_version),
        "after": _side_ref(new_entry, path=new_path, version=new_version),
        "changes": [],
        "reason": reason,
        "rule": dict(_RULES["statement.unknown"]),
        "note": note
        or "Ambiguous or conflicting labels; kept as unknown instead of guessing.",
    }
    return result


def _aspects(
    old_entry: Mapping[str, Any], new_entry: Mapping[str, Any]
) -> list[dict[str, Any]]:
    aspects: list[dict[str, Any]] = []
    category = old_entry.get("category")
    if category == "hypothesis":
        before = old_entry.get("polarity")
        after = new_entry.get("polarity")
        if before and after and before != after:
            aspects.append(
                {
                    "aspect": "polarity",
                    "before": before,
                    "after": after,
                    "rule_id": "hypothesis.polarity",
                }
            )
    elif category == "conclusion":
        before = old_entry.get("support_status")
        after = new_entry.get("support_status")
        if before and after and before != after:
            aspects.append(
                {
                    "aspect": "support_status",
                    "before": before,
                    "after": after,
                    "rule_id": "conclusion.support_status",
                }
            )
    elif category == "method":
        before = old_entry.get("method_terms") or []
        after = new_entry.get("method_terms") or []
        if before != after:
            aspects.append(
                {
                    "aspect": "method_terms",
                    "before": before,
                    "after": after,
                    "rule_id": "method.terms",
                }
            )
    elif category == "evidence_citation":
        before = old_entry.get("citation_targets") or []
        after = new_entry.get("citation_targets") or []
        if before != after:
            aspects.append(
                {
                    "aspect": "citation_targets",
                    "before": before,
                    "after": after,
                    "rule_id": "evidence.citation_targets",
                }
            )
    return aspects


def _primary_rule(aspects: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    if aspects:
        rule_id = str(aspects[0].get("rule_id") or "statement.text_changed")
        return dict(_RULES.get(rule_id, _RULES["statement.text_changed"]))
    return dict(_RULES["statement.text_changed"])


def _changed_entry(
    *,
    status: str,
    old_entry: Mapping[str, Any] | None,
    new_entry: Mapping[str, Any] | None,
    old_path: str | None,
    new_path: str | None,
    old_version: str,
    new_version: str,
    alignment_rule: str = "alignment.id",
    path_changed: bool = False,
) -> dict[str, Any]:
    category = (
        (new_entry or old_entry or {}).get("category")
        if isinstance(new_entry or old_entry, Mapping)
        else None
    )
    aspects = (
        _aspects(old_entry, new_entry)
        if old_entry is not None and new_entry is not None
        else []
    )
    if status == "modified":
        rule = _primary_rule(aspects)
    elif status == "added":
        rule = dict(_RULES["statement.added"])
    else:
        rule = dict(_RULES["statement.removed"])
    entry = {
        "status": status,
        "category": category,
        "category_en": CATEGORY_LABELS_EN.get(category or ""),
        "category_zh": CATEGORY_LABELS_ZH.get(category or ""),
        "id": (new_entry or old_entry or {}).get("id"),
        "path": new_path or old_path,
        "before": _side_ref(old_entry, path=old_path, version=old_version),
        "after": _side_ref(new_entry, path=new_path, version=new_version),
        "changes": aspects,
        "rule": rule,
        "alignment_rule": dict(_RULES.get(alignment_rule, _RULES["alignment.id"])),
        "reason": None,
        "note": "",
    }
    if status == "removed":
        entry["note"] = (
            "The labelled statement is absent from the new side. This is a text "
            "removal only; it is not a retraction or a support verdict."
        )
    if path_changed:
        entry["path_changed"] = True
        entry["note"] = (
            (entry["note"] + " ").strip()
            + "Path changed; alignment used the explicit id or paired rename context."
        ).strip()
    return entry


def _doc_entries(
    doc: Mapping[str, Any],
    *,
    limitations: list[str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = str(doc.get("path") or "")
    version = str(doc.get("version") or "")
    problem = str(doc.get("problem") or "")
    if not doc.get("provided"):
        return [], {"status": "absent", "reason": "missing", "path": path}
    if problem:
        return [], {"status": "not_compared", "reason": problem, "path": path}
    text = doc.get("text")
    if not isinstance(text, str):
        return [], {"status": "not_compared", "reason": "unreadable", "path": path}
    extracted = extract_statements(text, path=path)
    if extracted["truncated"]:
        return [], {"status": "not_compared", "reason": "truncated_source", "path": path}
    entries = extracted["entries"]
    for entry in entries:
        entry["doc_version"] = version
    meta = {
        "status": "compared",
        "path": path,
        "entries": len(entries),
        "unmarked_lines": extracted["unmarked_lines"],
        "template_skipped": extracted["template_skipped"],
        "quoted_skipped": extracted["quoted_skipped"],
        "code_skipped": extracted["code_skipped"],
    }
    if not entries and extracted["unmarked_lines"]:
        meta["note"] = "No explicitly labelled heading or field was found; unmarked text is ignored."
        limitations.append(
            f"{path}: no explicitly labelled statement heading or field was found; "
            "unmarked text was not extracted."
        )
    if extracted["template_skipped"]:
        limitations.append(
            f"{path}: {extracted['template_skipped']} template/empty labelled value(s) were skipped."
        )
    if extracted["quoted_skipped"] or extracted["code_skipped"]:
        limitations.append(
            f"{path}: quoted/comment text ({extracted['quoted_skipped']}) and code blocks/fences "
            f"({extracted['code_skipped']}) were ignored for statement extraction."
        )
    return entries, meta


def _index_entries(entries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_id: dict[str, list[Mapping[str, Any]]] = {}
    by_ctx: dict[str, list[Mapping[str, Any]]] = {}
    for entry in entries:
        if entry.get("id"):
            by_id.setdefault(str(entry["id"]), []).append(entry)
        by_ctx.setdefault(str(entry["context_key"]), []).append(entry)
    return {"by_id": by_id, "by_ctx": by_ctx}


def compare_statement_files(
    old_docs: Mapping[str, Any] | None,
    new_docs: Mapping[str, Any] | None,
    *,
    old_version: str = "",
    new_version: str = "",
    old_available: bool = True,
    new_available: bool = True,
    reason: str | None = None,
    rename_pairs: Sequence[tuple[str, str]] | None = None,
    limitations: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Compare explicit statements between two sets of text documents.

    ``old_docs`` / ``new_docs`` map relative paths to either raw text strings
    or dictionaries with ``text``, ``problem``, ``version`` and ``provided``.
    A missing baseline must be expressed with ``old_available=False`` and a
    reason (for example ``no_baseline``); this returns ``not_compared`` and
    does not emit all new statements as additions.
    """
    coverage_limitations = list(limitations or [])
    old_map = {str(path): doc for path, doc in (old_docs or {}).items()}
    new_map = {str(path): doc for path, doc in (new_docs or {}).items()}

    if not old_available or not new_available:
        why = reason or ("no_baseline" if not old_available else "new_side_unavailable")
        note = (
            "No baseline or comparable historical text is available; the summary "
            "is not a statement-change verdict."
        )
        return {
            "version": STATEMENT_VERSION,
            "status": "not_compared",
            "reason": why,
            "changes": [
                _not_compared_entry(
                    why,
                    note=note,
                )
            ],
            "files": [],
            "counts": {
                "added": 0,
                "modified": 0,
                "removed": 0,
                "unknown": 0,
                "not_compared": 1,
                "unchanged": 0,
            },
            "coverage": {
                "status": "not_compared",
                "reason": why,
                "compared_files": [],
                "not_compared_files": [],
                "conflicts": [],
                "limitations": coverage_limitations
                + [f"Statement comparison not performed: {why}."],
            },
            "limitations": coverage_limitations,
        }

    all_paths = sorted(set(old_map) | set(new_map))
    safe_paths: list[str] = []
    unsafe_paths = 0
    for path in all_paths:
        if _safe_relative_path(path) is None:
            unsafe_paths += 1
            continue
        safe_paths.append(_safe_relative_path(path) or path)
    if len(safe_paths) > MAX_FILES_PER_COMPARE:
        coverage_limitations.append(
            f"Statement comparison was limited to the first {MAX_FILES_PER_COMPARE} "
            f"of {len(safe_paths)} text files (sorted by path)."
        )
        safe_paths = safe_paths[:MAX_FILES_PER_COMPARE]
    if unsafe_paths:
        coverage_limitations.append(
            f"{unsafe_paths} path(s) were not safe relative paths and were not compared."
        )

    rename_map: dict[str, str] = {}
    if rename_pairs:
        for old_path, new_path in rename_pairs:
            old_norm = _safe_relative_path(old_path)
            new_norm = _safe_relative_path(new_path)
            if old_norm is not None and new_norm is not None:
                rename_map[old_norm] = new_norm
    paired_old = set(rename_map)
    paired_new = set(rename_map.values())

    old_entries: list[dict[str, Any]] = []
    new_entries: list[dict[str, Any]] = []
    compared_files: list[dict[str, Any]] = []
    not_compared_files: list[dict[str, Any]] = []
    old_file_meta: dict[str, dict[str, Any]] = {}
    new_file_meta: dict[str, dict[str, Any]] = {}
    # For a renamed old file, remap its staged path to the new path for
    # alignment while retaining the old path in before references.
    old_docs_norm: dict[str, dict[str, Any]] = {}
    new_docs_norm: dict[str, dict[str, Any]] = {}
    actually_compared = 0
    total_bytes_budget = MAX_TOTAL_BYTES_PER_COMPARE
    for old_path in safe_paths:
        if old_path not in old_map:
            continue
        canonical_path = rename_map.get(old_path, old_path)
        doc = _normalize_doc(old_map[old_path], path=old_path, version=old_version)
        if isinstance(doc.get("text"), str) and not doc.get("problem"):
            size = len(doc["text"].encode("utf-8"))
            if size > total_bytes_budget:
                doc["text"] = None
                doc["problem"] = "budget_exceeded"
            else:
                total_bytes_budget -= size
        doc["canonical_path"] = canonical_path
        old_docs_norm[canonical_path] = doc
    for new_path in safe_paths:
        if new_path not in new_map:
            continue
        doc = _normalize_doc(new_map[new_path], path=new_path, version=new_version)
        if isinstance(doc.get("text"), str) and not doc.get("problem"):
            size = len(doc["text"].encode("utf-8"))
            if size > total_bytes_budget:
                doc["text"] = None
                doc["problem"] = "budget_exceeded"
            else:
                total_bytes_budget -= size
        doc["canonical_path"] = new_path
        new_docs_norm[new_path] = doc

    # Track whether the comparison actually had any text files on each side.
    for canonical_path in sorted(set(old_docs_norm) | set(new_docs_norm)):
        old_doc = old_docs_norm.get(canonical_path)
        new_doc = new_docs_norm.get(canonical_path)
        old_path = old_doc["path"] if old_doc else None
        new_path = new_doc["path"] if new_doc else None
        old_ok = True
        new_ok = True
        old_list: list[dict[str, Any]] = []
        new_list: list[dict[str, Any]] = []
        if old_doc is not None:
            old_list, old_meta = _doc_entries(old_doc, limitations=coverage_limitations)
            old_file_meta[canonical_path] = old_meta
            old_ok = old_meta["status"] in ("compared", "absent")
            if not old_ok:
                not_compared_files.append(
                    {"path": old_path or canonical_path, "side": "before", "reason": old_meta["reason"]}
                )
            for entry in old_list:
                entry["side_path"] = old_path or canonical_path
        else:
            old_file_meta[canonical_path] = {"status": "absent", "reason": "missing", "path": canonical_path}
        if new_doc is not None:
            new_list, new_meta = _doc_entries(new_doc, limitations=coverage_limitations)
            new_file_meta[canonical_path] = new_meta
            new_ok = new_meta["status"] in ("compared", "absent")
            if not new_ok:
                not_compared_files.append(
                    {"path": new_path or canonical_path, "side": "after", "reason": new_meta["reason"]}
                )
            for entry in new_list:
                entry["side_path"] = new_path or canonical_path
        else:
            new_file_meta[canonical_path] = {"status": "absent", "reason": "missing", "path": canonical_path}
        if not old_ok or not new_ok:
            if old_doc is not None or new_doc is not None:
                compared_files.append(
                    {
                        "path": new_path or old_path or canonical_path,
                        "old_path": old_path,
                        "new_path": new_path,
                        "status": "not_compared",
                        "reason": (
                            old_file_meta[canonical_path].get("reason")
                            if not old_ok
                            else new_file_meta[canonical_path].get("reason")
                        ),
                    }
                )
            continue
        old_entries.extend(old_list)
        new_entries.extend(new_list)
        actually_compared += 1
        compared_files.append(
            {
                "path": new_path or old_path or canonical_path,
                "old_path": old_path,
                "new_path": new_path,
                "status": "compared",
                "entries_before": len(old_list),
                "entries_after": len(new_list),
                "old_meta": {
                    key: value
                    for key, value in old_file_meta[canonical_path].items()
                    if key in ("entries", "unmarked_lines", "template_skipped", "quoted_skipped", "code_skipped")
                },
                "new_meta": {
                    key: value
                    for key, value in new_file_meta[canonical_path].items()
                    if key in ("entries", "unmarked_lines", "template_skipped", "quoted_skipped", "code_skipped")
                },
            }
        )

    old_index = _index_entries(old_entries)
    new_index = _index_entries(new_entries)
    old_by_id = old_index["by_id"]
    new_by_id = new_index["by_id"]
    old_by_ctx = old_index["by_ctx"]
    new_by_ctx = new_index["by_ctx"]

    changes: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    unchanged_count = 0
    used_old_keys: set[str] = set()
    used_new_keys: set[str] = set()
    emitted_duplicate_keys: set[tuple[str, str]] = set()

    def record_duplicate(
        kind: str,
        key_value: str,
        old_list: Sequence[Mapping[str, Any]],
        new_list: Sequence[Mapping[str, Any]],
    ) -> None:
        conflict = {
            "kind": kind,
            "id": key_value if kind == "duplicate_id" else None,
            "key": key_value,
            "old_paths": sorted({str(item.get("path") or "") for item in old_list}),
            "new_paths": sorted({str(item.get("path") or "") for item in new_list}),
        }
        if conflict not in conflicts:
            conflicts.append(conflict)
        old_texts = sorted({str(item.get("normalized_text") or "") for item in old_list})
        new_texts = sorted({str(item.get("normalized_text") or "") for item in new_list})
        marker = (kind, key_value)
        if old_texts == new_texts and marker in emitted_duplicate_keys:
            return
        if old_texts != new_texts or old_list or new_list:
            emitted_duplicate_keys.add(marker)
            old_first = old_list[0] if old_list else None
            new_first = new_list[0] if new_list else None
            if old_texts == new_texts and old_list and new_list:
                # Identical duplicate definitions on both sides are not a
                # semantic change; report only the coverage conflict.
                return
            changes.append(
                _unknown_entry(
                    "duplicate_id" if kind == "duplicate_id" else "duplicate_context",
                    category=((new_first or old_first or {}).get("category")),
                    explicit_id=(
                        key_value if kind == "duplicate_id" else None
                    ),
                    old_entry=old_first,
                    new_entry=new_first,
                    old_path=str(old_first.get("path")) if old_first else None,
                    new_path=str(new_first.get("path")) if new_first else None,
                    old_version=old_version,
                    new_version=new_version,
                    note=(
                        "The same stable id appears more than once; no unique "
                        "alignment was assumed."
                        if kind == "duplicate_id"
                        else "The same context label appears more than once; no unique "
                        "alignment was assumed."
                    ),
                )
            )

    # Duplicate stable ids (cross-file and within-file).
    for id_value in sorted(set(old_by_id) | set(new_by_id)):
        old_list = old_by_id.get(id_value, [])
        new_list = new_by_id.get(id_value, [])
        if len(old_list) > 1 or len(new_list) > 1:
            record_duplicate("duplicate_id", id_value, old_list, new_list)
            for item in old_list:
                used_old_keys.add(str(item["key"]))
            for item in new_list:
                used_new_keys.add(str(item["key"]))
            continue
        old_entry = old_list[0] if old_list else None
        new_entry = new_list[0] if new_list else None
        if old_entry is not None:
            used_old_keys.add(str(old_entry["key"]))
        if new_entry is not None:
            used_new_keys.add(str(new_entry["key"]))
        if old_entry is not None and new_entry is not None:
            if old_entry["normalized_text"] == new_entry["normalized_text"]:
                unchanged_count += 1
                continue
            path_changed = old_entry.get("path") != new_entry.get("path")
            changes.append(
                _changed_entry(
                    status="modified",
                    old_entry=old_entry,
                    new_entry=new_entry,
                    old_path=old_entry.get("path"),
                    new_path=new_entry.get("path"),
                    old_version=old_version,
                    new_version=new_version,
                    alignment_rule="alignment.id",
                    path_changed=path_changed,
                )
            )
        elif old_entry is not None:
            changes.append(
                _changed_entry(
                    status="removed",
                    old_entry=old_entry,
                    new_entry=None,
                    old_path=old_entry.get("path"),
                    new_path=None,
                    old_version=old_version,
                    new_version=new_version,
                    alignment_rule="alignment.id",
                )
            )
        else:
            changes.append(
                _changed_entry(
                    status="added",
                    old_entry=None,
                    new_entry=new_entry,
                    old_path=None,
                    new_path=new_entry.get("path"),
                    old_version=old_version,
                    new_version=new_version,
                    alignment_rule="alignment.id",
                )
            )

    # Duplicate context keys.
    for ctx_key in sorted(set(old_by_ctx) | set(new_by_ctx)):
        old_list = [item for item in old_by_ctx.get(ctx_key, []) if str(item["key"]) not in used_old_keys]
        new_list = [item for item in new_by_ctx.get(ctx_key, []) if str(item["key"]) not in used_new_keys]
        if not old_list and not new_list:
            continue
        if len(old_list) > 1 or len(new_list) > 1:
            record_duplicate("duplicate_context", ctx_key, old_list, new_list)
            for item in old_list:
                used_old_keys.add(str(item["key"]))
            for item in new_list:
                used_new_keys.add(str(item["key"]))
            continue
        old_entry = old_list[0] if old_list else None
        new_entry = new_list[0] if new_list else None
        # Leave one-sided contexts for rename resolution below. Only
        # consume a key here when both versions are available.
        if old_entry is None or new_entry is None:
            continue
        if old_entry is not None:
            used_old_keys.add(str(old_entry["key"]))
        if new_entry is not None:
            used_new_keys.add(str(new_entry["key"]))
        if old_entry is not None and new_entry is not None:
            if old_entry["normalized_text"] == new_entry["normalized_text"]:
                unchanged_count += 1
                continue
            changes.append(
                _changed_entry(
                    status="modified",
                    old_entry=old_entry,
                    new_entry=new_entry,
                    old_path=old_entry.get("path"),
                    new_path=new_entry.get("path"),
                    old_version=old_version,
                    new_version=new_version,
                    alignment_rule="alignment.context",
                    path_changed=old_entry.get("path") != new_entry.get("path"),
                )
            )

    # Context alignment across explicitly paired renames that did not share an
    # identical canonical context because the label/heading changed.
    if rename_map:
        old_remaining = [
            item
            for item in old_entries
            if str(item["key"]) not in used_old_keys
        ]
        new_remaining = [
            item
            for item in new_entries
            if str(item["key"]) not in used_new_keys
        ]
        old_in_pair = [
            item for item in old_remaining if item.get("path") in paired_old
        ]
        new_in_pair = [
            item for item in new_remaining if item.get("path") in paired_new
        ]
        for item in old_in_pair:
            if str(item["key"]) in used_old_keys:
                continue
            candidates = [
                other
                for other in new_in_pair
                if str(other["key"]) not in used_new_keys
                and other.get("category") == item.get("category")
                and (not item.get("id") or not other.get("id") or item.get("id") == other.get("id"))
                and other.get("path") == rename_map.get(str(item.get("path")))
            ]
            if len(candidates) == 1:
                other = candidates[0]
                used_old_keys.add(str(item["key"]))
                used_new_keys.add(str(other["key"]))
                if item["normalized_text"] == other["normalized_text"]:
                    unchanged_count += 1
                else:
                    changes.append(
                        _changed_entry(
                            status="modified",
                            old_entry=item,
                            new_entry=other,
                            old_path=item.get("path"),
                            new_path=other.get("path"),
                            old_version=old_version,
                            new_version=new_version,
                            alignment_rule="alignment.rename_context",
                            path_changed=True,
                        )
                    )
            else:
                used_old_keys.add(str(item["key"]))
                changes.append(
                    _unknown_entry(
                        "rename_unclear",
                        category=item.get("category"),
                        explicit_id=item.get("id"),
                        old_entry=item,
                        old_path=item.get("path"),
                        old_version=old_version,
                        new_version=new_version,
                        note="A file rename was paired, but the statement context did not "
                        "match uniquely on the other side.",
                    )
                )
        for item in new_entries:
            if str(item["key"]) in used_new_keys:
                continue
            if item.get("path") not in paired_new:
                continue
            used_new_keys.add(str(item["key"]))
            changes.append(
                _unknown_entry(
                    "rename_unclear",
                    category=item.get("category"),
                    explicit_id=item.get("id"),
                    new_entry=item,
                    new_path=str(item.get("path") or ""),
                    old_version=old_version,
                    new_version=new_version,
                    note="A file rename was paired, but the statement context did not "
                    "match uniquely on the other side.",
                )
            )

    # Remaining entries: added/removed.  When both an old-only file and a
    # new-only file exist, unmatched context entries are conservative unknowns
    # because an unpaired rename cannot be ruled out.
    old_remaining = [
        item for item in old_entries if str(item["key"]) not in used_old_keys
    ]
    new_remaining = [
        item for item in new_entries if str(item["key"]) not in used_new_keys
    ]
    old_only_paths = {
        path
        for path in old_map
        if path not in new_map and path not in paired_old
    }
    new_only_paths = {
        path
        for path in new_map
        if path not in old_map and path not in paired_new
    }
    unclear_rename = bool(old_only_paths and new_only_paths)
    for item in old_remaining:
        path = str(item.get("path") or "")
        if unclear_rename and path in old_only_paths:
            changes.append(
                _unknown_entry(
                    "rename_unclear",
                    category=item.get("category"),
                    explicit_id=item.get("id"),
                    old_entry=item,
                    old_path=path,
                    old_version=old_version,
                    new_version=new_version,
                    note="An old file disappeared and a new file appeared in the same "
                    "comparison; an unpaired rename cannot be ruled out.",
                )
            )
        else:
            changes.append(
                _changed_entry(
                    status="removed",
                    old_entry=item,
                    new_entry=None,
                    old_path=path,
                    new_path=None,
                    old_version=old_version,
                    new_version=new_version,
                    alignment_rule="alignment.context",
                )
            )
    for item in new_remaining:
        path = str(item.get("path") or "")
        if unclear_rename and path in new_only_paths:
            changes.append(
                _unknown_entry(
                    "rename_unclear",
                    category=item.get("category"),
                    explicit_id=item.get("id"),
                    new_entry=item,
                    new_path=path,
                    old_version=old_version,
                    new_version=new_version,
                    note="An old file disappeared and a new file appeared in the same "
                    "comparison; an unpaired rename cannot be ruled out.",
                )
            )
        else:
            changes.append(
                _changed_entry(
                    status="added",
                    old_entry=None,
                    new_entry=item,
                    old_path=None,
                    new_path=path,
                    old_version=old_version,
                    new_version=new_version,
                    alignment_rule="alignment.context",
                )
            )

    for file_info in not_compared_files:
        changes.append(
            _not_compared_entry(
                str(file_info.get("reason") or "not_comparable"),
                path=file_info.get("path"),
                note="The side could not be compared safely; no change or absence conclusion is drawn.",
            )
        )

    counts = {status: 0 for status in (*CHANGE_STATUSES, "not_compared")}
    for change in changes:
        status = change.get("status")
        if status in counts:
            counts[status] += 1
    counts["unchanged"] = unchanged_count
    if actually_compared == 0 and not_compared_files:
        status = "not_compared"
    elif not_compared_files:
        status = "partial"
    else:
        status = "compared"
    if status == "not_compared":
        reason_value = (
            str(not_compared_files[0].get("reason"))
            if not_compared_files
            else "no_comparable_text_files"
        )
    elif not_compared_files:
        reason_value = "some_files_not_compared"
    else:
        reason_value = None
    if not changes and not compared_files and not not_compared_files:
        coverage_limitations.append(
            "No eligible Markdown/plain-text files were present in the compared change set."
        )
    return {
        "version": STATEMENT_VERSION,
        "status": status,
        "reason": reason_value,
        "changes": changes,
        "files": compared_files,
        "counts": counts,
        "coverage": {
            "status": status,
            "reason": reason_value,
            "compared_files": compared_files,
            "not_compared_files": not_compared_files,
            "conflicts": conflicts,
            "limitations": coverage_limitations,
            "unmarked_text": "Only explicitly labelled headings/fields are extracted; unmarked prose is ignored.",
        },
        "limitations": coverage_limitations,
    }


def compare_text_sides(
    old_text: str | None,
    new_text: str | None,
    *,
    path: str,
    old_version: str = "",
    new_version: str = "",
    old_problem: str = "",
    new_problem: str = "",
    old_path: str | None = None,
    new_path: str | None = None,
    rename_pairs: Sequence[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Compare one pair of text sides with conservative problem handling."""
    old_docs: dict[str, Any] | None = None
    new_docs: dict[str, Any] | None = None
    if old_text is not None or old_problem:
        old_docs = {
            old_path or path: {
                "text": old_text,
                "problem": old_problem,
                "version": old_version,
                "provided": True,
            }
        }
    if new_text is not None or new_problem:
        new_docs = {
            new_path or path: {
                "text": new_text,
                "problem": new_problem,
                "version": new_version,
                "provided": True,
            }
        }
    return compare_statement_files(
        old_docs,
        new_docs,
        old_version=old_version,
        new_version=new_version,
        rename_pairs=rename_pairs,
    )
