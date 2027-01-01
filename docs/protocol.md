# Audit protocol

A protocol defines the vocabulary a record uses: its effect labels, their visual tones, whether a primary effect needs evidence, and the maturity gates a round may refer to. The default protocol lives in [`roundweft/protocol.py`](../roundweft/protocol.py). A record may omit `protocol` to use that default, or embed an explicit protocol; `init` always embeds the resolved protocol.

Protocols are data, not code. The report, validator, calibration sheet, and import checks read the embedded protocol. No command assumes that the default effect ids exist.

## Default protocol

Identifier `empirical-audit`, version `1.1`.

| Effect id | Default label | Tone | Primary effect needs evidence? |
|---|---|---|---|
| `deepen` | 深化 / Deepen | `deepen` | yes |
| `correct` | 修正 / Correct | `correct` | yes |
| `expand` | 拓展 / Expand | `expand` | yes |
| `maintain` | 维护 / Maintain | `maintain` | yes |
| `spin` | 打转 / Spin | `spin` | yes |
| `unclear` | 无法判断 / Unclear | `unclear` | **no** |

The default maturity gates are: question and scope stated; data and analysis reproducible; relevant evidence produced; key variants checked; alternative explanations checked; scope and limitations stated. These are definitions, not automatic scores.

## Example custom protocol

```json
{
  "id": "materials-lab-audit",
  "name": "Materials lab audit",
  "version": "1.0",
  "effects": [
    {
      "id": "advance",
      "label": "推进",
      "label_en": "Advance",
      "glyph": "进",
      "tone": "deepen",
      "description": "A claim gains support or scope is resolved.",
      "requires_evidence": true
    },
    {
      "id": "reverse",
      "label": "反证",
      "label_en": "Reverse",
      "glyph": "反",
      "tone": "correct",
      "description": "Previously accepted evidence is weakened.",
      "requires_evidence": true
    },
    {
      "id": "insufficient",
      "label": "证据不足",
      "label_en": "Insufficient",
      "glyph": "缺",
      "tone": "unclear",
      "description": "The material does not support a judgment.",
      "requires_evidence": false
    }
  ],
  "maturity_gates": [
    {
      "id": "scope",
      "label": "样品与条件写清",
      "label_en": "Sample and conditions stated",
      "description": "Material, preparation, and test conditions are explicit."
    },
    {
      "id": "replicated",
      "label": "独立复现",
      "label_en": "Independently replicated",
      "description": "A second run reproduced the effect."
    }
  ]
}
```

A round in a record using this protocol might contain:

```json
{
  "id": "03",
  "title": "Repeat the conductivity measurement",
  "primary_effect": "advance",
  "effects": ["advance"],
  "thread_ids": ["T-conductivity"],
  "summary": "The second run reproduced the increase within the stated range.",
  "evidence_refs": [
    {"path": "runs/run-03/results.csv", "locator": "spec=replicate; metric=conductivity"}
  ],
  "gates": [
    {"id": "scope", "status": "passed"},
    {"id": "replicated", "status": "passed", "note": "Second run agreed."}
  ]
}
```

## Effect fields

| Field | Required | Rule |
|---|---|---|
| `id` | yes | Starts with a lowercase letter; lowercase letters, digits, `_`, and `-` only. Must be unique within the protocol. |
| `label` | yes | Non-empty display text. Any language. |
| `label_en` | no | Optional secondary label shown in the report. |
| `glyph` | no | Short marker for the round strip. Defaults to the first character of `label`. |
| `tone` | yes | One of the built-in visual tones: `deepen`, `correct`, `expand`, `maintain`, `spin`, `unclear`. |
| `description` | no | Shown in the report's protocol key. |
| `requires_evidence` | no | Boolean, default `true`. If true, a round with this primary effect needs at least one evidence reference. |

The tone selects a visual palette; it does not impose a semantic rule. Two custom effects may reuse the same tone, and a custom effect may use any tone. The current report supports the six built-in tones only; custom colors are not yet configurable.

Every round must have a non-empty `effects` vector and one `primary_effect` from that vector. A primary effect that sets `requires_evidence: false` is the protocol's abstention path. If every effect requires evidence, every round must cite at least one artifact. Effects are **round-level** labels; they are not applied to each thread the round touches.

## Maturity gates

`maturity_gates` is optional. Each gate has:

| Field | Required | Rule |
|---|---|---|
| `id` | yes | Same slug rule as effect ids; unique within the gate list. |
| `label` | yes | Non-empty display text. |
| `label_en` | no | Optional secondary label. |
| `description` | no | Optional explanation shown in the protocol key. |

A round may include an optional `gates` list of assessments:

| Field | Required | Rule |
|---|---|---|
| `id` | yes | Must match a gate in the record's protocol. |
| `status` | yes | `passed`, `not_met`, or `not_assessed`. |
| `note` | no | Free-text justification. |

Gate ids must be unique within a round. If any gate is `passed` or `not_met`, the round must have at least one evidence reference, even when its primary effect allows missing evidence. `not_assessed` gates are displayed but do not require evidence.

Declaring gates in a protocol does not assert that they were assessed. If a round has no `gates` list, the report does not invent one. These protocol gates attach to rounds. Claim states use a separate, fixed four-value `maturity` field (`unassessed`, `provisional`, `tested`, `replicated`) rather than protocol-defined gates; this keeps the claim schema independent of a project's gate vocabulary.

## Claims and thread attribution

Round effects and claim states are deliberately separate. A round can be labelled `deepen` for its main contribution while one thread it mentions merely opens a new question. To record that distinction:

- `claims` is a list of `{id, thread_id, statement}` objects;
- each round may include `claim_changes`, each naming a claim and recording a `change` type, explicit `before` and `after` snapshots, a `note`, and evidence references;
- a snapshot has `evidence`, `scope`, `disposition`, and `maturity`;
- the claim's thread must be in the round's `thread_ids`;
- before/after states must form a continuous timeline for each claim, and every claim needs at least one recorded change.

The claim-state enums and full transition rules are in
[`record-model.md`](record-model.md#claims-and-claim-states).

The report derives thread-level progress only from these claim changes. The thread-by-round matrix is a neutral involvement view: a filled cell means the round lists that thread, not that the thread was deepened or expanded. A record with audited rounds must contain at least one claim.

## Round effect basis

A round-level effect must not stand on a natural-language summary alone. Each round may carry an `effect_basis` list; every `deepen` or `correct` in `effects` requires at least one verified entry. Each entry has:

| Field | Rule |
|---|---|
| `effect` | Must be one of the round's `effects`. |
| `basis` | `support_gained`, `counterevidence`, `boundary_identified`, `question_resolved`, `maturity_check`, or `alternative_excluded`. |
| `claim_id` | Required for claim-based kinds; must name a claim change in this round. |
| `gate_id` | Required for gate-based kinds; must name a `passed` gate assessment in this round. |
| `note` | Required explanation of why the basis supports the effect. |

Claim-based mappings are mechanical:

- `support_gained` requires a `strengthened` change in this round;
- `counterevidence` requires `weakened` or `withdrawn`;
- `boundary_identified` requires `narrowed`;
- `question_resolved` requires `strengthened` and a disposition move from `proposed`/`disputed` to `active`.

A newly introduced claim is not by itself a deepening of an earlier object: it is `expand`, which the default protocol defines as a new question, thread, or claim to be tested. A `correct` effect needs at least one `counterevidence` or `boundary_identified` entry. A gate-based basis requires a passed gate in the same round, so it also needs the round's evidence.

This links a round label such as `deepen` to the structured claim timeline.
Whether the auditor chose the right basis remains an independent-review question.

## Numeric assertions

A round may include explicit `value_checks` groups. Each group has `id`, `statement`, optional `note`, and a non-empty `assertions` list. An assertion names a cited `path`, a row/cell `locator`, optional `field`, `op` (`eq`, `ne`, `lt`, `le`, `gt`, `ge`, `approx`), finite numeric `expected`, and optional `tolerance`. Every assertion path must also appear in that round's evidence references or claim changes.

`values` checks these assertions against CSV/TSV cells or single numeric XLSX cells. This is L3 only for the declared relations; the prose statement is not parsed. Display strings such as `0.028***` or `(0.009)` are not coerced. See [`automation-validation.md`](automation-validation.md) for examples and statuses.

## Validation and merging

- A protocol object must provide `id`, `name`, and `version` as non-empty strings, plus a non-empty `effects` list. Tone, ids, and gate references are validated.
- A record's effects must belong to its own protocol, not necessarily to the default one.
- `import-audit` compares the base and incoming protocols after filling optional defaults. It refuses a different protocol, project, envelope, round set, or `extends_future` value.
- `calibrate` validates corrected effect ids against the protocol and corrected thread ids against the record's threads. A corrected `thread_ids` list may not remove a thread used by one of that round's claim changes.
- `blind-review` compares independent human labels with the raw AI draft labels. It does not change `review.status`; blind agreement is evidence about the instrument, not final calibration.
- An embedded protocol is stored with the record, so rendering does not depend on a global configuration file. Omitting `protocol` deliberately uses the current built-in default.

Changing labels or rules should produce a new protocol version. Labels from records with different protocols should not be pooled into one profile.

## Limits

- Effect ids are the interchange format. Reports and calibration sheets display the label, but corrections and validation use ids.
- Tones are limited to the six built-in palettes.
- Gates are protocol-defined, but their truth is supplied by the auditor and researcher; the tool does not infer a gate from an artifact.
- The target axis follows a separate, fixed schema (`ultimate` / `stage`, `existing` / `pending`) rather than protocol configuration.
