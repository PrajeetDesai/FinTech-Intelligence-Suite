"""Detectors for transfer patterns that deserve a closer look.

A match is an indicator for human review. Every pattern here also has ordinary explanations, and
those are shown next to each alert (see ``guidance.py``).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from backend.formatting import rupees as money
from backend.graph_analytics.builder import AmlConfig, TransferBook

_STEP_LIMIT = 400_000  # stops a search on extremely dense data; reaching it is reported


@dataclass
class Finding:
    pattern: str
    accounts: list[int]  # central accounts first, in the order money moved
    rows: list[int]
    strength: float  # 0 to 1
    title: str
    explanation: str
    metrics: dict[str, Any] = field(default_factory=dict)
    side_accounts: list[int] = field(default_factory=list)  # took part, but are not the focus


def _span(hours: float) -> str:
    if hours < 48:
        return f"{max(1, round(hours))} hour{'s' if round(hours) != 1 else ''}"
    return f"{round(hours / 24)} days"


def _day(when: pd.Timestamp) -> str:
    return f"{when.day} {when:%b %Y}"


# --------------------------------------------------------------------------- circular movement
def circular_flows(book: TransferBook, config: AmlConfig) -> tuple[list[Finding], bool]:
    """Follow money forward in time and report when most of it returns to the account it left."""
    window = config.cycle_days * 24
    used: set[int] = set()
    loops: dict[frozenset[int], list[list[int]]] = defaultdict(list)
    steps = 0

    for first in range(len(book.amount)):
        if book.amount[first] < config.min_amount or first in used:
            continue
        origin, deadline = int(book.source[first]), book.hours[first] + window
        best: list[int] | None = None
        stack: list[list[int]] = [[first]]
        while stack and steps < _STEP_LIMIT:
            path = stack.pop()
            last = path[-1]
            visited = {origin, *(int(book.target[row]) for row in path)}
            amount = book.amount[last]
            for row in book.sent_between(int(book.target[last]), book.hours[last], deadline):
                steps += 1
                row = int(row)
                if row in used or not config.min_kept_share * amount <= book.amount[row] <= 1.03 * amount:
                    continue
                target = int(book.target[row])
                if target == origin and len(path) >= 2:
                    if best is None or len(path) + 1 > len(best):
                        best = [*path, row]
                elif target not in visited and len(path) + 1 < config.cycle_max_accounts:
                    stack.append([*path, row])
        if best:
            used.update(best)
            loops[frozenset(int(book.source[row]) for row in best)].append(best)

    findings = []
    for rounds in loops.values():
        first_round = rounds[0]
        order = [int(book.source[row]) for row in first_round]
        kept = float(np.mean([book.amount[path[-1]] / book.amount[path[0]] for path in rounds]))
        hours = float(np.mean([book.hours[path[-1]] - book.hours[path[0]] for path in rounds]))
        sent = sum(book.amount[path[0]] for path in rounds)
        strength = min(1.0, 0.52 + 0.28 * kept + 0.10 * (hours <= 96) + 0.10 * (len(rounds) > 1))
        start = book.name(order[0])
        text = (f"{money(book.amount[first_round[0]])} left {start} on {_day(book.when(first_round[0]))}, passed through "
                f"{len(order) - 1} other accounts and came back {_span(hours)} later. "
                f"{kept:.0%} of the money returned.")
        if len(rounds) > 1:
            text += f" The same loop ran {len(rounds)} times, moving {money(sent)} in total."
        findings.append(Finding(
            "circular", order, [row for path in rounds for row in path], strength,
            f"Money returned to {start} through {len(order) - 1} accounts", text,
            {"accounts_in_loop": len(order), "times_repeated": len(rounds), "share_returned": kept,
             "average_hours": hours, "amount_sent": sent}))
    return findings, steps >= _STEP_LIMIT


# --------------------------------------------------------------------------- rapid chains
def rapid_chains(book: TransferBook, config: AmlConfig, ignore: set[int]) -> tuple[list[Finding], bool]:
    """Find money hurried through a line of accounts, each passing most of it on within hours."""
    used = set(ignore)
    findings: list[Finding] = []
    steps = 0
    for first in range(len(book.amount)):
        if first in used or book.amount[first] < config.min_amount:
            continue
        best = [first]
        stack: list[list[int]] = [[first]]
        while stack and steps < _STEP_LIMIT:
            path = stack.pop()
            if len(path) > len(best):
                best = path
            last = path[-1]
            visited = {int(book.source[path[0]]), *(int(book.target[row]) for row in path)}
            amount = book.amount[last]
            for row in book.sent_between(int(book.target[last]), book.hours[last], book.hours[last] + config.chain_hours):
                steps += 1
                row = int(row)
                if (row not in used and int(book.target[row]) not in visited and len(path) < 12
                        and config.min_kept_share * amount <= book.amount[row] <= 1.03 * amount):
                    stack.append([*path, row])
        if len(best) + 1 < config.chain_min_accounts:
            continue
        used.update(best)
        order = [int(book.source[best[0]]), *(int(book.target[row]) for row in best)]
        hours = float(book.hours[best[-1]] - book.hours[best[0]])
        kept = float(book.amount[best[-1]] / book.amount[best[0]])
        strength = min(1.0, 0.45 + 0.05 * len(order) + 0.15 * kept + 0.10 * (hours / len(best) <= 8))
        findings.append(Finding(
            "chain", order, best, strength,
            f"Funds passed through {len(order)} accounts in {_span(hours)}",
            f"{money(book.amount[best[0]])} moved from {book.name(order[0])} to {book.name(order[-1])} through "
            f"{len(order) - 2} accounts in between, starting on {_day(book.when(best[0]))}. Each account passed most "
            f"of the money on within {_span(max(np.diff(book.hours[best])))}, and {kept:.0%} reached the end.",
            {"accounts_in_chain": len(order), "total_hours": hours, "share_kept": kept,
             "average_hours_per_step": hours / len(best), "amount_sent": float(book.amount[best[0]])}))
    return findings, steps >= _STEP_LIMIT


# --------------------------------------------------------------------------- fan-in and fan-out
def _busiest_window(times: np.ndarray, partners: np.ndarray, width: float) -> tuple[int, int, int]:
    """Return (start, end, distinct partners) of the window with the most different partners."""
    best, counts, distinct, left = (0, 0, 0), defaultdict(int), 0, 0
    for right, partner in enumerate(partners):
        counts[partner] += 1
        distinct += counts[partner] == 1
        while times[right] - times[left] > width:
            counts[partners[left]] -= 1
            distinct -= counts[partners[left]] == 0
            left += 1
        if distinct > best[2]:
            best = (left, right + 1, distinct)
    return best


def _pays_same_group(times: np.ndarray, partners: np.ndarray, begin: int, end: int, width: float) -> bool:
    """True when nearly the same partners appear again weeks earlier or later, as with payroll."""
    group = set(partners[begin:end].tolist())
    for left in range(len(partners)):
        if abs(times[left] - times[begin]) < 14 * 24:
            continue
        other = set(partners[(times >= times[left]) & (times <= times[left] + width)].tolist())
        if len(group & other) >= 0.5 * len(group):
            return True
    return False


def fan_patterns(book: TransferBook, config: AmlConfig) -> tuple[list[Finding], set[int], list[int]]:
    """Find sudden many-to-one and one-to-many bursts.

    Two harmless look-alikes are set aside: shops, which always have many customers, and employers,
    who pay the same people every month. Returns findings, rows of recurring payments, and the
    accounts that were set aside.
    """
    width = config.fan_days * 24
    findings: list[Finding] = []
    recurring_rows: set[int] = set()
    set_aside: list[int] = []
    for account in range(book.size):
        for pattern, rows, partners_all in (("fan_in", book.received[account], book.source),
                                            ("fan_out", book.sent[account], book.target)):
            if len(rows) < config.fan_min_accounts:
                continue
            times, partners = book.hours[rows], partners_all[rows]
            begin, end, distinct = _busiest_window(times, partners, width)
            if distinct < config.fan_min_accounts:
                continue
            chosen = rows[begin:end]
            total = float(book.amount[chosen].sum())
            usual = (len(rows) - len(chosen)) / max(1.0, (book.period_days * 24 - width) / width)
            if pattern == "fan_out" and _pays_same_group(times, partners, begin, end, width):
                recurring_rows.update(int(row) for row in rows)
                set_aside.append(account)
                continue
            if len(chosen) < 3 * usual or total < 2 * config.reporting_threshold:
                continue
            findings.append(_describe_fan(book, config, account, pattern, chosen, partners[begin:end], distinct, total, usual))
    return findings, recurring_rows, set_aside


def _describe_fan(book: TransferBook, config: AmlConfig, account: int, pattern: str, rows: np.ndarray,
                  partners: np.ndarray, distinct: int, total: float, usual: float) -> Finding:
    name = book.name(account)
    first, last = book.hours[rows[0]], book.hours[rows[-1]]
    partner_list = list(dict.fromkeys(int(p) for p in partners))
    evidence = [int(row) for row in rows]
    if pattern == "fan_in":
        onward = book.sent_between(account, last, last + 72)
        moved_on = min(1.0, float(book.amount[onward].sum()) / total)
        evidence += [int(row) for row in onward]
        text = (f"{distinct} different accounts sent {money(total)} to {name} within {_span(last - first)} from "
                f"{_day(book.when(int(rows[0])))}.")
        if moved_on >= 0.5:
            text += f" {moved_on:.0%} of it left again within three days."
        title = f"{distinct} accounts paid into {name} within {_span(last - first)}"
    else:
        earlier = book.received[account]
        times = book.hours[earlier]
        funding = earlier[(times <= first) & (times >= first - 72)]
        funded = min(1.0, float(book.amount[funding].sum()) / total)
        moved_on = funded
        evidence = [int(row) for row in funding] + evidence
        text = (f"{name} sent {money(total)} to {distinct} different accounts within {_span(last - first)} from "
                f"{_day(book.when(int(rows[0])))}.")
        if funded >= 0.5:
            text += " The money had arrived in the account shortly before."
        title = f"{name} split money across {distinct} accounts within {_span(last - first)}"
    if usual < 1:
        text += " The account normally has very few such transfers."
    strength = min(1.0, 0.40 + 0.02 * distinct + 0.25 * moved_on + 0.10 * (usual < 1))
    return Finding(pattern, [account], evidence, strength, title, text,
                   {"accounts_involved": distinct, "total_amount": total, "hours": float(last - first),
                    "usual_per_window": usual, "share_moved_on": moved_on}, partner_list)


# --------------------------------------------------------------------------- just below a threshold
def structuring(book: TransferBook, config: AmlConfig, ignore: set[int]) -> list[Finding]:
    """Find runs of transfers that all stay just below the reporting threshold."""
    low, high = 0.85 * config.reporting_threshold, config.reporting_threshold
    near = (book.amount >= low) & (book.amount < high)
    if ignore:
        near[list(ignore)] = False
    width = config.structuring_days * 24
    findings, seen = [], set()
    for account in range(book.size):
        for rows, sending in ((book.sent[account], True), (book.received[account], False)):
            rows = rows[near[rows]]
            if len(rows) < config.structuring_min_count:
                continue
            times = book.hours[rows]
            counts = np.searchsorted(times, times + width, side="right") - np.arange(len(times))
            begin = int(np.argmax(counts))
            chosen = rows[begin : begin + int(counts[begin])]
            key = frozenset(int(row) for row in chosen)
            if len(chosen) < config.structuring_min_count or any(len(key & other) >= 0.6 * len(key) for other in seen):
                continue
            seen.add(key)
            all_rows = book.sent[account] if sending else book.received[account]
            share = len(rows) / len(all_rows)
            total = float(book.amount[chosen].sum())
            partners = list(dict.fromkeys(int(p) for p in (book.target if sending else book.source)[chosen]))
            strength = min(1.0, 0.45 + 0.035 * len(chosen) + 0.20 * share)
            verb = "sent" if sending else "received"
            hours = float(book.hours[chosen[-1]] - book.hours[chosen[0]])
            findings.append(Finding(
                "structuring", [account], [int(row) for row in chosen], strength,
                f"{len(chosen)} transfers just under {money(high)} {verb} by {book.name(account)}",
                f"{book.name(account)} {verb} {len(chosen)} transfers between {money(book.amount[chosen].min())} and "
                f"{money(book.amount[chosen].max())} within {_span(hours)}, all just below the {money(high)} threshold. "
                f"Together they add up to {money(total)}.",
                {"transfers": len(chosen), "total_amount": total, "hours": hours, "threshold": high,
                 "share_of_account_activity": share}, partners))
    return findings


# --------------------------------------------------------------------------- quiet account wakes up
def dormant_accounts(book: TransferBook, config: AmlConfig) -> list[Finding]:
    findings = []
    for account in range(book.size):
        rows = np.sort(np.concatenate([book.sent[account], book.received[account]]))
        if len(rows) < 4:
            continue
        times = book.hours[rows]
        gaps = np.diff(times)
        index = int(np.argmax(gaps))
        if gaps[index] < config.dormant_days * 24:
            continue
        before, after = rows[: index + 1], rows[index + 1 :]
        burst = after[book.hours[after] <= book.hours[after[0]] + 7 * 24]
        value, typical = float(book.amount[burst].sum()), float(np.median(book.amount[before]))
        if len(burst) < 2 or value < 2 * config.reporting_threshold or book.amount[burst].max() < 5 * typical:
            continue
        ratio = float(book.amount[burst].max()) / typical
        days = gaps[index] / 24
        partners = {int(p) for p in np.concatenate([book.source[burst], book.target[burst]])} - {account}
        findings.append(Finding(
            "dormant", [account], [int(row) for row in burst],
            min(1.0, 0.50 + 0.03 * len(burst) + 0.12 * min(2.0, np.log10(max(1.0, ratio)))),
            f"{book.name(account)} became active after {days:.0f} quiet days",
            f"{book.name(account)} had no transfers for {days:.0f} days. From {_day(book.when(int(burst[0])))} it moved "
            f"{money(value)} in {len(burst)} transfers. The largest was {ratio:,.0f} times its earlier typical amount.",
            {"quiet_days": float(days), "transfers": len(burst), "total_amount": value, "times_typical_amount": ratio},
            sorted(partners)))
    return findings


# --------------------------------------------------------------------------- unusual relationships
def unusual_links(book: TransferBook, config: AmlConfig, ignore: set[int], limit: int = 8) -> list[Finding]:
    """Use an isolation forest on account pairs to find relationships that do not fit either side."""
    from sklearn.ensemble import IsolationForest

    edges = book.edges
    if len(edges) < 200:
        return []
    source, target = edges["source"].to_numpy(), edges["target"].to_numpy()
    typical_sent = np.array([np.median(book.amount[rows]) if len(rows) else 0.0 for rows in book.sent])
    typical_received = np.array([np.median(book.amount[rows]) if len(rows) else 0.0 for rows in book.received])
    total_sent = np.bincount(book.source, weights=book.amount, minlength=book.size)
    group = book.communities
    undirected = book.graph.to_undirected(as_view=True)
    neighbours = [set(undirected[node]) for node in range(book.size)]
    shared = np.array([len(neighbours[a] & neighbours[b]) for a, b in zip(source, target, strict=True)])
    largest = edges["largest"].to_numpy()
    against_sender = np.log((largest + 1) / (typical_sent[source] + 1))
    against_receiver = np.log((largest + 1) / (typical_received[target] + 1))
    across = (group[source] != group[target]).astype(float)
    features = np.column_stack([
        np.log1p(edges["total"].to_numpy()), against_sender, against_receiver, across, np.log1p(shared),
        edges["total"].to_numpy() / np.maximum(total_sent[source], 1), np.log1p(edges["count"].to_numpy())])
    forest = IsolationForest(n_estimators=150, max_samples=min(1024, len(edges)), random_state=9).fit(features)
    oddness = -forest.score_samples(features)
    percentile = pd.Series(oddness).rank(pct=True).to_numpy()

    eligible = ((percentile >= 0.97) & (shared == 0) & (largest >= config.min_amount)
                & (against_sender >= np.log(4)))
    findings = []
    for index in sorted(np.flatnonzero(eligible), key=lambda i: -oddness[i]):
        a, b = int(source[index]), int(target[index])
        rows = [int(row) for row in book.sent[a] if book.target[row] == b]
        if set(rows) & ignore:
            continue
        ratio = float(np.exp(against_sender[index]))
        findings.append(Finding(
            "link", [a, b], rows, min(1.0, 0.35 + 0.08 * np.log(ratio) + 0.15 * float(percentile[index] > 0.995)),
            f"Unusual link from {book.name(a)} to {book.name(b)}",
            f"{book.name(a)} sent {money(float(largest[index]))} to {book.name(b)}, {ratio:,.0f} times its typical transfer. "
            + ("The two accounts belong to different groups and have no contacts in common." if across[index]
               else "The two accounts have no contacts in common."),
            {"largest_transfer": float(largest[index]), "times_typical_amount": ratio,
             "transfers": len(rows), "unusualness_rank": float(percentile[index])}))
        if len(findings) >= limit:
            break
    return findings
