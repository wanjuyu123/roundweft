import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.handoff import HandoffError, build_brief, run_audit
from roundweft.pack import pack_project
from roundweft.scaffold import build_initial_dataset

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tests" / "fixtures" / "fake_auditor.py"


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "roundweft", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def make_research(root: Path) -> Path:
    research = root / "research"
    (research / "notes").mkdir(parents=True)
    (research / "notes" / "round-01.md").write_text(
        "# Round 1\n\nInitial evidence.\n", encoding="utf-8"
    )
    (research / "results.csv").write_text("metric,value\naccuracy,0.72\n", encoding="utf-8")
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


class BriefTests(unittest.TestCase):
    def test_brief_writes_task_packet_and_preserves_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            packet = root / "packet"
            request = build_brief(make_draft(), snapshot, packet)

            for name in (
                "TASK.md",
                "request.json",
                "base-audit.json",
                "snapshot-manifest.json",
            ):
                self.assertTrue((packet / name).is_file(), name)
            self.assertEqual(request["schema_version"], "0.7")
            self.assertEqual(request["snapshot"]["root"], str(snapshot.resolve()))
            self.assertEqual(request["output"]["must_match"]["project_id"], "demo")
            self.assertEqual(request["output"]["must_match"]["round_ids"], ["01", "02"])
            self.assertEqual(request["round_sources"][0]["paths"], ["notes/round-01.md"])
            self.assertTrue(
                request["environment"]["ROUNDWEFT_REQUEST"].endswith("request.json")
            )
            task = (packet / "TASK.md").read_text(encoding="utf-8")
            self.assertIn("independent auditor", task)
            self.assertIn("round_sources", task)
            self.assertIn("Do not modify the snapshot", task)
            self.assertIn("effect_basis", task)
            self.assertIn("blind_reviews", task)
            self.assertEqual(
                json.loads((packet / "base-audit.json").read_text(encoding="utf-8")),
                make_draft(),
            )

    def test_brief_requires_copied_snapshot_and_declared_rounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            manifest_only = root / "manifest-only"
            pack_project(research, manifest_only, manifest_only=True)
            with self.assertRaises(HandoffError):
                build_brief(make_draft(), manifest_only, root / "packet-a")

            snapshot = root / "snapshot"
            pack_project(research, snapshot)
            base = build_initial_dataset(
                "demo",
                "Demo",
                envelope_id="env-a",
                round_sources=[{"id": "01", "paths": ["missing.csv"]}],
            )
            with self.assertRaises(HandoffError):
                build_brief(base, snapshot, root / "packet-b")

            empty = build_initial_dataset("demo", "Demo", envelope_id="env-a")
            with self.assertRaises(HandoffError):
                build_brief(empty, snapshot, root / "packet-c")

            occupied = root / "occupied"
            occupied.mkdir()
            (occupied / "keep.txt").write_text("keep", encoding="utf-8")
            with self.assertRaises(HandoffError):
                build_brief(make_draft(), snapshot, occupied)
            self.assertTrue((occupied / "keep.txt").is_file())

    def test_brief_refuses_an_already_audited_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            base = make_draft()
            base["rounds"] = [
                {
                    "id": "01",
                    "title": "Already done",
                    "summary": "Already audited.",
                    "primary_effect": "expand",
                    "effects": ["expand"],
                    "thread_ids": ["T1"],
                    "evidence_refs": [{"path": "notes/round-01.md", "locator": "all"}],
                }
            ]
            base["envelope"]["round_ids"] = ["01"]
            base["envelope"]["round_sources"] = [
                {"id": "01", "paths": ["notes/round-01.md"]}
            ]
            base["threads"] = [{"id": "T1", "name": "Main"}]
            base["claims"] = [
                {"id": "C1", "thread_id": "T1", "statement": "Already audited claim."}
            ]
            base["rounds"][0]["claim_changes"] = [
                {
                    "claim_id": "C1",
                    "change": "introduced",
                    "before": {
                        "evidence": "untested",
                        "scope": "Unspecified.",
                        "disposition": "proposed",
                        "maturity": "unassessed",
                    },
                    "after": {
                        "evidence": "suggestive",
                        "scope": "Already audited.",
                        "disposition": "proposed",
                        "maturity": "provisional",
                    },
                    "note": "Recorded in the already-audited base.",
                    "evidence_refs": [
                        {"path": "notes/round-01.md", "locator": "whole file"}
                    ],
                }
            ]
            with self.assertRaises(HandoffError):
                build_brief(base, snapshot, root / "packet")


class RunAuditTests(unittest.TestCase):
    def test_run_audit_imports_external_result_and_keeps_workdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            base = make_draft()
            out = root / "merged.json"
            workdir = root / "task"
            merged = run_audit(
                base,
                snapshot,
                out,
                runner=[
                    sys.executable,
                    str(RUNNER),
                    "--mode",
                    "ok",
                    "--request",
                    "{request}",
                    "--output",
                    "{output}",
                ],
                workdir=workdir,
            )
            self.assertEqual(len(merged["rounds"]), 2)
            self.assertEqual(merged["review"]["status"], "ai_draft")
            self.assertEqual(merged["project"]["id"], "demo")
            self.assertEqual(merged["threads"][0]["id"], "T-audit")
            self.assertEqual(
                merged["rounds"][0]["evidence_refs"][0]["path"], "notes/round-01.md"
            )
            self.assertTrue(out.is_file())
            self.assertTrue((workdir / "TASK.md").is_file())
            self.assertTrue((workdir / "incoming.json").is_file())

    def test_run_audit_rejects_untrusted_or_broken_results(self):
        modes = (
            "human",
            "calibrations",
            "blind",
            "invalid",
            "missing-ref",
            "fail",
            "no-output",
        )
        for mode in modes:
            with self.subTest(mode=mode):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    snapshot = root / "snapshot"
                    pack_project(make_research(root), snapshot)
                    out = root / "merged.json"
                    with self.assertRaises(HandoffError):
                        run_audit(
                            make_draft(),
                            snapshot,
                            out,
                            runner=[
                                sys.executable,
                                str(RUNNER),
                                "--mode",
                                mode,
                            ],
                            workdir=root / "task",
                        )
                    self.assertFalse(out.exists())

    def test_run_audit_detects_snapshot_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            out = root / "merged.json"
            with self.assertRaises(HandoffError):
                run_audit(
                    make_draft(),
                    snapshot,
                    out,
                    runner=[sys.executable, str(RUNNER), "--mode", "corrupt-snapshot"],
                    workdir=root / "task",
                )
            self.assertFalse(out.exists())

    def test_cli_init_pack_brief_and_run_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            rounds_file = root / "rounds.json"
            rounds_file.write_text(
                json.dumps(
                    [
                        {"id": "01", "paths": ["notes/round-01.md"]},
                        {"id": "02", "paths": ["results.csv"]},
                    ]
                ),
                encoding="utf-8",
            )
            draft_dir = root / "draft"
            initialized = run_cli(
                "init",
                str(draft_dir),
                "--project-id",
                "demo",
                "--title",
                "Demo",
                "--envelope-id",
                "env-a",
                "--rounds-file",
                str(rounds_file),
            )
            self.assertEqual(initialized.returncode, 0, initialized.stderr)

            snapshot = root / "snapshot"
            packed = run_cli("pack", str(research), "--out", str(snapshot))
            self.assertEqual(packed.returncode, 0, packed.stderr)

            packet = root / "packet"
            brief = run_cli(
                "brief",
                str(draft_dir / "audit.json"),
                "--snapshot",
                str(snapshot),
                "--out",
                str(packet),
            )
            self.assertEqual(brief.returncode, 0, brief.stderr)
            self.assertTrue((packet / "TASK.md").is_file())

            merged = root / "merged.json"
            run = run_cli(
                "run-audit",
                str(draft_dir / "audit.json"),
                "--snapshot",
                str(snapshot),
                "--out",
                str(merged),
                "--runner",
                sys.executable,
                str(RUNNER),
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            data = json.loads(merged.read_text(encoding="utf-8"))
            self.assertEqual(len(data["rounds"]), 2)
            self.assertEqual(data["review"]["status"], "ai_draft")
            self.assertEqual(data["envelope"]["round_sources"][0]["id"], "01")


if __name__ == "__main__":
    unittest.main()
