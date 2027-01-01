# Held-out v0.0.16: multi-domain research-event corpus

Status: **FROZEN** as `heldout-v016-r1` on 2027-01-01.
Scorer version: `heldout-eval/1.0.0`.

This directory contains an independent, synthetic held-out test suite for
event-level research-history review. It was designed only from the review
requirements in task-39. It was not derived from Roundweft implementation code,
its tests or any published example, and Roundweft rules were not run or adapted
while the corpus was authored.

The suite consists of five small multi-round research projects, complete
per-round file snapshots, event-level expected labels, a standard-library
event scorer, and an independent consistency validator.

> **Blind-evaluation warning.** The prediction phase must not read
> `expected/expected_events.json` or `tools/build_corpus.py`; both contain the
> expected labels. Implement and freeze the predictor first, produce one
> prediction file per system, then score. The scorer exposes expected events in
> its missed/false-positive lists by design, so inspect reports only after
> predictions are final. See [Freeze discipline](#freeze-discipline).

---

## 1. Corpus at a glance

- **5 projects**, **5 domains**, **34 rounds**, **81 expected events**.
- Each project has **5–8 rounds**, starting with one baseline round (round 1)
  and containing at least one substantive round; there are 5 control rounds
  across the corpus.
- **18 event types** occur in expected labels. Two further taxonomy types,
  `no_change` and `indeterminate`, are auxiliary/abstention types and never
  appear in expected labels.
- All project data are synthetic. Code snippets, datasets, metrics, claims and
  questions are illustrative; the files are not executed as part of scoring.

| project | domain | rounds | substantive rounds | expected events |
| --- | --- | ---: | ---: | ---: |
| `econ_labor_reform` | economics | 7 | 5 | 19 |
| `ml_credit_risk` | machine_learning | 8 | 6 | 28 |
| `bio_pathway_response` | bioinformatics | 7 | 5 | 13 |
| `psych_sleep_memory` | psychology | 6 | 4 | 11 |
| `soc_online_deliberation` | social_science | 6 | 4 | 10 |
| **total** | | **34** | **24** | **81** |

Round roles: 5 baseline rounds, 5 control rounds, 24 substantive rounds.
Baseline and control rounds have `expected_events: []`.

### Event-type coverage (expected counts)

| type | count | type | count |
| --- | ---: | --- | ---: |
| `numeric_added` | 2 | `numeric_modified` | 36 |
| `numeric_became_empty` | 3 | `numeric_from_empty` | 3 |
| `row_deleted` | 8 | `column_deleted` | 2 |
| `file_deleted` | 3 | `historical_result_restored` | 3 |
| `method_changed` | 6 | `model_definition_changed` | 1 |
| `model_call_changed` | 2 | `model_replaced` | 1 |
| `cross_file_related` | 2 | `result_superseded` | 1 |
| `rollback_candidate` | 1 | `protocol_restored` | 1 |
| `conclusion_changed` | 3 | `question_persistent` | 3 |

### Mechanism coverage

The corpus deliberately exercises the mechanisms named in task-39:

- **Indirect variable references**: alias/reassignment chains in analysis code
  (e.g. a significance-level alias, a control-list alias, a promoted-model
  alias, and a computed formula driven by a boolean switch). Tagged cases carry
  `indirect_reference`; a model replacement through an alias is additionally
  tagged `alias` and `reassignment`.
- **Model instantiation and replacement**: three estimator classes occur:
  `HistGradientBoostingClassifier`, `LogisticRegression` and `SVC`. Coverage
  includes a hyperparameter-level definition change, a class replacement through
  an alias/reassignment, and fit/predict call-relation changes in both
  directions.
- **Result invalidation and restoration**: numeric modification, clearing to
  `null`, refilling from `null`, newly added numeric fields, and a return to a
  value recorded in an earlier round (`historical_result_restored`).
- **Data and artifact deletion**: row deletions, column deletions, and file
  deletions, including a file that is recreated in a later round.
- **Historical result restoration**: a full code rollback accompanied by three
  metrics returning to their earlier values (`rollback_candidate` plus
  `historical_result_restored`).
- **Method/spec and protocol restoration**: forward method changes plus a
  protocol-parameter drift round followed by a byte-identical protocol
  restoration.
- **Cross-file association candidates**: the same metric and the same
  before/after values in a structured result file and a narrative report table,
  in two different projects.
- **Superseded results**: a prior result explicitly marked superseded while its
  numeric value stays unchanged.
- **Conclusion retraction and persistent questions**: claim status/statement
  changes, and open questions that remain open across consecutive rounds with a
  new unresolved note.
- **Controls**: four kinds are covered — `format_only` (1), `docs_only` (2),
  `no_change` (1), `seed_or_rerun_only` (1). Control rounds have
  `expected_events: []`.

Coverage counts above are aggregate. Per-round labels, targets, evidence and
mechanism tags are in `expected/expected_events.json` only.

---

## 2. Files, hashes and integrity

```
evaluation/heldout_v016/
├── README.md                         this document
├── evaluate.py                       standard-library event scorer
├── taxonomy.json                     event types, target keys, type families
├── corpus/
│   └── manifest.json                 full per-round file snapshots
├── expected/
│   └── expected_events.json          event-level expected labels (blind!)
├── corpus.sha256                     freeze manifest for the three files above
├── package.sha256                    checksums for the whole package (generated last)
└── tools/
    ├── build_corpus.py               deterministic corpus source (contains labels!)
    └── validate_corpus.py            independent consistency audit
```

### Frozen corpus hashes

`corpus.sha256` lists the three frozen corpus assets. Its own SHA-256 is the
aggregate corpus fingerprint.

| file | SHA-256 |
| --- | --- |
| `corpus/manifest.json` | `ff833d1921c3742899a6b2c9c747c7d2bac6e253097e7ff50fcde867621b8113` |
| `expected/expected_events.json` | `dc6a36af6b6cb3afc57fd00d33b8f623ee95ab4a29eea34bca7168c611a27d6a` |
| `taxonomy.json` | `1d4dcb3969a1f5d83575f3cd79f1947afbeedff5b918af9664ee87398a22dd32` |
| `corpus.sha256` (fingerprint) | `ecd824d58584fb1a92705da8f93b3e53614cc98611c25b8d366ef1e0b75c7913` |

`corpus.sha256` uses the usual `<sha256>  <relative-path>` format with paths
relative to this directory (the corpus root).

`package.sha256` (created after all package files were final) covers
`README.md`, `evaluate.py`, `taxonomy.json`, `corpus/manifest.json`,
`expected/expected_events.json`, `corpus.sha256`, `tools/build_corpus.py` and
`tools/validate_corpus.py`. It excludes itself. It is an integrity aid, not part
of the corpus freeze; the authoritative held-out freeze is `corpus.sha256`.

### Verification

- `evaluate.py` verifies `corpus.sha256` automatically before scoring. It
  resolves the corpus root from the expected file location (the parent of
  `expected/`, or the expected file's directory otherwise), verifies every
  listed file, and requires the expected file itself to be listed. On mismatch
  it exits with code **3** without scoring. `--no-verify-freeze` skips this check
  for diagnostics; do not use it for official scoring. The report records the
  freeze fingerprint, expected/manifest/taxonomy/evaluator hashes, and whether
  verification was performed.
- `tools/validate_corpus.py` is a read-only audit. It re-derives numerically
  verifiable event families from snapshots and checks them against expected
  labels, checks target anchors, control-round semantics, coverage and hashes.
  Run it with:

  ```powershell
  python evaluation/heldout_v016/tools/validate_corpus.py
  ```

  At freeze time it reports `VALIDATION OK` (over 1,800 checks).

---

## 3. Manifest format and materializing rounds

`corpus/manifest.json` has this shape:

```json
{
  "schema_version": "roundweft-heldout-corpus/1",
  "corpus_version": "heldout-v016-r1",
  "round_semantics": "full_snapshot_after_round",
  "projects": [
    {
      "project": "<id>",
      "domain": "<domain>",
      "title": "...",
      "description": "...",
      "languages": ["..."],
      "rounds": [
        {"round": 1, "files": {"relative/path.ext": "complete UTF-8 file text\n"}}
      ]
    }
  ]
}
```

Key properties:

- **Full snapshots, not deltas.** Every round entry contains every file present
  after that round. Round 1 is the initial baseline. An event in round `r` is
  defined by comparing the round-`r` snapshot with the round-`r-1` snapshot.
- **Deletion is absence.** A file in round `r-1` that is missing from round `r`
  has been deleted; a path that appears only in round `r` has been added.
- **Round 1 has no predecessor.** Expected events for round 1 are always `[]`.
- Project-relative paths use forward slashes. All files are small UTF-8 text
  files ending in a newline. No file is binary.
- Round numbers are consecutive from 1. Manifest project and round order match
  the expected file.

Materialize snapshots without touching the expected labels, for example:

```python
import json
from pathlib import Path

corpus_dir = Path("evaluation/heldout_v016")
manifest = json.loads((corpus_dir / "corpus/manifest.json").read_text(encoding="utf-8"))
out_root = Path("work/heldout_v016")

for project in manifest["projects"]:
    for round_entry in project["rounds"]:
        target = out_root / project["project"] / f"round_{round_entry['round']:02d}"
        for rel_path, content in round_entry["files"].items():
            path = target / rel_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
```

Use round snapshots in order. Do not use the expected file, the builder script
or any missed/false-positive list while implementing the predictor.

### Project layout conventions

All projects follow the same directory conventions, which are part of the
target semantics:

| directory / file | role |
| --- | --- |
| `src/`, `analysis/`, `scripts/` | analysis code (`.py`, `.R`, ...) |
| `protocol/` | protocol/spec documents |
| `data/` | tabular datasets (CSV; first column is the stable row key) |
| `results/` | machine-readable result files (JSON) |
| `report/` | narrative reports, tables and `claims.json` |
| `notes/` | `questions.json` |
| `logs/` | run logs (non-research artifacts) |
| `README.md`, `docs/` | project documentation |

The scorer does not infer roles; these conventions define what is labeled in
the corpus.

---

## 4. Event taxonomy

The full machine-readable taxonomy (type descriptions, canonical target keys,
type families and control kinds) is in `taxonomy.json`. `expected_events.json`
has the shape:

```json
{
  "corpus_version": "heldout-v016-r1",
  "projects": [
    {
      "project": "<id>",
      "domain": "<domain>",
      "rounds": [
        {
          "round": 3,
          "role": "substantive",
          "control_kind": null,
          "expected_events": [
            {
              "event_id": "<id>",
              "project": "<id>",
              "round": 3,
              "type": "<type>",
              "target": {"...": "..."},
              "evidence": "short visible justification",
              "tags": ["informational mechanism tag"]
            }
          ]
        }
      ]
    }
  ]
}
```

`role` is `baseline`, `control` or `substantive`. Baseline and control rounds
always have `expected_events: []`; control rounds carry a `control_kind`.
`evidence` and `tags` are audit metadata; they are not used for scoring.

### 4.1 Canonical target keys

A target is a JSON object. The scorer uses the keys listed for the event type
as **identity facets**; extra keys in a prediction target are ignored. Expected
targets contain exactly the identity keys.

| type | counts as | identity target keys | meaning |
| --- | --- | --- | --- |
| `numeric_added` | event | `path`, `field` | Numeric result field absent previously, numeric now. |
| `numeric_modified` | event | `path`, `field` | Numeric result field changes to a different numeric value not held earlier for that field. |
| `numeric_became_empty` | event | `path`, `field` | Numeric result field becomes empty (`null` or `""`). |
| `numeric_from_empty` | event | `path`, `field` | Empty result field becomes numeric. |
| `historical_result_restored` | event | `path`, `field` | Numeric result field returns to a value the field held in an earlier round. |
| `row_deleted` | event | `path`, `row_key` | Row removed from a data CSV; `row_key` is its first-column identifier value. |
| `column_deleted` | event | `path`, `column` | Column removed from a data CSV. |
| `file_deleted` | event | `path` | File present in the previous snapshot is absent. |
| `method_changed` | event | `path`, `field` | Analysis method/spec lever changes. `field` is the edited code identifier or protocol parameter key. |
| `model_definition_changed` | event | `path`, `model` | Same estimator class, changed definition/hyperparameters. `model` is the estimator class name. |
| `model_replaced` | event | `path`, `model` | Promoted model role is replaced by another estimator class. `model` is the new effective class name. |
| `model_call_changed` | event | `path`, `call`, `model` | The model invoked by a fit or predict call changes. `call` is `fit` or `predict`; `model` is the class now invoked. |
| `cross_file_related` | event | `metric`, `paths` | Same metric and same numeric before/after values in at least two files in one round. Additive to base numeric events. |
| `result_superseded` | event | `path`, `field` | A previously reported result is explicitly marked superseded. Target is the superseded result, not the superseding artifact. |
| `rollback_candidate` | event | `path` | An analysis code/config file is restored byte-for-byte to an earlier round's version. |
| `protocol_restored` | event | `path` | A protocol/spec file under `protocol/` is restored byte-for-byte to an earlier round's version. |
| `conclusion_changed` | event | `path`, `claim` | A recorded claim changes status or substantive statement. `claim` is the claim identifier. |
| `question_persistent` | event | `question` | An open question stays open across consecutive rounds and gets a new unresolved note. `question` is the question identifier. |
| `no_change` | auxiliary | none (optional) | Predictor's explicit "no research event" assertion. Never expected; not scored. |
| `indeterminate` | abstention | none (optional) | Predictor cannot judge. Never expected; reported as an indeterminate ratio. |

`row_key` values are the first-column values of data CSVs; every data CSV in
this corpus has a stable identifier in its first column.
`claim` identifiers come from `report/claims.json`; `question` identifiers come
from `notes/questions.json`. `model` is an estimator class name, not a variable
name.

### 4.2 Labeling rules and precedence

The following rules define how the expected labels were assigned. They are
part of the scoring contract; a predictor should emit all applicable atomic
events, using the precedence rules below.

1. **Numeric lifecycle applies to structured result files under `results/`
   that are present in both consecutive snapshots.**
   - Field absent → numeric: `numeric_added`.
   - Empty (`null`/`""`) → numeric: `numeric_from_empty`.
   - Numeric → empty: `numeric_became_empty`.
   - Numeric → different numeric that has appeared earlier for that field:
     `historical_result_restored` (not `numeric_modified`).
   - Numeric → different numeric not seen earlier: `numeric_modified`.
   - Numeric → same numeric: no event.
   - A deleted file yields only `file_deleted`; fields in it are not labeled
     `numeric_became_empty`. Newly created files do not get numeric lifecycle
     events. These rules keep event granularity unambiguous.
   - Narrative copies (Markdown tables/reports) do not get numeric lifecycle
     events; they can participate only in `cross_file_related`.
2. **`cross_file_related` is additive.** In a round where a metric's numeric
   before and after values are identical in at least two files, emit the base
   numeric event(s) for the structured result file(s) and, additionally,
   `cross_file_related` with the sorted list of files. A newly created or
   deleted file is not a before/after pair. Reports may mirror a structured
   result in a Markdown table; the table contributes a path to the relation but
   not a separate numeric event.
3. **Deletions.** Row deletion is per removed row key; column deletion is per
   removed column; file deletion is per removed file. A whole-file deletion is
   not expanded into row/column events for that file. Subset files can each have
   their own deletion events (e.g. a sample column and the corresponding
   metadata row).
4. **Method/spec changes.** A substantive change to a method lever in code
   (threshold, formula/covariates, model options, trend option, etc.) is
   `method_changed`, with `field` equal to the **directly edited lever**
   identifier. If a downstream alias or derived expression propagates the
   change, the target remains the edited source lever, not the downstream
   consumer. For protocol documents, a substantive parameter change is
   `method_changed` with `field` equal to the protocol key, even if code and
   results do not change in that round. Method changes are not suppressed when
   they also change numeric results; emit both the method event and the numeric
   events.
5. **Model events.** Distinguish by mechanism and class identity:
   - same primary estimator class, changed definition/hyperparameters →
     `model_definition_changed`;
   - primary model class replaced (including through an alias/reassignment) →
     `model_replaced`;
   - a fit or predict call switches to a model of another class (including
     `predict_proba`) → `model_call_changed`, with the class invoked at that
     call after the change. `call` is canonical `fit` or `predict`.
   A model event and resulting metric changes are both labeled.
6. **Full-file restoration.** If an analysis code/config file is byte-identical
   to an earlier round's version and differs from the previous round, label
   `rollback_candidate` for that path and suppress method/model events for that
   file in that round. If a `protocol/` file is byte-identical to an earlier
   version, label `protocol_restored` and suppress `method_changed` for that
   protocol path in that round. Result values that return to earlier values are
   labeled `historical_result_restored` independently. Documentation files that
   happen to revert are not labeled. `rollback_candidate` is scoped to analysis
   code/config files, not results, docs or protocol documents.
7. **Supersession.** `result_superseded` is emitted when a prior result is
   explicitly marked superseded while its numeric value may remain unchanged.
   The target is the prior result location (`path`, `field`), not the new
   artifact that supersedes it.
8. **Claims and questions.** `conclusion_changed` is emitted when a claim's
   status or statement changes in `report/claims.json`. `question_persistent`
   is emitted at round `r` when a question was `open` in round `r-1`, is still
   `open` in round `r`, and round `r` adds a new note that leaves it unresolved.
   A question introduced in round `r` is not yet persistent; a question resolved
   in round `r` is not persistent. Each question in this corpus yields at most
   one persistence checkpoint; questions are resolved or dropped in the next
   round. A newly opened question at the end of a project is not persistent.
9. **Controls.** Baseline and control rounds must produce no determinate event
   under the scoring contract. `format_only` changes only formatting/comments
   of code while preserving its AST; `docs_only` changes only README/docs;
   `no_change` is an identical snapshot; `seed_or_rerun_only` changes only a run
   log (a re-run that leaves research artifacts untouched).
10. **`no_change` and `indeterminate` are never expected labels.** Control
    rounds explicitly carry `expected_events: []`. Predictions may use
    `no_change` or abstention markers; see the scoring policy below.

---

## 5. Prediction format

A predictions file is a JSON object with a top-level `events` array:

```json
{
  "events": [
    {
      "project": "some_project",
      "round": 3,
      "type": "numeric_modified",
      "target": {"path": "results/example.json", "field": "metric_a"},
      "source": "optional evidence, ignored for matching"
    }
  ]
}
```

Field rules:

- `project` (required): exact expected project id, case-sensitive after trimming.
- `round` (required): integer (integer-valued float or integer string accepted).
- `type` (required): event type name; matching is case-insensitive and trimmed.
  Unknown type names are accepted as determinate events, produce a warning, and
  can never match an expected event.
- `target` (required for determinate events): a non-empty JSON object. It must
  contain every identity key of the expected event being claimed; extra keys
  are ignored for matching. For `no_change` and abstention entries, `target` is
  optional and ignored.
- `source` (optional): any JSON value; ignored for matching. It is echoed in
  false-positive records when present.
- `indeterminate` (optional boolean) and `status` (optional string): abstention
  markers; see §6.4.

A file's label defaults to its filename stem; duplicate stems get `-2`, `-3`,
... suffixes. Use `--labels A B C` to set explicit unique labels.

### 5.1 Entry classification (precedence)

Each validated prediction entry is classified in this order:

1. **Indeterminate/abstention** if any of: `type` is `indeterminate` or
   `unknown`; `indeterminate` is `true`; `status` (case-insensitive) is one of
   `indeterminate`, `unknown`, `abstain`, `abstention`. This takes precedence
   over `type: "no_change"`.
2. **Auxiliary `no_change`** if `type` is `no_change` and no abstention marker
   was present.
3. **Determinate event** otherwise. Determinate entries require a non-empty
   target and enter precision/recall. An unknown type without an abstention
   marker is determinate and produces a warning.

### 5.2 Validation and scope

- Missing required fields, a non-object target, a determinate event without a
  target, or a non-integer round are schema errors (exit code 2).
- Predictions may reference project/round buckets not present in expected. Those
  entries are not schema errors. Determinate entries in such buckets are false
  positives with reason `out_of_scope`; all entries in those buckets count in
  the entry totals and indeterminate ratio, and a warning is recorded.
- JSON files may have a UTF-8 BOM.
- A project/round with no expected events (`baseline` or `control`) still forms
  a bucket: any determinate prediction there is a false positive, with reason
  `control_round` or `baseline_round`.

---

## 6. Scoring protocol

`evaluate.py` is standard-library only and implements one exact event-matching
pass per requested target mode. Results are computed independently for
`strict` and `lenient` modes when `--mode both` (the default).

### 6.1 Event matching and primary metrics

Within each `(project, round)` bucket:

- Expected events are considered in file order; determinate predictions in
  prediction-file order.
- A **match (TP)** is a pair with the same type (after lowercasing) and a target
  match under the current mode (all expected identity facets present and equal;
  extra predicted facets ignored). Matching is one-to-one and order-stable: the
  first still-unmatched compatible prediction is paired with the current
  expected event.
- Extra predictions beyond a matching are false positives; extra expected
  events are missed.

For a set of buckets:

| quantity | definition |
| --- | --- |
| `expected` | number of expected events |
| `predicted` | number of determinate prediction entries (abstentions and `no_change` excluded) |
| `matched` | TP count |
| `precision` | `matched / predicted` |
| `accuracy` | **equal to `precision`**: `matched / predicted` (task-39's event-level accuracy) |
| `recall` | `matched / expected` |
| `f1` | `2 * matched / (expected + predicted)` |
| `false_positives` | `predicted - matched` |
| `missed` | `expected - matched` |

Zero-denominator values (JSON uses `null`, summary prints `n/a`):

- `precision`/`accuracy`: `null` only when both `predicted == 0` and
  `expected == 0`; if `predicted == 0` and `expected > 0`, value is `0.0`.
- `recall`: `null` when `expected == 0`.
- `f1`: `null` only when `expected + predicted == 0`; otherwise the count
  formula applies, so an empty-expected bucket with false positives has
  `f1 = 0.0`, and a bucket with expected events but no predictions has `f1 = 0.0`.

Metrics are rounded to 6 decimals in JSON. `accuracy` is reported alongside
`precision` for task-39 compatibility and always has the same value.

### 6.2 Strict vs lenient target matching

The mode affects **target matching only**. Type matching is always the same
exact (lowercased) type equality. The identity facets compared are always the
keys in the expected event's target; extra keys in a prediction target are
ignored. The two modes are reported side by side so a run can be compared under
a conservative and a tolerant reading.

| facet | strict | lenient (additional tolerance) |
| --- | --- | --- |
| general strings | trim; case-sensitive | plus case-insensitive comparison |
| `path` | backslashes → `/`, strip leading `./`, collapse repeated `/`; exact | plus casefold; one path may be a `/`-boundary suffix of the other (e.g. `metrics.json` vs `results/metrics.json`) |
| `field` | exact after trim | plus casefold; one may be a `.`-boundary suffix of the other (e.g. `f1` vs `metrics.f1`) |
| `paths` | set equality after strict path normalization (order-insensitive) | plus casefold/suffix matching; predicted list must contain at least two paths, and every expected path must match some predicted path; extra predicted paths are allowed |
| `call` | exact (canonical values `fit`, `predict`) | plus `predict_proba`/`predict_log_proba`/`predictions` → `predict`, `fit_transform`/`train` → `fit` |
| `model` | exact class name | plus casefold and removal of a module prefix up to the last `.` (e.g. `sklearn.svm.SVC` vs `SVC`) |
| `column` | exact | plus casefold and whitespace/hyphen → `_` normalization |
| `row_key` | exact string (numbers canonicalized to strings) | plus casefold |
| `metric`, `question`, `claim` | exact after trim | plus casefold |

Numbers in scalar facets are canonicalized (`3.0` → `"3"`). Type names are
lowercased/trimmed in both modes. Strict mode is the conservative headline
reading; lenient mode is diagnostic.

### 6.3 Error attribution

Attribution is a **diagnostic** and never changes precision/recall. It uses the
same per-bucket partition as scoring and is computed independently per mode.
After exact matching, unmatched predictions and unmatched expected events in the
same `(project, round)` bucket may be paired in the following priority order
(only if both are still unpaired):

1. **`type_error`** — a prediction's target fully matches an expected event
   under the current mode, but the type differs.
2. **`target_error`** — a prediction has the same type as an expected event,
   but its target does not fully match. (Same-type unmatched pairs are eligible
   even when they share no facet; this is the "same-round fuzzy" bucket.)
3. **`type_and_target_error`** — different types, at least one shared facet,
   and the two types belong to a common family in the type mapping.
4. **`type_and_target_error`** — different types, at least one shared facet,
   with unrelated types (lower-priority catch-all).

Pairing is greedy and deterministic: within a priority, candidates are sorted by
higher target-facet overlap, then earlier expected event, then earlier
prediction. Each prediction/expected event can be paired at most once. There is
no cross-round pairing. Target overlap is the number of expected identity
facets whose values match under the current mode (for `paths`, a non-empty
intersection/match).

**Type mapping.** `taxonomy.json` defines families used only for step 3 and for
diagnostics:

| family | members |
| --- | --- |
| `numeric_result` | `numeric_added`, `numeric_modified`, `numeric_became_empty`, `numeric_from_empty`, `historical_result_restored` |
| `data_deletion` | `row_deleted`, `column_deleted`, `file_deleted` |
| `model_change` | `model_definition_changed`, `model_call_changed`, `model_replaced` |
| `specification_change` | `method_changed`, `protocol_restored`, `rollback_candidate` |
| `result_status` | `result_superseded`, `historical_result_restored`, `conclusion_changed` |
| `narrative_status` | `conclusion_changed`, `question_persistent` |
| `cross_file` | `cross_file_related` |

Two types are "related" if they share at least one family. The mapping is not
used for TP matching.

**Unpaired false positives.** A determinate prediction that remains unpaired is
a `false_positive` with one reason, checked in this priority order:

| reason | meaning |
| --- | --- |
| `out_of_scope` | project/round bucket is not present in expected |
| `control_round` | bucket is a control round (expected is empty) |
| `baseline_round` | bucket is a baseline round (expected is empty) |
| `duplicate` | an earlier prediction in the same bucket has an identical type and identical target JSON (keys sorted for the comparison), and this occurrence remained unpaired; the earlier occurrence may have been matched or may itself be unpaired |
| `no_corresponding_expected` | no remaining expected event matched, mapped or overlapped |

Paired false positives have `reason: null` and `paired_expected_id` set.

**Missed expected events.** For each expected event not matched:

- `miss_reason` is the paired false-positive category (`type_error`,
  `target_error`, `type_and_target_error`) if the attribution pass paired it to
  a prediction, with `paired_prediction_event` and
  `paired_prediction_type`; or
- `miss_reason = "omitted"` if unpaired.

Aggregated counts in `attribution`:

- `false_positives_by_attribution`: partitions **all** determinate false
  positives into `type_error`, `target_error`, `type_and_target_error` and
  `false_positive` (the last is unpaired). Sum equals `predicted - matched`.
- `false_positive_reasons`: partitions the unpaired false positives by the five
  reasons above. Sum equals `false_positives_by_attribution.false_positive`.
- `miss_reasons`: partitions missed expected events into `type_error`,
  `target_error`, `type_and_target_error` and `omitted`. Sum equals
  `expected - matched`.

Because attribution is heuristic, treat it as a diagnostic for error analysis,
not as a second score. Only exact type+target matches earn TP.

### 6.4 Indeterminate / abstention

Abstention markers are defined in §5.1. Abstaining entries:

- are **excluded** from `predicted`, precision/accuracy, recall and F1;
- do **not** count as false positives, including in control rounds;
- can never cover an expected event, so an expected event left uncovered is
  still a miss (usually `omitted`);
- are counted in `entry_counts.total` and `indeterminate.count`.

`indeterminate.ratio` is:

```
indeterminate.count / total prediction entries
```

where the denominator includes **all** validated entries in the file:
determinate + `no_change` + abstentions, including out-of-scope entries. The
same denominator definition applies to `indeterminate.by_project` and
`indeterminate.by_round`. A per-round row appears only if that round has at
least one abstention. `indeterminate.entries` lists each abstaining entry. An
abstention ratio of `null` means the prediction file has zero entries.

### 6.5 `no_change` and control rounds

- `no_change` is a round-level auxiliary assertion. It is never present in
  expected labels; control rounds have `expected_events: []`.
- `no_change` entries are excluded from `predicted`, precision/accuracy, recall
  and F1. They are not false positives on control rounds.
- The report records counts by role and:
  - `control_rounds_with_no_change_claim`: number of control rounds with at
    least one `no_change` entry;
  - `control_no_change_coverage`: that count divided by the number of control
    rounds (informational only, **not** a scored success metric);
  - the entries themselves.
- Control cleanliness is measured separately from primary precision:
  `round_diagnostics.control_false_positives` is the number of determinate
  predictions made in control rounds (all are false positives because expected
  is empty); `control_clean_rounds` counts control rounds with zero determinate
  predictions; `control_clean_rate = clean / control_rounds`. Baseline rounds
  have analogous diagnostics. These diagnostics are mode-independent.
- A prediction can achieve high control cleanliness by emitting nothing; that
  does not help recall. Conversely, emitting `no_change` on controls neither
  helps nor hurts primary precision/recall. Both summaries are reported so the
  behavior is visible.

### 6.6 Breakdowns

Each mode result includes:

- `by_type`: per event type with `expected` support, `predicted` count,
  `matched`, precision/accuracy, recall, F1, false positives and missed.
  Taxonomy order is used for known types, followed by any unknown predicted
  types; only types with nonzero expected support or predictions appear.
- `by_project`: expected project order, followed by out-of-scope projects;
  counts and metrics use the same definitions over all buckets for that project.
- `by_round`: every bucket in expected order, followed by out-of-scope buckets
  sorted by `(project, round)`. Each row has `project`, `round`, `role`
  (`baseline`/`control`/`substantive`/`out_of_scope`), `control_kind`, and the
  full metric fields. Round-level metrics use the same zero-denominator rules;
  baseline/control rows with no predictions have `null` precision/recall/F1.
  Out-of-scope rows have `expected = 0`.
- `missed` and `false_positives`: complete lists with the fields described in
  §6.3. The readable summary prints at most `--max-list` items per list
  (default 30; `0` = unlimited) and points to the JSON for the rest.

### 6.7 Comparing multiple predictions

Multiple `--predictions` files are evaluated in one run and labelled A/B/C (or
custom labels via `--labels`). `comparison` contains:

- `labels`, `first_label`;
- for each mode (`strict`, `lenient`):
  - `metrics`: the full primary metric block for each label;
  - `delta_vs_first`: for labels after the first, `current - first` for
    `precision`, `recall`, `f1` (rounded to 6 decimals; `null` if either value
    is `null`);
  - `best_by_f1`: label with highest numeric F1 (ties go to the earliest label;
    `null` if no label has a numeric F1);
  - `by_type_f1`: per-type F1 for each label.

The readable summary begins with side-by-side comparison tables and deltas, then
prints per-label details. Per-round rows with no false positives/misses and a
substantive role are omitted from the summary; the full `by_round` table is in
JSON.

---

## 7. CLI reference

Run from the repository root (or anywhere; defaults resolve relative to the
script):

```powershell
python evaluation/heldout_v016/evaluate.py `
  --predictions runs/A.json runs/B.json runs/C.json `
  --labels A B C `
  --json-out runs/heldout_report.json `
  --summary-out runs/heldout_summary.txt
```

Options:

| option | meaning |
| --- | --- |
| `--expected PATH` | expected events JSON; default `expected/expected_events.json` next to `evaluate.py` |
| `--predictions PATH [PATH ...]` | required; one or more predictions JSON files |
| `--labels LABEL [LABEL ...]` | optional unique labels, one per predictions file; default file stems with deduplication |
| `--mode {strict,lenient,both}` | target matching mode; default `both` |
| `--taxonomy PATH` | taxonomy JSON; default `taxonomy.json` next to `evaluate.py` |
| `--json-out PATH` | write full JSON report |
| `--summary-out PATH` | write readable summary |
| `--quiet` | suppress summary on stdout |
| `--max-list N` | max missed/false-positive items printed per summary list; default 30, `0` unlimited |
| `--no-verify-freeze` | skip `corpus.sha256` verification (diagnostic only) |

Output behavior:

- The readable summary is printed to **stdout** by default.
- `--json-out` writes the full JSON report; if it is omitted, the JSON report is
  printed to stdout **after** the summary under a `=== JSON REPORT ===`
  delimiter.
- `--summary-out` writes the summary to a file (parent directories created).
- `--quiet` suppresses the stdout summary. With `--quiet` and no `--json-out`,
  stdout is pure JSON. With `--quiet` and `--json-out`, nothing is printed on
  stdout.
- Exit codes: `0` evaluation completed (misses/false positives do not change
  the exit code); `2` usage/schema/expected validation error; `3` corpus freeze
  verification failure.

Examples:

```powershell
# one system, both modes, full artifacts
python evaluation/heldout_v016/evaluate.py `
  --predictions runs/system.json `
  --json-out runs/report.json --summary-out runs/summary.txt

# compare two versions
python evaluation/heldout_v016/evaluate.py `
  --predictions runs/v1.json runs/v2.json --labels v1 v2 `
  --mode both --json-out runs/compare.json

# strict-only diagnostics; JSON only on stdout
python evaluation/heldout_v016/evaluate.py `
  --predictions runs/system.json --mode strict --quiet > runs/strict.json

# audit the frozen corpus without scoring
python evaluation/heldout_v016/tools/validate_corpus.py
```

### Report structure (JSON)

Top level:

- `schema_version`, `evaluator` (`name`, `version`, `sha256`);
- `inputs`: expected file/hash, corpus version, taxonomy version, corpus freeze
  info (file, fingerprint, verified/skipped, per-file hash list), manifest and
  taxonomy file/hash, evaluator file/hash;
- `modes`: list of evaluated modes;
- `scoring`: short definitions of matching, precision/accuracy, recall, F1 and
  abstention denominators;
- `predictions`: map label → prediction result;
- `comparison`: multi-prediction comparison (§6.7).

Each prediction result contains `label`, `file`, `sha256`, `warnings`,
`entry_counts` (`total`, `determinate`, `indeterminate`, `no_change`),
`scope` (out-of-scope entry/bucket counts), `round_diagnostics`,
`indeterminate`, `no_change`, and one `strict`/`lenient` object per requested
mode. Each mode object has `target_mode`, `metrics`, `attribution`, `by_type`,
`by_project`, `by_round`, `missed`, `false_positives`.

`inputs.corpus_freeze.verified` is `true` only after every file listed in
`corpus.sha256` was verified and the expected file itself was listed. The
`freeze_sha256` value is the SHA-256 of `corpus.sha256` (the aggregate
fingerprint). Keep the report's `inputs` block with any published score so the
exact frozen label set and evaluator version are traceable.

---

## 8. Freeze discipline

1. **Do not tune extraction rules on this corpus.** It is a held-out one-shot
   test, not a development set. Aggregate coverage in this README is provided
   for reporting; it is not a license to iterate against expected events.
2. **Blind prediction first.** Treat `expected/expected_events.json` and
   `tools/build_corpus.py` as label-bearing and off-limits until predictions
   are frozen. The manifest, taxonomy, this README and `evaluate.py` are the
   safe authoring contract. Do not inspect the scorer's missed/false-positive
   lists and then change the predictor on this same corpus.
3. **One prediction run per system.** Produce predictions from the v0.0.16
   implementation after it is frozen; evaluate that prediction. Report both
   strict and lenient results with the generated report JSON. If multiple
   versions are compared, decide the versions and prediction files before
   looking at any expected event.
4. **Do not edit frozen assets.** `corpus/manifest.json`,
   `expected/expected_events.json` and `taxonomy.json` are frozen under
   `corpus.sha256`. Any edit breaks verification. The evaluator refuses to score
   when the freeze is mismatched (exit 3).
5. **Changes require a new corpus version.** If extraction rules or scoring
   semantics change after seeing this corpus, freeze a **new** revision (for
   example `heldout-v016-r2`) with new hashes and new labels; do not silently
   mutate `heldout-v016-r1`. Keep the old revision for comparison. If the
   scorer semantics change, bump `EVALUATOR_VERSION` and re-freeze the package;
   do not alter metric definitions to improve a score on the existing corpus.
6. **`--no-verify-freeze` is diagnostic only.** Official reports should verify
   the freeze and retain the `inputs` block. Package integrity should be checked
   against `package.sha256` (and ideally an externally recorded hash).

`corpus.sha256` protects the labels and corpus from accidental drift. It is not
a cryptographic commitment against an adversary who can rewrite the README,
package hash and all deliverables; the primary control is procedural: freeze
predictions before opening labels.

---

## 9. Known limitations

- The corpus is synthetic and small by design: 5 projects, 34 rounds, 81
  events. It targets event-level extraction quality, not statistical validity
  or UI behavior.
- Expected labels follow the conventions and precedence rules in this README.
  In particular, target naming (`model` = estimator class; `field` = directly
  edited lever; protocol parameter keys; sorted `paths`) and the additive
  nature of `cross_file_related` are part of the contract. A predictor that
  uses different target conventions will be scored as target errors.
- Target matching is intentionally literal. Strict/lenient modes tolerate path,
  field, call, module-prefix and case variants, but do not infer synonyms for
  model or method names.
- Error attribution is heuristic and deterministic (§6.3); only exact
  type+target matches are TP. Attribution is useful for diagnosing whether an
  unmatched prediction had the right target with the wrong type, or the right
  type with a wrong target, but it is not a second correctness score.
- Numeric values, code and reports are illustrative and were not executed.
  `tools/validate_corpus.py` checks snapshot-derived invariants, not whether the
  synthetic statistics would arise from a real analysis.
- The corpus contains no personal, proprietary or real participant data.

---

## 10. Provenance

- Authored 2027-01-01 for v0.0.16 from task-39 requirements only.
- Corpus version: `heldout-v016-r1`; taxonomy version: `1.0`; evaluator:
  `heldout-eval/1.0.0`.
- `tools/build_corpus.py` deterministically regenerates the frozen manifest,
  expected labels, taxonomy and `corpus.sha256`. It embeds the expected content
  and must be treated as label-bearing. `tools/validate_corpus.py` is an
  independent read-only audit and contains no prediction oracle.
