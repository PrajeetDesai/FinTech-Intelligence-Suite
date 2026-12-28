"""Routes that every project has: datasets, uploads, models and reports.

Each project calls ``shared_routes`` with its own hooks. The three keep separate addresses, separate
tables and separate files, so any one of them runs without the others.
"""
from __future__ import annotations

import math
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from threading import Lock
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database.models import Dataset, Upload
from backend.database.repository import delete_dataset, frames, log_activity
from backend.database.session import get_session
from backend.errors import AppError
from backend.jobs import runner
from backend.ml_models import registry
from backend.preprocessing import service as imports
from backend.preprocessing.cleaning import printable
from backend.preprocessing.pipeline import ImportOptions
from backend.preprocessing.schemas import SCHEMAS, schema_payload
from backend.reports import service as reports
from backend.serialize import records, to_native
from backend.services import sample_service


def _plausible(value: date) -> date:
    """The range that imports accept. Dates far outside it cannot be calculated with."""
    if not 1990 <= value.year < 2100:
        raise ValueError("Choose a date from 1990 to 2099.")
    return value


# "function" scope commits before the reply leaves, so the next request already sees the change.
Db = Annotated[Session, Depends(get_session, scope="function")]
PageNumber = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=5, le=200)]
Day = Annotated[date, AfterValidator(_plausible)]
Moment = Annotated[datetime, AfterValidator(_plausible)]
Words = Annotated[str, AfterValidator(printable)]  # text that people type: names and notes


def reply(data: Any, status_code: int = 200) -> JSONResponse:
    """JSON without a second pass through FastAPI's encoder, which is slow for large charts."""
    return JSONResponse(to_native(data), status_code=status_code)


def job_reply(job_id: int) -> JSONResponse:
    return reply({"job_id": job_id}, 202)


def page_of(frame: pd.DataFrame, page: int, size: int) -> dict[str, Any]:
    start = (page - 1) * size
    return {"rows": records(frame.iloc[start : start + size]), "total": len(frame), "page": page, "size": size,
            "pages": max(1, math.ceil(len(frame) / size))}


def search_rows(frame: pd.DataFrame, text: str, columns: list[str]) -> pd.DataFrame:
    text = text.strip()
    if not text:
        return frame
    keep = pd.Series(False, index=frame.index)
    for name in columns:
        if isinstance(frame[name].dtype, pd.CategoricalDtype):
            levels = [level for level in frame[name].cat.categories if text.lower() in str(level).lower()]
            keep |= frame[name].isin(levels)
        else:
            keep |= frame[name].astype(str).str.contains(text, case=False, regex=False)
    return frame[keep]


class ResultCache:
    """Remembers finished analytics. Imported rows never change, so an answer stays right."""

    def __init__(self, capacity: int = 80) -> None:
        self._items: OrderedDict[tuple, Any] = OrderedDict()
        self._capacity, self._lock = capacity, Lock()

    def get(self, key: tuple, compute: Callable[[], Any]) -> Any:
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        value = to_native(compute())
        with self._lock:
            self._items[key] = value
            while len(self._items) > self._capacity:
                self._items.popitem(last=False)
        return value


class Body(BaseModel):
    """What a request sends. A field with a wrong name is refused instead of being ignored."""

    model_config = ConfigDict(extra="forbid")


class ImportRequest(Body):
    mapping: dict[str, str | None]
    sheet: str | None = None
    name: Words = Field("", max_length=160)
    role: str | None = Field(None, max_length=40)
    date_order: str = "auto"
    status_values: dict[str, str] = {}
    mask_columns: list[str] | None = None
    flip_sign: bool = False

    def options(self) -> ImportOptions:
        return ImportOptions(self.date_order, self.status_values, self.mask_columns, self.flip_sign)


class RenameRequest(Body):
    name: Words = Field(min_length=1, max_length=160)
    role: str | None = Field(None, max_length=40)


class GenerateRequest(Body):
    name: Words = Field("", max_length=120)
    options: dict[str, int] = {}


@dataclass(frozen=True)
class Hooks:
    module: str
    remove_results: Callable[[Session, Dataset], None]
    report_kinds: dict[str, dict[str, Any]]
    record_search: list[str]


def upload_routes(module: str, schema: str, prefix: str = "") -> APIRouter:
    """Receiving, re-reading and checking a file. ``schema`` names the fields the file must supply."""
    router = APIRouter()

    @router.get(f"{prefix}/schema")
    def read_schema() -> JSONResponse:
        return reply(schema_payload(SCHEMAS[schema]))

    @router.post(f"{prefix}/uploads")
    def upload(db: Db, file: Annotated[UploadFile, File()], confirmed: Annotated[bool, Form()] = False) -> JSONResponse:
        if not confirmed:
            raise AppError("Confirm that the file holds synthetic or anonymised data, not real customer records.")
        return reply(imports.receive_upload(db, schema, file.filename or "", file.file), 201)

    @router.get(f"{prefix}/uploads/{{upload_id}}")
    def describe(db: Db, upload_id: str, sheet: str | None = None) -> JSONResponse:
        entry, path = imports.get_upload(db, schema, upload_id)
        return reply({"upload_id": entry.id, "filename": entry.filename, **imports.describe_file(db, schema, path, sheet)})

    @router.post(f"{prefix}/uploads/{{upload_id}}/validate")
    def validate(db: Db, upload_id: str, body: ImportRequest) -> JSONResponse:
        _, _, prepared = imports.load_and_prepare(db, schema, upload_id, body.mapping, body.options(), body.sheet)
        return reply(prepared.report)

    @router.delete(f"{prefix}/uploads/{{upload_id}}")
    def discard(db: Db, upload_id: str) -> JSONResponse:
        entry, path = imports.get_upload(db, schema, upload_id)
        path.unlink(missing_ok=True)
        db.delete(entry)
        return reply({"deleted": True})

    return router


def shared_routes(hooks: Hooks) -> APIRouter:
    module = hooks.module
    router = APIRouter()
    router.include_router(upload_routes(module, module))

    # ---------------------------------------------------------------- datasets
    @router.get("/datasets")
    def list_datasets(db: Db) -> JSONResponse:
        found = db.scalars(select(Dataset).where(Dataset.module == module).order_by(Dataset.id.desc()))
        payloads = [imports.dataset_payload(item) for item in found]
        for item in payloads:  # the full validation report is only needed on the detail page
            quality = item.pop("quality")
            item["rows_rejected"] = quality.get("rows_rejected", 0)
        return reply(payloads)

    @router.get("/datasets/{dataset_id}")
    def read_dataset(db: Db, dataset_id: int) -> JSONResponse:
        return reply(imports.dataset_payload(imports.get_dataset(db, module, dataset_id)))

    @router.patch("/datasets/{dataset_id}")
    def rename_dataset(db: Db, dataset_id: int, body: RenameRequest) -> JSONResponse:
        dataset = imports.get_dataset(db, module, dataset_id)
        dataset.name = body.name.strip() or dataset.name
        if body.role is not None:
            dataset.role = body.role or None
        return reply(imports.dataset_payload(dataset))

    @router.delete("/datasets/{dataset_id}")
    def remove_dataset(db: Db, dataset_id: int) -> JSONResponse:
        dataset = imports.get_dataset(db, module, dataset_id)
        hooks.remove_results(db, dataset)
        log_activity(db, module, "dataset_deleted", f"Deleted {dataset.name}", dataset_id=dataset.id, rows=dataset.row_count)
        delete_dataset(db, dataset)
        return reply({"deleted": True})

    @router.get("/datasets/{dataset_id}/records")
    def read_records(db: Db, dataset_id: int, page: PageNumber = 1, size: PageSize = 25, search: str = "") -> JSONResponse:
        imports.get_dataset(db, module, dataset_id)
        frame = search_rows(frames.get(module, dataset_id), search, hooks.record_search)
        if module == "recon":
            frame = frame.assign(amount=frame["amount_minor"] / 100).drop(columns=["amount_minor", "ref_norm", "truth_id"])
        return reply(page_of(frame, page, size))

    @router.post("/uploads/{upload_id}/import")
    def import_file(db: Db, upload_id: str, body: ImportRequest) -> JSONResponse:
        dataset = imports.import_upload(db, module, upload_id, body.mapping, body.options(), body.sheet, body.name, body.role)
        return reply(imports.dataset_payload(dataset), 201)

    # ---------------------------------------------------------------- synthetic data
    @router.get("/samples")
    def list_samples() -> JSONResponse:
        return reply({"files": sample_service.list_samples(module), "options": sample_service.generator_payload(module)})

    @router.get("/samples/{name}")
    def download_sample(name: str) -> FileResponse:
        return FileResponse(sample_service.sample_path(module, name), filename=name)

    @router.post("/samples/import")
    def import_samples() -> JSONResponse:
        return job_reply(runner.submit(module, "import", "Importing the sample data",
                                       lambda progress: {"dataset_ids": sample_service.import_samples(module, progress)}))

    @router.post("/generate")
    def generate(body: GenerateRequest) -> JSONResponse:
        options = sample_service.check_options(module, body.options)
        return job_reply(runner.submit(
            module, "generate", "Generating synthetic data",
            lambda progress: {"dataset_ids": sample_service.generate(module, options, body.name, progress)}))

    # ---------------------------------------------------------------- models
    @router.get("/models")
    def list_models(db: Db) -> JSONResponse:
        return reply([registry.model_payload(model) for model in registry.list_models(db, module)])

    @router.get("/models/{model_id}")
    def read_model(db: Db, model_id: int) -> JSONResponse:
        return reply(registry.model_payload(registry.get_model(db, module, model_id), details=True))

    @router.post("/models/{model_id}/activate")
    def activate_model(db: Db, model_id: int) -> JSONResponse:
        model = registry.activate(db, module, model_id)
        log_activity(db, module, "model_activated", f"{model.name} is now in use", model_id=model.id)
        return reply(registry.model_payload(model))

    @router.delete("/models/{model_id}")
    def delete_model(db: Db, model_id: int) -> JSONResponse:
        model = registry.get_model(db, module, model_id)
        log_activity(db, module, "model_deleted", f"Deleted model {model.name}", model_id=model.id)
        registry.delete_model(db, model)
        return reply({"deleted": True})

    # ---------------------------------------------------------------- reports
    @router.get("/reports")
    def list_reports(db: Db) -> JSONResponse:
        return reply({"kinds": [{"kind": name, **{key: info[key] for key in ("label", "description", "formats")}}
                                for name, info in hooks.report_kinds.items()],
                      "reports": reports.list_reports(db, module)})

    @router.get("/reports/{report_id}/download")
    def download_report(db: Db, report_id: int) -> FileResponse:
        entry, path = reports.get_report(db, module, report_id)
        if not Path(path).is_file():
            raise AppError("The report file is no longer on disk. Create the report again.", 410)
        return FileResponse(path, media_type=reports.FORMATS[entry.format], filename=entry.filename)

    @router.delete("/reports/{report_id}")
    def delete_report(db: Db, report_id: int) -> JSONResponse:
        reports.delete_report(db, module, report_id)
        return reply({"deleted": True})

    return router


def purge_old_uploads(db: Session, older_than: Any) -> int:
    """Remove files that were uploaded but never imported."""
    from backend.config import get_settings

    stale = db.scalars(select(Upload).where(Upload.status == "pending", Upload.created_at < older_than)).all()
    for entry in stale:
        (get_settings().upload_dir / entry.path).unlink(missing_ok=True)
        db.delete(entry)
    return len(stale)
