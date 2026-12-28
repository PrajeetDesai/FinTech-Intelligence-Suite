"""Saves trained models to disk, records them in the database and loads them back."""
from __future__ import annotations

import threading
import uuid
from collections import OrderedDict
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database.models import TrainedModel
from backend.errors import NotFound
from backend.serialize import to_native, utc_iso

_loaded: OrderedDict[int, Any] = OrderedDict()
_lock = threading.Lock()


def save_model(session: Session, *, module: str, dataset_id: int | None, batch: str, algorithm: str, name: str,
               bundle: dict[str, Any], params: dict, metrics: dict, details: dict) -> TrainedModel:
    import joblib

    filename = f"{module}_{algorithm}_{uuid.uuid4().hex[:10]}.joblib"
    joblib.dump(bundle, get_settings().model_dir / filename, compress=3)
    model = TrainedModel(module=module, dataset_id=dataset_id, batch=batch, algorithm=algorithm, name=name,
                         params=to_native(params), metrics=to_native(metrics), details=to_native(details),
                         artifact_path=filename)
    session.add(model)
    session.flush()
    return model


def activate(session: Session, module: str, model_id: int) -> TrainedModel:
    model = get_model(session, module, model_id)
    session.execute(update(TrainedModel).where(TrainedModel.module == module).values(is_active=False))
    model.is_active = True
    session.flush()
    return model


def get_model(session: Session, module: str, model_id: int) -> TrainedModel:
    model = session.get(TrainedModel, model_id)
    if model is None or model.module != module:
        raise NotFound(f"Model {model_id} was not found.")
    return model


def active_model(session: Session, module: str) -> TrainedModel | None:
    return session.scalars(
        select(TrainedModel).where(TrainedModel.module == module, TrainedModel.is_active.is_(True))
        .order_by(TrainedModel.id.desc())
    ).first()


def list_models(session: Session, module: str) -> list[TrainedModel]:
    return list(session.scalars(
        select(TrainedModel).where(TrainedModel.module == module).order_by(TrainedModel.id.desc())))


def load_bundle(model: TrainedModel) -> dict[str, Any]:
    """Only files written by save_model are ever opened: the name comes from the database."""
    import joblib

    with _lock:
        if model.id in _loaded:
            _loaded.move_to_end(model.id)
            return _loaded[model.id]
    path = get_settings().model_dir / model.artifact_path
    if not path.is_file():
        raise NotFound("The saved model file is missing. Train the models again.")
    bundle = joblib.load(path)
    with _lock:
        _loaded[model.id] = bundle
        while len(_loaded) > 3:
            _loaded.popitem(last=False)
    return bundle


def delete_model(session: Session, model: TrainedModel) -> None:
    (get_settings().model_dir / model.artifact_path).unlink(missing_ok=True)
    with _lock:
        _loaded.pop(model.id, None)
    session.delete(model)


def model_payload(model: TrainedModel, details: bool = False) -> dict[str, Any]:
    payload = {
        "id": model.id,
        "algorithm": model.algorithm,
        "name": model.name,
        "batch": model.batch,
        "dataset_id": model.dataset_id,
        "is_active": model.is_active,
        "metrics": model.metrics,
        "params": model.params,
        "created_at": utc_iso(model.created_at),
    }
    if details:
        payload["details"] = model.details
    return payload
