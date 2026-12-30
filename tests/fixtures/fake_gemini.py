"""A deterministic fake Gemini CLI used only by the test suite.

This is a test double, not an auditor, and is never used automatically in
production. It mimics the part of Gemini CLI that Roundweft's ``gemini`` adapter
relies on: a non-interactive ``-p`` invocation with the full brief on stdin,
plan approval mode, ``--output-format json``, and a response/error wrapper.

The fake asserts the expected read-only/independence contract, records each
invocation when ``ROUNDWEFT_FAKE_GEMINI_LOG`` is set, and can simulate failure
modes through ``ROUNDWEFT_FAKE_GEMINI_MODE``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

ENV_FAKE_MODE = "ROUNDWEFT_FAKE_GEMINI_MODE"
ENV_FAKE_LOG = "ROUNDWEFT_FAKE_GEMINI_LOG"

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

    formats = _option_values(argv, "--output-format", "-o")
    if formats != ["json"]:
        errors.append(f"--output-format must be ['json']; got {formats!r}")
    if not _has_flag(argv, "--skip-trust"):
        errors.append("missing --skip-trust")

    modes = _option_values(argv, "--approval-mode")
    if modes != ["plan"]:
        errors.append(
            f"--approval-mode must be ['plan'] (read-only mode); got {modes!r}"
        )
    for token in argv:
        if (
            token in {"--yolo", "-y", "--prompt-interactive", "-i", "--resume", "-r",
                      "--session-file", "--session-id"}
            or token.startswith("--prompt-interactive=")
            or token.startswith("--resume=")
        ):
            errors.append(f"forbidden Gemini argument: {token}")

    dirs: list[str] = []
    for value in _option_values(argv, "--include-directories"):
        dirs.extend(item for item in value.split(",") if item)
    expected_snapshot = _expected_snapshot()
    expected_workdir = _expected_workdir()
    if expected_snapshot is None:
        errors.append(
            "snapshot root could not be determined from ROUNDWEFT_SNAPSHOT or request.json"
        )
    else:
        normalized_dirs = [_norm_path(item) for item in dirs]
        if normalized_dirs != [_norm_path(str(expected_snapshot))]:
            errors.append(
                "--include-directories must name exactly the snapshot root "
                f"{str(expected_snapshot)!r}; got {dirs!r}"
            )
        if str(expected_snapshot) not in prompt:
            errors.append("prompt does not name the snapshot root")
    if str(expected_workdir) not in prompt:
        errors.append("prompt does not name the task workdir")

    prompts = _option_values(argv, "-p", "--prompt")
    if len(prompts) != 1 or not prompts[0].strip():
        errors.append(f"expected exactly one non-empty -p/--prompt value; got {prompts!r}")
    else:
        short = prompts[0].lower()
        for part in ("roundweft", "auditor", "json"):
            if part not in short:
                errors.append(f"-p/--prompt is missing {part!r}")
    if _has_flag(argv, "--prompt-interactive", "-i"):
        errors.append("prompt-interactive mode must not be used")

    model_values = _option_values(argv, "--model", "-m")
    if len(model_values) > 1 or (model_values and not model_values[0].strip()):
        errors.append(f"invalid --model values: {model_values!r}")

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
        print(f"fake_gemini: could not write invocation log: {error}", file=sys.stderr)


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
        raise ValueError("fake_gemini requires a protocol with at least one effect")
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
        threads = [{"id": "T-gemini-fake", "name": "Audited thread"}]
    thread_id = threads[0]["id"]

    claims: list[dict[str, Any]] = []
    rounds: list[dict[str, Any]] = []
    for round_id in base["envelope"]["round_ids"]:
        claim_id = f"C-gemini-{round_id}"
        claims.append(
            {
                "id": claim_id,
                "thread_id": thread_id,
                "statement": f"Fake Gemini claim recorded for round {round_id}.",
            }
        )
        rounds.append(
            {
                "id": round_id,
                "title": f"Fake Gemini test-double reading of round {round_id}",
                "summary": (
                    "The fake Gemini test double inspected the handoff and recorded "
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
                        "note": "The fake test double introduced a claim to exercise the Gemini adapter workflow.",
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


def _write_wrapper(response: Any = "", error: Any = None) -> None:
    payload: dict[str, Any] = {
        "response": response,
        "stats": {"models": {}, "tools": {"totalCalls": 0}},
    }
    if error is not None:
        payload["error"] = error
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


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
            "fake_gemini: invocation does not satisfy the expected read-only "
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
        print("fake_gemini: warning: simulated startup diagnostic", flush=True)
        _write_wrapper(_audit_json())
        return 0
    if mode == "error-exit0":
        _write_wrapper(
            "",
            {
                "type": "policy",
                "message": "simulated quota exceeded for the Gemini API key",
            },
        )
        return 0
    if mode == "auth-error":
        _write_wrapper(
            "",
            {
                "type": "api_error",
                "message": "simulated auth failure: invalid GEMINI_API_KEY",
            },
        )
        return 1
    if mode == "exit-error":
        print("fake_gemini: simulated CLI failure", file=sys.stderr)
        return 2
    if mode == "empty":
        return 0
    if mode == "missing-response":
        sys.stdout.write(
            json.dumps({"stats": {"models": {}, "tools": {"totalCalls": 0}}}) + "\n"
        )
        sys.stdout.flush()
        return 0
    if mode == "empty-response":
        _write_wrapper("")
        return 0
    if mode == "invalid-wrapper":
        sys.stdout.write("fake_gemini: this is not JSON\n")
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
    if mode == "bad-schema":
        audit = _build_audit()
        if audit["rounds"]:
            audit["rounds"][0]["primary_effect"] = "not-an-effect"
        _write_wrapper(json.dumps(audit, ensure_ascii=False, indent=2))
        return 0

    print(f"fake_gemini: unknown {ENV_FAKE_MODE} value {mode!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
