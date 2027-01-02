"""Render the Basic-mode mechanical observation report.

Basic mode makes no model calls.  This module formats an existing
mechanical observation record (see ``roundweft.observations``) as a
self-contained, offline HTML ledger.  It never adds semantic or effect
labels and never infers research meaning from the numbers it presents.

Public API
----------
``render_basic_report(observations, *, generated_at=None) -> str``

Section anchors
---------------
``#overview`` (cover), ``#summary``, ``#numeric-history``, ``#timeline``,
``#working-state``, ``#since-last-run``, ``#repetition``, ``#method`` and one
``#round-<id>`` per observed round.

Schema v0.2 additions are optional.  Tables may carry a ``matching`` object
(record identity via declared/inferred keys, content multiset, unmatched or
not applicable), and the record may carry ``working_state`` and
``since_last_run`` ChangeSet objects.  Records without them keep their older
rendering; no field is invented and no positional difference is presented as
an established numeric change.

Rendering is pure and deterministic: no clock, network, random numbers or
external assets are used.  ``generated_at`` overrides the timestamp shown
from the record; otherwise the record's ``generated_at`` is shown.
"""

from __future__ import annotations

from . import __version__

import html
import math
import re
from collections.abc import Mapping
from typing import Any

from .basic_style import CSS
from .round_history import render_round_history_html

BOUNDARY_TEXT = "Basic 不调用模型，不推断研究含义。"
SEMANTIC_ABSENT_TEXT = "语义层：未包含（Basic 未调用模型）"
SEMANTIC_INCLUDED_TEXT = "语义层：记录标记为包含（Basic 报告不展示语义判断）"
SECTION_ANCHORS = (
    "overview",
    "summary",
    "numeric-history",
    "timeline",
    "working-state",
    "since-last-run",
    "repetition",
    "method",
    "explicit-statements",
)
REPETITION_CAVEAT = (
    "重复候选只是机械信号，不是研究判断。复现、稳健性检查、否定结果、文档更新"
    "或证据阈值变化，都可能合法地没有文件变化，或重复出现相同文件与相同内容；"
    "候选不等于停滞、低效或重复劳动。"
)
EMPTY_ROUNDS_TEXT = (
    "观测记录中暂无轮次。没有轮次时不会生成任何文件、代码、结果表或重复候选结论。"
)
ORDER_DIFF_WARNING = "检测到记录位置差异，尚无法确定相同研究对象是否发生变化"
ORDER_ONLY_TEXT = "内容多重集一致，仅行顺序不同；不计为数值变化。"
UNMATCHED_TEXT = (
    "未建立可靠的记录身份匹配；按位置得到的差异未经确认，不计为已确认的数值变化，"
    "也不触发大表变动提示。"
)

MATCH_MODES = (
    "declared_key",
    "inferred_key",
    "content_multiset",
    "unmatched",
    "not_applicable",
)
MATCH_STATUSES = ("matched", "order_only", "unmatched", "not_applicable")
MATCH_MODE_LABELS = {
    "declared_key": "声明键匹配",
    "inferred_key": "推断键匹配",
    "content_multiset": "内容多重集比对",
    "unmatched": "未建立匹配",
    "not_applicable": "不适用",
}
MATCH_STATUS_LABELS = {
    "matched": ("已匹配", "Matched"),
    "order_only": ("仅顺序变化", "Order only"),
    "unmatched": ("未建立可靠匹配", "Unmatched"),
    "not_applicable": ("不适用", "Not applicable"),
}

WORKSPACE_STATUS_LABELS = {
    "clean": ("干净", "Clean"),
    "changed": ("有变化", "Changed"),
    "baseline_established": ("已建立基线", "Baseline established"),
    "unavailable": ("不可用", "Unavailable"),
}
WORKSPACE_KIND_LABELS = {
    "git_working_tree": ("Git 工作区（相对 HEAD）", "Git working tree"),
    "local_baseline": ("本地基线（上一次运行）", "Local baseline"),
}
WORKSPACE_BASE_LABELS = {
    "head": "HEAD",
    "previous_run": "上次 Basic 运行",
    "none": "无（首次运行）",
}
CHANGESET_SUMMARY_MAP = {
    "working": {
        "missing": (
            "观测记录未包含当前工作区状态（旧版记录或未采集）。"
            "缺少该视图时不推断未提交变化。"
        ),
        "clean": "相对 HEAD 没有可见文件变化。",
        "changed": "相对 HEAD 检测到可见文件差异；以下只列出机械差异，不判断未提交改动的意义。",
        "baseline_established": "已记录当前工作区基线；当前工作区视图不新增轮次。",
        "unavailable": (
            "当前工作区视图不可用。非 Git 项目没有 Git 工作树；"
            "请以「自上次监测以来」的本地基线为准。"
        ),
        "subject": "本次变更",
    },
    "since": {
        "missing": (
            "观测记录未包含自上次监测以来的本地基线比较（旧版记录或未采集）。"
            "缺少该视图时不推断上次运行以来的变化。"
        ),
        "clean": "相对上次监测的本地基线没有可见文件变化。",
        "changed": "相对上次监测的本地基线检测到可见文件差异；以下只列出机械差异。",
        "baseline_established": (
            "首次运行已建立本地基线；本次没有可比较的前次基线，不产生前后变化结论。"
        ),
        "unavailable": "自上次监测以来的本地基线比较不可用；本次不推断上次运行以来的变化。",
        "subject": "本次变更",
    },
}

KIND_ORDER = ("added", "modified", "removed", "renamed")
KIND_LABELS = {"added": "新增", "modified": "修改", "removed": "删除", "renamed": "重命名"}
KIND_SYMBOLS = {"added": "+", "modified": "~", "removed": "−", "renamed": "⇄"}

CATEGORY_LABELS = {
    "research_record": "研究记录",
    "code": "代码",
    "config": "配置",
    "result_table": "结果表",
    "figure": "图表",
    "archive": "归档",
    "media": "媒体",
    "raw": "原始数据",
    "binary": "二进制",
    "unknown": "未识别",
}
RESEARCH_CATEGORIES = {
    "research_record",
    "result_table",
    "figure",
    "raw",
    "code",
    "config",
}

CHANGE_LABELS = {
    "added": "新增",
    "modified": "修改",
    "removed": "删除",
    "renamed": "重命名",
    "unchanged": "未变",
    "order_only": "仅顺序变化",
    "unmatched": "未建立匹配",
    "structural": "结构变化",
    "schema_changed": "结构变化",
    "header_changed": "表头变化",
}
CHANGE_ALIASES = {
    "add": "added",
    "new": "added",
    "created": "added",
    "delete": "removed",
    "deleted": "removed",
    "change": "modified",
    "changed": "modified",
    "update": "modified",
    "updated": "modified",
    "rename": "renamed",
    "reorder": "order_only",
    "reordered": "order_only",
    "order-only": "order_only",
    "order_changed": "order_only",
    "position_only": "order_only",
    "same": "unchanged",
    "no_change": "unchanged",
}

DIRECTION_LABELS = {
    "increased": ("↑", "上升", "dir-up"),
    "decreased": ("↓", "下降", "dir-down"),
    "mixed": ("↕", "有升有降", "dir-mixed"),
    "unchanged": ("→", "未变", "dir-same"),
}
DIRECTION_ALIASES = {
    "increase": "increased",
    "up": "increased",
    "higher": "increased",
    "decrease": "decreased",
    "down": "decreased",
    "lower": "decreased",
    "same": "unchanged",
    "flat": "unchanged",
    "stable": "unchanged",
    "none": "unchanged",
    "both": "mixed",
}

METHOD_LABELS = {
    "git-history": "Git 历史对比",
    "git": "Git 历史对比",
    "declared": "声明的轮次清单",
    "round-paths": "轮次路径推断",
    "dated-workdirs": "按日期目录推断",
    "mtime": "文件修改时间推断",
}
NON_GIT_METHODS = {"declared", "round-paths", "dated-workdirs", "mtime"}
CONFIDENCE_LABELS = {"high": "高", "medium": "中", "low": "低"}
SOURCE_KIND_LABELS = {
    "git": "Git 提交",
    "declared": "声明文件",
    "round-path": "声明的轮次路径",
    "dated-workdir": "日期目录",
    "mtime": "文件修改时间",
}
NON_GIT_SOURCE_KINDS = {"declared", "round-path", "dated-workdir", "mtime"}

SIGNAL_LABELS = {
    "no_file_change": "没有文件变化",
    "docs_metadata_only": "仅文档或元数据变化",
    "no_research_artifacts": "没有研究材料变化",
    "exact_duplicate_content": "与先前轮次存在精确重复内容",
    "repeated_changed_file_set": "与先前轮次的变化文件集合相同",
}

FORMAT_LABELS = {
    "csv": "CSV",
    "tsv": "TSV",
    "tab": "TAB",
    "xlsx": "XLSX",
    "xlsm": "XLSM",
    "dta": "DTA",
    "xls": "XLS",
    "json": "JSON",
    "parquet": "Parquet",
    "feather": "Feather",
    "md": "Markdown",
    "txt": "TXT",
}

STATIC_RULES = (
    (
        "文件与代码",
        "文件与代码行统计来自记录中的 Git 差异或清单。非 Git 回退模式没有历史差异，"
        "只能列出现有文件与结构计数，不能当作前后变化；未记录的内容不会被补造。",
    ),
    (
        "结果表",
        "支持 CSV/TSV/TAB、XLSX/XLSM（仅第一个工作表，公式取缓存值）与 Stata DTA。"
        "数值只在表头与结构一致、且记录已比较的表格之间逐行、逐字段比较。新增、删除、"
        "表头变化、无法解析或超出大小限制的表格只记录结构或说明，不强行比较。",
    ),
    (
        "行匹配",
        "结果表逐行比较先使用声明键或自动推断的记录键；键不可靠时退回内容多重集比对。"
        "仅顺序变化表示内容多重集一致，变化行数按 0 计，不构成数值变化；未建立可靠匹配的"
        "表格只显示位置差异警告，位置差异不计为数值变化，也不触发大表变动提示。",
    ),
    (
        "重复候选",
        "重复候选由无文件变化、仅文档或元数据变化、无研究材料变化、精确重复内容、"
        "重复变化集合等机械信号触发。它不评价研究进展，也不表示研究停滞或低效。",
    ),
    (
        "大表变动",
        "只有记录同时给出前后行数，且变化行数达到 20 行，或变化占比至少 25% 且至少 5 行时，"
        "才用左侧色线标出「大表变动」。它只是版面提示，不是重要性判断。",
    ),
    (
        "工作区与基线",
        "「当前工作区」比较 Git HEAD 与当前可见文件；「自上次监测以来」比较上一次 Basic "
        "运行保存的本地基线与当前可见文件。两者都不是正式轮次，不进入轮次计数与历史数值"
        "变化；不可用或未记录时不做推断。",
    ),
    (
        "语义边界",
        "Basic 模式不调用模型、不做语义判断、不生成效果标签。本报告是离线、只读的"
        "机械观测，不替代人工审阅。",
    ),
)


# ---------------------------------------------------------------------------
# Small, pure helpers
# ---------------------------------------------------------------------------


def esc(value: Any) -> str:
    """HTML-escape any scalar (None becomes an empty string)."""

    return html.escape("" if value is None else str(value), quote=True)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _list(value: Any) -> list[Any]:
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def _plain(value: Any) -> str:
    """Render an arbitrary record value as a short, readable string."""

    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, Mapping):
        parts: list[str] = []
        for key, item in value.items():
            text = _plain(item)
            if not text:
                continue
            if key in {"name", "label", "description", "text", "message", "note", "ref", "id"}:
                parts.append(text)
            else:
                parts.append(f"{key}: {text}")
        return " · ".join(parts)
    if isinstance(value, (list, tuple)):
        return " · ".join(part for part in (_plain(item) for item in value) if part)
    return str(value).strip()


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, Mapping):
        return _plain(value)
    if isinstance(value, (list, tuple)):
        return _plain(value)
    if isinstance(value, bool):
        return "是" if value else "否"
    return str(value).strip()


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() not in {"", "false", "0", "no", "none", "null"}
    return bool(value)


def _int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            try:
                number = float(text)
            except ValueError:
                return None
            if math.isnan(number) or math.isinf(number):
                return None
            return int(number) if number.is_integer() else None
    return None


def _float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _format_number(value: Any) -> str:
    """Deterministic display for counts and numeric field values."""

    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, int):
        return str(value)
    number = _float(value)
    if number is None:
        return _text(value) or "—"
    if number == 0:
        return "0"
    if float(number).is_integer() and abs(number) < 1e15:
        return str(int(number))
    if abs(number) >= 1e12 or abs(number) < 1e-8:
        return f"{number:.6g}"
    return f"{number:.8f}".rstrip("0").rstrip(".")


def _ratio_percent(value: Any, changed_rows: Any = None, rows_before: Any = None) -> str:
    """Format a ratio as a percentage; accepts 0..1, percent numbers or strings."""

    pct: float | None = None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if not (math.isnan(number) or math.isinf(number)):
            pct = number * 100.0 if number <= 1 else number
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("%"):
            number = _float(text[:-1])
            pct = number
        else:
            number = _float(text)
            if number is not None:
                pct = number * 100.0 if number <= 1 else number
    if pct is None:
        rows = _int(rows_before)
        changed = _int(changed_rows)
        if rows and changed is not None:
            pct = 100.0 * changed / rows
    if pct is None:
        return "—"
    return f"{pct:.1f}%"


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


# ---------------------------------------------------------------------------
# Normalizers for the observation record (defensive against partial data)
# ---------------------------------------------------------------------------


def _normalize_files(raw: Any) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {kind: [] for kind in KIND_ORDER}
    if not isinstance(raw, Mapping):
        return result
    for kind in ("added", "modified", "removed"):
        for item in _list(raw.get(kind)):
            if isinstance(item, Mapping):
                path = _text(item.get("path") or item.get("file") or item.get("name"))
                category = _text(item.get("category") or item.get("group"))
            else:
                path = _text(item)
                category = ""
            if path:
                result[kind].append(
                    {
                        "kind": kind,
                        "path": path,
                        "from": None,
                        "to": None,
                        "category": category,
                        "key": path,
                    }
                )
    for item in _list(raw.get("renamed")):
        category = ""
        if isinstance(item, Mapping):
            frm = _text(
                item.get("from")
                or item.get("old")
                or item.get("source")
                or item.get("path")
            )
            to = _text(
                item.get("to")
                or item.get("new")
                or item.get("target")
                or item.get("destination")
            )
            category = _text(item.get("category") or item.get("group"))
            if not frm and not to:
                continue
            path = f"{frm} → {to}" if frm and to else (frm or to)
            frm = frm or None
            to = to or None
        else:
            path = _text(item)
            frm = None
            to = None
            if not path:
                continue
        result["renamed"].append(
            {
                "kind": "renamed",
                "path": path,
                "from": frm,
                "to": to,
                "category": category,
                "key": path,
            }
        )
    return result


def _normalize_categories(raw: Any) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []

    def paths_from(value: Any) -> list[str]:
        paths: list[str] = []
        for item in _list(value):
            if isinstance(item, Mapping):
                path = _text(
                    item.get("path") or item.get("file") or item.get("name")
                )
                if not path and (item.get("from") or item.get("to")):
                    frm = _text(item.get("from"))
                    to = _text(item.get("to"))
                    path = f"{frm} → {to}" if frm and to else (frm or to)
            else:
                path = _text(item)
            if path:
                paths.append(path)
        return paths

    def add_group(name: Any, value: Any) -> None:
        key = _text(name)
        if not key:
            return
        count: int | None = None
        paths: list[str] = []
        if isinstance(value, Mapping):
            for count_key in ("count", "total", "n"):
                if count_key in value and _int(value.get(count_key)) is not None:
                    count = _int(value.get(count_key))
                    break
            paths = paths_from(
                value.get("paths")
                if value.get("paths") is not None
                else value.get("files")
                if value.get("files") is not None
                else value.get("items")
            )
        elif isinstance(value, (list, tuple)):
            paths = paths_from(value)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            count = _int(value)
        groups.append({"name": key, "count": count, "paths": paths})

    if isinstance(raw, Mapping):
        for name, value in raw.items():
            add_group(name, value)
    elif isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, Mapping):
                add_group(
                    item.get("name") or item.get("category") or item.get("id"),
                    item,
                )
            else:
                add_group(item, None)
    return groups


def _normalize_code(raw: Any) -> dict[str, int | None] | None:
    if not isinstance(raw, Mapping):
        return None
    aliases = {
        "changed_files": ("changed_files", "files_changed", "changed_count"),
        "added_lines": ("added_lines", "lines_added", "insertions"),
        "removed_lines": ("removed_lines", "lines_removed", "deletions"),
    }
    result: dict[str, int | None] = {}
    found = False
    for output, keys in aliases.items():
        for key in keys:
            if key in raw:
                found = True
                result[output] = _int(raw.get(key))
                break
        else:
            result[output] = None
    if not found:
        return None
    return result


def _normalize_repetition(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    signals: list[dict[str, str]] = []
    for item in _list(raw.get("signals")):
        if isinstance(item, Mapping):
            code = _text(
                item.get("code")
                or item.get("signal")
                or item.get("id")
                or item.get("name")
            )
            label = _text(
                item.get("label")
                or item.get("description")
                or item.get("text")
                or item.get("detail")
            )
        else:
            code = _text(item)
            label = ""
        if code or label:
            signals.append({"code": code, "label": label})
    exact = [
        _text(path)
        for path in _list(raw.get("exact_duplicate_files"))
        if _text(path)
    ]
    return {
        "candidate": _truthy(raw.get("candidate")),
        "signals": signals,
        "exact_duplicate_files": _dedupe(exact),
        "note": _text(raw.get("note")),
    }


def _normalize_field(item: Any) -> dict[str, Any] | None:
    if isinstance(item, Mapping):
        name = _text(
            item.get("name") or item.get("field") or item.get("column")
        )
        if not name:
            return None
        return {
            "name": name,
            "changed": _truthy(item.get("changed"))
            if "changed" in item
            else None,
            "numeric_changed": _truthy(item.get("numeric_changed"))
            if "numeric_changed" in item
            else None,
            "mean_before": item.get("mean_before"),
            "mean_after": item.get("mean_after"),
            "median_before": item.get("median_before"),
            "median_after": item.get("median_after"),
            "direction": _text(item.get("direction")),
            "values_increased": _int(item.get("values_increased")),
            "values_decreased": _int(item.get("values_decreased")),
            "min_delta": item.get("min_delta"),
            "max_delta": item.get("max_delta"),
        }
    name = _text(item)
    if not name:
        return None
    return {
        "name": name,
        "changed": True,
        "numeric_changed": None,
        "mean_before": None,
        "mean_after": None,
        "median_before": None,
        "median_after": None,
        "direction": "",
        "values_increased": None,
        "values_decreased": None,
        "min_delta": None,
        "max_delta": None,
    }


def _name_list(value: Any) -> list[str]:
    """Normalize a field/column list given as strings, mappings or a mapping."""

    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, str):
        return _dedupe(
            [part for part in re.split(r"[,，、;；\s]+", value.strip()) if part]
        )
    if isinstance(value, Mapping):
        name = _text(value.get("name") or value.get("field") or value.get("column"))
        if name:
            return [name]
        return _dedupe([_text(key) for key in value.keys() if _text(key)])
    if isinstance(value, (list, tuple)):
        names: list[str] = []
        for item in value:
            names.extend(_name_list(item))
        return _dedupe(names)
    text = _text(value)
    return [text] if text else []


def _optional_bool(value: Any) -> bool | None:
    if value is None or isinstance(value, bool):
        return value if isinstance(value, bool) else None
    if isinstance(value, str) and value.strip().lower() in {
        "",
        "null",
        "none",
        "unknown",
        "n/a",
        "na",
    }:
        return None
    return _truthy(value)


def _normalize_matching(raw: Any) -> dict[str, Any] | None:
    """Normalize the optional v0.2 table ``matching`` object.

    Missing or unusable objects return ``None`` so older tables keep their
    previous rendering.  A partial object is accepted and its missing
    status/mode/reliability is derived conservatively (unknown means no
    established identity, never an established change).
    """

    if isinstance(raw, str):
        token = raw.strip().lower().replace("-", "_").replace(" ", "_")
        if token in MATCH_MODES:
            raw = {"mode": token}
        elif token in MATCH_STATUSES:
            raw = {"status": token}
        else:
            return None
    if not isinstance(raw, Mapping):
        return None
    keys = (
        "mode",
        "status",
        "key_columns",
        "key_source",
        "reliable",
        "order_changed",
        "rows_matched",
        "rows_unmatched_before",
        "rows_unmatched_after",
        "positional_diff_rows",
        "positional_changed_fields",
        "note",
    )
    if not any(key in raw for key in keys):
        return None

    def token(value: Any) -> str:
        return _text(value).strip().lower().replace("-", "_").replace(" ", "_")

    mode_raw = token(raw.get("mode"))
    mode = mode_raw if mode_raw in MATCH_MODES else ""
    status_raw = token(raw.get("status"))
    status = status_raw if status_raw in MATCH_STATUSES else ""
    order_changed = _optional_bool(raw.get("order_changed"))
    reliable = _optional_bool(raw.get("reliable"))

    if not status:
        if mode in {"declared_key", "inferred_key"}:
            status = "matched"
        elif mode == "content_multiset":
            if order_changed:
                status = "order_only"
            elif _int(raw.get("rows_unmatched_before")) or _int(
                raw.get("rows_unmatched_after")
            ):
                status = "unmatched"
            elif order_changed is False:
                status = "matched"
            else:
                # Without an explicit order flag the content comparison does
                # not establish record identity; stay conservative.
                status = "unmatched"
        elif mode == "unmatched":
            status = "unmatched"
        elif mode == "not_applicable":
            status = "not_applicable"
        elif reliable is False:
            status = "unmatched"
    if not mode:
        if status == "unmatched":
            mode = "unmatched"
        elif status == "not_applicable":
            mode = "not_applicable"
    if not mode and not status:
        return None
    if order_changed is None and status == "order_only":
        order_changed = True
    if reliable is None:
        reliable = status in {"matched", "order_only"}

    key_source_raw = token(raw.get("key_source"))
    key_source = key_source_raw if key_source_raw in {"declared", "inferred"} else None
    if key_source is None:
        if mode == "declared_key":
            key_source = "declared"
        elif mode == "inferred_key":
            key_source = "inferred"

    return {
        "mode": mode,
        "status": status,
        "key_columns": _name_list(raw.get("key_columns")),
        "key_source": key_source,
        "reliable": bool(reliable),
        "order_changed": order_changed,
        "rows_matched": _int(raw.get("rows_matched")),
        "rows_unmatched_before": _int(raw.get("rows_unmatched_before")),
        "rows_unmatched_after": _int(raw.get("rows_unmatched_after")),
        "positional_diff_rows": _int(raw.get("positional_diff_rows")),
        "positional_changed_fields": _name_list(raw.get("positional_changed_fields")),
        "note": _text(raw.get("note")),
    }


def _normalize_table(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    fields = [
        field
        for field in (_normalize_field(item) for item in _list(raw.get("fields")))
        if field is not None
    ]
    path = _text(raw.get("path") or raw.get("file") or raw.get("name")) or "未命名表格"
    return {
        "path": path,
        "change": _text(raw.get("change") or raw.get("status")),
        "format": _text(raw.get("format") or raw.get("table_format") or raw.get("type")),
        "rows_before": _int(raw.get("rows_before")),
        "rows_after": _int(raw.get("rows_after")),
        "columns_before": _int(raw.get("columns_before")),
        "columns_after": _int(raw.get("columns_after")),
        "changed_rows": _int(raw.get("changed_rows")),
        "changed_rows_ratio": _float(raw.get("changed_rows_ratio")),
        "changed_fields_raw": raw.get("changed_fields"),
        "fields": fields,
        "rows_added": _int(raw.get("rows_added")),
        "rows_removed": _int(raw.get("rows_removed")),
        "note": _text(raw.get("note")),
        "matching": _normalize_matching(raw.get("matching")),
    }


def _ref_value(raw: Any) -> dict[str, str]:
    if isinstance(raw, Mapping):
        return {
            "kind": _text(raw.get("kind")),
            "ref": _text(raw.get("ref") or raw.get("commit") or raw.get("sha") or raw.get("id") or raw.get("path")),
            "date": _text(raw.get("date")),
            "subject": _text(raw.get("subject") or raw.get("title") or raw.get("message")),
        }
    text = _text(raw)
    return {"kind": "", "ref": text, "date": "", "subject": ""}


def _normalize_source(raw: Mapping[str, Any]) -> dict[str, str]:
    if "source" in raw and raw.get("source") is not None:
        return _ref_value(raw.get("source"))
    for key in ("source_ref", "commit", "commit_hash", "source_commit", "source_path"):
        if key in raw and raw.get(key) not in (None, ""):
            return {"kind": "", "ref": _text(raw.get(key)), "date": "", "subject": ""}
    return {"kind": "", "ref": "", "date": "", "subject": ""}


def _normalize_parent(raw: Mapping[str, Any]) -> dict[str, Any]:
    present = "parent" in raw
    value = raw.get("parent")
    if isinstance(value, Mapping):
        ref = _text(value.get("ref") or value.get("commit") or value.get("sha") or value.get("id"))
        return {"present": True, "ref": ref, "date": _text(value.get("date")), "subject": _text(value.get("subject") or value.get("title"))}
    if value not in (None, ""):
        return {"present": True, "ref": _text(value), "date": "", "subject": ""}
    return {"present": present, "ref": "", "date": "", "subject": ""}


def _anchor_token(round_id: str, index: int) -> str:
    token = re.sub(r"[^A-Za-z0-9_.-]+", "-", round_id).strip("-.")
    return token or f"{index:02d}"


def _build_round_views(observations: Mapping[str, Any]) -> list[dict[str, Any]]:
    views: list[dict[str, Any]] = []
    used_anchors: set[str] = set()
    for index, raw in enumerate(_list(observations.get("rounds")), 1):
        if not isinstance(raw, Mapping):
            raw = {}
        round_id = _text(raw.get("id")) or f"{index:02d}"
        token = _anchor_token(round_id, index)
        anchor = f"round-{token}"
        suffix = 2
        while anchor in used_anchors:
            anchor = f"round-{token}-{suffix}"
            suffix += 1
        used_anchors.add(anchor)
        source = _normalize_source(raw)
        parent = _normalize_parent(raw)
        date = _text(raw.get("date")) or source["date"]
        title = _text(raw.get("title")) or f"第 {round_id} 轮"
        tables = [
            table
            for table in (_normalize_table(item) for item in _list(raw.get("tables")))
            if table is not None
        ]
        views.append(
            {
                "index": index,
                "rid": round_id,
                "anchor": anchor,
                "title": title,
                "date": date,
                "source": source,
                "parent": parent,
                "files": _normalize_files(raw.get("files")),
                "categories": _normalize_categories(raw.get("categories")),
                "code": _normalize_code(raw.get("code")),
                "tables": tables,
                "repetition": _normalize_repetition(raw.get("repetition")),
                "notes": [_text(note) for note in _list(raw.get("notes")) if _text(note)],
                "statements": raw.get("statements"),
            }
        )
    return views


# ---------------------------------------------------------------------------
# Table / field analysis helpers (mechanical only)
# ---------------------------------------------------------------------------


def _change_key(change: Any) -> str:
    raw = _text(change).lower()
    return CHANGE_ALIASES.get(raw, raw)


def _change_label(change: Any) -> str:
    key = _change_key(change)
    return CHANGE_LABELS.get(key, _text(change))


def _change_class(change: Any) -> str:
    key = _change_key(change)
    if key in {"added", "removed", "modified", "renamed"}:
        return f"badge-change-{key}"
    if key in {"structural", "schema_changed", "header_changed"}:
        return "badge-change-structural"
    return ""


def _format_label(fmt: str) -> str:
    key = fmt.strip().lower()
    return FORMAT_LABELS.get(key, fmt.strip())


def _matching_state(table: Mapping[str, Any]) -> str:
    """Return the mechanical matching state of a table.

    ``""`` means the table has no usable matching object (older records or
    malformed data): callers then keep the legacy rendering.  ``matched`` and
    ``order_only`` are reliable; ``unmatched`` means no record identity was
    established and positional differences must not be treated as changes.
    """

    matching = table.get("matching")
    if not isinstance(matching, Mapping):
        return ""
    mode = matching.get("mode") or ""
    status = matching.get("status") or ""
    if status == "not_applicable" or (not status and mode == "not_applicable"):
        return "not_applicable"
    if status == "order_only":
        return "order_only"
    if mode == "unmatched":
        return "unmatched"
    if status == "unmatched":
        return "unmatched"
    if status == "matched":
        if mode == "content_multiset" and (
            table.get("rows_added") or table.get("rows_removed")
        ):
            return "unmatched"
        if matching.get("reliable") is False:
            return "unmatched"
        if (matching.get("order_changed") is True
                and table.get("changed_rows") == 0
                and not table.get("rows_added") and not table.get("rows_removed")):
            return "order_only"
        return "matched"
    if mode == "content_multiset":
        if matching.get("order_changed") is True:
            return "order_only"
        if (
            matching.get("rows_unmatched_before") is not None
            and _int(matching.get("rows_unmatched_before"))
        ) or (
            matching.get("rows_unmatched_after") is not None
            and _int(matching.get("rows_unmatched_after"))
        ):
            return "unmatched"
        if table.get("rows_added") or table.get("rows_removed"):
            return "unmatched"
        return "matched"
    if mode in {"declared_key", "inferred_key"}:
        return "matched" if matching.get("reliable") is not False else "unmatched"
    if matching.get("reliable") is False:
        return "unmatched"
    return ""


def _row_diff_counts(table: Mapping[str, Any]) -> tuple[int | None, int | None]:
    """Added/removed row counts from the table, falling back to key matching."""

    matching = table.get("matching") if isinstance(table.get("matching"), Mapping) else {}
    added = table.get("rows_added")
    if added is None:
        added = matching.get("rows_unmatched_after")
    removed = table.get("rows_removed")
    if removed is None:
        removed = matching.get("rows_unmatched_before")
    return _int(added), _int(removed)


def _has_metrics(field: Mapping[str, Any]) -> bool:
    return any(
        field.get(key) is not None
        for key in (
            "mean_before",
            "mean_after",
            "median_before",
            "median_after",
            "values_increased",
            "values_decreased",
            "min_delta",
            "max_delta",
        )
    )


def _field_numeric_changed(field: Mapping[str, Any]) -> bool:
    if field.get("numeric_changed") is not None:
        return bool(field["numeric_changed"])
    for before_key, after_key in (
        ("mean_before", "mean_after"),
        ("median_before", "median_after"),
    ):
        before = _float(field.get(before_key))
        after = _float(field.get(after_key))
        if before is not None and after is not None and before != after:
            return True
    if (field.get("values_increased") or 0) > 0 or (field.get("values_decreased") or 0) > 0:
        return True
    if field.get("min_delta") is not None or field.get("max_delta") is not None:
        return True
    direction = DIRECTION_ALIASES.get(
        _text(field.get("direction")).lower(), _text(field.get("direction")).lower()
    )
    return direction in {"increased", "decreased", "mixed"}


def _field_is_changed(field: Mapping[str, Any]) -> bool:
    if field.get("changed") is not None or field.get("numeric_changed") is not None:
        if field.get("changed") is True or field.get("numeric_changed") is True:
            return True
        if field.get("changed") is False or field.get("numeric_changed") is False:
            return False
    if _field_numeric_changed(field):
        return True
    if _has_metrics(field):
        return True
    raw = _text(field.get("direction")).lower()
    direction = DIRECTION_ALIASES.get(raw, raw)
    return direction not in {"", "unchanged"}


def _raw_changed_field_names(table: Mapping[str, Any]) -> list[str]:
    raw = table.get("changed_fields_raw")
    names: list[str] = []
    if isinstance(raw, Mapping):
        names = [_text(key) for key in raw.keys()]
    elif isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, Mapping):
                name = _text(item.get("name") or item.get("field") or item.get("column"))
            else:
                name = _text(item)
            if name:
                names.append(name)
    elif isinstance(raw, str):
        names = [_text(raw)] if _text(raw) else []
    return _dedupe(names)


def _changed_field_names(table: Mapping[str, Any]) -> list[str]:
    names = [
        field["name"] for field in table.get("fields", []) if _field_is_changed(field)
    ]
    names = _dedupe(names)
    if names:
        return names
    return _raw_changed_field_names(table)


def _raw_changed_field_count(table: Mapping[str, Any]) -> int | None:
    raw = table.get("changed_fields_raw")
    if isinstance(raw, bool):
        return None
    return _int(raw) if not isinstance(raw, (list, tuple, Mapping, str)) else None


def _selected_fields(table: Mapping[str, Any]) -> list[dict[str, Any]]:
    if _matching_state(table) in {"order_only", "unmatched"}:
        return []
    fields = table.get("fields", [])
    if not fields:
        return []
    selected = [field for field in fields if _field_is_changed(field)]
    if selected:
        return selected
    names = _raw_changed_field_names(table)
    if names:
        wanted = set(names)
        matched = [field for field in fields if field["name"] in wanted]
        if matched:
            return matched
    if _table_has_any_change(table) or _table_has_numeric_change(table):
        with_metrics = [field for field in fields if _has_metrics(field)]
        if with_metrics:
            return with_metrics
    return []


def _table_has_numeric_change(table: Mapping[str, Any]) -> bool:
    if _matching_state(table) in {"order_only", "unmatched", "not_applicable"}:
        return False
    return any(_field_numeric_changed(field) for field in table.get("fields", []))


def _table_has_any_change(table: Mapping[str, Any]) -> bool:
    # Order-only and unmatched tables are recorded mechanical differences even
    # when no established changed row exists; they belong in the ledger (with
    # their warnings), but never in numeric counts.
    if _matching_state(table) in {"order_only", "unmatched"}:
        return True
    key = _change_key(table.get("change"))
    if key and key not in {"unchanged", "same", "none", "present"}:
        return True
    before_rows = table.get("rows_before")
    after_rows = table.get("rows_after")
    if before_rows is not None or after_rows is not None:
        if before_rows != after_rows:
            return True
    if table.get("columns_before") != table.get("columns_after"):
        return True
    if (table.get("changed_rows") or 0) > 0:
        return True
    if (table.get("rows_added") or 0) > 0 or (table.get("rows_removed") or 0) > 0:
        return True
    if _changed_field_names(table):
        return True
    if _raw_changed_field_count(table):
        return True
    return any(_field_is_changed(field) for field in table.get("fields", []))


def _table_is_notable(table: Mapping[str, Any]) -> bool:
    """Mechanical layout highlight for large row-level table movements.

    Requires before and after row counts (so added/removed tables are not
    treated as row movements), at least 20 changed rows, or a changed-row
    share of at least 25% with at least 5 changed rows.
    """

    if _matching_state(table) in {"order_only", "unmatched", "not_applicable"}:
        return False
    before_rows = table.get("rows_before")
    after_rows = table.get("rows_after")
    if before_rows is None or after_rows is None or before_rows <= 0:
        return False
    changed = table.get("changed_rows")
    if changed is None:
        return False
    if changed >= 20:
        return True
    ratio = table.get("changed_rows_ratio")
    if ratio is None and changed is not None:
        ratio = changed / before_rows
    return changed >= 5 and ratio is not None and ratio >= 0.25


# ---------------------------------------------------------------------------
# Summary resolution
# ---------------------------------------------------------------------------


_MISSING = object()


def _extract_ids(value: Any) -> tuple[list[str] | None, int | None]:
    """Return (round ids if enumerable, explicit count if provided)."""

    if value is None or isinstance(value, bool):
        return None, None
    if isinstance(value, (int, float)):
        return None, _int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return [], 0
        return [part for part in re.split(r"[,，\s]+", text) if part], None
    if isinstance(value, Mapping):
        ids: list[str] | None = None
        count: int | None = None
        for key in ("round_ids", "ids", "rounds", "items"):
            if key in value:
                ids, nested_count = _extract_ids(value[key])
                if count is None:
                    count = nested_count
                break
        for key in ("count", "total", "n"):
            if key in value and _int(value.get(key)) is not None:
                count = _int(value.get(key))
                break
        if ids is None and count is None:
            ids = [str(key) for key in value.keys()]
        return ids, count
    if isinstance(value, (list, tuple, set)):
        ids = []
        for item in value:
            if isinstance(item, Mapping):
                rid = _text(
                    item.get("round_id")
                    or item.get("roundId")
                    or item.get("id")
                    or item.get("round")
                )
                if rid:
                    ids.append(rid)
            else:
                rid = _text(item)
                if rid:
                    ids.append(rid)
        return ids, len(ids)
    return None, None


def _resolve_ids(
    summary: Mapping[str, Any],
    key: str,
    aliases: tuple[str, ...],
    computed: list[str],
) -> dict[str, Any]:
    raw: Any = _MISSING
    for candidate in (key, *aliases):
        if candidate in summary:
            raw = summary[candidate]
            break
    if raw is _MISSING:
        ids, count = None, None
    else:
        ids, count = _extract_ids(raw)
    if ids is None:
        ids = list(computed)
        if count is None:
            count = len(ids)
    else:
        ids = _dedupe(ids)
        if count is None:
            count = len(ids)
    return {"ids": ids, "count": int(count) if count is not None else len(ids)}


def _coerce_count(value: Any, fallback: int) -> int:
    if value is None or isinstance(value, bool):
        return fallback
    if isinstance(value, (list, tuple, set)):
        return len(value)
    if isinstance(value, Mapping):
        for key in ("count", "total", "n"):
            if key in value and _int(value.get(key)) is not None:
                return int(value[key])
        return fallback
    number = _int(value)
    return fallback if number is None else number


def _round_file_total(view: Mapping[str, Any]) -> int:
    return sum(len(view["files"][kind]) for kind in KIND_ORDER)


def _round_research_changed(view: Mapping[str, Any]) -> bool:
    entries = [entry for kind in KIND_ORDER for entry in view["files"][kind]]
    categories = view["categories"]
    for category in categories:
        if category["name"] in RESEARCH_CATEGORIES and (
            (category["count"] or 0) > 0 or category["paths"]
        ):
            return True
    if any(entry.get("category") in RESEARCH_CATEGORIES for entry in entries):
        return True
    has_category_info = bool(categories) or any(entry.get("category") for entry in entries)
    return bool(entries) and not has_category_info


def _round_has_code_changes(view: Mapping[str, Any]) -> bool:
    code = view["code"]
    if not code:
        return False
    return any(
        (code.get(key) or 0) > 0
        for key in ("changed_files", "added_lines", "removed_lines")
    )


def _round_has_table_changes(view: Mapping[str, Any]) -> bool:
    return any(_table_has_any_change(table) for table in view["tables"])


def _round_has_numeric_changes(view: Mapping[str, Any]) -> bool:
    return any(_table_has_numeric_change(table) for table in view["tables"])


def _round_is_candidate(view: Mapping[str, Any]) -> bool:
    return bool(view["repetition"] and view["repetition"]["candidate"])


def _computed_numeric_totals(views: list[Mapping[str, Any]]) -> dict[str, int]:
    tables = 0
    rows = 0
    fields = 0
    rows_added = 0
    rows_removed = 0
    for view in views:
        for table in view["tables"]:
            if not _table_has_numeric_change(table):
                continue
            tables += 1
            fields += sum(
                1 for field in table["fields"] if _field_numeric_changed(field)
            )
            if table.get("changed_rows") is not None:
                rows += table["changed_rows"]
            if table.get("rows_added") is not None:
                rows_added += table["rows_added"]
            if table.get("rows_removed") is not None:
                rows_removed += table["rows_removed"]
    return {
        "tables": tables,
        "rows": rows,
        "fields": fields,
        "rows_added": rows_added,
        "rows_removed": rows_removed,
    }


def _resolve_file_counts(
    summary: Mapping[str, Any], views: list[Mapping[str, Any]]
) -> dict[str, int]:
    computed = {kind: 0 for kind in KIND_ORDER}
    for view in views:
        for kind in KIND_ORDER:
            computed[kind] += len(view["files"][kind])
    raw = summary.get("file_change_counts")
    mapping = raw if isinstance(raw, Mapping) else {}
    result: dict[str, int] = {}
    for kind in KIND_ORDER:
        value = None
        for candidate in (kind, f"{kind}_files", f"files_{kind}"):
            if candidate in mapping:
                value = mapping[candidate]
                break
            if candidate in summary:
                value = summary[candidate]
                break
        result[kind] = _coerce_count(value, computed[kind])
    total = _int(mapping.get("total")) if "total" in mapping else None
    if total is None:
        for candidate in ("file_changes_total", "total_file_changes"):
            if candidate in summary:
                total = _int(summary[candidate])
                break
    result["total"] = total if total is not None else sum(result[kind] for kind in KIND_ORDER)
    return result


def _resolve_numeric_totals(
    summary: Mapping[str, Any], views: list[Mapping[str, Any]]
) -> dict[str, int]:
    computed = _computed_numeric_totals(views)
    matching_present = any(
        isinstance(table.get("matching"), Mapping)
        for view in views
        for table in view["tables"]
    )
    if matching_present:
        # v0.2 reliability: never let a stale/unqualified summary count
        # position-only or unmatched differences as numeric change.
        return computed
    raw = (
        summary.get("numeric_change_totals")
        or summary.get("numeric_totals")
        or summary.get("numeric_changes")
    )
    mapping = raw if isinstance(raw, Mapping) else {}

    def pick(keys: tuple[str, ...], default: int) -> int:
        for key in keys:
            if key in mapping and _int(mapping[key]) is not None:
                return int(mapping[key])  # type: ignore[arg-type]
            if key in summary and _int(summary[key]) is not None:
                return int(summary[key])  # type: ignore[arg-type]
        return default

    return {
        "tables": pick(("tables", "changed_tables", "numeric_tables"), computed["tables"]),
        "rows": pick(("rows", "changed_rows", "numeric_rows"), computed["rows"]),
        "fields": pick(("fields", "changed_fields", "numeric_fields"), computed["fields"]),
        "rows_added": pick(("rows_added",), computed["rows_added"]),
        "rows_removed": pick(("rows_removed",), computed["rows_removed"]),
    }


def _resolve_table_totals(
    summary: Mapping[str, Any], views: list[Mapping[str, Any]]
) -> dict[str, int]:
    computed = {"changed_rows": 0, "rows_added": 0, "rows_removed": 0}
    matching_present = False
    for view in views:
        for table in view["tables"]:
            if isinstance(table.get("matching"), Mapping):
                matching_present = True
            state = _matching_state(table)
            if state == "unmatched":
                # Positional differences are not established table changes.
                continue
            if state == "order_only":
                # Content multiset is equal; only ordering differs.
                continue
            for key in ("changed_rows", "rows_added", "rows_removed"):
                value = table.get(key)
                if value is not None:
                    computed[key] += value
    if matching_present:
        # Recompute rather than trusting totals that may include unverified
        # multiset rows from unmatched tables.
        return computed
    raw = (
        summary.get("table_change_totals")
        or summary.get("table_totals")
        or summary.get("table_changes")
    )
    mapping = raw if isinstance(raw, Mapping) else {}
    result: dict[str, int] = {}
    for output, keys in (
        ("changed_rows", ("changed_rows", "rows", "changed")),
        ("rows_added", ("rows_added", "added")),
        ("rows_removed", ("rows_removed", "removed")),
    ):
        value = None
        for key in keys:
            if key in mapping and _int(mapping[key]) is not None:
                value = int(mapping[key])
                break
            if key in summary and _int(summary[key]) is not None:
                value = int(summary[key])
                break
        result[output] = computed[output] if value is None else value
    return result


def _matching_counts(tables: list[Mapping[str, Any]] | tuple[Any, ...]) -> dict[str, Any]:
    modes = {mode: 0 for mode in MATCH_MODES}
    states = {status: 0 for status in MATCH_STATUSES}
    present = 0
    for table in tables:
        if not isinstance(table, Mapping):
            continue
        matching = table.get("matching")
        if not isinstance(matching, Mapping):
            continue
        present += 1
        mode = matching.get("mode") or ""
        if mode in modes:
            modes[mode] += 1
        state = _matching_state(table)
        if state in states:
            states[state] += 1
    return {"present": present, "modes": modes, "states": states}


def _resolve_matching_totals(
    summary: Mapping[str, Any], tables: list[Mapping[str, Any]]
) -> dict[str, Any]:
    """Resolve row-matching counts from the summary and the tables themselves."""

    computed = _matching_counts(tables)
    raw = summary.get("row_matching_totals")
    mapping = raw if isinstance(raw, Mapping) else {}
    modes: dict[str, int] = {}
    for mode in MATCH_MODES:
        value = _int(mapping.get(mode)) if mode in mapping else None
        modes[mode] = computed["modes"][mode] if value is None else value
    if computed["present"]:
        states = dict(computed["states"])
        # A mode of ``unmatched`` is always an unreliable match, even if a
        # malformed record pairs it with another status.
        states["unmatched"] = max(states["unmatched"], modes["unmatched"])
        states["not_applicable"] = max(
            states["not_applicable"], modes["not_applicable"]
        )
    else:
        # Summary-only records (no table rows) still surface their counts.
        states = {
            "matched": modes["declared_key"] + modes["inferred_key"],
            "order_only": 0,
            "unmatched": modes["unmatched"],
            "not_applicable": modes["not_applicable"],
        }
    order_only = _int(mapping.get("order_only")) if "order_only" in mapping else None
    if order_only is not None:
        states["order_only"] = max(states["order_only"], order_only)
    present = computed["present"] > 0 or isinstance(raw, Mapping)
    return {
        "present": present,
        "tables": computed["present"],
        "modes": modes,
        "states": states,
    }


def _resolve_changeset_ids(
    summary: Mapping[str, Any],
    key: str,
    aliases: tuple[str, ...],
    computed: list[str],
) -> dict[str, Any]:
    """Like ``_resolve_ids`` but the union keeps warnings visible."""

    resolved = _resolve_ids(summary, key, aliases, computed)
    resolved["ids"] = _dedupe(list(resolved["ids"]) + computed)
    resolved["count"] = max(len(resolved["ids"]), resolved["count"])
    return resolved


def _resolve_summary(
    summary_raw: Any, views: list[Mapping[str, Any]]
) -> dict[str, Any]:
    summary = _mapping(summary_raw)
    round_count = _int(summary.get("round_count"))
    if round_count is None:
        round_count = len(views)

    research_ids = [
        view["rid"] for view in views if _round_research_changed(view)
    ]
    code_ids = [view["rid"] for view in views if _round_has_code_changes(view)]
    table_ids = [view["rid"] for view in views if _round_has_table_changes(view)]
    numeric_ids = [view["rid"] for view in views if _round_has_numeric_changes(view)]
    candidate_ids = [view["rid"] for view in views if _round_is_candidate(view)]

    research = _resolve_ids(
        summary,
        "rounds_with_research_changes",
        ("research_rounds", "rounds_with_research"),
        research_ids,
    )
    code = _resolve_ids(
        summary,
        "rounds_with_code_changes",
        ("code_rounds", "rounds_with_code"),
        code_ids,
    )
    table = _resolve_ids(
        summary,
        "rounds_with_table_changes",
        ("table_rounds", "rounds_with_tables", "rounds_with_table"),
        table_ids,
    )
    numeric = _resolve_ids(
        summary,
        "rounds_with_numeric_changes",
        ("numeric_rounds", "rounds_with_numeric"),
        numeric_ids,
    )

    # Repetition ids are the union of the summary list and the round flags so
    # an older or partial summary cannot hide a candidate that a round records.
    repetition = _resolve_ids(
        summary,
        "repetition_candidate_ids",
        ("repetition_candidate_rounds", "repetition_candidates", "repetition_rounds"),
        candidate_ids,
    )
    repetition["ids"] = _dedupe(list(repetition["ids"]) + candidate_ids)
    if not repetition["ids"] and not repetition["count"]:
        repetition["count"] = len(repetition["ids"])
    elif repetition["ids"]:
        repetition["count"] = max(len(repetition["ids"]), repetition["count"])

    exact_duplicate_count = _int(summary.get("exact_duplicate_count"))
    if exact_duplicate_count is None:
        exact_duplicate_count = sum(
            len(view["repetition"]["exact_duplicate_files"])
            for view in views
            if view["repetition"]
        )

    inventory_ids = [
        view["rid"]
        for view in views
        if view["source"]["kind"] in NON_GIT_SOURCE_KINDS
    ]
    inventory_only = _resolve_ids(
        summary,
        "inventory_only_round_ids",
        ("inventory_rounds", "inventory_only"),
        inventory_ids,
    )

    all_tables = [table for view in views for table in view["tables"]]
    matching = _resolve_matching_totals(summary, all_tables)
    order_round_ids = [
        view["rid"]
        for view in views
        if any(
            (isinstance(table.get("matching"), Mapping)
             and table["matching"].get("order_changed") is True)
            or _matching_state(table) == "order_only"
            for table in view["tables"]
        )
    ]
    unmatched_round_ids = [
        view["rid"]
        for view in views
        if any(_matching_state(table) == "unmatched" for table in view["tables"])
    ]
    order_rounds = _resolve_changeset_ids(
        summary,
        "rounds_with_row_order_changes",
        ("row_order_rounds", "rounds_with_order_changes", "row_order_change_rounds"),
        order_round_ids,
    )
    unmatched_rounds = _resolve_changeset_ids(
        summary,
        "rounds_with_unmatched_tables",
        ("unmatched_table_rounds", "rounds_with_unmatched"),
        unmatched_round_ids,
    )
    if matching["tables"] == 0:
        # Summary-only records: when no table rows are available, surface the
        # round-level flags so the counts are not silently zero.
        if order_rounds["count"] and not matching["states"]["order_only"]:
            matching["states"]["order_only"] = int(order_rounds["count"])
        if unmatched_rounds["count"] and not matching["states"]["unmatched"]:
            matching["states"]["unmatched"] = int(unmatched_rounds["count"])
    matching_present = (
        matching["present"] or bool(order_rounds["count"]) or bool(unmatched_rounds["count"])
    )

    return {
        "round_count": round_count,
        "file_counts": _resolve_file_counts(summary, views),
        "research": research,
        "code": code,
        "table": table,
        "numeric": numeric,
        "repetition": repetition,
        "numeric_totals": _resolve_numeric_totals(summary, views),
        "table_totals": _resolve_table_totals(summary, views),
        "inventory_only": inventory_only,
        "exact_duplicate_count": exact_duplicate_count,
        "summary_limitations": [_text(item) for item in _list(summary.get("limitations")) if _text(item)],
        "matching": matching,
        "matching_present": matching_present,
        "order_rounds": order_rounds,
        "unmatched_rounds": unmatched_rounds,
    }


# ---------------------------------------------------------------------------
# ChangeSet normalization (working state and previous local baseline)
# ---------------------------------------------------------------------------


def _normalize_base(raw: Any) -> dict[str, str]:
    if isinstance(raw, Mapping):
        kind = _text(raw.get("kind")).strip().lower()
        return {
            "kind": kind if kind in {"head", "previous_run", "none"} else "",
            "ref": _text(
                raw.get("ref") or raw.get("commit") or raw.get("sha") or raw.get("id")
            ),
            "subject": _text(raw.get("subject") or raw.get("title") or raw.get("message")),
            "run_id": _text(raw.get("run_id") or raw.get("run")),
            "generated_at": _text(raw.get("generated_at") or raw.get("date")),
        }
    if raw not in (None, ""):
        return {
            "kind": "",
            "ref": _text(raw),
            "subject": "",
            "run_id": "",
            "generated_at": "",
        }
    return {
        "kind": "",
        "ref": "",
        "subject": "",
        "run_id": "",
        "generated_at": "",
    }


def _normalize_changeset(raw: Any) -> dict[str, Any] | None:
    """Normalize a top-level ``working_state``/``since_last_run`` ChangeSet.

    Returns ``None`` when the record does not carry the key at all (older
    records), so the report can show a missing-view note without inventing a
    status.  A present-but-malformed object degrades to ``unavailable``.
    """

    if not isinstance(raw, Mapping):
        return None
    keys = (
        "available",
        "kind",
        "status",
        "base",
        "files",
        "categories",
        "code",
        "tables",
        "summary",
        "notes",
        "limitations",
    )
    if not any(key in raw for key in keys):
        return None
    kind_raw = _text(raw.get("kind")).strip().lower()
    kind = kind_raw if kind_raw in WORKSPACE_KIND_LABELS else ""
    status_raw = _text(raw.get("status")).strip().lower()
    status = status_raw if status_raw in WORKSPACE_STATUS_LABELS else ""
    base = _normalize_base(raw.get("base"))
    files = _normalize_files(raw.get("files"))
    categories = _normalize_categories(raw.get("categories"))
    code = _normalize_code(raw.get("code"))
    tables = [
        table
        for table in (_normalize_table(item) for item in _list(raw.get("tables")))
        if table is not None
    ]
    notes = _dedupe(_messages(raw.get("notes")))
    limitations = _dedupe(_messages(raw.get("limitations")))
    has_code_changes = bool(code) and any(
        (code.get(key) or 0) > 0
        for key in ("changed_files", "added_lines", "removed_lines")
    )
    has_category_info = any(
        (category["count"] or 0) > 0 or category["paths"] for category in categories
    )

    if "available" in raw:
        available = _truthy(raw.get("available"))
    else:
        available = status in {"clean", "changed", "baseline_established"}
    if not available:
        status = "unavailable"
    elif not status:
        has_changes = (
            any(files[kind_name] for kind_name in KIND_ORDER)
            or bool(tables)
            or has_code_changes
            or has_category_info
        )
        if kind == "local_baseline" and base["kind"] in {"none", ""} and not has_changes:
            status = "baseline_established"
        else:
            status = "changed" if has_changes else "clean"

    summary = _mapping(raw.get("summary"))
    view = {
        "rid": "",
        "index": 0,
        "anchor": "",
        "title": "",
        "date": "",
        "source": {"kind": "", "ref": "", "date": "", "subject": ""},
        "parent": {"present": False, "ref": "", "date": "", "subject": ""},
        "files": files,
        "categories": categories,
        "code": code,
        "tables": tables,
        "repetition": None,
        "notes": [],
    }
    resolved = {
        "file_counts": _resolve_file_counts(summary, [view]),
        "numeric_totals": _resolve_numeric_totals(summary, [view]),
        "table_totals": _resolve_table_totals(summary, [view]),
        "matching": _resolve_matching_totals(summary, tables),
    }
    return {
        "available": available,
        "kind": kind,
        "status": status,
        "base": base,
        "files": files,
        "categories": categories,
        "code": code,
        "tables": tables,
        "notes": notes,
        "limitations": limitations,
        "summary": resolved,
        "view": view,
        "has_details": bool(
            any(files[kind_name] for kind_name in KIND_ORDER)
            or tables
            or has_code_changes
            or has_category_info
        ),
    }


# ---------------------------------------------------------------------------
# Small HTML building blocks
# ---------------------------------------------------------------------------


def _section_head(number: str, title: str, subtitle: str, note: str) -> str:
    return (
        '<div class="section-head">'
        '<div class="section-title">'
        f'<span class="section-number" aria-hidden="true">{esc(number)}</span>'
        f'<div><h2>{esc(title)}</h2><p class="section-sub">{esc(subtitle)}</p></div>'
        "</div>"
        f'<div class="section-note">{esc(note)}</div>'
        "</div>"
    )


def _block_head(title: str, en: str, count: str = "") -> str:
    count_html = f'<span class="block-count">{esc(count)}</span>' if count else ""
    return (
        '<div class="block-head">'
        f"<h4>{esc(title)}</h4>"
        f'<span class="block-en">{esc(en)}</span>'
        f"{count_html}</div>"
    )


def _round_link(round_id: str, anchors: Mapping[str, str], label: str = "") -> str:
    rid = _text(round_id)
    if not rid:
        return ""
    text = label or f"第 {rid} 轮"
    anchor = anchors.get(rid)
    if anchor:
        return f'<a class="round-link" href="#{esc(anchor)}">{esc(text)}</a>'
    return f'<span class="round-link is-plain">{esc(text)}</span>'


def _round_links(ids: list[str], anchors: Mapping[str, str], limit: int = 12) -> str:
    parts = [_round_link(rid, anchors) for rid in ids if _text(rid)]
    parts = [part for part in parts if part]
    if not parts:
        return '<span class="coverage-none">无</span>'
    if len(parts) > limit:
        shown = '<span class="round-link-sep">·</span>'.join(parts[:limit])
        return f'{shown} <span class="coverage-none">等 {len(parts)} 轮</span>'
    return '<span class="round-link-sep">·</span>'.join(parts)


def _code_list(names: list[str], limit: int = 16) -> str:
    shown = "、".join(f"<code>{esc(name)}</code>" for name in names[:limit])
    if len(names) > limit:
        shown += f' <span class="coverage-none">等 {len(names)} 个</span>'
    return shown


def _category_label(name: str) -> tuple[str, str]:
    label = CATEGORY_LABELS.get(name)
    if label:
        return label, name
    return name, ""


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def _path_token(value: Any) -> str:
    text = _text(value)
    text = re.sub(r"\s*(?:→|->|=>|➜)\s*", "->", text)
    return text.strip()


def _entry_tokens(entry: Mapping[str, Any]) -> set[str]:
    tokens: set[str] = set()
    for value in (entry.get("path"), entry.get("from"), entry.get("to")):
        token = _path_token(value)
        if token:
            tokens.add(token)
    if entry.get("from") and entry.get("to"):
        tokens.add(_path_token(f'{entry["from"]}->{entry["to"]}'))
    return tokens


def _category_groups(view: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    entries = [entry for kind in KIND_ORDER for entry in view["files"][kind]]
    provided: list[dict[str, Any]] = []
    by_name: dict[str, dict[str, Any]] = {}
    for category in view["categories"]:
        name = category["name"]
        if not name or name in by_name:
            continue
        group = {
            "name": name,
            "count": category["count"],
            "provided_paths": list(category["paths"]),
            "entries": [],
        }
        by_name[name] = group
        provided.append(group)
    for entry in entries:
        name = entry.get("category") or ""
        if name and name not in by_name:
            group = {"name": name, "count": None, "provided_paths": [], "entries": []}
            by_name[name] = group
            provided.append(group)
    used: set[int] = set()
    for group in provided:
        for entry in entries:
            if id(entry) in used:
                continue
            if entry.get("category") == group["name"]:
                group["entries"].append(entry)
                used.add(id(entry))
        for path in group["provided_paths"]:
            token = _path_token(path)
            if not token:
                continue
            match = None
            for entry in entries:
                if id(entry) in used:
                    continue
                if token in _entry_tokens(entry):
                    match = entry
                    break
            if match is not None:
                group["entries"].append(match)
                used.add(id(match))
            else:
                group["entries"].append(
                    {
                        "kind": "",
                        "path": path,
                        "from": None,
                        "to": None,
                        "category": group["name"],
                    }
                )
        if group["count"] is None:
            group["count"] = len(group["entries"])
    leftovers = [entry for entry in entries if id(entry) not in used]
    if leftovers:
        if not provided:
            return None
        provided.append(
            {"name": "未分类", "count": len(leftovers), "provided_paths": [], "entries": leftovers}
        )
    if not provided or not any(group["entries"] for group in provided):
        return None
    return provided


def _file_item_html(entry: Mapping[str, Any], *, show_kind: bool) -> str:
    kind = entry.get("kind") or ""
    if show_kind and kind in KIND_LABELS:
        tag = (
            f'<span class="file-kind-tag kind-{esc(kind)}">'
            f'{esc(KIND_SYMBOLS[kind])} {esc(KIND_LABELS[kind])}</span>'
        )
    elif show_kind:
        tag = '<span class="file-kind-tag">·</span>'
    else:
        tag = ""
    plain_class = " is-plain" if not show_kind else ""
    return (
        f'<li class="file-item{plain_class}">{tag}'
        f'<code class="file-path">{esc(entry.get("path", ""))}</code></li>'
    )


def _category_counts_html(categories: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for category in categories:
        count = category["count"]
        if count is None and category["paths"]:
            count = len(category["paths"])
        if count is None and not category["paths"]:
            continue
        label, key = _category_label(category["name"])
        label_html = (
            f'{esc(label)} <span class="category-key">{esc(key)}</span>'
            if key and key != label
            else esc(label)
        )
        parts.append(f'<span>{label_html} <strong>{esc(count if count is not None else "—")}</strong></span>')
    if not parts:
        return ""
    return (
        '<div class="category-counts"><span class="meta-label">分类统计</span>'
        + '<span class="round-link-sep">·</span>'.join(parts)
        + "</div>"
    )


def _files_html(
    view: Mapping[str, Any],
    *,
    empty_subject: str = "本轮",
    allow_inventory: bool = True,
    empty_text: str = "",
) -> str:
    files = view["files"]
    categories = view["categories"]
    entries = [entry for kind in KIND_ORDER for entry in files[kind]]
    has_category_info = any(
        (category["count"] or 0) > 0 or category["paths"] for category in categories
    )
    if not entries and (not has_category_info or not allow_inventory):
        message = empty_text or f"{empty_subject}没有文件增删改记录。"
        category_counts = (
            _category_counts_html(categories) if has_category_info else ""
        )
        return (
            _block_head("文件变化", "Files")
            + f'<p class="empty-state">{esc(message)}</p>'
            + category_counts
        )
    # Non-Git inventory rounds list current files under ``categories`` while
    # ``files`` stays empty.  Present that as an inventory, never as a diff.
    inventory_view = not entries and has_category_info
    listed_paths = _dedupe(
        [path for category in categories for path in category["paths"]]
    )
    if inventory_view:
        count = len(listed_paths) or sum(
            category["count"] or 0 for category in categories
        )
        parts = [_block_head("文件清单", "Inventory", f"{count} 个路径")]
        parts.append(
            '<p class="empty-inline">本轮没有文件增删改记录；以下按分类列出当前文件清单中的路径，'
            "不是历史变化。</p>"
        )
    else:
        parts = [_block_head("文件变化", "Files", f"{len(entries)} 个文件")]
    if entries:
        kinds = "".join(
            f'<span class="kind-stat kind-{kind}">{esc(KIND_SYMBOLS[kind])} '
            f"{esc(KIND_LABELS[kind])} <strong>{len(files[kind])}</strong></span>"
            for kind in KIND_ORDER
        )
        parts.append(f'<div class="kind-strip">{kinds}</div>')
    groups = _category_groups(view)
    if groups:
        for group in groups:
            label, key = _category_label(group["name"])
            count = group["count"]
            listed = len(group["entries"])
            if count is None:
                count = listed
            if count == listed:
                count_text = f"{count} 个文件"
            else:
                count_text = f"记录 {count} 个 · 列出 {listed} 个"
            label_html = (
                f'<span class="category-name">{esc(label)}</span>'
                + (
                    f'<span class="category-key">{esc(key)}</span>'
                    if key and key != label
                    else ""
                )
            )
            items = "".join(
                _file_item_html(entry, show_kind=not inventory_view)
                for entry in group["entries"]
            )
            if items:
                body = f'<ul class="file-list">{items}</ul>'
            else:
                body = '<p class="file-none">记录未提供该分类下的文件路径。</p>'
            parts.append(
                '<div class="category-group">'
                f'<div class="category-head">{label_html}'
                f'<span class="category-count">{esc(count_text)}</span></div>'
                f"{body}</div>"
            )
    else:
        if categories:
            parts.append(_category_counts_html(categories))
        if entries:
            kind_parts = ['<div class="file-kind-grid">']
            for kind in KIND_ORDER:
                kind_entries = files[kind]
                kind_parts.append(
                    f'<div class="file-kind file-kind-{kind}">'
                    '<div class="file-kind-head">'
                    f'<span class="file-kind-mark">{esc(KIND_SYMBOLS[kind])}</span>'
                    f'<span class="file-kind-title">{esc(KIND_LABELS[kind])}</span>'
                    f'<span class="file-kind-count">{len(kind_entries)} 个</span></div>'
                )
                if kind_entries:
                    kind_parts.append(
                        '<ul class="file-list">'
                        + "".join(
                            _file_item_html(entry, show_kind=False)
                            for entry in kind_entries
                        )
                        + "</ul>"
                    )
                else:
                    kind_parts.append('<p class="file-none">—</p>')
                kind_parts.append("</div>")
            kind_parts.append("</div>")
            parts.append("".join(kind_parts))
        elif not entries:
            parts.append('<p class="empty-state">本轮只有分类计数，没有可列出的文件路径。</p>')
    return "".join(parts)


# ---------------------------------------------------------------------------
# Code stats
# ---------------------------------------------------------------------------


def _code_html(view: Mapping[str, Any], *, subject: str = "本轮") -> str:
    head = _block_head("代码与配置", "Code & config")
    code = view["code"]
    if code is None:
        return head + f'<p class="empty-state">{esc(subject)}未记录代码行差异。</p>'

    def stat(label: str, value: int | None, cls: str, prefix: str = "") -> str:
        if value is None:
            shown = "—"
        else:
            shown = f"{prefix}{value}"
        class_attr = f' class="{esc(cls)}"' if cls else ""
        return (
            f'<div class="code-stat"><span class="code-label">{esc(label)}</span>'
            f"<strong{class_attr}>{esc(shown)}</strong></div>"
        )

    parts = [head, '<div class="code-stats">']
    parts.append(stat("变更文件", code.get("changed_files"), ""))
    parts.append(stat("新增行", code.get("added_lines"), "code-plus", "+"))
    parts.append(stat("删除行", code.get("removed_lines"), "code-minus", "−"))
    parts.append("</div>")
    changed = code.get("changed_files") or 0
    added = code.get("added_lines")
    removed = code.get("removed_lines")
    if added is None or removed is None:
        if changed:
            parts.append(
                '<p class="empty-inline">非 Git 来源未提供代码行差异；'
                f"{esc(subject)}仅记录了 {esc(changed)} 个可见代码或配置文件变化。</p>"
            )
        else:
            parts.append(
                '<p class="empty-inline">非 Git 来源未提供代码行差异；变更文件数为 0 仅表示'
                f"{esc(subject)}记录中没有可见代码文件变化。</p>"
            )
    elif changed == 0 and added == 0 and removed == 0:
        parts.append(f'<p class="empty-inline">{esc(subject)}没有代码或配置行变化。</p>')
    return "".join(parts)


# ---------------------------------------------------------------------------
# Tables and numeric fields
# ---------------------------------------------------------------------------


def _num_pair_html(before: Any, after: Any) -> str:
    before_number = _float(before)
    after_number = _float(after)
    before_text = _format_number(before_number) if before_number is not None else "—"
    after_text = _format_number(after_number) if after_number is not None else "—"
    same = (
        before_number is not None
        and after_number is not None
        and before_number == after_number
    )
    if before_number is None and after_number is None:
        return '<span class="num-none">—</span>'
    cls = "num-pair is-same" if same else "num-pair"
    return (
        f'<span class="{cls}"><span class="before">{esc(before_text)}</span>'
        '<span class="arrow" aria-hidden="true">→</span>'
        f'<span class="after">{esc(after_text)}</span></span>'
    )


def _infer_direction(field: Mapping[str, Any]) -> str:
    for before_key, after_key in (
        ("mean_before", "mean_after"),
        ("median_before", "median_after"),
    ):
        before = _float(field.get(before_key))
        after = _float(field.get(after_key))
        if before is not None and after is not None:
            if after > before:
                return "increased"
            if after < before:
                return "decreased"
            return "unchanged"
    up = field.get("values_increased") or 0
    down = field.get("values_decreased") or 0
    if up and down:
        return "mixed"
    if up:
        return "increased"
    if down:
        return "decreased"
    return ""


def _direction_html(field: Mapping[str, Any]) -> str:
    raw = _text(field.get("direction"))
    normalized = DIRECTION_ALIASES.get(raw.lower(), raw.lower())
    if normalized in DIRECTION_LABELS:
        arrow, label, cls = DIRECTION_LABELS[normalized]
        return (
            f'<span class="dir {cls}"><span class="dir-arrow" aria-hidden="true">{arrow}</span>'
            f"{esc(label)}</span>"
        )
    if raw:
        return f'<span class="dir dir-none">{esc(raw)}</span>'
    inferred = _infer_direction(field)
    if inferred:
        arrow, label, cls = DIRECTION_LABELS[inferred]
        return (
            f'<span class="dir {cls}"><span class="dir-arrow" aria-hidden="true">{arrow}</span>'
            f"{esc(label)}</span>"
        )
    return '<span class="dir dir-none">—</span>'


def _value_counts_html(field: Mapping[str, Any]) -> str:
    up = field.get("values_increased")
    down = field.get("values_decreased")
    if up is None and down is None:
        return '<span class="value-none">—</span>'
    parts: list[str] = []
    if up is not None:
        parts.append(f'<span class="value-up">↑ {esc(up)}</span>')
    if down is not None:
        parts.append(f'<span class="value-down">↓ {esc(down)}</span>')
    return f'<span class="value-counts">{" ".join(parts)}</span>'


def _delta_html(field: Mapping[str, Any]) -> str:
    minimum = _float(field.get("min_delta"))
    maximum = _float(field.get("max_delta"))
    if minimum is None and maximum is None:
        return '<span class="num-none">—</span>'
    if minimum is not None and maximum is not None and minimum == maximum:
        text = _format_number(minimum)
    else:
        min_text = _format_number(minimum) if minimum is not None else "—"
        max_text = _format_number(maximum) if maximum is not None else "—"
        text = f"{min_text} … {max_text}"
    return f'<span class="delta-range">{esc(text)}</span>'


def _fields_table_html(table: Mapping[str, Any], fields: list[dict[str, Any]]) -> str:
    rows: list[str] = []
    for field in fields:
        numeric = _field_numeric_changed(field)
        tag = "" if numeric else '<span class="field-tag">非数值</span>'
        rows.append(
            "<tr>"
            f'<th scope="row"><code>{esc(field["name"])}</code>{tag}</th>'
            f"<td>{_num_pair_html(field.get('mean_before'), field.get('mean_after'))}</td>"
            f"<td>{_num_pair_html(field.get('median_before'), field.get('median_after'))}</td>"
            f"<td>{_direction_html(field)}</td>"
            f"<td>{_value_counts_html(field)}</td>"
            f"<td>{_delta_html(field)}</td>"
            "</tr>"
        )
    caption = "字段级变化 / Field-level changes"
    return (
        '<div class="table-scroll"><table class="fields-table">'
        f'<caption>{esc(caption)}</caption>'
        "<thead><tr>"
        '<th scope="col">字段</th><th scope="col">均值</th><th scope="col">中位数</th>'
        '<th scope="col">方向</th><th scope="col">值升高 / 降低</th><th scope="col">Δ 范围</th>'
        "</tr></thead>"
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


def _rows_figure(table: Mapping[str, Any]) -> str:
    before = table.get("rows_before")
    after = table.get("rows_after")
    if before is None and after is None:
        if _table_has_any_change(table):
            return '<span class="movement-figure"><small>行数未记录</small></span>'
        return ""
    before_html = f"<strong>{esc(before)}</strong>" if before is not None else "<strong>—</strong>"
    after_html = f"<strong>{esc(after)}</strong>" if after is not None else "<strong>—</strong>"
    return (
        f'<span class="movement-figure">{before_html}'
        '<span class="movement-arrow" aria-hidden="true">→</span>'
        f"{after_html}<small>行 / rows</small></span>"
    )


def _changed_rows_figure(table: Mapping[str, Any]) -> str:
    state = _matching_state(table)
    if state == "order_only":
        # Content multiset is equal; ordering is not a content change.
        return (
            '<span class="movement-change movement-order">仅顺序变化 · '
            "<strong>0</strong> 行内容变化</span>"
        )
    if state == "unmatched":
        # Positional differences are warning data only, never a changed-row count.
        return ""
    key = _change_key(table.get("change"))
    if key == "added":
        added = table.get("rows_added")
        if added is None:
            added = table.get("rows_after")
        if added is not None:
            return f'<span class="movement-change">新增 <strong>{esc(added)}</strong> 行</span>'
        return ""
    if key == "removed":
        removed = table.get("rows_removed")
        if removed is None:
            removed = table.get("rows_before")
        if removed is not None:
            return f'<span class="movement-change">删除 <strong>{esc(removed)}</strong> 行</span>'
        return ""
    changed = table.get("changed_rows")
    if changed is None:
        return ""
    ratio = _ratio_percent(
        table.get("changed_rows_ratio"), changed, table.get("rows_before")
    )
    return (
        f'<span class="movement-change"><strong>{esc(changed)}</strong> 行变化 '
        f'<span class="movement-ratio">{esc(ratio)}</span></span>'
    )


def _match_badge_class(state: str) -> str:
    return {
        "matched": "badge-match-matched",
        "order_only": "badge-match-order",
        "unmatched": "badge-match-unmatched",
        "not_applicable": "badge-match-na",
    }.get(state, "badge-match-na")


def _match_line_html(table: Mapping[str, Any]) -> str:
    """Render matching mode, key columns, status and order-changed badges."""

    matching = table.get("matching")
    if not isinstance(matching, Mapping):
        return ""
    state = _matching_state(table)
    label, en = MATCH_STATUS_LABELS.get(state, ("匹配信息待核对", ""))
    parts = [
        f'<span class="badge {_match_badge_class(state)}" title="{esc(en)}">'
        f"{esc(label)}</span>"
    ]
    mode = matching.get("mode") or ""
    if state == "not_applicable" and mode == "not_applicable":
        parts.append(
            '<span class="match-mode">新增、删除或结构变化表格，未逐行比对 '
            "<code>not_applicable</code></span>"
        )
    elif mode in MATCH_MODE_LABELS:
        parts.append(
            f'<span class="match-mode">{esc(MATCH_MODE_LABELS[mode])} '
            f"<code>{esc(mode)}</code></span>"
        )
    else:
        parts.append('<span class="match-mode">匹配方式未记录</span>')
    if matching.get("order_changed") is True or state == "order_only":
        parts.append('<span class="badge badge-order">行顺序变化</span>')
    key_columns = matching.get("key_columns") or []
    key_source = matching.get("key_source")
    if key_columns:
        source_label = (
            "声明键列"
            if key_source == "declared"
            else "推断键列"
            if key_source == "inferred"
            else "键列"
        )
        cols = "、".join(f"<code>{esc(col)}</code>" for col in key_columns)
        parts.append(
            f'<span class="match-key"><span class="meta-label">'
            f"{esc(source_label)}</span>{cols}</span>"
        )
    elif key_source == "declared" and state == "unmatched":
        parts.append(
            '<span class="match-key"><span class="meta-label">声明键列</span>'
            '<span class="match-key-none">无有效键列</span></span>'
        )
    rows_matched = matching.get("rows_matched")
    if state in {"matched", "order_only"} and rows_matched is not None:
        parts.append(
            f'<span class="match-item"><span class="meta-label">匹配行数</span>'
            f"{esc(rows_matched)}</span>"
        )
    if state == "matched":
        unmatched_before = matching.get("rows_unmatched_before")
        unmatched_after = matching.get("rows_unmatched_after")
        if unmatched_after:
            parts.append(
                '<span class="match-item"><span class="meta-label">后侧未匹配行</span>'
                f"{esc(unmatched_after)}</span>"
            )
        if unmatched_before:
            parts.append(
                '<span class="match-item"><span class="meta-label">前侧未匹配行</span>'
                f"{esc(unmatched_before)}</span>"
            )
    return (
        f'<div class="match-line" data-match-mode="{esc(mode)}" '
        f'data-match-status="{esc(state)}">{"".join(parts)}</div>'
    )


def _match_notes_html(table: Mapping[str, Any]) -> str:
    matching = table.get("matching")
    if not isinstance(matching, Mapping):
        return ""
    state = _matching_state(table)
    parts: list[str] = []
    if state == "order_only":
        text = ORDER_ONLY_TEXT
        changed = table.get("changed_rows")
        if changed not in (None, 0):
            text += (
                f" 记录中的 changed_rows 为 {changed}，与仅顺序变化状态不一致；"
                "本报告按内容未变处理（0 行内容变化）。"
            )
        parts.append(f'<p class="match-order-note">{esc(text)}</p>')
    elif state == "matched":
        added, removed = _row_diff_counts(table)
        if (added or removed) and table.get("changed_rows") == 0:
            parts.append(
                '<p class="match-order-note">键匹配后：新增行按新增计数、消失行按删除计数，'
                "不计入变化行；变化行数为 0。</p>"
            )
        elif matching.get("order_changed") is True:
            parts.append(
                '<p class="match-order-note">行顺序也发生变化；'
                "变化行数按记录键匹配后统计。</p>"
            )
    if state != "unmatched" and matching.get("note"):
        parts.append(
            f'<p class="match-note"><span class="meta-label">匹配说明</span> '
            f'{esc(matching["note"])}</p>'
        )
    return "".join(parts)


def _match_warning_html(table: Mapping[str, Any]) -> str:
    """Prominent warning for unmatched tables: positional data is unverified."""

    matching = table.get("matching")
    if not isinstance(matching, Mapping) or _matching_state(table) != "unmatched":
        return ""
    items: list[str] = []
    added, removed = _row_diff_counts(table)
    if added is not None or removed is not None:
        added_text = "—" if added is None else str(added)
        removed_text = "—" if removed is None else str(removed)
        items.append(
            "内容多重集（仅内容层面，不确认研究对象身份）："
            f"新增内容 <strong>{esc(added_text)}</strong> 行、"
            f"消失内容 <strong>{esc(removed_text)}</strong> 行"
        )
    positional_rows = matching.get("positional_diff_rows")
    if positional_rows is None and table.get("changed_rows"):
        positional_rows = table.get("changed_rows")
    positional_fields = _dedupe(
        list(matching.get("positional_changed_fields") or [])
        + _changed_field_names(table)
    )
    if positional_rows is not None or positional_fields:
        detail: list[str] = []
        if positional_rows is not None:
            detail.append(f"<strong>{esc(positional_rows)}</strong> 行")
        if positional_fields:
            detail.append(
                "字段 "
                + "、".join(f"<code>{esc(name)}</code>" for name in positional_fields)
            )
        items.append(
            "按位置比较的差异（未验证，不计为数值变化）：" + "；".join(detail)
        )
    recorded_changed = table.get("changed_rows")
    if (
        recorded_changed not in (None, 0)
        and recorded_changed != positional_rows
    ):
        items.append(
            f"记录中的 changed_rows 为 <strong>{esc(recorded_changed)}</strong>"
            "（按位置口径，未验证）"
        )
    rows_matched = matching.get("rows_matched")
    if rows_matched is not None:
        items.append(
            f"可靠匹配行数：<strong>{esc(rows_matched)}</strong>（不足以覆盖全部行）"
        )
    items_html = (
        f'<ul class="match-warning-list">{"".join(f"<li>{item}</li>" for item in items)}</ul>'
        if items
        else ""
    )
    match_note = matching.get("note")
    note_html = (
        f'<p class="match-warning-note"><span class="meta-label">匹配说明</span> '
        f"{esc(match_note)}</p>"
        if match_note
        else ""
    )
    return (
        '<div class="match-warning" role="note">'
        "<strong>位置差异警告 / Unverified positional difference</strong>"
        f'<p class="match-warning-lead">{esc(ORDER_DIFF_WARNING)}。</p>'
        f"<p>{esc(UNMATCHED_TEXT)}</p>"
        f"{items_html}{note_html}</div>"
    )


def _table_body_html(
    view: Mapping[str, Any],
    table: Mapping[str, Any],
    anchors: Mapping[str, str],
    *,
    include_round: bool,
) -> str:
    state = _matching_state(table)
    matching = table.get("matching") if isinstance(table.get("matching"), Mapping) else {}
    head: list[str] = []
    if include_round:
        head.append(_round_link(view["rid"], anchors))
    head.append(f'<code class="entry-path">{esc(table["path"])}</code>')
    if table["change"]:
        head.append(
            f'<span class="badge {_change_class(table["change"])}">'
            f'{esc(_change_label(table["change"]))}</span>'
        )
    if table["format"]:
        head.append(
            f'<span class="badge badge-format">{esc(_format_label(table["format"]))}</span>'
        )
    notable = _table_is_notable(table)
    if notable:
        head.append('<span class="notable-marker">大表变动 / Large table change</span>')
    parts = [f'<div class="entry-head">{"".join(head)}</div>']
    match_line = _match_line_html(table)
    if match_line:
        parts.append(match_line)
    match_notes = _match_notes_html(table)
    if match_notes:
        parts.append(match_notes)

    movement: list[str] = []
    rows_figure = _rows_figure(table)
    if rows_figure:
        movement.append(rows_figure)
    if state != "unmatched":
        changed_figure = _changed_rows_figure(table)
        if changed_figure:
            movement.append(changed_figure)
    if movement:
        parts.append(f'<div class="movement-line">{"".join(movement)}</div>')
    if state == "unmatched":
        parts.append(_match_warning_html(table))

    meta: list[str] = []
    columns_before = table.get("columns_before")
    columns_after = table.get("columns_after")
    if columns_before is not None or columns_after is not None:
        meta.append(
            '<span class="meta-item"><span class="meta-label">列</span>'
            f"{_num_pair_html(columns_before, columns_after)}</span>"
        )
    key = _change_key(table.get("change"))
    rows_added, rows_removed = _row_diff_counts(table)
    if state != "unmatched":
        if rows_added is not None and rows_added > 0 and key != "added":
            meta.append(
                f'<span class="meta-item"><span class="meta-label">新增行</span>{esc(rows_added)}</span>'
            )
        if rows_removed is not None and rows_removed > 0 and key != "removed":
            meta.append(
                f'<span class="meta-item"><span class="meta-label">删除行</span>{esc(rows_removed)}</span>'
            )
        if state not in {"order_only", "unmatched"}:
            names = _changed_field_names(table)
            if names:
                meta.append(
                    '<span class="meta-item"><span class="meta-label">变化字段</span>'
                    f"<span>{_code_list(names)}</span></span>"
                )
            else:
                raw_count = _raw_changed_field_count(table)
                if raw_count:
                    meta.append(
                        f'<span class="meta-item"><span class="meta-label">变化字段</span>{esc(raw_count)} 个</span>'
                    )
    if meta:
        parts.append(f'<div class="movement-meta">{"".join(meta)}</div>')

    if table["note"] and not (
        state == "unmatched" and table["note"] == matching.get("note")
    ):
        parts.append(
            f'<p class="table-note"><span class="meta-label">记录说明</span> '
            f'{esc(table["note"])}</p>'
        )

    selected = _selected_fields(table)
    if selected:
        parts.append(_fields_table_html(table, selected))
    elif state == "order_only":
        parts.append(
            '<p class="empty-inline">仅行顺序变化：未检测到行内容或字段数值变化。</p>'
        )
    elif state == "unmatched":
        # Positional fields were shown only inside the warning above.
        pass
    elif not _table_has_any_change(table):
        parts.append('<p class="empty-inline">未检测到表内行或字段变化。</p>')
    elif not table["note"] and table.get("changed_rows") is None:
        parts.append('<p class="empty-inline">未记录字段级明细。</p>')

    return "".join(parts)


def _numeric_history_html(
    views: list[Mapping[str, Any]], anchors: Mapping[str, str]
) -> str:
    changed: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    have_tables = False
    for view in views:
        for table in view["tables"]:
            have_tables = True
            if _table_has_any_change(table) or _matching_state(table) in {
                "order_only",
                "unmatched",
            }:
                changed.append((view, table))
    if not changed:
        message = (
            "各轮结果表均未记录表内、表头或结构变化。"
            if have_tables
            else "记录中没有结果表变化。"
        )
        return f'<p class="empty-state">{message}</p>'
    key = (
        '<p class="movement-key"><strong>方向说明</strong>　↑ 上升　↓ 下降　↕ 有升有降　→ 未变。'
        "方向只描述数值的变化方向，不代表变好或变坏。带底色和左侧色线的条目为"
        "「大表变动」版面提示：记录给出前后行数，且变化行数达到 20 行，或变化占比至少 "
        "25% 且至少 5 行。仅键匹配或内容多重集一致的结果计入数值变化；仅顺序变化按 0 行"
        "内容变化呈现；未建立可靠匹配的表格只显示位置差异警告，不计入数值变化，也不触发"
        "大表变动提示。</p>"
    )
    entries: list[str] = []
    for view, table in changed:
        state = _matching_state(table)
        classes_list = ["numeric-entry"]
        if _table_is_notable(table):
            classes_list.append("is-notable")
        if state == "order_only":
            classes_list.append("is-order-only")
        elif state == "unmatched":
            classes_list.append("is-unmatched")
        classes = " ".join(classes_list)
        body = _table_body_html(view, table, anchors, include_round=True)
        entries.append(f'<li class="{classes}">{body}</li>')
    return key + f'<ol class="numeric-ledger">{"".join(entries)}</ol>'


def _tables_html(
    view: Mapping[str, Any],
    anchors: Mapping[str, str],
    *,
    empty_subject: str = "本轮",
) -> str:
    tables = view["tables"]
    head = _block_head("结果表", "Result tables", f"{len(tables)} 张")
    if not tables:
        return head + f'<p class="empty-state">{esc(empty_subject)}没有结果表记录。</p>'
    entries: list[str] = []
    for table in tables:
        classes = ["table-entry"]
        if _table_is_notable(table):
            classes.append("is-notable")
        state = _matching_state(table)
        if state == "order_only":
            classes.append("is-order-only")
        elif state == "unmatched":
            classes.append("is-unmatched")
        if not _table_has_any_change(table):
            classes.append("is-unchanged")
        body = _table_body_html(view, table, anchors, include_round=False)
        entries.append(f'<div class="{" ".join(classes)}">{body}</div>')
    return head + "".join(entries)


# ---------------------------------------------------------------------------
# Repetition
# ---------------------------------------------------------------------------


def _signals_html(signals: list[dict[str, str]]) -> str:
    if not signals:
        return ""
    items: list[str] = []
    for signal in signals:
        code = signal.get("code") or ""
        label = signal.get("label") or SIGNAL_LABELS.get(code, "")
        if label and code and label != code:
            text = (
                f"<span>{esc(label)}</span> "
                f'<span class="signal-code">{esc(code)}</span>'
            )
        elif label:
            text = esc(label)
        elif code:
            text = f'<span class="signal-code">{esc(code)}</span>'
        else:
            continue
        items.append(f"<li>{text}</li>")
    if not items:
        return ""
    return f'<ul class="signal-list">{"".join(items)}</ul>'


def _rep_files_html(files: list[str]) -> str:
    if not files:
        return ""
    codes = " ".join(f"<code>{esc(path)}</code>" for path in files)
    return (
        '<div class="rep-files"><span class="rep-files-label">精确重复文件</span> '
        f"{codes}</div>"
    )


def _caveat_html() -> str:
    return (
        '<p class="caveat"><strong>解释边界 / Caveat</strong>'
        f"{esc(REPETITION_CAVEAT)}</p>"
    )


def _repetition_html(view: Mapping[str, Any]) -> str:
    head = _block_head("重复候选", "Repetition")
    repetition = view["repetition"]
    if repetition is None:
        return head + '<p class="empty-state">本轮未记录重复候选信息。</p>'
    candidate = bool(repetition["candidate"])
    signals = repetition["signals"]
    exact = repetition["exact_duplicate_files"]
    note = repetition["note"]
    if candidate:
        parts = [
            '<div class="repetition-block is-candidate">',
            '<span class="candidate-stamp">重复候选 / Repetition candidate</span>',
        ]
        if signals:
            parts.append(_signals_html(signals))
        else:
            parts.append('<p class="repetition-status">记录标记为重复候选，但未提供信号代码。</p>')
        parts.append(_rep_files_html(exact))
        if note:
            parts.append(f'<p class="rep-note"><span class="meta-label">记录说明</span> {esc(note)}</p>')
        parts.append(_caveat_html())
        parts.append("</div>")
        return head + "".join(parts)
    parts = [
        '<div class="repetition-block">',
        '<p class="repetition-status">本轮未标记为重复候选。</p>',
    ]
    if signals:
        parts.append(_signals_html(signals))
    parts.append(_rep_files_html(exact))
    if note:
        parts.append(f'<p class="rep-note"><span class="meta-label">记录说明</span> {esc(note)}</p>')
    if signals or exact:
        parts.append(_caveat_html())
    parts.append("</div>")
    return head + "".join(parts)


def _repetition_section_html(
    views: list[Mapping[str, Any]],
    resolved: Mapping[str, Any],
    anchors: Mapping[str, str],
) -> str:
    candidate_ids = resolved["repetition"]["ids"]
    candidate_set = set(candidate_ids)
    entries: list[str] = []
    seen: set[str] = set()
    for view in views:
        if not (view["rid"] in candidate_set or _round_is_candidate(view)):
            continue
        seen.add(view["rid"])
        repetition = view["repetition"] or {
            "candidate": True,
            "signals": [],
            "exact_duplicate_files": [],
            "note": "",
        }
        head = (
            '<div class="rep-entry-head">'
            f'{_round_link(view["rid"], anchors)}'
            f'<span class="rep-entry-title">{esc(view["title"])}</span>'
        )
        if view["date"]:
            head += f'<span class="meta-label">{esc(view["date"])}</span>'
        head += "</div>"
        body: list[str] = [head]
        if repetition["signals"]:
            body.append(_signals_html(repetition["signals"]))
        else:
            body.append('<p class="repetition-status">记录未提供该轮的重复信号明细。</p>')
        body.append(_rep_files_html(repetition["exact_duplicate_files"]))
        if repetition["note"]:
            body.append(
                f'<p class="rep-note"><span class="meta-label">记录说明</span> '
                f'{esc(repetition["note"])}</p>'
            )
        entries.append(
            f'<li class="rep-entry is-candidate">{"".join(body)}</li>'
        )
    for rid in candidate_ids:
        if rid in seen:
            continue
        entries.append(
            '<li class="rep-entry is-candidate">'
            '<div class="rep-entry-head">'
            f'{_round_link(rid, anchors)}</div>'
            '<p class="repetition-status">记录摘要列出该候选轮次，但未提供逐轮明细。</p>'
            "</li>"
        )
    intro = (
        '<p class="standing-caveat"><strong>解释边界 / Caveat</strong>'
        f"{esc(REPETITION_CAVEAT)}</p>"
        f'<p class="movement-key">记录中共有 <strong>{esc(resolved["exact_duplicate_count"])}</strong> '
        "个精确重复文件条目（按轮次计）。</p>"
    )
    if not entries:
        return (
            intro
            + '<p class="empty-state">未标记重复候选轮次。没有候选只表示当前机械规则未命中，'
            "不代表没有重复活动，也不代表研究停滞或低效。</p>"
        )
    return intro + f'<ol class="rep-list">{"".join(entries)}</ol>'


# ---------------------------------------------------------------------------
# Round timeline
# ---------------------------------------------------------------------------


def _round_meta_html(view: Mapping[str, Any]) -> str:
    items: list[str] = []
    if view["date"]:
        items.append(
            '<span class="meta-item"><span class="meta-label">日期</span>'
            f'<span>{esc(view["date"])}</span></span>'
        )
    source = view["source"]
    if source["ref"]:
        source_label = SOURCE_KIND_LABELS.get(source["kind"], source["kind"])
        label = f"{source_label} " if source_label else ""
        subject_attr = (
            f' title="{esc(source["subject"])}"' if source["subject"] else ""
        )
        items.append(
            '<span class="meta-item"><span class="meta-label">来源</span>'
            f'<span>{esc(label)}</span><code{subject_attr}>{esc(source["ref"])}</code></span>'
        )
    parent = view["parent"]
    if parent["ref"]:
        items.append(
            '<span class="meta-item"><span class="meta-label">父级</span>'
            f'<code>{esc(parent["ref"])}</code></span>'
        )
    elif parent["present"] and source["kind"] == "git":
        items.append(
            '<span class="meta-item"><span class="meta-label">父级</span>'
            "<span>无（根提交）</span></span>"
        )
    if not items:
        return ""
    return f'<div class="round-meta">{"".join(items)}</div>'


STATEMENT_CATEGORY_LABELS = {
    "research_question": ("研究问题", "Research question"),
    "hypothesis": ("假设", "Hypothesis"),
    "method": ("方法", "Method"),
    "conclusion": ("结论", "Conclusion"),
    "evidence_citation": ("证据引用", "Evidence citation"),
}
STATEMENT_STATUS_LABELS = {
    "added": ("新增", "Added"),
    "modified": ("修改", "Modified"),
    "removed": ("移除", "Removed"),
    "unknown": ("未知", "Unknown"),
    "not_compared": ("未比较", "Not compared"),
    "unchanged": ("未检测到文本差异", "No text difference detected"),
    "compared": ("已比较", "Compared"),
    "partial": ("部分比较", "Partially compared"),
}
STATEMENT_ASPECT_LABELS = {
    "polarity": ("假设方向措辞", "Hypothesis polarity"),
    "support_status": ("结论支持措辞", "Conclusion support wording"),
    "citation_targets": ("引用目标", "Citation targets"),
    "method_terms": ("方法标识", "Method identifiers"),
}
STATEMENT_REASON_LABELS = {
    "no_baseline": ("没有可比较的基线", "No baseline"),
    "baseline_unavailable": ("基线不可用", "Baseline unavailable"),
    "historical_text_unavailable": ("缺少历史正文", "Historical text unavailable"),
    "current_text_unavailable": ("当前正文不可用", "Current text unavailable"),
    "above_size_cap": ("超过大小限制", "Above size cap"),
    "budget_exceeded": ("超过读取预算", "Read budget exceeded"),
    "truncated_source": ("原文被截断", "Source truncated"),
    "duplicate_id": ("重复 ID", "Duplicate id"),
    "duplicate_context": ("重复上下文", "Duplicate context"),
    "rename_unclear": ("改名无法唯一对应", "Rename could not be aligned uniquely"),
    "blocked_path": ("路径被排除或不在允许范围", "Blocked path"),
    "symlink": ("符号链接", "Symbolic link"),
    "binary": ("非纯文本", "Not plain text"),
    "undecodable": ("无法按文本解码", "Undecodable text"),
    "unreadable": ("不可读", "Unreadable"),
    "missing": ("文件缺失", "Missing file"),
    "git_unavailable": ("Git 历史不可用", "Git history unavailable"),
    "not_a_git_work_tree": ("不是 Git 工作树", "Not a Git work tree"),
    "no_text_changes": ("没有文本变化", "No text changes"),
    "not_applicable": ("不适用", "Not applicable"),
    "not_comparable": ("不可比较", "Not comparable"),
    "some_files_not_compared": ("部分文件未比较", "Some files not compared"),
}


def _statement_label(mapping: Mapping[str, tuple[str, str]], key: Any) -> str:
    raw = _text(key)
    pair = mapping.get(raw)
    if pair is None:
        return esc(raw) if raw else "—"
    return f"{esc(pair[0])} / {esc(pair[1])}"


def _statement_path(value: Any) -> str:
    raw = _text(value).replace("\\", "/")
    if (
        not raw
        or raw.startswith("/")
        or re.match(r"^[A-Za-z]:", raw)
        or "://" in raw
        or ".." in raw.split("/")
    ):
        return "—"
    return raw


def _statement_side_html(side: Any) -> str:
    if not isinstance(side, Mapping):
        return '<div class="statement-side is-absent"><span class="statement-side-label">—</span></div>'
    path = _statement_path(side.get("path"))
    line = side.get("line")
    source_line = side.get("source_line")
    end_line = side.get("end_line")
    location = path
    if isinstance(line, int) and not isinstance(line, bool):
        location += f":{line}"
        if isinstance(end_line, int) and end_line != line:
            location += f"-{end_line}"
    elif isinstance(source_line, int) and not isinstance(source_line, bool):
        location += f":{source_line}"
    version = _text(side.get("version"))
    text = esc(_text(side.get("text"))).replace("\n", "<br>")
    version_html = (
        f'<span class="statement-version">版本 / version: <code>{esc(version)}</code></span>'
        if version
        else ""
    )
    return (
        '<div class="statement-side">'
        f'<div class="statement-location"><code>{esc(location)}</code> {version_html}</div>'
        f'<div class="statement-text">{text or "—"}</div>'
        "</div>"
    )


def _statement_block_html(block: Any) -> str:
    if not isinstance(block, Mapping):
        return (
            '<p class="empty-state">未记录显式陈述比对结果。'
            "<span> No explicit-statement comparison is present in this record.</span></p>"
        )
    status = _text(block.get("status")).strip().lower()
    reason = _text(block.get("reason")).strip()
    counts = _mapping(block.get("counts"))
    coverage = _mapping(block.get("coverage"))
    changes = [item for item in _list(block.get("changes")) if isinstance(item, Mapping)]
    parts: list[str] = [
        '<div class="statement-summary">'
        f'<span class="statement-status">{_statement_label(STATEMENT_STATUS_LABELS, status)}</span>'
        f'<span class="statement-counts">'
        f'新增 / added {esc(counts.get("added", 0))} · '
        f'修改 / modified {esc(counts.get("modified", 0))} · '
        f'移除 / removed {esc(counts.get("removed", 0))} · '
        f'未知 / unknown {esc(counts.get("unknown", 0))} · '
        f'未比较 / not compared {esc(counts.get("not_compared", 0))}'
        "</span>"
    ]
    if reason:
        parts.append(
            f'<span class="statement-reason">原因 / reason: '
            f"{_statement_label(STATEMENT_REASON_LABELS, reason)}</span>"
        )
    parts.append("</div>")
    if not changes:
        if status in ("not_compared",):
            parts.append(
                '<p class="statement-empty">本次未执行比较；缺失不等于未变化。'
                " <span>Not compared; absence is not unchanged.</span></p>"
            )
        elif status in ("compared", "partial"):
            parts.append(
                '<p class="statement-empty">本轮未检测到明确标注陈述的变化。'
                " <span>No explicitly labelled statement change detected.</span></p>"
            )
        else:
            parts.append('<p class="statement-empty">未记录变化条目。</p>')
    if changes:
        items: list[str] = []
        for change in changes:
            change_status = _text(change.get("status")).strip().lower()
            category = _text(change.get("category"))
            cat_pair = STATEMENT_CATEGORY_LABELS.get(category)
            cat_label = (
                f"{esc(cat_pair[0])} / {esc(cat_pair[1])}"
                if cat_pair
                else esc(category or "—")
            )
            explicit_id = _text(change.get("id"))
            rule = _mapping(change.get("rule"))
            aspects = [item for item in _list(change.get("changes")) if isinstance(item, Mapping)]
            aspects_html = ""
            if aspects:
                rows: list[str] = []
                for aspect in aspects:
                    aspect_name = _text(aspect.get("aspect"))
                    aspect_label = _statement_label(STATEMENT_ASPECT_LABELS, aspect_name)
                    before = esc(_plain(aspect.get("before")))
                    after = esc(_plain(aspect.get("after")))
                    aspect_rule = _text(aspect.get("rule_id"))
                    rows.append(
                        "<li>"
                        f"{aspect_label}: <code>{before}</code> → <code>{after}</code>"
                        + (
                            f' <span class="statement-rule">rule: <code>{esc(aspect_rule)}</code></span>'
                            if aspect_rule
                            else ""
                        )
                        + "</li>"
                    )
                aspects_html = (
                    '<div class="statement-aspects"><span class="statement-aspects-label">'
                    "规则识别 / Rule-identified:</span>"
                    f'<ul>{"".join(rows)}</ul></div>'
                )
            rule_html = ""
            if rule:
                rule_html = (
                    '<div class="statement-rule-source">规则来源 / Rule source: '
                    f'<code>{esc(_text(rule.get("id")))}</code> · '
                    f'<code>{esc(_text(rule.get("source")))}</code>'
                    + (
                        f' · v{esc(_text(rule.get("version")))}'
                        if _text(rule.get("version"))
                        else ""
                    )
                    + (
                        f' — {esc(_text(rule.get("description")))}'
                        if _text(rule.get("description"))
                        else ""
                    )
                    + "</div>"
                )
            note = _text(change.get("note"))
            reason_text = _text(change.get("reason"))
            meta = (
                f'<div class="statement-change-meta">'
                f'<span class="statement-category">{cat_label}</span>'
                + (
                    f'<span class="statement-id"><code>{esc(explicit_id)}</code></span>'
                    if explicit_id
                    else ""
                )
                + f'<span class="statement-change-status">'
                f"{_statement_label(STATEMENT_STATUS_LABELS, change_status)}</span>"
                + (
                    f'<span class="statement-reason">原因 / reason: '
                    f"{_statement_label(STATEMENT_REASON_LABELS, reason_text)}</span>"
                    if reason_text
                    else ""
                )
                + "</div>"
            )
            items.append(
                '<li class="statement-change">'
                + meta
                + '<div class="statement-sides">'
                + _statement_side_html(change.get("before"))
                + _statement_side_html(change.get("after"))
                + "</div>"
                + aspects_html
                + rule_html
                + (f'<p class="statement-note">{esc(note)}</p>' if note else "")
                + "</li>"
            )
        parts.append(f'<ol class="statement-list">{"".join(items)}</ol>')
    limitations = _dedupe(
        [
            _text(item)
            for item in _list(block.get("limitations"))
            + _list(coverage.get("limitations"))
            if _text(item)
        ]
    )
    not_compared_files = _list(coverage.get("not_compared_files"))
    conflicts = [
        item for item in _list(coverage.get("conflicts")) if isinstance(item, Mapping)
    ]
    coverage_bits: list[str] = []
    if not_compared_files:
        names = []
        for item in not_compared_files[:8]:
            if isinstance(item, Mapping):
                path = esc(_statement_path(item.get("path")))
                reason = _text(item.get("reason"))
                names.append(f"{path} ({esc(reason)})")
        coverage_bits.append(
            "未比较文件 / not compared: " + "; ".join(names)
        )
    if conflicts:
        conflict_names = []
        for item in conflicts[:8]:
            kind = _text(item.get("kind"))
            ident = _text(item.get("id")) or _text(item.get("key"))
            conflict_names.append(f"{esc(kind)}: {esc(ident)}")
        coverage_bits.append("冲突 / conflicts: " + "; ".join(conflict_names))
    if limitations:
        coverage_bits.append(
            "覆盖限制 / coverage limits: "
            + " ".join(f"<span>{esc(item)}</span>" for item in limitations[:8])
        )
    if coverage_bits:
        parts.append(
            '<div class="statement-coverage">' + "<br>".join(coverage_bits) + "</div>"
        )
    parts.append(
        '<p class="statement-boundary">仅提取明确标注的标题或字段；规则识别不等于研究质量或真实性判断。'
        " <span>Only explicitly labelled headings/fields are extracted; rule output is not a "
        "judgment of research quality or truth.</span></p>"
    )
    return "".join(parts)


def _round_statement_html(block: Any) -> str:
    if not isinstance(block, Mapping):
        return ""
    return (
        '<section class="block statement-block">'
        + _block_head("显式陈述", "Explicit statements", "")
        + _statement_block_html(block)
        + "</section>"
    )


def _explicit_statements_section_html(
    observations: Mapping[str, Any], views: list[Mapping[str, Any]]
) -> str:
    parts: list[str] = []
    raw_rounds = _list(observations.get("rounds"))
    title_by_id: dict[str, str] = {}
    for view in views:
        title_by_id[view["rid"]] = view["title"]
    any_block = False
    for index, raw in enumerate(raw_rounds, 1):
        if not isinstance(raw, Mapping):
            continue
        block = raw.get("statements")
        if not isinstance(block, Mapping):
            continue
        any_block = True
        rid = _text(raw.get("id")) or f"{index:02d}"
        title = _text(raw.get("title")) or title_by_id.get(rid, "") or f"第 {rid} 轮"
        parts.append(
            '<section class="statement-source">'
            f'<h3>第 {esc(rid)} 轮 · {esc(title)} '
            '<span class="block-en">Round statements</span></h3>'
            + _statement_block_html(block)
            + "</section>"
        )
    for key, label_cn, label_en in (
        ("working_state", "当前工作区", "Working state"),
        ("since_last_run", "自上次监测以来", "Since last run"),
    ):
        raw = observations.get(key)
        if not isinstance(raw, Mapping):
            continue
        block = raw.get("statements")
        if not isinstance(block, Mapping):
            continue
        any_block = True
        parts.append(
            '<section class="statement-source">'
            f'<h3>{esc(label_cn)} <span class="block-en">{esc(label_en)}</span></h3>'
            + _statement_block_html(block)
            + "</section>"
        )
    if not any_block:
        return (
            '<p class="empty-state">该记录未包含显式陈述比对（旧版记录或未采集）。'
            "缺少该视图时不推断陈述变化，也不把缺失当作未变化。"
            " <span>This record has no explicit-statement comparison; missing data is not "
            "treated as unchanged.</span></p>"
        )
    return "".join(parts)


def _round_html(
    view: Mapping[str, Any], anchors: Mapping[str, str], highlights: str = ""
) -> str:
    file_total = _round_file_total(view)
    code = view["code"]
    table_count = len(view["tables"])
    numeric_fields = sum(
        1
        for table in view["tables"]
        if _table_has_numeric_change(table)
        for field in table["fields"]
        if _field_numeric_changed(field)
    )
    code_display = "—"
    if code is not None:
        code_display = "—" if code.get("changed_files") is None else str(code["changed_files"])
    counts = [
        f"<span>文件变化 <strong>{file_total}</strong></span>",
        f"<span>代码变更文件 <strong>{esc(code_display)}</strong></span>",
        f"<span>结果表 <strong>{table_count}</strong></span>",
        f"<span>数值字段 <strong>{numeric_fields}</strong></span>",
    ]
    if view["repetition"] and view["repetition"]["candidate"]:
        counts.append("<span>重复候选 <strong>是</strong></span>")
    notes_html = ""
    if view["notes"]:
        notes_html = (
            '<section class="block">'
            + _block_head("注记", "Notes", f"{len(view['notes'])} 条")
            + '<ul class="note-list">'
            + "".join(f"<li>{esc(note)}</li>" for note in view["notes"])
            + "</ul></section>"
        )
    statement_html = _round_statement_html(view.get("statements"))
    return (
        f'<article class="round-entry" id="{esc(view["anchor"])}" '
        f'data-round-id="{esc(view["rid"])}">'
        '<header class="round-head">'
        f'<span class="round-folio" aria-hidden="true">{esc(view["rid"])}</span>'
        '<div class="round-heading">'
        '<span class="round-kicker">Round / 轮次</span>'
        f'<h3 class="round-title">{esc(view["title"])}</h3>'
        f'{_round_meta_html(view)}'
        f'<div class="round-counts">{"".join(counts)}</div>'
        "</div></header>"
        '<div class="round-body">'
        f"{highlights}"
        f'<section class="block">{_files_html(view)}</section>'
        f'<section class="block">{_code_html(view)}</section>'
        f'<section class="block">{_tables_html(view, anchors)}</section>'
        f'<section class="block">{_repetition_html(view)}</section>'
        f"{statement_html}"
        f"{notes_html}"
        '<a class="back-top" href="#summary">返回摘要 ↑</a>'
        "</div></article>"
    )


def _chronology_html(views: list[Mapping[str, Any]]) -> str:
    if not views:
        return ""
    links: list[str] = []
    for view in views:
        date = view["date"][:10] if len(view["date"]) >= 10 else view["date"]
        date_html = f'<span class="chrono-date">{esc(date)}</span>' if date else ""
        links.append(
            f'<a class="chrono-link" href="#{esc(view["anchor"])}" '
            f'title="{esc(view["title"])}"><span>{esc(view["rid"])}</span>{date_html}</a>'
        )
    return (
        '<div class="chronology">'
        '<span class="chronology-label">Round order / 轮次顺序</span>'
        f'<div class="chronology-strip">{"".join(links)}</div></div>'
    )


# ---------------------------------------------------------------------------
# Summary, method and cover
# ---------------------------------------------------------------------------


def _summary_lead_html(resolved: Mapping[str, Any]) -> str:
    n = resolved["round_count"]
    if n == 0:
        return (
            "观测记录中暂无轮次。以下保留记录头、限制说明与边界声明；"
            "没有轮次时不会生成任何变化结论。"
        )
    fc = resolved["file_counts"]
    text = f"本记录覆盖 <strong>{n}</strong> 轮。"
    if fc["total"]:
        text += (
            f" 累计记录文件变化 <strong>{fc['total']}</strong> 项"
            f"（新增 {fc['added']}、修改 {fc['modified']}、删除 {fc['removed']}、"
            f"重命名 {fc['renamed']}）。"
        )
    else:
        text += " 未记录文件增删改。"
    text += (
        f" 其中 <strong>{resolved['research']['count']}</strong> 轮涉及研究材料变化、"
        f"<strong>{resolved['code']['count']}</strong> 轮涉及代码行变化、"
        f"<strong>{resolved['table']['count']}</strong> 轮涉及结果表变化、"
        f"<strong>{resolved['numeric']['count']}</strong> 轮出现数值字段变化。"
    )
    dup = resolved["exact_duplicate_count"]
    if resolved["repetition"]["count"]:
        text += (
            f" 重复候选 <strong>{resolved['repetition']['count']}</strong> 轮，"
            f"精确重复文件条目 <strong>{dup}</strong> 个。"
        )
    else:
        text += f" 未标记重复候选轮次；精确重复文件条目 <strong>{dup}</strong> 个。"
    if resolved["matching_present"]:
        matching = resolved["matching"]
        states = matching["states"]
        text += (
            f" 结果表行匹配：已匹配 <strong>{states['matched']}</strong> 张、"
            f"仅顺序变化 <strong>{states['order_only']}</strong> 张、"
            f"未建立可靠匹配 <strong>{states['unmatched']}</strong> 张；"
            f"涉及行顺序变化的轮次 <strong>{resolved['order_rounds']['count']}</strong> 轮，"
            f"含未建立可靠匹配表格的轮次 <strong>{resolved['unmatched_rounds']['count']}</strong> 轮。"
        )
    return text


def _matching_panel_html(
    resolved: Mapping[str, Any], anchors: Mapping[str, str]
) -> str:
    """Summary panel for row-matching reliability (mechanical counts only)."""

    matching = resolved["matching"]
    modes = matching["modes"]
    states = matching["states"]
    order = resolved["order_rounds"]
    unmatched = resolved["unmatched_rounds"]

    def rounds_detail(entry: Mapping[str, Any], missing: str) -> str:
        ids = entry["ids"]
        count = entry["count"]
        if ids:
            return _round_links(ids, anchors)
        if count:
            return f'<span class="coverage-none">记录给出 {esc(count)} 轮，未列出轮次编号</span>'
        return f'<span class="coverage-none">{esc(missing)}</span>'

    other_matched = max(
        0, states["matched"] - modes["declared_key"] - modes["inferred_key"]
    )
    matched_detail = (
        f"声明键 {esc(modes['declared_key'])} 张 · 推断键 {esc(modes['inferred_key'])} 张"
    )
    if other_matched:
        matched_detail += f" · 其他已匹配方式 {esc(other_matched)} 张"
    cells = [
        (
            "已匹配",
            "Matched",
            states["matched"],
            matched_detail,
            False,
        ),
        (
            "仅顺序变化",
            "Order only",
            states["order_only"],
            "内容多重集一致，0 行内容变化；轮次："
            + rounds_detail(order, "无"),
            False,
        ),
        (
            "未建立可靠匹配",
            "Unmatched",
            states["unmatched"],
            "位置差异不计为数值变化；轮次："
            + rounds_detail(unmatched, "无"),
            states["unmatched"] > 0,
        ),
    ]
    cells_html = "".join(
        f'<div class="match-cell{" is-warning" if warning else ""}" '
        f'data-matching="{esc(key)}">'
        f'<span class="match-cell-label">{esc(label)} <span class="metric-en">{esc(en)}</span></span>'
        f'<span class="match-cell-value">{esc(value)}</span>'
        f'<span class="match-cell-detail">{detail}</span>'
        "</div>"
        for key, (label, en, value, detail, warning) in zip(
            ("matched", "order_only", "unmatched"), cells
        )
    )
    foot = (
        "按匹配方式计（row_matching_totals）："
        f"声明键 {esc(modes['declared_key'])} · 推断键 {esc(modes['inferred_key'])} · "
        f"内容多重集 {esc(modes['content_multiset'])} · 未匹配 {esc(modes['unmatched'])} · "
        f"不适用 {esc(modes['not_applicable'])}。"
        "只有键匹配或内容多重集一致的结果才计入数值变化；未建立可靠匹配的表格不触发"
        "大表变动提示。"
    )
    return (
        '<div class="match-panel">'
        '<div class="match-panel-head"><h3>行匹配可靠性</h3>'
        '<span class="block-en">Row matching</span>'
        '<span class="match-panel-tag">机械记录身份核对，不含语义判断</span></div>'
        f'<div class="match-grid">{cells_html}</div>'
        f'<p class="match-panel-foot">{foot}</p>'
        "</div>"
    )


def _matching_alert_html(
    resolved: Mapping[str, Any],
    working: Mapping[str, Any] | None,
    since: Mapping[str, Any] | None,
) -> str:
    """Top-of-report strip surfacing order-only and unreliable-match counts."""

    sources: list[tuple[str, str, Mapping[str, Any]]] = [
        ("轮次", "#summary", resolved["matching"])
    ]
    if working is not None and working["status"] == "changed":
        sources.append(
            ("当前工作区", "#working-state", working["summary"]["matching"])
        )
    if since is not None and since["status"] == "changed":
        sources.append(
            ("自上次监测以来", "#since-last-run", since["summary"]["matching"])
        )
    if not any(entry["present"] for _, _, entry in sources):
        return ""

    totals = {"matched": 0, "order_only": 0, "unmatched": 0}
    extras: list[str] = []
    for label, anchor, entry in sources:
        states = entry["states"]
        order_only = states["order_only"]
        unmatched = max(states["unmatched"], entry["modes"]["unmatched"])
        totals["matched"] += states["matched"]
        totals["order_only"] += order_only
        totals["unmatched"] += unmatched
        if entry["present"]:
            extras.append(
                f'<a class="match-alert-source" href="{anchor}">{esc(label)}：'
                f"仅顺序 {esc(order_only)} · 未匹配 {esc(unmatched)}</a>"
            )

    if totals["unmatched"]:
        cls = "match-alert is-warning"
    elif totals["order_only"]:
        cls = "match-alert is-order"
    else:
        cls = "match-alert"
    parts = [
        f'<div class="{cls}" role="note" aria-label="行匹配提示" '
        f'data-matched="{esc(totals["matched"])}" '
        f'data-order-only="{esc(totals["order_only"])}" '
        f'data-unmatched="{esc(totals["unmatched"])}">',
        "<strong>表格核对</strong><span>按对比次数统计，同一张表可在不同对比中重复出现</span>",
        f'<span class="match-alert-stat">已匹配 <b>{esc(totals["matched"])}</b> 张表</span>',
        f'<span class="match-alert-stat">仅顺序变化 <b>{esc(totals["order_only"])}</b> 张表</span>',
        f'<span class="match-alert-stat">未建立可靠匹配 <b>{esc(totals["unmatched"])}</b> 张表</span>',
        "".join(extras),
        '<a class="match-alert-link" href="#summary">查看摘要</a>',
    ]
    if totals["order_only"]:
        parts.append(
            '<span class="match-alert-note">仅顺序变化：各行内容相同，数值没有变化。</span>'
        )
    if totals["unmatched"]:
        parts.append(
            f'<p class="match-alert-warning">{esc(ORDER_DIFF_WARNING)}；'
            "位置差异不计为数值变化。</p>"
        )
    parts.append("</div>")
    return "".join(parts)


def _metric_strip_html(resolved: Mapping[str, Any]) -> str:
    fc = resolved["file_counts"]
    totals = resolved["numeric_totals"]
    metrics = [
        ("轮次", "Rounds", resolved["round_count"], "", False),
        (
            "文件变化",
            "Files",
            fc["total"],
            f"+{fc['added']} · ~{fc['modified']} · −{fc['removed']} · ⇄{fc['renamed']}",
            False,
        ),
        (
            "代码变化轮次",
            "Code",
            resolved["code"]["count"],
            "含代码或配置行差异的轮次",
            False,
        ),
        (
            "结果表变化轮次",
            "Tables",
            resolved["table"]["count"],
            "表结构、行或字段有变化的轮次",
            False,
        ),
        (
            "数值变化字段",
            "Numeric",
            totals["fields"],
            f"{totals['tables']} 张表 · {totals['rows']} 行数值变化",
            False,
        ),
        (
            "重复候选",
            "Candidates",
            resolved["repetition"]["count"],
            f"精确重复条目 {resolved['exact_duplicate_count']}",
            False,
        ),
    ]
    cells: list[str] = []
    for label, en, value, detail, signal in metrics:
        cls = "metric is-signal" if signal else "metric"
        cells.append(
            f'<div class="{cls}">'
            f'<span class="metric-label">{esc(label)} <span class="metric-en">{esc(en)}</span></span>'
            f'<span class="metric-value">{esc(value)}</span>'
            f'<span class="metric-detail">{esc(detail)}</span>'
            "</div>"
        )
    return f'<div class="metric-strip" role="list">{"".join(cells)}</div>'


def _coverage_html(
    resolved: Mapping[str, Any], anchors: Mapping[str, str]
) -> str:
    specs = [
        ("研究材料变化", "Research changes", resolved["research"]),
        ("代码变化", "Code changes", resolved["code"]),
        ("结果表变化", "Table changes", resolved["table"]),
        ("数值变化", "Numeric changes", resolved["numeric"]),
        ("重复候选", "Repetition candidates", resolved["repetition"]),
    ]
    if resolved["inventory_only"]["count"]:
        specs.append(
            ("清单轮次", "Inventory-only · no diff", resolved["inventory_only"])
        )
    rows: list[str] = []
    for label, en, entry in specs:
        ids = entry["ids"]
        count = entry["count"]
        if ids:
            links = _round_links(ids, anchors)
            value = f'<strong>{count}</strong> 轮 <span class="coverage-links">{links}</span>'
        elif count:
            value = (
                f'<strong>{count}</strong> 轮 '
                '<span class="coverage-none">未列出轮次编号</span>'
            )
        else:
            value = '<strong>0</strong> 轮 <span class="coverage-none">无</span>'
        rows.append(
            '<div class="coverage-row">'
            f'<span class="coverage-label">{esc(label)}<small>{esc(en)}</small></span>'
            f'<span class="coverage-value">{value}</span></div>'
        )
    return f'<div class="coverage">{"".join(rows)}</div>'


def _summary_section_html(
    resolved: Mapping[str, Any],
    anchors: Mapping[str, str],
) -> str:
    table_totals = resolved["table_totals"]
    has_table_totals = any(
        table_totals[key] for key in ("changed_rows", "rows_added", "rows_removed")
    )
    matching_present = bool(resolved.get("matching_present"))
    matching_states = (
        resolved["matching"]["states"] if matching_present else {}
    )
    excluded_note = ""
    if matching_present and resolved["matching"].get("tables", 0) and (
        matching_states.get("unmatched") or matching_states.get("order_only")
    ):
        excluded_note = (
            "无法匹配或仅调整行序的表格已排除。"
        )
    table_totals_html = ""
    if has_table_totals:
        table_totals_html = (
            '<p class="summary-footnote">结果表合计（全部已记录结果表）：'
            f"<strong>{esc(table_totals['changed_rows'])}</strong> 行有变化、"
            f"新增 <strong>{esc(table_totals['rows_added'])}</strong> 行、"
            f"删除 <strong>{esc(table_totals['rows_removed'])}</strong> 行；"
            f"仅列出可核对的行数。{esc(excluded_note)}</p>"
        )
    matching_html = (
        _matching_panel_html(resolved, anchors)
        if matching_present
        else ""
    )
    unmatched_note = ""
    if (
        matching_present
        and resolved["matching"].get("tables", 0)
        and matching_states.get("unmatched")
    ):
        unmatched_note = (
            '<p class="summary-footnote">无法对齐的表格仅列出位置差异，'
            "不计入数值变化、结果表变化行合计或大表变动提示。</p>"
        )
    return (
        _section_head(
            "01",
            "摘要",
            "各轮文件和结果表变动",
            "同一文件在不同轮次改动，会分别计数。",
        )
        + _metric_strip_html(resolved)
        + _coverage_html(resolved, anchors)
        + matching_html
        + '<p class="summary-footnote">文件计数按变更条目计；结果表与字段按记录中的逐表比较计数。'
        "方向与大小只描述数值变化，不代表研究质量或结论好坏。</p>"
        + table_totals_html
        + unmatched_note
    )


def _workspace_status_badge_html(status: str) -> str:
    label, en = WORKSPACE_STATUS_LABELS.get(status, ("状态未记录", ""))
    cls = {
        "clean": "status-clean",
        "changed": "status-changed",
        "baseline_established": "status-baseline",
        "unavailable": "status-unavailable",
    }.get(status, "status-unavailable")
    return (
        f'<span class="status-badge {cls}" data-status="{esc(status)}">{esc(label)}'
        f'<span class="status-en">{esc(en)}</span></span>'
    )


def _changeset_base_html(base: Mapping[str, str]) -> str:
    items: list[str] = []
    kind_label = WORKSPACE_BASE_LABELS.get(base.get("kind") or "", "")
    if kind_label:
        items.append(
            '<span class="meta-item"><span class="meta-label">对比基准</span>'
            f"<span>{esc(kind_label)}</span></span>"
        )
    if base.get("ref"):
        items.append(
            '<span class="meta-item"><span class="meta-label">基准引用</span>'
            f'<code>{esc(base["ref"])}</code></span>'
        )
    if base.get("subject"):
        items.append(
            '<span class="meta-item"><span class="meta-label">基准说明</span>'
            f'<span>{esc(base["subject"])}</span></span>'
        )
    if base.get("run_id"):
        items.append(
            '<span class="meta-item"><span class="meta-label">运行编号</span>'
            f'<code>{esc(base["run_id"])}</code></span>'
        )
    if base.get("generated_at"):
        items.append(
            '<span class="meta-item"><span class="meta-label">基线时间</span>'
            f'<span>{esc(base["generated_at"])}</span></span>'
        )
    return "".join(items)


def _changeset_card_html(cs: Mapping[str, Any]) -> str:
    status = cs["status"]
    kind_label, kind_en = WORKSPACE_KIND_LABELS.get(cs["kind"], ("", ""))
    parts = [
        f'<div class="changeset-card" data-status="{esc(status)}" '
        f'data-kind="{esc(cs["kind"])}">',
        '<div class="changeset-status">',
    ]
    parts.append(_workspace_status_badge_html(status))
    if kind_label:
        parts.append(
            f'<span class="changeset-kind">{esc(kind_label)} '
            f'<span class="block-en">{esc(kind_en)}</span></span>'
        )
    else:
        parts.append('<span class="changeset-kind">工作区视图</span>')
    parts.append("</div>")
    base_html = _changeset_base_html(cs["base"])
    if base_html:
        parts.append(f'<div class="changeset-base">{base_html}</div>')
    if status == "changed":
        resolved = cs["summary"]
        fc = resolved["file_counts"]
        totals = resolved["numeric_totals"]
        code = cs["code"]
        changed_files = "—"
        if code is not None and code.get("changed_files") is not None:
            changed_files = str(code["changed_files"])
        counts = [
            f"<span>文件变化 <strong>{esc(fc['total'])}</strong></span>",
            f"<span>代码变更文件 <strong>{esc(changed_files)}</strong></span>",
            f"<span>结果表 <strong>{esc(len(cs['tables']))}</strong> 张</span>",
            f"<span>数值变化字段 <strong>{esc(totals['fields'])}</strong></span>",
            f"<span>数值变化行 <strong>{esc(totals['rows'])}</strong></span>",
        ]
        matching = resolved["matching"]
        if matching["present"]:
            states = matching["states"]
            unmatched = max(states["unmatched"], matching["modes"]["unmatched"])
            counts.append(
                f"<span>仅顺序变化 <strong>{esc(states['order_only'])}</strong> 张</span>"
            )
            counts.append(
                f"<span>未建立可靠匹配 <strong>{esc(unmatched)}</strong> 张</span>"
            )
        parts.append(f'<div class="changeset-counts">{"".join(counts)}</div>')
    parts.append("</div>")
    return "".join(parts)


def _changeset_message_html(cs: Mapping[str, Any], mode: str) -> str:
    status = cs["status"]
    text = CHANGESET_SUMMARY_MAP[mode].get(status, "")
    cls = {
        "clean": "is-clean",
        "changed": "is-changed",
        "baseline_established": "is-baseline",
        "unavailable": "is-unavailable",
    }.get(status, "is-unavailable")
    return f'<p class="changeset-message {cls}">{esc(text)}</p>'


def _changeset_body_html(
    cs: Mapping[str, Any] | None,
    *,
    mode: str,
    anchors: Mapping[str, str],
) -> str:
    texts = CHANGESET_SUMMARY_MAP[mode]
    if cs is None:
        return f'<p class="empty-state">{esc(texts["missing"])}</p>'
    status = cs["status"]
    parts = [_changeset_card_html(cs), _changeset_message_html(cs, mode)]
    if cs["notes"]:
        parts.append(
            '<div class="changeset-notes">'
            + _block_head("记录说明", "Notes", f"{len(cs['notes'])} 条")
            + '<ul class="note-list">'
            + "".join(f"<li>{esc(note)}</li>" for note in cs["notes"])
            + "</ul></div>"
        )
    if cs["limitations"]:
        parts.append(
            '<div class="changeset-notes">'
            + _block_head("限制", "Limitations", f"{len(cs['limitations'])} 条")
            + '<ul class="limitation-list">'
            + "".join(f"<li>{esc(item)}</li>" for item in cs["limitations"])
            + "</ul></div>"
        )
    if status == "changed":
        if not cs["has_details"]:
            parts.append(
                '<p class="empty-state">状态记录为有变化，但记录未提供文件、代码或结果明细。</p>'
            )
        else:
            view = cs["view"]
            subject = texts["subject"]
            parts.append(
                '<div class="changeset-details">'
                f'<section class="block">{_files_html(view, empty_subject=subject, allow_inventory=False)}</section>'
                f'<section class="block">{_code_html(view, subject=subject)}</section>'
                f'<section class="block">{_tables_html(view, anchors, empty_subject=subject)}</section>'
                "</div>"
            )
    elif cs["has_details"]:
        status_label = WORKSPACE_STATUS_LABELS.get(status, ("状态未记录", ""))[0]
        parts.append(
            '<p class="standing-caveat"><strong>状态与明细不一致 / Status takes precedence</strong>'
            f"记录状态为「{esc(status_label)}」，但附带非空差异明细；本报告以状态为准，"
            "不把附带明细呈现为变化。</p>"
        )
    return "".join(parts)


def _messages(value: Any) -> list[str]:
    messages: list[str] = []
    for item in _list(value):
        if isinstance(item, Mapping):
            text = _text(
                item.get("message")
                or item.get("text")
                or item.get("note")
                or item.get("description")
                or item.get("label")
            )
            if not text:
                text = _plain(item)
        else:
            text = _text(item)
        if text:
            messages.append(text)
    return messages


def _method_label(value: Any) -> tuple[str, str]:
    if isinstance(value, Mapping):
        token = _text(
            value.get("name") or value.get("method") or value.get("kind") or value.get("id")
        )
        raw = _plain(value)
    else:
        token = _text(value)
        raw = token
    return METHOD_LABELS.get(token.lower(), ""), raw


def _confidence_label(value: Any) -> tuple[str, str]:
    if isinstance(value, Mapping):
        token = _text(value.get("name") or value.get("level") or value.get("value"))
        raw = _plain(value)
    else:
        token = _text(value)
        raw = token
    return CONFIDENCE_LABELS.get(token.lower(), ""), raw


def _method_html(
    observations: Mapping[str, Any],
    views: list[Mapping[str, Any]],
    resolved: Mapping[str, Any],
    timestamp: str,
    semantic_included: bool,
) -> str:
    kind = _text(observations.get("kind"))
    version = _text(observations.get("observation_version"))
    workspace_version = _text(observations.get("workspace_version"))
    method_label, method_raw = _method_label(observations.get("method"))
    confidence_label, confidence_raw = _confidence_label(observations.get("confidence"))
    project = _mapping(observations.get("project"))
    project_title = _text(project.get("title")) or "未命名项目"
    project_id = _text(project.get("id")) or "未记录"

    method_html = (
        f"{esc(method_label)} <span class=\"meta-label\">{esc(method_raw)}</span>"
        if method_label and method_raw and method_label != method_raw
        else esc(method_label or method_raw or "未记录")
    )
    confidence_html = (
        f"{esc(confidence_label)} <span class=\"meta-label\">{esc(confidence_raw)}</span>"
        if confidence_label and confidence_raw and confidence_label != confidence_raw
        else esc(confidence_label or confidence_raw or "未记录")
    )
    semantic_value = "未包含" if not semantic_included else "记录标记为包含（不展示）"
    kv_rows = [
        ("记录类型", esc(kind or "未记录")),
        ("观测版本", esc(version or "未记录")),
        ("观测方法", method_html),
        ("置信度", confidence_html),
        ("生成时间", esc(timestamp)),
        ("语义层", esc(semantic_value)),
        ("项目", f"{esc(project_title)} <span class=\"meta-label\">{esc(project_id)}</span>"),
    ]
    if workspace_version:
        kv_rows.insert(2, ("工作区视图版本", esc(workspace_version)))
    kv = "".join(
        f'<div class="kv-row"><dt>{esc(label)}</dt><dd>{value}</dd></div>'
        for label, value in kv_rows
    )

    warnings: list[str] = []
    if kind and kind != "mechanical_observation":
        warnings.append(
            f'记录 kind 为「{esc(kind)}」，不是预期的 mechanical_observation；'
            "本报告按现有字段尽力呈现，不补造缺失内容。"
        )
    if semantic_included:
        warnings.append(
            "记录的 semantic_layer.included 为 true，与 Basic 无模型边界不一致；"
            "本报告仍不展示或生成语义判断。"
        )

    limitation_messages = _messages(observations.get("limitations")) + _messages(
        resolved.get("summary_limitations")
    )
    limitation_messages = _dedupe(limitation_messages)
    if limitation_messages:
        limitations_html = (
            '<ul class="limitation-list">'
            + "".join(f"<li>{esc(item)}</li>" for item in limitation_messages)
            + "</ul>"
        )
    else:
        limitations_html = '<p class="empty-inline">记录未列出额外限制。</p>'

    method_key = method_raw.lower()
    source_kinds = {view["source"]["kind"] for view in views if view["source"]["kind"]}
    inventory_count = resolved["inventory_only"]["count"]
    method_is_git = method_key in {"git-history", "git"}
    non_git = (
        method_key in NON_GIT_METHODS
        or inventory_count > 0
        or bool(source_kinds & NON_GIT_SOURCE_KINDS)
    )
    if method_is_git and not inventory_count and not (source_kinds & NON_GIT_SOURCE_KINDS):
        non_git = False
    non_git_html = ""
    if non_git:
        label = method_label or method_raw or "非 Git 来源"
        if method_is_git and inventory_count:
            non_git_html = (
                '<p class="standing-caveat"><strong>部分轮次为清单回退 / Partial non-Git fallback</strong>'
                f"本次记录的方法为「{esc(label)}」，但其中 {inventory_count} 轮来自当前文件清单"
                "（无历史差异）：这些轮次的文件清单、代码行与表格结构计数只能说明当前状态，"
                "不能当作前后变化；未记录的历史差异无法从清单中推断。</p>"
            )
        else:
            non_git_html = (
                '<p class="standing-caveat"><strong>非 Git 回退 / Non-Git fallback</strong>'
                f"本次记录的观测方法为「{esc(label)}」。该来源不提供 Git 历史差异：文件清单、"
                "代码行与表格结构计数只能说明记录中的当前状态，不能当作前后变化；"
                "未记录的历史差异无法从清单中推断。</p>"
            )
    warning_html = "".join(
        f'<p class="record-warning">{warning}</p>' for warning in warnings
    )
    rules = "".join(
        f'<li><span class="rule-label">{esc(label)}</span>　{esc(text)}</li>'
        for label, text in STATIC_RULES
    )
    return (
        _section_head(
            "07",
            "方法与限制",
            "记录方法、置信度、限制与机械规则",
            "Basic 不调用模型，也不做语义判断。",
        )
        + '<div class="method-grid">'
        '<section class="method-panel">'
        f'<h3>观测设置 <span class="block-en">Setup</span></h3><dl class="kv">{kv}</dl>'
        "</section>"
        '<section class="method-panel">'
        f'<h3>限制与规则 <span class="block-en">Limits &amp; rules</span></h3>'
        f"{warning_html}{non_git_html}"
        f'<p class="movement-key"><strong>记录中的限制</strong></p>{limitations_html}'
        '<p class="movement-key" style="margin-top:14px"><strong>Basic 固定规则边界</strong></p>'
        f'<ul class="rule-list">{rules}</ul>'
        "</section></div>"
    )


def _snapshot_html(
    resolved: Mapping[str, Any],
    method_short: str,
    confidence_short: str,
    timestamp: str,
    version: str,
    project_id: str,
) -> str:
    facts = [
        ("项目编号", esc(project_id)),
        ("观测版本", esc(version or "未记录")),
        ("观测方法", esc(method_short or "未记录")),
        ("置信度", esc(confidence_short or "未记录")),
        ("生成时间", esc(timestamp)),
        ("重复候选", f'{resolved["repetition"]["count"]} 轮'),
        ("精确重复条目", str(resolved["exact_duplicate_count"])),
    ]
    if resolved.get("matching_present"):
        states = resolved["matching"]["states"]
        facts.append(("仅顺序变化", f"{states['order_only']} 张表"))
        facts.append(("未建立可靠匹配", f"{states['unmatched']} 张表"))
    rows = "".join(
        f'<div class="snapshot-fact"><dt>{esc(label)}</dt><dd>{value}</dd></div>'
        for label, value in facts
    )
    return (
        '<aside class="snapshot-card" aria-label="观测记录">'
        '<div class="snapshot-kicker">Observation record / 观测记录</div>'
        '<div class="snapshot-lead">'
        f'<span class="snapshot-number">{resolved["round_count"]}</span>'
        '<span class="snapshot-label">记录轮次<small>Rounds observed</small></span>'
        "</div>"
        f'<dl class="snapshot-facts">{rows}</dl>'
        "</aside>"
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def _reading_note(data: Mapping[str, Any], views: list[Mapping[str, Any]]) -> str:
    """Summarise confirmed findings only. Do not treat missing comparisons as zero."""
    n = data["round_count"]
    if not n:
        return "暂时没有可比较的轮次。"
    numeric = data["numeric_totals"]
    matched = [(v, t) for v in views for t in v["tables"]
               if (t.get("matching") or {}).get("status") == "matched"
               and t.get("changed_rows") and any(f["numeric_changed"] for f in t["fields"])]
    if len(matched) == 1 and numeric["tables"] == 1 and numeric["rows"]:
        view, table = matched[0]
        name = esc(table["path"].split("/")[-1])
        note = (f"第 {esc(view['rid'])} 轮，<code>{name}</code> 中有 "
                f"<strong>{numeric['rows']}</strong> 行的数值发生了变化。")
    elif numeric["rows"]:
        note = f"这 {n} 轮里，共有 <strong>{numeric['rows']}</strong> 行数值发生了变化。"
    else:
        note = f"本次记录了 {n} 轮，按行匹配的表格中未记录数值增减。其他格式和缺失值变化请查看研究历程。"
    if data.get("matching_present"):
        states = data["matching"]["states"]
        if states["order_only"]:
            note += f"有 {states['order_only']} 张表只调整了行的顺序。"
        if states["unmatched"]:
            note += (f"另有 {states['unmatched']} 张表无法逐行对应，"
                     "未计入数值比较。")
    return note


def _round_index(views: list[Mapping[str, Any]]) -> str:
    if not views:
        return ""
    rows = "".join(
        f'<a href="#{esc(v["anchor"])}"><span>{esc(v["rid"])}</span>'
        f'<b>{esc(v["title"] or "查看记录")}</b></a>'
        for v in reversed(views[-3:])
    )
    return f'<nav aria-label="最近轮次"><h2>最近记录</h2>{rows}</nav>'


def render_basic_report(
    observations: Mapping[str, Any],
    *,
    generated_at: str | None = None,
    round_history: Mapping[str, Any] | None = None,
) -> str:
    """Render an offline, self-contained Basic mechanical observation report.

    Parameters
    ----------
    observations:
        The mechanical observation record (schema v0.1 or v0.2).  Missing or
        partial fields, including ``matching`` and the workspace ChangeSets, are
        tolerated and rendered as empty states instead of raising.
    generated_at:
        Optional timestamp shown in the report.  When omitted, the record's
        own ``generated_at`` is used; the renderer never reads the clock.
    """

    obs = observations if isinstance(observations, Mapping) else {}
    project = _mapping(obs.get("project"))
    project_title = _text(project.get("title")) or _text(project.get("name")) or "未命名项目"
    project_id = _text(project.get("id")) or "未记录"
    version = _text(obs.get("observation_version"))
    kind = _text(obs.get("kind"))
    raw_timestamp = obs.get("generated_at") if generated_at is None else generated_at
    timestamp = _text(raw_timestamp) or "未记录"
    semantic_layer = _mapping(obs.get("semantic_layer"))
    semantic_included = _truthy(semantic_layer.get("included"))
    semantic_line = SEMANTIC_INCLUDED_TEXT if semantic_included else SEMANTIC_ABSENT_TEXT

    views = _build_round_views(obs)
    if _mapping(obs.get("folder_history")).get("version") == 1:
        from .folder_report import render_folder_report
        return render_folder_report(
            obs, timestamp, english=False, css=CSS,
            since_html=_changeset_body_html(_normalize_changeset(obs.get("since_last_run")), mode="since", anchors={}),
            working_html=_changeset_body_html(_normalize_changeset(obs.get("working_state")), mode="working", anchors={}),
            statements_html=_explicit_statements_section_html({**obs, "rounds": []}, []),
        )
    history_html = (
        render_round_history_html(round_history, audit_links=False)
        if isinstance(round_history, Mapping) and round_history.get("available")
        else ""
    )
    history_block = f"\n{history_html}" if history_html else ""
    highlights: dict[str, str] = {}
    if history_html:
        digest = _mapping(round_history.get("history_digest"))
        for item in digest.get("items") or []:
            if not isinstance(item, Mapping) or not item.get("summary"):
                continue
            rid = _text(item.get("round_id"))
            prefix = "候选 · " if item.get("candidate") else ""
            highlights[rid] = highlights.get(rid, "") + (
                f'<p><strong>{prefix}{esc(item["summary"])}</strong><br>'
                f'{esc(item.get("detail") or "")}</p>'
            )
    anchors: dict[str, str] = {}
    for view in views:
        anchors.setdefault(view["rid"], view["anchor"])
    resolved = _resolve_summary(obs.get("summary"), views)
    working = _normalize_changeset(obs.get("working_state"))
    since = _normalize_changeset(obs.get("since_last_run"))
    reading_note = _reading_note(resolved, views)
    if views and resolved["inventory_only"]["count"] == len(views):
        reading_note = "当前只有文件清单，无法据此确定历史变化。"
        baseline = _mapping(obs.get("since_last_run"))
        if baseline.get("status") == "baseline_established":
            reading_note = "首次记录已保存。修改项目后，再次运行即可查看前后变化。"
        elif baseline.get("status") == "changed":
            counts = _mapping(baseline.get("summary"))
            total = _mapping(counts.get("file_change_counts")).get("total")
            rows = _mapping(counts.get("numeric_change_totals")).get("rows")
            reading_note = (
                f'与上次记录相比，{esc(total)} 个文件有变化。已匹配的表格中有 {esc(rows)} 行数值改变。'
                '<a href="#since-last-run">查看本次对比 ↓</a>'
            )
    matching_alert = _matching_alert_html(resolved, working, since)

    method_label, method_raw = _method_label(obs.get("method"))
    confidence_label, confidence_raw = _confidence_label(obs.get("confidence"))
    method_short = method_label or method_raw
    confidence_short = (
        f"{confidence_label}（{confidence_raw}）"
        if confidence_label and confidence_raw and confidence_label != confidence_raw
        else confidence_label or confidence_raw
    )

    summary_section = _summary_section_html(resolved, anchors)
    numeric_section = (
        _section_head(
            "02",
            "历史数值变化",
            "结果表的行数、变化行数与字段均值前后",
            "↑ ↓ 只表示数值方向，不表示变好或变坏。",
        )
        + _numeric_history_html(views, anchors)
    )
    timeline_section = (
        _section_head(
            "03",
            "轮次时间线",
            "逐轮列出文件、代码、结果表、重复候选与注记",
            "展开任意一轮查看细节。",
        )
        + _chronology_html(views)
        + (
            "".join(_round_html(view, anchors, highlights.get(view["rid"], "")) for view in views)
            if views
            else f'<p class="empty-state">{esc(EMPTY_ROUNDS_TEXT)}</p>'
        )
    )
    working_section = (
        _section_head(
            "04",
            "当前工作区",
            "对照最近一次提交，列出尚未提交的改动",
            "未提交改动只是当前状态，不并入轮次历史。",
        )
        + _changeset_body_html(working, mode="working", anchors=anchors)
    )
    since_section = (
        _section_head(
            "05",
            "自上次监测以来",
            "与上次运行时保存的文件对比",
            "首次运行只建立基线；之后才比较。",
        )
        + _changeset_body_html(since, mode="since", anchors=anchors)
    )
    repetition_section = (
        _section_head(
            "06",
            "重复候选",
            "哪些轮次改动了相同的文件，哪些文件内容完全一致",
            "候选不等于停滞、低效或重复劳动。",
        )
        + _repetition_section_html(views, resolved, anchors)
    )
    method_section = _method_html(
        obs, views, resolved, timestamp, semantic_included
    )
    statements_section = (
        _section_head(
            "08",
            "显式陈述变化",
            "仅比对明确标注的研究问题、假设、方法、结论与证据引用，保留前后原文、来源与覆盖限制",
            "规则识别只帮助核对显式措辞变化，不判断研究质量或真实性。",
        )
        + _explicit_statements_section_html(obs, views)
    )
    snapshot = _snapshot_html(
        resolved,
        method_short,
        confidence_short,
        timestamp,
        version,
        project_id,
    )
    matching_footer = ""
    if resolved["matching_present"]:
        states = resolved["matching"]["states"]
        matching_footer = (
            f" · 仅顺序变化 {states['order_only']} 张表"
            f" · 未建立可靠匹配 {states['unmatched']} 张表"
        )

    toc = (
        (
            '<a class="toc-link" href="#research-history">'
            '<span class="toc-num">00</span><span class="toc-cn">研究历程</span>'
            '<span class="toc-en">Research history</span></a>'
            if history_html
            else ""
        )
        +
        '<a class="toc-link" href="#summary">'
        '<span class="toc-num">01</span><span class="toc-cn">摘要</span>'
        '<span class="toc-en">Summary</span></a>'
        '<a class="toc-link" href="#numeric-history">'
        '<span class="toc-num">02</span><span class="toc-cn">历史数值变化</span>'
        '<span class="toc-en">Numeric history</span></a>'
        '<a class="toc-link" href="#timeline">'
        '<span class="toc-num">03</span><span class="toc-cn">轮次时间线</span>'
        '<span class="toc-en">Timeline</span></a>'
        '<a class="toc-link" href="#working-state">'
        '<span class="toc-num">04</span><span class="toc-cn">当前工作区</span>'
        '<span class="toc-en">Working state</span></a>'
        '<a class="toc-link" href="#since-last-run">'
        '<span class="toc-num">05</span><span class="toc-cn">自上次监测以来</span>'
        '<span class="toc-en">Since last run</span></a>'
        '<a class="toc-link" href="#repetition">'
        '<span class="toc-num">06</span><span class="toc-cn">重复候选</span>'
        '<span class="toc-en">Candidates</span></a>'
        '<a class="toc-link" href="#method">'
        '<span class="toc-num">07</span><span class="toc-cn">方法与限制</span>'
        '<span class="toc-en">Method &amp; limits</span></a>'
        '<a class="toc-link" href="#explicit-statements">'
        '<span class="toc-num">08</span><span class="toc-cn">显式陈述变化</span>'
        '<span class="toc-en">Explicit statements</span></a>'
    )

    page_title = f"{project_title} · 项目变化记录 · Roundweft"
    semantic_flag = "true" if semantic_included else "false"

    return f"""<!doctype html>
<html lang="zh-CN" data-mode="basic">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta name="description" content="Roundweft Basic：不调用模型的客观机械观测报告，记录文件、代码、结果表与数值的前后变化。">
<title>{esc(page_title)}</title>
<style>{CSS}</style>
</head>
<body>
<a class="skip-link" href="#main">跳到正文</a>
<header class="topbar">
  <div class="topbar-inner">
    <a class="brand" href="#overview" aria-label="Roundweft Basic 观测报告顶部">
      <span class="brand-name">Roundweft</span> <small>{__version__}</small>
      <span class="brand-mode">Basic</span>
    </a>
    <span class="topbar-context">项目变化记录</span>
    <div class="topbar-actions">
      <span class="boundary-badge"><span class="boundary-dot" aria-hidden="true"></span>No model calls · 未调用模型</span>
      <span class="topbar-chip">记录格式 / Schema v{esc(version or "—")}</span>
    </div>
  </div>
</header>

<div class="app-shell">
  <aside class="sidebar" aria-label="报告目录">
    <div class="toc-title">目录</div>
    <nav class="toc" aria-label="章节">
      {toc}
    </nav>
    <div class="sidebar-foot">
      <strong>阅读提示</strong>
      <span>点击轮次可查看对应的文件和结果表。</span>
    </div>
  </aside>

  <main class="main" id="main">
    <section class="hero" id="overview" aria-labelledby="report-title">
      <div class="hero-copy">
        <div class="date-line">{esc(method_short)}　 /　{esc(timestamp[:10])}</div>
        <h1 id="report-title">{esc(project_title)}</h1>
        <p class="lede">{reading_note}</p>
        <p class="read-links"><a href="#numeric-history">查看数值对比 ↓</a><a href="#timeline">逐轮查看 ↓</a></p>
      </div>
      <div class="report-index">{_round_index(views)}</div>
    </section>
    <p class="scope-line">{esc(BOUNDARY_TEXT)}</p>
    <details class="record-meta">
      <summary>报告信息与统计口径</summary>
      {snapshot}
      <p class="semantic-layer" data-semantic-included="{semantic_flag}">{esc(semantic_line)}</p>
      <p class="summary-lead">{_summary_lead_html(resolved)}</p>
    </details>
    {matching_alert}{history_block}

    <section class="section" id="summary">
      {summary_section}
    </section>

    <section class="section" id="numeric-history">
      {numeric_section}
    </section>

    <section class="section" id="timeline">
      {timeline_section}
    </section>

    <section class="section" id="working-state">
      {working_section}
    </section>

    <section class="section" id="since-last-run">
      {since_section}
    </section>

    <section class="section" id="repetition">
      {repetition_section}
    </section>

    <section class="section" id="method">
      {method_section}
    </section>

    <section class="section" id="explicit-statements">
      {statements_section}
    </section>

    <footer>
      <span><strong>Roundweft Basic</strong> · mechanical observation · offline HTML</span>
      <span>{resolved["round_count"]} 轮 · {resolved["numeric_totals"]["fields"]} 个数值变化字段 · {resolved["repetition"]["count"]} 个重复候选{matching_footer} · 未调用模型 · 不含语义判断 · {esc(timestamp)}</span>
    </footer>
  </main>
</div>
</body>
</html>
"""


__all__ = [
    "render_basic_report",
    "BOUNDARY_TEXT",
    "ORDER_DIFF_WARNING",
    "SEMANTIC_ABSENT_TEXT",
    "SECTION_ANCHORS",
]
