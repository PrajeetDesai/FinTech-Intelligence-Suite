"""Synthetic bank statement, company ledger and payment-gateway report for the same business.

All three describe one shared list of events, then each file gets its own realistic problems:
late postings, fees, typing mistakes, missing references, missing rows and duplicates. A hidden
``truth_id`` records which rows belong together, so matching accuracy can be measured.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

_FIRST = ["Marigold", "Kestrel", "Cobalt", "Juniper", "Lantern", "Saffron", "Harbour", "Quartz", "Willow",
          "Falcon", "Monsoon", "Copper", "Orchid", "Granite", "Meadow", "Compass", "Indigo", "Cedar"]
_SECOND = ["Textiles", "Logistics", "Foods", "Electricals", "Pharma", "Motors", "Ceramics", "Paper Mills",
           "Exports", "Studios", "Hardware", "Furnishings"]


def generate_reconciliation(events: int = 1_200, days: int = 60, end: str = "2026-11-29",
                            seed: int = 23) -> dict[str, pd.DataFrame]:
    """Return {"bank": ..., "ledger": ..., "gateway": ...} with the headers each system would export."""
    rng = np.random.default_rng(seed)
    base = _events(rng, events, days, end)
    bank = _add_duplicates(rng, base.copy(), 0.010)
    ledger = _disturb(rng, base, fee_share=0.10, extra_prefix="LX")
    gateway = _disturb(rng, base, fee_share=0.75, extra_prefix="GX")
    return {"bank": _as_bank(rng, bank), "ledger": _as_ledger(rng, ledger), "gateway": _as_gateway(rng, gateway)}


def _party_names(rng: np.random.Generator, count: int) -> np.ndarray:
    pairs = [f"{first} {second}" for first in _FIRST for second in _SECOND]
    return rng.choice(pairs, size=count, replace=False)


def _events(rng: np.random.Generator, count: int, days: int, end: str) -> pd.DataFrame:
    first_day = pd.Timestamp(end).normalize() - pd.Timedelta(days=days - 1)
    parties = _party_names(rng, 70)
    kind = rng.choice(["receipt", "payment", "refund"], size=count, p=[0.62, 0.32, 0.06])
    amount = np.round(rng.lognormal(8.9, 1.05, size=count), 2)
    amount = np.where(rng.random(count) < 0.35, np.round(amount, -2) + 100, amount)
    party = rng.choice(parties, size=count)
    # Some customers pay the same sum again and again, which makes amounts alone unreliable.
    for index in np.flatnonzero(rng.random(count) < 0.16):
        earlier = int(rng.integers(max(0, index - 90), index)) if index else 0
        party[index], amount[index], kind[index] = party[earlier], amount[earlier], kind[earlier]
    return pd.DataFrame({
        "truth_id": [f"EV{seq:05d}" for seq in range(1, count + 1)],
        "date": first_day + pd.to_timedelta(np.sort(rng.integers(0, days, count)), unit="D"),
        "kind": kind,
        "amount": np.where(kind == "receipt", amount, -amount),
        "party": party,
        "invoice": [f"INV-{number}" for number in rng.choice(np.arange(10_000, 99_999), size=count, replace=False)],
        "utr": [f"SYNB{number:012d}" for number in rng.choice(10**11, size=count, replace=False)],
    })


def _disturb(rng: np.random.Generator, base: pd.DataFrame, fee_share: float, extra_prefix: str) -> pd.DataFrame:
    """Copy the events with the kinds of differences seen between two real systems."""
    frame = base.copy().reset_index(drop=True)
    kinds = ["same", "late", "very_late", "amount", "typo", "no_reference", "missing"]
    issue = rng.choice(kinds, size=len(frame), p=[0.690, 0.105, 0.020, 0.045, 0.060, 0.055, 0.025])
    frame = frame.astype({"amount": float})
    for index, kind in enumerate(issue):
        if kind == "late":
            frame.at[index, "date"] += pd.Timedelta(days=int(rng.integers(1, 3)))
        elif kind == "very_late":
            frame.at[index, "date"] += pd.Timedelta(days=int(rng.integers(6, 13)))
        elif kind == "amount":
            frame.at[index, "amount"] = _wrong_amount(rng, frame.at[index, "amount"], fee_share)
        elif kind == "typo":
            frame.at[index, "utr"] = _misspell(rng, frame.at[index, "utr"])
            if rng.random() < 0.35:
                frame.at[index, "date"] += pd.Timedelta(days=int(rng.integers(1, 3)))
        elif kind == "no_reference":
            frame.at[index, "utr"] = None
            if rng.random() < 0.5:
                frame.at[index, "date"] += pd.Timedelta(days=int(rng.integers(1, 5)))
            if rng.random() < 0.2:
                frame.at[index, "amount"] = _wrong_amount(rng, frame.at[index, "amount"], fee_share)
    frame = frame[issue != "missing"]

    extra = _events(rng, max(2, int(len(base) * 0.025)), 60, str(base["date"].max().date()))
    extra["truth_id"] = extra_prefix + extra["truth_id"]
    frame = pd.concat([frame, extra], ignore_index=True)
    return _add_duplicates(rng, frame, 0.012).sort_values("date", kind="stable").reset_index(drop=True)


def _wrong_amount(rng: np.random.Generator, amount: float, fee_share: float) -> float:
    if rng.random() < fee_share:  # fee of 2% plus 18% tax on the fee, taken before settlement
        return round(amount * (1 - 0.0236), 2)
    choice = rng.random()
    text = f"{abs(amount):.2f}"
    if choice < 0.5:  # two neighbouring digits swapped while typing
        spots = [i for i in range(len(text) - 4) if text[i] != text[i + 1] and text[i + 1] != "0"]
        if spots:
            spot = int(rng.choice(spots))
            swapped = text[:spot] + text[spot + 1] + text[spot] + text[spot + 2 :]
            return float(np.sign(amount)) * float(swapped)
    if choice < 0.7:  # decimal point in the wrong place
        return round(amount * 10, 2)
    return round(amount + float(np.sign(amount)) * float(rng.integers(50, 1500)), 2)


def _misspell(rng: np.random.Generator, text: str) -> str:
    choice = rng.random()
    if choice < 0.35:
        spot = int(rng.integers(5, len(text) - 1))
        return text[:spot] + text[spot + 1] + text[spot] + text[spot + 2 :]
    if choice < 0.6:
        spot = int(rng.integers(5, len(text)))
        return text[:spot] + str(rng.integers(0, 10)) + text[spot + 1 :]
    if choice < 0.8:
        return text[4:].lstrip("0")  # the bank prefix is missing
    return text[: len(text) - int(rng.integers(1, 4))]  # cut short by a field limit


def _shorten(rng: np.random.Generator, party: str) -> str:
    """Statements cut long names or abbreviate them."""
    choice = rng.random()
    first, _, second = party.partition(" ")
    if choice < 0.30:
        return party[:12].strip()
    if choice < 0.50:
        return f"{first} {second[0]}"
    if choice < 0.62:
        return first[0] + "".join(letter for letter in first[1:] if letter.lower() not in "aeiou") + f" {second}"
    return party


def _add_duplicates(rng: np.random.Generator, frame: pd.DataFrame, share: float) -> pd.DataFrame:
    count = max(2, int(len(frame) * share))
    copies = frame.sample(count, random_state=int(rng.integers(0, 2**31)))
    return pd.concat([frame, copies], ignore_index=True).sort_values("date", kind="stable").reset_index(drop=True)


def _as_bank(rng: np.random.Generator, frame: pd.DataFrame) -> pd.DataFrame:
    mode = np.where(rng.random(len(frame)) < 0.6, "NEFT", "UPI")
    direction = np.where(frame["amount"] > 0, "CR", "DR")
    narration = []
    for m, d, party, invoice in zip(mode, direction, frame["party"], frame["invoice"], strict=True):
        shown = _shorten(rng, party.upper())
        narration.append(f"{m} {d}-{shown}" + (f"-{invoice.replace('-', ' ')}" if rng.random() < 0.45 else ""))
    return pd.DataFrame({
        "Txn Date": frame["date"].dt.strftime("%d/%m/%Y"),
        "Narration": narration,
        "Chq/Ref No": frame["utr"],
        "Withdrawal Amt": [f"{-value:,.2f}" if value < 0 else "" for value in frame["amount"]],
        "Deposit Amt": [f"{value:,.2f}" if value > 0 else "" for value in frame["amount"]],
        "Closing Balance": (2_500_000 + frame["amount"].cumsum()).round(2),
        "truth_id": frame["truth_id"],
    })


def _as_ledger(rng: np.random.Generator, frame: pd.DataFrame) -> pd.DataFrame:
    words = {"receipt": "Receipt from", "payment": "Payment to", "refund": "Refund to"}
    return pd.DataFrame({
        "Voucher No": [f"VCH-{number:05d}" for number in range(1, len(frame) + 1)],
        "Posting Date": frame["date"].dt.strftime("%Y-%m-%d"),
        "Party Name": frame["party"],
        "Particulars": [f"{words[k]} {p} against {i}" for k, p, i in
                        zip(frame["kind"], frame["party"], frame["invoice"], strict=True)],
        "Bank Reference": frame["utr"],
        "Amount (INR)": frame["amount"].round(2),
        "truth_id": frame["truth_id"],
    })


def _as_gateway(rng: np.random.Generator, frame: pd.DataFrame) -> pd.DataFrame:
    seconds = rng.integers(8 * 3600, 21 * 3600, size=len(frame))
    words = {"receipt": "Payment for", "payment": "Payout for", "refund": "Refund for"}
    return pd.DataFrame({
        "settlement_id": [f"stl_{number:06d}" for number in range(1, len(frame) + 1)],
        "created_at": (frame["date"] + pd.to_timedelta(seconds, unit="s")).dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "bank_utr": frame["utr"],
        "customer_name": [_shorten(rng, party) for party in frame["party"]],
        "net_amount": frame["amount"].round(2),
        "currency": "INR",
        "notes": [f"{words[k]} {i if rng.random() < 0.6 else 'order'}" for k, i in
                  zip(frame["kind"], frame["invoice"], strict=True)],
        "truth_id": frame["truth_id"],
    })
