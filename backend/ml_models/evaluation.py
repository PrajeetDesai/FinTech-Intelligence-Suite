"""Metrics and curves for binary classifiers, in a compact form the charts can use directly."""
from __future__ import annotations

from typing import Any

import numpy as np
from sklearn import metrics

THRESHOLDS = np.round(np.arange(0.01, 1.0, 0.01), 2)


def best_f1_threshold(truth: np.ndarray, score: np.ndarray) -> float:
    precision, recall, cut = metrics.precision_recall_curve(truth, score)
    f1 = 2 * precision * recall / np.maximum(precision + recall, 1e-12)
    return float(cut[int(np.argmax(f1[:-1]))]) if len(cut) else 0.5


def flag_by_fold(truth: np.ndarray, score: np.ndarray, folds: list[tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
    """Mark each fold with a cut-off chosen on the other folds only, so no row helps to choose its own."""
    flagged = np.zeros(len(truth), dtype=bool)
    for rest, held in folds:
        flagged[held] = score[held] >= best_f1_threshold(truth[rest], score[rest])
    return flagged


def evaluate(truth: np.ndarray, score: np.ndarray, threshold: float, flagged: np.ndarray | None = None) -> dict[str, Any]:
    """Judge scores on rows the model has not seen. ``flagged`` replaces the plain cut at ``threshold``."""
    truth = np.asarray(truth).astype(int)
    flagged = score >= threshold if flagged is None else flagged
    tp, fp = int((flagged & (truth == 1)).sum()), int((flagged & (truth == 0)).sum())
    fn, tn = int((~flagged & (truth == 1)).sum()), int((~flagged & (truth == 0)).sum())
    top = np.argsort(-score, kind="stable")[: max(1, len(score) // 10)]
    positives = max(1, truth.sum())
    area = metrics.roc_auc_score(truth, score)
    margin = _area_margin(area, truth.sum(), len(truth) - truth.sum())
    return {
        "threshold": threshold,
        "rows": len(truth),
        "positive_rate": truth.mean(),
        "roc_auc": area,
        "roc_auc_low": max(0.0, area - margin),
        "roc_auc_high": min(1.0, area + margin),
        "average_precision": metrics.average_precision_score(truth, score),
        "brier": metrics.brier_score_loss(truth, score),
        "log_loss": metrics.log_loss(truth, np.clip(score, 1e-6, 1 - 1e-6)),
        "precision": tp / max(1, tp + fp),
        "recall": tp / positives,
        "f1": 2 * tp / max(1, 2 * tp + fp + fn),
        "accuracy": (tp + tn) / len(truth),
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        # Share of all positives caught by reviewing only the riskiest tenth.
        "top_decile_capture": truth[top].sum() / positives,
    }


def _area_margin(area: float, positives: int, negatives: int) -> float:
    """Half the width of the 95% interval of a ROC AUC (Hanley and McNeil, 1982)."""
    both_positive, both_negative = area / (2 - area), 2 * area ** 2 / (1 + area)
    spread = (area * (1 - area) + (positives - 1) * (both_positive - area ** 2)
              + (negatives - 1) * (both_negative - area ** 2)) / (positives * negatives)
    return 1.96 * float(np.sqrt(max(0.0, spread)))


def curves(truth: np.ndarray, score: np.ndarray, points: int = 80) -> dict[str, Any]:
    truth = np.asarray(truth).astype(int)
    fpr, tpr, _ = metrics.roc_curve(truth, score)
    precision, recall, _ = metrics.precision_recall_curve(truth, score)
    grid = np.linspace(0, 1, points)
    found = recall > 0  # before the first correct warning, precision says nothing
    return {
        "roc": {"x": grid, "y": np.interp(grid, fpr, tpr)},
        "pr": {"x": grid, "y": np.interp(grid, recall[found][::-1], precision[found][::-1])},
        "calibration": _calibration(truth, score),
        "thresholds": _threshold_table(truth, score),
    }


def _calibration(truth: np.ndarray, score: np.ndarray, bins: int = 10) -> list[dict[str, Any]]:
    edges = np.unique(np.quantile(score, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        return []
    group = np.clip(np.searchsorted(edges, score, side="right") - 1, 0, len(edges) - 2)
    return [
        {"predicted": score[group == index].mean(), "observed": truth[group == index].mean(),
         "count": int((group == index).sum())}
        for index in range(len(edges) - 1) if (group == index).any()
    ]


def _threshold_table(truth: np.ndarray, score: np.ndarray) -> dict[str, Any]:
    """Counts at every threshold, so the page can move the cut-off without another request."""
    flagged = score[None, :] >= THRESHOLDS[:, None]
    tp = (flagged & (truth == 1)).sum(axis=1)
    fp = (flagged & (truth == 0)).sum(axis=1)
    return {"threshold": THRESHOLDS, "tp": tp, "fp": fp, "fn": truth.sum() - tp, "tn": (truth == 0).sum() - fp}
