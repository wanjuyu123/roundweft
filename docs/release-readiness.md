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

Open the resulting local report. Basic records observable changes; its
explicit-statement section compares clearly labelled headings and fields and
reports unknown or not-compared cases with reasons. Local reports are
Chinese-first with some English labels and bilingual labels in the statement and
fact views. The static demos are available in English, Spanish, and Simplified
Chinese; the program as a whole is not trilingual.

v0.0.15 table-format coverage can be checked directly through the test suite:

```sh
python -m unittest tests.test_xlsx_table tests.test_dta_table tests.test_table_formats_integration
```

Before sharing a report, check paths, values, and notes for private information.
See [storage and privacy](security-and-storage.md).
