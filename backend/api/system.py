"""Routes for the suite itself: health, settings, background jobs and history."""
from __future__ import annotations

import csv
import io
from typing import Annotated, Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select, text

from backend.api.common import Db, PageNumber, PageSize, reply
from backend.config import APP_NAME, APP_VERSION, MODULE_TITLES, get_settings
from backend.database.models import Activity, Job
from backend.database.session import get_engine
from backend.errors import NotFound
from backend.formatting import local_time
from backend.jobs import active_jobs, job_payload
from backend.reports.csv_writer import safe_cell
from backend.serialize import utc_iso

router = APIRouter(tags=["Suite"])

MODULES = {
    "upi": {"short": "UPI", "page": "upi.html"},
    "aml": {"short": "AML", "page": "aml.html"},
    "recon": {"short": "Reconciliation", "page": "reconciliation.html"},
}


@router.get("/health")
def health(db: Db) -> JSONResponse:
    db.execute(text("SELECT 1"))
    return reply({"status": "ok", "app": APP_NAME, "version": APP_VERSION})


@router.get("/info")
def info() -> JSONResponse:
    settings = get_settings()
    return reply({
        "name": APP_NAME, "version": APP_VERSION, "database": get_engine().dialect.name,
        "modules": [{"id": name, "name": MODULE_TITLES[name], **MODULES[name]} for name in settings.modules],
        "max_upload_mb": settings.max_upload_bytes // (1024 * 1024), "max_rows": settings.max_rows,
    })


@router.get("/jobs")
def list_jobs(db: Db, module: str | None = None, active: bool = False,
              limit: Annotated[int, Query(ge=1, le=200)] = 30) -> JSONResponse:
    if active:
        return reply([job_payload(job) for job in active_jobs(db, [module] if module else None)])
    query = select(Job).order_by(Job.id.desc()).limit(limit)
    if module:
        query = query.where(Job.module == module)
    return reply([job_payload(job) for job in db.scalars(query)])


@router.get("/jobs/{job_id}")
def read_job(db: Db, job_id: int) -> JSONResponse:
    job = db.get(Job, job_id)
    if job is None:
        raise NotFound(f"Job {job_id} was not found.")
    return reply(job_payload(job))


def _history_query(module: str | None, action: str | None, search: str) -> Any:
    query = select(Activity).where(Activity.module.in_(get_settings().modules))
    if module:
        query = query.where(Activity.module == module)
    if action:
        query = query.where(Activity.action == action)
    if search.strip():
        query = query.where(Activity.title.icontains(search.strip(), autoescape=True))
    return query


@router.get("/history")
def history(db: Db, module: str | None = None, action: str | None = None, search: str = "",
            page: PageNumber = 1, size: PageSize = 25) -> JSONResponse:
    query = _history_query(module, action, search)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    entries = db.scalars(query.order_by(Activity.id.desc()).limit(size).offset((page - 1) * size))
    actions = db.scalars(select(Activity.action).distinct().order_by(Activity.action))
    return reply({
        "rows": [{"id": entry.id, "module": entry.module, "action": entry.action, "title": entry.title,
                  "detail": entry.detail, "created_at": utc_iso(entry.created_at)} for entry in entries],
        "total": total, "page": page, "size": size, "pages": max(1, -(-total // size)), "actions": list(actions),
    })


@router.get("/history/export")
def export_history(db: Db, module: str | None = None, action: str | None = None, search: str = "") -> Response:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Local time", "Project", "Action", "What happened", "Details"])
    for entry in db.scalars(_history_query(module, action, search).order_by(Activity.id.desc()).limit(20_000)):
        detail = "; ".join(f"{name}: {value}" for name, value in entry.detail.items())
        writer.writerow([safe_cell(value) for value in (
            f"{local_time(entry.created_at):%Y-%m-%d %H:%M:%S}", MODULES[entry.module]["short"], entry.action.replace("_", " "), entry.title, detail)])
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="fintech_suite_history.csv"'})
