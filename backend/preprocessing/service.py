"""Receives files, remembers column mappings and stores clean datasets in the database."""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, BinaryIO

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database.models import Dataset, MappingTemplate, Upload
from backend.database.repository import TRANSACTION_TABLES, log_activity
from backend.database.session import bulk_insert
from backend.errors import AppError, NotFound
from backend.preprocessing import column_mapping, file_loader, pipeline, privacy
from backend.preprocessing.schemas import SCHEMAS, Schema
from backend.serialize import records, utc_iso

MODULE_NAMES = {"upi": "UPI", "aml": "AML", "recon": "Reconciliation"}


def receive_upload(session: Session, module: str, filename: str, stream: BinaryIO) -> dict[str, Any]:
    """Save the file, then return its columns with a suggested mapping."""
    settings = get_settings()
    suffix = file_loader.check_filename(filename)
    upload_id = str(uuid.uuid4())
    path = settings.upload_dir / f"{upload_id}{suffix}"
    _save_limited(stream, path, settings.max_upload_bytes)
    display_name = file_loader.safe_display_name(filename)
    try:
        payload = describe_file(session, module, path, None)
    except AppError:
        path.unlink(missing_ok=True)
        raise
    session.add(Upload(id=upload_id, module=module, filename=display_name, path=path.name))
    return {"upload_id": upload_id, "filename": display_name, **payload}


def _save_limited(stream: BinaryIO, path: Path, limit: int) -> None:
    written = 0
    with path.open("wb") as target:
        while chunk := stream.read(1024 * 1024):
            written += len(chunk)
            if written > limit:
                target.close()
                path.unlink(missing_ok=True)
                raise AppError(f"The file is larger than the {limit // (1024 * 1024)} MB limit.", 413)
            target.write(chunk)
    if written == 0:
        path.unlink(missing_ok=True)
        raise AppError("The file is empty.")


def describe_file(session: Session, module: str, path: Path, sheet: str | None) -> dict[str, Any]:
    schema = SCHEMAS[module]
    sheets = file_loader.sheet_names(path)
    if sheet and sheet not in sheets:
        raise AppError(f"The workbook has no sheet named {sheet!r}.")
    sheet = sheet or _table_sheet(path, sheets, schema)
    head = file_loader.read_table(path, sheet, max_rows=400)
    mapping, confidence = column_mapping.suggest_mapping(head, schema)
    remembered = _find_template(session, module, list(head.columns))
    if remembered:
        mapping.update({name: column for name, column in remembered.items() if name in mapping})
    return {
        "sheets": sheets,
        "sheet": sheet or (sheets[0] if sheets else None),
        "header_row": head.attrs["header_row"],
        "columns": list(head.columns),
        "samples": {
            column: [str(value) for value in head[column].dropna().astype(str).loc[lambda s: s.str.strip() != ""].head(3)]
            for column in head.columns
        },
        "preview": records(head.head(5)),
        "mapping": mapping,
        "confidence": confidence,
        "remembered": bool(remembered),
        "privacy": privacy.scan(head),
    }


def _table_sheet(path: Path, sheets: list[str], schema: Schema) -> str | None:
    """The sheet to read when none is named."""
    return file_loader.best_sheet(path, lambda frame: _fields_found(frame, schema)) if len(sheets) > 1 else None


def _fields_found(frame: pd.DataFrame, schema: Schema) -> int:
    """How well a sheet fits: needed fields first, then the optional ones."""
    mapping, _ = column_mapping.suggest_mapping(frame, schema)
    return sum(100 if item.required else 1 for item in schema.fields if mapping[item.name])


def _find_template(session: Session, module: str, columns: list[str]) -> dict[str, str | None] | None:
    template = session.scalars(
        select(MappingTemplate).where(MappingTemplate.module == module,
                                      MappingTemplate.signature == column_mapping.header_signature(columns))
    ).first()
    if template and all(column in columns for column in template.mapping.values() if column):
        return template.mapping
    return None


def get_upload(session: Session, module: str, upload_id: str) -> tuple[Upload, Path]:
    upload = session.get(Upload, upload_id)
    if upload is None or upload.module != module:
        raise NotFound("That upload was not found. Choose the file again.")
    path = get_settings().upload_dir / upload.path
    if upload.status != "pending" or not path.is_file():
        raise NotFound("That upload was already imported or removed. Choose the file again.")
    return upload, path


def load_and_prepare(session: Session, module: str, upload_id: str, mapping: dict[str, str | None],
                     options: pipeline.ImportOptions, sheet: str | None) -> tuple[Upload, Path, pipeline.Prepared]:
    upload, path = get_upload(session, module, upload_id)
    limit = get_settings().max_rows
    sheet = sheet or _table_sheet(path, file_loader.sheet_names(path), SCHEMAS[module])
    raw = file_loader.read_table(path, sheet, max_rows=limit + 1)
    if len(raw) > limit:
        raise AppError(f"The file has more than {limit:,} rows. Split it into smaller files.")
    return upload, path, pipeline.prepare(module, raw, mapping, options)


def import_upload(session: Session, module: str, upload_id: str, mapping: dict[str, str | None],
                  options: pipeline.ImportOptions, sheet: str | None, name: str, role: str | None) -> Dataset:
    upload, path, prepared = load_and_prepare(session, module, upload_id, mapping, options, sheet)
    if not prepared.report["can_import"]:
        raise AppError("No usable rows are left after validation. Check the column mapping.")
    dataset = store_dataset(session, module, prepared, name=name or Path(upload.filename).stem,
                            origin="upload", mapping=mapping, source_file=upload.filename, role=role)
    _remember_mapping(session, module, prepared.source_columns, mapping)
    upload.status = "imported"
    path.unlink(missing_ok=True)  # the clean rows are in the database; do not keep the raw file
    return dataset


def store_dataset(session: Session, module: str, prepared: pipeline.Prepared, *, name: str, origin: str,
                  mapping: dict[str, str | None], source_file: str | None, role: str | None = None) -> Dataset:
    frame = prepared.frame
    times = frame["txn_date"] if module == "recon" else frame["timestamp"]
    dataset = Dataset(
        module=module, name=name.strip()[:160] or "Untitled", origin=origin, role=role, source_file=source_file,
        row_count=len(frame), period_start=times.min().to_pydatetime(), period_end=times.max().to_pydatetime(),
        mapping=mapping, quality={key: value for key, value in prepared.report.items() if key != "preview"},
    )
    session.add(dataset)
    session.flush()

    table = TRANSACTION_TABLES[module]
    columns = [column.name for column in table.__table__.columns if column.name not in {"id", "dataset_id"}]
    rows = frame.reindex(columns=columns)
    rows.insert(0, "dataset_id", dataset.id)
    time_column = "txn_date" if module == "recon" else "timestamp"
    rows[time_column] = _python_times(rows[time_column], date_only=module == "recon")
    bulk_insert(session, table, rows)
    log_activity(session, module, "dataset_imported", f"Imported {dataset.name}",
                 dataset_id=dataset.id, rows=len(frame), rejected=prepared.report["rows_rejected"], origin=origin)
    return dataset


def _python_times(series: pd.Series, date_only: bool) -> pd.Series:
    values = [stamp.date() if date_only else stamp.to_pydatetime() for stamp in series]
    return pd.Series(values, index=series.index, dtype=object)


def _remember_mapping(session: Session, module: str, columns: list[str],
                      mapping: dict[str, str | None]) -> None:
    signature = column_mapping.header_signature(columns)
    template = session.scalars(select(MappingTemplate).where(
        MappingTemplate.module == module, MappingTemplate.signature == signature)).first()
    if template:
        template.mapping = mapping
    else:
        session.add(MappingTemplate(module=module, signature=signature, mapping=mapping))


def dataset_payload(dataset: Dataset) -> dict[str, Any]:
    return {
        "id": dataset.id,
        "module": dataset.module,
        "name": dataset.name,
        "origin": dataset.origin,
        "role": dataset.role,
        "source_file": dataset.source_file,
        "row_count": dataset.row_count,
        "period_start": dataset.period_start.isoformat() if dataset.period_start else None,
        "period_end": dataset.period_end.isoformat() if dataset.period_end else None,
        "mapping": dataset.mapping,
        "quality": dataset.quality,
        "created_at": utc_iso(dataset.created_at),
    }


def get_dataset(session: Session, module: str, dataset_id: int) -> Dataset:
    dataset = session.get(Dataset, dataset_id)
    if dataset is None or dataset.module != module:
        raise NotFound(f"{MODULE_NAMES[module]} dataset {dataset_id} was not found.")
    return dataset
