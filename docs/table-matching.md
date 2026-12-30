# Table row matching

Basic mode compares result tables between versions. A table can look different
because a result changed, or only because rows were reordered, inserted, or
removed. Treating row position as record identity would turn a plain `sort` into
hundreds of false "changed result" rows. v0.0.12 therefore matches rows by stable
identity before computing numeric change.

This document describes the matching contract in observation schema **0.2**.
The report and JSON record carry the same information.

## Matching order

| Priority | Method | When used | Numeric change claimed? |
|---:|---|---|---|
| 1 | **Declared key** | `--table-key` names the key columns | Yes, for matched rows only |
| 2 | **Inferred key** | A unique identifier or composite key is inferred from non-result columns | Yes, for matched rows only |
| 3 | **Row-content multiset** | No reliable key; rows are compared as an unordered multiset | Only "order changed" or "identical"; no per-field claim when the multiset differs |
| 4 | **Position warning** | No reliable key and the multiset differs | **No.** Position differences are disclosed as unverified, not as research-result change |

Position is never promoted to a record identity when it could create a false
numeric-change claim.

### Declared keys

```bash
# Key column `ID` in every table that has it
python -m roundweft monitor ./research --basic --table-key ID

# Table-specific composite key
python -m roundweft monitor ./research --basic \
  --table-key results/main.csv=country,year

# Repeatable; path-specific wins over a global key
python -m roundweft monitor ./research --basic \
  --table-key ID --table-key results/robustness.csv=model,variant
```

- `[PATH=]COL[,COL...]`: a path is relative to the project root (forward slashes
  are normalized); a key without `=` is global.
- A path-specific specification applies to that table. A global specification
  applies to every table whose header contains all named columns; if several
  global specifications fit one table, the first fitting specification is used.
- Key cells are matched case-sensitively after trimming surrounding whitespace.
  Every key cell must be non-empty and the combination must be unique on both
  versions. A declared key that fails these checks is **not** silently replaced:
  the table is marked `unmatched` with an explanation, and position differences
  are not counted as numeric change.
- Changing the value of a key column means the row no longer matches by key; it
  is reported as one removed and one added record, not as a numeric change.

### Inferred keys

If no declared key applies, Basic looks for a key that is unique and non-empty on
both versions:

- identifier-like column names (`id`, `key`, `code`, `name`, `country`, `year`,
  `firm`, `wave`, `model`, ...); or
- low-cardinality non-result columns whose value multiset is unchanged across the
  two versions (for example `country`, `year`, `group`, `n_obs`, `t_eval`).

Columns whose names look like measured results (`*_mean`, `*_std`, `estimate`,
`coefficient`, `se`, `p_value`, `ci`, `r2`, `mcfadden`, ...) are excluded from
key inference, so changing result columns cannot become "new rows". A greedy
search builds a composite key for tables such as the public sweep table, whose
design columns (`nuisance`, `n_obs`, `r2_alpha_source`, `g`, `t_eval`) jointly
identify all 96 rows. The chosen key is shown in the report and stored as
`matching.key_columns` with `key_source: "inferred"`.

Auto-inference is a convenience, not a semantic claim. If a key is ambiguous or
your table has unusual column names, declare it explicitly with `--table-key`.

## What each outcome means

For a modified or renamed table with identical headers and row widths:

| Outcome | `matching.mode` / `status` | `changed_rows` | `rows_added` / `rows_removed` | Report behavior |
|---|---|---|---|---|
| Key matched | `declared_key` or `inferred_key` / `matched` | Number of matched rows with any cell change | Key records present only on one side | Shows key columns; highlights numeric changes only when present |
| Reordered by key | key mode / `matched` | `0` when content is unchanged | `0` / `0` | Shows `order_changed: true`; no numeric change |
| Pure order-only, no key | `content_multiset` / `order_only` | `0` | `0` / `0` | "Rows identical as a multiset; order changed only" |
| Unreliable alignment | `unmatched` / `unmatched`, or `declared_key` / `unmatched` for an invalid declared key | `null` | Exact-row multiset additions/removals | Prominent warning; positional differences shown only as unverified; no numeric-change claim |
| Table added/removed | `not_applicable` / `not_applicable` | `0` | All rows on the existing side | Existing added/removed-table display |
| Header or row-width change | `not_applicable` / `not_applicable` | `null` | `null` | Structural-change note; no row alignment |

`changed_rows_ratio` is `changed_rows / rows_before` when a reliable changed-row
count exists, and `null` otherwise; it is never derived from unverified position
differences.

### Matching record

Every table entry carries a `matching` object:

```json
{
  "mode": "inferred_key",
  "status": "matched",
  "key_columns": ["nuisance", "n_obs", "r2_alpha_source", "g", "t_eval"],
  "key_source": "inferred",
  "reliable": true,
  "order_changed": false,
  "rows_matched": 96,
  "rows_unmatched_before": 0,
  "rows_unmatched_after": 0,
  "positional_diff_rows": null,
  "positional_changed_fields": [],
  "note": "Rows matched by inferred key ...; 46 matched row(s) changed."
}
```

For an unmatched table, `status` is `"unmatched"`, `reliable` is `false`,
`changed_rows` is `null`, `fields` and `changed_fields` are empty, and
`positional_diff_rows` / `positional_changed_fields` describe what a position-only
comparison would have reported — as a warning, not as established numeric change.
`rows_added` / `rows_removed` are exact-row multiset counts and are still reported.

Summaries expose `row_matching_totals`, `rounds_with_row_order_changes`, and
`rounds_with_unmatched_tables`. Only reliably matched numeric deltas enter
`numeric_change_totals` and `rounds_with_numeric_changes`.

## Examples

### Reorder, insert, then change a value

A table keyed by `ID` with rows `A/B/C`:

| Round | Table change | Expected observation |
|---|---|---|
| 01 | Initial `A=1, B=2, C=3` | Table added; no comparison |
| 02 | `C, A, B` (same values) | `changed_rows=0`, `rows_added=0`, `rows_removed=0`, `matching.order_changed=true`; report shows order-only |
| 03 | Prepend `Z=0` to `C, A, B` | `rows_added=1`, `changed_rows=0`; common-key order unchanged; no false changes to A/B/C |
| 04 | Change `A` from 1 to -1 | `changed_rows=1`; `fields` reports the change; `rows_added=0`, `rows_removed=0` |

Without a key, round 02 still reports order-only (multiset comparison), and round
03 isolates the added row by content multiset. A true value change without a key
cannot be attributed to a stable record, so Basic warns rather than claiming a
numeric change.

### Public regression table

The public MIT-licensed fixture's `results/sweep_dgp1/nuisance_r2.csv` has no
single unique identifier column. Since the measured columns (`mcfadden_mean`,
`mcfadden_std`, `r2_*`) are excluded, Basic infers a design-column composite key.
Round 09 still reports 96→96 rows, 46 changed rows (47.92%), and changed fields
`mcfadden_mean`/`mcfadden_std`, matching the independent calculation. The report
shows the key columns so a reader can inspect the alignment assumption.

## Limits

- Only CSV, TSV, and TAB are parsed; XLSX/Parquet/DTA are reported but not
  compared.
- Headers must match exactly (order and names). A changed header is a structural
  change; row alignment is not attempted. Duplicate column names are matched by
  position and noted, but a declared key should name unambiguous columns.
- Row widths must match the header; malformed rows are not silently aligned.
- Composite inference is greedy and bounded; unusual tables should declare keys.
  A valid key can match rows even when the table contains duplicate-looking
  values, but only if the full key combination is unique on both sides.
- Non-identifier low-cardinality candidates are used for inference only when
  their value multiset is unchanged across the two versions. A generic table with
  columns such as `x,y` may therefore be `unmatched` unless a key is declared.
- Multiset comparison preserves duplicate row counts and detects pure reordering,
  but cannot identify which record changed when the multiset differs and no key
  exists. It does not guess fuzzy matches.
- Identical header and rows do not prove semantic equivalence: numbers can be
  unchanged while meaning changes, and columns not parsed (or unparsed formats)
  are outside the comparison.
- This layer establishes record alignment, not scientific correctness. Numeric
  change may be noise, a bug fix, a relabeling, or a robustness check; semantic
  meaning remains outside Basic.

See [`basic-mode.md`](basic-mode.md) for the overall Basic report and limitation
boundary, and [`incremental-audits.md`](incremental-audits.md) for the semantic
monitor's change-impact rules.
