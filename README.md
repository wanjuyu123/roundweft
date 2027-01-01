# Roundweft

**A local, model-optional monitor for agent-assisted research iterations.**

**Alpha · v0.0.14 · Python 3.11+ · no runtime dependencies · MIT**

A result table changed. Did the estimates move, or did someone sort the rows? A note that used to say “We support H1” now says “We do not support H1.” Which version changed the wording, and which table does it cite?

Roundweft reads an existing research folder and puts the evidence side by side in an offline HTML report. Open the [three-round example](https://wanjuyu123.github.io/roundweft/demo/) or jump to [the changed conclusion and citation](https://wanjuyu123.github.io/roundweft/demo/#explicit-statements).

**Basic runs locally without a model, account or API key.** With Git, it compares revisions and shows uncommitted edits separately. Without Git, it saves a baseline on the first run and compares files on later runs. It can match table rows and compare explicitly labelled English and Chinese statements. It may miss changes in free-form prose.

**Optional semantic audits** use an external agent you choose. Roundweft checks cited locations and explicit numeric assertions, and shows disagreements alongside the recorded facts. You decide what the evidence means.

### What works in v0.0.14

| Capability | Status |
|---|---|
| **Basic (no model, no API)** | Rounds from Git history or project layout; file and code changes; CSV/TSV/TAB table and numeric changes with declared or inferred row keys; explicit-statement extraction/comparison for labelled research questions, hypotheses, methods, conclusions, and evidence citations; a deterministic **research-history** section at the top of the report (recent-round cards, timeline, method/specification changes, numeric before/after, new result tables, retraction/conclusion candidates, rollback candidates, limits); Git working-state view; continuous local baseline for Git and non-Git projects; offline HTML report. No model or network calls; the only external process is local Git. |
| **Semantic audit (optional)** | `monitor --agent ...`: round, claim, and effect judgments from an external auditor in a separate context, plus evidence-locator (L2) and explicit numeric (L3) checks resolved **per round against that round's Git-committed historical view**, with separate current-snapshot values; same-snapshot Basic facts validated by project/envelope/version/snapshot/scope; a deterministic research-history homepage ahead of the audit-led sections; explicit historical-material disclosure gate and preflight sensitive-content scan; a report separating directly checkable facts, rule-identified statements, and agent interpretation, conflict retention without adjudication, change-impact reuse, incremental audit, and report. Judgments remain model-dependent. |
| **Languages** | Locally generated Basic and semantic reports are Chinese-first with some English labels; the new explicit-statement and Basic-facts views include bilingual Chinese/English labels. The static demo pages are English, Spanish, and Simplified Chinese. The program as a whole is not trilingual. |

### What Roundweft does not claim

- **Not a truth certifier.** A verified citation, numeric assertion, or explicit labelled statement comparison shows what was recorded or changed; it does not prove a claim or make a judgment right. Roundweft is not a substitute for peer review.
- **Not a planner.** No progress percentage, no priority ranking, no next-step recommendations, no "is this topic worth it" verdict.
- **Semantic labels are model-dependent.** Roundweft validates structure and mechanical evidence; claims and effects in the semantic path are asserted by the external auditor.
- **Basic is mechanical.** It reports measured differences, explicit labelled statement changes, deterministic research-history candidates, key-match status, and explicit `unmatched`/`not_compared`/candidate warnings. It does not assign semantic effect labels or decide whether a change is progress. The public round-09 case below is a historical numeric-change detection, not scientific validation.
- **No scientific-validity acceptance is claimed.** Evidence is narrow: one public MIT-licensed project has been examined end to end, which is a single-case result, not cross-project validation.

## Quick start: Basic (no AI subscription)

Requires Python 3.11+ and, for history-aware comparison, Git. There are no third-party runtime dependencies. From a checkout of this repository:

```bash
python -m roundweft monitor ./my-research --basic

# Or install the console command:
python -m pip install -e .
roundweft monitor ./my-research --basic
```

There is nothing else to sign up for, log in to, or configure. Basic writes `<project>/.roundweft/basic/report.html`, the stable observation record `.roundweft/basic/observations.json`, a local baseline under `.roundweft/basic/baseline/`, and per-run files under `runs/0001/` (or the same layout under `--state-dir`). Keep `.roundweft/` (or your state directory) out of external sharing and version control. It makes no model or network calls and invokes no auditor; the only external process is local Git when available. It does not modify the research project or its Git history.

On a **non-Git first use**, the first successful Basic run only establishes the local baseline: `since_last_run` reports `baseline_established` and statement/table comparisons against a previous run are `not_compared` (`no_baseline`). Edit files and run Basic again to compare against that baseline; running twice with no changes must report no pseudo-changes. `.roundweft/basic/` is separate from the semantic monitor's `.roundweft/state.json`, `runs/`, and `objects/`.

What a Basic run measures:

- **Rounds and file/code change.** Git commits are activity evidence, not confirmed research rounds. Round-like paths, date-stamped work directories, and modification dates are fallbacks; low-confidence boundaries require `--accept-inferred`, a pinned `--round-strategy`, or an explicit `--rounds-file`, otherwise Basic exits 2 without writing. File and code changes are reported by category with added/removed line counts from Git history.
- **Result tables and numeric change.** CSV/TSV/TAB tables are compared with row matching: a declared key (`--table-key [PATH=]COL[,COL...]`), an inferred key from identifier-like or non-result columns, or a content-multiset check for order-only changes. If record identity cannot be established, the table is marked `unmatched` and positional differences are shown only as warning data, never counted as numeric change. Numeric summaries cover matched changed fields: changed values, mean/median before and after, direction, and deltas.
- **Git working state.** `working_state` compares `HEAD` with the current working tree (staged, unstaged, and untracked non-ignored visible files). It is displayed separately and is not added as a round.
- **Since the last run.** Every successful Basic run records a local baseline under `<state>/basic/baseline/`: hashes for visible files plus copies of selected table and text content within size caps. Later runs compare that baseline with the current working tree in `since_last_run`. The baseline is the working tree at run time, not `HEAD`, so committing after a run does not by itself clear the delta. This is the continuous monitoring path for non-Git projects as well as Git projects.
- **Explicit labelled statements.** Basic extracts clearly labelled Markdown/plain-text headings or fields for research questions, hypotheses, methods, conclusions, and evidence citations (English and Chinese). It compares Git adjacent versions per round, the uncommitted working state against `HEAD`, and the current tree against the previous baseline. Stable ids (for example `H1`, `RQ1`, `M1`, `C1`, `E1`, `假设1`) or unique context align entries; duplicates, unclear renames, templates, quotes, unmarked text, truncation, missing historical text, and missing baselines are reported conservatively as conflicts, `unknown`, or `not_compared` with reasons. Each finding carries before/after text, relative path, line numbers, versions, and a rule source. Rules only recognise explicit wording/identifiers (polarity, support wording with negation handling, method tokens, table/figure targets) and never decide research quality or truth.
- **Deterministic research history.** Both Basic and Semantic reports open with a "研究历程 / Research history" section built from local per-round evidence views: recent-round cards, full timeline, method/specification changes, numeric before/after values (including long-format `statistic,value` tables), new result tables, retraction/conclusion candidates, rollback-to-baseline candidates, notes excerpts, claim/conclusion evolution, evidence consistency, and reading boundaries. It is pattern-based and does not call a model; unclassifiable text is shown as a candidate rather than asserted unchanged. See [`docs/monitor.md`](docs/monitor.md#research-history-homepage).
- **Repetition candidates and limits.** Rounds with no file change, documentation-only changes, exact duplicate content, or repeated changed-file sets are listed as candidates with explanations, not verdicts. Formats that cannot be compared and inference limits are stated in the report.

![Top of the Basic mode report for a synthetic study](docs/assets/basic-report-demo.png)

[Open the demo in English](https://wanjuyu123.github.io/roundweft/demo/) · [Español](https://wanjuyu123.github.io/roundweft/demo/es.html) · [简体中文](https://wanjuyu123.github.io/roundweft/demo/zh.html)

The v0.0.14 research-history output (Basic, Chinese-first) is shown in the [research-history demo](https://wanjuyu123.github.io/roundweft/demo/history.html).

The demo pages use synthetic data and are available in English, Spanish, and Simplified Chinese. Locally generated reports are Chinese-first with some English labels; the new explicit-statement and Basic-facts views include bilingual Chinese/English labels. The program as a whole is not trilingual. A previous baseline created before this release loads safely; if it has no stored text copy for a changed text file, statement comparison is explicitly reported as `not_compared` (`historical_text_unavailable`) rather than as unchanged.

Row matching, baseline storage, and privacy details are in [`docs/basic-mode.md`](docs/basic-mode.md), [`docs/table-matching.md`](docs/table-matching.md), and [`docs/security-and-storage.md`](docs/security-and-storage.md). A full offline sample report built from synthetic data is at [`docs/demo/index.html`](docs/demo/index.html).

### The public round-09 regression: a historical numeric change, not validation

Basic's first real regression fixture comes from the public MIT-licensed repository [`SvenKlaassen/sensitivity-for-did`](https://github.com/SvenKlaassen/sensitivity-for-did) at a pinned commit. With no model call, Basic measured round 09 of that project as **96 → 96 rows, 46 changed rows (47.92%)**, with `mcfadden_mean` up and `mcfadden_std` down in all 46 affected rows; an earlier semantic audit had marked that round `unclear` because its snapshot lacked the prior file version. This demonstrates one historical numeric-change detection on one public project. It is **not** evidence of general accuracy, and it does not validate any scientific claim. The fixture, matching details, and exact figures are documented in [`docs/basic-mode.md`](docs/basic-mode.md) and [`docs/table-matching.md`](docs/table-matching.md).

## Quick start: optional semantic audit

The semantic path is optional. It needs an external auditor: a supported agent CLI (`codex`, `claude-code`, `gemini`, or `deepseek-harness`) installed and authenticated by you, or any other command supplied with `--runner <command...>` (must be last). Roundweft itself bundles no model. Run `roundweft agents` to see which built-in adapters are found locally. See [`docs/agent-adapters.md`](docs/agent-adapters.md) for the adapter contracts and limits.

```bash
python -m roundweft monitor ./my-research --dry-run
python -m roundweft monitor ./my-research --agent codex
# optional: add --goals-file goals.json to record researcher-owned goals
```

Or with the installed command:

```bash
roundweft monitor ./my-research --agent codex
```

The external auditor may call a local or remote model or service; review its privacy terms and the preflight scope before sending material. Basic mode never requires an auditor.

### What a semantic first run does

1. **Infers rounds.** Auto mode checks explicit `--rounds-file` declarations, then Git history (each commit affecting the project is treated as one round), then round-like paths such as `round-01.md`, then top-level date-stamped work directories such as `explore_20250116_joint/`, and finally modification dates. Multiple round-like paths with the same marker and number, such as `notes/round-04.md` and `results/round-04.csv`, are grouped into one round. If Git history exceeds `--max-rounds` (default 200) while explicit round paths or date-stamped work directories exist, auto mode falls back to those with a warning instead of failing. Git history and path-derived boundaries are medium-confidence assumptions, not recovered facts: commits are activity evidence, not confirmed research rounds. Low-confidence boundaries are shown and require `--accept-inferred`; nothing is written or audited before confirmation. Use `--dry-run` to inspect candidates and `--round-strategy auto|git|round-paths|dated-workdirs|mtime` to pin a method.
2. **Selects an agent.** A built-in adapter or your own runner; the command reports which agent was used.
3. **Preflights material scope and snapshots.** Before any agent call, it resolves a material profile. Small projects are copied fully; large projects use the `research` profile by default: notes, code, result tables, and small figures are selected within a per-file limit and budget, while bulk/raw data, archives, and the remaining files are recorded as an index-only layer with a reason. The preflight prints candidate vs selected counts/bytes, index-only categories and examples, credential-like files excluded by the default rules, and research files that look sensitive but remain included. Every candidate not copied is listed in the snapshot manifest's `material_scope.indexed_files`; its contents are never read, hashed, copied, or sent to the agent. The snapshot excludes `.roundweft/**` and credential material such as `.env`, private keys, `.ssh`, auth/token files, and cloud configuration by default. Unchanged files are served from a content-addressed object store under `.roundweft/objects/` and hardlinked when supported; otherwise they are copied. See [`docs/material-scope.md`](docs/material-scope.md) and [`docs/security-and-storage.md`](docs/security-and-storage.md).
4. **Builds same-snapshot Basic facts and audits/verifies.** Model-free Basic facts (`basic-facts.json`) are computed only from the selected files in this exact snapshot, with project id, envelope id/version, snapshot fingerprint, material-scope fingerprint, and manifest path membership validated before use; no cached facts from another project or run are mixed in. The handoff includes the facts file (`request.json`/`TASK.md`/`ROUNDWEFT_BASIC_FACTS`). The auditor runs in its own task directory. For Git-bound rounds, Roundweft also materialises each round's selected files at that round's commit under `round-evidence/<round_id>/` and gives the auditor one `files_root` per round; L2/L3 resolve each round against its own historical view and report the current-snapshot result separately. A round whose history cannot be materialised is reported as unverifiable, never silently checked against the current tree. Change-impact analysis compares the current snapshot with the last audited snapshot and decides whether to reuse the prior audit (no model call), audit only appended rounds incrementally, or re-audit the envelope. Unmonitored documentation/metadata changes and line-ending-only changes are ignored with explicit disclosure; newly added high/medium review terms in ignored docs are shown as risk signals, and `--reaudit-risky-docs` makes a high-severity signal force a full audit. Research material, cited evidence, old round sources, goal changes, and `--force` still trigger a full audit. The result is validated and merged, then L2 locator and declared L3 numeric checks run. See [`docs/incremental-audits.md`](docs/incremental-audits.md) and [`docs/monitor.md`](docs/monitor.md#historical-round-evidence-semantic-monitor).
5. **Writes the report and state.** The latest report is at `.roundweft/report.html`; each run keeps its own snapshot, audit, verification JSON, Basic facts (for audit/reuse runs), report, and metadata under `.roundweft/runs/0001/`, `0002/`, and so on. Earlier reports are never overwritten. Add `.roundweft/` to your own project's `.gitignore`. `--dry-run` writes nothing; `--check-only` does not write Basic state/baselines or the `basic-facts.json` artifact.

- **Controls historical disclosure.** Local historical verification is always allowed. Sending historical originals to an external model requires `--allow-historical-model-access` (or `ROUNDWEFT_ALLOW_HISTORICAL_MODEL_ACCESS=1`); flagged sensitive history additionally requires `--allow-sensitive-history`. Before the call, Roundweft prints the historical rounds, file counts, bytes, material categories, and a masked sensitive-content scan (`history-privacy.json`); the runner is not invoked without authorization. Reuse, check-only, Basic, and dry-run never require the flags. The scan is pattern-based and not exhaustive.
- **Shows the research history first.** Basic and Semantic reports with per-round views open with a "研究历程 / Research history" section: a short summary of recent rounds, recent round cards with before/after method and numeric changes and notes excerpts, a full timeline, a key-results-changes table, new result tables, retraction/conclusion candidates, rollback candidates, claim/conclusion evolution, and evidence consistency. It is deterministic and evidence-linked; model audit titles/summaries are labelled model interpretation, and code/result changes are never presented as proof of execution. The audit-led sections remain below.

Rerun the same command after new research activity:

- **No file or round changes:** the previous audit is reused and the agent is not called; snapshot objects are reused, and a new verification/report records the check.
- **Only unmonitored documentation/metadata or line-ending-only changes:** the prior audit is reused without calling the agent, and the changes are explicitly disclosed in `run.json`, `impact.json`, and the report. If newly added lines match review terms (for example sample leakage, retraction, erratum, or a stated error), a documentation-risk warning is shown even without a model call; `--reaudit-risky-docs` makes a high-severity signal force a full audit. `--strict-impact` forces a full audit for any changed snapshot file.
- **New rounds appended, old evidence unchanged:** an incremental delta audit reuses prior rounds, claims, and human-review records and asks the agent only for the new rounds; ignorable documentation changes may accompany the append. Snapshot objects are content-addressed, so unchanged files are linked rather than copied.
- **Changed or removed old files, remapped round sources, or `--force`:** a fresh full audit is produced. The prior round reports remain in `runs/`.
- **Research goals changed (`--goals-file`):** a full audit is run against the new goal set; omitting the option keeps the prior goals. Goals and optional thread-to-goal mappings are displayed as recorded monitoring information.
- **Data changed, but you do not want another model call:** use `--check-only`. It re-verifies current files against the last audit and exits nonzero when evidence changed or a check fails.
- **Force a re-audit with no changes:** `--force`.

The semantic report is laid out as a printed research offprint/referee dossier, not a dashboard. The homepage puts the user-facing questions first:

- **结构化记录摘要 / Record abstract:** an extractive, record-grounded summary of the recent rounds, claim movement, remaining uncertainty, and active threads. It is assembled deterministically from recorded titles, summaries, claim changes, and evidence states; it is not a new model judgment and carries a reading-boundary disclaimer.
- **研究演化摘要 / Evolution summary:** compact recorded counts and caveats for active claims, new/strengthened/weakened claims, thread activity, and the availability of a recorded goal mapping. The full evolution section contains claim timelines, thread co-occurrence, convergence/divergence series, and no-state-change candidates with alternative explanations. Branch growth is not treated as drift, and missing state change is not treated as stagnation.
- **核验状态 / Verification:** precise L2 and L3 counts, L3 coverage by round, a stamped verdict with expected/actual failures and round links, and whether evidence drift requires a new audit.
- **需要关注 / Needs attention:** evidence conflicts, re-audit/drift, claim uncertainty, verification coverage gaps, and monitoring/scope uncertainty only. This includes unmapped documentation with review terms, linked to a separate "semantic review not updated" block and never treated as a semantic verdict. It is not a research-advice or priority engine.
- **方向与收敛线索 / Direction clues:** structural monitoring signals such as main threads, record activity, and expansion patterns, explicitly marked as clues rather than truth or recommendations.
- **监测变化与材料范围 / Change impact and material scope:** when a monitor run supplies them, the report shows why the model was or was not called, which rounds were reused or re-audited, which claims were affected, and how much material was copied vs indexed-only.
- **Basic 事实与代理判断 / Basic facts and agent interpretation:** the report separates directly checkable facts from this snapshot (file changes, table summaries/comparisons with relative-path citations), rule-identified explicit statement changes (status, category/id, before/after text, line, version, rule source), and model-dependent agent interpretation (round labels, summaries, claims, citations). Agent assertions that conflict with Basic numeric facts or rule-identified wording are retained side by side and marked as conflicts; Roundweft does not choose between them.

The longer sections remain the inspectable evidence: rounds, claims, claims' before/after states, evidence references, effect bases, the research-evolution detail, the thread matrix, and the full ledger. The report works offline, uses no external fonts or requests, offers an archive-at-night dark reading theme, and does not require JavaScript for its content.

The full guide, including state layout and the incremental rules, is in [`docs/monitor.md`](docs/monitor.md). The design stance on decreasing routine human involvement is in [`docs/agent-evolution.md`](docs/agent-evolution.md).

A synthetic folder for trying `monitor` without any real research data is at [`examples/monitor-demo`](examples/monitor-demo); it has no pre-written audit record or round declaration file. It can be inspected without a model using Basic:

```bash
python -m roundweft monitor examples/monitor-demo --basic --state-dir build/monitor-demo-basic
```

## How it works

![Roundweft workflow](docs/assets/audit-flow.svg)

Roundweft is deliberately layered outside the research workflow. First, the model-free observation layer reads the project itself; the semantic layer then adds agent judgments and verification. `monitor --basic` exposes the first layer directly, while `monitor` (semantic) and the individual commands remain available when you want the full audit path:

1. `monitor --basic` infers rounds, compares Git versions of files and result tables with row matching, measures numeric change, compares the Git working tree, and tracks changes since the previous local baseline. It writes a mechanical observation record and offline report with no model call.
2. `monitor` infers rounds, snapshots the project, invokes an agent, verifies evidence, and writes a semantic report. Its state makes later runs incremental without re-initialization.
3. `init` declares the project, the audit envelope (which rounds are in scope), their source hints, and optionally a custom protocol. It creates an empty, valid draft.
4. `pack` reads an existing research project, hashes its files, and optionally copies them into a snapshot bundle. The working agent does not need to adopt a framework or add markers.
5. `brief` writes a self-contained auditor handoff for a person or a separate-context agent. `run-audit` can instead invoke an external command or built-in `--agent` against that handoff.
6. The auditor records, for each round, an effect vector, one primary effect, evidence locations, and optional maturity-gate assessments. The auditor also maintains a small list of `claims` and, for each round where a claim's evidence state, scope, disposition, or maturity changes, a `claim_changes` entry with explicit before/after states and evidence. A `deepen` or `correct` round effect must point to a verified claim change or passed gate through `effect_basis`; numeric claims carry explicit `value_checks`. `run-audit` or `import-audit` validates that the labelled record belongs to the declared project, envelope, round set, goals, and protocol, then merges it into the draft. Project, envelope, goals, and protocol remain the researcher's.
7. `evidence` verifies every cited file and locator and writes SHA-256 hashes (L1/L2). `values` checks the explicit numeric assertions in `value_checks` against the cited CSV/TSV cells or numeric XLSX cells (L3). A failed, ambiguous, or unsupported assertion is visible and makes `values` exit nonzero. `monitor` and `render --project-root` run both checks and show them in the report.
8. `compare-audits` measures agreement across independently produced audits; `repeat-audit` runs the same external auditor several times on one snapshot in separate task contexts and reports disagreements. `experiments` applies declared perturbations to isolated copies, re-runs the auditor on each, and evaluates invariants. Human blind labeling remains optional.
9. `calibration --blind` exports a sheet for optional independent human labeling; `blind-review` records and compares it. `calibration`/`calibrate` remain the separate adjudication path for confirmations and corrections. `render` writes one self-contained HTML report.

The approach borrows mechanisms from existing work rather than claiming them as new: external claim/evidence state and evidence gates from [ResearchLoop](https://arxiv.org/abs/2605.28282), independent refereeing and dead-end preservation from [Labyrinth exploration](https://github.com/nasqret/labyrinth-exploration), artifact diffs and numeric checks from [research-diff](https://github.com/simplifiedmachine/research-diff), and trajectory-level evaluation from [ARA](https://arxiv.org/abs/2604.24658) and [StatefulDiscovery](https://arxiv.org/abs/2606.11851).

The specific gap is narrower: **post-hoc auditing of projects that did not adopt any research framework and have no instrumentation.** This is an evidence-grounded second reader, not an objective third-party certification.

## Try the synthetic semantic demo

No third-party packages are required. Use Python 3.11 or newer. The demo data is synthetic.

```bash
python -m roundweft validate examples/demo/audit.json
python -m roundweft evidence examples/demo/audit.json --project-root examples/demo/research --out build/demo-evidence-manifest.json
python -m roundweft values examples/demo/audit.json --project-root examples/demo/research --out build/demo-value-report.json
python -m roundweft calibration examples/demo/audit.json --out build/demo-calibration.tsv
python -m roundweft calibration examples/demo/audit.json --out build/demo-blind.tsv --blind
python -m roundweft render examples/demo/audit.json --project-root examples/demo/research --out build/demo-report.html
```

Open `build/demo-report.html` directly in a browser. It works offline.

The report opens with a record abstract, record-ledger counts, recent rounds, a monitor strip, verification state, attention list, and direction clues, followed by the full research ledger. It uses paper-and-ink serif typography, folio numerals, double-rule section heads, marginal notes, tabular figures, and a stamped verdict instead of a card dashboard. A numbered contents rail follows the section you are reading. Round effects appear in a compact tally table; claims appear as before/after state records; an optional blind-review section compares independent human labels with the AI draft; the thread matrix marks **involvement only**, never effect or progress; and the round ledger includes effect filters, local full-text search, and expand/collapse controls. Each round also shows the structured `effect_basis` behind its `deepen`/`correct` labels. All scripts and styles are inline, with no external fonts or network requests. Without JavaScript, the full ledger and report still render and all rounds remain visible. Printing switches to a light A4 layout for PDF or paper. If `render` is run without `--project-root`, the report explicitly says that evidence verification was **not run** rather than implying that it passed.

```bash
python -m unittest discover -s tests -v
```

On Windows, prefix commands with `python -X utf8` if your terminal cannot display Chinese.

## Automated reliability checks

Human blind labeling is optional. The main semantic reliability path is mechanical and repeatable:

- **Monitoring and report-level verification.** `monitor` re-runs evidence and value checks on every run. The homepage shows exact L2/L3 counts, L3 coverage by round, hard failures with expected/actual values and round links, and whether evidence drift requires a new audit. If verification was not run, the report says so explicitly.
- **L3 numeric assertions.** `value_checks` binds a numeric claim to exact cited cells and operators. `values` verifies CSV/TSV cells and numeric XLSX cells, preserving failures, ambiguity, and unsupported forms instead of coercing display strings such as `0.028***` or `(0.009)`.
- **Repeated audits and agreement.** `repeat-audit` runs an external auditor several times on one snapshot in separate task directories; `compare-audits` compares audits from any runs or models. Reports show unanimity, pairwise overlap, and every run's raw labels. They never pick a majority label or a "best" run.
- **Known-change controls.** `experiments` applies declared perturbations (rename, copy, delete, append/replace text, add files, replace a CSV cell) only to isolated copies, re-runs the external auditor on baseline and each case, and evaluates explicit invariants such as "a rename must not be labelled deepen".
- **Optional human reference.** Blind labels remain available for disagreement arbitration or external review, but they are not a required acceptance gate.

These checks make reliability *testable*; they do not certify truth. L3 coverage is limited to declared assertions and does not parse arbitrary prose; a failed check means a citation no longer matches, while a passing check does not prove a judgment. Repeat runs can share a model's prior even with separate contexts. The experiment harness verifies declared labels and invariants; it does not judge whether the invariants themselves are the right scientific standard. The [automation validation guide](docs/automation-validation.md) documents the formats, limitations, and cost tradeoffs.

## Generic workflow

The researcher declares the envelope and, ideally, which artifacts belong to each
round. Source paths are relative to the research root. Create `rounds.json`:

```json
[
  {"id": "01", "paths": ["notes/round-01.md"], "note": "Opening notes."},
  {"id": "02", "paths": ["results.csv", "figures/figure-2.csv"]}
]
```

```bash
python -m roundweft init audit/work --project-id my-project --title "My project" --rounds-file rounds.json --envelope-id env-1
```

`init` derives `round_ids` from the file and stores the hints under
`envelope.round_sources`. The hints are optional; without them, use
`--round-id 01 --round-id 02`, and the auditor must reconstruct the boundaries.
Goals are optional; declare them before import with `--goals-file goals.json`
(a JSON list using the record's goal fields). Auditor output must keep those goals
unchanged. A thread in an audited record may optionally carry `goal_ids`, a
non-empty list of declared goal ids that records a monitoring association. Omitting
the mapping is normal; Roundweft does not infer goal relevance semantically.

Freeze the research project into a snapshot. The output must be outside the project root and either absent or empty:

```bash
python -m roundweft pack ./research --out audit/snapshot-01 --case-id my-project-01
```

The snapshot directory contains `pack.json` plus `files/`. The manifest records relative paths, sizes, and SHA-256 hashes; it never stores the absolute source path. By default `.git/**`, tool caches, virtual environments, and credential-like files (`.env`, private keys, `.ssh/**`, auth/token files, cloud configuration, and similar) are excluded. `pack` defaults to the `auto` material profile: small projects are copied fully; large projects select notes, code, result tables, and small figures within limits and record the remaining files as an index-only layer in `material_scope.indexed_files`. Use `--scope-profile full` to copy all non-excluded files, or `--scope-profile research` with `--scope-budget-mb`/`--scope-max-file-mb` to bound the copy explicitly. Inspect the printed scope or use `--include`/`--exclude`; the full rules are in [`docs/material-scope.md`](docs/material-scope.md) and [`docs/security-and-storage.md`](docs/security-and-storage.md). An auditor needs copied contents, so do not use `--manifest-only` for a real audit.

Build a handoff packet for a person or an agent:

```bash
python -m roundweft brief audit/work/audit.json --snapshot audit/snapshot-01 --out audit/brief-01
```

The packet contains `TASK.md`, `request.json`, the base draft, and the snapshot manifest. It names the snapshot root and output path, and it checks that every declared round-source hint exists in the snapshot. Roundweft does not send the packet anywhere; you decide who or what reads it.

Or run an external auditor command directly. The command receives the handoff in a working directory, with `{task}`, `{request}`, `{base}`, `{manifest}`, `{snapshot}`, `{output}`, and `{workdir}` placeholders and `ROUNDWEFT_*` environment variables:

```bash
python -m roundweft run-audit audit/work/audit.json --snapshot audit/snapshot-01 --out audit/merged.json --runner your-auditor --task {task} --output {output}
```

`--runner` must be the last option. The external auditor must be able to read the handoff files and write one valid audit record to the output path. Roundweft verifies the snapshot before and after the run, so a runner that changes the snapshot is rejected. The imported result is forced to `review.status: ai_draft`; automatic runner output containing `human_reviewed` or calibration entries is rejected.

See [`docs/auditor-runners.md`](docs/auditor-runners.md) for the full runner contract and environment variables.

For a manually produced record, use `import-audit`:

```bash
python -m roundweft import-audit audit/incoming.json --base audit/work/audit.json --out audit/merged.json
```

Both import paths refuse a base that already contains audited rounds. To revise an audit, keep the old record and start a new draft revision; do not silently overwrite labels. The incoming record must use the same project id, envelope id and version, round ids, goals, and resolved protocol.

Export, fill, and apply the researcher calibration:

```bash
python -m roundweft calibration audit/merged.json --out audit/calibration.tsv
# Fill human_decision and, for revisions, the corrected_* columns.
python -m roundweft calibrate audit/merged.json audit/calibration.tsv --out audit/calibrated.json --reviewer "Your Name"
```

The TSV accepts `confirm` / `revise` / `uncertain` (also `agree` / `disagree`, and common Chinese equivalents). `revise` requires `human_note`, `corrected_primary_effect`, and `corrected_effects`; optional corrections are `corrected_summary` and `corrected_thread_ids`. `uncertain` also requires a note. The calibrated JSON keeps the original rounds and appends decisions under `calibrations`. The report applies the latest revision. `review.status` is set to `human_reviewed` only when every round's latest decision is `confirm` or `revise`; otherwise it is set to `ai_draft`.

For a blind first pass, export the sheet with `--blind`:

```bash
python -m roundweft calibration audit/merged.json --out audit/blind.tsv --blind
# Fill human_primary_effect, human_effects, human_thread_ids, and human_note
# independently, without looking at the AI labels.
python -m roundweft blind-review audit/merged.json audit/blind.tsv \
  --out audit/blind-reviewed.json --reviewer "Your Name"
```

The blind sheet contains `round_id`, the researcher-declared `round_sources` (or `not declared`), the shared `available_threads` and `available_effects` vocabularies, and four blank human columns: `human_primary_effect`, `human_effects`, `human_thread_ids`, and `human_note`. It omits the round's title field, AI summary, AI effect labels, and AI-selected evidence references. The vocabularies are audit-wide definitions, not per-round AI answers; they let the reviewer label the round in the same terms without seeing the AI's assignment. Thread names can overlap wording in a round title, and a blind reviewer cannot yet add a new thread definition; both remain limitations of the workflow.

`blind-review` records the independent labels in `blind_reviews` and compares them automatically with the frozen AI draft. It keeps `review.status` as `ai_draft`; blind agreement is evidence about the instrument, not final calibration. The report adds a blind-review section with coverage, exact-match rates, Jaccard overlaps, and every AI/human pair. Disagreements are not averaged away. Use the normal `calibration` and `calibrate` sheet afterwards for adjudication. Blind labeling must be recorded before any calibration decisions; `calibration --blind` refuses an already-adjudicated record, and `blind-review` rejects one. Human blind labeling remains optional and uncollected; no acceptance gate depends on it.

Finally verify the cited files and build the report:

```bash
python -m roundweft evidence audit/calibrated.json --project-root ./research --out audit/evidence.json
python -m roundweft render audit/calibrated.json --out audit/report.html
```

`evidence` checks every cited file and every locator. Locators that name a CSV/TSV field value, row range, column set, code/text line range, or XLSX sheet/cell can be verified mechanically. `whole file` is reported explicitly as `whole_file`, not silently counted as verified. Add `--strict-locators` to fail the command unless every reference is verified. The manifest also lists per-clause details and aggregate counts. Claim-level evidence references in `claim_changes` are checked alongside round-level references.

See [`docs/evidence-locators.md`](docs/evidence-locators.md) for the locator grammar, status meanings, and L2 limits.

Roundweft reads the research project and never modifies it; the snapshot is verified before and after an external run, and a changed snapshot is never imported. `init`, `pack`, `brief`, `run-audit`, `import-audit`, and `calibrate` refuse to overwrite their inputs or a non-empty/existing output path. Use a new path to preserve the earlier record.

## Configurable protocol

The default six effects and six maturity gates are defined in [`roundweft/protocol.py`](roundweft/protocol.py). A protocol is optional in the JSON record; when omitted, the default is used. `init` embeds the resolved protocol so an audit is self-describing. The report reads labels, English labels, glyphs, tones, and descriptions from that protocol instead of hard-coding them.

Round-level labels use the protocol's effect vocabulary:

- **Deepen** — an existing claim gained support, counterevidence, or a clearer boundary, or an open question was answered; it requires a verified `effect_basis`;
- **Correct** — a previously supported claim was weakened, narrowed, or withdrawn; it needs a counterevidence or boundary basis;
- **Expand** — a new thread, question, or claim was opened;
- **Maintain** — reproducibility or verifiability improved without a claim change;
- **Spin** — work happened, but no research state changed;
- **Unclear** — the available evidence is insufficient.

These six labels are the default protocol, not a fixed ontology. A project can embed its own effect vocabulary, tones, and maturity gates. **Round effects are never attributed to every thread a round touches.** Claim movement is recorded separately through `claims` and `claim_changes`; thread-level progress is read only from those records. The report never reduces the record to a single progress percentage.

An effect declares:

- `id` — stable slug used in round labels;
- `label` and optional `label_en` — display text;
- `glyph` — short matrix marker (defaults to the first character of `label`);
- `tone` — one of the six built-in visual tones: `deepen`, `correct`, `expand`, `maintain`, `spin`, `unclear`;
- `description` — shown in the report's protocol key;
- `requires_evidence` — whether a round with this primary effect must cite a file (default `true`).

`requires_evidence` replaces the old hard-coded "unclear may omit evidence" rule. A custom protocol can define a different abstention label, or require evidence for every effect. Labels and descriptions may be in any language.

`maturity_gates` is an optional list of protocol-defined gates (`id`, `label`, optional `label_en`, optional `description`). A round may record assessments under `gates`:

```json
{"id": "g1", "status": "passed", "note": "Question and scope are explicit."}
```

Status is `passed`, `not_met`, or `not_assessed`. Gate definitions alone are not scores; only recorded assessments appear in the round ledger. A non-`not_assessed` gate needs at least one evidence reference on the round.

See [`docs/protocol.md`](docs/protocol.md) for the full field reference and a custom-protocol example. Changing the vocabulary or ladder should produce a new protocol version; labels from different protocols are not mixed.

## Commands

| Command | Purpose |
|---|---|
| `monitor <project-root> --basic` | Model-free Basic mode: infer rounds, compare Git versions of files, code, CSV/TSV/TAB result tables with row matching, and explicitly labelled statements, measure numeric change, compare the Git working tree and explicit-statement changes, and diff against the previous local baseline. No agent, API, or prior audit is required. Supports `--table-key [PATH=]COL[,COL...]`, `--rounds-file`, `--round-strategy`, `--max-rounds`, `--accept-inferred`, `--title`, and `--state-dir`. |
| `monitor <project-root> [--agent codex \| --runner <command...>]` | Semantic mode: preflight material scope, infer rounds, snapshot with object reuse, compute validated same-snapshot Basic facts, run an auditor (reuse, incremental, or full per change-impact analysis), verify evidence and L3 assertions, and write the report plus state with the facts/rules/agent and conflict panels. Supports `--dry-run`, `--check-only`, `--force`, `--rounds-file`, `--round-strategy`, `--max-rounds`, `--goals-file`, `--scope-profile auto\|research\|full`, `--scope-budget-mb`, `--scope-max-file-mb`, `--strict-impact`, `--verify-history`, `--reaudit-risky-docs`, `--state-dir`, and `--no-dedup`. |
| `agents` | List built-in agent adapters and whether their CLI is found locally. |
| `validate <audit.json> [--strict-warnings]` | Validate schema, protocol, labels, gates, bases, and blind-review snapshots; print advisory claim-direction warnings, optionally failing on them. |
| `init <dir>` | Create an empty audit draft with a declared envelope. |
| `pack <project-root> --out <dir> [--scope-profile auto\|research\|full]` | Material-scoped snapshot bundle with a traceable index-only layer when the research profile applies. |
| `storage <project-root> [--state-dir <dir>] [--verify] [--gc \| --prune-keep N] [--apply] [--json]` | Inspect storage cost, verify historical snapshots/audits/evidence paths, plan or delete orphan objects, and plan or prune old snapshot files while keeping audit/report metadata. |
| `brief <draft.json> --snapshot <dir> --out <packet-dir>` | Write a self-contained auditor handoff. |
| `run-audit <draft.json> --snapshot <dir> --out <new.json> [--agent codex \| --runner <command...>]` | Run an external auditor, validate its record, and import it. Built-in adapters: `claude-code`, `codex`, `gemini`, `deepseek-harness`. |
| `import-audit <incoming.json> --base <draft.json> --out <merged.json>` | Merge validated labels into an unlabeled draft. |
| `calibration <audit.json> --out <sheet.tsv>` | Export a blank adjudication sheet with AI labels for confirm/revise decisions. |
| `calibration <audit.json> --out <blind.tsv> --blind` | Export an independent blind-label sheet with AI titles, labels, summaries, and selected evidence omitted. |
| `blind-review <audit.json> <blind.tsv> --out <new.json> --reviewer <name>` | Record independent human labels and compare them with the frozen AI draft; does not mark the record human-reviewed. |
| `calibrate <audit.json> <sheet.tsv> --out <new.json> --reviewer <name>` | Append confirmations and corrections without changing the input. |
| `evidence <audit.json> --project-root <dir> --out <manifest.json> [--strict-locators]` | Verify and hash cited files; check locators; optionally require every locator to be verified. |
| `values <audit.json> --project-root <dir> --out <report.json>` | Check explicit L3 numeric assertions against cited CSV/TSV cells or numeric XLSX cells; exits nonzero unless every group is verified. |
| `compare-audits <audit1> <audit2> [...] --out <report.json>` | Compare independently produced audits of one envelope; report unanimity, pairwise overlap, and disagreements without majority voting. |
| `repeat-audit <draft.json> --snapshot <dir> --runs <n> --out-dir <dir> --runner <command...>` | Run one external auditor multiple times on one snapshot in separate task contexts and write an agreement report. |
| `experiments <draft.json> --project-root <dir> --suite <file> --out-dir <dir> --runner <command...>` | Apply declared perturbations to isolated copies, re-run the external auditor, and evaluate declared invariants. |
| `render <audit.json> --out <report.html> [--project-root <dir>]` | Write the self-contained report; with `--project-root`, run L2/L3 verification and embed its state, coverage, and failures. |

Run `python -m roundweft --help` or a subcommand with `--help` for options.

## Record model

```json
{
  "schema_version": "0.7",
  "project": {"id": "demo", "title": "Demo"},
  "review": {"status": "ai_draft"},
  "envelope": {
    "id": "env-a",
    "version": 1,
    "name": "One round",
    "round_ids": ["01"],
    "round_sources": [
      {"id": "01", "paths": ["results.csv"], "note": "Initial results table."}
    ],
    "extends_future": false
  },
  "goals": [],
  "threads": [{"id": "T1", "name": "Main thread"}],
  "claims": [
    {
      "id": "C1",
      "thread_id": "T1",
      "statement": "The treatment improves the primary outcome."
    }
  ],
  "blind_reviews": [],
  "rounds": [
    {
      "id": "01",
      "title": "Open a question",
      "primary_effect": "expand",
      "effects": ["expand"],
      "thread_ids": ["T1"],
      "summary": "A new thread is opened.",
      "evidence_refs": [{"path": "results.csv", "locator": "columns=treatment,outcome"}],
      "value_checks": [
        {
          "id": "V-01-1",
          "statement": "The reported estimate is positive.",
          "assertions": [
            {
              "path": "results.csv",
              "locator": "row=2",
              "field": "estimate",
              "op": "gt",
              "expected": 0
            }
          ]
        }
      ],
      "claim_changes": [
        {
          "claim_id": "C1",
          "change": "introduced",
          "before": {
            "evidence": "untested",
            "scope": "Unspecified.",
            "disposition": "proposed",
            "maturity": "unassessed"
          },
          "after": {
            "evidence": "untested",
            "scope": "Primary outcome; no estimate yet.",
            "disposition": "proposed",
            "maturity": "unassessed"
          },
          "note": "The question is opened; no estimate exists yet.",
          "evidence_refs": [
            {"path": "results.csv", "locator": "columns=treatment,outcome"}
          ]
        }
      ]
    }
  ]
}
```

Validation rejects unknown effects for the record's protocol, a primary effect outside its vector, missing evidence for an effect that requires it, duplicate ids, unsafe evidence paths, unknown gates, invalid claim transitions, missing or mismatched effect bases, invalid blind-review snapshots, and invalid calibration corrections. Goals are optional; a pending goal needs no statement. An empty draft may declare planned round ids before any labels exist. Evidence references require a safe relative path and a locator. `round_sources`, when present, must cover every declared round id and use safe relative paths.

A claim declares a stable `id`, the `thread_id` it belongs to, and a one-sentence `statement`. Each `claim_changes` entry names the claim, one of `introduced` / `strengthened` / `weakened` / `narrowed` / `unchanged` / `withdrawn`, and explicit `before` and `after` snapshots with four fields:

- `evidence`: `untested`, `insufficient`, `suggestive`, `mixed`, `supported`, or `contested`;
- `scope`: a non-empty statement of where the claim is taken to hold;
- `disposition`: `proposed`, `active`, `narrowed`, `disputed`, or `retired`;
- `maturity`: `unassessed`, `provisional`, `tested`, or `replicated`.

A claim change needs a note (except `unchanged`) and at least one evidence reference. Its thread must be listed in the round's `thread_ids`. The next `before` state must equal the previous `after` state for that claim; an `unchanged` entry must have identical before/after states; a `withdrawn` claim must end with disposition `retired`. Every declared claim must appear in at least one round, and a record with audited rounds must contain at least one claim. These rules make the claim timeline programmatically checkable and stop round effects from being used as thread-level progress.

If a round's `effects` vector contains `deepen` or `correct`, it must also carry `effect_basis`. Each entry names the effect and either a claim change in that round (`support_gained`, `counterevidence`, `boundary_identified`, `question_resolved`) or a passed gate (`maturity_check`, `alternative_excluded`), with a required note. The mappings are checked mechanically: for example, `support_gained` requires a `strengthened` claim change, and `counterevidence` requires `weakened` or `withdrawn`. A new claim alone is not deepening; it is `expand`.

`blind_reviews` stores independent human labels: each entry has `round_id`, `reviewer`, optional `reviewed_at`, a frozen `ai` label snapshot matching the raw AI draft, an independent `human` label with `primary_effect` / `effects` / `thread_ids`, and a required `note`. The record's `review.status` stays `ai_draft`; blind agreement is reported separately from adjudication. `calibration --blind` and `blind-review` produce these entries.

`value_checks` declares explicit L3 numeric assertions. Each group has an `id`, a human-readable `statement`, optional `note`, and non-empty `assertions`; each assertion names a cited `path`, a row-selecting `locator`, a `field` (for CSV/TSV; omitted for an XLSX cell), an `op` (`eq`/`ne`/`lt`/`le`/`gt`/`ge`/`approx`), a finite numeric `expected`, and optional non-negative `tolerance`. Every assertion path must also be cited in that round's evidence references or claim changes. The free-text statement is not parsed: L3 verifies the explicit numeric relation, not whether the prose is fully supported.

Roundweft also reports advisory claim-direction warnings, such as `strengthened` while evidence moves from `supported` to `insufficient`, or `narrowed` with unchanged scope and disposition. `validate` prints them and supports `--strict-warnings`; the report shows them inline. Warnings are not schema errors, and `mixed`/`contested` transitions are excluded from the monotonic rules rather than forced onto a simple order.

The schema records evidence locations, round-effect bases, blind labels, and audit judgments, not a claim of truth. Goals distinguish `ultimate` / `stage` and `existing` / `pending`; the target axis is not scored when success conditions are absent.

## What is still missing

- **Basic-mode coverage and row matching.** Numeric/result comparison is limited to CSV/TSV/TAB tables with supported key matching. XLSX, Parquet, DTA, PDFs, and other binary formats are reported as changed but not parsed. Declared keys are validated; automatic key inference is heuristic, and a table with no reliable key is reported `unmatched` rather than diffed. Order-only detection requires an identical row multiset. Repetition is a small set of mechanical candidates, not a judgment that work is redundant.
- **Non-Git history and working state.** A non-Git project gets a continuous local baseline from its first Basic run onward; Roundweft cannot reconstruct pre-baseline file versions, so continuous numeric comparison starts with that first successful run. The Git working-state view is a snapshot of the current tree, not a round. Git commits are activity rounds, not confirmed research rounds.
- **Basic baseline storage.** Baseline objects hold copies of selected table and text content. They are for change detection, not for archival integrity; the size caps, exclusions, and removal steps are in [`docs/security-and-storage.md`](docs/security-and-storage.md). A missing baseline is reported as `baseline_established`; a corrupt or unreadable baseline is reported as `unavailable` and re-established by a later successful run, never treated as "no changes".
- Automatic reconstruction of arbitrary claims, evidence scopes, and semantic interpretation from unmarked prose. Basic extracts and compares only explicitly labelled Markdown/plain-text headings or fields; full claim/effect judgments still require the auditor.
- A bundled independent auditor. The external-command interface can invoke any auditor you supply, but no reference inference implementation or accuracy evaluation is included.
- A claim-level human calibration workflow. Claim states can be edited in the JSON and are independently auditable, but the current calibration TSV covers round labels; the report marks claim states as requiring separate review.
- Broad L3 coverage: `values` checks explicit assertions only. It does not parse free-form prose, ranges, display strings with significance stars or parentheses, or non-numeric XLSX cells. Coverage is exactly what the auditor declares.
- Live agent validation: the Codex adapter and its command/output contract have been exercised live on synthetic projects and on one public MIT-licensed research repository. The Claude Code path stopped at an authentication boundary in that environment; the Gemini CLI and DeepSeek Harness adapters are covered only by deterministic fake CLIs. No live run has yet covered all adapters, multiple models, or an unpublished project. The v0.0.11 locator-format prompt has unit coverage but was not re-tested live, so the latest live semantic-audit result remains the earlier one.
- Real-project generalization: one public MIT-licensed empirical replication project (12 Git rounds) was run end to end. The first semantic audit with Codex took about 170 seconds and 44,255 tokens; the no-change rerun made zero model calls and reused a canonical-identical audit. Its 27 L2 locators were 16 verified, 8 failed, 3 unparsed, and its 13 L3 assertions in 3 groups all verified; Roundweft reported verification as failed rather than hiding the locator errors. This is a single-case first-use result, not cross-project validation.
- Public Basic regression: with no model call, Basic measured round 09 of that public project as **96 → 96 rows, 46 changed rows (47.92%)**, with `mcfadden_mean` up and `mcfadden_std` down in all 46 affected rows. The earlier semantic audit had marked that round `unclear` because its snapshot lacked the prior file version. This is one real historical numeric-change detection case, not evidence of general accuracy or of scientific validity.
- Documentation-risk signals are keyword/line-diff heuristics over ignored documentation. They do not understand meaning, can miss paraphrases or removal-only edits, and can over-flag legitimate uses (for example an ML README mentioning data leakage). `--reaudit-risky-docs` triggers only on high-severity signals; medium signals remain warnings.
- Real multi-run validation: the repeated-audit and perturbation harnesses exist and are tested with deterministic fixtures, but no real three-run external audit, complete A–J control suite with independent auditors, or multi-model agreement study has been run.
- A real spin/maintenance-only negative sample, cross-project held-out validation, and evaluation of whether the labels add information beyond a careful README summary.
- Later-outcome validation and long-term tracking of whether flagged risks materialized.
- Incremental audits are append-only. Only newly added rounds can be audited against an existing record, and only when prior snapshot files, prior round-source paths, and the prior round prefix are unchanged. Editing or removing an old file, remapping an old round, changing earlier labels, or forcing a run triggers a full re-audit; a delta cannot repair an earlier audit or reconsider old claims unless the new round records that change.
- Change-impact reuse is intentionally narrow. Only recognized documentation/metadata and verified line-ending-only changes can avoid a full audit; monitored or unmapped research material, same-content renames of monitored files, goal changes, and unavailable old snapshot content trigger conservative re-audits. Roundweft never rewrites prior audit paths for a rename and does not yet perform claim-level focused re-audits for changed old evidence.
- Material scope is a path/extension/size policy, not content understanding. Indexed-only files are not read, copied, or available to the auditor; an important file can be missed by the heuristics unless it is explicitly included or the profile/budget is raised. Every indexed-only path and reason is listed in the manifest, but the user remains responsible for reviewing the preflight and avoiding invisible selection bias.
- Storage retention is explicit: `storage --prune-keep N --apply` removes `snapshot/files` for older semantic runs while keeping their audit, report, and manifest metadata; later `--gc --apply` can reclaim unreferenced objects. There is no automatic retention/GC for semantic runs, no automatic object-store integrity repair, and snapshots are still not an operating-system write-protection boundary. Basic baseline objects are replaced with the baseline and are not managed by the semantic `storage` command.
- Direction and goal monitoring is descriptive. Goal-to-thread association exists only when a record carries optional `thread.goal_ids`; Roundweft does not infer it semantically, and it does not detect off-course work or recommend changing direction. Claim timelines and convergence/repetition counts are extractive from recorded states and have not been validated against researcher judgment.
- Snapshot reuse uses hardlinks when available, so snapshot files must be treated as read-only. A snapshot is not a write-protected sandbox and a program running with your user permissions could still modify linked content; use `--no-dedup` to copy files instead. See [`docs/security-and-storage.md`](docs/security-and-storage.md).
- Recovering arbitrary round boundaries from unstructured work logs or agent-session transcripts. Inference uses Git history, round-like paths, date-stamped work directories, and modification dates; weak or ambiguous evidence requires confirmation instead of inventing a timeline.


## Privacy and release boundary

Roundweft's own code makes no network, telemetry, or model calls. Basic mode (`monitor --basic`) is entirely local: it reads Git locally when available, invokes no auditor, and makes no network calls. It writes observations, a report, and a local baseline that can contain paths, field names, numeric values, explicit-statement excerpts, and copies of selected table/text content; treat `.roundweft/basic/` with the same care as the research folder. The baseline tracks at most 2,000 visible files (hashing capped at 32 MiB per file) and copies selected CSV/TSV/TAB tables up to 5 MiB and code/config/research-record text up to 1 MiB per file, within a 32 MiB / 1,000-object budget. Statement extraction reads only visible changed Markdown/plain-text files from the same filtered change set, within a 1 MiB per-file and 8 MiB per-comparison budget; it does not expand into hidden, sensitive, state-directory, symlinked, or escaped paths. Git's `.gitignore` is not applied to the baseline, so a Git-ignored but otherwise visible file can still be hashed or copied; the Git working-state view does exclude ignored files. Basic has no `--exclude` option. To reset Basic state, delete `.roundweft/basic/` (or the chosen `--state-dir`); deleting only `.roundweft/basic/baseline/` re-establishes the baseline on the next run. Semantic state under `.roundweft/runs/`, `objects/`, and `state.json` is separate. See [`docs/security-and-storage.md`](docs/security-and-storage.md) for baseline caps, exclusions, and removal commands.

In semantic mode, `run-audit`, `repeat-audit`, `experiments`, and `monitor` execute an external command, which may call a local or remote model or service; the built-in adapters launch their CLI and send it the snapshot. Review the runner and its privacy terms before use, and do not send unpublished or sensitive material to a remote service without authorization. Default snapshot rules exclude credential files (`.env`, private keys, `.ssh`, auth/token files, cloud configuration, and similar), and `monitor` prints the included scope before any agent call. Same-snapshot Basic facts include only relative paths, table summaries, and explicit labelled statement excerpts from files that are already selected in the snapshot manifest; indexed-only, excluded, hidden and sensitive files are never read into the facts file, and facts are validated against the current snapshot/scope/version before handoff and after the runner returns. The material profile further limits what is copied: indexed-only files are never read, hashed, copied, or sent to the agent, but their paths, sizes, categories, and reasons are stored in the local manifest index. This is a safety net, not a guarantee: credential material can have unusual names, research files that look sensitive (interviews, participant data, unpublished notes) are reported only as advisories and remain included when selected, and an external agent may read anything in the snapshot. Review the preflight and add `--exclude` rules before sending material to a remote service. The full rules, storage lifecycle, and caveats are in [`docs/security-and-storage.md`](docs/security-and-storage.md) and [`docs/material-scope.md`](docs/material-scope.md).

The public tree and synthetic demos contain generic code, synthetic examples, and public documentation only. Keep local case material, review notes, local logs, and `.roundweft/` state outside any public history. See [release checks](docs/release-readiness.md).

## Repository map

```text
roundweft/              Basic observation/row-matching/baseline/working-state/statement-comparison/report, Basic facts + conflict panel, semantic monitor, material scope, safety, change impact, storage lifecycle, incremental audits, four agent adapters, protocol, schema, scaffold, pack, handoff, merge, evidence, value checks, agreement/repeat, experiments, verification, insights/evolution, calibration, report, CLI
examples/demo/           synthetic public demo record and research root
examples/monitor-demo/   synthetic project with no pre-written audit or round file
examples/control-suite.json  illustrative known-change perturbation suite
tests/                   standard-library unittest suite
tests/fixtures/public_case/  MIT-licensed old/new round-09 table fixture with attribution
docs/assets/             report previews and workflow figure
docs/demo/index.html     self-contained synthetic Basic demo report
docs/basic-mode.md       model-free observation schema, row matching, explicit statement comparison, baseline, working state, limits, and the public round-09 regression
docs/table-matching.md   declared/inferred row keys, order-only handling, unmatched warnings, and matching limits
docs/release-readiness.md Release contents and download checks
docs/monitor.md          monitoring, round inference, state layout, and incremental rules
docs/material-scope.md   material profiles, index-only metadata, budgets, and traceability
docs/security-and-storage.md credential excludes, Basic baseline storage, object reuse, hardlink caveats, storage retention/GC, history verification, clean export practice
docs/incremental-audits.md incremental delta brief, change-impact reuse rules, and failure modes
docs/research-evolution.md claim timelines, thread evolution, goal association, convergence, and no-state-change caveats
docs/agent-adapters.md   built-in Claude Code, Codex, Gemini CLI, and DeepSeek Harness adapters
docs/agent-evolution.md  monitoring product boundary and targeted human involvement
docs/protocol.md         protocol and round-gate reference
docs/evidence-locators.md locator grammar, status meanings, and L2 limits
docs/automation-validation.md L3, repeated audits, agreement, and controlled experiments
docs/auditor-runners.md  external auditor handoff and runner contract
CHANGELOG.md             version-by-version milestone summary
MANIFEST.in              explicit sdist file list
LICENSE                  MIT
```

## Status

Roundweft v0.0.14 is an **Alpha**. Basic tracks file changes, matches rows in result tables and explicit labelled statements, and compares local snapshots with or without Git. Both Basic and optional Semantic reports now show deterministic per-round research history; Semantic verification binds each round's evidence to its Git commit and separates historical from current values. Real-model validation remains limited to small synthetic multi-round projects; cross-format and controlled-experiment validation are incomplete.

Known gaps remain listed under [What is still missing](#what-is-still-missing). Do not use Roundweft to evaluate people, to certify truth, or as a substitute for peer review. The intended use is a researcher's own, inspectable second reader and monitor: evidence first, judgment second, and independent checks before optional human arbitration.

## Contributors

[wanjuyu123](https://github.com/wanjuyu123) designed and maintains Roundweft.
ChatGPT and DeepSeek assisted with implementation, testing, documentation and design review.

## License

MIT. See [`LICENSE`](LICENSE).
