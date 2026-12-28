"""Filters, bands and failure categories shared by every UPI analysis."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from backend.formatting import rupees

DIMENSIONS: dict[str, str] = {
    "payer_bank": "Payer bank",
    "payee_bank": "Payee bank",
    "psp_app": "UPI app",
    "txn_type": "Payment type",
    "merchant_category": "Merchant category",
    "network_type": "Network",
    "device_type": "Device",
    "state": "State",
    "amount_band": "Amount",
    "hour_band": "Time of day",
}
_AMOUNT_EDGES = [0, 100, 500, 1_000, 2_000, 5_000, 10_000, 25_000, 50_000, np.inf]
AMOUNT_BANDS = ["Under ₹100", "₹100 to 500", "₹500 to 1K", "₹1K to 2K", "₹2K to 5K", "₹5K to 10K",
                "₹10K to 25K", "₹25K to 50K", "Over ₹50K"]
HOUR_BANDS = ["Late night (23 to 1)", "Early morning (1 to 7)", "Morning (7 to 11)", "Midday (11 to 15)",
              "Afternoon (15 to 18)", "Evening (18 to 23)"]

_TECHNICAL = r"timeout|time out|timed out|unavailable|server|connection|network|down|technical|system|switch|offline"
_BUSINESS = r"balance|insufficient|pin|limit|expired|declin|risk|invalid|block|frozen|incorrect|collect|authenti"


@dataclass(frozen=True)
class UpiFilter:
    start: date | None = None
    end: date | None = None
    payer_banks: tuple[str, ...] = ()
    apps: tuple[str, ...] = ()
    types: tuple[str, ...] = ()
    states: tuple[str, ...] = ()
    status: str | None = None
    min_amount: float | None = None
    max_amount: float | None = None

    def apply(self, frame: pd.DataFrame) -> pd.DataFrame:
        keep = np.ones(len(frame), dtype=bool)
        if self.start:
            keep &= (frame["timestamp"] >= pd.Timestamp(self.start)).to_numpy()
        if self.end:
            keep &= (frame["timestamp"] < pd.Timestamp(self.end) + pd.Timedelta(days=1)).to_numpy()
        for column, chosen in (("payer_bank", self.payer_banks), ("psp_app", self.apps),
                               ("txn_type", self.types), ("state", self.states)):
            if chosen:
                keep &= frame[column].isin(chosen).to_numpy()
        if self.status:
            keep &= (frame["status"] == self.status.upper()).to_numpy()
        if self.min_amount is not None:
            keep &= (frame["amount"] >= self.min_amount).to_numpy()
        if self.max_amount is not None:
            keep &= (frame["amount"] <= self.max_amount).to_numpy()
        return frame[keep]

    def describe(self) -> dict[str, str]:
        parts: dict[str, str] = {}
        if self.start or self.end:
            parts["Dates"] = f"{self.start or 'start'} to {self.end or 'end'}"
        for label, chosen in (("Payer bank", self.payer_banks), ("UPI app", self.apps),
                              ("Payment type", self.types), ("State", self.states)):
            if chosen:
                parts[label] = ", ".join(chosen)
        if self.status:
            parts["Status"] = self.status.title()
        if self.min_amount is not None or self.max_amount is not None:
            low = rupees(self.min_amount) if self.min_amount is not None else "any"
            high = rupees(self.max_amount) if self.max_amount is not None else "any"
            parts["Amount"] = f"{low} to {high}"
        return parts


def failed(frame: pd.DataFrame) -> np.ndarray:
    return (frame["status"] == "FAILED").to_numpy()


def failure_class(reasons: pd.Series) -> pd.Series:
    """Technical problems belong to a bank or network; business declines belong to the payment itself."""
    kinds = {
        reason: "Technical" if re.search(_TECHNICAL, str(reason).lower())
        else "Business" if re.search(_BUSINESS, str(reason).lower())
        else "Unclassified"
        for reason in reasons.dropna().unique()
    }
    return reasons.astype(object).map(kinds)


def has_values(frame: pd.DataFrame, column: str) -> bool:
    return column in frame and bool(frame[column].notna().any())


def with_bands(frame: pd.DataFrame) -> pd.DataFrame:
    """Add the amount band and the time-of-day band as ordered categories."""
    hour = frame["timestamp"].dt.hour
    codes = np.select([(hour >= 23) | (hour < 1), hour < 7, hour < 11, hour < 15, hour < 18],
                      [0, 1, 2, 3, 4], default=5)
    return frame.assign(
        amount_band=pd.cut(frame["amount"], _AMOUNT_EDGES, labels=AMOUNT_BANDS, right=False),
        hour_band=pd.Categorical.from_codes(codes, HOUR_BANDS, ordered=True),
    )


def usable_dimensions(frame: pd.DataFrame) -> list[str]:
    return [name for name in DIMENSIONS if has_values(frame, name) and frame[name].nunique() > 1]


def rate(part: float, whole: float) -> float | None:
    return float(part) / float(whole) if whole else None
