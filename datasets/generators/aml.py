"""Synthetic account-to-account transfers.

Ordinary life (salaries, shopping, rent, invoices, friends) forms the background. It deliberately
contains harmless look-alikes: payroll is a fan-out and a busy shop is a fan-in. A small number of
unusual patterns is planted on top and labelled, so detection can be measured.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

ZONES = ["North zone", "South zone", "East zone", "West zone", "Central zone", "Overseas"]
_ZONE_SHARE = [0.24, 0.24, 0.15, 0.22, 0.12, 0.03]
REPORTING_THRESHOLD = 50_000


class _Ledger:
    def __init__(self, rng: np.random.Generator, first_day: pd.Timestamp, days: int) -> None:
        self.rng = rng
        self.first_day = first_day
        self.days = days
        self.rows: list[tuple] = []

    def moment(self, day: float, start_hour: float = 8, end_hour: float = 21) -> pd.Timestamp:
        hour = self.rng.uniform(start_hour, end_hour)
        return self.first_day + pd.Timedelta(days=float(int(day)), hours=float(hour))

    def add(self, when: pd.Timestamp, source: int, target: int, amount: float, tag: str | None = None) -> None:
        if source != target and amount > 0:
            self.rows.append((when, source, target, round(float(amount), 2), tag))


def generate_aml(rows: int = 9_000, accounts: int = 800, days: int = 90, end: str = "2026-11-29",
                 seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    first_day = pd.Timestamp(end).normalize() - pd.Timedelta(days=days - 1)
    ledger = _Ledger(rng, first_day, days)

    merchants = np.arange(0, max(10, accounts // 20))
    companies = np.arange(merchants[-1] + 1, merchants[-1] + 1 + max(12, accounts // 14))
    people = np.arange(companies[-1] + 1, accounts)
    circle = {int(person): index // 38 for index, person in enumerate(people)}

    _salaries(ledger, companies, people)
    _invoices(ledger, companies)
    _rent(ledger, people)
    _limit_regular_payments(ledger, rows // 2)
    scale = min(accounts / 800, rows / 6_000)  # how many patterns to plant; 1.0 for the bundled sample
    remaining = max(0, rows - len(ledger.rows) - int(420 * scale))
    _shopping(ledger, people, merchants, int(remaining * 0.56))
    _friends(ledger, people, circle, int(remaining * 0.44))
    _plant_patterns(ledger, people, scale)

    frame = pd.DataFrame(ledger.rows, columns=["timestamp", "source", "target", "amount", "pattern_tag"])
    last_moment = first_day + pd.Timedelta(days=days) - pd.Timedelta(seconds=1)
    frame = frame[frame["timestamp"] <= last_moment].sort_values("timestamp", kind="stable").reset_index(drop=True)

    names = np.array([f"SYN-AC-{number:04d}" for number in range(1, accounts + 1)])
    names = names[rng.permutation(accounts)]  # so an account number reveals nothing about its role
    zones = rng.choice(ZONES, size=accounts, p=_ZONE_SHARE)
    source, target = frame["source"].to_numpy(), frame["target"].to_numpy()
    return pd.DataFrame({
        "txn_id": [f"SYN-TRF-{number:06d}" for number in range(1, len(frame) + 1)],
        "timestamp": frame["timestamp"].dt.floor("s"),
        "from_account": names[source],
        "to_account": names[target],
        "amount": frame["amount"],
        "channel": _channels(rng, frame["amount"].to_numpy()),
        "from_region": zones[source],
        "to_region": zones[target],
        "label_suspicious": frame["pattern_tag"].notna().astype(int),
        "pattern_tag": frame["pattern_tag"],
    })


def _channels(rng: np.random.Generator, amount: np.ndarray) -> np.ndarray:
    small = rng.choice(["UPI", "IMPS", "NEFT"], size=len(amount), p=[0.68, 0.20, 0.12])
    middle = rng.choice(["IMPS", "NEFT"], size=len(amount), p=[0.55, 0.45])
    large = rng.choice(["RTGS", "NEFT"], size=len(amount), p=[0.70, 0.30])
    return np.where(amount < 50_000, small, np.where(amount < 200_000, middle, large))


# --------------------------------------------------------------------------- ordinary activity
def _salaries(ledger: _Ledger, companies: np.ndarray, people: np.ndarray) -> None:
    rng = ledger.rng
    staff = rng.permutation(people)[: int(len(people) * 0.55)]
    employers = companies[: max(6, len(companies) // 5)]
    for employer, team in zip(employers, np.array_split(staff, len(employers)), strict=True):
        pay = rng.lognormal(10.75, 0.38, size=len(team))
        pay_day = int(rng.integers(0, 5))
        for month in range(pay_day, ledger.days, 30):
            for person, amount in zip(team, pay, strict=True):
                ledger.add(ledger.moment(month, 9, 13), int(employer), int(person), np.round(amount, -2))


def _invoices(ledger: _Ledger, companies: np.ndarray) -> None:
    rng = ledger.rng
    for company in companies:
        suppliers = rng.choice(companies, size=int(rng.integers(2, 5)), replace=False)
        for supplier in suppliers:
            typical = rng.lognormal(11.6, 0.7)
            for start in range(int(rng.integers(0, 25)), ledger.days, int(rng.integers(18, 33))):
                ledger.add(ledger.moment(start, 10, 18), int(company), int(supplier), typical * rng.uniform(0.6, 1.5))


def _rent(ledger: _Ledger, people: np.ndarray) -> None:
    rng = ledger.rng
    tenants = rng.choice(people, size=int(len(people) * 0.18), replace=False)
    for tenant in tenants:
        landlord, amount = int(rng.choice(people)), float(rng.integers(8, 32) * 1000)
        for month in range(int(rng.integers(1, 8)), ledger.days, 30):
            ledger.add(ledger.moment(month, 8, 22), int(tenant), landlord, amount)


def _limit_regular_payments(ledger: _Ledger, limit: int) -> None:
    """Many accounts over many days would exceed the requested size. Whole payer-payee pairs are left out."""
    if len(ledger.rows) <= limit:
        return
    by_pair: dict[tuple[int, int], list[tuple]] = {}
    for row in ledger.rows:
        by_pair.setdefault((row[1], row[2]), []).append(row)
    pairs = list(by_pair)
    ledger.rows = []
    for index in ledger.rng.permutation(len(pairs)):
        if len(ledger.rows) >= limit:
            break
        ledger.rows.extend(by_pair[pairs[index]])


def _shopping(ledger: _Ledger, people: np.ndarray, merchants: np.ndarray, count: int) -> None:
    rng = ledger.rng
    popularity = 1.0 / np.arange(1, len(merchants) + 1) ** 0.7
    buyers = rng.choice(people, size=count)
    shops = rng.choice(merchants, size=count, p=popularity / popularity.sum())
    amounts = rng.lognormal(6.9, 0.9, size=count)
    for buyer, shop, amount, day in zip(buyers, shops, amounts, rng.integers(0, ledger.days, count), strict=True):
        ledger.add(ledger.moment(day), int(buyer), int(shop), amount)


def _friends(ledger: _Ledger, people: np.ndarray, circle: dict[int, int], count: int) -> None:
    rng = ledger.rng
    members: dict[int, list[int]] = {}
    for person, group in circle.items():
        members.setdefault(group, []).append(person)
    for _ in range(count):
        source = int(rng.choice(people))
        pool = members[circle[source]] if rng.random() < 0.88 else people
        ledger.add(ledger.moment(rng.integers(0, ledger.days)), source, int(rng.choice(pool)),
                   rng.lognormal(7.7, 0.95))


# --------------------------------------------------------------------------- planted patterns
def _plant_patterns(ledger: _Ledger, people: np.ndarray, scale: float) -> None:
    """Each account takes part in one pattern at most, so a small network gets fewer of them."""
    rng = ledger.rng
    times = lambda count: range(max(1, round(count * scale)))  # noqa: E731
    pool = iter(int(person) for person in rng.permutation(people))
    take = lambda count: [next(pool) for _ in range(count)]  # noqa: E731
    last = ledger.days - 14

    for _ in times(7):  # money that returns to where it started
        ring = take(int(rng.integers(3, 7)))
        for _repeat in range(int(rng.integers(1, 4))):
            when = ledger.moment(rng.integers(3, last), 9, 18)
            amount = rng.uniform(60_000, 480_000)
            for position, source in enumerate(ring):
                ledger.add(when, source, ring[(position + 1) % len(ring)], amount, "circular")
                when += pd.Timedelta(hours=float(rng.uniform(3, 30)))
                amount *= rng.uniform(0.95, 0.995)

    for _ in times(5):  # many senders into one account, then straight out again
        collector, *senders = take(int(rng.integers(12, 19)))
        start = int(rng.integers(3, last))
        total = 0.0
        for sender in senders[:-1]:
            amount = rng.uniform(9_000, 49_000)
            total += amount
            ledger.add(ledger.moment(start + rng.integers(0, 3)), sender, collector, amount, "fan_in")
        ledger.add(ledger.moment(start + 3, 10, 20), collector, senders[-1], total * rng.uniform(0.86, 0.97), "fan_in")

    for _ in times(4):  # one large credit split across many accounts
        funder, splitter, *receivers = take(int(rng.integers(13, 19)))
        start = int(rng.integers(3, last))
        total = rng.uniform(350_000, 900_000)
        ledger.add(ledger.moment(start, 8, 11), funder, splitter, total, "fan_out")
        shares = rng.dirichlet(np.full(len(receivers), 9.0)) * total * rng.uniform(0.90, 0.98)
        for receiver, amount in zip(receivers, shares, strict=True):
            ledger.add(ledger.moment(start + rng.integers(0, 2), 12, 22), splitter, receiver, amount, "fan_out")

    for _ in times(5):  # repeated transfers just under a threshold
        source, target = take(2)
        start = int(rng.integers(3, last))
        for _transfer in range(int(rng.integers(6, 12))):
            ledger.add(ledger.moment(start + rng.integers(0, 7)), source, target,
                       rng.uniform(0.90, 0.998) * REPORTING_THRESHOLD, "structuring")

    for _ in times(6):  # money hurried through a chain of accounts
        chain = take(int(rng.integers(5, 8)))
        when = ledger.moment(rng.integers(3, last), 8, 14)
        amount = rng.uniform(120_000, 700_000)
        for source, target in zip(chain, chain[1:], strict=False):
            ledger.add(when, source, target, amount, "layering")
            when += pd.Timedelta(hours=float(rng.uniform(0.6, 9)))
            amount *= rng.uniform(0.93, 0.99)

    if ledger.days < 80:  # too short for a long silence followed by a burst
        return
    for _ in times(4):  # a quiet account that suddenly becomes busy
        sleeper, first, *others = take(int(rng.integers(6, 9)))
        ledger.rows = [
            row for row in ledger.rows
            if sleeper not in (row[1], row[2]) or (row[0] - ledger.first_day).days < 12
        ]
        for day in (2, 6, 10):
            ledger.add(ledger.moment(day), sleeper, first, rng.uniform(300, 1_800))
        start = int(rng.integers(ledger.days - 24, ledger.days - 6))
        for other in others[:3]:
            ledger.add(ledger.moment(start), other, sleeper, rng.uniform(90_000, 300_000), "dormant")
        for other in others[2:]:
            ledger.add(ledger.moment(start + 1), sleeper, other, rng.uniform(70_000, 220_000), "dormant")
