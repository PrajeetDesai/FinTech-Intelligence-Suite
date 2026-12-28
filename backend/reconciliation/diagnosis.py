"""Suggests why two amounts differ, using checks accountants make by hand."""
from __future__ import annotations

from collections import Counter

from backend.formatting import rupees_from_paise

CAUSES = {
    "sign": "Direction reversed",
    "decimal": "Decimal point moved",
    "transposed": "Two digits swapped",
    "fee": "Fee or tax deducted",
    "rounding": "Rounding",
    "other": "Unexplained",
}


def amount_cause(left: int, right: int) -> tuple[str, str]:
    """Compare two amounts in paise and return a cause code with a short explanation."""
    gap = right - left
    if left == -right:
        return "sign", "The amounts are equal but one is money in and the other is money out."
    big, small = max(abs(left), abs(right)), min(abs(left), abs(right))
    if small and any(abs(big - small * factor) <= factor for factor in (10, 100, 1000)):
        return "decimal", f"One amount is {round(big / small)} times the other, so a decimal point may be in the wrong place."
    if abs(gap) < 100:
        return "rounding", "The difference is less than one rupee."
    a, b = str(abs(left)), str(abs(right))
    # Swapping two digits always changes a number by a multiple of nine.
    if len(a) == len(b) and gap % 9 == 0 and sorted(a) == sorted(b) and sum(x != y for x, y in zip(a, b, strict=True)) == 2:
        return "transposed", "The same digits appear in a different order, which usually means a typing mistake."
    share = (big - small) / big
    if 0.001 <= share <= 0.06:
        return "fee", f"{rupees_from_paise(big - small)} is {share:.2%} of the amount, which is the size of a typical fee."
    return "other", f"The difference of {rupees_from_paise(abs(gap))} does not follow a common pattern."


def recurring_fee(differences: list[tuple[int, int]]) -> dict | None:
    """Find one percentage that explains many differences, which points to a standard charge."""
    shares = Counter()
    for left, right in differences:
        big, small = max(abs(left), abs(right)), min(abs(left), abs(right))
        if big and 0.001 <= (big - small) / big <= 0.06:
            shares[round((big - small) / big * 100, 2)] += 1
    if not shares:
        return None
    percent, count = shares.most_common(1)[0]
    if count < 3 or count < 0.25 * len(differences):
        return None
    return {"percent": percent, "count": count, "of": len(differences)}
