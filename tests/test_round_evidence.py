"""Acceptance tests for per-round historical evidence in Semantic monitor.

Counterfactual (P0): two projects end with byte-identical final Git trees.
Round 02 overwrote every file with an IV analysis and an estimate of -0.23, so
both current trees say -0.23 and both final trees are the same.  Round 01
differed: project A ran OLS and recorded 0.15; project B ran Poisson and
recorded 0.87.

The history auditor fixture (``tests/fixtures/history_auditor.py``) reads each
round's own historical ``files_root`` from ``round-evidence.json``.  Therefore
round 01's value check must verify against 0.15 for A and 0.87 for B, while
round 02's verifies against -0.23.  The values report keeps the current-tree
result alongside so the history-vs-current distinction stays visible, and a
regression test confirms that current-snapshot-only verification cannot satisfy
the round-01 historical assertion.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.monitor import run_monitor
from roundweft.verification import run_verification, verification_status

ROOT = Path(__file__).resolve().parents[1]
AUDITOR = ROOT / "tests" / "fixtures" / "history_auditor.py"
MONITOR_AUDITOR = ROOT / "tests" / "fixtures" / "monitor_auditor.py"
HAS_GIT = shutil.which("git") is not None
NOW = "2026-01-01T00:00:00Z"

FILES = ("results.csv", "analysis.do", "notes.md")
EXPECTED_ROUND_ONE = {"A": 0.15, "B": 0.87}
CURRENT_ESTIMATE = -0.23
OBSERVATIONS_NAME = ".history-auditor-observations.json"


def results_csv(estimate: str) -> str:
    return f"metric,value\nestimate,{estimate}\n"


ROUND_ONE = {
    "A": {
        "estimate": "0.15",
        "method": "OLS",
        "results": results_csv("0.15"),
        "analysis": (
            "* Round 01 baseline specification (OLS).\n"
            "regress outcome treatment controls, robust\n"
            "estimates store main\n"
        ),
        "notes": "# Round 01 analysis notes\n\nOLS baseline estimate: 0.15.\n",
    },
    "B": {
        "estimate": "0.87",
        "method": "Poisson",
        "results": results_csv("0.87"),
        "analysis": (
            "* Round 01 baseline specification (Poisson).\n"
            "poisson outcome treatment controls, robust\n"
            "estimates store main\n"
        ),
        "notes": "# Round 01 analysis notes\n\nPoisson baseline estimate: 0.87.\n",
    },
}

ROUND_TWO = {
    "estimate": "-0.23",
    "results": results_csv("-0.23"),
    "analysis": (
        "* Round 02 revised specification (IV).\n"
        "ivregress 2sls outcome controls (treatment = instrument), robust\n"
        "estimates store main\n"
    ),
    "notes": "# Round 02 analysis notes\n\nIV estimate: -0.23.\n",
}


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_file(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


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
            "-c",
            "commit.gpgsign=false",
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
            f"git {' '.join(args)} failed: "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def git_bytes(repo: Path, *args: str) -> bytes:
    """Run git and return stdout exactly, with no decoding or stripping."""
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode != 0:
        detail = (result.stderr or b"").decode("utf-8", "replace").strip()
        raise AssertionError(f"git {' '.join(args)} failed: {detail}")
    return result.stdout


def repo_config_value(repo: Path, key: str) -> str:
    """Read a repo-local config value, ignoring any `git -c` overrides."""
    return git_bytes(repo, "config", "--local", "--get", key).decode("utf-8").strip()


def write_round(project: Path, spec: dict[str, str]) -> None:
    (project / "results.csv").write_bytes(spec["results"].encode("utf-8"))
    (project / "analysis.do").write_bytes(spec["analysis"].encode("utf-8"))
    (project / "notes.md").write_bytes(spec["notes"].encode("utf-8"))


def build_project(root: Path, label: str) -> dict:
    """Create a two-commit repo: round 01 differs by label, round 02 is IV."""
    project = root / f"project-{label}"
    project.mkdir(parents=True)
    git(project, "init", "-q")
    # Commit LF blobs: line-ending conversion is off at add/commit time (the
    # `git()` helper also passes -c core.autocrlf=false on every invocation).
    git(project, "config", "core.autocrlf", "false")
    git(project, "config", "core.eol", "lf")
    first_spec = ROUND_ONE[label]
    write_round(project, first_spec)
    git(project, "add", "-A")
    git(
        project,
        "commit",
        "-qm",
        f"round 01: {first_spec['method']} baseline estimate "
        f"{first_spec['estimate']}",
    )
    first = git(project, "rev-parse", "HEAD")
    write_round(project, ROUND_TWO)
    git(project, "add", "-A")
    git(
        project,
        "commit",
        "-qm",
        f"round 02: switch to IV estimate {ROUND_TWO['estimate']}",
    )
    second = git(project, "rev-parse", "HEAD")
    # Simulate a Windows checkout configuration that asks Git to use CRLF for
    # working-tree/export conversions.  The committed blobs stay LF, and
    # round materialisation must copy those blobs byte-for-byte rather than
    # letting the configured conversion alter historical evidence.
    git(project, "config", "core.autocrlf", "true")
    git(project, "config", "core.eol", "crlf")
    return {
        "project": project,
        "first": first,
        "second": second,
        "tree": git(project, "rev-parse", "HEAD^{tree}"),
    }


def history_runner() -> list[str]:
    return [
        sys.executable,
        "-X",
        "utf8",
        str(AUDITOR),
        "--request",
        "{request}",
        "--output",
        "{output}",
    ]


def monitor_auditor_runner() -> list[str]:
    return [
        sys.executable,
        "-X",
        "utf8",
        str(MONITOR_AUDITOR),
        "--request",
        "{request}",
        "--output",
        "{output}",
    ]


@unittest.skipUnless(HAS_GIT, "git is not available")
class RoundEvidenceAcceptanceTests(unittest.TestCase):
    maxDiff = None
    _runs: dict | None = None
    _task_dirs: dict = {}
    _run_error: BaseException | None = None

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="roundweft-history-")
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = Path(cls._tmp.name)
        cls.projects = {
            label: build_project(cls.root, label) for label in ("A", "B")
        }
        cls._runs = None
        cls._task_dirs = {}
        cls._run_error = None

        # Counterfactual precondition, checked BEFORE any monitor run: the two
        # projects have identical final trees and byte-identical final files.
        project_a = cls.projects["A"]["project"]
        project_b = cls.projects["B"]["project"]
        if cls.projects["A"]["tree"] != cls.projects["B"]["tree"]:
            raise AssertionError("fixture setup: final Git trees must be identical")
        for name in FILES:
            if (project_a / name).read_bytes() != (project_b / name).read_bytes():
                raise AssertionError(
                    f"fixture setup: final {name} bytes must be identical"
                )

    @classmethod
    def ensure_runs(cls) -> dict:
        """Run the real monitor for A and B once per class with the fixture."""
        if cls._runs is not None:
            return cls._runs
        if cls._run_error is not None:
            raise cls._run_error
        runs: dict = {}
        task_dirs: dict = {}
        try:
            for label in ("A", "B"):
                project = cls.projects[label]["project"]
                try:
                    result = run_monitor(
                        project,
                        runner=history_runner(),
                        agent_name="history-auditor",
                        now=NOW,
                    )
                except Exception as error:
                    raise RuntimeError(
                        f"monitor run for project {label} with the history "
                        f"auditor failed: {error}"
                    ) from error
                runs[label] = result
                task_dirs[label] = Path(result["run_dir"]) / "task"
        except Exception as error:
            cls._run_error = error
            raise
        cls._runs = runs
        cls._task_dirs = task_dirs
        return runs

    # -- accessors ---------------------------------------------------------

    def run_result(self, label: str) -> dict:
        return self.ensure_runs()[label]

    def run_dir(self, label: str) -> Path:
        return Path(self.run_result(label)["run_dir"])

    def task_dir(self, label: str) -> Path:
        self.ensure_runs()
        return self._task_dirs[label]

    def task_evidence(self, label: str) -> dict:
        return load_json(self.task_dir(label) / "round-evidence.json")

    def round_view_root(self, label: str, round_id: str) -> Path:
        entry = self.task_evidence(label)["rounds"][round_id]
        given = Path(entry["files_root"])
        if not given.is_absolute():
            for base in (self.run_dir(label), self.task_dir(label)):
                candidate = base / given
                if candidate.is_dir():
                    return candidate.resolve()
        return given.resolve()

    def values(self, label: str) -> dict:
        return load_json(self.run_dir(label) / "values.json")

    def check_group(self, label: str, round_id: str) -> dict:
        groups = [
            check
            for check in self.values(label).get("checks", [])
            if check.get("round_id") == round_id
        ]
        self.assertEqual(
            len(groups),
            1,
            f"project {label}: expected exactly one value-check group for "
            f"round {round_id}, found {len(groups)}",
        )
        return groups[0]

    def observations(self, label: str) -> dict:
        return load_json(self.task_dir(label) / OBSERVATIONS_NAME)

    # -- tests -------------------------------------------------------------

    def test_counterfactual_final_trees_are_identical_and_history_differs(self):
        project_a = self.projects["A"]
        project_b = self.projects["B"]

        # Identical final trees, identical final bytes.
        self.assertEqual(
            project_a["tree"],
            project_b["tree"],
            "final Git trees must be identical across the counterfactual projects",
        )
        for name in FILES:
            self.assertEqual(
                (project_a["project"] / name).read_bytes(),
                (project_b["project"] / name).read_bytes(),
                f"final {name} bytes must be identical between A and B",
            )
        current = results_csv("-0.23")
        self.assertEqual(
            (project_a["project"] / "results.csv").read_text(encoding="utf-8"),
            current,
        )
        self.assertEqual(
            (project_b["project"] / "results.csv").read_text(encoding="utf-8"),
            current,
        )
        self.assertIn(
            "ivregress",
            (project_a["project"] / "analysis.do").read_text(encoding="utf-8"),
        )

        # The histories differ: commit ids differ because round 01 differs.
        self.assertNotEqual(project_a["first"], project_b["first"])
        self.assertNotEqual(project_a["second"], project_b["second"])

        # Round 01 committed content is each project's own history.
        for label, spec in ROUND_ONE.items():
            project = self.projects[label]["project"]
            first = self.projects[label]["first"]
            self.assertEqual(
                git(project, "show", f"{first}:results.csv"),
                spec["results"].strip(),
                f"project {label} round 01 results.csv",
            )
            self.assertEqual(
                git(project, "show", f"{first}:analysis.do"),
                spec["analysis"].strip(),
                f"project {label} round 01 analysis.do",
            )
            self.assertEqual(
                git(project, "show", f"{first}:notes.md"),
                spec["notes"].strip(),
                f"project {label} round 01 notes.md",
            )

        self.assertEqual(
            git(project_a["project"], "show", f"{project_a['first']}:results.csv"),
            "metric,value\nestimate,0.15",
        )
        self.assertEqual(
            git(project_b["project"], "show", f"{project_b['first']}:results.csv"),
            "metric,value\nestimate,0.87",
        )
        self.assertIn(
            "OLS",
            git(project_a["project"], "show", f"{project_a['first']}:analysis.do"),
        )
        self.assertIn(
            "Poisson",
            git(project_b["project"], "show", f"{project_b['first']}:analysis.do"),
        )

        # Round 02 committed content is the identical IV overwrite.
        for label in ("A", "B"):
            project = self.projects[label]["project"]
            second = self.projects[label]["second"]
            for name, key in (
                ("results.csv", "results"),
                ("analysis.do", "analysis"),
                ("notes.md", "notes"),
            ):
                self.assertEqual(
                    git(project, "show", f"{second}:{name}"),
                    ROUND_TWO[key].strip(),
                    f"project {label} round 02 {name}",
                )

    def test_historical_view_bytes_match_committed_lf_blobs_despite_autocrlf(self):
        for label in ("A", "B"):
            with self.subTest(project=label):
                project = self.projects[label]["project"]
                # The repo was committed with LF blobs and then configured to
                # request CRLF for working-tree/export conversions before any
                # monitor run.  Historical evidence must ignore that request.
                self.assertEqual(
                    repo_config_value(project, "core.autocrlf"), "true"
                )
                self.assertEqual(repo_config_value(project, "core.eol"), "crlf")

                first = self.projects[label]["first"]
                expected_one = results_csv(
                    ROUND_ONE[label]["estimate"]
                ).encode("utf-8")
                committed = git_bytes(
                    project, "cat-file", "blob", f"{first}:results.csv"
                )
                self.assertNotIn(
                    b"\r",
                    committed,
                    f"project {label}: the committed round-01 blob must be LF",
                )
                self.assertEqual(committed, expected_one)

                view_one = self.round_view_root(label, "01") / "results.csv"
                view_bytes = view_one.read_bytes()
                self.assertEqual(
                    view_bytes,
                    committed,
                    f"project {label}: round-01 historical view must equal the "
                    "committed blob bytes, not CRLF-converted content",
                )
                self.assertNotIn(b"\r", view_bytes)
                self.assertEqual(
                    view_bytes,
                    results_csv(ROUND_ONE[label]["estimate"]).encode("utf-8"),
                )

                # Every round-01 view file is byte-identical to its committed
                # blob, regardless of the repo's checkout line-ending config.
                for name in FILES:
                    self.assertEqual(
                        (self.round_view_root(label, "01") / name).read_bytes(),
                        git_bytes(
                            project, "cat-file", "blob", f"{first}:{name}"
                        ),
                        f"project {label}: round 01 view {name} must equal its "
                        "committed blob",
                    )

                # Round 02 views are also exact committed blobs, and the
                # snapshot/working tree remains the LF round-02 overwrite.
                second = self.projects[label]["second"]
                for name in FILES:
                    blob = git_bytes(
                        project, "cat-file", "blob", f"{second}:{name}"
                    )
                    self.assertNotIn(b"\r", blob)
                    self.assertEqual(
                        (self.round_view_root(label, "02") / name).read_bytes(),
                        blob,
                        f"project {label}: round 02 view {name} must equal its "
                        "committed blob",
                    )
                snapshot_results = (
                    self.run_dir(label) / "snapshot" / "files" / "results.csv"
                ).read_bytes()
                self.assertNotIn(b"\r", snapshot_results)
                self.assertEqual(
                    snapshot_results, results_csv("-0.23").encode("utf-8")
                )

    def test_monitor_verifies_round_values_against_historical_views(self):
        for label in ("A", "B"):
            with self.subTest(project=label):
                result = self.run_result(label)
                self.assertEqual(result["status"], "audited")
                self.assertEqual(result["exit_code"], 0)
                self.assertEqual(
                    [item["id"] for item in result["audit"]["rounds"]],
                    ["01", "02"],
                    "the monitor must audit both inferred rounds",
                )

                # L2 and L3 are verified in both rounds, against history.
                status_info = verification_status(
                    result["audit"], result["verification"]
                )
                self.assertEqual(status_info["status"], "verified")
                self.assertFalse(status_info["needs_reaudit"])
                self.assertTrue(status_info["l2"]["all_verified"])
                self.assertEqual(status_info["l2"]["failed"], 0)
                self.assertTrue(status_info["l3"]["all_groups_verified"])
                self.assertTrue(status_info["l3"]["all_verified"])
                self.assertEqual(status_info["l3"]["failed_groups"], 0)
                self.assertEqual(status_info["l3"]["ambiguous"], 0)
                self.assertEqual(status_info["l3"]["unsupported"], 0)
                self.assertEqual(status_info["failure_counts"]["total"], 0)
                self.assertEqual(result["verification"]["evidence_errors"], [])
                self.assertEqual(result["verification"]["value_errors"], [])

                # values.json: round 01 actual is historical 0.15/0.87, not -0.23;
                # round 02 actual is -0.23; the current-tree result is kept apart.
                values = self.values(label)
                self.assertTrue(values["summary"]["all_verified"])
                self.assertEqual(values["summary"]["groups"], 2)
                self.assertEqual(values["summary"]["verified"], 2)
                self.assertEqual(values["summary"]["failed"], 0)

                expected_one = EXPECTED_ROUND_ONE[label]
                round_one = self.check_group(label, "01")
                self.assertEqual(round_one["id"], "V-01-estimate")
                self.assertEqual(round_one["status"], "verified")
                self.assertEqual(round_one["evidence_scope"], "historical_round")
                self.assertEqual(round_one["current_status"], "failed")
                self.assertEqual(len(round_one["assertions"]), 1)
                first = round_one["assertions"][0]
                self.assertEqual(first["path"], "results.csv")
                self.assertEqual(first["locator"], "metric=estimate")
                self.assertEqual(first["field"], "value")
                self.assertEqual(first["op"], "eq")
                self.assertEqual(first["expected"], expected_one)
                self.assertEqual(
                    first["actual"],
                    expected_one,
                    f"project {label}: round 01 actual must be its historical "
                    f"estimate {expected_one}, not the current -0.23",
                )
                self.assertEqual(first["status"], "verified")
                self.assertEqual(first["evidence_scope"], "historical_round")
                self.assertEqual(first["current_actual"], CURRENT_ESTIMATE)
                self.assertEqual(first["current_status"], "failed")
                self.assertNotEqual(first["actual"], first["current_actual"])

                round_two = self.check_group(label, "02")
                self.assertEqual(round_two["id"], "V-02-estimate")
                self.assertEqual(round_two["status"], "verified")
                self.assertEqual(round_two["evidence_scope"], "historical_round")
                self.assertEqual(round_two["current_status"], "verified")
                self.assertEqual(len(round_two["assertions"]), 1)
                second = round_two["assertions"][0]
                self.assertEqual(second["expected"], CURRENT_ESTIMATE)
                self.assertEqual(second["actual"], CURRENT_ESTIMATE)
                self.assertEqual(second["status"], "verified")
                self.assertEqual(second["evidence_scope"], "historical_round")
                self.assertEqual(second["current_actual"], CURRENT_ESTIMATE)
                self.assertEqual(second["current_status"], "verified")

                # evidence.json: every citation resolves in its own round view
                # and records the separate current-tree result.
                evidence = load_json(self.run_dir(label) / "evidence.json")
                locators = evidence["locators"]
                self.assertEqual(len(locators), 4)
                for round_id in ("01", "02"):
                    routed = [
                        item for item in locators if item["round_id"] == round_id
                    ]
                    self.assertEqual(len(routed), 2)
                    self.assertEqual(
                        {item["source"] for item in routed},
                        {"round", "claim_change"},
                    )
                    for item in routed:
                        self.assertEqual(item["path"], "results.csv")
                        self.assertEqual(item["locator"], "metric=estimate")
                        self.assertEqual(item["status"], "verified")
                        self.assertEqual(
                            item["evidence_scope"], "historical_round"
                        )
                        self.assertEqual(item["current_status"], "verified")
                self.assertTrue(evidence["locator_summary"]["all_verified"])
                self.assertEqual(evidence["locator_summary"]["total"], 4)
                self.assertTrue(
                    evidence["current_locator_summary"]["all_verified"]
                )

                # The two rounds' different historical results.csv files are
                # hashed separately, not collapsed by relative path.
                file_entries = evidence["files"]
                self.assertEqual(len(file_entries), 2)
                self.assertEqual(
                    {
                        (item["round_id"], item["path"])
                        for item in file_entries
                    },
                    {("01", "results.csv"), ("02", "results.csv")},
                )
                for item in file_entries:
                    self.assertEqual(item["evidence_scope"], "historical_round")

                # The current snapshot itself is still the round 02 overwrite.
                snapshot_root = self.run_dir(label) / "snapshot" / "files"
                self.assertEqual(
                    (snapshot_root / "results.csv").read_text(encoding="utf-8"),
                    results_csv("-0.23"),
                )

    def test_task_materials_publish_per_round_historical_views(self):
        for label in ("A", "B"):
            with self.subTest(project=label):
                task_dir = self.task_dir(label)
                run_dir = self.run_dir(label)
                history = self.projects[label]
                task_evidence = self.task_evidence(label)

                # The task's round-evidence.json is the run's evidence index and
                # lists an available historical view for both rounds.
                self.assertEqual(
                    sorted(task_evidence["rounds"]), ["01", "02"]
                )
                self.assertEqual(
                    task_evidence["snapshot_fingerprint"],
                    self.run_result(label)["snapshot"]["fingerprint"],
                )
                index = load_json(run_dir / "round-evidence" / "index.json")
                self.assertEqual(task_evidence, index)
                request = load_json(task_dir / "request.json")
                self.assertIn("round_evidence", request)
                self.assertEqual(
                    request["round_evidence"]["file"], "round-evidence.json"
                )
                self.assertEqual(
                    request["environment"].get("ROUNDWEFT_ROUND_EVIDENCE"),
                    str((task_dir / "round-evidence.json").resolve()),
                )
                self.assertEqual(
                    sorted(request["round_evidence"]["rounds"]), ["01", "02"]
                )

                for round_id, expected_ref, spec in (
                    ("01", history["first"], ROUND_ONE[label]),
                    ("02", history["second"], ROUND_TWO),
                ):
                    entry = task_evidence["rounds"][round_id]
                    self.assertTrue(entry["available"], entry)
                    self.assertTrue(entry["complete"], entry)
                    self.assertEqual(entry["ref"], expected_ref)
                    self.assertEqual(entry["file_count"], len(FILES))
                    view_root = self.round_view_root(label, round_id)
                    self.assertTrue(view_root.is_dir(), view_root)
                    self.assertEqual(view_root, Path(entry["files_root"]).resolve())
                    self.assertEqual(
                        view_root,
                        (run_dir / "round-evidence" / round_id / "files").resolve(),
                    )
                    manifest_path = Path(entry["manifest"])
                    self.assertTrue(manifest_path.is_file(), manifest_path)
                    manifest = load_json(manifest_path)
                    self.assertTrue(manifest["complete"])
                    self.assertEqual(
                        {item["path"] for item in manifest["files"]},
                        set(FILES),
                        f"round {round_id} manifest should list the round's "
                        "selected files",
                    )

                    # Each view's file bytes match that project's version of
                    # that round: A 0.15/OLS, B 0.87/Poisson, round 02 -0.23/IV.
                    for name, key in (
                        ("results.csv", "results"),
                        ("analysis.do", "analysis"),
                        ("notes.md", "notes"),
                    ):
                        self.assertEqual(
                            (view_root / name).read_bytes(),
                            spec[key].encode("utf-8"),
                            f"{label} round {round_id} view {name} must match "
                            "that round's history",
                        )

                    # The request advertises the same historical view.
                    requested = request["round_evidence"]["rounds"][round_id]
                    self.assertEqual(requested["scope"], "historical_round")
                    self.assertTrue(requested["available"])
                    self.assertEqual(
                        Path(requested["files_root"]).resolve(), view_root
                    )

                # Round 01 is the distinguishing history; round 02 is the IV
                # overwrite that also appears in the current snapshot.
                round_one_view = self.round_view_root(label, "01")
                self.assertEqual(
                    (round_one_view / "results.csv").read_text(encoding="utf-8"),
                    results_csv(ROUND_ONE[label]["estimate"]),
                )
                self.assertIn(
                    ROUND_ONE[label]["method"],
                    (round_one_view / "analysis.do").read_text(encoding="utf-8"),
                )
                self.assertNotEqual(
                    (round_one_view / "results.csv").read_bytes(),
                    results_csv("-0.23").encode("utf-8"),
                )

                snapshot_root = run_dir / "snapshot" / "files"
                for name, key in (
                    ("results.csv", "results"),
                    ("analysis.do", "analysis"),
                    ("notes.md", "notes"),
                ):
                    self.assertEqual(
                        (snapshot_root / name).read_bytes(),
                        ROUND_TWO[key].encode("utf-8"),
                        f"current snapshot {name} must be the round 02 overwrite",
                    )
                    self.assertEqual(
                        (snapshot_root / name).read_bytes(),
                        (history["project"] / name).read_bytes(),
                    )

                # TASK.md tells the auditor to read per-round history and that
                # the historical view, not the current snapshot, governs.
                task_text = (task_dir / "TASK.md").read_text(encoding="utf-8")
                flat = " ".join(task_text.split())
                self.assertIn("## Historical round evidence", task_text)
                self.assertIn("Historical round evidence: `round-evidence.json`", task_text)
                self.assertIn("round-evidence.json", task_text)
                self.assertIn(
                    "`snapshot/files` is only the current working tree captured "
                    "for this run. It is NOT the historical evidence for earlier "
                    "rounds and must not be used to reconstruct what an earlier "
                    "round contained.",
                    flat,
                )
                self.assertIn(
                    "is the authoritative map of each round's own evidence view",
                    flat,
                )
                self.assertIn(
                    "Roundweft verifies each round against its own historical "
                    "view",
                    flat,
                )
                self.assertIn("MUST resolve in that round's own `files_root`", flat)
                self.assertIn(
                    "a result inherited from another round or from the current "
                    "tree will fail verification or be reported as current-only",
                    flat,
                )
                for round_id in ("01", "02"):
                    entry = task_evidence["rounds"][round_id]
                    self.assertIn(
                        f"Round {round_id} — historical_round", task_text
                    )
                    self.assertIn(
                        str(self.round_view_root(label, round_id)), task_text
                    )
                    self.assertIn(str(entry["manifest"]), task_text)

    def test_history_auditor_observations_come_from_round_views(self):
        observations = {
            label: self.observations(label) for label in ("A", "B")
        }
        for label in ("A", "B"):
            with self.subTest(project=label):
                obs = observations[label]
                task_evidence = self.task_evidence(label)
                snapshot_root = (
                    self.run_dir(label) / "snapshot" / "files"
                ).resolve()
                self.assertEqual(obs["auditor"], "history_auditor")
                self.assertEqual(obs["round_order"], ["01", "02"])
                self.assertFalse(obs["current_snapshot_results_read"])
                self.assertEqual(
                    Path(obs["round_evidence_source"]).resolve(),
                    (self.task_dir(label) / "round-evidence.json").resolve(),
                )
                self.assertEqual(
                    Path(obs["snapshot_files_root"]).resolve(), snapshot_root
                )

                for round_id, expected in (
                    ("01", EXPECTED_ROUND_ONE[label]),
                    ("02", CURRENT_ESTIMATE),
                ):
                    item = obs["rounds"][round_id]
                    files_root = Path(item["files_root"]).resolve()
                    entry = task_evidence["rounds"][round_id]
                    self.assertEqual(
                        files_root, Path(entry["files_root"]).resolve()
                    )
                    self.assertEqual(files_root, self.round_view_root(label, round_id))
                    self.assertNotEqual(
                        files_root,
                        snapshot_root,
                        "the history auditor must read a per-round historical "
                        "view, not the current snapshot",
                    )
                    try:
                        files_root.relative_to(
                            (self.run_dir(label) / "round-evidence").resolve()
                        )
                    except ValueError:
                        self.fail(
                            f"round {round_id} files_root is not inside the "
                            f"run's round-evidence directory: {files_root}"
                        )
                    self.assertEqual(item["scope"], "historical_round")
                    self.assertEqual(item["locator"], "metric=estimate")
                    self.assertEqual(
                        item["ref"],
                        self.projects[label]["first"]
                        if round_id == "01"
                        else self.projects[label]["second"],
                    )
                    self.assertEqual(
                        item["estimate"], expected, f"{label} round {round_id}"
                    )
                    self.assertEqual(
                        float(item["estimate_raw"]), expected
                    )
                    self.assertEqual(
                        Path(item["results_path"]).resolve(),
                        (files_root / "results.csv").resolve(),
                    )
                    self.assertEqual(
                        (files_root / "results.csv").read_text(encoding="utf-8"),
                        results_csv(item["estimate_raw"]),
                    )

        # The fixture read A's 0.15 and B's 0.87 from the per-round files roots,
        # not the shared -0.23 current snapshot.
        a_obs = observations["A"]
        b_obs = observations["B"]
        self.assertEqual(a_obs["rounds"]["01"]["estimate"], 0.15)
        self.assertEqual(b_obs["rounds"]["01"]["estimate"], 0.87)
        self.assertNotEqual(
            a_obs["rounds"]["01"]["estimate"],
            b_obs["rounds"]["01"]["estimate"],
        )
        self.assertNotEqual(a_obs["rounds"]["01"]["estimate"], CURRENT_ESTIMATE)
        self.assertNotEqual(b_obs["rounds"]["01"]["estimate"], CURRENT_ESTIMATE)
        self.assertEqual(a_obs["rounds"]["02"]["estimate"], CURRENT_ESTIMATE)
        self.assertEqual(b_obs["rounds"]["02"]["estimate"], CURRENT_ESTIMATE)
        self.assertNotEqual(
            a_obs["rounds"]["01"]["files_root"],
            b_obs["rounds"]["01"]["files_root"],
            "each project's round 01 must come from its own evidence view",
        )

    def test_current_snapshot_only_materials_cannot_satisfy_round_one(self):
        for label in ("A", "B"):
            with self.subTest(project=label):
                result = self.run_result(label)
                project = self.projects[label]["project"]
                snapshot_root = self.run_dir(label) / "snapshot" / "files"
                round_one_view = self.round_view_root(label, "01")
                round_two_view = self.round_view_root(label, "02")

                # Round 01's historical view differs from the current snapshot
                # (and from the round 02 view, which is the current tree).
                for name in FILES:
                    view_bytes = (round_one_view / name).read_bytes()
                    snapshot_bytes = (snapshot_root / name).read_bytes()
                    self.assertNotEqual(
                        view_bytes,
                        snapshot_bytes,
                        f"project {label}: round 01 view {name} must differ from "
                        "the current snapshot",
                    )
                    self.assertEqual(
                        (round_two_view / name).read_bytes(),
                        snapshot_bytes,
                        f"project {label}: round 02 view {name} should equal the "
                        "current snapshot",
                    )
                self.assertEqual(
                    (round_one_view / "results.csv").read_text(encoding="utf-8"),
                    ROUND_ONE[label]["results"],
                )
                self.assertEqual(
                    (snapshot_root / "results.csv").read_text(encoding="utf-8"),
                    ROUND_TWO["results"],
                )

                # values.json's round 01 actual comes from the historical view;
                # its current_actual is the current tree's -0.23.
                expected = EXPECTED_ROUND_ONE[label]
                assertion = self.check_group(label, "01")["assertions"][0]
                self.assertEqual(assertion["actual"], expected)
                self.assertEqual(
                    assertion["actual"],
                    float(ROUND_ONE[label]["estimate"]),
                )
                self.assertEqual(assertion["current_actual"], CURRENT_ESTIMATE)
                self.assertEqual(
                    assertion["current_actual"],
                    float(ROUND_TWO["estimate"]),
                )
                self.assertNotEqual(
                    assertion["actual"], assertion["current_actual"]
                )
                self.assertEqual(assertion["status"], "verified")
                self.assertEqual(assertion["current_status"], "failed")

                # Regression: verifying the same audit record with only the
                # current tree (no round_evidence) cannot satisfy round 01.  Its
                # expected value 0.15/0.87 meets the current -0.23 and fails,
                # while round 02 still passes.
                current_only = run_verification(result["audit"], project)
                self.assertEqual(current_only["evidence_errors"], [])
                self.assertEqual(current_only["value_errors"], [])
                current_groups = {
                    check["round_id"]: check
                    for check in current_only["values"]["checks"]
                }
                self.assertEqual(set(current_groups), {"01", "02"})

                failed = current_groups["01"]
                self.assertEqual(failed["status"], "failed")
                self.assertEqual(len(failed["assertions"]), 1)
                failed_assertion = failed["assertions"][0]
                self.assertEqual(failed_assertion["expected"], expected)
                self.assertEqual(
                    failed_assertion["actual"],
                    CURRENT_ESTIMATE,
                    f"project {label}: current-snapshot-only verification must "
                    "read the overwritten -0.23",
                )
                self.assertEqual(failed_assertion["status"], "failed")
                self.assertNotEqual(
                    failed_assertion["actual"], failed_assertion["expected"]
                )

                round_two = current_groups["02"]
                self.assertEqual(round_two["status"], "verified")
                self.assertEqual(
                    round_two["assertions"][0]["actual"], CURRENT_ESTIMATE
                )

                current_status = verification_status(
                    result["audit"], current_only
                )
                self.assertEqual(current_status["status"], "failed")
                self.assertEqual(current_status["l3"]["failed_groups"], 1)
                self.assertEqual(current_status["l3"]["failed"], 1)
                self.assertFalse(current_status["l3"]["all_groups_verified"])

    def test_unavailable_history_is_reported_not_checked_against_current(self):
        for label in ("A", "B"):
            with self.subTest(project=label):
                result = self.run_result(label)
                snapshot_files = self.run_dir(label) / "snapshot" / "files"

                # Simulate an unstable/missing Git history: the round stays a
                # Git round but its historical view could not be materialised.
                metadata = copy.deepcopy(self.task_evidence(label))
                metadata["rounds"]["01"].update(
                    available=False,
                    source_kind="git",
                    files_root=None,
                    manifest=None,
                    reason="simulated missing commit",
                    complete=False,
                    file_count=0,
                )

                verification = run_verification(
                    result["audit"],
                    snapshot_files,
                    round_evidence=metadata,
                )
                self.assertEqual(verification["evidence_errors"], [])
                self.assertEqual(verification["value_errors"], [])

                # Round 01's value assertion is explicitly unsupported: its
                # historical actual is unknown, and the current -0.23 is only
                # recorded as the separate current_* result.
                values = verification["values"]
                groups = {
                    check["round_id"]: check for check in values["checks"]
                }
                self.assertEqual(set(groups), {"01", "02"})
                first = groups["01"]
                self.assertEqual(first["status"], "unsupported")
                self.assertEqual(
                    first["evidence_scope"], "historical_unavailable"
                )
                self.assertEqual(first["current_status"], "failed")
                self.assertEqual(len(first["assertions"]), 1)
                assertion = first["assertions"][0]
                self.assertEqual(assertion["expected"], EXPECTED_ROUND_ONE[label])
                self.assertIsNone(
                    assertion["actual"],
                    "unavailable historical evidence must not be filled with "
                    "the current snapshot's value",
                )
                self.assertEqual(assertion["status"], "unsupported")
                self.assertEqual(
                    assertion["evidence_scope"], "historical_unavailable"
                )
                self.assertEqual(assertion["current_actual"], CURRENT_ESTIMATE)
                self.assertEqual(assertion["current_status"], "failed")
                self.assertIn(
                    "historical evidence for round 01 is unavailable",
                    assertion["reason"],
                )
                self.assertIn("simulated missing commit", assertion["reason"])
                self.assertIn(
                    "the current snapshot cannot establish the historical value",
                    assertion["reason"],
                )

                # Round 02, whose historical view is intact, stays verified.
                second = groups["02"]
                self.assertEqual(second["status"], "verified")
                self.assertEqual(second["evidence_scope"], "historical_round")
                self.assertEqual(
                    second["assertions"][0]["actual"], CURRENT_ESTIMATE
                )
                self.assertEqual(
                    second["assertions"][0]["current_actual"], CURRENT_ESTIMATE
                )
                self.assertEqual(second["assertions"][0]["status"], "verified")

                self.assertEqual(values["summary"]["verified"], 1)
                self.assertEqual(values["summary"]["unsupported"], 1)
                self.assertEqual(values["summary"]["failed"], 0)
                self.assertFalse(values["summary"]["all_verified"])
                self.assertEqual(
                    values["round_evidence"]["historical_unavailable_round_ids"],
                    ["01"],
                )
                self.assertEqual(
                    values["round_evidence"]["current_snapshot_fallback_round_ids"],
                    [],
                )

                # L2 is labelled historical_unavailable for round 01 as well;
                # the current-snapshot location result is kept separately.
                evidence = verification["evidence"]
                self.assertEqual(
                    evidence["round_scopes"],
                    {"01": "historical_unavailable", "02": "historical_round"},
                )
                self.assertEqual(
                    evidence["round_evidence"]["historical_unavailable_round_ids"],
                    ["01"],
                )
                round_one_locators = [
                    item
                    for item in evidence["locators"]
                    if item["round_id"] == "01"
                ]
                self.assertEqual(len(round_one_locators), 2)
                for locator in round_one_locators:
                    self.assertEqual(
                        locator["evidence_scope"], "historical_unavailable"
                    )
                    self.assertEqual(locator["current_status"], "verified")

                status_info = verification_status(result["audit"], verification)
                self.assertEqual(
                    status_info["historical_unavailable_round_ids"], ["01"]
                )
                self.assertEqual(
                    status_info["current_snapshot_fallback_round_ids"], []
                )
                self.assertNotEqual(status_info["status"], "verified")
                self.assertFalse(status_info["l3"]["all_verified"])
                self.assertEqual(status_info["l3"]["unsupported"], 1)
                self.assertEqual(status_info["l3"]["verified"], 1)
                self.assertEqual(
                    status_info["failure_counts"]["l3_unsupported"], 1
                )
                self.assertEqual(status_info["failure_counts"]["l3_failed"], 0)
                unavailable = [
                    item
                    for item in status_info["incomplete"]
                    if item.get("kind") == "historical_evidence_unavailable"
                ]
                self.assertEqual(len(unavailable), 1)
                self.assertEqual(unavailable[0]["round_ids"], ["01"])
                self.assertIn(
                    "simulated missing commit",
                    unavailable[0]["reasons"]["01"],
                )
                self.assertIn(
                    "the current snapshot is not used as a substitute",
                    unavailable[0]["reason"],
                )

                # The live audit/artifacts were not altered by the simulation.
                self.assertEqual(
                    self.check_group(label, "01")["assertions"][0]["actual"],
                    EXPECTED_ROUND_ONE[label],
                )


class NonGitFallbackMonitorTests(unittest.TestCase):
    """Legacy non-Git timelines keep working, labelled as current fallback."""

    maxDiff = None

    def test_two_round_paths_without_git_use_labelled_snapshot_fallback(self):
        with tempfile.TemporaryDirectory(prefix="roundweft-nongit-") as temp:
            project = Path(temp) / "plain-project"
            project.mkdir(parents=True)
            self.assertFalse(
                (project / ".git").exists(),
                "the fallback fixture must not be a Git repository",
            )
            write_file(project / "results.csv", results_csv("0.55"))
            write_file(
                project / "notes" / "round-01.md",
                "# Round 01 — Baseline notes\n\nInitial research notes.\n",
            )
            write_file(
                project / "notes" / "round-02.md",
                "# Round 02 — Follow-up notes\n\nFollow-up research notes.\n",
            )

            result = run_monitor(
                project,
                runner=monitor_auditor_runner(),
                agent_name="monitor-auditor",
                strategy="round-paths",
                now=NOW,
            )
            self.assertEqual(result["status"], "audited")
            self.assertEqual(result["exit_code"], 0)
            self.assertEqual(result["rounds"]["method"], "round-paths")
            self.assertEqual(
                [item["id"] for item in result["rounds"]["rounds"]],
                ["01", "02"],
            )
            self.assertFalse(result["rounds"]["requires_confirmation"])
            self.assertEqual(
                [item["id"] for item in result["audit"]["rounds"]],
                ["01", "02"],
            )

            # The monitor tells the operator these rounds have no Git-bound
            # history and that the current snapshot is only a fallback scope.
            messages = " ".join(result["messages"])
            self.assertIn("no Git-bound historical version", messages)
            self.assertIn(
                "current snapshot as an explicit fallback scope", messages
            )
            self.assertIn(
                "0 of 2 round(s) bound to their own Git commit version",
                messages,
            )

            run_dir = Path(result["run_dir"])
            values = load_json(run_dir / "values.json")
            checks = {check["round_id"]: check for check in values["checks"]}
            self.assertEqual(set(checks), {"01", "02"})
            for round_id in ("01", "02"):
                group = checks[round_id]
                self.assertEqual(group["status"], "verified")
                self.assertEqual(
                    group["evidence_scope"], "current_snapshot_fallback"
                )
                self.assertEqual(group["current_status"], "verified")
                self.assertEqual(len(group["assertions"]), 1)
                assertion = group["assertions"][0]
                self.assertEqual(assertion["path"], "results.csv")
                self.assertEqual(assertion["locator"], "metric=estimate")
                self.assertEqual(assertion["expected"], 0)
                self.assertEqual(assertion["actual"], 0.55)
                self.assertEqual(assertion["status"], "verified")
                self.assertEqual(
                    assertion["evidence_scope"], "current_snapshot_fallback"
                )
                self.assertEqual(assertion["current_actual"], 0.55)
                self.assertEqual(assertion["current_status"], "verified")
            self.assertTrue(values["summary"]["all_verified"])
            self.assertEqual(
                values["round_evidence"]["historical_unavailable_round_ids"], []
            )
            self.assertEqual(
                values["round_evidence"]["current_snapshot_fallback_round_ids"],
                ["01", "02"],
            )

            # The evidence report labels every locator as fallback too.
            evidence = load_json(run_dir / "evidence.json")
            self.assertEqual(
                evidence["round_scopes"],
                {
                    "01": "current_snapshot_fallback",
                    "02": "current_snapshot_fallback",
                },
            )
            self.assertEqual(
                evidence["round_evidence"]["historical_unavailable_round_ids"], []
            )
            self.assertEqual(
                evidence["round_evidence"]["current_snapshot_fallback_round_ids"],
                ["01", "02"],
            )
            for locator in evidence["locators"]:
                self.assertEqual(
                    locator["evidence_scope"], "current_snapshot_fallback"
                )

            # Task materials state the fallback explicitly: no historical files
            # root is offered for these rounds.
            task_dir = run_dir / "task"
            task_evidence = load_json(task_dir / "round-evidence.json")
            self.assertEqual(sorted(task_evidence["rounds"]), ["01", "02"])
            for round_id in ("01", "02"):
                entry = task_evidence["rounds"][round_id]
                self.assertFalse(entry["available"])
                self.assertIsNone(entry["files_root"])
                self.assertEqual(entry["source_kind"], "round-path")
                self.assertIn("not a Git work tree", entry["reason"])
                self.assertIn("no historical round versions", entry["reason"])
            request = load_json(task_dir / "request.json")
            for round_id in ("01", "02"):
                requested = request["round_evidence"]["rounds"][round_id]
                self.assertEqual(
                    requested["scope"], "current_snapshot_fallback"
                )
                self.assertFalse(requested["available"])
                self.assertIsNone(requested["files_root"])
            task_text = (task_dir / "TASK.md").read_text(encoding="utf-8")
            self.assertIn("current_snapshot_fallback", task_text)

            # Verification ran normally, with no unavailable-history flag.
            status_info = verification_status(
                result["audit"], result["verification"]
            )
            self.assertEqual(status_info["status"], "verified")
            self.assertFalse(status_info["needs_reaudit"])
            self.assertEqual(
                status_info["historical_unavailable_round_ids"], []
            )
            self.assertEqual(
                status_info["current_snapshot_fallback_round_ids"], ["01", "02"]
            )
            self.assertTrue(status_info["l2"]["all_verified"])
            self.assertTrue(status_info["l3"]["all_verified"])
            self.assertEqual(result["verification"]["evidence_errors"], [])
            self.assertEqual(result["verification"]["value_errors"], [])
            self.assertEqual(
                result["verification"]["evidence"]["round_evidence"][
                    "historical_unavailable_round_ids"
                ],
                [],
            )


if __name__ == "__main__":
    unittest.main()
