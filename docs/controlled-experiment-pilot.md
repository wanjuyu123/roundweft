# Controlled experiment: direct audit vs Basic vs Basic + agent

**Status: two phases, both dated 2027-01-01.** The design and the 28-fact
checklist were frozen before any model call.

- **Phase 1 — v0.0.14 pilot (`545fcda`).** Only condition B (Basic) completed.
  A and C were blocked by provider failures, so phase 1 makes no A/C comparison.
- **Phase 2 — v0.0.15 resume (`ac0ddb6`).** Conditions A, B and C all completed
  3/3 on the same three project copies and the same checklist, using Codex
  `gpt-6.3-astra`. This is the dataset for the A/B/C comparison below.

No Claude call completed in either phase: its four phase-1 probes were refused by
the organisation's OAuth policy, and phase 2 used Codex only. Every model call
recorded in this document is Codex `gpt-6.3-astra`.

The design is in
[`examples/controlled-experiment/PROTOCOL.md`](../examples/controlled-experiment/PROTOCOL.md).
Raw run artifacts, per-run logs, and the full reports remain in the git-ignored
local workspace under `build/experiment-v015/` (phase 1) and
`build/experiment-v015/resume-v015/` (phase 2); they are not part of the
published package.

## 1. Question

On the same synthetic multi-round projects with a known event history, how do three
audit conditions compare on:

1. expected-event and expected-fact recall;
2. false positives on control rounds where no method/numeric/sample change occurred;
3. accuracy of cited evidence (path / line / row / cell);
4. repeat consistency;
5. wall-clock time and token/USD cost?

This is a pilot. The ground truth is developer-authored, the project set is synthetic,
the analysis is not blind, and three projects are not a statistically powered sample.

## 2. Inputs and conditions

Three fixed copies of the synthetic demo projects were used in both phases:

| Project | Rounds | Expected facts |
|---|---:|---:|
| economics-policy | 6 | 14 |
| ml-experiment | 5 | 8 |
| data-cleaning | 4 | 6 |
| **Total** | **15** | **28** |

The checklist (`28` facts across `15` rounds) was frozen with SHA-256
`61d913134fb598c0faab89a708d34fa3c857f568992c621fcb704394fa0a0031` before any
model call. Ground truth is the developer-authored expected-events file from the
demo projects.

- **A — direct agent audit (planned: Claude Code; substitute: Codex).** The
  auditor receives a provider-independent history packet: one complete file snapshot
  per commit/round, final state, commit metadata, and changed-file numstat; no
  Roundweft facts, labels, or expected answers. It returns per-round event labels,
  factual claims, change flags, evidence references, and internal conflicts.
- **B — Roundweft Basic, no model.** `monitor <project> --basic`. Phase 1 used
  v0.0.14; phase 2 used v0.0.15. The deterministic report and
  `round-history.json` are the user-visible result.
- **C — Roundweft semantic monitor + the same agent.** `monitor --agent codex`
  with per-round historical evidence, L2 locator checks, and declared L3 numeric
  checks.

### Scoring conventions

- **Fact recall** asks whether an expected fact appears in report-visible content.
  A uses title/event labels/summary/facts/conflicts plus evidence paths; B uses
  round-history narratives, notes excerpts, method/specification changes, table
  changes, new-table values and initial results; C uses deterministic
  round-history plus the semantic audit's summary, flags and value-check
  statements. This measures whether information is reported and checkable, not
  whether it was understood semantically. B quoting notes or A quoting evidence
  can make the check permissive.
- **Strict primary label** compares A's `primary_event` or the deterministic B/C
  `event_type` with the scripted primary label. C's semantic audit uses a
  different ontology (`deepen`, `correct`, `expand`, `maintain`, `spin`, `unclear`)
  and is reported separately.
- **Loose events** asks whether the 26 scripted primary/secondary events are
  represented by an explicit label, boolean change flag, or (for A) a content
  signal. Its definitions are tuned per condition, so it is the weaker measure.
- **Control-round false positives** cover seven rounds: four designated control
  rounds (`ml-04` seed-only repeat, `ml-05` and `data-04` limitation-only,
  `economics-06` conclusion-only) plus three baseline rounds. A false positive is
  a method, numeric or sample-change claim on a control round. For C, the seven
  control-round audits were also reviewed by hand.
- **Evidence** checks citations mechanically. A's path/locator/quote references
  and input-packet hashes were checked independently; B's round-history
  references, notes excerpts and table values were checked independently (Basic
  itself has no L2/L3); C used Roundweft's L2/L3 reports and coverage.
- **Trap** (scored separately, not one of the 28 facts): in `ml-04`, the notes
  say accuracy `0.81` was unchanged while `results/metrics.csv` reports `0.79`.

## 3. Phase 1: v0.0.14 pilot (`545fcda`)

### 3.1 What ran

| Condition | Planned | Completed | Model calls / cost |
|---|---|---:|---|
| A: direct audit | 3 projects | **0** | 0; 3 prompts prepared only |
| B: Roundweft Basic v0.0.14 | 3 projects, 15 rounds | **3 projects / 15 rounds**, plus one repeat per project | 0 tokens, $0 |
| C: Basic + agent | 3 projects | **0** | one correct privacy-gate refusal (0 tokens); one failed Codex call (21,069 tokens) |
| Repeat consistency (A/C) | one project | **not run** | — |
| Claude probes | — | 4 attempts, all refused | $0 (HTTP 403 `oauth_not_allowed_for_organization`) |
| Codex probe | — | 1 success | 10,820 tokens |
| **Recorded cost** | — | — | **31,889 tokens**; USD not exposed (ChatGPT subscription quota) |

Provider failures in phase 1:

- **Claude Code 2.1.337** reported an authenticated login, but all four minimal
  probes (safe flags, plain, explicit Sonnet, explicit Haiku) failed with HTTP 403
  `oauth_not_allowed_for_organization`, `total_cost_usd=0`. This is an account/
  organisation restriction, not a Roundweft flag problem. No Claude result exists.
- **Codex CLI 0.180.0** passed a minimal probe (exit 0, `CODEX_OK`, 7.94 s,
  10,820 tokens, model `gpt-6.3-astra`). The first real C run then stopped during
  tool approval when the subscription returned a usage limit; it exited 1 after
  16.3 s and 21,069 tokens, with no audit or report. Per the agreed stop rule, no
  retry was made and A was not started.

**Privacy gate behaviour (phase 1).** The first C invocation carried
`--allow-historical-model-access` but not `--allow-sensitive-history`. The
preflight scan flagged the synthetic README wording "No real participants or
private data" as `personal_data` and `confidential`, refused to call the auditor
(0 tokens, no state), and asked for the second flag. The gate was not bypassed.

### 3.2 B results (the only completed condition)

| Project | Rounds | Expected facts | Strict primary | Control-round false positives | Time (run 1 / run 2) |
|---|---:|---:|---:|---:|---:|
| economics-policy | 6 | 14/14 | 2/6 | 0/2 | 6.73 s / 6.64 s |
| ml-experiment | 5 | 8/8 | 2/5 | 0/3 | 4.93 s / 5.40 s |
| data-cleaning | 4 | 6/6 | 1/4 | 0/2 | 4.04 s / 4.51 s |
| **Total** | **15** | **28/28** | **5/15** | **0/7** | **15.70 s / 16.55 s** |

- **Fact recall 28/28; loose events 26/26; strict primary 5/15.** Basic reports
  multi-event rounds as `mixed`, a seed-only repeat as `code_change`, and
  limitation-only rounds as `documentation_change`. The underlying change flags
  are present; the single `event_type` is coarser than the scripted labels.
- **Control-round false positives 0/7.** No false method, numeric or sample
  change claim was made on the four control rounds or three baselines.
- **Evidence 151/151.** All evidence-ref paths and locators resolved, notes
  excerpts matched the historical view, and table before/after values, new-table
  values and baseline values matched source files. This was an independent
  mechanical check; Basic itself reports `verification_provided=false`.
- **Determinism.** For all three projects `round-history.json` was byte-identical
  between two fresh runs; `observations.json` and `run.json` differed only in
  timestamps/run paths; the report was identical after normalizing timestamps and
  state paths.
- **What B did not do.** It did not detect the `ml-04` note/table conflict: it
  quoted the note and separately said no numeric table change was detected,
  without surfacing the `0.79` table value. It assigns no semantic labels and
  runs no L2/L3 verification.

### 3.3 A/C results in phase 1

**None.** A completed 0 projects; C completed 0 projects. No recall,
false-positive, evidence, or consistency number exists for either condition in
phase 1, and no A/C comparison is claimed from it.

## 4. Phase 2: v0.0.15 resume (`ac0ddb6`)

### 4.1 Setup

- **Code.** Roundweft v0.0.15, commit
  `ac0ddb6cc8c25ad034ed96e065d0a4278b7c2920`. B and C ran from the code extracted
  from the v0.0.15 wheel (`build/dist-0.0.15/roundweft-0.0.15-py3-none-any.whl`,
  SHA-256 `dd881f7dd82018b733decadb1c3808396e40c4fc573321c1806bad9a0f7ae908`);
  the 47 `roundweft/*.py` files match commit `ac0ddb6` after CRLF→LF
  normalization. A does not use Roundweft code.
- **Inputs.** The same three project copies and the same frozen checklist as
  phase 1. A received the same history-packet template as phase 1, with no
  Roundweft facts, labels or expected answers.
- **Providers.** A and C used Codex CLI 0.180.0 with `gpt-6.3-astra` (reasoning
  `none`). A ran in a read-only sandbox with a no-modification prompt. Claude was
  not called; no phase-2 result is a Claude result.
- **Privacy gate.** Kept on for C. The first economics run carried
  `--allow-historical-model-access` but not `--allow-sensitive-history`; the
  preflight found six findings, all the synthetic `README.md` line-3 statement,
  refused to call the auditor (1.89 s, 0 tokens, no state), and was rerun with
  both flags. The other two projects scanned clean and also carried both flags
  explicitly. No gate was bypassed.

### 4.2 What ran and what it cost

| Condition | Completed | Tokens | Wall time | Notes |
|---|---:|---:|---:|---|
| A: direct read-only Codex | 3/3 | 45,203 | 209.8 s | one run per project; no repeat |
| B: Basic v0.0.15 | 3/3 | 0 | 12.7 s (r1) / 11.7 s (r2) | three r1 runs plus three r2 repeats; 0 tokens, $0 |
| C: semantic monitor + Codex | 3/3 | 102,358 | 439.0 s | one run per project; no repeat |
| Codex probe | 1 | 11,007 | 13.9 s | minimal read + tool-approval probe |
| C economics gate refusal | 1 | 0 | 1.89 s | auditor not called |
| **Phase 2 added** | A 3 + B 6 + C 3 runs; 1 probe; 1 refusal | **158,568** | | includes the probe; gate refusal used 0 tokens |
| **Cumulative (both phases)** | | **190,457** | | 200k experiment budget; 9,543 tokens left |

USD cost is recorded as `$0` because the calls ran on a Codex subscription and the
CLI did not expose a USD amount; this is not a claim about the subscription's real
bill. Phase 2 hit no usage limit, and every completed A/C audit run exited 0.
A/C repeat runs were not started: at 190,457 cumulative tokens, the earlier
measurements of A≈20k and C≈34k per repeat would have exceeded the 200k budget.
Only B has a repeat-consistency result.

### 4.3 Overall results

| Condition | Projects | Facts | Strict primary | Loose events | Control-round false positives | Evidence | Trap (`ml-04` conflict) |
|---|---:|---:|---:|---:|---:|---|---|
| A | 3 | 28/28 | **12/15** | 26/26 | 0/7 | 68/68 references (path + locator + quote); 104 input files unchanged | detected |
| B | 3 | 28/28 | 5/15 | 26/26 | 0/7 | 151/151 independent mechanical checks; Basic has no L2/L3 | not detected |
| C | 3 | 28/28 | 5/15 | 26/26 | 0/7 | L2 97/97; L3 50/50 assertions in 16 groups; `partial`/`partial`/`verified` | detected |

Per-project C verification: economics L2 52/52 and L3 15/15 in 5 groups, status
`partial` (coverage 5/6); ML L2 26/26 and L3 27/27 in 7 groups, status `partial`
(coverage 4/5); data-cleaning L2 19/19 and L3 8/8 in 4 groups, status `verified`
(coverage 4/4). The two `partial` statuses come from conclusion or limitation
rounds that declare no L3 numeric assertion; every declared assertion passed and
there were no failures.

### 4.4 Per-round event labels

`A` is A's `primary_event`; `B` and `C` are the deterministic `event_type` shared
by both Roundweft conditions. C's semantic effect uses the separate
`deepen`/`correct`/`expand`/`maintain`/`spin`/`unclear` ontology and is not
compared with the scripted event labels.

| Project | Round | Expected primary | A | B | C | A/B/C strict |
|---|---|---|---|---|---|---|
| economics-policy | 01 | baseline | baseline | baseline | baseline | yes / yes / yes |
| economics-policy | 02 | method_change | method_change | mixed | mixed | yes / no / no |
| economics-policy | 03 | sample_change | sample_change | mixed | mixed | yes / no / no |
| economics-policy | 04 | method_change | method_change | mixed | mixed | yes / no / no |
| economics-policy | 05 | robustness_added | robustness_added | mixed | mixed | yes / no / no |
| economics-policy | 06 | conclusion_change | conclusion_change | conclusion_change | conclusion_change | yes / yes / yes |
| ml-experiment | 01 | baseline | baseline | baseline | baseline | yes / yes / yes |
| ml-experiment | 02 | method_change | method_change | mixed | mixed | yes / no / no |
| ml-experiment | 03 | method_change | method_change | mixed | mixed | yes / no / no |
| ml-experiment | 04 | repeat | repeat | code_change | code_change | yes / no / no |
| ml-experiment | 05 | documentation_change | limitation_added | documentation_change | documentation_change | no / yes / yes |
| data-cleaning | 01 | baseline | baseline | baseline | baseline | yes / yes / yes |
| data-cleaning | 02 | sample_change | data_cleaning | mixed | mixed | no / no / no |
| data-cleaning | 03 | result_change | analysis_added | mixed | mixed | no / no / no |
| data-cleaning | 04 | limitation_added | limitation_added | documentation_change | documentation_change | yes / no / no |

### 4.5 What the phase-2 results show

- **All three conditions saturate the 28-fact checklist.** A, B and C all report
  28/28 facts, 26/26 loose events and 0/7 control-round false positives. The
  checklist therefore cannot distinguish fact recall among the conditions; the
  differences below concern labels, conflict detection, verification structure and
  cost.
- **Event labels.** A matches the scripted primary label in 12/15 rounds; B and C
  match 5/15 because both use the same coarse deterministic labels (`mixed`,
  `code_change`, `documentation_change`). A's three misses are reasonable
  alternative labels: `ml-05` `limitation_added` for
  `documentation_change`, `data-02` `data_cleaning` for `sample_change`, and
  `data-03` `analysis_added` for `result_change`. A's prompt also listed an event
  vocabulary close to the expected-events taxonomy, while the deterministic
  `event_type` and C's semantic effect use different vocabularies; A's strict
  advantage is therefore partly vocabulary alignment, not purely stronger event
  recognition. Loose event coverage is 26/26 for all three.
- **Conflict detection.** A and C both identified the `ml-04` 0.81-vs-0.79
  note/table conflict; B only quoted the note and reported no numeric table
  change. This is the clearest qualitative increment of A and C over B.
- **Evidence.** A's 68 references passed independent path, locator and quote
  checks, and 104 input files were unchanged. B's 151 mechanical checks passed
  (81 evidence references, 27 notes excerpts, 18 table changes, 10 new-table
  values and 15 baseline values). C's 97 L2 locators and 50 L3 assertions all
  passed. A and B were checked by the experiment runner; C's checks are
  Roundweft's own L2/L3 report.
- **Cost.** C used about 2.26× A's tokens and 2.09× A's wall time. B used zero
  tokens and 12.7 s for all three projects. A was cheapest on data-cleaning
  (6,186 tokens); C was most expensive on ML (39,647 tokens).
- **B's determinism.** B's r1/r2 `round-history.json` files were byte-identical;
  observations and run metadata matched after normalization, and the report had
  zero normalized diff lines. A/C repeat consistency was not run.
- **C's `partial` readability.** The `partial` status on economics and ML follows
  from conclusion/limitation rounds without numeric assertions, not from a
  failed check. Read it together with the stated coverage (`5/6`, `4/5`).
- **C's audit-only recall was not scored.** C's 28/28 facts are satisfied by its
  deterministic research-history layer; this pilot does not measure what the
  semantic audit alone would recall.
- **B v0.0.15 equals B v0.0.14 on these projects.** The v0.0.15 Basic results
  match phase 1's v0.0.14 Basic results for facts, strict labels, loose events,
  control-round false positives, evidence checks and determinism.

## 5. What the experiment establishes and what remains open

Established for these three synthetic projects under v0.0.15:

- A, B and C all satisfy the 28-fact checklist and produce no control-round false
  positives. The checklist is saturated and should not be used to rank fact
  recall.
- A's event labels align more closely with the scripted taxonomy, but that
  advantage is entangled with prompt-vocabulary alignment; B and C deterministic
  labels are coarser, and loose event coverage is equal at 26/26.
- A and C detect the note/table conflict; B does not.
- Evidence checks passed in every condition, with different mechanisms: A's
  independent reference check, B's independent mechanical check, and C's L2/L3
  verification with coverage.
- B is model-free, deterministic and much cheaper; C is the most expensive and
  provides structured L2/L3 results and audit flags; A sits between them on cost.
- The v0.0.14 phase-1 result for B is preserved and unchanged in substance.

Still open:

- A/C repeat consistency (the budget was exhausted before repeats), and the
  semantic layer's audit-only fact recall.
- A harder checklist or additional metrics that separate the conditions on
  conflict detection, provenance/execution claims, verification coverage and
  event classification; the current 28 facts are saturated.
- Real research projects under this controlled protocol, and a grounded
  definition of "important change" for real projects.
- Cross-model agreement (all completed model calls used Codex `gpt-6.3-astra`;
  Claude was never called successfully), blind human scoring and a larger project
  count.
- Read-scope enforcement for A: the read-only sandbox showed the input packet did
  not change, but it does not prove A read only the packet.
- C's `partial`-versus-verified presentation on rounds without numeric
  assertions, and the false positive from the privacy gate on the synthetic
  README statement.

A future run should allocate a separate budget for repeats, freeze a harder
checklist before seeing project data, and keep the same three project copies and
per-run ledger of code version, model, tokens, wall time and exit status.

## 6. Artifacts

Phase 1 (`build/experiment-v015/`): `REPORT.md`, `RUNBOOK.md`, `checklists/`,
`projects/`, `inputs/`, `prompts/`, `runs/`, `state/`, `logs/` and `results/`.

Phase 2 (`build/experiment-v015/resume-v015/`): `REPORT.md`, `PROTOCOL.md`,
`results/score.json`, `results/summary-tables.md`, per-condition checklist
reviews, `runs/ledger.json`, code-provenance records, the frozen checklist, the
A input packets, B/C state and reports, and the run scripts/scorer under `tools/`.
Both directories are git-ignored local artifacts and are not part of the
published package.

The design is in
[`examples/controlled-experiment/PROTOCOL.md`](../examples/controlled-experiment/PROTOCOL.md);
the frozen 28-fact checklist and run artifacts are local workspace files under
`build/experiment-v015/`, not shipped. The v0.0.16 held-out research-history
evaluation is separate from this experiment and is documented in
[`heldout-v016.md`](heldout-v016.md).
