"""Learns to score uncertain record pairs.

Training pairs come from synthetic file sets generated with their own random seeds, so the sample
files shown in the app are never part of the training data. Decisions that reviewers make on
possible matches are added with extra weight. The test uses other file sets, which decide nothing:
the cut-off and the better algorithm are chosen by leaving out one training set at a time.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from backend.config import get_settings
from backend.errors import AppError
from backend.ml_models import evaluation
from backend.reconciliation import similarity
from backend.reconciliation.config import ReconConfig
from backend.reconciliation.engine import certain_matches

ALGORITHMS = {"random_forest": "Random forest", "logistic_regression": "Logistic regression"}
_TRAIN_SEEDS = (301, 302, 303)
_TEST_SEEDS = (401, 402, 403)
_DECISION_WEIGHT = 5.0
Progress = Callable[[float, str], None]


def labelled_pairs(seed: int, events: int = 700) -> pd.DataFrame:
    """Generate a file set, run the certain stages, and label the remaining candidate pairs."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from backend.database.models import Base, ReconRecord
    from backend.database.session import bulk_insert
    from backend.preprocessing import column_mapping, pipeline
    from backend.preprocessing.schemas import RECON_SCHEMA
    from datasets.generators.reconciliation import generate_reconciliation

    engine = create_engine("sqlite://")  # in memory, so the same SQL stages run without touching app data
    Base.metadata.create_all(engine)
    files = generate_reconciliation(events=events, seed=seed)
    config, parts = ReconConfig(), []
    try:
        with Session(engine) as session:
            frames = {}
            for number, (name, frame) in enumerate(files.items(), start=1):
                raw = frame.astype(object).where(frame.notna(), None)
                mapping, _ = column_mapping.suggest_mapping(raw, RECON_SCHEMA)
                clean = pipeline.prepare("recon", raw, mapping).frame
                stored = clean.assign(dataset_id=number, txn_date=[day.date() for day in clean["txn_date"]])
                columns = [column.name for column in ReconRecord.__table__.columns if column.name != "id"]
                bulk_insert(session, ReconRecord, stored.reindex(columns=columns))
                session.flush()
                start = sum(len(other) for other in frames.values())
                frames[name] = clean.set_index(pd.RangeIndex(start + 1, start + len(clean) + 1))
            for number, name in ((2, "ledger"), (3, "gateway")):
                left, right = frames["bank"], frames[name]
                _, open_left, open_right = certain_matches(session.connection(), 1, number, left, right, config, ("bank", name))
                rest_left, rest_right = left.loc[sorted(open_left)], right.loc[sorted(open_right)]
                pairs = similarity.candidate_pairs(rest_left, rest_right, config)
                truth_left = rest_left["truth_id"].to_numpy()[pairs["left"].astype(int)]
                truth_right = rest_right["truth_id"].to_numpy()[pairs["right"].astype(int)]
                parts.append(pairs[similarity.FEATURES].assign(label=(truth_left == truth_right).astype(int)))
    finally:
        engine.dispose()
    return pd.concat(parts, ignore_index=True)


def train_models(decisions: pd.DataFrame, progress: Progress) -> list[dict[str, Any]]:
    """``decisions`` holds the pair features and a 0/1 label for every reviewed pair."""
    from sklearn.metrics import average_precision_score, roc_auc_score

    parts, seeds = [], (*_TRAIN_SEEDS, *_TEST_SEEDS)
    for number, seed in enumerate(seeds):
        progress(0.05 + 0.7 * number / len(seeds), f"Preparing labelled example files ({number + 1} of {len(seeds)})")
        parts.append(labelled_pairs(seed).assign(file_set=seed))
    train, test = pd.concat(parts[:len(_TRAIN_SEEDS)], ignore_index=True), pd.concat(parts[len(_TRAIN_SEEDS):], ignore_index=True)
    weight = np.ones(len(train))
    if len(decisions):
        train = pd.concat([train, decisions[[*similarity.FEATURES, "label"]].assign(file_set=0)], ignore_index=True)
        weight = np.concatenate([weight, np.full(len(decisions), _DECISION_WEIGHT)])
    if train["label"].nunique() < 2 or test["label"].nunique() < 2:
        raise AppError("The training pairs do not contain both matches and non-matches.")

    x, y = train[similarity.FEATURES].to_numpy(dtype=float), train["label"].to_numpy()
    test_x, test_y = test[similarity.FEATURES].to_numpy(dtype=float), test["label"].to_numpy()
    file_set = train["file_set"].to_numpy()
    known = file_set > 0  # reviewer decisions always help to train; only the example files are held out in turn
    batch, rng, results = uuid.uuid4().hex, np.random.default_rng(2), []
    for number, (algorithm, name) in enumerate(ALGORITHMS.items()):
        progress(0.78 + 0.1 * number, f"Training {name}")
        held_out = np.zeros(len(train))
        for seed in _TRAIN_SEEDS:
            rest, held = file_set != seed, file_set == seed
            held_out[held] = _fit(algorithm, x[rest], y[rest], weight[rest])[0].predict_proba(x[held])[:, 1]
        model, params = _fit(algorithm, x, y, weight)
        score = model.predict_proba(test_x)[:, 1]
        details = evaluation.curves(test_y, score)
        base = roc_auc_score(test_y, score)
        importance = []
        for column, feature in enumerate(similarity.FEATURES):
            shuffled = test_x.copy()
            shuffled[:, column] = rng.permutation(shuffled[:, column])
            loss = base - roc_auc_score(test_y, model.predict_proba(shuffled)[:, 1])
            importance.append({"feature": feature, "label": similarity.FEATURE_LABELS[feature], "importance": max(0.0, loss)})
        details["importance"] = sorted(importance, key=lambda row: row["importance"], reverse=True)
        results.append({
            "batch": batch, "algorithm": algorithm, "name": name,
            "params": {**params, "training_pairs": len(train), "reviewer_decisions": len(decisions)},
            "metrics": evaluation.evaluate(test_y, score, evaluation.best_f1_threshold(y[known], held_out[known])),
            "selection": average_precision_score(y[known], held_out[known]),
            "details": details, "bundle": {"model": model, "features": similarity.FEATURES},
        })
    return results


def _fit(algorithm: str, x: np.ndarray, y: np.ndarray, weight: np.ndarray) -> tuple[Any, dict[str, Any]]:
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    if algorithm == "random_forest":
        params: dict[str, Any] = {"n_estimators": 150, "min_samples_leaf": 4, "max_features": 0.5}
        model = RandomForestClassifier(**params, n_jobs=get_settings().model_threads, random_state=2)
        return model.fit(x, y, sample_weight=weight), params
    params = {"C": 1.0, "max_iter": 2000}
    model = make_pipeline(StandardScaler(), LogisticRegression(**params))
    return model.fit(x, y, logisticregression__sample_weight=weight), params


def scorer(bundle: dict[str, Any]) -> Callable[[pd.DataFrame], np.ndarray]:
    return lambda pairs: bundle["model"].predict_proba(pairs[bundle["features"]].to_numpy(dtype=float))[:, 1]
