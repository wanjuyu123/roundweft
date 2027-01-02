# Snapshot safety and storage

Roundweft reads an existing research folder and may send a snapshot to an external
agent. This guide covers the safety defaults, snapshot and material scope, storage
lifecycle, clean release practice, and the Basic local baseline.

- **Basic mode** (`monitor --basic`) is local: no network or model calls, no
  external auditor, and no semantic snapshot. It writes observations, reports, and
  a local baseline under `<state>/basic/` that can contain paths, field names,
  numeric values, explicit-statement excerpts, and copies of selected table/text
  content. Treat `<state>/basic/` with the same care as the research folder.
- **Semantic mode** is selected when you omit `--basic`. A saved agent choice can be reused. Check `--dry-run` before invoking an agent. See [historical access controls](monitor.md) and [private reporting](../SECURITY.md). This mode writes snapshots and audit state under `<state>/runs/`,
  `objects/`, and `state.json`; `monitor` prints the included scope before any
  agent call.
- **Project boundaries.** Snapshot and Basic traversal skip symbolic links and
  Windows directory junctions. The semantic snapshot applies Git ignore rules
  in a working tree, including when the project is a subfolder. Install Git
  and make it available on PATH for semantic snapshots inside a repository.
  Ordinary folders outside Git do not require it.
- **Credentials.** Basic and semantic snapshots exclude common Hugging Face,
  Kaggle, Conda, Yarn and VS Code credential or settings paths, API key files
  and service account JSON names. On upgrade, Basic skips newly excluded
  records before opening their old content copies. Existing reports, backups
  and past audit snapshots can still contain older data. Keep them private.
  A file with a different name can still contain secrets.
- **Local state.** The default state directory gets an internal
  `.gitignore` on first use. Existing ignore files are preserved. Already tracked
  files and forced Git adds still need manual review.
- **Default excludes** cover credential-like paths (see
  [Credential files are excluded by default](#credential-files-are-excluded-by-default)).
  They are path rules and can miss unusually named secrets; review the preflight
  before sending material to a remote service.
- **Statement excerpts** come only from visible changed Markdown/plain-text files
  in the same filtered change set: 1 MiB per file, an 8 MiB read budget per
  comparison, relative path validation, and symlink/escape rejection. They appear
  in `observations.json` and `report.html`; review those before sharing.
- **Semantic Basic facts** are built only from files in the snapshot manifest's
  selected layer (relative paths, table summaries, and explicit labelled statement
  excerpts) and validated against project/envelope/version, snapshot fingerprint,
  material-scope fingerprint, and manifest membership before handoff and after the
  runner returns; it is passed in the auditor handoff as part of the authorized
  snapshot scope. Indexed-only, excluded, hidden, and sensitive files are not read
  into facts, and no cached facts from another project or run are mixed in.
  `--dry-run` writes nothing; `--check-only` does not write a Basic facts artifact
  or touch Basic state/baselines. Baselines without a stored text copy for a
  changed file report `not_compared` (`historical_text_unavailable`).

## Basic mode: reports and the local baseline

`monitor --basic` makes no network or model calls and invokes no external auditor;
the only external process is local `git` for history and working-state comparison.
It writes no semantic snapshot and does not read or modify the semantic monitor's
`state.json`, `runs/`, `objects/`, or `report.html`. It writes:

```text
<project>/.roundweft/basic/
  report.html
  observations.json
  runs/
    0001/
      report.html
      observations.json
      run.json
    ...
  baseline/
    snapshot.json
    objects/
      <sha256>
```

With `--state-dir <dir>`, replace `<project>/.roundweft` with `<dir>`; the `basic/`
subtree has the same layout. Basic run directories accumulate: there is no automatic
retention for Basic reports and observations. Delete old `runs/` directories or the
whole `basic/` subtree if you need to bound disk usage.

The first successful Basic run on a project writes `baseline/snapshot.json` and
selected content objects. It also reports `since_last_run.status =
"baseline_established"`. Later runs compare the previous baseline with the current
visible working tree. On Git projects, `working_state` separately compares `HEAD`
with the current working tree (staged, unstaged, and untracked non-ignored visible
files); it is computed for the report and is not added to the round timeline.
Non-Git projects report `working_state.available = false` with a note pointing to the
local baseline. The baseline captures the working tree at Basic-run time, not
`HEAD`: committing after a run does not by itself clear `since_last_run`, and the
next run compares the new working tree with the saved baseline. Local-baseline rename
pairing is limited to unambiguous one-to-one matches by identical SHA-256; a rename
with modified content is reported as one removal plus one addition.

### What the baseline stores

`baseline/snapshot.json` records the visible files captured for the baseline:
relative path, material category, size, SHA-256, and, when copied, the
content-object name. It also records the capture caps and any capture limitations.
The baseline is a change-detection aid, not an integrity archive.

| Item | Limit / behavior |
|---|---|
| Visible files tracked | At most **2,000** visible files per baseline (the first 2,000 sorted by path); files beyond the cap are not tracked and are disclosed as a limitation, so changes in them are not detected. |
| Hashing | SHA-256 for files up to **32 MiB**; larger or unreadable files are not hashed, are recorded as a limitation, and are reported as not comparable, so changes to them may not be detected. |
| Table content copies | **CSV/TSV/TAB, XLSX/XLSM and Stata DTA** result tables up to **5 MiB** per file. |
| Text content copies | Text in the `code`, `config`, or `research_record` categories, valid UTF-8/UTF-16, up to **1 MiB** per file. |
| Total content-copy budget | At most **32 MiB** of object bytes and **1,000** content objects per baseline. |
| All other visible files | Tracked by SHA-256 only; no content copy. |
| Unsupported or oversized files | Hashed when possible, but not copied; the reason is recorded in the baseline limitations. |

Content copies are stored once per SHA-256 under `baseline/objects/<sha256>`.
`snapshot.json` is replaced atomically only after a successful run has written its
report and run record; objects referenced only by the old snapshot are then pruned.
A low-confidence run that asks for round confirmation writes nothing. A missing
baseline yields `since_last_run.status = "baseline_established"`; a corrupt or
unreadable baseline yields `available = false` and `status = "unavailable"` with an
explicit note and limitation, and a later successful run re-establishes it. Both
cases are reported as `baseline_established` or `unavailable`, not as "no changes".

### Exclusions and privacy

Hidden, machinery, and default-sensitive paths are never tracked in the baseline.
The state directory itself is excluded, including when it is inside the project.
Sensitive omitted paths are counted in the omitted-path total but are never named.
The default path rules are listed under
[Credential files are excluded by default](#credential-files-are-excluded-by-default);
they are shared with the snapshot path.

Git's `.gitignore` is **not** applied to the local baseline. A Git-ignored path that
is otherwise visible, not excluded by the default hidden/machinery/sensitive rules,
and outside the state directory can be hashed or copied by the baseline; the Git
working-state view does exclude ignored files. Basic has no `--exclude` option. Keep
local-only or sensitive directories out of any project root you run Basic on (or
make them hidden, default-sensitive-named, or state-directory paths), and add
`.roundweft/` to your project's `.gitignore`.

These rules are path-based and do not inspect content. A file with an ordinary name
can contain participant data, secrets, or unpublished results, and eligible
tables/text are copied in plaintext. Review the baseline directory and reports before
sharing them, and keep them out of public repositories. The same applies to per-run
reports and observations.

### Remove or reset Basic state

There is no CLI cleanup command for the Basic baseline; remove the directory
deliberately:

```powershell
# Windows PowerShell: reset only the local baseline (next run re-establishes it)
Remove-Item -Recurse -Force .roundweft\basic\baseline

# Remove all Basic reports, observations, run records, and the baseline
Remove-Item -Recurse -Force .roundweft\basic
```

```bash
# POSIX: same operations
rm -rf .roundweft/basic/baseline
rm -rf .roundweft/basic
```

With `--state-dir <dir>`, target `<dir>/basic/...` instead. Removing the baseline
makes the next Basic run report `baseline_established`; removing `basic/` also
deletes Basic run history. Neither touches the semantic monitor's `.roundweft/state.json`,
`runs/`, `objects/`, or `report.html`. To delete research data itself, remove the
project files as usual; Roundweft does not modify them.

The semantic `roundweft storage` command manages the semantic monitor's state only.
It does not inspect or prune `.roundweft/basic/`. Basic baseline objects are pruned
automatically when the baseline is replaced; Basic run directories are not.

## Credential files are excluded by default

The default exclude set covers, at any depth:

- `.env`, `.env.*`, `*.env`, `.envrc`, `.env.local`;
- `.netrc`, `.git-credentials`, `.npmrc`, `.pypirc`, `.pgpass`, `.my.cnf`;
- `credentials.json`, `credential.json`, `secrets.json`, `secrets.yaml`,
  `secrets.toml`, `secrets.ini`, `service-account*.json`, `client_secret*.json`,
  `token.json`, `tokens.json`, `auth.json`;
- private keys and password stores: `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`,
  `*.keystore`, `*.ppk`, `*.kdbx`, `id_rsa*`, `id_ed25519*`, `id_ecdsa*`, `id_dsa*`;
- credential directories such as `.ssh/`, `.aws/`, `.gnupg/`, `.kube/`,
  `.docker/config.json`, `.config/gcloud/`, `.azure/`, `.claude/`, `.codex/`,
  `.gemini/`.

Tool caches and virtual environments (`.venv/`, `venv/`, `node_modules/`,
`.pytest_cache/`, `.mypy_cache/`, `.ipynb_checkpoints/`) are also excluded as
snapshot noise. Ordinary research data (`.csv`, `.xlsx`, `.dta`, `.parquet`, ...)
is **not** excluded.

The default excludes `.env.example` and similar templates too. The list is defined
in [`roundweft/safety.py`](../roundweft/safety.py) and is shared by `pack` and
`monitor`. A sensitive file is excluded before it can become a snapshot file or a
dedup object. If a project stores a legitimate audit artifact under a
credential-like name, rename it or use a custom copy for the audit.

Default exclusions are the first guard. The material profile further separates
candidate material from what is copied: for large projects, notes, code, result
tables, and small figures are selected within limits while raw/bulk data, archives,
media, and other candidates are recorded as index-only. See
[`material-scope.md`](material-scope.md) for the full rules and the manifest index.
Indexed-only files are never read, hashed, copied, or sent to the agent.

## Preflight scope

Before a `monitor` run, the CLI prints a `Snapshot scope (preflight)` block:

```text
Snapshot scope (preflight): 8 file(s), 1.4 KB.
  Material profile: full (requested auto). auto selected 'full': ...
  Candidate material: 8 file(s), 1.4 KB; selected for snapshot: 8 file(s), 1.4 KB.
  Included files: README.md, results/main.csv, notes/round-01.md, ...
  Excluded sensitive files (2): .env, .ssh/id_rsa
  Sensitive research-material advisories (1 included):
    - private/notes.md [private]
    These files remain in the snapshot. Review them or add --exclude before sending
    to an external agent.
```

For small scopes it lists every included file; for larger scopes it shows counts and
bytes by top-level group and notes that the full list is recorded in the snapshot
manifest after the run. For a research profile it shows candidate vs selected counts
and bytes, index-only categories and examples, limits, and forced selections. The
preflight uses the same rules as `pack` (via `safety.scan_scope`), so it is not a
separately invented estimate. Monitor re-runs a manifest-only pack after the audit
with the same scope/profile, so excluded files do not appear as evidence drift.

Preflight is a **warning, not a hard gate**: credentials above are excluded
automatically, while "sensitive research material" cannot be inferred reliably from
content:

- detection is filename/path based; file contents are never scanned for secrets, so
  an ordinary filename can still contain sensitive data;
- a file named `private/notes.md`, `participant_list.csv`, `interview_...`, and
  similar patterns is still included and flagged; review it or exclude it with
  `--exclude 'private/**'`;
- material scope is also path/extension/size based: a file can be wrongly indexed by
  its name or size. The full index and reasons are in the snapshot manifest; review
  them before sending material to an external agent. A file that is not in the
  snapshot cannot be cited as evidence, and cite validation rejects it rather than
  raising confidence.

The built-in `claude-code` adapter uses a restricted tool set; Codex runs in a
read-only sandbox with approval auto-review; Gemini uses plan mode; DeepSeek Harness
uses read-only permissions. Those restrictions govern what the agent is told to do
and, partially, what tools it can use. They are **not** a universal OS sandbox: a
read-only agent may be able to read other files on the machine. Give agents access
only to material you are authorized to share, and use a dedicated account or
container for stronger isolation. See [`agent-adapters.md`](agent-adapters.md) for
the exact limits per adapter.

## Snapshot storage and content dedup

`monitor` passes a content-addressed object store at `<state>/objects/` to the packer.
Each unique file content is stored once as `<objects>/<sha256[:2]>/<sha256>`; snapshot
files under `runs/<run>/snapshot/files/` are hardlinks to those objects when the
filesystem supports them. A later snapshot that includes the same content reuses the
object instead of copying the bytes again.

Pack stats are recorded in the snapshot's `pack.json` under `dedup`:
`objects_new`, `objects_reused`, `files_linked`, `files_copied`, `fallback`, and
`fallback_reason`. The monitor reports a summary line and includes the stats in the
run metadata. If hardlinks are unavailable (for example a cross-volume temp directory
or a filesystem without hardlink support), the packer falls back to copying and records
the fallback; content is still correct.

The object store is excluded from snapshots and from round inference. `pack_project`
verifies every existing object's size and SHA-256 before reuse and never silently
serves a corrupt object. `verify_pack` continues to verify every snapshot file.

The pack manifest's `dedup` block also records actual cost:
`bytes_new`, `bytes_reused`, `bytes_linked`, `bytes_copied`, `bytes_written`,
`bytes_avoided`, and `hardlink_probe` (a real `os.link` test; the actual file
outcome overrides the probe when files are packed). `bytes_avoided` can be
negative when copies were required on top of newly written store objects.
`monitor` prints the actual storage summary before any agent call.

### Hardlink caveat: snapshot files are read-only

Hardlinked snapshot files share an inode with the object store, so **a snapshot file
must be treated as read-only**: editing one in place also changes the store object
and every other snapshot linked to it. Built-in adapters run read-only and
`run_audit` / `run_incremental_audit` verify the snapshot after every run, so a
modified snapshot is rejected and not imported. For a custom runner that may write
files, or when strict file-level isolation matters more than storage savings, use
`--no-dedup` (monitor) or do not pass `object_store` to `pack_project`.

Older snapshots created before v0.0.9 remain full copies; dedup applies to new
snapshots. There is no automatic garbage collection of unreferenced objects; use
`roundweft storage --gc --apply` to explicitly collect them.

## Storage inspection, retention, and history verification

`monitor` keeps every run's audit, report, verification JSON, and snapshot by
default, so a long-running project needs an explicit way to inspect and control
state size. v0.0.10 adds:

```bash
# actual usage: runs, retained/pruned snapshots, objects, orphan bytes,
# unique-inode footprint, hardlink probe/fallbacks, retention state
roundweft storage ./my-research

# verify every retained snapshot, audit schema, evidence path coverage, and
# managed run artifacts; reports pruned metadata-only snapshots separately
roundweft storage ./my-research --verify

# plan or remove object-store files not referenced by any retained snapshot
roundweft storage ./my-research --gc
roundweft storage ./my-research --gc --apply

# plan or remove snapshot/files for older runs; keep the last N snapshots and
# always keep the latest run and the last audit baseline
roundweft storage ./my-research --prune-keep 3
roundweft storage ./my-research --prune-keep 3 --apply

# machine-readable result
roundweft storage ./my-research --verify --json
```

`--gc` and `--prune-keep` are **plans only** unless `--apply` is given. Pruning
removes only `runs/<id>/snapshot/files`; it keeps `snapshot/pack.json`, `audit.json`,
`evidence.json`, `values.json`, `report.html`, `run.json`, and the draft/task
metadata. Retained snapshots are verified with full file checks; snapshots
removed by the documented retention policy are reported as
`pruned_metadata_only` rather than corruption. The retention record is written to
`<state>/retention.json`.

GC protects objects referenced by retained snapshots (including unmanaged run
directories) and aborts without deleting if state/retention is invalid or a
retained snapshot is missing, unreadable, or corrupt. It never deletes snapshot
files or manifests, and it does not protect objects referenced only by a pruned
metadata-only snapshot. Run GC after pruning to reclaim hardlinked object space;
pruning's `freed_bytes` is logical because hardlinked objects may still be
referenced by other snapshots.

`roundweft monitor --verify-history` runs the same historical verification before
starting a new run and stops if retained history is corrupt. To verify only the
current project, use `--check-only`; to force a new audit after repairing state,
use `--force`. Historical verification checks integrity, not the scientific
correctness of labels.

### Retention tradeoff

Pruned snapshots retain their complete audit conclusions, reports, and evidence
metadata (including hashes and paths in `pack.json`), but their copied file
contents are gone. They can still be inspected from the stored report and
manifest; re-verifying their contents requires restoring the files or keeping a
larger `--prune-keep` window. There is no automatic retention policy by default.

## Clean release export practice

Public Alpha releases are cut from a fresh, clean export of the public tree with a
fresh history. Do not publish from a working checkout, do not copy ignored files
into the export, and do not continue or force-push an older public history that
predates the privacy cleanup. [`release-readiness.md`](release-readiness.md) holds
the public verification steps.

- **Public material only.** The export contains generic package code, tests,
  synthetic examples, public documentation, README, LICENSE, packaging
  metadata, and public CI configuration. Local case material, internal
  research/planning/review notes, local validation logs, local agent state,
  `.roundweft/` state, virtual environments, caches, and build outputs stay out.
- **Fresh history.** Build the export from a tracked tree that contains only public
  material, then create fresh history from it. Do not graft older private commits.
  For the public file scope, see
  [`release-readiness.md`](release-readiness.md) section 1.
- **Never force-add local material.** Do not use `git add -f` on ignored state or
  local case directories. Add `.roundweft/` to the `.gitignore` of any research
  project you monitor, and never commit research state.
- **Keep research artifacts out of the export.** Reports, observations, baselines,
  snapshots, and objects may contain project paths, values, text, or table copies.
  Reset or exclude `.roundweft/basic/` and the semantic `.roundweft/` state before
  creating the export; they are local analysis artifacts, not release artifacts.
- **Scan before building.** Run the public-tree privacy test, review tracked text
  and tracked file lists, check images and the static demo page, and confirm all
  demos and screenshots use synthetic data. Download checks are in
  [`release-readiness.md`](release-readiness.md) section 2.
- **Build and inspect artifacts.** Build the sdist and wheel from the clean export,
  review their file lists, run `twine check`, and run the fresh-environment install
  and no-model smoke test. Publishing to GitHub or PyPI requires the owner's
  explicit approval; nothing in the release preparation pushes or publishes.

## Practical checks

```bash
# Basic mode: no model, no agent, no semantic snapshot; state goes to the chosen dir
roundweft monitor ./my-research --basic --state-dir ./build/basic-state

# reset the local baseline (next run reports baseline_established)
rm -rf ./build/basic-state/basic/baseline

# inspect the exact scope without writing state or calling an agent
roundweft monitor ./my-research --dry-run

# exclude a project-specific private research directory
roundweft monitor ./my-research --agent codex --exclude 'private/**'

# use independent snapshot copies instead of the object store
roundweft monitor ./my-research --agent codex --no-dedup
```

`pack` uses the same sensitive defaults. The object store is opt-in at the
`pack_project` API level and enabled by default only in `monitor`.
The semantic `storage` command does not manage Basic state; see
[Basic mode: reports and the local baseline](#basic-mode-reports-and-the-local-baseline).

## Scope and limits

- Path rules can miss unusually named secrets. File contents are never scanned for
  secrets, and research-looking files can still be sensitive while remaining
  selected; review the preflight before sending material to a remote service.
- Preflight is a warning, not a hard gate, and adapter restrictions are not an OS
  sandbox; a read-only agent may be able to read other files on the machine.
- Snapshot files linked into the object store must be treated as read-only. Use
  `--no-dedup` for custom runners that may write files, or when file-level
  isolation matters more than storage savings.
- Storage retention, GC, and verification are explicit commands: there is no
  automatic retention or GC for semantic runs, no automatic object-store integrity
  repair, and snapshots are not an operating-system write-protection boundary.
- The Basic baseline is a change-detection aid, not an archive. Basic run
  directories accumulate, and the semantic `storage` command does not inspect or
  prune `.roundweft/basic/`.
