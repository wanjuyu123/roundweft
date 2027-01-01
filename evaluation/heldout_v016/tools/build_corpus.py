#!/usr/bin/env python3
"""Build the frozen held-out v0.0.16 research-event corpus.

The corpus is synthetic. It was designed only from the review requirements in
task-39 and deliberately does not read or imitate Roundweft implementation
code, tests or published examples.

Running this script writes, relative to the evaluation/heldout_v016 directory:

    corpus/manifest.json            complete per-round file snapshots
    expected/expected_events.json   event-level expected labels
    taxonomy.json                   event types, target keys and families
    corpus.sha256                   freeze manifest for the three files above

The run is deterministic. After the corpus is frozen, do not edit the
generated files; the expected labels must not be used to tune extraction rules.
"""

from __future__ import annotations

import copy
import hashlib
import json
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS_VERSION = "heldout-v016-r1"
TAXONOMY_VERSION = "1.0"
FROZEN_DATE = "2027-01-01"


# ---------------------------------------------------------------------------
# small text helpers
# ---------------------------------------------------------------------------


def clean(text: str) -> str:
    return textwrap.dedent(text).strip("\n") + "\n"


def j(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def fill(template: str, **values: str) -> str:
    out = template
    for key, value in values.items():
        token = "__" + key.upper() + "__"
        if token not in out:
            raise KeyError(token)
        out = out.replace(token, value)
    return out


def csv_drop_rows(text: str, row_keys: set[str]) -> str:
    lines = text.splitlines()
    kept = [lines[0]]
    for line in lines[1:]:
        if line.split(",", 1)[0] not in row_keys:
            kept.append(line)
    return "\n".join(kept) + "\n"


def csv_drop_columns(text: str, columns: set[str]) -> str:
    rows = [line.split(",") for line in text.splitlines()]
    drop = {i for i, name in enumerate(rows[0]) if name in columns}
    return "\n".join(
        ",".join(value for i, value in enumerate(row) if i not in drop)
        for row in rows
    ) + "\n"


def ev(event_type: str, target: dict, evidence: str, *tags: str) -> dict:
    return {"type": event_type, "target": target, "evidence": evidence, "tags": list(tags)}


def rmeta(role: str, events: list[dict], control_kind: str | None = None) -> dict:
    return {"role": role, "control_kind": control_kind, "events": events}


def questions_file(questions: list[dict]) -> str:
    return j({"questions": questions})


def claims_file(claims: list[dict]) -> str:
    return j({"claims": claims})


# ---------------------------------------------------------------------------
# project 1: economics
# ---------------------------------------------------------------------------

ECON_PANEL = clean(
    """\
    record_id,region_id,year,employment_rate,min_wage_ratio,treatment,population
    panel_001,R01,2018,0.612,0.42,0,118
    panel_002,R01,2019,0.645,0.54,1,121
    panel_003,R01,2020,0.671,0.55,1,122
    panel_004,R01,2021,0.688,0.56,1,124
    panel_005,R02,2018,0.584,0.40,0,96
    panel_006,R02,2019,0.601,0.53,1,97
    panel_007,R02,2020,0.622,0.54,1,99
    panel_008,R02,2021,0.640,0.55,1,101
    panel_009,R03,2018,0.593,0.41,0,132
    panel_010,R03,2019,0.588,0.42,0,133
    panel_011,R03,2020,0.607,0.42,0,134
    panel_012,R03,2021,0.615,0.43,0,135
    panel_013,R04,2018,0.556,0.39,0,84
    panel_014,R04,2019,0.548,0.40,0,85
    panel_015,R04,2020,0.561,0.40,0,86
    panel_016,R04,2021,0.574,0.41,0,87
    panel_017,R05,2018,0.631,0.44,0,109
    panel_018,R05,2019,0.626,0.45,0,110
    panel_019,R05,2020,0.640,0.45,0,111
    panel_020,R05,2021,0.651,0.46,0,112
    """
)

ECON_SCRIPT_COMPACT = clean(
    '''\
    """Estimate the employment effect of the regional minimum-wage reform."""
    import json
    from pathlib import Path

    import pandas as pd
    import statsmodels.formula.api as smf
    from scipy.stats import norm

    panel = pd.read_csv("data/region_panel.csv")
    alpha = __ALPHA__
    z_crit = norm.ppf(1 - alpha / 2)  # aliases the significance level from alpha
    controls = __CONTROLS__
    formula = "employment_rate ~ treatment + " + " + ".join(controls) + " + C(year)"
    fit = smf.ols(formula, data=panel).fit(cov_type="cluster", cov_kwds={"groups": panel["region_id"]})
    ci_width = round(2 * z_crit * fit.bse["treatment"], 4)
    results = {
        "att_estimate": round(fit.params["treatment"], 3),
        "p_value": round(fit.pvalues["treatment"], 3),
        "ci_width": ci_width,
        "n_obs": int(panel.shape[0]),
    }
    Path("results").mkdir(exist_ok=True)
    Path("results/main_results.json").write_text(json.dumps(results, indent=2))
    '''
)

ECON_SCRIPT_FORMATTED = clean(
    '''\
    """Estimate the employment effect of the regional minimum-wage reform."""
    import json
    from pathlib import Path

    import pandas as pd
    import statsmodels.formula.api as smf
    from scipy.stats import norm

    panel = pd.read_csv("data/region_panel.csv")

    alpha = __ALPHA__
    z_crit = norm.ppf(1 - alpha / 2)  # aliases the significance level from alpha
    controls = __CONTROLS__
    formula = (
        "employment_rate ~ treatment + "
        + " + ".join(controls)
        + " + C(year)"
    )
    fit = smf.ols(
        formula,
        data=panel,
    ).fit(
        cov_type="cluster",
        cov_kwds={"groups": panel["region_id"]},
    )
    ci_width = round(2 * z_crit * fit.bse["treatment"], 4)
    results = {
        "att_estimate": round(fit.params["treatment"], 3),
        "p_value": round(fit.pvalues["treatment"], 3),
        "ci_width": ci_width,
        "n_obs": int(panel.shape[0]),
    }

    Path("results").mkdir(exist_ok=True)
    Path("results/main_results.json").write_text(json.dumps(results, indent=2))
    '''
)


def econ_script(alpha: float, controls: list[str], formatted: bool = True) -> str:
    template = ECON_SCRIPT_FORMATTED if formatted else ECON_SCRIPT_COMPACT
    controls_literal = "[" + ", ".join(json.dumps(c) for c in controls) + "]"
    return fill(template, alpha=f"{alpha:.2f}", controls=controls_literal)


def econ_results(estimate, p_value, ci_width, n_obs: int) -> str:
    return j(
        {
            "att_estimate": estimate,
            "p_value": p_value,
            "ci_width": ci_width,
            "n_obs": n_obs,
        }
    )


def econ_table(spec_label: str, estimate: float) -> str:
    return clean(
        f"""\
        # Headline estimate

        Synthetic regional panel; the table mirrors the headline coefficient in `results/main_results.json`.

        | specification | att_estimate |
        | --- | --- |
        | {spec_label} | {estimate:.3f} |
        """
    )


def econ_claim(status: str, statement: str) -> str:
    return claims_file(
        [{"claim_id": "econ_c1", "status": status, "statement": statement}]
    )


def build_econ() -> dict:
    supported = econ_claim(
        "supported", "The regional minimum-wage reform increased employment."
    )
    q1 = {
        "question_id": "econ_q1",
        "status": "open",
        "text": "Does the employment estimate survive exclusion of the two flagged records?",
        "notes": [
            "Raised during the data audit after panel_006 and panel_015 were flagged."
        ],
    }
    q1_note2 = {
        **q1,
        "notes": q1["notes"]
        + [
            "Re-estimated without the flagged records; the estimate falls to 0.018 (p=0.413). Interpretation is still under review."
        ],
    }

    r1 = {
        "data/region_panel.csv": ECON_PANEL,
        "analysis/estimate.py": econ_script(0.05, ["min_wage_ratio"], formatted=False),
        "results/main_results.json": econ_results(0.041, 0.023, 0.0706, 20),
        "report/tables.md": econ_table("main model", 0.041),
        "report/claims.json": supported,
        "notes/questions.json": questions_file([]),
    }
    rounds = [r1]

    r2 = copy.deepcopy(r1)
    r2["analysis/estimate.py"] = econ_script(0.05, ["min_wage_ratio"], formatted=True)
    rounds.append(r2)

    r3 = copy.deepcopy(r2)
    r3["analysis/estimate.py"] = econ_script(0.10, ["min_wage_ratio"], formatted=True)
    r3["results/main_results.json"] = econ_results(0.041, 0.023, 0.0592, 20)
    rounds.append(r3)

    r4 = copy.deepcopy(r3)
    r4["analysis/estimate.py"] = econ_script(
        0.10, ["min_wage_ratio", "population"], formatted=True
    )
    r4["results/main_results.json"] = econ_results(0.052, 0.006, 0.0625, 20)
    r4["report/tables.md"] = econ_table("main model with population control", 0.052)
    rounds.append(r4)

    r5 = copy.deepcopy(r4)
    r5["data/region_panel.csv"] = csv_drop_rows(ECON_PANEL, {"panel_006", "panel_015"})
    r5["results/main_results.json"] = econ_results(None, None, None, 18)
    del r5["report/tables.md"]
    r5["notes/questions.json"] = questions_file([q1])
    rounds.append(r5)

    r6 = copy.deepcopy(r5)
    r6["results/main_results.json"] = econ_results(0.018, 0.413, 0.0724, 18)
    r6["report/tables.md"] = econ_table("post-audit sample", 0.018)
    r6["notes/questions.json"] = questions_file([q1_note2])
    rounds.append(r6)

    r7 = copy.deepcopy(r6)
    r7["report/claims.json"] = econ_claim(
        "retracted",
        "The earlier employment gain is not robust: after excluding the two flagged records the estimate is not distinguishable from zero.",
    )
    q1_closed = {
        **q1_note2,
        "status": "resolved",
        "resolution": "Excluding the flagged records removes the estimated employment gain; the claim is retracted.",
    }
    q2 = {
        "question_id": "econ_q2",
        "status": "open",
        "text": "Would a synthetic-control design provide a more credible counterfactual for the 2019 reform?",
        "notes": ["Logged for the next project cycle."],
    }
    r7["notes/questions.json"] = questions_file([q1_closed, q2])
    rounds.append(r7)

    metas = [
        rmeta("baseline", []),
        rmeta("control", [], "format_only"),
        rmeta(
            "substantive",
            [
                ev(
                    "method_changed",
                    {"path": "analysis/estimate.py", "field": "alpha"},
                    "alpha is reassigned 0.05 -> 0.10; z_crit = norm.ppf(1 - alpha / 2) and therefore ci_width follow through an indirect reference.",
                    "indirect_reference",
                    "method_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": "results/main_results.json", "field": "ci_width"},
                    "ci_width changes 0.0706 -> 0.0592 because z_crit aliases the edited alpha.",
                    "indirect_reference",
                    "result_change",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "method_changed",
                    {"path": "analysis/estimate.py", "field": "controls"},
                    "controls is reassigned from ['min_wage_ratio'] to ['min_wage_ratio', 'population']; the regression formula consumes it indirectly.",
                    "indirect_reference",
                    "method_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": "results/main_results.json", "field": "att_estimate"},
                    "att_estimate changes 0.041 -> 0.052 after the control-set change.",
                    "indirect_reference",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": "results/main_results.json", "field": "p_value"},
                    "p_value changes 0.023 -> 0.006 after the control-set change.",
                    "indirect_reference",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": "results/main_results.json", "field": "ci_width"},
                    "ci_width changes 0.0592 -> 0.0625 after the control-set change.",
                    "indirect_reference",
                    "result_change",
                ),
                ev(
                    "cross_file_related",
                    {
                        "metric": "att_estimate",
                        "paths": ["report/tables.md", "results/main_results.json"],
                    },
                    "att_estimate changes identically from 0.041 to 0.052 in results/main_results.json and report/tables.md.",
                    "cross_file_association",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "row_deleted",
                    {"path": "data/region_panel.csv", "row_key": "panel_006"},
                    "The row with record_id panel_006 is present in round 4 and absent in round 5.",
                    "data_deletion",
                ),
                ev(
                    "row_deleted",
                    {"path": "data/region_panel.csv", "row_key": "panel_015"},
                    "The row with record_id panel_015 is present in round 4 and absent in round 5.",
                    "data_deletion",
                ),
                ev(
                    "numeric_modified",
                    {"path": "results/main_results.json", "field": "n_obs"},
                    "n_obs decreases 20 -> 18 after the two panel rows are removed.",
                    "data_deletion",
                    "result_change",
                ),
                ev(
                    "numeric_became_empty",
                    {"path": "results/main_results.json", "field": "att_estimate"},
                    "att_estimate is 0.052 in round 4 and null in round 5 while the audit is pending.",
                    "result_invalidation",
                ),
                ev(
                    "numeric_became_empty",
                    {"path": "results/main_results.json", "field": "p_value"},
                    "p_value is 0.006 in round 4 and null in round 5 while the audit is pending.",
                    "result_invalidation",
                ),
                ev(
                    "numeric_became_empty",
                    {"path": "results/main_results.json", "field": "ci_width"},
                    "ci_width is 0.0625 in round 4 and null in round 5 while the audit is pending.",
                    "result_invalidation",
                ),
                ev(
                    "file_deleted",
                    {"path": "report/tables.md"},
                    "report/tables.md exists in round 4 and is absent in round 5.",
                    "file_deletion",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "numeric_from_empty",
                    {"path": "results/main_results.json", "field": "att_estimate"},
                    "att_estimate is null in round 5 and numeric (0.018) in round 6 after re-estimation.",
                    "result_restore",
                ),
                ev(
                    "numeric_from_empty",
                    {"path": "results/main_results.json", "field": "p_value"},
                    "p_value is null in round 5 and numeric (0.413) in round 6 after re-estimation.",
                    "result_restore",
                ),
                ev(
                    "numeric_from_empty",
                    {"path": "results/main_results.json", "field": "ci_width"},
                    "ci_width is null in round 5 and numeric (0.0724) in round 6 after re-estimation.",
                    "result_restore",
                ),
                ev(
                    "question_persistent",
                    {"question": "econ_q1"},
                    "econ_q1 is open in rounds 5 and 6 and receives a new unresolved note in round 6.",
                    "question_persistence",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "conclusion_changed",
                    {"path": "report/claims.json", "claim": "econ_c1"},
                    "econ_c1 changes status supported -> retracted and its statement is rewritten after the post-audit estimate is not distinguishable from zero.",
                    "conclusion_retraction",
                ),
            ],
        ),
    ]
    return {
        "id": "econ_labor_reform",
        "domain": "economics",
        "title": "Regional minimum-wage reform and employment",
        "description": "Synthetic panel study of a regional minimum-wage reform and employment.",
        "languages": ["python", "markdown", "json", "csv"],
        "rounds": rounds,
        "metas": metas,
    }


# ---------------------------------------------------------------------------
# project 2: machine learning
# ---------------------------------------------------------------------------

ML_DATA = clean(
    """\
    application_id,income_k,debt_to_income,credit_history_years,employment_years,credit_utilization,default
    APP-001,48,0.28,6,4,0.42,0
    APP-002,62,0.35,9,7,0.31,0
    APP-003,35,0.44,3,2,0.68,1
    APP-004,71,0.19,12,10,0.22,0
    APP-005,29,0.51,1,1,0.74,1
    APP-006,55,0.31,7,5,0.38,0
    APP-007,44,0.39,5,3,0.57,1
    APP-008,83,0.16,15,12,0.18,0
    APP-009,38,0.47,2,2,0.63,1
    APP-010,60,0.27,8,6,0.33,0
    APP-011,50,0.33,6,4,0.45,0
    APP-012,33,0.49,4,1,0.71,1
    """
)

ML_SCRIPT_TEMPLATE = clean(
    '''\
    """Train the credit-default model and write holdout metrics."""
    import json
    from pathlib import Path

    import pandas as pd
    __MODEL_IMPORT__
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score__LOG_LOSS_IMPORT__

    SEED = 23

    applications = pd.read_csv("data/credit_applications.csv")
    feature_cols = [c for c in applications.columns if c not in ("application_id", "default")]
    train = applications.sample(frac=0.75, random_state=5)
    test = applications.drop(train.index)

    primary = __PRIMARY_DEF__
    baseline = LogisticRegression(C=1.0, max_iter=1000, random_state=SEED)

    model = primary  # alias: primary currently defines the promoted model
    model.fit(train[feature_cols], train["default"])
    risk_score = __PREDICT_OBJECT__.predict_proba(test[feature_cols])[:, 1]

    metrics = {
        "roc_auc": round(roc_auc_score(test["default"], risk_score), 3),
        "pr_auc": round(average_precision_score(test["default"], risk_score), 3),
        "brier": round(brier_score_loss(test["default"], risk_score), 3),__LOG_LOSS_METRIC__
    }
    Path("results").mkdir(exist_ok=True)
    Path("results/metrics.json").write_text(json.dumps(metrics, indent=2))
    '''
)

ML_LEGACY = j(
    {"model": "legacy_scorecard_v1", "roc_auc": 0.71, "pr_auc": 0.51}
)

ML_RUNS = [
    "2026-01-05 seed=23 status=ok",
    "2026-01-12 seed=23 status=ok",
    "2026-01-19 seed=23 status=ok",
    "2026-01-26 seed=23 status=ok",
    "2026-02-02 seed=23 status=ok",
    "2026-02-09 seed=23 status=ok repeat=1",
    "2026-02-16 seed=23 status=ok",
    "2026-02-23 seed=23 status=ok",
]


def ml_run_log(upto: int) -> str:
    return "\n".join(["run_date seed status"] + ML_RUNS[:upto]) + "\n"


def ml_script(
    model_import: str,
    primary_def: str,
    predict_object: str,
    log_loss: bool = False,
) -> str:
    return fill(
        ML_SCRIPT_TEMPLATE,
        model_import=model_import,
        primary_def=primary_def,
        predict_object=predict_object,
        log_loss_import=", log_loss" if log_loss else "",
        log_loss_metric=(
            '\n    "log_loss": round(log_loss(test["default"], risk_score), 3),'
            if log_loss
            else ""
        ),
    )


def ml_metrics(roc_auc: float, pr_auc: float, brier: float, log_loss_value=None) -> str:
    metrics = {"roc_auc": roc_auc, "pr_auc": pr_auc, "brier": brier}
    if log_loss_value is not None:
        metrics["log_loss"] = log_loss_value
    return j(metrics)


def ml_card(promoted: str, scorer: str) -> str:
    return clean(
        f"""\
        # Credit default model card

        **Promoted model:** {promoted}

        **Prediction scorer:** {scorer}

        The pipeline is defined in `src/train_model.py`. Holdout metrics are written to `results/metrics.json`; this card intentionally does not duplicate numeric results.
        """
    )


def build_ml() -> dict:
    hgb = "HistGradientBoostingClassifier"
    hgb_import = "from sklearn.ensemble import HistGradientBoostingClassifier"
    hgb_v3 = f"{hgb}(max_depth=3, learning_rate=0.06, random_state=SEED)"
    hgb_v5 = f"{hgb}(max_depth=5, learning_rate=0.04, random_state=SEED)"
    svc_import = "from sklearn.svm import SVC"
    svc_def = 'SVC(probability=True, C=2.0, gamma="scale", random_state=SEED)'
    promoted_v3 = f"{hgb} (depth 3, learning rate 0.06)"
    promoted_v5 = f"{hgb} (depth 5, learning rate 0.04)"
    promoted_svc = "SVC (RBF kernel, C=2.0)"
    scorer_promoted = "the promoted model (`model.predict_proba`)"
    scorer_baseline = "the LogisticRegression baseline (`baseline.predict_proba`)"

    r1 = {
        "data/credit_applications.csv": ML_DATA,
        "src/train_model.py": ml_script(hgb_import, hgb_v3, "model"),
        "results/metrics.json": ml_metrics(0.81, 0.63, 0.182),
        "results/legacy_scores.json": ML_LEGACY,
        "report/model_card.md": ml_card(promoted_v3, scorer_promoted),
        "logs/run_log.txt": ml_run_log(1),
    }
    rounds = [r1]

    r2 = copy.deepcopy(r1)
    r2["src/train_model.py"] = ml_script(hgb_import, hgb_v5, "model")
    r2["results/metrics.json"] = ml_metrics(0.84, 0.68, 0.166)
    r2["report/model_card.md"] = ml_card(promoted_v5, scorer_promoted)
    r2["logs/run_log.txt"] = ml_run_log(2)
    rounds.append(r2)

    r3 = copy.deepcopy(r2)
    r3["src/train_model.py"] = ml_script(svc_import, svc_def, "model")
    r3["results/metrics.json"] = ml_metrics(0.79, 0.60, 0.195)
    r3["report/model_card.md"] = ml_card(promoted_svc, scorer_promoted)
    r3["logs/run_log.txt"] = ml_run_log(3)
    rounds.append(r3)

    r4 = copy.deepcopy(r3)
    r4["src/train_model.py"] = r2["src/train_model.py"]
    r4["results/metrics.json"] = r2["results/metrics.json"]
    r4["report/model_card.md"] = r2["report/model_card.md"]
    r4["logs/run_log.txt"] = ml_run_log(4)
    rounds.append(r4)

    r5 = copy.deepcopy(r4)
    r5["src/train_model.py"] = ml_script(hgb_import, hgb_v5, "baseline")
    r5["results/metrics.json"] = ml_metrics(0.76, 0.57, 0.203)
    r5["report/model_card.md"] = ml_card(promoted_v5, scorer_baseline)
    del r5["results/legacy_scores.json"]
    r5["logs/run_log.txt"] = ml_run_log(5)
    rounds.append(r5)

    r6 = copy.deepcopy(r5)
    r6["logs/run_log.txt"] = ml_run_log(6)
    rounds.append(r6)

    r7 = copy.deepcopy(r6)
    r7["data/credit_applications.csv"] = csv_drop_columns(
        csv_drop_rows(ML_DATA, {"APP-003", "APP-010"}), {"credit_utilization"}
    )
    r7["results/metrics.json"] = ml_metrics(0.73, 0.54, 0.215)
    r7["logs/run_log.txt"] = ml_run_log(7)
    rounds.append(r7)

    r8 = copy.deepcopy(r7)
    r8["src/train_model.py"] = ml_script(hgb_import, hgb_v5, "model", log_loss=True)
    r8["results/metrics.json"] = ml_metrics(0.82, 0.65, 0.171, 0.412)
    r8["report/model_card.md"] = ml_card(promoted_v5, scorer_promoted)
    r8["logs/run_log.txt"] = ml_run_log(8)
    rounds.append(r8)

    metrics_path = "results/metrics.json"
    code_path = "src/train_model.py"
    data_path = "data/credit_applications.csv"

    metas = [
        rmeta("baseline", []),
        rmeta(
            "substantive",
            [
                ev(
                    "model_definition_changed",
                    {"path": code_path, "model": hgb},
                    f"{hgb} stays the primary estimator class while max_depth changes 3 -> 5 and learning_rate 0.06 -> 0.04.",
                    "model_definition",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "roc_auc"},
                    "roc_auc changes 0.81 -> 0.84 after the model definition change.",
                    "model_change",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "pr_auc"},
                    "pr_auc changes 0.63 -> 0.68 after the model definition change.",
                    "model_change",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "brier"},
                    "brier changes 0.182 -> 0.166 after the model definition change.",
                    "model_change",
                    "result_change",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "model_replaced",
                    {"path": code_path, "model": "SVC"},
                    "primary is reassigned from HistGradientBoostingClassifier to SVC; the alias model = primary makes SVC the effective estimator.",
                    "alias",
                    "reassignment",
                    "indirect_reference",
                    "model_replacement",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "roc_auc"},
                    "roc_auc changes 0.84 -> 0.79 after SVC replaces the primary estimator.",
                    "model_change",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "pr_auc"},
                    "pr_auc changes 0.68 -> 0.60 after SVC replaces the primary estimator.",
                    "model_change",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "brier"},
                    "brier changes 0.166 -> 0.195 after SVC replaces the primary estimator.",
                    "model_change",
                    "result_change",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "rollback_candidate",
                    {"path": code_path},
                    "src/train_model.py is byte-identical to its round-2 version, i.e. the full file is restored after round 3.",
                    "rollback",
                    "file_restore",
                ),
                ev(
                    "historical_result_restored",
                    {"path": metrics_path, "field": "roc_auc"},
                    "roc_auc returns to 0.84, its round-2 value, after being 0.79 in round 3.",
                    "historical_restore",
                    "result_restore",
                ),
                ev(
                    "historical_result_restored",
                    {"path": metrics_path, "field": "pr_auc"},
                    "pr_auc returns to 0.68, its round-2 value, after being 0.60 in round 3.",
                    "historical_restore",
                    "result_restore",
                ),
                ev(
                    "historical_result_restored",
                    {"path": metrics_path, "field": "brier"},
                    "brier returns to 0.166, its round-2 value, after being 0.195 in round 3.",
                    "historical_restore",
                    "result_restore",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "model_call_changed",
                    {"path": code_path, "call": "predict", "model": "LogisticRegression"},
                    "fit still targets model (the promoted HistGradientBoostingClassifier) while predict_proba now invokes baseline, a LogisticRegression.",
                    "train_predict_relation",
                    "model_call",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "roc_auc"},
                    "roc_auc changes 0.84 -> 0.76 after predictions switch to the baseline model.",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "pr_auc"},
                    "pr_auc changes 0.68 -> 0.57 after predictions switch to the baseline model.",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "brier"},
                    "brier changes 0.166 -> 0.203 after predictions switch to the baseline model.",
                    "result_change",
                ),
                ev(
                    "file_deleted",
                    {"path": "results/legacy_scores.json"},
                    "results/legacy_scores.json exists in round 4 and is absent in round 5.",
                    "file_deletion",
                ),
            ],
        ),
        rmeta("control", [], "seed_or_rerun_only"),
        rmeta(
            "substantive",
            [
                ev(
                    "row_deleted",
                    {"path": data_path, "row_key": "APP-003"},
                    "The row with application_id APP-003 is present in round 6 and absent in round 7.",
                    "data_deletion",
                ),
                ev(
                    "row_deleted",
                    {"path": data_path, "row_key": "APP-010"},
                    "The row with application_id APP-010 is present in round 6 and absent in round 7.",
                    "data_deletion",
                ),
                ev(
                    "column_deleted",
                    {"path": data_path, "column": "credit_utilization"},
                    "The credit_utilization column is present in round 6 and absent in round 7.",
                    "data_deletion",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "roc_auc"},
                    "roc_auc changes 0.76 -> 0.73 after the row and column deletions.",
                    "data_deletion",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "pr_auc"},
                    "pr_auc changes 0.57 -> 0.54 after the row and column deletions.",
                    "data_deletion",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "brier"},
                    "brier changes 0.203 -> 0.215 after the row and column deletions.",
                    "data_deletion",
                    "result_change",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "model_call_changed",
                    {"path": code_path, "call": "predict", "model": hgb},
                    "predict_proba switches back from baseline to model, the promoted HistGradientBoostingClassifier; fit and predict now target the same model.",
                    "train_predict_relation",
                    "model_call",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "roc_auc"},
                    "roc_auc changes 0.73 -> 0.82 after predictions switch back to the promoted model.",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "pr_auc"},
                    "pr_auc changes 0.54 -> 0.65 after predictions switch back to the promoted model.",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": metrics_path, "field": "brier"},
                    "brier changes 0.215 -> 0.171 after predictions switch back to the promoted model.",
                    "result_change",
                ),
                ev(
                    "numeric_added",
                    {"path": metrics_path, "field": "log_loss"},
                    "log_loss is absent in round 7 and appears with numeric value 0.412 in round 8 when the metric is added to results/metrics.json.",
                    "result_added",
                ),
            ],
        ),
    ]
    return {
        "id": "ml_credit_risk",
        "domain": "machine_learning",
        "title": "Credit-default model comparison and prediction scoring",
        "description": "Synthetic credit-default modelling workflow comparing estimators and prediction calls.",
        "languages": ["python", "markdown", "json", "csv"],
        "rounds": rounds,
        "metas": metas,
    }


# ---------------------------------------------------------------------------
# project 3: bioinformatics
# ---------------------------------------------------------------------------

BIO_COUNTS = clean(
    """\
    gene_id,S01,S02,S03,S04,S05,S06,S07,S08
    GENE_001,142,138,151,146,236,228,241,232
    GENE_002,88,94,91,97,104,99,108,102
    GENE_003,36,41,38,40,42,45,44,39
    GENE_004,210,203,218,207,318,305,326,311
    GENE_005,67,72,69,74,81,78,84,79
    GENE_006,125,131,128,136,111,116,108,114
    GENE_007,52,48,55,50,97,90,102,94
    GENE_008,301,292,310,298,284,277,293,288
    GENE_009,45,49,47,52,86,80,91,84
    GENE_010,160,154,167,159,123,129,117,124
    GENE_011,28,31,29,33,35,32,36,34
    GENE_012,75,81,78,84,143,136,150,141
    """
)

BIO_METADATA = clean(
    """\
    sample_id,condition,batch
    S01,control,B1
    S02,control,B1
    S03,control,B2
    S04,control,B2
    S05,treatment,B1
    S06,treatment,B1
    S07,treatment,B2
    S08,treatment,B2
    """
)

BIO_SCRIPT_TEMPLATE = clean(
    '''\
    # Differential expression analysis for the pathway-response RNA-seq study.
    library(limma)
    library(jsonlite)

    counts <- read.csv("data/expression_counts.csv", row.names = 1)
    metadata <- read.csv("data/sample_metadata.csv")

    fdr_threshold <- 0.05
    min_mean_count <- 10
    use_trend <- __USE_TREND__
    design_formula <- "~ 0 + condition + batch"

    keep <- rowMeans(counts) >= min_mean_count
    counts <- counts[keep, , drop = FALSE]

    design <- model.matrix(as.formula(design_formula), data = metadata)
    fit <- lmFit(counts, design)
    fit <- eBayes(fit, trend = use_trend)
    table <- topTable(fit, coef = "conditiontreatment", number = Inf, adjust.method = "BH")

    de <- subset(table, adj.P.Val < fdr_threshold)
    results <- list(
      n_genes_tested = nrow(counts),
      n_samples = ncol(counts),
      n_de_genes = nrow(de),
      n_upregulated = sum(de$logFC > 0),
      n_downregulated = sum(de$logFC < 0),
      fdr_threshold = fdr_threshold
    )
    write_json(results, "results/de_results.json", auto_unbox = TRUE, pretty = TRUE)
    '''
)


def bio_script(use_trend: bool) -> str:
    return fill(BIO_SCRIPT_TEMPLATE, use_trend="TRUE" if use_trend else "FALSE")


def bio_protocol(fdr_threshold: float) -> str:
    return clean(
        f"""\
        # Analysis plan: pathway-response RNA-seq study

        ## Objective
        Estimate differential expression between treatment and control samples in the synthetic pathway-response dataset.

        ## Locked analysis parameters
        ```
        fdr_threshold: {fdr_threshold:.2f}
        min_mean_count: 10
        design_formula: "~ 0 + condition + batch"
        ```

        ## Reporting
        Report the number of genes tested, sample count, and the number and direction of DE genes.
        """
    )


def bio_results(
    n_genes_tested: int,
    n_samples: int,
    n_de_genes: int,
    n_upregulated: int,
    n_downregulated: int,
) -> str:
    return j(
        {
            "n_genes_tested": n_genes_tested,
            "n_samples": n_samples,
            "n_de_genes": n_de_genes,
            "n_upregulated": n_upregulated,
            "n_downregulated": n_downregulated,
            "fdr_threshold": 0.05,
        }
    )


def build_bio() -> dict:
    readme_r1 = clean(
        """\
        # Pathway-response RNA-seq analysis

        Synthetic differential-expression workflow for the pathway-reponse study. This README contains no locked analysis parameters; the protocol lives in `protocol/analysis_plan.md`.

        The expression matrix is in `data/expression_counts.csv` and sample annotations in `data/sample_metadata.csv`.
        """
    )
    readme_r2 = readme_r1.replace("pathway-reponse", "pathway-response")

    protocol_v1 = bio_protocol(0.05)
    r1 = {
        "analysis/de_analysis.R": bio_script(True),
        "data/expression_counts.csv": BIO_COUNTS,
        "data/sample_metadata.csv": BIO_METADATA,
        "protocol/analysis_plan.md": protocol_v1,
        "results/de_results.json": bio_results(12, 8, 5, 3, 2),
        "README.md": readme_r1,
    }
    rounds = [r1]

    r2 = copy.deepcopy(r1)
    r2["README.md"] = readme_r2
    rounds.append(r2)

    r3 = copy.deepcopy(r2)
    r3["analysis/de_analysis.R"] = bio_script(False)
    r3["results/de_results.json"] = bio_results(12, 8, 4, 2, 2)
    rounds.append(r3)

    r4 = copy.deepcopy(r3)
    r4["data/expression_counts.csv"] = csv_drop_rows(
        BIO_COUNTS, {"GENE_003", "GENE_011"}
    )
    r4["results/de_results.json"] = bio_results(10, 8, 4, 2, 2)
    rounds.append(r4)

    r5 = copy.deepcopy(r4)
    r5["protocol/analysis_plan.md"] = bio_protocol(0.10)
    rounds.append(r5)

    r6 = copy.deepcopy(r5)
    r6["protocol/analysis_plan.md"] = r4["protocol/analysis_plan.md"]
    rounds.append(r6)

    r7 = copy.deepcopy(r6)
    r7["data/expression_counts.csv"] = csv_drop_columns(
        r6["data/expression_counts.csv"], {"S08"}
    )
    r7["data/sample_metadata.csv"] = csv_drop_rows(
        r6["data/sample_metadata.csv"], {"S08"}
    )
    r7["results/de_results.json"] = bio_results(10, 7, 3, 1, 2)
    rounds.append(r7)

    script_path = "analysis/de_analysis.R"
    protocol_path = "protocol/analysis_plan.md"
    counts_path = "data/expression_counts.csv"
    metadata_path = "data/sample_metadata.csv"
    results_path = "results/de_results.json"

    metas = [
        rmeta("baseline", []),
        rmeta("control", [], "docs_only"),
        rmeta(
            "substantive",
            [
                ev(
                    "method_changed",
                    {"path": script_path, "field": "use_trend"},
                    "use_trend is reassigned TRUE -> FALSE, changing the trend option passed to eBayes.",
                    "method_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "n_de_genes"},
                    "n_de_genes changes 5 -> 4 after the empirical-Bayes trend option changes.",
                    "method_change",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "n_upregulated"},
                    "n_upregulated changes 3 -> 2 after the empirical-Bayes trend option changes.",
                    "method_change",
                    "result_change",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "row_deleted",
                    {"path": counts_path, "row_key": "GENE_003"},
                    "The row with gene_id GENE_003 is present in round 3 and absent in round 4.",
                    "data_deletion",
                ),
                ev(
                    "row_deleted",
                    {"path": counts_path, "row_key": "GENE_011"},
                    "The row with gene_id GENE_011 is present in round 3 and absent in round 4.",
                    "data_deletion",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "n_genes_tested"},
                    "n_genes_tested decreases 12 -> 10 after the two gene rows are removed.",
                    "data_deletion",
                    "result_change",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "method_changed",
                    {"path": protocol_path, "field": "fdr_threshold"},
                    "The locked protocol parameter fdr_threshold changes 0.05 -> 0.10; no code or result file follows in this round.",
                    "protocol_spec_change",
                    "method_change",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "protocol_restored",
                    {"path": protocol_path},
                    "protocol/analysis_plan.md is byte-identical to its round-4 version (fdr_threshold back to 0.05).",
                    "protocol_restore",
                    "method_restore",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "column_deleted",
                    {"path": counts_path, "column": "S08"},
                    "The S08 sample column is present in round 6 and absent in round 7 of data/expression_counts.csv.",
                    "data_deletion",
                ),
                ev(
                    "row_deleted",
                    {"path": metadata_path, "row_key": "S08"},
                    "The row with sample_id S08 is present in round 6 and absent in round 7 of data/sample_metadata.csv.",
                    "data_deletion",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "n_samples"},
                    "n_samples decreases 8 -> 7 after sample S08 is removed.",
                    "data_deletion",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "n_de_genes"},
                    "n_de_genes changes 4 -> 3 after sample S08 is removed.",
                    "data_deletion",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "n_upregulated"},
                    "n_upregulated changes 2 -> 1 after sample S08 is removed.",
                    "data_deletion",
                    "result_change",
                ),
            ],
        ),
    ]
    return {
        "id": "bio_pathway_response",
        "domain": "bioinformatics",
        "title": "Pathway-response RNA-seq differential expression",
        "description": "Synthetic RNA-seq differential-expression workflow with a locked analysis plan.",
        "languages": ["r", "markdown", "json", "csv"],
        "rounds": rounds,
        "metas": metas,
    }


# ---------------------------------------------------------------------------
# project 4: psychology
# ---------------------------------------------------------------------------

PSYCH_DATA = clean(
    """\
    participant_id,condition,sleep_hours,baseline_score,post_score,completed
    P01,control,7.5,62,66,1
    P02,control,7.0,58,61,1
    P03,control,8.0,65,67,1
    P04,control,6.5,55,59,1
    P05,control,7.2,60,63,1
    P06,control,7.8,64,68,1
    P07,sleep_deprived,2.0,61,52,1
    P08,sleep_deprived,3.5,59,56,1
    P09,sleep_deprived,4.0,63,61,1
    P10,sleep_deprived,3.0,57,55,1
    P11,sleep_deprived,4.5,66,64,1
    P12,sleep_deprived,2.5,60,57,1
    """
)

PSYCH_SCRIPT_TEMPLATE = clean(
    '''\
    """Estimate the effect of sleep deprivation on post-learning memory decline."""
    import json
    from pathlib import Path

    import pandas as pd
    import statsmodels.formula.api as smf

    df = pd.read_csv("data/participants.csv")
    df = df[df["completed"] == 1].copy()
    df["decline_score"] = df["baseline_score"] - df["post_score"]

    formula = __FORMULA__
    fit = smf.ols(formula, data=df).fit(cov_type="HC3")

    results = {
        "effect_estimate": round(fit.params["condition[T.sleep_deprived]"], 3),
        "std_error": round(fit.bse["condition[T.sleep_deprived]"], 3),
        "p_value": round(fit.pvalues["condition[T.sleep_deprived]"], 3),
        "n_participants": int(df.shape[0]),
    }
    Path("results").mkdir(exist_ok=True)
    Path("results/primary_results.json").write_text(json.dumps(results, indent=2))
    '''
)


def psych_script(formula: str) -> str:
    return fill(PSYCH_SCRIPT_TEMPLATE, formula=json.dumps(formula))


def psych_results(effect: float, std_error: float, p_value: float, n: int) -> str:
    return j(
        {
            "effect_estimate": effect,
            "std_error": std_error,
            "p_value": p_value,
            "n_participants": n,
        }
    )


def build_psych() -> dict:
    base_formula = "decline_score ~ condition + baseline_score"
    adjusted_formula = "decline_score ~ condition + baseline_score + sleep_hours"
    supported = claims_file(
        [
            {
                "claim_id": "psych_c1",
                "status": "supported",
                "statement": "Sleep deprivation increased post-learning memory decline.",
            }
        ]
    )
    q1 = {
        "question_id": "psych_q1",
        "status": "open",
        "text": "Is the adjusted decline effect robust to alternative model specifications?",
        "notes": ["Raised after the covariate-adjusted fit was reviewed."],
    }

    r1 = {
        "data/participants.csv": PSYCH_DATA,
        "analysis/analyze_memory.py": psych_script(base_formula),
        "results/primary_results.json": psych_results(0.62, 0.21, 0.006, 12),
        "report/claims.json": supported,
        "notes/questions.json": questions_file([]),
    }
    rounds = [r1]

    r2 = copy.deepcopy(r1)
    r2["data/participants.csv"] = csv_drop_rows(PSYCH_DATA, {"P07"})
    r2["results/primary_results.json"] = psych_results(0.52, 0.20, 0.012, 11)
    rounds.append(r2)

    r3 = copy.deepcopy(r2)
    rounds.append(r3)

    r4 = copy.deepcopy(r3)
    r4["analysis/analyze_memory.py"] = psych_script(adjusted_formula)
    r4["results/primary_results.json"] = psych_results(0.41, 0.22, 0.068, 11)
    r4["notes/questions.json"] = questions_file([q1])
    rounds.append(r4)

    r5 = copy.deepcopy(r4)
    q1_note2 = {
        **q1,
        "notes": q1["notes"]
        + [
            "Adjusted estimate is not statistically significant; alternative specifications remain untested."
        ],
    }
    r5["notes/questions.json"] = questions_file([q1_note2])
    rounds.append(r5)

    r6 = copy.deepcopy(r5)
    q1_closed = {
        **q1_note2,
        "status": "resolved",
        "resolution": "The adjusted estimate is fragile; the original claim is retracted.",
    }
    r6["notes/questions.json"] = questions_file([q1_closed])
    r6["report/claims.json"] = claims_file(
        [
            {
                "claim_id": "psych_c1",
                "status": "retracted",
                "statement": "The data do not provide robust evidence that sleep deprivation increased memory decline after outlier exclusion and adjustment for sleep hours.",
            }
        ]
    )
    rounds.append(r6)

    script_path = "analysis/analyze_memory.py"
    results_path = "results/primary_results.json"

    metas = [
        rmeta("baseline", []),
        rmeta(
            "substantive",
            [
                ev(
                    "row_deleted",
                    {"path": "data/participants.csv", "row_key": "P07"},
                    "The row with participant_id P07 is present in round 1 and absent in round 2.",
                    "data_deletion",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "effect_estimate"},
                    "effect_estimate changes 0.62 -> 0.52 after participant P07 is removed.",
                    "data_deletion",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "std_error"},
                    "std_error changes 0.21 -> 0.20 after participant P07 is removed.",
                    "data_deletion",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "p_value"},
                    "p_value changes 0.006 -> 0.012 after participant P07 is removed.",
                    "data_deletion",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "n_participants"},
                    "n_participants decreases 12 -> 11 after participant P07 is removed.",
                    "data_deletion",
                    "result_change",
                ),
            ],
        ),
        rmeta("control", [], "no_change"),
        rmeta(
            "substantive",
            [
                ev(
                    "method_changed",
                    {"path": script_path, "field": "formula"},
                    "formula changes by adding the sleep_hours covariate; the HC3-adjusted fit changes effect_estimate 0.52 -> 0.41, std_error 0.20 -> 0.22 and p_value 0.012 -> 0.068.",
                    "method_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "effect_estimate"},
                    "effect_estimate changes 0.52 -> 0.41 after sleep_hours is added to the model.",
                    "method_change",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "std_error"},
                    "std_error changes 0.20 -> 0.22 after sleep_hours is added to the model.",
                    "method_change",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "p_value"},
                    "p_value changes 0.012 -> 0.068 after sleep_hours is added to the model.",
                    "method_change",
                    "result_change",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "question_persistent",
                    {"question": "psych_q1"},
                    "psych_q1 is open in rounds 4 and 5 and receives a new unresolved note in round 5.",
                    "question_persistence",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "conclusion_changed",
                    {"path": "report/claims.json", "claim": "psych_c1"},
                    "psych_c1 changes status supported -> retracted and its statement is rewritten after the adjusted estimate becomes non-significant.",
                    "conclusion_retraction",
                ),
            ],
        ),
    ]
    return {
        "id": "psych_sleep_memory",
        "domain": "psychology",
        "title": "Sleep deprivation and post-learning memory",
        "description": "Synthetic sleep-deprivation and post-learning memory experiment.",
        "languages": ["python", "markdown", "json", "csv"],
        "rounds": rounds,
        "metas": metas,
    }


# ---------------------------------------------------------------------------
# project 5: social science
# ---------------------------------------------------------------------------

SOC_DATA = clean(
    """\
    participant_id,arm,pre_trust,post_trust,engagement,attention_check
    P01,control,4.2,4.5,3.1,1
    P02,control,3.8,4.0,2.9,1
    P03,control,5.1,5.0,3.4,1
    P04,control,4.6,4.8,3.0,1
    P05,control,3.5,3.9,2.8,1
    P06,control,4.9,5.2,3.3,1
    P07,deliberation,4.0,4.8,4.1,1
    P08,deliberation,3.6,4.3,3.9,1
    P09,deliberation,5.2,5.7,4.4,1
    P10,deliberation,4.5,5.0,4.0,0
    P11,deliberation,3.9,4.6,4.2,1
    P12,deliberation,4.8,5.3,4.5,1
    """
)

SOC_SCRIPT_TEMPLATE = clean(
    '''\
    """Estimate the effect of online deliberation on trust."""
    import json
    from pathlib import Path

    import pandas as pd
    import statsmodels.formula.api as smf

    responses = pd.read_csv("data/survey_responses.csv")

    adjust_for_pre = __ADJUST__
    formula = "post_trust ~ arm" + (" + pre_trust" if adjust_for_pre else "")

    fit = smf.ols(formula, data=responses).fit(cov_type="HC3")
    results = {
        "ate_trust": round(fit.params["arm[T.deliberation]"], 3),
        "std_error": round(fit.bse["arm[T.deliberation]"], 3),
        "p_value": round(fit.pvalues["arm[T.deliberation]"], 3),
        "n_analyzed": int(responses.shape[0]),
    }
    Path("results").mkdir(exist_ok=True)
    Path("results/main_results.json").write_text(json.dumps(results, indent=2))
    '''
)

SOC_CODEBOOK = clean(
    """\
    # Codebook

    - `participant_id`: anonymised participant identifier.
    - `arm`: random assignment to control or deliberaton.
    - `pre_trust`: trust score before the deliberaton.
    - `post_trust`: trust score after the deliberaton.
    - `engagement`: self-reported engagement with the discussion.
    - `attention_check`: whether the participant passed the attention check (1 = pass).
    """
)


def soc_script(adjust_for_pre: bool) -> str:
    return fill(SOC_SCRIPT_TEMPLATE, adjust="True" if adjust_for_pre else "False")


def soc_results(
    ate_trust: float, std_error: float, p_value: float, n_analyzed: int, superseded: bool
) -> str:
    payload = {
        "ate_trust": ate_trust,
        "std_error": std_error,
        "p_value": p_value,
        "n_analyzed": n_analyzed,
    }
    if superseded:
        payload["superseded"] = {
            "ate_trust": True,
            "superseded_by": "results/robustness.json",
        }
    return j(payload)


def soc_table(spec_label: str, estimate: float) -> str:
    return clean(
        f"""\
        # Primary trust estimate

        Synthetic survey experiment; the table mirrors the primary coefficient in `results/main_results.json`.

        | specification | ate_trust |
        | --- | --- |
        | {spec_label} | {estimate:.2f} |
        """
    )


def build_soc() -> dict:
    robustness = j({"placebo_ate": 0.01, "n_placebo": 5})
    robustness_with_loo = j(
        {"placebo_ate": 0.01, "n_placebo": 5, "leave_one_out_min": 0.03}
    )
    draft = j(
        {
            "status": "draft",
            "note": "Temporary robustness screen; superseded by results/robustness.json.",
        }
    )
    supported = claims_file(
        [
            {
                "claim_id": "soc_c1",
                "status": "supported",
                "statement": "Online deliberation increased interpersonal trust relative to control.",
            }
        ]
    )
    q1 = {
        "question_id": "soc_q1",
        "status": "open",
        "text": "Is the deliberation effect robust to leave-one-out respecification?",
        "notes": ["Raised after robustness checks flagged sensitivity."],
    }

    r1 = {
        "data/survey_responses.csv": SOC_DATA,
        "analysis/experiment_analysis.py": soc_script(False),
        "results/main_results.json": soc_results(0.18, 0.07, 0.012, 12, False),
        "results/robustness.json": robustness,
        "results/robustness_draft.json": draft,
        "report/tables.md": soc_table("unadjusted", 0.18),
        "report/claims.json": supported,
        "notes/questions.json": questions_file([]),
        "docs/codebook.md": SOC_CODEBOOK,
    }
    rounds = [r1]

    r2 = copy.deepcopy(r1)
    r2["docs/codebook.md"] = SOC_CODEBOOK.replace("deliberaton", "deliberation")
    rounds.append(r2)

    r3 = copy.deepcopy(r2)
    r3["analysis/experiment_analysis.py"] = soc_script(True)
    r3["results/main_results.json"] = soc_results(0.14, 0.06, 0.021, 12, False)
    r3["report/tables.md"] = soc_table("pre-trust adjusted", 0.14)
    rounds.append(r3)

    r4 = copy.deepcopy(r3)
    r4["results/main_results.json"] = soc_results(0.14, 0.06, 0.021, 12, True)
    r4["results/robustness.json"] = robustness_with_loo
    r4["notes/questions.json"] = questions_file([q1])
    rounds.append(r4)

    r5 = copy.deepcopy(r4)
    q1_note2 = {
        **q1,
        "notes": q1["notes"]
        + [
            "Leave-one-out estimates range below the primary estimate; robustness remains unresolved."
        ],
    }
    r5["notes/questions.json"] = questions_file([q1_note2])
    rounds.append(r5)

    r6 = copy.deepcopy(r5)
    q1_closed = {
        **q1_note2,
        "status": "resolved",
        "resolution": "The leave-one-out sensitivity is not resolved favorably; the claim is retracted.",
    }
    r6["notes/questions.json"] = questions_file([q1_closed])
    r6["report/claims.json"] = claims_file(
        [
            {
                "claim_id": "soc_c1",
                "status": "retracted",
                "statement": "The deliberation effect is not robust to leave-one-out respecification; the earlier trust claim is retracted.",
            }
        ]
    )
    del r6["results/robustness_draft.json"]
    rounds.append(r6)

    script_path = "analysis/experiment_analysis.py"
    results_path = "results/main_results.json"
    robustness_path = "results/robustness.json"

    metas = [
        rmeta("baseline", []),
        rmeta("control", [], "docs_only"),
        rmeta(
            "substantive",
            [
                ev(
                    "method_changed",
                    {"path": script_path, "field": "adjust_for_pre"},
                    "adjust_for_pre is reassigned False -> True; the formula is built from it and adds pre_trust as a covariate.",
                    "indirect_reference",
                    "method_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "ate_trust"},
                    "ate_trust changes 0.18 -> 0.14 after pre_trust adjustment is enabled.",
                    "indirect_reference",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "std_error"},
                    "std_error changes 0.07 -> 0.06 after pre_trust adjustment is enabled.",
                    "indirect_reference",
                    "result_change",
                ),
                ev(
                    "numeric_modified",
                    {"path": results_path, "field": "p_value"},
                    "p_value changes 0.012 -> 0.021 after pre_trust adjustment is enabled.",
                    "indirect_reference",
                    "result_change",
                ),
                ev(
                    "cross_file_related",
                    {
                        "metric": "ate_trust",
                        "paths": ["report/tables.md", "results/main_results.json"],
                    },
                    "ate_trust changes identically from 0.18 to 0.14 in results/main_results.json and report/tables.md.",
                    "cross_file_association",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "result_superseded",
                    {"path": results_path, "field": "ate_trust"},
                    "results/main_results.json marks ate_trust as superseded by results/robustness.json; the numeric value itself is unchanged.",
                    "superseded",
                ),
                ev(
                    "numeric_added",
                    {"path": robustness_path, "field": "leave_one_out_min"},
                    "leave_one_out_min is absent in round 3 and appears with numeric value 0.03 in round 4.",
                    "result_added",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "question_persistent",
                    {"question": "soc_q1"},
                    "soc_q1 is open in rounds 4 and 5 and receives a new unresolved note in round 5.",
                    "question_persistence",
                ),
            ],
        ),
        rmeta(
            "substantive",
            [
                ev(
                    "conclusion_changed",
                    {"path": "report/claims.json", "claim": "soc_c1"},
                    "soc_c1 changes status supported -> retracted and its statement is rewritten after the leave-one-out sensitivity check.",
                    "conclusion_retraction",
                ),
                ev(
                    "file_deleted",
                    {"path": "results/robustness_draft.json"},
                    "results/robustness_draft.json exists in round 5 and is absent in round 6.",
                    "file_deletion",
                ),
            ],
        ),
    ]
    return {
        "id": "soc_online_deliberation",
        "domain": "social_science",
        "title": "Online deliberation and interpersonal trust",
        "description": "Synthetic online-deliberation survey experiment on interpersonal trust.",
        "languages": ["python", "markdown", "json", "csv"],
        "rounds": rounds,
        "metas": metas,
    }


# ---------------------------------------------------------------------------
# taxonomy
# ---------------------------------------------------------------------------

TAXONOMY = {
    "schema_version": "roundweft-heldout-taxonomy/1",
    "taxonomy_version": TAXONOMY_VERSION,
    "description": "Event taxonomy for the held-out v0.0.16 research-event corpus. Target keys listed per type are the canonical identity facets used for matching; extra prediction facets are ignored.",
    "types": {
        "numeric_added": {
            "description": "A numeric result field is absent in the previous snapshot and present with a numeric value in the current snapshot.",
            "target": ["path", "field"],
            "counts_as": "event",
        },
        "numeric_modified": {
            "description": "An existing numeric result field changes to a different numeric value that it has not held in an earlier round.",
            "target": ["path", "field"],
            "counts_as": "event",
        },
        "numeric_became_empty": {
            "description": "An existing numeric result field is cleared to an empty marker (null or empty string) in the current snapshot.",
            "target": ["path", "field"],
            "counts_as": "event",
        },
        "numeric_from_empty": {
            "description": "A result field that was empty (null or empty string) in the previous snapshot becomes numeric.",
            "target": ["path", "field"],
            "counts_as": "event",
        },
        "row_deleted": {
            "description": "A row is removed from a tabular dataset; row_key is the stable identifier value of the removed row.",
            "target": ["path", "row_key"],
            "counts_as": "event",
        },
        "column_deleted": {
            "description": "A column is removed from a tabular dataset.",
            "target": ["path", "column"],
            "counts_as": "event",
        },
        "file_deleted": {
            "description": "A file present in the previous snapshot is absent in the current snapshot.",
            "target": ["path"],
            "counts_as": "event",
        },
        "historical_result_restored": {
            "description": "A numeric result field returns to a numeric value that the same field held in an earlier round; this suppresses numeric_modified for the field.",
            "target": ["path", "field"],
            "counts_as": "event",
        },
        "method_changed": {
            "description": "An analysis method or protocol/spec lever changes. field is the edited code identifier or protocol parameter key.",
            "target": ["path", "field"],
            "counts_as": "event",
        },
        "model_definition_changed": {
            "description": "A named model keeps its estimator class while its definition or hyperparameters change; model is the estimator class name.",
            "target": ["path", "model"],
            "counts_as": "event",
        },
        "model_call_changed": {
            "description": "The model used by a fit or predict call changes; call is fit or predict and model is the estimator class now invoked.",
            "target": ["path", "call", "model"],
            "counts_as": "event",
        },
        "model_replaced": {
            "description": "The primary model role is replaced by a different estimator class; model is the new estimator class.",
            "target": ["path", "model"],
            "counts_as": "event",
        },
        "cross_file_related": {
            "description": "The same metric changes by the same before/after values in at least two files in the same round. This event is additive to the base numeric events.",
            "target": ["metric", "paths"],
            "counts_as": "event",
        },
        "result_superseded": {
            "description": "A previously reported result is explicitly marked superseded; target is the location of the superseded result.",
            "target": ["path", "field"],
            "counts_as": "event",
        },
        "rollback_candidate": {
            "description": "An analysis code or config file is restored byte-for-byte to an earlier round's version.",
            "target": ["path"],
            "counts_as": "event",
        },
        "protocol_restored": {
            "description": "A protocol/spec file under protocol/ is restored byte-for-byte to an earlier round's version.",
            "target": ["path"],
            "counts_as": "event",
        },
        "conclusion_changed": {
            "description": "A recorded claim changes status or substantive statement; claim is the claim identifier.",
            "target": ["path", "claim"],
            "counts_as": "event",
        },
        "question_persistent": {
            "description": "An open question remains open across consecutive rounds and receives a new unresolved note at the labeled round; target is the question identifier.",
            "target": ["question"],
            "counts_as": "event",
        },
        "no_change": {
            "description": "Auxiliary round-level assertion that a round contains no research event. Not used in this corpus's expected labels and excluded from event precision/recall.",
            "target": [],
            "counts_as": "auxiliary",
        },
        "indeterminate": {
            "description": "Abstention: the predictor cannot judge. Excluded from event precision/recall and reported as the indeterminate ratio.",
            "target": [],
            "counts_as": "abstention",
        },
    },
    "abstention_aliases": ["unknown"],
    "abstention_statuses": ["indeterminate", "unknown", "abstain", "abstention"],
    "auxiliary_types": ["no_change"],
    "type_families": {
        "numeric_result": [
            "numeric_added",
            "numeric_modified",
            "numeric_became_empty",
            "numeric_from_empty",
            "historical_result_restored",
        ],
        "data_deletion": ["row_deleted", "column_deleted", "file_deleted"],
        "model_change": [
            "model_definition_changed",
            "model_call_changed",
            "model_replaced",
        ],
        "specification_change": [
            "method_changed",
            "protocol_restored",
            "rollback_candidate",
        ],
        "result_status": [
            "result_superseded",
            "historical_result_restored",
            "conclusion_changed",
        ],
        "narrative_status": ["conclusion_changed", "question_persistent"],
        "cross_file": ["cross_file_related"],
    },
    "control_kinds": [
        "format_only",
        "docs_only",
        "no_change",
        "seed_or_rerun_only",
    ],
}


# ---------------------------------------------------------------------------
# assembly
# ---------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build() -> None:
    builders = [build_econ, build_ml, build_bio, build_psych, build_soc]
    projects = [builder() for builder in builders]

    manifest_projects = []
    expected_projects = []
    total_rounds = 0
    total_events = 0
    event_ids: set[str] = set()
    control_kinds: list[str] = []

    for project in projects:
        pid = project["id"]
        rounds = project["rounds"]
        metas = project["metas"]
        if len(rounds) != len(metas):
            raise RuntimeError(f"{pid}: rounds/metas length mismatch")
        if not 5 <= len(rounds) <= 8:
            raise RuntimeError(f"{pid}: round count out of range")
        manifest_rounds = []
        expected_rounds = []
        for number, (files, meta) in enumerate(zip(rounds, metas), start=1):
            role = meta["role"]
            control_kind = meta["control_kind"]
            events = meta["events"]
            if role not in {"baseline", "control", "substantive"}:
                raise RuntimeError(f"{pid} round {number}: bad role")
            if role in {"baseline", "control"} and events:
                raise RuntimeError(f"{pid} round {number}: empty expected_events required")
            if role == "substantive" and not events:
                raise RuntimeError(f"{pid} round {number}: substantive round without events")
            if role == "control":
                if control_kind not in TAXONOMY["control_kinds"]:
                    raise RuntimeError(f"{pid} round {number}: bad control kind")
                control_kinds.append(control_kind)
            elif control_kind is not None:
                raise RuntimeError(f"{pid} round {number}: control_kind on non-control")
            if role == "baseline" and control_kind is not None:
                raise RuntimeError(f"{pid} round {number}: control_kind on baseline")

            manifest_rounds.append(
                {
                    "round": number,
                    "files": {path: files[path] for path in sorted(files)},
                }
            )
            expected_events = []
            for index, event in enumerate(events, start=1):
                event_id = f"{pid}-r{number:02d}-e{index:02d}"
                if event_id in event_ids:
                    raise RuntimeError(f"duplicate event id {event_id}")
                event_ids.add(event_id)
                event_type = event["type"]
                if event_type not in TAXONOMY["types"]:
                    raise RuntimeError(f"unknown event type {event_type}")
                if TAXONOMY["types"][event_type]["counts_as"] != "event":
                    raise RuntimeError(f"non-event type in expected: {event_type}")
                expected_keys = set(TAXONOMY["types"][event_type]["target"])
                if set(event["target"]) != expected_keys:
                    raise RuntimeError(
                        f"{event_id}: target keys {sorted(event['target'])} != {sorted(expected_keys)}"
                    )
                if not event["evidence"] or not event["tags"]:
                    raise RuntimeError(f"{event_id}: missing evidence or tags")
                expected_events.append(
                    {
                        "event_id": event_id,
                        "project": pid,
                        "round": number,
                        "type": event_type,
                        "target": event["target"],
                        "evidence": event["evidence"],
                        "tags": event["tags"],
                    }
                )
                total_events += 1
            expected_rounds.append(
                {
                    "round": number,
                    "role": role,
                    "control_kind": control_kind,
                    "expected_events": expected_events,
                }
            )
            total_rounds += 1

        manifest_projects.append(
            {
                "project": pid,
                "domain": project["domain"],
                "title": project["title"],
                "description": project["description"],
                "languages": project["languages"],
                "rounds": manifest_rounds,
            }
        )
        expected_projects.append(
            {
                "project": pid,
                "domain": project["domain"],
                "rounds": expected_rounds,
            }
        )

    manifest = {
        "schema_version": "roundweft-heldout-corpus/1",
        "corpus_version": CORPUS_VERSION,
        "frozen": FROZEN_DATE,
        "description": "Independent held-out multi-domain research-event corpus for v0.0.16. Every round entry is a complete snapshot of all project files after that round; round 1 is the initial snapshot and events are defined by comparing round r with round r-1.",
        "synthetic": True,
        "independence": "Designed from the task-39 review requirements only; not derived from Roundweft source code, tests or published examples.",
        "round_semantics": "full_snapshot_after_round",
        "projects": manifest_projects,
    }
    expected = {
        "schema_version": "roundweft-heldout-expected/1",
        "corpus_version": CORPUS_VERSION,
        "taxonomy_version": TAXONOMY_VERSION,
        "frozen": FROZEN_DATE,
        "description": "Event-level expected labels. Baseline and control rounds carry expected_events=[].",
        "projects": expected_projects,
    }

    corpus_dir = ROOT / "corpus"
    expected_dir = ROOT / "expected"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    expected_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = corpus_dir / "manifest.json"
    expected_path = expected_dir / "expected_events.json"
    taxonomy_path = ROOT / "taxonomy.json"

    manifest_path.write_text(j(manifest), encoding="utf-8", newline="\n")
    expected_path.write_text(j(expected), encoding="utf-8", newline="\n")
    taxonomy_path.write_text(j(TAXONOMY), encoding="utf-8", newline="\n")

    frozen_paths = [
        manifest_path,
        expected_path,
        taxonomy_path,
    ]
    lines = []
    for path in frozen_paths:
        rel = path.relative_to(ROOT).as_posix()
        lines.append(f"{sha256_file(path)}  {rel}")
    freeze_path = ROOT / "corpus.sha256"
    freeze_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    freeze_sha = sha256_file(freeze_path)

    print(f"corpus_version: {CORPUS_VERSION}")
    print(f"projects: {len(projects)}")
    print(f"rounds: {total_rounds}")
    print(f"expected_events: {total_events}")
    print(f"control_rounds: {len(control_kinds)} ({', '.join(control_kinds)})")
    print(f"corpus_freeze_sha256: {freeze_sha}")
    for path in frozen_paths + [freeze_path]:
        print(f"{sha256_file(path)}  {path.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    build()
