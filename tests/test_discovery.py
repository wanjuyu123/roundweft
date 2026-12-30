import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from roundweft.discovery import DiscoveryError, infer_rounds
from roundweft.schema import validate_dataset
from roundweft.scaffold import build_initial_dataset

HAS_GIT = shutil.which("git") is not None


def write(path: Path, text: str = "content\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def round_sources(result):
    return [
        {"id": item["id"], "paths": item["paths"], "note": item["note"]}
        for item in result["rounds"]
    ]


def assert_round_paths_safe(test, root: Path, result):
    for item in result["rounds"]:
        test.assertTrue(item["paths"], item)
        for relative in item["paths"]:
            test.assertNotIn("\\", relative)
            test.assertFalse(relative.startswith("/"), relative)
            test.assertNotIn("..", relative.split("/"), relative)
            test.assertNotIn(".roundweft", relative.split("/"), relative)
            test.assertTrue((root / relative).exists(), f"{relative} does not exist")


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Roundweft Tests",
            "-c",
            "user.email=tests@example.invalid",
            "-c",
            "core.autocrlf=false",
            *args,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def init_repo(path: Path, *, commit: bool = True) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q")
    if commit:
        write(path / ".gitkeep", "keep\n")
        git(path, "add", "-A")
        git(path, "commit", "-qm", "chore: initialize test repository")
    return path


def commit_all(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD")


class DeclaredRoundTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.project = self.root / "project"
        write(self.project / "notes" / "round-01.md", "# Round 1\n\nInitial notes.\n")
        write(self.project / "results.csv", "metric,value\nestimate,0.72\n")
        write(self.project / "analysis" / "extra.csv", "x,y\n1,2\n")
        self.rounds_file = self.root / "rounds.json"

    def _write_rounds(self, payload):
        self.rounds_file.write_text(json.dumps(payload), encoding="utf-8")
        return self.rounds_file

    def test_declared_rounds_are_high_confidence_and_preserve_order(self):
        self._write_rounds(
            [
                {
                    "id": "r1",
                    "paths": ["notes/round-01.md"],
                    "note": "Opening notes.",
                },
                {
                    "id": "r2",
                    "paths": ["results.csv", "analysis"],
                    "note": "Result table and analysis folder.",
                },
            ]
        )
        result = infer_rounds(self.project, rounds_file=self.rounds_file)
        self.assertEqual(result["method"], "declared")
        self.assertEqual(result["confidence"], "high")
        self.assertFalse(result["requires_confirmation"])
        self.assertEqual([item["id"] for item in result["rounds"]], ["r1", "r2"])
        self.assertEqual(result["rounds"][0]["paths"], ["notes/round-01.md"])
        self.assertEqual(result["rounds"][0]["note"], "Opening notes.")
        # A declared directory is used as written, not expanded.
        self.assertEqual(result["rounds"][1]["paths"], ["results.csv", "analysis"])
        self.assertEqual(result["rounds"][0]["source"]["kind"], "declared")
        self.assertTrue(result["rounds"][0]["source"]["ref"].endswith("rounds.json"))
        self.assertEqual(result["warnings"], [])
        self.assertIn("2 declared round", result["summary"])

        draft = build_initial_dataset(
            "proj",
            "Project",
            round_sources=round_sources(result),
            extends_future=True,
        )
        self.assertEqual(validate_dataset(draft), [])

        # The rounds file may live inside the project and still be referenced
        # by a project-relative ref.
        inside = self.project / "notes" / "rounds.json"
        inside.write_text(self.rounds_file.read_text(encoding="utf-8"), encoding="utf-8")
        inside_result = infer_rounds(self.project, rounds_file=inside)
        self.assertEqual(
            inside_result["rounds"][0]["source"]["ref"], "notes/rounds.json"
        )

    def test_declared_rounds_file_wins_over_git_and_strategy(self):
        if not HAS_GIT:
            self.skipTest("git is not available")
        repo = init_repo(self.root / "repo", commit=False)
        project = repo / "sub" / "project"
        write(project / "results.csv", "metric,value\nestimate,0.72\n")
        write(project / "notes" / "one.md", "one\n")
        commit_all(repo, "first")
        write(project / "notes" / "two.md", "two\n")
        commit_all(repo, "second")
        self._write_rounds([{"id": "01", "paths": ["results.csv"]}])
        result = infer_rounds(project, rounds_file=self.rounds_file, strategy="git")
        self.assertEqual(result["method"], "declared")
        self.assertEqual([item["id"] for item in result["rounds"]], ["01"])

    def test_declared_paths_are_normalized(self):
        write(self.project / "notes" / "nested.md", "nested\n")
        self._write_rounds([{"id": "01", "paths": ["./notes//nested.md"]}])
        result = infer_rounds(self.project, rounds_file=self.rounds_file)
        self.assertEqual(result["rounds"][0]["paths"], ["notes/nested.md"])

    def test_invalid_declared_rounds_are_rejected_with_actionable_errors(self):
        write(self.project / ".roundweft" / "state.json", "{}\n")
        write(self.project / ".git" / "config", "[core]\n")
        (self.project / "empty-dir").mkdir()
        self.rounds_file.write_text("{not json", encoding="utf-8")
        with self.assertRaises(DiscoveryError) as caught:
            infer_rounds(self.project, rounds_file=self.rounds_file)
        self.assertIn("not valid JSON", str(caught.exception))

        cases = {
            "not-list": {"id": "01", "paths": ["results.csv"]},
            "empty-list": [],
            "empty-id": [{"id": " ", "paths": ["results.csv"]}],
            "missing-id": [{"paths": ["results.csv"]}],
            "duplicate-id": [
                {"id": "01", "paths": ["results.csv"]},
                {"id": "01", "paths": ["notes/round-01.md"]},
            ],
            "empty-paths": [{"id": "01", "paths": []}],
            "missing-path": [{"id": "01", "paths": ["missing.csv"]}],
            "parent-escape": [{"id": "01", "paths": ["../outside.md"]}],
            "absolute-path": [{"id": "01", "paths": ["/tmp/outside.md"]}],
            "drive-path": [{"id": "01", "paths": ["C:/outside.md"]}],
            "backslash-path": [{"id": "01", "paths": ["notes\\round-01.md"]}],
            "state-path": [{"id": "01", "paths": [".roundweft/state.json"]}],
            "git-path": [{"id": "01", "paths": [".git/config"]}],
            "empty-directory": [{"id": "01", "paths": ["empty-dir"]}],
            "bad-note": [{"id": "01", "paths": ["results.csv"], "note": 7}],
            "duplicate-path": [
                {"id": "01", "paths": ["results.csv", "./results.csv"]}
            ],
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                self._write_rounds(payload)
                with self.assertRaises(DiscoveryError):
                    infer_rounds(self.project, rounds_file=self.rounds_file)

        with self.assertRaises(DiscoveryError) as caught:
            infer_rounds(
                self.project, rounds_file=self.root / "missing-rounds.json"
            )
        self.assertIn("not found", str(caught.exception))

    def test_declared_rounds_respect_max_rounds(self):
        self._write_rounds(
            [
                {"id": "01", "paths": ["results.csv"]},
                {"id": "02", "paths": ["notes/round-01.md"]},
                {"id": "03", "paths": ["analysis"]},
            ]
        )
        with self.assertRaises(DiscoveryError) as caught:
            infer_rounds(self.project, rounds_file=self.rounds_file, max_rounds=2)
        self.assertIn("max_rounds", str(caught.exception))


class RoundPathTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "project"

    def test_round_directories_files_and_natural_numeric_order(self):
        write(self.project / "round-01" / "data.csv", "a,b\n1,2\n")
        write(self.project / "round-01" / "notes.md", "first\n")
        write(self.project / "round-2" / "data.csv", "a,b\n3,4\n")
        write(self.project / "notes" / "round-03.md", "# Round 03 — Third pass\n")
        write(self.project / "round-10" / "data.csv", "a,b\n5,6\n")
        result = infer_rounds(self.project, strategy="round-paths")
        self.assertEqual(result["method"], "round-paths")
        self.assertEqual(result["confidence"], "medium")
        self.assertFalse(result["requires_confirmation"])
        refs = [item["source"]["ref"] for item in result["rounds"]]
        self.assertEqual(
            refs,
            ["round-01", "round-2", "notes/round-03.md", "round-10"],
        )
        self.assertEqual([item["id"] for item in result["rounds"]], ["01", "02", "03", "04"])
        self.assertEqual(
            result["rounds"][0]["paths"],
            ["round-01/data.csv", "round-01/notes.md"],
        )
        self.assertEqual(result["rounds"][1]["paths"], ["round-2/data.csv"])
        self.assertEqual(result["rounds"][2]["paths"], ["notes/round-03.md"])
        self.assertEqual(result["rounds"][3]["paths"], ["round-10/data.csv"])
        self.assertTrue(all(item["source"]["kind"] == "round-path" for item in result["rounds"]))
        self.assertTrue(any("inferred from round-like path names" in item for item in result["warnings"]))
        self.assertIn("path name", result["rounds"][0]["note"])
        # A Markdown heading is a friendlier title than the path; the path
        # stays in source/note and the round sources.
        self.assertEqual(result["rounds"][2]["title"], "Round 03 — Third pass")
        self.assertEqual(result["rounds"][2]["source"]["ref"], "notes/round-03.md")
        self.assertEqual(result["rounds"][0]["title"], "round-01")
        assert_round_paths_safe(self, self.project, result)

        draft = build_initial_dataset(
            "proj", "Project", round_sources=round_sources(result), extends_future=True
        )
        self.assertEqual(validate_dataset(draft), [])

    def test_rounds_container_children_and_iteration_patterns(self):
        write(self.project / "rounds" / "01-baseline" / "results.csv", "m,v\ne,1\n")
        write(self.project / "rounds" / "02-followup" / "notes.md", "followup\n")
        write(self.project / "rounds" / "03.md", "third\n")
        write(self.project / "rounds" / "README.md", "not a round\n")
        write(self.project / "rounds" / "2026-annual-plan.md", "not a round\n")
        write(self.project / "iterations" / "week-01" / "log.md", "week one\n")
        write(self.project / "days" / "day-2.md", "day two\n")
        write(self.project / "sessions" / "session-3" / "notes.md", "session three\n")
        result = infer_rounds(self.project, strategy="round-paths")
        refs = [item["source"]["ref"] for item in result["rounds"]]
        self.assertEqual(
            refs,
            [
                "iterations/week-01",
                "rounds/01-baseline",
                "days/day-2.md",
                "rounds/02-followup",
                "rounds/03.md",
                "sessions/session-3",
            ],
        )
        self.assertEqual([item["id"] for item in result["rounds"]], ["01", "02", "03", "04", "05", "06"])
        self.assertEqual(result["confidence"], "medium")
        baseline = next(
            item for item in result["rounds"] if item["source"]["ref"] == "rounds/01-baseline"
        )
        self.assertEqual(baseline["paths"], ["rounds/01-baseline/results.csv"])
        safe = next(
            item for item in result["rounds"] if item["source"]["ref"] == "days/day-2.md"
        )
        self.assertEqual(safe["paths"], ["days/day-2.md"])

    def test_round_files_with_the_same_number_are_merged_across_directories(self):
        write(
            self.project / "notes" / "round-01.md",
            "# Round 01 — Pilot\n\nInitial synthetic record.\n",
        )
        write(self.project / "results" / "round-01.csv", "metric,value\nestimate,0.4\n")
        write(self.project / "round-02" / "results.csv", "metric,value\nestimate,0.5\n")
        write(
            self.project / "notes" / "round-02.md",
            "# Round 02 — Follow-up\n\nSynthetic follow-up.\n",
        )
        write(
            self.project / "notes" / "round-03.md",
            "# Round 03 — Replication\n\nSynthetic replication.\n",
        )
        write(self.project / "results" / "round-03.csv", "metric,value\nestimate,0.6\n")

        result = infer_rounds(self.project, strategy="round-paths")
        self.assertEqual([item["id"] for item in result["rounds"]], ["01", "02", "03"])
        self.assertEqual(result["confidence"], "medium")
        self.assertFalse(result["requires_confirmation"])

        first, second, third = result["rounds"]
        self.assertEqual(
            first["paths"],
            ["notes/round-01.md", "results/round-01.csv"],
        )
        self.assertEqual(first["source"]["ref"], "notes/round-01.md")
        self.assertEqual(first["title"], "Round 01 — Pilot")
        self.assertIn("notes/round-01.md", first["note"])
        self.assertIn("results/round-01.csv", first["note"])
        self.assertIn("2 file(s) across 2 markers", first["note"])

        # A same-number directory and note file also describe one round.
        self.assertEqual(second["source"]["ref"], "round-02")
        self.assertEqual(second["title"], "round-02")
        self.assertEqual(
            second["paths"],
            ["notes/round-02.md", "round-02/results.csv"],
        )

        self.assertEqual(third["source"]["ref"], "notes/round-03.md")
        self.assertEqual(
            third["paths"],
            ["notes/round-03.md", "results/round-03.csv"],
        )
        self.assertIn(
            "same marker and number",
            " ".join(result["assumptions"]),
        )

    def test_merged_round_markers_do_not_merge_unrelated_conventions(self):
        write(self.project / "notes" / "round-01.md", "# Round 01\n")
        write(self.project / "notes" / "week-01.md", "# Week 01\n")
        result = infer_rounds(self.project, strategy="round-paths")
        self.assertEqual(len(result["rounds"]), 2)
        self.assertEqual(
            {item["source"]["ref"] for item in result["rounds"]},
            {"notes/round-01.md", "notes/week-01.md"},
        )
        self.assertEqual(
            [item["paths"] for item in result["rounds"]],
            [["notes/round-01.md"], ["notes/week-01.md"]],
        )

    def test_single_round_spread_over_multiple_files_is_one_low_confidence_round(self):
        write(self.project / "notes" / "round-01.md", "# Round 01\n")
        write(self.project / "results" / "round-01.csv", "m,v\ne,1\n")
        result = infer_rounds(self.project, strategy="round-paths")
        self.assertEqual(len(result["rounds"]), 1)
        self.assertEqual(
            result["rounds"][0]["paths"],
            ["notes/round-01.md", "results/round-01.csv"],
        )
        self.assertEqual(result["confidence"], "low")
        self.assertTrue(result["requires_confirmation"])

    def test_hidden_state_and_machinery_paths_are_excluded(self):
        write(self.project / "round-01" / "data.csv", "a,b\n1,2\n")
        write(self.project / "round-02" / "data.csv", "a,b\n3,4\n")
        write(self.project / ".roundweft" / "round-99" / "state.md", "state\n")
        write(self.project / ".roundweft" / "round-98.md", "state\n")
        write(self.project / ".git" / "round-77.md", "git\n")
        write(self.project / "__pycache__" / "round-76.md", "cache\n")
        write(self.project / "round-05" / ".hidden.md", "hidden\n")
        write(self.project / "round-05" / "visible.md", "visible\n")
        result = infer_rounds(self.project, strategy="round-paths")
        refs = [item["source"]["ref"] for item in result["rounds"]]
        self.assertEqual(refs, ["round-01", "round-02", "round-05"])
        all_paths = [path for item in result["rounds"] for path in item["paths"]]
        self.assertFalse(any(".roundweft" in path or ".git" in path for path in all_paths))
        self.assertFalse(any("round-99" in path or "round-98" in path for path in all_paths))
        self.assertNotIn("round-05/.hidden.md", all_paths)
        self.assertIn("round-05/visible.md", all_paths)
        assert_round_paths_safe(self, self.project, result)

    def test_conservative_regex_does_not_treat_ordinary_names_as_rounds(self):
        write(self.project / "roundtable" / "notes.md", "not a round\n")
        write(self.project / "weekend.md", "not a round\n")
        write(self.project / "round-01-notes.md", "ordinary note\n")
        with self.assertRaises(DiscoveryError) as caught:
            infer_rounds(self.project, strategy="round-paths")
        self.assertIn("--rounds-file", str(caught.exception))
        self.assertIn("round-01", str(caught.exception))

    def test_single_round_path_is_low_confidence_and_requires_confirmation(self):
        write(self.project / "round-01" / "data.csv", "a,b\n1,2\n")
        result = infer_rounds(self.project, strategy="round-paths")
        self.assertEqual(result["method"], "round-paths")
        self.assertEqual(result["confidence"], "low")
        self.assertTrue(result["requires_confirmation"])
        self.assertEqual([item["id"] for item in result["rounds"]], ["01"])
        accepted = infer_rounds(
            self.project, strategy="round-paths", accept_inferred=True
        )
        self.assertEqual(accepted["confidence"], "low")
        self.assertFalse(accepted["requires_confirmation"])

    def test_explicit_round_structure_wins_over_single_commit(self):
        if not HAS_GIT:
            self.skipTest("git is not available")
        repo = init_repo(Path(self._tmp.name) / "repo", commit=False)
        self.project = repo / "sub" / "project"
        write(self.project / "round-01" / "a.csv", "a\n1\n")
        write(self.project / "round-02" / "b.csv", "b\n2\n")
        commit_all(repo, "single commit with two round folders")
        result = infer_rounds(self.project)
        self.assertEqual(result["method"], "round-paths")
        self.assertEqual(result["confidence"], "medium")
        self.assertEqual(len(result["rounds"]), 2)
        self.assertTrue(any("single commit" in item for item in result["warnings"]))

    def test_round_paths_respect_max_rounds(self):
        for number in (1, 2, 3):
            write(self.project / f"round-{number:02d}" / "a.csv", "a\n1\n")
        with self.assertRaises(DiscoveryError):
            infer_rounds(self.project, strategy="round-paths", max_rounds=2)

    def test_empty_round_directory_is_ignored(self):
        write(self.project / "round-01" / "a.csv", "a\n1\n")
        write(self.project / "round-02" / "notes.md", "two\n")
        (self.project / "round-03").mkdir()
        result = infer_rounds(self.project, strategy="round-paths")
        refs = [item["source"]["ref"] for item in result["rounds"]]
        self.assertEqual(refs, ["round-01", "round-02"])


@unittest.skipUnless(HAS_GIT, "git is not available")
class GitHistoryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.repo = init_repo(self.root / "repo", commit=False)
        self.project = self.repo / "nested" / "project"
        self.project.mkdir(parents=True)

    def test_nested_project_git_history_is_medium_confidence(self):
        write(self.repo / "outside.txt", "outside\n")
        write(self.project / "results.csv", "metric,value\nestimate,0.72\n")
        write(self.project / "notes" / "first.md", "# First\n")
        write(self.project / "obsolete.md", "will be deleted\n")
        first = commit_all(self.repo, "round one: initial estimate")
        write(self.repo / "outside.txt", "outside v2\n")
        commit_all(self.repo, "outside only change")
        write(self.project / "notes" / "first.md", "# First\n\nmore\n")
        write(self.project / "analysis" / "second.md", "# Second\n")
        (self.project / "obsolete.md").unlink()
        second = commit_all(self.repo, "round two: analyse")
        write(self.project / ".roundweft" / "state.json", "{}\n")
        commit_all(self.repo, "state only change")

        result = infer_rounds(self.project)
        self.assertEqual(result["method"], "git-history")
        self.assertEqual(result["confidence"], "medium")
        self.assertFalse(result["requires_confirmation"])
        self.assertTrue(
            any("activity evidence" in warning for warning in result["warnings"])
        )
        self.assertEqual([item["id"] for item in result["rounds"]], ["01", "02"])
        self.assertEqual(
            [item["title"] for item in result["rounds"]],
            ["round one: initial estimate", "round two: analyse"],
        )
        self.assertEqual(
            result["rounds"][0]["paths"],
            ["notes/first.md", "results.csv"],
        )
        self.assertEqual(
            result["rounds"][1]["paths"],
            ["analysis/second.md", "notes/first.md"],
        )
        self.assertEqual(result["rounds"][0]["source"]["kind"], "git")
        self.assertEqual(result["rounds"][0]["source"]["ref"], first)
        self.assertEqual(result["rounds"][1]["source"]["ref"], second)
        self.assertEqual(len(result["rounds"][0]["source"]["ref"]), len(first))
        self.assertGreaterEqual(len(first), 40)
        self.assertEqual(
            result["rounds"][0]["source"]["subject"], "round one: initial estimate"
        )
        self.assertIn("T", result["rounds"][0]["source"]["date"])
        for item, commit_hash in zip(result["rounds"], (first, second)):
            self.assertIn(commit_hash[:8], item["note"])
            self.assertIn(item["source"]["date"], item["note"])
        self.assertFalse(
            any(
                ".roundweft" in path
                for item in result["rounds"]
                for path in item["paths"]
            )
        )
        self.assertTrue(
            any("Skipped 1 git commit" in item for item in result["warnings"])
        )
        assumptions = " ".join(result["assumptions"])
        self.assertIn("One git commit", assumptions)
        self.assertIn("oldest to newest", assumptions)
        self.assertIn("2 round(s) from git history", result["summary"])
        assert_round_paths_safe(self, self.project, result)

        draft = build_initial_dataset(
            "proj", "Project", round_sources=round_sources(result), extends_future=True
        )
        self.assertEqual(validate_dataset(draft), [])

    def test_deleted_files_use_whole_project_source_with_explanation(self):
        write(self.project / "gone.md", "temporary\n")
        commit_all(self.repo, "add temporary note")
        (self.project / "gone.md").unlink()
        commit_all(self.repo, "remove temporary note")
        write(self.project / "notes" / "keep.md", "kept\n")
        commit_all(self.repo, "add kept note")
        result = infer_rounds(self.project)
        self.assertEqual(len(result["rounds"]), 3)
        self.assertEqual(result["rounds"][0]["paths"], ["."])
        self.assertEqual(result["rounds"][1]["paths"], ["."])
        self.assertEqual(result["rounds"][2]["paths"], ["notes/keep.md"])
        for index in (0, 1):
            self.assertIn("No changed file", result["rounds"][index]["note"])
            self.assertIn(
                "the whole project is used as the round source",
                result["rounds"][index]["note"],
            )
        self.assertTrue(any("using '.' as the round source" in w for w in result["warnings"]))
        self.assertTrue(any("no surviving changed files" in a for a in result["assumptions"]))
        draft = build_initial_dataset(
            "proj", "Project", round_sources=round_sources(result), extends_future=True
        )
        self.assertEqual(validate_dataset(draft), [])

    def test_git_preferred_over_explicit_round_paths_with_warning(self):
        write(self.project / "round-01" / "a.csv", "a\n1\n")
        commit_all(self.repo, "first commit")
        write(self.project / "round-02" / "b.csv", "b\n2\n")
        commit_all(self.repo, "second commit")
        result = infer_rounds(self.project)
        self.assertEqual(result["method"], "git-history")
        self.assertEqual(len(result["rounds"]), 2)
        self.assertTrue(
            any("Both git history" in item and "round-like" in item for item in result["warnings"])
        )

    def test_single_commit_requires_confirmation(self):
        write(self.project / "results.csv", "metric,value\nestimate,0.72\n")
        write(self.project / "notes.md", "# Notes\n")
        only = commit_all(self.repo, "initial research record")
        result = infer_rounds(self.project)
        self.assertEqual(result["method"], "git-history")
        self.assertEqual(result["confidence"], "low")
        self.assertTrue(result["requires_confirmation"])
        self.assertEqual([item["id"] for item in result["rounds"]], ["01"])
        self.assertEqual(result["rounds"][0]["source"]["ref"], only)
        self.assertTrue(any("Only one commit" in item for item in result["warnings"]))
        accepted = infer_rounds(self.project, accept_inferred=True)
        self.assertEqual(accepted["confidence"], "low")
        self.assertFalse(accepted["requires_confirmation"])

    def test_git_respects_max_rounds(self):
        for number in (1, 2, 3):
            write(self.project / f"file-{number}.md", f"file {number}\n")
            commit_all(self.repo, f"round {number}")
        with self.assertRaises(DiscoveryError) as caught:
            infer_rounds(self.project, max_rounds=2)
        self.assertIn("max_rounds", str(caught.exception))

    def test_auto_git_limit_falls_back_to_explicit_round_paths(self):
        write(self.project / "round-01" / "a.csv", "a\n1\n")
        commit_all(self.repo, "first research commit")
        write(self.project / "round-02" / "b.csv", "b\n2\n")
        commit_all(self.repo, "second research commit")
        write(self.project / "notes.md", "# Extra activity\n")
        commit_all(self.repo, "third research commit")
        result = infer_rounds(self.project, max_rounds=2)
        self.assertEqual(result["method"], "round-paths")
        self.assertEqual(len(result["rounds"]), 2)
        self.assertEqual([item["source"]["ref"] for item in result["rounds"]], ["round-01", "round-02"])
        self.assertTrue(
            any("Git history has more than 2 commit(s)" in item for item in result["warnings"])
        )
        self.assertTrue(any("max_rounds" in item for item in result["warnings"]))
        with self.assertRaises(DiscoveryError) as caught:
            infer_rounds(self.project, strategy="git", max_rounds=2)
        self.assertIn("max_rounds", str(caught.exception))

    def test_git_not_repository_and_empty_repository(self):
        empty = init_repo(self.root / "empty", commit=False)
        write(empty / "notes.md", "note\n")
        with self.assertRaises(DiscoveryError) as caught:
            infer_rounds(empty, strategy="git")
        self.assertIn("--rounds-file", str(caught.exception))
        # A repository without commits falls back to mtime in auto mode.
        fallback = infer_rounds(empty)
        self.assertEqual(fallback["method"], "mtime")
        self.assertTrue(fallback["requires_confirmation"])
        # A plain directory is not a repository.
        plain = self.root / "plain"
        write(plain / "notes.md", "note\n")
        with self.assertRaises(DiscoveryError):
            infer_rounds(plain, strategy="git")


class DatedWorkdirTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.project = self.root / "project"

    def _dated_dir(self, name: str, relative_file: str, when: datetime) -> Path:
        directory = self.project / name
        write(directory / relative_file, "synthetic content\n")
        stamp = when.timestamp()
        os.utime(directory, (stamp, stamp))
        return directory

    def test_date_stamped_workdirs_use_date_then_directory_mtime(self):
        self._dated_dir(
            "explore_20250115", "a.csv", datetime(2025, 1, 15, 10, tzinfo=timezone.utc)
        )
        self._dated_dir(
            "explore_20250115_sectors",
            "b.csv",
            datetime(2025, 1, 15, 11, tzinfo=timezone.utc),
        )
        self._dated_dir(
            "explore_20250116_joint",
            "README.md",
            datetime(2025, 1, 16, 9, tzinfo=timezone.utc),
        )
        self._dated_dir(
            "explore_20250116_rq",
            "nested/c.csv",
            datetime(2025, 1, 16, 10, tzinfo=timezone.utc),
        )
        # These are not research-activity round directories and must not become rounds.
        write(self.project / "data_20250115" / "raw.csv", "x\n1\n")
        write(self.project / "backup_20250116" / "old.txt", "old\n")
        write(self.project / "nested" / "explore_20250116_x" / "x.md", "x\n")

        result = infer_rounds(self.project)
        self.assertEqual(result["method"], "dated-workdirs")
        self.assertEqual(result["confidence"], "medium")
        self.assertFalse(result["requires_confirmation"])
        self.assertEqual(
            [item["source"]["ref"] for item in result["rounds"]],
            [
                "explore_20250115",
                "explore_20250115_sectors",
                "explore_20250116_joint",
                "explore_20250116_rq",
            ],
        )
        self.assertEqual(
            [item["source"]["kind"] for item in result["rounds"]],
            ["dated-workdir"] * 4,
        )
        self.assertEqual(
            [item["source"]["date"] for item in result["rounds"]],
            ["2025-01-15", "2025-01-15", "2025-01-16", "2025-01-16"],
        )
        self.assertEqual(
            result["rounds"][3]["paths"], ["explore_20250116_rq/nested/c.csv"]
        )
        self.assertTrue(
            any("directory modification time" in line for line in result["assumptions"])
        )
        assert_round_paths_safe(self, self.project, result)
        draft = build_initial_dataset(
            "dated-demo",
            "Dated demo",
            round_sources=round_sources(result),
        )
        errors = validate_dataset(draft)
        self.assertEqual(errors, [])

    def test_same_date_equal_mtimes_require_confirmation(self):
        same = datetime(2025, 1, 16, 9, tzinfo=timezone.utc)
        self._dated_dir("analysis_20250116_a", "a.csv", same)
        self._dated_dir("analysis_20250116_b", "b.csv", same)
        result = infer_rounds(self.project)
        self.assertEqual(result["method"], "dated-workdirs")
        self.assertEqual(result["confidence"], "low")
        self.assertTrue(result["requires_confirmation"])
        self.assertTrue(
            any("relative order cannot be inferred" in line for line in result["warnings"])
        )
        accepted = infer_rounds(self.project, accept_inferred=True)
        self.assertFalse(accepted["requires_confirmation"])
        self.assertEqual(accepted["confidence"], "low")

    def test_strategy_pins_dated_workdirs_and_single_dir_is_low_confidence(self):
        self._dated_dir(
            "study_2025-01-16", "a.csv", datetime(2025, 1, 16, 9, tzinfo=timezone.utc)
        )
        result = infer_rounds(self.project, strategy="dated-workdirs")
        self.assertEqual(result["method"], "dated-workdirs")
        self.assertEqual(result["confidence"], "low")
        self.assertTrue(result["requires_confirmation"])
        self.assertEqual(result["rounds"][0]["source"]["date"], "2025-01-16")

    def test_explicit_round_paths_win_over_dated_workdirs(self):
        write(self.project / "notes" / "round-01.md", "# One\n")
        write(self.project / "notes" / "round-02.md", "# Two\n")
        self._dated_dir(
            "explore_20250115", "a.csv", datetime(2025, 1, 15, 10, tzinfo=timezone.utc)
        )
        self._dated_dir(
            "explore_20250116", "b.csv", datetime(2025, 1, 16, 10, tzinfo=timezone.utc)
        )
        result = infer_rounds(self.project)
        self.assertEqual(result["method"], "round-paths")
        pinned = infer_rounds(self.project, strategy="dated-workdirs")
        self.assertEqual(pinned["method"], "dated-workdirs")


class MtimeFallbackTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.project = self.root / "project"
        self.now = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)

    def _touch(self, relative: str, when: datetime) -> Path:
        path = write(self.project / relative, f"{relative}\n")
        stamp = when.timestamp()
        os.utime(path, (stamp, stamp))
        return path

    def test_mtime_is_low_confidence_requires_confirmation_and_groups_by_day(self):
        day_one = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
        day_two = datetime(2026, 1, 6, 9, 0, tzinfo=timezone.utc)
        self._touch("analysis/a.csv", day_one)
        self._touch("analysis/b.csv", day_one)
        self._touch("figures/c.png", day_two)
        self._touch("root.md", day_two)
        result = infer_rounds(self.project, now=self.now)
        self.assertEqual(result["method"], "mtime")
        self.assertEqual(result["confidence"], "low")
        self.assertTrue(result["requires_confirmation"])
        self.assertEqual(
            [item["source"]["ref"] for item in result["rounds"]],
            ["analysis", ".", "figures"],
        )
        self.assertEqual([item["id"] for item in result["rounds"]], ["01", "02", "03"])
        self.assertEqual(
            result["rounds"][0]["paths"], ["analysis/a.csv", "analysis/b.csv"]
        )
        self.assertEqual(result["rounds"][1]["paths"], ["root.md"])
        self.assertEqual(result["rounds"][2]["paths"], ["figures/c.png"])
        self.assertEqual(result["rounds"][0]["source"]["kind"], "mtime")
        self.assertEqual(result["rounds"][0]["source"]["date"], "2026-01-05")
        self.assertEqual(result["rounds"][1]["source"]["date"], "2026-01-06")
        self.assertTrue(any("modification times" in item for item in result["warnings"]))
        self.assertTrue(any("requires explicit confirmation" in item for item in result["warnings"]))
        self.assertIn("2026-01-05", result["rounds"][0]["title"])
        assert_round_paths_safe(self, self.project, result)

        accepted = infer_rounds(
            self.project, now=self.now, accept_inferred=True
        )
        self.assertEqual(accepted["confidence"], "low")
        self.assertFalse(accepted["requires_confirmation"])

    def test_future_mtimes_are_clamped_to_now(self):
        future = datetime(2026, 2, 1, 9, 0, tzinfo=timezone.utc)
        self._touch("notes.md", future)
        result = infer_rounds(self.project, strategy="mtime", now=self.now)
        self.assertEqual(result["rounds"][0]["source"]["date"], "2026-01-10")

    def test_mtime_not_used_when_better_candidates_exist(self):
        self._touch("round-01/a.csv", datetime(2026, 1, 5, tzinfo=timezone.utc))
        self._touch("round-02/b.csv", datetime(2026, 1, 6, tzinfo=timezone.utc))
        result = infer_rounds(self.project, now=self.now)
        self.assertEqual(result["method"], "round-paths")
        self.assertEqual(result["confidence"], "medium")

    def test_ordinary_mixed_research_directory_requires_confirmation(self):
        # A typical empirical project without round-named files or folders must
        # not be presented as a high-confidence research timeline.
        self._touch("analysis.py", datetime(2026, 1, 5, 9, tzinfo=timezone.utc))
        self._touch("dofiles/clean.do", datetime(2026, 1, 5, 10, tzinfo=timezone.utc))
        self._touch("paper/main.tex", datetime(2026, 1, 6, 9, tzinfo=timezone.utc))
        self._touch("data/raw.csv", datetime(2026, 1, 6, 10, tzinfo=timezone.utc))
        self._touch("README.md", datetime(2026, 1, 7, 9, tzinfo=timezone.utc))
        result = infer_rounds(self.project, now=self.now)
        self.assertEqual(result["method"], "mtime")
        self.assertEqual(result["confidence"], "low")
        self.assertTrue(result["requires_confirmation"])
        self.assertTrue(
            any("requires explicit confirmation" in warning for warning in result["warnings"])
        )
        accepted = infer_rounds(self.project, now=self.now, accept_inferred=True)
        self.assertFalse(accepted["requires_confirmation"])
        self.assertEqual(accepted["confidence"], "low")

    def test_empty_project_raises_with_guidance(self):
        self.project.mkdir(parents=True)
        with self.assertRaises(DiscoveryError) as caught:
            infer_rounds(self.project)
        message = str(caught.exception)
        self.assertIn("--rounds-file", message)
        self.assertIn("git", message)
        self.assertIn("round-01", message)

        write(self.project / ".roundweft" / "state.json", "{}\n")
        write(self.project / ".git" / "config", "[core]\n")
        with self.assertRaises(DiscoveryError):
            infer_rounds(self.project)

    def test_invalid_arguments_are_rejected(self):
        self._touch("notes.md", self.now)
        with self.assertRaises(DiscoveryError):
            infer_rounds(self.project, strategy="unknown")
        with self.assertRaises(DiscoveryError):
            infer_rounds(self.project, max_rounds=0)
        with self.assertRaises(DiscoveryError):
            infer_rounds(self.project, max_rounds=True)
        with self.assertRaises(DiscoveryError):
            infer_rounds(self.project, now="not-a-date")
        with self.assertRaises(DiscoveryError):
            infer_rounds(self.root / "missing-project")
        with self.assertRaises(DiscoveryError):
            infer_rounds(self.project, exclude_paths=["../escape"])
        with self.assertRaises(DiscoveryError):
            infer_rounds(self.project, strategy="declared")

    def test_strategy_can_pin_mtime_even_with_round_paths(self):
        self._touch("round-01/a.csv", datetime(2026, 1, 5, tzinfo=timezone.utc))
        self._touch("round-02/b.csv", datetime(2026, 1, 6, tzinfo=timezone.utc))
        result = infer_rounds(self.project, strategy="mtime", now=self.now)
        self.assertEqual(result["method"], "mtime")
        self.assertEqual(
            [item["source"]["ref"] for item in result["rounds"]],
            ["round-01", "round-02"],
        )


class CrossMethodTests(unittest.TestCase):
    def test_explicit_excludes_custom_state_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            write(project / "analysis" / "a.csv", "x\n1\n")
            write(project / "round-01" / "notes.md", "one\n")
            write(project / "round-02" / "notes.md", "two\n")
            write(project / "monitor-state" / "runs" / "0001" / "report.html", "<html/>\n")
            result = infer_rounds(
                project,
                strategy="round-paths",
                exclude_paths=["monitor-state"],
            )
            refs = [item["source"]["ref"] for item in result["rounds"]]
            self.assertEqual(refs, ["round-01", "round-02"])
            self.assertFalse(
                any(
                    "monitor-state" in path
                    for item in result["rounds"]
                    for path in item["paths"]
                )
            )


if __name__ == "__main__":
    unittest.main()
