"""Input-parsing self-tests for the held-out v0.0.16 prediction adapter.

These tests use small synthetic fixtures only.  They never read the held-out
expected labels, the corpus builder or any scorer output.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE_PATH = ROOT / "evaluation" / "heldout_predict_v016.py"

_spec = importlib.util.spec_from_file_location("heldout_predict_v016", MODULE_PATH)
if _spec is None or _spec.loader is None:  # pragma: no cover
    raise RuntimeError(f"cannot load {MODULE_PATH}")
adapter = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = adapter
_spec.loader.exec_module(adapter)


def make_project(rounds: list[dict[str, str]], project: str = "demo") -> dict:
    return {
        "project": project,
        "domain": "test",
        "title": "Synthetic test project",
        "rounds": [
            {"round": index + 1, "files": dict(files)}
            for index, files in enumerate(rounds)
        ],
    }


def event_tuples(events) -> list[tuple]:
    return sorted(
        (
            event.round,
            event.type,
            tuple(sorted(event.target.items())),
        )
        for event in events
    )


class LiteralLeverTests(unittest.TestCase):
    def test_python_direct_levers_not_derived_consumers(self) -> None:
        before = (
            "alpha = 0.05\n"
            "z_crit = norm.ppf(1 - alpha / 2)\n"
            'controls = ["min_wage_ratio"]\n'
            'formula = "employment_rate ~ treatment + " + " + ".join(controls)\n'
            "SEED = 23\n"
            'results = {"a": 1}\n'
        )
        after = (
            "alpha = 0.10\n"
            "z_crit = norm.ppf(1 - alpha / 2)\n"
            'controls = ["min_wage_ratio", "population"]\n'
            'formula = "employment_rate ~ treatment + " + " + ".join(controls)\n'
            "SEED = 7\n"
            'results = {"a": 2}\n'
        )
        project = make_project([{"analysis/estimate.py": before}, {"analysis/estimate.py": after}])
        events, _ = adapter.collect_method_events(project, {})
        fields = sorted(event.target["field"] for event in events)
        # alpha and controls are directly edited literals.  z_crit and formula
        # are downstream expressions; SEED and results are filtered bookkeeping.
        self.assertEqual(fields, ["alpha", "controls"])
        self.assertTrue(all(event.type == "method_changed" for event in events))

    def test_formatting_only_change_produces_no_method_event(self) -> None:
        before = (
            'alpha = 0.05\n'
            'controls = ["x"]\n'
            'formula = "y ~ " + " + ".join(controls)\n'
        )
        after = (
            "# reformatted only\n"
            'alpha = 0.05\n'
            '\n'
            'controls = [\n'
            '    "x",\n'
            "]\n"
            'formula = (\n'
            '    "y ~ " + " + ".join(controls)\n'
            ")\n"
        )
        project = make_project([{"analysis/run.py": before}, {"analysis/run.py": after}])
        events, _ = adapter.collect_method_events(project, {})
        self.assertEqual(events, [])

    def test_r_literal_lever(self) -> None:
        before = (
            "fdr_threshold <- 0.05\n"
            "min_mean_count <- 10\n"
            "use_trend <- TRUE\n"
            'counts <- read.csv("data/x.csv")\n'
            "de <- subset(table, adj.P.Val < fdr_threshold)\n"
        )
        after = before.replace("use_trend <- TRUE", "use_trend <- FALSE")
        project = make_project(
            [{"analysis/de_analysis.R": before}, {"analysis/de_analysis.R": after}]
        )
        events, _ = adapter.collect_method_events(project, {})
        self.assertEqual(
            [(event.round, event.type, event.target["field"]) for event in events],
            [(2, "method_changed", "use_trend")],
        )

    def test_protocol_parameter_change_and_restoration_suppression(self) -> None:
        plan = (
            "# Analysis plan\n\n"
            "```\n"
            "fdr_threshold: {value}\n"
            "min_mean_count: 10\n"
            "```\n"
        )
        project = make_project(
            [
                {"protocol/analysis_plan.md": plan.format(value="0.05")},
                {"protocol/analysis_plan.md": plan.format(value="0.10")},
                {"protocol/analysis_plan.md": plan.format(value="0.05")},
            ]
        )
        restoration_events, restored_by_round, _ = adapter.collect_restoration_events(project)
        self.assertEqual(
            [(event.round, event.type, event.target["path"]) for event in restoration_events],
            [(3, "protocol_restored", "protocol/analysis_plan.md")],
        )
        self.assertEqual(restored_by_round[3], {"protocol/analysis_plan.md"})
        method_events, _ = adapter.collect_method_events(project, restored_by_round)
        self.assertEqual(
            [(event.round, event.type, event.target["field"]) for event in method_events],
            [(2, "method_changed", "fdr_threshold")],
        )


class ResultsJsonTests(unittest.TestCase):
    def test_numeric_lifecycle_states(self) -> None:
        r1 = {"keep": 1.0, "change": 2.0, "empty": None, "hist": 5.0}
        r2 = {"keep": 1.0, "change": 3.0, "empty": 0.5, "hist": 5.0, "added": 7}
        r3 = {"keep": 1.0, "change": 2.0, "empty": None, "hist": 5.0, "added": 7}
        r4 = {"keep": 1.0, "change": 4.0, "empty": 0.2, "hist": 5.0, "added": 8}
        project = make_project(
            [
                {"results/m.json": json.dumps(r1)},
                {"results/m.json": json.dumps(r2)},
                {"results/m.json": json.dumps(r3)},
                {"results/m.json": json.dumps(r4)},
            ]
        )
        events, diagnostics, _ = adapter.collect_results_json_events(project)
        self.assertEqual(diagnostics["parse_errors"], [])
        self.assertEqual(
            event_tuples(events),
            sorted(
                [
                    (2, "numeric_modified", (("field", "change"), ("path", "results/m.json"))),
                    (2, "numeric_from_empty", (("field", "empty"), ("path", "results/m.json"))),
                    (2, "numeric_added", (("field", "added"), ("path", "results/m.json"))),
                    (3, "historical_result_restored", (("field", "change"), ("path", "results/m.json"))),
                    (3, "numeric_became_empty", (("field", "empty"), ("path", "results/m.json"))),
                    (4, "numeric_modified", (("field", "change"), ("path", "results/m.json"))),
                    (4, "numeric_from_empty", (("field", "empty"), ("path", "results/m.json"))),
                    (4, "numeric_modified", (("field", "added"), ("path", "results/m.json"))),
                ]
            ),
        )

    def test_new_and_deleted_files_do_not_get_numeric_events(self) -> None:
        project = make_project(
            [
                {"results/a.json": json.dumps({"x": 1})},
                {
                    "results/a.json": json.dumps({"x": 2}),
                    "results/b.json": json.dumps({"y": 1}),
                },
                {"results/b.json": json.dumps({"y": 2})},
            ]
        )
        events, _, _ = adapter.collect_results_json_events(project)
        self.assertEqual(
            event_tuples(events),
            sorted(
                [
                    (2, "numeric_modified", (("field", "x"), ("path", "results/a.json"))),
                    (3, "numeric_modified", (("field", "y"), ("path", "results/b.json"))),
                ]
            ),
        )

    def test_superseded_marker_emitted_once_for_new_marker(self) -> None:
        r1 = {"ate_trust": 0.18}
        r2 = {
            "ate_trust": 0.18,
            "superseded": {"ate_trust": True, "superseded_by": "results/robustness.json"},
        }
        project = make_project(
            [
                {"results/m.json": json.dumps(r1)},
                {"results/m.json": json.dumps(r2)},
                {"results/m.json": json.dumps(r2)},
            ]
        )
        events, _ = adapter.collect_superseded_events(project)
        self.assertEqual(
            event_tuples(events),
            [
                (
                    2,
                    "result_superseded",
                    (("field", "ate_trust"), ("path", "results/m.json")),
                )
            ],
        )
        # The marker is not numeric metadata and does not disturb numeric state.
        numeric_events, _, _ = adapter.collect_results_json_events(project)
        self.assertEqual(numeric_events, [])


class CsvAndCrossFileTests(unittest.TestCase):
    def test_row_and_column_deleted_from_data_csv(self) -> None:
        before = "id,x,y\nA,1,2\nB,3,4\nC,5,6\n"
        after = "id,x\nA,1\nC,5\n"
        events, diagnostics = adapter.csv_deletion_events(
            "demo", 2, "data/d.csv", before, after
        )
        self.assertEqual(diagnostics, [])
        self.assertEqual(
            event_tuples(events),
            sorted(
                [
                    (2, "row_deleted", (("path", "data/d.csv"), ("row_key", "B"))),
                    (2, "column_deleted", (("column", "y"), ("path", "data/d.csv"))),
                ]
            ),
        )

    def test_value_only_data_csv_change_produces_no_event(self) -> None:
        before = "id,x\nA,1\nB,2\n"
        after = "id,x\nA,1\nB,9\n"
        events, _ = adapter.csv_deletion_events("demo", 2, "data/d.csv", before, after)
        self.assertEqual(events, [])

    def test_report_table_single_row_relabel_and_cross_file_relation(self) -> None:
        table_before = (
            "# Headline\n\n"
            "| specification | att_estimate |\n"
            "| --- | --- |\n"
            "| main model | 0.041 |\n"
        )
        table_after = (
            "# Headline\n\n"
            "| specification | att_estimate |\n"
            "| --- | --- |\n"
            "| main model with population control | 0.052 |\n"
        )
        json_before = json.dumps({"att_estimate": 0.041, "p_value": 0.023})
        json_after = json.dumps({"att_estimate": 0.052, "p_value": 0.006})
        project = make_project(
            [
                {
                    "report/tables.md": table_before,
                    "results/main_results.json": json_before,
                },
                {
                    "report/tables.md": table_after,
                    "results/main_results.json": json_after,
                },
            ]
        )
        json_events, _, json_observations = adapter.collect_results_json_events(project)
        self.assertEqual(
            {event.target["field"] for event in json_events},
            {"att_estimate", "p_value"},
        )
        report_observations, _ = adapter.collect_report_table_observations(project)
        self.assertEqual(
            [
                (item["metric"], item["before"], item["after"], item["path"])
                for item in report_observations
            ],
            [("att_estimate", 0.041, 0.052, "report/tables.md")],
        )
        cross_events = adapter.collect_cross_file_events(
            project, list(json_observations) + list(report_observations)
        )
        self.assertEqual(
            event_tuples(cross_events),
            [
                (
                    2,
                    "cross_file_related",
                    (
                        ("metric", "att_estimate"),
                        (
                            "paths",
                            ["report/tables.md", "results/main_results.json"],
                        ),
                    ),
                )
            ],
        )


class NarrativeTests(unittest.TestCase):
    def test_claims_status_or_statement_change(self) -> None:
        before = json.dumps(
            {"claims": [{"claim_id": "c1", "status": "supported", "statement": "A increases B."}]}
        )
        after = json.dumps(
            {"claims": [{"claim_id": "c1", "status": "retracted", "statement": "The gain is not robust."}]}
        )
        events, _ = adapter.claims_changes("demo", 2, before, after, "report/claims.json")
        self.assertEqual(
            event_tuples(events),
            [
                (
                    2,
                    "conclusion_changed",
                    (("claim", "c1"), ("path", "report/claims.json")),
                )
            ],
        )

    def test_question_persistent_requires_consecutive_open_and_new_unresolved_note(self) -> None:
        def questions(q1_status: str, q1_notes: list[str], extra: list[dict] | None = None) -> str:
            items = [
                {
                    "question_id": "q1",
                    "status": q1_status,
                    "text": "Is it robust?",
                    "notes": q1_notes,
                }
            ]
            items.extend(extra or [])
            return json.dumps({"questions": items})

        project = make_project(
            [
                {
                    "notes/questions.json": questions("open", ["raised"]),
                },
                {
                    "notes/questions.json": questions(
                        "open",
                        ["raised", "new unresolved note"],
                        [{"question_id": "q2", "status": "open", "notes": ["new question"]}],
                    ),
                },
                {
                    "notes/questions.json": questions(
                        "resolved",
                        ["raised", "new unresolved note"],
                        [{"question_id": "q2", "status": "open", "notes": ["new question", "still unresolved"]}],
                    ),
                },
            ]
        )
        events, _ = adapter.collect_question_events(project)
        self.assertEqual(
            event_tuples(events),
            sorted(
                [
                    (2, "question_persistent", (("question", "q1"),)),
                    (3, "question_persistent", (("question", "q2"),)),
                ]
            ),
        )


class ModelMechanismTests(unittest.TestCase):
    BASE = (
        "from sklearn.ensemble import HistGradientBoostingClassifier\n"
        "from sklearn.linear_model import LogisticRegression\n"
        "primary = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.06, random_state=1)\n"
        "baseline = LogisticRegression(C=1.0, max_iter=1000, random_state=1)\n"
        "model = primary\n"
        "model.fit(X, y)\n"
        "score = model.predict_proba(X)\n"
    )
    DEFINITION = BASE.replace("max_depth=3, learning_rate=0.06", "max_depth=5, learning_rate=0.04")
    REPLACED = (
        "from sklearn.svm import SVC\n"
        "from sklearn.linear_model import LogisticRegression\n"
        "primary = SVC(probability=True, C=2.0, gamma='scale', random_state=1)\n"
        "baseline = LogisticRegression(C=1.0, max_iter=1000, random_state=1)\n"
        "model = primary\n"
        "model.fit(X, y)\n"
        "score = model.predict_proba(X)\n"
    )
    PREDICT_BASELINE = BASE.replace(
        "score = model.predict_proba(X)", "score = baseline.predict_proba(X)"
    )

    def test_definition_change(self) -> None:
        events, diagnostics = adapter.python_model_events(
            self.BASE,
            self.DEFINITION,
            project_id="demo",
            round_no=2,
            path="src/train.py",
            source="test",
        )
        self.assertTrue(diagnostics["ok"])
        self.assertEqual(
            event_tuples(events),
            [
                (
                    2,
                    "model_definition_changed",
                    (("model", "HistGradientBoostingClassifier"), ("path", "src/train.py")),
                )
            ],
        )

    def test_replacement_suppresses_consequential_call_change(self) -> None:
        events, _ = adapter.python_model_events(
            self.DEFINITION,
            self.REPLACED,
            project_id="demo",
            round_no=3,
            path="src/train.py",
            source="test",
        )
        self.assertEqual(
            event_tuples(events),
            [(3, "model_replaced", (("model", "SVC"), ("path", "src/train.py")))],
        )

    def test_predict_receiver_switch_is_call_changed(self) -> None:
        events, _ = adapter.python_model_events(
            self.BASE,
            self.PREDICT_BASELINE,
            project_id="demo",
            round_no=2,
            path="src/train.py",
            source="test",
        )
        self.assertEqual(
            event_tuples(events),
            [
                (
                    2,
                    "model_call_changed",
                    (
                        ("call", "predict"),
                        ("model", "LogisticRegression"),
                        ("path", "src/train.py"),
                    ),
                )
            ],
        )

    def test_restored_file_suppresses_model_events(self) -> None:
        project = make_project(
            [
                {"src/train.py": self.BASE},
                {"src/train.py": self.REPLACED},
                {"src/train.py": self.BASE},
            ]
        )
        restoration_events, restored_by_round, _ = adapter.collect_restoration_events(project)
        self.assertEqual(
            [(event.round, event.type) for event in restoration_events],
            [(3, "rollback_candidate")],
        )
        events, _ = adapter.collect_model_events(project, restored_by_round)
        self.assertEqual(
            event_tuples(events),
            [(2, "model_replaced", (("model", "SVC"), ("path", "src/train.py")))],
        )


class ControlRoundAndManifestTests(unittest.TestCase):
    def test_format_only_control_round_emits_nothing(self) -> None:
        code_before = (
            'alpha = 0.05\n'
            'controls = ["x"]\n'
            'formula = "y ~ " + " + ".join(controls)\n'
            "result = compute(alpha, formula)\n"
        )
        code_after = (
            "# only formatting and comments changed\n"
            'alpha = 0.05\n'
            'controls = ["x"]\n'
            'formula = "y ~ " + " + ".join(controls)\n'
            "result = compute(\n"
            "    alpha,\n"
            "    formula,\n"
            ")\n"
        )
        claims = json.dumps(
            {"claims": [{"claim_id": "c1", "status": "supported", "statement": "X."}]}
        )
        questions = json.dumps({"questions": []})
        project = make_project(
            [
                {
                    "analysis/run.py": code_before,
                    "results/m.json": json.dumps({"v": 1}),
                    "data/d.csv": "id,v\nA,1\nB,2\n",
                    "report/claims.json": claims,
                    "notes/questions.json": questions,
                    "protocol/plan.md": "threshold: 0.05\n",
                },
                {
                    "analysis/run.py": code_after,
                    "results/m.json": json.dumps({"v": 1}),
                    "data/d.csv": "id,v\nA,1\nB,2\n",
                    "report/claims.json": claims,
                    "notes/questions.json": questions,
                    "protocol/plan.md": "threshold: 0.05\n",
                },
            ]
        )
        events, _ = adapter.collect_extended_own_events(project)
        self.assertEqual(events, [])

    def test_manifest_roundtrip_materialisation_and_safety(self) -> None:
        manifest_data = {
            "schema_version": "roundweft-heldout-corpus/1",
            "corpus_version": "test",
            "round_semantics": "full_snapshot_after_round",
            "projects": [
                {
                    "project": "demo",
                    "domain": "test",
                    "title": "Demo",
                    "rounds": [
                        {"round": 1, "files": {"analysis/run.py": "alpha = 0.05\n"}},
                        {"round": 2, "files": {"analysis/run.py": "alpha = 0.10\n"}},
                    ],
                }
            ],
        }
        with tempfile.TemporaryDirectory(prefix="heldout-predict-test-") as tmp:
            root = Path(tmp)
            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps(manifest_data), encoding="utf-8")
            manifest = adapter.load_manifest(manifest_path)
            work_root = root / "work"
            adapter.materialize_manifest(manifest, work_root)
            round_two = work_root / "demo" / "round_02" / "analysis" / "run.py"
            self.assertEqual(round_two.read_text(encoding="utf-8"), "alpha = 0.10\n")
            self.assertTrue((work_root / "demo" / "round_01" / "analysis" / "run.py").is_file())
            self.assertEqual(manifest["projects"][0]["project"], "demo")

            unsafe = json.loads(json.dumps(manifest_data))
            unsafe["projects"][0]["rounds"][0]["files"] = {"../escape.py": "x"}
            unsafe_path = root / "unsafe.json"
            unsafe_path.write_text(json.dumps(unsafe), encoding="utf-8")
            with self.assertRaises(adapter.PredictorError):
                adapter.load_manifest(unsafe_path)

    def test_events_are_deterministic_and_schema_valid(self) -> None:
        base = make_project(
            [
                {"results/m.json": json.dumps({"v": 1}), "analysis/run.py": "alpha = 0.05\n"},
                {"results/m.json": json.dumps({"v": 2}), "analysis/run.py": "alpha = 0.10\n"},
            ]
        )
        first, _ = adapter.collect_extended_own_events(base)
        second, _ = adapter.collect_extended_own_events(base)
        first_payload = [event.to_dict() for event in first]
        second_payload = [event.to_dict() for event in second]
        self.assertEqual(first_payload, second_payload)
        self.assertEqual(
            adapter.validate_prediction_events(adapter.sort_events(first), None),
            [],
        )
        rendered = json.dumps({"events": first_payload}, allow_nan=False)
        self.assertIn('"type": "method_changed"', rendered)
        self.assertIn('"target"', rendered)


if __name__ == "__main__":
    unittest.main()
