# Controlled experiment pilot: direct audit vs Basic vs Basic + agent

**Status: pilot, 2027-01-01, code under test v0.0.14 (`545fcda`).** The design was
fixed and the checklist frozen before any model call. This report records what
actually ran, including the two provider failures that prevented conditions A and C.

The design is in
[`examples/controlled-experiment/PROTOCOL.md`](../examples/controlled-experiment/PROTOCOL.md).
Raw run artifacts, per-run logs, and the full 359-line report remain in the
git-ignored local workspace under `build/experiment-v015/`; they are not part of the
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

Three fixed copies of the synthetic demo projects were used:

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

- **A — direct agent audit (planned: Claude Code; substitute attempted: Codex).** The
  auditor receives a provider-independent history packet: one complete file snapshot
  per commit/round, final state, commit metadata, and changed-file numstat; no
  Roundweft facts, labels, or expected answers. It returns per-round event labels,
  factual claims, change flags, evidence references, and internal conflicts.
- **B — Roundweft Basic v0.0.14, no model.** `monitor <project> --basic`; the
  deterministic report and `round-history.json` are the user-visible result.
- **C — Roundweft semantic monitor + the same agent.** `monitor --agent ...` with
  per-round historical evidence, L2 locator checks, and declared L3 numeric checks.

## 3. What ran

| Condition | Planned | Completed | Model calls / cost |
|---|---|---:|---|
| A: direct audit | 3 projects | **0** | 0; 3 prompts prepared only |
| B: Roundweft Basic | 3 projects, 15 rounds | **3 projects / 15 rounds**, plus one repeat per project | 0 tokens, $0 |
| C: Basic + agent | 3 projects | **0** | one correct privacy-gate refusal (0 tokens); one failed Codex call (21,069 tokens) |
| Repeat consistency (A/C) | one project | **not run** | — |
| Claude probes | — | 4 attempts, all refused | $0 (HTTP 403 `oauth_not_allowed_for_organization`) |
| Codex probe | — | 1 success | 10,820 tokens |
| **Recorded cost** | — | — | **31,889 tokens**; USD not exposed (ChatGPT subscription quota) |

### 3.1 Provider failures

- **Claude Code 2.1.337** reported an authenticated login, but all four minimal
  probes (safe flags, plain, explicit Sonnet, explicit Haiku) failed with HTTP 403
  `oauth_not_allowed_for_organization`, `total_cost_usd=0`. The same boundary is
  documented in [`docs/agent-adapters.md`](agent-adapters.md). This is an account/
  organisation restriction, not a Roundweft flag problem. No Claude result exists.
- **Codex CLI 0.180.0** passed a minimal probe (exit 0, `CODEX_OK`, 7.94 s,
  10,820 tokens, model `gpt-6.3-astra`). The first real C run then stopped during
  tool approval when the subscription returned a usage limit; it exited 1 after
  16.3 s and 21,069 tokens, with no audit or report. Per the agreed stop rule, no
  retry was made and A was not started. Full raw failure evidence is retained
  locally.

### 3.2 Privacy gate behaviour

The first C invocation carried `--allow-historical-model-access` but not
`--allow-sensitive-history`. The preflight scan flagged the synthetic README wording
"No real participants or private data" as `personal_data` and `confidential`,
refused to call the auditor (0 tokens, no state), and asked for the second flag.
Only after adding it did the Codex call start. The gate was not bypassed.

## 4. B results: the only completed condition

### 4.1 Summary

| Project | Rounds | Expected facts found | Strict primary event match | Control-round false positives | Evidence checks | Time (run 1 / run 2) |
|---|---:|---:|---:|---:|---|---|
| economics-policy | 6 | 14/14 | 2/6 | 0/2 | 44 refs, 18 notes, 10 table changes, 6 new-table values, 8 initial values | 6.73 s / 6.64 s |
| ml-experiment | 5 | 8/8 | 2/5 | 0/3 | 24 refs, 5 notes, 7 table changes, 0 new-table values, 5 initial values | 4.93 s / 5.40 s |
| data-cleaning | 4 | 6/6 | 1/4 | 0/2 | 13 refs, 4 notes, 1 table change, 4 new-table values, 2 initial values | 4.04 s / 4.51 s |
| **Total** | **15** | **28/28** | **5/15** | **0/7** | **151/151 mechanical checks passed** | **15.70 s / 16.55 s** |

- **Fact recall (28/28):** "the fact appears in the report-visible content". The
  scorer read titles, narratives, notes excerpts, method/specification changes,
  table changes, new-table values, initial results, and event flags. It is a check
  that information is present, not that Basic understood its meaning.
- **Strict primary label (5/15):** Basic reports multi-event rounds as `mixed`, a
  seed-only repeat as `code_change`, and limitation-only rounds as
  `documentation_change`. The underlying change flags are present; the single
  `event_type` is coarser than the scripted labels. A loose "expected event present
  in the flags/narrative" measure was 26/26; it should not replace the stricter
  number.
- **Control-round false positives (0/7):** four designated control rounds
  (`economics-06` conclusion-only, `ml-04` seed-only repeat, `ml-05` and `data-04`
  limitation-only) plus three baseline rounds raised no false method, numeric, or
  sample-change claim.
- **Evidence checks (151/151):** all `evidence_refs` paths and locators resolved; all
  notes excerpts matched the historical view; all table before/after values, new
  table values, and baseline values matched source files. This was an independent
  mechanical check by the experiment runner: **Basic itself does not run L2/L3
  verification** and reports `verification_provided=false`.
- **Determinism:** for all three projects, `round-history.json` was byte-identical
  between two fresh runs; `observations.json` and `run.json` differed only in
  timestamps/run paths; the report was identical after normalising timestamps and
  state paths.

### 4.2 Per-round B outcome

| Project | Round | Expected primary | Basic `event_type` | Facts | Strict? | Control |
|---|---|---|---|---|---|---|
| economics-policy | 01 | baseline | baseline | 2/2 | yes | baseline |
| economics-policy | 02 | method_change | mixed | 2/2 | no | — |
| economics-policy | 03 | sample_change | mixed | 2/2 | no | — |
| economics-policy | 04 | method_change | mixed | 4/4 | no | — |
| economics-policy | 05 | robustness_added | mixed | 2/2 | no | — |
| economics-policy | 06 | conclusion_change | conclusion_change | 2/2 | yes | no FP |
| ml-experiment | 01 | baseline | baseline | 1/1 | yes | baseline |
| ml-experiment | 02 | method_change | mixed | 2/2 | no | — |
| ml-experiment | 03 | method_change | mixed | 2/2 | no | — |
| ml-experiment | 04 | repeat | code_change | 2/2 | no | no FP |
| ml-experiment | 05 | documentation_change | documentation_change | 1/1 | yes | no FP |
| data-cleaning | 01 | baseline | baseline | 2/2 | yes | baseline |
| data-cleaning | 02 | sample_change | mixed | 2/2 | no | — |
| data-cleaning | 03 | result_change | mixed | 1/1 | no | — |
| data-cleaning | 04 | limitation_added | documentation_change | 1/1 | no | no FP |

### 4.3 What B did not do

- **No cross-check between notes and tables.** In `ml-experiment` round 04 the notes
  say accuracy `0.81` was unchanged, while `results/metrics.csv` reports `0.79`.
  Basic quoted the note and separately said no numeric table change was detected; it
  did not surface the `0.79` value or mark the conflict. A semantic auditor had
  flagged this in an earlier demo run; Basic alone does not.
- **No semantic judgment.** Notes and paper excerpts are candidates. Facts present
  because an excerpt says so are not verified semantics.
- **No L2/L3 verification.** The 151/151 figure is the experiment's check of B's
  citations, not a verification report produced by Basic.

## 5. A/C results

**None.** A completed 0 projects; C completed 0 projects. No recall, false-positive,
evidence, or consistency number exists for either condition, and no comparison
between conditions is claimed. The only model costs were the probe and failed call
recorded above.

## 6. What this pilot establishes and what remains open

Established for these three synthetic projects:

- Basic is fast, model-free, deterministic, and evidence-citing: 15.70 s for 15
  rounds, 151/151 mechanical citation checks, zero control-round false-positive
  claims, and byte-identical round history across reruns.
- Basic's one-word event label is too coarse for scripted "primary event" matching;
  consumers should read the flags and narrative, or add a mapping layer.
- Basic does not detect note/table conflicts; that is the semantic layer's job.

Still open:

- A/C comparison (recall, false positives, evidence accuracy, repeat consistency,
  time, tokens) — the central question of the design — is not answered.
- Evaluation on real research projects under this controlled protocol, and a
  grounded definition of "important change" for real projects.
- Cross-model agreement, blind human scoring, and a larger project count.

Resume conditions: use Codex (or another provider) when the usage limit resets, run
A and C with the same provider/model on the same three project copies, and rerun B on
the same code version. Keep the frozen checklist; record every run's code version,
model, token usage, wall time, and exit status. The protocol's budget limits and stop
rules still apply.
