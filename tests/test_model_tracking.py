"""Tests for static Python model tracking across adjacent rounds."""

from __future__ import annotations

import ast
import json
import unittest

from roundweft.model_tracking import (
    MODEL_TRACKING_VERSION,
    analyze_python_models,
)

BASE = """\
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression

SEED = 23
primary = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.06, random_state=SEED)
baseline = LogisticRegression(C=1.0, max_iter=1000, random_state=SEED)
model = primary
model.fit(X, y)
risk = model.predict_proba(X)
"""


def analyze(current: dict, previous: dict | None = None, *, round_id: str = "02"):
    return analyze_python_models(
        current,
        previous_sources=current if previous is None else previous,
        round_id=round_id,
        previous_round_id="01" if previous is not None else "",
    )


class ModelTrackingTests(unittest.TestCase):
    maxDiff = None

    def test_definition_change_and_seed_ignored(self) -> None:
        changed = BASE.replace("max_depth=3", "max_depth=5").replace(
            "learning_rate=0.06", "learning_rate=0.04"
        )
        result = analyze({"src/train.py": changed}, {"src/train.py": BASE})
        events = result["events"]
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["type"], "model_definition_changed")
        self.assertEqual(event["model"], "HistGradientBoostingClassifier")
        self.assertEqual(event["path"], "src/train.py")
        self.assertEqual(
            sorted(item["parameter"] for item in event["changed_params"]),
            ["learning_rate", "max_depth"],
        )
        self.assertEqual(event["certainty"], "static_candidate")
        self.assertEqual(event["source"], "python_ast")
        # random_state parameter resolution is unchanged; seed-only changes do
        # not become model-definition events.
        numeric_seed = BASE.replace("random_state=SEED", "random_state=5")
        seed_only = numeric_seed.replace("random_state=5", "random_state=6")
        seeded = analyze({"src/train.py": seed_only}, {"src/train.py": numeric_seed})
        self.assertEqual(seeded["events"], [])
        self.assertTrue(
            any(
                item.get("kind") == "model_dynamic_or_seed_parameter_only"
                for item in seeded["uncertainties"]
            )
        )

    def test_formatting_only_change_has_no_model_events(self) -> None:
        reformatted = BASE.replace("model.fit(X, y)", "model.fit(\n    X,\n    y,\n)")
        reformatted = reformatted.replace(
            "risk = model.predict_proba(X)", "risk = model.predict_proba(\n    X,\n)"
        )
        result = analyze({"src/train.py": reformatted}, {"src/train.py": BASE})
        self.assertEqual(result["events"], [])
        self.assertEqual(result["suppressed_call_changes"], [])

    def test_replacement_suppresses_call_class_changes(self) -> None:
        replaced = BASE.replace(
            "from sklearn.ensemble import HistGradientBoostingClassifier",
            "from sklearn.svm import SVC",
        ).replace(
            "primary = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.06, random_state=SEED)",
            'primary = SVC(probability=True, C=2.0, random_state=SEED)',
        )
        result = analyze({"src/train.py": replaced}, {"src/train.py": BASE})
        types = [event["type"] for event in result["events"]]
        self.assertEqual(types.count("model_replaced"), 1)
        self.assertNotIn("model_call_changed", types)
        replacement = next(
            event for event in result["events"] if event["type"] == "model_replaced"
        )
        self.assertEqual(replacement["model"], "SVC")
        self.assertEqual(replacement["previous_model"], "HistGradientBoostingClassifier")
        self.assertIn("primary", replacement["variables"])
        self.assertEqual(len(result["suppressed_call_changes"]), 2)
        self.assertEqual(
            sorted(item["call"] for item in result["suppressed_call_changes"]),
            ["fit", "predict"],
        )

    def test_alias_reassignment_is_reported_as_replacement(self) -> None:
        earlier = """\
from sklearn.linear_model import LogisticRegression
from sklearn.svm import SVC
m = LogisticRegression(C=1.0)
m.fit(X, y)
score = m.predict(X)
"""
        later = """\
from sklearn.linear_model import LogisticRegression
from sklearn.svm import SVC
m = LogisticRegression(C=1.0)
m = SVC(C=1.0)
m.fit(X, y)
score = m.predict(X)
"""
        result = analyze({"src/a.py": later}, {"src/a.py": earlier})
        replacement = [
            event for event in result["events"] if event["type"] == "model_replaced"
        ]
        self.assertEqual(len(replacement), 1)
        self.assertEqual(replacement[0]["model"], "SVC")
        self.assertIn("model_variable_reassignment", replacement[0]["basis"])
        self.assertEqual(replacement[0]["locator"], "line=4")

    def test_predict_call_receiver_switch_is_call_changed(self) -> None:
        switched = BASE.replace(
            "risk = model.predict_proba(X)", "risk = baseline.predict_proba(X)"
        )
        result = analyze({"src/train.py": switched}, {"src/train.py": BASE})
        self.assertEqual(
            [event["type"] for event in result["events"]], ["model_call_changed"]
        )
        event = result["events"][0]
        self.assertEqual(event["call"], "predict")
        self.assertEqual(event["model"], "LogisticRegression")
        self.assertEqual(event["previous_model"], "HistGradientBoostingClassifier")
        self.assertEqual(event["receiver"], "baseline")
        self.assertEqual(event["previous_receiver"], "model")
        self.assertEqual(event["locator"], "line=9")
        self.assertIn("不等于该调用实际执行", event["note"])

    def test_model_added_and_removed_files(self) -> None:
        added = analyze({"src/new.py": BASE}, {"src/train.py": BASE})
        added_types = [event["type"] for event in added["events"]]
        self.assertIn("model_added", added_types)
        removed = analyze({"src/train.py": BASE}, {"src/new.py": BASE})
        removed_types = [event["type"] for event in removed["events"]]
        self.assertIn("model_removed", removed_types)

    def test_baseline_inventory_without_added_events(self) -> None:
        result = analyze({"src/train.py": BASE})
        self.assertEqual(result["events"], [])
        self.assertEqual(len(result["defined_models"]), 2)
        self.assertEqual(len(result["called_models"]), 1)
        self.assertEqual(len(result["training_calls"]), 1)
        self.assertEqual(len(result["prediction_calls"]), 1)
        self.assertFalse(result["execution"]["confirmed"])
        self.assertEqual(result["execution"]["reason"], "static_analysis_only")

    def test_syntax_error_keeps_uncertainty_and_no_events(self) -> None:
        broken = BASE + "\ndef broken(:\n"
        result = analyze({"src/train.py": broken}, {"src/train.py": BASE})
        self.assertEqual(result["events"], [])
        self.assertTrue(
            any(
                item.get("kind") == "model_analysis_unavailable"
                for item in result["uncertainties"]
            )
        )
        self.assertTrue(result["files"][0]["ok"] is False)
        self.assertIsNotNone(result["files"][0]["syntax_error"])

    def test_dynamic_constructs_stay_unresolved(self) -> None:
        dynamic = """\
from sklearn.svm import SVC
name = "SVC"
cls = getattr(__import__("sklearn.svm"), name)
model = cls(C=1.0)
model.fit(X, y)
"""
        result = analyze({"src/dyn.py": dynamic})
        self.assertTrue(result["unresolved"])
        self.assertTrue(result["uncertainties"])
        self.assertFalse(result["execution"]["confirmed"])
        kinds = {item.get("kind") for item in result["unresolved"]}
        self.assertIn("dynamic_getattr", kinds)
        self.assertIn("dynamic_import", kinds)
        self.assertIn("receiver_not_resolved", kinds)

    def test_modern_sklearn_classes_are_not_keyword_only(self) -> None:
        earlier = """\
from sklearn.ensemble import HistGradientBoostingClassifier
est = HistGradientBoostingClassifier(max_depth=2)
est.fit(X, y)
"""
        later = earlier.replace("max_depth=2", "max_depth=6")
        result = analyze({"src/m.py": later}, {"src/m.py": earlier})
        self.assertEqual(
            [event["type"] for event in result["events"]], ["model_definition_changed"]
        )
        self.assertEqual(result["events"][0]["model"], "HistGradientBoostingClassifier")

    def test_plain_business_classes_are_not_models(self) -> None:
        source = """\
class Model:
    def fit(self, x, y):
        return self

m = Model()
m.fit(1, 2)
"""
        result = analyze({"src/business.py": source})
        self.assertEqual(result["defined_models"], [])
        self.assertEqual(result["called_models"], [])
        self.assertEqual(result["events"], [])

    def test_caps_and_json_safety(self) -> None:
        result = analyze_python_models(
            {
                f"src/m{i}.py": BASE
                for i in range(5)
            },
            previous_sources={f"src/m{i}.py": BASE for i in range(5)},
            round_id="02",
            previous_round_id="01",
            max_files=2,
            max_events=0,
        )
        self.assertEqual(result["files_analyzed"], 2)
        self.assertEqual(result["files_total"], 5)
        self.assertEqual(result["events"], [])
        self.assertGreaterEqual(result["events_omitted"], 0)
        self.assertEqual(result["version"], MODEL_TRACKING_VERSION)
        json.dumps(result, ensure_ascii=False, allow_nan=False)
        bad = analyze_python_models(
            {"src/m.py": "from sklearn.svm import SVC\nm = SVC()\n"}
        )
        json.dumps(bad, ensure_ascii=False, allow_nan=False)
        self.assertEqual(bad["execution"]["confirmed"], False)
        self.assertEqual(bad["python_static_version"], "0.1")

    def test_inputs_are_not_mutated(self) -> None:
        current = {"src/train.py": BASE}
        previous = {"src/train.py": BASE.replace("max_depth=3", "max_depth=4")}
        before = json.dumps([current, previous], sort_keys=True)
        analyze_python_models(
            current,
            previous_sources=previous,
            round_id="02",
            previous_round_id="01",
        )
        self.assertEqual(json.dumps([current, previous], sort_keys=True), before)

    def test_no_execution_of_source(self) -> None:
        marker = "this_name_must_not_be_defined_by_model_tracking"
        source = (
            "import pathlib\n"
            "pathlib.Path('should_not_be_created.txt').write_text('x')\n"
            "from sklearn.svm import SVC\n"
            "m = SVC()\n"
        )
        tree = ast.parse(source)
        self.assertIsNotNone(tree)
        result = analyze({"src/side_effect.py": source})
        self.assertEqual(result["events"], [])
        self.assertFalse(result["execution"]["confirmed"])
        self.assertNotIn(marker, globals())


if __name__ == "__main__":
    unittest.main()
