# Research-evolution monitoring

Roundweft's monitoring scope is deliberately descriptive: it reconstructs what
was recorded across research iterations and shows how claims, evidence, threads,
and goals changed. It is not a recommender, an aim-setting system, or a judge of
whether a topic is worth continuing. The report's evolution view is built from
recorded `claim_changes`, round primary labels, and optional explicit
`threads[].goal_ids`; it does not infer semantic relevance or quality.

## What the evolution view contains

### Longitudinal claim timelines

For every declared claim, the report lists its recorded changes over rounds:

- claim id and statement, thread, and whether the record declares it;
- each recorded change (`introduced`, `strengthened`, `weakened`, `narrowed`,
  `unchanged`, `withdrawn`) with its round, note, and before/after evidence,
  scope, disposition, and maturity states;
- first/last change round, change count, latest recorded state, and a
  `dormant_rounds` count since the last recorded change;
- whether the claim changed in the recent 5-round window.

Silence (no recorded change) is not evidence of no progress. A claim can be
active in discussion or replication without a recorded state change.

### Lateral thread evolution

Per thread, the report shows its first and last active/involved round, rounds
with recorded claim changes, current claims and latest recorded evidence
states, and dormant rounds since the last change. It also computes **same-round
co-occurrence** between threads: two threads are linked only when they appeared
in the same round.

Co-occurrence is not dependency, descent, parent-child structure, or causality.
The record has no parent-thread field, so Roundweft does not draw one. New
threads and branch growth are normal exploration activity, not automatically
drift or inefficiency.

### Goal association

A researcher can declare goals through `monitor --goals-file` (or `init
--goals-file`). A thread in an audited record may carry optional `goal_ids`:
a non-empty list of declared goal ids that the auditor records as a monitoring
association. The report then shows:

- each declared goal, mapped threads, and whether it is existing/pending;
- threaded activity split into direct (mapped to an existing ultimate goal),
  stage/other-goal, unmapped claim changes, and rounds with no claim changes;
- a recent-window summary and per-round series.

The mapping is recorded in the AI draft and must be reviewed by the researcher;
it is not a researcher-certified fact. If no mapping is recorded, the report
says so explicitly and does not infer associations from thread names, claim
text, or round themes. Goal association does not evaluate goals, infer drift,
or recommend changing them. Roundweft records goals as researcher-owned; the
auditor must preserve them unchanged, and a changed goals file triggers a full
re-audit.

### Convergence and divergence

From recorded states, not from a quality score:

- `introduced`: claim changes with `change = introduced`;
- `supported_transition`: a recorded change whose `after.evidence` is
  `supported` while `before.evidence` was not (an introduction directly at
  `supported` also counts);
- `unresolved`: claims whose latest recorded evidence state is not `supported`;
  claims without a state record are counted separately. This does not mean the
  claim is false;
- `reopened`: a claim that previously reached `supported` and later had a
  `weakened`/`narrowed` change or evidence fell below `supported`;
- active vs dormant threads/claims by whether the recent 5-round window records
  activity or change.

The report shows absolute counts and a per-round series. Convergence and
divergence are process characteristics, not automatically good or bad.

### No-state-change and repetition candidates

The report identifies candidates where recorded claim state did not change:

- rounds whose primary label is `maintain`, `spin`, or `unclear` and which have
  no recorded claim change;
- `unchanged` claim entries;
- runs/rounds with no recorded claim-state change;
- rounds with repeated unchanged claims, when present.

These are explicitly **candidates**, not a stagnation verdict. Reasonable
explanations include replication, robustness checks, negative or non-significant
results, documentation/code cleanup, a changed evidence threshold, a claim not
yet testable, or exploration of a new branch. Roundweft does not infer stagnation
from missing new files, duration, repeated conclusions, or lack of significance.
The report lists these alternative explanations and the non-judgment note next
to the candidates.

## Homepage and detailed section

The homepage includes a compact **研究演化摘要 / Evolution summary** with current
claim-state counts, recent changes, thread activity/co-occurrence, goal-mapping
availability, and a summary of attention status. The full **研究演化 /
Research evolution** section appears after claims and before blind review, with
drilldowns for claim timelines and evolution tables.

The separate **需要关注 / Needs attention** panel is limited to evidence
conflicts, re-audit/evidence drift, claim uncertainty, verification coverage
gaps, and monitoring/scope uncertainty. Direction and evolution clues are
monitoring observations, not research advice or priorities.

## Data and limitations

- The view is deterministic and extractive; v0.0.12 does not use an LLM to write
  it. It inherits gaps in the audit record: an unrecorded change is invisible.
- Claim timelines reflect the states recorded in `claim_changes`, not independent
  verification of the underlying prose. L2/L3 verification remains separate.
- Thread co-occurrence, dormancy, and convergence counts have not been validated
  against researcher judgments or longitudinal outcome data.
- Goal association requires explicit recorded `thread.goal_ids`; it is optional
  and has no semantic fallback.
- The review's "duplicate activity / stagnation" validation is addressed by
  disclosing candidates and alternatives, not by claiming a reliable stagnation
  classifier. That remains an evaluation task.
