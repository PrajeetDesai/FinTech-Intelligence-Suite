"""Creates report files, keeps their history in the database and finds them again for download."""
from __future__ import annotations

import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database.models import ReportFile, utc_now
from backend.database.repository import log_activity
from backend.errors import AppError, NotFound
from backend.reports import csv_writer
from backend.reports.model import Report
from backend.serialize import to_native, utc_iso

FORMATS = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}


def _file_name(module: str, kind: str, subject: str, synthetic: bool, fmt: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", subject.lower()).strip("-")[:40] or "data"
    origin = "SYNTHETIC" if synthetic else "user-data"
    return f"{module}_{kind}_{slug}_{origin}_{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}.{fmt}"


def create(session: Session, report: Report, fmt: str, subject: str) -> ReportFile:
    path = get_settings().report_dir / _file_name(report.module, report.kind, subject, report.synthetic, fmt)
    if fmt == "csv":
        csv_writer.write(report, path)
    elif fmt == "xlsx":
        from backend.reports import excel_writer

        excel_writer.write(report, path)
    elif fmt == "pdf":
        from backend.reports import pdf_writer

        pdf_writer.write(report, path)
    else:
        raise AppError(f"Format must be one of: {', '.join(FORMATS)}.")
    return _record(session, report.module, report.dataset_id, report.title, report.kind, fmt, path, report.params)


def store_table(session: Session, module: str, dataset_id: int | None, table: pd.DataFrame, *, title: str, kind: str,
                fmt: str, params: dict[str, Any], synthetic: bool = False) -> ReportFile:
    """Save a plain result table, such as a scored file, in the report history."""
    path = get_settings().report_dir / _file_name(module, kind, params.get("source", title), synthetic, fmt)
    csv_writer.write_frame(table, path)
    return _record(session, module, dataset_id, title, kind, fmt, path, params)


def _record(session: Session, module: str, dataset_id: int | None, title: str, kind: str, fmt: str, path: Path,
            params: dict[str, Any]) -> ReportFile:
    entry = ReportFile(module=module, dataset_id=dataset_id, title=title[:200], kind=kind, format=fmt,
                       filename=path.name, size_bytes=path.stat().st_size, params=to_native(params))
    session.add(entry)
    log_activity(session, module, "report_created", f"Created {title} ({fmt.upper()})", file=path.name)
    session.flush()
    return entry


def list_reports(session: Session, module: str, limit: int = 100) -> list[dict[str, Any]]:
    entries = session.scalars(select(ReportFile).where(ReportFile.module == module)
                              .order_by(ReportFile.id.desc()).limit(limit))
    return [report_payload(entry) for entry in entries]


def get_report(session: Session, module: str, report_id: int) -> tuple[ReportFile, Path]:
    entry = session.get(ReportFile, report_id)
    if entry is None or entry.module != module:
        raise NotFound(f"Report {report_id} was not found.")
    return entry, get_settings().report_dir / entry.filename


def delete_report(session: Session, module: str, report_id: int) -> None:
    entry, path = get_report(session, module, report_id)
    path.unlink(missing_ok=True)
    log_activity(session, module, "report_deleted", f"Deleted {entry.title} ({entry.format.upper()})", file=entry.filename)
    session.delete(entry)


def report_payload(entry: ReportFile) -> dict[str, Any]:
    return {
        "id": entry.id, "module": entry.module, "dataset_id": entry.dataset_id, "title": entry.title,
        "kind": entry.kind, "format": entry.format, "filename": entry.filename, "size_bytes": entry.size_bytes,
        "params": entry.params, "created_at": utc_iso(entry.created_at),
        "available": (get_settings().report_dir / entry.filename).is_file(),
    }
