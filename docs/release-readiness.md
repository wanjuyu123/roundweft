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
The source tree also contains the frozen v0.0.16 held-out corpus, scorer and
prediction adapter under `evaluation/heldout_v016/` and
`evaluation/heldout_predict_v016.py`; scored predictions and reports are local
`build/` artifacts, not release assets. The 11-round research-history demo
([`docs/demo/history.html`](demo/history.html)) is regenerated for v0.0.16 with
the new sections.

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

The v0.0.16 full suite has 1,244 tests.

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
