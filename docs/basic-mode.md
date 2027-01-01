# Basic mode: model-free mechanical observation

`roundweft monitor <project> --basic` produces a useful, inspectable research
monitoring report **without a model, an API key, a subscription, or a prior
audit**. It reads the project (and Git history when available), measures what
changed, and writes a self-contained offline HTML report plus the structured
observation record used to build it.

Basic reports **mechanical observations** of a research project: measured file,
code, table, and statement changes. Semantic labels — whether a round is a
deepening, a correction, an expansion, or wasted effort — belong to the optional
semantic monitor. Basic does extract and compare **explicitly labelled** research
questions, hypotheses, methods, conclusions, and evidence citations in
Markdown/plain-text headings or fields (English and Chinese), preserving the
original text so a reader can check what changed.

```bash
# No agent, API, login, or previous audit required.
python -m roundweft monitor ./my-research --basic
```

The report is written to `<project>/.roundweft/basic/report.html` (or under
`--state-dir`). The stable observation record is
`<project>/.roundweft/basic/observations.json`.

## What Basic measures

| Dimension | What Basic reports |
|---|---|
| Project history | Inferred rounds and their sources (Git commits, round paths, dated work directories, or modification dates). |
| File change | Added, modified, removed, and renamed paths per round, grouped by category. Sensitive-default and state paths are excluded. |
| Code change | Changed files and added/removed line counts for code and configuration files. |
| Data and result tables | CSV/TSV/TAB, XLSX/XLSM (first worksheet) and Stata DTA 117/118 row and column counts before/after; matched, added, and removed records; changed rows and fields; order-only and unmatched warnings. Unparsed formats are recorded by path and category. |
| Numeric change | For reliably aligned rows only: changed values, mean/median before and after, direction, and minimum/maximum delta. |
| Explicit statements | Clearly labelled research questions, hypotheses, methods, conclusions, and evidence citations (Markdown/plain-text headings or fields, English/Chinese), aligned by unique stable id or unique context across Git adjacent versions, the working tree, and the local baseline. Shows added/modified/removed/unknown/not_compared entries with before/after text, relative path, line, version, reason, and rule source. |
| Current working state | On a Git project, staged/unstaged/non-ignored-untracked visible changes from `HEAD` to the working tree. This is not added as a round. |
| Since last run | A continuous local baseline, updated after each successful run; reports files, code, and table/numeric changes since the previous Basic run for Git **and non-Git** projects. |
| Repetition candidates | Rounds with no file changes, documentation-only changes, no research artifacts, exact duplicate changed content, or repeated changed-file sets. Candidates with explanations, not a stagnation verdict. |
| Research history | The same deterministic research-history section as the Semantic report: recent-round cards, full timeline, method/specification changes, key numeric before/after values (including long-format `statistic,value` tables and XLSX/DTA tables), new result tables, natural-language note excerpts, retraction/conclusion candidates, rollback targets across earlier rounds, repeated attempts, superseded results, question persistence, result lifecycle, cross-file related results, file restoration candidates, Python model events, and evidence-consistency scope. No audit model, claims, or verification labels are invented in Basic. |
| Result lifecycle | Per-round candidate events for numeric added, modified, removed (a value became empty or missing), numeric from empty, row/column/file added or deleted, historical result restoration and indeterminate transitions. Availability problems (`material_unavailable`, `parse_error`) are kept apart from real deletions; a changed header records column additions/deletions (if any) and skips row comparison; structural events carry numeric summaries while matched-cell events are per cell. |
| Cross-file related results | Same-round result-table changes with the same field and the same before/after values within `1e-9` in at least two paths, shown as candidates. All sources are retained, `table_changes` is not merged, and long-format `value` matches across different row keys are flagged. Capped at 20 groups and 24 sources per group. |
| File restoration candidates | Code/config and protocol files whose bytes match an earlier non-adjacent round and differ from the previous round (`code`/`protocol`); documentation restoration is not counted. Restoration does not suppress method or model events. Capped at 20 files per round. |
| Python models and calls | Python AST static analysis of model definitions, replacements, fit/predict-family calls, model/call additions and removals, with per-round defined/called models, unresolved constructs and uncertainties. `execution.confirmed` is always false; `.py` only; capped at 20 files and 24 events per round. |
| Scope and limits | Round-inference method/confidence and explicit limitations for anything that could not be compared. |

The report marks the semantic layer as not included. Basic uses no audit effect
vocabulary (`deepen`, `correct`, `expand`, `maintain`, `spin`, `unclear`) and
reports no progress score.

Basic builds local per-round Git views for the research-history section using the
same deterministic extractor as the Semantic path, and displays the section at the
top of the report before the mechanical summary. The section is optional in the
renderer: old observation records and the public offline demo without round views
keep their previous markup. Unrecognized text is reported as a candidate (for
example "结论变化候选（需核对原文）") rather than being asserted as unchanged;
only identical selected views are described as unchanged within that scope.
v0.0.16 added result lifecycle, cross-file related results, file restoration
candidates and the models/calls view to this shared section; v0.0.17 adds the
homepage digest, JSON/Markdown result comparison, structured claims/questions and
protocol/config parameters, and before/after narrative-change candidates. The
[research-history demo](demo/history.html) shows the 12-round v0.0.18 output.

For English, run `python -m roundweft monitor ./my-research --basic --language en`.
The [English view](demo/history-en.html) groups evidence under the round that changed.
The [Chinese view](demo/history.html) retains the detailed section layout. The default is
`--language zh`. Both keep source passages in their original language. The schema
number refers to the observation file format, separate from the software version.

The Chinese report opens with a short reading note about confirmed numeric changes and
the most recent rounds. Record metadata and statistical definitions are available
in a collapsible panel; the detailed timeline, current working state, baseline
comparison, repetition candidates, explicit-statement changes, and limits remain
explicit sections. New statement/fact surfaces use bilingual Chinese/English
labels; the rest of the local report is Chinese-first with some English labels.

![Top of the Basic mode report for the synthetic v0.0.18 research-history demo](assets/basic-report-demo.png)

The screenshot is a top crop from the synthetic v0.0.18 demo (invented numbers)
showing the report header, homepage digest and cross-format evidence links. The
full synthetic offline report at [`demo/index.html`](demo/index.html) also shows
the current-working-state and since-last-run views; the 12-round research-history
demo is at [`demo/history.html`](demo/history.html). The real public regression
numbers are reported below.

## Modes and the shared observation layer

Roundweft implements the deterministic observation layer and the optional semantic layer:

| Capability | Basic (`monitor --basic`) | Semantic (`monitor --agent/--runner`) |
|---|:---:|:---:|
| File, code, and Git-history monitoring | ✓ | ✓ |
| Result-table numeric change with row matching | ✓ | ✓ (via Basic facts / L3) |
| Explicit labelled statement comparison | ✓ | ✓ (same-snapshot Basic facts) |
| Continuous local baseline / working state | ✓ | snapshot audit baseline |
| Result lifecycle, related results, restoration and model candidates | ✓ | ✓ (same deterministic extractor) |
| Offline visual report | ✓ | ✓ |
| Agent claim/effect judgments | — | ✓ (model-dependent) |
| External model required | no | one |

Basic runs without a model and remains independent. The optional semantic path
derives `basic-facts.json` from the exact snapshot being audited, validates its
project/envelope/version, snapshot fingerprint, material-scope fingerprint and
manifest paths, and passes it in the auditor handoff. The semantic report
separates directly checkable facts, rule-identified explicit statement findings,
and agent interpretations, and retains conflicts without adjudicating them.
Claim and effect judgments come from the external auditor.

Both modes render the research-history section through
`roundweft/round_history_report.py`; `roundweft.round_history.render_round_history_html`
remains a compatibility export. Extraction is split across `round_history.py`,
`result_lifecycle.py`, `result_linking.py`, `model_tracking.py` and `python_static.py`.

### Observation record v0.2

Basic writes a JSON-safe `mechanical_observation` record. Its top-level shape:

```json
{
  "observation_version": "0.2",
  "kind": "mechanical_observation",
  "generated_at": "2026-12-30T12:00:00+00:00",
  "project": {"id": "...", "title": "...", "root": "..."},
  "method": "git-history",
  "confidence": "medium",
  "rounds": [],
  "summary": {},
  "limitations": [],
  "semantic_layer": {"included": false, "note": "..."},
  "workspace_version": "0.1",
  "working_state": {},
  "since_last_run": {},
  "statement_version": "0.1",
  "statement_summary": {}
}
```

Each round carries `id`, `title`, `source` (method, ref, parent), optional
`date`, `files` (`added`, `modified`, `removed`, `renamed`), `categories`,
`code` (`changed_files`, `added_lines`, `removed_lines`), `tables`, `repetition`
(`candidate`, `signals`, `exact_duplicate_files`, `note`), `notes`, and
`inventory`. For a Git round, `inventory` lists the visible changed files with
SHA-256 and table dimensions; for a non-Git fallback, it lists the current source
files. Git rounds with no visible changed paths can produce empty `files`/`tables`;
they are identified in `summary.inventory_only_round_ids` and the report's
limitations.

The research-history output is written separately to `runs/<id>/round-history.json`;
the v0.0.16 lifecycle, related-result, restoration and model fields plus the
v0.0.17 JSON/Markdown, structured-record, narrative and digest fields are documented
under [Research history](monitor.md#research-history-homepage). The observation
record version remains `0.2`.

Each table entry names its `path`, `change`, `format`, `rows_before`,
`rows_after`, `columns_before`, `columns_after`, `changed_rows`,
`changed_rows_ratio`, `changed_fields`, `rows_added`, `rows_removed`, and
per-field numeric summaries in `fields`. It also carries a `matching` object:
`mode`, `status`, `key_columns`, `key_source`, `reliable`, `order_changed`,
`rows_matched`, `rows_unmatched_before`, `rows_unmatched_after`,
`positional_diff_rows`, `positional_changed_fields`, and `note`. See
[`table-matching.md`](table-matching.md) for the full matching contract.

Each round and each ChangeSet also carries a `statements` block with
`version`, `status` (`compared`/`partial`/`not_compared`), `reason`, `changes`,
`files`, `counts`, `coverage` (compared/not-compared files, conflicts,
limitations) and `limitations`. Findings have `status` one of `added`,
`modified`, `removed`, `unknown`, `not_compared`, a category, optional stable
`id`, relative `path`, `before`/`after` snapshots (text, line/source_line/
end_line, relative path, version), optional aspect changes, and a `rule` object
with id/source/description/version. A removed statement is a text removal, not
retraction; unmarked text, quotes, code fences, templates, duplicate ids or
contexts, truncated/oversized sides, unclear renames, missing historical text
and missing baselines are conservative (`unknown` or `not_compared` with a
reason). Deleted/absent text is never treated as unchanged. `observed` text is
not inferred.

`working_state` and `since_last_run` are ChangeSet objects with the same file,
category, code, table, and summary shapes. Their status is one of `clean`,
`changed`, `baseline_established`, or `unavailable`. For non-Git projects,
`working_state.available` is false and `since_last_run` is the continuous
monitoring path. On the first run, `since_last_run.status` is
`baseline_established`; later runs compare against the previous local baseline.

Comparisons within rounds use a commit and its first parent (or an empty baseline
for a root commit), not the current working tree. A large file or unsupported
structure is reported with a limitation rather than a guessed diff.

The engine caps table parsing at 5 MiB / 200,000 rows / 1,000 columns per table,
50 result tables per round, 1,000 inventory files per round, and 32 MiB for
hashing. Local-baseline capture tracks at most 2,000 visible files, hashes files
up to 32 MiB, and copies only selected table/text content within the caps
documented under [Privacy and safety](#privacy-and-safety). The report and
limitations state these bounds; they are not silent truncation.

For XLSX/XLSM the first worksheet is the table: formulas use cached values, dates
remain raw serial values, and other worksheets are not compared. For Stata DTA,
variable names form the header, observations form the rows, numeric missing
values become empty cells, and value labels/display formats are not applied.
Evidence row locators are physical worksheet rows for XLSX and observation
numbers for DTA. See [`table-matching.md`](table-matching.md#table-formats).

The same record is what a report renderer receives: `roundweft.basic_report`
takes this mapping and produces HTML. Running Basic does not mutate the project
or its Git history; it writes only under the selected state directory.

### Row matching and non-false numeric changes

Before comparing numeric fields, Basic aligns rows by a declared key
(`--table-key`), an inferred unique identifier/composite key, or an exact-row
content multiset. Reordering rows no longer returns false changed rows: a known
key or an equal multiset reports an order-only change with zero numeric change.
Inserting a keyed row reports one added record, not changes to every shifted row.
When no reliable identity exists and the multiset differs, the table is marked
`unmatched`, positional differences are disclosed only as warning data, and
`changed_rows` is `null`; no numeric-change claim is made. Full details and
examples are in [`table-matching.md`](table-matching.md).

The public regression table has no single unique ID column. Because result-like
columns (`mcfadden_mean`, `mcfadden_std`, `r2_*`) are excluded from key
inference, Basic infers a design-column key
(`nuisance`, `n_obs`, `r2_alpha_source`, `g`, `t_eval`) and still obtains 46
changed rows for round 09. The inferred key is shown in the report and stored in
the record so readers can inspect the alignment assumption; `--table-key` can
override it.

## Result lifecycle, structured formats, related results, restoration and Python models

v0.0.16 added result lifecycle, related results, restoration and Python model outputs;
v0.0.17 adds JSON/Markdown result comparison, structured claims/questions/protocol
parameters, narrative-change candidates and a homepage digest. They are shared with
Semantic mode and rendered by `round_history_report.py`; full field definitions, caps
and caveats are under
[Research history](monitor.md#research-history-homepage) and
[Result lifecycle](monitor.md#result-lifecycle).

- **Result lifecycle** (`rounds[*].result_lifecycle`, top-level `result_lifecycle`):
  `numeric_added`, `numeric_modified`, `numeric_removed`, `numeric_from_empty`,
  `row_added`, `row_deleted`, `column_added`, `column_deleted`, `file_added`,
  `file_deleted`, `historical_result_restored` and `indeterminate`.
  `numeric_removed` covers a number becoming empty or a missing-value token
  (`NA`, `NaN`, `null`, `.`, ...), recorded as missing data rather than a deleted
  result; a number becoming non-numeric text is `indeterminate`. Missing
  historical views, unreadable files, oversized tables and read-budget limits are
  `material_unavailable`; malformed content is `parse_error`; only an absent row,
  column or file in an available parsed view is a deletion. A pure column reorder
  with unique column names is aligned by name and compared normally
  (`reordered_compared`). Added/removed/duplicate columns set an explicit
  `comparison_incomplete` and skip numeric row comparison; if the stable first column
  survives, a removed row is still reported as `row_deleted`.
  Matched-cell numeric events are per cell; row,
  column and file events carry numeric summaries and are not per-cell events.
  `historical_result_restored` is a candidate based on a value matching an
  earlier non-adjacent round within `1e-9`. Caps: 120 events per round, 240
  top-level events, 6 value samples per event and 24 notes per round.
- **Cross-file related results** (top-level `related_results`, per-round
  `related_result_groups`): same-round changes sharing a canonical metric and the
  same before/after values within `1e-9`, spanning at least two distinct paths.
  v0.0.17 sources include JSON results and single-row Markdown tables in addition to
  CSV/TSV/Excel/DTA tables; JSON metric names keep nested dotted paths. Every source
  is retained (up to 24 per group); groups are capped at 20 and are candidates only,
  because equal values may come from independent experiments. `table_changes` is
  never merged or reduced. Groups whose metric is `value`/`values` with differing row
  keys are flagged `long_format`.
- **File restoration candidates** (`rounds[*].restored_files`, top-level
  `restored_files`): files whose bytes match an earlier non-adjacent round and
  differ from the previous round. Code/config files are labelled `code`;
  protocol-style paths are labelled `protocol`; documentation and other
  restorations are not counted. Capped at 20 files per round. Core restoration
  candidates do not suppress method or model events; the v0.0.17 held-out adapter
  applies the evaluation contract's precedence rule separately.
- **Python models and calls** (per-round `model_analysis` and `model_changes`,
  top-level `model_tracking`): AST static analysis of `.py` source reports
  `model_definition_changed`, `model_replaced`, `model_call_changed`,
  `model_added`, `model_removed`, `model_call_added` and `model_call_removed`,
  plus per-round defined/called models, training/prediction calls,
  reassignments, unresolved constructs and uncertainties. Seed-only constructor
  changes do not count as definition changes; call-class changes caused by a
  replacement are merged into the replacement event. Nothing is imported or
  executed, `execution.confirmed` is always false, and only `.py` is analyzed
  (no cross-file, R or dynamic analysis). Caps: 20 files per round (changed
  paths first), 24 events per round, 120 top-level events and 40 entities per
  list.
- **Structured records and narrative candidates.** `report/claims.json` claim
  status/statement changes, `notes/questions.json` open-question persistence (a new
  unresolved note while open on both sides) and protocol/config parameter changes
  (Markdown backticked/bold bullets, fenced blocks, JSON, TOML, YAML subset) are
  read structurally. Changed note/paper lines also produce before/after narrative
  candidates (conclusion reversal, result invalidation, hypothesis/qualifier change)
  with lexical cues and locators; these are prompts to read the source, not truth
  judgments. A new homepage digest synthesizes the round's points with evidence
  links and de-duplicates related groups and repeated numeric changes.

Research-history table comparison uses a different row-key rule from the
observation layer above: the shortest non-empty prefix of non-numeric columns
unique on both sides, otherwise row order only when header and row count match
(marked `candidate_row_order`), otherwise content-multiset row additions and
deletions without numeric comparison. v0.0.17 parses nested JSON results under
`results/`, single-row Markdown result tables under `report/`, and structured
claim/question/protocol/config files. YAML/XML results, LaTeX tables and R analysis
code remain outside the core range; the v0.0.17 held-out evaluation reports them
separately and shows the supported-format versus unfamiliar-format gap
([`heldout-v017.md`](heldout-v017.md)); the v0.0.16 benchmark is retained
([`heldout-v016.md`](heldout-v016.md)).

## Public regression case: round 09 of `sensitivity-for-did`

Basic's first real regression fixture comes from the public MIT-licensed
repository [`SvenKlaassen/sensitivity-for-did`](https://github.com/SvenKlaassen/sensitivity-for-did)
at the pinned commit `9a41767677bc047abffdea327cf571b6eb9d0710`. The fixture is a
small, self-contained Git repository under `tests/fixtures/public_case/` with the
old and new versions of `results/sweep_dgp1/nuisance_r2.csv`, the repository's
MIT `LICENSE`, and an `ORIGIN.md` attribution. No content is fetched at test time.

In the v0.0.10 live audit, Codex marked round 09 `unclear` because the result
file had the same path as earlier rounds and the audit snapshot did not expose
its earlier version. Reading the Git history shows two distinct versions:

- `44c2b49c0ed1` (the parent of the round-09 commit; also the file version at
  `fd0ba25fc50c`) — 96 data rows;
- `128d172011ca` — 96 data rows after negative nuisance R² values were set to
  zero and the sweeps rerun.

Without any model call, Basic's regression computes:

| Measure | Result |
|---|---:|
| Rows before → after | 96 → 96 |
| Rows changed | **46** |
| Rows changed share | **47.92%** |
| Changed fields | `mcfadden_mean`, `mcfadden_std` |
| `mcfadden_mean` values changing | 46, all increased |
| `mcfadden_std` values changing | 46, all decreased |
| Mean `mcfadden_mean` | 0.075356 → 0.075438 |
| Mean `mcfadden_std` | 0.019720 → 0.019563 |
| Row matching | inferred key `nuisance, n_obs, r2_alpha_source, g, t_eval`; 96 matched, no order change |

The same commit also changes three sibling sweep tables: `sweep_dgp1_nyt` (26
rows changed), `sweep_dgp1_seq` (48), and `sweep_dgp1_seq_nyt` (34). The report
presents these as historical numeric observations without interpreting them for
the research claims: the data movement is independently observable; whether it
constitutes progress is a semantic question.

The regression test builds a fresh temporary nine-commit Git repository from the
fixture, runs the observation layer, and asserts the 96→96 / 46 / field /
direction facts and key-matched alignment. Separate report tests exercise
rendering of the same table shapes, and the real work-copy command below was run
end-to-end (observation, report, and stable state files). None of this requires
the original public clone, network access, or a model.

## Running and output

```bash
python -m roundweft monitor ./my-research --basic
# explicit/pinned boundaries:
python -m roundweft monitor ./my-research --basic --round-strategy git
python -m roundweft monitor ./my-research --basic --rounds-file rounds.json
python -m roundweft monitor ./my-research --basic --accept-inferred

# declared table keys (optional; repeatable):
python -m roundweft monitor ./my-research --basic --table-key ID
python -m roundweft monitor ./my-research --basic \
  --table-key results/main.csv=country,year
```

Low-confidence round boundaries are not silently accepted. If inference needs
confirmation, Basic prints the candidate rounds and exits with code 2 without
writing a report, baseline, or run directory. Use `--accept-inferred`, a pinned
`--round-strategy`, or an explicit `--rounds-file`. `--max-rounds`, `--title`,
`--table-key`, and `--state-dir` work as documented.

Basic options are intentionally separate from the semantic-audit options. It
rejects `--agent`, `--runner`, `--check-only`, `--force`, `--dry-run`,
`--goals-file`, snapshot-scope flags, `--strict-impact`, `--verify-history`, and
`--reaudit-risky-docs` with a clear message rather than silently ignoring them.
`--table-key` is accepted only with `--basic`.

Output layout:

```text
<project>/.roundweft/
  basic/
    report.html                 latest Basic report
    observations.json           latest observation record
    baseline/
      snapshot.json             previous-run baseline manifest (visible files, hashes)
      objects/<sha256>          content-addressed copies of selected table/text files
    runs/0001/
      report.html
      observations.json
      round-history.json        deterministic research-history brief
      run.json                  run metadata (model_calls: 0), workspace summary
    runs/0002/ ...
```

The report opens with the research-history section (recent rounds, timeline,
result lifecycle, cross-file related results, file restoration candidates, models
and calls, key result changes, earlier-round comparison, question/conclusion
evolution, evidence consistency and reading boundaries). The mechanical sections
that follow are: summary; historical numeric change; round timeline; current
working state; since last run; repetition candidates; method and limits.
On a non-Git project the working-state section explains that Git is unavailable
and points to the local baseline. On the first Git run, working state can already
show uncommitted changes; on the first run of any project, the local baseline is
established for future `since_last_run` comparisons.

Basic does **not** read or write the semantic monitor's `state.json`, `runs/`, or
`report.html`. Both modes can coexist in the same `.roundweft` directory. A
Basic run does not consume semantic audit records. A semantic `monitor` run
derives its own same-snapshot `basic-facts.json` from the snapshot's selected
manifest files (it does not read the Basic baseline or cached facts from
another project/run), and Basic still works independently when no model is used.

The baseline is updated only after a successful run writes its artifacts. If a
baseline is corrupt or unreadable, `since_last_run.available=false` with an
explicit limitation; the run re-establishes the baseline after writing its own
report (changes relative to the unreadable baseline cannot be reported). A
low-confidence confirmation run writes nothing and does not update the baseline.

## Privacy and safety

- Basic makes no network, API, or external-command calls. The only external
  process it may invoke is local `git` for history/working-state comparison.
- Default sensitive-path and state-directory rules are reused when reading Git
  history and the working tree; excluded credential-like paths are not listed as
  observed changes and are not written into the baseline. Path rules can miss
  unusually named secrets.
- The local baseline stores SHA-256 hashes/sizes for up to 2,000 visible files and
  copies content for selected files only: CSV/TSV/TAB, XLSX/XLSM and Stata DTA
  tables up to 5 MiB and text code/config/research_record files up to 1 MiB, with
  at most 1,000 objects and 32 MiB of copied content. Other visible files are
  tracked by hash only. Hidden,
  machinery, default-sensitive, and state paths are excluded; files larger than
  32 MiB are not hashed. Limits and omissions are recorded as limitations.
- The baseline is a **previous-run comparison aid, not an archive**. Remove
  `<state>/basic/baseline/` to discard it; the next Basic run starts a new
  baseline and cannot compare with the discarded one. Treat `.roundweft/` like
  private project state and exclude it from external sharing and Git commits.
- Review reports before sharing them: they may contain file paths, table field
  names, and numeric values from the research project.

## Scope and limits

- **Mechanical observation.** Basic reports measured differences, explicit
  labelled statement changes, deterministic research-history candidates, and
  key-match status. It does not assign effect labels, judge whether a change is
  progress, or verify that an interpretation of a number is correct. Semantic
  correctness is L4 and is not automated. A table can move without the claim
  changing, and a claim can change without an obvious file change.
- **Statements and formats.** Explicit-statement extraction covers clearly
  labelled Markdown/plain-text headings or fields; unmarked prose, tables, PDFs,
  and arbitrary semantics are not parsed. Table comparison covers CSV/TSV/TAB,
  XLSX/XLSM (first worksheet, cached formula values) and Stata DTA 117/118, with
  matching headers or reordered, uniquely named columns. Parquet, SAS, SPSS, R data, legacy `.xls`, ODS,
  PDFs and other binary formats are reported as changed but not parsed
  cell-by-cell. Research-history table comparison reads the same table formats
  and plain-text notes; JSON result objects, Markdown/LaTeX report tables,
  structured claim/question files and protocol parameter files are not parsed by
  core. Numeric
  equivalence does not prove semantic equivalence, and Basic is not a statistical
  replication test. Rule output prompts inspection; it is not a truth or quality
  judgment.
- **Row identity.** Reliable numeric change requires a declared or inferred record
  key. A table with no reliable key is not compared by position; if its row
  multiset differs, it is reported `unmatched` with warnings, and numeric change
  is not claimed. Composite inference is heuristic and bounded; unusual tables
  should use `--table-key`.
- **Lifecycle and model boundaries.** Research-history lifecycle compares
  adjacent available views with the research-history key rule described above,
  not the observation layer's declared/inferred/multiset matching.
  `material_unavailable` and `parse_error` are not deletions; a changed header
  records column additions/deletions (if any); row, column and file numeric
  summaries are not per-cell events. `historical_result_restored`, related groups
  and restoration candidates are candidates. Restoration compares bytes only and
  does not suppress method or model events. Python model analysis is static
  (`.py` only; no imports, execution, cross-file resolution, R or dynamic
  analysis; `execution.confirmed` is always false), and its caps and truncation
  are recorded in the report and `round-history.json`.
- **History and baselines.** Non-Git history begins at the first local baseline;
  Basic cannot reconstruct rounds or numeric changes that predate it, and a single
  baseline is retained (not a full local version history). Git working state
  compares `HEAD` with tracked, staged, and non-ignored-untracked visible files.
  Files ignored by Git are still captured by the local baseline but are not shown
  as Git working-state changes. A previous baseline without stored text copies
  for a changed text file reports statement comparison as `not_compared`
  (`historical_text_unavailable`); truncated, oversized, or unsafe paths are
  similarly `not_compared` with reasons.
- **Inference and prompts.** Round inference uses Git history, round-like paths,
  date-stamped work directories, and modification dates; ambiguous evidence
  requires confirmation. Repetition detection is heuristic and limited to the
  signals above: exact duplicate content and repeated file sets do not establish
  "spin". The documentation-risk warning lives in the semantic monitor path (see
  [`incremental-audits.md`](incremental-audits.md)), not in Basic.
- **Runtime and advice.** Basic makes no network, API, or model calls and invokes
  no external command except local `git` when available. It reports no research
  priorities, next steps, or stagnation verdict, and it does not infer claims from
  unmarked sentences or perform cross-model checks. Without Git, it uses an
  inventory and the local baseline.

The Basic report shares the printed offprint visual family of the audit report
but is its own document: a field ledger of measured differences, with
mechanical-observation labels, matching warnings, workspace/baseline views,
section anchors, print styles, and mobile layout. It contains no external fonts,
scripts, images, or URLs.
