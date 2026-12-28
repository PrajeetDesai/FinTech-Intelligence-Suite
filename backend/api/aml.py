"""Routes of the AML Graph Intelligence project."""
from __future__ import annotations

from typing import Annotated, Any, Literal

import pandas as pd
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import func, select

from backend.api.common import (
    Body,
    Db,
    Hooks,
    PageNumber,
    PageSize,
    ResultCache,
    Words,
    job_reply,
    page_of,
    reply,
    search_rows,
    shared_routes,
)
from backend.database.models import AmlAlert
from backend.database.repository import frames, latest_dataset
from backend.errors import AppError
from backend.graph_analytics.builder import AmlConfig
from backend.graph_analytics.guidance import BANDS, DISCLAIMER, PATTERNS, STATUSES
from backend.graph_analytics.network import network_view
from backend.jobs import runner
from backend.ml_models.aml import account_model
from backend.preprocessing.service import get_dataset
from backend.reports import aml_reports
from backend.reports import service as reports
from backend.serialize import utc_iso
from backend.services import aml_service

MODULE = "aml"
router = APIRouter(prefix="/aml", tags=["AML Graph Intelligence"])
router.include_router(shared_routes(Hooks(MODULE, aml_service.remove_results, aml_reports.KINDS,
                                          ["txn_id", "from_account", "to_account", "channel"])))
_cache = ResultCache(40)


def _analysis_payload(analysis: Any) -> dict[str, Any]:
    return {"id": analysis.id, "dataset_id": analysis.dataset_id, "config": analysis.config, "summary": analysis.summary,
            "created_at": utc_iso(analysis.created_at)}


def _alert_payload(alert: AmlAlert) -> dict[str, Any]:
    return {
        "id": alert.id, "code": alert.code, "pattern": alert.pattern, "pattern_label": PATTERNS[alert.pattern]["label"],
        "severity": alert.severity, "score": alert.score, "title": alert.title, "explanation": alert.explanation,
        "amount": alert.amount, "accounts": alert.accounts, "transfers": len(alert.transaction_ids),
        "first_seen": alert.first_seen, "last_seen": alert.last_seen, "status": alert.status,
        "updated_at": utc_iso(alert.updated_at),
    }


@router.get("/card")
def card(db: Db) -> JSONResponse:
    dataset = latest_dataset(db, MODULE)
    if dataset is None:
        return reply({"dataset": None})
    analysis = aml_service.latest_analysis(db, dataset.id)
    result: dict[str, Any] = {"dataset": {"id": dataset.id, "name": dataset.name, "origin": dataset.origin}}
    if analysis:
        waiting = db.scalar(select(func.count()).select_from(AmlAlert).where(
            AmlAlert.analysis_id == analysis.id, AmlAlert.status.in_(["new", "in_review"])))
        result.update(summary=analysis.summary, waiting=waiting)
    return reply(result)


@router.get("/settings")
def settings() -> JSONResponse:
    return reply({
        "defaults": AmlConfig().to_dict(), "limits": AmlConfig.LIMITS, "patterns": PATTERNS, "statuses": STATUSES,
        "bands": [{"name": name, "from": floor} for name, floor in BANDS], "disclaimer": DISCLAIMER,
        "algorithms": account_model.ALGORITHMS,
    })


# -------------------------------------------------------------------- analysis and training
class AnalysisRequest(Body):
    config: dict[str, float] = {}
    use_model: bool = True


class TrainRequest(Body):
    algorithms: list[str] = Field(default_factory=lambda: list(account_model.ALGORITHMS), min_length=1, max_length=3)


@router.get("/datasets/{dataset_id}/analysis")
def read_analysis(db: Db, dataset_id: int) -> JSONResponse:
    get_dataset(db, MODULE, dataset_id)
    analysis = aml_service.latest_analysis(db, dataset_id)
    if analysis is None:
        return reply({"analysis": None})
    counts = dict(db.execute(select(AmlAlert.status, func.count()).where(AmlAlert.analysis_id == analysis.id)
                             .group_by(AmlAlert.status)).all())
    return reply({"analysis": _analysis_payload(analysis), "review": {name: counts.get(name, 0) for name in STATUSES}})


@router.post("/datasets/{dataset_id}/analysis")
def run_analysis(db: Db, dataset_id: int, body: AnalysisRequest) -> JSONResponse:
    dataset = get_dataset(db, MODULE, dataset_id)
    AmlConfig.from_dict(body.config)  # reject bad settings now instead of inside the job
    return job_reply(runner.submit(MODULE, "analysis", f"Analysing {dataset.name}",
                                   lambda progress: aml_service.analyse(dataset_id, body.config, body.use_model, progress)))


@router.post("/datasets/{dataset_id}/train")
def train(db: Db, dataset_id: int, body: TrainRequest) -> JSONResponse:
    dataset = get_dataset(db, MODULE, dataset_id)
    unknown = set(body.algorithms) - set(account_model.ALGORITHMS)
    if unknown:
        raise AppError(f"Unknown algorithm: {', '.join(sorted(unknown))}.")
    chosen = list(dict.fromkeys(body.algorithms))
    return job_reply(runner.submit(MODULE, "train", f"Training on {dataset.name}",
                                   lambda progress: aml_service.train(dataset_id, chosen, progress)))


# -------------------------------------------------------------------- alerts
@router.get("/analyses/{analysis_id}/alerts")
def list_alerts(db: Db, analysis_id: int, pattern: Annotated[list[str] | None, Query()] = None,
                severity: Annotated[list[str] | None, Query()] = None, status: Annotated[list[str] | None, Query()] = None,
                search: str = "", sort: Literal["score", "amount", "first_seen", "updated_at"] = "score",
                descending: bool = True, page: PageNumber = 1, size: PageSize = 25) -> JSONResponse:
    aml_service.get_analysis(db, analysis_id)
    query = select(AmlAlert).where(AmlAlert.analysis_id == analysis_id)
    for column, chosen in ((AmlAlert.pattern, pattern), (AmlAlert.severity, severity), (AmlAlert.status, status)):
        if chosen:
            query = query.where(column.in_(chosen))
    order = getattr(AmlAlert, sort)
    alerts = db.scalars(query.order_by(order.desc() if descending else order.asc(), AmlAlert.id)).all()
    if text := search.strip().lower():
        alerts = [alert for alert in alerts if text in alert.title.lower() or text in alert.code.lower()
                  or any(text in name.lower() for name in alert.accounts)]
    first = (page - 1) * size
    return reply({"rows": [_alert_payload(alert) for alert in alerts[first : first + size]], "total": len(alerts),
                  "page": page, "size": size, "pages": max(1, -(-len(alerts) // size))})


@router.get("/alerts/{alert_id}")
def read_alert(db: Db, alert_id: int) -> JSONResponse:
    alert = aml_service.get_alert(db, alert_id)
    analysis = aml_service.get_analysis(db, alert.analysis_id)
    frame = frames.get(MODULE, analysis.dataset_id)
    transfers = frame[frame["id"].isin(alert.transaction_ids)].sort_values("timestamp")
    scores = aml_service.score_table(db, analysis.id)
    central = alert.metrics.get("central_accounts", 1)
    return reply({
        **_alert_payload(alert), "analysis_id": analysis.id, "dataset_id": analysis.dataset_id,
        "measures": aml_reports.readable_metrics(alert.metrics), "guidance": PATTERNS[alert.pattern],
        "disclaimer": DISCLAIMER,
        "members": [{"account": name, "central": position < central, "risk_score": scores["risk_score"].get(name),
                     "band": scores["band"].get(name)} for position, name in enumerate(alert.accounts)],
        "transfer_rows": transfers[["id", "txn_id", "timestamp", "from_account", "to_account", "amount", "channel"]].to_dict("records"),
        "notes": [{"id": note.id, "author": note.author, "body": note.body, "status_from": note.status_from,
                   "status_to": note.status_to, "created_at": utc_iso(note.created_at)}
                  for note in aml_service.notes_for(db, alert.id)],
    })


class ReviewRequest(Body):
    status: str | None = None
    note: Words = Field("", max_length=4000)
    author: Words = Field("", max_length=80)


@router.post("/alerts/{alert_id}/review")
def review_alert(db: Db, alert_id: int, body: ReviewRequest) -> JSONResponse:
    aml_service.review_alert(db, alert_id, body.status, body.note, body.author)
    return read_alert(db, alert_id)


# -------------------------------------------------------------------- accounts and network
@router.get("/analyses/{analysis_id}/accounts")
def list_accounts(db: Db, analysis_id: int, band: Annotated[list[str] | None, Query()] = None, search: str = "",
                  sort: Literal["risk_score", "pattern_score", "anomaly_score", "model_score", "account"] = "risk_score",
                  descending: bool = True, page: PageNumber = 1, size: PageSize = 25) -> JSONResponse:
    analysis = aml_service.get_analysis(db, analysis_id)

    def load() -> pd.DataFrame:
        table = aml_service.account_rows(db, analysis_id)
        frame = frames.get(MODULE, analysis.dataset_id)
        table["sent"] = table["account"].map(frame.groupby("from_account")["amount"].sum()).fillna(0)
        table["received"] = table["account"].map(frame.groupby("to_account")["amount"].sum()).fillna(0)
        return table

    table = pd.DataFrame(_cache.get(("accounts", analysis_id), lambda: load().to_dict("records")))
    if band:
        table = table[table["band"].isin(band)]
    table = search_rows(table, search, ["account"])
    return reply(page_of(table.sort_values(sort, ascending=not descending, kind="stable"), page, size))


@router.get("/analyses/{analysis_id}/accounts/{account:path}")
def read_account(db: Db, analysis_id: int, account: str) -> JSONResponse:
    analysis = aml_service.get_analysis(db, analysis_id)
    return reply(aml_service.account_detail(db, analysis, account))


@router.get("/analyses/{analysis_id}/network")
def network(db: Db, analysis_id: int, focus: str | None = None, alert_id: int | None = None,
            hops: Annotated[int, Query(ge=0, le=3)] = 1, min_risk: Annotated[float, Query(ge=0, le=100)] = 0,
            min_amount: Annotated[float, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=10, le=300)] = 120) -> JSONResponse:
    analysis = aml_service.get_analysis(db, analysis_id)
    alert = None
    if alert_id is not None:
        found = aml_service.get_alert(db, alert_id)
        if found.analysis_id != analysis_id:
            raise AppError("That alert belongs to a different analysis.")
        alert = {"accounts": found.accounts, "transaction_ids": found.transaction_ids, "metrics": found.metrics}
    return reply(network_view(frames.get(MODULE, analysis.dataset_id), aml_service.score_table(db, analysis_id),
                              focus=(focus or "").strip() or None, hops=hops, alert=alert, min_risk=min_risk,
                              min_amount=min_amount, limit=limit))


# -------------------------------------------------------------------- reports
class ReportRequest(Body):
    dataset_id: int
    kind: str
    format: Literal["csv", "xlsx", "pdf"]
    alert_id: int | None = None


@router.post("/reports")
def create_report(db: Db, body: ReportRequest) -> JSONResponse:
    if body.kind == "case" and body.alert_id:
        # An alert may come from an earlier analysis, so its own analysis is the one reported on.
        analysis = aml_service.get_analysis(db, aml_service.get_alert(db, body.alert_id).analysis_id)
    else:
        analysis = aml_service.latest_analysis(db, body.dataset_id)
    if analysis is None:
        raise AppError("Analyse this dataset first, then create the report.", 409)
    dataset = get_dataset(db, MODULE, analysis.dataset_id)
    report = aml_reports.build(db, dataset, analysis, body.kind, body.alert_id)
    if body.format not in aml_reports.KINDS[body.kind]["formats"]:
        raise AppError(f"This report is available as {', '.join(aml_reports.KINDS[body.kind]['formats'])}.")
    subject = report.params.get("alert", dataset.name)
    return reply(reports.report_payload(reports.create(db, report, body.format, subject)), 201)
