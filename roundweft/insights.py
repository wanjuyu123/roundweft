"""Homepage insights derived only from structured audit and monitor records.

``build_insights`` turns one audit record (plus optional verification and
monitor metadata) into deterministic, JSON-serializable Chinese text and
counts for the report homepage.  It is read-only: calibrations are applied to a
copy for label counts, and the input record is never modified.

Everything here is a *structural* clue from recorded facts.  Labels and claim
states are audit judgments, not truth; a claim whose latest recorded evidence
state is ``insufficient`` is not thereby false.  The overview mentions only
recorded counts, protocol labels, evidence states and verification results.

Output keys
-----------
``overview``
    ``{"headline": str, "paragraphs": [str, str]}`` -- one or two short
    paragraphs built from counts, the dominant primary effect(s), recent
    primary labels, claim evidence states and the verification summary.
``narrative``
    An extractive, content-level summary of the recent research record: a
    2--4 sentence Chinese abstract assembled from recent round titles, round
    summaries, claim statements, claim-change notes/types, goals and evidence
    states; recent themes; new/strengthened/weakened claims; currently
    uncertain claims; main threads; the recent expansion pattern; and up to
    three compact "what changed" points with source links.  It only recombines
    recorded facts: it is explicitly labelled as a structured-record extract,
    not a new scientific judgment.  When there are no rounds or claims the
    text degrades to an empty-state note.
``stats``
    A flat dict of counts for compact cards (rounds, threads, claims,
    corrections, insufficient/contested/mixed claims, recent expansions, ...).
``recent_rounds``
    ``{"order": "chronological", "label": ..., "items": [...]}`` -- the last up
    to five audited rounds in round order (oldest to newest within the window).
``attention`` / ``attention_all`` / ``attention_total`` / ``attention_counts``
    Source-linked items limited to evidence conflicts, re-audit/drift, claim
    uncertainty, verification coverage gaps and monitoring/scoping
    uncertainty.  ``attention`` is the main list (top six);
    ``attention_all`` is the complete list; counts are always for the full
    list.  Each item has ``kind``, ``category`` (``evidence_conflict``,
    ``reaudit``, ``claim_uncertainty``, ``coverage_gap`` or ``monitoring``),
    ``severity`` (``critical``/``warning``/``info``) and Chinese ``text``, plus
    optional ``round_id``/``round_ids``/``claim_id``/``thread_id``.
``direction``
    Structural signals: main threads by recorded claim changes, threads with
    round involvement but zero recorded claim changes, a trailing no-recorded-
    change run, recently introduced claims, a recent expand-dominant pattern,
    a flat ``signals`` list and a disclaimer.  These are structural clues, not
    recommendations.
``evolution``
    Recorded research-iteration view: per-claim timelines (every recorded
    change plus dormant rounds), per-thread activity and same-round
    co-occurrence (never dependency), explicit ``thread.goal_ids`` association
    with an ``available=false`` state when no mapping was recorded, convergence
    / divergence counts (introduced, recorded evidence reaching supported,
    unresolved latest states, reopened claims, active vs dormant claims and
    threads), no-state-change candidates with explicit non-judgment caveats,
    and a compact homepage ``summary``.  Nothing is inferred semantically and
    no quality score or next-step advice is produced.
``monitor``
    Rendered monitor information (first run vs incremental, new rounds, changed
    files, affected rounds, incremental audit reuse, changes since the previous
    run, round inference, reused-audit/check-only/agent labels, snapshot short
    id/time, optional ``change_impact``, ``material_scope``/``indexed_*`` and
    ``storage``/dedup statistics); ``change_impact`` also carries normalized
    optional ``documentation_signals`` (high/medium risk terms newly added to
    ignored/unmapped documentation, produced by :mod:`roundweft.signals`),
    their counts and paths.  Handles ``None`` and partially populated metadata.
``l3_coverage``
    A summary of :func:`roundweft.verification.verification_status` coverage:
    total/covered rounds, percent, uncovered ids, groups/assertions and
    re-audit flag.

No new schema fields are introduced and the audit record is never mutated.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from .calibration import apply_calibrations
from .consistency import claim_change_warnings
from .protocol import DEFAULT_PROTOCOL, resolve_protocol
from .verification import verification_status

__all__ = ["build_insights"]

ATTENTION_LIMIT = 6
RECENT_WINDOW = 5

CHANGE_LABELS = {
    "introduced": "提出",
    "strengthened": "支持增强",
    "weakened": "支持削弱",
    "narrowed": "范围收窄",
    "unchanged": "状态未变",
    "withdrawn": "撤回",
}
EVIDENCE_LABELS = {
    "untested": "未检验",
    "insufficient": "证据不足",
    "suggestive": "提示性",
    "mixed": "混合",
    "supported": "支持",
    "contested": "有争议",
}
LOW_YIELD_TONES = ("maintain", "spin", "unclear")
LOW_YIELD_TONE_LABELS = {
    "maintain": "维护",
    "spin": "打转",
    "unclear": "无法判断",
}
SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
CATEGORY_LABELS = {
    "evidence_conflict": "证据核验失败",
    "reaudit": "需重新审计",
    "claim_uncertainty": "主张不确定性",
    "coverage_gap": "核验覆盖缺口",
    "direction": "方向性线索",
    "monitoring": "监测/范围不确定性",
}
WARNING_CODE_TEXT = {
    "strengthened-evidence-downgrade": "标为“支持增强”，但证据状态下降",
    "strengthened-disposition-downgrade": "标为“支持增强”，但处置状态下降",
    "weakened-evidence-upgrade": "标为“支持削弱”，但证据状态上升",
    "weakened-disposition-upgrade": "标为“支持削弱”，但处置状态上升",
    "narrowed-without-scope-or-disposition-change": (
        "标为“范围收窄”，但适用范围与处置均未改变"
    ),
}
DIRECTION_DISCLAIMER = (
    "以上只是从结构化记录中提取的方向性线索，不是研究真值、质量评分或因果判断；"
    "也不是行动指引；轮次标签按人工校准后的有效标签统计。"
    "需要研究者结合原文和证据自行判断。"
)
NARRATIVE_LABEL = "结构化记录摘要"
NARRATIVE_DISCLAIMER = (
    "以上内容只重组记录中已有的轮次标题、摘要、主张变化说明、证据状态与线程信息，"
    "是对结构化记录的抽取，不是新的科研判断，也不替代原文、证据与研究者复核。"
)
NARRATIVE_EMPTY = "本记录尚无已审计轮次与主张，暂无可抽取的研究主题或主张变化。"
NARRATIVE_UNCERTAIN_STATES = ("insufficient", "contested", "mixed")
NARRATIVE_MOVEMENT_TYPES = (
    "introduced",
    "strengthened",
    "weakened",
    "narrowed",
    "withdrawn",
)
DISPOSITION_LABELS = {
    "proposed": "待检验",
    "active": "有效",
    "narrowed": "已收窄",
    "disputed": "存疑",
    "retired": "已撤回",
}
MATURITY_LABELS = {
    "unassessed": "未评估",
    "provisional": "初步",
    "tested": "已检验",
    "replicated": "已复现",
}
STATE_FIELD_LABELS = {
    "evidence": "证据状态",
    "scope": "适用范围",
    "disposition": "处置",
    "maturity": "成熟度",
}
GOAL_LEVEL_LABELS = {"ultimate": "终极目标", "stage": "阶段性目标"}
GOAL_STATUS_LABELS = {"existing": "已有", "pending": "待定"}
CHANGE_KIND_LABELS = {
    "added": "新增",
    "modified": "修改",
    "removed": "移除",
    "renamed": "重命名",
    "unknown": "未知",
}
REOPEN_CHANGE_TYPES = ("weakened", "narrowed")
EVOLUTION_DISCLAIMER = (
    "研究演化只重组 claim_changes、轮次主标签与显式 thread.goal_ids 中已记录的事实："
    "纵向看每条主张的变化，横向看线程参与与同轮共现；不推断依赖、派生、因果或研究质量，"
    "也不替研究者决定后续方向。未记录不等于未发生；支持只是记录中的证据状态，不等于研究真值。"
)
EVOLUTION_CLAIM_NOTE = (
    "主张时间线只来自 claim_changes；静默轮数表示距最近一次记录变化的轮数，"
    "不表示停滞、低效或没有进展。"
)
EVOLUTION_THREAD_NOTE = (
    "同轮共现只表示两个线程在同一轮同时出现，不表示依赖、派生、父子关系或因果；"
    "“其后首次出现”只表示时间先后，不表示分支归属。"
)
EVOLUTION_GOAL_AVAILABLE_NOTE = (
    "目标关联只来自审计记录中显式填写的 thread.goal_ids；它是审计初稿中的记录映射，"
    "需要研究者复核，不是研究者认证的事实，也不是语义推断。直接关联指映射到已有（existing）的终极目标；"
    "阶段/其他关联指映射到其他已声明目标。关联不表示目标完成、目标变化、重要程度或因果，"
    "本视图也不对目标作评价。"
)
EVOLUTION_GOAL_UNAVAILABLE_NOTE = (
    "记录中没有显式的线程-目标映射（thread.goal_ids）；目标关联不作语义推断："
    "不会根据线程名称、主张文本或轮次主题猜测关联，也不对目标作评价。"
)
REPETITION_DISCLAIMER = (
    "这些只是“记录中没有主张状态变化”的候选线索，不构成停滞、低效、质量或方向判断；"
    "复现、稳健性检验、阴性结果、文档整理或证据阈值变化都可能不改变主张状态。"
)
REPETITION_ALTERNATIVES = (
    "复现或稳健性检验（重复既有结果，不改变主张状态）",
    "阴性结果或不显著结果（结论可能维持原状）",
    "文档、材料、代码或流程整理",
    "证据阈值或标注粒度的调整",
    "主张尚未进入可检验阶段",
    "分支探索或新问题的准备阶段",
)
REPETITION_REASON_LABELS = {
    "no_claim_changes": "未记录主张状态变化",
    "unchanged_only": "仅记录“状态未变”",
    "low_yield_tone": "主标签属维护/打转/无法判断",
}
EVOLUTION_NOTES = (
    "演化视图只读取记录中的 claim_changes、轮次主标签、线程与显式目标映射；"
    "不读取文件增减，也不从模型轮次标签推断线程进展。",
    "“达到支持”只统计记录中证据状态跨入 supported 的变化；“未达支持”指最新记录证据状态不是 supported，"
    "两者都不等于主张为真或为假。",
    "“重新打开”只统计此前记录已达到 supported、之后又发生 weakened/narrowed 或证据状态回落到 supported 以下的变化。",
    "无状态变化候选不是停滞、低效或方向判断；请结合原文、材料与研究者复核。",
)


# ---------------------------------------------------------------------------
# Defensive helpers
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if not isinstance(value, (list, tuple)):
        return []
    return [_text(item) for item in value if item is not None]


def _join_ids(ids: list[str], limit: int = 8) -> str:
    shown = "、".join(ids[:limit])
    if len(ids) > limit:
        shown += f" 等（共 {len(ids)} 项）"
    return shown


def _round_id(round_item: Mapping[str, Any]) -> str:
    return _text(round_item.get("id"))


def _round_changes(round_item: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    changes = round_item.get("claim_changes")
    if not isinstance(changes, list):
        return []
    return [change for change in changes if isinstance(change, Mapping)]


def _round_thread_ids(round_item: Mapping[str, Any]) -> list[str]:
    raw = round_item.get("thread_ids")
    if not isinstance(raw, list):
        return []
    return [_text(item) for item in raw if item is not None]


def _primary_tone(
    round_item: Mapping[str, Any], effects: Mapping[str, Mapping[str, Any]]
) -> str:
    effect_id = round_item.get("primary_effect")
    meta = effects.get(effect_id) if isinstance(effect_id, str) else None
    if isinstance(meta, Mapping):
        tone = meta.get("tone")
        return tone if isinstance(tone, str) else ""
    return ""


def _effect_meta(
    round_item: Mapping[str, Any], effects: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    effect_id = round_item.get("primary_effect")
    meta = effects.get(effect_id) if isinstance(effect_id, str) else None
    if isinstance(meta, Mapping):
        return {
            "id": _text(meta.get("id", effect_id)),
            "label": _text(meta.get("label", effect_id)),
            "label_en": _text(meta.get("label_en")),
            "tone": _text(meta.get("tone")),
        }
    return {
        "id": _text(effect_id),
        "label": _text(effect_id),
        "label_en": "",
        "tone": "",
    }


def _assertion_reason(assertion: Mapping[str, Any]) -> str:
    reason = _text(assertion.get("reason"))
    if reason:
        return reason
    op = _text(assertion.get("op"))
    expected = assertion.get("expected")
    actual = assertion.get("actual")
    if op or expected is not None or actual is not None:
        return f"expected {expected} {op}, actual {actual}".strip()
    return "未记录原因"


def _assertion_context(assertion: Mapping[str, Any]) -> str:
    path = _text(assertion.get("path"))
    locator = _text(assertion.get("locator"))
    reason = _assertion_reason(assertion)
    where = f"{path} [{locator}]" if (path or locator) else ""
    return f"{where}：{reason}" if where else reason


def _assertion_list(assertions: list[Mapping[str, Any]], limit: int = 3) -> str:
    shown = "；".join(_assertion_context(item) for item in assertions[:limit])
    if len(assertions) > limit:
        shown += f"；… 另有 {len(assertions) - limit} 条"
    return shown


def _attention_item(
    kind: str,
    category: str,
    severity: str,
    text: str,
    *,
    round_id: str = "",
    round_ids: list[str] | None = None,
    claim_id: str = "",
    thread_id: str = "",
    **extra: Any,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "kind": kind,
        "category": category,
        "severity": severity,
        "text": text,
    }
    if round_id:
        item["round_id"] = round_id
    if round_ids:
        item["round_ids"] = list(round_ids)
    if claim_id:
        item["claim_id"] = claim_id
    if thread_id:
        item["thread_id"] = thread_id
    for key, value in extra.items():
        if value not in (None, "", [], {}):
            item[key] = value
    return item


# ---------------------------------------------------------------------------
# Record views
# ---------------------------------------------------------------------------


def _latest_claim_states(
    rounds: list[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for index, round_item in enumerate(rounds):
        round_id = _round_id(round_item)
        for change in _round_changes(round_item):
            claim_id = change.get("claim_id")
            if not _is_text(claim_id):
                continue
            after = change.get("after")
            before = change.get("before")
            latest[claim_id] = {
                "round_id": round_id,
                "round_index": index,
                "change": change,
                "change_type": _text(change.get("change")),
                "after": dict(after) if isinstance(after, Mapping) else {},
                "before": dict(before) if isinstance(before, Mapping) else {},
            }
    return latest


def _claim_thread_name(
    thread_names: Mapping[str, str], thread_id: Any
) -> str:
    key = _text(thread_id)
    return thread_names.get(key, key)


def _low_yield_round(
    round_item: Mapping[str, Any], effects: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any] | None:
    if _round_changes(round_item):
        return None
    tone = _primary_tone(round_item, effects)
    if tone not in LOW_YIELD_TONES:
        return None
    return {
        "round_id": _round_id(round_item),
        "tone": tone,
        "label": LOW_YIELD_TONE_LABELS[tone],
    }


def _low_yield_runs(
    rounds: list[Mapping[str, Any]], effects: Mapping[str, Mapping[str, Any]]
) -> list[list[dict[str, Any]]]:
    runs: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for round_item in rounds:
        marker = _low_yield_round(round_item, effects)
        if marker is None:
            if current:
                runs.append(current)
                current = []
        else:
            current.append(marker)
    if current:
        runs.append(current)
    return runs


def _clip(text: Any, limit: int) -> str:
    """Trim a recorded phrase for the 30-second abstract without inventing text."""
    value = " ".join(_text(text).split())
    if len(value) <= limit:
        return value
    cut = value[: max(1, limit - 1)].rstrip("，。；、,.;:： ")
    return cut + "…"


def _quote(text: str) -> str:
    return f"“{text}”"


# ---------------------------------------------------------------------------
# Monitor normalization
# ---------------------------------------------------------------------------


def _monitor_scalar(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, Mapping):
        for key in ("label", "name", "id", "value"):
            if _is_text(value.get(key)):
                return _text(value[key])
        return ""
    if isinstance(value, (list, tuple)):
        return "、".join(_monitor_scalar(item) for item in value if _monitor_scalar(item))
    return str(value)


def _change_item_text(item: Any) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, Mapping):
        for key in ("text", "summary", "description", "message"):
            if _is_text(item.get(key)):
                return _text(item[key])
        parts: list[str] = []
        round_id = item.get("round_id")
        claim_id = item.get("claim_id")
        if _is_text(round_id):
            parts.append(f"第 {round_id} 轮")
        if _is_text(claim_id):
            parts.append(f"主张 {claim_id}")
        prefix = " · ".join(parts)
        detail_bits: list[str] = []
        before = item.get("before")
        after = item.get("after")
        if isinstance(before, Mapping) or isinstance(after, Mapping):
            before_label = _change_item_text(before) if isinstance(before, Mapping) else ""
            after_label = _change_item_text(after) if isinstance(after, Mapping) else ""
            if before_label or after_label:
                detail_bits.append(f"{before_label} → {after_label}")
        if not detail_bits:
            for key in ("label", "change", "from", "to", "field", "evidence", "statement"):
                if _is_text(item.get(key)):
                    detail_bits.append(_text(item[key]))
        detail = " → ".join(detail_bits[:2]) if len(detail_bits) >= 2 else "".join(detail_bits[:1])
        if not detail:
            for key, value in item.items():
                if key in ("round_id", "claim_id", "id", "kind", "type"):
                    continue
                rendered = _monitor_scalar(value)
                if rendered:
                    detail_bits.append(rendered)
            detail = "；".join(detail_bits[:3])
        if prefix and detail:
            return f"{prefix}：{detail}"
        return prefix or detail or _monitor_scalar(item)
    if isinstance(item, (list, tuple)):
        return "、".join(_change_item_text(entry) for entry in item)
    return _text(item)


def _normalize_changes(value: Any) -> dict[str, Any]:
    items: list[str] = []
    labels: list[Any] = []
    claims: list[Any] = []

    def add_text(item: Any) -> None:
        text = _change_item_text(item)
        if text:
            items.append(text)

    present = value not in (None, {}, [])
    if isinstance(value, str):
        add_text(value)
    elif isinstance(value, (list, tuple)):
        for entry in value:
            if isinstance(entry, Mapping):
                kind = _text(entry.get("kind") or entry.get("type")).lower()
                if "claim" in kind:
                    claims.append(entry)
                elif "label" in kind or "effect" in kind:
                    labels.append(entry)
            add_text(entry)
    elif isinstance(value, Mapping):
        if isinstance(value.get("labels"), (list, tuple)):
            labels.extend(value["labels"])
            for entry in value["labels"]:
                add_text(entry)
        for key in ("label_changes", "round_labels", "primary_effect_changes"):
            if isinstance(value.get(key), (list, tuple)):
                labels.extend(value[key])
                for entry in value[key]:
                    add_text(entry)
        for key in ("claims", "claim_changes"):
            if isinstance(value.get(key), (list, tuple)):
                claims.extend(value[key])
                for entry in value[key]:
                    add_text(entry)
        for key in ("items", "changes", "entries", "rounds", "round_ids", "new_round_ids"):
            if isinstance(value.get(key), (list, tuple)):
                for entry in value[key]:
                    add_text(entry)
            elif _is_text(value.get(key)):
                add_text(value[key])
        for key in ("text", "summary", "description", "message", "note"):
            if _is_text(value.get(key)):
                add_text(value[key])
        for key, entry in value.items():
            if key in (
                "labels",
                "label_changes",
                "round_labels",
                "primary_effect_changes",
                "claims",
                "claim_changes",
                "items",
                "changes",
                "entries",
                "rounds",
                "round_ids",
                "new_round_ids",
                "text",
                "summary",
                "description",
                "message",
                "note",
            ):
                continue
            if isinstance(entry, (list, tuple)):
                for sub in entry:
                    add_text(sub)
            elif isinstance(entry, Mapping):
                add_text(entry)
            elif _is_text(entry):
                add_text(entry)
    elif _is_text(value):
        add_text(value)
    return {
        "present": present and bool(items or labels or claims),
        "items": items,
        "labels": labels,
        "claims": claims,
        "total": len(items),
    }


def _normalize_round_inference(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, str):
        return {"method": value, "confidence": None, "assumptions": []}
    if not isinstance(value, Mapping):
        return {"method": _monitor_scalar(value), "confidence": None, "assumptions": []}
    method = value.get("method")
    if not _is_text(method):
        for key in ("name", "label", "strategy", "mode"):
            if _is_text(value.get(key)):
                method = value[key]
                break
    confidence = value.get("confidence")
    if isinstance(confidence, Mapping):
        confidence = _monitor_scalar(confidence)
    assumptions_raw = value.get("assumptions")
    assumptions = _string_list(assumptions_raw)
    normalized: dict[str, Any] = {
        "method": _text(method),
        "confidence": confidence if confidence is not None else None,
        "assumptions": assumptions,
    }
    for key, entry in value.items():
        if key not in normalized:
            normalized[key] = entry
    return normalized


def _monitor_summary(monitor: Mapping[str, Any]) -> str:
    if not monitor.get("available"):
        return ""
    parts: list[str] = []
    if monitor.get("round_inference"):
        inference = monitor["round_inference"]
        method = _text(inference.get("method"))
        confidence = _monitor_scalar(inference.get("confidence"))
        assumptions = inference.get("assumptions") or []
        if method or confidence or assumptions:
            text = "轮次推断"
            if method:
                text += f"：{method}"
            if confidence:
                text += f"（置信度 {confidence}）"
            if assumptions:
                text += "；假设：" + "；".join(assumptions)
            else:
                text += "；假设：未记录"
            parts.append(text)
    mode = monitor.get("audit_mode") or ""
    if mode:
        parts.append(mode)
    snapshot_summary = monitor.get("snapshot_summary") or ""
    if snapshot_summary:
        parts.append(snapshot_summary)
    if monitor.get("previous_run_summary"):
        parts.append(monitor["previous_run_summary"])
    return "；".join(parts)


def _normalize_change_path_entries(value: Any) -> list[dict[str, str]]:
    """Normalize change_impact.{ignored,relevant}_changes entries defensively."""
    entries: list[dict[str, str]] = []
    if not isinstance(value, (list, tuple)):
        return entries
    for item in value:
        if isinstance(item, str):
            if item.strip():
                entries.append(
                    {"path": item, "change": "", "change_label": "", "reason": ""}
                )
            continue
        if not isinstance(item, Mapping):
            continue
        path = _text(item.get("path"))
        change = _text(item.get("change") or item.get("status") or item.get("kind"))
        reason = _text(
            item.get("reason") or item.get("note") or item.get("message")
        )
        if not (path or change or reason):
            continue
        entries.append(
            {
                "path": path,
                "change": change,
                "change_label": CHANGE_KIND_LABELS.get(change, change),
                "reason": reason,
            }
        )
    return entries


def _normalize_documentation_signals(value: Any) -> list[dict[str, Any]]:
    """Normalize optional monitor_info.change_impact.documentation_signals.

    Raw entries come from :func:`roundweft.signals.analyze_documentation_changes`
    (``path``, ``change``, ``severity``, ``terms``, ``matched_lines``,
    ``note``).  This normalizer is deliberately defensive: malformed items are
    skipped, unknown severities fall back to ``medium`` (never silently
    dropped), and terms/snippets are preserved for display.  Neither the raw
    list nor any mapping inside it is mutated.
    """
    raw = value
    if isinstance(value, Mapping):
        raw = None
        for key in ("signals", "entries", "items"):
            if isinstance(value.get(key), (list, tuple)):
                raw = value.get(key)
                break
        if raw is None and ("path" in value or "severity" in value):
            raw = [value]
    if not isinstance(raw, (list, tuple)):
        return []
    signals: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        path = _text(item.get("path")).strip()
        change = _text(item.get("change") or item.get("status") or item.get("kind")).strip()
        raw_severity = _text(item.get("severity")).strip().lower()
        severity = raw_severity if raw_severity in ("high", "medium") else "medium"
        terms: list[str] = []
        for term in _string_list(item.get("terms")):
            text = term.strip()
            if text and text not in terms:
                terms.append(text)
        matched_lines: list[dict[str, Any]] = []
        raw_lines = item.get("matched_lines")
        if isinstance(raw_lines, (list, tuple)):
            for line in raw_lines:
                if not isinstance(line, Mapping):
                    continue
                raw_number = line.get("line")
                number: int | None = None
                if isinstance(raw_number, int) and not isinstance(raw_number, bool):
                    number = raw_number
                elif isinstance(raw_number, str) and raw_number.strip().isdigit():
                    number = int(raw_number.strip())
                line_text = _text(line.get("text"))
                line_terms: list[str] = []
                for term in _string_list(line.get("terms")):
                    term_text = term.strip()
                    if term_text and term_text not in line_terms:
                        line_terms.append(term_text)
                if not (line_text or line_terms or number is not None):
                    continue
                matched_lines.append(
                    {
                        "line": number,
                        "text": line_text,
                        "terms": line_terms,
                    }
                )
                for term in line_terms:
                    if term not in terms:
                        terms.append(term)
        note = _text(item.get("note")).strip()
        # A signal must carry at least one inspectable clue: risk terms,
        # matched lines, or a note explaining why inspection was impossible.
        if not (terms or matched_lines or note):
            continue
        signals.append(
            {
                "path": path,
                "change": change,
                "change_label": CHANGE_KIND_LABELS.get(change, change),
                "severity": severity,
                "terms": terms,
                "matched_lines": matched_lines,
                "note": note,
            }
        )
    return signals


def _normalize_change_impact(value: Any) -> dict[str, Any]:
    """Normalize optional monitor_info.change_impact without assuming its shape."""
    available = isinstance(value, Mapping) and bool(value)
    info: Mapping[str, Any] = value if available else {}
    raw_summary = info.get("summary")
    if isinstance(raw_summary, (list, tuple)):
        summary = [
            text for text in (_change_item_text(item) for item in raw_summary) if text
        ]
    elif _is_text(raw_summary):
        summary = [_text(raw_summary)]
    else:
        summary = []
    model_called = (
        info.get("model_called")
        if isinstance(info.get("model_called"), bool)
        else None
    )
    ignored = _normalize_change_path_entries(info.get("ignored_changes"))
    relevant = _normalize_change_path_entries(info.get("relevant_changes"))
    documentation_signals = _normalize_documentation_signals(
        info.get("documentation_signals")
    )
    high_signals = [
        signal for signal in documentation_signals if signal["severity"] == "high"
    ]
    medium_signals = [
        signal for signal in documentation_signals if signal["severity"] == "medium"
    ]
    high_paths: list[str] = []
    medium_paths: list[str] = []
    for signal in high_signals:
        path = signal["path"]
        if path and path not in high_paths:
            high_paths.append(path)
    for signal in medium_signals:
        path = signal["path"]
        if path and path not in medium_paths:
            medium_paths.append(path)
    documentation_signal_counts = {
        "available": bool(documentation_signals),
        "total": len(documentation_signals),
        "high": len(high_signals),
        "medium": len(medium_signals),
        "high_paths": high_paths,
        "medium_paths": medium_paths,
    }
    result: dict[str, Any] = {
        "available": available,
        "summary": summary,
        "model_called": model_called,
        "model_call_reason": _text(info.get("model_call_reason")),
        "affected_claim_ids": _string_list(info.get("affected_claim_ids")),
        "reused_round_ids": _string_list(info.get("reused_round_ids")),
        "reaudited_round_ids": _string_list(info.get("reaudited_round_ids")),
        "ignored_changes": ignored,
        "relevant_changes": relevant,
        "ignored_count": len(ignored),
        "relevant_count": len(relevant),
        "documentation_signals": documentation_signals,
        "documentation_signal_counts": documentation_signal_counts,
        "lines": [],
    }
    lines: list[str] = []
    if available:
        lines.extend(summary)
        if ignored:
            lines.append(f"忽略的变更 {len(ignored)} 项：{_change_paths_summary(ignored)}。")
        if relevant:
            lines.append(f"相关变更 {len(relevant)} 项：{_change_paths_summary(relevant)}。")
    result["lines"] = lines
    return result


def _change_paths_summary(entries: list[dict[str, str]], limit: int = 5) -> str:
    bits: list[str] = []
    for entry in entries[:limit]:
        path = entry.get("path") or "（未记录路径）"
        label = entry.get("change_label") or entry.get("change") or ""
        reason = entry.get("reason") or ""
        text = path
        if label:
            text += f"（{label}）"
        if reason:
            text += f"：{reason}"
        bits.append(text)
    if len(entries) > limit:
        bits.append(f"… 共 {len(entries)} 项")
    return "；".join(bits)


def _optional_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _normalize_material_scope(value: Any) -> dict[str, Any]:
    """Normalize optional monitor_info.snapshot.material_scope."""
    available = isinstance(value, Mapping) and bool(value)
    raw: Mapping[str, Any] = value if available else {}
    profile_used = _text(raw.get("profile_used") or raw.get("profile"))
    profile_requested = _text(raw.get("profile_requested"))
    reason = _text(raw.get("reason"))
    candidate_files = _optional_int(raw.get("candidate_files"))
    candidate_bytes = _optional_int(raw.get("candidate_bytes"))
    selected_files = _optional_int(raw.get("selected_files"))
    selected_bytes = _optional_int(raw.get("selected_bytes"))
    indexed_files = _optional_int(
        raw.get("indexed_files_count", raw.get("indexed_files"))
    )
    indexed_bytes = _optional_int(raw.get("indexed_bytes"))
    required_count = _optional_int(raw.get("required_count"))
    forced_count = _optional_int(raw.get("forced_count"))
    limits = (
        dict(raw.get("limits")) if isinstance(raw.get("limits"), Mapping) else {}
    )
    indexed_by_category: list[dict[str, Any]] = []
    raw_categories = raw.get("indexed_by_category")
    if isinstance(raw_categories, Mapping):
        for category, entry in raw_categories.items():
            name = _text(category)
            if not name:
                continue
            if isinstance(entry, Mapping):
                count = _optional_int(entry.get("count"))
                size = _optional_int(entry.get("bytes"))
            else:
                count = _optional_int(entry)
                size = None
            indexed_by_category.append(
                {"category": name, "count": count, "bytes": size}
            )
    elif isinstance(raw_categories, (list, tuple)):
        for entry in raw_categories:
            if not isinstance(entry, Mapping):
                continue
            name = _text(
                entry.get("category") or entry.get("name") or entry.get("kind")
            )
            if not name:
                continue
            indexed_by_category.append(
                {
                    "category": name,
                    "count": _optional_int(entry.get("count")),
                    "bytes": _optional_int(
                        entry.get("bytes", entry.get("size"))
                    ),
                }
            )
    if not indexed_by_category and isinstance(raw.get("category_counts"), Mapping):
        for category, count in raw["category_counts"].items():
            name = _text(category)
            if name:
                indexed_by_category.append(
                    {
                        "category": name,
                        "count": _optional_int(count),
                        "bytes": None,
                    }
                )
    indexed_by_category.sort(
        key=lambda item: (
            -(item["count"] or 0),
            -(item["bytes"] or 0),
            item["category"],
        )
    )
    indexed_preview: list[dict[str, Any]] = []
    raw_preview = raw.get("indexed_preview")
    if isinstance(raw_preview, (list, tuple)):
        for entry in raw_preview[:12]:
            if not isinstance(entry, Mapping):
                continue
            path = _text(entry.get("path"))
            if not path:
                continue
            indexed_preview.append(
                {
                    "path": path,
                    "size": _optional_int(entry.get("size")),
                    "category": _text(entry.get("category")),
                    "reason": _text(entry.get("reason")),
                }
            )
    indexed_reasons = raw.get("indexed_reasons")
    indexed_reasons_view: dict[str, str] | list[str] = {}
    if isinstance(indexed_reasons, Mapping):
        indexed_reasons_view = {
            _text(key): _text(entry)
            for key, entry in indexed_reasons.items()
            if _text(key)
        }
    elif isinstance(indexed_reasons, (list, tuple)):
        indexed_reasons_view = [
            _text(entry) for entry in indexed_reasons if _text(entry)
        ]
    lines: list[str] = []
    if available:
        def count_text(value: int | None) -> str:
            return "未记录" if value is None else str(value)

        def bytes_text(value: int | None) -> str:
            if value is None:
                return "未记录"
            if value >= 1024 * 1024:
                return f"{value / (1024 * 1024):.2f} MiB"
            if value >= 1024:
                return f"{value / 1024:.1f} KiB"
            return f"{value} B"

        if profile_requested or profile_used:
            text = "材料范围："
            if profile_requested and profile_used and profile_requested != profile_used:
                text += f"请求 profile {profile_requested}，实际使用 {profile_used}"
            else:
                text += f"profile {profile_used or profile_requested}"
            if reason:
                text += f"（{reason}）"
            lines.append(text + "。")
        if candidate_files is not None or selected_files is not None:
            lines.append(
                "候选 "
                f"{count_text(candidate_files)} 个文件 / {bytes_text(candidate_bytes)}，"
                f"纳入快照 {count_text(selected_files)} 个文件 / {bytes_text(selected_bytes)}"
                + (
                    f"，仅索引 {indexed_files} 个文件 / {bytes_text(indexed_bytes)}"
                    if indexed_files
                    else ""
                )
                + "。"
            )
        if indexed_by_category:
            top = indexed_by_category[:4]
            bits = [
                f"{item['category']} {item['count'] if item['count'] is not None else '未记录'}"
                for item in top
            ]
            if len(indexed_by_category) > len(top):
                bits.append(f"… 共 {len(indexed_by_category)} 类")
            lines.append("仅索引类别：" + "、".join(bits) + "。")
        if indexed_preview:
            lines.append(
                "仅索引样例："
                + "、".join(item["path"] for item in indexed_preview[:4])
                + (f" 等 {len(indexed_preview)} 项" if len(indexed_preview) > 4 else "")
                + "（完整列表见 snapshot/pack.json）。"
            )
        if required_count is not None or forced_count is not None:
            bits = []
            if required_count is not None:
                bits.append(f"必需文件 {required_count} 个")
            if forced_count is not None:
                bits.append(f"强制纳入 {forced_count} 个")
            lines.append("范围规则：" + "、".join(bits) + "。")
        elif reason or indexed_files:
            lines.append(
                "材料范围："
                + (reason or "按材料范围策略选择")
                + (
                    f"；仅索引 {indexed_files} 个文件 / {bytes_text(indexed_bytes)}"
                    if indexed_files
                    else ""
                )
                + "。"
            )
    return {
        "available": available,
        "profile_used": profile_used,
        "profile_requested": profile_requested,
        "reason": reason,
        "candidate_files": candidate_files,
        "candidate_bytes": candidate_bytes,
        "selected_files": selected_files,
        "selected_bytes": selected_bytes,
        "indexed_files_count": indexed_files,
        "indexed_bytes": indexed_bytes,
        "indexed_only": bool(indexed_files),
        "indexed_by_category": indexed_by_category,
        "indexed_preview": indexed_preview,
        "indexed_reasons": indexed_reasons_view,
        "limits": limits,
        "required_count": required_count,
        "forced_count": forced_count,
        "lines": lines,
    }


def _normalize_storage(snapshot: Any) -> dict[str, Any]:
    """Normalize optional snapshot.dedup storage statistics."""
    raw = snapshot.get("dedup") if isinstance(snapshot, Mapping) else None
    available = isinstance(raw, Mapping) and bool(raw)
    info: Mapping[str, Any] = raw if available else {}
    enabled = info.get("enabled") if isinstance(info.get("enabled"), bool) else None
    storage: dict[str, Any] = {
        "available": available,
        "enabled": enabled,
        "objects_new": _optional_int(info.get("objects_new")),
        "objects_reused": _optional_int(info.get("objects_reused")),
        "unique_objects": _optional_int(info.get("unique_objects")),
        "files_linked": _optional_int(info.get("files_linked")),
        "files_copied": _optional_int(info.get("files_copied")),
        "bytes_new": _optional_int(info.get("bytes_new")),
        "bytes_written": _optional_int(info.get("bytes_written")),
        "bytes_avoided": _optional_int(info.get("bytes_avoided")),
        "hardlink_probe": (
            dict(info.get("hardlink_probe"))
            if isinstance(info.get("hardlink_probe"), Mapping)
            else None
        ),
        "fallback": bool(info.get("fallback")) if available else False,
        "fallback_reason": _text(info.get("fallback_reason")),
        "lines": [],
    }
    lines: list[str] = []
    if available:
        if enabled is False:
            lines.append("快照存储：未启用内容去重。")
        else:
            bits: list[str] = []
            if storage["objects_new"] is not None:
                bits.append(f"新对象 {storage['objects_new']}")
            if storage["objects_reused"] is not None:
                bits.append(f"复用对象 {storage['objects_reused']}")
            if storage["files_linked"] is not None:
                bits.append(f"硬链接 {storage['files_linked']}")
            if storage["files_copied"] is not None:
                bits.append(f"复制 {storage['files_copied']}")
            if storage["bytes_new"] is not None:
                bits.append(f"新对象字节 {storage['bytes_new']}")
            if storage["bytes_avoided"] is not None:
                bits.append(f"避免写入字节 {storage['bytes_avoided']}")
            text = "快照存储：按内容去重" + (f"（{'、'.join(bits)}）" if bits else "")
            if storage["fallback"]:
                text += "；已回退为复制"
                if storage["fallback_reason"]:
                    text += f"（{storage['fallback_reason']}）"
            lines.append(text + "。")
    storage["lines"] = lines
    return storage


def _build_monitor(monitor_info: Any) -> dict[str, Any]:
    info: Mapping[str, Any] = (
        monitor_info if isinstance(monitor_info, Mapping) else {}
    )
    available = bool(info)
    run_index: Any = info.get("run_index")
    if isinstance(run_index, bool):
        run_index = None
    elif isinstance(run_index, str) and run_index.strip().isdigit():
        run_index = int(run_index.strip())
    elif not isinstance(run_index, int):
        run_index = None

    is_first_run: bool | None
    if isinstance(info.get("is_first_run"), bool):
        is_first_run = info["is_first_run"]
    elif run_index == 1:
        is_first_run = True
    elif run_index is not None and run_index > 1:
        is_first_run = False
    elif "previous_run" in info and info.get("previous_run") is None:
        is_first_run = True
    else:
        is_first_run = None

    new_round_ids = _string_list(info.get("new_round_ids"))
    changed_files = _string_list(info.get("changed_files"))
    affected_round_ids = _string_list(info.get("affected_round_ids"))
    reused_round_ids = _string_list(info.get("reused_round_ids"))
    raw_incremental = info.get("incremental_audit")
    incremental_flag = raw_incremental if isinstance(raw_incremental, bool) else None
    incremental_active = incremental_flag is True or bool(reused_round_ids)
    changes = _normalize_changes(info.get("changes_since_previous"))
    round_inference = _normalize_round_inference(info.get("round_inference"))

    reused_audit = info.get("reused_audit")
    check_only = info.get("check_only")
    force_audit = info.get("force_audit")
    reused_audit = reused_audit if isinstance(reused_audit, bool) else None
    check_only = check_only if isinstance(check_only, bool) else None
    force_audit = force_audit if isinstance(force_audit, bool) else None
    if check_only:
        audit_mode = "check-only：仅检查证据与快照，未重新审计"
    elif force_audit:
        audit_mode = "强制重新审计"
    elif incremental_active:
        audit_mode = "增量审计：复用既有轮次，仅审计新增轮次"
    elif reused_audit:
        audit_mode = "复用既有审计记录，未重新审计"
    elif reused_audit is False:
        audit_mode = "已重新运行审计"
    else:
        audit_mode = ""

    agent = _monitor_scalar(info.get("agent"))

    raw_snapshot = info.get("snapshot")
    snapshot = raw_snapshot if isinstance(raw_snapshot, Mapping) else None
    change_impact = _normalize_change_impact(info.get("change_impact"))
    raw_material_scope = None
    if isinstance(snapshot, Mapping):
        raw_material_scope = snapshot.get("material_scope")
    if raw_material_scope is None:
        raw_material_scope = info.get("material_scope")
    material_scope = _normalize_material_scope(raw_material_scope)
    storage = _normalize_storage(snapshot)
    snapshot_short = ""
    snapshot_time = ""
    snapshot_summary = ""
    if snapshot:
        fingerprint = _text(snapshot.get("fingerprint"))
        case_id = _text(snapshot.get("case_id"))
        snapshot_short = fingerprint[:12] if fingerprint else case_id
        snapshot_time = _text(snapshot.get("created_at") or snapshot.get("generated_at"))
        file_count = snapshot.get("file_count")
        snapshot_bits = []
        if snapshot_short:
            snapshot_bits.append(f"快照 {snapshot_short}")
        if isinstance(file_count, int) and not isinstance(file_count, bool):
            snapshot_bits.append(f"{file_count} 个文件")
        if snapshot_time:
            snapshot_bits.append(snapshot_time)
        snapshot_summary = "快照：" + " · ".join(snapshot_bits) if snapshot_bits else ""
    previous_run = info.get("previous_run")
    previous_summary = ""
    if isinstance(previous_run, Mapping):
        previous_bits = []
        prev_index = previous_run.get("run_index")
        if prev_index is not None:
            previous_bits.append(f"第 {_monitor_scalar(prev_index)} 次")
        prev_time = _text(previous_run.get("generated_at") or previous_run.get("created_at"))
        if prev_time:
            previous_bits.append(prev_time)
        if previous_bits:
            previous_summary = "上次运行：" + " · ".join(previous_bits)
    elif _is_text(previous_run):
        previous_summary = f"上次运行：{previous_run}"

    run_label = ""
    if available:
        if is_first_run is True:
            run_label = "首次监测"
        elif is_first_run is False:
            run_label = "自上次监测"
        else:
            run_label = "监测信息"

    summary: list[str] = []
    if available:
        if incremental_active:
            incremental_bits: list[str] = []
            if reused_round_ids:
                incremental_bits.append(
                    f"复用旧 {len(reused_round_ids)} 轮（{_join_ids(reused_round_ids)}）"
                )
            else:
                incremental_bits.append("复用既有轮次（未记录轮次编号）")
            if new_round_ids:
                incremental_bits.append(
                    f"仅审计新增 {len(new_round_ids)} 轮（{_join_ids(new_round_ids)}）"
                )
            else:
                incremental_bits.append("未记录新增轮次")
            summary.append("增量审计：" + "，".join(incremental_bits) + "。")
        if is_first_run is True:
            first = "首次监测运行"
            if run_index is not None:
                first += f"（第 {run_index} 次）"
            first += "：没有上次运行可比较。"
            summary.append(first)
        elif is_first_run is False or run_index is not None or changes.get("present"):
            bits = []
            if new_round_ids:
                bits.append(
                    f"新增 {len(new_round_ids)} 轮（{_join_ids(new_round_ids)}）"
                )
            if changed_files:
                shown = "、".join(changed_files[:5])
                if len(changed_files) > 5:
                    shown += f" 等（共 {len(changed_files)} 个）"
                bits.append(f"变更 {len(changed_files)} 个文件（{shown}）")
            if affected_round_ids:
                bits.append(
                    f"受影响既有轮次 {len(affected_round_ids)} 个（{_join_ids(affected_round_ids)}）"
                )
            if bits:
                summary.append("自上次监测：" + "；".join(bits) + "。")
            elif is_first_run is False:
                summary.append(
                    "自上次监测：未记录新增轮次、文件变更或受影响的既有轮次。"
                )
        if changes.get("present"):
            shown = "；".join(changes["items"][:5])
            if len(changes["items"]) > 5:
                shown += "；…"
            summary.append(f"自上次监测的变化记录：{shown}。")
        inference = _monitor_summary(
            {
                "available": True,
                "round_inference": round_inference,
                # The incremental line above already states the audit mode.
                "audit_mode": "" if incremental_active else audit_mode,
                "snapshot_summary": snapshot_summary,
                "previous_run_summary": previous_summary,
            }
        )
        if inference:
            summary.append(inference + "。")
        if agent:
            summary.append(f"审计智能体：{agent}。")
        if not summary:
            summary.append("已提供监测信息，但没有可显示的新增轮次、变更或运行标签。")

    monitor: dict[str, Any] = {
        "available": available,
        "is_first_run": is_first_run,
        "run_index": run_index,
        "run_id": _text(info.get("run_id")),
        "generated_at": _text(info.get("generated_at")),
        "monitor_version": _text(info.get("monitor_version")),
        "new_round_ids": new_round_ids,
        "new_round_count": len(new_round_ids),
        "incremental_audit": incremental_active,
        "reused_round_ids": reused_round_ids,
        "reused_round_count": len(reused_round_ids),
        "changed_files": changed_files,
        "changed_file_count": len(changed_files),
        "affected_round_ids": affected_round_ids,
        "affected_round_count": len(affected_round_ids),
        "changes_since_previous": changes,
        "round_inference": round_inference,
        "round_inference_summary": (
            _monitor_summary({"available": True, "round_inference": round_inference})
            if round_inference
            else ""
        ),
        "reused_audit": reused_audit,
        "check_only": check_only,
        "force_audit": force_audit,
        "audit_mode": audit_mode,
        "agent": agent,
        "snapshot": snapshot,
        "snapshot_short": snapshot_short,
        "snapshot_time": snapshot_time,
        "snapshot_summary": snapshot_summary,
        "previous_run": previous_run if isinstance(previous_run, Mapping) else None,
        "previous_run_summary": previous_summary,
        "change_impact": change_impact,
        "material_scope": material_scope,
        "storage": storage,
        "summary": summary,
        "headline": summary[0] if summary else "",
        "run_label": run_label,
        "note": (
            ""
            if available
            else "未提供监测运行信息，无法比较上次监测；以下内容只基于当前审计记录。"
        ),
    }
    return monitor


# ---------------------------------------------------------------------------
# Attention
# ---------------------------------------------------------------------------


def _verification_attention(
    status: Mapping[str, Any],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for failure in status.get("failures") or []:
        if not isinstance(failure, Mapping):
            continue
        kind = failure.get("kind")
        round_id = _text(failure.get("round_id"))
        if kind == "l3_group":
            group_status = _text(failure.get("status")) or "failed"
            topic = {
                "failed": "未通过",
                "ambiguous": "无法判定",
                "unsupported": "无法机械核验",
            }.get(group_status, group_status)
            severity = "critical" if group_status == "failed" else "warning"
            check_id = _text(failure.get("check_id") or failure.get("id"))
            statement = _text(failure.get("statement"))
            failing = [
                item
                for item in (failure.get("failing_assertions") or failure.get("assertions") or [])
                if isinstance(item, Mapping)
            ]
            label = f"“{check_id}”" if check_id else ""
            text = (
                f"第 {round_id} 轮 L3 数值断言{label}{topic}"
                if round_id
                else f"L3 数值断言{label}{topic}"
            )
            if statement:
                text += f"：{statement}"
            text += "。"
            if failing:
                text += f"原因：{_assertion_list(failing)}。"
            else:
                text += "该组没有可用的断言结果。"
            items.append(
                _attention_item(
                    "l3_failed" if group_status == "failed" else f"l3_{group_status}",
                    "evidence_conflict",
                    severity,
                    text,
                    round_id=round_id,
                    check_id=check_id,
                    failure_status=group_status,
                )
            )
        elif kind == "l2_locator":
            source = "主张变化" if failure.get("source") == "claim_change" else "轮次"
            claim_id = _text(failure.get("claim_id"))
            claim_bit = f"（主张 {claim_id}）" if claim_id else ""
            prefix = f"第 {round_id} 轮" if round_id else ""
            path = _text(failure.get("path"))
            locator = _text(failure.get("locator"))
            reason = _text(failure.get("reason")) or "未记录"
            text = (
                f"{prefix}{source}引用定位失败{claim_bit}："
                f"{path} [{locator}]；原因：{reason}。"
            )
            items.append(
                _attention_item(
                    "l2_failed",
                    "evidence_conflict",
                    "critical",
                    text,
                    round_id=round_id,
                    claim_id=claim_id,
                    path=path,
                    locator=locator,
                )
            )
        elif kind == "evidence_file_error":
            message = _text(failure.get("message"))
            items.append(
                _attention_item(
                    "evidence_file_error",
                    "evidence_conflict",
                    "critical",
                    f"证据文件错误：{message}。",
                    round_id=round_id,
                )
            )
        elif kind == "value_error":
            items.append(
                _attention_item(
                    "value_error",
                    "evidence_conflict",
                    "critical",
                    f"数值核验无法运行：{_text(failure.get('message'))}。",
                )
            )
        elif kind == "integrity_error":
            items.append(
                _attention_item(
                    "verification_integrity",
                    "evidence_conflict",
                    "critical",
                    f"核验报告完整性问题：{_text(failure.get('message'))}。",
                )
            )
    return items


def _monitor_attention(monitor: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Scoping / monitoring uncertainty only; never research-direction advice."""
    items: list[dict[str, Any]] = []
    scope = monitor.get("material_scope")
    if isinstance(scope, Mapping) and scope.get("available"):
        indexed = scope.get("indexed_files_count")
        if isinstance(indexed, int) and not isinstance(indexed, bool) and indexed > 0:
            selected = scope.get("selected_files")
            candidates = scope.get("candidate_files")
            indexed_bytes = scope.get("indexed_bytes")
            size_text = (
                f"（{indexed_bytes} 字节）"
                if isinstance(indexed_bytes, int) and not isinstance(indexed_bytes, bool)
                else ""
            )
            coverage_bits: list[str] = []
            if isinstance(selected, int) and not isinstance(selected, bool):
                coverage_bits.append(f"已选入 {selected} 个文件")
            if isinstance(candidates, int) and not isinstance(candidates, bool):
                coverage_bits.append(f"候选 {candidates} 个文件")
            text = (
                f"材料范围：{indexed} 个候选文件{size_text}仅索引、未纳入本次快照；"
                + ("，".join(coverage_bits) + "；" if coverage_bits else "")
                + "证据核验与审计结论只覆盖已选入的文件。"
            )
            reason = _text(scope.get("reason"))
            if reason:
                text += f"范围说明：{reason}。"
            items.append(
                _attention_item(
                    "material_scope_indexed",
                    "monitoring",
                    "info",
                    text,
                    indexed_files_count=indexed,
                )
            )
    impact = monitor.get("change_impact")
    if isinstance(impact, Mapping) and impact.get("available"):
        relevant = impact.get("relevant_changes") or []
        reaudited = impact.get("reaudited_round_ids") or []
        if (
            isinstance(relevant, list)
            and relevant
            and impact.get("model_called") is False
            and not reaudited
        ):
            paths = [
                _text(entry.get("path")) if isinstance(entry, Mapping) else _text(entry)
                for entry in relevant
            ]
            paths = [path for path in paths if path]
            text = (
                f"监测变化：记录了 {len(relevant)} 项相关变更"
                + (f"（{_join_ids(paths)}）" if paths else "")
                + "，但本次未调用模型，也未列出重新审计轮次；"
                "相关审计结论可能尚未覆盖这些变更，需核对变更影响记录。"
            )
            items.append(
                _attention_item(
                    "change_impact_unreaudited",
                    "monitoring",
                    "warning",
                    text,
                )
            )
    items.extend(_documentation_signal_attention(impact))
    return items


def _documentation_signal_attention(
    impact: Any,
) -> list[dict[str, Any]]:
    """Attention items for ignored/unmapped documentation risk signals.

    This is monitoring uncertainty, not a semantic verdict: no model call or
    re-audit has verified the text.  High risk maps to a warning, medium risk
    to info.  Items never claim the potential retraction/error is true.
    """
    if not isinstance(impact, Mapping):
        return []
    signals = impact.get("documentation_signals")
    if isinstance(signals, Mapping):
        signals = signals.get("signals")
    if not isinstance(signals, (list, tuple)):
        return []
    normalized = [item for item in signals if isinstance(item, Mapping)]
    items: list[dict[str, Any]] = []
    for severity, attention_severity, severity_label in (
        ("high", "warning", "高风险"),
        ("medium", "info", "中风险"),
    ):
        group = [item for item in normalized if item.get("severity") == severity]
        if not group:
            continue
        paths: list[str] = []
        terms: list[str] = []
        for signal in group:
            path = _text(signal.get("path"))
            if path and path not in paths:
                paths.append(path)
            for term in _string_list(signal.get("terms")):
                term_text = term.strip()
                if term_text and term_text not in terms:
                    terms.append(term_text)
        path_text = _join_ids(paths, limit=5) if paths else "（未记录路径）"
        if terms:
            term_text = _join_ids(terms, limit=10)
            if severity == "high":
                hit_text = f"新增行命中可能影响语义的高风险词/短语：{term_text}。"
            else:
                hit_text = f"新增行命中需人工核对的中风险词/短语：{term_text}。"
        else:
            hit_text = (
                f"新增内容未能读取检查（整体判定：{severity_label}）。"
            )
        text = (
            f"未映射文档发生变更：{path_text}。{hit_text}"
            "本次未调用模型，也未重新审计；这些只是文本线索，"
            "不代表相关语义结论成立，也不构成 Roundweft 的判断。"
            "请人工核对原文；如确属实质性修改，可使用 strict/full 重新审计。"
        )
        items.append(
            _attention_item(
                "unmapped_documentation_risk",
                "monitoring",
                attention_severity,
                text,
                signal_severity=severity,
                signal_paths=paths,
                signal_terms=terms,
                signal_count=len(group),
            )
        )
    return items


def _build_attention(
    rounds: list[Mapping[str, Any]],
    claims: list[Mapping[str, Any]],
    effects: Mapping[str, Mapping[str, Any]],
    thread_names: Mapping[str, str],
    latest: Mapping[str, Mapping[str, Any]],
    warnings: list[Mapping[str, Any]],
    status: Mapping[str, Any],
    monitor: Mapping[str, Any] | None = None,
    monitor_check_only: bool = False,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    items.extend(_verification_attention(status))
    items.extend(_monitor_attention(monitor or {}))

    if status.get("stale"):
        reasons = "；".join(_text(reason) for reason in status.get("stale_reasons") or [])
        items.append(
            _attention_item(
                "stale_verification",
                "reaudit",
                "warning",
                f"核验结果与当前审计记录不一致，需要重新运行核验：{reasons or '记录不一致'}。",
            )
        )
    drift = status.get("drift")
    if isinstance(drift, Mapping) and drift.get("needs_reaudit"):
        parts: list[str] = []
        check_only_stale = bool(drift.get("check_only_stale")) or (
            monitor_check_only and bool(drift.get("needs_reaudit"))
        )
        if check_only_stale:
            parts.append("仅检查（check-only）快照与当前证据不一致")
        changed_files = list(drift.get("changed_files") or [])
        removed_files = list(drift.get("removed_files") or [])
        affected_round_ids = list(drift.get("affected_round_ids") or [])
        if changed_files:
            shown = "、".join(changed_files[:5])
            if len(changed_files) > 5:
                shown += f" 等（共 {len(changed_files)} 个）"
            parts.append(f"变更文件 {len(changed_files)} 个（{shown}）")
        if removed_files:
            shown = "、".join(removed_files[:5])
            if len(removed_files) > 5:
                shown += f" 等（共 {len(removed_files)} 个）"
            parts.append(f"移除文件 {len(removed_files)} 个（{shown}）")
        if affected_round_ids:
            parts.append(f"受影响既有轮次：{_join_ids(affected_round_ids)}")
        if _is_text(drift.get("reason")):
            parts.append(f"监测说明：{drift['reason']}")
        if not parts:
            parts.append("证据基线状态记录为 changed")
        items.append(
            _attention_item(
                "evidence_drift",
                "reaudit",
                "critical" if check_only_stale else "warning",
                "证据基线已变化，需重新审计：" + "；".join(parts) + "。",
                round_ids=affected_round_ids,
                changed_files=changed_files,
                check_only_stale=check_only_stale,
            )
        )

    claim_index = {
        _text(claim.get("id")): claim
        for claim in claims
        if _is_text(claim.get("id"))
    }
    for warning in warnings:
        if not isinstance(warning, Mapping):
            continue
        round_id = _text(warning.get("round_id"))
        claim_id = _text(warning.get("claim_id"))
        code = _text(warning.get("code"))
        base = WARNING_CODE_TEXT.get(code) or _text(warning.get("message")) or "方向与结构化状态存在张力"
        text = f"第 {round_id} 轮主张 {claim_id} 的方向提醒：{base}。"
        items.append(
            _attention_item(
                "claim_warning",
                "claim_uncertainty",
                "warning",
                text,
                round_id=round_id,
                claim_id=claim_id,
                detail=_text(warning.get("message")),
            )
        )

    for claim in claims:
        claim_id = _text(claim.get("id"))
        entry = latest.get(claim_id)
        if entry is None:
            continue
        after = entry.get("after") or {}
        state = _text(after.get("evidence"))
        if state not in ("insufficient", "contested", "mixed"):
            continue
        thread_name = _claim_thread_name(thread_names, claim.get("thread_id"))
        round_id = _text(entry.get("round_id"))
        label = EVIDENCE_LABELS.get(state, state)
        statement = _text(claim.get("statement"))
        where = f"第 {round_id} 轮" if round_id else "最近一次记录"
        text = (
            f"主张 {claim_id}（线程“{thread_name}”）最新证据状态为“{label}”"
            f"（{where}）。这是记录中的证据状态，不等于主张为假，需研究者复核。"
        )
        if statement:
            text += f"主张原文：{statement}"
        items.append(
            _attention_item(
                f"claim_evidence_{state}",
                "claim_uncertainty",
                "warning",
                text,
                round_id=round_id,
                claim_id=claim_id,
                thread_id=_text(claim.get("thread_id")),
                evidence_state=state,
            )
        )

    if status.get("status") == "not_run":
        coverage = status.get("l3_coverage") or {}
        declared_groups = status.get("declared_groups", 0)
        uncovered = list(coverage.get("uncovered_round_ids") or [])
        covered = coverage.get("covered_rounds", 0)
        total = coverage.get("total_rounds", 0)
        if declared_groups:
            text = (
                f"未运行证据核验：审计记录声明了 {declared_groups} 组 L3 数值断言"
                f"（覆盖 {covered}/{total} 轮），但尚未执行；"
                "引用数值是否仍与当前文件一致无法确认。"
            )
        else:
            text = (
                "未运行证据核验，且审计记录未声明任何 L3 数值断言"
                f"（覆盖 0/{total} 轮）；引用数值是否仍与当前文件一致无法确认。"
            )
        items.append(
            _attention_item(
                "verification_not_run",
                "coverage_gap",
                "warning",
                text,
                round_ids=uncovered,
                declared_groups=declared_groups,
            )
        )
    else:
        coverage = status.get("l3_coverage") or {}
        uncovered = list(coverage.get("uncovered_round_ids") or [])
        if uncovered:
            text = (
                f"L3 数值核验仅覆盖 {coverage.get('covered_rounds', 0)}/"
                f"{coverage.get('total_rounds', 0)} 轮（{coverage.get('percent', 0)}%），"
                f"尚未核验 {len(uncovered)} 轮：{_join_ids(uncovered)}。"
                "未覆盖轮次不视为核验通过，也不等于主张为假。"
            )
            items.append(
                _attention_item(
                    "l3_coverage_gap",
                    "coverage_gap",
                    "warning",
                    text,
                    round_ids=uncovered,
                    uncovered_round_count=len(uncovered),
                )
            )
        l2 = status.get("l2") or {}
        coarse = [
            entry
            for entry in l2.get("non_verified") or []
            if isinstance(entry, Mapping) and entry.get("status") != "failed"
        ]
        if coarse:
            counts = Counter(_text(entry.get("status")) for entry in coarse)
            coarse_ids: list[str] = []
            for entry in coarse:
                round_id = _text(entry.get("round_id"))
                if round_id and round_id not in coarse_ids:
                    coarse_ids.append(round_id)
            breakdown = "、".join(
                f"{label} {counts[key]}"
                for key, label in (
                    ("whole_file", "整文件"),
                    ("partial", "部分"),
                    ("unparsed", "无法解析"),
                )
                if counts.get(key)
            )
            text = (
                f"L2 有 {len(coarse)} 个引用只做到{breakdown}定位，不能算精确核验"
                + (f"；涉及轮次：{_join_ids(coarse_ids)}" if coarse_ids else "")
                + "。"
            )
            items.append(
                _attention_item(
                    "l2_coarse_locators",
                    "coverage_gap",
                    "warning",
                    text,
                    round_ids=coarse_ids,
                    coarse_count=len(coarse),
                )
            )

    if not rounds:
        items.append(
            _attention_item(
                "no_audited_rounds",
                "coverage_gap",
                "info",
                "审计记录尚无已审计轮次，L3 数值断言没有可覆盖的轮次。",
            )
        )

    items.sort(key=lambda item: SEVERITY_ORDER.get(item.get("severity", "info"), 3))
    return items


# ---------------------------------------------------------------------------
# Direction
# ---------------------------------------------------------------------------


def _build_direction(
    rounds: list[Mapping[str, Any]],
    threads: list[Mapping[str, Any]],
    claims: list[Mapping[str, Any]],
    effects: Mapping[str, Mapping[str, Any]],
    claim_map: Mapping[str, Mapping[str, Any]],
    thread_names: Mapping[str, str],
) -> dict[str, Any]:
    claim_thread: dict[str, str] = {}
    for claim in claims:
        claim_id = claim.get("id")
        if _is_text(claim_id):
            claim_thread[claim_id] = _text(claim.get("thread_id"))

    thread_claims: dict[str, list[str]] = {}
    for claim in claims:
        claim_id = claim.get("id")
        if _is_text(claim_id):
            thread_claims.setdefault(_text(claim.get("thread_id")), []).append(claim_id)

    involved: dict[str, list[str]] = {}
    for thread in threads:
        thread_id = _text(thread.get("id"))
        involved[thread_id] = []
    for round_item in rounds:
        round_id = _round_id(round_item)
        for thread_id in _round_thread_ids(round_item):
            involved.setdefault(thread_id, [])
            if round_id not in involved[thread_id]:
                involved[thread_id].append(round_id)

    changes_by_thread: dict[str, list[dict[str, Any]]] = {}
    for round_item in rounds:
        round_id = _round_id(round_item)
        for change in _round_changes(round_item):
            claim_id = _text(change.get("claim_id"))
            thread_id = claim_thread.get(claim_id, "")
            before = change.get("before") if isinstance(change.get("before"), Mapping) else {}
            after = change.get("after") if isinstance(change.get("after"), Mapping) else {}
            change_type = _text(change.get("change"))
            changes_by_thread.setdefault(thread_id, []).append(
                {
                    "round_id": round_id,
                    "claim_id": claim_id,
                    "change": change_type,
                    "change_label": CHANGE_LABELS.get(change_type, change_type),
                    "evidence_before": _text(before.get("evidence")),
                    "evidence_after": _text(after.get("evidence")),
                }
            )

    thread_rows: list[dict[str, Any]] = []
    for index, thread in enumerate(threads):
        thread_id = _text(thread.get("id"))
        name = _text(thread.get("name")) or thread_id
        claim_ids = thread_claims.get(thread_id, [])
        thread_changes = changes_by_thread.get(thread_id, [])
        change_round_ids: list[str] = []
        for entry in thread_changes:
            if entry["round_id"] and entry["round_id"] not in change_round_ids:
                change_round_ids.append(entry["round_id"])
        thread_rows.append(
            {
                "thread_id": thread_id,
                "thread_name": name,
                "index": index,
                "claim_ids": claim_ids,
                "claim_count": len(claim_ids),
                "rounds_involved": list(involved.get(thread_id, [])),
                "rounds_involved_count": len(involved.get(thread_id, [])),
                "change_round_ids": change_round_ids,
                "claim_change_count": len(thread_changes),
                "claim_changes": thread_changes,
            }
        )
    # Claim changes on claims that name a thread not declared in `threads` are
    # still recorded under an empty/unknown thread id; surface them so nothing
    # silently disappears.  They become a synthetic thread row only when they
    # have changes and no declared row took them.
    declared_ids = {row["thread_id"] for row in thread_rows}
    for thread_id, thread_changes in changes_by_thread.items():
        if thread_id in declared_ids or not thread_changes:
            continue
        change_round_ids: list[str] = []
        for entry in thread_changes:
            if entry["round_id"] and entry["round_id"] not in change_round_ids:
                change_round_ids.append(entry["round_id"])
        thread_rows.append(
            {
                "thread_id": thread_id,
                "thread_name": thread_names.get(thread_id, thread_id or "未标注线程"),
                "index": len(thread_rows),
                "claim_ids": thread_claims.get(thread_id, []),
                "claim_count": len(thread_claims.get(thread_id, [])),
                "rounds_involved": list(involved.get(thread_id, [])),
                "rounds_involved_count": len(involved.get(thread_id, [])),
                "change_round_ids": change_round_ids,
                "claim_change_count": len(thread_changes),
                "claim_changes": thread_changes,
            }
        )

    main_threads = [row for row in thread_rows if row["claim_change_count"] > 0]
    main_threads.sort(
        key=lambda row: (
            -row["claim_change_count"],
            -row["rounds_involved_count"],
            row["index"],
        )
    )
    side_branches = [
        row
        for row in thread_rows
        if row["rounds_involved_count"] > 0 and row["claim_change_count"] == 0
    ]
    for row in main_threads:
        row.pop("index", None)
    for row in side_branches:
        row.pop("index", None)

    low_yield_runs = _low_yield_runs(rounds, effects)
    suffix: list[dict[str, Any]] = []
    for round_item in reversed(rounds):
        marker = _low_yield_round(round_item, effects)
        if marker is None:
            break
        suffix.append(marker)
    suffix.reverse()
    stalled_run: dict[str, Any] | None = None
    if len(suffix) >= 2:
        stalled_run = {
            "round_ids": [entry["round_id"] for entry in suffix],
            "round_count": len(suffix),
            "labels": [entry["label"] for entry in suffix],
            "tones": [entry["tone"] for entry in suffix],
            "note": (
                "最近连续 "
                f"{len(suffix)} 轮没有记录主张状态变化，且主标签为"
                f"“{'、'.join(entry['label'] for entry in suffix)}”；"
                "这只说明记录层面没有状态变化，可能对应复现、稳健性检验、阴性结果、"
                "材料整理或其他活动，不构成停滞、低效或方向判断，需结合原文与证据判断。"
            ),
        }

    recent = rounds[-RECENT_WINDOW:]
    recent_new_claims: list[dict[str, Any]] = []
    for round_item in recent:
        round_id = _round_id(round_item)
        for change in _round_changes(round_item):
            if change.get("change") != "introduced":
                continue
            claim_id = _text(change.get("claim_id"))
            claim = claim_map.get(claim_id, {})
            thread_id = _text(claim.get("thread_id"))
            recent_new_claims.append(
                {
                    "claim_id": claim_id,
                    "statement": _text(claim.get("statement")),
                    "round_id": round_id,
                    "thread_id": thread_id,
                    "thread_name": thread_names.get(thread_id, thread_id),
                    "change": "introduced",
                }
            )

    recent_expand_ids = [
        _round_id(round_item)
        for round_item in recent
        if _primary_tone(round_item, effects) == "expand"
    ]
    expand_dominant = (
        len(recent) >= 2
        and len(recent_expand_ids) >= 2
        and len(recent_expand_ids) * 2 > len(recent)
    )
    if recent:
        if expand_dominant:
            expand_note = (
                f"最近 {len(recent)} 轮中有 {len(recent_expand_ids)} 轮主标签为“拓展”"
                f"（{_join_ids(recent_expand_ids)}），呈近期拓展为主的结构性模式；"
                "拓展可能是对研究问题的正常展开，不构成优劣判断。"
            )
        else:
            expand_note = (
                f"最近 {len(recent)} 轮中主标签为“拓展”的有 {len(recent_expand_ids)} 轮，"
                "未形成多数。"
            )
    else:
        expand_note = "尚无已审计轮次。"
    recent_expand_pattern = {
        "window": len(recent),
        "expand_round_ids": recent_expand_ids,
        "count": len(recent_expand_ids),
        "dominant": expand_dominant,
        "note": expand_note,
    }

    signals: list[dict[str, Any]] = []
    if main_threads:
        shown = main_threads[:3]
        parts = []
        for row in shown:
            rounds_text = (
                f"，变化涉及轮次 {_join_ids(row['change_round_ids'])}"
                if row["change_round_ids"]
                else ""
            )
            parts.append(
                f"“{row['thread_name']}”{row['claim_change_count']} 次主张状态变化"
                f"{rounds_text}"
            )
        text = "记录中的主张状态变化主要落在：" + "；".join(parts) + "。"
        if len(main_threads) > len(shown):
            text += f"另有 {len(main_threads) - len(shown)} 个线程也有主张变化。"
        round_ids: list[str] = []
        for row in main_threads:
            for round_id in row["change_round_ids"]:
                if round_id and round_id not in round_ids:
                    round_ids.append(round_id)
        signals.append(
            {
                "kind": "main_threads",
                "text": text,
                "thread_ids": [row["thread_id"] for row in main_threads],
                "claim_ids": [
                    claim_id for row in main_threads for claim_id in row["claim_ids"]
                ],
                "round_ids": round_ids,
            }
        )
    if side_branches:
        parts = []
        for row in side_branches:
            parts.append(
                f"“{row['thread_name']}”（轮次 {_join_ids(row['rounds_involved'])}，"
                f"{row['claim_count']} 条主张）"
            )
        signals.append(
            {
                "kind": "side_branches",
                "text": (
                    "有以下线程参与了轮次，但没有记录任何主张状态变化："
                    + "；".join(parts)
                    + "。分支生长属于正常探索；没有记录主张变化不等于没有进展或低效，"
                    "需结合记录判断。"
                ),
                "thread_ids": [row["thread_id"] for row in side_branches],
                "claim_ids": [
                    claim_id for row in side_branches for claim_id in row["claim_ids"]
                ],
                "round_ids": [
                    round_id
                    for row in side_branches
                    for round_id in row["rounds_involved"]
                ],
            }
        )
    if stalled_run:
        signals.append(
            {
                "kind": "stalled_run",
                "text": stalled_run["note"],
                "round_ids": list(stalled_run["round_ids"]),
                "thread_ids": [],
                "claim_ids": [],
            }
        )
    if recent_new_claims:
        parts = []
        for entry in recent_new_claims:
            thread_text = f"，{entry['thread_name']}" if entry["thread_name"] else ""
            parts.append(f"{entry['claim_id']}（第 {entry['round_id']} 轮{thread_text}）")
        signals.append(
            {
                "kind": "recent_new_claims",
                "text": (
                    f"最近 {len(recent)} 轮中新提出 {len(recent_new_claims)} 条主张："
                    + "；".join(parts)
                    + "。"
                ),
                "round_ids": [
                    entry["round_id"]
                    for entry in recent_new_claims
                    if entry["round_id"]
                ],
                "thread_ids": [
                    entry["thread_id"]
                    for entry in recent_new_claims
                    if entry["thread_id"]
                ],
                "claim_ids": [entry["claim_id"] for entry in recent_new_claims],
            }
        )
    if expand_dominant:
        signals.append(
            {
                "kind": "recent_expand_pattern",
                "text": recent_expand_pattern["note"],
                "round_ids": list(recent_expand_ids),
                "thread_ids": [],
                "claim_ids": [],
            }
        )

    empty_note = (
        ""
        if signals
        else "当前记录还不足以形成方向性线索（没有记录主张状态变化、无状态变化候选或新主张）。"
    )
    return {
        "disclaimer": DIRECTION_DISCLAIMER,
        "main_threads": main_threads,
        "side_branches": side_branches,
        "stalled_run": stalled_run,
        "recent_new_claims": recent_new_claims,
        "recent_expand_pattern": recent_expand_pattern,
        "signals": signals,
        "empty_note": empty_note,
    }


# ---------------------------------------------------------------------------
# Research evolution: claim timelines, threads, goals, convergence, repetition
# ---------------------------------------------------------------------------


def _state_view(value: Any) -> dict[str, Any]:
    raw = value if isinstance(value, Mapping) else {}
    evidence = _text(raw.get("evidence"))
    disposition = _text(raw.get("disposition"))
    maturity = _text(raw.get("maturity"))
    return {
        "evidence": evidence,
        "evidence_label": EVIDENCE_LABELS.get(evidence, evidence),
        "scope": _text(raw.get("scope")),
        "disposition": disposition,
        "disposition_label": DISPOSITION_LABELS.get(disposition, disposition),
        "maturity": maturity,
        "maturity_label": MATURITY_LABELS.get(maturity, maturity),
    }


def _changed_state_fields(
    before: Mapping[str, Any], after: Mapping[str, Any]
) -> list[str]:
    return [
        field
        for field in ("evidence", "scope", "disposition", "maturity")
        if _text(before.get(field)) != _text(after.get(field))
    ]


def _ordered_unique(values: Any) -> list[str]:
    result: list[str] = []
    for value in values:
        text = _text(value)
        if text and text not in result:
            result.append(text)
    return result


def _read_goal_ids(value: Any) -> tuple[list[str], bool]:
    """Read optional thread.goal_ids defensively; return (valid ids, malformed)."""
    if value is None:
        return [], False
    if not isinstance(value, (list, tuple)):
        return [], True
    ids: list[str] = []
    malformed = False
    for item in value:
        if not _is_text(item):
            malformed = True
            continue
        text = item.strip()
        if text and text not in ids:
            ids.append(text)
    if value and not ids:
        malformed = True
    return ids, malformed


def _thread_universe(
    threads: list[Mapping[str, Any]],
    rounds: list[Mapping[str, Any]],
    claims: list[Mapping[str, Any]],
    thread_names: Mapping[str, str],
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(thread_id: str, raw_goal_ids: Any, declared: bool) -> None:
        if thread_id in seen:
            return
        seen.add(thread_id)
        entries.append(
            {
                "thread_id": thread_id,
                "thread_name": (
                    thread_names.get(thread_id)
                    or thread_id
                    or "未标注线程"
                ),
                "declared": declared,
                "order": len(entries),
                "goal_ids_raw": raw_goal_ids,
            }
        )

    for thread in threads:
        thread_id = _text(thread.get("id"))
        if thread_id in seen:
            continue
        seen.add(thread_id)
        entries.append(
            {
                "thread_id": thread_id,
                "thread_name": (
                    _text(thread.get("name"))
                    or thread_names.get(thread_id)
                    or thread_id
                    or "未标注线程"
                ),
                "declared": True,
                "order": len(entries),
                "goal_ids_raw": thread.get("goal_ids"),
            }
        )
    for round_item in rounds:
        for thread_id in _round_thread_ids(round_item):
            add(thread_id, None, False)
    for claim in claims:
        thread_id = _text(claim.get("thread_id"))
        if thread_id:
            add(thread_id, None, False)
    return entries


def _claim_timeline(
    claim_id: str,
    claim: Mapping[str, Any],
    entries: list[dict[str, Any]],
    round_ids: list[str],
    thread_names: Mapping[str, str],
    recent_ids: set[str],
    *,
    declared: bool,
) -> dict[str, Any]:
    index_by_id = {round_id: index for index, round_id in enumerate(round_ids)}
    thread_id = _text(claim.get("thread_id"))
    if not thread_id and entries:
        thread_id = entries[0]["thread_id"]
    first = entries[0] if entries else None
    last = entries[-1] if entries else None
    last_index = index_by_id.get(last["round_id"]) if last else None
    dormant_ids = round_ids[last_index + 1 :] if last_index is not None else []
    substantive = [
        entry for entry in entries if entry["change"] != "unchanged"
    ]
    changed_recent = any(
        entry["round_id"] in recent_ids for entry in substantive
    )
    recorded_recent = any(entry["round_id"] in recent_ids for entry in entries)
    if not entries:
        activity = "none"
    elif changed_recent:
        activity = "recent"
    else:
        activity = "earlier"
    return {
        "claim_id": claim_id,
        "statement": _text(claim.get("statement")),
        "thread_id": thread_id,
        "thread_name": (
            thread_names.get(thread_id) or thread_id or "未标注线程"
        ),
        "declared": declared,
        "change_count": len(entries),
        "substantive_change_count": len(substantive),
        "changes": entries,
        "first_change_round": first["round_id"] if first else "",
        "last_change_round": last["round_id"] if last else "",
        "dormant_rounds": len(dormant_ids) if last is not None else None,
        "dormant_round_ids": dormant_ids,
        "latest_state": dict(last["after"]) if last else {},
        "latest_round_id": last["round_id"] if last else "",
        "changed_in_recent_window": changed_recent,
        "recorded_in_recent_window": recorded_recent,
        "activity": activity,
    }


def _build_thread_evolution(
    thread_entries: list[dict[str, Any]],
    rounds: list[Mapping[str, Any]],
    claim_timelines: list[dict[str, Any]],
    changes_by_thread: Mapping[str, list[dict[str, Any]]],
    recent_ids: set[str],
) -> dict[str, Any]:
    round_ids = [_round_id(round_item) for round_item in rounds]
    index_by_id = {round_id: index for index, round_id in enumerate(round_ids)}
    timeline_by_id = {
        timeline["claim_id"]: timeline for timeline in claim_timelines
    }
    claims_by_thread: dict[str, list[str]] = {}
    for timeline in claim_timelines:
        claims_by_thread.setdefault(timeline["thread_id"], []).append(
            timeline["claim_id"]
        )

    rows: list[dict[str, Any]] = []
    for entry in thread_entries:
        thread_id = entry["thread_id"]
        involved: list[str] = []
        for round_item in rounds:
            if thread_id in _round_thread_ids(round_item):
                round_id = _round_id(round_item)
                if round_id and round_id not in involved:
                    involved.append(round_id)
        change_rounds: list[str] = []
        for change in changes_by_thread.get(thread_id, []):
            round_id = change["round_id"]
            if round_id and round_id not in change_rounds:
                change_rounds.append(round_id)
        active = [
            round_id
            for round_id in round_ids
            if round_id in set(involved) | set(change_rounds)
        ]
        last_index = (
            index_by_id.get(active[-1]) if active else None
        )
        dormant_ids = round_ids[last_index + 1 :] if last_index is not None else []
        recent_active = any(round_id in recent_ids for round_id in active)
        if not active:
            activity = "none"
        elif recent_active:
            activity = "recent"
        else:
            activity = "earlier"
        claim_ids = claims_by_thread.get(thread_id, [])
        current_claims: list[dict[str, Any]] = []
        evidence_counts: Counter[str] = Counter()
        supported_claim_ids: list[str] = []
        unresolved_claim_ids: list[str] = []
        claims_without_state = 0
        for claim_id in claim_ids:
            timeline = timeline_by_id.get(claim_id)
            if timeline is None:
                continue
            latest = timeline["latest_state"] or {}
            evidence = _text(latest.get("evidence")) if latest else ""
            if evidence:
                evidence_counts[evidence] += 1
                if evidence == "supported":
                    supported_claim_ids.append(claim_id)
                else:
                    unresolved_claim_ids.append(claim_id)
            else:
                claims_without_state += 1
            current_claims.append(
                {
                    "claim_id": claim_id,
                    "statement": timeline["statement"],
                    "evidence": evidence,
                    "evidence_label": (
                        EVIDENCE_LABELS.get(evidence, evidence)
                        if evidence
                        else "未记录"
                    ),
                    "round_id": timeline["last_change_round"],
                    "dormant_rounds": timeline["dormant_rounds"],
                    "activity": timeline["activity"],
                }
            )
        rows.append(
            {
                "thread_id": thread_id,
                "thread_name": entry["thread_name"],
                "declared": entry["declared"],
                "order": entry["order"],
                "claim_ids": claim_ids,
                "claim_count": len(claim_ids),
                "rounds_involved": involved,
                "rounds_involved_count": len(involved),
                "change_round_ids": change_rounds,
                "claim_change_count": len(changes_by_thread.get(thread_id, [])),
                "active_round_ids": active,
                "first_active_round": active[0] if active else "",
                "last_active_round": active[-1] if active else "",
                "dormant_rounds": len(dormant_ids) if active else None,
                "dormant_round_ids": dormant_ids,
                "changed_in_recent_window": any(
                    round_id in recent_ids for round_id in change_rounds
                ),
                "activity": activity,
                "current_claims": current_claims,
                "evidence_counts": dict(evidence_counts),
                "supported_claim_ids": supported_claim_ids,
                "unresolved_claim_ids": unresolved_claim_ids,
                "claims_without_state": claims_without_state,
                "cooccurrence": [],
                "overlap_count": 0,
                "branching_threads": [],
                "branching_count": 0,
                "branching_note": "",
            }
        )

    # Co-occurrence is only shared active rounds; it never implies dependency.
    pairs: list[dict[str, Any]] = []
    for position, row in enumerate(rows):
        for other in rows[position + 1 :]:
            shared = [
                round_id
                for round_id in row["active_round_ids"]
                if round_id in set(other["active_round_ids"])
            ]
            if not shared:
                continue
            row["cooccurrence"].append(
                {
                    "thread_id": other["thread_id"],
                    "thread_name": other["thread_name"],
                    "shared_round_ids": shared,
                    "shared_round_count": len(shared),
                }
            )
            other["cooccurrence"].append(
                {
                    "thread_id": row["thread_id"],
                    "thread_name": row["thread_name"],
                    "shared_round_ids": shared,
                    "shared_round_count": len(shared),
                }
            )
            pairs.append(
                {
                    "thread_id": row["thread_id"],
                    "thread_name": row["thread_name"],
                    "other_thread_id": other["thread_id"],
                    "other_thread_name": other["thread_name"],
                    "shared_round_ids": shared,
                    "shared_round_count": len(shared),
                }
            )
    order_by_id = {row["thread_id"]: row["order"] for row in rows}
    for row in rows:
        row["cooccurrence"].sort(
            key=lambda item: (
                -item["shared_round_count"],
                order_by_id.get(item["thread_id"], 0),
            )
        )
        row["overlap_count"] = len(row["cooccurrence"])

    first_index = {
        row["thread_id"]: index_by_id.get(row["first_active_round"])
        for row in rows
    }
    for row in rows:
        index = first_index[row["thread_id"]]
        if index is None:
            row["branching_note"] = (
                "该线程尚无活动轮次，无法比较首次出现时间。"
            )
            continue
        later = [
            other
            for other in rows
            if other is not row
            and first_index[other["thread_id"]] is not None
            and first_index[other["thread_id"]] > index
        ]
        later.sort(
            key=lambda item: (
                first_index[item["thread_id"]],
                item["order"],
            )
        )
        row["branching_threads"] = [
            {
                "thread_id": other["thread_id"],
                "thread_name": other["thread_name"],
                "first_active_round": other["first_active_round"],
            }
            for other in later
        ]
        row["branching_count"] = len(later)
        row["branching_note"] = (
            "仅按首次活动轮次的时间先后列出，不表示派生、依赖或分支归属。"
        )

    overlap_round_ids = [
        round_id
        for round_id in round_ids
        if sum(
            1 for row in rows if round_id in set(row["active_round_ids"])
        )
        >= 2
    ]
    branching_by_round = []
    for round_id in round_ids:
        new_rows = [
            row for row in rows if row["first_active_round"] == round_id
        ]
        if not new_rows:
            continue
        branching_by_round.append(
            {
                "round_id": round_id,
                "first_active_thread_ids": [
                    row["thread_id"] for row in new_rows
                ],
                "first_active_thread_names": [
                    row["thread_name"] for row in new_rows
                ],
            }
        )
    return {
        "threads": rows,
        "cooccurrence_label": EVOLUTION_THREAD_NOTE,
        "cooccurrence_pairs": pairs,
        "overlap_round_ids": overlap_round_ids,
        "overlap_round_count": len(overlap_round_ids),
        "branching_by_round": branching_by_round,
        "branching_note": EVOLUTION_THREAD_NOTE,
        "note": EVOLUTION_THREAD_NOTE,
        "empty": not rows,
        "empty_note": "本记录尚无线程可展示。",
    }


def _build_goal_association(
    goals: list[Mapping[str, Any]],
    thread_entries: list[dict[str, Any]],
    thread_rows: list[dict[str, Any]],
    rounds: list[Mapping[str, Any]],
    claim_map: Mapping[str, Mapping[str, Any]],
    changes_by_thread: Mapping[str, list[dict[str, Any]]],
    recent_ids: list[str],
) -> dict[str, Any]:
    round_ids = [_round_id(round_item) for round_item in rounds]
    round_index = {round_id: index for index, round_id in enumerate(round_ids)}
    recent_set = set(recent_ids)
    goal_rows: list[dict[str, Any]] = []
    goal_by_id: dict[str, dict[str, Any]] = {}
    for goal in goals:
        if not isinstance(goal, Mapping):
            continue
        goal_id = _text(goal.get("id"))
        level = _text(goal.get("level")) or "other"
        status = _text(goal.get("status")) or "other"
        row = {
            "goal_id": goal_id,
            "level": level,
            "level_label": GOAL_LEVEL_LABELS.get(level, "其他目标"),
            "status": status,
            "status_label": GOAL_STATUS_LABELS.get(status, status or "未记录"),
            "statement": _text(goal.get("statement")),
            "existing_ultimate": level == "ultimate" and status == "existing",
            "mapped_threads": [],
            "mapped_thread_ids": [],
            "mapped": False,
            "active_round_ids": [],
            "change_round_ids": [],
            "claim_change_count": 0,
            "recent_change_round_ids": [],
            "recent_change_count": 0,
        }
        goal_rows.append(row)
        if goal_id and goal_id not in goal_by_id:
            goal_by_id[goal_id] = row

    malformed_thread_ids: list[str] = []
    unknown_goal_ids: list[str] = []
    thread_map_rows: list[dict[str, Any]] = []
    any_recorded_ids = False
    for entry in thread_entries:
        goal_ids, malformed = _read_goal_ids(entry.get("goal_ids_raw"))
        if goal_ids:
            any_recorded_ids = True
        if malformed:
            malformed_thread_ids.append(entry["thread_id"])
        declared_ids = [gid for gid in goal_ids if gid in goal_by_id]
        unknown_ids = [gid for gid in goal_ids if gid not in goal_by_id]
        for gid in unknown_ids:
            if gid not in unknown_goal_ids:
                unknown_goal_ids.append(gid)
        thread_map_rows.append(
            {
                "thread_id": entry["thread_id"],
                "thread_name": entry["thread_name"],
                "goal_ids": goal_ids,
                "declared_goal_ids": declared_ids,
                "unknown_goal_ids": unknown_ids,
                "malformed": malformed,
                "mapped": bool(declared_ids),
            }
        )
    thread_map_by_id = {
        row["thread_id"]: row for row in thread_map_rows
    }
    row_by_thread = {row["thread_id"]: row for row in thread_rows}
    available = any_recorded_ids

    for goal in goal_rows:
        for thread_map in thread_map_rows:
            if goal["goal_id"] and goal["goal_id"] in thread_map["declared_goal_ids"]:
                goal["mapped_thread_ids"].append(thread_map["thread_id"])
                goal["mapped_threads"].append(
                    {
                        "thread_id": thread_map["thread_id"],
                        "thread_name": thread_map["thread_name"],
                    }
                )
        goal["mapped"] = bool(goal["mapped_thread_ids"])
        changes: list[dict[str, Any]] = []
        for thread_id in goal["mapped_thread_ids"]:
            changes.extend(changes_by_thread.get(thread_id, []))
        changes.sort(
            key=lambda item: round_index.get(item["round_id"], 10**9)
        )
        goal["claim_change_count"] = len(changes)
        goal["change_round_ids"] = _ordered_unique(
            change["round_id"] for change in changes
        )
        goal["recent_change_round_ids"] = [
            round_id
            for round_id in goal["change_round_ids"]
            if round_id in recent_set
        ]
        goal["recent_change_count"] = sum(
            1 for change in changes if change["round_id"] in recent_set
        )
        active: list[str] = []
        for thread_id in goal["mapped_thread_ids"]:
            for round_id in row_by_thread.get(thread_id, {}).get(
                "active_round_ids", []
            ):
                if round_id and round_id not in active:
                    active.append(round_id)
        goal["active_round_ids"] = [
            round_id for round_id in round_ids if round_id in set(active)
        ]

    bucket_keys = ("direct_ultimate", "stage_or_other", "unmapped")
    split: list[dict[str, Any]] = []
    for round_item in rounds:
        round_id = _round_id(round_item)
        buckets: dict[str, list[str]] = {key: [] for key in bucket_keys}
        for change in _round_changes(round_item):
            claim_id = _text(change.get("claim_id"))
            claim = claim_map.get(claim_id, {})
            thread_id = _text(claim.get("thread_id"))
            thread_map = thread_map_by_id.get(thread_id)
            declared_ids = (
                thread_map["declared_goal_ids"] if thread_map else []
            )
            if any(
                goal_by_id[goal_id]["existing_ultimate"]
                for goal_id in declared_ids
            ):
                buckets["direct_ultimate"].append(claim_id)
            elif declared_ids:
                buckets["stage_or_other"].append(claim_id)
            else:
                buckets["unmapped"].append(claim_id)
        total = sum(len(values) for values in buckets.values())
        split.append(
            {
                "round_id": round_id,
                "round_title": _text(round_item.get("title")),
                "claim_change_count": total,
                "direct_ultimate_count": len(buckets["direct_ultimate"]),
                "stage_or_other_count": len(buckets["stage_or_other"]),
                "unmapped_count": len(buckets["unmapped"]),
                "direct_ultimate_claim_ids": buckets["direct_ultimate"],
                "stage_or_other_claim_ids": buckets["stage_or_other"],
                "unmapped_claim_ids": buckets["unmapped"],
                "has_claim_changes": total > 0,
                "no_claim_changes": total == 0,
            }
        )
    totals: dict[str, Any] = {"total_changes": 0}
    for key in bucket_keys:
        totals[f"{key}_changes"] = 0
    for row in split:
        totals["total_changes"] += row["claim_change_count"]
        for key in bucket_keys:
            totals[f"{key}_changes"] += row[f"{key}_count"]
    no_change_round_ids = [
        row["round_id"] for row in split if row["no_claim_changes"]
    ]
    totals["no_claim_change_round_ids"] = no_change_round_ids
    totals["no_claim_change_round_count"] = len(no_change_round_ids)
    split_by_id = {row["round_id"]: row for row in split}
    recent_rows = [
        split_by_id[round_id]
        for round_id in recent_ids
        if round_id in split_by_id
    ]
    recent_window = {
        "window": len(recent_ids),
        "round_ids": list(recent_ids),
        "total_changes": sum(
            row["claim_change_count"] for row in recent_rows
        ),
        "direct_ultimate_changes": sum(
            row["direct_ultimate_count"] for row in recent_rows
        ),
        "stage_or_other_changes": sum(
            row["stage_or_other_count"] for row in recent_rows
        ),
        "unmapped_changes": sum(
            row["unmapped_count"] for row in recent_rows
        ),
        "no_claim_change_round_ids": [
            row["round_id"] for row in recent_rows if row["no_claim_changes"]
        ],
        "no_claim_change_round_count": sum(
            1 for row in recent_rows if row["no_claim_changes"]
        ),
    }

    mapped_thread_ids = [
        row["thread_id"] for row in thread_map_rows if row["mapped"]
    ]
    unmapped_thread_ids = [
        row["thread_id"] for row in thread_map_rows if not row["mapped"]
    ]
    notes: list[str] = []
    if malformed_thread_ids:
        notes.append(
            "有线程的 goal_ids 不是有效的非空字符串列表，已按未映射处理："
            + _join_ids(malformed_thread_ids)
            + "。"
        )
    if unknown_goal_ids:
        notes.append(
            "有线程的 goal_ids 引用了记录中未声明的目标，已按未映射处理："
            + _join_ids(unknown_goal_ids)
            + "。"
        )
    if available and goal_rows and not any(
        row["mapped"] for row in goal_rows
    ):
        notes.append(
            "已记录的 goal_ids 没有匹配到任何已声明目标，所有主张变化按未映射计。"
        )
    if not goal_rows:
        notes.append("记录中没有已声明目标；目标关联无法建立。")
    note = (
        EVOLUTION_GOAL_AVAILABLE_NOTE
        if available
        else EVOLUTION_GOAL_UNAVAILABLE_NOTE
    )
    return {
        "available": available,
        "label": "目标关联",
        "mapping_source": "thread.goal_ids",
        "review_note": "线程-目标映射由审计初稿显式记录，需要研究者复核，不是研究者认证的事实。",
        "note": note,
        "notes": notes,
        "caveats": [
            "线程-目标映射由审计初稿显式记录（thread.goal_ids），需要研究者复核，不是研究者认证的事实。",
            "映射只按记录使用，不按语义推断；未映射线程的主张变化单独计数，不归入任何目标。",
            "关联只表示记录中的映射关系，不表示目标完成、目标变化、重要程度或因果；本视图也不对目标作评价。",
        ],
        "goals": goal_rows,
        "threads": thread_map_rows,
        "mapped_thread_ids": mapped_thread_ids,
        "unmapped_thread_ids": unmapped_thread_ids,
        "mapped_thread_count": len(mapped_thread_ids),
        "unmapped_thread_count": len(unmapped_thread_ids),
        "total_thread_count": len(thread_map_rows),
        "mapped_goal_count": sum(1 for row in goal_rows if row["mapped"]),
        "unknown_goal_ids": unknown_goal_ids,
        "malformed_thread_ids": malformed_thread_ids,
        "rounds": split,
        "recent_window": recent_window,
        "totals": totals,
        "empty": not goal_rows and not thread_map_rows,
    }


def _build_convergence(
    rounds: list[Mapping[str, Any]],
    claims: list[Mapping[str, Any]],
    claim_timelines: list[dict[str, Any]],
    thread_rows: list[dict[str, Any]],
    recent_ids: list[str],
) -> dict[str, Any]:
    round_ids = [_round_id(round_item) for round_item in rounds]
    round_titles = {
        _round_id(round_item): _text(round_item.get("title"))
        for round_item in rounds
    }
    entries_by_round: dict[str, list[dict[str, Any]]] = {}
    introduced_by_round: dict[str, list[str]] = {}
    supported_by_round: dict[str, list[dict[str, Any]]] = {}
    reopened_by_round: dict[str, list[dict[str, Any]]] = {}
    introduced_events: list[dict[str, Any]] = []
    supported_events: list[dict[str, Any]] = []
    reopened_events: list[dict[str, Any]] = []
    for timeline in claim_timelines:
        claim_id = timeline["claim_id"]
        supported_seen: dict[str, Any] | None = None
        reopened_active = False
        for entry in timeline["changes"]:
            round_id = entry["round_id"]
            entries_by_round.setdefault(round_id, []).append(entry)
            if entry["change"] == "introduced":
                introduced_by_round.setdefault(round_id, []).append(claim_id)
                introduced_events.append(
                    {
                        "claim_id": claim_id,
                        "statement": timeline["statement"],
                        "round_id": round_id,
                        "round_title": entry["round_title"],
                    }
                )
            before_evidence = _text(entry["before"].get("evidence"))
            after_evidence = _text(entry["after"].get("evidence"))
            if (
                after_evidence == "supported"
                and before_evidence != "supported"
            ):
                event = {
                    "claim_id": claim_id,
                    "statement": timeline["statement"],
                    "round_id": round_id,
                    "round_title": entry["round_title"],
                    "change": entry["change"],
                    "change_label": entry["change_label"],
                    "evidence_before": before_evidence,
                    "evidence_before_label": EVIDENCE_LABELS.get(
                        before_evidence, before_evidence
                    ),
                    "evidence_after": after_evidence,
                    "evidence_after_label": EVIDENCE_LABELS.get(
                        after_evidence, after_evidence
                    ),
                }
                supported_by_round.setdefault(round_id, []).append(event)
                supported_events.append(event)
            if (
                supported_seen is not None
                and not reopened_active
                and (
                    entry["change"] in REOPEN_CHANGE_TYPES
                    or after_evidence != "supported"
                )
            ):
                event = {
                    "claim_id": claim_id,
                    "statement": timeline["statement"],
                    "round_id": round_id,
                    "round_title": entry["round_title"],
                    "change": entry["change"],
                    "change_label": entry["change_label"],
                    "evidence_before": before_evidence,
                    "evidence_before_label": EVIDENCE_LABELS.get(
                        before_evidence, before_evidence
                    ),
                    "evidence_after": after_evidence,
                    "evidence_after_label": EVIDENCE_LABELS.get(
                        after_evidence, after_evidence
                    ),
                    "previous_supported_round_id": supported_seen["round_id"],
                    "previous_supported_change": supported_seen["change"],
                }
                reopened_by_round.setdefault(round_id, []).append(event)
                reopened_events.append(event)
                reopened_active = True
                supported_seen = None
            if after_evidence == "supported":
                supported_seen = entry
                reopened_active = False

    series: list[dict[str, Any]] = []
    for round_id in round_ids:
        round_entries = entries_by_round.get(round_id, [])
        substantive = [
            entry
            for entry in round_entries
            if entry["change"] != "unchanged"
        ]
        introduced = _ordered_unique(
            introduced_by_round.get(round_id, [])
        )
        supported_here = supported_by_round.get(round_id, [])
        reopened_here = reopened_by_round.get(round_id, [])
        active_threads = [
            row["thread_id"]
            for row in thread_rows
            if round_id in row["active_round_ids"]
        ]
        new_threads = [
            row["thread_id"]
            for row in thread_rows
            if row["first_active_round"] == round_id
        ]
        series.append(
            {
                "round_id": round_id,
                "round_title": round_titles.get(round_id, ""),
                "claim_change_count": len(round_entries),
                "substantive_change_count": len(substantive),
                "claim_ids": _ordered_unique(
                    entry["claim_id"] for entry in round_entries
                ),
                "substantive_claim_ids": _ordered_unique(
                    entry["claim_id"] for entry in substantive
                ),
                "introduced_count": len(introduced),
                "introduced_claim_ids": introduced,
                "supported_transition_count": len(supported_here),
                "supported_transition_claim_ids": _ordered_unique(
                    event["claim_id"] for event in supported_here
                ),
                "reopened_count": len(reopened_here),
                "reopened_claim_ids": _ordered_unique(
                    event["claim_id"] for event in reopened_here
                ),
                "active_thread_ids": active_threads,
                "new_thread_ids": new_threads,
                "no_claim_changes": not round_entries,
                "no_substantive_change": not substantive,
            }
        )

    latest_counts: Counter[str] = Counter()
    supported_claim_ids: list[str] = []
    unresolved_rows: list[dict[str, Any]] = []
    claims_without_state_ids: list[str] = []
    claims_with_changes_ids: list[str] = []
    claims_without_changes_ids: list[str] = []
    for timeline in claim_timelines:
        if timeline["changes"]:
            claims_with_changes_ids.append(timeline["claim_id"])
        else:
            claims_without_changes_ids.append(timeline["claim_id"])
        latest = timeline["latest_state"] or {}
        evidence = _text(latest.get("evidence")) if latest else ""
        if not evidence:
            claims_without_state_ids.append(timeline["claim_id"])
            continue
        latest_counts[evidence] += 1
        if evidence == "supported":
            supported_claim_ids.append(timeline["claim_id"])
            continue
        unresolved_rows.append(
            {
                "claim_id": timeline["claim_id"],
                "statement": timeline["statement"],
                "thread_id": timeline["thread_id"],
                "thread_name": timeline["thread_name"],
                "evidence": evidence,
                "evidence_label": EVIDENCE_LABELS.get(evidence, evidence),
                "round_id": timeline["last_change_round"],
            }
        )
    unresolved_by_evidence: dict[str, int] = {}
    for state in (
        "untested",
        "insufficient",
        "suggestive",
        "mixed",
        "contested",
        "supported",
    ):
        count = latest_counts.get(state, 0)
        if count:
            unresolved_by_evidence[state] = count
    for state, count in latest_counts.items():
        if state not in unresolved_by_evidence:
            unresolved_by_evidence[state] = count
    unresolved_by_evidence = {
        state: count
        for state, count in unresolved_by_evidence.items()
        if state != "supported"
    }
    active_claim_ids = [
        timeline["claim_id"]
        for timeline in claim_timelines
        if timeline["activity"] == "recent"
    ]
    dormant_claim_ids = [
        timeline["claim_id"]
        for timeline in claim_timelines
        if timeline["activity"] == "earlier"
    ]
    inactive_claim_ids = [
        timeline["claim_id"]
        for timeline in claim_timelines
        if timeline["activity"] == "none"
    ]
    active_thread_ids = [
        row["thread_id"] for row in thread_rows if row["activity"] == "recent"
    ]
    dormant_thread_ids = [
        row["thread_id"] for row in thread_rows if row["activity"] == "earlier"
    ]
    inactive_thread_ids = [
        row["thread_id"] for row in thread_rows if row["activity"] == "none"
    ]
    window = len(recent_ids)
    visible_states = (
        "supported",
        "suggestive",
        "mixed",
        "insufficient",
        "untested",
        "contested",
    )
    latest_evidence_counts = {
        state: latest_counts.get(state, 0)
        for state in visible_states
        if latest_counts.get(state, 0)
    }
    for state, count in latest_counts.items():
        if state not in latest_evidence_counts:
            latest_evidence_counts[state] = count
    totals = {
        "rounds": len(rounds),
        "claims": len(claim_timelines),
        "claim_changes": sum(
            len(timeline["changes"]) for timeline in claim_timelines
        ),
        "introduced_count": len(introduced_events),
        "introduced_claim_ids": _ordered_unique(
            event["claim_id"] for event in introduced_events
        ),
        "supported_transition_count": len(supported_events),
        "supported_transition_claim_ids": _ordered_unique(
            event["claim_id"] for event in supported_events
        ),
        "reopened_event_count": len(reopened_events),
        "reopened_claim_ids": _ordered_unique(
            event["claim_id"] for event in reopened_events
        ),
        "unresolved_claim_count": len(unresolved_rows),
        "unresolved_claim_ids": [
            row["claim_id"] for row in unresolved_rows
        ],
        "supported_claim_count": len(supported_claim_ids),
        "supported_claim_ids": supported_claim_ids,
        "claims_without_state": len(claims_without_state_ids),
        "claims_without_state_ids": claims_without_state_ids,
        "claims_with_changes": len(claims_with_changes_ids),
        "claims_with_changes_ids": claims_with_changes_ids,
        "claims_without_changes": len(claims_without_changes_ids),
        "claims_without_changes_ids": claims_without_changes_ids,
        "threads": len(thread_rows),
        "threads_with_activity": sum(
            1 for row in thread_rows if row["activity"] != "none"
        ),
        "threads_recently_active": len(active_thread_ids),
        "threads_not_recently_active": len(dormant_thread_ids),
        "threads_without_activity": len(inactive_thread_ids),
    }
    totals["reopened_claim_count"] = len(totals["reopened_claim_ids"])
    active_dormant = {
        "basis": (
            f"最近 {window} 轮窗口内是否记录到主张变化或线程活动；仅描述记录，不评价进展"
        ),
        "window": window,
        "window_round_ids": list(recent_ids),
        "claims": {
            "active": {
                "count": len(active_claim_ids),
                "claim_ids": active_claim_ids,
                "meaning": "最近窗口内记录到主张状态变化（change 不是 unchanged）",
            },
            "dormant": {
                "count": len(dormant_claim_ids),
                "claim_ids": dormant_claim_ids,
                "meaning": "有历史变化记录，但最近窗口内没有记录到状态变化（可能仅有“状态未变”条目）",
            },
            "no_recorded_change": {
                "count": len(inactive_claim_ids),
                "claim_ids": inactive_claim_ids,
                "meaning": "尚无主张状态变化记录",
            },
        },
        "threads": {
            "active": {
                "count": len(active_thread_ids),
                "thread_ids": active_thread_ids,
                "meaning": "最近窗口内参与轮次或有主张变化记录",
            },
            "dormant": {
                "count": len(dormant_thread_ids),
                "thread_ids": dormant_thread_ids,
                "meaning": "有历史活动，但最近窗口内没有活动记录",
            },
            "no_recorded_activity": {
                "count": len(inactive_thread_ids),
                "thread_ids": inactive_thread_ids,
                "meaning": "尚无轮次参与或主张变化记录",
            },
        },
    }
    return {
        "label": "收敛与发散（记录状态）",
        "disclaimer": (
            "以下只按 claim_changes 的前后状态统计记录中的收敛/发散线索，不是质量评分；"
            "“未达支持”不等于主张为假，“达到支持”也不等于研究真值。"
        ),
        "definitions": {
            "introduced": "change 为 introduced 的记录变化。",
            "supported_transition": (
                "某次记录变化后证据状态为 supported、变化前不是 supported；"
                "提出时即为 supported 也计入。"
            ),
            "unresolved": (
                "最新记录证据状态不是 supported 的主张；尚无状态记录者另计；不等于主张为假。"
            ),
            "reopened": (
                "此前记录已达到 supported，之后发生 weakened/narrowed 或证据状态回落到 "
                "supported 以下；每次重新打开算一个事件。"
            ),
            "active_dormant": (
                f"按最近 {window} 轮窗口内是否记录到变化或活动划分；仅描述记录。"
            ),
        },
        "series": series,
        "totals": totals,
        "latest_evidence_counts": latest_evidence_counts,
        "introduced": {
            "count": len(introduced_events),
            "claim_ids": totals["introduced_claim_ids"],
            "round_ids": _ordered_unique(
                event["round_id"] for event in introduced_events
            ),
            "events": introduced_events,
        },
        "supported_transitions": {
            "count": len(supported_events),
            "events": supported_events,
            "claim_ids": totals["supported_transition_claim_ids"],
        },
        "unresolved": {
            "count": len(unresolved_rows),
            "claim_ids": totals["unresolved_claim_ids"],
            "by_evidence": unresolved_by_evidence,
            "claims": unresolved_rows,
        },
        "reopened": {
            "event_count": len(reopened_events),
            "claim_count": totals["reopened_claim_count"],
            "claim_ids": totals["reopened_claim_ids"],
            "events": reopened_events,
        },
        "supported_claims": {
            "count": len(supported_claim_ids),
            "claim_ids": supported_claim_ids,
        },
        "active_dormant": active_dormant,
        "notes": list(EVOLUTION_NOTES),
        "empty": not rounds and not claims,
        "empty_note": "本记录尚无已审计轮次与主张，暂无可统计的演化序列。",
    }


def _build_repetition(
    rounds: list[Mapping[str, Any]],
    claims: list[Mapping[str, Any]],
    effects: Mapping[str, Mapping[str, Any]],
    claim_map: Mapping[str, Mapping[str, Any]],
    thread_names: Mapping[str, str],
    recent_ids: list[str],
) -> dict[str, Any]:
    round_ids = [_round_id(round_item) for round_item in rounds]
    recent_set = set(recent_ids)
    unchanged_entries: list[dict[str, Any]] = []
    for round_item in rounds:
        round_id = _round_id(round_item)
        for change in _round_changes(round_item):
            if _text(change.get("change")) != "unchanged":
                continue
            claim_id = _text(change.get("claim_id"))
            claim = claim_map.get(claim_id, {})
            unchanged_entries.append(
                {
                    "round_id": round_id,
                    "round_title": _text(round_item.get("title")),
                    "claim_id": claim_id,
                    "statement": _text(claim.get("statement")),
                    "thread_id": _text(claim.get("thread_id")),
                    "thread_name": _claim_thread_name(
                        thread_names, claim.get("thread_id")
                    ),
                    "note": _text(change.get("note")),
                }
            )
    unchanged_by_claim: dict[str, list[dict[str, Any]]] = {}
    for entry in unchanged_entries:
        unchanged_by_claim.setdefault(entry["claim_id"], []).append(entry)
    repeated_unchanged: list[dict[str, Any]] = []
    for claim_id, entries in unchanged_by_claim.items():
        if len(entries) < 2:
            continue
        repeated_unchanged.append(
            {
                "claim_id": claim_id,
                "statement": entries[0]["statement"],
                "count": len(entries),
                "round_ids": [entry["round_id"] for entry in entries],
                "notes": [entry["note"] for entry in entries if entry["note"]],
            }
        )

    candidates: list[dict[str, Any]] = []
    no_change_round_ids: list[str] = []
    unchanged_only_round_ids: list[str] = []
    low_yield_round_ids: list[str] = []
    no_state_round_ids: list[str] = []
    for round_item in rounds:
        round_id = _round_id(round_item)
        changes = _round_changes(round_item)
        tone = _primary_tone(round_item, effects)
        meta = _effect_meta(round_item, effects)
        unchanged_ids = _ordered_unique(
            _text(change.get("claim_id"))
            for change in changes
            if _text(change.get("change")) == "unchanged"
        )
        substantive = [
            change
            for change in changes
            if _text(change.get("change")) != "unchanged"
        ]
        reasons: list[str] = []
        if not changes:
            reasons.append("no_claim_changes")
            no_change_round_ids.append(round_id)
            no_state_round_ids.append(round_id)
        elif not substantive:
            reasons.append("unchanged_only")
            unchanged_only_round_ids.append(round_id)
            no_state_round_ids.append(round_id)
        if tone in LOW_YIELD_TONES:
            reasons.append("low_yield_tone")
            low_yield_round_ids.append(round_id)
        if not reasons:
            continue
        if "no_claim_changes" in reasons:
            note = (
                "该轮没有记录主张状态变化；仅为候选线索，不表示停滞或低效。"
            )
        elif "unchanged_only" in reasons:
            note = (
                "该轮只记录了“状态未变”的主张条目；仅为候选线索，不表示停滞或低效。"
            )
        else:
            note = (
                f"该轮主标签为“{meta['label']}”；仅列为主标签候选，"
                "不表示没有变化或低效。"
            )
        candidates.append(
            {
                "round_id": round_id,
                "round_title": _text(round_item.get("title")),
                "primary_tone": tone,
                "primary_label": meta["label"],
                "reasons": reasons,
                "reason_labels": [
                    REPETITION_REASON_LABELS[reason] for reason in reasons
                ],
                "claim_change_count": len(changes),
                "unchanged_claim_ids": unchanged_ids,
                "has_claim_changes": bool(changes),
                "has_substantive_change": bool(substantive),
                "recent": round_id in recent_set,
                "note": note,
            }
        )

    def runs_for(ids: list[str]) -> list[dict[str, Any]]:
        runs: list[list[str]] = []
        current: list[str] = []
        for round_id in round_ids:
            if round_id in ids:
                current.append(round_id)
            elif current:
                runs.append(current)
                current = []
        if current:
            runs.append(current)
        return [
            {
                "round_ids": run,
                "round_count": len(run),
                "recent": any(round_id in recent_set for round_id in run),
            }
            for run in runs
        ]

    empty = not candidates
    return {
        "label": "无状态变化候选",
        "disclaimer": REPETITION_DISCLAIMER,
        "caveats": [
            REPETITION_DISCLAIMER,
            "本视图只读取轮次主标签与 claim_changes 记录，不读取文件增减；"
            "不从缺少新文件推断停滞。",
            "同样结论、非显著结果或阴性结果不能证明停滞；分支增长属于正常探索。",
        ],
        "alternatives": list(REPETITION_ALTERNATIVES),
        "non_judgment_note": (
            "这些候选不是停滞、低效或方向判断，也不构成对研究行动的指引；请结合原文、"
            "材料与研究者复核。"
        ),
        "candidates": candidates,
        "candidate_round_ids": [
            candidate["round_id"] for candidate in candidates
        ],
        "no_claim_change_round_ids": no_change_round_ids,
        "unchanged_only_round_ids": unchanged_only_round_ids,
        "low_yield_tone_round_ids": low_yield_round_ids,
        "no_state_change_round_ids": no_state_round_ids,
        "no_state_change_runs": runs_for(no_state_round_ids),
        "no_claim_change_runs": runs_for(no_change_round_ids),
        "unchanged_entries": unchanged_entries,
        "repeated_unchanged_claims": repeated_unchanged,
        "empty": empty,
        "empty_note": (
            "本记录没有识别出“无主张状态变化”或维护/打转/无法判断标签的候选轮次。"
        ),
    }


def _build_evolution_summary(
    claims: list[Mapping[str, Any]],
    rounds: list[Mapping[str, Any]],
    recent_ids: list[str],
    convergence: Mapping[str, Any],
    thread_evolution: Mapping[str, Any],
    goal_association: Mapping[str, Any],
    verification_label: str,
    attention_counts: Mapping[str, Any],
) -> dict[str, Any]:
    totals = convergence["totals"]
    items: list[dict[str, Any]] = []
    state_counts = convergence.get("latest_evidence_counts") or {}
    if not claims:
        state_text = "尚无主张级状态记录。"
    else:
        bits = []
        for state in (
            "supported",
            "suggestive",
            "mixed",
            "insufficient",
            "untested",
            "contested",
        ):
            count = state_counts.get(state, 0)
            if count:
                bits.append(f"“{EVIDENCE_LABELS.get(state, state)}” {count} 条")
        if bits:
            state_text = (
                f"{len(claims)} 条主张中，最新记录证据状态为{'、'.join(bits)}"
            )
            if totals.get("claims_without_state"):
                state_text += (
                    f"；另有 {totals['claims_without_state']} 条尚无状态记录"
                )
            state_text += "。支持只是记录状态，不等于真值。"
        else:
            state_text = f"{len(claims)} 条主张尚无最新证据状态记录。"
    items.append(
        {"key": "current_state", "label": "当前状态", "text": state_text}
    )

    if not rounds:
        recent_text = "尚无已审计轮次。"
    else:
        recent_set = set(recent_ids)
        recent_entries = [
            entry
            for entry in convergence["series"]
            if entry["round_id"] in recent_set
        ]
        changes_n = sum(
            entry["claim_change_count"] for entry in recent_entries
        )
        substantive_n = sum(
            entry["substantive_change_count"] for entry in recent_entries
        )
        unchanged_n = max(0, changes_n - substantive_n)
        introduced_n = sum(
            entry["introduced_count"] for entry in recent_entries
        )
        supported_n = sum(
            entry["supported_transition_count"] for entry in recent_entries
        )
        reopened_n = sum(
            entry["reopened_count"] for entry in recent_entries
        )
        no_change_n = sum(
            1 for entry in recent_entries if entry["no_claim_changes"]
        )
        span = (
            f"{recent_ids[0]}–{recent_ids[-1]}"
            if len(recent_ids) > 1
            else (recent_ids[0] if recent_ids else "")
        )
        if changes_n:
            recent_text = (
                f"最近 {len(recent_ids)} 轮（{span}）记录 {changes_n} 条主张变化条目，"
                f"其中 {substantive_n} 次为状态变化："
                f"新提出 {introduced_n} 条、达到“支持” {supported_n} 次、"
                f"重新打开 {reopened_n} 次；"
                + (
                    f"另有 {unchanged_n} 条“状态未变”；"
                    if unchanged_n
                    else ""
                )
                + f"{no_change_n} 轮没有记录主张状态变化。"
            )
        else:
            recent_text = (
                f"最近 {len(recent_ids)} 轮（{span}）没有记录主张状态变化；"
                f"{no_change_n} 轮为无状态变化候选（不表示停滞）。"
            )
    items.append(
        {"key": "recent_changes", "label": "最近变化", "text": recent_text}
    )

    active_dormant = convergence["active_dormant"]
    thread_active = active_dormant["threads"]["active"]["count"]
    thread_dormant = active_dormant["threads"]["dormant"]["count"]
    thread_none = active_dormant["threads"]["no_recorded_activity"]["count"]
    thread_total = len(thread_evolution["threads"])
    thread_parts = [
        f"{thread_total} 个线程中，{thread_active} 个在最近 {len(recent_ids)} 轮有活动"
    ]
    if thread_dormant:
        thread_parts.append(f"{thread_dormant} 个仅在更早轮次有活动")
    if thread_none:
        thread_parts.append(f"{thread_none} 个尚无活动记录")
    thread_text = (
        "，".join(thread_parts)
        + f"；{thread_evolution['overlap_round_count']} 轮出现多线程同轮共现"
        "（仅表示同轮出现，不表示依赖）。"
    )
    items.append(
        {"key": "threads", "label": "线程与共现", "text": thread_text}
    )

    if goal_association.get("available"):
        mapped_goals = sum(
            1 for goal in goal_association["goals"] if goal["mapped"]
        )
        recent_goal = goal_association["recent_window"]
        goal_text = (
            f"{goal_association['mapped_thread_count']}/"
            f"{goal_association['total_thread_count']} 个线程显式映射到 "
            f"{mapped_goals}/{len(goal_association['goals'])} 个已声明目标"
            "（审计记录映射，需研究者复核）；"
            f"最近 {recent_goal['window']} 轮中直接关联既有终极目标的变化 "
            f"{recent_goal['direct_ultimate_changes']} 次、关联阶段/其他目标 "
            f"{recent_goal['stage_or_other_changes']} 次、未映射线程 "
            f"{recent_goal['unmapped_changes']} 次、无主张变化 "
            f"{recent_goal['no_claim_change_round_count']} 轮。"
        )
    else:
        goal_text = (
            "记录中没有显式的线程-目标映射（thread.goal_ids），不作语义推断；"
            f"{totals['claim_changes']} 次主张变化按未映射计。"
        )
    items.append(
        {"key": "goal_association", "label": "目标关联", "text": goal_text}
    )

    attention_total = attention_counts.get("total", 0)
    attention_critical = attention_counts.get("critical", 0)
    attention_warning = attention_counts.get("warning", 0)
    if attention_total:
        attention_text = (
            f"证据核验：{verification_label}；需要关注 {attention_total} 条"
            f"（硬冲突 {attention_critical} 条、需核对 {attention_warning} 条），"
            "仅限证据冲突、需重新审计、主张不确定性、核验覆盖缺口与监测/范围不确定性。"
        )
    else:
        attention_text = (
            f"证据核验：{verification_label}；当前没有从记录中识别出的证据冲突、"
            "需重新审计、主张不确定性、核验覆盖缺口或监测/范围不确定性。"
        )
    items.append(
        {"key": "attention", "label": "核对状态", "text": attention_text}
    )

    active_claims = active_dormant["claims"]["active"]["count"]
    metrics = [
        {
            "key": "introduced",
            "label": "新提出",
            "value": totals["introduced_count"],
            "detail": "记录变化中的 introduced",
        },
        {
            "key": "supported",
            "label": "达到“支持”",
            "value": totals["supported_transition_count"],
            "detail": "记录证据状态跨入 supported",
        },
        {
            "key": "unresolved",
            "label": "未达“支持”",
            "value": totals["unresolved_claim_count"],
            "detail": "最新记录证据状态 · 不等于为假",
        },
        {
            "key": "reopened",
            "label": "重新打开",
            "value": totals["reopened_claim_count"],
            "detail": f"{totals['reopened_event_count']} 次记录事件",
        },
        {
            "key": "active_claims",
            "label": f"近 {len(recent_ids)} 轮有变化主张",
            "value": active_claims,
            "detail": f"共 {len(claims)} 条主张",
        },
        {
            "key": "goal_mapped",
            "label": "目标映射线程",
            "value": goal_association["mapped_thread_count"],
            "detail": (
                f"共 {goal_association['total_thread_count']} 个线程 · 需研究者复核"
                if goal_association.get("available")
                else "未记录 thread.goal_ids"
            ),
        },
    ]
    lines = [f"{item['label']}：{item['text']}" for item in items]
    return {
        "label": "研究演化摘要",
        "items": items,
        "lines": lines,
        "text": "".join(lines),
        "metrics": metrics,
        "goal_mapping_available": bool(goal_association.get("available")),
        "caveat": (
            "只重组记录中的状态与计数，不评价研究质量，也不替研究者决定后续方向或重要程度。"
        ),
    }


def _build_evolution(
    *,
    claims: list[Mapping[str, Any]],
    rounds: list[Mapping[str, Any]],
    threads: list[Mapping[str, Any]],
    effects: Mapping[str, Mapping[str, Any]],
    claim_map: Mapping[str, Mapping[str, Any]],
    thread_names: Mapping[str, str],
    goals: list[Mapping[str, Any]],
    verification_label: str,
    attention_counts: Mapping[str, Any],
) -> dict[str, Any]:
    round_ids = [_round_id(round_item) for round_item in rounds]
    recent_ids = round_ids[-RECENT_WINDOW:]
    recent_set = set(recent_ids)
    thread_entries = _thread_universe(threads, rounds, claims, thread_names)
    known_thread_ids = {entry["thread_id"] for entry in thread_entries}
    round_index = {
        round_id: index for index, round_id in enumerate(round_ids)
    }
    changes_by_claim: dict[str, list[dict[str, Any]]] = {}
    changes_by_thread: dict[str, list[dict[str, Any]]] = {}
    for round_item in rounds:
        round_id = _round_id(round_item)
        index = round_index.get(round_id, 0)
        round_title = _text(round_item.get("title"))
        for change in _round_changes(round_item):
            claim_id = _text(change.get("claim_id"))
            claim = claim_map.get(claim_id, {})
            thread_id = _text(claim.get("thread_id"))
            if thread_id not in known_thread_ids:
                thread_entries.append(
                    {
                        "thread_id": thread_id,
                        "thread_name": (
                            thread_names.get(thread_id)
                            or thread_id
                            or "未标注线程"
                        ),
                        "declared": False,
                        "order": len(thread_entries),
                        "goal_ids_raw": None,
                    }
                )
                known_thread_ids.add(thread_id)
            before = _state_view(change.get("before"))
            after = _state_view(change.get("after"))
            change_type = _text(change.get("change"))
            refs = change.get("evidence_refs")
            entry = {
                "round_id": round_id,
                "round_title": round_title,
                "round_index": index,
                "claim_id": claim_id,
                "thread_id": thread_id,
                "change": change_type,
                "change_label": CHANGE_LABELS.get(change_type, change_type),
                "before": before,
                "after": after,
                "changed_fields": _changed_state_fields(before, after),
                "note": _text(change.get("note")),
                "evidence_ref_count": len(refs) if isinstance(refs, list) else 0,
            }
            changes_by_claim.setdefault(claim_id, []).append(entry)
            changes_by_thread.setdefault(thread_id, []).append(entry)

    claim_timelines: list[dict[str, Any]] = []
    seen_claim_ids: set[str] = set()
    for claim in claims:
        claim_id = _text(claim.get("id"))
        if not claim_id or claim_id in seen_claim_ids:
            continue
        seen_claim_ids.add(claim_id)
        claim_timelines.append(
            _claim_timeline(
                claim_id,
                claim,
                changes_by_claim.get(claim_id, []),
                round_ids,
                thread_names,
                recent_set,
                declared=True,
            )
        )
    for claim_id, entries in changes_by_claim.items():
        if not claim_id or claim_id in seen_claim_ids:
            continue
        seen_claim_ids.add(claim_id)
        claim_timelines.append(
            _claim_timeline(
                claim_id,
                {},
                entries,
                round_ids,
                thread_names,
                recent_set,
                declared=False,
            )
        )

    thread_evolution = _build_thread_evolution(
        thread_entries,
        rounds,
        claim_timelines,
        changes_by_thread,
        recent_set,
    )
    goal_association = _build_goal_association(
        goals,
        thread_entries,
        thread_evolution["threads"],
        rounds,
        claim_map,
        changes_by_thread,
        recent_ids,
    )
    convergence = _build_convergence(
        rounds,
        claims,
        claim_timelines,
        thread_evolution["threads"],
        recent_ids,
    )
    repetition = _build_repetition(
        rounds,
        claims,
        effects,
        claim_map,
        thread_names,
        recent_ids,
    )
    summary = _build_evolution_summary(
        claims,
        rounds,
        recent_ids,
        convergence,
        thread_evolution,
        goal_association,
        verification_label,
        attention_counts,
    )
    empty = not rounds and not claims and not threads
    return {
        "kind": "research_evolution",
        "label": "研究演化",
        "disclaimer": EVOLUTION_DISCLAIMER,
        "claim_note": EVOLUTION_CLAIM_NOTE,
        "thread_note": EVOLUTION_THREAD_NOTE,
        "notes": list(EVOLUTION_NOTES),
        "recent_window": len(recent_ids),
        "recent_round_ids": recent_ids,
        "claim_timelines": claim_timelines,
        "thread_evolution": thread_evolution,
        "goal_association": goal_association,
        "convergence": convergence,
        "repetition": repetition,
        "summary": summary,
        "empty": empty,
        "empty_note": (
            "本记录尚无已审计轮次、线程或主张，暂无可展示的研究演化。"
        ),
    }


# ---------------------------------------------------------------------------
# Extractive research narrative
# ---------------------------------------------------------------------------


def _pick_goal(effective: Mapping[str, Any]) -> dict[str, str] | None:
    """Return the first recorded existing goal, preferring the ultimate one."""
    goals = effective.get("goals")
    if not isinstance(goals, list):
        return None
    for level, label in (("ultimate", "终极目标"), ("stage", "阶段性目标")):
        for goal in goals:
            if not isinstance(goal, Mapping):
                continue
            if goal.get("level") != level or goal.get("status") != "existing":
                continue
            statement = _text(goal.get("statement"))
            if not statement.strip():
                continue
            return {
                "id": _text(goal.get("id")),
                "level": level,
                "level_label": label,
                "statement": statement,
            }
    return None


def _theme_sentence(
    recent_items: list[dict[str, Any]], expand_pattern: Mapping[str, Any]
) -> str:
    count = len(recent_items)
    if not count:
        return ""
    quoted = [
        _quote(_clip(item.get("title"), 44) or "（未记录标题）")
        for item in recent_items
    ]
    if count == 1:
        sentence = f"最近 1 轮（{recent_items[0]['round_id']}）以{quoted[0]}为主题"
    else:
        sentence = (
            f"最近 {count} 轮（{recent_items[0]['round_id']}–"
            f"{recent_items[-1]['round_id']}）依次以{'、'.join(quoted)}为主题"
        )
    expand_count = expand_pattern.get("count")
    if isinstance(expand_count, int) and expand_count:
        sentence += f"，其中 {expand_count} 轮主标签为“拓展”"
        if expand_pattern.get("dominant"):
            sentence += "，呈近期拓展为主的结构性模式"
    return sentence + "。"


def _movement_sentence(
    recent_change_entries: list[dict[str, Any]],
    recent_count: int,
    claim_count: int,
    prior_change_entries: list[dict[str, Any]] | None = None,
) -> str:
    if not claim_count:
        return "本记录尚无主张级状态，无法从主张内容判断近期变化。"
    if not recent_count:
        return "本记录尚无已审计轮次，无法按最近轮次窗口叙述主张变化。"
    substantive = [
        entry
        for entry in recent_change_entries
        if entry["change"] in NARRATIVE_MOVEMENT_TYPES
    ]
    prior_substantive = [
        entry
        for entry in (prior_change_entries or [])
        if entry["change"] in NARRATIVE_MOVEMENT_TYPES
    ]
    if not substantive:
        unchanged = [
            entry
            for entry in recent_change_entries
            if entry["change"] == "unchanged"
        ]
        if unchanged:
            ids: list[str] = []
            for entry in unchanged:
                if entry["claim_id"] and entry["claim_id"] not in ids:
                    ids.append(entry["claim_id"])
            lead_text = (
                f"最近 {recent_count} 轮只记录了状态未变的主张（{_join_ids(ids)}）；"
            )
            if not prior_substantive:
                return (
                    f"主张层面，最近 {recent_count} 轮只记录了状态未变的主张"
                    f"（{_join_ids(ids)}），没有提出、增强、收窄、削弱或撤回。"
                )
        else:
            lead_text = f"最近 {recent_count} 轮没有记录主张状态变化；"
        if prior_substantive:
            last = prior_substantive[-1]
            if last["note"]:
                detail = f"（记录说明：{_quote(_clip(last['note'], 60))}）"
            elif last["change"] == "introduced" and last["statement"]:
                detail = f"（{_quote(_clip(last['statement'], 40))}）"
            else:
                detail = ""
            return (
                f"主张层面，{lead_text}最近一次已记录的主张变化是第 "
                f"{last['round_id']} 轮 {last['claim_id']} {last['change_label']}{detail}。"
            )
        return f"主张层面，最近 {recent_count} 轮没有记录任何主张状态变化。"

    groups: dict[str, list[dict[str, Any]]] = {}
    for entry in recent_change_entries:
        if entry["change"] in NARRATIVE_MOVEMENT_TYPES:
            groups.setdefault(entry["claim_id"], []).append(entry)
    phrases: list[str] = []
    notes_used = 0
    for claim_id, entries in groups.items():
        inner: list[str] = []
        for position, entry in enumerate(entries):
            round_id = entry["round_id"]
            prefix = "在" if position == 0 else ""
            if entry["change"] == "introduced":
                statement = _clip(entry["statement"], 40)
                detail = f"（{_quote(statement)}）" if statement else ""
                inner.append(f"{prefix}第 {round_id} 轮新提出{detail}")
            elif entry["change"] == "strengthened":
                inner.append(f"{prefix}第 {round_id} 轮支持增强")
            else:
                bit = f"{prefix}第 {round_id} 轮{entry['change_label']}"
                if entry["note"] and notes_used < 2:
                    bit += f"（记录说明：{_quote(_clip(entry['note'], 60))}）"
                    notes_used += 1
                inner.append(bit)
        phrases.append(f"{claim_id} " + "、".join(inner))
    shown = phrases[:3]
    sentence = f"主张层面，最近 {recent_count} 轮：" + "；".join(shown)
    if len(phrases) > len(shown):
        sentence += (
            f"；另有 {len(phrases) - len(shown)} 条主张的状态变化见主张记录"
        )
    return sentence + "。"


def _uncertainty_sentence(
    uncertain_claims: list[dict[str, Any]],
    claim_count: int,
    claims_without_state: int,
) -> str:
    if not claim_count:
        return ""
    if uncertain_claims:
        bits: list[str] = []
        for entry in uncertain_claims[:2]:
            statement = _clip(entry["statement"], 40)
            statement_bit = f"{_quote(statement)}；" if statement else ""
            where = f"，第 {entry['round_id']} 轮" if entry["round_id"] else ""
            bits.append(
                f"{entry['claim_id']}（{statement_bit}{entry['evidence_label']}{where}）"
            )
        sentence = "目前最新证据状态仍未定的主张有：" + "、".join(bits)
        if len(uncertain_claims) > 2:
            sentence += f" 等 {len(uncertain_claims)} 条"
        return sentence + "；这是记录中的证据状态，不等于主张为假。"
    sentence = "目前没有最新证据状态为证据不足、有争议或混合的主张"
    if claims_without_state:
        sentence += f"；另有 {claims_without_state} 条主张尚无状态变化记录"
    return sentence + "。"


def _direction_sentence(
    main_threads: list[dict[str, Any]],
    side_branches: list[dict[str, Any]],
) -> str:
    if main_threads:
        shown = main_threads[:3]
        bits = [
            f"{_quote(_text(row.get('thread_name')) or '未标注线程')}"
            f"（{row.get('claim_change_count', 0)} 次）"
            for row in shown
        ]
        sentence = "记录中的主张状态变化主要集中在" + "、".join(bits)
        if len(main_threads) > len(shown):
            sentence += f" 等 {len(main_threads)} 个线程"
        return sentence + "。"
    if side_branches:
        names = [
            _quote(_text(row.get("thread_name")) or "未标注线程")
            for row in side_branches[:3]
        ]
        sentence = "有轮次参与但尚无主张状态变化的线程：" + "、".join(names)
        if len(side_branches) > 3:
            sentence += f" 等 {len(side_branches)} 个"
        return sentence + "。"
    return ""


def _build_narrative(
    effective: Mapping[str, Any],
    rounds: list[Mapping[str, Any]],
    claims: list[Mapping[str, Any]],
    claim_map: Mapping[str, Mapping[str, Any]],
    thread_names: Mapping[str, str],
    latest: Mapping[str, Mapping[str, Any]],
    recent_items: list[dict[str, Any]],
    direction: Mapping[str, Any],
) -> dict[str, Any]:
    recent_count = len(recent_items)
    themes = [
        {
            "round_id": item["round_id"],
            "title": item["title"],
            "summary": item["summary"],
            "primary_label": item["primary_label"],
            "primary_tone": item["primary_tone"],
            "thread_names": list(item["thread_names"]),
        }
        for item in recent_items
    ]

    recent_window_ids = {item["round_id"] for item in recent_items}
    recent_change_entries: list[dict[str, Any]] = []
    prior_change_entries: list[dict[str, Any]] = []
    for round_item in rounds:
        round_id = _round_id(round_item)
        target = (
            recent_change_entries
            if round_id in recent_window_ids
            else prior_change_entries
        )
        for change in _round_changes(round_item):
            claim_id = _text(change.get("claim_id"))
            before = change.get("before") if isinstance(change.get("before"), Mapping) else {}
            after = change.get("after") if isinstance(change.get("after"), Mapping) else {}
            claim = claim_map.get(claim_id, {})
            change_type = _text(change.get("change"))
            thread_id = _text(claim.get("thread_id"))
            target.append(
                {
                    "round_id": round_id,
                    "claim_id": claim_id,
                    "statement": _text(claim.get("statement")),
                    "thread_id": thread_id,
                    "thread_name": _claim_thread_name(thread_names, thread_id),
                    "change": change_type,
                    "change_label": CHANGE_LABELS.get(change_type, change_type),
                    "evidence_before": _text(before.get("evidence")),
                    "evidence_after": _text(after.get("evidence")),
                    "note": _text(change.get("note")),
                }
            )
    new_claims = [
        entry for entry in recent_change_entries if entry["change"] == "introduced"
    ]
    strengthened_claims = [
        entry for entry in recent_change_entries if entry["change"] == "strengthened"
    ]
    weakened_claims = [
        entry
        for entry in recent_change_entries
        if entry["change"] in ("weakened", "narrowed", "withdrawn")
    ]
    unchanged_claims = [
        entry for entry in recent_change_entries if entry["change"] == "unchanged"
    ]
    prior_substantive = [
        entry
        for entry in prior_change_entries
        if entry["change"] in NARRATIVE_MOVEMENT_TYPES
    ]

    uncertain_claims: list[dict[str, Any]] = []
    for claim in claims:
        claim_id = _text(claim.get("id"))
        entry = latest.get(claim_id)
        if entry is None:
            continue
        state = _text((entry.get("after") or {}).get("evidence"))
        if state not in NARRATIVE_UNCERTAIN_STATES:
            continue
        thread_id = _text(claim.get("thread_id"))
        uncertain_claims.append(
            {
                "claim_id": claim_id,
                "statement": _text(claim.get("statement")),
                "evidence": state,
                "evidence_label": EVIDENCE_LABELS.get(state, state),
                "round_id": _text(entry.get("round_id")),
                "thread_id": thread_id,
                "thread_name": _claim_thread_name(thread_names, thread_id),
            }
        )
    claims_without_state = sum(
        1 for claim in claims if _text(claim.get("id")) not in latest
    )

    main_threads = [
        {
            "thread_id": _text(row.get("thread_id")),
            "thread_name": _text(row.get("thread_name")),
            "claim_change_count": row.get("claim_change_count", 0),
            "change_round_ids": list(row.get("change_round_ids") or []),
            "claim_ids": list(row.get("claim_ids") or []),
        }
        for row in direction.get("main_threads") or []
        if isinstance(row, Mapping)
    ]
    side_branches = [
        {
            "thread_id": _text(row.get("thread_id")),
            "thread_name": _text(row.get("thread_name")),
            "rounds_involved": list(row.get("rounds_involved") or []),
            "claim_count": row.get("claim_count", 0),
        }
        for row in direction.get("side_branches") or []
        if isinstance(row, Mapping)
    ]
    expand_pattern = (
        dict(direction.get("recent_expand_pattern") or {})
        if isinstance(direction.get("recent_expand_pattern"), Mapping)
        else {}
    )

    sentences: list[str] = []
    if recent_items:
        sentences.append(_theme_sentence(recent_items, expand_pattern))
    if recent_items or claims:
        sentences.append(
            _movement_sentence(
                recent_change_entries,
                recent_count,
                len(claims),
                prior_change_entries,
            )
        )
    if claims:
        sentences.append(
            _uncertainty_sentence(
                uncertain_claims, len(claims), claims_without_state
            )
        )
    direction_sentence = _direction_sentence(main_threads, side_branches)
    if direction_sentence:
        sentences.append(direction_sentence)
    if not sentences:
        sentences = [NARRATIVE_EMPTY]
    sentences = sentences[:4]

    empty = not rounds and not claims
    changed_points: list[dict[str, Any]] = []

    if recent_items:
        quoted_titles = "、".join(
            _quote(_clip(item.get("title"), 44) or "（未记录标题）")
            for item in recent_items
        )
        changed_points.append(
            {
                "kind": "themes",
                "label": "最近轮次主题",
                "text": f"最近 {recent_count} 轮依次为：{quoted_titles}。",
                "round_ids": [item["round_id"] for item in recent_items],
                "claim_ids": [],
                "thread_ids": [],
            }
        )

    if claims or recent_items:
        claim_round_ids: list[str] = []
        claim_ids: list[str] = []
        for entry in recent_change_entries:
            if entry["round_id"] and entry["round_id"] not in claim_round_ids:
                claim_round_ids.append(entry["round_id"])
            if entry["claim_id"] and entry["claim_id"] not in claim_ids:
                claim_ids.append(entry["claim_id"])
        if not claims:
            text = "本记录尚无主张级状态；轮次主标签不分配给线程。"
        elif not recent_items:
            text = "本记录尚无已审计轮次，无法按最近轮次窗口归纳主张变化。"
        elif recent_change_entries:
            groups: dict[str, list[dict[str, Any]]] = {}
            for entry in recent_change_entries:
                groups.setdefault(entry["claim_id"], []).append(entry)
            bits: list[str] = []
            for claim_id, entries in groups.items():
                inner = []
                for entry in entries:
                    if entry["change"] == "introduced":
                        inner.append(f"第 {entry['round_id']} 轮新提出")
                    else:
                        inner.append(f"第 {entry['round_id']} 轮{entry['change_label']}")
                bits.append(f"{claim_id}：" + "、".join(inner))
            shown_bits = bits[:4]
            text = "；".join(shown_bits)
            if len(bits) > len(shown_bits):
                text += f"；另有 {len(bits) - len(shown_bits)} 条主张"
            text += "。"
        elif prior_substantive:
            last = prior_substantive[-1]
            if last["round_id"] and last["round_id"] not in claim_round_ids:
                claim_round_ids.append(last["round_id"])
            if last["claim_id"] and last["claim_id"] not in claim_ids:
                claim_ids.append(last["claim_id"])
            detail = ""
            if last["note"]:
                detail = f"（记录说明：{_quote(_clip(last['note'], 60))}）"
            elif last["change"] == "introduced" and last["statement"]:
                detail = f"（{_quote(_clip(last['statement'], 40))}）"
            text = (
                f"最近 {recent_count} 轮没有记录主张状态变化；最近一次已记录的"
                f"主张变化：{last['claim_id']} 在第 {last['round_id']} 轮"
                f"{last['change_label']}{detail}。"
            )
        else:
            text = f"最近 {recent_count} 轮没有记录主张状态变化。"
        changed_points.append(
            {
                "kind": "claims",
                "label": "主张状态变化",
                "text": text,
                "round_ids": claim_round_ids,
                "claim_ids": claim_ids,
                "thread_ids": [],
            }
        )

    if uncertain_claims:
        bits = []
        for entry in uncertain_claims[:3]:
            where = f"，第 {entry['round_id']} 轮" if entry["round_id"] else ""
            bits.append(
                f"{entry['claim_id']}（{entry['evidence_label']}{where}）"
            )
        text = "最新证据状态待定：" + "、".join(bits)
        if len(uncertain_claims) > 3:
            text += f" 等 {len(uncertain_claims)} 条"
        text += "；这不等于主张为假。"
        changed_points.append(
            {
                "kind": "evidence",
                "label": "证据状态",
                "text": text,
                "round_ids": [
                    entry["round_id"]
                    for entry in uncertain_claims
                    if entry["round_id"]
                ],
                "claim_ids": [entry["claim_id"] for entry in uncertain_claims],
                "thread_ids": [],
            }
        )
    elif main_threads:
        bits = [
            f"{_quote(row['thread_name'] or '未标注线程')}"
            f"（{row['claim_change_count']} 次）"
            for row in main_threads[:3]
        ]
        text = "主张状态变化集中在" + "、".join(bits) + "。"
        if expand_pattern.get("dominant"):
            text += (
                f"最近 {expand_pattern.get('window', recent_count)} 轮中 "
                f"{expand_pattern.get('count', 0)} 轮主标签为“拓展”。"
            )
        changed_points.append(
            {
                "kind": "direction",
                "label": "方向线索",
                "text": text,
                "round_ids": [
                    round_id
                    for row in main_threads
                    for round_id in row["change_round_ids"]
                ],
                "claim_ids": [
                    claim_id for row in main_threads for claim_id in row["claim_ids"]
                ],
                "thread_ids": [row["thread_id"] for row in main_threads],
            }
        )
    elif claims:
        changed_points.append(
            {
                "kind": "evidence",
                "label": "证据状态",
                "text": "当前没有最新证据状态为证据不足、有争议或混合的主张。",
                "round_ids": [],
                "claim_ids": [],
                "thread_ids": [],
            }
        )

    return {
        "kind": "extractive_record_summary",
        "label": NARRATIVE_LABEL,
        "disclaimer": NARRATIVE_DISCLAIMER,
        "window": recent_count,
        "window_limit": RECENT_WINDOW,
        "window_round_ids": [item["round_id"] for item in recent_items],
        "goal": _pick_goal(effective),
        "empty": empty,
        "empty_note": NARRATIVE_EMPTY if empty else "",
        "sentences": sentences,
        "sentence_count": len(sentences),
        "text": "".join(sentences),
        "themes": themes,
        "new_claims": new_claims,
        "strengthened_claims": strengthened_claims,
        "weakened_claims": weakened_claims,
        "unchanged_claims": unchanged_claims,
        "uncertain_claims": uncertain_claims,
        "recent_claim_changes": recent_change_entries,
        "main_threads": main_threads,
        "side_branches": side_branches,
        "expand_pattern": expand_pattern,
        "changed_points": changed_points[:3],
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def build_insights(
    data: Mapping[str, Any],
    *,
    verification: Any = None,
    monitor_info: Any = None,
) -> dict[str, Any]:
    """Build deterministic homepage insights from structured record facts."""
    data_map: Mapping[str, Any] = data if isinstance(data, Mapping) else {}
    try:
        effective = apply_calibrations(data_map)
    except Exception:
        effective = deepcopy(dict(data_map))
    if not isinstance(effective, Mapping):
        effective = {}
    try:
        protocol = resolve_protocol(effective)
    except Exception:
        protocol = deepcopy(DEFAULT_PROTOCOL)
    effects: dict[str, Mapping[str, Any]] = {
        effect["id"]: effect for effect in protocol["effects"]
    }

    raw_rounds = effective.get("rounds")
    rounds: list[Mapping[str, Any]] = (
        [item for item in raw_rounds if isinstance(item, Mapping)]
        if isinstance(raw_rounds, list)
        else []
    )
    raw_threads = effective.get("threads")
    threads: list[Mapping[str, Any]] = (
        [item for item in raw_threads if isinstance(item, Mapping)]
        if isinstance(raw_threads, list)
        else []
    )
    raw_claims = effective.get("claims")
    claims: list[Mapping[str, Any]] = (
        [item for item in raw_claims if isinstance(item, Mapping)]
        if isinstance(raw_claims, list)
        else []
    )
    raw_goals = effective.get("goals")
    goals: list[Mapping[str, Any]] = (
        [item for item in raw_goals if isinstance(item, Mapping)]
        if isinstance(raw_goals, list)
        else []
    )
    claim_map = {
        _text(claim.get("id")): claim
        for claim in claims
        if _is_text(claim.get("id"))
    }
    thread_names = {
        _text(thread.get("id")): _text(thread.get("name")) or _text(thread.get("id"))
        for thread in threads
        if _is_text(thread.get("id"))
    }

    status = verification_status(effective, verification)
    latest = _latest_claim_states(rounds)
    warnings = claim_change_warnings(effective)
    monitor = _build_monitor(monitor_info)

    # -- stats ----------------------------------------------------------------
    tones = [_primary_tone(round_item, effects) for round_item in rounds]
    primary_counts = Counter(
        _effect_meta(round_item, effects)["id"] for round_item in rounds
    )
    dominant_count = max(primary_counts.values(), default=0)
    dominant_ids: list[str] = []
    if rounds and dominant_count >= 2:
        dominant_ids = [
            effect["id"]
            for effect in protocol["effects"]
            if primary_counts.get(effect["id"], 0) == dominant_count
        ]
    dominant_labels = [
        _effect_meta({"primary_effect": effect_id}, effects)["label"]
        for effect_id in dominant_ids
    ]
    recent = rounds[-RECENT_WINDOW:]
    recent_tones = [_primary_tone(round_item, effects) for round_item in recent]
    latest_states: dict[str, str] = {}
    for claim in claims:
        claim_id = _text(claim.get("id"))
        entry = latest.get(claim_id)
        if entry is not None:
            state = _text((entry.get("after") or {}).get("evidence"))
            if state:
                latest_states[claim_id] = state
    state_counts = Counter(latest_states.values())
    change_count = sum(len(_round_changes(round_item)) for round_item in rounds)
    rounds_without_changes = sum(
        1 for round_item in rounds if not _round_changes(round_item)
    )
    low_yield_runs = _low_yield_runs(rounds, effects)
    suffix_length = 0
    for round_item in reversed(rounds):
        if _low_yield_round(round_item, effects) is None:
            break
        suffix_length += 1

    stats: dict[str, Any] = {
        "rounds": len(rounds),
        "threads": len(threads),
        "claims": len(claims),
        "claim_changes": change_count,
        "corrections": sum(1 for tone in tones if tone == "correct"),
        "expansions": sum(1 for tone in tones if tone == "expand"),
        "dominant_primary_count": dominant_count if dominant_ids else 0,
        "dominant_primary_effect_ids": dominant_ids,
        "dominant_primary_labels": dominant_labels,
        "recent_window": len(recent),
        "recent_expansions": sum(1 for tone in recent_tones if tone == "expand"),
        "recent_corrections": sum(1 for tone in recent_tones if tone == "correct"),
        "recent_spin": sum(1 for tone in recent_tones if tone == "spin"),
        "recent_unclear": sum(1 for tone in recent_tones if tone == "unclear"),
        "recent_maintain": sum(1 for tone in recent_tones if tone == "maintain"),
        "recent_low_yield": sum(
            1
            for tone in recent_tones
            if tone in LOW_YIELD_TONES
        ),
        "insufficient_claims": state_counts.get("insufficient", 0),
        "contested_claims": state_counts.get("contested", 0),
        "mixed_claims": state_counts.get("mixed", 0),
        "supported_claims": state_counts.get("supported", 0),
        "suggestive_claims": state_counts.get("suggestive", 0),
        "untested_claims": state_counts.get("untested", 0),
        "claims_without_state": len(claims) - len(latest_states),
        "rounds_without_claim_changes": rounds_without_changes,
        "low_yield_runs": len([run for run in low_yield_runs if len(run) >= 2]),
        "trailing_low_yield_rounds": suffix_length,
        "claim_warnings": len(warnings),
        "l3_covered_rounds": status["l3_coverage"]["covered_rounds"],
        "l3_total_rounds": status["l3_coverage"]["total_rounds"],
        "l3_coverage_percent": status["l3_coverage"]["percent"],
        "monitor_new_rounds": monitor["new_round_count"],
        "monitor_changed_files": monitor["changed_file_count"],
        "monitor_affected_rounds": monitor["affected_round_count"],
        "monitor_changes_since_previous": monitor["changes_since_previous"]["total"],
        "monitor_change_impact_available": monitor["change_impact"]["available"],
        "monitor_ignored_changes": monitor["change_impact"]["ignored_count"],
        "monitor_relevant_changes": monitor["change_impact"]["relevant_count"],
        "monitor_documentation_signals": monitor["change_impact"][
            "documentation_signal_counts"
        ]["total"],
        "monitor_documentation_high": monitor["change_impact"][
            "documentation_signal_counts"
        ]["high"],
        "monitor_documentation_medium": monitor["change_impact"][
            "documentation_signal_counts"
        ]["medium"],
        "monitor_material_scope_available": monitor["material_scope"]["available"],
        "monitor_indexed_files": monitor["material_scope"]["indexed_files_count"] or 0,
    }

    # -- recent rounds --------------------------------------------------------
    recent_items: list[dict[str, Any]] = []
    for round_item in recent:
        round_id = _round_id(round_item)
        meta = _effect_meta(round_item, effects)
        change_entries = []
        for change in _round_changes(round_item):
            claim_id = _text(change.get("claim_id"))
            change_type = _text(change.get("change"))
            before = change.get("before") if isinstance(change.get("before"), Mapping) else {}
            after = change.get("after") if isinstance(change.get("after"), Mapping) else {}
            change_entries.append(
                {
                    "claim_id": claim_id,
                    "claim_statement": _text((claim_map.get(claim_id) or {}).get("statement")),
                    "change": change_type,
                    "change_label": CHANGE_LABELS.get(change_type, change_type),
                    "evidence_before": _text(before.get("evidence")),
                    "evidence_after": _text(after.get("evidence")),
                }
            )
        if change_entries:
            claim_summary = "；".join(
                f"{entry['claim_id']} {entry['change_label']}"
                for entry in change_entries
            )
        else:
            claim_summary = "无主张状态变化"
        thread_ids = _round_thread_ids(round_item)
        recent_items.append(
            {
                "round_id": round_id,
                "title": _text(round_item.get("title")),
                "summary": _text(round_item.get("summary")),
                "primary_effect": meta["id"],
                "primary_label": meta["label"],
                "primary_label_en": meta["label_en"],
                "primary_tone": meta["tone"],
                "thread_ids": thread_ids,
                "thread_names": [thread_names.get(tid, tid) for tid in thread_ids],
                "claim_change_count": len(change_entries),
                "claim_changes": change_entries,
                "claim_summary": claim_summary,
                "has_claim_changes": bool(change_entries),
                "evidence_ref_count": len(round_item.get("evidence_refs") or [])
                if isinstance(round_item.get("evidence_refs"), list)
                else 0,
            }
        )
    recent_rounds = {
        "order": "chronological",
        "label": f"最近 {len(recent_items)} 轮（按轮次顺序，旧→新）" if recent_items else "",
        "items": recent_items,
    }

    # -- direction and extractive research narrative -------------------------
    direction = _build_direction(
        rounds, threads, claims, effects, claim_map, thread_names
    )
    narrative = _build_narrative(
        effective,
        rounds,
        claims,
        claim_map,
        thread_names,
        latest,
        recent_items,
        direction,
    )

    # -- overview -------------------------------------------------------------
    envelope = effective.get("envelope") if isinstance(effective.get("envelope"), Mapping) else {}
    declared_round_ids = (
        [item for item in envelope.get("round_ids") or [] if isinstance(item, str)]
        if isinstance(envelope.get("round_ids"), list)
        else []
    )
    correction_tone_label = "修正"
    for effect in protocol["effects"]:
        if effect.get("tone") == "correct":
            correction_tone_label = _text(effect.get("label")) or correction_tone_label
            break
    paragraphs: list[str] = []
    if not rounds and not claims and not threads:
        p1 = "本记录尚无已审计轮次、线程或主张，当前没有可汇总的研究状态。"
        if declared_round_ids:
            p1 += (
                f"包络声明了 {len(declared_round_ids)} 个计划轮次，"
                "但尚未导入已审计记录。"
            )
    else:
        p1_parts = [
            f"本记录包含 {len(rounds)} 个已审计轮次、{len(threads)} 个线程、"
            f"{len(claims)} 条主张，记录了 {change_count} 次主张状态变化。"
        ]
        if dominant_ids:
            labels_text = "、".join(f"“{label}”" for label in dominant_labels)
            if len(dominant_ids) == 1:
                p1_parts.append(
                    f"主标签最多的是{labels_text}（{dominant_count} 轮）。"
                )
            else:
                p1_parts.append(
                    f"主标签并列最多的是{labels_text}（各 {dominant_count} 轮）。"
                )
        corrections = stats["corrections"]
        if corrections:
            p1_parts.append(
                f"其中 {corrections} 轮的主标签属于“{correction_tone_label}”类。"
            )
        else:
            p1_parts.append("没有轮次的主标签属于修正类。")
        if recent_items:
            labels_text = "、".join(
                f"“{item['primary_label']}”" for item in recent_items
            )
            p1_parts.append(
                f"最近 {len(recent_items)} 轮主标签（按轮次顺序）：{labels_text}。"
            )
        p1 = "".join(p1_parts)

    p2_parts: list[str] = []
    if claims:
        insufficient = stats["insufficient_claims"]
        contested = stats["contested_claims"]
        mixed = stats["mixed_claims"]
        if insufficient or contested or mixed:
            state_bits = []
            if insufficient:
                state_bits.append(f"证据不足 {insufficient} 条")
            if contested:
                state_bits.append(f"有争议 {contested} 条")
            if mixed:
                state_bits.append(f"混合 {mixed} 条")
            p2_parts.append(
                f"{len(claims)} 条主张中，最新证据状态为{'、'.join(state_bits)}；"
                "这是记录中的证据状态，不等于主张为假。"
            )
        else:
            p2_parts.append(
                f"{len(claims)} 条主张中，目前没有最新证据状态为证据不足、有争议或混合的主张。"
            )
        if stats["claims_without_state"]:
            p2_parts.append(
                f"另有 {stats['claims_without_state']} 条主张尚无状态变化记录。"
            )
        if warnings:
            p2_parts.append(
                f"有 {len(warnings)} 条主张变化带有方向提醒，需核对原说明。"
            )
    else:
        p2_parts.append("本记录没有主张级状态，无法从主张记录判断线程进展。")

    l3_coverage_raw = status["l3_coverage"]
    declared_groups = status["declared_groups"]
    status_name = status["status"]
    l2 = status["l2"]
    if status_name == "not_run":
        if declared_groups:
            p2_parts.append(
                "证据核验尚未运行：审计记录声明了 "
                f"{declared_groups} 组 L3 数值断言（覆盖 "
                f"{l3_coverage_raw['covered_rounds']}/{l3_coverage_raw['total_rounds']} 轮），"
                "但尚未执行。"
            )
        else:
            p2_parts.append(
                "证据核验尚未运行，且审计记录未声明 L3 数值断言"
                f"（覆盖 0/{l3_coverage_raw['total_rounds']} 轮）。"
            )
    elif status_name == "verified":
        p2_parts.append(
            f"证据核验通过：L2 定位 {l2.get('verified', 0)}/{l2.get('total', 0)} 全部精确通过，"
            f"L3 已声明断言全部通过并覆盖 "
            f"{l3_coverage_raw['covered_rounds']}/{l3_coverage_raw['total_rounds']} 轮；"
            "这不代表研究判断为真。"
        )
    elif status_name == "failed":
        counts = status["failure_counts"]
        p2_parts.append(
            f"证据核验未通过：{counts['total']} 个硬失败项，其中 L3 组 "
            f"{status['failed_groups']} 个未通过、L2 定位失败 {counts['l2_failed']} 个、"
            f"证据文件错误 {counts['evidence_file_errors']} 个。"
        )
    else:
        p2_sentence = (
            f"证据核验部分通过：L2 定位 {l2.get('verified', 0)}/{l2.get('total', 0)}，"
            f"L3 覆盖 {l3_coverage_raw['covered_rounds']}/{l3_coverage_raw['total_rounds']} 轮"
            f"（{l3_coverage_raw['percent']}%）"
        )
        if status["needs_reaudit"]:
            p2_sentence += "；存在需重新审计的变更"
        p2_sentence += "。"
        p2_parts.append(p2_sentence)

    p2 = "".join(p2_parts)
    paragraphs = [p1, p2]
    verification_label = {
        "not_run": "未运行证据核验",
        "failed": "证据核验未通过",
        "partial": "部分核验通过",
        "verified": "核验通过",
    }.get(status_name, status_name)
    headline = (
        f"{len(rounds)} 轮 · {len(threads)} 线程 · {len(claims)} 主张 · "
        f"核验：{verification_label}"
    )

    # -- attention: conflicts, re-audit, uncertainty, coverage, scoping -------
    attention_all = _build_attention(
        rounds,
        claims,
        effects,
        thread_names,
        latest,
        warnings,
        status,
        monitor=monitor,
        monitor_check_only=bool(monitor.get("check_only")),
    )
    attention = attention_all[:ATTENTION_LIMIT]
    severity_counts = Counter(item.get("severity", "info") for item in attention_all)
    category_counts = Counter(item.get("category", "") for item in attention_all)
    attention_counts = {
        "total": len(attention_all),
        "shown": len(attention),
        "hidden": max(0, len(attention_all) - len(attention)),
        "critical": severity_counts.get("critical", 0),
        "warning": severity_counts.get("warning", 0),
        "info": severity_counts.get("info", 0),
        "by_category": {
            category: category_counts.get(category, 0)
            for category in (
                "evidence_conflict",
                "reaudit",
                "claim_uncertainty",
                "coverage_gap",
                "direction",
                "monitoring",
            )
        },
    }
    if not attention_all:
        attention_empty = (
            "当前没有从结构化记录中识别出的证据冲突、需重新审计事项、"
            "主张不确定性、核验覆盖缺口或监测/范围不确定性。"
        )
    else:
        attention_empty = ""

    # -- research evolution ---------------------------------------------------
    evolution = _build_evolution(
        claims=claims,
        rounds=rounds,
        threads=threads,
        effects=effects,
        claim_map=claim_map,
        thread_names=thread_names,
        goals=goals,
        verification_label=verification_label,
        attention_counts=attention_counts,
    )
    convergence_totals = evolution["convergence"]["totals"]
    repetition_data = evolution["repetition"]
    thread_evolution_data = evolution["thread_evolution"]
    goal_association_data = evolution["goal_association"]
    stats.update(
        {
            "evolution_introduced_claims": convergence_totals["introduced_count"],
            "evolution_supported_transitions": convergence_totals[
                "supported_transition_count"
            ],
            "evolution_unresolved_claims": convergence_totals[
                "unresolved_claim_count"
            ],
            "evolution_reopened_claims": convergence_totals[
                "reopened_claim_count"
            ],
            "evolution_no_state_change_rounds": len(
                repetition_data["no_state_change_round_ids"]
            ),
            "evolution_no_claim_change_rounds": len(
                repetition_data["no_claim_change_round_ids"]
            ),
            "evolution_unchanged_entries": len(
                repetition_data["unchanged_entries"]
            ),
            "evolution_goal_mapping_available": goal_association_data[
                "available"
            ],
            "evolution_unmapped_changes": goal_association_data["totals"][
                "unmapped_changes"
            ],
            "evolution_overlap_rounds": thread_evolution_data[
                "overlap_round_count"
            ],
        }
    )

    l3_coverage = {
        "verification_status": status_name,
        "basis": l3_coverage_raw.get("basis", "reported"),
        "total_rounds": l3_coverage_raw["total_rounds"],
        "covered_rounds": l3_coverage_raw["covered_rounds"],
        "ratio": l3_coverage_raw["ratio"],
        "percent": l3_coverage_raw["percent"],
        "covered_round_ids": list(l3_coverage_raw["covered_round_ids"]),
        "uncovered_round_ids": list(l3_coverage_raw["uncovered_round_ids"]),
        "declared_groups": status["declared_groups"],
        "declared_assertions": status["declared_assertions"],
        "approved_groups": status["approved_groups"],
        "approved_assertions": status["approved_assertions"],
        "failed_groups": status["failed_groups"],
        "failed_assertions": status["failed_assertions"],
        "needs_reaudit": status["needs_reaudit"],
    }

    return {
        "overview": {"headline": headline, "paragraphs": paragraphs},
        "narrative": narrative,
        "stats": stats,
        "recent_rounds": recent_rounds,
        "attention": attention,
        "attention_all": attention_all,
        "attention_total": len(attention_all),
        "attention_counts": attention_counts,
        "attention_empty": attention_empty,
        "direction": direction,
        "evolution": evolution,
        "monitor": monitor,
        "l3_coverage": l3_coverage,
    }
