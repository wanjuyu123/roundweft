"""A deterministic fake Claude Code CLI used only by the test suite.

This is a test double, not an auditor, and is never used automatically in
production. It mimics the part of Claude Code that Roundweft's ``claude-code``
adapter relies on: ``claude -p --output-format json ...`` with the task prompt on
stdin and a JSON result wrapper on stdout.

The fake also asserts the adapter's expected read-only/independence contract.
It records every invocation as JSON when ``ROUNDWEFT_FAKE_CLAUDE_LOG`` is set and
can simulate failure modes through ``ROUNDWEFT_FAKE_CLAUDE_MODE``. If the flags
or prompt do not satisfy the expected restrictions, it exits nonzero and records
the invariant failures, so a regression in the adapter fails the tests loudly.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

ENV_FAKE_MODE = "ROUNDWEFT_FAKE_CLAUDE_MODE"
ENV_FAKE_LOG = "ROUNDWEFT_FAKE_CLAUDE_LOG"

READ_ONLY_TOOLS = {"Read", "Glob", "Grep"}
FORBIDDEN_TOOLS = {
    "Bash",
    "PowerShell",
    "Write",
    "Edit",
    "MultiEdit",
    "NotebookEdit",
    "WebFetch",
    "WebSearch",
    "Task",
    "Agent",
}
REQUIRED_BOOLEAN_FLAGS = (
    "--no-session-persistence",
    "--safe-mode",
    "--restricted",
    "--strict-mcp-config",
)
FORBIDDEN_TOKENS = {
    "--dangerously-skip-permissions",
    "--allow-dangerously-skip-permissions",
    "--continue",
    "-c",
    "--resume",
    "-r",
    "--fork-session",
}
REQUIRED_PROMPT_PARTS = (
    "TASK.md",
    "request.json",
    "base-audit.json",
    "snapshot-manifest.json",
    "JSON object",
    "Markdown",
    "use the web",
    "ai_draft",
    "AUDIT_FAILED",
    "incoming.json",
    "Read, Glob, and Grep",
)
REQUIRED_SYSTEM_PARTS = (
    "independent auditor",
    "read-only",
    "JSON object",
    "Markdown",
    "AUDIT_FAILED",
)


def _option_values(argv: list[str], *names: str) -> list[str]:
    """Collect values for options, supporting both ``--flag value`` and ``=``."""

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


def _split_tools(values: list[str]) -> set[str]:
    tools: set[str] = set()
    for value in values:
        for item in value.replace(",", " ").split():
            if item:
                tools.add(item)
    return tools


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


def check_invariants(argv: list[str], prompt: str) -> list[str]:
    """Return a list of contract violations for one invocation."""

    errors: list[str] = []
    if not prompt or not prompt.strip():
        errors.append("prompt was not supplied on stdin")

    if not _has_flag(argv, "-p", "--print"):
        errors.append("missing -p/--print")

    formats = _option_values(argv, "--output-format")
    if formats != ["json"]:
        errors.append(f"--output-format must be exactly ['json']; got {formats!r}")

    for flag in REQUIRED_BOOLEAN_FLAGS:
        if not _has_flag(argv, flag):
            errors.append(f"missing {flag}")

    modes = _option_values(argv, "--permission-mode")
    if modes != ["dontAsk"]:
        errors.append(f"--permission-mode must be ['dontAsk']; got {modes!r}")
    permission_prompts = _option_values(argv, "--permission-prompts")
    if permission_prompts != ["none"]:
        errors.append(
            f"--permission-prompts must be ['none']; got {permission_prompts!r}"
        )

    for token in argv:
        if (
            token in FORBIDDEN_TOKENS
            or "dangerously-skip-permissions" in token
            or "bypassPermissions" in token
        ):
            errors.append(f"forbidden argument: {token}")

    tools = _split_tools(_option_values(argv, "--tools"))
    if tools != READ_ONLY_TOOLS:
        errors.append(
            f"--tools must be exactly {sorted(READ_ONLY_TOOLS)}; got {sorted(tools)}"
        )
    allowed = _split_tools(
        _option_values(argv, "--allowedTools", "--allowed-tools")
    )
    if allowed != READ_ONLY_TOOLS:
        errors.append(
            "--allowedTools must be exactly "
            f"{sorted(READ_ONLY_TOOLS)}; got {sorted(allowed)}"
        )
    forbidden = tools & FORBIDDEN_TOOLS
    if forbidden:
        errors.append(f"forbidden tools requested: {sorted(forbidden)}")

    expected = _expected_snapshot()
    add_dirs = _option_values(argv, "--add-dir")
    if expected is None:
        errors.append(
            "snapshot root could not be determined from ROUNDWEFT_SNAPSHOT or request.json"
        )
    else:
        normalized = [_norm_path(item) for item in add_dirs]
        if len(normalized) != 1 or normalized[0] != _norm_path(str(expected)):
            errors.append(
                f"--add-dir must name exactly the snapshot root {str(expected)!r}; "
                f"got {add_dirs!r}"
            )
        if str(expected) not in prompt:
            errors.append("prompt does not name the snapshot root")

    system_values = _option_values(argv, "--append-system-prompt")
    if not system_values:
        errors.append("missing --append-system-prompt")
    else:
        system_text = "\n".join(system_values).lower()
        for part in REQUIRED_SYSTEM_PARTS:
            if part.lower() not in system_text:
                errors.append(f"system prompt is missing {part!r}")

    lowered_prompt = prompt.lower()
    for part in REQUIRED_PROMPT_PARTS:
        if part.lower() not in lowered_prompt:
            errors.append(f"prompt is missing {part!r}")

    return errors


def _write_log(
    argv: list[str], prompt: str, mode: str, errors: list[str]
) -> None:
    raw = os.environ.get(ENV_FAKE_LOG)
    if not raw or not raw.strip():
        return
    expected = _expected_snapshot()
    payload = {
        "argv": argv,
        "prompt": prompt,
        "cwd": os.getcwd(),
        "mode": mode,
        "invariant_errors": errors,
        "snapshot": str(expected) if expected is not None else None,
    }
    path = Path(raw)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as error:  # pragma: no cover - only on a broken test setup
        print(f"fake_claude: could not write invocation log: {error}", file=sys.stderr)


def _load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def _workdir() -> Path:
    return Path(os.environ.get("ROUNDWEFT_WORKDIR") or Path.cwd())


def _build_audit() -> dict[str, Any]:
    """Build a complete, schema-valid audit record from the handoff draft."""

    workdir = _workdir()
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
        raise ValueError("fake_claude requires a protocol with at least one effect")
    with_evidence = [
        effect for effect in effects if effect.get("requires_evidence", True)
    ]
    chosen = next(
        (
            effect["id"]
            for effect in with_evidence
            if effect.get("id") == "expand"
        ),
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
        threads = [{"id": "T-adapter", "name": "Audited thread"}]
    thread_id = threads[0]["id"]

    claims: list[dict[str, Any]] = []
    rounds: list[dict[str, Any]] = []
    for round_id in base["envelope"]["round_ids"]:
        claim_id = f"C-adapter-{round_id}"
        claims.append(
            {
                "id": claim_id,
                "thread_id": thread_id,
                "statement": f"Fake adapter claim recorded for round {round_id}.",
            }
        )
        rounds.append(
            {
                "id": round_id,
                "title": f"Fake Claude test-double reading of round {round_id}",
                "summary": (
                    "The fake Claude test double inspected the handoff and recorded "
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
                        "note": "The fake test double introduced a claim to exercise the adapter workflow.",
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


def _write_wrapper(
    result: Any, *, is_error: bool = False, subtype: str = "success"
) -> None:
    wrapper = {
        "type": "result",
        "subtype": subtype,
        "is_error": is_error,
        "result": result,
        "session_id": "fake-claude-test-double",
        "total_cost_usd": 0,
        "usage": {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        },
    }
    sys.stdout.write(json.dumps(wrapper, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _audit_json() -> str:
    return json.dumps(_build_audit(), ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None) -> int:
    # Claude Code emits UTF-8 JSON regardless of the Windows console code page.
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
            "fake_claude: invocation does not satisfy the expected read-only "
            "adapter contract:",
            file=sys.stderr,
        )
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 2

    if mode == "ok":
        _write_wrapper(_audit_json())
        return 0
    if mode == "fenced":
        _write_wrapper("```json\n" + _audit_json() + "\n```")
        return 0
    if mode == "prose":
        _write_wrapper(
            "Here is the audit record:\n\n" + _audit_json() + "\n\nEnd of record."
        )
        return 0
    if mode == "dict":
        _write_wrapper(_build_audit())
        return 0
    if mode == "wrapper-noise":
        print("fake_claude: warming up before emitting the result wrapper", flush=True)
        _write_wrapper(_audit_json())
        return 0
    if mode == "is-error":
        _write_wrapper(
            "simulated Claude Code error: not logged in; run `claude auth login` "
            "or configure an API key.",
            is_error=True,
            subtype="error_during_execution",
        )
        return 0
    if mode == "auth-error":
        # Mirrors the real CLI shape the adapter may see: an is_error wrapper on
        # stdout together with a nonzero exit code.
        _write_wrapper(
            "Claude Code can't use your Claude subscription for this organization "
            "(oauth_not_allowed_for_organization). Run `claude auth login` with an "
            "eligible account or configure an API key.",
            is_error=True,
            subtype="error_during_execution",
        )
        return 1
    if mode == "exit-error":
        print(
            "fake_claude: simulated CLI failure (exit code 3)",
            file=sys.stderr,
        )
        # A valid-looking wrapper on stdout must not rescue a nonzero exit.
        _write_wrapper({"ok": True})
        return 3
    if mode == "empty":
        return 0
    if mode == "no-result":
        sys.stdout.write(
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "session_id": "fake-claude-test-double",
                }
            )
            + "\n"
        )
        sys.stdout.flush()
        return 0
    if mode == "invalid-wrapper":
        sys.stdout.write("fake_claude: this is not JSON\n")
        sys.stdout.flush()
        return 0
    if mode == "invalid-json":
        _write_wrapper("{this is not valid JSON for an audit record")
        return 0
    if mode == "array":
        _write_wrapper(json.dumps([_build_audit()], ensure_ascii=False))
        return 0
    if mode == "text":
        _write_wrapper(
            "AUDIT_FAILED: the fake test double was asked to return plain text "
            "instead of a record."
        )
        return 0
    if mode == "bare":
        sys.stdout.write(_audit_json() + "\n")
        sys.stdout.flush()
        return 0
    if mode == "bad-schema":
        audit = _build_audit()
        if audit["rounds"]:
            audit["rounds"][0]["primary_effect"] = "not-an-effect"
        _write_wrapper(json.dumps(audit, ensure_ascii=False, indent=2))
        return 0

    print(f"fake_claude: unknown {ENV_FAKE_MODE} value {mode!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
