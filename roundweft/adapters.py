"""Registry of external agent adapters for Roundweft auditors.

An adapter is an external runner command for :func:`roundweft.handoff.run_audit`:
it asks a separate-context agent CLI to draft the incoming audit record, and
Roundweft validates and imports the result. No model or credentials are bundled,
and this module never launches anything or makes a network call.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from . import agent_adapter as _agent_adapter

ADAPTERS: dict[str, dict[str, Any]] = {
    "claude-code": {
        "name": "claude-code",
        "label": "Claude Code",
        "description": (
            "Run a separate-context, read-only Claude Code CLI session to draft "
            "the incoming audit record; Roundweft validates and imports it."
        ),
        "requires": (
            "Claude Code CLI installed and authenticated (or configured with an "
            "API key); the adapter launches it and does not bundle a model."
        ),
        "install_hint": (
            "Install Claude Code and authenticate it (or configure an API key); "
            "alternatively set ROUNDWEFT_CLAUDE_BIN to the executable or "
            "ROUNDWEFT_CLAUDE_COMMAND to a JSON argv list."
        ),
        "docs": "docs/agent-adapters.md",
    },
    "codex": {
        "name": "codex",
        "label": "Codex CLI",
        "description": (
            "Run a separate-context, read-only Codex CLI exec session to draft the "
            "incoming audit record; Roundweft validates and imports it."
        ),
        "requires": (
            "OpenAI Codex CLI installed and signed in with ChatGPT or configured "
            "with an API key; the adapter launches it and does not bundle a model."
        ),
        "install_hint": (
            "Install Codex CLI and sign in (`codex login`, or configure an API key), "
            "or set ROUNDWEFT_CODEX_BIN to the executable / ROUNDWEFT_CODEX_COMMAND "
            "to a JSON argv list. A source checkout may also use build/agents."
        ),
        "docs": "docs/agent-adapters.md",
    },
    "gemini": {
        "name": "gemini",
        "label": "Gemini CLI",
        "description": (
            "Run a separate-context Gemini CLI plan-mode (read-only) session to "
            "draft the incoming audit record; Roundweft validates and imports it."
        ),
        "requires": (
            "Google Gemini CLI installed and authenticated (GEMINI_API_KEY, Google "
            "sign-in, or Vertex AI credentials); the adapter launches it and does "
            "not bundle a model."
        ),
        "install_hint": (
            "Install Gemini CLI (`npm install -g @google/gemini-cli`), configure "
            "GEMINI_API_KEY or Vertex AI credentials, or set ROUNDWEFT_GEMINI_BIN / "
            "ROUNDWEFT_GEMINI_COMMAND. A source checkout may also use build/agents."
        ),
        "docs": "docs/agent-adapters.md",
    },
    "deepseek-harness": {
        "name": "deepseek-harness",
        "label": "DeepSeek Harness (headless)",
        "description": (
            "Run a separate-context DeepSeek Harness headless session in read-only "
            "mode to draft the incoming audit record; Roundweft validates and "
            "imports it."
        ),
        "requires": (
            "DeepSeek Harness installed with a headless profile and credentials "
            "(DEEPSEEK_API_KEY or stored account authentication); the adapter "
            "launches the dsh CLI and does not bundle a model."
        ),
        "install_hint": (
            "Install DeepSeek Harness and configure headless authentication, then "
            "set ROUNDWEFT_DSH_BIN or ROUNDWEFT_DSH_COMMAND; on Windows desktop "
            "installs, DSH_INSTALL_DIR can be used to derive the launcher."
        ),
        "docs": "docs/agent-adapters.md",
    },
}


def get_adapter(name: str) -> dict[str, Any]:
    """Return a copy of the registry metadata for ``name``."""

    if not isinstance(name, str) or name not in ADAPTERS:
        available = ", ".join(sorted(ADAPTERS))
        raise ValueError(
            f"unknown agent adapter {name!r}; available agent adapters: {available}"
        )
    return dict(ADAPTERS[name])


def adapter_command(name: str) -> list[str]:
    """Return the external runner command for ``name``.

    The command uses this interpreter and the absolute path of the standalone
    :mod:`roundweft.agent_adapter` script. It therefore works when ``run_audit``
    changes the working directory to a task workdir and Roundweft is being run
    from a source checkout without being installed.
    """

    get_adapter(name)
    script = Path(__file__).resolve().with_name("agent_adapter.py")
    return [sys.executable, str(script), name]


def _adapter_availability(name: str) -> dict[str, Any]:
    launch = _agent_adapter.agent_launch(name)
    return {
        "available": launch.available,
        "command": launch.executable,
        "source": launch.source,
        "detail": launch.detail,
    }


def available_adapters() -> dict[str, dict[str, Any]]:
    """Return registry metadata plus availability for every known adapter.

    Availability only checks the local environment: environment overrides,
    ``PATH`` lookup, and file existence. It does not run the CLI, check login or
    API credentials, or make a network call. Each entry merges the metadata
    keys from :data:`ADAPTERS` with:

    ``available``
        Whether a command (or override) was found.
    ``command``
        The resolved executable path or first command token, or ``None``.
    ``source``
        The adapter's ``ROUNDWEFT_*_COMMAND`` or ``ROUNDWEFT_*_BIN`` variable,
        ``"PATH"``, ``"REPO_LOCAL"`` (a checkout's ``build/agents`` fallback),
        or ``"DSH_INSTALL_DIR"``. With ``available=False`` it names the source
        that failed, such as ``"PATH"`` or an invalid override variable.
    ``detail``
        A human-readable explanation, including what to install or set when
        unavailable.
    """

    entries: dict[str, dict[str, Any]] = {}
    for name in ADAPTERS:
        entry = get_adapter(name)
        entry.update(_adapter_availability(name))
        entries[name] = entry
    return entries
