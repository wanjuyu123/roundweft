# Roundweft Alpha release checks

## 1. What ships

The release includes the Python package, tests, documentation and synthetic examples.
The example reports use invented data. The public regression fixture has its own
[provenance notes](../tests/fixtures/public_case/sensitivity-for-did/ORIGIN.md).

## 2. Verify a download

Download the wheel or source archive and SHA256SUMS.txt from the same release.
Compare the hash of the file you downloaded with the matching entry.
Use `Get-FileHash <file> -Algorithm SHA256` in PowerShell or `shasum -a 256 <file>` on macOS.

## 3. Test locally

From a clean source checkout with Python 3.11 or later, run

```sh
python -m unittest discover -s tests
python -m roundweft monitor examples/monitor-demo --basic
python -m roundweft monitor examples/monitor-demo --basic --state-dir build/demo-state
```

Open the resulting local report. Basic records observable changes.
Its explicit-statement section compares only clearly labelled headings/fields
and reports unknown/not-compared cases with reasons. Basic cannot establish
scientific validity or explain why a number changed. Local reports are
Chinese-first with some English labels and bilingual Chinese/English labels in
the new statement/fact views; the static demo provides English, Spanish, and
Simplified Chinese, but the program is not fully trilingual.
Before sharing a report, check paths, values and notes for private information.
See [storage and privacy](security-and-storage.md).
