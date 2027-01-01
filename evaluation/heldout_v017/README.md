# Held-out v0.0.17: format-stratified research-event corpus

Status: **FROZEN** as `heldout-v017-r1` on 2027-01-01.
Scorer version: `heldout-eval/1.1.0`. Report schema: `roundweft-heldout-report/2`.
Taxonomy version: `1.1`.

This directory contains a fresh, independent, synthetic held-out test suite for
event-level research-history review at v0.0.17. It was authored only from
task-44's review requirements and the public v0.0.16 scoring contract
(`evaluation/heldout_v016/README.md` and `evaluate.py`). It is **not** derived
from the Roundweft implementation, its tests or design documents, from the
v0.0.16 expected labels, from the v0.0.16 corpus builder, or from any scoring
report. Roundweft extraction rules were not run or adapted while the corpus was
authored. All six projects, their domains, files, values, claims and questions
are new and synthetic; `evaluation/heldout_v016/` is preserved untouched as a
historical benchmark.

The suite consists of six small multi-round research projects across two
format tracks, complete per-round text snapshots, event-level expected labels
with `format` and `format_scope` metadata, a standard-library event scorer with
stratified breakdowns, and an independent consistency validator.

> **Blind-evaluation warning.** The prediction phase must not read
> `expected/expected_events.json`, `tools/build_corpus.py`,
> `comparison_subset.json` or `build/heldout-v017/` while implementing a
> predictor: all contain or derive from expected labels. Implement and freeze
> the predictor first, produce one prediction file per system, then score. The
> scorer exposes expected events in its missed/false-positive lists by design;
> inspect reports only after predictions are final. See
> [Freeze discipline](#10-freeze-discipline).

---

## 1. Corpus at a glance

- **6 projects**, **6 domains**, **44 rounds**, **107 expected events**.
- Each project has **6–8 rounds**: round 1 is the baseline (no predecessor);
  substantive rounds carry expected events; control rounds carry
  `expected_events: []`.
- **82 supported-format events** and **25 unfamiliar-format events**; the two
  unfamiliar-format projects are homogeneous unfamiliar-format slices.
- **18 event types** occur in expected labels. The auxiliary/abstention types
  `no_change` and `indeterminate` never appear in expected labels.
- All project data are synthetic text files. Code is illustrative and is not
  executed as part of scoring. No personal, proprietary or real participant
  data are included.

| project | domain | format track | rounds | events |
| --- | --- | --- | ---: | ---: |
| `mat_battery_screening` | materials_science | supported | 8 | 27 |
| `hydro_watershed_balance` | hydrology | supported | 7 | 21 |
| `robo_slam_calibration` | robotics | supported | 7 | 12 |
| `astro_transit_vetting` | astronomy | supported | 8 | 22 |
| `lingo_diachronic_drift` | computational_linguistics | unfamiliar | 7 | 14 |
| `archaeo_radiocarbon_chronology` | archaeology | unfamiliar | 7 | 11 |
| **total** | | | **44** | **107** |

Round roles: 6 baselines, 5 controls, 33 substantive rounds. Baseline and
control rounds have `expected_events: []`.

### 1.1 Event-type coverage (expected counts)

| type | count | type | count |
| --- | ---: | --- | ---: |
| `numeric_added` | 3 | `numeric_modified` | 28 |
| `numeric_became_empty` | 6 | `numeric_from_empty` | 6 |
| `historical_result_restored` | 6 | `row_deleted` | 4 |
| `column_deleted` | 2 | `file_deleted` | 4 |
| `method_changed` | 13 | `model_definition_changed` | 4 |
| `model_replaced` | 4 | `model_call_changed` | 4 |
| `cross_file_related` | 8 | `result_superseded` | 1 |
| `rollback_candidate` | 4 | `protocol_restored` | 2 |
| `conclusion_changed` | 3 | `question_persistent` | 5 |

### 1.2 Format coverage (expected counts)

Direct event formats:

| format | scope | count | format | scope | count |
| --- | --- | ---: | --- | --- | ---: |
| `json_nested` | supported | 31 | `csv` | supported | 12 |
| `tsv` | supported | 3 | `python` | supported | 10 |
| `protocol_md` | supported | 6 | `claims_json` | supported | 3 |
| `questions_json` | supported | 5 | `config_yaml` | supported | 3 |
| `config_toml` | supported | 3 | `config_json` | supported | 1 |
| `r` | unfamiliar | 10 | `yaml_results` | unfamiliar | 6 |
| `xml_results` | unfamiliar | 6 | | | |

Composite cross-format labels (the narrative table formats `markdown_table`
and `latex_table` participate only through these labels by contract, so they
have no standalone expected events):

| format | scope | count |
| --- | --- | ---: |
| `cross_format_json_markdown` | supported | 3 |
| `cross_format_csv_json` | supported | 1 |
| `cross_format_json_markdown_tsv` | supported | 1 |
| `cross_format_latex_yaml` | unfamiliar | 2 |
| `cross_format_latex_xml` | unfamiliar | 1 |

### 1.3 Mechanism coverage

The corpus deliberately exercises the v0.0.17 review requirements without
changing the v0.0.16 event taxonomy:

- **CSV column-name alignment**: a supported project reorders the columns of
  its single-row results CSV at the same time as values change; expected
  `numeric_modified` events name the columns, and the reordered CSV takes part
  in a JSON↔CSV `cross_file_related` event. A positional comparator would
  misattribute fields.
- **Nested JSON metric lifecycle**: one supported project carries nested
  `diagnostics.*` metrics through add, modify, empty (`null`), refill and
  historical restoration; the other supported projects cover flat JSON
  lifecycle, supersession and cross-format mirrors.
- **Markdown results tables**: single-row Markdown tables mirror structured
  results and produce JSON↔Markdown cross-file relations in three supported
  projects.
- **Structured claims/questions**: claim retraction, statement-only claim
  change, status change, and five persistent-question checkpoints (open across
  consecutive rounds with a new unresolved note).
- **Protocol/config parameters and byte-level recovery**: protocol parameter
  drift followed by a byte-identical protocol restoration; config parameter
  changes and byte-identical config rollback (TOML and YAML); code rollback
  (Python and R); parameter-level changes continue to be labeled
  `method_changed`.
- **Cross-format same-metric relations**: JSON↔Markdown, JSON↔CSV,
  JSON↔Markdown↔TSV (multi-file duplicate output), YAML↔LaTeX and XML↔LaTeX,
  in five projects. At least one relation involves three files.
- **Python model events**: a hyperparameter definition change, a primary-model
  replacement through an alias/reassignment, and `fit`/`predict` call changes
  through alias reassignment, alongside indirect variable references.
- **R model events (unfamiliar)**: `randomForest` hyperparameter change,
  `randomForest`→`ranger` replacement through an alias, and a `predict` call
  switch to `lm` through alias reassignment; `Bacon` hyperparameter change and
  `Bacon`→`Bchronology` replacement in the other unfamiliar project.
- **Indirect variable references**: an edited base window/offset/boolean lever
  whose derived variable feeds a formula or fit, a hyperparameter bound through
  a variable, and model aliases/reassignments. Targets name the directly edited
  source lever.
- **Deletions**: data-table row deletion (including two rows at once), data
  column deletion, and file deletion (result files, a Python helper, an R
  helper).
- **Supersession**: a legacy JSON result retained with unchanged numeric value
  is explicitly marked `superseded` through its `status` map.
- **Controls**: `format_only` (Python AST-preserving and R token-preserving
  comment/whitespace edits), `docs_only`, `no_change` (byte-identical snapshot)
  and `seed_or_rerun_only` (log-only change). Control rounds have
  `expected_events: []`.

Project- and format-level coverage is aggregate. Per-round labels, targets,
values and evidence are only in `expected/expected_events.json`.

---

## 2. Format stratification: supported vs unfamiliar

`format_scope` is event metadata in v0.0.17. It is **not** a new event type and
does not change any target identity key.

- **supported** — formats that v0.0.17 promises to parse for this corpus:
  CSV/TSV data and one-row results tables, JSON results (including nested
  metrics), Markdown result tables, structured `claims.json`/`questions.json`,
  protocol Markdown parameter bullets, flat YAML/TOML/JSON configuration and
  Python AST-level code changes.
- **unfamiliar** — formats/materials for which v0.0.17 does not promise a
  parser: YAML numeric results, XML numeric results, LaTeX result tables and R
  model/method changes. Expected labels still exist for these materials; an
  ideal reviewer can recognize them from the snapshots, so the unfamiliar track
  measures whether a system generalizes beyond its promised format range.

| format | scope | role in corpus |
| --- | --- | --- |
| `csv`, `tsv` | supported | data tables (`data/`, deletion events) and single-row results tables (`results/`, numeric lifecycle) |
| `json_nested` | supported | `results/*.json` numeric metrics and optional `status` supersession map |
| `markdown_table` | supported | single-row narrative mirror under `report/`; cross-file relations only |
| `claims_json` | supported | `report/claims.json` claims and their status/statement |
| `questions_json` | supported | `notes/questions.json` open questions and appended notes |
| `protocol_md` | supported | `protocol/*.md` parameter bullets |
| `config_yaml`, `config_toml`, `config_json` | supported | flat config levers under `config/` |
| `python` | supported | `src/*.py` model/method code, AST-level |
| `r` | unfamiliar | `analysis/*.R` model/method code |
| `yaml_results` | unfamiliar | `results/*.yaml` numeric results |
| `xml_results` | unfamiliar | `results/*.xml` numeric results |
| `latex_table` | unfamiliar | single-row narrative mirror under `report/`; cross-file relations only |

Composite formats are named `cross_format_<tokens>` where `<tokens>` are the
alphabetically sorted component tokens from `{csv, json, latex, markdown, tsv,
xml, yaml}`. Examples: `cross_format_csv_json`,
`cross_format_json_markdown`, `cross_format_json_markdown_tsv`,
`cross_format_latex_yaml`, `cross_format_latex_xml`. Every participant in a
composite relation must share the same format scope.

Projects are homogeneous: all supported-track projects contain only supported
format events and all unfamiliar-track projects only unfamiliar format events.
The `format_scope` counts are therefore also the project-track counts.

---

## 3. Files, hashes and integrity

```
evaluation/heldout_v017/
├── README.md                         this document
├── evaluate.py                       standard-library event scorer (v1.1.0)
├── taxonomy.json                     event types, target keys, families, formats/scopes
├── corpus/
│   └── manifest.json                 full per-round file snapshots (blind-safe)
├── expected/
│   └── expected_events.json          event-level expected labels (blind!)
├── corpus.sha256                     freeze manifest for the three corpus assets
├── package.sha256                    checksums for the whole package (generated last)
├── comparison_subset.json            label-bearing two-project Codex subset (blind!)
├── tools/
│   ├── build_corpus.py               deterministic corpus source (contains labels!)
│   └── validate_corpus.py            independent read-only consistency audit
```

Generated, non-frozen artifacts live under `build/heldout-v017/`:
`materialized/<project>/round_XX/...` (snapshots materialized from the manifest),
`build_summary.json` (aggregate counts/hashes only), and
`selftest/` (a synthetic evaluator self-test fixture that contains **no**
held-out labels). None of these is part of the corpus freeze or the package
hash.

### Frozen corpus hashes

`corpus.sha256` lists the three frozen corpus assets; its own SHA-256 is the
aggregate corpus fingerprint.

| file | SHA-256 |
| --- | --- |
| `corpus/manifest.json` | `f0387c225bf883a5a9a731a3b11fd72b43bce55b5e011bef88d5f0a63259cc65` |
| `expected/expected_events.json` | `a0d2901fc8d7d35a75dda3f24bca332320f7ea064494db836f80089f400977ab` |
| `taxonomy.json` | `26b75ca10269340fef5cafc5744ef1ff722488fcef317d0521e367bde69d4409` |
| `corpus.sha256` (fingerprint) | `759600925736fb3d98b28aecb25556775f28cd7218eafdac5284612c79e96d1d` |

`corpus.sha256` uses `<sha256>  <relative-path>` lines with paths relative to
this directory.

`package.sha256` (created after every package file was final) covers
`README.md`, `evaluate.py`, `taxonomy.json`, `corpus/manifest.json`,
`expected/expected_events.json`, `corpus.sha256`, `comparison_subset.json`,
`tools/build_corpus.py` and `tools/validate_corpus.py`. It excludes itself.
Its own hash is printed by `validate_corpus.py` and recorded in the freeze
delivery report; it is not embedded here because `package.sha256` covers this
README. `package.sha256` is an integrity aid, not part of the corpus freeze;
the authoritative held-out freeze is `corpus.sha256`.

`comparison_subset.json` SHA-256:
`957f56c89db0d843e4efbcf423838e866036778b53b6ed278cbc72274f10690d`.
It is covered by `package.sha256`, not by `corpus.sha256`.

### Verification

- `evaluate.py` verifies `corpus.sha256` automatically before scoring. It
  resolves the corpus root from the expected file location (parent of
  `expected/`, or the expected file's directory otherwise), verifies every
  listed file, and requires the expected file itself to be listed. On mismatch
  it exits with code **3** without scoring. `--no-verify-freeze` skips this
  check for diagnostics only. The report records the freeze fingerprint,
  expected/manifest/taxonomy/evaluator/comparison-subset hashes, and whether
  verification was performed.
- `tools/validate_corpus.py` is a read-only audit that imports nothing from the
  builder. It independently re-derives every snapshot-verifiable event family
  (numeric lifecycle, supersession, deletions, cross-file relations, byte
  restorations, claims, questions), audits declared method/model events against
  code and config diffs, checks control-round invariants, format/scope and
  coverage requirements, the comparison subset, and both hash files. Run it
  with:

  ```powershell
  python evaluation/heldout_v017/tools/validate_corpus.py
  ```

  At freeze time it reports `VALIDATION OK (4187 checks)`.

- The scorer's mechanics were exercised on a small **synthetic** fixture under
  `build/heldout-v017/selftest/` (108 assertions: strict/lenient matching,
  attribution, duplicates, controls, abstentions, out-of-scope predictions,
  format/scope attribution, comparisons, CLI modes and exit codes, freeze
  failure). That fixture contains no held-out labels. The frozen corpus itself
  is intended to be scored only after predictions are frozen.

---

## 4. Manifest format and materializing rounds

`corpus/manifest.json`:

```json
{
  "schema_version": "roundweft-heldout-corpus/1",
  "corpus_version": "heldout-v017-r1",
  "round_semantics": "full_snapshot_after_round",
  "format_track": {"supported": ["..."], "unfamiliar": ["..."]},
  "projects": [
    {
      "project": "<id>",
      "domain": "<domain>",
      "title": "...",
      "description": "...",
      "languages": ["en"],
      "format_track": "supported",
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
- **Deletion is absence.** A file in round `r-1` missing from round `r` has
  been deleted; a path appearing only in round `r` has been added.
- **Round 1 has no predecessor.** Expected events for round 1 are always `[]`.
- Project-relative paths use forward slashes. All files are small UTF-8 text
  files ending in LF with no CR. No file is binary; PDF/Word/Parquet materials
  are deliberately not included.
- Round numbers are consecutive from 1. Manifest project and round order match
  the expected file.

Materialize snapshots without touching the expected labels:

```python
import json
from pathlib import Path

corpus_dir = Path("evaluation/heldout_v017")
manifest = json.loads((corpus_dir / "corpus/manifest.json").read_text(encoding="utf-8"))
out_root = Path("work/heldout_v017")

for project in manifest["projects"]:
    for round_entry in project["rounds"]:
        target = out_root / project["project"] / f"round_{round_entry['round']:02d}"
        for rel_path, content in round_entry["files"].items():
            path = target / rel_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
```

A ready materialized copy is generated by the builder under
`build/heldout-v017/materialized/` when `--no-materialize` is not passed.

### Project layout conventions

These conventions are part of the target and format semantics; the scorer does
not infer file roles for matching.

| directory / file | role |
| --- | --- |
| `src/` | Python analysis/model code (`.py`) |
| `analysis/` | R analysis/model code (`.R`) |
| `protocol/` | protocol/spec documents (`*.md`, parameter bullets) |
| `config/` | configuration (`*.yaml`, `*.toml`, `*.json`), flat parameter keys |
| `data/` | tabular datasets (`*.csv`, `*.tsv`); first column is the stable row key |
| `results/` | numeric results (`*.json`, `*.yaml`, `*.xml`, `*.csv`, `*.tsv`) |
| `report/` | narrative reports/tables (`*.md`, `*.tex`) and `claims.json` |
| `notes/` | `questions.json` |
| `logs/` | run logs (non-research artifacts) |
| `README.md`, `docs/` | project documentation |

`results/` `.yaml` files are `yaml_results` (unfamiliar); `config/` `.yaml` files
are `config_yaml` (supported). The directory, not just the extension, decides
the format.

---

## 5. Event taxonomy

The machine-readable taxonomy (type descriptions, canonical target keys, type
families, formats and format scopes) is in `taxonomy.json`. It keeps the 18
determinate event types and identity keys of v0.0.16 and adds no new event
types. `no_change` is auxiliary; `indeterminate` is an abstention type;
`unknown` remains an abstention alias.

Expected file shape:

```json
{
  "corpus_version": "heldout-v017-r1",
  "taxonomy_version": "1.1",
  "projects": [
    {
      "project": "<id>",
      "domain": "<domain>",
      "format_track": "supported",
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
              "format": "json_nested",
              "format_scope": "supported",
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

`format` and `format_scope` are required metadata on every expected event and
must match the target path/type (and each other) under the contract below.
`evidence` and `tags` are audit metadata; they are not used for scoring.
`role` is `baseline`, `control` or `substantive`. Baseline and control rounds
always have `expected_events: []`; control rounds carry a `control_kind`.

### 5.1 Canonical target keys

A target is a JSON object. The scorer uses the keys listed for the event type
as **identity facets**; extra keys in a prediction target are ignored. Expected
targets contain exactly the identity keys.

| type | counts as | identity target keys | meaning |
| --- | --- | --- | --- |
| `numeric_added` | event | `path`, `field` | Numeric result field absent previously in an existing results file, numeric now. |
| `numeric_modified` | event | `path`, `field` | Numeric result field changes to a different numeric value not held earlier for that field. |
| `numeric_became_empty` | event | `path`, `field` | Numeric result field becomes empty (`null`, empty XML element, empty CSV/TSV cell or `""`). |
| `numeric_from_empty` | event | `path`, `field` | Empty result field becomes numeric. |
| `historical_result_restored` | event | `path`, `field` | Numeric result field returns to a numeric value the field held in an earlier round. |
| `row_deleted` | event | `path`, `row_key` | Row removed from a data CSV/TSV under `data/`; `row_key` is its first-column identifier value. |
| `column_deleted` | event | `path`, `column` | Column removed from a data CSV/TSV under `data/`. |
| `file_deleted` | event | `path` | File present in the previous snapshot is absent. |
| `method_changed` | event | `path`, `field` | Analysis method/spec lever changes. `field` is the directly edited code identifier, config parameter key or protocol parameter key. |
| `model_definition_changed` | event | `path`, `model` | Same primary estimator class, changed definition/hyperparameters in analysis code. `model` is the estimator class name. |
| `model_replaced` | event | `path`, `model` | Primary/promoted model role is replaced by another estimator class. `model` is the new effective class name. |
| `model_call_changed` | event | `path`, `call`, `model` | A fit or predict call switches to a model of another class while the primary model is unchanged. `call` is `fit` or `predict`; `model` is the class now invoked. |
| `cross_file_related` | event | `metric`, `paths` | Same metric and same numeric before/after values in at least two eligible files in one round. Additive to base numeric events. |
| `result_superseded` | event | `path`, `field` | A previously reported result is explicitly marked superseded. Target is the superseded result, not the superseding artifact. |
| `rollback_candidate` | event | `path` | Analysis code/config file restored byte-for-byte to an earlier round version. |
| `protocol_restored` | event | `path` | Protocol document under `protocol/` restored byte-for-byte to an earlier round version. |
| `conclusion_changed` | event | `path`, `claim` | Recorded claim changes status or substantive statement. `claim` is the claim identifier. |
| `question_persistent` | event | `question` | Open question stays open across consecutive rounds and receives a new unresolved note. |
| `no_change` | auxiliary | none | Predictor's explicit "no research event" assertion. Never expected; not scored. |
| `indeterminate` | abstention | none | Predictor cannot judge. Never expected; reported as an indeterminate ratio. |

`claim` identifiers come from `report/claims.json`; `question` identifiers
from `notes/questions.json`. `model` is an estimator class name, not a variable
name. `row_key` values are first-column values of data tables.

### 5.2 Labeling rules and precedence

These rules define how expected labels were assigned and are part of the
scoring contract. A predictor should emit all applicable atomic events.

1. **Numeric lifecycle scope.** Numeric lifecycle applies to numeric result
   files under `results/` that are present in both consecutive snapshots:
   - `json_nested` (`*.json`): the top-level `metrics` object contains numeric
     leaves or empty values (`null`/`""`); nested objects form dotted metric
     names. `field` is the dotted leaf path prefixed with `metrics.`, e.g.
     `metrics.cv_mae` or `metrics.holdout.r2`.
   - `yaml_results` (`*.yaml`/`*.yml`, unfamiliar): same `metrics` schema and
     dotted `field` convention; `null` is empty.
   - `xml_results` (`*.xml`, unfamiliar): `<results analysis="..."><metrics>`
     with nested elements; leaf text is numeric or empty; `field` is
     `metrics.` plus the dotted element path.
   - `csv`/`tsv` results tables (`*.csv`/`*.tsv`): a single-row metric table
     under `results/`; the first column is the run key, every other column is a
     numeric/empty metric and `field` is the column name. Column order is
     irrelevant; values are aligned by column name.
   - Field transitions, in precedence order: absent → numeric =
     `numeric_added`; empty → numeric = `numeric_from_empty`; numeric → empty =
     `numeric_became_empty`; numeric → different numeric that the field held in
     an earlier round = `historical_result_restored`; numeric → different
     numeric not held earlier = `numeric_modified`; unchanged = no event.
   - Newly created results files do not receive numeric lifecycle events (their
     values still count as "held" for later historical restoration). A deleted
     results file yields only `file_deleted`; fields in it are not labeled
     `numeric_became_empty`. Removing a field from an existing results file is
     outside the corpus contract and does not occur.
   - Data tables under `data/` do not receive numeric lifecycle events; only
     row/column deletion applies to them.

2. **Supersession.** JSON results may carry a top-level `status` mapping with
   the same nested shape as `metrics`; a status leaf value `"superseded"`
   explicitly marks the corresponding numeric result as superseded. When a
   status leaf becomes `"superseded"` while the numeric metric leaf exists,
   emit `result_superseded` with target `path` and the metric's numeric
   `field` (e.g. `metrics.rank_correlation`). The target is the superseded
   result, not a new artifact. Numeric lifecycle and supersession are
   independent: numeric fields are labeled by rule 1 even if also superseded.
   In this corpus the superseded value is unchanged; other `status` values and
   status removals are not events.

3. **Deletions.** A file present in the previous snapshot and absent now yields
   one `file_deleted`; a deleted file is not expanded into row/column/numeric
   events. For a data CSV/TSV under `data/` present in both snapshots, each
   removed first-column row key yields one `row_deleted`; each removed column
   yields one `column_deleted`. Row/column additions and reordering are not
   events. Data-table changes in this corpus are exactly row/column removals;
   value edits or row/column additions would be outside the contract. A file
   created in a round yields no event.

4. **Method/spec changes.** A substantive change to a method lever is
   `method_changed` with `field` equal to the **directly edited lever**:
   a Python/R identifier, a config parameter key, or a protocol parameter key.
   Protocol and config parameter changes are labeled even if code and results
   do not change in that round. Method changes are not suppressed when they
   also change numeric results; emit both. If a downstream alias, derived
   expression or formula propagates the change, the target remains the edited
   source lever, not the downstream consumer (e.g. editing a base window,
   offset or boolean switch that feeds a derived formula). Code changes that
   change a model constructor/hyperparameter or the primary model/call relation
   are model events (rule 5), not `method_changed`. A change to a feature/formula
   variable derived from an edited lever (with constructor text and
   hyperparameters unchanged) is `method_changed` on the edited lever, not
   `model_definition_changed`.

5. **Model events.** Model events are sourced from analysis code only
   (`src/*.py`, `analysis/*.R`); result metadata, config values and narrative
   text are not model-event sources. The primary model is the binding
   `primary_model`; aliases are resolved to the ultimate estimator object.
   - Same primary estimator class, changed constructor definition/hyperparameters
     (directly or through a directly bound hyperparameter variable used in the
     constructor args) → `model_definition_changed`; `model` is the class.
   - The primary role is replaced by another estimator class, including when
     the class of the ultimate primary object changes through an alias or
     reassignment → `model_replaced`; `model` is the new class.
   - A `fit`/`predict` call (Python `receiver.fit(...)`/`.predict(...)`,
     including `predict_proba`; R `predict(receiver, ...)`) switches to a model
     of another class while the primary model is unchanged, because the call
     receiver is reassigned to a non-primary estimator → `model_call_changed`;
     `call` is canonical `fit`/`predict` and `model` is the class now invoked.
   - Calls whose effective class changes only because they resolve through the
     primary object (primary-following calls) are explained by
     `model_replaced`; they are not additionally labeled `model_call_changed`.
     A model event and resulting numeric metric changes are both labeled.
   - A model event is not duplicated as `method_changed` on the same file.

6. **Full-file restoration.** If an analysis code/config file (`src/*.py`,
   `analysis/*.R`, `config/*.{yaml,yml,toml,json}`) is byte-identical to an
   earlier round's version and differs from the previous round, emit
   `rollback_candidate` for that path and suppress method/model events for that
   file in that round. If a `protocol/*.md` file is byte-identical to an
   earlier version, emit `protocol_restored` and suppress `method_changed` for
   that protocol path in that round. Result values returning to earlier values
   are labeled `historical_result_restored` independently. Documentation,
   claims/questions, reports, data, results and logs that happen to revert are
   not labeled. Byte identity is exact over the UTF-8 LF file text.

7. **Cross-file association.** Eligible participants are structured result
   files under `results/` (JSON/YAML/XML metrics and single-row CSV/TSV results)
   and narrative tables under `report/` that have exactly one data row
   (`markdown_table`, `latex_table`). Metric names are: dotted leaf path
   relative to the `metrics` container for JSON/YAML/XML; column name for
   CSV/TSV results; header label for tables (Markdown formatting stripped;
   LaTeX `\_`, `\&`, `\%` unescaped). A metric participates when its numeric
   value is present in both snapshots and differs, and the identical
   (metric, before, after) triple occurs in at least two eligible files in the
   same round, at least one of which is a structured result file. Emit one
   `cross_file_related` with `metric` and the sorted unique `paths`; this is
   additive to the base numeric event(s) for **all** structured participants.
   Narrative tables never receive numeric lifecycle events. A relation may
   involve three or more files (duplicate output); all participants are listed.
   CSV/TSV results are aligned by column name, so a column reorder with value
   changes still produces the named numeric events and can participate in a
   cross-format relation.

8. **Claims and questions.** `conclusion_changed` is emitted when a claim's
   `status` or `statement` changes in `report/claims.json`; target is
   `report/claims.json` and the `claim_id`. A status transition to `retracted`
   is a claim retraction; a statement-only change is also a
   `conclusion_changed`. `question_persistent` is emitted at round `r` when a
   question was `open` in round `r-1`, is still `open` in round `r`, and round
   `r` adds a new note (notes are append-only) that leaves it unresolved. A
   newly opened question, a question resolved/dropped in the same round, or an
   open question with no new note is not persistent. Each question yields at
   most one persistence checkpoint in this corpus.

9. **Controls.** Baseline and control rounds must produce no determinate event.
   `format_only` changes only Python/R code comments and whitespace while
   preserving the Python AST / R token stream; `docs_only` changes only
   `README.md` and `docs/`; `no_change` is a byte-identical snapshot;
   `seed_or_rerun_only` changes only `logs/` (a re-run log while research
   artifacts are untouched). Control rounds have `expected_events: []`.

10. **No event for harmless additions.** New files, new rows/columns, reordered
    rows/columns without deletion, documentation edits, log edits, metadata
    strings in results/config and unchanged values are not events (except as
    controls or as part of a paired restoration/parameter change).

11. **`no_change` and `indeterminate` are never expected labels.** Control
    rounds explicitly carry `expected_events: []`. Predictions may use
    `no_change` or abstention markers; see the scoring policy below.

---

## 6. Prediction format

A predictions file is a JSON object with a top-level `events` array:

```json
{
  "events": [
    {
      "project": "some_project",
      "round": 3,
      "type": "numeric_modified",
      "target": {"path": "results/example.json", "field": "metrics.metric_a"},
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
  are ignored for matching.
- `source` (optional): any JSON value; ignored for matching.
- `format` / `format_scope` are **not** prediction fields for matching. If a
  predictor includes them as extra metadata they are ignored; breakdown
  attribution is defined in §7.7.
- `indeterminate` (optional boolean) and `status` (optional string):
  abstention markers; see §7.4.

A file's label defaults to its filename stem; duplicate stems get `-2`, `-3`,
... suffixes. Use `--labels A B C` to set explicit unique labels.

### 6.1 Entry classification (precedence)

1. **Indeterminate/abstention** if any of: `type` is `indeterminate` or
   `unknown`; `indeterminate` is `true`; `status` (case-insensitive) is one of
   `indeterminate`, `unknown`, `abstain`, `abstention`. This takes precedence
   over `type: "no_change"`.
2. **Auxiliary `no_change`** if `type` is `no_change` and no abstention marker
   was present.
3. **Determinate event** otherwise. Determinate entries require a non-empty
   target and enter precision/recall. An unknown type without an abstention
   marker is determinate and produces a warning.

### 6.2 Validation and scope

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

## 7. Scoring protocol

`evaluate.py` is standard-library only and implements one exact event-matching
pass per requested target mode. Results are computed independently for
`strict` and `lenient` modes when `--mode both` (the default). Primary metric
definitions are unchanged from v0.0.16.

### 7.1 Event matching and primary metrics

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
| `accuracy` | **equal to `precision`**: `matched / predicted` |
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
`precision` and always has the same value.

### 7.2 Strict vs lenient target matching

The mode affects **target matching only**. Type matching is always exact
(lowercased) equality. Identity facets compared are the keys in the expected
event's target; extra keys in a prediction target are ignored. `format` and
`format_scope` are never matching facets.

| facet | strict | lenient (additional tolerance) |
| --- | --- | --- |
| general strings | trim; case-sensitive | plus case-insensitive comparison |
| `path` | backslashes → `/`, strip leading `./`, collapse repeated `/`; exact | plus casefold; one path may be a `/`-boundary suffix of the other (e.g. `m.json` vs `results/m.json`) |
| `field` | exact after trim | plus casefold; one may be a `.`-boundary suffix of the other (e.g. `a` vs `metrics.a`, `score` vs `metrics.score`) |
| `paths` | set equality after strict path normalization (order-insensitive) | plus casefold/suffix matching; predicted list must contain at least two paths, and every expected path must match some predicted path; extra predicted paths are allowed |
| `call` | exact (canonical values `fit`, `predict`) | plus `predict_proba`/`predict_log_proba`/`predictions` → `predict`, `fit_transform`/`train` → `fit` |
| `model` | exact class name | plus casefold and removal of a module prefix up to the last `.` (e.g. `syn.models.ToyModel` vs `ToyModel`) |
| `column` | exact | plus casefold and whitespace/hyphen → `_` normalization |
| `row_key` | exact string (numbers canonicalized to strings) | plus casefold |
| `metric`, `question`, `claim` | exact after trim | plus casefold |

Numbers in scalar facets are canonicalized (`3.0` → `"3"`). Type names are
lowercased/trimmed in both modes. Strict mode is the conservative headline
reading; lenient mode is diagnostic.

### 7.3 Error attribution

Attribution is a **diagnostic** and never changes precision/recall. It uses the
same per-bucket partition as scoring and is computed independently per mode.
After exact matching, unmatched predictions and unmatched expected events in the
same `(project, round)` bucket may be paired in the following priority order
(only if both are still unpaired):

1. **`type_error`** — a prediction's target fully matches an expected event
   under the current mode, but the type differs.
2. **`target_error`** — a prediction has the same type as an expected event,
   but its target does not fully match (same-round fuzzy pairing).
3. **`type_and_target_error`** — different types, at least one shared facet,
   and the two types belong to a common family in the type mapping.
4. **`type_and_target_error`** — different types, at least one shared facet,
   with unrelated types (lower-priority catch-all).

Pairing is greedy and deterministic: within a priority, candidates are sorted by
higher target-facet overlap, then earlier expected event, then earlier
prediction. Each prediction/expected event can be paired at most once. There is
no cross-round pairing. Target overlap is the number of expected identity
facets whose values match under the current mode (for `paths`, a non-empty
intersection/match). `format`/`format_scope` do not enter attribution.

**Type mapping** (used only for step 3 and diagnostics):

| family | members |
| --- | --- |
| `numeric_result` | `numeric_added`, `numeric_modified`, `numeric_became_empty`, `numeric_from_empty`, `historical_result_restored` |
| `data_deletion` | `row_deleted`, `column_deleted`, `file_deleted` |
| `model_change` | `model_definition_changed`, `model_call_changed`, `model_replaced` |
| `specification_change` | `method_changed`, `protocol_restored`, `rollback_candidate` |
| `result_status` | `result_superseded`, `historical_result_restored`, `conclusion_changed` |
| `narrative_status` | `conclusion_changed`, `question_persistent` |
| `cross_file` | `cross_file_related` |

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
  a prediction, with `paired_prediction_event` and `paired_prediction_type`; or
- `miss_reason = "omitted"` if unpaired.

Aggregated counts in `attribution`:

- `false_positives_by_attribution`: partitions **all** determinate false
  positives into `type_error`, `target_error`, `type_and_target_error` and
  `false_positive` (unpaired). Sum equals `predicted - matched`.
- `false_positive_reasons`: partitions unpaired false positives into the five
  reasons above. Sum equals `false_positives_by_attribution.false_positive`.
- `miss_reasons`: partitions missed expected events into `type_error`,
  `target_error`, `type_and_target_error` and `omitted`. Sum equals
  `expected - matched`.

Attribution is heuristic; only exact type+target matches earn TP. FP and missed
records carry `format` and `format_scope` (expected labels for missed records;
inferred labels for false positives, §7.7).

### 7.4 Indeterminate / abstention

Abstention markers are defined in §6.1. Abstaining entries:

- are **excluded** from `predicted`, precision/accuracy, recall and F1;
- do **not** count as false positives, including in control rounds;
- can never cover an expected event, so an expected event left uncovered is
  still a miss (usually `omitted`);
- are counted in `entry_counts.total` and `indeterminate.count`.

`indeterminate.ratio` is `indeterminate.count / total prediction entries`,
where the denominator includes **all** validated entries in the file:
determinate + `no_change` + abstentions, including out-of-scope entries. The
same denominator definition applies to `indeterminate.by_project` and
`indeterminate.by_round`. `indeterminate.entries` lists each abstaining entry.
A ratio of `null` means the prediction file has zero entries.

### 7.5 `no_change` and control rounds

- `no_change` is a round-level auxiliary assertion; it is never an expected
  label. Baseline and control rounds have `expected_events: []`.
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
- Emitting nothing can achieve control cleanliness but not recall; emitting
  `no_change` on controls neither helps nor hurts primary precision/recall.
  Both summaries are reported so the behaviour is visible.

### 7.6 Breakdowns

Each mode result includes:

- `metrics`: primary metrics for the whole corpus.
- `attribution`: error attribution (§7.3).
- `by_type`: per event type with expected support or predicted entries;
  taxonomy order, then unknown predicted types.
- `by_project`: expected project order, then out-of-scope projects; counts and
  metrics use the same definitions over all buckets for that project.
- `by_domain`: expected domain order, then extras such as `unknown` for
  out-of-scope projects. Rows appear when expected or predicted counts are
  nonzero.
- `by_format`: direct and composite event formats in taxonomy order, then any
  extra inferred format labels. Only rows with nonzero expected or predicted
  counts appear.
- `by_format_scope`: `supported`, `unfamiliar`, then `unknown` only if needed;
  rows with nonzero expected or predicted counts appear. Both `supported` and
  `unfamiliar` rows are present for this corpus.
- `by_round`: every bucket in expected order, then out-of-scope buckets sorted
  by `(project, round)`; each row has `project`, `round`, `role`
  (`baseline`/`control`/`substantive`/`out_of_scope`), `control_kind`, and the
  full metric fields.
- `missed` and `false_positives`: complete lists; each missed item has
  `format`/`format_scope`; each false-positive item has inferred
  `format`/`format_scope`. The readable summary prints at most `--max-list`
  items per list (default 30; `0` = unlimited) and points to the JSON for the
  rest.

Every breakdown row has the full metric block: `expected`, `predicted`,
`matched`, `precision`, `accuracy`, `recall`, `f1`, `false_positives`,
`missed`. Sums across `by_format_scope`, `by_format`, `by_domain` and
`by_project` partition the global `expected`, `predicted` and `matched` totals
(each determinate prediction is attributed to exactly one bucket in each
breakdown). The scorer asserts these partitions internally.

### 7.7 Format and scope attribution for predictions

Expected events carry `format` and `format_scope`. Predictions do not carry
matching facets for these, so breakdown attribution is defined as follows:

- **Matched predictions (TPs)** inherit the matched expected event's `format`
  and `format_scope`.
- **Unmatched predictions (FPs)** are inferred deterministically:
  1. `question_persistent` → `questions_json` (supported).
  2. `conclusion_changed` → `claims_json` (supported).
  3. `cross_file_related` with target `paths` → composite format from the
     path formats, with component tokens sorted alphabetically; it must be a
     declared composite label, otherwise format is `unknown`.
  4. Otherwise, if target has `path`: infer from the v0.0.17 layout (`results/`
     extension, `data/` extension, `report/` table, `protocol/*.md`,
     `config/` extension, `*.py` → `python`, `*.R` → `r`; `report/claims.json`
     and `notes/questions.json` special-cased). If none matches → `unknown`.
  5. Format scope is the format's declared scope when the format is known;
     otherwise the project track (`supported`/`unfamiliar` for expected
     projects); otherwise `unknown`.
- `by_format_scope` therefore answers "how well does the system do on
  supported-format vs unfamiliar-format material?" with TPs assigned by the
  expected event's scope and FPs assigned by the inferred scope. A
  supported-project false positive that targets an unfamiliar-format path is
  attributed to the `unfamiliar` scope; a false positive with an unrecognisable
  target and an out-of-scope project can land in `unknown`.
- `by_domain` uses expected project domains; out-of-scope projects contribute
  to the `unknown` domain row.
- The same partition is used for `by_project`, `by_type`, `by_format`,
  `by_format_scope`, `by_domain`; only TPs inherit expected labels, all other
  predictions use the inference rules. Attribution pairings (§7.3) do not
  change breakdown attribution.

### 7.8 Comparing multiple predictions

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
  - `by_type_f1`: per-type F1 for each label;
  - `by_format_scope_f1`: per-scope F1 for each label (v0.0.17 addition).

The readable summary begins with side-by-side comparison tables and deltas, then
prints per-label details. Per-round rows with no false positives/misses and a
substantive role are omitted from the summary; the full `by_round` table is in
JSON.

---

## 8. CLI reference

Run from the repository root (or anywhere; defaults resolve relative to the
script):

```powershell
python evaluation/heldout_v017/evaluate.py `
  --predictions runs/A.json runs/B.json runs/C.json `
  --labels A B C `
  --json-out runs/heldout_v017_report.json `
  --summary-out runs/heldout_v017_summary.txt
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
- `--json-out` writes the full JSON report; if omitted, the JSON report is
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
python evaluation/heldout_v017/evaluate.py `
  --predictions runs/system.json `
  --json-out runs/report.json --summary-out runs/summary.txt

# compare two versions with scope-stratified comparison
python evaluation/heldout_v017/evaluate.py `
  --predictions runs/v1.json runs/v2.json --labels v1 v2 `
  --mode both --json-out runs/compare.json

# strict-only diagnostics; JSON only on stdout
python evaluation/heldout_v017/evaluate.py `
  --predictions runs/system.json --mode strict --quiet > runs/strict.json

# audit the frozen corpus without scoring
python evaluation/heldout_v017/tools/validate_corpus.py
```

### Report structure (JSON)

Top level:

- `schema_version` (`roundweft-heldout-report/2`), `evaluator` (`name`,
  `version`, `sha256`);
- `inputs`: expected file/hash, corpus version, taxonomy version, corpus freeze
  info (file, fingerprint, verified/skipped, per-file hash list), manifest and
  taxonomy file/hash, comparison-subset file/hash when present, evaluator
  file/hash;
- `modes`: list of evaluated modes;
- `scoring`: short definitions of matching, precision/accuracy, recall, F1,
  abstention denominators, format attribution and breakdown partitions;
- `predictions`: map label → prediction result;
- `comparison`: multi-prediction comparison (§7.8).

Each prediction result contains `label`, `file`, `sha256`, `warnings`,
`entry_counts` (`total`, `determinate`, `indeterminate`, `no_change`), `scope`
(out-of-scope entry/bucket counts), `round_diagnostics`, `indeterminate`,
`no_change`, and one `strict`/`lenient` object per requested mode. Each mode
object has `target_mode`, `metrics`, `attribution`, `by_type`, `by_project`,
`by_domain`, `by_format`, `by_format_scope`, `by_round`, `missed`,
`false_positives`.

`inputs.corpus_freeze.verified` is `true` only after every file listed in
`corpus.sha256` was verified and the expected file itself was listed. The
`freeze_sha256` value is the SHA-256 of `corpus.sha256` (the aggregate
fingerprint). Keep the report's `inputs` block with any published score so the
exact frozen label set, evaluator version and format attribution rule are
traceable.

---

## 9. Direct-Codex comparison subset

`comparison_subset.json` is a **label-bearing** two-project slice for an
optional direct-Codex baseline on the same tasks, using the same prediction
format and scorer:

- Projects: `mat_battery_screening` (supported track, 8 rounds, 27 events) and
  `lingo_diachronic_drift` (unfamiliar track, 7 rounds, 14 events).
- Totals: **2 projects, 15 rounds, 41 frozen facts** (27 supported, 14
  unfamiliar).
- Each fact lists `event_id`, `project`, `round`, `type`, `target`, `format`
  and `format_scope`. Evidence/tags are omitted. Project metadata and the
  selection rationale are included; the subset is deterministic (one supported,
  one unfamiliar project; all their rounds).
- Path: `comparison_subset.json`; SHA-256:
  `957f56c89db0d843e4efbcf423838e866036778b53b6ed278cbc72274f10690d`.
- It is covered by `package.sha256`, not by `corpus.sha256`; it records the
  corpus freeze fingerprint and expected-file hash so it is traceable to the
  frozen corpus.

**Blind restriction:** the subset is label-bearing and off-limits while
implementing or tuning a predictor, exactly like
`expected/expected_events.json`. It is intended to be opened only after the
direct-Codex run and the Roundweft v0.0.17 run have both produced frozen
predictions for those two projects, so the same facts can be scored for both
systems. Report both strict and lenient primary metrics and the
supported/unfamiliar `by_format_scope` breakdowns; do not tune extraction rules
on the subset.

---

## 10. Freeze discipline

1. **Do not tune extraction rules on this corpus.** It is a held-out one-shot
   test, not a development set. Aggregate coverage in this README is for
   reporting; it is not a license to iterate against expected events.
2. **Blind prediction first.** Treat `expected/expected_events.json`,
   `tools/build_corpus.py`, `comparison_subset.json` and anything under
   `build/heldout-v017/` that derives from expected labels as off-limits until
   predictions are frozen. The manifest, taxonomy, this README and
   `evaluate.py` are the safe authoring contract. Do not inspect the scorer's
   missed/false-positive lists and then change the predictor on this same
   corpus.
3. **One prediction run per system.** Produce predictions from the v0.0.17
   implementation after it is frozen; evaluate that prediction. Report both
   strict and lenient results with the generated report JSON. If multiple
   versions are compared, decide the versions and prediction files before
   looking at any expected event.
4. **Do not edit frozen assets.** `corpus/manifest.json`,
   `expected/expected_events.json` and `taxonomy.json` are frozen under
   `corpus.sha256`. Any edit breaks verification. The evaluator refuses to score
   when the freeze is mismatched (exit 3). `README.md`, `evaluate.py`,
   `comparison_subset.json` and the tools are covered by `package.sha256`.
5. **Changes require a new corpus version.** If extraction rules or scoring
   semantics change after seeing this corpus, freeze a **new** revision (for
   example `heldout-v017-r2`) with new hashes and new labels; do not silently
   mutate `heldout-v017-r1`. Keep the old revision for comparison. If scorer
   semantics change, bump `EVALUATOR_VERSION` and re-freeze the package; do not
   alter metric definitions to improve a score on the existing corpus.
6. **`--no-verify-freeze` is diagnostic only.** Official reports should verify
   the freeze and retain the `inputs` block. Package integrity should be checked
   against `package.sha256` and ideally an externally recorded hash.
7. **Do not mix revisions.** v0.0.16 labels/metrics and v0.0.17 labels/metrics
   are separate frozen assets with different domains, formats and event
   coverage. Compare aggregate scores only with both `inputs` blocks attached.
8. **Rebuild and re-freeze only when authoring a new revision.** The builder is
   deterministic (`tools/build_corpus.py`); `corpus.sha256` is written from the
   three corpus assets and `package.sha256` last. Changing any package file
   after the final build invalidates `package.sha256` and requires a rebuild and
   re-validation.

`corpus.sha256` protects the labels and corpus from accidental drift. It is not
a cryptographic commitment against an adversary who can rewrite the README,
package hash and all deliverables; the primary control is procedural: freeze
predictions before opening labels.

---

## 11. Relationship to v0.0.16 and known limitations

### 11.1 v0.0.16 historical benchmark retained

`evaluation/heldout_v016/` is untouched and remains frozen as `heldout-v016-r1`
with its own README, scorer, labels and hashes. It is a historical benchmark
only; v0.0.17 does not modify it, re-label it or copy its projects, materials,
values or text. The v0.0.17 corpus adds new domains, new file layouts, nested
JSON/YAML/XML metrics, single-row CSV/TSV results, Markdown/LaTeX mirrors,
structured claims/questions, protocol/config restoration and format-scope
stratification.

At the **primary metric level** the two scorers are comparable: same 18 event
types and identity keys, same precision/accuracy/recall/F1 formulas, same
strict/lenient target semantics (plus the same facet tolerances), same
attribution families and reasons, same indeterminate/no_change policy and same
multi-prediction comparison. v0.0.17 adds `format`/`format_scope` metadata,
extra breakdowns (`by_format_scope`, `by_format`, `by_domain`), per-record
format/scope fields and `by_format_scope_f1` in comparisons; report schema is
`roundweft-heldout-report/2` and evaluator version is `1.1.0`. Do not compare
v0.0.17 per-format breakdowns with v0.0.16 (which did not label formats).

### 11.2 Known limitations

- Synthetic and small by design: 6 projects, 44 rounds, 107 events. It targets
  event-level extraction quality, not statistical validity, realism of
  numerical results or UI behaviour.
- Expected labels follow the conventions and precedence rules in this README.
  Target naming (`field` = dotted JSON/YAML/XML metric path or CSV/TSV column
  or directly edited lever/key; `model` = estimator class; `paths` = sorted
  eligible files; composite format labels; additive `cross_file_related`;
  primary-following calls explained by `model_replaced`) is part of the
  contract. A predictor using different target conventions will be scored as a
  target error.
- The cross-file participant set is restricted to structured results under
  `results/` and single-data-row narrative tables under `report/`. Multi-row
  narrative tables and data tables under `data/` do not participate. A
  multi-row table in a future revision would need an explicit rule extension.
- Narrative table events exist only as components of composite cross-format
  labels; there are no standalone `markdown_table`/`latex_table` expected
  events. Format breakdown rows therefore reflect direct event formats plus
  composite labels.
- Model semantics rely on the corpus convention that the primary role is the
  binding `primary_model` and that alias chains resolve to estimator objects.
  Call changes are identified by receiver aliases and canonical `fit`/`predict`;
  a receiver that resolves through the primary object during a replacement is
  explained by `model_replaced`. A predictor using a different primary-model or
  call-relation convention will disagree with the labels.
- `format_scope` attribution for unmatched predictions is a deterministic
  heuristic based on the target path/type and project track (§7.7). It is not a
  claim about which parser a system actually used; it only partitions predicted
  entries for diagnostics. TPs always inherit the expected event's true labels.
- Target matching is intentionally literal. Strict/lenient modes tolerate path,
  field, call, module-prefix, row-key/claim/question case and column variants,
  but do not infer synonyms for model or method names.
- Error attribution is heuristic and deterministic (§7.3); only exact
  type+target matches are TP. Breakdowns are computed from the same partition;
  attribution pairings are diagnostic and do not change metrics.
- YAML/XML/R/LaTeX are `unfamiliar` by design: v0.0.17 does not promise parsing
  for them. Expected labels exist so the corpus can measure format-scope
  generalization; a system that abstains on those materials will lose recall on
  the unfamiliar track and may show indeterminate entries.
- The corpus contains no binary formats (PDF/Word/Parquet); all snapshots are
  small UTF-8 text. No real experimental or participant data are present.
- The evaluator self-test uses a synthetic fixture and does not prove
  correctness on every possible prediction file; the independent validator
  checks snapshot-derived labels and structure, not whether the synthetic
  statistics would arise from a real analysis.

---

## 12. Provenance and regeneration

- Authored 2027-01-01 for v0.0.17 from task-44 requirements and the public
  v0.0.16 README/evaluator scoring contract. The author did not read Roundweft
  implementation, tests, design documents or rules; did not read
  `evaluation/heldout_v016/expected/`, `evaluation/heldout_v016/tools/`,
  `evaluation/heldout_predict_v016.py` or any score report; and did not run
  Roundweft.
- Corpus version: `heldout-v017-r1`; taxonomy version: `1.1`; evaluator:
  `heldout-eval/1.1.0`; report schema: `roundweft-heldout-report/2`.
- `tools/build_corpus.py` deterministically regenerates the manifest, expected
  labels, taxonomy, `corpus.sha256`, `comparison_subset.json` and
  `package.sha256`, and writes materialized snapshots plus an aggregate-only
  `build_summary.json` under `build/heldout-v017/`. It embeds the expected
  content and must be treated as label-bearing.
- `tools/validate_corpus.py` is an independent read-only audit and contains no
  prediction oracle. At freeze time it reports `VALIDATION OK (4187 checks)`.
- Build and validation commands:

  ```powershell
  python evaluation/heldout_v017/tools/build_corpus.py
  python evaluation/heldout_v017/tools/validate_corpus.py
  ```

- The evaluator self-test fixture lives under `build/heldout-v017/selftest/`
  (synthetic, not held-out labels):

  ```powershell
  python build/heldout-v017/selftest/selftest.py
  ```
