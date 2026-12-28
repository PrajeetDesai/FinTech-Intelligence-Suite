"""Runs the whole AML analysis: patterns, account features, scores, alerts and explanations."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from backend.graph_analytics import patterns
from backend.graph_analytics.builder import AmlConfig, TransferBook
from backend.graph_analytics.features import account_features, readable
from backend.graph_analytics.guidance import PATTERNS, band
from backend.ml_models.aml import account_model

# How much each part contributes to an account's score.
WEIGHTS_WITH_MODEL = {"pattern": 0.50, "anomaly": 0.20, "model": 0.30}
WEIGHTS_WITHOUT_MODEL = {"pattern": 0.70, "anomaly": 0.30}
_SIDE_ROLE = 0.45  # taking part in a pattern counts less than being at its centre
_BEHAVIOUR_ALERTS = 10

Progress = Callable[[float, str], None]


@dataclass
class AnalysisResult:
    accounts: pd.DataFrame
    alerts: list[dict[str, Any]]
    features: pd.DataFrame
    summary: dict[str, Any]


def run_analysis(frame: pd.DataFrame, config: AmlConfig, progress: Progress,
                 model_scores: pd.Series | Callable[[pd.DataFrame], pd.Series] | None = None) -> AnalysisResult:
    """``model_scores`` is optional: a score per account, or a function that scores the features."""
    progress(0.05, "Building the transfer network")
    book = TransferBook(frame)
    progress(0.12, "Tracing money that returns to its origin")
    cycles, cycle_cap = patterns.circular_flows(book, config)
    cycle_rows = {row for finding in cycles for row in finding.rows}
    progress(0.24, "Looking for sudden many-to-one and one-to-many bursts")
    fans, payroll_rows, set_aside = patterns.fan_patterns(book, config)
    progress(0.32, "Following rapid chains")
    chains, chain_cap = patterns.rapid_chains(book, config, cycle_rows)
    progress(0.40, "Checking amounts near the threshold and quiet accounts")
    near = patterns.structuring(book, config, payroll_rows)
    dormant = patterns.dormant_accounts(book, config)
    findings = [*cycles, *chains, *fans, *near, *dormant]
    progress(0.48, "Measuring each account's place in the network")
    features = account_features(book, config)
    progress(0.72, "Searching for unusual relationships")
    explained = {row for finding in findings for row in finding.rows}
    findings += patterns.unusual_links(book, config, explained)
    progress(0.82, "Scoring accounts")
    if callable(model_scores):
        model_scores = model_scores(features)
    peers = account_model.compare_with_peers(features)
    scores = _score_accounts(book, features, peers[0], findings, model_scores)
    findings += _behaviour_findings(book, features, peers, scores, findings)

    progress(0.92, "Writing explanations")
    alerts = _alerts(book, findings)
    _add_reasons(features, peers, scores, alerts)
    summary = _summary(book, scores, alerts, set_aside, cycle_cap or chain_cap, model_scores is not None)
    return AnalysisResult(scores, alerts, features, summary)


def _score_accounts(book: TransferBook, features: pd.DataFrame, relative: pd.DataFrame,
                    findings: list[patterns.Finding], model_scores: pd.Series | None) -> pd.DataFrame:
    clear = np.ones(book.size)  # chance that none of the patterns matters
    for finding in findings:
        for account in set(finding.accounts):
            clear[account] *= 1 - finding.strength
        for account in set(finding.side_accounts) - set(finding.accounts):
            clear[account] *= 1 - _SIDE_ROLE * finding.strength
    table = pd.DataFrame(index=features.index)
    table["pattern_score"] = (1 - clear) * 100
    table["anomaly_score"] = account_model.anomaly_scores(relative)
    if model_scores is None:
        table["model_score"] = np.nan
        weights = WEIGHTS_WITHOUT_MODEL
    else:
        table["model_score"] = model_scores.reindex(features.index).to_numpy() * 100
        weights = WEIGHTS_WITH_MODEL
    table["risk_score"] = sum(weight * table[f"{name}_score"] for name, weight in weights.items()).round(1)
    table["band"] = [band(score) for score in table["risk_score"]]
    table["community"] = book.communities
    return table


def _behaviour_findings(book: TransferBook, features: pd.DataFrame, peers: tuple[pd.DataFrame, pd.DataFrame],
                        scores: pd.DataFrame, findings: list[patterns.Finding]) -> list[patterns.Finding]:
    """Raise accounts that match no pattern but still behave very differently from the rest."""
    covered = {account for finding in findings for account in (*finding.accounts, *finding.side_accounts)}
    results = []
    for name, row in scores.sort_values("anomaly_score", ascending=False).iterrows():
        if row["anomaly_score"] < 90 or len(results) >= _BEHAVIOUR_ALERTS:
            break
        account = int(np.searchsorted(book.accounts, name))
        traits = account_model.unusual_traits(features, *peers, str(name))
        if account in covered or not traits:
            continue
        rows = np.concatenate([book.sent[account], book.received[account]])
        largest = rows[np.argsort(-book.amount[rows])][:20]
        described = "; ".join(f"{trait['label'].lower()}: {readable(trait['feature'], trait['value'])} "
                              f"(typical {readable(trait['feature'], trait['typical'])})" for trait in traits)
        results.append(patterns.Finding(
            "behaviour", [account], sorted(int(row) for row in largest), 0.25 + 0.0025 * row["anomaly_score"],
            f"{name} behaves unlike similar accounts",
            f"{name} is among the most unusual 2% of accounts when compared with others of similar activity. "
            f"It stands out for {described}.",
            {"anomaly_score": float(row["anomaly_score"]), "traits": traits}))
    return results


def _alerts(book: TransferBook, findings: list[patterns.Finding]) -> list[dict[str, Any]]:
    alerts = []
    for finding in findings:
        rows = sorted(set(finding.rows))
        value = float(book.amount[rows].sum())
        # Larger sums rise slightly in the queue: up to 10 points between ₹50 thousand and ₹50 lakh.
        size_points = 10 * np.clip((np.log10(max(value, 1)) - 4.7) / 2.0, 0, 1)
        score = float(np.clip(finding.strength * 90 + size_points, 0, 100))
        members = [*finding.accounts, *(a for a in finding.side_accounts if a not in finding.accounts)]
        alerts.append({
            "pattern": finding.pattern, "score": round(score, 1), "severity": band(score), "title": finding.title,
            "explanation": finding.explanation, "accounts": [book.name(account) for account in members],
            "central": len(finding.accounts), "transaction_ids": [int(book.frame["id"].iat[row]) for row in rows],
            "metrics": {**finding.metrics, "central_accounts": len(finding.accounts)}, "amount": value,
            "first_seen": book.when(rows[0]), "last_seen": book.when(rows[-1]), "rows": rows,
        })
    alerts.sort(key=lambda alert: alert["score"], reverse=True)
    for number, alert in enumerate(alerts, start=1):
        alert["code"] = f"ALT-{number:04d}"
    return alerts


def _add_reasons(features: pd.DataFrame, peers: tuple[pd.DataFrame, pd.DataFrame], scores: pd.DataFrame,
                 alerts: list[dict[str, Any]]) -> None:
    reasons: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for alert in alerts:
        for position, account in enumerate(alert["accounts"]):
            central = position < alert["central"]
            reasons[account].append({
                "kind": "pattern", "code": alert["code"], "central": central,
                "text": alert["title"] if central else f"Took part in: {alert['title']}"})
    for name in scores.index[(scores["anomaly_score"] >= 60) | (scores["risk_score"] >= 30)]:
        for trait in account_model.unusual_traits(features, *peers, str(name)):
            reasons[str(name)].append({
                "kind": "behaviour",
                "text": f"{trait['label']}: {readable(trait['feature'], trait['value'])}. Similar accounts: "
                        f"{readable(trait['feature'], trait['typical'])}"})
    scores["reasons"] = [reasons.get(str(name), []) for name in scores.index]


def _summary(book: TransferBook, scores: pd.DataFrame, alerts: list[dict[str, Any]], set_aside: list[int],
             capped: bool, has_model: bool) -> dict[str, Any]:
    frame = book.frame
    weekly = pd.Series([alert["first_seen"].normalize() for alert in alerts], dtype="datetime64[ns]")
    summary = {
        "accounts": book.size,
        "transfers": len(frame),
        "value": float(book.amount.sum()),
        "links": len(book.edges),
        "communities": int(book.communities.max()) + 1,
        "period_start": frame["timestamp"].min(),
        "period_end": frame["timestamp"].max(),
        "bands": {name: int((scores["band"] == name).sum()) for name in ("urgent", "high", "medium", "low")},
        "score_histogram": np.histogram(scores["risk_score"], bins=20, range=(0, 100))[0],
        "alerts": len(alerts),
        "alerts_by_pattern": [
            {"pattern": name, "label": PATTERNS[name]["label"], "count": count}
            for name, count in Counter(alert["pattern"] for alert in alerts).most_common()
        ],
        "alerts_by_severity": dict(Counter(alert["severity"] for alert in alerts)),
        "alert_weeks": _by_week(weekly),
        "set_aside": [book.name(account) for account in set_aside],
        "search_capped": capped,
        "used_model": has_model,
        "weights": WEIGHTS_WITH_MODEL if has_model else WEIGHTS_WITHOUT_MODEL,
    }
    if (frame["label_suspicious"] == 1).any():
        summary["planted"] = _compare_with_labels(frame, scores, alerts)
    return summary


def _by_week(days: pd.Series) -> list[dict[str, Any]]:
    if days.empty:
        return []
    week = days - pd.to_timedelta(days.dt.dayofweek, unit="D")
    counts = week.value_counts().sort_index()
    full = pd.date_range(counts.index.min(), counts.index.max(), freq="7D")
    return [{"week": when, "count": int(counts.get(when, 0))} for when in full]


def _compare_with_labels(frame: pd.DataFrame, scores: pd.DataFrame, alerts: list[dict[str, Any]]) -> dict[str, Any]:
    """Only possible when the file carries labels, as the synthetic sample does."""
    labelled = (frame["label_suspicious"] == 1).to_numpy()
    covered = np.zeros(len(frame), dtype=bool)
    useful = 0
    for alert in alerts:
        covered[alert["rows"]] = True
        useful += labelled[alert["rows"]].mean() >= 0.5
    result: dict[str, Any] = {
        "transfers": int(labelled.sum()),
        "found": int((covered & labelled).sum()),
        "recall": float((covered & labelled).sum() / labelled.sum()),
        "alerts_on_target": int(useful),
        "alert_precision": useful / len(alerts) if alerts else None,
        "patterns": [],
    }
    if frame["pattern_tag"].notna().any():
        tags = frame["pattern_tag"].astype(object)
        for tag in tags.dropna().unique():
            mask = (tags == tag).to_numpy()
            result["patterns"].append({"tag": str(tag), "transfers": int(mask.sum()), "found": int((covered & mask).sum())})
    return result
