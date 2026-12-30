# Incremental audits for appended rounds

An append-only incremental audit reuses an already validated audit for prior rounds
and asks the external agent to audit only the newly appended rounds. It avoids
re-reading and re-labeling the whole research history when the old evidence has not
changed.

It is intentionally narrower than "audit only what changed": v0.0.10 supports **new
rounds appended to an unchanged prior snapshot**. Changed or removed prior files still
trigger a full re-audit.

v0.0.10 adds **change-impact analysis** before the audit decision. A prior audit can
also be reused without a model call when only recognized, unmonitored
documentation/metadata or safe line-ending-only changes occurred. The decision is
recorded in `change_impact` (run metadata/report) and the full classifier result in
`runs/<id>/impact.json`.

## Change-impact decisions

`monitor` compares the current snapshot with the last *audited* snapshot (not merely
the previous run) and classifies each added/modified/removed path.

| Change | Effect |
|---|---|
| Unmapped, uncited `README*`, `CHANGELOG*`, `LICENSE*`, `CITATION*`, `CONTRIBUTING*`, editor/CI metadata, docs-only same-content rename | Ignored for audit purposes; prior audit reused with explicit disclosure and **no model call**. |
| Modified range whose bytes differ only by CRLF/CR vs LF, both files hash-verified against their manifests | Treated as safe formatting (`line_endings_only`); prior audit reused, no model call. |
| New round(s) appended, old evidence/sources/round ids unchanged (ignorable docs changes allowed) | **Incremental** delta audit of the new rounds only. |
| New/added/changed unmapped research notes, code, tables, or unknown material | Conservative **full** re-audit. |
| README/document that is a prior round source or cited evidence changed | **Full** re-audit; the round and its touched claims/threads are affected. |
| Cited evidence or old round source removed/remapped; round timeline changed; goals changed; `--force`; `--strict-impact` | **Full** re-audit. |
| Same-content rename of monitored/unmapped research material | Reported as a rename; **full** re-audit, because prior audit paths are never rewritten. |
| Prior snapshot/audit unavailable or modified non-documentation content cannot be verified | Conservative **full** re-audit. |

`--strict-impact` disables the documentation/formatting shortcut; any changed
snapshot file then requires a full audit (a clean project still reuses).

### Unmapped documentation risk signals (v0.0.11)

Ignoring a README edit is usually right for a typo. It is not right to let a
newly added sentence such as "due to sample leakage, the baseline conclusion is
withdrawn" pass without any notice. v0.0.11 therefore separates:

1. **change discovery** — the documentation file changed;
2. **impact inspection** — newly added lines are checked for a small set of
   review terms;
3. **model call** — by default still not made for unmonitored documentation;
   `--reaudit-risky-docs` changes that policy for flagged changes.

`roundweft.signals.analyze_documentation_changes` inspects *only* entries that
change-impact analysis already classified as ignored, and only recognized
documentation/metadata that was added or modified. For a modified file it diffs
against the previous audited snapshot and analyzes newly added/replaced lines,
so old text is not re-flagged. If the old snapshot is unavailable, the changed
document is scanned in full and the entry carries an uncertainty note.

Each signal has `path`, `change`, `severity` (`high` or `medium`), matched
`terms`, `matched_lines` (line number, snippet, terms), and a `note`. High
signals cover terms such as sample/data leakage, retraction/withdrawal, erratum,
fabrication, misconduct, "not reproducible", and their Chinese equivalents.
Medium signals cover terms such as error, mistake, correction, limitation, "not
robust", and their Chinese equivalents. Context exclusions keep ordinary
spelling/grammar fixes and technical phrases such as "standard error" or
"withdraw consent" out of the alert list. The vocabulary is a heuristic, not a
semantic classifier: it can miss paraphrases or meaning changed by removing a
negation, and it can over-flag a document *about* leakage. Every entry says so.

Signals are written to `monitor_info.change_impact.documentation_signals` and
`impact.json`, and are rendered in the report's evidence/monitoring attention
area (high = warning, medium = info) and in the CLI messages. They describe a
**semantic-layer gap**, not a finding that the claim is false: the message says
that the unmapped document changed, lists the terms, and states that no model
call/re-audit updated the semantic audit.

By default reuse/incremental behavior is unchanged: a clean typo fix stays
silent, and a flagged README is disclosed without a model call. With
`--reaudit-risky-docs`, a **high-severity** signal disables reuse and incremental
auditing and triggers a full audit of the envelope; the override is recorded
(`documentation_reaudit`, `decision_reason = "risky_documentation_reaudit"`).
Medium signals (including the uncertainty entry emitted when a changed document
could not be read) remain warnings and do not by themselves force a model call;
use `--strict-impact` for an unconditional policy. `--reaudit-risky-docs` cannot
be combined with `--check-only` or `--dry-run`, where no semantic audit runs.

This is deliberately not a substitute for semantic review: a changed README is
still not parsed for claims, a signal does not prove a retraction, and the
round/claim model is unchanged. It only prevents a high-impact-looking documentation
edit from being invisible.

The decision includes:

- changed/added/modified/removed paths and per-path classification/reason;
- ignored vs relevant changes (with disclosure for ignored changes);
- affected prior rounds, claims, and threads;
- reused rounds/claims vs re-audited rounds;
- whether a model call was made and the reason;
- same-content rename pairs (reported, not applied).

`monitor` prints a `Model call: yes/no - reason` line and shows `监测变化` and
`材料范围与索引` blocks in the report when available. The full classifier output is
`impact.json`, so a no-re-audit decision can be inspected rather than inferred from
silence.

### What this does **not** do

- It does not rewrite prior audit paths or labels for renamed files.
- It does not do claim-level focused re-audits when old evidence changes; that still
  requires a full envelope audit.
- It does not infer that documentation is unimportant in general. It only ignores
  recognized documentation/metadata when it is not a round source and not cited by
  the prior audit; the ignored paths are disclosed.
- It does not treat a documentation risk signal as a semantic judgment. Signals
  are review prompts; the default path still does not call the model, and the
  optional full re-audit is controlled by `--reaudit-risky-docs`.
- It does not ignore research notes, code, tables, unknown material, or absent
  content merely because they are unmapped.
- It does not replace verification: even on a reused audit, L2/L3 checks run against
  the current snapshot.

## When incremental mode is used

`monitor` chooses incremental mode only when all of these hold:

- there is a prior validated audit in the state directory;
- at least one new round was appended and the old rounds are an unchanged prefix;
- every file in the prior audited snapshot still exists with the same hash;
- no newly added file lies under a previously mapped `round_sources` path;
- the old rounds' declared `round_sources` paths are unchanged;
- the run is not `--force`.

If any condition fails, the run performs a full-envelope audit. That includes a
changed/removed old file, a new file inside an old round directory, a remapped round
source, a different protocol, or `--force`. The CLI message says either
`Incremental audit: reused N prior round(s)...` or `Full re-audit: ...` so the
behavior is visible.

New rounds may bring new files (notes, tables, scripts) anywhere in the snapshot as
long as they do not fall under an old round source. Those files are available to the
auditor and are included in verification.

## What the agent receives

The task directory is self-contained:

```text
TASK.md                 incremental delta contract and rules
request.json           mode="incremental", delta_version, ids, paths, scope
previous-audit.json    validated full audit for the prior rounds
base-audit.json        valid unlabeled draft for the NEW rounds only
delta-context.json     prior threads; prior claims with latest state and last round
snapshot-manifest.json verified snapshot manifest
incoming.json           the agent's delta response (written by the adapter)
```

The brief tells the agent to read the previous audit and delta context, audit only
the new round ids against the snapshot, never relabel an old round, and return a
strict delta object:

```json
{
  "delta_version": "0.1",
  "project_id": "my-project",
  "envelope_id": "env-1",
  "envelope_version": 1,
  "new_round_ids": ["04"],
  "threads": [],
  "claims": [],
  "rounds": [
    {
      "id": "04",
      "title": "...",
      "summary": "...",
      "primary_effect": "...",
      "effects": ["..."],
      "thread_ids": ["..."],
      "evidence_refs": [{"path": "...", "locator": "..."}]
    }
  ]
}
```

- `threads` and `claims` list only **new** definitions; existing ids may be
  referenced directly.
- A new claim must appear in `claims` and be introduced in a new-round change.
- For an existing claim, the first new-round change's `before` state must equal the
  latest recorded state in `delta-context.json`; later changes chain from its own
  `after` state.
- New rounds may have no `claim_changes` (for example maintenance or spin), as long as
  the merged record still has claims.
- `calibrations`, `blind_reviews`, `project`, `protocol`, `goals`, old rounds, and
  other full-record keys are rejected inside a delta.

## What is preserved and re-verified

The merge produces a normal full audit covering old and new rounds:

- prior rounds are copied verbatim and never relabelled;
- prior threads, claims, target-axis data, calibrations, and blind reviews are
  preserved;
- new threads/claims/rounds are appended; `envelope.round_ids` and
  `envelope.round_sources` extend to the new rounds;
- `review.status` becomes `ai_draft` when new AI-labelled rounds are appended, even
  if the earlier record was `human_reviewed`, because the new rounds have not been
  reviewed;
- the merged full record is validated by the normal schema validator;
- L2 evidence and L3 value verification run over the whole snapshot, not just the
  delta; the report and verification outputs are generated from the merged audit.

This is a reuse mechanism, not a bypass: old-round labels are kept because no old
snapshot file changed and the agent is told not to relabel them. If the new round
changes an existing claim, that is recorded in the new round's `claim_changes`.

## Failure and cost behavior

- An incremental delta that fails validation, cites paths outside the snapshot, or
  fails the runner is rejected; state and earlier reports remain unchanged. A failed
  run directory is kept for diagnosis.
- There is no automatic fallback to a second full model call. Rerun with `--force` to
  force a full audit when an incremental attempt failed or when you want a clean
  re-read.
- Incremental auditing reduces the agent's scope and output to new rounds, but the
  previous audit and context are still supplied to the agent, and L2/L3 verification
  always covers the full snapshot. Cost savings depend on the agent and project.
- The object store avoids re-copying unchanged snapshot content; see
  [`security-and-storage.md`](security-and-storage.md).

## Limits

- Only append-only new rounds with unchanged prior evidence are supported. A changed
  old file, a deleted file, or a new file under an old round source triggers a full
  audit rather than attempting an unsafe partial merge.
- New evidence might have implications for old-round interpretations that the new
  round does not record; the claim-change continuity check catches structural
  inconsistency, not unrecorded scientific implications.
- Incremental mode cannot repair an earlier audit; use a new timeline or a full audit
  with researcher review if the earlier labels were wrong.
- Agent-session and model reliability limits are unchanged: a delta is still an AI
  draft, not scientific certification.
- Documentation-risk detection is line-based and dictionary-based. It reads only
  ignored documentation paths supplied by the impact layer, up to a size cap, and
  can miss a material change expressed without the listed terms or by removing
  text. It is not a general semantic diff.
