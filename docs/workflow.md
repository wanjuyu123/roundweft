# Manual workflow: from draft to report

`roundweft monitor` automates the steps below. Use the individual commands when
you want control over each stage, want to write the brief yourself, or import a
record from another pipeline. The path is:

1. declare the envelope and round sources (`init`);
2. freeze the project into a snapshot (`pack`);
3. write a handoff packet (`brief`) or run an external auditor (`run-audit`);
4. import a manually produced record (`import-audit`);
5. optionally record researcher review (`calibration`, `calibrate`,
   `calibration --blind`, `blind-review`);
6. verify cited files and declared numbers (`evidence`, `values`);
7. render the report (`render`).

The runner handoff contract and environment variables are in
[`auditor-runners.md`](auditor-runners.md); locator grammar is in
[`evidence-locators.md`](evidence-locators.md); record fields and validation are
in [`record-model.md`](record-model.md).

## 1. Declare the envelope and rounds

The researcher declares the audit envelope and, ideally, which artifacts belong
to each round. Source paths are relative to the research root. Create
`rounds.json`:

```json
[
  {"id": "01", "paths": ["notes/round-01.md"], "note": "Opening notes."},
  {"id": "02", "paths": ["results.csv", "figures/figure-2.csv"]}
]
```

```bash
python -m roundweft init audit/work --project-id my-project --title "My project" --rounds-file rounds.json --envelope-id env-1
```

`init` derives `round_ids` from the file and stores the hints under
`envelope.round_sources`. Without hints, use `--round-id 01 --round-id 02` and
the auditor reconstructs the boundaries. Goals are optional and must be declared
before import with `--goals-file goals.json` (a JSON list using the record's goal
fields); auditor output must keep those goals unchanged. A thread in an audited
record may carry `goal_ids`, a non-empty list of declared goal ids that records a
monitoring association. Omitting the mapping is normal; Roundweft does not infer
goal relevance semantically.

## 2. Freeze a snapshot

The output must be outside the project root and either absent or empty:

```bash
python -m roundweft pack ./research --out audit/snapshot-01 --case-id my-project-01
```

The snapshot directory contains `pack.json` plus `files/`. The manifest records
relative paths, sizes, and SHA-256 hashes; it never stores the absolute source
path. By default `.git/**`, tool caches, virtual environments, and credential-like
files (`.env`, private keys, `.ssh/**`, auth/token files, cloud configuration,
and similar) are excluded. `pack` defaults to the `auto` material profile: small
projects are copied fully; large projects select notes, code, result tables, and
small figures within limits and record the remaining files as an index-only layer
in `material_scope.indexed_files`. Use `--scope-profile full` to copy all
non-excluded files, or `--scope-profile research` with
`--scope-budget-mb`/`--scope-max-file-mb` to bound the copy explicitly. Inspect
the printed scope or use `--include`/`--exclude`; the full rules are in
[`material-scope.md`](material-scope.md) and
[`security-and-storage.md`](security-and-storage.md). An auditor needs copied
contents, so do not use `--manifest-only` for a real audit.

## 3. Write a handoff or run an auditor

Build a handoff packet for a person or an agent:

```bash
python -m roundweft brief audit/work/audit.json --snapshot audit/snapshot-01 --out audit/brief-01
```

The packet contains `TASK.md`, `request.json`, the base draft, and the snapshot
manifest. It names the snapshot root and output path, and it checks that every
declared round-source hint exists in the snapshot. Roundweft does not send the
packet anywhere; you decide who or what reads it.

Or run an external auditor command directly. The command receives the handoff in a
working directory, with `{task}`, `{request}`, `{base}`, `{manifest}`,
`{snapshot}`, `{output}`, and `{workdir}` placeholders and `ROUNDWEFT_*`
environment variables:

```bash
python -m roundweft run-audit audit/work/audit.json --snapshot audit/snapshot-01 --out audit/merged.json --runner your-auditor --task {task} --output {output}
```

`--runner` must be the last option. The external auditor must be able to read the
handoff files and write one valid audit record to the output path. Roundweft
verifies the snapshot before and after the run, so a runner that changes the
snapshot is rejected. The imported result is forced to `review.status: ai_draft`;
automatic runner output containing `human_reviewed` or calibration entries is
rejected. Built-in adapters (`--agent codex`, and the others listed by
`roundweft agents`) implement this contract; see
[`agent-adapters.md`](agent-adapters.md) and
[`auditor-runners.md`](auditor-runners.md).

For a manually produced record, use `import-audit`:

```bash
python -m roundweft import-audit audit/incoming.json --base audit/work/audit.json --out audit/merged.json
```

Both import paths refuse a base that already contains audited rounds. To revise
an audit, keep the old record and start a new draft revision; existing labels are
not silently overwritten. The incoming record must use the same project id,
envelope id and version, round ids, goals, and resolved protocol.

## 4. Record optional researcher review

Export, fill, and apply the researcher calibration:

```bash
python -m roundweft calibration audit/merged.json --out audit/calibration.tsv
# Fill human_decision and, for revisions, the corrected_* columns.
python -m roundweft calibrate audit/merged.json audit/calibration.tsv --out audit/calibrated.json --reviewer "Your Name"
```

The TSV accepts `confirm` / `revise` / `uncertain` (also `agree` / `disagree`, and
common Chinese equivalents). `revise` requires `human_note`,
`corrected_primary_effect`, and `corrected_effects`; optional corrections are
`corrected_summary` and `corrected_thread_ids`. `uncertain` also requires a note.
The calibrated JSON keeps the original rounds and appends decisions under
`calibrations`; the report applies the latest revision. `review.status` is set to
`human_reviewed` only when every round's latest decision is `confirm` or `revise`;
otherwise it is `ai_draft`.

For a blind first pass, export the sheet with `--blind`:

```bash
python -m roundweft calibration audit/merged.json --out audit/blind.tsv --blind
# Fill human_primary_effect, human_effects, human_thread_ids, and human_note
# independently, without looking at the AI labels.
python -m roundweft blind-review audit/merged.json audit/blind.tsv \
  --out audit/blind-reviewed.json --reviewer "Your Name"
```

The blind sheet contains `round_id`, the researcher-declared `round_sources` (or
`not declared`), the shared `available_threads` and `available_effects`
vocabularies, and four blank human columns: `human_primary_effect`,
`human_effects`, `human_thread_ids`, and `human_note`. It omits the round's title
field, AI summary, AI effect labels, and AI-selected evidence references. The
vocabularies are audit-wide definitions, not per-round AI answers; they let the
reviewer label the round in the same terms without seeing the AI's assignment.
Two workflow limits: thread names can overlap wording in a round title, and a
blind reviewer cannot yet add a new thread definition.

`blind-review` records the independent labels in `blind_reviews` and compares
them automatically with the frozen AI draft. It keeps `review.status` as
`ai_draft`; blind agreement is evidence about the instrument, not final
calibration. The report adds a blind-review section with coverage, exact-match
rates, Jaccard overlaps, and every AI/human pair; disagreements are not averaged
away. Use the normal `calibration` and `calibrate` sheet afterwards for
adjudication. Blind labeling must be recorded before any calibration decisions:
`calibration --blind` refuses an already-adjudicated record, and `blind-review`
rejects one. Human blind labeling is optional and uncollected by default.

The current calibration TSV covers round labels. Claim states can be edited in
the JSON and are independently auditable, but the report marks claim states as
requiring separate review.

## 5. Verify evidence and build the report

```bash
python -m roundweft evidence audit/calibrated.json --project-root ./research --out audit/evidence.json
python -m roundweft render audit/calibrated.json --out audit/report.html
```

`evidence` checks every cited file and every locator. Locators that name a
CSV/TSV field value, row range, column set, code/text line range, or XLSX
sheet/cell can be verified mechanically; `whole file` is reported explicitly as
`whole_file` rather than silently counted as verified. Add `--strict-locators` to
fail the command unless every reference is verified. The manifest also lists
per-clause details and aggregate counts. Claim-level evidence references in
`claim_changes` are checked alongside round-level references. See
[`evidence-locators.md`](evidence-locators.md) for the locator grammar, status
meanings, and L2 limits.

Declared numeric assertions are checked separately with `values` (see
[`automation-validation.md`](automation-validation.md)):

```bash
python -m roundweft values audit/calibrated.json --project-root ./research --out audit/values.json
```

`render` writes one self-contained report. With `--project-root`, it runs L2/L3
verification and embeds the state, coverage, and failures; without it, the report
states that evidence verification was not run.

## Overwrite and project-safety rules

Roundweft reads the research project without modifying it. The snapshot is
verified before and after an external run, and a changed snapshot is not imported.
`init`, `pack`, `brief`, `run-audit`, `import-audit`, and `calibrate` refuse to
overwrite their inputs or a non-empty or existing output path. Use a new path to
preserve the earlier record.

## Limits

- This manual path needs valid audit records and an auditor you supply; Roundweft
  bundles no model or reference auditor.
- Calibration covers round labels; claim-level human calibration is outside the
  current TSV workflow.
- Verification covers L2 locator existence and declared L3 numeric relations;
  free-form prose and formula evaluation are outside it. See
  [`automation-validation.md`](automation-validation.md) and
  [`evidence-locators.md`](evidence-locators.md).
