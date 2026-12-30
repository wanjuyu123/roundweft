# Agent adapters: Claude Code, Codex, Gemini CLI, and DeepSeek Harness

Roundweft does not bundle a model or an automatic auditor. Its built-in agent
adapters are external runners for `run-audit` and `monitor`: each asks a
separate-context agent CLI to draft the incoming audit JSON, and Roundweft then
validates, imports, and reports that record. The agent runs through its own CLI
and provider; Roundweft itself makes no network calls.

The interface is the same one described in [`auditor-runners.md`](auditor-runners.md).
An adapter is a convenience over `--runner`, not a different trust model.

| Registry name | CLI | Mode used by the adapter | Live status |
|---|---|---|---|
| `claude-code` | Claude Code | non-interactive, restricted to `Read,Glob,Grep` | Fake-tested; prior wrapper-level smoke failed auth. No successful live audit in this environment. |
| `codex` | OpenAI Codex CLI | `codex exec`, read-only sandbox with approval auto-review | Live-validated on synthetic projects (run-audit, monitor, reuse, incremental append) and one public MIT-licensed empirical research repository (12-round audit + no-change reuse). |
| `gemini` | Google Gemini CLI | `--approval-mode plan`, JSON output | Fake-tested only; no live call. |
| `deepseek-harness` | DeepSeek Harness `dsh` | `--profile headless`, read-only permission, approvals never | Fake-tested only; no live call; credentials absent. |

## Validation status

Read this before relying on any adapter:

- **Claude Code**: the flag set was checked against Claude Code 2.1.337 help and
  its option table. A prior live smoke reached the CLI but failed with
  `oauth_not_allowed_for_organization`; no successful live Claude audit was
  completed. The full flag combination has not been live-validated.
- **Codex**: live probing established that `--sandbox read-only`
  alone made read commands fail with `approval request failed`, that
  `--config approval_policy="never"` blocks read commands, and that adding
  `--approvals-reviewer auto-review` makes read-only commands work. A live probe
  with that shape read `TASK.md` and snapshot files and returned a nearly valid
  full audit (the only error was a thread object using `title` instead of
  `name`; the handoff brief now states the required shapes). After that fix, the
  adapter completed live runs on synthetic projects: a two-round direct
  `run-audit`, a three-round `monitor` run with verified evidence and L3 values, a
  no-change rerun that reused the saved Codex audit without a model call, and an
  append-only incremental monitor run. It also completed a first audit on a public
  MIT-licensed empirical replication repository: 12 rounds inferred from Git
  history, 4 claims, 44,255 tokens, ~170 seconds, and 3 L3 groups/13 assertions
  verified; the 27 L2 locators were 16 verified, 8 failed, 3 unparsed, so
  verification correctly reported failure. The no-change rerun made zero model
  calls and reused a canonical-identical audit. The adapter is also covered by
  fake tests.
- **Gemini CLI**: help, bundled plan/read-only policies, and headless docs were
  inspected locally (0.74.1). No live model call was made. Plan mode's
  read-only behavior and the residual loading of user settings are unverified
  live.
- **DeepSeek Harness**: headless help, composed profile, and `fs-sandbox` docs
  were inspected locally. No live model call was made; the environment lacks
  headless credentials. Fake-tested only.

Only Codex has a successful live path in this environment, on synthetic projects and
one public MIT-licensed project. Do not treat any adapter as live-validated unless
the run was actually performed.

## Prerequisites and authentication

1. **Claude Code**: install Claude Code, then sign in with `claude auth login` or
   configure an API key/provider. Check with `claude auth status`. The adapter
   uses Claude Code's normal authentication; it does not store credentials.
2. **Codex CLI**: install `@openai/codex` or the standalone Codex CLI and sign
   in (`codex login`, or ChatGPT sign-in, or configure an API key). The adapter
   passes `--ignore-user-config`, so a model/provider that is only defined in
   `$CODEX_HOME/config.toml` will not be loaded. Authentication still uses
   `CODEX_HOME`; select a model with `ROUNDWEFT_CODEX_MODEL` if needed.
3. **Gemini CLI**: install `@google/gemini-cli`. Headless mode recommends a
   Gemini API key (`GEMINI_API_KEY`) or Vertex AI credentials; interactive
   Google sign-in may also work when configured. The adapter uses Gemini CLI's
   normal authentication.
4. **DeepSeek Harness**: install the desktop/runtime build with the headless
   profile. Headless needs `DEEPSEEK_API_KEY` or stored DeepSeek Harness account
   credentials. On desktop installs `dsh` is usually not on `PATH`; set
   `ROUNDWEFT_DSH_BIN`, `ROUNDWEFT_DSH_COMMAND`, or `DSH_INSTALL_DIR`.

`python -m roundweft agents` lists registered adapters and whether a command
was resolved:

```text
claude-code: Claude Code (available)
  ...
codex: Codex CLI (available)
  ...
deepseek-harness: DeepSeek Harness (headless) (available)
  ...
gemini: Gemini CLI (available)
  ...
```

`available` means only that a command was found. It does not check login, API
credentials, organization policy, model access, or whether the CLI's flags still
match this adapter. If a CLI is not found, the listing prints an install hint.

## Usage

Run these from the Roundweft repository, or replace `python -m roundweft` with
an installed `roundweft` entry point.

### `run-audit`

```bash
python -m roundweft run-audit audit/work/audit.json \
  --snapshot audit/snapshot-01 \
  --out audit/merged.json \
  --workdir audit/task-01 \
  --timeout 1800 \
  --agent codex
```

Use `--agent claude-code`, `--agent codex`, `--agent gemini`, or
`--agent deepseek-harness`. `--agent` is mutually exclusive with `--runner`.
`--out` must be outside the snapshot and task workdir and must not already
exist. The default timeout is 1800 seconds; set it before `--agent`. With
`--workdir`, the packet and any output are kept for inspection.

### `monitor`

```bash
python -m roundweft monitor ./my-research --agent codex
```

Pass `--agent` explicitly for non-interactive runs. Without either `--agent` or
`--runner`, `monitor` may prompt or fail when it needs an auditor. Use
`--dry-run` first to inspect inferred rounds without calling an agent;
`--check-only` re-verifies the last audit without calling an agent.

### The equivalent explicit runner

`--agent <name>` is shorthand for the runner command returned by
`roundweft.adapters.adapter_command("<name>")`:

```python
from roundweft.adapters import adapter_command
from roundweft.handoff import run_audit

merged = run_audit(
    draft,
    snapshot,
    output,
    runner=adapter_command("codex"),
    timeout=1800,
    workdir=task_dir,
)
```

That command is `[sys.executable, <absolute path to roundweft/agent_adapter.py>,
"<name>"]`. It uses an absolute script path so it still works when `run_audit`
changes the working directory to a task workdir and Roundweft is being run from
a source checkout without being installed. The long CLI form is therefore:

```bash
python -m roundweft run-audit audit/work/audit.json \
  --snapshot audit/snapshot-01 --out audit/merged.json \
  --runner python "C:\path\to\roundweft\agent_adapter.py" codex
```

`--runner` must be last. If Roundweft is installed (or the repository is on
`PYTHONPATH`), `--runner python -m roundweft.agent_adapter codex` also works;
the absolute-script form is the reliable one for source checkouts.

### Running the adapter directly

The adapter is also a standalone script. After `brief` writes a packet, run it
from the packet directory; it falls back to `TASK.md`, `request.json`,
`base-audit.json`, `snapshot-manifest.json`, and `incoming.json` in the current
directory, and reads the snapshot root from `request.json`:

```bash
python -m roundweft brief audit/work/audit.json \
  --snapshot audit/snapshot-01 --out audit/task-01
cd audit/task-01
python C:\path\to\roundweft\agent_adapter.py codex
```

By default the script's first positional argument is the adapter name
(`claude-code` when omitted). Direct invocation still needs the selected CLI to
be resolvable; see "Binary resolution" below. This writes `incoming.json` in
that directory. `run-audit --agent` is preferred because it also verifies the
snapshot before and after the run and enforces the complete incoming-record
checks. If you import a directly produced file manually, `import-audit` performs
the structural merge checks but not the snapshot-integrity checks of
`run-audit`.

## Binary resolution and environment configuration

Each adapter resolves its CLI in this order, without launching it or checking
auth:

1. **`ROUNDWEFT_<NAME>_COMMAND`** — a JSON argv list used as the command prefix
   (for example `["C:\\path\\to\\claude.exe"]`). This is the escape hatch for
   tests and advanced setups; no shell is involved. The adapter appends its
   flags to this prefix. Values are trusted; this is not a sandbox input.
2. **`ROUNDWEFT_<NAME>_BIN`** — an executable path or command name. Use an
   absolute path for overrides; relative paths are resolved against the task
   workdir, where the adapter runs. Resolved executable paths are made absolute
   before launch.
3. **`PATH`** — the default executable (`claude`, `codex`, `gemini`, `dsh`).
4. **Source-checkout local agents (Codex and Gemini only)** — if `PATH` lookup
   fails, the adapter checks `<Roundweft checkout>/build/agents/node_modules/.bin/codex(.cmd)`
   and `.../gemini(.cmd)`. This supports the repository's local agent setup and
   is reported as source `REPO_LOCAL`.
5. **`DSH_INSTALL_DIR` (DeepSeek Harness only)** — derives the desktop launcher
   from the install root, a `resources` directory, or a package path inside
   `resources/app.asar`. For example, a Windows install exposes
   `resources/runtime/cli/bin/dsh.cmd`.

If an explicit override is set but cannot be resolved, the adapter reports that
override as unavailable; it does not silently fall back to `PATH`.

On Windows, npm-style installs are `.cmd` shims. The adapter:

- prefers the sibling native `claude.exe` for Claude Code;
- prefers the native `codex.exe` under `@openai/codex-win32-*` when it can find
  it for Codex;
- otherwise launches the shim through `cmd.exe /d /s /c` with every token
  double-quoted. This handles paths with spaces and `&`, as needed for the
  DeepSeek Harness launcher (`.../DeepSeek Harness/.../dsh.cmd`).

The quoted-command fallback rejects arguments containing double quotes, percent
signs, or line breaks because those cannot be passed safely through a `.cmd`
shim. Use a native executable or the `*_COMMAND` override for such unusual
values.

### Environment variables

| Variable | Adapter | Effect |
|---|---|---|
| `ROUNDWEFT_CLAUDE_COMMAND` / `ROUNDWEFT_CLAUDE_BIN` | Claude Code | Command argv / executable override. |
| `ROUNDWEFT_CLAUDE_MODEL` | Claude Code | Adds `--model <value>`. |
| `ROUNDWEFT_CLAUDE_MAX_TURNS` | Claude Code | Positive integer; adds `--max-turns <n>`. |
| `ROUNDWEFT_CLAUDE_BUDGET_USD` | Claude Code | Positive decimal; adds `--max-budget-usd <amount>`. |
| `ROUNDWEFT_CODEX_COMMAND` / `ROUNDWEFT_CODEX_BIN` | Codex | Command argv / executable override. |
| `ROUNDWEFT_CODEX_MODEL` | Codex | Adds `--model <value>`. |
| `ROUNDWEFT_GEMINI_COMMAND` / `ROUNDWEFT_GEMINI_BIN` | Gemini | Command argv / executable override. |
| `ROUNDWEFT_GEMINI_MODEL` | Gemini | Adds `--model <value>`. |
| `ROUNDWEFT_DSH_COMMAND` / `ROUNDWEFT_DSH_BIN` | DeepSeek Harness | Command argv / executable override. |
| `DSH_INSTALL_DIR` | DeepSeek Harness | Fallback launcher derivation on desktop installs. |

Model values are trimmed and validated as non-empty single-line names that do
not start with `-`; invalid limit and model values fail before the CLI is
launched. Blank values are treated as unset. The adapter has no internal
timeout; set `--timeout` on `run-audit` or `monitor`. On some platforms, a
parent timeout can terminate the adapter while leaving the underlying CLI
process running; check for and stop a stray process if necessary.

The task paths `ROUNDWEFT_TASK`, `ROUNDWEFT_REQUEST`, `ROUNDWEFT_BASE`,
`ROUNDWEFT_MANIFEST`, `ROUNDWEFT_SNAPSHOT`, `ROUNDWEFT_OUTPUT`, and
`ROUNDWEFT_WORKDIR` are set by `run_audit`. Direct invocation falls back to the
current task directory (or `request.json` for the snapshot) as described above.

## Adapter details

### Claude Code (`claude-code`)

```text
<claude> -p --output-format json --no-session-persistence
  --safe-mode --restricted --strict-mcp-config
  --permission-mode dontAsk --permission-prompts none
  --tools Read,Glob,Grep --allowedTools Read,Glob,Grep
  --add-dir <snapshot>
  --append-system-prompt <independent-auditor instruction>
  [--model <model>] [--max-turns <n>] [--max-budget-usd <amount>]
```

The user prompt is sent on stdin. `--safe-mode` disables user/project/local
customizations (hooks, `CLAUDE.md` discovery, skills, installed plugins, custom
agents/commands, MCP, custom output styles); `--restricted` removes
command-running tools and WebFetch unless named, ignores user/project/local
settings, confines file tools to the working directories (task directory and
`--add-dir`), and refuses bypass modes; `--strict-mcp-config` keeps MCP disabled;
only Read/Glob/Grep are exposed and pre-approved; `dontAsk` denies anything not
approved. `--bare` is deliberately not used because it disables OAuth/keychain
authentication. `--json-schema` is not used because Roundweft's schema is not a
JSON Schema.

Residual context: admin-managed policy settings and managed-plugin hooks can
still apply; the CLI process inherits your environment; the default Claude Code
system prompt includes per-machine context; Claude Code's own authentication,
model routing, and provider policy still apply. The adapter does not pass
`--exclude-dynamic-system-prompt-sections` (that only moves some context into the
first user message). `--max-turns` is omitted from 2.1.337's `--help` but is
present in that binary's option table; it is not live-exercised.

### Codex CLI (`codex`)

```text
<codex> exec --sandbox read-only --approvals-reviewer auto-review
  --skip-git-repo-check --ephemeral --ignore-user-config --ignore-rules
  --no-subagents --web-search disabled --color never
  -C <task workdir> -o <workdir>/.roundweft-codex-last-message.txt -
  [--model <model>]
```

The prompt is sent on stdin using the final `-` argument. The adapter
intentionally omits `--add-dir`: live probing showed that with
`--approvals-reviewer auto-review`, read-only commands can read `TASK.md` and
snapshot files by absolute path without adding the snapshot as a (writable)
workspace root.

**Approval-review dependency.** Live probing found:

- `--sandbox read-only` alone can make Codex's read shell commands fail with
  `approval request failed`;
- `--approvals-reviewer auto-review` allows those read-only commands to run
  non-interactively;
- `--config approval_policy="never"` blocks read commands entirely and must
  **not** be added.

`--ignore-user-config` avoids loading `$CODEX_HOME/config.toml`, while
authentication still uses `CODEX_HOME`; `--ignore-rules` skips user/project
execpolicy rules; `--no-subagents` disables subagents; `--web-search disabled`
turns off Codex's web search; `--ephemeral` avoids persisting session files;
`--color never` keeps output plain.

The final assistant message is written by `-o/--output-last-message` to
`.roundweft-codex-last-message.txt` in the task workdir. That file is
authoritative; the adapter does not mine human-readable Codex logs on stdout.
Only if the last-message file is missing or empty and stdout itself is a pure
JSON object does it fall back to stdout. The last-message file is left in a kept
workdir for inspection.

Residual context: Codex still sees the user's Codex authentication and any
organization/managed requirements, its own built-in prompts, and client
configuration not excluded by `--ignore-user-config`; a read-only sandbox
restricts writes, not reads, so prompt instructions are what keep the model
within the handoff. `--approvals-reviewer auto-review` means read-only commands
are approved by Codex's automatic reviewer, which itself may consume model
calls. The prompt uses absolute paths for the task directory and snapshot and
restates the record shapes and incremental/delta instruction.

### Gemini CLI (`gemini`)

```text
<gemini> --output-format json --approval-mode plan --skip-trust
  --include-directories <snapshot> [-m <model>]
  -p "Follow the Roundweft independent-auditor brief supplied on stdin. Return only the required JSON object."
```

The full auditor brief is sent on **stdin**; `-p` carries only a short one-line
instruction. Gemini CLI documents that `-p` text is combined with stdin input,
and this keeps the multi-line brief out of the `.cmd` argv path. The snapshot is
added to the workspace with `--include-directories`, and `--skip-trust` trusts
the task workspace for this session instead of prompting.

No `--yolo`, `auto_edit`, or `default` approval mode is passed, and no
`--prompt-interactive`, resume, session-file, or session-id option is used.
Gemini's headless JSON output can contain `response`, `stats`, and an optional
`error` object. A truthy `error` is surfaced with its message and type; `response`
may contain exact JSON, fenced JSON, prose-wrapped JSON, or an object. A missing
or empty `response`, an array/string response, or a malformed wrapper is an
error. Gemini CLI's exit codes (for example 1 for a general/API failure, 42 for
input errors, 53 for a turn-limit stop) are all treated as failure.

**Limits of plan mode.** Based on the bundled 0.74.1 policies, plan mode denies
most tool calls and write operations, but it is not a hard clean-room boundary:

- the plan policy explicitly allows writing plan `.md` files under
  `.gemini/tmp/.../plans` and permits some read-only tools; the read-only policy
  includes `google_web_search`;
- user `~/.gemini/settings.json`, `GEMINI.md` context files, extensions, skills,
  MCP servers, hooks, and user/admin policy files may load; the adapter does not
  disable them, and `--skip-trust` only affects the trust check;
- session/state files may be written under Gemini's own state directories.

The prompt forbids web use and project writes, but those restrictions are not
verified by enforcement. Gemini is fake-tested only and has not been live-run.

### DeepSeek Harness (`deepseek-harness`)

```text
<dsh> --profile headless --permission-mode read-only --approval-policy never
  --add-dir <snapshot> -
```

The task brief is sent on stdin via the final `-` argument. The headless profile
runs one task, writes only the final answer to stdout, and sends reasoning and
diagnostics to stderr; the adapter does not pass `--json`, and does not use
`--session-id` or profile-override flags. It treats exit 0 as success and any
other exit as failure, surfacing stderr.

`--permission-mode read-only` selects the configured read-only permission preset
(sandbox read-only, approval ask by default); `--approval-policy never` rejects
anything that would require human approval. Per the shipped `fs-sandbox` docs,
**reads are unconfined in read-only mode**: every file mutation is denied, but
listing/reading outside the workspace is not fenced. `--add-dir` only widens
mutation roots under `workspace-write`; it is passed for completeness and does
not restrict reads. The prompt instructs the model to inspect only the task
directory and snapshot, but that is an instruction, not a read sandbox.

DeepSeek Harness uses its headless profile with the user's DSH configuration
and authentication. The model and tools, system prompt/persona, and any profile
plugins are those composed by the installed profile; the adapter does not
disable them. A fresh headless session is created per invocation, and the
profile may persist session state under `DSH_HOME`. Headless credentials are
absent in this environment, so no live DeepSeek Harness call was made.

## Output contract and failure handling

All adapters:

- write the collected audit object atomically to `ROUNDWEFT_OUTPUT` (normally
  `incoming.json`) only after parsing succeeds;
- print a one-line status to stderr and exit 0 on success (the task prompt is
  never printed; diagnostics may include a short, truncated excerpt of the
  model CLI's own error/result text so authentication and JSON failures can be
  debugged);
- exit nonzero with a stderr diagnostic and write no new output when the CLI is
  missing or cannot start, exits nonzero, reports an error, produces no output,
  or returns no valid JSON object (including arrays, strings, and plain-text
  `AUDIT_FAILED:` responses);
- never treat CLI stdout as truth or validate the Roundweft schema themselves.

Per-adapter parsing:

- **Claude Code**: expects the `--output-format json` wrapper
  (`type`, `subtype`, `is_error`, `result`). `is_error: true` surfaces the
  `result`/`error` text; `result` may be an object or a string. A string is
  scanned for a JSON object with `JSONDecoder.raw_decode` (exact, fenced, or
  prose-wrapped; the largest top-level object is preferred; arrays and other
  non-objects are rejected). For Claude Code, a nonzero exit also prefers the
  structured `is_error` message from stdout over raw JSON noise.
- **Codex**: reads `-o/--output-last-message` as UTF-8 (BOM tolerated) and
  extracts the object with the same robust scanner. A non-empty last message
  that is not JSON is an error even if stdout contains JSON. Only a missing or
  empty last-message file with a pure JSON object on stdout falls back to
  stdout. Human-readable Codex logs are ignored.
- **Gemini**: parses the JSON wrapper, raises on a truthy `error`, accepts
  `response` as an object or string, and extracts the audit object from the
  string. Nonzero exits prefer a structured error wrapper from stdout plus
  stderr.
- **DeepSeek Harness**: parses the final answer on stdout as exact, fenced, or
  prose-wrapped JSON. Nonzero exits and stderr diagnostics are surfaced; the
  adapter does not use `--json` event streams.

The adapter only ensures that a JSON **object** was produced. `run_audit` then
validates schema version 0.7, checks `project`, `envelope`, rounds, goals,
protocol, manifest paths, `ai_draft` status, and the absence of human labels,
and merges the record. An invalid record is rejected by Roundweft even though
the adapter accepted the JSON object. If you keep `--workdir`, the packet and
any `incoming.json` remain for inspection; no merged audit is written.

For Codex, a successful run also leaves
`.roundweft-codex-last-message.txt` in the task workdir. For Gemini and DeepSeek
Harness, no extra output file is created beyond `incoming.json` (and whatever
state the CLI itself writes in its own directories).

## Privacy, context leakage, and independence

Running any adapter sends data to whatever model provider the CLI is configured
to use. The model can receive the task prompt (which includes absolute handoff
paths), `TASK.md`, `request.json`, `base-audit.json`, `snapshot-manifest.json`,
and the snapshot files it reads, plus the CLI's own system prompt and runtime
metadata. Do not audit unpublished, sensitive, or third-party material without
authorization. Use a synthetic/demo project for smoke tests.

- **Claude Code**: `--safe-mode` and `--restricted` disable user/project/local
  customizations, hooks, `CLAUDE.md` auto-discovery, skills, installed plugins,
  custom agents/commands, MCP, and custom output styles; file tools are confined
  to the task directory and snapshot. Admin-managed policy settings and
  managed-plugin hooks can still apply; authentication, provider policy, model
  routing, telemetry/update behavior, inherited environment, and the default
  system prompt remain outside Roundweft's control.
- **Codex**: `--ignore-user-config` skips user `config.toml` and
  `--ignore-rules` skips execpolicy rules, but Codex's authentication, built-in
  system/developer prompts, organization/managed requirements, and any
  project-level instruction files it discovers may still apply. A read-only
  sandbox restricts writes, not reads, and `--approvals-reviewer auto-review`
  approves read-only commands automatically. `--no-subagents` and
  `--web-search disabled` are passed. No session is persisted (`--ephemeral`),
  but `-o` writes the final audit message to the task workdir.
- **Gemini**: plan mode is read-only for project files but can still write plan
  artifacts under `.gemini`, and the bundled read-only policy includes web
  search. User settings, `GEMINI.md`, extensions, skills, MCP, hooks, and policy
  files may load. The adapter does not disable them; the prompt's no-web and
  no-write instructions are advisory. This is not a verified clean room.
- **DeepSeek Harness**: read-only mode denies file mutations but leaves reads
  unconfined; `--add-dir` does not change that. The headless profile uses the
  installed DSH configuration, persona, tools, and any profile plugins, and may
  persist session state under `DSH_HOME`. The model provider is DeepSeek or
  whatever the profile configures.

For stricter separation, use a dedicated OS account or container, review
organization policy, and do not treat the adapter as proof of independence.
Artifacts are treated as data by the prompts, but prompt injection from project
content cannot be ruled out. Record the adapter, model, CLI version, and
environment conditions you actually used when you present an audit.

## Cost and time

One invocation performs one model session. Cost and latency scale with the
snapshot, the model, and the CLI's own overhead. Use `ROUNDWEFT_CLAUDE_MODEL`,
`ROUNDWEFT_CODEX_MODEL`, or `ROUNDWEFT_GEMINI_MODEL` to select a model; use the
Claude-only `ROUNDWEFT_CLAUDE_MAX_TURNS` and `ROUNDWEFT_CLAUDE_BUDGET_USD` to
bound a Claude run. Codex's approval auto-review may itself make model calls.
Set `--timeout` on `run-audit` or `monitor` for wall-clock time. The adapter
does not retry; a failed run writes no merged audit, so fix the configuration
and re-run with a new `--out` and a fresh workdir.

## Testing and fake fixtures

Automated coverage uses only deterministic test doubles, never a real agent
CLI, live model call, or network request:

- [`tests/fixtures/fake_claude.py`](../tests/fixtures/fake_claude.py) — Claude
  Code JSON result wrapper.
- [`tests/fixtures/fake_codex.py`](../tests/fixtures/fake_codex.py) — Codex
  `exec` logs plus `-o` last-message file and the read-only/approval-review
  flag contract.
- [`tests/fixtures/fake_gemini.py`](../tests/fixtures/fake_gemini.py) — Gemini
  `response`/`error` JSON wrapper and plan-mode flag contract.
- [`tests/fixtures/fake_dsh.py`](../tests/fixtures/fake_dsh.py) — DeepSeek
  Harness headless final-answer stdout, stderr reasoning, and read-only flag
  contract.

Each fake validates the adapter's flags and prompt (including the record-shape
reminder and the incremental/delta instruction), records its invocation when the
matching `ROUNDWEFT_FAKE_*_LOG` variable is set, and can simulate wrapper
errors, auth-style failures, nonzero exits, empty/invalid output, fenced or
prose-wrapped JSON, arrays, and invalid records. They are not auditors and are
never used automatically in production. The test module also runs the full
`run_audit` path for every adapter with its fake and checks that Roundweft, not
the adapter, rejects an invalid schema.

Run:

```bash
python -X utf8 -m unittest tests.test_agent_adapter -q
```

The tests cover registry detection and overrides, Windows shim resolution and
quoted `cmd.exe` fallback, read-only flag invariants, stdin prompt content,
output parsing, error paths, BIN-wrapper execution in paths with spaces and
`&`, and `run_audit` end-to-end for Claude Code, Codex, Gemini, and DeepSeek
Harness.

## Codex live validation record

The adapter implements the live-probed shape. A later live pass against the local
Codex CLI (0.180.0, ChatGPT sign-in) used synthetic projects and one public
MIT-licensed repository and confirmed:

- `--agent codex` resolves to an absolute native `codex.exe` (the checkout's
  `build/agents` fallback does this automatically) and not a relative shim;
- `--approvals-reviewer auto-review` is present and no `approval_policy` or
  `--add-dir` is passed;
- Codex reads the task files and the snapshot outside the task workdir;
- the final message is written to `-o` and parses to a schema-valid record;
- the thread objects are `{id, name}` and claims are
  `{id, thread_id, statement}`, including any incremental/delta shape that
  `request.json` requires;
- `run-audit --agent codex` produced a schema-valid two-round audit; `monitor
  --agent codex` produced a valid three-round audit with verification; a no-change
  rerun reused it; and an incremental append produced a delta for the new round only.
- The public-pilot run (`SvenKlaassen/sensitivity-for-did`, commit
  `9a41767677bc047abffdea327cf571b6eb9d0710`, MIT) inferred 12 Git rounds and
  produced a schema-valid audit in one model call. A no-change repeat reused it
  with zero model calls and byte-identical canonical audit JSON. L2 verification
  caught 8 failed and 3 unparsed locator citations while 13/13 L3 assertions
  passed; the pipeline did not report the run as verified.

The first monitor attempt predated grouping of same-number round markers. A new
round split across `notes/round-04.md` and `results/round-04.csv` was detected as
two rounds and audited as two; the discovery fix now merges markers with the same
marker and number into one round, and the live validation was repeated on a clean
project. Adapter adjustments in future should change `build_codex_args`, the fake
CLI, and these expectations together.
