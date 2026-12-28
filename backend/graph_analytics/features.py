"""Describes each account by its flows, its timing and its place in the network."""
from __future__ import annotations

import networkx as nx
import numpy as np
import pandas as pd

from backend.formatting import rupees
from backend.graph_analytics.builder import AmlConfig, TransferBook

LABELS = {
    "sent_count": "Transfers sent",
    "received_count": "Transfers received",
    "sent_value": "Money sent",
    "received_value": "Money received",
    "receivers": "Different receivers",
    "senders": "Different senders",
    "pass_through": "Money in matches money out",
    "forwarded_48h": "Passed on within 48 hours",
    "near_threshold": "Transfers just below the threshold",
    "largest_vs_typical": "Largest against typical transfer",
    "peak_day_share": "Share moved on the busiest day",
    "active_days": "Active days",
    "longest_gap_days": "Longest quiet period (days)",
    "night_share": "Transfers at night",
    "partner_focus": "Reliance on few contacts",
    "returns_share": "Contacts who also pay back",
    "across_groups": "Transfers outside its own group",
    "across_regions": "Transfers to other regions",
    "clustering": "Contacts who know each other",
    "pagerank": "Importance in the network",
    "betweenness": "Acts as a bridge",
    "core": "Depth in the network",
}


def account_features(book: TransferBook, config: AmlConfig) -> pd.DataFrame:
    size, source, target, amount, hours = book.size, book.source, book.target, book.amount, book.hours
    sent_count = np.bincount(source, minlength=size).astype(float)
    received_count = np.bincount(target, minlength=size).astype(float)
    sent_value = np.bincount(source, weights=amount, minlength=size)
    received_value = np.bincount(target, weights=amount, minlength=size)
    total_count = sent_count + received_count
    total_value = sent_value + received_value
    edges = book.edges
    receivers = np.bincount(edges["source"], minlength=size).astype(float)
    senders = np.bincount(edges["target"], minlength=size).astype(float)

    both = np.concatenate([source, target])  # every transfer seen once from each side
    amounts, times = np.tile(amount, 2), np.tile(hours, 2)
    clock = np.tile(book.frame["timestamp"].dt.hour.to_numpy(), 2)

    def share(flag: np.ndarray) -> np.ndarray:
        return np.bincount(both, weights=flag.astype(float), minlength=size) / np.maximum(total_count, 1)

    near = (amounts >= 0.85 * config.reporting_threshold) & (amounts < config.reporting_threshold)
    group = book.communities
    crossing = np.tile((group[source] != group[target]).astype(float), 2)
    if book.frame["from_region"].notna().any() and book.frame["to_region"].notna().any():
        regions = np.tile((book.frame["from_region"].astype(str) != book.frame["to_region"].astype(str)).to_numpy(), 2)
    else:
        regions = np.zeros(len(both))

    long = pd.DataFrame({"account": both, "amount": amounts, "hours": times, "day": (times // 24).astype(int)})
    by_account = long.groupby("account")
    daily = long.groupby(["account", "day"])["amount"].sum()
    ordered = long.sort_values(["account", "hours"], kind="stable")
    gap = ordered.groupby("account")["hours"].diff().groupby(ordered["account"]).max().reindex(range(size)).fillna(0)
    typical = by_account["amount"].median().reindex(range(size))
    largest = by_account["amount"].max().reindex(range(size))

    partner = pd.DataFrame({"account": both, "partner": np.concatenate([target, source]), "amount": amounts})
    partner_total = partner.groupby(["account", "partner"])["amount"].sum()
    concentration = (partner_total / partner_total.groupby("account").transform("sum")).pow(2).groupby("account").sum()

    graph = book.graph
    pairs = set(zip(edges["source"], edges["target"], strict=True))
    mutual = np.zeros(size)
    for a, b in pairs:
        if (b, a) in pairs:
            mutual[a] += 1
    undirected = graph.to_undirected()
    return pd.DataFrame({
        "sent_count": np.log1p(sent_count),
        "received_count": np.log1p(received_count),
        "sent_value": np.log1p(sent_value),
        "received_value": np.log1p(received_value),
        "receivers": np.log1p(receivers),
        "senders": np.log1p(senders),
        "pass_through": np.minimum(sent_value, received_value) / np.maximum(np.maximum(sent_value, received_value), 1),
        "forwarded_48h": _forwarded_share(book, 48.0),
        "near_threshold": share(near),
        "largest_vs_typical": np.log((largest / typical).to_numpy()),
        "peak_day_share": daily.groupby("account").max().reindex(range(size)).to_numpy() / np.maximum(total_value, 1),
        "active_days": np.log1p(by_account["day"].nunique().reindex(range(size)).to_numpy()),
        "longest_gap_days": gap.to_numpy() / 24,
        "night_share": share((clock >= 22) | (clock < 6)),
        "partner_focus": concentration.reindex(range(size)).to_numpy(),
        "returns_share": mutual / np.maximum(receivers, 1),
        "across_groups": share(crossing > 0),
        "across_regions": share(regions > 0),
        "clustering": _as_array(nx.clustering(undirected), size),
        "pagerank": np.log(_as_array(nx.pagerank(graph, weight="weight"), size) * size + 1e-6),
        "betweenness": np.log1p(1000 * _as_array(nx.betweenness_centrality(graph, k=min(60, size), seed=3), size)),
        "core": _as_array(nx.core_number(undirected), size),
    }, index=pd.Index(book.accounts, name="account")).fillna(0.0)


def _as_array(values: dict[int, float], size: int) -> np.ndarray:
    return np.array([values[node] for node in range(size)], dtype=float)


def _forwarded_share(book: TransferBook, window: float) -> np.ndarray:
    """Share of incoming money that is matched by outgoing money within ``window`` hours."""
    result = np.zeros(book.size)
    for account in range(book.size):
        incoming, outgoing = book.received[account], book.sent[account]
        if len(incoming) == 0 or len(outgoing) == 0:
            continue
        times = book.hours[outgoing]
        running = np.concatenate([[0.0], np.cumsum(book.amount[outgoing])])
        begin = np.searchsorted(times, book.hours[incoming], side="right")
        end = np.searchsorted(times, book.hours[incoming] + window, side="right")
        passed = np.minimum(running[end] - running[begin], book.amount[incoming])
        result[account] = passed.sum() / book.amount[incoming].sum()
    return result


def readable(name: str, value: float) -> str:
    if name in {"sent_count", "received_count", "receivers", "senders", "active_days"}:
        return f"{np.expm1(value):,.0f}"
    if name in {"sent_value", "received_value"}:
        return rupees(round(float(np.expm1(value)), 2))  # undo the tiny error of the logarithm
    if name == "largest_vs_typical":
        return f"{np.exp(value):,.1f} times"
    if name in {"longest_gap_days", "core"}:
        return f"{value:,.0f}"
    if name == "pagerank":
        return f"{np.exp(value):.2f} times average"
    if name == "betweenness":
        return f"{np.expm1(value) / 1000:.2%} of paths"
    return f"{value:.0%}"
