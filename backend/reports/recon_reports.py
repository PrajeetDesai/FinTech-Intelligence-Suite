"""What each reconciliation report contains."""
from __future__ import annotations

import pandas as pd
from sqlalchemy.orm import Session

from backend.database.models import ReconLeg, ReconRun
from backend.errors import AppError
from backend.formatting import rupees, rupees_short
from backend.reconciliation.config import DECISIONS, STATUSES
from backend.reconciliation.diagnosis import CAUSES
from backend.reports.model import Bars, Column, Lines, Metrics, Report, Section, Table, Text
from backend.services import recon_service

KINDS = {
    "summary": {"label": "Reconciliation summary", "formats": ["pdf", "xlsx"],
                "description": "Match rate, differences, causes, daily totals and the largest open items."},
    "exceptions": {"label": "Open items", "formats": ["pdf", "xlsx", "csv"], "groups": ["mismatch", "review", "missing", "duplicate"],
                   "description": "Everything that did not match cleanly and still needs a decision."},
    "unmatched": {"label": "Unmatched records", "formats": ["pdf", "xlsx", "csv"], "groups": ["missing"],
                  "description": "Records found in only one of the files."},
    "mismatches": {"label": "Amount and date differences", "formats": ["pdf", "xlsx", "csv"], "groups": ["mismatch"],
                   "description": "Records with the same reference but a different amount or date."},
    "duplicates": {"label": "Duplicates", "formats": ["pdf", "xlsx", "csv"], "groups": ["duplicate"],
                   "description": "Records that repeat another record of the same file."},
    "full": {"label": "Full result", "formats": ["xlsx", "csv"], "groups": None,
             "description": "Every pair and every unmatched record."},
}


def build(session: Session, run: ReconRun, kind: str, leg_id: int | None = None) -> Report:
    if kind not in KINDS:
        raise AppError(f"Report must be one of: {', '.join(KINDS)}.")
    legs = [leg for leg in recon_service.legs_of(session, run.id) if leg_id is None or leg.id == leg_id]
    if not legs:
        raise AppError("That comparison is not part of this run.", 404)
    files = run.summary["files"]
    facts = [("Run", f"{run.name} (number {run.id})"), ("Base file", files[0]["name"]),
             ("Compared with", ", ".join(item["name"] for item in files[1:])), ("Rules", _rules(run.config))]
    sections = _summary(session, run, legs) if kind == "summary" else [
        table for leg in legs for table in _item_tables(session, leg, KINDS[kind]["groups"], 60, len(legs) > 1)]
    if kind != "summary" and len(legs) > 1:  # one combined table comes first so the CSV holds every comparison
        details = [table for table in sections if isinstance(table, Table) and table.in_excel]
        joined = pd.concat([table.rows for table in details], ignore_index=True)
        sections.insert(0, Table("All comparisons", details[0].columns, joined, in_pdf=False, in_excel=False))
    return Report(module="recon", kind=kind, title=KINDS[kind]["label"], subtitle=KINDS[kind]["description"], facts=facts,
                  synthetic=all(item["origin"] == "synthetic" for item in files), sections=sections,
                  dataset_id=run.anchor_dataset_id, params={"run_id": run.id, "leg_id": leg_id})


def _rules(config: dict) -> str:
    amount = rupees(config['amount_tolerance'], 2)
    if config["amount_tolerance_pct"]:
        amount += f" or {config['amount_tolerance_pct']:g}%"
    scorer = "learned model" if config["scorer"] == "model" else "weighted rules"
    return (f"Amounts within {amount}, dates within {config['date_tolerance_days']} days, automatic match from "
            f"{config['accept_score']:.0%} and review from {config['review_score']:.0%}, scored by {scorer}")


def _summary(session: Session, run: ReconRun, legs: list[ReconLeg]) -> list[Section]:
    overall = run.summary
    groups = overall["groups"]
    sections: list[Section] = [Metrics([
        ("Match rate", f"{overall['match_rate']:.1%}", "of all records in every comparison"),
        ("Matched value", rupees_short(overall["matched_value"]), f"{groups['matched']:,} pairs"),
        ("Open items", f"{overall['open_items']:,}", "need a decision"),
        ("Open value", rupees_short(overall["open_value"]), "larger side of each open item"),
    ])]
    if len(legs) > 1:
        everywhere = max((item["count"] for item in overall["coverage"] if len(item["files"]) == len(legs)), default=0)
        sections.append(Text("Coverage across files", [
            f"{everywhere:,} of {overall['files'][0]['rows']:,} records in {overall['files'][0]['name']} were found in every other file."]))
    for leg in legs:
        data = leg.summary
        progress = recon_service.review_progress(session, leg.id)
        sections.append(Metrics([
            ("Match rate", f"{data['match_rate']:.1%}", f"{data['groups']['matched']:,} pairs"),
            ("Amount or date differs", f"{data['groups']['mismatch']:,}", rupees_short(data["amount_difference_total"]) + " in total"),
            ("Possible matches", f"{data['groups']['review']:,}", f"{progress['pending']:,} still undecided"),
            ("In one file only", f"{data['groups']['missing']:,}", f"{data['groups']['duplicate']:,} duplicates"),
        ], title=leg.label))
        sections.append(Bars(f"Results: {leg.label}", [
            (recon_service.status_label(item["status"], *_names(leg)), item["count"], f"{item['count']:,}")
            for item in data["statuses"] if item["count"]]))
        if data["causes"]:
            note = ""
            if data["recurring_fee"]:
                fee = data["recurring_fee"]
                note = f"{fee['count']} of {fee['of']} differences are exactly {fee['percent']}%, which points to a standard fee."
            sections.append(Bars(f"Likely causes of amount differences: {leg.label}",
                                 [(item["label"], item["count"], f"{item['count']:,}") for item in data["causes"]], note))
        daily = data["daily"]
        sections.append(Lines(f"Running difference: {leg.label}", [pd.Timestamp(day) for day in daily["labels"]],
                              [("Second file minus base file", daily["running_difference"])], "money",
                              "A line that keeps drifting away from zero points to fees or missing records."))
        items = _items(session, leg, ["mismatch", "review", "missing", "duplicate"])
        items = items.sort_values("size", ascending=False)
        sections.append(Table(f"Largest open items: {leg.label}", _columns(), items, "", 15,
                              sheet=f"Open, {leg.summary['right_name']}"))
        if data.get("truth"):
            truth = data["truth"]
            sections.append(Text(f"Check against known answers: {leg.label}", [
                f"The synthetic files carry hidden match IDs. The engine found {truth['pairs_found']:,} of "
                f"{truth['true_pairs']:,} true pairs ({truth['recall']:.1%}) and made {truth['wrong_automatic']:,} wrong "
                f"automatic matches. The IDs are never used for matching."]))
    return sections


def _names(leg: ReconLeg) -> tuple[str, str]:
    return leg.summary["left_name"], leg.summary["right_name"]


def _items(session: Session, leg: ReconLeg, groups: list[str] | None) -> pd.DataFrame:
    rows = recon_service.result_rows(session, recon_service.ResultFilter(leg_id=leg.id, groups=tuple(groups or ())))
    left_name, right_name = _names(leg)
    rows["comparison"] = leg.label
    rows["result"] = [recon_service.status_label(status, left_name, right_name) for status in rows["status"]]
    rows["cause_text"] = rows["cause"].map(CAUSES)
    rows["size"] = rows[["left_amount", "right_amount"]].abs().max(axis=1)
    rows["decision"] = [DECISIONS[STATUSES[status]["group"]].get(decision)
                        for status, decision in zip(rows["status"], rows["decision"], strict=True)]
    rows["reference"] = (rows["left_reference"].combine_first(rows["right_reference"])
                         .combine_first(rows["left_description"]).combine_first(rows["right_description"]))
    return rows


def _columns() -> list[Column]:
    return [Column("result", "Result", width=1.45), Column("reference", "Reference or description", width=1.95),
            Column("left_date", "Date, base file", "date", 1.28), Column("right_date", "Date, other file", "date", 1.28),
            Column("left_amount", "Amount, base file", "money", 1.2), Column("right_amount", "Amount, other file", "money", 1.2),
            Column("explanation", "Explanation", width=3.2)]


def _item_tables(session: Session, leg: ReconLeg, groups: list[str] | None, pdf_rows: int, several: bool) -> list[Table]:
    rows = _items(session, leg, groups)
    detail = [
        *([Column("comparison", "Comparison")] if several else []),
        Column("result", "Result"), Column("score", "Match score", "percent"), Column("left_row", "Row, base file", "int"),
        Column("left_reference", "Reference, base file"), Column("left_date", "Date, base file", "date"),
        Column("left_amount", "Amount, base file", "money"), Column("left_description", "Description, base file"),
        Column("left_counterparty", "Counterparty, base file"), Column("right_row", "Row, other file", "int"),
        Column("right_reference", "Reference, other file"), Column("right_date", "Date, other file", "date"),
        Column("right_amount", "Amount, other file", "money"), Column("right_description", "Description, other file"),
        Column("right_counterparty", "Counterparty, other file"), Column("amount_diff", "Amount difference", "money"),
        Column("date_diff_days", "Days apart", "int"), Column("cause_text", "Likely cause"), Column("explanation", "Explanation"),
        Column("decision", "Decision"), Column("note", "Note"),
    ]
    return [Table(leg.summary["right_name"] if several else "Details", detail, rows, in_pdf=False),
            Table(leg.label, _columns(), rows, "", pdf_rows, in_excel=False)]
