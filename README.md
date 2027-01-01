# Roundweft

**See what changed while your research agent was working.**

[Explore 12 rounds](https://wanjuyu123.github.io/roundweft/demo/tour.html) · [Español](https://wanjuyu123.github.io/roundweft/demo/tour-es.html) · [简体中文](https://wanjuyu123.github.io/roundweft/demo/tour-zh.html) · [Download v0.0.17 Alpha](https://github.com/wanjuyu123/roundweft/releases/tag/v0.0.17)

In round 6, a treatment estimate disappeared from the results table. In round 7, the original value came back. In round 12, someone rearranged the columns **and** changed the estimate. Which files tell that story?

Roundweft reads your project folder and builds an offline HTML report. You can follow changes in code, tables and research notes across commits without relying on the agent’s own account of its work. **Basic runs locally with no model, API key or account.**

[![Guided example of a treatment coefficient across 12 rounds, with a missing value at round 6](docs/assets/tour-en.png)](https://wanjuyu123.github.io/roundweft/demo/tour.html)

*An annotated tour of a synthetic study. The chart is part of the tour. [Open the original Basic report](https://wanjuyu123.github.io/roundweft/demo/history.html#research-history) to inspect the underlying records. The generated report is primarily in Chinese with English labels.*

## Quick start: Basic

Use Python 3.11 or newer. Git lets you see past commits. Roundweft has no third-party runtime dependencies.

```bash
python -m pip install https://github.com/wanjuyu123/roundweft/releases/download/v0.0.17/roundweft-0.0.17-py3-none-any.whl
python -m roundweft monitor ./my-research --basic
```

Replace `./my-research` with your project folder. Open **`.roundweft/basic/report.html`** inside it. Without Git, the first run saves a baseline. Run the same command again after editing files. If prompted, check the suggested round boundaries before adding `--accept-inferred`.

Keep `.roundweft/` private and add it to your project's `.gitignore`. Reports and local baselines may contain excerpts and data. [Storage and privacy](docs/security-and-storage.md)

## What Basic shows you

| What you want to check | Where to look |
|---|---|
| Did the estimate change, or did the rows just move? | Compare the matched rows, before and after. Unmatched rows are flagged. |
| Was a result removed? | Follow missing values, deleted columns and restored files in the research history. |
| Did the model change? | Inspect Python definitions and calls. Source code alone cannot prove execution. |
| Did the wording of a conclusion change? | Compare passages side by side. Wording changes are candidates for review. |

Roundweft tracks changes. It does not assess study quality or recommend a research direction. A Git commit is a proxy for a round. A quiet report can also mean a format was unsupported.

[Try a shorter example](https://wanjuyu123.github.io/roundweft/demo/) · [Compare a conclusion and citation](https://wanjuyu123.github.io/roundweft/demo/#explicit-statements) · [Report a problem](https://github.com/wanjuyu123/roundweft/issues/new/choose)

<details>
<summary>Original report screenshots and detailed format coverage</summary>

![Top of the Basic mode report for a synthetic study](docs/assets/basic-report-demo.png)

The report leads with a short reading note and the deterministic **research history** section, then shows the measured record. The static demo pages use synthetic data and are available in [English](https://wanjuyu123.github.io/roundweft/demo/), [Español](https://wanjuyu123.github.io/roundweft/demo/es.html), and [简体中文](https://wanjuyu123.github.io/roundweft/demo/zh.html); the v0.0.17 research-history output is in the [research-history demo](https://wanjuyu123.github.io/roundweft/demo/history.html), including the homepage digest, result lifecycle, cross-file related results, structured records, narrative candidates, file restorations and models sections.

![Structured claims, open-question persistence and protocol parameters in the v0.0.17 research-history report](docs/assets/research-history-structured-v017.png)

![Before/after narrative-change candidates with source lines and lexical cues](docs/assets/research-history-narrative-v017.png)

| Dimension | What Basic reports |
|---|---|
| Rounds, files, and code | Rounds from Git history, explicit round-like paths, date-stamped work directories, or modification dates. File changes by category; code added/removed line counts. Git commits are activity evidence, not confirmed research rounds. Low-confidence boundaries require `--accept-inferred`, a pinned `--round-strategy`, or `--rounds-file`; otherwise Basic exits 2 without writing. |
| Result tables and numeric change | CSV/TSV/TAB, XLSX/XLSM (first worksheet, cached formula values) and Stata DTA 117/118 tables compared with row matching: a declared key (`--table-key [PATH=]COL[,COL...]`), an inferred key from identifier-like or non-result columns (including long-format `statistic,value` label columns), or a content-multiset check. If record identity cannot be established, the table is marked `unmatched` and positional differences are shown only as warning data, never counted as numeric change. Numeric summaries cover matched changed fields: changed values, mean/median before and after, direction, and deltas. The research-history layer adds result lifecycle events for added, modified, removed, restored and structurally deleted results; see the rows below. |
| Explicit labelled statements | Research questions, hypotheses, methods, conclusions, and evidence citations from clearly labelled Markdown/plain-text headings or fields (English and Chinese), compared across Git adjacent versions, the uncommitted working state against `HEAD`, and the current tree against the previous baseline. Stable ids (`H1`, `RQ1`, `M1`, `C1`, `E1`, `假设1`, ...) or unique context align entries; duplicates, unclear renames, templates, quotes, unmarked text, truncated sides, missing historical text, and missing baselines are reported as conflicts, `unknown`, or `not_compared` with reasons. Findings carry before/after text, relative path, line numbers, versions, and the rule source. |
| Git working state | `working_state` compares `HEAD` with the current working tree (staged, unstaged, and untracked non-ignored visible files). It is displayed separately and is not added as a round. |
| Since last run | Every successful run records a local baseline under `<state>/basic/baseline/`: hashes for visible files plus copies of selected table and text content within size caps. Later runs compare that baseline with the current working tree in `since_last_run`. The baseline is the working tree at run time, not `HEAD`, so committing after a run does not by itself clear the delta. This is the continuous monitoring path for non-Git projects as well as Git projects. |
| Research history | Both Basic and Semantic reports place a “研究历程 / Research history” section at the top, built from local per-round evidence views: a deduplicated homepage digest, recent-round cards, full timeline, method/specification changes, numeric changes, new result tables, notes excerpts, structured claims/questions and protocol/config parameter records, before/after narrative-change candidates, claim/conclusion evolution, evidence consistency, rollback/retry/supersession candidates, persistent question/hypothesis text, and the result-lifecycle, cross-file, restoration and model sections below. It is pattern-based; unclassifiable or lexical text is shown as a candidate rather than asserted unchanged. See [`docs/monitor.md`](docs/monitor.md). |
| Result lifecycle | Per-round lifecycle events for parsed CSV/TSV result tables, nested JSON results and data-table deletions: `numeric_added`, `numeric_modified`, `numeric_removed` (a value became empty or missing), `numeric_from_empty`, `row_added`/`row_deleted`, `column_added`/`column_deleted`, `file_added`/`file_deleted`, `historical_result_restored` candidates, and `indeterminate`. A missing historical view, unreadable file, oversized table or parse failure is kept separate from a real deletion. A pure column reorder is aligned by unique column name before comparison; added/removed/duplicate columns set an explicit `comparison_incomplete` and skip numeric row comparison. When a stable first column survives a header change, row deletion is still reported. Structural events carry numeric summaries (counts and samples) while matched-cell numeric events are per cell. |
| Cross-file related results | Candidates within one round where two or more eligible paths (result tables, JSON results, or single-row Markdown report tables) report the same metric and the same numeric before/after values within 1e-9. JSON and CSV/TSV participants also receive their own base numeric events. Every source is retained, `table_changes` is not merged, markdown tables never become lifecycle sources, and equal values may still come from independent experiments. Numeric-to-empty/missing groups are shown as removed candidates elsewhere in the lifecycle digest. Long-format `value` matches across different row keys are flagged. Capped at 20 groups and 24 sources per group. |
| File restoration candidates | Files whose bytes return to an earlier non-adjacent round and differ from the previous round: code/config files are recorded as `code`, protocol-style files as `protocol`; documentation and other restorations are not counted. Restoration does not suppress method or model events. |
| Python models and calls | Static AST analysis of `.py` files reporting model definition changes, replacements, fit/predict-family call changes, additions and removals, plus each round's defined/called models, unresolved constructs and uncertainties. `execution.confirmed` is always false; no imports, execution, cross-file resolution, R analysis or dynamic evaluation. Capped at 20 files and 24 events per round. |
| Structured research records | `report/claims.json` claim status/statement changes and open-question persistence (open on both sides plus a new unresolved note) are read structurally, not inferred from prose. Protocol/config parameter files (Markdown backticked/bold bullets, fenced blocks, JSON, TOML, YAML subset) report changed/added/removed parameter keys as analysis-setting candidates. Each claim/question/parameter keeps a path and locator where available; parsing problems become unresolved records rather than silent no-change. |
| Narrative-change candidates | Changed note/paper lines are compared with before/after excerpts and lexical cues (antonym, negation, invalidation, qualifier/scope and numeric markers). Candidate kinds are conclusion reversal, result invalidation, hypothesis adjustment, qualifier change and generic text change. They are prompts to read the source, not verdicts about truth, quality or intent; pure formatting changes are ignored, and parameter documents are left to the structured-record layer. |
| Repetition candidates | Rounds with no file change, documentation-only changes, exact duplicate content, or repeated changed-file sets, listed as candidates with explanations. |
| Method and limits | Round-inference method and confidence, matching warnings, cap and comparison limits, and the public regression details below. |

A previous baseline created before this release loads safely. If it has no stored text copy for a changed text file, statement comparison is reported as `not_compared` (`historical_text_unavailable`) rather than unchanged.

</details>

## Public regression case: round 09 of sensitivity-for-did

Basic's first real regression fixture comes from the public MIT-licensed repository [`SvenKlaassen/sensitivity-for-did`](https://github.com/SvenKlaassen/sensitivity-for-did) at a pinned commit. With no model call, Basic measured round 09 of that project as **96 → 96 rows, 46 changed rows (47.92%)**, with `mcfadden_mean` up and `mcfadden_std` down in all 46 affected rows. An earlier semantic audit had marked that round `unclear` because its snapshot lacked the prior file version. The fixture, matching details, and exact figures are documented in [`docs/basic-mode.md`](docs/basic-mode.md) and [`docs/table-matching.md`](docs/table-matching.md).

The public tree also contains a synthetic demo audit for trying the semantic commands offline; see [Try the semantic path on synthetic data](#try-the-semantic-path-on-synthetic-data).

## Validation snapshot

- **Five public repositories, five domains, 736 Git rounds.** Basic v0.0.14 ran end to end on economics, computational-biology, psychology, machine-learning, and finance repositories; all five successful runs exited 0 with no model calls. It recovered the round-09 numeric change above and handled renames and new tables. The same run exposed real limits: 452 of 736 rounds had no historical view under the 512 MiB budget, repetition candidates were 83–92% of rounds in code-heavy histories, and method/retraction rules produced false positives on notebooks and paper wording. A v0.0.15 recheck on the same clones confirmed the `seqid` key fix, the round-09 result classification, and the removal of the false `Logit`/withdrawal/empty-baseline candidates; it parsed 93 XLSX table entries (54 of 56 unique workbooks, no parse failures) but found no DTA or XLSM sample. The budget, repetition noise, non-UTF-8 CSV, residual notebook-output noise and Markdown/LaTeX/Parquet gaps remain. No new five-repository run was made for v0.0.16 or v0.0.17; the new structured-format paths are covered by tests and the held-out evaluation below. See [`docs/public-project-validation.md`](docs/public-project-validation.md).
- **Controlled experiment, completed under v0.0.15.** Three synthetic projects, 15 rounds, 28 scripted facts. Conditions A (direct read-only Codex), B (Basic v0.0.15, plus a repeat) and C (semantic monitor + Codex) all completed 3/3 with 28/28 facts, 26/26 loose events and 0/7 control-round false positives. Strict primary labels matched 12/15 (A) and 5/15 (B, C); A's three misses are reasonable alternate labels. A and C found the ml-04 note/table conflict; B did not. Evidence: A 68/68 references, B 151/151 mechanical checks, C 97/97 L2 locators and 50/50 L3 assertions; C was `partial` on two projects because conclusion/limitation rounds have no L3 assertions. A/C repeats were not run within the 200k-token budget (190,457 used); every completed model call was Codex, and no Claude call succeeded. The 28/28 checklist is saturated, so it does not distinguish fact recall. The earlier v0.0.14 pilot, where only B completed, is kept in the same guide. See [`docs/controlled-experiment-pilot.md`](docs/controlled-experiment-pilot.md).
- **Held-out research-history evaluation (v0.0.16, retained).** A frozen corpus of five synthetic projects (34 rounds, 81 expected events, 18 event types; fingerprint `ecd824d58584fb1a92705da8f93b3e53614cc98611c25b8d366ef1e0b75c7913`) was scored once after the predictions were frozen. The released core extractor produced 18 predictions, all matched: precision 1.0000, recall 0.2222, F1 0.3636, no false positives and all five control rounds clean. Core found column/file deletions, model definition/replacement/call events, row deletion (6/8), rollback and protocol restoration; it missed JSON result numeric lifecycle, cross-file related results, claims/questions, historical result restoration and most method changes. An extended adapter written from the corpus README contract, and not part of core, scored 81/81; read that as an upper bound for this corpus, not as core generalization. This benchmark is kept unchanged as history. See [`docs/heldout-v016.md`](docs/heldout-v016.md).
- **Held-out research-history evaluation (v0.0.17, new independent corpus).** Six new synthetic projects in six domains (44 rounds, 107 expected events, 18 types; 82 supported-format and 25 unfamiliar-format events; fingerprint `759600925736fb3d98b28aecb25556775f28cd7218eafdac5284612c79e96d1d`) were frozen and the core-only adapter's predictions were scored once. Strict and lenient results are identical: precision **0.9880**, recall **0.7664**, F1 **0.8632** (83 predicted, 82 matched, 1 false positive). **Supported formats: precision 0.9877, recall 0.9756, F1 0.9816** (81 predicted, 80 matched, 2 missed). **Unfamiliar formats: recall 0.0800** (2/25; R helper deletion and R file restoration only). All five control rounds and all six baseline rounds were clean; 11/97 entries (11.34%) were explicit `indeterminate` entries on unfamiliar-format changes. The two supported misses are JSON `status=superseded` (no core event yet) and one TSV `row_deleted` row-key mapping error in the adapter (the core record had the correct key). This is a one-shot contract acceptance on a new corpus, not a same-testset improvement over v0.0.16; the README exposes format/mechanism coverage, so it is not a fully double-blind study. See [`docs/heldout-v017.md`](docs/heldout-v017.md).
- **Direct Codex comparison (v0.0.17 subset).** On the frozen two-project, 15-round, 41-fact slice, direct Codex (`gpt-6.3-astra`, reasoning high, one run) scored **41/41** (P = R = F1 = 1.0000), including 14/14 unfamiliar-format events. The frozen Roundweft core slice scored **28/41** (P 1.0000, R 0.6829, F1 0.8116): 26/27 supported, 2/14 unfamiliar, 13 misses, 0 false positives. Roundweft's supported miss is the JSON `status=superseded` event; unfamiliar misses are R/YAML/LaTeX. The slice is single-run, small, prompt/cost-asymmetric, and not the full benchmark, but it shows that direct Codex currently generalizes better than Roundweft core on unfamiliar formats and that v0.0.17 should not claim superiority. Evidence is local under `build/heldout-v017/codex-compare/`; see [`docs/heldout-v017.md`](docs/heldout-v017.md).

## Optional semantic audit

Start with the dry run below. An external auditor can read selected material. When historical originals are involved, the command stops unless you explicitly allow access with `--allow-historical-model-access`. Review the file scope first. Flagged historical material requires separate consent. [Disclosure details](docs/monitor.md)

The semantic path is opt-in. It needs an external auditor: a supported agent CLI (`codex`, `claude-code`, `gemini`, or `deepseek-harness`) installed and authenticated by you, or any command supplied with `--runner <command...>` (must be last). Roundweft bundles no model. Run `roundweft agents` to see which built-in adapters are found locally; see [`docs/agent-adapters.md`](docs/agent-adapters.md) for adapter contracts and live-validation status.

```bash
python -m roundweft monitor ./my-research --dry-run
python -m roundweft monitor ./my-research --agent codex
# optional: add --goals-file goals.json to record researcher-owned goals
```

Or use the installed `roundweft` command instead of `python -m roundweft`. The external auditor may call a local or remote model or service; review its privacy terms and the preflight scope before sending material. Basic mode never requires an auditor.

### What a semantic run does

1. **Infers rounds.** Auto mode checks explicit `--rounds-file` declarations, then Git history (each commit affecting the project is one round), then round-like paths such as `round-01.md`, then top-level date-stamped work directories such as `explore_20250116_joint/`, and finally modification dates. Multiple round-like paths with the same marker and number, such as `notes/round-04.md` and `results/round-04.csv`, are grouped into one round. If Git history exceeds `--max-rounds` (default 200) while explicit round paths or date-stamped work directories exist, auto mode falls back to those with a warning. Git history and path-derived boundaries are working assumptions; low-confidence boundaries are shown and require `--accept-inferred` before anything is written or audited. Use `--dry-run` to inspect candidates and `--round-strategy auto|git|round-paths|dated-workdirs|mtime` to pin a method.
2. **Selects an agent.** A built-in adapter or your own runner; the command reports which agent was used.
3. **Preflights material scope and snapshots.** Before any agent call, it resolves a material profile. Small projects are copied fully; large projects use the `research` profile by default: notes, code, result tables, and small figures are selected within a per-file limit and budget, while bulk/raw data, archives, and other files are recorded as an index-only layer with a reason. The preflight prints candidate vs selected counts/bytes, index-only categories and examples, credential-like files excluded by default, and research files that look sensitive but remain included. Every candidate not copied is listed in `material_scope.indexed_files`; its contents are never read, hashed, copied, or sent to the agent. The snapshot excludes `.roundweft/**` and credential material such as `.env`, private keys, `.ssh`, auth/token files, and cloud configuration by default. Unchanged files come from the content-addressed object store under `.roundweft/objects/` and are hardlinked when supported. See [`docs/material-scope.md`](docs/material-scope.md) and [`docs/security-and-storage.md`](docs/security-and-storage.md).
4. **Builds same-snapshot Basic facts, audits, and verifies.** `basic-facts.json` is computed only from the selected files in this exact snapshot, with project id, envelope id/version, snapshot fingerprint, material-scope fingerprint, and manifest membership validated before use. It reaches the auditor through `request.json`, `TASK.md`, and `ROUNDWEFT_BASIC_FACTS`. For Git-bound rounds, Roundweft materialises each round's selected files at that round's commit under `round-evidence/<round_id>/` and gives the auditor one `files_root` per round; L2/L3 checks resolve each round against its own historical view and report the current-snapshot result separately. Change-impact analysis compares the current snapshot with the last audited snapshot and reuses the prior audit (no model call), audits only appended rounds incrementally, or re-audits the envelope. Unmonitored documentation/metadata changes and line-ending-only changes are ignored with explicit disclosure; newly added high/medium review terms in ignored docs are shown as risk signals, and `--reaudit-risky-docs` makes a high-severity signal force a full audit. Changed research material, cited evidence, old round sources, goal changes, and `--force` trigger a full audit. See [`docs/incremental-audits.md`](docs/incremental-audits.md) and [`docs/monitor.md`](docs/monitor.md).
5. **Writes the report and state.** The latest report is at `.roundweft/report.html`; each run keeps its own snapshot, audit, verification JSON, Basic facts (for audit/reuse runs), report, and metadata under `.roundweft/runs/0001/`, `0002/`, and so on. Earlier reports are not overwritten. Add `.roundweft/` to your own project's `.gitignore`. `--dry-run` writes nothing; `--check-only` does not write Basic state/baselines or `basic-facts.json`.
6. **Controls historical disclosure.** Local historical verification is always allowed. Sending historical originals to an external model requires `--allow-historical-model-access` (or `ROUNDWEFT_ALLOW_HISTORICAL_MODEL_ACCESS=1`); flagged sensitive history additionally requires `--allow-sensitive-history`. Before the call, Roundweft prints the historical rounds, file counts, bytes, material categories, and a masked sensitive-content scan (`history-privacy.json`); the runner is not invoked without authorization. Reuse, check-only, Basic, and dry-run do not require the flags. The scan is pattern-based; see [`docs/monitor.md`](docs/monitor.md).
7. **Shows the research history first.** Both Basic and Semantic reports place the deterministic section described above at the top. Model audit titles and summaries are labelled model interpretation; the audit-led sections remain below.

### Rerunning after new activity

- **No file or round changes:** the previous audit is reused, the agent is not called, and a new verification/report records the check.
- **Only unmonitored documentation/metadata or line-ending-only changes:** the prior audit is reused without calling the agent, and the changes are disclosed in `run.json`, `impact.json`, and the report. Newly added lines matching review terms (for example sample leakage, retraction, erratum, or a stated error) produce a documentation-risk warning even without a model call; `--reaudit-risky-docs` makes a high-severity signal force a full audit. `--strict-impact` forces a full audit for any changed snapshot file.
- **New rounds appended, old evidence unchanged:** an incremental delta audit reuses prior rounds, claims, and human-review records and asks the agent only for the new rounds; ignorable documentation changes may accompany the append. Unchanged snapshot content is linked from the object store rather than copied.
- **Changed or removed old files, remapped round sources, or `--force`:** a fresh full audit is produced. Earlier reports remain in `runs/`.
- **Research goals changed (`--goals-file`):** a full audit runs against the new goal set; omitting the option keeps prior goals. Goals and optional thread-to-goal mappings are displayed as recorded monitoring information.
- **Data changed, but you do not want another model call:** use `--check-only`. It re-verifies current files against the last audit and exits nonzero when evidence changed or a check fails.
- **Force a re-audit with no changes:** `--force`.

### What the semantic report contains

The report is laid out as a printed research offprint/referee dossier rather than a dashboard. Its homepage puts user-facing questions first:

- **结构化记录摘要 / Record abstract:** an extractive, record-grounded summary of recent rounds, claim movement, remaining uncertainty, and active threads, assembled deterministically from recorded titles, summaries, claim changes, and evidence states; it is not a new model judgment.
- **研究演化摘要 / Evolution summary:** recorded counts for active claims, new/strengthened/weakened claims, thread activity, and goal-mapping availability. The full evolution section contains claim timelines, thread co-occurrence, convergence/divergence series, and no-state-change candidates with alternative explanations.
- **核验状态 / Verification:** L2 and L3 counts, L3 coverage by round, a stamped verdict with expected/actual failures and round links, and whether evidence drift requires a new audit.
- **需要关注 / Needs attention:** evidence conflicts, re-audit/drift, claim uncertainty, verification coverage gaps, and monitoring/scope uncertainty. It includes unmapped documentation with review terms, linked to a separate “semantic review not updated” block.
- **方向与收敛线索 / Direction clues:** structural monitoring signals such as main threads, record activity, and expansion patterns, marked as clues.
- **监测变化与材料范围 / Change impact and material scope:** why the model was or was not called, which rounds were reused or re-audited, which claims were affected, and how much material was copied vs indexed-only.
- **Basic 事实与代理判断 / Basic facts and agent interpretation:** directly checkable facts from this snapshot (file changes, table summaries/comparisons with relative-path citations), rule-identified explicit statement changes, and model-dependent agent interpretation (round labels, summaries, claims, citations). Agent assertions that conflict with Basic numeric facts or rule-identified wording are kept side by side and marked as conflicts; Roundweft does not adjudicate between them.

Verification labels used in the report:

| Level | Question | Checked by |
|---|---|---|
| L1 | Does the cited file exist and match its recorded SHA-256? | `evidence` |
| L2 | Does the cited field, value, row, line, cell, or range exist? | `evidence`, `monitor`, `render --project-root` |
| L3 | Does the cited value satisfy the declared numeric relation? | `values` for explicit `value_checks`; free-form prose is not parsed |
| L4 | Is the judgment scientifically correct? | External review and replication; not automated |

The longer sections remain the inspectable evidence: rounds, claims, claim before/after states, evidence references, effect bases, the research-evolution detail, the thread matrix, and the full ledger. The report works offline, uses no external fonts or requests, offers a dark reading theme, and does not require JavaScript for its content. The full guide, including state layout and incremental rules, is in [`docs/monitor.md`](docs/monitor.md). The design stance on decreasing routine human involvement is in [`docs/agent-evolution.md`](docs/agent-evolution.md).

### Try the semantic path on synthetic data

[`examples/monitor-demo`](examples/monitor-demo) has no pre-written audit record or round declaration file; inspect it without a model using Basic:

```bash
python -m roundweft monitor examples/monitor-demo --basic --state-dir build/monitor-demo-basic
```

The audit-record demo can be validated, checked, calibrated, and rendered offline:

```bash
python -m roundweft validate examples/demo/audit.json
python -m roundweft evidence examples/demo/audit.json --project-root examples/demo/research --out build/demo-evidence-manifest.json
python -m roundweft values examples/demo/audit.json --project-root examples/demo/research --out build/demo-value-report.json
python -m roundweft calibration examples/demo/audit.json --out build/demo-calibration.tsv
python -m roundweft calibration examples/demo/audit.json --out build/demo-blind.tsv --blind
python -m roundweft render examples/demo/audit.json --project-root examples/demo/research --out build/demo-report.html
```

Open `build/demo-report.html` in a browser; it works offline. Run the test suite with:

```bash
python -m unittest discover -s tests -v
```

On Windows, prefix commands with `python -X utf8` if your terminal cannot display Chinese.

## Common workflows

Start with one of the three main paths:

| Path | What you get | Entry point |
|---|---|---|
| **Basic (no model)** | Local rounds, file/code changes, row-matched CSV/TSV/TAB, XLSX/XLSM and Stata DTA numeric changes, explicit labelled statement changes, Git working state, and changes since last run. No agent, API key, or prior audit. | `roundweft monitor <project> --basic` → [`docs/basic-mode.md`](docs/basic-mode.md), [`docs/table-matching.md`](docs/table-matching.md) |
| **Semantic audit (opt-in)** | External-agent round, claim, and effect judgments, deterministic research history, same-snapshot Basic facts, and per-round evidence and numeric verification. Requires an installed and authenticated agent CLI or your own runner. | `roundweft monitor <project> --dry-run`, then `--agent codex` → [`docs/monitor.md`](docs/monitor.md), [`docs/agent-adapters.md`](docs/agent-adapters.md) |
| **Verify an audit** | L2 locator checks and declared L3 numeric checks; `--check-only` re-verifies current files without a model call; `render --project-root` adds verification to a standalone report. | `roundweft evidence ... --strict-locators`, `roundweft values ...`, `roundweft monitor <project> --check-only`, `roundweft render ... --project-root` → [`docs/evidence-locators.md`](docs/evidence-locators.md), [`docs/automation-validation.md`](docs/automation-validation.md) |

Add capabilities when you need them:

| Workflow | Use it when | Entry point and guide |
|---|---|---|
| Research history, lifecycle and model candidates | You want a deterministic account of how the project changed across rounds: method/specification shifts, numeric before/after values in tables/JSON/Markdown, added/removed/restored results, cross-file related candidates, structured claims/questions and protocol parameters, narrative-change candidates, restored files, static Python model definitions and calls, retractions, returns to an earlier round, repeated attempts, superseded values, and a stable question. Basic needs no model; Semantic adds audit claims and verification. | `roundweft monitor <project> --basic` (already included); inspect the top section of the report or `runs/<id>/round-history.json` → [`docs/monitor.md`](docs/monitor.md), [research-history demo](https://wanjuyu123.github.io/roundweft/demo/history.html) |
| Historical per-round evidence | You want each round's citations and numbers checked against that round's committed files, with the current snapshot reported separately. Local verification runs by default; sending historical originals to an external model needs `--allow-historical-model-access`, and flagged sensitive history needs `--allow-sensitive-history`. | `roundweft monitor <project> --agent codex` (local verification); add the flags only for model access → [`docs/monitor.md`](docs/monitor.md), [`docs/security-and-storage.md`](docs/security-and-storage.md) |
| Change-impact reuse and incremental audits | Nothing changed, only unmonitored docs or line endings changed, or new rounds were appended to unchanged old evidence. Saves model calls; `--strict-impact`, `--reaudit-risky-docs`, and `--force` adjust the policy. | Rerun `roundweft monitor <project> --agent codex`; inspect `impact.json` → [`docs/incremental-audits.md`](docs/incremental-audits.md) |
| Privacy gate and material scope | Before sending project material to an external agent. Default credential excludes, a research profile for large projects, index-only tracking, and a preflight summary. | `roundweft monitor <project> --dry-run`; `--scope-profile`, `--scope-budget-mb`, `--scope-max-file-mb`, `--include`, `--exclude` → [`docs/material-scope.md`](docs/material-scope.md), [`docs/security-and-storage.md`](docs/security-and-storage.md) |
| Repeated audits and agreement | You want to know whether independent runs or different models agree, without majority voting. | `roundweft repeat-audit ...`, `roundweft compare-audits ...` → [`docs/automation-validation.md`](docs/automation-validation.md) |
| Controlled perturbation experiments | You want known-change controls (rename, comment, CSV cell change, deleted evidence) run on isolated copies to test whether labels track real changes. | `roundweft experiments ... --suite <file>` → [`docs/automation-validation.md`](docs/automation-validation.md), [`examples/control-suite.json`](examples/control-suite.json) |
| Optional human review | You want independent blind labels or confirmation/revise records for the auditor's round labels. Not required for Basic or for verification. | `roundweft calibration ... --blind` → `roundweft blind-review ...`; or `roundweft calibration ...` → `roundweft calibrate ...` → [`docs/workflow.md`](docs/workflow.md), [`docs/record-model.md`](docs/record-model.md) |
| Storage inspection and retention | You need to inspect state size, verify historical snapshots, prune old snapshot files, or collect orphan objects. Applies to semantic state; Basic has no retention command. | `roundweft storage <project> [--verify] [--gc --apply] [--prune-keep N --apply]` → [`docs/security-and-storage.md`](docs/security-and-storage.md) |
| Validation evidence | You want to see what has actually been tested: five public repositories under Basic, the round-09 regression, the completed three-condition controlled experiment, the retained v0.0.16 held-out benchmark, the new v0.0.17 format-stratified held-out evaluation, and what remains unvalidated. | [`docs/public-project-validation.md`](docs/public-project-validation.md), [`docs/controlled-experiment-pilot.md`](docs/controlled-experiment-pilot.md), [`docs/heldout-v016.md`](docs/heldout-v016.md), [`docs/heldout-v017.md`](docs/heldout-v017.md), [`docs/automation-validation.md`](docs/automation-validation.md) |

## Scope and limits

- **Alpha and validation status.** Roundweft v0.0.17 is an Alpha. Validation covers 1,555 unit and integration tests, synthetic multi-round demos, five public repositories (736 Git rounds: economics, computational biology, psychology, machine learning, and finance) processed with Basic, one historical round-09 regression, a completed A/B/C controlled experiment on three synthetic projects (run under v0.0.15; all model calls Codex), and two one-shot held-out research-history evaluations. The retained v0.0.16 held-out evaluation (five synthetic projects, 34 rounds, 81 expected events) reported core precision 1.0000 with recall 0.2222 (18/81). The new v0.0.17 corpus (six projects, 44 rounds, 107 expected events) reported precision 0.9880, recall 0.7664, F1 0.8632; supported-format precision 0.9877 / recall 0.9756, unfamiliar-format recall 0.0800, five of five control rounds clean, and 11/97 entries explicit `indeterminate`. On the frozen two-project comparison slice (41 facts), direct Codex (`gpt-6.3-astra`, one run) scored 41/41, while the frozen Roundweft core slice scored 28/41 (precision 1.0000, recall 0.6829, F1 0.8116); Roundweft's supported-format slice was 26/27 and unfamiliar 2/14. That small slice is not cost- or prompt-normalized and is not the full benchmark. Both held-out corpora are contract/one-shot evidence, not a same-testset improvement; the README exposes mechanism coverage. The 736-round public run is observational: it checks that Basic completes, reports, and respects caps, not that every inferred event is correct. Codex is the only adapter with completed live runs; the other adapters are covered by deterministic fake CLIs. Details are in [`docs/public-project-validation.md`](docs/public-project-validation.md), [`docs/controlled-experiment-pilot.md`](docs/controlled-experiment-pilot.md), [`docs/heldout-v016.md`](docs/heldout-v016.md), [`docs/heldout-v017.md`](docs/heldout-v017.md), [`docs/agent-adapters.md`](docs/agent-adapters.md), and [`docs/automation-validation.md`](docs/automation-validation.md).
- **Formats.** Basic compares CSV/TSV/TAB, XLSX/XLSM (first worksheet, cached formula values) and Stata DTA 117/118 tables, and research history also parses nested JSON results (`results/*.json`, `metrics` container) and single-row Markdown result tables, plus `report/claims.json`, `notes/questions.json` and protocol/config parameter documents. Parquet, SAS, SPSS, R data, legacy `.xls`, ODS, Word, PDF, notebook-cell comparison, YAML/XML result objects, LaTeX tables and R analysis code are not parsed for research events; those files are recorded as changed, and the held-out adapter marks rounds with such changes `indeterminate` instead of claiming no change. XLSX dates remain raw serial values; DTA value labels and display formats are not applied. Explicit statements come only from clearly labelled Markdown/plain-text headings or fields in English and Chinese; unmarked prose and PDFs are not parsed. Non-Git projects have history from their first Basic baseline onward.
- **Semantic labels are model-dependent.** The optional audit path asks an external agent or runner for round, claim, and effect judgments. Roundweft validates record structure, same-snapshot facts, locators, and declared numeric assertions, and keeps agent assertions beside conflicts. Labels remain AI drafts until a human confirms or revises them. Roundweft bundles no auditor or reference inference implementation.
- **Basic is rule- and pattern-based.** Table row matching uses a declared key, heuristic key inference, or a content multiset; tables without reliable record identity are reported `unmatched` instead of position-diffed. Research-history rollback targets can be method-only or rest on a single returned value; when the same methods return with different results they also appear as repeated attempts; result-supersession chains and question persistence are mechanical signals. Result lifecycle events, cross-file related groups, byte-level restoration candidates, narrative candidates, structured parameter/claim records and Python model events are deterministic signals: a pure column reorder is aligned by unique column name, an added/removed/duplicate column makes comparison explicitly incomplete, `historical_result_restored` and related groups are candidates, narrative candidates are lexical cues rather than truth judgments, and model analysis is static (`.py` only; no execution, cross-file resolution, R analysis or dynamic evaluation; `execution.confirmed` is always false). Explicit statements, repetition lists, and documentation risk signals are prompts for inspection. Round inference from Git history or paths is a working assumption and may need confirmation. Large repositories can exhaust the 512 MiB per-run historical-evidence budget, so later rounds have no historical view and are labelled unavailable.
- **Reports are Chinese-first.** Locally generated reports are Chinese-first with some English labels; the explicit-statement and Basic-facts views include bilingual Chinese/English labels. The static demo pages are available in English, Spanish, and Simplified Chinese. The program as a whole is not trilingual.
- **Evidence and judgment.** A verified citation, numeric assertion, or labelled statement change records what was found or what moved; scientific claims still depend on peer review, replication, and later outcomes. Roundweft reports no progress percentage, priority ranking, or next-step recommendation.

## How it works

![Roundweft workflow](docs/assets/audit-flow.svg)

Roundweft sits outside the research workflow. The model-free observation layer reads the project itself; the optional semantic layer adds agent judgments and verification.

- `monitor --basic` exposes the observation layer directly: rounds, Git file and table diffs, working state, baseline comparison, explicit statements, and research history, with no model call.
- `monitor` with an auditor exposes the full path: round inference, preflight, snapshot, Basic facts, external audit, historical L1/L2/L3 verification, impact analysis, and report.
- The individual commands expose the same path step by step; see [the manual workflow](docs/workflow.md). `compare-audits`, `repeat-audit`, and `experiments` add agreement and known-change controls; `calibration` and `blind-review` record optional human review.

The approach borrows mechanisms from existing work: external claim/evidence state and evidence gates from [ResearchLoop](https://arxiv.org/abs/2605.28282), independent refereeing and dead-end preservation from [Labyrinth exploration](https://github.com/nasqret/labyrinth-exploration), artifact diffs and numeric checks from [research-diff](https://github.com/simplifiedmachine/research-diff), and trajectory-level evaluation from [ARA](https://arxiv.org/abs/2604.24658) and [StatefulDiscovery](https://arxiv.org/abs/2606.11851).

The specific gap is post-hoc auditing of projects that did not adopt any research framework and have no instrumentation: an evidence-grounded second reader.

## Commands

| Command | Purpose |
|---|---|
| `monitor <project-root> --basic` | Model-free Basic mode. Supports `--table-key [PATH=]COL[,COL...]`, `--rounds-file`, `--round-strategy`, `--max-rounds`, `--accept-inferred`, `--title`, and `--state-dir`. |
| `monitor <project-root> [--agent <name> \| --runner <command...>]` | Semantic mode: preflight, snapshot, Basic facts, external audit, reuse/incremental/full decision, L2/L3 verification, report and state. Supports `--dry-run`, `--check-only`, `--force`, `--rounds-file`, `--round-strategy`, `--max-rounds`, `--goals-file`, `--scope-profile auto\|research\|full`, `--scope-budget-mb`, `--scope-max-file-mb`, `--strict-impact`, `--verify-history`, `--reaudit-risky-docs`, `--allow-historical-model-access`, `--allow-sensitive-history`, `--timeout`, `--no-dedup`, and `--state-dir`. |
| `agents` | List built-in agent adapters and whether their CLI is found locally. |
| `validate <audit.json> [--strict-warnings]` | Validate schema, protocol, labels, gates, bases, and blind-review snapshots; print advisory claim-direction warnings, optionally failing on them. |
| `init <dir>` | Create an empty audit draft with a declared envelope. |
| `pack <project-root> --out <dir> [--scope-profile auto\|research\|full]` | Material-scoped snapshot bundle with a traceable index-only layer when the research profile applies. |
| `storage <project-root> [--state-dir <dir>] [--verify] [--gc \| --prune-keep N] [--apply] [--json]` | Inspect storage cost, verify historical snapshots/audits/evidence paths, plan or delete orphan objects, and plan or prune old snapshot files while keeping audit/report metadata. |
| `brief <draft.json> --snapshot <dir> --out <packet-dir>` | Write a self-contained auditor handoff. |
| `run-audit <draft.json> --snapshot <dir> --out <new.json> [--agent <name> \| --runner <command...>]` | Run an external auditor, validate its record, and import it. Built-in adapters: `claude-code`, `codex`, `gemini`, `deepseek-harness`. |
| `import-audit <incoming.json> --base <draft.json> --out <merged.json>` | Merge a validated record into an unlabeled draft. |
| `calibration <audit.json> --out <sheet.tsv>` | Export a blank adjudication sheet with AI labels for confirm/revise decisions. |
| `calibration <audit.json> --out <blind.tsv> --blind` | Export an independent blind-label sheet with AI titles, labels, summaries, and selected evidence omitted. |
| `blind-review <audit.json> <blind.tsv> --out <new.json> --reviewer <name>` | Record independent human labels and compare them with the frozen AI draft; keeps `review.status` as `ai_draft`. |
| `calibrate <audit.json> <sheet.tsv> --out <new.json> --reviewer <name>` | Append confirmations and corrections without changing the input. |
| `evidence <audit.json> --project-root <dir> --out <manifest.json> [--strict-locators]` | Verify and hash cited files; check locators; optionally require every locator to be verified. |
| `values <audit.json> --project-root <dir> --out <report.json>` | Check explicit L3 numeric assertions against cited CSV/TSV cells or numeric XLSX cells; exits nonzero unless every group is verified. |
| `compare-audits <audit1> <audit2> [...] --out <report.json>` | Compare independently produced audits of one envelope; report unanimity, pairwise overlap, and disagreements without majority voting. |
| `repeat-audit <draft.json> --snapshot <dir> --runs <n> --out-dir <dir> --runner <command...>` | Run one external auditor multiple times on one snapshot in separate task contexts and write an agreement report. |
| `experiments <draft.json> --project-root <dir> --suite <file> --out-dir <dir> --runner <command...>` | Apply declared perturbations to isolated copies, re-run the external auditor, and evaluate declared invariants. |
| `render <audit.json> --out <report.html> [--project-root <dir>]` | Write the self-contained report; with `--project-root`, run L2/L3 verification and embed its state, coverage, and failures. |

Run `python -m roundweft --help` or a subcommand with `--help` for options.

## Manual workflow and record model

`monitor` automates the full manual path. When you want step-by-step control, [`docs/workflow.md`](docs/workflow.md) walks through:

1. `init` — declare the project, audit envelope, optional round sources, and optional goals.
2. `pack` — freeze the project into a snapshot bundle outside the project root.
3. `brief` or `run-audit` — write a handoff packet or invoke an auditor; `import-audit` merges a manually produced record.
4. `calibration`/`calibrate` or `calibration --blind`/`blind-review` — optional human review of the auditor's round labels.
5. `evidence` and `values` — verify cited files/locators and declared numeric assertions.
6. `render` — write the offline HTML report; `--project-root` embeds L2/L3 verification.

The audit record schema is version `0.7`. Its full JSON example, claim-state rules, effect-basis requirements, blind-review fields, L3 value checks, and validation rules are in [`docs/record-model.md`](docs/record-model.md); protocol vocabulary and custom protocols are in [`docs/protocol.md`](docs/protocol.md). Roundweft reads the research project without modifying it: the snapshot is verified before and after an external run, and `init`, `pack`, `brief`, `run-audit`, `import-audit`, and `calibrate` refuse to overwrite their inputs or an existing non-empty output path.

The core manual sequence, using the synthetic demo as an example:

```bash
python -m roundweft init audit/work --project-id my-project --title "My project" --rounds-file rounds.json --envelope-id env-1
python -m roundweft pack ./research --out audit/snapshot-01 --case-id my-project-01
python -m roundweft brief audit/work/audit.json --snapshot audit/snapshot-01 --out audit/brief-01
python -m roundweft run-audit audit/work/audit.json --snapshot audit/snapshot-01 --out audit/merged.json --agent codex
python -m roundweft evidence audit/merged.json --project-root ./research --out audit/evidence.json
python -m roundweft render audit/merged.json --project-root ./research --out audit/report.html
```

See [`docs/workflow.md`](docs/workflow.md) for round declarations, goals, manual import, calibration, blind review, and overwrite rules.

## Documentation

| Guide | What it covers |
|---|---|
| [`docs/basic-mode.md`](docs/basic-mode.md) | Basic observation schema, row matching, table formats, explicit statements, baseline, working state, research-history lifecycle/model views, limits, and the public round-09 regression. |
| [`docs/table-matching.md`](docs/table-matching.md) | CSV/TSV/TAB, XLSX/XLSM and Stata DTA parsing; declared and inferred row keys; long-format label columns; order-only handling; unmatched warnings; result-lifecycle events; limits. |
| [`docs/monitor.md`](docs/monitor.md) | `monitor` workflow, round inference, state layout, historical round evidence, disclosure gate, research history (lifecycle, JSON/Markdown/structured records, narrative candidates, homepage digest, related results, file restoration, model tracking), and incremental rules. |
| [`docs/incremental-audits.md`](docs/incremental-audits.md) | Change-impact reuse, documentation risk signals, append-only delta audits, and failure modes. |
| [`docs/evidence-locators.md`](docs/evidence-locators.md) | Locator grammar, status meanings, L2 limits, and auditor prompt guidance. |
| [`docs/automation-validation.md`](docs/automation-validation.md) | Verification state, L3 assertions, repeated audits and agreement, perturbation experiments, held-out research-history evaluation, and validation gaps. |
| [`docs/public-project-validation.md`](docs/public-project-validation.md) | Five public research repositories under Basic: what worked, what failed, caps, the v0.0.15 recheck, and v0.0.17 scope. |
| [`docs/controlled-experiment-pilot.md`](docs/controlled-experiment-pilot.md) | Direct audit vs Basic vs Basic+agent: the v0.0.14 pilot, the completed v0.0.15 resume, metrics, costs, and limits. |
| [`docs/heldout-v016.md`](docs/heldout-v016.md) | Frozen held-out research-history evaluation: corpus, prediction hashes, core vs extended results, limits, and reuse discipline. |
| [`docs/heldout-v017.md`](docs/heldout-v017.md) | New frozen held-out evaluation: supported vs unfamiliar formats, strict/lenient metrics, error attribution, adapter defect, direct-Codex slice, limits and one-shot discipline. |
| [`docs/agent-adapters.md`](docs/agent-adapters.md) | Built-in Claude Code, Codex, Gemini CLI, and DeepSeek Harness adapters, live-validation status, and flag contracts. |
| [`docs/auditor-runners.md`](docs/auditor-runners.md) | Handoff packet, external runner contract, output checks, and work-directory debugging. |
| [`docs/workflow.md`](docs/workflow.md) | Manual end-to-end workflow: init, pack, brief, run or import audit, calibration, blind review, evidence, and render. |
| [`docs/record-model.md`](docs/record-model.md) | Audit record schema 0.7, claims and states, effect basis, value checks, blind reviews, and validation rules. |
| [`docs/protocol.md`](docs/protocol.md) | Protocol fields, effects, tones, maturity gates, effect basis, and claim/thread attribution. |
| [`docs/material-scope.md`](docs/material-scope.md) | Material profiles, index-only layer, budgets, include and required paths, and traceability. |
| [`docs/security-and-storage.md`](docs/security-and-storage.md) | Credential excludes, preflight, snapshot dedup, hardlink caveats, Basic baseline storage, retention/GC, and release export practice. |
| [`docs/research-evolution.md`](docs/research-evolution.md) | Claim timelines, thread evolution, goal association, convergence, no-state-change candidates, and limits. |
| [`docs/agent-evolution.md`](docs/agent-evolution.md) | Monitoring product boundary and targeted human involvement. |
| [`docs/release-readiness.md`](docs/release-readiness.md) | Alpha release contents, download verification, and local checks, including v0.0.17 format, digest and held-out coverage. |

Repository layout:

```text
roundweft/              CLI, Basic observation and report, research history (lifecycle, linking, model tracking, HTML report), semantic monitor, verification, storage, adapters
examples/demo/          synthetic public demo record and research root
examples/monitor-demo/  synthetic project with no pre-written audit or round file
examples/controlled-experiment/  pilot protocol for direct-audit vs Basic vs Basic+agent
examples/control-suite.json  illustrative known-change perturbation suite
evaluation/heldout_v016/  frozen v0.0.16 benchmark (retained, not re-scored)
evaluation/heldout_v017/  frozen v0.0.17 format-stratified corpus and scorer
evaluation/heldout_predict_v016.py  v0.0.16 core and extended prediction adapter
evaluation/heldout_predict_v017.py  v0.0.17 core-only prediction adapter
tests/                  standard-library unittest suite
tests/fixtures/public_case/  MIT-licensed round-09 table fixture with attribution
docs/assets/            report previews and workflow figure
docs/demo/index.html    self-contained synthetic Basic demo report
docs/demo/history.html  synthetic research-history demo (v0.0.17)
```

## Privacy and data

Roundweft's own code makes no network, telemetry, or model calls. Basic mode is entirely local: it reads Git locally when available, invokes no auditor, and writes observations, a report, and a local baseline that can contain paths, field names, numeric values, explicit-statement excerpts, and copies of selected table/text content. Treat `.roundweft/basic/` (or the chosen state directory) with the same care as the research folder.

In semantic mode, `run-audit`, `repeat-audit`, `experiments`, and `monitor` execute an external command, which may call a local or remote model or service; the built-in adapters launch their CLI and send it the snapshot. Default snapshot rules exclude credential files, and `monitor` prints the included scope before any agent call. Research files that look sensitive are reported as advisories and remain included when selected, and an external agent can read anything in the snapshot; review the preflight and add `--exclude` rules before sending material. Baseline storage caps, excludes, and removal steps are in [`docs/security-and-storage.md`](docs/security-and-storage.md); material selection is in [`docs/material-scope.md`](docs/material-scope.md).

The public tree and synthetic demos contain generic code, synthetic examples, and public documentation only. Keep local case material, review notes, local logs, and `.roundweft/` state outside any public history. See [release checks](docs/release-readiness.md).

## What's new in v0.0.17

- **Structured result formats in core.** JSON result objects (nested, array-indexed, RFC 6901 pointers) and Markdown pipe tables are compared by core, with column-name alignment for pure reorders. A changed header with added/removed/duplicate columns is explicitly `comparison_incomplete`; a stable first-column row deletion is still recorded. See [`docs/monitor.md`](docs/monitor.md) and [`docs/table-matching.md`](docs/table-matching.md).
- **Structured research records.** `claims.json` status/statement changes, open-question persistence with a new unresolved note, and protocol/config parameter changes (including Markdown backticked bullets and Python simple-constant levers) are exposed as structured candidates. YAML/XML results, R code and LaTeX tables remain outside the promised range.
- **Narrative-change candidates and homepage digest.** Changed note/paper lines produce before/after candidates (conclusion reversal, result invalidation, hypothesis or qualifier change) with lexical cues and locators. A deterministic homepage digest synthesizes the round's story once, keeps evidence links, and presents removed values as “data missing, not deleted” rather than repeating per-file events. See [`docs/monitor.md`](docs/monitor.md).
- **New report sections and demo.** Basic and Semantic reports add “首页要点”, “结构化研究记录” and “研究文字变化候选（前后文对照）” through the shared renderer. The [research-history demo](https://wanjuyu123.github.io/roundweft/demo/history.html) is regenerated for v0.0.17.
- **New frozen held-out evaluation and direct-Codex slice.** The new six-project, 107-event corpus reports supported-format recall 0.9756 / precision 0.9877 and overall recall 0.7664; unfamiliar-format recall is 0.0800, retained as an explicit gap. On the 41-fact two-project slice, direct Codex scored 41/41 while Roundweft core scored 28/41 (supported 26/27, unfamiliar 2/14), so the comparison is reported as a Roundweft gap rather than a win. See [`docs/heldout-v017.md`](docs/heldout-v017.md). The v0.0.16 benchmark remains untouched as history.

## Status

Roundweft v0.0.17 is an **Alpha**. Basic tracks file changes, row-matched CSV/TSV/TAB, XLSX/XLSM and Stata DTA tables, nested JSON results, Markdown result tables, explicit labelled statements, structured claims/questions and protocol/config parameters, and deterministic research history, including result lifecycle events, cross-file related-result candidates, file restoration candidates, narrative-change candidates and static Python model tracking; the optional semantic path adds external-agent claim and effect judgments and per-round historical verification. See [Scope and limits](#scope-and-limits) for the current boundaries and validation status, and the [changelog](CHANGELOG.md) for release notes.

## Contributors

[wanjuyu123](https://github.com/wanjuyu123) designed and maintains Roundweft.
ChatGPT and DeepSeek assisted with implementation, testing, documentation and design review.

## License

MIT. See [`LICENSE`](LICENSE).
