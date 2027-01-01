"""Home-page research digest synthesis for Roundweft research history.

The research-history layer (:mod:`roundweft.round_history`) records many
low-level events: per-file numeric cell changes, lifecycle events, cross-file
related-result candidates, model static-analysis events, restored files and
optional narrative/claim/question/parameter changes.  A home page needs the
short version of that story: "what are the points of this round?", with each
point still linked to its underlying evidence.

This module synthesises those points from an already-built history dictionary.
It is deterministic, read-only and stdlib-only: it never reads a project file,
never calls a model, never mutates ``history`` and never invents a path,
locator, field or numeric value.  Every value shown in a summary/detail comes
from an input record; every item carries the underlying ``path``/``locator``
entries it was built from.

Public API
----------
``HISTORY_DIGEST_VERSION``
    Schema version of the returned dictionary (``"0.1"``).
``build_history_digest(history, *, max_items=16)``
    Return the JSON-safe digest::

        {"version": HISTORY_DIGEST_VERSION,
         "items": [
             {"round_id": "02",
              "kind": "related_result",
              "summary": "第 02 轮：AUC 0.70 → 0.56 同时出现在 results/a.xlsx 与 results/b.dta（2 个来源）",
              "detail": "...",
              "paths": ["results/a.xlsx", "results/b.dta"],
              "evidence": [{"path": "...", "locator": "row=3", "before_locator": "row=4"}],
              "candidate": True,
              "boundary": "..."},
             ...
         ],
         "counts": {"related_result": 1},
         "omitted": 0,
         "notes": ["..."]}

    ``max_items`` must be a non-negative integer (``bool`` is rejected); a
    negative or non-integer value raises ``ValueError``.  ``items`` is capped at
    ``max_items``; ``omitted`` counts items dropped by that cap; ``counts``
    describes the returned items only.  With ``max_items=0`` the item list is
    empty and everything is reported in ``omitted``.

Input
-----
``history`` is the output of :func:`roundweft.round_history.build_round_history`
(or a hand-built dictionary of the same shape).  Missing, ``None`` or malformed
fields are tolerated: unusable records are skipped, never raised.  The digest
reads, when present:

* ``rounds[*]``: ``id`` (or ``round_id``), ``result_lifecycle``
  (``events``/``counts``/``counts_total``/``status``/``tables``/``unresolved``/
  ``events_omitted``), ``related_result_groups``, ``table_changes``,
  ``initial_results``, ``new_tables``, ``model_changes``, ``restored_files``,
  ``notes_changed``, ``method_changes``, ``specification_changes``,
  ``files_*``, ``code_changed``/``code_stats``, ``claim_changes``,
  ``question_persistence``, ``methods_changed``, ``specification_changed``,
  ``documentation_changed``, ``event_type`` and ``headline``;
* top-level ``related_results.groups``, ``result_lifecycle``,
  ``model_tracking``, ``restored_files``, ``key_result_changes``,
  ``initial_results``, ``new_tables`` and ``question_persistence``;
* optional newer fields (per round or at top level, round-keyed or carrying
  ``round_id``): ``narrative_changes``, ``claims_questions``,
  ``claims_change``/``claims_changes``, ``question_changes``,
  ``parameter_changes``/``protocol_parameter_changes`` and
  ``protocol_changes``.  The shapes follow :mod:`roundweft.narrative_changes`
  and :mod:`roundweft.structured_research`.

Synthesis rules
---------------
Cross-file related results
    A valid related group (same round, resolved ``metric``/``field``, a
    supported state transition and at least two distinct paths) becomes one
    ``related_result`` item.  Supported transitions are numeric→numeric
    (``increased``/``decreased``/``unchanged``), numeric→empty/missing/absent
    (``removed``), empty/missing/absent or non-numeric→numeric (``added``) and
    numeric→non-numeric (``modified``); for non-numeric transitions the raw
    ``before``/``after`` may be ``None`` and the item uses state/text wording
    such as "AUC 0.84 在两份结果表中被移除/变为空值" instead of showing
    ``None → None``.  Numeric summaries list every path and the number of
    sources/paths.  Per-file ``numeric_modified`` changes whose cell matches
    the group's sources are suppressed so the same move is shown once, and
    matching per-cell lifecycle events (``numeric_removed``, ``numeric_added``,
    ``numeric_from_empty``, ``indeterminate``) are folded into the group item
    as well; their paths and evidence are still merged into the group when not
    already present.  The item is always ``candidate=True`` with the
    independence boundary: equal metric names, values and states may be
    independent experiments and are not confirmed to share an origin.
Result lifecycle
    ``numeric_modified`` -> one item per remaining changed cell (never repeated
    for a related group).  A matched-cell ``numeric_removed`` is worded as
    "previously reported value became empty/missing (data missing, not
    deleted)".  Structural events (``row_deleted``/``column_deleted``/
    ``file_deleted`` and the matching ``row_added``/``column_added``/
    ``file_added``) are shown as structure items and keep ``row_key``,
    ``column`` and ``path``; the numeric summary events emitted alongside a
    structural deletion/addition (``source=row_deleted`` etc.) are suppressed
    against their structural event so a row deletion is never presented as a
    cell becoming empty.  If only a summary event is present, a structural item
    is synthesised from it.  ``historical_result_restored`` is a candidate
    ("returns to round X's value"); ``indeterminate`` keeps the original
    before/after text and says the change cannot be judged.  ``unresolved``
    records become ``uncertainty`` items (parse errors, unavailable material,
    incomplete comparisons) instead of a false "no change".
Models, restores, parameters, claims, questions, narrative
    Model events name the model/parameter/call change and always state that
    they come from Python AST static analysis and do not prove execution.
    Restored files are ``restored_code`` / ``restored_protocol`` items.
    Optional parameter changes read "protocol <name> <before> → <after>".
    Optional claim status changes read "claim X status supported → retracted";
    persistent questions read "question Y 持续 open 且有新增未解决 note".
    Narrative candidates use the original before/after excerpts, are marked as
    candidates and never decide whether a conclusion is reversed or a result
    invalid; high-signal kinds say "结论/限定/假设/结果失效候选，需核对原文".
Fallbacks
    A round with none of the above still gets a short fallback item for
    methods/specification changes, text changes or file changes (in that
    order), or a ``no_change``/headline item.  Every round in the input gets at
    least one item unless ``max_items`` truncates it.

Priorities and truncation
-------------------------
Items are ordered by round (history order, with round ids only present in
top-level fields appended in numeric/lexicographic order) and, within one
round, by this priority: related results and numeric results, indeterminate /
uncertainty, deletions, historical restore and file restores, models,
structural additions, protocol parameters, claims, questions, narrative/text,
fallbacks, baseline, no-change.  ``max_items`` keeps the first items in that
order.  When the cap applies, every round first keeps its highest-priority
item (so as many rounds as ``max_items`` allows are represented), then the
remaining slots are filled in round/priority order; the dropped count is
recorded in ``omitted`` (and in ``notes``).

Boundaries
----------
The digest does not judge causality, quality, progress or correctness.  It
reports mechanical events and explicitly labels candidates (cross-file
relatedness, historical restore, static model analysis, narrative changes) and
uncertainty.  ``notes`` records input truncation, skipped records and digest
truncation so callers can show the limitations next to the items.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from typing import Any

HISTORY_DIGEST_VERSION = "0.1"
DEFAULT_MAX_ITEMS = 16
NUMERIC_TOLERANCE = 1e-9

__all__ = [
    "HISTORY_DIGEST_VERSION",
    "HISTORY_DIGEST_KIND_LABELS",
    "build_history_digest",
]

#: Concise Chinese labels for every ``kind`` emitted by
#: :func:`build_history_digest`.  Renderers can import this mapping instead of
#: maintaining their own table.
HISTORY_DIGEST_KIND_LABELS: dict[str, str] = {
    "related_result": "跨文件关联",
    "baseline": "基线",
    "numeric_modified": "数值变化",
    "result_change": "结果变化",
    "numeric_removed": "数值转为空值/缺失",
    "indeterminate": "无法判断",
    "uncertainty": "比较受限",
    "numeric_from_empty": "空值恢复为数值",
    "numeric_added": "数值新增",
    "file_deleted": "结果文件删除",
    "column_deleted": "结果列删除",
    "row_deleted": "结果行删除",
    "historical_result_restored": "历史值恢复",
    "restored_code": "代码/配置恢复",
    "restored_protocol": "方案恢复",
    "model_definition_changed": "模型定义调整",
    "model_replaced": "模型替换",
    "model_call_changed": "模型调用变化",
    "model_added": "模型新增",
    "model_removed": "模型移除",
    "model_call_added": "新增模型调用",
    "model_call_removed": "移除模型调用",
    "row_added": "结果行新增",
    "column_added": "结果列新增",
    "file_added": "结果文件新增",
    "protocol_parameter": "协议/配置参数",
    "claim_change": "声明变化",
    "question_persistent": "研究问题持续",
    "question_change": "研究问题变化",
    "narrative_candidate": "文字变化候选",
    "narrative_text": "文字变化",
    "method_change": "方法/设定",
    "text_change": "文字变化",
    "file_change": "文件变更",
    "code_change": "代码变化",
    "round_change": "多类变化",
    "no_change": "未检测到变化",
}

# ---------------------------------------------------------------------------
# Kind priorities (lower first) and boundary texts

_KIND_PRIORITY: dict[str, int] = {
    "related_result": 10,
    "baseline": 15,
    "numeric_modified": 20,
    "result_change": 25,
    "numeric_removed": 30,
    "indeterminate": 35,
    "uncertainty": 36,
    "numeric_from_empty": 37,
    "numeric_added": 38,
    "file_deleted": 40,
    "column_deleted": 41,
    "row_deleted": 42,
    "historical_result_restored": 50,
    "restored_code": 51,
    "restored_protocol": 52,
    "model_definition_changed": 60,
    "model_replaced": 61,
    "model_call_changed": 62,
    "model_added": 63,
    "model_removed": 64,
    "model_call_added": 65,
    "model_call_removed": 66,
    "row_added": 70,
    "column_added": 71,
    "file_added": 72,
    "protocol_parameter": 80,
    "claim_change": 90,
    "question_persistent": 95,
    "question_change": 96,
    "narrative_candidate": 110,
    "narrative_text": 120,
    "method_change": 130,
    "text_change": 131,
    "file_change": 132,
    "code_change": 133,
    "round_change": 134,
    "no_change": 150,
}

_STRUCTURAL_TYPES = (
    "file_deleted",
    "column_deleted",
    "row_deleted",
    "row_added",
    "column_added",
    "file_added",
)
_STRUCTURAL_SOURCES = frozenset(_STRUCTURAL_TYPES)

_MODEL_EVENT_TYPES = frozenset(
    {
        "model_replaced",
        "model_definition_changed",
        "model_call_changed",
        "model_added",
        "model_removed",
        "model_call_added",
        "model_call_removed",
    }
)

_HIGH_SIGNAL_NARRATIVE_KINDS: dict[str, str] = {
    "conclusion_reversal": "结论反转",
    "result_invalidation": "结果失效",
    "result_invalidation_candidate": "结果失效",
    "hypothesis_change": "假设调整",
    "hypothesis_change_candidate": "假设调整",
    "qualifier_change": "限定条件",
    "qualifier_change_candidate": "限定条件",
}

_BOUNDARY_GROUP = (
    "跨文件关联仅为候选：相同指标名与相同前后值可能是独立实验，未确认同源；"
    "未合并或删除原始逐文件数值变化。"
)
_BOUNDARY_GROUP_LONG = (
    " long-format 结果表中 field 相同但 row_key 不同，关联更弱，需人工核对。"
)
_BOUNDARY_GROUP_REMOVED = (
    "数值变为空值/缺失按数据缺失处理，不是数值删除，也不能据此判断研究结论失效。"
)
_BOUNDARY_GROUP_ADDED = (
    "新增数值或由空值/非数值变为数值，不代表新增实验或研究结论变化。"
)
_BOUNDARY_GROUP_MODIFIED = (
    "数值变为非数值文本无法可靠分类，保留原文供核对，不按数值删除或修改处理。"
)
_BOUNDARY_NUMERIC = (
    "仅表示同一行同一字段的数值前后不同；不等于研究结论变化，也不说明变化原因。"
)
_BOUNDARY_NUMERIC_ROW_ORDER = (
    "按行序匹配的数值变化为候选，行顺序变化时可能错配；数值变化不等于研究结论变化。"
)
_BOUNDARY_REMOVED = (
    "数值变为空值或缺失标记，按数据缺失处理，不是数值删除；可能是尚未填写或提取缺失，"
    "不能据此判断研究结论失效。"
)
_BOUNDARY_ADDED = (
    "此前非数值的单元格本轮成为数值；仅表示表格内容变化，不表示新增实验或结论变化。"
)
_BOUNDARY_FROM_EMPTY = (
    "空值或缺失单元格变为数值；不表示新增实验、数据来源或结论变化。"
)
_BOUNDARY_STRUCT_DELETE = (
    "仅在相邻两轮历史视图均可用且已解析时记录结构删除；删除结果行/列/文件"
    "不等于研究结论删除或数据失效。"
)
_BOUNDARY_STRUCT_ADD = (
    "仅在相邻两轮历史视图均可用且已解析时记录结构新增；新增结果行/列/文件"
    "不代表研究进展或结论变化。"
)
_BOUNDARY_ROW_ORDER = "按行序匹配的结构事件为候选，行顺序变化时可能错配。"
_BOUNDARY_RESTORE = (
    "历史结果恢复仅为候选：本轮数值回到更早非相邻轮次出现过的值，"
    "不代表研究方案、结论或数据来源已恢复；按行序匹配时为候选风险。"
)
_BOUNDARY_RESTORED_FILE = (
    "仅表示文件字节内容与更早轮次一致且不同于上一轮，属于恢复候选；"
    "不表示执行、结论或研究方案语义一致；文件恢复不自动抑制方法/模型变化事件。"
)
_BOUNDARY_INDETERMINATE = (
    "无法判断：数值在本轮变为非数值文本或变化无法可靠分类；保留原文供核对，"
    "不按数值删除或修改处理，也不能据此判断结论失效。"
)
_BOUNDARY_UNCERTAINTY = (
    "材料缺失、解析失败或比较未完成时，不能据此认为未发生变化；"
    "仅说明无法从 history 输入判断。"
)
_BOUNDARY_MODEL = (
    "模型事件来自 Python AST 静态分析，只解析源码结构，不导入或执行代码；"
    "不证明模型已执行或结果由该模型生成，也不代表研究结论变化。"
)
_BOUNDARY_PARAMETER = (
    "协议/配置参数变化仅表示输入文件中参数文本不同；不代表分析实际按该参数执行，"
    "也不判断变化是否合理。"
)
_BOUNDARY_CLAIM = (
    "声明变化来自输入记录；仅描述声明/状态或表述变化，不评价证据充分性、结论正确性，"
    "也不判断研究进展。"
)
_BOUNDARY_QUESTION = (
    "问题/假设状态与新增 note 来自输入记录；仅描述记录中的持续状态，"
    "不代表研究判断、结论或质量未变。"
)
_BOUNDARY_QUESTION_LEGACY = (
    "仅说明研究问题/假设文字在连续多轮中保持一致且期间有方法/结果变化；"
    "不代表研究判断、结论或质量未变。"
)
_BOUNDARY_NARRATIVE_HIGH = (
    "仅基于前后文本的机械对照（行级 diff），属于候选，不裁决结论对错、研究是否失效"
    "或假设是否成立；需核对原文上下文、证据与统计结果。"
)
_BOUNDARY_NARRATIVE_TEXT = (
    "仅表示文本内容发生变化，属于文本对照候选；不代表结论或研究判断改变。"
)
_BOUNDARY_BASELINE = (
    "基线轮数值仅来自本轮历史视图；不代表研究结论、数据质量或进展。"
)
_BOUNDARY_NO_CHANGE = (
    "仅表示 history 中没有可展示的机械事件；不代表研究没有发生实质变化，"
    "也不评价进展或质量。"
)
_BOUNDARY_METHOD = (
    "方法与设定变化来自源码或协议文本的模式识别，仅表示材料中出现相应方法/设定；"
    "不证明已执行，也不证明模型拟合或研究结论变化。"
)
_BOUNDARY_TEXT = (
    "仅表示笔记/论文文本新增或修改；不代表结论、证据或研究质量改变。"
)
_BOUNDARY_FILE = (
    "文件变更仅表示文件出现、修改、删除或重命名；不代表研究结论或进展。"
)
_BOUNDARY_CODE = (
    "仅表示代码文件发生变化；未识别到方法、模型或结果变化，不代表执行或结论变化。"
)


# ---------------------------------------------------------------------------
# Small read-only normalisation helpers


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _items(value: Any) -> list[Any]:
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _number_text(value)
    return str(value).strip()


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _count(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return max(0, int(value))
    return 0


def _close(left: float | None, right: float | None) -> bool:
    if left is None or right is None:
        return False
    return abs(left - right) <= NUMERIC_TOLERANCE


def _number_text(value: Any, text: Any = "") -> str:
    """Display text for a value: prefer the history text, never invent one."""

    text_value = _text(text)
    if text_value:
        return text_value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isfinite(value):
            return format(value, ".12g")
        return str(value)
    return _text(value)


def _num_key(value: Any) -> str:
    number = _finite(value)
    if number is not None:
        return format(number, ".17g")
    return f"text:{_text(value)}"


def _value_key(value: Any, text: Any) -> tuple[str, str]:
    number = _finite(value)
    if number is not None:
        return ("n", format(number, ".17g"))
    text_value = _text(text)
    if text_value:
        return ("t", text_value)
    return ("x", "")


def _short(value: Any, limit: int = 80) -> str:
    text = " ".join(_text(value).split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def _long(value: Any, limit: int = 400) -> str:
    text = " ".join(_text(value).split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def _evidence_entry(
    path: Any, locator: Any = "", before_locator: Any = ""
) -> dict[str, Any] | None:
    path_text = _text(path)
    if not path_text:
        return None
    entry: dict[str, Any] = {"path": path_text, "locator": _text(locator)}
    before_text = _text(before_locator)
    if before_text:
        entry["before_locator"] = before_text
    return entry


def _evidence_key(entry: Mapping[str, Any]) -> tuple[str, str, str]:
    return (
        _text(entry.get("path")),
        _text(entry.get("locator")),
        _text(entry.get("before_locator")),
    )


def _dedupe_evidence(entries: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for raw in _items(entries):
        if not isinstance(raw, Mapping):
            continue
        entry = _evidence_entry(
            raw.get("path"), raw.get("locator"), raw.get("before_locator")
        )
        if entry is None:
            continue
        key = _evidence_key(entry)
        if key in seen:
            continue
        seen.add(key)
        result.append(entry)
    return result


def _join_paths(paths: list[str]) -> str:
    if len(paths) == 1:
        return paths[0]
    if len(paths) == 2:
        return f"{paths[0]} 与 {paths[1]}"
    return "、".join(paths[:-1]) + f" 与 {paths[-1]}"


def _with_context(base: str, *extras: str) -> str:
    parts = [part for part in extras if part]
    if not parts:
        return base
    return f"{base}（{'；'.join(parts)}）"


def _path_context(path: Any, row_key: Any = "") -> str:
    path_text = _text(path)
    row_text = _text(row_key)
    return "，".join(part for part in (path_text, row_text) if part)


def _line_locator(item: Mapping[str, Any]) -> str:
    locator = _text(item.get("locator"))
    if locator:
        return locator
    line = item.get("line")
    if isinstance(line, int) and not isinstance(line, bool) and line > 0:
        return f"line={line}"
    return ""


def _lines_locator(value: Any) -> str:
    numbers: list[int] = []
    for raw in _items(value):
        if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
            if raw not in numbers:
                numbers.append(raw)
    if not numbers:
        return ""
    numbers.sort()
    if len(numbers) == 1:
        return f"line={numbers[0]}"
    return f"lines={numbers[0]}-{numbers[-1]}"


def _make_item(
    round_id: str,
    kind: str,
    summary: str,
    detail: str,
    evidence: Any,
    *,
    candidate: bool = False,
    boundary: str = "",
    paths: Any = None,
) -> dict[str, Any]:
    ev = _dedupe_evidence(evidence)
    path_list: list[str] = []
    for raw in _items(paths):
        path_text = _text(raw)
        if path_text and path_text not in path_list:
            path_list.append(path_text)
    for entry in ev:
        if entry["path"] not in path_list:
            path_list.append(entry["path"])
    return {
        "round_id": _text(round_id),
        "kind": kind,
        "summary": summary,
        "detail": detail,
        "paths": path_list,
        "evidence": ev,
        "candidate": bool(candidate),
        "boundary": boundary,
    }


def _round_prefix(round_id: str) -> str:
    return f"第 {round_id} 轮："


def _round_sort_key(round_id: str) -> tuple[int, Any]:
    if round_id.isdigit():
        return (0, int(round_id))
    return (1, round_id)


def _headline_summary(round_id: str, headline: Any, default: str) -> str:
    text = _text(headline)
    if not text:
        return default
    if "轮" in text and text.startswith("第"):
        return text
    return f"{_round_prefix(round_id)}{text}"


def _status_pair(
    entry: Mapping[str, Any],
    before_keys: tuple[str, ...],
    after_keys: tuple[str, ...],
) -> tuple[str, str]:
    before = ""
    for key in before_keys:
        before = _text(entry.get(key))
        if before:
            break
    if not before:
        for side in ("before", "previous", "old"):
            nested = entry.get(side)
            if isinstance(nested, Mapping):
                before = _text(
                    nested.get("status")
                    or nested.get("state")
                    or nested.get("claim_status")
                )
                if before:
                    break
    after = ""
    for key in after_keys:
        after = _text(entry.get(key))
        if after:
            break
    if not after:
        for side in ("after", "current", "new"):
            nested = entry.get(side)
            if isinstance(nested, Mapping):
                after = _text(
                    nested.get("status")
                    or nested.get("state")
                    or nested.get("claim_status")
                )
                if after:
                    break
    return before, after


def _text_list(entry: Mapping[str, Any], keys: tuple[str, ...]) -> list[str]:
    for key in keys:
        raw = entry.get(key)
        if isinstance(raw, (list, tuple)):
            result: list[str] = []
            for item in raw:
                if isinstance(item, Mapping):
                    text = _text(
                        item.get("text")
                        or item.get("note")
                        or item.get("statement")
                        or item.get("excerpt")
                    )
                else:
                    text = _text(item)
                if text:
                    result.append(text)
            return result
    return []


# ---------------------------------------------------------------------------
# Bucket model: one bucket per round, filled from per-round and top-level data


def _new_bucket(round_id: str) -> dict[str, Any]:
    return {
        "round_id": round_id,
        "record": {},
        "related": [],
        "lifecycle_events": [],
        "unresolved": [],
        "lifecycle_payloads": [],
        "table_changes": [],
        "key_result_changes": [],
        "initial_results": [],
        "new_tables": [],
        "model_events": [],
        "restored_files": [],
        "claim_payloads": [],
        "question_payloads": [],
        "question_persistence": [],
        "parameter_payloads": [],
        "narrative_payloads": [],
    }


def _new_state() -> dict[str, Any]:
    return {
        "rounds_malformed": False,
        "skipped_rounds": 0,
        "skipped_groups": 0,
        "unattributed_labels": set(),
        "lifecycle_truncated": False,
        "model_truncated": False,
        "related_truncated": False,
        "narrative_truncated": False,
        "has_round_question_persistence": False,
    }


def _match_existing_rid(context: dict[str, Any], raw: Any) -> str | None:
    rid = _text(raw)
    if not rid:
        return None
    if rid in context["buckets"]:
        return rid
    if rid.isdigit():
        for existing in context["order"]:
            if existing.isdigit() and int(existing) == int(rid):
                return existing
    return None


def _ensure_bucket(context: dict[str, Any], round_id: str) -> dict[str, Any]:
    bucket = context["buckets"].get(round_id)
    if bucket is None:
        bucket = _new_bucket(round_id)
        context["buckets"][round_id] = bucket
        context["order"].append(round_id)
    return bucket


_NARRATIVE_RECORD_KEYS = ("narrative_changes", "narrative_change")
_CLAIM_RECORD_KEYS = (
    "claims_questions",
    "claims_change",
    "claims_changes",
    "claim_status_changes",
    "claim_updates",
    "claim_changes",
)
_QUESTION_RECORD_KEYS = (
    "claims_questions",
    "question_changes",
    "questions_change",
    "question_updates",
    "questions",
)
_PARAMETER_RECORD_KEYS = (
    "parameter_changes",
    "protocol_parameter_changes",
    "protocol_changes",
)

_TOP_NARRATIVE_KEYS = ("narrative_changes",)
_TOP_CLAIM_KEYS = (
    "claims_questions",
    "claims_change",
    "claims_changes",
    "claim_status_changes",
    "claim_updates",
    "question_and_conclusion_changes",
)
_TOP_QUESTION_KEYS = (
    "claims_questions",
    "question_changes",
    "questions_change",
    "question_updates",
)
_TOP_PARAMETER_KEYS = (
    "parameter_changes",
    "protocol_parameter_changes",
    "protocol_changes",
)


def _looks_legacy_question_persistence(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return False
    if any(
        key in value
        for key in ("persistent", "changes", "opened", "resolved", "question_id")
    ):
        return False
    return any(
        key in value
        for key in (
            "question_title",
            "question_excerpt",
            "stable_since_round_id",
            "stable_through_round_id",
        )
    )


def _add_round_record(
    bucket: dict[str, Any],
    round_item: Mapping[str, Any],
    state: dict[str, Any],
) -> None:
    if not bucket["record"]:
        bucket["record"] = round_item
    lifecycle = round_item.get("result_lifecycle")
    if isinstance(lifecycle, Mapping):
        bucket["lifecycle_payloads"].append(lifecycle)
        bucket["lifecycle_events"].extend(_items(lifecycle.get("events")))
        bucket["unresolved"].extend(_items(lifecycle.get("unresolved")))
        if _count(lifecycle.get("events_omitted")) > 0:
            state["lifecycle_truncated"] = True
    for key, target in (
        ("related_result_groups", "related"),
        ("table_changes", "table_changes"),
        ("initial_results", "initial_results"),
        ("new_tables", "new_tables"),
        ("model_changes", "model_events"),
        ("restored_files", "restored_files"),
    ):
        bucket[target].extend(_items(round_item.get(key)))
    if any(
        isinstance(group, Mapping) and group.get("sources_truncated")
        for group in bucket["related"]
    ):
        state["related_truncated"] = True
    # Structured-document parse problems are exposed on the round entry rather
    # than in result_lifecycle.unresolved.
    if "structured_unresolved" in round_item:
        bucket["unresolved"].extend(_items(round_item.get("structured_unresolved")))
    for key in _NARRATIVE_RECORD_KEYS:
        if key in round_item:
            bucket["narrative_payloads"].append(round_item.get(key))
    for key in _CLAIM_RECORD_KEYS:
        if key in round_item:
            bucket["claim_payloads"].append(round_item.get(key))
    for key in _QUESTION_RECORD_KEYS:
        if key in round_item:
            bucket["question_payloads"].append(round_item.get(key))
    if "question_persistence" in round_item:
        raw_qp = round_item.get("question_persistence")
        if _looks_legacy_question_persistence(raw_qp):
            bucket["question_persistence"].append(raw_qp)
            state["has_round_question_persistence"] = True
        else:
            bucket["question_payloads"].append(raw_qp)
    for key in _PARAMETER_RECORD_KEYS:
        if key in round_item:
            bucket["parameter_payloads"].append(round_item.get(key))
    # Direct round-entry aliases produced by the structured/narrative
    # integration.  They duplicate data inside ``claims_questions`` when both
    # are present; item-level deduplication keeps one item per change, and
    # appending them after the main fields preserves the primary order.
    if "claims_added" in round_item:
        bucket["claim_payloads"].append({"added_claims": round_item.get("claims_added")})
    if "claims_removed" in round_item:
        bucket["claim_payloads"].append(
            {"removed_claims": round_item.get("claims_removed")}
        )
    if "structured_questions" in round_item:
        bucket["question_payloads"].append(
            {"persistent": round_item.get("structured_questions")}
        )
    if "parameter_added" in round_item:
        bucket["parameter_payloads"].append(
            {"added_parameters": round_item.get("parameter_added")}
        )
    if "parameter_removed" in round_item:
        bucket["parameter_payloads"].append(
            {"removed_parameters": round_item.get("parameter_removed")}
        )


def _route_round_event(
    context: dict[str, Any],
    event: Any,
    *,
    target: str,
    round_id_key: str = "round_id",
) -> bool:
    """Append one event to the bucket named by its ``round_id``."""

    if not isinstance(event, Mapping):
        return False
    raw_rid = _text(event.get(round_id_key))
    if not raw_rid:
        return False
    resolved = _match_existing_rid(context, raw_rid) or raw_rid
    bucket = _ensure_bucket(context, resolved)
    bucket[target].append(dict(event))
    return True


def _top_level_records(
    context: dict[str, Any], value: Any, *, target: str, state: dict[str, Any]
) -> None:
    """Route top-level records/containers into per-round buckets."""

    if isinstance(value, Mapping):
        # 1. Mapping keyed by round id.
        round_keyed = False
        for raw_key, sub_value in value.items():
            key_text = _text(raw_key)
            if not key_text:
                continue
            resolved = _match_existing_rid(context, key_text)
            if resolved is None and key_text.isdigit():
                resolved = key_text
            if resolved is None:
                continue
            round_keyed = True
            bucket = _ensure_bucket(context, resolved)
            if isinstance(sub_value, (list, tuple)):
                bucket[target].extend(_items(sub_value))
            else:
                bucket[target].append(sub_value)
        if round_keyed:
            return
        # 2. A single payload/record carrying round_id.
        raw_rid = _text(value.get("round_id"))
        if raw_rid:
            resolved = _match_existing_rid(context, raw_rid) or raw_rid
            _ensure_bucket(context, resolved)[target].append(dict(value))
            return
        if isinstance(value.get("rounds"), Mapping):
            _top_level_records(
                context, value["rounds"], target=target, state=state
            )
            return
        # 3. Container whose entries carry round_id.
        entries = list(_iter_records_for_target(value, target))
        if not entries:
            return
        assigned = 0
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            entry_rid = _text(entry.get("round_id"))
            if not entry_rid:
                continue
            resolved = _match_existing_rid(context, entry_rid) or entry_rid
            _ensure_bucket(context, resolved)[target].append(dict(entry))
            assigned += 1
        if assigned:
            return
    elif isinstance(value, (list, tuple)):
        entries = list(value)
        if not entries:
            return
        assigned = 0
        for entry in entries:
            if isinstance(entry, Mapping):
                entry_rid = _text(entry.get("round_id"))
                if entry_rid:
                    resolved = _match_existing_rid(context, entry_rid) or entry_rid
                    _ensure_bucket(context, resolved)[target].append(dict(entry))
                    assigned += 1
        if assigned:
            return
        # Entries may be containers whose nested candidates carry round_id.
        assigned = 0
        flattened = 0
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            for nested in _iter_records_for_target(entry, target):
                if not isinstance(nested, Mapping):
                    continue
                flattened += 1
                nested_rid = _text(nested.get("round_id"))
                if not nested_rid:
                    continue
                resolved = _match_existing_rid(context, nested_rid) or nested_rid
                _ensure_bucket(context, resolved)[target].append(dict(nested))
                assigned += 1
        if assigned:
            return
        if not flattened:
            return
    else:
        return

    # 4. Fallback: attribute to the only round when there is exactly one.
    primary = [rid for rid in context["order"][: context["primary_count"]]]
    if len(primary) == 1:
        _ensure_bucket(context, primary[0])[target].append(value)
    else:
        state["unattributed_labels"].add(target)


def _distribute_optional(
    history: Mapping[str, Any],
    context: dict[str, Any],
    *,
    keys: tuple[str, ...],
    target: str,
    state: dict[str, Any],
) -> None:
    for key in keys:
        if key not in history:
            continue
        _top_level_records(context, history[key], target=target, state=state)


def _collect_history(
    history: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    state = _new_state()
    context: dict[str, Any] = {
        "buckets": {},
        "order": [],
        "primary_count": 0,
    }
    rounds_value = history.get("rounds")
    if isinstance(rounds_value, (list, tuple)):
        for raw_round in rounds_value:
            if not isinstance(raw_round, Mapping):
                state["skipped_rounds"] += 1
                continue
            rid = _text(raw_round.get("id") or raw_round.get("round_id"))
            if not rid:
                state["skipped_rounds"] += 1
                continue
            bucket = _ensure_bucket(context, rid)
            _add_round_record(bucket, raw_round, state)
    elif rounds_value is not None:
        state["rounds_malformed"] = True
    context["primary_count"] = len(context["order"])

    # ---- top-level related results -------------------------------------
    related = history.get("related_results")
    related_groups = (
        _items(related.get("groups")) if isinstance(related, Mapping) else _items(related)
    )
    for group in related_groups:
        if not isinstance(group, Mapping):
            state["skipped_groups"] += 1
            continue
        raw_rid = _text(group.get("round_id"))
        if raw_rid:
            resolved = _match_existing_rid(context, raw_rid) or raw_rid
        elif len(context["order"]) == 1:
            resolved = context["order"][0]
        elif context["primary_count"] == 1:
            resolved = context["order"][0]
        else:
            state["skipped_groups"] += 1
            continue
        bucket = _ensure_bucket(context, resolved)
        bucket["related"].append(group)
    if isinstance(related, Mapping):
        meta = _mapping(related.get("meta"))
        if meta.get("groups_truncated") or meta.get("sources_truncated_groups"):
            state["related_truncated"] = True
    if any(
        isinstance(group, Mapping) and group.get("sources_truncated")
        for group in related_groups
    ):
        state["related_truncated"] = True

    # ---- top-level result lifecycle ------------------------------------
    top_lifecycle = history.get("result_lifecycle")
    if isinstance(top_lifecycle, Mapping):
        for event in _items(top_lifecycle.get("events")):
            _route_round_event(
                context, event, target="lifecycle_events"
            )
        for item in _items(top_lifecycle.get("unresolved")):
            _route_round_event(context, item, target="unresolved")
    elif isinstance(top_lifecycle, (list, tuple)):
        for event in top_lifecycle:
            _route_round_event(context, event, target="lifecycle_events")

    # ---- top-level model tracking --------------------------------------
    model_tracking = history.get("model_tracking")
    if isinstance(model_tracking, Mapping):
        for event in _items(model_tracking.get("events")):
            _route_round_event(context, event, target="model_events")
        if _count(model_tracking.get("events_omitted")) > 0:
            state["model_truncated"] = True
    elif isinstance(model_tracking, (list, tuple)):
        for event in model_tracking:
            _route_round_event(context, event, target="model_events")

    # ---- top-level restored files --------------------------------------
    for item in _items(history.get("restored_files")):
        if not isinstance(item, Mapping):
            continue
        raw_rid = _text(item.get("round_id"))
        if not raw_rid:
            if context["primary_count"] == 1:
                raw_rid = context["order"][0]
            else:
                continue
        resolved = _match_existing_rid(context, raw_rid) or raw_rid
        _ensure_bucket(context, resolved)["restored_files"].append(dict(item))

    # ---- top-level key result changes ----------------------------------
    for entry in _items(history.get("key_result_changes")):
        _route_round_event(context, entry, target="key_result_changes")

    # ---- top-level new tables / initial results ------------------------
    for table in _items(history.get("new_tables")):
        if not isinstance(table, Mapping):
            continue
        raw_rid = _text(table.get("round_id"))
        if raw_rid:
            resolved = _match_existing_rid(context, raw_rid) or raw_rid
            _ensure_bucket(context, resolved)["new_tables"].append(dict(table))
    for entry in _items(history.get("initial_results")):
        if not isinstance(entry, Mapping):
            continue
        raw_rid = _text(entry.get("round_id"))
        if raw_rid:
            resolved = _match_existing_rid(context, raw_rid) or raw_rid
            _ensure_bucket(context, resolved)["initial_results"].append(dict(entry))
        elif context["primary_count"]:
            _ensure_bucket(context, context["order"][0])["initial_results"].append(
                dict(entry)
            )

    # ---- optional newer fields -----------------------------------------
    _distribute_optional(
        history,
        context,
        keys=_TOP_NARRATIVE_KEYS,
        target="narrative_payloads",
        state=state,
    )
    _distribute_optional(
        history,
        context,
        keys=_TOP_CLAIM_KEYS,
        target="claim_payloads",
        state=state,
    )
    _distribute_optional(
        history,
        context,
        keys=_TOP_QUESTION_KEYS,
        target="question_payloads",
        state=state,
    )
    _distribute_optional(
        history,
        context,
        keys=_TOP_PARAMETER_KEYS,
        target="parameter_payloads",
        state=state,
    )

    # ---- legacy top-level question persistence spans -------------------
    if not state["has_round_question_persistence"]:
        for span in _items(history.get("question_persistence")):
            if not isinstance(span, Mapping):
                continue
            raw_rid = _text(span.get("stable_through_round_id"))
            if not raw_rid:
                round_ids = [_text(value) for value in _items(span.get("round_ids"))]
                round_ids = [value for value in round_ids if value]
                raw_rid = round_ids[-1] if round_ids else ""
            if not raw_rid:
                continue
            resolved = _match_existing_rid(context, raw_rid) or raw_rid
            _ensure_bucket(context, resolved)["question_persistence"].append(span)

    # Keep history order for real rounds; order rounds that only appeared in
    # top-level fields deterministically after them.
    extras = context["order"][context["primary_count"] :]
    extras.sort(key=_round_sort_key)
    context["order"] = context["order"][: context["primary_count"]] + extras
    return context, state


# ---------------------------------------------------------------------------
# Optional-payload readers (claims / questions / parameters / narrative)


def _looks_like_claim_change(entry: Mapping[str, Any]) -> bool:
    claim_id = _text(
        entry.get("claim_id") or entry.get("id") or entry.get("claim") or entry.get("key")
    )
    if not claim_id:
        return False
    if entry.get("_claim_added") or entry.get("_claim_removed"):
        return True
    return any(
        key in entry
        for key in (
            "before_status",
            "after_status",
            "status_before",
            "status_after",
            "previous_status",
            "current_status",
            "from_status",
            "to_status",
            "change",
            "change_type",
            "before",
            "after",
        )
    )


def _iter_claim_entries(payload: Any):
    if isinstance(payload, Mapping):
        default_path = _text(payload.get("path"))

        def with_path(entry: Mapping[str, Any]) -> dict[str, Any]:
            record = dict(entry)
            if default_path and not _text(record.get("path")):
                record["path"] = default_path
            return record

        yielded = False
        for key in (
            "changes",
            "claim_changes",
            "claims_changes",
            "claim_status_changes",
            "claim_updates",
        ):
            sub = payload.get(key)
            if isinstance(sub, (list, tuple)):
                yielded = True
                for item in sub:
                    if isinstance(item, Mapping):
                        yield with_path(item)
        for key, marker in (
            ("added_claims", "_claim_added"),
            ("removed_claims", "_claim_removed"),
        ):
            sub = payload.get(key)
            if isinstance(sub, (list, tuple)):
                yielded = True
                for item in sub:
                    if isinstance(item, Mapping):
                        record = with_path(item)
                        record[marker] = True
                        yield record
                    elif isinstance(item, str) and item.strip():
                        record = {
                            "claim_id": item.strip(),
                            marker: True,
                        }
                        if default_path:
                            record["path"] = default_path
                        yield record
        claims_sub = payload.get("claims")
        if isinstance(claims_sub, Mapping):
            yielded = True
            if any(
                key in claims_sub
                for key in (
                    "changes",
                    "claim_changes",
                    "claims_changes",
                    "claim_status_changes",
                    "claim_updates",
                    "added_claims",
                    "removed_claims",
                )
            ):
                yield from _iter_claim_entries(claims_sub)
            elif _looks_like_claim_change(claims_sub):
                yield with_path(claims_sub)
            else:
                for cid, value in claims_sub.items():
                    if isinstance(value, Mapping) and _looks_like_claim_change(value):
                        record = with_path(value)
                        if not _text(record.get("claim_id")):
                            record["claim_id"] = _text(cid)
                        yield record
        elif isinstance(claims_sub, (list, tuple)):
            yielded = True
            for item in claims_sub:
                if isinstance(item, Mapping) and _looks_like_claim_change(item):
                    yield with_path(item)
        if not yielded and _looks_like_claim_change(payload):
            yield payload
    elif isinstance(payload, (list, tuple)):
        for item in payload:
            if isinstance(item, Mapping):
                yield item


def _looks_like_question_entry(entry: Mapping[str, Any]) -> bool:
    question_id = _text(
        entry.get("question_id")
        or entry.get("id")
        or entry.get("key")
        or entry.get("question")
    )
    if not question_id:
        return False
    return any(
        key in entry
        for key in (
            "status_before",
            "status_after",
            "before_status",
            "after_status",
            "change",
            "change_type",
            "added_notes",
            "new_unresolved_notes",
            "unresolved_notes_added",
            "added_unresolved_notes",
        )
    )


def _iter_question_entries(payload: Any):
    if isinstance(payload, Mapping):
        yielded = False
        for key in (
            "persistent",
            "question_persistent",
            "questions_persistent",
            "question_persistence",
        ):
            sub = payload.get(key)
            if isinstance(sub, (list, tuple)):
                yielded = True
                for item in sub:
                    if isinstance(item, Mapping):
                        record = dict(item)
                        record["_persistent"] = True
                        yield record
        for key in ("changes", "question_changes", "question_updates"):
            sub = payload.get(key)
            if isinstance(sub, (list, tuple)):
                yielded = True
                for item in sub:
                    if isinstance(item, Mapping):
                        yield item
        questions_sub = payload.get("questions")
        if isinstance(questions_sub, Mapping):
            yielded = True
            if any(
                key in questions_sub
                for key in (
                    "persistent",
                    "question_persistent",
                    "questions_persistent",
                    "question_persistence",
                    "changes",
                    "question_changes",
                    "question_updates",
                )
            ):
                yield from _iter_question_entries(questions_sub)
            elif _looks_like_question_entry(questions_sub):
                yield questions_sub
            else:
                for qid, value in questions_sub.items():
                    if isinstance(value, Mapping) and _looks_like_question_entry(value):
                        record = dict(value)
                        if not _text(record.get("question_id")):
                            record["question_id"] = _text(qid)
                        yield record
        elif isinstance(questions_sub, (list, tuple)):
            yielded = True
            for item in questions_sub:
                if isinstance(item, Mapping) and _looks_like_question_entry(item):
                    yield item
        if not yielded and _looks_like_question_entry(payload):
            yield payload
    elif isinstance(payload, (list, tuple)):
        for item in payload:
            if isinstance(item, Mapping):
                yield item


def _looks_like_parameter_change(entry: Mapping[str, Any]) -> bool:
    name = _text(
        entry.get("parameter")
        or entry.get("param")
        or entry.get("field")
        or entry.get("name")
        or entry.get("key")
    )
    if not name:
        return False
    return any(
        key in entry
        for key in ("before", "after", "before_text", "after_text", "value_text")
    )


def _iter_parameter_records(payload: Any):
    if isinstance(payload, Mapping):
        yielded = False
        for key in (
            "changes",
            "parameter_changes",
            "protocol_parameter_changes",
        ):
            sub = payload.get(key)
            if isinstance(sub, (list, tuple)):
                yielded = True
                for item in sub:
                    if isinstance(item, Mapping):
                        yield "change", item
        for key, mode in (
            ("added_parameters", "added"),
            ("removed_parameters", "removed"),
        ):
            sub = payload.get(key)
            if isinstance(sub, (list, tuple)):
                yielded = True
                for item in sub:
                    if isinstance(item, str) and item.strip():
                        yield mode, {"parameter": item.strip()}
                    elif isinstance(item, Mapping):
                        yield mode, item
        if not yielded and _looks_like_parameter_change(payload):
            yield "change", payload
    elif isinstance(payload, (list, tuple)):
        for item in payload:
            if isinstance(item, Mapping):
                yield "change", item


def _iter_narrative_candidates(payload: Any):
    if isinstance(payload, Mapping):
        candidates = payload.get("candidates")
        if isinstance(candidates, (list, tuple)):
            for item in candidates:
                if isinstance(item, Mapping):
                    yield item
        elif any(key in payload for key in ("before", "after")) and any(
            key in payload
            for key in ("kind", "cues", "before_locator", "after_locator", "certainty")
        ):
            yield payload
    elif isinstance(payload, (list, tuple)):
        for item in payload:
            if isinstance(item, Mapping) and _usable_narrative_entry(item):
                yield item


def _usable_narrative_entry(value: Mapping[str, Any]) -> bool:
    return any(
        key in value
        for key in (
            "kind",
            "before",
            "after",
            "path",
            "cues",
            "before_locator",
            "after_locator",
            "before_lines",
            "after_lines",
        )
    )


def _iter_records_for_target(payload: Any, target: str):
    if target in ("claims", "claim_payloads"):
        yield from _iter_claim_entries(payload)
    elif target in ("questions", "question_payloads"):
        yield from _iter_question_entries(payload)
    elif target in ("parameters", "parameter_payloads"):
        for _mode, entry in _iter_parameter_records(payload):
            yield entry
    elif target in ("narrative", "narrative_payloads"):
        yield from _iter_narrative_candidates(payload)


# ---------------------------------------------------------------------------
# Per-round item builders


def _dedupe_mappings(items: Any, key_func) -> list[Mapping[str, Any]]:
    result: list[Mapping[str, Any]] = []
    seen: set[Any] = set()
    for raw in _items(items):
        if not isinstance(raw, Mapping):
            continue
        key = key_func(raw)
        if key in seen:
            continue
        seen.add(key)
        result.append(raw)
    return result


def _lifecycle_event_key(event: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        _text(event.get("type")),
        _text(event.get("path")),
        _text(event.get("row_key")),
        _text(event.get("field")),
        _text(event.get("column")),
        _num_key(event.get("before")),
        _num_key(event.get("after")),
        _text(event.get("locator")),
        _text(event.get("before_locator")),
        _text(event.get("target_round_id")),
        _text(event.get("source")),
        _text(event.get("numeric_value_count")),
    )


def _unresolved_key(record: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        _text(record.get("status")),
        _text(record.get("path")),
        _text(record.get("row_key")),
        _text(record.get("field")),
        _text(record.get("reason")),
        _text(record.get("detail")),
        _text(record.get("kind")),
        _text(record.get("message")),
        _text(record.get("pointer")),
        _text(record.get("index")),
        _text(record.get("side")),
    )


def _model_event_key(event: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        _text(event.get("type")),
        _text(event.get("path")),
        _text(event.get("model") or event.get("class")),
        _text(event.get("before")),
        _text(event.get("after")),
        _text(event.get("locator")),
        _text(event.get("call")),
        _text(event.get("variable")),
        _text(event.get("scope")),
    )


def _restored_key(item: Mapping[str, Any]) -> tuple[Any, ...]:
    target = _text(item.get("target_round_id"))
    if not target:
        matching = [_text(value) for value in _items(item.get("matching_round_ids"))]
        matching = [value for value in matching if value]
        target = matching[-1] if matching else ""
    return (
        _text(item.get("path")),
        _text(item.get("kind") or item.get("category")),
        target,
        _text(item.get("locator")),
        _text(item.get("sha256")),
    )


def _initial_result_key(item: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        _text(item.get("path")),
        _text(item.get("row_key")),
        _text(item.get("field")),
        _value_key(item.get("value"), item.get("value_text")),
        _text(item.get("locator")),
    )


def _new_table_key(item: Mapping[str, Any]) -> tuple[Any, ...]:
    return (_text(item.get("path")),)


def _narrative_candidate_key(candidate: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        _text(candidate.get("path")),
        _text(candidate.get("kind")),
        _text(candidate.get("before")),
        _text(candidate.get("after")),
        _text(candidate.get("before_locator")),
        _text(candidate.get("after_locator") or candidate.get("locator")),
    )


def _group_dedupe_key(group: Mapping[str, Any]) -> tuple[Any, ...]:
    group_id = _text(group.get("group_id"))
    if group_id:
        return ("id", group_id)
    paths: set[str] = set()
    for raw in _items(group.get("paths")):
        text = _text(raw)
        if text:
            paths.add(text)
    for source in _items(group.get("sources")):
        if isinstance(source, Mapping):
            text = _text(source.get("path"))
            if text:
                paths.add(text)
    return (
        "key",
        _text(group.get("round_id")),
        _text(group.get("field")),
        _num_key(group.get("before")),
        _num_key(group.get("after")),
        tuple(sorted(paths)),
    )


def _prepare_bucket(bucket: dict[str, Any]) -> None:
    """Deduplicate repeated records coming from per-round and top-level views."""

    bucket["related"] = _dedupe_mappings(bucket["related"], _group_dedupe_key)
    bucket["lifecycle_events"] = _dedupe_mappings(
        bucket["lifecycle_events"], _lifecycle_event_key
    )
    bucket["unresolved"] = _dedupe_mappings(bucket["unresolved"], _unresolved_key)
    bucket["model_events"] = _dedupe_mappings(
        bucket["model_events"], _model_event_key
    )
    bucket["restored_files"] = _dedupe_mappings(
        bucket["restored_files"], _restored_key
    )
    bucket["initial_results"] = [
        item
        for item in _dedupe_mappings(bucket["initial_results"], _initial_result_key)
        if _text(item.get("path"))
        or _text(item.get("field"))
        or item.get("value") is not None
        or _text(item.get("value_text"))
    ]
    bucket["new_tables"] = [
        item
        for item in _dedupe_mappings(bucket["new_tables"], _new_table_key)
        if _text(item.get("path"))
    ]
    bucket["table_changes"] = [
        item for item in _items(bucket["table_changes"]) if isinstance(item, Mapping)
    ]
    bucket["key_result_changes"] = [
        item
        for item in _items(bucket["key_result_changes"])
        if isinstance(item, Mapping)
    ]


# ---- baseline --------------------------------------------------------------


def _baseline_item(bucket: dict[str, Any], round_id: str) -> dict[str, Any] | None:
    initial = bucket["initial_results"]
    if not initial:
        return None
    evidence = []
    for entry in initial:
        ev = _evidence_entry(entry.get("path"), entry.get("locator"))
        if ev:
            evidence.append(ev)
    first = initial[0]
    field = _text(first.get("field")) or "数值"
    value_text = _number_text(first.get("value"), first.get("value_text"))
    example = f"{field} = {value_text}" if value_text else field
    extras = [f"如 {example}"]
    first_path = _text(first.get("path"))
    if first_path:
        extras.append(first_path)
    summary = _with_context(
        f"{_round_prefix(round_id)}基线轮，初始数值结果 {len(initial)} 项", *extras
    )
    detail = (
        f"初始数值来自本轮历史视图；共 {len(initial)} 项，"
        f"证据入口 {len(evidence)} 个。"
    )
    return _make_item(
        round_id,
        "baseline",
        summary,
        detail,
        evidence,
        candidate=False,
        boundary=_BOUNDARY_BASELINE,
    )


# ---- related groups / numeric changes --------------------------------------


def _build_group_specs(
    bucket: dict[str, Any], state: dict[str, Any]
) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for raw in bucket["related"]:
        if not isinstance(raw, Mapping):
            state["skipped_groups"] += 1
            continue
        metric = _text(raw.get("metric") or raw.get("field"))
        field = _text(raw.get("field")) or metric
        raw_before = raw.get("before")
        raw_after = raw.get("after")
        before = _finite(raw_before)
        after = _finite(raw_after)
        before_bucket = _side_state(raw_before, raw.get("before_state"))
        after_bucket = _side_state(raw_after, raw.get("after_state"))
        direction = _direction_from_states(
            before_bucket, after_bucket, before, after
        )
        paths: list[str] = []
        for value in _items(raw.get("paths")):
            text = _text(value)
            if text and text not in paths:
                paths.append(text)
        sources = [
            source
            for source in _items(raw.get("sources"))
            if isinstance(source, Mapping)
        ]
        for source in sources:
            text = _text(source.get("path"))
            if text and text not in paths:
                paths.append(text)
        valid = bool(metric) and len(paths) >= 2 and bool(direction)
        if direction in _NUMERIC_DIRECTIONS:
            valid = valid and before is not None and after is not None
        elif direction == "removed":
            valid = valid and before is not None and after_bucket == "missing"
        elif direction == "added":
            valid = valid and after is not None and before_bucket in (
                "missing",
                "non_numeric",
            )
        elif direction == "modified":
            valid = valid and before is not None and after_bucket == "non_numeric"
        if not valid:
            state["skipped_groups"] += 1
            continue
        evidence: list[dict[str, Any]] = []
        for source in sources:
            ev = _evidence_entry(
                source.get("path"), source.get("locator"), source.get("before_locator")
            )
            if ev:
                evidence.append(ev)
        if not evidence:
            evidence = [{"path": path, "locator": ""} for path in paths]
        source_count = _count(raw.get("source_count"))
        if source_count < len(evidence):
            source_count = len(evidence)
        row_keys = {
            _text(source.get("row_key"))
            for source in sources
            if _text(source.get("row_key"))
        }
        long_format = bool(raw.get("long_format")) or (
            metric.casefold() in ("value", "values") and len(row_keys) >= 2
        )
        specs.append(
            {
                "round_id": bucket["round_id"],
                "metric": metric,
                "field": field,
                "direction": direction,
                "before": before,
                "after": after,
                "before_bucket": before_bucket,
                "after_bucket": after_bucket,
                "before_text": _clean_side_text(
                    raw_before, raw.get("before_text"), numeric_value=before
                ),
                "after_text": _clean_side_text(
                    raw_after, raw.get("after_text"), numeric_value=after
                ),
                "paths": paths,
                "evidence": evidence,
                "sources": sources,
                "source_count": source_count,
                "long_format": long_format,
                "note": _text(raw.get("note")),
            }
        )
    return specs


_STATE_BUCKETS = {
    "numeric": "numeric",
    "empty": "missing",
    "missing": "missing",
    "absent": "missing",
    "non_numeric": "non_numeric",
}
_NUMERIC_DIRECTIONS = ("increased", "decreased", "unchanged")
_SUPPRESSIBLE_LIFECYCLE_EVENTS = frozenset(
    {"numeric_removed", "numeric_added", "numeric_from_empty", "indeterminate"}
)


def _state_bucket(state: Any) -> str:
    return _STATE_BUCKETS.get(_text(state).casefold(), "")


def _side_state(value: Any, state: Any) -> str:
    bucket = _state_bucket(state)
    if bucket:
        return bucket
    if _finite(value) is not None:
        return "numeric"
    if value is None:
        return "missing"
    if isinstance(value, str) and not value.strip():
        return "missing"
    return "non_numeric"


def _direction_from_states(
    before_bucket: str, after_bucket: str, before: float | None, after: float | None
) -> str:
    if before_bucket == "numeric" and after_bucket == "numeric":
        if before is None or after is None:
            return ""
        if _close(before, after):
            return "unchanged"
        return "increased" if after > before else "decreased"
    if before_bucket == "numeric" and after_bucket == "missing":
        return "removed"
    if before_bucket in ("missing", "non_numeric") and after_bucket == "numeric":
        return "added"
    if before_bucket == "numeric" and after_bucket == "non_numeric":
        return "modified"
    return ""


def _clean_side_text(value: Any, text: Any, *, numeric_value: float | None) -> str:
    text_value = _text(text)
    if numeric_value is not None:
        if text_value and text_value.casefold() not in ("none", "null"):
            return text_value
        return _number_text(numeric_value)
    if text_value.casefold() in ("none", "null"):
        return ""
    return text_value


def _table_count_phrase(path_count: int) -> str:
    word = "两" if path_count == 2 else str(path_count)
    return f"在{word}份结果表中"


def _source_record_matches(
    source: Mapping[str, Any], record: Mapping[str, Any]
) -> bool:
    """Whether a group source and a per-file change/event describe one cell."""

    path = _text(record.get("path"))
    if not path or path != _text(source.get("path")):
        return False
    field = _text(record.get("field") or record.get("metric"))
    source_fields = {
        _text(source.get("original_field")),
        _text(source.get("field")),
        _text(source.get("metric")),
    }
    source_fields.discard("")
    if field and source_fields and field not in source_fields:
        return False
    locator = _text(record.get("locator"))
    source_locator = _text(source.get("locator"))
    if locator and source_locator and locator != source_locator:
        return False
    before_locator = _text(record.get("before_locator"))
    source_before_locator = _text(source.get("before_locator"))
    if (
        before_locator
        and source_before_locator
        and before_locator != source_before_locator
    ):
        return False
    row_key = _text(record.get("row_key"))
    source_row_key = _text(source.get("row_key"))
    if row_key and source_row_key and row_key != source_row_key:
        return False
    return True


def _numeric_sides_match(
    source: Mapping[str, Any],
    record: Mapping[str, Any],
    spec: Mapping[str, Any],
    sides: tuple[tuple[str, str], ...],
) -> bool:
    for side, bucket in sides:
        if bucket != "numeric":
            continue
        record_value = _finite(record.get(side))
        if record_value is None:
            return False
        expected = _finite(source.get(side)) if source else None
        if expected is None:
            expected = spec.get(side)
        if expected is not None and not _close(record_value, expected):
            return False
    return True


def _find_group_for_numeric_change(
    specs: list[dict[str, Any]], change: Mapping[str, Any]
) -> dict[str, Any] | None:
    change_before = _finite(change.get("before"))
    change_after = _finite(change.get("after"))
    if change_before is None or change_after is None:
        return None
    field = _text(change.get("field"))
    path = _text(change.get("path"))
    for spec in specs:
        if (
            spec["before_bucket"] != "numeric"
            or spec["after_bucket"] != "numeric"
        ):
            continue
        if not _close(change_before, spec["before"]) or not _close(
            change_after, spec["after"]
        ):
            continue
        sources = spec["sources"]
        if sources:
            for source in sources:
                if _source_record_matches(
                    source, change
                ) and _numeric_sides_match(
                    source,
                    change,
                    spec,
                    (("before", "numeric"), ("after", "numeric")),
                ):
                    return spec
        elif (
            field
            and field in {spec["metric"], spec["field"]}
            and (not path or path in spec["paths"])
        ):
            return spec
    return None


def _event_state_buckets(event: Mapping[str, Any], event_type: str) -> tuple[str, str]:
    before_bucket = _state_bucket(event.get("before_state"))
    after_bucket = _state_bucket(event.get("after_state"))
    before_value = _finite(event.get("before"))
    raw_before = event.get("before")
    if not before_bucket:
        if event_type == "numeric_removed":
            before_bucket = "numeric" if before_value is not None else ""
        elif event_type == "numeric_from_empty":
            before_bucket = "missing"
        elif event_type == "numeric_added":
            if before_value is not None:
                before_bucket = "numeric"
            elif raw_before is None or (
                isinstance(raw_before, str) and not raw_before.strip()
            ):
                before_bucket = "missing"
            else:
                before_bucket = "non_numeric"
        elif event_type == "indeterminate":
            before_bucket = "numeric" if before_value is not None else ""
    if not after_bucket:
        if event_type == "numeric_removed":
            after_bucket = "missing"
        elif event_type in ("numeric_added", "numeric_from_empty"):
            after_bucket = "numeric"
        elif event_type == "indeterminate":
            after_bucket = "non_numeric"
    return before_bucket, after_bucket


def _find_group_for_lifecycle_event(
    specs: list[dict[str, Any]], event: Mapping[str, Any]
) -> dict[str, Any] | None:
    event_type = _text(event.get("type"))
    if event_type not in _SUPPRESSIBLE_LIFECYCLE_EVENTS:
        return None
    if _text(event.get("source")) in _STRUCTURAL_SOURCES:
        return None
    path = _text(event.get("path"))
    if not path:
        return None
    before_bucket, after_bucket = _event_state_buckets(event, event_type)
    if not before_bucket or not after_bucket:
        return None
    field = _text(event.get("field"))
    sides = (("before", before_bucket), ("after", after_bucket))
    for spec in specs:
        if (spec["before_bucket"], spec["after_bucket"]) != (
            before_bucket,
            after_bucket,
        ):
            continue
        sources = spec["sources"]
        if sources:
            for source in sources:
                if not _source_record_matches(source, event):
                    continue
                source_before = (
                    _state_bucket(source.get("before_state")) or spec["before_bucket"]
                )
                source_after = (
                    _state_bucket(source.get("after_state")) or spec["after_bucket"]
                )
                if (source_before, source_after) != (before_bucket, after_bucket):
                    continue
                if _numeric_sides_match(source, event, spec, sides):
                    return spec
        elif (
            field
            and field in {spec["metric"], spec["field"]}
            and path in spec["paths"]
            and _numeric_sides_match({}, event, spec, sides)
        ):
            return spec
    return None


def _register_evidence_in_group(
    spec: dict[str, Any],
    path: Any,
    locator: Any = "",
    before_locator: Any = "",
) -> None:
    path_text = _text(path)
    if path_text and path_text not in spec["paths"]:
        spec["paths"].append(path_text)
    ev = _evidence_entry(path_text, locator, before_locator)
    if ev is None:
        return
    existing = {_evidence_key(entry) for entry in spec["evidence"]}
    if _evidence_key(ev) in existing:
        return
    # A group without expanded ``sources`` uses placeholder entries with an
    # empty locator; replace the placeholder for this path instead of counting
    # the same change twice.
    for index, entry in enumerate(spec["evidence"]):
        if (
            entry["path"] == ev["path"]
            and not entry["locator"]
            and not entry.get("before_locator")
        ):
            spec["evidence"][index] = ev
            return
    spec["evidence"].append(ev)


def _register_change_in_group(
    spec: dict[str, Any], change: Mapping[str, Any]
) -> None:
    _register_evidence_in_group(
        spec,
        change.get("path"),
        change.get("locator"),
        change.get("before_locator"),
    )


def _register_event_in_group(
    spec: dict[str, Any], event: Mapping[str, Any]
) -> None:
    _register_evidence_in_group(
        spec,
        event.get("path"),
        event.get("locator"),
        event.get("before_locator"),
    )


def _group_item(spec: dict[str, Any], round_id: str) -> dict[str, Any]:
    paths: list[str] = spec["paths"]
    path_count = len(paths)
    sources_total = max(spec["source_count"], len(spec["evidence"]))
    metric = spec["metric"]
    direction = spec["direction"]
    before_text = spec["before_text"]
    after_text = spec["after_text"]
    prefix = _round_prefix(round_id)
    boundary = _BOUNDARY_GROUP
    if direction in _NUMERIC_DIRECTIONS:
        if sources_total > path_count:
            count_text = f"（{path_count} 个来源，{sources_total} 处变化）"
        else:
            count_text = f"（{path_count} 个来源）"
        summary = (
            f"{prefix}{metric} {before_text} → {after_text} 同时出现在 "
            f"{_join_paths(paths)}{count_text}"
        )
        detail = (
            f"跨文件关联候选：同一轮、同一指标 {metric} 在 {path_count} 个结果文件中"
            f"由 {before_text} 变为 {after_text}，共 {sources_total} 处变化；"
            f"涉及路径：{'、'.join(paths)}。"
        )
    else:
        location = _table_count_phrase(path_count)
        if direction == "removed":
            summary = (
                f"{prefix}{metric} {before_text or '数值'} {location}被移除/变为空值"
            )
            detail = (
                f"跨文件关联候选：同一轮、同一指标 {metric} 在 {path_count} 个结果文件中"
                f"由 {before_text or '数值'} 变为空值/缺失（状态 {spec['before_bucket']} → "
                f"{spec['after_bucket']}），共 {sources_total} 处变化；"
                f"涉及路径：{'、'.join(paths)}。"
                "数值变为空值/缺失按数据缺失处理，不等同于实验或结论被删除。"
            )
            boundary += _BOUNDARY_GROUP_REMOVED
        elif direction == "added":
            if spec["before_bucket"] == "non_numeric":
                summary = (
                    f"{prefix}{metric} {after_text or '数值'} {location}"
                    "由非数值文本变为数值"
                )
                change_text = "由非数值文本变为数值"
            else:
                summary = (
                    f"{prefix}{metric} {after_text or '数值'} {location}"
                    "新增/由空值变为数值"
                )
                change_text = "新增或由空值变为数值"
            detail = (
                f"跨文件关联候选：同一轮、同一指标 {metric} 在 {path_count} 个结果文件中"
                f"{change_text}（状态 {spec['before_bucket']} → {spec['after_bucket']}），"
                f"共 {sources_total} 处变化；涉及路径：{'、'.join(paths)}。"
                "新增数值或由空值/非数值变为数值，不代表新增实验或研究进展。"
            )
            boundary += _BOUNDARY_GROUP_ADDED
        else:  # modified: numeric -> non_numeric
            after_phrase = f"「{_short(after_text, 40)}」" if after_text else ""
            summary = (
                f"{prefix}{metric} {before_text or '数值'} {location}"
                f"变为非数值文本{after_phrase}"
            )
            detail = (
                f"跨文件关联候选：同一轮、同一指标 {metric} 在 {path_count} 个结果文件中"
                f"由 {before_text or '数值'} 变为非数值文本（状态 {spec['before_bucket']} → "
                f"{spec['after_bucket']}），共 {sources_total} 处变化；"
                f"涉及路径：{'、'.join(paths)}。"
                "数值变为非数值文本无法可靠分类，保留原文供核对，未按数值删除处理。"
            )
            boundary += _BOUNDARY_GROUP_MODIFIED
    if spec["long_format"]:
        detail += " long-format 结果表中 metric 相同但 row_key 不同，相同数值/状态也可能属于不同指标行。"
    note = spec["note"]
    if (
        note
        and "none" not in note.casefold()
        and "independent experiments" not in note.casefold()
        and "独立实验" not in note
    ):
        detail += f" {note}"
    if spec["long_format"]:
        boundary += _BOUNDARY_GROUP_LONG
    return _make_item(
        round_id,
        "related_result",
        summary,
        detail,
        spec["evidence"],
        candidate=True,
        boundary=boundary,
        paths=paths,
    )


def _collect_numeric_changes(
    bucket: dict[str, Any],
) -> list[dict[str, Any]]:
    sources: list[Mapping[str, Any]] = []
    for event in bucket["lifecycle_events"]:
        if _text(event.get("type")) == "numeric_modified":
            sources.append(event)
    sources.extend(bucket["table_changes"])
    sources.extend(bucket["key_result_changes"])
    changes: list[dict[str, Any]] = []
    full_index: dict[tuple[Any, ...], dict[str, Any]] = {}
    loose_index: dict[tuple[Any, ...], list[dict[str, Any]]] = {}

    def loose_key(change: Mapping[str, Any]) -> tuple[Any, ...]:
        return (
            _text(change.get("path")),
            _text(change.get("row_key")),
            _text(change.get("field")),
            _value_key(change.get("before"), change.get("before_text")),
            _value_key(change.get("after"), change.get("after_text")),
        )

    def merge_into(target: dict[str, Any], incoming: Mapping[str, Any]) -> None:
        for key, value in incoming.items():
            if key in ("round_id",):
                continue
            if target.get(key) in (None, "", [], {}) and value not in (None, "", [], {}):
                target[key] = value

    for raw in sources:
        if not isinstance(raw, Mapping):
            continue
        change = dict(raw)
        field = _text(change.get("field"))
        path = _text(change.get("path"))
        before_value = _value_key(change.get("before"), change.get("before_text"))
        after_value = _value_key(change.get("after"), change.get("after_text"))
        if not field and before_value == ("x", "") and after_value == ("x", ""):
            continue
        if before_value == ("x", "") and after_value == ("x", ""):
            continue
        locator = _text(change.get("locator"))
        full_key = loose_key(change) + (locator,)
        if full_key in full_index:
            merge_into(full_index[full_key], change)
            continue
        if locator:
            loose_candidates = loose_index.get(loose_key(change), [])
            empty_match = None
            for candidate in loose_candidates:
                if not _text(candidate.get("locator")):
                    empty_match = candidate
                    break
            if empty_match is not None:
                merge_into(empty_match, change)
                del full_index[loose_key(empty_match) + ("",)]
                full_index[full_key] = empty_match
                continue
        else:
            loose_candidates = loose_index.get(loose_key(change), [])
            if loose_candidates:
                merge_into(loose_candidates[0], change)
                continue
        changes.append(change)
        full_index[full_key] = change
        loose_index.setdefault(loose_key(change), []).append(change)
    return changes


def _numeric_change_item(round_id: str, change: Mapping[str, Any]) -> dict[str, Any] | None:
    field = _text(change.get("field")) or "数值"
    before_text = _number_text(change.get("before"), change.get("before_text"))
    after_text = _number_text(change.get("after"), change.get("after_text"))
    if not before_text and not after_text:
        return None
    path = _text(change.get("path"))
    row_key = _text(change.get("row_key"))
    locator = _text(change.get("locator"))
    before_locator = _text(change.get("before_locator"))
    matching = _text(change.get("matching"))
    certainty = _text(change.get("certainty"))
    candidate = matching == "row_order" or certainty == "candidate_row_order"
    summary = f"{_round_prefix(round_id)}{field} {before_text} → {after_text}"
    context = _path_context(path, row_key)
    if context:
        summary = _with_context(summary, context)
    detail = (
        f"位置 {path or '未提供路径'}（row_key={row_key or '未提供'}；"
        f"locator={locator or '未提供'}）：{field} 由 {before_text or '空'} 变为 "
        f"{after_text or '空'}；matching={matching or '未提供'}。"
    )
    note = _text(change.get("note"))
    if note:
        detail += f" {note}"
    ev = _evidence_entry(path, locator, before_locator)
    return _make_item(
        round_id,
        "numeric_modified",
        summary,
        detail,
        [ev] if ev else [],
        candidate=candidate,
        boundary=(
            _BOUNDARY_NUMERIC_ROW_ORDER if candidate else _BOUNDARY_NUMERIC
        ),
        paths=[path] if path else None,
    )


def _numeric_removed_item(round_id: str, event: Mapping[str, Any]) -> dict[str, Any]:
    field = _text(event.get("field"))
    before_text = _number_text(event.get("before"), event.get("before_text"))
    path = _text(event.get("path"))
    row_key = _text(event.get("row_key"))
    locator = _text(event.get("locator"))
    before_locator = _text(event.get("before_locator"))
    matching = _text(event.get("matching"))
    candidate = matching == "row_order" or _text(event.get("certainty")) == "candidate_row_order"
    reported = " ".join(part for part in (field, before_text) if part)
    if reported:
        phrase = f"此前报告的 {reported} 已变为空值/缺失（数据缺失，不是删除）"
    else:
        phrase = "此前报告的数值已变为空值/缺失（数据缺失，不是删除）"
    summary = f"{_round_prefix(round_id)}{phrase}"
    context = _path_context(path, row_key)
    if context:
        summary += f"；{context}"
    detail = (
        f"位置 {path or '未提供路径'}（row_key={row_key or '未提供'}；"
        f"locator={locator or '未提供'}）：此前 {field or '数值'} 为 "
        f"{before_text or '数值'}，本轮为空值或缺失标记"
        f"（before_state={_text(event.get('before_state')) or '未提供'}；"
        f"after_state={_text(event.get('after_state')) or '未提供'}）。"
    )
    note = _text(event.get("note"))
    if note:
        detail += f" {note}"
    ev = _evidence_entry(path, locator, before_locator)
    return _make_item(
        round_id,
        "numeric_removed",
        summary,
        detail,
        [ev] if ev else [],
        candidate=candidate,
        boundary=(
            _BOUNDARY_REMOVED
            + (" 按行序匹配的单元格为候选，行顺序变化时可能错配。" if candidate else "")
        ),
        paths=[path] if path else None,
    )


def _numeric_added_item(
    round_id: str, event: Mapping[str, Any], *, from_empty: bool
) -> dict[str, Any]:
    field = _text(event.get("field")) or "数值"
    after_text = _number_text(event.get("after"), event.get("after_text"))
    path = _text(event.get("path"))
    row_key = _text(event.get("row_key"))
    locator = _text(event.get("locator"))
    before_locator = _text(event.get("before_locator"))
    matching = _text(event.get("matching"))
    candidate = matching == "row_order" or _text(event.get("certainty")) == "candidate_row_order"
    if from_empty:
        summary = f"{_round_prefix(round_id)}{field} 由空值/缺失变为 {after_text or '数值'}"
    else:
        summary = f"{_round_prefix(round_id)}{field} 新增数值 {after_text or '（无数值文本）'}"
    context = _path_context(path, row_key)
    if context:
        summary = _with_context(summary, context)
    detail = (
        f"位置 {path or '未提供路径'}（row_key={row_key or '未提供'}；"
        f"locator={locator or '未提供'}）：%s = {after_text or '（无数值文本）'}；"
        "matching=%s。"
        % (field, matching or "未提供")
    )
    note = _text(event.get("note"))
    if note:
        detail += f" {note}"
    ev = _evidence_entry(path, locator, before_locator)
    return _make_item(
        round_id,
        "numeric_from_empty" if from_empty else "numeric_added",
        summary,
        detail,
        [ev] if ev else [],
        candidate=candidate,
        boundary=(
            _BOUNDARY_FROM_EMPTY if from_empty else _BOUNDARY_ADDED
        ),
        paths=[path] if path else None,
    )


# ---- structural lifecycle items --------------------------------------------


def _structural_key(kind: str, event: Mapping[str, Any]) -> tuple[str, str, str]:
    path = _text(event.get("path"))
    if kind in ("row_added", "row_deleted"):
        return (kind, path, _text(event.get("row_key")))
    if kind in ("column_added", "column_deleted"):
        return (kind, path, _text(event.get("column") or event.get("field")))
    return (kind, path)


def _structural_item(
    round_id: str, event: Mapping[str, Any], kind: str
) -> dict[str, Any] | None:
    path = _text(event.get("path"))
    locator = _text(event.get("locator"))
    before_locator = _text(event.get("before_locator"))
    row_key = _text(event.get("row_key"))
    column = _text(event.get("column") or event.get("field"))
    matching = _text(event.get("matching"))
    candidate = (
        matching == "row_order" or _text(event.get("certainty")) == "candidate_row_order"
    )
    count = _count(event.get("numeric_value_count"))
    note = _text(event.get("note"))
    parsed = event.get("parsed")
    rows_before = _count(event.get("rows_before"))
    rows_after = _count(event.get("rows_after"))
    columns_before = _count(event.get("columns_before"))
    columns_after = _count(event.get("columns_after"))
    ev = _evidence_entry(path, locator, before_locator)

    if kind == "row_deleted":
        label = row_key or locator or "（未提供 row_key）"
        extras = []
        if path:
            extras.append(path)
        if count:
            extras.append(f"随行消失 {count} 个数值")
        summary = _with_context(
            f"{_round_prefix(round_id)}删除结果行 {label}", *extras
        )
    elif kind == "row_added":
        label = row_key or locator or "（未提供 row_key）"
        extras = []
        if path:
            extras.append(path)
        if count:
            extras.append(f"新增 {count} 个数值")
        summary = _with_context(
            f"{_round_prefix(round_id)}新增结果行 {label}", *extras
        )
    elif kind == "column_deleted":
        label = column or locator or "（未提供列名）"
        extras = []
        if path:
            extras.append(path)
        if count:
            extras.append(f"随列消失 {count} 个数值")
        summary = _with_context(
            f"{_round_prefix(round_id)}删除结果列 {label}", *extras
        )
    elif kind == "column_added":
        label = column or locator or "（未提供列名）"
        extras = []
        if path:
            extras.append(path)
        if count:
            extras.append(f"新增 {count} 个数值")
        summary = _with_context(
            f"{_round_prefix(round_id)}新增结果列 {label}", *extras
        )
    elif kind == "file_deleted":
        extras = []
        if parsed is False:
            extras.append("上一轮内容无法解析，未推断行数或数值")
        else:
            if rows_before or columns_before:
                extras.append(f"上一轮 {rows_before} 行 × {columns_before} 列")
            if count:
                extras.append(f"随文件消失 {count} 个数值")
        summary = _with_context(
            f"{_round_prefix(round_id)}删除结果表文件 {path or '（未提供路径）'}",
            *extras,
        )
    elif kind == "file_added":
        extras = []
        if rows_after or columns_after:
            extras.append(f"{rows_after} 行 × {columns_after} 列")
        if parsed is False:
            extras.append("文件未能解析")
        if count:
            extras.append(f"新增 {count} 个数值")
        summary = _with_context(
            f"{_round_prefix(round_id)}新增结果表文件 {path or '（未提供路径）'}",
            *extras,
        )
    else:
        return None

    bits = []
    if path:
        bits.append(f"路径 {path}")
    if row_key:
        bits.append(f"row_key={row_key}")
    if column:
        bits.append(f"column={column}")
    if locator:
        bits.append(f"locator={locator}")
    if before_locator:
        bits.append(f"before_locator={before_locator}")
    if count:
        bits.append(f"数值数量 {count}")
    detail = "；".join(bits)
    if note:
        detail = f"{detail}。{note}" if detail else note
    if not detail:
        detail = "结构性结果变化。"
    deleting = kind in ("row_deleted", "column_deleted", "file_deleted")
    boundary = _BOUNDARY_STRUCT_DELETE if deleting else _BOUNDARY_STRUCT_ADD
    if candidate:
        boundary += _BOUNDARY_ROW_ORDER
    return _make_item(
        round_id,
        kind,
        summary,
        detail,
        [ev] if ev else [],
        candidate=candidate,
        boundary=boundary,
        paths=[path] if path else None,
    )


def _lifecycle_items(
    bucket: dict[str, Any],
    round_id: str,
    *,
    events: Any = None,
) -> tuple[list[dict[str, Any]], set[tuple[str, str, str]]]:
    if events is None:
        events = bucket["lifecycle_events"]
    else:
        events = [event for event in events if isinstance(event, Mapping)]
    struct_keys = {
        _structural_key(_text(event.get("type")), event)
        for event in events
        if _text(event.get("type")) in _STRUCTURAL_TYPES
    }
    items: list[dict[str, Any]] = []
    emitted_struct: set[tuple[str, str, str]] = set()
    indeterminate_keys: set[tuple[str, str, str]] = set()

    def add_structural(event: Mapping[str, Any], kind: str) -> None:
        key = _structural_key(kind, event)
        if key in emitted_struct:
            return
        emitted_struct.add(key)
        item = _structural_item(round_id, event, kind)
        if item is not None:
            items.append(item)

    for event in events:
        event_type = _text(event.get("type"))
        if not event_type or event_type == "numeric_modified":
            continue
        path = _text(event.get("path"))
        field = _text(event.get("field"))
        before_text = _text(event.get("before_text")) or _number_text(event.get("before"))
        after_text = _text(event.get("after_text")) or _number_text(event.get("after"))
        note = _text(event.get("note"))
        source = _text(event.get("source"))
        if event_type == "numeric_removed":
            if not (path or field or before_text or note):
                continue
            if source in _STRUCTURAL_SOURCES:
                key = _structural_key(source, event)
                if key in struct_keys:
                    continue
                add_structural(event, source)
            else:
                items.append(_numeric_removed_item(round_id, event))
        elif event_type == "numeric_added":
            if not (path or field or after_text or note):
                continue
            if source in _STRUCTURAL_SOURCES:
                key = _structural_key(source, event)
                if key in struct_keys:
                    continue
                add_structural(event, source)
            else:
                items.append(
                    _numeric_added_item(round_id, event, from_empty=False)
                )
        elif event_type == "numeric_from_empty":
            if not (path or field or after_text or note):
                continue
            items.append(_numeric_added_item(round_id, event, from_empty=True))
        elif event_type in _STRUCTURAL_TYPES:
            if not path:
                continue
            add_structural(event, event_type)
        elif event_type == "historical_result_restored":
            if not (path and (field or after_text or before_text)):
                continue
            items.append(_historical_item(round_id, event))
        elif event_type == "indeterminate":
            if not (path or field or before_text or after_text or note):
                continue
            items.append(_indeterminate_item(round_id, event))
            indeterminate_keys.add(
                (
                    _text(event.get("path")),
                    _text(event.get("row_key")),
                    _text(event.get("field")),
                )
            )
    return items, indeterminate_keys


def _historical_item(round_id: str, event: Mapping[str, Any]) -> dict[str, Any]:
    field = _text(event.get("field")) or "数值"
    target = _text(event.get("target_round_id"))
    after_text = _number_text(event.get("after"), event.get("after_text"))
    before_text = _number_text(event.get("before"), event.get("before_text"))
    path = _text(event.get("path"))
    row_key = _text(event.get("row_key"))
    locator = _text(event.get("locator"))
    before_locator = _text(event.get("before_locator"))
    target_locator = _text(event.get("target_locator"))
    matching = _text(event.get("matching"))
    value_part = after_text or "原值"
    if target:
        base = f"{_round_prefix(round_id)}{field} 回到第 {target} 轮的 {value_part}"
    else:
        base = f"{_round_prefix(round_id)}{field} 回到更早轮次的 {value_part}"
    extras = ["历史结果恢复候选"]
    context = _path_context(path, row_key)
    if context:
        extras.append(context)
    summary = _with_context(base, *extras)
    detail = (
        f"此前 {before_text or '未提供'} → 本轮 {after_text or '未提供'}；"
        f"target_round_id={target or '未提供'}；target_locator={target_locator or '未提供'}；"
        f"matching={matching or '未提供'}。"
    )
    note = _text(event.get("note"))
    if note:
        detail += f" {note}"
    ev = _evidence_entry(path, locator, before_locator)
    return _make_item(
        round_id,
        "historical_result_restored",
        summary,
        detail,
        [ev] if ev else [],
        candidate=True,
        boundary=_BOUNDARY_RESTORE,
        paths=[path] if path else None,
    )


def _indeterminate_item(round_id: str, event: Mapping[str, Any]) -> dict[str, Any]:
    field = _text(event.get("field")) or "字段"
    before_text = _text(event.get("before_text")) or _number_text(event.get("before"))
    after_text = _text(event.get("after_text")) or _number_text(event.get("after"))
    path = _text(event.get("path"))
    row_key = _text(event.get("row_key"))
    locator = _text(event.get("locator"))
    before_locator = _text(event.get("before_locator"))
    if before_text or after_text:
        base = (
            f"{_round_prefix(round_id)}无法判断 {field} 的变化："
            f"此前为「{before_text or '空'}」，本轮为「{after_text or '空'}」"
        )
    else:
        base = f"{_round_prefix(round_id)}无法判断 {field} 的变化"
    context = _path_context(path, row_key)
    if context:
        base = _with_context(base, context)
    detail = (
        f"原文保留：此前为「{before_text}」，本轮为「{after_text}」；"
        f"before_state={_text(event.get('before_state')) or '未提供'}；"
        f"after_state={_text(event.get('after_state')) or '未提供'}；"
        f"reason={_text(event.get('reason')) or '未提供'}。"
    )
    note = _text(event.get("note"))
    if note:
        detail += f" {note}"
    ev = _evidence_entry(path, locator, before_locator)
    return _make_item(
        round_id,
        "indeterminate",
        base,
        detail,
        [ev] if ev else [],
        candidate=True,
        boundary=_BOUNDARY_INDETERMINATE,
        paths=[path] if path else None,
    )


def _uncertainty_items(
    bucket: dict[str, Any],
    round_id: str,
    indeterminate_keys: set[tuple[str, str, str]],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    covered_paths: set[str] = set()
    for record in bucket["unresolved"]:
        if not isinstance(record, Mapping):
            continue
        key = _unresolved_key(record)
        if key in seen:
            continue
        seen.add(key)
        status = _text(record.get("status"))
        kind = _text(record.get("kind"))
        reason = _text(record.get("reason") or kind)
        detail_text = _text(
            record.get("detail") or record.get("message") or record.get("error")
        )
        path = _text(record.get("path"))
        row_key = _text(record.get("row_key"))
        field = _text(record.get("field"))
        locator = _text(record.get("locator"))
        scope = _text(record.get("scope"))
        if status == "indeterminate":
            event_key = (path, row_key, field)
            if event_key in indeterminate_keys:
                continue
            base = f"{_round_prefix(round_id)}无法判断变化"
            if path:
                base = f"{_round_prefix(round_id)}无法判断 {path} 的变化"
            if detail_text:
                base = _with_context(base, _short(detail_text, 140))
            ev = _evidence_entry(path, locator)
            items.append(
                _make_item(
                    round_id,
                    "indeterminate",
                    base,
                    detail_text or f"reason={reason or '未提供'}",
                    [ev] if ev else [],
                    candidate=True,
                    boundary=_BOUNDARY_INDETERMINATE,
                    paths=[path] if path else None,
                )
            )
            if path:
                covered_paths.add(path)
            continue
        if status == "parse_error" and reason == "numeric_to_non_numeric":
            if (path, row_key, field) in indeterminate_keys:
                continue
        labels = {
            "parse_error": "解析失败",
            "material_unavailable": "材料不可用",
            "comparison_incomplete": "比较未完成",
            "file_deleted_unparsed": "文件删除但内容无法解析",
        }
        if status:
            label = labels.get(status, status)
        elif "parse" in kind.casefold():
            label = "解析失败"
        elif "missing" in kind.casefold():
            label = "记录不完整"
        elif "duplicate" in kind.casefold():
            label = "记录重复"
        else:
            label = "信息不完整"
        if status == "material_unavailable" and (scope == "round" or not path):
            base = f"{_round_prefix(round_id)}本轮材料/历史视图不可用，无法判断变化"
        elif path:
            base = f"{_round_prefix(round_id)}{path} {label}，无法判断变化"
        else:
            base = f"{_round_prefix(round_id)}本轮{label}，无法判断变化"
        if detail_text:
            base = _with_context(base, _short(detail_text, 140))
        ev = _evidence_entry(path, locator)
        detail = detail_text or f"status={status or '未提供'}；reason={reason or '未提供'}。"
        if reason and detail_text:
            detail += f"（reason={reason}）"
        location_bits = []
        for location_key in ("pointer", "line", "column", "side"):
            location_value = record.get(location_key)
            if location_value not in (None, ""):
                location_bits.append(f"{location_key}={location_value}")
        if location_bits:
            detail += "；" + "；".join(location_bits)
        items.append(
            _make_item(
                round_id,
                "uncertainty",
                base,
                detail,
                [ev] if ev else [],
                candidate=True,
                boundary=_BOUNDARY_UNCERTAINTY,
                paths=[path] if path else None,
            )
        )
        if path:
            covered_paths.add(path)
    # ``result_lifecycle.tables`` carries per-table statuses as well.  When a
    # table is in a problem status and no unresolved record already covered it,
    # surface the table-level limitation so it is not read as a clean compare.
    lifecycle = bucket["lifecycle_payloads"][0] if bucket["lifecycle_payloads"] else {}
    table_labels = {
        "parse_error": "解析失败",
        "material_unavailable": "材料不可用",
        "file_deleted_unparsed": "文件删除但内容无法解析",
        "comparison_incomplete": "比较未完成",
        "header_changed": "表头变化，比较未完成",
    }
    for table in _items(lifecycle.get("tables") if isinstance(lifecycle, Mapping) else None):
        if not isinstance(table, Mapping):
            continue
        table_status = _text(table.get("status"))
        table_path = _text(table.get("path"))
        if not table_path or table_status not in table_labels:
            continue
        if table_path in covered_paths:
            continue
        label = table_labels[table_status]
        reason = _text(table.get("reason") or table.get("error"))
        base = f"{_round_prefix(round_id)}{table_path} {label}，无法判断变化"
        detail = reason or f"result_lifecycle.tables 中该表状态为 {table_status}。"
        ev = _evidence_entry(table_path, "")
        items.append(
            _make_item(
                round_id,
                "uncertainty",
                base,
                detail,
                [ev] if ev else [],
                candidate=True,
                boundary=_BOUNDARY_UNCERTAINTY,
                paths=[table_path],
            )
        )
        covered_paths.add(table_path)
    # A lifecycle status that says comparison did not happen, without any
    # unresolved record, should still not read as "no change".
    lifecycle_status = _text(lifecycle.get("status"))
    if lifecycle_status in (
        "view_unavailable",
        "previous_view_unavailable",
        "not_compared",
        "partial",
    ) and not items and not bucket["lifecycle_events"]:
        label_map = {
            "view_unavailable": "本轮历史视图不可用",
            "previous_view_unavailable": "上一轮历史视图不可用",
            "not_compared": "结果表未完成比较",
            "partial": "结果比较不完整",
        }
        base = (
            f"{_round_prefix(round_id)}{label_map[lifecycle_status]}，无法判断数值变化"
        )
        items.append(
            _make_item(
                round_id,
                "uncertainty",
                base,
                f"result_lifecycle.status={lifecycle_status}；输入未提供可展开的事件。",
                [],
                candidate=True,
                boundary=_BOUNDARY_UNCERTAINTY,
            )
        )
    return items


# ---- optional result tables -------------------------------------------------


def _new_table_items(
    bucket: dict[str, Any],
    round_id: str,
    existing_file_added_paths: set[str],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for table in bucket["new_tables"]:
        path = _text(table.get("path"))
        if not path or path in existing_file_added_paths:
            continue
        rows = _count(table.get("rows"))
        columns = _count(table.get("columns"))
        numeric_count = _count(table.get("numeric_value_count"))
        extras = []
        if rows or columns:
            extras.append(f"{rows} 行 × {columns} 列")
        if numeric_count:
            extras.append(f"{numeric_count} 个数值")
        summary = _with_context(
            f"{_round_prefix(round_id)}新增结果表 {path}", *extras
        )
        evidence: list[dict[str, Any]] = []
        for value in _items(table.get("initial_values")):
            if not isinstance(value, Mapping):
                continue
            ev = _evidence_entry(path, value.get("locator"))
            if ev:
                evidence.append(ev)
            if len(evidence) >= 8:
                break
        detail = _text(table.get("summary")) or f"新增结果表 {path}。"
        if table.get("parse_error"):
            detail += f" 解析错误：{_text(table.get('parse_error'))}"
        items.append(
            _make_item(
                round_id,
                "file_added",
                summary,
                detail,
                evidence,
                candidate=False,
                boundary=_BOUNDARY_STRUCT_ADD,
                paths=[path],
            )
        )
    return items


# ---- model / restored files ------------------------------------------------


def _model_item(
    round_id: str, event: Mapping[str, Any], event_type: str
) -> dict[str, Any] | None:
    path = _text(event.get("path"))
    locator = _text(event.get("locator"))
    model = _text(
        event.get("model")
        or event.get("class")
        or event.get("after")
        or event.get("before")
    )
    before = _text(
        event.get("before_text") or event.get("before") or event.get("previous_model")
    )
    after = _text(event.get("after_text") or event.get("after") or event.get("model"))
    call = _text(event.get("call") or event.get("method"))
    if event_type == "model_replaced":
        phrase = f"模型由 {before or '上一模型'} 替换为 {after or model or '新模型'}"
    elif event_type == "model_definition_changed":
        params = [
            item for item in _items(event.get("changed_params")) if isinstance(item, Mapping)
        ]
        if params:
            first = params[0]
            param_name = _text(
                first.get("parameter") or first.get("name") or first.get("key")
            ) or "参数"
            p_before = _number_text(first.get("before"), first.get("before_text"))
            p_after = _number_text(first.get("after"), first.get("after_text"))
            phrase = (
                f"模型 {model or '（未命名）'} 定义参数 {param_name} "
                f"{p_before or '—'} → {p_after or '—'}"
            )
            if len(params) > 1:
                phrase += f" 等 {len(params)} 项参数"
        else:
            phrase = (
                f"模型 {model or '（未命名）'} 定义参数 "
                f"{before or '—'} → {after or '—'}"
            )
    elif event_type == "model_call_changed":
        phrase = (
            f"模型调用{f'（{call}）' if call else ''}由 {before or '上一模型'} "
            f"变为 {after or '新模型'}"
        )
    elif event_type == "model_added":
        phrase = f"新增模型定义 {model or after or '（未命名）'}"
    elif event_type == "model_removed":
        phrase = f"模型定义 {model or before or '（未命名）'} 在本轮不再出现"
    elif event_type == "model_call_added":
        phrase = (
            f"新增模型调用{f'（{call}）' if call else ''}："
            f"{after or model or '（未命名）'}"
        )
    elif event_type == "model_call_removed":
        phrase = (
            f"模型调用{f'（{call}）' if call else ''}不再出现："
            f"{before or model or '（未命名）'}"
        )
    else:
        return None
    context = _path_context(path, "")
    extras = ["Python AST 静态分析，不证明执行"]
    if context:
        extras.append(context)
    summary = _with_context(f"{_round_prefix(round_id)}{phrase}", *extras)
    detail_bits = []
    if path:
        detail_bits.append(f"路径 {path}")
    if locator:
        detail_bits.append(f"locator={locator}")
    if model:
        detail_bits.append(f"model={model}")
    if before or after:
        detail_bits.append(f"before={before or '未提供'}；after={after or '未提供'}")
    params = _items(event.get("changed_params"))
    if params:
        detail_bits.append(f"changed_params={len(params)} 项")
    detail = "；".join(detail_bits)
    note = _text(event.get("note"))
    if note:
        detail = f"{detail}。{note}" if detail else note
    ev = _evidence_entry(path, locator)
    return _make_item(
        round_id,
        event_type,
        summary,
        detail or "模型静态分析事件。",
        [ev] if ev else [],
        candidate=True,
        boundary=_BOUNDARY_MODEL,
        paths=[path] if path else None,
    )


def _model_items(bucket: dict[str, Any], round_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for event in bucket["model_events"]:
        event_type = _text(event.get("type"))
        if event_type not in _MODEL_EVENT_TYPES:
            continue
        if not (
            _text(event.get("path"))
            or _text(event.get("model") or event.get("class"))
            or _text(event.get("before") or event.get("after"))
        ):
            continue
        item = _model_item(round_id, event, event_type)
        if item is not None:
            items.append(item)
    return items


def _restored_item(round_id: str, raw: Mapping[str, Any]) -> dict[str, Any] | None:
    path = _text(raw.get("path"))
    if not path:
        return None
    kind_value = _text(raw.get("kind") or raw.get("category"))
    if kind_value not in ("code", "protocol"):
        return None
    target = _text(raw.get("target_round_id"))
    if not target:
        matching = [_text(value) for value in _items(raw.get("matching_round_ids"))]
        matching = [value for value in matching if value]
        target = matching[-1] if matching else ""
    locator = _text(raw.get("locator"))
    target_phrase = (
        f"第 {target} 轮的版本" if target else "更早轮次的版本"
    )
    if kind_value == "code":
        kind = "restored_code"
        base = f"{_round_prefix(round_id)}代码/配置文件 {path} 恢复到{target_phrase}"
        boundary = _BOUNDARY_RESTORED_FILE
    else:
        kind = "restored_protocol"
        base = f"{_round_prefix(round_id)}方案文件 {path} 恢复到{target_phrase}"
        boundary = _BOUNDARY_RESTORED_FILE
    summary = _with_context(
        base, "字节级一致", "文件恢复候选，不等于执行、结论或方案语义恢复"
    )
    detail = (
        f"文件 {path} 与{target_phrase}字节级一致，且不同于上一轮；"
        f"locator={locator or '未提供'}；"
        f"target_round_id={target or '未提供'}。"
    )
    note = _text(raw.get("note"))
    if note:
        detail += f" {note}"
    ev = _evidence_entry(path, locator)
    return _make_item(
        round_id,
        kind,
        summary,
        detail,
        [ev] if ev else [],
        candidate=True,
        boundary=boundary,
        paths=[path],
    )


def _restored_items(bucket: dict[str, Any], round_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for raw in bucket["restored_files"]:
        item = _restored_item(round_id, raw)
        if item is not None:
            items.append(item)
    return items


# ---- parameter changes ------------------------------------------------------


def _parameter_items(bucket: dict[str, Any], round_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for payload in bucket["parameter_payloads"]:
        fallback_path = _text(payload.get("path")) if isinstance(payload, Mapping) else ""
        fallback_locator = (
            _text(payload.get("locator") or payload.get("after_locator"))
            if isinstance(payload, Mapping)
            else ""
        )
        for mode, entry in _iter_parameter_records(payload):
            if not isinstance(entry, Mapping):
                continue
            name = _text(
                entry.get("parameter")
                or entry.get("param")
                or entry.get("field")
                or entry.get("name")
                or entry.get("key")
            )
            before = entry.get("before")
            after = entry.get("after")
            before_text = _number_text(before, entry.get("before_text"))
            after_text = _number_text(
                after, entry.get("after_text") or entry.get("value_text")
            )
            if not name and not before_text and not after_text:
                continue
            path = _text(entry.get("path")) or fallback_path
            locator = (
                _text(
                    entry.get("locator")
                    or entry.get("after_locator")
                    or entry.get("pointer")
                )
                or fallback_locator
            )
            before_locator = _text(
                entry.get("before_locator")
                or entry.get("previous_locator")
                or entry.get("before_pointer")
            )
            if mode == "added":
                base = f"protocol {name or '参数'} 新增参数"
                if after_text:
                    base += f" {after_text}"
            elif mode == "removed":
                base = f"protocol {name or '参数'} 移除参数"
                prior = _number_text(
                    entry.get("before"), entry.get("before_text")
                )
                if prior:
                    base += f"（此前 {prior}）"
            else:
                if not before_text and not after_text:
                    continue
                base = (
                    f"protocol {name or '参数'} "
                    f"{before_text or '—'} → {after_text or '—'}"
                )
            key = (
                mode,
                name,
                before_text,
                after_text,
                path,
                locator,
                before_locator,
            )
            if key in seen:
                continue
            seen.add(key)
            summary = f"{_round_prefix(round_id)}{base}"
            if path:
                summary = _with_context(summary, _path_context(path, ""))
            detail = (
                f"参数 {name or '未提供'}：此前 {before_text or '未提供'} → "
                f"本轮 {after_text or '未提供'}；路径 {path or '未提供'}；"
                f"locator={locator or '未提供'}。"
            )
            note = _text(entry.get("note"))
            if note:
                detail += f" {note}"
            ev = _evidence_entry(path, locator, before_locator)
            candidate = bool(entry.get("candidate")) or (
                _text(entry.get("certainty")) == "candidate"
            )
            items.append(
                _make_item(
                    round_id,
                    "protocol_parameter",
                    summary,
                    detail,
                    [ev] if ev else [],
                    candidate=candidate,
                    boundary=_BOUNDARY_PARAMETER,
                    paths=[path] if path else None,
                )
            )
    return items


# ---- claims and questions ---------------------------------------------------


def _claim_state_deltas(
    before_state: Mapping[str, Any] | None, after_state: Mapping[str, Any] | None
) -> list[str]:
    before_state = before_state if isinstance(before_state, Mapping) else {}
    after_state = after_state if isinstance(after_state, Mapping) else {}
    parts: list[str] = []
    for key in ("status", "evidence", "disposition", "scope", "maturity"):
        before = _text(before_state.get(key))
        after = _text(after_state.get(key))
        if before != after and (before or after):
            parts.append(f"{key}: {before or '—'} → {after or '—'}")
    return parts


def _normalize_claim_entry(
    entry: Mapping[str, Any], fallback_path: str = ""
) -> dict[str, Any] | None:
    claim_id = _text(
        entry.get("claim_id") or entry.get("id") or entry.get("claim") or entry.get("key")
    )
    if not claim_id:
        return None
    if entry.get("_claim_added"):
        mode = "added"
    elif entry.get("_claim_removed"):
        mode = "removed"
    else:
        mode = "change"
    before_status, after_status = _status_pair(
        entry,
        (
            "before_status",
            "status_before",
            "previous_status",
            "from_status",
            "old_status",
        ),
        (
            "after_status",
            "status_after",
            "current_status",
            "to_status",
            "new_status",
        ),
    )
    change = _text(entry.get("change") or entry.get("change_type") or "")
    before_state = entry.get("before") if isinstance(entry.get("before"), Mapping) else None
    after_state = entry.get("after") if isinstance(entry.get("after"), Mapping) else None
    before_statement = _text(entry.get("before_statement")) or (
        _text(before_state.get("statement")) if before_state else ""
    )
    after_statement = _text(entry.get("after_statement")) or (
        _text(after_state.get("statement")) if after_state else ""
    )
    deltas = _claim_state_deltas(before_state, after_state)
    if mode == "change" and not (
        before_status
        or after_status
        or change
        or deltas
        or before_statement
        or after_statement
    ):
        return None

    status_changed = bool(
        before_status and after_status and before_status != after_status
    )
    statement_changed = change in (
        "statement_changed",
        "status_and_statement_changed",
    ) or bool(
        before_statement and after_statement and before_statement != after_statement
    )
    if mode == "added":
        base = f"claim {claim_id} 新增"
        if after_status:
            base += f"（status {after_status}）"
    elif mode == "removed":
        base = f"claim {claim_id} 移除"
        if before_status:
            base += f"（此前 status {before_status}）"
    elif status_changed:
        base = f"claim {claim_id} status {before_status} → {after_status}"
        if change == "status_and_statement_changed" or statement_changed:
            base += "，表述同时发生变化"
    elif statement_changed:
        base = f"claim {claim_id} 表述发生变化"
        if before_status or after_status:
            base += f"（status {after_status or before_status}）"
    elif change in ("status_changed",) and (before_status or after_status):
        base = (
            f"claim {claim_id} status {before_status or '—'} → "
            f"{after_status or '—'}"
        )
    elif change and change not in (
        "status_changed",
        "statement_changed",
        "status_and_statement_changed",
    ):
        base = f"claim {claim_id} {change}"
        context_bits: list[str] = []
        if before_status and after_status:
            context_bits.append(f"status {before_status} → {after_status}")
        elif after_status:
            context_bits.append(f"status {after_status}")
        elif before_status:
            context_bits.append(f"此前 status {before_status}")
        context_bits.extend(deltas[:2])
        if context_bits:
            base += f"（{'；'.join(context_bits)}）"
    elif before_status or after_status:
        base = (
            f"claim {claim_id} status {before_status or '—'} → "
            f"{after_status or '—'}"
        )
    else:
        base = f"claim {claim_id} 发生变化"
        if change:
            base += f"（{change}）"

    path = _text(entry.get("path")) or fallback_path
    locator = _text(entry.get("locator") or entry.get("after_locator"))
    before_locator = _text(
        entry.get("previous_locator") or entry.get("before_locator")
    )
    return {
        "base": base,
        "detail": (
            f"声明 {claim_id}：此前 status {before_status or '未提供'} → "
            f"本轮 {after_status or '未提供'}；change={change or '未提供'}；"
            f"此前表述：{_long(before_statement, 160) or '未提供'}；"
            f"本轮表述：{_long(after_statement, 160) or '未提供'}；"
            f"路径 {path or '未提供'}；locator={locator or '未提供'}。"
            + (f" {_text(entry.get('note'))}" if _text(entry.get("note")) else "")
        ),
        "claim_id": claim_id,
        "mode": mode,
        "change": change,
        "before_status": before_status,
        "after_status": after_status,
        "before_statement": before_statement,
        "after_statement": after_statement,
        "path": path,
        "locator": locator,
        "before_locator": before_locator,
        "candidate": bool(entry.get("candidate")),
        "key": (
            claim_id,
            mode,
            before_status,
            after_status,
            change,
            before_statement,
            after_statement,
            path,
            locator,
        ),
    }


def _claim_items(bucket: dict[str, Any], round_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for payload in bucket["claim_payloads"]:
        payload_path = _text(payload.get("path")) if isinstance(payload, Mapping) else ""
        for entry in _iter_claim_entries(payload):
            if not isinstance(entry, Mapping):
                continue
            record = _normalize_claim_entry(entry, payload_path)
            if record is None:
                continue
            if record["key"] in seen:
                continue
            seen.add(record["key"])
            summary = f"{_round_prefix(round_id)}{record['base']}"
            ev = _evidence_entry(
                record["path"], record["locator"], record["before_locator"]
            )
            items.append(
                _make_item(
                    round_id,
                    "claim_change",
                    summary,
                    record["detail"],
                    [ev] if ev else [],
                    candidate=record["candidate"],
                    boundary=_BOUNDARY_CLAIM,
                    paths=[record["path"]] if record["path"] else None,
                )
            )
    return items


def _normalize_question_entry(
    entry: Mapping[str, Any], persistent_hint: bool = False
) -> dict[str, Any] | None:
    question_id = _text(
        entry.get("question_id")
        or entry.get("id")
        or entry.get("key")
        or entry.get("question")
    )
    if not question_id:
        return None
    persistent = (
        persistent_hint
        or bool(entry.get("_persistent"))
        or any(
            key in entry
            for key in (
                "added_notes",
                "new_unresolved_notes",
                "unresolved_notes_added",
                "added_unresolved_notes",
                "note_count_before",
                "note_count_after",
            )
        )
    )
    before_status, after_status = _status_pair(
        entry,
        ("status_before", "before_status", "previous_status", "from_status"),
        ("status_after", "after_status", "current_status", "to_status"),
    )
    change = _text(entry.get("change") or entry.get("change_type") or "")
    notes = _text_list(
        entry,
        (
            "added_notes",
            "new_unresolved_notes",
            "unresolved_notes_added",
            "added_unresolved_notes",
        ),
    )
    if not persistent and not change and not (before_status or after_status):
        return None
    if persistent:
        status_word = after_status or before_status or "open"
        if before_status and after_status and before_status != after_status:
            base = (
                f"question {question_id} status {before_status} → {after_status} "
                "且有新增未解决 note"
            )
        elif notes:
            base = (
                f"question {question_id} 持续 {status_word} 且有新增未解决 note"
            )
        else:
            base = f"question {question_id} 持续 {status_word}"
    else:
        if change == "added" or (not before_status and after_status):
            base = f"question {question_id} 新增"
            if after_status:
                base += f"（status {after_status}）"
        elif change == "removed" or (before_status and not after_status):
            base = f"question {question_id} 移除"
            if before_status:
                base += f"（此前 status {before_status}）"
        elif before_status or after_status:
            base = (
                f"question {question_id} status {before_status or '—'} → "
                f"{after_status or '—'}"
            )
        else:
            base = f"question {question_id} {change or '发生变化'}"

    path = _text(entry.get("path"))
    locator = _text(
        entry.get("locator")
        or entry.get("after_locator")
        or entry.get("pointer")
    )
    before_locator = _text(
        entry.get("previous_locator") or entry.get("before_locator")
    )
    note_text = _text(entry.get("note"))
    detail_bits = [
        f"问题 {question_id}",
        f"此前 status {before_status or '未提供'} → 本轮 {after_status or '未提供'}",
        f"新增未解决 note {len(notes)} 条",
    ]
    if notes:
        detail_bits.append("note 摘录：" + "；".join(f"「{_short(n, 80)}」" for n in notes[:3]))
    detail_bits.append(f"路径 {path or '未提供'}")
    detail_bits.append(f"locator={locator or '未提供'}")
    if note_text:
        detail_bits.append(note_text)
    return {
        "base": base,
        "detail": "；".join(detail_bits) + "。",
        "persistent": persistent,
        "key": (
            question_id,
            persistent,
            before_status,
            after_status,
            change,
            tuple(notes),
            path,
            locator,
        ),
        "path": path,
        "locator": locator,
        "before_locator": before_locator,
        "candidate": bool(entry.get("candidate")),
    }


def _question_items(bucket: dict[str, Any], round_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for payload in bucket["question_payloads"]:
        for entry in _iter_question_entries(payload):
            if not isinstance(entry, Mapping):
                continue
            persistent_hint = bool(entry.get("_persistent"))
            record = _normalize_question_entry(entry, persistent_hint)
            if record is None:
                continue
            if record["key"] in seen:
                continue
            seen.add(record["key"])
            summary = f"{_round_prefix(round_id)}{record['base']}"
            ev = _evidence_entry(
                record["path"], record["locator"], record["before_locator"]
            )
            items.append(
                _make_item(
                    round_id,
                    "question_persistent" if record["persistent"] else "question_change",
                    summary,
                    record["detail"],
                    [ev] if ev else [],
                    candidate=record["candidate"],
                    boundary=_BOUNDARY_QUESTION,
                    paths=[record["path"]] if record["path"] else None,
                )
            )
    if items:
        return items
    # Legacy per-round question_persistence (v0.0.16 field).
    for raw in bucket["question_persistence"]:
        if not isinstance(raw, Mapping):
            continue
        title = _text(raw.get("question_title"))
        excerpt = _text(raw.get("question_excerpt"))
        label = _short(title or excerpt, 80)
        since = _text(raw.get("stable_since_round_id"))
        stable_count = _count(raw.get("stable_round_count"))
        if not label and not since and not raw.get("evidence"):
            continue
        base = f"{_round_prefix(round_id)}研究问题/假设「{label or '未命名'}」"
        if since:
            base += f"自第 {since} 轮起保持稳定"
        else:
            base += "保持稳定"
        base = _with_context(base, "期间方法/结果变化", "文字持续候选")
        evidence: list[dict[str, Any]] = []
        for item in _items(raw.get("evidence")):
            if not isinstance(item, Mapping):
                continue
            ev = _evidence_entry(item.get("path"), item.get("locator"))
            if ev:
                evidence.append(ev)
        path = _text(raw.get("question_path"))
        locator = _text(raw.get("question_locator"))
        if path:
            ev = _evidence_entry(path, locator)
            if ev:
                evidence.append(ev)
        detail = (
            f"问题/假设「{_short(title or excerpt, 160) or '未命名'}」；"
            f"稳定起始轮={since or '未提供'}；稳定轮数={stable_count or '未提供'}；"
            f"路径 {path or '未提供'}；locator={locator or '未提供'}。"
        )
        note = _text(raw.get("note"))
        if note:
            detail += f" {note}"
        items.append(
            _make_item(
                round_id,
                "question_persistent",
                base,
                detail,
                evidence,
                candidate=True,
                boundary=_BOUNDARY_QUESTION_LEGACY,
                paths=[path] if path else None,
            )
        )
    return items


# ---- narrative changes ------------------------------------------------------


def _is_narrative_candidate(value: Mapping[str, Any]) -> bool:
    return any(key in value for key in ("before", "after")) and any(
        key in value
        for key in ("kind", "cues", "before_locator", "after_locator", "certainty")
    )


def _narrative_evidence(candidate: Mapping[str, Any]) -> dict[str, Any] | None:
    path = _text(candidate.get("path"))
    if not path:
        return None
    locator = _text(
        candidate.get("after_locator")
        or candidate.get("locator")
        or candidate.get("after_location")
    )
    before_locator = _text(
        candidate.get("before_locator")
        or candidate.get("previous_locator")
        or candidate.get("before_location")
    )
    if not locator:
        locator = _lines_locator(candidate.get("after_lines"))
    if not before_locator:
        before_locator = _lines_locator(candidate.get("before_lines"))
    return _evidence_entry(path, locator, before_locator)


def _narrative_item(
    round_id: str, candidate: Mapping[str, Any], high: bool
) -> dict[str, Any] | None:
    kind_raw = _text(candidate.get("kind") or candidate.get("change") or "")
    before = _text(candidate.get("before"))
    after = _text(candidate.get("after"))
    path = _text(candidate.get("path"))
    before_excerpt = _short(before, 80)
    after_excerpt = _short(after, 80)
    label = _HIGH_SIGNAL_NARRATIVE_KINDS.get(kind_raw, "文本变化")
    if high:
        kind = "narrative_candidate"
        base = f"{_round_prefix(round_id)}结论/限定/假设/结果失效候选，需核对原文"
        context_parts = [label]
        if path:
            context_parts.append(path)
        base = _with_context(base, *context_parts)
        if before_excerpt or after_excerpt:
            base += f"：「{before_excerpt or '空'}」→「{after_excerpt or '空'}」"
        boundary = _BOUNDARY_NARRATIVE_HIGH
    else:
        kind = "narrative_text"
        if before_excerpt or after_excerpt:
            base = f"{_round_prefix(round_id)}文本变化"
            context_parts = []
            if kind_raw and kind_raw not in ("text_changed", "text"):
                context_parts.append(kind_raw)
            if path:
                context_parts.append(path)
            base = _with_context(base, *context_parts)
            base += f"：「{before_excerpt or '空'}」→「{after_excerpt or '空'}」"
        else:
            base = f"{_round_prefix(round_id)}文本发生变化（未识别到高信号候选）"
        boundary = _BOUNDARY_NARRATIVE_TEXT
    cues = [
        _text(cue) for cue in _items(candidate.get("cues")) if _text(cue)
    ]
    detail_bits = [
        f"文本对照候选（kind={kind_raw or '未提供'}）",
        f"此前：「{_long(before, 300) or '（空）'}」",
        f"本轮：「{_long(after, 300) or '（空）'}」",
    ]
    if cues:
        detail_bits.append("线索：" + "、".join(cues[:5]))
    if path:
        detail_bits.append(f"路径 {path}")
    ev = _narrative_evidence(candidate)
    if ev:
        detail_bits.append(
            f"locator={ev['locator'] or '未提供'}"
            + (
                f"；before_locator={ev['before_locator']}"
                if ev.get("before_locator")
                else ""
            )
        )
    note = _text(candidate.get("note"))
    if note:
        detail_bits.append(note)
    return _make_item(
        round_id,
        kind,
        base,
        "；".join(detail_bits) + "。",
        [ev] if ev else [],
        candidate=True,
        boundary=boundary,
        paths=[path] if path else None,
    )


def _narrative_items(
    bucket: dict[str, Any], round_id: str, state: dict[str, Any]
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for payload in bucket["narrative_payloads"]:
        if isinstance(payload, Mapping):
            raw_candidates = _items(payload.get("candidates"))
            candidates = [
                item
                for item in raw_candidates
                if isinstance(item, Mapping) and _usable_narrative_entry(item)
            ]
            text_changed = bool(payload.get("text_changed"))
            high_signal_flag = bool(payload.get("high_signal"))
            truncated = bool(payload.get("truncated"))
            payload_path = _text(payload.get("path"))
            payload_locator = _text(
                payload.get("locator") or payload.get("after_locator")
            )
            if not candidates and _is_narrative_candidate(payload):
                candidates = [payload]
        elif isinstance(payload, (list, tuple)):
            candidates = [
                item
                for item in payload
                if isinstance(item, Mapping) and _usable_narrative_entry(item)
            ]
            text_changed = bool(candidates)
            high_signal_flag = False
            truncated = False
            payload_path = ""
            payload_locator = ""
        else:
            continue
        if truncated:
            state["narrative_truncated"] = True
        flags: list[bool] = []
        for candidate in candidates:
            kind_raw = _text(candidate.get("kind") or candidate.get("change") or "")
            high = (
                kind_raw in _HIGH_SIGNAL_NARRATIVE_KINDS
                or bool(candidate.get("high_signal"))
                or (
                    high_signal_flag
                    and kind_raw not in ("", "text_changed", "text")
                )
            )
            flags.append(high)
        if high_signal_flag and candidates and not any(flags):
            flags[0] = True
        if not candidates:
            if not (text_changed or high_signal_flag):
                continue
            ev = _evidence_entry(payload_path, payload_locator)
            if high_signal_flag:
                base = (
                    f"{_round_prefix(round_id)}结论/限定/假设/结果失效候选，需核对原文"
                )
                if payload_path:
                    base = _with_context(base, payload_path)
                key = ("__generic_high__", round_id, payload_path)
                if key in seen:
                    continue
                seen.add(key)
                items.append(
                    _make_item(
                        round_id,
                        "narrative_candidate",
                        base,
                        "文本对照候选：输入标记 high_signal=true，但未展开具体候选；需核对原文。",
                        [ev] if ev else [],
                        candidate=True,
                        boundary=_BOUNDARY_NARRATIVE_HIGH,
                        paths=[payload_path] if payload_path else None,
                    )
                )
            else:
                base = f"{_round_prefix(round_id)}文本发生变化（未识别到高信号候选）"
                if payload_path:
                    base = _with_context(base, payload_path)
                key = ("__generic_text__", round_id, payload_path)
                if key in seen:
                    continue
                seen.add(key)
                items.append(
                    _make_item(
                        round_id,
                        "narrative_text",
                        base,
                        "文本对照候选：输入标记 text_changed=true，但未展开具体候选；仅表示文本变化。",
                        [ev] if ev else [],
                        candidate=True,
                        boundary=_BOUNDARY_NARRATIVE_TEXT,
                        paths=[payload_path] if payload_path else None,
                    )
                )
            continue
        for candidate, high in zip(candidates, flags):
            key = _narrative_candidate_key(candidate) + (high,)
            if key in seen:
                continue
            seen.add(key)
            item = _narrative_item(round_id, candidate, high)
            if item is not None:
                items.append(item)
    return items


# ---- fallbacks --------------------------------------------------------------


def _change_evidence(change: Mapping[str, Any]) -> dict[str, Any] | None:
    after_path = _text(change.get("after_path") or change.get("path"))
    before_path = _text(change.get("before_path"))
    after_locator = _text(change.get("after_locator") or change.get("locator"))
    before_locator = _text(change.get("before_locator"))
    if after_path:
        primary_before = (
            before_locator if after_locator and before_locator else ""
        )
        return _evidence_entry(
            after_path, after_locator or before_locator, primary_before
        )
    if before_path:
        return _evidence_entry(before_path, before_locator or after_locator, "")
    return None


def _method_change_item(
    round_id: str, record: Mapping[str, Any]
) -> dict[str, Any] | None:
    method_changes = [
        item for item in _items(record.get("method_changes")) if isinstance(item, Mapping)
    ]
    specification_changes = [
        item
        for item in _items(record.get("specification_changes"))
        if isinstance(item, Mapping)
    ]
    flagged = bool(
        record.get("methods_changed")
        or record.get("specification_changed")
        or method_changes
        or specification_changes
    )
    if not flagged:
        return None
    parts: list[str] = []
    for change in method_changes[:2]:
        before = _text(change.get("before"))
        after = _text(change.get("after"))
        if before and after:
            parts.append(f"方法 {before} → {after}")
        elif after:
            parts.append(f"新增方法 {after}")
        elif before:
            parts.append(f"移除方法 {before}")
    for change in specification_changes[:2]:
        before = _text(change.get("before"))
        after = _text(change.get("after"))
        label = _text(change.get("kind")) or "设定"
        if before and after:
            parts.append(f"{label} {before} → {after}")
        elif after:
            parts.append(f"新增 {label} {after}")
        elif before:
            parts.append(f"移除 {label} {before}")
    total_changes = len(method_changes) + len(specification_changes)
    if total_changes > 4:
        parts.append(f"等 {total_changes} 项")
    base = f"{_round_prefix(round_id)}方法/设定变化"
    if parts:
        base += "：" + "；".join(parts)
    evidence: list[dict[str, Any]] = []
    for change in method_changes + specification_changes:
        ev = _change_evidence(change)
        if ev:
            evidence.append(ev)
    detail = (
        f"方法变化 {len(method_changes)} 项、设定变化 {len(specification_changes)} 项；"
        "源码/协议模式识别，未证明执行。"
    )
    return _make_item(
        round_id,
        "method_change",
        base,
        detail,
        evidence,
        candidate=False,
        boundary=_BOUNDARY_METHOD,
    )


def _file_paths(value: Any) -> list[str]:
    result: list[str] = []
    for raw in _items(value):
        if isinstance(raw, str):
            path = raw.strip()
        elif isinstance(raw, Mapping):
            path = _text(
                raw.get("path")
                or raw.get("to")
                or raw.get("new_path")
                or raw.get("from")
                or raw.get("old_path")
            )
        else:
            path = ""
        if path and path not in result:
            result.append(path)
    return result


def _text_change_item(
    round_id: str, record: Mapping[str, Any]
) -> dict[str, Any] | None:
    notes = [item for item in _items(record.get("notes_changed")) if isinstance(item, Mapping)]
    conclusions = [
        item
        for item in _items(record.get("conclusion_candidates"))
        if isinstance(item, Mapping)
    ]
    headings = _items(record.get("headings_changed"))
    flagged = bool(
        notes
        or conclusions
        or headings
        or record.get("documentation_changed")
        or record.get("limitation_changed")
        or record.get("conclusion_changed")
        or record.get("conclusion_candidate")
        or record.get("question_changed")
    )
    if not flagged:
        return None
    evidence: list[dict[str, Any]] = []
    for note in notes:
        path = _text(note.get("path"))
        locator = _line_locator(note)
        ev = _evidence_entry(path, locator)
        if ev:
            evidence.append(ev)
    for item in conclusions:
        path = _text(item.get("path"))
        locator = _line_locator(item)
        ev = _evidence_entry(path, locator)
        if ev:
            evidence.append(ev)
    excerpts = [
        _text(note.get("excerpt")) or _text(note.get("text")) for note in notes
    ]
    excerpts = [text for text in excerpts if text]
    if notes:
        count_desc = f"{len(notes)} 条笔记/论文新增或修改"
    elif headings:
        count_desc = f"{len(headings)} 处标题/结构变化"
    else:
        count_desc = "文档/结论措辞变化"
    base = f"{_round_prefix(round_id)}文本发生变化（{count_desc}）"
    if excerpts:
        base += f"，如「{_short(excerpts[0], 50)}」"
    detail_parts: list[str] = []
    for note in notes[:3]:
        path = _text(note.get("path"))
        locator = _line_locator(note)
        excerpt = _text(note.get("excerpt")) or _text(note.get("text"))
        detail_parts.append(f"{path}:{locator} — {_short(excerpt, 120)}")
    if conclusions and not notes:
        for item in conclusions[:3]:
            detail_parts.append(
                f"{_text(item.get('path'))}:{_line_locator(item)} — "
                f"{_short(item.get('excerpt') or item.get('category'), 120)}"
            )
    detail = "；".join(detail_parts) or "文本/文档发生变化，输入未提供行级摘录。"
    return _make_item(
        round_id,
        "text_change",
        base,
        detail,
        evidence,
        candidate=False,
        boundary=_BOUNDARY_TEXT,
    )


def _file_change_item(
    round_id: str, record: Mapping[str, Any]
) -> dict[str, Any] | None:
    added = _file_paths(record.get("files_added"))
    modified = _file_paths(record.get("files_modified"))
    removed = _file_paths(record.get("files_removed"))
    renamed = _file_paths(record.get("files_renamed"))
    code_changed = bool(record.get("code_changed"))
    code_stats = _mapping(record.get("code_stats"))
    if not (added or modified or removed or renamed or code_changed):
        return None
    evidence: list[dict[str, Any]] = []
    for path in added + modified + removed + renamed:
        ev = _evidence_entry(path, "")
        if ev:
            evidence.append(ev)
    if not (added or modified or removed or renamed):
        stats_bits = []
        files_count = _count(code_stats.get("files"))
        if files_count:
            stats_bits.append(f"{files_count} 个文件")
        added_lines = _count(code_stats.get("added"))
        removed_lines = _count(code_stats.get("removed"))
        if added_lines or removed_lines:
            stats_bits.append(f"+{added_lines}/-{removed_lines} 行")
        stats = f"（{'，'.join(stats_bits)}）" if stats_bits else ""
        return _make_item(
            round_id,
            "code_change",
            f"{_round_prefix(round_id)}代码发生变化{stats}",
            "代码发生变更；输入未列出具体文件路径。",
            [],
            candidate=False,
            boundary=_BOUNDARY_CODE,
        )
    parts = []
    if added:
        parts.append(f"新增 {len(added)} 个")
    if modified:
        parts.append(f"修改 {len(modified)} 个")
    if removed:
        parts.append(f"删除 {len(removed)} 个")
    if renamed:
        parts.append(f"重命名 {len(renamed)} 个")
    summary = f"{_round_prefix(round_id)}文件变更（{'，'.join(parts)}）"
    detail_bits = []
    for label, paths in (
        ("新增", added),
        ("修改", modified),
        ("删除", removed),
        ("重命名", renamed),
    ):
        if paths:
            detail_bits.append(f"{label}：{'、'.join(paths[:5])}" + (" 等" if len(paths) > 5 else ""))
    if code_changed:
        files_count = _count(code_stats.get("files"))
        detail_bits.append(f"代码变更{f'（{files_count} 个文件）' if files_count else ''}")
    return _make_item(
        round_id,
        "file_change",
        summary,
        "；".join(detail_bits) + "。",
        evidence,
        candidate=False,
        boundary=_BOUNDARY_FILE,
    )


def _lifecycle_counts_item(
    bucket: dict[str, Any], round_id: str
) -> dict[str, Any] | None:
    if bucket["lifecycle_events"] or bucket["table_changes"]:
        return None
    lifecycle = bucket["lifecycle_payloads"][0] if bucket["lifecycle_payloads"] else {}
    counts = lifecycle.get("counts_total") if isinstance(lifecycle, Mapping) else None
    if not isinstance(counts, Mapping) or not counts:
        counts = lifecycle.get("counts") if isinstance(lifecycle, Mapping) else None
    if not isinstance(counts, Mapping) or not counts:
        return None
    parts = []
    total = 0
    for key in sorted(counts):
        value = _count(counts.get(key))
        if value:
            total += value
            parts.append(f"{key} {value}")
    if not parts:
        return None
    summary = f"{_round_prefix(round_id)}结果生命周期记录 {total} 个事件（{'、'.join(parts)}），明细未在输入中展开"
    return _make_item(
        round_id,
        "result_change",
        summary,
        "输入只提供了 result_lifecycle 的事件计数，没有可展开的事件明细与证据定位；不虚构数值或路径。",
        [],
        candidate=False,
        boundary="仅表示 history 记录了结果事件计数；无法展开具体数值与证据，不代表研究结论变化。",
    )


def _headline_item(
    round_id: str,
    kind: str,
    headline: Any,
    default: str,
    detail: str,
    *,
    candidate: bool,
    boundary: str,
) -> dict[str, Any]:
    return _make_item(
        round_id,
        kind,
        _headline_summary(round_id, headline, default),
        detail,
        [],
        candidate=candidate,
        boundary=boundary,
    )


def _fallback_items(
    bucket: dict[str, Any], round_id: str
) -> list[dict[str, Any]]:
    record = bucket["record"]
    items: list[dict[str, Any]] = []
    method_item = _method_change_item(round_id, record)
    if method_item is not None:
        items.append(method_item)
    text_item = _text_change_item(round_id, record)
    if text_item is not None:
        items.append(text_item)
    file_item = _file_change_item(round_id, record)
    if file_item is not None:
        items.append(file_item)
    if items:
        return items
    counts_item = _lifecycle_counts_item(bucket, round_id)
    if counts_item is not None:
        return [counts_item]
    event_type = _text(record.get("event_type"))
    headline = record.get("headline")
    if event_type == "baseline":
        return [
            _headline_item(
                round_id,
                "baseline",
                headline,
                f"{_round_prefix(round_id)}基线轮，输入未提供初始数值结果",
                "轮次类型为基线；输入未提供可展开的初始数值结果。",
                candidate=False,
                boundary=_BOUNDARY_BASELINE,
            )
        ]
    if event_type in (
        "method_change",
        "model_change",
        "code_change",
        "sample_change",
        "replication_change",
    ):
        return [
            _headline_item(
                round_id,
                "method_change",
                headline,
                f"{_round_prefix(round_id)}方法/设定或代码发生变化",
                f"轮次事件类型为 {event_type}；输入未提供具体方法、模型或设定明细。",
                candidate=False,
                boundary=_BOUNDARY_METHOD,
            )
        ]
    if event_type in (
        "documentation_change",
        "conclusion_change",
        "conclusion_change_candidate",
        "question_or_hypothesis_change",
    ):
        return [
            _headline_item(
                round_id,
                "text_change",
                headline,
                f"{_round_prefix(round_id)}文本或结论措辞发生变化",
                f"轮次事件类型为 {event_type}；输入未提供具体文本变更行。",
                candidate=False,
                boundary=_BOUNDARY_TEXT,
            )
        ]
    if event_type == "result_change":
        return [
            _headline_item(
                round_id,
                "result_change",
                headline,
                f"{_round_prefix(round_id)}结果发生变化",
                "轮次摘要标为结果变化，但输入未提供可展开的数值或生命周期事件；不虚构数值。",
                candidate=False,
                boundary="仅来自轮次摘要/标题；具体数值变化未在输入中提供，不代表研究结论变化。",
            )
        ]
    if event_type == "narrative_change_candidate":
        headline_text = _text(headline)
        detail = "轮次事件类型为 narrative_change_candidate；输入未提供候选明细，需核对原文。"
        if headline_text:
            detail = f"{detail} 轮次标题/摘要：{headline_text}"
        return [
            _make_item(
                round_id,
                "narrative_candidate",
                f"{_round_prefix(round_id)}结论/限定/假设/结果失效候选，需核对原文",
                detail,
                [],
                candidate=True,
                boundary=_BOUNDARY_NARRATIVE_HIGH,
            )
        ]
    if event_type == "repeat":
        return [
            _headline_item(
                round_id,
                "no_change",
                headline,
                f"{_round_prefix(round_id)}重复轮次，未检测到可机械识别的变化",
                "轮次类型为重复轮次；输入未提供可展示的变化事件。",
                candidate=False,
                boundary=_BOUNDARY_NO_CHANGE,
            )
        ]
    if event_type == "mixed":
        return [
            _headline_item(
                round_id,
                "round_change",
                headline,
                f"{_round_prefix(round_id)}本轮包含多项变化",
                "轮次类型为多项变化；输入未提供可展开的具体事件。",
                candidate=False,
                boundary=_BOUNDARY_NO_CHANGE,
            )
        ]
    if event_type == "unknown":
        headline_text = _text(headline)
        default_summary = f"{_round_prefix(round_id)}历史信息不足，无法判断变化"
        if headline_text and "无法判断" in headline_text:
            summary = _headline_summary(round_id, headline_text, default_summary)
        else:
            summary = default_summary
        detail = "轮次事件类型为 unknown；输入未提供可展开的事件或不确定性记录。"
        if headline_text:
            detail = f"{detail} 轮次标题/摘要：{headline_text}"
        return [
            _make_item(
                round_id,
                "uncertainty",
                summary,
                detail,
                [],
                candidate=True,
                boundary=_BOUNDARY_UNCERTAINTY,
            )
        ]
    return [
        _headline_item(
            round_id,
            "no_change",
            headline,
            f"{_round_prefix(round_id)}本轮未检测到可机械识别的变化",
            "history 中没有可展示的机械事件；可能是无变化轮、格式/文档变化或信息不足。",
            candidate=False,
            boundary=_BOUNDARY_NO_CHANGE,
        )
    ]


# ---------------------------------------------------------------------------
# Round assembly


def _build_round_items(
    bucket: dict[str, Any],
    round_id: str,
    state: dict[str, Any],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    # Related groups and numeric changes (deduplicated as a pair).
    specs = _build_group_specs(bucket, state)
    numeric_changes = _collect_numeric_changes(bucket)
    numeric_items: list[dict[str, Any]] = []
    for change in numeric_changes:
        matched = _find_group_for_numeric_change(specs, change)
        if matched is not None:
            _register_change_in_group(matched, change)
        else:
            item = _numeric_change_item(round_id, change)
            if item is not None:
                numeric_items.append(item)
    # Per-cell lifecycle events that belong to a cross-file state group are
    # folded into that group item instead of being repeated file by file.
    remaining_events: list[Any] = []
    suppressed_indeterminate: set[tuple[str, str, str]] = set()
    for event in bucket["lifecycle_events"]:
        if not isinstance(event, Mapping):
            continue
        matched = _find_group_for_lifecycle_event(specs, event)
        if matched is not None:
            _register_event_in_group(matched, event)
            if _text(event.get("type")) == "indeterminate":
                suppressed_indeterminate.add(
                    (
                        _text(event.get("path")),
                        _text(event.get("row_key")),
                        _text(event.get("field")),
                    )
                )
            continue
        remaining_events.append(event)
    for spec in specs:
        items.append(_group_item(spec, round_id))
    items.extend(numeric_items)

    # Lifecycle events, unresolved records and table additions.
    lifecycle_items, indeterminate_keys = _lifecycle_items(
        bucket, round_id, events=remaining_events
    )
    indeterminate_keys |= suppressed_indeterminate
    items.extend(lifecycle_items)
    items.extend(
        _uncertainty_items(bucket, round_id, indeterminate_keys)
    )
    existing_file_added = {
        item["paths"][0]
        for item in items
        if item["kind"] == "file_added" and item["paths"]
    }
    items.extend(
        _new_table_items(bucket, round_id, existing_file_added)
    )

    # Baseline, models, restored files, optional fields.
    baseline = _baseline_item(bucket, round_id)
    if baseline is not None:
        items.append(baseline)
    items.extend(_model_items(bucket, round_id))
    items.extend(_restored_items(bucket, round_id))
    items.extend(_parameter_items(bucket, round_id))
    items.extend(_claim_items(bucket, round_id))
    items.extend(_question_items(bucket, round_id))
    items.extend(_narrative_items(bucket, round_id, state))

    if not items:
        items.extend(_fallback_items(bucket, round_id))
    return items


def _validate_max_items(max_items: Any) -> int:
    if isinstance(max_items, bool) or not isinstance(max_items, int):
        raise ValueError("max_items must be a non-negative integer")
    if max_items < 0:
        raise ValueError("max_items must be a non-negative integer")
    return max_items


def _build_notes(
    context: dict[str, Any],
    state: dict[str, Any],
    *,
    total: int,
    kept: int,
    omitted: int,
    max_items: int,
) -> list[str]:
    notes: list[str] = []
    if state["rounds_malformed"]:
        notes.append("history.rounds 不是列表，未从 rounds 读取到轮次。")
    if state["skipped_rounds"]:
        notes.append(
            f"有 {state['skipped_rounds']} 个轮次缺少可用的 round_id 或不是映射，已跳过。"
        )
    if state["skipped_groups"]:
        notes.append(
            f"有 {state['skipped_groups']} 个 related_result_groups 字段不完整"
            "（需同轮、metric/field、受支持的前后状态或数值与至少 2 个路径），已跳过。"
        )
    if state["related_truncated"]:
        notes.append(
            "history.related_results 或部分跨文件组的来源在输入中已截断，要点可能不完整。"
        )
    if state["lifecycle_truncated"]:
        notes.append(
            "部分轮次的结果生命周期事件在输入中已截断（events_omitted > 0），要点可能不完整。"
        )
    if state["model_truncated"]:
        notes.append(
            "模型静态分析事件在输入中已截断（model_tracking.events_omitted > 0），要点可能不完整。"
        )
    if state["narrative_truncated"]:
        notes.append(
            "部分轮次的 narrative_changes 在输入中已截断，文本候选可能不完整。"
        )
    if state["unattributed_labels"]:
        labels = sorted(
            {
                {
                    "narrative_payloads": "narrative_changes",
                    "claim_payloads": "claims_change/claims_questions",
                    "question_payloads": "question_changes/claims_questions",
                    "parameter_payloads": "parameter_changes",
                }.get(label, label)
                for label in state["unattributed_labels"]
            }
        )
        notes.append(
            "顶层可选字段缺少可归属的 round_id，已跳过：" + "、".join(labels) + "。"
        )
    if total > max_items:
        notes.append(
            f"共生成 {total} 条要点，按 max_items={max_items} 保留前 {kept} 条，"
            f"省略 {omitted} 条（每轮优先保留一条，其余按轮次与轮内优先级填充）。"
        )
    if not context["order"]:
        notes.append("history 中没有可用轮次，未生成要点。")
    return notes


def _select_kept_items(
    per_round: list[list[dict[str, Any]]], limit: int
) -> list[dict[str, Any]]:
    total = sum(len(items) for items in per_round)
    if total <= limit:
        return [item for items in per_round for item in items]
    selected: set[tuple[int, int]] = set()
    # First pass: one highest-priority item per round, in round order.
    for round_index, items in enumerate(per_round):
        if len(selected) >= limit:
            break
        if items:
            selected.add((round_index, 0))
    # Second pass: remaining items in round/priority order.
    for round_index, items in enumerate(per_round):
        if len(selected) >= limit:
            break
        for item_index in range(1, len(items)):
            if len(selected) >= limit:
                break
            selected.add((round_index, item_index))
    return [
        item
        for round_index, items in enumerate(per_round)
        for item_index, item in enumerate(items)
        if (round_index, item_index) in selected
    ]


def build_history_digest(
    history: Any, *, max_items: int = DEFAULT_MAX_ITEMS
) -> dict[str, Any]:
    """Synthesise home-page research points from a research-history dictionary.

    ``history`` is the read-only output of
    :func:`roundweft.round_history.build_round_history` (or a mapping of the
    same shape, including hand-built fixtures with missing or malformed
    fields).  The function never reads files, never calls a model and never
    mutates its input.  It returns a JSON-safe dictionary with ``version``,
    ``items`` (each with ``round_id``, ``kind``, ``summary``, ``detail``,
    ``paths``, ``evidence``, ``candidate`` and ``boundary``), ``counts`` over
    the returned items, ``omitted`` (number of items dropped by ``max_items``)
    and ``notes`` (input skips, truncation and cap accounting).

    Items are ordered by round and then by kind priority (high-signal results,
    invalidation/uncertainty, deletions, restores, models, structural
    additions, parameters, claims, questions, narrative/text, fallbacks,
    baseline, no-change); ``max_items`` keeps the first items in that order.
    See the module docstring for the synthesis rules and boundaries.

    ``max_items`` must be a non-negative integer; ``bool``, negative or
    non-integer values raise ``ValueError``.
    """

    limit = _validate_max_items(max_items)
    if not isinstance(history, Mapping):
        return {
            "version": HISTORY_DIGEST_VERSION,
            "items": [],
            "counts": {},
            "omitted": 0,
            "notes": ["history 不是映射（mapping），未生成要点。"],
        }
    context, state = _collect_history(history)
    per_round: list[list[dict[str, Any]]] = []
    for round_id in context["order"]:
        bucket = context["buckets"][round_id]
        _prepare_bucket(bucket)
        round_items = _build_round_items(bucket, round_id, state)
        round_items.sort(key=lambda item: _KIND_PRIORITY.get(item["kind"], 999))
        per_round.append(round_items)
    total = sum(len(items) for items in per_round)
    kept_items = _select_kept_items(per_round, limit)
    omitted = total - len(kept_items)
    counts = dict(
        sorted(Counter(item["kind"] for item in kept_items).items())
    )
    notes = _build_notes(
        context,
        state,
        total=total,
        kept=len(kept_items),
        omitted=omitted,
        max_items=limit,
    )
    return {
        "version": HISTORY_DIGEST_VERSION,
        "items": kept_items,
        "counts": counts,
        "omitted": omitted,
        "notes": notes,
    }
