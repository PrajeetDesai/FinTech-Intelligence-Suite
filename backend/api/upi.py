"""Routes of the UPI Transaction Intelligence project."""
from __future__ import annotations

from typing import Annotated, Any, Literal

import pandas as pd
from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import select

from backend.analytics import upi_analytics, upi_monitor, upi_patterns
from backend.analytics.upi_common import UpiFilter
from backend.api.common import (
    Body,
    Day,
    Db,
    Hooks,
    ImportRequest,
    Moment,
    PageNumber,
    PageSize,
    ResultCache,
    job_reply,
    page_of,
    reply,
    search_rows,
    shared_routes,
    upload_routes,
)
from backend.database.models import PredictionLog
from backend.database.repository import frames, latest_dataset
from backend.errors import AppError
from backend.jobs import runner
from backend.ml_models.upi import anomaly_model, failure_model
from backend.preprocessing.service import get_dataset
from backend.reports import service as reports
from backend.reports import upi_reports
from backend.serialize import utc_iso
from backend.services import upi_service

MODULE = "upi"
router = APIRouter(prefix="/upi", tags=["UPI Transaction Intelligence"])
router.include_router(shared_routes(Hooks(MODULE, upi_service.remove_results, upi_reports.KINDS,
                                          ["txn_id", "payer_id", "payee_id", "payer_bank", "payee_bank"])))
router.include_router(upload_routes(MODULE, "upi_scoring", "/scoring"))
_cache = ResultCache()


class FilterBody(Body):
    start: Day | None = None
    end: Day | None = None
    payer_banks: list[str] = []
    apps: list[str] = []
    types: list[str] = []
    states: list[str] = []
    status: Literal["SUCCESS", "FAILED"] | None = None
    min_amount: float | None = Field(None, ge=0)
    max_amount: float | None = Field(None, ge=0)

    def to_filter(self) -> UpiFilter:
        if self.start and self.end and self.start > self.end:
            raise AppError("The start date is after the end date.")
        return UpiFilter(self.start, self.end, tuple(sorted(self.payer_banks)), tuple(sorted(self.apps)),
                         tuple(sorted(self.types)), tuple(sorted(self.states)), self.status, self.min_amount, self.max_amount)


def query_filter(start: Day | None = None, end: Day | None = None,
                 payer_bank: Annotated[list[str] | None, Query()] = None, app: Annotated[list[str] | None, Query()] = None,
                 type: Annotated[list[str] | None, Query()] = None, state: Annotated[list[str] | None, Query()] = None,
                 status: Literal["SUCCESS", "FAILED"] | None = None, min_amount: Annotated[float | None, Query(ge=0)] = None,
                 max_amount: Annotated[float | None, Query(ge=0)] = None) -> UpiFilter:
    return FilterBody(start=start, end=end, payer_banks=payer_bank or [], apps=app or [], types=type or [],
                      states=state or [], status=status, min_amount=min_amount, max_amount=max_amount).to_filter()


Chosen = Annotated[UpiFilter, Depends(query_filter)]


def _analyse(db: Db, dataset_id: int, chosen: UpiFilter, name: str, compute: Any, *options: Any) -> JSONResponse:
    """Filter the dataset, run one analysis and remember the answer."""
    get_dataset(db, MODULE, dataset_id)

    def work() -> Any:
        frame = chosen.apply(frames.get(MODULE, dataset_id))
        upi_analytics.require_rows(frame)
        return compute(frame, *options)

    return reply(_cache.get((name, dataset_id, chosen, *options), work))


@router.get("/card")
def card(db: Db) -> JSONResponse:
    """What the suite home page shows for this project."""
    dataset = latest_dataset(db, MODULE)
    if dataset is None:
        return reply({"dataset": None})

    def work() -> dict[str, Any]:
        frame = frames.get(MODULE, dataset.id)
        return {"headline": upi_analytics.headline(frame), "profile": upi_analytics.day_profile(frame)}

    return reply({"dataset": {"id": dataset.id, "name": dataset.name, "origin": dataset.origin},
                  **_cache.get(("card", dataset.id), work)})


# -------------------------------------------------------------------- analytics
@router.get("/datasets/{dataset_id}/filters")
def filter_options(db: Db, dataset_id: int) -> JSONResponse:
    return _analyse(db, dataset_id, UpiFilter(), "filters", upi_analytics.filter_options)


@router.get("/datasets/{dataset_id}/overview")
def overview(db: Db, dataset_id: int, chosen: Chosen) -> JSONResponse:
    return _analyse(db, dataset_id, chosen, "overview", upi_analytics.overview)


@router.get("/datasets/{dataset_id}/trends")
def trends(db: Db, dataset_id: int, chosen: Chosen, granularity: str = "auto", dimension: str = "psp_app") -> JSONResponse:
    return _analyse(db, dataset_id, chosen, "trends", upi_analytics.trends, granularity, dimension)


@router.get("/datasets/{dataset_id}/volume")
def volume(db: Db, dataset_id: int, chosen: Chosen, sensitivity: str = "normal") -> JSONResponse:
    return _analyse(db, dataset_id, chosen, "volume", upi_monitor.volume_monitor, sensitivity)


@router.get("/datasets/{dataset_id}/banks")
def banks(db: Db, dataset_id: int, chosen: Chosen, side: Literal["payer", "payee"] = "payer") -> JSONResponse:
    return _analyse(db, dataset_id, chosen, "banks", upi_analytics.bank_performance, side)


@router.get("/datasets/{dataset_id}/banks/matrix")
def bank_matrix(db: Db, dataset_id: int, chosen: Chosen) -> JSONResponse:
    return _analyse(db, dataset_id, chosen, "matrix", upi_analytics.bank_matrix)


@router.get("/datasets/{dataset_id}/banks/detail")
def bank_detail(db: Db, dataset_id: int, chosen: Chosen, bank: str, side: Literal["payer", "payee"] = "payer") -> JSONResponse:
    return _analyse(db, dataset_id, chosen, "bank", upi_analytics.bank_detail, bank, side)


@router.get("/datasets/{dataset_id}/patterns")
def patterns(db: Db, dataset_id: int, chosen: Chosen) -> JSONResponse:
    return _analyse(db, dataset_id, chosen, "patterns", lambda frame: {
        "reasons": upi_analytics.failure_reasons(frame), "segments": upi_patterns.risky_segments(frame),
        "outages": upi_patterns.outages(frame)})


_SORTS = {"timestamp", "amount", "status", "payer_bank", "payee_bank", "response_ms"}


@router.get("/datasets/{dataset_id}/transactions")
def transactions(db: Db, dataset_id: int, chosen: Chosen, page: PageNumber = 1, size: PageSize = 25, search: str = "",
                 sort: str = "timestamp", descending: bool = True) -> JSONResponse:
    get_dataset(db, MODULE, dataset_id)
    if sort not in _SORTS:
        raise AppError(f"Sort must be one of: {', '.join(sorted(_SORTS))}.")
    frame = search_rows(chosen.apply(frames.get(MODULE, dataset_id)), search, ["txn_id", "payer_id", "payee_id"])
    if sort != "timestamp":
        frame = frame.sort_values(sort, ascending=not descending, kind="stable")
    elif descending:
        frame = frame.iloc[::-1]  # the stored order is already oldest first
    return reply(page_of(frame.drop(columns="anomaly_label"), page, size))


# -------------------------------------------------------------------- anomalies
class AnomalyRequest(Body):
    share: float = Field(0.01, ge=0.001, le=0.10)


@router.post("/datasets/{dataset_id}/anomalies/run")
def run_anomalies(db: Db, dataset_id: int, body: AnomalyRequest) -> JSONResponse:
    dataset = get_dataset(db, MODULE, dataset_id)
    return job_reply(runner.submit(MODULE, "anomalies", f"Checking {dataset.name} for unusual payments",
                                   lambda progress: upi_service.detect_anomalies(dataset_id, body.share, progress)))


@router.get("/datasets/{dataset_id}/anomalies")
def anomalies(db: Db, dataset_id: int, category: str | None = None, search: str = "", page: PageNumber = 1,
              size: PageSize = 25) -> JSONResponse:
    get_dataset(db, MODULE, dataset_id)
    run = upi_service.latest_anomaly_run(db, dataset_id)
    if run is None:
        return reply({"run": None, "categories": anomaly_model.CATEGORIES})
    flagged = upi_service.anomaly_frame(db, run)
    dates = frames.get(MODULE, dataset_id)["timestamp"]
    every_day = pd.date_range(dates.iloc[0].normalize(), dates.iloc[-1].normalize(), freq="D")
    by_day = flagged.groupby(flagged["timestamp"].dt.normalize()).size().reindex(every_day, fill_value=0)
    points = flagged.nlargest(400, "score")[["id", "txn_id", "timestamp", "amount", "score", "category"]]
    shown = flagged[flagged["category"] == category] if category else flagged
    shown = search_rows(shown, search, ["txn_id", "payer_id", "payee_id"]).drop(columns="anomaly_label")
    return reply({
        "run": {"id": run.id, "created_at": utc_iso(run.created_at), "params": run.params, "summary": run.summary},
        "categories": anomaly_model.CATEGORIES,
        "by_day": {"labels": list(by_day.index), "count": by_day.tolist()},
        "points": points.to_dict("records"), "table": page_of(shown, page, size),
    })


# -------------------------------------------------------------------- prediction
class TrainRequest(Body):
    algorithms: list[str] = Field(default_factory=lambda: list(failure_model.ALGORITHMS), min_length=1, max_length=3)


class PaymentRequest(Body):
    amount: float = Field(gt=0, le=1e7)
    timestamp: Moment
    payer_bank: str = Field(min_length=1, max_length=80)
    payee_bank: str = Field(min_length=1, max_length=80)
    psp_app: str | None = None
    txn_type: str | None = None
    merchant_category: str | None = None
    device_type: str | None = None
    network_type: str | None = None
    state: str | None = None
    payer_id: str | None = None
    payee_id: str | None = None
    model_id: int | None = None


class ScoringRequest(ImportRequest):
    model_id: int | None = None


@router.get("/algorithms")
def algorithms() -> JSONResponse:
    return reply({"algorithms": failure_model.ALGORITHMS, "min_rows": failure_model.MIN_ROWS})


@router.post("/datasets/{dataset_id}/train")
def train(db: Db, dataset_id: int, body: TrainRequest) -> JSONResponse:
    dataset = get_dataset(db, MODULE, dataset_id)
    unknown = set(body.algorithms) - set(failure_model.ALGORITHMS)
    if unknown:
        raise AppError(f"Unknown algorithm: {', '.join(sorted(unknown))}.")
    chosen = list(dict.fromkeys(body.algorithms))
    return job_reply(runner.submit(MODULE, "train", f"Training on {dataset.name}",
                                   lambda progress: upi_service.train(dataset_id, chosen, progress)))


@router.post("/datasets/{dataset_id}/predict")
def predict(db: Db, dataset_id: int, body: PaymentRequest) -> JSONResponse:
    payment = body.model_dump(exclude={"model_id"})
    payment["timestamp"] = payment["timestamp"].replace(tzinfo=None)
    return reply(upi_service.predict_payment(db, dataset_id, payment, body.model_id))


@router.post("/datasets/{dataset_id}/score/{upload_id}")
def score_file(db: Db, dataset_id: int, upload_id: str, body: ScoringRequest) -> JSONResponse:
    return reply(upi_service.score_upload(db, dataset_id, upload_id, body.mapping, body.options(), body.sheet, body.model_id))


@router.get("/predictions")
def predictions(db: Db, limit: Annotated[int, Query(ge=1, le=200)] = 30) -> JSONResponse:
    entries = db.scalars(select(PredictionLog).where(PredictionLog.module == MODULE)
                         .order_by(PredictionLog.id.desc()).limit(limit))
    return reply([{"id": item.id, "kind": item.kind, "rows": item.row_count, "model_id": item.model_id,
                   "request": item.request, "result": item.result, "created_at": utc_iso(item.created_at)} for item in entries])


# -------------------------------------------------------------------- reports
class ReportRequest(Body):
    dataset_id: int
    kind: str
    format: Literal["csv", "xlsx", "pdf"]
    filters: FilterBody = FilterBody()


@router.post("/reports")
def create_report(db: Db, body: ReportRequest) -> JSONResponse:
    dataset = get_dataset(db, MODULE, body.dataset_id)
    report = upi_reports.build(db, dataset, body.kind, body.filters.to_filter())
    if body.format not in upi_reports.KINDS[body.kind]["formats"]:
        raise AppError(f"This report is available as {', '.join(upi_reports.KINDS[body.kind]['formats'])}.")
    return reply(reports.report_payload(reports.create(db, report, body.format, dataset.name)), 201)
