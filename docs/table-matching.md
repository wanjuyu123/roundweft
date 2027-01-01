# Table row matching

Basic mode compares result tables between versions. A table can look different
because a result changed, or only because rows were reordered, inserted, or
removed. Treating row position as record identity would turn a plain `sort` into
hundreds of false "changed result" rows. v0.0.12 therefore matches rows by stable
identity before computing numeric change.

This document describes the matching contract in observation schema **0.2**.
The report and JSON record carry the same information.

The research-history layer parses the same table formats but uses a narrower row
rule and reports a wider set of result-lifecycle events. The observation-layer
matching below (declared key, inferred key, or content multiset) is separate from
the research-history comparison described under
[Result lifecycle events](#result-lifecycle-events).

## Table formats

Basic compares four format families with the same row-matching and numeric-change
rules:

| Format | What is read | Notes |
|---|---|---|
| `.csv` | Comma-separated text | UTF-8 (optional BOM) or UTF-16 with BOM. |
| `.tsv`, `.tab` | Tab-separated text | Same decoding and caps as CSV. |
| `.xlsx`, `.xlsm` | First worksheet only | Shared strings, inline strings, cached formula values, numbers (raw cached text), booleans and error cells. Dates stay as raw serial values. Other worksheets and macros are not read. |
| `.dta` | Stata dataset, formats 117 and 118 | Variable names become the header; observations become rows. Numeric types (byte/int/long/float/double), strings (str# and strL), both byte orders and missing values (`.`/`.a`–`.z` → empty cell) are supported. Value labels, display formats and date conversion are not applied. |

Binary table readers use only the standard library and apply fixed safety limits
before parsing: a 5 MiB table blob, 200,000 rows, 1,000 columns; XLSX archives
are additionally checked for member count, declared and actual uncompressed
size, compression ratio, encryption, unsupported compression and XML size
(`DOCTYPE`/`ENTITY` declarations are rejected). DTA files must match their
declared map offsets and counts; malformed, truncated, encrypted or unsupported
inputs are reported as unparsed tables rather than partially compared.

Some formats keep their own row numbering for evidence:

- delimited text: `row=<1-based physical line>` (header is row 1);
- XLSX: `row=<physical worksheet row>`, preserved across skipped blank rows;
- DTA: `row=<1-based observation number>`.

Parquet, SAS, SPSS, R data, legacy `.xls`, ODS and other formats are recorded
as changed tables but have no cell-level parser.

## Matching order

| Priority | Method | When used | Numeric change claimed? |
|---:|---|---|---|
| 1 | **Declared key** | `--table-key` names the key columns | Yes, for matched rows only |
| 2 | **Inferred key** | A unique identifier or composite key is inferred from non-result columns | Yes, for matched rows only |
| 3 | **Row-content multiset** | No reliable key; rows are compared as an unordered multiset | Only "order changed" or "identical"; no per-field claim when the multiset differs |
| 4 | **Position warning** | No reliable key and the multiset differs | **No.** Position differences are disclosed as unverified, not as research-result change |

Position alone is not used as record identity when it could create a false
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
key inference, so changing result columns cannot become "new rows". The one
exception is a long-format result summary: a result-like column whose cells
contain no numbers is a label column. For example, in
`statistic,value` with rows `n_obs,12480` and `r2,0.31`, `statistic` is a
stable label column and becomes the key; the numeric `value` column is compared
per statistic. Such labels must be non-empty and stable across the two versions
(they may be unique); duplicate or renamed labels are not used as a key. A greedy
search builds a composite key for tables such as the public sweep table, whose
design columns (`nuisance`, `n_obs`, `r2_alpha_source`, `g`, `t_eval`) jointly
identify all 96 rows. The chosen key is shown in the report and stored as
`matching.key_columns` with `key_source: "inferred"`.

Auto-inference is a convenience. If a key is ambiguous or your table has unusual
column names, declare it explicitly with `--table-key`.

## What each outcome means

For modified or renamed tables, align a reordered set of unique, nonempty column names first. Then compare equal headers and consistent row widths as follows:

| Outcome | `matching.mode` / `status` | `changed_rows` | `rows_added` / `rows_removed` | Report behavior |
|---|---|---|---|---|
| Key matched | `declared_key` or `inferred_key` / `matched` | Number of matched rows with any cell change | Key records present only on one side | Shows key columns; highlights numeric changes only when present |
| Reordered by key | key mode / `matched` | `0` when content is unchanged | `0` / `0` | Shows `order_changed: true`; no numeric change |
| Pure order-only, no key | `content_multiset` / `order_only` | `0` | `0` / `0` | "Rows identical as a multiset; order changed only" |
| Unreliable alignment | `unmatched` / `unmatched`, or `declared_key` / `unmatched` for an invalid declared key | `null` | Exact-row multiset additions/removals | Prominent warning; positional differences shown only as unverified; no numeric-change claim |
| Table added/removed | `not_applicable` / `not_applicable` | `0` | All rows on the existing side | Existing added/removed-table display |
| Unalignable header or row-width change | `not_applicable` / `not_applicable` | `null` | `null` | Structural-change note; no row alignment. The research-history lifecycle records column additions/deletions (if any). |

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

## Result lifecycle events

The v0.0.16/v0.0.17 research-history layer reports what happened to a result across
adjacent available views, not only cells that were numeric on both sides. It reads
the same CSV/TSV/TAB, XLSX/XLSM and Stata DTA 117/118 formats with the same 5 MiB,
5,000-row, 100-column and 60-table caps, and matches rows by its own rule: the
shortest non-empty prefix of non-numeric columns that is unique on both sides.
Without such a key, rows align by position only when header and row count match
(`matching="row_order"`, marked `candidate_row_order`); when the row count differs,
only content-multiset row additions and deletions are reported and no numeric
comparison is made. v0.0.17 also compares nested JSON result objects under
`results/` (RFC 6901 pointer, dotted `metrics.*` field names, arrays by index) and
single-row GFM Markdown tables under `report/` (narrative mirrors; relation
sources only). Full fields and caps are in
[`monitor.md`](monitor.md#result-lifecycle).

| Event type | Trigger |
|---|---|
| `numeric_added` | A non-numeric cell becomes numeric, or a new row/column/file carries numeric values (a summary event). |
| `numeric_modified` | A matched cell's numeric value changed. |
| `numeric_removed` | A numeric cell became empty or a missing-value token (`NA`, `NaN`, `null`, `.`, ...); also the summary event for numbers removed with a deleted row/column/file. |
| `numeric_from_empty` | An empty or missing cell became numeric. |
| `row_added` / `row_deleted` | A row appears in or disappears from a matched table. |
| `column_added` / `column_deleted` | A column appears or disappears in a changed header. |
| `file_added` / `file_deleted` | A result-table file appears, or is absent from the current view. |
| `historical_result_restored` | A numeric value returns to a value seen in an earlier non-adjacent round within `1e-9` (candidate). |
| `indeterminate` | A numeric cell became non-numeric text such as `0.028***`, `(0.009)` or `pending`; no removal or modification is inferred. |

Availability is separate from a real deletion. A missing historical view,
unreadable file, oversized table or read-budget limit is recorded as
`material_unavailable`; malformed table content is `parse_error`; a table absent
from an available view whose previous content cannot be parsed is
`file_deleted_unparsed` with a parse problem. Only an absent row, column or file
in an available and parsed view is reported as deleted. A number becoming empty
or `NA` is `numeric_removed` and marked as missing data, not as a deleted result.

When the header has the same **unique** column-name set in a different order,
previous rows are aligned by column name and the normal row/numeric comparison
continues (`status="reordered_compared"`, `column_order_changed=true`); a pure
reorder creates no `column_added`/`column_deleted` events and does not hide numeric
changes. Added, removed or duplicate columns set `status="header_changed"`,
`matching="none"` and `comparison_incomplete=true`; column additions/deletions are
recorded, an unresolved `comparison_incomplete` record is added, and no row-by-row
numeric comparison is made. If the stable first column survives while a column is
removed, a removed row is still reported as `row_deleted` from that first-column
key, while the remaining columns are not numerically compared. Matched-cell numeric
events are per cell. Row, column and file events are one event each and may carry a
companion numeric summary event with `numeric_value_count`, `numeric_fields` and up
to six `sample_values`; the two granularities are not additive. Narratives and the
HTML table label structural summaries separately (for example `随行删除的数值`,
`新增列中的数值`) so they are not read as a cell becoming empty.
`historical_result_restored` compares the `after` value with the same
`(path, row_key, field)` in earlier non-adjacent available rounds and is a candidate,
not a conclusion or protocol restoration. Number fields for JSON results use the
dotted path from `metrics`, e.g. `metrics.diagnostics.peak_rmse`; a field moving from
numeric to a value held in an earlier round is treated as historical restoration by
the held-out contract, while empty → numeric remains `numeric_from_empty`.

Lifecycle events are capped at 120 per round and 240 top-level events, with up to
24 notes per round and 6 value samples per event. Omitted counts are recorded.

### Cross-file related results and restoration

`related_results` groups result observations from the same round when they share a
canonical metric and the same before/after state and values within `1e-9`, and span
at least two distinct paths. v0.0.17 sources include JSON results and single-row
Markdown report tables in addition to CSV/TSV/Excel/DTA tables; JSON metric names
strip the leading `metrics.` container and keep nested dotted paths. Groups keep
every source (up to 24 per group), are capped at 20 groups, never merge or delete
`table_changes`, and are candidates: equal values can come from independent
experiments. Groups whose metric is `value`/`values` with differing row keys are
flagged `long_format`. Numeric→empty/missing and empty/missing→numeric groups
(`direction=removed`/`added`) are display candidates; the held-out contract counts
only `numeric → numeric` groups with equal before/after values as
`cross_file_related`.

`restored_files` compares whole-file hashes: a code/config file or protocol-style
file whose bytes match an earlier non-adjacent round and differ from the
previous round is listed as `code`/`protocol` (capped at 20 per round).
Documentation restoration is not counted. Core restoration candidates do not
suppress method or model events; the v0.0.17 held-out adapter applies the evaluation
contract's path-level precedence rule separately. See
[`monitor.md`](monitor.md#byte-level-restoration-candidates).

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

- Cell-level parsing covers CSV, TSV/TAB, XLSX/XLSM (first worksheet) and Stata
  DTA 117/118. Parquet, SAS, SPSS, R data, legacy `.xls`, ODS and other formats
  are recorded but not compared. XLSX formulas use cached values; other sheets,
  merged ranges beyond their anchor cell and date conversion are not evaluated.
  DTA value labels, display formats and older/newer DTA releases are not applied.
- A pure column reorder with unique, nonempty names preserves comparison
  by name. The observation table sets `column_order_changed` and keeps the
  normal row-key checks. Changed membership, ambiguous reorders and malformed
  widths prevent ordinary row matching. Unchanged duplicate headers still use
  position, so declare only unambiguous key columns.
- Row widths must match the header; malformed rows are not silently aligned.
- Composite inference is greedy and bounded; unusual tables should declare keys.
  A valid key can match rows even when the table contains duplicate-looking
  values, but only if the full key combination is unique on both sides.
- Non-identifier low-cardinality candidates are used for inference only when
  their value multiset is unchanged across the two versions. A generic table with
  columns such as `x,y` may therefore be `unmatched` unless a key is declared.
- Multiset comparison preserves duplicate row counts and detects pure
  reordering. When the multiset differs and no key exists, it cannot tell which
  record changed, and it does not guess fuzzy matches.
- Identical headers and rows establish only content equality. Numbers can be
  unchanged while meaning changes; unparsed columns or formats are outside the
  comparison. Numeric change may be noise, a bug fix, a relabeling, or a
  robustness check; record alignment is not a verdict on scientific meaning.
- Research-history lifecycle events compare adjacent available views and are
  candidates. `material_unavailable` and `parse_error` are not deletions; a
  changed header records column additions/deletions (if any); row/column/file numeric summaries
  are not per-cell events; related groups may link independent experiments with
  equal values. The frozen held-out evaluation found the core extractor did not
  parse JSON result objects or Markdown report tables; see
  [`heldout-v016.md`](heldout-v016.md).

See [`basic-mode.md`](basic-mode.md) for the overall Basic report and limitation
boundary, and [`incremental-audits.md`](incremental-audits.md) for the semantic
monitor's change-impact rules.
