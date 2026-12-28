"""Features known *before* a payment finishes.

Every history feature looks strictly backwards in time. The outcome, failure reason and response
time of the payment itself are never used, because they are not known when a prediction is needed.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from backend.analytics.upi_common import has_values

CATEGORICAL = {
    "payer_bank": "Payer bank",
    "payee_bank": "Payee bank",
    "psp_app": "UPI app",
    "txn_type": "Payment type",
    "merchant_category": "Merchant category",
    "device_type": "Device",
    "network_type": "Network",
    "state": "State",
}
NUMERIC = {
    "amount_log": "Amount",
    "hour_sin": "Time of day (sine)",
    "hour_cos": "Time of day (cosine)",
    "weekday": "Day of week",
    "month_day": "Day of month",
    "late_window": "Late-night maintenance window",
    "load_1h": "Payments in the last hour",
    "system_fail_1h": "Overall failure rate, last hour",
    "payer_bank_fail_1h": "Payer bank failure rate, last hour",
    "payer_bank_fail_24h": "Payer bank failure rate, last 24 hours",
    "payee_bank_fail_1h": "Payee bank failure rate, last hour",
    "payee_bank_fail_24h": "Payee bank failure rate, last 24 hours",
    "route_fail_7d": "Bank and app failure rate, last 7 days",
    "payer_txns_24h": "Payer's payments in the last 24 hours",
    "payer_fail_30d": "Payer's failure rate, last 30 days",
    "payer_fails_1h": "Payer's failed attempts in the last hour",
    "retry_1h": "Same payment tried in the last hour",
    "payer_gap_log": "Time since the payer's last payment",
    "amount_vs_usual": "Amount against the payer's usual",
    "new_payee": "First payment to this payee",
}
_PAYER_FEATURES = {"payer_txns_24h", "payer_fail_30d", "payer_fails_1h", "retry_1h", "payer_gap_log",
                   "amount_vs_usual", "new_payee"}
HOUR = 3_600


def feature_names(frame: pd.DataFrame) -> tuple[list[str], list[str]]:
    """Leave out features whose source column is missing from this dataset."""
    numeric = list(NUMERIC)
    if not has_values(frame, "payer_id"):
        numeric = [name for name in numeric if name not in _PAYER_FEATURES]
    elif not has_values(frame, "payee_id"):
        numeric = [name for name in numeric if name not in ("new_payee", "retry_1h")]
    if not has_values(frame, "psp_app"):
        numeric.remove("route_fail_7d")
    categorical = [name for name in CATEGORICAL if has_values(frame, name) and frame[name].nunique() > 1]
    return numeric, categorical


def build_features(frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` must be sorted by time. Rows with an unknown status are allowed (for scoring)."""
    stamp = frame["timestamp"]
    seconds = ((stamp - stamp.min()) // pd.Timedelta(seconds=1)).to_numpy(dtype=np.int64)
    known = frame["status"].isin(["SUCCESS", "FAILED"]).to_numpy(dtype=float)
    bad = (frame["status"] == "FAILED").to_numpy(dtype=float)
    everyone = np.zeros(len(frame), dtype=np.int64)
    prior = _past_mean(bad, known)

    def failure_rate(group: np.ndarray, window: int, weight: float) -> np.ndarray:
        """Recent failure rate, pulled towards the overall rate when there are few payments."""
        fails, count = past_window(seconds, group, window, bad, known)
        return (fails + prior * weight) / (count + weight)

    payer_bank, payee_bank = codes(frame["payer_bank"]), codes(frame["payee_bank"])
    route = codes(frame["payer_bank"].astype(str) + "|" + frame["psp_app"].astype(str))
    hour = stamp.dt.hour.to_numpy() + stamp.dt.minute.to_numpy() / 60
    amount = frame["amount"].to_numpy(dtype=float)

    out = pd.DataFrame(index=frame.index)
    out["amount_log"] = np.log1p(amount)
    out["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    out["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    out["weekday"] = stamp.dt.dayofweek.to_numpy(dtype=float)
    out["month_day"] = stamp.dt.day.to_numpy(dtype=float)
    out["late_window"] = ((hour >= 23) | (hour < 1)).astype(float)
    out["load_1h"] = past_window(seconds, everyone, HOUR, np.ones(len(frame)))[0]
    out["system_fail_1h"] = failure_rate(everyone, HOUR, 20)
    out["payer_bank_fail_1h"] = failure_rate(payer_bank, HOUR, 6)
    out["payer_bank_fail_24h"] = failure_rate(payer_bank, 24 * HOUR, 30)
    out["payee_bank_fail_1h"] = failure_rate(payee_bank, HOUR, 6)
    out["payee_bank_fail_24h"] = failure_rate(payee_bank, 24 * HOUR, 30)
    out["route_fail_7d"] = failure_rate(route, 7 * 24 * HOUR, 40)

    if has_values(frame, "payer_id"):
        payer = codes(frame["payer_id"])
        out["payer_txns_24h"] = past_window(seconds, payer, 24 * HOUR, np.ones(len(frame)))[0]
        out["payer_fail_30d"] = failure_rate(payer, 30 * 24 * HOUR, 5)
        out["payer_fails_1h"] = past_window(seconds, payer, HOUR, bad)[0]
        grouped = pd.Series(seconds).groupby(payer)
        out["payer_gap_log"] = np.log1p((seconds - grouped.shift().to_numpy()) / 60)
        log_amount = pd.Series(np.log1p(amount))
        running = log_amount.groupby(payer).cumsum() - log_amount
        earlier = log_amount.groupby(payer).cumcount()
        usual = (running / earlier.where(earlier > 0)).to_numpy()
        out["amount_vs_usual"] = np.log1p(amount) - usual
        pair = codes(frame["payer_id"].astype(str) + "|" + frame["payee_id"].astype(str))
        out["new_payee"] = (~pd.Series(pair).duplicated()).to_numpy(dtype=float)
        attempt = codes(frame["payer_id"].astype(str) + "|" + frame["payee_id"].astype(str) + "|" + frame["amount"].astype(str))
        out["retry_1h"] = past_window(seconds, attempt, HOUR, np.ones(len(frame)))[0]
        out.loc[payer == -1, list(_PAYER_FEATURES)] = np.nan
    for name in CATEGORICAL:
        out[name] = frame[name].astype(object).where(frame[name].notna(), "Not given").astype(str)
    return out


def codes(values: pd.Series) -> np.ndarray:
    return pd.factorize(values.astype(object))[0].astype(np.int64)


def _past_mean(values: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Running average of earlier rows, starting from a neutral 5% guess."""
    total = np.cumsum(values) - values
    count = np.cumsum(weights) - weights
    return (total + 0.05 * 200) / (count + 200)


def past_window(seconds: np.ndarray, group: np.ndarray, window: int, *values: np.ndarray) -> list[np.ndarray]:
    """Sum ``values`` over earlier rows of the same group within ``window`` seconds.

    Rows with the same timestamp are excluded, so a row never sees itself or its future.
    """
    span = int(seconds.max()) + window + 2 if len(seconds) else 1
    base = (group + 1) * span  # one non-overlapping number range per group
    key = base + seconds
    order = np.argsort(key, kind="stable")
    ordered = key[order]
    left = np.searchsorted(ordered, np.maximum(key - window, base), side="left")
    right = np.searchsorted(ordered, key, side="left")
    sums = []
    for value in values:
        running = np.concatenate([[0.0], np.cumsum(value[order])])
        sums.append(running[right] - running[left])
    return sums
