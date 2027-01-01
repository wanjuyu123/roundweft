"""Static tracking of Python model definitions and calls across rounds.

This module turns :mod:`roundweft.python_static` analyses into deterministic
round-to-round candidate events for the research history:

* ``model_definition_changed`` — the same bound model variable/class keeps its
  class but its static constructor parameters change;
* ``model_replaced`` — the class bound to a model variable changes (including
  reassignment through an alias);
* ``model_call_changed`` — a ``fit`` or ``predict``-family call site invokes a
  model of another class than in the previous round;
* ``model_added`` / ``model_removed`` for model bindings that appear or vanish.

Only Python source text is parsed with :func:`ast.parse` inside
:mod:`roundweft.python_static`; nothing is imported, executed or evaluated.
Every event is a static candidate.  ``execution.confirmed`` is always ``False``
and the output carries that boundary explicitly.  Formatting-only code changes
produce no model events because comparison uses the parsed structures, not the
raw text.

Dynamic or unresolved constructs reported by the analyzer are preserved in the
``unresolved`` / ``uncertainties`` fields rather than guessed into events.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from .python_static import ANALYSIS_VERSION, analyze_python_source

__all__ = [
    "MODEL_TRACKING_VERSION",
    "MAX_MODEL_FILES",
    "MAX_MODEL_EVENTS_PER_ROUND",
    "MAX_MODEL_ENTITIES",
    "analyze_python_models",
]

MODEL_TRACKING_VERSION = "0.1"
MAX_MODEL_FILES = 20
MAX_MODEL_EVENTS_PER_ROUND = 24
MAX_MODEL_ENTITIES = 40
MAX_SOURCE_CHARS = 300_000
MAX_NODES = 100_000

#: Constructor arguments that only change sampling/reproducibility and are not
#: treated as model-definition changes.
_SEED_PARAM_KEYS = {
    "random_state",
    "seed",
    "random_seed",
    "rng",
    "n_jobs",
    "verbose",
}

EXECUTION = {"confirmed": False, "reason": "static_analysis_only"}


def _number(value: Any) -> str:
    """Stable string for JSON values used in parameter comparison."""

    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return f"{value:.12g}" if isinstance(value, float) else str(value)
    if value is None:
        return "null"
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return str(value)


def _stable_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, default=str)


def _param_changes(
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Return substantive constructor parameter changes (ignoring seeds)."""

    before = before if isinstance(before, Mapping) else {}
    after = after if isinstance(after, Mapping) else {}
    keys = sorted(set(before) | set(after))
    changed: list[dict[str, Any]] = []
    seed_only: list[str] = []
    for key in keys:
        if key in _SEED_PARAM_KEYS:
            if before.get(key) != after.get(key):
                seed_only.append(key)
            continue
        before_value = before.get(key)
        after_value = after.get(key)
        if before_value == "<expr>" or after_value == "<expr>":
            # Dynamic/unresolved expression; do not guess whether it is equal.
            if _number(before_value) != _number(after_value):
                seed_only.append(key)
            continue
        if _number(before_value) != _number(after_value):
            changed.append(
                {
                    "parameter": key,
                    "before": before_value,
                    "after": after_value,
                    "before_text": _number(before_value),
                    "after_text": _number(after_value),
                }
            )
    return {"changed": changed, "seed_or_dynamic_only": sorted(set(seed_only))}


def _slim_model(item: Mapping[str, Any], path: str) -> dict[str, Any]:
    return {
        "path": path,
        "class": str(item.get("class") or ""),
        "qualified_name": str(item.get("qualified_name") or ""),
        "role": str(item.get("role") or ""),
        "variable": str(item.get("variable") or item.get("model_variable") or ""),
        "line": item.get("line"),
        "locator": str(item.get("locator") or ""),
        "scope": str(item.get("scope") or ""),
        "params": item.get("params") if isinstance(item.get("params"), Mapping) else {},
        "training_methods": list(item.get("training_methods") or []),
        "prediction_methods": list(item.get("prediction_methods") or []),
    }


def _slim_call(item: Mapping[str, Any], path: str) -> dict[str, Any]:
    return {
        "path": path,
        "class": str(item.get("class") or ""),
        "qualified_name": str(item.get("qualified_name") or ""),
        "model_id": str(item.get("model_id") or ""),
        "variable": str(item.get("model_variable") or item.get("variable") or ""),
        "method": str(item.get("method") or ""),
        "kind": str(item.get("kind") or ""),
        "line": item.get("line"),
        "locator": str(item.get("locator") or ""),
        "scope": str(item.get("scope") or ""),
        "receiver": str(item.get("receiver") or ""),
        "resolution": str(item.get("resolution") or ""),
        "confidence": str(item.get("confidence") or ""),
    }


def _slim_reassignment(item: Mapping[str, Any], path: str) -> dict[str, Any]:
    return {
        "path": path,
        "variable": str(item.get("variable") or ""),
        "scope": str(item.get("scope") or ""),
        "previous_class": str(item.get("previous_class") or ""),
        "new_class": str(item.get("new_class") or ""),
        "line": item.get("line"),
        "locator": str(item.get("locator") or ""),
        "kind": str(item.get("kind") or ""),
    }


def _slim_unresolved(item: Mapping[str, Any], path: str) -> dict[str, Any]:
    return {
        "path": path,
        "kind": str(item.get("reason") or item.get("kind") or ""),
        "message": str(item.get("message") or ""),
        "line": item.get("line"),
        "locator": str(item.get("locator") or ""),
        "scope": str(item.get("scope") or ""),
    }


def _analysis_summary(item: Mapping[str, Any], path: str) -> dict[str, Any]:
    return {
        "path": path,
        "class": str(item.get("class") or ""),
        "variable": str(item.get("variable") or ""),
        "role": str(item.get("role") or ""),
        "line": item.get("line"),
        "locator": str(item.get("locator") or ""),
        "scope": str(item.get("scope") or ""),
    }


def _analyze_file(path: str, source: Any) -> dict[str, Any]:
    if not isinstance(source, str):
        return {
            "path": path,
            "ok": False,
            "error": {"kind": "source_not_text", "message": "source is not text"},
            "syntax_error": None,
            "defined_models": [],
            "called_models": [],
            "training_calls": [],
            "prediction_calls": [],
            "reassignments": [],
            "unresolved": [],
            "uncertainties": [],
            "execution": dict(EXECUTION),
        }
    if len(source) > MAX_SOURCE_CHARS:
        return {
            "path": path,
            "ok": False,
            "error": {
                "kind": "source_too_large",
                "message": f"source has {len(source)} characters (cap {MAX_SOURCE_CHARS})",
            },
            "syntax_error": None,
            "defined_models": [],
            "called_models": [],
            "training_calls": [],
            "prediction_calls": [],
            "reassignments": [],
            "unresolved": [],
            "uncertainties": [],
            "execution": dict(EXECUTION),
        }
    result = analyze_python_source(
        source, path=path, max_chars=MAX_SOURCE_CHARS, max_nodes=MAX_NODES
    )
    return {
        "path": path,
        "ok": bool(result.get("ok")),
        "error": result.get("error"),
        "syntax_error": result.get("syntax_error"),
        "defined_models": [
            _slim_model(item, path)
            for item in result.get("defined_models") or []
            if isinstance(item, Mapping)
        ],
        "called_models": [
            _slim_model(item, path)
            for item in result.get("called_models") or []
            if isinstance(item, Mapping)
        ],
        "training_calls": [
            _slim_call(item, path)
            for item in result.get("training_calls") or []
            if isinstance(item, Mapping)
        ],
        "prediction_calls": [
            _slim_call(item, path)
            for item in result.get("prediction_calls") or []
            if isinstance(item, Mapping)
        ],
        "reassignments": [
            _slim_reassignment(item, path)
            for item in result.get("reassignments") or []
            if isinstance(item, Mapping)
        ],
        "unresolved": [
            _slim_unresolved(item, path)
            for item in result.get("unresolved") or []
            if isinstance(item, Mapping)
        ],
        "uncertainties": [
            item
            for item in result.get("uncertainties") or []
            if isinstance(item, Mapping)
        ],
        "execution": dict(EXECUTION),
    }


def _collect_sources(
    sources: Mapping[str, Any] | None,
    *,
    max_files: int = MAX_MODEL_FILES,
) -> tuple[list[tuple[str, Any]], list[dict[str, Any]], int]:
    if not isinstance(sources, Mapping):
        return [], [], 0
    selected = sorted(
        (
            (str(path), source)
            for path, source in sources.items()
            if isinstance(path, str) and path.casefold().endswith(".py")
        ),
        key=lambda item: item[0],
    )
    total = len(selected)
    if total > max_files:
        selected = selected[:max_files]
    return selected, [], total


def _effective_definitions(
    defined: Sequence[Mapping[str, Any]],
) -> dict[tuple[str, str], Mapping[str, Any]]:
    effective: dict[tuple[str, str], Mapping[str, Any]] = {}
    for item in defined:
        if not isinstance(item, Mapping):
            continue
        key = (str(item.get("scope") or ""), str(item.get("variable") or ""))
        if not key[1]:
            continue
        effective[key] = item
    return effective


def _calls_by_kind(
    calls: Sequence[Mapping[str, Any]], kind: str
) -> list[Mapping[str, Any]]:
    selected = [
        call
        for call in calls
        if isinstance(call, Mapping) and str(call.get("kind") or "") == kind
    ]
    selected.sort(
        key=lambda call: (
            str(call.get("scope") or ""),
            int(call.get("line") or 0),
            str(call.get("receiver") or ""),
            str(call.get("method") or ""),
        )
    )
    return selected


def _compare_file_models(
    previous: Mapping[str, Any] | None,
    current: Mapping[str, Any],
    *,
    round_id: str,
    previous_round_id: str,
    path: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (events, uncertainties, suppressed_call_changes) for one file."""

    events: list[dict[str, Any]] = []
    uncertainties: list[dict[str, Any]] = []
    suppressed: list[dict[str, Any]] = []
    if previous is None:
        for item in current.get("defined_models") or []:
            events.append(
                {
                    "round_id": round_id,
                    "previous_round_id": previous_round_id,
                    "type": "model_added",
                    "path": path,
                    "model": str(item.get("class") or ""),
                    "class": str(item.get("class") or ""),
                    "qualified_name": str(item.get("qualified_name") or ""),
                    "variable": str(item.get("variable") or ""),
                    "role": str(item.get("role") or ""),
                    "scope": str(item.get("scope") or ""),
                    "line": item.get("line"),
                    "locator": str(item.get("locator") or ""),
                    "method": "",
                    "call": "",
                    "before": None,
                    "after": None,
                    "before_text": "",
                    "after_text": "",
                    "changed_params": [],
                    "basis": ["new_python_file_model"],
                    "certainty": "static_candidate",
                    "source": "python_ast",
                    "note": "此前轮次没有该 Python 文件；仅报告静态模型定义，不表示执行。",
                }
            )
        return events, uncertainties, suppressed
    if not previous.get("ok") or not current.get("ok"):
        uncertainties.append(
            {
                "path": path,
                "kind": "model_analysis_unavailable",
                "message": (
                    "previous or current Python file could not be analyzed; no model "
                    "events were inferred for this file"
                ),
                "previous_ok": bool(previous.get("ok")),
                "current_ok": bool(current.get("ok")),
                "error": current.get("error") or previous.get("error"),
                "syntax_error": current.get("syntax_error") or previous.get("syntax_error"),
            }
        )
        return events, uncertainties, suppressed

    previous_defs = _effective_definitions(previous.get("defined_models") or [])
    current_defs = _effective_definitions(current.get("defined_models") or [])

    # Replacement: same bound variable/scope changes model class.
    replaced_classes: set[str] = set()
    replaced_bits: dict[tuple[str, str], dict[str, Any]] = {}
    for key, current_def in current_defs.items():
        previous_def = previous_defs.get(key)
        if previous_def is None:
            continue
        previous_class = str(previous_def.get("class") or "")
        current_class = str(current_def.get("class") or "")
        if not previous_class or not current_class or previous_class == current_class:
            continue
        replaced_classes.add(current_class)
        replacement_key = (current_class, str(current_def.get("scope") or ""))
        bucket = replaced_bits.setdefault(
            replacement_key,
            {
                "model": current_class,
                "qualified_name": str(current_def.get("qualified_name") or ""),
                "previous_model": previous_class,
                "previous_qualified_name": str(previous_def.get("qualified_name") or ""),
                "variables": [],
                "scope": str(current_def.get("scope") or ""),
                "line": current_def.get("line"),
                "locator": str(current_def.get("locator") or ""),
                "basis": ["defined_model_class_changed"],
            },
        )
        variable = str(current_def.get("variable") or "")
        if variable and variable not in bucket["variables"]:
            bucket["variables"].append(variable)
    # Reassignment entries are corroborating evidence; they may also identify
    # a class switch for a variable that is not in defined_models.
    for item in current.get("reassignments") or []:
        if not isinstance(item, Mapping):
            continue
        previous_class = str(item.get("previous_class") or "")
        current_class = str(item.get("new_class") or "")
        variable = str(item.get("variable") or "")
        scope = str(item.get("scope") or "")
        if not previous_class or not current_class or previous_class == current_class:
            continue
        replaced_classes.add(current_class)
        replacement_key = (current_class, scope)
        bucket = replaced_bits.setdefault(
            replacement_key,
            {
                "model": current_class,
                "qualified_name": "",
                "previous_model": previous_class,
                "previous_qualified_name": "",
                "variables": [],
                "scope": scope,
                "line": item.get("line"),
                "locator": str(item.get("locator") or ""),
                "basis": ["model_variable_reassignment"],
            },
        )
        if variable and variable not in bucket["variables"]:
            bucket["variables"].append(variable)
        if "model_variable_reassignment" not in bucket["basis"]:
            bucket["basis"].append("model_variable_reassignment")
    for bucket in replaced_bits.values():
        events.append(
            {
                "round_id": round_id,
                "previous_round_id": previous_round_id,
                "type": "model_replaced",
                "path": path,
                "model": bucket["model"],
                "class": bucket["model"],
                "qualified_name": bucket["qualified_name"],
                "previous_model": bucket["previous_model"],
                "previous_qualified_name": bucket["previous_qualified_name"],
                "variable": bucket["variables"][0] if bucket["variables"] else "",
                "variables": list(bucket["variables"]),
                "scope": bucket["scope"],
                "line": bucket["line"],
                "locator": bucket["locator"],
                "method": "",
                "call": "",
                "before": bucket["previous_model"],
                "after": bucket["model"],
                "before_text": bucket["previous_model"],
                "after_text": bucket["model"],
                "changed_params": [],
                "basis": list(bucket["basis"]),
                "certainty": "static_candidate",
                "source": "python_ast",
                "note": (
                    "同一模型绑定在静态分析中由上一轮的类变为新类；可能是替换或重赋值，"
                    "仅表示源码中的模型关系，不证明已执行。"
                ),
            }
        )

    # Definition change: same class for the same variable, constructor params
    # differ (seed/reproducibility-only arguments are excluded).
    for key, current_def in current_defs.items():
        previous_def = previous_defs.get(key)
        if previous_def is None:
            continue
        current_class = str(current_def.get("class") or "")
        previous_class = str(previous_def.get("class") or "")
        if not current_class or current_class != previous_class:
            continue
        difference = _param_changes(
            previous_def.get("params") if isinstance(previous_def.get("params"), Mapping) else {},
            current_def.get("params") if isinstance(current_def.get("params"), Mapping) else {},
        )
        if difference["changed"]:
            events.append(
                {
                    "round_id": round_id,
                    "previous_round_id": previous_round_id,
                    "type": "model_definition_changed",
                    "path": path,
                    "model": current_class,
                    "class": current_class,
                    "qualified_name": str(current_def.get("qualified_name") or ""),
                    "previous_model": current_class,
                    "variable": str(current_def.get("variable") or ""),
                    "scope": str(current_def.get("scope") or ""),
                    "line": current_def.get("line"),
                    "locator": str(current_def.get("locator") or ""),
                    "method": "",
                    "call": "",
                    "before": difference["changed"][0]["before"],
                    "after": difference["changed"][0]["after"],
                    "before_text": difference["changed"][0]["before_text"],
                    "after_text": difference["changed"][0]["after_text"],
                    "changed_params": difference["changed"],
                    "basis": ["same_model_class", "constructor_parameter_changed"],
                    "certainty": "static_candidate",
                    "source": "python_ast",
                    "note": (
                        "同一模型类与绑定变量的构造参数发生变化；种子/随机性等参数不计入，"
                        "仅表示源码定义，不证明已执行。"
                    ),
                }
            )
        elif difference["seed_or_dynamic_only"]:
            uncertainties.append(
                {
                    "path": path,
                    "kind": "model_dynamic_or_seed_parameter_only",
                    "message": (
                        "only seed/reproducibility or unresolved dynamic constructor "
                        "arguments differ; no model_definition_changed event was inferred"
                    ),
                    "parameters": list(difference["seed_or_dynamic_only"]),
                    "model": current_class,
                    "variable": str(current_def.get("variable") or ""),
                    "locator": str(current_def.get("locator") or ""),
                }
            )

    for key, current_def in current_defs.items():
        if key not in previous_defs:
            events.append(
                {
                    "round_id": round_id,
                    "previous_round_id": previous_round_id,
                    "type": "model_added",
                    "path": path,
                    "model": str(current_def.get("class") or ""),
                    "class": str(current_def.get("class") or ""),
                    "qualified_name": str(current_def.get("qualified_name") or ""),
                    "variable": str(current_def.get("variable") or ""),
                    "scope": str(current_def.get("scope") or ""),
                    "line": current_def.get("line"),
                    "locator": str(current_def.get("locator") or ""),
                    "method": "",
                    "call": "",
                    "before": None,
                    "after": str(current_def.get("class") or ""),
                    "before_text": "",
                    "after_text": str(current_def.get("class") or ""),
                    "changed_params": [],
                    "basis": ["new_defined_model"],
                    "certainty": "static_candidate",
                    "source": "python_ast",
                    "note": "本轮新增了此前未出现的模型绑定；仅静态定义，不证明已执行。",
                }
            )
    for key, previous_def in previous_defs.items():
        if key not in current_defs:
            events.append(
                {
                    "round_id": round_id,
                    "previous_round_id": previous_round_id,
                    "type": "model_removed",
                    "path": path,
                    "model": str(previous_def.get("class") or ""),
                    "class": str(previous_def.get("class") or ""),
                    "qualified_name": str(previous_def.get("qualified_name") or ""),
                    "variable": str(previous_def.get("variable") or ""),
                    "scope": str(previous_def.get("scope") or ""),
                    "line": previous_def.get("line"),
                    "locator": str(previous_def.get("locator") or ""),
                    "method": "",
                    "call": "",
                    "before": str(previous_def.get("class") or ""),
                    "after": None,
                    "before_text": str(previous_def.get("class") or ""),
                    "after_text": "",
                    "changed_params": [],
                    "basis": ["previous_defined_model_absent"],
                    "certainty": "static_candidate",
                    "source": "python_ast",
                    "note": "上一轮存在的模型绑定在本轮静态分析中不再出现；不等于被删除或已停止使用。",
                }
            )

    # Call relations: pair call sites by scope and ordinal within the same
    # canonical call kind (fit / predict).
    for kind, call_name in (("training", "fit"), ("prediction", "predict")):
        previous_calls = _calls_by_kind(previous.get(f"{kind}_calls") or [], kind)
        current_calls = _calls_by_kind(current.get(f"{kind}_calls") or [], kind)
        previous_by_scope: dict[str, list[Mapping[str, Any]]] = {}
        current_by_scope: dict[str, list[Mapping[str, Any]]] = {}
        for call in previous_calls:
            previous_by_scope.setdefault(str(call.get("scope") or ""), []).append(call)
        for call in current_calls:
            current_by_scope.setdefault(str(call.get("scope") or ""), []).append(call)
        for scope in sorted(set(previous_by_scope) | set(current_by_scope)):
            before_list = previous_by_scope.get(scope, [])
            after_list = current_by_scope.get(scope, [])
            for ordinal in range(max(len(before_list), len(after_list))):
                before_call = before_list[ordinal] if ordinal < len(before_list) else None
                after_call = after_list[ordinal] if ordinal < len(after_list) else None
                if before_call is None and after_call is not None:
                    events.append(
                        {
                            "round_id": round_id,
                            "previous_round_id": previous_round_id,
                            "type": "model_call_added",
                            "path": path,
                            "model": str(after_call.get("class") or ""),
                            "class": str(after_call.get("class") or ""),
                            "variable": str(after_call.get("variable") or ""),
                            "scope": scope,
                            "line": after_call.get("line"),
                            "locator": str(after_call.get("locator") or ""),
                            "receiver": str(after_call.get("receiver") or ""),
                            "method": str(after_call.get("method") or ""),
                            "call": call_name,
                            "before": None,
                            "after": str(after_call.get("class") or ""),
                            "before_text": "",
                            "after_text": str(after_call.get("class") or ""),
                            "changed_params": [],
                            "basis": ["new_model_call_site"],
                            "certainty": "static_candidate",
                            "source": "python_ast",
                            "note": "新增训练/预测调用点；仅静态调用关系，不证明执行。",
                        }
                    )
                    continue
                if before_call is not None and after_call is None:
                    events.append(
                        {
                            "round_id": round_id,
                            "previous_round_id": previous_round_id,
                            "type": "model_call_removed",
                            "path": path,
                            "model": str(before_call.get("class") or ""),
                            "class": str(before_call.get("class") or ""),
                            "variable": str(before_call.get("variable") or ""),
                            "scope": scope,
                            "line": before_call.get("line"),
                            "locator": str(before_call.get("locator") or ""),
                            "receiver": str(before_call.get("receiver") or ""),
                            "method": str(before_call.get("method") or ""),
                            "call": call_name,
                            "before": str(before_call.get("class") or ""),
                            "after": None,
                            "before_text": str(before_call.get("class") or ""),
                            "after_text": "",
                            "changed_params": [],
                            "basis": ["previous_model_call_site_absent"],
                            "certainty": "static_candidate",
                            "source": "python_ast",
                            "note": "上一轮存在的训练/预测调用点在本轮静态分析中不再出现；不等于调用未发生。",
                        }
                    )
                    continue
                assert before_call is not None and after_call is not None
                before_class = str(before_call.get("class") or "")
                after_class = str(after_call.get("class") or "")
                if before_class == after_class:
                    continue
                change = {
                    "round_id": round_id,
                    "previous_round_id": previous_round_id,
                    "type": "model_call_changed",
                    "path": path,
                    "model": after_class,
                    "class": after_class,
                    "variable": str(after_call.get("variable") or ""),
                    "previous_model": before_class,
                    "scope": scope,
                    "line": after_call.get("line"),
                    "locator": str(after_call.get("locator") or ""),
                    "receiver": str(after_call.get("receiver") or ""),
                    "previous_receiver": str(before_call.get("receiver") or ""),
                    "method": str(after_call.get("method") or ""),
                    "previous_method": str(before_call.get("method") or ""),
                    "call": call_name,
                    "before": before_class,
                    "after": after_class,
                    "before_text": before_class,
                    "after_text": after_class,
                    "changed_params": [],
                    "basis": [
                        "same_call_site_ordinal",
                        "invoked_model_class_changed",
                    ],
                    "certainty": "static_candidate",
                    "source": "python_ast",
                    "note": (
                        "同一作用域/序号位置的训练或预测调用静态解析到另一模型类；"
                        "这不等于该调用实际执行。"
                    ),
                }
                if after_class in replaced_classes:
                    suppressed.append(
                        {
                            "path": path,
                            "call": call_name,
                            "model": after_class,
                            "previous_model": before_class,
                            "locator": str(after_call.get("locator") or ""),
                            "reason": "explained_by_model_replacement",
                        }
                    )
                    continue
                events.append(change)

    return events, uncertainties, suppressed


def analyze_python_models(
    sources: Mapping[str, Any] | None,
    *,
    previous_sources: Mapping[str, Any] | None = None,
    round_id: str = "",
    previous_round_id: str = "",
    max_files: int = MAX_MODEL_FILES,
    max_events: int = MAX_MODEL_EVENTS_PER_ROUND,
) -> dict[str, Any]:
    """Analyze one round's Python sources and compare with the previous round.

    ``sources`` maps project-relative paths to already-read UTF-8 source text.
    The function is pure with respect to the filesystem: it never reads files,
    imports analyzed modules, or executes code.  It is safe on empty/malformed
    inputs and always returns a JSON-safe mapping.
    """

    if not isinstance(max_files, int) or isinstance(max_files, bool) or max_files < 0:
        raise ValueError("max_files must be a non-negative integer")
    if not isinstance(max_events, int) or isinstance(max_events, bool) or max_events < 0:
        raise ValueError("max_events must be a non-negative integer")

    selected, _, total_current = _collect_sources(sources, max_files=max_files)
    previous_selected: list[tuple[str, Any]] = []
    total_previous = 0
    if previous_sources is not None:
        previous_selected, _, total_previous = _collect_sources(
            previous_sources, max_files=max_files
        )
    current_by_path: dict[str, dict[str, Any]] = {}
    previous_by_path: dict[str, dict[str, Any]] = {}
    current_inventory: list[dict[str, Any]] = []
    previous_inventory: list[dict[str, Any]] = []
    for path, source in selected:
        analysis = _analyze_file(path, source)
        current_by_path[path] = analysis
        current_inventory.append(analysis)
    for path, source in previous_selected:
        analysis = _analyze_file(path, source)
        previous_by_path[path] = analysis
        previous_inventory.append(analysis)

    events: list[dict[str, Any]] = []
    uncertainties: list[dict[str, Any]] = []
    suppressed_calls: list[dict[str, Any]] = []
    all_paths = sorted(set(current_by_path) | set(previous_by_path))
    for path in all_paths:
        current = current_by_path.get(path)
        previous = previous_by_path.get(path)
        if current is None:
            # File removed: its models disappear.  File deletion itself is a
            # separate lifecycle event; model_removed is still useful.
            previous_defs = _effective_definitions(
                (previous or {}).get("defined_models") or []
            )
            for item in previous_defs.values():
                events.append(
                    {
                        "round_id": round_id,
                        "previous_round_id": previous_round_id,
                        "type": "model_removed",
                        "path": path,
                        "model": str(item.get("class") or ""),
                        "class": str(item.get("class") or ""),
                        "variable": str(item.get("variable") or ""),
                        "scope": str(item.get("scope") or ""),
                        "line": item.get("line"),
                        "locator": str(item.get("locator") or ""),
                        "method": "",
                        "call": "",
                        "before": str(item.get("class") or ""),
                        "after": None,
                        "before_text": str(item.get("class") or ""),
                        "after_text": "",
                        "changed_params": [],
                        "basis": ["python_file_absent"],
                        "certainty": "static_candidate",
                        "source": "python_ast",
                        "note": "该 Python 文件在本轮不存在；仅报告模型定义不再出现，不推断原因。",
                    }
                )
            continue
        file_events, file_uncertainties, file_suppressed = _compare_file_models(
            previous,
            current,
            round_id=round_id,
            previous_round_id=previous_round_id,
            path=path,
        )
        events.extend(file_events)
        uncertainties.extend(file_uncertainties)
        suppressed_calls.extend(file_suppressed)

    events.sort(
        key=lambda event: (
            str(event.get("path") or ""),
            str(event.get("type") or ""),
            int(event.get("line") or 0),
            str(event.get("model") or ""),
            str(event.get("call") or ""),
        )
    )
    events_total = len(events)
    events = events[:max_events]

    defined_models: list[dict[str, Any]] = []
    called_models: list[dict[str, Any]] = []
    training_calls: list[dict[str, Any]] = []
    prediction_calls: list[dict[str, Any]] = []
    reassignments: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    files_summary: list[dict[str, Any]] = []
    for analysis in current_inventory:
        path = str(analysis.get("path") or "")
        defined_models.extend(
            _analysis_summary(item, path)
            for item in analysis.get("defined_models") or []
        )
        called_models.extend(
            _analysis_summary(item, path)
            for item in analysis.get("called_models") or []
        )
        training_calls.extend(list(analysis.get("training_calls") or []))
        prediction_calls.extend(list(analysis.get("prediction_calls") or []))
        reassignments.extend(list(analysis.get("reassignments") or []))
        unresolved.extend(list(analysis.get("unresolved") or []))
        for item in analysis.get("uncertainties") or []:
            if not isinstance(item, Mapping):
                continue
            uncertainties.append(
                {
                    "path": path,
                    "kind": str(item.get("code") or item.get("kind") or ""),
                    "message": str(item.get("message") or ""),
                    "locator": str(item.get("locator") or ""),
                }
            )
        files_summary.append(
            {
                "path": path,
                "ok": bool(analysis.get("ok")),
                "error": analysis.get("error"),
                "syntax_error": analysis.get("syntax_error"),
                "defined_model_count": len(analysis.get("defined_models") or []),
                "called_model_count": len(analysis.get("called_models") or []),
                "training_call_count": len(analysis.get("training_calls") or []),
                "prediction_call_count": len(analysis.get("prediction_calls") or []),
                "reassignment_count": len(analysis.get("reassignments") or []),
                "unresolved_count": len(analysis.get("unresolved") or []),
                "execution": dict(EXECUTION),
            }
        )

    def cap(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
        return items[:MAX_MODEL_ENTITIES], max(0, len(items) - MAX_MODEL_ENTITIES)

    defined_models, defined_omitted = cap(defined_models)
    called_models, called_omitted = cap(called_models)
    training_calls, training_omitted = cap(training_calls)
    prediction_calls, prediction_omitted = cap(prediction_calls)
    reassignments, reassignments_omitted = cap(reassignments)
    unresolved, unresolved_omitted = cap(unresolved)
    unique_uncertainties: list[dict[str, Any]] = []
    seen_uncertainties: set[tuple[str, str, str]] = set()
    for item in uncertainties:
        key = (
            str(item.get("path") or ""),
            str(item.get("kind") or ""),
            str(item.get("message") or ""),
        )
        if key in seen_uncertainties:
            continue
        seen_uncertainties.add(key)
        unique_uncertainties.append(item)
    uncertainties = unique_uncertainties[:MAX_MODEL_ENTITIES]

    return {
        "version": MODEL_TRACKING_VERSION,
        "python_static_version": ANALYSIS_VERSION,
        "round_id": str(round_id),
        "previous_round_id": str(previous_round_id),
        "files": files_summary,
        "files_analyzed": len(files_summary),
        "files_total": total_current,
        "files_skipped": max(0, total_current - len(files_summary)),
        "previous_files_total": total_previous,
        "defined_models": defined_models,
        "called_models": called_models,
        "training_calls": training_calls,
        "prediction_calls": prediction_calls,
        "reassignments": reassignments,
        "unresolved": unresolved,
        "uncertainties": uncertainties,
        "unresolved_omitted": unresolved_omitted,
        "defined_models_omitted": defined_omitted,
        "called_models_omitted": called_omitted,
        "training_calls_omitted": training_omitted,
        "prediction_calls_omitted": prediction_omitted,
        "reassignments_omitted": reassignments_omitted,
        "events": events,
        "events_total": events_total,
        "events_omitted": max(0, events_total - len(events)),
        "suppressed_call_changes": suppressed_calls,
        "execution": dict(EXECUTION),
        "note": (
            "模型定义、别名与训练/预测调用关系来自 Python AST 静态分析；"
            "未导入、执行或运行被分析代码，execution.confirmed 恒为 false；"
            "模型替换时同一轮的调用类变化随替换事件归并，不重复报告。"
        ),
    }
