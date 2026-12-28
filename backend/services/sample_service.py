"""Synthetic data: importing the bundled sample files and generating new datasets on request.

Everything passes through the same mapping, validation and import steps as an uploaded file.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import func, select

from backend.config import get_settings
from backend.database.models import Activity
from backend.database.repository import count_datasets
from backend.database.session import session_scope
from backend.errors import AppError, NotFound
from backend.jobs import runner
from backend.preprocessing import column_mapping, file_loader, pipeline
from backend.preprocessing.schemas import SCHEMAS
from backend.preprocessing.service import store_dataset
from datasets.generate import SAMPLE_FILES

Progress = Callable[[float, str], None]

# name: (label, smallest, largest, default)
GENERATOR_OPTIONS: dict[str, dict[str, tuple[str, int, int, int]]] = {
    "upi": {"rows": ("Payments", 2_000, 100_000, 15_000), "days": ("Days", 10, 180, 30), "seed": ("Seed", 1, 999_999, 7)},
    "aml": {"rows": ("Transfers", 2_000, 40_000, 6_000), "accounts": ("Accounts", 200, 3_000, 600),
            "days": ("Days", 30, 365, 90), "seed": ("Seed", 1, 999_999, 7)},
    "recon": {"events": ("Payments", 200, 10_000, 800), "days": ("Days", 10, 180, 45), "seed": ("Seed", 1, 999_999, 7)},
}
_ROLE_NAMES = {"bank": "Bank statement", "ledger": "Company ledger", "gateway": "Payment gateway"}


def generator_payload(module: str) -> list[dict[str, Any]]:
    return [{"name": name, "label": label, "min": low, "max": high, "default": default}
            for name, (label, low, high, default) in GENERATOR_OPTIONS[module].items()]


def sample_path(module: str, name: str) -> Path:
    """Only names from the fixed list are accepted, so the path cannot leave the samples folder."""
    if name not in {item["file"] for item in SAMPLE_FILES[module]}:
        raise NotFound(f"There is no sample file named {name!r}.")
    path = get_settings().sample_dir / name
    if not path.is_file():
        raise NotFound("The sample file is missing. Run: python -m datasets.generate")
    return path


def list_samples(module: str) -> list[dict[str, Any]]:
    folder = get_settings().sample_dir
    return [{**item, "size_bytes": (folder / item["file"]).stat().st_size, "available": True}
            if (folder / item["file"]).is_file() else {**item, "size_bytes": 0, "available": False}
            for item in SAMPLE_FILES[module]]


def _store(module: str, raw: pd.DataFrame, name: str, role: str | None, source: str | None) -> int:
    mapping, _ = column_mapping.suggest_mapping(raw, SCHEMAS[module])
    prepared = pipeline.prepare(module, raw, mapping)
    with session_scope() as session:
        return store_dataset(session, module, prepared, name=name, origin="synthetic", mapping=mapping,
                             source_file=source, role=role).id


def import_samples(module: str, progress: Progress) -> list[int]:
    ids = []
    files = SAMPLE_FILES[module]
    for number, item in enumerate(files):
        progress(number / len(files), f"Importing: {item['title']}")
        raw = file_loader.read_table(sample_path(module, item["file"]))
        ids.append(_store(module, raw, item["title"], item.get("role"), item["file"]))
    return ids


def check_options(module: str, options: dict[str, Any]) -> dict[str, int]:
    allowed = GENERATOR_OPTIONS[module]
    chosen = {name: default for name, (_, _, _, default) in allowed.items()}
    for name, value in options.items():
        if name not in allowed:
            raise AppError(f"Unknown option {name!r}.")
        label, low, high, _ = allowed[name]
        if not isinstance(value, int) or not low <= value <= high:
            raise AppError(f"{label} must be a whole number between {low:,} and {high:,}.")
        chosen[name] = value
    return chosen


def generate(module: str, options: dict[str, int], name: str, progress: Progress) -> list[int]:
    progress(0.05, "Generating synthetic records")
    title = name.strip()[:120] or f"Synthetic {'payments' if module == 'upi' else 'transfers' if module == 'aml' else 'files'} (seed {options['seed']})"
    files: dict[str | None, pd.DataFrame]
    if module == "upi":
        from datasets.generators.upi import generate_upi

        files = {None: generate_upi(**options)}
    elif module == "aml":
        from datasets.generators.aml import generate_aml

        files = {None: generate_aml(**options)}
    else:
        from datasets.generators.reconciliation import generate_reconciliation

        files = dict(generate_reconciliation(**options))
    ids = []
    for number, (role, frame) in enumerate(files.items()):
        progress(0.5 + 0.5 * number / len(files), "Checking and saving the records")
        raw = frame.astype(object).where(frame.notna(), None)
        ids.append(_store(module, raw, f"{_ROLE_NAMES[role]}, {title}" if role else title, role, None))
    return ids


def first_run(module: str, progress: Progress) -> dict[str, Any]:
    """Fill an empty project with sample data and real results, so every page has something to show."""
    ids = import_samples(module, lambda share, text: progress(0.3 * share, text))
    step = lambda low, high: (lambda share, text: progress(low + (high - low) * share, text))  # noqa: E731
    if module == "upi":
        from backend.services import upi_service

        upi_service.detect_anomalies(ids[0], 0.01, step(0.3, 0.5))
        upi_service.train(ids[0], ["xgboost", "random_forest", "logistic_regression"], step(0.5, 1.0))
    elif module == "aml":
        from backend.services import aml_service

        aml_service.train(ids[0], ["random_forest", "xgboost", "logistic_regression"], step(0.3, 0.7))
        aml_service.analyse(ids[0], None, True, step(0.7, 1.0))
    else:
        from backend.services import recon_service

        recon_service.run(ids, None, "Sample files", step(0.3, 0.6))
        recon_service.train_matcher(step(0.6, 1.0))
    return {"dataset_ids": ids}


def seed_empty_projects() -> None:
    """Runs at start-up. A project that has ever held data is left alone, even when it is empty now."""
    settings = get_settings()
    if not settings.seed_demo:
        return
    for module in settings.modules:
        with session_scope() as session:
            used_before = count_datasets(session, module) or session.scalar(
                select(func.count()).select_from(Activity).where(Activity.module == module))
        if not used_before:
            runner.submit(module, "first_run", "Preparing the sample data",
                          lambda progress, module=module: first_run(module, progress))
