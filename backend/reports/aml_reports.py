"""What each AML report contains, including the investigation report for one alert."""
from __future__ import annotations

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database.models import AmlAlert, AmlAnalysis, Dataset
from backend.database.repository import frames
from backend.errors import AppError
from backend.formatting import local_time, rupees, rupees_short
from backend.graph_analytics.guidance import DISCLAIMER, PATTERNS, STATUSES
from backend.graph_analytics.network import network_view
from backend.ml_models import registry
from backend.reports.model import Bars, Column, Lines, Metrics, Network, Report, Section, Table, Text
from backend.services import aml_service

KINDS = {
    "summary": {"label": "Monitoring summary", "formats": ["pdf", "xlsx"],
                "description": "Network figures, alert counts, highest-scored accounts and model quality."},
    "alerts": {"label": "Alert list", "formats": ["pdf", "xlsx", "csv"],
               "description": "Every alert with its explanation and review status."},
    "accounts": {"label": "Account scores", "formats": ["xlsx", "csv"],
                 "description": "Every account with its score, its parts and the reasons."},
    "case": {"label": "Investigation report", "formats": ["pdf", "xlsx"],
             "description": "One alert in full: money trail, accounts, ordinary explanations, checks and notes."},
}


def build(session: Session, dataset: Dataset, analysis: AmlAnalysis, kind: str, alert_id: int | None = None) -> Report:
    if kind not in KINDS:
        raise AppError(f"Report must be one of: {', '.join(KINDS)}.")
    common = {"module": "aml", "kind": kind, "synthetic": dataset.origin == "synthetic", "notice": DISCLAIMER,
              "dataset_id": dataset.id}
    summary = analysis.summary
    facts = [("Dataset", dataset.name),
             ("Period", f"{pd.Timestamp(summary['period_start']):%d %b %Y} to {pd.Timestamp(summary['period_end']):%d %b %Y}"),
             ("Analysis", f"Number {analysis.id}, run on {local_time(analysis.created_at):%d %b %Y}")]
    if kind == "case":
        if alert_id is None:
            raise AppError("Choose the alert this report is about.")
        alert = aml_service.get_alert(session, alert_id)
        if alert.analysis_id != analysis.id:
            raise AppError("That alert belongs to a different analysis.")
        return Report(title=f"Investigation report {alert.code}", subtitle=alert.title,
                      facts=[*facts, ("Alert", f"{alert.code}, {PATTERNS[alert.pattern]['label'].lower()}"),
                             ("Review status", STATUSES[alert.status])],
                      sections=_case(session, dataset, analysis, alert), params={"alert": alert.code}, **common)
    sections = {"summary": _summary, "alerts": _alerts, "accounts": _accounts}[kind](session, dataset, analysis)
    return Report(title=f"AML {KINDS[kind]['label'].lower()}", subtitle=KINDS[kind]["description"], facts=facts,
                  sections=sections, **common)


def _summary(session: Session, dataset: Dataset, analysis: AmlAnalysis) -> list[Section]:
    data = analysis.summary
    bands = data["bands"]
    alerts = _alert_rows(session, analysis.id)
    open_count = int((alerts["status_code"] != "closed").sum()) if len(alerts) else 0
    sections: list[Section] = [
        Metrics([
            ("Accounts", f"{data['accounts']:,}", f"{data['links']:,} links between them"),
            ("Transfers", f"{data['transfers']:,}", rupees_short(data["value"])),
            ("Alerts", f"{data['alerts']:,}", f"{open_count:,} not closed yet"),
            ("Urgent or high accounts", f"{bands['urgent'] + bands['high']:,}", f"{bands['medium']:,} more at medium"),
        ]),
        Bars("Alerts by pattern", [(row["label"], row["count"], f"{row['count']:,}") for row in data["alerts_by_pattern"]]),
    ]
    if len(data["alert_weeks"]) > 1:
        sections.append(Lines("New alerts per week", [pd.Timestamp(row["week"]) for row in data["alert_weeks"]],
                              [("Alerts", [row["count"] for row in data["alert_weeks"]])], "int",
                              "Weeks start on Monday. An alert is counted in the week of its first transfer."))
    sections.append(_alert_table(alerts, 20))
    sections.append(_account_table(session, analysis.id, 20, short=True))
    weights = data["weights"]
    parts = {"pattern": "patterns the account took part in", "anomaly": "difference from similar accounts",
             "model": "supervised model"}
    sections.append(Text("How scores are built", [
        "Each account scores 0 to 100. The parts are " + ", ".join(
            f"{parts[name]} ({share:.0%})" for name, share in weights.items()) + ". Urgent starts at 75, high at 55 and "
        "medium at 30. The score orders the review queue. It is not a probability of wrongdoing."]))
    if data.get("planted"):
        planted = data["planted"]
        sections.append(Text("Check against known test patterns", [
            f"This dataset carries labels for {planted['transfers']:,} planted transfers. The alerts cover "
            f"{planted['found']:,} of them ({planted['recall']:.0%}). {planted['alerts_on_target']:,} of {data['alerts']:,} "
            f"alerts are mainly about planted transfers. The labels are not used by the pattern rules."]))
    models = [model for model in registry.list_models(session, "aml") if model.dataset_id == dataset.id]
    if models:
        batch = [model for model in models if model.batch == models[0].batch]
        shown = ("roc_auc", "average_precision", "precision", "recall", "f1", "accuracy")
        rows = pd.DataFrame([{"name": m.name, "active": "In use" if m.is_active else "", **{key: m.metrics[key] for key in shown}}
                             for m in batch]).sort_values("average_precision", ascending=False)
        sections.append(Table("Account models", [
            Column("name", "Model", width=1.6), Column("active", "Status"), Column("roc_auc", "ROC AUC", "number"),
            Column("average_precision", "Average precision", "number"), Column("precision", "Precision", "percent"),
            Column("recall", "Recall", "percent"), Column("f1", "F1 score", "number"), Column("accuracy", "Accuracy", "percent")], rows,
            "Five-fold cross-validation: every account was scored by a model that had not seen it"
            + (", nor any account joined to it by labelled transfers." if (batch[0].details.get("folds") or {}).get("groups_kept_together") else ".")))
    return sections


def _alert_rows(session: Session, analysis_id: int) -> pd.DataFrame:
    alerts = session.scalars(select(AmlAlert).where(AmlAlert.analysis_id == analysis_id).order_by(AmlAlert.score.desc()))
    return pd.DataFrame([{
        "code": alert.code, "pattern": PATTERNS[alert.pattern]["label"], "severity": alert.severity.capitalize(),
        "score": alert.score, "title": alert.title, "explanation": alert.explanation, "amount": alert.amount,
        "accounts": len(alert.accounts), "account_list": ", ".join(alert.accounts), "first_seen": alert.first_seen,
        "last_seen": alert.last_seen, "status": STATUSES[alert.status], "status_code": alert.status}
        for alert in alerts], columns=["code", "pattern", "severity", "score", "title", "explanation", "amount", "accounts",
                                       "account_list", "first_seen", "last_seen", "status", "status_code"])


def _alert_table(rows: pd.DataFrame, pdf_rows: int) -> Table:
    return Table("Alerts by score", [
        Column("code", "Alert", width=1.1), Column("title", "What was found", width=3.6), Column("severity", "Level", width=0.9),
        Column("score", "Score", "score", 0.7), Column("amount", "Amount", "money", 1.3),
        Column("first_seen", "First seen", "date", 1.2), Column("status", "Review status", width=1.4),
    ], rows, "", pdf_rows)


def _alerts(session: Session, _dataset: Dataset, analysis: AmlAnalysis) -> list[Section]:
    rows = _alert_rows(session, analysis.id)
    full = Table("All alerts", [
        Column("code", "Alert"), Column("pattern", "Pattern"), Column("severity", "Level"), Column("score", "Score", "score"),
        Column("title", "What was found"), Column("explanation", "Explanation"), Column("amount", "Amount", "money"),
        Column("accounts", "Accounts", "int"), Column("account_list", "Account list"), Column("first_seen", "First seen", "datetime"),
        Column("last_seen", "Last seen", "datetime"), Column("status", "Review status"),
    ], rows, in_pdf=False)
    short = _alert_table(rows, 80)
    short.in_excel = False
    return [full, short]


def _account_table(session: Session, analysis_id: int, pdf_rows: int, short: bool = False) -> Table:
    rows = aml_service.account_rows(session, analysis_id)
    rows["level"] = rows["band"].str.capitalize()
    rows["why"] = rows["reasons"].map(lambda items: "; ".join(item["text"] for item in items[: 2 if short else 8]))
    return Table("Accounts by score", [
        Column("account", "Account", width=1.2), Column("risk_score", "Score", "score", 0.7), Column("level", "Level", width=0.8),
        Column("pattern_score", "Patterns", "score", 0.8), Column("anomaly_score", "Difference", "score", 0.9),
        Column("model_score", "Model", "score", 0.7), Column("why", "Reasons", width=4.4),
    ], rows, "", pdf_rows)


def _accounts(session: Session, _dataset: Dataset, analysis: AmlAnalysis) -> list[Section]:
    return [_account_table(session, analysis.id, 40)]


METRIC_LABELS = {
    "accounts_in_loop": ("Accounts in the loop", "count"), "times_repeated": ("Times repeated", "count"),
    "share_returned": ("Share that returned", "share"), "average_hours": ("Average time for a round", "hours"),
    "amount_sent": ("Amount at the start", "money"), "accounts_in_chain": ("Accounts in the chain", "count"),
    "total_hours": ("Total time", "hours"), "share_kept": ("Share that reached the end", "share"),
    "average_hours_per_step": ("Average time per step", "hours"), "accounts_involved": ("Accounts on the other side", "count"),
    "total_amount": ("Amount in the pattern", "money"), "hours": ("Time span", "hours"), "transfers": ("Transfers", "count"),
    "threshold": ("Threshold", "money"), "share_of_account_activity": ("Share of the account's activity", "share"),
    "quiet_days": ("Quiet days before", "count"), "times_typical_amount": ("Times the typical amount", "times"),
    "largest_transfer": ("Largest transfer", "money"), "anomaly_score": ("Difference from similar accounts", "score"),
}


def readable_metrics(metrics: dict) -> list[dict[str, str]]:
    """Alert measurements as label and text, for the page and for reports."""
    result = []
    for name, value in metrics.items():
        if name not in METRIC_LABELS or value is None:
            continue
        label, kind = METRIC_LABELS[name]
        text = {"count": f"{value:,.0f}", "share": f"{value:.0%}", "money": rupees(value), "times": f"{value:,.1f}×",
                "score": f"{value:.0f} of 100"}.get(kind) or (f"{value:.1f} hours" if value < 48 else f"{value / 24:.1f} days")
        result.append({"label": label, "value": text})
    return result


def _case(session: Session, dataset: Dataset, analysis: AmlAnalysis, alert: AmlAlert) -> list[Section]:
    frame = frames.get("aml", dataset.id)
    scores = aml_service.score_table(session, analysis.id)
    guide = PATTERNS[alert.pattern]
    view = network_view(frame, scores, hops=0, limit=60, alert={
        "accounts": alert.accounts, "transaction_ids": alert.transaction_ids, "metrics": alert.metrics})
    transfers = frame[frame["id"].isin(alert.transaction_ids)].sort_values("timestamp")
    central = alert.metrics.get("central_accounts", 1)
    everyone = aml_service.account_rows(session, analysis.id).set_index("account")
    involved = everyone.loc[[name for name in alert.accounts if name in everyone.index]].reset_index()
    involved["role"] = ["Central" if position < central else "Took part" for position in range(len(involved))]
    involved["level"] = involved["band"].str.capitalize()
    involved["why"] = involved["reasons"].map(lambda items: "; ".join(item["text"] for item in items[:3]))
    notes = pd.DataFrame([{
        "when": local_time(note.created_at), "author": note.author, "note": note.body,
        "change": f"{STATUSES[note.status_from]} to {STATUSES[note.status_to]}" if note.status_to and note.status_from else ""}
        for note in aml_service.notes_for(session, alert.id)], columns=["when", "author", "change", "note"])
    # The number of accounts is already in the first row of figures.
    measured = [(item["label"], item["value"], "") for item in readable_metrics(
        {name: value for name, value in alert.metrics.items() if not name.startswith("accounts_")})]
    return [
        Metrics([("Alert score", f"{alert.score:.0f} of 100", f"{alert.severity.capitalize()} level"),
                 ("Value of transfers", rupees_short(alert.amount), f"{len(alert.transaction_ids)} transfers added up"),
                 ("Accounts", f"{len(alert.accounts)}", f"{central} at the centre"),
                 ("First transfer", f"{alert.first_seen:%d %b %Y}", f"last on {alert.last_seen:%d %b %Y}"), *measured[:4]]),
        Text("What was found", [alert.explanation]),
        Text("Ordinary explanations to rule out first", bullets=guide["ordinary"]),
        Text("Suggested checks", bullets=guide["checks"]),
        Network("Money trail", view["nodes"], view["links"],
                "Bold arrows are the transfers in this alert. Circle colour shows each account's score level."),
        Table("Accounts involved", [
            Column("account", "Account", width=1.2), Column("role", "Role", width=0.9), Column("risk_score", "Score", "score", 0.7),
            Column("level", "Level", width=0.8), Column("why", "Reasons for the score", width=4.6)], involved, "", 40),
        Table("Transfers in this alert", [
            Column("timestamp", "Time", "datetime", 1.5), Column("txn_id", "Transfer ID", width=1.6),
            Column("from_account", "From", width=1.2), Column("to_account", "To", width=1.2),
            Column("amount", "Amount", "money", 1.2), Column("channel", "Channel", width=0.9)], transfers, "", 60),
        Table("Review history", [Column("when", "Local time", "datetime", 1.3), Column("author", "Reviewer", width=1.0),
                                 Column("change", "Status change", width=1.8), Column("note", "Note", width=3.4)], notes, "", 60),
    ]
