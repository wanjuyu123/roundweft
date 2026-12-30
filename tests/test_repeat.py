"""Tests for repeated independent audits and the agreement report on disk."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.agreement import PAIRWISE_KEYS, UNANIMITY_KEYS
from roundweft.handoff import HandoffError, run_audit
from roundweft.pack import PackError, pack_project, verify_pack
from roundweft.repeat import RepeatError, run_repeat_audit
from roundweft.schema import validate_dataset
from roundweft.scaffold import build_initial_dataset

ROOT = Path(__file__).resolve().parents[1]
FAKE_RUNNER = ROOT / "tests" / "fixtures" / "fake_auditor.py"
VARYING_RUNNER = ROOT / "tests" / "fixtures" / "varying_auditor.py"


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


def fake_runner(*extra: str) -> list[str]:
    return [
        sys.executable,
        str(FAKE_RUNNER),
        "--mode",
        "ok",
        "--request",
        "{request}",
        "--output",
        "{output}",
        *extra,
    ]


def varying_runner() -> list[str]:
    return [
        sys.executable,
        str(VARYING_RUNNER),
        "--request",
        "{request}",
        "--output",
        "{output}",
    ]


class RepeatAuditTests(unittest.TestCase):
    def test_repeat_runs_same_snapshot_in_separate_contexts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            research = make_research(root)
            snapshot = root / "snapshot"
            pack_project(research, snapshot)
            base = make_draft()
            base_before = copy.deepcopy(base)
            out = root / "repeat-out"

            report = run_repeat_audit(base, snapshot, fake_runner(), out_dir=out)

            self.assertEqual(base, base_before)
            self.assertEqual(report["project_id"], "demo")
            self.assertEqual(report["envelope"], {"id": "env-a", "version": 1})
            self.assertEqual(report["round_ids"], ["01", "02"])
            self.assertEqual(report["run_count"], 3)
            self.assertEqual(report["round_count"], 2)
            self.assertEqual(report["out_dir"], str(out.resolve()))
            self.assertEqual(report["agreement_file"], "agreement.json")
            self.assertEqual(report["disagreement_rounds"], [])

            summary = report["summary"]
            self.assertEqual(summary["run_count"], 3)
            self.assertEqual(summary["round_count"], 2)
            self.assertEqual(summary["pair_count"], 6)
            self.assertEqual(
                summary["unanimous_counts"], {key: 2 for key in UNANIMITY_KEYS}
            )
            self.assertEqual(
                summary["unanimous_rates"], {key: 1.0 for key in UNANIMITY_KEYS}
            )
            for key in PAIRWISE_KEYS:
                self.assertEqual(summary["pairwise_means"][key], 1.0, key)

            runs = report["runs"]
            self.assertEqual(
                runs,
                [
                    {
                        "run": index,
                        "audit": f"runs/run-{index + 1:02d}/audit.json",
                        "workdir": f"runs/run-{index + 1:02d}/task",
                        "incoming": f"runs/run-{index + 1:02d}/task/incoming.json",
                    }
                    for index in range(3)
                ],
            )

            agreement_path = out / "agreement.json"
            self.assertTrue(agreement_path.is_file())
            stored = json.loads(agreement_path.read_text(encoding="utf-8"))
            self.assertEqual(stored, report)
            self.assertEqual(json.loads(json.dumps(report)), report)

            self.assertEqual(
                [entry["round_id"] for entry in report["per_round"]], ["01", "02"]
            )
            for entry in report["per_round"]:
                self.assertEqual([run["run"] for run in entry["runs"]], [0, 1, 2])
                self.assertEqual(
                    entry["unanimous"], {key: True for key in UNANIMITY_KEYS}
                )
                for run in entry["runs"]:
                    self.assertEqual(run["label"]["primary_effect"], "expand")
                    self.assertEqual(run["label"]["effects"], ["expand"])
                    self.assertEqual(run["label"]["thread_ids"], ["T-audit"])
                    self.assertEqual(
                        run["evidence_refs"],
                        [{"path": "notes/round-01.md", "locator": "whole file"}],
                    )
                    for change in run["claim_changes"]:
                        self.assertEqual(
                            set(change),
                            {"claim_id", "change", "before", "after"},
                        )
            self.assertEqual(
                report["per_round"][0]["runs"][0]["claim_changes"][0]["claim_id"],
                "C-01",
            )
            self.assertEqual(
                report["per_round"][1]["runs"][0]["claim_changes"][0]["claim_id"],
                "C-02",
            )

            audit_paths = []
            workdirs = []
            request_roots = set()
            for entry in runs:
                audit_path = out / entry["audit"]
                workdir = out / entry["workdir"]
                incoming_path = out / entry["incoming"]
                audit_paths.append(audit_path)
                workdirs.append(workdir)
                self.assertTrue(audit_path.is_file(), audit_path)
                self.assertTrue(incoming_path.is_file(), incoming_path)
                for name in (
                    "TASK.md",
                    "request.json",
                    "base-audit.json",
                    "snapshot-manifest.json",
                    "incoming.json",
                ):
                    self.assertTrue((workdir / name).is_file(), (workdir, name))
                self.assertEqual(
                    json.loads(
                        (workdir / "base-audit.json").read_text(encoding="utf-8")
                    ),
                    base,
                )
                request = json.loads(
                    (workdir / "request.json").read_text(encoding="utf-8")
                )
                self.assertEqual(request["snapshot"]["root"], str(snapshot.resolve()))
                self.assertEqual(
                    request["environment"]["ROUNDWEFT_WORKDIR"],
                    str(workdir.resolve()),
                )
                self.assertEqual(
                    request["environment"]["ROUNDWEFT_OUTPUT"],
                    str(incoming_path.resolve()),
                )
                self.assertEqual(request["output"]["path"], "incoming.json")
                request_roots.add(request["snapshot"]["root"])
                audit = json.loads(audit_path.read_text(encoding="utf-8"))
                self.assertEqual(validate_dataset(audit), [])
                self.assertEqual(len(audit["rounds"]), 2)
                self.assertEqual(audit["review"]["status"], "ai_draft")
                self.assertEqual(audit["envelope"]["round_sources"][0]["id"], "01")
            self.assertEqual(len(set(audit_paths)), 3)
            self.assertEqual(len(set(workdirs)), 3)
            self.assertEqual(request_roots, {str(snapshot.resolve())})

            verify_pack(snapshot)

            serialized = json.dumps(report).lower()
            for word in ("consensus", "majority", "vote", "progress", "truth"):
                self.assertNotIn(word, serialized)

    def test_varying_runner_reports_disagreement_and_preserves_every_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            base = make_draft()
            base["threads"] = [
                {"id": "T1", "name": "Main thread"},
                {"id": "T2", "name": "Secondary thread"},
            ]
            out = root / "repeat"
            report = run_repeat_audit(
                base, snapshot, varying_runner(), runs=3, out_dir=out
            )

            self.assertEqual(report["run_count"], 3)
            self.assertEqual(report["round_count"], 2)
            self.assertEqual(report["disagreement_rounds"], ["01", "02"])
            summary = report["summary"]
            self.assertEqual(summary["pair_count"], 6)
            self.assertEqual(
                summary["unanimous_counts"], {key: 0 for key in UNANIMITY_KEYS}
            )
            self.assertEqual(
                summary["unanimous_rates"], {key: 0.0 for key in UNANIMITY_KEYS}
            )
            for key in PAIRWISE_KEYS:
                self.assertAlmostEqual(summary["pairwise_means"][key], 1 / 3, msg=key)

            for entry in report["per_round"]:
                round_id = entry["round_id"]
                self.assertEqual(
                    entry["unanimous"], {key: False for key in UNANIMITY_KEYS}
                )
                self.assertEqual(entry["pairwise"]["pair_count"], 3)
                for key in PAIRWISE_KEYS:
                    self.assertAlmostEqual(entry["pairwise"][key], 1 / 3, msg=key)

                runs = entry["runs"]
                self.assertEqual([run["run"] for run in runs], [0, 1, 2])
                self.assertEqual(
                    [run["label"]["primary_effect"] for run in runs],
                    ["expand", "unclear", "expand"],
                )
                self.assertEqual(
                    [run["label"]["effects"] for run in runs],
                    [["expand"], ["unclear"], ["expand"]],
                )
                self.assertEqual(
                    [run["label"]["thread_ids"] for run in runs],
                    [["T1"], ["T2"], ["T1"]],
                )
                self.assertEqual(runs[0]["claim_changes"], runs[2]["claim_changes"])
                self.assertEqual(
                    [change["claim_id"] for change in runs[0]["claim_changes"]],
                    [f"C-A-{round_id}"],
                )
                self.assertEqual(
                    [change["claim_id"] for change in runs[1]["claim_changes"]],
                    [f"C-B-{round_id}"],
                )
                self.assertEqual(
                    runs[0]["claim_changes"][0]["after"]["evidence"], "suggestive"
                )
                self.assertEqual(
                    runs[1]["claim_changes"][0]["after"]["evidence"], "insufficient"
                )
                self.assertEqual(
                    runs[0]["claim_changes"][0]["after"]["scope"],
                    f"Reading A scope for round {round_id}.",
                )
                self.assertEqual(
                    runs[0]["evidence_refs"],
                    [{"path": "notes/round-01.md", "locator": "whole file"}],
                )
                self.assertEqual(runs[1]["evidence_refs"], [])
                self.assertEqual(
                    runs[2]["evidence_refs"],
                    [{"path": "notes/round-01.md", "locator": "whole file"}],
                )
                for run in runs:
                    for change in run["claim_changes"]:
                        self.assertEqual(
                            set(change),
                            {"claim_id", "change", "before", "after"},
                        )

            stored = json.loads((out / "agreement.json").read_text(encoding="utf-8"))
            self.assertEqual(stored, report)

            first_audit = json.loads(
                (out / "runs" / "run-01" / "audit.json").read_text(encoding="utf-8")
            )
            second_audit = json.loads(
                (out / "runs" / "run-02" / "audit.json").read_text(encoding="utf-8")
            )
            third_audit = json.loads(
                (out / "runs" / "run-03" / "audit.json").read_text(encoding="utf-8")
            )
            # The two matching readings differ in prose and notes; only the
            # structured semantics are treated as agreement.
            self.assertNotEqual(
                first_audit["rounds"][0]["title"],
                third_audit["rounds"][0]["title"],
            )
            self.assertNotEqual(
                first_audit["rounds"][0]["claim_changes"][0]["note"],
                third_audit["rounds"][0]["claim_changes"][0]["note"],
            )
            self.assertEqual(
                report["per_round"][0]["runs"][0]["claim_changes"],
                report["per_round"][0]["runs"][2]["claim_changes"],
            )
            self.assertEqual(second_audit["rounds"][0]["primary_effect"], "unclear")
            self.assertEqual(second_audit["rounds"][0]["thread_ids"], ["T2"])
            self.assertEqual(second_audit["rounds"][0]["evidence_refs"], [])

            request_workdirs = set()
            for entry in report["runs"]:
                audit = json.loads(
                    (out / entry["audit"]).read_text(encoding="utf-8")
                )
                self.assertEqual(validate_dataset(audit), [])
                workdir = out / entry["workdir"]
                self.assertTrue((workdir / "TASK.md").is_file())
                request = json.loads(
                    (workdir / "request.json").read_text(encoding="utf-8")
                )
                self.assertEqual(request["snapshot"]["root"], str(snapshot.resolve()))
                self.assertEqual(
                    request["environment"]["ROUNDWEFT_WORKDIR"],
                    str(workdir.resolve()),
                )
                request_workdirs.add(request["environment"]["ROUNDWEFT_WORKDIR"])
            self.assertEqual(len(request_workdirs), 3)

            # Three runs were recorded, two agreeing on reading A.  No run or
            # majority reading is promoted to a consensus field.
            serialized = json.dumps(report).lower()
            for word in (
                "consensus",
                "majority",
                "vote",
                "progress",
                "truth",
                "winner",
                "selected",
            ):
                self.assertNotIn(word, serialized)
            for run in report["per_round"][0]["runs"]:
                self.assertEqual(
                    set(run), {"run", "label", "claim_changes", "evidence_refs"}
                )

            verify_pack(snapshot)

    def test_repeat_refuses_existing_nonempty_and_unsafe_out_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            base = make_draft()

            occupied = root / "occupied"
            occupied.mkdir()
            (occupied / "keep.txt").write_text("keep", encoding="utf-8")
            with self.assertRaises(HandoffError) as caught:
                run_repeat_audit(base, snapshot, fake_runner(), out_dir=occupied)
            self.assertIsInstance(caught.exception, RepeatError)
            self.assertIn("not empty", str(caught.exception))
            self.assertEqual(
                (occupied / "keep.txt").read_text(encoding="utf-8"), "keep"
            )
            self.assertFalse((occupied / "agreement.json").exists())
            self.assertFalse((occupied / "runs").exists())

            not_a_dir = root / "file-out"
            not_a_dir.write_text("x", encoding="utf-8")
            with self.assertRaises(RepeatError) as caught:
                run_repeat_audit(base, snapshot, fake_runner(), out_dir=not_a_dir)
            self.assertIn("not a directory", str(caught.exception))
            self.assertEqual(not_a_dir.read_text(encoding="utf-8"), "x")

            inside_snapshot = snapshot / "repeat-out"
            with self.assertRaises(RepeatError) as caught:
                run_repeat_audit(
                    base, snapshot, fake_runner(), out_dir=inside_snapshot
                )
            self.assertIn("outside the snapshot", str(caught.exception))
            self.assertFalse(inside_snapshot.exists())

            empty_existing = root / "empty-out"
            empty_existing.mkdir()
            report = run_repeat_audit(
                base, snapshot, fake_runner(), runs=2, out_dir=empty_existing
            )
            self.assertEqual(report["run_count"], 2)
            self.assertEqual(report["out_dir"], str(empty_existing.resolve()))
            self.assertTrue((empty_existing / "agreement.json").is_file())
            self.assertTrue(
                (empty_existing / "runs" / "run-01" / "audit.json").is_file()
            )
            self.assertTrue(
                (empty_existing / "runs" / "run-02" / "audit.json").is_file()
            )

            with self.assertRaises(RepeatError) as caught:
                run_repeat_audit(
                    base, snapshot, fake_runner(), runs=2, out_dir=empty_existing
                )
            self.assertIn("not empty", str(caught.exception))

    def test_invalid_arguments_and_base_are_refused_before_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            base = make_draft()

            cases = (
                ("runs-one", {"runs": 1}, "runs must be"),
                ("runs-zero", {"runs": 0}, "runs must be"),
                ("runs-bool", {"runs": True}, "runs must be"),
                ("runs-str", {"runs": "3"}, "runs must be"),
                ("timeout-zero", {"timeout": 0}, "timeout"),
                ("timeout-negative", {"timeout": -1}, "timeout"),
                ("runner-empty", {"runner": []}, "runner"),
                ("runner-string", {"runner": sys.executable}, "runner"),
                ("runner-non-string", {"runner": [sys.executable, 5]}, "runner"),
                ("out-dir-missing", {"out_dir": None}, "out_dir"),
            )
            for name, overrides, message in cases:
                with self.subTest(case=name):
                    out = root / f"out-{name}"
                    kwargs = {
                        "base": base,
                        "snapshot": snapshot,
                        "runner": fake_runner(),
                        "runs": 2,
                        "out_dir": out,
                    }
                    kwargs.update(overrides)
                    with self.assertRaises(RepeatError) as caught:
                        run_repeat_audit(**kwargs)
                    self.assertIn(message, str(caught.exception))
                    if overrides.get("out_dir", out) is not None:
                        self.assertFalse((root / f"out-{name}").exists())

            with self.assertRaises(RepeatError) as caught:
                run_repeat_audit(
                    [],
                    snapshot,
                    fake_runner(),
                    runs=2,
                    out_dir=root / "out-list-base",
                )
            self.assertIn("base record must be a JSON object", str(caught.exception))
            self.assertFalse((root / "out-list-base").exists())

            empty_round_ids = build_initial_dataset(
                "demo", "Demo", envelope_id="env-a"
            )
            with self.assertRaises(RepeatError) as caught:
                run_repeat_audit(
                    empty_round_ids,
                    snapshot,
                    fake_runner(),
                    runs=2,
                    out_dir=root / "out-empty-ids",
                )
            self.assertIn("round_ids", str(caught.exception))
            self.assertFalse((root / "out-empty-ids").exists())

            broken = copy.deepcopy(base)
            broken["project"]["id"] = ""
            with self.assertRaises(RepeatError) as caught:
                run_repeat_audit(
                    broken,
                    snapshot,
                    fake_runner(),
                    runs=2,
                    out_dir=root / "out-broken",
                )
            self.assertIn("invalid base record", str(caught.exception))
            self.assertFalse((root / "out-broken").exists())

            merged = root / "merged.json"
            run_audit(
                base, snapshot, merged, runner=fake_runner(), workdir=root / "task"
            )
            audited = json.loads(merged.read_text(encoding="utf-8"))
            with self.assertRaises(RepeatError) as caught:
                run_repeat_audit(
                    audited,
                    snapshot,
                    fake_runner(),
                    runs=2,
                    out_dir=root / "out-audited",
                )
            self.assertIn("already contains audited rounds", str(caught.exception))
            self.assertFalse((root / "out-audited").exists())

            self.assertTrue(issubclass(RepeatError, HandoffError))
            self.assertTrue(issubclass(RepeatError, ValueError))

    def test_runner_failure_stops_repeat_and_writes_no_agreement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            base = make_draft()
            out = root / "repeat"
            runner = [
                sys.executable,
                str(FAKE_RUNNER),
                "--mode",
                "fail",
                "--request",
                "{request}",
                "--output",
                "{output}",
            ]
            with self.assertRaises(HandoffError):
                run_repeat_audit(base, snapshot, runner, out_dir=out)
            self.assertFalse((out / "agreement.json").exists())
            self.assertFalse((out / "runs" / "run-01" / "audit.json").exists())
            self.assertFalse((out / "runs" / "run-02").exists())
            # The failing run's task context is kept for inspection.
            self.assertTrue((out / "runs" / "run-01" / "task" / "TASK.md").is_file())
            self.assertTrue(
                (out / "runs" / "run-01" / "task" / "request.json").is_file()
            )

    def test_snapshot_verification_is_delegated_to_run_audit_each_run(self):
        # A snapshot corrupted before the repeat is refused before any runner
        # starts and before any task workdir is created.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            with (snapshot / "files" / "notes" / "round-01.md").open(
                "ab"
            ) as stream:
                stream.write(b"\ncorrupted before the repeat\n")
            out = root / "repeat"
            with self.assertRaises(HandoffError) as caught:
                run_repeat_audit(
                    make_draft(), snapshot, fake_runner(), out_dir=out
                )
            self.assertIn("snapshot verification failed", str(caught.exception))
            self.assertTrue(out.is_dir())
            self.assertFalse((out / "runs").exists())
            self.assertFalse((out / "agreement.json").exists())

        # A runner that mutates the snapshot is rejected by run_audit's
        # post-run verification; its output is not imported and no agreement
        # report is written.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_research(root), snapshot)
            out = root / "repeat"
            runner = [
                sys.executable,
                str(VARYING_RUNNER),
                "--corrupt-on-run",
                "2",
                "--request",
                "{request}",
                "--output",
                "{output}",
            ]
            with self.assertRaises(HandoffError) as caught:
                run_repeat_audit(make_draft(), snapshot, runner, out_dir=out)
            self.assertIn("snapshot changed during the audit", str(caught.exception))
            # Run 1 completed in its own context; run 2's result is rejected
            # because its runner changed the snapshot.
            self.assertTrue((out / "runs" / "run-01" / "audit.json").is_file())
            self.assertFalse((out / "runs" / "run-02" / "audit.json").exists())
            self.assertFalse((out / "runs" / "run-03").exists())
            self.assertFalse((out / "agreement.json").exists())
            self.assertTrue(
                (out / "runs" / "run-02" / "task" / "incoming.json").is_file()
            )
            with self.assertRaises(PackError):
                verify_pack(snapshot)


if __name__ == "__main__":
    unittest.main()
