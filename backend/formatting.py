"""Number and time formatting shared by explanations and reports."""
from __future__ import annotations

from datetime import datetime, timezone


def local_time(stored: datetime) -> datetime:
    """System times are stored as naive UTC. Files show them in this computer's time zone, as the pages do."""
    return stored.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def rupees(value: float, decimals: int = 0) -> str:
    """Indian digit grouping: 1234567 becomes ₹12,34,567."""
    whole, _, fraction = f"{abs(value):.{decimals}f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    groups: list[str] = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join([*groups, tail]) + (f".{fraction}" if fraction else "")
    return ("-" if value < 0 and float(f"{value:.{decimals}f}") != 0 else "") + "₹" + text


def rupees_from_paise(value: int) -> str:
    return rupees(value / 100, 2)


def rupees_short(value: float) -> str:
    """₹3.87 crore, ₹4.2 lakh or the full figure when it is small."""
    size = abs(value)
    if size >= 1e7:
        return f"{'-' if value < 0 else ''}₹{size / 1e7:,.2f} crore"
    if size >= 1e5:
        return f"{'-' if value < 0 else ''}₹{size / 1e5:,.2f} lakh"
    return rupees(value)
