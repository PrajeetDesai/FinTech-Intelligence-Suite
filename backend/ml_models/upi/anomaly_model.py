"""Unusual-payment detection with an isolation forest and plain-language reasons."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from backend.analytics.upi_common import has_values
from backend.config import get_settings
from backend.errors import AppError
from backend.formatting import rupees
from backend.ml_models.upi.features import HOUR, codes, past_window

MIN_ROWS = 500
CATEGORIES = {
    "burst": "Rapid repeat payments",
    "amount": "Unusually large amount",
    "place": "Unusual place",
    "failures": "Repeated failures",
    "hour": "Unusual hour",
    "mix": "Unusual combination",
}


def behaviour_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Describe how each payment compares with the payer's own habits. ``frame`` is sorted by time."""
    seconds = ((frame["timestamp"] - frame["timestamp"].min()) // pd.Timedelta(seconds=1)).to_numpy(dtype=np.int64)
    amount = frame["amount"].to_numpy(dtype=float)
    ones = np.ones(len(frame))
    hour = frame["timestamp"].dt.hour.to_numpy()
    hour_share = np.bincount(hour, minlength=24) / len(frame)
    out = pd.DataFrame(index=frame.index)
    out["amount_log"] = np.log1p(amount)
    out["hour_rarity"] = -np.log(np.maximum(hour_share[hour], 1e-4))
    if not has_values(frame, "payer_id"):
        return out

    payer = codes(frame["payer_id"])
    bad = (frame["status"] == "FAILED").to_numpy(dtype=float)
    burst, burst_value = past_window(seconds, payer, HOUR, ones, amount)
    out["payments_10m"] = past_window(seconds, payer, HOUR // 6, ones)[0]
    out["payments_1h"] = burst
    out["value_1h_log"] = np.log1p(burst_value + amount)
    out["failures_1h"] = past_window(seconds, payer, HOUR, bad)[0]

    # Compare with the payer's median rather than the mean, which one large payment would drag up.
    log_amount = pd.Series(np.log1p(amount))
    grouped = log_amount.groupby(payer)
    enough = grouped.transform("size").to_numpy() >= 4
    usual = np.where(enough, grouped.transform("median").to_numpy(), float(log_amount.median()))
    out["amount_vs_usual"] = np.log1p(amount) - usual
    if has_values(frame, "state"):
        home = frame["state"].astype(object).groupby(payer).transform(lambda s: s.mode().iloc[0] if s.notna().any() else None)
        away = (frame["state"].astype(object).to_numpy() != home.to_numpy()) & frame["state"].notna().to_numpy()
        out["away_from_home"] = away.astype(float)
    if has_values(frame, "payee_id"):
        pair = codes(frame["payer_id"].astype(str) + "|" + frame["payee_id"].astype(str))
        out["repeat_payee_1h"] = past_window(seconds, pair, HOUR, ones)[0]
    out.loc[payer == -1, [name for name in out if name not in ("amount_log", "hour_rarity")]] = 0.0
    return out


def detect(frame: pd.DataFrame, share: float, progress: Callable[[float, str], None]) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Return the most unusual ``share`` of payments with a 0-100 score and reasons."""
    from sklearn.ensemble import IsolationForest

    if not 0.001 <= share <= 0.10:
        raise AppError("The share to flag must be between 0.1% and 10%.")
    if len(frame) < MIN_ROWS:
        raise AppError(f"Anomaly detection needs at least {MIN_ROWS} payments.")
    progress(0.1, "Comparing each payment with the payer's habits")
    features = behaviour_features(frame)
    # Standardise by the spread of the middle of the data, so extremes stay extreme.
    centre = features.median()
    spread = (features.quantile(0.95) - features.quantile(0.05)).replace(0, np.nan).fillna(features.std()).replace(0, 1.0)
    scaled = ((features - centre) / spread.fillna(1.0)).clip(-12, 12).to_numpy(dtype=np.float32)

    progress(0.35, "Fitting the isolation forest")
    forest = IsolationForest(n_estimators=200, max_samples=min(2048, len(frame)), max_features=0.8,
                             n_jobs=get_settings().model_threads, random_state=5).fit(scaled)
    progress(0.65, "Scoring payments")
    raw = -forest.score_samples(scaled)
    low, high = np.quantile(raw, 0.5), raw.max()
    score = np.clip((raw - low) / max(high - low, 1e-9), 0, 1) * 100
    count = max(1, round(share * len(frame)))
    chosen = np.argsort(-score, kind="stable")[:count]

    progress(0.85, "Writing explanations")
    flagged = frame.iloc[chosen][["id", "txn_id", "timestamp", "amount", "payer_id", "payee_id", "status"]].copy()
    flagged["score"] = np.round(score[chosen], 1)
    explained = [_explain(frame.iloc[row], features.iloc[row], centre) for row in chosen]
    flagged["category"] = [category for category, _ in explained]
    flagged["reasons"] = [reasons for _, reasons in explained]

    summary: dict[str, Any] = {
        "checked": len(frame),
        "flagged": count,
        "share": share,
        "cutoff": float(score[chosen].min()),
        "categories": flagged["category"].value_counts().rename(index=CATEGORIES).to_dict(),
        "score_histogram": np.histogram(score, bins=20, range=(0, 100))[0],
        "value_flagged": flagged["amount"].sum(),
    }
    if has_values(frame, "anomaly_label") and frame["anomaly_label"].sum() > 0:
        summary["planted"] = _compare_with_labels(frame["anomaly_label"].fillna(0).to_numpy(), score, chosen)
    return flagged, summary


def _compare_with_labels(labels: np.ndarray, score: np.ndarray, chosen: np.ndarray) -> dict[str, Any]:
    """Only possible on synthetic data, where the unusual payments were planted."""
    from sklearn.metrics import roc_auc_score

    found = labels[chosen].sum()
    return {
        "planted": int(labels.sum()),
        "found": int(found),
        "recall": found / labels.sum(),
        "precision": found / len(chosen),
        "roc_auc": roc_auc_score(labels, score),
    }


def _explain(row: pd.Series, features: pd.Series, centre: pd.Series) -> tuple[str, list[str]]:
    get = lambda name: float(features.get(name, 0.0))  # noqa: E731
    reasons: list[tuple[float, str, str]] = []
    payments = int(get("payments_1h"))
    if payments >= 3:
        reasons.append((2.0 + payments, "burst",
                        f"{payments + 1} payments by this payer within one hour"))
        if get("repeat_payee_1h") >= 3:
            reasons.append((1.5, "burst", f"{int(get('repeat_payee_1h')) + 1} of them to the same payee"))
    ratio = float(np.exp(get("amount_vs_usual")))
    if ratio >= 6:
        reasons.append((np.log(ratio) * 2, "amount",
                        f"{rupees(row['amount'])} is {ratio:,.0f} times this payer's usual amount"))
    elif row["amount"] >= 40_000:
        reasons.append((3.0, "amount", f"{rupees(row['amount'])} is far above a typical payment"))
    if get("away_from_home"):
        reasons.append((3.5, "place", f"Paid from {row['state']}, not this payer's usual state"))
    if get("failures_1h") >= 2:
        reasons.append((3.0 + get("failures_1h"), "failures", f"{int(get('failures_1h'))} failed attempts in the hour before"))
    if get("hour_rarity") - centre["hour_rarity"] > 1.6:
        reasons.append((2.2, "hour", f"Made at {row['timestamp']:%H:%M}, when few payments happen"))
    if not reasons:
        return "mix", ["No single value is extreme, but the combination is rare"]
    reasons.sort(key=lambda item: item[0], reverse=True)
    return reasons[0][1], [text for _, _, text in reasons[:4]]
