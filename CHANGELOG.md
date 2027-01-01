# Changelog

Notable changes to Roundweft are recorded here. Version numbers match
`pyproject.toml` and `roundweft/__init__.py`. Roundweft is an Alpha research
preview: entries describe implemented and locally tested behavior, with validation
scope noted where relevant. Download checks are described in
[`docs/release-readiness.md`](docs/release-readiness.md).

## 0.0.17 — 2027-01-01

Alpha release. Focus: close the v0.0.16 core recall gap for structured research
formats, make column reorders safe, surface narrative-change candidates with
before/after context, synthesize a deduplicated homepage digest, and validate
the result on a new independent frozen held-out corpus.

### Added

- **JSON numeric results.** `roundweft/json_results.py` compares nested JSON
  result objects by RFC 6901 pointer and dotted field path (arrays by index),
  with `numeric_added`, `numeric_modified`, `numeric_removed`,
  `numeric_from_empty` and structured parse/unresolved records. Missing and
  empty states stay separate from non-numeric parse failures. New/deleted JSON
  files feed the lifecycle; unchanged JSON is not re-reported.
- **Markdown result tables.** `roundweft/markdown_tables.py` extracts GFM pipe
  tables (skipping code fences), aligns reordered columns by name, uses the
  first column or a row order fallback, and compares numeric cells. Markdown
  tables participate in cross-file relations and never become numeric
  lifecycle sources. LaTeX tables remain unsupported.
- **Structured research records.** `roundweft/structured_research.py` parses
  `claims.json` / `questions.json` and protocol/config parameter documents
  (JSON, TOML, a YAML subset, fenced Markdown and backticked/bold Markdown
  parameter bullets). Claim status/statement changes, open-question
  persistence with a new unresolved note, and parameter changes/additions/
  removals are exposed per round and rendered in a new “结构化研究记录” section.
  Markdown list prose without code/bold parameter markup is still skipped.
- **Narrative change candidates.** `roundweft/narrative_changes.py` compares
  changed note/paper lines and emits `conclusion_reversal`,
  `result_invalidation_candidate`, `hypothesis_change_candidate`,
  `qualifier_change_candidate` or `text_changed` candidates with before/after
  excerpts, locators and lexical cues (antonym, negation, invalidation,
  numeric/scope markers). It is a candidate generator, not a truth or quality
  judge; pure formatting changes are ignored. Parameter documents are excluded
  from narrative candidates because their changes are already reported as
  structured parameters.
- **Cross-format result linking.** `group_related_result_observations` extends
  the v0.0.16 table-only grouping to JSON and Markdown sources and to
  numeric → empty/missing (`direction=removed`) and empty/missing → numeric
  (`direction=added`) groups, while keeping sources, candidate caveats, caps
  and the original per-file events. Metric names for JSON strip the leading
  `metrics.` container but keep nested dotted paths.
- **Homepage history digest.** `roundweft/history_digest.py` synthesizes
  per-round points from related groups, lifecycle/JSON/Markdown events,
  restoration, model changes, claims/questions, parameters and narrative
  candidates, with evidence paths/locators and candidate boundaries. Removed
  values read “previously reported X became empty/missing (data missing, not
  deleted)”; cross-format groups are shown once with all sources. The HTML
  report adds “首页要点（由底层事件综合）” and “研究文字变化候选（前后文对照）”.
  `HISTORY_DIGEST_KIND_LABELS` is the shared label map.
- **Safe column reorders.** When a table header has the same unique column-name
  set in a different order, previous rows are realigned by column name before
  matching, so a reorder does not hide numeric changes or create column events.
  Added/removed/duplicate columns set `comparison_incomplete` and an explicit
  unresolved record; narratives no longer say “no numeric change” for an
  incomplete comparison.
- **Structural row deletion during header change.** If the stable first column
  is unchanged and a row disappears while a column is also removed, the row is
  still recorded as `row_deleted`; numeric comparison of the remaining columns
  stays explicitly incomplete. Data-table TSV rows are covered.
- **More direct levers.** Protocol Markdown bullet parameters
  (``- `holdout_fraction`: 0.25``) and Python simple-constant assignments
  (for example `SUBMAP_WINDOW_BASE = 8 → 12`) are recorded as the directly
  edited key/identifier. R files are not parsed by v0.0.17.
- **New report sections.** Shared research-history HTML adds homepage digest,
  structured claims/questions/protocol records, narrative candidates and
  cross-format removal/added related groups. Related groups are no longer
  repeated in the per-round key-change list or lifecycle summary. The
  research-history demo is regenerated for v0.0.17 in
  [`docs/demo/history.html`](docs/demo/history.html).
- **New frozen held-out evaluation.** [`docs/heldout-v017.md`](docs/heldout-v017.md)
  records a one-shot evaluation on six new synthetic projects (44 rounds, 107
  expected events, 18 types; corpus fingerprint
  `759600925736fb3d98b28aecb25556775f28cd7218eafdac5284612c79e96d1d`):
  strict and lenient precision **0.9880**, recall **0.7664**, F1 **0.8632**;
  supported formats precision 0.9877 / recall **0.9756** / F1 0.9816;
  unfamiliar formats recall **0.0800**; control rounds 5/5 clean; 11/97
  entries (11.34%) explicitly `indeterminate`. The two supported misses are
  JSON `result_superseded` (not yet a core event) and one TSV row-key mapping
  error in the evaluation adapter. The v0.0.16 corpus and benchmark remain
  untouched. On the frozen two-project comparison slice (41 facts), direct Codex
  (`gpt-6.3-astra`, one run) scored 41/41; the frozen Roundweft core slice scored
  28/41 (precision 1.0000, recall 0.6829, F1 0.8116; supported 26/27, unfamiliar
  2/14). The comparison is retained as a Roundweft gap, with single-run,
  prompt/cost and slice limitations, in the local
  `build/heldout-v017/codex-compare/README.md` evidence bundle and
  [`docs/heldout-v017.md`](docs/heldout-v017.md).
- **Test suite.** The v0.0.17 full suite contains 1,555 unit and integration
  tests.
- **Adapter/tests.** `evaluation/heldout_predict_v017.py` maps only v0.0.17
  core outputs (no extended YAML/XML/LaTeX/R/status parser) and marks
  unsupported-format change rounds `indeterminate` rather than claiming
  `no_change`. New test modules cover JSON, Markdown, structured records,
  narrative candidates, observation linking, digest and format integration.

### Changed

- Research-history narratives for results now combine CSV/TSV, JSON and
  Markdown changes, group duplicates by metric/state/value and report the
  number of files carrying the same change.
- Related-result groups include JSON/Markdown sources and removed/added states;
  the HTML shows “空值/缺失（数据缺失，不是删除）” and path counts instead of
  table counts.
- Protocol/config parameter changes are reported as analysis-setting changes
  without claiming they came from code when the source is a protocol document.
- The report's reading boundary now states that column-name alignment is
  attempted only for unique reorders, incomplete comparisons are explicit,
  JSON/Markdown/claims/questions/protocol are candidate inputs, and YAML/XML
  results, R, LaTeX, Parquet, PDF/Word are not parsed.

## 0.0.16 — 2027-01-01

Alpha release. Focus: result-lifecycle events, cross-file related-result
candidates, byte-level file restoration candidates, static Python model tracking,
a frozen held-out evaluation of research-history extraction, and the completed
three-condition controlled experiment (run under v0.0.15).

### Added

- **Result lifecycle events in research history.** `roundweft/result_lifecycle.py`
  adds per-round candidate events for `numeric_added`, `numeric_modified`,
  `numeric_removed` (a number becomes empty or a missing-value token),
  `numeric_from_empty`, `row_added`, `row_deleted`, `column_added`,
  `column_deleted`, `file_added`, `file_deleted`, `historical_result_restored`
  and `indeterminate`. Availability is separate from deletion: a missing
  historical view, unreadable file, oversized table or read-budget limit is
  `material_unavailable`; malformed content is `parse_error`; only a row, column
  or file absent from an available parsed view is reported as deleted. A changed
  header sets `header_changed`/`matching="none"` and skips row comparison;
  header names are compared as a multiset, so column additions/deletions are
  recorded and a pure reorder produces no column events. Matched-cell numeric
  events are per cell; row,
  column and file events carry numeric summaries (counts and samples) and are
  not per-cell events. `result_lifecycle` is recorded per round and aggregated at
  the top level, with 120 events per round and 240 top-level events; the report
  adds a “结果生命周期” section.
- **Cross-file related-result candidates.** `roundweft/result_linking.py` groups
  result-table changes from the same round and previous round when they share a
  field and the same before/after values within `1e-9` and the group spans at
  least two distinct paths. Groups keep every source (up to 24 per group), are
  capped at 20 groups, never merge or delete `table_changes`, and are marked
  `candidate: true`: equal values can come from independent experiments.
  Long-format groups where the field is `value`/`values` and row keys differ are
  flagged `long_format` with an extra caveat. The top-level `related_results`
  view, per-round `related_result_groups`, and an HTML section are included.
- **Byte-level file restoration candidates.** `restored_files` records files
  whose bytes match an earlier non-adjacent round and differ from the previous
  round. Code/config files are labelled `code`; protocol-style paths are
  labelled `protocol`; documentation restoration is not counted. Restoration
  candidates do not automatically suppress method or model events in the same
  round. The list is capped at 20 files per round and rendered in its own HTML
  section.
- **Static Python model tracking.** New `roundweft/python_static.py` and
  `roundweft/model_tracking.py` parse Python source with `ast` only and report
  `model_definition_changed`, `model_replaced`, `model_call_changed`,
  `model_added`, `model_removed`, `model_call_added` and `model_call_removed`.
  Each round records `model_analysis` with defined models, called models,
  training/prediction calls, reassignments, unresolved constructs and
  uncertainties; the top level adds `model_tracking`. `execution.confirmed` is
  always `false`. Seed-only constructor changes are not definition changes, and
  call-class changes caused by a replacement are merged into the replacement
  event. Caps: 20 Python files per round (changed paths prioritised), 24 model
  events per round, 120 top-level events, and 40 entities per list. Only `.py`
  files are parsed; there is no cross-file resolution, R analysis, import,
  execution or dynamic evaluation. Model events appear in round narratives,
  uncertainties, evidence references and the shared HTML report.
- **Report sections for both modes.** The shared research-history renderer adds
  “结果生命周期”, “跨文件关联结果”, “文件恢复候选” and “模型与调用（Python AST
  静态分析）”. Basic and Semantic reports both use this renderer. The
  [research-history demo](https://wanjuyu123.github.io/roundweft/demo/history.html)
  is regenerated as an 11-round v0.0.16 output.
- **Frozen held-out evaluation.** [`docs/heldout-v016.md`](docs/heldout-v016.md)
  records a one-shot evaluation on five frozen synthetic projects (34 rounds,
  81 expected events, 18 event types; corpus fingerprint
  `ecd824d58584fb1a92705da8f93b3e53614cc98611c25b8d366ef1e0b75c7913`). The
  released core extractor emitted 18 predictions, all matched: precision 1.0000,
  recall 0.2222, F1 0.3636, 0 false positives, 0 indeterminate, and all five
  control rounds clean. Core handled column/file deletion, model
  definition/replacement/call changes, row deletion (6/8), rollback and protocol
  restoration; it scored 0 on JSON result numeric lifecycle, cross-file results,
  claims/questions, historical result restoration and most `method_changed`
  events. The extended adapter, written from the corpus README contract and not
  part of core, matched 81/81; its 1.0 is a contract-following upper bound, not
  a core generalization result. The adapter is
  `evaluation/heldout_predict_v016.py`.
- **Controlled experiment resumed under v0.0.15.** Conditions A (direct read-only
  Codex), B (Basic v0.0.15 plus a repeat run) and C (semantic monitor + Codex)
  all completed 3/3 on three synthetic projects (15 rounds, 28 scripted facts).
  All three reported 28/28 facts, 26/26 loose events and 0/7 control-round false
  positives. Strict primary labels matched 12/15 for A and 5/15 for B and C; A's
  three misses are reasonable alternate labels. A and C identified the ml-04
  note/table conflict; B did not. Evidence checks passed 68/68 references (A),
  151/151 mechanical checks (B, checked independently), and 97/97 L2 locators
  plus 50/50 L3 assertions in 16 groups (C). C's verification was `partial` on
  the economics and ML projects because conclusion/limitation rounds have no L3
  numeric assertions, and `verified` on data-cleaning. Costs: A 45,203 tokens /
  209.8 s, B 0 tokens / 12.7 s (11.7 s repeat), C 102,358 tokens / 439.0 s.
- **Test coverage.** The suite grows from 1,108 to 1,244 tests: 53 in
  `test_python_static.py`, 30 in `test_result_linking.py`, 14 in
  `test_model_tracking.py`, 19 in `test_heldout_predict.py`, plus integration
  tests for lifecycle events, availability, restoration, model history and
  narrative/evidence consistency.

### Changed

- **Research-history code split.** The HTML renderer moved from
  `roundweft/round_history.py` to `roundweft/round_history_report.py`;
  `roundweft.round_history.render_round_history_html` remains a compatibility
  export. Extraction was split out to `result_lifecycle.py`, `result_linking.py`,
  `model_tracking.py` and `python_static.py`. Existing `history_version` 0.1
  fields and meanings are unchanged.
- **Documentation.** README, this changelog, and the Basic, table-matching,
  monitor, validation, controlled-experiment, release-readiness and
  public-project guides now cover v0.0.16. The held-out summary is linked from
  the README documentation index.

### Limitations

- **Held-out scope.** The corpus is synthetic, developer-authored and small
  (five projects, one domain each), the adapter knew the event-labeling contract
  in the corpus README, and the run was one-shot with no abstention predictions.
  Only the core prediction measures the released extractor; the extended
  adapter's 81/81 is an upper bound. Core recall was 0.2222 because JSON result
  objects, Markdown report tables, structured claim/question files and protocol
  parameter files are not parsed by core. The corpus and expected labels are
  published, so the corpus is spent; v0.0.17 needs a fresh frozen revision.
- **Controlled-experiment scope.** The three synthetic projects and frozen
  28-fact checklist are saturated: all conditions scored 28/28 facts and 26/26
  loose events, so the checklist does not distinguish fact recall. A's strict
  label advantage is partly prompt-vocabulary alignment; C's 28/28 facts are
  satisfied by its deterministic layer and its audit-only recall was not
  scored. C's `partial` status reflects missing L3 assertions on conclusion or
  limitation rounds, not failures. A/C repeats were not run within the
  200k-token budget (190,457 tokens used). Every completed model call was Codex
  `gpt-6.3-astra`; no Claude call succeeded.
- **Lifecycle, linking and restoration are candidates.** Lifecycle events
  compare adjacent available views only; unavailable views are not deletions.
  Header changes skip row comparison, row-order matches are marked as candidates,
  and structural numeric summaries are not per-cell events. Related groups may
  link independent experiments with equal values, and long-format `value`
  matches across row keys are weaker. Restoration only classifies code/config
  and protocol files by path heuristics and does not suppress method or model
  events.
- **Model tracking is static and Python-only.** The analyzer parses `.py` source
  with the standard library: it does not import or execute code, follow
  cross-file references, analyze R, evaluate dynamic constructs, or prove that a
  model ran or produced a table. Syntax errors, dynamic imports/getattr/eval and
  ambiguous bindings remain unresolved. Per-round file, event and entity caps can
  truncate large repositories.
- **Validation coverage.** No new five-repository run was made for v0.0.16. The
  v0.0.14 public-repository observations and the v0.0.15 recheck still stand;
  the new lifecycle, linking, restoration and model paths are covered by tests
  and the held-out evaluation.

## 0.0.15 — 2027-01-01

Alpha release. Focus: XLSX/XLSM and Stata DTA table comparison, deeper
deterministic research history, fixes for false positives exposed by public
repositories, and a documentation/validation pass.

### Added

- **XLSX/XLSM table comparison (first worksheet).** Excel workbooks are parsed
  with the standard library only (`roundweft/xlsx_table.py`): shared and inline
  strings, cached formula values, raw numeric text, booleans and error cells;
  sparse/merged cells are blank-padded and evidence row numbers remain the
  physical worksheet rows. ZIP/XML safety limits cover member count, declared and
  actual uncompressed size, compression ratio, encryption, unsupported compression
  and DTD/ENTITY declarations. XLSX/XLSM tables now flow through observations,
  row matching, Basic working state, the local baseline, Basic facts, and
  research history.
- **Stata DTA 117/118 comparison.** `roundweft/dta_table.py` reads formats 117
  and 118 (both byte orders; byte/int/long/float/double; str# and strL; missing
  values as empty cells; UTF-8 rules per release). Value labels, display formats
  and date conversion are not applied. Malformed, truncated, unsupported-release
  and non-UTF-8 binary strL inputs raise stable errors instead of being guessed.
- **Long-format label keys.** A non-numeric result-like label column such as
  `statistic` in `statistic,value` tables is eligible as a row key; the older
  Basic numeric-change section now matches `n_obs`, `r2`, `replications`, etc. by
  label instead of row order.
- **Earlier-round research history.** Per-round `rollback_targets` cover any
  earlier round (methods and/or returned numeric values), using only available
  historical views. `repeated_attempts` flag a return to an earlier non-adjacent
  method set when results differ or are incomparable. `superseded_results` chain
  repeated changes to the same table/row-key/field. `question_persistence`
  records stable question/hypothesis text across rounds with later method or
  result changes. Reports show a dedicated "earlier-round comparison" section
  with evidence links and caps. Existing `rollback_candidate`/`rollback_basis`
  keep their round-01 baseline semantics.
- **8-round research-history demo** ([online](https://wanjuyu123.github.io/roundweft/demo/history.html)):
  baseline OLS, fixed-effects/controls, two IV rounds, round-01 restore, IV retry
  with different results, retraction, and round-02 restore, with a question kept
  constant across all rounds.
- **Validation documentation.** [`docs/public-project-validation.md`](docs/public-project-validation.md)
  reports five public repositories across economics, computational biology,
  psychology, machine learning, and finance (813 commits → 736 Git rounds) run
  with Basic v0.0.14, including real positives, false positives, misses, and caps.
  [`docs/controlled-experiment-pilot.md`](docs/controlled-experiment-pilot.md)
  records the direct-audit vs Basic vs Basic+agent pilot protocol, the completed
  Basic results, and the provider failures that blocked A/C.
  A v0.0.15 recheck confirmed the `seqid` row-key fix, XLSX parsing in the Dutch
  repository (93 table entries, no parse failures), the corrected round-09
  result classification, and the removal of false `Logit`, withdrawal and
  empty-baseline rollback candidates. It also exposed a truncated-key collision
  that produced false superseded chains on a 9-column composite key; truncated
  row keys now carry a short content hash, and the final recheck reported zero
  superseded chains. Residual notebook-output and history-budget limits are
  documented there.
- **Onboarding documentation.** Rewritten README and docs with a shorter
  first-use path, a Common workflows map, consolidated limits, and two new guides:
  [`docs/workflow.md`](docs/workflow.md) and [`docs/record-model.md`](docs/record-model.md).

### Changed

- **Research-history false-positive fixes found on public repositories.**
  `withdraw*` counts as a retraction only with a research-object context
  (conclusion, claim, hypothesis, finding, paper, manuscript, etc.); notebook
  `#@title`/`#@markdown` lines and captured progress-bar output are skipped;
  `Logit`/`Probit`/`Poisson` require command-level or library-call context;
  bare `iter(...)` is no longer a replication setting; a baseline rollback
  requires a non-empty returning method set; numeric identifier columns (for
  example `seqid`) are used as row keys when the non-numeric columns cannot form
  a unique key.
- **Documentation tone and structure.** The README was reduced from 519 to about
  300 lines; repeated per-capability disclaimers and defensive framing were
  removed while keeping factual limits (formats, model dependence, validation
  status, Alpha). Technical contracts, caps, and security rules remain in the
  guides.

### Limitations

- **Validation is still narrow.** The five public-repository runs are
  observational and use v0.0.14; the v0.0.15 recheck covers selected projects and
  new formats, not a second full study. The controlled-experiment pilot did not
  complete conditions A (direct agent audit) or C (Basic + agent): Claude was
  refused by its organisation's OAuth policy and Codex hit its subscription limit
  after a successful probe. It provides no A/C comparison; Basic's single
  `event_type` matched only 5/15 scripted primary labels and Basic did not detect
  a note/table conflict.
- **History budget and caps.** Large repositories can exhaust the 512 MiB
  per-run historical-evidence budget; in the public runs, 452 of 736 rounds had
  no historical view. The default `max_rounds=200` fails on longer histories
  unless raised. The 50-tables-per-round, 40-code-file, 60-text-file and 60-entry
  limitation caps also apply. Repetition candidates were 83–92% of rounds in
  code-heavy public histories and are noisy as a screening signal.
- **Formats and encodings.** CSV/TSV/TAB (UTF-8/UTF-16 only), XLSX/XLSM (first
  worksheet, cached values) and DTA 117/118 are parsed. Non-UTF-8 legacy CSVs
  (for example cp1252), Markdown tables, LaTeX tables, Parquet, SAS, SPSS, R
  data, legacy `.xls`, ODS, Word, PDF and notebook-cell-level outputs are not
  compared. `vision_transformer` results live in README Markdown tables and were
  therefore out of scope; 56 XLSX tables in the Dutch repository were unparsed
  under v0.0.14. The v0.0.15 recheck parsed 93 XLSX table entries (54 of the 56
  unique workbooks; no parse failures), but two workbooks were not re-encountered
  after the 50-table cap, and the affected rounds lacked historical views so XLSX
  cross-round numeric changes were not verified in the history section. None of
  the five repositories contains a `.dta` or `.xlsm` sample; DTA 117/118 and
  macro-enabled XLSX are covered by tests and synthetic files only.
- **Language.** Locally generated reports remain Chinese-first with some English
  labels; a complete English report is not yet available.
- **Semantics and provenance.** Method/specification labels are pattern-based
  candidates; rollback targets can be method-only or rest on a single returned
  value; repeated attempts, superseded chains and question persistence are
  mechanical signals. Basic does not run L2/L3 verification or semantic conflict
  detection.

## 0.0.14 — 2027-01-01

Alpha release. Focus: per-round historical evidence binding, historical material
disclosure control, and a user-facing research-history report in both Basic and
Semantic modes, plus retraction/rollback candidate semantics. This is an Alpha
preview; validation limits for this release are listed below.

### Added

- **Research history in Basic (model-free).** `monitor --basic` now builds local
  per-round Git views and shows the same deterministic research-history section at the
  top of the Basic report: recent rounds, timeline, method/specification changes,
  numeric before/after (including long-format `statistic,value` tables), new result
  tables, retraction/conclusion candidates, rollback candidates, and limitations.
  `round-history.json` and `round-evidence/` are saved with the Basic run. No model,
  API, or audit labels are introduced.
- **Explicit candidate/rollback semantics.** Retraction or revision language in notes
  is recognized as conclusion-change evidence; unclassifiable conclusion/evidence
  mentions are reported as a conclusion-change candidate with the source excerpt,
  never as "no conclusion change". Methods/results matching the first-round baseline
  are flagged as rollback candidates with the matched fields. The previous fixed
  "不构成结论变化" style negative statements were removed and replaced with
  scope-limited statements.
- **Historical material disclosure gate.** External-model access to original historical
  round files now requires explicit `--allow-historical-model-access`; sensitive scan
  findings additionally require `--allow-sensitive-history`. A preflight shows rounds,
  files, bytes, material categories and masked findings; `history-privacy.json` is
  stored. Local verification, reuse/check-only, Basic and dry-run do not require the
  flags. See `docs/monitor.md`.
- **Research history homepage.** Semantic reports open with a deterministic
  "研究历程 / Research history" section: recent-round cards, timeline, key numeric
  changes, newly added result tables, claim/conclusion evolution, evidence
  consistency, and reading boundaries. Method/specification labels come from code
  patterns, numeric changes from historical CSV/TSV views, notes excerpts from text
  diffs; audit titles are marked as model interpretation. The old audit-led sections
  remain below.
- **Real multi-round demo projects** (synthetic, under `build/research-demo/`, not
  shipped): economics OLS→IV (6 rounds), ML experiment (5), literature review (4),
  data cleaning (4), simulation (4), with expected events and validation notes.

### Fixed

- **Per-round historical evidence binding (P0).** Semantic `monitor` now
  materialises the selected files of each Git-bound round at that round's commit
  under `runs/<run_id>/round-evidence/<round_id>/files/`, reading committed
  blobs directly (no checkout/`core.autocrlf` conversion). The auditor task
  contains `round-evidence.json`/`ROUNDWEFT_ROUND_EVIDENCE`, and `TASK.md` points
  each round to its own `files_root`; `snapshot/files` is labelled as the current
  tree, not historical evidence.
- **Per-round L2/L3 verification.** Evidence paths, locators, and declared
  numeric assertions are resolved against each round's own historical view.
  `evidence.json` records per-round file hashes and `evidence_scope`;
  `values.json` records historical `actual`/`status` alongside separate
  `current_actual`/`current_status`. An uncommitted current-file change no longer
  rewrites an earlier round's verified value. Git rounds whose history cannot be
  materialised have their L3 assertions reported as `unsupported` (not checked
  against current files) and are kept out of `verified`; non-Git rounds are
  explicitly labelled `current_snapshot_fallback`.
- **Handoff and integrity.** The auditor output is validated per round against
  that round's historical manifest; historical views are re-hashed after the
  external run and a tampered or incomplete view is rejected rather than
  silently falling back. Manual `evidence`, `values`, and `render --project-root`
  accept `--round-evidence <run>/round-evidence/index.json`; the report shows an
  explicit notice when history is unavailable or using the current-snapshot
  fallback.

### Limitations

- **Validation is limited.** The deterministic research history and its retraction /
  candidate / rollback rules are pattern-based and have been checked on synthetic
  multi-round projects and local tests; independent real research projects have not
  yet been evaluated. Three live Codex runs (economics, literature review,
  machine-learning experiment) used synthetic projects. Controlled comparison
  against direct model auditing, independent blind evaluation, and broad
  accuracy/recall statistics remain to be done.
- **Formats.** Cross-round numeric comparison supports CSV/TSV/TAB tables; XLSX,
  Stata DTA, Word/PDF and notebook-cell-level comparison are not yet implemented.
  Research history reads plain-text Markdown/TXT/TeX notes; binary documents are not
  parsed.
- **Language.** Generated reports remain Chinese-first with some English labels; a
  complete English report is not yet available. The static demo pages remain the
  three-language explicit-statement example, with a separate Chinese-first
  research-history demo.
- **Semantics and provenance.** Code change is not proof of execution or of result
  generation; natural-language excerpts are candidates; rollback candidates compare
  only with the first-round baseline; the Basic `basic-facts.json` and older
  audit-led report sections remain current-snapshot/audit-oriented.
- **Version and release scope.** This release makes the previously unreleased
  history/privacy/research-history work public. The product remains an Alpha for
  researcher-supervised monitoring, not unsupervised research-integrity claims.

## 0.0.13 — 2027-01-01

Alpha release. Focus: model-free explicit-statement comparison, same-snapshot
Basic facts in the optional semantic path, and an honest language/scope pass.

### Added

- **Explicit-statement extraction and comparison (Basic, no model/API).**
  `monitor --basic` extracts explicitly labelled research questions,
  hypotheses, methods, conclusions, and evidence citations from Markdown and
  plain-text headings or fields, in English and Chinese. It aligns entries by a
  unique stable id or unique context (path, heading context, label) across Git
  adjacent versions, the uncommitted working tree, and the local baseline, and
  reports `added`, `modified`, `removed`, `unknown`, and `not_compared` entries
  with before/after text, relative path, line numbers, version, reason, and rule
  source. Rule-identified aspects include hypothesis polarity, conclusion
  support wording (negation-safe), method identifiers, and table/figure citation
  targets. Removals are text removals, not retraction verdicts; unmarked prose,
  quotes, code fences, templates, duplicate ids/contexts, truncated sides,
  unclear renames, missing historical text, and missing baselines are handled
  conservatively.
- **Basic JSON and offline HTML statement views.** Each round and both
  workspace ChangeSets carry a `statements` block; the Basic report adds an
  explicit-statement section and per-round summaries showing current-round
  changes, sources, rules, and coverage limits. The new report surfaces include
  bilingual Chinese/English labels.
- **Same-snapshot Basic facts in the optional semantic path.** The semantic
  monitor now derives `basic-facts.json` from the exact snapshot being audited,
  validates project/envelope/version, snapshot fingerprint, material-scope
  fingerprint, and manifest path membership, and passes it in the auditor
  handoff (`request.json`, `TASK.md`, `ROUNDWEFT_BASIC_FACTS`). No cached facts
  from another project or run are reused; only selected manifest files are read.
  The semantic report separates directly checkable facts, rule-identified
  explicit statements, and agent interpretation, keeps citations traceable, and
  retains agent/numeric or wording conflicts side by side without adjudicating.
  Basic remains fully independent when no model is used.

### Changed

- `dry-run` still writes nothing; `check-only` does not create or update Basic
  state/baselines and does not write the new `basic-facts.json` run artifact.
- Basic baseline snapshots remain version `0.1` and load safely; when a prior
  baseline lacks text content for a changed text file, statement comparison is
  explicitly `not_compared` (`historical_text_unavailable`) rather than
  unchanged.
- README and guides now state the actual language range: local reports are
  Chinese-first with some English labels and bilingual Chinese/English labels in
  the new statement/fact views; the static demo remains available in English,
  Spanish, and Simplified Chinese, and the whole program is not trilingual.
  Unimplemented Cross-check/product placeholders were removed from the Basic
  guide and README status table.

### Known limits

- Explicit-statement extraction is limited to clearly labelled Markdown/plain-
  text headings or fields; unmarked prose, tables, PDFs, and arbitrary semantic
  interpretation are not parsed. Rule detection produces inspection prompts;
  scientific validity remains a separate judgment.
- Semantic conflict reporting is conservative: it relies on L3 `value_checks` and
  explicit wording rules rather than parsing arbitrary agent prose into numeric
  claims.

## 0.0.12 — 2026-12-30

Alpha release. Focus: Basic-mode reliability and a clean, public-facing
release package.

### Added

- **Reliable row matching in Basic table comparisons.** CSV/TSV/TAB comparisons
  now use explicit or inferred row keys, report order-only changes without
  counting them as numeric changes, and mark tables as `unmatched` when record
  identity cannot be established. Positional differences are retained only as
  clearly labelled warning data.
- **Declared row keys.** `monitor <project> --basic --table-key [PATH=]COL[,COL...]`
  (repeatable) overrides automatic key inference for one table or for any table
  containing the named columns.
- **Continuous local baseline.** Each Basic run records a local baseline under
  `<state>/basic/baseline/` (hashes plus selected table/text copies in
  content-addressed objects). Later runs report changes from the previous
  baseline in a top-level `since_last_run` section, including for non-Git
  projects. The baseline is updated only after a successful run.
- **Git working state.** Git projects report `HEAD` vs. the current working tree
  (staged, unstaged, and untracked visible files) in `working_state`, independent
  of the formal round history and without adding a round.
- **Basic report views.** The offline Basic report adds current-working-state and
  since-last-run sections, key and matching-mode labels, order-only and unmatched
  warnings, and summary counts for those states.
- **Reading-first Basic report layout.** The hero now opens with a short note on
  confirmed numeric changes and recent records instead of repeated boundary
  explanations. Technical record metadata is collapsible, bilingual labels and
  badge stacking are reduced, and the visual language remains paper/ink with a
  restrained green accent. The synthetic demo and README screenshot were
  regenerated from the revised report.
- **Release documentation and packaging.** New `CHANGELOG.md`,
  `docs/release-readiness.md`, and a scoped `MANIFEST.in`; README rewritten for an
  English-first Alpha audience; richer PyPI metadata; and Basic baseline storage
  documented in `docs/security-and-storage.md`.

### Changed

- Mechanical observation records are now version `0.2`. Table entries carry a
  `matching` object, and top-level summaries add row-matching, order-change, and
  unmatched-table counters. Numeric-change totals count only reliably aligned
  rows.
- `--table-key` is accepted only by Basic mode; semantic mode rejects it.
- The release privacy guard no longer ships local usernames or private case
  identifiers in the distributed source. Release-time identifier patterns are
  supplied from an external, non-public environment/config value during the
  export check.
- `docs/basic-mode.md` and related guides describe keyed matching, the local
  baseline, and the Git working state. Basic still makes no model or network
  calls and invokes no external auditor; the only external process is local Git
  for history and working-state comparison.

### Known limits

- Basic row matching is heuristic unless a key is declared. A table with no
  reliable key is reported `unmatched` instead of being diffed by position.
- Non-Git projects have a continuous baseline from the first Basic run onward;
  Roundweft cannot reconstruct rounds that predate that baseline.
- Semantic claim and effect judgments come from an external model. Model-free
  semantic extraction and multi-model Cross-check are not implemented.
- The public round-09 regression is one historical numeric-change detection case.

## 0.0.11 — 2026-12-30

- Added **Basic mode** (`monitor --basic`): model-free observations of Git rounds,
  file/code/table changes, numeric movement, and repetition candidates, written as
  a mechanical observation record and an offline HTML report.
- Reproduced the public round-09 result-table change (**96 → 96 rows, 46 changed
  rows, 47.92%**) without a model call; reported as a historical numeric-change
  detection case.
- Added documentation-risk signals for newly added review terms in changed
  unmapped documentation, with optional high-severity re-audit triggers.
- Strengthened the auditor locator contract so citations resolve mechanically,
  without loosening verification.
- Mechanical observation record version `0.1`, separate Basic report, and
  `--state-dir` isolation from the semantic monitor's state.

## 0.0.10 — 2026-12-30

- Added bounded material scope (`auto` / `research` / `full`) with an explicit
  index-only layer and required-path continuity for large projects.
- Added change-impact analysis that reuses a prior audit for unmonitored
  documentation or line-ending-only changes and discloses what it ignored.
- Added storage inspection, history verification, retention pruning, and safe
  orphan collection.
- Added descriptive research-evolution monitoring (claim timelines, thread
  co-occurrence, convergence, repetition candidates) and optional researcher-owned
  goal/thread mappings.

## 0.0.9 — 2026-12-30

- Excluded credential-like files by default and added a preflight snapshot-scope
  report before any agent call.
- Added content-addressed snapshot objects with hardlink fallback and byte-cost
  accounting.
- Added append-only incremental delta audits with strict merge validation.
- Added Codex, Gemini CLI, and DeepSeek Harness adapters alongside Claude Code,
  with deterministic fake-CLI tests.
- Redesigned the semantic report as an offprint-style research record.

## 0.0.8 — 2026-12-30

- Added the single-command `monitor` workflow with automatic round inference,
  confirmation for weak boundaries, persisted state, and no-change audit reuse.
- Added the first built-in agent adapter (Claude Code) and the external-runner
  path.
- Added in-report verification state and coverage for L2/L3 checks.

## 0.0.7 — 2026-12-30

- Added explicit L3 numeric value checks against cited CSV/TSV cells and numeric
  XLSX cells.
- Added repeated-audit and cross-audit agreement reports without majority voting.
- Added controlled perturbation experiments over isolated project copies.

## 0.0.6 — 2026-12-30

- Added structured `effect_basis` requirements for `deepen` and `correct` labels.
- Added independent blind-label sheets with automatic AI/human comparison.
- Added advisory claim-direction conflict warnings.

## 0.0.5 — 2026-12-30

- Added claim-level before/after states and claim-change records.
- Added L2 evidence locator verification for files, CSV/TSV/table clauses, line
  ranges, text clauses, and XLSX cells.

## 0.0.4 — 2026-12-30

- Renamed the project to Roundweft.
- Added the auditor handoff workflow: pack a project, write a handoff packet, run
  or import an audit, verify citations, and render the report.

## 0.0.3 — 2026-12-29

- Made the audit protocol configurable (effects, tones, and maturity gates).
- Added the generic workflow for projects that do not adopt a research framework.

## 0.0.2 — 2026-12-29

- Added evidence verification and SHA-256 hashing for cited files.
- Redesigned the audit report and added the synthetic public demo.

## 0.0.1 — 2026-12-29

- Initial local research audit viewer: a schema for round records, a synthetic
  demo, and an offline HTML report.
