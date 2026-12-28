"""Payment-failure prediction with logistic regression, random forest and XGBoost."""
from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from backend.config import get_settings
from backend.errors import AppError
from backend.formatting import rupees
from backend.ml_models import evaluation
from backend.ml_models.upi.features import CATEGORICAL, NUMERIC, build_features, feature_names

ALGORITHMS = {
    "xgboost": "XGBoost",
    "random_forest": "Random forest",
    "logistic_regression": "Logistic regression",
}
MIN_ROWS = 1_000
# End of training and start of the test, as shares of the payments in time order. The later choices are
# for small datasets, where a short tuning period would hold too few failures.
_SPLITS = ((0.70, 0.80), (0.65, 0.80), (0.60, 0.80), (0.55, 0.75), (0.50, 0.75))
# A payment is marked from well below a 50% chance, so the wording must not promise that it will fail.
AT_RISK = "AT RISK OF FAILING"
_MIN_CASES = 10  # failed, and successful, payments needed in each period
LABELS = {**CATEGORICAL, **NUMERIC, "hour": "Time of day"}
# Two columns describe one clock position, so they are always explained together.
_JOINT = {"hour": ["hour_sin", "hour_cos", "late_window"]}

Progress = Callable[[float, str], None]


def train_models(frame: pd.DataFrame, algorithms: list[str], progress: Progress) -> list[dict[str, Any]]:
    """Train on the past, tune on a later slice, and test once on the most recent slice.

    The cut-off and the choice between the algorithms ("selection") come from the tuning slice. The test
    slice decides nothing, so its figures stay a fair picture of payments still to come.
    """
    from sklearn.metrics import average_precision_score

    unknown = [name for name in algorithms if name not in ALGORITHMS]
    if unknown or not algorithms:
        raise AppError(f"Choose from: {', '.join(ALGORITHMS)}.")
    if len(frame) < MIN_ROWS:
        raise AppError(f"Training needs at least {MIN_ROWS:,} payments. This dataset has {len(frame):,}.")

    progress(0.05, "Building features from payment history")
    numeric, categorical = feature_names(frame)
    features = build_features(frame)[numeric + categorical]
    target = (frame["status"] == "FAILED").to_numpy(dtype=int)
    parts = _split(target)

    batch = uuid.uuid4().hex
    results = []
    for index, algorithm in enumerate(algorithms):
        start = 0.12 + 0.85 * index / len(algorithms)
        step = 0.85 / len(algorithms)
        progress(start, f"Training {ALGORITHMS[algorithm]}")
        pipeline, params = _fit(algorithm, features, target, parts, numeric, categorical)
        tune_score = pipeline.predict_proba(features[parts["tune"]])[:, 1]
        threshold = evaluation.best_f1_threshold(target[parts["tune"]], tune_score)

        progress(start + 0.7 * step, f"Testing {ALGORITHMS[algorithm]} on the most recent payments")
        test_x, test_y = features[parts["test"]], target[parts["test"]]
        score = pipeline.predict_proba(test_x)[:, 1]
        details = evaluation.curves(test_y, score)
        details["importance"] = _importance(pipeline, test_x, test_y, numeric, categorical)
        details["periods"] = {
            name: {"start": frame["timestamp"].iloc[part].iloc[0], "end": frame["timestamp"].iloc[part].iloc[-1],
                   "rows": int(len(target[part])), "failed": int(target[part].sum())}
            for name, part in parts.items()
        }
        results.append({
            "batch": batch,
            "algorithm": algorithm,
            "name": ALGORITHMS[algorithm],
            "params": params,
            "metrics": evaluation.evaluate(test_y, score, threshold),
            "selection": average_precision_score(target[parts["tune"]], tune_score),
            "details": details,
            "bundle": {
                "pipeline": pipeline, "numeric": numeric, "categorical": categorical, "threshold": threshold,
                "typical": _typical_row(features[parts["train"]], numeric, categorical),
                "base_rate": float(target[parts["train"]].mean()),
            },
        })
    return results


def _split(target: np.ndarray) -> dict[str, slice]:
    for until, after in _SPLITS:
        first, second = int(until * len(target)), int(after * len(target))
        parts = {"train": slice(0, first), "tune": slice(first, second), "test": slice(second, None)}
        if all(min(target[part].sum(), (1 - target[part]).sum()) >= _MIN_CASES for part in parts.values()):
            return parts
    raise AppError(f"Training needs both failed and successful payments from start to end. This dataset has "
                   f"{int(target.sum()):,} failed payments out of {len(target):,}, too few or too unevenly spread.")


def _fit(algorithm: str, features: pd.DataFrame, target: np.ndarray, parts: dict[str, slice],
         numeric: list[str], categorical: list[str]) -> tuple[Any, dict]:
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    threads = get_settings().model_threads
    steps: list = [("fill", SimpleImputer(strategy="median"))]
    if algorithm == "logistic_regression":
        steps.append(("scale", StandardScaler()))
    encoder = OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=25, sparse_output=False)
    prepare = ColumnTransformer([("numeric", Pipeline(steps), numeric), ("category", encoder, categorical)])
    train_x, train_y = features[parts["train"]], target[parts["train"]]
    ready = prepare.fit_transform(train_x).astype(np.float32)

    # Classes are left unweighted on purpose: weighting would inflate the predicted probabilities.
    if algorithm == "logistic_regression":
        params: dict[str, Any] = {"C": 0.3, "max_iter": 1000}
        model = LogisticRegression(**params).fit(ready, train_y)
    elif algorithm == "random_forest":
        params = {"n_estimators": 140, "max_depth": 12, "min_samples_leaf": 12, "max_features": "sqrt",
                  "max_samples": 0.6}
        model = RandomForestClassifier(**params, n_jobs=threads, random_state=7).fit(ready, train_y)
    else:
        from xgboost import XGBClassifier

        params = {"n_estimators": 400, "learning_rate": 0.08, "max_depth": 4, "min_child_weight": 6,
                  "subsample": 0.85, "colsample_bytree": 0.6, "reg_lambda": 3.0}
        # One thread: on tables this small, extra threads spend longer waiting than working.
        model = XGBClassifier(**params, eval_metric="logloss", early_stopping_rounds=30, tree_method="hist",
                              n_jobs=1, random_state=7)
        tune_x = prepare.transform(features[parts["tune"]]).astype(np.float32)
        model.fit(ready, train_y, eval_set=[(tune_x, target[parts["tune"]])], verbose=False)
        params["trees_used"] = int(model.best_iteration) + 1
    return Pipeline([("prepare", prepare), ("model", model)]), params


def _groups(numeric: list[str], categorical: list[str]) -> dict[str, list[str]]:
    joined = {name for members in _JOINT.values() for name in members}
    groups = {name: [name] for name in numeric + categorical if name not in joined}
    for name, members in _JOINT.items():
        groups[name] = [member for member in members if member in numeric]
    return groups


def _importance(pipeline: Any, features: pd.DataFrame, target: np.ndarray, numeric: list[str],
                categorical: list[str]) -> list[dict[str, Any]]:
    """How much ranking quality is lost when one input is shuffled (permutation importance)."""
    from sklearn.metrics import roc_auc_score

    rng = np.random.default_rng(3)
    if len(features) > 2500:
        failures = np.flatnonzero(target == 1)
        others = rng.choice(np.flatnonzero(target == 0), size=max(0, 2500 - len(failures)), replace=False)
        chosen = np.sort(np.concatenate([failures, others]))
        features, target = features.iloc[chosen], target[chosen]
    base = roc_auc_score(target, pipeline.predict_proba(features)[:, 1])
    groups = _groups(numeric, categorical)
    # Scoring every shuffled copy in one call is much faster than one call per input.
    copies = []
    for members in groups.values():
        shuffled = features.copy()
        shuffled[members] = features[members].to_numpy()[rng.permutation(len(features))]
        copies.append(shuffled)
    scores = pipeline.predict_proba(pd.concat(copies, ignore_index=True))[:, 1].reshape(len(groups), -1)
    rows = [{"feature": name, "label": LABELS[name], "importance": max(0.0, base - roc_auc_score(target, score))}
            for name, score in zip(groups, scores, strict=True)]
    return sorted(rows, key=lambda row: row["importance"], reverse=True)


def _typical_row(features: pd.DataFrame, numeric: list[str], categorical: list[str]) -> dict[str, Any]:
    typical: dict[str, Any] = {name: float(features[name].median()) for name in numeric}
    typical.update({name: features[name].mode().iloc[0] for name in categorical})
    # Midday stands in for a typical clock position: a median of sine and cosine would be no real time.
    typical.update({"hour_sin": 0.0, "hour_cos": -1.0, "late_window": 0.0})
    return typical


def score_payment(bundle: dict[str, Any], history: pd.DataFrame, payment: dict[str, Any]) -> dict[str, Any]:
    """Predict one payment, using what was known at its moment in the dataset's history."""
    when = pd.Timestamp(payment["timestamp"])
    recent = history[(history["timestamp"] < when) & (history["timestamp"] >= when - pd.Timedelta(days=30))]
    row = {name: payment.get(name) for name in history.columns}
    row.update(timestamp=when, status=None)
    columns = [name for name in history.columns if name not in ("id", "anomaly_label")]
    past = recent[columns].astype({name: object for name in columns if name != "timestamp"})
    combined = pd.concat([past, pd.DataFrame([row])[columns]], ignore_index=True) if len(past) else pd.DataFrame([row])[columns]
    names = bundle["numeric"] + bundle["categorical"]
    current = build_features(combined).iloc[[-1]][names]
    probability = float(bundle["pipeline"].predict_proba(current)[0, 1])
    return {
        "probability": probability,
        "threshold": bundle["threshold"],
        "flagged": probability >= bundle["threshold"],
        "base_rate": bundle["base_rate"],
        "times_average": probability / bundle["base_rate"],
        "drivers": _drivers(bundle, current, probability),
        "context": {
            "history_rows": len(recent),
            "payer_bank_fail_1h": current["payer_bank_fail_1h"].iloc[0],
            "payer_bank_fail_24h": current["payer_bank_fail_24h"].iloc[0],
            "payee_bank_fail_24h": current["payee_bank_fail_24h"].iloc[0],
            "load_1h": current["load_1h"].iloc[0],
        },
    }


def _drivers(bundle: dict[str, Any], row: pd.DataFrame, probability: float) -> list[dict[str, Any]]:
    """Swap one input at a time for its typical value and see how far the prediction moves."""
    groups = _groups(bundle["numeric"], bundle["categorical"])
    trials = pd.concat([row] * len(groups), ignore_index=True)
    for index, members in enumerate(groups.values()):
        for member in members:
            trials.loc[index, member] = bundle["typical"][member]
    without = bundle["pipeline"].predict_proba(trials)[:, 1]
    drivers = [
        {"feature": name, "label": LABELS[name], "effect": probability - float(score),
         "value": _readable(name, row), "typical": _readable(name, pd.DataFrame([bundle["typical"]]))}
        for name, score in zip(groups, without, strict=True)
    ]
    return sorted(drivers, key=lambda item: abs(item["effect"]), reverse=True)[:8]


def _readable(name: str, row: pd.DataFrame) -> str:
    if name == "hour":
        angle = np.arctan2(row["hour_sin"].iloc[0], row["hour_cos"].iloc[0]) % (2 * np.pi)
        minutes = round(angle / (2 * np.pi) * 1440) % 1440
        return f"{minutes // 60:02d}:{minutes % 60:02d}"
    value = row[name].iloc[0]
    if name in CATEGORICAL:
        return str(value)
    if pd.isna(value):
        return "no history"
    if name == "amount_log":
        return rupees(np.expm1(value))
    if "_fail_" in name:
        return f"{value:.1%}"
    if name == "payer_gap_log":
        minutes = np.expm1(value)
        return f"{minutes:.0f} min" if minutes < 120 else f"{minutes / 60:.0f} h" if minutes < 2880 else f"{minutes / 1440:.0f} days"
    if name == "amount_vs_usual":
        return f"{np.exp(value):.1f}× usual"
    if name == "new_payee":
        return "yes" if value else "no"
    if name == "weekday":
        return ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[int(value)]
    return f"{value:,.0f}"


def score_batch(bundle: dict[str, Any], history: pd.DataFrame, batch: pd.DataFrame) -> pd.DataFrame:
    """Score uploaded payments. Their own statuses, if present, are used only as past history."""
    start = batch["timestamp"].min() - pd.Timedelta(days=30)
    past = history[(history["timestamp"] >= start) & (history["timestamp"] < batch["timestamp"].min())]
    columns = [name for name in history.columns if name not in ("id", "anomaly_label")]
    batch = batch.sort_values("timestamp", kind="stable").reset_index(drop=True)
    combined = pd.concat([past[columns].astype({name: object for name in columns if name != "timestamp"}),
                          batch.reindex(columns=columns)], ignore_index=True)
    names = bundle["numeric"] + bundle["categorical"]
    features = build_features(combined).iloc[len(past):][names]
    probability = bundle["pipeline"].predict_proba(features)[:, 1]
    scored = batch.copy()
    scored["failure_probability"] = np.round(probability, 4)
    scored["predicted_status"] = np.where(probability >= bundle["threshold"], AT_RISK, "EXPECTED TO SUCCEED")
    return scored
