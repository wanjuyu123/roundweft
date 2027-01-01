"""Deterministic research-history brief for Roundweft reports.

The product's audit report answers "what does the audit think about each
round?".  A researcher reading a 20-30 round project also needs the story:
what changed between rounds, which results moved, what the notes or paper now
say, and which claims the audit says changed.  This module provides that story
as a deterministic, read-only layer over:

* the audit dataset (round titles, claim changes and claim statements),
* per-round historical evidence views from :mod:`roundweft.round_evidence`,
* optional mechanical observations from :mod:`roundweft.observations`, and
* optional verification reports from :func:`roundweft.verification.run_verification`.

No model is called, no network is used and no project file is written.  The
available round views are read only; paths are resolved inside each view root
and files larger than the parsing cap are skipped with a recorded limitation.
Natural-language excerpts are added lines matched mechanically; they are
candidates, never verified semantics.  A code change is not evidence of
execution and a result file is not evidence of which code generated it.

Public API
----------
``HISTORY_VERSION``
    Schema version of the returned dictionary.
``build_round_history(*, audit, round_evidence=None, observations=None,
verification=None, max_recent=4)``
    Build the JSON-safe research-history brief.
``render_round_history_html(history, *, recent_limit=4)``
    Render a self-contained HTML section (``#research-history``) with scoped
    ``.rh-`` styles.  Every dynamic string is HTML-escaped.

Extraction rules (v0.1)
-----------------------
Numeric tables
    ``.csv``, ``.tsv``, ``.tab``, ``.xlsx``/``.xlsm`` and ``.dta`` files are
    parsed (at most 5 MB per file, 5000 data rows and 100 columns; delimited
    text accepts UTF-8/UTF-16 BOM).  Adjacent rounds are compared only when both
    historical views are available.  Rows are matched by the shortest prefix of
    non-numeric columns that is non-empty and unique on both sides; without such
    a key, rows are matched by position only when the header and row count are
    identical (``matching="row_order"``).  Numeric cells on both sides are
    compared as finite floats with tolerance 1e-9.  XLSX workbooks use the first
    worksheet and cached formula values; Stata DTA 117/118 files use variable
    names as the header and observations as rows (missing values are empty;
    value labels are not applied).  Locators are ``row=<1-based physical line>``
    for delimited text (header is line 1), ``row=<1-based physical worksheet
    row>`` for XLSX, and ``row=<1-based observation number>`` for DTA.  Parquet,
    SAS, SPSS, R data, legacy ``.xls``, ODS and other formats are never parsed.
Methods
    Code files (``.do``/``.ado``/``.py``/``.r``/``.jl``/``.m``/``.ipynb`` and
    similar) are scanned line by line after stripping line comments.  Method
    signals are pattern-based: OLS, IV/2SLS, Poisson, Logit, Probit,
    DiD/event study, RDD, fixed effects.  Clustered/robust standard errors are
    recorded separately as secondary inference signals and never make a round a
    "method change" on their own.  Round 1 reports ``methods_after`` with no
    ``method_changes``.
Notes and paper
    Added lines in ``.md``/``.markdown``/``.mdx``/``.rst``/``.txt``/``.tex``
    files (metadata files and table-of-contents noise are skipped) are captured
    as excerpts (<=200 characters) with their new line number.  Lines with
    research-signal words are prioritised.  Section context is tracked from
    headings so a change inside a Conclusion/Abstract/Synthesis section can be
    labelled a conclusion change.  Limitations, missing-data,
    Interpretation and Remaining-gaps notes are treated as limitation/caveat
    notes (``limitation_changed``) and stay documentation changes, not
    conclusion changes; words alone ("reverse causality") never become
    verified findings.
Events
    ``baseline`` for the first round; otherwise flags are derived from method
    changes, code-specification candidates (regression variable lists, R
    formulas, Python feature columns/estimator args, key numeric parameters),
    numeric result-table changes, newly added result tables, sample-size
    fields, conclusion or question/hypothesis text or headings, code-file
    changes and docs-only changes.  Random seeds/``random_state`` and
    replication/loop counts are not specification or result changes:
    replication settings are reported as ``replication_change`` (and excluded
    from ``key_result_changes``).  Two or more substantive flags give
    ``mixed``; no substantive change with identical round-view hashes gives
    ``repeat``; unavailable or insufficient comparisons give ``unknown``.
    Audit claim changes mentioning conclusion/wording can contribute a
    conclusion flag only for rounds whose views were actually compared; audit
    claims are model interpretation.
Execution
    Only changed log/console/run-output files inside available round views count
    as ``execution_evidence.found``.  Absence is never proof that nothing ran;
    when no such file is found the uncertainty list always contains the caveat
    that the files do not establish execution or that results were generated by
    the code.
Verification
    Counts for each round combine evidence-locator results (L2) and value-check
    assertions (L3).  ``verified``, ``failed`` and ``unsupported`` are the three
    buckets; ``unsupported`` also includes ambiguous, coarse or unparsed
    results.  Assertions for a round whose historical view is unavailable are
    moved to ``unsupported`` (a failed current-snapshot lookup is not a conflict
    with history).  Current-snapshot fallback counts are kept but the scope is
    labelled and ``current_only`` records them.

Earlier-round history (additive fields; ``history_version`` stays ``0.1``)
----------------------------------------------------------------------------
Each round additionally records compact state: ``methods_after`` (already
public), ``result_state`` (counts of numeric cells read from that round's
historical view) and ``question_state`` (detected question/hypothesis headings
or prose lines).  Earlier-round comparisons use only available historical
views, never the current snapshot:

``rollback_targets``
    Per round: earlier rounds (not only round 01) whose method set and/or
    numeric result state the current round returns to.  A target is listed when
    (a) the method set changed in this round and equals the target's non-empty
    method set, and/or (b) a numeric change in this round moves a cell back to
    the target's value while the adjacent previous value differed from it.
    ``basis`` names the matches (``methods_return_to_round``,
    ``results_match_round:<n>``), ``matched_values`` carries the returned cells
    (capped, with current/target/previous locators), ``methods_match`` records
    method-set equality and ``method_evidence`` cites current and target code
    lines.  The older ``rollback_candidate``/``rollback_basis`` fields keep
    their exact first-round-baseline semantics.
``repeated_attempts``
    Per round: earlier non-adjacent rounds whose non-empty method set equals the
    current round's method set after the method set changed from the
    immediately previous round, while results differ or cannot be compared (no
    shared non-replication numeric key, missing values or truncated state).
    Continuous iteration of the same method (no method change from the previous
    round) and exact return to the same results are excluded.  ``round_id``
    names the earlier round, ``method_basis`` cites current/target code lines,
    and ``result_difference`` carries ``status`` (``different`` or
    ``incomparable``), counts, capped examples and a short deterministic
    summary.  Examples are ordered nearest earlier round first.
``superseded_results``
    Top-level (and mirrored per round in ``rounds[*].superseded_results``):
    numeric cells for the same ``(path, row_key, field)`` that changed in two
    or more adjacent-round comparisons.  Records are chain steps:
    ``previous_value`` -> ``current_value``, ``previous_change_round_id`` (the
    round of the preceding change in the chain, ``None`` for the first),
    ``change_index``/``change_count``, ``previous_value_superseded`` (the
    previous value was replaced by this step), ``superseded`` (whether this
    step's current value was itself replaced by a later step),
    ``superseded_by_round_id``/``superseded_by_value``, initial/latest values,
    and current/previous/next locators.  Replication/simulation count fields
    are excluded; sample fields are included.  Row-order matches remain
    labelled ``matching="row_order"``.  Capping keeps the most result-relevant
    keys first, the most recent steps per key, and at most
    ``MAX_SUPERSEDED_RESULTS`` records.
``question_persistence``
    Per round (object or ``None``) and top-level spans: question/hypothesis
    headings or prose lines whose normalised text is identical across at least
    two consecutive rounds with available views while a method, analysis
    specification or result change occurs strictly after the stable start.
    Records carry ``stable_since_round_id``, ``stable_round_count``,
    title/excerpt/path/locator, the change round ids and whether methods,
    specifications or results changed.  Text stability is not evidence that
    the research question, hypothesis, conclusion or judgment stayed
    materially unchanged.

All new fields are additive; existing keys and their meanings are unchanged.
Every new list is capped (see the ``MAX_*`` constants) and truncation is
recorded in fields, evidence limits and/or ``limitations``.  Cross-round
    matching uses per-round parsed table state and the same 1e-9 numeric
tolerance; a value change is not evidence about which code produced it or what
the researcher concluded.

The full extraction contract lives in this module's tests.
"""

from __future__ import annotations

import csv
import difflib
import hashlib
import html
import io
import math
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .table_formats import BINARY_TABLE_FORMATS, parse_binary_table
from .table_diff import _is_identifier_name

HISTORY_VERSION = "0.1"

#: Per-file cap for parsing text/code/tables from a round view.
MAX_VIEW_FILE_BYTES = 5 * 1024 * 1024
MAX_VIEW_FILES = 2000
MAX_TABLE_ROWS = 5000
MAX_TABLE_COLUMNS = 100
MAX_TABLE_FILES_PER_ROUND = 60
MAX_CODE_FILES = 40
MAX_CODE_LINES = 8000
MAX_TEXT_FILES = 60
MAX_TEXT_LINES = 8000
MAX_NOTES_CHANGED = 8
MAX_INITIAL_NOTES = 4
MAX_TABLE_CHANGES = 40
MAX_INTERNAL_TABLE_CHANGES = 600
MAX_INITIAL_RESULTS = 30
MAX_INTERNAL_INITIAL_VALUES = 2000
MAX_NEW_TABLES_PER_ROUND = 8
MAX_NEW_TABLE_VALUES = 6
MAX_TOTAL_NEW_TABLES = 12
MAX_KEY_RESULT_CHANGES = 12
MAX_EVIDENCE_REFS = 16
MAX_CLAIM_CHANGES_PER_ROUND = 8
MAX_TOTAL_CLAIM_CHANGES = 12
MAX_FILES_PER_LIST = 100
MAX_HEADINGS_CHANGED = 8
MAX_LIMITATIONS = 60
NUMERIC_TOLERANCE = 1e-9
DEFAULT_MAX_RECENT = 4

#: Caps for the additive earlier-round history fields.
MAX_ROLLBACK_TARGETS = 4
MAX_TARGET_MATCHED_VALUES = 5
MAX_ROLLBACK_EVIDENCE = 12
MAX_REPEATED_ATTEMPTS = 4
MAX_REPEATED_VALUE_SAMPLES = 4
MAX_REPEATED_EVIDENCE = 12
MAX_SUPERSEDED_RESULTS = 20
MAX_SUPERSEDED_STEPS_PER_KEY = 8
MAX_QUESTION_STATE_ITEMS = 40
MAX_QUESTION_PERSISTENCE_SPANS = 12

CODE_EXTENSIONS = frozenset(
    {
        "do",
        "ado",
        "py",
        "pyw",
        "r",
        "jl",
        "m",
        "ipynb",
        "qmd",
        "rmd",
        "sql",
        "sh",
        "bash",
        "ps1",
    }
)
NOTE_EXTENSIONS = frozenset({"md", "markdown", "mdx", "rst", "txt", "tex", "latex"})
TABLE_EXTENSIONS = frozenset({"csv", "tsv", "tab", "xlsx", "xlsm", "dta"})
#: Result-table formats that are recognised for "docs only" decisions but not
#: parsed for numeric comparisons.
UNPARSED_TABLE_EXTENSIONS = frozenset(
    {
        "xls",
        "ods",
        "parquet",
        "feather",
        "arrow",
        "sav",
        "por",
        "rds",
        "rdata",
        "rda",
        "jsonl",
        "ndjson",
        "sas7bdat",
        "xpt",
        "orc",
        "avro",
    }
)
DOC_EXTENSIONS = frozenset(
    {
        "md",
        "markdown",
        "mdx",
        "rst",
        "txt",
        "tex",
        "latex",
        "doc",
        "docx",
        "odt",
        "rtf",
        "pdf",
        "html",
        "htm",
        "xhtml",
        "epub",
    }
)
_METADATA_DOC_BASENAMES = frozenset(
    {
        "readme",
        "readme.txt",
        "license",
        "license.txt",
        "licence",
        "licence.txt",
        "changelog",
        "changes",
        "contributing",
        "code_of_conduct",
        "citation",
        "citation.cff",
        "citation.bib",
        "authors",
        "contributors",
        "notice",
        "copying",
    }
)
_MACHINERY_NAMES = frozenset({"__pycache__", "node_modules", "venv"})
_DRIVE_RE = re.compile(r"^[A-Za-z]:")

EXECUTION_UNCERTAINTY_ZH = (
    "代码/结果文件有变化，但现有文件不能证明代码已实际执行，也不能证明结果由这些代码生成。"
)
EXECUTION_UNCERTAINTY_EN = (
    "Code/result changes were observed; the available files do not establish "
    "that the code was executed or that the result was generated by it."
)
EXECUTION_UNCERTAINTY = EXECUTION_UNCERTAINTY_ZH + " " + EXECUTION_UNCERTAINTY_EN
EXECUTION_FOUND_CAVEAT = (
    "发现了运行类文件的改动，提示本轮存在运行记录，但仍不能据此证明结果表由当前代码生成。"
    " Execution-like artifacts changed; they suggest a run was recorded but do "
    "not establish that the result tables were generated by the current code."
)

EVENT_LABELS: dict[str, tuple[str, str]] = {
    "baseline": ("基线", "Baseline"),
    "method_change": ("方法调整", "Method change"),
    "result_change": ("结果变化", "Result change"),
    "sample_change": ("样本变化", "Sample change"),
    "question_or_hypothesis_change": (
        "问题或假设调整",
        "Research question or hypothesis change",
    ),
    "conclusion_change": ("结论调整", "Conclusion change"),
    "conclusion_change_candidate": (
        "结论变化候选（需核对）",
        "Conclusion change candidate (verify)",
    ),
    "replication_change": (
        "稳健性/重复设置调整",
        "Robustness / replication setting change",
    ),
    "code_change": ("代码调整", "Code change"),
    "documentation_change": ("文档调整", "Documentation change"),
    "repeat": ("重复轮次", "Repeat (no substantive file change)"),
    "mixed": ("多项变化", "Mixed changes"),
    "unknown": ("证据不足", "Insufficient evidence"),
}
_EVENT_CSS = {
    "baseline": "baseline",
    "method_change": "method",
    "result_change": "result",
    "sample_change": "sample",
    "question_or_hypothesis_change": "question",
    "conclusion_change": "conclusion",
    "conclusion_change_candidate": "conclusion",
    "replication_change": "replication",
    "code_change": "code",
    "documentation_change": "doc",
    "repeat": "repeat",
    "mixed": "mixed",
    "unknown": "unknown",
}
_SCOPE_LABELS = {
    "historical_round": "历史轮次视图",
    "historical_unavailable": "历史视图不可用",
    "current_snapshot_fallback": "当前快照回退",
    "unavailable": "无历史视图",
}

METHOD_ORDER = (
    "OLS",
    "IV/2SLS",
    "Poisson",
    "Logit",
    "Probit",
    "DiD/event study",
    "RDD",
    "Fixed effects",
)
INFERENCE_ORDER = ("Robust SE", "Clustered SE")
_METHOD_RANK = {name: index for index, name in enumerate(METHOD_ORDER)}

_METHOD_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "OLS": (
        re.compile(
            r"(?i)(?:^|[;&\"'])\s*(?:(?:qui(?:etly)?|cap(?:ture)?|noi(?:sily)?)\s+)*"
            r"(?:reg|regress|areg|newey|reghdfe)\s+[A-Za-z_]"
        ),
        re.compile(r"(?i)\breghdfe\s+"),
        re.compile(r"(?i)\blm_robust\s*\("),
        re.compile(r"(?i)\blm\s*\("),
        re.compile(r"(?i)\bfeols\s*\("),
        re.compile(r"(?i)\bfelm\s*\("),
        re.compile(r"(?i)\b(?:sm(?:f)?\.)?(?:OLS|ols)\s*\("),
        re.compile(r"(?i)\bLinearRegression\s*\("),
    ),
    "IV/2SLS": (
        re.compile(r"(?i)\bivregress\b"),
        re.compile(r"(?i)\bivreg2?\b"),
        re.compile(r"(?i)\bIV2SLS\b"),
        re.compile(r"(?i)\biv2sls\b"),
        re.compile(r"(?i)\b2sls\b"),
        re.compile(r"(?i)\binstrumental[_ -]?variables?\b"),
    ),
    "Poisson": (
        re.compile(
            r"(?i)(?:^|[;&\"'])\s*(?:(?:qui(?:etly)?|noi(?:sily)?)\s+)*"
            r"poisson\s+[A-Za-z_]\w*\s+[A-Za-z_]"
        ),
        re.compile(r"(?i)\bppmlhdfe\b"),
        re.compile(r"(?i)\bPoissonRegressor\b"),
        re.compile(r"(?i)\bfepois\b"),
        re.compile(r"(?i)\bPoissonGLM\b"),
        re.compile(r"(?i)\bPoisson\s*\("),
    ),
    "Logit": (
        re.compile(
            r"(?i)(?:^|[;&\"'])\s*(?:(?:qui(?:etly)?|noi(?:sily)?)\s+)*"
            r"(?:logit|logistic)\s+[A-Za-z_]\w*\s+[A-Za-z_]"
        ),
        re.compile(r"(?i)\bLogisticRegression\b"),
        re.compile(r"(?i)\bLogit\s*\("),
    ),
    "Probit": (
        re.compile(
            r"(?i)(?:^|[;&\"'])\s*(?:(?:qui(?:etly)?|noi(?:sily)?)\s+)*"
            r"(?:probit|dprobit)\s+[A-Za-z_]\w*\s+[A-Za-z_]"
        ),
        re.compile(r"(?i)\bProbit\s*\("),
    ),
    "DiD/event study": (
        re.compile(
            r"(?i)\b(?:difference[- ]in[- ]differences?|diff[- ]in[- ]diff|"
            r"event[- ]stud(?:y|ies)|parallel[- ]trends?)\b"
        ),
        re.compile(
            r"(?i)\b(?:did2s|csdid|did_imputation|att_gt|sun_abraham|callaway_santanna)\b"
        ),
        re.compile(r"(?i)\bdid\s*::"),
        re.compile(r"(?i)\bdid\s*\("),
        re.compile(r"(?i)\bTWFE\b"),
    ),
    "RDD": (
        re.compile(r"(?i)\b(?:rdrobust|rddensity|rdplot|rdbwselect)\b"),
        re.compile(r"(?i)\brdd\s*::"),
        re.compile(r"(?i)\brdd\s*\("),
        re.compile(r"(?i)\bregression[- ]discontinuity\b"),
    ),
    "Fixed effects": (
        re.compile(r"(?i)\b(?:xtreg|reghdfe|feols|felm|fepois|PanelOLS)\b"),
        re.compile(r"(?i)\babsorb\s*\("),
        re.compile(
            r"(?i)\b(?:entity|time|unit|firm|year|individual|country|"
            r"worker|industry)_effects\s*=\s*True\b"
        ),
        re.compile(r"(?i)\bmodel\s*=\s*[\"']within[\"']"),
        re.compile(r"(?i),\s*fe\b"),
    ),
}
_DID_CONTEXT = re.compile(
    r"(?i)\b(?:reg|regress|reghdfe|xtreg|areg|feols|felm|lm|glm|plm|ols|fit|"
    r"estimate|att_gt)\b"
)
_RDD_CONTEXT = re.compile(
    r"(?i)(?:cutoff|bandwidth|running|score|threshold|discontinuity)"
)
_FE_CONTEXT = re.compile(
    r"(?i)\b(?:reg|regress|reghdfe|xtreg|areg|ivreg2?|feols|felm|plm)\b"
)
_INFERENCE_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "Robust SE": (
        re.compile(r"(?i)\brobust\b"),
        re.compile(r"(?i)\blm_robust\s*\("),
        re.compile(r"(?i)\bHC[0-3]\b"),
        re.compile(r"(?i)\bvcov\s*="),
        re.compile(r"(?i)\bcov_type\s*="),
    ),
    "Clustered SE": (
        re.compile(r"(?i)\bcluster\s*\("),
        re.compile(r"(?i)\bcluster\s*="),
        re.compile(r"(?i)\bcl\s*\("),
        re.compile(r"(?i)\bvcov\s*=.*cluster"),
        re.compile(r"(?i)\bcov_type\s*=\s*[\"']cluster"),
    ),
}

# --- specification-change patterns (pattern-based candidates only) ---------
_STATA_ESTIMATORS = frozenset(
    {
        "reg",
        "regress",
        "reghdfe",
        "areg",
        "xtreg",
        "newey",
        "ivregress",
        "ivreg2",
        "ivreg",
        "poisson",
        "ppmlhdfe",
        "fepois",
        "logit",
        "probit",
        "nbreg",
        "tobit",
    }
)
_STATA_FAMILY = {
    "reg": "reg",
    "regress": "reg",
    "reghdfe": "reghdfe",
    "areg": "areg",
    "xtreg": "xtreg",
    "newey": "newey",
    "ivregress": "ivreg",
    "ivreg2": "ivreg",
    "ivreg": "ivreg",
    "poisson": "poisson",
    "ppmlhdfe": "ppmlhdfe",
    "fepois": "fepois",
    "logit": "logit",
    "probit": "probit",
    "nbreg": "nbreg",
    "tobit": "tobit",
}
_STATA_SPEC_RE = re.compile(
    r"^\s*(?:(?:qui(?:etly)?|cap(?:ture)?|noi(?:sily)?)\s+)*"
    r"(?:(?:by|bysort)\s+[^:]+:\s*)?([A-Za-z_]\w*)\b(.*)$"
)
_R_FORMULA_CMD_RE = re.compile(
    r"(?i)\b(lm_robust|lm|glm|feols|felm|fepois|ivreg2|ivreg|plm|rdrobust)\s*\("
)
_PY_FORMULA_RE = re.compile(
    r"(?i)\b((?:smf|statsmodels\.formula\.api)\.[A-Za-z_]\w*)\s*\(\s*"
    r"(?:formula\s*=\s*)?(['\"])(.*?)\2"
)
_PY_ESTIMATOR_RE = re.compile(
    r"(?i)\b(sm\.OLS|smf\.ols|sm\.GLM|sm\.Logit|sm\.Probit|sm\.Poisson|"
    r"IV2SLS|PoissonRegressor|LogisticRegression|LinearRegression)\s*\("
)
_PY_FEATURE_LHS_RE = re.compile(
    r"(?i)^(?:x|features?|feature_cols|feature_names|predictors|covariates|"
    r"controls|regressors|design|exog|endog|instruments|"
    r"[a-z0-9_]*(?:cols|features|predictors|covariates|controls))$"
)
_PY_ASSIGN_RE = re.compile(r"^\s*([A-Za-z_]\w*)\s*=(?!=)\s*(.+)$")
_PARAM_KEYWORD_RE = re.compile(
    r"(?i)\b(?:threshold|cutoff|cut_off|bandwidth|breakpoint|break_point|shock|"
    r"winsor(?:ize|ized|ising)?|trim|sample|restrict\w*|subsample|"
    r"analysis_sample|estimation_sample|filter\w*|keep\s+if|drop\s+if|"
    r"keep\s+in|drop\s+in|window|lag|horizon|period)\b"
)
_SEED_RE = re.compile(
    r"(?i)\b(?:seed|random_state|random_seed|rng|replicate|replicates|"
    r"bootstrap|bootstraps|n_boot|resample|resamples|permutation|"
    r"permutations|random)\b"
)
_SEED_CALL_RE = re.compile(
    r"(?i)\b(?:np\.random\.seed|numpy\.random\.seed|random\.seed|"
    r"torch\.manual_seed|set\.seed|set_seed|random_state)\s*\([^)]*\)"
)
_SEED_ASSIGN_RE = re.compile(
    r"(?i)\b(?:random_state|random_seed|rng|seed)\s*=\s*[^,()\[\]\n]+"
)
_STATA_SEED_RE = re.compile(r"(?i)\bset\s+seed\s+\S+")
_NUM_LITERAL_RE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])")
_COMPARISON_RE = re.compile(r"(?:>=|<=|==|!=|>|<)")
_CONDITION_CONTEXT_RE = re.compile(
    r"(?i)\b(?:if|where|filter|subset|select|keep|drop|restrict|within|between|"
    r"sample)\b|\["
)
_SPEC_KIND_ORDER = {
    "regression_variables": 0,
    "python_estimator_call": 1,
    "r_formula": 2,
    "python_features": 3,
    "numeric_parameter": 4,
}

_SIGNAL_RE = re.compile(
    r"reverse\s*causal|endogen|identif|instrument|first[\s-]*stage|sample|robust|"
    r"conclu|hypothes|research\s+question|question|limitation|mechanism|placebo|"
    r"specification|estimator|estimate|coefficient|standard\s+error|significant|"
    r"difference[\s-]*in[\s-]*difference|event\s+study|regression\s+discontinuity|"
    r"fixed\s+effect|weight|missing|attrition|"
    r"反向因果|内生|识别|工具变量|第一阶段|样本|稳健|结论|假设|假说|研究问题|"
    r"机制|局限|检验|回归|显著|标准误",
    re.I,
)
_QUESTION_PROSE_RE = re.compile(
    r"research\s+question|研究问题|hypothes|假设|假说|we\s+ask\s+whether|"
    r"this\s+project\s+asks\s+whether|本文(?:研究|检验)|研究目标",
    re.I,
)
_AUDIT_CONCLUSION_RE = re.compile(
    r"conclusion|concluding|abstract|wording|reword|rephras|refram|"
    r"结论|措辞|表述|改写",
    re.I,
)
_CONCLUSION_PROSE_RE = re.compile(
    r"撤回|撤销|收回|更正|订正|推翻|不再(?:认为|支持|主张|相信)|"
    r"(?:结论|判断|看法).{0,24}(?:改为|变为|调整为|修正|撤回|撤销|不再)|"
    r"(?:证据|数据).{0,16}(?:不足以|不能|无法)(?:支持|证明)|"
    r"不足以支持|无法支持|不支持.{0,16}(?:结论|作用|假设|假说)|"
    r"\bretract\w*\b|\brevoke\w*\b|"
    r"\bwithdraw\w*\b(?=.{0,40}\b(?:conclusion|claim|hypothes[ie]s?|finding|paper|"
    r"manuscript|preprint|article|support|statement)\b)|"
    r"\b(?:conclusion|claim|hypothes[ie]s?|finding|paper|manuscript|preprint|article|"
    r"support|statement)\b.{0,40}\bwithdraw\w*\b|"
    r"\bno\s+longer\s+(?:believe|claim|support|argue)\b|"
    r"\bconclusion\s+(?:is|was|has\s+been)\s+(?:revised|changed|withdrawn|retracted)\b|"
    r"\bevidence\s+(?:is\s+)?insufficient\s+(?:to|for)\b|"
    r"\bdoes\s+not\s+support\b",
    re.I,
)
_CONCLUSION_MENTION_RE = re.compile(
    r"结论|conclusion|撤回|撤销|收回|更正|推翻|retract\w*|"
    r"withdraw\w*(?=.{0,40}\b(?:conclusion|claim|hypothes[ie]s?|finding|paper|"
    r"manuscript|preprint|article|support|statement)\b)|"
    r"(?:conclusion|claim|hypothes[ie]s?|finding|paper|manuscript|preprint|article|"
    r"support|statement)\b.{0,40}\bwithdraw\w*|"
    r"证据(?:不足|不充分|不支持|充分性)|"
    r"evidence.{0,20}(?:insufficient|support|conclusion)",
    re.I,
)
_QUESTION_SECTION_RE = re.compile(
    r"research\s+question|question|hypothes[ie]s?|hypothes|假设|假说|研究问题|"
    r"问题提出|研究目标|research\s+aim",
    re.I,
)
_CONCLUSION_SECTION_RE = re.compile(
    r"conclusion|concluding|abstract|synthesis|executive\s+summary|结论|摘要|结语|总结|"
    r"研究结论|主要结论",
    re.I,
)
_CONCLUSION_DOC_RE = re.compile(
    r"conclusion|abstract|synthesis|结论|摘要", re.I
)
_LIMITATION_SECTION_RE = re.compile(
    r"limitation|missing\s+data|remaining\s+gaps?|interpretation|caveat|"
    r"局限|不足|缺失数据|剩余问题|解释",
    re.I,
)
_LIMITATION_PROSE_RE = re.compile(
    r"\blimitations?\b|\bmissing\s+data\b|\bremaining\s+gaps?\b|"
    r"caveat|局限|局限性|不足之处|研究不足|样本不足|数据不足|缺失数据",
    re.I,
)
_SAMPLE_FIELDS = frozenset(
    {
        "n",
        "n_obs",
        "nobs",
        "n_observations",
        "nobservation",
        "observations",
        "obs",
        "sample",
        "sample_size",
        "samplesize",
        "n_sample",
        "n_samples",
        "n_rows",
        "rows",
        "count",
        "n_units",
        "n_firms",
        "n_people",
        "n_workers",
        "n_treated",
        "n_control",
        "n_obs_total",
        "n_total",
    }
)
_SAMPLE_FIELD_RE = re.compile(
    r"(?:^|_)(?:n_obs|nobs|n_observations|observations|sample|sample_size|"
    r"n_samples|n_rows|n_units|n_firms|n_workers|n_treated|n_control|n_total)(?:$|_)",
    re.I,
)
_SAMPLE_ROW_RE = re.compile(
    r"(?:^|[=;,\s])(?:n_obs|nobs|n_observations|observations|obs|sample|"
    r"sample_size|n|n_samples|n_rows|n_units|n_treated|n_control|n_total|count)"
    r"(?:$|[=;,\s])",
    re.I,
)
_LABEL_KEY_COLUMNS = frozenset(
    {"statistic", "stat", "metric", "variable", "term", "parameter", "indicator", "measure"}
)
_REPLICATION_FIELDS = frozenset(
    {
        "replications",
        "replication",
        "reps",
        "rep",
        "n_reps",
        "n_replications",
        "iterations",
        "iteration",
        "iters",
        "iter",
        "n_iter",
        "n_iters",
        "n_iterations",
        "simulations",
        "simulation",
        "sims",
        "sim",
        "n_sims",
        "n_simulations",
        "draws",
        "draw",
        "n_draws",
    }
)
_REPLICATION_FIELD_RE = re.compile(
    r"(?:^|_)(?:replications?|reps?|n_reps?|n_replications?|iterations?|iters?|"
    r"n_iter(?:ations?)?|simulations?|sims?|n_sims?|n_simulations?|draws?|"
    r"n_draws?)(?:$|_)",
    re.I,
)
_REPLICATION_ROW_RE = re.compile(
    r"(?:^|[=;,\s])(?:replications?|reps?|n_reps?|n_replications?|iterations?|"
    r"iters?|n_iter(?:ations?)?|simulations?|sims?|n_sims?|n_simulations?|"
    r"draws?|n_draws?)(?:$|[=;,\s])",
    re.I,
)
_REPLICATION_CODE_RE = re.compile(
    r"(?i)\b(?:replications?|reps?|n_reps?|iterations?|n_iters?|n_iterations?|"
    r"simulations?|sims?|n_sims?|draws?|n_draws?)\b"
)
_LOOP_COUNT_RE = re.compile(
    r"(?i)\bfor\s+\(?\s*[A-Za-z_]\w*\s+in\s+(?:range\s*\(\s*|1\s*:\s*)(\d+)"
)

_EXECUTION_NAME_RE = re.compile(
    r"(?:^run.*\.(?:txt|log|out)$|^console|^output|^execution|executed|stdout|stderr)",
    re.I,
)
_EXECUTION_EXTENSIONS = frozenset({"log", "txt", "out", "md"})
_RESULT_PATH_HINTS = (
    ("coefficient", 6),
    ("coef", 6),
    ("regression", 5),
    ("estimate", 5),
    ("result", 4),
    ("table", 3),
    ("main", 3),
    ("summary", 2),
    ("robust", 2),
    ("spec", 2),
    ("model", 1),
)
_FIELD_HINTS = (
    ("coefficient", 6),
    ("coef", 6),
    ("estimate", 5),
    ("effect", 4),
    ("std_error", 4),
    ("std.error", 4),
    ("stderr", 4),
    ("p_value", 3),
    ("pvalue", 3),
    ("p-value", 3),
    ("t_stat", 2),
    ("z_stat", 2),
    ("statistic", 2),
    ("mean", 2),
    ("value", 1),
    ("n_obs", 0),
    ("nobs", 0),
    ("sample", 0),
)
_HEADING_NAMES = frozenset(
    {
        "abstract",
        "introduction",
        "background",
        "data",
        "methods",
        "methodology",
        "empirical strategy",
        "results",
        "discussion",
        "conclusion",
        "conclusions",
        "limitations",
        "references",
        "research question",
        "research questions",
        "hypothesis",
        "hypotheses",
        "摘要",
        "引言",
        "方法",
        "数据",
        "结果",
        "讨论",
        "结论",
        "参考文献",
        "研究问题",
        "假设",
    }
)


# ---------------------------------------------------------------------------
# Small safe helpers


def _ext(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[-1].lower()


def _basename(path: str) -> str:
    return path.rsplit("/", 1)[-1].lower()


def _stem(path: str) -> str:
    name = _basename(path)
    return name.rsplit(".", 1)[0] if "." in name else name


def _norm_ws(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()


def _short_text(value: Any, limit: int) -> str:
    text = _norm_ws(value) if isinstance(value, str) else ""
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _add_limitation(limitations: list[str], text: str, limit: int = MAX_LIMITATIONS) -> None:
    text = text.strip()
    if not text or text in limitations:
        return
    if len(limitations) < limit:
        limitations.append(text)


def _safe_relative(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if not text or text.startswith("/") or _DRIVE_RE.match(text) or "\x00" in text:
        return None
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return None
    return "/".join(parts)


def _json_safe(value: Any, depth: int = 0) -> Any:
    """Return a JSON-safe copy of an audit/verification value (bounded)."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if depth >= 4:
        return _short_text(str(value), 400)
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 40:
                break
            result[str(key)] = _json_safe(item, depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [_json_safe(item, depth + 1) for item in list(value)[:40]]
    return _short_text(str(value), 400)


def _bytes_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(512 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _decode_bytes(data: bytes) -> str | None:
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def _is_metadata_doc(path: str) -> bool:
    name = _basename(path)
    stem = _stem(path)
    if name in _METADATA_DOC_BASENAMES:
        return True
    return any(
        stem == prefix or name.startswith(prefix)
        for prefix in ("readme", "license", "licence", "changelog", "citation")
    )


def _is_code_path(path: str) -> bool:
    return _ext(path) in CODE_EXTENSIONS


def _is_note_path(path: str) -> bool:
    return _ext(path) in NOTE_EXTENSIONS and not _is_metadata_doc(path)


def _is_table_path(path: str) -> bool:
    return _ext(path) in TABLE_EXTENSIONS


def _is_any_table_path(path: str) -> bool:
    ext = _ext(path)
    return ext in TABLE_EXTENSIONS or ext in UNPARSED_TABLE_EXTENSIONS


def _is_doc_path(path: str) -> bool:
    return _ext(path) in DOC_EXTENSIONS


def _is_execution_artifact(path: str) -> bool:
    """Whether a view path looks like a run log or captured console output."""
    name = path.rsplit("/", 1)[-1].lower()
    ext = _ext(path)
    if not ext:
        return bool(
            re.search(r"(?:^console|^output|^execution|executed|stdout|stderr)", name)
        )
    if ext not in _EXECUTION_EXTENSIONS:
        return False
    if ext == "log":
        return True
    return bool(_EXECUTION_NAME_RE.search(name))


def _path_priority(path: str) -> int:
    low = path.lower()
    score = 0
    for hint, weight in _RESULT_PATH_HINTS:
        if hint in low:
            score += weight
    return score


def _field_priority(field: str) -> int:
    low = field.lower()
    score = 0
    for hint, weight in _FIELD_HINTS:
        if hint in low:
            score += weight
    return score


def _number_text(value: Any, fallback: str = "") -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return fallback or "—"
        text = f"{value:.12g}"
        return text
    if isinstance(value, str) and value.strip():
        return value.strip()
    return fallback or "—"


def _parse_number(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if "," in text and re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
        text = text.replace(",", "")
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", text):
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _inline_quote(raw: str, limit: int = 90) -> str:
    text = _short_text(raw, limit)
    text = text.rstrip("。.!！?？;；")
    return "“" + text + "”"


def _sort_methods(methods: Sequence[str]) -> list[str]:
    return sorted(set(methods), key=lambda name: (_METHOD_RANK.get(name, 99), name))


# ---------------------------------------------------------------------------
# Round-view loading (read-only, confined to files_root)


def _load_round_view(round_id: str, files_root: Any, limitations: list[str]) -> dict[str, Any] | None:
    try:
        root = Path(str(files_root)).resolve()
    except (OSError, ValueError, TypeError):
        return None
    try:
        if not root.is_dir():
            return None
    except OSError:
        return None
    files: dict[str, dict[str, Any]] = {}
    truncated = False
    try:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = sorted(
                name
                for name in dirnames
                if not name.startswith(".") and name not in _MACHINERY_NAMES
            )
            for name in sorted(filenames):
                if name.startswith("."):
                    continue
                target = Path(dirpath) / name
                try:
                    if target.is_symlink():
                        _add_limitation(
                            limitations,
                            f"第 {round_id} 轮：跳过了视图中的符号链接文件（view safety）。",
                        )
                        continue
                    resolved = target.resolve()
                    relative = resolved.relative_to(root).as_posix()
                    if not resolved.is_file():
                        continue
                    size = resolved.stat().st_size
                    digest = _file_sha256(resolved)
                except (OSError, ValueError):
                    continue
                files[relative] = {
                    "path": relative,
                    "abs": resolved,
                    "size": size,
                    "sha256": digest,
                    "ext": _ext(relative),
                }
                if len(files) >= MAX_VIEW_FILES:
                    truncated = True
                    break
            if truncated:
                break
    except OSError:
        return None
    if truncated:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：视图文件超过 {MAX_VIEW_FILES} 个，仅读取按路径排序的前 "
            f"{MAX_VIEW_FILES} 个（view file cap）。",
        )
    ordered = {path: files[path] for path in sorted(files)}
    return {"round_id": round_id, "root": root, "files": ordered}


def _read_view_bytes(
    view: Mapping[str, Any],
    relative: str,
    round_id: str,
    limitations: list[str],
) -> bytes | None:
    item = view["files"].get(relative)
    if not isinstance(item, Mapping):
        return None
    if int(item.get("size") or 0) > MAX_VIEW_FILE_BYTES:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：{relative} 超过 {MAX_VIEW_FILE_BYTES // (1024 * 1024)} MB "
            "解析上限，未读取（parse cap）。",
        )
        return None
    try:
        data = Path(item["abs"]).read_bytes()
    except (OSError, TypeError, ValueError):
        _add_limitation(limitations, f"第 {round_id} 轮：无法读取 {relative}。")
        return None
    if len(data) > MAX_VIEW_FILE_BYTES:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：{relative} 读取后超过解析上限，未解析（parse cap）。",
        )
        return None
    return data


def _read_view_text(
    view: Mapping[str, Any],
    relative: str,
    round_id: str,
    limitations: list[str],
) -> str | None:
    data = _read_view_bytes(view, relative, round_id, limitations)
    if data is None:
        return None
    text = _decode_bytes(data)
    if text is None:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：{relative} 不是可解码的 UTF-8/UTF-16 文本，已跳过（unsupported encoding）。",
        )
        return None
    return text


def _trim_text_lines(
    text: str, round_id: str, relative: str, limitations: list[str]
) -> str:
    lines = text.splitlines()
    if len(lines) <= MAX_TEXT_LINES:
        return text
    _add_limitation(
        limitations,
        f"第 {round_id} 轮：{relative} 超过 {MAX_TEXT_LINES} 行，"
        "仅分析前部的文字行（text line cap）。",
    )
    return "\n".join(lines[:MAX_TEXT_LINES])


# ---------------------------------------------------------------------------
# Numeric table parsing and comparison


def _parse_delimited_table(
    text: str, ext: str
) -> tuple[dict[str, Any] | None, str]:
    delimiter = "\t" if ext in ("tsv", "tab") else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    header: list[str] | None = None
    rows: list[tuple[list[str], int]] = []
    try:
        for cells in reader:
            line_no = reader.line_num
            if not cells or not any(cell.strip() for cell in cells):
                continue
            cleaned = [cell.strip() for cell in cells]
            if header is None:
                if len(cleaned) > MAX_TABLE_COLUMNS:
                    return None, f"表头超过 {MAX_TABLE_COLUMNS} 列，未解析"
                header = cleaned
                continue
            if len(cleaned) != len(header):
                return (
                    None,
                    f"第 {line_no} 行列数（{len(cleaned)}）与表头（{len(header)}）不一致，未解析",
                )
            rows.append((cleaned, line_no))
            if len(rows) > MAX_TABLE_ROWS:
                return None, f"数据行超过 {MAX_TABLE_ROWS} 行，未解析"
    except csv.Error as error:
        return None, f"CSV 解析失败：{error}"
    if header is None:
        return None, "没有表头，未解析"
    return {"header": header, "rows": rows}, ""


def _parse_round_table(
    view: Mapping[str, Any],
    relative: str,
    round_id: str,
    limitations: list[str],
) -> tuple[dict[str, Any] | None, str]:
    """Parse one table file from a historical view.

    Returns ``({"header", "rows": [(cells, row_number)], "format", ...}, "")``
    or ``(None, reason)``.  Delimited text uses physical line numbers (header
    is line 1); XLSX uses physical worksheet rows; DTA uses observation
    numbers.  Binary readers are bounded by the same row/column caps as
    delimited parsing.
    """

    ext = _ext(relative)
    if ext in BINARY_TABLE_FORMATS:
        data = _read_view_bytes(view, relative, round_id, limitations)
        if data is None:
            return None, "文件无法读取或超过解析上限"
        try:
            parsed = parse_binary_table(
                data,
                ext,
                max_rows=MAX_TABLE_ROWS,
                max_columns=MAX_TABLE_COLUMNS,
            )
        except ValueError as error:
            return None, f"{ext.upper()} 解析失败：{error}"
        header = [str(cell) for cell in parsed.get("header", [])]
        if not header:
            return None, "没有表头，未解析"
        raw_rows = parsed.get("rows", [])
        raw_numbers = parsed.get("row_numbers") or []
        rows: list[tuple[list[str], int]] = []
        for index, raw_cells in enumerate(raw_rows):
            cells = [str(cell) for cell in raw_cells]
            if len(cells) != len(header):
                return (
                    None,
                    f"第 {index + 1} 个数据行列数（{len(cells)}）与表头"
                    f"（{len(header)}）不一致，未解析",
                )
            row_number = (
                int(raw_numbers[index])
                if index < len(raw_numbers)
                else index + 2
            )
            rows.append((cells, row_number))
            if len(rows) > MAX_TABLE_ROWS:
                return None, f"数据行超过 {MAX_TABLE_ROWS} 行，未解析"
        if ext in ("xlsx", "xlsm"):
            sheet_count = int(parsed.get("sheet_count") or 1)
            if sheet_count > 1:
                sheet = str(parsed.get("sheet") or "未命名")
                _add_limitation(
                    limitations,
                    f"第 {round_id} 轮：{relative} 是工作簿（共 {sheet_count} 个"
                    f"工作表），仅比较第一个工作表「{sheet}」（XLSX first worksheet）。",
                )
        return {
            "header": header,
            "rows": rows,
            "format": ext,
            "sheet": parsed.get("sheet"),
        }, ""
    text = _read_view_text(view, relative, round_id, limitations)
    if text is None:
        return None, "文件无法读取或超过解析上限"
    table, error = _parse_delimited_table(text, ext)
    if table is None:
        return None, error
    table["format"] = ext
    return table, ""


def _field_name(header: Sequence[str], index: int) -> str:
    name = header[index].strip() if index < len(header) else ""
    return name or f"column_{index + 1}"


def _non_numeric_columns(
    header: Sequence[str], row_sets: Sequence[Sequence[tuple[list[str], int]]]
) -> list[int]:
    candidates: list[int] = []
    for index in range(len(header)):
        numeric = False
        for rows in row_sets:
            for cells, _line in rows:
                if index < len(cells) and _parse_number(cells[index]) is not None:
                    numeric = True
                    break
            if numeric:
                break
        if not numeric:
            candidates.append(index)
    return candidates


def _row_key_values(cells: Sequence[str], columns: Sequence[int]) -> tuple[str, ...]:
    return tuple(cells[index].strip() if index < len(cells) else "" for index in columns)


def _keys_are_unique(keys: Sequence[tuple[str, ...]]) -> bool:
    if not keys:
        return False
    if any(not all(part for part in key) for key in keys):
        return False
    return len(set(keys)) == len(keys)


def _format_row_key(
    header: Sequence[str], columns: Sequence[int], values: Sequence[str], limit: int = 120
) -> str:
    if not columns:
        return ""
    text = "; ".join(
        f"{_field_name(header, column)}={value.strip()}"
        for column, value in zip(columns, values)
    )
    if limit <= 0 or len(text) <= limit:
        return text
    # Truncated display keys must stay distinct: a wide composite key can
    # otherwise collide for different rows (for example nine design columns
    # sharing the same 120-character prefix), which would falsely chain them in
    # superseded_results.  A short content hash keeps identity while preserving
    # the readable prefix.
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    suffix = f"… [{digest}]"
    keep = max(0, limit - len(suffix))
    return text[:keep] + suffix


def _pick_key_prefix(
    candidates: Sequence[int],
    before_rows: Sequence[tuple[list[str], int]],
    after_rows: Sequence[tuple[list[str], int]],
) -> list[int] | None:
    prefix: list[int] = []
    for column in candidates:
        prefix.append(column)
        before_keys = [_row_key_values(cells, prefix) for cells, _line in before_rows]
        after_keys = [_row_key_values(cells, prefix) for cells, _line in after_rows]
        if _keys_are_unique(before_keys) and _keys_are_unique(after_keys):
            return list(prefix)
    return None


def _identifier_columns(header: Sequence[str]) -> list[int]:
    return [
        index
        for index, name in enumerate(header)
        if _is_identifier_name(name)
    ]


def _pick_key_columns(
    header: Sequence[str],
    before_rows: Sequence[tuple[list[str], int]],
    after_rows: Sequence[tuple[list[str], int]],
) -> list[int] | None:
    non_numeric = _non_numeric_columns(header, (before_rows, after_rows))
    found = _pick_key_prefix(non_numeric, before_rows, after_rows)
    if found is not None:
        return found
    # Numeric identifier columns (for example a machine id or ``seqid``) can
    # still be row keys.  Try them only when the non-numeric prefix did not
    # already produce a unique key, so existing tables keep their key choice.
    identifier = _identifier_columns(header)
    if not identifier:
        return None
    combined = sorted(set(non_numeric) | set(identifier))
    return _pick_key_prefix(combined, before_rows, after_rows)


def _pick_key_single(
    header: Sequence[str], rows: Sequence[tuple[list[str], int]]
) -> list[int] | None:
    non_numeric = _non_numeric_columns(header, (rows,))
    found = _pick_key_prefix(non_numeric, rows, rows)
    if found is not None:
        return found
    identifier = _identifier_columns(header)
    if not identifier:
        return None
    combined = sorted(set(non_numeric) | set(identifier))
    return _pick_key_prefix(combined, rows, rows)


def _table_files(view: Mapping[str, Any]) -> list[str]:
    paths = [
        path
        for path, item in view["files"].items()
        if item.get("ext") in TABLE_EXTENSIONS
    ]
    paths.sort(key=lambda path: (-_path_priority(path), path))
    return paths


def _compare_table_pair(
    before_table: Mapping[str, Any],
    after_table: Mapping[str, Any],
    *,
    path: str,
    previous_round_id: str,
    current_round_id: str,
    limitations: list[str],
    round_notes: list[str],
) -> tuple[list[dict[str, Any]], int, int, int]:
    """Compare one parsed table pair.

    Returns ``(changes, matched_rows, rows_added, rows_removed)``.
    """
    before_header = list(before_table["header"])
    after_header = list(after_table["header"])
    before_rows = list(before_table["rows"])
    after_rows = list(after_table["rows"])
    if before_header != after_header:
        round_notes.append(
            f"「{path}」表头或列顺序发生变化，未做数值比较（header changed）。"
        )
        _add_limitation(
            limitations,
            f"第 {current_round_id} 轮：{path} 的表头与第 {previous_round_id} 轮不同，未比较数值"
            "（header change）。",
        )
        return [], 0, 0, 0
    key_columns = _pick_key_columns(after_header, before_rows, after_rows)
    changes: list[dict[str, Any]] = []
    matched = 0
    rows_added = 0
    rows_removed = 0

    def emit(
        before_cells: Sequence[str],
        before_line: int,
        after_cells: Sequence[str],
        after_line: int,
        row_key: str,
        matching: str,
        key_columns_used: Sequence[int],
    ) -> None:
        nonlocal changes
        for index in range(len(after_header)):
            before_number = _parse_number(before_cells[index])
            after_number = _parse_number(after_cells[index])
            if before_number is None or after_number is None:
                continue
            if abs(after_number - before_number) <= NUMERIC_TOLERANCE:
                continue
            if len(changes) >= MAX_INTERNAL_TABLE_CHANGES:
                continue
            field = _field_name(after_header, index)
            changes.append(
                {
                    "path": path,
                    "row_key": row_key,
                    "field": field,
                    "before": before_number,
                    "after": after_number,
                    "locator": f"row={after_line}",
                    "matching": matching,
                    "key_columns": [_field_name(after_header, i) for i in key_columns_used],
                    "before_text": before_cells[index].strip(),
                    "after_text": after_cells[index].strip(),
                    "previous_round_id": previous_round_id,
                    "before_locator": f"row={before_line}",
                }
            )

    if key_columns is not None:
        after_index: dict[tuple[str, ...], tuple[list[str], int]] = {}
        for cells, line_no in after_rows:
            key = _row_key_values(cells, key_columns)
            if key not in after_index:
                after_index[key] = (cells, line_no)
        for before_cells, before_line in before_rows:
            key = _row_key_values(before_cells, key_columns)
            match = after_index.get(key)
            if match is None:
                rows_removed += 1
                continue
            after_cells, after_line = match
            matched += 1
            row_key = _format_row_key(after_header, key_columns, key)
            emit(
                before_cells,
                before_line,
                after_cells,
                after_line,
                row_key,
                "key",
                key_columns,
            )
        rows_added = len(after_rows) - matched
    else:
        if len(before_rows) != len(after_rows):
            round_notes.append(
                f"「{path}」没有唯一的非数值主键，且两轮行数不同"
                f"（{len(before_rows)} vs {len(after_rows)}），未做数值比较。"
            )
            _add_limitation(
                limitations,
                f"第 {current_round_id} 轮：{path} 无唯一非数值主键且行数不同，未比较数值"
                "（no stable row key, row count differs）。",
            )
            return [], 0, 0, 0
        for (before_cells, before_line), (after_cells, after_line) in zip(
            before_rows, after_rows
        ):
            matched += 1
            emit(
                before_cells,
                before_line,
                after_cells,
                after_line,
                f"row={after_line}",
                "row_order",
                [],
            )

    if matched == 0 and (before_rows or after_rows):
        round_notes.append(
            f"「{path}」按主键匹配到 0 行（行标签可能已改变），未报告数值变化。"
        )
        _add_limitation(
            limitations,
            f"第 {current_round_id} 轮：{path} 按唯一键匹配到 0 行，未报告数值变化"
            "（key match empty）。",
        )
    if rows_added or rows_removed:
        round_notes.append(
            f"「{path}」有 {rows_added} 行仅在本轮、{rows_removed} 行仅在上一轮；"
            "未匹配行不计入数值变化。"
        )
    if key_columns is None and matched:
        round_notes.append(
            f"「{path}」无唯一非数值主键，{matched} 行按行序匹配"
            "（row order）；若行顺序变化，数值可能错配。"
        )
    return changes, matched, rows_added, rows_removed


def _compare_tables_for_round(
    previous_view: Mapping[str, Any],
    current_view: Mapping[str, Any],
    *,
    previous_round_id: str,
    current_round_id: str,
    limitations: list[str],
) -> dict[str, Any]:
    """Compare all readable parsed tables present in both views."""
    changes: list[dict[str, Any]] = []
    table_notes: list[str] = []
    tables_compared = 0
    current_paths = _table_files(current_view)
    if len(current_paths) > MAX_TABLE_FILES_PER_ROUND:
        _add_limitation(
            limitations,
            f"第 {current_round_id} 轮：结果表超过 {MAX_TABLE_FILES_PER_ROUND} 个，"
            "仅比较按结果相关度排序的前若干个（table file cap）。",
        )
        current_paths = current_paths[:MAX_TABLE_FILES_PER_ROUND]
    for path in current_paths:
        if path not in previous_view["files"]:
            continue
        current_item = current_view["files"][path]
        previous_item = previous_view["files"][path]
        if current_item["sha256"] == previous_item["sha256"]:
            # Byte-identical tables were compared and cannot have numeric changes.
            tables_compared += 1
            continue
        current_table, current_error = _parse_round_table(
            current_view, path, current_round_id, limitations
        )
        previous_table, previous_error = _parse_round_table(
            previous_view, path, previous_round_id, limitations
        )
        if current_table is None or previous_table is None:
            error = current_error or previous_error
            table_notes.append(f"「{path}」未能解析（{error}），未做数值比较。")
            _add_limitation(
                limitations,
                f"第 {current_round_id} 轮：{path} 未解析（{error}），未比较数值。",
            )
            continue
        pair_changes, matched, rows_added, rows_removed = _compare_table_pair(
            previous_table,
            current_table,
            path=path,
            previous_round_id=previous_round_id,
            current_round_id=current_round_id,
            limitations=limitations,
            round_notes=table_notes,
        )
        if len(changes) + len(pair_changes) > MAX_INTERNAL_TABLE_CHANGES:
            remaining = max(0, MAX_INTERNAL_TABLE_CHANGES - len(changes))
            changes.extend(pair_changes[:remaining])
            _add_limitation(
                limitations,
                f"第 {current_round_id} 轮：数值变化超过内部上限 {MAX_INTERNAL_TABLE_CHANGES} 项，"
                "其余变化未进入结果（internal cap）。",
            )
        else:
            changes.extend(pair_changes)
        tables_compared += 1
    # Files removed entirely or added as new tables are not values comparisons.
    return {
        "changes": changes,
        "tables_compared": tables_compared,
        "table_notes": table_notes,
    }


def _extract_initial_results(
    view: Mapping[str, Any],
    round_id: str,
    limitations: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    values: list[dict[str, Any]] = []
    notes: list[str] = []
    paths = _table_files(view)
    if len(paths) > MAX_TABLE_FILES_PER_ROUND:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：基线结果表超过 {MAX_TABLE_FILES_PER_ROUND} 个，"
            "仅读取按结果相关度排序的前若干个（table file cap）。",
        )
        paths = paths[:MAX_TABLE_FILES_PER_ROUND]
    stopped = False
    for path in paths:
        table, error = _parse_round_table(view, path, round_id, limitations)
        if table is None:
            notes.append(f"「{path}」未能解析（{error}），未提取初始数值。")
            _add_limitation(
                limitations,
                f"第 {round_id} 轮：{path} 未解析（{error}），未提取初始数值。",
            )
            continue
        header = table["header"]
        rows = table["rows"]
        key_columns = _pick_key_single(header, rows)
        for cells, line_no in rows:
            row_key = (
                _format_row_key(header, key_columns, _row_key_values(cells, key_columns))
                if key_columns
                else f"row={line_no}"
            )
            for index, cell in enumerate(cells):
                number = _parse_number(cell)
                if number is None:
                    continue
                values.append(
                    {
                        "round_id": round_id,
                        "path": path,
                        "row_key": row_key,
                        "field": _field_name(header, index),
                        "value": number,
                        "value_text": cell.strip(),
                        "locator": f"row={line_no}",
                        "matching": "key" if key_columns else "row_order",
                        "key_columns": (
                            [_field_name(header, i) for i in key_columns]
                            if key_columns
                            else []
                        ),
                    }
                )
                if len(values) >= MAX_INTERNAL_INITIAL_VALUES:
                    stopped = True
                    break
            if stopped:
                break
        if stopped:
            break
    if stopped:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：初始数值超过内部上限 {MAX_INTERNAL_INITIAL_VALUES} 项，"
            "其余未进入结果（internal cap）。",
        )
    return values, notes


# ---------------------------------------------------------------------------
# Newly added result tables


def _header_is_result_like(header: Sequence[str]) -> bool:
    explicit = {
        "se",
        "estimate",
        "coef",
        "coefficient",
        "p",
        "pvalue",
        "p_value",
        "std_error",
        "std.error",
        "statistic",
        "n_obs",
        "nobs",
        "effect",
        "value",
    }
    for name in header:
        low = name.strip().lower()
        if low in explicit or _field_priority(name) >= 2:
            return True
    return False


def _is_result_like_table(path: str, header: Sequence[str]) -> bool:
    return _path_priority(path) > 0 or _header_is_result_like(header)


def _new_table_summary(
    path: str,
    rows: Any,
    columns: Any,
    values: Sequence[Mapping[str, Any]],
    error: str = "",
) -> str:
    base = f"新增结果表 {path}（{rows} 行 × {columns} 列）"
    if error:
        return f"{base}，未能解析（{error}）"
    if values:
        first = values[0]
        text = (
            f"{base}；{first.get('row_key')} 的 {first.get('field')} = "
            f"{first.get('value_text') or _number_text(first.get('value'))}"
        )
        if len(values) > 1:
            text += " 等"
        return text
    return f"{base}；未提取到数值"


def _extract_new_tables(
    previous_view: Mapping[str, Any],
    current_view: Mapping[str, Any],
    previous_round_id: str,
    current_round_id: str,
    limitations: list[str],
) -> list[dict[str, Any]]:
    """Surface result-like tables that appear for the first time this round."""
    new_tables: list[dict[str, Any]] = []
    removed_hashes = {
        item["sha256"]
        for path, item in previous_view["files"].items()
        if path not in current_view["files"]
    }
    for path in _table_files(current_view):
        if path in previous_view["files"]:
            continue
        item = current_view["files"][path]
        if item["sha256"] in removed_hashes:
            # A byte-identical table under a new name is a rename, not a new result.
            continue
        if len(new_tables) >= MAX_NEW_TABLES_PER_ROUND:
            _add_limitation(
                limitations,
                f"第 {current_round_id} 轮：新增结果表超过 {MAX_NEW_TABLES_PER_ROUND} 个，"
                "其余未列入 new_tables（new table cap）。",
            )
            break
        path_result_like = _path_priority(path) > 0
        table, error = _parse_round_table(
            current_view, path, current_round_id, limitations
        )
        if table is None:
            if path_result_like:
                new_tables.append(
                    {
                        "path": path,
                        "format": _ext(path),
                        "rows": None,
                        "columns": None,
                        "header": [],
                        "numeric_fields": [],
                        "initial_values": [],
                        "summary": _new_table_summary(path, "?", "?", [], error),
                        "matching": "none",
                        "parse_error": error,
                    }
                )
                _add_limitation(
                    limitations,
                    f"第 {current_round_id} 轮：新增结果表 {path} 未解析（{error}），"
                    "仅记录文件名（new table unparsed）。",
                )
            continue
        header = table["header"]
        rows = table["rows"]
        if not _is_result_like_table(path, header):
            continue
        key_columns = _pick_key_single(header, rows)
        collected: list[dict[str, Any]] = []
        numeric_fields: set[str] = set()
        total_values = 0
        for cells, line_no in rows:
            row_key = (
                _format_row_key(
                    header, key_columns, _row_key_values(cells, key_columns)
                )
                if key_columns
                else f"row={line_no}"
            )
            for index, cell in enumerate(cells):
                number = _parse_number(cell)
                if number is None:
                    continue
                total_values += 1
                numeric_fields.add(_field_name(header, index))
                if len(collected) < MAX_NEW_TABLE_VALUES * 30:
                    collected.append(
                        {
                            "row_key": row_key,
                            "field": _field_name(header, index),
                            "value": number,
                            "value_text": cell.strip(),
                            "locator": f"row={line_no}",
                            "matching": "key" if key_columns else "row_order",
                            "key_columns": (
                                [_field_name(header, i) for i in key_columns]
                                if key_columns
                                else []
                            ),
                        }
                    )
        values = sorted(collected, key=_initial_sort_key)[:MAX_NEW_TABLE_VALUES]
        if total_values > MAX_NEW_TABLE_VALUES:
            _add_limitation(
                limitations,
                f"第 {current_round_id} 轮：新增结果表 {path} 有 {total_values} 个数值，"
                f"new_tables 仅展示前 {MAX_NEW_TABLE_VALUES} 项（new table value cap）。",
            )
        new_tables.append(
            {
                "path": path,
                "format": _ext(path),
                "rows": len(rows),
                "columns": len(header),
                "header": [_field_name(header, i) for i in range(min(len(header), 20))],
                "numeric_fields": sorted(numeric_fields),
                "initial_values": values,
                "summary": _new_table_summary(
                    path, len(rows), len(header), values
                ),
                "matching": "key" if key_columns else "row_order",
                "result_like": True,
            }
        )
    return new_tables


# ---------------------------------------------------------------------------
# Code method detection


def _strip_code_comments(text: str, ext: str) -> str:
    def _blank(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    text = re.sub(r"/\*.*?\*/", _blank, text, flags=re.S)
    markers: tuple[str, ...]
    if ext in ("do", "ado"):
        markers = ("//",)
    elif ext in ("py", "pyw", "r", "jl", "ipynb", "qmd", "rmd"):
        markers = ("#",)
    elif ext == "m":
        markers = ("%",)
    else:
        markers = ()
    result: list[str] = []
    for line in text.splitlines():
        if ext in ("do", "ado") and line.lstrip().startswith("*"):
            result.append("")
            continue
        if markers:
            quote: str | None = None
            cut = len(line)
            index = 0
            while index < len(line):
                char = line[index]
                if quote is not None:
                    if char == "\\":
                        index += 2
                        continue
                    if char == quote:
                        quote = None
                else:
                    if char in ("'", '"'):
                        quote = char
                    elif any(line.startswith(marker, index) for marker in markers):
                        cut = index
                        break
                index += 1
            line = line[:cut]
        result.append(line)
    return "\n".join(result)


def _method_hits(clean_line: str) -> list[str]:
    hits: list[str] = []
    for method in METHOD_ORDER:
        patterns = _METHOD_PATTERNS.get(method, ())
        if any(pattern.search(clean_line) for pattern in patterns):
            hits.append(method)
    if "IV/2SLS" not in hits and re.search(r"\bIV\b", clean_line):
        if re.search(
            r"(?i)(?:instrument|2sls|endog|first[\s-]*stage|ivreg|regression|"
            r"estimate|estimator|model|fit)",
            clean_line,
        ):
            hits.append("IV/2SLS")
    if "DiD/event study" not in hits and re.search(r"(?i)\bdid\b", clean_line):
        if _DID_CONTEXT.search(clean_line):
            hits.append("DiD/event study")
    if "RDD" not in hits and re.search(r"(?i)\brdd\b", clean_line):
        if _RDD_CONTEXT.search(clean_line):
            hits.append("RDD")
    if "Fixed effects" not in hits and re.search(r"(?i)\bfe\b", clean_line):
        if _FE_CONTEXT.search(clean_line):
            hits.append("Fixed effects")
    return _sort_methods(hits)


def _inference_hits(clean_line: str) -> list[str]:
    return [
        name
        for name in INFERENCE_ORDER
        if any(pattern.search(clean_line) for pattern in _INFERENCE_PATTERNS.get(name, ()))
    ]


_NOTEBOOK_OUTPUT_RE = re.compile(
    r"\d+%\|.*\|\s*\d+/\d+|\d+(?:\.\d+)?\s*(?:s|it)/s\b|\d+(?:\.\d+)?s/it\b"
)


def _is_notebook_non_code_line(clean_line: str, ext: str) -> bool:
    """Whether a raw notebook line is a title/output rather than code.

    Notebooks are scanned line by line from their JSON.  Markdown titles and
    captured progress bars are not program code and would otherwise look like
    method names or numeric settings (for example a tqdm progress line).
    """

    if ext not in ("ipynb", "qmd", "rmd"):
        return False
    lowered = clean_line.lower()
    if "#@title" in lowered or "#@markdown" in lowered:
        return True
    return bool(_NOTEBOOK_OUTPUT_RE.search(clean_line))


def _scan_code_methods(
    view: Mapping[str, Any], round_id: str, limitations: list[str]
) -> dict[str, Any]:
    code_files = [
        item
        for item in view["files"].values()
        if item.get("ext") in CODE_EXTENSIONS
    ]
    code_files.sort(key=lambda item: (-_path_priority(item["path"]), item["path"]))
    if len(code_files) > MAX_CODE_FILES:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：代码文件超过 {MAX_CODE_FILES} 个，仅扫描前若干个"
            "（code file cap）。",
        )
        code_files = code_files[:MAX_CODE_FILES]
    evidence_by_method: dict[str, list[dict[str, Any]]] = {}
    evidence_by_inference: dict[str, list[dict[str, Any]]] = {}
    for item in code_files:
        path = item["path"]
        text = _read_view_text(view, path, round_id, limitations)
        if text is None:
            continue
        clean_text = _strip_code_comments(text, item["ext"])
        clean_lines = clean_text.splitlines()
        raw_lines = text.splitlines()
        for index, clean_line in enumerate(clean_lines[:MAX_CODE_LINES]):
            if _is_notebook_non_code_line(clean_line, item["ext"]):
                continue
            command = _norm_ws(clean_line)
            if not command:
                continue
            line_no = index + 1
            raw_line_no = line_no
            for method in _method_hits(clean_line):
                bucket = evidence_by_method.setdefault(method, [])
                if len(bucket) < 2:
                    bucket.append(
                        {
                            "method": method,
                            "path": path,
                            "line": raw_line_no,
                            "command": _short_text(command, 140),
                        }
                    )
            for inference in _inference_hits(clean_line):
                bucket = evidence_by_inference.setdefault(inference, [])
                if len(bucket) < 1:
                    bucket.append(
                        {
                            "method": inference,
                            "path": path,
                            "line": raw_line_no,
                            "command": _short_text(command, 140),
                        }
                    )
        _ = raw_lines
        if len(clean_lines) > MAX_CODE_LINES:
            _add_limitation(
                limitations,
                f"第 {round_id} 轮：{path} 超过 {MAX_CODE_LINES} 行，仅扫描前面的代码"
                "（code line cap）。",
            )
    methods = _sort_methods(list(evidence_by_method))
    evidence = [entry for method in methods for entry in evidence_by_method[method]]
    inference = [name for name in INFERENCE_ORDER if name in evidence_by_inference]
    inference_evidence = [
        entry
        for name in inference
        for entry in evidence_by_inference[name]
    ]
    return {
        "methods": methods,
        "evidence_by_method": evidence_by_method,
        "evidence": evidence,
        "inference": inference,
        "inference_evidence": inference_evidence,
    }


def _method_changes(
    previous_scan: Mapping[str, Any],
    current_scan: Mapping[str, Any],
    previous_round_id: str,
    current_round_id: str,
) -> list[dict[str, Any]]:
    before = list(previous_scan.get("methods") or [])
    after = list(current_scan.get("methods") or [])
    removed = [method for method in before if method not in after]
    added = [method for method in after if method not in before]
    before_evidence = previous_scan.get("evidence_by_method") or {}
    after_evidence = current_scan.get("evidence_by_method") or {}
    changes: list[dict[str, Any]] = []
    for index in range(max(len(removed), len(added))):
        old_method = removed[index] if index < len(removed) else None
        new_method = added[index] if index < len(added) else None
        old_entry = (before_evidence.get(old_method) or [None])[0] if old_method else None
        new_entry = (after_evidence.get(new_method) or [None])[0] if new_method else None
        path = (
            new_entry["path"]
            if isinstance(new_entry, Mapping)
            else old_entry["path"]
            if isinstance(old_entry, Mapping)
            else ""
        )
        changes.append(
            {
                "before": old_method,
                "after": new_method,
                "command_before": old_entry["command"] if isinstance(old_entry, Mapping) else None,
                "command_after": new_entry["command"] if isinstance(new_entry, Mapping) else None,
                "path": path,
                "before_path": old_entry["path"] if isinstance(old_entry, Mapping) else None,
                "after_path": new_entry["path"] if isinstance(new_entry, Mapping) else None,
                "before_round_id": previous_round_id if old_method else None,
                "after_round_id": current_round_id if new_method else None,
                "before_locator": (
                    f"line={old_entry['line']}"
                    if isinstance(old_entry, Mapping)
                    else None
                ),
                "after_locator": (
                    f"line={new_entry['line']}"
                    if isinstance(new_entry, Mapping)
                    else None
                ),
            }
        )
    return changes


# ---------------------------------------------------------------------------
# Code specification candidates (control lists, formulas, feature columns,
# key numeric parameters).  These are pattern-based candidates, not proof of
# the fitted model or of execution.


def _balanced_paren_content(line: str, open_index: int) -> str | None:
    depth = 0
    quote: str | None = None
    index = open_index
    while index < len(line):
        char = line[index]
        if quote is not None:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        else:
            if char in ("'", '"'):
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    return line[open_index + 1 : index]
        index += 1
    return None


def _split_top_level(text: str, separators: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depth = 0
    quote: str | None = None
    index = 0
    while index < len(text):
        char = text[index]
        if quote is not None:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        else:
            if char in ("'", '"'):
                quote = char
            elif char in "([{":
                depth += 1
            elif char in ")]}":
                depth = max(0, depth - 1)
            elif char in separators and depth == 0:
                parts.append(text[start:index].strip())
                start = index + 1
        index += 1
    parts.append(text[start:].strip())
    return [part for part in parts if part]


def _spec_entry(
    *,
    kind: str,
    family: str,
    signature: str,
    tokens: Sequence[str],
    display: str,
    command: str,
    path: str,
    line: int,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "family": family,
        "signature": signature,
        "tokens": list(dict.fromkeys(str(token) for token in tokens)),
        "display": _short_text(display, 140),
        "command": _short_text(command, 140),
        "path": path,
        "line": line,
        "locator": f"line={line}",
    }


def _add_spec_entry(
    entries: dict[str, dict[str, Any]], entry: dict[str, Any]
) -> None:
    key = f"{entry['kind']}|{entry['family']}|{entry['signature']}"
    if key not in entries:
        entries[key] = entry


def _stata_spec_entries(clean_line: str, ext: str) -> list[dict[str, Any]]:
    if ext not in ("do", "ado"):
        return []
    match = _STATA_SPEC_RE.match(clean_line)
    if not match:
        return []
    command = match.group(1).lower()
    if command not in _STATA_ESTIMATORS:
        return []
    rest = match.group(2).strip()
    if command == "ivregress":
        rest = re.sub(r"^(?:2sls|liml|gmm)\b", "", rest, flags=re.I).strip()
    command_part = _split_top_level(rest, ",")[0] if rest else ""
    command_part = re.split(r"\s+(?:if|in)\b", command_part, maxsplit=1, flags=re.I)[
        0
    ]
    variables = [
        token for token in re.findall(r"[^\s()=]+", command_part) if token
    ]
    variables = list(dict.fromkeys(variables))
    if not variables:
        return []
    display = f"{command} " + " ".join(variables)
    signature = ",".join(sorted(set(variables)))
    return [
        _spec_entry(
            kind="regression_variables",
            family=_STATA_FAMILY.get(command, command),
            signature=signature,
            tokens=variables,
            display=display,
            command=_norm_ws(clean_line),
            path="",
            line=0,
        )
    ]


def _formula_terms(formula: str) -> list[str]:
    terms = [
        _norm_ws(term)
        for term in _split_top_level(formula, "+|~")
        if _norm_ws(term)
    ]
    return list(dict.fromkeys(terms))


def _formula_spec_entries(clean_line: str, ext: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if ext in ("r", "rmd", "qmd"):
        for match in _R_FORMULA_CMD_RE.finditer(clean_line):
            open_index = clean_line.find("(", match.end() - 1)
            content = _balanced_paren_content(clean_line, open_index)
            if content is None:
                continue
            formula = ""
            for argument in _split_top_level(content, ","):
                if "~" in argument:
                    formula = argument
                    break
            if not formula:
                continue
            terms = _formula_terms(formula)
            if not terms:
                continue
            command = match.group(1)
            entries.append(
                _spec_entry(
                    kind="r_formula",
                    family=command.lower(),
                    signature=",".join(sorted(set(terms))),
                    tokens=terms,
                    display=f"{command}({_norm_ws(formula)})",
                    command=_norm_ws(clean_line),
                    path="",
                    line=0,
                )
            )
    if ext in ("py", "pyw", "ipynb", "qmd", "rmd"):
        for match in _PY_FORMULA_RE.finditer(clean_line):
            formula = match.group(3).strip()
            if "~" not in formula:
                continue
            terms = _formula_terms(formula)
            if not terms:
                continue
            method = match.group(1)
            entries.append(
                _spec_entry(
                    kind="r_formula",
                    family=method.lower(),
                    signature=",".join(sorted(set(terms))),
                    tokens=terms,
                    display=f'{method}("{_norm_ws(formula)}")',
                    command=_norm_ws(clean_line),
                    path="",
                    line=0,
                )
            )
    return entries


def _python_feature_entries(clean_line: str, ext: str) -> list[dict[str, Any]]:
    if ext not in ("py", "pyw", "ipynb", "qmd"):
        return []
    match = _PY_ASSIGN_RE.match(clean_line)
    if not match:
        return []
    lhs, rhs = match.group(1), match.group(2).strip()
    if not _PY_FEATURE_LHS_RE.match(lhs):
        return []
    names: list[str] = []
    for inner in re.findall(r"\[\[\s*([^\]]*?)\s*\]\]", rhs):
        names.extend(re.findall(r"['\"]([^'\"]+)['\"]", inner))
    for inner in re.findall(
        r"\.loc\s*\[\s*:[^,]*,\s*\[([^\]]*)\]", rhs
    ):
        names.extend(re.findall(r"['\"]([^'\"]+)['\"]", inner))
    if not names and rhs.startswith("[") and rhs.endswith("]"):
        names = re.findall(r"['\"]([^'\"]+)['\"]", rhs)
        if not names:
            names = [
                token.strip()
                for token in _split_top_level(rhs[1:-1], ",")
                if re.fullmatch(r"[A-Za-z_]\w*", token.strip())
            ]
    names = list(dict.fromkeys(names))
    if not names:
        return []
    return [
        _spec_entry(
            kind="python_features",
            family=lhs.lower(),
            signature=",".join(sorted(set(names))),
            tokens=names,
            display=f"{lhs} = [{', '.join(names)}]",
            command=_norm_ws(clean_line),
            path="",
            line=0,
        )
    ]


def _python_estimator_spec_entries(
    clean_line: str, ext: str
) -> list[dict[str, Any]]:
    if ext not in ("py", "pyw", "ipynb", "qmd"):
        return []
    entries: list[dict[str, Any]] = []
    for match in _PY_ESTIMATOR_RE.finditer(clean_line):
        open_index = clean_line.find("(", match.end() - 1)
        content = _balanced_paren_content(clean_line, open_index)
        if content is None:
            continue
        args = [_short_text(arg, 80) for arg in _split_top_level(content, ",")]
        args = [arg for arg in args if arg]
        if not args:
            continue
        method = match.group(1)
        entries.append(
            _spec_entry(
                kind="python_estimator_call",
                family=method.lower(),
                signature=";".join(args),
                tokens=args,
                display=f"{method}({', '.join(args)})",
                command=_norm_ws(clean_line),
                path="",
                line=0,
            )
        )
    return entries


def _numeric_parameter_spec_entries(clean_line: str, ext: str) -> list[dict[str, Any]]:
    if ext not in CODE_EXTENSIONS:
        return []
    if _SEED_RE.search(clean_line):
        return []
    numbers = _NUM_LITERAL_RE.findall(clean_line)
    if not numbers:
        return []
    keyword = _PARAM_KEYWORD_RE.search(clean_line)
    comparison = _COMPARISON_RE.search(clean_line)
    if not keyword and not (
        comparison is not None and _CONDITION_CONTEXT_RE.search(clean_line)
    ):
        return []
    family = (
        re.sub(r"\s+", "_", keyword.group(0).lower()) if keyword else "condition"
    )
    normalized = _norm_ws(clean_line)
    return [
        _spec_entry(
            kind="numeric_parameter",
            family=family,
            signature=normalized,
            tokens=numbers,
            display=normalized,
            command=normalized,
            path="",
            line=0,
        )
    ]


def _strip_seed_controls(clean_line: str) -> str:
    """Remove random-state/seed controls before specification-signal scanning."""
    line = _SEED_CALL_RE.sub(" ", clean_line)
    line = _SEED_ASSIGN_RE.sub(" ", line)
    line = _STATA_SEED_RE.sub(" ", line)
    return line


def _replication_setting_entries(
    clean_line: str, ext: str
) -> list[dict[str, Any]]:
    if ext not in CODE_EXTENSIONS:
        return []
    if _SEED_RE.search(clean_line):
        return []
    numbers = _NUM_LITERAL_RE.findall(clean_line)
    if not numbers:
        return []
    keyword = _REPLICATION_CODE_RE.search(clean_line)
    loop = _LOOP_COUNT_RE.search(clean_line)
    if keyword is None and loop is None:
        return []
    normalized = _norm_ws(clean_line)
    family = (
        keyword.group(0).lower()
        if keyword is not None
        else "loop_count"
    )
    return [
        _spec_entry(
            kind="replication_setting",
            family=family,
            signature=normalized,
            tokens=numbers,
            display=normalized,
            command=normalized,
            path="",
            line=0,
        )
    ]


def _scan_code_specifications(
    view: Mapping[str, Any], round_id: str, limitations: list[str]
) -> dict[str, Any]:
    code_files = [
        item for item in view["files"].values() if item.get("ext") in CODE_EXTENSIONS
    ]
    code_files.sort(key=lambda item: (-_path_priority(item["path"]), item["path"]))
    if len(code_files) > MAX_CODE_FILES:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：代码文件超过 {MAX_CODE_FILES} 个，仅扫描前若干个"
            "（code file cap）。",
        )
        code_files = code_files[:MAX_CODE_FILES]
    entries: dict[str, dict[str, Any]] = {}
    replication_entries: dict[str, dict[str, Any]] = {}
    for item in code_files:
        path = item["path"]
        text = _read_view_text(view, path, round_id, limitations)
        if text is None:
            continue
        clean_lines = _strip_code_comments(text, item["ext"]).splitlines()
        for index, raw_clean_line in enumerate(clean_lines[:MAX_CODE_LINES]):
            if _is_notebook_non_code_line(raw_clean_line, item["ext"]):
                continue
            clean_line = _strip_seed_controls(raw_clean_line)
            if not clean_line.strip():
                continue
            line_no = index + 1
            candidates: list[dict[str, Any]] = []
            candidates.extend(_stata_spec_entries(clean_line, item["ext"]))
            candidates.extend(_formula_spec_entries(clean_line, item["ext"]))
            candidates.extend(_python_feature_entries(clean_line, item["ext"]))
            candidates.extend(
                _python_estimator_spec_entries(clean_line, item["ext"])
            )
            candidates.extend(
                _numeric_parameter_spec_entries(clean_line, item["ext"])
            )
            for entry in candidates:
                entry["path"] = path
                entry["line"] = line_no
                entry["locator"] = f"line={line_no}"
                _add_spec_entry(entries, entry)
            for entry in _replication_setting_entries(clean_line, item["ext"]):
                entry["path"] = path
                entry["line"] = line_no
                entry["locator"] = f"line={line_no}"
                _add_spec_entry(replication_entries, entry)
    return {
        "entries": entries,
        "replication_entries": replication_entries,
    }


def _closest_spec_entry(
    entry: Mapping[str, Any], candidates: Sequence[Mapping[str, Any]]
) -> Mapping[str, Any] | None:
    if not candidates:
        return None
    entry_tokens = set(entry.get("tokens") or [])
    return min(
        candidates,
        key=lambda candidate: (
            len(entry_tokens ^ set(candidate.get("tokens") or [])),
            str(candidate.get("path") or ""),
            int(candidate.get("line") or 0),
        ),
    )


def _spec_change_entry(
    *,
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
    base_for_added: Mapping[str, Any] | None,
    base_for_removed: Mapping[str, Any] | None,
    previous_round_id: str,
    current_round_id: str,
) -> dict[str, Any]:
    reference = after or before or {}
    added: list[str] = []
    removed: list[str] = []
    if after is not None:
        base_tokens = set(
            (base_for_added or before or {}).get("tokens") or []
        )
        added = [
            token
            for token in after.get("tokens") or []
            if token not in base_tokens
        ]
    if before is not None:
        base_tokens = set(
            (base_for_removed or after or {}).get("tokens") or []
        )
        removed = [
            token
            for token in before.get("tokens") or []
            if token not in base_tokens
        ]
    path = (after or before or {}).get("path") or ""
    return {
        "kind": reference.get("kind") or "unknown",
        "family": reference.get("family") or "",
        "path": path,
        "before": before.get("display") if before is not None else None,
        "after": after.get("display") if after is not None else None,
        "command_before": before.get("command") if before is not None else None,
        "command_after": after.get("command") if after is not None else None,
        "before_path": before.get("path") if before is not None else None,
        "after_path": after.get("path") if after is not None else None,
        "before_round_id": previous_round_id if before is not None else None,
        "after_round_id": current_round_id if after is not None else None,
        "before_locator": before.get("locator") if before is not None else None,
        "after_locator": after.get("locator") if after is not None else None,
        "added": added,
        "removed": removed,
        "similar_to_before": (
            base_for_added.get("display")
            if after is not None
            and before is None
            and base_for_added is not None
            else None
        ),
        "similar_to_after": (
            base_for_removed.get("display")
            if before is not None
            and after is None
            and base_for_removed is not None
            else None
        ),
    }


def _specification_changes(
    previous_scan: Mapping[str, Any],
    current_scan: Mapping[str, Any],
    previous_round_id: str,
    current_round_id: str,
) -> list[dict[str, Any]]:
    """Compare regression/feature/formula signatures and numeric parameters."""
    before_entries: dict[str, list[Mapping[str, Any]]] = {}
    after_entries: dict[str, list[Mapping[str, Any]]] = {}
    for entry in (previous_scan.get("entries") or {}).values():
        before_entries.setdefault(entry["kind"], []).append(entry)
    for entry in (current_scan.get("entries") or {}).values():
        after_entries.setdefault(entry["kind"], []).append(entry)
    changes: list[dict[str, Any]] = []
    for kind in sorted(
        set(before_entries) | set(after_entries),
        key=lambda value: (_SPEC_KIND_ORDER.get(value, 9), value),
    ):
        before_kind = before_entries.get(kind, [])
        after_kind = after_entries.get(kind, [])
        before_by_family: dict[str, list[Mapping[str, Any]]] = {}
        after_by_family: dict[str, list[Mapping[str, Any]]] = {}
        for entry in before_kind:
            before_by_family.setdefault(entry["family"], []).append(entry)
        for entry in after_kind:
            after_by_family.setdefault(entry["family"], []).append(entry)
        for family in sorted(set(before_by_family) | set(after_by_family)):
            before_list = before_by_family.get(family, [])
            after_list = after_by_family.get(family, [])
            before_signatures = {entry["signature"] for entry in before_list}
            after_signatures = {entry["signature"] for entry in after_list}
            common = before_signatures & after_signatures
            before_only = [
                entry for entry in before_list if entry["signature"] not in common
            ]
            after_only = [
                entry for entry in after_list if entry["signature"] not in common
            ]
            # Greedy pairing by the smallest symmetric difference of variables.
            pairs: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
            remaining_after = list(after_only)
            for before_entry in before_only:
                if not remaining_after:
                    break
                best = min(
                    remaining_after,
                    key=lambda after_entry: (
                        len(
                            set(before_entry.get("tokens") or [])
                            ^ set(after_entry.get("tokens") or [])
                        ),
                        str(after_entry.get("path") or ""),
                        int(after_entry.get("line") or 0),
                    ),
                )
                remaining_after.remove(best)
                pairs.append((before_entry, best))
            paired_before = {id(pair[0]) for pair in pairs}
            paired_after = {id(pair[1]) for pair in pairs}
            for before_entry, after_entry in pairs:
                changes.append(
                    _spec_change_entry(
                        before=before_entry,
                        after=after_entry,
                        base_for_added=None,
                        base_for_removed=None,
                        previous_round_id=previous_round_id,
                        current_round_id=current_round_id,
                    )
                )
            for before_entry in before_only:
                if id(before_entry) in paired_before:
                    continue
                base = _closest_spec_entry(before_entry, after_list)
                changes.append(
                    _spec_change_entry(
                        before=before_entry,
                        after=None,
                        base_for_added=None,
                        base_for_removed=base,
                        previous_round_id=previous_round_id,
                        current_round_id=current_round_id,
                    )
                )
            for after_entry in after_only:
                if id(after_entry) in paired_after:
                    continue
                base = _closest_spec_entry(after_entry, before_list)
                changes.append(
                    _spec_change_entry(
                        before=None,
                        after=after_entry,
                        base_for_added=base,
                        base_for_removed=None,
                        previous_round_id=previous_round_id,
                        current_round_id=current_round_id,
                    )
                )
    changes.sort(
        key=lambda item: (
            _SPEC_KIND_ORDER.get(str(item.get("kind")), 9),
            str(item.get("family") or ""),
            str(item.get("path") or ""),
            str(item.get("after") or item.get("before") or ""),
        )
    )
    return changes


def _spec_phrase(change: Mapping[str, Any]) -> str:
    kind = str(change.get("kind") or "")
    added = [str(item) for item in change.get("added") or []]
    removed = [str(item) for item in change.get("removed") or []]
    if kind == "numeric_parameter":
        before = change.get("before")
        after = change.get("after")
        if before and after:
            return (
                "参数/样本条件调整："
                + _short_text(before, 42)
                + " → "
                + _short_text(after, 42)
            )
        if after:
            return "新增参数/样本条件：" + _short_text(after, 48)
        return "移除参数/样本条件：" + _short_text(before or "", 48)
    if added and removed:
        phrase = f"新增 {', '.join(added[:4])}、移除 {', '.join(removed[:4])}"
    elif added:
        phrase = f"新增 {', '.join(added[:4])}"
        if len(added) > 4:
            phrase += " 等"
    elif removed:
        phrase = f"移除 {', '.join(removed[:4])}"
        if len(removed) > 4:
            phrase += " 等"
    else:
        phrase = "设定调整（" + _short_text(
            str(change.get("after") or change.get("before") or ""), 48
        ) + "）"
    if kind == "r_formula":
        return "公式项：" + phrase
    if kind == "python_features":
        return "特征列：" + phrase
    if kind == "python_estimator_call":
        return "估计器参数：" + phrase
    return "回归变量：" + phrase


def _spec_summary(specification_changes: Sequence[Mapping[str, Any]]) -> str:
    phrases: list[str] = []
    for change in specification_changes[:2]:
        phrase = _spec_phrase(change)
        if phrase and phrase not in phrases:
            phrases.append(phrase)
    if len(specification_changes) > 2:
        phrases.append(f"等 {len(specification_changes)} 项")
    return "；".join(phrases) or "分析设定变化"


def _visible_spec_changes(
    round_item: Mapping[str, Any],
) -> list[Mapping[str, Any]]:
    """Spec changes worth showing in a card: same-family edits or spec-only."""
    changes = round_item.get("specification_changes")
    if not isinstance(changes, list):
        return []
    visible = [
        change
        for change in changes
        if isinstance(change, Mapping)
        and (
            (change.get("before") is not None and change.get("after") is not None)
            or round_item.get("methods_changed") is False
        )
    ]
    return visible[:4]


# ---------------------------------------------------------------------------
# Notes, paper and headings


def _detect_heading(
    lines: Sequence[str], index: int, ext: str
) -> tuple[int, str] | None:
    line = lines[index].rstrip()
    stripped = line.strip()
    if not stripped:
        return None
    if ext in ("md", "markdown", "mdx"):
        match = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", stripped)
        if match:
            return len(match.group(1)), _norm_ws(match.group(2))
        if index + 1 < len(lines) and re.match(r"^\s*(=+|-+)\s*$", lines[index + 1]):
            if not re.match(r"^\s*(=+|-+)\s*$", line):
                return (1 if "=" in lines[index + 1] else 2), _norm_ws(stripped)
        return None
    if ext in ("tex", "latex"):
        match = re.match(
            r"^\\(part|chapter|section|subsection|subsubsection|paragraph)\*?\s*\{([^{}]*)\}",
            stripped,
        )
        if match:
            levels = {
                "part": 1,
                "chapter": 1,
                "section": 2,
                "subsection": 3,
                "subsubsection": 4,
                "paragraph": 5,
            }
            title = _norm_ws(match.group(2))
            if title:
                return levels.get(match.group(1), 2), title
        return None
    # Plain text / reStructuredText: underline headings and a small known set.
    if index + 1 < len(lines) and re.match(r"^\s*[=\-~^#*+]{3,}\s*$", lines[index + 1]):
        if len(stripped) <= 100 and not re.match(r"^\s*[=\-~^#*+]{3,}\s*$", stripped):
            return 1, _norm_ws(stripped)
    if stripped.lower() in _HEADING_NAMES and len(stripped) <= 60:
        if index + 1 >= len(lines) or not lines[index + 1].strip():
            return 2, _norm_ws(stripped)
    return None


def _section_kind(title: str) -> str:
    if _QUESTION_SECTION_RE.search(title) and not re.search(
        r"conclusion|结论", title, re.I
    ):
        return "question"
    if _LIMITATION_SECTION_RE.search(title) and not re.search(
        r"conclusion|结论", title, re.I
    ):
        return "limitation"
    if _CONCLUSION_SECTION_RE.search(title):
        return "conclusion"
    if _LIMITATION_SECTION_RE.search(title):
        return "limitation"
    return "other"


def _analyze_text_doc(text: str, path: str, ext: str) -> dict[str, Any]:
    lines = text.splitlines()
    sections: list[str] = [""] * (len(lines) + 1)
    section_kinds: list[frozenset[str]] = [frozenset()] * (len(lines) + 1)
    headings: dict[int, dict[str, Any]] = {}
    stack: list[tuple[int, str, str]] = []
    fence = False
    abstract_entry: tuple[int, str, str] | None = None
    for index in range(len(lines)):
        line_no = index + 1
        stripped = lines[index].strip()
        if ext in ("md", "markdown", "mdx") and stripped.startswith("```"):
            fence = not fence
            sections[line_no] = stack[-1][1] if stack else ""
            section_kinds[line_no] = frozenset(kind for _, _, kind in stack)
            continue
        if ext in ("tex", "latex") and re.search(r"\\begin\{abstract\}", stripped):
            abstract_entry = (1, "Abstract", "conclusion")
            stack = [entry for entry in stack if entry[0] < 100]
            stack.append(abstract_entry)
            headings[line_no] = {"title": "Abstract", "kind": "conclusion"}
            sections[line_no] = "Abstract"
            section_kinds[line_no] = frozenset(["conclusion"])
            continue
        if ext in ("tex", "latex") and re.search(r"\\end\{abstract\}", stripped):
            if abstract_entry is not None:
                stack = [entry for entry in stack if entry is not abstract_entry]
                abstract_entry = None
            sections[line_no] = "Abstract"
            section_kinds[line_no] = frozenset(["conclusion"])
            continue
        detected = None if fence else _detect_heading(lines, index, ext)
        if detected is not None:
            level, title = detected
            while stack and stack[-1][0] >= level:
                if stack[-1] is abstract_entry:
                    abstract_entry = None
                stack.pop()
            kind = _section_kind(title)
            entry = (level, title, kind)
            stack.append(entry)
            headings[line_no] = {"title": title, "kind": kind, "line": line_no}
            sections[line_no] = title
            section_kinds[line_no] = frozenset([kind])
            continue
        sections[line_no] = stack[-1][1] if stack else ""
        section_kinds[line_no] = frozenset(kind for _, _, kind in stack)
    return {
        "lines": lines,
        "sections": sections,
        "section_kinds": section_kinds,
        "headings": headings,
        "path": path,
    }


def _section_titles(scan: Mapping[str, Any], kind: str) -> set[str]:
    return {
        entry["title"].strip().lower()
        for entry in scan["headings"].values()
        if entry["kind"] == kind
    }


def _is_noise_line(raw: str, ext: str) -> bool:
    line = raw.strip()
    if not line:
        return True
    low = line.lower()
    if low in ("table of contents", "contents", "目录", "toc"):
        return True
    if re.match(r"^\s*\[[^\]]+\]\(#[^)]+\)\s*$", line):
        return True
    if re.match(r"^\s*[-*+]?\s*\[[^\]]+\]\(#[^)]+\)\s*$", line):
        return True
    if re.search(r"\.{4,}\s*\d+\s*$", line):
        return True
    if low.startswith("\\tableofcontents") or low.startswith("\\listoffigures"):
        return True
    if re.match(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$", line):
        return True
    if line.startswith("|") and line.endswith("|"):
        return True
    if re.match(r"^(?:```|~~~)", line):
        return True
    if re.match(r"^<!--.*-->$", line):
        return True
    if re.match(r"^(?:---+|\*\*\*+|___+)$", line):
        return True
    if re.match(r"^[=\-~^#*+]{3,}$", line):
        return True
    if re.match(r"^!\[[^\]]*\]\([^)]*\)\s*$", line):
        return True
    if ext in ("tex", "latex"):
        if re.match(
            r"^\\(?:begin|end|label|hline|toprule|midrule|bottomrule|centering|"
            r"includegraphics|caption|bibliography|bibliographystyle|documentclass|"
            r"usepackage|maketitle|clearpage|newpage|appendix|vspace|hspace|"
            r"setlength|renewcommand|newcommand|definecolor|pagestyle)\b",
            line,
        ):
            return True
        if re.match(r"^%.*$", line):
            return True
        if "&" in line and (line.endswith("\\\\") or line.count("&") >= 1):
            return True
        if re.match(r"^\\(?:item)\b", line) and len(line) <= 8:
            return True
    if ext in ("md", "markdown", "mdx"):
        if re.match(r"^#{1,6}\s*$", line):
            return True
        if re.match(r"^[-*+]\s*$", line):
            return True
    return False


def _clean_excerpt(raw: str, ext: str) -> str:
    line = raw.strip()
    line = re.sub(r"^>\s*", "", line)
    line = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)
    line = re.sub(r"^\\item\s*", "", line)
    if ext in ("tex", "latex"):
        line = re.sub(r"\\cite\{[^{}]*\}", "", line)
        line = re.sub(
            r"\\(?:textbf|textit|emph|text|textrm|textsf)\{([^{}]*)\}", r"\1", line
        )
    line = _norm_ws(line)
    line = re.sub(r"^%\s*", "", line)
    return _short_text(line, 200)


def _extract_initial_notes(
    view: Mapping[str, Any], round_id: str, limitations: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    candidates: list[dict[str, Any]] = []
    for item in sorted(view["files"].values(), key=lambda entry: entry["path"]):
        path = item["path"]
        if not _is_note_path(path):
            continue
        text = _read_view_text(view, path, round_id, limitations)
        if text is None:
            continue
        text = _trim_text_lines(text, round_id, path, limitations)
        ext = item["ext"]
        scan = _analyze_text_doc(text, path, ext)
        for line_no, raw in enumerate(scan["lines"], start=1):
            if line_no in scan["headings"]:
                continue
            if _is_noise_line(raw, ext):
                continue
            excerpt = _clean_excerpt(raw, ext)
            if len(excerpt) < 12:
                continue
            kinds = scan["section_kinds"][line_no]
            signal = bool(_SIGNAL_RE.search(excerpt))
            if not (signal or "question" in kinds or "conclusion" in kinds):
                continue
            candidates.append(
                {
                    "path": path,
                    "line": line_no,
                    "excerpt": excerpt,
                    "section": scan["sections"][line_no],
                    "signal": signal,
                    "_priority": 0
                    if ("question" in kinds or "conclusion" in kinds)
                    else 1,
                }
            )
    candidates.sort(key=lambda entry: (entry["_priority"], entry["path"], entry["line"]))
    notes = candidates[:MAX_INITIAL_NOTES]
    for note in notes:
        note.pop("_priority", None)
    return notes, []


def _extract_text_changes(
    previous_view: Mapping[str, Any],
    current_view: Mapping[str, Any],
    *,
    previous_round_id: str,
    current_round_id: str,
    limitations: list[str],
) -> dict[str, Any]:
    notes_changed: list[dict[str, Any]] = []
    headings_changed: list[dict[str, Any]] = []
    question_changed = False
    conclusion_changed = False
    limitation_changed = False
    conclusion_candidates: list[dict[str, Any]] = []
    removed_hashes = {
        item["sha256"]
        for path, item in previous_view["files"].items()
        if path not in current_view["files"]
    }
    note_files = [
        item
        for item in sorted(current_view["files"].values(), key=lambda entry: entry["path"])
        if _is_note_path(item["path"])
    ]
    if len(note_files) > MAX_TEXT_FILES:
        _add_limitation(
            limitations,
            f"第 {current_round_id} 轮：笔记/论文文件超过 {MAX_TEXT_FILES} 个，"
            "仅读取按路径排序的前若干个（text file cap）。",
        )
        note_files = note_files[:MAX_TEXT_FILES]
    for item in note_files:
        path = item["path"]
        ext = item["ext"]
        current_text = _read_view_text(current_view, path, current_round_id, limitations)
        if current_text is None:
            continue
        current_text = _trim_text_lines(
            current_text, current_round_id, path, limitations
        )
        current_scan = _analyze_text_doc(current_text, path, ext)
        old_text: str | None = None
        if path in previous_view["files"]:
            if item["sha256"] == previous_view["files"][path]["sha256"]:
                continue
            old_text = _read_view_text(previous_view, path, previous_round_id, limitations)
            if old_text is not None:
                old_text = _trim_text_lines(
                    old_text, previous_round_id, path, limitations
                )
        else:
            # A pure rename (identical bytes under a removed path) is not new prose.
            if item["sha256"] in removed_hashes:
                continue
        old_scan = (
            _analyze_text_doc(old_text, path, ext) if old_text is not None else None
        )
        new_headings = current_scan["headings"]
        old_headings = old_scan["headings"] if old_scan is not None else {}
        new_titles = {
            (entry["title"].strip().lower(), entry["kind"]): line_no
            for line_no, entry in new_headings.items()
        }
        old_titles = {
            (entry["title"].strip().lower(), entry["kind"]): line_no
            for line_no, entry in (old_headings or {}).items()
        }
        for (title, kind), line_no in sorted(new_titles.items(), key=lambda pair: pair[1]):
            if (title, kind) not in old_titles and kind in (
                "question",
                "conclusion",
                "limitation",
            ):
                headings_changed.append(
                    {
                        "path": path,
                        "line": line_no,
                        "title": new_headings[line_no]["title"],
                        "change": "added",
                        "kind": kind,
                    }
                )
                if kind == "question":
                    question_changed = True
                elif kind == "conclusion":
                    conclusion_changed = True
                else:
                    limitation_changed = True
        for (title, kind), line_no in sorted(old_titles.items(), key=lambda pair: pair[1]):
            if (title, kind) not in new_titles and kind in (
                "question",
                "conclusion",
                "limitation",
            ):
                headings_changed.append(
                    {
                        "path": path,
                        "line": line_no,
                        "title": old_headings[line_no]["title"],
                        "change": "removed",
                        "kind": kind,
                    }
                )
                if kind == "question":
                    question_changed = True
                elif kind == "conclusion":
                    conclusion_changed = True
                else:
                    limitation_changed = True
        if old_scan is not None:
            if _section_titles(current_scan, "question") != _section_titles(
                old_scan, "question"
            ):
                question_changed = True
            if _section_titles(current_scan, "conclusion") != _section_titles(
                old_scan, "conclusion"
            ):
                conclusion_changed = True
            if _section_titles(current_scan, "limitation") != _section_titles(
                old_scan, "limitation"
            ):
                limitation_changed = True
            added_indices = _diff_added(current_scan["lines"], old_scan["lines"])
        else:
            added_indices = set(range(len(current_scan["lines"])))
        conclusion_doc = bool(_CONCLUSION_DOC_RE.search(path))
        limitation_doc = bool(_LIMITATION_SECTION_RE.search(path))
        for index in sorted(added_indices):
            line_no = index + 1
            if line_no in current_scan["headings"]:
                continue
            raw = current_scan["lines"][index]
            if _is_noise_line(raw, ext):
                continue
            excerpt = _clean_excerpt(raw, ext)
            if len(excerpt) < 12:
                continue
            kinds = current_scan["section_kinds"][line_no]
            signal = bool(_SIGNAL_RE.search(excerpt))
            if "question" in kinds or _QUESTION_PROSE_RE.search(excerpt):
                question_changed = True
            strong_conclusion = bool(_CONCLUSION_PROSE_RE.search(excerpt))
            mention_conclusion = bool(_CONCLUSION_MENTION_RE.search(excerpt))
            if "conclusion" in kinds or conclusion_doc or strong_conclusion:
                conclusion_changed = True
            if strong_conclusion or mention_conclusion:
                conclusion_candidates.append(
                    {
                        "path": path,
                        "line": line_no,
                        "excerpt": excerpt,
                        "category": (
                            "explicit_retraction_or_revision"
                            if strong_conclusion
                            else "conclusion_or_evidence_mention"
                        ),
                    }
                )
            if (
                "limitation" in kinds
                or limitation_doc
                or _LIMITATION_PROSE_RE.search(excerpt)
            ):
                limitation_changed = True
            notes_changed.append(
                {
                    "path": path,
                    "line": line_no,
                    "excerpt": excerpt,
                    "section": current_scan["sections"][line_no],
                    "signal": signal,
                    "_priority": 0 if signal else 1,
                }
            )
    notes_changed.sort(
        key=lambda entry: (entry["_priority"], entry["path"], entry["line"])
    )
    notes_changed = notes_changed[:MAX_NOTES_CHANGED]
    for note in notes_changed:
        note.pop("_priority", None)
    # Cap structural heading changes; added before removed.
    headings_changed.sort(key=lambda entry: (entry["path"], entry["line"]))
    headings_changed = headings_changed[:MAX_HEADINGS_CHANGED]
    return {
        "notes_changed": notes_changed,
        "headings_changed": headings_changed,
        "question_changed": question_changed,
        "conclusion_changed": conclusion_changed,
        "conclusion_candidate": bool(conclusion_candidates),
        "conclusion_candidates": conclusion_candidates[:8],
        "limitation_changed": limitation_changed,
    }


def _diff_added(new_lines: Sequence[str], old_lines: Sequence[str]) -> set[int]:
    matcher = difflib.SequenceMatcher(None, list(old_lines), list(new_lines), autojunk=False)
    added: set[int] = set()
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag in ("insert", "replace"):
            added.update(range(j1, j2))
    return added


# ---------------------------------------------------------------------------
# Observations and file-level changes


def _observations_index(observations: Any) -> dict[str, Any]:
    if not isinstance(observations, Mapping):
        return {
            "rounds": {},
            "inventory_only": set(),
            "method": "",
            "project_title": "",
            "present": False,
        }
    rounds_map: dict[str, Mapping[str, Any]] = {}
    raw_rounds = observations.get("rounds")
    if isinstance(raw_rounds, list):
        for round_item in raw_rounds:
            if isinstance(round_item, Mapping) and round_item.get("id") is not None:
                rounds_map[str(round_item.get("id"))] = round_item
    inventory_only: set[str] = set()
    summary = observations.get("summary")
    if isinstance(summary, Mapping) and isinstance(
        summary.get("inventory_only_round_ids"), list
    ):
        inventory_only = {
            str(item) for item in summary.get("inventory_only_round_ids") or []
        }
    method = observations.get("method") if isinstance(observations.get("method"), str) else ""
    project = observations.get("project")
    title = ""
    if isinstance(project, Mapping) and isinstance(project.get("title"), str):
        title = project["title"]
    return {
        "rounds": rounds_map,
        "inventory_only": inventory_only,
        "method": method,
        "project_title": title,
        "present": True,
    }


def _observation_usable(obs: Mapping[str, Any], round_id: str) -> bool:
    round_item = obs["rounds"].get(round_id)
    if not isinstance(round_item, Mapping):
        return False
    if round_id in obs["inventory_only"]:
        return False
    source = round_item.get("source")
    kind = source.get("kind") if isinstance(source, Mapping) else None
    if isinstance(kind, str) and kind and kind != "git":
        return False
    return True


def _cap_path_list(
    paths: Sequence[Any], round_id: str, label: str, limitations: list[str]
) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in paths:
        safe = _safe_relative(raw)
        if safe is None or safe in seen:
            continue
        seen.add(safe)
        cleaned.append(safe)
    if len(cleaned) > MAX_FILES_PER_LIST:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：{label} 文件超过 {MAX_FILES_PER_LIST} 个，已截断（file list cap）。",
        )
        cleaned = cleaned[:MAX_FILES_PER_LIST]
    return sorted(cleaned)


def _file_lists_for_round(
    *,
    round_id: str,
    is_first: bool,
    observation: Mapping[str, Any] | None,
    obs_usable: bool,
    current_view: Mapping[str, Any] | None,
    previous_view: Mapping[str, Any] | None,
    limitations: list[str],
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "added": [],
        "modified": [],
        "removed": [],
        "renamed": [],
        "source": "unavailable",
    }
    if obs_usable and isinstance(observation, Mapping):
        files = observation.get("files")
        files = files if isinstance(files, Mapping) else {}
        renamed_raw = files.get("renamed")
        renamed: list[dict[str, str]] = []
        if isinstance(renamed_raw, list):
            for item in renamed_raw:
                if not isinstance(item, Mapping):
                    continue
                old = _safe_relative(item.get("from"))
                new = _safe_relative(item.get("to"))
                if old and new:
                    renamed.append({"from": old, "to": new})
        renamed = renamed[:MAX_FILES_PER_LIST]
        result.update(
            {
                "added": _cap_path_list(files.get("added") or [], round_id, "新增", limitations),
                "modified": _cap_path_list(
                    files.get("modified") or [], round_id, "修改", limitations
                ),
                "removed": _cap_path_list(
                    files.get("removed") or [], round_id, "删除", limitations
                ),
                "renamed": renamed,
                "source": "observations",
            }
        )
        return result
    if current_view is None:
        return result
    current_hashes = {
        path: item["sha256"] for path, item in current_view["files"].items()
    }
    if is_first or previous_view is None:
        if is_first:
            result.update(
                {
                    "added": sorted(current_hashes),
                    "source": "view_history",
                }
            )
        else:
            _add_limitation(
                limitations,
                f"第 {round_id} 轮：未提供 observations 且上一轮历史视图不可用，"
                "未列出文件增删改（file-level diff unavailable）。",
            )
        return result
    previous_hashes = {
        path: item["sha256"] for path, item in previous_view["files"].items()
    }
    added_paths = sorted(set(current_hashes) - set(previous_hashes))
    removed_paths = sorted(set(previous_hashes) - set(current_hashes))
    modified_paths = sorted(
        path
        for path in set(current_hashes) & set(previous_hashes)
        if current_hashes[path] != previous_hashes[path]
    )
    # Pair byte-identical added/removed files as renames.
    removed_by_hash: dict[str, list[str]] = {}
    for path in removed_paths:
        removed_by_hash.setdefault(previous_hashes[path], []).append(path)
    renamed: list[dict[str, str]] = []
    remaining_added: list[str] = []
    for path in added_paths:
        match = removed_by_hash.get(current_hashes[path])
        if match:
            old = match.pop(0)
            renamed.append({"from": old, "to": path})
        else:
            remaining_added.append(path)
    renamed_from = {item["from"] for item in renamed}
    remaining_removed = [path for path in removed_paths if path not in renamed_from]
    result.update(
        {
            "added": _cap_path_list(remaining_added, round_id, "新增", limitations),
            "modified": _cap_path_list(modified_paths, round_id, "修改", limitations),
            "removed": _cap_path_list(remaining_removed, round_id, "删除", limitations),
            "renamed": renamed[:MAX_FILES_PER_LIST],
            "source": "view_comparison",
        }
    )
    return result


def _touched_paths(file_lists: Mapping[str, Any]) -> set[str]:
    touched: set[str] = set()
    for key in ("added", "modified", "removed"):
        for path in file_lists.get(key) or []:
            if isinstance(path, str):
                touched.add(path)
    for item in file_lists.get("renamed") or []:
        if isinstance(item, Mapping):
            for key in ("from", "to"):
                value = item.get(key)
                if isinstance(value, str):
                    touched.add(value)
    return touched


def _code_stats_for_round(
    *,
    round_id: str,
    observation: Mapping[str, Any] | None,
    obs_usable: bool,
    touched: set[str],
    file_lists: Mapping[str, Any],
    current_view: Mapping[str, Any] | None,
    previous_view: Mapping[str, Any] | None,
    is_first: bool,
    limitations: list[str],
) -> dict[str, Any]:
    if obs_usable and isinstance(observation, Mapping):
        code = observation.get("code")
        if isinstance(code, Mapping):
            files_count = code.get("changed_files")
            added = code.get("added_lines")
            removed = code.get("removed_lines")
            return {
                "files": files_count if isinstance(files_count, int) else None,
                "added": added if isinstance(added, int) else None,
                "removed": removed if isinstance(removed, int) else None,
                "source": "observations",
                "scope": "code_and_config",
            }
    if current_view is None:
        return {
            "files": len([path for path in touched if _is_code_path(path)]),
            "added": None,
            "removed": None,
            "source": "unavailable",
            "scope": "unknown",
        }
    if previous_view is None and not is_first:
        return {
            "files": len([path for path in touched if _is_code_path(path)]),
            "added": None,
            "removed": None,
            "source": "unavailable",
            "scope": "unknown",
        }
    added_lines = 0
    removed_lines = 0
    counted = 0
    code_path_set = {path for path in touched if _is_code_path(path)}
    if previous_view is not None:
        code_path_set |= {
            path
            for path in current_view["files"]
            if _is_code_path(path) and path not in previous_view["files"]
        }
    code_paths = sorted(code_path_set)
    for path in code_paths:
        current_text = _read_view_text(current_view, path, round_id, limitations)
        old_text = (
            _read_view_text(previous_view, path, round_id, limitations)
            if previous_view is not None
            else None
        )
        if current_text is not None and old_text is not None:
            matcher = difflib.SequenceMatcher(
                None, old_text.splitlines(), current_text.splitlines(), autojunk=False
            )
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                if tag == "insert":
                    added_lines += j2 - j1
                elif tag == "delete":
                    removed_lines += i2 - i1
                elif tag == "replace":
                    added_lines += j2 - j1
                    removed_lines += i2 - i1
            counted += 1
        elif current_text is not None:
            added_lines += len(current_text.splitlines())
            counted += 1
        elif old_text is not None:
            removed_lines += len(old_text.splitlines())
            counted += 1
    return {
        "files": len(code_paths),
        "added": added_lines,
        "removed": removed_lines,
        "source": "computed_from_views",
        "scope": "code",
        "files_compared": counted,
    }


def _execution_evidence(
    *,
    round_id: str,
    current_view: Mapping[str, Any] | None,
    changed_paths: set[str],
    is_first: bool,
) -> dict[str, Any]:
    note_absent = (
        "未在可用历史视图中发现本轮新增或修改的日志/运行输出文件；未发现日志不能证明代码没有运行。"
        " No changed execution-like artifacts were found in the available round views; "
        "absence is not proof that nothing was executed."
    )
    if current_view is None:
        return {
            "found": False,
            "paths": [],
            "note": (
                "本轮历史视图不可用，无法检查日志或运行输出文件；不能用当前文件或审计记录代替。"
                " Historical view unavailable; execution artifacts could not be checked."
            ),
        }
    candidates: list[str] = []
    for path, item in current_view["files"].items():
        if _is_execution_artifact(path):
            if is_first or path in changed_paths:
                candidates.append(path)
    candidates.sort()
    if candidates:
        paths = candidates[:5]
        return {
            "found": True,
            "paths": paths,
            "note": (
                "发现运行类文件改动："
                + "、".join(paths)
                + "。这提示存在运行记录，但不能证明结果表由当前代码生成。"
                " Execution-like artifacts changed; they suggest a run was recorded "
                "but do not establish that the results were generated by this code."
            ),
        }
    return {"found": False, "paths": [], "note": note_absent}


# ---------------------------------------------------------------------------
# Verification summaries


_VALID_SCOPES = (
    "historical_round",
    "historical_unavailable",
    "current_snapshot_fallback",
)


def _verification_summary(
    verification: Any,
    *,
    round_ids: Sequence[str],
    metadata_scopes: Mapping[str, str],
    limitations: list[str],
) -> dict[str, Any]:
    assertions: list[dict[str, str]] = []
    ver_scopes: dict[str, str] = {}
    evidence_report_present = False
    values_report_present = False
    errors: dict[str, list[str]] = {"evidence": [], "values": []}
    provided = verification is not None
    scope_source = ""

    def note_scope(rid: str, scope: Any) -> None:
        if isinstance(rid, str) and rid in round_ids:
            if isinstance(scope, str) and scope in _VALID_SCOPES:
                ver_scopes.setdefault(rid, scope)

    def note_error(layer: str, value: Any) -> None:
        if isinstance(value, list):
            bucket = errors[layer]
            for item in value:
                if isinstance(item, str) and item.strip():
                    bucket.append(_short_text(item, 300))
                if len(bucket) >= 10:
                    break

    if verification is not None and not isinstance(verification, Mapping):
        _add_limitation(
            limitations,
            "提供的 verification 不是对象，未读取核验结果（malformed verification）。",
        )
        verification = None

    if isinstance(verification, Mapping):
        evidence_report = verification.get("evidence")
        if not isinstance(evidence_report, Mapping) and "locators" in verification:
            evidence_report = verification
            scope_source = "verification-root"
        if isinstance(evidence_report, Mapping) and evidence_report:
            evidence_report_present = True
            raw_round_scopes = evidence_report.get("round_scopes")
            if isinstance(raw_round_scopes, Mapping):
                for rid, scope in raw_round_scopes.items():
                    note_scope(str(rid), scope)
                scope_source = scope_source or "evidence.round_scopes"
            raw_round_evidence = evidence_report.get("round_evidence")
            if isinstance(raw_round_evidence, Mapping):
                raw_rounds = raw_round_evidence.get("rounds")
                if isinstance(raw_rounds, Mapping):
                    for rid, entry in raw_rounds.items():
                        if isinstance(entry, Mapping):
                            note_scope(str(rid), entry.get("scope"))
                    scope_source = scope_source or "evidence.round_evidence"
            locators = evidence_report.get("locators")
            if not isinstance(locators, list):
                locators = evidence_report.get("assertions") if isinstance(evidence_report.get("assertions"), list) else []
            for item in locators:
                if not isinstance(item, Mapping):
                    continue
                rid = item.get("round_id")
                if not isinstance(rid, str):
                    continue
                scope = item.get("evidence_scope")
                note_scope(rid, scope)
                assertions.append(
                    {
                        "round_id": rid,
                        "layer": "evidence",
                        "status": str(item.get("status") or "").lower(),
                        "scope": scope if isinstance(scope, str) else "",
                    }
                )
            note_error("evidence", verification.get("evidence_errors"))
            if evidence_report is not verification:
                note_error("evidence", evidence_report.get("evidence_errors"))
        else:
            note_error("evidence", verification.get("evidence_errors"))

        values_report = verification.get("values")
        if not isinstance(values_report, Mapping) and "checks" in verification:
            values_report = verification
        if isinstance(values_report, Mapping) and values_report:
            values_report_present = True
            raw_round_evidence = values_report.get("round_evidence")
            if isinstance(raw_round_evidence, Mapping):
                raw_rounds = raw_round_evidence.get("rounds")
                if isinstance(raw_rounds, Mapping):
                    for rid, entry in raw_rounds.items():
                        if isinstance(entry, Mapping):
                            note_scope(str(rid), entry.get("scope"))
                    scope_source = scope_source or "values.round_evidence"
            raw_round_scopes = values_report.get("round_scopes")
            if isinstance(raw_round_scopes, Mapping):
                for rid, scope in raw_round_scopes.items():
                    note_scope(str(rid), scope)
            checks = values_report.get("checks")
            if isinstance(checks, list):
                for check in checks:
                    if not isinstance(check, Mapping):
                        continue
                    rid = check.get("round_id")
                    if not isinstance(rid, str):
                        continue
                    scope = check.get("evidence_scope")
                    note_scope(rid, scope)
                    check_assertions = check.get("assertions")
                    if isinstance(check_assertions, list) and check_assertions:
                        for assertion in check_assertions:
                            if not isinstance(assertion, Mapping):
                                continue
                            assertion_scope = assertion.get("evidence_scope")
                            note_scope(rid, assertion_scope)
                            assertions.append(
                                {
                                    "round_id": rid,
                                    "layer": "values",
                                    "status": str(assertion.get("status") or "").lower(),
                                    "scope": (
                                        assertion_scope
                                        if isinstance(assertion_scope, str)
                                        else scope
                                        if isinstance(scope, str)
                                        else ""
                                    ),
                                }
                            )
                    else:
                        assertions.append(
                            {
                                "round_id": rid,
                                "layer": "values",
                                "status": str(check.get("status") or "").lower(),
                                "scope": scope if isinstance(scope, str) else "",
                            }
                        )
            raw_assertions = values_report.get("assertions")
            if isinstance(raw_assertions, list):
                for assertion in raw_assertions:
                    if not isinstance(assertion, Mapping):
                        continue
                    rid = assertion.get("round_id")
                    if not isinstance(rid, str):
                        continue
                    scope = assertion.get("evidence_scope")
                    note_scope(rid, scope)
                    assertions.append(
                        {
                            "round_id": rid,
                            "layer": "values",
                            "status": str(assertion.get("status") or "").lower(),
                            "scope": scope if isinstance(scope, str) else "",
                        }
                    )
            note_error("values", verification.get("value_errors"))
            if values_report is not verification:
                note_error("values", values_report.get("value_errors"))
        else:
            note_error("values", verification.get("value_errors"))

        if (
            provided
            and not evidence_report_present
            and not values_report_present
            and not assertions
        ):
            _add_limitation(
                limitations,
                "verification 中没有可识别的 evidence/values 报告结构，未统计核验结果"
                "（unrecognized verification shape）。",
            )

    # Determine each round's scope: metadata first, then verification.
    per_round: dict[str, dict[str, Any]] = {}
    derived_scopes: dict[str, str] = {}
    assertion_round_ids = {item["round_id"] for item in assertions}
    unscoped_assertion_rounds: list[str] = []
    for rid in round_ids:
        scope = metadata_scopes.get(rid)
        if scope not in _VALID_SCOPES:
            scope = ver_scopes.get(rid)
        if scope not in _VALID_SCOPES:
            if rid in assertion_round_ids:
                scope = "current_snapshot_fallback"
                unscoped_assertion_rounds.append(rid)
            else:
                scope = "unavailable"
        derived_scopes[rid] = scope
    if unscoped_assertion_rounds:
        _add_limitation(
            limitations,
            "以下轮次的核验结果未标明历史证据范围，按当前快照范围统计"
            "（scope unknown; treated as current-only）："
            + "、".join(unscoped_assertion_rounds)
            + "。",
        )
    evidence_scopes: dict[str, str] = {}
    for rid in round_ids:
        meta_scope = metadata_scopes.get(rid)
        ver_scope = ver_scopes.get(rid)
        effective = ver_scope if ver_scope in _VALID_SCOPES else derived_scopes[rid]
        if effective not in _VALID_SCOPES:
            effective = "unavailable"
        if (
            meta_scope in _VALID_SCOPES
            and ver_scope in _VALID_SCOPES
            and meta_scope != ver_scope
        ):
            _add_limitation(
                limitations,
                f"第 {rid} 轮：核验使用的证据范围（{ver_scope}）与轮次证据元数据"
                f"（{meta_scope}）不一致，按核验报告的范围统计并保留元数据范围"
                "（verification/metadata scope mismatch）。",
            )
        evidence_scopes[rid] = effective
        per_round[rid] = {
            "verified": 0,
            "failed": 0,
            "unsupported": 0,
            "ambiguous": 0,
            "evidence_refs": 0,
            "value_assertions": 0,
            "current_only": 0,
        }

    known_rounds = set(round_ids)
    unknown_rounds: set[str] = set()
    for assertion in assertions:
        rid = assertion["round_id"]
        if rid not in known_rounds:
            unknown_rounds.add(rid)
            continue
        bucket = per_round[rid]
        scope = evidence_scopes.get(rid, "unavailable")
        if assertion["layer"] == "evidence":
            bucket["evidence_refs"] += 1
        else:
            bucket["value_assertions"] += 1
        status = assertion["status"]
        if status == "ambiguous":
            bucket["ambiguous"] += 1
        if scope == "current_snapshot_fallback":
            bucket["current_only"] += 1
        if scope == "historical_unavailable":
            bucket["unsupported"] += 1
        elif scope in ("unavailable",):
            bucket["unsupported"] += 1
        elif status == "verified":
            bucket["verified"] += 1
        elif status == "failed":
            bucket["failed"] += 1
        else:
            bucket["unsupported"] += 1
    if unknown_rounds:
        _add_limitation(
            limitations,
            "核验结果包含不在当前审计轮次中的 round_id："
            + "、".join(sorted(unknown_rounds)[:8])
            + "；这些记录未计入汇总（unknown round ids）。",
        )

    for rid, bucket in per_round.items():
        bucket["scope"] = evidence_scopes.get(rid, "unavailable")

    historical_ids = [rid for rid in round_ids if derived_scopes.get(rid) == "historical_round"]
    unavailable_ids = [
        rid
        for rid in round_ids
        if derived_scopes.get(rid) in ("historical_unavailable", "unavailable")
    ]
    fallback_ids = [
        rid
        for rid in round_ids
        if derived_scopes.get(rid) == "current_snapshot_fallback"
    ]
    totals = {
        "verified_assertions": sum(bucket["verified"] for bucket in per_round.values()),
        "failed_assertions": sum(bucket["failed"] for bucket in per_round.values()),
        "unsupported_assertions": sum(
            bucket["unsupported"] for bucket in per_round.values()
        ),
    }
    error_notes = errors["evidence"] + errors["values"]
    for layer, items in errors.items():
        if items:
            _add_limitation(
                limitations,
                f"核验报告记录了 {len(items)} 条 {layer} 错误：{items[0]}"
                + ("；其余见 evidence_summary。" if len(items) > 1 else ""),
            )
    return {
        "rounds": per_round,
        "historical_round_ids": historical_ids,
        "unavailable_round_ids": unavailable_ids,
        "current_fallback_round_ids": fallback_ids,
        "verified_assertions": totals["verified_assertions"],
        "failed_assertions": totals["failed_assertions"],
        "unsupported_assertions": totals["unsupported_assertions"],
        "evidence_locator_assertions": sum(
            bucket["evidence_refs"] for bucket in per_round.values()
        ),
        "value_assertions": sum(
            bucket["value_assertions"] for bucket in per_round.values()
        ),
        "ambiguous_assertions": sum(
            bucket["ambiguous"] for bucket in per_round.values()
        ),
        "current_only_assertions": sum(
            bucket["current_only"] for bucket in per_round.values()
        ),
        "verification_provided": provided,
        "evidence_report_present": evidence_report_present,
        "values_report_present": values_report_present,
        "scope_source": scope_source,
        "evidence_errors": errors["evidence"],
        "value_errors": errors["values"],
    }


# ---------------------------------------------------------------------------
# Audit claim changes


def _claim_statement_map(audit: Any) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(audit, Mapping):
        return result
    claims = audit.get("claims")
    if not isinstance(claims, list):
        return result
    for claim in claims:
        if not isinstance(claim, Mapping):
            continue
        claim_id = claim.get("id")
        if not isinstance(claim_id, str) or not claim_id:
            continue
        statement = claim.get("statement")
        result[claim_id] = {
            "statement": statement if isinstance(statement, str) else "",
            "thread_id": claim.get("thread_id") if isinstance(claim.get("thread_id"), str) else "",
        }
    return result


def _claim_changes_for_round(
    round_item: Mapping[str, Any],
    statements: Mapping[str, Mapping[str, Any]],
    round_id: str,
    limitations: list[str],
) -> tuple[list[dict[str, Any]], bool]:
    raw_changes = round_item.get("claim_changes")
    if not isinstance(raw_changes, list):
        return [], False
    changes: list[dict[str, Any]] = []
    mention_conclusion = False
    for raw in raw_changes:
        if not isinstance(raw, Mapping):
            continue
        if len(changes) >= MAX_CLAIM_CHANGES_PER_ROUND:
            _add_limitation(
                limitations,
                f"第 {round_id} 轮：claim_changes 超过 {MAX_CLAIM_CHANGES_PER_ROUND} 条，"
                "其余未进入研究历程摘要（claim change cap）。",
            )
            break
        claim_id = raw.get("claim_id")
        claim_id = str(claim_id) if claim_id is not None else ""
        before = _json_safe(raw.get("before")) if isinstance(raw.get("before"), Mapping) else {}
        after = _json_safe(raw.get("after")) if isinstance(raw.get("after"), Mapping) else {}
        note = raw.get("note") if isinstance(raw.get("note"), str) else ""
        change = raw.get("change") if isinstance(raw.get("change"), str) else ""
        statement_info = statements.get(claim_id) or {}
        statement = statement_info.get("statement") if isinstance(statement_info, Mapping) else ""
        statement = statement if isinstance(statement, str) else ""
        haystack = " ".join(
            [
                note,
                change,
                str(before.get("scope") or ""),
                str(after.get("scope") or ""),
            ]
        )
        if _AUDIT_CONCLUSION_RE.search(haystack):
            mention_conclusion = True
        changes.append(
            {
                "claim_id": claim_id,
                "change": change,
                "before": before,
                "after": after,
                "note": note,
                "statement": statement,
            }
        )
    return changes, mention_conclusion


# ---------------------------------------------------------------------------
# Event selection and narrative


def _change_text(change: Mapping[str, Any]) -> str:
    return (
        f"{change.get('row_key', '')} 的 {change.get('field', '')} "
        f"{change.get('before_text') or _number_text(change.get('before'))} → "
        f"{change.get('after_text') or _number_text(change.get('after'))}"
    )


def _method_transition_text(method_changes: Sequence[Mapping[str, Any]]) -> str:
    parts: list[str] = []
    for change in method_changes[:2]:
        before = change.get("before")
        after = change.get("after")
        if before and after:
            parts.append(f"{before} → {after}")
        elif after:
            parts.append(f"新增 {after}")
        elif before:
            parts.append(f"不再识别到 {before}")
    if len(method_changes) > 2:
        parts.append(f"等 {len(method_changes)} 项")
    return "、".join(parts) or "未识别到方法变化"


def _numeric_headline_change(changes: Sequence[Mapping[str, Any]]) -> str:
    if not changes:
        return ""
    first = changes[0]
    return (
        f"{first.get('row_key', '')} 的 {first.get('field', '')} "
        f"{first.get('before_text') or _number_text(first.get('before'))} → "
        f"{first.get('after_text') or _number_text(first.get('after'))}"
    )


def _is_sample_change(change: Mapping[str, Any]) -> bool:
    field = str(change.get("field") or "")
    row_key = str(change.get("row_key") or "")
    if _SAMPLE_FIELD_RE.search(field):
        return True
    if field.lower() in _SAMPLE_FIELDS:
        return True
    if _row_key_is_labeled(change) and _SAMPLE_ROW_RE.search(row_key):
        return True
    return False


def _row_key_is_labeled(change: Mapping[str, Any]) -> bool:
    """Whether a row-key value names a statistic/term rather than an ID.

    In long-format ``statistic,value`` tables ``statistic=n_obs`` identifies a
    sample-size *row*.  In a wide table keyed by design columns, the same text
    can be part of a composite key and does not turn a result-field change into
    a sample change.
    """

    key_columns = change.get("key_columns")
    if not isinstance(key_columns, (list, tuple)) or not key_columns:
        return True
    return any(
        str(column).strip().lower() in _LABEL_KEY_COLUMNS
        for column in key_columns
    )


def _is_replication_change(change: Mapping[str, Any]) -> bool:
    """Whether a numeric table change is a simulation/replication count."""
    field = str(change.get("field") or "")
    row_key = str(change.get("row_key") or "")
    if field.lower() in _REPLICATION_FIELDS:
        return True
    if _REPLICATION_FIELD_RE.search(field):
        return True
    if _row_key_is_labeled(change) and _REPLICATION_ROW_RE.search(row_key):
        return True
    return False


def _sort_table_changes(changes: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        changes,
        key=lambda item: (
            -_path_priority(str(item.get("path") or "")),
            str(item.get("path") or ""),
            int(str(item.get("locator") or "row=0").split("=")[-1] or 0)
            if str(item.get("locator") or "").startswith("row=")
            and str(item.get("locator") or "").split("=")[-1].isdigit()
            else 0,
            -_field_priority(str(item.get("field") or "")),
            str(item.get("field") or ""),
        ),
    )


def _initial_sort_key(item: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        -_path_priority(str(item.get("path") or "")),
        str(item.get("path") or ""),
        int(str(item.get("locator") or "row=0").split("=")[-1] or 0)
        if str(item.get("locator") or "").startswith("row=")
        and str(item.get("locator") or "").split("=")[-1].isdigit()
        else 0,
        -_field_priority(str(item.get("field") or "")),
        str(item.get("field") or ""),
    )


def _finalize_narrative(sentences: Sequence[str], fallback: str = "") -> list[str]:
    cleaned = [sentence.strip() for sentence in sentences if isinstance(sentence, str) and sentence.strip()]
    if not cleaned:
        cleaned = [fallback or "本轮没有可提取的变化。"]
        cleaned.append("以上仅基于可用历史视图与审计元数据。")
    if len(cleaned) == 1:
        cleaned.append("以上判断由确定性规则从可用文件与审计元数据中提取。")
    return cleaned[:4]


def _new_tables_summary_text(new_tables: Sequence[Mapping[str, Any]]) -> str:
    parts: list[str] = []
    for table in new_tables[:2]:
        values = table.get("initial_values") or []
        path = str(table.get("path") or "")
        if values and isinstance(values[0], Mapping):
            first = values[0]
            parts.append(
                f"{path}（{first.get('row_key')} 的 {first.get('field')} = "
                f"{first.get('value_text') or _number_text(first.get('value'))}）"
            )
        else:
            parts.append(f"{path}（未提取到数值）")
    if len(new_tables) > 2:
        parts.append(f"等 {len(new_tables)} 个新增结果表")
    return "、".join(parts)


def _uncertainty_brief(
    *,
    round_id: str,
    is_first: bool,
    view_available: bool,
    comparison: str,
    previous_round_id: str | None,
    execution: Mapping[str, Any],
    method_changes: Sequence[Mapping[str, Any]],
    specification_changed: bool,
    new_tables: Sequence[Mapping[str, Any]],
    table_changes: Sequence[Mapping[str, Any]],
    event_type: str,
    audit_conclusion_used: bool,
    limitation_changed: bool,
    metadata_reason: str,
    verification_unavailable: bool,
    table_notes: Sequence[str],
) -> tuple[str, list[str]]:
    """Return a one-line round-specific caveat and short supporting details."""
    row_order = any(
        change.get("matching") == "row_order" for change in table_changes
    )
    if not view_available:
        summary = "历史视图不可用，未做前后比较；当前快照不能证明历史值。"
    elif comparison == "skipped_previous_unavailable":
        summary = (
            f"上一轮（第 {previous_round_id} 轮）视图不可用，本轮未做前后比较；"
            "当前视图只代表本轮状态。"
        )
    elif execution.get("found"):
        summary = "发现运行类文件改动；仍不能证明结果由当前代码生成。"
    elif method_changes or specification_changed:
        summary = (
            "尚无执行记录；方法/设定变化为模式识别候选，不能证明已执行。"
            if not new_tables
            else "尚无执行记录；设定变化为模式识别候选，新增表数值来自文件。"
        )
    elif new_tables:
        summary = "尚无执行记录；新增表数值来自文件，不能证明由本轮代码生成。"
    elif row_order:
        summary = "尚无执行记录；按行序匹配可能错配，结果变化不能证明由代码生成。"
    elif event_type == "replication_change":
        summary = "尚无执行记录；重复/模拟次数只是设置调整，结果字段未变。"
    elif event_type == "documentation_change" and limitation_changed:
        summary = (
            "尚无执行记录；检测到局限/解释说明类文字调整；"
            "结论是否变化无法仅凭章节归类确认（未识别不等于未发生）。"
        )
    elif event_type == "conclusion_change_candidate":
        summary = "尚无执行记录；检测到结论变化候选，需核对原文。"
    elif audit_conclusion_used:
        summary = "尚无执行记录；结论变化来自审计措辞（模型解读），未经文件核验。"
    elif event_type in ("conclusion_change", "question_or_hypothesis_change"):
        summary = "尚无执行记录；文字调整的语义与措辞未经核验。"
    elif event_type == "repeat":
        summary = "尚无执行记录；文件内容相同不代表没有开展其他工作。"
    elif is_first:
        summary = "尚无执行记录；初始数值来自文件，未验证计算过程。"
    else:
        summary = "尚无执行记录；代码/结果变化不能证明已运行。"

    details: list[str] = []

    def add(text: str) -> None:
        if text and text not in details and len(details) < 4:
            details.append(text)

    if not view_available:
        if metadata_reason:
            add(f"历史视图不可用：{metadata_reason}。")
        add("历史视图缺失时不能由当前快照推断该轮状态（current snapshot only）。")
    elif comparison == "skipped_previous_unavailable":
        add(
            f"上一轮（第 {previous_round_id} 轮）的历史视图不可用，"
            "已跳过方法、数值与笔记的前后比较。"
        )
    if row_order:
        add("部分数值变化按行序匹配（无唯一非数值键），若行序变化可能错配。")
    for note in table_notes:
        add(str(note))
    if audit_conclusion_used:
        add("结论变化依据审计主张的措辞记录（模型解读），文件文本未显示结论段新增文字。")
    if event_type == "repeat":
        add("视图哈希相同只说明所选历史文件内容没有变化，不代表没有进行其他工作。")
    if event_type == "unknown" and view_available and comparison == "compared":
        add("确定性规则未归类本轮改动，需人工阅读原文；未知不等于没有研究变化。")
    if verification_unavailable and view_available:
        add("该轮历史视图不可用，核验中的 current_* 结果只代表当前快照。")
    return summary, details


def _headline_and_narrative(
    *,
    round_id: str,
    is_first: bool,
    view_available: bool,
    comparison: str,
    previous_round_id: str | None,
    event_type: str,
    methods_before: Sequence[str],
    methods_after: Sequence[str],
    method_changes: Sequence[Mapping[str, Any]],
    table_changes: Sequence[Mapping[str, Any]],
    sample_changes: Sequence[Mapping[str, Any]],
    result_changes: Sequence[Mapping[str, Any]],
    initial_results: Sequence[Mapping[str, Any]],
    notes_changed: Sequence[Mapping[str, Any]],
    notes_before: int,
    files_added: Sequence[str],
    files_modified: Sequence[str],
    files_removed: Sequence[str],
    files_renamed: Sequence[Mapping[str, str]],
    code_changed: bool,
    code_stats: Mapping[str, Any],
    execution: Mapping[str, Any],
    claim_changes: Sequence[Mapping[str, Any]],
    tables_compared: int,
    table_notes: Sequence[str],
    text_state: Mapping[str, Any],
    audit_conclusion_mention: bool,
    audit_question_mention: bool,
    doc_files_touched: Sequence[str],
    table_files_touched: Sequence[str],
    view_identical: bool | None,
    view_files_count: int,
    event_basis: Sequence[str],
    specification_changes: Sequence[Mapping[str, Any]] = (),
    new_tables: Sequence[Mapping[str, Any]] = (),
    methods_changed: bool = False,
    specification_changed: bool = False,
    replication_table_changes: Sequence[Mapping[str, Any]] = (),
    replication_code_changes: Sequence[Mapping[str, Any]] = (),
    replication_changed: bool = False,
    limitation_changed: bool = False,
    conclusion_candidate: bool = False,
) -> tuple[str, list[str]]:
    sentences: list[str] = []
    method_text = _method_transition_text(method_changes)
    key_numeric = list(result_changes) + list(sample_changes)
    first_note = notes_changed[0]["excerpt"] if notes_changed else ""
    first_initial = initial_results[0] if initial_results else None
    initial_phrase = ""
    if first_initial is not None:
        cap_note = "（展示上限）" if len(initial_results) >= MAX_INITIAL_RESULTS else ""
        initial_phrase = (
            f"；初始结果表中提取到 {len(initial_results)} 个数值{cap_note}，例如 "
            f"{first_initial['row_key']} 的 {first_initial['field']} 为 "
            f"{first_initial.get('value_text') or _number_text(first_initial.get('value'))}。"
        )
    files_count = len(files_added) + len(files_modified) + len(files_removed) + len(files_renamed)

    if is_first:
        if view_available:
            headline = f"第 {round_id} 轮：基线轮次"
            if methods_after:
                headline += "，" + "、".join(methods_after[:2])
            if initial_results:
                headline += "，记录初始数值"
            sentences.append(
                f"第 {round_id} 轮是研究历程的起点：所选历史视图包含 {view_files_count} 个文件。"
            )
            if methods_after:
                sentences.append(
                    "代码中识别到 "
                    + "、".join(methods_after[:3])
                    + "（基于代码文本模式）"
                    + (
                        initial_phrase
                        if first_initial is not None
        else "；视图未提供可解析的 CSV/TSV/XLSX/XLSM/DTA 结果表。"
                    )
                )
            else:
                sentences.append(
                    "代码中未识别到预设统计方法"
                    + (
                        initial_phrase
                        if first_initial is not None
                        else "。"
                    )
                )
            if notes_changed:
                sentences.append(
                    f"初始笔记/论文中提取到 {len(notes_changed)} 行研究性文字，例如{_inline_quote(first_note, 80)}。"
                )
        else:
            headline = f"第 {round_id} 轮：基线轮次；历史视图不可用"
            sentences.append(
                f"第 {round_id} 轮是研究历程的起点，但该轮历史视图不可用，无法读取初始文件内容。"
            )
            sentences.append("因此不报告初始方法或数值，也不推断文件变化；仅保留审计元数据。")
        return headline, _finalize_narrative(sentences)

    if event_type == "method_change":
        if method_changes or methods_changed:
            headline = f"第 {round_id} 轮：方法 {method_text}"
            sentences.append(f"本轮代码文件中的方法信号发生变化：{method_text}。")
            if table_changes:
                sentences.append(
                    f"结果表同时有 {len(table_changes)} 处数值变化，例如 {_change_text(_sort_table_changes(table_changes)[0])}。"
                )
            elif new_tables:
                sentences.append(
                    "既有结果表没有数值变化；新增结果表 "
                    + _new_tables_summary_text(new_tables)
                    + "。"
                )
            elif tables_compared:
                sentences.append("在已比较的结果表中未检测到数值变化。")
            else:
                sentences.append("视图中没有可比较的既有 CSV/TSV/XLSX/XLSM/DTA 结果表。")
            if notes_changed:
                sentences.append(
                    f"笔记/论文新增 {len(notes_changed)} 行文字，例如{_inline_quote(first_note, 90)}。"
                )
            elif code_changed:
                sentences.append("代码文件有改动，但未解析到笔记/论文新增文字。")
        else:
            spec_text = _spec_summary(specification_changes)
            headline = f"第 {round_id} 轮：分析设定调整（{spec_text}）"
            sentences.append(f"本轮代码中的分析设定发生变化：{spec_text}。")
            if table_changes:
                sentences.append(
                    f"结果表同时有 {len(table_changes)} 处数值变化，例如 {_change_text(_sort_table_changes(table_changes)[0])}。"
                )
            elif new_tables:
                sentences.append(
                    "既有结果表没有数值变化；新增结果表 "
                    + _new_tables_summary_text(new_tables)
                    + "。"
                )
            elif tables_compared:
                sentences.append("在已比较的结果表中未检测到数值变化。")
            else:
                sentences.append("视图中没有可比较的既有 CSV/TSV/XLSX/XLSM/DTA 结果表。")
            if notes_changed:
                sentences.append(
                    f"笔记/论文新增 {len(notes_changed)} 行文字，例如{_inline_quote(first_note, 90)}。"
                )
            else:
                sentences.append(
                    "方法集合本身未变，变化来自回归/分析设定；是否为实质改进需人工判断。"
                )
    elif event_type == "result_change":
        ordered = _sort_table_changes(result_changes)
        if new_tables and result_changes:
            headline = (
                f"第 {round_id} 轮：结果变化（数值 {len(result_changes)} 项、"
                f"新增结果表 {len(new_tables)} 个）"
            )
        elif new_tables:
            first_table = new_tables[0]
            first_value = (first_table.get("initial_values") or [None])[0]
            headline = f"第 {round_id} 轮：新增结果表 {first_table.get('path')}"
            if isinstance(first_value, Mapping):
                headline += (
                    f"（{first_value.get('row_key')} 的 {first_value.get('field')} = "
                    f"{first_value.get('value_text') or _number_text(first_value.get('value'))}）"
                )
        else:
            headline = f"第 {round_id} 轮：结果数值变化 {len(result_changes)} 项"
            if ordered:
                headline += f"，{_numeric_headline_change(ordered[:1])}"
        if ordered:
            examples = "；".join(_change_text(item) for item in ordered[:2])
            sentences.append(
                f"结果表出现 {len(result_changes)} 处数值变化：{examples}"
                + (" 等。" if len(result_changes) > 2 else "。")
            )
        if new_tables:
            sentences.append(
                "新增结果表：" + _new_tables_summary_text(new_tables) + "。"
            )
        if code_changed:
            sentences.append("本轮代码文件有改动，但未识别到方法或设定变化。")
        else:
            sentences.append("本轮没有代码文件改动，方法集合保持不变。")
        if notes_changed:
            sentences.append(
                f"笔记/论文新增 {len(notes_changed)} 行文字，例如{_inline_quote(first_note, 90)}。"
            )
        elif not new_tables:
            sentences.append("未解析到笔记/论文新增文字。")
    elif event_type == "sample_change":
        ordered = _sort_table_changes(sample_changes)
        headline = f"第 {round_id} 轮：样本字段变化" + (
            f"，{_numeric_headline_change(ordered[:1])}" if ordered else ""
        )
        examples = "；".join(_change_text(item) for item in ordered[:2])
        sentences.append(
            f"结果表中与样本量有关的字段出现 {len(sample_changes)} 处变化：{examples}。"
        )
        method_note = "方法集合保持不变" if not method_changes else f"方法信号变化 {method_text}"
        sentences.append(
            ("本轮代码文件有改动，但" if code_changed else "本轮没有代码文件改动，")
            + method_note
            + "。"
        )
        if notes_changed:
            sentences.append(f"笔记/论文新增文字，例如{_inline_quote(first_note, 90)}。")
    elif event_type == "conclusion_change":
        headline = f"第 {round_id} 轮：结论文字调整"
        if notes_changed and text_state.get("conclusion_text"):
            sentences.append(
                f"论文/笔记的结论文字有调整，新增 {len(notes_changed)} 行，例如{_inline_quote(first_note, 100)}。"
            )
            if any(
                entry.get("category") == "explicit_retraction_or_revision"
                for entry in text_state.get("conclusion_candidates") or []
            ):
                sentences.append(
                    "文字中出现撤回、不再支持或修正此前结论等表述；此处按结论文字调整记录，语义仍建议核对原文。"
                )
        elif audit_conclusion_mention:
            sentences.append(
                "审计主张记录提到结论或措辞调整（模型解读），但本轮文件文本中未提取到结论段新增文字。"
            )
        else:
            sentences.append("本轮检测到结论相关文字或标题变化。")
        other_changes: list[str] = []
        if table_changes:
            other_changes.append(f"结果表有 {len(table_changes)} 处数值变化")
        if code_changed:
            other_changes.append("代码文件有改动")
        if other_changes:
            sentences.append("同时，" + "，".join(other_changes) + "。")
        else:
            sentences.append("所选历史视图中未检测到数值表或代码文件改动。")
        if claim_changes and not text_state.get("conclusion_text"):
            sentences.append(
                f"审计记录有 {len(claim_changes)} 条主张变化（模型解读），可对照下方演化表。"
            )
    elif event_type == "conclusion_change_candidate":
        headline = f"第 {round_id} 轮：结论变化候选（需核对原文）"
        sentences.append(
            "研究笔记/论文发生变化，涉及此前结论或证据充分性的表述。"
            "未能可靠确定结论变化类型，请查看原文对照。"
        )
        if notes_changed:
            sentences.append(
                f"新增文字例如{_inline_quote(first_note, 110)}。"
            )
        other_changes: list[str] = []
        if table_changes:
            other_changes.append(f"结果表有 {len(table_changes)} 处数值变化")
        if code_changed:
            other_changes.append("代码文件有改动")
        if other_changes:
            sentences.append("同时，" + "，".join(other_changes) + "。")
    elif event_type == "question_or_hypothesis_change":
        headline = f"第 {round_id} 轮：研究问题或假设表述调整"
        if notes_changed:
            sentences.append(
                f"研究问题/假设相关文字或标题有变化，新增 {len(notes_changed)} 行，例如{_inline_quote(first_note, 100)}。"
            )
        else:
            sentences.append("研究问题或假设相关的标题结构发生变化。")
        sentences.append(
            "所选历史视图中未检测到数值表或代码文件改动。"
            if not table_changes and not code_changed
            else "本轮同时还有数值表或代码改动，详见关键变化。"
        )
    elif event_type == "replication_change":
        rep_examples: list[str] = []
        for item in _sort_table_changes(replication_table_changes)[:2]:
            rep_examples.append(_change_text(item))
        if not rep_examples:
            for change in replication_code_changes[:2]:
                before_text = str(
                    change.get("before")
                    or change.get("similar_to_before")
                    or "（无）"
                )
                after_text = str(
                    change.get("after") or change.get("similar_to_after") or "（无）"
                )
                rep_examples.append(
                    f"{_short_text(before_text, 55)} → {_short_text(after_text, 55)}"
                )
        first_rep = rep_examples[0] if rep_examples else "重复次数调整"
        headline = f"第 {round_id} 轮：稳健性/重复设置调整，{first_rep}"
        if rep_examples:
            sentences.append(
                "本轮只调整了模拟/重复次数等稳健性设置：" + "；".join(rep_examples) + "。"
            )
        else:
            sentences.append("本轮只调整了模拟/重复次数等稳健性设置。")
        sentences.append(
            "系数、均值、标准差等结果字段没有数值变化；方法集合保持不变。"
        )
        if code_changed:
            sentences.append("代码中的循环/重复次数设置同步调整。")
        if notes_changed:
            sentences.append(
                f"笔记/论文新增文字，例如{_inline_quote(first_note, 90)}。"
            )
    elif event_type == "code_change":
        headline = f"第 {round_id} 轮：代码改动，方法集合未变"
        stats = code_stats
        line_note = ""
        if isinstance(stats.get("added"), int) or isinstance(stats.get("removed"), int):
            line_note = (
                f"（观测层代码/配置行数：+{stats.get('added') if isinstance(stats.get('added'), int) else '?'}"
                f" / −{stats.get('removed') if isinstance(stats.get('removed'), int) else '?'}）"
            )
        sentences.append(
            f"本轮修改了 {len([path for path in list(files_added) + list(files_modified) + list(files_removed) if _is_code_path(path)])} 个代码文件{line_note}，但未识别到方法集合变化。"
        )
        if table_changes:
            sentences.append(f"结果表有 {len(table_changes)} 处数值变化。")
        else:
            sentences.append("在已比较的结果表中未检测到数值变化。")
        if notes_changed:
            sentences.append(f"笔记/论文新增文字，例如{_inline_quote(first_note, 90)}。")
        else:
            sentences.append("未解析到笔记/论文新增文字。")
    elif event_type == "documentation_change":
        headline = (
            f"第 {round_id} 轮：仅文档/笔记改动（局限/解释说明）"
            if limitation_changed
            else f"第 {round_id} 轮：仅文档/笔记改动"
        )
        if notes_changed:
            sentences.append(
                f"本轮只有文档/笔记内容变化，新增 {len(notes_changed)} 行，例如{_inline_quote(first_note, 100)}。"
            )
        else:
            sentences.append(
                f"本轮只有文档类文件改动（{len(doc_files_touched)} 个），未解析到可引用的新增正文行。"
            )
        if limitation_changed:
            sentences.append(
                "改动位于局限、缺失数据或解释说明类章节/文字；"
                "系统未将其判定为明确的结论改写，但这不等于“结论未变”，请对照原文。"
            )
        else:
            sentences.append(
                "所选历史视图中未检测到代码或结果表改动；"
                "这不等于没有进行方法或结果工作。"
            )
    elif event_type == "repeat":
        headline = f"第 {round_id} 轮：所选历史文件与上一轮相同"
        sentences.append(
            "与上一轮相比，所选历史视图中的文件内容完全相同；"
            "在所选文件范围内可以确认未发生变化。"
        )
        sentences.append("这只说明所选文件内容没有变化，不表示没有进行其他工作。")
        if code_changed:
            sentences.append("观测记录显示有代码文件触碰，但视图内容未变。")
    elif event_type == "mixed":
        components: list[str] = []
        if methods_changed or method_changes:
            components.append(f"方法 {method_text}")
        elif specification_changes:
            components.append("分析设定调整")
        if result_changes:
            components.append(f"结果数值变化 {len(result_changes)} 项")
        if new_tables:
            components.append(f"新增结果表 {len(new_tables)} 个")
        if sample_changes:
            components.append(f"样本字段变化 {len(sample_changes)} 项")
        if text_state.get("question_changed"):
            components.append("研究问题或假设表述调整")
        if text_state.get("conclusion_changed"):
            components.append("结论文字调整")
        elif text_state.get("conclusion_candidate"):
            components.append("结论变化候选（需核对）")
        headline = f"第 {round_id} 轮：多项变化（{'；'.join(components[:3])}）"
        sentences.append("本轮同时出现多项实质变化：" + "；".join(components) + "。")
        details: list[str] = []
        if methods_changed or method_changes:
            details.append(f"代码方法信号：{method_text}。")
        elif specification_changes:
            details.append(
                "代码设定变化：" + _spec_summary(specification_changes) + "。"
            )
        ordered = _sort_table_changes(key_numeric)
        if ordered:
            details.append(
                f"结果数值变化包括 {_change_text(ordered[0])}"
                + (f"、{_change_text(ordered[1])}" if len(ordered) > 1 else "")
                + "。"
            )
        if new_tables:
            details.append(
                "新增结果表：" + _new_tables_summary_text(new_tables) + "。"
            )
        if notes_changed:
            details.append(
                f"论文/笔记新增文字，例如{_inline_quote(first_note, 90)}。"
            )
        elif code_changed and not details:
            details.append("代码文件同时有改动。")
        for detail in details:
            if len(sentences) >= 4:
                break
            sentences.append(detail)
    else:  # unknown
        if not view_available:
            headline = f"第 {round_id} 轮：历史视图不可用，无法判断变化"
            sentences.append(
                f"第 {round_id} 轮的历史视图不可用，无法比较方法、结果表和笔记。"
            )
            if files_count:
                sentences.append(
                    f"观测记录显示本轮触碰了 {files_count} 个文件，但未读取文件内容，因此不推断具体变化。"
                )
            else:
                sentences.append("没有可用的文件级比较，事件类型记为未知。")
        elif comparison == "skipped_previous_unavailable":
            headline = f"第 {round_id} 轮：上一轮历史视图不可用，未做前后比较"
            sentences.append(
                f"上一轮（第 {previous_round_id} 轮）的历史视图不可用，本轮未做方法、数值或笔记的前后比较。"
            )
            if methods_after:
                sentences.append(
                    "当前视图中识别到方法 "
                    + "、".join(methods_after[:3])
                    + "，但这只是本轮可见状态，不能说明相对上一轮是否变化。"
                )
            else:
                sentences.append("当前视图中未识别到预设方法；事件类型记为未知。")
        elif table_notes and not table_changes and not notes_changed and not code_changed:
            headline = f"第 {round_id} 轮：文件有改动，但未归类为方法/数值/笔记变化"
            sentences.append(
                "本轮结果表存在非数值或结构性改动，但未发现可报告的数值变化。"
            )
            sentences.append("事件类型记为未知；具体原因见不确定性列表。")
        elif view_identical is True:
            headline = f"第 {round_id} 轮：文件改动无法与视图变化对应"
            sentences.append("所选历史视图内容与上一轮相同，但观测记录显示还有未进入视图的改动或元数据变化。")
            sentences.append("无法判断这些改动是否构成实质研究变化，事件类型记为未知。")
        else:
            headline = f"第 {round_id} 轮：文件有改动，但未归类为方法/数值/笔记变化"
            sentences.append(
                "本轮检测到文件改动，但未识别到方法变化、数值表变化或笔记/论文新增文字。"
            )
            sentences.append("事件类型记为未知；这不等于没有发生研究变化。")
        if claim_changes and not view_available:
            sentences.append(
                f"审计记录有 {len(claim_changes)} 条主张变化（模型解读），但不作为文件事件的依据。"
            )
    return headline, _finalize_narrative(sentences)


# ---------------------------------------------------------------------------
# Earlier-round research-iteration depth


def _extract_round_result_state(
    view: Mapping[str, Any],
    round_id: str,
    limitations: list[str],
) -> dict[str, Any]:
    """Read all parsed table numeric cells from one historical view.

    The state mirrors :func:`_extract_initial_results` (same table-file and
    value caps, same per-round key selection) so that the first round's state
    agrees with the baseline values used by ``rollback_candidate``.
    """
    values: dict[tuple[str, str, str], dict[str, Any]] = {}
    paths = _table_files(view)
    if len(paths) > MAX_TABLE_FILES_PER_ROUND:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：结果状态表超过 {MAX_TABLE_FILES_PER_ROUND} 个，"
            "仅读取按结果相关度排序的前若干个（result state table cap）。",
        )
        paths = paths[:MAX_TABLE_FILES_PER_ROUND]
    truncated = False
    tables_read = 0
    for path in paths:
        table, error = _parse_round_table(view, path, round_id, limitations)
        if table is None:
            _add_limitation(
                limitations,
                f"第 {round_id} 轮：{path} 未解析（{error}），未记录结果状态"
                "（result state parse）。",
            )
            continue
        tables_read += 1
        header = table["header"]
        rows = table["rows"]
        key_columns = _pick_key_single(header, rows)
        for cells, line_no in rows:
            row_key = (
                _format_row_key(
                    header, key_columns, _row_key_values(cells, key_columns)
                )
                if key_columns
                else f"row={line_no}"
            )
            for index, cell in enumerate(cells):
                number = _parse_number(cell)
                if number is None:
                    continue
                field = _field_name(header, index)
                values[(path, row_key, field)] = {
                    "path": path,
                    "row_key": row_key,
                    "field": field,
                    "value": number,
                    "value_text": cell.strip(),
                    "locator": f"row={line_no}",
                    "matching": "key" if key_columns else "row_order",
                    "key_columns": (
                        [_field_name(header, i) for i in key_columns]
                        if key_columns
                        else []
                    ),
                }
                if len(values) >= MAX_INTERNAL_INITIAL_VALUES:
                    truncated = True
                    break
            if truncated:
                break
        if truncated:
            break
    if truncated:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：结果状态数值超过内部上限 "
            f"{MAX_INTERNAL_INITIAL_VALUES} 项，其余未进入跨轮状态"
            "（result state cap）。",
        )
    keyed = sum(1 for item in values.values() if item.get("matching") == "key")
    return {
        "available": True,
        "values": values,
        "value_count": len(values),
        "keyed_value_count": keyed,
        "row_order_value_count": len(values) - keyed,
        "tables_read": tables_read,
        "truncated": truncated,
    }


def _empty_result_state() -> dict[str, Any]:
    return {
        "available": False,
        "values": {},
        "value_count": 0,
        "keyed_value_count": 0,
        "row_order_value_count": 0,
        "tables_read": 0,
        "truncated": False,
    }


def _public_result_state(state: Mapping[str, Any] | None) -> dict[str, Any]:
    data = state if isinstance(state, Mapping) else {}
    return {
        "available": bool(data.get("available")),
        "value_count": int(data.get("value_count") or 0),
        "keyed_value_count": int(data.get("keyed_value_count") or 0),
        "row_order_value_count": int(data.get("row_order_value_count") or 0),
        "tables_read": int(data.get("tables_read") or 0),
        "truncated": bool(data.get("truncated")),
    }


def _extract_question_state(
    view: Mapping[str, Any],
    round_id: str,
    limitations: list[str],
) -> dict[str, Any]:
    """Extract question/hypothesis headings and prose lines from note files.

    The content tuple (path, kind, normalised text) is used for stability
    comparison; line numbers are deliberately excluded so ordinary insertions
    before the text do not look like a question rewrite.
    """
    entries: list[dict[str, Any]] = []
    truncated = False
    note_files = sorted(
        (item for item in view["files"].values() if _is_note_path(item["path"])),
        key=lambda entry: entry["path"],
    )
    if len(note_files) > MAX_TEXT_FILES:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：问题/假设文字所在笔记超过 {MAX_TEXT_FILES} 个，"
            "仅读取按路径排序的前若干个（question state file cap）。",
        )
        note_files = note_files[:MAX_TEXT_FILES]
    for item in note_files:
        path = item["path"]
        ext = item["ext"]
        text = _read_view_text(view, path, round_id, limitations)
        if text is None:
            continue
        text = _trim_text_lines(text, round_id, path, limitations)
        scan = _analyze_text_doc(text, path, ext)
        for line_no, heading in sorted(scan["headings"].items()):
            if heading.get("kind") != "question":
                continue
            title = _norm_ws(heading.get("title"))
            if not title:
                continue
            entries.append(
                {
                    "kind": "heading",
                    "path": path,
                    "line": int(line_no),
                    "text": title,
                    "excerpt": _short_text(title, 120),
                    "section": title,
                }
            )
            if len(entries) >= MAX_QUESTION_STATE_ITEMS:
                truncated = True
                break
        if truncated:
            break
        for line_no, raw in enumerate(scan["lines"], start=1):
            if line_no in scan["headings"]:
                continue
            if _is_noise_line(raw, ext):
                continue
            excerpt = _clean_excerpt(raw, ext)
            if len(excerpt) < 12:
                continue
            kinds = scan["section_kinds"][line_no]
            if "question" not in kinds and not _QUESTION_PROSE_RE.search(excerpt):
                continue
            entries.append(
                {
                    "kind": "prose",
                    "path": path,
                    "line": line_no,
                    "text": excerpt,
                    "excerpt": excerpt,
                    "section": scan["sections"][line_no],
                }
            )
            if len(entries) >= MAX_QUESTION_STATE_ITEMS:
                truncated = True
                break
        if truncated:
            break
    if truncated:
        _add_limitation(
            limitations,
            f"第 {round_id} 轮：问题/假设文字条目超过上限 "
            f"{MAX_QUESTION_STATE_ITEMS} 条，仅保留前 {MAX_QUESTION_STATE_ITEMS} 条"
            "（question state cap）。",
        )
    entries.sort(
        key=lambda entry: (
            str(entry["path"]),
            int(entry["line"]),
            str(entry["kind"]),
        )
    )
    content = tuple(
        (str(entry["path"]), str(entry["kind"]), _norm_ws(entry["text"]))
        for entry in entries
    )
    headings = [entry for entry in entries if entry["kind"] == "heading"]
    prose = [entry for entry in entries if entry["kind"] == "prose"]
    title = _short_text(headings[0]["text"], 120) if headings else ""
    primary = prose[0] if prose else (headings[0] if headings else None)
    excerpt = prose[0]["excerpt"] if prose else title
    source = ""
    if headings and prose:
        source = "heading_and_prose"
    elif headings:
        source = "question_heading"
    elif prose:
        source = "question_prose"
    return {
        "available": True,
        "detected": bool(entries),
        "entries": entries,
        "content": content,
        "entry_count": len(entries),
        "title": title,
        "excerpt": excerpt,
        "path": str(primary["path"]) if primary else "",
        "line": int(primary["line"]) if primary else 0,
        "locator": f"line={int(primary['line'])}" if primary else "",
        "source": source,
        "truncated": truncated,
    }


def _public_question_state(state: Mapping[str, Any] | None) -> dict[str, Any]:
    data = state if isinstance(state, Mapping) else {}
    return {
        "detected": bool(data.get("detected")),
        "entry_count": int(data.get("entry_count") or 0),
        "title": str(data.get("title") or ""),
        "excerpt": str(data.get("excerpt") or ""),
        "path": str(data.get("path") or ""),
        "locator": str(data.get("locator") or ""),
        "source": str(data.get("source") or ""),
        "truncated": bool(data.get("truncated")),
    }


def _result_key_sort(key: tuple[str, str, str]) -> tuple[Any, ...]:
    path, row_key, field = key
    return (
        -_path_priority(path),
        path,
        row_key,
        -_field_priority(field),
        field,
    )


def _state_result_items(
    state: Mapping[str, Any] | None,
) -> dict[tuple[str, str, str], Mapping[str, Any]]:
    """Numeric cells of a state, excluding replication/simulation counts."""
    data = state if isinstance(state, Mapping) else {}
    values = data.get("values") if isinstance(data.get("values"), Mapping) else {}
    items: dict[tuple[str, str, str], Mapping[str, Any]] = {}
    for key, entry in values.items():
        if not isinstance(key, tuple) or len(key) != 3 or not isinstance(entry, Mapping):
            continue
        field = str(entry.get("field") or key[2])
        row_key = str(entry.get("row_key") or key[1])
        if _is_replication_change({"field": field, "row_key": row_key}):
            continue
        if not isinstance(entry.get("value"), (int, float)) or isinstance(
            entry.get("value"), bool
        ):
            continue
        items[(str(key[0]), str(key[1]), str(key[2]))] = entry
    return items


def _compare_result_states(
    current_state: Mapping[str, Any],
    target_state: Mapping[str, Any],
    *,
    current_round_id: str,
    target_round_id: str,
    max_examples: int = MAX_REPEATED_VALUE_SAMPLES,
) -> dict[str, Any]:
    """Compare non-replication numeric cells of two round states."""
    current_values = _state_result_items(current_state)
    target_values = _state_result_items(target_state)
    current_truncated = bool(current_state.get("truncated"))
    target_truncated = bool(target_state.get("truncated"))
    shared = sorted(set(current_values) & set(target_values), key=_result_key_sort)
    examples: list[dict[str, Any]] = []
    different = 0
    matching_modes: set[str] = set()
    for key in shared:
        current_entry = current_values[key]
        target_entry = target_values[key]
        current_value = current_entry.get("value")
        target_value = target_entry.get("value")
        if (
            not isinstance(current_value, (int, float))
            or isinstance(current_value, bool)
            or not isinstance(target_value, (int, float))
            or isinstance(target_value, bool)
        ):
            continue
        current_matching = str(current_entry.get("matching") or "")
        target_matching = str(target_entry.get("matching") or "")
        matching_modes.update(
            item for item in (current_matching, target_matching) if item
        )
        if abs(float(current_value) - float(target_value)) <= NUMERIC_TOLERANCE:
            continue
        different += 1
        if len(examples) >= max_examples:
            continue
        path, row_key, field = key
        examples.append(
            {
                "path": path,
                "row_key": row_key,
                "field": field,
                "target_value": target_value,
                "current_value": current_value,
                "target_value_text": str(
                    target_entry.get("value_text") or _number_text(target_value)
                ),
                "current_value_text": str(
                    current_entry.get("value_text") or _number_text(current_value)
                ),
                "target_round_id": target_round_id,
                "current_round_id": current_round_id,
                "target_locator": str(target_entry.get("locator") or ""),
                "current_locator": str(current_entry.get("locator") or ""),
                "matching": (
                    "row_order"
                    if "row_order" in {current_matching, target_matching}
                    else "key"
                ),
            }
        )
    matching_risk = "row_order" in matching_modes
    shared_count = len(shared)
    truncated = current_truncated or target_truncated
    if different:
        status = "different"
        reason = "numeric_values_differ"
        summary = (
            f"与第 {target_round_id} 轮相比，{shared_count} 个同名可比值字段中"
            f"有 {different} 个数值不同"
        )
        if examples:
            example = examples[0]
            summary += (
                f"，例如 {example['row_key']} 的 {example['field']}："
                f"{example['target_value_text']} → {example['current_value_text']}"
            )
    elif not current_values and not target_values:
        status = "incomparable"
        reason = "no_result_values"
        summary = "两轮都没有可比的非重复次数数值结果，结果不可比"
    elif not current_values or not target_values:
        status = "incomparable"
        reason = "one_side_no_values"
        summary = "至少一侧没有可比的非重复次数数值结果，结果不可比"
    elif not shared:
        status = "incomparable"
        reason = "no_shared_result_keys"
        summary = "两轮没有同名的可比值字段（表结构或主键可能已变化），结果不可比"
    elif truncated:
        status = "incomparable"
        reason = "value_state_truncated"
        summary = "结果数值超过内部记录上限，无法确认是否相同，结果不可比"
    else:
        status = "same"
        reason = "numeric_values_equal"
        summary = (
            f"与第 {target_round_id} 轮相比，{shared_count} 个同名可比值字段的数值相同"
        )
    if matching_risk:
        summary += "（含按行序匹配，存在错配风险）"
    return {
        "status": status,
        "reason": reason,
        "summary": summary,
        "shared_value_count": shared_count,
        "different_value_count": different,
        "examples": examples,
        "examples_truncated": different > len(examples),
        "matching_risk": matching_risk,
        "current_value_state_truncated": current_truncated,
        "target_value_state_truncated": target_truncated,
    }


def _method_basis_entries(
    methods: Sequence[str],
    current_evidence_by_method: Mapping[str, Any],
    target_evidence_by_method: Mapping[str, Any],
    *,
    current_round_id: str,
    target_round_id: str,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for method in list(methods)[:4]:
        current_bucket = current_evidence_by_method.get(method)
        target_bucket = target_evidence_by_method.get(method)
        current_entry = (
            current_bucket[0]
            if isinstance(current_bucket, Sequence)
            and not isinstance(current_bucket, (str, bytes))
            and current_bucket
            else None
        )
        target_entry = (
            target_bucket[0]
            if isinstance(target_bucket, Sequence)
            and not isinstance(target_bucket, (str, bytes))
            and target_bucket
            else None
        )
        basis: dict[str, Any] = {"method": method}
        if isinstance(current_entry, Mapping):
            basis["current"] = {
                "round_id": current_round_id,
                "path": str(current_entry.get("path") or ""),
                "locator": f"line={current_entry.get('line')}",
                "command": str(current_entry.get("command") or ""),
            }
        else:
            basis["current"] = None
        if isinstance(target_entry, Mapping):
            basis["target"] = {
                "round_id": target_round_id,
                "path": str(target_entry.get("path") or ""),
                "locator": f"line={target_entry.get('line')}",
                "command": str(target_entry.get("command") or ""),
            }
        else:
            basis["target"] = None
        entries.append(basis)
    return entries


def _rollback_targets_for_round(
    *,
    round_id: str,
    round_index: int,
    methods_after: Sequence[str],
    methods_before: Sequence[str],
    methods_changed: bool,
    table_changes: Sequence[Mapping[str, Any]],
    earlier_states: Sequence[tuple[str, int, Mapping[str, Any]]],
    current_method_evidence_by_method: Mapping[str, Any] | None = None,
    max_targets: int = MAX_ROLLBACK_TARGETS,
    max_matched_values: int = MAX_TARGET_MATCHED_VALUES,
    max_evidence: int = MAX_ROLLBACK_EVIDENCE,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Find earlier rounds the current round returns to (method and/or value)."""
    current_methods = [str(item) for item in methods_after]
    previous_methods = [str(item) for item in methods_before]
    sorted_changes = _sort_table_changes(table_changes)
    targets: list[dict[str, Any]] = []
    candidate_count = 0
    for target_round_id, target_index, target_state in earlier_states:
        if not isinstance(target_state, Mapping):
            continue
        if target_state.get("available") is False:
            continue
        target_values = (
            target_state.get("values")
            if isinstance(target_state.get("values"), Mapping)
            else {}
        )
        target_methods = [str(item) for item in (target_state.get("methods") or [])]
        methods_match = bool(current_methods) and current_methods == target_methods
        methods_return = (
            methods_match
            and bool(methods_changed)
            and current_methods != previous_methods
        )
        matched_values: list[dict[str, Any]] = []
        total_matches = 0
        for change in sorted_changes:
            if not isinstance(change, Mapping):
                continue
            path = str(change.get("path") or "")
            row_key = str(change.get("row_key") or "")
            field = str(change.get("field") or "")
            target_entry = target_values.get((path, row_key, field))
            if not isinstance(target_entry, Mapping):
                continue
            target_value = target_entry.get("value")
            after_value = change.get("after")
            before_value = change.get("before")
            if (
                not isinstance(target_value, (int, float))
                or isinstance(target_value, bool)
                or not isinstance(after_value, (int, float))
                or isinstance(after_value, bool)
            ):
                continue
            if abs(float(after_value) - float(target_value)) > NUMERIC_TOLERANCE:
                continue
            before_matches_target = (
                isinstance(before_value, (int, float))
                and not isinstance(before_value, bool)
                and abs(float(before_value) - float(target_value))
                <= NUMERIC_TOLERANCE
            )
            if before_matches_target:
                continue
            total_matches += 1
            if len(matched_values) >= max_matched_values:
                continue
            matched_values.append(
                {
                    "path": path,
                    "row_key": row_key,
                    "field": field,
                    "value": target_value,
                    "value_text": str(
                        target_entry.get("value_text") or _number_text(target_value)
                    ),
                    "previous_value": before_value,
                    "previous_value_text": str(
                        change.get("before_text") or _number_text(before_value)
                    ),
                    "current_value": after_value,
                    "current_value_text": str(
                        change.get("after_text") or _number_text(after_value)
                    ),
                    "previous_round_id": str(
                        change.get("previous_round_id") or ""
                    ),
                    "current_round_id": round_id,
                    "target_round_id": target_round_id,
                    "current_locator": str(change.get("locator") or ""),
                    "target_locator": str(target_entry.get("locator") or ""),
                    "previous_locator": str(change.get("before_locator") or ""),
                    "matching": str(
                        change.get("matching")
                        or target_entry.get("matching")
                        or ""
                    ),
                }
            )
        if not (methods_return or total_matches):
            continue
        candidate_count += 1
        if len(targets) >= max_targets:
            continue
        basis: list[str] = []
        if methods_return:
            basis.append("methods_return_to_round")
        if total_matches:
            basis.append(f"results_match_round:{total_matches}")
        method_basis = (
            _method_basis_entries(
                current_methods,
                current_method_evidence_by_method or {},
                (
                    target_state.get("method_evidence_by_method")
                    if isinstance(
                        target_state.get("method_evidence_by_method"), Mapping
                    )
                    else {}
                ),
                current_round_id=round_id,
                target_round_id=target_round_id,
            )
            if methods_match
            else []
        )
        evidence: list[dict[str, Any]] = []

        def add_evidence(item: dict[str, Any]) -> None:
            if len(evidence) >= max_evidence or item in evidence:
                return
            evidence.append(item)

        for entry in method_basis:
            current = entry.get("current")
            target = entry.get("target")
            if isinstance(current, Mapping):
                add_evidence({**current, "kind": "rollback_method_current"})
            if isinstance(target, Mapping):
                add_evidence({**target, "kind": "rollback_method_target"})
        for item in matched_values[:3]:
            add_evidence(
                {
                    "round_id": round_id,
                    "path": item["path"],
                    "locator": item["current_locator"],
                    "kind": "rollback_value_current",
                }
            )
            add_evidence(
                {
                    "round_id": target_round_id,
                    "path": item["path"],
                    "locator": item["target_locator"],
                    "kind": "rollback_value_target",
                }
            )
            if item.get("previous_round_id"):
                add_evidence(
                    {
                        "round_id": item["previous_round_id"],
                        "path": item["path"],
                        "locator": item["previous_locator"],
                        "kind": "rollback_value_previous",
                    }
                )
        targets.append(
            {
                "round_id": target_round_id,
                "round_index": target_index,
                "distance": round_index - target_index,
                "is_baseline": target_index == 0,
                "methods_match": methods_match,
                "methods_return": methods_return,
                "methods": list(current_methods) if methods_match else [],
                "previous_methods": previous_methods,
                "basis": basis,
                "matched_values": matched_values,
                "matched_value_count": total_matches,
                "matched_values_truncated": total_matches > len(matched_values),
                "method_basis": method_basis,
                "method_basis_truncated": len(current_methods) > 4,
                "evidence": evidence,
                "candidate": True,
                "note": (
                    "回退候选：本轮方法与/或数值回到更早轮次；结论与笔记是否同步回退未确认"
                    "（候选，需核对原文）。"
                ),
            }
        )
    meta = {
        "candidate_count": candidate_count,
        "kept": len(targets),
        "truncated": candidate_count > len(targets),
        "omitted": candidate_count - len(targets),
    }
    return targets, meta


def _repeated_attempts_for_round(
    *,
    round_id: str,
    round_index: int,
    methods_after: Sequence[str],
    methods_before: Sequence[str],
    methods_changed: bool,
    current_state: Mapping[str, Any] | None,
    earlier_states: Sequence[tuple[str, int, Mapping[str, Any]]],
    max_attempts: int = MAX_REPEATED_ATTEMPTS,
    max_examples: int = MAX_REPEATED_VALUE_SAMPLES,
    max_evidence: int = MAX_REPEATED_EVIDENCE,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Find non-adjacent earlier rounds with the same method but other results."""
    current_methods = [str(item) for item in methods_after]
    previous_methods = [str(item) for item in methods_before]
    empty_meta = {"candidate_count": 0, "kept": 0, "truncated": False, "omitted": 0}
    if (
        not current_methods
        or not methods_changed
        or current_methods == previous_methods
        or not isinstance(current_state, Mapping)
        or current_state.get("available") is False
    ):
        return [], empty_meta
    attempts: list[dict[str, Any]] = []
    candidate_count = 0
    current_evidence = (
        current_state.get("method_evidence_by_method")
        if isinstance(current_state.get("method_evidence_by_method"), Mapping)
        else {}
    )
    for target_round_id, target_index, target_state in reversed(list(earlier_states)):
        if not isinstance(target_state, Mapping):
            continue
        distance = round_index - target_index
        if distance <= 1:
            continue
        target_methods = [str(item) for item in (target_state.get("methods") or [])]
        if target_methods != current_methods:
            continue
        difference = _compare_result_states(
            current_state,
            target_state,
            current_round_id=round_id,
            target_round_id=target_round_id,
            max_examples=max_examples,
        )
        if difference["status"] == "same":
            continue
        candidate_count += 1
        if len(attempts) >= max_attempts:
            continue
        target_evidence = (
            target_state.get("method_evidence_by_method")
            if isinstance(target_state.get("method_evidence_by_method"), Mapping)
            else {}
        )
        method_basis = _method_basis_entries(
            current_methods,
            current_evidence,
            target_evidence,
            current_round_id=round_id,
            target_round_id=target_round_id,
        )
        evidence: list[dict[str, Any]] = []

        def add_evidence(item: dict[str, Any]) -> None:
            if len(evidence) >= max_evidence or item in evidence:
                return
            evidence.append(item)

        for entry in method_basis:
            current = entry.get("current")
            target = entry.get("target")
            if isinstance(current, Mapping):
                add_evidence({**current, "kind": "repeated_method_current"})
            if isinstance(target, Mapping):
                add_evidence({**target, "kind": "repeated_method_target"})
        for example in difference["examples"][:3]:
            add_evidence(
                {
                    "round_id": round_id,
                    "path": example["path"],
                    "locator": example["current_locator"],
                    "kind": "repeated_result_current",
                }
            )
            add_evidence(
                {
                    "round_id": target_round_id,
                    "path": example["path"],
                    "locator": example["target_locator"],
                    "kind": "repeated_result_target",
                }
            )
        attempts.append(
            {
                "round_id": target_round_id,
                "round_index": target_index,
                "distance": distance,
                "methods": list(current_methods),
                "method_basis": method_basis,
                "method_basis_truncated": len(current_methods) > 4,
                "result_difference": difference,
                "evidence": evidence,
                "candidate": True,
                "note": (
                    "重复尝试候选：本轮回到更早非相邻轮次使用过的相同方法集合，"
                    "但结果不同或不可比较；不能据此判断是否重复研究、哪一结果更可信"
                    "或结论是否变化（候选，需核对原文）。"
                ),
            }
        )
    meta = {
        "candidate_count": candidate_count,
        "kept": len(attempts),
        "truncated": candidate_count > len(attempts),
        "omitted": candidate_count - len(attempts),
    }
    return attempts, meta


def _build_superseded_results(
    numeric_changes: Sequence[Mapping[str, Any]],
    *,
    max_results: int = MAX_SUPERSEDED_RESULTS,
    max_steps_per_key: int = MAX_SUPERSEDED_STEPS_PER_KEY,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build chained numeric-value records for cells changed in >= 2 rounds."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for change in numeric_changes:
        if not isinstance(change, Mapping):
            continue
        if _is_replication_change(change):
            continue
        path = str(change.get("path") or "")
        row_key = str(change.get("row_key") or "")
        field = str(change.get("field") or "")
        round_id = str(change.get("round_id") or "")
        if not path or not round_id:
            continue
        try:
            round_index = int(change.get("round_index"))
        except (TypeError, ValueError):
            round_index = 0
        groups.setdefault((path, row_key, field), []).append(
            {
                **dict(change),
                "round_id": round_id,
                "round_index": round_index,
            }
        )
    candidates: list[dict[str, Any]] = []
    multi_change_keys = 0
    per_key_truncated_keys = 0
    omitted_per_key = 0
    ordered_keys = sorted(
        groups,
        key=lambda key: (
            -_path_priority(key[0]),
            key[0],
            key[1],
            -_field_priority(key[2]),
            key[2],
        ),
    )
    for key in ordered_keys:
        changes = sorted(
            groups[key],
            key=lambda item: (
                int(item.get("round_index") or 0),
                str(item.get("round_id") or ""),
            ),
        )
        if len(changes) < 2:
            continue
        multi_change_keys += 1
        total_count = len(changes)
        kept = (
            changes[-max_steps_per_key:]
            if total_count > max_steps_per_key
            else changes
        )
        chain_truncated = total_count > len(kept)
        if chain_truncated:
            per_key_truncated_keys += 1
            omitted_per_key += total_count - len(kept)
        start_index = total_count - len(kept)
        path, row_key, field = key
        for offset, change in enumerate(kept):
            position = start_index + offset + 1
            previous_change = changes[position - 2] if position >= 2 else None
            next_change = changes[position] if position < total_count else None
            current_round_id = str(change.get("round_id") or "")
            previous_round_id = str(change.get("previous_round_id") or "")
            current_locator = str(change.get("locator") or "")
            previous_locator = str(change.get("before_locator") or "")
            superseded = next_change is not None
            evidence: list[dict[str, Any]] = []

            def add_evidence(item: dict[str, Any]) -> None:
                if len(evidence) >= 4 or item in evidence:
                    return
                evidence.append(item)

            add_evidence(
                {
                    "round_id": current_round_id,
                    "path": path,
                    "locator": current_locator,
                    "kind": "superseded_current",
                }
            )
            if previous_round_id:
                add_evidence(
                    {
                        "round_id": previous_round_id,
                        "path": path,
                        "locator": previous_locator,
                        "kind": "superseded_previous",
                    }
                )
            if next_change is not None:
                add_evidence(
                    {
                        "round_id": str(next_change.get("round_id") or ""),
                        "path": path,
                        "locator": str(next_change.get("locator") or ""),
                        "kind": "superseded_next",
                    }
                )
            candidates.append(
                {
                    "path": path,
                    "row_key": row_key,
                    "field": field,
                    "round_id": current_round_id,
                    "round_index": int(change.get("round_index") or 0),
                    "previous_round_id": previous_round_id or None,
                    "previous_value": change.get("before"),
                    "current_value": change.get("after"),
                    "previous_text": str(
                        change.get("before_text")
                        or _number_text(change.get("before"))
                    ),
                    "current_text": str(
                        change.get("after_text") or _number_text(change.get("after"))
                    ),
                    "previous_locator": previous_locator or None,
                    "current_locator": current_locator or None,
                    "matching": str(change.get("matching") or ""),
                    "change_index": position,
                    "change_count": total_count,
                    "previous_change_round_id": (
                        str(previous_change.get("round_id"))
                        if previous_change is not None
                        else None
                    ),
                    "previous_change_locator": (
                        str(previous_change.get("locator") or "")
                        if previous_change is not None
                        else None
                    ),
                    "previous_value_superseded": True,
                    "superseded": superseded,
                    "superseded_by_round_id": (
                        str(next_change.get("round_id"))
                        if next_change is not None
                        else None
                    ),
                    "superseded_by_value": (
                        next_change.get("after") if next_change is not None else None
                    ),
                    "superseded_by_locator": (
                        str(next_change.get("locator") or "")
                        if next_change is not None
                        else None
                    ),
                    "initial_value": changes[0].get("before"),
                    "initial_round_id": (
                        str(changes[0].get("previous_round_id") or "") or None
                    ),
                    "first_change_round_id": str(
                        changes[0].get("round_id") or ""
                    ),
                    "latest_round_id": str(changes[-1].get("round_id") or ""),
                    "latest_value": changes[-1].get("after"),
                    "chain_round_ids": [
                        str(item.get("round_id") or "") for item in kept
                    ],
                    "chain_truncated": chain_truncated,
                    "omitted_change_count": total_count - len(kept),
                    "evidence": evidence,
                    "note": (
                        "同一表/行键/字段的数值发生多轮链式变化；仅记录数值与轮次，"
                        "不代表研究结论被替代（numeric chain only）。"
                    ),
                }
            )
    total_before_total_cap = len(candidates)
    selected = candidates[:max_results]
    selected.sort(
        key=lambda item: (
            int(item.get("round_index") or 0),
            -_path_priority(str(item.get("path") or "")),
            str(item.get("path") or ""),
            str(item.get("row_key") or ""),
            -_field_priority(str(item.get("field") or "")),
            str(item.get("field") or ""),
            int(item.get("change_index") or 0),
        )
    )
    meta = {
        "multi_change_keys": multi_change_keys,
        "records_before_total_cap": total_before_total_cap,
        "kept": len(selected),
        "omitted_records": total_before_total_cap - len(selected),
        "truncated": total_before_total_cap > len(selected),
        "per_key_truncated": per_key_truncated_keys > 0,
        "per_key_truncated_keys": per_key_truncated_keys,
        "omitted_per_key_records": omitted_per_key,
    }
    return selected, meta


def _question_persistence_spans(
    rounds: Sequence[Mapping[str, Any]],
    question_states: Mapping[str, Mapping[str, Any]],
    *,
    max_spans: int = MAX_QUESTION_PERSISTENCE_SPANS,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any]]:
    """Find stable question/hypothesis text spans with later method/result change."""
    raw_spans: list[tuple[int, int]] = []
    start_index: int | None = None
    start_content: Any = None
    for index, round_item in enumerate(rounds):
        rid = str(round_item.get("id") or "")
        state = question_states.get(rid)
        available = (
            isinstance(state, Mapping)
            and state.get("available") is True
            and state.get("detected") is True
            and bool(state.get("content"))
            and round_item.get("view_available") is True
        )
        content = state.get("content") if available and state else None
        if available and start_index is not None and content == start_content:
            continue
        if start_index is not None:
            raw_spans.append((start_index, index - 1))
            start_index = None
            start_content = None
        if available:
            start_index = index
            start_content = content
    if start_index is not None:
        raw_spans.append((start_index, len(rounds) - 1))

    def change_info(round_item: Mapping[str, Any]) -> dict[str, bool]:
        return {
            "method": bool(round_item.get("methods_changed")),
            "spec": bool(round_item.get("specification_changed")),
            "result": bool(
                round_item.get("result_changed") or round_item.get("numeric_changed")
            ),
        }

    def state_evidence(
        round_id: str, state: Mapping[str, Any], kind: str
    ) -> dict[str, Any] | None:
        path = str(state.get("path") or "")
        locator = str(state.get("locator") or "")
        if not path or not locator:
            return None
        return {
            "round_id": round_id,
            "path": path,
            "locator": locator,
            "kind": kind,
        }

    spans: list[dict[str, Any]] = []
    per_round: dict[str, dict[str, Any]] = {}
    note = (
        "研究问题/假设文字在连续多轮中保持一致，而期间方法或结果发生变化；"
        "这是文字层面的持续，不代表研究判断、结论或质量未变（text-level persistence only）。"
    )
    for span_start, span_end in raw_spans:
        span_rounds = list(rounds[span_start : span_end + 1])
        stable_count = len(span_rounds)
        if stable_count < 2:
            continue
        start_round_id = str(span_rounds[0].get("id") or "")
        end_round_id = str(span_rounds[-1].get("id") or "")
        start_state = question_states.get(start_round_id) or {}
        end_state = question_states.get(end_round_id) or {}
        method_ids: list[str] = []
        spec_ids: list[str] = []
        result_ids: list[str] = []
        change_ids: list[str] = []
        for item in span_rounds[1:]:
            rid = str(item.get("id") or "")
            info = change_info(item)
            if info["method"]:
                method_ids.append(rid)
            if info["spec"]:
                spec_ids.append(rid)
            if info["result"]:
                result_ids.append(rid)
            if info["method"] or info["spec"] or info["result"]:
                change_ids.append(rid)
        if not change_ids:
            continue
        span_evidence: list[dict[str, Any]] = []
        start_evidence = state_evidence(
            start_round_id, start_state, "question_stable_start"
        )
        if start_evidence is not None:
            span_evidence.append(start_evidence)
        end_evidence = state_evidence(
            end_round_id, end_state, "question_stable_latest"
        )
        if end_evidence is not None and end_evidence not in span_evidence:
            span_evidence.append(end_evidence)
        span_entry = {
            "stable_since_round_id": start_round_id,
            "stable_through_round_id": end_round_id,
            "stable_round_count": stable_count,
            "round_ids": [str(item.get("id") or "") for item in span_rounds],
            "question_title": str(start_state.get("title") or ""),
            "question_excerpt": str(start_state.get("excerpt") or ""),
            "question_path": str(start_state.get("path") or ""),
            "question_locator": str(
                end_state.get("locator") or start_state.get("locator") or ""
            ),
            "stable_since_locator": str(start_state.get("locator") or ""),
            "question_source": str(start_state.get("source") or ""),
            "methods_changed": bool(method_ids or spec_ids),
            "specification_changed": bool(spec_ids),
            "results_changed": bool(result_ids),
            "method_change_round_ids": list(method_ids),
            "specification_change_round_ids": list(spec_ids),
            "result_change_round_ids": list(result_ids),
            "change_round_ids": list(change_ids),
            "evidence": span_evidence[:4],
            "candidate": True,
            "note": note,
        }
        spans.append(span_entry)
        method_prefix: list[str] = []
        spec_prefix: list[str] = []
        result_prefix: list[str] = []
        change_prefix: list[str] = []
        for offset in range(1, stable_count):
            item = span_rounds[offset]
            rid = str(item.get("id") or "")
            info = change_info(item)
            if info["method"]:
                method_prefix.append(rid)
            if info["spec"]:
                spec_prefix.append(rid)
            if info["result"]:
                result_prefix.append(rid)
            if info["method"] or info["spec"] or info["result"]:
                change_prefix.append(rid)
            if not change_prefix:
                continue
            current_state = question_states.get(rid) or {}
            current_evidence: list[dict[str, Any]] = []
            if start_evidence is not None:
                current_evidence.append(start_evidence)
            evidence_now = state_evidence(rid, current_state, "question_stable_latest")
            if evidence_now is not None and evidence_now not in current_evidence:
                current_evidence.append(evidence_now)
            per_round[rid] = {
                "stable_since_round_id": start_round_id,
                "stable_through_round_id": rid,
                "stable_round_count": offset + 1,
                "round_ids": [str(r.get("id") or "") for r in span_rounds[: offset + 1]],
                "question_title": span_entry["question_title"],
                "question_excerpt": span_entry["question_excerpt"],
                "question_path": str(
                    current_state.get("path") or span_entry["question_path"]
                ),
                "question_locator": str(
                    current_state.get("locator") or span_entry["question_locator"]
                ),
                "stable_since_locator": span_entry["stable_since_locator"],
                "question_source": span_entry["question_source"],
                "methods_changed": bool(method_prefix or spec_prefix),
                "specification_changed": bool(spec_prefix),
                "results_changed": bool(result_prefix),
                "method_change_round_ids": list(method_prefix),
                "specification_change_round_ids": list(spec_prefix),
                "result_change_round_ids": list(result_prefix),
                "change_round_ids": list(change_prefix),
                "evidence": current_evidence[:4],
                "candidate": True,
                "note": note,
            }
    total_spans = len(spans)
    kept_spans = spans[-max_spans:] if total_spans > max_spans else spans
    meta = {
        "total_spans": total_spans,
        "kept": len(kept_spans),
        "truncated": total_spans > len(kept_spans),
        "omitted": total_spans - len(kept_spans),
    }
    return kept_spans, per_round, meta


# ---------------------------------------------------------------------------
# Public builder


def build_round_history(
    *,
    audit: Any,
    round_evidence: Any = None,
    observations: Any = None,
    verification: Any = None,
    max_recent: int = DEFAULT_MAX_RECENT,
) -> dict[str, Any]:
    """Build the deterministic research-history brief.

    Returns a JSON-safe dictionary (see the module docstring and tests).  The
    function never raises for missing or malformed optional inputs and never
    writes project files.
    """
    limitations: list[str] = []
    audit_map: Mapping[str, Any] = audit if isinstance(audit, Mapping) else {}
    audit_missing = not isinstance(audit, Mapping)
    raw_rounds = audit_map.get("rounds")
    audit_rounds: list[Mapping[str, Any]] = []
    seen_ids: set[str] = set()
    if isinstance(raw_rounds, list):
        for item in raw_rounds:
            if not isinstance(item, Mapping):
                continue
            rid = item.get("id")
            if rid is None:
                continue
            rid_text = str(rid).strip()
            if not rid_text or rid_text in seen_ids:
                _add_limitation(
                    limitations,
                    f"审计轮次中存在空或重复的轮次 ID（{rid_text!r}），已跳过。",
                )
                continue
            seen_ids.add(rid_text)
            audit_rounds.append(item)
    if not audit_rounds:
        # Basic mode has no audit record.  Derive the timeline from the
        # deterministic observations/round views so the same history brief can
        # be shown without any model call.
        raw_obs_rounds = (
            observations.get("rounds") if isinstance(observations, Mapping) else None
        )
        if isinstance(raw_obs_rounds, list):
            for item in raw_obs_rounds:
                if not isinstance(item, Mapping):
                    continue
                rid = str(item.get("id") or "").strip()
                if not rid or rid in seen_ids:
                    continue
                seen_ids.add(rid)
                audit_rounds.append(
                    {
                        "id": rid,
                        "title": item.get("title") or rid,
                        "summary": "",
                        "claim_changes": [],
                        "_derived_from": "observations",
                    }
                )
        if not audit_rounds and isinstance(round_evidence, Mapping):
            evidence_rounds = round_evidence.get("rounds")
            if isinstance(evidence_rounds, Mapping):
                for raw_id in evidence_rounds:
                    rid = str(raw_id).strip()
                    if not rid or rid in seen_ids:
                        continue
                    seen_ids.add(rid)
                    audit_rounds.append(
                        {
                            "id": rid,
                            "title": rid,
                            "summary": "",
                            "claim_changes": [],
                            "_derived_from": "round_evidence",
                        }
                    )
    if audit_missing and not audit_rounds:
        _add_limitation(
            limitations,
            "审计数据集不是对象或为空；无法生成轮次时间线（audit dataset unavailable）。",
        )
    round_ids = [str(item.get("id")).strip() for item in audit_rounds]
    obs = _observations_index(observations)
    claims_map = _claim_statement_map(audit_map)

    project = audit_map.get("project") if isinstance(audit_map.get("project"), Mapping) else {}
    project_title = ""
    if isinstance(project, Mapping) and isinstance(project.get("title"), str):
        project_title = project["title"].strip()
    if not project_title:
        project_title = str(obs.get("project_title") or "").strip()

    # --- load historical round views --------------------------------------
    metadata_present = (
        isinstance(round_evidence, Mapping)
        and isinstance(round_evidence.get("rounds"), Mapping)
    )
    metadata_rounds: Mapping[str, Any] = (
        round_evidence.get("rounds") if metadata_present else {}
    )
    if round_evidence is not None and not metadata_present:
        _add_limitation(
            limitations,
            "round_evidence 缺少 rounds 映射，按未提供历史视图处理（malformed round_evidence）。",
        )
    views: dict[str, dict[str, Any]] = {}
    metadata_scopes: dict[str, str] = {}
    metadata_reasons: dict[str, str] = {}
    for rid in round_ids:
        if not metadata_present:
            break
        entry = metadata_rounds.get(rid)
        if not isinstance(entry, Mapping):
            metadata_scopes[rid] = "historical_unavailable"
            metadata_reasons[rid] = "round_evidence 中没有该轮记录"
            _add_limitation(
                limitations,
                f"第 {rid} 轮：round_evidence 中没有该轮记录，历史视图不可用（historical view unavailable）。",
            )
            continue
        available = entry.get("available") is True
        source_kind = entry.get("source_kind")
        reason = entry.get("reason") if isinstance(entry.get("reason"), str) else ""
        files_root = entry.get("files_root")
        if available:
            view = _load_round_view(rid, files_root, limitations) if files_root else None
            if view is not None:
                views[rid] = view
                metadata_scopes[rid] = "historical_round"
            else:
                metadata_scopes[rid] = "historical_unavailable"
                metadata_reasons[rid] = reason or "files_root 不存在或不可读"
                _add_limitation(
                    limitations,
                    f"第 {rid} 轮：元数据标记可用，但 files_root 不存在或不可读，"
                    f"历史视图不可用（historical view unavailable）：{reason or 'files_root missing'}。",
                )
        elif source_kind == "git":
            metadata_scopes[rid] = "historical_unavailable"
            metadata_reasons[rid] = reason or "历史轮次视图不可用"
            _add_limitation(
                limitations,
                f"第 {rid} 轮：历史视图不可用（historical view unavailable）：{metadata_reasons[rid]}。",
            )
        else:
            metadata_scopes[rid] = "current_snapshot_fallback"
            metadata_reasons[rid] = reason or "该轮来源不是可解析的 Git 提交，只能回退到当前快照"
            _add_limitation(
                limitations,
                f"第 {rid} 轮：没有可用的历史视图，只能回退到当前快照"
                f"（current snapshot fallback）：{metadata_reasons[rid]}。当前快照不能代表该轮历史状态。",
            )

    # --- verification summary --------------------------------------------
    verification_data = _verification_summary(
        verification,
        round_ids=round_ids,
        metadata_scopes=metadata_scopes,
        limitations=limitations,
    )
    evidence_rounds: dict[str, dict[str, Any]] = verification_data["rounds"]
    derived_scopes: dict[str, str] = {}
    for rid in round_ids:
        if metadata_present:
            derived_scopes[rid] = metadata_scopes.get(rid, "historical_unavailable")
        else:
            derived_scopes[rid] = evidence_rounds.get(rid, {}).get("scope", "unavailable")

    # --- top-level general limitations (view-independent) -----------------
    if metadata_present:
        if not views:
            _add_limitation(
                limitations,
                "未提供任何可用的逐轮历史证据视图（history views unavailable）；"
                "无法从文件内容提取方法、数值或笔记变化。",
            )
    else:
        _add_limitation(
            limitations,
            "未提供逐轮历史证据视图（history views unavailable; round_evidence=None）；"
            "仅依据审计元数据生成时间线，未提取文件级变化、方法、数值或笔记。",
        )
    _add_limitation(
        limitations,
        "研究历程由确定性、基于模式的提取生成（deterministic, pattern-based）："
        "方法来自代码命令模式，数值来自 CSV/TSV/XLSX/XLSM/DTA 文件比较，笔记来自新增文字行；"
        "不做模型调用，也不判断研究质量或进展。",
    )
    _add_limitation(
        limitations,
        "文件内容变化不等于代码已执行或结果由该代码生成；未发现日志也不能证明未运行"
        "（code change is not execution evidence）。",
    )
    _add_limitation(
        limitations,
        "代码设定变化由 Stata 回归变量列表、R 公式、Python 特征列/估计器参数与关键数值参数"
        "（阈值、样本条件等）的文本模式识别；注释与随机种子（seed/random_state/rng）不参与；"
        "重复/模拟次数（replications/reps/iterations 及循环计数）单列为 replication_change 设置信号；"
        "这些均属候选信号而非对实际模型设定或执行的证明"
        "（specification changes are pattern-based candidates）。",
    )
    _add_limitation(
        limitations,
        "笔记/论文摘录是新增行的文字候选；出现“反向因果”“内生性”“识别”等词不等于"
        "其语义或因果论证已核验（natural-language candidates are not verified semantics）。",
    )
    _add_limitation(
        limitations,
        "笔记/论文只解析纯文本 .md/.markdown/.mdx/.rst/.txt/.tex/.latex（≤5 MB、前 8000 行）；"
        ".docx/.pdf 等二进制文档不解析，表格只做 CSV/TSV/XLSX/XLSM/DTA 数值比较。",
    )
    _add_limitation(
        limitations,
        "轮次标题、摘要与 claim_changes 属于审计模型解读，不是历史文件直接核验的事实；"
        "研究历程卡片只使用确定性叙述，主张变化单独标注为模型解读"
        "（audit summaries are model interpretation）。",
    )
    _add_limitation(
        limitations,
        "数值比较解析 CSV/TSV/TAB 以及 XLSX/XLSM（首表、缓存公式值）与 Stata DTA 117/118"
        "（≤5 MB、≤5000 行、≤100 列），且仅当相邻两轮历史视图都可用时进行；行匹配优先使用"
        "非数值列的最短唯一前缀，不足时再尝试数值型标识列（如 id、seqid）；否则在表头与行数"
        "相同时按行序匹配并标注；"
        "仅当两侧均可解析为有限数值且差值超过 1e-9 时报告；新增/删除行不计入数值变化；"
        "replications/reps/iterations 等重复次数变化单列为重复设置，不作为结果变化；"
        "Parquet、SAS、SPSS、R 数据、旧版 .xls 等其他表格格式不解析。",
    )
    _add_limitation(
        limitations,
        "新增结果表按本轮新出现的 CSV/TSV/XLSX/XLSM/DTA 文件及结果类路径/表头识别（如 results/、robustness、"
        "estimate、coefficient、se 等）；new_tables 中的数值是文件首次数值，不是与上一轮的变化量；"
        "原始数据表新增不列入 new_tables。",
    )
    if not obs.get("present"):
        _add_limitation(
            limitations,
            "未提供 observations；文件增删改与代码行数由相邻历史视图比较得出，或不可用"
            "（observations=None）。",
        )
    if verification is None:
        _add_limitation(
            limitations,
            "未提供核验结果（verification=None）；证据一致性只反映视图可用性，"
            "已核验/冲突/无法核验计数均为 0，计数为 0 不等于没有问题。",
        )
    if not obs.get("present") and not metadata_present:
        _add_limitation(
            limitations,
            "审计元数据与历史视图均不足；轮次事件类型统一保守记为未知（除首轮基线外）。",
        )

    # --- pre-load views: method scans and table availability --------------
    method_scans: dict[str, dict[str, Any]] = {}
    spec_scans: dict[str, dict[str, Any]] = {}
    round_states: dict[str, dict[str, Any]] = {}
    question_states: dict[str, dict[str, Any]] = {}
    for rid, view in views.items():
        method_scans[rid] = _scan_code_methods(view, rid, limitations)
        spec_scans[rid] = _scan_code_specifications(view, rid, limitations)
        state = _extract_round_result_state(view, rid, limitations)
        scan = method_scans.get(rid) or {}
        state["methods"] = [str(item) for item in (scan.get("methods") or [])]
        state["method_evidence_by_method"] = (
            scan.get("evidence_by_method")
            if isinstance(scan.get("evidence_by_method"), Mapping)
            else {}
        )
        round_states[rid] = state
        question_states[rid] = _extract_question_state(view, rid, limitations)

    # --- iterate rounds ---------------------------------------------------
    rounds_out: list[dict[str, Any]] = []
    all_numeric_changes: list[dict[str, Any]] = []
    all_new_tables: list[dict[str, Any]] = []
    initial_candidates: list[dict[str, Any]] = []
    total_claim_changes: list[dict[str, Any]] = []
    claim_changes_omitted = False
    baseline_methods: list[str] | None = None
    baseline_values: dict[tuple[str, str, str], float] = {}
    state_history: list[tuple[str, int, dict[str, Any]]] = []
    for index, audit_round in enumerate(audit_rounds):
        rid = round_ids[index]
        is_first = index == 0
        current_view = views.get(rid)
        view_available = current_view is not None
        previous_round_id = round_ids[index - 1] if index > 0 else None
        previous_view = views.get(previous_round_id) if previous_round_id else None
        previous_method_scan = (
            method_scans.get(previous_round_id) if previous_round_id else None
        )
        previous_spec_scan = (
            spec_scans.get(previous_round_id or "") or {"entries": {}}
        )
        previous_methods_view_available = previous_view is not None

        # Round metadata: title, date, commit.
        audit_title = audit_round.get("title") if isinstance(audit_round.get("title"), str) else ""
        audit_title = audit_title.strip()
        obs_entry = obs["rounds"].get(rid)
        obs_usable = _observation_usable(obs, rid)
        obs_title = ""
        obs_date = ""
        obs_commit = ""
        if isinstance(obs_entry, Mapping):
            if isinstance(obs_entry.get("title"), str):
                obs_title = obs_entry["title"].strip()
            if isinstance(obs_entry.get("date"), str):
                obs_date = obs_entry["date"]
            source = obs_entry.get("source")
            if isinstance(source, Mapping) and isinstance(source.get("ref"), str):
                obs_commit = source["ref"]
        evidence_entry = metadata_rounds.get(rid) if metadata_present else None
        evidence_entry = evidence_entry if isinstance(evidence_entry, Mapping) else {}
        evidence_date = evidence_entry.get("date") if isinstance(evidence_entry.get("date"), str) else ""
        evidence_ref = evidence_entry.get("ref") if isinstance(evidence_entry.get("ref"), str) else ""
        title_source = "none"
        if audit_title:
            title = audit_title
            title_source = "audit"
        elif obs_title:
            title = obs_title
            title_source = "commit"
        elif isinstance(evidence_entry.get("subject"), str) and evidence_entry["subject"].strip():
            title = evidence_entry["subject"].strip()
            title_source = "commit"
        else:
            title = f"第 {rid} 轮"
        date = ""
        for candidate in (
            audit_round.get("date"),
            evidence_date,
            obs_date,
        ):
            if isinstance(candidate, str) and candidate.strip():
                date = candidate.strip()
                break
        commit_full = evidence_ref or obs_commit
        commit = commit_full[:7] if commit_full else ""

        # Claim changes (audit, model interpretation).
        claim_changes, audit_conclusion_mention = _claim_changes_for_round(
            audit_round, claims_map, rid, limitations
        )
        for change in claim_changes:
            total_claim_changes.append({"round_id": rid, **change})

        # File-level changes.
        file_lists = _file_lists_for_round(
            round_id=rid,
            is_first=is_first,
            observation=obs_entry if isinstance(obs_entry, Mapping) else None,
            obs_usable=obs_usable,
            current_view=current_view,
            previous_view=previous_view,
            limitations=limitations,
        )
        touched = _touched_paths(file_lists)
        code_changed = any(_is_code_path(path) for path in touched)
        doc_files_touched = sorted(path for path in touched if _is_doc_path(path))
        table_files_touched = sorted(path for path in touched if _is_any_table_path(path))
        code_stats = _code_stats_for_round(
            round_id=rid,
            observation=obs_entry if isinstance(obs_entry, Mapping) else None,
            obs_usable=obs_usable,
            touched=touched,
            file_lists=file_lists,
            current_view=current_view,
            previous_view=previous_view,
            is_first=is_first,
            limitations=limitations,
        )

        # Comparison state.
        if is_first:
            comparison = "baseline" if view_available else "view_unavailable"
            compared_to: str | None = None
        elif not view_available:
            comparison = "view_unavailable"
            compared_to = None
        elif not previous_methods_view_available:
            comparison = "skipped_previous_unavailable"
            compared_to = None
        else:
            comparison = "compared"
            compared_to = previous_round_id

        # Methods.
        current_scan = method_scans.get(rid) or {
            "methods": [],
            "evidence_by_method": {},
            "evidence": [],
            "inference": [],
            "inference_evidence": [],
        }
        previous_scan = method_scans.get(previous_round_id or "") or {
            "methods": [],
            "evidence_by_method": {},
            "evidence": [],
            "inference": [],
            "inference_evidence": [],
        }
        if is_first:
            methods_before: list[str] = []
            methods_after: list[str] = list(current_scan["methods"])
            method_changes: list[dict[str, Any]] = []
            inference_before: list[str] = []
            inference_after: list[str] = list(current_scan.get("inference") or [])
        elif comparison == "compared":
            methods_before = list(previous_scan["methods"])
            methods_after = list(current_scan["methods"])
            method_changes = _method_changes(
                previous_scan, current_scan, previous_round_id or "", rid
            )
            inference_before = list(previous_scan.get("inference") or [])
            inference_after = list(current_scan.get("inference") or [])
        else:
            methods_before = []
            methods_after = list(current_scan["methods"]) if view_available else []
            method_changes = []
            inference_before = []
            inference_after = (
                list(current_scan.get("inference") or []) if view_available else []
            )

        # Code specification signals (control lists, formulas, feature columns,
        # key numeric parameters).  Only compared when adjacent views exist.
        specification_changes: list[dict[str, Any]] = []
        replication_code_changes: list[dict[str, Any]] = []
        if comparison == "compared":
            specification_changes = _specification_changes(
                previous_spec_scan,
                spec_scans.get(rid) or {"entries": {}},
                previous_round_id or "",
                rid,
            )
            replication_code_changes = _specification_changes(
                {"entries": previous_spec_scan.get("replication_entries") or {}},
                {
                    "entries": (spec_scans.get(rid) or {}).get("replication_entries")
                    or {}
                },
                previous_round_id or "",
                rid,
            )

        # Tables: baseline initial values or adjacent comparison.
        table_changes: list[dict[str, Any]] = []
        new_tables: list[dict[str, Any]] = []
        table_notes: list[str] = []
        tables_compared = 0
        round_initial: list[dict[str, Any]] = []
        if comparison == "compared" and previous_view is not None and current_view is not None:
            table_result = _compare_tables_for_round(
                previous_view,
                current_view,
                previous_round_id=previous_round_id or "",
                current_round_id=rid,
                limitations=limitations,
            )
            table_changes = table_result["changes"]
            table_notes = table_result["table_notes"]
            tables_compared = int(table_result["tables_compared"])
            new_tables = _extract_new_tables(
                previous_view,
                current_view,
                previous_round_id or "",
                rid,
                limitations,
            )
        elif is_first and view_available and current_view is not None:
            round_initial, initial_notes = _extract_initial_results(
                current_view, rid, limitations
            )
            table_notes.extend(initial_notes)
            initial_candidates.extend(round_initial)
        if is_first and view_available:
            baseline_methods = list(methods_after)
            for item in round_initial:
                value = item.get("value")
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    baseline_values[
                        (
                            str(item.get("path") or ""),
                            str(item.get("row_key") or ""),
                            str(item.get("field") or ""),
                        )
                    ] = float(value)

        # Notes and headings: baseline initial notes or adjacent diff.
        notes_changed: list[dict[str, Any]] = []
        headings_changed: list[dict[str, Any]] = []
        text_question = False
        text_conclusion = False
        text_limitation = False
        text_conclusion_candidates: list[dict[str, Any]] = []
        text_conclusion_candidate = False
        if comparison == "compared" and previous_view is not None and current_view is not None:
            text_result = _extract_text_changes(
                previous_view,
                current_view,
                previous_round_id=previous_round_id or "",
                current_round_id=rid,
                limitations=limitations,
            )
            notes_changed = text_result["notes_changed"]
            headings_changed = text_result["headings_changed"]
            text_question = bool(text_result["question_changed"])
            text_conclusion = bool(text_result["conclusion_changed"])
            text_limitation = bool(text_result.get("limitation_changed"))
            text_conclusion_candidates = list(
                text_result.get("conclusion_candidates") or []
            )
            text_conclusion_candidate = bool(
                text_result.get("conclusion_candidate")
            )
        elif is_first and view_available and current_view is not None:
            notes_changed, _ = _extract_initial_notes(current_view, rid, limitations)

        # View identity (for repeat detection).
        view_identical: bool | None = None
        if (
            comparison == "compared"
            and previous_view is not None
            and current_view is not None
        ):
            view_identical = {
                path: item["sha256"] for path, item in current_view["files"].items()
            } == {
                path: item["sha256"] for path, item in previous_view["files"].items()
            }
        view_files_count = len(current_view["files"]) if current_view is not None else 0

        # Execution-like artifacts.
        changed_for_execution = set(file_lists.get("added") or []) | set(
            file_lists.get("modified") or []
        )
        execution = _execution_evidence(
            round_id=rid,
            current_view=current_view,
            changed_paths=changed_for_execution,
            is_first=is_first,
        )

        # Classification flags.
        sample_changes = [change for change in table_changes if _is_sample_change(change)]
        non_sample_changes = [
            change for change in table_changes if not _is_sample_change(change)
        ]
        replication_table_changes = [
            change for change in non_sample_changes if _is_replication_change(change)
        ]
        result_changes = [
            change for change in non_sample_changes if not _is_replication_change(change)
        ]
        methods_changed = bool(method_changes)
        specification_changed = bool(specification_changes)
        new_result_tables = bool(new_tables)
        replication_changed = bool(replication_table_changes or replication_code_changes)
        method_signal = methods_changed or specification_changed
        numeric_changed = bool(table_changes)
        sample_changed = bool(sample_changes)
        result_changed = bool(result_changes) or new_result_tables
        conclusion_changed = False
        conclusion_candidate = False
        rollback_basis: list[str] = []
        question_changed = False
        limitation_changed = False
        audit_conclusion_used = False
        audit_question_used = False
        if is_first:
            documentation_changed = bool(notes_changed or doc_files_touched)
            event_type = "baseline"
            event_basis = ["round_position_baseline"]
        elif comparison == "compared":
            audit_conclusion_used = audit_conclusion_mention and not text_conclusion
            conclusion_changed = text_conclusion or audit_conclusion_mention
            conclusion_candidate = (
                text_conclusion_candidate and not conclusion_changed
            )
            question_changed = text_question
            limitation_changed = text_limitation
            documentation_changed = bool(
                notes_changed or headings_changed or doc_files_touched
            )
            substantive: list[str] = []
            if method_signal:
                substantive.append("method_change")
            if result_changed:
                substantive.append("result_change")
            if sample_changed:
                substantive.append("sample_change")
            if question_changed:
                substantive.append("question_or_hypothesis_change")
            if conclusion_changed:
                substantive.append("conclusion_change")
            elif conclusion_candidate:
                substantive.append("conclusion_change_candidate")
            if len(substantive) >= 2:
                event_type = "mixed"
                event_basis = ["multiple_substantive_changes"]
                if methods_changed:
                    event_basis.append("method_code_patterns")
                if specification_changed:
                    event_basis.append("code_specification_change")
                if result_changes:
                    event_basis.append("numeric_table_changes")
                if new_result_tables:
                    event_basis.append("new_result_table")
                if replication_changed:
                    event_basis.append("replication_setting_change")
            elif len(substantive) == 1:
                event_type = substantive[0]
                event_basis = [event_type]
                if event_type == "method_change":
                    if methods_changed:
                        event_basis.append("method_code_patterns")
                    if specification_changed:
                        event_basis.append("code_specification_change")
                if event_type == "result_change":
                    if result_changes:
                        event_basis.append("numeric_table_changes")
                    if new_result_tables:
                        event_basis.append("new_result_table")
                if replication_changed:
                    event_basis.append("replication_setting_change")
                if event_type == "conclusion_change_candidate":
                    event_basis.append("conclusion_prose_candidate")
            elif replication_changed:
                event_type = "replication_change"
                event_basis = ["replication_setting_change"]
                if replication_table_changes:
                    event_basis.append("table_replication_setting")
                if replication_code_changes:
                    event_basis.append("code_loop_count_setting")
            elif code_changed:
                event_type = "code_change"
                event_basis = ["code_file_change"]
            elif (
                documentation_changed
                and not table_files_touched
                and not table_changes
            ):
                event_type = "documentation_change"
                event_basis = ["documentation_only"]
                if limitation_changed:
                    event_basis.append("limitation_note")
            elif (
                view_identical is True
                and not (
                    file_lists.get("added")
                    or file_lists.get("modified")
                    or file_lists.get("removed")
                    or file_lists.get("renamed")
                )
            ):
                event_type = "repeat"
                event_basis = ["round_view_hashes_identical"]
            else:
                event_type = "unknown"
                event_basis = ["insufficient_extractable_change"]
                if table_files_touched:
                    event_basis.append("table_without_numeric_change")
                if view_identical is True:
                    event_basis.append("observations_change_outside_views")
        else:
            documentation_changed = bool(notes_changed or doc_files_touched)
            event_type = "unknown"
            event_basis = [
                "view_unavailable" if not view_available else "previous_view_unavailable"
            ]
            if view_available:
                event_basis.append("current_state_only")
        # ----- narrative and headline -------------------------------------
        text_state = {
            "question_changed": question_changed,
            "conclusion_changed": conclusion_changed,
            "conclusion_candidate": conclusion_candidate,
            "conclusion_candidates": text_conclusion_candidates,
            "question_text": text_question,
            "conclusion_text": text_conclusion,
            "audit_conclusion_used": audit_conclusion_used,
            "audit_question_used": audit_question_used,
        }
        rollback_candidate = False
        if (
            not is_first
            and comparison == "compared"
            and baseline_methods is not None
        ):
            if (
                methods_changed
                and any(str(item) for item in methods_after)
                and [str(item) for item in methods_after]
                == [str(item) for item in baseline_methods]
                and [str(item) for item in methods_before]
                != [str(item) for item in baseline_methods]
            ):
                rollback_candidate = True
                rollback_basis.append("methods_match_first_round")
            matched_baseline_values = 0
            for change in table_changes:
                key = (
                    str(change.get("path") or ""),
                    str(change.get("row_key") or ""),
                    str(change.get("field") or ""),
                )
                baseline_value = baseline_values.get(key)
                after_value = change.get("after")
                before_value = change.get("before")
                if (
                    baseline_value is not None
                    and isinstance(after_value, (int, float))
                    and not isinstance(after_value, bool)
                    and abs(float(after_value) - baseline_value) <= NUMERIC_TOLERANCE
                    and (
                        not isinstance(before_value, (int, float))
                        or isinstance(before_value, bool)
                        or abs(float(before_value) - baseline_value)
                        > NUMERIC_TOLERANCE
                    )
                ):
                    matched_baseline_values += 1
            if matched_baseline_values:
                rollback_candidate = True
                rollback_basis.append(
                    f"results_match_first_round:{matched_baseline_values}"
                )
        current_state = round_states.get(rid) or _empty_result_state()
        rollback_targets: list[dict[str, Any]] = []
        rollback_meta = {"candidate_count": 0, "kept": 0, "truncated": False, "omitted": 0}
        repeated_attempts: list[dict[str, Any]] = []
        repeated_meta = {"candidate_count": 0, "kept": 0, "truncated": False, "omitted": 0}
        if not is_first and comparison == "compared":
            rollback_targets, rollback_meta = _rollback_targets_for_round(
                round_id=rid,
                round_index=index,
                methods_after=methods_after,
                methods_before=methods_before,
                methods_changed=methods_changed,
                table_changes=table_changes,
                earlier_states=state_history,
                current_method_evidence_by_method=(
                    current_scan.get("evidence_by_method")
                    if isinstance(current_scan.get("evidence_by_method"), Mapping)
                    else {}
                ),
            )
            repeated_attempts, repeated_meta = _repeated_attempts_for_round(
                round_id=rid,
                round_index=index,
                methods_after=methods_after,
                methods_before=methods_before,
                methods_changed=methods_changed,
                current_state=current_state,
                earlier_states=state_history,
            )
            if rollback_meta.get("truncated"):
                _add_limitation(
                    limitations,
                    f"第 {rid} 轮：回退候选目标超过 {MAX_ROLLBACK_TARGETS} 个，"
                    "rollback_targets 仅保留最早的若干更早轮次（rollback target cap）。",
                )
            if any(item.get("matched_values_truncated") for item in rollback_targets):
                _add_limitation(
                    limitations,
                    f"第 {rid} 轮：部分回退目标的匹配数值超过 "
                    f"{MAX_TARGET_MATCHED_VALUES} 项，matched_values 仅保留前若干项"
                    "（rollback value cap）。",
                )
            if repeated_meta.get("truncated"):
                _add_limitation(
                    limitations,
                    f"第 {rid} 轮：重复尝试候选目标超过 {MAX_REPEATED_ATTEMPTS} 个，"
                    "repeated_attempts 仅保留距离最近的若干更早轮次（repeated attempt cap）。",
                )
            if any(
                isinstance(item.get("result_difference"), Mapping)
                and item["result_difference"].get("examples_truncated")
                for item in repeated_attempts
            ):
                _add_limitation(
                    limitations,
                    f"第 {rid} 轮：部分重复尝试的结果差异样例超过 "
                    f"{MAX_REPEATED_VALUE_SAMPLES} 项，examples 仅保留前若干项"
                    "（repeated example cap）。",
                )
        headline, narrative = _headline_and_narrative(
            round_id=rid,
            is_first=is_first,
            view_available=view_available,
            comparison=comparison,
            previous_round_id=previous_round_id,
            event_type=event_type,
            methods_before=methods_before,
            methods_after=methods_after,
            method_changes=method_changes,
            table_changes=table_changes,
            sample_changes=sample_changes,
            result_changes=result_changes,
            initial_results=(
                sorted(round_initial, key=_initial_sort_key)[:MAX_INITIAL_RESULTS]
                if is_first
                else []
            ),
            notes_changed=notes_changed,
            notes_before=0,
            files_added=file_lists.get("added") or [],
            files_modified=file_lists.get("modified") or [],
            files_removed=file_lists.get("removed") or [],
            files_renamed=file_lists.get("renamed") or [],
            code_changed=code_changed,
            code_stats=code_stats,
            execution=execution,
            claim_changes=claim_changes,
            tables_compared=tables_compared,
            table_notes=table_notes,
            text_state=text_state,
            audit_conclusion_mention=audit_conclusion_used,
            audit_question_mention=audit_question_used,
            doc_files_touched=doc_files_touched,
            table_files_touched=table_files_touched,
            view_identical=view_identical,
            view_files_count=view_files_count,
            event_basis=event_basis,
            specification_changes=specification_changes,
            new_tables=new_tables,
            methods_changed=methods_changed,
            specification_changed=specification_changed,
            replication_table_changes=replication_table_changes,
            replication_code_changes=replication_code_changes,
            replication_changed=replication_changed,
            limitation_changed=limitation_changed,
            conclusion_candidate=conclusion_candidate,
        )
        if rollback_candidate:
            headline = "回退候选：" + headline
            narrative = [
                narrative[0],
                "本轮的方法/结果与第 01 轮基线匹配，疑似回退；"
                "结论与笔记是否同步回退需核对原文。",
                *narrative[1:],
            ]
        non_baseline_rollback_targets = [
            item for item in rollback_targets if not item.get("is_baseline")
        ]
        if rollback_targets and not rollback_candidate:
            target_text = "、".join(
                f"第 {item.get('round_id')} 轮"
                for item in rollback_targets[:3]
                if isinstance(item, Mapping)
            )
            headline = "回退候选：" + headline
            sentence = (
                f"本轮的方法/数值与更早的 {target_text} 匹配，疑似回到该轮状态；"
                "结论与笔记是否同步回退需核对原文。"
            )
            if narrative:
                narrative = [narrative[0], sentence, *narrative[1:]][:4]
            else:
                narrative = [sentence]

        # ----- uncertainties ----------------------------------------------
        uncertainties: list[str] = []

        def add_uncertainty(text: str) -> None:
            if text and text not in uncertainties and len(uncertainties) < 12:
                uncertainties.append(text)

        if is_first and not view_available:
            add_uncertainty(
                f"第 {rid} 轮是起点，但历史视图不可用"
                + (f"（{metadata_reasons.get(rid, '')}）" if metadata_reasons.get(rid) else "")
                + "，无法读取初始代码、结果表与笔记。"
            )
        elif not view_available:
            add_uncertainty(
                f"第 {rid} 轮的历史视图不可用"
                + (f"（{metadata_reasons.get(rid, '')}）" if metadata_reasons.get(rid) else "")
                + "，无法比较方法、结果表和笔记；当前快照结果不能替代历史值（current snapshot only）。"
            )
        elif comparison == "skipped_previous_unavailable":
            add_uncertainty(
                f"上一轮（第 {previous_round_id} 轮）的历史视图不可用，本轮未做方法、数值或笔记的前后比较；"
                "当前视图只能说明本轮可见状态。"
            )
        if execution.get("found"):
            add_uncertainty(EXECUTION_FOUND_CAVEAT)
        else:
            add_uncertainty(EXECUTION_UNCERTAINTY)
        if explanation := execution.get("note"):
            if not view_available:
                add_uncertainty(str(explanation))
        if methods_after or methods_before or method_changes:
            add_uncertainty(
                "方法标签由代码文本模式识别，不代表实际估计命令、模型设定或执行结果；"
                "方法集合变化仅说明代码文本中的方法信号变化（method recognition is pattern-based）。"
            )
        if method_changes:
            add_uncertainty(
                "代码/方法变化不能证明新方法已实际运行，也不能证明当前结果由新方法生成。"
            )
        if specification_changed:
            add_uncertainty(
                "代码设定变化（回归变量/公式项/特征列/关键数值参数）是由代码文本模式识别的候选信号；"
                "不代表实际模型设定正确、变量选择合理或代码已执行"
                "（specification changes are pattern-based candidates）。"
            )
        if new_tables:
            add_uncertainty(
        "新增结果表按本轮新出现的 CSV/TSV/XLSX/XLSM/DTA 文件及结果类路径/表头识别；表内数值是文件中的首次数值，"
                "不能证明由本轮代码生成，也不代表结果显著或稳健"
                "（new tables are first values read from files）。"
            )
        if any(change.get("matching") == "row_order" for change in table_changes):
            add_uncertainty(
                "有数值变化来自按行序匹配（无唯一非数值键）；若行顺序变化，数值可能错配"
                "（row-order matching risk）。"
            )
        for note in table_notes:
            add_uncertainty(note)
        if notes_changed:
            add_uncertainty(
                "笔记/论文摘录是自动提取的新增文字行；关键词或语义候选（如反向因果、内生性、识别）"
                "未经核验，不能当作研究结论（natural-language candidates are unverified）。"
            )
        if claim_changes:
            add_uncertainty(
                "审计主张变化与轮次标题属于模型解读，不是文件核验事实（audit claims are model interpretation）。"
            )
        if audit_conclusion_used:
            add_uncertainty(
                "结论变化部分依据审计主张的措辞记录（模型解读），文件文本未显示结论段新增文字。"
            )
        if conclusion_candidate:
            add_uncertainty(
                "检测到结论或证据充分性相关文字，但确定性规则无法可靠归类为明确结论改写；"
                "已标为结论变化候选，请核对原文（candidate, not a confirmed conclusion change）。"
            )
        if rollback_candidate:
            add_uncertainty(
                "回退候选由当前方法/数值与第 01 轮基线匹配识别；"
                "文本与结论是否同步回退未确认（rollback is a pattern-based candidate）。"
            )
        if non_baseline_rollback_targets:
            target_text = "、".join(
                f"第 {item.get('round_id')} 轮"
                for item in non_baseline_rollback_targets[:4]
                if isinstance(item, Mapping)
            )
            if rollback_candidate:
                add_uncertainty(
                    f"除第 01 轮基线外，本轮方法/数值还与更早的 {target_text} 匹配"
                    "（见 rollback_targets）；是否构成回退及结论是否同步回退需核对原文。"
                )
            else:
                add_uncertainty(
                    f"回退候选由本轮方法与/或数值与更早的 {target_text} 匹配识别，"
                    "不限于第 01 轮基线；文本与结论是否同步回退未确认"
                    "（rollback_targets is a pattern-based candidate）。"
                )
        if repeated_attempts:
            target_text = "、".join(
                f"第 {item.get('round_id')} 轮"
                for item in repeated_attempts[:4]
                if isinstance(item, Mapping)
            )
            add_uncertainty(
                f"重复尝试候选：本轮方法集合与更早非相邻的 {target_text} 相同，"
                "但数值结果不同或不可比较；不能据此判断是否重复研究、哪一结果更可信"
                "或结论是否变化（repeated_attempts；候选，需核对原文）。"
            )
        if audit_question_used:
            add_uncertainty(
                "研究问题/假设变化部分依据审计主张的措辞记录（模型解读），文件文本未显示明确的问题段变化。"
            )
        if event_type == "repeat":
            add_uncertainty(
                "视图哈希相同只说明所选历史文件内容没有变化，不代表没有进行其他工作。"
            )
        if event_type == "unknown" and view_available and comparison == "compared":
            add_uncertainty(
                "本轮文件有改动，但确定性规则未将其归入方法、数值、样本、问题或结论变化；"
                "事件类型记为未知，需要人工阅读原文（not an absence of research change）。"
            )
        if not verification_data.get("verification_provided"):
            add_uncertainty("尚无核验结果；已核验/冲突/无法核验计数为 0。")
        elif verification_data.get("unavailable_round_ids") and rid in verification_data.get("unavailable_round_ids", []):
            add_uncertainty(
                "该轮历史视图不可用，核验中的 current_* 结果只代表当前快照，不能证明历史值。"
            )

        uncertainty_summary, uncertainty_details = _uncertainty_brief(
            round_id=rid,
            is_first=is_first,
            view_available=view_available,
            comparison=comparison,
            previous_round_id=previous_round_id,
            execution=execution,
            method_changes=method_changes,
            specification_changed=specification_changed,
            new_tables=new_tables,
            table_changes=table_changes,
            event_type=event_type,
            audit_conclusion_used=audit_conclusion_used,
            limitation_changed=limitation_changed,
            metadata_reason=metadata_reasons.get(rid, ""),
            verification_unavailable=bool(
                verification_data.get("unavailable_round_ids")
                and rid in verification_data.get("unavailable_round_ids", [])
            ),
            table_notes=table_notes,
        )

        # ----- evidence refs ----------------------------------------------
        evidence_refs: list[dict[str, Any]] = []

        def add_ref(path: str, locator: str, kind: str, extra: Mapping[str, Any] | None = None) -> None:
            if len(evidence_refs) >= MAX_EVIDENCE_REFS:
                return
            safe_path = _safe_relative(path)
            if not safe_path:
                return
            ref: dict[str, Any] = {
                "round_id": rid,
                "path": safe_path,
                "locator": locator,
                "kind": kind,
            }
            if extra:
                ref.update(extra)
            key = (ref["round_id"], ref["path"], ref["locator"], ref["kind"])
            if any(
                (item["round_id"], item["path"], item["locator"], item["kind"]) == key
                for item in evidence_refs
            ):
                return
            evidence_refs.append(ref)

        for method in methods_after:
            entries = current_scan.get("evidence_by_method", {}).get(method) or []
            if entries:
                first = entries[0]
                add_ref(first["path"], f"line={first['line']}", "code", {"method": method})
        for change in specification_changes:
            after_path = change.get("after_path")
            after_locator = change.get("after_locator")
            if isinstance(after_path, str) and isinstance(after_locator, str):
                add_ref(
                    after_path,
                    after_locator,
                    "specification",
                    {"spec_kind": change.get("kind")},
                )
        for change in replication_code_changes:
            after_path = change.get("after_path")
            after_locator = change.get("after_locator")
            if isinstance(after_path, str) and isinstance(after_locator, str):
                add_ref(
                    after_path,
                    after_locator,
                    "replication_setting",
                    {"spec_kind": "loop_or_replication_count"},
                )
        if is_first:
            for item in sorted(round_initial, key=_initial_sort_key)[:MAX_INITIAL_RESULTS]:
                add_ref(item["path"], item["locator"], "initial_result")
        for item in _sort_table_changes(table_changes)[:MAX_TABLE_CHANGES]:
            add_ref(item["path"], item["locator"], "table_change")
        for table in new_tables:
            for value in (table.get("initial_values") or [])[:3]:
                add_ref(str(table.get("path") or ""), str(value.get("locator") or ""), "new_table")
        for note in notes_changed:
            add_ref(note["path"], f"line={note['line']}", "note")
        for path in execution.get("paths") or []:
            add_ref(path, "whole file", "execution_log")

        # ----- per-round evidence counts ----------------------------------
        evidence = evidence_rounds.get(rid)
        if not isinstance(evidence, Mapping):
            scope = derived_scopes.get(rid, "unavailable")
            evidence = {
                "verified": 0,
                "failed": 0,
                "unsupported": 0,
                "scope": scope,
                "ambiguous": 0,
                "evidence_refs": 0,
                "value_assertions": 0,
                "current_only": 0,
            }
        evidence = dict(evidence)

        # ----- output round entry -----------------------------------------
        output_initial = (
            sorted(round_initial, key=_initial_sort_key)[:MAX_INITIAL_RESULTS]
            if is_first
            else []
        )
        ordered_table_changes = _sort_table_changes(table_changes)
        # Mark sample-related changes in the public table changes? Keep the
        # public schema stable; the HTML computes the label from field names.
        round_label_zh, round_label_en = EVENT_LABELS.get(
            event_type, EVENT_LABELS["unknown"]
        )
        if len(ordered_table_changes) > MAX_TABLE_CHANGES:
            _add_limitation(
                limitations,
                f"第 {rid} 轮：数值变化超过 {MAX_TABLE_CHANGES} 项，table_changes 仅保留"
                "按结果相关度排序的前若干项；key_result_changes 仍从完整集合中选取。",
            )
        public_table_changes = [dict(item) for item in ordered_table_changes[:MAX_TABLE_CHANGES]]
        round_entry: dict[str, Any] = {
            "id": rid,
            "title": title,
            "title_source": title_source,
            "date": date,
            "commit": commit,
            "event_type": event_type,
            "event_label_zh": round_label_zh,
            "event_label_en": round_label_en,
            "headline": headline,
            "narrative": narrative,
            "methods_before": list(methods_before),
            "methods_after": list(methods_after),
            "method_changes": method_changes,
            "specification_changes": specification_changes,
            "specification_changed": bool(specification_changed),
            "inference_before": inference_before,
            "inference_after": inference_after,
            "table_changes": public_table_changes,
            "new_tables": [dict(item) for item in new_tables],
            "initial_results": output_initial if is_first else [],
            "notes_changed": [dict(item) for item in notes_changed],
            "headings_changed": headings_changed,
            "files_added": list(file_lists.get("added") or []),
            "files_modified": list(file_lists.get("modified") or []),
            "files_removed": list(file_lists.get("removed") or []),
            "files_renamed": list(file_lists.get("renamed") or []),
            "file_change_source": file_lists.get("source", "unavailable"),
            "code_changed": bool(code_changed),
            "code_stats": dict(code_stats),
            "execution_evidence": execution,
            "claim_changes": claim_changes,
            "evidence": evidence,
            "evidence_refs": evidence_refs,
            "uncertainties": uncertainties,
            "uncertainty_summary": uncertainty_summary,
            "uncertainty_details": uncertainty_details,
            "view_available": bool(view_available),
            "comparison": comparison,
            "compared_to_round_id": compared_to,
            "methods_changed": bool(methods_changed),
            "numeric_changed": bool(numeric_changed),
            "sample_changed": bool(sample_changed),
            "result_changed": bool(result_changed),
            "question_changed": bool(question_changed),
            "conclusion_changed": bool(conclusion_changed),
            "conclusion_candidate": bool(conclusion_candidate),
            "conclusion_candidates": text_conclusion_candidates,
            "rollback_candidate": bool(rollback_candidate),
            "rollback_basis": list(rollback_basis),
            "rollback_targets": rollback_targets,
            "repeated_attempts": repeated_attempts,
            "result_state": _public_result_state(current_state),
            "question_state": _public_question_state(question_states.get(rid)),
            "superseded_results": [],
            "question_persistence": None,
            "limitation_changed": bool(limitation_changed),
            "replication_changed": bool(replication_changed),
            "replication_table_changes": replication_table_changes,
            "replication_code_changes": replication_code_changes,
            "documentation_changed": bool(documentation_changed),
            "tables_compared": tables_compared,
            "event_basis": event_basis,
            "audit_claim_wording_used": {
                "conclusion": bool(audit_conclusion_used),
                "question": bool(audit_question_used),
            },
        }
        rounds_out.append(round_entry)

        # Collect all numeric changes for key_result_changes (including those
        # beyond the per-round table_changes cap).  table_changes was not
        # truncated in place; ordered_table_changes still has the full set.
        for change in ordered_table_changes:
            if _is_replication_change(change):
                continue
            item = dict(change)
            item["round_id"] = rid
            all_numeric_changes.append(
                {"change": item, "round_index": index}
            )
        for table in new_tables:
            all_new_tables.append({"round_id": rid, **dict(table)})
        if view_available and rid in round_states:
            state_history.append((rid, index, round_states[rid]))

    # --- global selections ------------------------------------------------
    key_sorted = sorted(
        all_numeric_changes,
        key=lambda wrapper: (
            -_path_priority(str(wrapper["change"].get("path") or "")),
            -_field_priority(str(wrapper["change"].get("field") or "")),
            wrapper["round_index"],
            str(wrapper["change"].get("path") or ""),
            str(wrapper["change"].get("row_key") or ""),
            str(wrapper["change"].get("field") or ""),
        ),
    )[:MAX_KEY_RESULT_CHANGES]
    key_sorted.sort(
        key=lambda wrapper: (
            wrapper["round_index"],
            str(wrapper["change"].get("path") or ""),
            0
            if str(wrapper["change"].get("locator") or "").startswith("row=")
            and str(wrapper["change"].get("locator") or "").split("=")[-1].isdigit()
            else 0,
            int(str(wrapper["change"].get("locator") or "row=0").split("=")[-1] or 0)
            if str(wrapper["change"].get("locator") or "").startswith("row=")
            and str(wrapper["change"].get("locator") or "").split("=")[-1].isdigit()
            else 0,
            str(wrapper["change"].get("field") or ""),
        )
    )
    key_result_changes = [dict(wrapper["change"]) for wrapper in key_sorted]
    initial_results = sorted(initial_candidates, key=_initial_sort_key)[:MAX_INITIAL_RESULTS]
    if len(all_new_tables) > MAX_TOTAL_NEW_TABLES:
        _add_limitation(
            limitations,
            f"新增结果表共 {len(all_new_tables)} 个，顶层 new_tables 仅保留前 "
            f"{MAX_TOTAL_NEW_TABLES} 个；各轮 new_tables 仍保留（每轮最多 "
            f"{MAX_NEW_TABLES_PER_ROUND} 个）。",
        )
        all_new_tables = all_new_tables[:MAX_TOTAL_NEW_TABLES]
    question_and_conclusion_changes = total_claim_changes
    if len(question_and_conclusion_changes) > MAX_TOTAL_CLAIM_CHANGES:
        claim_changes_omitted = True
        _add_limitation(
            limitations,
            f"claim_changes 共 {len(question_and_conclusion_changes)} 条，"
            f"question_and_conclusion_changes 仅保留最近 {MAX_TOTAL_CLAIM_CHANGES} 条"
            "（claim change cap；每轮 claim_changes 仍保留前 "
            f"{MAX_CLAIM_CHANGES_PER_ROUND} 条）。",
        )
        question_and_conclusion_changes = question_and_conclusion_changes[
            -MAX_TOTAL_CLAIM_CHANGES:
        ]

    # --- earlier-round depth: superseded values and persistent questions ---
    superseded_input: list[dict[str, Any]] = []
    for wrapper in all_numeric_changes:
        item = dict(wrapper["change"])
        item["round_index"] = wrapper["round_index"]
        superseded_input.append(item)
    superseded_results, superseded_meta = _build_superseded_results(superseded_input)
    if superseded_meta.get("per_key_truncated"):
        _add_limitation(
            limitations,
            "superseded_results：同一表/行键/字段的多轮链式变化超过 "
            f"{MAX_SUPERSEDED_STEPS_PER_KEY} 步，仅保留最近若干步"
            f"（chain cap；共省略 {superseded_meta.get('omitted_per_key_records', 0)} 步）。",
        )
    if superseded_meta.get("truncated"):
        _add_limitation(
            limitations,
            f"superseded_results 共 {superseded_meta.get('records_before_total_cap', 0)} 条链式记录，"
            f"仅保留结果相关度优先的前 {superseded_meta.get('kept', 0)} 条"
            "（superseded cap）。",
        )
    rounds_by_id = {str(item.get("id")): item for item in rounds_out}
    for record in superseded_results:
        target_entry = rounds_by_id.get(str(record.get("round_id") or ""))
        if target_entry is not None:
            target_entry["superseded_results"].append(dict(record))

    question_spans, question_per_round, question_meta = _question_persistence_spans(
        rounds_out, question_states
    )
    if question_meta.get("truncated"):
        _add_limitation(
            limitations,
            f"question_persistence 稳定跨度共 {question_meta.get('total_spans', 0)} 个，"
            f"顶层仅保留最近 {question_meta.get('kept', 0)} 个"
            "（question persistence cap；各轮 question_persistence 仍保留）。",
        )
    for entry in rounds_out:
        persistence = question_per_round.get(str(entry.get("id") or ""))
        entry["question_persistence"] = (
            dict(persistence) if isinstance(persistence, Mapping) else None
        )
    _add_limitation(
        limitations,
        "rollback_targets 比较本轮与任意更早可用轮次的方法集合与数值结果；"
        "只表示方法/数值层面的回退候选，不代表研究意图回退或结论被撤回；"
        "rollback_candidate/rollback_basis 仍只保留第 01 轮基线语义。",
    )
    _add_limitation(
        limitations,
        "repeated_attempts 仅在本轮方法集合相对上一轮发生变化、回到更早非相邻轮次的"
        "同一非空方法集合，且结果不同或不可比时给出；连续使用同一方法不视为重复尝试，"
        "方法相同也不代表同一研究设计或重复劳动。",
    )
    _add_limitation(
        limitations,
        "superseded_results 仅串联相邻历史视图均可用的表格数值变化（CSV/TSV/XLSX/XLSM/DTA；排除重复/模拟次数"
        "字段，包含样本字段），同一表/行键/字段至少变化两次才入链；按行序匹配的链可能错配，"
        "数值被后续更新不等于研究结论被替代。",
    )
    _add_limitation(
        limitations,
        "question_persistence 只说明可识别的问题/假设标题或正文行在多轮中文字一致，"
        "且稳定起始轮之后发生过方法、设定或结果变化；文字未变不代表研究判断、数据"
        "或结论未变，也不评价研究质量。",
    )

    # --- evidence summary -------------------------------------------------
    evidence_summary: dict[str, Any] = {
        "rounds": evidence_rounds,
        "historical_round_ids": verification_data["historical_round_ids"],
        "unavailable_round_ids": verification_data["unavailable_round_ids"],
        "current_fallback_round_ids": verification_data["current_fallback_round_ids"],
        "verified_assertions": verification_data["verified_assertions"],
        "failed_assertions": verification_data["failed_assertions"],
        "unsupported_assertions": verification_data["unsupported_assertions"],
        "evidence_locator_assertions": verification_data[
            "evidence_locator_assertions"
        ],
        "value_assertions": verification_data["value_assertions"],
        "ambiguous_assertions": verification_data["ambiguous_assertions"],
        "current_only_assertions": verification_data["current_only_assertions"],
        "verification_provided": verification_data["verification_provided"],
        "evidence_report_present": verification_data["evidence_report_present"],
        "values_report_present": verification_data["values_report_present"],
        "scope_source": verification_data.get("scope_source", ""),
        "evidence_errors": verification_data["evidence_errors"],
        "value_errors": verification_data["value_errors"],
    }

    # --- top-level practical notes ---------------------------------------
    for rid in round_ids:
        entry = next((item for item in rounds_out if item["id"] == rid), None)
        if entry is None:
            continue
        if entry["comparison"] == "skipped_previous_unavailable":
            _add_limitation(
                limitations,
                f"第 {rid} 轮：上一轮历史视图不可用，已跳过该轮的方法、数值与笔记前后比较"
                "（comparison skipped）。",
            )

    max_recent_value: int
    try:
        max_recent_value = int(max_recent)
    except (TypeError, ValueError):
        max_recent_value = DEFAULT_MAX_RECENT
    if max_recent_value < 0:
        max_recent_value = 0
    recent_round_ids = round_ids[-max_recent_value:] if max_recent_value else []
    available = bool(round_ids)
    if not available:
        _add_limitation(
            limitations,
            "审计数据中没有可用的轮次（no rounds available），未生成时间线或变化摘要。",
        )
    limitations = limitations[:MAX_LIMITATIONS]
    timeline = [
        {
            "id": item["id"],
            "date": item["date"],
            "title": item["title"],
            "event_type": item["event_type"],
            "event_label_zh": item["event_label_zh"],
            "event_label_en": item["event_label_en"],
            "headline": item["headline"],
        }
        for item in rounds_out
    ]
    return {
        "history_version": HISTORY_VERSION,
        "available": available,
        "views_available": bool(views),
        "project_title": project_title,
        "round_count": len(rounds_out),
        "recent_round_ids": recent_round_ids,
        "rounds": rounds_out,
        "new_tables": all_new_tables,
        "timeline": timeline,
        "key_result_changes": key_result_changes,
        "initial_results": initial_results,
        "superseded_results": superseded_results,
        "question_persistence": question_spans,
        "question_and_conclusion_changes": question_and_conclusion_changes,
        "evidence_summary": evidence_summary,
        "limitations": limitations,
        "extraction": {
            "deterministic": True,
            "pattern_based": True,
            "model_calls": 0,
            "numeric_tolerance": NUMERIC_TOLERANCE,
            "parsed_table_extensions": sorted(TABLE_EXTENSIONS),
            "parsed_text_extensions": sorted(NOTE_EXTENSIONS),
            "claim_changes_omitted": claim_changes_omitted,
        },
    }


# ---------------------------------------------------------------------------
# HTML rendering


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _display_date(value: Any) -> str:
    text = str(value or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", text):
        return text[:10]
    return text


def _badge(event_type: Any, label_zh: Any, label_en: Any, *, small: bool = False) -> str:
    event = str(event_type) if str(event_type) in EVENT_LABELS else "unknown"
    suffix = _EVENT_CSS.get(event, "unknown")
    default_zh, default_en = EVENT_LABELS[event]
    zh = str(label_zh) if isinstance(label_zh, str) and label_zh.strip() else default_zh
    en = str(label_en) if isinstance(label_en, str) and label_en.strip() else default_en
    size = " rh-badge-sm" if small else ""
    return (
        f'<span class="rh-badge rh-badge-{suffix}{size}">'
        f'<span class="rh-badge-zh">{_esc(zh)}</span>'
        f'<span class="rh-badge-en" lang="en"> / {_esc(en)}</span>'
        f"</span>"
    )


def _scope_label(scope: Any) -> str:
    return _SCOPE_LABELS.get(str(scope), "无历史视图")


def _evidence_chips(round_item: Mapping[str, Any]) -> str:
    evidence = round_item.get("evidence") if isinstance(round_item.get("evidence"), Mapping) else {}
    scope = str(evidence.get("scope") or "unavailable")
    verified = int(evidence.get("verified") or 0)
    failed = int(evidence.get("failed") or 0)
    unsupported = int(evidence.get("unsupported") or 0)
    chips: list[tuple[str, str]] = []
    if scope == "historical_round":
        chips.append(("scope", "历史视图"))
        if verified:
            chips.append(("ok", f"已核验 {verified}"))
        if failed:
            chips.append(("bad", f"冲突 {failed}"))
        if unsupported:
            chips.append(("warn", f"无法核验 {unsupported}"))
        if not (verified or failed or unsupported):
            chips.append(("neutral", "尚无核验记录"))
    elif scope == "current_snapshot_fallback":
        chips.append(("warn", "当前快照回退"))
        if verified:
            chips.append(("ok", f"已核验 {verified}（当前快照，非历史）"))
        if failed:
            chips.append(("bad", f"冲突 {failed}（当前快照）"))
        if unsupported:
            chips.append(("warn", f"无法核验 {unsupported}"))
        if not (verified or failed or unsupported):
            chips.append(("neutral", "尚无核验记录"))
    elif scope == "historical_unavailable":
        chips.append(("warn", "无法核验（历史视图不可用）"))
        if unsupported:
            chips.append(("warn", f"无法核验 {unsupported}"))
    else:
        chips.append(("warn", "无法核验（未提供历史视图）"))
    rendered = "".join(
        f'<span class="rh-chip rh-chip-{_esc(tone)}">{_esc(text)}</span>'
        for tone, text in chips
    )
    return rendered


def _claim_state_short(value: Any, limit: int = 42) -> str:
    return _short_text(value, limit) if isinstance(value, str) else "—"


def _claim_change_summary(change: Mapping[str, Any]) -> str:
    before = change.get("before") if isinstance(change.get("before"), Mapping) else {}
    after = change.get("after") if isinstance(change.get("after"), Mapping) else {}
    labels = (
        ("evidence", "证据"),
        ("scope", "范围"),
        ("disposition", "处置"),
        ("maturity", "成熟度"),
    )
    parts: list[str] = []
    for key, label in labels:
        before_value = before.get(key)
        after_value = after.get(key)
        if before_value is None and after_value is None:
            continue
        if str(before_value) != str(after_value):
            parts.append(
                f"{label}：{_claim_state_short(before_value)} → {_claim_state_short(after_value)}"
            )
    if not parts:
        current = _claim_state_short(after.get("evidence") or before.get("evidence"), 24)
        parts.append("状态未变" + (f"（证据 {current}）" if current != "—" else ""))
    return "；".join(parts[:4])


_CLAIM_CHANGE_LABELS_ZH = {
    "introduced": "引入",
    "strengthened": "加强",
    "weakened": "削弱",
    "narrowed": "收窄",
    "unchanged": "未变",
    "withdrawn": "撤回",
}


def _claim_change_label(change: Any) -> str:
    key = str(change or "")
    zh = _CLAIM_CHANGE_LABELS_ZH.get(key)
    if zh:
        return f"{zh}（{key}）"
    return key or "未记录"


def _render_key_change_items(round_item: Mapping[str, Any]) -> str:
    items: list[str] = []
    event_type = str(round_item.get("event_type") or "unknown")
    view_available = round_item.get("view_available") is not False
    methods_after = round_item.get("methods_after") if isinstance(round_item.get("methods_after"), list) else []
    method_changes = round_item.get("method_changes") if isinstance(round_item.get("method_changes"), list) else []
    if method_changes:
        for change in method_changes[:3]:
            if not isinstance(change, Mapping):
                continue
            before = str(change.get("before") or "—")
            after = str(change.get("after") or "—")
            path = str(change.get("path") or "")
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-method">方法</span>'
                f'<span class="rh-method-before">{_esc(before)}</span>'
                '<span class="rh-arrow" aria-hidden="true">→</span>'
                f'<span class="rh-method-after">{_esc(after)}</span>'
                + (f' <span class="rh-source">{_esc(path)}</span>' if path else "")
                + "</li>"
            )
    elif methods_after and event_type == "baseline":
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-method">方法</span>'
            + _esc("、".join(str(method) for method in methods_after[:4]))
            + "（代码文本模式识别）</li>"
        )
    visible_specs = _visible_spec_changes(round_item)
    if visible_specs:
        for change in visible_specs[:3]:
            phrase = _spec_phrase(change)
            source_path = str(change.get("path") or "")
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-method">设定</span>'
                + _esc(phrase)
                + (f' <span class="rh-source">{_esc(source_path)}</span>' if source_path else "")
                + "</li>"
            )
        if len(visible_specs) > 3:
            items.append(
                f'<li class="rh-more">另有 {len(visible_specs) - 3} 项设定变化未逐条展示。</li>'
            )
    elif (
        event_type == "code_change"
        and not method_changes
        and round_item.get("methods_changed") is False
    ):
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-method">方法</span>未识别到方法集合变化'
            + ("（本轮代码未改动）" if round_item.get("code_changed") is False else "")
            + "。</li>"
        )
    table_changes = round_item.get("table_changes") if isinstance(round_item.get("table_changes"), list) else []
    display_table_changes = [
        change
        for change in table_changes
        if isinstance(change, Mapping) and not _is_replication_change(change)
    ]
    replication_display_changes = [
        change
        for change in table_changes
        if isinstance(change, Mapping) and _is_replication_change(change)
    ]
    new_tables = round_item.get("new_tables") if isinstance(round_item.get("new_tables"), list) else []
    initial_results = round_item.get("initial_results") if isinstance(round_item.get("initial_results"), list) else []
    if display_table_changes:
        for change in display_table_changes[:1]:
            if not isinstance(change, Mapping):
                continue
            match_note = (
                '<span class="rh-match-note">按行序匹配</span>'
                if change.get("matching") == "row_order"
                else ""
            )
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-num">数值</span>'
                f'<span class="rh-indicator">{_esc(change.get("row_key"))} · {_esc(change.get("field"))}</span>'
                f'<span class="rh-before">{_esc(change.get("before_text") or _number_text(change.get("before")))}</span>'
                '<span class="rh-arrow" aria-hidden="true">→</span>'
                f'<span class="rh-after">{_esc(change.get("after_text") or _number_text(change.get("after")))}</span>'
                f' <span class="rh-source">{_esc(change.get("path"))} · {_esc(change.get("locator"))}</span>'
                + match_note
                + "</li>"
            )
    if replication_display_changes:
        for change in replication_display_changes[:1]:
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-method">设置</span>'
                f'<span class="rh-indicator">{_esc(change.get("row_key"))} · {_esc(change.get("field"))}</span>'
                f'<span class="rh-before">{_esc(change.get("before_text") or _number_text(change.get("before")))}</span>'
                '<span class="rh-arrow" aria-hidden="true">→</span>'
                f'<span class="rh-after">{_esc(change.get("after_text") or _number_text(change.get("after")))}</span>'
                f' <span class="rh-source">{_esc(change.get("path"))} · {_esc(change.get("locator"))}</span>'
                "（重复/模拟次数，不作结果变化）</li>"
            )
    replication_code_changes = (
        round_item.get("replication_code_changes")
        if isinstance(round_item.get("replication_code_changes"), list)
        else []
    )
    for change in replication_code_changes[:1]:
        if not isinstance(change, Mapping):
            continue
        before_text = str(
            change.get("before") or change.get("similar_to_before") or "（无）"
        )
        after_text = str(
            change.get("after") or change.get("similar_to_after") or "（无）"
        )
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-method">设置</span>'
            "代码重复/模拟次数："
            f'<span class="rh-before">{_esc(_short_text(before_text, 55))}</span>'
            '<span class="rh-arrow" aria-hidden="true">→</span>'
            f'<span class="rh-after">{_esc(_short_text(after_text, 55))}</span>'
            ' <span class="rh-source">不作结果变化</span></li>'
        )
    if event_type == "baseline" and initial_results and not display_table_changes:
        for item in initial_results[:3]:
            if not isinstance(item, Mapping):
                continue
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-num">初始</span>'
                f'<span class="rh-indicator">{_esc(item.get("row_key"))} · {_esc(item.get("field"))}</span>'
                f'= <span class="rh-after">{_esc(item.get("value_text") or _number_text(item.get("value")))}</span>'
                f' <span class="rh-source">{_esc(item.get("path"))} · {_esc(item.get("locator"))}</span></li>'
            )
    if new_tables:
        for table in new_tables[:1]:
            if not isinstance(table, Mapping):
                continue
            values = table.get("initial_values") if isinstance(table.get("initial_values"), list) else []
            first = values[0] if values and isinstance(values[0], Mapping) else None
            if first is not None:
                value_html = (
                    f'<span class="rh-indicator">{_esc(first.get("row_key"))} · {_esc(first.get("field"))}</span>'
                    f' = <span class="rh-after">{_esc(first.get("value_text") or _number_text(first.get("value")))}</span>'
                    f' <span class="rh-source">{_esc(first.get("locator"))}</span>'
                )
            else:
                value_html = f'<span class="rh-source">{_esc(table.get("summary"))}</span>'
            rows = table.get("rows")
            size_note = f"（{_esc(rows)} 行）" if rows is not None else ""
            items.append(
                '<li><span class="rh-change-kind rh-change-kind-num">新增表</span>'
                f'<span class="rh-indicator">{_esc(table.get("path"))}</span>{size_note} '
                + value_html
                + "</li>"
            )
    rollback_targets = [
        item
        for item in (round_item.get("rollback_targets") or [])
        if isinstance(item, Mapping)
    ]
    if rollback_targets:
        target_bits: list[str] = []
        for target in rollback_targets[:3]:
            target_round = target.get("round_id")
            details: list[str] = []
            if target.get("methods_return") and target.get("methods"):
                details.append(
                    "方法 "
                    + "、".join(str(method) for method in (target.get("methods") or [])[:2])
                    + " 相同"
                )
            matched_count = int(target.get("matched_value_count") or 0)
            if matched_count:
                details.append(f"{matched_count} 项数值相同")
            if not details:
                details.append("方法/数值匹配")
            target_bits.append(
                f'第 <a href="#round-{_esc(target_round)}">{_esc(target_round)}</a> 轮'
                f'（{_esc("、".join(details))}）'
            )
        sample_html = ""
        for target in rollback_targets:
            values = (
                target.get("matched_values")
                if isinstance(target.get("matched_values"), list)
                else []
            )
            if values and isinstance(values[0], Mapping):
                value = values[0]
                sample_html = (
                    ' <span class="rh-source">例如 '
                    f'{_esc(value.get("row_key"))} · {_esc(value.get("field"))} = '
                    f'<span class="rh-after">{_esc(value.get("value_text") or _number_text(value.get("value")))}</span>'
                    f'（第 {_esc(target.get("round_id"))} 轮 {_esc(value.get("target_locator"))}）</span>'
                )
                break
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-history">回退</span>'
            f'<span class="rh-indicator">回退候选</span>：与更早的 {"、".join(target_bits)} 匹配，'
            "疑似回到该轮状态（候选，需核对原文）。"
            f"{sample_html}</li>"
        )
    repeated_attempts = [
        item
        for item in (round_item.get("repeated_attempts") or [])
        if isinstance(item, Mapping)
    ]
    for attempt in repeated_attempts[:2]:
        target_round = attempt.get("round_id")
        methods_text = "、".join(
            str(method) for method in (attempt.get("methods") or [])[:3]
        )
        difference = (
            attempt.get("result_difference")
            if isinstance(attempt.get("result_difference"), Mapping)
            else {}
        )
        status_label = (
            "结果不同"
            if difference.get("status") == "different"
            else "结果不可比"
        )
        example_html = ""
        examples = (
            difference.get("examples")
            if isinstance(difference.get("examples"), list)
            else []
        )
        if examples and isinstance(examples[0], Mapping):
            example = examples[0]
            example_html = (
                ' 例如 <span class="rh-indicator">'
                f'{_esc(example.get("row_key"))} · {_esc(example.get("field"))}</span> '
                f'<span class="rh-before">{_esc(example.get("target_value_text") or _number_text(example.get("target_value")))}</span>'
                '<span class="rh-arrow" aria-hidden="true">→</span>'
                f'<span class="rh-after">{_esc(example.get("current_value_text") or _number_text(example.get("current_value")))}</span>'
                f' <span class="rh-source">第 {_esc(example.get("target_round_id"))} 轮 '
                f'{_esc(example.get("target_locator"))} → 本轮 {_esc(example.get("current_locator"))}</span>'
            )
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-history">重复</span>'
            f'<span class="rh-indicator">重复尝试候选</span>：与第 '
            f'<a href="#round-{_esc(target_round)}">{_esc(target_round)}</a> 轮'
            f'方法 {_esc(methods_text)} 相同，但{_esc(status_label)}。'
            f"{example_html}（候选，需核对原文）</li>"
        )
    if len(repeated_attempts) > 2:
        items.append(
            f'<li class="rh-more">另有 {len(repeated_attempts) - 2} 个重复尝试候选见下方对照表。</li>'
        )
    superseded_results = [
        item
        for item in (round_item.get("superseded_results") or [])
        if isinstance(item, Mapping)
    ]
    for record in superseded_results[:2]:
        context_parts: list[str] = []
        previous_change = record.get("previous_change_round_id")
        if previous_change:
            context_parts.append(
                f'替代第 <a href="#round-{_esc(previous_change)}">{_esc(previous_change)}</a> 轮结果'
            )
        else:
            context_parts.append("链中首次变化")
        if record.get("superseded"):
            next_round = record.get("superseded_by_round_id")
            context_parts.append(
                f'本轮值后续又被第 <a href="#round-{_esc(next_round)}">{_esc(next_round)}</a> 轮'
                f'更新为 <span class="rh-after">{_esc(_number_text(record.get("superseded_by_value")))}</span>'
            )
        else:
            context_parts.append("本轮值尚未被后续轮次更新")
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-history">替代</span>'
            f'<span class="rh-indicator">{_esc(record.get("row_key"))} · {_esc(record.get("field"))}</span> '
            f'<span class="rh-before">{_esc(record.get("previous_text"))}</span>'
            '<span class="rh-arrow" aria-hidden="true">→</span>'
            f'<span class="rh-after">{_esc(record.get("current_text"))}</span>'
            f' <span class="rh-source">{_esc(record.get("path"))} · {_esc(record.get("current_locator"))}</span>'
            f'；{"；".join(context_parts)}（链第 {_esc(record.get("change_index"))}/'
            f'{_esc(record.get("change_count"))} 步）</li>'
        )
    if len(superseded_results) > 2:
        items.append(
            f'<li class="rh-more">另有 {len(superseded_results) - 2} 条结果替代记录见下方对照表。</li>'
        )
    persistence = round_item.get("question_persistence")
    if isinstance(persistence, Mapping):
        persistence_parts: list[str] = []
        if persistence.get("methods_changed"):
            persistence_parts.append("方法/设定变化")
        if persistence.get("results_changed"):
            persistence_parts.append("结果变化")
        change_text = "、".join(persistence_parts) or "方法/结果变化"
        title = _short_text(persistence.get("question_title") or "", 40)
        title_html = f"（{_esc(title)}）" if title else ""
        excerpt = _short_text(
            persistence.get("question_excerpt")
            or persistence.get("question_title")
            or "",
            70,
        )
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-question">持续</span>'
            f'<span class="rh-indicator">问题/假设持续</span>：自第 '
            f'{_esc(persistence.get("stable_since_round_id"))} 轮起文字保持稳定'
            f'（{_esc(persistence.get("stable_round_count"))} 轮）；期间{_esc(change_text)}'
            f"{title_html}（文字候选，不代表判断未变）。"
            f'<span class="rh-excerpt">“{_esc(excerpt)}”</span> '
            f'<span class="rh-source">{_esc(persistence.get("question_path"))} · '
            f'{_esc(persistence.get("question_locator"))}</span></li>'
        )
    notes_changed = round_item.get("notes_changed") if isinstance(round_item.get("notes_changed"), list) else []
    for note in notes_changed[:1]:
        if not isinstance(note, Mapping):
            continue
        section = str(note.get("section") or "").strip()
        section_note = f' <span class="rh-section-note">§ {_esc(section)}</span>' if section else ""
        items.append(
            '<li class="rh-note-item"><span class="rh-change-kind rh-change-kind-note">文字</span>'
            f'<span class="rh-excerpt">“{_esc(_short_text(note.get("excerpt") or "", 110))}”</span>{section_note}'
            f' <span class="rh-source">{_esc(note.get("path"))}:{_esc(note.get("line"))}</span></li>'
        )
    execution = round_item.get("execution_evidence") if isinstance(round_item.get("execution_evidence"), Mapping) else {}
    if execution.get("found"):
        items.append(
            '<li><span class="rh-change-kind rh-change-kind-exec">运行</span>发现运行类文件改动：'
            + _esc("、".join(str(path) for path in execution.get("paths") or []))
            + "（只提示存在运行记录，不能证明结果由当前代码生成）。</li>"
        )
    if not items:
        if not view_available:
            items.append('<li class="rh-empty-line">历史视图不可用，未做前后比较。</li>')
        else:
            items.append('<li class="rh-empty-line">本轮没有可列出的关键变化。</li>')
    return "".join(items)


def _render_card_details(
    round_item: Mapping[str, Any], title: str, title_source: Any
) -> str:
    """Closed-by-default details: files, claim labels, model title, short caveats."""
    lines: list[str] = []
    files_added = round_item.get("files_added") if isinstance(round_item.get("files_added"), list) else []
    files_modified = round_item.get("files_modified") if isinstance(round_item.get("files_modified"), list) else []
    files_removed = round_item.get("files_removed") if isinstance(round_item.get("files_removed"), list) else []
    files_renamed = round_item.get("files_renamed") if isinstance(round_item.get("files_renamed"), list) else []
    if files_added or files_modified or files_removed or files_renamed:
        parts = []
        for label, values in (
            ("新增", files_added),
            ("修改", files_modified),
            ("删除", files_removed),
            ("重命名", files_renamed),
        ):
            if values:
                parts.append(f"{label} {len(values)}")
        paths = [str(path) for path in (files_added + files_modified + files_removed)[:4]]
        if files_renamed:
            for rename in files_renamed[:2]:
                if isinstance(rename, Mapping):
                    paths.append(f"{rename.get('from')} → {rename.get('to')}")
        path_note = "、".join(paths)
        if len(files_added) + len(files_modified) + len(files_removed) > len(paths):
            path_note += " 等"
        lines.append(
            '<li><span class="rh-detail-label">文件</span>'
            + _esc("、".join(parts))
            + (f"：{_esc(path_note)}" if path_note else "")
            + "</li>"
        )
    code_stats = round_item.get("code_stats") if isinstance(round_item.get("code_stats"), Mapping) else {}
    if code_stats.get("source") in ("observations", "computed_from_views") and (
        isinstance(code_stats.get("added"), int)
        or isinstance(code_stats.get("removed"), int)
    ):
        added = code_stats.get("added") if isinstance(code_stats.get("added"), int) else "?"
        removed = code_stats.get("removed") if isinstance(code_stats.get("removed"), int) else "?"
        scope = "代码/配置" if code_stats.get("scope") == "code_and_config" else "代码"
        lines.append(
            f'<li><span class="rh-detail-label">行数</span>{_esc(scope)} +{_esc(added)} / −{_esc(removed)} 行'
            "（观测层统计，仅作规模参考）。</li>"
        )
    method_changes = round_item.get("method_changes") if isinstance(round_item.get("method_changes"), list) else []
    for change in method_changes[:2]:
        if not isinstance(change, Mapping):
            continue
        before_cmd = str(change.get("command_before") or "（无）")
        after_cmd = str(change.get("command_after") or "（无）")
        lines.append(
            '<li><span class="rh-detail-label">方法证据</span>'
            f"<code>{_esc(before_cmd)}</code> → <code>{_esc(after_cmd)}</code></li>"
        )
    specification_changes = (
        round_item.get("specification_changes")
        if isinstance(round_item.get("specification_changes"), list)
        else []
    )
    for change in specification_changes[:3]:
        if not isinstance(change, Mapping):
            continue
        before_text = change.get("before") or "（无）"
        after_text = change.get("after") or "（无）"
        lines.append(
            '<li><span class="rh-detail-label">设定候选</span>'
            f"<code>{_esc(before_text)}</code> → <code>{_esc(after_text)}</code>"
            "（文本模式识别，可能不代表实际拟合设定）。</li>"
        )
    notes_changed = round_item.get("notes_changed") if isinstance(round_item.get("notes_changed"), list) else []
    for note in notes_changed[1:3]:
        if not isinstance(note, Mapping):
            continue
        lines.append(
            '<li><span class="rh-detail-label">更多文字</span>'
            f"“{_esc(note.get('excerpt'))}” "
            f'<span class="rh-source">{_esc(note.get("path"))}:{_esc(note.get("line"))}</span></li>'
        )
    claim_changes = round_item.get("claim_changes") if isinstance(round_item.get("claim_changes"), list) else []
    if claim_changes:
        claim_bits = []
        for change in claim_changes[:4]:
            if isinstance(change, Mapping):
                claim_bits.append(
                    f"{change.get('claim_id') or '?'} {_claim_change_label(change.get('change'))}"
                )
        lines.append(
            '<li><span class="rh-detail-label">主张</span>审计记录 '
            + _esc(f"{len(claim_changes)} 条主张变化（模型解读）")
            + (f"：{_esc('；'.join(claim_bits))}" if claim_bits else "")
            + "。详见「研究问题与结论演化」。</li>"
        )
    uncertainty_details = round_item.get("uncertainty_details") if isinstance(round_item.get("uncertainty_details"), list) else []
    for detail in uncertainty_details[:4]:
        if isinstance(detail, str) and detail.strip():
            lines.append(
                f'<li><span class="rh-detail-label">本轮限制</span>{_esc(detail)}</li>'
            )
    if title_source == "audit":
        lines.append(
            '<li><span class="rh-model-tag">模型解读</span>'
            '<span class="rh-detail-label">审计标题</span> '
            + _esc(title)
            + "</li>"
        )
    elif title_source == "commit":
        lines.append(
            '<li><span class="rh-detail-label">提交说明</span>' + _esc(title) + "</li>"
        )
    if not lines:
        return ""
    return (
        '<details class="rh-card-details">'
        "<summary>更多细节 <span class=\"rh-details-hint\">文件、审计标题与限制</span></summary>"
        f'<ul class="rh-detail-list">{"".join(lines)}</ul>'
        "</details>"
    )


def _render_recent_cards(recent: Sequence[Mapping[str, Any]]) -> str:
    cards: list[str] = []
    for item in recent:
        rid = item.get("id")
        event_type = item.get("event_type")
        title = item.get("title") or f"第 {rid} 轮"
        title_source = item.get("title_source")
        narrative = item.get("narrative") if isinstance(item.get("narrative"), list) else []
        narrative_text = " ".join(
            sentence.strip()
            for sentence in narrative[:4]
            if isinstance(sentence, str) and sentence.strip()
        ) or "暂无确定性叙述。"
        uncertainty_summary = item.get("uncertainty_summary")
        if not isinstance(uncertainty_summary, str) or not uncertainty_summary.strip():
            uncertainty_summary = "尚无执行记录；代码/结果变化不能证明已运行。"
        headline = item.get("headline") or f"第 {rid} 轮"
        date_text = _display_date(item.get("date")) or "日期未知"
        commit_text = str(item.get("commit") or "")
        commit_html = f'<span class="rh-commit">提交 <code>{_esc(commit_text)}</code></span>' if commit_text else ""
        details_html = _render_card_details(item, title, title_source)
        cards.append(
            f'<article class="rh-card rh-tone-{_esc(_EVENT_CSS.get(str(event_type), "unknown"))}" '
            f'id="rh-card-{_esc(rid)}">'
            '<header class="rh-card-head">'
            '<div class="rh-card-kicker">'
            f'<span class="rh-round-no">第 {_esc(rid)} 轮</span>'
            f'<span class="rh-date">{_esc(date_text)}</span>'
            f"{commit_html}"
            f"{_badge(event_type, item.get('event_label_zh'), item.get('event_label_en'), small=True)}"
            "</div>"
            f'<h3 class="rh-card-title">{_esc(headline)}</h3>'
            "</header>"
            f'<p class="rh-narrative">{_esc(narrative_text)}</p>'
            '<div class="rh-card-grid">'
            '<section class="rh-keychanges" aria-label="关键变化">'
            "<h4>关键变化</h4>"
            f'<ul class="rh-changes">{_render_key_change_items(item)}</ul>'
            f"{details_html}"
            "</section>"
            '<aside class="rh-card-side" aria-label="尚无法确认">'
            '<p class="rh-uncertainty-line">'
            '<span class="rh-uncertainty-label">尚无法确认</span>'
            f"{_esc(uncertainty_summary)}</p>"
            f'<div class="rh-chips">{_evidence_chips(item)}</div>'
            '<div class="rh-links">'
            f'<a href="#round-{_esc(rid)}">审计轮次详情</a>'
            '<a href="#claims">审计主张</a>'
            '<a href="#verification">证据核验</a>'
            "</div>"
            "</aside>"
            "</div>"
            "</article>"
        )
    return "".join(cards)


def _render_timeline(rounds: Sequence[Mapping[str, Any]]) -> str:
    rows: list[str] = []
    for item in rounds:
        rid = item.get("id")
        date_text = _display_date(item.get("date")) or "—"
        rows.append(
            '<tr class="rh-tl-row">'
            f'<td class="rh-tl-id"><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
            f'<td class="rh-tl-date">{_esc(date_text)}</td>'
            f'<td class="rh-tl-event">{_badge(item.get("event_type"), item.get("event_label_zh"), item.get("event_label_en"), small=True)}</td>'
            f'<td class="rh-tl-headline">{_esc(item.get("headline"))}</td>'
            "</tr>"
        )
    body = "".join(rows) or '<tr><td colspan="4">暂无轮次。</td></tr>'
    return (
        '<div class="rh-table-wrap">'
        '<table class="rh-timeline">'
        "<caption>全部轮次的确定性摘要；点击轮次可跳到审计详情。</caption>"
        "<thead><tr><th scope=\"col\">轮次</th><th scope=\"col\">日期</th>"
        "<th scope=\"col\">事件</th><th scope=\"col\">一句话摘要</th></tr></thead>"
        f"<tbody>{body}</tbody>"
        "</table>"
        "</div>"
    )


def _render_key_results(
    key_changes: Sequence[Mapping[str, Any]],
    initial_results: Sequence[Mapping[str, Any]],
    new_tables: Sequence[Mapping[str, Any]] = (),
) -> str:
    parts: list[str] = []
    if key_changes:
        rows: list[str] = []
        for item in key_changes[:MAX_KEY_RESULT_CHANGES]:
            match_note = (
                ' <span class="rh-match-note">按行序匹配</span>'
                if item.get("matching") == "row_order"
                else ""
            )
            rows.append(
                "<tr>"
                f'<td><a href="#round-{_esc(item.get("round_id"))}">第 {_esc(item.get("round_id"))} 轮</a></td>'
                f'<td><span class="rh-indicator">{_esc(item.get("row_key"))} · {_esc(item.get("field"))}</span>{match_note}</td>'
                f'<td class="rh-value-change"><span class="rh-before">{_esc(item.get("before_text") or _number_text(item.get("before")))}</span>'
                '<span class="rh-arrow" aria-hidden="true">→</span>'
                f'<span class="rh-after">{_esc(item.get("after_text") or _number_text(item.get("after")))}</span></td>'
                f'<td class="rh-source"><code>{_esc(item.get("path"))}</code> · {_esc(item.get("locator"))}'
                + (
                    f' <span class="rh-prev-note">对比第 {_esc(item.get("previous_round_id"))} 轮</span>'
                    if item.get("previous_round_id")
                    else ""
                )
                + "</td></tr>"
            )
        parts.append(
            '<div class="rh-table-wrap">'
            '<table class="rh-key-table">'
            "<caption>按结果/系数表优先选取，最多 12 条跨轮数值变化；仅比较相邻且均可用的历史视图。</caption>"
            '<thead><tr><th scope="col">轮次</th><th scope="col">指标</th>'
            '<th scope="col">变化</th><th scope="col">来源（路径 · 定位）</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody>"
            "</table>"
            "</div>"
        )
    elif not new_tables:
        parts.append('<p class="rh-muted">未提取到跨轮数值变化。</p>')
    if new_tables:
        table_rows: list[str] = []
        for table in new_tables[:MAX_TOTAL_NEW_TABLES]:
            if not isinstance(table, Mapping):
                continue
            rid = table.get("round_id")
            values = table.get("initial_values") if isinstance(table.get("initial_values"), list) else []
            value_parts: list[str] = []
            for value in values[:3]:
                if not isinstance(value, Mapping):
                    continue
                value_parts.append(
                    f'<span class="rh-indicator">{_esc(value.get("row_key"))} · {_esc(value.get("field"))}</span>'
                    f' = <span class="rh-after">{_esc(value.get("value_text") or _number_text(value.get("value")))}</span>'
                    f' <span class="rh-source">{_esc(value.get("locator"))}</span>'
                )
            if value_parts:
                values_html = "<br />".join(value_parts)
                if len(values) > 3:
                    values_html += f'<br /><span class="rh-more">另有 {len(values) - 3} 个首次数值</span>'
            else:
                values_html = _esc(table.get("summary") or "未提取到数值")
            rows_count = table.get("rows")
            columns_count = table.get("columns")
            size = (
                f"{_esc(rows_count)} 行 × {_esc(columns_count)} 列"
                if rows_count is not None and columns_count is not None
                else "未能解析"
            )
            table_rows.append(
                "<tr>"
                f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
                f'<td><code>{_esc(table.get("path"))}</code><div class="rh-prev-note">{size}</div></td>'
                f'<td>{values_html}</td>'
                f'<td class="rh-source">{_esc(_short_text(table.get("summary") or "", 120))}</td>'
                "</tr>"
            )
        parts.append(
            '<h4 class="rh-subhead">新增结果表（首次数值）</h4>'
            '<div class="rh-table-wrap">'
            '<table class="rh-newtable">'
            "<caption>本轮新出现的 CSV/TSV/XLSX/XLSM/DTA 结果表；数值是文件中的首次数值（无上一轮可比），"
            "不能证明由本轮代码生成。</caption>"
            '<thead><tr><th scope="col">轮次</th><th scope="col">新增结果表</th>'
            '<th scope="col">首次数值</th><th scope="col">摘要</th></tr></thead>'
            f"<tbody>{''.join(table_rows)}</tbody>"
            "</table>"
            "</div>"
        )
    if initial_results:
        items = "".join(
            '<li>'
            f'<span class="rh-indicator">{_esc(item.get("row_key"))} · {_esc(item.get("field"))}</span>'
            f' = <span class="rh-init-value">{_esc(item.get("value_text") or _number_text(item.get("value")))}</span>'
            f' <span class="rh-source"><code>{_esc(item.get("path"))}</code> · {_esc(item.get("locator"))}</span>'
            "</li>"
            for item in initial_results[:MAX_INITIAL_RESULTS]
        )
        parts.append(
            '<details class="rh-details">'
            f"<summary>基线初始结果（{len(initial_results)} 项，来自首轮历史视图）</summary>"
            f'<ul class="rh-init-list">{items}</ul>'
            "</details>"
        )
    return "".join(parts)


def _render_history_depth_section(history: Mapping[str, Any]) -> str:
    """Render earlier-round rollback, repeated attempts, supersession and persistence."""
    raw_rounds = history.get("rounds") if isinstance(history.get("rounds"), list) else []
    rounds = [item for item in raw_rounds if isinstance(item, Mapping)]
    raw_superseded = (
        history.get("superseded_results")
        if isinstance(history.get("superseded_results"), list)
        else []
    )
    superseded = [item for item in raw_superseded if isinstance(item, Mapping)]
    if not superseded:
        for round_item in rounds:
            per_round = (
                round_item.get("superseded_results")
                if isinstance(round_item.get("superseded_results"), list)
                else []
            )
            for record in per_round:
                if isinstance(record, Mapping):
                    superseded.append(record)
    raw_spans = (
        history.get("question_persistence")
        if isinstance(history.get("question_persistence"), list)
        else []
    )
    spans = [item for item in raw_spans if isinstance(item, Mapping)]
    if not spans:
        latest_by_start: dict[str, Mapping[str, Any]] = {}
        for round_item in rounds:
            persistence = round_item.get("question_persistence")
            if isinstance(persistence, Mapping):
                latest_by_start[str(persistence.get("stable_since_round_id") or "")] = (
                    persistence
                )
        spans = list(latest_by_start.values())

    truncated_bits: list[str] = []

    # --- rollback targets -------------------------------------------------
    rollback_rows: list[str] = []
    for round_item in rounds:
        targets = [
            target
            for target in (round_item.get("rollback_targets") or [])
            if isinstance(target, Mapping)
        ]
        if not targets:
            continue
        rid = round_item.get("id")
        target_bits: list[str] = []
        matched_items: list[str] = []
        for target in targets:
            target_round = target.get("round_id")
            details: list[str] = []
            if target.get("methods_match") and target.get("methods"):
                methods_text = "、".join(
                    str(method) for method in (target.get("methods") or [])[:3]
                )
                details.append(
                    "方法 "
                    + methods_text
                    + (" 回退" if target.get("methods_return") else " 相同")
                )
            matched_count = int(target.get("matched_value_count") or 0)
            if matched_count:
                details.append(f"数值回退 {matched_count} 项")
            if not details:
                details.append("方法/数值匹配")
            baseline_note = (
                ' <span class="rh-prev-note">基线</span>'
                if target.get("is_baseline")
                else ""
            )
            target_bits.append(
                f'<a href="#round-{_esc(target_round)}">第 {_esc(target_round)} 轮</a>'
                f"{baseline_note}：{_esc('、'.join(details))}"
            )
            values = (
                target.get("matched_values")
                if isinstance(target.get("matched_values"), list)
                else []
            )
            for value in values[:2]:
                if not isinstance(value, Mapping):
                    continue
                matched_items.append(
                    '<li><span class="rh-indicator">'
                    f'{_esc(value.get("row_key"))} · {_esc(value.get("field"))}</span> = '
                    f'<span class="rh-after">{_esc(value.get("value_text") or _number_text(value.get("value")))}</span>'
                    f' <span class="rh-source">本轮 {_esc(value.get("current_locator"))}；'
                    f'第 {_esc(target_round)} 轮 {_esc(value.get("target_locator"))}</span></li>'
                )
            if target.get("matched_values_truncated"):
                truncated_bits.append("回退匹配数值")
                matched_items.append(
                    f'<li class="rh-more">第 {_esc(target_round)} 轮另有匹配数值未逐条展示'
                    f"（共 {matched_count} 项）。</li>"
                )
            if target.get("method_basis_truncated"):
                truncated_bits.append("回退方法依据")
        matched_html = (
            f'<ul class="rh-mini-list">{"".join(matched_items)}</ul>'
            if matched_items
            else '<span class="rh-muted-inline">仅方法集合匹配，未提取到数值回退</span>'
        )
        rollback_rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a>'
            f'<div class="rh-prev-note">{_esc(round_item.get("event_label_zh") or "")}</div></td>'
            f'<td>{"<br />".join(target_bits)}</td>'
            f"<td>{matched_html}</td>"
            '<td class="rh-source">候选；不证明研究意图回退或结论/笔记同步回退，需核对原文。</td>'
            "</tr>"
        )
    parts: list[str] = ['<h4 class="rh-subhead">回退候选（任意更早轮次）</h4>']
    if rollback_rows:
        parts.append(
            '<div class="rh-table-wrap"><table class="rh-depth-table">'
            "<caption>本轮方法集合或数值回到更早轮次（不限于第 01 轮）；按目标轮次从早到晚最多展示 "
            f"{MAX_ROLLBACK_TARGETS} 个；每个目标最多展示 {MAX_TARGET_MATCHED_VALUES} 个匹配数值。"
            "回退候选不是动作发生或结论回退的证明。</caption>"
            '<thead><tr><th scope="col">轮次</th><th scope="col">更早目标轮次</th>'
            '<th scope="col">回退到目标的数值</th><th scope="col">匹配依据与边界</th></tr></thead>'
            f"<tbody>{''.join(rollback_rows)}</tbody></table></div>"
        )
    else:
        parts.append(
            '<p class="rh-muted">未检测到方法或数值回到更早轮次的候选。</p>'
        )

    # --- repeated attempts ------------------------------------------------
    repeated_rows: list[str] = []
    for round_item in rounds:
        attempts = [
            attempt
            for attempt in (round_item.get("repeated_attempts") or [])
            if isinstance(attempt, Mapping)
        ]
        rid = round_item.get("id")
        for attempt in attempts:
            target_round = attempt.get("round_id")
            methods_text = "、".join(
                str(method) for method in (attempt.get("methods") or [])[:4]
            )
            basis_items: list[str] = []
            for basis in attempt.get("method_basis") or []:
                if not isinstance(basis, Mapping):
                    continue
                refs: list[str] = []
                current = basis.get("current")
                target = basis.get("target")
                if isinstance(current, Mapping):
                    refs.append(
                        f'本轮 <code>{_esc(current.get("path"))}</code> · '
                        f'{_esc(current.get("locator"))}'
                    )
                if isinstance(target, Mapping):
                    refs.append(
                        f'第 {_esc(target_round)} 轮 <code>{_esc(target.get("path"))}</code> · '
                        f'{_esc(target.get("locator"))}'
                    )
                basis_items.append(
                    f'<li><strong>{_esc(basis.get("method"))}</strong>：{"；".join(refs)}</li>'
                )
            basis_html = (
                f'<ul class="rh-mini-list">{"".join(basis_items)}</ul>'
                if basis_items
                else '<span class="rh-muted-inline">未记录代码定位</span>'
            )
            if attempt.get("method_basis_truncated"):
                truncated_bits.append("重复尝试方法依据")
                basis_html += '<div class="rh-prev-note">方法集合多于 4 项，仅展示前 4 项依据。</div>'
            difference = (
                attempt.get("result_difference")
                if isinstance(attempt.get("result_difference"), Mapping)
                else {}
            )
            status = str(difference.get("status") or "")
            status_label = "结果不同" if status == "different" else "结果不可比"
            status_class = "rh-status-diff" if status == "different" else "rh-status-incomp"
            examples_html_items: list[str] = []
            examples = (
                difference.get("examples")
                if isinstance(difference.get("examples"), list)
                else []
            )
            for example in examples:
                if not isinstance(example, Mapping):
                    continue
                examples_html_items.append(
                    '<li><span class="rh-indicator">'
                    f'{_esc(example.get("row_key"))} · {_esc(example.get("field"))}</span> '
                    f'<span class="rh-before">{_esc(example.get("target_value_text") or _number_text(example.get("target_value")))}</span>'
                    '<span class="rh-arrow" aria-hidden="true">→</span>'
                    f'<span class="rh-after">{_esc(example.get("current_value_text") or _number_text(example.get("current_value")))}</span>'
                    f' <span class="rh-source">第 {_esc(target_round)} 轮 '
                    f'{_esc(example.get("target_locator"))} → 本轮 '
                    f'{_esc(example.get("current_locator"))}</span></li>'
                )
            if difference.get("examples_truncated"):
                truncated_bits.append("重复尝试结果样例")
                examples_html_items.append(
                    f'<li class="rh-more">另有结果差异样例未逐条展示'
                    f'（共 {_esc(difference.get("different_value_count"))} 项不同）。</li>'
                )
            examples_html = (
                f'<ul class="rh-mini-list">{"".join(examples_html_items)}</ul>'
                if examples_html_items
                else ""
            )
            risk_html = (
                '<div class="rh-prev-note">含按行序匹配，存在错配风险。</div>'
                if difference.get("matching_risk")
                else ""
            )
            repeated_rows.append(
                "<tr>"
                f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
                f'<td><a href="#round-{_esc(target_round)}">第 {_esc(target_round)} 轮</a>'
                f'<div class="rh-prev-note">早 {_esc(attempt.get("distance"))} 轮</div></td>'
                f'<td><strong>{_esc(methods_text)}</strong>{basis_html}</td>'
                f'<td><span class="rh-status {status_class}">{_esc(status_label)}</span> '
                f'{_esc(difference.get("summary") or "")}{examples_html}{risk_html}'
                '<div class="rh-prev-note">候选，需核对原文；不等同重复劳动或错误。</div></td>'
                "</tr>"
            )
    parts.append('<h4 class="rh-subhead">重复尝试候选</h4>')
    if repeated_rows:
        parts.append(
            '<div class="rh-table-wrap"><table class="rh-depth-table">'
            "<caption>本轮方法集合相对上一轮改变，并回到更早非相邻轮次的同一非空方法集合，"
            "而数值结果不同或不可比；连续使用同一方法不会列为重复尝试，结果相同者按回退候选记录。"
            f"每个回退目标最多展示 {MAX_REPEATED_VALUE_SAMPLES} 个结果差异样例。</caption>"
            '<thead><tr><th scope="col">轮次</th><th scope="col">更早轮次</th>'
            '<th scope="col">方法依据（本轮 ↔ 目标）</th>'
            '<th scope="col">结果差异概况</th></tr></thead>'
            f"<tbody>{''.join(repeated_rows)}</tbody></table></div>"
        )
    else:
        parts.append(
            '<p class="rh-muted">未检测到重复尝试候选；连续使用同一方法不会被列为重复尝试。</p>'
        )

    # --- superseded chains ------------------------------------------------
    superseded_rows: list[str] = []
    for record in superseded[:MAX_SUPERSEDED_RESULTS]:
        rid = record.get("round_id")
        path = str(record.get("path") or "")
        row_key = str(record.get("row_key") or "")
        field = str(record.get("field") or "")
        context_bits: list[str] = []
        previous_change = record.get("previous_change_round_id")
        if previous_change:
            context_bits.append(
                f'此前变化轮 <a href="#round-{_esc(previous_change)}">第 {_esc(previous_change)} 轮</a>'
            )
        else:
            context_bits.append("此前变化轮无（链首）")
        context_bits.append(
            f'链第 {_esc(record.get("change_index"))}/{_esc(record.get("change_count"))} 步'
        )
        if record.get("superseded"):
            next_round = record.get("superseded_by_round_id")
            context_bits.append(
                f'本轮值被 <a href="#round-{_esc(next_round)}">第 {_esc(next_round)} 轮</a>'
                f' 更新为 <span class="rh-after">{_esc(_number_text(record.get("superseded_by_value")))}</span>（已替代）'
            )
        else:
            context_bits.append("本轮值尚未被后续轮次替代")
        if record.get("chain_truncated"):
            truncated_bits.append("结果替代链步骤")
            context_bits.append(
                f'更早 {_esc(record.get("omitted_change_count"))} 步未保存（链截断）'
            )
        locator_bits = [
            f'本轮 <code>{_esc(path)}</code> · {_esc(record.get("current_locator"))}'
        ]
        if record.get("previous_round_id"):
            locator_bits.append(
                f'第 {_esc(record.get("previous_round_id"))} 轮 · '
                f'{_esc(record.get("previous_locator"))}'
            )
        matching_note = (
            ' <span class="rh-match-note">按行序匹配</span>'
            if record.get("matching") == "row_order"
            else ""
        )
        superseded_rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
            f'<td><span class="rh-indicator">{_esc(row_key)} · {_esc(field)}</span>'
            f'<div class="rh-prev-note"><code>{_esc(path)}</code></div></td>'
            '<td class="rh-value-change">'
            f'<span class="rh-before">{_esc(record.get("previous_text"))}</span>'
            '<span class="rh-arrow" aria-hidden="true">→</span>'
            f'<span class="rh-after">{_esc(record.get("current_text"))}</span>{matching_note}</td>'
            f'<td>{"；".join(context_bits)}</td>'
            f'<td class="rh-source">{"；".join(locator_bits)}</td>'
            "</tr>"
        )
    parts.append('<h4 class="rh-subhead">结果替代链（同一表/行键/字段的多轮数值变化）</h4>')
    if superseded_rows:
        parts.append(
            '<div class="rh-table-wrap"><table class="rh-depth-table">'
            "<caption>同一表/行键/字段在相邻历史视图比较中至少发生两次数值变化时，按轮次串联；"
            "排除重复/模拟次数字段，包含样本字段；按行序匹配的链可能错配；"
            "数值被后续更新不等于研究结论被替代。</caption>"
            '<thead><tr><th scope="col">变化轮次</th><th scope="col">指标</th>'
            '<th scope="col">此前值 → 当前值</th>'
            '<th scope="col">链式上下文（此前变化轮 / 是否被更新值替代）</th>'
            '<th scope="col">证据定位</th></tr></thead>'
            f"<tbody>{''.join(superseded_rows)}</tbody></table></div>"
        )
    else:
        parts.append(
            '<p class="rh-muted">未检测到多轮链式数值变化（同一字段至少两次变化）的结果替代记录。</p>'
        )

    # --- question persistence --------------------------------------------
    persistence_rows: list[str] = []
    for span in spans:
        start_round = span.get("stable_since_round_id")
        through_round = span.get("stable_through_round_id")
        title = _short_text(span.get("question_title") or "", 80)
        excerpt = _short_text(
            span.get("question_excerpt")
            or span.get("question_title")
            or "",
            120,
        )
        text_bits: list[str] = []
        if title:
            text_bits.append(f'<div class="rh-indicator">{_esc(title)}</div>')
        if excerpt and excerpt != title:
            text_bits.append(f'<div class="rh-excerpt">“{_esc(excerpt)}”</div>')
        if not text_bits:
            text_bits.append('<span class="rh-muted-inline">未提取到问题文字</span>')

        def round_links(values: Any) -> str:
            if not isinstance(values, list):
                return ""
            return "、".join(
                f'<a href="#round-{_esc(str(rid))}">第 {_esc(str(rid))} 轮</a>'
                for rid in values
            )

        change_bits: list[str] = []
        if round_links(span.get("method_change_round_ids")):
            change_bits.append(
                "方法：" + round_links(span.get("method_change_round_ids"))
            )
        if round_links(span.get("specification_change_round_ids")):
            change_bits.append(
                "设定：" + round_links(span.get("specification_change_round_ids"))
            )
        if round_links(span.get("result_change_round_ids")):
            change_bits.append(
                "结果：" + round_links(span.get("result_change_round_ids"))
            )
        change_html = (
            "<br />".join(change_bits)
            if change_bits
            else '<span class="rh-muted-inline">未记录到具体变化轮次</span>'
        )
        persistence_rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(start_round)}">第 {_esc(start_round)} 轮</a> → '
            f'<a href="#round-{_esc(through_round)}">第 {_esc(through_round)} 轮</a>'
            f'<div class="rh-prev-note">连续 {_esc(span.get("stable_round_count"))} 轮</div></td>'
            f'<td>{"".join(text_bits)}'
            f'<div class="rh-source">{_esc(span.get("question_path"))} · '
            f'{_esc(span.get("question_locator"))}</div></td>'
            f"<td>{change_html}</td>"
            '<td class="rh-source">文字层持续，不代表研究判断或结论未变；候选，需核对原文。</td>'
            "</tr>"
        )
    parts.append('<h4 class="rh-subhead">研究问题/假设持续</h4>')
    if persistence_rows:
        parts.append(
            '<div class="rh-table-wrap"><table class="rh-depth-table">'
            "<caption>可识别的问题/假设标题或正文行在至少连续两轮中文字一致，"
            "且稳定起始轮之后出现过方法、设定或结果变化；"
            "只统计文字层面的持续，不判断研究判断、结论或质量是否变化。</caption>"
            '<thead><tr><th scope="col">稳定跨度</th><th scope="col">问题/假设文字</th>'
            '<th scope="col">期间变化轮次</th><th scope="col">边界</th></tr></thead>'
            f"<tbody>{''.join(persistence_rows)}</tbody></table></div>"
        )
    else:
        parts.append(
            '<p class="rh-muted">未检测到问题/假设文字连续 ≥2 轮保持稳定且期间方法或结果变化的情况。</p>'
        )

    if truncated_bits:
        unique_bits = list(dict.fromkeys(truncated_bits))
        parts.append(
            '<p class="rh-muted">部分条目因上限截断（'
            + _esc("、".join(unique_bits))
            + "）；具体上限、省略数量与完整记录见 limitations 及 JSON 字段。</p>"
        )
    parts.append(
        '<div class="rh-caveat rh-depth-caveat">'
        "<h4>这些对照能说明什么、不能说明什么</h4>"
        '<ul class="rh-caveat-list">'
        "<li>回退候选只说明本轮方法集合或数值与更早某轮匹配；不证明研究意图回退，"
        "也不证明结论、笔记或假设同步回退。</li>"
        "<li>重复尝试候选只说明方法集合回到更早非相邻轮次且结果不同/不可比；"
        "不等同重复劳动、错误或可忽略的结果。</li>"
        "<li>结果替代链只串联已解析表格（CSV/TSV/XLSX/XLSM/DTA）数值字段的机械变化；数值被后续更新不等于"
        "研究结论被替代，按行序匹配的链存在错配风险。</li>"
        "<li>问题/假设持续只说明可识别文字未变；期间方法/结果变化已列出，"
        "但文字稳定不代表研究判断、样本或结论未变。</li>"
        "</ul></div>"
    )
    return "".join(parts)


def _render_claim_evolution(changes: Sequence[Mapping[str, Any]]) -> str:
    if not changes:
        return (
            '<p class="rh-muted">审计记录中没有记载研究问题或结论相关的主张变化'
            "（none recorded）。</p>"
        )
    rows: list[str] = []
    for item in changes:
        rid = item.get("round_id")
        claim_id = item.get("claim_id")
        statement = _short_text(item.get("statement") or "", 100)
        statement_html = f'<div class="rh-claim-statement">{_esc(statement)}</div>' if statement else ""
        rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
            f'<td><code class="rh-claim-id">{_esc(claim_id)}</code>{statement_html}</td>'
            f'<td><span class="rh-claim-change">{_esc(_claim_change_label(item.get("change")))}</span></td>'
            f'<td class="rh-claim-states">{_esc(_claim_change_summary(item))}</td>'
            f'<td class="rh-claim-note">{_esc(_short_text(item.get("note") or "", 140))}</td>'
            "</tr>"
        )
    return (
        '<div class="rh-table-wrap">'
        '<table class="rh-claim-table">'
        "<caption>来自审计记录 claim_changes 与 claims 陈述；是审计模型的解读，不是历史文件直接核验的事实。</caption>"
        '<thead><tr><th scope="col">轮次</th><th scope="col">主张</th>'
        '<th scope="col">变化</th><th scope="col">状态摘要（前 → 后）</th>'
        '<th scope="col">审计说明（摘录）</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody>"
        "</table>"
        "</div>"
    )


def _render_evidence_section(
    history: Mapping[str, Any],
) -> str:
    summary = history.get("evidence_summary") if isinstance(history.get("evidence_summary"), Mapping) else {}
    rounds = history.get("rounds") if isinstance(history.get("rounds"), list) else []
    verified = int(summary.get("verified_assertions") or 0)
    failed = int(summary.get("failed_assertions") or 0)
    unsupported = int(summary.get("unsupported_assertions") or 0)
    ambiguous = int(summary.get("ambiguous_assertions") or 0)
    current_only = int(summary.get("current_only_assertions") or 0)
    locator_count = int(summary.get("evidence_locator_assertions") or 0)
    value_count = int(summary.get("value_assertions") or 0)
    verification_provided = summary.get("verification_provided") is True
    historical_ids = [str(item) for item in (summary.get("historical_round_ids") or [])]
    unavailable_ids = [str(item) for item in (summary.get("unavailable_round_ids") or [])]
    fallback_ids = [str(item) for item in (summary.get("current_fallback_round_ids") or [])]

    def id_list(ids: Sequence[str], empty: str = "无") -> str:
        if not ids:
            return f'<span class="rh-muted-inline">{_esc(empty)}</span>'
        return "、".join(
            f'<a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a>' for rid in ids
        )

    parts: list[str] = [
        '<div class="rh-stats">'
        f'<div class="rh-stat rh-stat-ok"><span class="rh-stat-num">{verified}</span><span class="rh-stat-label">已核验断言</span></div>'
        f'<div class="rh-stat rh-stat-bad"><span class="rh-stat-num">{failed}</span><span class="rh-stat-label">冲突断言</span></div>'
        f'<div class="rh-stat rh-stat-warn"><span class="rh-stat-num">{unsupported}</span><span class="rh-stat-label">无法核验断言</span></div>'
        "</div>"
    ]
    if not verification_provided:
        parts.append(
            '<p class="rh-evidence-note rh-evidence-note-quiet">'
            "本次构建没有提供核验结果（verification=None）：上面的计数为 0，只表示尚未核验，"
            "不表示没有问题。下面的轮次范围仍然来自历史视图元数据。</p>"
        )
    else:
        parts.append(
            '<p class="rh-evidence-note">'
            "「已核验」表示核验器在对应轮次的历史视图中机械定位到所引用的字段或数值；"
            "「冲突」表示断言与文件内容不符；「无法核验」汇总 unsupported、ambiguous、粗粒度定位"
            "以及历史视图不可用。计数同时覆盖证据定位（L2）与数值断言（L3）。"
            "这些结果只说明文件/数值一致性，不证明审计判断或研究结论正确。</p>"
        )
        if locator_count or value_count:
            parts.append(
                f'<p class="rh-evidence-note rh-evidence-note-quiet">本次共统计 '
                f"{locator_count} 项证据定位（L2）与 {value_count} 项数值断言（L3）。</p>"
            )
    if ambiguous:
        parts.append(
            f'<p class="rh-evidence-note">其中 {ambiguous} 项为 ambiguous（歧义），已计入「无法核验」。</p>'
        )
    if current_only:
        parts.append(
            f'<p class="rh-evidence-note rh-evidence-note-warn">其中 {current_only} 项针对当前快照回退'
            "或未标明历史范围的检查，不代表对应轮次的历史状态。</p>"
        )
    parts.append(
        '<div class="rh-scope-summary">'
        f'<div><span class="rh-scope-label">历史视图可用</span>{id_list(historical_ids)}</div>'
        f'<div><span class="rh-scope-label">历史视图不可用</span>{id_list(unavailable_ids, "无")}</div>'
        f'<div><span class="rh-scope-label">当前快照回退</span>{id_list(fallback_ids, "无")}</div>'
        "</div>"
    )
    if unavailable_ids:
        parts.append(
            '<p class="rh-evidence-note rh-evidence-note-warn">'
            + _esc("不可用轮次：" + "、".join(f"第 {rid} 轮" for rid in unavailable_ids))
            + "的历史状态不能由当前快照核验；这些轮次的相关断言已归入「无法核验」。</p>"
        )
    if fallback_ids:
        parts.append(
            '<p class="rh-evidence-note rh-evidence-note-warn">'
            + _esc("回退轮次：" + "、".join(f"第 {rid} 轮" for rid in fallback_ids))
            + "只对当前快照做了核验，不能代表该轮历史状态。</p>"
        )
    # Compact per-round evidence table: only rows with counts or non-historical scope.
    per_round = summary.get("rounds") if isinstance(summary.get("rounds"), Mapping) else {}
    rows: list[str] = []
    for item in rounds:
        rid = str(item.get("id"))
        counts = per_round.get(rid) if isinstance(per_round.get(rid), Mapping) else {}
        scope = str(counts.get("scope") or (item.get("evidence") or {}).get("scope") or "unavailable")
        row_verified = int(counts.get("verified") or 0)
        row_failed = int(counts.get("failed") or 0)
        row_unsupported = int(counts.get("unsupported") or 0)
        row_current = int(counts.get("current_only") or 0)
        if not (row_verified or row_failed or row_unsupported) and scope == "historical_round":
            continue
        rows.append(
            "<tr>"
            f'<td><a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a></td>'
            f"<td>{_esc(_scope_label(scope))}</td>"
            f'<td class="rh-num">{row_verified}</td>'
            f'<td class="rh-num">{row_failed}</td>'
            f'<td class="rh-num">{row_unsupported}</td>'
            f'<td class="rh-num">{row_current}</td>'
            "</tr>"
        )
    if rows:
        parts.append(
            '<details class="rh-details" open>'
            "<summary>逐轮核验计数（有计数或非历史范围的轮次）</summary>"
            '<div class="rh-table-wrap"><table class="rh-evidence-table">'
            "<thead><tr><th scope=\"col\">轮次</th><th scope=\"col\">视图范围</th>"
            '<th scope="col">已核验</th><th scope="col">冲突</th><th scope="col">无法核验</th>'
            '<th scope="col">当前快照核验</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table></div></details>"
        )
    errors = []
    for key, label in (("evidence_errors", "证据核对错误"), ("value_errors", "数值核对错误")):
        raw = summary.get(key)
        if isinstance(raw, list):
            for error in raw[:3]:
                if isinstance(error, str) and error.strip():
                    errors.append(f"{label}：{_short_text(error, 200)}")
    if errors:
        parts.append(
            '<p class="rh-evidence-note rh-evidence-note-warn">核验报告记录了以下错误：'
            + _esc("；".join(errors))
            + "</p>"
        )
    return "".join(parts)


_RH_STYLE = """
<style>
.rh-section {
  --rh-paper: #fbfaf6;
  --rh-panel: #ffffff;
  --rh-panel-soft: #f4f1ea;
  --rh-ink: #1d252c;
  --rh-ink-soft: #3d4a54;
  --rh-muted: #64717a;
  --rh-line: #ddd7c9;
  --rh-line-strong: #bcb4a1;
  --rh-accent: #22595d;
  --rh-accent-soft: #e6f0ee;
  --rh-amber: #9a5a12;
  --rh-amber-soft: #fbf1df;
  --rh-red: #a23a2b;
  --rh-red-soft: #faeae6;
  --rh-green: #28664c;
  --rh-green-soft: #e8f2ec;
  --rh-blue: #2d4f78;
  --rh-blue-soft: #eaf0f8;
  --rh-violet: #5b4471;
  --rh-violet-soft: #f0ebf5;
  --rh-radius: 16px;
  box-sizing: border-box;
  margin: 24px 0;
  padding: clamp(18px, 3vw, 34px);
  background: var(--rh-paper);
  color: var(--rh-ink);
  border: 1px solid var(--rh-line);
  border-radius: var(--rh-radius);
  box-shadow: 0 1px 0 rgba(29, 37, 44, 0.04), 0 12px 32px rgba(29, 37, 44, 0.06);
  font-family: "Noto Sans SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  font-size: 15.5px;
  line-height: 1.82;
  text-align: left;
  overflow-wrap: anywhere;
}
.rh-section * { box-sizing: border-box; }
.rh-section h2, .rh-section h3, .rh-section h4, .rh-section h5 {
  margin: 0;
  color: var(--rh-ink);
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", "SimSun", Georgia, serif;
  font-weight: 700;
  line-height: 1.35;
  letter-spacing: 0.01em;
}
.rh-section h2 { font-size: clamp(24px, 3.2vw, 34px); }
.rh-section h3 { font-size: clamp(19px, 2vw, 23px); margin: 26px 0 10px; }
.rh-section h4 { font-size: 14px; letter-spacing: 0.04em; margin: 0 0 8px; }
.rh-section p { margin: 0 0 10px; }
.rh-section ul, .rh-section ol { margin: 0; padding: 0; list-style: none; }
.rh-section a { color: var(--rh-accent); text-underline-offset: 3px; text-decoration-thickness: 1px; }
.rh-section a:hover { color: #143e41; }
.rh-section a:focus-visible { outline: 2px solid var(--rh-accent); outline-offset: 3px; border-radius: 4px; }
.rh-section code {
  font-family: "Cascadia Code", "SFMono-Regular", Consolas, "Liberation Mono", monospace;
  font-size: 0.86em;
  background: var(--rh-panel-soft);
  border: 1px solid var(--rh-line);
  border-radius: 5px;
  padding: 0.06em 0.38em;
  color: var(--rh-ink-soft);
  overflow-wrap: anywhere;
}
.rh-head { border-bottom: 1px solid var(--rh-line); padding-bottom: 18px; margin-bottom: 18px; }
.rh-eyebrow {
  margin: 0 0 6px;
  color: var(--rh-accent);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}
.rh-head h2 { margin-bottom: 8px; }
.rh-subtitle { color: var(--rh-muted); font-size: 13.5px; margin: 0; }
.rh-lead {
  margin: 0 0 12px;
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", "SimSun", Georgia, serif;
  font-size: 15.5px;
  color: var(--rh-ink-soft);
}
.rh-section-title { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px 12px; margin: 18px 0 8px; }
.rh-section-title h3 { margin: 0; }
.rh-section-title .rh-kicker { color: var(--rh-muted); font-size: 12px; letter-spacing: 0.08em; text-transform: uppercase; }
.rh-glance { display: grid; gap: 4px; margin: 0 0 8px; padding: 9px 12px; background: var(--rh-panel); border: 1px solid var(--rh-line); border-radius: 10px; }
.rh-glance li { display: flex; flex-wrap: wrap; gap: 3px 9px; align-items: baseline; font-size: 13px; line-height: 1.6; }
.rh-glance li + li { border-top: 1px dashed var(--rh-line); padding-top: 4px; }
.rh-glance-round { font-weight: 700; white-space: nowrap; }
.rh-glance-badge { color: var(--rh-muted); font-size: 12px; white-space: nowrap; }
.rh-glance-text { color: var(--rh-ink-soft); }
.rh-card {
  position: relative;
  margin: 0 0 10px;
  padding: 10px 14px 9px;
  background: var(--rh-panel);
  border: 1px solid var(--rh-line);
  border-left: 4px solid var(--rh-line-strong);
  border-radius: 12px;
}
.rh-card.rh-tone-method { border-left-color: var(--rh-amber); }
.rh-card.rh-tone-result { border-left-color: var(--rh-accent); }
.rh-card.rh-tone-sample { border-left-color: var(--rh-blue); }
.rh-card.rh-tone-conclusion { border-left-color: var(--rh-violet); }
.rh-card.rh-tone-replication { border-left-color: var(--rh-blue); }
.rh-card.rh-tone-question { border-left-color: var(--rh-violet); }
.rh-card.rh-tone-code { border-left-color: var(--rh-blue); }
.rh-card.rh-tone-doc { border-left-color: #7a858d; }
.rh-card.rh-tone-mixed { border-left-color: var(--rh-amber); }
.rh-card.rh-tone-unknown { border-left-color: #b9b2a3; }
.rh-card.rh-tone-baseline { border-left-color: #6d7f6f; }
.rh-card-head { display: flex; flex-direction: column; gap: 4px; margin-bottom: 2px; }
.rh-card-kicker { display: flex; flex-wrap: wrap; gap: 4px 9px; align-items: center; color: var(--rh-muted); font-size: 12px; }
.rh-card-kicker .rh-badge { align-self: center; }
.rh-round-no { color: var(--rh-ink); font-weight: 700; letter-spacing: 0.02em; }
.rh-date, .rh-commit, .rh-compare-note { white-space: nowrap; }
.rh-commit code { font-size: 0.9em; }
.rh-compare-note { color: var(--rh-amber); }
.rh-card-title { font-size: 19px; line-height: 1.42; margin: 0; }
.rh-title-tag {
  display: inline-block;
  margin-right: 8px;
  padding: 1px 7px;
  border: 1px solid var(--rh-line-strong);
  border-radius: 999px;
  color: var(--rh-muted);
  font-family: "Noto Sans SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
  vertical-align: 1px;
}
.rh-title-tag.rh-title-commit { color: var(--rh-accent); border-color: #b9d3cf; background: var(--rh-accent-soft); }
.rh-headline { margin: 6px 0 8px; font-size: 14.5px; font-weight: 700; color: var(--rh-ink-soft); }
.rh-narrative { display: block; margin: 3px 0 8px; padding-left: 0; color: var(--rh-ink-soft); font-size: 15px; line-height: 1.72; }
.rh-narrative li { position: relative; padding-left: 24px; }
.rh-narrative li::before {
  counter-increment: rh-sentence;
  content: counter(rh-sentence);
  position: absolute;
  left: 0;
  top: 0.22em;
  width: 17px;
  height: 17px;
  border-radius: 50%;
  background: var(--rh-panel-soft);
  border: 1px solid var(--rh-line);
  color: var(--rh-muted);
  font-family: "Cascadia Code", Consolas, monospace;
  font-size: 10px;
  line-height: 15px;
  text-align: center;
}
.rh-card-grid { display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(0, 1fr); gap: 10px 18px; align-items: start; }
.rh-keychanges { min-width: 0; }
.rh-keychanges h4 { margin-bottom: 5px; }
.rh-changes { display: grid; gap: 3px; font-size: 14px; }
.rh-changes li { line-height: 1.62; }
.rh-card-side { min-width: 0; display: grid; gap: 7px; align-content: start; }
.rh-uncertainty-line {
  margin: 0;
  padding: 8px 10px;
  background: var(--rh-amber-soft);
  border: 1px solid #ead6b4;
  border-radius: 9px;
  color: #5c4a30;
  font-size: 13px;
  line-height: 1.62;
}
.rh-uncertainty-label {
  display: inline-block;
  margin-right: 6px;
  padding: 0 6px;
  border: 1px solid #e4cda8;
  border-radius: 4px;
  background: #fff9ee;
  color: var(--rh-amber);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.03em;
  vertical-align: 1px;
  white-space: nowrap;
}
.rh-card-details {
  margin-top: 6px;
  padding: 4px 8px;
  border: 1px dashed var(--rh-line);
  border-radius: 8px;
  background: var(--rh-panel-soft);
  font-size: 12px;
}
.rh-card-details summary { cursor: pointer; color: var(--rh-muted); font-weight: 600; line-height: 1.6; }
.rh-details-hint { color: var(--rh-muted); font-weight: 400; opacity: 0.82; }
.rh-detail-list { display: grid; gap: 4px; margin: 6px 0 0; color: var(--rh-ink-soft); line-height: 1.65; }
.rh-detail-label { display: inline-block; margin-right: 6px; color: var(--rh-muted); font-size: 11px; font-weight: 600; }
.rh-model-tag {
  display: inline-block;
  margin-right: 6px;
  padding: 0 5px;
  border: 1px solid var(--rh-line-strong);
  border-radius: 999px;
  color: var(--rh-muted);
  font-size: 10px;
  font-weight: 600;
  white-space: nowrap;
}
.rh-changes li.rh-note-item { padding-left: 0; }
.rh-change-kind {
  display: inline-block;
  min-width: 2.9em;
  margin-right: 6px;
  padding: 0 6px;
  border: 1px solid var(--rh-line);
  border-radius: 5px;
  background: var(--rh-panel-soft);
  color: var(--rh-muted);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-align: center;
  vertical-align: 1px;
}
.rh-change-kind-method { color: var(--rh-amber); border-color: #e4cda8; background: var(--rh-amber-soft); }
.rh-change-kind-num { color: var(--rh-accent); border-color: #b9d3cf; background: var(--rh-accent-soft); }
.rh-change-kind-note { color: var(--rh-violet); border-color: #d6c9e2; background: var(--rh-violet-soft); }
.rh-change-kind-question { color: var(--rh-violet); border-color: #d6c9e2; background: var(--rh-violet-soft); }
.rh-change-kind-history { color: #7a4b12; border-color: #e4cda8; background: var(--rh-amber-soft); }
.rh-change-kind-audit { color: var(--rh-muted); border-color: var(--rh-line); }
.rh-change-kind-exec { color: var(--rh-red); border-color: #e8c3bc; background: var(--rh-red-soft); }
.rh-method-before, .rh-before { color: #7b3d31; }
.rh-method-after, .rh-after { color: var(--rh-accent); font-weight: 700; }
.rh-before, .rh-after { font-family: "Cascadia Code", Consolas, monospace; font-size: 0.92em; }
.rh-arrow { display: inline-block; margin: 0 5px; color: var(--rh-muted); font-weight: 400; }
.rh-source { color: var(--rh-muted); font-size: 11.5px; white-space: normal; }
.rh-source code { background: transparent; border: 0; padding: 0; font-size: 0.95em; color: var(--rh-muted); }
.rh-indicator { font-weight: 600; color: var(--rh-ink-soft); }
.rh-match-note { display: inline-block; margin-left: 4px; padding: 0 5px; border-radius: 4px; background: var(--rh-amber-soft); color: var(--rh-amber); font-size: 10px; }
.rh-section-note { color: var(--rh-violet); font-size: 11px; }
.rh-excerpt { color: var(--rh-ink-soft); }
.rh-command { margin: 4px 0 2px; display: flex; flex-wrap: wrap; gap: 4px 6px; align-items: baseline; font-size: 11.5px; }
.rh-command code { display: inline-block; max-width: 100%; white-space: normal; overflow-wrap: anywhere; color: var(--rh-ink-soft); }
.rh-command-arrow { color: var(--rh-muted); }
.rh-more { color: var(--rh-muted); font-size: 12px; list-style: none; }
.rh-empty-line { color: var(--rh-muted); font-size: 13px; }
.rh-caveat {
  min-width: 0;
  padding: 11px 12px 9px;
  background: var(--rh-amber-soft);
  border: 1px solid #ead6b4;
  border-radius: 10px;
}
.rh-caveat h4 { color: var(--rh-amber); }
.rh-caveat-list { display: grid; gap: 4px; color: #5c4a30; font-size: 12px; line-height: 1.6; }
.rh-caveat-list li { position: relative; padding-left: 11px; }
.rh-caveat-list li::before { content: "·"; position: absolute; left: 1px; color: var(--rh-amber); font-weight: 700; }
.rh-card-foot { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; justify-content: space-between; margin-top: 12px; padding-top: 9px; border-top: 1px dashed var(--rh-line); }
.rh-chips { display: flex; flex-wrap: wrap; gap: 5px; }
.rh-chip { display: inline-block; padding: 1px 8px; border-radius: 999px; border: 1px solid var(--rh-line); background: var(--rh-panel-soft); color: var(--rh-muted); font-size: 11px; white-space: nowrap; }
.rh-chip-ok { color: var(--rh-green); border-color: #b8d5c3; background: var(--rh-green-soft); }
.rh-chip-bad { color: var(--rh-red); border-color: #e4bdb5; background: var(--rh-red-soft); }
.rh-chip-warn { color: var(--rh-amber); border-color: #ead6b4; background: var(--rh-amber-soft); }
.rh-chip-scope { color: var(--rh-accent); border-color: #b9d3cf; background: var(--rh-accent-soft); }
.rh-links { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 12px; }
.rh-links a { white-space: nowrap; }
.rh-badge {
  display: inline-flex;
  align-items: baseline;
  gap: 2px;
  align-self: flex-start;
  padding: 2px 10px;
  border: 1px solid var(--rh-line-strong);
  border-radius: 999px;
  background: var(--rh-panel-soft);
  color: var(--rh-ink-soft);
  font-size: 12px;
  font-weight: 700;
  line-height: 1.6;
  white-space: normal;
}
.rh-badge-en { font-weight: 500; opacity: 0.82; }
.rh-badge-sm { padding: 0 7px; font-size: 10.5px; }
.rh-badge-method { color: var(--rh-amber); border-color: #e4cda8; background: var(--rh-amber-soft); }
.rh-badge-result { color: var(--rh-accent); border-color: #b9d3cf; background: var(--rh-accent-soft); }
.rh-badge-sample { color: var(--rh-blue); border-color: #c3d3e8; background: var(--rh-blue-soft); }
.rh-badge-conclusion { color: var(--rh-violet); border-color: #d6c9e2; background: var(--rh-violet-soft); }
.rh-badge-replication { color: var(--rh-blue); border-color: #c3d3e8; background: var(--rh-blue-soft); }
.rh-badge-question { color: var(--rh-violet); border-color: #d6c9e2; background: var(--rh-violet-soft); }
.rh-badge-code { color: var(--rh-blue); border-color: #c3d3e8; background: var(--rh-blue-soft); }
.rh-badge-doc { color: #56616a; border-color: var(--rh-line); background: var(--rh-panel-soft); }
.rh-badge-mixed { color: var(--rh-amber); border-color: #e4cda8; background: var(--rh-amber-soft); }
.rh-badge-repeat { color: var(--rh-muted); border-color: var(--rh-line); }
.rh-badge-unknown { color: var(--rh-muted); border-color: var(--rh-line-strong); border-style: dashed; }
.rh-badge-baseline { color: #4d6152; border-color: #c6d3c8; background: #eef3ee; }
.rh-table-wrap { width: 100%; overflow-x: auto; border: 1px solid var(--rh-line); border-radius: 10px; background: var(--rh-panel); }
.rh-section table { width: 100%; border-collapse: collapse; font-size: 13.5px; line-height: 1.62; }
.rh-section caption { caption-side: top; text-align: left; padding: 8px 12px; color: var(--rh-muted); font-size: 12px; line-height: 1.55; border-bottom: 1px solid var(--rh-line); }
.rh-section th { text-align: left; padding: 6px 9px; background: var(--rh-panel-soft); color: var(--rh-ink-soft); font-size: 12px; font-weight: 700; letter-spacing: 0.03em; white-space: nowrap; border-bottom: 1px solid var(--rh-line); }
.rh-section td { padding: 6px 9px; border-top: 1px solid #ebe6da; vertical-align: top; }
.rh-section tbody tr:first-child td { border-top: 0; }
.rh-table-wrap td:first-child { white-space: nowrap; }
.rh-subhead { margin: 16px 0 8px; font-size: 14px; letter-spacing: 0.03em; }
.rh-depth-table td { font-size: 12.5px; }
.rh-depth-table td.rh-value-change { white-space: nowrap; }
.rh-mini-list { display: grid; gap: 2px; margin: 0; padding: 0; list-style: none; }
.rh-mini-list li { line-height: 1.58; }
.rh-status { display: inline-block; padding: 0 6px; border-radius: 999px; border: 1px solid var(--rh-line); font-size: 10.5px; font-weight: 700; letter-spacing: 0.02em; white-space: nowrap; }
.rh-status-diff { color: var(--rh-amber); border-color: #e4cda8; background: var(--rh-amber-soft); }
.rh-status-incomp { color: var(--rh-muted); border-color: var(--rh-line-strong); background: var(--rh-panel-soft); }
.rh-depth-caveat { margin-top: 12px; }
.rh-timeline td.rh-tl-id { white-space: nowrap; font-weight: 700; }
.rh-timeline td.rh-tl-date { white-space: nowrap; color: var(--rh-muted); font-family: "Cascadia Code", Consolas, monospace; font-size: 11.5px; }
.rh-timeline td.rh-tl-event { min-width: 148px; }
.rh-timeline td.rh-tl-headline { color: var(--rh-ink-soft); min-width: 240px; }
.rh-key-table td.rh-value-change { white-space: nowrap; }
.rh-key-table td.rh-source { min-width: 150px; }
.rh-prev-note { display: inline-block; color: var(--rh-muted); font-size: 10.5px; white-space: nowrap; }
.rh-details { margin-top: 12px; padding: 9px 12px; background: var(--rh-panel); border: 1px solid var(--rh-line); border-radius: 10px; }
.rh-details summary { cursor: pointer; color: var(--rh-ink-soft); font-weight: 600; font-size: 12.5px; }
.rh-details[open] summary { margin-bottom: 8px; }
.rh-init-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 4px 14px; font-size: 12px; }
.rh-init-list li { line-height: 1.6; }
.rh-init-value { font-family: "Cascadia Code", Consolas, monospace; color: var(--rh-accent); font-weight: 700; }
.rh-claim-table td { font-size: 12px; }
.rh-claim-id { font-weight: 700; }
.rh-claim-statement { color: var(--rh-muted); font-size: 11.5px; margin-top: 2px; }
.rh-claim-change { white-space: nowrap; font-weight: 600; color: var(--rh-violet); }
.rh-claim-states { min-width: 180px; }
.rh-claim-note { color: var(--rh-ink-soft); min-width: 160px; }
.rh-muted { color: var(--rh-muted); font-size: 13.5px; }
.rh-muted-inline { color: var(--rh-muted); font-size: 12px; }
.rh-stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 0 0 12px; }
.rh-stat { display: flex; flex-direction: column; padding: 10px 12px; border: 1px solid var(--rh-line); border-radius: 10px; background: var(--rh-panel); }
.rh-stat-num { font-family: "Cascadia Code", Consolas, monospace; font-size: 24px; font-weight: 700; line-height: 1.2; }
.rh-stat-label { color: var(--rh-muted); font-size: 11.5px; }
.rh-stat-ok .rh-stat-num { color: var(--rh-green); }
.rh-stat-bad .rh-stat-num { color: var(--rh-red); }
.rh-stat-warn .rh-stat-num { color: var(--rh-amber); }
.rh-evidence-note { font-size: 12.5px; color: var(--rh-ink-soft); }
.rh-evidence-note-quiet { color: var(--rh-muted); }
.rh-evidence-note-warn { color: #7b4c16; }
.rh-scope-summary { display: grid; gap: 3px; margin: 10px 0; padding: 9px 12px; background: var(--rh-panel); border: 1px solid var(--rh-line); border-radius: 10px; font-size: 12.5px; }
.rh-scope-label { display: inline-block; min-width: 7.5em; color: var(--rh-muted); font-size: 11.5px; margin-right: 8px; }
.rh-boundaries { display: grid; gap: 6px; margin: 0 0 10px; padding: 0 0 0 2px; font-size: 13px; color: var(--rh-ink-soft); }
.rh-boundaries li { position: relative; padding-left: 14px; }
.rh-boundaries li::before { content: "—"; position: absolute; left: 0; color: var(--rh-accent); }
.rh-limitations { display: grid; gap: 4px; font-size: 11.5px; color: var(--rh-muted); line-height: 1.65; }
.rh-limitations li { position: relative; padding-left: 12px; }
.rh-limitations li::before { content: "·"; position: absolute; left: 1px; color: var(--rh-line-strong); font-weight: 700; }
.rh-foot { margin: 22px 0 0; padding-top: 10px; border-top: 1px solid var(--rh-line); color: var(--rh-muted); font-size: 11px; letter-spacing: 0.02em; }
.rh-empty { padding: 18px 20px; border: 1px dashed var(--rh-line-strong); border-radius: 12px; background: var(--rh-panel); }
.rh-empty p { margin: 0 0 6px; }
.rh-empty-title { font-weight: 700; color: var(--rh-ink); }
.rh-divider { height: 1px; background: var(--rh-line); border: 0; margin: 26px 0 4px; }
@media (max-width: 760px) {
  .rh-section { padding: 16px 14px; border-radius: 12px; }
  .rh-card { padding: 14px 13px 12px; }
  .rh-card-grid { grid-template-columns: 1fr; }
  .rh-stats { grid-template-columns: 1fr; }
  .rh-section table { font-size: 12px; }
  .rh-section th, .rh-section td { padding: 6px 8px; }
  .rh-narrative { font-size: 13.5px; }
}
@media print {
  .rh-section { box-shadow: none; border-color: #bbb; break-inside: auto; }
  .rh-card, .rh-details, .rh-table-wrap, .rh-caveat { break-inside: avoid; }
  .rh-details { display: block; }
}
</style>
"""


def _render_empty_state(history: Mapping[str, Any]) -> str:
    limitations = history.get("limitations") if isinstance(history.get("limitations"), list) else []
    limitation_html = ""
    if limitations:
        limitation_html = (
            '<div class="rh-limitations-wrap"><h4>数据限制</h4>'
            '<ul class="rh-limitations">'
            + "".join(
                f"<li>{_esc(item)}</li>"
                for item in limitations[:6]
                if isinstance(item, str) and item.strip()
            )
            + "</ul></div>"
        )
    return (
        f'<section id="research-history" class="rh-section" lang="zh-CN">'
        f"{_RH_STYLE}"
        '<header class="rh-head">'
        '<p class="rh-eyebrow">Research history</p>'
        '<h2>研究历程 / Research history</h2>'
        '<p class="rh-subtitle">由历史文件与审计元数据按固定规则提取；不使用模型生成叙述。</p>'
        "</header>"
        '<div class="rh-empty" role="status">'
        '<p class="rh-empty-title">没有可用的轮次历史。</p>'
        '<p>No round history was available. 未从审计数据或历史视图中读到任何轮次，'
        "因此不生成时间线、数值变化或证据摘要。</p>"
        f"{limitation_html}"
        "</div>"
        "</section>"
    )


def render_round_history_html(history: Any, *, recent_limit: int = 4) -> str:
    """Render the research-history brief as a self-contained HTML section.

    All dynamic text is escaped with :func:`html.escape`.  Styles are scoped to
    the ``.rh-`` prefix and embedded in the section.  The function tolerates a
    malformed or empty history and renders a small empty state instead.
    """
    if not isinstance(history, Mapping):
        history = {}
    rounds_raw = history.get("rounds")
    rounds: list[Mapping[str, Any]] = [
        item for item in rounds_raw if isinstance(item, Mapping)
    ] if isinstance(rounds_raw, list) else []
    available = bool(history.get("available")) and bool(rounds)
    if not available:
        return _render_empty_state(history)

    try:
        recent_value = int(recent_limit)
    except (TypeError, ValueError):
        recent_value = 4
    if recent_value < 0:
        recent_value = 0
    recent = rounds[-recent_value:] if recent_value else []
    project_title = str(history.get("project_title") or "未命名项目").strip() or "未命名项目"
    round_count = int(history.get("round_count") or len(rounds))
    key_changes = history.get("key_result_changes") if isinstance(history.get("key_result_changes"), list) else []
    initial_results = history.get("initial_results") if isinstance(history.get("initial_results"), list) else []
    new_tables = history.get("new_tables") if isinstance(history.get("new_tables"), list) else []
    claim_changes = (
        history.get("question_and_conclusion_changes")
        if isinstance(history.get("question_and_conclusion_changes"), list)
        else []
    )
    limitations = history.get("limitations") if isinstance(history.get("limitations"), list) else []
    timeline = history.get("timeline") if isinstance(history.get("timeline"), list) else [
        {
            "id": item.get("id"),
            "date": item.get("date"),
            "event_type": item.get("event_type"),
            "event_label_zh": item.get("event_label_zh"),
            "event_label_en": item.get("event_label_en"),
            "headline": item.get("headline"),
        }
        for item in rounds
    ]
    timeline_items = [item for item in timeline if isinstance(item, Mapping)]

    # Top summary of the recent rounds: compact inline labels with links.
    recent_inline: list[str] = []
    for item in recent:
        rid = item.get("id")
        event_type = item.get("event_type")
        zh, en = EVENT_LABELS.get(str(event_type), EVENT_LABELS["unknown"])
        zh = item.get("event_label_zh") if isinstance(item.get("event_label_zh"), str) and item.get("event_label_zh") else zh
        en = item.get("event_label_en") if isinstance(item.get("event_label_en"), str) and item.get("event_label_en") else en
        recent_inline.append(
            f'<a href="#round-{_esc(rid)}">第 {_esc(rid)} 轮</a>'
            f" {_esc(zh)} / {_esc(en)}"
        )
    recent_count = len(recent)
    lead = (
        f"<strong>{_esc(project_title)}</strong> 共 {round_count} 轮。"
        + (
            f"最近 {recent_count} 轮："
            + "；".join(recent_inline)
            + "。下面先看逐轮卡片，再看时间线、关键结果、主张演化与证据边界。"
            if recent_count
            else "当前没有展示最近轮次卡片，下面给出全部轮次的时间线与证据边界。"
        )
    )
    glance_html = ""
    recent_heading = f"最近 {recent_count} 轮" if recent_count else "最近轮次"

    # Reading boundaries (static deterministic caveats + history limitations).
    boundaries = [
        "本段完全由确定性、基于模式的规则从历史文件与审计元数据中提取；未调用模型生成叙述，"
        "事件标签是机械启发式，不是对研究质量、进展或努力程度的评价。",
        "笔记/论文摘录是新增文字行的候选；其中出现“反向因果”“内生性”“识别”“工具变量”等词，"
        "只代表文字匹配，不代表语义或因果论证已经核验。",
        "代码文件变化不等于代码已实际执行；没有运行日志不等于没有运行；结果文件也不能证明"
        "结果由哪段代码生成。运行类日志只能提示存在运行记录。",
        "数值变化仅来自 CSV/TSV/XLSX/XLSM/DTA 文件与可用历史视图；只在相邻两轮视图都可用时比较；"
        "无唯一主键时按行序匹配会明确标注，存在错配风险；XLSX 仅读取第一个工作表（公式取缓存值），"
        "DTA 仅读取 117/118；Parquet、SAS、SPSS、R 数据、旧版 .xls 与 LaTeX 表格不解析。",
        "审计标题、摘要与 claim_changes 是审计模型解读；卡片使用确定性叙述，审计标题已标注来源，"
        "主张演化单独标注。核验计数只说明机械定位或数值一致性，不证明研究结论正确。",
        "更早轮次的回退候选、重复尝试候选、结果替代链与问题/假设持续由同一套确定性规则得出："
        "回退候选只说明方法集合或数值与更早某轮匹配；重复尝试只说明方法集合回到更早非相邻轮次"
        "而结果不同/不可比；结果替代只串联数值字段的多轮变化；问题持续只说明文字未变。"
        "它们都不证明研究意图、研究质量或结论发生变化，涉及判断的条目需核对原文。",
    ]
    boundary_html = "".join(f"<li>{_esc(item)}</li>" for item in boundaries)
    limitation_items = [
        str(item) for item in limitations if isinstance(item, str) and item.strip()
    ]
    limitation_html = ""
    if limitation_items:
        shown = limitation_items[:12]
        more = len(limitation_items) - len(shown)
        limitation_html = (
            '<details class="rh-details">'
            f"<summary>数据限制（来自历史层，共 {len(limitation_items)} 条）</summary>"
            '<ul class="rh-limitations">'
            + "".join(f"<li>{_esc(item)}</li>" for item in shown)
            + (f"<li>其余 {more} 条限制见数据结构中的 limitations。</li>" if more > 0 else "")
            + "</ul></details>"
        )

    evidence_summary = (
        history.get("evidence_summary")
        if isinstance(history.get("evidence_summary"), Mapping)
        else {}
    )
    historical_count = len(evidence_summary.get("historical_round_ids") or [])
    unavailable_count = len(evidence_summary.get("unavailable_round_ids") or [])
    fallback_count = len(evidence_summary.get("current_fallback_round_ids") or [])

    recent_cards_html = _render_recent_cards(recent) if recent else (
        '<p class="rh-muted">当前 recent_limit 为 0，未展示最近轮次卡片。</p>'
    )

    history_version = _esc(history.get("history_version") or HISTORY_VERSION)
    return (
        f'<section id="research-history" class="rh-section" lang="zh-CN">'
        f"{_RH_STYLE}"
        '<header class="rh-head">'
        '<p class="rh-eyebrow">Research history</p>'
        '<h2>研究历程 / Research history</h2>'
        '<p class="rh-subtitle">由历史文件与审计元数据按固定规则提取；'
        "卡片叙述不使用模型生成的摘要。所有引用可回到对应轮次的历史视图。</p>"
        "</header>"
        '<p class="rh-lead">'
        + lead
        + "</p>"
        f'<div class="rh-section-title"><h3>{_esc(recent_heading)}</h3>'
        '<span class="rh-kicker">recent rounds · chronological</span></div>'
        f"{recent_cards_html}"
        '<hr class="rh-divider" />'
        '<div class="rh-section-title"><h3>研究迭代时间线</h3>'
        f'<span class="rh-kicker">all {round_count} rounds</span></div>'
        f"{_render_timeline(timeline_items)}"
        '<div class="rh-section-title"><h3>关键结果变化</h3>'
        '<span class="rh-kicker">numeric before → after · result tables first</span></div>'
        f"{_render_key_results(key_changes, initial_results, new_tables)}"
        '<div class="rh-section-title"><h3>更早轮次对照：回退、重复尝试、结果替代与问题持续</h3>'
        '<span class="rh-kicker">earlier-round rollback · repeated attempts · superseded values · persistent questions</span></div>'
        '<p class="rh-muted">以下对照只使用可用的逐轮历史视图和相邻轮次比较结果，'
        "回答“本轮是否回到更早某轮”“是否重复过更早的方法”“同一数值是否被后续更新”“问题文字是否持续”"
        "四个机械问题；它们是可复核的候选信号，不是对研究动机、结论或质量的判断。</p>"
        f"{_render_history_depth_section(history)}"
        '<div class="rh-section-title"><h3>研究问题与结论演化</h3>'
        '<span class="rh-kicker">audit claim_changes · model interpretation</span></div>'
        '<p class="rh-muted">以下来自审计记录：是审计模型对主张状态与措辞的判断，'
        "不是历史文件直接核验的事实；引用的核心证据见各轮卡片与证据核验。</p>"
        f"{_render_claim_evolution(claim_changes)}"
        '<div class="rh-section-title"><h3>证据一致性</h3>'
        '<span class="rh-kicker">verification counts · view scopes</span></div>'
        f"{_render_evidence_section(history)}"
        '<div class="rh-section-title"><h3>阅读边界</h3>'
        '<span class="rh-kicker">what this brief can and cannot establish</span></div>'
        f'<ul class="rh-boundaries">{boundary_html}</ul>'
        f"{limitation_html}"
        '<p class="rh-foot">'
        f"研究历程 history_version {history_version} · "
        f"历史视图 {historical_count} 轮 · 不可用 {unavailable_count} 轮 · "
        f"当前快照回退 {fallback_count} 轮 · 不含模型生成的叙述。"
        "</p>"
        "</section>"
    )


__all__ = [
    "HISTORY_VERSION",
    "EVENT_LABELS",
    "build_round_history",
    "render_round_history_html",
]
