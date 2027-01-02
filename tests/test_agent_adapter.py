"""Tests for the built-in agent adapters (Claude Code, Codex, Gemini, DSH).

All runs use the deterministic fixtures under tests/fixtures/. No real agent CLI,
live model call, or network request is made by this test module.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from roundweft import adapters, agent_adapter, handoff
from roundweft.handoff import HandoffError, build_brief, run_audit
from roundweft.pack import pack_project
from roundweft.scaffold import build_initial_dataset
from roundweft.schema import validate_dataset
from tests.fixtures import fake_claude, fake_codex, fake_dsh, fake_gemini

ROOT = Path(__file__).resolve().parents[1]
ADAPTER_SCRIPT = ROOT / "roundweft" / "agent_adapter.py"
FAKE_CLAUDE = ROOT / "tests" / "fixtures" / "fake_claude.py"
FAKE_CODEX = ROOT / "tests" / "fixtures" / "fake_codex.py"
FAKE_GEMINI = ROOT / "tests" / "fixtures" / "fake_gemini.py"
FAKE_DSH = ROOT / "tests" / "fixtures" / "fake_dsh.py"
ADAPTER_NAME = "claude-code"
READ_ONLY_TOOLS = {"Read", "Glob", "Grep"}

NEW_ADAPTER_CONFIG = {
    "codex": {
        "fake": fake_codex,
        "script": FAKE_CODEX,
        "command_env": agent_adapter.ENV_CODEX_COMMAND,
        "bin_env": agent_adapter.ENV_CODEX_BIN,
        "model_env": agent_adapter.ENV_CODEX_MODEL,
        "display": "Codex CLI",
    },
    "gemini": {
        "fake": fake_gemini,
        "script": FAKE_GEMINI,
        "command_env": agent_adapter.ENV_GEMINI_COMMAND,
        "bin_env": agent_adapter.ENV_GEMINI_BIN,
        "model_env": agent_adapter.ENV_GEMINI_MODEL,
        "display": "Gemini CLI",
    },
    "deepseek-harness": {
        "fake": fake_dsh,
        "script": FAKE_DSH,
        "command_env": agent_adapter.ENV_DSH_COMMAND,
        "bin_env": agent_adapter.ENV_DSH_BIN,
        "model_env": None,
        "display": "DeepSeek Harness",
    },
}

COMMON_AGENT_PROMPT_PARTS = (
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

ADAPTER_ENV_PREFIXES = (
    "ROUNDWEFT_CLAUDE_",
    "ROUNDWEFT_CODEX_",
    "ROUNDWEFT_GEMINI_",
    "ROUNDWEFT_DSH_",
    "ROUNDWEFT_FAKE_",
)


@contextmanager
def patched_adapter_env(**values):
    """Patch os.environ, removing ambient adapter configuration and local agents."""

    no_local_agents = Path(tempfile.gettempdir()) / "roundweft-test-no-build-agents"
    with mock.patch.object(
        agent_adapter, "REPO_LOCAL_AGENTS_DIR", no_local_agents
    ), mock.patch.dict(os.environ, {}, clear=False):
        for key in list(os.environ):
            if key.startswith(ADAPTER_ENV_PREFIXES):
                os.environ.pop(key, None)
        os.environ.pop("DSH_INSTALL_DIR", None)
        os.environ["ROUNDWEFT_RUNNER_ENV"] = ",".join(
            key for key in values if key.startswith("ROUNDWEFT_FAKE_")
        )
        os.environ.update({key: str(value) for key, value in values.items()})
        yield


def make_research(root: Path) -> Path:
    research = root / "research"
    (research / "notes").mkdir(parents=True)
    (research / "notes" / "round-01.md").write_text(
        "# Round 1\n\nInitial evidence.\n", encoding="utf-8"
    )
    (research / "results.csv").write_text(
        "metric,value\naccuracy,0.72\n", encoding="utf-8"
    )
    return research


def make_draft() -> dict:
    return build_initial_dataset(
        "demo",
        "Demo",
        envelope_id="env-a",
        round_sources=[
            {"id": "01", "paths": ["notes/round-01.md"], "note": "Opening notes."},
            {"id": "02", "paths": ["results.csv"], "note": "Result table."},
        ],
    )


def option_value(argv: list[str], flag: str) -> str:
    return argv[argv.index(flag) + 1]


def assert_read_only_command(test: unittest.TestCase, argv: list[str], snapshot: str):
    """Assert the adapter's read-only, non-interactive Claude Code command."""

    test.assertIn("-p", argv)
    test.assertEqual(option_value(argv, "--output-format"), "json")
    for flag in (
        "--no-session-persistence",
        "--safe-mode",
        "--restricted",
        "--strict-mcp-config",
    ):
        test.assertIn(flag, argv)
    test.assertEqual(option_value(argv, "--permission-mode"), "dontAsk")
    test.assertEqual(option_value(argv, "--permission-prompts"), "none")

    tools = set(option_value(argv, "--tools").replace(",", " ").split())
    allowed = set(option_value(argv, "--allowedTools").replace(",", " ").split())
    test.assertEqual(tools, READ_ONLY_TOOLS)
    test.assertEqual(allowed, READ_ONLY_TOOLS)
    for forbidden in (
        "Bash",
        "PowerShell",
        "Write",
        "Edit",
        "NotebookEdit",
        "WebFetch",
        "WebSearch",
        "Task",
    ):
        test.assertNotIn(forbidden, tools)
        test.assertNotIn(forbidden, allowed)

    test.assertEqual(option_value(argv, "--add-dir"), snapshot)
    system_prompt = option_value(argv, "--append-system-prompt")
    test.assertIn("independent auditor", system_prompt)
    test.assertIn("read-only", system_prompt)
    test.assertIn("JSON object", system_prompt)
    test.assertIn("AUDIT_FAILED", system_prompt)

    joined = " ".join(argv)
    test.assertNotIn("bypassPermissions", joined)
    test.assertNotIn("dangerously-skip-permissions", joined)
    for forbidden_flag in (
        "--allow-dangerously-skip-permissions",
        "--continue",
        "-c",
        "--resume",
        "-r",
        "--fork-session",
    ):
        test.assertNotIn(forbidden_flag, argv)
    # The full task prompt is sent on stdin, not exposed as a positional argument.
    test.assertFalse(
        any("You are the separate-context auditor for a Roundweft handoff" in part for part in argv)
    )


class EnvNameSyncTests(unittest.TestCase):
    def test_adapter_task_env_names_match_handoff_contract(self):
        for name in (
            "ENV_TASK",
            "ENV_REQUEST",
            "ENV_BASE",
            "ENV_MANIFEST",
            "ENV_SNAPSHOT",
            "ENV_OUTPUT",
            "ENV_WORKDIR",
        ):
            self.assertEqual(
                getattr(agent_adapter, name),
                getattr(handoff, name),
                name,
            )

    def test_adapter_command_is_a_standalone_script_invocation(self):
        command = adapters.adapter_command(ADAPTER_NAME)
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(Path(command[1]).resolve(), ADAPTER_SCRIPT.resolve())
        self.assertEqual(command[2:], [ADAPTER_NAME])
        self.assertNotIn("-m", command)

    def test_adapter_script_has_no_package_relative_imports(self):
        source = ADAPTER_SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("from .", source)
        self.assertNotIn("import roundweft", source)


class AdapterRegistryTests(unittest.TestCase):
    def test_registry_metadata_and_unknown_adapter_errors(self):
        self.assertIn(ADAPTER_NAME, adapters.ADAPTERS)
        metadata = adapters.ADAPTERS[ADAPTER_NAME]
        self.assertEqual(metadata["label"], "Claude Code")
        self.assertTrue(metadata["description"].strip())
        self.assertIn("authenticated", metadata["requires"])
        self.assertIn("ROUNDWEFT_CLAUDE_BIN", metadata["install_hint"])

        with self.assertRaises(ValueError) as caught:
            adapters.get_adapter("does-not-exist")
        self.assertIn("unknown agent adapter", str(caught.exception))
        self.assertIn(ADAPTER_NAME, str(caught.exception))

        with self.assertRaises(ValueError):
            adapters.adapter_command("does-not-exist")

    def test_get_adapter_returns_a_copy(self):
        metadata = adapters.get_adapter(ADAPTER_NAME)
        metadata["label"] = "mutated"
        self.assertEqual(adapters.ADAPTERS[ADAPTER_NAME]["label"], "Claude Code")
        self.assertEqual(adapters.get_adapter(ADAPTER_NAME)["label"], "Claude Code")

    def test_available_adapters_detects_claude_on_path(self):
        fake_path = str(Path(tempfile.gettempdir()) / "tools" / "claude")
        def which_side_effect(name):
            return fake_path if name == "claude" else None

        with patched_adapter_env():
            with mock.patch.object(
                agent_adapter.shutil, "which", side_effect=which_side_effect
            ) as which:
                entries = adapters.available_adapters()
        self.assertEqual(
            [
                mock.call("claude"),
                mock.call("codex"),
                mock.call("gemini"),
                mock.call("dsh"),
            ],
            which.call_args_list,
        )
        entry = entries[ADAPTER_NAME]
        self.assertTrue(entry["available"])
        self.assertEqual(entry["command"], fake_path)
        self.assertEqual(entry["source"], "PATH")
        self.assertIn(fake_path, entry["detail"])
        self.assertEqual(entry["label"], "Claude Code")
        self.assertIn("description", entry)
        self.assertIn("requires", entry)
        self.assertIn("install_hint", entry)
        for other in ("codex", "gemini", "deepseek-harness"):
            self.assertFalse(entries[other]["available"], other)

    def test_available_adapters_reports_missing_cli_without_running_it(self):
        with patched_adapter_env():
            with mock.patch.object(agent_adapter.shutil, "which", return_value=None):
                with mock.patch.object(
                    agent_adapter.subprocess,
                    "run",
                    side_effect=AssertionError("availability must not run claude"),
                ):
                    entries = adapters.available_adapters()
        entry = entries[ADAPTER_NAME]
        self.assertFalse(entry["available"])
        self.assertIsNone(entry["command"])
        self.assertEqual(entry["source"], "PATH")
        self.assertIn("not found on PATH", entry["detail"])
        self.assertIn("ROUNDWEFT_CLAUDE_BIN", entry["detail"])
        for name in ("codex", "gemini", "deepseek-harness"):
            self.assertFalse(entries[name]["available"], name)

    def test_bin_override_is_used_and_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_bin = root / "claude-fake.exe"
            fake_bin.write_text("not a real executable\n", encoding="ascii")
            if os.name != "nt":
                fake_bin.chmod(0o755)

            with patched_adapter_env(ROUNDWEFT_CLAUDE_BIN=str(fake_bin)):
                entries = adapters.available_adapters()
            entry = entries[ADAPTER_NAME]
            self.assertTrue(entry["available"])
            self.assertEqual(Path(entry["command"]).resolve(), fake_bin.resolve())
            self.assertEqual(entry["source"], "ROUNDWEFT_CLAUDE_BIN")
            self.assertIn("ROUNDWEFT_CLAUDE_BIN", entry["detail"])

            missing = root / "missing" / "claude.exe"
            with patched_adapter_env(ROUNDWEFT_CLAUDE_BIN=str(missing)):
                entries = adapters.available_adapters()
            entry = entries[ADAPTER_NAME]
            self.assertFalse(entry["available"])
            self.assertIsNone(entry["command"])
            self.assertEqual(entry["source"], "ROUNDWEFT_CLAUDE_BIN")
            self.assertIn("not found", entry["detail"])
            self.assertIn(str(missing), entry["detail"])

    def test_command_override_wins_over_bin_and_validates_json(self):
        command = json.dumps([sys.executable, str(FAKE_CLAUDE)])
        missing = "/definitely/not/a/real/claude"
        with patched_adapter_env(
            ROUNDWEFT_CLAUDE_COMMAND=command, ROUNDWEFT_CLAUDE_BIN=missing
        ):
            entries = adapters.available_adapters()
        entry = entries[ADAPTER_NAME]
        self.assertTrue(entry["available"])
        self.assertEqual(entry["command"], sys.executable)
        self.assertEqual(entry["source"], "ROUNDWEFT_CLAUDE_COMMAND")

        for bad in ("{not json", json.dumps([]), json.dumps(["claude", 3])):
            with self.subTest(bad=bad):
                with patched_adapter_env(ROUNDWEFT_CLAUDE_COMMAND=bad):
                    entry = adapters.available_adapters()[ADAPTER_NAME]
                self.assertFalse(entry["available"])
                self.assertIsNone(entry["command"])
                self.assertEqual(entry["source"], "ROUNDWEFT_CLAUDE_COMMAND")
                self.assertIn("ROUNDWEFT_CLAUDE_COMMAND", entry["detail"])

    def test_empty_overrides_are_treated_as_unset(self):
        with patched_adapter_env(
            ROUNDWEFT_CLAUDE_COMMAND="  ", ROUNDWEFT_CLAUDE_BIN=""
        ):
            with mock.patch.object(agent_adapter.shutil, "which", return_value=None):
                entry = adapters.available_adapters()[ADAPTER_NAME]
        self.assertFalse(entry["available"])
        self.assertEqual(entry["source"], "PATH")

    @unittest.skipUnless(os.name == "nt", "Windows shim handling only")
    def test_windows_shim_prefers_sibling_native_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shim = root / "npm" / "claude.CMD"
            shim.parent.mkdir(parents=True)
            shim.write_text("@echo off\r\n", encoding="ascii")
            native = (
                shim.parent
                / "node_modules"
                / "@anthropic-ai"
                / "claude-code"
                / "bin"
                / "claude.exe"
            )
            native.parent.mkdir(parents=True)
            native.write_text("fake native executable placeholder\n", encoding="ascii")

            launch = agent_adapter.claude_launch(
                {"ROUNDWEFT_CLAUDE_BIN": str(shim), "COMSPEC": "C:\\Windows\\cmd.exe"}
            )
            self.assertTrue(launch.available)
            self.assertEqual(Path(launch.executable), native.resolve())
            self.assertEqual(launch.prefix, (str(native.resolve()),))
            self.assertIsNone(launch.batch_script)
            self.assertIn("native executable", launch.detail)

            with patched_adapter_env(ROUNDWEFT_CLAUDE_BIN=str(shim)):
                entry = adapters.available_adapters()[ADAPTER_NAME]
            self.assertTrue(entry["available"])
            self.assertEqual(Path(entry["command"]), native.resolve())

    @unittest.skipUnless(os.name == "nt", "Windows shim fallback only")
    def test_windows_shim_falls_back_to_cmd_without_sibling_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shim = root / "claude.CMD"
            shim.write_text("@echo off\r\n", encoding="ascii")
            comspec = "C:\\Windows\\System32\\cmd.exe"
            launch = agent_adapter.claude_launch(
                {"ROUNDWEFT_CLAUDE_BIN": str(shim), "COMSPEC": comspec}
            )
            self.assertTrue(launch.available)
            self.assertEqual(launch.prefix, (comspec, "/d", "/s", "/c"))
            self.assertEqual(launch.batch_script, str(shim))
            self.assertEqual(Path(launch.executable), shim.resolve())
            self.assertIn("cmd.exe /d /s /c", launch.detail)

            command = agent_adapter.build_claude_command(launch, root / "snapshot", {})
            self.assertEqual(command[:5], [comspec, "/d", "/s", "/c", str(shim)])


class ClaudeCommandTests(unittest.TestCase):
    def _launch(self) -> agent_adapter.ClaudeLaunch:
        return agent_adapter.ClaudeLaunch(
            True, "claude", "PATH", "test launch", ("claude",), None
        )

    def test_default_command_is_read_only_non_interactive_and_has_no_optional_limits(
        self,
    ):
        snapshot = Path(tempfile.gettempdir()) / "rw snapshot" / "snap"
        command = agent_adapter.build_claude_command(self._launch(), snapshot, {})
        self.assertEqual(command[0], "claude")
        assert_read_only_command(self, command, str(snapshot))
        for flag in ("--model", "--max-turns", "--max-budget-usd"):
            self.assertNotIn(flag, command)
        self.assertNotIn("", command)

    def test_model_max_turns_and_budget_are_forwarded_from_env(self):
        snapshot = Path(tempfile.gettempdir()) / "snap"
        env = {
            agent_adapter.ENV_CLAUDE_MODEL: "sonnet",
            agent_adapter.ENV_CLAUDE_MAX_TURNS: "7",
            agent_adapter.ENV_CLAUDE_BUDGET_USD: "1.25",
        }
        command = agent_adapter.build_claude_command(self._launch(), snapshot, env)
        self.assertEqual(option_value(command, "--model"), "sonnet")
        self.assertEqual(option_value(command, "--max-turns"), "7")
        self.assertEqual(option_value(command, "--max-budget-usd"), "1.25")
        assert_read_only_command(self, command, str(snapshot))

    def test_empty_optional_values_are_ignored(self):
        snapshot = Path(tempfile.gettempdir()) / "snap"
        env = {
            agent_adapter.ENV_CLAUDE_MODEL: "  ",
            agent_adapter.ENV_CLAUDE_MAX_TURNS: "",
            agent_adapter.ENV_CLAUDE_BUDGET_USD: " ",
        }
        command = agent_adapter.build_claude_command(self._launch(), snapshot, env)
        for flag in ("--model", "--max-turns", "--max-budget-usd"):
            self.assertNotIn(flag, command)

    def test_invalid_limits_are_rejected_with_actionable_messages(self):
        snapshot = Path(tempfile.gettempdir()) / "snap"
        cases = (
            (agent_adapter.ENV_CLAUDE_MAX_TURNS, "0", "positive integer"),
            (agent_adapter.ENV_CLAUDE_MAX_TURNS, "-1", "positive integer"),
            (agent_adapter.ENV_CLAUDE_MAX_TURNS, "1.5", "positive integer"),
            (agent_adapter.ENV_CLAUDE_MAX_TURNS, "many", "positive integer"),
            (agent_adapter.ENV_CLAUDE_BUDGET_USD, "0", "positive decimal"),
            (agent_adapter.ENV_CLAUDE_BUDGET_USD, "-2", "positive decimal"),
            (agent_adapter.ENV_CLAUDE_BUDGET_USD, "abc", "positive decimal"),
            (agent_adapter.ENV_CLAUDE_BUDGET_USD, "nan", "positive decimal"),
            (agent_adapter.ENV_CLAUDE_BUDGET_USD, "Infinity", "positive decimal"),
            (agent_adapter.ENV_CLAUDE_MODEL, "-sonnet", "must not start"),
            (agent_adapter.ENV_CLAUDE_MODEL, "sonnet\n--dangerously-skip-permissions", "single-line"),
        )
        for name, value, needle in cases:
            with self.subTest(name=name, value=value):
                with self.assertRaises(agent_adapter.AdapterError) as caught:
                    agent_adapter.build_claude_command(
                        self._launch(), snapshot, {name: value}
                    )
                self.assertIn(needle, str(caught.exception))

    def test_special_characters_stay_single_argv_items(self):
        snapshot = Path(tempfile.gettempdir()) / "snap shot; echo injected & more"
        model = "sonnet; echo injected"
        command = agent_adapter.build_claude_command(
            self._launch(), snapshot, {agent_adapter.ENV_CLAUDE_MODEL: model}
        )
        self.assertEqual(option_value(command, "--add-dir"), str(snapshot))
        self.assertEqual(option_value(command, "--model"), model)
        self.assertTrue(all(isinstance(part, str) for part in command))
        assert_read_only_command(self, command, str(snapshot))

    def test_unavailable_launch_cannot_build_a_command(self):
        launch = agent_adapter.ClaudeLaunch(
            False, None, "PATH", "Claude Code CLI ('claude') was not found on PATH"
        )
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.build_claude_command(launch, Path("snap"), {})
        self.assertIn("not available", str(caught.exception))

    def test_prompt_names_handoff_files_paths_and_json_only_contract(self):
        task_dir = Path(tempfile.gettempdir()) / "task dir"
        snapshot_dir = Path(tempfile.gettempdir()) / "snap shot"
        prompt = agent_adapter.build_auditor_prompt(
            task_path=task_dir / "TASK.md",
            request_path=task_dir / "request.json",
            base_path=task_dir / "base-audit.json",
            manifest_path=task_dir / "snapshot-manifest.json",
            snapshot_root=snapshot_dir,
            workdir=task_dir,
        )
        for needle in (
            "TASK.md",
            "request.json",
            "base-audit.json",
            "snapshot-manifest.json",
            str(task_dir / "TASK.md"),
            str(snapshot_dir),
            str(snapshot_dir / "files"),
            "Read, Glob, and Grep",
            "use the web",
            "JSON object",
            "Markdown",
            "ai_draft",
            "incoming.json",
            "AUDIT_FAILED",
            "Do not",
        ):
            self.assertIn(needle, prompt)
        self.assertNotIn("results.csv", prompt)
        self.assertNotIn("accuracy,0.72", prompt)
        self.assertIn("do not fabricate", prompt)


class ClaudeOutputParsingTests(unittest.TestCase):
    def setUp(self):
        self.audit = {
            "schema_version": "0.7",
            "project": {"id": "demo", "title": "Demo"},
            "review": {"status": "ai_draft"},
            "rounds": [],
        }

    def _wrapper(self, result, *, is_error=False, subtype="success"):
        return json.dumps(
            {
                "type": "result",
                "subtype": subtype,
                "is_error": is_error,
                "result": result,
                "session_id": "test-session",
            }
        )

    def test_extracts_exact_fenced_dict_and_prose_wrapped_objects(self):
        dumped = json.dumps(self.audit)
        result_strings = (
            dumped,
            "```json\n" + json.dumps(self.audit, indent=2) + "\n```",
            "```\n" + dumped + "\n```",
            "Here is the audit record:\n\n" + dumped + "\n\nEnd of record.",
            "```json\n" + dumped + "\n```\nTrailing note.",
        )
        for result in result_strings:
            with self.subTest(result=result[:40]):
                parsed = agent_adapter.parse_claude_output(self._wrapper(result))
                self.assertEqual(parsed, self.audit)

        # A JSON object already present as the wrapper's result value is accepted.
        self.assertEqual(
            agent_adapter.parse_claude_output(self._wrapper(self.audit)),
            self.audit,
        )

    def test_largest_top_level_object_wins_over_small_prose_objects(self):
        result = (
            'Configuration: {"model": "sonnet"}\n\nAudit:\n'
            + json.dumps(self.audit)
            + "\nDone."
        )
        self.assertEqual(
            agent_adapter.parse_claude_output(self._wrapper(result)), self.audit
        )

    def test_braces_inside_strings_do_not_confuse_the_scanner(self):
        audit = dict(self.audit)
        audit["note"] = 'a } brace, a { brace, and a "quoted" value'
        result = "Prefix prose\n" + json.dumps(audit) + "\nSuffix prose"
        self.assertEqual(
            agent_adapter.parse_claude_output(self._wrapper(result)), audit
        )

    def test_leading_noise_before_the_wrapper_is_tolerated(self):
        wrapper = self._wrapper(json.dumps(self.audit))
        stdout = "Update available: fake notice\n" + wrapper + "\n"
        self.assertEqual(
            agent_adapter.parse_claude_output(stdout), self.audit
        )

    def test_arrays_strings_and_other_non_objects_are_rejected(self):
        cases = (
            ("array", json.dumps([self.audit])),
            ("fenced array", "```json\n" + json.dumps([self.audit]) + "\n```"),
            ("prose array", "See [1, 2, 3] for details."),
            ("string", '"a string"'),
            ("number", "42"),
            ("boolean", "true"),
            ("null", "null"),
        )
        expected = {
            "array": "array",
            "fenced array": "array",
            "prose array": "array",
            "string": "string",
            "number": "number",
            "boolean": "boolean",
            "null": "null",
        }
        for label, result in cases:
            with self.subTest(label=label):
                with self.assertRaises(agent_adapter.AdapterError) as caught:
                    agent_adapter.parse_claude_output(self._wrapper(result))
                self.assertIn("expected a JSON object", str(caught.exception))
                self.assertIn(expected[label], str(caught.exception))

    def test_missing_or_unparseable_json_is_rejected(self):
        for result, needle in (
            ("", "empty"),
            ("   ", "empty"),
            ("I could not produce a valid record.", "no JSON object found"),
            ("{this is not valid JSON", "no JSON object found"),
            ("AUDIT_FAILED: the model declined.", "no JSON object found"),
        ):
            with self.subTest(result=result):
                with self.assertRaises(agent_adapter.AdapterError) as caught:
                    agent_adapter.parse_claude_output(self._wrapper(result))
                if needle == "empty":
                    self.assertIn("empty result", str(caught.exception))
                else:
                    self.assertIn(
                        "did not contain a valid audit JSON object",
                        str(caught.exception),
                    )
                    self.assertIn(needle, str(caught.exception))

    def test_is_error_result_is_surfaced_and_never_accepted(self):
        wrapper = self._wrapper(
            "simulated failure: oauth_not_allowed_for_organization",
            is_error=True,
            subtype="error_during_execution",
        )
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.parse_claude_output(wrapper)
        message = str(caught.exception)
        self.assertIn("Claude Code reported an error", message)
        self.assertIn("error_during_execution", message)
        self.assertIn("oauth_not_allowed_for_organization", message)
        self.assertIn("authenticated", message)

        # is_error wins even if the result happens to be a valid audit object.
        with self.assertRaises(agent_adapter.AdapterError):
            agent_adapter.parse_claude_output(
                self._wrapper(json.dumps(self.audit), is_error=True)
            )

    def test_missing_result_field_and_bad_result_types_are_rejected(self):
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.parse_claude_output(
                json.dumps({"type": "result", "is_error": False, "subtype": "success"})
            )
        self.assertIn("no 'result' field", str(caught.exception))

        for result in ([self.audit], 5, None, True):
            with self.subTest(result=result):
                with self.assertRaises(agent_adapter.AdapterError) as caught:
                    agent_adapter.parse_claude_output(self._wrapper(result))
                self.assertIn("must be a JSON object or a string", str(caught.exception))

    def test_bare_audit_object_is_not_a_result_wrapper(self):
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.parse_claude_output(json.dumps(self.audit))
        self.assertIn("no 'result' field", str(caught.exception))

    def test_empty_and_non_wrapper_stdout_are_rejected(self):
        for stdout, needle in (
            ("", "produced no output"),
            ("   ", "produced no output"),
            ("fake_claude: this is not JSON\n", "could not parse Claude Code JSON output"),
            (json.dumps([self.audit]), "must be an object, got an array"),
            ('"hello"', "must be an object, got a string"),
        ):
            with self.subTest(stdout=stdout[:30]):
                with self.assertRaises(agent_adapter.AdapterError) as caught:
                    agent_adapter.parse_claude_output(stdout)
                self.assertIn(needle, str(caught.exception))


class AdapterExecutionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.snapshot = self.root / "snapshot"
        pack_project(make_research(self.root), self.snapshot)

    def _packet(self, name: str) -> tuple[Path, Path]:
        snapshot = self.root / "snapshot"
        if not snapshot.exists():
            pack_project(make_research(self.root), snapshot)
        workdir = self.root / name / "task"
        build_brief(make_draft(), snapshot, workdir)
        return snapshot, workdir

    def _env(
        self,
        workdir: Path,
        log_path: Path,
        *,
        mode: str = "ok",
        command: bool = True,
        bin_path: Path | None = None,
    ) -> dict[str, str]:
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("ROUNDWEFT_CLAUDE_") or key.startswith(
                "ROUNDWEFT_FAKE_CLAUDE_"
            ):
                env.pop(key, None)
        env.update(
            {
                handoff.ENV_TASK: str(workdir / "TASK.md"),
                handoff.ENV_REQUEST: str(workdir / "request.json"),
                handoff.ENV_BASE: str(workdir / "base-audit.json"),
                handoff.ENV_MANIFEST: str(workdir / "snapshot-manifest.json"),
                handoff.ENV_SNAPSHOT: str(self.snapshot),
                handoff.ENV_OUTPUT: str(workdir / "incoming.json"),
                handoff.ENV_WORKDIR: str(workdir),
                "ROUNDWEFT_RUNNER_ENV": f"{fake_claude.ENV_FAKE_MODE},{fake_claude.ENV_FAKE_LOG}",
                fake_claude.ENV_FAKE_MODE: mode,
                fake_claude.ENV_FAKE_LOG: str(log_path),
            }
        )
        if command:
            env[agent_adapter.ENV_CLAUDE_COMMAND] = json.dumps(
                [sys.executable, str(FAKE_CLAUDE)]
            )
        if bin_path is not None:
            env[agent_adapter.ENV_CLAUDE_BIN] = str(bin_path)
        return env

    def _run_adapter(
        self,
        workdir: Path,
        env: dict[str, str],
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(ADAPTER_SCRIPT), ADAPTER_NAME],
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def _write_bin_wrapper(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            wrapper = directory / "fake-claude.cmd"
            wrapper.write_text(
                f'@echo off\r\n"{sys.executable}" "{FAKE_CLAUDE}" %*\r\n',
                encoding="utf-8",
            )
        else:
            wrapper = directory / "fake-claude"
            wrapper.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_CLAUDE}" "$@"\n',
                encoding="utf-8",
            )
            wrapper.chmod(0o755)
        return wrapper

    def _read_log(self, log_path: Path) -> dict:
        self.assertTrue(log_path.is_file(), "fake Claude invocation log was not written")
        return json.loads(log_path.read_text(encoding="utf-8"))

    def _assert_log_contract(
        self, payload: dict, workdir: Path, snapshot: Path, *, optional=None
    ):
        argv = payload["argv"]
        self.assertEqual(payload["invariant_errors"], [])
        self.assertEqual(Path(payload["cwd"]).resolve(), workdir.resolve())
        self.assertEqual(Path(payload["snapshot"]).resolve(), snapshot.resolve())
        assert_read_only_command(self, argv, str(snapshot.resolve()))
        self.assertIn("TASK.md", payload["prompt"])
        self.assertIn("request.json", payload["prompt"])
        self.assertIn(str(snapshot.resolve()), payload["prompt"])
        self.assertIn(str((workdir / "TASK.md").resolve()), payload["prompt"])
        optional = optional or {}
        if "model" in optional:
            self.assertEqual(option_value(argv, "--model"), optional["model"])
        else:
            self.assertNotIn("--model", argv)
        if "max_turns" in optional:
            self.assertEqual(option_value(argv, "--max-turns"), optional["max_turns"])
        else:
            self.assertNotIn("--max-turns", argv)
        if "budget" in optional:
            self.assertEqual(option_value(argv, "--max-budget-usd"), optional["budget"])
        else:
            self.assertNotIn("--max-budget-usd", argv)

    def test_end_to_end_run_audit_with_adapter_command_and_fake_claude(self):
        log_path = self.root / "log.json"
        workdir = self.root / "task"
        output = self.root / "merged.json"
        with patched_adapter_env(
            ROUNDWEFT_CLAUDE_COMMAND=json.dumps([sys.executable, str(FAKE_CLAUDE)]),
            # If resolution ignored the command override, this missing bin would fail.
            ROUNDWEFT_CLAUDE_BIN=str(self.root / "missing-claude.exe"),
            ROUNDWEFT_FAKE_CLAUDE_MODE="ok",
            ROUNDWEFT_FAKE_CLAUDE_LOG=str(log_path),
        ):
            merged = run_audit(
                make_draft(),
                self.snapshot,
                output,
                adapters.adapter_command(ADAPTER_NAME),
                timeout=120,
                workdir=workdir,
            )

        self.assertEqual(len(merged["rounds"]), 2)
        self.assertEqual([item["id"] for item in merged["rounds"]], ["01", "02"])
        self.assertEqual(merged["review"]["status"], "ai_draft")
        self.assertEqual(merged["project"]["id"], "demo")
        self.assertEqual(merged["threads"][0]["id"], "T-adapter")
        self.assertEqual(merged["goals"], [])
        self.assertTrue(output.is_file())
        self.assertTrue((workdir / "TASK.md").is_file())
        incoming_path = workdir / "incoming.json"
        self.assertTrue(incoming_path.is_file())
        incoming = json.loads(incoming_path.read_text(encoding="utf-8"))
        self.assertEqual(validate_dataset(incoming), [])
        self.assertEqual(incoming["review"]["status"], "ai_draft")
        self.assertEqual(incoming["blind_reviews"], [])
        self.assertNotIn("calibrations", incoming)
        self.assertEqual(len(list(workdir.glob(".incoming-*.tmp"))), 0)

        payload = self._read_log(log_path)
        self._assert_log_contract(payload, workdir, self.snapshot)
        self.assertEqual(payload["mode"], "ok")

    def test_direct_adapter_run_writes_valid_incoming_and_clean_status(self):
        snapshot, workdir = self._packet("direct-ok")
        log_path = self.root / "direct-ok" / "log.json"
        env = self._env(workdir, log_path)
        completed = self._run_adapter(workdir, env)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, "")
        self.assertTrue(completed.stderr.startswith("claude-code adapter: wrote "))
        self.assertIn("incoming.json", completed.stderr)
        self.assertNotIn("TASK.md", completed.stderr)
        self.assertNotIn("JSON object", completed.stderr)
        incoming_path = workdir / "incoming.json"
        self.assertTrue(incoming_path.is_file())
        incoming = json.loads(incoming_path.read_text(encoding="utf-8"))
        self.assertEqual(validate_dataset(incoming), [])
        self.assertEqual(len(incoming["rounds"]), 2)
        self.assertEqual(list(workdir.glob(".incoming-*.tmp")), [])
        self._assert_log_contract(self._read_log(log_path), workdir, snapshot)

    def test_direct_adapter_forwards_optional_model_and_limits(self):
        snapshot, workdir = self._packet("limits")
        log_path = self.root / "limits" / "log.json"
        env = self._env(workdir, log_path)
        env.update(
            {
                agent_adapter.ENV_CLAUDE_MODEL: "sonnet",
                agent_adapter.ENV_CLAUDE_MAX_TURNS: "4",
                agent_adapter.ENV_CLAUDE_BUDGET_USD: "0.50",
            }
        )
        completed = self._run_adapter(workdir, env)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = self._read_log(log_path)
        self._assert_log_contract(
            payload,
            workdir,
            snapshot,
            optional={"model": "sonnet", "max_turns": "4", "budget": "0.5"},
        )

    def test_bin_override_launches_fake_claude_wrapper(self):
        snapshot, workdir = self._packet("bin-wrapper")
        log_path = self.root / "bin-wrapper" / "log.json"
        wrapper = self._write_bin_wrapper(self.root / "bin-wrapper" / "bin")
        env = self._env(workdir, log_path, command=False, bin_path=wrapper)
        completed = self._run_adapter(workdir, env)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue((workdir / "incoming.json").is_file())
        self._assert_log_contract(self._read_log(log_path), workdir, snapshot)

    def test_direct_invocation_falls_back_to_workdir_files_and_request_snapshot(self):
        snapshot, workdir = self._packet("cwd-fallback")
        log_path = self.root / "cwd-fallback" / "log.json"
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("ROUNDWEFT_")
        }
        env[agent_adapter.ENV_CLAUDE_COMMAND] = json.dumps(
            [sys.executable, str(FAKE_CLAUDE)]
        )
        env["ROUNDWEFT_RUNNER_ENV"] = f"{fake_claude.ENV_FAKE_MODE},{fake_claude.ENV_FAKE_LOG}"
        env[fake_claude.ENV_FAKE_MODE] = "ok"
        env[fake_claude.ENV_FAKE_LOG] = str(log_path)
        completed = subprocess.run(
            [sys.executable, str(ADAPTER_SCRIPT), ADAPTER_NAME],
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue((workdir / "incoming.json").is_file())
        payload = self._read_log(log_path)
        self.assertEqual(Path(payload["cwd"]).resolve(), workdir.resolve())
        self.assertIn(str(snapshot.resolve()), payload["argv"])
        self.assertEqual(payload["invariant_errors"], [])

    def test_default_adapter_name_is_accepted(self):
        _, workdir = self._packet("default-name")
        log_path = self.root / "default-name" / "log.json"
        env = self._env(workdir, log_path)
        completed = subprocess.run(
            [sys.executable, str(ADAPTER_SCRIPT)],
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue((workdir / "incoming.json").is_file())

    def test_fenced_prose_dict_and_noisy_wrapper_results_are_accepted(self):
        for mode in ("fenced", "prose", "dict", "wrapper-noise"):
            with self.subTest(mode=mode):
                snapshot, workdir = self._packet(f"mode-{mode}")
                log_path = self.root / f"mode-{mode}" / "log.json"
                env = self._env(workdir, log_path, mode=mode)
                completed = self._run_adapter(workdir, env)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertEqual(completed.stdout, "")
                incoming_path = workdir / "incoming.json"
                self.assertTrue(incoming_path.is_file())
                incoming = json.loads(incoming_path.read_text(encoding="utf-8"))
                self.assertEqual(validate_dataset(incoming), [])
                self._assert_log_contract(
                    self._read_log(log_path), workdir, snapshot
                )

    def test_wrapper_and_output_failures_exit_nonzero_without_writing_output(self):
        cases = (
            (
                "is-error",
                (
                    "Claude Code reported an error",
                    "error_during_execution",
                    "simulated Claude Code error",
                    "authenticated",
                ),
            ),
            (
                "auth-error",
                (
                    "exited with code 1",
                    "Claude Code reported an error",
                    "oauth_not_allowed_for_organization",
                ),
            ),
            (
                "exit-error",
                ("exited with code 3", "simulated CLI failure"),
            ),
            ("empty", ("produced no output",)),
            ("no-result", ("no 'result' field",)),
            ("invalid-wrapper", ("could not parse Claude Code JSON output",)),
            (
                "invalid-json",
                ("did not contain a valid audit JSON object", "no JSON object found"),
            ),
            (
                "array",
                ("did not contain a valid audit JSON object", "got an array"),
            ),
            ("text", ("did not contain a valid audit JSON object", "no JSON object found")),
            ("bare", ("no 'result' field",)),
        )
        for mode, needles in cases:
            with self.subTest(mode=mode):
                _, workdir = self._packet(f"fail-{mode}")
                log_path = self.root / f"fail-{mode}" / "log.json"
                env = self._env(workdir, log_path, mode=mode)
                completed = self._run_adapter(workdir, env)
                self.assertNotEqual(completed.returncode, 0)
                self.assertEqual(completed.stdout, "")
                for needle in needles:
                    self.assertIn(needle, completed.stderr)
                self.assertFalse((workdir / "incoming.json").exists())
                self.assertEqual(list(workdir.glob(".incoming-*.tmp")), [])
                payload = self._read_log(log_path)
                self.assertEqual(payload["mode"], mode)
                self.assertEqual(payload["invariant_errors"], [])

    def test_missing_binary_is_reported_before_any_claude_invocation(self):
        _, workdir = self._packet("missing-bin")
        log_path = self.root / "missing-bin" / "log.json"
        missing = self.root / "missing-bin" / "no-such-claude.exe"
        env = self._env(workdir, log_path, command=False, bin_path=missing)
        completed = self._run_adapter(workdir, env)
        self.assertEqual(completed.returncode, 1)
        self.assertEqual(completed.stdout, "")
        self.assertIn("Claude Code CLI is not available", completed.stderr)
        self.assertIn("ROUNDWEFT_CLAUDE_BIN", completed.stderr)
        self.assertIn(str(missing), completed.stderr)
        self.assertFalse((workdir / "incoming.json").exists())
        self.assertFalse(log_path.exists())

    def test_no_claude_on_path_is_reported(self):
        _, workdir = self._packet("missing-path")
        log_path = self.root / "missing-path" / "log.json"
        env = self._env(workdir, log_path, command=False)
        env["PATH"] = ""
        completed = self._run_adapter(workdir, env)
        self.assertEqual(completed.returncode, 1)
        self.assertIn("not found on PATH", completed.stderr)
        self.assertIn("ROUNDWEFT_CLAUDE_BIN", completed.stderr)
        self.assertFalse((workdir / "incoming.json").exists())
        self.assertFalse(log_path.exists())

    def test_output_inside_snapshot_is_refused_before_invocation(self):
        snapshot, workdir = self._packet("output-guard")
        log_path = self.root / "output-guard" / "log.json"
        env = self._env(workdir, log_path)
        env[handoff.ENV_OUTPUT] = str(snapshot / "incoming.json")
        completed = self._run_adapter(workdir, env)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("inside the read-only snapshot", completed.stderr)
        self.assertFalse((snapshot / "incoming.json").exists())
        self.assertFalse(log_path.exists())

    def test_unknown_adapter_name_exits_with_usage_error(self):
        completed = subprocess.run(
            [sys.executable, str(ADAPTER_SCRIPT), "unknown-adapter"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        self.assertEqual(completed.returncode, 2)
        self.assertIn("unknown agent adapter", completed.stderr)
        self.assertIn(ADAPTER_NAME, completed.stderr)

    def test_run_audit_still_rejects_invalid_schema_from_adapter(self):
        log_path = self.root / "bad-schema" / "log.json"
        workdir = self.root / "bad-schema" / "task"
        output = self.root / "bad-schema" / "merged.json"
        with patched_adapter_env(
            ROUNDWEFT_CLAUDE_COMMAND=json.dumps([sys.executable, str(FAKE_CLAUDE)]),
            ROUNDWEFT_FAKE_CLAUDE_MODE="bad-schema",
            ROUNDWEFT_FAKE_CLAUDE_LOG=str(log_path),
        ):
            with self.assertRaises(HandoffError) as caught:
                run_audit(
                    make_draft(),
                    self.snapshot,
                    output,
                    adapters.adapter_command(ADAPTER_NAME),
                    timeout=120,
                    workdir=workdir,
                )
        self.assertIn("auditor output is invalid", str(caught.exception))
        self.assertIn("primary_effect", str(caught.exception))
        self.assertFalse(output.exists())
        # The adapter wrote the object; validation is Roundweft's responsibility.
        self.assertTrue((workdir / "incoming.json").is_file())
        self._read_log(log_path)

    def test_fake_claude_fixture_rejects_restriction_regressions(self):
        snapshot = self.snapshot
        launch = agent_adapter.ClaudeLaunch(
            True, "claude", "PATH", "test launch", ("claude",), None
        )
        argv = agent_adapter.build_claude_command(launch, snapshot, {})
        prompt = agent_adapter.build_auditor_prompt(
            task_path=Path("/task/TASK.md"),
            request_path=Path("/task/request.json"),
            base_path=Path("/task/base-audit.json"),
            manifest_path=Path("/task/snapshot-manifest.json"),
            snapshot_root=snapshot,
            workdir=Path("/task"),
        )
        with mock.patch.dict(os.environ, {"ROUNDWEFT_SNAPSHOT": str(snapshot)}):
            self.assertEqual(fake_claude.check_invariants(argv, prompt), [])
            self.assertTrue(
                any(
                    "forbidden" in error
                    for error in fake_claude.check_invariants(
                        [*argv, "--dangerously-skip-permissions"], prompt
                    )
                )
            )
            with_write_tools = argv.copy()
            with_write_tools[with_write_tools.index("--tools") + 1] = "Read,Glob,Grep,Write"
            self.assertTrue(
                any(
                    "--tools" in error
                    for error in fake_claude.check_invariants(with_write_tools, prompt)
                )
            )
            no_persistence = [part for part in argv if part != "--no-session-persistence"]
            self.assertTrue(
                any(
                    "--no-session-persistence" in error
                    for error in fake_claude.check_invariants(no_persistence, prompt)
                )
            )
            self.assertTrue(
                any(
                    "stdin" in error
                    for error in fake_claude.check_invariants(argv, "")
                )
            )


class MultiAdapterRegistryTests(unittest.TestCase):
    def test_all_four_adapters_are_registered_consistently(self):
        expected = ("claude-code", "codex", "gemini", "deepseek-harness")
        self.assertEqual(tuple(adapters.ADAPTERS), expected)
        self.assertEqual(agent_adapter.AGENT_NAMES, expected)
        self.assertEqual(tuple(agent_adapter.AGENT_SPECS), expected)
        for name in expected:
            with self.subTest(adapter=name):
                metadata = adapters.get_adapter(name)
                for key in ("label", "description", "requires", "install_hint", "docs"):
                    self.assertTrue(str(metadata.get(key, "")).strip(), key)
                self.assertEqual(metadata["docs"], "docs/agent-adapters.md")
                command = adapters.adapter_command(name)
                self.assertEqual(command[0], sys.executable)
                self.assertEqual(
                    Path(command[1]).resolve(), ADAPTER_SCRIPT.resolve()
                )
                self.assertEqual(command[2:], [name])

    def test_available_adapters_reports_all_four_unavailable_in_clean_env(self):
        with patched_adapter_env():
            with mock.patch.object(
                agent_adapter.shutil, "which", return_value=None
            ) as which:
                entries = adapters.available_adapters()
        self.assertEqual(
            [mock.call("claude"), mock.call("codex"), mock.call("gemini"), mock.call("dsh")],
            which.call_args_list,
        )
        self.assertEqual(
            list(entries),
            ["claude-code", "codex", "gemini", "deepseek-harness"],
        )
        for name, entry in entries.items():
            with self.subTest(adapter=name):
                self.assertFalse(entry["available"])
                self.assertIsNone(entry["command"])
                self.assertEqual(entry["source"], "PATH")
                self.assertIn("ROUNDWEFT_", entry["detail"])
                self.assertTrue(entry["install_hint"])
                self.assertTrue(entry["description"])

    def test_env_overrides_and_validation_for_new_adapters(self):
        for adapter, config in NEW_ADAPTER_CONFIG.items():
            with self.subTest(adapter=adapter, case="command"):
                command = json.dumps([sys.executable, str(config["script"])])
                missing = str(Path(tempfile.gettempdir()) / "rw-missing-cli")
                with patched_adapter_env(
                    **{
                        config["command_env"]: command,
                        config["bin_env"]: missing,
                    }
                ):
                    entry = adapters.available_adapters()[adapter]
                self.assertTrue(entry["available"])
                self.assertEqual(entry["command"], sys.executable)
                self.assertEqual(entry["source"], config["command_env"])
                self.assertIn(config["command_env"], entry["detail"])

            with self.subTest(adapter=adapter, case="bin"):
                with tempfile.TemporaryDirectory() as tmp:
                    fake_bin = Path(tmp) / f"{adapter}-fake.exe"
                    fake_bin.write_text("placeholder\n", encoding="ascii")
                    if os.name != "nt":
                        fake_bin.chmod(0o755)
                    with patched_adapter_env(
                        **{config["bin_env"]: str(fake_bin)}
                    ):
                        entry = adapters.available_adapters()[adapter]
                self.assertTrue(entry["available"])
                self.assertEqual(
                    Path(entry["command"]).resolve(), fake_bin.resolve()
                )
                self.assertEqual(entry["source"], config["bin_env"])

            with self.subTest(adapter=adapter, case="invalid-command"):
                with patched_adapter_env(**{config["command_env"]: "{not json"}):
                    entry = adapters.available_adapters()[adapter]
                self.assertFalse(entry["available"])
                self.assertIsNone(entry["command"])
                self.assertEqual(entry["source"], config["command_env"])
                self.assertIn(config["command_env"], entry["detail"])

    def test_repo_local_build_agents_fallback_for_codex_and_gemini(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents_bin = Path(tmp) / "build" / "agents" / "node_modules" / ".bin"
            agents_bin.mkdir(parents=True)
            paths = {}
            for executable in ("codex", "gemini"):
                name = executable + (".cmd" if os.name == "nt" else "")
                path = agents_bin / name
                path.write_text(
                    "@echo off\r\n" if os.name == "nt" else "#!/bin/sh\n",
                    encoding="ascii",
                )
                if os.name != "nt":
                    path.chmod(0o755)
                paths[executable] = path
            with patched_adapter_env():
                with mock.patch.object(
                    agent_adapter, "REPO_LOCAL_AGENTS_DIR", agents_bin
                ), mock.patch.object(
                    agent_adapter.shutil, "which", return_value=None
                ):
                    entries = adapters.available_adapters()
        for executable, path in paths.items():
            with self.subTest(executable=executable):
                entry = entries[executable]
                self.assertTrue(entry["available"])
                self.assertEqual(entry["source"], "REPO_LOCAL")
                self.assertEqual(Path(entry["command"]).resolve(), path.resolve())
                self.assertIn("repository-local", entry["detail"])
        self.assertFalse(entries["claude-code"]["available"])
        self.assertFalse(entries["deepseek-harness"]["available"])

    def test_dsh_launcher_derivation_from_install_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "DeepSeek Harness"
            launcher = (
                root
                / "resources"
                / "runtime"
                / "cli"
                / "bin"
                / ("dsh.cmd" if os.name == "nt" else "dsh")
            )
            launcher.parent.mkdir(parents=True)
            launcher.write_text(
                "@echo off\r\n" if os.name == "nt" else "#!/bin/sh\n",
                encoding="ascii",
            )
            nested = (
                root
                / "resources"
                / "app.asar"
                / "dsh"
                / "node_modules"
                / "@deepseek-ai"
                / "dsh"
            )
            nested.mkdir(parents=True)

            with patched_adapter_env(DSH_INSTALL_DIR=str(nested)):
                with mock.patch.object(
                    agent_adapter.shutil, "which", return_value=None
                ):
                    entry = adapters.available_adapters()["deepseek-harness"]
            self.assertTrue(entry["available"])
            self.assertEqual(entry["source"], "DSH_INSTALL_DIR")
            self.assertEqual(
                Path(entry["command"]).resolve(), launcher.resolve()
            )
            self.assertIn("derived launcher", entry["detail"])

            empty = Path(tmp) / "empty-install"
            empty.mkdir()
            with patched_adapter_env(DSH_INSTALL_DIR=str(empty)):
                with mock.patch.object(
                    agent_adapter.shutil, "which", return_value=None
                ):
                    entry = adapters.available_adapters()["deepseek-harness"]
            self.assertFalse(entry["available"])
            self.assertEqual(entry["source"], "DSH_INSTALL_DIR")
            self.assertIn("no dsh launcher", entry["detail"])

            missing = Path(tmp) / "missing-dsh.exe"
            with patched_adapter_env(
                DSH_INSTALL_DIR=str(nested), ROUNDWEFT_DSH_BIN=str(missing)
            ):
                with mock.patch.object(
                    agent_adapter.shutil, "which", return_value=None
                ):
                    entry = adapters.available_adapters()["deepseek-harness"]
            self.assertFalse(entry["available"])
            self.assertEqual(entry["source"], "ROUNDWEFT_DSH_BIN")
            self.assertIn(str(missing), entry["detail"])

    def test_relative_codex_bin_resolves_to_absolute_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe_dir = root / "relative-bin"
            exe_dir.mkdir()
            exe = exe_dir / "codex-fake.exe"
            exe.write_text("placeholder\n", encoding="ascii")
            if os.name != "nt":
                exe.chmod(0o755)
            old_cwd = os.getcwd()
            os.chdir(root)
            try:
                launch = agent_adapter.agent_launch(
                    "codex",
                    {
                        agent_adapter.ENV_CODEX_BIN: str(
                            Path("relative-bin") / "codex-fake.exe"
                        )
                    },
                )
            finally:
                os.chdir(old_cwd)
        self.assertTrue(launch.available, launch.detail)
        self.assertTrue(os.path.isabs(launch.executable or ""))
        self.assertEqual(Path(launch.executable).resolve(), exe.resolve())

    @unittest.skipUnless(os.name == "nt", "Windows shim handling only")
    def test_windows_codex_shim_prefers_native_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "agents" / "node_modules"
            shim = root / ".bin" / "codex.cmd"
            shim.parent.mkdir(parents=True)
            shim.write_text("@echo off\r\n", encoding="ascii")
            native = (
                root
                / "@openai"
                / "codex-win32-x64"
                / "vendor"
                / "x86_64-pc-windows-msvc"
                / "bin"
                / "codex.exe"
            )
            native.parent.mkdir(parents=True)
            native.write_text("fake native executable placeholder\n", encoding="ascii")
            launch = agent_adapter.agent_launch(
                "codex",
                {
                    agent_adapter.ENV_CODEX_BIN: str(shim),
                    "COMSPEC": "C:\\Windows\\System32\\cmd.exe",
                },
            )
        self.assertTrue(launch.available)
        self.assertEqual(Path(launch.executable), native.resolve())
        self.assertEqual(launch.prefix, (str(native.resolve()),))
        self.assertIsNone(launch.batch_script)
        self.assertIn("native executable", launch.detail)

    def test_windows_batch_command_line_quotes_every_token(self):
        shim = r"C:\bin dir & more\fake agent.cmd"
        comspec = r"C:\Windows\System32\cmd.exe"
        launch = agent_adapter.AgentLaunch(
            True,
            shim,
            "ROUNDWEFT_CODEX_BIN",
            "test launch",
            (comspec, "/d", "/s", "/c"),
            shim,
        )
        line = agent_adapter._windows_batch_command_line(
            launch, ["--add-dir", r"C:\snap & more", "-"]
        )
        self.assertTrue(line.startswith(f'"{comspec}" /d /s /c ""{shim}" '))
        self.assertIn('"--add-dir" "C:\\snap & more" "-""', line)
        for bad in ("100%", 'say "hi"', "line\nbreak"):
            with self.subTest(bad=bad):
                with self.assertRaises(agent_adapter.AdapterError):
                    agent_adapter._windows_batch_command_line(launch, [bad])

    def test_unknown_agent_launch_name_lists_available_names(self):
        with self.assertRaises(ValueError) as caught:
            agent_adapter.agent_launch("nope", {})
        for name in agent_adapter.AGENT_NAMES:
            self.assertIn(name, str(caught.exception))


class MultiAdapterCommandTests(unittest.TestCase):
    def test_codex_args_match_the_live_validated_read_only_shape(self):
        workdir = Path(tempfile.gettempdir()) / "task dir"
        snapshot = Path(tempfile.gettempdir()) / "snap shot & co"
        last_message = workdir / agent_adapter.CODEX_LAST_MESSAGE_NAME
        args = agent_adapter.build_codex_args(workdir, snapshot, last_message, {})
        self.assertEqual(args[0], "exec")
        self.assertEqual(option_value(args, "--sandbox"), "read-only")
        self.assertEqual(option_value(args, "--approvals-reviewer"), "auto-review")
        for flag in (
            "--skip-git-repo-check",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--no-subagents",
        ):
            self.assertIn(flag, args)
        self.assertEqual(option_value(args, "--web-search"), "disabled")
        self.assertEqual(option_value(args, "--color"), "never")
        self.assertEqual(option_value(args, "-C"), str(workdir))
        self.assertEqual(option_value(args, "-o"), str(last_message))
        self.assertEqual(args[-1], "-")
        self.assertNotIn("--model", args)
        self.assertNotIn("--add-dir", args)
        self.assertNotIn("--config", args)
        self.assertNotIn("-c", args)
        self.assertNotIn("--subagents", args)
        joined = " ".join(args).lower()
        self.assertNotIn("approval_policy", joined)
        self.assertNotIn("dangerously", joined)
        self.assertNotIn("workspace-write", joined)
        self.assertNotIn("danger-full-access", joined)

    def test_codex_model_env_is_forwarded_and_validated(self):
        workdir = Path(tempfile.gettempdir()) / "task"
        snapshot = Path(tempfile.gettempdir()) / "snap"
        last_message = workdir / agent_adapter.CODEX_LAST_MESSAGE_NAME
        args = agent_adapter.build_codex_args(
            workdir,
            snapshot,
            last_message,
            {agent_adapter.ENV_CODEX_MODEL: "gpt-5-codex"},
        )
        self.assertEqual(option_value(args, "--model"), "gpt-5-codex")
        self.assertEqual(args[-1], "-")
        for bad, needle in (
            ("-bad", "must not start"),
            ("bad\nmodel", "single-line"),
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(agent_adapter.AdapterError) as caught:
                    agent_adapter.build_codex_args(
                        workdir,
                        snapshot,
                        last_message,
                        {agent_adapter.ENV_CODEX_MODEL: bad},
                    )
                self.assertIn(needle, str(caught.exception))

    def test_gemini_args_use_plan_mode_json_stdin_and_include_directories(self):
        snapshot = Path(tempfile.gettempdir()) / "snap shot"
        args = agent_adapter.build_gemini_args(snapshot, {})
        self.assertEqual(option_value(args, "--output-format"), "json")
        self.assertEqual(option_value(args, "--approval-mode"), "plan")
        self.assertIn("--skip-trust", args)
        self.assertEqual(option_value(args, "--include-directories"), str(snapshot))
        self.assertEqual(args[-2:], ["-p", agent_adapter.GEMINI_PROMPT])
        for forbidden in (
            "--yolo",
            "-y",
            "--prompt-interactive",
            "-i",
            "--resume",
            "-r",
            "--session-file",
            "--session-id",
            "--model",
        ):
            self.assertNotIn(forbidden, args)
        joined = " ".join(args)
        for mode in ("auto_edit", "yolo", "default"):
            self.assertNotIn(mode, joined)

        env_args = agent_adapter.build_gemini_args(
            snapshot, {agent_adapter.ENV_GEMINI_MODEL: "gemini-test-model"}
        )
        self.assertEqual(
            option_value(env_args, "--model"), "gemini-test-model"
        )
        self.assertEqual(env_args[-2:], ["-p", agent_adapter.GEMINI_PROMPT])
        for bad in ("-bad", "bad\nmodel"):
            with self.subTest(bad=bad):
                with self.assertRaises(agent_adapter.AdapterError):
                    agent_adapter.build_gemini_args(
                        snapshot, {agent_adapter.ENV_GEMINI_MODEL: bad}
                    )

    def test_dsh_args_use_headless_read_only_never_and_stdin_task(self):
        snapshot = Path(tempfile.gettempdir()) / "snap shot & co"
        args = agent_adapter.build_dsh_args(snapshot, {})
        self.assertEqual(args[:2], ["--profile", "headless"])
        self.assertEqual(option_value(args, "--permission-mode"), "read-only")
        self.assertEqual(option_value(args, "--approval-policy"), "never")
        self.assertEqual(option_value(args, "--add-dir"), str(snapshot))
        self.assertEqual(args[-1], "-")
        for forbidden in (
            "--json",
            "--session-id",
            "--patch",
            "--from-default-profile",
            "workspace-write",
            "danger-full-access",
        ):
            self.assertNotIn(forbidden, args)

    def test_prompts_restate_record_shapes_and_adapter_read_only_guidance(self):
        task_dir = Path(tempfile.gettempdir()) / "task dir"
        snapshot_dir = Path(tempfile.gettempdir()) / "snap shot & co"
        base_kwargs = {
            "task_path": task_dir / "TASK.md",
            "request_path": task_dir / "request.json",
            "base_path": task_dir / "base-audit.json",
            "manifest_path": task_dir / "snapshot-manifest.json",
            "snapshot_root": snapshot_dir,
            "workdir": task_dir,
        }
        adapter_needles = {
            "codex": (
                "read-only sandbox",
                "read the snapshot by absolute path",
                "web search disabled",
            ),
            "gemini": ("--approval-mode plan", "--include-directories"),
            "deepseek-harness": (
                "--permission-mode read-only",
                "--approval-policy never",
            ),
        }
        for adapter, needles in adapter_needles.items():
            with self.subTest(adapter=adapter):
                prompt = agent_adapter.build_auditor_prompt(
                    **base_kwargs, adapter=adapter
                )
                lowered = prompt.lower()
                for part in COMMON_AGENT_PROMPT_PARTS:
                    self.assertIn(part.lower(), lowered, part)
                for needle in needles:
                    self.assertIn(needle, prompt)
                self.assertIn(str(snapshot_dir), prompt)
                self.assertNotIn("Read, Glob, and Grep", prompt)

    def test_build_agent_args_dispatches_and_rejects_unknown(self):
        workdir = Path(tempfile.gettempdir()) / "task"
        snapshot = Path(tempfile.gettempdir()) / "snap"
        paths = {
            "workdir": workdir,
            "snapshot": snapshot,
            "codex_last_message": workdir / agent_adapter.CODEX_LAST_MESSAGE_NAME,
        }
        self.assertEqual(
            agent_adapter.build_agent_args("codex", paths, {}),
            agent_adapter.build_codex_args(
                workdir, snapshot, paths["codex_last_message"], {}
            ),
        )
        self.assertEqual(
            agent_adapter.build_agent_args("gemini", paths, {}),
            agent_adapter.build_gemini_args(snapshot, {}),
        )
        self.assertEqual(
            agent_adapter.build_agent_args("deepseek-harness", paths, {}),
            agent_adapter.build_dsh_args(snapshot, {}),
        )
        self.assertEqual(
            agent_adapter.build_agent_args("claude-code", paths, {}),
            agent_adapter.build_claude_args(snapshot, {}),
        )
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.build_agent_args("nope", paths, {})
        self.assertIn("unknown agent adapter", str(caught.exception))


class AdditionalOutputParsingTests(unittest.TestCase):
    def setUp(self):
        self.audit = {
            "schema_version": "0.7",
            "project": {"id": "demo", "title": "Demo"},
            "review": {"status": "ai_draft"},
            "rounds": [],
        }

    def test_codex_last_message_forms_and_conservative_stdout_fallback(self):
        dumped = json.dumps(self.audit)
        with_braces = dict(self.audit)
        with_braces["note"] = 'a } brace and a { brace and a "quote"'
        last_messages = (
            dumped,
            "```json\n" + json.dumps(self.audit, indent=2) + "\n```",
            "Here is the audit record:\n\n" + dumped + "\n\nEnd of record.",
            json.dumps(with_braces),
        )
        for last_message in last_messages:
            with self.subTest(last_message=last_message[:40]):
                parsed = agent_adapter.parse_codex_output(
                    "noisy Codex human logs\n" + json.dumps({"unrelated": True}),
                    last_message,
                )
                expected = with_braces if "brace" in last_message else self.audit
                self.assertEqual(parsed, expected)

        self.assertEqual(
            agent_adapter.parse_codex_output(dumped, None), self.audit
        )
        self.assertEqual(agent_adapter.parse_codex_output(dumped, "   "), self.audit)
        self.assertEqual(agent_adapter.parse_codex_output(dumped, ""), self.audit)
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.parse_codex_output(json.dumps([self.audit]), None)
        self.assertIn("not a pure JSON object", str(caught.exception))
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.parse_codex_output(
                "OpenAI Codex v0.180.0\n" + dumped, None
            )
        self.assertIn("not a pure JSON object", str(caught.exception))
        # A non-JSON last message is authoritative and is not rescued by stdout.
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.parse_codex_output(dumped, "I could not produce a record.")
        self.assertIn("last-message output did not contain", str(caught.exception))

    def test_codex_missing_empty_and_invalid_outputs(self):
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.parse_codex_output("Codex logs only", None)
        self.assertIn("did not write the last-message file", str(caught.exception))
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.parse_codex_output("Codex logs only", "  \n")
        self.assertIn("last-message file was empty", str(caught.exception))
        for last_message, needle in (
            ("{not valid JSON", "no JSON object found"),
            (json.dumps(["not", "a", "record"]), "array"),
            ('"just a string"', "string"),
            ("AUDIT_FAILED: could not make a record.", "no JSON object found"),
        ):
            with self.subTest(last_message=last_message[:30]):
                with self.assertRaises(agent_adapter.AdapterError) as caught:
                    agent_adapter.parse_codex_output("ignored logs", last_message)
                message = str(caught.exception)
                self.assertIn("last-message output did not contain", message)
                self.assertIn(needle, message)

    def test_gemini_response_forms_and_error_wrappers(self):
        dumped = json.dumps(self.audit)
        for response in (
            dumped,
            "```json\n" + dumped + "\n```",
            "Here is the audit record:\n\n" + dumped + "\n\nEnd of record.",
            self.audit,
        ):
            with self.subTest(response=str(response)[:40]):
                stdout = json.dumps(
                    {"response": response, "stats": {"models": {}}}
                )
                self.assertEqual(
                    agent_adapter.parse_gemini_output(stdout), self.audit
                )
        noisy = "fake_gemini: warning line\n" + json.dumps(
            {"response": dumped, "stats": {}}
        )
        self.assertEqual(
            agent_adapter.parse_gemini_output(noisy), self.audit
        )

        error_wrapper = json.dumps(
            {
                "response": "",
                "error": {
                    "type": "api_error",
                    "message": "invalid GEMINI_API_KEY",
                },
                "stats": {},
            }
        )
        with self.assertRaises(agent_adapter.AdapterError) as caught:
            agent_adapter.parse_gemini_output(error_wrapper)
        message = str(caught.exception)
        self.assertIn("Gemini CLI reported an error", message)
        self.assertIn("api_error", message)
        self.assertIn("invalid GEMINI_API_KEY", message)
        self.assertIn("authentication", message)
        self.assertIn(
            "Gemini CLI reported an error",
            agent_adapter._gemini_failure_detail(error_wrapper) or "",
        )
        self.assertIsNone(agent_adapter._gemini_failure_detail("not json"))

    def test_gemini_missing_and_bad_responses(self):
        cases = (
            ("missing-response", json.dumps({"stats": {}}), "no 'response' field"),
            (
                "empty-response",
                json.dumps({"response": "", "stats": {}}),
                "empty response",
            ),
            (
                "bad-type",
                json.dumps({"response": [self.audit], "stats": {}}),
                "'response' must be a JSON object or a string",
            ),
            (
                "invalid-json",
                json.dumps({"response": "{not valid JSON", "stats": {}}),
                "no JSON object found",
            ),
            (
                "array",
                json.dumps(
                    {"response": json.dumps([self.audit]), "stats": {}}
                ),
                "got an array",
            ),
            (
                "text",
                json.dumps({"response": "AUDIT_FAILED: no record", "stats": {}}),
                "no JSON object found",
            ),
            ("empty-stdout", "", "produced no output"),
            (
                "invalid-wrapper",
                "fake_gemini: this is not JSON\n",
                "could not parse Gemini CLI JSON output",
            ),
            (
                "array-stdout",
                json.dumps([self.audit]),
                "must be an object, got an array",
            ),
        )
        for label, stdout, needle in cases:
            with self.subTest(case=label):
                with self.assertRaises(agent_adapter.AdapterError) as caught:
                    agent_adapter.parse_gemini_output(stdout)
                self.assertIn(needle, str(caught.exception))

    def test_dsh_stdout_forms_and_failures(self):
        dumped = json.dumps(self.audit)
        with_braces = dict(self.audit)
        with_braces["note"] = 'a } brace and a { brace'
        for stdout, expected in (
            (dumped + "\n", self.audit),
            ("```json\n" + dumped + "\n```", self.audit),
            ("Here is the audit record:\n\n" + dumped + "\n\nEnd of record.", self.audit),
            (json.dumps(with_braces), with_braces),
        ):
            with self.subTest(stdout=stdout[:40]):
                self.assertEqual(
                    agent_adapter.parse_dsh_output(stdout), expected
                )
        for stdout, needle in (
            ("", "produced no output"),
            ("   \n", "produced no output"),
            ("{not valid JSON", "no JSON object found"),
            (json.dumps([self.audit]), "array"),
            ('"a string"', "string"),
            ("AUDIT_FAILED: no record", "no JSON object found"),
        ):
            with self.subTest(stdout=stdout[:30]):
                with self.assertRaises(agent_adapter.AdapterError) as caught:
                    agent_adapter.parse_dsh_output(stdout)
                message = str(caught.exception)
                self.assertTrue(
                    "DeepSeek Harness output did not contain" in message
                    or "DeepSeek Harness produced no output" in message,
                    message,
                )
                self.assertIn(needle, message)


class MultiAdapterExecutionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.snapshot = self.root / "snapshot"
        pack_project(make_research(self.root), self.snapshot)

    def _packet_in(self, base_root: Path, name: str = "task") -> tuple[Path, Path]:
        snapshot = base_root / "snapshot"
        if not snapshot.exists():
            pack_project(make_research(base_root), snapshot)
        workdir = base_root / name
        build_brief(make_draft(), snapshot, workdir)
        return snapshot, workdir

    def _env(
        self,
        adapter: str,
        workdir: Path,
        log_path: Path,
        *,
        snapshot: Path | None = None,
        mode: str = "ok",
        command: bool = True,
        bin_path: Path | None = None,
        extra: dict | None = None,
    ) -> dict[str, str]:
        config = NEW_ADAPTER_CONFIG[adapter]
        snapshot = snapshot if snapshot is not None else self.snapshot
        env = os.environ.copy()
        for key in list(env):
            if key.startswith(ADAPTER_ENV_PREFIXES):
                env.pop(key, None)
        env.pop("DSH_INSTALL_DIR", None)
        env.update(
            {
                handoff.ENV_TASK: str(workdir / "TASK.md"),
                handoff.ENV_REQUEST: str(workdir / "request.json"),
                handoff.ENV_BASE: str(workdir / "base-audit.json"),
                handoff.ENV_MANIFEST: str(workdir / "snapshot-manifest.json"),
                handoff.ENV_SNAPSHOT: str(snapshot),
                handoff.ENV_OUTPUT: str(workdir / "incoming.json"),
                handoff.ENV_WORKDIR: str(workdir),
                "ROUNDWEFT_RUNNER_ENV": ",".join((config["fake"].ENV_FAKE_MODE, config["fake"].ENV_FAKE_LOG)),
                config["fake"].ENV_FAKE_MODE: mode,
                config["fake"].ENV_FAKE_LOG: str(log_path),
            }
        )
        if command:
            env[config["command_env"]] = json.dumps(
                [sys.executable, str(config["script"])]
            )
        if bin_path is not None:
            env[config["bin_env"]] = str(bin_path)
        if extra:
            env.update({key: str(value) for key, value in extra.items()})
        return env

    def _run_adapter_for(
        self, adapter: str, workdir: Path, env: dict[str, str]
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(ADAPTER_SCRIPT), adapter],
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def _write_bin_wrapper(self, adapter: str, directory: Path) -> Path:
        config = NEW_ADAPTER_CONFIG[adapter]
        directory.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            wrapper = directory / f"fake-{adapter}.cmd"
            wrapper.write_text(
                f'@echo off\r\n"{sys.executable}" "{config["script"]}" %*\r\n',
                encoding="utf-8",
            )
        else:
            wrapper = directory / f"fake-{adapter}"
            wrapper.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "{config["script"]}" "$@"\n',
                encoding="utf-8",
            )
            wrapper.chmod(0o755)
        return wrapper

    def _read_log(self, log_path: Path) -> dict:
        self.assertTrue(
            log_path.is_file(), "fake invocation log was not written"
        )
        return json.loads(log_path.read_text(encoding="utf-8"))

    def _assert_log_contract(
        self,
        payload: dict,
        adapter: str,
        workdir: Path,
        snapshot: Path,
    ) -> None:
        self.assertEqual(payload["invariant_errors"], [])
        self.assertEqual(Path(payload["cwd"]).resolve(), workdir.resolve())
        lowered = payload["prompt"].lower()
        for part in COMMON_AGENT_PROMPT_PARTS:
            self.assertIn(part.lower(), lowered, part)
        self.assertIn(str(snapshot.resolve()), payload["prompt"])
        self.assertIn(str(workdir.resolve()), payload["prompt"])
        argv = payload["argv"]
        if adapter == "codex":
            self.assertEqual(
                option_value(argv, "--approvals-reviewer"), "auto-review"
            )
            self.assertEqual(option_value(argv, "-C"), str(workdir.resolve()))
            self.assertEqual(
                option_value(argv, "-o"), str(workdir.resolve() / agent_adapter.CODEX_LAST_MESSAGE_NAME)
            )
            self.assertNotIn("--add-dir", argv)
            self.assertNotIn("approval_policy", " ".join(argv).lower())
            self.assertEqual(argv[-1], "-")
        elif adapter == "gemini":
            self.assertEqual(option_value(argv, "--approval-mode"), "plan")
            self.assertEqual(
                option_value(argv, "--include-directories"),
                str(snapshot.resolve()),
            )
            self.assertEqual(argv[-2:], ["-p", agent_adapter.GEMINI_PROMPT])
        else:
            self.assertEqual(argv[:2], ["--profile", "headless"])
            self.assertEqual(option_value(argv, "--permission-mode"), "read-only")
            self.assertEqual(option_value(argv, "--approval-policy"), "never")
            self.assertEqual(
                option_value(argv, "--add-dir"), str(snapshot.resolve())
            )
            self.assertEqual(argv[-1], "-")

    def test_run_audit_end_to_end_for_each_new_adapter(self):
        for adapter, config in NEW_ADAPTER_CONFIG.items():
            with self.subTest(adapter=adapter):
                base = self.root / f"e2e-{adapter}"
                workdir = base / "task"
                output = base / "merged.json"
                log_path = base / "log.json"
                overrides = {
                    config["command_env"]: json.dumps(
                        [sys.executable, str(config["script"])]
                    ),
                    config["bin_env"]: str(base / "missing-cli"),
                    config["fake"].ENV_FAKE_MODE: "ok",
                    config["fake"].ENV_FAKE_LOG: str(log_path),
                }
                with patched_adapter_env(**overrides):
                    merged = run_audit(
                        make_draft(),
                        self.snapshot,
                        output,
                        adapters.adapter_command(adapter),
                        timeout=120,
                        workdir=workdir,
                    )
                self.assertEqual(
                    [item["id"] for item in merged["rounds"]], ["01", "02"]
                )
                self.assertEqual(merged["review"]["status"], "ai_draft")
                self.assertEqual(merged["project"]["id"], "demo")
                self.assertTrue(merged["threads"])
                self.assertTrue(output.is_file())
                incoming_path = workdir / "incoming.json"
                self.assertTrue(incoming_path.is_file(), adapter)
                incoming = json.loads(incoming_path.read_text(encoding="utf-8"))
                self.assertEqual(validate_dataset(incoming), [])
                self.assertEqual(incoming["review"]["status"], "ai_draft")
                self.assertEqual(incoming["blind_reviews"], [])
                self.assertNotIn("calibrations", incoming)
                self.assertEqual(list(workdir.glob(".incoming-*.tmp")), [])
                if adapter == "codex":
                    last = workdir / agent_adapter.CODEX_LAST_MESSAGE_NAME
                    self.assertTrue(last.is_file())
                    self.assertEqual(
                        json.loads(last.read_text(encoding="utf-8"))["project"]["id"],
                        "demo",
                    )
                payload = self._read_log(log_path)
                self.assertEqual(payload["mode"], "ok")
                self._assert_log_contract(
                    payload, adapter, workdir, self.snapshot
                )

    def test_direct_success_for_each_new_adapter(self):
        for adapter, config in NEW_ADAPTER_CONFIG.items():
            with self.subTest(adapter=adapter):
                base_root = self.root / f"direct-{adapter}"
                snapshot, workdir = self._packet_in(base_root)
                log_path = base_root / "log.json"
                env = self._env(adapter, workdir, log_path, snapshot=snapshot)
                completed = self._run_adapter_for(adapter, workdir, env)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertEqual(completed.stdout, "")
                self.assertTrue(
                    completed.stderr.startswith(f"{adapter} adapter: wrote "),
                    completed.stderr,
                )
                self.assertIn("incoming.json", completed.stderr)
                self.assertNotIn("TASK.md", completed.stderr)
                incoming_path = workdir / "incoming.json"
                self.assertTrue(incoming_path.is_file())
                incoming = json.loads(incoming_path.read_text(encoding="utf-8"))
                self.assertEqual(validate_dataset(incoming), [])
                self.assertEqual(list(workdir.glob(".incoming-*.tmp")), [])
                if adapter == "codex":
                    self.assertTrue(
                        (workdir / agent_adapter.CODEX_LAST_MESSAGE_NAME).is_file()
                    )
                self._assert_log_contract(
                    self._read_log(log_path), adapter, workdir, snapshot
                )

    def test_direct_bin_wrapper_in_paths_with_spaces_and_ampersands(self):
        for adapter in NEW_ADAPTER_CONFIG:
            with self.subTest(adapter=adapter):
                base_root = self.root / f"space {adapter} & co"
                snapshot, workdir = self._packet_in(base_root)
                wrapper = self._write_bin_wrapper(
                    adapter, base_root / "bin dir & more"
                )
                log_path = base_root / "log.json"
                env = self._env(
                    adapter,
                    workdir,
                    log_path,
                    snapshot=snapshot,
                    command=False,
                    bin_path=wrapper,
                )
                completed = self._run_adapter_for(adapter, workdir, env)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                incoming_path = workdir / "incoming.json"
                self.assertTrue(incoming_path.is_file())
                incoming = json.loads(incoming_path.read_text(encoding="utf-8"))
                self.assertEqual(validate_dataset(incoming), [])
                self._assert_log_contract(
                    self._read_log(log_path), adapter, workdir, snapshot
                )

    def test_missing_binary_error_for_each_new_adapter(self):
        for adapter, config in NEW_ADAPTER_CONFIG.items():
            with self.subTest(adapter=adapter):
                base_root = self.root / f"missing-{adapter}"
                snapshot, workdir = self._packet_in(base_root)
                log_path = base_root / "log.json"
                missing = base_root / "no-such-agent.exe"
                env = self._env(
                    adapter,
                    workdir,
                    log_path,
                    snapshot=snapshot,
                    command=False,
                    bin_path=missing,
                )
                completed = self._run_adapter_for(adapter, workdir, env)
                self.assertEqual(completed.returncode, 1)
                self.assertEqual(completed.stdout, "")
                self.assertIn(
                    f"{config['display']} is not available", completed.stderr
                )
                self.assertIn(config["bin_env"], completed.stderr)
                self.assertIn(str(missing), completed.stderr)
                self.assertFalse((workdir / "incoming.json").exists())
                self.assertFalse(log_path.exists())

    def test_model_env_is_forwarded_for_codex_and_gemini(self):
        for adapter in ("codex", "gemini"):
            config = NEW_ADAPTER_CONFIG[adapter]
            with self.subTest(adapter=adapter):
                base_root = self.root / f"model-{adapter}"
                snapshot, workdir = self._packet_in(base_root)
                log_path = base_root / "log.json"
                env = self._env(
                    adapter,
                    workdir,
                    log_path,
                    snapshot=snapshot,
                    extra={config["model_env"]: "test-model"},
                )
                completed = self._run_adapter_for(adapter, workdir, env)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                payload = self._read_log(log_path)
                self.assertEqual(
                    option_value(payload["argv"], "--model"), "test-model"
                )
                self._assert_log_contract(
                    payload, adapter, workdir, snapshot
                )

    def test_codex_stdout_fallback_and_missing_last_message(self):
        base_root = self.root / "codex-stdout"
        snapshot, workdir = self._packet_in(base_root)
        log_path = base_root / "log.json"
        env = self._env(
            "codex", workdir, log_path, snapshot=snapshot, mode="stdout-json"
        )
        completed = self._run_adapter_for("codex", workdir, env)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue((workdir / "incoming.json").is_file())
        self.assertFalse(
            (workdir / agent_adapter.CODEX_LAST_MESSAGE_NAME).exists()
        )
        self.assertEqual(
            validate_dataset(
                json.loads(
                    (workdir / "incoming.json").read_text(encoding="utf-8")
                )
            ),
            [],
        )

        for mode, needles in (
            (
                "no-last-message",
                (
                    "did not write the last-message file",
                    "stdout was not a pure JSON object",
                ),
            ),
            (
                "empty-last-message",
                ("last-message file was empty", "stdout was not a pure JSON object"),
            ),
        ):
            with self.subTest(mode=mode):
                subroot = self.root / f"codex-{mode}"
                snapshot2, workdir2 = self._packet_in(subroot)
                env2 = self._env(
                    "codex",
                    workdir2,
                    subroot / "log.json",
                    snapshot=snapshot2,
                    mode=mode,
                )
                completed = self._run_adapter_for("codex", workdir2, env2)
                self.assertNotEqual(completed.returncode, 0)
                self.assertEqual(completed.stdout, "")
                for needle in needles:
                    self.assertIn(needle, completed.stderr)
                self.assertFalse((workdir2 / "incoming.json").exists())
                payload = self._read_log(subroot / "log.json")
                self.assertEqual(payload["invariant_errors"], [])

    def test_failure_modes_for_each_new_adapter(self):
        cases = {
            "codex": (
                (
                    "auth-error",
                    ("exited with code 1", "not logged in", "codex login"),
                ),
                (
                    "exit-error",
                    ("exited with code 2", "simulated CLI failure"),
                ),
                (
                    "invalid-json",
                    ("did not contain a valid audit JSON object", "no JSON object found"),
                ),
                (
                    "array",
                    ("did not contain a valid audit JSON object", "got an array"),
                ),
                (
                    "text",
                    ("did not contain a valid audit JSON object", "no JSON object found"),
                ),
            ),
            "gemini": (
                (
                    "auth-error",
                    (
                        "exited with code 1",
                        "Gemini CLI reported an error",
                        "invalid GEMINI_API_KEY",
                    ),
                ),
                (
                    "error-exit0",
                    (
                        "Gemini CLI reported an error",
                        "simulated quota exceeded",
                        "authentication",
                    ),
                ),
                (
                    "exit-error",
                    ("exited with code 2", "simulated CLI failure"),
                ),
                ("empty", ("produced no output",)),
                ("missing-response", ("no 'response' field",)),
                ("empty-response", ("empty response",)),
                ("invalid-wrapper", ("could not parse Gemini CLI JSON output",)),
                (
                    "invalid-json",
                    ("did not contain a valid audit JSON object", "no JSON object found"),
                ),
                (
                    "array",
                    ("did not contain a valid audit JSON object", "got an array"),
                ),
                (
                    "text",
                    ("did not contain a valid audit JSON object", "no JSON object found"),
                ),
            ),
            "deepseek-harness": (
                (
                    "auth-error",
                    ("exited with code 1", "auth_required", "DEEPSEEK_API_KEY"),
                ),
                (
                    "exit-error",
                    ("exited with code 1", "simulated CLI failure"),
                ),
                ("empty", ("produced no output",)),
                (
                    "invalid-json",
                    ("did not contain a valid audit JSON object", "no JSON object found"),
                ),
                (
                    "array",
                    ("did not contain a valid audit JSON object", "got an array"),
                ),
                (
                    "text",
                    ("did not contain a valid audit JSON object", "no JSON object found"),
                ),
            ),
        }
        for adapter, adapter_cases in cases.items():
            for mode, needles in adapter_cases:
                with self.subTest(adapter=adapter, mode=mode):
                    base_root = self.root / f"fail-{adapter}-{mode}"
                    snapshot, workdir = self._packet_in(base_root)
                    log_path = base_root / "log.json"
                    env = self._env(
                        adapter,
                        workdir,
                        log_path,
                        snapshot=snapshot,
                        mode=mode,
                    )
                    completed = self._run_adapter_for(adapter, workdir, env)
                    self.assertNotEqual(completed.returncode, 0)
                    self.assertEqual(completed.stdout, "")
                    for needle in needles:
                        self.assertIn(needle, completed.stderr, completed.stderr)
                    self.assertFalse((workdir / "incoming.json").exists())
                    self.assertEqual(list(workdir.glob(".incoming-*.tmp")), [])
                    payload = self._read_log(log_path)
                    self.assertEqual(payload["mode"], mode)
                    self.assertEqual(payload["invariant_errors"], [])

    def test_run_audit_rejects_invalid_schema_from_each_new_adapter(self):
        for adapter, config in NEW_ADAPTER_CONFIG.items():
            with self.subTest(adapter=adapter):
                base = self.root / f"bad-schema-{adapter}"
                workdir = base / "task"
                output = base / "merged.json"
                log_path = base / "log.json"
                overrides = {
                    config["command_env"]: json.dumps(
                        [sys.executable, str(config["script"])]
                    ),
                    config["fake"].ENV_FAKE_MODE: "bad-schema",
                    config["fake"].ENV_FAKE_LOG: str(log_path),
                }
                with patched_adapter_env(**overrides):
                    with self.assertRaises(HandoffError) as caught:
                        run_audit(
                            make_draft(),
                            self.snapshot,
                            output,
                            adapters.adapter_command(adapter),
                            timeout=120,
                            workdir=workdir,
                        )
                self.assertIn("auditor output is invalid", str(caught.exception))
                self.assertIn("primary_effect", str(caught.exception))
                self.assertFalse(output.exists())
                self.assertTrue((workdir / "incoming.json").is_file())
                self.assertEqual(
                    self._read_log(log_path)["invariant_errors"], []
                )

    def test_fixture_invariants_enforce_restrictions_and_prompt_shape(self):
        for adapter, config in NEW_ADAPTER_CONFIG.items():
            with self.subTest(adapter=adapter):
                workdir = self.root / f"fixture-{adapter}"
                workdir.mkdir()
                snapshot = self.snapshot
                fake = config["fake"]
                prompt = agent_adapter.build_auditor_prompt(
                    task_path=workdir / "TASK.md",
                    request_path=workdir / "request.json",
                    base_path=workdir / "base-audit.json",
                    manifest_path=workdir / "snapshot-manifest.json",
                    snapshot_root=snapshot,
                    workdir=workdir,
                    adapter=adapter,
                )
                if adapter == "codex":
                    args = agent_adapter.build_codex_args(
                        workdir,
                        snapshot,
                        workdir / agent_adapter.CODEX_LAST_MESSAGE_NAME,
                        {},
                    )
                elif adapter == "gemini":
                    args = agent_adapter.build_gemini_args(snapshot, {})
                else:
                    args = agent_adapter.build_dsh_args(snapshot, {})
                with patched_adapter_env(
                    ROUNDWEFT_SNAPSHOT=str(snapshot),
                    ROUNDWEFT_WORKDIR=str(workdir),
                ):
                    self.assertEqual(fake.check_invariants(args, prompt), [])
                    self.assertTrue(
                        any(
                            "threads must use" in error
                            for error in fake.check_invariants(
                                args,
                                prompt.replace(
                                    "threads must use {id, name}", "threads use titles"
                                ),
                            )
                        )
                    )
                    if adapter == "codex":
                        bad_reviewer = list(args)
                        bad_reviewer[bad_reviewer.index("--approvals-reviewer") + 1] = "user"
                        self.assertTrue(
                            any(
                                "--approvals-reviewer" in error
                                for error in fake.check_invariants(bad_reviewer, prompt)
                            )
                        )
                        self.assertTrue(
                            any(
                                "approval_policy" in error or "forbidden" in error
                                for error in fake.check_invariants(
                                    [*args, "--config", "approval_policy=never"], prompt
                                )
                            )
                        )
                        self.assertTrue(
                            any(
                                "--ephemeral" in error
                                for error in fake.check_invariants(
                                    [part for part in args if part != "--ephemeral"],
                                    prompt,
                                )
                            )
                        )
                        self.assertTrue(
                            any(
                                "--add-dir" in error
                                for error in fake.check_invariants(
                                    [*args[:-1], "--add-dir", str(snapshot), "-"],
                                    prompt,
                                )
                            )
                        )
                    elif adapter == "gemini":
                        bad_mode = list(args)
                        bad_mode[bad_mode.index("--approval-mode") + 1] = "yolo"
                        self.assertTrue(
                            any(
                                "--approval-mode" in error
                                for error in fake.check_invariants(bad_mode, prompt)
                            )
                        )
                        self.assertTrue(
                            any(
                                "forbidden" in error
                                for error in fake.check_invariants(
                                    [*args, "--yolo"], prompt
                                )
                            )
                        )
                        self.assertTrue(
                            any(
                                "--skip-trust" in error
                                for error in fake.check_invariants(
                                    [part for part in args if part != "--skip-trust"],
                                    prompt,
                                )
                            )
                        )
                    else:
                        bad_mode = list(args)
                        bad_mode[bad_mode.index("--permission-mode") + 1] = "workspace-write"
                        self.assertTrue(
                            any(
                                "--permission-mode" in error
                                for error in fake.check_invariants(bad_mode, prompt)
                            )
                        )
                        bad_policy = list(args)
                        bad_policy[bad_policy.index("--approval-policy") + 1] = "ask"
                        self.assertTrue(
                            any(
                                "--approval-policy" in error
                                for error in fake.check_invariants(bad_policy, prompt)
                            )
                        )
                        self.assertTrue(
                            any(
                                "--json" in error
                                for error in fake.check_invariants(
                                    [*args[:-1], "--json", "-"], prompt
                                )
                            )
                        )


if __name__ == "__main__":
    unittest.main()
