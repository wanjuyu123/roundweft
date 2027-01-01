# Audit record model

Roundweft audit records use schema version `0.7`. This page gives the record
shape and the validation rules applied by `validate`, `run-audit`,
`import-audit`, and `calibrate`. Protocol vocabulary is in
[`protocol.md`](protocol.md); the runner handoff contract is in
[`auditor-runners.md`](auditor-runners.md); the end-to-end command sequence is in
[`workflow.md`](workflow.md).

## Example record

```json
{
  "schema_version": "0.7",
  "project": {"id": "demo", "title": "Demo"},
  "review": {"status": "ai_draft"},
  "envelope": {
    "id": "env-a",
    "version": 1,
    "name": "One round",
    "round_ids": ["01"],
    "round_sources": [
      {"id": "01", "paths": ["results.csv"], "note": "Initial results table."}
    ],
    "extends_future": false
  },
  "goals": [],
  "threads": [{"id": "T1", "name": "Main thread"}],
  "claims": [
    {
      "id": "C1",
      "thread_id": "T1",
      "statement": "The treatment improves the primary outcome."
    }
  ],
  "blind_reviews": [],
  "rounds": [
    {
      "id": "01",
      "title": "Open a question",
      "primary_effect": "expand",
      "effects": ["expand"],
      "thread_ids": ["T1"],
      "summary": "A new thread is opened.",
      "evidence_refs": [{"path": "results.csv", "locator": "columns=treatment,outcome"}],
      "value_checks": [
        {
          "id": "V-01-1",
          "statement": "The reported estimate is positive.",
          "assertions": [
            {
              "path": "results.csv",
              "locator": "row=2",
              "field": "estimate",
              "op": "gt",
              "expected": 0
            }
          ]
        }
      ],
      "claim_changes": [
        {
          "claim_id": "C1",
          "change": "introduced",
          "before": {
            "evidence": "untested",
            "scope": "Unspecified.",
            "disposition": "proposed",
            "maturity": "unassessed"
          },
          "after": {
            "evidence": "untested",
            "scope": "Primary outcome; no estimate yet.",
            "disposition": "proposed",
            "maturity": "unassessed"
          },
          "note": "The question is opened; no estimate exists yet.",
          "evidence_refs": [
            {"path": "results.csv", "locator": "columns=treatment,outcome"}
          ]
        }
      ]
    }
  ]
}
```

## Validation rules

Validation rejects unknown effects for the record's protocol, a primary effect
outside its vector, missing evidence for an effect that requires it, duplicate
ids, unsafe evidence paths, unknown gates, invalid claim transitions, missing or
mismatched effect bases, invalid blind-review snapshots, and invalid calibration
corrections. Goals are optional; a pending goal needs no statement. An empty draft
may declare planned round ids before any labels exist. Evidence references require
a safe relative path and a locator. `round_sources`, when present, must cover every
declared round id and use safe relative paths.

## Claims and claim states

A claim declares a stable `id`, the `thread_id` it belongs to, and a one-sentence
`statement`. Each `claim_changes` entry names the claim, one of `introduced` /
`strengthened` / `weakened` / `narrowed` / `unchanged` / `withdrawn`, and explicit
`before` and `after` snapshots with four fields:

- `evidence`: `untested`, `insufficient`, `suggestive`, `mixed`, `supported`, or
  `contested`;
- `scope`: a non-empty statement of where the claim is taken to hold;
- `disposition`: `proposed`, `active`, `narrowed`, `disputed`, or `retired`;
- `maturity`: `unassessed`, `provisional`, `tested`, or `replicated`.

A claim change needs a note (except `unchanged`) and at least one evidence
reference. Its thread must be listed in the round's `thread_ids`. The next `before`
state must equal the previous `after` state for that claim; an `unchanged` entry
must have identical before/after states; a `withdrawn` claim must end with
disposition `retired`. Every declared claim must appear in at least one round, and
a record with audited rounds must contain at least one claim. These rules make the
claim timeline programmatically checkable and keep round effects separate from
thread-level progress.

## Effect basis

If a round's `effects` vector contains `deepen` or `correct`, it must also carry
`effect_basis`. Each entry names the effect and either a claim change in that round
(`support_gained`, `counterevidence`, `boundary_identified`, `question_resolved`)
or a passed gate (`maturity_check`, `alternative_excluded`), with a required note.
The mappings are checked mechanically: for example, `support_gained` requires a
`strengthened` claim change, and `counterevidence` requires `weakened` or
`withdrawn`. A new claim alone is not deepening; it is `expand`.

## Blind reviews

`blind_reviews` stores independent human labels: each entry has `round_id`,
`reviewer`, optional `reviewed_at`, a frozen `ai` label snapshot matching the raw AI
draft, an independent `human` label with `primary_effect` / `effects` /
`thread_ids`, and a required `note`. The record's `review.status` stays `ai_draft`;
blind agreement is reported separately from adjudication. `calibration --blind` and
`blind-review` produce these entries.

## L3 value checks

`value_checks` declares explicit L3 numeric assertions. Each group has an `id`, a
human-readable `statement`, optional `note`, and non-empty `assertions`; each
assertion names a cited `path`, a row-selecting `locator`, a `field` (for CSV/TSV;
omitted for an XLSX cell), an `op` (`eq`/`ne`/`lt`/`le`/`gt`/`ge`/`approx`), a finite
numeric `expected`, and optional non-negative `tolerance`. Every assertion path must
also be cited in that round's evidence references or claim changes. The free-text
statement is not parsed: L3 verifies the explicit numeric relation, not whether the
prose is fully supported.

## Claim-direction warnings

Roundweft reports advisory claim-direction warnings, such as `strengthened` while
evidence moves from `supported` to `insufficient`, or `narrowed` with unchanged
scope and disposition. `validate` prints them and supports `--strict-warnings`; the
report shows them inline. Warnings are not schema errors, and `mixed`/`contested`
transitions are excluded from the monotonic rules rather than forced onto a simple
order.

## Goals and scope

The schema records evidence locations, round-effect bases, blind labels, and audit
judgments. Goals distinguish `ultimate` / `stage` and `existing` / `pending`; the
target axis is not scored when success conditions are absent. The schema has no
aggregate progress score.

## Limits

- The schema makes claim timelines and evidence links checkable; it does not
  establish that a judgment or scientific claim is true.
- The calibration TSV covers round labels. Claim states are edited in the JSON and
  marked for separate review; a claim-level calibration workflow is not included.
- `value_checks` verifies explicit numeric relations. Free-form prose, ranges,
  display strings with significance stars or parentheses, and non-numeric XLSX
  cells are outside it.
