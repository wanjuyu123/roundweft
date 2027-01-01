# Held-out v0.0.16: independent research-event evaluation

**Status: one-shot evaluation completed on 2027-01-01.** The held-out corpus
`heldout-v016-r1` was built by a separate agent from the v0.0.15 review
requirements only. It was frozen before the v0.0.16 implementation was finished,
and the expected labels were not opened until the predictions had been frozen
and the scorer had run. Expected labels are included with the corpus for
reproducibility; the raw scoring output lives in the local workspace and its
summary is reproduced here. See **Reuse discipline** below.

## 1. Why this evaluation exists

The v0.0.14 study and v0.0.15 recheck showed that Basic completes on real research
repositories, but it did not measure event-level accuracy against known labels.
The review asked for a genuinely independent generalization check: materials
not used to design Roundweft's rules, with event-level precision, recall, error
attribution, abstention/indeterminate rate, and coverage of indirect variable
references, result invalidation, model replacement, repeated multi-file output,
and protocol restoration.

The corpus and scorer are in
[`evaluation/heldout_v016/`](../evaluation/heldout_v016/README.md). The corpus
author did not read Roundweft's history rules or tests, and the adapter author
did not read `expected/expected_events.json`, `tools/build_corpus.py`, the
scorer's reports, or the scratch diagnostics. The adapter did read the
corpus README, which documents the input conventions and the event-labeling
contract.

## 2. Corpus

| Item | Value |
|---|---:|
| Projects / domains | 5 / economics, machine learning, bioinformatics, psychology, social science |
| Rounds | 34 (5 baseline, 5 control, 24 substantive) |
| Expected events | 81 |
| Event types with expected events | 18 |
| Control kinds | format-only (1), docs-only (2), no-change (1), seed/re-run-only (1) |
| Corpus fingerprint (`corpus.sha256`) | `ecd824d58584fb1a92705da8f93b3e53614cc98611c25b8d366ef1e0b75c7913` |
| Manifest SHA-256 | `ff833d1921c3742899a6b2c9c747c7d2bac6e253097e7ff50fcde867621b8113` |
| Evaluator | `evaluate.py` 1.0.0, SHA-256 `7a556a81d48bbd7433760d2ce5c79bf18a97e8343a3e0e5c972b66cb925bd479` |

The synthetic projects use a different artifact layout from the CSV/XLSX/DTA
tables Roundweft v0.0.15 parses: machine-readable results are flat
`results/*.json` objects, report tables are Markdown, claims/questions are JSON
files, and protocol parameters live in `protocol/*.md`. Python code exercises
model aliases, replacement and fit/predict call changes; one project uses R
analysis code. This layout is part of the corpus contract, not a copy of
Roundweft's public examples.

The corpus README defines the event taxonomy, canonical target keys, matching
rules (strict and lenient), error attribution, and indeterminate-ratio
denominator.

## 3. Two prediction modes

Both modes used only the frozen input manifest and the corpus README/taxonomy
contract. Neither read the expected labels before scoring.

- **core** — the v0.0.16 Roundweft research-history extractor: CSV/TSV/XLSX/DTA
  table lifecycle, row/column/file deletions, byte-level code and protocol
  restoration candidates, method/specification signals, and Python AST model
  events (`roundweft.round_history`, `roundweft.model_tracking`,
  `roundweft.python_static`). The adapter maps those outputs to the corpus
  taxonomy and filters per the README (for example, numeric lifecycle is only
  taken from `results/`; data CSV numeric changes are not promoted to result
  numeric events). It does not add format handlers for JSON results, Markdown
  report tables, JSON claims/questions, or protocol parameters.
- **extended** — core plus generic handlers written from the README event
  contract for those additional artifact formats and for direct literal lever
  changes in Python/R code. It is an evaluation bridge, not part of the
  released v0.0.16 core. It was written after the corpus README was available,
  so its score is a contract-following upper bound, not evidence that core
  Roundweft generalizes by itself.

The adapter is [`evaluation/heldout_predict_v016.py`](../evaluation/heldout_predict_v016.py)
with self-tests in [`tests/test_heldout_predict.py`](../tests/test_heldout_predict.py).

## 4. Prediction hashes (frozen before scoring)

| File | Events | SHA-256 |
|---|---:|---|
| `roundweft-core.json` | 18 | `c4708707991f78fc78ed10458eb404a7347ca4fd8b6684059e4e550945b1ac9b` |
| `roundweft-extended.json` | 81 | `46ab37aef3cff7b6eae9a53e2e4792987b50957f8856c5e90f2ab0bd74eb8e3c` |

The predictions were generated at `2027-01-01T15:41+08:00` and did not change
after scoring. The scorer verified the corpus freeze before scoring (`VERIFIED`,
fingerprint `ecd824...7913`).

## 5. Results

Scores are identical under strict and lenient target matching. `accuracy` is the
scorer's event-level `matched / predicted` and equals precision.

| Mode | Expected | Predicted | Matched | Precision / Accuracy | Recall | F1 | Control false positives | Indeterminate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| core | 81 | 18 | 18 | 1.0000 | 0.2222 | 0.3636 | 0/5 control rounds | 0/18 (0%) |
| extended | 81 | 81 | 81 | 1.0000 | 1.0000 | 1.0000 | 0/5 control rounds | 0/81 (0%) |

Core precision is 1.0: every determinate event it emitted matched an expected
event. Core recall is 0.2222: it found 18 of 81 expected events. All 63 misses
were `omitted`; there were no type errors, target errors, or false positives.

### 5.1 Core by event type

| Type | Expected | Predicted | Matched | Recall | F1 |
|---|---:|---:|---:|---:|---:|
| `numeric_added` | 2 | 0 | 0 | 0.000 | 0.000 |
| `numeric_modified` | 36 | 0 | 0 | 0.000 | 0.000 |
| `numeric_became_empty` | 3 | 0 | 0 | 0.000 | 0.000 |
| `numeric_from_empty` | 3 | 0 | 0 | 0.000 | 0.000 |
| `historical_result_restored` | 3 | 0 | 0 | 0.000 | 0.000 |
| `row_deleted` | 8 | 6 | 6 | 0.750 | 0.857 |
| `column_deleted` | 2 | 2 | 2 | 1.000 | 1.000 |
| `file_deleted` | 3 | 3 | 3 | 1.000 | 1.000 |
| `method_changed` | 6 | 1 | 1 | 0.167 | 0.286 |
| `model_definition_changed` | 1 | 1 | 1 | 1.000 | 1.000 |
| `model_replaced` | 1 | 1 | 1 | 1.000 | 1.000 |
| `model_call_changed` | 2 | 2 | 2 | 1.000 | 1.000 |
| `cross_file_related` | 2 | 0 | 0 | 0.000 | 0.000 |
| `result_superseded` | 1 | 0 | 0 | 0.000 | 0.000 |
| `rollback_candidate` | 1 | 1 | 1 | 1.000 | 1.000 |
| `protocol_restored` | 1 | 1 | 1 | 1.000 | 1.000 |
| `conclusion_changed` | 3 | 0 | 0 | 0.000 | 0.000 |
| `question_persistent` | 3 | 0 | 0 | 0.000 | 0.000 |

### 5.2 Core by project

| Project | Expected | Predicted | Matched | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| `econ_labor_reform` | 19 | 4 | 4 | 1.000 | 0.211 | 0.348 |
| `ml_credit_risk` | 28 | 7 | 7 | 1.000 | 0.250 | 0.400 |
| `bio_pathway_response` | 13 | 5 | 5 | 1.000 | 0.385 | 0.556 |
| `psych_sleep_memory` | 11 | 1 | 1 | 1.000 | 0.091 | 0.167 |
| `soc_online_deliberation` | 10 | 1 | 1 | 1.000 | 0.100 | 0.182 |

Extended matched every expected event in every project (19/19, 28/28, 13/13,
11/11, 10/10), with zero false positives.

### 5.3 Required mechanisms

The review named five mechanisms to exercise. The table separates what core
v0.0.16 detected from what the contract-aware extended adapter added.

| Mechanism in the held-out corpus | Core | Extended |
|---|---|---|
| Indirect variable references (`alpha` → `z_crit`, `controls`, `adjust_for_pre`, model aliases) | 1 direct lever (`controls`), 0 indirect levers | all method and model events |
| Result invalidation and restoration (JSON numeric lifecycle, empty → numeric, earlier-value return) | 0/47 numeric lifecycle events | all |
| Model definition, replacement and call changes | 4/4 | 4/4 |
| Multi-file same-metric, same-before/after output | 0/2 (corpus pairs JSON with Markdown tables) | 2/2 |
| Protocol/spec parameter change and byte-level restoration | 1/1 restoration; 0 protocol parameter changes | all |

The core row is the generalization result for the released extractor. The
extended column shows where format handling, not the event model, is the
remaining gap.

## 6. What the result means

**Core v0.0.16 generalizes well on the event types it already supports, and
poorly on formats it does not parse.** The core-only run is the relevant measure
of the released extractor:

- **Strong:** column and file deletion (2/2, 3/3), model definition replacement
  and call changes (4/4 across the three model types), byte-level code rollback
  (1/1), protocol restoration (1/1), and row deletion (6/8). All of these were
  found with 100% precision.
- **Partial:** only 1 of 6 `method_changed` events was found by core. The one hit
  is the direct `controls` list edit in the economics project; changes to
  `alpha`, `use_trend`, `formula`, `adjust_for_pre`, and a protocol parameter
  were not mapped by core. Some are indirect/derived levers; some are simply
  in formats core does not parse as method/specification changes.
- **Absent:** zero core recall for all numeric lifecycle events, historical
  result restoration, cross-file related results, result supersession, claims,
  and question persistence. These expected events live in `results/*.json`,
  `report/*.md`, `report/claims.json`, and `notes/questions.json`. v0.0.16 core
  parses CSV/TSV/TAB/XLSX/XLSM/DTA tables and plain-text notes, not JSON result
  objects or structured claim/question files; its cross-file linker sees table
  `table_changes`, not Markdown report tables. The zero is a format/scope gap
  rather than a misclassification: core emitted no false positives in those
  categories.
- **Controls:** both modes produced zero determinate predictions on all five
  control rounds and all baseline rounds.

The extended run's 81/81 shows that the corpus labels are internally consistent
and that the README event contract is implementable with general handlers. It
does **not** show that core v0.0.16 has those handlers. The extended adapter
used the README's documented conventions and is not part of the core package;
read its 1.0 score as an upper bound for this corpus, not as the headline
generalization result.

This is consistent with the v0.0.14 study and v0.0.15 recheck: Roundweft is
mechanical and precise inside its declared table/code/text formats, and the
next generalization step is to support more common research artifact formats
(JSON results, Markdown report tables, structured claims/questions, protocol
parameter files) inside core rather than only in an evaluation adapter.

## 7. Limitations

- **Synthetic and developer-authored.** Five small projects, 34 rounds and 81
  events. One domain each. Not a random sample of real research practice and
  not statistically powered.
- **README-aware adapter.** The adapter read the corpus README, including the
  event contract and aggregate coverage table. It did not read expected labels
  or scoring outputs, and did not modify rules after scoring, but the test is
  not blind to the labeling rules. Only the core prediction is a meaningful
  measure of the released extractor's generalization.
- **Corpus now spent.** Because the corpus and its expected labels are
  published for reproducibility, they must not be used to tune v0.0.17. A
  future version that changes extraction or scoring rules needs a new frozen
  held-out revision, not edits to `heldout-v016-r1`.
- **Strict and lenient are equal.** The adapter emits canonical targets, so the
  tolerant matching rules never change a result on this run.
- **No abstentions.** Both prediction files emitted no `indeterminate` or
  `unknown` entries, so the indeterminate ratio is 0. Core's `unresolved` model
  items and parse limits are preserved in the research-history output, but the
  adapter did not turn them into abstention predictions.
- **One-shot.** No hypothesis tests, confidence intervals, or repeat runs. A
  single frozen prediction per mode.

## 8. Reproduce

Use a **separate checkout** of the original [v0.0.16 implementation](https://github.com/wanjuyu123/roundweft/tree/1e4daf48c285ebe7431e3ef9b6b48932dd8b0ff1).
The adapter imports the core from that checkout. A later core can produce a
different result even when the labels and adapter stay unchanged. Start in
a fresh directory with Git and Python 3.11 or later. Expect core **18/81**.
The extended score uses a different extraction path.

```powershell
git clone https://github.com/wanjuyu123/roundweft.git roundweft-replay-016
cd roundweft-replay-016
git checkout --detach 1e4daf48c285ebe7431e3ef9b6b48932dd8b0ff1
python evaluation/heldout_predict_v016.py --runs-dir build/heldout-v016/runs
# Verify the freeze and score both predictions.
python evaluation/heldout_v016/evaluate.py `
  --predictions build/heldout-v016/runs/roundweft-core.json `
                build/heldout-v016/runs/roundweft-extended.json `
  --labels core extended `
  --json-out build/heldout-v016/runs/heldout_report.json `
  --summary-out build/heldout-v016/runs/heldout_summary.txt
```

The raw summaries, diagnostics and prediction files live in the git-ignored
`build/heldout-v016/` workspace. The corpus, evaluator, adapter and this summary
are tracked so the run can be checked.

## 9. Reuse discipline

`heldout-v016-r1` was frozen before v0.0.16 implementation was complete and was
scored once, after the predictions were frozen. Do not edit its manifest,
expected labels, taxonomy or scorer to improve a later score. If a future
version adds numeric JSON lifecycle, structured claims/questions, Markdown
report-table cross-file linking or protocol parameter extraction to core, build
a fresh corpus and freeze a new revision first.
