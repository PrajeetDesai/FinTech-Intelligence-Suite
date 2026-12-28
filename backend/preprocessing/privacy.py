"""Guards against real customer data: finds personal identifiers and replaces them with tokens."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from functools import lru_cache

import pandas as pd

from backend.config import get_settings
from backend.preprocessing.cleaning import as_text

_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5), (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7), (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3), (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4), (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7), (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def _is_aadhaar(value: str) -> bool:
    digits = value.replace(" ", "").replace("-", "")
    if len(digits) != 12 or not digits.isdigit() or digits[0] in "01":
        return False
    check = 0
    for position, digit in enumerate(reversed(digits)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[position % 8][int(digit)]]
    return check == 0


def _is_card_number(value: str) -> bool:
    digits = value.replace(" ", "").replace("-", "")
    if not digits.isdigit() or not 13 <= len(digits) <= 19 or digits[0] not in "3456":
        return False
    total = 0
    for position, digit in enumerate(reversed(digits)):
        number = int(digit) * (2 if position % 2 else 1)
        total += number - 9 if number > 9 else number
    return total % 10 == 0


_PATTERNS: tuple[tuple[str, str], ...] = (
    ("email address", r"[\w.+-]+@[\w-]+\.[a-zA-Z]{2,}"),
    ("UPI ID", r"[\w.\-]{2,}@[a-zA-Z][a-zA-Z0-9]{1,}"),
    ("PAN number", r"[A-Z]{5}\d{4}[A-Z]"),
    ("mobile number", r"(?:\+?91[- ]?)?[6-9]\d{9}"),
)


def scan(frame: pd.DataFrame, sample_size: int = 400) -> list[dict]:
    """Report columns where most values look like a personal identifier.

    A column is flagged only when at least 60% of its values match. Checksums can match a random
    number by chance, so a lower bar would flag ordinary reference numbers.
    """
    findings = []
    for column in frame.columns:
        values = frame[column].dropna()
        values = as_text(values.sample(min(4 * sample_size, len(values)), random_state=7)).dropna().head(sample_size)
        if values.empty:
            continue
        for label, pattern in _PATTERNS:
            share = values.str.fullmatch(pattern).mean()
            if share >= 0.6:
                findings.append({"column": str(column), "type": label, "share": round(float(share), 2)})
                break
        else:
            for label, test in (("Aadhaar number", _is_aadhaar), ("card number", _is_card_number)):
                share = values.map(test).mean()
                if share >= 0.6:
                    findings.append({"column": str(column), "type": label, "share": round(float(share), 2)})
                    break
    return findings


@lru_cache(maxsize=1)
def _mask_key() -> bytes:
    """One random key per installation, so the same value gets the same token in every file."""
    path = get_settings().storage_dir / ".mask_key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32), encoding="ascii")
    return bytes.fromhex(path.read_text(encoding="ascii").strip())


def mask(series: pd.Series) -> pd.Series:
    """Replace each value with a token. Equal values keep equal tokens, so analysis still works."""
    key = _mask_key()
    text = as_text(series)
    tokens = {
        value: "MASK-" + hmac.new(key, value.lower().encode(), hashlib.sha256).hexdigest()[:12].upper()
        for value in text.dropna().unique()
    }
    return text.map(tokens)
