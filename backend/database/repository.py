"""Small helpers around the shared tables: datasets, history and cached DataFrames."""
from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any

import pandas as pd
from sqlalchemy import DateTime, Float, Integer, String, delete, func, select, type_coerce
from sqlalchemy.orm import Session

from backend.database.models import Activity, AmlTransaction, Base, Dataset, ReconRecord, UpiTransaction
from backend.database.session import get_engine

TRANSACTION_TABLES: dict[str, type[Base]] = {
    "upi": UpiTransaction,
    "aml": AmlTransaction,
    "recon": ReconRecord,
}
_CATEGORY_COLUMNS = {
    "upi": ["status", "payer_bank", "payee_bank", "psp_app", "txn_type", "merchant_category",
            "device_type", "network_type", "state", "failure_reason"],
    "aml": ["channel", "from_region", "to_region", "pattern_tag"],
    "recon": ["currency"],
}


class FrameCache:
    """Keeps the last few datasets in memory. Imported rows never change, so no expiry is needed."""

    def __init__(self, capacity: int = 4) -> None:
        self._capacity = capacity
        self._frames: OrderedDict[int, pd.DataFrame] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, module: str, dataset_id: int) -> pd.DataFrame:
        with self._lock:
            if dataset_id in self._frames:
                self._frames.move_to_end(dataset_id)
                return self._frames[dataset_id]
        frame = _read_transactions(module, dataset_id)
        with self._lock:
            self._frames[dataset_id] = frame
            self._frames.move_to_end(dataset_id)
            while len(self._frames) > self._capacity:
                self._frames.popitem(last=False)
        return frame

    def drop(self, dataset_id: int) -> None:
        with self._lock:
            self._frames.pop(dataset_id, None)

    def clear(self) -> None:
        with self._lock:
            self._frames.clear()


def _read_transactions(module: str, dataset_id: int) -> pd.DataFrame:
    table = TRANSACTION_TABLES[module]
    order = table.txn_date if module == "recon" else table.timestamp  # type: ignore[attr-defined]
    columns = [column for column in table.__table__.columns if column.name != "dataset_id"]
    if get_engine().dialect.name == "sqlite":
        # SQLite keeps timestamps as text. Pandas parses a whole column far faster than row by row.
        columns = [type_coerce(c, String).label(c.name) if isinstance(c.type, DateTime) else c for c in columns]
    query = select(*columns).where(table.dataset_id == dataset_id).order_by(order, table.id)  # type: ignore[attr-defined]
    with get_engine().connect() as connection:
        frame = pd.read_sql(query, connection)
    for name in _CATEGORY_COLUMNS[module]:
        frame[name] = frame[name].astype("category")
    for column in columns:
        if isinstance(column.type, (Integer, Float)):
            frame[column.name] = pd.to_numeric(frame[column.name])  # an empty column arrives without a type
    if module == "recon":
        frame["txn_date"] = pd.to_datetime(frame["txn_date"])
    else:
        frame["timestamp"] = pd.to_datetime(frame["timestamp"])
    return frame


frames = FrameCache()


def log_activity(session: Session, module: str, action: str, title: str, **detail: Any) -> None:
    session.add(Activity(module=module, action=action, title=title[:255], detail=detail))


def latest_dataset(session: Session, module: str) -> Dataset | None:
    return session.scalars(
        select(Dataset).where(Dataset.module == module).order_by(Dataset.id.desc()).limit(1)
    ).first()


def count_datasets(session: Session, module: str) -> int:
    return session.scalar(select(func.count()).select_from(Dataset).where(Dataset.module == module)) or 0


def delete_dataset(session: Session, dataset: Dataset) -> None:
    table = TRANSACTION_TABLES[dataset.module]
    session.execute(delete(table).where(table.dataset_id == dataset.id))  # type: ignore[attr-defined]
    session.delete(dataset)
    frames.drop(dataset.id)
