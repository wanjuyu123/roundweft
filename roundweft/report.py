"""Render a self-contained, read-only HTML report from one audit record."""

from __future__ import annotations

import html
import re
from collections import Counter
from collections.abc import Mapping
from typing import Any

from . import __version__
from .basic_facts import render_basic_facts_panel
from .blind import compare_labels, summarize_blind_reviews
from .calibration import apply_calibrations, latest_calibration
from .consistency import claim_change_warnings
from .insights import build_insights
from .protocol import effect_map, gate_map, resolve_protocol
from .round_history import render_round_history_html
from .report_style import CSS
from .schema import CLAIM_EVIDENCE_STATES, validate_dataset
from .verification import verification_status

GOAL_LEVEL_LABELS = {"ultimate": "终极目标", "stage": "阶段性目标"}
GOAL_STATUS_LABELS = {"existing": "已有", "pending": "待定"}
GATE_STATUS_LABELS = {
    "passed": "通过",
    "not_met": "未通过",
    "not_assessed": "未评估",
}
CALIBRATION_LABELS = {
    "confirm": "已确认",
    "revise": "已修改",
    "uncertain": "不确定",
}
CLAIM_EVIDENCE_LABELS = {
    "untested": "未检验",
    "insufficient": "证据不足",
    "suggestive": "提示性",
    "mixed": "混合",
    "supported": "支持",
    "contested": "有争议",
}
CLAIM_DISPOSITION_LABELS = {
    "proposed": "待检验",
    "active": "有效",
    "narrowed": "已收窄",
    "disputed": "存疑",
    "retired": "已撤回",
}
CLAIM_MATURITY_LABELS = {
    "unassessed": "未评估",
    "provisional": "初步",
    "tested": "已检验",
    "replicated": "已复现",
}
CLAIM_CHANGE_LABELS = {
    "introduced": "提出",
    "strengthened": "支持增强",
    "weakened": "支持削弱",
    "narrowed": "范围收窄",
    "unchanged": "状态未变",
    "withdrawn": "撤回",
}
CLAIM_STATE_LABELS = {
    "evidence": "证据状态",
    "scope": "适用范围",
    "disposition": "处置",
    "maturity": "成熟度",
}
EFFECT_BASIS_LABELS = {
    "support_gained": "既有主张获得支持",
    "counterevidence": "既有主张获得反证",
    "boundary_identified": "既有结论边界被识别",
    "question_resolved": "既有未决问题得到回答",
    "maturity_check": "通过新的成熟度检查",
    "alternative_excluded": "替代解释被排除",
}

VERIFICATION_LABELS = {
    "not_run": "未运行证据核验",
    "failed": "证据核验未通过",
    "partial": "部分核验通过",
    "verified": "核验通过",
}
VERIFICATION_EN_LABELS = {
    "not_run": "NOT RUN",
    "failed": "FAILED",
    "partial": "PARTIAL",
    "verified": "VERIFIED",
}
L3_GROUP_STATUS_LABELS = {
    "failed": "未通过",
    "ambiguous": "无法判定",
    "unsupported": "无法机械核验",
}
L2_LOCATOR_STATUS_LABELS = {
    "verified": "精确验证",
    "partial": "部分定位",
    "whole_file": "整文件定位",
    "unparsed": "无法解析",
    "failed": "定位失败",
}
ATTENTION_CATEGORY_LABELS = {
    "evidence_conflict": "证据冲突",
    "reaudit": "需重新审计",
    "claim_uncertainty": "主张不确定性",
    "coverage_gap": "覆盖缺口",
    "direction": "方向线索",
    "monitoring": "监测/范围不确定性",
}
ATTENTION_SEVERITY_LABELS = {
    "critical": "硬冲突",
    "warning": "需核对",
    "info": "提示",
}

ICONS = {
    "overview": (
        '<rect x="3" y="3" width="7" height="7" rx="1.5"/>'
        '<rect x="14" y="3" width="7" height="7" rx="1.5"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1.5"/>'
        '<rect x="14" y="14" width="7" height="7" rx="1.5"/>'
    ),
    "scope": (
        '<path d="M4 7.5 12 4l8 3.5v9L12 20l-8-3.5z"/>'
        '<path d="M4 7.5 12 11l8-3.5M12 11v9"/>'
    ),
    "effects": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "threads": (
        '<path d="M4 7h6a4 4 0 0 1 4 4v2a4 4 0 0 0 4 4h2"/>'
        '<circle cx="4" cy="7" r="1"/><circle cx="20" cy="17" r="1"/>'
    ),
    "ledger": (
        '<path d="M8 6h12M8 12h12M8 18h12"/>'
        '<circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/>'
        '<circle cx="4" cy="18" r="1"/>'
    ),
    "protocol": (
        '<path d="M9 4H7a2 2 0 0 0-2 2v4L3 12l2 2v4a2 2 0 0 0 2 2h2"/>'
        '<path d="M15 4h2a2 2 0 0 1 2 2v4l2 2-2 2v4a2 2 0 0 1-2 2h-2"/>'
    ),
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
}

HEAD_SCRIPT = r"""<script>
(function () {
  var root = document.documentElement;
  root.classList.add('js');
  var theme = 'light';
  try {
    var stored = localStorage.getItem('roundweft.theme');
    if (stored === 'light' || stored === 'dark') theme = stored;
  } catch (error) {}
  root.dataset.theme = theme;
})();
</script>"""

BODY_SCRIPT = r"""<script>
(function () {
  var root = document.documentElement;
  var themeToggle = document.getElementById('theme-toggle');
  var themeLabel = themeToggle ? themeToggle.querySelector('.theme-label') : null;
  function syncTheme() {
    var dark = root.dataset.theme !== 'light';
    if (themeLabel) themeLabel.textContent = dark ? 'Light' : 'Dark';
    if (themeToggle) {
      themeToggle.setAttribute(
        'aria-label',
        dark ? 'Switch to light theme' : 'Switch to dark theme'
      );
    }
  }
  if (themeToggle) {
    themeToggle.addEventListener('click', function () {
      var next = root.dataset.theme === 'light' ? 'dark' : 'light';
      root.dataset.theme = next;
      try {
        localStorage.setItem('roundweft.theme', next);
      } catch (error) {}
      syncTheme();
    });
  }
  syncTheme();

  var links = Array.prototype.slice.call(document.querySelectorAll('.toc-link'));
  var sections = links.map(function (link) {
    return document.querySelector(link.getAttribute('href'));
  }).filter(Boolean);
  function setActive(id) {
    links.forEach(function (link) {
      var active = link.getAttribute('href') === '#' + id;
      link.classList.toggle('is-active', active);
      if (active) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    });
  }
  var ticking = false;
  function updateActive() {
    ticking = false;
    if (!sections.length) return;
    var mark = window.scrollY + 150;
    var current = sections[0].id;
    sections.forEach(function (section) {
      var top = section.getBoundingClientRect().top + window.scrollY;
      if (top <= mark) current = section.id;
    });
    setActive(current);
  }
  function onScroll() {
    if (!ticking) {
      ticking = true;
      window.requestAnimationFrame(updateActive);
    }
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', onScroll);
  updateActive();

  var cards = Array.prototype.slice.call(document.querySelectorAll('.round-card'));
  var filterButtons = Array.prototype.slice.call(
    document.querySelectorAll('.filter-pill')
  );
  var search = document.getElementById('ledger-search');
  var status = document.getElementById('ledger-status');
  var empty = document.getElementById('ledger-empty');
  var activeFilter = 'all';
  function applyLedger() {
    if (!cards.length) return;
    var query = search ? search.value.trim().toLowerCase() : '';
    var shown = 0;
    cards.forEach(function (card) {
      var effectOk =
        activeFilter === 'all' ||
        card.getAttribute('data-effect') === activeFilter;
      var searchOk =
        !query || card.textContent.toLowerCase().indexOf(query) !== -1;
      var visible = effectOk && searchOk;
      if (visible) {
        card.removeAttribute('hidden');
        shown += 1;
      } else {
        card.setAttribute('hidden', '');
      }
    });
    if (status) status.textContent = '显示 ' + shown + ' / ' + cards.length + ' 轮';
    if (empty) empty.hidden = shown !== 0;
  }
  function resetLedger() {
    activeFilter = 'all';
    if (search) search.value = '';
    filterButtons.forEach(function (button) {
      var active = button.getAttribute('data-filter') === 'all';
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    applyLedger();
  }
  filterButtons.forEach(function (button) {
    button.addEventListener('click', function () {
      activeFilter = button.getAttribute('data-filter') || 'all';
      filterButtons.forEach(function (other) {
        var active = other === button;
        other.classList.toggle('is-active', active);
        other.setAttribute('aria-pressed', active ? 'true' : 'false');
      });
      applyLedger();
    });
  });
  if (search) search.addEventListener('input', applyLedger);
  Array.prototype.forEach.call(
    document.querySelectorAll('a[href^="#round-"]'),
    function (link) {
      link.addEventListener('click', resetLedger);
    }
  );
  var expandAll = document.getElementById('expand-all');
  var collapseAll = document.getElementById('collapse-all');
  if (expandAll) {
    expandAll.addEventListener('click', function () {
      cards.forEach(function (card) { card.open = true; });
    });
  }
  if (collapseAll) {
    collapseAll.addEventListener('click', function () {
      cards.forEach(function (card) { card.open = false; });
    });
  }

  var printOpen = [];
  window.addEventListener('beforeprint', function () {
    printOpen = Array.prototype.map.call(
      document.querySelectorAll('details'),
      function (item) { return item.open; }
    );
    Array.prototype.forEach.call(
      document.querySelectorAll('.round-card, .protocol-panel, .evo-claim, .evo-thread, .evo-drill, .monitor-change-details'),
      function (item) { item.open = true; }
    );
    Array.prototype.forEach.call(
      document.querySelectorAll('.round-sources'),
      function (item) { item.open = false; }
    );
  });
  window.addEventListener('afterprint', function () {
    Array.prototype.forEach.call(
      document.querySelectorAll('details'),
      function (item, index) { item.open = printOpen[index] || false; }
    );
  });
})();
</script>"""



def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _icon(name: str, class_name: str = "icon") -> str:
    return (
        f'<svg class="{class_name}" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true">{ICONS[name]}</svg>'
    )


def _tone_class(effect: Mapping[str, Any]) -> str:
    return f"tone-{effect['tone']}"


def _section_head(
    number: str, title: str, subtitle: str, note: str = ""
) -> str:
    note_html = f'<div class="section-note">{esc(note)}</div>' if note else ""
    return (
        '<div class="section-head">'
        '<div class="section-title">'
        f'<span class="section-number">{esc(number)}</span>'
        f"<div><h2>{esc(title)}</h2><p class=\"section-sub\">{esc(subtitle)}</p></div>"
        "</div>"
        f"{note_html}"
        "</div>"
    )


def _effect_definitions(protocol: Mapping[str, Any]) -> str:
    rows = []
    for effect in protocol["effects"]:
        description = effect.get("description", "")
        description_html = f"<dd>{esc(description)}</dd>" if description else ""
        english = (
            f' <small>{esc(effect["label_en"])}</small>'
            if effect.get("label_en")
            else ""
        )
        rows.append(
            f'<div class="protocol-effect {_tone_class(effect)}">'
            f'<dt><span class="protocol-glyph" aria-hidden="true">{esc(effect["glyph"])}</span>'
            f'{esc(effect["label"])}{english}</dt>{description_html}</div>'
        )
    return "".join(rows)


def _protocol_gate_definitions(protocol: Mapping[str, Any]) -> str:
    gates = protocol["maturity_gates"]
    if not gates:
        return '<p class="muted">This protocol defines no maturity gates.</p>'
    rows = []
    for gate in gates:
        english = (
            f' <span class="muted">{esc(gate["label_en"])}</span>'
            if gate.get("label_en")
            else ""
        )
        description = gate.get("description", "")
        description_html = f"<p>{esc(description)}</p>" if description else ""
        rows.append(
            f"<li><strong>{esc(gate['label'])}</strong>{english}{description_html}</li>"
        )
    return f'<ol class="protocol-gates">{"".join(rows)}</ol>'


def _protocol_details(protocol: Mapping[str, Any]) -> str:
    return (
        '<details class="protocol-panel">'
        "<summary>"
        '<span class="protocol-kicker">Audit protocol</span>'
        f'<strong>{esc(protocol["name"])} '
        f'<span class="protocol-version">v{esc(protocol["version"])}</span></strong>'
        f'<span class="protocol-id">{esc(protocol["id"])}</span>'
        "</summary>"
        '<div class="protocol-body">'
        '<p class="protocol-intro">本报告按此协议解释效果与检查门。协议随记录保存；'
        "修改词表或阶梯时应改用新版本，不同协议下的标签不直接比较。</p>"
        '<div class="protocol-grid">'
        "<section>"
        '<h3>效果词表 / Effects</h3>'
        f'<dl class="protocol-effects">{_effect_definitions(protocol)}</dl>'
        "</section>"
        "<section>"
        '<h3>成熟度阶梯 / Maturity gates</h3>'
        f"{_protocol_gate_definitions(protocol)}"
        "</section>"
        "</div></div></details>"
    )


def _round_sources_html(data: Mapping[str, Any]) -> str:
    sources = data["envelope"].get("round_sources") or []
    if not sources:
        return ""
    rows = []
    for source in sources:
        paths = " ".join(f"<code>{esc(path)}</code>" for path in source["paths"])
        note = source.get("note", "")
        note_html = f'<span class="locator">{esc(note)}</span>' if note else ""
        rows.append(
            f"<li><strong>{esc(source['id'])}</strong>{paths}{note_html}</li>"
        )
    return (
        '<details class="round-sources"><summary>轮次来源 / Round sources'
        f' <span class="micro">{len(sources)}</span></summary>'
        f'<ul>{"".join(rows)}</ul></details>'
    )


def _goal_html(goal: Mapping[str, Any]) -> str:
    level = GOAL_LEVEL_LABELS[goal["level"]]
    status = GOAL_STATUS_LABELS[goal["status"]]
    statement = goal.get("statement")
    if goal["status"] == "pending" or not statement:
        text = '<p class="goal-text pending">目标待定</p>'
    else:
        text = f'<p class="goal-text">{esc(statement)}</p>'
    return (
        f'<li class="goal-item">'
        f'<div class="goal-head"><strong>{esc(level)}</strong>'
        f'<span class="status {esc(status if goal["status"] == "pending" else "")}">{esc(status)}</span></div>'
        f"{text}</li>"
    )


def _effect_table(
    protocol: Mapping[str, Any], counts: Counter[str], round_count: int
) -> str:
    rows = []
    for effect in protocol["effects"]:
        effect_id = effect["id"]
        count = counts.get(effect_id, 0)
        share = (100 * count / round_count) if round_count else 0.0
        english = (
            f'<small>{esc(effect["label_en"])}</small>'
            if effect.get("label_en")
            else ""
        )
        zero_class = " is-zero" if count == 0 else ""
        rows.append(
            f'<tr class="effect-row {_tone_class(effect)}{zero_class}" '
            f'data-effect="{esc(effect_id)}" data-count="{count}" '
            f'title="{esc(effect.get("description", ""))}">'
            '<th scope="row" class="effect-cell">'
            '<span class="effect-swatch" aria-hidden="true"></span>'
            f'<span class="effect-name">{esc(effect["label"])}{english}</span></th>'
            f'<td class="effect-count"><strong>{count}</strong></td>'
            f'<td class="effect-share">{share:.1f}%</td></tr>'
        )
    return (
        '<table class="effect-table">'
        '<caption class="sr-only">Primary effect frequency for this envelope.</caption>'
        '<thead><tr><th scope="col">Effect</th><th scope="col">Primary</th>'
        '<th scope="col">Share</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>'
    )


def _claim_value(field: str, value: str) -> str:
    labels = {
        "evidence": CLAIM_EVIDENCE_LABELS,
        "disposition": CLAIM_DISPOSITION_LABELS,
        "maturity": CLAIM_MATURITY_LABELS,
    }.get(field, {})
    return esc(labels.get(value, value))


def _claim_pills(state: Mapping[str, str]) -> str:
    return (
        '<span class="claim-pills">'
        f'<span class="claim-pill state-evidence-{esc(state["evidence"])}">'
        f'证据 · {_claim_value("evidence", state["evidence"])}</span>'
        f'<span class="claim-pill state-disposition-{esc(state["disposition"])}">'
        f'处置 · {_claim_value("disposition", state["disposition"])}</span>'
        f'<span class="claim-pill state-maturity-{esc(state["maturity"])}">'
        f'成熟度 · {_claim_value("maturity", state["maturity"])}</span>'
        "</span>"
    )


def _claim_diff_html(
    before: Mapping[str, str], after: Mapping[str, str]
) -> str:
    rows = []
    for field in ("evidence", "disposition", "maturity"):
        if before[field] == after[field]:
            continue
        rows.append(
            '<div class="claim-diff-row">'
            f'<span class="claim-diff-label">{esc(CLAIM_STATE_LABELS[field])}</span>'
            f'<span class="claim-diff-before">{_claim_value(field, before[field])}</span>'
            '<span class="claim-diff-arrow" aria-hidden="true">→</span>'
            f'<span class="claim-diff-after">{_claim_value(field, after[field])}</span>'
            "</div>"
        )
    if before["scope"] != after["scope"]:
        rows.append(
            '<div class="claim-diff-row claim-diff-scope">'
            '<span class="claim-diff-label">适用范围</span>'
            f'<span class="claim-diff-before">{esc(before["scope"])}</span>'
            '<span class="claim-diff-arrow" aria-hidden="true">→</span>'
            f'<span class="claim-diff-after">{esc(after["scope"])}</span>'
            "</div>"
        )
    if not rows:
        rows.append(
            '<div class="claim-diff-row is-same">状态未改变。</div>'
        )
    return f'<div class="claim-diff">{"".join(rows)}</div>'


def _claim_refs_html(refs: list[Mapping[str, Any]]) -> str:
    items = "".join(
        "<li>"
        f"<code>{esc(ref['path'])}</code>"
        f'<span class="locator">{esc(ref["locator"])}</span>'
        "</li>"
        for ref in refs
    )
    return f'<ul class="refs claim-refs">{items}</ul>'


def _claim_warning_html(items: list[Mapping[str, Any]]) -> str:
    if not items:
        return ""
    messages = "".join(
        f"<li>{esc(item.get('message', '方向冲突'))}</li>" for item in items
    )
    note = next(
        (item.get("note", "") for item in items if item.get("note")), ""
    )
    note_html = (
        f'<p class="claim-warning-note">原说明：{esc(note)}</p>' if note else ""
    )
    return (
        '<div class="claim-warning" role="note">'
        "<strong>方向提醒</strong>"
        f"<ul>{messages}</ul>{note_html}</div>"
    )


def _claims_html(
    data: Mapping[str, Any], rounds: list[Mapping[str, Any]]
) -> str:
    claims = data.get("claims") or []
    if not claims:
        return (
            '<p class="empty-state claim-empty">本记录没有主张级状态。'
            "报告不会把轮次主效果分配给线程，也无法判断核心主张是否得到推进；"
            "需要审计者补充 claim_changes 后再评估。</p>"
        )
    thread_names = {thread["id"]: thread["name"] for thread in data["threads"]}
    changes_by_claim: dict[str, list[tuple[Mapping[str, Any], Mapping[str, Any]]]] = {
        claim["id"]: [] for claim in claims
    }
    for round_item in rounds:
        for change in round_item.get("claim_changes", []):
            changes_by_claim.setdefault(change["claim_id"], []).append(
                (round_item, change)
            )
    warnings = claim_change_warnings(data)
    warnings_by_change: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for warning in warnings:
        warnings_by_change.setdefault(
            (warning["round_id"], warning["claim_id"]), []
        ).append(warning)

    cards = []
    for claim in claims:
        entries = changes_by_claim.get(claim["id"], [])
        current = entries[-1][1]["after"] if entries else None
        current_round = entries[-1][0]["id"] if entries else None
        pills = (
            _claim_pills(current)
            if current is not None
            else '<span class="claim-pills"><span class="claim-pill">未记录状态</span></span>'
        )
        current_html = ""
        if current is not None:
            current_html = (
                '<div class="claim-current">'
                f'<span class="claim-current-round">最新状态 · 第 {esc(current_round)} 轮</span>'
                f'<p class="claim-scope"><span>适用范围</span>{esc(current["scope"])}</p>'
                "</div>"
            )
        timeline = []
        for round_item, change in entries:
            note = change.get("note", "")
            note_html = (
                f'<p class="claim-note">{esc(note)}</p>' if note else ""
            )
            timeline.append(
                '<li class="claim-change">'
                '<div class="claim-change-head">'
                f'<a class="claim-round" href="#round-{esc(round_item["id"])}">'
                f'第 {esc(round_item["id"])} 轮</a>'
                f'<span class="claim-change-label change-{esc(change["change"])}">'
                f'{esc(CLAIM_CHANGE_LABELS[change["change"]])}</span>'
                "</div>"
                f'{_claim_diff_html(change["before"], change["after"])}'
                f"{note_html}"
                f'{_claim_warning_html(warnings_by_change.get((round_item["id"], claim["id"]), []))}'
                f'{_claim_refs_html(change["evidence_refs"])}'
                "</li>"
            )
        timeline_html = (
            '<ol class="claim-timeline">' + "".join(timeline) + "</ol>"
            if timeline
            else '<p class="empty-state">该主张尚无已记录的状态变化。</p>'
        )
        cards.append(
            f'<details class="claim-card" id="claim-{esc(claim["id"])}" open>'
            '<summary class="claim-head">'
            f'<span class="claim-id">{esc(claim["id"])}</span>'
            '<span class="claim-heading">'
            f'<span class="claim-statement">{esc(claim["statement"])}</span>'
            f'<span class="claim-thread">{esc(thread_names[claim["thread_id"]])}</span>'
            "</span>"
            f"{pills}"
            "</summary>"
            '<div class="claim-body">'
            f"{current_html}{timeline_html}"
            "</div></details>"
        )
    warning_banner = ""
    if warnings:
        warning_banner = (
            '<div class="claim-warning-summary"><strong>方向提醒</strong>'
            f"本记录有 {len(warnings)} 条主张变化的方向与结构化前后状态存在明显张力；"
            "警告不会被自动拒绝或改写，请核对原说明。</div>"
        )
    return (
        f"{warning_banner}"
        '<div class="claim-summary">'
        f'<strong>{len(claims)} 条主张</strong>'
        f'<span>{sum(len(entries) for entries in changes_by_claim.values())} 次状态变化</span>'
        '<span>人工校准当前只覆盖轮次标签；主张级记录仍需独立复核。</span>'
        "</div>"
        f'<div class="claim-list">{"".join(cards)}</div>'
    )


def _thread_claims_html(data: Mapping[str, Any]) -> str:
    claims_by_thread: dict[str, list[Mapping[str, Any]]] = {}
    for claim in data.get("claims") or []:
        claims_by_thread.setdefault(claim["thread_id"], []).append(claim)
    rows = []
    for thread in data["threads"]:
        thread_claims = claims_by_thread.get(thread["id"], [])
        if thread_claims:
            items = " ".join(
                f'<a href="#claim-{esc(claim["id"])}">{esc(claim["id"])}</a>'
                for claim in thread_claims
            )
            state = f'<span class="thread-claim-links">{items}</span>'
        else:
            state = '<span class="thread-claim-none">未记录主张</span>'
        rows.append(
            '<div class="thread-claim-row">'
            f'<strong>{esc(thread["name"])}</strong>'
            f'<span class="thread-claim-meta">'
            f'{len(thread_claims)} 条主张</span>{state}</div>'
        )
    if not rows:
        return ""
    return (
        '<div class="thread-claims"><div class="panel-head">'
        '<h3>线程与主张 / Threads and claims</h3>'
        '<span class="panel-kicker">Progress is read from claims, not round labels</span>'
        "</div>"
        f'{"".join(rows)}</div>'
    )


def _claim_coverage_html(
    data: Mapping[str, Any], rounds: list[Mapping[str, Any]]
) -> str:
    claims = data.get("claims") or []
    if not claims:
        return (
            '<div class="claim-coverage is-empty"><strong>主张级状态尚未记录</strong>'
            "本包络无法判断核心主张是否推进；轮次主效果只作用于轮次，不归给线程。"
            "</div>"
        )
    changes = [
        change
        for round_item in rounds
        for change in round_item.get("claim_changes", [])
    ]
    latest_by_claim: dict[str, str] = {}
    for round_item in rounds:
        for change in round_item.get("claim_changes", []):
            latest_by_claim[change["claim_id"]] = change["after"]["evidence"]
    latest_evidence = Counter(latest_by_claim.values())
    tallies = "、".join(
        f"{CLAIM_EVIDENCE_LABELS[state]} {latest_evidence[state]}"
        for state in CLAIM_EVIDENCE_STATES
        if latest_evidence.get(state)
    )
    return (
        '<div class="claim-coverage"><strong>主张级状态已记录</strong>'
        f"{len(claims)} 条主张、{len(changes)} 次前后变化"
        + (f"；各主张最新证据状态：{tallies}" if tallies else "")
        + "。人工校准当前只覆盖轮次标签；主张级记录仍需独立复核。"
        "</div>"
    )


def _blind_label_html(
    label: Mapping[str, Any],
    effects: Mapping[str, Mapping[str, Any]],
    thread_names: Mapping[str, str],
    heading: str,
) -> str:
    primary_effect = label["primary_effect"]
    primary = effects.get(primary_effect, {})
    effect_tags = "".join(
        f'<span class="tag {_tone_class(effects[effect])}">'
        f'{esc(effects[effect]["label"])}</span>'
        for effect in label["effects"]
    )
    thread_tags = "".join(
        f'<span class="tag">{esc(thread_names.get(thread_id, thread_id))}</span>'
        for thread_id in label["thread_ids"]
    )
    return (
        '<section class="blind-side">'
        f"<h4>{esc(heading)}</h4>"
        '<p class="blind-primary">'
        f'<strong>{esc(primary.get("label", primary_effect))}</strong>'
        + (
            f'<small>{esc(primary.get("label_en", ""))}</small>'
            if primary.get("label_en")
            else ""
        )
        + "</p>"
        '<dl class="blind-label-facts">'
        f'<div><dt>效果向量</dt><dd><div class="chips">{effect_tags}</div></dd></div>'
        f'<div><dt>线程</dt><dd><div class="chips">{thread_tags}</div></dd></div></dl>'
        "</section>"
    )


def _blind_badge(text: str, matched: bool) -> str:
    state = "is-match" if matched else "is-mismatch"
    return f'<span class="blind-badge {state}">{esc(text)}</span>'


def _blind_html(
    data: Mapping[str, Any],
    effects: Mapping[str, Mapping[str, Any]],
    thread_names: Mapping[str, str],
) -> str:
    reviews = data.get("blind_reviews") or []
    if not reviews:
        summary = summarize_blind_reviews(data)
        return (
            '<p class="empty-state blind-empty">尚未记录盲评'
            f'（覆盖 {summary["covered_rounds"]}/{summary["round_count"]} 轮）。'
            "先运行 <code>calibration --blind</code>，独立填写 <code>human_*</code> 列，"
            "再用 <code>blind-review</code> 记录；一致性率和逐轮分歧会显示在这里。"
            "</p>"
        )
    summary = summarize_blind_reviews(data)
    total = summary["total_reviews"]

    def rate(count: int, value: float | None) -> str:
        if value is None:
            return "—"
        return f"{count}/{total} · {value:.0%}"

    def overlap(value: float | None) -> str:
        return "—" if value is None else f"{value:.0%}"

    metrics = (
        '<div class="blind-metric"><span>盲评记录</span>'
        f'<strong>{total}</strong><small>覆盖 {summary["covered_rounds"]}/'
        f'{summary["round_count"]} 轮 · {summary["reviewer_count"]} 位评审者</small></div>'
        '<div class="blind-metric"><span>主效果一致</span>'
        f'<strong>{esc(rate(summary["primary_matches"], summary["primary_match_rate"]))}</strong>'
        "<small>exact id match</small></div>"
        '<div class="blind-metric"><span>效果向量完全一致</span>'
        f'<strong>{esc(rate(summary["effects_exact_matches"], summary["effects_exact_rate"]))}</strong>'
        f'<small>平均重合 {esc(overlap(summary["mean_effects_jaccard"]))}</small></div>'
        '<div class="blind-metric"><span>线程完全一致</span>'
        f'<strong>{esc(rate(summary["threads_exact_matches"], summary["threads_exact_rate"]))}</strong>'
        f'<small>平均重合 {esc(overlap(summary["mean_threads_jaccard"]))}</small></div>'
    )
    round_order = {
        round_item["id"]: index
        for index, round_item in enumerate(data["rounds"])
    }
    ordered = sorted(
        reviews,
        key=lambda review: (
            round_order.get(review["round_id"], len(round_order)),
            review["reviewer"],
        ),
    )
    cards = []
    for review in ordered:
        comparison = compare_labels(review["ai"], review["human"])
        badges = "".join(
            (
                _blind_badge(
                    "主效果一致" if comparison["primary_match"] else "主效果分歧",
                    comparison["primary_match"],
                ),
                _blind_badge(
                    "效果向量一致"
                    if comparison["effects_exact_match"]
                    else f"效果向量分歧 · 重合 {comparison['effects_jaccard']:.0%}",
                    comparison["effects_exact_match"],
                ),
                _blind_badge(
                    "线程一致"
                    if comparison["threads_exact_match"]
                    else f"线程分歧 · 重合 {comparison['threads_jaccard']:.0%}",
                    comparison["threads_exact_match"],
                ),
            )
        )
        meta = [f"评审者：{esc(review['reviewer'])}"]
        if review.get("reviewed_at"):
            meta.append(esc(review["reviewed_at"]))
        cards.append(
            '<article class="blind-card">'
            '<div class="blind-card-head">'
            f'<a class="blind-round" href="#round-{esc(review["round_id"])}">'
            f'第 {esc(review["round_id"])} 轮</a>'
            f'<span class="blind-reviewer">{" · ".join(meta)}</span>'
            f'<span class="blind-badges">{badges}</span>'
            "</div>"
            '<div class="blind-pair">'
            f'{_blind_label_html(review["ai"], effects, thread_names, "AI 初稿")}'
            f'{_blind_label_html(review["human"], effects, thread_names, "人工盲评")}'
            "</div>"
            f'<p class="blind-human-note"><span>人工理由</span>{esc(review["note"])}</p>'
            "</article>"
        )
    return (
        '<div class="blind-summary">'
        f'<div class="blind-metrics">{metrics}</div>'
        '<p class="blind-caveat">对照对象是原始 AI 初稿标签，不是人工校准后的有效标签。'
        "一致性率只描述这批判注与 AI 初稿的差异，不能当作研究进度分数，也不能代替分歧复核。</p>"
        "</div>"
        f'<div class="blind-list">{"".join(cards)}</div>'
    )


def _effect_strip(
    data: Mapping[str, Any], effects: Mapping[str, Mapping[str, Any]]
) -> str:
    cells = []
    for item in data["rounds"]:
        effect = item["primary_effect"]
        meta = effects[effect]
        cells.append(
            f'<a class="strip-cell {_tone_class(meta)}" href="#round-{esc(item["id"])}" '
            f'title="{esc(item["id"])} · {esc(meta["label"])}">'
            f'<span class="strip-id">{esc(item["id"])}</span>'
            f'<span class="strip-glyph" aria-hidden="true">{esc(meta["glyph"])}</span>'
            f'<span class="sr-only">{esc(meta["label"])}</span></a>'
        )
    return "".join(cells)


def _thread_matrix(data: Mapping[str, Any]) -> str:
    rounds = data["rounds"]
    if not rounds or not data["threads"]:
        return '<p class="empty-state">No threads or rounds are recorded in this envelope yet.</p>'
    claim_counts = Counter(
        claim["thread_id"] for claim in data.get("claims") or []
    )
    header = "".join(
        f'<th scope="col"><a href="#round-{esc(item["id"])}">{esc(item["id"])}</a></th>'
        for item in rounds
    )
    rows = []
    for thread in data["threads"]:
        cells = []
        row_count = 0
        for item in rounds:
            if thread["id"] not in item["thread_ids"]:
                cells.append('<td class="matrix-empty" aria-hidden="true"></td>')
                continue
            row_count += 1
            cells.append(
                "<td>"
                '<a class="matrix-node is-involved" '
                f'href="#round-{esc(item["id"])}" '
                f'title="第 {esc(item["id"])} 轮涉及此线程；不表示效果或进展">'
                '<span aria-hidden="true">·</span>'
                '<span class="sr-only">该轮涉及此线程</span></a></td>'
            )
        rows.append(
            '<tr><th class="thread-head" scope="row">'
            f'<span class="thread-name">{esc(thread["name"])}</span>'
            f'<span class="thread-count">{row_count} rounds · '
            f'{claim_counts.get(thread["id"], 0)} claims</span>'
            f'</th>{"".join(cells)}</tr>'
        )
    compact = len(rounds) <= 4
    container_class = "matrix-scroll compact" if compact else "matrix-scroll"
    table_class = "thread-matrix compact" if compact else "thread-matrix"
    return (
        f'<div class="{container_class}"><table class="{table_class}">'
        '<caption class="sr-only">Thread involvement by round; cells do not encode effects.</caption>'
        f"<thead><tr><th class=\"thread-head\">线程 / Thread</th>{header}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _ledger_controls(
    protocol: Mapping[str, Any], counts: Counter[str], round_count: int
) -> str:
    if round_count == 0:
        return ""
    buttons = [
        '<button class="filter-pill is-active" type="button" data-filter="all" '
        f'aria-pressed="true">全部 <span class="filter-count">{round_count}</span></button>'
    ]
    for effect in protocol["effects"]:
        effect_id = effect["id"]
        buttons.append(
            f'<button class="filter-pill" type="button" data-filter="{esc(effect_id)}" '
            f'aria-pressed="false">{esc(effect["label"])} '
            f'<span class="filter-count">{counts.get(effect_id, 0)}</span></button>'
        )
    search_icon = _icon("search")
    return (
        '<div class="ledger-controls" id="ledger-controls">'
        '<div class="filter-row" role="group" aria-label="按主效果筛选">'
        f'{"".join(buttons)}</div>'
        '<div class="ledger-tools">'
        '<label class="search-box">'
        '<span class="sr-only">搜索轮次</span>'
        f"{search_icon}"
        '<input id="ledger-search" type="search" '
        'placeholder="搜索标题、摘要或证据…" autocomplete="off">'
        "</label>"
        '<button class="text-button" type="button" id="collapse-all">折叠全部</button>'
        '<button class="text-button" type="button" id="expand-all">展开全部</button>'
        "</div></div>"
        '<p class="ledger-status" id="ledger-status" aria-live="polite"></p>'
        '<p class="empty-state ledger-empty" id="ledger-empty" hidden>'
        "没有符合条件的轮次。清空搜索或选择“全部”。</p>"
    )


def _round_gates_html(
    round_item: Mapping[str, Any], protocol: Mapping[str, Any]
) -> str:
    assessments = round_item.get("gates") or []
    if not assessments:
        return ""
    definitions = gate_map(protocol)
    rows = []
    for assessment in assessments:
        gate = definitions[assessment["id"]]
        status = assessment["status"]
        note = assessment.get("note", "")
        note_html = f'<span class="locator">{esc(note)}</span>' if note else ""
        rows.append(
            f'<li><span class="gate-status {esc(status)}">'
            f"{esc(GATE_STATUS_LABELS[status])}</span>"
            f"<strong>{esc(gate['label'])}</strong>{note_html}</li>"
        )
    return (
        '<div class="round-gates"><h3>Maturity gates / 成熟度检查门</h3>'
        f"<ul>{''.join(rows)}</ul></div>"
    )


def _round_calibration_html(calibration: Mapping[str, Any] | None) -> str:
    if calibration is None:
        return ""
    meta = [f'<strong>{CALIBRATION_LABELS[calibration["decision"]]}</strong>']
    if calibration.get("reviewer"):
        meta.append(esc(calibration["reviewer"]))
    if calibration.get("reviewed_at"):
        meta.append(esc(calibration["reviewed_at"]))
    note = calibration.get("note", "")
    note_html = f"<p>{esc(note)}</p>" if note else ""
    return (
        '<aside class="round-calibration"><h3>Human calibration / 人工校准</h3>'
        f'<p>{" · ".join(meta)}</p>{note_html}</aside>'
    )


def _round_claim_changes_html(
    round_item: Mapping[str, Any],
    claim_map: Mapping[str, Mapping[str, Any]],
) -> str:
    changes = round_item.get("claim_changes") or []
    if not changes:
        return ""
    round_warnings = claim_change_warnings({"rounds": [round_item]})
    warnings_by_claim: dict[str, list[Mapping[str, Any]]] = {}
    for warning in round_warnings:
        warnings_by_claim.setdefault(warning["claim_id"], []).append(warning)
    items = []
    for change in changes:
        claim = claim_map[change["claim_id"]]
        note = change.get("note", "")
        note_html = f'<p class="claim-note">{esc(note)}</p>' if note else ""
        items.append(
            '<li class="claim-change">'
            '<div class="claim-change-head">'
            f'<a class="claim-round" href="#claim-{esc(claim["id"])}">'
            f'{esc(claim["id"])}</a>'
            f'<span class="claim-statement">{esc(claim["statement"])}</span>'
            f'<span class="claim-change-label change-{esc(change["change"])}">'
            f'{esc(CLAIM_CHANGE_LABELS[change["change"]])}</span>'
            "</div>"
            f'{_claim_diff_html(change["before"], change["after"])}'
            f"{note_html}"
            f'{_claim_warning_html(warnings_by_claim.get(claim["id"], []))}'
            f'{_claim_refs_html(change["evidence_refs"])}'
            "</li>"
        )
    return (
        '<div class="round-claims"><h3>Claim changes / 主张状态变化</h3>'
        f'<ol class="claim-timeline">{"".join(items)}</ol></div>'
    )


def _effect_basis_html(
    round_item: Mapping[str, Any],
    effects: Mapping[str, Mapping[str, Any]],
    claim_map: Mapping[str, Mapping[str, Any]],
    protocol: Mapping[str, Any],
) -> str:
    basis_items = round_item.get("effect_basis") or []
    if not basis_items:
        return ""
    gates = gate_map(protocol)
    items = []
    for item in basis_items:
        effect_meta = effects.get(item["effect"], {})
        effect_label = effect_meta.get("label", item["effect"])
        target = ""
        claim_id = item.get("claim_id")
        gate_id = item.get("gate_id")
        if claim_id:
            claim = claim_map.get(claim_id)
            if claim is not None:
                target = (
                    f'<a class="basis-target" href="#claim-{esc(claim_id)}">'
                    f'{esc(claim_id)} · {esc(claim["statement"])}</a>'
                )
            else:
                target = f'<span class="basis-target">{esc(claim_id)}</span>'
        elif gate_id:
            gate = gates.get(gate_id, {})
            target = (
                f'<span class="basis-target">{esc(gate.get("label", gate_id))}</span>'
            )
        items.append(
            '<li class="basis-item">'
            '<div class="basis-head">'
            f'<span class="basis-effect {_tone_class(effect_meta)}">{esc(effect_label)}</span>'
            f'<span class="basis-kind">{esc(EFFECT_BASIS_LABELS.get(item["basis"], item["basis"]))}</span>'
            f"{target}</div>"
            f'<p class="basis-note">{esc(item.get("note", ""))}</p>'
            "</li>"
        )
    return (
        '<div class="round-basis"><h3>Effect basis / 判定依据</h3>'
        f'<ul class="basis-list">{"".join(items)}</ul></div>'
    )


def _round_html(
    data: Mapping[str, Any],
    round_item: Mapping[str, Any],
    protocol: Mapping[str, Any],
    effects: Mapping[str, Mapping[str, Any]],
    calibration: Mapping[str, Any] | None,
    claim_map: Mapping[str, Mapping[str, Any]],
) -> str:
    thread_names = {thread["id"]: thread["name"] for thread in data["threads"]}
    effect = effects[round_item["primary_effect"]]
    english = (
        f'<small>{esc(effect["label_en"])}</small>'
        if effect.get("label_en")
        else ""
    )
    vector = "".join(
        f'<span class="tag {_tone_class(effects[each])}">{esc(effects[each]["label"])}</span>'
        for each in round_item["effects"]
    )
    threads = "".join(
        f'<span class="tag">{esc(thread_names[thread_id])}</span>'
        for thread_id in round_item["thread_ids"]
    )
    refs = "".join(
        '<li>'
        f"<code>{esc(ref['path'])}</code>"
        f'<span class="locator">{esc(ref["locator"])}</span>'
        "</li>"
        for ref in round_item["evidence_refs"]
    )
    if not refs:
        refs = (
            '<li><span class="locator">没有证据引用；主效果保留为'
            f'「{esc(effect["label"])}」。</span></li>'
        )
    flags = round_item.get("flags") or []
    flag_html = ""
    if flags:
        flag_items = "".join(f"<li>{esc(flag)}</li>" for flag in flags)
        flag_html = (
            '<aside class="flags"><h3>审阅提示 / Audit notes</h3>'
            f"<ul>{flag_items}</ul></aside>"
        )
    gate_html = _round_gates_html(round_item, protocol)
    calibration_html = _round_calibration_html(calibration)
    claim_html = _round_claim_changes_html(round_item, claim_map)
    basis_html = _effect_basis_html(round_item, effects, claim_map, protocol)
    return (
        f'<details class="round-card {_tone_class(effect)}" '
        f'id="round-{esc(round_item["id"])}" data-effect="{esc(round_item["primary_effect"])}" open>'
        "<summary>"
        f'<span class="round-seq">{esc(round_item["id"])}</span>'
        '<span class="round-heading">'
        f'<span class="round-title">{esc(round_item["title"])}</span>'
        '<span class="round-overline">核心效果 / Primary effect</span>'
        "</span>"
        f'<span class="pill">{esc(effect["label"])}{english}</span>'
        "</summary>"
        '<div class="round-body">'
        f'<p class="round-summary">{esc(round_item["summary"])}</p>'
        '<dl class="round-facts">'
        f'<div><dt>效果向量 / Effect vector</dt><dd><div class="chips">{vector}</div></dd></div>'
        f'<div><dt>涉及线程 / Threads</dt><dd><div class="chips">{threads}</div></dd></div>'
        "</dl>"
        f"{claim_html}"
        f"{basis_html}"
        f"{gate_html}"
        f'<ul class="refs">{refs}</ul>'
        f"{flag_html}"
        f"{calibration_html}"
        "</div></details>"
    )


# ---------------------------------------------------------------------------
# Homepage dashboard: research overview, verification, attention, direction
# ---------------------------------------------------------------------------


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def _display_scalar(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _round_id_set(data: Mapping[str, Any]) -> set[str]:
    ids: set[str] = set()
    for item in data.get("rounds") or []:
        if isinstance(item, Mapping) and item.get("id") is not None:
            ids.add(str(item["id"]))
    return ids


def _claim_id_set(data: Mapping[str, Any]) -> set[str]:
    ids: set[str] = set()
    for claim in data.get("claims") or []:
        if isinstance(claim, Mapping) and claim.get("id") is not None:
            ids.add(str(claim["id"]))
    return ids


def _unique_values(values: Any) -> list[str]:
    result: list[str] = []
    if not isinstance(values, (list, tuple)):
        return result
    for value in values:
        if value in (None, ""):
            continue
        text = str(value)
        if text not in result:
            result.append(text)
    return result


def _round_link_html(
    round_id: str,
    valid_round_ids: set[str],
    css_class: str = "verify-round-link",
) -> str:
    if not round_id:
        return ""
    text = f"第 {round_id} 轮"
    if round_id in valid_round_ids:
        return f'<a class="{css_class}" href="#round-{esc(round_id)}">{esc(text)}</a>'
    return f'<span class="{css_class} is-plain">{esc(text)}</span>'


def _claim_link_html(
    claim_id: str, valid_claim_ids: set[str], css_class: str = "direction-link"
) -> str:
    if not claim_id:
        return ""
    if claim_id in valid_claim_ids:
        return (
            f'<a class="{css_class}" href="#claim-{esc(claim_id)}">'
            f"主张 {esc(claim_id)}</a>"
        )
    return f'<span class="{css_class} is-plain">主张 {esc(claim_id)}</span>'


def _link_sequence(
    ids: list[str],
    kind: str,
    valid_ids: set[str],
    css_class: str = "direction-link",
    limit: int = 8,
) -> str:
    links: list[str] = []
    for value in ids[:limit]:
        if kind == "round":
            links.append(
                f'<a class="{css_class}" href="#round-{esc(value)}">'
                f"第 {esc(value)} 轮</a>"
                if value in valid_ids
                else f'<span class="{css_class} is-plain">第 {esc(value)} 轮</span>'
            )
        else:
            links.append(
                f'<a class="{css_class}" href="#claim-{esc(value)}">'
                f"{esc(value)}</a>"
                if value in valid_ids
                else f'<span class="{css_class} is-plain">{esc(value)}</span>'
            )
    if len(ids) > limit:
        links.append(f'<span class="{css_class} is-plain">等 {len(ids)} 项</span>')
    return "".join(links)


def _stat_card_html(
    label: str,
    value: Any,
    detail: str = "",
    tone: str = "",
) -> str:
    tone_class = f" {tone}" if tone else ""
    return (
        f'<div class="stat-card{tone_class}" role="listitem">'
        f'<strong class="stat-value">{esc(_display_scalar(value))}</strong>'
        f'<span class="stat-label">{esc(label)}</span>'
        f'<span class="stat-detail">{esc(detail)}</span>'
        "</div>"
    )


def _narrative_html(
    narrative: Mapping[str, Any],
    round_ids: set[str],
    claim_ids: set[str],
) -> str:
    text = _safe_text(narrative.get("text")) or _safe_text(
        narrative.get("empty_note")
    )
    if not text:
        return ""
    disclaimer = _safe_text(narrative.get("disclaimer"))
    goal = narrative.get("goal")
    goal_html = ""
    if isinstance(goal, Mapping) and _safe_text(goal.get("statement")):
        goal_html = (
            '<p class="abstract-goal">'
            f'<span class="abstract-goal-tag">{esc(_safe_text(goal.get("level_label")) or "记录目标")}</span>'
            f'<span>{esc(_safe_text(goal.get("statement")))}</span></p>'
        )
    point_html: list[str] = []
    for index, point in enumerate(narrative.get("changed_points") or [], 1):
        if not isinstance(point, Mapping):
            continue
        links: list[str] = []
        point_rounds = [
            _safe_text(value)
            for value in point.get("round_ids") or []
            if _safe_text(value) in round_ids
        ]
        if point_rounds:
            links.append(
                '<span class="change-point-link-group"><span class="change-point-link-label">轮次</span>'
                + _link_sequence(
                    point_rounds,
                    "round",
                    round_ids,
                    css_class="change-link",
                    limit=6,
                )
                + "</span>"
            )
        point_claims = [
            _safe_text(value)
            for value in point.get("claim_ids") or []
            if _safe_text(value) in claim_ids
        ]
        if point_claims:
            links.append(
                '<span class="change-point-link-group"><span class="change-point-link-label">主张</span>'
                + _link_sequence(
                    point_claims,
                    "claim",
                    claim_ids,
                    css_class="change-link",
                    limit=4,
                )
                + "</span>"
            )
        link_html = (
            f'<div class="change-point-links">{"".join(links)}</div>'
            if links
            else ""
        )
        point_html.append(
            f'<div class="change-point" role="listitem" '
            f'data-change-kind="{esc(_safe_text(point.get("kind")))}">'
            '<div class="change-point-head">'
            f'<span class="change-point-num">{index:02d}</span>'
            f'<span class="change-point-label">{esc(_safe_text(point.get("label")))}</span>'
            "</div>"
            f'<p class="change-point-text">{esc(_safe_text(point.get("text")))}</p>'
            f"{link_html}</div>"
        )
    points_html = (
        '<div class="change-points" role="list" aria-label="记录中的主要变化">'
        f'{"".join(point_html)}</div>'
        if point_html
        else ""
    )
    disclaimer_html = (
        '<p class="abstract-disclaimer"><span>阅读边界</span>'
        f"{esc(disclaimer)}</p>"
        if disclaimer
        else ""
    )
    return (
        '<div class="research-abstract" id="research-narrative" '
        'data-research-narrative="extractive">'
        '<div class="abstract-head">'
        f'<span class="abstract-label">{esc(_safe_text(narrative.get("label")) or "结构化记录摘要")}'
        "<span class=\"abstract-label-en\">Record abstract</span></span>"
        '<span class="abstract-stamp" title="只重组已有记录，不生成新的科研判断">'
        "结构化抽取 · 非新判断</span>"
        "</div>"
        f"{goal_html}"
        f'<p class="abstract-text">{esc(text)}</p>'
        f"{points_html}"
        f"{disclaimer_html}"
        "</div>"
    )


def _monitor_change_entries_html(entries: list[Mapping[str, Any]]) -> str:
    items: list[str] = []
    for entry in entries[:8]:
        path = _safe_text(entry.get("path"))
        change = _safe_text(entry.get("change_label") or entry.get("change"))
        reason = _safe_text(entry.get("reason"))
        bits: list[str] = []
        if path:
            bits.append(f"<code>{esc(path)}</code>")
        if change:
            bits.append(f'<span class="monitor-change-kind">{esc(change)}</span>')
        if reason:
            bits.append(f'<span class="monitor-change-reason">{esc(reason)}</span>')
        if bits:
            items.append(f'<li>{" ".join(bits)}</li>')
    if len(entries) > 8:
        items.append(
            f'<li class="monitor-change-more">… 共 {len(entries)} 项，'
            "完整记录见 monitor 运行结果。</li>"
        )
    return f'<ul class="monitor-change-list">{"".join(items)}</ul>'


DOC_SIGNAL_DISPLAY_LIMIT = 12
DOC_SIGNAL_LINE_LIMIT = 6
DOC_SIGNAL_SNIPPET_CHARS = 420
_URL_SCHEME_RE = re.compile(r"(?i)\b(https?)://")


def _doc_signal_esc(value: Any) -> str:
    """Escape user documentation text and keep the report offline.

    Snippets may contain URLs from the source document.  They are rendered as
    plain escaped text (never as links); the colon is entity-encoded so the
    generated HTML contains no literal external URL scheme.
    """
    escaped = esc(_safe_text(value))
    return _URL_SCHEME_RE.sub(lambda match: match.group(1) + "&#58;//", escaped)


def _doc_signal_line_html(line: Mapping[str, Any]) -> str:
    bits: list[str] = []
    number = line.get("line")
    if isinstance(number, int) and not isinstance(number, bool) and number > 0:
        bits.append(f"第 {number} 行")
    elif isinstance(number, str) and number.strip():
        bits.append(f"第 {esc(number.strip())} 行")
    text = _safe_text(line.get("text")).strip()
    if text:
        if len(text) > DOC_SIGNAL_SNIPPET_CHARS:
            text = text[:DOC_SIGNAL_SNIPPET_CHARS] + "…"
        bits.append(f"<code>{_doc_signal_esc(text)}</code>")
    terms = _unique_values(line.get("terms") or [])
    if terms:
        bits.append(
            '<span class="monitor-change-reason">命中：'
            f"{_doc_signal_esc('、'.join(terms))}</span>"
        )
    if not bits:
        return ""
    return f"<li>{' '.join(bits)}</li>"


def _doc_signal_item_html(signal: Mapping[str, Any]) -> str:
    bits: list[str] = []
    path = _safe_text(signal.get("path"))
    change = _safe_text(signal.get("change_label") or signal.get("change"))
    terms = _unique_values(signal.get("terms") or [])
    if path:
        bits.append(f"<code>{_doc_signal_esc(path)}</code>")
    if change:
        bits.append(f'<span class="monitor-change-kind">{esc(change)}</span>')
    if terms:
        bits.append(
            '<span class="monitor-change-reason">命中：'
            f"{_doc_signal_esc('、'.join(terms))}</span>"
        )
    matched = signal.get("matched_lines")
    matched = matched if isinstance(matched, (list, tuple)) else []
    lines_html = ""
    line_items = [
        _doc_signal_line_html(line)
        for line in matched[:DOC_SIGNAL_LINE_LIMIT]
        if isinstance(line, Mapping)
    ]
    line_items = [item for item in line_items if item]
    if line_items:
        if len(matched) > DOC_SIGNAL_LINE_LIMIT:
            line_items.append(
                f'<li class="monitor-change-more">… 另有 {len(matched) - DOC_SIGNAL_LINE_LIMIT} '
                "行命中，完整记录见 monitor 运行结果。</li>"
            )
        lines_html = (
            '<ul class="monitor-change-list doc-signal-lines">'
            f'{"".join(line_items)}</ul>'
        )
    note = _safe_text(signal.get("note")).strip()
    note_html = (
        f'<div class="monitor-block-facts doc-signal-note">{_doc_signal_esc(note)}</div>'
        if note
        else ""
    )
    return f"<li>{' '.join(bits)}{lines_html}{note_html}</li>"


def _documentation_signals_html(signals: Any) -> str:
    """Render unmapped-docs risk signals separately from evidence conflicts."""
    entries = (
        [item for item in signals if isinstance(item, Mapping)]
        if isinstance(signals, (list, tuple))
        else []
    )
    if not entries:
        return ""
    high = [
        item for item in entries if _safe_text(item.get("severity")).strip().lower() == "high"
    ]
    medium = [
        item
        for item in entries
        if _safe_text(item.get("severity")).strip().lower() != "high"
    ]
    groups: list[str] = []
    for label, group in (("高风险", high), ("中风险", medium)):
        if not group:
            continue
        shown = group[:DOC_SIGNAL_DISPLAY_LIMIT]
        items = "".join(_doc_signal_item_html(item) for item in shown)
        if len(group) > DOC_SIGNAL_DISPLAY_LIMIT:
            items += (
                f'<li class="monitor-change-more">… 共 {len(group)} 项，'
                "完整记录见 monitor 运行结果。</li>"
            )
        groups.append(
            f'<div class="monitor-change-group"><h5>{label} '
            f'<span class="count">{len(group)}</span></h5>'
            f'<ul class="monitor-change-list">{"".join(items)}</ul></div>'
        )
    summary = f"高风险 {len(high)} 项 · 中风险 {len(medium)} 项"
    return (
        '<div class="monitor-block monitor-doc-signals" id="documentation-signals" '
        'data-documentation-signals="true" data-monitor-docs="true">'
        '<div class="monitor-block-head"><h4>未映射文档 — 语义审阅未更新'
        '<span class="micro">unmapped docs — semantic review not updated</span></h4>'
        f'<span class="micro">{summary}</span></div>'
        '<ul class="monitor-block-lines">'
        "<li>以下只列出被忽略的未映射文档中新增或修改行的关键词线索；"
        "本次未调用模型，也未重新审计，命中不代表相关语义结论成立，请人工核对原文；"
        "如确属实质性修改，可使用 strict/full 重新审计。</li>"
        "<li>这些线索与证据冲突、L3 数值核验结果分开呈现，不计入证据核验结论，"
        "也不构成 Roundweft 的研究判断。</li>"
        "</ul>"
        f'{"".join(groups)}</div>'
    )


def _format_bytes(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    try:
        number = int(value)
    except (TypeError, ValueError):
        return _safe_text(value)
    if number >= 1024 * 1024:
        return f"{number / (1024 * 1024):.2f} MiB"
    if number >= 1024:
        return f"{number / 1024:.1f} KiB"
    return f"{number} B"


def _monitor_blocks_html(
    monitor: Mapping[str, Any],
    round_ids: set[str],
    claim_ids: set[str],
) -> str:
    impact = monitor.get("change_impact")
    impact = impact if isinstance(impact, Mapping) else {}
    material = monitor.get("material_scope")
    material = material if isinstance(material, Mapping) else {}
    storage = monitor.get("storage")
    storage = storage if isinstance(storage, Mapping) else {}
    documentation_html = _documentation_signals_html(
        impact.get("documentation_signals")
    )
    blocks: list[str] = []

    if impact.get("available"):
        lines = "".join(
            f"<li>{esc(_safe_text(line))}</li>"
            for line in impact.get("lines") or []
            if _safe_text(line)
        )
        lines_html = (
            f'<ul class="monitor-block-lines">{lines}</ul>' if lines else ""
        )
        fact_bits: list[str] = []
        model_called = impact.get("model_called")
        if model_called is True:
            fact_bits.append("本次调用了模型")
        elif model_called is False:
            fact_bits.append("本次未调用模型")
        else:
            fact_bits.append("模型调用情况未记录")
        reason = _safe_text(impact.get("model_call_reason"))
        if reason:
            fact_bits.append(f"说明：{esc(reason)}")
        facts_html = (
            '<p class="monitor-block-facts">'
            + " · ".join(fact_bits)
            + "</p>"
            if fact_bits
            else ""
        )
        links: list[str] = []
        affected = _unique_values(impact.get("affected_claim_ids") or [])
        if affected:
            links.append(
                '<span class="monitor-link-group"><span>受影响主张</span>'
                + _link_sequence(affected, "claim", claim_ids, limit=8)
                + "</span>"
            )
        reused = _unique_values(impact.get("reused_round_ids") or [])
        if reused:
            links.append(
                '<span class="monitor-link-group"><span>复用轮次</span>'
                + _link_sequence(reused, "round", round_ids, limit=8)
                + "</span>"
            )
        reaudited = _unique_values(impact.get("reaudited_round_ids") or [])
        if reaudited:
            links.append(
                '<span class="monitor-link-group"><span>重新审计轮次</span>'
                + _link_sequence(reaudited, "round", round_ids, limit=8)
                + "</span>"
            )
        links_html = (
            f'<div class="monitor-block-links">{"".join(links)}</div>'
            if links
            else ""
        )
        ignored = impact.get("ignored_changes") or []
        relevant = impact.get("relevant_changes") or []
        change_details = ""
        if ignored or relevant:
            parts = []
            if relevant:
                parts.append(
                    '<div class="monitor-change-group"><h5>相关变更 '
                    f'<span class="count">{len(relevant)}</span></h5>'
                    f"{_monitor_change_entries_html(relevant)}</div>"
                )
            if ignored:
                parts.append(
                    '<div class="monitor-change-group"><h5>忽略的变更 '
                    f'<span class="count">{len(ignored)}</span></h5>'
                    f"{_monitor_change_entries_html(ignored)}</div>"
                )
            change_details = (
                '<details class="monitor-change-details">'
                f"<summary>查看变更分类（相关 {len(relevant)} 项 · 忽略 {len(ignored)} 项）</summary>"
                f'{"".join(parts)}</details>'
            )
        blocks.append(
            '<div class="monitor-block monitor-impact" data-monitor-impact="true">'
            '<div class="monitor-block-head"><h4>监测变化'
            '<span class="micro">Change impact</span></h4>'
            '<span class="micro">本次监测对变化的处理</span></div>'
            f"{lines_html}{facts_html}{links_html}{change_details}</div>"
        )

    if documentation_html:
        blocks.append(documentation_html)

    if material.get("available") or storage.get("available"):
        lines = "".join(
            f"<li>{esc(_safe_text(line))}</li>"
            for line in (material.get("lines") or [])
            if _safe_text(line)
        )
        lines_html = (
            f'<ul class="monitor-block-lines">{lines}</ul>' if lines else ""
        )
        categories = material.get("indexed_by_category") or []
        cats_html = ""
        if categories:
            chips = "".join(
                '<span class="monitor-chip">'
                f"{esc(_safe_text(item.get('category')))}"
                f" <strong>{esc(_safe_text(item.get('count')) if item.get('count') is not None else '未记录')}</strong>"
                + (
                    f" <small>{esc(_format_bytes(item.get('bytes')))}</small>"
                    if item.get("bytes") is not None
                    else ""
                )
                + "</span>"
                for item in categories[:6]
            )
            more = (
                f'<span class="micro">共 {len(categories)} 类</span>'
                if len(categories) > 6
                else ""
            )
            cats_html = (
                '<p class="monitor-cats"><span class="monitor-cats-label">仅索引类别</span>'
                f"{chips}{more}</p>"
            )
        preview = material.get("indexed_preview") or []
        preview_html = ""
        if preview:
            rows = "".join(
                "<li>"
                f"<code>{esc(_safe_text(item.get('path')))}</code>"
                + (
                    f' <span class="monitor-change-kind">{esc(_safe_text(item.get("category")))}</span>'
                    if _safe_text(item.get("category"))
                    else ""
                )
                + (
                    f" <span>{esc(_format_bytes(item.get('size')))}</span>"
                    if item.get("size") is not None
                    else ""
                )
                + (
                    f' <span class="monitor-change-reason">{esc(_safe_text(item.get("reason")))}</span>'
                    if _safe_text(item.get("reason"))
                    else ""
                )
                + "</li>"
                for item in preview[:12]
            )
            preview_html = (
                '<details class="monitor-change-details monitor-preview">'
                f"<summary>仅索引样例 {len(preview)} 项（完整列表见 snapshot/pack.json）</summary>"
                f'<ul class="monitor-change-list">{rows}</ul></details>'
            )
        storage_lines = "".join(
            f"<li>{esc(_safe_text(line))}</li>"
            for line in (storage.get("lines") or [])
            if _safe_text(line)
        )
        storage_html = (
            f'<ul class="monitor-block-lines monitor-storage-lines">{storage_lines}</ul>'
            if storage_lines
            else ""
        )
        blocks.append(
            '<div class="monitor-block monitor-scope" data-monitor-scope="true">'
            '<div class="monitor-block-head"><h4>材料范围与索引'
            '<span class="micro">Material scope</span></h4>'
            '<span class="micro">仅索引文件不进入快照与核验</span></div>'
            f"{lines_html}{cats_html}{preview_html}{storage_html}</div>"
        )
    if not blocks:
        return ""
    return (
        '<div class="monitor-blocks" aria-label="监测变化与材料范围">'
        f'{"".join(blocks)}</div>'
    )


def _research_overview_html(
    data: Mapping[str, Any], insights: Mapping[str, Any]
) -> str:
    overview = insights["overview"]
    stats = insights["stats"]
    monitor = insights["monitor"]
    recent = insights["recent_rounds"]
    side_branch_count = len(insights["direction"].get("side_branches") or [])
    narrative = insights.get("narrative") or {}
    round_ids = _round_id_set(data)
    claim_ids = _claim_id_set(data)

    paragraphs = "".join(
        f"<p>{esc(text)}</p>" for text in overview.get("paragraphs", [])
    )
    narrative_html = _narrative_html(narrative, round_ids, claim_ids)
    if monitor.get("available"):
        badge = monitor.get("run_label") or "监测信息"
        meta_bits: list[str] = []
        if monitor.get("generated_at"):
            meta_bits.append(esc(monitor["generated_at"]))
        if monitor.get("run_id"):
            meta_bits.append(f"run {esc(monitor['run_id'])}")
        if monitor.get("run_index") is not None:
            meta_bits.append(f"第 {esc(monitor['run_index'])} 次")
        meta_html = (
            f'<span class="micro">{" · ".join(meta_bits)}</span>'
            if meta_bits
            else ""
        )
        lines = "".join(
            f"<li>{esc(line)}</li>" for line in monitor.get("summary", [])
        )
        monitor_html = (
            '<div class="monitor-strip" role="note" aria-label="监测运行信息">'
            '<div class="monitor-strip-head">'
            f'<span class="monitor-badge">{esc(badge)}</span>{meta_html}'
            "</div>"
            f'<ul class="monitor-lines">{lines}</ul>'
            "</div>"
        )
    else:
        monitor_html = (
            f'<p class="monitor-empty">{esc(monitor.get("note") or "未提供监测运行信息。")}</p>'
        )

    correction_detail = (
        f"最近 {stats['recent_window']} 轮中 {stats['recent_corrections']} 轮"
        if stats["rounds"]
        else "尚无已审计轮次"
    )
    cards = [
        (
            "已审计轮次",
            stats["rounds"],
            f"最近 {stats['recent_window']} 轮中拓展 {stats['recent_expansions']} 轮"
            if stats["rounds"]
            else "尚无已审计轮次",
            "",
        ),
        (
            "线程",
            stats["threads"],
            f"有参与但零主张变化的线程 {side_branch_count} 个",
            "",
        ),
        (
            "主张",
            stats["claims"],
            f"{stats['claim_changes']} 次状态变化"
            + (
                f" · {stats['claims_without_state']} 条无状态记录"
                if stats["claims_without_state"]
                else ""
            ),
            "",
        ),
        ("修正轮次", stats["corrections"], correction_detail, ""),
        (
            "证据不足主张",
            stats["insufficient_claims"],
            f"有争议 {stats['contested_claims']} · 混合 {stats['mixed_claims']}",
            "is-warn"
            if (stats["insufficient_claims"] or stats["contested_claims"])
            else "",
        ),
        (
            "近 5 轮拓展",
            stats["recent_expansions"],
            f"全部轮次拓展 {stats['expansions']} 轮",
            "",
        ),
    ]
    cards_html = "".join(_stat_card_html(*card) for card in cards)

    items = recent.get("items") or []
    if items:
        recent_lis = []
        for item in items:
            tone = item.get("primary_tone") or ""
            tone_class = f" tone-{esc(tone)}" if tone else ""
            effect_en = (
                f' <small>{esc(item["primary_label_en"])}</small>'
                if item.get("primary_label_en")
                else ""
            )
            summary = item.get("summary") or ""
            summary_html = (
                f'<span class="recent-summary">{esc(summary)}</span>'
                if summary
                else ""
            )
            recent_lis.append(
                f'<li class="recent-item{tone_class}">'
                f'<a class="recent-id" href="#round-{esc(item["round_id"])}">'
                f'{esc(item["round_id"])}</a>'
                '<span class="recent-main">'
                f'<span class="recent-title">{esc(item["title"])}</span>'
                f"{summary_html}</span>"
                f'<span class="recent-effect">{esc(item["primary_label"])}{effect_en}</span>'
                f'<span class="recent-claims">{esc(item["claim_summary"])}</span>'
                "</li>"
            )
        recent_html = (
            '<div class="recent-rounds">'
            f'<div class="recent-head"><h4>最近 {len(items)} 轮</h4>'
            '<span class="micro">按轮次顺序 · 旧→新</span></div>'
            f'<ol class="recent-list">{"".join(recent_lis)}</ol>'
            "</div>"
        )
    else:
        recent_html = (
            '<div class="recent-rounds">'
            '<div class="recent-head"><h4>最近轮次</h4></div>'
            '<p class="empty-state recent-empty">尚无已审计轮次。</p></div>'
        )

    return (
        '<section class="panel home-overview" id="research-overview" '
        'aria-labelledby="research-overview-title">'
        '<div class="panel-head home-head">'
        '<div><span class="home-kicker">01 / Abstract</span>'
        '<h3 id="research-overview-title">研究概况</h3></div>'
        f'<span class="home-headline">{esc(overview.get("headline", ""))}</span>'
        "</div>"
        f"{narrative_html}"
        '<div class="overview-copy">'
        '<span class="overview-copy-label">记录计数与核验摘要 / Record ledger</span>'
        f"{paragraphs}</div>"
        f"{monitor_html}"
        f"{_monitor_blocks_html(monitor, round_ids, claim_ids)}"
        '<div class="stat-grid" role="list" aria-label="关键计数">'
        f"{cards_html}</div>"
        f"{recent_html}"
        "</section>"
    )


def _verification_summary_html(status: Mapping[str, Any]) -> str:
    state = status["status"]
    coverage = status["l3_coverage"]
    l2 = status["l2"]
    covered = coverage["covered_rounds"]
    total = coverage["total_rounds"]
    percent = coverage["percent"]
    if state == "not_run":
        if status["declared_groups"]:
            declared = (
                f"审计记录声明了 {status['declared_groups']} 组 / "
                f"{status['declared_assertions']} 条 L3 数值断言，按声明覆盖 "
                f"{covered}/{total} 轮（{percent:.1f}%），但尚未执行。"
            )
        else:
            declared = f"审计记录未声明 L3 数值断言（0/{total} 轮覆盖）。"
        return (
            "未运行证据核验：报告无法确认引用证据是否仍与当前文件一致。"
            + declared
            + "请运行 <code>monitor</code> 生成带核验的报告，或使用 "
            "<code>render --project-root &lt;项目根目录&gt;</code> 运行证据核验后重新生成。"
        )
    if state == "verified":
        return (
            f"L2 定位 {l2['verified']}/{l2['total']} 全部精确通过；L3 已声明 "
            f"{status['l3']['groups']} 组 / {status['l3']['assertions']} 条数值断言全部通过，"
            f"覆盖 {covered}/{total} 轮（{percent:.1f}%）。"
            "核验只说明引用位置与显式数值断言匹配，不代表研究判断或标签为真。"
        )
    if state == "failed":
        counts = status["failure_counts"]
        bits = []
        if status["failed_groups"]:
            bits.append(f"L3 数值断言 {status['failed_groups']} 组未通过")
        if counts["l2_failed"]:
            bits.append(f"L2 定位失败 {counts['l2_failed']} 个")
        if counts["evidence_file_errors"]:
            bits.append(f"证据文件错误 {counts['evidence_file_errors']} 个")
        if counts["value_errors"]:
            bits.append(f"值检查错误 {counts['value_errors']} 个")
        if counts["integrity_errors"]:
            bits.append(f"核验报告异常 {counts['integrity_errors']} 个")
        l2_bits = (
            f"L2 定位 {l2['verified']}/{l2['total']} 精确通过"
            if l2.get("available")
            else "L2 定位未生成"
        )
        return (
            f"证据核验未通过：共 {counts['total']} 个硬失败项（{'、'.join(bits)}）。"
            f"{l2_bits}；L3 覆盖 {covered}/{total} 轮（{percent:.1f}%）。"
            "失败项、断言预期值与实际值、原因及对应轮次见下方列表。"
            "这不等于研究判断为假，但记录引用的证据或数值与当前文件不一致，需核对。"
        )
    parts: list[str] = []
    if not total:
        parts.append("审计记录尚无已审计轮次，L3 数值断言没有可覆盖的轮次。")
    if l2.get("available"):
        l2_text = f"L2 定位 {l2['verified']}/{l2['total']} 精确通过"
        if l2["non_verified"]:
            l2_text += (
                f"，{len(l2['non_verified'])} 个未精确核验"
                f"（整文件 {l2['whole_file']}、部分 {l2['partial']}、"
                f"无法解析 {l2['unparsed']}、失败 {l2['failed']}）"
            )
        parts.append(l2_text + "。")
    else:
        parts.append(f"L2 定位未生成（审计记录声明了 {l2['declared']} 个证据引用）。")
    if status["l3"]["groups"]:
        parts.append(
            f"L3 已执行 {status['l3']['groups']} 组 / {status['l3']['assertions']} 条数值断言，"
            f"其中 {status['approved_assertions']} 条通过；覆盖 {covered}/{total} 轮"
            f"（{percent:.1f}%）。"
        )
    else:
        parts.append(
            f"L3 数值断言 0 组，覆盖 {covered}/{total} 轮（{percent:.1f}%）——"
            "尚未核验任何数值断言。"
        )
    if status["needs_reaudit"]:
        parts.append("证据基线或核验结果已过期，需重新审计。")
    parts.append("因此只视为部分核验通过，不表示全部通过。")
    return "".join(parts)


def _round_evidence_notice_html(status: Mapping[str, Any]) -> str:
    """Show when a round's historical evidence is unavailable or a fallback."""
    raw = status.get("round_evidence")
    rounds = raw.get("rounds") if isinstance(raw, Mapping) else None
    rounds = rounds if isinstance(rounds, Mapping) else {}
    unavailable = [
        _safe_text(item)
        for item in status.get("historical_unavailable_round_ids") or []
    ]
    fallback = [
        _safe_text(item)
        for item in status.get("current_snapshot_fallback_round_ids") or []
    ]
    parts: list[str] = []
    if unavailable:
        items = []
        for round_id in unavailable:
            entry = rounds.get(round_id)
            reason = (
                _safe_text(entry.get("reason"))
                if isinstance(entry, Mapping)
                else ""
            )
            items.append(
                f"<li>第 {esc(round_id)} 轮："
                f"{esc(reason or '历史证据不可用')}</li>"
            )
        parts.append(
            '<div class="verification-alert is-failed" role="alert" '
            'data-round-evidence="historical_unavailable">'
            "<h4>历史证据不可用 / Historical evidence unavailable</h4><ul>"
            + "".join(items)
            + "<li>这些轮次未用当前快照替代历史核验；相关的 L3 数值断言"
            "标记为不可核验（unsupported），不能视为已验证或已证伪。</li></ul></div>"
        )
    if fallback:
        ids = "、".join(esc(item) for item in fallback)
        parts.append(
            '<div class="verification-alert is-reaudit" role="status" '
            'data-round-evidence="current_snapshot_fallback">'
            "<h4>无绑定的历史版本 / No historical version bound</h4><ul>"
            f"<li>第 {ids} 轮没有 Git 绑定的历史版本；L2/L3 以当前快照为"
            "显式回退范围核验，这些结果不代表当时的历史状态。</li></ul></div>"
        )
    return "".join(parts)


def _verify_cards_html(
    status: Mapping[str, Any], check_only_stale: bool = False
) -> str:
    state = status["status"]
    l2 = status["l2"]
    coverage = status["l3_coverage"]
    drift = status.get("drift")
    total_rounds = status["round_count"]
    unverified = status["unverified_rounds"]

    # 1. Passed numeric assertions
    if state == "not_run":
        pass_value: Any = "—"
        pass_detail = "未运行核验"
        pass_class = "is-muted"
    else:
        pass_value = status["approved_assertions"]
        if l2.get("available"):
            pass_detail = (
                f"{status['approved_groups']} 组 L3 通过 · "
                f"L2 定位 {l2['verified']}/{l2['total']}"
            )
        else:
            pass_detail = f"{status['approved_groups']} 组 L3 通过 · L2 定位未生成"
        pass_class = "is-pass" if status["approved_assertions"] else ""

    # 2. Hard failures
    if state == "not_run":
        fail_value: Any = "—"
        fail_detail = "未运行核验"
        fail_class = "is-muted"
    else:
        counts = status["failure_counts"]
        fail_value = counts["total"]
        if counts["total"] == 0:
            fail_detail = "未发现硬失败项"
            fail_class = "is-pass"
        else:
            bits = []
            if status["failed_groups"]:
                group_bit = f"L3 组 {status['failed_groups']}"
                if status["failed_assertions"] != status["failed_groups"]:
                    group_bit += f" / 断言 {status['failed_assertions']}"
                bits.append(group_bit)
            if counts["l2_failed"]:
                bits.append(f"L2 定位 {counts['l2_failed']}")
            if counts["evidence_file_errors"]:
                bits.append(f"文件错误 {counts['evidence_file_errors']}")
            other = counts["value_errors"] + counts["integrity_errors"]
            if other:
                bits.append(f"其他 {other}")
            fail_detail = " · ".join(bits)
            fail_class = "is-fail"

    # 3. Rounds not yet verified (no L3 coverage; all rounds when not run)
    unverified_count = len(unverified)
    if total_rounds == 0:
        unv_value: Any = "0"
        unv_detail = "尚无已审计轮次"
        unv_class = "is-muted"
    elif state == "not_run":
        unv_value = unverified_count
        unv_detail = (
            f"未运行核验；声明 L3 覆盖 "
            f"{coverage['covered_rounds']}/{coverage['total_rounds']} 轮"
        )
        unv_class = "is-warn"
    else:
        unv_value = unverified_count
        if unverified_count:
            unv_detail = "无 L3 覆盖的轮次"
            unv_class = "is-warn"
        else:
            unv_detail = "每个轮次至少有 1 组 L3 检查"
            unv_class = "is-pass"

    # 4. Needs re-audit
    if status["needs_reaudit"]:
        reaudit_value: Any = "是"
        bits = []
        if isinstance(drift, Mapping) and drift.get("needs_reaudit"):
            if check_only_stale or drift.get("check_only_stale"):
                bits.append("check-only 快照不一致")
            elif (
                drift.get("changed_files")
                or drift.get("removed_files")
                or drift.get("affected_round_ids")
            ):
                bits.append("证据基线已变化")
            else:
                bits.append("监测记录要求重新审计")
        if status.get("stale"):
            bits.append("核验结果与审计不一致")
        reaudit_detail = " · ".join(bits) or "需重新审计"
        reaudit_class = "is-urgent"
    elif state == "not_run":
        reaudit_value = "—"
        reaudit_detail = "未运行核验，未比较快照"
        reaudit_class = "is-muted"
    elif drift is None:
        reaudit_value = "否"
        reaudit_detail = "未提供上次快照，未做漂移比较"
        reaudit_class = "is-pass"
    elif drift.get("status") == "unchanged":
        reaudit_value = "否"
        reaudit_detail = "与上次快照一致"
        reaudit_class = "is-pass"
    else:
        reaudit_value = "—"
        reaudit_detail = "快照比较状态未知"
        reaudit_class = "is-muted"

    cards = [
        ("已通过数值断言", pass_value, pass_detail, pass_class),
        ("核验失败", fail_value, fail_detail, fail_class),
        ("尚未核验", unv_value, unv_detail, unv_class),
        ("需重新审计", reaudit_value, reaudit_detail, reaudit_class),
    ]
    return "".join(
        f'<div class="verify-card {tone}">'
        f'<span class="verify-label">{esc(label)}</span>'
        f'<strong class="verify-value">{esc(_display_scalar(value))}</strong>'
        f'<span class="verify-detail">{esc(detail)}</span>'
        "</div>"
        for label, value, detail, tone in cards
    )


def _drift_alert_html(
    drift: Mapping[str, Any],
    round_ids: set[str],
    check_only_stale: bool = False,
) -> str:
    bits: list[str] = []
    if check_only_stale or drift.get("check_only_stale"):
        bits.append(
            "仅检查（check-only）快照与当前证据不一致：上次核验后证据文件已变化"
        )
    elif (
        drift.get("changed_files")
        or drift.get("removed_files")
        or drift.get("affected_round_ids")
    ):
        bits.append("证据基线自上次监测快照以来已变化")
    else:
        bits.append("监测记录将证据基线标记为 changed")
    changed_files = list(drift.get("changed_files") or [])
    if changed_files:
        shown = "、".join(f"<code>{esc(path)}</code>" for path in changed_files[:8])
        if len(changed_files) > 8:
            shown += f" 等（共 {len(changed_files)} 个）"
        bits.append(f"变更文件 {len(changed_files)} 个：{shown}")
    removed_files = list(drift.get("removed_files") or [])
    if removed_files:
        shown = "、".join(f"<code>{esc(path)}</code>" for path in removed_files[:8])
        if len(removed_files) > 8:
            shown += f" 等（共 {len(removed_files)} 个）"
        bits.append(f"移除文件 {len(removed_files)} 个：{shown}")
    affected = list(drift.get("affected_round_ids") or [])
    if affected:
        links = " ".join(
            _round_link_html(round_id, round_ids) for round_id in affected[:10]
        )
        if len(affected) > 10:
            links += f" 等（共 {len(affected)} 轮）"
        bits.append("受影响既有轮次：" + links)
    if drift.get("reason"):
        bits.append(f"说明：{esc(drift['reason'])}")
    return "；".join(bits) + "。"


def _verification_failures_html(
    status: Mapping[str, Any], round_ids: set[str]
) -> str:
    failures = status.get("failures") or []
    if not failures:
        return ""
    l3_groups = [item for item in failures if item.get("kind") == "l3_group"]
    l2_failed = [item for item in failures if item.get("kind") == "l2_locator"]
    evidence_errors = [
        item for item in failures if item.get("kind") == "evidence_file_error"
    ]
    other = [
        item
        for item in failures
        if item.get("kind")
        not in ("l3_group", "l2_locator", "evidence_file_error")
    ]
    items: list[str] = []
    exhibit = 0

    for failure in l3_groups:
        exhibit += 1
        group_status = _safe_text(failure.get("status")) or "failed"
        severity_class = "is-failed" if group_status == "failed" else "is-warning"
        group_label = L3_GROUP_STATUS_LABELS.get(group_status, group_status)
        round_id = _safe_text(failure.get("round_id"))
        round_html = _round_link_html(round_id, round_ids) or (
            '<span class="verify-round-link is-plain">未定位到轮次</span>'
        )
        statement = _safe_text(failure.get("statement"))
        statement_html = (
            f'<p class="verify-statement">{esc(statement)}</p>' if statement else ""
        )
        check_id = _safe_text(failure.get("check_id") or failure.get("id"))
        check_html = (
            f'<code class="verify-check-id">{esc(check_id)}</code>' if check_id else ""
        )
        assertions = (
            failure.get("failing_assertions")
            or failure.get("assertions")
            or []
        )
        assertion_lis: list[str] = []
        for assertion in assertions:
            if not isinstance(assertion, Mapping):
                continue
            assertion_status = _safe_text(assertion.get("status")) or group_status
            assertion_badge = L3_GROUP_STATUS_LABELS.get(
                assertion_status, assertion_status
            )
            assertion_class = (
                "is-failed" if assertion_status == "failed" else "is-warning"
            )
            field = assertion.get("field")
            field_html = (
                f'<span class="verify-field">字段 <code>{esc(field)}</code></span>'
                if field not in (None, "")
                else ""
            )
            op = assertion.get("op")
            assertion_lis.append(
                '<li class="verify-assertion">'
                '<div class="verify-assertion-head">'
                f'<code class="verify-path">{esc(_safe_text(assertion.get("path")))}</code>'
                f'<span class="locator">[{esc(_safe_text(assertion.get("locator")))}]</span>'
                f"{field_html}"
                f'<span class="verify-badge {assertion_class}">{esc(assertion_badge)}</span>'
                "</div>"
                '<dl class="verify-assertion-facts">'
                f'<div><dt>op</dt><dd>{esc(_display_scalar(op) if op not in (None, "") else "—")}</dd></div>'
                f'<div><dt>expected</dt><dd>{esc(_display_scalar(assertion.get("expected")))}</dd></div>'
                f'<div><dt>actual</dt><dd>{esc(_display_scalar(assertion.get("actual")))}</dd></div>'
                "</dl>"
                f'<p class="verify-reason">原因：{esc(_safe_text(assertion.get("reason")) or "未记录")}</p>'
                "</li>"
            )
        if assertion_lis:
            assertions_html = (
                f'<ul class="verify-assertions">{"".join(assertion_lis)}</ul>'
            )
        else:
            assertions_html = (
                '<p class="verify-reason">该组没有可用的断言结果。</p>'
            )
        items.append(
            f'<li class="verify-failure {severity_class}">'
            '<div class="verify-failure-head">'
            f'<span class="exhibit-no">Exhibit {exhibit:02d}</span>'
            f'{round_html}'
            f'<span class="verify-badge {severity_class}">L3 数值断言{esc(group_label)}</span>'
            f"{check_html}</div>"
            f"{statement_html}{assertions_html}</li>"
        )

    for failure in l2_failed:
        exhibit += 1
        round_id = _safe_text(failure.get("round_id"))
        round_html = _round_link_html(round_id, round_ids)
        source = (
            "主张变化" if failure.get("source") == "claim_change" else "轮次"
        )
        claim_id = _safe_text(failure.get("claim_id"))
        claim_bit = f"（主张 {esc(claim_id)}）" if claim_id else ""
        items.append(
            '<li class="verify-failure is-failed">'
            '<div class="verify-failure-head">'
            f'<span class="exhibit-no">Exhibit {exhibit:02d}</span>'
            f'{round_html}<span class="verify-badge is-failed">L2 定位失败</span>'
            f'<span class="verify-source">{esc(source)}引用{claim_bit}</span></div>'
            f'<p class="verify-ref-line"><code>{esc(_safe_text(failure.get("path")))}</code> '
            f'<span class="locator">[{esc(_safe_text(failure.get("locator")))}]</span></p>'
            f'<p class="verify-reason">原因：{esc(_safe_text(failure.get("reason")) or "未记录")}</p>'
            "</li>"
        )

    for failure in evidence_errors:
        exhibit += 1
        round_id = _safe_text(failure.get("round_id"))
        round_html = _round_link_html(round_id, round_ids)
        items.append(
            '<li class="verify-failure is-failed">'
            '<div class="verify-failure-head">'
            f'<span class="exhibit-no">Exhibit {exhibit:02d}</span>'
            f'{round_html}<span class="verify-badge is-failed">证据文件错误</span></div>'
            f'<p class="verify-error-message">{esc(_safe_text(failure.get("message")))}</p>'
            "</li>"
        )

    for failure in other:
        exhibit += 1
        kind = failure.get("kind")
        badge = "值检查错误" if kind == "value_error" else "核验报告异常"
        items.append(
            '<li class="verify-failure is-failed">'
            '<div class="verify-failure-head">'
            f'<span class="exhibit-no">Exhibit {exhibit:02d}</span>'
            f'<span class="verify-badge is-failed">{esc(badge)}</span></div>'
            f'<p class="verify-error-message">{esc(_safe_text(failure.get("message")))}</p>'
            "</li>"
        )

    return (
        '<div class="verify-section verify-failures" id="verification-failures">'
        f'<h4>核验失败项 / Failures <span class="count">{len(failures)}</span></h4>'
        f'<ul class="verify-failure-list">{"".join(items)}</ul>'
        "</div>"
    )


def _verification_coarse_html(
    status: Mapping[str, Any], round_ids: set[str]
) -> str:
    l2 = status["l2"]
    if not l2.get("available"):
        return ""
    coarse = [
        entry
        for entry in l2.get("non_verified") or []
        if isinstance(entry, Mapping) and entry.get("status") != "failed"
    ]
    if not coarse:
        return ""
    items = []
    for index, entry in enumerate(coarse, 1):
        round_id = _safe_text(entry.get("round_id"))
        round_html = _round_link_html(round_id, round_ids)
        status_label = L2_LOCATOR_STATUS_LABELS.get(
            _safe_text(entry.get("status")), _safe_text(entry.get("status"))
        )
        items.append(
            '<li class="verify-failure is-coarse">'
            '<div class="verify-failure-head">'
            f'<span class="exhibit-no is-coarse">Locator {index:02d}</span>'
            f'{round_html}<span class="verify-badge is-coarse">{esc(status_label)}</span></div>'
            f'<p class="verify-ref-line"><code>{esc(_safe_text(entry.get("path")))}</code> '
            f'<span class="locator">[{esc(_safe_text(entry.get("locator")))}]</span></p>'
            f'<p class="verify-reason">原因：{esc(_safe_text(entry.get("reason")) or "未记录")}</p>'
            "</li>"
        )
    return (
        '<div class="verify-section verify-coarse" id="verification-incomplete">'
        f'<h4>未精确核验的引用 / Incomplete locators <span class="count">{len(coarse)}</span></h4>'
        '<p class="verify-l2-line">整文件、部分或无法解析的定位不计为通过；'
        "请补齐更精确的定位后重新核验。</p>"
        f'<ul class="verify-failure-list">{"".join(items)}</ul>'
        "</div>"
    )


def _verification_meta_html(
    verification: Any,
    monitor_info: Any,
    status: Mapping[str, Any],
    check_only_stale: bool = False,
) -> str:
    monitor = monitor_info if isinstance(monitor_info, Mapping) else {}
    snapshot = (
        monitor.get("snapshot")
        if isinstance(monitor.get("snapshot"), Mapping)
        else None
    )
    if snapshot is None and isinstance(verification, Mapping):
        raw_snapshot = verification.get("snapshot")
        if isinstance(raw_snapshot, Mapping):
            snapshot = raw_snapshot
    bits: list[str] = []
    if snapshot:
        fingerprint = snapshot.get("fingerprint")
        short = (
            fingerprint[:12]
            if isinstance(fingerprint, str) and fingerprint
            else _safe_text(snapshot.get("case_id"))
        )
        file_count = snapshot.get("file_count")
        created_at = snapshot.get("created_at") or snapshot.get("generated_at")
        snapshot_bits = []
        if short:
            snapshot_bits.append(f"快照 <code>{esc(short)}</code>")
        if isinstance(file_count, int) and not isinstance(file_count, bool):
            snapshot_bits.append(f"{file_count} 个文件")
        if created_at:
            snapshot_bits.append(esc(created_at))
        if snapshot_bits:
            bits.append(" ".join(snapshot_bits))
    elif status["l2"].get("manifest_fingerprint"):
        bits.append(
            f"引用文件指纹 <code>{esc(status['l2']['manifest_fingerprint'][:12])}</code> · "
            f"{esc(status['l2']['files'])} 个引用文件"
        )
    else:
        bits.append("未提供快照标识")
    checked_at = ""
    if isinstance(verification, Mapping) and isinstance(
        verification.get("checked_at"), str
    ):
        checked_at = verification["checked_at"]
    if checked_at:
        bits.append(f"核验时间 {esc(checked_at)}")
    drift = status.get("drift")
    if drift is None:
        drift_text = "未比较（未提供上次快照）"
    elif drift.get("needs_reaudit"):
        drift_text = "有变化，需重新审计" + (
            "（check-only 快照不一致）"
            if check_only_stale or drift.get("check_only_stale")
            else ""
        )
    elif drift.get("status") == "unchanged":
        drift_text = "与上次快照一致"
    else:
        drift_text = "比较状态未知"
    bits.append(f"漂移：{esc(drift_text)}")
    if status.get("stale"):
        bits.append("核验结果与当前审计记录不一致")
    if monitor.get("check_only") is True:
        bits.append("本次为 check-only 运行")
    elif monitor.get("reused_audit") is True:
        bits.append("本次复用既有审计记录")
    return (
        '<div class="verify-meta">'
        + "".join(f"<span>{bit}</span>" for bit in bits)
        + "</div>"
    )


def _verification_panel_html(
    verification: Any,
    monitor_info: Any,
    status: Mapping[str, Any],
    round_ids: set[str],
) -> str:
    state = status["status"]
    label = VERIFICATION_LABELS.get(state, state)
    coverage = status["l3_coverage"]
    l2 = status["l2"]
    covered = coverage["covered_rounds"]
    total = coverage["total_rounds"]
    percent = coverage["percent"]
    monitor = monitor_info if isinstance(monitor_info, Mapping) else {}
    drift = status.get("drift")
    check_only_stale = bool(
        isinstance(drift, Mapping)
        and drift.get("needs_reaudit")
        and (drift.get("check_only_stale") or monitor.get("check_only") is True)
    )

    parts: list[str] = [
        f'<section class="panel verification-panel is-{esc(state)}" id="verification" '
        f'data-verification-status="{esc(state)}" aria-labelledby="verification-title">',
        '<div class="panel-head verification-head">'
        '<div><span class="home-kicker">02 / Verification</span>'
        '<h3 id="verification-title">核验状态</h3></div>'
        f'<span class="verification-badge" data-verdict="{esc(state)}">'
        '<span class="verify-dot" aria-hidden="true"></span>'
        f'<span class="stamp-label">{esc(label)}</span>'
        f'<span class="stamp-en">{esc(VERIFICATION_EN_LABELS.get(state, state))}</span>'
        "</span></div>",
        '<div class="verification-status" role="status">'
        f'<strong class="verification-status-label">{esc(label)}</strong>'
        f'<p class="verification-status-line">{_verification_summary_html(status)}</p>'
        "</div>",
        _round_evidence_notice_html(status),
    ]

    if state == "failed":
        parts.append(
            '<div class="verification-alert is-failed" role="alert">'
            "<h4>证据核验未通过 / Evidence check failed</h4>"
            "<ul><li>下方列出所有硬失败项的轮次、断言说明、预期值、实际值与原因；"
            "请对照原始材料核对，不要仅凭报告标签判断研究结论。</li></ul></div>"
        )

    if status["needs_reaudit"]:
        reaudit_bits: list[str] = []
        if isinstance(drift, Mapping) and drift.get("needs_reaudit"):
            reaudit_bits.append(
                _drift_alert_html(drift, round_ids, check_only_stale)
            )
        if status.get("stale"):
            reasons = "；".join(
                esc(reason) for reason in status.get("stale_reasons") or []
            )
            reaudit_bits.append(
                "提供的核验结果与当前审计记录不一致，需重新运行核验："
                + (reasons or "核验内容与当前审计不一致")
                + "。"
            )
        parts.append(
            '<div class="verification-alert is-reaudit" role="alert" data-reaudit="true">'
            "<h4>需重新审计 / Re-audit needed</h4><ul>"
            + "".join(f"<li>{item}</li>" for item in reaudit_bits)
            + "</ul></div>"
        )

    parts.append(
        '<div class="verify-cards" role="group" aria-label="核验结果四类计数">'
        + _verify_cards_html(status, check_only_stale)
        + "</div>"
    )

    coverage_tag = (
        ' <span class="verify-coverage-tag">声明值，尚未执行</span>'
        if state == "not_run"
        else ""
    )
    if total:
        coverage_text = f"{covered}/{total} 轮 · {percent:.1f}%"
    else:
        coverage_text = "0/0 轮 · 尚无已审计轮次"
    if state == "not_run":
        coverage_note = "按审计记录声明的 value_checks 计算；核验尚未执行，不代表已通过。"
    elif total == 0:
        coverage_note = "尚无已审计轮次，L3 数值断言没有可覆盖的轮次。"
    else:
        uncovered = coverage.get("uncovered_round_ids") or []
        if uncovered:
            chips = "".join(
                f'<a class="round-chip" href="#round-{esc(round_id)}">{esc(round_id)}</a>'
                if round_id in round_ids
                else f'<span class="round-chip">{esc(round_id)}</span>'
                for round_id in uncovered
            )
            coverage_note = f"未覆盖轮次：{chips}"
        else:
            coverage_note = "每个已审计轮次至少有 1 组 L3 数值断言。"
    parts.append(
        '<div class="verify-coverage" role="group" aria-label="L3 数值覆盖">'
        '<div class="verify-coverage-head">'
        f"<strong>L3 数值覆盖</strong><span>{esc(coverage_text)}{coverage_tag}</span>"
        "</div>"
        f'<div class="verify-bar" aria-hidden="true"><span style="width: {percent:.1f}%"></span></div>'
        f'<p class="verify-coverage-note">{coverage_note}</p>'
        "</div>"
    )

    if state == "not_run":
        l2_text = (
            f"尚未核验（审计记录声明了 {l2['declared']} 个 evidence refs）。"
        )
    elif l2.get("available"):
        l2_text = (
            f"{l2['verified']}/{l2['total']} 精确通过；"
            f"整文件 {l2['whole_file']}、部分 {l2['partial']}、"
            f"无法解析 {l2['unparsed']}、失败 {l2['failed']}。"
        )
        if status["evidence_errors"]:
            l2_text += f"证据文件错误 {len(status['evidence_errors'])} 条。"
    else:
        l2_text = (
            f"未生成（审计记录声明了 {l2['declared']} 个 evidence refs；"
            "证据文件错误或核验未完成）。"
        )
    parts.append(
        '<p class="verify-l2-line">'
        f"<strong>L2 定位：</strong>{esc(l2_text)} "
        "L2 只证明文件与定位存在，不代表数值或结论正确。</p>"
    )

    parts.append(_verification_failures_html(status, round_ids))
    parts.append(_verification_coarse_html(status, round_ids))
    parts.append(
        _verification_meta_html(verification, monitor_info, status, check_only_stale)
    )
    parts.append("</section>")
    return "".join(parts)


def _attention_links_html(
    item: Mapping[str, Any],
    round_ids: set[str],
    claim_ids: set[str],
) -> str:
    links: list[str] = []
    ids: list[str] = []
    if item.get("round_id"):
        ids.append(_safe_text(item["round_id"]))
    for round_id in item.get("round_ids") or []:
        text = _safe_text(round_id)
        if text and text not in ids:
            ids.append(text)
    valid_ids = [round_id for round_id in ids if round_id in round_ids]
    for round_id in valid_ids[:8]:
        links.append(
            f'<a href="#round-{esc(round_id)}">第 {esc(round_id)} 轮</a>'
        )
    if len(valid_ids) > 8:
        links.append(f"<span>等 {len(valid_ids)} 轮</span>")
    claim_id = _safe_text(item.get("claim_id"))
    if claim_id and claim_id in claim_ids:
        links.append(
            f'<a href="#claim-{esc(claim_id)}">主张 {esc(claim_id)}</a>'
        )
    if item.get("category") in ("coverage_gap", "reaudit"):
        links.append('<a href="#verification">核验状态</a>')
    if item.get("kind") == "unmapped_documentation_risk":
        links.append('<a href="#documentation-signals">未映射文档</a>')
    elif item.get("category") == "monitoring":
        links.append('<a href="#research-overview">监测信息</a>')
    if item.get("kind") in (
        "l3_failed",
        "l3_ambiguous",
        "l3_unsupported",
        "l2_failed",
        "evidence_file_error",
        "value_error",
        "verification_integrity",
    ):
        links.append('<a href="#verification-failures">失败详情</a>')
    if not links:
        return ""
    return f'<div class="attention-links">{"".join(links)}</div>'


def _attention_panel_html(
    data: Mapping[str, Any], insights: Mapping[str, Any]
) -> str:
    round_ids = _round_id_set(data)
    claim_ids = _claim_id_set(data)
    items = insights.get("attention") or []
    counts = insights.get("attention_counts") or {}
    total = counts.get("total", len(items))
    if items:
        lis = []
        for index, item in enumerate(items, 1):
            severity = _safe_text(item.get("severity")) or "info"
            category = _safe_text(item.get("category"))
            category_label = ATTENTION_CATEGORY_LABELS.get(
                category, category or "提示"
            )
            severity_label = ATTENTION_SEVERITY_LABELS.get(severity, severity)
            links = _attention_links_html(item, round_ids, claim_ids)
            lis.append(
                f'<li class="attention-item severity-{esc(severity)} '
                f'category-{esc(category)}">'
                '<div class="attention-side">'
                f'<span class="attention-index" aria-hidden="true">{index:02d}</span>'
                f'<span class="attention-badge">{esc(category_label)}</span>'
                f'<span class="attention-severity">{esc(severity_label)}</span>'
                "</div>"
                '<div class="attention-main">'
                f'<p class="attention-text">{esc(_safe_text(item.get("text")))}</p>'
                f"{links}</div></li>"
            )
        body = f'<ol class="attention-list">{"".join(lis)}</ol>'
    else:
        body = (
            '<p class="empty-state attention-empty">'
            + esc(
                insights.get("attention_empty")
                or (
                    "当前没有从结构化记录中识别出的证据冲突、需重新审计事项、"
                    "主张不确定性、核验覆盖缺口或监测/范围不确定性。"
                )
            )
            + "</p>"
        )
    hidden = counts.get("hidden", 0)
    more = ""
    if hidden:
        more = (
            f'<p class="attention-more">另有 {hidden} 条较低严重度事项（共 {total} 条）；'
            "其余失败项已完整列于核验状态，主张状态见核心主张，演化与方向线索见研究演化面板。</p>"
        )
    return (
        '<section class="panel home-attention" id="attention" '
        'aria-labelledby="attention-title">'
        '<div class="panel-head"><div><span class="home-kicker">04 / Attention</span>'
        '<h3 id="attention-title">需要关注</h3></div>'
        f'<span class="panel-kicker">按核对严重度排列 · 共 {total} 条</span></div>'
        '<p class="attention-scope-note">仅列出证据冲突、需重新审计、主张不确定性、'
        "核验覆盖缺口与监测/范围不确定性；不包含方向、停滞或新主张线索，"
        "也不替代研究者对研究方向的判断。</p>"
        f"{body}{more}</section>"
    )


def _direction_row_html(
    row: Mapping[str, Any],
    round_ids: set[str],
    claim_ids: set[str],
    *,
    kind: str,
) -> str:
    claim_links = _link_sequence(
        _unique_values(row.get("claim_ids") or []), "claim", claim_ids
    )
    if kind == "main":
        round_links = _link_sequence(
            _unique_values(row.get("change_round_ids") or []), "round", round_ids
        )
        meta = (
            f"{row.get('claim_change_count', 0)} 次主张变化 · "
            f"参与 {row.get('rounds_involved_count', 0)} 轮"
        )
        round_label = "变化轮次"
    else:
        round_links = _link_sequence(
            _unique_values(row.get("rounds_involved") or []), "round", round_ids
        )
        meta = (
            f"参与 {row.get('rounds_involved_count', 0)} 轮 · "
            f"{row.get('claim_count', 0)} 条主张 · 0 次主张变化"
        )
        round_label = "参与轮次"
    links_html = ""
    if claim_links or round_links:
        link_bits = []
        if claim_links:
            link_bits.append(f"<span>主张：{claim_links}</span>")
        if round_links:
            link_bits.append(f"<span>{round_label}：{round_links}</span>")
        links_html = f'<div class="direction-links">{"".join(link_bits)}</div>'
    return (
        '<li class="direction-row">'
        '<div class="direction-row-head">'
        f'<strong>{esc(_safe_text(row.get("thread_name")))}</strong>'
        f'<span class="direction-count">{esc(meta)}</span></div>'
        f"{links_html}</li>"
    )


def _direction_panel_html(
    data: Mapping[str, Any], insights: Mapping[str, Any]
) -> str:
    round_ids = _round_id_set(data)
    claim_ids = _claim_id_set(data)
    direction = insights.get("direction") or {}
    main_threads = direction.get("main_threads") or []
    side_branches = direction.get("side_branches") or []
    extra_signals = [
        signal
        for signal in direction.get("signals") or []
        if signal.get("kind")
        in ("stalled_run", "recent_new_claims", "recent_expand_pattern")
    ]

    blocks: list[str] = []
    if main_threads:
        rows = "".join(
            _direction_row_html(row, round_ids, claim_ids, kind="main")
            for row in main_threads
        )
        blocks.append(
            '<div class="direction-block"><h4>主张变化集中的线程 '
            f'<span class="count">{len(main_threads)}</span></h4>'
            f'<ul class="direction-list">{rows}</ul></div>'
        )
    if side_branches:
        rows = "".join(
            _direction_row_html(row, round_ids, claim_ids, kind="side")
            for row in side_branches
        )
        blocks.append(
            '<div class="direction-block"><h4>有轮次参与但未记录主张变化 '
            f'<span class="count">{len(side_branches)}</span></h4>'
            f'<ul class="direction-list">{rows}</ul></div>'
        )
    if extra_signals:
        lis = "".join(
            f'<li class="direction-signal">{esc(_safe_text(signal.get("text")))}</li>'
            for signal in extra_signals
        )
        blocks.append(
            '<div class="direction-block"><h4>其他结构性信号</h4>'
            f'<ul class="direction-signals">{lis}</ul></div>'
        )
    if not blocks:
        blocks.append(
            '<p class="empty-state direction-empty">'
            + esc(
                direction.get("empty_note")
                or "当前记录还不足以形成方向性线索。"
            )
            + "</p>"
        )
    return (
        '<section class="panel home-direction" id="direction" '
        'aria-labelledby="direction-title">'
        '<div class="panel-head"><div><span class="home-kicker">05 / Direction</span>'
        '<h3 id="direction-title">方向与收敛线索</h3></div>'
        '<span class="panel-kicker">结构性线索 · 非质量评分</span></div>'
        f'<p class="direction-disclaimer">{esc(_safe_text(direction.get("disclaimer")))}</p>'
        f'{"".join(blocks)}'
        '<p class="direction-note">主张移动只来自 claim_changes；轮次主标签不计为线程进展，'
        "这些线索也不构成研究真值判断或行动指引。完整的主张时间线、线程同轮共现、"
        "目标关联与无状态变化候选见研究演化面板；同轮出现不表示依赖，"
        "无状态变化不等于停滞。</p>"
        "</section>"
    )


def _evo_state_value(state: Mapping[str, Any], field: str) -> str:
    if field == "scope":
        return _safe_text(state.get("scope")) or "未记录"
    label = _safe_text(state.get(f"{field}_label")) or _safe_text(
        state.get(field)
    )
    return label or "未记录"


def _evo_evidence_pill(evidence: str, label: str) -> str:
    state_class = f" state-evidence-{esc(evidence)}" if evidence else ""
    return (
        f'<span class="claim-pill{state_class}">'
        f"证据 · {esc(label or '未记录')}</span>"
    )


def _evo_metrics_html(metrics: list[Mapping[str, Any]]) -> str:
    cells = "".join(
        '<div class="evo-metric" role="listitem">'
        f'<strong class="evo-metric-value">{esc(_safe_text(metric.get("value")))}</strong>'
        f'<span class="evo-metric-label">{esc(_safe_text(metric.get("label")))}</span>'
        f'<span class="evo-metric-detail">{esc(_safe_text(metric.get("detail")))}</span>'
        "</div>"
        for metric in metrics
    )
    return f'<div class="evo-metrics" role="list">{cells}</div>'


def _evolution_summary_html(insights: Mapping[str, Any]) -> str:
    evolution = insights.get("evolution") or {}
    summary = evolution.get("summary") or {}
    items = summary.get("items") or []
    if not items:
        return ""
    lines = "".join(
        '<li class="evo-summary-line">'
        f'<span class="evo-summary-key">{esc(_safe_text(item.get("label")))}</span>'
        f'<span class="evo-summary-text">{esc(_safe_text(item.get("text")))}</span>'
        "</li>"
        for item in items
        if isinstance(item, Mapping)
    )
    metrics = _evo_metrics_html(
        [
            metric
            for metric in summary.get("metrics") or []
            if isinstance(metric, Mapping)
        ]
    )
    caveat = _safe_text(summary.get("caveat"))
    return (
        '<section class="panel home-evolution" id="evolution-summary" '
        'aria-labelledby="evolution-summary-title">'
        '<div class="panel-head home-head">'
        '<div><span class="home-kicker">03 / Evolution</span>'
        '<h3 id="evolution-summary-title">研究演化摘要</h3></div>'
        '<span class="panel-kicker">记录状态 · 非质量评分 · '
        '<a class="evo-jump" href="#evolution">查看演化时间线</a></span></div>'
        f'<ul class="evo-summary-lines">{lines}</ul>'
        f"{metrics}"
        + (
            f'<p class="evo-summary-caveat">{esc(caveat)}</p>'
            if caveat
            else ""
        )
        + "</section>"
    )


def _evolution_convergence_html(
    convergence: Mapping[str, Any],
    round_ids: set[str],
    claim_ids: set[str],
) -> str:
    totals = convergence.get("totals") or {}
    active_dormant = convergence.get("active_dormant") or {}
    active_claims = (active_dormant.get("claims") or {}).get("active") or {}
    active_threads = (active_dormant.get("threads") or {}).get("active") or {}
    series = convergence.get("series") or []
    window_size = active_dormant.get("window", 0)
    metrics = [
        {
            "key": "introduced",
            "label": "新提出",
            "value": totals.get("introduced_count", 0),
            "detail": "change=introduced 的记录变化",
        },
        {
            "key": "supported",
            "label": "达到“支持”",
            "value": totals.get("supported_transition_count", 0),
            "detail": "记录证据状态跨入 supported",
        },
        {
            "key": "unresolved",
            "label": "未达“支持”",
            "value": totals.get("unresolved_claim_count", 0),
            "detail": "最新记录证据状态 · 不等于为假",
        },
        {
            "key": "reopened",
            "label": "重新打开",
            "value": totals.get("reopened_claim_count", 0),
            "detail": f"{totals.get('reopened_event_count', 0)} 次记录事件",
        },
        {
            "key": "active_claims",
            "label": f"近 {window_size} 轮有变化主张",
            "value": active_claims.get("count", 0),
            "detail": f"共 {totals.get('claims', 0)} 条主张 · 最近窗口有状态变化",
        },
        {
            "key": "active_threads",
            "label": f"近 {window_size} 轮活跃线程",
            "value": active_threads.get("count", 0),
            "detail": f"共 {totals.get('threads', 0)} 个线程",
        },
    ]
    cells: list[str] = []
    for entry in series:
        round_id = _safe_text(entry.get("round_id"))
        quiet = " is-quiet" if entry.get("no_claim_changes") else ""
        if round_id in round_ids:
            round_html = (
                f'<a class="evo-series-round" href="#round-{esc(round_id)}">'
                f"{esc(round_id)}</a>"
            )
        else:
            round_html = (
                f'<span class="evo-series-round">{esc(round_id)}</span>'
            )
        marks = (
            ("记录变化", entry.get("claim_change_count", 0)),
            ("新提出", entry.get("introduced_count", 0)),
            ("达到支持", entry.get("supported_transition_count", 0)),
            ("重开", entry.get("reopened_count", 0)),
            ("活跃线程", len(entry.get("active_thread_ids") or [])),
        )
        marks_html = "".join(
            f'<div class="evo-mark{" is-zero" if not value else ""}">'
            f"<dt>{esc(label)}</dt><dd>{esc(value)}</dd></div>"
            for label, value in marks
        )
        cells.append(
            f'<div class="evo-series-cell{quiet}" role="listitem" '
            f'data-round-id="{esc(round_id)}">'
            f'{round_html}'
            f'<span class="evo-series-title">{esc(_safe_text(entry.get("round_title")))}</span>'
            f'<dl class="evo-series-marks">{marks_html}</dl></div>'
        )
    series_html = (
        '<div class="evo-series" role="list" aria-label="按轮次记录的演化序列">'
        f'{"".join(cells)}</div>'
        if cells
        else '<p class="empty-state">尚无已审计轮次可形成演化序列。</p>'
    )

    def claim_ref(claim_id: str) -> str:
        return _link_sequence(
            [claim_id], "claim", claim_ids, css_class="evo-link", limit=1
        )

    def round_ref(round_id: str) -> str:
        if not round_id:
            return ""
        return _round_link_html(round_id, round_ids, css_class="claim-round")

    unresolved = convergence.get("unresolved") or {}
    unresolved_items = "".join(
        '<li class="evo-id-row">'
        f'{claim_ref(_safe_text(row.get("claim_id")))}'
        f'<span class="evo-id-evidence">{esc(_safe_text(row.get("evidence_label")))}</span>'
        f'<span class="evo-id-meta">{esc(_safe_text(row.get("thread_name")))}'
        + (
            f" · 第 {esc(_safe_text(row.get('round_id')))} 轮"
            if _safe_text(row.get("round_id"))
            else ""
        )
        + "</span></li>"
        for row in unresolved.get("claims") or []
        if isinstance(row, Mapping)
    )
    unresolved_html = (
        '<details class="evo-drill"><summary>未达“支持”的主张 '
        f"{unresolved.get('count', 0)} 条（不等于为假）</summary>"
        f'<ul class="evo-id-list">{unresolved_items}</ul>'
        '<p class="evo-drill-note">这里只表示最新记录证据状态不是“支持”，'
        "不等于主张为假，也不表示研究没有进展。</p></details>"
        if unresolved_items
        else ""
    )

    supported_events = (convergence.get("supported_transitions") or {}).get(
        "events"
    ) or []
    supported_items = "".join(
        '<li class="evo-event-row">'
        f'{round_ref(_safe_text(event.get("round_id")))}'
        f'{claim_ref(_safe_text(event.get("claim_id")))}'
        f'<span class="evo-event-change">{esc(_safe_text(event.get("change_label")))}</span>'
        f'<span class="evo-event-transition">{esc(_safe_text(event.get("evidence_before_label")))}'
        f' → {esc(_safe_text(event.get("evidence_after_label")))}</span></li>'
        for event in supported_events
        if isinstance(event, Mapping)
    )
    supported_html = (
        '<details class="evo-drill"><summary>达到“支持”的记录变化 '
        f"{len(supported_events)} 次</summary>"
        f'<ul class="evo-event-list">{supported_items}</ul></details>'
        if supported_items
        else ""
    )

    reopened_events = (convergence.get("reopened") or {}).get("events") or []
    reopened_items = "".join(
        '<li class="evo-event-row">'
        f'{round_ref(_safe_text(event.get("round_id")))}'
        f'{claim_ref(_safe_text(event.get("claim_id")))}'
        f'<span class="evo-event-change">{esc(_safe_text(event.get("change_label")))}</span>'
        f'<span class="evo-event-transition">{esc(_safe_text(event.get("evidence_before_label")))}'
        f' → {esc(_safe_text(event.get("evidence_after_label")))}</span>'
        f'<span class="evo-event-meta">此前支持记录见第 '
        f'{esc(_safe_text(event.get("previous_supported_round_id")))} 轮</span></li>'
        for event in reopened_events
        if isinstance(event, Mapping)
    )
    reopened_html = (
        '<details class="evo-drill"><summary>重新打开的事件 '
        f"{len(reopened_events)} 次</summary>"
        f'<ul class="evo-event-list">{reopened_items}</ul>'
        '<p class="evo-drill-note">重新打开只表示此前记录已达到“支持”，'
        "之后又发生削弱、收窄或证据回落到“支持”以下；不对研究质量作判断。</p></details>"
        if reopened_items
        else ""
    )
    dormant_claims = (
        (active_dormant.get("claims") or {}).get("dormant") or {}
    ).get("claim_ids") or []
    dormant_threads = (
        (active_dormant.get("threads") or {}).get("dormant") or {}
    ).get("thread_ids") or []
    dormant_bits: list[str] = []
    if dormant_claims:
        dormant_bits.append(
            "最近窗口内无变化记录的主张："
            + _link_sequence(
                _unique_values(dormant_claims),
                "claim",
                claim_ids,
                css_class="evo-link",
                limit=10,
            )
        )
    if dormant_threads:
        dormant_bits.append(
            "最近窗口内无活动记录的线程："
            + "、".join(esc(_safe_text(item)) for item in dormant_threads[:10])
        )
    dormant_html = (
        '<p class="evo-dormant-line">'
        + "；".join(dormant_bits)
        + "（仅表示最近窗口内没有记录到变化或活动，不表示停滞）。</p>"
        if dormant_bits
        else ""
    )
    definitions = convergence.get("definitions") or {}
    definition_items = "".join(
        f"<li><strong>{esc(label)}</strong> {esc(_safe_text(text))}</li>"
        for label, text in (
            ("新提出", definitions.get("introduced", "")),
            ("达到支持", definitions.get("supported_transition", "")),
            ("未达支持", definitions.get("unresolved", "")),
            ("重新打开", definitions.get("reopened", "")),
            ("活跃/静默", definitions.get("active_dormant", "")),
        )
    )
    definitions_html = (
        '<details class="evo-drill evo-definitions">'
        "<summary>统计口径与阅读边界</summary>"
        f'<ul class="evo-definition-list">{definition_items}</ul></details>'
        if definition_items
        else ""
    )
    return (
        '<div class="evo-block evo-convergence" id="evolution-convergence">'
        '<div class="evo-block-head"><h4>收敛与发散'
        '<span class="micro">Recorded evidence series</span></h4>'
        f'<span class="evo-block-kicker">近 {esc(window_size)} 轮窗口</span></div>'
        f'<p class="evo-block-note">{esc(_safe_text(convergence.get("disclaimer")))}</p>'
        f"{_evo_metrics_html(metrics)}"
        f"{series_html}"
        f"{unresolved_html}{supported_html}{reopened_html}{dormant_html}"
        f"{definitions_html}"
        "</div>"
    )


def _evolution_claim_timelines_html(
    evolution: Mapping[str, Any],
    round_ids: set[str],
    claim_ids: set[str],
) -> str:
    timelines = evolution.get("claim_timelines") or []
    if not timelines:
        return (
            '<div class="evo-block evo-claim-timelines">'
            '<div class="evo-block-head"><h4>主张时间线'
            '<span class="micro">Claim timelines</span></h4></div>'
            '<p class="empty-state">本记录尚无主张，无法形成主张时间线。</p></div>'
        )
    cards: list[str] = []
    for timeline in timelines:
        claim_id = _safe_text(timeline.get("claim_id"))
        if claim_id in claim_ids:
            id_html = (
                f'<a class="evo-claim-id" href="#claim-{esc(claim_id)}">'
                f"{esc(claim_id)}</a>"
            )
        else:
            id_html = f'<span class="evo-claim-id">{esc(claim_id)}</span>'
        statement = _safe_text(timeline.get("statement")) or "（未记录主张陈述）"
        latest = timeline.get("latest_state") or {}
        if latest:
            pills = _claim_pills(
                {
                    "evidence": _safe_text(latest.get("evidence")),
                    "disposition": _safe_text(latest.get("disposition")),
                    "maturity": _safe_text(latest.get("maturity")),
                }
            )
        else:
            pills = (
                '<span class="claim-pills"><span class="claim-pill">'
                "未记录状态</span></span>"
            )
        meta_bits = [f"线程：{_safe_text(timeline.get('thread_name')) or '未标注'}"]
        meta_bits.append(f"{timeline.get('change_count', 0)} 次变化")
        if timeline.get("first_change_round"):
            meta_bits.append(f"首次第 {timeline.get('first_change_round')} 轮")
            meta_bits.append(f"最近第 {timeline.get('last_change_round')} 轮")
            dormant = timeline.get("dormant_rounds")
            if isinstance(dormant, int):
                meta_bits.append(f"此后 {dormant} 轮无变化记录")
        else:
            meta_bits.append("尚无状态变化记录")
        changes = timeline.get("changes") or []
        if changes:
            change_items: list[str] = []
            for change in changes:
                round_id = _safe_text(change.get("round_id"))
                round_html = (
                    _round_link_html(
                        round_id, round_ids, css_class="claim-round"
                    )
                    if round_id
                    else ""
                )
                before = (
                    change.get("before")
                    if isinstance(change.get("before"), Mapping)
                    else {}
                )
                after = (
                    change.get("after")
                    if isinstance(change.get("after"), Mapping)
                    else {}
                )
                changed_fields = set(
                    change.get("changed_fields")
                    if isinstance(change.get("changed_fields"), list)
                    else [
                        field
                        for field in ("evidence", "scope", "disposition", "maturity")
                        if _evo_state_value(before, field)
                        != _evo_state_value(after, field)
                    ]
                )
                state_rows = "".join(
                    '<div class="evo-state-row'
                    + (" is-changed" if field in changed_fields else " is-same")
                    + '">'
                    f"<dt>{esc(CLAIM_STATE_LABELS[field])}</dt>"
                    "<dd>"
                    f'<span class="evo-state-before">{esc(_evo_state_value(before, field))}</span>'
                    '<span class="evo-state-arrow" aria-hidden="true">→</span>'
                    f'<span class="evo-state-after">{esc(_evo_state_value(after, field))}</span>'
                    "</dd></div>"
                    for field in ("evidence", "scope", "disposition", "maturity")
                )
                note = _safe_text(change.get("note"))
                note_html = (
                    f'<p class="evo-change-note">{esc(note)}</p>' if note else ""
                )
                change_type = _safe_text(change.get("change"))
                ref_count = change.get("evidence_ref_count")
                ref_html = (
                    f'<span class="evo-change-refs">证据引用 {esc(ref_count)} 处</span>'
                    if isinstance(ref_count, int) and ref_count
                    else ""
                )
                change_items.append(
                    '<li class="evo-change">'
                    '<div class="evo-change-head">'
                    f"{round_html}"
                    f'<span class="evo-change-title">{esc(_safe_text(change.get("round_title")))}</span>'
                    f'<span class="claim-change-label change-{esc(change_type)}">'
                    f'{esc(_safe_text(change.get("change_label")))}</span>'
                    f"{ref_html}</div>"
                    f'<dl class="evo-state-grid">{state_rows}</dl>'
                    f"{note_html}</li>"
                )
            timeline_html = (
                f'<ol class="evo-timeline">{"".join(change_items)}</ol>'
            )
        else:
            timeline_html = (
                '<p class="empty-state">该主张尚无已记录的状态变化。</p>'
            )
        if timeline.get("last_change_round"):
            dormant = timeline.get("dormant_rounds")
            if isinstance(dormant, int) and dormant > 0:
                dormant_note = (
                    f'<p class="evo-dormant-note">自第 {esc(timeline.get("last_change_round"))} 轮后，'
                    f"记录中另有 {dormant} 轮没有该主张的状态变化；"
                    "这仅表示记录中没有变化，不表示停滞或低效。</p>"
                )
            else:
                dormant_note = (
                    '<p class="evo-dormant-note">最近一次变化就在最新已审计轮次；'
                    "这不代表主张已获最终确认。</p>"
                )
        else:
            dormant_note = (
                '<p class="evo-dormant-note">尚无状态变化记录，静默轮数不适用。</p>'
            )
        cards.append(
            f'<details class="evo-claim" data-claim-id="{esc(claim_id)}">'
            '<summary class="evo-claim-head">'
            f"{id_html}"
            '<span class="evo-claim-heading">'
            f'<span class="evo-claim-statement">{esc(statement)}</span>'
            f'<span class="evo-claim-meta">{esc(" · ".join(meta_bits))}</span>'
            "</span>"
            f"{pills}</summary>"
            '<div class="evo-claim-body">'
            f"{dormant_note}{timeline_html}"
            "</div></details>"
        )
    return (
        '<div class="evo-block evo-claim-timelines" id="evolution-claims">'
        '<div class="evo-block-head"><h4>主张时间线'
        '<span class="micro">Claim timelines</span></h4>'
        f'<span class="evo-block-kicker">共 {len(timelines)} 条主张 · 点击展开</span></div>'
        f'<p class="evo-block-note">{esc(_safe_text(evolution.get("claim_note")))}</p>'
        f'<div class="evo-claim-list">{"".join(cards)}</div></div>'
    )


def _evolution_threads_html(
    evolution: Mapping[str, Any],
    round_ids: set[str],
    claim_ids: set[str],
) -> str:
    thread_data = evolution.get("thread_evolution") or {}
    rows = thread_data.get("threads") or []
    if not rows:
        return (
            '<div class="evo-block evo-thread-evolution">'
            '<div class="evo-block-head"><h4>线程演化与同轮共现'
            '<span class="micro">Thread evolution</span></h4></div>'
            '<p class="empty-state">本记录尚无线程可展示。</p></div>'
        )
    items: list[str] = []
    for row in rows:
        thread_id = _safe_text(row.get("thread_id"))
        name = _safe_text(row.get("thread_name")) or thread_id or "未标注线程"
        meta_bits = [
            f"参与 {row.get('rounds_involved_count', 0)} 轮",
            f"{row.get('claim_change_count', 0)} 次主张变化",
        ]
        if row.get("first_active_round"):
            meta_bits.append(f"首次第 {row.get('first_active_round')} 轮")
            meta_bits.append(f"最近第 {row.get('last_active_round')} 轮")
            dormant = row.get("dormant_rounds")
            if isinstance(dormant, int):
                meta_bits.append(f"此后 {dormant} 轮无活动记录")
        else:
            meta_bits.append("尚无活动记录")
        involved = _link_sequence(
            _unique_values(row.get("rounds_involved") or []),
            "round",
            round_ids,
            css_class="evo-link",
            limit=12,
        )
        change_rounds = _link_sequence(
            _unique_values(row.get("change_round_ids") or []),
            "round",
            round_ids,
            css_class="evo-link",
            limit=12,
        )
        current_bits: list[str] = []
        for claim in row.get("current_claims") or []:
            claim_id = _safe_text(claim.get("claim_id"))
            claim_link = _link_sequence(
                [claim_id], "claim", claim_ids, css_class="evo-link", limit=1
            )
            evidence = _safe_text(claim.get("evidence"))
            current_bits.append(
                f'<span class="evo-thread-claim">{claim_link}'
                f'{_evo_evidence_pill(evidence, _safe_text(claim.get("evidence_label")))}</span>'
            )
        current_html = (
            " ".join(current_bits)
            if current_bits
            else '<span class="evo-none">未记录主张</span>'
        )
        cooccurrence_bits: list[str] = []
        for item in row.get("cooccurrence") or []:
            shared = _link_sequence(
                _unique_values(item.get("shared_round_ids") or []),
                "round",
                round_ids,
                css_class="evo-link",
                limit=8,
            )
            cooccurrence_bits.append(
                f'<span class="evo-cooccurrence">“{esc(_safe_text(item.get("thread_name")))}”'
                f"同轮 {shared}（共 {item.get('shared_round_count', 0)} 轮）</span>"
            )
        cooccurrence_html = (
            " ".join(cooccurrence_bits)
            if cooccurrence_bits
            else '<span class="evo-none">未发现与其他线程的同轮共现。</span>'
        )
        branching_bits = []
        for other in row.get("branching_threads") or []:
            branching_bits.append(
                f'“{esc(_safe_text(other.get("thread_name")))}”'
                f'（首次第 {esc(_safe_text(other.get("first_active_round")))} 轮）'
            )
        branching_html = (
            "、".join(branching_bits)
            if branching_bits
            else '<span class="evo-none">无更晚首次出现的线程。</span>'
        )
        items.append(
            f'<li class="evo-thread-item"><details class="evo-thread" '
            f'data-thread-id="{esc(thread_id)}">'
            '<summary class="evo-thread-head">'
            f'<span class="evo-thread-name">{esc(name)}</span>'
            f'<span class="evo-thread-meta">{esc(" · ".join(meta_bits))}</span>'
            f'<span class="evo-thread-counts">共现 {row.get("overlap_count", 0)} · '
            f'其后首次出现 {row.get("branching_count", 0)}</span>'
            "</summary>"
            '<div class="evo-thread-body">'
            f'<p class="evo-line"><span>参与轮次</span>{involved or "无"}</p>'
            f'<p class="evo-line"><span>变化轮次</span>{change_rounds or "无"}</p>'
            f'<p class="evo-line"><span>当前主张与证据</span>{current_html}</p>'
            f'<p class="evo-line"><span>同轮共现</span>{cooccurrence_html}</p>'
            f'<p class="evo-line"><span>其后首次出现</span>{branching_html}'
            f'<span class="evo-inline-note">{esc(_safe_text(row.get("branching_note")))}</span></p>'
            "</div></details></li>"
        )
    pair_bits: list[str] = []
    for pair in thread_data.get("cooccurrence_pairs") or []:
        shared = _link_sequence(
            _unique_values(pair.get("shared_round_ids") or []),
            "round",
            round_ids,
            css_class="evo-link",
            limit=10,
        )
        pair_bits.append(
            '<li class="evo-pair-row">'
            f'“{esc(_safe_text(pair.get("thread_name")))}” ↔ '
            f'“{esc(_safe_text(pair.get("other_thread_name")))}”：'
            f"{shared}（共 {pair.get('shared_round_count', 0)} 轮）</li>"
        )
    pairs_html = (
        '<details class="evo-drill"><summary>同轮共现对 '
        f"{len(pair_bits)} 对（仅表示同一轮同时出现，不表示依赖）</summary>"
        f'<ul class="evo-pair-list">{"".join(pair_bits)}</ul></details>'
        if pair_bits
        else ""
    )
    branching_rows = thread_data.get("branching_by_round") or []
    branching_by_round_html = ""
    if branching_rows:
        bits = "".join(
            f'<li class="evo-pair-row">{_round_link_html(_safe_text(entry.get("round_id")), round_ids, css_class="claim-round")}：'
            + esc("、".join(_safe_text(name) for name in entry.get("first_active_thread_names") or []))
            + " 首次出现</li>"
            for entry in branching_rows
            if isinstance(entry, Mapping)
        )
        branching_by_round_html = (
            '<details class="evo-drill"><summary>线程首次出现序列'
            f"（{len(branching_rows)} 轮）</summary>"
            f'<ul class="evo-pair-list">{bits}</ul>'
            '<p class="evo-drill-note">只表示时间先后，不表示派生、依赖或父子关系。</p></details>'
        )
    return (
        '<div class="evo-block evo-thread-evolution" id="evolution-threads">'
        '<div class="evo-block-head"><h4>线程演化与同轮共现'
        '<span class="micro">Thread evolution</span></h4>'
        f'<span class="evo-block-kicker">共 {len(rows)} 个线程 · '
        f'{thread_data.get("overlap_round_count", 0)} 轮多线程共现</span></div>'
        f'<p class="evo-block-note">{esc(_safe_text(thread_data.get("note")))}</p>'
        f'<ul class="evo-thread-list">{"".join(items)}</ul>'
        f"{pairs_html}{branching_by_round_html}</div>"
    )


def _evolution_goals_html(
    evolution: Mapping[str, Any],
    round_ids: set[str],
    claim_ids: set[str],
) -> str:
    goal_data = evolution.get("goal_association") or {}
    available = bool(goal_data.get("available"))
    review_note = _safe_text(goal_data.get("review_note"))
    note = _safe_text(goal_data.get("note"))
    notes = "".join(
        f'<li>{esc(_safe_text(text))}</li>'
        for text in goal_data.get("notes") or []
        if _safe_text(text)
    )
    goals = goal_data.get("goals") or []
    goal_items: list[str] = []
    for goal in goals:
        statement = _safe_text(goal.get("statement")) or "（目标待定）"
        tag_bits = [
            f'<span class="evo-goal-tag">{esc(_safe_text(goal.get("level_label")))}</span>',
            f'<span class="evo-goal-tag">{esc(_safe_text(goal.get("status_label")))}</span>',
        ]
        if goal.get("existing_ultimate"):
            if goal.get("mapped"):
                tag_bits.append(
                    '<span class="evo-goal-tag is-direct">直接关联既有终极目标</span>'
                )
            else:
                tag_bits.append(
                    '<span class="evo-goal-tag">已有终极目标</span>'
                )
        mapped = goal.get("mapped_threads") or []
        if mapped:
            mapped_html = "、".join(
                f'“{esc(_safe_text(item.get("thread_name")))}”'
                for item in mapped
            )
        else:
            mapped_html = '<span class="evo-none">未映射线程</span>'
        activity_bits: list[str] = []
        if available:
            change_rounds = _link_sequence(
                _unique_values(goal.get("change_round_ids") or []),
                "round",
                round_ids,
                css_class="evo-link",
                limit=10,
            )
            activity_bits.append(
                f"记录变化 {goal.get('claim_change_count', 0)} 次"
                f"（最近窗口 {goal.get('recent_change_count', 0)} 次）"
            )
            if change_rounds:
                activity_bits.append(f"涉及轮次：{change_rounds}")
            else:
                activity_bits.append("尚无关联的主张变化")
        goal_items.append(
            '<li class="evo-goal">'
            '<div class="evo-goal-head">'
            f'<strong>{esc(statement)}</strong>{"".join(tag_bits)}</div>'
            f'<p class="evo-goal-line"><span>映射线程</span>{mapped_html}</p>'
            + (
                f'<p class="evo-goal-line"><span>关联活动</span>{"；".join(activity_bits)}</p>'
                if activity_bits
                else ""
            )
            + "</li>"
        )
    goals_html = (
        f'<ul class="evo-goal-list">{"".join(goal_items)}</ul>'
        if goal_items
        else '<p class="empty-state">记录中没有已声明目标。</p>'
    )
    if not available:
        unmapped_names = [
            _safe_text(row.get("thread_name"))
            for row in goal_data.get("threads") or []
            if not row.get("mapped")
        ]
        totals = goal_data.get("totals") or {}
        recent = goal_data.get("recent_window") or {}
        return (
            '<div class="evo-block evo-goal-association" id="evolution-goals">'
            '<div class="evo-block-head"><h4>目标关联'
            '<span class="micro">Goal association</span></h4>'
            '<span class="evo-block-kicker">记录映射 · 需研究者复核</span></div>'
            '<div class="evo-unavailable" role="note">'
            "<strong>记录中没有显式的线程-目标映射</strong>"
            f"<p>{esc(note)}</p>"
            + (f'<p class="evo-review-note">{esc(review_note)}</p>' if review_note else "")
            + (f'<ul class="evo-note-list">{notes}</ul>' if notes else "")
            + "</div>"
            f"{goals_html}"
            '<p class="evo-goal-summary">未映射线程：'
            + (
                esc("、".join(unmapped_names))
                if unmapped_names
                else "无"
            )
            + f'。全部 {totals.get("total_changes", 0)} 次主张变化按未映射计；'
            f'最近 {recent.get("window", 0)} 轮中有 '
            f'{recent.get("no_claim_change_round_count", 0)} 轮没有主张状态变化。</p>'
            '<p class="evo-block-note">目标由研究者所有；本视图不推断语义关联、'
            "也不对目标作评价。</p>"
            "</div>"
        )
    mapped_goals = sum(1 for goal in goals if goal.get("mapped"))
    totals = goal_data.get("totals") or {}
    recent = goal_data.get("recent_window") or {}
    recent_span = (
        f"{recent.get('round_ids', [''])[0]}–{recent.get('round_ids', [''])[-1]}"
        if len(recent.get("round_ids") or []) > 1
        else (recent.get("round_ids") or [""])[0]
    )
    split_rows = goal_data.get("rounds") or []
    split_items: list[str] = []
    for row in split_rows:
        round_id = _safe_text(row.get("round_id"))
        round_html = _round_link_html(
            round_id, round_ids, css_class="claim-round"
        )
        quiet = (
            '<span class="evo-split-quiet">无主张变化</span>'
            if row.get("no_claim_changes")
            else ""
        )
        split_items.append(
            '<li class="evo-split-row">'
            f'<span class="evo-split-round">{round_html}</span>'
            f'<span class="evo-split-title">{esc(_safe_text(row.get("round_title")))}</span>'
            '<span class="evo-split-counts">'
            f'直接 {row.get("direct_ultimate_count", 0)} · '
            f'阶段/其他 {row.get("stage_or_other_count", 0)} · '
            f'未映射 {row.get("unmapped_count", 0)}</span>'
            f"{quiet}</li>"
        )
    split_html = (
        '<details class="evo-drill"><summary>按轮次的活动拆分'
        f"（{len(split_items)} 轮）</summary>"
        f'<ol class="evo-split-list">{"".join(split_items)}</ol>'
        '<p class="evo-drill-note">“无主张变化”指该轮没有记录 claim_changes，'
        "不表示停滞、低效或目标变化。</p></details>"
        if split_items
        else ""
    )
    caveats = "".join(
        f"<li>{esc(_safe_text(text))}</li>"
        for text in goal_data.get("caveats") or []
        if _safe_text(text)
    )
    return (
        '<div class="evo-block evo-goal-association" id="evolution-goals">'
        '<div class="evo-block-head"><h4>目标关联'
        '<span class="micro">Goal association</span></h4>'
        '<span class="evo-block-kicker">记录映射 · 需研究者复核</span></div>'
        f'<p class="evo-block-note">{esc(note)}</p>'
        f'<p class="evo-review-note">{esc(review_note)}</p>'
        + (f'<ul class="evo-note-list">{notes}</ul>' if notes else "")
        + f'<p class="evo-goal-summary">{goal_data.get("mapped_thread_count", 0)}/'
        f'{goal_data.get("total_thread_count", 0)} 个线程显式映射到 '
        f'{mapped_goals}/{len(goals)} 个已声明目标；'
        f'最近 {recent.get("window", 0)} 轮（{esc(recent_span)}）中：'
        f'直接关联既有终极目标 {recent.get("direct_ultimate_changes", 0)} 次、'
        f'关联阶段/其他目标 {recent.get("stage_or_other_changes", 0)} 次、'
        f'未映射线程 {recent.get("unmapped_changes", 0)} 次、'
        f'无主张变化 {recent.get("no_claim_change_round_count", 0)} 轮。'
        f'全部轮次合计：直接 {totals.get("direct_ultimate_changes", 0)} 次、'
        f'阶段/其他 {totals.get("stage_or_other_changes", 0)} 次、'
        f'未映射 {totals.get("unmapped_changes", 0)} 次、'
        f'无主张变化 {totals.get("no_claim_change_round_count", 0)} 轮。</p>'
        f"{goals_html}{split_html}"
        f'<ul class="evo-caveat-list">{caveats}</ul>'
        "</div>"
    )


def _evolution_repetition_html(
    evolution: Mapping[str, Any],
    round_ids: set[str],
    claim_ids: set[str],
) -> str:
    repetition = evolution.get("repetition") or {}
    candidates = repetition.get("candidates") or []
    rows: list[str] = []
    for candidate in candidates:
        round_id = _safe_text(candidate.get("round_id"))
        round_html = _round_link_html(
            round_id, round_ids, css_class="claim-round"
        )
        tags = "".join(
            f'<span class="evo-candidate-tag">{esc(_safe_text(label))}</span>'
            for label in candidate.get("reason_labels") or []
        )
        unchanged_links = _link_sequence(
            _unique_values(candidate.get("unchanged_claim_ids") or []),
            "claim",
            claim_ids,
            css_class="evo-link",
            limit=6,
        )
        detail_bits: list[str] = []
        if unchanged_links:
            detail_bits.append(f"“状态未变”主张：{unchanged_links}")
        if candidate.get("primary_label"):
            detail_bits.append(
                "主标签：" + esc(_safe_text(candidate.get("primary_label")))
            )
        detail_bits.append(
            f"记录变化 {candidate.get('claim_change_count', 0)} 次"
        )
        rows.append(
            '<li class="evo-candidate">'
            '<div class="evo-candidate-head">'
            f"{round_html}"
            f'<strong class="evo-candidate-title">{esc(_safe_text(candidate.get("round_title")))}</strong>'
            f'<span class="evo-candidate-tags">{tags}</span></div>'
            f'<p class="evo-candidate-meta">{" · ".join(detail_bits)}</p>'
            f'<p class="evo-candidate-note">{esc(_safe_text(candidate.get("note")))}</p>'
            "</li>"
        )
    candidates_html = (
        f'<ul class="evo-candidate-list">{"".join(rows)}</ul>'
        if rows
        else f'<p class="empty-state">{esc(_safe_text(repetition.get("empty_note")))}</p>'
    )
    unchanged_entries = repetition.get("unchanged_entries") or []
    unchanged_html = ""
    if unchanged_entries:
        bits = "".join(
            '<li class="evo-pair-row">'
            f'{_round_link_html(_safe_text(entry.get("round_id")), round_ids, css_class="claim-round")}'
            f'{_link_sequence([_safe_text(entry.get("claim_id"))], "claim", claim_ids, css_class="evo-link", limit=1)}'
            f'<span class="evo-id-meta">“状态未变”</span>'
            + (
                f'<span class="evo-change-note">{esc(_safe_text(entry.get("note")))}</span>'
                if _safe_text(entry.get("note"))
                else ""
            )
            + "</li>"
            for entry in unchanged_entries
            if isinstance(entry, Mapping)
        )
        repeated = repetition.get("repeated_unchanged_claims") or []
        repeated_html = (
            '<p class="evo-drill-note">同一主张重复出现“状态未变”的轮次：'
            + "；".join(
                f"{esc(_safe_text(item.get('claim_id')))} {item.get('count', 0)} 次"
                for item in repeated
                if isinstance(item, Mapping)
            )
            + "。</p>"
            if repeated
            else ""
        )
        unchanged_html = (
            '<details class="evo-drill"><summary>“状态未变”条目 '
            f"{len(unchanged_entries)} 条</summary>"
            f'<ul class="evo-pair-list">{bits}</ul>{repeated_html}'
            '<p class="evo-drill-note">复现或稳健性检验可能合法地记录“状态未变”，'
            "这不构成停滞判断。</p></details>"
        )
    runs = repetition.get("no_state_change_runs") or []
    runs_html = ""
    if runs:
        run_bits = "".join(
            '<li class="evo-pair-row">'
            + _link_sequence(
                _unique_values(run.get("round_ids") or []),
                "round",
                round_ids,
                css_class="evo-link",
                limit=12,
            )
            + f'（连续 {run.get("round_count", 0)} 轮）</li>'
            for run in runs
            if isinstance(run, Mapping)
        )
        runs_html = (
            '<details class="evo-drill"><summary>连续无状态变化片段 '
            f"{len(runs)} 段（空或仅“状态未变”）</summary>"
            f'<ul class="evo-pair-list">{run_bits}</ul>'
            '<p class="evo-drill-note">片段只是记录层面的连续性，'
            "不代表停滞、循环或低效。</p></details>"
        )
    alternatives = "".join(
        f"<li>{esc(_safe_text(text))}</li>"
        for text in repetition.get("alternatives") or []
    )
    caveats = "".join(
        f"<li>{esc(_safe_text(text))}</li>"
        for text in repetition.get("caveats") or []
    )
    return (
        '<div class="evo-block evo-repetition" id="evolution-repetition">'
        '<div class="evo-block-head"><h4>无状态变化候选'
        '<span class="micro">No-state-change candidates</span></h4>'
        f'<span class="evo-block-kicker">共 {len(candidates)} 轮候选 · 非判断</span></div>'
        f'<p class="evo-block-note">{esc(_safe_text(repetition.get("disclaimer")))}</p>'
        f"{candidates_html}{unchanged_html}{runs_html}"
        '<div class="evo-caveat-box">'
        "<h5>这些线索的替代解释</h5>"
        f'<ul class="evo-alternatives">{alternatives}</ul>'
        f'<p class="evo-nonjudgment">{esc(_safe_text(repetition.get("non_judgment_note")))}</p>'
        f'<ul class="evo-caveat-list">{caveats}</ul>'
        "</div></div>"
    )


def _evolution_html(
    data: Mapping[str, Any], insights: Mapping[str, Any]
) -> str:
    evolution = insights.get("evolution") or {}
    round_ids = _round_id_set(data)
    claim_ids = _claim_id_set(data)
    if evolution.get("empty"):
        return (
            '<div class="evolution" data-evolution="research-iteration">'
            f'<p class="evo-disclaimer">{esc(_safe_text(evolution.get("disclaimer")))}</p>'
            f'<p class="empty-state">{esc(_safe_text(evolution.get("empty_note")))}</p>'
            "</div>"
        )
    return (
        '<div class="evolution" data-evolution="research-iteration">'
        f'<p class="evo-disclaimer">{esc(_safe_text(evolution.get("disclaimer")))}</p>'
        f'{_evolution_convergence_html(evolution.get("convergence") or {}, round_ids, claim_ids)}'
        f"{_evolution_claim_timelines_html(evolution, round_ids, claim_ids)}"
        f"{_evolution_threads_html(evolution, round_ids, claim_ids)}"
        f"{_evolution_goals_html(evolution, round_ids, claim_ids)}"
        f"{_evolution_repetition_html(evolution, round_ids, claim_ids)}"
        '<p class="evo-foot-note">以上演化数据只来自记录字段，不包含模型生成的新判断；'
        "不评价研究质量，也不替研究者决定是否继续或后续方向。</p>"
        "</div>"
    )


def _home_dashboard_html(
    data: Mapping[str, Any],
    verification: Any,
    monitor_info: Any,
    status: Mapping[str, Any],
    insights: Mapping[str, Any],
) -> str:
    round_history_html = ""
    if isinstance(monitor_info, Mapping):
        round_history = monitor_info.get("round_history")
        if isinstance(round_history, Mapping):
            round_history_html = render_round_history_html(round_history)
    return (
        '<div class="home-dashboard" id="home-dashboard">'
        f"{round_history_html}"
        f"{_research_overview_html(data, insights)}"
        f"{_verification_panel_html(verification, monitor_info, status, _round_id_set(data))}"
        f"{_evolution_summary_html(insights)}"
        '<div class="dashboard-split">'
        f"{_attention_panel_html(data, insights)}"
        f"{_direction_panel_html(data, insights)}"
        "</div></div>"
    )


def render_report(
    data: Mapping[str, Any],
    verification: Any = None,
    monitor_info: Any = None,
) -> str:
    errors = validate_dataset(data)
    if errors:
        raise ValueError("; ".join(errors))

    effective = apply_calibrations(data)
    protocol = resolve_protocol(data)
    effects_by_id = effect_map(protocol)
    rounds = effective["rounds"]
    envelope = data["envelope"]
    counts = Counter(item["primary_effect"] for item in rounds)
    round_count = len(rounds)
    thread_count = len(data["threads"])
    claims = effective.get("claims") or []
    claim_count = len(claims)
    claim_map = {claim["id"]: claim for claim in claims}
    blind_count = len(effective.get("blind_reviews") or [])
    thread_names = {
        thread["id"]: thread["name"] for thread in data["threads"]
    }
    verification_summary = verification_status(data, verification)
    insights = build_insights(
        data, verification=verification, monitor_info=monitor_info
    )
    verification_label = VERIFICATION_LABELS.get(
        verification_summary["status"], verification_summary["status"]
    )
    home_dashboard_html = _home_dashboard_html(
        data, verification, monitor_info, verification_summary, insights
    )
    basic_facts_html = render_basic_facts_panel(monitor_info, data, verification)

    goals = "".join(_goal_html(goal) for goal in data["goals"])
    goal_block = f'<ul class="goal-list">{goals}</ul>' if goals else '<p class="goal-text pending">目标待定</p>'
    target_axis = data.get("target_axis", {})
    if target_axis.get("status") == "not_assessed":
        target_html = (
            '<p class="target-axis"><strong>目标轴不评估：</strong>'
            f'{esc(target_axis.get("reason", "目标条件不足"))}</p>'
        )
    elif target_axis:
        target_html = (
            '<p class="target-axis"><strong>目标轴：</strong>'
            f'{esc(target_axis.get("status", "未定义"))}</p>'
        )
    else:
        target_html = '<p class="target-axis"><strong>目标轴：</strong>未定义</p>'

    review = data["review"]["status"]
    review_class = "human" if review == "human_reviewed" else "draft"
    calibration_count = len(data.get("calibrations", []))
    review_label = "AI 初稿" if review == "ai_draft" else "研究者已审阅"
    if review == "ai_draft" and calibration_count:
        review_note = (
            f"已记录 {calibration_count} 条人工校准，但最新决定尚未覆盖全部轮次；"
            "未确认的轮次标签和主张级状态仍是初稿。"
        )
    elif review == "ai_draft":
        review_note = (
            "未经研究者人工校准，轮次标签和主张状态都可能改变。"
            if claims
            else "未经研究者人工校准，标签和判断都可能改变。"
        )
    elif calibration_count:
        review_note = (
            "研究者已逐轮确认或修改轮次标签；主张级状态未随轮次校准自动确认。"
            if claims
            else "研究者已逐轮确认或修改；标签仍可随新证据修正。"
        )
    else:
        review_note = "已标记研究者审阅；标签仍可随新证据修正。"

    legend = "".join(
        f'<span class="legend-item {_tone_class(effect)}" '
        f'title="{esc(effect.get("description", ""))}"><span class="legend-dot"></span>'
        f'{esc(effect["label"])}'
        + (
            f'<span class="legend-en">{esc(effect["label_en"])}</span>'
            if effect.get("label_en")
            else ""
        )
        + "</span>"
        for effect in protocol["effects"]
    )

    rounds_html = "".join(
        _round_html(
            effective,
            item,
            protocol,
            effects_by_id,
            latest_calibration(data, item["id"]),
            claim_map,
        )
        for item in rounds
    )
    rounds_block = rounds_html or (
        '<p class="empty-state">This envelope has no audited rounds yet. '
        "Add rounds through an auditor submission and import them.</p>"
    )
    protocol_html = _protocol_details(protocol)
    round_sources_html = _round_sources_html(data)
    ranking_html = _effect_table(protocol, counts, round_count)
    claims_html = _claims_html(effective, rounds)
    thread_claims_html = _thread_claims_html(effective)
    claim_coverage_html = _claim_coverage_html(effective, rounds)
    evolution_html = _evolution_html(effective, insights)
    blind_html = _blind_html(effective, effects_by_id, thread_names)
    controls_html = _ledger_controls(protocol, counts, round_count)
    strip_html = _effect_strip(effective, effects_by_id)
    timeline_html = ""
    if rounds:
        timeline_html = (
            '<div class="panel timeline-panel">'
            '<div class="panel-head"><h3>轮次顺序</h3>'
            '<span class="panel-kicker">Chronology · click to open a round</span></div>'
            f'<div class="strip" aria-label="Rounds ordered by id; colors show primary effect">{strip_html}</div>'
            f'<div class="legend">{legend}</div>'
            "</div>"
        )

    verification_state = verification_summary["status"]

    scope_head = _section_head(
        "02",
        "范围与目标",
        "包络边界、轮次来源与可选目标",
        "不同包络和版本不合并。",
    )
    effects_head = _section_head(
        "03",
        "轮次光谱",
        "轮次级标签，不归因于线程",
        "计数只描述轮次标签，不是研究质量或线程进展。",
    )
    claims_head = _section_head(
        "04",
        "核心主张",
        "主张快照、证据状态、适用范围与处置",
        "只有已记录的主张变化才构成主张推进。",
    )
    evolution_head = _section_head(
        "05",
        "研究演化",
        "主张纵向时间线、线程横向共现、目标关联与记录中的重复活动",
        "只描述记录中的状态变化，不评价研究质量，也不替研究者决定后续方向。",
    )
    blind_head = _section_head(
        "06",
        "盲评对照",
        "独立人工标签与 AI 初稿的逐轮比较",
        "一致性率不是进度分数。",
    )
    threads_head = _section_head(
        "07",
        "线程历程",
        "只记录参与；单元格不编码效果或进展",
        "线程进展只从主张变化读取，不看轮次标签。",
    )
    ledger_head = _section_head(
        "08",
        "轮次账本",
        "筛选、搜索或展开轮次，查看证据与审计注记",
        "任何轮次都不是对研究者的评分。",
    )
    protocol_head = _section_head(
        "09",
        "审计协议",
        "随记录保存的效果定义与成熟度检查门",
        "仅为定义，不是质量评分。",
    )

    toc = (
        '<a class="toc-link is-active" href="#overview" aria-current="location">'
        '<span class="toc-num">01</span><span class="toc-cn">总览</span>'
        '<span class="toc-en">Overview</span></a>'
        '<a class="toc-link" href="#scope">'
        '<span class="toc-num">02</span><span class="toc-cn">范围与目标</span>'
        '<span class="toc-en">Scope</span></a>'
        '<a class="toc-link" href="#effects">'
        '<span class="toc-num">03</span><span class="toc-cn">轮次光谱</span>'
        '<span class="toc-en">Effects</span></a>'
        '<a class="toc-link" href="#claims">'
        '<span class="toc-num">04</span><span class="toc-cn">核心主张</span>'
        '<span class="toc-en">Claims</span></a>'
        '<a class="toc-link" href="#evolution">'
        '<span class="toc-num">05</span><span class="toc-cn">研究演化</span>'
        '<span class="toc-en">Evolution</span></a>'
        '<a class="toc-link" href="#blind">'
        '<span class="toc-num">06</span><span class="toc-cn">盲评对照</span>'
        '<span class="toc-en">Blind review</span></a>'
        '<a class="toc-link" href="#threads">'
        '<span class="toc-num">07</span><span class="toc-cn">线程历程</span>'
        '<span class="toc-en">Threads</span></a>'
        '<a class="toc-link" href="#ledger">'
        '<span class="toc-num">08</span><span class="toc-cn">轮次账本</span>'
        '<span class="toc-en">Ledger</span></a>'
        '<a class="toc-link" href="#protocol">'
        '<span class="toc-num">09</span><span class="toc-cn">审计协议</span>'
        '<span class="toc-en">Protocol</span></a>'
    )

    return f"""<!doctype html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<title>{esc(data["project"]["title"])} · Roundweft</title>
{HEAD_SCRIPT}
<style>{CSS}</style>
</head>
<body>
<a class="skip-link" href="#main">Skip to report</a>
<header class="topbar">
  <div class="topbar-inner">
    <a class="brand" href="#overview" aria-label="Roundweft report top">
      <span class="brand-name">Roundweft</span>
    </a>
      <span class="topbar-context">Research offprint · 审计重印本</span>
    <div class="topbar-actions">
      <span class="topbar-chip">{esc(envelope["id"])} / v{esc(envelope["version"])}</span>
      <span class="review-badge {review_class}"><span class="review-dot"></span>{esc(review_label)}</span>
      <button class="theme-toggle" id="theme-toggle" type="button" aria-label="Switch to dark theme">
        <svg class="icon icon-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>
        <svg class="icon icon-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5 8.5 8.5 0 1 0 20.5 14.5z"/></svg>
        <span class="theme-label">Dark</span>
      </button>
    </div>
  </div>
</header>

<div class="app-shell">
  <aside class="sidebar" aria-label="Report contents">
    <div class="toc-title">Contents / 目录</div>
    <nav class="toc" aria-label="Sections">
      {toc}
    </nav>
    <div class="sidebar-foot">
      <strong>Read-only report</strong>
      <span>No total progress percentage. Round labels do not imply thread progress.</span>
    </div>
  </aside>

  <main class="main" id="main">
    <section class="hero" id="overview">
      <div class="hero-copy">
        <div class="eyebrow-row">
          <span class="chip accent">Retrospective research audit</span>
          <span class="chip">{esc(envelope["id"])} / v{esc(envelope["version"])}</span>
          <span class="chip">{esc(protocol["id"])} / v{esc(protocol["version"])}</span>
        </div>
        <h1>{esc(data["project"]["title"])}</h1>
        <p class="lede">逐轮重建研究状态，保留证据位置，显式标出不确定性。这里的标签是审计判断，不是科学真值。</p>
        <div class="status-callout {review_class}">
          <span class="callout-dot" aria-hidden="true"></span>
          <div><strong>{esc(review_label)}</strong>{esc(review_note)}</div>
        </div>
      </div>
      <aside class="snapshot-card" aria-label="Audit snapshot">
        <div class="snapshot-kicker">审计快照 / Audit snapshot</div>
        <div class="snapshot-lead">
          <span class="snapshot-number">{round_count}</span>
          <span class="snapshot-label">已审计轮次<small>Audited rounds</small></span>
        </div>
        <dl class="snapshot-facts">
          <div class="snapshot-fact"><dt>包络</dt><dd>{esc(envelope["id"])} / v{esc(envelope["version"])}</dd></div>
          <div class="snapshot-fact"><dt>协议</dt><dd>{esc(protocol["id"])} / v{esc(protocol["version"])}</dd></div>
          <div class="snapshot-fact"><dt>线程</dt><dd>{thread_count}</dd></div>
          <div class="snapshot-fact"><dt>主张</dt><dd>{claim_count}</dd></div>
          <div class="snapshot-fact"><dt>盲评</dt><dd>{blind_count}</dd></div>
          <div class="snapshot-fact"><dt>允许向未来延伸</dt><dd>{"是" if envelope["extends_future"] else "否"}</dd></div>
          <div class="snapshot-fact snapshot-verification is-{esc(verification_state)}"><dt>证据核验</dt><dd><a href="#verification">{esc(verification_label)}</a></dd></div>
        </dl>
      </aside>
    </section>

    {home_dashboard_html}
    {basic_facts_html}

    <div class="overview-claims">{claim_coverage_html}</div>

    <section class="section" id="scope">
      {scope_head}
      <div class="layout">
        <section class="card" aria-labelledby="envelope-title">
          <div class="card-head"><h3 id="envelope-title">{esc(envelope["name"])}</h3><span class="micro">Audit envelope</span></div>
          <p class="envelope-name">本轮审计的包络</p>
          <div class="envelope-note">目标与标签只在本包络内成立，不同包络和版本不合并。</div>
          <div class="kv">
            <div class="kv-row"><span>轮次数量</span><strong>{round_count}</strong></div>
            <div class="kv-row"><span>允许向未来延伸</span><strong>{"是" if envelope["extends_future"] else "否"}</strong></div>
            <div class="kv-row"><span>不同包络</span><strong>不合并</strong></div>
          </div>
          {round_sources_html}
        </section>
        <section class="card" aria-labelledby="goals-title">
          <div class="card-head"><h3 id="goals-title">目标状态</h3><span class="micro">Goals</span></div>
          {goal_block}
          {target_html}
        </section>
      </div>
    </section>

    <section class="section" id="effects">
      {effects_head}
      <section class="panel effect-panel" aria-labelledby="effect-count-title">
        <div class="panel-head"><h3 id="effect-count-title">主效果计数</h3><span class="panel-kicker">Counts and share of audited rounds</span></div>
        {ranking_html}
        <p class="panel-note">这些是轮次级标签，不分配给线程。线程进展只来自下方的主张记录。</p>
      </section>
      {timeline_html}
    </section>

    <section class="section" id="claims">
      {claims_head}
      {claims_html}
    </section>

    <section class="section" id="evolution">
      {evolution_head}
      {evolution_html}
    </section>

    <section class="section" id="blind">
      {blind_head}
      {blind_html}
    </section>

    <section class="section" id="threads">
      {threads_head}
      {_thread_matrix(effective)}
      <div class="legend"><span class="legend-item"><span class="legend-dot" style="background: var(--line-strong)"></span>节点只表示该轮涉及此线程；不表示深化、拓展或任何进展</span></div>
      {thread_claims_html}
    </section>

    <section class="section" id="ledger">
      {ledger_head}
      {controls_html}
      <div class="ledger">{rounds_block}</div>
    </section>

    <section class="section" id="protocol">
      {protocol_head}
      {protocol_html}
    </section>

    <footer>
      <span><strong>Roundweft</strong> · local report · v{esc(__version__)}</span>
      <span>{round_count} rounds · {thread_count} threads · {claim_count} claims · {blind_count} blind reviews · 证据核验：{esc(verification_label)} · no total progress percentage</span>
    </footer>
  </main>
</div>
{BODY_SCRIPT}
</body>
</html>
"""
