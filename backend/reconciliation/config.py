"""Matching rules a user can change for each run."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any

from backend.errors import AppError

STATUSES: dict[str, dict[str, str]] = {
    "matched_exact": {"label": "Exact match", "group": "matched"},
    "matched_tolerance": {"label": "Matched within tolerance", "group": "matched"},
    "matched_fuzzy": {"label": "Fuzzy match", "group": "matched"},
    "amount_mismatch": {"label": "Amount differs", "group": "mismatch"},
    "date_mismatch": {"label": "Date differs", "group": "mismatch"},
    "review": {"label": "Possible match", "group": "review"},
    "missing_right": {"label": "Only in first file", "group": "missing"},
    "missing_left": {"label": "Only in second file", "group": "missing"},
    "duplicate_left": {"label": "Duplicate in first file", "group": "duplicate"},
    "duplicate_right": {"label": "Duplicate in second file", "group": "duplicate"},
}

# What "accepted" and "rejected" mean for each kind of result.
DECISIONS: dict[str, dict[str, str]] = {
    "matched": {"accepted": "Confirmed", "rejected": "Wrong match"},
    "mismatch": {"accepted": "Explained", "rejected": "Needs correction"},
    "review": {"accepted": "Same payment", "rejected": "Not the same"},
    "missing": {"accepted": "Explained", "rejected": "Needs action"},
    "duplicate": {"accepted": "Confirmed duplicate", "rejected": "Not a duplicate"},
}

_CHOICES = {"scorer": ("rules", "model"), "direction": ("all", "in", "out")}


@dataclass(frozen=True)
class ReconConfig:
    amount_tolerance: float = 1.0  # rupees
    amount_tolerance_pct: float = 0.0  # percent of the larger amount
    date_tolerance_days: int = 3
    search_days: int = 12  # how far apart two dates may be when the references do not match
    accept_score: float = 0.80
    review_score: float = 0.55
    weight_reference: float = 0.35
    weight_text: float = 0.30
    weight_amount: float = 0.25
    weight_date: float = 0.10
    ignore_sign: bool = False
    direction: str = "all"  # "all", "in" (money in only) or "out" (money out only)
    scorer: str = "rules"  # "rules" or "model"

    LIMITS = {
        "amount_tolerance": (0, 1e7), "amount_tolerance_pct": (0, 20), "date_tolerance_days": (0, 60),
        "search_days": (0, 90), "accept_score": (0.5, 1.0), "review_score": (0.2, 0.99),
        "weight_reference": (0, 1), "weight_text": (0, 1), "weight_amount": (0, 1), "weight_date": (0, 1),
    }

    @classmethod
    def from_dict(cls, values: dict[str, Any] | None) -> ReconConfig:
        known = {item.name: item for item in fields(cls)}
        chosen: dict[str, Any] = {}
        for name, value in (values or {}).items():
            if name not in known:
                raise AppError(f"Unknown matching rule {name!r}.")
            if name == "ignore_sign":
                chosen[name] = bool(value)
            elif name in _CHOICES:
                if value not in _CHOICES[name]:
                    raise AppError(f"{name.capitalize()} must be one of: {', '.join(_CHOICES[name])}.")
                chosen[name] = value
            else:
                low, high = cls.LIMITS[name]
                if value is None or not low <= float(value) <= high:
                    raise AppError(f"{name.replace('_', ' ').capitalize()} must be between {low:g} and {high:g}.")
                chosen[name] = int(value) if name.endswith("days") else float(value)
        config = cls(**chosen)
        if config.review_score > config.accept_score:
            raise AppError("The review score cannot be higher than the auto-accept score.")
        if config.weight_reference + config.weight_text + config.weight_amount + config.weight_date <= 0:
            raise AppError("Give at least one part of the score a weight above zero.")
        return config

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
