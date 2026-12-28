"""Transaction-volume monitoring: learn the normal rhythm, then flag hours and days outside it."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from backend.analytics.upi_common import failed
from backend.errors import AppError

SENSITIVITY = {"low": 4.5, "normal": 3.5, "high": 2.8}
_WEEKS_CHECKED = 4


def volume_monitor(frame: pd.DataFrame, sensitivity: str = "normal") -> dict[str, Any]:
    """Compare hourly and daily counts with a Poisson model of the usual pattern."""
    if sensitivity not in SENSITIVITY:
        raise AppError("Sensitivity must be low, normal or high.")
    limit = SENSITIVITY[sensitivity]
    hourly = _counts(frame, "h")
    if len(hourly) < 24 * 7:
        raise AppError("Volume monitoring needs at least 7 days of payments.", 422)

    expected, spread = _expected(hourly["count"], _hour_design(hourly.index))
    hourly = _judge(hourly, expected, spread, limit, min_gap=8)
    daily = _counts(frame, "D")
    daily_expected, daily_spread = _expected(daily["count"], _day_design(daily.index))
    daily = _judge(daily, daily_expected, daily_spread, limit, min_gap=20)
    return {
        "sensitivity": sensitivity,
        "limit": limit,
        "hourly": _payload(hourly),
        "daily": _payload(daily),
        "events": sorted(_events(hourly, "hour") + _events(daily, "day"), key=lambda event: event["score"], reverse=True),
        "check": {"hour": _check(hourly["count"], _hour_design(hourly.index), 24 * 7),
                  "day": _check(daily["count"], _day_design(daily.index), 7)},
        "peak_hour": {"when": hourly["count"].idxmax(), "count": hourly["count"].max()},
        "average_per_hour": hourly["count"].mean(),
        "average_per_day": daily["count"].mean(),
    }


def _counts(frame: pd.DataFrame, freq: str) -> pd.DataFrame:
    bucket = frame["timestamp"].dt.floor(freq)
    table = pd.DataFrame({"bucket": bucket, "failed": failed(frame)}).groupby("bucket")["failed"].agg(["size", "sum"])
    table.columns = ["count", "failed"]
    full = pd.date_range(table.index.min(), table.index.max(), freq=freq)
    return table.reindex(full, fill_value=0)


def _hour_design(index: pd.DatetimeIndex) -> np.ndarray:
    hour = np.eye(24)[index.hour]
    weekend = (index.dayofweek >= 5).astype(float)[:, None]
    return np.hstack([hour, hour * weekend, _trend(index)])


def _day_design(index: pd.DatetimeIndex) -> np.ndarray:
    return np.hstack([np.eye(7)[index.dayofweek], (index.day <= 5).astype(float)[:, None], _trend(index)])


def _trend(index: pd.DatetimeIndex) -> np.ndarray:
    position = np.linspace(-1, 1, len(index))
    return position[:, None]


def _expected(count: pd.Series, design: np.ndarray, until: int | None = None) -> tuple[np.ndarray, float]:
    """Fit, set aside the oddest buckets, and fit again so a surge does not teach the model.

    With ``until``, only the buckets before that position are used to learn.
    """
    from sklearn.linear_model import PoissonRegressor

    observed = count.to_numpy(dtype=float)
    known = np.arange(len(observed)) < (len(observed) if until is None else until)
    keep = known.copy()
    expected = np.full(len(observed), observed.mean())
    spread = 1.0
    for _ in range(3):
        model = PoissonRegressor(alpha=1e-3, max_iter=500).fit(design[keep], observed[keep])
        expected = np.maximum(model.predict(design), 0.05)
        residual = (observed - expected) / np.sqrt(expected)
        centre = np.median(residual[keep])
        # Real counts vary more than a pure Poisson process; measure how much, ignoring outliers.
        spread = max(1.0, 1.4826 * np.median(np.abs(residual[keep] - centre)))
        keep = known & (np.abs(residual) < 3.5 * spread)
    return expected, float(spread)


def _check(count: pd.Series, design: np.ndarray, week: int) -> dict[str, Any] | None:
    """Predict each of the last weeks from the time before it only, then measure the misses.

    Repeating the week before is the yardstick. A learned pattern is worth little unless it beats that.
    """
    observed = count.to_numpy(dtype=float)
    last = len(observed) - 1  # the final hour or day may be only partly covered by the data
    starts = [last - week * back for back in range(_WEEKS_CHECKED, 0, -1) if last - week * back >= 2 * week]
    if not starts:
        return None
    truth, learned, repeated = [], [], []
    for first in starts:
        truth.append(observed[first:first + week])
        learned.append(_expected(count, design, until=first)[0][first:first + week])
        repeated.append(observed[first - week:first])

    def misses(guess: list[np.ndarray]) -> dict[str, float]:
        miss = np.concatenate(truth) - np.concatenate(guess)
        return {"mae": np.abs(miss).mean(), "rmse": np.sqrt((miss ** 2).mean())}

    return {"weeks": len(starts), "start": count.index[starts[0]], "end": count.index[last - 1],
            "average": np.concatenate(truth).mean(), "expected": misses(learned), "last_week": misses(repeated)}


def _judge(table: pd.DataFrame, expected: np.ndarray, spread: float, limit: float, min_gap: int) -> pd.DataFrame:
    table = table.copy()
    margin = limit * spread * np.sqrt(expected)
    table["expected"] = expected
    table["low"] = np.maximum(0, expected - margin)
    table["high"] = expected + margin
    table["score"] = (table["count"] - expected) / (spread * np.sqrt(expected))
    table["flag"] = (table["score"].abs() >= limit) & ((table["count"] - expected).abs() >= min_gap)
    # The first and last bucket may be only partly covered by the data, which looks like a drop.
    edges = table.index[[0, -1]]
    table.loc[edges, "flag"] = table.loc[edges, "flag"] & (table.loc[edges, "score"] > 0)
    return table


def _payload(table: pd.DataFrame) -> dict[str, Any]:
    return {
        "labels": list(table.index),
        "count": table["count"].tolist(),
        "failed": table["failed"].tolist(),
        "expected": table["expected"].round(1).tolist(),
        "low": table["low"].round(1).tolist(),
        "high": table["high"].round(1).tolist(),
        "flag": table["flag"].tolist(),
    }


def _events(table: pd.DataFrame, unit: str) -> list[dict[str, Any]]:
    """Join neighbouring flagged buckets that moved in the same direction."""
    step = pd.Timedelta(hours=1) if unit == "hour" else pd.Timedelta(days=1)
    events: list[dict[str, Any]] = []
    for when, row in table[table["flag"]].iterrows():
        direction = "surge" if row["count"] > row["expected"] else "drop"
        last = events[-1] if events else None
        if last and last["direction"] == direction and when - last["end"] <= 2 * step:
            last["end"] = when
            last["count"] += row["count"]
            last["expected"] += row["expected"]
            last["score"] = max(last["score"], abs(row["score"]), key=abs)
        else:
            events.append({"unit": unit, "direction": direction, "start": when, "end": when,
                           "count": row["count"], "expected": row["expected"], "score": abs(row["score"])})
    for event in events:
        if unit == "hour":  # hours end at the next full hour; days are named by the last day itself
            event["end"] = event["end"] + step
        event["ratio"] = event["count"] / event["expected"]
    return events
