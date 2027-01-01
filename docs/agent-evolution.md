# Monitoring boundary and human involvement

Roundweft assumes that agents will do more of the research, more of the monitoring, and
more of the independent auditing. It does not assume that people disappear from
responsibility for research claims. The working principle is **agent-assisted
monitoring, researcher-owned decisions**: routine checking should not require a person
to label every round, but a person must be able to see and decide the points that matter.

This is a design principle, not a claim that Roundweft is autonomous or that agent
judgments are correct.

The product boundary is narrower than an "AI research manager". Roundweft **monitors and
visualizes** research iterations: it reconstructs round histories, tracks claims and
evidence, shows thread evolution, monitors goal association, identifies uncertainty and
evidence changes, and separates repeated/no-state-change activity from actual recorded
claim movement. Since v0.0.11, a **model-free Basic mode** also reports objective
file, code, table and numeric changes directly from the project and its Git history,
without requiring an agent or a previous audit. It does **not** plan work, recommend next research steps, judge whether
a topic should continue, allocate resources, set or revise goals, or direct working
agents. The researcher retains full decision authority.

## What is moving to agents

- Running a separate-context auditor against a snapshot expected to be read-only and
  verified before and after the run.
- Repeating or comparing audits and reporting disagreement without majority voting.
- Running declared known-change controls on isolated copies.
- Re-hashing files, checking locator existence, and evaluating explicit numeric
  assertions.
- Detecting new rounds or changed files, preserving the previous audit's records,
  and preparing the next monitoring report.

Built-in adapters cover Claude Code, Codex, Gemini CLI, and DeepSeek Harness
headless runs. Codex has been exercised live on synthetic projects and on a public
MIT-licensed research repository; the others are currently covered by deterministic
fake CLIs or stopped at an authentication boundary. The adapter registry is
intentionally agent-agnostic: another agent CLI, a local model, or a remote service
can be supplied through its own adapter or through `--runner`. No adapter makes the
tool depend on one vendor, and no adapter makes the audit true.

## What stays independent of the model

Basic mode is a deliberate boundary: round inference, Git-version comparison,
result-table numeric change, repetition candidates, and the report are computed
locally with no model, API, or network call. The public round-09 regression shows
the intended division of labour: the model audit could not determine what changed,
while a direct comparison measured 46 changed rows and their field-level direction.
That does not make Basic a semantic judge. Basic compares explicitly labelled
research questions, hypotheses, methods, conclusions, and evidence citations and
keeps them separate from agent judgments; arbitrary claim extraction, effect
labels, research progress, and scientific truth still require semantic work, and
Roundweft does not certify them or average them across multiple models.

An independent monitor must first distinguish a real change from a change of
ordering, storage, or presentation. Basic therefore aligns table rows by a
declared or inferred key, compares exact-row multisets when no key exists, and
reports order-only or unalignable tables as such instead of counting positional
shifts as numeric change. It also records a local baseline per successful run and
a separate current Git working state, so "what changed since last time" does not
depend on a user committing every research step or using Git at all. These are
reliability properties of the mechanical layer, not semantic judgments.

## Where people still intervene

Human involvement should be targeted rather than pervasive:

| Point | Why a person is still needed | Current surface |
|---|---|---|
| Scope and goals | A person decides what counts as a research question, round boundary, protocol, goal, and success condition. Roundweft records and displays goals; it does not set or revise them. | `--rounds-file`, protocol files, envelope settings, `--goals-file`; optional `thread.goal_ids` mapping is reported for researcher review. |
| Agent and data policy | The researcher chooses the auditor, budget, and whether a snapshot may leave the machine. | `--agent` / `--runner`, `roundweft agents`, per-adapter authentication and limits, local model choice. |
| Evidence and verification exceptions | A failed assertion, changed file, or coarse locator needs a decision about what to trust. | The report's verification panel and evidence/monitoring "需要关注" list; `monitor --check-only` and `render --project-root`. |
| Claim judgment and uncertainty | "Insufficient", "contested", or "mixed" evidence is a reason to review a claim, not a verdict. | Claim timelines, claim states, mismatch warnings, convergence/direction observations, optional human blind labels and adjudication. |
| Scientific accountability | No local tool can establish that a scientific claim is true. Peer review, replication, and later outcomes remain external. | L4 is explicitly outside the automated checks. |
| Cost and privacy | Agent use has real consequences for data and budgets. | Material-scope preflight and traceable index-only layer, default credential excludes, content-addressed snapshot reuse, change-impact reuse, append-only delta audits, storage retention/GC/verify, explicit external-runner invocation, no hidden model calls. |
| Documentation review terms | A README/CHANGELOG is not a round source or cited evidence, but it can still announce a retraction or data problem. A keyword signal is a prompt to inspect, not a semantic verdict. | Unmapped-documentation risk warnings in the report/CLI; `--reaudit-risky-docs` for a full semantic audit on high-severity signals; `--strict-impact` for unconditional re-audit. |

The review is meant to be **interruptible**: an unattended monitor run can produce a
report and line up verification failures, claim uncertainty, and evidence drift, while
a person can inspect, adjudicate, or request a new audit later. The report should make
those evidence/monitoring exceptions visible in seconds, not require reading all round
details. Monitoring observations are not instructions; the report deliberately avoids
recommending next steps or prioritizing research directions.

## What not to build

- Do not make a person label every round merely to claim validation.
- Do not let an agent certify its own audit, or average several agents into a
  "consensus truth".
- Do not automatically overwrite labels or silently drop an earlier report when the
  model or evidence changes.
- Do not present automated L2/L3 checks, agreement, or control experiments as
  scientific-validity acceptance.
- Do not require a full workflow rewrite or a vendor-specific agent to get a first
  report.
- Do not make the first mechanical report depend on a model, API subscription, or
  prior audit; keep Basic's objective facts usable without them.
- Do not turn monitoring into planning or decision support: no "next research step"
  recommendations, resource allocation, goal rewriting, or judgments that a topic
  should be stopped. Branch growth and no-state-change rounds are observations, not
  automatic inefficiency or stagnation verdicts.
