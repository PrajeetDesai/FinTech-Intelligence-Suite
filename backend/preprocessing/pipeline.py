"""Raw file + column mapping in, clean typed rows + a validation report out."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from backend.errors import AppError
from backend.preprocessing import cleaning, privacy
from backend.preprocessing.column_mapping import Mapping, check_mapping
from backend.preprocessing.schemas import SCHEMAS, Schema
from backend.serialize import records, to_native

_TEXT_LIMIT = {"id": 80, "account": 80, "category": 60, "text": 300}
_MAX_AMOUNT = 1e12
_CURRENCY_CODES = {"₹": "INR", "RS": "INR", "RS.": "INR", "RUPEE": "INR", "RUPEES": "INR", "INDIAN RUPEE": "INR",
                   "$": "USD", "US$": "USD", "US DOLLAR": "USD", "€": "EUR", "EURO": "EUR", "£": "GBP"}


@dataclass
class ImportOptions:
    date_order: str = "auto"  # auto | DMY | MDY | ISO
    status_values: dict[str, str] = field(default_factory=dict)  # file value -> SUCCESS / FAILED / IGNORE
    mask_columns: list[str] | None = None  # None masks every column that looks personal
    flip_sign: bool = False  # reconciliation: the file shows money in as negative


@dataclass
class Prepared:
    frame: pd.DataFrame
    report: dict[str, Any]
    source_columns: list[str]


class _Issues:
    """Collects findings and keeps a few example line numbers for each."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, severity: str, message: str, rows: pd.Series | None = None,
            field_name: str | None = None, count: int | None = None) -> None:
        if rows is not None:
            count = int(rows.sum())
            if count == 0:
                return
        lines = [int(index) + 2 for index in rows[rows].index[:5]] if rows is not None else []
        self.items.append({"severity": severity, "field": field_name, "message": message,
                           "count": count, "lines": lines})


def prepare(module: str, raw: pd.DataFrame, mapping: Mapping, options: ImportOptions | None = None) -> Prepared:
    schema = SCHEMAS[module]
    options = options or ImportOptions()
    if options.date_order.upper() not in {"AUTO", "DMY", "MDY", "ISO"}:
        raise AppError("Date order must be auto, DMY, MDY or ISO.")
    columns = check_mapping(mapping, list(raw.columns), schema)
    issues = _Issues()
    if raw.attrs.get("skipped_lines"):
        issues.add("warning", "Lines with too many columns were left out",
                   count=int(raw.attrs["skipped_lines"]))

    # Known labels and matched amounts are never personal, so only the mapped columns are scanned.
    mapped = [column for column in columns.values() if column]
    findings = privacy.scan(raw[mapped])
    to_mask = {item["column"] for item in findings} if options.mask_columns is None else set(options.mask_columns)
    for item in findings:
        item["masked"] = item["column"] in to_mask

    clean, field_stats, date_order = _parse_fields(raw, columns, schema, options, to_mask)
    rejected = pd.Series(False, index=raw.index)
    status_values: list[dict] = []

    if module in ("upi", "upi_scoring"):
        rejected, status_values = _check_upi(raw, clean, columns, options, issues, scoring=module == "upi_scoring")
    elif module == "aml":
        rejected = _check_aml(clean, columns, issues)
    else:
        clean, rejected = _check_recon(clean, issues, options)

    frame = clean.loc[~rejected].copy()
    time_column = "txn_date" if module == "recon" else "timestamp"
    period = frame[time_column] if not frame.empty else pd.Series(dtype="datetime64[ns]")
    if len(period) > 20 and period.min().normalize() == period.max().normalize():
        issues.add("info", "Every row has the same date. Check that the right date column is chosen", count=len(period))
    report = {
        "rows_total": len(raw),
        "rows_accepted": len(frame),
        "rows_rejected": int(rejected.sum()),
        "can_import": not frame.empty,
        "date_order": date_order,
        "period_start": to_native(period.min()) if len(period) else None,
        "period_end": to_native(period.max()) if len(period) else None,
        "fields": field_stats,
        "issues": issues.items,
        "privacy": findings,
        "status_values": status_values,
        "preview": records(_preview(frame, module)),
    }
    return Prepared(frame.reset_index(drop=True), to_native(report), list(raw.columns))


def _parse_fields(raw: pd.DataFrame, columns: Mapping, schema: Schema, options: ImportOptions,
                  to_mask: set[str]) -> tuple[pd.DataFrame, list[dict], str]:
    clean = pd.DataFrame(index=raw.index)
    stats = []
    date_order = "ISO"
    for item in schema.fields:
        column = columns[item.name]
        if column is None:
            clean[item.name] = None
            continue
        source = raw[column]
        text = cleaning.as_text(source)
        if column in to_mask and item.kind in {"id", "account", "text", "category"}:
            parsed = privacy.mask(source)
        elif item.kind == "datetime":
            parsed, date_order = cleaning.parse_datetime(source, options.date_order)
        elif item.kind == "time":
            parsed = cleaning.parse_time_of_day(source)
        elif item.kind in {"amount", "number"}:
            parsed = cleaning.parse_amount(source)
            parsed = parsed.where(parsed.abs() < _MAX_AMOUNT)
        elif item.kind == "status":
            parsed = _parse_status(source, options.status_values)
        elif item.kind == "flag":
            parsed = cleaning.parse_flag(source)
        elif item.kind == "direction":
            parsed = cleaning.parse_direction(source)
        elif item.kind == "category":
            parsed = cleaning.clean_category(source).str.slice(0, _TEXT_LIMIT["category"])
        else:
            parsed = text.str.slice(0, _TEXT_LIMIT[item.kind])
        clean[item.name] = parsed
        filled = int(text.notna().sum())
        stats.append({
            "field": item.name,
            "label": item.label,
            "column": column,
            "filled": filled / len(raw),
            "readable": float(parsed[text.notna()].notna().mean()) if filled else 0.0,
            "distinct": int(text.nunique()),
            "example": next(iter(parsed.dropna().head(1).map(str)), None),
        })
    if "time_part" in clean:
        offset = clean.pop("time_part")
        if columns.get("time_part"):
            clean["timestamp"] = clean["timestamp"].dt.normalize() + pd.to_timedelta(offset).fillna(pd.Timedelta(0))
    return clean, stats, date_order


def _parse_status(source: pd.Series, overrides: dict[str, str]) -> pd.Series:
    parsed = cleaning.parse_status(source)
    if overrides:
        chosen = cleaning.as_text(source).map({key: value.upper() for key, value in overrides.items()})
        parsed = parsed.mask(chosen.isin(["SUCCESS", "FAILED"]), chosen).mask(chosen.eq("IGNORE"), None)
    return parsed


def _check_upi(raw: pd.DataFrame, clean: pd.DataFrame, columns: Mapping, options: ImportOptions,
               issues: _Issues, scoring: bool) -> tuple[pd.Series, list[dict]]:
    _number_rows(clean, columns)
    no_time = clean["timestamp"].isna()
    bad_amount = clean["amount"].isna() | (clean["amount"] <= 0)
    no_status = clean["status"].isna() & (not scoring)
    no_id = clean["txn_id"].isna()
    duplicate = clean["txn_id"].notna() & clean["txn_id"].duplicated(keep="first")
    issues.add("error", "No readable date and time; row left out", no_time, "timestamp")
    issues.add("error", "Amount is missing, zero, negative or unreadable; row left out", bad_amount, "amount")
    issues.add("error", "Status is pending or not recognised; row left out", no_status, "status")
    issues.add("error", "Transaction ID is blank; row left out", no_id, "txn_id")
    issues.add("warning", "Repeated transaction ID; only the first row is kept", duplicate, "txn_id")
    for name in ("payer_bank", "payee_bank"):
        blank = clean[name].isna()
        issues.add("warning", "Bank is blank; shown as 'Unknown'", blank, name)
        clean[name] = clean[name].fillna("Unknown")
    if columns["failure_reason"]:
        issues.add("info", "Failed payment without a reason",
                   clean["status"].eq("FAILED") & clean["failure_reason"].isna(), "failure_reason")
        clean["failure_reason"] = clean["failure_reason"].where(clean["status"].eq("FAILED"))
    issues.add("info", "Amount above the usual UPI limit of ₹5,00,000", clean["amount"] > 500_000, "amount")

    if not columns["status"]:
        return no_time | bad_amount | no_status | no_id | duplicate, []
    text = cleaning.as_text(raw[columns["status"]])
    resolved = _parse_status(raw[columns["status"]], options.status_values)
    values = [
        {"value": value, "count": int(count),
         "meaning": to_native(resolved[text == value].iloc[0]) or "IGNORE"}
        for value, count in text.value_counts().head(30).items()
    ]
    return no_time | bad_amount | no_status | no_id | duplicate, values


def _number_rows(clean: pd.DataFrame, columns: Mapping) -> None:
    if not columns["txn_id"]:
        clean["txn_id"] = "LINE-" + (clean.index + 2).astype(str)


def _check_aml(clean: pd.DataFrame, columns: Mapping, issues: _Issues) -> pd.Series:
    _number_rows(clean, columns)
    no_time = clean["timestamp"].isna()
    bad_amount = clean["amount"].isna() | (clean["amount"] <= 0)
    no_account = clean["from_account"].isna() | clean["to_account"].isna()
    same_account = ~no_account & (clean["from_account"] == clean["to_account"])
    no_id = clean["txn_id"].isna()
    duplicate = clean["txn_id"].notna() & clean["txn_id"].duplicated(keep="first")
    issues.add("error", "No readable date and time; row left out", no_time, "timestamp")
    issues.add("error", "Amount is missing, zero, negative or unreadable; row left out", bad_amount, "amount")
    issues.add("error", "One of the two accounts is blank; row left out", no_account, "from_account")
    issues.add("error", "Transaction ID is blank; row left out", no_id, "txn_id")
    issues.add("warning", "Sender and receiver are the same account; row left out", same_account, "to_account")
    issues.add("warning", "Repeated transaction ID; only the first row is kept", duplicate, "txn_id")
    return no_time | bad_amount | no_account | same_account | no_id | duplicate


def _check_recon(clean: pd.DataFrame, issues: _Issues, options: ImportOptions) -> tuple[pd.DataFrame, pd.Series]:
    debit, credit, direction = clean.pop("debit"), clean.pop("credit"), pd.to_numeric(clean.pop("direction"))
    amount = pd.to_numeric(clean["amount"], errors="coerce")
    if direction.notna().any():
        issues.add("warning", "Dr / Cr marker is blank or not recognised; the amount is used as written",
                   direction.isna() & amount.notna(), "direction")
        amount = (amount.abs() * direction).fillna(amount)
    if debit.notna().any() or credit.notna().any():
        split = pd.to_numeric(credit).fillna(0).abs() - pd.to_numeric(debit).fillna(0).abs()
        amount = amount.fillna(split.where(debit.notna() | credit.notna()))
        both = (pd.to_numeric(debit).fillna(0) != 0) & (pd.to_numeric(credit).fillna(0) != 0)
        issues.add("warning", "Row has both a debit and a credit; the difference is used", both, "debit")
    if options.flip_sign:
        amount = -amount
    no_date, no_amount = clean["txn_date"].isna(), amount.isna()
    issues.add("error", "No readable date; row left out", no_date, "txn_date")
    issues.add("error", "Amount is missing or unreadable; row left out", no_amount, "amount")
    issues.add("info", "Amount is zero", amount.eq(0), "amount")

    clean["txn_date"] = clean["txn_date"].dt.normalize()
    clean["amount_minor"] = np.round(amount.fillna(0) * 100).astype("int64")
    currency = clean["currency"].astype(object).where(clean["currency"].notna(), "INR").str.upper()
    clean["currency"] = currency.replace(_CURRENCY_CODES).str.slice(0, 8)
    found = sorted(clean["currency"].unique())
    if len(found) > 1:
        issues.add("warning", f"More than one currency ({', '.join(found[:5])}). Only records in the same currency are "
                              "matched, and totals are added up without converting", count=len(clean))
    clean["ref_norm"] = cleaning.normalise_reference(clean["reference"])
    clean["row_number"] = clean.index + 2
    keys = ["ref_norm", "amount_minor", "txn_date"]
    repeated = clean["ref_norm"].ne("") & clean.duplicated(keys, keep="first")
    issues.add("info", "Same reference, amount and date as an earlier row; checked again during matching",
               repeated, "reference")
    return clean.drop(columns="amount"), no_date | no_amount


def _preview(frame: pd.DataFrame, module: str) -> pd.DataFrame:
    head = frame.head(6).copy()
    if module == "recon":
        head["amount"] = head["amount_minor"] / 100
        head = head[["txn_date", "reference", "amount", "currency", "description", "counterparty"]]
    return head.dropna(axis=1, how="all")
