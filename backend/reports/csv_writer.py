"""CSV export: the report's main table, safe to open in a spreadsheet."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from backend.errors import AppError
from backend.preprocessing.cleaning import printable
from backend.reports.model import Report

_RISKY_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: object) -> object:
    """Stop spreadsheets from running text such as ``=HYPERLINK(...)`` that came from an uploaded file.

    Control characters are dropped, because a workbook that contains one cannot be opened.
    """
    if isinstance(value, str):
        value = printable(value)
        if value.startswith(_RISKY_START):
            return "'" + value
    return value


def write_frame(frame: pd.DataFrame, path: Path) -> None:
    safe = frame.copy()
    for name in safe.columns:
        if safe[name].dtype == object or isinstance(safe[name].dtype, (pd.CategoricalDtype, pd.StringDtype)):
            safe[name] = safe[name].astype(object).map(safe_cell)
    # The byte-order mark makes Excel read the rupee sign and Indian names correctly.
    safe.to_csv(path, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d %H:%M:%S")


def write(report: Report, path: Path) -> None:
    if not report.tables:
        raise AppError("This report has no table to export as CSV.")
    table = report.tables[0]
    frame = table.rows.reindex(columns=[column.key for column in table.columns])
    for column in table.columns:
        if column.kind == "date":
            frame[column.key] = pd.to_datetime(frame[column.key]).dt.strftime("%Y-%m-%d")
        elif column.kind == "money":
            frame[column.key] = pd.to_numeric(frame[column.key]).round(2)
        elif column.kind in ("percent", "score", "number"):
            frame[column.key] = pd.to_numeric(frame[column.key]).round(1 if column.kind == "score" else 6)
    frame.columns = [column.label for column in table.columns]
    write_frame(frame, path)
