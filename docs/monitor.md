# Monitor an existing research project

`roundweft monitor` turns an ordinary research folder into an evidence-linked report. It
needs no pre-written audit JSON: it infers a timeline, calls a separate-context external
auditor, validates and imports the result, runs L2/L3 verification, and writes a report.
Re-running picks up new rounds or changed files without re-initializing the project.

For offline monitoring, use `python -m roundweft monitor ./my-research --basic --language en`.
Keep `--basic` on subsequent runs. Omitting it selects semantic mode, which
can reuse a previously chosen agent. Use `--dry-run` to inspect the scope first.

Roundweft has two monitoring modes that share the project folder and round inference but
write separate outputs:

- **Basic** (`--basic`) is model-free. It compares Git history and result tables with
  key-aware row matching, tracks current Git working-state changes and a continuous
  local baseline (including for non-Git folders), and writes a mechanical-observation
  report with no semantic labels. The shared research-history layer adds result
  lifecycle, cross-file related-result, file restoration and static Python model
  candidates. It needs no agent, API, login, or prior audit. See
  [`basic-mode.md`](basic-mode.md) and [`table-matching.md`](table-matching.md).
- **Semantic** (selected when you omit `--basic`, described in this guide) asks a separate-context auditor to
  populate claims and round effects, then verifies its citations and declared numeric
  assertions. Its judgments depend on the external model.

## Requirements

- Python 3.11 or newer; no third-party runtime dependencies.
- An external auditor for semantic mode. Built-in adapters exist for `codex`,
  `claude-code`, `gemini`, and `deepseek-harness`; each needs its own CLI and working
  authentication. Run `roundweft agents` to see what is installed, and see
  [`agent-adapters.md`](agent-adapters.md) for validation status and limits. Any other
  runner can be supplied with `--runner <command...>`; see
  [`auditor-runners.md`](auditor-runners.md). Basic mode needs only Python and, for
  history-aware diffs, Git.

The auditor receives a snapshot, not your working directory, and is expected to treat it
as read-only. Roundweft verifies the snapshot before and after an external run and
rejects a modified snapshot. Its output is validated and merged as an `ai_draft`.

## Install and first run

From a source checkout, no install is required:

```bash
python -m roundweft monitor ./my-research --agent codex
```

Or install the `roundweft` command:

```bash
python -m pip install -e .
roundweft monitor ./my-research --agent codex
```

On an interactive first run, `--agent` may be omitted: Roundweft lists detected built-in
adapters and asks which one to use. Non-interactive runs must pass `--agent <name>` or
`--runner <command...>` when a new audit is required; otherwise they exit 2 with
guidance. A no-change run can reuse the prior audit without an auditor. The selected
built-in agent label is saved in `state.json` and reused on later runs when you omit
both options. A custom runner command is not stored and must be supplied again when a
new audit is needed.

Before calling an agent, inspect the inferred timeline:

```bash
python -m roundweft monitor ./my-research --dry-run
```

A synthetic project with no audit record or round declaration file is at
[`examples/monitor-demo`](../examples/monitor-demo).

## Basic mode (no model)

When you have no auditor configured, start with Basic:

```bash
python -m roundweft monitor ./my-research --basic
```

It infers rounds, reads each round's Git commit and parent, and measures file, code,
table, and numeric changes. Rows are aligned by a declared key
(`--table-key [PATH=]COL[,COL...]`), an inferred key, or an exact-row content multiset;
pure reordering is order-only, and an unalignable table is marked `unmatched` instead of
diffed by position. It also attaches:

- `working_state`: for Git projects, staged/unstaged/non-ignored-untracked visible
  changes from `HEAD`; not added as a round.
- `since_last_run`: the current working tree compared with a local baseline saved by the
  previous Basic run, for both Git and non-Git projects. The first run establishes the
  baseline; later runs report files, code, and table/numeric changes since it.

It writes `<project>/.roundweft/basic/report.html`, `observations.json`, the baseline
under `basic/baseline/`, and per-run files, and keeps its state separate from the
semantic `state.json`/`runs/`. No model, API, network call, or prior audit is involved.
Low-confidence boundaries still require `--accept-inferred`, a pinned
`--round-strategy`, or `--rounds-file`, and exit code 2 is returned before anything
(including the baseline) is written.

**Table formats.** Table comparison reads CSV/TSV/TAB, XLSX/XLSM workbooks (first
worksheet; cached formula values; macros ignored), and Stata DTA 117/118. Caps are 5 MiB
per file, 200,000 rows, 1,000 columns, and 50 changed result tables per round; `.xls`,
ODS, Parquet, SAS, SPSS, R data, and other formats are recorded without cell-level
comparison. A stable non-numeric label column is eligible as an inferred key, keeping
long-format `statistic,value` tables comparable. Format limits, row locators, and
research-history matching rules are under
[Research history](#research-history-homepage).
The research-history lifecycle layer reports added, modified, removed, restored and
structurally deleted results on the same parsed tables, including row, column and file
additions and deletions; see [Result lifecycle](#result-lifecycle).

Basic reports objective movement rather than research meaning: a 96-row result table
with 46 changed rows is reported as that, without labels for deepening, correction,
expansion, or wasted effort. Semantic mode handles claims and those judgments. See
[`basic-mode.md`](basic-mode.md) for the observation schema and baseline storage, and
[`table-matching.md`](table-matching.md) for matching semantics, examples, and limits.
Non-Git continuous monitoring starts at the first baseline and does not fabricate
earlier history.

Goals are optional. Pass `--goals-file goals.json` on the first run (or later) to record
researcher-owned goals; omitting it on later runs keeps the prior goal set, while a
changed file triggers a full audit. A thread in the audited record may carry optional
`goal_ids` to record a goal association for review; Roundweft does not infer that
mapping semantically. See [`research-evolution.md`](research-evolution.md).

## What the first run does

1. **Infers rounds** using the methods below. `--max-rounds` defaults to 200; if Git
   history exceeds it while explicit round paths or date-stamped work directories exist,
   auto mode falls back to them with a warning.
2. **Resolves material scope and shows the snapshot scope before any agent call**, then
   snapshots the project with the `pack` checks. Credential files (`.env`, private keys,
   auth/token files, `.ssh`, `.aws`, ...) and common tool caches are excluded by
   default. `--scope-profile auto` copies small projects fully and uses the `research`
   profile for large projects: notes/code/result tables/small figures are copied within
   limits, while bulk data/archives/media and remaining candidates become an index-only
   layer with path, size, category, and reason in `pack.json`. The preflight prints
   candidate/selected/index-only counts, limits, examples, excluded sensitive files, and
   advisory research material. See [`material-scope.md`](material-scope.md) and
   [`security-and-storage.md`](security-and-storage.md).
3. **Decides reuse, incremental, or full** by comparing the current snapshot with the
   last audited snapshot (change-impact analysis). Ignored documentation/metadata and
   line-ending-only changes reuse the prior audit without calling the model; appended
   rounds with unchanged old evidence use incremental delta auditing; other
   research/cited-evidence/source/goal changes trigger a full audit. `impact.json`
   records the classification, affected claims/threads, and model-call reason. See
   [`incremental-audits.md`](incremental-audits.md).
4. **Runs the auditor when needed** in a separate task directory with the handoff, then
   validates the incoming record, snapshot integrity, project/envelope scope, protocol,
   and evidence paths, and merges it. Reuse needs no agent call; incremental merges only
   new rounds and preserves prior rounds, claims, and human records; full re-audits the
   envelope.
5. **Verifies evidence** (file hashes and locator existence, L2) and declared numeric
   assertions (L3).
6. **Writes the report** and incremental state. The offprint-style homepage opens with
   the research-history section, then the research overview (record abstract and monitor
   strip), verification state and coverage, research-evolution summary,
   evidence/monitoring attention items, and direction clues.

Nothing in the research folder is modified except the local state directory
(`.roundweft/` by default). Use `--state-dir` to keep it elsewhere. Add `.roundweft/` to
your research project's `.gitignore`; it is excluded from snapshots automatically.

### Historical round evidence (Semantic monitor)

A single current snapshot cannot tell what an earlier round contained. For Git-bound
rounds, a Semantic run materialises a read-only view of the round's selected files at
that round's commit under `runs/<run_id>/round-evidence/<round_id>/files/` and records
the binding in `round-evidence/index.json`. Views are read directly from Git blobs, so
they match committed bytes even when the host applies `core.autocrlf` to checkouts. Only
the snapshot's selected material layer is copied; index-only, excluded, hidden, and
sensitive paths are not read. Limits are 25 MiB per file, 512 MiB total, and 2,000
selected files. A round whose view cannot be materialised completely is recorded as
`available: false` and is not partially filled from the current tree.

- The auditor task contains `round-evidence.json`; `TASK.md` and `request.json` give
  each round its own `files_root`. Evidence citations and numeric assertions for a round
  are checked against that round's view, not `snapshot/files` or another round's files.
- L2/L3 resolve per round. `evidence.json` records a file hash per round and each
  locator's `evidence_scope`; `values.json` records the historical `actual`/`status` and
  a separate `current_actual`/`current_status` from the current working tree. A later
  round overwriting a file no longer changes an earlier round's historical check.
- If a Git round's historical view is unavailable, its L3 assertions are `unsupported`
  (not tested against current files), `verification_status` does not report `verified`,
  and the report shows a "历史证据不可用" notice. Rounds inferred without Git (for example
  mtime-only rounds) are labelled `current_snapshot_fallback`: their checks are
  current-state checks and the report says they do not represent the historical state.
  Uncommitted working-tree edits appear as drift, not as historical round values.
- Reuse and check-only runs verify the same historical views. Manual
  `render --project-root`, `evidence`, and `values` accept
  `--round-evidence <run>/round-evidence/index.json` to use the same binding outside
  `monitor`.

Round boundaries are still inferred. Historical binding fixes which files a round cited
and does not establish that code ran or produced a result. `basic-facts.json` remains a
current-snapshot observation.

### Historical material disclosure and privacy

Historical views can contain content that was later removed or changed in the working
tree. Local L2/L3 verification always reads those views. Sending historical originals to
an external model is a separate, explicit decision:

- By default an audit run with available Git historical views is refused before the
  runner is invoked. Pass `--allow-historical-model-access` (or set
  `ROUNDWEFT_ALLOW_HISTORICAL_MODEL_ACCESS=1`) to authorize it. Reuse, check-only,
  Basic, dry-run, and rounds without Git historical views need no flag.
- Before the call, the preflight prints the historical rounds, file counts, bytes,
  material categories (`code`, `notes-paper`, `tables`, `config-other`) and the
  sensitive-content scan summary. `history-privacy.json` stores the same audit record;
  matched values are masked. The scan covers credentials (keys/tokens/password
  assignments), personal-data indicators (emails, phone/ID patterns,
  participant/interview/consent terms), and confidentiality markers. It is
  pattern-based, not exhaustive.
- If a historical file has a finding or could not be scanned completely
  (including binary, truncated and unreadable files), sending it additionally requires
  `--allow-sensitive-history` (or `ROUNDWEFT_ALLOW_SENSITIVE_HISTORY=1`). The
  messages identify affected rounds and sample paths, including files that could not be fully scanned.
  Review names locally before sharing terminal output. A first-run refusal leaves no audit directory.
  There is currently no redacted-facts-only handoff mode; authorization sends the
  original historical files.
- Incremental audits scan only the new historical rounds that would be sent; reuse and
  check-only runs never require authorization. The external task packet contains no
  privacy scan findings.

### Research history homepage

When a Basic or Semantic run has per-round views, the report opens with "研究历程 / Research
history" before the mechanical/audit-led overview. A deterministic, model-free pass
compares adjacent historical views and the audit record:

- a **homepage digest** (`history_digest`) synthesized from the underlying round
  events: related cross-file groups, lifecycle/JSON/Markdown changes, restorations,
  model changes, structured claims/questions/parameters and narrative candidates,
  each with an evidence path/locator, candidate boundary and de-duplication
  (removed values read “became empty/missing; data missing, not deleted”);
- recent round cards: event label, date/commit, a short narrative, method or
  specification changes, numeric before/after values, newly added result tables, notes
  excerpts, result-lifecycle/related-result/restoration/model indicators when detected,
  structured claims/questions and parameter changes, narrative candidates,
  earlier-round rollback/repeated-attempt/supersession/question-persistence indicators,
  a concise "尚无法确认" line and evidence links;
- full timeline, key result changes table, newly added result tables, claim/conclusion
  evolution, structured research records (claims/questions/protocol parameters),
  before/after narrative-change candidates, and an evidence-consistency summary;
- an earlier-round comparison section ("更早轮次对照：回退、重复尝试、结果替代与问题持续") with tables for
  rollback targets, repeated attempts, chained numeric supersession and persistent
  question/hypothesis spans, each with candidate caveats and evidence locators;
- a reading-boundary block: method/specification labels come from code text patterns
  and structured protocol/config parameters; numeric changes come from parsed table
  comparisons (CSV/TSV/TAB; XLSX/XLSM first worksheet with cached formula values;
  Stata DTA 117/118), nested JSON result objects and Markdown result tables; result
  lifecycle, related groups, restoration candidates, structured records, narrative
  candidates and model events are deterministic candidates (model events are
  Python-AST-only; narrative cues are lexical); natural-language excerpts are
  candidates; code and result changes do not establish execution or generation.

Event states are separate: confirmed changes, confirmed identical selected views (only
when the view hashes match), conclusion-change candidates, rollback candidates, unknown,
and insufficient material. v0.0.16 adds candidate states with their own labels:
`historical_result_restored`, related-result groups, byte-level restoration candidates,
and static model events whose execution is not confirmed. Retraction/withdrawal language in notes (for example
"撤回此前结论"、"证据不足以支持"、"retract"、"no longer support") counts as conclusion-change evidence
even without a Conclusion heading. A changed note that mentions a conclusion but cannot
be reliably classified is shown as **结论变化候选（需核对原文）**, not as "no change".
Methods/results that return to the first-round baseline are marked **回退候选** with the
matched baseline fields; the baseline behaviour is preserved by `rollback_candidate` and
`rollback_basis`. Basic and Semantic share the extractor and event labels; Semantic adds
audit claims/verification, and Basic adds mechanical file/table detail without semantic
audit labels.

Earlier-round depth is additive: `history_version` stays `0.1`, and existing keys and
meanings are unchanged. Each round also records compact `result_state` (counts of
numeric cells read from that round's historical view) and `question_state` (detected
question/hypothesis headings or prose lines). The HTML renders the research-history
fields inside the same self-contained `.rh-` section:

- `rollback_targets` (per round): every earlier round, not only round 01, whose method
  set and/or numeric state the current round returns to. Each target has `round_id`,
  `basis` (`methods_return_to_round` and/or
  `results_match_round:<matched-value count>`), `methods_match`, `matched_values`
  (current/target/previous values and locators, capped), `method_basis` (current and
  target code lines when methods match), and evidence locators. A target needs a
  method-set return or a numeric change that moves a cell back to that target's value;
  staying on the same method does not list it. The legacy
  `rollback_candidate`/`rollback_basis` fields keep their first-round-baseline meaning.
- `repeated_attempts` (per round): an earlier non-adjacent round with the same non-empty
  method set, when the method set changed from the immediately previous round and
  results differ or are incomparable (no shared non-replication numeric key, missing
  values, or truncated state). `result_difference` records `status` (`different` or
  `incomparable`), counts, capped examples, and a short summary; `method_basis` cites
  current and target code lines. Continuous iteration of the same method and an exact
  return to the same numeric results are excluded.
- `superseded_results` (top level, mirrored per round): chain steps for the same
  `(path, row_key, field)` that changed in at least two adjacent-round comparisons.
  Steps record `previous_value` → `current_value`, `previous_change_round_id`,
  `change_index`/`change_count`, `previous_value_superseded`, whether that step's value
  was later replaced (`superseded`, `superseded_by_round_id`, `superseded_by_value`),
  initial/latest values, and current/previous locators plus `superseded_by_locator` when
  a later step exists. Replication/simulation count fields are excluded; sample fields
  are included; row-order matches stay labelled.
- `question_persistence` (per-round object or `null`, plus top-level spans): question or
  hypothesis headings/prose whose normalised text is identical for at least two
  consecutive rounds with available views, while a method, analysis-specification, or
  result change occurs strictly after the stable start. Records carry
  `stable_since_round_id`, `stable_round_count`, title/excerpt/path/locator, and
  `change_round_ids` (with method/specification/result change round ids). It measures
  text stability only.

The v0.0.16 additions are additive too: top-level `result_lifecycle`, `related_results`,
`restored_files` and `model_tracking`, and per-round `result_lifecycle`, `restored_files`,
`related_result_groups`, `model_analysis` and `model_changes`. They are described under
[Result lifecycle](#result-lifecycle), [Cross-file related-result candidates](#cross-file-related-result-candidates),
[Byte-level restoration candidates](#byte-level-restoration-candidates) and
[Python model tracking](#python-model-tracking).

The v0.0.17 additions are also additive: per-round `json_result_changes`,
`json_result_unresolved`, `new_json_results`, `deleted_json_results`,
`markdown_table_changes`, `markdown_table_unresolved`, `claims_changes`,
`claims_added`, `claims_removed`, `structured_questions`, `question_changes`,
`parameter_changes`, `parameter_added`, `parameter_removed`, `narrative_changes`,
`narrative_high_signal` and `claims_questions`; top-level `structured_research`
counts and `history_digest`. JSON results are matched by RFC 6901 pointer/dotted
field; Markdown tables are narrative mirrors and participate only in cross-file
relation targets. Structured claims/questions and protocol/config parameters are
read from files, not inferred from prose; narrative candidates carry before/after
excerpts, line locators and lexical cues. The shared HTML adds “首页要点（由底层事件
综合）”, “结构化研究记录（claims / questions / protocol）” and “研究文字变化候选
（前后文对照）”. The README's reading boundary and the validation page state the
remaining YAML/XML/LaTeX/R and supersession gaps.

Cross-round numeric comparison reads CSV/TSV/TAB (comma/tab separated; UTF-8 with
optional BOM, UTF-16 with BOM), XLSX/XLSM (first worksheet only; formulas use cached
values; macros are ignored; a formula cell without a cached value is empty), and Stata
DTA 117/118 (variable names as the header, observations as rows; missing values become
empty; value labels and display formats are ignored). v0.0.17 also reads nested JSON
result objects under `results/` (the `metrics` container, dotted field names and JSON
Pointers) and single-row GFM Markdown tables under `report/` (numeric matrix tables
only; Markdown tables never produce numeric lifecycle events). Row locators are
`row=<1-based physical line>` for delimited text (header = line 1),
`row=<1-based physical worksheet row>` for XLSX/XLSM, and
`row=<1-based observation number>` for DTA. XLSX blank rows skipped by the reader keep
their physical row numbers. Legacy `.xls`, ODS, Parquet, SAS, SPSS, R data, and other
formats are recorded without cell-level comparison. Numeric cells are compared as finite
floats with tolerance `1e-9`. Rows match by the shortest prefix of non-numeric columns
that is non-empty and unique on both sides; without such a key, rows align by position
only when the header and row count are identical (`matching="row_order"`); when the row
count differs and no key exists, only content-multiset row additions/deletions are
reported and no numeric comparison is made. This research-history key rule is separate
from Basic's observation-layer row matching (declared key, inferred key, or content
multiset; see [`table-matching.md`](table-matching.md)).

Research-history table parsing is capped at 5 MiB per file, 5,000 data rows, 100
columns, 60 table files per round, and 40 table changes. New lists are capped:
`MAX_ROLLBACK_TARGETS` 4, `MAX_TARGET_MATCHED_VALUES` 5, `MAX_REPEATED_ATTEMPTS` 4,
`MAX_REPEATED_VALUE_SAMPLES` 4, `MAX_SUPERSEDED_RESULTS` 20,
`MAX_SUPERSEDED_STEPS_PER_KEY` 8, `MAX_QUESTION_STATE_ITEMS` 40, and
`MAX_QUESTION_PERSISTENCE_SPANS` 12; rollback and repeated-attempt evidence lists are
capped at 12 per candidate. Truncation is recorded in fields, evidence limits, and
`limitations`; HTML shows the same caveats next to the tables and escapes every dynamic
string. The v0.0.16 lifecycle, related-result, restoration and model caps are stated in
the sections below; each records omitted counts in fields and `limitations`.

### Result lifecycle

The v0.0.16 research-history layer reports what happened to a result, not only cells
that were numeric on both sides. `result_lifecycle` is recorded per round and aggregated
at the top level; each event names its `type`, `path`, row/column or field where
applicable, before/after state and text, locator, `matching`, `category`, `basis`,
`certainty` and a `note`.

| Event type | Meaning |
|---|---|
| `numeric_added` | A numeric value appears: a non-numeric cell becomes numeric, or a new row/column/file contains numeric values (as a summary event). |
| `numeric_modified` | A matched cell's numeric value changed. |
| `numeric_removed` | A numeric cell became empty or a missing-value token (`NA`, `NaN`, `null`, `.`, ...); also the summary event for numbers removed with a deleted row/column/file. |
| `numeric_from_empty` | An empty or missing cell became numeric. |
| `row_added` / `row_deleted` | A row appears or disappears in a matched table. |
| `column_added` / `column_deleted` | A column appears or disappears in a changed header. |
| `file_added` / `file_deleted` | A result-table file appears, or is absent from the current view. |
| `historical_result_restored` | A numeric value returns to a value seen in an earlier non-adjacent round (candidate). |
| `indeterminate` | A numeric cell became non-numeric text (for example `0.028***`, `(0.009)` or `pending`); no removal or modification is inferred. |

Availability is separate from a real deletion. A missing historical view, unreadable
file, oversized table or read-budget limit is recorded as `material_unavailable`;
malformed table content is `parse_error`; a table absent from an available view whose
previous content cannot be parsed is recorded as `file_deleted_unparsed` with a parse
problem. Only an absent row, column or file in an available and parsed view is reported
as deleted. A numeric cell that becomes empty or `NA` is `numeric_removed` and marked as
missing data, not as a deleted result.

When the header has the same **unique** column-name set in a different order, previous
rows are aligned by column name and the normal row/numeric comparison continues
(`status="reordered_compared"`, `column_order_changed=true`); a pure reorder produces no
column events. Added, removed or duplicate columns set `status="header_changed"`,
`matching="none"` and `comparison_incomplete=true`, record column additions/deletions
and do no row-by-row numeric comparison; an unresolved `comparison_incomplete` record
is added and the narrative says so explicitly. If the stable first column is unchanged
while a column is removed, row deletion is still recorded from that first column, but
the remaining columns are not numerically compared. Matched-cell numeric events
(`numeric_modified`, `numeric_removed`, `numeric_from_empty`, and `numeric_added` from a
non-numeric cell) are one event per cell. Structural events are one event per row,
column or file and may carry a companion numeric summary event with
`numeric_value_count`, `numeric_fields` and up to six `sample_values`. The two
granularities are not additive: do not sum a deleted row's summary count and its
individual cells. Narratives and the HTML table label these structural summaries
separately (for example `随行删除的数值`, `新增列中的数值`) so they are not read as a
cell becoming empty.

`historical_result_restored` is derived after comparison: when a numeric `after` value
matches the same `(path, row_key, field)` in an earlier non-adjacent available round
within `1e-9`, an additional candidate event names the `target_round_id` and
`target_locator`. Row-order matches are marked `candidate_row_order`; the event does
not claim that the study design, protocol or conclusion returned. A field transition
from numeric to a value held in an earlier round is labelled `historical_result_restored`
by the v0.0.17 held-out contract; `empty → numeric` remains `numeric_from_empty` even if
the numeric value appeared earlier. Raw JSON/table lifecycle output can retain both the
historical candidate and the underlying `numeric_modified` for the same field; the
held-out adapter applies this precedence and the homepage digest de-duplicates them.
Consumers that count raw events directly should apply the same rule.

JSON result events use `source="json_result"`, `pointer=/metrics/...`, a dotted
`field="metrics...."` and `format="json_result"`; array elements use their index path.
Markdown table changes are kept in `markdown_table_changes` and are also mirrored into
`result_lifecycle.events` with `source="markdown_table"` for report visibility; the
v0.0.17 held-out scoring contract treats narrative tables as relation sources only,
not as numeric lifecycle events, so its adapter filters those mirrored events out.
Data-table row/column deletion events are restricted to `data/` CSV/TSV; row keys are
the first-column value. A deleted result file is `file_deleted` and is not expanded
into field-level `numeric_removed` events.

Lifecycle output is capped at 120 events per round and 240 top-level events, with up to
24 notes per round and 6 value samples per event; per-round events are retained when
the top level truncates. The HTML section renders the same events and caveats.

### Cross-file related-result candidates

`related_results` groups result observations from the same round when they share a
canonical metric name and the same before/after state and values within `1e-9`, and the
group contains at least two distinct `path` values. v0.0.17 sources include CSV/TSV
result tables (and the earlier Excel/DTA parsers), JSON result objects and single-row
Markdown report tables; metric names strip the JSON `metrics.` container but keep nested
dotted paths. v0.0.17 observation groups also support numeric→empty/missing
(`direction="removed"`) and empty/missing→numeric (`direction="added"`) as display
candidates with before/after state; they are not cross-file numeric-change matches when
one side is not numeric. The v0.0.17 held-out scoring contract counts only
`numeric → numeric` groups with the same before/after values as `cross_file_related`,
and every structured participant also receives its own base numeric event.

A group is a display candidate, not a claim that one experiment produced the changes:
equal values can come from independent analyses. Every input entry is a source;
`sources` keeps up to 24 per group, while `source_count`, `path_count` and `paths`
describe all sources. Entries are never merged into or removed from `table_changes`,
and `candidate` is always `true`. Groups are capped at 20, and truncation is recorded
in group fields, `meta` and `limitations`.

Each group carries `group_id`, `round_id`, `previous_round_id`, `metric`/`field`,
`before`/`after` and text, `before_state`/`after_state`, `direction`, `paths`,
`path_count`, `source_count`, `sources`, `sources_truncated`, `sources_omitted`,
`candidate`, `basis`, `long_format` and a caveat `note`. Per-round
`related_result_groups` mirrors the groups for that round; the report adds
“跨文件关联结果” and shows every retained source with its path, row key and locator.
For removed/added groups the HTML displays “空值/缺失（数据缺失，不是删除）” for the
missing side. When the metric is `value`/`values` and the group's row keys differ (as
in long-format `statistic,value` tables), the group is flagged `long_format=True` and
its note warns that equal numeric changes in different rows need not be the same
metric. Related groups are de-duplicated from the per-round key-change list and
lifecycle summary, but every original event remains in its own field.

### Byte-level restoration candidates

`restored_files` lists files in the current view whose bytes match an earlier
non-adjacent round and differ from the immediately previous round. A protocol-style path
(under `protocol/`, or a filename containing `protocol`, `prereg`, `analysis_plan`,
`analysis-plan`, `study_plan` or `study-plan`) is labelled `protocol`; a code or
non-result config file is labelled `code`; other restorations (including documentation
and table files) are not listed. Each entry records `round_id`, `previous_round_id`,
`path`, `kind`, `category`, `sha256`, `previous_sha256`, `target_round_id` (the latest
matching earlier round), `matching_round_ids`, a whole-file locator and a caveat note.
The list is capped at 20 files per round.

Restoration is byte equality only. It does not establish that the file was executed or
that methods, conclusions or study plans returned, and it does not suppress method or
model events for the same round; those remain separate candidates in the core history.
The v0.0.17 held-out contract sets a precedence rule (a byte-restored code/config or
protocol path suppresses method/model/parameter labels on that path for that round);
the held-out adapter applies that rule when mapping to scored events. The report adds
“文件恢复候选”.

### Python model tracking

`python_static.py` parses Python source with `ast`; `model_tracking.py` compares each
round with the previous round. Per round, `model_analysis` contains `files`,
`files_analyzed`, `files_total`, `files_skipped`, `previous_files_total`,
`defined_models`, `called_models`, `training_calls`, `prediction_calls`,
`reassignments`, `unresolved`, `uncertainties`, `events`, the event and entity omitted
counts, `suppressed_call_changes`, `execution` and a note. The top-level `model_tracking`
contains the capped event list, `events_total`, `events_omitted`, `counts`,
`rounds_with_events`, `version`, `execution` and the same note.

Event types are `model_definition_changed` (same bound class, changed constructor
parameters), `model_replaced` (the class bound to a model variable changed),
`model_call_changed` (a fit/predict-family call site invokes a different class),
`model_added`, `model_removed`, `model_call_added` and `model_call_removed`. A model
replacement merges same-round call-class changes into the replacement; seed/randomness
constructor changes (`random_state`, `random_seed`, `seed`, `rng`, `n_jobs`, `verbose`)
do not create definition changes. Each event records path, model/class, optional call,
changed parameters, before/after values, source line locator, `basis`,
`certainty: static_candidate` and `source: python_ast`.

Only `.py` files are analyzed, at most 20 per round, with changed paths first. Each file
is capped at 300,000 characters and 100,000 AST nodes; each round emits at most 24
events and each entity list keeps at most 40 items, while the top level keeps at most
120 events. Nothing is imported, executed or evaluated: `execution.confirmed` is always
`false`. There is no cross-file resolution, no R analysis and no dynamic analysis;
`getattr`/`setattr`, `eval`/`exec`, `importlib`, unknown receivers and ambiguous bindings
appear in `unresolved`/`uncertainties` instead of being inferred. “Defined” means
instantiated and bound in source; “called” means a statically resolved fit/predict-family
call; neither proves execution, and a model the analyzer did not recognize is not thereby
unused. Model events are included in round narratives, uncertainties, `evidence_refs`
and the HTML section “模型与调用（Python AST 静态分析）”.

### Research-history implementation

The HTML renderer lives in `roundweft/round_history_report.py`;
`roundweft.round_history.render_round_history_html` remains a compatibility export.
Extraction is split across `roundweft/round_history.py` (comparison, methods,
narratives and aggregation), `result_lifecycle.py`, `result_linking.py`,
`model_tracking.py` and `python_static.py` (v0.0.16), plus `json_results.py`,
`markdown_tables.py`, `structured_research.py`, `narrative_changes.py` and
`history_digest.py` (v0.0.17). Locally generated v0.0.17 Basic and Semantic reports
both use the shared renderer for the homepage digest, structured records, narrative
candidates, result lifecycle, related results, file restoration and models/calls
sections.

These fields are deterministic candidates from selected file views. They do not
establish code execution, which code produced a result, duplicate work, error, a
preferred result, or that a method, value, or wording change altered the conclusion or
its quality. Lifecycle availability problems (`material_unavailable`, `parse_error`)
mean that no comparison was made, not that a result was deleted. Model events are static
candidates from Python AST only. Activities the deterministic pass does not recognize
are listed with each validation report.

`round-history.json` is saved with each run; Semantic runs also save
`round-observations.json`. It carries `result_lifecycle`, `related_results`,
`restored_files`, `model_tracking`, `structured_research` and `history_digest` alongside
the earlier history fields, with per-round `model_analysis`, `related_result_groups`,
JSON/Markdown changes and structured/narrative records. Model audit
titles/summaries are labelled as model interpretation and secondary to the
deterministic facts. Audit sections (claims, evolution, verification, protocol, ledger)
remain below the research-history section. The retained v0.0.16 held-out evaluation
([`heldout-v016.md`](heldout-v016.md)) and the new v0.0.17 format-stratified evaluation
([`heldout-v017.md`](heldout-v017.md)) report precision, recall, format gaps and reuse
rules; r1 corpora are spent and must not be tuned against.

## Round inference

Round boundaries are reconstructed, not known. Auto mode tries:

| Order | Method | Confidence | Examples |
|---:|---|---|---|
| 1 | Explicit declaration | high | `--rounds-file rounds.json`; same shape as `init` round sources. |
| 2 | Git history with at least two commits | medium | Each commit that changes project files is treated as one round; commits are activity evidence, not confirmed research boundaries. |
| 3 | Round-like paths with at least two matches | medium | `notes/round-01.md`, `rounds/02/`, `week-3/`, `iter_4/`. |
| 4 | Top-level date-stamped work directories with at least two matches | medium | `explore_20250116_joint/`, `analysis-2025-01-16/`, `experiment_3_20250116/`. |
| 5 | A single round-like path, a single date-stamped work directory, or a single Git commit | low | Requires `--accept-inferred`. |
| 6 | Modification-date clusters | low | Requires `--accept-inferred`; last resort. |

`--round-strategy auto|git|round-paths|dated-workdirs|mtime` pins a method; a declared
`--rounds-file` still wins. With both Git history and round-like paths, auto mode uses
Git history as the chronological activity record and makes that assumption visible in
the warning and stored method. Multiple commits can form one round and one commit can
contain several rounds; use `--round-strategy round-paths` or an explicit rounds file
when Git history is not a round timeline.

If Git history exceeds `--max-rounds` (default 200), auto mode uses explicit round-like
paths or at least two date-stamped work directories with a warning; otherwise it fails.
A repo with >200 commits and round_01..round_05 therefore yields those five rounds;
`--round-strategy git --max-rounds 300` requests full Git history.

For round-like paths, markers with the same name family and number are grouped into one
round: `notes/round-04.md` and `results/round-04.csv` both belong to round 04, and
`round-04/` plus `notes/round-04.md` do as well. Unrelated conventions that only share a
number, such as `week-01` and `round-01`, remain separate rounds. The merged marker
paths are shown in the inferred round's note and become part of its round source.

Top-level directories match with a research-activity prefix (`explore`, `experiment`,
`analysis`, `run`, `step`, `trial`, `session`, `iteration`, `pilot`, `study`),
optionally followed by a sequence number and an 8-digit or dashed date. They are ordered
by date, then mtime; same-date directories with the same mtime are ambiguous and require
confirmation. A single directory is low-confidence. The heuristic ignores archive,
backup, and data directories without that prefix and does not scan agent-session
transcripts.

For Git, changed paths are relative to the project root, deleted files are excluded from
the source mapping, and a round with no surviving changed file falls back to `.` (the
whole snapshot). Renames are handled. A rewritten, reordered, or shortened timeline is
rejected; start a new timeline with a fresh `--state-dir`. Agent session transcripts are
not parsed for cross-round numeric comparison; Git history, explicit round paths,
declared rounds, and file times are the supported signals.

When inference is low-confidence and `--accept-inferred` is not set, `monitor` prints
the candidates, writes nothing, and exits 2. Confirm with:

```bash
python -m roundweft monitor ./my-research --accept-inferred --agent codex
```

or provide a declaration file:

```json
[
  {"id": "01", "paths": ["notes/round-01.md"], "note": "Pilot."},
  {"id": "02", "paths": ["notes/round-02.md", "results/main.csv"], "note": "Follow-up."}
]
```

```bash
python -m roundweft monitor ./my-research --rounds-file rounds.json --agent codex
```

## State, reports, and incremental runs

Default layout:

```text
<project>/.roundweft/
  state.json                  project, inferred rounds, researcher goals, preferred agent, run history
  report.html                 atomically updated copy of the latest report
  objects/                    content-addressed store for unchanged snapshot files
  retention.json              retention policy and pruned-snapshot records (after pruning)
  basic/                      Basic mode's separate report/observations, baseline/, and runs/
  runs/0001/
    snapshot/                 pack.json and files/
    draft.json                unlabeled envelope used for the audit
    task/                     handoff, TASK.md, basic-facts.json, incoming.json (fresh audits only)
    audit.json                validated merged audit
    evidence.json             L2 manifest
    values.json               L3 report
    impact.json               change-impact decision/classification and ignored/relevant files
    basic-facts.json          model-free facts from this exact snapshot (audit/reuse runs; omitted in check-only)
    round-evidence/           per-round historical views and index.json (Git-bound rounds)
    history-privacy.json      historical-material preflight, scan summary, and authorization record
    round-observations.json   observations used by the research-history brief
    round-history.json        deterministic research-history brief (lifecycle, related results, restoration, model tracking)
    report.html               immutable per-run report
    run.json                  run metadata, inference, drift, and verification summary
  runs/0002/ ...
```

On a fresh audit, the runner receives current-snapshot facts in `task/basic-facts.json`,
identified by the request and `ROUNDWEFT_BASIC_FACTS`; previous-snapshot comparisons
stay local. Review the selected files before invoking an agent. Snapshot scoping does
not sandbox the agent process.

The report distinguishes observed facts, rule matches and agent interpretations. It
preserves disagreements for review. A dry run writes nothing. Check-only runs leave
Basic facts artifacts and the Basic baseline untouched.

Each run keeps its own snapshot, audit, verification JSON, and report. Earlier reports
are preserved; the stable `report.html` points at the latest successful report. A failed
runner leaves state, earlier reports, and the stable report unchanged; its run directory
may remain for diagnosis and is skipped when allocating the next run number.

On a later invocation:

| Situation | Behavior |
|---|---|
| No snapshot, round, or source change, and no `--force` | Reuse the prior audit; do **not** call the agent. Still verify and write a new report/run. |
| Only recognized unmonitored docs/metadata or line-ending-only changes | Reuse the prior audit; **no model call**; ignored changes and reasons are disclosed in `impact.json`/report. Newly added review terms are shown as documentation-risk warnings; a **high** signal plus `--reaudit-risky-docs` forces a full audit instead. |
| New rounds appended with unchanged old evidence/sources (ignorable docs changes allowed) | Incremental delta audit; prior rounds/claims/human records preserved. |
| New rounds plus changed/removed prior files or new files under an old round source | Re-audit the whole envelope. Previous reports remain. |
| A file changes without a new round | Run a fresh audit of the envelope; report changed files and affected rounds. |
| Goals changed via `--goals-file` | Full re-audit against the new goal set. Omitting `--goals-file` keeps prior goals. |
| `--force` | Run a full fresh audit even when nothing changed or incremental reuse would be possible. |
| `--check-only` | No agent call. Re-verify current files against the last audit; new rounds are an error. |

Check-only is the low-cost way to test whether existing evidence still supports the last
audit's numeric claims:

```bash
python -m roundweft monitor ./my-research --check-only
```

It exits 1 if verification fails or evidence drift requires a new audit, while still
writing a new report under `runs/`. The report marks `needs re-audit` and lists changed
files and affected rounds. Append `--runner` only as the final option: it consumes the
remaining arguments.

### Incremental audit rules

Incremental mode is append-only:

- it requires a prior validated audit, at least one newly appended round, all prior
  snapshot files unchanged, no new file under an old round source, unchanged old round
  sources, and no `--force`;
- the agent receives `previous-audit.json`, `delta-context.json` (prior claims with
  latest states), a new-round-only `base-audit.json`, and the full snapshot;
- it returns a strict delta containing only new rounds and any new threads/claims.
  Merged prior rounds are not relabelled; prior calibrations/blind reviews are kept, and
  the combined record returns to `review.status = ai_draft` because the new rounds have
  not been human-reviewed;
- the full audit is still re-validated and L2/L3 verification still runs over the whole
  snapshot. A failed delta is an error, not an automatic second model call; rerun with
  `--force` for a full audit.
- documentation/line-ending changes that leave old rounds and cited evidence untouched
  may accompany a new round; `--strict-impact` disables that shortcut and forces a full
  audit on any changed snapshot file. `--reaudit-risky-docs` forces a full audit when
  newly added documentation lines match the review-term signals (for example a README
  saying that a baseline conclusion is withdrawn because of sample leakage).

See [`incremental-audits.md`](incremental-audits.md) for the full classification table
and limitations.

## Report and exit codes

The report uses a print-offprint / research-dossier visual language rather than a
dashboard. Below the research-history section, the homepage shows:

- **研究概况** — an extractive narrative of recent round titles/summaries and claim changes
  (labelled as a structured-record summary), plus counts, dominant labels, recent
  rounds, claim uncertainty, and changes since the previous monitor run;
- **研究演化摘要** — recorded claim-state counts, recent changes, thread activity,
  goal-mapping availability, and a compact no-state-change caveat. The full `研究演化`
  section has claim timelines, thread co-occurrence, convergence series, goal
  association, and repetition candidates. See
  [`research-evolution.md`](research-evolution.md);
- **核验状态** — L2 locator counts, L3 passed/failed groups and assertions, round-level L3
  coverage, hard failures with expected/actual values and round links, and evidence
  drift / whether a new audit is needed;
- **需要关注** — evidence conflicts, re-audit/drift, claim uncertainty, verification
  coverage gaps, and monitoring/scope uncertainty, including unmapped documentation that
  gained review terms (marked as not re-audited, not a semantic verdict). The panel
  reports evidence and monitoring exceptions rather than research priorities;
- **方向与收敛线索** — structural clues such as main threads, recorded activity concentration,
  and expansion-heavy stretches. They are structural clues, not a quality score, truth
  claim, recommendation, or stagnation verdict.
- **监测变化与材料范围** — when present: why the model was/was not called, which rounds/claims
  were reused or affected, and candidate/selected/index-only material counts.

The existing detailed sections follow below. L2 checks location existence and L3 checks
the declared numeric relation, not the scientific judgment; a report generated without
verification says **not run**.

`monitor` exit codes:

| Code | Meaning |
|---:|---|
| 0 | Run completed; verification did not fail and did not require a new audit. Coverage can still be partial; read the report. |
| 1 | Verification hard failure, evidence drift requiring re-audit, or operational/auditor failure. A report is written for completed runs. |
| 2 | Round inference needs confirmation (nothing written), or no auditor was configured for a non-interactive run. |

Basic `monitor --basic` uses code 2 only for round-inference confirmation and code 1 for
operational failures; it needs no auditor.

## Scope and limits

- **Model-dependent judgments.** Round effects, claims, and interpretations come from
  the external auditor. L2 confirms a location and L3 a declared numeric relation, not
  the scientific judgment (L4); labels remain `ai_draft` until human review.
- **Table formats.** CSV/TSV/TAB, XLSX/XLSM (first worksheet only; cached formula
  values; macros ignored), and Stata DTA 117/118 (value labels and display formats
  ignored). Other formats are recorded without cell-level comparison; caps and row
  locators are under [Basic mode](#basic-mode-no-model) and
  [Research history](#research-history-homepage). A changed header records column
  additions/deletions only and skips row comparison.
- **Research-history signals.** Method labels, rollback targets, repeated attempts,
  superseded results, question persistence, result lifecycle events, related-result
  groups, file restoration candidates, repetition, and documentation signals are
  deterministic candidates from selected views. They do not establish research quality,
  causal validity, or which code ran.
- **Static Python model tracking.** `model_analysis`/`model_tracking` parse `.py` files
  with `ast` only. They do not import or execute code, resolve cross-file references,
  analyze R, or classify dynamic constructs (`getattr`/`setattr`, `eval`/`exec`,
  `importlib`, ambiguous receivers); those stay in `unresolved`/`uncertainties`.
  `execution.confirmed` is always `false`. The per-round 20-file/24-event caps, the
  120-event top-level cap and the 40-entity list caps can truncate large repositories.
- **Historical evidence and privacy.** Git-bound rounds verify each round's selected
  files at its commit; non-Git or unavailable views use labelled current-snapshot
  fallback. Historical binding does not establish execution. Sending historical
  originals needs explicit authorization; preflight is a warning, path rules can miss
  secrets, and snapshot scope is not an OS sandbox.
- **Product boundary.** No progress score, priority ranking, next-step recommendation,
  or peer-review substitute.

## Cost and privacy

No-change runs reuse the prior audit, so repeated monitoring avoids repeated model
calls. New-round append-only change sets can use incremental delta auditing; a
changed/removed old file or an added file inside an old round source still triggers a
full-envelope audit. Snapshots use the content-addressed object store, so unchanged
files are shared rather than copied for each run; use `--no-dedup` to keep independent
copies. See [`security-and-storage.md`](security-and-storage.md).

Built-in adapters send the snapshot to the selected agent CLI and its configured model
provider. Roundweft itself makes no network calls. Set adapter limits in the environment
and monitor only material you are authorized to share. See
[`agent-adapters.md`](agent-adapters.md) and
[`security-and-storage.md`](security-and-storage.md).

Use `roundweft storage <project>` (and `--verify`, `--gc`, `--prune-keep N`) to inspect
state cost, verify retained history, reclaim orphan objects, or prune old snapshot file
contents while keeping audit/report metadata. `monitor --verify-history` checks
historical integrity before a new run. See
[`security-and-storage.md`](security-and-storage.md).
