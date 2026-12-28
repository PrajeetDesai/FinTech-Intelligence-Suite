"""SQLAlchemy tables.

Shared tables (datasets, models, reports, history, jobs) carry a ``module`` column. Every
project keeps its own transaction and result tables, so no project reads another's data.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# SQLite only auto-increments a plain INTEGER primary key.
BigKey = BigInteger().with_variant(Integer, "sqlite")


def utc_now() -> datetime:
    """Naive UTC, so SQLite and PostgreSQL store and return the same value."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


# --------------------------------------------------------------------------- shared tables
class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[int] = mapped_column(primary_key=True)
    module: Mapped[str] = mapped_column(String(16), index=True)
    name: Mapped[str] = mapped_column(String(160))
    origin: Mapped[str] = mapped_column(String(16))  # "synthetic" or "upload"
    role: Mapped[str | None] = mapped_column(String(40))
    source_file: Mapped[str | None] = mapped_column(String(255))
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    period_start: Mapped[datetime | None] = mapped_column(DateTime)
    period_end: Mapped[datetime | None] = mapped_column(DateTime)
    mapping: Mapped[dict] = mapped_column(JSON, default=dict)
    quality: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class Upload(Base):
    """A file that was received but not imported yet (waiting for its column mapping)."""

    __tablename__ = "uploads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    module: Mapped[str] = mapped_column(String(16))
    filename: Mapped[str] = mapped_column(String(255))
    path: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class MappingTemplate(Base):
    """Remembers how a file layout was mapped, so the same layout maps itself next time."""

    __tablename__ = "mapping_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    module: Mapped[str] = mapped_column(String(16))
    signature: Mapped[str] = mapped_column(String(64), index=True)
    mapping: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class TrainedModel(Base):
    __tablename__ = "trained_models"

    id: Mapped[int] = mapped_column(primary_key=True)
    module: Mapped[str] = mapped_column(String(16), index=True)
    dataset_id: Mapped[int | None] = mapped_column(Integer)
    batch: Mapped[str] = mapped_column(String(36), index=True)  # models trained together
    algorithm: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    artifact_path: Mapped[str] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class PredictionLog(Base):
    __tablename__ = "prediction_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    module: Mapped[str] = mapped_column(String(16), index=True)
    model_id: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))  # "single" or "batch"
    row_count: Mapped[int] = mapped_column(Integer, default=1)
    request: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class ReportFile(Base):
    __tablename__ = "report_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    module: Mapped[str] = mapped_column(String(16), index=True)
    dataset_id: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(40))
    format: Mapped[str] = mapped_column(String(8))
    filename: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class Activity(Base):
    __tablename__ = "activity_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    module: Mapped[str] = mapped_column(String(16), index=True)
    action: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(255))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    module: Mapped[str] = mapped_column(String(16), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(String(255), default="")
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


# --------------------------------------------------------------------------- project 1: UPI
class UpiTransaction(Base):
    __tablename__ = "upi_transactions"
    __table_args__ = (Index("ix_upi_txn_dataset_time", "dataset_id", "timestamp"),)

    id: Mapped[int] = mapped_column(BigKey, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    txn_id: Mapped[str] = mapped_column(String(80))
    timestamp: Mapped[datetime] = mapped_column(DateTime)
    amount: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(12))
    payer_bank: Mapped[str] = mapped_column(String(80))
    payee_bank: Mapped[str] = mapped_column(String(80))
    payer_id: Mapped[str | None] = mapped_column(String(80))
    payee_id: Mapped[str | None] = mapped_column(String(80))
    psp_app: Mapped[str | None] = mapped_column(String(80))
    txn_type: Mapped[str | None] = mapped_column(String(60))
    merchant_category: Mapped[str | None] = mapped_column(String(80))
    device_type: Mapped[str | None] = mapped_column(String(60))
    network_type: Mapped[str | None] = mapped_column(String(60))
    state: Mapped[str | None] = mapped_column(String(80))
    failure_reason: Mapped[str | None] = mapped_column(String(160))
    response_ms: Mapped[float | None] = mapped_column(Float)
    anomaly_label: Mapped[int | None] = mapped_column(Integer)


class UpiAnomalyRun(Base):
    __tablename__ = "upi_anomaly_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class UpiAnomaly(Base):
    __tablename__ = "upi_anomalies"

    id: Mapped[int] = mapped_column(BigKey, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("upi_anomaly_runs.id", ondelete="CASCADE"), index=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("upi_transactions.id", ondelete="CASCADE"), index=True)
    score: Mapped[float] = mapped_column(Float)
    category: Mapped[str] = mapped_column(String(40))
    reasons: Mapped[list] = mapped_column(JSON, default=list)


# --------------------------------------------------------------------------- project 2: AML
class AmlTransaction(Base):
    __tablename__ = "aml_transactions"
    __table_args__ = (Index("ix_aml_txn_dataset_time", "dataset_id", "timestamp"),)

    id: Mapped[int] = mapped_column(BigKey, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    txn_id: Mapped[str] = mapped_column(String(80))
    timestamp: Mapped[datetime] = mapped_column(DateTime)
    from_account: Mapped[str] = mapped_column(String(80))
    to_account: Mapped[str] = mapped_column(String(80))
    amount: Mapped[float] = mapped_column(Float)
    channel: Mapped[str | None] = mapped_column(String(60))
    from_region: Mapped[str | None] = mapped_column(String(80))
    to_region: Mapped[str | None] = mapped_column(String(80))
    label_suspicious: Mapped[int | None] = mapped_column(Integer)
    pattern_tag: Mapped[str | None] = mapped_column(String(60))


class AmlAnalysis(Base):
    __tablename__ = "aml_analyses"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class AmlAccountScore(Base):
    __tablename__ = "aml_account_scores"
    __table_args__ = (Index("ix_aml_score_analysis_account", "analysis_id", "account"),)

    id: Mapped[int] = mapped_column(BigKey, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("aml_analyses.id", ondelete="CASCADE"))
    account: Mapped[str] = mapped_column(String(80))
    risk_score: Mapped[float] = mapped_column(Float)
    band: Mapped[str] = mapped_column(String(12))
    pattern_score: Mapped[float] = mapped_column(Float)
    anomaly_score: Mapped[float] = mapped_column(Float)
    model_score: Mapped[float | None] = mapped_column(Float)
    community: Mapped[int | None] = mapped_column(Integer)
    features: Mapped[dict] = mapped_column(JSON, default=dict)
    reasons: Mapped[list] = mapped_column(JSON, default=list)


class AmlAlert(Base):
    """A pattern that a person should look at. It is an indicator, never a finding of crime."""

    __tablename__ = "aml_alerts"

    id: Mapped[int] = mapped_column(BigKey, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("aml_analyses.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(24))
    pattern: Mapped[str] = mapped_column(String(40), index=True)
    severity: Mapped[str] = mapped_column(String(12))
    score: Mapped[float] = mapped_column(Float)
    title: Mapped[str] = mapped_column(String(255))
    explanation: Mapped[str] = mapped_column(Text)
    accounts: Mapped[list] = mapped_column(JSON, default=list)
    transaction_ids: Mapped[list] = mapped_column(JSON, default=list)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    first_seen: Mapped[datetime | None] = mapped_column(DateTime)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class AmlNote(Base):
    __tablename__ = "aml_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("aml_alerts.id", ondelete="CASCADE"), index=True)
    author: Mapped[str] = mapped_column(String(80))
    body: Mapped[str] = mapped_column(Text, default="")
    status_from: Mapped[str | None] = mapped_column(String(20))
    status_to: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


# --------------------------------------------------------------------------- project 3: reconciliation
class ReconRecord(Base):
    __tablename__ = "recon_records"
    __table_args__ = (Index("ix_recon_record_key", "dataset_id", "ref_norm", "amount_minor"),)

    id: Mapped[int] = mapped_column(BigKey, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    row_number: Mapped[int] = mapped_column(Integer)  # line in the source file
    reference: Mapped[str | None] = mapped_column(String(160))
    ref_norm: Mapped[str] = mapped_column(String(160), default="")
    txn_date: Mapped[date] = mapped_column(Date)
    amount_minor: Mapped[int] = mapped_column(BigInteger)  # paise, so comparisons are exact
    description: Mapped[str | None] = mapped_column(String(500))
    counterparty: Mapped[str | None] = mapped_column(String(300))
    currency: Mapped[str] = mapped_column(String(8), default="INR")
    truth_id: Mapped[str | None] = mapped_column(String(80))


class ReconRun(Base):
    __tablename__ = "recon_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    anchor_dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class ReconLeg(Base):
    """One comparison inside a run: the anchor file against one other file."""

    __tablename__ = "recon_legs"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_runs.id", ondelete="CASCADE"), index=True)
    left_dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    right_dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(200))
    summary: Mapped[dict] = mapped_column(JSON, default=dict)


class ReconResult(Base):
    __tablename__ = "recon_results"
    __table_args__ = (Index("ix_recon_result_leg_status", "leg_id", "status"),)

    id: Mapped[int] = mapped_column(BigKey, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_runs.id", ondelete="CASCADE"), index=True)
    leg_id: Mapped[int] = mapped_column(ForeignKey("recon_legs.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(24))
    stage: Mapped[str] = mapped_column(String(24))
    left_record_id: Mapped[int | None] = mapped_column(BigInteger)
    right_record_id: Mapped[int | None] = mapped_column(BigInteger)
    original_record_id: Mapped[int | None] = mapped_column(BigInteger)  # what a duplicate repeats
    score: Mapped[float | None] = mapped_column(Float)
    amount_diff_minor: Mapped[int | None] = mapped_column(BigInteger)
    date_diff_days: Mapped[int | None] = mapped_column(Integer)
    amount_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    date_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    cause: Mapped[str | None] = mapped_column(String(60))
    explanation: Mapped[str] = mapped_column(Text, default="")
    features: Mapped[dict | None] = mapped_column(JSON)  # lets later decisions train the matcher
    decision: Mapped[str | None] = mapped_column(String(12))  # "accepted" or "rejected"
    note: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)


# SQLite may give a new row the number of a deleted one. Cached results and old links would then
# silently belong to the wrong dataset, so numbers are never reused (PostgreSQL never does).
for _table in Base.metadata.tables.values():
    if isinstance(_table.primary_key.columns[0].type, Integer):
        _table.dialect_options["sqlite"]["autoincrement"] = True
