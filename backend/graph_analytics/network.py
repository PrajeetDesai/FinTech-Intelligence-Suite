"""Cuts readable sub-networks out of the full transfer graph for the interactive view."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from backend.errors import AppError, NotFound

_MAX_REPLAY_TRANSFERS = 600


def edge_table(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.groupby(["from_account", "to_account"], as_index=False, observed=True).agg(
        count=("amount", "size"), total=("amount", "sum"), first=("timestamp", "min"), last=("timestamp", "max"))


def network_view(frame: pd.DataFrame, scores: pd.DataFrame, *, focus: str | None = None, hops: int = 1,
                 alert: dict[str, Any] | None = None, min_risk: float = 0.0, min_amount: float = 0.0,
                 limit: int = 120) -> dict[str, Any]:
    """Return nodes and edges around an account, around an alert, or among the highest scores.

    ``scores`` is indexed by account with risk_score, band and community.
    """
    limit = int(np.clip(limit, 10, 300))
    edges = edge_table(frame)
    marked_rows = frame["id"].isin(alert["transaction_ids"]) if alert else pd.Series(False, index=frame.index)
    marked = set(zip(frame.loc[marked_rows, "from_account"], frame.loc[marked_rows, "to_account"], strict=True))

    if alert:
        # Includes whoever sent or received a marked transfer without being listed in the alert.
        involved = dict.fromkeys([*alert["accounts"], *(name for pair in sorted(marked) for name in pair)])
        core = [account for account in involved if account in scores.index]
        chosen = _grow(edges[edges["total"] >= min_amount], core, 1 if hops > 0 else 0, limit, scores)
    elif focus:
        if focus not in scores.index:
            raise NotFound(f"Account {focus!r} is not in this dataset.")
        chosen = _grow(edges[edges["total"] >= min_amount], [focus], int(np.clip(hops, 1, 3)), limit, scores)
    else:
        ranked = scores[scores["risk_score"] >= min_risk].sort_values("risk_score", ascending=False)
        if ranked.empty:
            raise AppError("No account reaches this score. Lower the minimum score.", 422)
        seeds = list(ranked.index[: max(5, limit // 2)])
        chosen = _grow(edges[edges["total"] >= min_amount], seeds, 1, limit, scores)

    if min_risk and (focus or alert):
        keep = set(alert["accounts"]) if alert else {focus}
        chosen = [name for name in chosen if name in keep or scores.at[name, "risk_score"] >= min_risk]
    members = set(chosen)
    inside = edges[edges["from_account"].isin(members) & edges["to_account"].isin(members)]
    pairs = pd.MultiIndex.from_arrays([inside["from_account"], inside["to_account"]])
    is_marked = pairs.isin(list(marked)) if marked else np.zeros(len(inside), dtype=bool)
    inside = inside[(inside["total"] >= min_amount) | is_marked].assign(marked=is_marked[(inside["total"] >= min_amount) | is_marked])

    sent = frame.groupby("from_account", observed=True)["amount"].sum()
    received = frame.groupby("to_account", observed=True)["amount"].sum()
    centre = set(alert["accounts"][: alert["metrics"].get("central_accounts", 1)]) if alert else {focus} if focus else set()
    nodes = [
        {"id": name, "risk": float(scores.at[name, "risk_score"]), "band": scores.at[name, "band"],
         "community": int(scores.at[name, "community"]), "sent": float(sent.get(name, 0.0)),
         "received": float(received.get(name, 0.0)), "focus": name in centre,
         "in_alert": bool(alert) and name in alert["accounts"]}
        for name in chosen
    ]
    links = [
        {"source": row.from_account, "target": row.to_account, "count": int(row.count), "total": float(row.total),
         "first": row.first, "last": row.last, "marked": bool(row.marked)}
        for row in inside.itertuples(index=False)
    ]
    return {"nodes": nodes, "links": links, "replay": _replay(frame, members, marked_rows),
            "total_accounts": len(scores), "limited": len(chosen) >= limit}


def _grow(edges: pd.DataFrame, seeds: list[str], hops: int, limit: int, scores: pd.DataFrame) -> list[str]:
    """Add neighbours step by step, taking the ones with the highest score and the largest links first."""
    chosen = list(dict.fromkeys(seeds))[:limit]
    members = set(chosen)
    frontier = set(chosen)
    for _ in range(hops):
        outward = edges[edges["from_account"].isin(frontier) & ~edges["to_account"].isin(members)]
        inward = edges[edges["to_account"].isin(frontier) & ~edges["from_account"].isin(members)]
        weight = pd.concat([outward.set_index("to_account")["total"], inward.set_index("from_account")["total"]]
                           ).groupby(level=0).sum()
        if weight.empty:
            break
        risk = scores["risk_score"].reindex(weight.index).fillna(0)
        order = (risk / 20 + np.log10(weight + 1)).sort_values(ascending=False).index
        added = [name for name in order][: max(0, limit - len(chosen))]
        chosen.extend(added)
        members.update(added)
        frontier = set(added)
        if len(chosen) >= limit:
            break
    return chosen


def _replay(frame: pd.DataFrame, members: set[str], marked: pd.Series) -> list[list[Any]]:
    """Individual transfers for the time replay: [time, from, to, amount, part of the alert]."""
    inside = frame["from_account"].isin(members) & frame["to_account"].isin(members)
    part = frame[inside]
    if len(part) > _MAX_REPLAY_TRANSFERS:
        keep = part.index[marked[part.index]]
        largest = part.loc[~part.index.isin(keep), "amount"].nlargest(max(0, _MAX_REPLAY_TRANSFERS - len(keep))).index
        part = part.loc[keep.union(largest)]
    return [
        [row.timestamp, row.from_account, row.to_account, float(row.amount), bool(marked.at[row.Index])]
        for row in part.sort_values("timestamp").itertuples()
    ]
