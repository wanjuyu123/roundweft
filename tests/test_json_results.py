"""Tests for deterministic JSON numeric-result parsing and comparison.

Every input is an in-memory JSON text: no project file is read, no code is
executed and no fixture is needed.  The tests pin path recognition, nested
flattening, JSON Pointer / locator semantics, every numeric lifecycle
transition, file-state handling, limits, determinism and JSON safety.
"""

import ast
import copy
import inspect
import json
import math
import unittest
from unittest import mock

import roundweft.json_results as json_results_module
from roundweft.json_results import (
    JSON_RESULTS_VERSION,
    MAX_JSON_RESULT_BYTES,
    MAX_JSON_RESULT_DEPTH,
    MAX_JSON_RESULT_EVENTS,
    MAX_JSON_RESULT_FIELDS,
    MAX_JSON_RESULT_SCAN_FIELDS,
    MAX_JSON_RESULT_UNRESOLVED,
    NUMERIC_TOLERANCE,
    compare_json_result_texts,
    is_json_result_path,
    parse_json_result_text,
)

DEFAULT_PATH = "results/main.json"
EVENT_KEYS = {
    "round_id",
    "previous_round_id",
    "type",
    "path",
    "row_key",
    "field",
    "pointer",
    "before",
    "after",
    "before_text",
    "after_text",
    "before_state",
    "after_state",
    "locator",
    "before_locator",
    "source",
    "category",
    "certainty",
    "basis",
    "note",
}


def compare(
    previous,
    current,
    *,
    path=DEFAULT_PATH,
    previous_round_id="01",
    current_round_id="02",
    **kwargs,
):
    """Call the comparison API with small deterministic defaults."""

    return compare_json_result_texts(
        previous,
        current,
        path=path,
        previous_round_id=previous_round_id,
        current_round_id=current_round_id,
        **kwargs,
    )


def parse_fields(text):
    """Parse text and index fields by JSON Pointer."""

    return {item["pointer"]: item for item in parse_json_result_text(text)["fields"]}


def events_by_field(result):
    return {item["field"]: item for item in result["events"]}


class JsonResultsTestCase(unittest.TestCase):
    maxDiff = None

    def assertJsonSafe(self, value):
        """Recursively assert the value only uses JSON-safe primitives."""

        if value is None or isinstance(value, (str, bool, int)):
            return
        if isinstance(value, float):
            self.assertTrue(math.isfinite(value), f"non-finite float: {value!r}")
            return
        if isinstance(value, list):
            for item in value:
                self.assertJsonSafe(item)
            return
        if isinstance(value, dict):
            for key, item in value.items():
                self.assertIsInstance(key, str)
                self.assertJsonSafe(item)
            return
        self.fail(f"value is not JSON-safe: {type(value).__name__}")

    def assertEventShape(self, event):
        """Assert one event carries every contract field with valid values."""

        self.assertEqual(set(event), EVENT_KEYS)
        self.assertEqual(event["locator"], f"pointer={event['pointer']}")
        self.assertEqual(event["before_locator"], event["locator"])
        self.assertEqual(event["source"], "json_result")
        self.assertEqual(event["category"], "result")
        self.assertEqual(event["row_key"], "")
        self.assertIn(event["certainty"], {"observed", "indeterminate"})
        self.assertIsInstance(event["basis"], list)
        self.assertTrue(event["basis"])
        self.assertIsInstance(event["note"], str)
        self.assertTrue(event["note"])
        self.assertJsonSafe(event)


# ---------------------------------------------------------------------------
# Constants and path recognition


class ConstantsAndPathTests(JsonResultsTestCase):
    def test_constants_match_the_contract(self):
        self.assertEqual(JSON_RESULTS_VERSION, "0.1")
        self.assertEqual(MAX_JSON_RESULT_BYTES, 5 * 1024 * 1024)
        self.assertEqual(MAX_JSON_RESULT_FIELDS, 2000)
        self.assertEqual(MAX_JSON_RESULT_EVENTS, 240)
        self.assertEqual(NUMERIC_TOLERANCE, 1e-9)
        self.assertGreaterEqual(MAX_JSON_RESULT_DEPTH, 10)
        self.assertGreaterEqual(MAX_JSON_RESULT_UNRESOLVED, 1)
        self.assertGreaterEqual(MAX_JSON_RESULT_SCAN_FIELDS, MAX_JSON_RESULT_FIELDS)

    def test_result_directories_and_filenames_are_recognized(self):
        positives = [
            "results/main.json",
            "result/metrics.json",
            "metrics/accuracy.json",
            "scores/final.json",
            "evaluation/run_1.json",
            "robustness/check.json",
            "benchmark/run.json",
            "summary/overview.json",
            "outputs/run.json",
            "project/results/round-01/metrics.json",
            "results/nested/deep/out.json",
            "project/../results/main.json",
            "research/results.json",
            "results/robustness.json",
            "results/run_1.json",
            "results/README.json",
            "results/questionnaire_results.json",
            "analysis/evaluation.json",
            "report/summary.json",
            "notes/benchmark_scores.json",
            "src/performance.json",
            "analysis/estimates.json",
            "src/coefficients.json",
            "src/stats.json",
            "src/accuracy.json",
        ]
        for path in positives:
            with self.subTest(path=path):
                self.assertTrue(is_json_result_path(path))

    def test_case_and_separator_variants_are_recognized(self):
        for path in (
            "RESULTS/Main.JSON",
            "Metrics\\Accuracy.Json",
            "evaluation\\metrics\\Final.JSON",
            "results\\nested\\deep.JSON",
            "./results/main.json",
            "/abs/project/results/main.json",
        ):
            with self.subTest(path=path):
                self.assertTrue(is_json_result_path(path))

    def test_non_result_paths_are_rejected(self):
        negatives = [
            "data/raw.json",
            "src/model.json",
            "notes/notes.json",
            "report/table.json",
            "README.json",
            "analysis/cohort.json",
            "tests/fixtures/setup.json",
            "results/../data/raw.json",
            "results/main.csv",
            "results/main.tsv",
            "results/main.jsonl",
            "results/main.json.tmp",
            "results/main.txt",
            "results/main",
            "results",
            "metrics",
            "",
            "   ",
            None,
            42,
            b"results/main.json",
            ["results/main.json"],
        ]
        for path in negatives:
            with self.subTest(path=path):
                self.assertFalse(is_json_result_path(path))

    def test_excluded_artifacts_win_over_result_hints(self):
        negatives = [
            "report/claims.json",
            "notes/questions.json",
            "results/claims.json",
            "results/questions_round2.json",
            "results/claim_records.json",
            "results/package.json",
            "results/package-lock.json",
            "package.json",
            "package/results.json",
            "packages/metrics.json",
            "config/results.json",
            "configs/metrics.json",
            "results/config.json",
            "results/run_config.json",
            "results/metrics_config.json",
            "metrics/run_config.json",
            "protocol/results.json",
            "protocols/metrics.json",
            "protocol/metrics.json",
            "results/protocol_params.json",
            "results/protocols.json",
            "results/manifest.json",
            "results/run_manifest.json",
            "results/metadata.json",
            "results/schema.json",
            "results/settings.json",
            "requirements/results.json",
            "evaluation/run_config.json",
            "RESULTS/Config.JSON",
            "Protocol/results.JSON",
        ]
        for path in negatives:
            with self.subTest(path=path):
                self.assertFalse(is_json_result_path(path))


# ---------------------------------------------------------------------------
# Parsing and flattening


class ParseTests(JsonResultsTestCase):
    def test_nested_objects_and_arrays_flatten_with_fields_and_pointers(self):
        text = json.dumps(
            {
                "experiment": {
                    "metrics": {"accuracy": 0.91, "loss": 0.12},
                    "seeds": [1, 2.5, {"weight": 3}],
                },
                "ci": [[0.1, 0.2], [0.3, 0.4]],
                "label": "run-a",
                "flag": True,
                "empty": None,
                "tag": "NA",
            }
        )
        parsed = parse_json_result_text(text)
        self.assertTrue(parsed["ok"])
        self.assertIsNone(parsed["error"])
        self.assertFalse(parsed["truncated"])
        self.assertEqual(parsed["field_count"], 13)
        self.assertEqual(parsed["numeric_field_count"], 9)
        self.assertEqual(len(parsed["fields"]), 13)
        self.assertJsonSafe(parsed)

        expected_fields = [
            "ci[0][0]",
            "ci[0][1]",
            "ci[1][0]",
            "ci[1][1]",
            "empty",
            "experiment.metrics.accuracy",
            "experiment.metrics.loss",
            "experiment.seeds[0]",
            "experiment.seeds[1]",
            "experiment.seeds[2].weight",
            "flag",
            "label",
            "tag",
        ]
        self.assertEqual([item["field"] for item in parsed["fields"]], expected_fields)

        fields = parse_fields(text)
        self.assertEqual(
            sorted(fields),
            [
                "/ci/0/0",
                "/ci/0/1",
                "/ci/1/0",
                "/ci/1/1",
                "/empty",
                "/experiment/metrics/accuracy",
                "/experiment/metrics/loss",
                "/experiment/seeds/0",
                "/experiment/seeds/1",
                "/experiment/seeds/2/weight",
                "/flag",
                "/label",
                "/tag",
            ],
        )
        accuracy = fields["/experiment/metrics/accuracy"]
        self.assertEqual(accuracy["field"], "experiment.metrics.accuracy")
        self.assertEqual(accuracy["state"], "numeric")
        self.assertEqual(accuracy["value"], 0.91)
        self.assertEqual(accuracy["value_text"], "0.91")
        self.assertEqual(fields["/experiment/seeds/0"]["field"], "experiment.seeds[0]")
        self.assertEqual(fields["/experiment/seeds/0"]["state"], "numeric")
        self.assertIsInstance(fields["/experiment/seeds/0"]["value"], int)
        self.assertEqual(fields["/experiment/seeds/0"]["value_text"], "1")
        self.assertEqual(
            fields["/experiment/seeds/2/weight"]["field"], "experiment.seeds[2].weight"
        )
        self.assertEqual(fields["/experiment/seeds/2/weight"]["value"], 3)
        self.assertEqual(fields["/ci/1/0"]["field"], "ci[1][0]")
        self.assertEqual(fields["/ci/1/0"]["value"], 0.3)
        self.assertEqual(fields["/label"]["state"], "non_numeric")
        self.assertEqual(fields["/label"]["value"], "run-a")
        self.assertEqual(fields["/label"]["value_text"], "run-a")
        self.assertEqual(fields["/flag"]["state"], "non_numeric")
        self.assertIs(fields["/flag"]["value"], True)
        self.assertEqual(fields["/flag"]["value_text"], "true")
        self.assertEqual(fields["/empty"]["state"], "empty")
        self.assertIsNone(fields["/empty"]["value"])
        self.assertEqual(fields["/empty"]["value_text"], "null")
        self.assertEqual(fields["/tag"]["state"], "missing")
        self.assertIsNone(fields["/tag"]["value"])
        self.assertEqual(fields["/tag"]["value_text"], "NA")
        json.dumps(parsed, ensure_ascii=False, allow_nan=False)

    def test_flat_numeric_types_and_canonical_value_text(self):
        text = (
            '{"int": 3, "negative": -7, "float": 2.5, "zero": 0.0, '
            '"sci": 1e-05, "big": 100000000000000000000, "exp": 1e3}'
        )
        parsed = parse_json_result_text(text)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["field_count"], 7)
        self.assertEqual(parsed["numeric_field_count"], 7)
        fields = parse_fields(text)
        for pointer in fields:
            self.assertEqual(fields[pointer]["state"], "numeric")
        self.assertIsInstance(fields["/int"]["value"], int)
        self.assertEqual(fields["/int"]["value"], 3)
        self.assertEqual(fields["/int"]["value_text"], "3")
        self.assertEqual(fields["/negative"]["value"], -7)
        self.assertEqual(fields["/negative"]["value_text"], "-7")
        self.assertIsInstance(fields["/float"]["value"], float)
        self.assertEqual(fields["/float"]["value"], 2.5)
        self.assertEqual(fields["/float"]["value_text"], "2.5")
        self.assertIsInstance(fields["/zero"]["value"], float)
        self.assertEqual(fields["/zero"]["value_text"], "0.0")
        self.assertEqual(fields["/sci"]["value"], 1e-05)
        self.assertEqual(fields["/sci"]["value_text"], "1e-05")
        self.assertIsInstance(fields["/big"]["value"], int)
        self.assertEqual(fields["/big"]["value"], 10**20)
        self.assertEqual(fields["/big"]["value_text"], "100000000000000000000")
        self.assertIsInstance(fields["/exp"]["value"], float)
        self.assertEqual(fields["/exp"]["value"], 1000.0)
        self.assertEqual(fields["/exp"]["value_text"], "1000.0")
        self.assertNotIsInstance(fields["/int"]["value"], bool)

    def test_empty_and_missing_markers_are_classified(self):
        markers = {
            "null_value": None,
            "empty": "",
            "spaces": "   ",
            "dot": ".",
            "na": "NA",
            "na_slash": "n/a",
            "na_dots": "N.A.",
            "nan": "NaN",
            "nan_lower": "nan",
            "null_text": "null",
            "none": "None",
            "missing": "missing",
            "dash": "-",
            "emdash": "—",
            "question": "?",
            "not_avail": "not available",
            "not_app": "not applicable",
        }
        parsed = parse_json_result_text(json.dumps(markers))
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["numeric_field_count"], 0)
        self.assertEqual(parsed["field_count"], len(markers))
        fields = {item["field"]: item for item in parsed["fields"]}
        empty_keys = {"null_value", "empty", "spaces"}
        for key, raw in markers.items():
            with self.subTest(key=key):
                expected_state = "empty" if key in empty_keys else "missing"
                self.assertEqual(fields[key]["state"], expected_state)
                self.assertIsNone(fields[key]["value"])
                expected_text = "null" if raw is None else raw
                self.assertEqual(fields[key]["value_text"], expected_text)

    def test_missing_tokens_cover_string_variants_case_insensitively(self):
        parsed = parse_json_result_text(
            json.dumps(
                {
                    "NA": "NA",
                    "na": "na",
                    "N_A_DOTS": "n.a.",
                    "NAN": "NaN",
                    "NULL": "NULL",
                    "Node": "None",
                    "MISSING": "Missing",
                    "DASH": "-",
                    "EMDASH": "—",
                }
            )
        )
        fields = {item["field"]: item for item in parsed["fields"]}
        for pointer in fields:
            self.assertEqual(fields[pointer]["state"], "missing")
        self.assertEqual(parsed["numeric_field_count"], 0)

    def test_numeric_and_infinity_strings_are_not_numbers(self):
        parsed = parse_json_result_text(
            json.dumps(
                {
                    "textnum": "0.5",
                    "scinum": "1e3",
                    "leading": " 12 ",
                    "inftext": "Infinity",
                    "minus_text": "-1.5",
                }
            )
        )
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["numeric_field_count"], 0)
        fields = {item["field"]: item for item in parsed["fields"]}
        for key in ("textnum", "scinum", "leading", "inftext", "minus_text"):
            with self.subTest(key=key):
                self.assertEqual(fields[key]["state"], "non_numeric")
                self.assertEqual(fields[key]["value"], fields[key]["value_text"])
        self.assertEqual(fields["textnum"]["value"], "0.5")
        self.assertEqual(fields["inftext"]["value"], "Infinity")

    def test_booleans_are_non_numeric(self):
        parsed = parse_json_result_text('{"yes": true, "no": false, "one": 1}')
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["field_count"], 3)
        self.assertEqual(parsed["numeric_field_count"], 1)
        fields = parse_fields('{"yes": true, "no": false, "one": 1}')
        self.assertEqual(fields["/yes"]["state"], "non_numeric")
        self.assertIs(fields["/yes"]["value"], True)
        self.assertEqual(fields["/yes"]["value_text"], "true")
        self.assertEqual(fields["/no"]["state"], "non_numeric")
        self.assertIs(fields["/no"]["value"], False)
        self.assertEqual(fields["/no"]["value_text"], "false")
        self.assertEqual(fields["/one"]["state"], "numeric")
        self.assertEqual(fields["/one"]["value"], 1)

    def test_root_array_flattens_with_root_indices(self):
        text = '[0.5, {"value": 2, "name": "x"}, [3, 4], null]'
        parsed = parse_json_result_text(text)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["field_count"], 6)
        self.assertEqual(parsed["numeric_field_count"], 4)
        self.assertEqual(
            [item["field"] for item in parsed["fields"]],
            ["[0]", "[1].name", "[1].value", "[2][0]", "[2][1]", "[3]"],
        )
        fields = parse_fields(text)
        self.assertEqual(sorted(fields), ["/0", "/1/name", "/1/value", "/2/0", "/2/1", "/3"])
        self.assertEqual(fields["/0"]["value"], 0.5)
        self.assertEqual(fields["/1/name"]["state"], "non_numeric")
        self.assertEqual(fields["/1/value"]["value"], 2)
        self.assertEqual(fields["/2/0"]["value"], 3)
        self.assertEqual(fields["/2/1"]["value"], 4)
        self.assertEqual(fields["/3"]["state"], "empty")
        self.assertEqual(fields["/3"]["value_text"], "null")

    def test_empty_objects_and_arrays_have_no_fields(self):
        for text in ("{}", "[]", '{"a": {}, "b": [], "d": {"e": []}}'):
            with self.subTest(text=text):
                parsed = parse_json_result_text(text)
                self.assertTrue(parsed["ok"])
                self.assertEqual(parsed["fields"], [])
                self.assertEqual(parsed["field_count"], 0)
                self.assertEqual(parsed["numeric_field_count"], 0)
                self.assertFalse(parsed["truncated"])
        parsed = parse_json_result_text('{"a": {}, "b": [], "c": 1, "d": {"e": []}}')
        self.assertEqual([item["field"] for item in parsed["fields"]], ["c"])
        self.assertEqual(parsed["fields"][0]["pointer"], "/c")

    def test_pointer_escaping_and_ambiguous_dotted_labels(self):
        text = '{"a": {"b": 3}, "a.b": 2, "a/b": {"c~d": 1}, "x": {"y": 4}}'
        parsed = parse_json_result_text(text)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["field_count"], 4)
        self.assertEqual(
            [(item["field"], item["pointer"]) for item in parsed["fields"]],
            [
                ("a.b", "/a.b"),
                ("a.b", "/a/b"),
                ("a/b.c~d", "/a~1b/c~0d"),
                ("x.y", "/x/y"),
            ],
        )
        fields = parse_fields(text)
        self.assertEqual(fields["/a.b"]["value"], 2)
        self.assertEqual(fields["/a/b"]["value"], 3)
        self.assertEqual(fields["/a~1b/c~0d"]["value"], 1)
        self.assertEqual(fields["/a~1b/c~0d"]["field"], "a/b.c~d")
        self.assertEqual(fields["/x/y"]["value"], 4)

    def test_empty_key_at_root_uses_empty_label_and_root_pointer(self):
        parsed = parse_json_result_text('{"": 4}')
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["field_count"], 1)
        field = parsed["fields"][0]
        self.assertEqual(field["field"], "")
        self.assertEqual(field["pointer"], "/")
        self.assertEqual(field["state"], "numeric")
        self.assertEqual(field["value"], 4)

    def test_leading_bom_and_surrounding_whitespace_are_accepted(self):
        parsed = parse_json_result_text('\ufeff  {"a": 1}\n')
        self.assertTrue(parsed["ok"])
        self.assertEqual([item["field"] for item in parsed["fields"]], ["a"])
        self.assertEqual(parsed["fields"][0]["value"], 1)
        for text in ("\ufeff", "\ufeff   "):
            with self.subTest(text=repr(text)):
                failed = parse_json_result_text(text)
                self.assertFalse(failed["ok"])
                self.assertEqual(failed["error"]["kind"], "empty")

    def test_invalid_json_returns_deterministic_clean_failure(self):
        bad_texts = [
            '{"a": 1,',
            '{"a": }',
            "not json",
            '{"a": 1} trailing',
            "[1, 2",
            '{"a": 1,, "b": 2}',
        ]
        for text in bad_texts:
            with self.subTest(text=text):
                first = parse_json_result_text(text)
                second = parse_json_result_text(text)
                self.assertEqual(first, second)
                self.assertFalse(first["ok"])
                self.assertEqual(first["error"]["kind"], "invalid_json")
                self.assertTrue(first["error"]["message"].startswith("invalid JSON:"))
                self.assertLessEqual(len(first["error"]["message"]), 320)
                self.assertEqual(first["fields"], [])
                self.assertEqual(first["field_count"], 0)
                self.assertEqual(first["numeric_field_count"], 0)
                self.assertFalse(first["truncated"])

    def test_empty_and_non_string_inputs_are_rejected(self):
        for text in ("", "   ", "\n\t ", "\ufeff"):
            with self.subTest(text=repr(text)):
                parsed = parse_json_result_text(text)
                self.assertFalse(parsed["ok"])
                self.assertEqual(parsed["error"]["kind"], "empty")
                self.assertEqual(parsed["fields"], [])
        for value in (None, 123, 1.5, b'{"a": 1}', ["{}"], {"a": 1}):
            with self.subTest(value=type(value).__name__):
                parsed = parse_json_result_text(value)
                self.assertFalse(parsed["ok"])
                self.assertEqual(parsed["error"]["kind"], "invalid_input")
                self.assertIn(type(value).__name__, parsed["error"]["message"])
                self.assertEqual(parsed["fields"], [])
                self.assertEqual(parsed["field_count"], 0)
                self.assertEqual(parsed["numeric_field_count"], 0)
                self.assertFalse(parsed["truncated"])

    def test_scalar_roots_are_rejected_as_unsupported(self):
        for text, type_name in (
            ("42", "number"),
            ("1.5", "number"),
            ('"text"', "string"),
            ("true", "boolean"),
            ("null", "null"),
        ):
            with self.subTest(text=text):
                parsed = parse_json_result_text(text)
                self.assertFalse(parsed["ok"])
                self.assertEqual(parsed["error"]["kind"], "unsupported_root")
                self.assertIn(type_name, parsed["error"]["message"])
                self.assertEqual(parsed["fields"], [])

    def test_non_finite_numbers_are_rejected_with_pointer(self):
        cases = {
            '{"a": NaN}': "/a",
            '{"a": Infinity}': "/a",
            '{"a": -Infinity}': "/a",
            '{"a": 1e999}': "/a",
            '{"a": {"deep": [1, -1e999]}}': "/a/deep/1",
            '{"first": 1, "bad": {"x": NaN}}': "/bad/x",
        }
        for text, pointer in cases.items():
            with self.subTest(text=text):
                parsed = parse_json_result_text(text)
                self.assertFalse(parsed["ok"])
                self.assertEqual(parsed["error"]["kind"], "non_finite_number")
                self.assertIn(pointer, parsed["error"]["message"])
                self.assertEqual(parsed["fields"], [])
                self.assertEqual(parsed["field_count"], 0)
                self.assertEqual(parsed["numeric_field_count"], 0)
                self.assertFalse(parsed["truncated"])

    def test_quoted_nan_is_missing_while_quoted_infinity_is_text(self):
        parsed = parse_json_result_text('{"a": "NaN", "b": "Infinity"}')
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["numeric_field_count"], 0)
        fields = parse_fields('{"a": "NaN", "b": "Infinity"}')
        self.assertEqual(fields["/a"]["state"], "missing")
        self.assertIsNone(fields["/a"]["value"])
        self.assertEqual(fields["/b"]["state"], "non_numeric")
        self.assertEqual(fields["/b"]["value"], "Infinity")

    def test_field_limit_truncates_sorted_fields(self):
        count = MAX_JSON_RESULT_FIELDS + 5
        data = {
            f"k{index:04d}": ("text" if index < 5 else index)
            for index in range(count)
        }
        parsed = parse_json_result_text(json.dumps(data))
        self.assertTrue(parsed["ok"])
        self.assertTrue(parsed["truncated"])
        self.assertEqual(parsed["field_count"], MAX_JSON_RESULT_FIELDS)
        self.assertEqual(len(parsed["fields"]), MAX_JSON_RESULT_FIELDS)
        self.assertEqual(parsed["numeric_field_count"], MAX_JSON_RESULT_FIELDS - 5)
        self.assertEqual(parsed["fields"][0]["field"], "k0000")
        self.assertEqual(parsed["fields"][0]["state"], "non_numeric")
        self.assertEqual(parsed["fields"][-1]["field"], "k1999")
        self.assertEqual(
            [item["field"] for item in parsed["fields"]],
            sorted(item["field"] for item in parsed["fields"]),
        )
        self.assertEqual(parsed["fields"][5]["state"], "numeric")

        exact = {f"e{index:04d}": index for index in range(MAX_JSON_RESULT_FIELDS)}
        exact_parsed = parse_json_result_text(json.dumps(exact))
        self.assertTrue(exact_parsed["ok"])
        self.assertFalse(exact_parsed["truncated"])
        self.assertEqual(exact_parsed["field_count"], MAX_JSON_RESULT_FIELDS)
        self.assertEqual(exact_parsed["numeric_field_count"], MAX_JSON_RESULT_FIELDS)

    def test_scan_limit_bounds_flattening_before_sorting(self):
        text = json.dumps([0] * (MAX_JSON_RESULT_SCAN_FIELDS + 5))
        parsed = parse_json_result_text(text)
        self.assertTrue(parsed["ok"])
        self.assertTrue(parsed["truncated"])
        self.assertEqual(parsed["field_count"], MAX_JSON_RESULT_FIELDS)
        self.assertEqual(len(parsed["fields"]), MAX_JSON_RESULT_FIELDS)
        self.assertEqual(parsed["numeric_field_count"], MAX_JSON_RESULT_FIELDS)
        self.assertEqual(parsed["fields"][0]["field"], "[0]")
        self.assertEqual(
            [item["field"] for item in parsed["fields"]],
            sorted(item["field"] for item in parsed["fields"]),
        )

    def test_depth_limit_boundary(self):
        allowed = "[" * MAX_JSON_RESULT_DEPTH + "0" + "]" * MAX_JSON_RESULT_DEPTH
        parsed = parse_json_result_text(allowed)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["field_count"], 1)
        self.assertEqual(parsed["fields"][0]["state"], "numeric")
        self.assertEqual(parsed["fields"][0]["value"], 0)
        self.assertEqual(parsed["fields"][0]["pointer"], "/0" * MAX_JSON_RESULT_DEPTH)

        too_deep = (
            "[" * (MAX_JSON_RESULT_DEPTH + 1)
            + "0"
            + "]" * (MAX_JSON_RESULT_DEPTH + 1)
        )
        failed = parse_json_result_text(too_deep)
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["error"]["kind"], "too_deep")
        self.assertIn("depth", failed["error"]["message"])
        self.assertEqual(failed["fields"], [])

    def test_parse_is_deterministic_across_key_order(self):
        first = parse_json_result_text('{"b": 2, "a": {"y": 1, "x": 0}}')
        second = parse_json_result_text('{"a": {"x": 0, "y": 1}, "b": 2}')
        self.assertTrue(first["ok"])
        self.assertEqual(first, second)
        self.assertEqual(
            [(item["field"], item["pointer"]) for item in first["fields"]],
            [("a.x", "/a/x"), ("a.y", "/a/y"), ("b", "/b")],
        )

    def test_module_is_stdlib_only_and_opens_no_files(self):
        tree = ast.parse(inspect.getsource(json_results_module))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertLessEqual(imported, {"__future__", "json", "math", "re", "typing"})

        with mock.patch("builtins.open", side_effect=AssertionError("must not open files")):
            parsed = parse_json_result_text('{"a": 1}')
            result = compare('{"a": 1}', '{"a": 2}')
        self.assertTrue(parsed["ok"])
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["events"]), 1)


# ---------------------------------------------------------------------------
# Comparison: numeric lifecycle rules


class CompareTransitionTests(JsonResultsTestCase):
    def test_flat_numeric_modified_event_shape(self):
        previous = '{"accuracy": 0.8, "n": 100, "label": "v1"}'
        current = '{"accuracy": 0.85, "n": 100, "label": "v1"}'
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["version"], "0.1")
        self.assertEqual(result["file_state"], "both")
        self.assertEqual(result["fields_before"], 3)
        self.assertEqual(result["fields_after"], 3)
        self.assertEqual(result["events_omitted"], 0)
        self.assertEqual(result["unresolved_omitted"], 0)
        self.assertFalse(result["truncated"])
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(result["notes"], [])
        self.assertEqual(len(result["events"]), 1)
        event = result["events"][0]
        self.assertEventShape(event)
        self.assertEqual(event["round_id"], "02")
        self.assertEqual(event["previous_round_id"], "01")
        self.assertEqual(event["type"], "numeric_modified")
        self.assertEqual(event["path"], DEFAULT_PATH)
        self.assertEqual(event["field"], "accuracy")
        self.assertEqual(event["pointer"], "/accuracy")
        self.assertEqual(event["before"], 0.8)
        self.assertEqual(event["after"], 0.85)
        self.assertEqual(event["before_text"], "0.8")
        self.assertEqual(event["after_text"], "0.85")
        self.assertEqual(event["before_state"], "numeric")
        self.assertEqual(event["after_state"], "numeric")
        self.assertEqual(event["locator"], "pointer=/accuracy")
        self.assertEqual(event["before_locator"], "pointer=/accuracy")
        self.assertEqual(event["source"], "json_result")
        self.assertEqual(event["category"], "result")
        self.assertEqual(event["certainty"], "observed")
        self.assertEqual(event["basis"], ["same_path_pointer", "numeric_value_changed"])
        self.assertIn("容差", event["note"])
        self.assertJsonSafe(result)
        json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_nested_and_array_modified_events_are_sorted(self):
        previous = json.dumps(
            {
                "model": {"metrics": {"acc": 0.9, "loss": 0.1}},
                "seeds": [1, 2, {"w": 5}],
            }
        )
        current = json.dumps(
            {
                "model": {"metrics": {"acc": 0.95, "loss": 0.1}},
                "seeds": [1, 4, {"w": 5}],
            }
        )
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 5)
        self.assertEqual(result["fields_after"], 5)
        self.assertEqual(
            [(event["field"], event["pointer"]) for event in result["events"]],
            [("model.metrics.acc", "/model/metrics/acc"), ("seeds[1]", "/seeds/1")],
        )
        acc, seed = result["events"]
        self.assertEventShape(acc)
        self.assertEventShape(seed)
        self.assertEqual(acc["type"], "numeric_modified")
        self.assertEqual(acc["before"], 0.9)
        self.assertEqual(acc["after"], 0.95)
        self.assertEqual(seed["type"], "numeric_modified")
        self.assertEqual(seed["before"], 2)
        self.assertEqual(seed["after"], 4)
        self.assertEqual(seed["locator"], "pointer=/seeds/1")

    def test_tolerance_boundary_and_int_float_equality(self):
        cases = [
            ('{"x": 1.0}', '{"x": 1.0000000005}', False),  # ~5e-10 apart
            ('{"x": 0.0}', '{"x": 2e-9}', True),
            ('{"x": 1}', '{"x": 1.0}', False),
            ('{"x": 0.0}', '{"x": -0.0}', False),
            ('{"x": 1e-9}', '{"x": 0.0}', False),  # exactly the tolerance
            ('{"x": 1}', '{"x": 2}', True),
            ('{"x": 1.5}', '{"x": 1}', True),
            ('{"x": 10}', '{"x": 10.000000002}', True),  # ~2e-9 apart
        ]
        for previous, current, differs in cases:
            with self.subTest(previous=previous, current=current):
                result = compare(previous, current)
                self.assertTrue(result["ok"])
                if differs:
                    self.assertEqual(len(result["events"]), 1)
                    event = result["events"][0]
                    self.assertEqual(event["type"], "numeric_modified")
                    self.assertEqual(event["before_state"], "numeric")
                    self.assertEqual(event["after_state"], "numeric")
                else:
                    self.assertEqual(result["events"], [])
                    self.assertEqual(result["notes"], [])

    def test_large_integers_are_compared_exactly(self):
        before = 10**30
        previous = '{"n": ' + str(before) + "}"
        current = '{"n": ' + str(before + 1) + "}"
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["events"]), 1)
        event = result["events"][0]
        self.assertEventShape(event)
        self.assertEqual(event["type"], "numeric_modified")
        self.assertIsInstance(event["before"], int)
        self.assertIsInstance(event["after"], int)
        self.assertEqual(event["before"], before)
        self.assertEqual(event["after"], before + 1)
        self.assertEqual(event["before_text"], str(before))
        self.assertEqual(event["after_text"], str(before + 1))
        self.assertJsonSafe(result)
        json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_empty_or_missing_to_numeric_is_numeric_from_empty(self):
        previous = {
            "a": None,
            "b": "",
            "c": "   ",
            "d": ".",
            "e": "NA",
            "f": "NaN",
            "g": "null",
            "h": "None",
            "i": "missing",
            "j": "N/A",
            "k": "-",
            "l": "—",
        }
        current = {key: index + 1 for index, key in enumerate(previous)}
        result = compare(json.dumps(previous), json.dumps(current))
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 12)
        self.assertEqual(result["fields_after"], 12)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["events"]), 12)
        events = events_by_field(result)
        self.assertEqual(list(events), sorted(events))
        expected_empty_text = {"a": "null", "b": "", "c": "   "}
        expected_missing_text = {
            "d": ".",
            "e": "NA",
            "f": "NaN",
            "g": "null",
            "h": "None",
            "i": "missing",
            "j": "N/A",
            "k": "-",
            "l": "—",
        }
        for index, (field, event) in enumerate(events.items()):
            with self.subTest(field=field):
                self.assertEventShape(event)
                self.assertEqual(event["type"], "numeric_from_empty")
                self.assertEqual(event["pointer"], f"/{field}")
                self.assertEqual(event["after"], index + 1)
                self.assertEqual(event["after_text"], str(index + 1))
                self.assertEqual(event["after_state"], "numeric")
                self.assertIsNone(event["before"])
                self.assertEqual(event["certainty"], "observed")
                if field in expected_empty_text:
                    self.assertEqual(event["before_state"], "empty")
                    self.assertEqual(event["before_text"], expected_empty_text[field])
                    self.assertEqual(
                        event["basis"], ["same_path_pointer", "empty_to_numeric"]
                    )
                    self.assertIn("空值", event["note"])
                else:
                    self.assertEqual(event["before_state"], "missing")
                    self.assertEqual(event["before_text"], expected_missing_text[field])
                    self.assertEqual(
                        event["basis"], ["same_path_pointer", "missing_to_numeric"]
                    )
                    self.assertIn("缺失标记", event["note"])

    def test_numeric_to_empty_or_missing_is_numeric_removed(self):
        previous = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5, "f": 6}
        current = {"a": None, "b": "", "c": "   ", "d": "NA", "e": "NaN", "f": "."}
        result = compare(json.dumps(previous), json.dumps(current))
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 6)
        self.assertEqual(result["fields_after"], 6)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["events"]), 6)
        events = events_by_field(result)
        expected_after = {
            "a": ("empty", "null"),
            "b": ("empty", ""),
            "c": ("empty", "   "),
            "d": ("missing", "NA"),
            "e": ("missing", "NaN"),
            "f": ("missing", "."),
        }
        for field, event in events.items():
            with self.subTest(field=field):
                self.assertEventShape(event)
                self.assertEqual(event["type"], "numeric_removed")
                self.assertEqual(event["pointer"], f"/{field}")
                self.assertEqual(event["before"], previous[field])
                self.assertEqual(event["before_text"], str(previous[field]))
                self.assertIsNone(event["after"])
                self.assertEqual(event["before_state"], "numeric")
                after_state, after_text = expected_after[field]
                self.assertEqual(event["after_state"], after_state)
                self.assertEqual(event["after_text"], after_text)
                self.assertEqual(event["certainty"], "observed")
                self.assertIn("键仍存在", event["note"])
                if after_state == "empty":
                    self.assertEqual(
                        event["basis"], ["same_path_pointer", "numeric_to_empty"]
                    )
                    self.assertIn("空值", event["note"])
                else:
                    self.assertEqual(
                        event["basis"], ["same_path_pointer", "numeric_to_missing"]
                    )
                    self.assertIn("缺失标记", event["note"])

    def test_numeric_to_absent_key_is_numeric_removed_with_absent_state(self):
        previous = json.dumps({"kept": 1, "gone": 2, "nested": {"x": 3}})
        current = json.dumps({"kept": 1, "nested": {}})
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 3)
        self.assertEqual(result["fields_after"], 1)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(
            [(event["field"], event["pointer"], event["type"]) for event in result["events"]],
            [
                ("gone", "/gone", "numeric_removed"),
                ("nested.x", "/nested/x", "numeric_removed"),
            ],
        )
        for event in result["events"]:
            with self.subTest(field=event["field"]):
                self.assertEventShape(event)
                self.assertEqual(event["before_state"], "numeric")
                self.assertEqual(event["after_state"], "absent")
                self.assertIsNone(event["after"])
                self.assertEqual(event["after_text"], "")
                self.assertEqual(event["before_text"], str(event["before"]))
                self.assertEqual(
                    event["basis"], ["field_present_only_before", "numeric_to_absent"]
                )
                self.assertEqual(event["certainty"], "observed")
                self.assertIn("不存在", event["note"])
                self.assertIn("键缺失", event["note"])
                self.assertNotIn("键仍存在", event["note"])
                self.assertEqual(event["locator"], f"pointer={event['pointer']}")
        gone = result["events"][0]
        self.assertEqual(gone["before"], 2)
        self.assertEqual(gone["locator"], "pointer=/gone")
        nested_x = result["events"][1]
        self.assertEqual(nested_x["before"], 3)
        self.assertEqual(nested_x["locator"], "pointer=/nested/x")
        empty_note = events_by_field(compare('{"a": 1}', '{"a": null}'))["a"]["note"]
        self.assertNotEqual(gone["note"], empty_note)

    def test_absent_key_to_numeric_is_numeric_added(self):
        previous = '{"kept": 1}'
        current = '{"kept": 1, "new": 2, "nested": {"value": 3.5}}'
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 1)
        self.assertEqual(result["fields_after"], 3)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(
            [(event["field"], event["pointer"]) for event in result["events"]],
            [("nested.value", "/nested/value"), ("new", "/new")],
        )
        for event in result["events"]:
            with self.subTest(field=event["field"]):
                self.assertEventShape(event)
                self.assertEqual(event["type"], "numeric_added")
                self.assertEqual(event["before_state"], "absent")
                self.assertIsNone(event["before"])
                self.assertEqual(event["before_text"], "")
                self.assertEqual(event["after_state"], "numeric")
                self.assertIn("仅在本轮", event["note"])
                self.assertIn("新增", event["note"])
                self.assertEqual(
                    event["basis"], ["field_present_only_after", "absent_to_numeric"]
                )
                self.assertEqual(event["certainty"], "observed")
                self.assertEqual(event["locator"], f"pointer={event['pointer']}")
        self.assertEqual(result["events"][0]["after"], 3.5)
        self.assertEqual(result["events"][0]["after_text"], "3.5")
        self.assertEqual(result["events"][1]["after"], 2)

    def test_non_numeric_to_numeric_is_numeric_added(self):
        previous = json.dumps(
            {
                "status": "pending",
                "flag": False,
                "textnum": "0.5",
                "inftext": "Infinity",
            }
        )
        current = json.dumps({"status": 1, "flag": 1, "textnum": 0.5, "inftext": 2})
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 4)
        self.assertEqual(result["fields_after"], 4)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["events"]), 4)
        events = events_by_field(result)
        self.assertEqual(list(events), ["flag", "inftext", "status", "textnum"])
        expected_before_text = {
            "status": "pending",
            "flag": "false",
            "textnum": "0.5",
            "inftext": "Infinity",
        }
        expected_after = {"status": 1, "flag": 1, "textnum": 0.5, "inftext": 2}
        for field, event in events.items():
            with self.subTest(field=field):
                self.assertEventShape(event)
                self.assertEqual(event["type"], "numeric_added")
                self.assertEqual(event["before_state"], "non_numeric")
                self.assertIsNone(event["before"])
                self.assertEqual(event["before_text"], expected_before_text[field])
                self.assertEqual(event["after_state"], "numeric")
                self.assertEqual(event["after"], expected_after[field])
                self.assertEqual(event["after_text"], str(expected_after[field]))
                self.assertEqual(
                    event["basis"], ["same_path_pointer", "non_numeric_to_numeric"]
                )
                self.assertIn("不是数值", event["note"])
                self.assertIn("新增", event["note"])
                self.assertEqual(event["certainty"], "observed")

    def test_numeric_to_non_numeric_is_indeterminate_and_unresolved(self):
        previous = json.dumps(
            {"acc": 0.9, "flag": 1, "numstr": 0.5, "same": 1}
        )
        current = json.dumps(
            {"acc": "pending", "flag": True, "numstr": "0.5", "same": 1}
        )
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 4)
        self.assertEqual(result["fields_after"], 4)
        self.assertEqual(len(result["events"]), 3)
        self.assertEqual(len(result["unresolved"]), 3)
        self.assertEqual(result["unresolved_omitted"], 0)
        self.assertFalse(result["truncated"])
        events = events_by_field(result)
        self.assertEqual(list(events), ["acc", "flag", "numstr"])
        expected = {
            "acc": (0.9, "0.9", "pending"),
            "flag": (1, "1", "true"),
            "numstr": (0.5, "0.5", "0.5"),
        }
        for field, event in events.items():
            with self.subTest(field=field):
                self.assertEventShape(event)
                before, before_text, after_text = expected[field]
                self.assertEqual(event["type"], "indeterminate")
                self.assertEqual(event["before"], before)
                self.assertEqual(event["before_text"], before_text)
                self.assertIsNone(event["after"])
                self.assertEqual(event["after_text"], after_text)
                self.assertEqual(event["before_state"], "numeric")
                self.assertEqual(event["after_state"], "non_numeric")
                self.assertEqual(event["certainty"], "indeterminate")
                self.assertEqual(event["category"], "result")
                self.assertEqual(
                    event["basis"], ["same_path_pointer", "numeric_to_non_numeric"]
                )
                self.assertIn("非数值", event["note"])
                self.assertEqual(event["locator"], f"pointer={event['pointer']}")
        unresolved = {item["field"]: item for item in result["unresolved"]}
        self.assertEqual(list(unresolved), ["acc", "flag", "numstr"])
        for field, record in unresolved.items():
            with self.subTest(unresolved=field):
                self.assertEqual(record["status"], "parse_error")
                self.assertEqual(record["reason"], "numeric_to_non_numeric")
                self.assertEqual(record["pointer"], f"/{field}")
                self.assertEqual(record["field"], field)
                self.assertEqual(record["round_id"], "02")
                self.assertEqual(record["previous_round_id"], "01")
                self.assertEqual(record["path"], DEFAULT_PATH)
                self.assertEqual(record["before_state"], "numeric")
                self.assertEqual(record["after_state"], "non_numeric")
                self.assertEqual(record["source"], "json_result")
                self.assertEqual(record["category"], "result")
                self.assertEqual(record["certainty"], "indeterminate")
                self.assertEqual(record["locator"], f"pointer=/{field}")
                self.assertTrue(record["detail"])
                self.assertJsonSafe(record)
        # The numeric-to-text transition is never silently a removal/modification.
        self.assertEqual(
            {event["type"] for event in result["events"]}, {"indeterminate"}
        )

    def test_comprehensive_transition_matrix_event_shapes(self):
        previous = {
            "added_nonnum": "pending",
            "from_empty": None,
            "from_missing": "NA",
            "to_empty": 1,
            "to_missing": 2,
            "to_absent": 3,
            "to_bool": 4,
            "modified": 5,
            "same": 6,
        }
        current = {
            "added_absent": 10,
            "added_nonnum": 11,
            "from_empty": 12,
            "from_missing": 13,
            "to_empty": None,
            "to_missing": "NA",
            "to_bool": True,
            "modified": 5.5,
            "same": 6,
        }
        result = compare(json.dumps(previous), json.dumps(current))
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 9)
        self.assertEqual(result["fields_after"], 9)
        self.assertEqual(result["file_state"], "both")
        self.assertEqual(result["version"], "0.1")
        expected_types = {
            "added_absent": "numeric_added",
            "added_nonnum": "numeric_added",
            "from_empty": "numeric_from_empty",
            "from_missing": "numeric_from_empty",
            "modified": "numeric_modified",
            "to_absent": "numeric_removed",
            "to_bool": "indeterminate",
            "to_empty": "numeric_removed",
            "to_missing": "numeric_removed",
        }
        events = events_by_field(result)
        self.assertEqual(list(events), sorted(expected_types))
        for field, event in events.items():
            with self.subTest(field=field):
                self.assertEventShape(event)
                self.assertEqual(event["type"], expected_types[field])
                self.assertEqual(event["field"], field)
                self.assertEqual(event["pointer"], f"/{field}")
                self.assertEqual(event["round_id"], "02")
                self.assertEqual(event["previous_round_id"], "01")
                self.assertEqual(event["path"], DEFAULT_PATH)
                self.assertEqual(event["locator"], f"pointer=/{field}")
                self.assertEqual(event["before_locator"], f"pointer=/{field}")
        self.assertEqual(
            [(item["field"], item["reason"]) for item in result["unresolved"]],
            [("to_bool", "numeric_to_non_numeric")],
        )
        self.assertJsonSafe(result)
        json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_text_bool_and_empty_changes_are_silent(self):
        previous = {
            "text": "pending",
            "flag": True,
            "empty_to_missing": None,
            "missing_to_empty": "NA",
            "text_to_null": "x",
            "text_to_bool": "yes",
            "empty_to_absent": None,
            "nonnum_to_absent": "x",
            "nonnum_to_text": "a",
            "bool_to_bool": False,
            "both_empty": None,
        }
        current = {
            "text": "in progress",
            "flag": False,
            "empty_to_missing": "NA",
            "missing_to_empty": "",
            "text_to_null": None,
            "text_to_bool": True,
            "nonnum_to_text": "b",
            "bool_to_bool": True,
            "both_empty": "",
            "new_text": "hello",
            "new_empty": None,
        }
        result = compare(json.dumps(previous), json.dumps(current))
        self.assertTrue(result["ok"])
        self.assertEqual(result["events"], [])
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(result["notes"], [])
        self.assertEqual(result["fields_before"], 11)
        self.assertEqual(result["fields_after"], 11)
        self.assertEqual(result["events_omitted"], 0)
        self.assertFalse(result["truncated"])

    def test_structural_change_removes_and_adds_by_pointer(self):
        previous = json.dumps({"a": 1, "b": {"c": 2}})
        current = json.dumps({"a": {"nested": 1}, "b": {}})
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 2)
        self.assertEqual(result["fields_after"], 1)
        self.assertEqual(
            [
                (
                    event["field"],
                    event["pointer"],
                    event["type"],
                    event["before_state"],
                    event["after_state"],
                )
                for event in result["events"]
            ],
            [
                ("a", "/a", "numeric_removed", "numeric", "absent"),
                ("a.nested", "/a/nested", "numeric_added", "absent", "numeric"),
                ("b.c", "/b/c", "numeric_removed", "numeric", "absent"),
            ],
        )
        removed_a, added_a, removed_b = result["events"]
        self.assertEqual(removed_a["before"], 1)
        self.assertEqual(added_a["after"], 1)
        self.assertEqual(removed_b["before"], 2)

    def test_pointer_matching_keeps_dotted_key_and_nested_path_distinct(self):
        previous = json.dumps({"a": {"b": 1}, "keep": 1})
        current = json.dumps({"a.b": 1, "keep": 1})
        result = compare(previous, current)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 2)
        self.assertEqual(result["fields_after"], 2)
        self.assertEqual(len(result["events"]), 2)
        added, removed = result["events"]
        self.assertEqual(added["field"], "a.b")
        self.assertEqual(added["pointer"], "/a.b")
        self.assertEqual(added["type"], "numeric_added")
        self.assertEqual(added["before_state"], "absent")
        self.assertEqual(added["after_state"], "numeric")
        self.assertEqual(added["after"], 1)
        self.assertEqual(removed["field"], "a.b")
        self.assertEqual(removed["pointer"], "/a/b")
        self.assertEqual(removed["type"], "numeric_removed")
        self.assertEqual(removed["before_state"], "numeric")
        self.assertEqual(removed["after_state"], "absent")
        self.assertEqual(removed["before"], 1)
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(result["notes"], [])

    def test_round_ids_and_path_are_carried_verbatim(self):
        result = compare(
            '{"x": 1}',
            '{"x": 2}',
            path="results/round 02/metrics.json",
            previous_round_id="r-01",
            current_round_id="r-02",
        )
        event = result["events"][0]
        self.assertEqual(event["path"], "results/round 02/metrics.json")
        self.assertEqual(event["round_id"], "r-02")
        self.assertEqual(event["previous_round_id"], "r-01")

        fallback = compare(
            '{"x": 1}',
            '{"x": 2}',
            path=None,
            previous_round_id=None,
            current_round_id=2,
        )
        fallback_event = fallback["events"][0]
        self.assertEqual(fallback_event["path"], "")
        self.assertEqual(fallback_event["round_id"], "2")
        self.assertEqual(fallback_event["previous_round_id"], "")


# ---------------------------------------------------------------------------
# Comparison: root kinds, file lifecycle, parse failures and limits


class CompareStateAndLimitTests(JsonResultsTestCase):
    def test_root_arrays_and_empty_documents_compare(self):
        modified = compare("[1, 2]", "[1, 3]")
        self.assertTrue(modified["ok"])
        self.assertEqual(modified["fields_before"], 2)
        self.assertEqual(modified["fields_after"], 2)
        self.assertEqual(len(modified["events"]), 1)
        event = modified["events"][0]
        self.assertEventShape(event)
        self.assertEqual(event["field"], "[1]")
        self.assertEqual(event["pointer"], "/1")
        self.assertEqual(event["type"], "numeric_modified")
        self.assertEqual(event["before"], 2)
        self.assertEqual(event["after"], 3)
        self.assertEqual(event["locator"], "pointer=/1")

        added = compare("[1, 2]", "[1, 2, 3]")
        self.assertEqual(added["fields_before"], 2)
        self.assertEqual(added["fields_after"], 3)
        self.assertEqual(len(added["events"]), 1)
        self.assertEqual(added["events"][0]["field"], "[2]")
        self.assertEqual(added["events"][0]["pointer"], "/2")
        self.assertEqual(added["events"][0]["type"], "numeric_added")
        self.assertEqual(added["events"][0]["before_state"], "absent")
        self.assertEqual(added["events"][0]["after"], 3)

        removed = compare("[1, 2, 3]", "[1, 2]")
        self.assertEqual(removed["fields_before"], 3)
        self.assertEqual(removed["fields_after"], 2)
        self.assertEqual(len(removed["events"]), 1)
        self.assertEqual(removed["events"][0]["field"], "[2]")
        self.assertEqual(removed["events"][0]["type"], "numeric_removed")
        self.assertEqual(removed["events"][0]["after_state"], "absent")
        self.assertEqual(removed["events"][0]["before"], 3)

        empty_pairs = (
            ("{}", "{}"),
            ("[]", "{}"),
            ('{"a": 1, "b": {}}', '{"a": 1, "b": []}'),
        )
        for previous, current in empty_pairs:
            with self.subTest(previous=previous, current=current):
                result = compare(previous, current)
                self.assertTrue(result["ok"])
                self.assertEqual(result["events"], [])
                self.assertEqual(result["unresolved"], [])
                self.assertEqual(result["notes"], [])
                self.assertFalse(result["truncated"])

    def test_file_added_deleted_missing_states_produce_no_field_events(self):
        text = '{"a": 1, "b": 2.5, "c": "text"}'
        added = compare(None, text)
        self.assertFalse(added["ok"])
        self.assertEqual(added["version"], "0.1")
        self.assertEqual(added["file_state"], "added")
        self.assertEqual(added["events"], [])
        self.assertEqual(added["unresolved"], [])
        self.assertEqual(added["fields_before"], 0)
        self.assertEqual(added["fields_after"], 3)
        self.assertEqual(added["events_omitted"], 0)
        self.assertEqual(added["unresolved_omitted"], 0)
        self.assertFalse(added["truncated"])
        self.assertEqual(len(added["notes"]), 1)
        self.assertIn("added", added["notes"][0])
        self.assertIn("不产生逐字段事件", added["notes"][0])

        deleted = compare(text, None)
        self.assertFalse(deleted["ok"])
        self.assertEqual(deleted["file_state"], "deleted")
        self.assertEqual(deleted["events"], [])
        self.assertEqual(deleted["unresolved"], [])
        self.assertEqual(deleted["fields_before"], 3)
        self.assertEqual(deleted["fields_after"], 0)
        self.assertEqual(len(deleted["notes"]), 1)
        self.assertIn("deleted", deleted["notes"][0])
        self.assertIn("不产生逐字段事件", deleted["notes"][0])

        missing = compare(None, None)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["file_state"], "missing")
        self.assertEqual(missing["events"], [])
        self.assertEqual(missing["unresolved"], [])
        self.assertEqual(missing["fields_before"], 0)
        self.assertEqual(missing["fields_after"], 0)
        self.assertEqual(len(missing["notes"]), 1)
        self.assertIn("missing", missing["notes"][0])
        self.assertIn("未比较", missing["notes"][0])
        self.assertFalse(missing["truncated"])
        self.assertJsonSafe(added)
        self.assertJsonSafe(deleted)
        self.assertJsonSafe(missing)

    def test_empty_string_is_present_but_unparseable(self):
        added = compare(None, "")
        self.assertFalse(added["ok"])
        self.assertEqual(added["file_state"], "added")
        self.assertEqual(added["events"], [])
        self.assertEqual(added["fields_before"], 0)
        self.assertEqual(added["fields_after"], 0)
        self.assertEqual(len(added["unresolved"]), 1)
        record = added["unresolved"][0]
        self.assertEqual(record["side"], "current")
        self.assertEqual(record["status"], "parse_error")
        self.assertEqual(record["reason"], "empty")
        self.assertEqual(len(added["notes"]), 2)

        both = compare('{"a": 1}', "")
        self.assertFalse(both["ok"])
        self.assertEqual(both["file_state"], "both")
        self.assertEqual(both["events"], [])
        self.assertEqual(both["fields_before"], 1)
        self.assertEqual(both["fields_after"], 0)
        self.assertEqual(len(both["unresolved"]), 1)
        self.assertEqual(both["unresolved"][0]["side"], "current")
        self.assertEqual(both["unresolved"][0]["reason"], "empty")
        self.assertEqual(len(both["notes"]), 1)
        self.assertIn("当前轮", both["notes"][0])
        self.assertIn("empty", both["notes"][0])
        self.assertIn("未比较", both["notes"][0])

    def test_present_side_parse_errors_are_unresolved_and_skip_comparison(self):
        invalid = compare('{"a": 1}', '{"a": ')
        self.assertFalse(invalid["ok"])
        self.assertEqual(invalid["file_state"], "both")
        self.assertEqual(invalid["events"], [])
        self.assertEqual(invalid["fields_before"], 1)
        self.assertEqual(invalid["fields_after"], 0)
        self.assertEqual(invalid["events_omitted"], 0)
        self.assertEqual(invalid["unresolved_omitted"], 0)
        self.assertFalse(invalid["truncated"])
        self.assertEqual(len(invalid["unresolved"]), 1)
        record = invalid["unresolved"][0]
        self.assertEqual(record["round_id"], "02")
        self.assertEqual(record["previous_round_id"], "01")
        self.assertEqual(record["path"], DEFAULT_PATH)
        self.assertEqual(record["side"], "current")
        self.assertEqual(record["field"], "")
        self.assertEqual(record["pointer"], "")
        self.assertEqual(record["locator"], "")
        self.assertEqual(record["status"], "parse_error")
        self.assertEqual(record["reason"], "invalid_json")
        self.assertEqual(record["source"], "json_result")
        self.assertEqual(record["category"], "result")
        self.assertEqual(record["certainty"], "indeterminate")
        self.assertTrue(record["detail"].startswith("invalid JSON:"))
        self.assertEqual(len(invalid["notes"]), 1)
        self.assertIn("当前轮", invalid["notes"][0])
        self.assertIn("invalid_json", invalid["notes"][0])
        self.assertIn("未比较", invalid["notes"][0])

        non_finite = compare('{"a": NaN}', '{"a": 1}')
        self.assertFalse(non_finite["ok"])
        self.assertEqual(non_finite["file_state"], "both")
        self.assertEqual(non_finite["fields_before"], 0)
        self.assertEqual(non_finite["fields_after"], 1)
        self.assertEqual(non_finite["events"], [])
        self.assertEqual(len(non_finite["unresolved"]), 1)
        self.assertEqual(non_finite["unresolved"][0]["side"], "previous")
        self.assertEqual(non_finite["unresolved"][0]["reason"], "non_finite_number")
        self.assertEqual(non_finite["unresolved"][0]["status"], "parse_error")
        self.assertIn("上一轮", non_finite["notes"][0])

        both_bad = compare("bad", "also bad")
        self.assertFalse(both_bad["ok"])
        self.assertEqual(both_bad["file_state"], "both")
        self.assertEqual(both_bad["events"], [])
        self.assertEqual(both_bad["fields_before"], 0)
        self.assertEqual(both_bad["fields_after"], 0)
        self.assertEqual(len(both_bad["unresolved"]), 2)
        self.assertEqual(
            [(item["side"], item["reason"]) for item in both_bad["unresolved"]],
            [("previous", "invalid_json"), ("current", "invalid_json")],
        )
        self.assertEqual(len(both_bad["notes"]), 2)

        scalar_root = compare("42", '{"a": 1}')
        self.assertFalse(scalar_root["ok"])
        self.assertEqual(len(scalar_root["unresolved"]), 1)
        self.assertEqual(scalar_root["unresolved"][0]["side"], "previous")
        self.assertEqual(scalar_root["unresolved"][0]["reason"], "unsupported_root")
        self.assertEqual(scalar_root["fields_before"], 0)
        self.assertEqual(scalar_root["fields_after"], 1)

        for result in (invalid, non_finite, both_bad, scalar_root):
            self.assertJsonSafe(result)

    def test_added_or_deleted_file_with_bad_text_reports_unresolved(self):
        added = compare(None, "not json")
        self.assertFalse(added["ok"])
        self.assertEqual(added["file_state"], "added")
        self.assertEqual(added["events"], [])
        self.assertEqual(added["fields_after"], 0)
        self.assertEqual(len(added["unresolved"]), 1)
        record = added["unresolved"][0]
        self.assertEqual(record["side"], "current")
        self.assertEqual(record["status"], "parse_error")
        self.assertEqual(record["reason"], "invalid_json")
        self.assertEqual(len(added["notes"]), 2)
        self.assertIn("added", added["notes"][0])
        self.assertIn("invalid_json", added["notes"][1])

        deleted = compare("not json", None)
        self.assertFalse(deleted["ok"])
        self.assertEqual(deleted["file_state"], "deleted")
        self.assertEqual(deleted["events"], [])
        self.assertEqual(deleted["fields_before"], 0)
        self.assertEqual(len(deleted["unresolved"]), 1)
        self.assertEqual(deleted["unresolved"][0]["side"], "previous")
        self.assertEqual(deleted["unresolved"][0]["reason"], "invalid_json")
        self.assertEqual(len(deleted["notes"]), 2)
        self.assertIn("deleted", deleted["notes"][0])
        self.assertIn("invalid_json", deleted["notes"][1])

    def test_too_large_text_is_material_unavailable(self):
        oversized = '{"pad": "' + "x" * MAX_JSON_RESULT_BYTES + '"}'
        self.assertGreater(len(oversized.encode("utf-8")), MAX_JSON_RESULT_BYTES)

        direct = parse_json_result_text(oversized)
        self.assertFalse(direct["ok"])
        self.assertEqual(direct["error"]["kind"], "too_large")
        self.assertIn(str(MAX_JSON_RESULT_BYTES), direct["error"]["message"])
        self.assertEqual(direct["fields"], [])

        result = compare('{"a": 1}', oversized)
        self.assertFalse(result["ok"])
        self.assertEqual(result["file_state"], "both")
        self.assertEqual(result["events"], [])
        self.assertEqual(result["fields_before"], 1)
        self.assertEqual(result["fields_after"], 0)
        self.assertEqual(len(result["unresolved"]), 1)
        record = result["unresolved"][0]
        self.assertEqual(record["side"], "current")
        self.assertEqual(record["status"], "material_unavailable")
        self.assertEqual(record["reason"], "too_large")
        self.assertIn(str(MAX_JSON_RESULT_BYTES), record["detail"])
        self.assertIn("当前轮", result["notes"][0])
        self.assertIn("too_large", result["notes"][0])

        added = compare(None, oversized)
        self.assertFalse(added["ok"])
        self.assertEqual(added["file_state"], "added")
        self.assertEqual(added["events"], [])
        self.assertEqual(added["fields_after"], 0)
        self.assertEqual(len(added["unresolved"]), 1)
        self.assertEqual(added["unresolved"][0]["status"], "material_unavailable")
        self.assertEqual(len(added["notes"]), 2)
        self.assertJsonSafe(result)

    def test_max_events_truncation_is_accounted_and_deterministic(self):
        previous = json.dumps({f"m{index:02d}": 0 for index in range(10)})
        current = json.dumps({f"m{index:02d}": index + 1 for index in range(10)})

        result = compare(previous, current, max_events=3)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 10)
        self.assertEqual(result["fields_after"], 10)
        self.assertEqual(len(result["events"]), 3)
        self.assertEqual([event["field"] for event in result["events"]], ["m00", "m01", "m02"])
        self.assertEqual(result["events_omitted"], 7)
        self.assertEqual(result["unresolved_omitted"], 0)
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["notes"]), 1)
        self.assertIn("截断", result["notes"][0])
        self.assertIn("3/10", result["notes"][0])
        self.assertIn("max_events=3", result["notes"][0])

        zero = compare(previous, current, max_events=0)
        self.assertTrue(zero["ok"])
        self.assertEqual(zero["events"], [])
        self.assertEqual(zero["events_omitted"], 10)
        self.assertTrue(zero["truncated"])
        self.assertIn("max_events=0", zero["notes"][0])

        large = compare(previous, current, max_events=100)
        self.assertTrue(large["ok"])
        self.assertEqual(len(large["events"]), 10)
        self.assertEqual(large["events_omitted"], 0)
        self.assertFalse(large["truncated"])
        self.assertEqual(large["notes"], [])

        default = compare(previous, current)
        self.assertEqual(len(default["events"]), 10)
        self.assertEqual(default["events_omitted"], 0)
        self.assertFalse(default["truncated"])

        for invalid_limit in (None, "bad"):
            with self.subTest(max_events=invalid_limit):
                fallback = compare(previous, current, max_events=invalid_limit)
                self.assertEqual(len(fallback["events"]), 10)
                self.assertEqual(fallback["events_omitted"], 0)

        negative = compare(previous, current, max_events=-5)
        self.assertEqual(negative["events"], [])
        self.assertEqual(negative["events_omitted"], 10)
        self.assertTrue(negative["truncated"])

        self.assertEqual(result, compare(previous, current, max_events=3))

    def test_unresolved_records_are_capped_and_reported(self):
        count = MAX_JSON_RESULT_UNRESOLVED + 10
        previous = json.dumps({f"f{index:03d}": index for index in range(count)})
        current = json.dumps({f"f{index:03d}": "pending" for index in range(count)})
        result = compare(previous, current, max_events=count)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], count)
        self.assertEqual(result["fields_after"], count)
        self.assertEqual(len(result["events"]), count)
        self.assertEqual(result["events_omitted"], 0)
        self.assertEqual(len(result["unresolved"]), MAX_JSON_RESULT_UNRESOLVED)
        self.assertEqual(result["unresolved_omitted"], 10)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["unresolved"][0]["field"], "f000")
        self.assertEqual(
            result["unresolved"][-1]["field"], f"f{MAX_JSON_RESULT_UNRESOLVED - 1:03d}"
        )
        self.assertEqual(
            [item["field"] for item in result["unresolved"]],
            [f"f{index:03d}" for index in range(MAX_JSON_RESULT_UNRESOLVED)],
        )
        self.assertEqual(len(result["notes"]), 1)
        self.assertIn("截断", result["notes"][0])
        self.assertIn(f"{MAX_JSON_RESULT_UNRESOLVED}/{count}", result["notes"][0])

        default = compare(previous, current)
        self.assertEqual(len(default["events"]), MAX_JSON_RESULT_EVENTS)
        self.assertEqual(default["events_omitted"], count - MAX_JSON_RESULT_EVENTS)
        self.assertEqual(len(default["unresolved"]), MAX_JSON_RESULT_UNRESOLVED)
        self.assertEqual(default["unresolved_omitted"], 10)
        self.assertTrue(default["truncated"])
        self.assertEqual(len(default["notes"]), 2)

    def test_field_truncation_is_reported_and_limits_comparison(self):
        count = MAX_JSON_RESULT_FIELDS + 5
        previous = {f"k{index:04d}": 0 for index in range(count)}
        current = {f"k{index:04d}": (1 if index == 0 else 0) for index in range(count)}
        result = compare(json.dumps(previous), json.dumps(current))
        self.assertTrue(result["ok"])
        self.assertTrue(result["truncated"])
        self.assertEqual(result["fields_before"], MAX_JSON_RESULT_FIELDS)
        self.assertEqual(result["fields_after"], MAX_JSON_RESULT_FIELDS)
        self.assertEqual(result["events_omitted"], 0)
        self.assertEqual(result["unresolved_omitted"], 0)
        self.assertEqual(len(result["events"]), 1)
        self.assertEqual(result["events"][0]["field"], "k0000")
        self.assertEqual(result["events"][0]["type"], "numeric_modified")
        self.assertEqual(len(result["notes"]), 2)
        for note in result["notes"]:
            self.assertIn(str(MAX_JSON_RESULT_FIELDS), note)
            self.assertIn("仅比较保留字段", note)
            self.assertIn("可能只是截断", note)

        # A change beyond the retained field cap is not observed; truncation is
        # still reported so callers do not mistake the view for complete.
        hidden = {f"k{index:04d}": 0 for index in range(count)}
        hidden_change = {
            f"k{index:04d}": (1 if index == count - 1 else 0) for index in range(count)
        }
        hidden_result = compare(json.dumps(hidden), json.dumps(hidden_change))
        self.assertTrue(hidden_result["ok"])
        self.assertTrue(hidden_result["truncated"])
        self.assertEqual(hidden_result["events"], [])
        self.assertEqual(len(hidden_result["notes"]), 2)

    def test_json_safety_determinism_and_input_immutability(self):
        previous = json.dumps(
            {
                "模型": {"准确率": 0.91, "备注": "初版"},
                "loss": 0.5,
                "n": 10**25,
                "to_text": 1,
                "removed": 2.5,
                "missing": "NA",
                "nested": {"values": [0.1, 0.2]},
            },
            ensure_ascii=False,
        )
        current = json.dumps(
            {
                "模型": {"准确率": 0.93, "备注": "第二版"},
                "loss": None,
                "n": 10**25 + 1,
                "to_text": "pending",
                "missing": 3,
                "nested": {"values": [0.1, 0.25]},
                "added": 4,
            },
            ensure_ascii=False,
        )
        previous_before = copy.deepcopy(previous)
        current_before = copy.deepcopy(current)
        path = "results/中文结果.json"

        result = compare(previous, current, path=path)
        self.assertEqual(previous, previous_before)
        self.assertEqual(current, current_before)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fields_before"], 9)
        self.assertEqual(result["fields_after"], 9)
        self.assertEqual(len(result["events"]), 8)
        self.assertEqual(len(result["unresolved"]), 1)
        self.assertEqual(result["unresolved"][0]["field"], "to_text")
        self.assertEqual(result["unresolved"][0]["reason"], "numeric_to_non_numeric")
        self.assertEqual(result, compare(previous, current, path=path))
        self.assertJsonSafe(result)
        json.dumps(result, ensure_ascii=False, allow_nan=False)
        parsed = parse_json_result_text(current)
        self.assertJsonSafe(parsed)
        json.dumps(parsed, ensure_ascii=False, allow_nan=False)

        events = events_by_field(result)
        self.assertEqual(
            sorted(events),
            [
                "added",
                "loss",
                "missing",
                "n",
                "nested.values[1]",
                "removed",
                "to_text",
                "模型.准确率",
            ],
        )
        self.assertEqual(events["模型.准确率"]["type"], "numeric_modified")
        self.assertEqual(events["loss"]["type"], "numeric_removed")
        self.assertEqual(events["loss"]["after_state"], "empty")
        self.assertEqual(events["n"]["type"], "numeric_modified")
        self.assertEqual(events["n"]["before"], 10**25)
        self.assertEqual(events["n"]["after"], 10**25 + 1)
        self.assertEqual(events["to_text"]["type"], "indeterminate")
        self.assertEqual(events["missing"]["type"], "numeric_from_empty")
        self.assertEqual(events["missing"]["before_state"], "missing")
        self.assertEqual(events["removed"]["type"], "numeric_removed")
        self.assertEqual(events["removed"]["after_state"], "absent")
        self.assertEqual(events["nested.values[1]"]["type"], "numeric_modified")
        self.assertEqual(events["added"]["type"], "numeric_added")
        for event in result["events"]:
            self.assertEventShape(event)
            self.assertEqual(event["path"], path)
            self.assertJsonSafe(event)

        # Reordering object keys must not change the comparison result.
        reordered = json.dumps(json.loads(current), ensure_ascii=False, sort_keys=True)
        self.assertEqual(result, compare(previous, reordered, path=path))

        # Non-string inputs are rejected without mutating the caller's object.
        payload = {"a": 1}
        rejected = parse_json_result_text(payload)
        self.assertFalse(rejected["ok"])
        self.assertEqual(rejected["error"]["kind"], "invalid_input")
        self.assertEqual(payload, {"a": 1})


if __name__ == "__main__":
    unittest.main()
