"""Runs long work (training, graph analysis, matching) outside the request and tracks progress."""
from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database.models import Job, utc_now
from backend.database.session import session_scope
from backend.errors import AppError
from backend.serialize import to_native, utc_iso

logger = logging.getLogger("fintech_suite.jobs")

Progress = Callable[[float, str], None]
MAX_WAITING = 12


class JobRunner:
    """One worker, so two heavy jobs never compete for memory. Later jobs wait in the queue."""

    def __init__(self) -> None:
        self._pool: ThreadPoolExecutor | None = None
        self.running: str | None = None  # title of the job at work

    def start(self) -> None:
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fis-job")
        with session_scope() as session:
            # Jobs that were running when the server stopped can never finish. Another copy may be
            # working on the other projects, so only this copy's own projects are touched.
            session.execute(
                update(Job)
                .where(Job.status.in_(["queued", "running"]), Job.module.in_(get_settings().modules))
                .values(status="failed", error="The server was restarted before this finished.",
                        finished_at=utc_now())
            )

    def stop(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None

    def submit(self, module: str, kind: str, title: str, work: Callable[[Progress], dict[str, Any]]) -> int:
        if self._pool is None:
            raise RuntimeError("JobRunner.start() has not been called")
        with session_scope() as session:
            if len(active_jobs(session, get_settings().modules)) >= MAX_WAITING:
                raise AppError("Too many jobs are waiting. Try again when some of them have finished.", 429)
            job = Job(module=module, kind=kind, title=title[:200], message="Waiting to start")
            session.add(job)
            session.flush()
            job_id, job_title = job.id, job.title
        self._pool.submit(self._run, job_id, job_title, work)
        return job_id

    def _run(self, job_id: int, title: str, work: Callable[[Progress], dict[str, Any]]) -> None:
        last_write = 0.0

        def report(fraction: float, message: str) -> None:
            nonlocal last_write
            now = time.monotonic()
            if now - last_write < 0.25 and fraction < 1:
                return
            last_write = now
            _update(job_id, progress=max(0.0, min(1.0, fraction)), message=message[:255])

        _update(job_id, status="running", message="Starting")
        self.running = title
        try:
            result = work(report)
        except AppError as error:
            _update(job_id, status="failed", error=error.message, finished_at=utc_now())
        except Exception as error:  # noqa: BLE001 - the job table is where failures are reported
            logger.exception("Job %s failed", job_id)
            _update(job_id, status="failed", finished_at=utc_now(),
                    error=f"Unexpected {type(error).__name__}: {error}")
        else:
            _update(job_id, status="done", progress=1.0, message="Finished",
                    result=to_native(result or {}), finished_at=utc_now())
        finally:
            self.running = None


def _update(job_id: int, **values: Any) -> None:
    with session_scope() as session:
        session.execute(update(Job).where(Job.id == job_id).values(**values))


def job_payload(job: Job) -> dict[str, Any]:
    return {
        "id": job.id,
        "module": job.module,
        "kind": job.kind,
        "title": job.title,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "result": job.result,
        "error": job.error,
        "created_at": utc_iso(job.created_at),
        "finished_at": utc_iso(job.finished_at),
    }


def active_jobs(session: Session, modules: Iterable[str] | None = None) -> list[Job]:
    query = select(Job).where(Job.status.in_(["queued", "running"])).order_by(Job.id)
    return list(session.scalars(query if modules is None else query.where(Job.module.in_(modules))))


runner = JobRunner()
