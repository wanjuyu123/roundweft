# Basic mode: model-free mechanical observation

`roundweft monitor <project> --basic` produces a useful, inspectable research
monitoring report **without a model, an API key, a subscription, or a prior
audit**. It reads the project (and Git history when available), measures what
changed, and writes a self-contained offline HTML report plus the structured
observation record used to build it.

Basic is deliberately narrower than the semantic `monitor` path. It reports
**mechanical observations**, not research meaning: it does not decide whether a
round is a deepening, a correction, an expansion, or wasted effort, and it does
not infer unmarked claims or scientific progress. It does extract and compare
**explicitly labelled** research questions, hypotheses, methods, conclusions,
and evidence citations in Markdown/plain-text headings or fields (English and
Chinese), preserving the original text so a reader can check what changed.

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
| Data and result tables | CSV/TSV/TAB row and column counts before/after; matched, added, and removed records; changed rows and fields; order-only and unmatched warnings. |
| Numeric change | For reliably aligned rows only: changed values, mean/median before and after, direction, and minimum/maximum delta. |
| Explicit statements | Clearly labelled research questions, hypotheses, methods, conclusions, and evidence citations (Markdown/plain-text headings or fields, English/Chinese), aligned by unique stable id or unique context across Git adjacent versions, the working tree, and the local baseline. Shows added/modified/removed/unknown/not_compared entries with before/after text, relative path, line, version, reason, and rule source. |
| Current working state | On a Git project, staged/unstaged/non-ignored-untracked visible changes from `HEAD` to the working tree. This is not added as a round. |
| Since last run | A continuous local baseline, updated after each successful run; reports files, code, and table/numeric changes since the previous Basic run for Git **and non-Git** projects. |
| Repetition candidates | Rounds with no file changes, documentation-only changes, no research artifacts, exact duplicate changed content, or repeated changed-file sets. Candidates with explanations, not a stagnation verdict. |
| Research history | The same deterministic research-history section as the Semantic report: recent-round cards, full timeline, method/specification changes, key numeric before/after values (including long-format `statistic,value` tables), new result tables, natural-language note excerpts, retraction/conclusion candidates, rollback candidates, and evidence-consistency scope. No audit model, claims, or verification labels are invented in Basic. |
| Scope and limits | Round-inference method/confidence and explicit limitations for anything that could not be compared. |

The report states that no semantic layer is included. Basic never emits the
audit vocabulary (`deepen`, `correct`, `expand`, `maintain`, `spin`, `unclear`)
and never assigns a progress score.

Basic builds local per-round Git views for the research-history section using the
same deterministic extractor as the Semantic path, and displays the section at the
top of the report before the mechanical summary. The section is optional in the
renderer: old observation records and the public offline demo without round views
keep their previous markup. Unrecognized text is reported as a candidate (for
example "结论变化候选（需核对原文）") rather than being asserted as unchanged;
only identical selected views are described as unchanged within that scope.

The report opens with a short reading note about confirmed numeric changes and
the most recent rounds, rather than repeating product-boundary statements across
the page. Record metadata and statistical definitions are available in a
collapsible panel; the detailed timeline, current working state, baseline
comparison, repetition candidates, explicit-statement changes, and limits remain
explicit sections. New statement/fact surfaces use bilingual Chinese/English
labels; the rest of the local report is Chinese-first with some English labels.

![Basic mode report for a synthetic three-round study](assets/basic-report-demo.png)

The screenshot is a top crop from a synthetic project (invented numbers) showing
the report layout, key matching, and matching warnings. The full synthetic offline
report at [`demo/index.html`](demo/index.html) also shows the current-working-state
and since-last-run views. The real public regression numbers are reported below.

## What Basic does not do

- It does not understand the scientific meaning of a change. A result table can
  change without the claim changing in a meaningful way, and a truthful claim
  can change without any file changing in an obvious way.
- It does not parse unmarked prose, tables, PDFs, or arbitrary semantics. Its
  explicit-statement extractor handles only clearly labelled Markdown/plain-text
  headings or fields, and its rules only recognise explicit wording/identifiers
  (hypothesis polarity, conclusion support wording with negation handling,
  method tokens, table/figure citation targets); rule output is not a truth or
  quality judgment.
- It does not verify that an interpretation of a number is correct. It verifies
  only that the recorded values differ as measured. Semantic correctness is L4
  and is not automated.
- It does not use row position as record identity. If no reliable key exists and
  row contents differ, it reports `unmatched` and warns instead of claiming
  numeric change (see [`table-matching.md`](table-matching.md)).
- It does not compare unsupported formats. XLSX workbooks, PDFs, and other
  binary formats are listed as changed files but not diffed cell-by-cell; the
  report says so in its limitations.
- It does not reconstruct rounds that predate the first local baseline. Non-Git
  projects get continuous monitoring from the first Basic run onward, not
  invented historical rounds.
- It does not provide research advice, priorities, or a judgment that a project
  is stalled, drifting, or worth continuing.
- It does not call an external command or model. The only optional dependency is
  Git; without Git it uses an inventory and the local baseline.

## Modes and the shared observation layer

v0.0.14 implements the deterministic observation layer and the optional semantic layer:

| Capability | Basic (`monitor --basic`) | Semantic (`monitor --agent/--runner`) |
|---|:---:|:---:|
| File, code, and Git-history monitoring | ✓ | ✓ |
| Result-table numeric change with row matching | ✓ | ✓ (via Basic facts / L3) |
| Explicit labelled statement comparison | ✓ | ✓ (same-snapshot Basic facts) |
| Continuous local baseline / working state | ✓ | snapshot audit baseline |
| Offline visual report | ✓ | ✓ |
| Agent claim/effect judgments | — | ✓ (model-dependent) |
| External model required | no | one |

Basic does not require a model and remains independent. The optional semantic
path now derives `basic-facts.json` from the exact snapshot being audited,
validates its project/envelope/version, snapshot fingerprint, material-scope
fingerprint and manifest paths, and passes it in the auditor handoff. The
semantic report separates directly checkable facts, rule-identified explicit
statement findings, and agent interpretations, and retains conflicts without
adjudicating them. It still relies on the external auditor for claim and effect
judgments and does not parse arbitrary prose.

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

## Real regression: round 09 of `sensitivity-for-did`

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
presents these as historical numeric observations with no interpretation of what
they mean for the research claims. That is the appropriate boundary: the data
movement is independently observable; whether it constitutes progress is a
semantic question.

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
      run.json                  run metadata (model_calls: 0), workspace summary
    runs/0002/ ...
```

The report's sections are: summary; historical numeric change; round timeline;
current working state; since last run; repetition candidates; method and limits.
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
  observed changes and are not written into the baseline. This is a safety net,
  not a guarantee (unusual secret names can be missed).
- The local baseline stores SHA-256 hashes/sizes for up to 2,000 visible files and
  copies content for selected files only: CSV/TSV/TAB tables up to 5 MiB and text
  code/config/research_record files up to 1 MiB, with at most 1,000 objects and
  32 MiB of copied content. Other visible files are tracked by hash only. Hidden,
  machinery, default-sensitive, and state paths are excluded; files larger than
  32 MiB are not hashed. Limits and omissions are recorded as limitations.
- The baseline is a **previous-run comparison aid, not an archive**. Remove
  `<state>/basic/baseline/` to discard it; the next Basic run starts a new
  baseline and cannot compare with the discarded one. Treat `.roundweft/` like
  private project state and exclude it from external sharing and Git commits.
- Review reports before sharing them: they may contain file paths, table field
  names, and numeric values from the research project.

## Known limits

- Reliable numeric change requires a declared or inferred record key. A table
  with no reliable key is not compared by position; if its row multiset differs,
  it is reported `unmatched` with warnings, and numeric change is not claimed.
  Composite inference is heuristic and bounded; unusual tables should use
  `--table-key`.
- Non-Git history begins at the first local baseline. Basic cannot reconstruct
  rounds or numeric changes that predate it, and a single baseline is retained
  (not a full local version history).
- Git working state compares `HEAD` with tracked/staged/non-ignored-untracked
  visible files. Files ignored by Git are still captured by the local baseline
  but are not shown as Git working-state changes.
- It diffs CSV/TSV/TAB only; headers must match exactly. It is not a statistical
  replication test, and numeric equivalence does not prove semantic equivalence.
- Repetition detection is heuristic and limited to the signals listed above.
  Exact duplicate content and repeated file sets do not establish "spin"; they
  are prompts to look.
- It does not parse unmarked prose or arbitrary semantics, infer claims from
  ordinary sentences, or perform cross-model checks. Explicit labelled
  statement extraction is limited to the Markdown/plain-text headings/fields
  documented above. The documentation-risk warning lives in the semantic
  monitor path (see [`incremental-audits.md`](incremental-audits.md)), not in
  Basic.
- A previous baseline without stored text copies for a changed text file
  reports statement comparison as `not_compared` (`historical_text_unavailable`)
  rather than unchanged. Truncated/oversized or unsafe paths are similarly
  `not_compared` with reasons.
- The public round-09 case is one real regression,
  not evidence of general accuracy.

The Basic report shares the printed offprint visual family of the audit report
but is its own document: a field ledger of measured differences, with
mechanical-observation labels, matching warnings, workspace/baseline views,
section anchors, print styles, and mobile layout. It contains no external fonts,
scripts, images, or URLs.
