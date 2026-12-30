"""Configurable audit vocabulary.

The default protocol describes a six-label empirical-research vocabulary. A
project may embed a different one in its audit record; nothing in the schema or
report should assume that the default labels were used.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

TONES = ("deepen", "correct", "expand", "maintain", "spin", "unclear")
GATE_STATUSES = ("passed", "not_met", "not_assessed")
SLUG = re.compile(r"^[a-z][a-z0-9_-]*$")


DEFAULT_PROTOCOL_RAW: dict[str, Any] = {
    "id": "empirical-audit",
    "name": "Empirical research audit (default)",
    "version": "1.1",
    "effects": [
        {
            "id": "deepen",
            "label": "深化",
            "label_en": "Deepen",
            "glyph": "深",
            "tone": "deepen",
            "description": "已有主张获得新支持、反证或更清晰的适用范围，或一个尚未解决的问题因新证据得到回答。",
        },
        {
            "id": "correct",
            "label": "修正",
            "label_en": "Correct",
            "glyph": "修",
            "tone": "correct",
            "description": "此前得到支持或被视为可靠的主张被新证据削弱、收窄或撤回。",
        },
        {
            "id": "expand",
            "label": "拓展",
            "label_en": "Expand",
            "glyph": "拓",
            "tone": "expand",
            "description": "新增问题、线程或待检验主张。",
        },
        {
            "id": "maintain",
            "label": "维护",
            "label_en": "Maintain",
            "glyph": "维",
            "tone": "maintain",
            "description": "可复现性、证据可核验性或材料完整性改善，但主张的证据状态没有改变。",
        },
        {
            "id": "spin",
            "label": "打转",
            "label_en": "Spin",
            "glyph": "转",
            "tone": "spin",
            "description": "确有工作产物变化，但研究状态没有改变，也没有可核验性收益。",
        },
        {
            "id": "unclear",
            "label": "无法判断",
            "label_en": "Unclear",
            "glyph": "？",
            "tone": "unclear",
            "description": "证据缺失、轮次边界不清或材料无法核实。",
            "requires_evidence": False,
        },
    ],
    "maturity_gates": [
        {
            "id": "g1",
            "label": "问题与范围写清",
            "label_en": "Question and scope stated",
            "description": "问题、适用范围和推断对象已经写清。",
        },
        {
            "id": "g2",
            "label": "数据、构念和分析程序可复查",
            "label_en": "Data and analysis reproducible",
            "description": "数据、构念口径和分析程序可以由他人复查。",
        },
        {
            "id": "g3",
            "label": "已产生相关实际证据",
            "label_en": "Relevant evidence produced",
            "description": "已经产生与该主张相关的实际证据，而不只是计划或问题。",
        },
        {
            "id": "g4",
            "label": "主要口径与推断变体已检查",
            "label_en": "Key variants checked",
            "description": "主要口径、样本、测量或推断变体已经作过检查。",
        },
        {
            "id": "g5",
            "label": "主要替代解释已检查",
            "label_en": "Alternative explanations checked",
            "description": "主要替代解释、机制或识别解释已经作过检查。",
        },
        {
            "id": "g6",
            "label": "适用范围与限制已确定",
            "label_en": "Scope and limitations stated",
            "description": "适用范围、限制和可交付表述已经确定。",
        },
    ],
}


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_protocol(raw: Any) -> list[str]:
    """Validate a protocol object. Empty list means it can be used."""
    if not isinstance(raw, Mapping):
        return ["protocol must be an object"]

    errors: list[str] = []
    for key in ("id", "name", "version"):
        if not _nonempty_str(raw.get(key)):
            errors.append(f"protocol.{key} must be a non-empty string")

    effects = raw.get("effects")
    if not isinstance(effects, list) or not effects:
        errors.append("protocol.effects must be a non-empty list")
    else:
        seen: set[str] = set()
        for index, effect in enumerate(effects):
            prefix = f"protocol.effects[{index}]"
            if not isinstance(effect, Mapping):
                errors.append(f"{prefix} must be an object")
                continue
            effect_id = effect.get("id")
            if not isinstance(effect_id, str) or not SLUG.fullmatch(effect_id):
                errors.append(
                    f"{prefix}.id must start with a lowercase letter and use only "
                    "lowercase letters, digits, '_' or '-'"
                )
            elif effect_id in seen:
                errors.append(f"duplicate protocol effect id: {effect_id}")
            else:
                seen.add(effect_id)
            if not _nonempty_str(effect.get("label")):
                errors.append(f"{prefix}.label must be a non-empty string")
            for key in ("label_en", "glyph", "description"):
                if key in effect and not isinstance(effect[key], str):
                    errors.append(f"{prefix}.{key} must be a string")
            if effect.get("tone") not in TONES:
                errors.append(f"{prefix}.tone must be one of {TONES}")
            if "requires_evidence" in effect and not isinstance(
                effect["requires_evidence"], bool
            ):
                errors.append(f"{prefix}.requires_evidence must be a boolean")

    gates = raw.get("maturity_gates")
    if gates is not None:
        if not isinstance(gates, list):
            errors.append("protocol.maturity_gates must be a list")
        else:
            seen_gates: set[str] = set()
            for index, gate in enumerate(gates):
                prefix = f"protocol.maturity_gates[{index}]"
                if not isinstance(gate, Mapping):
                    errors.append(f"{prefix} must be an object")
                    continue
                gate_id = gate.get("id")
                if not isinstance(gate_id, str) or not SLUG.fullmatch(gate_id):
                    errors.append(
                        f"{prefix}.id must start with a lowercase letter and use only "
                        "lowercase letters, digits, '_' or '-'"
                    )
                elif gate_id in seen_gates:
                    errors.append(f"duplicate protocol maturity gate id: {gate_id}")
                else:
                    seen_gates.add(gate_id)
                if not _nonempty_str(gate.get("label")):
                    errors.append(f"{prefix}.label must be a non-empty string")
                for key in ("label_en", "description"):
                    if key in gate and not isinstance(gate[key], str):
                        errors.append(f"{prefix}.{key} must be a string")

    return errors


def normalize_protocol(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Fill optional fields so stored protocols are self-describing."""
    effects: list[dict[str, Any]] = []
    for effect in raw["effects"]:
        label = effect["label"]
        effects.append(
            {
                "id": effect["id"],
                "label": label,
                "label_en": effect.get("label_en", ""),
                "glyph": effect.get("glyph") or label[0],
                "tone": effect["tone"],
                "description": effect.get("description", ""),
                "requires_evidence": effect.get("requires_evidence", True),
            }
        )
    gates = [
        {
            "id": gate["id"],
            "label": gate["label"],
            "label_en": gate.get("label_en", ""),
            "description": gate.get("description", ""),
        }
        for gate in raw.get("maturity_gates", [])
    ]
    return {
        "id": raw["id"],
        "name": raw["name"],
        "version": raw["version"],
        "effects": effects,
        "maturity_gates": gates,
    }


DEFAULT_PROTOCOL = normalize_protocol(DEFAULT_PROTOCOL_RAW)


def resolve_protocol(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return the record's normalized protocol, or the default when omitted."""
    raw = data.get("protocol")
    if raw is None:
        return deepcopy(DEFAULT_PROTOCOL)
    return normalize_protocol(raw)


def effect_map(protocol: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {effect["id"]: effect for effect in protocol["effects"]}


def gate_map(protocol: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {gate["id"]: gate for gate in protocol["maturity_gates"]}


def canonical_protocol(protocol: Mapping[str, Any]) -> dict[str, Any]:
    """Normalized protocol for equality checks when merging audit records."""
    return normalize_protocol(protocol)
