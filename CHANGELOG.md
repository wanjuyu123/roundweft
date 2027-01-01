# Changelog

Notable changes to Roundweft are recorded here. Version numbers match
`pyproject.toml` and `roundweft/__init__.py`. Roundweft is an Alpha research
preview: entries describe implemented and locally tested behavior, with validation
scope noted where relevant. Download checks are described in
[`docs/release-readiness.md`](docs/release-readiness.md).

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
