"""Matches one file against another in stages, from certain to uncertain.

1. SQL join on reference, amount and date.
2. SQL join on reference alone, which exposes amount and date differences.
3. Duplicates among what is left.
4. Similarity scoring with the best overall one-to-one assignment.
5. Whatever remains exists in only one file.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import Connection

from backend.formatting import rupees_from_paise
from backend.reconciliation import diagnosis, similarity, sql_stage
from backend.reconciliation.config import STATUSES, ReconConfig

Scorer = Callable[[pd.DataFrame], np.ndarray]
_CLOSE_CALL = 0.05  # two candidates this close in score cannot be told apart safely
_SAME_PARTY = 0.4  # descriptions this much alike can name the same party


def match_files(connection: Connection, left_id: int, right_id: int, left: pd.DataFrame, right: pd.DataFrame,
                config: ReconConfig, scorer: Scorer | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Return one row per matched pair or unmatched record, and a summary. Frames are indexed by record id."""
    names = (left.attrs.get("name", "the first file"), right.attrs.get("name", "the second file"))
    rows, open_left, open_right = certain_matches(connection, left_id, right_id, left, right, config, names)

    rest_left, rest_right = left.loc[sorted(open_left)], right.loc[sorted(open_right)]
    pairs = similarity.candidate_pairs(rest_left, rest_right, config)
    if not pairs.empty:
        pairs["score"] = scorer(pairs) if scorer else similarity.rule_scores(pairs, config)
        for pair in _assign(pairs, config).itertuples(index=False):
            a, b = rest_left.index[int(pair.left)], rest_right.index[int(pair.right)]
            rows.append(_by_similarity(a, b, pair, left, right, config, names))
            open_left.discard(a)
            open_right.discard(b)

    for a in sorted(open_left):
        rows.append({"left": a, "status": "missing_right", "stage": "unmatched", "score": None,
                     "explanation": f"No matching record was found in {names[1]}."})
    for b in sorted(open_right):
        rows.append({"right": b, "status": "missing_left", "stage": "unmatched", "score": None,
                     "explanation": f"No matching record was found in {names[0]}."})

    columns = ["left", "right", "status", "stage", "score", "amount_diff", "date_diff", "amount_flag", "date_flag",
               "cause", "explanation", "duplicate_of", "features"]
    result = pd.DataFrame(rows, columns=columns)
    _fill_differences(result, left, right, config)
    return result, summarise(result, left, right)


def certain_matches(connection: Connection, left_id: int, right_id: int, left: pd.DataFrame, right: pd.DataFrame,
                    config: ReconConfig, names: tuple[str, str]) -> tuple[list[dict[str, Any]], set[int], set[int]]:
    """Stages 1 to 3. Returns the rows found so far and the record ids that are still open."""
    open_left, open_right = set(left.index), set(right.index)
    rows: list[dict[str, Any]] = []
    exact = sql_stage.exact_pairs(connection, left_id, right_id, config)
    for a, b in exact.itertuples(index=False):
        rows.append({"left": a, "right": b, "status": "matched_exact", "stage": "exact", "score": 1.0,
                     "explanation": "Reference, amount and date are all equal."})
    open_left -= set(exact["left"])
    open_right -= set(exact["right"])

    shared = sql_stage.reference_pairs(connection, left_id, right_id, config)
    for a, b in _closest_first(shared, left, right, open_left, open_right, config):
        rows.append(_by_reference(a, b, left, right, config, names))
        open_left.discard(a)
        open_right.discard(b)

    for side, frame, opened in (("left", left, open_left), ("right", right, open_right)):
        for copy, original in _duplicates(frame, opened, config):
            rows.append({side: copy, "status": f"duplicate_{side}", "stage": "duplicate", "score": None,
                         "duplicate_of": original,
                         "explanation": f"Repeats row {frame.at[original, 'row_number']} of the same file: "
                                        f"same reference or description, same amount, same or nearby date."})
            opened.discard(copy)
    return rows, open_left, open_right


def _signed(value: int, config: ReconConfig) -> int:
    return abs(value) if config.ignore_sign else value


def _closest_first(shared: pd.DataFrame, left: pd.DataFrame, right: pd.DataFrame, open_left: set, open_right: set,
                   config: ReconConfig) -> list[tuple[int, int]]:
    """When a reference appears several times, pair the records that agree best."""
    shared = shared[shared["left"].isin(open_left) & shared["right"].isin(open_right)]
    if shared.empty:
        return []
    a, b = left.loc[shared["left"]], right.loc[shared["right"]]
    amount_a, amount_b = a["amount_minor"].to_numpy(), b["amount_minor"].to_numpy()
    if config.ignore_sign:
        amount_a, amount_b = np.abs(amount_a), np.abs(amount_b)
    shared = shared.assign(
        amount=np.abs(amount_a - amount_b),
        days=np.abs((a["txn_date"].to_numpy() - b["txn_date"].to_numpy()).astype("timedelta64[D]").astype(int)))
    used_left, used_right, chosen = set(), set(), []
    for row in shared.sort_values(["amount", "days", "left", "right"]).itertuples(index=False):
        if row.left not in used_left and row.right not in used_right:
            used_left.add(row.left)
            used_right.add(row.right)
            chosen.append((row.left, row.right))
    return chosen


def _differences(a: int, b: int, left: pd.DataFrame, right: pd.DataFrame, config: ReconConfig) -> tuple[int, int, bool, bool]:
    x, y = int(left.at[a, "amount_minor"]), int(right.at[b, "amount_minor"])
    x, y = _signed(x, config), _signed(y, config)
    days = int((right.at[b, "txn_date"] - left.at[a, "txn_date"]).days)
    allowed = float(similarity.amount_allowance(np.array([x]), np.array([y]), config)[0])
    return y - x, days, abs(y - x) > allowed, abs(days) > config.date_tolerance_days


def _by_reference(a: int, b: int, left: pd.DataFrame, right: pd.DataFrame, config: ReconConfig,
                  names: tuple[str, str]) -> dict[str, Any]:
    gap, days, amount_off, date_off = _differences(a, b, left, right, config)
    notes, cause = [], None
    if amount_off:
        x, y = int(left.at[a, "amount_minor"]), int(right.at[b, "amount_minor"])
        cause, reason = diagnosis.amount_cause(_signed(x, config), _signed(y, config))
        notes.append(f"Same reference, but {names[0]} shows {rupees_from_paise(x)} and {names[1]} shows "
                     f"{rupees_from_paise(y)}. {reason}")
    elif gap:
        notes.append(f"Same reference. The amounts differ by {rupees_from_paise(abs(gap))}, which is within tolerance.")
    if days:
        later = names[1] if days > 0 else names[0]
        text = f"{later[0].upper()}{later[1:]} is {abs(days)} day{'s' if abs(days) != 1 else ''} later"
        notes.append(f"{text}, more than the {config.date_tolerance_days} days allowed." if date_off
                     else f"{text}, which is within tolerance.")
    status = "amount_mismatch" if amount_off else "date_mismatch" if date_off else "matched_tolerance"
    if status == "date_mismatch":
        notes.insert(0, "Same reference and amount.")
    elif status == "matched_tolerance" and not gap:
        notes.insert(0, "Same reference and amount.")
    return {"left": a, "right": b, "status": status, "stage": "reference", "score": 1.0, "cause": cause,
            "explanation": " ".join(notes)}


def _duplicates(frame: pd.DataFrame, opened: set[int], config: ReconConfig) -> list[tuple[int, int]]:
    """Unmatched records that repeat another record of the same file."""
    if not opened:
        return []
    text = similarity.record_text(frame)
    # Without a reference, only identical wording on the same day counts as a repeat.
    key = np.where(frame["ref_norm"] != "", "R|" + frame["ref_norm"].astype(str),
                   "T|" + text + "|" + frame["txn_date"].dt.strftime("%Y%m%d"))
    table = pd.DataFrame({"key": key, "amount": frame["amount_minor"], "date": frame["txn_date"]}, index=frame.index)
    table = table[~((frame["ref_norm"] == "") & (text == "")).to_numpy()]
    results = []
    for _, group in table.groupby(["key", "amount"], sort=False):
        if len(group) < 2:
            continue
        # Keep the record that already found its partner; otherwise keep the first one in the file.
        ordered = sorted(group.index, key=lambda index: (index in opened, index))
        original = ordered[0]
        for copy in ordered[1:]:
            close = abs((group.at[copy, "date"] - group.at[original, "date"]).days) <= max(1, config.date_tolerance_days)
            if copy in opened and close:
                results.append((int(copy), int(original)))
    return results


def _assign(pairs: pd.DataFrame, config: ReconConfig) -> pd.DataFrame:
    """Choose one-to-one pairs with the highest total score, and mark close calls as ambiguous."""
    from scipy.optimize import linear_sum_assignment
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    pairs = pairs[pairs["score"] >= config.review_score].reset_index(drop=True)
    if pairs.empty:
        return pairs.assign(ambiguous=False)
    left_codes, _ = pd.factorize(pairs["left"])
    right_codes, _ = pd.factorize(pairs["right"])
    lefts = left_codes.max() + 1
    size = lefts + right_codes.max() + 1
    graph = coo_matrix((np.ones(len(pairs)), (left_codes, right_codes + lefts)), shape=(size, size))
    _, labels = connected_components(graph, directed=False)

    chosen: list[int] = []
    for _, group in pairs.groupby(labels[left_codes]):
        if len(group) == 1:
            chosen.append(group.index[0])
            continue
        rows, row_names = pd.factorize(group["left"])
        columns, column_names = pd.factorize(group["right"])
        table = np.zeros((len(row_names), len(column_names)))
        table[rows, columns] = group["score"]
        where = np.full(table.shape, -1)
        where[rows, columns] = group.index
        for r, c in zip(*linear_sum_assignment(-table), strict=True):
            if table[r, c] > 0:
                chosen.append(int(where[r, c]))
    best = pairs.loc[chosen].copy()

    others = pairs.drop(index=chosen)
    rival_left = others.groupby("left")["score"].max()
    rival_right = others.groupby("right")["score"].max()
    rival = np.fmax(best["left"].map(rival_left).fillna(0), best["right"].map(rival_right).fillna(0))
    best["ambiguous"] = (best["score"] - rival < _CLOSE_CALL) | _has_twin(best, others, config)
    return best


def _has_twin(best: pd.DataFrame, others: pd.DataFrame, config: ReconConfig) -> pd.Series:
    """Pairs without a common reference or number, where another record also has the party, the amount and a fitting date."""
    named = (best["ref_missing"] == 0) | (best["shared_numbers"] > 0)
    twins = others[(others["amount_close"] > 0) & (others["text_similarity"] >= _SAME_PARTY)
                   & (others["day_gap"] <= config.date_tolerance_days)
                   & ~others["left"].isin(best.loc[named, "left"]) & ~others["right"].isin(best.loc[named, "right"])]
    return ~named & (best["left"].isin(twins["left"]) | best["right"].isin(twins["right"]))


def _by_similarity(a: int, b: int, pair: Any, left: pd.DataFrame, right: pd.DataFrame, config: ReconConfig,
                   names: tuple[str, str]) -> dict[str, Any]:
    gap, days, amount_off, date_off = _differences(a, b, left, right, config)
    certain = pair.score >= config.accept_score and not (amount_off or date_off or pair.ambiguous)
    notes = []
    if pair.ref_missing:
        notes.append("One record has no reference.")
    elif pair.ref_contained:
        notes.append("One reference contains the other.")
    else:
        notes.append(f"The references are {pair.ref_similarity:.0%} alike.")
    if pair.shared_numbers:
        notes.append("Both descriptions contain the same number.")
    elif pair.text_similarity >= 0.5:
        notes.append(f"The descriptions are {pair.text_similarity:.0%} alike.")
    cause = None
    if amount_off:
        cause, reason = diagnosis.amount_cause(_signed(int(left.at[a, "amount_minor"]), config),
                                               _signed(int(right.at[b, "amount_minor"]), config))
        notes.append(f"The amounts differ by {rupees_from_paise(abs(gap))}. {reason}")
    else:
        notes.append("The amounts agree." if gap == 0 else "The amounts agree within tolerance.")
    notes.append("The dates are the same." if days == 0 else f"The dates are {abs(days)} day{'s' if abs(days) != 1 else ''} apart.")
    if pair.ambiguous:
        notes.append("Another record fits almost as well, so please check.")
    return {"left": a, "right": b, "status": "matched_fuzzy" if certain else "review", "stage": "similarity",
            "score": round(float(pair.score), 4), "cause": cause, "explanation": " ".join(notes),
            "features": {name: round(float(getattr(pair, name)), 5) for name in similarity.FEATURES}}


def _fill_differences(result: pd.DataFrame, left: pd.DataFrame, right: pd.DataFrame, config: ReconConfig) -> None:
    paired = result["left"].notna() & result["right"].notna()
    values = [
        _differences(int(a), int(b), left, right, config) if both else (None, None, False, False)
        for a, b, both in zip(result["left"], result["right"], paired, strict=True)
    ]
    for position, name in enumerate(("amount_diff", "date_diff", "amount_flag", "date_flag")):
        result[name] = [value[position] for value in values]


def summarise(result: pd.DataFrame, left: pd.DataFrame, right: pd.DataFrame) -> dict[str, Any]:
    amounts_left = result["left"].map(left["amount_minor"]).fillna(0)
    amounts_right = result["right"].map(right["amount_minor"]).fillna(0)
    size = np.maximum(amounts_left.abs(), amounts_right.abs()) / 100
    statuses = []
    for name, info in STATUSES.items():
        mask = result["status"] == name
        statuses.append({"status": name, "label": info["label"], "group": info["group"], "count": int(mask.sum()),
                         "value": float(size[mask].sum())})
    groups = {group: sum(item["count"] for item in statuses if item["group"] == group)
              for group in ("matched", "mismatch", "review", "missing", "duplicate")}
    matched = result["status"].map(lambda name: STATUSES[name]["group"] == "matched")
    differing = result[result["amount_flag"] & (result["stage"] == "reference")]
    pairs = [(int(left.at[int(r.left), "amount_minor"]), int(right.at[int(r.right), "amount_minor"]))
             for r in differing.itertuples()]
    causes = differing["cause"].value_counts()
    summary: dict[str, Any] = {
        "left_records": len(left),
        "right_records": len(right),
        "left_value": float(left["amount_minor"].sum() / 100),
        "right_value": float(right["amount_minor"].sum() / 100),
        "net_difference": float((right["amount_minor"].sum() - left["amount_minor"].sum()) / 100),
        "statuses": statuses,
        "groups": groups,
        # Two records per matched pair, compared with all records in both files.
        "match_rate": 2 * int(matched.sum()) / max(1, len(left) + len(right)),
        "matched_value": float(size[matched].sum()),
        "open_value": float(size[~matched].sum()),
        "amount_differences": int(result["amount_flag"].sum()),
        "amount_difference_total": float(pd.to_numeric(result.loc[result["amount_flag"], "amount_diff"]).abs().sum() / 100),
        "date_differences": int(result["date_flag"].sum()),
        "causes": [{"cause": name, "label": diagnosis.CAUSES[name], "count": int(count)} for name, count in causes.items()],
        "recurring_fee": diagnosis.recurring_fee(pairs),
        "daily": _daily_totals(left, right),
        "ageing": _ageing(result, left, right),
    }
    truth = _compare_with_truth(result, left, right)
    if truth:
        summary["truth"] = truth
    return summary


def _daily_totals(left: pd.DataFrame, right: pd.DataFrame) -> dict[str, Any]:
    a = left.groupby("txn_date")["amount_minor"].sum() / 100
    b = right.groupby("txn_date")["amount_minor"].sum() / 100
    days = pd.date_range(min(a.index.min(), b.index.min()), max(a.index.max(), b.index.max()), freq="D")
    if len(days) > 200:  # keep the chart readable for long periods
        a, b = a.resample("7D", origin=days[0]).sum(), b.resample("7D", origin=days[0]).sum()
        days = pd.date_range(days[0], days[-1], freq="7D")
    a, b = a.reindex(days, fill_value=0), b.reindex(days, fill_value=0)
    return {"labels": list(days), "left": a.round(2).tolist(), "right": b.round(2).tolist(),
            "running_difference": (b - a).cumsum().round(2).tolist()}


def _ageing(result: pd.DataFrame, left: pd.DataFrame, right: pd.DataFrame) -> list[dict[str, Any]]:
    """How long the records found in only one file have been open, counted from the last date in the files."""
    today = max(left["txn_date"].max(), right["txn_date"].max())
    bands = [("0 to 7 days", 0, 7), ("8 to 30 days", 8, 30), ("31 to 60 days", 31, 60), ("Over 60 days", 61, 10**6)]
    ages = pd.concat([
        (today - result.loc[result["status"] == "missing_right", "left"].map(left["txn_date"])).dt.days.rename("left"),
        (today - result.loc[result["status"] == "missing_left", "right"].map(right["txn_date"])).dt.days.rename("right"),
    ], keys=["left", "right"]) if len(result) else pd.Series(dtype=float)
    return [
        {"band": name,
         "left": int(ages.loc["left"].between(low, high).sum()) if "left" in ages.index.get_level_values(0) else 0,
         "right": int(ages.loc["right"].between(low, high).sum()) if "right" in ages.index.get_level_values(0) else 0}
        for name, low, high in bands
    ]


def _compare_with_truth(result: pd.DataFrame, left: pd.DataFrame, right: pd.DataFrame) -> dict[str, Any] | None:
    """Only possible when both files carry a known match ID, as the synthetic samples do."""
    if left["truth_id"].isna().all() or right["truth_id"].isna().all():
        return None
    a, b = result["left"].map(left["truth_id"]), result["right"].map(right["truth_id"])
    paired = result["left"].notna() & result["right"].notna()
    right_pairs = paired & (a == b)
    counts = pd.concat([left["truth_id"].value_counts(), right["truth_id"].value_counts()], axis=1).dropna().min(axis=1)
    automatic = paired & (result["status"] != "review")
    return {
        "true_pairs": int(counts.sum()),
        "pairs_found": int(right_pairs.sum()),
        "recall": float(right_pairs.sum() / max(1, counts.sum())),
        "automatic_precision": float((right_pairs & automatic).sum() / max(1, automatic.sum())),
        "wrong_automatic": int((automatic & ~right_pairs).sum()),
        "review_precision": float((right_pairs & ~automatic & paired).sum() / max(1, (paired & ~automatic).sum())),
    }
