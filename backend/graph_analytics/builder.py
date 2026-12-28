"""Turns a list of transfers into a time-indexed transfer book and a NetworkX graph."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from functools import cached_property
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd

from backend.errors import AppError


@dataclass(frozen=True)
class AmlConfig:
    reporting_threshold: float = 50_000  # transfers kept just below this amount look like structuring
    min_amount: float = 20_000  # smaller transfers are ignored when tracing cycles and chains
    min_kept_share: float = 0.80  # share of the money that must continue at every step
    cycle_days: float = 10
    cycle_max_accounts: int = 7
    chain_hours: float = 24
    chain_min_accounts: int = 5
    fan_days: float = 3
    fan_min_accounts: int = 8
    structuring_days: float = 10
    structuring_min_count: int = 5
    dormant_days: float = 45

    LIMITS = {
        "reporting_threshold": (1_000, 1e9), "min_amount": (0, 1e9), "min_kept_share": (0.5, 0.99),
        "cycle_days": (1, 60), "cycle_max_accounts": (3, 8), "chain_hours": (1, 168), "chain_min_accounts": (4, 10),
        "fan_days": (0.5, 30), "fan_min_accounts": (4, 100), "structuring_days": (1, 60),
        "structuring_min_count": (3, 100), "dormant_days": (14, 365),
    }

    @classmethod
    def from_dict(cls, values: dict[str, Any] | None) -> AmlConfig:
        chosen: dict[str, Any] = {}
        known = {item.name: item for item in fields(cls)}
        for name, value in (values or {}).items():
            if name not in known:
                raise AppError(f"Unknown analysis setting {name!r}.")
            low, high = cls.LIMITS[name]
            if value is None or not low <= float(value) <= high:
                raise AppError(f"{name.replace('_', ' ').capitalize()} must be between {low:g} and {high:g}.")
            chosen[name] = int(value) if isinstance(known[name].default, int) and name.endswith(("accounts", "count")) else float(value)
        return cls(**chosen)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class TransferBook:
    """Transfers sorted by time, with fast look-ups of what each account sent and received."""

    def __init__(self, frame: pd.DataFrame) -> None:
        self.frame = frame.sort_values("timestamp", kind="stable").reset_index(drop=True)
        self.accounts = np.array(sorted(set(self.frame["from_account"]) | set(self.frame["to_account"])), dtype=object)
        index = pd.Index(self.accounts)
        self.source = index.get_indexer(self.frame["from_account"])
        self.target = index.get_indexer(self.frame["to_account"])
        self.amount = self.frame["amount"].to_numpy(dtype=float)
        self.start = self.frame["timestamp"].min()
        self.hours = ((self.frame["timestamp"] - self.start) / pd.Timedelta(hours=1)).to_numpy(dtype=float)
        self.sent = self._rows_by(self.source)
        self.received = self._rows_by(self.target)

    def _rows_by(self, side: np.ndarray) -> list[np.ndarray]:
        order = np.argsort(side, kind="stable")  # stable keeps each account's rows in time order
        counts = np.bincount(side, minlength=len(self.accounts))
        return np.split(order, np.cumsum(counts)[:-1])

    @property
    def size(self) -> int:
        return len(self.accounts)

    @property
    def period_days(self) -> float:
        return max(1.0, float(self.hours.max()) / 24)

    def name(self, account: int) -> str:
        return str(self.accounts[account])

    def when(self, row: int) -> pd.Timestamp:
        return self.frame["timestamp"].iat[row]

    def sent_between(self, account: int, after: float, until: float) -> np.ndarray:
        """Rows sent by ``account`` later than ``after`` and no later than ``until`` (in hours)."""
        rows = self.sent[account]
        times = self.hours[rows]
        return rows[np.searchsorted(times, after, side="right") : np.searchsorted(times, until, side="right")]

    @cached_property
    def edges(self) -> pd.DataFrame:
        """One row per sender-receiver pair."""
        table = pd.DataFrame({"source": self.source, "target": self.target, "amount": self.amount, "hours": self.hours})
        return table.groupby(["source", "target"], as_index=False).agg(
            count=("amount", "size"), total=("amount", "sum"), largest=("amount", "max"),
            first=("hours", "min"), last=("hours", "max"))

    @cached_property
    def graph(self) -> nx.DiGraph:
        graph = nx.DiGraph()
        graph.add_nodes_from(range(self.size))
        for row in self.edges.itertuples(index=False):
            graph.add_edge(row.source, row.target, count=row.count, total=row.total, weight=float(np.log1p(row.total)))
        return graph

    @cached_property
    def communities(self) -> np.ndarray:
        """Louvain groups of accounts that mostly deal with each other. Group 0 is the largest."""
        groups = nx.community.louvain_communities(self.graph.to_undirected(), weight="weight", seed=7)
        labels = np.zeros(self.size, dtype=int)
        for index, members in enumerate(sorted(groups, key=len, reverse=True)):
            labels[list(members)] = index
        return labels
