"""Finds and describes candidate pairs among the records that share no exact reference."""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher

import numpy as np
import pandas as pd

from backend.reconciliation.config import ReconConfig

FEATURES = ["ref_similarity", "ref_missing", "ref_contained", "text_similarity", "shared_numbers",
            "amount_gap", "amount_close", "same_direction", "day_gap"]
FEATURE_LABELS = {
    "ref_similarity": "Similar reference", "ref_missing": "Reference missing",
    "ref_contained": "One reference contains the other", "text_similarity": "Similar description",
    "shared_numbers": "Same number in the description", "amount_gap": "Size of the amount difference",
    "amount_close": "Amount within tolerance", "same_direction": "Same direction of money",
    "day_gap": "Days apart",
}
_FULL_SEARCH_CELLS = 40_000_000
_BLOCK = 512
_RARE = 3


def amount_allowance(left: np.ndarray, right: np.ndarray, config: ReconConfig) -> np.ndarray:
    """Allowed difference in paise for each pair."""
    larger = np.maximum(np.abs(left), np.abs(right))
    return np.maximum(config.amount_tolerance * 100, larger * config.amount_tolerance_pct / 100) + 1e-6


def record_text(frame: pd.DataFrame) -> pd.Series:
    from backend.preprocessing.cleaning import normalise_words

    return (normalise_words(frame["description"]) + " " + normalise_words(frame["counterparty"])).str.strip()


def candidate_pairs(left: pd.DataFrame, right: pd.DataFrame, config: ReconConfig) -> pd.DataFrame:
    """Return plausible pairs with their features. Index values are positions in ``left`` and ``right``."""
    if left.empty or right.empty:
        return pd.DataFrame(columns=["left", "right", *FEATURES])
    left_text, right_text = record_text(left), record_text(right)
    ref_l, ref_r = _vectors(left["ref_norm"], right["ref_norm"], (2, 4))
    txt_l, txt_r = _vectors(left_text, right_text, (3, 4))
    a, b = left["amount_minor"].to_numpy(dtype=float), right["amount_minor"].to_numpy(dtype=float)
    if config.ignore_sign:
        a, b = np.abs(a), np.abs(b)
    day_l = (left["txn_date"].to_numpy(dtype="datetime64[D]")).astype(np.int64)
    day_r = (right["txn_date"].to_numpy(dtype="datetime64[D]")).astype(np.int64)
    currency = pd.factorize(pd.concat([left["currency"].astype(str), right["currency"].astype(str)]))[0]
    cur_l, cur_r = currency[: len(left)], currency[len(left):]
    nums_l, nums_r = left_text.map(_numbers).to_numpy(), right_text.map(_numbers).to_numpy()
    use_text = len(left) * len(right) <= _FULL_SEARCH_CELLS

    found = [_same_number(nums_l, nums_r)]
    for start in range(0, len(left), _BLOCK):
        rows = slice(start, start + _BLOCK)
        near = (np.abs(day_l[rows, None] - day_r[None, :]) <= config.search_days) & (cur_l[rows, None] == cur_r[None, :])
        gap = np.abs(a[rows, None] - b[None, :])
        keep = gap <= amount_allowance(a[rows, None], b[None, :], config)
        if use_text:  # very large files are only compared where the amounts already agree
            relative = gap / np.maximum(np.maximum(np.abs(a[rows, None]), np.abs(b[None, :])), 1)
            keep |= (ref_l[rows] @ ref_r.T).toarray() >= 0.45
            keep |= ((txt_l[rows] @ txt_r.T).toarray() >= 0.45) & (relative <= 0.12)
        i, j = np.nonzero(keep & near)
        found.append(np.column_stack([i + start, j]))
    i, j = np.unique(np.concatenate(found), axis=0).T
    near = (np.abs(day_l[i] - day_r[j]) <= config.search_days) & (cur_l[i] == cur_r[j])
    i, j = i[near], j[near]
    if not len(i):
        return pd.DataFrame(columns=["left", "right", *FEATURES])

    refs_l, refs_r = left["ref_norm"].to_numpy()[i], right["ref_norm"].to_numpy()[j]
    compared = [_compare_references(x, y) for x, y in zip(refs_l, refs_r, strict=True)]
    gap = np.abs(a[i] - b[j])
    pairs = pd.DataFrame({
        "left": i, "right": j,
        "ref_similarity": np.maximum(_pair_cosine(ref_l, ref_r, i, j), [score for score, _ in compared]),
        "ref_missing": ((refs_l == "") | (refs_r == "")).astype(float),
        "ref_contained": [contained for _, contained in compared],
        "text_similarity": _pair_cosine(txt_l, txt_r, i, j),
        "shared_numbers": [_overlap(nums_l[x], nums_r[y]) for x, y in zip(i, j, strict=True)],
        "amount_gap": gap / np.maximum(np.maximum(np.abs(a[i]), np.abs(b[j])), 1),
        "amount_close": (gap <= amount_allowance(a[i], b[j], config)).astype(float),
        "day_gap": np.abs(day_l[i] - day_r[j]).astype(float),
    })
    pairs["same_direction"] = ((a[i] >= 0) == (b[j] >= 0)).astype(float)
    return pairs[["left", "right", *FEATURES]]


def _vectors(left: pd.Series, right: pd.Series, grams: tuple[int, int]):
    from scipy.sparse import csr_matrix
    from sklearn.feature_extraction.text import TfidfVectorizer

    both = pd.concat([left, right])
    if (both.str.len() >= grams[0]).sum() == 0:
        return csr_matrix((len(left), 1)), csr_matrix((len(right), 1))
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=grams, sublinear_tf=True, dtype=np.float32)
    matrix = vectorizer.fit_transform(both)
    return matrix[: len(left)], matrix[len(left):]


def _pair_cosine(left, right, i: np.ndarray, j: np.ndarray) -> np.ndarray:
    return np.asarray(left[i].multiply(right[j]).sum(axis=1)).ravel()


def _numbers(text: str) -> frozenset[str]:
    return frozenset(re.findall(r"\d{4,}", text))


def _same_number(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    """Positions of records that quote the same invoice-like number, whatever their amounts are."""
    places: dict[str, tuple[list[int], list[int]]] = defaultdict(lambda: ([], []))
    for side, records in enumerate((left, right)):
        for position, numbers in enumerate(records):
            for number in numbers:
                places[number][side].append(position)
    # A number that many records share, such as a year, does not identify a payment.
    pairs = [(i, j) for a, b in places.values() if len(a) <= _RARE and len(b) <= _RARE for i in a for j in b]
    return np.array(pairs, dtype=np.int64).reshape(-1, 2)


def _overlap(left: frozenset[str], right: frozenset[str]) -> float:
    return len(left & right) / len(left | right) if left and right else 0.0


def _compare_references(left: str, right: str) -> tuple[float, float]:
    if not left or not right:
        return 0.0, 0.0
    shorter, longer = sorted((left, right), key=len)
    contained = float(len(shorter) >= 5 and shorter in longer)
    return SequenceMatcher(None, left, right, autojunk=False).ratio(), contained


def rule_scores(pairs: pd.DataFrame, config: ReconConfig) -> np.ndarray:
    """Weighted average of four parts. A missing reference drops out instead of counting as zero."""
    reference = np.maximum(pairs["ref_similarity"], 0.95 * pairs["ref_contained"])
    text = np.maximum(pairs["text_similarity"], 0.35 + 0.65 * pairs["shared_numbers"]) * (
        1 - 0.35 * ((pairs["shared_numbers"] == 0) & (pairs["text_similarity"] < 0.75)))
    amount = np.where(pairs["amount_close"] > 0, 1.0, np.exp(-9 * pairs["amount_gap"]))
    date = 1 - pairs["day_gap"] / (config.search_days + 1)
    has_reference = 1 - pairs["ref_missing"]
    total = (config.weight_reference * has_reference + config.weight_text + config.weight_amount + config.weight_date)
    score = (config.weight_reference * has_reference * reference + config.weight_text * text
             + config.weight_amount * amount + config.weight_date * date) / np.maximum(total, 1e-9)
    if not config.ignore_sign:
        score = score * np.where(pairs["same_direction"] > 0, 1.0, 0.5)
    return score.to_numpy(dtype=float)
