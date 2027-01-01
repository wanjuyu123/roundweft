"""Narrative change candidates for research notes and papers.

This module compares two versions of free-form research text line by line and
returns inspectable *candidates* for narrative changes such as a flipped
conclusion, a result invalidation, a narrowed qualification, or a revised
hypothesis/question.  It is text-only and standard-library-only: it never reads
files, runs Git, calls a model, or judges whether a scientific claim is true.

Public API
----------
``NARRATIVE_CHANGES_VERSION``
    Schema version string (``"0.1"``).
``MAX_NARRATIVE_CANDIDATES``
    Default cap on returned candidates (``12``).  ``max_candidates`` is also a
    keyword argument of :func:`compare_narrative_texts`.
``MAX_CANDIDATE_TEXT_CHARS``
    Maximum length of each ``before``/``after`` excerpt (``500``); excerpts are
    cut around the changed wording rather than only from the start.
``compare_narrative_texts(previous_text, current_text, *, path="",
max_candidates=12) -> dict``
    Compare two strings and return a JSON-safe result::

        {"version": "0.1", "available": True,
         "candidates": [
             {"kind": "...", "path": "...", "before": "...", "after": "...",
              "before_lines": [2, 3], "after_lines": [2, 3],
              "before_locator": "lines=2-3", "after_locator": "lines=2-3",
              "cues": ["..."], "certainty": "candidate", "note": "..."}
         ],
         "text_changed": True, "high_signal": True,
         "truncated": False, "notes": [...]}

    ``available`` is true only when both inputs are strings.  ``None`` or any
    other non-string value yields ``available=False`` with an explanatory note,
    no candidates, ``text_changed=False`` and ``high_signal=False``.  An empty
    string is still a string and can be compared.

Line alignment
--------------
Comparison is line based.  Physical lines are numbered from 1.  Before
alignment each line is normalized so that blank lines and Markdown formatting
do not create false changes:

* leading heading marks (``#``), blockquote markers and list bullets/numbers
  are removed;
* inline emphasis/code markers (``**``, ``*``, ``__``, ``_``, ``~~``, `````)
  are removed when they act as formatting (underscores inside identifiers such
  as ``p_value`` are preserved);
* runs of whitespace are collapsed and leading/trailing whitespace ignored;
* horizontal rules, table separator rows and fenced-code fence lines are
  skipped; lines inside a fenced code block keep their content (only
  whitespace is collapsed).

Blank lines and formatting-only lines are not aligned as content.  The
remaining normalized lines are aligned with ``difflib.SequenceMatcher``
(``autojunk=False``).  ``text_changed`` is true when the normalized content
differs; a raw difference that disappears under normalization is reported as a
formatting-only difference in ``notes`` and ``text_changed`` stays false.

Replace blocks (both sides have substantive content) always produce a
candidate unless the normalized blocks are identical.  Pure insertions and pure
deletions do not produce a candidate by themselves; they set ``text_changed``
and are described in ``notes``.  They are reported only when the added/removed
wording carries an explicit invalidation, hypothesis or qualifier cue, in which
case the cues begin with ``inserted_only`` or ``deleted_only`` so the direction
is explicit.  ``before_lines`` / ``after_lines`` contain physical 1-based line
numbers and locators are ``line=N`` or ``lines=N-M`` (empty string when that
side has no lines).

Kinds and priority
------------------
``conclusion_reversal``
    Polarity/antonym wording appears to flip: ``supports``/``refutes``,
    ``generalizes``/``fails``, ``increases``/``decreases``,
    ``robust``/``fragile``, ``reliable``/``unreliable``,
    ``significant``/``not significant``, ``positive``/``negative``,
    ``works``/``fails``, ``can``/``cannot``/``no longer`` and similar pairs, a
    newly added/removed negation around overlapping wording, or a numeric sign
    flip.  Chinese pairs are also recognized (for example
    ``泛化``/``无法泛化``, ``支持``/``不支持``, ``提高``/``降低``,
    ``显著``/``不显著``).
``result_invalidation_candidate``
    Failure, invalidation or reduced-reliability wording is involved in the
    change: for example ``fails``, ``no longer``, ``unreliable``, ``invalid``,
    ``not robust``, ``no effect``, ``null result``, ``insignificant`` or the
    Chinese ``失败``/``无效``/``不再``/``不能``/``无法``/``不成立``/``不可靠``/
    ``无法泛化``.  A change that removes established invalidation wording is
    also marked here, with ``invalidation_removed`` cues.
``hypothesis_change_candidate``
    Hypothesis/question/aim framing or content changed: for example
    ``hypothesis``, ``research question``, ``aim``, ``we now ask``,
    ``instead``, ``revise``, ``no longer test`` and the Chinese
    ``研究问题``/``假设``/``改为``/``不再检验``.
``qualifier_change_candidate``
    Scope, hedging, causal strength, thresholds, conditions or numbers changed:
    for example ``all`` -> ``only``/``some``/``among``/``under``/``except``,
    added ``may``/``might``/``likely``/``possible``, causal wording becoming
    correlational, ``at least`` -> ``at most``, or ``0.94`` -> ``0.41``.
    Chinese scope and hedge markers (``仅``/``只``/``部分``/``可能`` and
    friends) are included.
``text_changed``
    Fallback: the content changed but no strong cue was found.  The before and
    after excerpts are returned without adjudicating the conclusion; ``cues``
    is empty for such a candidate.

The priority is ``conclusion_reversal`` > ``result_invalidation_candidate`` >
``hypothesis_change_candidate`` > ``qualifier_change_candidate`` >
``text_changed``.  A candidate can carry explanatory cues from several
families while its ``kind`` reflects the highest-priority family.
``high_signal`` is true when at least one returned candidate is not the
``text_changed`` fallback (i.e. a conclusion, invalidation, hypothesis or
qualifier candidate).  These are still candidates, never conclusions.

Cues
----
Cues explain why a block was classified.  Examples:
``negation_added``, ``negation_removed``, ``antonym:generalizes→fails``,
``scope:all→only``, ``scope_added:only``, ``hedge_added:may``,
``causal→correlational``, ``numeric_change:0.94→0.41``,
``numeric_sign_flip:0.42→-0.42``, ``threshold:above→below``,
``invalidation_marker:no longer``, ``invalidation_removed:failed``,
``hypothesis_marker``, ``condition_added:when``.  Cues are heuristic and
explainable; they are not a fixed retraction-keyword lookup, and an ordinary
wording change can still be returned as ``text_changed`` with no cues.

Caps, truncation and safety
---------------------------
``before``/``after`` are capped at :data:`MAX_CANDIDATE_TEXT_CHARS` characters
(ellipses mark a cut) and keep the region around the change.  If more than
``max_candidates`` candidates are found, higher-priority candidates are kept
and returned in document order.  ``truncated`` is true when candidates were
dropped or a returned excerpt was shortened, with an explanatory ``notes``
entry.  ``max_candidates`` accepts a non-negative integer; ``None`` uses the
default, an invalid type falls back to the default with a note, and a negative
value is treated as ``0``.  Inputs are never modified and the result contains
only JSON-safe values (strings, integers, booleans, lists and dictionaries).

Limits
------
Line-level alignment can split one long rewritten paragraph into one candidate
per changed line and cannot match sentences moved across lines.  Classification
is lexical/heuristic, not semantic: negation, scope, hedging, causal language
and numeric cues are recognized with bilingual patterns, so unusual phrasing
may fall back to ``text_changed`` or produce a candidate that a reader would
judge differently.  The module does not split sentences, compare across
different files, resolve coreference, or verify the scientific record.  Always
read the before/after excerpts and the source context before acting on a cue.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Any

__all__ = [
    "NARRATIVE_CHANGES_VERSION",
    "MAX_NARRATIVE_CANDIDATES",
    "MAX_CANDIDATE_TEXT_CHARS",
    "CANDIDATE_KINDS",
    "compare_narrative_texts",
]

#: Schema version of the returned comparison dictionary.
NARRATIVE_CHANGES_VERSION = "0.1"
#: Default maximum number of candidates returned by a comparison.
MAX_NARRATIVE_CANDIDATES = 12
#: Maximum number of characters kept in each ``before``/``after`` excerpt.
MAX_CANDIDATE_TEXT_CHARS = 500

#: All possible candidate kinds, strongest first.
CANDIDATE_KINDS = (
    "conclusion_reversal",
    "result_invalidation_candidate",
    "hypothesis_change_candidate",
    "qualifier_change_candidate",
    "text_changed",
)

#: Kinds that count as a narrative signal rather than a plain rewrite.
_HIGH_SIGNAL_KINDS = frozenset(CANDIDATE_KINDS[:-1])
_KIND_RANK = {kind: rank for rank, kind in enumerate(CANDIDATE_KINDS)}

_KIND_NOTES = {
    "conclusion_reversal": (
        "Candidate conclusion reversal: polarity or antonym wording appears to "
        "flip between the versions. This is a text-diff candidate, not a "
        "judgment of correctness; check the source context."
    ),
    "result_invalidation_candidate": (
        "Candidate result invalidation change: failure, invalidation or "
        "reduced-reliability wording is involved in the change. This is a "
        "candidate only; check the source context."
    ),
    "hypothesis_change_candidate": (
        "Candidate hypothesis/question change: hypothesis, question or aim "
        "wording changed between the versions. This is a candidate only; check "
        "the source context."
    ),
    "qualifier_change_candidate": (
        "Candidate qualifier/scope change: scope, hedging, causal strength, "
        "thresholds, conditions or numbers changed. This is a candidate only; "
        "check whether the claim was narrowed, widened or softened."
    ),
    "text_changed": (
        "Text changed between the versions, but no strong narrative cue was "
        "detected. The before/after excerpts are provided without adjudicating "
        "the conclusion."
    ),
}

# ---------------------------------------------------------------------------
# Regular-expression helpers and masks
# ---------------------------------------------------------------------------

_FLAGS = re.IGNORECASE


@dataclass(frozen=True)
class _Match:
    """One representative match for a named family."""

    start: int
    end: int
    text: str
    family: str


def _compile_entries(
    entries: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, re.Pattern[str]], ...]:
    return tuple((family, re.compile(pattern, _FLAGS)) for family, pattern in entries)


def _compile_masks(
    patterns: tuple[str, ...], *, flags: int = _FLAGS
) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern, flags) for pattern in patterns)


def _mask_phrases(text: str, patterns: tuple[re.Pattern[str], ...]) -> str:
    """Replace masked spans with spaces so character positions are preserved."""
    for pattern in patterns:
        text = pattern.sub(lambda match: " " * len(match.group(0)), text)
    return text


def _first_matches(
    text: str, patterns: tuple[tuple[str, re.Pattern[str]], ...]
) -> dict[str, _Match]:
    """Return the earliest (then shortest) match for each family."""
    found: dict[str, _Match] = {}
    for family, regex in patterns:
        for match in regex.finditer(text):
            raw = match.group(0)
            if not raw.strip():
                continue
            candidate = _Match(match.start(), match.end(), raw, family)
            current = found.get(family)
            if current is None or (candidate.start, len(candidate.text)) < (
                current.start,
                len(current.text),
            ):
                found[family] = candidate
    return found


def _term(value: str | _Match) -> str:
    """Normalize a cue term for display."""
    text = value.text if isinstance(value, _Match) else str(value)
    text = re.sub(r"\s+", " ", text.strip())
    return text.lower() if text.isascii() else text


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


# ---------------------------------------------------------------------------
# Markdown normalization and line records
# ---------------------------------------------------------------------------

_FENCE_RE = re.compile(r"^\s*(?:`{3,}|~{3,})")
_HORIZONTAL_RULE_RE = re.compile(r"^\s*(?:(?:[-*_]\s*){3,}|(?:=\s*){3,})\s*$")
_TABLE_SEPARATOR_RE = re.compile(r"^[\s|:\-=]+$")
_BLOCKQUOTE_RE = re.compile(r"^>\s?")
_HEADING_RE = re.compile(r"^#{1,6}\s+")
_LIST_MARKER_RE = re.compile(r"^(?:[-+*•]|\d{1,9}[.)])\s+")
_LEADING_MARKER_RE = re.compile(
    r"^(\s*)(?:#{1,6}\s+|>\s?|(?:[-+*•]|\d{1,9}[.)])\s+)"
)

_INLINE_MARKDOWN_PATTERNS = (
    (r"`+([^`\n]+?)`+", r"\1"),
    (r"~~([^~\n]+?)~~", r"\1"),
    (r"\*\*\*([^*\n]+?)\*\*\*", r"\1"),
    (r"\*\*([^*\n]+?)\*\*", r"\1"),
    (r"___([^_\n]+?)___", r"\1"),
    (r"__([^_\n]+?)__", r"\1"),
    (r"(?<!\*)\*(?!\s)([^*\n]+?)(?<!\s)\*(?!\*)", r"\1"),
    (r"(?<!\w)_(?!\s)([^_\n]+?)(?<!\s)_(?!\w)", r"\1"),
)


def _strip_inline_markdown(text: str) -> str:
    """Remove inline emphasis/code markers while keeping identifier underscores."""
    for _ in range(3):
        updated = text
        for pattern, replacement in _INLINE_MARKDOWN_PATTERNS:
            updated = re.sub(pattern, replacement, updated)
        if updated == text:
            break
        text = updated
    text = re.sub(r"\*+", "", text)
    text = re.sub(r"~{2,}", "", text)
    return text


def _normalize_line(line: str) -> str:
    """Normalize one non-code line, or return ``""`` for formatting-only lines."""
    text = line.replace("\r", "").replace("\u00a0", " ").strip()
    if not text:
        return ""
    if _FENCE_RE.match(text) or _HORIZONTAL_RULE_RE.match(text):
        return ""
    if _TABLE_SEPARATOR_RE.match(text) and ("-" in text or "=" in text):
        return ""
    for _ in range(4):
        previous = text
        text = _HEADING_RE.sub("", text)
        text = _BLOCKQUOTE_RE.sub("", text)
        text = _LIST_MARKER_RE.sub("", text)
        if text == previous:
            break
    text = re.sub(r"\s+#+\s*$", "", text).strip()
    text = _strip_inline_markdown(text)
    return re.sub(r"\s+", " ", text).strip()


def _logical_lines(text: str) -> list[tuple[str, int, str]]:
    """Return ``(normalized, physical_line_number, raw_line)`` records.

    Lines whose normalized form is empty (blank lines, formatting-only lines,
    fences and horizontal rules) are skipped.  Lines inside fenced code blocks
    are treated as content: only runs of whitespace are collapsed.
    """
    records: list[tuple[str, int, str]] = []
    in_fence = False
    for number, raw in enumerate(text.splitlines(), 1):
        if _FENCE_RE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            normalized = re.sub(r"\s+", " ", raw.replace("\u00a0", " ").strip())
        else:
            normalized = _normalize_line(raw)
        if normalized:
            records.append((normalized, number, raw))
    return records


def _mask_block_markers(raw_lines: list[str]) -> str:
    """Blank leading Markdown markers while preserving character positions.

    Cue analysis uses this view so list numbers such as ``1.`` are not mistaken
    for numeric changes, while excerpt positions still line up with the raw
    lines.
    """
    masked_lines: list[str] = []
    for line in raw_lines:
        text = line
        for _ in range(4):
            match = _LEADING_MARKER_RE.match(text)
            if match is None:
                break
            text = " " * match.end() + text[match.end() :]
        masked_lines.append(text)
    return "\n".join(masked_lines)


def _locator(lines: list[int]) -> str:
    if not lines:
        return ""
    if len(lines) == 1:
        return f"line={lines[0]}"
    return f"lines={lines[0]}-{lines[-1]}"


def _changed_spans(before: str, after: str) -> tuple[tuple[int, int], tuple[int, int]]:
    """Fast approximate changed spans from the common prefix and suffix."""
    limit = min(len(before), len(after))
    prefix = 0
    while prefix < limit and before[prefix] == after[prefix]:
        prefix += 1
    suffix = 0
    while (
        suffix < limit - prefix
        and before[len(before) - 1 - suffix] == after[len(after) - 1 - suffix]
    ):
        suffix += 1
    before_span = (prefix, max(prefix, len(before) - suffix))
    after_span = (prefix, max(prefix, len(after) - suffix))
    return before_span, after_span


def _excerpt_around(
    text: str,
    focus: tuple[int, int],
    *,
    limit: int = MAX_CANDIDATE_TEXT_CHARS,
) -> tuple[str, bool]:
    """Keep at most ``limit`` characters around ``focus``; report truncation."""
    limit = max(4, int(limit))
    if len(text) <= limit:
        return text, False
    start, end = focus
    start = max(0, min(int(start), len(text)))
    end = max(start, min(int(end), len(text)))
    inner_budget = max(1, limit - 2)
    focus_length = end - start
    if focus_length >= inner_budget:
        window_start = start
        window_end = min(len(text), start + inner_budget)
    else:
        extra = inner_budget - focus_length
        left = min(start, extra // 2)
        right = min(len(text) - end, extra - left)
        leftover = extra - left - right
        if leftover > 0:
            add_left = min(start - left, leftover)
            left += add_left
            leftover -= add_left
            if leftover > 0:
                right = min(len(text) - end, right + leftover)
        window_start = start - left
        window_end = end + right
    prefix = "…" if window_start > 0 else ""
    suffix = "…" if window_end < len(text) else ""
    excerpt = prefix + text[window_start:window_end] + suffix
    if len(excerpt) > limit:
        excerpt = excerpt[:limit]
    return excerpt, True


# ---------------------------------------------------------------------------
# Polarity/antonym groups
# ---------------------------------------------------------------------------

_POLARITY_GROUPS: tuple[
    tuple[str, tuple[str, ...], tuple[str, ...]], ...
] = (
    (
        "generalization",
        (
            r"\bgeneraliz(?:e|es|ed|ing|ation|ations|able|ability)\b",
            r"\bsucceeds?\b",
            r"\bsucceeded\b",
            r"\bsuccessful(?:ly)?\b",
            r"\bworks?\b",
            r"\bworked\b",
            r"\bworking\b",
            r"\bperforms?\s+well\b",
            r"\bperformed\s+well\b",
            r"泛化",
            r"可以泛化",
            r"能够泛化",
            r"成功泛化",
        ),
        (
            r"\bfail(?:s|ed|ing|ure|ures)?\b",
            r"\bfails?\s+to\s+generaliz(?:e|es|ed|ing|ation)\b",
            r"\b(?:does|do|did)\s+not\s+generaliz(?:e|es|ed|ing)\b",
            r"\bdoesn't\s+generaliz(?:e|es|ed|ing)\b",
            r"\b(?:cannot|can't|can\s+not|unable\s+to|no\s+longer)\s+generaliz(?:e|es|ed|ing)\b",
            r"\bnot\s+generalizable\b",
            r"\bnon[- ]?generalizable\b",
            r"\b(?:does|do|did)\s+not\s+work\b",
            r"\bdoesn't\s+work\b",
            r"\b(?:cannot|can't|can\s+not|unable\s+to|no\s+longer)\s+work\b",
            r"\bfails?\s+to\s+work\b",
            r"\bgeneralization\s+fail(?:s|ed|ure)\b",
            r"\bnot\s+successful\b",
            r"\bfailed\s+to\s+succeed\b",
            r"(?:无法|不能|不再|难以|不可|未能)泛化",
            r"泛化(?:失败|能力不足|能力差|性能下降|效果不佳)",
            r"不泛化",
        ),
    ),
    (
        "performance",
        (
            r"\bimprov(?:e|es|ed|ing|ement|ements)\b",
            r"\bbetter\b",
            r"\boutperform(?:s|ed|ing)?\b",
            r"\bboost(?:s|ed|ing)?\b",
            r"\benhanc(?:e|es|ed|ing)\b",
            r"改善",
            r"好转",
            r"增强",
            r"提升",
            r"优化",
            r"改善",
        ),
        (
            r"\bworsen(?:s|ed|ing)?\b",
            r"\bworse\b",
            r"\bunderperform(?:s|ed|ing)?\b",
            r"\bdeteriorat(?:e|es|ed|ing|ion)\b",
            r"\bdegrad(?:e|es|ed|ing|ation)\b",
            r"\bweaken(?:s|ed|ing)?\b",
            r"恶化",
            r"变差",
            r"退化",
            r"变糟",
            r"减弱",
        ),
    ),
    (
        "direction",
        (
            r"\bincreas(?:e|es|ed|ing|ingly)\b",
            r"\bris(?:e|es|ing|en)\b",
            r"\brose\b",
            r"\bhigher\b",
            r"\bgrows?\b",
            r"\bgrew\b",
            r"\bgrown\b",
            r"\bupward\b",
            r"\blarger\b",
            r"\bgreater\b",
            r"\bmore\s+(?:likely|frequent|common|effective|robust|stable|accurate|severe|pronounced)\b",
            r"增加",
            r"提高",
            r"上升",
            r"增长",
            r"增大",
            r"更高",
            r"更大",
            r"更多",
        ),
        (
            r"\bdecreas(?:e|es|ed|ing|ingly)\b",
            r"\bdeclin(?:e|es|ed|ing)\b",
            r"\bdrops?\b",
            r"\bdropped\b",
            r"\bdropping\b",
            r"\bfall(?:s|ing)?\b",
            r"\bfell\b",
            r"\bfallen\b",
            r"\breduc(?:e|es|ed|ing|tion)\b",
            r"\blower\b",
            r"\bsmaller\b",
            r"\bdownward\b",
            r"\bless\s+(?:likely|frequent|common|effective|robust|stable|accurate|severe|pronounced)\b",
            r"减少",
            r"降低",
            r"下降",
            r"下滑",
            r"减小",
            r"更低",
            r"更小",
            r"更少",
        ),
    ),
    (
        "support",
        (
            r"\bsupports?\b",
            r"\bsupported\b",
            r"\bsupporting\b",
            r"\bconfirms?\b",
            r"\bconfirmed\b",
            r"\bcorroborat(?:e|es|ed|ing)\b",
            r"\bconsistent\s+with\b",
            r"\bbacks?\s+up\b",
            r"\bbacked\s+up\b",
            r"支持",
            r"证实",
            r"印证",
        ),
        (
            r"\b(?:does|do|did)\s+not\s+supports?\b",
            r"\bdoesn't\s+support(?:s|ed|ing)?\b",
            r"\bdon't\s+support(?:s|ed|ing)?\b",
            r"\bdidn't\s+support(?:s|ed|ing)?\b",
            r"\bnot\s+support(?:s|ed|ing)?\b",
            r"\bno\s+longer\s+supports?\b",
            r"\b(?:cannot|can't|can\s+not|unable\s+to)\s+supports?\b",
            r"\bfails?\s+to\s+supports?\b",
            r"\bunsupp(?:orted|ortive)\b",
            r"\brefut(?:e|es|ed|ing|ation)\b",
            r"\bcontradict(?:s|ed|ing|ion)?\b",
            r"\breject(?:s|ed|ing|ion)?\b",
            r"\bchalleng(?:e|es|ed|ing)\b",
            r"\bundermin(?:e|es|ed|ing)\b",
            r"\binconsistent\s+with\b",
            r"\bconflicts?\s+with\b",
            r"不支持",
            r"不再支持",
            r"未能支持",
            r"没有支持",
            r"缺乏支持",
            r"反驳",
            r"驳斥",
            r"否定",
            r"推翻",
            r"与.{0,8}不一致",
        ),
    ),
    (
        "significance",
        (
            r"\bsignificant(?:ly)?\b",
            r"显著",
        ),
        (
            r"\b(?:not|no|never)\s+(?:statistically\s+)?significant(?:ly)?\b",
            r"\binsignificant(?:ly)?\b",
            r"\bnon[- ]?significant(?:ly)?\b",
            r"\bno\s+(?:statistically\s+)?significance\b",
            r"\blacks?\s+(?:statistical\s+)?significance\b",
            r"\bsignificance\s+(?:was|is|were)\s+(?:not|lost|absent)\b",
            r"\blost\s+significance\b",
            r"不显著",
            r"无显著",
            r"没有显著",
            r"未达到显著",
            r"未达显著",
            r"不具有显著性",
            r"不具显著性",
            r"显著性消失",
            r"显著性不再",
            r"显著性不足",
            r"非显著",
        ),
    ),
    (
        "sign",
        (
            r"\bpositive(?:ly)?\b",
            r"正相关",
            r"正效应",
            r"正向",
            r"正值",
            r"为正",
            r"正的",
        ),
        (
            r"(?<!non-)(?<!non )\bnegative(?:ly)?\b",
            r"负相关",
            r"负效应",
            r"负向",
            r"负值",
            r"为负",
            r"负的",
        ),
    ),
    (
        "robustness",
        (
            r"\brobust(?:ly)?\b",
            r"\bstable\b",
            r"\bresilient\b",
            r"稳健",
            r"稳定",
            r"鲁棒",
        ),
        (
            r"\bnot\s+robust\b",
            r"\bnon[- ]?robust\b",
            r"\bno\s+longer\s+robust\b",
            r"\bless\s+robust\b",
            r"\bfragil(?:e|ity)\b",
            r"\bunstable\b",
            r"\binstab(?:le|ility)\b",
            r"\bnot\s+stable\b",
            r"\bdoes\s+not\s+hold\b",
            r"\bdoesn't\s+hold\b",
            r"\bno\s+longer\s+holds?\b",
            r"\bfails?\s+to\s+hold\b",
            r"不稳健",
            r"不够稳健",
            r"不鲁棒",
            r"脆弱",
            r"不稳定",
            r"不再稳健",
            r"不再成立",
            r"不成立",
        ),
    ),
    (
        "reliability",
        (
            r"\breliab(?:le|ly|ility)\b",
            r"\b(?:can|may|could|should)\s+rely\s+on\b",
            r"\brely\s+on\b",
            r"\bdepend\s+on\b",
            r"\bdependable\b",
            r"可靠",
            r"可信",
            r"可以依赖",
            r"能够依赖",
            r"可以依靠",
        ),
        (
            r"\bunreliab(?:le|ly|ility)\b",
            r"\bnot\s+reliab(?:le|ly|ility)\b",
            r"\bno\s+longer\s+reliab(?:le|ly|ility)\b",
            r"\b(?:cannot|can't|can\s+not|unable\s+to|no\s+longer)\s+(?:rely|depend)\s+on\b",
            r"\buntrustworthy\b",
            r"\bundependable\b",
            r"不可靠",
            r"不够可靠",
            r"不可信",
            r"(?:不能|无法|不再)(?:再)?(?:依赖|依靠)",
        ),
    ),
    (
        "validity",
        (
            r"\bvalid(?:ly|ated|ates|ate|ity)?\b",
            r"\bholds?\b",
            r"\bcorrect(?:ly)?\b",
            r"\bverified\b",
            r"成立",
            r"有效",
            r"正确",
            r"适用",
            r"验证通过",
            r"得到验证",
        ),
        (
            r"\binvalid(?:ly|ated|ates|ate|ity)?\b",
            r"\bnot\s+valid\b",
            r"\bno\s+longer\s+valid\b",
            r"\bdoes\s+not\s+hold\b",
            r"\bdoesn't\s+hold\b",
            r"\bno\s+longer\s+holds?\b",
            r"\bfails?\s+to\s+hold\b",
            r"\bincorrect(?:ly)?\b",
            r"\bnot\s+correct\b",
            r"\bunverified\b",
            r"\bnot\s+verified\b",
            r"不成立",
            r"不能成立",
            r"无法成立",
            r"无效",
            r"不再有效",
            r"失效",
            r"不正确",
            r"不适用",
            r"不再适用",
            r"未通过",
            r"无法验证",
            r"未得到验证",
        ),
    ),
    (
        "effect",
        (
            r"\beffective(?:ly)?\b",
            r"\befficacious\b",
            r"\b(?:has|have|had|shows?|showed|demonstrates?|demonstrated|produces?|produced|yields?|yielded|exerts?|exerted|finds?|found|detects?|detected|observes?|observed)\s+(?:a\s+|an\s+)?(?:statistically\s+)?(?:significant\s+|positive\s+|negative\s+|causal\s+|strong\s+|substantial\s+)?effect\b",
            r"\b(?:a|an|the)\s+(?:statistically\s+)?(?:significant\s+)?(?:positive\s+|negative\s+)?effect\s+(?:was|is|were|has\s+been|had\s+been)\s+(?:found|observed|detected|present|evident|shown)\b",
        ),
        (
            r"\bno\s+(?:statistically\s+)?(?:significant\s+|detectable\s+|measurable\s+|discernible\s+|observable\s+)?effect\b",
            r"\bnull\s+effect\b",
            r"\beffects?\s+(?:is|was|were|becomes?|remains?)?\s*(?:null|zero|absent)\b",
            r"\bineffective\b",
            r"\bno\s+impact\b",
            r"\bno\s+(?:significant\s+)?(?:association|relationship|correlation|difference)\b",
        ),
    ),
    (
        "ability",
        (
            r"\bcan\b",
            r"\bable\s+to\b",
            r"\bcapable\s+of\b",
            r"可以",
            r"能够",
            r"有能力",
        ),
        (
            r"\bcannot\b",
            r"\bcan't\b",
            r"\bcan\s+not\b",
            r"\bcan\s+no\s+longer\b",
            r"\bunable\s+to\b",
            r"\bnot\s+able\s+to\b",
            r"\bno\s+longer\s+able\s+to\b",
            r"\bincapable\s+of\b",
            r"无法",
            r"不能",
            r"不可以",
            r"不能够",
            r"不能再",
            r"不足以",
            r"没有能力",
        ),
    ),
)

_COMPILED_POLARITY = tuple(
    (
        name,
        tuple(re.compile(pattern, _FLAGS) for pattern in positives),
        tuple(re.compile(pattern, _FLAGS) for pattern in negatives),
    )
    for name, positives, negatives in _POLARITY_GROUPS
)

_ROBUST_METHOD_MASK_RES = _compile_masks(
    (
        r"\brobust\s+(?:standard\s+)?(?:errors?|SEs?|variance|estimator|regression)\b",
        r"\bheteroskedasticity[- ]robust\b",
    )
)


def _group_side(
    text: str,
    positives: tuple[re.Pattern[str], ...],
    negatives: tuple[re.Pattern[str], ...],
) -> tuple[_Match | None, _Match | None]:
    """Return representative positive/negative terms with negative spans masked."""
    negative_matches: list[re.Match[str]] = []
    for regex in negatives:
        negative_matches.extend(regex.finditer(text))
    negative_spans = [(match.start(), match.end()) for match in negative_matches]
    positive_matches: list[re.Match[str]] = []
    for regex in positives:
        for match in regex.finditer(text):
            start, end = match.span()
            if any(start < n_end and n_start < end for n_start, n_end in negative_spans):
                continue
            positive_matches.append(match)

    def representative(matches: list[re.Match[str]]) -> _Match | None:
        if not matches:
            return None
        best = min(matches, key=lambda match: (match.start(), len(match.group(0))))
        return _Match(best.start(), best.end(), best.group(0), "")

    return representative(positive_matches), representative(negative_matches)


def _polarity_flips(before: str, after: str) -> tuple[list[str], bool]:
    cues: list[str] = []
    flipped = False
    for name, positives, negatives in _COMPILED_POLARITY:
        before_text, after_text = before, after
        if name == "robustness":
            before_text = _mask_phrases(before, _ROBUST_METHOD_MASK_RES)
            after_text = _mask_phrases(after, _ROBUST_METHOD_MASK_RES)
        before_pos, before_neg = _group_side(before_text, positives, negatives)
        after_pos, after_neg = _group_side(after_text, positives, negatives)
        if before_pos is not None and after_neg is not None and after_pos is None:
            cues.append(f"antonym:{_term(before_pos)}→{_term(after_neg)}")
            flipped = True
        elif (
            before_neg is not None
            and after_pos is not None
            and before_pos is None
            and after_neg is None
        ):
            cues.append(f"antonym:{_term(before_neg)}→{_term(after_pos)}")
            flipped = True
    return _dedupe(cues), flipped


# ---------------------------------------------------------------------------
# Invalidation markers
# ---------------------------------------------------------------------------

_INVALIDATION_PATTERNS = _compile_entries(
    (
        (
            "fail",
            r"\bfail(?:s|ed|ing|ure|ures)?\b|\b(?:does|do|did)\s+not\s+work\b|\bdoesn't\s+work\b|\bnot\s+working\b",
        ),
        ("no longer", r"\bno\s+longer\b"),
        ("unreliable", r"\bunreliab(?:le|ly|ility)\b"),
        ("invalid", r"\binvalid\b|\binvalidated?\b|\binvalidat(?:es|ing|ion)\b"),
        (
            "not robust",
            r"\b(?:not|no\s+longer|non[- ]?)\s*robust\b|\bfragil(?:e|ity)\b|\bunstable\b|\binstab(?:le|ility)\b",
        ),
        (
            "no effect",
            r"\bno\s+(?:statistically\s+)?(?:significant\s+|detectable\s+|measurable\s+|discernible\s+)?(?:effect|impact)s?\b|\bnull\s+(?:effect|result|finding)s?\b|\b(?:effect|result|finding)s?\s+(?:is|was|were|becomes?|remains?)?\s*null\b",
        ),
        (
            "insignificant",
            r"\binsignificant(?:ly)?\b|\bnon[- ]?significant(?:ly)?\b|\bnot\s+(?:statistically\s+)?significant(?:ly)?\b|\bno\s+(?:statistically\s+)?significance\b|\blacks?\s+(?:statistical\s+)?significance\b",
        ),
        (
            "no support",
            r"\b(?:not|no\s+longer)\s+supports?\b|\bunsupp(?:orted|ortive)\b|\b(?:does|do|did)\s+not\s+supports?\b|\bdoesn't\s+support\b|\bdon't\s+support\b|\bdidn't\s+support\b|\bfails?\s+to\s+supports?\b",
        ),
        (
            "does not hold",
            r"\b(?:does|do|did)\s+not\s+hold\b|\bdoesn't\s+hold\b|\bdidn't\s+hold\b|\bno\s+longer\s+holds?\b|\bfails?\s+to\s+hold\b|\bnot\s+valid\b",
        ),
        (
            "cannot generalize",
            r"\b(?:cannot|can't|can\s+not|unable\s+to|no\s+longer|fails?\s+to|(?:does|do|did)\s+not|doesn't|don't|didn't)\s+generaliz(?:e|es|ed|ing)\b|\bnot\s+generalizable\b|\bnon[- ]?generalizable\b|\bgeneralization\s+fail(?:s|ed|ure)\b",
        ),
        (
            "cannot replicate",
            r"\b(?:cannot|can't|can\s+not|unable\s+to|fails?\s+to|did\s+not)\s+replicat(?:e|ed|ing)\b|\bnot\s+replicated?\b|\breplication\s+fail(?:s|ed|ure)\b|\bunreplicable\b",
        ),
        (
            "deteriorate",
            r"\bdeteriorat(?:e|es|ed|ing|ion)\b|\bworsen(?:s|ed|ing)?\b|\bworse\b|\bdegrad(?:e|es|ed|ing|ation)\b|\bunderperform(?:s|ed|ing)?\b",
        ),
        ("cannot", r"\bcannot\b|\bcan't\b|\bcan\s+not\b|\bunable\s+to\b"),
        (
            "no evidence",
            r"\bno\s+(?:clear\s+|convincing\s+|strong\s+)?evidence\b|\blitt?le\s+evidence\b|\black\s+of\s+evidence\b|\bno\s+(?:significant\s+)?(?:association|relationship|correlation|difference)\b",
        ),
        ("失败", r"失败"),
        ("无效", r"无效(?!假设)|失效"),
        ("不再", r"不再"),
        ("不能", r"不能"),
        ("无法", r"无法"),
        ("不成立", r"不成立|不能成立|无法成立"),
        ("不可靠", r"不可靠|不够可靠|不可信"),
        ("不稳健", r"不稳健|不够稳健|脆弱|不稳定"),
        (
            "不显著",
            r"不显著|无显著|没有显著|未达到显著|未达显著|显著性消失|显著性不再|显著性不足|不具显著性",
        ),
        (
            "无法泛化",
            r"(?:无法|不能|不再|难以)(?:泛化|推广)|泛化(?:失败|能力不足|性能下降)",
        ),
        ("不支持", r"(?:不|不再|没有|未)(?:支持)|缺乏支持|证据不支持"),
        (
            "无效果",
            r"(?:没有|无|未有|缺乏)(?:显著)?(?:效果|影响|效应)|效应消失|作用消失",
        ),
        ("无证据", r"(?:没有|无|缺乏)(?:充分|有力)?证据"),
        (
            "恶化",
            r"恶化|变差|退化|性能下降|表现下降|精度下降|准确性下降|结果变差|表现变差",
        ),
        ("无法复现", r"(?:无法|不能)(?:复现|重复|重现)|复现失败|重复失败"),
        ("不适用", r"不适用|不再适用"),
    )
)

_HYPOTHESIS_TEST_MASK_PATTERNS = (
    r"\b(?:no\s+longer|not|never)\s+(?:test|tests|tested|testing|examine|examines|examined|examining|ask|asks|asked|asking|study|studies|studied|studying|investigate|investigates|investigated|investigating|pursue|pursues|pursued|check|checks|checked|checking)\b",
    r"(?:不再|不|未|没有|未曾|从未|停止)(?:再)?(?:检验|测试|考察|研究|探讨|追问|调查)",
)

_HYPOTHESIS_TEST_MASK_RES = _compile_masks(_HYPOTHESIS_TEST_MASK_PATTERNS)

_INVALIDATION_MASK_RES = _compile_masks(
    _HYPOTHESIS_TEST_MASK_PATTERNS
    + (
        r"无效假设|零假设",
        r"\brobust\s+(?:standard\s+)?(?:errors?|SEs?|variance|estimator|regression)\b",
        r"\bheteroskedasticity[- ]robust\b",
    )
)


def _invalidation_matches(text: str) -> dict[str, _Match]:
    masked = _mask_phrases(text, _INVALIDATION_MASK_RES)
    return _first_matches(masked, _INVALIDATION_PATTERNS)


# ---------------------------------------------------------------------------
# Hypothesis/question framing
# ---------------------------------------------------------------------------

_HYPOTHESIS_PATTERNS: tuple[tuple[str, str, bool], ...] = (
    ("hypothesis", r"\bhypothes(?:is|es)\b", True),
    ("research question", r"\bresearch\s+questions?\b", True),
    (
        "question frame",
        r"\b(?:the|our|this|main|central|primary|key)\s+question\b",
        True,
    ),
    (
        "question change",
        r"\bquestion\s+(?:has\s+)?(?:changed|shifted|been\s+revised|was\s+revised|was\s+reformulated)\b",
        True,
    ),
    ("we ask", r"\bwe\s+(?:now\s+)?ask\b", True),
    (
        "we test",
        r"\bwe\s+(?:now\s+|instead\s+)?(?:test|examine|investigate|study|ask)\b",
        True,
    ),
    (
        "no longer test",
        r"\bno\s+longer\s+(?:test|tests|tested|testing|examine|examines|examined|examining|ask|asks|asked|asking|study|studies|studied|studying|investigate|investigates|investigated|investigating|pursue|pursues|pursued|check|checks|checked|checking)\b",
        True,
    ),
    (
        "not test",
        r"\b(?:not|never)\s+(?:test|tests|tested|testing|examine|examines|examined|examining|ask|asks|asked|asking|study|studies|studied|studying|investigate|investigates|investigated|investigating|pursue|pursues|pursued|check|checks|checked|checking)\b",
        False,
    ),
    (
        "no longer test",
        r"不再(?:再)?(?:检验|测试|考察|研究|探讨|追问|调查)",
        True,
    ),
    (
        "new frame",
        r"\b(?:new|different|revised|updated|alternative)\s+(?:hypothes(?:is|es)|research\s+question|question|aim|objective)\b",
        True,
    ),
    (
        "revise frame",
        r"\b(?:revis(?:e|ed|es|ing)|reframe[ds]?|reformulat(?:e|ed|es|ing)|rewrit(?:e|ten|es|ing)|replac(?:e|ed|es|ing))\b[^.\n]{0,40}\b(?:hypothes(?:is|es)|research\s+question|question|aim|objective)\b",
        True,
    ),
    (
        "revise frame",
        r"\b(?:hypothes(?:is|es)|research\s+question|question|aim|objective)\b[^.\n]{0,40}\b(?:revis(?:ed|e|ing)|reframe[ds]?|reformulat(?:ed|e|ing)|shifted|changed|rewritten)\b",
        True,
    ),
    (
        "aim frame",
        r"\b(?:(?:research|study|primary|main|overall)\s+)?aim(?:\s+of\s+[^.\n]{0,40})?\s+(?:is|was|becomes?|has\s+(?:changed|shifted)|changed|shifted|now)\b",
        True,
    ),
    (
        "objective frame",
        r"\b(?:(?:research|study|primary|main|overall)\s+)?objective(?:\s+of\s+[^.\n]{0,40})?\s+(?:is|was|becomes?|has\s+(?:changed|shifted)|changed|shifted|now)\b",
        True,
    ),
    (
        "goal frame",
        r"\b(?:(?:research|study|primary|main|overall)\s+)?(?:goal|purpose)(?:\s+of\s+[^.\n]{0,40})?\s+(?:is|was|becomes?|has\s+(?:changed|shifted)|changed|shifted|now)\b",
        True,
    ),
    ("instead", r"\binstead\b", False),
    ("revise", r"\brevis(?:e|ed|es|ing)\b", False),
    ("假设", r"假设", True),
    ("研究问题", r"研究问题", True),
    ("研究目标", r"研究目标|研究目的", True),
    (
        "question change",
        r"(?:研究)?问题(?:已)?(?:改为|变为|调整为|转向|变成|不再是|现在是|改成了|变成了)",
        True,
    ),
    (
        "hypothesis change",
        r"(?:研究)?假设(?:已)?(?:改为|变为|调整为|变成|更新为|不再是|现在是|被修改|被调整|改成了|变成了)",
        True,
    ),
    (
        "no longer test",
        r"(?:不|未|没有|未曾|从未|停止)(?:再)?(?:检验|测试|考察|研究|探讨|追问|调查)",
        False,
    ),
    (
        "we test",
        r"(?:我们|本研究|本文)(?:现在|转而|改为)?(?:检验|测试|考察|追问)(?:一下)?",
        True,
    ),
    (
        "change to",
        r"(?:改为|转为|转向|转而)(?:检验|测试|考察|研究|探讨|追问|回答)",
        True,
    ),
    (
        "revise",
        r"(?:修改|调整|更新|改变|更换)(?:了)?(?:研究)?(?:假设|问题|目标|目的)",
        True,
    ),
    ("instead", r"(?:转而|而不是|而非)", False),
    (
        "rephrase",
        r"(?:重新表述|重新设定|重构|重新提出)(?:研究)?(?:假设|问题|目标)?",
        False,
    ),
)

_COMPILED_HYPOTHESIS = tuple(
    (label, re.compile(pattern, _FLAGS), strong)
    for label, pattern, strong in _HYPOTHESIS_PATTERNS
)

_HYPOTHESIS_CONTEXT_RE = re.compile(
    r"\b(?:hypothes(?:is|es)|research\s+question|question|aim|objective|goal|purpose|"
    r"ask|asks|asked|test|tests|tested|testing|examine|examines|examine[ds]|"
    r"investigate|investigates|investigated|study|studies|focus\s+on)\b|"
    r"研究问题|假设|研究目标|研究目的|检验|测试|考察|追问|研究|探讨",
    _FLAGS,
)

_HYPOTHESIS_FRAME_RE = re.compile(
    r"\b(?:hypothes(?:is|es)|research\s+question|question|aim|objective|goal|purpose)\b|"
    r"假设|研究问题|研究目标|研究目的",
    _FLAGS,
)

_WEAK_HYPOTHESIS_CONTEXT = {
    "instead": _HYPOTHESIS_CONTEXT_RE,
    "revise": _HYPOTHESIS_FRAME_RE,
    "rephrase": _HYPOTHESIS_FRAME_RE,
    "not test": _HYPOTHESIS_CONTEXT_RE,
}


def _hypothesis_matches(
    text: str, context_text: str
) -> list[tuple[str, bool, re.Match[str]]]:
    found: list[tuple[str, bool, re.Match[str]]] = []
    for label, regex, strong in _COMPILED_HYPOTHESIS:
        for match in regex.finditer(text):
            if not match.group(0).strip():
                continue
            if not strong:
                context = _WEAK_HYPOTHESIS_CONTEXT.get(label)
                if context is None:
                    continue
                check_text = context_text
                if label == "not test":
                    check_text = _mask_phrases(
                        context_text, _HYPOTHESIS_TEST_MASK_RES
                    )
                if not context.search(check_text):
                    continue
            found.append((label, strong, match))
    return found


def _hypothesis_change_info(
    before: str, after: str
) -> dict[str, Any]:
    context_text = before + "\n" + after
    before_matches = _hypothesis_matches(before, context_text)
    after_matches = _hypothesis_matches(after, context_text)
    before_labels = {label for label, _strong, _match in before_matches}
    after_labels = {label for label, _strong, _match in after_matches}
    new_labels = after_labels - before_labels
    removed_labels = before_labels - after_labels
    shared_labels = before_labels & after_labels
    changed = bool(new_labels or removed_labels or shared_labels)

    cues: list[str] = []
    if changed:
        cues.append("hypothesis_marker")
        seen_terms: set[str] = set()
        for label, _strong, match in sorted(
            (item for item in after_matches if item[0] in new_labels),
            key=lambda item: (item[2].start(), len(item[2].group(0))),
        ):
            term = _term(match.group(0))
            if term and term not in seen_terms:
                seen_terms.add(term)
                cues.append(f"hypothesis_shift:{term}")
            if len(seen_terms) >= 4:
                break
        for label, _strong, match in sorted(
            (item for item in before_matches if item[0] in removed_labels),
            key=lambda item: (item[2].start(), len(item[2].group(0))),
        ):
            term = _term(match.group(0))
            if term and term not in seen_terms:
                seen_terms.add(term)
                cues.append(f"hypothesis_removed:{term}")
            if len(seen_terms) >= 4:
                break
        if not new_labels and not removed_labels:
            for label, _strong, match in sorted(
                (item for item in after_matches if item[0] in shared_labels),
                key=lambda item: (item[2].start(), len(item[2].group(0))),
            ):
                term = _term(match.group(0))
                if term and term not in seen_terms:
                    seen_terms.add(term)
                    cues.append(f"hypothesis_restated:{term}")
                if len(seen_terms) >= 2:
                    break

    focus: tuple[int, int] | None = None
    if after_matches:
        best = min(
            after_matches, key=lambda item: (item[2].start(), len(item[2].group(0)))
        )
        focus = (best[2].start(), best[2].end())
    elif before_matches:
        best = min(
            before_matches, key=lambda item: (item[2].start(), len(item[2].group(0)))
        )
        focus = (best[2].start(), best[2].end())
    return {
        "change": changed,
        "cues": cues,
        "focus": focus,
        "before_labels": before_labels,
        "after_labels": after_labels,
    }


# ---------------------------------------------------------------------------
# Qualifier cues: scope, hedging, causal language, thresholds, conditions
# ---------------------------------------------------------------------------

_SCOPE_MASK_RES = _compile_masks(
    (
        r"\bnot\s+only\b",
        r"\bnot\s+just\b",
        r"\bnot\s+merely\b",
        r"\bnot\s+simply\b",
        r"\bnot\s+all\b",
        r"\bnot\s+every(?:one|body|thing)?\b",
        r"\bnot\s+always\b",
        r"\bif\s+and\s+only\s+if\b",
        r"不仅|不仅仅|不只是|不只|只要|并非所有|并不是所有|并非全部|不是所有|并非总是|并不总是|不一定总是|不是全部",
    )
)

_SCOPE_UNIVERSAL_PATTERNS = _compile_entries(
    (
        ("all", r"\ball\b"),
        ("every", r"\bevery(?:one|body|thing)?\b"),
        ("always", r"\balways\b"),
        ("universally", r"\buniversally\b"),
        ("regardless", r"\bregardless\b"),
        ("所有", r"所有"),
        ("全部", r"全部"),
        ("一切", r"一切"),
        ("一律", r"一律"),
        ("总是", r"总是"),
        ("始终", r"始终"),
        ("均", r"(?<!平)均"),
        ("都", r"都(?!市)"),
    )
)

_SCOPE_RESTRICTIVE_PATTERNS = _compile_entries(
    (
        ("only", r"\bonly\b"),
        ("solely", r"\bsolely\b"),
        ("exclusively", r"\bexclusively\b"),
        ("merely", r"\bmerely\b"),
        ("some", r"\bsome\b"),
        ("several", r"\bseveral\b"),
        ("few", r"\bfew\b"),
        ("among", r"\bamong\b"),
        ("under", r"\bunder\b"),
        ("except", r"\bexcept\b"),
        ("excluding", r"\bexcluding\b"),
        ("limited to", r"\blimited\s+to\b"),
        ("restricted to", r"\brestricted\s+to\b"),
        ("subset", r"\bsubset\b"),
        ("primarily", r"\bprimarily\b"),
        ("mainly", r"\bmainly\b"),
        ("mostly", r"\bmostly\b"),
        ("largely", r"\blargely\b"),
        ("partly", r"\bpartly\b"),
        ("partially", r"\bpartially\b"),
        (
            "for group with",
            r"\bfor\s+(?:patients|participants|subjects|adults|children|women|men|those|people|cases|firms|households|students|individuals)\s+with\b",
        ),
        (
            "in group with",
            r"\bin\s+(?:patients|participants|subjects|adults|children|women|men|those|people|cases|firms|households|students|individuals)\s+with\b",
        ),
        ("仅", r"仅(?:限于|限|在|对|有)?"),
        ("只", r"只(?:在|有|对|限于|能)?"),
        ("限于", r"限于"),
        ("局限于", r"局限于"),
        ("部分", r"部分"),
        ("有些", r"有些"),
        ("一些", r"一些"),
        ("少数", r"少数"),
        ("多数", r"多数"),
        ("除外", r"除外"),
        ("除…外", r"除[^，。！？；\n]{1,20}?(?:之外|外)"),
        ("个别", r"个别"),
        ("局部", r"局部"),
        ("之一", r"之一"),
    )
)


def _scope_info(before: str, after: str) -> list[str]:
    before_masked = _mask_phrases(before, _SCOPE_MASK_RES)
    after_masked = _mask_phrases(after, _SCOPE_MASK_RES)
    before_universal = _first_matches(
        before_masked, _SCOPE_UNIVERSAL_PATTERNS
    )
    after_universal = _first_matches(after_masked, _SCOPE_UNIVERSAL_PATTERNS)
    before_restrictive = _first_matches(
        before_masked, _SCOPE_RESTRICTIVE_PATTERNS
    )
    after_restrictive = _first_matches(after_masked, _SCOPE_RESTRICTIVE_PATTERNS)

    cues: list[str] = []
    paired_before: set[str] = set()
    paired_after: set[str] = set()

    added_restrictive = [
        family for family in after_restrictive if family not in before_restrictive
    ]
    if before_universal and added_restrictive:
        for u_family, u_match in sorted(
            before_universal.items(), key=lambda item: item[1].start
        ):
            for r_family in sorted(
                added_restrictive, key=lambda family: after_restrictive[family].start
            ):
                cues.append(
                    f"scope:{_term(u_match)}→{_term(after_restrictive[r_family])}"
                )
                paired_before.add(u_family)
                paired_after.add(r_family)

    removed_restrictive = [
        family for family in before_restrictive if family not in after_restrictive
    ]
    if not before_universal and after_universal and removed_restrictive:
        for r_family, r_match in sorted(
            before_restrictive.items(), key=lambda item: item[1].start
        ):
            if r_family not in removed_restrictive:
                continue
            for u_family, u_match in sorted(
                after_universal.items(), key=lambda item: item[1].start
            ):
                cues.append(f"scope:{_term(r_match)}→{_term(u_match)}")
                paired_before.add(r_family)
                paired_after.add(u_family)

    all_before = {**before_universal, **before_restrictive}
    all_after = {**after_universal, **after_restrictive}
    for family, match in sorted(all_after.items(), key=lambda item: item[1].start):
        if family in all_before or family in paired_after:
            continue
        cues.append(f"scope_added:{_term(match)}")
    for family, match in sorted(all_before.items(), key=lambda item: item[1].start):
        if family in all_after or family in paired_before:
            continue
        cues.append(f"scope_removed:{_term(match)}")
    return cues


_HEDGE_MONTH_MASK_RES = _compile_masks(
    (
        r"(?i:\b(?:in|during|since|until|by|of|early|late|mid|on|through)\s+)May\b",
        r"\bMay\s+\d{1,2}(?:st|nd|rd|th)?\b",
        r"\bMay\s+\d{4}\b",
    ),
    flags=0,
)

_HEDGE_MASK_RES = _compile_masks((r"不可能|不太可能",))

_HEDGE_PATTERNS = _compile_entries(
    (
        ("modal", r"\bmay\b|\bmight\b|\bcould\b"),
        ("likely", r"\blikely\b"),
        ("unlikely", r"\bunlikely\b"),
        ("probably", r"\bprobabl(?:e|y)\b"),
        ("possible", r"\bpossibl(?:e|y|ities?)\b|\bperhaps\b"),
        ("seem", r"\bseem(?:s|ed|ing)?\b|\bappear(?:s|ed|ing)?\s+to\b"),
        ("suggest", r"\bsuggest(?:s|ed|ing)?\b"),
        ("tend", r"\btend(?:s|ed|ing)?\s+to\b"),
        ("preliminary", r"\bpreliminar(?:y|ily)\b"),
        ("tentative", r"\btentativ(?:e|ely)\b"),
        ("uncertain", r"\buncertain(?:ty)?\b|\bunclear\b"),
        (
            "not all",
            r"\bnot\s+all\b|\bnot\s+every(?:one|body|thing)?\b|\bnot\s+always\b",
        ),
        ("not necessarily", r"\bnot\s+necessarily\b"),
        ("some cases", r"\bin\s+some\s+cases\b|\bto\s+some\s+extent\b"),
        ("可能", r"可能|或许|也许|大概"),
        ("似乎", r"似乎|好像|看似"),
        ("初步", r"初步|暂时"),
        ("未必", r"未必|不一定"),
        (
            "not all",
            r"并非所有|并不是所有|并非全部|不是所有|并不总是|不一定总是|并非总是|不是全部",
        ),
        ("不确定", r"尚不确定|尚不清楚|尚不明确|不确定"),
        ("不排除", r"不排除"),
        ("有待", r"有待"),
        ("倾向于", r"倾向于"),
        ("提示", r"提示"),
    )
)


def _hedge_matches(text: str) -> dict[str, _Match]:
    masked = _mask_phrases(text, _HEDGE_MONTH_MASK_RES)
    masked = _mask_phrases(masked, _HEDGE_MASK_RES)
    return _first_matches(masked, _HEDGE_PATTERNS)


def _hedge_info(before: str, after: str) -> list[str]:
    before_matches = _hedge_matches(before)
    after_matches = _hedge_matches(after)
    cues: list[str] = []
    for family, match in sorted(
        after_matches.items(), key=lambda item: item[1].start
    ):
        if family not in before_matches:
            cues.append(f"hedge_added:{_term(match)}")
    for family, match in sorted(
        before_matches.items(), key=lambda item: item[1].start
    ):
        if family not in after_matches:
            cues.append(f"hedge_removed:{_term(match)}")
    return cues


_CAUSAL_PATTERNS = _compile_entries(
    (
        ("cause", r"\bcaus(?:e|es|ed|ing|al|ally)\b"),
        ("lead to", r"\blead(?:s|ing)?\s+to\b|\bled\s+to\b"),
        ("result in", r"\bresult(?:s|ed|ing)?\s+in\b"),
        ("drive", r"\bdriv(?:e|es|en|ing)\b"),
        ("due to", r"\bdue\s+to\b|\bowing\s+to\b"),
        ("because of", r"\bbecause\s+of\b"),
        ("effect of", r"\b(?:effect|impact)\s+of\b"),
        ("produce", r"\bproduc(?:e|es|ed|ing)\b"),
        ("induce", r"\binduc(?:e|es|ed|ing)\b"),
        ("determine", r"\bdetermin(?:e|es|ed|ing)\b"),
        ("increase", r"\bincreas(?:e|es|ed|ing)\b"),
        (
            "decrease",
            r"\bdecreas(?:e|es|ed|ing)\b|\breduc(?:e|es|ed|ing)\b|\blower(?:s|ed|ing)?\b",
        ),
        ("improve", r"\bimprov(?:e|es|ed|ing)\b|\bbetter\b"),
        ("worsen", r"\bworsen(?:s|ed|ing)?\b|\bworse\b"),
        ("raise", r"\brais(?:e|es|ed|ing)\b"),
        ("boost", r"\bboost(?:s|ed|ing)?\b"),
        ("导致", r"导致"),
        ("引起", r"引起"),
        ("造成", r"造成"),
        ("使得", r"使得"),
        ("促使", r"促使"),
        ("带来", r"带来"),
        ("引发", r"引发"),
        ("决定", r"决定"),
        ("因果", r"因果"),
        ("影响", r"影响"),
        ("因为", r"因为"),
        ("由于", r"由于"),
        ("归因于", r"归因于"),
        ("提高了", r"提高了|提高"),
        ("降低了", r"降低了|降低"),
        ("增加了", r"增加了|增加"),
        ("减少了", r"减少了|减少"),
        ("改善了", r"改善了|改善"),
        ("恶化了", r"恶化了|恶化"),
    )
)

_CORRELATIONAL_PATTERNS = _compile_entries(
    (
        (
            "associated with",
            r"\bassociat(?:ed|ion)\s+with\b|\bassociation\s+(?:with|between)\b",
        ),
        ("correlation", r"\bcorrelat(?:e|es|ed|ing|ion|ional|ions)\b"),
        ("linked to", r"\blinked\s+(?:to|with)\b"),
        ("related to", r"\brelated\s+to\b"),
        ("relationship", r"\brelationship\s+(?:with|between)\b"),
        ("connected to", r"\bconnected\s+(?:to|with)\b"),
        ("相关", r"相关"),
        ("关联", r"关联"),
        ("伴随", r"伴随"),
        ("同步", r"同步"),
        ("预测", r"预测"),
        ("联系", r"联系"),
    )
)


def _causal_info(before: str, after: str) -> list[str]:
    before_causal = _first_matches(before, _CAUSAL_PATTERNS)
    after_causal = _first_matches(after, _CAUSAL_PATTERNS)
    before_corr = _first_matches(before, _CORRELATIONAL_PATTERNS)
    after_corr = _first_matches(after, _CORRELATIONAL_PATTERNS)
    if before_causal and not after_causal and after_corr:
        return ["causal→correlational"]
    if after_causal and not before_causal and before_corr:
        return ["correlational→causal"]
    return []


_THRESHOLD_PATTERNS = _compile_entries(
    (
        (
            "above",
            r"\babove(?=\s+(?:\d|zero|one|two|three|the\s+(?:mean|median|threshold|cutoff|cut-off|baseline|average)))",
        ),
        (
            "below",
            r"\bbelow(?=\s+(?:\d|zero|one|two|three|the\s+(?:mean|median|threshold|cutoff|cut-off|baseline|average)))",
        ),
        ("greater than", r"\bgreater\s+than\b"),
        ("less than", r"\bless\s+than\b"),
        ("more than", r"\bmore\s+than\b"),
        ("fewer than", r"\bfewer\s+than\b"),
        ("at least", r"\bat\s+least\b"),
        ("at most", r"\bat\s+most\b"),
        ("up to", r"\bup\s+to\b"),
        ("no more than", r"\bno\s+more\s+than\b"),
        ("no less than", r"\bno\s+less\s+than\b"),
        ("exceeds", r"\bexceed(?:s|ed|ing)?\b"),
        ("高于", r"高于"),
        ("低于", r"低于"),
        ("大于", r"大于"),
        ("小于", r"小于"),
        ("至少", r"至少"),
        ("至多", r"至多"),
        ("超过", r"超过"),
        ("<", r"(?<![<>=!-])<(?=\s*(?:\d|\.\d))"),
        (">", r"(?<![<>=!-])>(?=\s*(?:\d|\.\d))"),
        ("<=", r"<=(?=\s*(?:\d|\.\d))"),
        (">=", r">=(?=\s*(?:\d|\.\d))"),
        ("≤", r"≤"),
        ("≥", r"≥"),
    )
)

_THRESHOLD_PAIRS = (
    ("above", "below"),
    ("greater than", "less than"),
    ("more than", "fewer than"),
    ("at least", "at most"),
    ("高于", "低于"),
    ("大于", "小于"),
    ("至少", "至多"),
    ("<", ">"),
    ("<=", ">="),
    ("≤", "≥"),
)


def _threshold_info(before: str, after: str) -> list[str]:
    before_matches = _first_matches(before, _THRESHOLD_PATTERNS)
    after_matches = _first_matches(after, _THRESHOLD_PATTERNS)
    cues: list[str] = []
    paired_before: set[str] = set()
    paired_after: set[str] = set()
    for left, right in _THRESHOLD_PAIRS:
        if left in before_matches and right in after_matches:
            cues.append(
                f"threshold:{_term(before_matches[left])}→{_term(after_matches[right])}"
            )
            paired_before.add(left)
            paired_after.add(right)
        elif right in before_matches and left in after_matches:
            cues.append(
                f"threshold:{_term(before_matches[right])}→{_term(after_matches[left])}"
            )
            paired_before.add(right)
            paired_after.add(left)
    for family, match in sorted(
        after_matches.items(), key=lambda item: item[1].start
    ):
        if family not in before_matches and family not in paired_after:
            cues.append(f"threshold_added:{_term(match)}")
    for family, match in sorted(
        before_matches.items(), key=lambda item: item[1].start
    ):
        if family not in after_matches and family not in paired_before:
            cues.append(f"threshold_removed:{_term(match)}")
    return cues


_CONDITION_PATTERNS = _compile_entries(
    (
        ("when", r"\bwhen(?:ever)?\b"),
        ("if", r"\bif\b"),
        ("unless", r"\bunless\b"),
        ("provided that", r"\bprovided\s+that\b"),
        ("assuming", r"\bassuming\b"),
        ("given that", r"\bgiven\s+that\b"),
        ("as long as", r"\bas\s+long\s+as\b"),
        ("only if", r"\bonly\s+if\b"),
        ("in the case of", r"\bin\s+the\s+case\s+of\b"),
        ("如果", r"如果"),
        ("若", r"若(?!干)"),
        ("只要", r"只要"),
        ("除非", r"除非"),
        ("前提是", r"前提是"),
        ("条件下", r"在[^，。！？；\n]{1,16}?(?:条件|情况|情形)下"),
        ("倘若", r"倘若"),
        ("假如", r"假如"),
    )
)


def _condition_info(before: str, after: str) -> list[str]:
    before_matches = _first_matches(before, _CONDITION_PATTERNS)
    after_matches = _first_matches(after, _CONDITION_PATTERNS)
    cues: list[str] = []
    for family, match in sorted(
        after_matches.items(), key=lambda item: item[1].start
    ):
        if family not in before_matches:
            cues.append(f"condition_added:{_term(match)}")
    for family, match in sorted(
        before_matches.items(), key=lambda item: item[1].start
    ):
        if family not in after_matches:
            cues.append(f"condition_removed:{_term(match)}")
    return cues


# ---------------------------------------------------------------------------
# Numeric changes
# ---------------------------------------------------------------------------

_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_.])"
    r"([+-]?(?:(?:\d{1,3}(?:,\d{3})+)|(?:\d+(?:\.\d*)?)|(?:\.\d+))"
    r"(?:[eE][+-]?\d+)?)(%?)"
)


def _extract_numbers(text: str) -> list[tuple[str, float, int]]:
    numbers: list[tuple[str, float, int]] = []
    for match in _NUMBER_RE.finditer(text):
        raw_number = match.group(1)
        raw = raw_number + match.group(2)
        value_text = raw_number.replace(",", "")
        try:
            value = float(value_text)
        except ValueError:
            continue
        numbers.append((raw, value, match.start()))
    return numbers


def _numeric_info(
    before: str, after: str
) -> tuple[list[str], list[str], bool]:
    """Return ``(numeric cues excluding sign flips, sign-flip cues, sign flip)``."""
    before_numbers = _extract_numbers(before)
    after_numbers = _extract_numbers(after)
    cues: list[str] = []
    sign_cues: list[str] = []
    sign_flip = False
    common = min(len(before_numbers), len(after_numbers))
    changes = 0
    sign_changes = 0
    for index in range(common):
        before_raw, before_value, _ = before_numbers[index]
        after_raw, after_value, _ = after_numbers[index]
        if before_value == after_value:
            continue
        pair = f"{before_raw}→{after_raw}"
        if changes < 6:
            cues.append(f"numeric_change:{pair}")
            changes += 1
        if (before_value > 0 > after_value) or (before_value < 0 < after_value):
            sign_flip = True
            if sign_changes < 3:
                sign_cues.append(f"numeric_sign_flip:{pair}")
                sign_changes += 1
    added = 0
    for raw, _value, _position in after_numbers[common:]:
        if added < 3:
            cues.append(f"numeric_added:{raw}")
            added += 1
    removed = 0
    for raw, _value, _position in before_numbers[common:]:
        if removed < 3:
            cues.append(f"numeric_removed:{raw}")
            removed += 1
    return cues, sign_cues, sign_flip


# ---------------------------------------------------------------------------
# Generic negation
# ---------------------------------------------------------------------------

_NEGATION_EN_RE = re.compile(
    r"\bno\s+longer\b"
    r"|\bcan(?:not|'t|\s+not)\b"
    r"|\b(?:isn't|aren't|wasn't|weren't|don't|doesn't|didn't|won't|wouldn't|shouldn't|couldn't|hasn't|haven't|hadn't|mustn't|needn't)\b"
    r"|\bnever\b"
    r"|\bnot\b"
    r"|\bwithout\b"
    r"|\bno\s+(?:clear\s+|convincing\s+|strong\s+)?evidence\b"
    r"|\bno\s+(?:statistically\s+)?(?:significant\s+|detectable\s+|measurable\s+|discernible\s+)?(?:effect|impact)s?\b"
    r"|\bno\s+(?:significant\s+)?(?:association|relationship|correlation|difference)\b",
    _FLAGS,
)

_NEGATION_ZH_RE = re.compile(
    r"不再|无法|不能|未能|未必|并未|并不|不会|不可|没有"
    r"|未(?:能|曾|见|达到|通过|得到|发现|获得|证实|显著|支持)"
    r"|无(?:法|效|显著|证据|明显|影响|关联|差异|效果|作用)"
    r"|不(?!同|少|错|仅|但|论|管|断|只|久|过|妨|得|容|屑|幸|如|然|光|止|外|凡|时|乏)(?=\S)",
    _FLAGS,
)

_GENERIC_NEGATION_MASK_RES = _compile_masks(
    (
        r"\bnot\s+only\b",
        r"\bnot\s+just\b",
        r"\bnot\s+merely\b",
        r"\bnot\s+simply\b",
        r"\bnot\s+all\b",
        r"\bnot\s+every(?:one|body|thing)?\b",
        r"\bnot\s+always\b",
        r"\bnot\s+necessarily\b",
        r"\bwhether\s+or\s+not\b",
        r"\bor\s+not\b",
        r"\bif\s+not\b",
        r"\bnot\s+to\s+mention\b",
        r"\bwithout\s+loss\s+of\s+generality\b",
        r"不仅|不仅仅|不只是|不只|并非所有|并不是所有|并非全部|不是所有|并非总是|并不总是|不一定总是|不是全部|未必|不一定",
        *_HYPOTHESIS_TEST_MASK_PATTERNS,
    )
)

_EN_STOPWORDS = frozenset(
    """
    a an the and or but nor so yet for of to in on at by from with without within
    into onto over under about above below between among through during before
    after while when where which who whom whose what why how
    is are was were be been being am do does did doing done has have had having
    will would shall should can could may might must
    not no never none cannot can't don't doesn't didn't isn't aren't wasn't weren't
    won't wouldn't couldn't shouldn't
    i me my we us our you your he him his she her it its they them their
    this that these those there here than then thus hence therefore however
    although though because since if unless whether as also very more most less
    least much many some any all each both other another same own just only even
    still yet per via such rather quite longer
    """.split()
)

_CJK_STOP_CHARS = frozenset(
    "的了吗呢吧啊是在和与及或而也就都很我你他她它们这那有被把为以于其之并且但"
    "所以因为如果对于关于着一个一种将会已着过得地之不没未非再能可无到里时候"
    "样么要应该上下中内"
)


def _stem_en(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 4 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) > 3 and word.endswith("ed"):
        word = word[:-2]
    if len(word) > 3 and word.endswith("es"):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def _content_units(text: str) -> set[str]:
    plain = _strip_inline_markdown(text)
    units: set[str] = set()
    for word in re.findall(r"[A-Za-z][A-Za-z0-9_'-]{2,}", plain):
        lowered = word.lower()
        if lowered in _EN_STOPWORDS:
            continue
        stemmed = _stem_en(lowered)
        if stemmed and stemmed not in _EN_STOPWORDS:
            units.add(stemmed)
    for run in re.findall(r"[\u4e00-\u9fff]+", plain):
        if len(run) == 1:
            if run not in _CJK_STOP_CHARS:
                units.add(run)
            continue
        for index in range(len(run) - 1):
            pair = run[index : index + 2]
            if any(character in _CJK_STOP_CHARS for character in pair):
                continue
            units.add(pair)
    return units


def _negation_count(masked_text: str) -> int:
    return len(_NEGATION_EN_RE.findall(masked_text)) + len(
        _NEGATION_ZH_RE.findall(masked_text)
    )


def _content_similarity(before: str, after: str) -> float:
    """Conservative overlap gate for generic negation flips."""
    before_units = _content_units(before)
    after_units = _content_units(after)
    if not before_units or not after_units:
        return 0.0
    intersection = len(before_units & after_units)
    union = len(before_units | after_units)
    jaccard = intersection / union if union else 0.0
    if intersection >= 2 and jaccard >= 0.4:
        return jaccard
    if (
        intersection >= 1
        and min(len(before_units), len(after_units)) <= 2
        and jaccard >= 0.5
    ):
        return jaccard
    return 0.0


# ---------------------------------------------------------------------------
# Candidate analysis
# ---------------------------------------------------------------------------


def _note_for(kind: str, *, pure: str | None = None) -> str:
    note = _KIND_NOTES[kind]
    if pure == "insert":
        return (
            note
            + " The relevant wording is present only in the current text "
            "(inserted_only); check whether it is a new statement or a moved one."
        )
    if pure == "delete":
        return (
            note
            + " The relevant wording is present only in the previous text "
            "(deleted_only); check whether the invalidation/qualifier was "
            "withdrawn or moved."
        )
    return note


def _analyze_pair(before: str, after: str) -> tuple[str, list[str]]:
    """Classify one replace block into a kind and explanatory cues."""
    antonym_cues, polarity_flip = _polarity_flips(before, after)
    numeric_cues, sign_cues, numeric_sign_flip = _numeric_info(before, after)
    polarity_flip = polarity_flip or numeric_sign_flip

    before_masked = _mask_phrases(before, _GENERIC_NEGATION_MASK_RES)
    after_masked = _mask_phrases(after, _GENERIC_NEGATION_MASK_RES)
    before_negations = _negation_count(before_masked)
    after_negations = _negation_count(after_masked)
    negation_added = after_negations > before_negations
    negation_removed = before_negations > after_negations
    generic_negation = (negation_added or negation_removed) and bool(
        _content_similarity(before, after)
    )

    before_invalidation = _invalidation_matches(before)
    after_invalidation = _invalidation_matches(after)
    added_invalidation = [
        match
        for family, match in sorted(
            after_invalidation.items(), key=lambda item: item[1].start
        )
        if family not in before_invalidation
    ]
    removed_invalidation = [
        match
        for family, match in sorted(
            before_invalidation.items(), key=lambda item: item[1].start
        )
        if family not in after_invalidation
    ]

    hypothesis = _hypothesis_change_info(before, after)

    scope_cues = _scope_info(before, after)
    hedge_cues = _hedge_info(before, after)
    causal_cues = _causal_info(before, after)
    threshold_cues = _threshold_info(before, after)
    condition_cues = _condition_info(before, after)
    qualifier_cues = (
        scope_cues + hedge_cues + causal_cues + threshold_cues + numeric_cues + condition_cues
    )

    cues: list[str] = []
    cues.extend(antonym_cues)
    cues.extend(sign_cues)
    if polarity_flip or generic_negation:
        if negation_added:
            cues.append("negation_added")
        if negation_removed:
            cues.append("negation_removed")
    if added_invalidation:
        cues.append("invalidation_marker")
        for match in added_invalidation:
            cues.append(f"invalidation_marker:{_term(match)}")
    if removed_invalidation:
        cues.append("invalidation_removed")
        for match in removed_invalidation:
            cues.append(f"invalidation_removed:{_term(match)}")
    cues.extend(hypothesis["cues"])
    cues.extend(qualifier_cues)
    cues = _dedupe(cues)

    if polarity_flip or generic_negation:
        kind = "conclusion_reversal"
    elif added_invalidation or removed_invalidation:
        kind = "result_invalidation_candidate"
    elif hypothesis["change"]:
        kind = "hypothesis_change_candidate"
    elif qualifier_cues:
        kind = "qualifier_change_candidate"
    else:
        kind = "text_changed"
    return kind, cues


def _analyze_single(
    text: str, *, inserted: bool
) -> tuple[str | None, list[str], tuple[int, int] | None]:
    """Classify a pure insertion/deletion when it carries a strong cue.

    Ordinary pure additions/removals return no candidate; the caller records
    them through ``text_changed`` and notes.  Only explicit invalidation,
    hypothesis or qualifier wording is surfaced, with an explicit direction cue.
    """
    side_cue = "inserted_only" if inserted else "deleted_only"
    before = "" if inserted else text
    after = text if inserted else ""

    invalidation = _invalidation_matches(text)
    invalidation_cues: list[str] = []
    invalidation_focus: tuple[int, int] | None = None
    if invalidation:
        ordered = sorted(invalidation.items(), key=lambda item: item[1].start)
        if inserted:
            invalidation_cues.append("invalidation_marker")
            invalidation_cues.extend(
                f"invalidation_marker:{_term(match)}" for _family, match in ordered
            )
        else:
            invalidation_cues.append("invalidation_removed")
            invalidation_cues.extend(
                f"invalidation_removed:{_term(match)}" for _family, match in ordered
            )
        earliest = min((match for _family, match in ordered), key=lambda m: m.start)
        invalidation_focus = (earliest.start, earliest.end)

    hypothesis = _hypothesis_change_info(before, after)

    masked_scope_text = _mask_phrases(text, _SCOPE_MASK_RES)
    restrictive = _first_matches(masked_scope_text, _SCOPE_RESTRICTIVE_PATTERNS)
    hedge_matches = _hedge_matches(text)
    condition_matches = _first_matches(text, _CONDITION_PATTERNS)
    threshold_matches = _first_matches(text, _THRESHOLD_PATTERNS)

    prefix = "scope_added" if inserted else "scope_removed"
    hedge_prefix = "hedge_added" if inserted else "hedge_removed"
    condition_prefix = "condition_added" if inserted else "condition_removed"
    threshold_prefix = "threshold_added" if inserted else "threshold_removed"

    qualifier_cues: list[str] = []
    qualifier_positions: list[int] = []
    for _family, match in sorted(restrictive.items(), key=lambda item: item[1].start):
        qualifier_cues.append(f"{prefix}:{_term(match)}")
        qualifier_positions.append(match.start)
    for _family, match in sorted(
        hedge_matches.items(), key=lambda item: item[1].start
    ):
        qualifier_cues.append(f"{hedge_prefix}:{_term(match)}")
        qualifier_positions.append(match.start)
    for _family, match in sorted(
        threshold_matches.items(), key=lambda item: item[1].start
    ):
        qualifier_cues.append(f"{threshold_prefix}:{_term(match)}")
        qualifier_positions.append(match.start)
    for _family, match in sorted(
        condition_matches.items(), key=lambda item: item[1].start
    ):
        qualifier_cues.append(f"{condition_prefix}:{_term(match)}")
        qualifier_positions.append(match.start)

    kind: str | None
    focus: tuple[int, int] | None
    if invalidation:
        kind = "result_invalidation_candidate"
        focus = invalidation_focus
    elif hypothesis["change"]:
        kind = "hypothesis_change_candidate"
        focus = hypothesis["focus"]
    elif qualifier_cues:
        kind = "qualifier_change_candidate"
        best_position = min(qualifier_positions)
        best_match: _Match | None = None
        for collection in (restrictive, hedge_matches, threshold_matches, condition_matches):
            for match in collection.values():
                if match.start == best_position and (
                    best_match is None or len(match.text) < len(best_match.text)
                ):
                    best_match = match
        focus = (
            (best_match.start, best_match.end)
            if best_match is not None
            else (0, min(len(text), 1))
        )
    else:
        return None, [], None

    cues = [side_cue]
    cues.extend(invalidation_cues)
    cues.extend(hypothesis["cues"])
    cues.extend(qualifier_cues)
    return kind, _dedupe(cues), focus


def _build_candidate(
    *,
    kind: str,
    path: str,
    before: str,
    after: str,
    before_lines: list[int],
    after_lines: list[int],
    cues: list[str],
    pure: str | None = None,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "path": path,
        "before": before,
        "after": after,
        "before_lines": list(before_lines),
        "after_lines": list(after_lines),
        "before_locator": _locator(before_lines),
        "after_locator": _locator(after_lines),
        "cues": list(cues),
        "certainty": "candidate",
        "note": _note_for(kind, pure=pure),
    }


def _resolve_max_candidates(value: Any) -> tuple[int, str]:
    if value is None:
        return MAX_NARRATIVE_CANDIDATES, ""
    if isinstance(value, bool) or not isinstance(value, int):
        return (
            MAX_NARRATIVE_CANDIDATES,
            "max_candidates must be a non-negative integer; using the default "
            f"{MAX_NARRATIVE_CANDIDATES}.",
        )
    if value < 0:
        return 0, "max_candidates was negative; treated as 0 (no candidates returned)."
    return value, ""


def _empty_result() -> dict[str, Any]:
    return {
        "version": NARRATIVE_CHANGES_VERSION,
        "available": False,
        "candidates": [],
        "text_changed": False,
        "high_signal": False,
        "truncated": False,
        "notes": [],
    }


def compare_narrative_texts(
    previous_text: Any,
    current_text: Any,
    *,
    path: Any = "",
    max_candidates: Any = MAX_NARRATIVE_CANDIDATES,
) -> dict[str, Any]:
    """Compare two narrative texts and return change candidates.

    Parameters
    ----------
    previous_text, current_text:
        Strings containing research notes, report prose or manuscript text.
        Any non-string value (including ``None``) makes the comparison
        unavailable: the result has ``available=False``, no candidates and an
        explanatory note.  Inputs are never mutated.
    path:
        Optional path recorded on every candidate.  Non-string values are
        converted to a string (``None`` becomes ``""``).
    max_candidates:
        Optional cap on returned candidates.  ``None`` uses
        :data:`MAX_NARRATIVE_CANDIDATES`; a negative value is treated as ``0``;
        an invalid type falls back to the default with a note.

    Returns
    -------
    dict
        JSON-safe dictionary with ``version``, ``available``, ``candidates``,
        ``text_changed``, ``high_signal``, ``truncated`` and ``notes``.  Each
        candidate carries ``kind``, ``path``, ``before``, ``after``,
        ``before_lines``, ``after_lines``, ``before_locator``,
        ``after_locator``, ``cues``, ``certainty`` (always ``"candidate"``) and
        ``note``.  See the module docstring for kind priority, normalization,
        truncation and limits.
    """
    result = _empty_result()
    notes: list[str] = result["notes"]
    previous_ok = isinstance(previous_text, str)
    current_ok = isinstance(current_text, str)
    if not previous_ok or not current_ok:
        if not previous_ok:
            notes.append(
                "previous_text is not a string (got "
                f"{type(previous_text).__name__}); comparison is not available."
            )
        if not current_ok:
            notes.append(
                "current_text is not a string (got "
                f"{type(current_text).__name__}); comparison is not available."
            )
        return result

    result["available"] = True
    path_text = "" if path is None else (path if isinstance(path, str) else str(path))
    cap, cap_note = _resolve_max_candidates(max_candidates)
    if cap_note:
        notes.append(cap_note)

    before_records = _logical_lines(previous_text)
    after_records = _logical_lines(current_text)
    before_normalized = [record[0] for record in before_records]
    after_normalized = [record[0] for record in after_records]
    text_changed = before_normalized != after_normalized
    result["text_changed"] = text_changed

    if not text_changed:
        if previous_text != current_text:
            notes.append(
                "Only whitespace or Markdown formatting differences (blank "
                "lines, heading levels, emphasis, list markers or fences) were "
                "found; text_changed is false."
            )
        return result

    entries: list[tuple[int, dict[str, Any], bool]] = []
    document_index = 0
    added_lines_total = 0
    removed_lines_total = 0
    pure_candidates = 0
    matcher = difflib.SequenceMatcher(
        None, before_normalized, after_normalized, autojunk=False
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace":
            before_block = before_records[i1:i2]
            after_block = after_records[j1:j2]
            if not before_block or not after_block:
                continue
            if "\n".join(record[0] for record in before_block) == "\n".join(
                record[0] for record in after_block
            ):
                continue
            before_raw = "\n".join(record[2] for record in before_block)
            after_raw = "\n".join(record[2] for record in after_block)
            before_analysis = _mask_block_markers(
                [record[2] for record in before_block]
            )
            after_analysis = _mask_block_markers(
                [record[2] for record in after_block]
            )
            kind, cues = _analyze_pair(before_analysis, after_analysis)
            before_lines = [record[1] for record in before_block]
            after_lines = [record[1] for record in after_block]
            before_focus, after_focus = _changed_spans(before_raw, after_raw)
            before_excerpt, before_truncated = _excerpt_around(
                before_raw, before_focus
            )
            after_excerpt, after_truncated = _excerpt_around(after_raw, after_focus)
            candidate = _build_candidate(
                kind=kind,
                path=path_text,
                before=before_excerpt,
                after=after_excerpt,
                before_lines=before_lines,
                after_lines=after_lines,
                cues=cues,
            )
            entries.append((document_index, candidate, before_truncated or after_truncated))
            document_index += 1
        elif tag == "insert":
            block = after_records[j1:j2]
            if not block:
                continue
            added_lines_total += len(block)
            raw = "\n".join(record[2] for record in block)
            analysis = _mask_block_markers([record[2] for record in block])
            kind, cues, focus = _analyze_single(analysis, inserted=True)
            if kind is None:
                continue
            excerpt, excerpt_truncated = _excerpt_around(
                raw, focus if focus is not None else (0, min(len(raw), 1))
            )
            candidate = _build_candidate(
                kind=kind,
                path=path_text,
                before="",
                after=excerpt,
                before_lines=[],
                after_lines=[record[1] for record in block],
                cues=cues,
                pure="insert",
            )
            entries.append((document_index, candidate, excerpt_truncated))
            document_index += 1
            pure_candidates += 1
        elif tag == "delete":
            block = before_records[i1:i2]
            if not block:
                continue
            removed_lines_total += len(block)
            raw = "\n".join(record[2] for record in block)
            analysis = _mask_block_markers([record[2] for record in block])
            kind, cues, focus = _analyze_single(analysis, inserted=False)
            if kind is None:
                continue
            excerpt, excerpt_truncated = _excerpt_around(
                raw, focus if focus is not None else (0, min(len(raw), 1))
            )
            candidate = _build_candidate(
                kind=kind,
                path=path_text,
                before=excerpt,
                after="",
                before_lines=[record[1] for record in block],
                after_lines=[],
                cues=cues,
                pure="delete",
            )
            entries.append((document_index, candidate, excerpt_truncated))
            document_index += 1
            pure_candidates += 1

    total = len(entries)
    kept_entries: list[tuple[int, dict[str, Any], bool]]
    dropped = False
    if cap == 0:
        kept_entries = []
        dropped = total > 0
    elif total > cap:
        ranked = sorted(
            entries,
            key=lambda entry: (_KIND_RANK[entry[1]["kind"]], entry[0]),
        )[:cap]
        ranked.sort(key=lambda entry: entry[0])
        kept_entries = ranked
        dropped = True
    else:
        kept_entries = list(entries)

    kept_excerpt_truncated = any(entry[2] for entry in kept_entries)
    candidates = [entry[1] for entry in kept_entries]
    kept_pure_candidates = sum(
        1
        for entry in kept_entries
        if entry[1]["cues"]
        and entry[1]["cues"][0] in {"inserted_only", "deleted_only"}
    )
    result["candidates"] = candidates
    result["truncated"] = bool(dropped or kept_excerpt_truncated)
    result["high_signal"] = any(
        candidate["kind"] in _HIGH_SIGNAL_KINDS for candidate in candidates
    )

    if added_lines_total or removed_lines_total:
        if pure_candidates:
            pure_note = (
                "Pure additions/deletions were present "
                f"({added_lines_total} added line(s), {removed_lines_total} "
                f"deleted line(s)); {pure_candidates} added-only/deleted-only "
                "block(s) with strong cues were detected (inserted_only/"
                "deleted_only)."
            )
            if kept_pure_candidates < pure_candidates:
                pure_note += (
                    f" {kept_pure_candidates} of {pure_candidates} are included "
                    "after max_candidates truncation."
                )
            pure_note += (
                " Other pure blocks are reflected in text_changed only."
            )
            notes.append(pure_note)
        else:
            notes.append(
                "Pure additions/deletions were present "
                f"({added_lines_total} added line(s), {removed_lines_total} "
                "deleted line(s)) without strong narrative cues; they are "
                "reflected in text_changed only and no candidate was reported "
                "for them."
            )
    if dropped:
        notes.append(
            f"Only {len(candidates)} of {total} candidates are included "
            f"(max_candidates={cap}); higher-priority candidates were kept in "
            "document order."
        )
    if kept_excerpt_truncated:
        notes.append(
            "Some before/after excerpts were shortened to "
            f"{MAX_CANDIDATE_TEXT_CHARS} characters around the changed wording."
        )
    return result
