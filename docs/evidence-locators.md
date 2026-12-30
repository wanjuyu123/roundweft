# Evidence locators

Roundweft separates four evidence questions:

| Level | Question | Current support |
|---|---|---|
| L1 | Does the cited file exist and match the recorded SHA-256 hash? | Yes, through `evidence` |
| L2 | Does the cited field, value, row, line, cell, or range exist? | Yes, through locator verification |
| L3 | Does the cited value support the audit statement? | Partially automated for explicit `value_checks` through `values`; free-form prose is not parsed |
| L4 | Is the audit judgment scientifically correct? | Not automated; requires independent review and replication |

`verified` in an evidence manifest means **L2 only**. It does not mean that a number has the direction, magnitude, or interpretation claimed in a summary. L3 relations are checked separately by `values`; see [`automation-validation.md`](automation-validation.md).

`monitor` and `render --project-root` run L2 and L3 together and show their results,
coverage, and hard failures on the report homepage. A report rendered without
`--project-root` says verification was **not run**; it does not imply that every locator
passed.

## What is checked

`evidence` checks every reference in `rounds[].evidence_refs` and `rounds[].claim_changes[].evidence_refs`. Files are hashed once even when several references cite them. Each locator result records:

- `round_id`, `source` (`round` or `claim_change`), optional `claim_id`, and `ref_index`;
- `path`, `locator`, file `kind`, and `status`;
- `reason` and per-clause `clauses`;
- `matched` rows, lines, columns, cells, sheets, or ranges where applicable.

The manifest also includes `locator_summary` with counts for each status and an `all_verified` flag.

## Statuses

| Status | Meaning |
|---|---|
| `verified` | Every parsed clause located its target; row-selecting table clauses intersect in at least one row. |
| `partial` | Some clauses located their target, but another clause was coarse or unsupported. |
| `whole_file` | The locator explicitly addresses the whole file or table (`whole file`, `all`, `all rows`). This is marked coarse, never silently counted as verified. |
| `unparsed` | No clause was understood for this file type. |
| `failed` | A parsed clause names a missing field/value/row/line/cell/range, or the file is missing, unreadable, or unsafe. |

File-level errors (missing, unreadable, or escaping paths) still fail `evidence`. Locator failures are recorded in the manifest; use `--strict-locators` to make them fail the command as well. The manifest is written even in strict mode so the failures can be inspected.

## CSV and TSV locators

Rows are one-based record numbers with the header on row 1. Clauses separated by `;` are ANDed.

| Form | Meaning |
|---|---|
| `field=value` | At least one data row has that value in the field. |
| `field=a/b` | Any slash-separated alternative matches. The literal value is also accepted. |
| `field=prefix1..4` | Inclusive numeric range expansion, e.g. `model=M1..4`. The prefix is written once, before the starting number. |
| `columns=a,b` | The named header columns exist. |
| `row=2` or `rows=2-8` | Record number or inclusive record range. |
| `text=needle` or `contains=needle` | Case-sensitive text appears in the table. |
| `whole file` / `all` / `all rows` | Reported as `whole_file`. |

Example: `family=change; outcome=primary_outcome; spec=h3`.

The locator does not parse numbers or compare magnitudes; values are matched as trimmed text. For a numerical assertion, cite the specific row and check the value manually or with a separate recomputation.

## Code and text locators

`line=N`, `lines=N-M`, and plain `N` or `N-M` use one-based physical line numbers. Any other non-structural clause is treated as a case-sensitive literal text search and reports the matching lines; structural table/XLSX forms on a text file are `unparsed`. An out-of-range line fails.

## XLSX locators

Supported forms:

| Form | Meaning |
|---|---|
| `sheet=Sheet name` | The worksheet exists. |
| `cell=A1` / `cell=Sheet!A1` | The cell exists and is non-empty. |
| `range=A1:B2` / `range=Sheet!A1:B2` | The range lies within the used extent and contains at least one non-empty cell. |
| `whole file` | Reported as `whole_file`. |

Cell and range values are not evaluated. A single `sheet=` clause scopes bare `cell` and `range` clauses regardless of clause order; an embedded sheet in the cell/range form (`range=Sheet!A4:E4`) always wins. Multiple distinct `sheet=` clauses make bare cell/range clauses ambiguous and `unparsed`, so embedding the sheet in the cell/range clause remains the clearest form. Other forms, including legacy `.xls` or binary files, are reported as `unparsed` unless the whole file is cited.

## Commands

```bash
python -m roundweft evidence audit/calibrated.json \
  --project-root ./research \
  --out audit/evidence.json

python -m roundweft evidence audit/calibrated.json \
  --project-root ./research \
  --out audit/evidence.json \
  --strict-locators
```

Without `--strict-locators`, the command prints the summary and exits successfully when files and hashes are valid, even if some locators are coarse or unparsed. `--strict-locators` exits 1 unless every reference is `verified`.

## Limits

- Locator verification is only as good as the locator text. A broad but valid locator such as `columns=a,b` verifies the columns, not a row-level claim.
- A non-empty XLSX range can still contain the wrong variable. For example, a workbook sheet may have one row for one interaction term and another for a different interaction; citing the former passes L2 but does not support a statement about the latter. Only an explicit L3 assertion or external review catches that.
- A text search confirms that a phrase appears; it does not assess context or meaning.
- XLSX evidence results are cell-existence checks, not formula or value checks; `values` separately compares numeric cells for declared L3 assertions.
- CSV matching is string matching after whitespace trimming; formatting differences such as `1` versus `1.0` do not match unless the value alternatives include both.
- Claim-level references are verified in exactly the same way as round-level references.

## Auditor prompt guidance (v0.0.11)

The public-project audit in v0.0.10 produced 27 locators of which 16 were
verified, 8 failed and 3 were unparsed. Most failures were prose descriptions
(`Panel A, Panel B and tablenotes`, `lines 5-7, rv_mu and rva_mu`, or
`Step 1: ... and Step 2: ...`) rather than malformed parser input. The fresh and
incremental auditor briefs now carry the same compact locator-format block:

- CSV/TSV: `field=value`, `row=N`, `rows=N-M`, `columns=a,b`, `text=exact substring`,
  or coarse `whole file` — not panel/step prose.
- Code, text, TeX, and Markdown: `line=N`, `lines=N-M`, or `text=exact substring`.
  A table-like `.tex` file should be cited by exact caption/row text or by lines.
- XLSX: `sheet=Name`, `cell=Sheet!A1`, `range=Sheet!A1:B2`, or `whole file`.
- Never invent line numbers, rows, or ranges. If a precise locator is not known,
  cite a broad but real region or `whole file` honestly; the verifier will mark
  coarse or unresolvable citations rather than treating them as verified.

This changes the instruction only. `locators.py` and `evidence.py` deliberately
do not auto-repair invalid prose citations or convert them into verified results,
so the 8 failed and 3 unparsed locators in the saved v0.0.10 audit remain failed
until a new audit is run. No live model call was made to test the new prompt in
v0.0.11; the guidance is covered by unit tests that also confirm the old prose
examples still fail.
