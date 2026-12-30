import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.calibration import (
    BLIND_HEADER,
    HEADER,
    apply_calibrations,
    build_calibrated_dataset,
    parse_calibration_tsv,
    write_calibration_tsv,
)
from roundweft.schema import validate_dataset
from tests.test_schema import reviewed_dataset, sourced_dataset, valid_dataset

ROOT = Path(__file__).resolve().parents[1]


def filled_sheet(data, updates):
    blank = io.StringIO()
    write_calibration_tsv(data, blank)
    rows = list(csv.DictReader(io.StringIO(blank.getvalue()), delimiter="\t"))
    for row in rows:
        row.update(updates.get(row["round_id"], {}))
    output = io.StringIO()
    writer = csv.DictWriter(
        output, fieldnames=HEADER, delimiter="\t", lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def filled_blind_sheet(data, updates):
    blank = io.StringIO()
    write_calibration_tsv(data, blank, blind=True)
    rows = list(csv.DictReader(io.StringIO(blank.getvalue()), delimiter="\t"))
    for row in rows:
        row.update(updates.get(row["round_id"], {}))
    output = io.StringIO()
    writer = csv.DictWriter(
        output, fieldnames=BLIND_HEADER, delimiter="\t", lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


class CalibrationTests(unittest.TestCase):
    def test_blank_columns_and_escaping(self):
        data = valid_dataset()
        data["rounds"][0]["title"] = "line one\tline two\nline three"
        out = io.StringIO()
        write_calibration_tsv(data, out)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0].split("\t"), HEADER)
        self.assertEqual(lines[1].split("\t")[1], "line one line two line three")
        self.assertEqual(lines[1].split("\t")[-6:], [""] * 6)

    def test_blind_sheet_uses_new_header_sources_and_vocabularies(self):
        data = sourced_dataset()
        data["rounds"][0]["title"] = "Secret title that must not anchor the reviewer."
        data["rounds"][0]["summary"] = "AI summary that must not anchor the reviewer."
        data["rounds"][0]["evidence_refs"] = [
            {"path": "secret-evidence.csv", "locator": "row 42"}
        ]
        out = io.StringIO()
        write_calibration_tsv(data, out, blind=True)
        text = out.getvalue()
        lines = text.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0].split("\t"), BLIND_HEADER)
        self.assertEqual(
            BLIND_HEADER,
            [
                "round_id",
                "round_sources",
                "available_threads",
                "available_effects",
                "human_primary_effect",
                "human_effects",
                "human_thread_ids",
                "human_note",
            ],
        )
        self.assertEqual(
            lines[1].split("\t")[:4],
            [
                "01",
                "notes/round-01.md | note: Opening notes.",
                "T1=Main",
                "deepen=深化; correct=修正; expand=拓展; maintain=维护; spin=打转; "
                "unclear=无法判断",
            ],
        )
        self.assertEqual(lines[1].split("\t")[4:], [""] * 4)
        self.assertEqual(
            lines[2].split("\t")[:4],
            [
                "02",
                "results; notes/round-02.md",
                "T1=Main",
                "deepen=深化; correct=修正; expand=拓展; maintain=维护; spin=打转; "
                "unclear=无法判断",
            ],
        )
        self.assertEqual(lines[2].split("\t")[4:], [""] * 4)
        for unexpected in (
            "Secret title",
            "Second",
            "AI summary that must not anchor",
            "Tested it.",
            "secret-evidence.csv",
            "a.csv",
            "b.csv",
            "row 2",
            "row 3",
            "human_decision",
            "corrected_primary_effect",
        ):
            self.assertNotIn(unexpected, text)

    def test_full_parser_rejects_blind_sheet_and_directs_to_blind_review(self):
        data = valid_dataset()
        sheet = filled_blind_sheet(
            data,
            {
                "01": {
                    "human_primary_effect": "expand",
                    "human_effects": "expand",
                    "human_thread_ids": "T1",
                    "human_note": "Checked against the round materials.",
                }
            },
        )
        with self.assertRaises(ValueError) as caught:
            parse_calibration_tsv(data, io.StringIO(sheet), reviewer="Researcher")
        message = str(caught.exception)
        self.assertIn("blind review sheet", message)
        self.assertIn("blind-review", message)
        self.assertIn("parse_blind_tsv", message)

    def test_invalid_record_is_rejected(self):
        data = valid_dataset()
        data["rounds"][0]["evidence_refs"] = []
        with self.assertRaises(ValueError):
            write_calibration_tsv(data, io.StringIO())

    def test_revision_is_append_only_and_effective(self):
        source = valid_dataset()
        entries = reviewed_dataset()["calibrations"]
        calibrated = build_calibrated_dataset(source, entries)
        self.assertEqual(calibrated["review"]["status"], "human_reviewed")
        self.assertEqual(source["rounds"][0]["primary_effect"], "expand")
        self.assertNotIn("calibrations", source)
        effective = apply_calibrations(calibrated)
        self.assertEqual(effective["rounds"][0]["primary_effect"], "maintain")
        self.assertEqual(effective["rounds"][0]["summary"], "Only the pipeline was cleaned.")
        self.assertEqual(calibrated["rounds"][0]["primary_effect"], "expand")
        self.assertEqual(len(calibrated["calibrations"]), 2)

    def test_partial_calibration_keeps_draft_status(self):
        calibrated = build_calibrated_dataset(
            valid_dataset(),
            [
                {
                    "round_id": "01",
                    "decision": "confirm",
                    "reviewer": "Researcher",
                    "note": "",
                }
            ],
        )
        self.assertEqual(calibrated["review"]["status"], "ai_draft")

    def test_parse_filled_sheet_with_revision_and_aliases(self):
        data = valid_dataset()
        sheet = filled_sheet(
            data,
            {
                "01": {
                    "human_decision": "修改",
                    "human_note": "Only a pipeline cleanup.",
                    "corrected_primary_effect": "maintain",
                    "corrected_effects": "maintain",
                    "corrected_summary": "Pipeline maintenance only.",
                    "corrected_thread_ids": "T1",
                },
                "02": {"human_decision": "同意", "human_note": "Confirmed."},
            },
        )
        entries = parse_calibration_tsv(
            data,
            io.StringIO(sheet),
            reviewer="Researcher",
            reviewed_at="2026-12-30",
        )
        self.assertEqual([entry["decision"] for entry in entries], ["revise", "confirm"])
        self.assertEqual(entries[0]["corrections"]["effects"], ["maintain"])
        self.assertEqual(entries[0]["reviewer"], "Researcher")
        self.assertEqual(entries[0]["reviewed_at"], "2026-12-30")
        calibrated = build_calibrated_dataset(data, entries)
        self.assertEqual(calibrated["review"]["status"], "human_reviewed")

    def test_parse_rejects_incomplete_revision(self):
        data = valid_dataset()
        sheet = filled_sheet(
            data,
            {"01": {"human_decision": "revise", "human_note": "Missing corrections."}},
        )
        with self.assertRaises(ValueError):
            parse_calibration_tsv(data, io.StringIO(sheet), reviewer="Researcher")

    def test_parse_rejects_a_note_without_a_decision(self):
        data = valid_dataset()
        sheet = filled_sheet(data, {"01": {"human_note": "A note without a decision."}})
        with self.assertRaises(ValueError):
            parse_calibration_tsv(data, io.StringIO(sheet), reviewer="Researcher")

    def test_unknown_corrected_effect_fails_validation(self):
        data = valid_dataset()
        sheet = filled_sheet(
            data,
            {
                "01": {
                    "human_decision": "revise",
                    "human_note": "Use a different label.",
                    "corrected_primary_effect": "invented",
                    "corrected_effects": "invented",
                }
            },
        )
        entries = parse_calibration_tsv(data, io.StringIO(sheet), reviewer="Researcher")
        calibrated = build_calibrated_dataset(data, entries)
        self.assertTrue(
            any(
                "not a valid effect" in error
                for error in validate_dataset(calibrated)
            )
        )

    def test_calibrate_command_writes_new_record_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "audit.json"
            source.write_text(json.dumps(valid_dataset()), encoding="utf-8")
            sheet = root / "review.tsv"
            sheet.write_text(
                filled_sheet(
                    valid_dataset(),
                    {
                        "01": {"human_decision": "confirm", "human_note": "Yes."},
                        "02": {"human_decision": "confirm", "human_note": "Yes."},
                    },
                ),
                encoding="utf-8",
            )
            output = root / "calibrated.json"
            command = [
                sys.executable,
                "-m",
                "roundweft",
                "calibrate",
                str(source),
                str(sheet),
                "--out",
                str(output),
                "--reviewer",
                "Researcher",
            ]
            first = subprocess.run(
                command,
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            written = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(written["review"]["status"], "human_reviewed")
            self.assertEqual(len(written["calibrations"]), 2)
            self.assertNotIn("calibrations", json.loads(source.read_text(encoding="utf-8")))

            second = subprocess.run(
                command,
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(second.returncode, 1)
            self.assertIn("Refusing to overwrite", second.stderr)

    def test_calibration_command_blind_sheet_has_new_header_and_guidance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "audit.json"
            source.write_text(json.dumps(sourced_dataset()), encoding="utf-8")
            output = root / "blind.tsv"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "calibration",
                    str(source),
                    "--out",
                    str(output),
                    "--blind",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("blind review rows", result.stdout)
            self.assertIn("human_note", result.stdout)
            self.assertIn("blind-review", result.stdout)
            self.assertIn("not `calibrate`", result.stdout)
            self.assertNotIn("effect ids for corrections", result.stdout)
            text = output.read_text(encoding="utf-8")
            header = text.splitlines()[0].split("\t")
            self.assertEqual(header, BLIND_HEADER)
            self.assertIn("notes/round-01.md", text)

    def test_calibration_command_full_sheet_is_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "audit.json"
            source.write_text(json.dumps(valid_dataset()), encoding="utf-8")
            output = root / "review.tsv"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "roundweft",
                    "calibration",
                    str(source),
                    "--out",
                    str(output),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Wrote 2 calibration rows", result.stdout)
            text = output.read_text(encoding="utf-8")
            self.assertEqual(text.splitlines()[0].split("\t"), HEADER)
            self.assertIn("First", text)
            self.assertIn("a.csv [row 2]", text)


if __name__ == "__main__":
    unittest.main()
