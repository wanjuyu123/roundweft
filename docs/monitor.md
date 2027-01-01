# Monitor an existing research project

`roundweft monitor` is the shortest path from an ordinary research folder to an
evidence-linked report. It does not require a pre-written audit JSON. It infers a
timeline, calls a separate-context external auditor, validates and imports the result,
runs L2/L3 verification, and writes a report. Re-running it picks up new rounds or
changed files without re-initializing the project.

Roundweft has two monitoring modes that share the same project folder and round
inference but write separate outputs:

- **Basic** (`--basic`) is model-free. It compares Git history and result tables with
  key-aware row matching, tracks current Git working-state changes and a continuous
  local baseline (including for non-Git folders), and writes a mechanical-observation
  report with no semantic labels. It needs no agent, API, login, or prior audit. See
  [`basic-mode.md`](basic-mode.md) and [`table-matching.md`](table-matching.md).
- **Semantic** (the default, described in this guide) asks a separate-context auditor
  to populate claims and round effects, then verifies its citations and declared
  numeric assertions. Its judgments remain dependent on the external model.

## Requirements

- Python 3.11 or newer. There are no runtime third-party dependencies.
- An external auditor **for the semantic mode**. Built-in adapters exist for `codex`, `claude-code`, `gemini`, and
  `deepseek-harness`; each needs its own CLI and working authentication. Run
  `roundweft agents` to see what is installed, and see
  [`agent-adapters.md`](agent-adapters.md) for validation status and limits. Any other
  runner can be supplied with `--runner <command...>`; see
  [`auditor-runners.md`](auditor-runners.md).
  Basic mode needs only Python and, for history-aware diffs, Git.

The auditor is given a snapshot, not your working directory, and is expected to treat
it as read-only. Roundweft verifies the snapshot before and after an external run and
rejects a modified snapshot. Its output is validated and merged; it is still an
`ai_draft`, not certified truth.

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

On an interactive first run, `--agent` may be omitted: Roundweft lists detected
built-in adapters and asks which one to use. Non-interactive runs must pass
`--agent <name>` or `--runner <command...>` when a new audit is required; otherwise
they exit 2 with guidance. A no-change run can reuse the prior audit without an
auditor.
The selected built-in agent label is saved in `state.json` and reused on later runs
when you omit both options. A custom runner command is not stored and must be supplied
again when a new audit is needed.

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

It infers rounds, reads each round's Git commit and parent, and measures file,
code, table, and numeric changes. Rows are aligned by a declared key
(`--table-key [PATH=]COL[,COL...]`), an inferred key, or an exact-row content
multiset; pure reordering is order-only, and an unalignable table is marked
`unmatched` rather than diffed by position. It also attaches:

- `working_state`: for Git projects, staged/unstaged/non-ignored-untracked visible
  changes from `HEAD`; not added as a round.
- `since_last_run`: the current working tree compared with a local baseline saved by
  the previous Basic run, for Git and non-Git projects. The first run establishes the
  baseline; later runs report files, code, and table/numeric changes since it.

It writes `<project>/.roundweft/basic/report.html`, `observations.json`, the baseline
under `basic/baseline/`, and per-run files, and never creates or reads the semantic
`state.json`/`runs/`. No model, API, network, or prior audit is involved.
Low-confidence boundaries still require `--accept-inferred`, a pinned
`--round-strategy`, or `--rounds-file`, and exit code 2 is returned before anything
(including the baseline) is written.

Basic reports objective movement only. It does not decide whether a round is a
deepening, correction, expansion, or wasted effort, and it does not extract
claims. A 96-row result table in which 46 rows changed can be reported as exactly
that without interpreting whether the research progressed. See
[`basic-mode.md`](basic-mode.md) for the observation schema and baseline storage,
and [`table-matching.md`](table-matching.md) for matching semantics, examples, and
limits (CSV/TSV/TAB only; non-Git continuous monitoring starts at the first
baseline rather than fabricating historical rounds).

Goals are optional. Pass `--goals-file goals.json` on the first run (or later) to
record researcher-owned goals; omitting it on later runs keeps the prior goal set,
while a changed file triggers a full audit. A thread in the audited record may
carry optional `goal_ids` to record a goal association for review; Roundweft does
not infer that mapping semantically. See
[`research-evolution.md`](research-evolution.md).

## What the first run does

1. **Infers rounds** using the methods below. `--max-rounds` defaults to 200; if Git
   history exceeds it while explicit round paths or date-stamped work directories
   exist, auto mode falls back to them with a warning.
2. **Resolves material scope and shows the snapshot scope before any agent call**,
   then snapshots the project with the `pack` checks. Credential files (`.env`,
   private keys, auth/token files, `.ssh`, `.aws`, ...) and common tool caches are
   excluded by default. `--scope-profile auto` copies small projects fully and uses
   the `research` profile for large projects: notes/code/result tables/small figures
   are copied within limits, while bulk data/archives/media and remaining candidates
   become an index-only layer with path, size, category, and reason in
   `pack.json`. The preflight prints candidate/selected/index-only counts, limits,
   examples, excluded sensitive files, and advisory research material. See
   [`material-scope.md`](material-scope.md) and
   [`security-and-storage.md`](security-and-storage.md).
3. **Runs the auditor** in a separate task directory with the handoff, then validates
   the incoming record, snapshot integrity, project/envelope scope, protocol, and
   evidence paths. When only new rounds were appended, prior snapshot files and old
   round-source paths are unchanged, and no added file lies under an old round source,
   an incremental delta audit can reuse prior rounds/claims; otherwise it re-audits the
   envelope. See [`incremental-audits.md`](incremental-audits.md).
4. **Decides reuse/incremental/full** by comparing the current snapshot with the last
   audited snapshot (change-impact analysis). Ignored documentation/metadata and
   line-ending-only changes reuse the prior audit without calling the model;
   appended rounds with unchanged old evidence use incremental delta auditing; other
   research/cited-evidence/source/goal changes trigger a full audit. `impact.json`
   records the classification, affected claims/threads, and model-call reason.
   See [`incremental-audits.md`](incremental-audits.md).
5. **Verifies evidence** (file hashes and locator existence, L2) and declared numeric
   assertions (L3).
6. **Writes the report** and incremental state. The offprint-style homepage opens with
   an extractive record abstract, research-evolution summary, monitor strip, then
   verification state and coverage, evidence/monitoring attention items, and
   direction clues.

Nothing in the research folder is modified except the local state directory
(`.roundweft/` by default). Use `--state-dir` to keep it elsewhere. Add `.roundweft/`
to your research project's `.gitignore`; it is excluded from snapshots automatically.

### Historical round evidence (Semantic monitor)

A single current snapshot cannot tell what an earlier round contained. For Git-bound
rounds, a Semantic run therefore materialises a read-only view of the round's selected
files at that round's commit under `runs/<run_id>/round-evidence/<round_id>/files/` and
records the binding in `round-evidence/index.json`. The views are read directly from
Git blobs, so they match the committed bytes even when the host applies
`core.autocrlf` to checkouts. Only the snapshot's selected material layer is copied
(never index-only, excluded, hidden, or sensitive paths). Limits are 25 MiB per file,
512 MiB total, and 2,000 selected files; a round whose view cannot be materialised
completely is recorded as `available: false` rather than partially filled from the
current tree.

- The auditor task contains `round-evidence.json`; `TASK.md` and `request.json` give
  each round its own `files_root`. Evidence citations and numeric assertions for a
  round are checked against that round's view, never against `snapshot/files` or
  another round's files.
- L2/L3 resolve per round. `evidence.json` records a file hash per round and each
  locator's `evidence_scope`; `values.json` records the historical
  `actual`/`status` and a separate `current_actual`/`current_status` from the current
  working tree. A later round overwriting a file no longer changes an earlier round's
  historical check.
- If a Git round's historical view is unavailable, its L3 assertions are
  `unsupported` (never tested against current files), `verification_status` does not
  report `verified`, and the report shows a "历史证据不可用" notice. Rounds inferred
  without Git (for example mtime-only rounds) are labelled
  `current_snapshot_fallback`: their checks are current-state checks and the report
  says they do not represent the historical state. Uncommitted working-tree edits
  appear as drift, not as historical round values.
- Reuse and check-only runs verify the same historical views. Manual
  `render --project-root`, `evidence`, and `values` accept
  `--round-evidence <run>/round-evidence/index.json` to use the same binding outside
  `monitor`.

Round boundaries are still inferred, and historical binding does not prove that code
was executed or that a result was generated by that code. `basic-facts.json` remains a
current-snapshot observation and is not round-by-round history.

### Historical material disclosure and privacy

Historical views can contain content that was later removed or changed in the working
tree. Local L2/L3 verification always reads those views. Sending historical originals
to an external model is a separate, explicit decision:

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
- If any historical file has a finding, sending it additionally requires
  `--allow-sensitive-history` (or `ROUNDWEFT_ALLOW_SENSITIVE_HISTORY=1`). The
  refusal/authorization messages list paths and categories, never raw secret values.
  There is currently no redacted-facts-only handoff mode; authorization sends the
  original historical files.
- Incremental audits scan only the new historical rounds that would be sent; reuse and
  check-only runs never require authorization. The external task packet contains no
  privacy scan findings.

### Research history homepage

When a Basic or Semantic run has per-round views, the report opens with
"研究历程 / Research history" before the mechanical/audit-led overview. A
deterministic, model-free pass compares adjacent historical views and the audit
record:

- recent round cards: event label, date/commit, a short narrative, method or
  specification changes, numeric before/after values, newly added result tables, notes
  excerpts, a concise "尚无法确认" line and evidence links;
- full timeline, key result changes table, newly added result tables, claim/conclusion
  evolution, and an evidence-consistency summary;
- a reading-boundary block explaining that method/specification labels come from code
  text patterns, numeric changes from CSV/TSV cell comparison, natural-language
  excerpts are candidates rather than verified semantics, and code/result changes do
  not prove execution or generation.

Event states are deliberately separated: confirmed changes, confirmed identical
selected views (only when the view hashes match), conclusion-change candidates,
rollback candidates, unknown, and insufficient material. Retraction/withdrawal
language in notes (for example "撤回此前结论"、"证据不足以支持"、"retract"、
"no longer support") is detected as conclusion-change evidence even without a
Conclusion heading; a changed note that mentions a conclusion but cannot be
reliably classified is shown as **结论变化候选（需核对原文）**, not as "no change".
Methods/results that return to the first-round baseline are marked **回退候选**
with the matched baseline fields; this is a pattern-based candidate, and the system
does not assume that the conclusion or notes rolled back too. Basic and Semantic
use the same extractor and event labels; Semantic adds audit claims/verification,
Basic adds mechanical file/table detail and never invents audit labels.

`round-history.json` and `round-observations.json` are saved with the run. Model audit
titles/summaries are labelled as model interpretation and are secondary to the
deterministic facts. The audit sections (claims, evolution, verification, protocol,
ledger) remain available further down the report. The deterministic pass does not
understand research quality, causal validity, or the semantic meaning of arbitrary
prose; the still-unrecognized activities are listed with each validation report.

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

`--round-strategy auto|git|round-paths|dated-workdirs|mtime` pins a method. A declared
`--rounds-file` still wins. When both Git history and round-like paths are present,
auto mode uses Git history because commits provide an explicit chronological activity
record, not because they are known to be true research rounds; the warning and the
stored method make that assumption visible. Multiple commits can belong to one round
and one commit can contain several rounds. Use `--round-strategy round-paths` or an
explicit rounds file when the Git history is not a round timeline.

If Git history exceeds `--max-rounds` (default 200), auto mode does not fail when
explicit round-like paths or at least two date-stamped work directories exist: it
uses that explicit structure and adds a warning. A repo with >200 commits and
round_01..round_05 directories therefore yields those five rounds by default;
`--round-strategy git --max-rounds 300` can still be requested explicitly.

For round-like paths, markers with the same name family and number are grouped into
one round: `notes/round-04.md` and `results/round-04.csv` both belong to round 04, and
`round-04/` plus `notes/round-04.md` do as well. Unrelated conventions that merely share
a number, such as `week-01` and `round-01`, remain separate rounds. The merged marker
paths are shown in the inferred round's note and become part of its round source.

Date-stamped work directories are matched only at the project's top level and only
with a research-activity prefix (`explore`, `experiment`, `analysis`, `run`, `step`,
`trial`, `session`, `iteration`, `pilot`, or `study`, optionally followed by a
sequence number and an 8-digit or dashed date). They are ordered by date, then by
directory modification time for directories sharing a date. If same-date directories
also share an mtime (for example after copying a tree), the order is considered
ambiguous and requires confirmation. A single directory is also low-confidence. This
heuristic deliberately ignores archive, backup, and data directories without a
research-activity prefix; it does not scan agent-session transcripts.

For Git, changed paths are taken relative to the project root, deleted files are
excluded from the source mapping, and a round with no surviving changed file falls
back to `.` (the whole snapshot). Renames are handled. A rewritten, reordered, or
shortened timeline is an error: Roundweft starts a new timeline only with a fresh
`--state-dir`, rather than silently relabelling old rounds. Agent session transcripts
are not parsed for cross-round numeric comparison in v0.0.14; Git history, explicit round paths, declared rounds, and file
times are the supported signals.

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
    report.html               immutable per-run report
    run.json                  run metadata, inference, drift, and verification summary
  runs/0002/ ...
```

On a fresh audit, the runner receives facts derived from the current selected
snapshot in `task/basic-facts.json`. The request and `ROUNDWEFT_BASIC_FACTS`
identify this file. Comparisons with the previous snapshot stay in the local
report and run record. Check the selected files before invoking an external
agent. Snapshot scoping does not sandbox the agent process.

The report distinguishes observed facts, rule matches and agent interpretations.
It preserves disagreements for review. A dry run writes nothing. Check-only
runs do not write a Basic facts artifact or update the Basic baseline.

Each run directory preserves its own snapshot, audit, verification JSON, and report.
An earlier report is never overwritten. The stable `report.html` points at the latest
successful report; a failed runner leaves state, earlier reports, and the stable
report unchanged. A failed run directory may remain for diagnosis and is skipped when
allocating the next run number.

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

Check-only is the low-cost way to test whether existing evidence still supports the
last audit's numeric claims:

```bash
python -m roundweft monitor ./my-research --check-only
```

It exits 1 if verification fails or evidence drift requires a new audit, while still
writing a new report under `runs/`. The report marks `needs re-audit` and lists changed
files and affected rounds. Do not append `--runner` before a separate option: `--runner`
consumes the remaining arguments.

### Incremental audit rules

Incremental mode is deliberately narrow and append-only:

- it requires a prior validated audit, at least one newly appended round, all prior
  snapshot files unchanged, no new file under an old round source, unchanged old round
  sources, and no `--force`;
- the agent receives `previous-audit.json`, `delta-context.json` (prior claims with
  latest states), a new-round-only `base-audit.json`, and the full snapshot;
- it returns a strict delta containing only new rounds and any new threads/claims.
  Merged prior rounds are not relabelled; prior calibrations/blind reviews are kept,
  and the combined record returns to `review.status = ai_draft` because the new rounds
  have not been human-reviewed;
- the full audit is still re-validated and L2/L3 verification still runs over the whole
  snapshot. A failed delta is an error, not an automatic second model call; rerun with
  `--force` for a full audit.
- documentation/line-ending changes that do not affect old rounds or cited evidence
  may accompany a new round; `--strict-impact` disables that shortcut and forces a
  full audit on any changed snapshot file. `--reaudit-risky-docs` forces a full
  audit when newly added documentation lines match the review-term signals (for
  example a README saying that a baseline conclusion is withdrawn because of
  sample leakage).

See [`incremental-audits.md`](incremental-audits.md) for the full classification
table and limitations.

## Report and exit codes

The report uses a print-offprint / research-dossier visual language rather than a
dashboard, and its homepage shows:

- **研究概况** — an extractive narrative of recent round titles/summaries and claim
  changes (labeled as a structured-record summary), plus counts, dominant labels,
  recent rounds, claim uncertainty, and changes since the previous monitor run;
- **研究演化摘要** — recorded claim-state counts, recent changes, thread activity,
  goal-mapping availability, and a compact no-state-change caveat. The full
  `研究演化` section has claim timelines, thread co-occurrence, convergence series,
  goal association, and repetition candidates. See
  [`research-evolution.md`](research-evolution.md);
- **核验状态** — L2 locator counts, L3 passed/failed groups and assertions, round-level
  L3 coverage, hard failures with expected/actual values and round links, and evidence
  drift / whether a new audit is needed;
- **需要关注** — evidence conflicts, re-audit/drift, claim uncertainty, verification
  coverage gaps, and monitoring/scope uncertainty only, including unmapped
  documentation that gained review terms (explicitly marked as not re-audited and not
  a semantic verdict). It is not a recommendation or research-priority engine;
- **方向与收敛线索** — structural clues such as main threads, recorded activity
  concentration, and expansion-heavy stretches. They are explicitly not a quality
  score, a truth claim, a recommendation, or a stagnation verdict.
- **监测变化与材料范围** — when present: why the model was/was not called, which
  rounds/claims were reused or affected, and candidate/selected/index-only material
  counts.

The existing detailed sections follow below. Verification is always shown as a
separate scope: a passing L2 locator proves location existence, not that the value
supports the judgment; a declared L3 assertion proves only that relation. A report
generated without verification says **not run**, never "passed".

`monitor` exit codes:

| Code | Meaning |
|---:|---|
| 0 | Run completed; verification did not fail and did not require a new audit. Coverage can still be partial; read the report. |
| 1 | Verification hard failure, evidence drift requiring re-audit, or operational/auditor failure. A report is written for completed runs. |
| 2 | Round inference needs confirmation (nothing written), or no auditor was configured for a non-interactive run. |

Basic `monitor --basic` uses code 2 only for round-inference confirmation and code 1
for operational failures; it never requires an auditor.

## Cost and privacy

No-change runs reuse the prior audit, so repeated monitoring does not repeatedly call
the model. New-round append-only change sets can use incremental delta auditing; a
changed/removed old file or an added file inside an old round source still triggers a
full-envelope audit. Snapshots use the content-addressed object store, so unchanged
files are shared rather than copied for each run; use `--no-dedup` to keep independent
copies. See [`security-and-storage.md`](security-and-storage.md).

Built-in adapters send the snapshot to the selected agent CLI and its
configured model provider. Roundweft itself makes no network calls. Set adapter
limits in the environment and do not monitor unpublished or sensitive material without
authorization. See [`agent-adapters.md`](agent-adapters.md) and
[`security-and-storage.md`](security-and-storage.md).

Use `roundweft storage <project>` (and `--verify`, `--gc`, `--prune-keep N`) to
inspect state cost, verify retained history, reclaim orphan objects, or prune old
snapshot file contents while keeping audit/report metadata. `monitor --verify-history`
checks historical integrity before a new run. See
[`security-and-storage.md`](security-and-storage.md).
