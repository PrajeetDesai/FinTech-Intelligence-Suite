"""Automated Financial Reconciliation: one small case per kind of result, then whole files with a known answer."""
from __future__ import annotations

from collections import Counter

import pandas as pd
import pytest

from backend.errors import AppError
from backend.reconciliation.config import ReconConfig
from backend.reconciliation.diagnosis import amount_cause, recurring_fee
from datasets.generators.reconciliation import generate_reconciliation
from tests.helpers import as_csv, bring_in, ok, refused, result_of

HEADERS = ["Date", "Reference", "Description", "Amount"]


def load(client, name: str, rows: list[tuple] | pd.DataFrame) -> int:
    frame = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows, columns=HEADERS)
    return bring_in(client, "recon", f"{name}.csv", as_csv(frame))["id"]


def compare(client, *datasets: int, **config) -> dict:
    """Run a comparison and return the first pair of files with all its rows."""
    done = result_of(client, client.post("/api/recon/runs", json={"dataset_ids": list(datasets), "config": config}))
    run = ok(client.get(f"/api/recon/runs/{done['run_id']}"))
    leg = run["legs"][0]
    rows, page = [], 1
    while True:
        reply = ok(client.get(f"/api/recon/legs/{leg['id']}/results", params={"size": 100, "page": page}))
        rows += reply["rows"]
        if page >= reply["pages"]:
            break
        page += 1
    return {"run": run, "leg": leg, "rows": rows, "summary": leg["summary"]}


def pair(client, left: list[tuple], right: list[tuple], **config) -> dict:
    return compare(client, load(client, "first", left), load(client, "second", right), **config)


def statuses(outcome: dict) -> Counter:
    return Counter(row["status"] for row in outcome["rows"])


# --------------------------------------------------------------------------- one case per kind
def test_every_kind_of_result(client):
    first = [
        ("2026-10-01", "INV-1001", "Marigold Textiles", 1500.00),  # exact
        ("2026-10-02", "INV-1002", "Kestrel Foods", 2000.00),  # small differences
        ("2026-10-03", "INV-1003", "Cobalt Motors", 5000.00),  # fee deducted
        ("2026-10-04", "INV-1004", "Juniper Pharma", 7000.00),  # posted much later
        ("2026-10-05", "SYNB00012345", "Lantern Studios invoice 88120", 830.25),  # misspelt reference
        ("2026-10-06", "INV-1006", "Harbour Hardware", 940.00),  # only here
        ("2026-10-01", "INV-1001", "Marigold Textiles", 1500.00),  # repeated
    ]
    second = [
        ("2026-10-01", "inv 1001", "MARIGOLD TEXTILES", 1500.00),
        ("2026-10-04", "INV-1002", "Kestrel Foods", 2000.50),
        ("2026-10-03", "INV-1003", "Cobalt Motors", 4882.00),
        ("2026-10-25", "INV-1004", "Juniper Pharma", 7000.00),
        ("2026-10-06", "SYNB00012354", "Lantern Studios invoice 88120", 830.25),
        ("2026-10-07", "INV-2001", "Quartz Ceramics", 61.10),  # only here
        ("2026-10-07", "INV-2001", "Quartz Ceramics", 61.10),  # repeated
    ]
    outcome = pair(client, first, second)
    by_status = {row["status"]: row for row in outcome["rows"]}
    assert statuses(outcome) == Counter(["matched_exact", "matched_tolerance", "amount_mismatch", "date_mismatch", "matched_fuzzy",
                                         "missing_right", "duplicate_left", "missing_left", "duplicate_right"])
    assert by_status["amount_mismatch"]["cause"] == "fee" and by_status["amount_mismatch"]["amount_diff"] == pytest.approx(-118)
    assert by_status["date_mismatch"]["date_diff_days"] == 21
    assert by_status["missing_right"]["left_reference"] == "INV-1006"
    assert by_status["duplicate_left"]["original_row"] < by_status["duplicate_left"]["left_row"]
    assert all(row["explanation"] for row in outcome["rows"])
    assert outcome["summary"]["groups"] == {"matched": 3, "mismatch": 2, "review": 0, "missing": 2, "duplicate": 2}
    assert outcome["summary"]["match_rate"] == pytest.approx(6 / 14)


def test_equally_good_candidates_are_left_to_a_person(client):
    """Choosing one of two equal candidates by chance would hide a mistake."""
    first = [("2026-10-02", None, "Willow Exports", 4000.00)]
    either_side = [("2026-10-01", None, "Willow Exports", 4000.00), ("2026-10-03", None, "Willow Exports", 4000.00)]
    unclear = pair(client, first, either_side)
    assert statuses(unclear) == Counter({"review": 1, "missing_left": 1})
    assert "please check" in next(row["explanation"] for row in unclear["rows"] if row["status"] == "review")
    # Two identical rows on one day are different: one is the match and the other is its copy.
    twice = pair(client, first, [either_side[0]] * 2)
    assert statuses(twice) == Counter({"matched_fuzzy": 1, "duplicate_right": 1})


def test_equal_payments_of_one_party_are_left_to_a_person(client):
    """The day alone does not show which of two equal payments is meant. An invoice number does."""
    bank = [("2026-11-09", "UTR1001", "UPI Saffron Paper", 8900), ("2026-11-10", "UTR1002", "Saffron Paper Mills", 8900)]
    ledger = [("2026-11-10", "", "Saffron Paper Mills", 8900)]
    assert statuses(pair(client, bank, ledger)) == {"review": 1, "missing_right": 1}
    assert statuses(pair(client, bank[1:], ledger)) == {"matched_fuzzy": 1}

    bank = [(day, ref, f"{text} INV-{number}", amount) for (day, ref, text, amount), number in zip(bank, (48255, 12076), strict=True)]
    ledger = [("2026-11-10", "", "Saffron Paper Mills INV-12076", 8900)]
    assert statuses(pair(client, bank, ledger)) == {"matched_fuzzy": 1, "missing_right": 1}


def test_a_regular_payment_is_matched_week_by_week(client):
    days = ("2026-11-02", "2026-11-09", "2026-11-16")
    bank = [(day, f"UTR200{number}", "Rent Meadow Offices", 8900) for number, day in enumerate(days)]
    ledger = [(day, "", "Rent Meadow Offices", 8900) for day in days]
    assert statuses(pair(client, bank, ledger)) == {"matched_fuzzy": 3}


def test_different_payments_with_the_same_amount_are_not_joined(client):
    found = pair(client, [("2026-10-01", "INV-1", "Falcon Logistics", 1000)], [("2026-10-01", "ZX-99", "Meadow Foods", 1000)])
    assert statuses(found)["matched_fuzzy"] == 0 and statuses(found)["matched_exact"] == 0


def test_currencies_are_kept_apart(client):
    rows = {"Date": ["2026-10-01"], "Reference": ["INV-7"], "Description": ["Compass Paper Mills"], "Amount": [500]}
    first = load(client, "rupees", pd.DataFrame({**rows, "Currency": ["INR"]}))
    second = load(client, "dollars", pd.DataFrame({**rows, "Currency": ["USD"]}))
    assert statuses(compare(client, first, second)) == Counter({"missing_right": 1, "missing_left": 1})


def test_direction_of_money(client):
    first, second = [("2026-10-01", "INV-9", "Cedar Foods", 750)], [("2026-10-01", "INV-9", "Cedar Foods", -750)]
    reversed_ = pair(client, first, second)
    assert statuses(reversed_) == Counter({"amount_mismatch": 1}) and reversed_["rows"][0]["cause"] == "sign"
    assert statuses(pair(client, first, second, ignore_sign=True)) == Counter({"matched_exact": 1})
    mixed = [("2026-10-01", "INV-20", "A", 100), ("2026-10-01", "INV-21", "B", -200)]
    only_in = pair(client, mixed, mixed, direction="in")
    assert [row["left_reference"] for row in only_in["rows"]] == ["INV-20"]


def test_tolerances_follow_the_rules(client):
    first, second = [("2026-10-01", "INV-30", "Granite Motors", 1000)], [("2026-10-06", "INV-30", "Granite Motors", 1015)]
    assert statuses(pair(client, first, second)) == Counter({"amount_mismatch": 1})
    assert statuses(pair(client, first, second, amount_tolerance=20)) == Counter({"date_mismatch": 1})
    assert statuses(pair(client, first, second, amount_tolerance_pct=2, date_tolerance_days=5)) == Counter({"matched_tolerance": 1})


def test_a_shared_label_is_not_a_reference(client):
    """The same text on many rows, such as "NEFT", must not tie unrelated payments together."""
    first = [(f"2026-10-{day:02d}", "NEFT", f"Party {day}", day * 111) for day in range(1, 11)]
    second = [(f"2026-10-{day:02d}", "NEFT", f"Party {day}", day * 111) for day in range(10, 0, -1)]
    found = pair(client, first, second)
    assert all(row["left_amount"] == row["right_amount"] for row in found["rows"] if row["left_id"] and row["right_id"])


@pytest.mark.parametrize(("left", "right", "cause"), [
    (150_000, -150_000, "sign"), (150_000, 1_500_000, "decimal"), (123_400, 132_400, "transposed"), (500_000, 488_200, "fee"),
    (10_000, 10_050, "rounding"), (500_000, 420_000, "other"),
])
def test_causes_of_amount_differences(left, right, cause):
    assert amount_cause(left, right)[0] == cause


def test_a_recurring_fee_is_noticed():
    with_fee = [(amount, round(amount * 0.9764)) for amount in (100_000, 250_000, 410_000, 90_000)]
    assert recurring_fee(with_fee) == {"percent": 2.36, "count": 4, "of": 4}
    assert recurring_fee([(100_000, 99_000), (100_000, 98_000)]) is None


def test_rules_are_checked(client):
    for wrong in ({"accept_score": 0.5, "review_score": 0.9}, {"date_tolerance_days": -1}, {"scorer": "magic"}, {"made_up": 1},
                  {"weight_reference": 0, "weight_text": 0, "weight_amount": 0, "weight_date": 0}):
        with pytest.raises(AppError):
            ReconConfig.from_dict(wrong)
    one = load(client, "one", [("2026-10-01", "INV-1", "A", 1)])
    refused(client.post("/api/recon/runs", json={"dataset_ids": [one]}), 422)
    assert "only once" in refused(client.post("/api/recon/runs", json={"dataset_ids": [one, one]}))
    refused(client.post("/api/recon/runs", json={"dataset_ids": [one, 999_999]}), 404)


# --------------------------------------------------------------------------- whole files with a known answer
@pytest.fixture(scope="module")
def files(client) -> dict[str, int]:
    made = generate_reconciliation(events=500, days=45, seed=77)
    return {name: load(client, name, frame) for name, frame in made.items()}


@pytest.fixture(scope="module")
def outcome(client, files) -> dict:
    return compare(client, files["bank"], files["ledger"], files["gateway"])


def test_every_record_is_used_exactly_once(outcome):
    for side in ("left", "right"):
        used = Counter(row[f"{side}_id"] for row in outcome["rows"] if row[f"{side}_id"])
        assert max(used.values()) == 1
        assert len(used) == outcome["summary"][f"{side}_records"]


def test_no_automatic_match_is_wrong_and_nearly_all_are_found(outcome):
    for leg in outcome["run"]["legs"]:
        truth = leg["summary"]["truth"]
        assert truth["automatic_precision"] >= 0.995, leg["label"]
        assert truth["recall"] >= 0.97, leg["label"]
        assert leg["summary"]["match_rate"] > 0.75


def test_the_known_answer_is_never_used_for_matching(client, outcome):
    made = generate_reconciliation(events=500, days=45, seed=77)
    hidden = [load(client, f"{name} without answer", made[name].drop(columns=[c for c in made[name] if "truth" in c.lower()]))
              for name in ("bank", "ledger")]
    blind = compare(client, *hidden)
    assert "truth" not in blind["summary"]
    assert statuses(blind) == statuses(outcome)


def test_swapping_the_files_mirrors_the_result(client, files, outcome):
    mirrored = compare(client, files["ledger"], files["bank"])
    before, after = outcome["summary"]["groups"], mirrored["summary"]["groups"]
    assert before["matched"] == after["matched"] and before["missing"] == after["missing"]


def test_totals_add_up(outcome):
    summary = outcome["summary"]
    assert sum(summary["groups"].values()) == len(outcome["rows"])
    assert summary["net_difference"] == pytest.approx(summary["right_value"] - summary["left_value"], abs=0.01)
    assert summary["daily"]["running_difference"][-1] == pytest.approx(summary["net_difference"], abs=0.05)
    assert summary["recurring_fee"] is None or 0 < summary["recurring_fee"]["percent"] < 6
    gateway = outcome["run"]["legs"][1]["summary"]
    assert gateway["recurring_fee"]["percent"] == pytest.approx(2.36)
    assert sum(item["count"] for item in outcome["run"]["summary"]["coverage"]) == summary["left_records"]


def test_results_filter_sort_and_search(client, outcome):
    address = f"/api/recon/legs/{outcome['leg']['id']}/results"
    counted = Counter(row["group"] for row in outcome["rows"])
    for group, count in counted.items():
        assert ok(client.get(address, params={"group": group}))["total"] == count
    flagged = ok(client.get(address, params={"flag": "amount", "sort": "difference", "descending": True, "size": 100}))["rows"]
    gaps = [abs(row["amount_diff"]) for row in flagged]
    assert gaps == sorted(gaps, reverse=True) and min(gaps) > 0
    reference = next(row["left_reference"] for row in outcome["rows"] if row["left_reference"])
    assert ok(client.get(address, params={"search": reference.lower()}))["total"] >= 1
    assert ok(client.get(address, params={"search": "%"}))["total"] == 0, "a percent sign is plain text"
    refused(client.get(address, params={"sort": "password"}))


def test_decisions_are_saved_and_can_be_undone(client, outcome):
    leg = outcome["leg"]["id"]
    waiting = ok(client.get(f"/api/recon/legs/{leg}/results", params={"group": "review", "size": 100}))["rows"]
    assert waiting, "the generated files should leave some possible matches"
    first = waiting[0]["id"]
    address = f"/api/recon/results/{first}/decision"
    saved = ok(client.post(address, json={"decision": "rejected", "note": "Different customer"}))
    assert saved["decision"] == "rejected" and saved["note"] == "Different customer" and saved["review"]["rejected"] == 1
    assert ok(client.get(f"/api/recon/legs/{leg}/results", params={"decision": "rejected"}))["rows"][0]["id"] == first
    assert ok(client.post(address, json={"decision": None}))["review"]["rejected"] == 0
    limit = sorted(row["score"] for row in waiting)[len(waiting) // 2]
    accepted = ok(client.post(f"/api/recon/legs/{leg}/accept-above", json={"minimum_score": limit}))["accepted"]
    assert accepted == sum(row["score"] >= limit for row in waiting)
    assert ok(client.get("/api/recon/decisions/count"))["accepted"] >= accepted
    refused(client.post(address, json={"decision": "maybe"}), 422)
    refused(client.post("/api/recon/results/999999/decision", json={"decision": "accepted"}), 404)


def test_the_trained_model_keeps_matches_safe(client, files, outcome):
    trained = result_of(client, client.post("/api/recon/train"))
    assert trained["best_model_id"]
    learned = compare(client, files["bank"], files["ledger"], scorer="model")
    assert learned["run"]["summary"]["model"]["model_id"] == trained["best_model_id"]
    truth = learned["summary"]["truth"]
    assert truth["automatic_precision"] >= 0.99 and truth["recall"] >= 0.97


def test_a_comparison_can_be_deleted(client):
    done = pair(client, [("2026-10-01", "INV-50", "A", 10)], [("2026-10-01", "INV-50", "A", 10)])
    ok(client.delete(f"/api/recon/runs/{done['run']['id']}"))
    refused(client.get(f"/api/recon/runs/{done['run']['id']}"), 404)
    refused(client.get(f"/api/recon/legs/{done['leg']['id']}/results"), 404)
