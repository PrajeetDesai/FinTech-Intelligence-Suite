"""Matching stages that a database does best: joins on reference, amount and date.

Written with SQLAlchemy Core so the same query runs on SQLite and PostgreSQL.
"""
from __future__ import annotations

from typing import Any

import pandas as pd
from sqlalchemy import Connection, func, select

from backend.database.models import ReconRecord
from backend.reconciliation.config import ReconConfig

_COMMON_REFERENCE = 5  # a "reference" used more often than this on one side is a label, not a key


def in_scope(direction: str, amount: Any) -> list:
    """Extra conditions that keep only money in or money out."""
    return [amount > 0] if direction == "in" else [amount < 0] if direction == "out" else []


def exact_pairs(connection: Connection, left_id: int, right_id: int, config: ReconConfig) -> pd.DataFrame:
    """Same reference, amount, date and currency. The n-th copy on one side meets the n-th on the other."""
    sides = []
    for name, dataset_id in (("left_side", left_id), ("right_side", right_id)):
        amount = func.abs(ReconRecord.amount_minor) if config.ignore_sign else ReconRecord.amount_minor
        keys = [ReconRecord.ref_norm, amount, ReconRecord.txn_date, ReconRecord.currency]
        sides.append(
            select(ReconRecord.id, ReconRecord.ref_norm, amount.label("amount"), ReconRecord.txn_date,
                   ReconRecord.currency,
                   func.row_number().over(partition_by=keys, order_by=ReconRecord.id).label("copy"))
            .where(ReconRecord.dataset_id == dataset_id, ReconRecord.ref_norm != "",
                   *in_scope(config.direction, ReconRecord.amount_minor))
            .cte(name)
        )
    left, right = sides
    query = select(left.c.id.label("left"), right.c.id.label("right")).join(
        right,
        (left.c.ref_norm == right.c.ref_norm) & (left.c.amount == right.c.amount)
        & (left.c.txn_date == right.c.txn_date) & (left.c.currency == right.c.currency)
        & (left.c.copy == right.c.copy))
    return pd.DataFrame(connection.execute(query).all(), columns=["left", "right"])


def reference_pairs(connection: Connection, left_id: int, right_id: int, config: ReconConfig) -> pd.DataFrame:
    """Every pair that shares a reference, skipping references too common to identify anything."""
    def distinctive(dataset_id: int):
        return (select(ReconRecord.ref_norm).where(ReconRecord.dataset_id == dataset_id, ReconRecord.ref_norm != "")
                .group_by(ReconRecord.ref_norm).having(func.count() <= _COMMON_REFERENCE))

    left, right = ReconRecord.__table__.alias("a"), ReconRecord.__table__.alias("b")
    query = (
        select(left.c.id.label("left"), right.c.id.label("right"))
        .join(right, (left.c.ref_norm == right.c.ref_norm) & (left.c.currency == right.c.currency))
        .where(left.c.dataset_id == left_id, right.c.dataset_id == right_id,
               left.c.ref_norm.in_(distinctive(left_id)), right.c.ref_norm.in_(distinctive(right_id)),
               *in_scope(config.direction, left.c.amount_minor), *in_scope(config.direction, right.c.amount_minor))
    )
    return pd.DataFrame(connection.execute(query).all(), columns=["left", "right"])
