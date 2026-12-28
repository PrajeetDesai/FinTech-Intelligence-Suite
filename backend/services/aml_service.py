"""AML workflows: graph analysis, model training and human review of alerts."""
from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.database.models import AmlAccountScore, AmlAlert, AmlAnalysis, AmlNote, Dataset, TrainedModel
from backend.database.repository import frames, log_activity
from backend.database.session import insert_rows, session_scope
from backend.errors import AppError, NotFound
from backend.graph_analytics.analysis import run_analysis
from backend.graph_analytics.builder import AmlConfig, TransferBook
from backend.graph_analytics.features import LABELS, account_features, readable
from backend.graph_analytics.guidance import STATUSES
from backend.ml_models import registry
from backend.ml_models.aml import account_model
from backend.preprocessing.service import get_dataset
from backend.serialize import to_native

Progress = Callable[[float, str], None]
MODULE = "aml"


def train(dataset_id: int, algorithms: list[str], progress: Progress) -> dict[str, Any]:
    with session_scope() as session:
        dataset = get_dataset(session, MODULE, dataset_id)
    frame = frames.get(MODULE, dataset_id)
    labels = account_model.account_labels(frame)
    if labels is None:
        raise AppError("This dataset has no label column, so there is nothing to learn from. "
                       "Pattern rules and outlier scores still work without labels.")
    progress(0.05, "Measuring each account's place in the network")
    features = account_features(TransferBook(frame), AmlConfig())
    results = account_model.train_models(features, labels, algorithms, lambda f, m: progress(0.25 + 0.7 * f, m),
                                         account_model.linked_groups(frame, features.index))
    best = max(results, key=lambda item: item["selection"])
    with session_scope() as session:
        saved = {}
        for item in results:
            bundle = {**item["bundle"], "trained_on": dataset_id, "held_out": item["held_out"].to_dict()}
            model = registry.save_model(
                session, module=MODULE, dataset_id=dataset_id, batch=item["batch"], algorithm=item["algorithm"],
                name=item["name"], bundle=bundle, params=item["params"], metrics=item["metrics"], details=item["details"])
            saved[item["algorithm"]] = model.id
        registry.activate(session, MODULE, saved[best["algorithm"]])
        log_activity(session, MODULE, "model_trained", f"Trained {len(results)} account model(s) on {dataset.name}",
                     dataset_id=dataset_id, best=best["name"], roc_auc=round(float(best["metrics"]["roc_auc"]), 4))
    return {"model_ids": saved, "best_model_id": saved[best["algorithm"]], "best": best["name"]}


def _scores_from_model(dataset_id: int, use_model: bool) -> tuple[Any, dict[str, Any] | None]:
    """Choose fair scores: accounts used in training get their cross-validated score instead."""
    if not use_model:
        return None, None
    with session_scope() as session:
        model = registry.active_model(session, MODULE)
        if model is None:
            return None, None
        info = {"model_id": model.id, "name": model.name, "same_dataset": model.dataset_id == dataset_id}
        bundle = registry.load_bundle(model)
    if bundle["trained_on"] == dataset_id:
        return pd.Series(bundle["held_out"]), info
    return lambda features: account_model.model_scores(bundle, features), info


def analyse(dataset_id: int, config_values: dict[str, Any] | None, use_model: bool, progress: Progress) -> dict[str, Any]:
    config = AmlConfig.from_dict(config_values)
    with session_scope() as session:
        dataset = get_dataset(session, MODULE, dataset_id)
    scores, model_info = _scores_from_model(dataset_id, use_model)
    result = run_analysis(frames.get(MODULE, dataset_id), config, progress, scores)
    with session_scope() as session:
        analysis = AmlAnalysis(dataset_id=dataset_id, config=config.to_dict(),
                               summary=to_native({**result.summary, "model": model_info}))
        session.add(analysis)
        session.flush()
        insert_rows(session, AmlAccountScore, (
            to_native({
                "analysis_id": analysis.id, "account": name, "risk_score": row["risk_score"], "band": row["band"],
                "pattern_score": row["pattern_score"], "anomaly_score": row["anomaly_score"],
                "model_score": None if pd.isna(row["model_score"]) else row["model_score"],
                "community": row["community"], "features": result.features.loc[name].to_dict(), "reasons": row["reasons"]})
            for name, row in result.accounts.iterrows()))
        for alert in result.alerts:
            session.add(AmlAlert(
                analysis_id=analysis.id, code=alert["code"], pattern=alert["pattern"], severity=alert["severity"],
                score=alert["score"], title=alert["title"], explanation=alert["explanation"], accounts=alert["accounts"],
                transaction_ids=alert["transaction_ids"], metrics=to_native(alert["metrics"]), amount=alert["amount"],
                first_seen=alert["first_seen"].to_pydatetime(), last_seen=alert["last_seen"].to_pydatetime()))
        log_activity(session, MODULE, "analysis", f"Analysed {result.summary['accounts']:,} accounts in {dataset.name}",
                     dataset_id=dataset_id, analysis_id=analysis.id, alerts=len(result.alerts))
        return {"analysis_id": analysis.id, "alerts": len(result.alerts)}


def latest_analysis(session: Session, dataset_id: int) -> AmlAnalysis | None:
    return session.scalars(select(AmlAnalysis).where(AmlAnalysis.dataset_id == dataset_id)
                           .order_by(AmlAnalysis.id.desc()).limit(1)).first()


def get_analysis(session: Session, analysis_id: int) -> AmlAnalysis:
    analysis = session.get(AmlAnalysis, analysis_id)
    if analysis is None:
        raise NotFound(f"Analysis {analysis_id} was not found.")
    return analysis


def score_table(session: Session, analysis_id: int) -> pd.DataFrame:
    rows = session.execute(
        select(AmlAccountScore.account, AmlAccountScore.risk_score, AmlAccountScore.band, AmlAccountScore.pattern_score,
               AmlAccountScore.anomaly_score, AmlAccountScore.model_score, AmlAccountScore.community)
        .where(AmlAccountScore.analysis_id == analysis_id)).all()
    return pd.DataFrame(rows, columns=["account", "risk_score", "band", "pattern_score", "anomaly_score", "model_score",
                                       "community"]).set_index("account")


def account_rows(session: Session, analysis_id: int) -> pd.DataFrame:
    """Every account with its score parts and reasons, highest score first."""
    names = ("account", "risk_score", "band", "pattern_score", "anomaly_score", "model_score", "community", "reasons")
    rows = session.execute(select(*(getattr(AmlAccountScore, name) for name in names))
                           .where(AmlAccountScore.analysis_id == analysis_id)
                           .order_by(AmlAccountScore.risk_score.desc(), AmlAccountScore.account)).all()
    return pd.DataFrame(rows, columns=list(names))


@lru_cache(maxsize=4)
def _measures(analysis_id: int) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, float]]:
    """Every account's measures, their ranks and the risk scores. A finished analysis never changes, so they stay valid."""
    with session_scope() as session:
        rows = session.execute(select(AmlAccountScore.account, AmlAccountScore.features, AmlAccountScore.risk_score)
                               .where(AmlAccountScore.analysis_id == analysis_id)).all()
    table = pd.DataFrame([row.features for row in rows], index=[row.account for row in rows])
    return table, table.rank(pct=True, method="average"), {row.account: row.risk_score for row in rows}


def _model_drivers(session: Session, analysis: AmlAnalysis, table: pd.DataFrame, account: str) -> list[dict[str, Any]]:
    """What moved the trained model's answer. Empty when no model was used or it has been deleted since."""
    used = analysis.summary.get("model")
    model = session.get(TrainedModel, used["model_id"]) if used else None
    if model is None:
        return []
    try:
        return account_model.drivers(registry.load_bundle(model), table, account)
    except NotFound:
        return []


def account_detail(session: Session, analysis: AmlAnalysis, account: str) -> dict[str, Any]:
    """Everything the account page shows: score parts, reasons, flows, contacts and its rank on each measure."""
    table, ranks, risk = _measures(analysis.id)
    if account not in table.index:
        raise NotFound(f"Account {account} is not in this analysis.")
    score = session.scalars(select(AmlAccountScore).where(AmlAccountScore.analysis_id == analysis.id,
                                                          AmlAccountScore.account == account)).one()
    rank = ranks.loc[account]
    frame = frames.get(MODULE, analysis.dataset_id)
    sent, received = frame[frame["from_account"] == account], frame[frame["to_account"] == account]
    weeks = pd.date_range(frame["timestamp"].min().normalize(), frame["timestamp"].max(), freq="7D")

    def weekly(part: pd.DataFrame) -> list[float]:
        position = ((part["timestamp"] - weeks[0]) // pd.Timedelta(days=7)).to_numpy()
        return np.bincount(position, weights=part["amount"], minlength=len(weeks)).round(2).tolist()

    contacts = pd.concat([
        sent.groupby("to_account")["amount"].agg(sent_count="size", sent_total="sum"),
        received.groupby("from_account")["amount"].agg(received_count="size", received_total="sum")], axis=1).fillna(0)
    contacts["total"] = contacts["sent_total"] + contacts["received_total"]
    contacts["risk_score"] = contacts.index.map(risk)
    top = contacts.sort_values("total", ascending=False).head(12).rename_axis("account").reset_index()
    alerts = [alert for alert in session.scalars(select(AmlAlert).where(AmlAlert.analysis_id == analysis.id)
                                                 .order_by(AmlAlert.score.desc())) if account in alert.accounts]
    return {
        "account": account, "risk_score": score.risk_score, "band": score.band, "pattern_score": score.pattern_score,
        "anomaly_score": score.anomaly_score, "model_score": score.model_score, "community": score.community,
        "reasons": score.reasons, "weights": analysis.summary["weights"],
        "model_drivers": _model_drivers(session, analysis, table, account),
        "sent": {"count": len(sent), "total": sent["amount"].sum()},
        "received": {"count": len(received), "total": received["amount"].sum()},
        "weeks": {"labels": list(weeks), "sent": weekly(sent), "received": weekly(received)},
        "contacts": top.to_dict("records"), "contact_count": len(contacts),
        "measures": [{"name": name, "label": LABELS[name], "text": readable(name, float(table.at[account, name])),
                      "percentile": float(rank[name])} for name in LABELS if name in table],
        "alerts": [{"id": alert.id, "code": alert.code, "title": alert.title, "severity": alert.severity,
                    "score": alert.score, "status": alert.status} for alert in alerts],
    }


def get_alert(session: Session, alert_id: int) -> AmlAlert:
    alert = session.get(AmlAlert, alert_id)
    if alert is None:
        raise NotFound(f"Alert {alert_id} was not found.")
    return alert


def review_alert(session: Session, alert_id: int, status: str | None, note: str, author: str) -> AmlAlert:
    alert = get_alert(session, alert_id)
    note, author = note.strip()[:4000], (author.strip() or "Reviewer")[:80]
    if status is not None and status not in STATUSES:
        raise AppError(f"Status must be one of: {', '.join(STATUSES)}.")
    if status == alert.status:
        status = None
    if status is None and not note:
        raise AppError("Write a note or choose a different status.")
    if status == "closed" and not note:
        raise AppError("Add a short note that explains why this alert is being closed.")
    session.add(AmlNote(alert_id=alert.id, author=author, body=note, status_from=alert.status if status else None,
                        status_to=status))
    if status:
        alert.status = status
        log_activity(session, MODULE, "alert_reviewed", f"{alert.code} marked as {STATUSES[status].lower()}",
                     alert_id=alert.id, status=status)
    session.flush()
    return alert


def notes_for(session: Session, alert_id: int) -> list[AmlNote]:
    return list(session.scalars(select(AmlNote).where(AmlNote.alert_id == alert_id).order_by(AmlNote.id)))


def remove_results(session: Session, dataset: Dataset) -> None:
    analyses = select(AmlAnalysis.id).where(AmlAnalysis.dataset_id == dataset.id)
    alerts = select(AmlAlert.id).where(AmlAlert.analysis_id.in_(analyses))
    session.execute(delete(AmlNote).where(AmlNote.alert_id.in_(alerts)))
    session.execute(delete(AmlAlert).where(AmlAlert.analysis_id.in_(analyses)))
    session.execute(delete(AmlAccountScore).where(AmlAccountScore.analysis_id.in_(analyses)))
    session.execute(delete(AmlAnalysis).where(AmlAnalysis.dataset_id == dataset.id))
