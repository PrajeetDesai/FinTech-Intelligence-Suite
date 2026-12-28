"""Suggest which uploaded column feeds which field, from its header and its content."""
from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher
from functools import lru_cache

import pandas as pd

from backend.errors import AppError
from backend.preprocessing import cleaning
from backend.preprocessing.schemas import Field, Schema

Mapping = dict[str, str | None]
_ACCEPT = 0.62


def header_signature(columns: list[str]) -> str:
    """Identifies a file layout regardless of column order."""
    joined = "|".join(sorted(cleaning.normalise_header(name) for name in columns))
    return hashlib.sha256(joined.encode()).hexdigest()


def suggest_mapping(frame: pd.DataFrame, schema: Schema) -> tuple[Mapping, dict[str, float]]:
    """Return {field: column} and a 0-1 confidence for each suggestion."""
    sample = frame.head(300)
    headers = {column: cleaning.normalise_header(column) for column in frame.columns}
    fits: dict[tuple[str, str], float] = {}

    candidates: list[tuple[bool, float, int, int, str, str]] = []
    for priority, item in enumerate(schema.fields):
        for position, (column, header) in enumerate(headers.items()):
            if any(word in item.never for word in header.split()):
                continue
            name_score = _name_similarity(header, item)
            if name_score < _ACCEPT:
                continue
            fit = fits.setdefault((item.kind, column), _content_fit(sample[column], item))
            known = header in _known_names(item) and fit >= 0.3  # an exact name goes before any loose match
            candidates.append((known, name_score * (0.45 + 0.55 * fit), -priority, -position, item.name, column))

    mapping: Mapping = {name: None for name in schema.names}
    confidence: dict[str, float] = {}
    used: set[str] = set()
    for _, score, _, _, name, column in sorted(candidates, reverse=True):
        if score >= _ACCEPT * 0.8 and mapping[name] is None and column not in used:
            mapping[name] = column
            confidence[name] = round(score, 2)
            used.add(column)
    _keep_fullest_choice(mapping, confidence, schema)
    _put_sender_first(mapping, list(frame.columns), schema)
    return mapping, confidence


def _put_sender_first(mapping: Mapping, columns: list[str], schema: Schema) -> None:
    """'Account' and 'Account.1' do not say which is which. Files list the sender first."""
    for sender, receiver in schema.pairs:
        first, second = mapping[sender], mapping[receiver]
        if not first or not second or columns.index(first) < columns.index(second):
            continue
        bare = [re.sub(r"\W*\d+$", "", cleaning.normalise_header(name)) for name in (first, second)]
        if bare[0] == bare[1]:
            mapping[sender], mapping[receiver] = second, first


def _keep_fullest_choice(mapping: Mapping, confidence: dict[str, float], schema: Schema) -> None:
    """With both debit and credit found, drop a single amount column: the pair also gives the direction."""
    for group in schema.one_of:
        found = max((option for option in group if all(mapping[name] for name in option)), key=len, default=())
        if len(found) > 1:
            for name in {name for option in group for name in option} - set(found):
                mapping[name] = None
                confidence.pop(name, None)


@lru_cache(maxsize=None)
def _known_names(item: Field) -> tuple[str, ...]:
    return tuple(dict.fromkeys(cleaning.normalise_header(name) for name in (item.name, item.label, *item.synonyms)))


def _name_similarity(header: str, item: Field) -> float:
    options = _known_names(item)
    if header in options:
        # Earlier synonyms are the more specific ones, so they win a tie.
        return 1.0 - 0.008 * options.index(header)
    words = set(header.split())
    best = 0.0
    for option in options:
        option_words = set(option.split())
        overlap = len(words & option_words) / len(words | option_words)
        # "bank utr" contains the known name "utr" and only adds a detail to it.
        contained = 0.88 - 0.07 * len(words - option_words) if option_words <= words else 0.0
        best = max(best, 0.92 * overlap, contained, 0.9 * SequenceMatcher(None, header, option).ratio())
    return best


def _content_fit(values: pd.Series, item: Field) -> float:
    """Share of sample values that make sense for the field."""
    text = cleaning.as_text(values)
    filled = text.notna()
    if not filled.any():
        return 0.2
    present = values[filled]
    if item.kind == "datetime":
        looks_like_date = text[filled].str.contains(r"[-/.: ]", na=False) | present.map(lambda v: hasattr(v, "year"))
        parsed, _ = cleaning.parse_datetime(present)
        return float((parsed.notna() & looks_like_date).mean())
    if item.kind == "time":
        return float(text[filled].str.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?(\s*[ap]m)?", case=False).mean())
    if item.kind in {"amount", "number"}:
        return float(cleaning.parse_amount(present).notna().mean())
    if item.kind == "status":
        return float(cleaning.parse_status(present).notna().mean())
    if item.kind == "flag":
        return float(cleaning.parse_flag(present).notna().mean())
    if item.kind == "direction":
        return float(cleaning.parse_direction(present).notna().mean())
    if item.kind == "id":
        return float(0.4 + 0.6 * text[filled].nunique() / filled.sum())
    if item.kind == "account":  # a handful of values, such as age groups, are not accounts
        return float(min(1.0, 0.3 + 2.5 * text[filled].nunique() / filled.sum()))
    if item.kind == "category":
        return 1.0 if text[filled].nunique() <= max(60, 0.5 * filled.sum()) else 0.4
    return 1.0


def check_mapping(mapping: Mapping, columns: list[str], schema: Schema) -> Mapping:
    """Reject a mapping that cannot work, with a message that says what to change."""
    unknown_fields = sorted(set(mapping) - set(schema.names))
    if unknown_fields:
        raise AppError(f"Unknown field(s) in the mapping: {', '.join(unknown_fields)}.")
    clean = {name: (mapping.get(name) or None) for name in schema.names}

    missing_columns = sorted({column for column in clean.values() if column and column not in columns})
    if missing_columns:
        raise AppError(f"The file has no column named {', '.join(repr(name) for name in missing_columns)}.")

    chosen = [column for column in clean.values() if column]
    repeated = sorted({column for column in chosen if chosen.count(column) > 1})
    if repeated:
        raise AppError(f"Column {repeated[0]!r} is mapped to more than one field. Use it once.")

    missing = [item.label for item in schema.fields if item.required and not clean[item.name]]
    if missing:
        raise AppError(f"Choose a column for: {', '.join(missing)}.")
    for group in schema.one_of:
        if not any(all(clean[name] for name in option) for option in group):
            choices = " or ".join(" + ".join(schema.field(name).label for name in option) for option in group)
            raise AppError(f"Map at least one of these: {choices}.")
    return clean
