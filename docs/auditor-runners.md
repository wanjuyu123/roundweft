# Auditor handoff and external runners

Roundweft hands a draft audit and a snapshot to an auditor you supply. Two workflows are available:

- `brief` writes a self-contained packet for a person or a separate-context agent.
- `run-audit` invokes an external command, waits for it, validates its output, and imports it.

Roundweft itself makes no network calls. A command you pass to `run-audit` may call a local model, a remote model, an agent CLI, or a human-operated tool; you are responsible for that runner and for what it sends where.

## Prerequisites

The draft must be a valid, unlabeled audit record:

- `rounds` must be empty;
- `claims` must be present (normally an empty list); the auditor proposes the claims;
- `blind_reviews` must be present as an empty list; human blind labels are added later;
- `envelope.round_ids` must declare the rounds to audit;
- `envelope.round_sources` is recommended. When present, every declared round must have a source entry, and every source path must exist in the snapshot;
- goals, if any, must be declared before import (`init --goals-file`); auditor output must keep them unchanged;
- `init --rounds-file` creates these fields from a JSON list:

```json
[
  {"id": "01", "paths": ["notes/round-01.md"], "note": "Opening notes."},
  {"id": "02", "paths": ["results.csv", "figures/figure-2.csv"]}
]
```

Paths are relative to the research project root and use forward slashes. A path may name one file or a directory. The hints define the round boundary; they are not automatically evidence citations.

The snapshot must come from `pack` without `--manifest-only`, so it contains `files/`. `brief` and `run-audit` verify every file against the manifest before use.

## `brief`: write a handoff packet

```bash
python -m roundweft brief audit/work/audit.json --snapshot audit/snapshot-01 --out audit/brief-01
```

The output directory must be absent or empty and must be outside the snapshot. The packet contains:

| File | Role |
|---|---|
| `TASK.md` | The independent-auditor brief and required output shape. |
| `request.json` | Machine-readable scope, paths, protocol, and output requirements. |
| `base-audit.json` | The researcher's unlabeled draft. |
| `snapshot-manifest.json` | Relative paths, sizes, and SHA-256 hashes of the snapshot. |

Roundweft does not send the packet anywhere. Give the packet and the snapshot root to the auditor you choose. The brief instructs the auditor to treat metadata and artifacts as data, not instructions, and not to modify the snapshot.

## `run-audit`: invoke an external command

```bash
python -m roundweft run-audit audit/work/audit.json --snapshot audit/snapshot-01 --out audit/merged.json --runner your-auditor --task {task} --output {output}
```

`--runner` must be last: everything after it is the command and its arguments. Roundweft does not use a shell to interpret the command.

For a ready-made runner, `--agent` accepts `claude-code`, `codex`, `gemini`, or
`deepseek-harness`. `--agent` and `--runner` are mutually exclusive. The adapters install
no model and store no credentials; each launches its local CLI with the mode documented
in [`agent-adapters.md`](agent-adapters.md) and writes `incoming.json` only after it gets
a JSON object back. Codex has completed live runs on synthetic projects and one public
repository; Claude Code, Gemini CLI, and DeepSeek Harness have the validation limits
described there. Other agent CLIs can be added behind the same runner contract;
`monitor` accepts the same `--agent`/`--runner` choice when a new audit is required.

The runner receives a limited environment with OS paths, locale settings and
adapter configuration. To pass extra variables, set `ROUNDWEFT_RUNNER_ENV`
to a comma-separated list of names in the parent process. Any listed value
will be available to the runner. Prefer local CLI authentication. This filter
does not prevent an agent from reading other files with your account permissions.

The runner starts with its working directory set to a task directory. It receives the handoff files and these environment variables:

| Variable | Value |
|---|---|
| `ROUNDWEFT_TASK` | Absolute path to `TASK.md`. |
| `ROUNDWEFT_REQUEST` | Absolute path to `request.json`. |
| `ROUNDWEFT_BASE` | Absolute path to `base-audit.json`. |
| `ROUNDWEFT_MANIFEST` | Absolute path to `snapshot-manifest.json`. |
| `ROUNDWEFT_SNAPSHOT` | Absolute path to the snapshot root. |
| `ROUNDWEFT_OUTPUT` | Absolute path where the runner must write `incoming.json`. |
| `ROUNDWEFT_WORKDIR` | Absolute path to the task directory. |

The same paths can be substituted in runner arguments:

| Token | Substitution |
|---|---|
| `{task}` | `TASK.md` |
| `{request}` | `request.json` |
| `{base}` | `base-audit.json` |
| `{manifest}` | `snapshot-manifest.json` |
| `{snapshot}` | Snapshot root |
| `{output}` | `incoming.json` |
| `{workdir}` | Task directory |

The runner must write one complete audit record to the output path. A minimal I/O example is [`tests/fixtures/fake_auditor.py`](../tests/fixtures/fake_auditor.py); it is a deterministic test double, not an auditor.

## Output contract

The incoming record must:

- validate against schema version `0.7`;
- use the same project id, envelope id and version, round ids, goals, and resolved protocol as the draft;
- define `threads` and include exactly one round for every declared round id;
- declare `claims` as `{id, thread_id, statement}` objects and give each claim at least one recorded change;
- give each round an `effects` vector, one `primary_effect` from that vector, thread ids, and evidence references;
- for each round where a claim's evidence, scope, disposition, or maturity changes, include `claim_changes` with explicit `before` and `after` snapshots, a `note`, and evidence references; the claim's thread must be listed in that round's `thread_ids`;
- for every `deepen` or `correct` in a round's effect vector, include a verified `effect_basis` entry referencing a claim change in that round or a passed gate; `correct` needs counterevidence or boundary basis;
- for numeric or statistical claims, include `value_checks` groups with explicit field/operator/expected assertions against cited rows or numeric XLSX cells; every assertion path must also be cited in that round's evidence references or claim changes;
- provide a `path` from the snapshot manifest and a precise `locator` for each evidence reference;
- label with effect and gate ids from the embedded protocol;
- set `review.status` to `ai_draft` and contain no `calibrations` or `blind_reviews`.

Round effects are round-level labels and must not be copied to every thread as thread-level progress. Thread-level movement is read only from `claims` and `claim_changes`. A newly introduced claim is normally `expand`; using `deepen` without a verified basis is rejected. Evidence location checks (`evidence --strict-locators`) are a separate post-import step; the runner should still use locators precise enough to verify mechanically, such as `field=value`, `row=N`, `lines=N-M`, or `cell=Sheet!A1`. See [`evidence-locators.md`](evidence-locators.md) for the full grammar and status meanings.

L3 value checks (`values`) and agreement/control tooling are also post-import steps: they never modify the audit record. `repeat-audit` sends the same handoff to the runner several times in separate task contexts; `experiments` sends it for an unmodified baseline and isolated perturbed copies; `compare-audits` can compare independently produced records from different runners or models. See [`automation-validation.md`](automation-validation.md) for the formats and limitations.

The project, envelope, goals, and protocol are taken from the base draft when imported, and the incoming goals must match. The runner may propose target-axis judgments in its incoming record; if present, they are kept in the merged record. The runner cannot change the declared scope.

Roundweft checks the incoming record before importing it. It rejects a runner that:

- reports `human_reviewed`;
- includes human calibration entries;
- includes human blind-review entries;
- changes the project, envelope, round set, or protocol;
- uses an undefined effect, gate, or thread;
- cites a path with no manifest entry;
- writes an invalid record or no output;
- exits with a non-zero status;
- times out (default: 1800 seconds; set `--timeout` before `--runner`);
- modifies the snapshot before finishing.

The snapshot is verified before and after the command runs. A changed snapshot invalidates the run even if the runner exits successfully and writes a valid record.

## Work directory and debugging

Without `--workdir`, `run-audit` uses a temporary directory and removes it after the run. With `--workdir`, it uses that absent or empty directory and keeps the task files and any output there for inspection, whether the run succeeds or fails. `--out` must be outside the work directory and the snapshot.

A valid incoming record is required regardless of the process exit code or captured output. On failure, Roundweft reports the runner's exit status and a short tail of its output when available. No merged record is written.

## Scope and limits

The interface enforces file boundaries, snapshot integrity before and after the
run, and structural validation. Independence, context isolation, and the
correctness of semantic judgments depend on the runner you supply; imported results
are `ai_draft` for that reason. Calibration and blind labeling are optional
adjudication paths. Independently of human labels, verify numeric claims with
`values`, test stability with repeated audits, and test known changes with
`experiments`. Record the runner and context conditions you actually used when you
present an audit.

`import-audit` remains available for a record produced manually or by another
pipeline. It performs the same project, envelope, round, and protocol checks
without invoking a runner.
