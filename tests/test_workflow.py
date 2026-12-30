import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.merge import MergeError, merge_audit
from roundweft.pack import PackError, pack_project, verify_pack
from roundweft.scaffold import build_initial_dataset
from roundweft.schema import validate_dataset
from tests.test_calibration import filled_sheet
from tests.test_schema import custom_protocol, valid_dataset

ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "roundweft", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class InitTests(unittest.TestCase):
    def test_init_builds_a_valid_empty_draft(self):
        data = build_initial_dataset(
            "demo", "Demo", round_ids=["01", "02"], envelope_id="env-a"
        )
        self.assertEqual(validate_dataset(data), [])
        self.assertEqual(data["rounds"], [])
        self.assertEqual(data["envelope"]["round_ids"], ["01", "02"])
        self.assertEqual(data["protocol"]["id"], "empirical-audit")
        self.assertEqual(len(data["protocol"]["maturity_gates"]), 6)

    def test_init_embeds_a_custom_protocol(self):
        data = build_initial_dataset(
            "demo", "Demo", protocol=custom_protocol()
        )
        self.assertEqual(data["protocol"]["id"], "lab-audit")
        self.assertEqual(validate_dataset(data), [])

    def test_init_accepts_round_source_hints(self):
        data = build_initial_dataset(
            "demo",
            "Demo",
            round_sources=[
                {"id": "01", "paths": ["notes/round-01.md"], "note": "Opening notes."},
                {"id": "02", "paths": ["results"], "note": "Second round results."},
            ],
        )
        self.assertEqual(data["envelope"]["round_ids"], ["01", "02"])
        self.assertEqual(data["envelope"]["round_sources"][0]["paths"], ["notes/round-01.md"])
        self.assertEqual(validate_dataset(data), [])

    def test_init_accepts_researcher_goals(self):
        goals = [
            {
                "id": "g1",
                "level": "ultimate",
                "status": "existing",
                "statement": "Does the effect exist?",
                "success_conditions": ["A pre-specified estimate is available."],
                "source": "recorded_before",
            },
            {
                "id": "g2",
                "level": "stage",
                "status": "pending",
                "statement": None,
                "success_conditions": [],
                "source": "researcher_defined_pending",
            },
        ]
        data = build_initial_dataset("demo", "Demo", goals=goals)
        self.assertEqual(data["goals"], goals)
        self.assertEqual(validate_dataset(data), [])

    def test_init_command_writes_and_protects_the_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            draft_dir = Path(tmp) / "audit"
            command = (
                "init",
                str(draft_dir),
                "--project-id",
                "demo",
                "--title",
                "Demo",
                "--round-id",
                "01",
                "--envelope-id",
                "env-a",
            )
            first = run_cli(*command)
            self.assertEqual(first.returncode, 0, first.stderr)
            draft = json.loads((draft_dir / "audit.json").read_text(encoding="utf-8"))
            self.assertEqual(draft["envelope"]["round_ids"], ["01"])
            second = run_cli(*command)
            self.assertEqual(second.returncode, 1)
            self.assertIn("Refusing to overwrite", second.stderr)

    def test_init_command_accepts_a_rounds_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rounds = root / "rounds.json"
            rounds.write_text(
                json.dumps(
                    [
                        {"id": "01", "paths": ["notes/round-01.md"]},
                        {"id": "02", "paths": ["results"], "note": "Replication."},
                    ]
                ),
                encoding="utf-8",
            )
            draft_dir = root / "audit"
            result = run_cli(
                "init",
                str(draft_dir),
                "--project-id",
                "demo",
                "--title",
                "Demo",
                "--rounds-file",
                str(rounds),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            draft = json.loads((draft_dir / "audit.json").read_text(encoding="utf-8"))
            self.assertEqual(draft["envelope"]["round_ids"], ["01", "02"])
            self.assertEqual(len(draft["envelope"]["round_sources"]), 2)

            conflict = run_cli(
                "init",
                str(root / "other"),
                "--project-id",
                "demo",
                "--title",
                "Demo",
                "--rounds-file",
                str(rounds),
                "--round-id",
                "01",
            )
            self.assertEqual(conflict.returncode, 1)
            self.assertFalse((root / "other" / "audit.json").exists())

    def test_init_command_accepts_a_goals_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            goals = root / "goals.json"
            goals.write_text(
                json.dumps(
                    [
                        {
                            "id": "g1",
                            "level": "ultimate",
                            "status": "pending",
                            "statement": None,
                            "success_conditions": [],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            result = run_cli(
                "init",
                str(root / "audit"),
                "--project-id",
                "demo",
                "--title",
                "Demo",
                "--goals-file",
                str(goals),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            draft = json.loads((root / "audit" / "audit.json").read_text(encoding="utf-8"))
            self.assertEqual(draft["goals"][0]["id"], "g1")


class PackTests(unittest.TestCase):
    def _project(self, root: Path) -> Path:
        project = root / "project"
        (project / "notes").mkdir(parents=True)
        (project / ".git").mkdir()
        (project / "__pycache__").mkdir()
        (project / "README.md").write_text("Research notes\n", encoding="utf-8")
        (project / "notes" / "round-01.md").write_text("Round one\n", encoding="utf-8")
        (project / "notes" / "debug.log").write_text("temporary\n", encoding="utf-8")
        (project / ".git" / "config").write_text("private config\n", encoding="utf-8")
        (project / "__pycache__" / "x.pyc").write_bytes(b"cache")
        return project

    def test_pack_copies_selected_files_with_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = self._project(root)
            bundle = root / "bundle"
            manifest = pack_project(
                project, bundle, exclude=["*.log"], case_id="case-a"
            )
            paths = [entry["path"] for entry in manifest["files"]]
            self.assertEqual(paths, ["README.md", "notes/round-01.md"])
            self.assertEqual(manifest["case_id"], "case-a")
            self.assertTrue(manifest["contents_copied"])
            self.assertTrue((bundle / "files" / "README.md").is_file())
            self.assertFalse((bundle / "files" / "notes" / "debug.log").exists())
            self.assertNotIn(str(project), json.dumps(manifest))
            self.assertEqual(
                json.loads((bundle / "pack.json").read_text(encoding="utf-8"))["file_count"],
                2,
            )

    def test_manifest_only_pack_and_include_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = self._project(root)
            bundle = root / "bundle"
            manifest = pack_project(
                project, bundle, include=["notes/**"], manifest_only=True
            )
            paths = [entry["path"] for entry in manifest["files"]]
            self.assertEqual(paths, ["notes/debug.log", "notes/round-01.md"])
            self.assertFalse(manifest["contents_copied"])
            self.assertFalse((bundle / "files").exists())
            self.assertTrue((bundle / "pack.json").is_file())

    def test_pack_refuses_output_inside_project_or_nonempty_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = self._project(root)
            with self.assertRaises(PackError):
                pack_project(project, project / "bundle")
            occupied = root / "occupied"
            occupied.mkdir()
            (occupied / "old.txt").write_text("keep me", encoding="utf-8")
            with self.assertRaises(PackError):
                pack_project(project, occupied)
            self.assertTrue((occupied / "old.txt").is_file())

    def test_verify_pack_detects_changes_extra_files_and_manifest_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = self._project(root)
            bundle = root / "bundle"
            manifest = pack_project(project, bundle)
            self.assertEqual(verify_pack(bundle)["file_count"], manifest["file_count"])

            (bundle / "files" / "README.md").write_text("changed\n", encoding="utf-8")
            with self.assertRaises(PackError):
                verify_pack(bundle)

            bundle2 = root / "bundle2"
            pack_project(project, bundle2)
            (bundle2 / "files" / "extra.txt").write_text("extra\n", encoding="utf-8")
            with self.assertRaises(PackError):
                verify_pack(bundle2)

            bundle3 = root / "bundle3"
            pack_project(project, bundle3, manifest_only=True)
            with self.assertRaises(PackError):
                verify_pack(bundle3, require_files=True)
            self.assertEqual(
                verify_pack(bundle3, require_files=False)["file_count"],
                manifest["file_count"],
            )


class MergeTests(unittest.TestCase):
    def test_merge_uses_draft_scope_and_incoming_labels(self):
        base = build_initial_dataset(
            "demo", "Draft scope", round_ids=["01", "02"], envelope_id="env-a"
        )
        incoming = valid_dataset()
        incoming["project"]["title"] = "Auditor title"
        incoming["goals"] = []
        merged = merge_audit(base, incoming)
        self.assertEqual(validate_dataset(merged), [])
        self.assertEqual(merged["project"]["title"], "Draft scope")
        self.assertEqual(merged["goals"], [])
        self.assertEqual([round_item["id"] for round_item in merged["rounds"]], ["01", "02"])
        self.assertEqual(merged["threads"][0]["id"], "T1")
        self.assertEqual(merged["protocol"]["id"], "empirical-audit")

    def test_merge_follows_envelope_round_order(self):
        base = build_initial_dataset(
            "demo", "Demo", round_ids=["02", "01"], envelope_id="env-a"
        )
        incoming = valid_dataset()
        incoming["goals"] = []
        incoming["claims"].append(
            {
                "id": "C2",
                "thread_id": "T1",
                "statement": "A second independently introduced claim.",
            }
        )
        second_change = incoming["rounds"][1]["claim_changes"][0]
        incoming["rounds"][1]["primary_effect"] = "expand"
        incoming["rounds"][1]["effects"] = ["expand"]
        incoming["rounds"][1]["effect_basis"] = []
        second_change.update(
            claim_id="C2",
            change="introduced",
            before={
                "evidence": "untested",
                "scope": "Unspecified.",
                "disposition": "proposed",
                "maturity": "unassessed",
            },
            note="Introduced in round 02.",
        )
        merged = merge_audit(base, incoming)
        self.assertEqual([round_item["id"] for round_item in merged["rounds"]], ["02", "01"])

    def test_merge_rejects_mismatched_scope_protocol_or_existing_rounds(self):
        base = build_initial_dataset(
            "demo", "Demo", round_ids=["01", "02"], envelope_id="env-a"
        )
        wrong_project = valid_dataset()
        wrong_project["project"]["id"] = "another-project"
        with self.assertRaises(MergeError):
            merge_audit(base, wrong_project)

        wrong_goals = valid_dataset()
        with self.assertRaises(MergeError):
            merge_audit(base, wrong_goals)

        custom_base = build_initial_dataset(
            "demo",
            "Demo",
            round_ids=["01", "02"],
            envelope_id="env-a",
            protocol=custom_protocol(),
        )
        incoming = valid_dataset()
        incoming["goals"] = []
        with self.assertRaises(MergeError):
            merge_audit(custom_base, incoming)

        with self.assertRaises(MergeError):
            merge_audit(valid_dataset(), valid_dataset())

    def test_merge_rejects_threads_outside_a_declared_base_thread_set(self):
        base = valid_dataset()
        base["rounds"] = []
        base["threads"] = [{"id": "T2", "name": "Other thread"}]
        with self.assertRaises(MergeError):
            merge_audit(base, valid_dataset())

    def test_merge_rejects_incoming_human_blind_reviews(self):
        base = build_initial_dataset(
            "demo", "Demo", round_ids=["01", "02"], envelope_id="env-a"
        )
        incoming = valid_dataset()
        incoming["goals"] = []
        incoming["blind_reviews"] = [
            {
                "round_id": "02",
                "reviewer": "Runner",
                "ai": {
                    "primary_effect": "deepen",
                    "effects": ["deepen", "maintain"],
                    "thread_ids": ["T1"],
                },
                "human": {
                    "primary_effect": "deepen",
                    "effects": ["deepen"],
                    "thread_ids": ["T1"],
                },
                "note": "A runner must not add human blind labels.",
            }
        ]
        with self.assertRaises(MergeError):
            merge_audit(base, incoming)


class EndToEndTests(unittest.TestCase):
    def test_init_pack_import_calibrate_evidence_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = root / "research"
            research.mkdir()
            (research / "a.csv").write_text("x\n1\n", encoding="utf-8")
            (research / "b.csv").write_text("y\n2\n", encoding="utf-8")

            draft_dir = root / "audit"
            init = run_cli(
                "init",
                str(draft_dir),
                "--project-id",
                "demo",
                "--title",
                "Demonstration project",
                "--round-id",
                "01",
                "--round-id",
                "02",
                "--envelope-id",
                "env-a",
            )
            self.assertEqual(init.returncode, 0, init.stderr)

            incoming = root / "incoming.json"
            incoming_data = valid_dataset()
            incoming_data["goals"] = []
            incoming.write_text(json.dumps(incoming_data), encoding="utf-8")
            merged = root / "merged.json"
            imported = run_cli(
                "import-audit",
                str(incoming),
                "--base",
                str(draft_dir / "audit.json"),
                "--out",
                str(merged),
            )
            self.assertEqual(imported.returncode, 0, imported.stderr)
            merged_data = json.loads(merged.read_text(encoding="utf-8"))
            self.assertEqual(merged_data["project"]["title"], "Demonstration project")

            review = root / "review.tsv"
            review.write_text(
                filled_sheet(
                    merged_data,
                    {
                        "01": {"human_decision": "confirm", "human_note": "Agreed."},
                        "02": {"human_decision": "confirm", "human_note": "Agreed."},
                    },
                ),
                encoding="utf-8",
            )
            calibrated = root / "calibrated.json"
            calibrated_run = run_cli(
                "calibrate",
                str(merged),
                str(review),
                "--out",
                str(calibrated),
                "--reviewer",
                "Researcher",
            )
            self.assertEqual(calibrated_run.returncode, 0, calibrated_run.stderr)

            pack = run_cli(
                "pack",
                str(research),
                "--out",
                str(root / "bundle"),
                "--case-id",
                "demo-snapshot",
            )
            self.assertEqual(pack.returncode, 0, pack.stderr)
            self.assertTrue((root / "bundle" / "pack.json").is_file())

            evidence = run_cli(
                "evidence",
                str(calibrated),
                "--project-root",
                str(research),
                "--out",
                str(root / "evidence.json"),
            )
            self.assertEqual(evidence.returncode, 0, evidence.stderr)
            self.assertEqual(
                len(json.loads((root / "evidence.json").read_text(encoding="utf-8"))["files"]),
                2,
            )

            report = root / "report.html"
            rendered = run_cli(
                "render", str(calibrated), "--out", str(report)
            )
            self.assertEqual(rendered.returncode, 0, rendered.stderr)
            html = report.read_text(encoding="utf-8")
            self.assertIn("Demo", html)
            self.assertIn("研究者已审阅", html)
            self.assertNotIn("<script src", html)
            self.assertNotIn("<link", html)


if __name__ == "__main__":
    unittest.main()
