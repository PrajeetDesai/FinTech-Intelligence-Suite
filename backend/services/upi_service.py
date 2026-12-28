"""UPI workflows: training, anomaly runs and predictions, each stored in the database."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.database.models import Dataset, PredictionLog, UpiAnomaly, UpiAnomalyRun
from backend.database.repository import frames, log_activity
from backend.database.session import insert_rows, session_scope
from backend.errors import AppError, NotFound
from backend.formatting import rupees
from backend.ml_models import registry
from backend.ml_models.upi import anomaly_model, failure_model
from backend.preprocessing import pipeline
from backend.preprocessing.service import get_dataset, load_and_prepare
from backend.serialize import records, to_native

Progress = Callable[[float, str], None]
MODULE = "upi"


def train(dataset_id: int, algorithms: list[str], progress: Progress) -> dict[str, Any]:
    with session_scope() as session:
        dataset = get_dataset(session, MODULE, dataset_id)
    results = failure_model.train_models(frames.get(MODULE, dataset_id), algorithms, progress)
    best = max(results, key=lambda item: item["selection"])  # never by the test, which must stay a fair check
    with session_scope() as session:
        saved = {}
        for item in results:
            model = registry.save_model(
                session, module=MODULE, dataset_id=dataset_id, batch=item["batch"], algorithm=item["algorithm"],
                name=item["name"], bundle=item["bundle"], params=item["params"], metrics=item["metrics"],
                details=item["details"])
            saved[item["algorithm"]] = model.id
        registry.activate(session, MODULE, saved[best["algorithm"]])
        log_activity(session, MODULE, "model_trained", f"Trained {len(results)} failure model(s) on {dataset.name}",
                     dataset_id=dataset_id, best=best["name"], roc_auc=round(float(best["metrics"]["roc_auc"]), 4))
    return {"model_ids": saved, "best_model_id": saved[best["algorithm"]], "best": best["name"]}


def detect_anomalies(dataset_id: int, share: float, progress: Progress) -> dict[str, Any]:
    with session_scope() as session:
        dataset = get_dataset(session, MODULE, dataset_id)
    flagged, summary = anomaly_model.detect(frames.get(MODULE, dataset_id), share, progress)
    with session_scope() as session:
        run = UpiAnomalyRun(dataset_id=dataset_id, params={"share": share}, summary=to_native(summary))
        session.add(run)
        session.flush()
        insert_rows(session, UpiAnomaly, (
            {"run_id": run.id, "transaction_id": int(row.id), "score": float(row.score), "category": row.category,
             "reasons": list(row.reasons)}
            for row in flagged.itertuples(index=False)))
        log_activity(session, MODULE, "anomaly_run", f"Checked {len(frames.get(MODULE, dataset_id)):,} payments in {dataset.name}",
                     dataset_id=dataset_id, run_id=run.id, flagged=len(flagged))
        return {"run_id": run.id, "flagged": len(flagged)}


def latest_anomaly_run(session: Session, dataset_id: int) -> UpiAnomalyRun | None:
    return session.scalars(select(UpiAnomalyRun).where(UpiAnomalyRun.dataset_id == dataset_id)
                           .order_by(UpiAnomalyRun.id.desc()).limit(1)).first()


def anomaly_frame(session: Session, run: UpiAnomalyRun) -> pd.DataFrame:
    """Flagged payments joined with their transaction details."""
    rows = session.execute(select(UpiAnomaly.transaction_id, UpiAnomaly.score, UpiAnomaly.category, UpiAnomaly.reasons)
                           .where(UpiAnomaly.run_id == run.id)).all()
    flagged = pd.DataFrame(rows, columns=["id", "score", "category", "reasons"])
    merged = flagged.merge(frames.get(MODULE, run.dataset_id), on="id", how="left")
    return merged.sort_values("score", ascending=False, kind="stable").reset_index(drop=True)


def _choose_model(session: Session, model_id: int | None):
    model = registry.get_model(session, MODULE, model_id) if model_id else registry.active_model(session, MODULE)
    if model is None:
        raise NotFound("No model has been trained yet. Train one first.")
    return model


def predict_payment(session: Session, dataset_id: int, payment: dict[str, Any], model_id: int | None) -> dict[str, Any]:
    get_dataset(session, MODULE, dataset_id)
    model = _choose_model(session, model_id)
    result = to_native(failure_model.score_payment(registry.load_bundle(model), frames.get(MODULE, dataset_id), payment))
    result.update(model_id=model.id, model_name=model.name)
    entry = PredictionLog(module=MODULE, model_id=model.id, kind="single", row_count=1, request=to_native(payment),
                          result={key: result[key] for key in ("probability", "flagged", "threshold")})
    session.add(entry)
    log_activity(session, MODULE, "prediction", f"Predicted one payment of {rupees(payment['amount'])}",
                 probability=round(result["probability"], 4), model=model.name)
    session.flush()
    return {"prediction_id": entry.id, **result}


def score_upload(session: Session, dataset_id: int, upload_id: str, mapping: dict[str, str | None],
                 options: pipeline.ImportOptions, sheet: str | None, model_id: int | None) -> dict[str, Any]:
    """Score every payment in an uploaded file. The file itself is not added to the dataset list."""
    get_dataset(session, MODULE, dataset_id)
    model = _choose_model(session, model_id)
    upload, path, prepared = load_and_prepare(session, "upi_scoring", upload_id, mapping, options, sheet)
    if prepared.frame.empty:
        raise AppError("No usable rows are left after validation. Check the column mapping.")
    scored = failure_model.score_batch(registry.load_bundle(model), frames.get(MODULE, dataset_id), prepared.frame)
    keep = [name for name in ("txn_id", "timestamp", "amount", "payer_bank", "payee_bank", "psp_app", "txn_type", "status",
                              "failure_probability", "predicted_status") if scored[name].notna().any()]
    table = scored[keep].sort_values("failure_probability", ascending=False, kind="stable").reset_index(drop=True)
    marked = table["predicted_status"] == failure_model.AT_RISK

    from backend.reports.service import store_table

    report = store_table(session, MODULE, dataset_id, table, title=f"Scored payments from {upload.filename}",
                         kind="scored", fmt="csv", params={"model_id": model.id, "source": upload.filename})
    summary = {
        "rows": len(table), "rejected": prepared.report["rows_rejected"], "at_risk": int(marked.sum()),
        "average_probability": float(table["failure_probability"].mean()),
        "value_at_risk": float(table.loc[marked, "amount"].sum()),
        "histogram": [int(count) for count in pd.cut(table["failure_probability"], [i / 10 for i in range(11)],
                                                     include_lowest=True).value_counts(sort=False)],
    }
    session.add(PredictionLog(module=MODULE, model_id=model.id, kind="batch", row_count=len(table),
                              request={"file": upload.filename}, result=to_native({**summary, "report_id": report.id})))
    log_activity(session, MODULE, "batch_prediction", f"Scored {len(table):,} payments from {upload.filename}",
                 at_risk=int(marked.sum()), report_id=report.id)
    upload.status = "scored"
    Path(path).unlink(missing_ok=True)
    return to_native({"summary": summary, "rows": records(table.head(100)), "report_id": report.id,
                      "model_name": model.name, "threshold": model.metrics["threshold"], "issues": prepared.report["issues"]})


def remove_results(session: Session, dataset: Dataset) -> None:
    """Delete everything derived from a dataset before the dataset itself goes."""
    runs = select(UpiAnomalyRun.id).where(UpiAnomalyRun.dataset_id == dataset.id)
    session.execute(delete(UpiAnomaly).where(UpiAnomaly.run_id.in_(runs)))
    session.execute(delete(UpiAnomalyRun).where(UpiAnomalyRun.dataset_id == dataset.id))
