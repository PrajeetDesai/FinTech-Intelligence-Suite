"""Engine and session handling for SQLite (default) and PostgreSQL (optional)."""
from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

import pandas as pd
from sqlalchemy import Engine, Integer, create_engine, event, insert
from sqlalchemy.orm import Session, sessionmaker

from backend.config import get_settings
from backend.database.models import Base

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def _configure_sqlite(connection: Any, _record: Any) -> None:
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    # WAL lets the dashboards keep reading while a background job writes.
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=15000")
    cursor.close()


def get_engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        url = get_settings().database_url
        is_sqlite = url.startswith("sqlite")
        _engine = create_engine(
            url,
            pool_pre_ping=not is_sqlite,
            connect_args={"check_same_thread": False, "timeout": 15} if is_sqlite else {},
        )
        if is_sqlite:
            event.listen(_engine, "connect", _configure_sqlite)
        _factory = sessionmaker(_engine, expire_on_commit=False)
    return _engine


def create_tables() -> None:
    Base.metadata.create_all(get_engine())


def dispose_engine() -> None:
    global _engine, _factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _factory = None


@contextmanager
def session_scope() -> Iterator[Session]:
    """Commit on success, roll back on any error."""
    get_engine()
    assert _factory is not None
    session = _factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_session() -> Iterator[Session]:
    """FastAPI dependency."""
    with session_scope() as session:
        yield session


def bulk_insert(session: Session, table: type[Base], frame: pd.DataFrame, chunk: int = 4000) -> None:
    """Insert a DataFrame in slices, turning NaN/NaT into NULL without copying it all at once."""
    whole = [c.name for c in table.__table__.columns if isinstance(c.type, Integer) and c.name in frame]
    for start in range(0, len(frame), chunk):
        part = frame.iloc[start : start + chunk].astype(object)
        rows = part.where(part.notna(), None).to_dict("records")
        for row in rows:
            for name in whole:  # a nullable integer arrives as float, which PostgreSQL refuses
                if row[name] is not None:
                    row[name] = int(row[name])
        session.execute(insert(table), rows)


def insert_rows(session: Session, table: type[Base], rows: Iterable[dict], chunk: int = 2000) -> None:
    batch: list[dict] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= chunk:
            session.execute(insert(table), batch)
            batch = []
    if batch:
        session.execute(insert(table), batch)
