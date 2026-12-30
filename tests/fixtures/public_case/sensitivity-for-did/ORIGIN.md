# Public regression fixture: sensitivity-for-did (MIT)

This directory is a self-contained, public, MIT-licensed fixture used by
`tests/test_public_case_regression.py` as the first real regression case for
Roundweft's mechanical observation engine (v0.0.11).

## Source

- Repository: <https://github.com/SvenKlaassen/sensitivity-for-did>
- Upstream branch work copy used for extraction:
  `build/public-validation/work/sensitivity-for-did-work` (not required by the
  test; the fixture copies below make the test standalone).
- File: `results/sweep_dgp1/nuisance_r2.csv`
- Before (old) version: commit
  `44c2b49c0ed115d39c155283650d985c1f1843fa`
  (`Add the comparison with Rambachan and Roth (2023)`,
  2026-12-17T18:00:53+01:00), file at
  `44c2b49c0ed115d39c155283650d985c1f1843fa:results/sweep_dgp1/nuisance_r2.csv`
- After (new) version: commit
  `128d172011ca22eb22f27f8ba93dc725b554b535`
  (`Set negative nuisance R2 to zero per cell and rerun the sweeps`,
  2026-12-18T16:17:41+01:00), file at
  `128d172011ca22eb22f27f8ba93dc725b554b535:results/sweep_dgp1/nuisance_r2.csv`
  whose first parent is `44c2b49c0ed115d39c155283650d985c1f1843fa`.

The upstream commit touches `results/sweep_dgp1/nuisance_r2.csv` with
`46 insertions(+), 46 deletions(-)`. The two files here are the exact Git blob
contents (`git show <commit>:<path>`) of the old and new versions, LF line
endings, no other edits:

| Fixture file | Git blob bytes | SHA-256 |
| --- | ---: | --- |
| `nuisance_r2_old.csv` | 19054 | `19b8fb42bc691a6ff8622eeda8d9703505d811e2c026230eed8d153e974a188a` |
| `nuisance_r2_new.csv` | 19058 | `66eee32ddf3c80ef107e56b8b75b4ce6f8a7c6e77e63d30bba732f57066f7697` |

`LICENSE` is the upstream repository's `LICENSE` at the same work copy (MIT
License, Copyright (c) 2026 Sven Klaassen), byte-for-byte.

## What changes between the two versions

The fixture is a real result-table update. Roundweft's mechanical observation
of a commit that replaces the old file with the new one records (no semantic
labels):

- header identical (17 columns); 96 data rows before and after;
- 46 of 96 rows changed (`changed_rows_ratio` = 46/96 = 0.4791666..., 47.9%);
- changed fields: `mcfadden_mean` and `mcfadden_std` only;
- `mcfadden_mean`: all 46 changed rows increased; column mean
  0.07535624552172235 -> 0.07543847701306364;
- `mcfadden_std`: all 46 changed rows decreased; column mean
  0.019719825823539597 -> 0.019562521140286174;
- all 46 changed rows have `n_obs == 500` (48 rows at n=500 and 48 at n=5000
  are present; the 48 n=5000 rows are unchanged). No `r2_*` column string
  changed.

The upstream commit message records the intended change (quoted from the
commit body for provenance only; Roundweft does not evaluate or label it):

> - CellwiseResult.nuisance_r2: negative r2_y_dx and mcfadden become zero in
>   each cell, before averaging over repetitions
> - Four sweeps rerun: coverage CSVs byte-identical; only the McFadden
>   averages at n = 500 change (by less than 0.001)
> - Tables unchanged

The mechanical observation above matches those stated facts for this file:
only the two McFadden columns changed, only at n = 500, and the largest
absolute deltas are below 0.001 for `mcfadden_mean` (max 0.00059981) and at
most 0.00107668 for `mcfadden_std`. This is a fixture for numerical change
detection, not a scientific claim about the upstream paper.

## Reproducing the fixture

```bash
python -c "import hashlib; print(hashlib.sha256(open('tests/fixtures/public_case/sensitivity-for-did/nuisance_r2_old.csv','rb').read()).hexdigest())"
python -c "import hashlib; print(hashlib.sha256(open('tests/fixtures/public_case/sensitivity-for-did/nuisance_r2_new.csv','rb').read()).hexdigest())"
```

`tests/test_public_case_regression.py` builds a temporary Git repository with
nine commits: commit 01 adds the old CSV at
`results/sweep_dgp1/nuisance_r2.csv`, commits 02-08 add tiny research notes,
and commit 09 replaces the CSV with the new version. It then asserts the
round-09 observation numbers above and that the fixture hashes match this
file. If the local work copy is present, the optional test also checks that a
real observation of commit `128d172` on the full repository reproduces the
same numbers.

## Attribution and license

The CSV files and LICENSE come from SvenKlaassen/sensitivity-for-did, MIT
License, Copyright (c) 2026 Sven Klaassen. See `LICENSE` in this directory for
the full license text.
