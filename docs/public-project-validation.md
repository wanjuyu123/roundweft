# Historical validation of Basic on five public research repositories

**1 January 2027 · Main study on v0.0.14 · Selected checks during v0.0.15 development**

We ran Basic on five public repositories using the v0.0.14 release package.
We later revisited selected findings on a development snapshot of v0.0.15.
**We did not repeat the full study on v0.0.16, v0.0.17 or v0.0.18.**
For the separate v0.0.17 evaluation on synthetic projects, see the
[held-out results](heldout-v017.md).

### Where to find the earlier versions

We kept [v0.0.17 Alpha](https://github.com/wanjuyu123/roundweft/releases/tag/v0.0.17)
as the starting point for the public release list and removed the earlier
release pages, downloads and tags. The source history is intact. You can inspect
the [v0.0.14 source](https://github.com/wanjuyu123/roundweft/tree/545fcdadb93dd808f31cd80e4fd5ebc658120bfd)
and the [v0.0.15 release source](https://github.com/wanjuyu123/roundweft/tree/ac0ddb6cc8c25ad034ed96e065d0a4278b7c2920).
The latter is provided for context. The recheck used a working copy before release.

### What we checked

We cloned the full history of each repository and ran Basic without calling a model,
using private data or modifying tracked files. We compared selected findings with the
original commits. We did not label every round, so these observations cannot establish
an overall detection rate.

The raw reports, logs and helper scripts are local to the original evaluation.
The package path below records which file we used. It is not a download link.

## Snapshots used in the original runs

The original runs produced historical views for **284 of 736 rounds**.
The history budget left 452 without a historical view. A successful exit
alone says nothing about event recall.

| Project | Git revision | Rounds | Historical views |
|---|---|---:|---:|
| [sensitivity-for-did](https://github.com/SvenKlaassen/sensitivity-for-did/tree/9a41767677bc047abffdea327cf571b6eb9d0710) | 9a41767677bc047abffdea327cf571b6eb9d0710 | 12 | 12 |
| [esm](https://github.com/facebookresearch/esm/tree/2b369911bb5b4b0dda914521b9475cad1656b2ac) | 2b369911bb5b4b0dda914521b9475cad1656b2ac | 163 | 55 |
| [dutch-norms](https://github.com/pablobernabeu/Dutch-modality-exclusivity-norms-Bernabeu-2018/tree/ad3e61b5693f37c26a7f22fd5ff27b351f70ea0a) | ad3e61b5693f37c26a7f22fd5ff27b351f70ea0a | 361 | 17 |
| [vision-transformer](https://github.com/google-research/vision_transformer/tree/64801f1b3b367b3611cc27a3d45cc22870a36fb3) | 64801f1b3b367b3611cc27a3d45cc22870a36fb3 | 183 | 183 |
| [polymarket-microstructure](https://github.com/philippdubach/polymarket-microstructure/tree/c20b9037bc67f3602ec1971b3b6e7283ae2eee7f) | c20b9037bc67f3602ec1971b3b6e7283ae2eee7f | 17 | 17 |

To inspect a run, check out the listed commit in a full clone and use
[the v0.0.14 source](https://github.com/wanjuyu123/roundweft/tree/545fcda)
in a separate environment. Follow the command below. The Dutch norms run
also needs `--round-strategy git --max-rounds 400`.

## Scope and method

- **Version:** the released v0.0.14 wheel in an isolated virtual environment
  (`build/dist-0.0.14/roundweft-0.0.14-py3-none-any.whl`, SHA-256
  `003f6dec6edec3e1d046a301c9c2a0a216f5a39c76977898248ae5c53143fbee`). The v0.0.15
  work-in-progress tree was not used for the main runs because other changes were in
  flight.
- **Command:** `python -X utf8 -m roundweft monitor <clone> --basic --state-dir
  <state-outside-clone> --title <name>`. State was outside each clone; clones were
  clean before and after.
- **Environment:** Windows 11, Python 3.12.10, Git 2.55.0.
- **Material:** five public repositories in five domains, all under permissive
  licences. One commit is treated as one round by the Git-history round strategy; a
  commit is activity evidence, not a confirmed research boundary.
- **Checks:** exit status, runtime, round count, table comparisons, history
  candidates, caps/limitations, and manual verification of selected commits and
  files. No model was called.

## Projects and runs

| Project | Domain | Licence | Commits → rounds | Time | Outcome |
|---|---|---|---:|---:|---|
| [sensitivity-for-did](https://github.com/SvenKlaassen/sensitivity-for-did) | Empirical economics / DiD sensitivity | MIT | 14 → 12 | 44.9 s | exit 0; 12/12 historical views |
| [esm](https://github.com/facebookresearch/esm) | Computational biology / protein language models | MIT | 193 → 163 | 207.5 s | exit 0; 55/163 historical views |
| [Dutch modality-exclusivity norms](https://github.com/pablobernabeu/Dutch-modality-exclusivity-norms-Bernabeu-2018) | Psychology / psycholinguistics | CC-BY 4.0 | 372 → 361 | default failed; 260.0 s with `--max-rounds 400` | exit 0; 17/361 historical views |
| [vision_transformer](https://github.com/google-research/vision_transformer) | Machine learning | Apache-2.0 | 217 → 183 | 514.7 s | exit 0; 183/183 historical views |
| [polymarket-microstructure](https://github.com/philippdubach/polymarket-microstructure) | Finance / empirical economics | MIT | 17 → 17 | 36.0 s | exit 0; 17/17 historical views |

**Total: 813 commits → 736 rounds.** All five successful runs exited 0 with
`model_calls=0`; there were no crashes, out-of-memory failures, or timeouts. The one
failed run was the Dutch repository with defaults: its Git history exceeded the
default `max_rounds=200` and Basic exited 1 without writing state. Re-running with
`--round-strategy git --max-rounds 400` succeeded.

## What worked

- **Historical numeric change in a real empirical repository.**
  `sensitivity-for-did` round 09 changed four
  `results/sweep_dgp1*/nuisance_r2.csv` tables: 96 → 96 rows with **46, 26, 48, 34
  changed rows** (154 in total); `mcfadden_mean` moved up and `mcfadden_std` down.
  Basic inferred the design-column composite key `nuisance, n_obs,
  r2_alpha_source, g, t_eval`, matched all 96 rows per table, and did not report a
  reorder as numeric change. This reproduces the public round-09 regression.
- **Specification and new-table recognition.** Round 03 of the same repository
  surfaced estimator/feature changes (`sm.Probit`, feature columns, numeric
  conditions); round 04 identified four new 96×17 tables and reported the four
  changed-header oracle tables as not compared rather than inventing values.
- **Renames and content identity.** In `esm`, six renamed tables of up to 4,996 rows
  were aligned by content multiset with zero changed rows; `polymarket` recorded
  added CSV and Parquet result tables without inventing numeric changes for the
  Parquet files.
- **Explicit statement extraction on real text.** `esm` rounds 33 and 137 yielded
  citation-line modifications/additions from README text. The examples are low-value
  citation wording, but they are real changes extracted from real prose.

## What failed or was noisy (v0.0.14)

1. **The 512 MiB historical-evidence budget limits large repositories early.**
   `esm` had historical views for only 55/163 rounds and the Dutch repository for
   only 17/361; **452 of 736 rounds** had no historical view, so their history events
   were `unknown`. In the Dutch repository, 17 views already consumed 536.6 MB. The
   40-code-file, 60-text-file, and 60-limit caps were also reached; in the larger
   repositories the 60-entry limitation list was filled by budget messages.
2. **Repetition candidates are too common in code-heavy histories.** Rounds flagged
   as possible repeats: `esm` 136/163 (83.4%), `vision_transformer` 168/183 (91.8%),
   Dutch 323/361 (89.5%). Normal development commits that only touch code/docs were
   labelled `no_research_artifacts` or `docs_metadata_only`; a merge commit produced
   an `exact_duplicate_content` candidate. As a screening list this is not useful on
   such repositories.
3. **Method, rollback, and retraction rules produced false positives on real text.**
   - `polymarket` rounds 07, 09, and 14 treated **"Biden's withdrawal"** (an election
     event in the paper) as a conclusion retraction because the rule matched
     `withdraw*` without research context. Six rounds were labelled
     `conclusion_change`, including a cite-key rename and a style pass.
   - `vision_transformer` round 02 read the notebook title
     `"ImageNet logit-to-class-name dictionary"` as method `Logit`. Round 17 then
     removed old notebook files, so the false `Logit` disappeared and the round was
     flagged as a **rollback candidate** against the empty baseline method set.
   - Notebook outputs were scanned as code: tqdm progress bars
     (`100%|...| 4.17s/it`) produced specification changes in several rounds, and
     `next(iter(...))`, `sims`, and similar names produced `replication_change`.
4. **Row-key gaps and inconsistent warnings.**
   - `esm` rounds 74 and 79 changed four `log_likelihood` values in
     `5YH2_mutated_seqs_scores.csv`. `seqid` was a unique stable text column but was
     not recognised as a key, so the table was `unmatched` and `changed_rows` was
     null. A probe with `--table-key seqid` produced four changed rows and the
     expected direction.
   - In `sensitivity-for-did` round 09, observations used the inferred composite key
     reliably, while the round-history key-result text still warned that the table
     had no unique non-numeric key and was matched by row order. That inconsistency
     did not change the values but misdescribed the matching.
5. **Result carriers outside delimited UTF-8 tables were not compared.**
   - Dutch repositories had five CSV tables in a legacy single-byte encoding that
     failed UTF-8 decoding, so they were reported as unparsed; all 56 XLSX files were
     also unparsed in v0.0.14. One round changed 77 result tables and hit the
     50-table-per-round cap, leaving 27 unexamined.
   - `vision_transformer` reported its results in README Markdown tables; it had zero
     parsed result-table changes. `polymarket` loses its `.tex` result-table and
     Parquet changes (23 Parquet tables). This is a format-coverage boundary, not a
     matching failure.

## v0.0.15 follow-up

v0.0.15 adds XLSX/XLSM (first worksheet, cached formula values) and Stata DTA
117/118 table comparison, numeric identifier keys (including `seqid`) in research
history, and targeted fixes for the false positives above:

- `withdraw*` is treated as a retraction only with a research-object context
  (`conclusion`, `claim`, `hypothesis`, `finding`, `paper`, `manuscript`, etc.);
- notebook `#@title` / `#@markdown` lines and progress-bar output are skipped;
- `Logit`, `Probit`, and `Poisson` require command-level context (or a library call),
  not a bare word in a title;
- bare `iter(...)`/`iters` no longer count as a replication setting;
- a baseline rollback requires a non-empty returning method set;
- numeric identifier columns are used as row keys when the non-numeric prefix cannot
  form a unique key.

A v0.0.15 recheck on the same clones is documented below; it is a recheck, not a
replacement for the v0.0.14 baseline.

### v0.0.15 recheck results

The same clones were rerun with the v0.0.15 development tree (Git HEAD
`545fcda` plus the v0.0.15 changes; the recheck recorded the working-tree code
snapshot). These are rechecks, not a second full study.

| Project | Run | Time | Result |
|---|---|---:|---|
| sensitivity-for-did | 12 rounds | 40 s | Four tables, 154 changed rows and 8 fields still matched by inferred key; round 09 is `result_change` with `sample_changed=false` and **no row-order warning**; `key_result_changes` (12) now carry the inferred key. A 9-column display key briefly truncated to the same 120-character prefix for different rows and produced 20 false superseded chains; truncated keys now carry a short content hash and the final run reports **0 superseded chains**. |
| polymarket-microstructure | 17 rounds | 32 s | "Biden's withdrawal" is no longer a retraction candidate (round 07 is `documentation_change`); round 09's conclusion change comes from methodological wording, not withdrawal. Round 14 remains a conclusion-change candidate because "authoritative trade record does not support" is research-context withdrawal language. |
| Dutch norms | 361 rounds (`--max-rounds 400`) | 263 s | **93 XLSX table entries parsed, 0 XLSX parse failures**, covering 54 of the 56 unique workbooks; an independent openpyxl first-sheet recount agreed on rows/columns for all 93 entries. The two remaining workbooks were never re-encountered after the 50-tables-per-round cap skipped 19 XLSX files in round 02. The round-27 `norms.xlsx` change moved the first sheet from `Norms` to `Definitions`; Basic reported the header change under the global first-worksheet limitation, without a per-table "first sheet changed" note. The 512 MiB budget still left only 17/361 rounds with historical views, so XLSX *cross-round* numeric changes were not verified (rounds 27/35/39/219 lacked views). |
| vision_transformer | 183 rounds | 526 s | The false `Logit` method changes (rounds 02 and 17) and the empty-baseline rollback candidate (round 17) are gone: `methods_changed=[]`, `rollback_candidate=[]`. `iter(...)` no longer creates replication signals, and specification changes fell from 28 to 25 rounds. Still noisy: notebook output (Keras/TF and wget progress/log lines) and generic condition lines keep rounds 02/17/61 as `specification_changed` (and therefore `method_change`), two `sims` variables still trigger `replication_change` at round 117, and results in README Markdown tables remain unparsed. |
| esm | 163 rounds | 197 s | **`seqid` is now inferred as the row key**: rounds 74 and 79 report `inferred_key`, `changed_rows=4`, `changed_fields=["log_likelihood"]` in Basic observations (previously `unmatched`); across the two rounds, eight rows and two fields changed (`log_likelihood` 4/4 up, mean −1.6839 → −1.6142). Round history still has no views for 108/163 rounds because of the 512 MiB budget, so those two rounds remain `unknown` in the history section. |

A first sensitivity recheck run exposed a regression introduced by numeric
identifier keys: `n_obs` inside a composite row key made all result-field changes
look like `sample_change`. The row-key heuristic now applies only to label-keyed
tables (`statistic`, `term`, `metric`, etc.), and a final rerun confirmed
`result_change`. This regression and its fix are covered by tests.

The recheck confirms the targeted fixes and the new XLSX/seqid behaviour. It does
not remove the larger limits above: the 512 MiB history budget, the default
200-round cap, repetition-candidate noise, non-UTF-8 CSV decoding, Markdown/LaTeX/
Parquet result carriers, and residual notebook-output false positives remain
open. None of the five repositories contains a `.dta` or `.xlsm` sample, so DTA
117/118 and XLSX-with-macros coverage rests on unit/integration tests and synthetic
files, not on this public-repository run.

## v0.0.16 scope

v0.0.16 adds result lifecycle events, cross-file related-result candidates,
byte-level file restoration candidates and static Python model tracking. None of
these was part of the v0.0.14 runs or the selected v0.0.15 recheck, and no new
five-repository run was made for v0.0.16. They are covered by the 1,244-test suite
and by the frozen held-out evaluation ([`heldout-v016.md`](heldout-v016.md)),
which scored the released core extractor on five synthetic projects using JSON
results, Markdown report tables, structured claims/questions and protocol files.
Core precision was 1.0000 and recall 0.2222 (18/81, 0 false positives, 5/5 control
rounds clean); its misses were mostly formats outside the core parser. The
v0.0.14 observations above and the 512 MiB history budget, repetition-candidate
noise, non-UTF-8 CSV and residual notebook-output limits still stand; v0.0.16
does not change them.

## v0.0.17 scope

v0.0.17 adds nested JSON results, Markdown result tables, structured
claims/questions and protocol/config parameters, column-name alignment for pure
reorders, narrative-change candidates and a homepage digest. No new
five-repository run was made for v0.0.17; tests cover these paths. The frozen benchmark excludes narrative candidates and the homepage digest
([`heldout-v017.md`](heldout-v017.md)). On that six-project, 44-round, 107-event
corpus the core-only adapter scored strict/lenient precision 0.9880, recall
0.7664 and F1 0.8632; within the promised supported formats it scored precision
0.9877 and recall 0.9756, while unfamiliar formats (R/YAML/XML/LaTeX) reached
recall 0.0800. All five control and six baseline rounds were clean, and 11/97
entries were explicit `indeterminate` rather than no-change claims. One
supported TSV `row_deleted` target-key mismatch came from the evaluation
adapter's row-key extraction, and JSON `status=superseded` is not yet a core
event. On the two-project comparison slice (41 facts), direct Codex scored 41/41
while the frozen Roundweft core slice scored 28/41 (supported 26/27, unfamiliar
2/14; P 1.0000, R 0.6829). The public-repository observations, the 512 MiB budget, repetition
noise and non-UTF-8 CSV limits are unchanged; the held-out corpus is synthetic
and does not replace a large public-project study.

## Limits of this validation

- **No ground truth for most rounds.** A commit is not a research round; README
  wording, merge commits, or upload batches can dominate a project's Git history.
  Positive and negative findings are spot checks with file/commit evidence, not
  accuracy statistics.
- **Five repositories, one run each.** They were selected for permissive licences,
  real history, result material, and manageable size. They are not a random sample
  and contain no interview, proprietary, or unpublished material.
- **Basic only.** No model was called; semantic labels, L2/L3 verification, and
  agreement were not tested here. The controlled-experiment pilot is separate:
  [`docs/controlled-experiment-pilot.md`](controlled-experiment-pilot.md).
- **Version scope.** The main runs used v0.0.14 to avoid a changing development
  tree. v0.0.15 fixes and XLSX/DTA support were exercised by the recheck and by
  unit/integration tests, not by a second full five-repository study. v0.0.16 and
  v0.0.17 add tests and held-out evaluations; neither was rerun on the five public
  repositories.

Raw run artifacts, the full Chinese report, and per-run logs are in the local
workspace (`build/real-projects-v015/`), which is omitted from the published tree
because it contains multi-gigabyte clones and machine-specific paths.
