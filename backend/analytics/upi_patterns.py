"""Finds where payments fail more than they should: risky combinations and short outages."""
from __future__ import annotations

from itertools import combinations
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from backend.analytics.upi_common import DIMENSIONS, failed, failure_class, has_values, usable_dimensions, with_bands

_TRIPLE_DIMENSIONS = ("payer_bank", "psp_app", "txn_type", "network_type", "amount_band", "hour_band")


def risky_segments(frame: pd.DataFrame, min_support: int | None = None, limit: int = 20) -> dict[str, Any]:
    """Search every combination of up to three columns for a failure rate chance cannot explain.

    Each combination gets a one-sided binomial test against the overall rate. Benjamini-Hochberg
    keeps the false-discovery rate at 1%, because many combinations are tested. A combination is
    reported only when it adds something beyond the simpler ones it contains.
    """
    frame = with_bands(frame)
    bad = failed(frame).astype(float)
    total, overall = len(frame), float(bad.mean()) if len(frame) else 0.0
    support = min_support or max(40, int(0.002 * total))
    if total < 200 or overall == 0:
        return {"overall_rate": overall, "tested": 0, "min_support": support, "segments": []}

    names = usable_dimensions(frame)
    codes = {name: frame[name].cat.codes.to_numpy() if hasattr(frame[name], "cat")
             else pd.Categorical(frame[name]).codes for name in names}
    levels = {name: list(frame[name].cat.categories) if hasattr(frame[name], "cat")
              else list(pd.Categorical(frame[name]).categories) for name in names}

    found: dict[tuple[tuple[str, int], ...], dict[str, float]] = {}
    for size in (1, 2, 3):
        pool = names if size < 3 else [name for name in names if name in _TRIPLE_DIMENSIONS]
        for group in combinations(pool, size):
            key, valid = np.zeros(total, dtype=np.int64), np.ones(total, dtype=bool)
            for name in group:
                key = key * len(levels[name]) + codes[name]
                valid &= codes[name] >= 0
            cells = int(np.prod([len(levels[name]) for name in group]))
            count = np.bincount(key[valid], minlength=cells)
            fails = np.bincount(key[valid], weights=bad[valid], minlength=cells)
            for cell in np.flatnonzero(count >= support):
                found[_decode(int(cell), group, levels)] = {"count": int(count[cell]), "failed": int(fails[cell])}

    if not found:
        return {"overall_rate": overall, "tested": 0, "min_support": support, "segments": []}

    keys = list(found)
    count = np.array([found[key]["count"] for key in keys])
    fails = np.array([found[key]["failed"] for key in keys])
    p_values = stats.binom.sf(fails - 1, count, overall)
    q_values = stats.false_discovery_control(p_values)

    segments = []
    for key, n, k, q in zip(keys, count, fails, q_values, strict=True):
        share = k / n
        if q > 0.01 or share < 1.3 * overall or not _adds_information(key, n, k, found):
            continue
        segments.append({
            "conditions": [{"dimension": name, "label": DIMENSIONS[name], "value": str(levels[name][code])}
                           for name, code in key],
            "transactions": int(n),
            "failed": int(k),
            "failure_rate": share,
            "times_average": share / overall,
            "extra_failures": k - n * overall,
            "q_value": q,
            "main_reason": _main_reason(frame, bad, [(name, codes[name] == code) for name, code in key]),
        })
    segments.sort(key=lambda item: item["extra_failures"], reverse=True)
    return {"overall_rate": overall, "tested": len(keys), "min_support": support, "segments": segments[:limit]}


def _decode(cell: int, group: tuple[str, ...], levels: dict[str, list]) -> tuple[tuple[str, int], ...]:
    parts = []
    for name in reversed(group):
        cell, code = divmod(cell, len(levels[name]))
        parts.append((name, code))
    return tuple(reversed(parts))


def _adds_information(key: tuple, count: int, fails: int, found: dict) -> bool:
    for size in range(1, len(key)):
        for parent in combinations(key, size):
            known = found.get(parent)
            if known is None:
                continue
            parent_rate = known["failed"] / known["count"]
            if fails / count < 1.25 * parent_rate or stats.binom.sf(fails - 1, count, parent_rate) > 0.005:
                return False
    return True


def _main_reason(frame: pd.DataFrame, bad: np.ndarray, masks: list[tuple[str, np.ndarray]]) -> str | None:
    if not has_values(frame, "failure_reason"):
        return None
    keep = bad > 0
    for _, mask in masks:
        keep = keep & mask
    counts = frame.loc[keep, "failure_reason"].value_counts()
    return str(counts.index[0]) if len(counts) and counts.iloc[0] > 0 else None


def outages(frame: pd.DataFrame, limit: int = 25) -> list[dict[str, Any]]:
    """Find short periods when one bank failed far more often than it normally does.

    Windows of one, two and three hours slide over each bank's payments. A window counts when
    its number of failures would be almost impossible at that bank's usual rate.
    """
    if len(frame) < 200:
        return []
    start = frame["timestamp"].min().floor("h")
    hour = ((frame["timestamp"] - start) // pd.Timedelta(hours=1)).to_numpy()
    hours = int(hour.max()) + 1
    bad = failed(frame)
    if has_values(frame, "failure_reason"):
        kinds = failure_class(frame["failure_reason"]).to_numpy()
        # Customer mistakes are not outages, so business declines are not counted here.
        bad = bad & (kinds != "Business")

    results = []
    for side in ("payer", "payee"):
        banks = frame[f"{side}_bank"]
        for bank in banks.dropna().unique():
            mask = (banks == bank).to_numpy()
            if mask.sum() < 80:
                continue
            count = np.bincount(hour[mask], minlength=hours)
            fails = np.bincount(hour[mask], weights=bad[mask].astype(float), minlength=hours)
            usual = max(fails.sum() / count.sum(), 0.002)
            hot = np.zeros(hours, dtype=bool)
            for width in (1, 2, 3):
                if hours < width:
                    continue
                window_count = np.convolve(count, np.ones(width), "valid")
                window_fails = np.convolve(fails, np.ones(width), "valid")
                chance = stats.binom.sf(np.round(window_fails) - 1, window_count.astype(int), usual)
                hit = (chance < 2e-6) & (window_fails >= 4) & (window_fails >= 4 * usual * window_count)
                for index in np.flatnonzero(hit):
                    hot[index : index + width] = True
            # A wide window also covers normal hours beside the trouble, so those are trimmed off the ends.
            normal = stats.binom.sf(fails - 1, count, usual) > 0.05
            for first, last in _runs(hot):
                while first < last and normal[first]:
                    first += 1
                while first < last and normal[last]:
                    last -= 1
                results.append(_describe_outage(frame, bad, mask & (hour >= first) & (hour <= last), str(bank), side, usual))
    results = [item for item in results if item]
    return sorted(results, key=lambda item: item["extra_failures"], reverse=True)[:limit]


def _runs(flags: np.ndarray, gap: int = 1) -> list[tuple[int, int]]:
    """Consecutive True positions, joining runs separated by at most ``gap`` False values."""
    runs: list[tuple[int, int]] = []
    for index in np.flatnonzero(flags):
        if runs and index - runs[-1][1] <= gap + 1:
            runs[-1] = (runs[-1][0], int(index))
        else:
            runs.append((int(index), int(index)))
    return runs


def _describe_outage(frame: pd.DataFrame, bad: np.ndarray, mask: np.ndarray, bank: str, side: str,
                     usual: float) -> dict[str, Any] | None:
    failing = frame[mask & bad]
    if failing.empty:
        return None
    begin, end = failing["timestamp"].min(), failing["timestamp"].max()
    inside = mask & frame["timestamp"].between(begin, end).to_numpy()
    count, fails = int(inside.sum()), int((inside & bad).sum())
    reasons = failing["failure_reason"].value_counts() if has_values(failing, "failure_reason") else []
    return {
        "bank": bank,
        "side": side,
        "start": begin,
        "end": end,
        "minutes": max(1, round((end - begin).total_seconds() / 60)),
        "transactions": count,
        "failed": fails,
        "failure_rate": fails / count,
        "usual_rate": usual,
        "extra_failures": fails - usual * count,
        "value_affected": failing["amount"].sum(),
        "main_reason": str(reasons.index[0]) if len(reasons) else None,
    }
