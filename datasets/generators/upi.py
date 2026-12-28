"""Synthetic UPI payments.

Every bank, app, person and merchant below is invented. Failure behaviour is simulated from a
known set of causes, so the analytics and models have real structure to find.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

BANKS = ["Banyan Bank", "Neem Bank", "Gulmohar Bank", "Deodar Bank", "Tamarind Bank",
         "Peepal Bank", "Kadamba Bank", "Sandal Bank", "Mahua Bank", "Bamboo Bank"]
_BANK_SHARE = np.array([0.21, 0.17, 0.14, 0.12, 0.09, 0.08, 0.07, 0.05, 0.04, 0.03])
_BANK_LOGIT = np.array([-0.55, -0.35, -0.50, 0.55, 0.05, 0.40, -0.10, 0.90, 0.70, 0.15])

APPS = ["Comet Pay", "Marigold Pay", "Monsoon Pay", "Peacock Pay", "Firefly Pay"]
_APP_SHARE = np.array([0.38, 0.30, 0.17, 0.10, 0.05])
_APP_LOGIT = np.array([-0.20, -0.10, 0.15, 0.35, 0.60])

STATES = ["Maharashtra", "Karnataka", "Uttar Pradesh", "Tamil Nadu", "Gujarat", "Telangana",
          "Delhi", "West Bengal", "Rajasthan", "Kerala"]
_STATE_SHARE = np.array([0.18, 0.14, 0.13, 0.11, 0.10, 0.09, 0.08, 0.07, 0.06, 0.04])

CATEGORIES = ["Groceries", "Food and dining", "Fuel", "Shopping", "Travel", "Utilities",
              "Healthcare", "Education", "Entertainment"]
_CATEGORY_SHARE = np.array([0.24, 0.20, 0.10, 0.14, 0.08, 0.10, 0.06, 0.03, 0.05])
_CATEGORY_MEDIAN = np.array([320, 240, 700, 1100, 1400, 850, 620, 4200, 350])

NETWORKS = ["5G", "4G", "Wi-Fi", "3G"]
_NETWORK_SHARE = np.array([0.34, 0.41, 0.20, 0.05])
_NETWORK_LOGIT = np.array([-0.30, 0.10, -0.25, 1.55])

DEVICES = ["Android", "iOS", "Feature phone"]
_DEVICE_SHARE = np.array([0.83, 0.14, 0.03])
_DEVICE_LOGIT = np.array([0.0, -0.25, 0.95])

TYPES = ["P2M", "P2P", "Bill payment", "Collect request"]
_TYPE_SHARE = np.array([0.52, 0.33, 0.09, 0.06])
_TYPE_LOGIT = np.array([-0.25, 0.0, 0.05, 1.75])

TECHNICAL_REASONS = ["Payer bank timeout", "Payee bank unavailable", "App connection lost", "Bank server error"]
BUSINESS_REASONS = ["Insufficient balance", "Incorrect UPI PIN", "Daily limit exceeded",
                    "Collect request expired", "Blocked by risk check"]

# After a failure people often try again at once. Some causes clear up quickly, others do not.
_RETRY_FAILS_AGAIN = {"Payer bank timeout": 0.42, "Payee bank unavailable": 0.48, "App connection lost": 0.30,
                      "Bank server error": 0.38, "Insufficient balance": 0.66, "Incorrect UPI PIN": 0.24,
                      "Daily limit exceeded": 0.88, "Collect request expired": 0.35, "Blocked by risk check": 0.80}

# Relative payment volume for each hour of the day.
HOUR_WEIGHT = np.array([0.35, 0.18, 0.10, 0.08, 0.10, 0.25, 0.70, 1.40, 2.30, 3.20, 3.90, 4.20,
                        4.30, 4.00, 3.50, 3.40, 3.70, 4.40, 5.20, 5.60, 5.00, 3.80, 2.20, 0.95])


@dataclass(frozen=True)
class Outage:
    bank: str
    side: str  # which side of the payment the bank was on when it had trouble
    start: pd.Timestamp
    hours: float
    failure_rate: float


def generate_upi(rows: int = 30_000, days: int = 45, end: str = "2026-11-29", seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    first_day = pd.Timestamp(end).normalize() - pd.Timedelta(days=days - 1)

    planted = max(4, rows // 2600)
    # Retries are added later, so start with slightly fewer payments than requested.
    timestamps = _draw_timestamps(rng, int(rows / 1.045), first_day, days)
    payers = _build_payers(rng, max(60, rows // 14))
    merchants = _build_merchants(rng, max(30, rows // 90))
    frame = _draw_payments(rng, timestamps, payers, merchants)
    frame = _plant_anomalies(rng, frame, payers, merchants, planted)
    outages = _draw_outages(rng, first_day, days)
    frame = _add_retries(rng, _draw_outcomes(rng, frame, payers, outages))
    frame = frame[frame["timestamp"] < first_day + pd.Timedelta(days=days)]

    frame = frame.sort_values("timestamp", kind="stable").reset_index(drop=True)
    frame.insert(0, "txn_id", [f"SYN-UPI-{number:07d}" for number in range(1, len(frame) + 1)])
    return frame[["txn_id", "timestamp", "amount", "status", "payer_id", "payer_bank", "payee_id", "payee_bank",
                  "psp_app", "txn_type", "merchant_category", "device_type", "network_type", "state",
                  "failure_reason", "response_ms", "anomaly_label"]]


def _draw_timestamps(rng: np.random.Generator, rows: int, first_day: pd.Timestamp, days: int) -> pd.DatetimeIndex:
    calendar = pd.date_range(first_day, periods=days, freq="D")
    weight = 1.0 + 0.0035 * np.arange(days)  # slow growth
    weight = weight * np.where(calendar.dayofweek >= 5, 1.12, 1.0)
    weight = weight * np.where(calendar.day <= 5, 1.18, 1.0)  # salary week
    festival = pd.Timestamp("2026-11-08")  # Diwali
    weight = weight * np.where(np.abs((calendar - festival).days) <= 1, 1.65, 1.0)
    day = rng.choice(days, size=rows, p=weight / weight.sum())
    hour = rng.choice(24, size=rows, p=HOUR_WEIGHT / HOUR_WEIGHT.sum())
    seconds = day * 86_400 + hour * 3_600 + rng.integers(0, 3_600, size=rows)
    return first_day + pd.to_timedelta(np.sort(seconds), unit="s")


def _build_payers(rng: np.random.Generator, count: int) -> pd.DataFrame:
    return pd.DataFrame({
        "payer_id": [f"SYN-USER-{number:05d}" for number in range(1, count + 1)],
        "bank": rng.choice(BANKS, size=count, p=_BANK_SHARE),
        "app": rng.choice(APPS, size=count, p=_APP_SHARE),
        "state": rng.choice(STATES, size=count, p=_STATE_SHARE),
        "device": rng.choice(DEVICES, size=count, p=_DEVICE_SHARE),
        "network": rng.choice(NETWORKS, size=count, p=_NETWORK_SHARE),
        "spend": rng.lognormal(0.0, 0.45, size=count),  # how much this person spends compared with others
        "activity": rng.gamma(1.6, 1.0, size=count) + 0.08,
        "low_balance": rng.normal(0.0, 1.35, size=count),  # tendency to run out of money
    })


def _build_merchants(rng: np.random.Generator, count: int) -> pd.DataFrame:
    popularity = 1.0 / np.arange(1, count + 1) ** 0.75
    return pd.DataFrame({
        "payee_id": [f"SYN-SHOP-{number:04d}" for number in range(1, count + 1)],
        "bank": rng.choice(BANKS, size=count, p=_BANK_SHARE),
        "category": rng.choice(CATEGORIES, size=count, p=_CATEGORY_SHARE),
        "popularity": popularity / popularity.sum(),
    })


def _draw_payments(rng: np.random.Generator, timestamps: pd.DatetimeIndex, payers: pd.DataFrame,
                   merchants: pd.DataFrame) -> pd.DataFrame:
    rows = len(timestamps)
    activity = payers["activity"].to_numpy()
    who = rng.choice(len(payers), size=rows, p=activity / activity.sum())
    shop = rng.choice(len(merchants), size=rows, p=merchants["popularity"].to_numpy())
    friend = rng.choice(len(payers), size=rows)
    friend = np.where(friend == who, (friend + 1) % len(payers), friend)
    kind = rng.choice(TYPES, size=rows, p=_TYPE_SHARE)
    to_person = (kind == "P2P") | ((kind == "Collect request") & (rng.random(rows) < 0.5))

    category = merchants["category"].to_numpy()[shop].astype(object)
    category = np.where(kind == "Bill payment", "Utilities", category)
    median = _CATEGORY_MEDIAN[pd.Index(CATEGORIES).get_indexer(category)].astype(float)
    median = np.where(to_person, 900.0, median)
    amount = median * payers["spend"].to_numpy()[who] * rng.lognormal(0.0, 0.85, size=rows)
    amount = np.clip(amount, 1, 100_000)
    rounded = rng.random(rows) < 0.55  # people like round amounts
    amount = np.where(rounded, np.maximum(1, np.round(amount / 10) * 10), np.round(amount, 2))

    # Most payments use the person's usual network; some happen while travelling or on Wi-Fi.
    network = payers["network"].to_numpy()[who].astype(object)
    network = np.where(rng.random(rows) < 0.22, rng.choice(NETWORKS, size=rows, p=_NETWORK_SHARE), network)
    state = payers["state"].to_numpy()[who].astype(object)
    state = np.where(rng.random(rows) < 0.02, rng.choice(STATES, size=rows, p=_STATE_SHARE), state)

    return pd.DataFrame({
        "timestamp": timestamps,
        "amount": amount,
        "who": who,
        "payer_id": payers["payer_id"].to_numpy()[who],
        "payer_bank": payers["bank"].to_numpy()[who],
        "payee_id": np.where(to_person, payers["payer_id"].to_numpy()[friend], merchants["payee_id"].to_numpy()[shop]),
        "payee_bank": np.where(to_person, payers["bank"].to_numpy()[friend], merchants["bank"].to_numpy()[shop]),
        "psp_app": payers["app"].to_numpy()[who],
        "txn_type": kind,
        "merchant_category": np.where(to_person, None, category),
        "device_type": payers["device"].to_numpy()[who],
        "network_type": network,
        "state": state,
        "anomaly_label": 0,
    })


def _plant_anomalies(rng: np.random.Generator, frame: pd.DataFrame, payers: pd.DataFrame,
                     merchants: pd.DataFrame, episodes: int) -> pd.DataFrame:
    """Add a few unusual episodes with a label, so detection quality can be measured."""
    extra = []
    for number in range(episodes):
        base = frame.iloc[int(rng.integers(0, len(frame)))].copy()
        payer = payers.iloc[int(base["who"])]
        base["anomaly_label"] = 1
        kind = number % 3
        if kind == 0:  # many quick small payments to one payee
            shop = merchants.iloc[int(rng.integers(0, len(merchants)))]
            moment = base["timestamp"]
            for _ in range(int(rng.integers(9, 17))):
                moment = moment + pd.Timedelta(seconds=int(rng.integers(8, 70)))
                extra.append({**base, "timestamp": moment, "amount": float(rng.integers(1, 60)), "txn_type": "P2M",
                              "payee_id": shop["payee_id"], "payee_bank": shop["bank"],
                              "merchant_category": shop["category"]})
        elif kind == 1:  # one very large night payment
            night = base["timestamp"].normalize() + pd.Timedelta(minutes=int(rng.integers(65, 270)))
            other = payers.iloc[int(rng.integers(0, len(payers)))]
            extra.append({**base, "timestamp": night, "amount": float(rng.integers(60, 100) * 1000), "txn_type": "P2P",
                          "payee_id": other["payer_id"], "payee_bank": other["bank"], "merchant_category": None})
        else:  # a run of larger payments from an unusual place
            away = rng.choice([state for state in STATES if state != payer["state"]])
            moment = base["timestamp"]
            for _ in range(int(rng.integers(3, 6))):
                moment = moment + pd.Timedelta(minutes=int(rng.integers(2, 14)))
                other = payers.iloc[int(rng.integers(0, len(payers)))]
                extra.append({**base, "timestamp": moment, "amount": float(rng.integers(12, 48) * 1000),
                              "txn_type": "P2P", "state": away, "network_type": "Wi-Fi",
                              "payee_id": other["payer_id"], "payee_bank": other["bank"], "merchant_category": None})
    return pd.concat([frame, pd.DataFrame(extra)], ignore_index=True)


def _draw_outages(rng: np.random.Generator, first_day: pd.Timestamp, days: int) -> list[Outage]:
    plan = [("Deodar Bank", "payer", 0.18, 19, 3.0, 0.62), ("Neem Bank", "payer", 0.36, 11, 2.5, 0.55),
            ("Sandal Bank", "payee", 0.47, 18, 4.0, 0.70), ("Banyan Bank", "payer", 0.62, 20, 2.0, 0.48),
            ("Gulmohar Bank", "payee", 0.76, 12, 3.0, 0.58), ("Peepal Bank", "payer", 0.90, 17, 3.5, 0.66)]
    return [
        Outage(bank, side, first_day + pd.Timedelta(days=int(share * days), hours=hour, minutes=int(rng.integers(0, 30))),
               hours, rate)
        for bank, side, share, hour, hours, rate in plan
    ]


def _draw_outcomes(rng: np.random.Generator, frame: pd.DataFrame, payers: pd.DataFrame,
                   outages: list[Outage]) -> pd.DataFrame:
    rows = len(frame)
    stamp = pd.DatetimeIndex(frame["timestamp"])
    hour, day = stamp.hour.to_numpy(), stamp.day.to_numpy()
    payer_bank = pd.Index(BANKS).get_indexer(frame["payer_bank"])
    payee_bank = pd.Index(BANKS).get_indexer(frame["payee_bank"])
    app = pd.Index(APPS).get_indexer(frame["psp_app"])
    kind = frame["txn_type"].to_numpy()
    amount = frame["amount"].to_numpy(dtype=float)
    load = HOUR_WEIGHT[hour] / HOUR_WEIGHT.max()

    technical = (
        -4.75 + _BANK_LOGIT[payer_bank] + 0.55 * _BANK_LOGIT[payee_bank] + _APP_LOGIT[app]
        + _NETWORK_LOGIT[pd.Index(NETWORKS).get_indexer(frame["network_type"])]
        + 1.35 * load ** 2
        + np.where((hour == 23) | (hour == 0), 1.70, 0.0)  # nightly maintenance window
        # One app has a weak link to one bank, visible only when both are looked at together.
        + np.where((frame["psp_app"] == "Monsoon Pay") & (frame["payer_bank"] == "Tamarind Bank"), 2.10, 0.0)
    )
    business = (
        -4.85 + 0.95 * payers["low_balance"].to_numpy()[frame["who"].to_numpy()]
        + _TYPE_LOGIT[pd.Index(TYPES).get_indexer(kind)]
        + _DEVICE_LOGIT[pd.Index(DEVICES).get_indexer(frame["device_type"])]
        + 0.75 * np.log1p(amount / 1500.0)
        + np.where(day >= 26, 0.60, 0.0)  # money runs short before payday
        + np.where(amount > 50_000, 1.1, 0.0)
    )
    p_technical = 1 / (1 + np.exp(-technical))
    p_business = 1 / (1 + np.exp(-business))
    outage_side = np.full(rows, "", dtype=object)
    for outage in outages:
        end = outage.start + pd.Timedelta(hours=outage.hours)
        hit = ((stamp >= outage.start) & (stamp < end)) & (frame[f"{outage.side}_bank"] == outage.bank).to_numpy()
        p_technical = np.where(hit, outage.failure_rate, p_technical)
        outage_side[hit] = outage.side

    fails_technical = rng.random(rows) < p_technical
    fails_business = ~fails_technical & (rng.random(rows) < p_business)
    failed = fails_technical | fails_business

    reason = np.full(rows, None, dtype=object)
    for index in np.flatnonzero(fails_technical):
        payee_trouble = _BANK_LOGIT[payee_bank[index]] > 0.3
        weights = [0.46, 0.22 + 0.18 * payee_trouble, 0.14, 0.18]
        if frame["network_type"].iat[index] == "3G":
            weights[2] += 0.55
        if outage_side[index]:
            weights = [0.78, 0.04, 0.03, 0.15] if outage_side[index] == "payer" else [0.04, 0.78, 0.03, 0.15]
        reason[index] = str(rng.choice(TECHNICAL_REASONS, p=np.array(weights) / sum(weights)))
    for index in np.flatnonzero(fails_business):
        weights = [0.46 + 0.30 * (day[index] >= 26), 0.30, 0.05 + 0.60 * (amount[index] > 50_000),
                   0.90 if kind[index] == "Collect request" else 0.0, 0.05]
        reason[index] = str(rng.choice(BUSINESS_REASONS, p=np.array(weights) / sum(weights)))

    response = rng.lognormal(6.85, 0.38, size=rows) * (1 + 0.45 * load) * np.exp(0.35 * _BANK_LOGIT[payer_bank])
    timed_out = np.isin(reason, ["Payer bank timeout", "Payee bank unavailable"])
    response = np.where(timed_out, rng.uniform(15_000, 30_000, size=rows), response)
    response = np.where((outage_side != "") & ~timed_out, response * 2.6, response)

    frame = frame.drop(columns="who")
    frame["status"] = np.where(failed, "FAILED", "SUCCESS")
    frame["failure_reason"] = reason
    frame["response_ms"] = np.round(response)
    return frame


def _add_retries(rng: np.random.Generator, frame: pd.DataFrame) -> pd.DataFrame:
    """Follow some failures with another attempt at the same payment, up to three times."""
    attempts = [frame]
    latest = frame[(frame["status"] == "FAILED") & (frame["anomaly_label"] == 0)]
    for chance in (0.52, 0.40, 0.25):
        again = latest[rng.random(len(latest)) < chance].copy()
        if again.empty:
            break
        again["timestamp"] += pd.to_timedelta(rng.integers(15, 260, size=len(again)), unit="s")
        fails = rng.random(len(again)) < again["failure_reason"].map(_RETRY_FAILS_AGAIN).to_numpy()
        again["status"] = np.where(fails, "FAILED", "SUCCESS")
        again["failure_reason"] = again["failure_reason"].where(fails, None)
        again["response_ms"] = np.where(fails, again["response_ms"], np.round(rng.lognormal(7.0, 0.35, len(again))))
        attempts.append(again)
        latest = again[fails]
    return pd.concat(attempts, ignore_index=True)
