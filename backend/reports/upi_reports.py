"""What each UPI report contains."""
from __future__ import annotations

import pandas as pd
from sqlalchemy.orm import Session

from backend.analytics import upi_analytics, upi_patterns
from backend.analytics.upi_common import UpiFilter
from backend.database.models import Dataset
from backend.database.repository import frames
from backend.errors import AppError
from backend.formatting import rupees, rupees_short
from backend.ml_models import registry
from backend.ml_models.upi.anomaly_model import CATEGORIES
from backend.reports.model import Bars, Column, Lines, Metrics, Report, Section, Table, Text
from backend.services import upi_service

KINDS = {
    "summary": {"label": "Performance summary", "formats": ["pdf", "xlsx"],
                "description": "Key figures, trends, failure causes, banks, outages and models in one document."},
    "banks": {"label": "Bank performance", "formats": ["pdf", "xlsx", "csv"],
              "description": "Success, technical and business failure rates for every bank."},
    "failures": {"label": "Failure patterns", "formats": ["pdf", "xlsx", "csv"],
                 "description": "Risky combinations, suspected outages and failure reasons."},
    "anomalies": {"label": "Unusual payments", "formats": ["pdf", "xlsx", "csv"],
                  "description": "Every flagged payment with its score and reasons."},
    "transactions": {"label": "Payment list", "formats": ["csv", "xlsx"],
                     "description": "The payments that match the current filters."},
}


def build(session: Session, dataset: Dataset, kind: str, filters: UpiFilter) -> Report:
    if kind not in KINDS:
        raise AppError(f"Report must be one of: {', '.join(KINDS)}.")
    frame = filters.apply(frames.get("upi", dataset.id))
    upi_analytics.require_rows(frame)
    start, end = frame["timestamp"].min(), frame["timestamp"].max()
    facts = [("Dataset", dataset.name), ("Period", f"{start:%d %b %Y} to {end:%d %b %Y}"), ("Payments", f"{len(frame):,}"),
             *filters.describe().items()]
    sections = {"summary": _summary, "banks": _banks, "failures": _failures, "anomalies": _anomalies,
                "transactions": _transactions}[kind](session, dataset, frame)
    return Report(module="upi", kind=kind, title=f"UPI {KINDS[kind]['label'].lower()}", subtitle=KINDS[kind]["description"],
                  facts=facts, synthetic=dataset.origin == "synthetic", sections=sections, dataset_id=dataset.id,
                  params={"filters": filters.describe()})


def _summary(session: Session, dataset: Dataset, frame: pd.DataFrame) -> list[Section]:
    head = upi_analytics.headline(frame)
    series = upi_analytics.time_series(frame)
    unit = {"hour": "hour", "day": "day", "week": "week"}[series["granularity"]]
    metrics = [
        ("Payments", f"{head['transactions']:,}", rupees_short(head["value"])),
        ("Success rate", f"{head['success_rate']:.1%}", f"{head['failed']:,} payments failed"),
        ("Value that failed", rupees_short(head["failed_value"]), f"{head['failed_value'] / head['value']:.1%} of all value"),
        ("Average payment", rupees(head['average_amount']), ""),
    ]
    if head["technical_rate"] is not None:
        metrics += [("Technical failures", f"{head['technical_rate']:.2%}", "bank, network or app problems"),
                    ("Business declines", f"{head['business_rate']:.2%}", "balance, PIN, limits and similar")]
    if head["median_response"] is not None:
        metrics += [("Median response", f"{head['median_response']:,.0f} ms", ""),
                    ("Slowest 5%", f"{head['p95_response']:,.0f} ms", "95th percentile response")]
    sections: list[Section] = [Metrics(metrics)]
    notes = [item["text"] for item in upi_analytics.insights(frame)]
    if notes:
        sections.append(Text("What stands out", bullets=notes))
    sections += [
        Lines(f"Payments per {unit}", series["labels"], [("Payments", series["count"])]),
        Lines("Failure rate", series["labels"], [("Failure rate", series["failure_rate_smooth"])], "percent",
              f"Average over {series['smooth_window']} {unit}s, so single quiet periods do not distort it."),
        Bars("Why payments failed", [(row["reason"], row["count"], f"{row['count']:,} ({row['share']:.0%})")
                                     for row in upi_analytics.failure_reasons(frame)[:10]]),
        _bank_table(frame, "payer", 15), _outage_table(frame), _segment_table(frame),
    ]
    models = [model for model in registry.list_models(session, "upi") if model.dataset_id == dataset.id]
    if models:
        batch = [model for model in models if model.batch == models[0].batch]
        sections.append(_model_table(batch))
    run = upi_service.latest_anomaly_run(session, dataset.id)
    if run:
        sections.append(_anomaly_table(upi_service.anomaly_frame(session, run), frame, 12))
    return sections


def _model_table(models: list) -> Table:
    rows = pd.DataFrame([{"name": model.name, "active": "In use" if model.is_active else "", **{
        key: model.metrics[key] for key in ("roc_auc", "average_precision", "precision", "recall", "f1", "accuracy")}}
        for model in models]).sort_values("roc_auc", ascending=False)
    failing = models[0].metrics["positive_rate"]
    return Table("Failure prediction models", [
        Column("name", "Model", width=1.6), Column("active", "Status"), Column("roc_auc", "ROC AUC", "number"),
        Column("average_precision", "Average precision", "number"), Column("precision", "Precision", "percent"),
        Column("recall", "Recall", "percent"), Column("f1", "F1 score", "number"), Column("accuracy", "Accuracy", "percent"),
    ], rows, "Measured on the most recent payments, which played no part in training or in choosing the model. "
             f"{failing:.1%} of them failed, so a model that never warns would already be right {1 - failing:.1%} of the time.")


def _bank_table(frame: pd.DataFrame, side: str, pdf_rows: int = 40) -> Table:
    rows = pd.DataFrame(upi_analytics.bank_performance(frame, side)["banks"]).drop(columns="weekly_failure_rate")
    rows["standing"] = rows["standing"].map({"worse": "Worse than average", "better": "Better than average", "average": "Average"})
    return Table(f"Banks on the {side} side", [
        Column("bank", "Bank", width=2.0), Column("transactions", "Payments", "int"), Column("value", "Value", "money", 1.4),
        Column("success_rate", "Success", "percent"), Column("technical_rate", "Technical", "percent"),
        Column("business_rate", "Business", "percent"), Column("median_response", "Median ms", "int"),
        Column("standing", "Compared with all", width=1.7),
    ], rows, "A bank is called better or worse only when its 95% confidence range lies fully on one side of the average.", pdf_rows)


def _banks(_session: Session, _dataset: Dataset, frame: pd.DataFrame) -> list[Section]:
    worst = sorted(upi_analytics.bank_performance(frame, "payer")["banks"], key=lambda bank: -bank["failure_rate"])[:12]
    return [_bank_table(frame, "payer"), _bank_table(frame, "payee"),
            Bars("Highest failure rates, payer side", [(bank["bank"], bank["failure_rate"], f"{bank['failure_rate']:.1%}")
                                                       for bank in worst])]


def _segment_table(frame: pd.DataFrame) -> Table:
    found = upi_patterns.risky_segments(frame)["segments"]
    rows = pd.DataFrame([{**item, "where": "; ".join(f"{part['label']}: {part['value']}" for part in item["conditions"])}
                         for item in found],
                        columns=["where", "transactions", "failed", "failure_rate", "times_average", "extra_failures", "main_reason"])
    return Table("Combinations that fail often", [
        Column("where", "Combination", width=3.6), Column("transactions", "Payments", "int"), Column("failed", "Failed", "int"),
        Column("failure_rate", "Failure rate", "percent"), Column("times_average", "Times average", "number"),
        Column("main_reason", "Main reason", width=1.9),
    ], rows, "Each row passed a statistical test with the false-discovery rate held at 1%.")


def _outage_table(frame: pd.DataFrame) -> Table:
    rows = pd.DataFrame(upi_patterns.outages(frame), columns=[
        "bank", "side", "start", "minutes", "transactions", "failed", "failure_rate", "usual_rate", "value_affected", "main_reason"])
    rows["side"] = rows["side"].map({"payer": "Payer", "payee": "Payee"})
    return Table("Suspected outages", [
        Column("bank", "Bank", width=1.7), Column("side", "Side", width=0.7), Column("start", "Started", "datetime", 1.7),
        Column("minutes", "Minutes", "int", 0.8), Column("failed", "Failed", "int", 0.7),
        Column("transactions", "Payments", "int", 0.9), Column("failure_rate", "Failure rate", "percent", 0.9),
        Column("usual_rate", "Usual rate", "percent", 0.9), Column("main_reason", "Main reason", width=1.7),
    ], rows, "Short periods in which a bank's technical failures were far above its own usual rate.")


def _failures(_session: Session, _dataset: Dataset, frame: pd.DataFrame) -> list[Section]:
    reasons = pd.DataFrame(upi_analytics.failure_reasons(frame), columns=["reason", "kind", "count", "share", "value"])
    return [
        _segment_table(frame), _outage_table(frame),
        Table("Failure reasons", [Column("reason", "Reason", width=2.4), Column("kind", "Type"), Column("count", "Failed", "int"),
                                  Column("share", "Share", "percent"), Column("value", "Value", "money", 1.4)], reasons),
    ]


def _anomaly_table(flagged: pd.DataFrame, frame: pd.DataFrame, pdf_rows: int) -> Table:
    rows = flagged[flagged["id"].isin(frame["id"])].copy()
    rows["category"] = rows["category"].map(CATEGORIES)
    rows["why"] = rows["reasons"].map("; ".join)
    return Table("Unusual payments", [
        Column("txn_id", "Payment ID", width=1.7), Column("timestamp", "Time", "datetime", 1.5),
        Column("payer_id", "Payer", width=1.55), Column("amount", "Amount", "money", 0.95), Column("score", "Score", "score", 0.65),
        Column("category", "Type", width=1.35), Column("why", "Why it was flagged", width=3.3),
    ], rows, "Unusual does not mean fraudulent. Each payment needs a person to look at it.", pdf_rows)


def _anomalies(session: Session, dataset: Dataset, frame: pd.DataFrame) -> list[Section]:
    run = upi_service.latest_anomaly_run(session, dataset.id)
    if run is None:
        raise AppError("Run the anomaly check first, then create this report.", 409)
    table = _anomaly_table(upi_service.anomaly_frame(session, run), frame, 45)
    counts = table.rows["category"].value_counts()
    return [table, Bars("Flagged payments by type", [(str(name), int(count), f"{count:,}") for name, count in counts.items()])]


def _transactions(_session: Session, _dataset: Dataset, frame: pd.DataFrame) -> list[Section]:
    kinds = [("txn_id", "Payment ID", "text"), ("timestamp", "Time", "datetime"), ("amount", "Amount", "money"),
             ("status", "Status", "text"), ("payer_bank", "Payer bank", "text"), ("payee_bank", "Payee bank", "text"),
             ("payer_id", "Payer", "text"), ("payee_id", "Payee", "text"), ("psp_app", "UPI app", "text"),
             ("txn_type", "Payment type", "text"), ("merchant_category", "Merchant category", "text"),
             ("device_type", "Device", "text"), ("network_type", "Network", "text"), ("state", "State", "text"),
             ("failure_reason", "Failure reason", "text"), ("response_ms", "Response ms", "int")]
    present = [Column(*item) for item in kinds if frame[item[0]].notna().any()]
    return [Table("Payments", present, frame)]
