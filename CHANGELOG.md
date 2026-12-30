# Changelog

Notable changes to Roundweft are recorded here. Version numbers match
`pyproject.toml` and `roundweft/__init__.py`. Roundweft is an Alpha research
preview: entries describe implemented and locally tested behavior, not a claim of
scientific validation or of accuracy beyond the cases named. No public release or
repository URL is implied by this file; download checks are described in
[`docs/release-readiness.md`](docs/release-readiness.md).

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
- Semantic claim and effect judgments still come from an external model.
  Model-free semantic extraction and multi-model Cross-check are not implemented.
- The public round-09 regression remains one historical numeric-change detection
  case, not scientific validation.

## 0.0.11 — 2026-12-30

- Added **Basic mode** (`monitor --basic`): model-free observations of Git rounds,
  file/code/table changes, numeric movement, and repetition candidates, written as
  a mechanical observation record and an offline HTML report.
- Reproduced the public round-09 result-table change (**96 → 96 rows, 46 changed
  rows, 47.92%**) without a model call; reported as a historical numeric-change
  detection case, not as scientific validation.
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
