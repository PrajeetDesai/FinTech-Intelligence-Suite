"""Descriptive UPI analytics: headline figures, trends and bank performance."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from backend.analytics.upi_common import (
    AMOUNT_BANDS,
    DIMENSIONS,
    failed,
    failure_class,
    has_values,
    rate,
    with_bands,
)
from backend.errors import AppError

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
FEW_PAYMENTS = 30  # an hourly failure rate from fewer payments than this is mostly chance


def filter_options(frame: pd.DataFrame) -> dict[str, Any]:
    def values(column: str) -> list[str]:
        return [str(v) for v in frame[column].value_counts().loc[lambda s: s > 0].head(80).index] if has_values(frame, column) else []

    return {
        "start": frame["timestamp"].min(),
        "end": frame["timestamp"].max(),
        "payer_banks": values("payer_bank"),
        "payee_banks": values("payee_bank"),
        "apps": values("psp_app"),
        "types": values("txn_type"),
        "states": values("state"),
        "categories": values("merchant_category"),
        "devices": values("device_type"),
        "networks": values("network_type"),
        "max_amount": frame["amount"].max(),
        "columns": [name for name in DIMENSIONS if name in ("amount_band", "hour_band") or has_values(frame, name)],
    }


def require_rows(frame: pd.DataFrame) -> None:
    if frame.empty:
        raise AppError("No payments match these filters. Widen the dates or clear a filter.", 422)


def headline(frame: pd.DataFrame) -> dict[str, Any]:
    bad = failed(frame)
    count = len(frame)
    classes = failure_class(frame.loc[bad, "failure_reason"]) if has_values(frame, "failure_reason") else None
    response = frame["response_ms"].dropna()
    return {
        "transactions": count,
        "value": frame["amount"].sum(),
        "failed": int(bad.sum()),
        "failed_value": frame.loc[bad, "amount"].sum(),
        "success_rate": rate(count - bad.sum(), count),
        "failure_rate": rate(bad.sum(), count),
        "technical_rate": rate((classes == "Technical").sum(), count) if classes is not None else None,
        "business_rate": rate((classes == "Business").sum(), count) if classes is not None else None,
        "average_amount": frame["amount"].mean() if count else None,
        "median_response": response.median() if len(response) else None,
        "p95_response": response.quantile(0.95) if len(response) else None,
        "payers": int(frame["payer_id"].nunique()) or None,
    }


def recent_change(frame: pd.DataFrame, days: int = 7) -> dict[str, Any] | None:
    """Compare the last week in view with the week before it."""
    end = frame["timestamp"].max().normalize() + pd.Timedelta(days=1)
    middle, start = end - pd.Timedelta(days=days), end - pd.Timedelta(days=2 * days)
    if frame["timestamp"].min() > start + pd.Timedelta(days=1):
        return None
    now = frame[frame["timestamp"] >= middle]
    before = frame[(frame["timestamp"] >= start) & (frame["timestamp"] < middle)]
    if len(now) < 30 or len(before) < 30:
        return None
    return {
        "label": f"last {days} days against the {days} before",
        "transactions": len(now) / len(before) - 1,
        "value": now["amount"].sum() / before["amount"].sum() - 1,
        "failure_rate": failed(now).mean() - failed(before).mean(),
    }


def _bucket(frame: pd.DataFrame, granularity: str) -> tuple[pd.Series, str]:
    span = (frame["timestamp"].max() - frame["timestamp"].min()).days
    if granularity == "auto":
        granularity = "hour" if span <= 4 else "day" if span <= 120 else "week"
    if granularity == "hour":
        return frame["timestamp"].dt.floor("h"), granularity
    if granularity == "day":
        return frame["timestamp"].dt.normalize(), granularity
    if granularity == "week":
        day = frame["timestamp"].dt.normalize()
        return day - pd.to_timedelta(day.dt.dayofweek, unit="D"), granularity
    raise AppError("Granularity must be auto, hour, day or week.")


def time_series(frame: pd.DataFrame, granularity: str = "auto") -> dict[str, Any]:
    bucket, granularity = _bucket(frame, granularity)
    table = pd.DataFrame({"bucket": bucket, "failed": failed(frame), "amount": frame["amount"]})
    grouped = table.groupby("bucket").agg(count=("failed", "size"), failed=("failed", "sum"), value=("amount", "sum"))
    step = {"hour": "h", "day": "D", "week": "7D"}[granularity]
    grouped = grouped.reindex(pd.date_range(grouped.index.min(), grouped.index.max(), freq=step), fill_value=0)
    smooth = {"hour": 24, "day": 7, "week": 4}[granularity]
    rolling = grouped["failed"].rolling(smooth, min_periods=1).sum() / grouped["count"].rolling(smooth, min_periods=1).sum()
    return {
        "granularity": granularity,
        "labels": list(grouped.index),
        "count": grouped["count"].tolist(),
        "failed": grouped["failed"].tolist(),
        "succeeded": (grouped["count"] - grouped["failed"]).tolist(),
        "value": grouped["value"].tolist(),
        "failure_rate": [rate(f, c) for f, c in zip(grouped["failed"], grouped["count"], strict=True)],
        "failure_rate_smooth": rolling.tolist(),
        "smooth_window": smooth,
    }


def week_heatmap(frame: pd.DataFrame) -> dict[str, Any]:
    index = frame["timestamp"].dt.dayofweek.to_numpy() * 24 + frame["timestamp"].dt.hour.to_numpy()
    count = np.bincount(index, minlength=168)
    bad = np.bincount(index, weights=failed(frame).astype(float), minlength=168)
    share = np.where(count > 0, bad / np.maximum(count, 1), np.nan)
    return {"weekdays": WEEKDAYS, "count": count.reshape(7, 24), "failure_rate": share.reshape(7, 24)}


def failure_reasons(frame: pd.DataFrame) -> list[dict[str, Any]]:
    bad = frame[failed(frame)]
    if bad.empty or not has_values(bad, "failure_reason"):
        return []
    table = bad.assign(kind=failure_class(bad["failure_reason"])).groupby("failure_reason", observed=True).agg(
        count=("amount", "size"), value=("amount", "sum"), kind=("kind", "first")).sort_values("count", ascending=False)
    return [
        {"reason": str(name), "count": int(row["count"]), "share": row["count"] / len(bad),
         "value": row["value"], "kind": row["kind"]}
        for name, row in table.iterrows()
    ]


def breakdown(frame: pd.DataFrame, dimension: str) -> list[dict[str, Any]]:
    if dimension not in DIMENSIONS:
        raise AppError(f"Unknown dimension {dimension!r}.")
    if dimension in ("amount_band", "hour_band"):
        frame = with_bands(frame)
    if not has_values(frame, dimension):
        return []
    table = pd.DataFrame({"key": frame[dimension], "failed": failed(frame), "amount": frame["amount"]})
    grouped = table.groupby("key", observed=True).agg(count=("failed", "size"), failed=("failed", "sum"),
                                                     value=("amount", "sum"))
    if dimension not in ("amount_band", "hour_band"):
        grouped = grouped.sort_values("count", ascending=False)
    return [
        {"name": str(name), "count": int(row["count"]), "share": row["count"] / len(frame),
         "value": row["value"], "failure_rate": rate(row["failed"], row["count"])}
        for name, row in grouped.iterrows()
    ]


def day_profile(frame: pd.DataFrame) -> dict[str, Any]:
    """Average payments per hour on weekdays and weekends, plus the failure rate by hour."""
    hour = frame["timestamp"].dt.hour.to_numpy()
    weekend = (frame["timestamp"].dt.dayofweek >= 5).to_numpy()
    day = frame["timestamp"].dt.normalize()
    bad = failed(frame).astype(float)
    result: dict[str, Any] = {"hours": list(range(24))}
    for name, mask in (("weekday", ~weekend), ("weekend", weekend)):
        days = max(1, day[mask].nunique())
        result[name] = (np.bincount(hour[mask], minlength=24) / days).tolist()
    total = np.bincount(hour, minlength=24)
    result["failure_rate"] = [rate(b, c) if c >= FEW_PAYMENTS else None
                              for b, c in zip(np.bincount(hour, weights=bad, minlength=24), total, strict=True)]
    result["volume_share"] = (total / max(1, total.sum())).tolist()
    return result


def split_series(frame: pd.DataFrame, dimension: str, granularity: str = "auto", limit: int = 5) -> dict[str, Any]:
    """Volume and failure rate over time for the largest values of one dimension."""
    if dimension not in DIMENSIONS or not (dimension.endswith("_band") or has_values(frame, dimension)):
        raise AppError("Choose a column that exists in this dataset.")
    frame = with_bands(frame)
    bucket, granularity = _bucket(frame, granularity)
    top = [str(name) for name in frame[dimension].value_counts().loc[lambda s: s > 0].head(limit).index]
    table = pd.DataFrame({"bucket": bucket, "key": frame[dimension].astype(object), "failed": failed(frame)})
    table = table[table["key"].isin(top)]
    grouped = table.groupby(["bucket", "key"])["failed"].agg(["size", "sum"]).unstack("key")
    counts = grouped["size"].fillna(0)
    bad = grouped["sum"].fillna(0)
    window = {"hour": 24, "day": 7, "week": 4}[granularity]
    smooth = bad.rolling(window, min_periods=1).sum() / counts.rolling(window, min_periods=1).sum()
    return {
        "granularity": granularity,
        "smooth_window": window,
        "labels": list(counts.index),
        "series": [
            {"name": name, "count": counts[name].tolist(), "failure_rate": smooth[name].tolist()}
            for name in top if name in counts
        ],
    }


def wilson_interval(bad: float, count: float, z: float = 1.96) -> tuple[float, float]:
    """Confidence range for a rate that stays sensible for small counts."""
    if count == 0:
        return 0.0, 1.0
    p = bad / count
    centre = (p + z * z / (2 * count)) / (1 + z * z / count)
    half = z * np.sqrt(p * (1 - p) / count + z * z / (4 * count * count)) / (1 + z * z / count)
    return max(0.0, centre - half), min(1.0, centre + half)


def bank_performance(frame: pd.DataFrame, side: str = "payer") -> dict[str, Any]:
    column = _bank_column(side)
    bad = failed(frame)
    kinds = failure_class(frame["failure_reason"]) if has_values(frame, "failure_reason") else pd.Series(None, index=frame.index)
    week = _bucket(frame, "week")[0]
    table = pd.DataFrame({"bank": frame[column].astype(str), "failed": bad, "amount": frame["amount"],
                          "technical": (kinds == "Technical").to_numpy(), "business": (kinds == "Business").to_numpy(),
                          "response": frame["response_ms"], "week": week})
    grouped = table.groupby("bank").agg(
        count=("failed", "size"), failed=("failed", "sum"), value=("amount", "sum"), technical=("technical", "sum"),
        business=("business", "sum"), median_response=("response", "median"),
        p95_response=("response", lambda values: values.quantile(0.95)))
    weekly = table.groupby(["bank", "week"])["failed"].mean().unstack("week")
    overall = bad.mean()

    banks = []
    for name, row in grouped.sort_values("count", ascending=False).iterrows():
        low, high = wilson_interval(row["failed"], row["count"])
        banks.append({
            "bank": name,
            "transactions": int(row["count"]),
            "share": row["count"] / len(frame),
            "value": row["value"],
            "success_rate": 1 - row["failed"] / row["count"],
            "failure_rate": row["failed"] / row["count"],
            "failure_low": low,
            "failure_high": high,
            "technical_rate": row["technical"] / row["count"],
            "business_rate": row["business"] / row["count"],
            "median_response": row["median_response"],
            "p95_response": row["p95_response"],
            # Only call a bank better or worse when its whole confidence range is on one side.
            "standing": "worse" if low > overall else "better" if high < overall else "average",
            "weekly_failure_rate": weekly.loc[name].tolist(),
        })
    return {"side": side, "overall_failure_rate": overall, "weeks": list(weekly.columns), "banks": banks}


def _bank_column(side: str) -> str:
    if side not in ("payer", "payee"):
        raise AppError("Side must be payer or payee.")
    return f"{side}_bank"


def bank_detail(frame: pd.DataFrame, bank: str, side: str = "payer") -> dict[str, Any]:
    column = _bank_column(side)
    part = frame[frame[column] == bank]
    if part.empty:
        raise AppError(f"No payments for {bank} with these filters.", 404)
    other = "payee_bank" if side == "payer" else "payer_bank"
    return {
        "bank": bank,
        "side": side,
        "headline": headline(part),
        "series": time_series(part),
        "hours": day_profile(part)["failure_rate"],
        "overall_hours": day_profile(frame)["failure_rate"],
        "reasons": failure_reasons(part),
        "other_banks": breakdown(part, other),
        "apps": breakdown(part, "psp_app"),
    }


def bank_matrix(frame: pd.DataFrame, limit: int = 12, min_count: int = 20) -> dict[str, Any]:
    """Failure rate for every payer-bank and payee-bank pair. Thin pairs are left blank."""
    payer = [str(b) for b in frame["payer_bank"].value_counts().loc[lambda s: s > 0].head(limit).index]
    payee = [str(b) for b in frame["payee_bank"].value_counts().loc[lambda s: s > 0].head(limit).index]
    table = pd.DataFrame({"payer": frame["payer_bank"].astype(str), "payee": frame["payee_bank"].astype(str),
                          "failed": failed(frame).astype(float)})
    grouped = table.groupby(["payer", "payee"])["failed"].agg(["size", "mean"])
    count = grouped["size"].unstack("payee").reindex(index=payer, columns=payee).fillna(0)
    share = grouped["mean"].unstack("payee").reindex(index=payer, columns=payee).where(count >= min_count)
    return {"payer_banks": payer, "payee_banks": payee, "count": count.to_numpy(), "failure_rate": share.to_numpy(),
            "min_count": min_count}


def insights(frame: pd.DataFrame) -> list[dict[str, str]]:
    """A few plain sentences about what stands out in the current view."""
    notes: list[dict[str, str]] = []
    overall = failed(frame).mean()
    if overall == 0 or len(frame) < 100:
        return notes

    reasons = failure_reasons(frame)
    if reasons:
        top = reasons[0]
        notes.append({"section": "failures", "text":
                      f"{top['reason']} is the most common cause: {top['share']:.0%} of all failures."})

    banks = bank_performance(frame, "payer")["banks"]
    worse = [bank for bank in banks if bank["standing"] == "worse"]
    if worse:
        worst = max(worse, key=lambda bank: bank["failure_rate"])
        notes.append({"section": "banks", "text":
                      f"{worst['bank']} fails most often as the payer bank: {worst['failure_rate']:.1%} "
                      f"of {worst['transactions']:,} payments, against {overall:.1%} overall."})

    hour = frame["timestamp"].dt.hour.to_numpy()
    by_hour = zip(np.bincount(hour, weights=failed(frame).astype(float), minlength=24), np.bincount(hour, minlength=24), strict=True)
    # Quiet hours swing widely by chance, so an hour counts only when its whole confidence range is above average.
    peaks = [(bad / count, at) for at, (bad, count) in enumerate(by_hour) if count and wilson_interval(bad, count)[0] > overall]
    if peaks:
        value, at = max(peaks)
        notes.append({"section": "trends", "text":
                      f"Failures peak between {at:02d}:00 and {(at + 1) % 24:02d}:00, when {value:.1%} of payments fail."})

    if has_values(frame, "network_type"):
        networks = [row for row in breakdown(frame, "network_type") if row["count"] >= 100]
        if len(networks) > 1:
            worst_net = max(networks, key=lambda row: row["failure_rate"])
            best_net = min(networks, key=lambda row: row["failure_rate"])
            if worst_net["failure_rate"] > 1.3 * best_net["failure_rate"]:
                notes.append({"section": "failures", "text":
                              f"Payments on {worst_net['name']} fail {worst_net['failure_rate']:.1%} of the time, "
                              f"against {best_net['failure_rate']:.1%} on {best_net['name']}."})
    return notes


def overview(frame: pd.DataFrame) -> dict[str, Any]:
    require_rows(frame)
    return {
        "headline": headline(frame),
        "change": recent_change(frame),
        "series": time_series(frame),
        "heatmap": week_heatmap(frame),
        "reasons": failure_reasons(frame),
        "types": breakdown(frame, "txn_type"),
        "profile": day_profile(frame),
        "insights": insights(frame),
    }


def trends(frame: pd.DataFrame, granularity: str, dimension: str) -> dict[str, Any]:
    require_rows(frame)
    return {
        "series": time_series(frame, granularity),
        "split": split_series(frame, dimension, granularity),
        "dimension": dimension,
        "dimension_label": DIMENSIONS[dimension],
        "breakdown": breakdown(frame, dimension)[:15],
        "profile": day_profile(frame),
        "amounts": breakdown(frame, "amount_band"),
        "amount_bands": AMOUNT_BANDS,
    }
