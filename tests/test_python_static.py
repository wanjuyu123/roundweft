"""Tests for static Python AST analysis of model definitions and calls.

The analyzer must stay purely syntactic: tests include side-effectful source
that would create a file, raise, or import a missing module if executed.
"""

import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from roundweft.python_static import (
    ANALYSIS_VERSION,
    PREDICTION_METHODS,
    TRAINING_METHODS,
    analyze_python_source,
)


def source(text: str) -> str:
    """Dedent a test source and remove the leading newline so line 1 is code."""
    return textwrap.dedent(text).lstrip("\n")


def line_of(text: str, fragment: str, occurrence: int = 1) -> int:
    hits = [index for index, line in enumerate(text.splitlines(), 1) if fragment in line]
    if len(hits) < occurrence:
        raise AssertionError(f"fragment {fragment!r} not found in source")
    return hits[occurrence - 1]


def by_class(entries, class_name):
    return [entry for entry in entries if entry.get("class") == class_name]


def uncertainty_codes(result):
    return [
        item["code"]
        for item in result["uncertainties"]
        if item["code"] != "static_analysis_only"
    ]


def unresolved_reason_lines(result):
    return [(item["reason"], item["line"]) for item in result["unresolved"]]


class PythonStaticContractTests(unittest.TestCase):
    def test_empty_source_contract(self):
        result = analyze_python_source("")
        self.assertEqual(result["version"], ANALYSIS_VERSION)
        self.assertEqual(ANALYSIS_VERSION, "0.1")
        self.assertTrue(result["ok"])
        self.assertIsNone(result["syntax_error"])
        self.assertIsNone(result["error"])
        self.assertEqual(
            result["execution"], {"confirmed": False, "reason": "static_analysis_only"}
        )
        self.assertIn("static_analysis_only", [u["code"] for u in result["uncertainties"]])
        for key in (
            "imports",
            "aliases",
            "model_instantiations",
            "defined_models",
            "called_models",
            "training_calls",
            "prediction_calls",
            "reassignments",
            "unresolved",
        ):
            self.assertEqual(result[key], [], key)
        json.dumps(result, allow_nan=False, ensure_ascii=False)

    def test_comments_only_and_path_echo(self):
        result = analyze_python_source("# only a comment\n", path="analysis/sample.py")
        self.assertTrue(result["ok"])
        self.assertEqual(result["path"], "analysis/sample.py")
        self.assertEqual(result["defined_models"], [])
        self.assertEqual(result["limits"]["source_chars"], len("# only a comment\n"))

    def test_invalid_argument_validation(self):
        with self.assertRaises(TypeError):
            analyze_python_source(b"x = 1")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            analyze_python_source("x = 1", max_nodes=0)
        with self.assertRaises(TypeError):
            analyze_python_source("x = 1", max_nodes=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            analyze_python_source("x = 1", max_chars=0)
        with self.assertRaises(TypeError):
            analyze_python_source("x = 1", max_chars="10")  # type: ignore[arg-type]

    def test_method_sets_are_documented(self):
        self.assertTrue({"fit", "partial_fit", "fit_transform"} <= TRAINING_METHODS)
        self.assertTrue(
            {"predict", "predict_proba", "decision_function", "score", "evaluate"}
            <= PREDICTION_METHODS
        )
        self.assertNotIn("transform", TRAINING_METHODS)
        self.assertNotIn("train", TRAINING_METHODS)


class BasicModelDetectionTests(unittest.TestCase):
    def test_direct_instantiation_fit_predict_and_params(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            n = 10
            m = RandomForestClassifier(n_estimators=100, max_depth=n, random_state=42)
            m.fit(X, y)
            m.predict(X)
            m.predict_proba(X)
            """
        )
        result = analyze_python_source(code)
        self.assertTrue(result["ok"])
        instantiation = result["model_instantiations"][0]
        self.assertEqual(instantiation["id"], "model-1")
        self.assertEqual(instantiation["class"], "RandomForestClassifier")
        self.assertEqual(
            instantiation["qualified_name"], "sklearn.ensemble.RandomForestClassifier"
        )
        self.assertEqual(instantiation["variable"], "m")
        self.assertEqual(instantiation["line"], line_of(code, "m = RandomForestClassifier"))
        self.assertEqual(
            instantiation["locator"], f"line={line_of(code, 'm = RandomForestClassifier')}"
        )
        self.assertEqual(instantiation["scope"], "module")
        self.assertEqual(instantiation["scope_kind"], "module")
        self.assertEqual(instantiation["role"], "estimator")
        self.assertTrue(instantiation["defined"])
        self.assertEqual(instantiation["params"]["n_estimators"], 100)
        self.assertEqual(instantiation["params"]["random_state"], 42)
        self.assertEqual(instantiation["params"]["max_depth"], "<expr>")
        self.assertTrue(instantiation["dynamic"])
        detection = instantiation["detection"]
        self.assertEqual(detection["package"], "sklearn")
        self.assertEqual(detection["module"], "sklearn.ensemble")
        self.assertEqual(detection["rule"], "known_class")
        self.assertTrue(any("known scikit-learn" in reason for reason in detection["reasons"]))
        self.assertEqual([model["class"] for model in result["defined_models"]], ["RandomForestClassifier"])

        fit_line = line_of(code, "m.fit(X, y)")
        predict_line = line_of(code, "m.predict(X)")
        proba_line = line_of(code, "m.predict_proba(X)")
        training = result["training_calls"]
        self.assertEqual(len(training), 1)
        self.assertEqual(training[0]["method"], "fit")
        self.assertEqual(training[0]["kind"], "training")
        self.assertEqual(training[0]["line"], fit_line)
        self.assertEqual(training[0]["locator"], f"line={fit_line}")
        self.assertEqual(training[0]["receiver"], "m")
        self.assertEqual(training[0]["variable"], "m")
        self.assertEqual(training[0]["resolution"], "direct")
        self.assertEqual(training[0]["confidence"], "static")
        self.assertEqual(training[0]["model_id"], "model-1")

        prediction = result["prediction_calls"]
        self.assertEqual([call["method"] for call in prediction], ["predict", "predict_proba"])
        self.assertEqual([call["line"] for call in prediction], [predict_line, proba_line])
        self.assertEqual([call["locator"] for call in prediction], [f"line={predict_line}", f"line={proba_line}"])
        called = result["called_models"][0]
        self.assertEqual(called["id"], "model-1")
        self.assertEqual(called["training_methods"], ["fit"])
        self.assertEqual(called["prediction_methods"], ["predict", "predict_proba"])
        self.assertEqual(called["training_call_count"], 1)
        self.assertEqual(called["prediction_call_count"], 2)
        self.assertTrue(called["direct_call"])
        self.assertFalse(called["inferred_call"])

    def test_detection_uses_provenance_and_known_classes(self):
        code = source(
            """
            from sklearn.linear_model import LogisticRegression
            from sklearn.svm import SVC
            from sklearn.ensemble import FancyClassifier
            from sklearn.preprocessing import StandardScaler
            from sklearn.metrics import accuracy_score
            lr = LogisticRegression()
            svc = SVC()
            fancy = FancyClassifier()
            scaler = StandardScaler()
            score = accuracy_score(y, yhat)
            """
        )
        result = analyze_python_source(code)
        self.assertTrue(result["ok"])
        by_name = {entry["class"]: entry for entry in result["model_instantiations"]}
        self.assertEqual(
            set(by_name),
            {"LogisticRegression", "SVC", "FancyClassifier", "StandardScaler"},
        )
        # LogisticRegression has no *Classifier/*Regressor suffix: it is found
        # through the known scikit-learn registry.
        self.assertEqual(by_name["LogisticRegression"]["detection"]["rule"], "known_class")
        self.assertEqual(by_name["LogisticRegression"]["role"], "estimator")
        # A class-name pattern inside an ML package is also recognised, with a
        # recorded pattern rule rather than a keyword match.
        self.assertEqual(by_name["FancyClassifier"]["detection"]["rule"], "framework_class_pattern")
        self.assertTrue(
            any("*Classifier" in reason for reason in by_name["FancyClassifier"]["detection"]["reasons"])
        )
        self.assertEqual(by_name["SVC"]["role"], "estimator")
        self.assertEqual(by_name["StandardScaler"]["role"], "transformer")
        self.assertFalse(by_name["StandardScaler"]["defined"])
        self.assertEqual(
            sorted(entry["class"] for entry in result["defined_models"]),
            ["FancyClassifier", "LogisticRegression", "SVC"],
        )
        # accuracy_score is a metric function, not a model.
        self.assertNotIn("accuracy_score", by_name)
        self.assertEqual(result["training_calls"], [])
        self.assertEqual(result["unresolved"], [])

    def test_ordinary_business_classes_are_not_models(self):
        code = source(
            """
            class Customer:
                def fit(self, data):
                    return self
                def predict(self, data):
                    return []
            class Model:
                def fit(self, X, y):
                    pass
            customer = Customer()
            customer.fit([1])
            customer.predict([1])
            local_model = Model()
            local_model.fit(X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertTrue(result["ok"])
        self.assertEqual(result["model_instantiations"], [])
        self.assertEqual(result["defined_models"], [])
        self.assertEqual(result["called_models"], [])
        self.assertEqual(result["training_calls"], [])
        self.assertEqual(result["prediction_calls"], [])
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(uncertainty_codes(result), [])

    def test_unknown_package_class_is_not_guessed_from_name(self):
        code = source(
            """
            from mylib import RandomForestClassifier
            rf = RandomForestClassifier()
            rf.fit(X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertTrue(result["ok"])
        self.assertEqual(result["model_instantiations"], [])
        self.assertEqual(result["defined_models"], [])
        self.assertEqual(result["called_models"], [])
        self.assertEqual(result["training_calls"], [])
        # The receiver is unknown, so the call is a static caveat, not a model call.
        self.assertIn(
            ("receiver_not_resolved", line_of(code, "rf.fit")),
            unresolved_reason_lines(result),
        )

    def test_model_instantiations_require_assignment_for_defined_models(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            print(RandomForestClassifier())
            RandomForestClassifier().fit(X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertTrue(result["ok"])
        self.assertEqual(result["defined_models"], [])
        self.assertEqual(len(result["model_instantiations"]), 2)
        self.assertTrue(all(not entry["defined"] for entry in result["model_instantiations"]))
        self.assertEqual(result["training_calls"][0]["class"], "RandomForestClassifier")
        self.assertEqual(result["training_calls"][0]["resolution"], "direct")
        self.assertEqual(result["called_models"][0]["defined"], False)
        self.assertEqual(result["unresolved"], [])

    def test_chained_fit_assignment_marks_model_defined(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            m = RandomForestClassifier().fit(X, y)
            m.predict(X)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual([entry["class"] for entry in result["defined_models"]], ["RandomForestClassifier"])
        self.assertEqual(result["model_instantiations"][0]["variable"], None)
        self.assertEqual(result["model_instantiations"][0]["bindings"], ["m"])
        self.assertEqual(result["training_calls"][0]["method"], "fit")
        self.assertEqual(result["prediction_calls"][0]["resolution"], "fit_result")
        self.assertEqual(result["prediction_calls"][0]["model_id"], "model-1")
        self.assertEqual(result["unresolved"], [])

    def test_fitted_result_and_statsmodels_formula_factory(self):
        sklearn_code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            m = RandomForestClassifier()
            fitted = m.fit(X, y)
            fitted.predict(X)
            fitted.score(X, y)
            """
        )
        result = analyze_python_source(sklearn_code)
        self.assertEqual(
            [call["resolution"] for call in result["prediction_calls"]],
            ["fit_result", "fit_result"],
        )
        self.assertEqual(
            [call["method"] for call in result["prediction_calls"]],
            ["predict", "score"],
        )
        fit_result_alias = [a for a in result["aliases"] if a["kind"] == "fit_result"]
        self.assertEqual(len(fit_result_alias), 1)
        self.assertEqual(fit_result_alias[0]["name"], "fitted")
        self.assertEqual(fit_result_alias[0]["model_id"], "model-1")
        self.assertEqual(result["unresolved"], [])

        stats_code = source(
            """
            import statsmodels.formula.api as smf
            res = smf.ols("y ~ x", data=df).fit()
            res.predict(X)
            """
        )
        stats = analyze_python_source(stats_code)
        self.assertTrue(stats["ok"])
        instantiation = stats["model_instantiations"][0]
        self.assertEqual(instantiation["class"], "OLS")
        self.assertEqual(instantiation["qualified_name"], "statsmodels.formula.api.ols")
        self.assertEqual(instantiation["role"], "estimator")
        self.assertTrue(instantiation["factory"])
        self.assertEqual(instantiation["detection"]["rule"], "known_factory")
        self.assertEqual(instantiation["detection"]["package"], "statsmodels")
        self.assertEqual(instantiation["bindings"], ["res"])
        self.assertEqual(instantiation["positional_args"][0], "y ~ x")
        self.assertTrue(instantiation["dynamic"])
        self.assertEqual(stats["training_calls"][0]["method"], "fit")
        self.assertEqual(stats["training_calls"][0]["line"], line_of(stats_code, "smf.ols"))
        self.assertEqual(stats["prediction_calls"][0]["method"], "predict")
        self.assertEqual(stats["prediction_calls"][0]["resolution"], "fit_result")
        self.assertEqual(stats["called_models"][0]["class"], "OLS")
        self.assertEqual(stats["called_models"][0]["prediction_methods"], ["predict"])
        self.assertIn("import_module", [a["kind"] for a in stats["aliases"]])
        self.assertEqual(stats["unresolved"], [])

    def test_transformers_classmethod_factory(self):
        code = source(
            """
            from transformers import AutoModelForSequenceClassification
            m = AutoModelForSequenceClassification.from_pretrained("bert-base-uncased")
            """
        )
        result = analyze_python_source(code)
        self.assertTrue(result["ok"])
        instantiation = result["model_instantiations"][0]
        self.assertEqual(instantiation["class"], "AutoModelForSequenceClassification")
        self.assertEqual(
            instantiation["qualified_name"],
            "transformers.AutoModelForSequenceClassification",
        )
        self.assertTrue(instantiation["factory"])
        self.assertEqual(instantiation["detection"]["rule"], "known_class_method_factory")
        self.assertEqual(instantiation["detection"]["package"], "transformers")
        self.assertEqual(instantiation["variable"], "m")
        self.assertEqual([model["class"] for model in result["defined_models"]], ["AutoModelForSequenceClassification"])
        self.assertEqual(result["unresolved"], [])

    def test_method_categories(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            m = RandomForestClassifier()
            m.partial_fit(X, y)
            m.fit_transform(X)
            m.fit_predict(X)
            m.decision_function(X)
            m.predict_proba(X)
            m.predict_log_proba(X)
            m.transform(X)
            m.get_params()
            m.score(X, y)
            m.evaluate(X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(
            [call["method"] for call in result["training_calls"]],
            ["partial_fit", "fit_transform", "fit_predict"],
        )
        self.assertEqual(
            [call["method"] for call in result["prediction_calls"]],
            ["decision_function", "predict_proba", "predict_log_proba", "score", "evaluate"],
        )
        self.assertEqual(result["unresolved"], [])


class AliasAttributeScopeTests(unittest.TestCase):
    def test_import_aliases_and_module_attribute_chains(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier as RF
            import sklearn.ensemble as skl
            import sklearn
            from sklearn import ensemble
            a = RF()
            b = skl.RandomForestClassifier()
            c = sklearn.ensemble.RandomForestClassifier()
            d = ensemble.RandomForestClassifier()
            Clf = RF
            e = Clf()
            """
        )
        result = analyze_python_source(code)
        self.assertTrue(result["ok"])
        self.assertEqual(
            [entry["class"] for entry in result["defined_models"]],
            ["RandomForestClassifier"] * 5,
        )
        self.assertTrue(
            all(
                entry["qualified_name"] == "sklearn.ensemble.RandomForestClassifier"
                for entry in result["defined_models"]
            )
        )
        self.assertTrue(all(entry["detection"]["rule"] == "known_class" for entry in result["defined_models"]))
        imports = {entry["bound_name"]: entry for entry in result["imports"]}
        self.assertEqual(imports["RF"]["kind"], "from")
        self.assertEqual(imports["RF"]["module"], "sklearn.ensemble")
        self.assertEqual(imports["RF"]["name"], "RandomForestClassifier")
        self.assertEqual(imports["RF"]["alias"], "RF")
        self.assertEqual(imports["RF"]["target"], "sklearn.ensemble.RandomForestClassifier")
        self.assertEqual(imports["RF"]["line"], line_of(code, "import RandomForestClassifier as RF"))
        self.assertEqual(imports["skl"]["kind"], "import")
        self.assertEqual(imports["skl"]["target"], "sklearn.ensemble")
        self.assertEqual(imports["skl"]["alias"], "skl")
        self.assertEqual(imports["sklearn"]["target"], "sklearn")
        self.assertIsNone(imports["sklearn"]["alias"])
        self.assertEqual(imports["ensemble"]["target"], "sklearn.ensemble")
        alias_map = {(entry["kind"], entry["name"]): entry for entry in result["aliases"]}
        self.assertEqual(alias_map[("import_symbol", "RF")]["target"], "sklearn.ensemble.RandomForestClassifier")
        self.assertEqual(alias_map[("import_module", "skl")]["target"], "sklearn.ensemble")
        self.assertEqual(alias_map[("import_module", "skl")]["target_kind"], "module")
        self.assertEqual(alias_map[("import_symbol", "Clf")]["target"], "sklearn.ensemble.RandomForestClassifier")
        self.assertIsNone(alias_map[("import_symbol", "RF")]["model_id"])
        self.assertEqual(result["unresolved"], [])

    def test_variable_alias_survives_reassignment(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.linear_model import LogisticRegression
            m = RandomForestClassifier()
            a = m
            m = LogisticRegression()
            m.fit(X, y)
            a.predict(X)
            """
        )
        result = analyze_python_source(code)
        models = by_class(result["model_instantiations"], "RandomForestClassifier")
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["bindings"], ["m", "a"])
        self.assertEqual([call["class"] for call in result["training_calls"]], ["LogisticRegression"])
        self.assertEqual(result["training_calls"][0]["line"], line_of(code, "m.fit(X, y)"))
        prediction = result["prediction_calls"][0]
        self.assertEqual(prediction["class"], "RandomForestClassifier")
        self.assertEqual(prediction["receiver"], "a")
        self.assertEqual(prediction["resolution"], "alias")
        reassignment = result["reassignments"][0]
        self.assertEqual(reassignment["kind"], "different_model_class")
        self.assertEqual(reassignment["variable"], "m")
        self.assertEqual(reassignment["previous_class"], "RandomForestClassifier")
        self.assertEqual(reassignment["new_class"], "LogisticRegression")
        self.assertEqual(reassignment["line"], line_of(code, "m = LogisticRegression"))
        self.assertEqual(reassignment["previous_model_id"], models[0]["id"])
        alias = next(a for a in result["aliases"] if a["kind"] == "variable" and a["name"] == "a")
        self.assertEqual(alias["model_id"], models[0]["id"])
        self.assertEqual(alias["source"], "m")
        self.assertEqual(alias["target"], "sklearn.ensemble.RandomForestClassifier")
        rf_called = next(
            entry
            for entry in result["called_models"]
            if entry["class"] == "RandomForestClassifier"
        )
        self.assertIn("alias", rf_called["call_resolutions"])
        self.assertEqual(result["unresolved"], [])

    def test_self_attribute_definition_training_and_prediction(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            class Trainer:
                def __init__(self):
                    self.model = RandomForestClassifier()
                def fit(self, X, y):
                    self.model.fit(X, y)
                def predict(self, X):
                    return self.model.predict(X)
            """
        )
        result = analyze_python_source(code)
        instantiation = result["model_instantiations"][0]
        self.assertEqual(instantiation["variable"], "self.model")
        self.assertEqual(instantiation["scope"], "function:Trainer.__init__")
        self.assertEqual(instantiation["line"], line_of(code, "self.model = RandomForestClassifier()"))
        self.assertEqual(instantiation["bindings"], ["self.model"])
        alias = result["aliases"][0]
        self.assertEqual(alias["kind"], "attribute_definition")
        self.assertEqual(alias["name"], "self.model")
        self.assertEqual(alias["model_id"], "model-1")
        self.assertEqual(alias["line"], instantiation["line"])
        training = result["training_calls"][0]
        self.assertEqual(training["method"], "fit")
        self.assertEqual(training["line"], line_of(code, "self.model.fit(X, y)"))
        self.assertEqual(training["receiver"], "self.model")
        self.assertEqual(training["scope"], "function:Trainer.fit")
        self.assertEqual(training["resolution"], "attribute")
        prediction = result["prediction_calls"][0]
        self.assertEqual(prediction["method"], "predict")
        self.assertEqual(prediction["line"], line_of(code, "self.model.predict(X)"))
        self.assertEqual(prediction["scope"], "function:Trainer.predict")
        self.assertEqual(prediction["resolution"], "attribute")
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(uncertainty_codes(result), [])

    def test_self_attribute_alias_and_reassignment_across_methods(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.linear_model import LogisticRegression
            class Trainer:
                def __init__(self):
                    self.model = RandomForestClassifier()
                def swap(self):
                    self.model = LogisticRegression()
                    self.model.fit(X, y)
                def predict(self, X):
                    return self.model.predict(X)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(
            [entry["class"] for entry in result["defined_models"]],
            ["RandomForestClassifier", "LogisticRegression"],
        )
        reassignment = result["reassignments"][0]
        self.assertEqual(reassignment["kind"], "different_model_class")
        self.assertEqual(reassignment["variable"], "self.model")
        self.assertEqual(reassignment["scope"], "function:Trainer.swap")
        self.assertEqual(reassignment["line"], line_of(code, "self.model = LogisticRegression"))
        self.assertEqual(reassignment["previous_class"], "RandomForestClassifier")
        self.assertEqual(reassignment["new_class"], "LogisticRegression")
        training = result["training_calls"][0]
        self.assertEqual(training["class"], "LogisticRegression")
        self.assertEqual(training["line"], line_of(code, "self.model.fit(X, y)"))
        prediction = result["prediction_calls"][0]
        self.assertEqual(prediction["class"], "LogisticRegression")
        self.assertEqual(prediction["line"], line_of(code, "self.model.predict(X)"))
        self.assertEqual(prediction["resolution"], "attribute")
        self.assertEqual(result["unresolved"], [])

    def test_instance_attribute_alias_and_override(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.linear_model import LogisticRegression
            class Holder:
                pass
            h = Holder()
            h.model = RandomForestClassifier()
            h.model.fit(X, y)
            m = h.model
            m.predict(X)
            h.model = LogisticRegression()
            h.model.fit(X, y)
            """
        )
        result = analyze_python_source(code)
        defined = result["defined_models"]
        self.assertEqual(
            [entry["class"] for entry in defined],
            ["RandomForestClassifier", "LogisticRegression"],
        )
        first = by_class(result["model_instantiations"], "RandomForestClassifier")[0]
        self.assertEqual(first["variable"], "h.model")
        self.assertEqual(first["bindings"], ["h.model", "m"])
        training = result["training_calls"]
        self.assertEqual([call["class"] for call in training], ["RandomForestClassifier", "LogisticRegression"])
        self.assertEqual(training[0]["line"], line_of(code, "h.model.fit(X, y)"))
        self.assertEqual(training[1]["line"], line_of(code, "h.model.fit(X, y)", 2))
        prediction = result["prediction_calls"][0]
        self.assertEqual(prediction["class"], "RandomForestClassifier")
        self.assertEqual(prediction["resolution"], "alias")
        reassignment = result["reassignments"][0]
        self.assertEqual(reassignment["kind"], "different_model_class")
        self.assertEqual(reassignment["variable"], "h.model")
        self.assertEqual(reassignment["line"], line_of(code, "h.model = LogisticRegression"))
        self.assertEqual(result["unresolved"], [])

    def test_class_body_attribute_and_inherited_self_attribute(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            class Config:
                model = RandomForestClassifier()
            cfg = Config()
            cfg.model.fit(X, y)
            class Base:
                def __init__(self):
                    self.inner = RandomForestClassifier()
            class Child(Base):
                def predict(self, X):
                    return self.inner.predict(X)
            child = Child()
            child.predict(X)
            """
        )
        result = analyze_python_source(code)
        self.assertTrue(result["ok"])
        config_model = result["model_instantiations"][0]
        self.assertEqual(config_model["class"], "RandomForestClassifier")
        self.assertEqual(config_model["variable"], "model")
        self.assertEqual(config_model["scope"], "class:Config")
        self.assertEqual(config_model["line"], line_of(code, "model = RandomForestClassifier()"))
        training = result["training_calls"][0]
        self.assertEqual(training["receiver"], "cfg.model")
        self.assertEqual(training["resolution"], "attribute")
        self.assertEqual(training["line"], line_of(code, "cfg.model.fit(X, y)"))
        base_model = by_class(result["model_instantiations"], "RandomForestClassifier")[1]
        self.assertEqual(base_model["variable"], "self.inner")
        self.assertEqual(base_model["scope"], "function:Base.__init__")
        prediction = result["prediction_calls"][0]
        self.assertEqual(prediction["class"], "RandomForestClassifier")
        self.assertEqual(prediction["line"], line_of(code, "return self.inner.predict(X)"))
        self.assertEqual(prediction["scope"], "function:Child.predict")
        self.assertEqual(prediction["resolution"], "attribute")
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(uncertainty_codes(result), [])

    def test_scopes_isolate_shadowing_without_reassignments(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.linear_model import LogisticRegression
            m = RandomForestClassifier()
            def local_override():
                m = LogisticRegression()
                m.fit(X, y)
            def use_global():
                m.predict(X)
            m.predict(X)
            """
        )
        result = analyze_python_source(code)
        defined = result["defined_models"]
        self.assertEqual(
            [(entry["class"], entry["scope"], entry["variable"]) for entry in defined],
            [
                ("RandomForestClassifier", "module", "m"),
                ("LogisticRegression", "function:local_override", "m"),
            ],
        )
        self.assertEqual(result["reassignments"], [])
        self.assertEqual(result["unresolved"], [])
        training = result["training_calls"]
        self.assertEqual(len(training), 1)
        self.assertEqual(training[0]["class"], "LogisticRegression")
        self.assertEqual(training[0]["scope"], "function:local_override")
        self.assertEqual(training[0]["line"], line_of(code, "m.fit(X, y)"))
        predictions = result["prediction_calls"]
        self.assertEqual([call["class"] for call in predictions], ["RandomForestClassifier", "RandomForestClassifier"])
        self.assertEqual([call["scope"] for call in predictions], ["function:use_global", "module"])
        self.assertEqual([call["line"] for call in predictions], [line_of(code, "m.predict(X)"), line_of(code, "m.predict(X)", 2)])
        self.assertEqual([call["resolution"] for call in predictions], ["direct", "direct"])

    def test_function_local_model_does_not_leak(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            def f():
                m = RandomForestClassifier()
                m.fit(X, y)
            def g():
                m.predict(X)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual([entry["class"] for entry in result["defined_models"]], ["RandomForestClassifier"])
        self.assertEqual(result["defined_models"][0]["scope"], "function:f")
        self.assertEqual([call["class"] for call in result["training_calls"]], ["RandomForestClassifier"])
        self.assertEqual(result["prediction_calls"], [])
        self.assertEqual(
            unresolved_reason_lines(result),
            [("receiver_not_resolved", line_of(code, "m.predict(X)"))],
        )

    def test_function_reads_module_model_defined_later(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            def use():
                model.predict(X)
            model = RandomForestClassifier()
            model.fit(X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual([entry["class"] for entry in result["defined_models"]], ["RandomForestClassifier"])
        prediction = result["prediction_calls"][0]
        self.assertEqual(prediction["line"], line_of(code, "model.predict(X)"))
        self.assertEqual(prediction["scope"], "function:use")
        self.assertEqual(prediction["model_id"], result["model_instantiations"][0]["id"])
        self.assertEqual(result["training_calls"][0]["line"], line_of(code, "model.fit(X, y)"))
        self.assertEqual(result["unresolved"], [])

    def test_reassignment_different_class_switches_calls(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.linear_model import LogisticRegression
            m = RandomForestClassifier()
            m.fit(X, y)
            m = LogisticRegression()
            m.predict(X)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual([entry["class"] for entry in result["defined_models"]], ["RandomForestClassifier", "LogisticRegression"])
        reassignment = result["reassignments"][0]
        self.assertEqual(reassignment["kind"], "different_model_class")
        self.assertEqual(reassignment["line"], line_of(code, "m = LogisticRegression"))
        self.assertEqual(reassignment["previous_class"], "RandomForestClassifier")
        self.assertEqual(reassignment["new_class"], "LogisticRegression")
        self.assertEqual(
            [(call["class"], call["method"]) for call in result["training_calls"]],
            [("RandomForestClassifier", "fit")],
        )
        self.assertEqual(
            [(call["class"], call["method"]) for call in result["prediction_calls"]],
            [("LogisticRegression", "predict")],
        )
        self.assertEqual(result["unresolved"], [])

    def test_same_class_reinstantiation_and_non_model_replacement(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            m = RandomForestClassifier()
            m = RandomForestClassifier()
            m.fit(X, y)
            m = None
            m.fit(X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(
            [item["kind"] for item in result["reassignments"]],
            ["same_model_class", "model_replaced_by_non_model"],
        )
        self.assertEqual([item["line"] for item in result["reassignments"]], [3, 5])
        self.assertEqual(result["reassignments"][1]["new_class"], None)
        self.assertEqual(result["reassignments"][1]["new_kind"], "non_model")
        self.assertEqual(len(result["training_calls"]), 1)
        self.assertEqual(result["training_calls"][0]["line"], 4)
        self.assertEqual(result["training_calls"][0]["model_id"], "model-2")
        self.assertEqual([entry["id"] for entry in result["called_models"]], ["model-2"])
        self.assertEqual(result["unresolved"], [])


class FrameworkAndWrapperTests(unittest.TestCase):
    def test_pytorch_layers_wrapper_and_local_module_subclass(self):
        code = source(
            """
            import torch.nn as nn
            layer = nn.Linear(10, 2)
            seq = nn.Sequential(nn.Linear(10, 16), nn.ReLU(), nn.Linear(16, 2))
            class Net(nn.Module):
                def __init__(self):
                    super().__init__()
                    self.fc = nn.Linear(10, 2)
            model = Net()
            """
        )
        result = analyze_python_source(code)
        self.assertTrue(result["ok"])
        instantiations = result["model_instantiations"]
        roles = {entry["id"]: entry["role"] for entry in instantiations}
        self.assertEqual([entry["class"] for entry in result["defined_models"]], ["Sequential", "Net"])
        layer = instantiations[0]
        self.assertEqual(layer["class"], "Linear")
        self.assertEqual(layer["role"], "layer")
        self.assertEqual(layer["variable"], "layer")
        self.assertFalse(layer["defined"])
        sequential = by_class(instantiations, "Sequential")[0]
        self.assertEqual(sequential["role"], "wrapper")
        self.assertEqual(sequential["variable"], "seq")
        self.assertTrue(sequential["defined"])
        self.assertEqual(
            [child["ref"] for child in sequential["children"]],
            ["layers[0]", "layers[1]", "layers[2]"],
        )
        net = by_class(instantiations, "Net")[0]
        self.assertEqual(net["role"], "estimator")
        self.assertEqual(net["detection"]["rule"], "local_ml_subclass")
        self.assertIn("torch.nn.Module", net["detection"]["base_classes"])
        self.assertTrue(any("torch.nn.Module" in reason for reason in net["detection"]["reasons"]))
        self.assertTrue(all(roles[child["model_id"]] == "layer" for child in sequential["children"]))
        self.assertEqual(result["training_calls"], [])
        self.assertEqual(result["unresolved"], [])

    def test_keras_sequential_layers_and_calls(self):
        code = source(
            """
            import tensorflow as tf
            model = tf.keras.Sequential([tf.keras.layers.Dense(64, activation="relu"), tf.keras.layers.Dense(1)])
            model.compile(optimizer="adam", loss="mse")
            model.fit(X, y, epochs=5)
            model.evaluate(X, y)
            model.predict(X)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual([entry["class"] for entry in result["defined_models"]], ["Sequential"])
        layers = [entry for entry in result["model_instantiations"] if entry["role"] == "layer"]
        self.assertEqual([entry["class"] for entry in layers], ["Dense", "Dense"])
        self.assertTrue(all(not entry["defined"] for entry in layers))
        sequential = by_class(result["model_instantiations"], "Sequential")[0]
        self.assertEqual(sequential["role"], "wrapper")
        self.assertEqual(sequential["detection"]["rule"], "known_class")
        self.assertEqual(sequential["detection"]["module"], "tensorflow.keras")
        self.assertEqual([child["ref"] for child in sequential["children"]], ["layers[0]", "layers[1]"])
        self.assertEqual([call["method"] for call in result["training_calls"]], ["fit"])
        self.assertEqual([call["method"] for call in result["prediction_calls"]], ["evaluate", "predict"])
        self.assertEqual([entry["class"] for entry in result["called_models"]], ["Sequential"])
        self.assertEqual(result["unresolved"], [])

    def test_local_ml_subclasses_and_roles(self):
        code = source(
            """
            import torch.nn as nn
            from sklearn.base import BaseEstimator, ClassifierMixin, TransformerMixin
            class MyNet(nn.Module):
                pass
            class ChildNet(MyNet):
                pass
            class MyEstimator(BaseEstimator, ClassifierMixin):
                pass
            class MyTransformer(BaseEstimator, TransformerMixin):
                pass
            class PlainModel:
                pass
            a = MyNet()
            b = ChildNet()
            c = MyEstimator()
            d = MyTransformer()
            e = PlainModel()
            """
        )
        result = analyze_python_source(code)
        instantiations = result["model_instantiations"]
        self.assertEqual(
            [(entry["class"], entry["role"]) for entry in instantiations],
            [
                ("MyNet", "estimator"),
                ("ChildNet", "estimator"),
                ("MyEstimator", "estimator"),
                ("MyTransformer", "transformer"),
            ],
        )
        self.assertEqual(
            [entry["class"] for entry in result["defined_models"]],
            ["MyNet", "ChildNet", "MyEstimator"],
        )
        self.assertTrue(all(entry["detection"]["rule"] == "local_ml_subclass" for entry in instantiations))
        child = by_class(instantiations, "ChildNet")[0]
        self.assertIn("MyNet", child["detection"]["base_classes"])
        transformer = by_class(instantiations, "MyTransformer")[0]
        self.assertEqual(transformer["role"], "transformer")
        self.assertFalse(transformer["defined"])
        self.assertFalse(any(entry["class"] == "PlainModel" for entry in instantiations))
        self.assertEqual(result["unresolved"], [])

    def test_make_pipeline_propagates_calls_and_roles(self):
        code = source(
            """
            from sklearn.pipeline import make_pipeline
            from sklearn.preprocessing import StandardScaler
            from sklearn.ensemble import RandomForestClassifier
            pipe = make_pipeline(StandardScaler(), RandomForestClassifier())
            pipe.fit(X, y)
            pipe.predict(X)
            """
        )
        result = analyze_python_source(code)
        pipeline = by_class(result["model_instantiations"], "Pipeline")[0]
        scaler = by_class(result["model_instantiations"], "StandardScaler")[0]
        forest = by_class(result["model_instantiations"], "RandomForestClassifier")[0]
        self.assertEqual(pipeline["role"], "wrapper")
        self.assertTrue(pipeline["factory"])
        self.assertEqual(pipeline["detection"]["rule"], "known_factory")
        self.assertEqual(pipeline["variable"], "pipe")
        self.assertEqual(scaler["role"], "transformer")
        self.assertFalse(scaler["defined"])
        self.assertEqual(scaler["container_ref"], "steps[0]")
        self.assertEqual(scaler["container_class"], "Pipeline")
        self.assertEqual(scaler["container_variable"], "pipe")
        self.assertEqual(forest["role"], "estimator")
        self.assertTrue(forest["defined"])
        self.assertEqual(forest["variable"], None)
        self.assertEqual(forest["container_class"], "Pipeline")
        self.assertEqual(forest["container_id"], pipeline["id"])
        self.assertEqual(forest["container_ref"], "steps[1]")
        self.assertEqual(forest["bindings"], [])
        self.assertEqual([child["ref"] for child in pipeline["children"]], ["steps[0]", "steps[1]"])
        self.assertEqual(
            [entry["class"] for entry in result["defined_models"]],
            ["Pipeline", "RandomForestClassifier"],
        )
        # Pipeline is direct; the inner estimator is inferred through composition.
        training = {call["class"]: call for call in result["training_calls"]}
        self.assertEqual(set(training), {"Pipeline", "RandomForestClassifier"})
        self.assertEqual(training["Pipeline"]["resolution"], "direct")
        self.assertEqual(training["RandomForestClassifier"]["resolution"], "wrapper_internal")
        self.assertEqual(training["RandomForestClassifier"]["confidence"], "inferred")
        self.assertEqual(training["RandomForestClassifier"]["line"], line_of(code, "pipe.fit(X, y)"))
        self.assertEqual(training["RandomForestClassifier"]["via"]["kind"], "wrapper_internal")
        self.assertEqual(training["RandomForestClassifier"]["via"]["wrapper_class"], "Pipeline")
        self.assertEqual(training["RandomForestClassifier"]["via"]["wrapper_ref"], "steps[1]")
        prediction = {call["class"]: call for call in result["prediction_calls"]}
        self.assertEqual(set(prediction), {"Pipeline", "RandomForestClassifier"})
        self.assertEqual(prediction["RandomForestClassifier"]["resolution"], "wrapper_internal")
        called = {entry["class"]: entry for entry in result["called_models"]}
        self.assertEqual(set(called), {"Pipeline", "RandomForestClassifier"})
        self.assertTrue(called["Pipeline"]["direct_call"])
        self.assertFalse(called["Pipeline"]["inferred_call"])
        self.assertFalse(called["RandomForestClassifier"]["direct_call"])
        self.assertTrue(called["RandomForestClassifier"]["inferred_call"])
        self.assertEqual(called["RandomForestClassifier"]["training_methods"], ["fit"])
        self.assertEqual(called["RandomForestClassifier"]["prediction_methods"], ["predict"])
        self.assertEqual(result["unresolved"], [])

    def test_pipeline_steps_collection_links_internal_estimators(self):
        code = source(
            """
            from sklearn.pipeline import Pipeline
            from sklearn.preprocessing import StandardScaler
            from sklearn.linear_model import LogisticRegression
            steps = [("scaler", StandardScaler()), ("clf", LogisticRegression())]
            pipe = Pipeline(steps)
            pipe.fit(X, y)
            pipe.predict(X)
            """
        )
        result = analyze_python_source(code)
        pipeline = by_class(result["model_instantiations"], "Pipeline")[0]
        scaler = by_class(result["model_instantiations"], "StandardScaler")[0]
        classifier = by_class(result["model_instantiations"], "LogisticRegression")[0]
        self.assertEqual(pipeline["variable"], "pipe")
        self.assertEqual(classifier["container_id"], pipeline["id"])
        self.assertEqual(classifier["container_ref"], "steps[1][1]")
        self.assertEqual(classifier["bindings"], ["steps[1][1]"])
        self.assertEqual(scaler["container_ref"], "steps[0][1]")
        self.assertEqual([entry["class"] for entry in result["defined_models"]], ["LogisticRegression", "Pipeline"])
        self.assertEqual(
            sorted(call["class"] for call in result["training_calls"]),
            ["LogisticRegression", "Pipeline"],
        )
        self.assertEqual(
            sorted(call["class"] for call in result["prediction_calls"]),
            ["LogisticRegression", "Pipeline"],
        )
        self.assertEqual(result["unresolved"], [])

    def test_nested_wrappers_and_wrapper_alias(self):
        code = source(
            """
            from sklearn.pipeline import Pipeline
            from sklearn.model_selection import GridSearchCV
            from sklearn.ensemble import RandomForestClassifier
            pipe = Pipeline([("gs", GridSearchCV(RandomForestClassifier(), param_grid={"max_depth": [1, 2]}))])
            alias = pipe
            alias.fit(X, y)
            alias.predict(X)
            """
        )
        result = analyze_python_source(code)
        pipeline = by_class(result["model_instantiations"], "Pipeline")[0]
        search = by_class(result["model_instantiations"], "GridSearchCV")[0]
        forest = by_class(result["model_instantiations"], "RandomForestClassifier")[0]
        self.assertEqual(search["container_id"], pipeline["id"])
        self.assertEqual(search["container_ref"], "steps[0][1]")
        self.assertEqual(forest["container_id"], search["id"])
        self.assertEqual(forest["container_ref"], "estimator")
        self.assertEqual(
            [entry["class"] for entry in result["defined_models"]],
            ["Pipeline", "GridSearchCV", "RandomForestClassifier"],
        )
        self.assertEqual(
            [call["class"] for call in result["training_calls"]],
            ["Pipeline", "GridSearchCV", "RandomForestClassifier"],
        )
        self.assertEqual(result["training_calls"][0]["resolution"], "alias")
        self.assertEqual(result["training_calls"][1]["resolution"], "wrapper_internal")
        self.assertEqual(result["training_calls"][2]["resolution"], "wrapper_internal")
        self.assertEqual([call["line"] for call in result["training_calls"]], [line_of(code, "alias.fit(X, y)")] * 3)
        self.assertEqual([call["class"] for call in result["prediction_calls"]], ["Pipeline", "GridSearchCV", "RandomForestClassifier"])
        self.assertEqual(
            {entry["class"]: entry["call_resolutions"] for entry in result["called_models"]},
            {
                "Pipeline": ["alias"],
                "GridSearchCV": ["wrapper_internal"],
                "RandomForestClassifier": ["wrapper_internal"],
            },
        )
        alias = result["aliases"][0]
        self.assertEqual((alias["kind"], alias["name"], alias["model_id"]), ("variable", "alias", pipeline["id"]))
        self.assertEqual(result["unresolved"], [])

    def test_gridsearch_existing_estimator_child(self):
        code = source(
            """
            from sklearn.model_selection import GridSearchCV
            from sklearn.ensemble import RandomForestClassifier
            rf = RandomForestClassifier()
            gs = GridSearchCV(estimator=rf, param_grid={"n_estimators": [10, 50]})
            gs.fit(X, y)
            gs.predict(X)
            """
        )
        result = analyze_python_source(code)
        forest = by_class(result["model_instantiations"], "RandomForestClassifier")[0]
        search = by_class(result["model_instantiations"], "GridSearchCV")[0]
        self.assertEqual(forest["variable"], "rf")
        self.assertEqual(search["variable"], "gs")
        self.assertEqual(forest["container_id"], search["id"])
        self.assertEqual(forest["container_ref"], "estimator")
        self.assertEqual(forest["container_variable"], "gs")
        self.assertEqual(search["detection"]["rule"], "known_class")
        self.assertEqual(search["detection"]["package"], "sklearn")
        self.assertEqual(search["params"]["param_grid"], {"n_estimators": [10, 50]})
        self.assertEqual(search["params"]["estimator"], "<expr>")
        self.assertTrue(search["dynamic"])
        self.assertEqual(
            [entry["class"] for entry in result["defined_models"]],
            ["RandomForestClassifier", "GridSearchCV"],
        )
        training = {call["class"]: call for call in result["training_calls"]}
        self.assertEqual(training["GridSearchCV"]["resolution"], "direct")
        self.assertEqual(training["RandomForestClassifier"]["resolution"], "wrapper_internal")
        self.assertEqual(training["RandomForestClassifier"]["via"]["wrapper_variable"], "gs")
        self.assertEqual(result["unresolved"], [])

    def test_unresolved_wrapper_argument_and_kwargs_are_conservative(self):
        code = source(
            """
            from sklearn.pipeline import make_pipeline
            from sklearn.preprocessing import StandardScaler
            from sklearn.ensemble import RandomForestClassifier
            def get_scaler():
                return StandardScaler()
            pipe = make_pipeline(get_scaler(), RandomForestClassifier())
            pipe.fit(X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(
            unresolved_reason_lines(result),
            [("wrapper_argument_not_resolved", line_of(code, "pipe = make_pipeline"))],
        )
        self.assertIn("wrapper_argument_not_resolved", uncertainty_codes(result))
        self.assertEqual(
            sorted(call["class"] for call in result["training_calls"]),
            ["Pipeline", "RandomForestClassifier"],
        )
        scaler = by_class(result["model_instantiations"], "StandardScaler")[0]
        self.assertFalse(scaler["defined"])
        self.assertEqual(scaler["scope"], "function:get_scaler")

        kwargs_code = source(
            """
            from sklearn.pipeline import Pipeline
            from sklearn.ensemble import RandomForestClassifier
            cfg = {"steps": [("clf", RandomForestClassifier())]}
            pipe = Pipeline(**cfg)
            pipe.fit(X, y)
            """
        )
        kwargs_result = analyze_python_source(kwargs_code)
        self.assertEqual(
            unresolved_reason_lines(kwargs_result),
            [("wrapper_argument_not_resolved", line_of(kwargs_code, "pipe = Pipeline(**cfg)"))],
        )
        # The inner model is instantiated inside cfg, but Pipeline(**cfg) cannot
        # be resolved statically, so only Pipeline is associated with fit.
        self.assertEqual(
            [call["class"] for call in kwargs_result["training_calls"]],
            ["Pipeline"],
        )
        forest = by_class(kwargs_result["model_instantiations"], "RandomForestClassifier")[0]
        self.assertTrue(forest["defined"])
        self.assertEqual(forest["bindings"], ["cfg[0][0][1]"])
        self.assertEqual(forest["container_id"], None)
        self.assertEqual(kwargs_result["called_models"][0]["class"], "Pipeline")


class HelperAndTrainerTests(unittest.TestCase):
    def test_helper_parameter_training_association(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            def train_model(model, X, y):
                a = model
                a.fit(X, y)
            clf = RandomForestClassifier()
            train_model(clf, X, y)
            """
        )
        result = analyze_python_source(code)
        inner_line = line_of(code, "a.fit(X, y)")
        call_line = line_of(code, "train_model(clf, X, y)")
        self.assertEqual(len(result["training_calls"]), 1)
        call = result["training_calls"][0]
        self.assertEqual(call["class"], "RandomForestClassifier")
        self.assertEqual(call["method"], "fit")
        self.assertEqual(call["resolution"], "helper")
        self.assertEqual(call["confidence"], "inferred")
        self.assertEqual(call["line"], inner_line)
        self.assertEqual(call["locator"], f"line={inner_line}")
        self.assertEqual(call["call_site_line"], call_line)
        self.assertEqual(call["call_site_locator"], f"line={call_line}")
        self.assertEqual(call["scope"], "function:train_model")
        self.assertEqual(call["call_scope"], "module")
        self.assertEqual(call["variable"], "clf")
        self.assertEqual(call["receiver"], "a")
        via = call["via"]
        self.assertEqual(via["kind"], "helper")
        self.assertEqual(via["call_line"], call_line)
        self.assertEqual(via["inner_line"], inner_line)
        self.assertEqual(via["inner_method"], "fit")
        self.assertEqual(via["argument"], "clf")
        self.assertEqual(via["flow"][0]["helper"], "train_model")
        self.assertEqual(via["flow"][0]["parameter"], "model")
        self.assertEqual(via["flow"][0]["parameter_path"], "a")
        called = result["called_models"][0]
        self.assertEqual(called["class"], "RandomForestClassifier")
        self.assertEqual(called["training_methods"], ["fit"])
        self.assertEqual(called["call_resolutions"], ["helper"])
        self.assertFalse(called["direct_call"])
        self.assertTrue(called["inferred_call"])
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(uncertainty_codes(result), [])

    def test_transitive_helper_flow_and_keyword_arguments(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            def fit_inner(model, X, y):
                model.fit(X, y)
            def fit_outer(model, X, y):
                fit_inner(model, X, y)
            clf = RandomForestClassifier()
            fit_outer(model=clf, X=X, y=y)
            """
        )
        result = analyze_python_source(code)
        call = result["training_calls"][0]
        self.assertEqual(call["class"], "RandomForestClassifier")
        self.assertEqual(call["method"], "fit")
        self.assertEqual(call["resolution"], "helper")
        self.assertEqual(call["line"], line_of(code, "model.fit(X, y)"))
        self.assertEqual(call["call_site_line"], line_of(code, "fit_outer(model=clf"))
        self.assertEqual(call["scope"], "function:fit_inner")
        self.assertEqual(call["variable"], "clf")
        self.assertEqual(call["receiver"], "model")
        via = call["via"]
        self.assertEqual(via["keyword"], "model")
        self.assertEqual([item["helper"] for item in via["flow"]], ["fit_outer", "fit_inner"])
        self.assertEqual(
            via["flow"][0]["helper_call_line"],
            line_of(code, "fit_inner(model, X, y)", occurrence=2),
        )
        self.assertEqual(via["flow"][1]["parameter"], "model")
        self.assertEqual(len(result["training_calls"]), 1)
        self.assertEqual(result["unresolved"], [])

    def test_helper_unknown_callable_and_unobserved_parameter(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            def audit(model):
                external_sink(model)
            def describe(model):
                return type(model).__name__
            clf = RandomForestClassifier()
            audit(clf)
            describe(clf)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(
            unresolved_reason_lines(result),
            [("model_flowed_to_unknown_callable", line_of(code, "external_sink(model)"))],
        )
        self.assertEqual(result["training_calls"], [])
        self.assertEqual(result["called_models"], [])
        codes = uncertainty_codes(result)
        self.assertIn("model_flowed_to_unknown_callable", codes)
        self.assertIn("helper_argument_use_unobserved", codes)
        unobserved = [u for u in result["uncertainties"] if u["code"] == "helper_argument_use_unobserved"]
        self.assertEqual(len(unobserved), 1)
        self.assertEqual(unobserved[0]["line"], line_of(code, "describe(clf)"))
        self.assertIn("describe", unobserved[0]["message"])

    def test_helper_dynamic_getattr_stays_unresolved(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            def touch(model, X, y):
                getattr(model, "fit")(X, y)
            clf = RandomForestClassifier()
            touch(clf, X, y)
            """
        )
        result = analyze_python_source(code)
        reasons = [item["reason"] for item in result["unresolved"]]
        self.assertIn("dynamic_getattr", reasons)
        self.assertIn("dynamic_call", reasons)
        self.assertIn("model_flowed_to_unknown_callable", reasons)
        self.assertEqual(result["training_calls"], [])
        self.assertEqual(result["called_models"], [])
        self.assertTrue(all(item["line"] == line_of(code, 'getattr(model, "fit")') for item in result["unresolved"]))
        self.assertTrue({"dynamic_getattr", "dynamic_call", "model_flowed_to_unknown_callable"} <= set(uncertainty_codes(result)))

    def test_trainer_style_argument_inference(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            from external_lib import Trainer
            clf = RandomForestClassifier()
            trainer = Trainer()
            trainer.fit(clf, X, y)
            trainer.evaluate(clf, X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(len(result["training_calls"]), 1)
        training = result["training_calls"][0]
        self.assertEqual(training["class"], "RandomForestClassifier")
        self.assertEqual(training["method"], "fit")
        self.assertEqual(training["resolution"], "trainer_argument")
        self.assertEqual(training["confidence"], "inferred")
        self.assertEqual(training["line"], line_of(code, "trainer.fit(clf, X, y)"))
        self.assertEqual(training["receiver"], "trainer")
        self.assertEqual(training["variable"], "clf")
        via = training["via"]
        self.assertEqual(via["kind"], "trainer_argument")
        self.assertEqual(via["receiver"], "trainer")
        self.assertEqual(via["method"], "fit")
        self.assertEqual(via["argument"], "clf")
        self.assertIn("inferred", training["evidence"])
        self.assertEqual(len(result["prediction_calls"]), 1)
        prediction = result["prediction_calls"][0]
        self.assertEqual(prediction["method"], "evaluate")
        self.assertEqual(prediction["resolution"], "trainer_argument")
        self.assertEqual(prediction["line"], line_of(code, "trainer.evaluate(clf, X, y)"))
        called = result["called_models"][0]
        self.assertEqual(called["training_methods"], ["fit"])
        self.assertEqual(called["prediction_methods"], ["evaluate"])
        self.assertEqual(called["call_resolutions"], ["trainer_argument"])
        self.assertFalse(called["direct_call"])
        self.assertTrue(called["inferred_call"])
        self.assertEqual(result["unresolved"], [])

    def test_local_trainer_method_summary_association(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            class LocalTrainer:
                def fit(self, model, X, y):
                    model.fit(X, y)
                def evaluate(self, model, X, y):
                    return model.score(X, y)
            clf = RandomForestClassifier()
            trainer = LocalTrainer()
            trainer.fit(clf, X, y)
            trainer.evaluate(clf, X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(len(result["training_calls"]), 1)
        training = result["training_calls"][0]
        self.assertEqual(training["method"], "fit")
        self.assertEqual(training["resolution"], "helper")
        self.assertEqual(training["line"], line_of(code, "model.fit(X, y)"))
        self.assertEqual(training["call_site_line"], line_of(code, "trainer.fit(clf, X, y)"))
        self.assertEqual(training["scope"], "function:LocalTrainer.fit")
        self.assertEqual(training["call_scope"], "module")
        self.assertEqual(training["variable"], "clf")
        self.assertEqual([item["helper"] for item in training["via"]["flow"]], ["LocalTrainer.fit"])
        self.assertEqual(training["via"]["flow"][0]["parameter"], "model")
        prediction = result["prediction_calls"][0]
        self.assertEqual(prediction["method"], "score")
        self.assertEqual(prediction["resolution"], "helper")
        self.assertEqual(prediction["line"], line_of(code, "return model.score(X, y)"))
        self.assertEqual(prediction["call_site_line"], line_of(code, "trainer.evaluate(clf, X, y)"))
        self.assertEqual([item["helper"] for item in prediction["via"]["flow"]], ["LocalTrainer.evaluate"])
        called = result["called_models"][0]
        self.assertEqual(called["training_methods"], ["fit"])
        self.assertEqual(called["prediction_methods"], ["score"])
        self.assertEqual(called["call_resolutions"], ["helper"])
        self.assertEqual(result["unresolved"], [])

    def test_classmethod_helper_and_staticmethod_return(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            class Factory:
                @staticmethod
                def build():
                    return RandomForestClassifier()
                @classmethod
                def fit_it(cls, model, X, y):
                    model.fit(X, y)
            clf = RandomForestClassifier()
            Factory.fit_it(clf, X, y)
            """
        )
        result = analyze_python_source(code)
        training = result["training_calls"][0]
        self.assertEqual(training["class"], "RandomForestClassifier")
        self.assertEqual(training["method"], "fit")
        self.assertEqual(training["resolution"], "helper")
        self.assertEqual(training["line"], line_of(code, "model.fit(X, y)"))
        self.assertEqual(training["call_site_line"], line_of(code, "Factory.fit_it(clf, X, y)"))
        self.assertEqual(training["variable"], "clf")
        self.assertEqual([item["helper"] for item in training["via"]["flow"]], ["Factory.fit_it"])
        self.assertEqual([entry["variable"] for entry in result["defined_models"]], ["clf"])
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(uncertainty_codes(result), [])

    def test_constructor_injection_is_uncertain_not_confirmed(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            class Trainer:
                def __init__(self, model):
                    self.model = model
                def fit(self, X, y):
                    self.model.fit(X, y)
            clf = RandomForestClassifier()
            t = Trainer(clf)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(result["training_calls"], [])
        self.assertEqual(result["called_models"], [])
        self.assertEqual(
            unresolved_reason_lines(result),
            [("receiver_from_parameter_flow", line_of(code, "self.model.fit(X, y)"))],
        )
        codes = uncertainty_codes(result)
        self.assertIn("receiver_from_parameter_flow", codes)
        self.assertIn("model_passed_to_local_class_constructor", codes)
        constructor_note = next(u for u in result["uncertainties"] if u["code"] == "model_passed_to_local_class_constructor")
        self.assertEqual(constructor_note["line"], line_of(code, "t = Trainer(clf)"))
        self.assertEqual([entry["variable"] for entry in result["defined_models"]], ["clf"])

    def test_factory_return_value_is_not_tracked(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            def build_model():
                return RandomForestClassifier()
            m = build_model()
            m.fit(X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(result["defined_models"], [])
        self.assertEqual(result["training_calls"], [])
        self.assertEqual(result["called_models"], [])
        self.assertEqual(
            unresolved_reason_lines(result),
            [("receiver_not_resolved", line_of(code, "m.fit(X, y)"))],
        )
        instantiation = result["model_instantiations"][0]
        self.assertFalse(instantiation["defined"])
        self.assertEqual(instantiation["scope"], "function:build_model")


class ControlFlowAndDynamicTests(unittest.TestCase):
    def test_branch_ambiguity_reports_unresolved_receiver(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.linear_model import LogisticRegression
            m = RandomForestClassifier()
            if use_lr:
                m = LogisticRegression()
            m.fit(X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(
            [entry["class"] for entry in result["defined_models"]],
            ["RandomForestClassifier", "LogisticRegression"],
        )
        self.assertEqual(result["training_calls"], [])
        self.assertEqual(result["called_models"], [])
        self.assertEqual([item["kind"] for item in result["reassignments"]], ["different_model_class"])
        self.assertEqual(result["reassignments"][0]["line"], line_of(code, "m = LogisticRegression()"))
        unresolved = [(item["reason"], item["line"]) for item in result["unresolved"]]
        self.assertEqual(unresolved, [("ambiguous_receiver", line_of(code, "m.fit(X, y)"))])
        codes = uncertainty_codes(result)
        self.assertIn("ambiguous_binding", codes)
        self.assertIn("ambiguous_receiver", codes)
        ambiguous = next(u for u in result["uncertainties"] if u["code"] == "ambiguous_binding")
        self.assertEqual(ambiguous["line"], line_of(code, "if use_lr:"))
        self.assertIn("RandomForestClassifier", ambiguous["message"])
        self.assertIn("LogisticRegression", ambiguous["message"])

    def test_loop_call_is_attributed_and_model_collection_is_ambiguous(self):
        direct_code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            m = RandomForestClassifier()
            for i in range(3):
                m.fit(X, y)
            m.predict(X)
            """
        )
        direct = analyze_python_source(direct_code)
        self.assertEqual([call["method"] for call in direct["training_calls"]], ["fit"])
        self.assertEqual(direct["training_calls"][0]["line"], line_of(direct_code, "m.fit(X, y)"))
        self.assertEqual(direct["training_calls"][0]["resolution"], "direct")
        self.assertEqual([call["method"] for call in direct["prediction_calls"]], ["predict"])
        self.assertEqual([entry["class"] for entry in direct["called_models"]], ["RandomForestClassifier"])
        self.assertEqual(direct["unresolved"], [])

        ambiguous_code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.linear_model import LogisticRegression
            a = RandomForestClassifier()
            b = LogisticRegression()
            for m in [a, b]:
                m.fit(X, y)
            """
        )
        ambiguous = analyze_python_source(ambiguous_code)
        self.assertEqual(ambiguous["training_calls"], [])
        self.assertEqual(ambiguous["called_models"], [])
        self.assertEqual(
            unresolved_reason_lines(ambiguous),
            [("ambiguous_receiver", line_of(ambiguous_code, "m.fit(X, y)"))],
        )
        self.assertIn("ambiguous_binding", uncertainty_codes(ambiguous))
        self.assertEqual([entry["class"] for entry in ambiguous["defined_models"]], ["RandomForestClassifier", "LogisticRegression"])

    def test_try_except_paths_merge_into_ambiguity_but_record_branch_calls(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.linear_model import LogisticRegression
            try:
                m = RandomForestClassifier()
                m.fit(X, y)
            except Exception:
                m = LogisticRegression()
                m.fit(X, y)
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(
            [call["class"] for call in result["training_calls"]],
            ["RandomForestClassifier", "LogisticRegression"],
        )
        self.assertEqual([call["line"] for call in result["training_calls"]], [line_of(code, "m.fit(X, y)"), line_of(code, "m.fit(X, y)", 2)])
        self.assertNotIn("m.fit", result)
        self.assertIn("ambiguous_binding", uncertainty_codes(result))
        ambiguous = next(u for u in result["uncertainties"] if u["code"] == "ambiguous_binding")
        self.assertEqual(ambiguous["line"], line_of(code, "try:"))
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(result["reassignments"], [])

    def test_dynamic_constructs_are_unresolved_and_not_attributed(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier
            import importlib
            m = RandomForestClassifier()
            getattr(m, "fit")(X, y)
            m2 = eval("RandomForestClassifier()")
            m2.fit(X, y)
            exec("m.fit(X, y)")
            importlib.import_module("sklearn.ensemble")
            """
        )
        result = analyze_python_source(code)
        self.assertTrue(result["ok"])
        self.assertEqual(result["training_calls"], [])
        self.assertEqual(result["called_models"], [])
        self.assertEqual([entry["class"] for entry in result["defined_models"]], ["RandomForestClassifier"])
        expected = {
            "dynamic_getattr": 4,
            "dynamic_call": 4,
            "dynamic_eval": 5,
            "receiver_from_dynamic": 6,
            "dynamic_exec": 7,
            "dynamic_import": 8,
        }
        self.assertEqual(dict(unresolved_reason_lines(result)), expected)
        codes = set(uncertainty_codes(result))
        self.assertTrue(set(expected) <= codes)
        json.dumps(result, allow_nan=False, ensure_ascii=False)

    def test_unknown_receiver_and_star_import_are_explicit(self):
        code = source(
            """
            from sklearn.ensemble import *
            m = RandomForestClassifier()
            m.fit(X, y)
            """
        )
        result = analyze_python_source(code)
        reasons = [item["reason"] for item in result["unresolved"]]
        self.assertIn("star_import", reasons)
        self.assertIn("receiver_not_resolved", reasons)
        self.assertEqual(result["defined_models"], [])
        self.assertEqual(result["training_calls"], [])
        imports = {entry["name"]: entry for entry in result["imports"]}
        self.assertIn("*", imports)
        self.assertEqual(imports["*"]["target"], "sklearn.ensemble.*")
        self.assertEqual(imports["*"]["bound_name"], None)

    def test_dynamic_getattr_on_unrelated_object_is_still_reported(self):
        # The analyzer flags dynamic attribute access even when no model is
        # involved, because it cannot rule out model-related use statically.
        code = source(
            """
            config = object()
            value = getattr(config, "anything")
            """
        )
        result = analyze_python_source(code)
        self.assertEqual(
            unresolved_reason_lines(result),
            [("dynamic_getattr", 2)],
        )
        self.assertIn("dynamic_getattr", uncertainty_codes(result))


class LimitsErrorsAndSafetyTests(unittest.TestCase):
    def test_syntax_error_returns_structured_failure(self):
        invalid = "from sklearn.ensemble import RandomForestClassifier\nm = RandomForestClassifier(\n"
        result = analyze_python_source(invalid)
        self.assertFalse(result["ok"])
        self.assertIsInstance(result["syntax_error"], dict)
        self.assertGreaterEqual(result["syntax_error"]["line"], 1)
        self.assertTrue(result["syntax_error"]["message"])
        self.assertEqual(result["error"]["kind"], "syntax_error")
        self.assertEqual(result["execution"], {"confirmed": False, "reason": "static_analysis_only"})
        self.assertEqual(result["imports"], [])
        self.assertEqual(result["model_instantiations"], [])
        self.assertEqual(result["training_calls"], [])
        self.assertEqual(result["unresolved"], [])
        codes = [u["code"] for u in result["uncertainties"]]
        self.assertIn("static_analysis_only", codes)
        self.assertIn("analysis_incomplete", codes)
        self.assertTrue(result["limits"]["within_limits"])
        json.dumps(result, allow_nan=False, ensure_ascii=False)

    def test_source_size_limit_prevents_parsing(self):
        source_text = "x = 1\n" * 50
        result = analyze_python_source(source_text, max_chars=20)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["syntax_error"])
        self.assertEqual(result["error"]["kind"], "source_too_large")
        self.assertEqual(result["error"]["limit"], 20)
        self.assertEqual(result["error"]["actual"], len(source_text))
        self.assertFalse(result["limits"]["within_limits"])
        self.assertEqual(result["limits"]["max_chars"], 20)
        self.assertEqual(result["limits"]["source_chars"], len(source_text))
        self.assertIsNone(result["limits"]["node_count"])
        self.assertEqual(result["model_instantiations"], [])
        self.assertEqual(result["training_calls"], [])

    def test_node_limit_rejects_large_ast(self):
        source_text = "x = 1\n" * 30
        result = analyze_python_source(source_text, max_nodes=10)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["syntax_error"])
        self.assertEqual(result["error"]["kind"], "node_limit_exceeded")
        self.assertEqual(result["error"]["limit"], 10)
        self.assertGreater(result["limits"]["node_count"], 10)
        self.assertFalse(result["limits"]["within_limits"])
        self.assertEqual(result["defined_models"], [])
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(result["execution"], {"confirmed": False, "reason": "static_analysis_only"})

    def test_execution_confirmed_is_always_false(self):
        cases = [
            ("valid", "from sklearn.ensemble import RandomForestClassifier\nm = RandomForestClassifier()\nm.fit(X, y)\n", {}),
            ("empty", "", {}),
            ("syntax", "def broken(:\n    pass\n", {}),
            ("size", "x = 1\n" * 20, {"max_chars": 5}),
            ("nodes", "x = 1\n" * 20, {"max_nodes": 2}),
        ]
        for label, text, kwargs in cases:
            with self.subTest(label=label):
                result = analyze_python_source(text, **kwargs)
                self.assertEqual(
                    result["execution"],
                    {"confirmed": False, "reason": "static_analysis_only"},
                )
                self.assertTrue(
                    any(u["code"] == "static_analysis_only" for u in result["uncertainties"])
                )
                json.dumps(result, allow_nan=False, ensure_ascii=False)

    def test_json_safe_literals_and_no_code_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            sentinel = Path(directory) / "must-not-exist.txt"
            code = (
                "import definitely_missing_roundweft_module_xyz\n"
                "from pathlib import Path\n"
                f"Path({str(sentinel)!r}).write_text('executed')\n"
                "raise RuntimeError('must not execute')\n"
                "from sklearn.ensemble import RandomForestClassifier\n"
                "m = RandomForestClassifier(n_estimators=100, max_depth=n, "
                "class_weight='balanced', warm_start=True, hidden=(1, 2), "
                "opts={'a': 1}, big=1e999, cplx=1j, raw=b'abc', s={3, 1})\n"
                "m.fit(X, y)\n"
            )
            result = analyze_python_source(code)
            self.assertFalse(sentinel.exists())
            self.assertNotIn("definitely_missing_roundweft_module_xyz", sys.modules)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["execution"], {"confirmed": False, "reason": "static_analysis_only"})
        params = result["model_instantiations"][0]["params"]
        self.assertEqual(params["n_estimators"], 100)
        self.assertEqual(params["max_depth"], "<expr>")
        self.assertEqual(params["class_weight"], "balanced")
        self.assertIs(params["warm_start"], True)
        self.assertEqual(params["hidden"], [1, 2])
        self.assertEqual(params["opts"], {"a": 1})
        self.assertEqual(params["big"], "inf")
        self.assertEqual(params["cplx"], "1j")
        self.assertEqual(params["raw"], "<bytes:3>")
        self.assertEqual(params["s"], [1, 3])
        self.assertTrue(result["model_instantiations"][0]["dynamic"])
        self.assertEqual(result["training_calls"][0]["method"], "fit")
        encoded = json.dumps(result, allow_nan=False, ensure_ascii=False)
        self.assertEqual(json.loads(encoded), result)

    def test_locator_lines_match_source(self):
        code = source(
            """
            from sklearn.ensemble import RandomForestClassifier

            model = RandomForestClassifier()

            model.fit(X, y)

            model.predict(X)
            """
        )
        result = analyze_python_source(code)
        model_line = line_of(code, "model = RandomForestClassifier()")
        fit_line = line_of(code, "model.fit(X, y)")
        predict_line = line_of(code, "model.predict(X)")
        instantiation = result["model_instantiations"][0]
        self.assertEqual(instantiation["line"], model_line)
        self.assertEqual(instantiation["locator"], f"line={model_line}")
        self.assertEqual(result["training_calls"][0]["line"], fit_line)
        self.assertEqual(result["training_calls"][0]["locator"], f"line={fit_line}")
        self.assertEqual(result["training_calls"][0]["call_site_line"], fit_line)
        self.assertEqual(result["training_calls"][0]["call_site_locator"], f"line={fit_line}")
        self.assertEqual(result["prediction_calls"][0]["line"], predict_line)
        self.assertEqual(result["prediction_calls"][0]["locator"], f"line={predict_line}")
        self.assertEqual(result["prediction_calls"][0]["call_site_line"], predict_line)
        self.assertEqual(result["prediction_calls"][0]["call_site_locator"], f"line={predict_line}")


if __name__ == "__main__":
    unittest.main()
