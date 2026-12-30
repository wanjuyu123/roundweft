"""A deterministic fake DeepSeek Harness (dsh) launcher used only by tests.

This is a test double, not an auditor, and is never used automatically in
production. It mimics the part of the desktop ``dsh`` launcher that Roundweft's
``deepseek-harness`` adapter relies on: the headless profile, a read-only
permission preset with approvals disabled, the task on stdin via ``-``, final
answer on stdout, and diagnostics/reasoning on stderr.

The fake asserts the expected read-only/independence contract, records each
invocation when ``ROUNDWEFT_FAKE_DSH_LOG`` is set, and can simulate failure
modes through ``ROUNDWEFT_FAKE_DSH_MODE``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

ENV_FAKE_MODE = "ROUNDWEFT_FAKE_DSH_MODE"
ENV_FAKE_LOG = "ROUNDWEFT_FAKE_DSH_LOG"

REQUIRED_PROMPT_PARTS = (
    "independent auditor",
    "read-only",
    "threads must use {id, name}",
    "claims use {id, thread_id, statement}",
    "incremental/delta",
    "follow TASK.md exactly",
    "TASK.md",
    "request.json",
    "base-audit.json",
    "snapshot-manifest.json",
    "JSON object",
    "Markdown",
    "use the web",
    "ai_draft",
    "incoming.json",
    "AUDIT_FAILED",
)


def _option_values(argv: list[str], *names: str) -> list[str]:
    values: list[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        matched = False
        for name in names:
            if token == name:
                index += 1
                while index < len(argv) and not argv[index].startswith("-"):
                    values.append(argv[index])
                    index += 1
                matched = True
                break
            if token.startswith(name + "="):
                values.append(token[len(name) + 1 :])
                matched = True
                break
        if not matched:
            index += 1
    return values


def _has_flag(argv: list[str], *names: str) -> bool:
    return any(token in names for token in argv)


def _norm_path(value: str) -> str:
    return os.path.normcase(os.path.abspath(os.path.expanduser(value)))


def _expected_snapshot() -> Path | None:
    raw = os.environ.get("ROUNDWEFT_SNAPSHOT")
    if raw and raw.strip():
        return Path(raw).resolve()
    request_path = Path(
        os.environ.get("ROUNDWEFT_REQUEST") or Path.cwd() / "request.json"
    )
    try:
        data = json.loads(request_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    node = data.get("snapshot") if isinstance(data, dict) else None
    if isinstance(node, dict) and isinstance(node.get("root"), str):
        return Path(node["root"]).resolve()
    return None


def _expected_workdir() -> Path:
    return Path(os.environ.get("ROUNDWEFT_WORKDIR") or Path.cwd()).resolve()


def check_invariants(argv: list[str], prompt: str) -> list[str]:
    """Return a list of contract violations for one invocation."""

    errors: list[str] = []
    if not prompt or not prompt.strip():
        errors.append("prompt was not supplied on stdin")

    profiles = _option_values(argv, "--profile")
    if profiles != ["headless"]:
        errors.append(f"--profile must be ['headless']; got {profiles!r}")
    if len(argv) < 2 or argv[0] != "--profile" or argv[1] != "headless":
        errors.append("arguments must start with '--profile headless'")

    modes = _option_values(argv, "--permission-mode")
    if modes != ["read-only"]:
        errors.append(
            f"--permission-mode must be ['read-only']; got {modes!r}"
        )
    policies = _option_values(argv, "--approval-policy")
    if policies != ["never"]:
        errors.append(f"--approval-policy must be ['never']; got {policies!r}")

    for token in argv:
        if token in {"--json", "--session-id", "--patch", "--from-default-profile"} or token.startswith(
            "--session-id="
        ) or token.startswith("--patch="):
            errors.append(f"forbidden DeepSeek Harness argument: {token}")

    expected_snapshot = _expected_snapshot()
    expected_workdir = _expected_workdir()
    add_dirs = _option_values(argv, "--add-dir")
    if expected_snapshot is None:
        errors.append(
            "snapshot root could not be determined from ROUNDWEFT_SNAPSHOT or request.json"
        )
    else:
        normalized = [_norm_path(item) for item in add_dirs]
        if normalized != [_norm_path(str(expected_snapshot))]:
            errors.append(
                "--add-dir must name exactly the snapshot root "
                f"{str(expected_snapshot)!r}; got {add_dirs!r}"
            )
        if str(expected_snapshot) not in prompt:
            errors.append("prompt does not name the snapshot root")
    if str(expected_workdir) not in prompt:
        errors.append("prompt does not name the task workdir")

    if not argv or argv[-1] != "-":
        errors.append("the stdin task marker '-' must be the final argument")
    if argv.count("-") != 1:
        errors.append("expected exactly one stdin task marker '-'")

    lowered_prompt = prompt.lower()
    for part in REQUIRED_PROMPT_PARTS:
        if part.lower() not in lowered_prompt:
            errors.append(f"prompt is missing {part!r}")
    return errors


def _write_log(argv: list[str], prompt: str, mode: str, errors: list[str]) -> None:
    raw = os.environ.get(ENV_FAKE_LOG)
    if not raw or not raw.strip():
        return
    workdir = _expected_workdir()
    snapshot = _expected_snapshot()
    payload = {
        "argv": argv,
        "prompt": prompt,
        "cwd": os.getcwd(),
        "mode": mode,
        "invariant_errors": errors,
        "workdir": str(workdir),
        "snapshot": str(snapshot) if snapshot is not None else None,
    }
    path = Path(raw)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as error:  # pragma: no cover - broken test setup only
        print(f"fake_dsh: could not write invocation log: {error}", file=sys.stderr)


def _load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def _build_audit() -> dict[str, Any]:
    """Build a complete, schema-valid audit record from the handoff draft."""

    workdir = _expected_workdir()
    base = _load_json(
        Path(os.environ.get("ROUNDWEFT_BASE") or workdir / "base-audit.json")
    )
    manifest = _load_json(
        Path(
            os.environ.get("ROUNDWEFT_MANIFEST")
            or workdir / "snapshot-manifest.json"
        )
    )

    effects = base["protocol"]["effects"]
    if not effects:
        raise ValueError("fake_dsh requires a protocol with at least one effect")
    with_evidence = [
        effect for effect in effects if effect.get("requires_evidence", True)
    ]
    chosen = next(
        (effect["id"] for effect in with_evidence if effect.get("id") == "expand"),
        None,
    )
    if chosen is None and with_evidence:
        chosen = with_evidence[0]["id"]
    if chosen is None:
        chosen = effects[0]["id"]

    files = manifest.get("files")
    paths = [
        entry["path"]
        for entry in (files if isinstance(files, list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("path"), str)
    ]
    evidence = [{"path": paths[0], "locator": "whole file"}] if paths else []
    if not evidence and chosen in {
        effect["id"] for effect in with_evidence
    }:
        alternative = next(
            (
                effect["id"]
                for effect in effects
                if not effect.get("requires_evidence", True)
            ),
            None,
        )
        if alternative is not None:
            chosen = alternative

    threads = base.get("threads") or []
    if not threads:
        threads = [{"id": "T-dsh-fake", "name": "Audited thread"}]
    thread_id = threads[0]["id"]

    claims: list[dict[str, Any]] = []
    rounds: list[dict[str, Any]] = []
    for round_id in base["envelope"]["round_ids"]:
        claim_id = f"C-dsh-{round_id}"
        claims.append(
            {
                "id": claim_id,
                "thread_id": thread_id,
                "statement": f"Fake DeepSeek Harness claim recorded for round {round_id}.",
            }
        )
        rounds.append(
            {
                "id": round_id,
                "title": f"Fake DeepSeek Harness test-double reading of round {round_id}",
                "summary": (
                    "The fake DeepSeek Harness test double inspected the handoff and "
                    "recorded one finding; it is not a real auditor."
                ),
                "primary_effect": chosen,
                "effects": [chosen],
                "thread_ids": [thread_id],
                "evidence_refs": evidence,
                "claim_changes": [
                    {
                        "claim_id": claim_id,
                        "change": "introduced",
                        "before": {
                            "evidence": "untested",
                            "scope": "Not yet stated.",
                            "disposition": "proposed",
                            "maturity": "unassessed",
                        },
                        "after": {
                            "evidence": "suggestive",
                            "scope": f"Scope recorded by the fake test double for round {round_id}.",
                            "disposition": "proposed",
                            "maturity": "provisional",
                        },
                        "note": "The fake test double introduced a claim to exercise the DeepSeek Harness adapter workflow.",
                        "evidence_refs": evidence,
                    }
                ],
            }
        )

    incoming: dict[str, Any] = {
        "schema_version": base["schema_version"],
        "project": base["project"],
        "review": {"status": "ai_draft"},
        "envelope": base["envelope"],
        "protocol": base["protocol"],
        "goals": base["goals"],
        "threads": threads,
        "claims": claims,
        "blind_reviews": [],
        "rounds": rounds,
    }
    if "target_axis" in base:
        incoming["target_axis"] = base["target_axis"]
    return incoming


def _audit_json() -> str:
    return json.dumps(_build_audit(), ensure_ascii=False, indent=2)


def _print_reasoning() -> None:
    print(
        "dsh: reasoning: fake test double reviewing the handoff",
        file=sys.stderr,
    )
    sys.stderr.flush()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):  # pragma: no cover - unusual stream
                pass
    argv = list(sys.argv[1:] if argv is None else argv)
    prompt = sys.stdin.read()
    mode = (os.environ.get(ENV_FAKE_MODE) or "ok").strip() or "ok"
    errors = check_invariants(argv, prompt)
    _write_log(argv, prompt, mode, errors)

    if errors:
        print(
            "fake_dsh: invocation does not satisfy the expected read-only "
            "adapter contract:",
            file=sys.stderr,
        )
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 2

    if mode == "ok":
        _print_reasoning()
        sys.stdout.write(_audit_json() + "\n")
        sys.stdout.flush()
        return 0
    if mode == "fenced":
        _print_reasoning()
        sys.stdout.write("```json\n" + _audit_json() + "\n```\n")
        sys.stdout.flush()
        return 0
    if mode == "prose":
        _print_reasoning()
        sys.stdout.write(
            "Here is the audit record:\n\n" + _audit_json() + "\n\nEnd of record.\n"
        )
        sys.stdout.flush()
        return 0
    if mode == "auth-error":
        print(
            "dsh: auth_required: DEEPSEEK_API_KEY is not set and no stored account "
            "login was found",
            file=sys.stderr,
        )
        return 1
    if mode == "exit-error":
        print("dsh: turn_error: simulated CLI failure", file=sys.stderr)
        return 1
    if mode == "empty":
        _print_reasoning()
        return 0
    if mode == "invalid-wrapper":
        sys.stdout.write("fake_dsh: this is not JSON\n")
        sys.stdout.flush()
        return 0
    if mode == "invalid-json":
        sys.stdout.write("{this is not valid JSON for an audit record\n")
        sys.stdout.flush()
        return 0
    if mode == "array":
        sys.stdout.write(json.dumps([_build_audit()], ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return 0
    if mode == "text":
        sys.stdout.write(
            "AUDIT_FAILED: the fake test double was asked to return plain text "
            "instead of a record.\n"
        )
        sys.stdout.flush()
        return 0
    if mode == "bad-schema":
        audit = _build_audit()
        if audit["rounds"]:
            audit["rounds"][0]["primary_effect"] = "not-an-effect"
        sys.stdout.write(json.dumps(audit, ensure_ascii=False, indent=2) + "\n")
        sys.stdout.flush()
        return 0

    print(f"fake_dsh: unknown {ENV_FAKE_MODE} value {mode!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
