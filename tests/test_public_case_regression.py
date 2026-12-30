"""First real public regression case for mechanical observation (v0.0.12).

Fixture: SvenKlaassen/sensitivity-for-did (MIT), old/new
``results/sweep_dgp1/nuisance_r2.csv`` from parent commit ``44c2b49`` to commit
``128d172``.  See ``tests/fixtures/public_case/sensitivity-for-did/ORIGIN.md``.

The core test is self-contained: it copies the two fixture CSVs into a new
temporary Git repository with nine commits and asserts the round-09
observation (96 -> 96 rows, 46 changed, ``mcfadden_mean`` up,
``mcfadden_std`` down) plus the v0.0.12 inferred design-column key that
produces those numbers.  An optional extra test runs the same observation
against the local MIT work copy at
``build/public-validation/work/sensitivity-for-did-work`` when present; the
core test never requires it.
"""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from roundweft.discovery import infer_rounds
from roundweft.observations import build_observations

HAS_GIT = shutil.which("git") is not None

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "public_case" / "sensitivity-for-did"
WORK_COPY = WORKSPACE_ROOT / "build" / "public-validation" / "work" / "sensitivity-for-did-work"

CSV_RELATIVE = "results/sweep_dgp1/nuisance_r2.csv"
OLD_COMMIT = "44c2b49c0ed115d39c155283650d985c1f1843fa"
NEW_COMMIT = "128d172011ca22eb22f27f8ba93dc725b554b535"
OLD_SHA256 = "19b8fb42bc691a6ff8622eeda8d9703505d811e2c026230eed8d153e974a188a"
NEW_SHA256 = "66eee32ddf3c80ef107e56b8b75b4ce6f8a7c6e77e63d30bba732f57066f7697"
LICENSE_SHA256 = "9481648d57822a07ba4e7ccc0f1dc142d62feef0bd3c8f8f7058a19d40b52dd1"
GENERATED_AT = "2026-12-30T00:00:00Z"
GENERATED_AT_ISO = "2026-12-30T00:00:00+00:00"

# Exact mechanical numbers for the round-09 old -> new CSV transition.
EXPECTED = {
    "rows": (96, 96),
    "columns": (17, 17),
    "changed_rows": 46,
    "changed_rows_ratio": 46 / 96,
    "changed_fields": ["mcfadden_mean", "mcfadden_std"],
    "mcfadden_mean": {
        "direction": "increased",
        "increased": 46,
        "decreased": 0,
        "mean_before": 0.07535624552172235,
        "mean_after": 0.07543847701306364,
        "median_before": 0.07613559266560013,
        "median_after": 0.07616242990924971,
        "min_delta": 2.70924593315236e-08,
        "max_delta": 0.0005998051288073902,
    },
    "mcfadden_std": {
        "direction": "decreased",
        "increased": 0,
        "decreased": 46,
        "mean_before": 0.019719825823539597,
        "mean_after": 0.019562521140286174,
        "median_before": 0.01771012909119442,
        "median_after": 0.017270970118002583,
        "min_delta": -0.0010766830141900434,
        "max_delta": -7.885538552687699e-08,
    },
}


def write_bytes(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def write_text(path: Path, text: str) -> Path:
    return write_bytes(path, text.encode("utf-8"))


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
            "-c",
            "diff.renames=true",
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
            f"git {' '.join(args)} failed ({result.returncode}): {result.stderr}"
        )
    return result.stdout


def init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q")
    return path


def commit_all(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD").strip()


def snapshot(root: Path) -> dict[str, tuple[str, int, int]]:
    return {
        path.relative_to(root).as_posix(): (
            hashlib.sha256(path.read_bytes()).hexdigest(),
            path.stat().st_size,
            path.stat().st_mtime_ns,
        )
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


class PublicFixtureIntegrityTests(unittest.TestCase):
    """The fixture is self-contained, attributed and byte-exact."""

    @classmethod
    def setUpClass(cls):
        cls.old_bytes = (FIXTURE_DIR / "nuisance_r2_old.csv").read_bytes()
        cls.new_bytes = (FIXTURE_DIR / "nuisance_r2_new.csv").read_bytes()

    def test_fixture_files_and_hashes(self):
        self.assertEqual(len(self.old_bytes), 19054)
        self.assertEqual(len(self.new_bytes), 19058)
        self.assertEqual(hashlib.sha256(self.old_bytes).hexdigest(), OLD_SHA256)
        self.assertEqual(hashlib.sha256(self.new_bytes).hexdigest(), NEW_SHA256)
        self.assertNotEqual(self.old_bytes, self.new_bytes)
        self.assertTrue(self.old_bytes.endswith(b"\n"))
        self.assertTrue(self.new_bytes.endswith(b"\n"))
        self.assertNotIn(b"\r\n", self.old_bytes)
        self.assertNotIn(b"\r\n", self.new_bytes)
        header = self.old_bytes.split(b"\n", 1)[0].decode("utf-8")
        self.assertEqual(header.count(",") + 1, 17)
        self.assertEqual(len(self.old_bytes.splitlines()), 97)  # header + 96 rows
        self.assertEqual(len(self.new_bytes.splitlines()), 97)

    def test_fixture_license_and_origin_attribution(self):
        license_bytes = (FIXTURE_DIR / "LICENSE").read_bytes()
        self.assertEqual(hashlib.sha256(license_bytes).hexdigest(), LICENSE_SHA256)
        license_text = license_bytes.decode("utf-8")
        self.assertTrue(license_text.startswith("MIT License"))
        self.assertIn("Copyright (c) 2026 Sven Klaassen", license_text)
        origin = (FIXTURE_DIR / "ORIGIN.md").read_text(encoding="utf-8")
        self.assertIn("https://github.com/SvenKlaassen/sensitivity-for-did", origin)
        self.assertIn(OLD_COMMIT, origin)
        self.assertIn(NEW_COMMIT, origin)
        self.assertIn(CSV_RELATIVE, origin)
        self.assertIn(OLD_SHA256, origin)
        self.assertIn(NEW_SHA256, origin)
        self.assertIn("MIT", origin)


@unittest.skipUnless(HAS_GIT, "git is not available")
class Round09PublicRegressionTests(unittest.TestCase):
    """Nine-commit temp repo whose 9th commit updates the real fixture CSV."""

    @classmethod
    def setUpClass(cls):
        cls.old_bytes = (FIXTURE_DIR / "nuisance_r2_old.csv").read_bytes()
        cls.new_bytes = (FIXTURE_DIR / "nuisance_r2_new.csv").read_bytes()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = init_repo(Path(tmp.name) / "sensitivity-for-did")

        write_text(
            cls.repo / "README.md",
            "# sensitivity-for-did public regression fixture\n\n"
            "Roundweft mechanical observation test repository.\n",
        )
        write_text(cls.repo / "src" / "analysis.py", "def run():\n    return 0\n")
        write_bytes(cls.repo / CSV_RELATIVE, cls.old_bytes)
        cls.hashes = [
            commit_all(
                cls.repo,
                "Round 01: initial replication package with old sweep table",
            )
        ]
        for number in range(2, 9):
            write_text(
                cls.repo / "notes" / f"round-{number:02d}.md",
                f"# Round {number:02d} notes\n\n"
                f"Mechanical observation regression placeholder note {number}.\n",
            )
            cls.hashes.append(
                commit_all(cls.repo, f"Round {number:02d}: add research note")
            )
        write_bytes(cls.repo / CSV_RELATIVE, cls.new_bytes)
        cls.hashes.append(
            commit_all(
                cls.repo,
                "Round 09: set negative nuisance R2 to zero per cell and rerun the sweeps",
            )
        )
        assert len(cls.hashes) == 9

        cls.inference = infer_rounds(cls.repo)
        cls.before = snapshot(cls.repo)
        cls.observation = build_observations(
            cls.repo,
            cls.inference,
            title="sensitivity-for-did",
            generated_at=GENERATED_AT,
        )
        cls.observation_again = build_observations(
            cls.repo,
            cls.inference,
            title="sensitivity-for-did",
            generated_at=GENERATED_AT,
        )
        cls.after = snapshot(cls.repo)

    def test_inference_is_nine_git_rounds(self):
        inference = self.inference
        self.assertEqual(inference["method"], "git-history")
        self.assertEqual(inference["confidence"], "medium")
        self.assertFalse(inference["requires_confirmation"])
        self.assertEqual([item["id"] for item in inference["rounds"]], [f"{i:02d}" for i in range(1, 10)])
        self.assertEqual(
            [item["source"]["ref"] for item in inference["rounds"]], self.hashes
        )

    def test_round_09_files_and_provenance(self):
        observation = self.observation
        self.assertEqual(observation["method"], "git-history")
        self.assertEqual(observation["confidence"], "medium")
        self.assertEqual(observation["generated_at"], GENERATED_AT_ISO)
        self.assertEqual(observation["project"]["title"], "sensitivity-for-did")
        self.assertEqual(observation["project"]["root"], self.repo.resolve().as_posix())
        self.assertEqual(observation["observation_version"], "0.2")
        self.assertEqual(observation["kind"], "mechanical_observation")
        self.assertEqual(len(observation["rounds"]), 9)

        round_item = observation["rounds"][8]
        self.assertEqual(round_item["id"], "09")
        self.assertEqual(
            round_item["title"],
            "Round 09: set negative nuisance R2 to zero per cell and rerun the sweeps",
        )
        self.assertEqual(round_item["source"]["kind"], "git")
        self.assertEqual(round_item["source"]["ref"], self.hashes[8])
        self.assertEqual(round_item["source"]["subject"], round_item["title"])
        self.assertEqual(round_item["parent"]["ref"], self.hashes[7])
        self.assertEqual(round_item["parent"]["subject"], "Round 08: add research note")
        self.assertEqual(round_item["date"], round_item["source"]["date"])
        self.assertIn("T", round_item["date"])
        self.assertEqual(
            round_item["files"],
            {
                "added": [],
                "modified": [CSV_RELATIVE],
                "removed": [],
                "renamed": [],
            },
        )
        self.assertEqual(
            round_item["categories"],
            {"result_table": {"count": 1, "paths": [CSV_RELATIVE]}},
        )
        self.assertEqual(
            round_item["code"],
            {"changed_files": 0, "added_lines": 0, "removed_lines": 0},
        )
        self.assertEqual(round_item["notes"], [])
        self.assertEqual(
            round_item["inventory"],
            [
                {
                    "path": CSV_RELATIVE,
                    "change": "modified",
                    "category": "result_table",
                    "sha256": NEW_SHA256,
                    "size_bytes": 19058,
                    "table": {"format": "csv", "rows": 96, "columns": 17},
                }
            ],
        )

    def test_round_09_real_regression_numbers(self):
        round_item = self.observation["rounds"][8]
        self.assertEqual(len(round_item["tables"]), 1)
        table = round_item["tables"][0]
        expected = EXPECTED
        self.assertEqual(table["path"], CSV_RELATIVE)
        self.assertEqual(table["change"], "modified")
        self.assertEqual(table["format"], "csv")
        self.assertEqual(
            (table["rows_before"], table["rows_after"]), expected["rows"]
        )
        self.assertEqual(
            (table["columns_before"], table["columns_after"]), expected["columns"]
        )
        self.assertEqual(table["changed_rows"], expected["changed_rows"])
        self.assertAlmostEqual(
            table["changed_rows_ratio"], expected["changed_rows_ratio"], places=12
        )
        self.assertAlmostEqual(table["changed_rows_ratio"], 0.4791666666666667, places=12)
        self.assertEqual(table["changed_fields"], expected["changed_fields"])
        self.assertEqual(table["rows_added"], 0)
        self.assertEqual(table["rows_removed"], 0)
        self.assertEqual(table["note"], "")
        matching = table["matching"]
        self.assertEqual(matching["mode"], "inferred_key")
        self.assertEqual(matching["status"], "matched")
        self.assertEqual(
            matching["key_columns"],
            ["nuisance", "n_obs", "r2_alpha_source", "g", "t_eval"],
        )
        self.assertEqual(matching["key_source"], "inferred")
        self.assertTrue(matching["reliable"])
        self.assertFalse(matching["order_changed"])
        self.assertEqual(matching["rows_matched"], 96)
        self.assertEqual(matching["rows_unmatched_before"], 0)
        self.assertEqual(matching["rows_unmatched_after"], 0)
        self.assertIsNone(matching["positional_diff_rows"])
        self.assertEqual(matching["positional_changed_fields"], [])
        self.assertEqual(
            matching["note"],
            "Rows matched by inferred key ['nuisance', 'n_obs', 'r2_alpha_source', "
            "'g', 't_eval']; 46 matched row(s) changed.",
        )
        # Result columns must never become part of the inferred key.
        result_columns = {
            "r2_y_dx_mean",
            "r2_y_dx_std",
            "r2_d_x_mean",
            "r2_d_x_std",
            "mcfadden_mean",
            "mcfadden_std",
        }
        self.assertTrue(result_columns.isdisjoint(matching["key_columns"]))
        self.assertTrue(
            set(matching["key_columns"]) <= {field["name"] for field in table["fields"]}
        )

        fields = {field["name"]: field for field in table["fields"]}
        self.assertEqual(len(table["fields"]), 17)
        self.assertEqual(len(fields), 17)
        self.assertEqual(
            [field["name"] for field in table["fields"]],
            [
                "dgp_type",
                "assignment_method",
                "control_group",
                "nuisance",
                "n_obs",
                "sensitivity_input",
                "r2_alpha_source",
                "g",
                "t_pre",
                "t_eval",
                "r2_y_dx_mean",
                "r2_y_dx_std",
                "r2_d_x_mean",
                "r2_d_x_std",
                "mcfadden_mean",
                "mcfadden_std",
                "n_rep",
            ],
        )
        for name in expected["changed_fields"]:
            spec = expected[name]
            field = fields[name]
            self.assertTrue(field["changed"], name)
            self.assertTrue(field["numeric_changed"], name)
            self.assertEqual(field["direction"], spec["direction"], name)
            self.assertEqual(field["values_increased"], spec["increased"], name)
            self.assertEqual(field["values_decreased"], spec["decreased"], name)
            self.assertAlmostEqual(field["mean_before"], spec["mean_before"], places=12)
            self.assertAlmostEqual(field["mean_after"], spec["mean_after"], places=12)
            self.assertAlmostEqual(
                field["median_before"], spec["median_before"], places=12
            )
            self.assertAlmostEqual(
                field["median_after"], spec["median_after"], places=12
            )
            self.assertAlmostEqual(field["min_delta"], spec["min_delta"], places=12)
            self.assertAlmostEqual(field["max_delta"], spec["max_delta"], places=12)

        mean_field = fields["mcfadden_mean"]
        self.assertGreater(mean_field["mean_after"], mean_field["mean_before"])
        self.assertGreater(mean_field["median_after"], mean_field["median_before"])
        self.assertEqual(mean_field["values_increased"], 46)
        self.assertEqual(mean_field["values_decreased"], 0)
        self.assertGreater(mean_field["min_delta"], 0.0)
        self.assertGreater(mean_field["max_delta"], 0.0)
        self.assertLess(mean_field["max_delta"], 0.001)

        std_field = fields["mcfadden_std"]
        self.assertEqual(std_field["direction"], "decreased")
        self.assertEqual(std_field["values_increased"], 0)
        self.assertEqual(std_field["values_decreased"], 46)
        self.assertLess(std_field["mean_after"], std_field["mean_before"])
        self.assertLess(std_field["median_after"], std_field["median_before"])
        self.assertLess(std_field["min_delta"], 0.0)
        self.assertLess(std_field["max_delta"], 0.0)
        self.assertGreater(std_field["min_delta"], -0.0011)

        for name, field in fields.items():
            if name in expected["changed_fields"]:
                continue
            self.assertFalse(field["changed"], name)
            self.assertFalse(field["numeric_changed"], name)
            self.assertEqual(field["direction"], "unchanged", name)
            self.assertEqual(field["values_increased"], 0, name)
            self.assertEqual(field["values_decreased"], 0, name)
            self.assertIsNone(field["min_delta"], name)
            self.assertIsNone(field["max_delta"], name)

    def test_round_01_root_table_and_summary(self):
        observation = self.observation
        first = observation["rounds"][0]
        self.assertEqual(first["id"], "01")
        self.assertIsNone(first["parent"])
        self.assertEqual(first["source"]["ref"], self.hashes[0])
        self.assertEqual(
            first["files"]["added"],
            ["README.md", CSV_RELATIVE, "src/analysis.py"],
        )
        self.assertEqual(first["files"]["modified"], [])
        self.assertTrue(any("Root commit" in note for note in first["notes"]))
        self.assertEqual(
            first["code"],
            {"changed_files": 1, "added_lines": 2, "removed_lines": 0},
        )
        added_table = first["tables"][0]
        self.assertEqual(added_table["path"], CSV_RELATIVE)
        self.assertEqual(added_table["change"], "added")
        self.assertIsNone(added_table["rows_before"])
        self.assertEqual(added_table["rows_after"], 96)
        self.assertEqual(added_table["columns_after"], 17)
        self.assertEqual(added_table["changed_rows"], 0)
        self.assertIsNone(added_table["changed_rows_ratio"])
        self.assertEqual(added_table["rows_added"], 96)
        self.assertEqual(added_table["rows_removed"], 0)
        self.assertTrue(all(not field["changed"] for field in added_table["fields"]))
        self.assertEqual(added_table["matching"]["mode"], "not_applicable")
        self.assertEqual(added_table["matching"]["status"], "not_applicable")
        self.assertFalse(added_table["matching"]["reliable"])
        self.assertEqual(added_table["matching"]["key_columns"], [])
        self.assertIsNone(added_table["matching"]["order_changed"])
        self.assertIn("Not applicable", added_table["matching"]["note"])

        summary = observation["summary"]
        self.assertEqual(summary["round_count"], 9)
        self.assertEqual(
            summary["file_change_counts"],
            {"added": 10, "modified": 1, "removed": 0, "renamed": 0, "total": 11},
        )
        self.assertEqual(
            summary["rounds_with_research_changes"],
            ["01", "02", "03", "04", "05", "06", "07", "08"],
        )
        self.assertEqual(summary["rounds_with_code_changes"], ["01"])
        self.assertEqual(summary["rounds_with_table_changes"], ["01", "09"])
        self.assertEqual(summary["rounds_with_numeric_changes"], ["09"])
        self.assertEqual(summary["rounds_with_row_order_changes"], [])
        self.assertEqual(summary["rounds_with_unmatched_tables"], [])
        self.assertEqual(
            summary["numeric_change_totals"],
            {"tables": 1, "rows": 46, "fields": 2},
        )
        self.assertEqual(
            summary["table_change_totals"],
            {"changed_rows": 46, "rows_added": 96, "rows_removed": 0},
        )
        self.assertEqual(
            summary["row_matching_totals"],
            {
                "declared_key": 0,
                "inferred_key": 1,
                "content_multiset": 0,
                "unmatched": 0,
                "not_applicable": 1,
            },
        )
        self.assertEqual(
            summary["repetition_candidate_ids"],
            ["02", "03", "04", "05", "06", "07", "08"],
        )
        self.assertEqual(summary["exact_duplicate_count"], 0)
        self.assertEqual(summary["exact_duplicate_round_ids"], [])
        self.assertEqual(summary["inventory_only_round_ids"], [])
        self.assertEqual(summary["limitations"], observation["limitations"])
        for number in range(2, 9):
            round_item = observation["rounds"][number - 1]
            self.assertEqual(round_item["repetition"]["candidate"], True)
            self.assertEqual(
                round_item["repetition"]["signals"], ["docs_metadata_only"]
            )
            self.assertEqual(round_item["files"]["added"], [f"notes/round-{number:02d}.md"])

    def test_round_09_has_no_repetition_candidate_and_no_semantic_layer(self):
        round_item = self.observation["rounds"][8]
        repetition = round_item["repetition"]
        self.assertFalse(repetition["candidate"])
        self.assertEqual(repetition["signals"], [])
        self.assertEqual(repetition["exact_duplicate_files"], [])
        self.assertIn("absence of a signal is not evidence", repetition["note"])
        semantic = self.observation["semantic_layer"]
        self.assertFalse(semantic["included"])
        self.assertIn("No semantic labels", semantic["note"])
        self.assertIn("model or network calls", semantic["note"])
        serialized = json.dumps(self.observation).lower()
        for forbidden in ('"claim"', '"effect"', '"progress":', '"stagnation":', '"significant":'):
            self.assertNotIn(forbidden, serialized)

    def test_deterministic_json_and_read_only_build(self):
        self.assertEqual(self.before, self.after)
        self.assertEqual(
            json.dumps(self.observation, ensure_ascii=False, sort_keys=True),
            json.dumps(self.observation_again, ensure_ascii=False, sort_keys=True),
        )
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(
            git(self.repo, "rev-list", "--count", "HEAD").strip(), "9"
        )
        worktree_files = sorted(
            path for path in self.after if not path.startswith(".git/")
        )
        self.assertEqual(
            worktree_files,
            sorted([
                "README.md",
                CSV_RELATIVE,
                "notes/round-02.md",
                "notes/round-03.md",
                "notes/round-04.md",
                "notes/round-05.md",
                "notes/round-06.md",
                "notes/round-07.md",
                "notes/round-08.md",
                "src/analysis.py",
            ]),
        )


@unittest.skipUnless(HAS_GIT, "git is not available")
class PublicWorkCopyTests(unittest.TestCase):
    """Optional check against the local MIT work copy, when it is present."""

    def test_local_work_copy_reproduces_fixture(self):
        if not (WORK_COPY / ".git").exists():
            self.skipTest("local public work copy is not present")
        old_bytes = (FIXTURE_DIR / "nuisance_r2_old.csv").read_bytes()
        new_bytes = (FIXTURE_DIR / "nuisance_r2_new.csv").read_bytes()
        license_bytes = (FIXTURE_DIR / "LICENSE").read_bytes()

        def show(spec: str) -> bytes:
            result = subprocess.run(
                ["git", "-C", str(WORK_COPY), "show", spec],
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        # Provenance: the fixture is byte-identical to the upstream blobs.
        self.assertEqual(show(f"{OLD_COMMIT}:{CSV_RELATIVE}"), old_bytes)
        self.assertEqual(show(f"{NEW_COMMIT}:{CSV_RELATIVE}"), new_bytes)
        self.assertEqual(show(f"{NEW_COMMIT}:LICENSE"), license_bytes)

        inference = infer_rounds(WORK_COPY)
        self.assertEqual(inference["method"], "git-history")
        targets = [
            item for item in inference["rounds"] if item["source"]["ref"] == NEW_COMMIT
        ]
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0]["id"], "09")
        self.assertEqual(
            targets[0]["source"]["subject"],
            "Set negative nuisance R2 to zero per cell and rerun the sweeps",
        )

        trimmed = {**inference, "rounds": targets}
        observation = build_observations(
            WORK_COPY,
            trimmed,
            title="sensitivity-for-did",
            generated_at=GENERATED_AT,
        )
        round_item = observation["rounds"][0]
        self.assertEqual(round_item["id"], "09")
        self.assertEqual(round_item["parent"]["ref"], OLD_COMMIT)
        self.assertEqual(
            sorted(round_item["files"]["modified"]),
            [
                "results/sweep_dgp1/metadata.yml",
                "results/sweep_dgp1/nuisance_r2.csv",
                "results/sweep_dgp1_nyt/metadata.yml",
                "results/sweep_dgp1_nyt/nuisance_r2.csv",
                "results/sweep_dgp1_seq/metadata.yml",
                "results/sweep_dgp1_seq/nuisance_r2.csv",
                "results/sweep_dgp1_seq_nyt/metadata.yml",
                "results/sweep_dgp1_seq_nyt/nuisance_r2.csv",
                "src/did_sensitivity/sensitivity/cellwise.py",
            ],
        )
        self.assertEqual(
            round_item["code"],
            {"changed_files": 5, "added_lines": 10, "removed_lines": 7},
        )
        table = next(
            item for item in round_item["tables"] if item["path"] == CSV_RELATIVE
        )
        expected = EXPECTED
        self.assertEqual(
            (table["rows_before"], table["rows_after"]), expected["rows"]
        )
        self.assertEqual(
            (table["columns_before"], table["columns_after"]), expected["columns"]
        )
        self.assertEqual(table["changed_rows"], expected["changed_rows"])
        self.assertAlmostEqual(
            table["changed_rows_ratio"], expected["changed_rows_ratio"], places=12
        )
        self.assertEqual(table["changed_fields"], expected["changed_fields"])
        fields = {field["name"]: field for field in table["fields"]}
        for name in expected["changed_fields"]:
            spec = expected[name]
            field = fields[name]
            self.assertEqual(field["direction"], spec["direction"], name)
            self.assertEqual(field["values_increased"], spec["increased"], name)
            self.assertEqual(field["values_decreased"], spec["decreased"], name)
            self.assertAlmostEqual(field["mean_before"], spec["mean_before"], places=12)
            self.assertAlmostEqual(field["mean_after"], spec["mean_after"], places=12)
            self.assertAlmostEqual(field["min_delta"], spec["min_delta"], places=12)
            self.assertAlmostEqual(field["max_delta"], spec["max_delta"], places=12)
        for name, field in fields.items():
            if name in expected["changed_fields"]:
                continue
            self.assertFalse(field["changed"], name)
            self.assertFalse(field["numeric_changed"], name)
        self.assertEqual(table["matching"]["mode"], "inferred_key")
        self.assertEqual(table["matching"]["status"], "matched")
        self.assertTrue(table["matching"]["reliable"])
        self.assertFalse(table["matching"]["order_changed"])
        self.assertEqual(
            table["matching"]["key_columns"],
            ["nuisance", "n_obs", "r2_alpha_source", "g", "t_eval"],
        )
        result_columns = {
            "r2_y_dx_mean",
            "r2_y_dx_std",
            "r2_d_x_mean",
            "r2_d_x_std",
            "mcfadden_mean",
            "mcfadden_std",
        }
        for table_item in round_item["tables"]:
            matching = table_item["matching"]
            self.assertEqual(matching["mode"], "inferred_key", table_item["path"])
            self.assertEqual(matching["status"], "matched", table_item["path"])
            self.assertTrue(matching["reliable"], table_item["path"])
            self.assertFalse(matching["order_changed"], table_item["path"])
            self.assertEqual(matching["rows_matched"], 96, table_item["path"])
            self.assertTrue(
                result_columns.isdisjoint(matching["key_columns"]), table_item["path"]
            )

        summary = observation["summary"]
        self.assertEqual(
            summary["numeric_change_totals"],
            {"tables": 4, "rows": 154, "fields": 8},
        )
        self.assertEqual(
            summary["table_change_totals"],
            {"changed_rows": 154, "rows_added": 0, "rows_removed": 0},
        )
        self.assertEqual(summary["rounds_with_numeric_changes"], ["09"])
        self.assertEqual(summary["rounds_with_table_changes"], ["09"])
        self.assertEqual(summary["rounds_with_row_order_changes"], [])
        self.assertEqual(summary["rounds_with_unmatched_tables"], [])
        self.assertEqual(
            summary["row_matching_totals"],
            {
                "declared_key": 0,
                "inferred_key": 4,
                "content_multiset": 0,
                "unmatched": 0,
                "not_applicable": 0,
            },
        )
        self.assertEqual(summary["inventory_only_round_ids"], [])
        json.dumps(observation)


if __name__ == "__main__":
    unittest.main()
