# Material scope and indexing

Roundweft monitors research projects that may contain far more material than an
auditor needs. A project can have thousands of raw data files, archives, images,
caches, or generated site assets while only a few dozen files are actually cited
by its research record. v0.0.10 separates four layers instead of treating the
whole working directory as one snapshot:

1. **Full working directory** — everything in the project tree.
2. **Candidate material** — files that survive include/exclude rules, structural
   exclusions, and default credential protection.
3. **Selected monitoring material** — candidates actually hashed, copied into
   `snapshot/files`, and visible to the audit agent.
4. **Final evidence** — files cited by round evidence, claim changes, or L3
   assertions in the audit record; they are a subset of the selected snapshot.

The candidate → selected boundary is controlled by a material profile. Every
candidate that is not selected is still listed in the local snapshot index as
**index-only** material, with its path, size, category, and reason. The index is
for the researcher, not for the external agent.

## Profiles

| Profile | Selection rule |
|---|---|
| `full` | Select every candidate after the normal default/credential excludes. |
| `research` | Select research records, code/config/notebooks, result tables, and small figures/documents within limits. Bulk/raw data, archives, media, binaries, and unknown extensions are index-only. |
| `auto` | Use `full` when candidates are at most 2,000 files **and** 256 MiB; otherwise use `research`. |

Defaults for the `research` profile:

- per-file limit: **25 MiB** (`--scope-max-file-mb`);
- selected-material budget: **256 MiB** (`--scope-budget-mb`);
- research categories selected: `research_record`, `code`, `config`,
  `result_table`, `figure`;
- categories always index-only under research: `archive`, `media`, `raw`,
  `binary`, `unknown`.

Classification is path/extension based; file contents are never opened to
classify candidate material. Examples:

- `.md`, `.txt`, `.rst`, `.tex`, `.docx`, `.pdf` → record/document;
- `.py`, `.R`, `.do`, `.ipynb`, `.sql`, `.sh` → code;
- `.yaml`, `.toml`, `.json` → config;
- `.csv`, `.tsv`, `.xlsx`, `.dta`, `.parquet` → result table;
- `.png`, `.jpg`, `.svg`, `.gif` → figure (within limits);
- `.zip`, `.tar.gz`, `.gz`, `.npy`, `.npz`, `.h5`, `.pkl`, `.sqlite`,
  `.mp4`, `.woff2`, and similar generated/media assets → index-only (or
  unknown) in the research profile.

Unknown extensions are conservatively index-only under `research`; if a `.log`
or other file is important, include it explicitly or use another profile.

## Explicit include and required paths

- `--include` remains a whitelist: candidates that do not match are not
  considered. Every candidate that *does* match an explicit include is
  force-selected even if it is over the research category, per-file limit, or
  budget. Sensitive/credential and user `--exclude` rules still win.
- `required_paths` is an API-level mechanism used by `monitor`: files equal to
  or under these prefixes are force-selected, exempt from category/limit/budget
  rules, but still never bypass sensitive exclusions. Monitor uses it to keep
  previously cited evidence and to make sure each detected round retains at
  least one source file. If a round would otherwise have no selected source,
  the smallest indexed candidate under that round is promoted and recorded in
  `required_files`.
- Required/forced selections can push `selected_bytes` above the budget;
  `budget_exceeded` records that.

## What is in the manifest

`pack.json` keeps the normal `files` list for selected files (paths, sizes,
SHA-256). When material scope is active it also contains:

```json
{
  "material_scope": {
    "version": "1.0",
    "profile_requested": "auto",
    "profile_used": "research",
    "reason": "auto selected 'research': ...",
    "candidate_files": 12891,
    "candidate_bytes": 6763573705,
    "selected_files": 679,
    "selected_bytes": 268435456,
    "indexed_count": 12212,
    "indexed_files_count": 12212,
    "indexed_bytes": 6495138249,
    "indexed_files": [
      {"path": "raw/archive.zip", "size": 123, "category": "archive",
       "reason": "category_index_only: category 'archive' is index-only in the research profile",
       "mtime_ns": 1760000000000000000}
    ],
    "limits": {"max_file_bytes": 26214400, "budget_bytes": 268435456,
               "auto_full_max_files": 2000, "auto_full_max_bytes": 268435456},
    "budget_used_bytes": 268435456,
    "budget_exceeded": true,
    "category_counts": {"...": {"candidate_files": 0, "selected_files": 0,
                                 "indexed_count": 0, "indexed_bytes": 0}},
    "required_count": 2,
    "forced_count": 0,
    "handoff": {"agent_visible": "selected_files_only",
                "indexed_files_visible_to_agent": false}
  }
}
```

The `indexed_files` list is authoritative for traceability. It contains no file
contents. The task manifest omits individual index entries. The full snapshot
manifest remains in local state, accessible to a runner with filesystem access. `monitor` embeds a smaller summary and preview (category
counts, up to 12 examples) in reports and state, while `--dry-run`/preflight
prints counts, categories, and examples.

## What the auditor sees

Only `snapshot-manifest.json`'s `files` are copied to `snapshot/files` and handed
to the agent. The handoff brief says to cite only manifest paths. If the agent
tries to cite an indexed-only file, import validation rejects the citation; the
run does not silently treat unavailable material as evidence or increase audit
confidence. A file's absence from the snapshot says nothing about whether it
exists in the project.

When the project is a Git working tree or a folder inside one, the semantic
snapshot applies parent and local Git ignore rules to untracked files.
Git must be on PATH for this check. Tracked files remain eligible. Check the preview again after
changes to files, ignore rules, round sources or prior citations. A required
round source or prior citation can override a profile budget. Use an explicit
`--exclude` to keep a path out of the snapshot.

## Preflight and CLI examples

```bash
# inspect scope without writing state or calling an agent
roundweft monitor ./my-research --dry-run

# force a bounded research-material selection
roundweft monitor ./my-research --agent codex \
  --scope-profile research --scope-budget-mb 256 --scope-max-file-mb 25

# copy everything that is not credential-excluded
roundweft monitor ./my-research --agent codex --scope-profile full

# include one large file explicitly (include also acts as a whitelist)
roundweft monitor ./my-research --agent codex \
  --include 'results/main.csv' --include 'results/large_table.parquet'

# lower-level snapshot command
roundweft pack ./my-research --out audit/snapshot-01 --scope-profile research --scope-budget-mb 128
```

`monitor` and `pack` print candidate/selected/index-only counts, the index-only
categories and examples, the effective per-file/budget limits, and forced
selection counts. The run manifest records the full index. `docs/security-and-storage.md`
covers storage cost, dedup, and history verification.

## Measured behavior

- On the public `mine-jepa` project, `research` reduced 480 candidates / 270.6 MiB
  to 474 selected / 216.2 MiB with six generated assets indexed-only; this is a
  modest reduction because most files are small figures/records. Use a lower
  budget or explicit `--exclude` for stronger bounds.
- On a synthetic 12,000-file project, the research profile selected three
  evidence files and represented all 12,000 index-only entries in the manifest
  (~3 MB); neither contents nor hashes of indexed files were read.

## Scope and limits

Selection is path-, extension-, and size-based; file contents are not scanned for
secrets or meaning, and the policy cannot know whether a file is scientifically
important. A file can be wrongly demoted by its name or size; the indexed list
and preflight are the review points before sending material to an external agent.
When key evidence is unavailable, the audit reports uncertainty or a failed
citation check rather than higher confidence.
