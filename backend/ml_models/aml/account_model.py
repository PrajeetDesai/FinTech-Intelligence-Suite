"""Machine learning on accounts: an unsupervised outlier score and an optional supervised model."""
from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from backend.config import get_settings
from backend.errors import AppError
from backend.graph_analytics.features import LABELS, readable
from backend.ml_models import evaluation

ALGORITHMS = {
    "random_forest": "Random forest",
    "xgboost": "XGBoost",
    "logistic_regression": "Logistic regression",
}
MIN_LABELLED = 20
Progress = Callable[[float, str], None]


_SIZE_FEATURES = ["sent_count", "received_count", "sent_value", "received_value", "receivers", "senders"]


def compare_with_peers(features: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Measure every account against accounts of similar activity.

    A busy shop is unusual next to a personal account but ordinary next to other shops. Returns the
    distance from the peer group's middle, in units of its spread, and that middle itself.
    """
    from sklearn.cluster import KMeans

    size = features[_SIZE_FEATURES]
    scaled = ((size - size.mean()) / size.std().replace(0, 1)).to_numpy()
    groups = np.zeros(len(features), dtype=int)
    if len(features) >= 60:
        model = KMeans(n_clusters=4, n_init=4, random_state=13).fit(scaled)
        counts = np.bincount(model.labels_, minlength=4)
        usable = np.flatnonzero(counts >= 15)  # a tiny group has no meaningful "typical" member
        distance = np.linalg.norm(scaled[:, None] - model.cluster_centers_[usable][None], axis=2)
        groups = usable[np.argmin(distance, axis=1)]
    grouped = features.groupby(groups)
    middle = grouped.transform("median")
    spread = grouped.transform(lambda column: column.quantile(0.90) - column.quantile(0.10))
    floor = 0.15 * (features.quantile(0.95) - features.quantile(0.05)) + 1e-9
    return ((features - middle) / spread.clip(lower=floor, axis=1)).clip(-8, 8), middle


def anomaly_scores(relative: pd.DataFrame) -> np.ndarray:
    """0 to 100. Only accounts in the most unusual fifth score above zero."""
    from sklearn.ensemble import IsolationForest

    if len(relative) < 20:
        return np.zeros(len(relative))
    forest = IsolationForest(n_estimators=250, max_samples=min(256, len(relative)), random_state=13)
    oddness = -forest.fit(relative.to_numpy()).score_samples(relative.to_numpy())
    rank = pd.Series(oddness).rank(pct=True).to_numpy()
    return np.clip((rank - 0.80) / 0.20, 0, 1) * 100


def unusual_traits(features: pd.DataFrame, relative: pd.DataFrame, middle: pd.DataFrame, account: str,
                   limit: int = 3) -> list[dict[str, Any]]:
    """The features on which an account is furthest from similar accounts."""
    distance = relative.loc[account]
    top = distance.abs().sort_values(ascending=False).head(limit)
    return [{"feature": name, "label": LABELS[name], "value": float(features.at[account, name]),
             "typical": float(middle.at[account, name]), "distance": float(distance[name])}
            for name in top.index if abs(distance[name]) >= 1.0]


def _estimator(algorithm: str) -> tuple[Any, dict[str, Any]]:
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    if algorithm == "random_forest":
        params: dict[str, Any] = {"n_estimators": 120, "min_samples_leaf": 3, "max_features": "sqrt",
                                  "class_weight": "balanced_subsample"}
        return RandomForestClassifier(**params, n_jobs=get_settings().model_threads, random_state=17), params
    if algorithm == "xgboost":
        from xgboost import XGBClassifier

        params = {"n_estimators": 150, "learning_rate": 0.07, "max_depth": 3, "subsample": 0.85,
                  "colsample_bytree": 0.7, "min_child_weight": 2, "reg_lambda": 2.0}
        return XGBClassifier(**params, eval_metric="logloss", tree_method="hist", n_jobs=1, random_state=17), params
    if algorithm == "logistic_regression":
        params = {"C": 0.5, "class_weight": "balanced", "max_iter": 2000}
        return make_pipeline(StandardScaler(), LogisticRegression(**params)), params
    raise AppError(f"Choose from: {', '.join(ALGORITHMS)}.")


def linked_groups(frame: pd.DataFrame, accounts: pd.Index) -> np.ndarray:
    """Number the accounts so that those joined by labelled transfers, such as one ring, share a number."""
    import networkx as nx

    marked = frame[frame["label_suspicious"] == 1]
    network = nx.Graph()
    network.add_nodes_from(accounts)
    network.add_edges_from(zip(marked["from_account"], marked["to_account"], strict=True))
    number = {account: index for index, members in enumerate(nx.connected_components(network)) for account in members}
    return np.array([number[account] for account in accounts])


def _folds(target: np.ndarray, groups: np.ndarray | None) -> tuple[list[tuple[np.ndarray, np.ndarray]], bool]:
    """Five folds that keep linked accounts together. When the labelled accounts form too few groups for
    that, single accounts are divided instead, and the second value is False."""
    from sklearn.model_selection import StratifiedGroupKFold, StratifiedKFold

    place = np.zeros((len(target), 1))
    if groups is not None and len(np.unique(groups[target == 1])) >= 5:
        folds = list(StratifiedGroupKFold(5, shuffle=True, random_state=17).split(place, target, groups))
        if all(0 < target[held].sum() < len(held) and target[rest].sum() >= MIN_LABELLED // 2 for rest, held in folds):
            return folds, True
    return list(StratifiedKFold(5, shuffle=True, random_state=17).split(place, target)), False


def train_models(features: pd.DataFrame, labels: pd.Series, algorithms: list[str], progress: Progress,
                 groups: np.ndarray | None = None) -> list[dict[str, Any]]:
    """Five-fold cross-validation: every account is scored by a model that saw neither the account itself
    nor any other account in its ``group``. Without that rule, half of a ring would give away the rest."""
    from sklearn.base import clone
    from sklearn.metrics import roc_auc_score

    target = labels.reindex(features.index).fillna(0).to_numpy(dtype=int)
    if min(target.sum(), (1 - target).sum()) < MIN_LABELLED:
        raise AppError(f"Training needs at least {MIN_LABELLED} labelled accounts of each kind. Map a 0/1 label column first.")
    if not algorithms:
        raise AppError(f"Choose from: {', '.join(ALGORITHMS)}.")
    table = features.to_numpy(dtype=np.float32)
    folds, together = _folds(target, groups)
    batch, results = uuid.uuid4().hex, []
    for index, algorithm in enumerate(algorithms):
        base = index / len(algorithms)
        estimator, params = _estimator(algorithm)
        held_out = np.zeros(len(target))
        loss = np.zeros(features.shape[1])
        rng = np.random.default_rng(17)
        for number, (train, test) in enumerate(folds):
            progress(base + number / (len(folds) + 1) / len(algorithms),
                     f"{ALGORITHMS[algorithm]}: fold {number + 1} of {len(folds)}")
            model = clone(estimator).fit(table[train], target[train])
            held_out[test] = model.predict_proba(table[test])[:, 1]
            loss += _shuffle_loss(model, table[test], target[test], rng, roc_auc_score) / len(folds)
        threshold = evaluation.best_f1_threshold(target, held_out)
        judged = evaluation.evaluate(target, held_out, threshold, evaluation.flag_by_fold(target, held_out, folds))
        details = evaluation.curves(target, held_out)
        details["folds"] = {"count": len(folds), "groups_kept_together": together}
        details["importance"] = sorted(
            ({"feature": name, "label": LABELS[name], "importance": max(0.0, float(value))}
             for name, value in zip(features.columns, loss, strict=True)),
            key=lambda row: row["importance"], reverse=True)
        results.append({
            "batch": batch, "algorithm": algorithm, "name": ALGORITHMS[algorithm], "params": params,
            "metrics": judged, "selection": judged["average_precision"], "details": details,
            "held_out": pd.Series(held_out, index=features.index),
            "bundle": {"model": estimator.fit(table, target), "features": list(features.columns), "threshold": threshold},
        })
    return results


def _shuffle_loss(model: Any, table: np.ndarray, target: np.ndarray, rng: np.random.Generator, auc: Callable) -> np.ndarray:
    """Drop in ROC AUC when each feature is shuffled, scored in one prediction call."""
    rows, columns = table.shape
    copies = np.repeat(table[None], columns, axis=0)
    for column in range(columns):
        copies[column, :, column] = table[rng.permutation(rows), column]
    scores = model.predict_proba(copies.reshape(-1, columns))[:, 1].reshape(columns, rows)
    base = auc(target, model.predict_proba(table)[:, 1])
    return np.array([base - auc(target, score) for score in scores])


def model_scores(bundle: dict[str, Any], features: pd.DataFrame) -> pd.Series:
    table = features[bundle["features"]].to_numpy(dtype=np.float32)
    return pd.Series(bundle["model"].predict_proba(table)[:, 1], index=features.index)


def drivers(bundle: dict[str, Any], features: pd.DataFrame, account: str, limit: int = 5) -> list[dict[str, Any]]:
    """Swap one measure at a time for the middle value of all accounts and see how far the answer moves."""
    names = bundle["features"]
    typical = features[names].median()
    trials = np.tile(features.loc[account, names].to_numpy(dtype=np.float32), (len(names) + 1, 1))
    np.fill_diagonal(trials, typical.to_numpy(dtype=np.float32))  # the last row stays as it is
    answer = bundle["model"].predict_proba(trials)[:, 1]
    effect = answer[-1] - answer[:-1]
    strongest = np.argsort(-np.abs(effect), kind="stable")[:limit]
    return [{"label": LABELS[names[index]], "effect": float(effect[index]),
             "value": readable(names[index], float(features.at[account, names[index]])),
             "typical": readable(names[index], float(typical.iloc[index]))}
            for index in strongest if abs(effect[index]) >= 0.005]


def account_labels(frame: pd.DataFrame) -> pd.Series | None:
    """An account counts as labelled when it took part in a labelled transfer."""
    if frame["label_suspicious"].isna().all():
        return None
    marked = frame[frame["label_suspicious"] == 1]
    accounts = pd.Index(sorted(set(frame["from_account"]) | set(frame["to_account"])))
    involved = set(marked["from_account"]) | set(marked["to_account"])
    return pd.Series([int(account in involved) for account in accounts], index=accounts)
