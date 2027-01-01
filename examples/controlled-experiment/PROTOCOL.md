# Controlled experiment protocol: direct agent audit vs Roundweft Basic vs Roundweft semantic

Status: **pilot protocol and execution note (2027-01-01)**. The design was fixed and the checklist frozen before any A/C model call; this document was assembled from the frozen design and execution records after the pilot.  
Experiment workspace: `build/experiment-v015/` (not committed by this task).  
Code under test: Roundweft v0.0.14, commit `545fcdadb93dd808f31cd80e4fd5ebc658120bfd`.

This protocol contains no raw model outputs and no account or auth information. Raw run artifacts, failure logs, and the full results report live under `build/experiment-v015/`.

## 1. Question

On a synthetic multi-round research project with a known event history, how do three audit conditions compare on:

1. expected-event and expected-fact recall;
2. false positives on control rounds where no method/numeric/sample change occurred;
3. accuracy of cited evidence (path / line / row / cell);
4. repeat consistency;
5. wall-clock time and token/USD cost?

This is a **pilot**, not a statistically powered benchmark. The ground truth is developer-authored (`build/research-demo/expected-events.json`) and the analysis is not blind.

## 2. Inputs

Three synthetic projects from `build/research-demo/` are copied to `build/experiment-v015/projects/`; the original demo folders are not modified. One Git commit is one research round.

| Project | Rounds | Expected facts | Synthetic content |
|---|---:|---:|---|
| economics-policy | 6 | 14 | OLS baseline, covariates, sample restriction, OLS→IV, robustness instrument, conclusion wording |
| ml-experiment | 5 | 8 | Logistic baseline, features, threshold, seed-only repeat, limitations |
| data-cleaning | 4 | 6 | Missing-value cleaning, deduplication/trimming, new regression, missing-data limitation |

Fixed project copies used for all conditions (HEAD):

- economics-policy: `3364e5d8674aebf77172569c85fad6afa753ef66`
- ml-experiment: `8520cea5a6928d18f787dbe5601c55e41f71bf99`
- data-cleaning: `e13dab6b7bde116e78a6d387f7923bf4add607d2`

All material is synthetic; no private data is used. The synthetic README declarations (“No real participants or private data”, “No real user data”, “No real respondents”) trigger Roundweft's pattern-based sensitive-content scan; the historical disclosure gate must still be followed and is never disabled.

## 3. Conditions

### A — Direct read-only agent audit (planned: Claude Code; provider substitution attempted: Codex)

- Give the auditor the **same project history** as C, in a model-independent packet: one full file snapshot per commit/round, final state, commit metadata and changed-file numstat. No Roundweft facts, labels, or expected answers are included.
- Original instruction: use only `Read`, `Glob`, `Grep`; do not modify files. Codex substitution used its read-only sandbox and explicit “do not modify” instruction.
- Ask for a per-round JSON record: `primary_event` / `secondary_events` from a shared event vocabulary, factual statements with exact numbers, boolean change flags, evidence references (path, locator, exact quote), and internal conflicts.
- Original budget: Claude Code `--max-turns 12 --max-budget-usd 1.00` per run.
- Original provider note: if Claude is unavailable, a same-model Codex substitution may be used only if explicitly authorized; the substitution must be labelled as a limitation and must not be presented as a Claude result.

### B — Roundweft Basic v0.0.14

```bash
python -X utf8 -m roundweft monitor <project-copy> --basic --state-dir <fresh-state-dir>
```

No model, no API, no network. Reads Git history, compares files/code/tables, and writes the deterministic research-history section, report, observations, and round history. B's deterministic `round-history.json` is the user-visible research-history content; scoring reads it as part of the B report. B does not run semantic verification (L2/L3).

### C — Roundweft semantic monitor + external agent (planned: claude-code; substitution attempted: codex)

```bash
python -X utf8 -m roundweft monitor <project-copy> \
  --agent <claude-code|codex> \
  --allow-historical-model-access \
  [--allow-sensitive-history] \
  --state-dir <fresh-state-dir> --timeout 1200
```

- Original Claude budget: `ROUNDWEFT_CLAUDE_MAX_TURNS=12`, `ROUNDWEFT_CLAUDE_BUDGET_USD=1.50` per run.
- A/C must use the same model/provider for a valid comparison.
- Historical originals may be sent to the external model only with `--allow-historical-model-access`; if the preflight sensitive-content scan finds content, `--allow-sensitive-history` is additionally required. The gate itself is not bypassed.
- The external auditor returns an audit record; Roundweft validates it and runs L2 locator checks and L3 explicit numeric checks against each round's Git-committed historical view.
- C's primary score uses the full user-facing report (deterministic research history + semantic audit); a semantic-audit-only diagnostic may be reported separately if available.

### Budget and stop rules (original)

- Per run: A ≤ $1.00 / 12 turns (Claude); C ≤ $1.50 / 12 turns (Claude).
- Total target: ≤ ~$8 USD.
- Stop and report actual spend if the cap is approached, or on any quota/auth error. Do not retry quota/auth failures repeatedly.
- In the Codex substitution, the same stop principle was applied with the lead's token target (150k–200k) because Codex did not expose a USD cap.

## 4. Frozen checklist and scoring

`build/experiment-v015/checklists/checklist.json` was generated from `expected-events.json` **before any A/C model call**; expected-fact text is copied verbatim. SHA-256: `61d913134fb598c0faab89a708d34fa3c857f568992c621fcb704394fa0a0031`.

### Facts

- 28 expected facts across 15 rounds.
- Per fact, regex rules over normalized per-round condition output; a few structural checks (for example “only paper/draft.md conclusion wording changes”, “no new numeric result”, “limitations note only”).
- For B, output text includes the per-round research-history fields (narrative, notes excerpts, method/spec changes, table changes, new tables, initial results); generic caveats are excluded.
- A/C extractors are defined by the same fact rules, applied to A's per-round JSON and C's audit/report fields. A/C scoring was not implemented or exercised because A/C did not complete.

### Events

- **Strict primary match**: reported primary event label equals expected primary label.
- **Loose expected-event presence**: each expected primary and secondary event (26 occurrences total) is represented by an explicit deterministic flag/field, or for `repeat` / `data_cleaning` by seed-only code change + text evidence.
- Both are reported; strict label match is the more conservative indicator of event classification.

### False positives

- Primary controls named in the task: ml-04 (repeat), ml-05 (docs-only), data-04 (limitation-only), economics-06 (conclusion-only); plus first-round baselines (economics-01, ml-01, data-01) as baseline controls.
- A control-round false positive is a claim of method, numeric/result, or sample change when the expected events contain none. For B, this is determined from `methods_changed`, `numeric_changed`, `sample_changed`, and event type.
- A true additional change outside the expected-event list is not counted as a control-round false positive.

### Evidence

- C: Roundweft L2 (path/locator) and L3 (declared numeric assertions) results from the run artifacts; report failures/counts, not just pass rates.
- A: verify cited paths, locators, quotes, and numbers against the per-round snapshots; report sample or full verified/total.
- B: independent mechanical check of all `evidence_refs` paths/locators, notes excerpts, table before/after values, new-table initial values, and baseline initial results against each round's historical view. B itself does not run L2/L3, so this is an experiment-side check, not a Roundweft verification result.
- Mechanical consistency is not semantic support: a verified citation does not prove a judgment.

### Repeat consistency

- Repeat A and C at least once on one project using a fresh context (A: new process/task directory; C: new state directory/label so Roundweft does not reuse the prior audit).
- Compare per-round event labels, fact-checklist outcomes, and evidence references. B determinism is checked by running B twice on independent fresh state directories and comparing canonical artifacts (round-history raw; observations/run/report after stripping timestamps/paths).

### Cost/time

- A/C: capture CLI usage (`tokens`, `total_cost_usd` where exposed), turns, exit code, and wall-clock time from raw CLI output or a transparent telemetry wrapper; if unavailable, state that explicitly.
- B: model calls, tokens, and wall-clock time; expected 0 tokens and $0.

## 5. Analysis plan and limitations

- Report per-project and aggregate counts; no significance tests are planned for this pilot.
- Do not use majority voting or overwrite conflicts; retain disagreements.
- Do not treat a passing mechanical citation check as proof of a judgment or of execution.
- Report all deviations (provider, missing conditions, changed code state, budget stops).
- Explicitly bound conclusions to synthetic projects, developer-authored truth, small sample, single non-blind analyst, and any missing conditions. No claims about general accuracy or about conditions that did not complete.

## 6. Execution note (2027-01-01)

- **Claude Code 2.1.337 was unusable on this machine**: all four minimal probes returned HTTP 403 `oauth_not_allowed_for_organization` with `total_cost_usd=0`. No Claude condition result exists.
- With lead authorization, Codex CLI 0.180.0 (`gpt-6.3-astra`, reasoning effort `none`) was used as a same-model substitute. A minimal probe succeeded (10,820 tokens). The first real C run (economics-policy) required `--allow-sensitive-history` after a legitimate privacy-gate refusal, then failed at the Codex tool-approval stage with a subscription usage limit after 21,069 tokens (exit 1). No audit or report was produced.
- Per the stop rule, **A was not attempted** after the quota failure, and C was not retried. Completed conditions: **B = 3 projects / 15 rounds**, plus 3 repeat runs for determinism. **A = 0 completed; C = 0 completed.** Known cost: **31,889 Codex tokens; $0 recorded USD**.
- Code state: HEAD remained v0.0.14 (`545fcda`) but the working tree contained concurrent v0.0.15 edits; B/C ran from an isolated clean `git archive` of HEAD. If resumed on v0.0.15, B must be rerun on the same code version and every run's commit recorded.
- Full report, raw logs, and recovery commands: `build/experiment-v015/REPORT.md`, `build/experiment-v015/RUNBOOK.md`.

**No A/C performance conclusion follows from this pilot.**
