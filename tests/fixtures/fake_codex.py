"""A deterministic fake Codex CLI used only by the test suite.

This is a test double, not an auditor, and is never used automatically in
production. It mimics the part of ``codex exec`` that Roundweft's ``codex``
adapter relies on: the task prompt on stdin via ``-``, a read-only sandbox with
the approval reviewer, and the final message written by
``-o/--output-last-message``.

The fake asserts the expected read-only/independence contract, records each
invocation when ``ROUNDWEFT_FAKE_CODEX_LOG`` is set, and can simulate failure
modes through ``ROUNDWEFT_FAKE_CODEX_MODE``. It exits nonzero and records
invariant failures when the adapter's flags or prompt regress.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

ENV_FAKE_MODE = "ROUNDWEFT_FAKE_CODEX_MODE"
ENV_FAKE_LOG = "ROUNDWEFT_FAKE_CODEX_LOG"
LAST_MESSAGE_NAME = ".roundweft-codex-last-message.txt"

REQUIRED_BOOLEAN_FLAGS = (
    "--skip-git-repo-check",
    "--ephemeral",
    "--ignore-user-config",
    "--ignore-rules",
    "--no-subagents",
)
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
    if not argv or argv[0] != "exec":
        errors.append("first argument must be 'exec'")
    elif len(argv) > 1 and argv[1] in {"resume", "fork", "review"}:
        errors.append(f"unexpected exec subcommand: {argv[1]}")
    if not prompt or not prompt.strip():
        errors.append("prompt was not supplied on stdin")

    sandbox = _option_values(argv, "--sandbox", "-s")
    if sandbox != ["read-only"]:
        errors.append(f"--sandbox must be ['read-only']; got {sandbox!r}")
    reviewer = _option_values(argv, "--approvals-reviewer")
    if reviewer != ["auto-review"]:
        errors.append(
            "--approvals-reviewer must be ['auto-review'] so read-only commands "
            f"run non-interactively; got {reviewer!r}"
        )

    for flag in REQUIRED_BOOLEAN_FLAGS:
        if not _has_flag(argv, flag):
            errors.append(f"missing {flag}")
    if _has_flag(argv, "--subagents"):
        errors.append("--subagents must not be enabled")

    web = _option_values(argv, "--web-search")
    if web != ["disabled"]:
        errors.append(f"--web-search must be ['disabled']; got {web!r}")
    color = _option_values(argv, "--color")
    if color != ["never"]:
        errors.append(f"--color must be ['never']; got {color!r}")

    for token in argv:
        lowered = token.lower()
        if (
            "dangerously" in lowered
            or "approval_policy" in lowered
            or token in {"--config", "-c", "--approve-for-me", "--full-auto"}
        ):
            errors.append(f"forbidden Codex argument: {token}")
    if _has_flag(argv, "--add-dir"):
        errors.append(
            "--add-dir is not part of the live-validated command; the read-only "
            "sandbox reads the snapshot without adding it as a writable root"
        )

    expected_workdir = _expected_workdir()
    cd_values = _option_values(argv, "-C", "--cd")
    if len(cd_values) != 1 or _norm_path(cd_values[0]) != _norm_path(
        str(expected_workdir)
    ):
        errors.append(
            f"-C/--cd must name exactly the task workdir {str(expected_workdir)!r}; "
            f"got {cd_values!r}"
        )

    expected_last = expected_workdir / LAST_MESSAGE_NAME
    last_values = _option_values(argv, "-o", "--output-last-message")
    if len(last_values) != 1:
        errors.append(f"expected exactly one -o/--output-last-message value; got {last_values!r}")
    else:
        if not os.path.isabs(last_values[0]):
            errors.append("-o/--output-last-message must be an absolute path")
        if _norm_path(last_values[0]) != _norm_path(str(expected_last)):
            errors.append(
                f"-o/--output-last-message must name {str(expected_last)!r}; "
                f"got {last_values[0]!r}"
            )

    if not argv or argv[-1] != "-":
        errors.append("the prompt marker '-' must be the final argument")
    if argv.count("-") != 1:
        errors.append("expected exactly one prompt marker '-'")

    expected_snapshot = _expected_snapshot()
    if expected_snapshot is None:
        errors.append(
            "snapshot root could not be determined from ROUNDWEFT_SNAPSHOT or request.json"
        )
    elif str(expected_snapshot) not in prompt:
        errors.append("prompt does not name the snapshot root")
    if str(expected_workdir) not in prompt:
        errors.append("prompt does not name the task workdir")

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
        "last_message_path": str(workdir / LAST_MESSAGE_NAME),
    }
    path = Path(raw)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as error:  # pragma: no cover - broken test setup only
        print(f"fake_codex: could not write invocation log: {error}", file=sys.stderr)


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
        raise ValueError("fake_codex requires a protocol with at least one effect")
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
        threads = [{"id": "T-codex-fake", "name": "Audited thread"}]
    thread_id = threads[0]["id"]

    claims: list[dict[str, Any]] = []
    rounds: list[dict[str, Any]] = []
    for round_id in base["envelope"]["round_ids"]:
        claim_id = f"C-codex-{round_id}"
        claims.append(
            {
                "id": claim_id,
                "thread_id": thread_id,
                "statement": f"Fake Codex claim recorded for round {round_id}.",
            }
        )
        rounds.append(
            {
                "id": round_id,
                "title": f"Fake Codex test-double reading of round {round_id}",
                "summary": (
                    "The fake Codex test double inspected the handoff and recorded "
                    "one finding; it is not a real auditor."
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
                        "note": "The fake test double introduced a claim to exercise the Codex adapter workflow.",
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


def _codex_logs() -> None:
    print("OpenAI Codex v0.180.0 (fake test double)")
    print("--------")
    print(f"workdir: {_expected_workdir()}")
    print("model: fake-codex")
    print("--------")
    print("thinking...")
    sys.stdout.flush()


def _last_message_path(argv: list[str]) -> Path:
    values = _option_values(argv, "-o", "--output-last-message")
    return Path(values[0])


def _write_last_message(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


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
            "fake_codex: invocation does not satisfy the expected read-only "
            "adapter contract:",
            file=sys.stderr,
        )
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 2

    last_path = _last_message_path(argv)
    audit = None

    if mode in {"ok", "fenced", "prose", "invalid-json", "array", "text", "bad-schema"}:
        audit = _build_audit()
        _codex_logs()
        if mode == "ok":
            _write_last_message(last_path, _audit_json())
        elif mode == "fenced":
            _write_last_message(last_path, "```json\n" + _audit_json() + "\n```")
        elif mode == "prose":
            _write_last_message(
                last_path,
                "Here is the audit record:\n\n" + _audit_json() + "\n\nEnd of record.",
            )
        elif mode == "invalid-json":
            _write_last_message(last_path, "{this is not valid JSON for an audit record")
        elif mode == "array":
            _write_last_message(
                last_path, json.dumps([audit], ensure_ascii=False)
            )
        elif mode == "text":
            _write_last_message(
                last_path,
                "AUDIT_FAILED: the fake test double was asked to return plain text "
                "instead of a record.",
            )
        elif mode == "bad-schema":
            if audit["rounds"]:
                audit["rounds"][0]["primary_effect"] = "not-an-effect"
            _write_last_message(last_path, json.dumps(audit, ensure_ascii=False, indent=2))
        return 0

    if mode == "stdout-json":
        sys.stdout.write(_audit_json() + "\n")
        sys.stdout.flush()
        return 0
    if mode == "no-last-message":
        _codex_logs()
        return 0
    if mode == "empty-last-message":
        _write_last_message(last_path, "   \n")
        _codex_logs()
        return 0
    if mode == "auth-error":
        print(
            "fake_codex: not logged in. Run `codex login` to sign in with ChatGPT "
            "or configure an OpenAI API key.",
            file=sys.stderr,
        )
        return 1
    if mode == "exit-error":
        print("fake_codex: simulated CLI failure", file=sys.stderr)
        return 2

    print(f"fake_codex: unknown {ENV_FAKE_MODE} value {mode!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
