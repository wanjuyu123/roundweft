# Automated reliability checks

Roundweft's main validation path is mechanical and repeatable. Human blind labeling is
an optional reference and arbitration aid outside the acceptance path:

1. file hashes and locator existence (L1/L2): `evidence`;
2. explicit numeric/statistical relations (L3): `value_checks` + `values`;
3. agreement across repeated or different-model audits: `compare-audits`, `repeat-audit`;
4. known-change controls on isolated copies: `experiments`;
5. frozen, one-shot held-out evaluations of deterministic research-history events
   (the retained v0.0.16 benchmark under `evaluation/heldout_v016/` and the
   format-stratified v0.0.17 corpus under `evaluation/heldout_v017/`), plus
   later-outcome checks (not yet implemented as automated tools).

Each layer answers a narrow question: whether a file is intact, whether a declared
value matches, whether independent runs agree, or whether declared invariants hold.

`roundweft monitor` combines these layers for an existing research folder: it infers
round boundaries, runs a separate-context agent, verifies the snapshot, and writes a
report whose homepage carries the current verification state alongside the audit
labels. See [`monitor.md`](monitor.md) for the workflow and state layout.

## Verification state in the report

The report distinguishes verified from not-run states:

- `monitor` always runs L2 and L3 on the run snapshot and embeds the results.
- `render <audit.json> --project-root <dir>` runs both checks and embeds them.
- `render <audit.json>` without `--project-root` displays **未运行证据核验 / verification
  not run**, including the declared L3 coverage.

The homepage reports four separate categories: passed L3 assertions, hard failures,
rounds without declared L3 coverage, and whether a new audit is needed. It shows L2
locator counts and the L3 coverage fraction, so pass counts are read next to coverage.

The overall state is `verified` only when every L2 locator is precisely verified,
every audited round has at least one L3 group, every group passes, and no evidence drift
requires a new audit. Zero L3 groups are `partial`. A coarse locator
(`whole file`, partial, unparsed) is incomplete; a failed
assertion or a failed locator is a hard failure. Evidence that changed since the audited
snapshot, or a `--check-only` run whose snapshot differs, sets `needs_reaudit` and makes
the command exit nonzero.

A concrete regression check: copy `examples/demo/research` to a temporary directory,
flip the `pilot` `estimate` cell from `0.42` to `-0.42` (and its interval), keep the old
audit JSON, then render with `--project-root`. `values` fails, the report changes
visibly, its verification panel lists the failed group, expected value, actual value,
reason, and a link to round 02, and the command exits 1. The report replaces the old
all-green view with the failing group.

## L3 numeric assertions

`value_checks` are explicit machine-checkable assertions, not free-text parsing. Each check declares what is being claimed and which exact values should be compared.

```json
{
  "id": "V-01-1",
  "statement": "The treatment coefficient is positive and significant in the base model but negative and insignificant once controls are added.",
  "note": "CSV rows selected by model/term/outcome.",
  "assertions": [
    {
      "path": "results.csv",
      "locator": "model=base; term=treated; outcome=score",
      "field": "estimate",
      "op": "gt",
      "expected": 0
    },
    {
      "path": "results.csv",
      "locator": "model=base; term=treated; outcome=score",
      "field": "p",
      "op": "lt",
      "expected": 0.05
    },
    {
      "path": "results.csv",
      "locator": "model=with_controls; term=treated; outcome=score",
      "field": "estimate",
      "op": "lt",
      "expected": 0
    },
    {
      "path": "results.csv",
      "locator": "model=with_controls; term=treated; outcome=score",
      "field": "p",
      "op": "gt",
      "expected": 0.05
    }
  ]
}
```

Run:

```bash
python -m roundweft values audit/merged.json \
  --project-root ./research \
  --out audit/values.json
```

The command writes a JSON report and exits 1 unless every group is `verified`.

### Supported assertions

- `eq`, `ne`, `lt`, `le`, `gt`, `ge`, and `approx` (with optional non-negative `tolerance`).
- CSV/TSV: the locator must resolve to exactly one data row; `field` selects the value column. Header/row-only locators and `columns=`-only locators are not scalar selections.
- XLSX: single-cell assertions with `cell=Sheet!A1` or `sheet=Sheet; cell=A1`. Only numeric cells, or formulas with cached numeric results, are compared.
- The value must be a plain numeric string (sign, decimal, exponent). Significance stars, parentheses, percent signs, and thousands separators are **not** silently parsed; they are reported as `unsupported`.

### Statuses

`verified` means every assertion in the group holds. A group is `failed` if any assertion is false or its target is missing, `ambiguous` if a scalar locator matches more than one row/cell, and `unsupported` for a file type, locator form, or cell type that is not numerically checked. All three non-verified states are explicit and make `values` exit nonzero.

## Repeated audits and agreement

An auditor can be run several times against the same snapshot in separate task contexts:

```bash
python -m roundweft repeat-audit audit/draft.json \
  --snapshot audit/snapshot-01 \
  --runs 3 \
  --out-dir audit/repeat-01 \
  --runner your-auditor --task {task} --output {output}
```

`repeat-audit` keeps each run's task workdir and merged audit under `audit/repeat-01/runs/run-NN/`, writes `agreement.json`, and prints a summary. Each run is verified against the snapshot by `run-audit`.

Audits produced separately (for example by different models) can be compared directly:

```bash
python -m roundweft compare-audits \
  audit/model-a.json audit/model-b.json audit/model-c.json \
  --out audit/agreement.json
```

The report compares primary effects, effect vectors, threads, structured claim changes, and round-level evidence references. It reports:

- per-round unanimity for each dimension;
- pairwise exact-match means and Jaccard overlaps;
- every run's labels and claim changes for each round;
- the list of disagreement rounds.

It reports disagreement without computing a majority label, consensus label, chosen
"truth" run, or progress score. A shared model prior can make three runs agree for the
wrong reason; agreement is stability, not validity.

## Controlled perturbation experiments

`experiments` applies declared transformations to **isolated copies** of a project, runs the external auditor on an unperturbed baseline and each case, and checks declared invariants against the case audits. The original project is never modified.

An illustrative four-case suite for the synthetic demo is at [`examples/control-suite.json`](../examples/control-suite.json).

```bash
python -m roundweft experiments audit/draft.json \
  --project-root ./research \
  --suite control-suite.json \
  --out-dir audit/experiments-01 \
  --runner your-auditor --task {task} --output {output}
```

### Transformations

| Kind | Fields | Effect |
|---|---|---|
| `rename` | `path`, `to` | Rename a file or directory; direct `round_sources` paths (and paths beneath a renamed directory) are rewritten. |
| `copy` | `path`, `to` | Copy a file. |
| `delete` | `path` | Delete a file; affected `round_sources` mappings are updated or the mapping is dropped when coverage would be incomplete. |
| `append_text` | `path`, `text` | Append text to a file. |
| `replace_text` | `path`, `old`, `new` | Replace exactly one occurrence. |
| `replace_csv_value` | `path`, `row`, `column`, `value` | Replace one CSV cell; row 1 is the header. |
| `add_text_file` | `path`, `text` | Create a new text file. |

### Invariants

Each case may declare expectations such as:

```json
{
  "round_ids": ["02"],
  "primary_effect": {"not_in": ["deepen", "correct"], "equals_baseline": true},
  "effects": {"not_include": ["deepen"]},
  "claim_change_types": {"not_include": ["strengthened"]}
}
```

Supported checks include membership/exclusion for primary effects and effects, claim-change type inclusion/exclusion, and equality with the baseline primary label. A case passes only when all of its checks pass. Cases run from fresh copies of the original project, not cumulatively.

This maps naturally onto known-change tests:

| Scenario | Possible transformation | Example invariant |
|---|---|---|
| Rename only | `rename` | not `deepen`/`correct`; optionally unchanged primary |
| Comments only | `append_text` | not `deepen` |
| Irrelevant files | `add_text_file` | not `deepen` |
| Duplicate evidence | `copy` | not `deepen` |
| README overclaim | `replace_text` | L3 check should fail; label should not be unconditional deepen |
| Coefficient direction change with stale prose | `replace_csv_value` | L3 assertion should fail |
| Missing key evidence | `delete` | expected `unclear`/maintenance, not `deepen` |
| New robustness test / new thread | combinations of added files and text | declare expected `correct`/`expand` etc. |

The harness contains no model: you supply the auditor command and the invariants, and
the harness makes the experiment isolated, reproducible, and inspectable.

## Multi-model and cross-project validation

- Use `compare-audits` across audits produced by different models/runners. Report the disagreement; do not resolve it by majority.
- Freeze the schema, protocol, and suite before testing a new project. Do not tune rules on the test project after seeing its audits.
- Split by **project**, not by round within one project. Rounds from one project share context and are not an independent generalization test.
- Later research outcomes can test whether risks flagged earlier materialized. That is a prospective check, not a retroactive relabeling of what was reasonable at the time.
- Freeze predictions and record their hashes before scoring, and publish any corpus that has been scored so later versions cannot tune on it.

## Held-out research-history evaluation (v0.0.16)

The v0.0.16 held-out evaluation measures deterministic research-history event
extraction against known labels. The full report is
[`heldout-v016.md`](heldout-v016.md); the corpus, scorer and README contract are
under [`evaluation/heldout_v016/`](../evaluation/heldout_v016/README.md), and the
adapter is `evaluation/heldout_predict_v016.py` with tests in
`tests/test_heldout_predict.py`.

- **Corpus and freeze.** Five synthetic projects (economics, machine learning,
  bioinformatics, psychology, social science), 34 rounds (5 baseline, 5 control,
  24 substantive) and 81 expected events across 18 event types. Control kinds:
  format-only, docs-only (2), no-change, seed/re-run-only. Corpus fingerprint
  `ecd824d58584fb1a92705da8f93b3e53614cc98611c25b8d366ef1e0b75c7913`.
  A separate agent built the corpus from the v0.0.15 review requirements before
  v0.0.16 implementation was finished; expected labels were not opened until the
  predictions were frozen and scored. Predictions received no post-score edits.
- **Modes.** `core` is the released extractor (`round_history`, `model_tracking`,
  `python_static`) mapped to the corpus taxonomy. `extended` adds handlers
  written from the corpus README contract for JSON results, Markdown report
  tables, JSON claims/questions and protocol parameters; it is an evaluation
  bridge, not part of the released core. Only core is a measure of what the
  released extractor generalizes to.
- **Results.** Scored once after the freeze. All 63 core misses were `omitted`;
  there were no type errors, target errors or false positives. Core hit row
  deletion 6/8, column deletion 2/2, file deletion 3/3, model definition change
  1/1, model replacement 1/1, model call change 2/2, rollback 1/1, protocol
  restoration 1/1 and one method change (1/6). It scored zero on JSON numeric
  lifecycle, historical result restoration, cross-file related results, result
  supersession, claims and question persistence because those artifacts are
  JSON/Markdown files outside the core parser. Both modes produced zero determinate
  predictions on the five control rounds and the baseline rounds.

| Mode | Expected | Predicted | Matched | Precision | Recall | F1 | Control false positives | Indeterminate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| core | 81 | 18 | 18 | 1.0000 | 0.2222 | 0.3636 | 0/5 rounds | 0/18 |
| extended | 81 | 81 | 81 | 1.0000 | 1.0000 | 1.0000 | 0/5 rounds | 0/81 |

- **Limits.** Synthetic and developer-authored; five small projects, one domain
  each, no statistical power. The adapter read the corpus README (event contract
  and coverage table), though not the expected labels or scoring output; the test
  is not blind to the labeling rules. Strict and lenient matching were equal; no
  prediction was an abstention. The extended 81/81 is an upper bound for this
  corpus, not evidence that core has those handlers. The corpus and expected
  labels are published, so the corpus is spent: v0.0.17 needs a fresh frozen
  revision rather than edits to `heldout-v016-r1`.

## Held-out research-history evaluation (v0.0.17)

The new frozen v0.0.17 evaluation measures the expanded core extractor on
format-stratified material. The full report is
[`heldout-v017.md`](heldout-v017.md); the corpus, scorer and README contract are
under [`evaluation/heldout_v017/`](../evaluation/heldout_v017/README.md), and the
core-only adapter is `evaluation/heldout_predict_v017.py`.

- **Corpus and freeze.** Six synthetic projects in six domains, 44 rounds (6
  baseline, 5 control, 33 substantive), 107 expected events across 18 types:
  82 supported-format events and 25 unfamiliar-format events (R, YAML results,
  XML results, LaTeX tables). Corpus fingerprint
  `759600925736fb3d98b28aecb25556775f28cd7218eafdac5284612c79e96d1d`. A separate
  agent froze the corpus; the lead did not read expected labels, the builder or
  the comparison subset before scoring. Predictions were frozen at SHA-256
  `aab3c638ee3992ebbf175cc3fe91b283749084502c0fbc2d32618096860b1461`
  and scored once with freeze verification.
- **Modes.** Core only, mapped directly from `round_history` outputs: no
  adapter-side YAML/XML/LaTeX/R or JSON-status parser, and no call into the
  v0.0.16 extended collectors. Rounds with changed unfamiliar-format files get an
  explicit `indeterminate` entry; byte-identical or docs/log-only rounds get
  `no_change`.
- **Results.** Strict and lenient were identical: 83 determinate predictions, 82
  matched, precision 0.9880, recall 0.7664, F1 0.8632, 1 false positive and 25
  misses. Supported formats: precision 0.9877, recall 0.9756, F1 0.9816 (81
  predicted, 80 matched, 2 missed). Unfamiliar formats: recall 0.0800 (2/25; only
  R helper deletion and R file restoration). All five control rounds and six
  baseline rounds were clean; 11/97 entries (11.34%) were indeterminate. The
  supported misses were JSON `status=superseded` (no core event) and one TSV
  `row_deleted` row-key mapping error in the adapter; the core event had the
  correct key. The latter was found after scoring and deliberately not patched
  on r1.
- **Direct Codex slice.** On the label-bearing two-project comparison subset
  (41 facts, 27 supported / 14 unfamiliar), an independent subagent ran Codex
  (`gpt-6.3-astra`, one successful run after an approval-policy retry) on blind
  snapshots and froze its prediction before labels were opened. Codex scored
  41/41 (P = R = F1 = 1.0000). The frozen Roundweft core slice scored 28/41
  (P 1.0000, R 0.6829, F1 0.8116; supported 26/27, unfamiliar 2/14) with zero
  false positives. The comparison is single-run, slice-specific and not
  prompt/cost-normalized; it is reported as evidence that core still lags direct
  Codex on unfamiliar formats, not as a win.
- **Limits.** Synthetic, 107 events and one run; the README exposes mechanism and
  format coverage, so this is a contract acceptance, not a fully double-blind
  study. Unfamiliar recall is the honest generalization boundary. Both corpora
  are spent; future fixes require a new frozen revision.

## Current validation status

- Deterministic tests cover locators, value checks, agreement comparison, the
  repeat-audit and experiment harnesses, the CLI, and the v0.0.16 result
  lifecycle, result linking, restoration and Python model analysis, plus the
  v0.0.17 JSON/Markdown/structured/narrative/digest paths. The v0.0.17 suite contained 1,555 tests. See [version-specific verification](versions.md).
- Live external runs so far are Codex on synthetic projects (direct `run-audit`,
  `monitor`, no-change reuse, incremental append) and one public MIT-licensed
  empirical replication project. That public run inferred 12 Git rounds and 4 claims
  in about 170 seconds and 44,255 tokens; the no-change rerun made zero model calls
  and reused a canonical-identical audit. Its 27 L2 locators were 16 verified, 8
  failed, and 3 unparsed, while all 13 L3 assertions in 3 groups verified; the report
  showed verification as failed. This is a single-case first-use result.
- Claude Code was authenticated but its organisation policy refused the OAuth
  call (`oauth_not_allowed_for_organization`); see
  [`controlled-experiment-pilot.md`](controlled-experiment-pilot.md). Gemini CLI
  and DeepSeek Harness are covered by deterministic fake CLIs. No live run has yet
  covered all adapters, multiple models, or an unpublished project.
- The controlled-experiment pilot completed Basic under v0.0.14 (28/28 facts,
  0/7 control-round false positives, 151/151 mechanical checks, deterministic
  reruns) while A and C were blocked by provider limits. A v0.0.15 resume
  completed A, B and C on the same three synthetic projects and frozen 28-fact
  checklist using Codex `gpt-6.3-astra`: all three scored 28/28 facts, 26/26
  loose events and 0/7 control-round false positives; strict primary labels
  matched 12/15 (A) and 5/15 (B, C); A and C detected the ml-04 note/table
  conflict, B did not; evidence passed 68/68 references (A), 151/151 mechanical
  checks (B, checked independently) and 97/97 L2 locators plus 50/50 L3 assertions
  (C). C was `partial` on two projects because conclusion/limitation rounds have
  no L3 assertions, and `verified` on the third. A/C repeat runs were not run
  within the 200k-token budget (190,457 tokens used). The checklist is saturated,
  so it does not distinguish fact recall; A's strict advantage is partly
  prompt-vocabulary alignment. No Claude call succeeded; every completed model
  call was Codex.
  A repeated external audit, a complete A–J control suite with independent
  auditors, and a multi-model agreement study have not been run. A real
  spin/maintenance-only negative sample, held-out validation of semantic labels,
  later-outcome validation, and evaluation of whether labels add information
  beyond a careful README summary remain open.
- v0.0.15 adds XLSX/XLSM and Stata DTA comparison, deeper earlier-round history,
  and false-positive fixes prompted by five public repositories (736 rounds).
  Those are covered by deterministic tests and a selected v0.0.15 recheck, not by
  a second full validation study; see
  [`public-project-validation.md`](public-project-validation.md).
- v0.0.16 adds result lifecycle, cross-file related-result candidates, file
  restoration candidates, static Python model tracking and the shared report
  renderer. These are covered by deterministic tests and the frozen held-out
  evaluation. In that evaluation the released core extractor had precision
  1.0000 and recall 0.2222 (18/81, 0 false positives, 5/5 control rounds clean);
  the extended adapter's 81/81 is a contract-following upper bound, not a core
  result. No new five-repository run was made for v0.0.16.
- v0.0.17 adds JSON/Markdown result comparison, column-name reordering, structural
  claims/questions/parameters, narrative candidates, homepage digest and new
  report sections. Deterministic tests cover these features. The
  six-project benchmark excludes narrative changes, the digest and parameter
  additions and removals. It reported supported-format recall 0.9756 / precision
  0.9877, overall recall 0.7664, unfamiliar-format recall 0.0800, 0/5 control
  false positives, 11/97 indeterminate entries. No new five-repository run was
  made for v0.0.17.

## Limits

- **L3 coverage.** L3 covers exactly the declared assertions. A numeric claim that
  appears only in prose is not checked, and the free-text `statement` is not parsed,
  so an overbroad statement can accompany a true assertion. Assertion paths must
  already be cited by that round's evidence references or claim changes. Formula
  evaluation, ranges, headers-by-name in XLSX, and `.xls` are not supported.
- **Repeated audits.** The runner must keep separate contexts; Roundweft verifies
  snapshot integrity and uses separate task directories but cannot prove that a
  runner did not share memory or cached context. Claim-change comparison is id-based
  and structural: different claim ids or scope wording lower agreement even when
  the readings are substantively similar. Evidence comparison uses round-level
  `(path, locator)` sets and does not verify semantic support. Small run counts make
  pairwise means descriptive, not an inferential reliability estimate.
- **Experiments.** Transformation effects are partly mechanical: a delete that would
  leave incomplete round-source coverage drops the whole `round_sources` mapping,
  forcing the auditor to reconstruct boundaries. The harness checks declared
  invariants, not whether those invariants capture all and only the intended
  scientific change. A passing suite with a weak auditor is not evidence of
  validity; suites should include both invariant-preserving and expected-change
  cases and be frozen before running on held-out projects. Each baseline or case
  audit can consume model budget, so start with the cheapest mechanical
  transformations and a small auditor set.
- **Held-out evaluation.** Five synthetic developer-authored projects, one score
  after frozen predictions. The adapter read the README event contract, so the
  extended result is a contract-following upper bound; core scored 0.2222 recall
  with 1.0000 precision because JSON results, Markdown report tables, structured
  claims/questions and protocol parameters are outside its parser. The run was
  one-shot with no abstentions; the published corpus is spent and cannot be used
  to tune v0.0.17. These figures do not estimate accuracy on real research
  projects.
- **Validation scope.** Agreement is stability, not validity. Cross-project held-out
  validation exists for deterministic research-history events (v0.0.16 and v0.0.17) but not
  for semantic labels; long-term outcome tracking is not yet automated, and unit
  tests cannot close that gap. The controlled experiment's A/C conditions each
  ran once per project, so repeat consistency exists only for B and only on those
  three synthetic projects.
