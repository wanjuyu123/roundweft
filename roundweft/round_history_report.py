"""HTML rendering for the deterministic Roundweft research-history brief.

The extraction, comparison and narrative layers live in
:mod:`roundweft.round_history`.  This module only renders a built history
mapping as a self-contained HTML section (``#research-history``) with scoped
``.rh-`` styles.  Shared helpers and constants are imported from
:mod:`roundweft.round_history`; nothing is reimplemented here.  The module
depends only on the standard library plus those helpers.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping, Sequence
from typing import Any

from .round_history import (
    EVENT_LABELS,
    HISTORY_VERSION,
    LIFECYCLE_EVENT_LABELS,
    MAX_INITIAL_RESULTS,
    MAX_KEY_RESULT_CHANGES,
    MAX_REPEATED_VALUE_SAMPLES,
    MAX_ROLLBACK_TARGETS,
    MAX_SUPERSEDED_RESULTS,
    MAX_TARGET_MATCHED_VALUES,
    MAX_TOTAL_NEW_TABLES,
    MODEL_EVENT_LABELS,
    _EVENT_CSS,
    _SCOPE_LABELS,
    _is_replication_change,
    _lifecycle_brief,
    _lifecycle_event_label,
    _lifecycle_event_phrase,
    _lifecycle_object_text,
    _model_event_phrase,
    _number_text,
    _short_text,
    _spec_phrase,
    _visible_spec_changes,
)
from .history_digest import HISTORY_DIGEST_KIND_LABELS


# ---------------------------------------------------------------------------
# HTML rendering


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _display_date(value: Any) -> str:
    text = str(value or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", text):
        return text[:10]
    return text


def _badge(event_type: Any, label_zh: Any, label_en: Any, *, small: bool = False) -> str:
    event = str(event_type) if str(event_type) in EVENT_LABELS else "unknown"
    suffix = _EVENT_CSS.get(event, "unknown")
    default_zh, default_en = EVENT_LABELS[event]
    zh = str(label_zh) if isinstance(label_zh, str) and label_zh.strip() else default_zh
    en = str(label_en) if isinstance(label_en, str) and label_en.strip() else default_en
    size = " rh-badge-sm" if small else ""
    return (
        f'<span class="rh-badge rh-badge-{suffix}{size}">'
        f'<span class="rh-badge-zh">{_esc(zh)}</span>'
        f'<span class="rh-badge-en" lang="en"> / {_esc(en)}</span>'
        f"</span>"
    )


def _scope_label(scope: Any) -> str:
    return _SCOPE_LABELS.get(str(scope), "无历史视图")


def _evidence_chips(round_item: Mapping[str, Any]) -> str:
    evidence = round_item.get("evidence") if isinstance(round_item.get("evidence"), Mapping) else {}
    scope = str(evidence.get("scope") or "unavailable")
    verified = int(evidence.get("verified") or 0)
    failed = int(evidence.get("failed") or 0)
    unsupported = int(evidence.get("unsupported") or 0)
    chips: list[tuple[str, str]] = []
    if scope == "historical_round":
        chips.append(("scope", "历史视图"))
        if verified:
            chips.append(("ok", f"已核验 {verified}"))
        if failed:
            chips.append(("bad", f"冲突 {failed}"))
        if unsupported:
            chips.append(("warn", f"无法核验 {unsupported}"))
        if not (verified or failed or unsupported):
            chips.append(("neutral", "尚无核验记录"))
    elif scope == "current_snapshot_fallback":
        chips.append(("warn", "当前快照回退"))
        if verified:
            chips.append(("ok", f"已核验 {verified}（当前快照，非历史）"))
        if failed:
            chips.append(("bad", f"冲突 {failed}（当前快照）"))
        if unsupported:
            chips.append(("warn", f"无法核验 {unsupported}"))
        if not (verified or failed or unsupported):
            chips.append(("neutral", "尚无核验记录"))
    elif scope == "historical_unavailable":
        chips.append(("warn", "无法核验（历史视图不可用）"))
        if unsupported:
            chips.append(("warn", f"无法核验 {unsupported}"))
    else:
        chips.append(("warn", "无法核验（未提供历史视图）"))
    rendered = "".join(
        f'<span class="rh-chip rh-chip-{_esc(tone)}">{_esc(text)}</span>'
        for tone, text in chips
    )
    return rendered


def _claim_state_short(value: Any, limit: int = 42) -> str:
    return _short_text(value, limit) if isinstance(value, str) else "—"


def _claim_change_summary(change: Mapping[str, Any]) -> str:
    before = change.get("before") if isinstance(change.get("before"), Mapping) else {}
    after = change.get("after") if isinstance(change.get("after"), Mapping) else {}
    labels = (
        ("evidence", "证据"),
        ("scope", "范围"),
        ("disposition", "处置"),
        ("maturity", "成熟度"),
    )
    parts: list[str] = []
    for key, label in labels:
        before_value = before.get(key)
        after_value = after.get(key)
        if before_value is None and after_value is None:
            continue
        if str(before_value) != str(after_value):
            parts.append(
                f"{label}：{_claim_state_short(before_value)} → {_claim_state_short(after_value)}"
            )
    if not parts:
        current = _claim_state_short(after.get("evidence") or before.get("evidence"), 24)
        parts.append("状态未变" + (f"（证据 {current}）" if current != "—" else ""))
    return "；".join(parts[:4])


_CLAIM_CHANGE_LABELS_ZH = {
    "introduced": "引入",
    "strengthened": "加强",
    "weakened": "削弱",
    "narrowed": "收窄",
    "unchanged": "未变",
    "withdrawn": "撤回",
}


def _claim_change_label(change: Any) -> str:
    key = str(change or "")
    zh = _CLAIM_CHANGE_LABELS_ZH.get(key)
    if zh:
        return f"{zh}（{key}）"
    return key or "未记录"


def _render_key_change_items(round_item: Mapping[str, Any]) -> str:
    items: list[str] = []
    event_type = str(round_item.get("event_type") or "unknown")
    view_available = round_item.get("view_available") is not False
    methods_after = round_item.get("methods_after") if isinstance(round_item.get("methods_after"), list) else []
    method_changes = round_item.get("method_changes") if isinstance(round_item.get("method_changes"), list) else []
    if method_changes:
        for change in method_changes[:3]:
            if not isinstance(change, Mapping):
                continue
            before = str(change.get("before") or "—")
            after = str(change.get("after") or "—")
            path = str(change.get("path") or "")
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-method">方法</span>'
                f'<span class="rh-method-before">{_esc(before)}</span>'
                '<span class="rh-arrow" aria-hidden="true">→</span>'
                f'<span class="rh-method-after">{_esc(after)}</span>'
                + (f' <span class="rh-source">{_esc(path)}</span>' if path else "")
                + "</li>"
            )
    elif methods_after and event_type == "baseline":
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-method">方法</span>'
            + _esc("、".join(str(method) for method in methods_after[:4]))
            + "（代码文本模式识别）</li>"
        )
    visible_specs = _visible_spec_changes(round_item)
    if visible_specs:
        for change in visible_specs[:3]:
            phrase = _spec_phrase(change)
            source_path = str(change.get("path") or "")
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-method">设定</span>'
                + _esc(phrase)
                + (f' <span class="rh-source">{_esc(source_path)}</span>' if source_path else "")
                + "</li>"
            )
        if len(visible_specs) > 3:
            items.append(
                f'<li class="rh-more">另有 {len(visible_specs) - 3} 项设定变化未逐条展示。</li>'
            )
    elif (
        event_type == "code_change"
        and not method_changes
        and round_item.get("methods_changed") is False
    ):
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-method">方法</span>未识别到方法集合变化'
            + ("（本轮代码未改动）" if round_item.get("code_changed") is False else "")
            + "。</li>"
        )
    related_groups = [
        item
        for item in (round_item.get("related_result_groups") or [])
        if isinstance(item, Mapping)
    ]

    def _covered_by_related(change: Mapping[str, Any]) -> bool:
        path = str(change.get("path") or "")
        if not path:
            return False
        before = change.get("before")
        after = change.get("after")
        before_state = str(change.get("before_state") or ("numeric" if isinstance(before, (int, float)) and not isinstance(before, bool) else ""))
        after_state = str(change.get("after_state") or ("numeric" if isinstance(after, (int, float)) and not isinstance(after, bool) else ""))
        for group in related_groups:
            paths = {str(item) for item in (group.get("paths") or [])}
            if path not in paths:
                continue
            if group.get("before_state") != before_state or group.get("after_state") != after_state:
                continue
            if before_state == "numeric":
                other = group.get("before")
                if not isinstance(before, (int, float)) or not isinstance(other, (int, float)):
                    continue
                if abs(float(before) - float(other)) > 1e-9:
                    continue
            if after_state == "numeric":
                other = group.get("after")
                if not isinstance(after, (int, float)) or not isinstance(other, (int, float)):
                    continue
                if abs(float(after) - float(other)) > 1e-9:
                    continue
            return True
        return False

    table_changes = round_item.get("table_changes") if isinstance(round_item.get("table_changes"), list) else []
    display_table_changes = [
        change
        for change in table_changes
        if isinstance(change, Mapping)
        and not _is_replication_change(change)
        and not _covered_by_related(change)
    ]
    replication_display_changes = [
        change
        for change in table_changes
        if isinstance(change, Mapping) and _is_replication_change(change)
    ]
    new_tables = round_item.get("new_tables") if isinstance(round_item.get("new_tables"), list) else []
    initial_results = round_item.get("initial_results") if isinstance(round_item.get("initial_results"), list) else []
    if display_table_changes:
        for change in display_table_changes[:1]:
            if not isinstance(change, Mapping):
                continue
            match_note = (
                '<span class="rh-match-note">按行序匹配</span>'
                if change.get("matching") == "row_order"
                else ""
            )
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-num">数值</span>'
                f'<span class="rh-indicator">{_esc(change.get("row_key"))} · {_esc(change.get("field"))}</span>'
                f'<span class="rh-before">{_esc(change.get("before_text") or _number_text(change.get("before")))}</span>'
                '<span class="rh-arrow" aria-hidden="true">→</span>'
                f'<span class="rh-after">{_esc(change.get("after_text") or _number_text(change.get("after")))}</span>'
                f' <span class="rh-source">{_esc(change.get("path"))} · {_esc(change.get("locator"))}</span>'
                + match_note
                + "</li>"
            )
    if replication_display_changes:
        for change in replication_display_changes[:1]:
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-method">设置</span>'
                f'<span class="rh-indicator">{_esc(change.get("row_key"))} · {_esc(change.get("field"))}</span>'
                f'<span class="rh-before">{_esc(change.get("before_text") or _number_text(change.get("before")))}</span>'
                '<span class="rh-arrow" aria-hidden="true">→</span>'
                f'<span class="rh-after">{_esc(change.get("after_text") or _number_text(change.get("after")))}</span>'
                f' <span class="rh-source">{_esc(change.get("path"))} · {_esc(change.get("locator"))}</span>'
                "（重复/模拟次数，不作结果变化）</li>"
            )
    replication_code_changes = (
        round_item.get("replication_code_changes")
        if isinstance(round_item.get("replication_code_changes"), list)
        else []
    )
    for change in replication_code_changes[:1]:
        if not isinstance(change, Mapping):
            continue
        before_text = str(
            change.get("before") or change.get("similar_to_before") or "（无）"
        )
        after_text = str(
            change.get("after") or change.get("similar_to_after") or "（无）"
        )
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-method">设置</span>'
            "代码重复/模拟次数："
            f'<span class="rh-before">{_esc(_short_text(before_text, 55))}</span>'
            '<span class="rh-arrow" aria-hidden="true">→</span>'
            f'<span class="rh-after">{_esc(_short_text(after_text, 55))}</span>'
            ' <span class="rh-source">不作结果变化</span></li>'
        )
    if event_type == "baseline" and initial_results and not display_table_changes:
        for item in initial_results[:3]:
            if not isinstance(item, Mapping):
                continue
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-num">初始</span>'
                f'<span class="rh-indicator">{_esc(item.get("row_key"))} · {_esc(item.get("field"))}</span>'
                f'= <span class="rh-after">{_esc(item.get("value_text") or _number_text(item.get("value")))}</span>'
                f' <span class="rh-source">{_esc(item.get("path"))} · {_esc(item.get("locator"))}</span></li>'
            )
    if new_tables:
        for table in new_tables[:1]:
            if not isinstance(table, Mapping):
                continue
            values = table.get("initial_values") if isinstance(table.get("initial_values"), list) else []
            first = values[0] if values and isinstance(values[0], Mapping) else None
            if first is not None:
                value_html = (
                    f'<span class="rh-indicator">{_esc(first.get("row_key"))} · {_esc(first.get("field"))}</span>'
                    f' = <span class="rh-after">{_esc(first.get("value_text") or _number_text(first.get("value")))}</span>'
                    f' <span class="rh-source">{_esc(first.get("locator"))}</span>'
                )
            else:
                value_html = f'<span class="rh-source">{_esc(table.get("summary"))}</span>'
            rows = table.get("rows")
            size_note = f"（{_esc(rows)} 行）" if rows is not None else ""
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-num">新增表</span>'
                f'<span class="rh-indicator">{_esc(table.get("path"))}</span>{size_note} '
                + value_html
                + "</li>"
            )
    lifecycle = (
        round_item.get("result_lifecycle")
        if isinstance(round_item.get("result_lifecycle"), Mapping)
        else {}
    )
    lifecycle_events_all = [
        item
        for item in (lifecycle.get("events") or [])
        if isinstance(item, Mapping)
    ]
    lifecycle_events = [
        item for item in lifecycle_events_all if not _covered_by_related(item)
    ]
    if lifecycle_events:
        lifecycle_summary = _lifecycle_brief(lifecycle_events, limit=99)
        extra_events = [
            item
            for item in lifecycle_events
            if item.get("type") != "numeric_modified"
        ][:2]
        extra_text = ""
        if extra_events:
            extra_text = "；例如 " + "；".join(
                f"{_lifecycle_event_phrase(event)}"
                f"（{_lifecycle_object_text(event)}）"
                for event in extra_events
            )
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-history">生命周期</span>'
            f'<span class="rh-indicator">结果生命周期</span>：{_esc(lifecycle_summary)}'
            f"{_esc(extra_text)}（完整事件见下方结果生命周期表）</li>"
        )
    related_groups = [
        item
        for item in (round_item.get("related_result_groups") or [])
        if isinstance(item, Mapping)
    ]
    if related_groups:
        related_bits: list[str] = []
        for group in related_groups[:2]:
            before_text = str(
                group.get("before_text") or _number_text(group.get("before"))
            )
            after_text = str(
                group.get("after_text") or _number_text(group.get("after"))
            )
            if group.get("after") is None:
                after_text = "空值/缺失"
            if group.get("before") is None:
                before_text = "空值/缺失"
            related_bits.append(
                f'{group.get("field")} '
                f'{before_text} → {after_text}'
                f'（{group.get("path_count")} 个路径、{group.get("source_count")} 个来源）'
            )
        if len(related_groups) > 2:
            related_bits.append(f"等 {len(related_groups)} 组")
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-history">跨文件</span>'
            f'<span class="rh-indicator">跨文件关联候选</span>：'
            f'{_esc("；".join(related_bits))}。相同指标名与相同前后值可能是独立实验，'
            "仅作展示候选，未确认同源（详见下方跨文件关联结果）。</li>"
        )
    model_changes = [
        item
        for item in (round_item.get("model_changes") or [])
        if isinstance(item, Mapping)
    ]
    if model_changes:
        model_bits = "；".join(
            f"{_model_event_phrase(event)}（{event.get('path')}）"
            for event in model_changes[:2]
        )
        if len(model_changes) > 2:
            model_bits += f" 等 {len(model_changes)} 项"
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-method">模型</span>'
            f'<span class="rh-indicator">模型静态分析</span>：{_esc(model_bits)}。'
            "仅表示源码中的模型定义或调用关系，不能证明已执行（详见模型与调用）。</li>"
        )
    restored_files = [
        item
        for item in (round_item.get("restored_files") or [])
        if isinstance(item, Mapping)
    ]
    for restored in restored_files[:2]:
        kind_label = "代码/配置" if restored.get("kind") == "code" else "方案文件"
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-history">恢复</span>'
            f'<span class="rh-indicator">文件恢复候选</span>：{_esc(kind_label)} '
            f'<code>{_esc(restored.get("path"))}</code> 回到第 '
            f'<a href="#round-{_esc(restored.get("target_round_id"))}">'
            f'{_esc(restored.get("target_round_id"))}</a> 轮的字节内容'
            "（仅内容一致，不代表执行或结论恢复）。</li>"
        )
    if len(restored_files) > 2:
        items.append(
            f'<li class="rh-more">另有 {len(restored_files) - 2} 个文件字节级恢复候选。</li>'
        )
    rollback_targets = [
        item
        for item in (round_item.get("rollback_targets") or [])
        if isinstance(item, Mapping)
    ]
    if rollback_targets:
        target_bits: list[str] = []
        for target in rollback_targets[:3]:
            target_round = target.get("round_id")
            details: list[str] = []
            if target.get("methods_return") and target.get("methods"):
                details.append(
                    "方法 "
                    + "、".join(str(method) for method in (target.get("methods") or [])[:2])
                    + " 相同"
                )
            matched_count = int(target.get("matched_value_count") or 0)
            if matched_count:
                details.append(f"{matched_count} 项数值相同")
            if not details:
                details.append("方法/数值匹配")
            target_bits.append(
                f'第 <a href="#round-{_esc(target_round)}">{_esc(target_round)}</a> 轮'
                f'（{_esc("、".join(details))}）'
            )
        sample_html = ""
        for target in rollback_targets:
            values = (
                target.get("matched_values")
                if isinstance(target.get("matched_values"), list)
                else []
            )
            if values and isinstance(values[0], Mapping):
                value = values[0]
                sample_html = (
                    ' <span class="rh-source">例如 '
                    f'{_esc(value.get("row_key"))} · {_esc(value.get("field"))} = '
                    f'<span class="rh-after">{_esc(value.get("value_text") or _number_text(value.get("value")))}</span>'
                    f'（第 {_esc(target.get("round_id"))} 轮 {_esc(value.get("target_locator"))}）</span>'
                )
                break
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-history">回退</span>'
            f'<span class="rh-indicator">回退候选</span>：与更早的 {"、".join(target_bits)} 匹配，'
            "疑似回到该轮状态（候选，需核对原文）。"
            f"{sample_html}</li>"
        )
    repeated_attempts = [
        item
        for item in (round_item.get("repeated_attempts") or [])
        if isinstance(item, Mapping)
    ]
    for attempt in repeated_attempts[:2]:
        target_round = attempt.get("round_id")
        methods_text = "、".join(
            str(method) for method in (attempt.get("methods") or [])[:3]
        )
        difference = (
            attempt.get("result_difference")
            if isinstance(attempt.get("result_difference"), Mapping)
            else {}
        )
        status_label = (
            "结果不同"
            if difference.get("status") == "different"
            else "结果不可比"
        )
        example_html = ""
        examples = (
            difference.get("examples")
            if isinstance(difference.get("examples"), list)
            else []
        )
        if examples and isinstance(examples[0], Mapping):
            example = examples[0]
            example_html = (
                ' 例如 <span class="rh-indicator">'
                f'{_esc(example.get("row_key"))} · {_esc(example.get("field"))}</span> '
                f'<span class="rh-before">{_esc(example.get("target_value_text") or _number_text(example.get("target_value")))}</span>'
                '<span class="rh-arrow" aria-hidden="true">→</span>'
                f'<span class="rh-after">{_esc(example.get("current_value_text") or _number_text(example.get("current_value")))}</span>'
                f' <span class="rh-source">第 {_esc(example.get("target_round_id"))} 轮 '
                f'{_esc(example.get("target_locator"))} → 本轮 {_esc(example.get("current_locator"))}</span>'
            )
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-history">重复</span>'
            f'<span class="rh-indicator">重复尝试候选</span>：与第 '
            f'<a href="#round-{_esc(target_round)}">{_esc(target_round)}</a> 轮'
            f'方法 {_esc(methods_text)} 相同，但{_esc(status_label)}。'
            f"{example_html}（候选，需核对原文）</li>"
        )
    if len(repeated_attempts) > 2:
        items.append(
            f'<li class="rh-more">另有 {len(repeated_attempts) - 2} 个重复尝试候选见下方对照表。</li>'
        )
    superseded_results = [
        item
        for item in (round_item.get("superseded_results") or [])
        if isinstance(item, Mapping)
    ]
    for record in superseded_results[:2]:
        context_parts: list[str] = []
        previous_change = record.get("previous_change_round_id")
        if previous_change:
            context_parts.append(
                f'替代第 <a href="#round-{_esc(previous_change)}">{_esc(previous_change)}</a> 轮结果'
            )
        else:
            context_parts.append("链中首次变化")
        if record.get("superseded"):
            next_round = record.get("superseded_by_round_id")
            context_parts.append(
                f'本轮值后续又被第 <a href="#round-{_esc(next_round)}">{_esc(next_round)}</a> 轮'
                f'更新为 <span class="rh-after">{_esc(_number_text(record.get("superseded_by_value")))}</span>'
            )
        else:
            context_parts.append("本轮值尚未被后续轮次更新")
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-history">替代</span>'
            f'<span class="rh-indicator">{_esc(record.get("row_key"))} · {_esc(record.get("field"))}</span> '
            f'<span class="rh-before">{_esc(record.get("previous_text"))}</span>'
            '<span class="rh-arrow" aria-hidden="true">→</span>'
            f'<span class="rh-after">{_esc(record.get("current_text"))}</span>'
            f' <span class="rh-source">{_esc(record.get("path"))} · {_esc(record.get("current_locator"))}</span>'
            f'；{"；".join(context_parts)}（链第 {_esc(record.get("change_index"))}/'
            f'{_esc(record.get("change_count"))} 步）</li>'
        )
    if len(superseded_results) > 2:
        items.append(
            f'<li class="rh-more">另有 {len(superseded_results) - 2} 条结果替代记录见下方对照表。</li>'
        )
    persistence = round_item.get("question_persistence")
    if isinstance(persistence, Mapping):
        persistence_parts: list[str] = []
        if persistence.get("methods_changed"):
            persistence_parts.append("方法/设定变化")
        if persistence.get("results_changed"):
            persistence_parts.append("结果变化")
        change_text = "、".join(persistence_parts) or "方法/结果变化"
        title = _short_text(persistence.get("question_title") or "", 40)
        title_html = f"（{_esc(title)}）" if title else ""
        excerpt = _short_text(
            persistence.get("question_excerpt")
            or persistence.get("question_title")
            or "",
            70,
        )
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-question">持续</span>'
            f'<span class="rh-indicator">问题/假设持续</span>：自第 '
            f'{_esc(persistence.get("stable_since_round_id"))} 轮起文字保持稳定'
            f'（{_esc(persistence.get("stable_round_count"))} 轮）；期间{_esc(change_text)}'
            f"{title_html}（文字候选，不代表判断未变）。"
            f'<span class="rh-excerpt">“{_esc(excerpt)}”</span> '
            f'<span class="rh-source">{_esc(persistence.get("question_path"))} · '
            f'{_esc(persistence.get("question_locator"))}</span></li>'
        )
    notes_changed = round_item.get("notes_changed") if isinstance(round_item.get("notes_changed"), list) else []
    for note in notes_changed[:1]:
        if not isinstance(note, Mapping):
            continue
        section = str(note.get("section") or "").strip()
        section_note = f' <span class="rh-section-note">§ {_esc(section)}</span>' if section else ""
        items.append(
            '<li class="rh-note-item"><span class="rh-change-kind rh-change-kind-note">文字</span>'
            f'<span class="rh-excerpt">“{_esc(_short_text(note.get("excerpt") or "", 110))}”</span>{section_note}'
            f' <span class="rh-source">{_esc(note.get("path"))}:{_esc(note.get("line"))}</span></li>'
        )
    execution = round_item.get("execution_evidence") if isinstance(round_item.get("execution_evidence"), Mapping) else {}
    if execution.get("found"):
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-exec">运行</span>发现运行类文件改动：'
            + _esc("、".join(str(path) for path in execution.get("paths") or []))
            + "（只提示存在运行记录，不能证明结果由当前代码生成）。</li>"
        )
    if not items:
        if not view_available:
            items.append('<li class="rh-empty-line">历史视图不可用，未做前后比较。</li>')
        else:
            items.append('<li class="rh-empty-line">本轮没有可列出的关键变化。</li>')
    return "".join(items)


def _render_card_details(
    round_item: Mapping[str, Any], title: str, title_source: Any
) -> str:
    """Closed-by-default details: files, claim labels, model title, short caveats."""
    lines: list[str] = []
    files_added = round_item.get("files_added") if isinstance(round_item.get("files_added"), list) else []
    files_modified = round_item.get("files_modified") if isinstance(round_item.get("files_modified"), list) else []
    files_removed = round_item.get("files_removed") if isinstance(round_item.get("files_removed"), list) else []
    files_renamed = round_item.get("files_renamed") if isinstance(round_item.get("files_renamed"), list) else []
    if files_added or files_modified or files_removed or files_renamed:
        parts = []
        for label, values in (
            ("新增", files_added),
            ("修改", files_modified),
            ("删除", files_removed),
            ("重命名", files_renamed),
        ):
            if values:
                parts.append(f"{label} {len(values)}")
        paths = [str(path) for path in (files_added + files_modified + files_removed)[:4]]
        if files_renamed:
            for rename in files_renamed[:2]:
                if isinstance(rename, Mapping):
                    paths.append(f"{rename.get('from')} → {rename.get('to')}")
        path_note = "、".join(paths)
        if len(files_added) + len(files_modified) + len(files_removed) > len(paths):
            path_note += " 等"
        lines.append(
            '<li><span class="rh-detail-label">文件</span>'
            + _esc("、".join(parts))
            + (f"：{_esc(path_note)}" if path_note else "")
            + "</li>"
        )
    code_stats = round_item.get("code_stats") if isinstance(round_item.get("code_stats"), Mapping) else {}
    if code_stats.get("source") in ("observations", "computed_from_views") and (
        isinstance(code_stats.get("added"), int)
        or isinstance(code_stats.get("removed"), int)
    ):
        added = code_stats.get("added") if isinstance(code_stats.get("added"), int) else "?"
        removed = code_stats.get("removed") if isinstance(code_stats.get("removed"), int) else "?"
        scope = "代码/配置" if code_stats.get("scope") == "code_and_config" else "代码"
        lines.append(
            f'<li><span class="rh-detail-label">行数</span>{_esc(scope)} +{_esc(added)} / −{_esc(removed)} 行'
            "（观测层统计，仅作规模参考）。</li>"
        )
    method_changes = round_item.get("method_changes") if isinstance(round_item.get("method_changes"), list) else []
    for change in method_changes[:2]:
        if not isinstance(change, Mapping):
            continue
        before_cmd = str(change.get("command_before") or "（无）")
        after_cmd = str(change.get("command_after") or "（无）")
        lines.append(
            '<li><span class="rh-detail-label">方法证据</span>'
            f"<code>{_esc(before_cmd)}</code> → <code>{_esc(after_cmd)}</code></li>"
        )
    specification_changes = (
        round_item.get("specification_changes")
        if isinstance(round_item.get("specification_changes"), list)
        else []
    )
    for change in specification_changes[:3]:
        if not isinstance(change, Mapping):
            continue
        before_text = change.get("before") or "（无）"
        after_text = change.get("after") or "（无）"
        lines.append(
            '<li><span class="rh-detail-label">设定候选</span>'
            f"<code>{_esc(before_text)}</code> → <code>{_esc(after_text)}</code>"
            "（文本模式识别，可能不代表实际拟合设定）。</li>"
        )
    notes_changed = round_item.get("notes_changed") if isinstance(round_item.get("notes_changed"), list) else []
    for note in notes_changed[1:3]:
        if not isinstance(note, Mapping):
            continue
        lines.append(
            '<li><span class="rh-detail-label">更多文字</span>'
            f"“{_esc(note.get('excerpt'))}” "
            f'<span class="rh-source">{_esc(note.get("path"))}:{_esc(note.get("line"))}</span></li>'
        )
    claim_changes = round_item.get("claim_changes") if isinstance(round_item.get("claim_changes"), list) else []
    if claim_changes:
        claim_bits = []
        for change in claim_changes[:4]:
            if isinstance(change, Mapping):
                claim_bits.append(
                    f"{change.get('claim_id') or '?'} {_claim_change_label(change.get('change'))}"
                )
        lines.append(
            '<li><span class="rh-detail-label">主张</span>审计记录 '
            + _esc(f"{len(claim_changes)} 条主张变化（模型解读）")
            + (f"：{_esc('；'.join(claim_bits))}" if claim_bits else "")
            + "。详见「研究问题与结论演化」。</li>"
        )
    uncertainty_details = round_item.get("uncertainty_details") if isinstance(round_item.get("uncertainty_details"), list) else []
    for detail in uncertainty_details[:4]:
        if isinstance(detail, str) and detail.strip():
            lines.append(
                f'<li><span class="rh-detail-label">本轮限制</span>{_esc(detail)}</li>'
            )
    if title_source == "audit":
        lines.append(
            '<li><span class="rh-model-tag">模型解读</span>'
            '<span class="rh-detail-label">审计标题</span> '
            + _esc(title)
            + "</li>"
        )
    elif title_source == "commit":
        lines.append(
            '<li><span class="rh-detail-label">提交说明</span>' + _esc(title) + "</li>"
        )
    if not lines:
        return ""
    return (
        '<details class="rh-card-details">'
        "<summary>更多细节 <span class=\"rh-details-hint\">文件、审计标题与限制</span></summary>"
        f'<ul class="rh-detail-list">{"".join(lines)}</ul>'
        "</details>"
    )


def _render_recent_cards(recent: Sequence[Mapping[str, Any]], *, audit_links: bool) -> str:
    audit_nav = ('<a href="#claims">审计主张</a><a href="#verification">证据核验</a>'
                 if audit_links else "")
    detail_label = "审计轮次详情" if audit_links else "轮次详情"
    cards: list[str] = []
    for item in recent:
        rid = item.get("id")
        event_type = item.get("event_type")
        title = item.get("title") or f"第 {rid} 轮"
        title_source = item.get("title_source")
        narrative = item.get("narrative") if isinstance(item.get("narrative"), list) else []
        narrative_text = " ".join(
            sentence.strip()
            for sentence in narrative[:4]
            if isinstance(sentence, str) and sentence.strip()
        ) or "暂无确定性叙述。"
        uncertainty_summary = item.get("uncertainty_summary")
        if not isinstance(uncertainty_summary, str) or not uncertainty_summary.strip():
            uncertainty_summary = "尚无执行记录；代码/结果变化不能证明已运行。"
        headline = item.get("headline") or f"第 {rid} 轮"
        date_text = _display_date(item.get("date")) or "日期未知"
        commit_text = str(item.get("commit") or "")
        commit_html = f'<span class="rh-commit">提交 <code>{_esc(commit_text)}</code></span>' if commit_text else ""
        details_html = _render_card_details(item, title, title_source)
        cards.append(
            f'<article class="rh-card rh-tone-{_esc(_EVENT_CSS.get(str(event_type), "unknown"))}" '
            f'id="rh-card-{_esc(rid)}">'
            '<header class="rh-card-head">'
            '<div class="rh-card-kicker">'
            f'<span class="rh-round-no">第 {_esc(rid)} 轮</span>'
            f'<span class="rh-date">{_esc(date_text)}</span>'
            f"{commit_html}"
            f"{_badge(event_type, item.get('event_label_zh'), item.get('event_label_en'), small=True)}"
            "</div>"
            f'<h3 class="rh-card-title">{_esc(headline)}</h3>'
            "</header>"
            f'<p class="rh-narrative">{_esc(narrative_text)}</p>'
            '<div class="rh-card-grid">'
            '<section class="rh-keychanges" aria-label="关键变化">'
            "<h4>关键变化</h4>"
            f'<ul class="rh-changes">{_render_key_change_items(item)}</ul>'
            f"{details_html}"
            "</section>"
            '<aside class="rh-card-side" aria-label="尚无法确认">'
            '<p class="rh-uncertainty-line">'
            '<span class="rh-uncertainty-label">尚无法确认</span>'
            f"{_esc(uncertainty_summary)}</p>"
            f'<div class="rh-chips">{_evidence_chips(item)}</div>'
            '<div class="rh-links">'
            f'<a href="#round-{_esc(rid)}">{detail_label}</a>{audit_nav}'
            "</div>"
            "</aside>"
            "</div>"
            "</article>"
        )
    return "".join(cards)


def _render_timeline(rounds: Sequence[Mapping[str, Any]]) -> str:
    rows: list[str] = []
    for item in rounds:
        rid = item.get("id")
        date_text = _display_date(item.get("date")) or "—"
        rows.append(
            '<tr class="rh-tl-row">'
            f'<td class="rh-tl-id"><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
            f'<td class="rh-tl-date">{_esc(date_text)}</td>'
            f'<td class="rh-tl-event">{_badge(item.get("event_type"), item.get("event_label_zh"), item.get("event_label_en"), small=True)}</td>'
            f'<td class="rh-tl-headline">{_esc(item.get("headline"))}</td>'
            "</tr>"
        )
    body = "".join(rows) or '<tr><td colspan="4">暂无轮次。</td></tr>'
    return (
        '<div class="rh-table-wrap">'
        '<table class="rh-timeline">'
        "<caption>全部轮次的确定性摘要；点击轮次可跳到审计详情。</caption>"
        "<thead><tr><th scope=\"col\">轮次</th><th scope=\"col\">日期</th>"
        "<th scope=\"col\">事件</th><th scope=\"col\">一句话摘要</th></tr></thead>"
        f"<tbody>{body}</tbody>"
        "</table>"
        "</div>"
    )


def _render_key_results(
    key_changes: Sequence[Mapping[str, Any]],
    initial_results: Sequence[Mapping[str, Any]],
    new_tables: Sequence[Mapping[str, Any]] = (),
) -> str:
    parts: list[str] = []
    if key_changes:
        rows: list[str] = []
        for item in key_changes[:MAX_KEY_RESULT_CHANGES]:
            match_note = (
                ' <span class="rh-match-note">按行序匹配</span>'
                if item.get("matching") == "row_order"
                else ""
            )
            rows.append(
                "<tr>"
                f'<td><a href="#round-{_esc(item.get("round_id"))}">第 {_esc(item.get("round_id"))} 轮</a></td>'
                f'<td><span class="rh-indicator">{_esc(item.get("row_key"))} · {_esc(item.get("field"))}</span>{match_note}</td>'
                f'<td class="rh-value-change"><span class="rh-before">{_esc(item.get("before_text") or _number_text(item.get("before")))}</span>'
                '<span class="rh-arrow" aria-hidden="true">→</span>'
                f'<span class="rh-after">{_esc(item.get("after_text") or _number_text(item.get("after")))}</span></td>'
                f'<td class="rh-source"><code>{_esc(item.get("path"))}</code> · {_esc(item.get("locator"))}'
                + (
                    f' <span class="rh-prev-note">对比第 {_esc(item.get("previous_round_id"))} 轮</span>'
                    if item.get("previous_round_id")
                    else ""
                )
                + "</td></tr>"
            )
        parts.append(
            '<div class="rh-table-wrap">'
            '<table class="rh-key-table">'
            "<caption>按结果/系数表优先选取，最多 12 条跨轮数值变化；仅比较相邻且均可用的历史视图。</caption>"
            '<thead><tr><th scope="col">轮次</th><th scope="col">指标</th>'
            '<th scope="col">变化</th><th scope="col">来源（路径 · 定位）</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody>"
            "</table>"
            "</div>"
        )
    elif not new_tables:
        parts.append('<p class="rh-muted">未提取到跨轮数值变化。</p>')
    if new_tables:
        table_rows: list[str] = []
        for table in new_tables[:MAX_TOTAL_NEW_TABLES]:
            if not isinstance(table, Mapping):
                continue
            rid = table.get("round_id")
            values = table.get("initial_values") if isinstance(table.get("initial_values"), list) else []
            value_parts: list[str] = []
            for value in values[:3]:
                if not isinstance(value, Mapping):
                    continue
                value_parts.append(
                    f'<span class="rh-indicator">{_esc(value.get("row_key"))} · {_esc(value.get("field"))}</span>'
                    f' = <span class="rh-after">{_esc(value.get("value_text") or _number_text(value.get("value")))}</span>'
                    f' <span class="rh-source">{_esc(value.get("locator"))}</span>'
                )
            if value_parts:
                values_html = "<br />".join(value_parts)
                if len(values) > 3:
                    values_html += f'<br /><span class="rh-more">另有 {len(values) - 3} 个首次数值</span>'
            else:
                values_html = _esc(table.get("summary") or "未提取到数值")
            rows_count = table.get("rows")
            columns_count = table.get("columns")
            size = (
                f"{_esc(rows_count)} 行 × {_esc(columns_count)} 列"
                if rows_count is not None and columns_count is not None
                else "未能解析"
            )
            table_rows.append(
                "<tr>"
                f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
                f'<td><code>{_esc(table.get("path"))}</code><div class="rh-prev-note">{size}</div></td>'
                f'<td>{values_html}</td>'
                f'<td class="rh-source">{_esc(_short_text(table.get("summary") or "", 120))}</td>'
                "</tr>"
            )
        parts.append(
            '<h4 class="rh-subhead">新增结果表（首次数值）</h4>'
            '<div class="rh-table-wrap">'
            '<table class="rh-newtable">'
            "<caption>本轮新出现的 CSV/TSV/XLSX/XLSM/DTA 结果表；数值是文件中的首次数值（无上一轮可比），"
            "不能证明由本轮代码生成。</caption>"
            '<thead><tr><th scope="col">轮次</th><th scope="col">新增结果表</th>'
            '<th scope="col">首次数值</th><th scope="col">摘要</th></tr></thead>'
            f"<tbody>{''.join(table_rows)}</tbody>"
            "</table>"
            "</div>"
        )
    if initial_results:
        items = "".join(
            '<li>'
            f'<span class="rh-indicator">{_esc(item.get("row_key"))} · {_esc(item.get("field"))}</span>'
            f' = <span class="rh-init-value">{_esc(item.get("value_text") or _number_text(item.get("value")))}</span>'
            f' <span class="rh-source"><code>{_esc(item.get("path"))}</code> · {_esc(item.get("locator"))}</span>'
            "</li>"
            for item in initial_results[:MAX_INITIAL_RESULTS]
        )
        parts.append(
            '<details class="rh-details">'
            f"<summary>基线初始结果（{len(initial_results)} 项，来自首轮历史视图）</summary>"
            f'<ul class="rh-init-list">{items}</ul>'
            "</details>"
        )
    return "".join(parts)


_LIFECYCLE_STATUS_LABELS = {
    "baseline": "基线（无相邻比较）",
    "view_unavailable": "本轮视图不可用",
    "previous_view_unavailable": "上一轮视图不可用",
    "no_tables": "无共同可比较的结果表",
    "partial": "部分比较（含解析/材料问题）",
    "not_compared": "未比较",
    "compared": "已比较",
    "reordered_compared": "列重排后按名比较",
}

_LIFECYCLE_UNRESOLVED_LABELS = {
    "material_unavailable": "材料不可用",
    "parse_error": "解析失败",
    "indeterminate": "无法判断",
    "comparison_incomplete": "比较未完成",
}

MAX_RENDERED_LIFECYCLE_EVENTS = 40


def _lifecycle_count(value: Any) -> int:
    if isinstance(value, list):
        return sum(1 for item in value if isinstance(item, str) and item.strip())
    return 0


_DIGEST_KIND_LABELS = dict(HISTORY_DIGEST_KIND_LABELS)


def _render_digest_section(history: Mapping[str, Any]) -> str:
    """Render synthesized home-page points with evidence links."""

    digest = (
        history.get("history_digest")
        if isinstance(history.get("history_digest"), Mapping)
        else {}
    )
    items = [
        item for item in (digest.get("items") or []) if isinstance(item, Mapping)
    ]
    if not items:
        return (
            '<p class="rh-muted">尚未生成首页要点；完整事件见下方时间线与各专题章节。</p>'
        )
    rows: list[str] = []
    for item in items[:20]:
        rid = str(item.get("round_id") or "")
        kind = str(item.get("kind") or "")
        summary = str(item.get("summary") or "").strip()
        detail = str(item.get("detail") or "").strip()
        boundary = str(item.get("boundary") or "").strip()
        evidence = [
            entry
            for entry in (item.get("evidence") or [])
            if isinstance(entry, Mapping) and entry.get("path")
        ]
        evidence_html = "；".join(
            f'<code>{_esc(entry.get("path"))}</code>'
            + (
                f' <span class="rh-source">{_esc(entry.get("locator"))}</span>'
                if entry.get("locator")
                else ""
            )
            for entry in evidence[:4]
        )
        candidate_html = (
            ' <span class="rh-chip rh-chip-warn">候选</span>'
            if item.get("candidate")
            else ""
        )
        rows.append(
            '<li class="rh-digest-item">'
            f'<div><span class="rh-chip rh-chip-scope">{_esc(_DIGEST_KIND_LABELS.get(kind, kind))}</span> '
            + (
                f'<a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a> '
                if rid
                else ""
            )
            + f"{candidate_html}</div>"
            f'<div class="rh-digest-summary">{_esc(summary)}</div>'
            + (
                f'<div class="rh-prev-note">{_esc(_short_text(detail, 260))}</div>'
                if detail
                else ""
            )
            + (
                f'<div class="rh-source">{_esc(_short_text(boundary, 200))}</div>'
                if boundary
                else ""
            )
            + (
                f'<div class="rh-prev-note">证据：{evidence_html}</div>'
                if evidence_html
                else ""
            )
            + "</li>"
        )
    omitted = int(digest.get("omitted") or 0)
    more = (
        f'<p class="rh-prev-note">另有 {_esc(omitted)} 条要点因展示上限未列出。</p>'
        if omitted
        else ""
    )
    return (
        '<ul class="rh-digest-list">'
        + "".join(rows)
        + "</ul>"
        + more
    )


def _render_narrative_section(history: Mapping[str, Any]) -> str:
    """Render before/after narrative change candidates."""

    rounds = [
        item
        for item in (history.get("rounds") or [])
        if isinstance(item, Mapping)
    ]
    rows: list[str] = []
    total = 0
    for round_item in rounds:
        rid = round_item.get("id")
        candidates = [
            item
            for item in (round_item.get("narrative_changes") or [])
            if isinstance(item, Mapping)
        ]
        if not candidates:
            continue
        total += len(candidates)
        for candidate in candidates[:4]:
            kind = str(candidate.get("kind") or "text_changed")
            label = {
                "conclusion_reversal": "结论反转候选",
                "result_invalidation_candidate": "结果失效候选",
                "hypothesis_change_candidate": "假设/研究问题调整候选",
                "qualifier_change_candidate": "限定条件变化候选",
                "text_changed": "文字变化",
            }.get(kind, kind)
            before = str(candidate.get("before") or "")
            after = str(candidate.get("after") or "")
            cues = [
                str(cue) for cue in (candidate.get("cues") or []) if str(cue).strip()
            ]
            cues_html = " ".join(
                f'<span class="rh-chip">{_esc(cue)}</span>' for cue in cues[:6]
            )
            before_html = (
                f'<div class="rh-narrative-before"><span class="rh-prev-note">'
                f'上一轮 {_esc(candidate.get("before_locator") or "")}</span><br />'
                f'{_esc(_short_text(before, 360))}</div>'
                if before
                else ""
            )
            after_html = (
                f'<div class="rh-narrative-after"><span class="rh-prev-note">'
                f'本轮 {_esc(candidate.get("after_locator") or "")}</span><br />'
                f'{_esc(_short_text(after, 360))}</div>'
                if after
                else ""
            )
            rows.append(
                '<li class="rh-narrative-candidate">'
                f'<div><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a> '
                f'<span class="rh-chip rh-chip-warn">{_esc(label)}</span> '
                '<span class="rh-chip">候选，需核对原文</span> '
                f'<span class="rh-source">{_esc(candidate.get("path"))}</span></div>'
                f"{before_html}{after_html}"
                + (f'<div class="rh-prev-note">线索：{cues_html}</div>' if cues_html else "")
                + "</li>"
            )
        if len(candidates) > 4:
            rows.append(
                f'<li class="rh-more">第 {_esc(rid)} 轮另有 {len(candidates) - 4} 条文字候选见数据文件。</li>'
            )
    if not rows:
        return (
            '<p class="rh-muted">未提取到研究文字变化候选；'
            "这不等同于研究文字或结论没有变化。</p>"
        )
    return (
        '<p class="rh-muted">以下是普通笔记/论文文字的前后文对照候选，'
        "基于词形、否定/反义、限定范围与数值线索；不是对结论真伪、研究质量或因果关系的判断。"
        "系统保留原文与定位，请对照下方原始上下文。</p>"
        f'<ul class="rh-narrative-list">{"".join(rows)}</ul>'
    )


def _render_structured_section(history: Mapping[str, Any]) -> str:
    """Render structured claims, questions and protocol/config parameters."""

    rounds = [
        item
        for item in (history.get("rounds") or [])
        if isinstance(item, Mapping)
    ]
    rows: list[str] = []
    for round_item in rounds:
        rid = round_item.get("id")
        claims = [
            item
            for item in (round_item.get("claims_changes") or [])
            if isinstance(item, Mapping)
        ]
        for claim in claims:
            cid = str(claim.get("claim_id") or "")
            before_status = str(claim.get("before_status") or "")
            after_status = str(claim.get("after_status") or "")
            before_statement = str(claim.get("before_statement") or "")
            after_statement = str(claim.get("after_statement") or "")
            change = str(claim.get("change") or "")
            statement_html = ""
            if before_statement != after_statement and (before_statement or after_statement):
                statement_html = (
                    f'<div class="rh-prev-note">表述：{_esc(_short_text(before_statement, 140))}'
                    f' → {_esc(_short_text(after_statement, 140))}</div>'
                )
            rows.append(
                '<li class="rh-structured-item">'
                f'<a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a> '
                f'<span class="rh-chip">结构化主张</span> '
                f'<span class="rh-indicator">{_esc(cid)}</span> '
                f"{_esc(change)}"
                + (
                    f'：<span class="rh-before">{_esc(before_status or "—")}</span>'
                    '<span class="rh-arrow" aria-hidden="true">→</span>'
                    f'<span class="rh-after">{_esc(after_status or "—")}</span>'
                    if before_status or after_status
                    else ""
                )
                + f' <span class="rh-source">{_esc(claim.get("path"))} · {_esc(claim.get("locator"))}</span>'
                + statement_html
                + "</li>"
            )
        for question in round_item.get("structured_questions") or []:
            if not isinstance(question, Mapping):
                continue
            qid = str(question.get("question_id") or "")
            added = [
                _short_text(str(note), 120)
                for note in (question.get("added_notes") or [])
                if str(note).strip()
            ]
            rows.append(
                '<li class="rh-structured-item">'
                f'<a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a> '
                '<span class="rh-chip rh-chip-warn">研究问题持续</span> '
                f'<span class="rh-indicator">{_esc(qid)}</span> '
                f"仍为 open；新增 {len(added)} 条未解决记录"
                + (f'：{_esc("；".join(added[:2]))}' if added else "")
                + f' <span class="rh-source">{_esc(question.get("path"))} · {_esc(question.get("locator"))}</span>'
                + "</li>"
            )
        for key, label in (
            ("parameter_changes", "参数调整"),
            ("parameter_added", "新增参数"),
            ("parameter_removed", "移除参数"),
        ):
            for parameter in round_item.get(key) or []:
                if not isinstance(parameter, Mapping):
                    continue
                name = str(parameter.get("parameter") or parameter.get("key") or "")
                before_text = str(parameter.get("before_text") or parameter.get("before") or "（无）")
                after_text = str(parameter.get("after_text") or parameter.get("after") or "（无）")
                rows.append(
                    '<li class="rh-structured-item">'
                    f'<a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a> '
                    f'<span class="rh-chip">协议/配置{_esc(label)}</span> '
                    f'<span class="rh-indicator">{_esc(name)}</span> '
                    f'<span class="rh-before">{_esc(_short_text(before_text, 80))}</span>'
                    '<span class="rh-arrow" aria-hidden="true">→</span>'
                    f'<span class="rh-after">{_esc(_short_text(after_text, 80))}</span> '
                    f'<span class="rh-source">{_esc(parameter.get("path"))} · {_esc(parameter.get("locator"))}</span>'
                    "</li>"
                )
        for item in round_item.get("structured_unresolved") or []:
            if not isinstance(item, Mapping):
                continue
            rows.append(
                '<li class="rh-structured-item">'
                f'<a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a> '
                '<span class="rh-chip rh-chip-warn">结构化记录未解析</span> '
                f'<code>{_esc(item.get("path"))}</code> · '
                f'{_esc(_short_text(str(item.get("reason") or item.get("detail") or ""), 140))}</li>'
            )
    if not rows:
        return (
            '<p class="rh-muted">未检测到结构化 claims / questions 或协议参数变化。'
            "未附这些文件的研究项目不会产生此类记录。</p>"
        )
    return (
        '<p class="rh-muted">来自结构化 claims/questions 文件与协议/配置文档，'
        "是文件事实而非模型解读；问题持续与参数变化均为候选，需核对原文。</p>"
        f'<ul class="rh-structured-list">{"".join(rows)}</ul>'
    )


def _render_lifecycle_section(history: Mapping[str, Any]) -> str:
    """Render result lifecycle events, availability and unresolved items."""

    lifecycle = (
        history.get("result_lifecycle")
        if isinstance(history.get("result_lifecycle"), Mapping)
        else {}
    )
    raw_rounds = history.get("rounds") if isinstance(history.get("rounds"), list) else []
    rounds = [item for item in raw_rounds if isinstance(item, Mapping)]
    counts = (
        lifecycle.get("counts_total")
        if isinstance(lifecycle.get("counts_total"), Mapping)
        else {}
    )
    events = [
        item for item in (lifecycle.get("events") or []) if isinstance(item, Mapping)
    ]
    unresolved = [
        item for item in (lifecycle.get("unresolved") or []) if isinstance(item, Mapping)
    ]
    events_omitted = int(lifecycle.get("events_omitted") or 0)
    unresolved_omitted = int(lifecycle.get("unresolved_omitted") or 0)
    parse_error_rounds = _lifecycle_count(lifecycle.get("rounds_with_parse_errors"))
    material_rounds = _lifecycle_count(lifecycle.get("rounds_with_material_problems"))
    indeterminate_rounds = _lifecycle_count(lifecycle.get("rounds_with_indeterminate"))
    incomplete_rounds = _lifecycle_count(
        lifecycle.get("rounds_with_incomplete_comparisons")
    )
    no_view_rounds = _lifecycle_count(lifecycle.get("rounds_without_views"))
    tables_compared = int(lifecycle.get("tables_compared") or 0)

    parts: list[str] = [
        '<p class="rh-muted">按相邻且均可用的历史视图记录结果的新增、修改、转为空值、空值恢复、'
        "结果行/列/文件增删、历史结果恢复与无法判断项。数据缺失（空值或缺失标记）、解析失败"
        "（非数值文本或表格未解析）、材料不可用（视图缺失、读取/大小上限）与真实删除"
        "（行/列/文件在可用且已解析的视图中消失）分开记录；结构性事件与数值汇总事件粒度不同，"
        "计数不可直接相加。</p>"
    ]

    chips: list[str] = []
    for event_type, count in sorted(
        counts.items(),
        key=lambda item: (
            list(LIFECYCLE_EVENT_LABELS).index(item[0])
            if item[0] in LIFECYCLE_EVENT_LABELS
            else 99,
            str(item[0]),
        ),
    ):
        label = LIFECYCLE_EVENT_LABELS.get(str(event_type), (str(event_type),))[0]
        chips.append(f'<span class="rh-chip">{_esc(label)} {_esc(count)}</span>')
    if chips:
        parts.append(f'<div class="rh-chips">{"".join(chips)}</div>')
    else:
        parts.append(
            '<p class="rh-muted">尚未记录到结果生命周期事件；可能是基线轮次、'
            "没有共同可比较的结果表，或相邻视图之间没有可识别的结果变化。</p>"
        )

    status_chips = [
        f'<span class="rh-chip rh-chip-scope">已比较结果表 {_esc(tables_compared)} 张</span>'
    ]
    if no_view_rounds:
        status_chips.append(
            f'<span class="rh-chip rh-chip-bad">历史视图不可用 {_esc(no_view_rounds)} 轮</span>'
        )
    if parse_error_rounds:
        status_chips.append(
            f'<span class="rh-chip rh-chip-warn">含解析失败 {_esc(parse_error_rounds)} 轮</span>'
        )
    if material_rounds:
        status_chips.append(
            f'<span class="rh-chip rh-chip-warn">含材料不可用 {_esc(material_rounds)} 轮</span>'
        )
    if indeterminate_rounds:
        status_chips.append(
            f'<span class="rh-chip rh-chip-warn">含无法判断 {_esc(indeterminate_rounds)} 轮</span>'
        )
    if incomplete_rounds:
        status_chips.append(
            f'<span class="rh-chip rh-chip-warn">含比较未完成 {_esc(incomplete_rounds)} 轮</span>'
        )
    parts.append(f'<div class="rh-chips">{"".join(status_chips)}</div>')

    if events:
        shown_events = events[:MAX_RENDERED_LIFECYCLE_EVENTS]
        rows: list[str] = []
        for event in shown_events:
            rid = event.get("round_id")
            event_type = str(event.get("type") or "")
            label = _lifecycle_event_label(event)
            path = str(event.get("path") or "")
            row_key = str(event.get("row_key") or "")
            field = str(event.get("field") or "")
            column = str(event.get("column") or "")
            target_parts: list[str] = []
            if path:
                target_parts.append(f"<code>{_esc(path)}</code>")
            if row_key:
                target_parts.append(f'<span class="rh-indicator">{_esc(row_key)}</span>')
            if column or field:
                target_parts.append(
                    f'<span class="rh-indicator">{_esc(column or field)}</span>'
                )
            target_html = " · ".join(target_parts) or "—"
            phrase = _lifecycle_event_phrase(event)
            note = str(event.get("note") or "").strip()
            note_html = (
                f'<div class="rh-prev-note">{_esc(_short_text(note, 90))}</div>'
                if note
                else ""
            )
            certainty_html = ""
            if event.get("certainty") == "candidate_row_order":
                certainty_html = ' <span class="rh-match-note">按行序匹配</span>'
            elif event.get("certainty") == "indeterminate":
                certainty_html = ' <span class="rh-match-note">无法判断</span>'
            locator = str(event.get("locator") or "")
            before_locator = str(event.get("before_locator") or "")
            locator_bits: list[str] = []
            if locator:
                locator_bits.append(_esc(locator))
            if before_locator and before_locator != locator:
                locator_bits.append(f"上轮 {_esc(before_locator)}")
            if event.get("target_round_id"):
                locator_bits.append(
                    f"第 {_esc(event.get('target_round_id'))} 轮 "
                    f"{_esc(event.get('target_locator') or '')}"
                )
            if not locator_bits:
                locator_bits.append("整个文件")
            rows.append(
                "<tr>"
                f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
                f'<td><span class="rh-chip">{_esc(label)}</span></td>'
                f"<td>{target_html}</td>"
                f'<td><span class="rh-before">{_esc(_lifecycle_event_phrase(event))}</span>'
                f"{certainty_html}{note_html}</td>"
                f'<td class="rh-source">{_esc(" · ".join(locator_bits))}</td>'
                "</tr>"
            )
        caption = (
            "按事件类型与轮次排序。结构性事件（行/列/文件增删、数值汇总）与逐单元格修改"
            "不是互斥粒度，计数不可直接相加；按行序匹配的结果带候选标记。"
        )
        if len(events) > len(shown_events):
            caption += f" 当前展示前 {len(shown_events)} 条，其余 {len(events) - len(shown_events)} 条见数据文件。"
        if events_omitted:
            caption += f" 另有 {events_omitted} 条超过顶层事件上限，仅保留在各轮 result_lifecycle 中。"
        parts.append(
            '<div class="rh-table-wrap">'
            '<table class="rh-lifecycle-table">'
            f"<caption>{_esc(caption)}</caption>"
            '<thead><tr><th scope="col">轮次</th><th scope="col">事件</th>'
            '<th scope="col">对象（路径 · 行/列或字段）</th><th scope="col">变化与说明</th>'
            '<th scope="col">来源与定位</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody>"
            "</table>"
            "</div>"
        )
    elif events_omitted:
        parts.append(
            f'<p class="rh-muted">结果生命周期共有 {events_omitted} 条事件超过顶层展示上限，'
            "完整记录见各轮 result_lifecycle 与数据文件。</p>"
        )

    if rounds:
        round_status_rows: list[str] = []
        for round_item in rounds:
            rid = round_item.get("id")
            per_round = (
                round_item.get("result_lifecycle")
                if isinstance(round_item.get("result_lifecycle"), Mapping)
                else {}
            )
            status = str(per_round.get("status") or "")
            status_label = _LIFECYCLE_STATUS_LABELS.get(status, status or "未知")
            per_events = [
                item
                for item in (per_round.get("events") or [])
                if isinstance(item, Mapping)
            ]
            count_text = _lifecycle_brief(per_events, limit=99) or "无事件"
            unresolved_count = len(
                [
                    item
                    for item in (per_round.get("unresolved") or [])
                    if isinstance(item, Mapping)
                ]
            )
            round_status_rows.append(
                f'<li><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a>：'
                f"{_esc(status_label)}；{_esc(count_text)}；未解决 {_esc(unresolved_count)} 项</li>"
            )
        parts.append(
            '<details class="rh-details">'
            f"<summary>各轮结果生命周期状态（{len(rounds)} 轮）</summary>"
            f'<ul class="rh-lifecycle-rounds">{"".join(round_status_rows)}</ul>'
            "</details>"
        )

    if unresolved or unresolved_omitted:
        unresolved_items: list[str] = []
        for item in unresolved:
            rid = item.get("round_id")
            path = str(item.get("path") or "")
            status = str(item.get("status") or "")
            status_label = _LIFECYCLE_UNRESOLVED_LABELS.get(status, status or "未分类")
            reason = str(item.get("reason") or "")
            detail = str(item.get("detail") or "")
            bits: list[str] = []
            if rid:
                bits.append(f"第 {rid} 轮")
            if path:
                bits.append(path)
            bits.append(status_label)
            if reason:
                bits.append(reason)
            if detail:
                bits.append(detail)
            unresolved_items.append(
                "<li>" + _esc(" · ".join(bits)) + "</li>"
            )
        if unresolved_omitted:
            unresolved_items.append(
                f"<li>另有 {unresolved_omitted} 条未解决项超过展示上限，见数据文件。</li>"
            )
        parts.append(
            '<details class="rh-details">'
            f"<summary>未解决项：解析失败、材料不可用与无法判断（{len(unresolved) + unresolved_omitted} 条）</summary>"
            f'<ul class="rh-lifecycle-unresolved">{"".join(unresolved_items)}</ul>'
            "</details>"
        )
    return "".join(parts)


def _render_related_results_section(history: Mapping[str, Any]) -> str:
    """Render cross-file same-metric, same-before/after candidate groups."""

    related = (
        history.get("related_results")
        if isinstance(history.get("related_results"), Mapping)
        else {}
    )
    groups = [
        item for item in (related.get("groups") or []) if isinstance(item, Mapping)
    ]
    meta = related.get("meta") if isinstance(related.get("meta"), Mapping) else {}
    parts: list[str] = [
        '<p class="rh-muted">同一轮中，若多张结果表出现相同指标名且 before/after 数值相同'
        "（容差 1e-9），会列为跨文件关联候选；同一张表内多行相同数值不成组。"
        "候选只表示数值形态相同，可能来自彼此独立的实验，未确认同源，也未合并或删除原始"
        " table_changes；每个来源都保留在下方。</p>"
    ]
    if not groups:
        omitted = int(meta.get("groups_omitted") or 0)
        if omitted:
            parts.append(
                f'<p class="rh-muted">共有 {omitted} 组跨文件关联候选超过展示上限，未在页面展示。</p>'
            )
        else:
            parts.append(
                '<p class="rh-muted">未检测到跨文件同指标且同前后值的候选组。</p>'
            )
        return "".join(parts)

    chips = [
        f'<span class="rh-chip rh-chip-scope">候选组 {_esc(len(groups))}</span>'
    ]
    source_total = sum(int(group.get("source_count") or 0) for group in groups)
    path_total = sum(int(group.get("path_count") or 0) for group in groups)
    chips.append(f'<span class="rh-chip">来源 {_esc(source_total)}</span>')
    chips.append(f'<span class="rh-chip">涉及路径 {_esc(path_total)}</span>')
    if int(meta.get("long_format_groups") or 0):
        chips.append(
            f'<span class="rh-chip rh-chip-warn">long-format {_esc(meta.get("long_format_groups"))}</span>'
        )
    parts.append(f'<div class="rh-chips">{"".join(chips)}</div>')

    items: list[str] = []
    for group in groups:
        rid = group.get("round_id")
        field = str(group.get("field") or "")
        before_text = str(
            group.get("before_text") or _number_text(group.get("before"))
        )
        after_text = str(group.get("after_text") or _number_text(group.get("after")))
        direction = str(group.get("direction") or "")
        before_state = str(group.get("before_state") or "")
        after_state = str(group.get("after_state") or "")
        if direction == "removed" or (
            before_state == "numeric" and after_state in {"empty", "missing", "absent"}
        ):
            after_text = "空值/缺失（数据缺失，不是删除）"
        elif direction == "added" or (
            before_state in {"empty", "missing", "absent"}
            and after_state == "numeric"
        ):
            before_text = "空值/缺失"
        paths = [
            str(path) for path in (group.get("paths") or []) if str(path).strip()
        ]
        path_html = "、".join(f"<code>{_esc(path)}</code>" for path in paths)
        sources = [
            item for item in (group.get("sources") or []) if isinstance(item, Mapping)
        ]
        source_rows: list[str] = []
        for source in sources:
            source_path = str(source.get("path") or "")
            row_key = str(source.get("row_key") or "")
            locator = str(source.get("locator") or "")
            matching = str(source.get("matching") or "")
            match_note = (
                ' <span class="rh-match-note">按行序匹配</span>'
                if matching == "row_order"
                else ""
            )
            source_rows.append(
                "<li><code>"
                + _esc(source_path)
                + "</code>"
                + (f' · <span class="rh-indicator">{_esc(row_key)}</span>' if row_key else "")
                + (f" · {_esc(locator)}" if locator else "")
                + match_note
                + "</li>"
            )
        sources_html = (
            '<details class="rh-details">'
            f"<summary>全部来源（{len(sources)}）</summary>"
            f'<ul class="rh-related-sources">{"".join(source_rows)}</ul>'
            "</details>"
            if source_rows
            else ""
        )
        if group.get("sources_truncated"):
            sources_html += (
                f'<p class="rh-prev-note">另有 {_esc(group.get("sources_omitted"))} 个来源'
                "超过单组上限，见 related_results 的 meta。</p>"
            )
        long_format_note = (
            '<span class="rh-match-note">long-format：不同行键的相同数值，关联更弱</span>'
            if group.get("long_format")
            else ""
        )
        note = str(group.get("note") or "").strip()
        items.append(
            '<li class="rh-related-group">'
            '<div>'
            f'<a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a> '
            f'<span class="rh-indicator">{_esc(field)}</span> '
            f'<span class="rh-before">{_esc(before_text)}</span>'
            '<span class="rh-arrow" aria-hidden="true">→</span>'
            f'<span class="rh-after">{_esc(after_text)}</span> '
            '<span class="rh-chip">候选，未确认同源</span>'
            f"{long_format_note}"
            f'<div class="rh-prev-note">涉及 {_esc(group.get("path_count"))} 张结果表：{path_html}；'
            f'共 {_esc(group.get("source_count"))} 个来源</div>'
            + (f'<div class="rh-prev-note">{_esc(_short_text(note, 180))}</div>' if note else "")
            + "</div>"
            + sources_html
            + "</li>"
        )
    parts.append(f'<ul class="rh-related-list">{"".join(items)}</ul>')
    groups_omitted = int(meta.get("groups_omitted") or 0)
    if groups_omitted:
        parts.append(
            f'<p class="rh-prev-note">另有 {groups_omitted} 组候选超过展示上限，'
            "见 related_results 的 meta 与 limitations。</p>"
        )
    return "".join(parts)


def _render_model_section(history: Mapping[str, Any]) -> str:
    """Render Python AST model inventory and static model-change events."""

    tracking = (
        history.get("model_tracking")
        if isinstance(history.get("model_tracking"), Mapping)
        else {}
    )
    events = [
        item
        for item in (tracking.get("events") or [])
        if isinstance(item, Mapping)
    ]
    raw_rounds = history.get("rounds") if isinstance(history.get("rounds"), list) else []
    rounds = [item for item in raw_rounds if isinstance(item, Mapping)]
    analyses: list[tuple[str, Mapping[str, Any]]] = []
    for round_item in rounds:
        analysis = round_item.get("model_analysis")
        if isinstance(analysis, Mapping):
            analyses.append((str(round_item.get("id") or ""), analysis))

    parts: list[str] = [
        '<p class="rh-muted">Python 模型定义、变量别名、重赋值与训练/预测调用关系来自 AST '
        "静态分析：只解析源码，不导入或执行被分析代码。"
        '<strong>已定义</strong>指源码中实例化并绑定为模型变量；'
        '<strong>被调用</strong>指静态解析到 fit/predict 类方法的模型；'
        '<strong>已执行</strong>无法由静态分析确认（execution.confirmed 恒为 false）。'
        "模型替换时同一轮的调用类变化随替换归并，不重复报告。</p>"
    ]
    if not analyses:
        parts.append(
            '<p class="rh-muted">没有可展示的 Python 模型静态分析记录；'
            "未分析到 Python 文件或历史视图不可用。</p>"
        )
        return "".join(parts)

    counts = (
        tracking.get("counts")
        if isinstance(tracking.get("counts"), Mapping)
        else {}
    )
    chips: list[str] = []
    for event_type in MODEL_EVENT_LABELS:
        count = counts.get(event_type)
        if count:
            chips.append(
                f'<span class="rh-chip">{_esc(MODEL_EVENT_LABELS[event_type][0])} {_esc(count)}</span>'
            )
    if not chips:
        chips.append('<span class="rh-chip">未检测到模型变化事件</span>')
    chips.append(
        f'<span class="rh-chip rh-chip-warn">已执行：未确认（静态分析）</span>'
    )
    parts.append(f'<div class="rh-chips">{"".join(chips)}</div>')

    if events:
        rows: list[str] = []
        for event in events[:40]:
            rid = event.get("round_id")
            event_type = str(event.get("type") or "")
            label = MODEL_EVENT_LABELS.get(event_type, (event_type,))[0]
            target_parts = [
                f"<code>{_esc(event.get('path'))}</code>",
                f'<span class="rh-indicator">{_esc(event.get("model"))}</span>',
            ]
            if event.get("call"):
                target_parts.append(f'调用 {_esc(event.get("call"))}')
            phrase = _model_event_phrase(event)
            params_html = ""
            changed_params = [
                item
                for item in (event.get("changed_params") or [])
                if isinstance(item, Mapping)
            ]
            if changed_params:
                params_html = (
                    '<div class="rh-prev-note">'
                    + "；".join(
                        f'{_esc(item.get("parameter"))}：'
                        f'{_esc(item.get("before_text"))} → {_esc(item.get("after_text"))}'
                        for item in changed_params[:4]
                    )
                    + "</div>"
                )
            rows.append(
                "<tr>"
                f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
                f'<td><span class="rh-chip">{_esc(label)}</span></td>'
                f'<td>{" · ".join(target_parts)}</td>'
                f'<td><span class="rh-before">{_esc(phrase)}</span>{params_html}</td>'
                f'<td class="rh-source">{_esc(event.get("locator") or "—")}</td>'
                "</tr>"
            )
        omitted = int(tracking.get("events_omitted") or 0)
        caption = (
            "模型定义、替换与调用关系均为静态候选；种子/随机性参数变化不记为模型定义调整。"
            "未识别到模型不等于没有使用模型。"
        )
        if omitted:
            caption += f" 另有 {omitted} 条超过顶层上限，见各轮 model_changes。"
        parts.append(
            '<div class="rh-table-wrap">'
            '<table class="rh-model-table">'
            f"<caption>{_esc(caption)}</caption>"
            '<thead><tr><th scope="col">轮次</th><th scope="col">模型事件</th>'
            '<th scope="col">对象（路径 · 模型/调用）</th><th scope="col">变化</th>'
            '<th scope="col">定位</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody>"
            "</table></div>"
        )

    inventory_rows: list[str] = []
    unresolved_items: list[str] = []
    for rid, analysis in analyses:
        files = [
            item for item in (analysis.get("files") or []) if isinstance(item, Mapping)
        ]
        defined = [
            item
            for item in (analysis.get("defined_models") or [])
            if isinstance(item, Mapping)
        ]
        called = [
            item
            for item in (analysis.get("called_models") or [])
            if isinstance(item, Mapping)
        ]
        training = analysis.get("training_calls") or []
        prediction = analysis.get("prediction_calls") or []
        reassignments = analysis.get("reassignments") or []
        unresolved = analysis.get("unresolved") or []

        def class_list(items: Sequence[Mapping[str, Any]], limit: int = 4) -> str:
            names: list[str] = []
            for item in items:
                name = str(item.get("class") or "")
                if name and name not in names:
                    names.append(name)
            shown = "、".join(names[:limit])
            more = len(names) - len(names[:limit])
            return (shown + (f" 等 {more} 个" if more > 0 else "")) or "—"

        inventory_rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
            f'<td>{class_list(defined)}<div class="rh-prev-note">{len(files)} 个 Python 文件</div></td>'
            f"<td>{class_list(called)}</td>"
            f"<td>{len(training)} 次训练 · {len(prediction)} 次预测</td>"
            f"<td>{len(reassignments)} 次重赋值 / {len(unresolved)} 项未解析</td>"
            '<td><span class="rh-chip rh-chip-warn">未确认</span></td>'
            "</tr>"
        )
        for item in unresolved[:8]:
            unresolved_items.append(
                f"<li>第 {_esc(rid)} 轮 · <code>{_esc(item.get('path'))}</code> · "
                f"{_esc(item.get('kind'))} · {_esc(_short_text(item.get('message') or '', 140))}"
                + (f"（{_esc(item.get('locator'))}）" if item.get("locator") else "")
                + "</li>"
            )
    parts.append(
        '<details class="rh-details" open>'
        "<summary>各轮模型静态清单（已定义 / 被调用 / 未确认执行）</summary>"
        '<div class="rh-table-wrap">'
        '<table class="rh-model-inventory">'
        '<thead><tr><th scope="col">轮次</th><th scope="col">已定义模型（静态）</th>'
        '<th scope="col">被调用模型（静态）</th><th scope="col">调用数</th>'
        '<th scope="col">重赋值 / 未解析</th><th scope="col">已执行</th></tr></thead>'
        f"<tbody>{''.join(inventory_rows)}</tbody>"
        "</table></div>"
        '<p class="rh-prev-note">调用数来自 AST 识别到的 fit/predict 类调用；'
        "未解析项包括动态 getattr/eval/importlib、无法解析的接收者与歧义绑定。</p>"
        "</details>"
    )
    if unresolved_items:
        parts.append(
            '<details class="rh-details">'
            f"<summary>模型静态分析未解析项（展示 {len(unresolved_items)} 条）</summary>"
            f'<ul class="rh-model-unresolved">{"".join(unresolved_items)}</ul>'
            "</details>"
        )
    return "".join(parts)


def _render_restored_files_section(history: Mapping[str, Any]) -> str:
    """Render byte-identical code/config and protocol restoration candidates."""

    items = [
        item
        for item in (history.get("restored_files") or [])
        if isinstance(item, Mapping)
    ]
    if not items:
        return (
            '<p class="rh-muted">未检测到与更早非相邻轮次字节级一致的代码/配置或方案文件恢复候选。</p>'
        )
    rows: list[str] = []
    for item in items[:40]:
        kind = str(item.get("kind") or "")
        kind_label = "代码/配置" if kind == "code" else "方案文件" if kind == "protocol" else kind
        matches = [
            str(value) for value in (item.get("matching_round_ids") or []) if str(value)
        ]
        match_text = "、".join(matches)
        sha = str(item.get("sha256") or "")
        rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(item.get("round_id"))}">'
            f'第 {_esc(item.get("round_id"))} 轮</a></td>'
            f'<td><code>{_esc(item.get("path"))}</code></td>'
            f'<td><span class="rh-chip">{_esc(kind_label)}</span></td>'
            f"<td>第 {_esc(item.get('target_round_id'))} 轮"
            + (f'<div class="rh-prev-note">匹配第 {_esc(match_text)} 轮</div>' if match_text else "")
            + "</td>"
            f'<td class="rh-source"><code>{_esc(sha[:12])}</code> · whole file</td>'
            "</tr>"
        )
    shown = min(len(items), 40)
    note = (
        "只比较字节哈希：文件与更早非相邻轮次完全一致且不同于上一轮时列出。"
        "代码/配置或方案文件恢复只表示内容一致，不自动抑制方法/模型变化事件，"
        "也不代表执行、结论或研究判断恢复；文档恢复不计入。"
    )
    if len(items) > shown:
        note += f" 另有 {len(items) - shown} 条见数据文件。"
    return (
        '<div class="rh-chips">'
        f'<span class="rh-chip rh-chip-scope">恢复候选 {_esc(len(items))}</span>'
        "</div>"
        '<div class="rh-table-wrap">'
        '<table class="rh-restored-table">'
        f"<caption>{_esc(note)}</caption>"
        '<thead><tr><th scope="col">轮次</th><th scope="col">文件</th>'
        '<th scope="col">类型</th><th scope="col">回到更早轮次</th>'
        '<th scope="col">来源（哈希 · 定位）</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody>"
        "</table></div>"
    )


def _render_history_depth_section(history: Mapping[str, Any]) -> str:
    """Render earlier-round rollback, repeated attempts, supersession and persistence."""
    raw_rounds = history.get("rounds") if isinstance(history.get("rounds"), list) else []
    rounds = [item for item in raw_rounds if isinstance(item, Mapping)]
    raw_superseded = (
        history.get("superseded_results")
        if isinstance(history.get("superseded_results"), list)
        else []
    )
    superseded = [item for item in raw_superseded if isinstance(item, Mapping)]
    if not superseded:
        for round_item in rounds:
            per_round = (
                round_item.get("superseded_results")
                if isinstance(round_item.get("superseded_results"), list)
                else []
            )
            for record in per_round:
                if isinstance(record, Mapping):
                    superseded.append(record)
    raw_spans = (
        history.get("question_persistence")
        if isinstance(history.get("question_persistence"), list)
        else []
    )
    spans = [item for item in raw_spans if isinstance(item, Mapping)]
    if not spans:
        latest_by_start: dict[str, Mapping[str, Any]] = {}
        for round_item in rounds:
            persistence = round_item.get("question_persistence")
            if isinstance(persistence, Mapping):
                latest_by_start[str(persistence.get("stable_since_round_id") or "")] = (
                    persistence
                )
        spans = list(latest_by_start.values())

    truncated_bits: list[str] = []

    # --- rollback targets -------------------------------------------------
    rollback_rows: list[str] = []
    for round_item in rounds:
        targets = [
            target
            for target in (round_item.get("rollback_targets") or [])
            if isinstance(target, Mapping)
        ]
        if not targets:
            continue
        rid = round_item.get("id")
        target_bits: list[str] = []
        matched_items: list[str] = []
        for target in targets:
            target_round = target.get("round_id")
            details: list[str] = []
            if target.get("methods_match") and target.get("methods"):
                methods_text = "、".join(
                    str(method) for method in (target.get("methods") or [])[:3]
                )
                details.append(
                    "方法 "
                    + methods_text
                    + (" 回退" if target.get("methods_return") else " 相同")
                )
            matched_count = int(target.get("matched_value_count") or 0)
            if matched_count:
                details.append(f"数值回退 {matched_count} 项")
            if not details:
                details.append("方法/数值匹配")
            baseline_note = (
                ' <span class="rh-prev-note">基线</span>'
                if target.get("is_baseline")
                else ""
            )
            target_bits.append(
                f'<a href="#round-{_esc(target_round)}">第 {_esc(target_round)} 轮</a>'
                f"{baseline_note}：{_esc('、'.join(details))}"
            )
            values = (
                target.get("matched_values")
                if isinstance(target.get("matched_values"), list)
                else []
            )
            for value in values[:2]:
                if not isinstance(value, Mapping):
                    continue
                matched_items.append(
                    '<li><span class="rh-indicator">'
                    f'{_esc(value.get("row_key"))} · {_esc(value.get("field"))}</span> = '
                    f'<span class="rh-after">{_esc(value.get("value_text") or _number_text(value.get("value")))}</span>'
                    f' <span class="rh-source">本轮 {_esc(value.get("current_locator"))}；'
                    f'第 {_esc(target_round)} 轮 {_esc(value.get("target_locator"))}</span></li>'
                )
            if target.get("matched_values_truncated"):
                truncated_bits.append("回退匹配数值")
                matched_items.append(
                    f'<li class="rh-more">第 {_esc(target_round)} 轮另有匹配数值未逐条展示'
                    f"（共 {matched_count} 项）。</li>"
                )
            if target.get("method_basis_truncated"):
                truncated_bits.append("回退方法依据")
        matched_html = (
            f'<ul class="rh-mini-list">{"".join(matched_items)}</ul>'
            if matched_items
            else '<span class="rh-muted-inline">仅方法集合匹配，未提取到数值回退</span>'
        )
        rollback_rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a>'
            f'<div class="rh-prev-note">{_esc(round_item.get("event_label_zh") or "")}</div></td>'
            f'<td>{"<br />".join(target_bits)}</td>'
            f"<td>{matched_html}</td>"
            '<td class="rh-source">候选；不证明研究意图回退或结论/笔记同步回退，需核对原文。</td>'
            "</tr>"
        )
    parts: list[str] = ['<h4 class="rh-subhead">回退候选（任意更早轮次）</h4>']
    if rollback_rows:
        parts.append(
            '<div class="rh-table-wrap"><table class="rh-depth-table">'
            "<caption>本轮方法集合或数值回到更早轮次（不限于第 01 轮）；按目标轮次从早到晚最多展示 "
            f"{MAX_ROLLBACK_TARGETS} 个；每个目标最多展示 {MAX_TARGET_MATCHED_VALUES} 个匹配数值。"
            "回退候选不是动作发生或结论回退的证明。</caption>"
            '<thead><tr><th scope="col">轮次</th><th scope="col">更早目标轮次</th>'
            '<th scope="col">回退到目标的数值</th><th scope="col">匹配依据与边界</th></tr></thead>'
            f"<tbody>{''.join(rollback_rows)}</tbody></table></div>"
        )
    else:
        parts.append(
            '<p class="rh-muted">未检测到方法或数值回到更早轮次的候选。</p>'
        )

    # --- repeated attempts ------------------------------------------------
    repeated_rows: list[str] = []
    for round_item in rounds:
        attempts = [
            attempt
            for attempt in (round_item.get("repeated_attempts") or [])
            if isinstance(attempt, Mapping)
        ]
        rid = round_item.get("id")
        for attempt in attempts:
            target_round = attempt.get("round_id")
            methods_text = "、".join(
                str(method) for method in (attempt.get("methods") or [])[:4]
            )
            basis_items: list[str] = []
            for basis in attempt.get("method_basis") or []:
                if not isinstance(basis, Mapping):
                    continue
                refs: list[str] = []
                current = basis.get("current")
                target = basis.get("target")
                if isinstance(current, Mapping):
                    refs.append(
                        f'本轮 <code>{_esc(current.get("path"))}</code> · '
                        f'{_esc(current.get("locator"))}'
                    )
                if isinstance(target, Mapping):
                    refs.append(
                        f'第 {_esc(target_round)} 轮 <code>{_esc(target.get("path"))}</code> · '
                        f'{_esc(target.get("locator"))}'
                    )
                basis_items.append(
                    f'<li><strong>{_esc(basis.get("method"))}</strong>：{"；".join(refs)}</li>'
                )
            basis_html = (
                f'<ul class="rh-mini-list">{"".join(basis_items)}</ul>'
                if basis_items
                else '<span class="rh-muted-inline">未记录代码定位</span>'
            )
            if attempt.get("method_basis_truncated"):
                truncated_bits.append("重复尝试方法依据")
                basis_html += '<div class="rh-prev-note">方法集合多于 4 项，仅展示前 4 项依据。</div>'
            difference = (
                attempt.get("result_difference")
                if isinstance(attempt.get("result_difference"), Mapping)
                else {}
            )
            status = str(difference.get("status") or "")
            status_label = "结果不同" if status == "different" else "结果不可比"
            status_class = "rh-status-diff" if status == "different" else "rh-status-incomp"
            examples_html_items: list[str] = []
            examples = (
                difference.get("examples")
                if isinstance(difference.get("examples"), list)
                else []
            )
            for example in examples:
                if not isinstance(example, Mapping):
                    continue
                examples_html_items.append(
                    '<li><span class="rh-indicator">'
                    f'{_esc(example.get("row_key"))} · {_esc(example.get("field"))}</span> '
                    f'<span class="rh-before">{_esc(example.get("target_value_text") or _number_text(example.get("target_value")))}</span>'
                    '<span class="rh-arrow" aria-hidden="true">→</span>'
                    f'<span class="rh-after">{_esc(example.get("current_value_text") or _number_text(example.get("current_value")))}</span>'
                    f' <span class="rh-source">第 {_esc(target_round)} 轮 '
                    f'{_esc(example.get("target_locator"))} → 本轮 '
                    f'{_esc(example.get("current_locator"))}</span></li>'
                )
            if difference.get("examples_truncated"):
                truncated_bits.append("重复尝试结果样例")
                examples_html_items.append(
                    f'<li class="rh-more">另有结果差异样例未逐条展示'
                    f'（共 {_esc(difference.get("different_value_count"))} 项不同）。</li>'
                )
            examples_html = (
                f'<ul class="rh-mini-list">{"".join(examples_html_items)}</ul>'
                if examples_html_items
                else ""
            )
            risk_html = (
                '<div class="rh-prev-note">含按行序匹配，存在错配风险。</div>'
                if difference.get("matching_risk")
                else ""
            )
            repeated_rows.append(
                "<tr>"
                f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
                f'<td><a href="#round-{_esc(target_round)}">第 {_esc(target_round)} 轮</a>'
                f'<div class="rh-prev-note">早 {_esc(attempt.get("distance"))} 轮</div></td>'
                f'<td><strong>{_esc(methods_text)}</strong>{basis_html}</td>'
                f'<td><span class="rh-status {status_class}">{_esc(status_label)}</span> '
                f'{_esc(difference.get("summary") or "")}{examples_html}{risk_html}'
                '<div class="rh-prev-note">候选，需核对原文；不等同重复劳动或错误。</div></td>'
                "</tr>"
            )
    parts.append('<h4 class="rh-subhead">重复尝试候选</h4>')
    if repeated_rows:
        parts.append(
            '<div class="rh-table-wrap"><table class="rh-depth-table">'
            "<caption>本轮方法集合相对上一轮改变，并回到更早非相邻轮次的同一非空方法集合，"
            "而数值结果不同或不可比；连续使用同一方法不会列为重复尝试，结果相同者按回退候选记录。"
            f"每个回退目标最多展示 {MAX_REPEATED_VALUE_SAMPLES} 个结果差异样例。</caption>"
            '<thead><tr><th scope="col">轮次</th><th scope="col">更早轮次</th>'
            '<th scope="col">方法依据（本轮 ↔ 目标）</th>'
            '<th scope="col">结果差异概况</th></tr></thead>'
            f"<tbody>{''.join(repeated_rows)}</tbody></table></div>"
        )
    else:
        parts.append(
            '<p class="rh-muted">未检测到重复尝试候选；连续使用同一方法不会被列为重复尝试。</p>'
        )

    # --- superseded chains ------------------------------------------------
    superseded_rows: list[str] = []
    for record in superseded[:MAX_SUPERSEDED_RESULTS]:
        rid = record.get("round_id")
        path = str(record.get("path") or "")
        row_key = str(record.get("row_key") or "")
        field = str(record.get("field") or "")
        context_bits: list[str] = []
        previous_change = record.get("previous_change_round_id")
        if previous_change:
            context_bits.append(
                f'此前变化轮 <a href="#round-{_esc(previous_change)}">第 {_esc(previous_change)} 轮</a>'
            )
        else:
            context_bits.append("此前变化轮无（链首）")
        context_bits.append(
            f'链第 {_esc(record.get("change_index"))}/{_esc(record.get("change_count"))} 步'
        )
        if record.get("superseded"):
            next_round = record.get("superseded_by_round_id")
            context_bits.append(
                f'本轮值被 <a href="#round-{_esc(next_round)}">第 {_esc(next_round)} 轮</a>'
                f' 更新为 <span class="rh-after">{_esc(_number_text(record.get("superseded_by_value")))}</span>（已替代）'
            )
        else:
            context_bits.append("本轮值尚未被后续轮次替代")
        if record.get("chain_truncated"):
            truncated_bits.append("结果替代链步骤")
            context_bits.append(
                f'更早 {_esc(record.get("omitted_change_count"))} 步未保存（链截断）'
            )
        locator_bits = [
            f'本轮 <code>{_esc(path)}</code> · {_esc(record.get("current_locator"))}'
        ]
        if record.get("previous_round_id"):
            locator_bits.append(
                f'第 {_esc(record.get("previous_round_id"))} 轮 · '
                f'{_esc(record.get("previous_locator"))}'
            )
        matching_note = (
            ' <span class="rh-match-note">按行序匹配</span>'
            if record.get("matching") == "row_order"
            else ""
        )
        superseded_rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
            f'<td><span class="rh-indicator">{_esc(row_key)} · {_esc(field)}</span>'
            f'<div class="rh-prev-note"><code>{_esc(path)}</code></div></td>'
            '<td class="rh-value-change">'
            f'<span class="rh-before">{_esc(record.get("previous_text"))}</span>'
            '<span class="rh-arrow" aria-hidden="true">→</span>'
            f'<span class="rh-after">{_esc(record.get("current_text"))}</span>{matching_note}</td>'
            f'<td>{"；".join(context_bits)}</td>'
            f'<td class="rh-source">{"；".join(locator_bits)}</td>'
            "</tr>"
        )
    parts.append('<h4 class="rh-subhead">结果替代链（同一表/行键/字段的多轮数值变化）</h4>')
    if superseded_rows:
        parts.append(
            '<div class="rh-table-wrap"><table class="rh-depth-table">'
            "<caption>同一表/行键/字段在相邻历史视图比较中至少发生两次数值变化时，按轮次串联；"
            "排除重复/模拟次数字段，包含样本字段；按行序匹配的链可能错配；"
            "数值被后续更新不等于研究结论被替代。</caption>"
            '<thead><tr><th scope="col">变化轮次</th><th scope="col">指标</th>'
            '<th scope="col">此前值 → 当前值</th>'
            '<th scope="col">链式上下文（此前变化轮 / 是否被更新值替代）</th>'
            '<th scope="col">证据定位</th></tr></thead>'
            f"<tbody>{''.join(superseded_rows)}</tbody></table></div>"
        )
    else:
        parts.append(
            '<p class="rh-muted">未检测到多轮链式数值变化（同一字段至少两次变化）的结果替代记录。</p>'
        )

    # --- question persistence --------------------------------------------
    persistence_rows: list[str] = []
    for span in spans:
        start_round = span.get("stable_since_round_id")
        through_round = span.get("stable_through_round_id")
        title = _short_text(span.get("question_title") or "", 80)
        excerpt = _short_text(
            span.get("question_excerpt")
            or span.get("question_title")
            or "",
            120,
        )
        text_bits: list[str] = []
        if title:
            text_bits.append(f'<div class="rh-indicator">{_esc(title)}</div>')
        if excerpt and excerpt != title:
            text_bits.append(f'<div class="rh-excerpt">“{_esc(excerpt)}”</div>')
        if not text_bits:
            text_bits.append('<span class="rh-muted-inline">未提取到问题文字</span>')

        def round_links(values: Any) -> str:
            if not isinstance(values, list):
                return ""
            return "、".join(
                f'<a href="#round-{_esc(str(rid))}">第 {_esc(str(rid))} 轮</a>'
                for rid in values
            )

        change_bits: list[str] = []
        if round_links(span.get("method_change_round_ids")):
            change_bits.append(
                "方法：" + round_links(span.get("method_change_round_ids"))
            )
        if round_links(span.get("specification_change_round_ids")):
            change_bits.append(
                "设定：" + round_links(span.get("specification_change_round_ids"))
            )
        if round_links(span.get("result_change_round_ids")):
            change_bits.append(
                "结果：" + round_links(span.get("result_change_round_ids"))
            )
        change_html = (
            "<br />".join(change_bits)
            if change_bits
            else '<span class="rh-muted-inline">未记录到具体变化轮次</span>'
        )
        persistence_rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(start_round)}">第 {_esc(start_round)} 轮</a> → '
            f'<a href="#round-{_esc(through_round)}">第 {_esc(through_round)} 轮</a>'
            f'<div class="rh-prev-note">连续 {_esc(span.get("stable_round_count"))} 轮</div></td>'
            f'<td>{"".join(text_bits)}'
            f'<div class="rh-source">{_esc(span.get("question_path"))} · '
            f'{_esc(span.get("question_locator"))}</div></td>'
            f"<td>{change_html}</td>"
            '<td class="rh-source">文字层持续，不代表研究判断或结论未变；候选，需核对原文。</td>'
            "</tr>"
        )
    parts.append('<h4 class="rh-subhead">研究问题/假设持续</h4>')
    if persistence_rows:
        parts.append(
            '<div class="rh-table-wrap"><table class="rh-depth-table">'
            "<caption>可识别的问题/假设标题或正文行在至少连续两轮中文字一致，"
            "且稳定起始轮之后出现过方法、设定或结果变化；"
            "只统计文字层面的持续，不判断研究判断、结论或质量是否变化。</caption>"
            '<thead><tr><th scope="col">稳定跨度</th><th scope="col">问题/假设文字</th>'
            '<th scope="col">期间变化轮次</th><th scope="col">边界</th></tr></thead>'
            f"<tbody>{''.join(persistence_rows)}</tbody></table></div>"
        )
    else:
        parts.append(
            '<p class="rh-muted">未检测到问题/假设文字连续 ≥2 轮保持稳定且期间方法或结果变化的情况。</p>'
        )

    if truncated_bits:
        unique_bits = list(dict.fromkeys(truncated_bits))
        parts.append(
            '<p class="rh-muted">部分条目因上限截断（'
            + _esc("、".join(unique_bits))
            + "）；具体上限、省略数量与完整记录见 limitations 及 JSON 字段。</p>"
        )
    parts.append(
        '<div class="rh-caveat rh-depth-caveat">'
        "<h4>这些对照能说明什么、不能说明什么</h4>"
        '<ul class="rh-caveat-list">'
        "<li>回退候选只说明本轮方法集合或数值与更早某轮匹配；不证明研究意图回退，"
        "也不证明结论、笔记或假设同步回退。</li>"
        "<li>重复尝试候选只说明方法集合回到更早非相邻轮次且结果不同/不可比；"
        "不等同重复劳动、错误或可忽略的结果。</li>"
        "<li>结果替代链只串联已解析表格（CSV/TSV/XLSX/XLSM/DTA）数值字段的机械变化；数值被后续更新不等于"
        "研究结论被替代，按行序匹配的链存在错配风险。</li>"
        "<li>问题/假设持续只说明可识别文字未变；期间方法/结果变化已列出，"
        "但文字稳定不代表研究判断、样本或结论未变。</li>"
        "</ul></div>"
    )
    return "".join(parts)


def _render_claim_evolution(changes: Sequence[Mapping[str, Any]]) -> str:
    if not changes:
        return (
            '<p class="rh-muted">审计记录中没有记载研究问题或结论相关的主张变化'
            "（none recorded）。</p>"
        )
    rows: list[str] = []
    for item in changes:
        rid = item.get("round_id")
        claim_id = item.get("claim_id")
        statement = _short_text(item.get("statement") or "", 100)
        statement_html = f'<div class="rh-claim-statement">{_esc(statement)}</div>' if statement else ""
        rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
            f'<td><code class="rh-claim-id">{_esc(claim_id)}</code>{statement_html}</td>'
            f'<td><span class="rh-claim-change">{_esc(_claim_change_label(item.get("change")))}</span></td>'
            f'<td class="rh-claim-states">{_esc(_claim_change_summary(item))}</td>'
            f'<td class="rh-claim-note">{_esc(_short_text(item.get("note") or "", 140))}</td>'
            "</tr>"
        )
    return (
        '<div class="rh-table-wrap">'
        '<table class="rh-claim-table">'
        "<caption>来自审计记录 claim_changes 与 claims 陈述；是审计模型的解读，不是历史文件直接核验的事实。</caption>"
        '<thead><tr><th scope="col">轮次</th><th scope="col">主张</th>'
        '<th scope="col">变化</th><th scope="col">状态摘要（前 → 后）</th>'
        '<th scope="col">审计说明（摘录）</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody>"
        "</table>"
        "</div>"
    )


def _render_evidence_section(
    history: Mapping[str, Any],
) -> str:
    summary = history.get("evidence_summary") if isinstance(history.get("evidence_summary"), Mapping) else {}
    rounds = history.get("rounds") if isinstance(history.get("rounds"), list) else []
    verified = int(summary.get("verified_assertions") or 0)
    failed = int(summary.get("failed_assertions") or 0)
    unsupported = int(summary.get("unsupported_assertions") or 0)
    ambiguous = int(summary.get("ambiguous_assertions") or 0)
    current_only = int(summary.get("current_only_assertions") or 0)
    locator_count = int(summary.get("evidence_locator_assertions") or 0)
    value_count = int(summary.get("value_assertions") or 0)
    verification_provided = summary.get("verification_provided") is True
    historical_ids = [str(item) for item in (summary.get("historical_round_ids") or [])]
    unavailable_ids = [str(item) for item in (summary.get("unavailable_round_ids") or [])]
    fallback_ids = [str(item) for item in (summary.get("current_fallback_round_ids") or [])]

    def id_list(ids: Sequence[str], empty: str = "无") -> str:
        if not ids:
            return f'<span class="rh-muted-inline">{_esc(empty)}</span>'
        return "、".join(
            f'<a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a>' for rid in ids
        )

    parts: list[str] = [
        '<div class="rh-stats">'
        f'<div class="rh-stat rh-stat-ok"><span class="rh-stat-num">{verified}</span><span class="rh-stat-label">已核验断言</span></div>'
        f'<div class="rh-stat rh-stat-bad"><span class="rh-stat-num">{failed}</span><span class="rh-stat-label">冲突断言</span></div>'
        f'<div class="rh-stat rh-stat-warn"><span class="rh-stat-num">{unsupported}</span><span class="rh-stat-label">无法核验断言</span></div>'
        "</div>"
    ]
    if not verification_provided:
        parts.append(
            '<p class="rh-evidence-note rh-evidence-note-quiet">'
            "本次构建没有提供核验结果（verification=None）：上面的计数为 0，只表示尚未核验，"
            "不表示没有问题。下面的轮次范围仍然来自历史视图元数据。</p>"
        )
    else:
        parts.append(
            '<p class="rh-evidence-note">'
            "「已核验」表示核验器在对应轮次的历史视图中机械定位到所引用的字段或数值；"
            "「冲突」表示断言与文件内容不符；「无法核验」汇总 unsupported、ambiguous、粗粒度定位"
            "以及历史视图不可用。计数同时覆盖证据定位（L2）与数值断言（L3）。"
            "这些结果只说明文件/数值一致性，不证明审计判断或研究结论正确。</p>"
        )
        if locator_count or value_count:
            parts.append(
                f'<p class="rh-evidence-note rh-evidence-note-quiet">本次共统计 '
                f"{locator_count} 项证据定位（L2）与 {value_count} 项数值断言（L3）。</p>"
            )
    if ambiguous:
        parts.append(
            f'<p class="rh-evidence-note">其中 {ambiguous} 项为 ambiguous（歧义），已计入「无法核验」。</p>'
        )
    if current_only:
        parts.append(
            f'<p class="rh-evidence-note rh-evidence-note-warn">其中 {current_only} 项针对当前快照回退'
            "或未标明历史范围的检查，不代表对应轮次的历史状态。</p>"
        )
    parts.append(
        '<div class="rh-scope-summary">'
        f'<div><span class="rh-scope-label">历史视图可用</span>{id_list(historical_ids)}</div>'
        f'<div><span class="rh-scope-label">历史视图不可用</span>{id_list(unavailable_ids, "无")}</div>'
        f'<div><span class="rh-scope-label">当前快照回退</span>{id_list(fallback_ids, "无")}</div>'
        "</div>"
    )
    if unavailable_ids:
        parts.append(
            '<p class="rh-evidence-note rh-evidence-note-warn">'
            + _esc("不可用轮次：" + "、".join(f"第 {rid} 轮" for rid in unavailable_ids))
            + "的历史状态不能由当前快照核验；这些轮次的相关断言已归入「无法核验」。</p>"
        )
    if fallback_ids:
        parts.append(
            '<p class="rh-evidence-note rh-evidence-note-warn">'
            + _esc("回退轮次：" + "、".join(f"第 {rid} 轮" for rid in fallback_ids))
            + "只对当前快照做了核验，不能代表该轮历史状态。</p>"
        )
    # Compact per-round evidence table: only rows with counts or non-historical scope.
    per_round = summary.get("rounds") if isinstance(summary.get("rounds"), Mapping) else {}
    rows: list[str] = []
    for item in rounds:
        rid = str(item.get("id"))
        counts = per_round.get(rid) if isinstance(per_round.get(rid), Mapping) else {}
        scope = str(counts.get("scope") or (item.get("evidence") or {}).get("scope") or "unavailable")
        row_verified = int(counts.get("verified") or 0)
        row_failed = int(counts.get("failed") or 0)
        row_unsupported = int(counts.get("unsupported") or 0)
        row_current = int(counts.get("current_only") or 0)
        if not (row_verified or row_failed or row_unsupported) and scope == "historical_round":
            continue
        rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
            f"<td>{_esc(_scope_label(scope))}</td>"
            f'<td class="rh-num">{row_verified}</td>'
            f'<td class="rh-num">{row_failed}</td>'
            f'<td class="rh-num">{row_unsupported}</td>'
            f'<td class="rh-num">{row_current}</td>'
            "</tr>"
        )
    if rows:
        parts.append(
            '<details class="rh-details" open>'
            "<summary>逐轮核验计数（有计数或非历史范围的轮次）</summary>"
            '<div class="rh-table-wrap"><table class="rh-evidence-table">'
            "<thead><tr><th scope=\"col\">轮次</th><th scope=\"col\">视图范围</th>"
            '<th scope="col">已核验</th><th scope="col">冲突</th><th scope="col">无法核验</th>'
            '<th scope="col">当前快照核验</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table></div></details>"
        )
    errors = []
    for key, label in (("evidence_errors", "证据核对错误"), ("value_errors", "数值核对错误")):
        raw = summary.get(key)
        if isinstance(raw, list):
            for error in raw[:3]:
                if isinstance(error, str) and error.strip():
                    errors.append(f"{label}：{_short_text(error, 200)}")
    if errors:
        parts.append(
            '<p class="rh-evidence-note rh-evidence-note-warn">核验报告记录了以下错误：'
            + _esc("；".join(errors))
            + "</p>"
        )
    return "".join(parts)


_RH_STYLE = """
<style>
.rh-section {
  --rh-paper: #fbfaf6;
  --rh-panel: #ffffff;
  --rh-panel-soft: #f4f1ea;
  --rh-ink: #1d252c;
  --rh-ink-soft: #3d4a54;
  --rh-muted: #64717a;
  --rh-line: #ddd7c9;
  --rh-line-strong: #bcb4a1;
  --rh-accent: #22595d;
  --rh-accent-soft: #e6f0ee;
  --rh-amber: #9a5a12;
  --rh-amber-soft: #fbf1df;
  --rh-red: #a23a2b;
  --rh-red-soft: #faeae6;
  --rh-green: #28664c;
  --rh-green-soft: #e8f2ec;
  --rh-blue: #2d4f78;
  --rh-blue-soft: #eaf0f8;
  --rh-violet: #5b4471;
  --rh-violet-soft: #f0ebf5;
  --rh-radius: 16px;
  box-sizing: border-box;
  margin: 24px 0;
  padding: clamp(18px, 3vw, 34px);
  background: var(--rh-paper);
  color: var(--rh-ink);
  border: 1px solid var(--rh-line);
  border-radius: var(--rh-radius);
  box-shadow: 0 1px 0 rgba(29, 37, 44, 0.04), 0 12px 32px rgba(29, 37, 44, 0.06);
  font-family: "Noto Sans SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  font-size: 15.5px;
  line-height: 1.82;
  text-align: left;
  overflow-wrap: anywhere;
}
.rh-section * { box-sizing: border-box; min-width: 0; }
.rh-section { overflow-wrap: anywhere; overflow-x: auto; }
.rh-section .rh-prev-note, .rh-section code { white-space: pre-wrap; max-width: 100%; }
.rh-section .rh-table-wrap { position: relative; overflow-x: auto; }
.rh-section h2, .rh-section h3, .rh-section h4, .rh-section h5 {
  margin: 0;
  color: var(--rh-ink);
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", "SimSun", Georgia, serif;
  font-weight: 700;
  line-height: 1.35;
  letter-spacing: 0.01em;
}
.rh-section h2 { font-size: clamp(24px, 3.2vw, 34px); }
.rh-section h3 { font-size: clamp(19px, 2vw, 23px); margin: 26px 0 10px; }
.rh-section h4 { font-size: 14px; letter-spacing: 0.04em; margin: 0 0 8px; }
.rh-section p { margin: 0 0 10px; }
.rh-section ul, .rh-section ol { margin: 0; padding: 0; list-style: none; }
.rh-section a { color: var(--rh-accent); text-underline-offset: 3px; text-decoration-thickness: 1px; }
.rh-section a:hover { color: #143e41; }
.rh-section a:focus-visible { outline: 2px solid var(--rh-accent); outline-offset: 3px; border-radius: 4px; }
.rh-section code {
  font-family: "Cascadia Code", "SFMono-Regular", Consolas, "Liberation Mono", monospace;
  font-size: 0.86em;
  background: var(--rh-panel-soft);
  border: 1px solid var(--rh-line);
  border-radius: 5px;
  padding: 0.06em 0.38em;
  color: var(--rh-ink-soft);
  overflow-wrap: anywhere;
}
.rh-head { border-bottom: 1px solid var(--rh-line); padding-bottom: 18px; margin-bottom: 18px; }
.rh-eyebrow {
  margin: 0 0 6px;
  color: var(--rh-accent);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}
.rh-head h2 { margin-bottom: 8px; }
.rh-subtitle { color: var(--rh-muted); font-size: 13.5px; margin: 0; }
.rh-lead {
  margin: 0 0 12px;
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", "SimSun", Georgia, serif;
  font-size: 15.5px;
  color: var(--rh-ink-soft);
}
.rh-section-title { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px 12px; margin: 18px 0 8px; }
.rh-section-title h3 { margin: 0; }
.rh-section-title .rh-kicker { color: var(--rh-muted); font-size: 12px; letter-spacing: 0.08em; text-transform: uppercase; }
.rh-glance { display: grid; gap: 4px; margin: 0 0 8px; padding: 9px 12px; background: var(--rh-panel); border: 1px solid var(--rh-line); border-radius: 10px; }
.rh-glance li { display: flex; flex-wrap: wrap; gap: 3px 9px; align-items: baseline; font-size: 13px; line-height: 1.6; }
.rh-glance li + li { border-top: 1px dashed var(--rh-line); padding-top: 4px; }
.rh-glance-round { font-weight: 700; white-space: nowrap; }
.rh-glance-badge { color: var(--rh-muted); font-size: 12px; white-space: nowrap; }
.rh-glance-text { color: var(--rh-ink-soft); }
.rh-card {
  position: relative;
  margin: 0 0 10px;
  padding: 10px 14px 9px;
  background: var(--rh-panel);
  border: 1px solid var(--rh-line);
  border-left: 4px solid var(--rh-line-strong);
  border-radius: 12px;
}
.rh-card.rh-tone-method { border-left-color: var(--rh-amber); }
.rh-card.rh-tone-result { border-left-color: var(--rh-accent); }
.rh-card.rh-tone-sample { border-left-color: var(--rh-blue); }
.rh-card.rh-tone-conclusion { border-left-color: var(--rh-violet); }
.rh-card.rh-tone-replication { border-left-color: var(--rh-blue); }
.rh-card.rh-tone-question { border-left-color: var(--rh-violet); }
.rh-card.rh-tone-code { border-left-color: var(--rh-blue); }
.rh-card.rh-tone-doc { border-left-color: #7a858d; }
.rh-card.rh-tone-mixed { border-left-color: var(--rh-amber); }
.rh-card.rh-tone-unknown { border-left-color: #b9b2a3; }
.rh-card.rh-tone-baseline { border-left-color: #6d7f6f; }
.rh-card-head { display: flex; flex-direction: column; gap: 4px; margin-bottom: 2px; }
.rh-card-kicker { display: flex; flex-wrap: wrap; gap: 4px 9px; align-items: center; color: var(--rh-muted); font-size: 12px; }
.rh-card-kicker .rh-badge { align-self: center; }
.rh-round-no { color: var(--rh-ink); font-weight: 700; letter-spacing: 0.02em; }
.rh-date, .rh-commit, .rh-compare-note { white-space: nowrap; }
.rh-commit code { font-size: 0.9em; }
.rh-compare-note { color: var(--rh-amber); }
.rh-card-title { font-size: 19px; line-height: 1.42; margin: 0; }
.rh-title-tag {
  display: inline-block;
  margin-right: 8px;
  padding: 1px 7px;
  border: 1px solid var(--rh-line-strong);
  border-radius: 999px;
  color: var(--rh-muted);
  font-family: "Noto Sans SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
  vertical-align: 1px;
}
.rh-title-tag.rh-title-commit { color: var(--rh-accent); border-color: #b9d3cf; background: var(--rh-accent-soft); }
.rh-headline { margin: 6px 0 8px; font-size: 14.5px; font-weight: 700; color: var(--rh-ink-soft); }
.rh-narrative { display: block; margin: 3px 0 8px; padding-left: 0; color: var(--rh-ink-soft); font-size: 15px; line-height: 1.72; }
.rh-narrative li { position: relative; padding-left: 24px; }
.rh-narrative li::before {
  counter-increment: rh-sentence;
  content: counter(rh-sentence);
  position: absolute;
  left: 0;
  top: 0.22em;
  width: 17px;
  height: 17px;
  border-radius: 50%;
  background: var(--rh-panel-soft);
  border: 1px solid var(--rh-line);
  color: var(--rh-muted);
  font-family: "Cascadia Code", Consolas, monospace;
  font-size: 10px;
  line-height: 15px;
  text-align: center;
}
.rh-card-grid { display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(0, 1fr); gap: 10px 18px; align-items: start; }
.rh-keychanges { min-width: 0; }
.rh-keychanges h4 { margin-bottom: 5px; }
.rh-changes { display: grid; gap: 3px; font-size: 14px; }
.rh-changes li { line-height: 1.62; }
.rh-card-side { min-width: 0; display: grid; gap: 7px; align-content: start; }
.rh-uncertainty-line {
  margin: 0;
  padding: 8px 10px;
  background: var(--rh-amber-soft);
  border: 1px solid #ead6b4;
  border-radius: 9px;
  color: #5c4a30;
  font-size: 13px;
  line-height: 1.62;
}
.rh-uncertainty-label {
  display: inline-block;
  margin-right: 6px;
  padding: 0 6px;
  border: 1px solid #e4cda8;
  border-radius: 4px;
  background: #fff9ee;
  color: var(--rh-amber);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.03em;
  vertical-align: 1px;
  white-space: nowrap;
}
.rh-card-details {
  margin-top: 6px;
  padding: 4px 8px;
  border: 1px dashed var(--rh-line);
  border-radius: 8px;
  background: var(--rh-panel-soft);
  font-size: 12px;
}
.rh-card-details summary { cursor: pointer; color: var(--rh-muted); font-weight: 600; line-height: 1.6; }
.rh-details-hint { color: var(--rh-muted); font-weight: 400; opacity: 0.82; }
.rh-detail-list { display: grid; gap: 4px; margin: 6px 0 0; color: var(--rh-ink-soft); line-height: 1.65; }
.rh-detail-label { display: inline-block; margin-right: 6px; color: var(--rh-muted); font-size: 11px; font-weight: 600; }
.rh-model-tag {
  display: inline-block;
  margin-right: 6px;
  padding: 0 5px;
  border: 1px solid var(--rh-line-strong);
  border-radius: 999px;
  color: var(--rh-muted);
  font-size: 10px;
  font-weight: 600;
  white-space: nowrap;
}
.rh-changes li.rh-note-item { padding-left: 0; }
.rh-change-kind {
  display: inline-block;
  min-width: 2.9em;
  margin-right: 6px;
  padding: 0 6px;
  border: 1px solid var(--rh-line);
  border-radius: 5px;
  background: var(--rh-panel-soft);
  color: var(--rh-muted);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-align: center;
  vertical-align: 1px;
}
.rh-change-kind-method { color: var(--rh-amber); border-color: #e4cda8; background: var(--rh-amber-soft); }
.rh-change-kind-num { color: var(--rh-accent); border-color: #b9d3cf; background: var(--rh-accent-soft); }
.rh-change-kind-note { color: var(--rh-violet); border-color: #d6c9e2; background: var(--rh-violet-soft); }
.rh-change-kind-question { color: var(--rh-violet); border-color: #d6c9e2; background: var(--rh-violet-soft); }
.rh-change-kind-history { color: #7a4b12; border-color: #e4cda8; background: var(--rh-amber-soft); }
.rh-change-kind-audit { color: var(--rh-muted); border-color: var(--rh-line); }
.rh-change-kind-exec { color: var(--rh-red); border-color: #e8c3bc; background: var(--rh-red-soft); }
.rh-method-before, .rh-before { color: #7b3d31; }
.rh-method-after, .rh-after { color: var(--rh-accent); font-weight: 700; }
.rh-before, .rh-after { font-family: "Cascadia Code", Consolas, monospace; font-size: 0.92em; }
.rh-arrow { display: inline-block; margin: 0 5px; color: var(--rh-muted); font-weight: 400; }
.rh-source { color: var(--rh-muted); font-size: 11.5px; white-space: normal; }
.rh-source code { background: transparent; border: 0; padding: 0; font-size: 0.95em; color: var(--rh-muted); }
.rh-indicator { font-weight: 600; color: var(--rh-ink-soft); }
.rh-match-note { display: inline-block; margin-left: 4px; padding: 0 5px; border-radius: 4px; background: var(--rh-amber-soft); color: var(--rh-amber); font-size: 10px; }
.rh-section-note { color: var(--rh-violet); font-size: 11px; }
.rh-excerpt { color: var(--rh-ink-soft); }
.rh-command { margin: 4px 0 2px; display: flex; flex-wrap: wrap; gap: 4px 6px; align-items: baseline; font-size: 11.5px; }
.rh-command code { display: inline-block; max-width: 100%; white-space: normal; overflow-wrap: anywhere; color: var(--rh-ink-soft); }
.rh-command-arrow { color: var(--rh-muted); }
.rh-more { color: var(--rh-muted); font-size: 12px; list-style: none; }
.rh-empty-line { color: var(--rh-muted); font-size: 13px; }
.rh-caveat {
  min-width: 0;
  padding: 11px 12px 9px;
  background: var(--rh-amber-soft);
  border: 1px solid #ead6b4;
  border-radius: 10px;
}
.rh-caveat h4 { color: var(--rh-amber); }
.rh-caveat-list { display: grid; gap: 4px; color: #5c4a30; font-size: 12px; line-height: 1.6; }
.rh-caveat-list li { position: relative; padding-left: 11px; }
.rh-caveat-list li::before { content: "·"; position: absolute; left: 1px; color: var(--rh-amber); font-weight: 700; }
.rh-card-foot { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; justify-content: space-between; margin-top: 12px; padding-top: 9px; border-top: 1px dashed var(--rh-line); }
.rh-chips { display: flex; flex-wrap: wrap; gap: 5px; }
.rh-chip { display: inline-block; padding: 1px 8px; border-radius: 999px; border: 1px solid var(--rh-line); background: var(--rh-panel-soft); color: var(--rh-muted); font-size: 11px; white-space: nowrap; }
.rh-chip-ok { color: var(--rh-green); border-color: #b8d5c3; background: var(--rh-green-soft); }
.rh-chip-bad { color: var(--rh-red); border-color: #e4bdb5; background: var(--rh-red-soft); }
.rh-chip-warn { color: var(--rh-amber); border-color: #ead6b4; background: var(--rh-amber-soft); }
.rh-chip-scope { color: var(--rh-accent); border-color: #b9d3cf; background: var(--rh-accent-soft); }
.rh-digest-list, .rh-narrative-list, .rh-structured-list { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 8px; }
.rh-digest-item, .rh-narrative-candidate, .rh-structured-item { border: 1px solid var(--rh-line); border-radius: 8px; padding: 9px 11px; background: var(--rh-panel); line-height: 1.55; }
.rh-digest-item { border-left: 3px solid var(--rh-accent); }
.rh-digest-summary { font-weight: 600; margin: 4px 0; color: var(--rh-ink-soft); }
.rh-narrative-before, .rh-narrative-after { margin: 5px 0; padding: 6px 9px; border-radius: 6px; font-size: 13px; overflow-wrap: anywhere; }
.rh-narrative-before { background: #f7f4ee; border-left: 3px solid #b9aa90; }
.rh-narrative-after { background: var(--rh-accent-soft); border-left: 3px solid var(--rh-accent); }
.rh-links { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 12px; }
.rh-links a { white-space: nowrap; }
.rh-badge {
  display: inline-flex;
  align-items: baseline;
  gap: 2px;
  align-self: flex-start;
  padding: 2px 10px;
  border: 1px solid var(--rh-line-strong);
  border-radius: 999px;
  background: var(--rh-panel-soft);
  color: var(--rh-ink-soft);
  font-size: 12px;
  font-weight: 700;
  line-height: 1.6;
  white-space: normal;
}
.rh-badge-en { font-weight: 500; opacity: 0.82; }
.rh-badge-sm { padding: 0 7px; font-size: 10.5px; }
.rh-badge-method { color: var(--rh-amber); border-color: #e4cda8; background: var(--rh-amber-soft); }
.rh-badge-result { color: var(--rh-accent); border-color: #b9d3cf; background: var(--rh-accent-soft); }
.rh-badge-sample { color: var(--rh-blue); border-color: #c3d3e8; background: var(--rh-blue-soft); }
.rh-badge-conclusion { color: var(--rh-violet); border-color: #d6c9e2; background: var(--rh-violet-soft); }
.rh-badge-replication { color: var(--rh-blue); border-color: #c3d3e8; background: var(--rh-blue-soft); }
.rh-badge-question { color: var(--rh-violet); border-color: #d6c9e2; background: var(--rh-violet-soft); }
.rh-badge-code { color: var(--rh-blue); border-color: #c3d3e8; background: var(--rh-blue-soft); }
.rh-badge-doc { color: #56616a; border-color: var(--rh-line); background: var(--rh-panel-soft); }
.rh-badge-mixed { color: var(--rh-amber); border-color: #e4cda8; background: var(--rh-amber-soft); }
.rh-badge-repeat { color: var(--rh-muted); border-color: var(--rh-line); }
.rh-badge-unknown { color: var(--rh-muted); border-color: var(--rh-line-strong); border-style: dashed; }
.rh-badge-baseline { color: #4d6152; border-color: #c6d3c8; background: #eef3ee; }
.rh-table-wrap { width: 100%; overflow-x: auto; border: 1px solid var(--rh-line); border-radius: 10px; background: var(--rh-panel); }
.rh-section table { width: 100%; border-collapse: collapse; font-size: 13.5px; line-height: 1.62; }
.rh-section caption { caption-side: top; text-align: left; padding: 8px 12px; color: var(--rh-muted); font-size: 12px; line-height: 1.55; border-bottom: 1px solid var(--rh-line); }
.rh-section th { text-align: left; padding: 6px 9px; background: var(--rh-panel-soft); color: var(--rh-ink-soft); font-size: 12px; font-weight: 700; letter-spacing: 0.03em; white-space: nowrap; border-bottom: 1px solid var(--rh-line); }
.rh-section td { padding: 6px 9px; border-top: 1px solid #ebe6da; vertical-align: top; }
.rh-section tbody tr:first-child td { border-top: 0; }
.rh-table-wrap td:first-child { white-space: nowrap; }
.rh-subhead { margin: 16px 0 8px; font-size: 14px; letter-spacing: 0.03em; }
.rh-depth-table td { font-size: 12.5px; }
.rh-depth-table td.rh-value-change { white-space: nowrap; }
.rh-mini-list { display: grid; gap: 2px; margin: 0; padding: 0; list-style: none; }
.rh-mini-list li { line-height: 1.58; }
.rh-status { display: inline-block; padding: 0 6px; border-radius: 999px; border: 1px solid var(--rh-line); font-size: 10.5px; font-weight: 700; letter-spacing: 0.02em; white-space: nowrap; }
.rh-status-diff { color: var(--rh-amber); border-color: #e4cda8; background: var(--rh-amber-soft); }
.rh-status-incomp { color: var(--rh-muted); border-color: var(--rh-line-strong); background: var(--rh-panel-soft); }
.rh-depth-caveat { margin-top: 12px; }
.rh-timeline td.rh-tl-id { white-space: nowrap; font-weight: 700; }
.rh-timeline td.rh-tl-date { white-space: nowrap; color: var(--rh-muted); font-family: "Cascadia Code", Consolas, monospace; font-size: 11.5px; }
.rh-timeline td.rh-tl-event { min-width: 148px; }
.rh-timeline td.rh-tl-headline { color: var(--rh-ink-soft); min-width: 240px; }
.rh-key-table td.rh-value-change { white-space: nowrap; }
.rh-key-table td.rh-source { min-width: 150px; }
.rh-prev-note { display: inline-block; color: var(--rh-muted); font-size: 10.5px; white-space: nowrap; }
.rh-details { margin-top: 12px; padding: 9px 12px; background: var(--rh-panel); border: 1px solid var(--rh-line); border-radius: 10px; }
.rh-details summary { cursor: pointer; color: var(--rh-ink-soft); font-weight: 600; font-size: 12.5px; }
.rh-details[open] summary { margin-bottom: 8px; }
.rh-init-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 4px 14px; font-size: 12px; }
.rh-init-list li { line-height: 1.6; }
.rh-init-value { font-family: "Cascadia Code", Consolas, monospace; color: var(--rh-accent); font-weight: 700; }
.rh-claim-table td { font-size: 12px; }
.rh-claim-id { font-weight: 700; }
.rh-claim-statement { color: var(--rh-muted); font-size: 11.5px; margin-top: 2px; }
.rh-claim-change { white-space: nowrap; font-weight: 600; color: var(--rh-violet); }
.rh-claim-states { min-width: 180px; }
.rh-claim-note { color: var(--rh-ink-soft); min-width: 160px; }
.rh-muted { color: var(--rh-muted); font-size: 13.5px; }
.rh-muted-inline { color: var(--rh-muted); font-size: 12px; }
.rh-stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 0 0 12px; }
.rh-stat { display: flex; flex-direction: column; padding: 10px 12px; border: 1px solid var(--rh-line); border-radius: 10px; background: var(--rh-panel); }
.rh-stat-num { font-family: "Cascadia Code", Consolas, monospace; font-size: 24px; font-weight: 700; line-height: 1.2; }
.rh-stat-label { color: var(--rh-muted); font-size: 11.5px; }
.rh-stat-ok .rh-stat-num { color: var(--rh-green); }
.rh-stat-bad .rh-stat-num { color: var(--rh-red); }
.rh-stat-warn .rh-stat-num { color: var(--rh-amber); }
.rh-evidence-note { font-size: 12.5px; color: var(--rh-ink-soft); }
.rh-evidence-note-quiet { color: var(--rh-muted); }
.rh-evidence-note-warn { color: #7b4c16; }
.rh-scope-summary { display: grid; gap: 3px; margin: 10px 0; padding: 9px 12px; background: var(--rh-panel); border: 1px solid var(--rh-line); border-radius: 10px; font-size: 12.5px; }
.rh-scope-label { display: inline-block; min-width: 7.5em; color: var(--rh-muted); font-size: 11.5px; margin-right: 8px; }
.rh-boundaries { display: grid; gap: 6px; margin: 0 0 10px; padding: 0 0 0 2px; font-size: 13px; color: var(--rh-ink-soft); }
.rh-boundaries li { position: relative; padding-left: 14px; }
.rh-boundaries li::before { content: "—"; position: absolute; left: 0; color: var(--rh-accent); }
.rh-limitations { display: grid; gap: 4px; font-size: 11.5px; color: var(--rh-muted); line-height: 1.65; }
.rh-limitations li { position: relative; padding-left: 12px; }
.rh-limitations li::before { content: "·"; position: absolute; left: 1px; color: var(--rh-line-strong); font-weight: 700; }
.rh-foot { margin: 22px 0 0; padding-top: 10px; border-top: 1px solid var(--rh-line); color: var(--rh-muted); font-size: 11px; letter-spacing: 0.02em; }
.rh-empty { padding: 18px 20px; border: 1px dashed var(--rh-line-strong); border-radius: 12px; background: var(--rh-panel); }
.rh-empty p { margin: 0 0 6px; }
.rh-empty-title { font-weight: 700; color: var(--rh-ink); }
.rh-divider { height: 1px; background: var(--rh-line); border: 0; margin: 26px 0 4px; }
@media (max-width: 760px) {
  .rh-section { padding: 16px 14px; border-radius: 12px; }
  .rh-card { padding: 14px 13px 12px; }
  .rh-card-grid { grid-template-columns: 1fr; }
  .rh-stats { grid-template-columns: 1fr; }
  .rh-section table { font-size: 12px; }
  .rh-section th, .rh-section td { padding: 6px 8px; }
  .rh-narrative { font-size: 13.5px; }
}
@media print {
  .rh-section { box-shadow: none; border-color: #bbb; break-inside: auto; }
  .rh-card, .rh-details, .rh-table-wrap, .rh-caveat { break-inside: avoid; }
  .rh-details { display: block; }
}
</style>
"""


def _render_empty_state(history: Mapping[str, Any]) -> str:
    limitations = history.get("limitations") if isinstance(history.get("limitations"), list) else []
    limitation_html = ""
    if limitations:
        limitation_html = (
            '<div class="rh-limitations-wrap"><h4>数据限制</h4>'
            '<ul class="rh-limitations">'
            + "".join(
                f"<li>{_esc(item)}</li>"
                for item in limitations[:6]
                if isinstance(item, str) and item.strip()
            )
            + "</ul></div>"
        )
    return (
        f'<section id="research-history" class="rh-section" lang="zh-CN">'
        f"{_RH_STYLE}"
        '<header class="rh-head">'
        '<p class="rh-eyebrow">Research history</p>'
        '<h2>研究历程 / Research history</h2>'
        '<p class="rh-subtitle">由历史文件与审计元数据按固定规则提取；不使用模型生成叙述。</p>'
        "</header>"
        '<div class="rh-empty" role="status">'
        '<p class="rh-empty-title">没有可用的轮次历史。</p>'
        '<p>No round history was available. 未从审计数据或历史视图中读到任何轮次，'
        "因此不生成时间线、数值变化或证据摘要。</p>"
        f"{limitation_html}"
        "</div>"
        "</section>"
    )


def render_round_history_html(history: Any, *, recent_limit: int = 4, audit_links: bool = True) -> str:
    """Render the research-history brief as a self-contained HTML section.

    All dynamic text is escaped with :func:`html.escape`.  Styles are scoped to
    the ``.rh-`` prefix and embedded in the section.  The function tolerates a
    malformed or empty history and renders a small empty state instead.
    """
    if not isinstance(history, Mapping):
        history = {}
    rounds_raw = history.get("rounds")
    rounds: list[Mapping[str, Any]] = [
        item for item in rounds_raw if isinstance(item, Mapping)
    ] if isinstance(rounds_raw, list) else []
    available = bool(history.get("available")) and bool(rounds)
    if not available:
        return _render_empty_state(history)

    try:
        recent_value = int(recent_limit)
    except (TypeError, ValueError):
        recent_value = 4
    if recent_value < 0:
        recent_value = 0
    recent = rounds[-recent_value:] if recent_value else []
    project_title = str(history.get("project_title") or "未命名项目").strip() or "未命名项目"
    round_count = int(history.get("round_count") or len(rounds))
    key_changes = history.get("key_result_changes") if isinstance(history.get("key_result_changes"), list) else []
    initial_results = history.get("initial_results") if isinstance(history.get("initial_results"), list) else []
    new_tables = history.get("new_tables") if isinstance(history.get("new_tables"), list) else []
    claim_changes = (
        history.get("question_and_conclusion_changes")
        if isinstance(history.get("question_and_conclusion_changes"), list)
        else []
    )
    limitations = history.get("limitations") if isinstance(history.get("limitations"), list) else []
    timeline = history.get("timeline") if isinstance(history.get("timeline"), list) else [
        {
            "id": item.get("id"),
            "date": item.get("date"),
            "event_type": item.get("event_type"),
            "event_label_zh": item.get("event_label_zh"),
            "event_label_en": item.get("event_label_en"),
            "headline": item.get("headline"),
        }
        for item in rounds
    ]
    timeline_items = [item for item in timeline if isinstance(item, Mapping)]

    # Top summary of the recent rounds: compact inline labels with links.
    recent_inline: list[str] = []
    for item in recent:
        rid = item.get("id")
        event_type = item.get("event_type")
        zh, en = EVENT_LABELS.get(str(event_type), EVENT_LABELS["unknown"])
        zh = item.get("event_label_zh") if isinstance(item.get("event_label_zh"), str) and item.get("event_label_zh") else zh
        en = item.get("event_label_en") if isinstance(item.get("event_label_en"), str) and item.get("event_label_en") else en
        recent_inline.append(
            f'<a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a>'
            f" {_esc(zh)} / {_esc(en)}"
        )
    recent_count = len(recent)
    lead = (
        f"<strong>{_esc(project_title)}</strong> 共 {round_count} 轮。"
        + (
            f"最近 {recent_count} 轮："
            + "；".join(recent_inline)
            + "。下面先看逐轮卡片，再看时间线、关键结果、主张演化与证据边界。"
            if recent_count
            else "当前没有展示最近轮次卡片，下面给出全部轮次的时间线与证据边界。"
        )
    )
    glance_html = ""
    recent_heading = f"最近 {recent_count} 轮" if recent_count else "最近轮次"

    # Reading boundaries (static deterministic caveats + history limitations).
    boundaries = [
        "本段完全由确定性、基于模式的规则从历史文件与审计元数据中提取；未调用模型生成叙述，"
        "事件标签是机械启发式，不是对研究质量、进展或努力程度的评价。",
        "笔记/论文摘录是新增文字行的候选；其中出现“反向因果”“内生性”“识别”“工具变量”等词，"
        "只代表文字匹配，不代表语义或因果论证已经核验。",
        "代码文件变化不等于代码已实际执行；没有运行日志不等于没有运行；结果文件也不能证明"
        "结果由哪段代码生成。运行类日志只能提示存在运行记录。",
        "数值变化仅来自 CSV/TSV/XLSX/XLSM/DTA 文件与可用历史视图；只在相邻两轮视图都可用时比较；"
        "无唯一主键时按行序匹配会明确标注，存在错配风险；XLSX 仅读取第一个工作表（公式取缓存值），"
        "DTA 仅读取 117/118；Parquet、SAS、SPSS、R 数据、旧版 .xls 与 LaTeX 表格不解析。",
        "审计标题、摘要与 claim_changes 是审计模型解读；卡片使用确定性叙述，审计标题已标注来源，"
        "主张演化单独标注。核验计数只说明机械定位或数值一致性，不证明研究结论正确。",
        "更早轮次的回退候选、重复尝试候选、结果替代链与问题/假设持续由同一套确定性规则得出："
        "回退候选只说明方法集合或数值与更早某轮匹配；重复尝试只说明方法集合回到更早非相邻轮次"
        "而结果不同/不可比；结果替代只串联数值字段的多轮变化；问题持续只说明文字未变。"
        "它们都不证明研究意图、研究质量或结论发生变化，涉及判断的条目需核对原文。",
        "结果生命周期只在相邻且均可用的历史视图间比较：数值转为空值/缺失按数据缺失记录，"
        "行/列/文件删除只在可用且已解析的视图中确认；历史结果恢复只表示数值回到更早非相邻轮次"
        "出现过的值；表头仅列顺序变化且列名唯一、集合一致时按列名对齐后比较，"
        "列增删或重复列名则标记比较未完成而不做逐行数值比较。",
        "跨文件关联结果只是同一轮、同一指标名且 before/after 数值或缺失状态相同的展示候选："
        "相同数值可能来自独立实验，候选分组不合并原始变化记录，也不表示同一实验、"
        "同一代码或同一数据来源；来源可包括表格、JSON 结果与 Markdown 表。",
        "文件恢复候选只按字节哈希识别“与更早非相邻轮次完全一致且不同于上一轮”的代码/配置或"
        "方案文件；恢复只表示内容一致，不自动抑制方法/模型变化事件，也不证明执行、结论"
        "或研究判断恢复。",
        "模型定义、别名与训练/预测调用来自 Python AST 静态分析（仅 .py 文件）："
        "只解析源码，不导入或执行被分析代码；execution.confirmed 恒为 false；"
        "未识别到模型、模型已定义或模型被调用均不能证明模型实际执行或结果来源；"
        "每轮最多检查 20 个 Python 文件（变更路径优先），动态构造与无法解析的接收者保留为不确定项。",
        "JSON 数值结果按 JSON Pointer 匹配；嵌套对象与数组按下标路径展开，数组重排会表现为"
        "对应位置的修改；JSON 字段、Markdown 表格、协议/配置参数和结构化 claims/questions "
        "是 v0.0.17 新增输入，缺失/解析失败计入未解决项；YAML/XML 数值结果、R 分析、"
        "Parquet、PDF/Word、LaTeX 表格不解析。",
        "Markdown 表格数值变化是候选：叙述表可能镜像结构化结果，因而与 JSON/CSV 重复出现；"
        "跨文件关联会尽量合并展示，但原始证据仍分别保留。",
        "研究文字变化候选来自行级文本对照与词形/否定/反义/限定范围/数值线索，"
        "只提供前后文与定位，不是对结论真伪、研究质量或因果关系的判断；纯格式变化不报告。",
    ]
    boundary_html = "".join(f"<li>{_esc(item)}</li>" for item in boundaries)
    limitation_items = [
        str(item) for item in limitations if isinstance(item, str) and item.strip()
    ]
    limitation_html = ""
    if limitation_items:
        shown = limitation_items[:12]
        more = len(limitation_items) - len(shown)
        limitation_html = (
            '<details class="rh-details">'
            f"<summary>数据限制（来自历史层，共 {len(limitation_items)} 条）</summary>"
            '<ul class="rh-limitations">'
            + "".join(f"<li>{_esc(item)}</li>" for item in shown)
            + (f"<li>其余 {more} 条限制见数据结构中的 limitations。</li>" if more > 0 else "")
            + "</ul></details>"
        )

    evidence_summary = (
        history.get("evidence_summary")
        if isinstance(history.get("evidence_summary"), Mapping)
        else {}
    )
    historical_count = len(evidence_summary.get("historical_round_ids") or [])
    unavailable_count = len(evidence_summary.get("unavailable_round_ids") or [])
    fallback_count = len(evidence_summary.get("current_fallback_round_ids") or [])

    recent_cards_html = _render_recent_cards(recent, audit_links=audit_links) if recent else (
        '<p class="rh-muted">当前 recent_limit 为 0，未展示最近轮次卡片。</p>'
    )

    history_version = _esc(history.get("history_version") or HISTORY_VERSION)
    return (
        f'<section id="research-history" class="rh-section" lang="zh-CN">'
        f"{_RH_STYLE}"
        '<header class="rh-head">'
        '<p class="rh-eyebrow">Research history</p>'
        '<h2>研究历程 / Research history</h2>'
        '<p class="rh-subtitle">由历史文件与审计元数据按固定规则提取；'
        "卡片叙述不使用模型生成的摘要。所有引用可回到对应轮次的历史视图。</p>"
        "</header>"
        '<p class="rh-lead">'
        + lead
        + "</p>"
        '<div class="rh-section-title"><h3>首页要点（由底层事件综合）</h3>'
        '<span class="rh-kicker">deduplicated · evidence-linked · candidates marked</span></div>'
        f"{_render_digest_section(history)}"
        f'<div class="rh-section-title"><h3>{_esc(recent_heading)}</h3>'
        '<span class="rh-kicker">recent rounds · chronological</span></div>'
        f"{recent_cards_html}"
        '<hr class="rh-divider" />'
        '<div class="rh-section-title"><h3>研究迭代时间线</h3>'
        f'<span class="rh-kicker">all {round_count} rounds</span></div>'
        f"{_render_timeline(timeline_items)}"
        '<div class="rh-section-title"><h3>结果生命周期（新增、修改、失效、删除与恢复）</h3>'
        '<span class="rh-kicker">numeric · row · column · file · restore · indeterminate</span></div>'
        f"{_render_lifecycle_section(history)}"
        '<div class="rh-section-title"><h3>跨文件关联结果（候选）</h3>'
        '<span class="rh-kicker">same round · same metric · same before → after · not merged</span></div>'
        f"{_render_related_results_section(history)}"
        '<div class="rh-section-title"><h3>文件恢复候选（字节级）</h3>'
        '<span class="rh-kicker">code/config or protocol restored to an earlier round</span></div>'
        f"{_render_restored_files_section(history)}"
        '<div class="rh-section-title"><h3>模型与调用（Python AST 静态分析）</h3>'
        '<span class="rh-kicker">defined · called · execution not confirmed</span></div>'
        f"{_render_model_section(history)}"
        '<div class="rh-section-title"><h3>结构化研究记录（claims / questions / protocol）</h3>'
        '<span class="rh-kicker">structured files · not model interpretation</span></div>'
        f"{_render_structured_section(history)}"
        '<div class="rh-section-title"><h3>关键结果变化</h3>'
        '<span class="rh-kicker">numeric before → after · result tables first</span></div>'
        f"{_render_key_results(key_changes, initial_results, new_tables)}"
        '<div class="rh-section-title"><h3>更早轮次对照：回退、重复尝试、结果替代与问题持续</h3>'
        '<span class="rh-kicker">earlier-round rollback · repeated attempts · superseded values · persistent questions</span></div>'
        '<p class="rh-muted">以下对照只使用可用的逐轮历史视图和相邻轮次比较结果，'
        "回答“本轮是否回到更早某轮”“是否重复过更早的方法”“同一数值是否被后续更新”“问题文字是否持续”"
        "四个机械问题；它们是可复核的候选信号，不是对研究动机、结论或质量的判断。</p>"
        f"{_render_history_depth_section(history)}"
        '<div class="rh-section-title"><h3>研究文字变化候选（前后文对照）</h3>'
        '<span class="rh-kicker">before → after · lexical cues · verify the source</span></div>'
        f"{_render_narrative_section(history)}"
        '<div class="rh-section-title"><h3>研究问题与结论演化</h3>'
        '<span class="rh-kicker">audit claim_changes · model interpretation</span></div>'
        '<p class="rh-muted">以下来自审计记录：是审计模型对主张状态与措辞的判断，'
        "不是历史文件直接核验的事实；引用的核心证据见各轮卡片与证据核验。</p>"
        f"{_render_claim_evolution(claim_changes)}"
        '<div class="rh-section-title"><h3>证据一致性</h3>'
        '<span class="rh-kicker">verification counts · view scopes</span></div>'
        f"{_render_evidence_section(history)}"
        '<div class="rh-section-title"><h3>阅读边界</h3>'
        '<span class="rh-kicker">what this brief can and cannot establish</span></div>'
        f'<ul class="rh-boundaries">{boundary_html}</ul>'
        f"{limitation_html}"
        '<p class="rh-foot">'
        f"研究历程 history_version {history_version} · "
        f"历史视图 {historical_count} 轮 · 不可用 {unavailable_count} 轮 · "
        f"当前快照回退 {fallback_count} 轮 · 不含模型生成的叙述。"
        "</p>"
        "</section>"
    )
