"""Routes of the Automated Financial Reconciliation project."""
from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import select

from backend.api.common import Body, Db, Hooks, PageNumber, PageSize, Words, job_reply, reply, shared_routes
from backend.database.models import ReconResult, ReconRun
from backend.database.repository import log_activity
from backend.errors import AppError
from backend.jobs import runner
from backend.ml_models.reconciliation import matcher
from backend.preprocessing.service import get_dataset
from backend.reconciliation.config import DECISIONS, STATUSES, ReconConfig
from backend.reconciliation.diagnosis import CAUSES
from backend.reconciliation.similarity import FEATURE_LABELS
from backend.reports import recon_reports
from backend.reports import service as reports
from backend.serialize import records, utc_iso
from backend.services import recon_service
from backend.services.recon_service import ResultFilter

MODULE = "recon"
router = APIRouter(prefix="/recon", tags=["Financial Reconciliation"])
router.include_router(shared_routes(Hooks(MODULE, recon_service.remove_results, recon_reports.KINDS,
                                          ["reference", "description", "counterparty"])))


def _run_payload(run: ReconRun) -> dict[str, Any]:
    return {"id": run.id, "name": run.name, "anchor_dataset_id": run.anchor_dataset_id, "config": run.config,
            "summary": run.summary, "created_at": utc_iso(run.created_at)}


@router.get("/card")
def card(db: Db) -> JSONResponse:
    run = db.scalars(select(ReconRun).order_by(ReconRun.id.desc()).limit(1)).first()
    return reply({"run": _run_payload(run) if run else None})


@router.get("/settings")
def settings() -> JSONResponse:
    return reply({"defaults": ReconConfig().to_dict(), "limits": ReconConfig.LIMITS, "statuses": STATUSES,
                  "decisions": DECISIONS, "causes": CAUSES,
                  "features": FEATURE_LABELS, "algorithms": matcher.ALGORITHMS,
                  "roles": {"bank": "Bank statement", "ledger": "Company ledger", "gateway": "Payment gateway", "other": "Other"}})


# -------------------------------------------------------------------- runs
class RunRequest(Body):
    dataset_ids: list[int] = Field(min_length=2, max_length=6)  # the first one is the base file
    config: dict[str, float | bool | str] = {}
    name: Words = Field("", max_length=160)


@router.get("/runs")
def list_runs(db: Db, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> JSONResponse:
    return reply([_run_payload(run) for run in db.scalars(select(ReconRun).order_by(ReconRun.id.desc()).limit(limit))])


@router.post("/runs")
def start_run(db: Db, body: RunRequest) -> JSONResponse:
    ReconConfig.from_dict(body.config)  # reject bad rules now instead of inside the job
    for dataset_id in body.dataset_ids:
        get_dataset(db, MODULE, dataset_id)
    if len(set(body.dataset_ids)) != len(body.dataset_ids):
        raise AppError("Choose each file only once.")
    return job_reply(runner.submit(MODULE, "run", body.name.strip() or f"Reconciling {len(body.dataset_ids)} files",
                                   lambda progress: recon_service.run(body.dataset_ids, body.config, body.name, progress)))


@router.get("/runs/{run_id}")
def read_run(db: Db, run_id: int) -> JSONResponse:
    run = recon_service.get_run(db, run_id)
    return reply({**_run_payload(run), "legs": [
        {"id": leg.id, "label": leg.label, "left_dataset_id": leg.left_dataset_id, "right_dataset_id": leg.right_dataset_id,
         "summary": leg.summary, "review": recon_service.review_progress(db, leg.id)}
        for leg in recon_service.legs_of(db, run_id)]})


@router.delete("/runs/{run_id}")
def delete_run(db: Db, run_id: int) -> JSONResponse:
    run = recon_service.get_run(db, run_id)
    log_activity(db, MODULE, "comparison_deleted", f"Deleted {run.name}", run_id=run.id)
    recon_service.delete_run(db, run)
    return reply({"deleted": True})


# -------------------------------------------------------------------- results and decisions
@router.get("/legs/{leg_id}/results")
def list_results(db: Db, leg_id: int, group: Annotated[list[str] | None, Query()] = None,
                 status: Annotated[list[str] | None, Query()] = None,
                 decision: Literal["pending", "accepted", "rejected"] | None = None,
                 flag: Literal["amount", "date"] | None = None, search: str = "", sort: str = "row",
                 descending: bool = False, page: PageNumber = 1, size: PageSize = 25) -> JSONResponse:
    leg = recon_service.get_leg(db, leg_id)
    chosen = ResultFilter(leg_id, tuple(group or ()), tuple(status or ()), decision, flag, search)
    total = recon_service.count_results(db, chosen)
    rows = recon_service.result_rows(db, chosen, sort, descending, size, (page - 1) * size)
    names = leg.summary["left_name"], leg.summary["right_name"]
    rows["status_label"] = [recon_service.status_label(name, *names) for name in rows["status"]]
    rows["group"] = [STATUSES[name]["group"] for name in rows["status"]]
    rows["cause_label"] = rows["cause"].map(CAUSES)
    return reply({"rows": records(rows), "total": total, "page": page, "size": size, "pages": max(1, -(-total // size))})


class DecisionRequest(Body):
    decision: Literal["accepted", "rejected"] | None = None
    note: Words | None = Field(None, max_length=2000)


@router.post("/results/{result_id}/decision")
def decide(db: Db, result_id: int, body: DecisionRequest) -> JSONResponse:
    result = recon_service.decide(db, result_id, body.decision, body.note)
    return reply({"id": result.id, "decision": result.decision, "note": result.note, "decided_at": utc_iso(result.decided_at),
                  "review": recon_service.review_progress(db, result.leg_id)})


class BulkRequest(Body):
    minimum_score: float = Field(ge=0, le=1)


@router.post("/legs/{leg_id}/accept-above")
def accept_above(db: Db, leg_id: int, body: BulkRequest) -> JSONResponse:
    recon_service.get_leg(db, leg_id)
    changed = recon_service.accept_above(db, leg_id, body.minimum_score)
    return reply({"accepted": changed, "review": recon_service.review_progress(db, leg_id)})


# -------------------------------------------------------------------- learned matcher
@router.get("/decisions/count")
def count_decisions(db: Db) -> JSONResponse:
    rows = db.scalars(select(ReconResult.decision).where(ReconResult.decision.is_not(None), ReconResult.features.is_not(None))).all()
    return reply({"accepted": rows.count("accepted"), "rejected": rows.count("rejected")})


@router.post("/train")
def train() -> JSONResponse:
    return job_reply(runner.submit(MODULE, "train", "Training the matching model", recon_service.train_matcher))


# -------------------------------------------------------------------- reports
class ReportRequest(Body):
    run_id: int
    kind: str
    format: Literal["csv", "xlsx", "pdf"]
    leg_id: int | None = None


@router.post("/reports")
def create_report(db: Db, body: ReportRequest) -> JSONResponse:
    run = recon_service.get_run(db, body.run_id)
    report = recon_reports.build(db, run, body.kind, body.leg_id)
    if body.format not in recon_reports.KINDS[body.kind]["formats"]:
        raise AppError(f"This report is available as {', '.join(recon_reports.KINDS[body.kind]['formats'])}.")
    return reply(reports.report_payload(reports.create(db, report, body.format, run.name)), 201)
