# Roundweft Alpha release checks

## 1. What ships

A GitHub Release contains:

- `roundweft-<version>-py3-none-any.whl` and `roundweft-<version>.tar.gz`;
- `Roundweft-demo-languages.zip` (the English, Spanish, and Simplified Chinese
  three-round example plus the research-history example);
- standalone `Roundweft-demo.html` and `Roundweft-research-history-demo.html`;
- `SHA256SUMS.txt` for the downloaded files.

The example reports and demo projects use invented data. The public regression
fixture has its own
[provenance notes](../tests/fixtures/public_case/sensitivity-for-did/ORIGIN.md).
The source tree also contains the frozen v0.0.16 benchmark under
`evaluation/heldout_v016/` with `evaluation/heldout_predict_v016.py`, and the new
frozen v0.0.17 held-out corpus, scorer and core-only adapter under
`evaluation/heldout_v017/` and `evaluation/heldout_predict_v017.py`. Scored
predictions and reports are local `build/` artifacts, not release assets. The
v0.0.17 research-history demo ([`docs/demo/history.html`](demo/history.html))
is regenerated with the homepage digest, structured-record and narrative
candidate sections.

## 2. Verify a download

Download the wheel or source archive and `SHA256SUMS.txt` from the same release.
Compare the hash of the downloaded file with the matching entry. Use
`Get-FileHash <file> -Algorithm SHA256` in PowerShell or `shasum -a 256 <file>` on
macOS.

## 3. Test locally

From a clean source checkout with Python 3.11 or later:

```sh
python -m unittest discover -s tests
python -m roundweft monitor examples/monitor-demo --basic
python -m roundweft monitor examples/monitor-demo --basic --state-dir build/demo-state
```

The v0.0.17 full suite has 1,555 tests.

Open the resulting local report. Basic records observable changes; its
explicit-statement section compares clearly labelled headings and fields and
reports unknown or not-compared cases with reasons. Local reports are
Chinese-first with some English labels and bilingual labels in the statement and
fact views. The static demos are available in English, Spanish, and Simplified
Chinese; the program as a whole is not trilingual.

Table-format coverage (v0.0.15) can be checked directly through the test suite:

```sh
python -m unittest tests.test_xlsx_table tests.test_dta_table tests.test_table_formats_integration
```

v0.0.16 research-history and held-out coverage can be checked directly:

```sh
python -m unittest tests.test_python_static tests.test_result_linking tests.test_model_tracking tests.test_heldout_predict
python -m unittest tests.test_round_history
```

`test_round_history` contains the v0.0.16 `ResultLifecycleTests`,
`ResultLifecycleAvailabilityTests`, `FileRestorationTests` and
`PythonModelHistoryTests` integration classes.

v0.0.17 format, structure and narrative coverage can be checked directly:

```sh
python -m unittest tests.test_json_results tests.test_markdown_tables tests.test_structured_research tests.test_narrative_changes tests.test_result_linking_observations tests.test_history_digest tests.test_history_formats
python -m unittest tests.test_round_history
```

The v0.0.16 benchmark is retained unchanged. The v0.0.17 corpus is also frozen
and was scored once:

```sh
python evaluation/heldout_predict_v017.py --runs-dir build/heldout-v017/runs
python evaluation/heldout_v017/evaluate.py \
  --predictions build/heldout-v017/runs/roundweft-core-v017.json \
  --labels roundweft-core-v017 \
  --json-out build/heldout-v017/runs/heldout_v017_report.json \
  --summary-out build/heldout-v017/runs/heldout_v017_summary.txt
```

Prediction hashes, strict/lenient results, the supported/unfamiliar breakdown,
error attribution and the post-score-identified TSV row-key adapter defect are
in [`heldout-v017.md`](heldout-v017.md). Both corpora are spent; future rule
changes require a new frozen revision, not edits to these assets.

The direct-Codex comparison slice (`comparison_subset.json`, 2 projects / 15
rounds / 41 facts) and its frozen predictions, reports and blind workspace are
local evidence under `build/heldout-v017/codex-compare/`, not release assets.
They are label-bearing and must not be used for future tuning. Results are
summarized in [`heldout-v017.md`](heldout-v017.md).

The held-out corpus is frozen and scored once. To verify it locally:

```sh
python evaluation/heldout_predict_v016.py --runs-dir build/heldout-v016/runs
python evaluation/heldout_v016/evaluate.py \
  --predictions build/heldout-v016/runs/roundweft-core.json \
                build/heldout-v016/runs/roundweft-extended.json \
  --labels core extended \
  --json-out build/heldout-v016/runs/heldout_report.json \
  --summary-out build/heldout-v016/runs/heldout_summary.txt
```

The corpus is published so the score can be checked; it must not be used to tune
a later release. Prediction hashes and results are in
[`heldout-v016.md`](heldout-v016.md).

Before sharing a report, check paths, values, and notes for private information.
See [storage and privacy](security-and-storage.md).
