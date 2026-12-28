"""Parsers that turn messy text into typed values. A value that cannot be parsed becomes missing."""
from __future__ import annotations

import re
from collections.abc import Callable

import numpy as np
import pandas as pd

_BLANKS = {"", "-", "--", "na", "n/a", "nan", "nat", "null", "none", "nil", "#n/a"}

_STATUS_WORDS = {
    "SUCCESS": {"success", "successful", "succeeded", "completed", "complete", "paid", "captured",
                "settled", "approved", "ok", "s", "y", "yes", "true", "1", "00", "0000"},
    "FAILED": {"failed", "failure", "fail", "declined", "decline", "rejected", "error", "timeout",
               "timed out", "expired", "f", "n", "no", "false", "0", "u30", "u16", "u69", "zm", "z9"},
}
_FLAG_TRUE = {"1", "1.0", "true", "yes", "y", "t", "suspicious", "fraud"}
_FLAG_FALSE = {"0", "0.0", "false", "no", "n", "f", "normal", "legit"}
_MONEY_OUT = {"dr", "dr.", "d", "debit", "debited", "withdrawal", "out", "paid out", "money out"}
_MONEY_IN = {"cr", "cr.", "c", "credit", "credited", "deposit", "in", "paid in", "money in"}

_WHOLE_FLOAT = re.compile(r"^(\d{4,})\.0$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")
# What may stand around the digits of an amount. Text with anything else in it is not an amount.
_AROUND_AMOUNT = re.compile(r"(?<![a-z])rs\.?(?![a-z])|[₹$€£¥]|/[-=]$|[\s'’]|(?<![a-z])(?:dr|cr|debit|credit)(?![a-z])\.?"
                            r"|(?<![a-z])(?:inr|usd|eur|gbp|aed|sgd|aud|cad|chf|jpy)(?![a-z])")
_LONG_FORMS = {"txn": "transaction", "trx": "transaction", "tran": "transaction", "trans": "transaction", "dt": "date",
               "amt": "amount", "ref": "reference", "no": "number", "num": "number", "acct": "account", "acc": "account",
               "dr": "debit", "cr": "credit", "chq": "cheque", "vch": "voucher", "desc": "description", "bene": "beneficiary",
               "ccy": "currency"}


def printable(text: str) -> str:
    """Drop characters that no screen shows and that break Excel and PDF files. Line breaks and tabs stay."""
    return _CONTROL.sub("", text)


def as_text(series: pd.Series) -> pd.Series:
    """Trimmed text with every kind of blank turned into missing."""
    return _by_distinct(series, _clean_text)


def _clean_text(value: object) -> str | None:
    text = printable(str(value)).strip()
    if text.lower() in _BLANKS:
        return None
    # Excel stores whole numbers as floats, which would turn reference 1234 into "1234.0".
    whole = _WHOLE_FLOAT.match(text)
    return whole.group(1) if whole else text


def _by_distinct(series: pd.Series, convert: Callable[[object], object]) -> pd.Series:
    """Apply ``convert`` once per distinct value; columns repeat themselves a lot, so this is fast."""
    codes, distinct = pd.factorize(series.to_numpy(dtype=object))
    converted = np.empty(len(distinct) + 1, dtype=object)  # the last slot serves missing values
    for index, value in enumerate(distinct):
        converted[index] = convert(value)
    return pd.Series(converted[codes], index=series.index, dtype=object)


def parse_amount(series: pd.Series) -> pd.Series:
    """Read amounts such as '₹1,23,456.78', '(500.00)', '1,200.50 Dr', '1.234,56' and 'Rs. 99'."""
    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float)
    text = as_text(series)
    values = pd.to_numeric(text, errors="coerce").astype(float)
    left = values.isna() & text.notna()
    return values.mask(left, _parse_written_amount(text[left])) if left.any() else values


def _parse_written_amount(text: pd.Series) -> pd.Series:
    text = text.str.lower()
    negative = (
        text.str.match(r"^\(.*\)$", na=False)
        | text.str.contains(r"\d\s*(?:dr|debit)\.?$|^(?:dr|debit)\b", na=False)
        | text.str.contains(r"^[^\d]*-|\d\s*-$", na=False)
    )
    digits = text.str.replace(_AROUND_AMOUNT, "", regex=True).str.replace(r"^[-+(]+|[-+)]+$", "", regex=True)
    # A comma followed by one or two final digits can only be a decimal comma.
    decimal_comma = digits.str.fullmatch(r"[\d.]+,\d{1,2}", na=False)
    digits = digits.mask(decimal_comma, digits.str.replace(".", "", regex=False).str.replace(",", ".", regex=False))
    digits = digits.str.replace(",", "", regex=False)
    # Still not a plain number: a date such as 01/04/26 or a reference such as INV-204.
    digits = digits.where(digits.str.fullmatch(r"\d+\.?\d*|\.\d+", na=False))
    values = pd.to_numeric(digits, errors="coerce")
    return values.where(~negative, -values)


def parse_direction(series: pd.Series) -> pd.Series:
    """Read a Dr / Cr marker: -1 for money out, 1 for money in, missing for anything else."""
    def convert(value: object) -> float | None:
        text = str(value).lower()
        return -1.0 if text in _MONEY_OUT else 1.0 if text in _MONEY_IN else None

    return _by_distinct(as_text(series), convert).astype(float)


def detect_date_order(text: pd.Series) -> str:
    """Return 'ISO', 'DMY' or 'MDY'. When every date is ambiguous, day-first is assumed (Indian format)."""
    sample = text.dropna().str.slice(0, 10).drop_duplicates()  # every date of a long file, each one once
    if sample.empty or sample.str.match(r"^\d{4}[-/.]").mean() > 0.5:
        return "ISO"
    parts = sample.str.extract(r"^(\d{1,2})[-/. ](\d{1,2})[-/. ]\d{2,4}").dropna().astype(int)
    if parts.empty:
        return "DMY"
    first, second = (parts[0] > 12).sum(), (parts[1] > 12).sum()
    return "MDY" if second > first else "DMY"


_DATE_FORMATS = {
    "DMY": ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y",
            "%d %B %Y"),
    "MDY": ("%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y", "%m-%d-%y", "%b %d, %Y", "%B %d, %Y"),
    "ISO": ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"),
}
_TIME_ONLY = re.compile(r"\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:\s*[ap]\.?m\.?)?", re.IGNORECASE)
_TIME_FORMATS = ("", " %H:%M:%S", " %H:%M", "T%H:%M:%S", " %I:%M:%S %p", " %I:%M %p", " %H:%M:%S.%f", "T%H:%M:%S.%f")


def parse_datetime(series: pd.Series, order: str = "auto") -> tuple[pd.Series, str]:
    """Return naive timestamps and the date order that was used.

    A time-zone suffix is dropped rather than converted, so 09:00+05:30 stays 09:00.
    """
    if pd.api.types.is_datetime64_any_dtype(series):
        return _strip_timezone(series), "ISO"
    if series.map(lambda value: hasattr(value, "year")).mean() > 0.5:  # Excel date cells
        return _strip_timezone(pd.to_datetime(series, errors="coerce")), "Excel dates"

    text = as_text(series).str.replace(r"(?<=:\d\d)(?:\.\d+)?\s*(?:Z|[+-]\d{2}:?\d{2})$", "", regex=True)
    # pandas reads a bare "07:01" as that time today, which would silently date every row wrongly.
    text = text.mask(text.str.fullmatch(_TIME_ONLY, na=False))
    used = detect_date_order(text) if order == "auto" else order.upper()
    parsed = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    sample = text.dropna().head(40)
    for pattern in (day + clock for day in _DATE_FORMATS.get(used, ()) for clock in _TIME_FORMATS):
        # One known format for the whole column is far faster than guessing row by row.
        if not sample.empty and pd.to_datetime(sample, format=pattern, errors="coerce").notna().mean() > 0.6:
            parsed = pd.to_datetime(text, format=pattern, errors="coerce").astype("datetime64[ns]")
            break

    left = parsed.isna() & text.notna()
    if left.any():
        guess = pd.to_datetime(text[left], errors="coerce", dayfirst=used == "DMY", format="mixed")
        parsed = parsed.fillna(_strip_timezone(guess).reindex(parsed.index))
        serial = pd.to_numeric(text.where(parsed.isna()), errors="coerce")
        is_serial = serial.between(20_000, 80_000)  # Excel serial day numbers, years 1954 to 2119
        if is_serial.any():
            parsed = parsed.mask(is_serial, pd.Timestamp("1899-12-30") + pd.to_timedelta(serial, unit="D"))
    sensible = parsed.between(pd.Timestamp("1990-01-01"), pd.Timestamp("2100-01-01"))
    return parsed.where(sensible), used


def parse_time_of_day(series: pd.Series) -> pd.Series:
    """Read a separate time column as an offset from midnight."""
    text = series.map(lambda value: value.strftime("%H:%M:%S") if hasattr(value, "strftime") else value)
    moment = pd.to_datetime("2000-01-01 " + as_text(text), errors="coerce", format="mixed")
    return moment - moment.dt.normalize()


def _strip_timezone(series: pd.Series) -> pd.Series:
    if getattr(series.dtype, "tz", None) is not None:
        series = series.dt.tz_localize(None)
    return series.astype("datetime64[ns]")


def parse_status(series: pd.Series) -> pd.Series:
    """Map many spellings to SUCCESS or FAILED. Pending and unknown values stay missing."""
    return _by_distinct(as_text(series), _status_of)


def _status_of(value: object) -> str | None:
    text = str(value).lower()
    for status, words in _STATUS_WORDS.items():
        if text in words:
            return status
    if re.search(r"fail|declin|reject|timeout|expired|unsuccess", text):
        return "FAILED"
    return "SUCCESS" if re.search(r"(?<![a-z])(?:success|complet)", text) else None


def parse_flag(series: pd.Series) -> pd.Series:
    def convert(value: object) -> float | None:
        text = str(value).lower()
        return 1.0 if text in _FLAG_TRUE else 0.0 if text in _FLAG_FALSE else None

    return _by_distinct(as_text(series), convert).astype(float)


def clean_category(series: pd.Series) -> pd.Series:
    """Merge spellings that differ only by case or spacing, keeping the most common spelling."""
    text = _by_distinct(as_text(series), lambda value: re.sub(r"\s+", " ", str(value)))
    preferred: dict[str, str] = {}
    for value in text.value_counts().index:  # most common first
        preferred.setdefault(value.casefold(), value)
    return _by_distinct(text, lambda value: preferred[str(value).casefold()])


def normalise_reference(series: pd.Series) -> pd.Series:
    """Upper-case letters and digits only, without leading zeros: 'utr-00123/a' becomes 'UTR00123A'."""
    text = as_text(series).fillna("").str.upper().str.replace(r"[^A-Z0-9]", "", regex=True)
    return text.str.replace(r"^0+(?=.)", "", regex=True)


def normalise_words(series: pd.Series) -> pd.Series:
    text = as_text(series).fillna("").str.lower().str.replace(r"[^a-z0-9]+", " ", regex=True)
    return text.str.strip()


def normalise_header(name: str) -> str:
    """Lower-case words with abbreviations written out: 'Value Dt' and 'valueDate' become 'value date'."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(name)).lower().replace("a/c", "account")
    return " ".join(_LONG_FORMS.get(word, word) for word in re.sub(r"[^a-z0-9]+", " ", spaced).split())
