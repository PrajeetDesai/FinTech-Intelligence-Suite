"""Reconciliation workflows: matching runs, reviewer decisions and matcher training."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pandas as pd
from sqlalchemy import Select, delete, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from backend.database.models import Dataset, ReconLeg, ReconRecord, ReconResult, ReconRun, utc_now
from backend.database.repository import frames, log_activity
from backend.database.session import get_engine, insert_rows, session_scope
from backend.errors import AppError, NotFound
from backend.ml_models import registry
from backend.preprocessing.service import get_dataset
from backend.reconciliation.config import STATUSES, ReconConfig
from backend.reconciliation.engine import match_files
from backend.reconciliation.similarity import FEATURES
from backend.serialize import to_native

Progress = Callable[[float, str], None]
MODULE = "recon"
MATCHED = tuple(name for name, info in STATUSES.items() if info["group"] == "matched")


def record_frame(dataset_id: int, name: str, direction: str = "all") -> pd.DataFrame:
    frame = frames.get(MODULE, dataset_id).set_index("id")
    if direction != "all":
        frame = frame[frame["amount_minor"] > 0] if direction == "in" else frame[frame["amount_minor"] < 0]
    if frame.empty:
        raise AppError(f"{name} has no records in this direction.")
    frame = frame.copy()
    frame.attrs["name"] = name
    return frame


def run(dataset_ids: list[int], config_values: dict[str, Any] | None, name: str, progress: Progress) -> dict[str, Any]:
    """The first file is the anchor; every other file is compared with it."""
    from backend.ml_models.reconciliation import matcher

    config = ReconConfig.from_dict(config_values)
    if len(dataset_ids) < 2:
        raise AppError("Choose at least two files.")
    if len(set(dataset_ids)) != len(dataset_ids):
        raise AppError("Choose each file only once.")
    if len(dataset_ids) > 6:
        raise AppError("Compare at most six files in one run.")
    with session_scope() as session:
        files = [get_dataset(session, MODULE, dataset_id) for dataset_id in dataset_ids]
        model = registry.active_model(session, MODULE) if config.scorer == "model" else None
        if config.scorer == "model" and model is None:
            raise AppError("No matching model has been trained yet. Train it first or use the weighted rules.")
        scorer = matcher.scorer(registry.load_bundle(model)) if model else None
        model_info = {"model_id": model.id, "name": model.name} if model else None

    anchor, others = files[0], files[1:]
    left = record_frame(anchor.id, anchor.name, config.direction)
    outcomes = []
    for number, other in enumerate(others):
        progress(0.05 + 0.8 * number / len(others), f"Matching {anchor.name} with {other.name}")
        right = record_frame(other.id, other.name, config.direction)
        with get_engine().connect() as connection:
            result, summary = match_files(connection, anchor.id, other.id, left, right, config, scorer)
        summary.update(left_name=anchor.name, right_name=other.name)
        outcomes.append((other, result, summary))
    progress(0.88, "Saving the results")
    overall = _combine(left, outcomes)
    overall.update(files=[{"id": item.id, "name": item.name, "role": item.role, "rows": item.row_count,
                           "origin": item.origin} for item in files], model=model_info)

    with session_scope() as session:
        title = name.strip()[:160] or f"{anchor.name} against {', '.join(item.name for item in others)}"[:160]
        record = ReconRun(name=title, anchor_dataset_id=anchor.id, config=config.to_dict(), summary=to_native(overall))
        session.add(record)
        session.flush()
        for other, result, summary in outcomes:
            leg = ReconLeg(run_id=record.id, left_dataset_id=anchor.id, right_dataset_id=other.id,
                           label=f"{anchor.name} and {other.name}"[:200], summary=to_native(summary))
            session.add(leg)
            session.flush()
            insert_rows(session, ReconResult, (_result_row(record.id, leg.id, row) for row in result.to_dict("records")))
        log_activity(session, MODULE, "reconciliation", f"Reconciled {title}", run_id=record.id,
                     match_rate=round(overall["match_rate"], 4), open_items=overall["open_items"])
        return {"run_id": record.id, "match_rate": overall["match_rate"]}


def _result_row(run_id: int, leg_id: int, row: dict[str, Any]) -> dict[str, Any]:
    def whole(value: Any) -> int | None:
        return None if value is None or pd.isna(value) else int(value)

    duplicate = whole(row["duplicate_of"])
    return {
        "run_id": run_id, "leg_id": leg_id, "status": row["status"], "stage": row["stage"],
        "left_record_id": whole(row["left"]), "right_record_id": whole(row["right"]), "original_record_id": duplicate,
        "score": None if pd.isna(row["score"]) else float(row["score"]), "amount_diff_minor": whole(row["amount_diff"]),
        "date_diff_days": whole(row["date_diff"]), "amount_flag": bool(row["amount_flag"]), "date_flag": bool(row["date_flag"]),
        "cause": row["cause"] if isinstance(row["cause"], str) else None, "explanation": row["explanation"],
        "features": row["features"] if isinstance(row["features"], dict) else None,
    }


def _combine(left: pd.DataFrame, outcomes: list[tuple[Dataset, pd.DataFrame, dict]]) -> dict[str, Any]:
    """Headline numbers for the run, and how each anchor record fared across all files."""
    totals = Counter()
    for _, _, summary in outcomes:
        totals.update(summary["groups"])
    records = sum(summary["left_records"] + summary["right_records"] for _, _, summary in outcomes)
    found_in = pd.DataFrame({
        other.name: pd.Series(left.index.isin(result.loc[result["right"].notna(), "left"]), index=left.index)
        for other, result, _ in outcomes})
    coverage = [
        {"files": [name for name, present in zip(found_in.columns, key if isinstance(key, tuple) else (key,), strict=True) if present],
         "count": int(count)}
        for key, count in found_in.value_counts().items()
    ]
    return {
        "groups": dict(totals),
        "match_rate": 2 * totals["matched"] / max(1, records),
        "matched_value": sum(summary["matched_value"] for _, _, summary in outcomes),
        "open_value": sum(summary["open_value"] for _, _, summary in outcomes),
        "open_items": totals["mismatch"] + totals["review"] + totals["missing"] + totals["duplicate"],
        "coverage": coverage,
    }


def get_run(session: Session, run_id: int) -> ReconRun:
    record = session.get(ReconRun, run_id)
    if record is None:
        raise NotFound(f"Reconciliation run {run_id} was not found.")
    return record


def legs_of(session: Session, run_id: int) -> list[ReconLeg]:
    return list(session.scalars(select(ReconLeg).where(ReconLeg.run_id == run_id).order_by(ReconLeg.id)))


@dataclass(frozen=True)
class ResultFilter:
    leg_id: int
    groups: tuple[str, ...] = ()  # matched, mismatch, review, missing, duplicate
    statuses: tuple[str, ...] = ()
    decision: str | None = None  # pending, accepted or rejected
    flag: str | None = None  # "amount" or "date"
    search: str = ""


_LEFT, _RIGHT, _ORIGINAL = aliased(ReconRecord, name="l"), aliased(ReconRecord, name="r"), aliased(ReconRecord, name="o")
_SORTS = {
    "row": func.coalesce(_LEFT.row_number, _RIGHT.row_number),
    "score": ReconResult.score,
    "amount": func.abs(func.coalesce(_LEFT.amount_minor, _RIGHT.amount_minor)),
    "difference": func.abs(func.coalesce(ReconResult.amount_diff_minor, 0)),
    "date": func.coalesce(_LEFT.txn_date, _RIGHT.txn_date),
    "days": func.abs(func.coalesce(ReconResult.date_diff_days, 0)),
}


def _result_query(chosen: ResultFilter) -> Select:
    """Results joined with both records, so filtering, sorting and paging all happen in SQL."""
    sides = [column.label(f"{side}_{name}")
             for side, record in (("left", _LEFT), ("right", _RIGHT))
             for name, column in (("id", record.id), ("row", record.row_number), ("reference", record.reference),
                                  ("date", record.txn_date), ("amount_minor", record.amount_minor),
                                  ("description", record.description), ("counterparty", record.counterparty))]
    query = (
        select(ReconResult.id, ReconResult.status, ReconResult.stage, ReconResult.score, ReconResult.amount_diff_minor,
               ReconResult.date_diff_days, ReconResult.amount_flag, ReconResult.date_flag, ReconResult.cause,
               ReconResult.explanation, ReconResult.decision, ReconResult.note, _ORIGINAL.row_number.label("original_row"),
               *sides)
        .outerjoin(_LEFT, _LEFT.id == ReconResult.left_record_id)
        .outerjoin(_RIGHT, _RIGHT.id == ReconResult.right_record_id)
        .outerjoin(_ORIGINAL, _ORIGINAL.id == ReconResult.original_record_id)
        .where(ReconResult.leg_id == chosen.leg_id)
    )
    statuses = set(chosen.statuses) | {name for name, info in STATUSES.items() if info["group"] in chosen.groups}
    if statuses:
        query = query.where(ReconResult.status.in_(statuses))
    if chosen.decision == "pending":
        query = query.where(ReconResult.decision.is_(None))
    elif chosen.decision:
        query = query.where(ReconResult.decision == chosen.decision)
    if chosen.flag == "amount":
        query = query.where(ReconResult.amount_flag.is_(True))
    elif chosen.flag == "date":
        query = query.where(ReconResult.date_flag.is_(True))
    if text := chosen.search.strip():
        # Escaped, so a % typed by the user is searched for literally.
        pattern = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(*(column.ilike(pattern, escape="\\") for record in (_LEFT, _RIGHT)
                                  for column in (record.reference, record.description, record.counterparty))))
    return query


def result_rows(session: Session, chosen: ResultFilter, sort: str = "row", descending: bool = False,
                limit: int | None = None, offset: int = 0) -> pd.DataFrame:
    if sort not in _SORTS:
        raise AppError(f"Sort must be one of: {', '.join(_SORTS)}.")
    order = _SORTS[sort].desc() if descending else _SORTS[sort].asc()
    query = _result_query(chosen).order_by(order.nulls_last(), ReconResult.id).limit(limit).offset(offset)
    result = session.execute(query)
    rows = pd.DataFrame(result.all(), columns=list(result.keys()))
    for name in ("left_amount", "right_amount"):
        rows[name] = pd.to_numeric(rows.pop(f"{name}_minor"), errors="coerce") / 100
    rows["amount_diff"] = pd.to_numeric(rows.pop("amount_diff_minor"), errors="coerce") / 100
    return rows


def count_results(session: Session, chosen: ResultFilter) -> int:
    return session.scalar(select(func.count()).select_from(_result_query(chosen).subquery())) or 0


def get_leg(session: Session, leg_id: int) -> ReconLeg:
    leg = session.get(ReconLeg, leg_id)
    if leg is None:
        raise NotFound(f"Comparison {leg_id} was not found.")
    return leg


def review_progress(session: Session, leg_id: int) -> dict[str, int]:
    """Decisions on the possible matches, and how many of all open items have been dealt with."""
    rows = session.execute(select(ReconResult.status, ReconResult.decision, func.count()).where(
        ReconResult.leg_id == leg_id, ReconResult.status.not_in(MATCHED)).group_by(ReconResult.status, ReconResult.decision)).all()
    possible = {decision or "pending": count for status, decision, count in rows if status == "review"}
    return {
        **{name: possible.get(name, 0) for name in ("pending", "accepted", "rejected")},
        "open": sum(count for _, _, count in rows), "decided": sum(count for _, decision, count in rows if decision),
    }


def decide(session: Session, result_id: int, decision: str | None, note: str | None) -> ReconResult:
    result = session.get(ReconResult, result_id)
    if result is None:
        raise NotFound(f"Result {result_id} was not found.")
    if decision not in (None, "accepted", "rejected"):
        raise AppError("Decision must be accepted, rejected or empty.")
    result.decision = decision
    result.decided_at = utc_now() if decision else None
    if note is not None:
        result.note = note.strip()[:2000] or None
    session.flush()
    return result


def accept_above(session: Session, leg_id: int, minimum: float) -> int:
    """Accept every undecided possible match at or above a score."""
    if not 0 <= minimum <= 1:
        raise AppError("The score must be between 0 and 1.")
    changed = session.execute(
        update(ReconResult).where(ReconResult.leg_id == leg_id, ReconResult.status == "review",
                                  ReconResult.decision.is_(None), ReconResult.score >= minimum)
        .values(decision="accepted", decided_at=utc_now())).rowcount
    if changed:
        log_activity(session, MODULE, "bulk_review", f"Accepted {changed} possible matches at once", leg_id=leg_id,
                     minimum_score=minimum)
    return changed


def train_matcher(progress: Progress) -> dict[str, Any]:
    from backend.ml_models.reconciliation import matcher

    with session_scope() as session:
        rows = session.execute(select(ReconResult.features, ReconResult.decision).where(
            ReconResult.decision.is_not(None), ReconResult.features.is_not(None))).all()
    decided = [{**features, "label": int(decision == "accepted")} for features, decision in rows if features]
    results = matcher.train_models(pd.DataFrame(decided, columns=[*FEATURES, "label"]), progress)
    best = max(results, key=lambda item: item["selection"])  # never by the test, which must stay a fair check
    with session_scope() as session:
        saved = {}
        for item in results:
            model = registry.save_model(
                session, module=MODULE, dataset_id=None, batch=item["batch"], algorithm=item["algorithm"], name=item["name"],
                bundle=item["bundle"], params=item["params"], metrics=item["metrics"], details=item["details"])
            saved[item["algorithm"]] = model.id
        registry.activate(session, MODULE, saved[best["algorithm"]])
        log_activity(session, MODULE, "model_trained", "Trained the matching model", best=best["name"],
                     reviewer_decisions=len(decided), roc_auc=round(float(best["metrics"]["roc_auc"]), 4))
    return {"model_ids": saved, "best_model_id": saved[best["algorithm"]], "best": best["name"]}


def delete_run(session: Session, record: ReconRun) -> None:
    session.execute(delete(ReconResult).where(ReconResult.run_id == record.id))
    session.execute(delete(ReconLeg).where(ReconLeg.run_id == record.id))
    session.delete(record)


def remove_results(session: Session, dataset: Dataset) -> None:
    run_ids = select(ReconLeg.run_id).where(or_(ReconLeg.left_dataset_id == dataset.id, ReconLeg.right_dataset_id == dataset.id))
    for record in session.scalars(select(ReconRun).where(ReconRun.id.in_(run_ids))).all():
        delete_run(session, record)


def status_label(status: str, left_name: str, right_name: str) -> str:
    return {
        "missing_right": f"Only in {left_name}", "missing_left": f"Only in {right_name}",
        "duplicate_left": f"Duplicate in {left_name}", "duplicate_right": f"Duplicate in {right_name}",
    }.get(status, STATUSES[status]["label"])
