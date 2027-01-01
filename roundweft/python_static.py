"""Static, standard-library-only AST analysis of Python model code.

This module answers a deliberately narrow question: *from the source text
alone*, which ML model objects does this Python file instantiate, which names
or attributes refer to them, and which training / prediction / evaluation
methods are invoked on them?  It is an inventory of syntactic evidence, not
proof that anything ran.

Safety boundary
---------------
The analyzed source is only passed to :func:`ast.parse`.  It is never imported,
executed, compiled to bytecode, ``eval``-ed, or read from disk by this module.
No third-party package is imported, so the analyzer behaves the same whether or
not scikit-learn, PyTorch, and friends are installed.  Syntax errors and
resource limits are returned as structured data instead of exceptions.

Public API
----------
``ANALYSIS_VERSION = "0.1"``
``analyze_python_source(source, *, path="", max_nodes=200_000,
                       max_chars=MAX_SOURCE_CHARS) -> dict``

The returned mapping is JSON-safe (``json.dumps(result, allow_nan=False)``)
and always contains at least:

``version, ok, syntax_error, imports, aliases, model_instantiations,
defined_models, called_models, training_calls, prediction_calls,
reassignments, unresolved, uncertainties, execution``

Extra keys: ``path``, ``error`` and ``limits``.  ``execution`` is always
``{"confirmed": False, "reason": "static_analysis_only"}``; ``uncertainties``
always includes an informational ``static_analysis_only`` entry.

Semantics in brief
------------------
* A *model* is recognised from import provenance (sklearn, xgboost, lightgbm,
  catboost, statsmodels, torch, keras/tensorflow, transformers, lightning,
  imbalanced-learn), from known class registries, from ML class-name shapes,
  or from a same-file class that subclasses a recognised ML base class.  A
  business class called ``Model`` in an ordinary module is not a model.
* ``model_instantiations`` lists every recognised construction with its
  ``role``: ``estimator``, ``wrapper``, ``transformer`` or ``layer``.
  ``defined_models`` is the subset of bound model objects with role
  ``estimator``/``wrapper`` (this includes estimators nested inside wrappers);
  preprocessors and neural-network layers stay in ``model_instantiations``
  with their role but are not called "models" in ``defined_models``.
* ``called_models`` aggregates models that have training or prediction calls
  in ``training_calls`` / ``prediction_calls``.  Calls are associated through
  direct receivers, variable aliases, attributes (``self.model``), fitted
  results (``res = model.fit(...)``), same-file helper parameters (including
  transitive helper chains), trainer-style methods (``trainer.fit(model)``)
  and wrapper children (``pipe.fit`` propagates to the pipeline's estimator).
* Receiver resolution is flow-sensitive within a scope (module, function or
  class).  Conditional and loop merges produce an *ambiguous* binding: calls on
  it are reported in ``unresolved`` rather than attributed to one class.
* Dynamic constructs (``getattr``/``setattr``, ``eval``/``exec``/``compile``,
  dynamic ``importlib`` imports, unknown receivers, models passed to unknown
  callables, unresolved wrapper arguments, star imports) are reported in
  ``unresolved`` and mirrored in ``uncertainties``.  Every entry is a static
  caveat; nothing here claims execution.
* Locators are 1-based source lines rendered as ``line=N``.
* Scope strings are ``module``, ``class:<qualname>`` and
  ``function:<qualname>`` (for example ``function:Trainer.fit``).

Known limitations are listed in :func:`analyze_python_source`'s docstring.
"""

from __future__ import annotations

import ast
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator

__all__ = [
    "ANALYSIS_VERSION",
    "MAX_NODES",
    "MAX_SOURCE_CHARS",
    "TRAINING_METHODS",
    "PREDICTION_METHODS",
    "analyze_python_source",
]

ANALYSIS_VERSION = "0.1"
MAX_SOURCE_CHARS = 1_000_000
MAX_NODES = 200_000

STATIC_ONLY_EXECUTION = {"confirmed": False, "reason": "static_analysis_only"}

#: Methods treated as training calls.  ``fit_transform`` and ``fit_predict``
#: fit the estimator; the latter also predicts, but it is recorded as training
#: only so a single call is not double-counted.
TRAINING_METHODS = frozenset(
    {"fit", "partial_fit", "fit_transform", "fit_predict", "train_on_batch", "fit_generator"}
)
#: Methods treated as prediction / evaluation calls.
PREDICTION_METHODS = frozenset(
    {
        "predict",
        "predict_proba",
        "predict_log_proba",
        "predict_classes",
        "decision_function",
        "score",
        "evaluate",
        "score_samples",
        "forecast",
        "predict_on_batch",
    }
)

#: Roles that count as *models* for defined_models / called_models.
MODEL_ROLES = frozenset({"estimator", "wrapper"})

# ---------------------------------------------------------------------------
# Model-recognition registries
# ---------------------------------------------------------------------------

_ML_PACKAGE_LABELS: dict[str, str] = {
    "sklearn": "scikit-learn",
    "xgboost": "xgboost",
    "lightgbm": "lightgbm",
    "catboost": "catboost",
    "statsmodels": "statsmodels",
    "torch": "PyTorch",
    "keras": "Keras",
    "tensorflow": "TensorFlow",
    "tf_keras": "Keras",
    "transformers": "Hugging Face Transformers",
    "pytorch_lightning": "PyTorch Lightning",
    "lightning": "Lightning",
    "imblearn": "imbalanced-learn",
    "imbalanced_learn": "imbalanced-learn",
    "scikeras": "scikeras",
}

_SKLEARN_ESTIMATORS = frozenset(
    {
        # linear / generalised linear
        "LogisticRegression", "LogisticRegressionCV", "LinearRegression", "Ridge",
        "RidgeCV", "RidgeClassifier", "RidgeClassifierCV", "Lasso", "LassoCV",
        "LassoLars", "LassoLarsCV", "LassoLarsIC", "ElasticNet", "ElasticNetCV",
        "Lars", "LarsCV", "OrthogonalMatchingPursuit",
        "OrthogonalMatchingPursuitCV", "BayesianRidge", "ARDRegression",
        "HuberRegressor", "RANSACRegressor", "TheilSenRegressor",
        "SGDRegressor", "SGDClassifier", "PassiveAggressiveClassifier",
        "PassiveAggressiveRegressor", "Perceptron", "PoissonRegressor",
        "GammaRegressor", "TweedieRegressor", "QuantileRegressor",
        "IsotonicRegression", "PLSRegression", "PLSCanonical", "CCA",
        "RidgeCV", "LinearSVR", "SVR", "NuSVR", "SVC", "NuSVC", "LinearSVC",
        "SGDOneClassSVM", "OneClassSVM",
        # neighbours / trees / ensembles
        "KNeighborsClassifier", "KNeighborsRegressor", "RadiusNeighborsClassifier",
        "RadiusNeighborsRegressor", "NearestCentroid", "NearestNeighbors",
        "DecisionTreeClassifier", "DecisionTreeRegressor", "ExtraTreeClassifier",
        "ExtraTreeRegressor", "RandomForestClassifier", "RandomForestRegressor",
        "ExtraTreesClassifier", "ExtraTreesRegressor", "GradientBoostingClassifier",
        "GradientBoostingRegressor", "HistGradientBoostingClassifier",
        "HistGradientBoostingRegressor", "AdaBoostClassifier", "AdaBoostRegressor",
        "BaggingClassifier", "BaggingRegressor", "VotingClassifier",
        "VotingRegressor", "StackingClassifier", "StackingRegressor",
        "IsolationForest", "LocalOutlierFactor", "EllipticEnvelope",
        # naive Bayes / discriminant analysis
        "GaussianNB", "MultinomialNB", "BernoulliNB", "CategoricalNB",
        "ComplementNB", "LinearDiscriminantAnalysis",
        "QuadraticDiscriminantAnalysis",
        # neural / kernel / Gaussian processes
        "MLPClassifier", "MLPRegressor", "GaussianProcessClassifier",
        "GaussianProcessRegressor",
        # clustering / mixtures / decomposition models with predict
        "KMeans", "MiniBatchKMeans", "BisectingKMeans", "DBSCAN", "OPTICS",
        "HDBSCAN", "MeanShift", "AffinityPropagation", "SpectralClustering",
        "AgglomerativeClustering", "Birch", "GaussianMixture",
        "BayesianGaussianMixture", "LatentDirichletAllocation",
        # semi-supervised / meta estimators with prediction
        "LabelPropagation", "LabelSpreading", "SelfTrainingClassifier",
        "CalibratedClassifierCV", "TransformedTargetRegressor",
        "MultiOutputClassifier", "MultiOutputRegressor", "ClassifierChain",
        "RegressorChain", "OneVsRestClassifier", "OneVsOneClassifier",
        "OutputCodeClassifier", "DummyClassifier", "DummyRegressor",
    }
)

_SKLEARN_WRAPPERS = frozenset(
    {
        "Pipeline", "GridSearchCV", "RandomizedSearchCV", "HalvingGridSearchCV",
        "HalvingRandomSearchCV", "VotingClassifier", "VotingRegressor",
        "StackingClassifier", "StackingRegressor", "BaggingClassifier",
        "BaggingRegressor", "AdaBoostClassifier", "AdaBoostRegressor",
        "OneVsRestClassifier", "OneVsOneClassifier", "MultiOutputClassifier",
        "MultiOutputRegressor", "ClassifierChain", "RegressorChain",
        "CalibratedClassifierCV", "SelfTrainingClassifier",
        "TransformedTargetRegressor", "OutputCodeClassifier",
    }
)

_SKLEARN_TRANSFORMERS = frozenset(
    {
        "StandardScaler", "MinMaxScaler", "MaxAbsScaler", "RobustScaler",
        "Normalizer", "Binarizer", "QuantileTransformer", "PowerTransformer",
        "SplineTransformer", "FunctionTransformer", "KBinsDiscretizer",
        "OneHotEncoder", "OrdinalEncoder", "TargetEncoder", "LabelEncoder",
        "LabelBinarizer", "MultiLabelBinarizer", "SimpleImputer",
        "IterativeImputer", "KNNImputer", "MissingIndicator", "PCA",
        "IncrementalPCA", "KernelPCA", "SparsePCA", "TruncatedSVD", "NMF",
        "MiniBatchNMF", "FastICA", "FactorAnalysis", "DictionaryLearning",
        "MiniBatchDictionaryLearning", "TSNE", "Isomap",
        "LocallyLinearEmbedding", "SpectralEmbedding", "MDS",
        "CountVectorizer", "TfidfVectorizer", "TfidfTransformer",
        "HashingVectorizer", "DictVectorizer", "FeatureHasher",
        "ColumnTransformer", "FeatureUnion", "SelectKBest", "SelectPercentile",
        "SelectFromModel", "RFE", "RFECV", "VarianceThreshold",
        "GenericUnivariateSelect", "SequentialFeatureSelector",
        "Nystroem", "RBFSampler", "SkewedChi2Sampler", "AdditiveChi2Sampler",
        "PolynomialCountSketch", "PolynomialFeatures", "BernoulliRBM",
    }
)

_SKLEARN_BASES = frozenset(
    {
        "BaseEstimator", "ClassifierMixin", "RegressorMixin", "TransformerMixin",
        "ClusterMixin", "BiclusterMixin", "MetaEstimatorMixin",
        "MultiOutputMixin", "DensityMixin", "OneToOneFeatureMixin",
        "ClassNamePrefixFeaturesOutMixin", "SparseInputMixin",
    }
)

_SKLEARN_KNOWN: dict[str, str] = {
    **{name: "estimator" for name in _SKLEARN_ESTIMATORS},
    **{name: "wrapper" for name in _SKLEARN_WRAPPERS},
    **{name: "transformer" for name in _SKLEARN_TRANSFORMERS},
}

# Ordered longest-first so the reported suffix is the most specific one.
_SKLEARN_ESTIMATOR_SUFFIXES = tuple(
    sorted(
        {
            "Classifier", "Regressor", "Regression", "SVC", "SVR", "SVM",
            "Forest", "Boost", "Boosting", "Ranker", "KMeans", "Clusterer",
            "Mixture", "Perceptron", "NB", "Tree", "Neighbors", "Model", "Net",
            "Ridge", "Lasso", "ElasticNet", "MLP", "SGD",
        },
        key=len,
        reverse=True,
    )
)
_SKLEARN_TRANSFORMER_SUFFIXES = tuple(
    sorted(
        {"Transformer", "Vectorizer", "Encoder", "Scaler", "Imputer", "Selector"},
        key=len,
        reverse=True,
    )
)
_SKLEARN_NON_MODEL_SUFFIXES = (
    "Mixin", "Base", "Error", "Warning", "Exception", "Display", "Report",
    "Split", "KFold", "Scorer", "Criterion", "Loss", "Metric", "Mixin",
)

_GRADIENT_KNOWN: dict[str, frozenset[str]] = {
    "xgboost": frozenset(
        {
            "XGBClassifier", "XGBRegressor", "XGBRanker", "XGBRFClassifier",
            "XGBRFRegressor", "XGBModel", "Booster",
        }
    ),
    "lightgbm": frozenset(
        {
            "LGBMClassifier", "LGBMRegressor", "LGBMRanker", "LGBMModel",
            "Booster", "CVBooster",
        }
    ),
    "catboost": frozenset(
        {
            "CatBoostClassifier", "CatBoostRegressor", "CatBoostRanker",
            "CatBoost", "CatBoostModel",
        }
    ),
}

_STATSMODELS_KNOWN = frozenset(
    {
        "OLS", "WLS", "GLS", "GLSAR", "Logit", "Probit", "MNLogit", "Poisson",
        "NegativeBinomial", "GLM", "PHReg", "MixedLM", "OrderedModel", "AR",
        "ARIMA", "SARIMAX", "VAR", "VARMAX", "VECM", "UnobservedComponents",
        "ExponentialSmoothing", "Holt", "SimpleExpSmoothing", "HoltWinters",
        "QuantReg", "RLM", "Logistic", "Tobit", "BetaModel", "ConditionalLogit",
        "ZeroInflatedPoisson", "ZeroInflatedNegativeBinomialP",
        "NegativeBinomialP", "GeneralizedPoisson", "PoissonBayes",
    }
)

_STATSMODELS_FORMULA_FACTORIES: dict[str, str] = {
    "ols": "OLS", "wls": "WLS", "gls": "GLS", "glsar": "GLSAR",
    "logit": "Logit", "probit": "Probit", "mnlogit": "MNLogit",
    "poisson": "Poisson", "negativebinomial": "NegativeBinomial",
    "mixedlm": "MixedLM", "quantreg": "QuantReg", "rlm": "RLM",
    "glm": "GLM", "ordered": "OrderedModel", "tobit": "Tobit",
}

_FACTORIES: dict[str, tuple[str, str]] = {
    "sklearn.pipeline.make_pipeline": ("Pipeline", "wrapper"),
    "sklearn.pipeline.make_union": ("FeatureUnion", "transformer"),
    "sklearn.compose.make_column_transformer": ("ColumnTransformer", "transformer"),
}

_TORCH_WRAPPERS = frozenset(
    {"Sequential", "DataParallel", "DistributedDataParallel", "DataParallel"}
)
_TORCH_LAYERS = frozenset(
    {
        "Module", "Linear", "Bilinear", "LazyLinear", "Conv1d", "Conv2d",
        "Conv3d", "ConvTranspose1d", "ConvTranspose2d", "ConvTranspose3d",
        "LazyConv1d", "LazyConv2d", "LazyConv3d", "BatchNorm1d", "BatchNorm2d",
        "BatchNorm3d", "SyncBatchNorm", "GroupNorm", "LayerNorm", "RMSNorm",
        "InstanceNorm1d", "InstanceNorm2d", "InstanceNorm3d", "LocalResponseNorm",
        "Dropout", "Dropout1d", "Dropout2d", "Dropout3d", "AlphaDropout",
        "FeatureAlphaDropout", "Embedding", "EmbeddingBag", "LSTM", "GRU", "RNN",
        "LSTMCell", "GRUCell", "RNNCell", "MultiheadAttention", "Transformer",
        "TransformerEncoder", "TransformerDecoder", "TransformerEncoderLayer",
        "TransformerDecoderLayer", "ReLU", "ReLU6", "GELU", "SiLU", "Mish",
        "SELU", "CELU", "ELU", "PReLU", "RReLU", "LeakyReLU", "Hardtanh",
        "Hardswish", "Hardsigmoid", "Sigmoid", "Tanh", "Softmax", "Softmax2d",
        "LogSoftmax", "LogSigmoid", "Softplus", "Softshrink", "Softsign",
        "Tanhshrink", "Threshold", "GLU", "MaxPool1d", "MaxPool2d", "MaxPool3d",
        "MaxUnpool1d", "MaxUnpool2d", "MaxUnpool3d", "AvgPool1d", "AvgPool2d",
        "AvgPool3d", "AdaptiveMaxPool1d", "AdaptiveMaxPool2d",
        "AdaptiveMaxPool3d", "AdaptiveAvgPool1d", "AdaptiveAvgPool2d",
        "AdaptiveAvgPool3d", "LPPool1d", "LPPool2d", "FractionalMaxPool2d",
        "FractionalMaxPool3d", "Flatten", "Unflatten", "Upsample",
        "UpsamplingNearest2d", "UpsamplingBilinear2d", "PixelShuffle",
        "PixelUnshuffle", "Pad", "ZeroPad2d", "ConstantPad1d", "ConstantPad2d",
        "ConstantPad3d", "ReflectionPad1d", "ReflectionPad2d", "ReflectionPad3d",
        "ReplicationPad1d", "ReplicationPad2d", "ReplicationPad3d",
        "CircularPad1d", "CircularPad2d", "CircularPad3d", "Identity",
        "ModuleList", "ModuleDict", "ParameterList", "ParameterDict",
        "RNNBase", "LSTMBase", "GRUBase", "CrossMapLRN2d", "LazyInstanceNorm1d",
        "LazyInstanceNorm2d", "LazyInstanceNorm3d",
    }
)

_KERAS_LAYERS = frozenset(
    {
        "Layer", "InputLayer", "Input", "Dense", "Activation",
        "ActivityRegularization", "Add", "Average", "Concatenate", "Dot",
        "Multiply", "Subtract", "Flatten", "Reshape", "Permute", "RepeatVector",
        "Cropping1D", "Cropping2D", "Cropping3D", "UpSampling1D", "UpSampling2D",
        "UpSampling3D", "ZeroPadding1D", "ZeroPadding2D", "ZeroPadding3D",
        "Conv1D", "Conv2D", "Conv3D", "Conv2DTranspose", "Conv3DTranspose",
        "SeparableConv1D", "SeparableConv2D", "DepthwiseConv2D",
        "MaxPooling1D", "MaxPooling2D", "MaxPooling3D", "AveragePooling1D",
        "AveragePooling2D", "AveragePooling3D", "GlobalMaxPooling1D",
        "GlobalMaxPooling2D", "GlobalMaxPooling3D", "GlobalAveragePooling1D",
        "GlobalAveragePooling2D", "GlobalAveragePooling3D", "LSTM", "GRU",
        "SimpleRNN", "Bidirectional", "TimeDistributed", "Embedding", "Dropout",
        "SpatialDropout1D", "SpatialDropout2D", "SpatialDropout3D",
        "AlphaDropout", "GaussianDropout", "GaussianNoise", "BatchNormalization",
        "LayerNormalization", "GroupNormalization", "UnitNormalization",
        "Lambda", "Masking", "Softmax", "ReLU", "LeakyReLU", "PReLU", "ELU",
        "ThresholdedReLU", "Softplus", "Rescaling", "Normalization",
        "CenterCrop", "RandomCrop", "RandomFlip", "RandomRotation",
        "RandomTranslation", "RandomZoom", "RandomContrast", "RandomBrightness",
        "TextVectorization", "StringLookup", "IntegerLookup", "CategoryEncoding",
        "Hashing", "Discretization", "MultiHeadAttention", "Attention",
        "AdditiveAttention", "ConvLSTM1D", "ConvLSTM2D", "ConvLSTM3D",
        "StackedRNNCells", "Wrapper", "Bidirectional",
    }
)
_KERAS_MODELS = frozenset({"Model", "Functional"})
_KERAS_WRAPPERS = frozenset({"Sequential"})

_TRANSFORMERS_KNOWN = frozenset(
    {
        "AutoModel", "AutoModelForCausalLM", "AutoModelForMaskedLM",
        "AutoModelForSequenceClassification", "AutoModelForTokenClassification",
        "AutoModelForQuestionAnswering", "AutoModelForSeq2SeqLM",
        "AutoModelForImageClassification", "AutoModelForSpeechSeq2Seq",
        "AutoModelForVision2Seq", "AutoModelForAudioClassification",
        "AutoModelForObjectDetection", "AutoModelForDepthEstimation",
        "AutoModelForTextEncoding", "AutoModelForZeroShotObjectDetection",
        "BertModel", "BertForSequenceClassification",
        "BertForTokenClassification", "BertForQuestionAnswering",
        "BertForMaskedLM", "RobertaModel", "RobertaForSequenceClassification",
        "DistilBertModel", "DistilBertForSequenceClassification", "GPT2Model",
        "GPT2LMHeadModel", "GPT2ForSequenceClassification", "T5Model",
        "T5ForConditionalGeneration", "T5ForSequenceClassification",
        "LlamaModel", "LlamaForCausalLM", "LlamaForSequenceClassification",
        "MistralForCausalLM", "Qwen2ForCausalLM", "GemmaForCausalLM",
        "ElectraModel", "DebertaV2Model", "XLNetModel", "AlbertModel",
        "MPNetModel", "ViTModel", "ViTForImageClassification", "CLIPModel",
        "CLIPTextModel", "Wav2Vec2Model", "WhisperModel",
        "WhisperForConditionalGeneration",
    }
)

_IMBLEARN_KNOWN = frozenset(
    {
        "SMOTE", "ADASYN", "BorderlineSMOTE", "SVMSMOTE", "KMeansSMOTE",
        "SMOTENC", "SMOTEN", "SMOTEENN", "SMOTETomek", "RandomOverSampler",
        "RandomUnderSampler", "ClusterCentroids", "NearMiss",
        "EditedNearestNeighbours", "RepeatedEditedNearestNeighbours", "AllKNN",
        "CondensedNearestNeighbour", "OneSidedSelection",
        "NeighbourhoodCleaningRule", "InstanceHardnessThreshold", "TomekLinks",
        "BalancedRandomForestClassifier", "EasyEnsembleClassifier",
        "RUSBoostClassifier", "BalancedBaggingClassifier",
    }
)

_WRAPPER_ESTIMATOR_CLASSES = frozenset(
    {
        "GridSearchCV", "RandomizedSearchCV", "HalvingGridSearchCV",
        "HalvingRandomSearchCV", "BaggingClassifier", "BaggingRegressor",
        "AdaBoostClassifier", "AdaBoostRegressor", "OneVsRestClassifier",
        "OneVsOneClassifier", "MultiOutputClassifier", "MultiOutputRegressor",
        "ClassifierChain", "RegressorChain", "CalibratedClassifierCV",
        "SelfTrainingClassifier", "OutputCodeClassifier", "DataParallel",
        "DistributedDataParallel",
    }
)
_WRAPPER_ESTIMATORS_CLASSES = frozenset(
    {"VotingClassifier", "VotingRegressor", "StackingClassifier", "StackingRegressor"}
)

_DYNAMIC_BUILTINS: dict[str, str] = {
    "getattr": "dynamic_getattr",
    "setattr": "dynamic_setattr",
    "delattr": "dynamic_delattr",
    "eval": "dynamic_eval",
    "exec": "dynamic_exec",
    "compile": "dynamic_compile",
    "__import__": "dynamic_import",
}

_DYNAMIC_QUALIFIED: dict[str, str] = {
    "builtins.getattr": "dynamic_getattr",
    "builtins.setattr": "dynamic_setattr",
    "builtins.delattr": "dynamic_delattr",
    "builtins.eval": "dynamic_eval",
    "builtins.exec": "dynamic_exec",
    "builtins.compile": "dynamic_compile",
    "builtins.__import__": "dynamic_import",
    "importlib.import_module": "dynamic_import",
    "importlib.__import__": "dynamic_import",
    "importlib.reload": "dynamic_import",
}

_BENIGN_BUILTINS = frozenset(
    {
        "print", "len", "repr", "str", "type", "isinstance", "issubclass", "id",
        "hasattr", "callable", "dir", "vars", "hash", "format", "list", "tuple",
        "dict", "set", "frozenset", "bool", "int", "float", "sorted", "reversed",
        "range", "enumerate", "zip", "sum", "min", "max", "abs", "any", "all",
        "next", "iter", "map", "filter", "round", "divmod", "pow", "ord", "chr",
        "bytes", "bytearray", "object", "property", "staticmethod", "classmethod",
    }
)

_BENIGN_QUALIFIED = frozenset(
    {
        "copy.copy",
        "copy.deepcopy",
        "joblib.dump",
        "joblib.load",
        "pickle.dump",
        "pickle.dumps",
        "pickle.load",
        "pickle.loads",
        "cloudpickle.dump",
        "cloudpickle.dumps",
        "torch.save",
        "torch.load",
    }
)


def _label_for(root: str) -> str | None:
    return _ML_PACKAGE_LABELS.get(root)


def _provenance_reason(root: str, label: str) -> str:
    return f"imported from {label} ({root})"


def _make_detection(
    *,
    cls: str,
    role: str,
    rule: str,
    package: str | None,
    module: str | None,
    reasons: list[str],
    factory: bool = False,
    class_method_factory: str | None = None,
) -> dict[str, Any]:
    detection: dict[str, Any] = {
        "class": cls,
        "package": package,
        "module": module,
        "rule": rule,
        "reasons": reasons,
        "role": role,
    }
    if factory:
        detection["factory"] = True
    if class_method_factory:
        detection["class_method_factory"] = class_method_factory
    return detection


def _detect_sklearn(qualified: str, root: str, label: str) -> dict[str, Any] | None:
    cls = qualified.rsplit(".", 1)[-1]
    module = qualified.rsplit(".", 1)[0] if "." in qualified else root
    reason = _provenance_reason(root, label)
    if cls in _SKLEARN_KNOWN:
        role = _SKLEARN_KNOWN[cls]
        noun = {"estimator": "estimator/model", "wrapper": "wrapper estimator", "transformer": "transformer/preprocessor"}[role]
        return _make_detection(
            cls=cls,
            role=role,
            rule="known_class",
            package=root,
            module=module,
            reasons=[reason, f"{cls} is a known {label} {noun}"],
        )
    if cls in _SKLEARN_BASES or cls.endswith("Mixin"):
        return None
    if cls.endswith(_SKLEARN_NON_MODEL_SUFFIXES):
        return None
    for suffix in _SKLEARN_TRANSFORMER_SUFFIXES:
        if cls.endswith(suffix):
            return _make_detection(
                cls=cls,
                role="transformer",
                rule="framework_class_pattern",
                package=root,
                module=module,
                reasons=[reason, f"class name {cls!r} matches transformer/preprocessor pattern '*{suffix}'"],
            )
    for suffix in _SKLEARN_ESTIMATOR_SUFFIXES:
        if cls.endswith(suffix):
            return _make_detection(
                cls=cls,
                role="estimator",
                rule="framework_class_pattern",
                package=root,
                module=module,
                reasons=[reason, f"class name {cls!r} matches estimator pattern '*{suffix}'"],
            )
    return None


def _detect_gradient(root: str, qualified: str, label: str) -> dict[str, Any] | None:
    cls = qualified.rsplit(".", 1)[-1]
    module = qualified.rsplit(".", 1)[0] if "." in qualified else root
    reason = _provenance_reason(root, label)
    if cls in _GRADIENT_KNOWN[root]:
        return _make_detection(
            cls=cls,
            role="estimator",
            rule="known_class",
            package=root,
            module=module,
            reasons=[reason, f"{cls} is a known {label} model/booster"],
        )
    for suffix in ("Classifier", "Regressor", "Ranker", "Booster", "Model"):
        if cls.endswith(suffix):
            return _make_detection(
                cls=cls,
                role="estimator",
                rule="framework_class_pattern",
                package=root,
                module=module,
                reasons=[reason, f"class name {cls!r} matches model pattern '*{suffix}'"],
            )
    return None


def _detect_statsmodels(qualified: str, root: str, label: str) -> dict[str, Any] | None:
    cls = qualified.rsplit(".", 1)[-1]
    module = qualified.rsplit(".", 1)[0] if "." in qualified else root
    reason = _provenance_reason(root, label)
    if cls in _STATSMODELS_KNOWN:
        return _make_detection(
            cls=cls,
            role="estimator",
            rule="known_class",
            package=root,
            module=module,
            reasons=[reason, f"{cls} is a known {label} model class"],
        )
    if cls.endswith("Model"):
        return _make_detection(
            cls=cls,
            role="estimator",
            rule="framework_class_pattern",
            package=root,
            module=module,
            reasons=[reason, f"class name {cls!r} matches model pattern '*Model'"],
        )
    return None


def _detect_torch(qualified: str, root: str, label: str) -> dict[str, Any] | None:
    module = qualified.rsplit(".", 1)[0] if "." in qualified else root
    cls = qualified.rsplit(".", 1)[-1]
    if not (module == "torch.nn" or module.startswith("torch.nn.")):
        return None
    segments = module.split(".")[2:]
    blocked = {"functional", "init", "utils", "backends", "qat", "quantized", "intrinsic", "pruning"}
    if any(segment in blocked for segment in segments):
        return None
    reason = _provenance_reason(root, label)
    if cls in _TORCH_WRAPPERS:
        return _make_detection(
            cls=cls,
            role="wrapper",
            rule="known_class",
            package=root,
            module=module,
            reasons=[reason, f"{cls} is a known {label} container/wrapper"],
        )
    if cls in _TORCH_LAYERS:
        return _make_detection(
            cls=cls,
            role="layer",
            rule="known_class",
            package=root,
            module=module,
            reasons=[reason, f"{cls} is a known {label} layer/module class"],
        )
    if cls.endswith(("Loss", "Criterion", "Error", "Exception")):
        return None
    if cls[:1].isupper():
        return _make_detection(
            cls=cls,
            role="layer",
            rule="framework_namespace",
            package=root,
            module=module,
            reasons=[reason, f"{cls!r} is defined under the {module} namespace (neural-network layer/component)"],
        )
    return None


def _detect_keras(qualified: str, root: str, label: str) -> dict[str, Any] | None:
    module = qualified.rsplit(".", 1)[0] if "." in qualified else root
    cls = qualified.rsplit(".", 1)[-1]
    if root == "tensorflow" and not (module == "tensorflow.keras" or module.startswith("tensorflow.keras.")):
        return None
    if root == "tf_keras" and not (module == "tf_keras" or module.startswith("tf_keras.")):
        return None
    if root == "keras" and not (module == "keras" or module.startswith("keras.")):
        return None
    segments = set(module.split("."))
    blocked = {
        "optimizers", "losses", "metrics", "callbacks", "utils", "backend",
        "datasets", "saving", "export", "dtypes", "ops", "config",
        "initializers", "regularizers", "constraints", "activations",
    }
    if segments & blocked:
        return None
    reason = _provenance_reason(root, label)
    if cls in _KERAS_WRAPPERS:
        return _make_detection(
            cls=cls,
            role="wrapper",
            rule="known_class",
            package=root,
            module=module,
            reasons=[reason, f"{cls} is a known {label} model wrapper"],
        )
    if cls in _KERAS_MODELS:
        return _make_detection(
            cls=cls,
            role="estimator",
            rule="known_class",
            package=root,
            module=module,
            reasons=[reason, f"{cls} is a known {label} model base class"],
        )
    if cls in _KERAS_LAYERS:
        return _make_detection(
            cls=cls,
            role="layer",
            rule="known_class",
            package=root,
            module=module,
            reasons=[reason, f"{cls} is a known {label} layer"],
        )
    if ".applications." in module or module.endswith(".applications"):
        if cls[:1].isupper() and not cls.endswith(("Loss", "Error")):
            return _make_detection(
                cls=cls,
                role="estimator",
                rule="framework_namespace",
                package=root,
                module=module,
                reasons=[reason, f"{cls!r} is defined under {module} (pretrained model)"],
            )
    if module.endswith(".layers") or ".layers." in module:
        if cls[:1].isupper() and not cls.startswith(("_",)) and not cls.endswith(("Loss", "Metric", "Callback", "Optimizer")):
            return _make_detection(
                cls=cls,
                role="layer",
                rule="framework_namespace",
                package=root,
                module=module,
                reasons=[reason, f"{cls!r} is defined under {module} (neural-network layer namespace)"],
            )
    for suffix in ("Classifier", "Regressor", "Model", "Net", "Network"):
        if cls.endswith(suffix) and not cls.endswith(("Loss", "Mixin", "Base")):
            return _make_detection(
                cls=cls,
                role="estimator",
                rule="framework_class_pattern",
                package=root,
                module=module,
                reasons=[reason, f"class name {cls!r} matches model pattern '*{suffix}'"],
            )
    return None


def _detect_transformers(qualified: str, root: str, label: str) -> dict[str, Any] | None:
    cls = qualified.rsplit(".", 1)[-1]
    module = qualified.rsplit(".", 1)[0] if "." in qualified else root
    reason = _provenance_reason(root, label)
    if cls in _TRANSFORMERS_KNOWN:
        return _make_detection(
            cls=cls,
            role="estimator",
            rule="known_class",
            package=root,
            module=module,
            reasons=[reason, f"{cls} is a known {label} model class"],
        )
    if "For" in cls or cls.endswith(("LMHeadModel", "Model", "CausalLM", "MaskedLM", "Seq2SeqLM", "Classification")):
        return _make_detection(
            cls=cls,
            role="estimator",
            rule="framework_class_pattern",
            package=root,
            module=module,
            reasons=[reason, f"class name {cls!r} follows {label} model naming"],
        )
    return None


def _detect_lightning(qualified: str, root: str, label: str) -> dict[str, Any] | None:
    cls = qualified.rsplit(".", 1)[-1]
    module = qualified.rsplit(".", 1)[0] if "." in qualified else root
    if cls == "LightningModule":
        return _make_detection(
            cls=cls,
            role="estimator",
            rule="known_class",
            package=root,
            module=module,
            reasons=[_provenance_reason(root, label), f"{cls} is the {label} model base class"],
        )
    return None


def _detect_imblearn(qualified: str, root: str, label: str) -> dict[str, Any] | None:
    cls = qualified.rsplit(".", 1)[-1]
    module = qualified.rsplit(".", 1)[0] if "." in qualified else root
    reason = _provenance_reason(root, label)
    if cls in _IMBLEARN_KNOWN:
        return _make_detection(
            cls=cls,
            role="estimator",
            rule="known_class",
            package=root,
            module=module,
            reasons=[reason, f"{cls} is a known {label} sampler/estimator"],
        )
    for suffix in ("Classifier", "Regressor", "Sampler", "SMOTE", "MOTE"):
        if cls.endswith(suffix):
            return _make_detection(
                cls=cls,
                role="estimator",
                rule="framework_class_pattern",
                package=root,
                module=module,
                reasons=[reason, f"class name {cls!r} matches sampler/model pattern '*{suffix}'"],
            )
    return None


def _detect_imported_model(qualified: str) -> dict[str, Any] | None:
    """Recognise a model class/factory from its fully qualified import origin."""

    if not qualified:
        return None
    root = qualified.split(".", 1)[0]
    label = _label_for(root)
    if label is None:
        return None
    if root == "sklearn":
        return _detect_sklearn(qualified, root, label)
    if root in _GRADIENT_KNOWN:
        return _detect_gradient(root, qualified, label)
    if root == "statsmodels":
        return _detect_statsmodels(qualified, root, label)
    if root == "torch":
        return _detect_torch(qualified, root, label)
    if root in {"keras", "tensorflow", "tf_keras"}:
        return _detect_keras(qualified, root, label)
    if root == "transformers":
        return _detect_transformers(qualified, root, label)
    if root in {"pytorch_lightning", "lightning"}:
        return _detect_lightning(qualified, root, label)
    if root in {"imblearn", "imbalanced_learn"}:
        return _detect_imblearn(qualified, root, label)
    return None


def _detect_factory(qualified: str) -> dict[str, Any] | None:
    """Recognise module-level factory functions that construct a model."""

    if qualified in _FACTORIES:
        cls, role = _FACTORIES[qualified]
        root = qualified.split(".", 1)[0]
        label = _label_for(root)
        module = qualified.rsplit(".", 1)[0]
        return _make_detection(
            cls=cls,
            role=role,
            rule="known_factory",
            package=root,
            module=module,
            reasons=[
                _provenance_reason(root, label or root),
                f"factory function {qualified} constructs a {label or root} {cls}",
            ],
            factory=True,
        )
    if qualified.startswith("statsmodels.formula.api."):
        fn = qualified.rsplit(".", 1)[-1]
        cls = _STATSMODELS_FORMULA_FACTORIES.get(fn)
        if cls is not None:
            root = "statsmodels"
            module = qualified.rsplit(".", 1)[0]
            return _make_detection(
                cls=cls,
                role="estimator",
                rule="known_factory",
                package=root,
                module=module,
                reasons=[
                    _provenance_reason(root, "statsmodels"),
                    f"factory function {qualified} constructs a statsmodels {cls} model",
                ],
                factory=True,
            )
    return None


def _detect_class_method_factory(base_qualified: str, attr: str) -> dict[str, Any] | None:
    """Recognise ``KnownModelClass.from_pretrained(...)``-style constructors."""

    if attr not in {"from_pretrained", "from_formula", "from_config"}:
        return None
    base = _detect_imported_model(base_qualified)
    if base is None or base.get("factory"):
        return None
    package = base["package"]
    label = _label_for(package) if package else package
    reasons = [
        f"classmethod {attr}() on known model class {base_qualified} "
        f"constructs a {label or package} {base['class']}",
    ]
    if package and label:
        reasons.append(_provenance_reason(package, label))
    return _make_detection(
        cls=base["class"],
        role=base["role"],
        rule="known_class_method_factory",
        package=package,
        module=base["module"],
        reasons=reasons,
        factory=True,
        class_method_factory=attr,
    )


def _base_hint(qualified: str) -> dict[str, str] | None:
    """Classify a base class for local subclass detection."""

    if not qualified:
        return None
    cls = qualified.rsplit(".", 1)[-1]
    parts = qualified.split(".")
    root = parts[0]
    if root == "sklearn" and cls in {"BaseEstimator"}:
        return {"kind": "sklearn_base", "role": "sklearn_base", "label": "sklearn.base.BaseEstimator"}
    if root == "sklearn" and cls in {"ClassifierMixin", "RegressorMixin", "ClusterMixin", "BiclusterMixin"}:
        return {"kind": "sklearn_mixin", "role": "estimator", "label": f"scikit-learn {cls}"}
    if root == "sklearn" and cls == "TransformerMixin":
        return {"kind": "sklearn_mixin", "role": "transformer", "label": "scikit-learn TransformerMixin"}
    if root == "torch" and qualified == "torch.nn.Module":
        return {"kind": "model_base", "role": "estimator", "label": "torch.nn.Module", "torch_module": "1"}
    if root == "torch" and qualified == "torch.nn.Sequential":
        return {"kind": "wrapper", "role": "wrapper", "label": "torch.nn.Sequential", "torch_module": "1"}
    if root in {"keras", "tensorflow", "tf_keras"}:
        if cls == "Model":
            return {"kind": "model_base", "role": "estimator", "label": f"{root} Model"}
        if cls == "Sequential":
            return {"kind": "wrapper", "role": "wrapper", "label": f"{root} Sequential"}
        if cls == "Layer":
            return {"kind": "layer_base", "role": "layer", "label": f"{root} Layer"}
    if root in {"pytorch_lightning", "lightning"} and cls == "LightningModule":
        return {"kind": "model_base", "role": "estimator", "label": f"{label_for(root)} LightningModule"}
    if root == "sklearn" and cls in {"Pipeline"}:
        return {"kind": "wrapper", "role": "wrapper", "label": "sklearn.pipeline.Pipeline"}
    detection = _detect_imported_model(qualified)
    if detection is None:
        return None
    if detection["rule"] == "known_factory":
        return None
    if detection["role"] == "wrapper":
        return {"kind": "wrapper", "role": "wrapper", "label": qualified}
    if detection["role"] == "estimator":
        return {"kind": "model", "role": "estimator", "label": qualified}
    if detection["role"] == "transformer":
        return {"kind": "model", "role": "transformer", "label": qualified}
    if detection["role"] == "layer":
        return {"kind": "layer", "role": "layer", "label": qualified}
    return None


def _wrapper_spec_for(class_name: str, package: str | None) -> str | None:
    if class_name == "Pipeline":
        return "pipeline_steps"
    if class_name == "GridSearchCV" or class_name == "RandomizedSearchCV":
        return "estimator"
    if class_name in {"HalvingGridSearchCV", "HalvingRandomSearchCV"}:
        return "estimator"
    if class_name in _WRAPPER_ESTIMATORS_CLASSES:
        return "estimators"
    if class_name in _WRAPPER_ESTIMATOR_CLASSES:
        return "estimator"
    if class_name == "TransformedTargetRegressor":
        return "regressor"
    if class_name == "Sequential" and package in {"torch", "keras", "tensorflow", "tf_keras"}:
        return "layers"
    if class_name == "ColumnTransformer":
        return "column_transformers"
    if class_name == "FeatureUnion":
        return "feature_union"
    return None


# ---------------------------------------------------------------------------
# Small static helpers
# ---------------------------------------------------------------------------


def _method_category(method: str) -> str | None:
    if method in TRAINING_METHODS:
        return "training"
    if method in PREDICTION_METHODS:
        return "prediction"
    return None


def _source_text(node: ast.AST | None, limit: int = 180) -> str:
    """Render an AST fragment as compact source text without executing it."""

    if node is None:
        return ""
    try:
        text = ast.unparse(node)
    except Exception:  # pragma: no cover - ast.unparse is robust but be safe
        text = node.__class__.__name__
    text = " ".join(text.split())
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def _dotted_name(node: ast.AST) -> str | None:
    parts: list[str] = []
    current: ast.AST = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        return ".".join(reversed(parts))
    return None


def _json_literal(value: Any, *, depth: int = 0) -> tuple[bool, Any]:
    """Convert a literal AST value into a JSON-safe value when possible."""

    if depth > 8:
        return False, None
    if value is None or isinstance(value, bool) or isinstance(value, str):
        return True, value
    if isinstance(value, int):
        return True, value
    if isinstance(value, float):
        if math.isfinite(value):
            return True, value
        return True, repr(value)
    if isinstance(value, complex):
        return True, repr(value)
    if isinstance(value, (bytes, bytearray)):
        return True, f"<bytes:{len(value)}>"
    if isinstance(value, (list, tuple)):
        out: list[Any] = []
        for item in value[:100]:
            ok, converted = _json_literal(item, depth=depth + 1)
            out.append(converted if ok else "<expr>")
        return True, out
    if isinstance(value, (set, frozenset)):
        converted_items = []
        for item in value:
            ok, converted = _json_literal(item, depth=depth + 1)
            if not ok:
                return False, None
            converted_items.append(converted)
        return True, sorted(converted_items, key=lambda item: repr(item))
    if isinstance(value, dict):
        out_dict: dict[str, Any] = {}
        for key, item in list(value.items())[:100]:
            if isinstance(key, (str, int, float, bool)) or key is None:
                key_text = str(key)
            else:
                key_text = repr(key)
            ok, converted = _json_literal(item, depth=depth + 1)
            if not ok:
                return False, None
            out_dict[key_text] = converted
        return True, out_dict
    if value is Ellipsis:
        return True, "..."
    return False, None


def _static_literal(node: ast.AST | None) -> tuple[bool, Any]:
    if node is None:
        return False, None
    if isinstance(node, ast.Constant):
        return _json_literal(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        ok, value = _static_literal(node.operand)
        if ok and isinstance(value, (int, float)) and not isinstance(value, bool):
            return True, (-value if isinstance(node.op, ast.USub) else value)
        return False, None
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        items = []
        for element in node.elts:
            ok, converted = _static_literal(element)
            if not ok:
                return False, None
            items.append(converted)
        if isinstance(node, ast.Set):
            return True, sorted(items, key=lambda item: repr(item))
        return True, items
    if isinstance(node, ast.Dict):
        result: dict[str, Any] = {}
        for key_node, value_node in zip(node.keys, node.values):
            if key_node is None:
                return False, None
            ok_key, key = _static_literal(key_node)
            ok_val, value = _static_literal(value_node)
            if not ok_key or not ok_val:
                return False, None
            if not isinstance(key, (str, int, float, bool)) and key is not None:
                return False, None
            result[str(key)] = value
        return True, result
    return False, None


def _call_params(call: ast.Call) -> tuple[dict[str, Any], list[Any], bool]:
    params: dict[str, Any] = {}
    positional: list[Any] = []
    dynamic = False
    for arg in call.args:
        if isinstance(arg, ast.Starred):
            positional.append("<starred>")
            dynamic = True
            continue
        ok, value = _static_literal(arg)
        if ok:
            positional.append(value)
        else:
            positional.append("<expr>")
            dynamic = True
    for keyword in call.keywords:
        if keyword.arg is None:
            ok, value = _static_literal(keyword.value)
            if ok and isinstance(value, dict):
                params.update(value)
            else:
                params["**"] = "<expr>"
            dynamic = True
            continue
        ok, value = _static_literal(keyword.value)
        if ok:
            params[keyword.arg] = value
        else:
            params[keyword.arg] = "<expr>"
            dynamic = True
    return params, positional, dynamic


def _static_truth(node: ast.AST) -> bool | None:
    """Return a definite truth value only for simple literal conditions."""

    if isinstance(node, ast.Constant):
        try:
            return bool(node.value)
        except Exception:
            return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = _static_truth(node.operand)
        return None if inner is None else not inner
    return None


def _decorator_info(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[bool, bool]:
    staticmethod = False
    classmethod = False
    for decorator in node.decorator_list:
        name: str | None = None
        if isinstance(decorator, ast.Name):
            name = decorator.id
        elif isinstance(decorator, ast.Attribute):
            name = decorator.attr
        if name == "staticmethod":
            staticmethod = True
        elif name == "classmethod":
            classmethod = True
    return staticmethod, classmethod


# ---------------------------------------------------------------------------
# Internal value, model, scope and summary records
# ---------------------------------------------------------------------------


@dataclass
class Value:
    """Symbolic value produced by static expression evaluation."""

    kind: str
    model_id: int | None = None
    model_class: str | None = None
    qualified: str | None = None
    name: str | None = None
    local_class: str | None = None
    class_info: "ClassInfo | None" = None
    summary: "CallableSummary | None" = None
    param_owner: "CallableSummary | None" = None
    param_index: int | None = None
    param_name: str | None = None
    param_path: str | None = None
    items: list["Value"] | None = None
    reason: str | None = None
    tainted: str | None = None
    via: str | None = None
    evidence: str | None = None
    candidates: list["Value"] | None = None
    may_be_unbound: bool = False


@dataclass
class ModelInfo:
    uid: int
    cls: str
    qualified_name: str
    role: str
    detection: dict[str, Any]
    factory: bool
    line: int
    column: int
    scope: str
    scope_kind: str
    wrapper_spec: str | None = None
    variable: str | None = None
    bindings: list[str] = field(default_factory=list)
    container_uid: int | None = None
    container_ref: str | None = None
    children: list[tuple[int, str]] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    positional_args: list[Any] = field(default_factory=list)
    dynamic: bool = False

    def add_binding(self, path: str) -> None:
        if path and path not in self.bindings:
            self.bindings.append(path)


@dataclass
class ParamCall:
    param_index: int
    param_name: str
    parameter_path: str
    method: str
    category: str
    basis: str
    line: int
    column: int
    scope: str
    receiver_text: str
    confidence: str


@dataclass
class ParamFlow:
    from_param_index: int
    callee: "CallableSummary"
    to_param_index: int
    line: int
    column: int
    scope: str


@dataclass
class ParamUnknown:
    param_index: int
    parameter_path: str
    callee_text: str
    line: int
    column: int
    scope: str


@dataclass
class CallableSummary:
    node: ast.AST
    qualname: str
    display_name: str
    class_qualname: str | None
    scope: str
    line: int
    column: int
    positional_params: list[str]
    kwonly_params: list[str]
    vararg: str | None
    kwarg: str | None
    is_method: bool
    is_staticmethod: bool
    is_classmethod: bool
    is_async: bool = False
    calls: list[ParamCall] = field(default_factory=list)
    flows: list[ParamFlow] = field(default_factory=list)
    unknown: list[ParamUnknown] = field(default_factory=list)

    @property
    def params(self) -> list[str]:
        return [*self.positional_params, *self.kwonly_params]

    @property
    def param_positions(self) -> dict[str, int]:
        positions = {name: index for index, name in enumerate(self.params)}
        return positions

    @property
    def self_offset(self) -> int:
        return 1 if self.is_method and not self.is_staticmethod else 0

    def param_name(self, index: int) -> str:
        names = self.params
        if 0 <= index < len(names):
            return names[index]
        return f"param{index}"


@dataclass
class ClassInfo:
    node: ast.ClassDef
    qualname: str
    name: str
    module_level: bool
    parent_scope_kind: str
    methods: dict[str, CallableSummary] = field(default_factory=dict)
    method_nodes: list[ast.AST] = field(default_factory=list)
    attrs: dict[str, Any] = field(default_factory=dict)
    bases_analyzed: bool = False
    body_analyzed: bool = False
    init_analyzed: bool = False
    ml_role: str | None = None
    detection: dict[str, Any] | None = None
    wrapper_spec: str | None = None
    base_infos: list["ClassInfo"] = field(default_factory=list)
    base_qualified_names: list[str] = field(default_factory=list)
    analyzing_bases: bool = False
    methods_done: set[int] = field(default_factory=set)


class Env:
    """Lexical scope with optional per-class ``self`` attribute overlay."""

    __slots__ = ("bindings", "parent", "scope", "scope_kind", "self_state", "self_class_qualname")

    def __init__(
        self,
        scope: str,
        scope_kind: str,
        parent: "Env | None" = None,
        self_state: dict[str, Any] | None = None,
        self_class_qualname: str | None = None,
    ) -> None:
        self.bindings: dict[str, Value] = {}
        self.parent = parent
        self.scope = scope
        self.scope_kind = scope_kind
        self.self_state = self_state
        self.self_class_qualname = self_class_qualname

    def lookup(self, name: str) -> Value | None:
        env: Env | None = self
        while env is not None:
            value = env.bindings.get(name)
            if value is not None:
                return value
            env = env.parent
        return None

    def lookup_dotted(self, key: str) -> Value | None:
        env: Env | None = self
        while env is not None:
            value = env.bindings.get(key)
            if value is not None:
                return value
            env = env.parent
        return None

    def find_self_env(self) -> "Env | None":
        env: Env | None = self
        while env is not None:
            if env.self_state is not None:
                return env
            env = env.parent
        return None

    def find_self_attr(self, attr: str) -> Value | None:
        env: Env | None = self
        while env is not None:
            if env.self_state is not None and attr in env.self_state:
                return env.self_state[attr]
            env = env.parent
        return None

    def copy(self) -> "Env":
        clone = Env(
            self.scope,
            self.scope_kind,
            self.parent,
            dict(self.self_state) if self.self_state is not None else None,
            self.self_class_qualname,
        )
        clone.bindings = dict(self.bindings)
        return clone


@dataclass
class _WalkContext:
    """Bookkeeping for one statement walk (module, function, class or summary)."""

    kind: str
    summary: CallableSummary | None = None
    class_info: ClassInfo | None = None
    method_parent_env: Env | None = None
    pending_functions: list[ast.AST] = field(default_factory=list)


class _Analyzer:
    """Single-pass collector of static model evidence.  Never executes source."""

    def __init__(
        self,
        tree: ast.Module,
        source: str,
        path: str,
        *,
        max_chars: int = MAX_SOURCE_CHARS,
        max_nodes: int = MAX_NODES,
        node_count: int = 0,
    ) -> None:
        self.tree = tree
        self.source = source
        self.path = path
        self.max_chars = max_chars
        self.max_nodes = max_nodes
        self.node_count = node_count

        # Output accumulators (raw records keep private ordering/uid keys until
        # _finalize assigns public model ids and strips internal fields).
        self.imports: list[dict[str, Any]] = []
        self.aliases: list[dict[str, Any]] = []
        self.models: dict[int, ModelInfo] = {}
        self.calls: list[dict[str, Any]] = []
        self.reassignments: list[dict[str, Any]] = []
        self.unresolved: list[dict[str, Any]] = []
        self.uncertainties: list[dict[str, Any]] = []

        self._next_uid = 1
        self._seq = 0

        # Definitions, summaries and class metadata.
        self.summaries: dict[int, CallableSummary] = {}
        self.summary_order: list[CallableSummary] = []
        self.class_infos: dict[int, ClassInfo] = {}
        self.class_by_qualname: dict[str, ClassInfo] = {}
        self.module_classes: list[ClassInfo] = []
        self.summary_methods: dict[str, dict[str, CallableSummary]] = {}

        # Scopes.
        self.module_env = Env("module", "module")
        self.summary_module_env = Env("module", "module")
        self.prescan_import_ids: set[int] = set()
        self.prescan_import_nodes: list[ast.AST] = []
        self._module_pending: list[ast.AST] = []

        # Mode flags for the shared expression/call evaluator.
        self.summary_mode = False
        self.current_summary: CallableSummary | None = None
        self.current_function_summary: CallableSummary | None = None

    # -- small utilities ---------------------------------------------------

    def _bump(self) -> int:
        self._seq += 1
        return self._seq

    @staticmethod
    def _loc(line: int | None) -> str | None:
        return f"line={line}" if line is not None else None

    @staticmethod
    def _node_loc(node: ast.AST) -> tuple[int, int]:
        return int(getattr(node, "lineno", 0) or 0), int(getattr(node, "col_offset", 0) or 0)

    def _add_uncertainty(
        self,
        code: str,
        message: str,
        *,
        line: int | None,
        column: int = 0,
        scope: str | None,
        severity: str = "info",
        kind: str = "caveat",
    ) -> None:
        self.uncertainties.append(
            {
                "code": code,
                "message": message,
                "line": line,
                "locator": self._loc(line),
                "scope": scope,
                "severity": severity,
                "kind": kind,
                "_col": column,
                "_seq": self._bump(),
            }
        )

    def _add_unresolved(
        self,
        reason: str,
        message: str,
        *,
        line: int | None,
        column: int = 0,
        scope: str | None,
        expression: str | None = None,
        detail: dict[str, Any] | None = None,
        mirror_uncertainty: bool = True,
    ) -> None:
        self.unresolved.append(
            {
                "reason": reason,
                "message": message,
                "line": line,
                "locator": self._loc(line),
                "scope": scope,
                "expression": expression,
                "detail": detail or {},
                "_col": column,
                "_seq": self._bump(),
            }
        )
        if mirror_uncertainty and not self.summary_mode:
            self._add_uncertainty(
                reason,
                message,
                line=line,
                column=column,
                scope=scope,
                severity="warning",
                kind="unresolved",
            )

    # -- definition collection --------------------------------------------

    def _collect_definitions(self) -> None:
        def walk_statements(
            statements: Iterable[ast.stmt],
            prefix: str,
            scope_kind: str,
            class_info: ClassInfo | None,
            class_qualname: str | None,
        ) -> None:
            for stmt in statements:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qualname = f"{prefix}.{stmt.name}" if prefix else stmt.name
                    staticmethod, classmethod = _decorator_info(stmt)
                    is_method = scope_kind == "class" and class_info is not None
                    arguments = stmt.args
                    positional = [
                        arg.arg
                        for arg in [*arguments.posonlyargs, *arguments.args]
                    ]
                    kwonly = [arg.arg for arg in arguments.kwonlyargs]
                    summary = CallableSummary(
                        node=stmt,
                        qualname=qualname,
                        display_name=stmt.name,
                        class_qualname=class_qualname if is_method else None,
                        scope=f"function:{qualname}",
                        line=int(stmt.lineno),
                        column=int(stmt.col_offset),
                        positional_params=positional,
                        kwonly_params=kwonly,
                        vararg=arguments.vararg.arg if arguments.vararg else None,
                        kwarg=arguments.kwarg.arg if arguments.kwarg else None,
                        is_method=is_method,
                        is_staticmethod=staticmethod,
                        is_classmethod=classmethod,
                        is_async=isinstance(stmt, ast.AsyncFunctionDef),
                    )
                    self.summaries[id(stmt)] = summary
                    self.summary_order.append(summary)
                    if is_method and class_info is not None:
                        class_info.method_nodes.append(stmt)
                        class_info.methods[stmt.name] = summary
                    walk_statements(
                        stmt.body,
                        qualname,
                        "function",
                        None,
                        None,
                    )
                elif isinstance(stmt, ast.ClassDef):
                    qualname = f"{prefix}.{stmt.name}" if prefix else stmt.name
                    module_level = scope_kind == "module" and prefix == ""
                    info = ClassInfo(
                        node=stmt,
                        qualname=qualname,
                        name=stmt.name,
                        module_level=module_level,
                        parent_scope_kind=scope_kind,
                    )
                    self.class_infos[id(stmt)] = info
                    self.class_by_qualname[qualname] = info
                    if module_level:
                        self.module_classes.append(info)
                    walk_statements(
                        stmt.body,
                        qualname,
                        "class",
                        info,
                        qualname,
                    )
                elif isinstance(stmt, ast.If):
                    walk_statements(stmt.body, prefix, scope_kind, class_info, class_qualname)
                    walk_statements(stmt.orelse, prefix, scope_kind, class_info, class_qualname)
                elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                    walk_statements(stmt.body, prefix, scope_kind, class_info, class_qualname)
                    walk_statements(stmt.orelse, prefix, scope_kind, class_info, class_qualname)
                elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                    walk_statements(stmt.body, prefix, scope_kind, class_info, class_qualname)
                elif isinstance(stmt, ast.Try):
                    walk_statements(stmt.body, prefix, scope_kind, class_info, class_qualname)
                    for handler in stmt.handlers:
                        walk_statements(handler.body, prefix, scope_kind, class_info, class_qualname)
                    walk_statements(stmt.orelse, prefix, scope_kind, class_info, class_qualname)
                    walk_statements(stmt.finalbody, prefix, scope_kind, class_info, class_qualname)
                elif isinstance(stmt, ast.Match):
                    for case in stmt.cases:
                        walk_statements(case.body, prefix, scope_kind, class_info, class_qualname)

        walk_statements(self.tree.body, "", "module", None, None)
        for info in self.class_infos.values():
            self.summary_methods[info.qualname] = dict(info.methods)

    # -- import handling ---------------------------------------------------

    def _process_import(self, node: ast.AST, env: Env, scope: str, *, record: bool | None = None) -> None:
        if self.summary_mode:
            record = False
        elif record is None:
            record = True
        assert record is not None
        line, column = self._node_loc(node)
        locator = self._loc(line)
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                asname = alias.asname
                package = name.split(".", 1)[0]
                if asname:
                    bound = asname
                    env_qualified = name
                else:
                    bound = package
                    env_qualified = bound
                env.bindings[bound] = Value(
                    kind="import",
                    qualified=env_qualified,
                    name=bound,
                    via="module",
                    evidence=f"import {name}" + (f" as {asname}" if asname else ""),
                )
                if record:
                    self.imports.append(
                        {
                            "kind": "import",
                            "module": name,
                            "name": None,
                            "alias": asname,
                            "bound_name": bound,
                            "target": name,
                            "package": package,
                            "level": 0,
                            "line": line,
                            "locator": locator,
                            "scope": scope,
                            "_col": column,
                            "_seq": self._bump(),
                        }
                    )
                    if asname:
                        self.aliases.append(
                            {
                                "kind": "import_module",
                                "name": asname,
                                "target": name,
                                "target_kind": "module",
                                "source": name,
                                "model_uid": None,
                                "class": None,
                                "qualified_name": None,
                                "line": line,
                                "locator": locator,
                                "scope": scope,
                                "evidence": f"import {name} as {asname}",
                                "_col": column,
                                "_seq": self._bump(),
                            }
                        )
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            level = int(node.level or 0)
            prefix = "." * level + (f"{module}." if module else "")
            for alias in node.names:
                name = alias.name
                asname = alias.asname
                if name == "*":
                    target = prefix + "*"
                    package = None if level else (module.split(".", 1)[0] if module else None)
                    if record:
                        self.imports.append(
                            {
                                "kind": "from",
                                "module": module,
                                "name": "*",
                                "alias": None,
                                "bound_name": None,
                                "target": target,
                                "package": package,
                                "level": level,
                                "line": line,
                                "locator": locator,
                                "scope": scope,
                                "_col": column,
                                "_seq": self._bump(),
                            }
                        )
                        self._add_unresolved(
                            "star_import",
                            f"Star import from {prefix.rstrip('.') or '.'} at line {line} cannot be resolved statically; "
                            "names imported by '*' are treated as unresolved.",
                            line=line,
                            column=column,
                            scope=scope,
                            expression=f"from {'.' * level}{module} import *",
                            detail={"module": module, "level": level},
                        )
                    continue
                target = prefix + name
                bound = asname or name
                package = None if level else (module.split(".", 1)[0] if module else None)
                env.bindings[bound] = Value(
                    kind="import",
                    qualified=target,
                    name=bound,
                    via="symbol",
                    evidence=f"from {'.' * level}{module} import {name}" + (f" as {asname}" if asname else ""),
                )
                if record:
                    self.imports.append(
                        {
                            "kind": "from",
                            "module": module,
                            "name": name,
                            "alias": asname,
                            "bound_name": bound,
                            "target": target,
                            "package": package,
                            "level": level,
                            "line": line,
                            "locator": locator,
                            "scope": scope,
                            "_col": column,
                            "_seq": self._bump(),
                        }
                    )
                    if asname:
                        self.aliases.append(
                            {
                                "kind": "import_symbol",
                                "name": asname,
                                "target": target,
                                "target_kind": "symbol",
                                "source": name,
                                "model_uid": None,
                                "class": None,
                                "qualified_name": None,
                                "line": line,
                                "locator": locator,
                                "scope": scope,
                                "evidence": f"from {'.' * level}{module} import {name} as {asname}",
                                "_col": column,
                                "_seq": self._bump(),
                            }
                        )

    def _prescan_module_imports(self) -> None:
        def visit(statements: Iterable[ast.stmt]) -> None:
            for stmt in statements:
                if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                    self.prescan_import_ids.add(id(stmt))
                    self.prescan_import_nodes.append(stmt)
                    self._process_import(stmt, self.module_env, "module", record=True)
                elif isinstance(stmt, ast.If):
                    visit(stmt.body)
                    visit(stmt.orelse)
                elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                    visit(stmt.body)
                    visit(stmt.orelse)
                elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                    visit(stmt.body)
                elif isinstance(stmt, ast.Try):
                    visit(stmt.body)
                    for handler in stmt.handlers:
                        visit(handler.body)
                    visit(stmt.orelse)
                    visit(stmt.finalbody)
                elif isinstance(stmt, ast.Match):
                    for case in stmt.cases:
                        visit(case.body)

        visit(self.tree.body)

    def _preload_module_bindings(self, env: Env, *, record: bool) -> None:
        """Bind module-level functions, classes and imports into a scope env."""

        bindings: list[tuple[int, int, str, Value]] = []
        for summary in self.summary_order:
            if summary.class_qualname is None and "." not in summary.qualname:
                bindings.append(
                    (
                        summary.line,
                        summary.column,
                        summary.display_name,
                        Value(
                            kind="function",
                            summary=summary,
                            name=summary.qualname,
                            qualified=summary.qualname,
                            evidence=f"function {summary.qualname} defined at line {summary.line}",
                        ),
                    )
                )
        for info in self.module_classes:
            bindings.append(
                (
                    int(info.node.lineno),
                    int(info.node.col_offset),
                    info.name,
                    Value(
                        kind="class",
                        class_info=info,
                        local_class=info.qualname,
                        name=info.name,
                        qualified=info.qualname,
                        evidence=f"local class {info.qualname} defined at line {int(info.node.lineno)}",
                    ),
                )
            )
        bindings.sort(key=lambda item: (item[0], item[1]))
        for _, _, name, value in bindings:
            env.bindings[name] = value

    def _build_summary_module_env(self) -> None:
        for node in self.prescan_import_nodes:
            self._process_import(node, self.summary_module_env, "module", record=False)
        self._preload_module_bindings(self.summary_module_env, record=False)

    # -- parameter binding and summary construction ------------------------

    def _bind_callable_params(self, summary: CallableSummary, env: Env, *, bind_self: bool) -> None:
        self_index = 0 if summary.is_method and not summary.is_staticmethod else None
        for index, name in enumerate(summary.params):
            if bind_self and self_index is not None and index == self_index:
                env.bindings[name] = Value(
                    kind="self",
                    summary=summary,
                    name=name,
                    param_path=name,
                    evidence=f"method receiver {name!r} of {summary.qualname}",
                )
            else:
                env.bindings[name] = Value(
                    kind="param",
                    param_owner=summary,
                    param_index=index,
                    param_name=name,
                    param_path=name,
                    name=name,
                    evidence=f"parameter {name!r} of {summary.qualname}",
                )
        if summary.vararg:
            env.bindings[summary.vararg] = Value(
                kind="unknown",
                reason=f"variadic parameter *{summary.vararg} is not tracked",
                name=summary.vararg,
            )
        if summary.kwarg:
            env.bindings[summary.kwarg] = Value(
                kind="unknown",
                reason=f"variadic parameter **{summary.kwarg} is not tracked",
                name=summary.kwarg,
            )

    def _build_summaries(self) -> None:
        for summary in self.summary_order:
            env = Env(
                summary.scope,
                "function",
                parent=self.summary_module_env,
                self_state={} if summary.class_qualname else None,
                self_class_qualname=summary.class_qualname,
            )
            self._bind_callable_params(summary, env, bind_self=True)
            self.summary_mode = True
            self.current_summary = summary
            ctx = _WalkContext(kind="summary", summary=summary)
            try:
                self._walk_statements(summary.node.body, env, ctx)
            finally:
                self.summary_mode = False
                self.current_summary = None

    # -- class preparation and analysis ------------------------------------

    def _prepare_class(self, info: ClassInfo, env: Env) -> None:
        if info.bases_analyzed or info.analyzing_bases:
            return
        info.analyzing_bases = True
        entries: list[tuple[dict[str, str], str, ClassInfo | None]] = []
        try:
            for base_node in info.node.bases:
                base_value = self._eval_expr(base_node, env)
                raw = _source_text(base_node)
                if base_value.kind == "import" and base_value.qualified:
                    qualified = base_value.qualified
                    info.base_qualified_names.append(qualified)
                    hint = _base_hint(qualified)
                    if hint is not None:
                        entries.append((hint, qualified, None))
                elif base_value.kind == "class" and base_value.class_info is not None:
                    base_info = base_value.class_info
                    if base_info is info:
                        continue
                    if not base_info.bases_analyzed and not base_info.analyzing_bases:
                        self._prepare_class(base_info, env)
                    info.base_qualified_names.append(base_info.qualname)
                    info.base_infos.append(base_info)
                    if base_info.ml_role:
                        hint = {
                            "kind": "local_base",
                            "role": base_info.ml_role,
                            "label": base_info.qualname,
                        }
                        if base_info.wrapper_spec:
                            hint["wrapper_spec"] = base_info.wrapper_spec
                        entries.append((hint, base_info.qualname, base_info))
                else:
                    # Ordinary bases (object, mixins from elsewhere) are ignored.
                    if base_value.kind == "class" and base_value.class_info is not None:
                        info.base_qualified_names.append(base_value.class_info.qualname)
        finally:
            info.analyzing_bases = False

        if entries:
            roles = [entry[0]["role"] for entry in entries]
            if "wrapper" in roles:
                role = "wrapper"
            elif "estimator" in roles:
                role = "estimator"
            elif "transformer" in roles:
                role = "transformer"
            elif "layer" in roles:
                role = "layer"
            elif "sklearn_base" in roles:
                role = "estimator"
            else:
                role = None
            if role is not None:
                wrapper_spec: str | None = None
                if role == "wrapper":
                    for hint, raw, base_info in entries:
                        if hint.get("wrapper_spec"):
                            wrapper_spec = hint["wrapper_spec"]
                            break
                        if base_info is not None and base_info.wrapper_spec:
                            wrapper_spec = base_info.wrapper_spec
                            break
                        if hint["role"] == "wrapper":
                            class_name = raw.rsplit(".", 1)[-1]
                            package = raw.split(".", 1)[0] if "." in raw else None
                            spec = _wrapper_spec_for(class_name, package)
                            if spec:
                                wrapper_spec = spec
                                break
                reasons = [
                    f"local class {info.qualname} inherits recognised ML base(s): "
                    f"{', '.join(info.base_qualified_names)}"
                ]
                for hint, raw, _ in entries:
                    reasons.append(f"base {raw} is recognised as {hint['role']} ({hint['kind']})")
                info.ml_role = role
                info.wrapper_spec = wrapper_spec
                info.detection = {
                    "package": None,
                    "module": None,
                    "rule": "local_ml_subclass",
                    "reasons": reasons,
                    "role": role,
                    "base_classes": list(info.base_qualified_names),
                }
        info.bases_analyzed = True

    def _analyze_class_body(self, info: ClassInfo, defining_env: Env) -> None:
        if info.body_analyzed:
            return
        if not info.bases_analyzed:
            self._prepare_class(info, defining_env)
        for base_info in info.base_infos:
            for name, value in base_info.attrs.items():
                info.attrs.setdefault(name, value)
        body_env = Env(f"class:{info.qualname}", "class", parent=defining_env, self_state=None)
        ctx = _WalkContext(
            kind="class",
            class_info=info,
            method_parent_env=defining_env,
        )
        self._walk_statements(info.node.body, body_env, ctx)
        for name, value in body_env.bindings.items():
            info.attrs[name] = value
        info.body_analyzed = True

    def _method_env(
        self,
        summary: CallableSummary,
        parent_env: Env,
        *,
        self_state: dict[str, Any] | None,
        self_class_qualname: str | None,
    ) -> Env:
        env = Env(
            summary.scope,
            "function",
            parent=parent_env,
            self_state=self_state,
            self_class_qualname=self_class_qualname,
        )
        self._bind_callable_params(summary, env, bind_self=True)
        return env

    def _analyze_function(self, summary: CallableSummary, parent_env: Env) -> None:
        env = Env(summary.scope, "function", parent=parent_env, self_state=None)
        self._bind_callable_params(summary, env, bind_self=False)
        ctx = _WalkContext(kind="function", summary=summary)
        previous = self.current_function_summary
        self.current_function_summary = summary
        try:
            self._walk_statements(summary.node.body, env, ctx)
            self._analyze_pending_functions(ctx.pending_functions, env)
        finally:
            self.current_function_summary = previous

    def _analyze_method(self, info: ClassInfo, summary: CallableSummary, parent_env: Env) -> None:
        if id(summary.node) in info.methods_done:
            return
        info.methods_done.add(id(summary.node))
        has_self = summary.is_method and not summary.is_staticmethod and bool(summary.positional_params)
        self_state = dict(info.attrs) if has_self else None
        env = self._method_env(
            summary,
            parent_env,
            self_state=self_state,
            self_class_qualname=info.qualname if has_self else None,
        )
        if has_self:
            self_name = summary.positional_params[0]
            env.bindings[self_name] = Value(
                kind="self",
                class_info=info,
                local_class=info.qualname,
                name=self_name,
                param_path=self_name,
                evidence=f"method receiver {self_name!r} of {info.qualname}",
            )
        ctx = _WalkContext(kind="function", summary=summary)
        previous = self.current_function_summary
        self.current_function_summary = summary
        try:
            self._walk_statements(summary.node.body, env, ctx)
            self._analyze_pending_functions(ctx.pending_functions, env)
        finally:
            self.current_function_summary = previous
        if has_self and env.self_state is not None:
            info.attrs.update(env.self_state)
        if summary.display_name == "__init__":
            info.init_analyzed = True

    def _analyze_init(self, info: ClassInfo, parent_env: Env) -> None:
        if info.init_analyzed:
            return
        init_summary = info.methods.get("__init__")
        if init_summary is not None and not init_summary.is_staticmethod:
            self._analyze_method(info, init_summary, parent_env)
        info.init_analyzed = True

    def _analyze_local_class(self, info: ClassInfo, defining_env: Env, method_parent_env: Env) -> None:
        if not info.bases_analyzed:
            self._prepare_class(info, defining_env)
        if not info.body_analyzed:
            self._analyze_class_body(info, defining_env)
        self._analyze_init(info, method_parent_env)
        for node in info.method_nodes:
            summary = self.summaries.get(id(node))
            if summary is not None:
                self._analyze_method(info, summary, method_parent_env)
        info.init_analyzed = True

    def _analyze_pending_functions(self, nodes: list[ast.AST], parent_env: Env) -> None:
        for node in nodes:
            summary = self.summaries.get(id(node))
            if summary is not None:
                self._analyze_function(summary, parent_env)

    # -- top-level orchestration ------------------------------------------

    def run(self) -> dict[str, Any]:
        self._collect_definitions()
        self._prescan_module_imports()
        self._preload_module_bindings(self.module_env, record=False)
        self._build_summary_module_env()
        self._build_summaries()

        # Phase A: class bodies and __init__ (so module-level instances can
        # resolve self.attr models during the module pass).
        for info in self.module_classes:
            self._prepare_class(info, self.module_env)
            self._analyze_class_body(info, self.module_env)
            self._analyze_init(info, self.module_env)

        # Phase 1: module-level statements.
        module_ctx = _WalkContext(kind="module")
        self._walk_statements(self.tree.body, self.module_env, module_ctx)
        self._module_pending.extend(module_ctx.pending_functions)
        self._analyze_pending_functions(self._module_pending, self.module_env)

        # Phase 2: remaining class methods, now with the final module env.
        for info in self.module_classes:
            for node in info.method_nodes:
                summary = self.summaries.get(id(node))
                if summary is None:
                    continue
                if summary.display_name == "__init__" and info.init_analyzed:
                    info.methods_done.add(id(node))
                    continue
                self._analyze_method(info, summary, self.module_env)

        return self._finalize()

    # -- output normalisation ----------------------------------------------

    def _finalize(self) -> dict[str, Any]:
        ordered_models = sorted(
            self.models.values(), key=lambda model: (model.line, model.column, model.uid)
        )
        uid_to_id = {
            model.uid: f"model-{index}"
            for index, model in enumerate(ordered_models, start=1)
        }

        calls_by_uid: dict[int, list[dict[str, Any]]] = {}
        for call in self.calls:
            calls_by_uid.setdefault(int(call["model_uid"]), []).append(call)

        defined_uids = {
            model.uid
            for model in ordered_models
            if model.role in MODEL_ROLES
            and (
                model.variable is not None
                or bool(model.bindings)
                or model.container_uid is not None
            )
        }

        def primary_variable(model: ModelInfo) -> str | None:
            if model.variable:
                return model.variable
            if model.bindings:
                return model.bindings[0]
            if model.container_uid is not None:
                container = self.models.get(model.container_uid)
                if container is not None:
                    return container.variable or (
                        container.bindings[0] if container.bindings else None
                    )
            return None

        def clean_via(via: dict[str, Any] | None) -> dict[str, Any] | None:
            if via is None:
                return None
            cleaned = dict(via)
            wrapper_uid = cleaned.pop("wrapper_model_uid", None)
            if wrapper_uid is not None:
                cleaned["wrapper_model_id"] = uid_to_id.get(int(wrapper_uid))
            return cleaned

        def model_entry(model: ModelInfo) -> dict[str, Any]:
            container = (
                self.models.get(model.container_uid)
                if model.container_uid is not None
                else None
            )
            children = []
            for child_uid, ref in model.children:
                child = self.models.get(child_uid)
                if child is not None:
                    children.append(
                        {
                            "model_id": uid_to_id.get(child_uid),
                            "ref": ref,
                            "class": child.cls,
                            "role": child.role,
                        }
                    )
            return {
                "id": uid_to_id[model.uid],
                "class": model.cls,
                "qualified_name": model.qualified_name,
                "role": model.role,
                "defined": model.uid in defined_uids,
                "variable": model.variable,
                "bindings": list(model.bindings),
                "line": model.line,
                "locator": self._loc(model.line),
                "scope": model.scope,
                "scope_kind": model.scope_kind,
                "params": model.params,
                "positional_args": model.positional_args,
                "dynamic": model.dynamic,
                "factory": model.factory,
                "detection": model.detection,
                "children": children,
                "container_id": uid_to_id.get(container.uid) if container is not None else None,
                "container_class": container.cls if container is not None else None,
                "container_variable": (
                    container.variable
                    or (container.bindings[0] if container.bindings else None)
                )
                if container is not None
                else None,
                "container_ref": model.container_ref,
            }

        instantiations = [model_entry(model) for model in ordered_models]
        defined_models = [entry for entry in instantiations if entry["defined"]]

        def clean_call(call: dict[str, Any]) -> dict[str, Any]:
            rec = self.models[int(call["model_uid"])]
            return {
                "model_id": uid_to_id[rec.uid],
                "class": rec.cls,
                "qualified_name": rec.qualified_name,
                "role": rec.role,
                "variable": call["variable"],
                "model_variable": primary_variable(rec),
                "method": call["method"],
                "kind": call["category"],
                "line": call["line"],
                "locator": call["locator"],
                "scope": call["scope"],
                "receiver": call["receiver"],
                "resolution": call["resolution"],
                "confidence": call["confidence"],
                "evidence": call["evidence"],
                "call_site_line": call["call_site_line"],
                "call_site_locator": call["call_site_locator"],
                "call_scope": call["call_scope"],
                "via": clean_via(call["via"]),
                "_col": call["_col"],
                "_seq": call["_seq"],
            }

        def strip_private(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
            for record in records:
                record.pop("_col", None)
                record.pop("_seq", None)
            return records

        def order(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return sorted(
                records,
                key=lambda record: (
                    record["line"],
                    record.get("_col", 0),
                    record.get("_seq", 0),
                ),
            )

        training_calls = strip_private(
            order(
                [
                    clean_call(call)
                    for call in self.calls
                    if call["category"] == "training"
                ]
            )
        )
        prediction_calls = strip_private(
            order(
                [
                    clean_call(call)
                    for call in self.calls
                    if call["category"] == "prediction"
                ]
            )
        )

        static_resolutions = {"direct", "alias", "attribute", "fit_result"}
        called_models: list[dict[str, Any]] = []
        for model in ordered_models:
            record_calls = calls_by_uid.get(model.uid)
            if not record_calls:
                continue
            entry = model_entry(model)
            training_methods: list[str] = []
            prediction_methods: list[str] = []
            training_count = 0
            prediction_count = 0
            resolutions: list[str] = []
            for call in record_calls:
                if call["category"] == "training":
                    training_count += 1
                    if call["method"] not in training_methods:
                        training_methods.append(call["method"])
                else:
                    prediction_count += 1
                    if call["method"] not in prediction_methods:
                        prediction_methods.append(call["method"])
                if call["resolution"] not in resolutions:
                    resolutions.append(call["resolution"])
            entry.update(
                {
                    "training_methods": training_methods,
                    "prediction_methods": prediction_methods,
                    "training_call_count": training_count,
                    "prediction_call_count": prediction_count,
                    "call_resolutions": resolutions,
                    "direct_call": any(r in static_resolutions for r in resolutions),
                    "inferred_call": any(r not in static_resolutions for r in resolutions),
                }
            )
            called_models.append(entry)

        imports = strip_private(order([dict(item) for item in self.imports]))

        aliases_raw: list[dict[str, Any]] = []
        for alias in self.aliases:
            entry = dict(alias)
            model_uid = entry.pop("model_uid", None)
            if model_uid is not None:
                rec = self.models.get(int(model_uid))
                entry["model_id"] = uid_to_id.get(int(model_uid))
                if rec is not None:
                    entry["target"] = rec.qualified_name
                    entry["class"] = rec.cls
                    entry["qualified_name"] = rec.qualified_name
            else:
                entry["model_id"] = None
            aliases_raw.append(entry)
        aliases = strip_private(order(aliases_raw))

        reassignments_raw: list[dict[str, Any]] = []
        for item in self.reassignments:
            entry = dict(item)
            previous_uid = entry.pop("previous_model_uid", None)
            new_uid = entry.pop("new_model_uid", None)
            entry["previous_model_id"] = (
                uid_to_id.get(int(previous_uid)) if previous_uid is not None else None
            )
            entry["new_model_id"] = (
                uid_to_id.get(int(new_uid)) if new_uid is not None else None
            )
            reassignments_raw.append(entry)
        reassignments = strip_private(order(reassignments_raw))

        unresolved = strip_private(order([dict(item) for item in self.unresolved]))

        baseline = {
            "code": "static_analysis_only",
            "message": (
                "Static AST analysis only: the analyzed source was not imported or "
                "executed, so training, prediction, or other runtime behavior is not confirmed."
            ),
            "line": None,
            "locator": None,
            "scope": None,
            "severity": "info",
            "kind": "caveat",
            "_col": -1,
            "_seq": 0,
        }
        uncertainties = strip_private(
            sorted(
                [baseline, *[dict(item) for item in self.uncertainties]],
                key=lambda record: (
                    -1 if record["line"] is None else record["line"],
                    record.get("_col", 0),
                    record.get("_seq", 0),
                ),
            )
        )

        return {
            "version": ANALYSIS_VERSION,
            "ok": True,
            "path": self.path,
            "syntax_error": None,
            "error": None,
            "imports": imports,
            "aliases": aliases,
            "model_instantiations": instantiations,
            "defined_models": defined_models,
            "called_models": called_models,
            "training_calls": training_calls,
            "prediction_calls": prediction_calls,
            "reassignments": reassignments,
            "unresolved": unresolved,
            "uncertainties": uncertainties,
            "execution": dict(STATIC_ONLY_EXECUTION),
            "limits": {
                "source_chars": len(self.source),
                "max_chars": self.max_chars,
                "node_count": self.node_count,
                "max_nodes": self.max_nodes,
                "within_limits": True,
            },
        }

    def _walk_statements(self, statements: Iterable[ast.stmt], env: Env, ctx: _WalkContext) -> None:
        for stmt in statements:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                if id(stmt) in self.prescan_import_ids:
                    continue
                self._process_import(stmt, env, env.scope, record=not self.summary_mode)
            elif isinstance(stmt, ast.Assign):
                value = self._eval_expr(stmt.value, env)
                source = _source_text(stmt.value)
                for target in stmt.targets:
                    self._bind_to_target(
                        target, value, env, ctx, node=stmt, source_expr=source
                    )
            elif isinstance(stmt, ast.AnnAssign):
                if stmt.value is not None:
                    value = self._eval_expr(stmt.value, env)
                    self._bind_to_target(
                        stmt.target,
                        value,
                        env,
                        ctx,
                        node=stmt,
                        source_expr=_source_text(stmt.value),
                    )
            elif isinstance(stmt, ast.AugAssign):
                self._eval_expr(stmt.value, env)
                self._bind_to_target(
                    stmt.target,
                    Value(kind="unknown", reason="augmented assignment result is not tracked"),
                    env,
                    ctx,
                    node=stmt,
                    source_expr=_source_text(stmt),
                    record_alias=False,
                )
            elif isinstance(stmt, ast.Expr):
                self._eval_expr(stmt.value, env)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                summary = self.summaries.get(id(stmt))
                if summary is not None:
                    env.bindings[stmt.name] = Value(
                        kind="function",
                        summary=summary,
                        name=summary.qualname,
                        qualified=summary.qualname,
                        evidence=f"function {summary.qualname} defined at line {summary.line}",
                    )
                if (
                    not self.summary_mode
                    and summary is not None
                    and ctx.kind in {"module", "function"}
                ):
                    ctx.pending_functions.append(stmt)
            elif isinstance(stmt, ast.ClassDef):
                info = self.class_infos.get(id(stmt))
                if info is None:
                    continue
                env.bindings[stmt.name] = Value(
                    kind="class",
                    class_info=info,
                    local_class=info.qualname,
                    name=info.name,
                    qualified=info.qualname,
                    evidence=f"local class {info.qualname} defined at line {int(stmt.lineno)}",
                )
                if self.summary_mode:
                    continue
                if ctx.kind == "module" and info.module_level:
                    continue
                method_parent = (
                    ctx.method_parent_env
                    if ctx.kind == "class" and ctx.method_parent_env is not None
                    else env
                )
                self._analyze_local_class(info, env, method_parent)
            elif isinstance(stmt, ast.If):
                self._eval_expr(stmt.test, env)
                truth = _static_truth(stmt.test)
                if truth is True:
                    body_env = env.copy()
                    self._walk_statements(stmt.body, body_env, ctx)
                    self._adopt_env(env, body_env)
                elif truth is False:
                    else_env = env.copy()
                    self._walk_statements(stmt.orelse, else_env, ctx)
                    self._adopt_env(env, else_env)
                else:
                    body_env = env.copy()
                    self._walk_statements(stmt.body, body_env, ctx)
                    else_env = env.copy()
                    self._walk_statements(stmt.orelse, else_env, ctx)
                    merged = self._merge_envs([body_env, else_env], stmt, "if/else branches")
                    self._adopt_env(env, merged)
            elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                iter_value = self._eval_expr(stmt.iter, env)
                body_env = env.copy()
                self._bind_loop_target(stmt.target, iter_value, body_env, ctx, node=stmt)
                self._walk_statements(stmt.body, body_env, ctx)
                merged = self._merge_envs([env, body_env], stmt, "loop")
                self._adopt_env(env, merged)
                if stmt.orelse:
                    self._walk_statements(stmt.orelse, env, ctx)
            elif isinstance(stmt, ast.While):
                self._eval_expr(stmt.test, env)
                truth = _static_truth(stmt.test)
                if truth is False:
                    if stmt.orelse:
                        self._walk_statements(stmt.orelse, env, ctx)
                else:
                    body_env = env.copy()
                    self._walk_statements(stmt.body, body_env, ctx)
                    merged = self._merge_envs([env, body_env], stmt, "while loop")
                    self._adopt_env(env, merged)
                    if stmt.orelse:
                        self._walk_statements(stmt.orelse, env, ctx)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    self._eval_expr(item.context_expr, env)
                    if item.optional_vars is not None:
                        self._bind_to_target(
                            item.optional_vars,
                            Value(
                                kind="unknown",
                                reason="context manager result is not tracked",
                            ),
                            env,
                            ctx,
                            node=stmt,
                            source_expr=_source_text(item.context_expr),
                            record_alias=False,
                        )
                self._walk_statements(stmt.body, env, ctx)
            elif isinstance(stmt, (ast.Try, getattr(ast, "TryStar", ast.Try))):
                self._handle_try(stmt, env, ctx)
            elif isinstance(stmt, ast.Match):
                self._handle_match(stmt, env, ctx)
            elif isinstance(stmt, ast.Return):
                if stmt.value is not None:
                    self._eval_expr(stmt.value, env)
            elif isinstance(stmt, ast.Raise):
                if stmt.exc is not None:
                    self._eval_expr(stmt.exc, env)
                if stmt.cause is not None:
                    self._eval_expr(stmt.cause, env)
            elif isinstance(stmt, ast.Assert):
                self._eval_expr(stmt.test, env)
                if stmt.msg is not None:
                    self._eval_expr(stmt.msg, env)
            elif isinstance(stmt, ast.Delete):
                for target in stmt.targets:
                    self._delete_target(target, env)
            elif isinstance(stmt, (ast.Global, ast.Nonlocal, ast.Pass, ast.Break, ast.Continue)):
                continue
            else:
                # Conservative fallback (e.g. new statement nodes): evaluate
                # expression children for side effects only.
                for child in ast.iter_child_nodes(stmt):
                    if isinstance(child, ast.expr):
                        self._eval_expr(child, env)

    # -- value merge / environment adoption --------------------------------

    def _value_key(self, value: Value) -> tuple[Any, ...]:
        if value.kind == "model":
            return ("model", value.model_id)
        if value.kind == "param":
            return ("param", id(value.param_owner), value.param_index)
        if value.kind == "import":
            return ("import", value.qualified)
        if value.kind == "function":
            return ("function", value.summary.qualname if value.summary else None)
        if value.kind == "class":
            return ("class", value.class_info.qualname if value.class_info else value.qualified)
        if value.kind == "instance":
            return ("instance", value.local_class)
        if value.kind == "self":
            return ("self", id(value.class_info) if value.class_info else (value.summary.qualname if value.summary else None))
        if value.kind == "unknown":
            return ("unknown", value.tainted, value.reason)
        if value.kind == "nonmodel":
            return ("nonmodel", value.reason)
        if value.kind == "ambiguous":
            return (
                "ambiguous",
                tuple(self._value_key(c) for c in (value.candidates or [])),
                value.may_be_unbound,
            )
        if value.kind == "collection":
            return ("collection", tuple(self._value_key(i) for i in (value.items or [])))
        return (value.kind, id(value))

    def _value_label(self, value: Value) -> str:
        if value.kind == "model":
            rec = self.models.get(value.model_id) if value.model_id is not None else None
            if rec is not None:
                return f"{rec.cls} (line {rec.line})"
            return value.model_class or "model"
        if value.kind == "param":
            return f"parameter {value.param_name!r}"
        if value.kind == "ambiguous":
            parts = [self._value_label(c) for c in (value.candidates or [])]
            if value.may_be_unbound:
                parts.append("unbound")
            return " or ".join(parts) or "ambiguous value"
        if value.kind == "collection":
            return "collection of values"
        if value.kind == "unknown":
            return f"unknown value ({value.reason})" if value.reason else "unknown value"
        if value.kind == "nonmodel":
            return f"non-model value ({value.reason})" if value.reason else "non-model value"
        if value.kind == "import":
            return f"import {value.qualified}"
        if value.kind == "function":
            return f"function {value.summary.qualname}" if value.summary else "function"
        if value.kind == "class":
            return f"class {value.qualified or value.local_class}"
        if value.kind == "instance":
            return f"instance of {value.local_class}"
        if value.kind == "self":
            return "self"
        return value.kind

    def _has_model_or_param(self, value: Value) -> bool:
        if value.kind in {"model", "param"}:
            return True
        if value.kind == "ambiguous":
            return any(self._has_model_or_param(c) for c in (value.candidates or []))
        return False

    def _merge_value_list(self, values: list[Value | None]) -> Value | None:
        present = [value for value in values if value is not None]
        if not present:
            return None
        none_count = len(values) - len(present)
        keys = {self._value_key(value) for value in present}
        if len(keys) == 1:
            value = present[0]
            if none_count == 0:
                return value
            if value.kind in {"model", "param", "ambiguous"}:
                return Value(
                    kind="ambiguous",
                    candidates=[value],
                    may_be_unbound=True,
                    evidence="binding exists on only some control-flow paths",
                )
            return value
        candidates: list[Value] = []
        for value in present:
            if value.kind == "ambiguous" and value.candidates:
                candidates.extend(value.candidates)
            else:
                candidates.append(value)
        deduped: list[Value] = []
        seen: set[tuple[Any, ...]] = set()
        for candidate in candidates:
            key = self._value_key(candidate)
            if key not in seen:
                seen.add(key)
                deduped.append(candidate)
        if len(deduped) == 1 and none_count == 0:
            return deduped[0]
        return Value(
            kind="ambiguous",
            candidates=deduped,
            may_be_unbound=none_count > 0 or any(v.may_be_unbound for v in present),
            evidence="binding differs across control-flow paths",
        )

    @staticmethod
    def _adopt_env(target: Env, source: Env) -> None:
        target.bindings = source.bindings
        target.parent = source.parent
        target.self_state = source.self_state
        target.self_class_qualname = source.self_class_qualname

    def _merge_envs(self, envs: list[Env], node: ast.AST, label: str) -> Env:
        first = envs[0]
        merged = Env(
            first.scope,
            first.scope_kind,
            parent=first.parent,
            self_state=None,
            self_class_qualname=first.self_class_qualname,
        )
        if first.self_state is not None:
            merged.self_state = {}
            attr_keys: set[str] = set()
            for branch_env in envs:
                if branch_env.self_state:
                    attr_keys.update(branch_env.self_state.keys())
            for attr in sorted(attr_keys):
                values = [
                    branch_env.self_state.get(attr) if branch_env.self_state is not None else None
                    for branch_env in envs
                ]
                merged_value = self._merge_value_list(values)
                if merged_value is not None:
                    merged.self_state[attr] = merged_value
                    self._note_ambiguous(merged_value, f"self.{attr}", node, label, first.scope)
        keys: set[str] = set()
        for branch_env in envs:
            keys.update(branch_env.bindings.keys())
        for key in keys:
            values = []
            for branch_env in envs:
                if key in branch_env.bindings:
                    values.append(branch_env.bindings[key])
                else:
                    parent_value = (
                        branch_env.parent.lookup(key) if branch_env.parent is not None else None
                    )
                    values.append(parent_value)
            merged_value = self._merge_value_list(values)
            if merged_value is not None:
                merged.bindings[key] = merged_value
                self._note_ambiguous(merged_value, key, node, label, first.scope)
        return merged

    def _note_ambiguous(
        self,
        value: Value,
        variable: str,
        node: ast.AST,
        label: str,
        scope: str,
    ) -> None:
        if value.kind != "ambiguous":
            return
        line, column = self._node_loc(node)
        candidates = value.candidates or []
        if self.summary_mode and self.current_summary is not None:
            for candidate in candidates:
                if (
                    candidate.kind == "param"
                    and candidate.param_owner is self.current_summary
                    and self._modelish_param_name(candidate.param_name)
                ):
                    self.current_summary.unknown.append(
                        ParamUnknown(
                            param_index=int(candidate.param_index or 0),
                            parameter_path=candidate.param_path or candidate.param_name or variable,
                            callee_text=f"ambiguous binding {variable!r} across {label}",
                            line=line,
                            column=column,
                            scope=scope,
                        )
                    )
            return
        if not any(self._has_model_or_param(candidate) for candidate in candidates):
            return
        labels = [self._value_label(candidate) for candidate in candidates]
        if value.may_be_unbound:
            labels.append("unbound")
        self._add_uncertainty(
            "ambiguous_binding",
            f"Binding {variable!r} may refer to different values after {label} ({', '.join(labels)}); "
            "later model calls through it are reported as unresolved instead of being attributed.",
            line=line,
            column=column,
            scope=scope,
            severity="warning",
            kind="caveat",
        )

    # -- parameter-flow recording (summary mode) ----------------------------

    def _param_owned(self, value: Value) -> bool:
        return (
            self.summary_mode
            and self.current_summary is not None
            and value.kind == "param"
            and value.param_owner is self.current_summary
            and value.param_index is not None
        )

    def _record_param_call(
        self,
        value: Value,
        method: str,
        category: str,
        node: ast.AST,
        scope: str,
        receiver_text: str,
        *,
        basis: str = "method_call",
        path: str | None = None,
    ) -> bool:
        if not self._param_owned(value) or self.current_summary is None:
            return False
        line, column = self._node_loc(node)
        self.current_summary.calls.append(
            ParamCall(
                param_index=int(value.param_index or 0),
                param_name=value.param_name or value.param_path or f"param{value.param_index}",
                parameter_path=path or value.param_path or value.param_name or f"param{value.param_index}",
                method=method,
                category=category,
                basis=basis,
                line=line,
                column=column,
                scope=scope,
                receiver_text=receiver_text,
                confidence="static" if basis == "method_call" else "inferred",
            )
        )
        return True

    def _record_param_flow(
        self,
        value: Value,
        callee: CallableSummary,
        to_param_index: int,
        node: ast.AST,
        scope: str,
    ) -> bool:
        if not self._param_owned(value) or self.current_summary is None:
            return False
        line, column = self._node_loc(node)
        self.current_summary.flows.append(
            ParamFlow(
                from_param_index=int(value.param_index or 0),
                callee=callee,
                to_param_index=to_param_index,
                line=line,
                column=column,
                scope=scope,
            )
        )
        return True

    def _record_param_unknown(
        self,
        value: Value,
        callee_text: str,
        node: ast.AST,
        scope: str,
        *,
        path: str | None = None,
    ) -> bool:
        if not self._param_owned(value) or self.current_summary is None:
            return False
        line, column = self._node_loc(node)
        self.current_summary.unknown.append(
            ParamUnknown(
                param_index=int(value.param_index or 0),
                parameter_path=path or value.param_path or value.param_name or f"param{value.param_index}",
                callee_text=callee_text,
                line=line,
                column=column,
                scope=scope,
            )
        )
        return True

    # -- target binding / reassignment tracking -----------------------------

    def _stored_model_value(self, value: Value, target_text: str) -> Value:
        rec = self.models.get(value.model_id) if value.model_id is not None else None
        if rec is None:
            return value
        # Construction is an expression event; after binding, reads are references
        # to that model (a fitted result keeps its fit_result provenance so that
        # later calls on it can be labelled as such).
        via = "fit_result" if value.via == "fit_result" else "reference"
        return Value(
            kind="model",
            model_id=rec.uid,
            model_class=rec.cls,
            qualified=rec.qualified_name,
            via=via,
            evidence=f"{target_text} refers to {rec.cls} ({rec.qualified_name})",
        )

    def _stored_param_value(self, value: Value, target_text: str) -> Value:
        return Value(
            kind="param",
            param_owner=value.param_owner,
            param_index=value.param_index,
            param_name=value.param_name,
            param_path=target_text,
            name=value.param_name,
            evidence=f"parameter {value.param_name!r} via {target_text}",
        )

    def _add_model_alias(
        self,
        kind: str,
        name: str,
        rec: ModelInfo,
        source: str,
        line: int,
        column: int,
        scope: str,
    ) -> None:
        evidence_map = {
            "variable": f"{name} = {source} aliases {rec.cls}",
            "attribute": f"{name} = {source} stores a {rec.cls} alias in an attribute",
            "attribute_definition": f"{name} = {source} defines a {rec.cls} on an attribute",
            "fit_result": f"{name} = {source} binds the fitted result of {rec.cls}",
        }
        self.aliases.append(
            {
                "kind": kind,
                "name": name,
                "target": rec.qualified_name,
                "target_kind": "model",
                "source": source,
                "model_uid": rec.uid,
                "class": rec.cls,
                "qualified_name": rec.qualified_name,
                "line": line,
                "locator": self._loc(line),
                "scope": scope,
                "evidence": evidence_map.get(kind, f"{name} aliases {rec.cls}"),
                "_col": column,
                "_seq": self._bump(),
            }
        )

    def _check_reassignment(
        self,
        variable_text: str,
        previous: Value | None,
        new_value: Value,
        scope: str,
        line: int,
        column: int,
    ) -> None:
        if self.summary_mode:
            return
        if previous is None or previous.kind != "model" or previous.model_id is None:
            return
        previous_rec = self.models.get(previous.model_id)
        if previous_rec is None:
            return
        if (
            new_value.kind == "model"
            and new_value.model_id == previous.model_id
        ):
            return
        new_rec: ModelInfo | None = None
        new_kind = "non_model"
        new_class: str | None = None
        new_qualified: str | None = None
        new_line: int | None = None
        if new_value.kind == "model" and new_value.model_id is not None:
            new_rec = self.models.get(new_value.model_id)
            if new_rec is None:
                return
            new_kind = "model"
            new_class = new_rec.cls
            new_qualified = new_rec.qualified_name
            new_line = new_rec.line
            if (previous_rec.cls, previous_rec.qualified_name) != (
                new_rec.cls,
                new_rec.qualified_name,
            ):
                kind = "different_model_class"
            else:
                kind = "same_model_class"
        else:
            kind = "model_replaced_by_non_model"
            if new_value.kind == "ambiguous":
                new_kind = "ambiguous"
            elif new_value.kind == "unknown":
                new_kind = "unknown"
            else:
                new_kind = "non_model"
        if kind == "different_model_class":
            message = (
                f"Variable {variable_text!r} in scope {scope} was reassigned from "
                f"{previous_rec.cls} to {new_class} at line {line}."
            )
        elif kind == "same_model_class":
            message = (
                f"Variable {variable_text!r} in scope {scope} was rebound to a new "
                f"{new_class} instance at line {line}."
            )
        else:
            message = (
                f"Variable {variable_text!r} in scope {scope} was reassigned from "
                f"{previous_rec.cls} to a {new_kind} value at line {line}."
            )
        self.reassignments.append(
            {
                "variable": variable_text,
                "scope": scope,
                "line": line,
                "locator": self._loc(line),
                "kind": kind,
                "previous_class": previous_rec.cls,
                "previous_qualified_name": previous_rec.qualified_name,
                "previous_model_uid": previous_rec.uid,
                "previous_line": previous_rec.line,
                "previous_locator": self._loc(previous_rec.line),
                "new_class": new_class,
                "new_qualified_name": new_qualified,
                "new_model_uid": new_rec.uid if new_rec is not None else None,
                "new_line": new_line,
                "new_locator": self._loc(new_line),
                "new_kind": new_kind,
                "evidence": message,
                "message": message,
                "_col": column,
                "_seq": self._bump(),
            }
        )

    def _bind_collection_model_paths(self, collection: Value, prefix: str) -> None:
        if self.summary_mode:
            return

        def walk(items: list[Value], path: str) -> None:
            for index, item in enumerate(items):
                item_path = f"{path}[{index}]"
                if item.kind == "model" and item.model_id is not None:
                    rec = self.models.get(item.model_id)
                    if rec is not None:
                        rec.add_binding(item_path)
                elif item.kind == "collection" and item.items:
                    walk(item.items, item_path)
                elif item.kind == "ambiguous" and item.candidates:
                    for candidate_index, candidate in enumerate(item.candidates):
                        if candidate.kind == "model" and candidate.model_id is not None:
                            rec = self.models.get(candidate.model_id)
                            if rec is not None:
                                rec.add_binding(f"{item_path}<{candidate_index}>")

        if collection.items:
            walk(collection.items, prefix)

    def _bind_name_target(
        self,
        name: str,
        value: Value,
        env: Env,
        ctx: _WalkContext,
        node: ast.AST,
        source_expr: str,
        *,
        record_alias: bool = True,
    ) -> None:
        line, column = self._node_loc(node)
        previous = env.bindings.get(name)
        construction = value.kind == "model" and value.via == "construction"
        self._check_reassignment(name, previous, value, env.scope, line, column)
        if value.kind == "model" and value.model_id is not None:
            rec = self.models.get(value.model_id)
            if rec is None:
                env.bindings[name] = value
                return
            if record_alias or construction:
                rec.add_binding(name)
            if construction and rec.variable is None:
                rec.variable = name
            if record_alias and not self.summary_mode and not construction:
                kind = "fit_result" if value.via == "fit_result" else "variable"
                self._add_model_alias(kind, name, rec, source_expr, line, column, env.scope)
            env.bindings[name] = self._stored_model_value(value, name)
        elif value.kind == "import":
            env.bindings[name] = value
            if record_alias and not self.summary_mode and value.qualified:
                target_kind = "module" if value.via == "module" else "symbol"
                kind = "import_module" if target_kind == "module" else "import_symbol"
                self.aliases.append(
                    {
                        "kind": kind,
                        "name": name,
                        "target": value.qualified,
                        "target_kind": target_kind,
                        "source": source_expr,
                        "model_uid": None,
                        "class": None,
                        "qualified_name": None,
                        "line": line,
                        "locator": self._loc(line),
                        "scope": env.scope,
                        "evidence": f"{name} = {source_expr} aliases imported {value.qualified}",
                        "_col": column,
                        "_seq": self._bump(),
                    }
                )
        elif value.kind == "param":
            env.bindings[name] = self._stored_param_value(value, name)
        elif value.kind == "collection":
            env.bindings[name] = value
            if record_alias:
                self._bind_collection_model_paths(value, name)
        else:
            env.bindings[name] = value

    def _bind_attribute_target(
        self,
        target: ast.Attribute,
        value: Value,
        env: Env,
        ctx: _WalkContext,
        node: ast.AST,
        source_expr: str,
        *,
        record_alias: bool = True,
    ) -> None:
        line, column = self._node_loc(node)
        dotted = _dotted_name(target) or _source_text(target)
        base_value = self._eval_expr(target.value, env)
        attr_name = target.attr
        construction = value.kind == "model" and value.via == "construction"

        def store_model_or_value(previous: Value | None, destination: dict[str, Value], key: str) -> None:
            self._check_reassignment(dotted, previous, value, env.scope, line, column)
            if value.kind == "model" and value.model_id is not None:
                rec = self.models.get(value.model_id)
                if rec is not None:
                    rec.add_binding(dotted)
                    if construction and rec.variable is None:
                        rec.variable = dotted
                    if record_alias and not self.summary_mode:
                        alias_kind = "attribute_definition" if construction else "attribute"
                        self._add_model_alias(
                            alias_kind, dotted, rec, source_expr, line, column, env.scope
                        )
                destination[key] = self._stored_model_value(value, dotted)
            elif value.kind == "param":
                destination[key] = self._stored_param_value(value, dotted)
            else:
                destination[key] = value

        if base_value.kind == "self":
            self_env = env.find_self_env()
            if self_env is not None and self_env.self_state is not None:
                previous = self_env.self_state.get(attr_name)
                store_model_or_value(previous, self_env.self_state, attr_name)
                return
        previous = env.bindings.get(dotted)
        store_model_or_value(previous, env.bindings, dotted)

    def _bind_loop_target(
        self,
        target: ast.AST,
        iter_value: Value,
        env: Env,
        ctx: _WalkContext,
        *,
        node: ast.AST,
    ) -> None:
        if iter_value.kind == "collection" and iter_value.items:
            models = [item for item in iter_value.items if item.kind == "model"]
            if len(models) == 1 and len(iter_value.items) == 1:
                loop_value = Value(
                    kind="model",
                    model_id=models[0].model_id,
                    model_class=models[0].model_class,
                    qualified=models[0].qualified,
                    via="reference",
                    evidence="loop iterates over one model candidate",
                )
            elif models:
                loop_value = Value(
                    kind="ambiguous",
                    candidates=models,
                    may_be_unbound=False,
                    evidence="loop iterates over multiple model candidates",
                )
            else:
                loop_value = Value(
                    kind="unknown",
                    reason="loop iteration values are not tracked",
                )
        else:
            loop_value = Value(
                kind="unknown",
                reason="loop iteration values are not tracked",
            )
        if isinstance(target, ast.Name):
            self._bind_name_target(
                target.id,
                loop_value,
                env,
                ctx,
                node,
                _source_text(target),
                record_alias=False,
            )
            if loop_value.kind == "model" and loop_value.model_id is not None:
                rec = self.models.get(loop_value.model_id)
                if rec is not None:
                    rec.add_binding(target.id)
        else:
            self._bind_to_target(
                target,
                Value(kind="unknown", reason="loop unpacking is not tracked"),
                env,
                ctx,
                node=node,
                source_expr=_source_text(target),
                record_alias=False,
            )

    def _bind_to_target(
        self,
        target: ast.AST,
        value: Value,
        env: Env,
        ctx: _WalkContext,
        *,
        node: ast.AST,
        source_expr: str,
        record_alias: bool = True,
    ) -> None:
        if isinstance(target, ast.Name):
            self._bind_name_target(
                target.id, value, env, ctx, node, source_expr, record_alias=record_alias
            )
        elif isinstance(target, ast.Attribute):
            self._bind_attribute_target(
                target, value, env, ctx, node, source_expr, record_alias=record_alias
            )
        elif isinstance(target, (ast.Tuple, ast.List)):
            items = value.items if value.kind == "collection" else None
            if items is None:
                for element in target.elts:
                    inner = element.value if isinstance(element, ast.Starred) else element
                    self._bind_to_target(
                        inner,
                        Value(kind="unknown", reason="unpacking a non-literal value is not tracked"),
                        env,
                        ctx,
                        node=node,
                        source_expr=source_expr,
                        record_alias=False,
                    )
                return
            index = 0
            for element in target.elts:
                if isinstance(element, ast.Starred):
                    rest = items[index:]
                    self._bind_to_target(
                        element.value,
                        Value(
                            kind="collection",
                            items=list(rest),
                            evidence="starred unpack target",
                        ),
                        env,
                        ctx,
                        node=node,
                        source_expr=source_expr,
                        record_alias=False,
                    )
                    index = len(items)
                else:
                    item = (
                        items[index]
                        if index < len(items)
                        else Value(kind="unknown", reason="missing unpack value")
                    )
                    self._bind_to_target(
                        element,
                        item,
                        env,
                        ctx,
                        node=node,
                        source_expr=source_expr,
                        record_alias=record_alias,
                    )
                    index += 1
        elif isinstance(target, ast.Starred):
            self._bind_to_target(
                target.value,
                value
                if value.kind == "collection"
                else Value(kind="unknown", reason="starred assignment is not tracked"),
                env,
                ctx,
                node=node,
                source_expr=source_expr,
                record_alias=False,
            )
        elif isinstance(target, ast.Subscript):
            self._eval_expr(target.value, env)
            self._eval_expr(target.slice, env)
            line, column = self._node_loc(node)
            if value.kind == "model" and not self.summary_mode:
                self._add_uncertainty(
                    "model_stored_in_container",
                    f"A model is assigned to a subscript target at line {line}; container element "
                    "aliases are not tracked, so later retrieval is not linked back to this model.",
                    line=line,
                    column=column,
                    scope=env.scope,
                    severity="info",
                    kind="caveat",
                )
            elif self.summary_mode and value.kind == "param":
                self._record_param_unknown(
                    value, "container assignment is not tracked", node, env.scope
                )
        else:
            for child in ast.iter_child_nodes(target):
                if isinstance(child, ast.expr):
                    self._eval_expr(child, env)

    def _delete_target(self, target: ast.AST, env: Env) -> None:
        if isinstance(target, ast.Name):
            env.bindings.pop(target.id, None)
        elif isinstance(target, ast.Attribute):
            dotted = _dotted_name(target)
            base_value = self._eval_expr(target.value, env)
            if base_value.kind == "self":
                self_env = env.find_self_env()
                if self_env is not None and self_env.self_state is not None:
                    self_env.self_state.pop(target.attr, None)
                    return
            if dotted:
                env.bindings.pop(dotted, None)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self._delete_target(element, env)
        elif isinstance(target, ast.Subscript):
            self._eval_expr(target.value, env)
            self._eval_expr(target.slice, env)

    @staticmethod
    def _bind_pattern_names(pattern: ast.AST, env: Env) -> None:
        if isinstance(pattern, ast.MatchAs):
            if pattern.name:
                env.bindings[pattern.name] = Value(
                    kind="unknown", reason="match pattern binding is not tracked"
                )
            if pattern.pattern is not None:
                _Analyzer._bind_pattern_names(pattern.pattern, env)
        elif isinstance(pattern, ast.MatchStar):
            if pattern.name:
                env.bindings[pattern.name] = Value(
                    kind="unknown", reason="match pattern binding is not tracked"
                )
        elif isinstance(pattern, ast.MatchMapping):
            if pattern.rest:
                env.bindings[pattern.rest] = Value(
                    kind="unknown", reason="match pattern binding is not tracked"
                )
            for inner in pattern.patterns:
                _Analyzer._bind_pattern_names(inner, env)
        elif isinstance(pattern, ast.MatchSequence):
            for inner in pattern.patterns:
                _Analyzer._bind_pattern_names(inner, env)
        elif isinstance(pattern, ast.MatchClass):
            for inner in pattern.patterns:
                _Analyzer._bind_pattern_names(inner, env)
            for inner in pattern.kwd_patterns:
                _Analyzer._bind_pattern_names(inner, env)
        elif isinstance(pattern, ast.MatchOr):
            for inner in pattern.patterns:
                _Analyzer._bind_pattern_names(inner, env)

    def _handle_try(self, stmt: ast.AST, env: Env, ctx: _WalkContext) -> None:
        body_env = env.copy()
        self._walk_statements(stmt.body, body_env, ctx)  # type: ignore[attr-defined]
        handler_envs: list[Env] = []
        for handler in stmt.handlers:  # type: ignore[attr-defined]
            handler_env = env.copy()
            if handler.name:
                handler_env.bindings[handler.name] = Value(
                    kind="unknown", reason="exception binding is not tracked"
                )
            self._walk_statements(handler.body, handler_env, ctx)
            handler_envs.append(handler_env)
        if handler_envs:
            normal_env = body_env
            if stmt.orelse:  # type: ignore[attr-defined]
                else_env = body_env.copy()
                self._walk_statements(stmt.orelse, else_env, ctx)  # type: ignore[attr-defined]
                normal_env = else_env
            merged = self._merge_envs([normal_env, *handler_envs], stmt, "try/except paths")
            self._adopt_env(env, merged)
        else:
            self._adopt_env(env, body_env)
        if stmt.finalbody:  # type: ignore[attr-defined]
            self._walk_statements(stmt.finalbody, env, ctx)  # type: ignore[attr-defined]

    def _handle_match(self, stmt: ast.Match, env: Env, ctx: _WalkContext) -> None:
        self._eval_expr(stmt.subject, env)
        case_envs: list[Env] = []
        has_wildcard = False
        for case in stmt.cases:
            case_env = env.copy()
            self._bind_pattern_names(case.pattern, case_env)
            if isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None and case.pattern.name is None:
                has_wildcard = True
            if case.guard is not None:
                self._eval_expr(case.guard, case_env)
            self._walk_statements(case.body, case_env, ctx)
            case_envs.append(case_env)
        if not has_wildcard:
            case_envs.append(env.copy())
        merged = self._merge_envs(case_envs, stmt, "match cases")
        self._adopt_env(env, merged)

    # -- expression evaluation ---------------------------------------------

    def _iter_arg_entities(
        self, value: Value, path: str
    ) -> Iterator[tuple[str, Value, str]]:
        if value.kind == "model":
            yield ("model", value, path)
        elif value.kind == "param":
            yield ("param", value, path)
        elif value.kind == "collection":
            for index, item in enumerate(value.items or []):
                yield from self._iter_arg_entities(item, f"{path}[{index}]")
        elif value.kind == "ambiguous":
            if any(self._has_model_or_param(c) for c in (value.candidates or [])):
                yield ("ambiguous", value, path)

    def _entities_from_args(
        self, args: list[dict[str, Any]]
    ) -> Iterator[tuple[str, Value, str, dict[str, Any]]]:
        for info in args:
            base = info.get("text") or "arg"
            if info.get("keyword"):
                base = f"{info['keyword']}={base}"
            for kind, value, path in self._iter_arg_entities(info["value"], base):
                yield kind, value, path, info

    def _bind_target_names_unknown(self, target: ast.AST, env: Env) -> None:
        if isinstance(target, ast.Name):
            env.bindings[target.id] = Value(
                kind="unknown", reason="comprehension target is not tracked"
            )
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self._bind_target_names_unknown(element, env)
        elif isinstance(target, ast.Starred):
            self._bind_target_names_unknown(target.value, env)

    def _eval_expr(self, node: ast.AST, env: Env) -> Value:
        if isinstance(node, ast.Constant):
            return Value(kind="nonmodel", reason="literal", evidence=repr(node.value)[:80])
        if isinstance(node, ast.Name):
            value = env.lookup(node.id)
            if value is None:
                return Value(
                    kind="unknown",
                    reason=f"name {node.id!r} is not bound in the analyzed scopes",
                )
            return value
        if isinstance(node, ast.Attribute):
            return self._eval_attribute(node, env)
        if isinstance(node, ast.Call):
            return self._eval_call(node, env)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            items: list[Value] = []
            for element in node.elts:
                value = self._eval_expr(element, env)
                if isinstance(element, ast.Starred) and value.kind == "collection":
                    items.extend(value.items or [])
                else:
                    items.append(value)
            return Value(kind="collection", items=items)
        if isinstance(node, ast.Dict):
            items = []
            for key_node, value_node in zip(node.keys, node.values):
                if key_node is not None:
                    self._eval_expr(key_node, env)
                items.append(self._eval_expr(value_node, env))
            return Value(kind="collection", items=items)
        if isinstance(node, ast.Subscript):
            base = self._eval_expr(node.value, env)
            index_value = self._eval_expr(node.slice, env)
            if (
                base.kind == "collection"
                and base.items is not None
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, int)
                and not isinstance(node.slice.value, bool)
            ):
                try:
                    return base.items[node.slice.value]
                except IndexError:
                    return Value(
                        kind="unknown",
                        reason="subscript index is outside the statically known collection",
                    )
            if isinstance(node.slice, ast.Slice):
                return Value(kind="unknown", reason="slice result is not tracked")
            if base.kind == "model":
                return Value(
                    kind="unknown",
                    reason="subscript access on a model instance is not tracked",
                )
            return Value(
                kind="unknown",
                reason=f"subscript of {index_value.kind} value is not tracked",
            )
        if isinstance(node, ast.Starred):
            return self._eval_expr(node.value, env)
        if isinstance(node, ast.BoolOp):
            for value_node in node.values:
                self._eval_expr(value_node, env)
            return Value(kind="unknown", reason="boolean expression result is not tracked")
        if isinstance(node, ast.BinOp):
            self._eval_expr(node.left, env)
            self._eval_expr(node.right, env)
            return Value(kind="unknown", reason="binary expression result is not tracked")
        if isinstance(node, ast.UnaryOp):
            self._eval_expr(node.operand, env)
            return Value(kind="unknown", reason="unary expression result is not tracked")
        if isinstance(node, ast.Compare):
            self._eval_expr(node.left, env)
            for comparator in node.comparators:
                self._eval_expr(comparator, env)
            return Value(kind="nonmodel", reason="comparison result")
        if isinstance(node, ast.IfExp):
            self._eval_expr(node.test, env)
            body_value = self._eval_expr(node.body, env)
            else_value = self._eval_expr(node.orelse, env)
            merged = self._merge_value_list([body_value, else_value])
            return merged or Value(
                kind="unknown", reason="conditional expression result is not tracked"
            )
        if isinstance(node, ast.NamedExpr):
            value = self._eval_expr(node.value, env)
            self._bind_to_target(
                node.target,
                value,
                env,
                _WalkContext(kind="expression"),
                node=node,
                source_expr=_source_text(node.value),
            )
            return value
        if isinstance(node, ast.JoinedStr):
            for value_node in node.values:
                if isinstance(value_node, ast.FormattedValue):
                    self._eval_expr(value_node.value, env)
            return Value(kind="nonmodel", reason="formatted string")
        if isinstance(node, ast.FormattedValue):
            self._eval_expr(node.value, env)
            return Value(kind="nonmodel", reason="formatted value")
        if isinstance(node, ast.Lambda):
            return Value(kind="unknown", reason="lambda body is not analyzed statically")
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            comp_env = env.copy()
            for generator in node.generators:
                self._bind_target_names_unknown(generator.target, comp_env)
            for index, generator in enumerate(node.generators):
                self._eval_expr(generator.iter, env if index == 0 else comp_env)
                for condition in generator.ifs:
                    self._eval_expr(condition, comp_env)
            element = self._eval_expr(node.elt, comp_env)
            if element.kind == "collection":
                return Value(kind="collection", items=list(element.items or []))
            return Value(kind="collection", items=[element])
        if isinstance(node, ast.DictComp):
            comp_env = env.copy()
            for generator in node.generators:
                self._bind_target_names_unknown(generator.target, comp_env)
            for index, generator in enumerate(node.generators):
                self._eval_expr(generator.iter, env if index == 0 else comp_env)
                for condition in generator.ifs:
                    self._eval_expr(condition, comp_env)
            self._eval_expr(node.key, comp_env)
            value = self._eval_expr(node.value, comp_env)
            return Value(kind="collection", items=[value])
        if isinstance(node, ast.Await):
            return self._eval_expr(node.value, env)
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            if node.value is not None:
                self._eval_expr(node.value, env)
            return Value(kind="unknown", reason="yield value is not tracked")
        if isinstance(node, ast.Slice):
            for part in (node.lower, node.upper, node.step):
                if part is not None:
                    self._eval_expr(part, env)
            return Value(kind="nonmodel", reason="slice")
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._eval_expr(child, env)
        return Value(
            kind="unknown",
            reason=f"{type(node).__name__} result is not tracked",
        )

    def _eval_attribute(self, node: ast.Attribute, env: Env) -> Value:
        dotted = _dotted_name(node)
        base = self._eval_expr(node.value, env)
        attr = node.attr
        if base.kind == "self":
            found = env.find_self_attr(attr)
            if found is not None:
                if found.kind == "model":
                    return self._stored_model_value(found, dotted or f"self.{attr}")
                return found
            class_info = base.class_info
            if class_info is not None and attr in class_info.attrs:
                found = class_info.attrs[attr]
                if found.kind == "model":
                    return self._stored_model_value(found, dotted or f"self.{attr}")
                return found
            return Value(
                kind="unknown",
                reason=f"self attribute {attr!r} is not assigned in the analyzed methods",
            )
        if dotted:
            explicit = env.lookup_dotted(dotted)
            if explicit is not None:
                if explicit.kind == "model":
                    return self._stored_model_value(explicit, dotted)
                return explicit
        if base.kind == "import" and base.qualified:
            qualified = f"{base.qualified}.{attr}"
            return Value(
                kind="import",
                qualified=qualified,
                name=attr,
                via="symbol",
                evidence=f"attribute {qualified}",
            )
        if base.kind == "class" and base.class_info is not None:
            class_info = base.class_info
            if attr in class_info.attrs:
                found = class_info.attrs[attr]
                if found.kind == "model":
                    return self._stored_model_value(found, dotted or f"{class_info.qualname}.{attr}")
                return found
            if attr in class_info.methods:
                summary = class_info.methods[attr]
                return Value(
                    kind="function",
                    summary=summary,
                    name=summary.qualname,
                    qualified=summary.qualname,
                    evidence=f"unbound method {class_info.qualname}.{attr}",
                )
            return Value(
                kind="unknown",
                reason=f"class attribute {attr!r} is not statically known",
            )
        if base.kind == "instance":
            class_info = base.class_info or (
                self.class_by_qualname.get(base.local_class) if base.local_class else None
            )
            if class_info is not None and attr in class_info.attrs:
                found = class_info.attrs[attr]
                if found.kind == "model":
                    return self._stored_model_value(
                        found, dotted or f"{class_info.qualname}.{attr}"
                    )
                return found
            return Value(
                kind="unknown",
                reason=f"instance attribute {attr!r} is not statically assigned",
            )
        if base.kind == "model":
            rec = self.models.get(base.model_id) if base.model_id is not None else None
            cls = rec.cls if rec is not None else (base.model_class or "model")
            return Value(
                kind="unknown",
                reason=f"attribute {attr!r} of model {cls} is not tracked outside a method call",
            )
        if base.kind == "param":
            return Value(
                kind="unknown",
                reason=f"attribute {attr!r} of parameter {base.param_name!r} is not tracked",
            )
        if base.kind == "ambiguous":
            return Value(
                kind="unknown",
                reason=f"attribute {attr!r} of an ambiguous binding is not tracked",
            )
        return Value(
            kind="unknown",
            reason=f"attribute {attr!r} of {self._value_label(base)} is not tracked",
        )

    # -- call evaluation ----------------------------------------------------

    def _eval_call_arguments(
        self,
        call: ast.Call,
        env: Env,
        skipped: set[int] | None = None,
    ) -> list[dict[str, Any]]:
        infos: list[dict[str, Any]] = []
        positional_index = 0
        for arg in call.args:
            if skipped and id(arg) in skipped:
                positional_index += 1
                continue
            starred = isinstance(arg, ast.Starred)
            expression = arg.value if starred else arg
            value = self._eval_expr(expression, env)
            infos.append(
                {
                    "value": value,
                    "node": arg,
                    "expression": expression,
                    "text": _source_text(arg),
                    "keyword": None,
                    "positional_index": None if starred else positional_index,
                    "is_starred": starred,
                    "is_kwstar": False,
                }
            )
            positional_index += 1
        for keyword in call.keywords:
            if skipped and id(keyword.value) in skipped:
                continue
            value = self._eval_expr(keyword.value, env)
            infos.append(
                {
                    "value": value,
                    "node": keyword.value,
                    "expression": keyword.value,
                    "text": _source_text(keyword.value),
                    "keyword": keyword.arg,
                    "positional_index": None,
                    "is_starred": False,
                    "is_kwstar": keyword.arg is None,
                }
            )
        return infos

    def _eval_call(self, node: ast.Call, env: Env) -> Value:
        func = node.func
        if isinstance(func, ast.Name):
            return self._eval_name_call(func, node, env)
        if isinstance(func, ast.Attribute):
            return self._eval_attribute_call(func, node, env)
        if isinstance(func, ast.Call):
            callee_value = self._eval_expr(func, env)
            args = self._eval_call_arguments(node, env)
            if callee_value.kind == "unknown" and callee_value.tainted in {
                "dynamic_getattr_result",
                "dynamic_eval_result",
                "dynamic_import_result",
            }:
                if not self.summary_mode:
                    line, column = self._node_loc(node)
                    self._add_unresolved(
                        "dynamic_call",
                        f"Callable expression at line {line} comes from a dynamic construct "
                        f"({callee_value.reason or callee_value.tainted}); the call target and any "
                        "model training/evaluation through it cannot be resolved statically.",
                        line=line,
                        column=column,
                        scope=env.scope,
                        expression=_source_text(node),
                        detail={"origin": callee_value.reason, "taint": callee_value.tainted},
                    )
                return Value(
                    kind="unknown",
                    reason="call through a dynamically resolved callable",
                )
            return self._handle_callable_value_with_args(
                callee_value, node, env, args, callee_name=_source_text(func)
            )
        callee_value = self._eval_expr(func, env)
        args = self._eval_call_arguments(node, env)
        return self._handle_callable_value_with_args(
            callee_value, node, env, args, callee_name=_source_text(func)
        )

    def _eval_name_call(self, func: ast.Name, node: ast.Call, env: Env) -> Value:
        name = func.id
        value = env.lookup(name)
        if value is None:
            reason = _DYNAMIC_BUILTINS.get(name)
            if reason is not None:
                return self._handle_dynamic_builtin(reason, node, env, name)
            if name == "super":
                self._eval_call_arguments(node, env)
                return Value(kind="nonmodel", reason="super() result")
            if name in _BENIGN_BUILTINS:
                self._eval_call_arguments(node, env)
                return Value(kind="nonmodel", reason=f"builtin {name}() result")
            return self._handle_unknown_callable(name, node, env)
        if value.kind == "import":
            qualified = value.qualified or name
            reason = _DYNAMIC_QUALIFIED.get(qualified)
            if reason is not None:
                return self._handle_dynamic_builtin(reason, node, env, qualified)
            if qualified in _BENIGN_QUALIFIED:
                self._eval_call_arguments(node, env)
                return Value(kind="nonmodel", reason=f"benign call {qualified}")
            return self._handle_import_callable(qualified, node, env)
        if value.kind == "function" and value.summary is not None:
            return self._handle_helper_call(value.summary, node, env, offset=0)
        if value.kind == "class" and value.class_info is not None:
            return self._handle_local_class_call(value.class_info, node, env)
        if value.kind == "model":
            self._eval_call_arguments(node, env)
            return Value(
                kind="unknown",
                reason="direct callable model invocation (e.g. model(x)) is not classified as predict",
            )
        args = self._eval_call_arguments(node, env)
        return self._handle_callable_value_with_args(
            value, node, env, args, callee_name=name
        )

    def _eval_attribute_call(self, func: ast.Attribute, node: ast.Call, env: Env) -> Value:
        attr = func.attr
        base_node = func.value
        base = self._eval_expr(base_node, env)
        receiver_text = _source_text(base_node)
        if base.kind == "import" and base.qualified:
            qualified = f"{base.qualified}.{attr}"
            reason = _DYNAMIC_QUALIFIED.get(qualified)
            if reason is not None:
                return self._handle_dynamic_builtin(reason, node, env, qualified)
            if qualified in _BENIGN_QUALIFIED:
                self._eval_call_arguments(node, env)
                return Value(kind="nonmodel", reason=f"benign call {qualified}")
            factory = _detect_class_method_factory(base.qualified, attr)
            if factory is not None:
                return self._instantiate_model(
                    factory, factory["class"], base.qualified, node, env
                )
            return self._handle_import_callable(qualified, node, env)
        if base.kind in {"self", "instance", "class"}:
            summary = self._lookup_method_summary(base, attr, env)
            if summary is not None:
                if base.kind == "class":
                    # Class method accessed through the class is bound to cls;
                    # a plain unbound method call still supplies self explicitly.
                    offset = 1 if summary.is_classmethod else 0
                else:
                    offset = summary.self_offset
                return self._handle_helper_call(summary, node, env, offset=offset)
            return self._handle_unknown_method_call(base, attr, node, env, receiver_text)
        if base.kind == "model":
            return self._call_model_method(base, attr, node, env, receiver_text)
        return self._handle_unknown_method_call(base, attr, node, env, receiver_text)

    def _handle_unknown_callable(self, callee_name: str, call: ast.Call, env: Env) -> Value:
        args = self._eval_call_arguments(call, env)
        return self._handle_callable_value_with_args(
            Value(kind="unknown", reason=f"unresolved callable {callee_name}"),
            call,
            env,
            args,
            callee_name=callee_name,
        )

    def _handle_callable_value_with_args(
        self,
        callee_value: Value,
        call: ast.Call,
        env: Env,
        args: list[dict[str, Any]],
        *,
        callee_name: str,
    ) -> Value:
        line, column = self._node_loc(call)
        if self.summary_mode:
            for kind, entity_value, path, info in self._modelish_param_entities(
                self._entities_from_args(args)
            ):
                self._record_param_unknown(
                    entity_value,
                    f"call to {callee_name}()",
                    call,
                    env.scope,
                    path=path,
                )
            return Value(
                kind="unknown",
                reason=f"call through {self._value_label(callee_value)} result is not tracked",
            )
        if callee_value.kind == "param":
            return Value(
                kind="unknown",
                reason=f"call through parameter {callee_value.param_name!r} is not tracked",
            )
        for kind, entity_value, path, info in self._entities_from_args(args):
            if kind == "model":
                self._add_unresolved(
                    "model_passed_to_unresolved_callable",
                    f"Model {self._value_label(entity_value)} is passed as argument {path!r} to "
                    f"unresolved callable {callee_name!r} at line {line}; whether it is trained, "
                    "evaluated, or only stored is not statically confirmed.",
                    line=line,
                    column=column,
                    scope=env.scope,
                    expression=_source_text(call),
                    detail={
                        "callee": callee_name,
                        "argument": info["text"],
                        "argument_path": path,
                        "keyword": info["keyword"],
                        "model_class": entity_value.model_class,
                    },
                )
            elif kind == "ambiguous":
                self._add_unresolved(
                    "ambiguous_model_argument",
                    f"An ambiguous value ({self._value_label(entity_value)}) is passed as argument "
                    f"{path!r} to unresolved callable {callee_name!r} at line {line}; no model "
                    "association is confirmed.",
                    line=line,
                    column=column,
                    scope=env.scope,
                    expression=_source_text(call),
                    detail={
                        "callee": callee_name,
                        "argument": info["text"],
                        "argument_path": path,
                        "candidates": [
                            self._value_label(c) for c in (entity_value.candidates or [])
                        ],
                    },
                )
        return Value(
            kind="unknown",
            reason=f"call through unresolved callable {callee_name} is not tracked",
            tainted="unresolved_call_result",
        )

    def _handle_import_callable(self, qualified: str, call: ast.Call, env: Env) -> Value:
        detection = _detect_factory(qualified) or _detect_imported_model(qualified)
        if detection is not None:
            return self._instantiate_model(
                detection, detection["class"], qualified, call, env
            )
        args = self._eval_call_arguments(call, env)
        root = qualified.split(".", 1)[0]
        line, column = self._node_loc(call)
        if self.summary_mode:
            for kind, entity_value, path, info in self._modelish_param_entities(
                self._entities_from_args(args)
            ):
                self._record_param_unknown(
                    entity_value,
                    f"call to {qualified}()",
                    call,
                    env.scope,
                    path=path,
                )
            return Value(
                kind="unknown",
                reason=f"call to external callable {qualified} result is not tracked",
            )
        for kind, entity_value, path, info in self._entities_from_args(args):
            if kind == "model":
                self._add_unresolved(
                    "model_passed_to_unresolved_callable",
                    f"Model {self._value_label(entity_value)} is passed as argument {path!r} to "
                    f"external callable {qualified!r} at line {line}; its training/evaluation role "
                    "is not modelled statically.",
                    line=line,
                    column=column,
                    scope=env.scope,
                    expression=_source_text(call),
                    detail={
                        "callee": qualified,
                        "argument": info["text"],
                        "argument_path": path,
                        "keyword": info["keyword"],
                        "model_class": entity_value.model_class,
                    },
                )
            elif kind == "ambiguous":
                self._add_unresolved(
                    "ambiguous_model_argument",
                    f"An ambiguous value ({self._value_label(entity_value)}) is passed as argument "
                    f"{path!r} to external callable {qualified!r} at line {line}; no model "
                    "association is confirmed.",
                    line=line,
                    column=column,
                    scope=env.scope,
                    expression=_source_text(call),
                    detail={
                        "callee": qualified,
                        "argument": info["text"],
                        "argument_path": path,
                        "candidates": [
                            self._value_label(c) for c in (entity_value.candidates or [])
                        ],
                    },
                )
        if root in _ML_PACKAGE_LABELS:
            return Value(
                kind="nonmodel",
                reason=f"known non-model ML callable {qualified}",
            )
        return Value(
            kind="unknown",
            reason=f"call to external callable {qualified} result is not tracked",
            tainted="external_call_result",
        )

    def _lookup_method_summary(
        self, receiver: Value, method: str, env: Env
    ) -> CallableSummary | None:
        if receiver.kind == "self":
            if receiver.class_info is not None:
                return receiver.class_info.methods.get(method)
            if receiver.summary is not None and receiver.summary.class_qualname:
                return self.summary_methods.get(receiver.summary.class_qualname, {}).get(method)
            if env.self_class_qualname:
                return self.summary_methods.get(env.self_class_qualname, {}).get(method)
            return None
        if receiver.kind == "instance":
            info = receiver.class_info or (
                self.class_by_qualname.get(receiver.local_class)
                if receiver.local_class
                else None
            )
            if info is not None:
                return info.methods.get(method)
            if receiver.local_class:
                return self.summary_methods.get(receiver.local_class, {}).get(method)
        if receiver.kind == "class" and receiver.class_info is not None:
            return receiver.class_info.methods.get(method)
        return None

    def _handle_dynamic_builtin(
        self, reason: str, call: ast.Call, env: Env, callee_text: str
    ) -> Value:
        args = self._eval_call_arguments(call, env)
        line, column = self._node_loc(call)
        if self.summary_mode:
            for kind, entity_value, path, info in self._modelish_param_entities(
                self._entities_from_args(args)
            ):
                self._record_param_unknown(
                    entity_value,
                    f"{callee_text}()",
                    call,
                    env.scope,
                    path=path,
                )
            return Value(
                kind="unknown",
                reason=f"{callee_text}() result is not tracked",
                tainted=f"{reason}_result",
            )
        entity_rows = list(self._entities_from_args(args))
        model_targets = [
            self._value_label(entity_value)
            for kind, entity_value, _, _ in entity_rows
            if kind in {"model", "ambiguous"}
        ]
        detail: dict[str, Any] = {
            "callee": callee_text,
            "arguments": [info["text"] for info in args],
        }
        if model_targets:
            detail["model_targets"] = model_targets
        if reason == "dynamic_getattr":
            message = (
                f"Dynamic getattr() call at line {line} cannot be resolved statically"
                + (f" (model target: {', '.join(model_targets)})" if model_targets else "")
                + "; attribute access such as getattr(model, 'fit') may train or evaluate the model "
                "in ways this analysis cannot confirm."
            )
        elif reason == "dynamic_setattr" or reason == "dynamic_delattr":
            message = (
                f"Dynamic {callee_text}() call at line {line} mutates attributes at runtime; "
                "attribute bindings such as self.model cannot be tracked statically."
            )
        elif reason == "dynamic_import":
            message = (
                f"Dynamic import via {callee_text}() at line {line} is not resolved; classes and "
                "functions imported at runtime remain unknown to this analysis."
            )
        else:
            message = (
                f"Dynamic {callee_text}() call at line {line} is not executed or analysed; code "
                "constructed at runtime is outside this static analysis."
            )
        self._add_unresolved(
            reason,
            message,
            line=line,
            column=column,
            scope=env.scope,
            expression=_source_text(call),
            detail=detail,
        )
        if reason in {"dynamic_setattr", "dynamic_delattr"}:
            return Value(kind="nonmodel", reason=f"{callee_text}() result")
        return Value(
            kind="unknown",
            reason=f"result of dynamic {callee_text}() is not tracked",
            tainted=f"{reason}_result",
        )

    # -- model method calls and wrapper propagation -------------------------

    def _call_evidence(
        self,
        rec: ModelInfo,
        method: str,
        resolution: str,
        receiver_text: str,
        category: str,
    ) -> str:
        verb = "training" if category == "training" else "prediction/evaluation"
        if resolution == "direct":
            return (
                f"receiver {receiver_text!r} resolved directly to {rec.cls} "
                f"({rec.qualified_name}, {rec.line}); {method!r} is a tracked {verb} method"
            )
        if resolution == "alias":
            return (
                f"alias {receiver_text!r} resolved to {rec.cls} ({rec.qualified_name}, "
                f"defined at line {rec.line}); {method!r} is a tracked {verb} method"
            )
        if resolution == "attribute":
            return (
                f"attribute {receiver_text!r} resolved to {rec.cls} ({rec.qualified_name}, "
                f"defined at line {rec.line}); {method!r} is a tracked {verb} method"
            )
        if resolution == "fit_result":
            return (
                f"{receiver_text!r} refers to the fitted result of {rec.cls} "
                f"({rec.qualified_name}, defined at line {rec.line}); {method!r} is a tracked "
                f"{verb} method"
            )
        return (
            f"{receiver_text!r} resolved to {rec.cls} ({rec.qualified_name}, line {rec.line}); "
            f"{method!r} is a tracked {verb} method"
        )

    def _record_model_event(
        self,
        rec: ModelInfo,
        method: str,
        category: str,
        node: ast.AST,
        env: Env,
        resolution: str,
        confidence: str,
        evidence: str,
        variable: str,
        receiver: str,
        *,
        via: dict[str, Any] | None = None,
        propagate: bool = True,
        call_site_line: int | None = None,
        call_site_col: int | None = None,
        call_site_scope: str | None = None,
        line_override: int | None = None,
        column_override: int | None = None,
        scope_override: str | None = None,
        _visited: set[int] | None = None,
        _root_receiver: str | None = None,
    ) -> None:
        if self.summary_mode:
            return
        line, column = self._node_loc(node)
        if line_override is not None:
            line = line_override
        if column_override is not None:
            column = column_override
        scope = scope_override or env.scope
        if call_site_line is None:
            call_site_line = line
        if call_site_col is None:
            call_site_col = column
        if call_site_scope is None:
            call_site_scope = scope
        self.calls.append(
            {
                "model_uid": rec.uid,
                "variable": variable,
                "receiver": receiver,
                "method": method,
                "category": category,
                "line": line,
                "locator": self._loc(line),
                "scope": scope,
                "resolution": resolution,
                "confidence": confidence,
                "evidence": evidence,
                "via": via,
                "call_site_line": call_site_line,
                "call_site_locator": self._loc(call_site_line),
                "call_scope": call_site_scope,
                "_col": column,
                "_seq": self._bump(),
            }
        )
        if not propagate or rec.role != "wrapper" or not rec.children:
            return
        visited = set(_visited or ())
        visited.add(rec.uid)
        root_receiver = _root_receiver or receiver or rec.variable or variable
        for child_uid, ref in rec.children:
            if child_uid in visited:
                continue
            child = self.models.get(child_uid)
            if child is None or child.role not in MODEL_ROLES:
                continue
            child_via = {
                "kind": "wrapper_internal",
                "wrapper_model_uid": rec.uid,
                "wrapper_class": rec.cls,
                "wrapper_variable": rec.variable
                or (rec.bindings[0] if rec.bindings else None),
                "wrapper_ref": ref,
                "call_line": line,
                "call_locator": self._loc(line),
                "call_scope": scope,
            }
            child_evidence = (
                f"inner {child.cls} ({child.qualified_name}) of wrapper {rec.cls} is covered by "
                f"wrapper method {method!r} invoked at line {line}; the association is inferred "
                "from wrapper composition"
            )
            self._record_model_event(
                child,
                method,
                category,
                node,
                env,
                "wrapper_internal",
                "inferred",
                child_evidence,
                variable=root_receiver,
                receiver=receiver,
                via=child_via,
                propagate=True,
                call_site_line=call_site_line,
                call_site_col=call_site_col,
                call_site_scope=call_site_scope,
                line_override=line,
                column_override=column,
                scope_override=scope,
                _visited=visited,
                _root_receiver=root_receiver,
            )

    def _call_model_method(
        self,
        base: Value,
        method: str,
        call: ast.Call,
        env: Env,
        receiver_text: str,
    ) -> Value:
        category = _method_category(method)
        self._eval_call_arguments(call, env)
        rec = self.models.get(base.model_id) if base.model_id is not None else None
        if rec is None:
            if method in {"fit", "partial_fit"}:
                return Value(
                    kind="model",
                    model_id=None,
                    model_class=base.model_class,
                    qualified=base.qualified,
                    via="fit_result",
                )
            return Value(
                kind="unknown", reason=f"{method}() result is not tracked"
            )
        if category is None:
            return Value(
                kind="unknown", reason=f"model method {method}() result is not tracked"
            )
        if rec.role not in MODEL_ROLES:
            return Value(
                kind="unknown",
                reason=(
                    f"{rec.role} method {method}() is not tracked as model training or prediction"
                ),
            )
        receiver_node = call.func.value if isinstance(call.func, ast.Attribute) else None
        if base.via == "fit_result":
            resolution = "fit_result"
        elif isinstance(receiver_node, ast.Attribute):
            resolution = "attribute"
        elif isinstance(receiver_node, ast.Name) and rec.variable == receiver_node.id:
            resolution = "direct"
        elif isinstance(receiver_node, ast.Name):
            resolution = "alias"
        else:
            resolution = "direct"
        evidence = self._call_evidence(rec, method, resolution, receiver_text, category)
        self._record_model_event(
            rec,
            method,
            category,
            call,
            env,
            resolution,
            "static",
            evidence,
            receiver_text,
            receiver_text,
            propagate=True,
        )
        if method in {"fit", "partial_fit"}:
            return Value(
                kind="model",
                model_id=rec.uid,
                model_class=rec.cls,
                qualified=rec.qualified_name,
                via="fit_result",
                evidence=f"fitted result of {rec.cls}.{method}() at line {call.lineno}",
            )
        return Value(kind="unknown", reason=f"{method}() result is not tracked")

    def _receiver_unresolved_reason(self, base: Value) -> str:
        taint = base.tainted or ""
        if "getattr" in taint:
            return "receiver_from_dynamic_getattr"
        if any(token in taint for token in ("eval", "import", "dynamic", "exec")):
            return "receiver_from_dynamic"
        return "receiver_not_resolved"

    def _record_ambiguous_arg(
        self,
        entity_value: Value,
        path: str,
        info: dict[str, Any],
        callee: str,
        line: int,
        column: int,
        env: Env,
    ) -> None:
        self._add_unresolved(
            "ambiguous_model_argument",
            f"An ambiguous value ({self._value_label(entity_value)}) is passed as argument "
            f"{path!r} to {callee!r} at line {line}; no model association is confirmed.",
            line=line,
            column=column,
            scope=env.scope,
            expression=info["text"],
            detail={
                "callee": callee,
                "argument": info["text"],
                "argument_path": path,
                "candidates": [
                    self._value_label(c) for c in (entity_value.candidates or [])
                ],
            },
        )

    def _record_trainer_argument_entities(
        self,
        entities: list[tuple[str, Value, str, dict[str, Any]]],
        method: str,
        category: str,
        call: ast.Call,
        env: Env,
        receiver_text: str,
    ) -> None:
        line, column = self._node_loc(call)
        for kind, value, path, info in entities:
            if kind == "ambiguous":
                self._record_ambiguous_arg(
                    value, path, info, f"{receiver_text}.{method}", line, column, env
                )
                continue
            if kind != "model" or value.model_id is None:
                continue
            rec = self.models.get(value.model_id)
            if rec is None:
                continue
            via = {
                "kind": "trainer_argument",
                "method": method,
                "receiver": receiver_text,
                "argument": info["text"],
                "argument_path": path,
                "argument_keyword": info["keyword"],
                "argument_position": info["positional_index"],
                "basis": (
                    "method name is a training/prediction verb and the argument is a statically "
                    "resolved model; receiver semantics were not resolved from source"
                ),
            }
            evidence = (
                f"model {self._value_label(value)} is passed as argument {path!r} to method "
                f"{method!r} on non-model receiver {receiver_text!r} at line {line}; treated as "
                f"{category} by the method-name and model-argument pattern (inferred)"
            )
            self._record_model_event(
                rec,
                method,
                category,
                call,
                env,
                "trainer_argument",
                "inferred",
                evidence,
                path,
                receiver_text,
                via=via,
                propagate=True,
            )

    def _handle_unknown_method_call(
        self,
        base: Value,
        method: str,
        call: ast.Call,
        env: Env,
        receiver_text: str,
    ) -> Value:
        args = self._eval_call_arguments(call, env)
        category = _method_category(method)
        line, column = self._node_loc(call)
        entities = list(self._entities_from_args(args))
        if self.summary_mode:
            if category is not None:
                param_entities = [e for e in entities if e[0] == "param"]
                if base.kind == "param":
                    if not param_entities:
                        # model.fit(X, y): the receiver parameter is the model and
                        # non-parameter arguments are treated as data.
                        self._record_param_call(
                            base,
                            method,
                            category,
                            call,
                            env.scope,
                            receiver_text,
                            basis="method_call",
                        )
                    else:
                        modelish_args = [
                            e for e in param_entities if self._modelish_param_name(e[1].param_name)
                        ]
                        all_dataish = all(
                            self._dataish_param_name(e[1].param_name) for e in param_entities
                        )
                        base_modelish = self._modelish_param_name(base.param_name)
                        base_trainerish = self._trainerish_param_name(base.param_name)
                        if base_trainerish and modelish_args:
                            # trainer.fit(model): receiver is a trainer, the model
                            # parameter is passed as an argument.
                            for kind, value, path, info in modelish_args:
                                self._record_param_call(
                                    value,
                                    method,
                                    category,
                                    call,
                                    env.scope,
                                    receiver_text,
                                    basis="trainer_argument",
                                    path=path,
                                )
                        elif base_modelish or all_dataish:
                            # model.fit(X, y): the model parameter is the receiver.
                            self._record_param_call(
                                base,
                                method,
                                category,
                                call,
                                env.scope,
                                receiver_text,
                                basis="method_call",
                            )
                        elif modelish_args:
                            # obj.fit(model): a model-like parameter is the argument.
                            for kind, value, path, info in modelish_args:
                                self._record_param_call(
                                    value,
                                    method,
                                    category,
                                    call,
                                    env.scope,
                                    receiver_text,
                                    basis="trainer_argument",
                                    path=path,
                                )
                        else:
                            self._record_param_call(
                                base,
                                method,
                                category,
                                call,
                                env.scope,
                                receiver_text,
                                basis="method_call",
                            )
                elif self._modelish_param_entities(param_entities):
                    for kind, value, path, info in self._modelish_param_entities(
                        param_entities
                    ):
                        self._record_param_call(
                            value,
                            method,
                            category,
                            call,
                            env.scope,
                            receiver_text,
                            basis="trainer_argument",
                            path=path,
                        )
            else:
                for kind, value, path, info in self._modelish_param_entities(entities):
                    self._record_param_unknown(
                        value,
                        f"{receiver_text}.{method}()",
                        call,
                        env.scope,
                        path=path,
                    )
            return Value(
                kind="unknown",
                reason=f"method {method}() result is not tracked",
            )
        if base.kind == "param":
            owner = base.param_owner
            if (
                owner is not None
                and owner is not self.current_function_summary
                and category is not None
            ):
                self._add_unresolved(
                    "receiver_from_parameter_flow",
                    f"Receiver {receiver_text!r} of {category} method {method!r} at line {line} "
                    f"is parameter {base.param_name!r} of {owner.qualname} (line {owner.line}), "
                    "captured through a closure or stored in an attribute; cross-callable "
                    "parameter flow is not tracked, so this call is not attributed to a model.",
                    line=line,
                    column=column,
                    scope=env.scope,
                    expression=_source_text(call),
                    detail={
                        "receiver": receiver_text,
                        "method": method,
                        "parameter": base.param_name,
                        "parameter_owner": owner.qualname,
                        "parameter_owner_line": owner.line,
                        "origin_scope": owner.scope,
                    },
                )
            return Value(
                kind="unknown",
                reason=f"method {method}() result is not tracked",
            )
        if category is not None:
            model_entities = [e for e in entities if e[0] in {"model", "ambiguous"}]
            if model_entities:
                self._record_trainer_argument_entities(
                    model_entities, method, category, call, env, receiver_text
                )
            elif base.kind == "unknown":
                reason = self._receiver_unresolved_reason(base)
                self._add_unresolved(
                    reason,
                    f"Receiver {receiver_text!r} of {category} method {method!r} at line {line} "
                    f"could not be resolved to a model ({self._value_label(base)}); no model "
                    "association is confirmed.",
                    line=line,
                    column=column,
                    scope=env.scope,
                    expression=_source_text(call),
                    detail={
                        "receiver": receiver_text,
                        "method": method,
                        "origin": base.reason,
                        "taint": base.tainted,
                    },
                )
            elif base.kind == "ambiguous" and self._has_model_or_param(base):
                self._add_unresolved(
                    "ambiguous_receiver",
                    f"Receiver {receiver_text!r} of {category} method {method!r} at line {line} "
                    f"may refer to different models ({self._value_label(base)}); the call is not "
                    "attributed to any single class.",
                    line=line,
                    column=column,
                    scope=env.scope,
                    expression=_source_text(call),
                    detail={
                        "receiver": receiver_text,
                        "method": method,
                        "candidates": [
                            self._value_label(c) for c in (base.candidates or [])
                        ],
                        "may_be_unbound": base.may_be_unbound,
                    },
                )
        else:
            for kind, value, path, info in entities:
                if kind == "model":
                    self._add_unresolved(
                        "model_passed_to_unresolved_method",
                        f"Model {self._value_label(value)} is passed as argument {path!r} to "
                        f"unresolved method {receiver_text}.{method}() at line {line}; its role is "
                        "not statically modelled.",
                        line=line,
                        column=column,
                        scope=env.scope,
                        expression=_source_text(call),
                        detail={
                            "receiver": receiver_text,
                            "method": method,
                            "argument": info["text"],
                            "argument_path": path,
                            "model_class": value.model_class,
                        },
                    )
                elif kind == "ambiguous":
                    self._record_ambiguous_arg(
                        value, path, info, f"{receiver_text}.{method}", line, column, env
                    )
        return Value(kind="unknown", reason=f"method {method}() result is not tracked")

    # -- helper summaries: call sites and materialisation -------------------

    def _summary_param_has_usage(
        self,
        summary: CallableSummary,
        param_index: int,
        _visited: set[tuple[int, int]] | None = None,
    ) -> bool:
        key = (id(summary.node), param_index)
        visited = set(_visited or ())
        if key in visited:
            return False
        visited.add(key)
        if any(call.param_index == param_index for call in summary.calls):
            return True
        if any(unknown.param_index == param_index for unknown in summary.unknown):
            return True
        for flow in summary.flows:
            if flow.from_param_index != param_index:
                continue
            if self._summary_param_has_usage(flow.callee, flow.to_param_index, visited):
                return True
        return False

    @staticmethod
    def _modelish_param_name(name: str | None) -> bool:
        lower = (name or "").lower()
        return lower in {
            "m", "est", "model", "clf", "classifier", "regressor", "estimator",
            "net", "learner", "network", "predictor",
        } or lower.endswith(("model", "classifier", "regressor", "estimator", "net", "learner"))

    @staticmethod
    def _trainerish_param_name(name: str | None) -> bool:
        lower = (name or "").lower()
        return "trainer" in lower or lower in {"engine", "runner"}

    @staticmethod
    def _dataish_param_name(name: str | None) -> bool:
        lower = (name or "").lower()
        if lower in {
            "x", "y", "xs", "ys", "data", "df", "dataset", "batch", "batches",
            "features", "labels", "target", "inputs", "outputs", "loader",
            "dataloader", "x_train", "y_train", "x_test", "y_test", "train_x",
            "train_y", "test_x", "test_y", "x_val", "y_val", "val_x", "val_y",
        }:
            return True
        return lower.startswith(("x_", "y_", "train_x", "train_y", "test_x", "test_y"))

    def _modelish_param_entities(
        self, entities: Iterable[tuple[str, Value, str, dict[str, Any]]]
    ) -> list[tuple[str, Value, str, dict[str, Any]]]:
        return [
            entity
            for entity in entities
            if entity[0] == "param" and self._modelish_param_name(entity[1].param_name)
        ]

    def _handle_helper_call(
        self, summary: CallableSummary, call: ast.Call, env: Env, *, offset: int
    ) -> Value:
        args = self._eval_call_arguments(call, env)
        return self._handle_helper_call_with_args(
            summary, call, env, args, offset=offset
        )

    def _handle_helper_call_with_args(
        self,
        summary: CallableSummary,
        call: ast.Call,
        env: Env,
        args: list[dict[str, Any]],
        *,
        offset: int,
    ) -> Value:
        line, column = self._node_loc(call)
        mapped: list[tuple[int, dict[str, Any]]] = []
        unmapped: list[dict[str, Any]] = []
        positional_counter = 0
        variadic_seen = False
        positional_count = len(summary.positional_params)
        for info in args:
            if info["keyword"] is None and not info["is_kwstar"]:
                if info["is_starred"] or variadic_seen:
                    unmapped.append(info)
                    variadic_seen = True
                    continue
                target_index = positional_counter + offset
                positional_counter += 1
                if target_index < positional_count:
                    mapped.append((target_index, info))
                else:
                    unmapped.append(info)
            elif info["is_kwstar"]:
                unmapped.append(info)
            else:
                keyword = info["keyword"]
                target_index = summary.param_positions.get(keyword) if keyword else None
                if target_index is not None:
                    mapped.append((target_index, info))
                else:
                    unmapped.append(info)

        if self.summary_mode:
            for target_index, info in mapped:
                for kind, value, path in self._iter_arg_entities(
                    info["value"], info["text"] or "arg"
                ):
                    if kind == "param":
                        self._record_param_flow(value, summary, target_index, call, env.scope)
            for info in unmapped:
                for kind, value, path in self._iter_arg_entities(
                    info["value"], info["text"] or "arg"
                ):
                    if kind == "param" and self._modelish_param_name(value.param_name):
                        self._record_param_unknown(
                            value,
                            f"unmapped argument to {summary.qualname}()",
                            call,
                            env.scope,
                            path=path,
                        )
            return Value(
                kind="unknown",
                reason=f"call to helper {summary.qualname}() result is not tracked",
            )

        for target_index, info in mapped:
            value = info["value"]
            if value.kind == "param":
                continue
            has_usage = self._summary_param_has_usage(summary, target_index)
            param_name = summary.param_name(target_index)
            entities = list(self._iter_arg_entities(value, info["text"] or "arg"))
            if value.kind == "model":
                if has_usage:
                    self._materialize_model_via_helper(
                        value, summary, target_index, call, env, info
                    )
                else:
                    self._add_uncertainty(
                        "helper_argument_use_unobserved",
                        f"Model {self._value_label(value)} is passed to helper "
                        f"{summary.qualname}() parameter {param_name!r} at line {line}, but no "
                        "training or prediction call on that parameter is observed statically.",
                        line=line,
                        column=column,
                        scope=env.scope,
                        severity="info",
                        kind="caveat",
                    )
            elif value.kind == "collection":
                models = [entity for entity in entities if entity[0] == "model"]
                if models:
                    if has_usage:
                        self._add_unresolved(
                            "helper_argument_collection_not_tracked",
                            f"Helper {summary.qualname}() parameter {param_name!r} is used as a "
                            f"model receiver, but the caller passes a collection containing "
                            f"{self._value_label(models[0][1])} at line {line}; individual model "
                            "associations are not tracked.",
                            line=line,
                            column=column,
                            scope=env.scope,
                            expression=info["text"],
                            detail={
                                "helper": summary.qualname,
                                "parameter": param_name,
                                "argument": info["text"],
                                "model_classes": [v.model_class for _, v, _ in models],
                            },
                        )
                    else:
                        self._add_uncertainty(
                            "helper_argument_use_unobserved",
                            f"A collection containing {self._value_label(models[0][1])} is passed "
                            f"to helper {summary.qualname}() parameter {param_name!r} at line "
                            f"{line}, but no training or prediction call on that parameter is "
                            "observed statically.",
                            line=line,
                            column=column,
                            scope=env.scope,
                            severity="info",
                            kind="caveat",
                        )
            elif value.kind == "ambiguous":
                if has_usage and entities:
                    self._add_unresolved(
                        "helper_model_argument_not_resolved",
                        f"Helper {summary.qualname}() parameter {param_name!r} is used as a model "
                        f"receiver, but argument {info['text']!r} at line {line} is ambiguous "
                        f"({self._value_label(value)}); association is not confirmed.",
                        line=line,
                        column=column,
                        scope=env.scope,
                        expression=info["text"],
                        detail={
                            "helper": summary.qualname,
                            "parameter": param_name,
                            "argument": info["text"],
                            "candidates": [
                                self._value_label(c) for c in (value.candidates or [])
                            ],
                        },
                    )
                elif entities:
                    self._add_uncertainty(
                        "helper_argument_use_unobserved",
                        f"An ambiguous value ({self._value_label(value)}) is passed to helper "
                        f"{summary.qualname}() parameter {param_name!r} at line {line}, and no "
                        "training or prediction call on that parameter is observed statically.",
                        line=line,
                        column=column,
                        scope=env.scope,
                        severity="info",
                        kind="caveat",
                    )
            elif value.kind == "unknown":
                if has_usage:
                    self._add_unresolved(
                        "helper_model_argument_not_resolved",
                        f"Helper {summary.qualname}() parameter {param_name!r} is used as a model "
                        f"receiver, but the caller argument {info['text']!r} at line {line} could "
                        "not be statically resolved; association is not confirmed.",
                        line=line,
                        column=column,
                        scope=env.scope,
                        expression=info["text"],
                        detail={
                            "helper": summary.qualname,
                            "parameter": param_name,
                            "argument": info["text"],
                            "argument_origin": value.reason,
                        },
                    )
            elif value.kind == "nonmodel" and has_usage:
                self._add_uncertainty(
                    "helper_argument_use_unobserved",
                    f"Helper {summary.qualname}() parameter {param_name!r} is used as a model "
                    f"receiver, but the caller passes a known non-model value {info['text']!r} at "
                    f"line {line}; no model association is made.",
                    line=line,
                    column=column,
                    scope=env.scope,
                    severity="info",
                    kind="caveat",
                )

        for info in unmapped:
            value = info["value"]
            if value.kind == "param":
                continue
            entities = list(self._iter_arg_entities(value, info["text"] or "arg"))
            if any(kind == "model" for kind, _, _ in entities):
                self._add_unresolved(
                    "helper_argument_unmapped",
                    f"A model argument {info['text']!r} to helper {summary.qualname}() at line "
                    f"{line} is passed through *args/**kwargs or an unrecognised keyword; the "
                    "parameter association is not tracked.",
                    line=line,
                    column=column,
                    scope=env.scope,
                    expression=info["text"],
                    detail={
                        "helper": summary.qualname,
                        "argument": info["text"],
                        "keyword": info["keyword"],
                        "starred": info["is_starred"],
                        "kwstar": info["is_kwstar"],
                    },
                )
        return Value(
            kind="unknown",
            reason=f"call to helper {summary.qualname}() result is not tracked",
        )

    def _materialize_model_via_helper(
        self,
        model_value: Value,
        summary: CallableSummary,
        param_index: int,
        call: ast.Call,
        env: Env,
        info: dict[str, Any],
    ) -> None:
        if model_value.model_id is None:
            return
        rec = self.models.get(model_value.model_id)
        if rec is None:
            return
        context = {
            "call": call,
            "env": env,
            "call_line": int(call.lineno),
            "call_col": int(call.col_offset),
            "caller_scope": env.scope,
            "argument": info["text"],
            "argument_path": info["text"] or "arg",
            "keyword": info["keyword"],
        }
        self._materialize_summary_entry(summary, param_index, rec, context, [], set())

    def _materialize_summary_entry(
        self,
        summary: CallableSummary,
        param_index: int,
        rec: ModelInfo,
        context: dict[str, Any],
        chain: list[dict[str, Any]],
        visited: set[tuple[int, int]],
    ) -> None:
        key = (id(summary.node), param_index)
        if key in visited:
            return
        visited.add(key)
        call_line = context["call_line"]
        call_col = context["call_col"]
        caller_scope = context["caller_scope"]
        if len(chain) > 16:
            self._add_unresolved(
                "helper_flow_too_deep",
                f"Helper flow from {context['argument']!r} through {summary.qualname}() exceeds "
                "the analysis depth limit; associations below this point are not confirmed.",
                line=call_line,
                column=call_col,
                scope=caller_scope,
                expression=context["argument"],
                detail={"model_class": rec.cls, "helper": summary.qualname},
            )
            return
        for pc in summary.calls:
            if pc.param_index != param_index:
                continue
            flow = list(chain) + [
                {
                    "helper": summary.qualname,
                    "helper_scope": summary.scope,
                    "helper_definition_line": summary.line,
                    "helper_definition_locator": self._loc(summary.line),
                    "parameter": pc.param_name,
                    "parameter_path": pc.parameter_path,
                }
            ]
            via = {
                "kind": "helper",
                "caller_scope": caller_scope,
                "call_line": call_line,
                "call_locator": self._loc(call_line),
                "argument": context["argument"],
                "argument_path": context["argument_path"],
                "keyword": context.get("keyword"),
                "flow": flow,
                "inner_method": pc.method,
                "inner_line": pc.line,
                "inner_locator": self._loc(pc.line),
                "inner_scope": pc.scope,
                "inner_receiver": pc.receiver_text,
                "basis": pc.basis,
            }
            evidence = (
                f"helper {summary.qualname}() parameter {pc.param_name!r} (alias path "
                f"{pc.parameter_path!r}) invokes {pc.method}() at line {pc.line} ({pc.basis}); "
                f"caller passes {context['argument']!r} at line {call_line}"
            )
            if pc.basis == "trainer_argument":
                evidence += " (trainer-style argument inference)"
            self._record_model_event(
                rec,
                pc.method,
                pc.category,
                context["call"],
                context["env"],
                "helper",
                "inferred",
                evidence,
                variable=context["argument_path"],
                receiver=pc.parameter_path,
                via=via,
                propagate=True,
                call_site_line=call_line,
                call_site_col=call_col,
                call_site_scope=caller_scope,
                line_override=pc.line,
                column_override=pc.column,
                scope_override=pc.scope,
            )
        for flow_edge in summary.flows:
            if flow_edge.from_param_index != param_index:
                continue
            new_chain = list(chain) + [
                {
                    "helper": summary.qualname,
                    "helper_scope": summary.scope,
                    "helper_definition_line": summary.line,
                    "helper_definition_locator": self._loc(summary.line),
                    "parameter": summary.param_name(param_index),
                    "helper_call_line": flow_edge.line,
                    "helper_call_locator": self._loc(flow_edge.line),
                    "callee": flow_edge.callee.qualname,
                }
            ]
            self._materialize_summary_entry(
                flow_edge.callee,
                flow_edge.to_param_index,
                rec,
                context,
                new_chain,
                visited,
            )
        for unknown in summary.unknown:
            if unknown.param_index != param_index:
                continue
            flow = list(chain) + [
                {
                    "helper": summary.qualname,
                    "helper_scope": summary.scope,
                    "helper_definition_line": summary.line,
                    "helper_definition_locator": self._loc(summary.line),
                    "parameter": unknown.parameter_path,
                }
            ]
            message = (
                f"Model {rec.cls} ({rec.qualified_name}) flows through helper "
                f"{summary.qualname}() parameter {unknown.parameter_path!r} into an unresolved "
                f"call at line {unknown.line} ({unknown.callee_text}); whether it is trained or "
                "evaluated is not statically confirmed."
            )
            self._add_unresolved(
                "model_flowed_to_unknown_callable",
                message,
                line=unknown.line,
                column=unknown.column,
                scope=unknown.scope,
                expression=unknown.callee_text,
                detail={
                    "model_class": rec.cls,
                    "model_line": rec.line,
                    "helper": summary.qualname,
                    "helper_definition_line": summary.line,
                    "call_line": call_line,
                    "flow": [
                        {
                            "helper": item.get("helper"),
                            "parameter": item.get("parameter"),
                        }
                        for item in flow
                    ],
                },
            )

    # -- local classes, model construction and wrapper extraction -----------

    def _handle_local_class_call(
        self, info: ClassInfo, call: ast.Call, env: Env
    ) -> Value:
        if info.ml_role:
            detection = dict(
                info.detection
                or {
                    "package": None,
                    "module": None,
                    "rule": "local_ml_subclass",
                    "reasons": [
                        f"local class {info.qualname} inherits a recognised ML base class"
                    ],
                    "role": info.ml_role,
                }
            )
            detection["role"] = info.ml_role
            return self._instantiate_model(
                detection,
                info.name,
                info.qualname,
                call,
                env,
                wrapper_spec=info.wrapper_spec,
            )
        args = self._eval_call_arguments(call, env)
        if not self.summary_mode:
            line, column = self._node_loc(call)
            for kind, value, path, arg_info in self._entities_from_args(args):
                if kind in {"model", "ambiguous"}:
                    self._add_uncertainty(
                        "model_passed_to_local_class_constructor",
                        f"Model/ambiguous value {self._value_label(value)} is passed as argument "
                        f"{path!r} to constructor {info.qualname}() at line {line}; constructor "
                        "parameter injection into instance attributes is not tracked statically.",
                        line=line,
                        column=column,
                        scope=env.scope,
                        severity="info" if kind == "model" else "warning",
                        kind="caveat",
                    )
        return Value(
            kind="instance",
            class_info=info,
            local_class=info.qualname,
            name=info.name,
            qualified=info.qualname,
            evidence=f"instance of local class {info.qualname}",
        )

    def _create_model(
        self,
        detection: dict[str, Any],
        class_name: str,
        qualified_name: str,
        call: ast.Call,
        env: Env,
        wrapper_spec: str | None,
    ) -> ModelInfo:
        params, positional, dynamic = _call_params(call)
        line, column = self._node_loc(call)
        uid = self._next_uid
        self._next_uid += 1
        rec = ModelInfo(
            uid=uid,
            cls=class_name,
            qualified_name=qualified_name,
            role=str(detection.get("role") or "estimator"),
            detection=detection,
            factory=bool(detection.get("factory")),
            line=line,
            column=column,
            scope=env.scope,
            scope_kind=env.scope_kind,
            wrapper_spec=wrapper_spec,
            params=params,
            positional_args=positional,
            dynamic=dynamic,
        )
        self.models[uid] = rec
        return rec

    def _instantiate_model(
        self,
        detection: dict[str, Any],
        class_name: str,
        qualified_name: str,
        call: ast.Call,
        env: Env,
        *,
        wrapper_spec: str | None = None,
    ) -> Value:
        if wrapper_spec is None:
            wrapper_spec = _wrapper_spec_for(class_name, detection.get("package"))
        if self.summary_mode:
            self._eval_call_arguments(call, env)
            return Value(
                kind="model",
                model_class=class_name,
                qualified=qualified_name,
                via="construction",
            )
        if wrapper_spec:
            rec = self._create_model(
                detection, class_name, qualified_name, call, env, wrapper_spec
            )
            consumed = self._extract_wrapper_children(rec, wrapper_spec, call, env)
            for arg in call.args:
                if id(arg) not in consumed:
                    self._eval_expr(arg, env)
            for keyword in call.keywords:
                if id(keyword.value) not in consumed:
                    self._eval_expr(keyword.value, env)
            return Value(
                kind="model",
                model_id=rec.uid,
                model_class=rec.cls,
                qualified=rec.qualified_name,
                via="construction",
                evidence=f"wrapper construction {rec.cls} at line {rec.line}",
            )
        args = self._eval_call_arguments(call, env)
        if detection.get("rule") == "local_ml_subclass":
            line, column = self._node_loc(call)
            for kind, value, path, arg_info in self._entities_from_args(args):
                if kind in {"model", "ambiguous"}:
                    self._add_uncertainty(
                        "model_passed_to_local_class_constructor",
                        f"Model/ambiguous value {self._value_label(value)} is passed as argument "
                        f"{path!r} to constructor {class_name}() at line {line}; constructor "
                        "parameter injection into instance attributes is not tracked statically.",
                        line=line,
                        column=column,
                        scope=env.scope,
                        severity="info" if kind == "model" else "warning",
                        kind="caveat",
                    )
        rec = self._create_model(
            detection, class_name, qualified_name, call, env, wrapper_spec
        )
        return Value(
            kind="model",
            model_id=rec.uid,
            model_class=rec.cls,
            qualified=rec.qualified_name,
            via="construction",
            evidence=f"construction of {rec.cls} at line {rec.line}",
        )

    def _wrapper_argument_nodes(
        self, spec: str, call: ast.Call, wrapper: ModelInfo
    ) -> list[tuple[ast.AST, str]]:
        args = call.args
        keywords = {kw.arg: kw.value for kw in call.keywords if kw.arg is not None}
        if spec == "pipeline_steps":
            if wrapper.factory:
                if len(args) == 1 and isinstance(args[0], ast.List):
                    return [(args[0], "steps")]
                return [(arg, f"steps[{index}]") for index, arg in enumerate(args)]
            if args:
                return [(args[0], "steps")]
            if "steps" in keywords:
                return [(keywords["steps"], "steps")]
            return []
        if spec == "estimator":
            if "estimator" in keywords:
                return [(keywords["estimator"], "estimator")]
            if "base_estimator" in keywords:
                return [(keywords["base_estimator"], "estimator")]
            if args:
                return [(args[0], "estimator")]
            return []
        if spec == "regressor":
            if "regressor" in keywords:
                return [(keywords["regressor"], "regressor")]
            if args:
                return [(args[0], "regressor")]
            return []
        if spec == "estimators":
            if "estimators" in keywords:
                return [(keywords["estimators"], "estimators")]
            if args:
                return [(args[0], "estimators")]
            return []
        if spec == "layers":
            if "layers" in keywords:
                return [(keywords["layers"], "layers")]
            if len(args) == 1 and isinstance(args[0], (ast.List, ast.Tuple)):
                return [(args[0], "layers")]
            return [(arg, f"layers[{index}]") for index, arg in enumerate(args)]
        if spec == "module":
            if "module" in keywords:
                return [(keywords["module"], "module")]
            if args:
                return [(args[0], "module")]
            return []
        if spec == "column_transformers":
            if "transformers" in keywords:
                return [(keywords["transformers"], "transformers")]
            if args:
                return [(args[0], "transformers")]
            return []
        if spec == "feature_union":
            if "transformer_list" in keywords:
                return [(keywords["transformer_list"], "transformer_list")]
            if args:
                return [(args[0], "transformer_list")]
            return []
        return []

    def _extract_wrapper_children(
        self, wrapper: ModelInfo, spec: str, call: ast.Call, env: Env
    ) -> set[int]:
        consumed: set[int] = set()
        for node, ref in self._wrapper_argument_nodes(spec, call, wrapper):
            consumed.add(id(node))
            self._extract_wrapper_node(wrapper, node, env, ref)
        kwstar = next((kw for kw in call.keywords if kw.arg is None), None)
        if kwstar is not None:
            line, column = self._node_loc(kwstar.value)
            self._add_unresolved(
                "wrapper_argument_not_resolved",
                f"Wrapper {wrapper.cls} at line {wrapper.line} receives **kwargs; child "
                "estimators passed through dictionary unpacking cannot be resolved statically.",
                line=line,
                column=column,
                scope=env.scope,
                expression=_source_text(kwstar.value),
                detail={
                    "wrapper_class": wrapper.cls,
                    "wrapper_line": wrapper.line,
                    "argument_ref": "**kwargs",
                },
            )
        return consumed

    def _extract_wrapper_node(
        self, wrapper: ModelInfo, node: ast.AST, env: Env, ref: str
    ) -> None:
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            for index, element in enumerate(node.elts):
                if isinstance(element, ast.Starred):
                    value = self._eval_expr(element.value, env)
                    self._link_wrapper_value(wrapper, value, f"{ref}[{index}]", element, env)
                else:
                    self._extract_wrapper_node(wrapper, element, env, f"{ref}[{index}]")
            return
        if isinstance(node, ast.Dict):
            for index, (key_node, value_node) in enumerate(zip(node.keys, node.values)):
                if key_node is not None:
                    self._eval_expr(key_node, env)
                    label = f"{ref}[{_source_text(key_node)}]"
                else:
                    label = f"{ref}[{index}]"
                self._extract_wrapper_node(wrapper, value_node, env, label)
            return
        value = self._eval_expr(node, env)
        self._link_wrapper_value(wrapper, value, ref, node, env)

    def _link_wrapper_value(
        self, wrapper: ModelInfo, value: Value, ref: str, node: ast.AST, env: Env
    ) -> None:
        if value.kind == "model":
            self._link_wrapper_child(wrapper, value, ref)
        elif value.kind == "collection":
            for index, item in enumerate(value.items or []):
                self._link_wrapper_value(wrapper, item, f"{ref}[{index}]", node, env)
        elif value.kind in {"unknown", "ambiguous", "param"}:
            line, column = self._node_loc(node)
            self._add_unresolved(
                "wrapper_argument_not_resolved",
                f"Child argument {ref!r} of wrapper {wrapper.cls} (line {wrapper.line}) could not "
                f"be resolved statically ({self._value_label(value)}); its role as a pipeline "
                "step/estimator is not confirmed.",
                line=line,
                column=column,
                scope=env.scope,
                expression=_source_text(node),
                detail={
                    "wrapper_class": wrapper.cls,
                    "wrapper_line": wrapper.line,
                    "argument_ref": ref,
                },
            )

    def _link_wrapper_child(self, wrapper: ModelInfo, value: Value, ref: str) -> None:
        if value.model_id is None:
            return
        child = self.models.get(value.model_id)
        if child is None or child.uid == wrapper.uid:
            return
        link = (child.uid, ref)
        if link not in wrapper.children:
            wrapper.children.append(link)
        if child.container_uid is None:
            child.container_uid = wrapper.uid
            child.container_ref = ref


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_BASELINE_UNCERTAINTY = {
    "code": "static_analysis_only",
    "message": (
        "Static AST analysis only: the analyzed source was not imported or executed, so "
        "training, prediction, or other runtime behavior is not confirmed."
    ),
    "line": None,
    "locator": None,
    "scope": None,
    "severity": "info",
    "kind": "caveat",
}


def _empty_analysis_result(
    *,
    path: str,
    max_chars: int,
    max_nodes: int,
    source_chars: int,
    node_count: int | None,
    within_limits: bool,
    syntax_error: dict[str, Any] | None,
    error: dict[str, Any],
) -> dict[str, Any]:
    uncertainties = [dict(_BASELINE_UNCERTAINTY)]
    error_line = error.get("line")
    error_line_int = error_line if isinstance(error_line, int) else None
    uncertainties.append(
        {
            "code": "analysis_incomplete",
            "message": error.get("message", "Source was not analyzed."),
            "line": error_line_int,
            "locator": f"line={error_line_int}" if error_line_int is not None else None,
            "scope": None,
            "severity": "warning",
            "kind": "caveat",
        }
    )
    return {
        "version": ANALYSIS_VERSION,
        "ok": False,
        "path": path,
        "syntax_error": syntax_error,
        "error": error,
        "imports": [],
        "aliases": [],
        "model_instantiations": [],
        "defined_models": [],
        "called_models": [],
        "training_calls": [],
        "prediction_calls": [],
        "reassignments": [],
        "unresolved": [],
        "uncertainties": uncertainties,
        "execution": dict(STATIC_ONLY_EXECUTION),
        "limits": {
            "source_chars": source_chars,
            "max_chars": max_chars,
            "node_count": node_count,
            "max_nodes": max_nodes,
            "within_limits": within_limits,
        },
    }


def analyze_python_source(
    source: str,
    *,
    path: str = "",
    max_nodes: int = MAX_NODES,
    max_chars: int = MAX_SOURCE_CHARS,
) -> dict[str, Any]:
    """Statically analyze Python source for models, aliases and calls.

    Parameters
    ----------
    source:
        Python source text.  It is passed only to :func:`ast.parse`; this
        function never imports, executes, evaluates, or reads files on behalf of
        the analyzed code.
    path:
        Optional label echoed in the result and used only as the parse filename.
    max_nodes:
        Maximum AST node count.  Larger trees return ``ok=False`` with
        ``error.kind == "node_limit_exceeded"``.
    max_chars:
        Maximum source length in characters.  Longer sources are rejected before
        parsing with ``error.kind == "source_too_large"``.

    Returns
    -------
    dict
        JSON-safe mapping (see module docstring).  ``execution`` is always
        ``{"confirmed": False, "reason": "static_analysis_only"}`` and
        ``uncertainties`` always contains a ``static_analysis_only`` entry.
        Syntax errors and limits set ``ok=False`` and describe the failure in
        ``syntax_error`` / ``error``; they never raise for malformed *source*.
        Invalid argument types (or non-positive limits) raise ``TypeError`` /
        ``ValueError``.

    Model policy
    ------------
    A callable target is recognised as a model from its import provenance
    (sklearn, xgboost, lightgbm, catboost, statsmodels, torch, keras/tensorflow,
    transformers, lightning, imbalanced-learn and a few related packages), a
    known-class registry, ML class-name shapes (``*Classifier``,
    ``*Regressor``, ``*Model``, ``*Net``, ``*Forest``, ``*Boost``, ``*SVC``,
    ``*SVR`` ...), known factory functions (``make_pipeline``,
    ``statsmodels.formula.api.ols`` and friends) and same-file subclasses of a
    recognised ML base class (``nn.Module``, ``BaseEstimator``,
    ``LightningModule`` ...).  Ordinary classes called ``Model`` or
    ``Classifier`` in non-ML modules are not models unless they inherit a
    recognised ML base.

    Recognised objects carry a ``role``: ``estimator``, ``wrapper``,
    ``transformer`` or ``layer``.  ``defined_models`` and ``called_models``
    contain the bound model objects (role ``estimator``/``wrapper``), including
    estimators nested in wrappers.  Preprocessors (``StandardScaler`` ...) and
    neural-network layers (``nn.Linear``, ``Dense`` ...) stay in
    ``model_instantiations`` with their role but are not counted as models or
    training/prediction calls.

    Supported relations
    -------------------
    * Direct instantiation and assignment, tuple unpacking, literal collections,
      chained assignment, attribute assignment (``self.model``, ``t.model``).
    * Import aliases (``import x as y`` / ``from x import Y as Z``), module
      attribute chains, and local import/class/function bindings inside scopes.
    * Variable aliases (``a = m``), attribute aliases (``self.model = m``,
      ``m = self.model``), instance attributes (``t = Trainer(); t.model``),
      fitted-result aliases (``res = model.fit(...)``) and same-file class
      attributes / instances.
    * Training methods: ``fit``, ``partial_fit``, ``fit_transform``,
      ``fit_predict``, ``train_on_batch``, ``fit_generator``.  Prediction /
      evaluation methods: ``predict``, ``predict_proba``, ``predict_log_proba``,
      ``predict_classes``, ``decision_function``, ``score``, ``evaluate``,
      ``score_samples``, ``forecast``, ``predict_on_batch``.  Other methods
      (``transform``, ``get_params`` ...) are not counted.
    * Same-file helper parameters: a helper whose parameter is used as a model
      receiver propagates training/prediction calls to the concrete model passed
      at the call site, including transitive same-file helper chains and helper
      aliases (``a = model; a.fit(...)``, ``self.m = model; self.m.fit(...)``).
      Helper return values are not tracked.
    * Trainer-style calls: a training/prediction verb invoked on a non-model
      receiver with a model argument (``trainer.fit(model)``) is associated as
      an inferred call (``resolution == "trainer_argument"``,
      ``confidence == "inferred"``).  A same-file method summary takes
      precedence when one exists; the method-name pattern is used otherwise.
    * Wrappers: ``Pipeline``/``make_pipeline``, ``GridSearchCV`` family,
      ``Voting*``/``Stacking*``/``Bagging*``/``AdaBoost*``/other meta-estimators,
      ``ColumnTransformer``/``FeatureUnion`` and ``Sequential`` layers.  Calls
      on a wrapper propagate to its estimator children (``resolution ==
      "wrapper_internal"``, ``confidence == "inferred"``), recursively.
    * Reassignments in the same scope or class attribute map are recorded with
      ``kind`` in ``different_model_class``, ``same_model_class`` or
      ``model_replaced_by_non_model``.  Aliases created earlier keep pointing
      to the earlier model object.
    * Scopes isolate locals: module, function and class scopes; a function-local
      binding shadows a module binding without being a reassignment, and a
      function sees module models through its parent scope.  Control-flow joins
      (``if``/loops/``try``/``match``) merge bindings; differing model bindings
      become ``ambiguous`` and later calls are reported in ``unresolved`` with
      ``ambiguous_receiver`` instead of being attributed to one class.
    * Dynamic constructs are reported in ``unresolved`` (and mirrored in
      ``uncertainties``): ``getattr``/``setattr``/``delattr``,
      ``eval``/``exec``/``compile``, builtins/``importlib`` dynamic imports,
      unresolved receivers (unknown attributes, ``self`` attributes never
      assigned, factory results), ambiguous receivers/arguments, models passed to
      unknown callables, unresolved wrapper arguments and star imports.

    Known limitations
    -----------------
    * No cross-file analysis: imported user modules are never read, so helper
      summaries and classes defined in other files are unknown.
    * A model returned by a function (``m = build_model()``) is not linked back
      to the factory; calls on ``m`` are unresolved.  Bound method references
      (``fn = model.fit; fn(X, y)``) and callable model invocation
      (``model(x)`` in PyTorch/Keras) are not classified as calls.
    * Constructor parameter injection (``Trainer(model=clf)`` / ``__init__``
      storing a parameter into ``self.model``) is not tracked; passing a model
      to a local constructor adds an uncertainty instead.  Inheritance of
      ``self`` attributes only covers class attributes and ``__init__``
      assignments that are visible when the class/base is analysed.
    * Module-level class bodies and ``__init__`` are analysed before the module
      statement pass so that module-level instances can resolve ``self.model``.
      They see module imports, functions and classes, but not other module-level
      variables/assignments; remaining methods are analysed after the module
      pass and do see the final module environment.  ``global``/``nonlocal``
      declarations do not redirect assignments (writes stay in the local scope).
    * Control flow is path-insensitive after joins: early ``return``/``raise``
      are not used to prune branches, loops are analysed once, exception paths
      are approximated, and ``match`` patterns bind unknown values.  Missing
      branch bindings become ``may_be_unbound`` ambiguities.
    * Comprehensions and ``if`` expressions are evaluated for side effects once;
      generator bodies, lambdas, decorators, default arguments, annotations and
      class-level decorators are not analysed.  Computed attribute names,
      ``__getattr__``, ``globals()``/``locals()`` and container element aliases
      (``d["model"] = clf``) are not resolved (the latter adds an uncertainty).
    * Helper summaries track direct parameter receivers, parameter aliases and
      same-file helper flows.  Parameters wrapped in a container, passed via
      ``*args/**kwargs``, stored in class attributes across methods, or returned
      as models are not tracked (they are reported as unresolved/uncertain where
      detected).  Wrapper children supplied through ``**kwargs`` or unresolved
      expressions are reported in ``unresolved``.
    * Star imports are unresolved; ``from x import *`` symbols cannot be
      identified.  Import provenance relies on the analyzed file's own imports;
      a class assigned from an unknown package is never guessed from its name.
    * ``fit_transform``/``fit_predict``/``partial_fit`` are recorded as training
      only; ``evaluate``/``score`` are recorded as prediction/evaluation.
      Transformers' ``fit``/``transform`` and layers' internal operations are not
      counted.
    * Locators identify 1-based lines only (``line=N``), not columns/ranges.
      Unresolved and uncertainty entries are per occurrence and are not
      deduplicated.  No inference is performed about whether code paths execute.
    """

    if not isinstance(source, str):
        raise TypeError("source must be a str")
    if isinstance(max_nodes, bool) or not isinstance(max_nodes, int):
        raise TypeError("max_nodes must be an int")
    if max_nodes < 1:
        raise ValueError("max_nodes must be at least 1")
    if isinstance(max_chars, bool) or not isinstance(max_chars, int):
        raise TypeError("max_chars must be an int")
    if max_chars < 1:
        raise ValueError("max_chars must be at least 1")
    if path is None:
        path = ""
    elif not isinstance(path, str):
        path = str(path)

    source_chars = len(source)
    if source_chars > max_chars:
        error = {
            "kind": "source_too_large",
            "message": (
                f"Source has {source_chars} characters, exceeding max_chars={max_chars}; "
                "it was not parsed."
            ),
            "limit": max_chars,
            "actual": source_chars,
        }
        return _empty_analysis_result(
            path=path,
            max_chars=max_chars,
            max_nodes=max_nodes,
            source_chars=source_chars,
            node_count=None,
            within_limits=False,
            syntax_error=None,
            error=error,
        )

    try:
        tree = ast.parse(source, filename=path or "<source>", mode="exec")
    except SyntaxError as exc:
        line = int(exc.lineno or 1)
        column = int(exc.offset or 0)
        message = str(exc.msg or "invalid syntax")
        syntax_error = {"line": line, "column": column, "message": message}
        error = {
            "kind": "syntax_error",
            "message": message,
            "line": line,
            "column": column,
        }
        return _empty_analysis_result(
            path=path,
            max_chars=max_chars,
            max_nodes=max_nodes,
            source_chars=source_chars,
            node_count=None,
            within_limits=True,
            syntax_error=syntax_error,
            error=error,
        )
    except (ValueError, UnicodeError) as exc:
        # e.g. source containing a null byte
        message = str(exc) or type(exc).__name__
        syntax_error = {"line": 1, "column": 0, "message": message}
        error = {
            "kind": "syntax_error",
            "message": message,
            "line": 1,
            "column": 0,
        }
        return _empty_analysis_result(
            path=path,
            max_chars=max_chars,
            max_nodes=max_nodes,
            source_chars=source_chars,
            node_count=None,
            within_limits=True,
            syntax_error=syntax_error,
            error=error,
        )
    except (RecursionError, MemoryError) as exc:
        error = {
            "kind": "parse_too_complex",
            "message": (
                f"Source could not be parsed within interpreter limits "
                f"({type(exc).__name__}); it was not analyzed."
            ),
        }
        return _empty_analysis_result(
            path=path,
            max_chars=max_chars,
            max_nodes=max_nodes,
            source_chars=source_chars,
            node_count=None,
            within_limits=True,
            syntax_error=None,
            error=error,
        )

    node_count = 0
    for _ in ast.walk(tree):
        node_count += 1
        if node_count > max_nodes:
            break
    if node_count > max_nodes:
        error = {
            "kind": "node_limit_exceeded",
            "message": (
                f"Source AST has more than max_nodes={max_nodes} nodes; analysis was not "
                "attempted."
            ),
            "limit": max_nodes,
            "node_count": node_count,
        }
        return _empty_analysis_result(
            path=path,
            max_chars=max_chars,
            max_nodes=max_nodes,
            source_chars=source_chars,
            node_count=node_count,
            within_limits=False,
            syntax_error=None,
            error=error,
        )

    try:
        analyzer = _Analyzer(
            tree,
            source,
            path,
            max_chars=max_chars,
            max_nodes=max_nodes,
            node_count=node_count,
        )
        return analyzer.run()
    except RecursionError:
        error = {
            "kind": "recursion_limit",
            "message": (
                "Static analysis exceeded the interpreter recursion limit; no relations are "
                "reported for this source."
            ),
        }
    except MemoryError:
        error = {
            "kind": "analysis_too_complex",
            "message": (
                "Static analysis ran out of memory; no relations are reported for this source."
            ),
        }
    except Exception as exc:  # defensive: public API returns structured failure
        error = {
            "kind": "analysis_error",
            "message": (
                f"Static analysis failed ({type(exc).__name__}: {exc}); no relations are "
                "reported for this source."
            ),
        }
    return _empty_analysis_result(
        path=path,
        max_chars=max_chars,
        max_nodes=max_nodes,
        source_chars=source_chars,
        node_count=node_count,
        within_limits=True,
        syntax_error=None,
        error=error,
    )
