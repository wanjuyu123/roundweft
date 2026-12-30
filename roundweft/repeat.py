"""Run one snapshot through several independent auditor contexts.

:func:`run_repeat_audit` orchestrates a repeated audit: it validates the base
draft, refuses an existing non-empty output directory, gives every run its own
task workdir and merged audit file under that directory, and calls
:func:`roundweft.handoff.run_audit` once per run against the same snapshot.
``run_audit`` verifies the snapshot before and after each external runner and
owns runner placeholder substitution, so every run receives its own brief,
request, base copy, manifest and output path while checking the same snapshot.

When all runs finish, the merged audits are compared with
:func:`roundweft.agreement.compare_audits` and the comparison report is written
to ``agreement.json``.  The report returned to the caller -- and saved in that
file -- is enriched with ``out_dir`` and run-relative paths to each merged
audit, task workdir and runner output.  No run is selected as truth, and no
majority vote, consensus label or progress score is computed.

Layout::

    <out_dir>/
      agreement.json
      runs/
        run-01/
          audit.json     # merged audit imported by run_audit
          task/          # independent task workdir: brief, request, incoming
        run-02/
          ...
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .agreement import compare_audits
from .handoff import HandoffError, run_audit
from .schema import validate_dataset

__all__ = [
    "AGREEMENT_FILENAME",
    "AUDIT_FILENAME",
    "RUNS_DIRNAME",
    "TASK_DIRNAME",
    "RepeatError",
    "run_repeat_audit",
]

AGREEMENT_FILENAME = "agreement.json"
RUNS_DIRNAME = "runs"
AUDIT_FILENAME = "audit.json"
TASK_DIRNAME = "task"


class RepeatError(HandoffError):
    """Raised when a repeated audit is unsafe to start or invalid to run.

    It subclasses :class:`roundweft.handoff.HandoffError` so callers that
    already handle external-audit handoff failures catch repeated-audit
    failures as well.  Failures raised by ``run_audit`` itself, and
    :class:`roundweft.agreement.AgreementError` from the comparison, propagate
    unchanged.
    """


def _write_json(path: Path, data: Mapping[str, Any]) -> None:
    try:
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as error:
        raise RepeatError(f"could not write agreement report {path}: {error}") from error


def _check_runner(runner: Any) -> list[str]:
    if (
        isinstance(runner, (str, bytes, bytearray))
        or not isinstance(runner, Sequence)
        or not runner
    ):
        raise RepeatError("runner must be a non-empty sequence of command arguments")
    if any(not isinstance(part, str) for part in runner):
        raise RepeatError("runner command arguments must all be strings")
    return list(runner)


def _check_runs(runs: Any) -> int:
    if isinstance(runs, bool) or not isinstance(runs, int) or runs < 2:
        raise RepeatError("runs must be an integer greater than or equal to 2")
    return runs


def _check_timeout(timeout: Any) -> int | float:
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or timeout <= 0
    ):
        raise RepeatError("timeout must be positive")
    return timeout


def _check_base_draft(base: Any) -> None:
    if not isinstance(base, Mapping):
        raise RepeatError("base record must be a JSON object")
    errors = validate_dataset(base)
    if errors:
        raise RepeatError("invalid base record: " + "; ".join(errors))
    if base["rounds"]:
        raise RepeatError(
            "base record already contains audited rounds; use an unlabeled draft"
        )
    if not base["envelope"]["round_ids"]:
        raise RepeatError(
            "base envelope must declare round_ids before an audit can be requested"
        )


def _snapshot_root(snapshot: Any) -> Path:
    try:
        return Path(snapshot).resolve()
    except (TypeError, OSError) as error:
        raise RepeatError(f"invalid snapshot path: {error}") from error


def _prepare_out_dir(out_dir: Any, snapshot_root: Path) -> Path:
    if out_dir is None:
        raise RepeatError("out_dir is required for a repeated audit")
    try:
        out = Path(out_dir).resolve()
    except (TypeError, OSError) as error:
        raise RepeatError(f"invalid output directory: {error}") from error
    if out == snapshot_root or out.is_relative_to(snapshot_root):
        raise RepeatError("repeat output must be outside the snapshot")
    if out.exists():
        if not out.is_dir():
            raise RepeatError(f"repeat output exists and is not a directory: {out}")
        if any(out.iterdir()):
            raise RepeatError(f"repeat output directory is not empty: {out}")
    out.mkdir(parents=True, exist_ok=True)
    return out


def _run_paths(out_dir: Path, index: int) -> tuple[Path, Path, Path]:
    """Return the merged audit, task workdir and incoming paths for one run."""
    run_dir = out_dir / RUNS_DIRNAME / f"run-{index + 1:02d}"
    return (
        run_dir / AUDIT_FILENAME,
        run_dir / TASK_DIRNAME,
        run_dir / TASK_DIRNAME / "incoming.json",
    )


def run_repeat_audit(
    base: Mapping[str, Any],
    snapshot: str | Path,
    runner: Sequence[str],
    runs: int = 3,
    out_dir: str | Path | None = None,
    timeout: int = 1800,
) -> dict[str, Any]:
    """Audit one snapshot in ``runs`` separate contexts and compare the results.

    Parameters are validated before the output directory is created: ``runs``
    must be at least 2, ``timeout`` positive, and the base must be a valid,
    unlabeled draft with declared round ids.  ``out_dir`` may be absent or an
    existing empty directory, but an existing non-empty directory, an existing
    file, or a directory inside the snapshot is refused.

    Each run receives a fresh task workdir and merged audit path under
    ``<out_dir>/runs/run-NN/``.  ``run_audit`` replaces runner placeholders
    (``{request}``, ``{workdir}``, ``{snapshot}``, ``{output}``, ...) for that
    run and verifies the snapshot before and after its external runner.

    The returned report is the :func:`roundweft.agreement.compare_audits`
    report with these extra keys:

    - ``out_dir``: resolved output directory;
    - ``agreement_file``: ``"agreement.json"``, relative to ``out_dir``;
    - ``runs``: one entry per run with ``run`` (0-based index matching
      ``per_round[].runs[].run``), and run-relative POSIX paths ``audit``,
      ``workdir`` and ``incoming``.

    ``agreement.json`` in ``out_dir`` contains exactly this enriched report.
    It is written only after every run and the comparison succeed.
    """
    run_count = _check_runs(runs)
    _check_timeout(timeout)
    runner_args = _check_runner(runner)
    _check_base_draft(base)
    snapshot_root = _snapshot_root(snapshot)
    out = _prepare_out_dir(out_dir, snapshot_root)

    audits: list[dict[str, Any]] = []
    run_entries: list[dict[str, Any]] = []
    for index in range(run_count):
        audit_path, workdir, incoming_path = _run_paths(out, index)
        merged = run_audit(
            base,
            snapshot_root,
            audit_path,
            runner=runner_args,
            timeout=timeout,
            workdir=workdir,
        )
        audits.append(merged)
        run_entries.append(
            {
                "run": index,
                "audit": audit_path.relative_to(out).as_posix(),
                "workdir": workdir.relative_to(out).as_posix(),
                "incoming": incoming_path.relative_to(out).as_posix(),
            }
        )

    report = compare_audits(audits)
    report["out_dir"] = str(out)
    report["agreement_file"] = AGREEMENT_FILENAME
    report["runs"] = run_entries
    _write_json(out / AGREEMENT_FILENAME, report)
    return report
