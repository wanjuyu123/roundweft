import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.blind import (
    blind_review_complete,
    compare_labels,
    summarize_blind_reviews,
)
from roundweft.calibration import (
    BLIND_HEADER,
    build_blind_dataset,
    parse_blind_tsv,
    write_calibration_tsv,
)
from roundweft.schema import validate_dataset
from tests.test_schema import custom_dataset, sourced_dataset, valid_dataset

ROOT = Path(__file__).resolve().parents[1]

EMPTY_COMPARISON = {
    "primary_match": False,
    "effects_exact_match": False,
    "effects_jaccard": 0.0,
    "threads_exact_match": False,
    "threads_jaccard": 0.0,
}


def label(primary, effects, threads):
    return {"primary_effect": primary, "effects": effects, "thread_ids": threads}


def ai_label(data, round_id):
    round_item = next(item for item in data["rounds"] if item["id"] == round_id)
    return label(
        round_item["primary_effect"],
        list(round_item["effects"]),
        list(round_item["thread_ids"]),
    )


def review(data, round_id, reviewer, human, note="Independent label recorded."):
    return {
        "round_id": round_id,
        "reviewer": reviewer,
        "ai": ai_label(data, round_id),
        "human": human,
        "note": note,
    }


def blind_rows(data):
    blank = io.StringIO()
    write_calibration_tsv(data, blank, blind=True)
    return list(csv.DictReader(io.StringIO(blank.getvalue()), delimiter="\t"))


def render_blind_rows(rows):
    output = io.StringIO()
    writer = csv.DictWriter(
        output, fieldnames=BLIND_HEADER, delimiter="\t", lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def blind_sheet(data, updates=None):
    rows = blind_rows(data)
    for row in rows:
        row.update((updates or {}).get(row["round_id"], {}))
    return render_blind_rows(rows)


def fill(
    primary="expand",
    effects="expand",
    threads="T1",
    note="Checked the round materials.",
):
    return {
        "human_primary_effect": primary,
        "human_effects": effects,
        "human_thread_ids": threads,
        "human_note": note,
    }


def ai_updates(data, note="Agrees with the AI draft after checking the round sources."):
    return {
        item["id"]: fill(
            primary=item["primary_effect"],
            effects="; ".join(item["effects"]),
            threads="; ".join(item["thread_ids"]),
            note=note,
        )
        for item in data["rounds"]
    }


def parse_sheet(data, sheet, reviewer="Second rater", reviewed_at=None):
    return parse_blind_tsv(
        data, io.StringIO(sheet), reviewer=reviewer, reviewed_at=reviewed_at
    )


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "roundweft", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class CompareLabelsTests(unittest.TestCase):
    def test_exact_agreement_ignores_vector_order(self):
        result = compare_labels(
            label("expand", ["expand", "maintain"], ["T1", "T2"]),
            label("expand", ["maintain", "expand"], ["T2", "T1"]),
        )
        self.assertEqual(
            result,
            {
                "primary_match": True,
                "effects_exact_match": True,
                "effects_jaccard": 1.0,
                "threads_exact_match": True,
                "threads_jaccard": 1.0,
            },
        )

    def test_partial_overlap_reports_exact_match_and_jaccard_separately(self):
        result = compare_labels(
            label("deepen", ["deepen", "maintain"], ["T1"]),
            label("maintain", ["maintain"], ["T1", "T2"]),
        )
        self.assertEqual(
            result,
            {
                "primary_match": False,
                "effects_exact_match": False,
                "effects_jaccard": 0.5,
                "threads_exact_match": False,
                "threads_jaccard": 0.5,
            },
        )

    def test_duplicate_ids_compare_as_sets(self):
        result = compare_labels(
            label("expand", ["expand", "expand"], ["T1", "T1"]),
            label("expand", ["expand"], ["T1"]),
        )
        self.assertEqual(
            result,
            {
                "primary_match": True,
                "effects_exact_match": True,
                "effects_jaccard": 1.0,
                "threads_exact_match": True,
                "threads_jaccard": 1.0,
            },
        )

    def test_missing_and_malformed_labels_never_count_as_agreement(self):
        for ai, human in (
            (None, None),
            ({}, {}),
            ([], "x"),
            ("expand", None),
            ({"primary_effect": []}, {"primary_effect": []}),
        ):
            with self.subTest(ai=ai, human=human):
                self.assertEqual(compare_labels(ai, human), EMPTY_COMPARISON)
        malformed = {
            "primary_effect": ["expand"],
            "effects": "expand",
            "thread_ids": [1, None],
        }
        self.assertEqual(compare_labels(malformed, malformed), EMPTY_COMPARISON)
        valid = label("expand", ["expand"], ["T1"])
        self.assertEqual(compare_labels({}, valid), EMPTY_COMPARISON)
        self.assertEqual(compare_labels(valid, {}), EMPTY_COMPARISON)


class SummarizeBlindReviewsTests(unittest.TestCase):
    def test_no_reviews_reports_none_rates_and_zero_counts(self):
        data = valid_dataset()
        self.assertEqual(
            summarize_blind_reviews(data),
            {
                "total_reviews": 0,
                "round_count": 2,
                "covered_rounds": 0,
                "reviewer_count": 0,
                "primary_matches": 0,
                "primary_match_rate": None,
                "effects_exact_matches": 0,
                "effects_exact_rate": None,
                "threads_exact_matches": 0,
                "threads_exact_rate": None,
                "mean_effects_jaccard": None,
                "mean_threads_jaccard": None,
            },
        )
        self.assertFalse(blind_review_complete(data))

    def test_empty_or_malformed_data_is_safe(self):
        summary = summarize_blind_reviews({})
        self.assertEqual(summary["total_reviews"], 0)
        self.assertEqual(summary["round_count"], 0)
        self.assertIsNone(summary["primary_match_rate"])
        self.assertIsNone(summary["mean_effects_jaccard"])
        self.assertFalse(blind_review_complete({}))
        self.assertFalse(blind_review_complete(None))
        self.assertFalse(blind_review_complete({"rounds": [{"id": "01"}]}))
        self.assertEqual(summarize_blind_reviews(None)["total_reviews"], 0)

    def test_mixed_reviews_report_rates_and_coverage(self):
        data = sourced_dataset()
        data["blind_reviews"] = [
            review(data, "01", "R1", label("expand", ["expand"], ["T1"])),
            review(data, "02", "R1", label("maintain", ["maintain"], ["T1"])),
            review(
                data,
                "01",
                "R2",
                label("expand", ["expand", "maintain"], ["T1"]),
            ),
        ]
        self.assertEqual(validate_dataset(data), [])
        self.assertEqual(
            summarize_blind_reviews(data),
            {
                "total_reviews": 3,
                "round_count": 2,
                "covered_rounds": 2,
                "reviewer_count": 2,
                "primary_matches": 2,
                "primary_match_rate": 2 / 3,
                "effects_exact_matches": 1,
                "effects_exact_rate": 1 / 3,
                "threads_exact_matches": 3,
                "threads_exact_rate": 1.0,
                "mean_effects_jaccard": 2 / 3,
                "mean_threads_jaccard": 1.0,
            },
        )
        self.assertTrue(blind_review_complete(data))

    def test_partial_coverage_is_allowed_but_not_complete(self):
        data = valid_dataset()
        data["blind_reviews"] = [review(data, "01", "R1", ai_label(data, "01"))]
        self.assertEqual(validate_dataset(data), [])
        summary = summarize_blind_reviews(data)
        self.assertEqual(summary["total_reviews"], 1)
        self.assertEqual(summary["round_count"], 2)
        self.assertEqual(summary["covered_rounds"], 1)
        self.assertEqual(summary["reviewer_count"], 1)
        self.assertEqual(summary["primary_matches"], 1)
        self.assertEqual(summary["primary_match_rate"], 1.0)
        self.assertFalse(blind_review_complete(data))

        data["blind_reviews"].append(review(data, "02", "R2", ai_label(data, "02")))
        self.assertTrue(blind_review_complete(data))
        self.assertEqual(summarize_blind_reviews(data)["reviewer_count"], 2)

    def test_malformed_reviews_are_safe_and_not_agreement(self):
        summary = summarize_blind_reviews(
            {
                "rounds": [{"id": "01"}, {"id": "02"}],
                "blind_reviews": [
                    {"round_id": "01", "reviewer": "R1", "ai": None, "human": "bad"},
                    {
                        "round_id": "02",
                        "reviewer": "R1",
                        "ai": {"effects": "expand"},
                        "human": {"effects": ["expand"]},
                    },
                ],
            }
        )
        self.assertEqual(summary["total_reviews"], 2)
        self.assertEqual(summary["covered_rounds"], 2)
        self.assertEqual(summary["reviewer_count"], 1)
        self.assertEqual(summary["primary_matches"], 0)
        self.assertEqual(summary["primary_match_rate"], 0.0)
        self.assertEqual(summary["effects_exact_matches"], 0)
        self.assertEqual(summary["effects_exact_rate"], 0.0)
        self.assertEqual(summary["threads_exact_matches"], 0)
        self.assertEqual(summary["threads_exact_rate"], 0.0)
        self.assertEqual(summary["mean_effects_jaccard"], 0.0)
        self.assertEqual(summary["mean_threads_jaccard"], 0.0)


class BlindSheetTests(unittest.TestCase):
    def test_sheet_columns_sources_vocabularies_and_no_ai_artifacts(self):
        data = sourced_dataset()
        data["rounds"][0]["title"] = "Secret title"
        data["rounds"][0]["summary"] = "Secret AI summary"
        data["rounds"][0]["evidence_refs"] = [
            {"path": "secret-evidence.csv", "locator": "row 42"}
        ]
        data["rounds"][1]["title"] = "Other secret title"
        data["rounds"][1]["summary"] = "Other secret summary"
        data["rounds"][1]["evidence_refs"] = [
            {"path": "other-evidence.csv", "locator": "line 7"}
        ]
        rows = blind_rows(data)
        self.assertEqual(len(rows), 2)
        self.assertEqual(set(rows[0]), set(BLIND_HEADER))
        self.assertEqual(
            rows[0]["round_sources"], "notes/round-01.md | note: Opening notes."
        )
        self.assertEqual(rows[1]["round_sources"], "results; notes/round-02.md")
        self.assertEqual(rows[0]["available_threads"], "T1=Main")
        effects = (
            "deepen=深化; correct=修正; expand=拓展; maintain=维护; spin=打转; "
            "unclear=无法判断"
        )
        self.assertEqual(rows[0]["available_effects"], effects)
        self.assertEqual(rows[1]["available_effects"], effects)
        for row in rows:
            for field in (
                "human_primary_effect",
                "human_effects",
                "human_thread_ids",
                "human_note",
            ):
                self.assertEqual(row[field], "")
            for field in (
                "title",
                "summary",
                "evidence_refs",
                "primary_effect",
                "effects",
                "thread_ids",
                "human_decision",
            ):
                self.assertNotIn(field, row)

        text = render_blind_rows(rows)
        for unexpected in (
            "Secret title",
            "Other secret title",
            "Secret AI summary",
            "Other secret summary",
            "secret-evidence.csv",
            "other-evidence.csv",
            "row 42",
            "line 7",
            "confirm",
            "revise",
            "uncertain",
            "human_decision",
            "corrected_primary_effect",
        ):
            self.assertNotIn(unexpected, text)

    def test_declared_sources_include_paths_and_notes(self):
        data = valid_dataset()
        data["envelope"]["round_sources"] = [
            {
                "id": "01",
                "paths": ["explore_20250115"],
                "note": "第01轮：初始问题与探索结果；该轮探索目录，含 README、脚本与输出表。",
            },
            {
                "id": "02",
                "paths": ["explore_20250115_sectors", "notes/round-02.md"],
                "note": "第02轮：分组差异分析。",
            },
        ]
        self.assertEqual(validate_dataset(data), [])
        rows = blind_rows(data)
        self.assertEqual(
            rows[0]["round_sources"],
            "explore_20250115 | note: "
            "第01轮：初始问题与探索结果；该轮探索目录，含 README、脚本与输出表。",
        )
        self.assertEqual(
            rows[1]["round_sources"],
            "explore_20250115_sectors; notes/round-02.md | note: 第02轮：分组差异分析。",
        )

    def test_missing_round_sources_render_not_declared(self):
        rows = blind_rows(valid_dataset())
        self.assertEqual(
            [row["round_sources"] for row in rows],
            ["not declared", "not declared"],
        )
        data = valid_dataset()
        data["envelope"]["round_sources"] = None
        self.assertEqual(validate_dataset(data), [])
        rows = blind_rows(data)
        self.assertEqual(
            [row["round_sources"] for row in rows],
            ["not declared", "not declared"],
        )

    def test_custom_protocol_and_thread_vocabulary(self):
        data = custom_dataset()
        data["threads"].append({"id": "T2", "name": "Robustness"})
        self.assertEqual(validate_dataset(data), [])
        rows = blind_rows(data)
        self.assertEqual(rows[0]["available_threads"], "T1=Main; T2=Robustness")
        self.assertEqual(rows[1]["available_threads"], "T1=Main; T2=Robustness")
        self.assertEqual(rows[0]["available_effects"], "advance=推进; stall=停滞; unknown=未定")
        self.assertEqual(rows[1]["available_effects"], "advance=推进; stall=停滞; unknown=未定")
        self.assertNotIn("deepen=深化", rows[0]["available_effects"])

    def test_source_note_escaping_keeps_eight_columns(self):
        data = sourced_dataset()
        data["envelope"]["round_sources"][0]["note"] = (
            "line one\tline two\nline three"
        )
        text = blind_sheet(data)
        lines = text.splitlines()
        self.assertEqual(len(lines), 3)
        cells = lines[1].split("\t")
        self.assertEqual(len(cells), len(BLIND_HEADER))
        self.assertEqual(
            cells[1], "notes/round-01.md | note: line one line two line three"
        )


class ParseBlindTsvTests(unittest.TestCase):
    def test_parse_partial_coverage_skips_blank_rows_and_snapshots_ai(self):
        data = sourced_dataset()
        rows = blind_rows(data)
        rows[0].update(fill())
        rows.append({name: "" for name in BLIND_HEADER})
        entries = parse_sheet(
            data, render_blind_rows(rows), reviewed_at="2026-12-30"
        )
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["round_id"], "01")
        self.assertEqual(entry["reviewer"], "Second rater")
        self.assertEqual(entry["reviewed_at"], "2026-12-30")
        self.assertEqual(entry["note"], "Checked the round materials.")
        self.assertEqual(entry["human"], label("expand", ["expand"], ["T1"]))
        self.assertEqual(entry["ai"], ai_label(data, "01"))
        self.assertEqual(
            set(entry), {"round_id", "reviewer", "reviewed_at", "ai", "human", "note"}
        )
        # The snapshot is a copy, not an alias of the raw round labels.
        entry["ai"]["effects"].append("maintain")
        self.assertEqual(data["rounds"][0]["effects"], ["expand"])

    def test_parse_full_coverage_and_reviewer_metadata(self):
        data = sourced_dataset()
        sheet = blind_sheet(data, ai_updates(data))
        entries = parse_sheet(data, sheet, reviewer="  Second rater  ")
        self.assertEqual([entry["round_id"] for entry in entries], ["01", "02"])
        self.assertEqual(entries[0]["reviewer"], "Second rater")
        self.assertNotIn("reviewed_at", entries[0])
        self.assertEqual(entries[1]["ai"], ai_label(data, "02"))
        self.assertEqual(entries[1]["human"], ai_label(data, "02"))
        dated = parse_sheet(data, sheet, reviewed_at="2026-12-30")
        self.assertEqual([entry["reviewed_at"] for entry in dated], ["2026-12-30", "2026-12-30"])
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, sheet, reviewer="   ")
        self.assertIn("reviewer must be a non-empty name", str(caught.exception))

    def test_parse_snapshots_current_raw_round_labels(self):
        data = valid_dataset()
        sheet = blind_sheet(data, {"01": fill()})
        data["rounds"][0]["primary_effect"] = "maintain"
        data["rounds"][0]["effects"] = ["maintain"]
        entries = parse_sheet(data, sheet)
        self.assertEqual(entries[0]["human"], label("expand", ["expand"], ["T1"]))
        self.assertEqual(entries[0]["ai"], label("maintain", ["maintain"], ["T1"]))
        self.assertEqual(validate_dataset(build_blind_dataset(data, entries)), [])

    def test_parse_rejects_primary_outside_effect_vector(self):
        data = valid_dataset()
        sheet = blind_sheet(
            data,
            {"01": fill(primary="maintain", effects="expand")},
        )
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, sheet)
        self.assertIn("must be included in human_effects", str(caught.exception))

    def test_parse_rejects_unknown_effect(self):
        data = valid_dataset()
        sheet = blind_sheet(
            data,
            {
                "01": fill(effects="expand; invented"),
                "02": fill(primary="invented", effects="invented"),
            },
        )
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, sheet)
        message = str(caught.exception)
        self.assertIn("unknown effect id(s) for round 01: invented", message)
        self.assertIn(
            "available: deepen, correct, expand, maintain, spin, unclear", message
        )

    def test_parse_rejects_effects_from_another_protocol(self):
        data = custom_dataset()
        sheet = blind_sheet(data, {"01": fill(primary="expand", effects="expand")})
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, sheet)
        message = str(caught.exception)
        self.assertIn("unknown effect id(s) for round 01: expand", message)
        self.assertIn("available: advance, stall, unknown", message)

    def test_parse_accepts_custom_protocol_labels(self):
        data = custom_dataset()
        sheet = blind_sheet(
            data,
            {"01": fill(primary="advance", effects="advance", note="Fits the lab protocol.")},
        )
        entries = parse_sheet(data, sheet)
        self.assertEqual(entries[0]["human"], label("advance", ["advance"], ["T1"]))
        self.assertEqual(entries[0]["ai"], label("advance", ["advance"], ["T1"]))
        self.assertEqual(validate_dataset(build_blind_dataset(data, entries)), [])

    def test_parse_rejects_unknown_thread(self):
        data = valid_dataset()
        sheet = blind_sheet(data, {"01": fill(threads="T1; T9")})
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, sheet)
        message = str(caught.exception)
        self.assertIn("unknown thread id(s) for round 01: T9", message)
        self.assertIn("available: T1", message)

    def test_parse_rejects_duplicate_effect_and_thread_ids(self):
        data = valid_dataset()
        with self.assertRaises(ValueError) as caught:
            parse_sheet(
                data,
                blind_sheet(data, {"01": fill(effects="expand; expand")}),
            )
        self.assertIn("duplicate effect ids", str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            parse_sheet(
                data,
                blind_sheet(data, {"01": fill(threads="T1; T1")}),
            )
        self.assertIn("duplicate thread ids", str(caught.exception))

    def test_parse_requires_complete_rows_and_a_rationale(self):
        data = valid_dataset()
        cases = (
            (fill(note=""), "human_note"),
            (
                {
                    "human_primary_effect": "expand",
                    "human_effects": "expand",
                    "human_thread_ids": "T1",
                    "human_note": "   ",
                },
                "human_note",
            ),
            ({"human_note": "Only a rationale."}, "human_primary_effect"),
            (fill(primary=""), "human_primary_effect"),
            (fill(effects=""), "human_effects"),
            (fill(threads=""), "human_thread_ids"),
        )
        for updates, missing in cases:
            with self.subTest(updates=updates):
                with self.assertRaises(ValueError) as caught:
                    parse_sheet(data, blind_sheet(data, {"01": updates}))
                message = str(caught.exception)
                self.assertIn("incomplete blind review for round 01", message)
                self.assertIn(missing, message)

    def test_parse_rejects_duplicate_round_rows_in_the_sheet(self):
        data = valid_dataset()
        rows = blind_rows(data)
        rows[0].update(fill())
        rows[1].update(
            fill(primary="deepen", effects="deepen; maintain", note="Same round again.")
        )
        rows[1]["round_id"] = "01"
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, render_blind_rows(rows))
        self.assertIn(
            "duplicate blind review row for round 01", str(caught.exception)
        )

    def test_parse_rejects_unknown_or_missing_round_ids(self):
        data = valid_dataset()
        rows = blind_rows(data)
        rows[0].update(fill())
        rows[0]["round_id"] = "99"
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, render_blind_rows(rows))
        self.assertIn("unknown round id '99'", str(caught.exception))

        rows = blind_rows(data)
        rows[0].update(fill())
        rows[0]["round_id"] = ""
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, render_blind_rows(rows))
        self.assertIn("round_id is required", str(caught.exception))

    def test_parse_rejects_a_sheet_with_no_filled_rows(self):
        data = valid_dataset()
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, blind_sheet(data))
        self.assertIn("contains no filled rows", str(caught.exception))

    def test_parse_rejects_wrong_headers(self):
        data = valid_dataset()
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, "")
        self.assertIn("has no header", str(caught.exception))

        cases = (
            (BLIND_HEADER[:-1], "missing: human_note"),
            (BLIND_HEADER + ["human_decision"], "unexpected: human_decision"),
            (list(reversed(BLIND_HEADER)), "out of order"),
            (
                [
                    "round_id",
                    "round_sources",
                    "human_decision",
                    "human_note",
                    "corrected_primary_effect",
                    "corrected_effects",
                    "corrected_summary",
                    "corrected_thread_ids",
                ],
                "missing:",
            ),
        )
        for header, expected in cases:
            with self.subTest(header=header):
                output = io.StringIO()
                csv.writer(output, delimiter="\t", lineterminator="\n").writerow(header)
                with self.assertRaises(ValueError) as caught:
                    parse_sheet(data, output.getvalue())
                message = str(caught.exception)
                self.assertIn("must have exactly the blind sheet columns", message)
                self.assertIn(expected, message)

    def test_parse_rejects_a_full_calibration_sheet(self):
        data = valid_dataset()
        full = io.StringIO()
        write_calibration_tsv(data, full)
        with self.assertRaises(ValueError) as caught:
            parse_sheet(data, full.getvalue())
        message = str(caught.exception)
        self.assertIn("full calibration sheet", message)
        self.assertIn("calibrate", message)


class BuildBlindDatasetTests(unittest.TestCase):
    def test_build_appends_to_copy_and_keeps_ai_draft(self):
        data = sourced_dataset()
        entries = parse_sheet(data, blind_sheet(data, ai_updates(data)))
        result = build_blind_dataset(data, entries)
        self.assertEqual(result["review"]["status"], "ai_draft")
        self.assertNotIn("calibrations", result)
        self.assertEqual(len(result["blind_reviews"]), 2)
        self.assertEqual(data["blind_reviews"], [])
        self.assertEqual(result["blind_reviews"][0]["ai"], ai_label(data, "01"))
        self.assertEqual(result["blind_reviews"][0]["human"], ai_label(data, "01"))
        self.assertEqual(validate_dataset(result), [])

        entries[0]["note"] = "Edited after building."
        self.assertNotEqual(
            result["blind_reviews"][0]["note"], "Edited after building."
        )

    def test_build_appends_a_second_reviewer_without_marking_reviewed(self):
        data = sourced_dataset()
        first = build_blind_dataset(
            data,
            parse_sheet(
                data,
                blind_sheet(data, {"01": fill(note="R1 checked round 01.")}),
                reviewer="R1",
            ),
        )
        second_updates = {
            "01": fill(
                primary="maintain",
                effects="maintain",
                note="R2 disagrees on round 01.",
            ),
            "02": fill(
                primary="deepen",
                effects="deepen; maintain",
                note="R2 agrees on round 02.",
            ),
        }
        second = build_blind_dataset(
            first,
            parse_sheet(
                first,
                blind_sheet(first, second_updates),
                reviewer="R2",
            ),
        )
        keys = {
            (item["round_id"], item["reviewer"])
            for item in second["blind_reviews"]
        }
        self.assertEqual(keys, {("01", "R1"), ("01", "R2"), ("02", "R2")})
        self.assertEqual(second["review"]["status"], "ai_draft")
        self.assertEqual(len(first["blind_reviews"]), 1)
        self.assertEqual(len(data["blind_reviews"]), 0)
        self.assertEqual(validate_dataset(second), [])

    def test_build_rejects_duplicate_round_and_reviewer(self):
        data = sourced_dataset()
        first = build_blind_dataset(
            data,
            parse_sheet(
                data,
                blind_sheet(data, {"01": fill()}),
                reviewer="R1",
            ),
        )
        with self.assertRaises(ValueError) as caught:
            build_blind_dataset(
                first,
                parse_sheet(
                    first,
                    blind_sheet(first, {"01": fill(note="Trying again.")}),
                    reviewer="R1",
                ),
            )
        self.assertIn(
            "duplicate blind review for round 01 by R1", str(caught.exception)
        )

        entry = review(data, "01", "R2", label("expand", ["expand"], ["T1"]))
        with self.assertRaises(ValueError) as caught:
            build_blind_dataset(data, [entry, dict(entry)])
        self.assertIn(
            "duplicate blind review for round 01 by R2", str(caught.exception)
        )

    def test_build_rejects_recording_after_calibration_decisions(self):
        data = valid_dataset()
        data["calibrations"] = [
            {
                "round_id": "01",
                "decision": "confirm",
                "reviewer": "Researcher",
                "note": "",
            }
        ]
        self.assertEqual(data["review"]["status"], "ai_draft")
        self.assertEqual(validate_dataset(data), [])
        entries = parse_sheet(
            data,
            blind_sheet(
                data,
                {
                    "02": fill(
                        primary="deepen",
                        effects="deepen; maintain",
                        note="Blind label after adjudication began.",
                    )
                },
            ),
        )
        with self.assertRaises(ValueError) as caught:
            build_blind_dataset(data, entries)
        message = str(caught.exception)
        self.assertIn("calibration decisions", message)
        self.assertIn("before adjudication", message)

    def test_build_rejects_a_human_reviewed_record(self):
        data = valid_dataset()
        data["review"]["status"] = "human_reviewed"
        self.assertEqual(validate_dataset(data), [])
        entries = parse_sheet(data, blind_sheet(data, {"01": fill()}))
        with self.assertRaises(ValueError) as caught:
            build_blind_dataset(data, entries)
        message = str(caught.exception)
        self.assertIn("human_reviewed", message)
        self.assertIn("before adjudication", message)

    def test_build_rejects_invalid_entries_via_schema_validation(self):
        data = valid_dataset()
        bad_effect = review(
            data, "01", "Second rater", label("expand", ["invented"], ["T1"])
        )
        with self.assertRaises(ValueError) as caught:
            build_blind_dataset(data, [bad_effect])
        message = str(caught.exception)
        self.assertIn("blind review record is invalid", message)
        self.assertIn("contains an unknown effect", message)

        bad_thread = review(
            data, "01", "Second rater", label("expand", ["expand"], ["T9"])
        )
        with self.assertRaises(ValueError) as caught:
            build_blind_dataset(data, [bad_thread])
        self.assertIn("contains an unknown thread", str(caught.exception))

        stale = review(
            data, "01", "Second rater", label("expand", ["expand"], ["T1"])
        )
        stale["ai"] = {"primary_effect": "maintain", "effects": ["maintain"], "thread_ids": ["T1"]}
        with self.assertRaises(ValueError) as caught:
            build_blind_dataset(data, [stale])
        self.assertIn(
            "does not match the recorded AI draft label", str(caught.exception)
        )

    def test_build_with_no_entries_returns_a_valid_copy(self):
        data = valid_dataset()
        result = build_blind_dataset(data, [])
        self.assertIsNot(result, data)
        self.assertEqual(result["blind_reviews"], [])
        self.assertEqual(result["review"]["status"], "ai_draft")
        self.assertEqual(validate_dataset(result), [])

    def test_build_rejects_malformed_entries_cleanly(self):
        data = valid_dataset()
        malformed = {
            "round_id": ["01"],
            "reviewer": "R1",
            "ai": {},
            "human": {},
            "note": "",
        }
        with self.assertRaises(ValueError) as caught:
            build_blind_dataset(data, [malformed])
        self.assertIn("blind review record is invalid", str(caught.exception))


class BlindCliTests(unittest.TestCase):
    def test_blind_calibration_and_blind_review_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = sourced_dataset()
            audit = root / "audit.json"
            audit.write_text(json.dumps(data), encoding="utf-8")
            sheet = root / "blind.tsv"
            generated = run_cli(
                "calibration", str(audit), "--out", str(sheet), "--blind"
            )
            self.assertEqual(generated.returncode, 0, generated.stderr)
            self.assertIn("blind review rows", generated.stdout)
            self.assertIn("blind-review", generated.stdout)
            sheet_text = sheet.read_text(encoding="utf-8")
            self.assertEqual(sheet_text.splitlines()[0].split("\t"), BLIND_HEADER)
            for unexpected in (
                "First",
                "Second",
                "Opened a thread.",
                "Tested it.",
                "a.csv",
                "b.csv",
                "row 2",
                "row 3",
            ):
                self.assertNotIn(unexpected, sheet_text)

            rows = list(csv.DictReader(io.StringIO(sheet_text), delimiter="\t"))
            rows[0].update(
                human_primary_effect="expand",
                human_effects="expand",
                human_thread_ids="T1",
                human_note="Matches the draft: the round opened a thread.",
            )
            rows[1].update(
                human_primary_effect="maintain",
                human_effects="maintain",
                human_thread_ids="T1",
                human_note="Only the pipeline changed, so I do not label this deepen.",
            )
            sheet.write_text(render_blind_rows(rows), encoding="utf-8")

            output = root / "nested" / "reviewed.json"
            recorded = run_cli(
                "blind-review",
                str(audit),
                str(sheet),
                "--out",
                str(output),
                "--reviewer",
                "Second rater",
                "--reviewed-at",
                "2026-12-30",
            )
            self.assertEqual(recorded.returncode, 0, recorded.stderr)
            self.assertIn("Recorded 2 blind review(s)", recorded.stdout)
            self.assertIn("review status is ai_draft", recorded.stdout)
            self.assertIn("2/2 round(s) covered", recorded.stdout)
            self.assertIn("primary exact 50.0%", recorded.stdout)
            self.assertIn("effects exact 50.0%", recorded.stdout)
            self.assertIn("threads exact 100.0%", recorded.stdout)
            self.assertIn("mean effects Jaccard 0.75", recorded.stdout)
            self.assertIn("mean threads Jaccard 1.00", recorded.stdout)
            self.assertNotIn("human_reviewed", recorded.stdout)

            written = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(written["review"]["status"], "ai_draft")
            self.assertNotIn("calibrations", written)
            self.assertEqual(len(written["blind_reviews"]), 2)
            self.assertEqual(validate_dataset(written), [])
            by_round = {item["round_id"]: item for item in written["blind_reviews"]}
            agree = by_round["01"]
            disagree = by_round["02"]
            self.assertEqual(agree["human"], label("expand", ["expand"], ["T1"]))
            self.assertEqual(agree["ai"], label("expand", ["expand"], ["T1"]))
            self.assertEqual(disagree["human"], label("maintain", ["maintain"], ["T1"]))
            self.assertEqual(
                disagree["ai"], label("deepen", ["deepen", "maintain"], ["T1"])
            )
            self.assertEqual(
                disagree["note"],
                "Only the pipeline changed, so I do not label this deepen.",
            )
            self.assertEqual(disagree["reviewer"], "Second rater")
            self.assertEqual(disagree["reviewed_at"], "2026-12-30")
            self.assertEqual(written["rounds"][1]["primary_effect"], "deepen")
            self.assertEqual(written["rounds"][1]["effects"], ["deepen", "maintain"])
            self.assertEqual(
                json.loads(audit.read_text(encoding="utf-8"))["blind_reviews"], []
            )

    def test_blind_review_command_allows_partial_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = valid_dataset()
            audit = root / "audit.json"
            audit.write_text(json.dumps(data), encoding="utf-8")
            sheet = root / "blind.tsv"
            sheet.write_text(
                blind_sheet(data, {"01": fill(note="Labeled round 01 only.")}),
                encoding="utf-8",
            )
            output = root / "reviewed.json"
            result = run_cli(
                "blind-review",
                str(audit),
                str(sheet),
                "--out",
                str(output),
                "--reviewer",
                "R1",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Recorded 1 blind review(s)", result.stdout)
            self.assertIn("1/2 round(s) covered", result.stdout)
            self.assertIn("primary exact 100.0%", result.stdout)
            self.assertIn("effects exact 100.0%", result.stdout)
            self.assertIn("threads exact 100.0%", result.stdout)
            written = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(written["review"]["status"], "ai_draft")
            self.assertEqual(len(written["blind_reviews"]), 1)
            self.assertEqual(validate_dataset(written), [])

    def test_blind_review_command_adds_a_second_reviewer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = sourced_dataset()
            audit = root / "audit.json"
            audit.write_text(json.dumps(data), encoding="utf-8")
            sheet = root / "blind.tsv"
            sheet.write_text(
                blind_sheet(data, {"01": fill(note="R1 label.")}),
                encoding="utf-8",
            )
            first = root / "first.json"
            first_run = run_cli(
                "blind-review",
                str(audit),
                str(sheet),
                "--out",
                str(first),
                "--reviewer",
                "R1",
            )
            self.assertEqual(first_run.returncode, 0, first_run.stderr)

            second_sheet = root / "blind-r2.tsv"
            second_sheet.write_text(
                blind_sheet(data, {"01": fill(note="R2 label.")}),
                encoding="utf-8",
            )
            second = root / "second.json"
            second_run = run_cli(
                "blind-review",
                str(first),
                str(second_sheet),
                "--out",
                str(second),
                "--reviewer",
                "R2",
            )
            self.assertEqual(second_run.returncode, 0, second_run.stderr)
            self.assertIn("Recorded 1 blind review(s)", second_run.stdout)
            self.assertIn("2 review(s) from 2 reviewer(s)", second_run.stdout)
            self.assertIn("1/2 round(s) covered", second_run.stdout)
            written = json.loads(second.read_text(encoding="utf-8"))
            self.assertEqual(written["review"]["status"], "ai_draft")
            self.assertEqual(
                {
                    (item["round_id"], item["reviewer"])
                    for item in written["blind_reviews"]
                },
                {("01", "R1"), ("01", "R2")},
            )
            self.assertEqual(len(json.loads(first.read_text(encoding="utf-8"))["blind_reviews"]), 1)
            self.assertEqual(validate_dataset(written), [])

    def test_blind_review_refuses_overwrite_and_input_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = valid_dataset()
            audit = root / "audit.json"
            audit.write_text(json.dumps(data), encoding="utf-8")
            sheet = root / "blind.tsv"
            sheet.write_text(blind_sheet(data, ai_updates(data)), encoding="utf-8")
            output = root / "reviewed.json"
            command = [
                "blind-review",
                str(audit),
                str(sheet),
                "--out",
                str(output),
                "--reviewer",
                "Second rater",
            ]
            first = run_cli(*command)
            self.assertEqual(first.returncode, 0, first.stderr)
            before = output.read_text(encoding="utf-8")

            second = run_cli(*command)
            self.assertEqual(second.returncode, 1)
            self.assertIn(
                "Refusing to overwrite existing blind-reviewed audit", second.stderr
            )
            self.assertEqual(output.read_text(encoding="utf-8"), before)

            audit_before = audit.read_text(encoding="utf-8")
            sheet_before = sheet.read_text(encoding="utf-8")
            for target in (audit, sheet):
                with self.subTest(target=target.name):
                    refused = run_cli(
                        "blind-review",
                        str(audit),
                        str(sheet),
                        "--out",
                        str(target),
                        "--reviewer",
                        "Second rater",
                    )
                    self.assertEqual(refused.returncode, 1)
                    self.assertIn(
                        "Refusing to overwrite an input with the blind-reviewed audit",
                        refused.stderr,
                    )
            self.assertEqual(audit.read_text(encoding="utf-8"), audit_before)
            self.assertEqual(sheet.read_text(encoding="utf-8"), sheet_before)

    def test_blind_review_rejects_a_record_with_calibration_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = valid_dataset()
            data["calibrations"] = [
                {
                    "round_id": "01",
                    "decision": "confirm",
                    "reviewer": "Researcher",
                    "note": "",
                }
            ]
            self.assertEqual(data["review"]["status"], "ai_draft")
            self.assertEqual(validate_dataset(data), [])
            audit = root / "audit.json"
            audit.write_text(json.dumps(data), encoding="utf-8")
            sheet = root / "blind.tsv"
            sheet.write_text(
                blind_sheet(
                    data,
                    {
                        "02": fill(
                            primary="deepen",
                            effects="deepen; maintain",
                            note="Labeled after adjudication began.",
                        )
                    },
                ),
                encoding="utf-8",
            )
            output = root / "reviewed.json"
            result = run_cli(
                "blind-review",
                str(audit),
                str(sheet),
                "--out",
                str(output),
                "--reviewer",
                "Second rater",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("Could not record blind review", result.stderr)
            self.assertIn("calibration decisions", result.stderr)
            self.assertIn("before adjudication", result.stderr)
            self.assertFalse(output.exists())

    def test_blind_review_rejects_incomplete_sheet_without_writing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = valid_dataset()
            audit = root / "audit.json"
            audit.write_text(json.dumps(data), encoding="utf-8")
            sheet = root / "blind.tsv"
            sheet.write_text(
                blind_sheet(data, {"01": {"human_note": "A rationale without labels."}}),
                encoding="utf-8",
            )
            output = root / "reviewed.json"
            result = run_cli(
                "blind-review",
                str(audit),
                str(sheet),
                "--out",
                str(output),
                "--reviewer",
                "Second rater",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("incomplete blind review for round 01", result.stderr)
            self.assertIn("human_primary_effect", result.stderr)
            self.assertFalse(output.exists())

    def test_calibrate_rejects_a_blind_review_sheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = valid_dataset()
            audit = root / "audit.json"
            audit.write_text(json.dumps(data), encoding="utf-8")
            sheet = root / "blind.tsv"
            sheet.write_text(blind_sheet(data, {"01": fill()}), encoding="utf-8")
            output = root / "calibrated.json"
            result = run_cli(
                "calibrate",
                str(audit),
                str(sheet),
                "--out",
                str(output),
                "--reviewer",
                "Researcher",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("Could not calibrate audit record", result.stderr)
            self.assertIn("blind review sheet", result.stderr)
            self.assertIn("blind-review", result.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
