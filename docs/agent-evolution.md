# Monitoring boundary and human involvement

Roundweft assumes that agents will handle more of the research, more of the
monitoring, and more of the independent auditing, while people remain responsible
for research claims. The working principle is **agent-assisted monitoring,
researcher-owned decisions**: routine checking should not require a person to label
every round, while the points that matter stay visible and decidable.

Roundweft **monitors and visualizes** research iterations: it reconstructs round
histories, tracks claims and evidence, shows thread evolution, monitors goal
association, identifies uncertainty and evidence changes, and separates
repeated/no-state-change activity from recorded claim movement. Basic mode reports
file, code, table, and numeric changes directly from the project and its Git
history without an agent or prior audit. Planning, next-step recommendations,
topic-continuation judgments, resource allocation, goal setting and revision, and
direction of working agents stay with the researcher.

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
headless runs. Codex has live runs on synthetic projects and on one public
MIT-licensed research repository; the others are covered by deterministic fake
CLIs or stopped at an authentication boundary. The adapter registry is
agent-agnostic: another agent CLI, a local model, or a remote service can be
supplied through its own adapter or through `--runner`. That keeps the tool
vendor-neutral; audit quality still depends on the external model.

## What stays independent of the model

Basic mode is a deliberate boundary: round inference, Git-version comparison,
result-table numeric change, repetition candidates, and the report are computed
locally with no model, API, or network call. The public round-09 regression shows
the division of labour: a model audit marked that round `unclear` because its
snapshot lacked the prior file version, while a direct comparison measured 46
changed rows and their field-level direction. Basic stays mechanical: it compares
explicitly labelled research questions, hypotheses, methods, conclusions, and
evidence citations and keeps them separate from agent judgments. Arbitrary claim
extraction, effect labels, research progress, and scientific truth remain semantic
work for the auditor and reviewer.

An independent monitor must distinguish a real change from a change of ordering,
storage, or presentation. Basic aligns table rows by a declared or inferred key,
compares exact-row multisets when no key exists, and reports order-only or
unalignable tables rather than counting positional shifts as numeric change. It
records a local baseline per successful run and a separate current Git working
state, so measuring "what changed since last time" works without committing every
research step or using Git at all. These are reliability properties of the
mechanical layer.

## Where people still intervene

Human involvement should be targeted rather than pervasive:

| Point | Why a person is still needed | Current surface |
|---|---|---|
| Scope and goals | A person decides what counts as a research question, round boundary, protocol, goal, and success condition. Roundweft records and displays goals. | `--rounds-file`, protocol files, envelope settings, `--goals-file`; optional `thread.goal_ids` mapping is reported for researcher review. |
| Agent and data policy | The researcher chooses the auditor, budget, and whether a snapshot may leave the machine. | `--agent` / `--runner`, `roundweft agents`, per-adapter authentication and limits, local model choice. |
| Evidence and verification exceptions | A failed assertion, changed file, or coarse locator needs a decision about what to trust. | The report's verification panel and evidence/monitoring "需要关注" list; `monitor --check-only` and `render --project-root`. |
| Claim judgment and uncertainty | "Insufficient", "contested", or "mixed" evidence is a reason to review a claim, not a verdict. | Claim timelines, claim states, mismatch warnings, convergence/direction observations, optional human blind labels and adjudication. |
| Scientific accountability | No local tool can establish that a scientific claim is true. Peer review, replication, and later outcomes remain external. | L4 is explicitly outside the automated checks. |
| Cost and privacy | Agent use has real consequences for data and budgets. | Material-scope preflight and traceable index-only layer, default credential excludes, content-addressed snapshot reuse, change-impact reuse, append-only delta audits, storage retention/GC/verify, explicit external-runner invocation, no hidden model calls. |
| Documentation review terms | A README/CHANGELOG is not a round source or cited evidence, but it can still announce a retraction or data problem. A keyword signal is a prompt to inspect. | Unmapped-documentation risk warnings in the report/CLI; `--reaudit-risky-docs` for a full semantic audit on high-severity signals; `--strict-impact` for unconditional re-audit. |

The review is **interruptible**: an unattended monitor run produces a report and
lines up verification failures, claim uncertainty, and evidence drift, and a person
can inspect, adjudicate, or request a new audit later. The report surfaces those
evidence and monitoring exceptions in seconds rather than requiring all round
details. Observations are presented as evidence, not instructions; the report does
not recommend next steps or prioritize research directions.

## Design rules

- People should not have to label every round merely to claim validation.
- An agent should not certify its own audit, and several agents should not be
  averaged into a "consensus truth".
- Earlier labels and reports stay intact when the model or evidence changes; updates
  append or work on a new path.
- Automated L2/L3 checks, agreement, and control experiments stay separate from
  scientific-validity acceptance.
- A first report should not require a workflow rewrite or a vendor-specific agent.
- The first mechanical report stays usable without a model, API subscription, or
  prior audit.
- Monitoring stays separate from planning: no "next research step" recommendations,
  resource allocation, goal rewriting, or judgments that a topic should be stopped.
  Branch growth and no-state-change rounds are observations, not automatic
  inefficiency or stagnation verdicts.
