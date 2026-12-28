"""AML Graph Intelligence: every pattern on a small hand-made network, then the whole workflow through the API."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.errors import AppError
from backend.graph_analytics import patterns
from backend.graph_analytics.analysis import run_analysis
from backend.graph_analytics.builder import AmlConfig, TransferBook
from backend.graph_analytics.network import network_view
from backend.ml_models.aml import account_model
from datasets.generators.aml import generate_aml
from tests.helpers import as_csv, bring_in, finish, ok, refused, result_of

NO_PROGRESS = lambda share, text: None  # noqa: E731
START = pd.Timestamp("2026-09-01")
CONFIG = AmlConfig()


def book(*transfers: tuple[float, str, str, float]) -> TransferBook:
    """Hand-made transfers: (hours after the start, sender, receiver, amount)."""
    frame = pd.DataFrame(transfers, columns=["hours", "from_account", "to_account", "amount"])
    frame["timestamp"] = START + pd.to_timedelta(frame["hours"], unit="h")
    return TransferBook(frame.assign(id=range(1, len(frame) + 1)))


def names(ledger: TransferBook, accounts: list[int]) -> list[str]:
    return [ledger.name(account) for account in accounts]


# --------------------------------------------------------------------------- patterns, one by one
def test_money_that_comes_back_is_a_circular_flow():
    ledger = book((0, "A", "B", 100_000), (5, "B", "C", 97_000), (30, "C", "A", 95_000), (40, "X", "Y", 100_000))
    found, capped = patterns.circular_flows(ledger, CONFIG)
    assert not capped and len(found) == 1
    assert names(ledger, found[0].accounts) == ["A", "B", "C"]
    assert found[0].rows == [0, 1, 2]
    assert found[0].metrics["share_returned"] == pytest.approx(0.95)


@pytest.mark.parametrize("transfers", [
    ((0, "A", "B", 100_000), (5, "B", "C", 40_000), (30, "C", "A", 38_000)),  # most of the money stopped at B
    ((30, "A", "B", 100_000), (5, "B", "C", 97_000), (40, "C", "A", 95_000)),  # B paid C before A paid B
    ((0, "A", "B", 100_000), (5, "B", "C", 97_000), (24 * 30, "C", "A", 95_000)),  # a month later
    ((0, "A", "B", 9_000), (5, "B", "C", 8_900), (30, "C", "A", 8_800)),  # below the smallest amount looked at
    ((0, "A", "B", 100_000), (5, "B", "A", 97_000)),  # a refund between two people is not a loop
])
def test_ordinary_returns_are_not_circular_flows(transfers):
    assert patterns.circular_flows(book(*transfers), CONFIG)[0] == []


def test_a_loop_that_repeats_is_one_finding():
    rounds = [(offset + step, *pair) for offset in (0, 300, 600) for step, pair in
              ((0, ("A", "B", 100_000)), (5, ("B", "C", 97_000)), (30, ("C", "A", 95_000)))]
    found, _ = patterns.circular_flows(book(*rounds), CONFIG)
    assert len(found) == 1 and found[0].metrics["times_repeated"] == 3 and len(found[0].rows) == 9


def chain(hours: float) -> list[tuple]:
    return [(step * hours, f"A{step}", f"A{step + 1}", 200_000 * 0.97**step) for step in range(6)]


def test_money_hurried_through_accounts_is_a_chain():
    ledger = book(*chain(3))
    found, _ = patterns.rapid_chains(ledger, CONFIG, set())
    assert len(found) == 1 and names(ledger, found[0].accounts) == [f"A{step}" for step in range(7)]
    assert patterns.rapid_chains(book(*chain(72)), CONFIG, set())[0] == [], "three days at every stop is not hurried"
    assert patterns.rapid_chains(ledger, CONFIG, {2, 3})[0] == [], "rows already explained by a loop are left out"


def test_many_accounts_paying_one_is_found_but_a_shop_is_not():
    burst = [(500 + index, f"S{index}", "HUB", 15_000) for index in range(14)]
    ledger = book((0, "HUB", "Z", 2_000), (1_400, "HUB", "Z", 2_000), *burst)
    found, _, _ = patterns.fan_patterns(ledger, CONFIG)
    assert [(item.pattern, ledger.name(item.accounts[0])) for item in found] == [("fan_in", "HUB")]
    assert found[0].metrics["accounts_involved"] == 14
    customers = [(hour, f"C{hour}", "SHOP", 15_000) for hour in range(0, 1_400, 6)]
    assert patterns.fan_patterns(book(*customers), CONFIG)[0] == []


def test_one_account_paying_many_is_found_but_payroll_is_not():
    spread = [(500 + index, "HUB", f"R{index}", 20_000) for index in range(12)]
    ledger = book((495, "SOURCE", "HUB", 245_000), (0, "Q", "Z", 500), (1_400, "Q", "Z", 500), *spread)
    found, _, _ = patterns.fan_patterns(ledger, CONFIG)
    assert [item.pattern for item in found] == ["fan_out"]
    assert found[0].metrics["share_moved_on"] == 1.0, "the money arrived just before it was split"
    payroll = [(month * 720 + person / 10, "EMPLOYER", f"E{person}", 30_000) for month in range(3) for person in range(12)]
    ledger = book(*payroll)
    found, recurring, set_aside = patterns.fan_patterns(ledger, CONFIG)
    assert found == [] and len(recurring) == 36 and names(ledger, set_aside) == ["EMPLOYER"]


def test_amounts_kept_just_below_the_threshold():
    near = [(day * 20, "A", f"R{day}", 49_000 - day * 300) for day in range(7)]
    ledger = book(*near, (900, "Q", "Z", 100))
    found = patterns.structuring(ledger, CONFIG, set())
    assert len(found) == 1 and ledger.name(found[0].accounts[0]) == "A" and found[0].metrics["transfers"] == 7
    assert patterns.structuring(book(*[(*row[:3], 30_000) for row in near]), CONFIG, set()) == []
    assert patterns.structuring(book(*[(*row[:3], 50_000) for row in near]), CONFIG, set()) == [], "at the threshold is reported anyway"
    lower = AmlConfig.from_dict({"reporting_threshold": 32_000})
    assert len(patterns.structuring(book(*[(*row[:3], 30_000) for row in near]), lower, set())) == 1
    assert patterns.structuring(ledger, CONFIG, set(range(7))) == [], "recurring payments are left out"


def test_a_quiet_account_that_wakes_up():
    quiet = [(hour, "A", "B", 1_000) for hour in (0, 50, 100, 150)]
    awake = [(150 + 60 * 24, "S", "A", 150_000), (155 + 60 * 24, "A", "T", 140_000)]
    ledger = book(*quiet, *awake)
    found = patterns.dormant_accounts(ledger, CONFIG)
    assert [ledger.name(item.accounts[0]) for item in found] == ["A"]
    assert found[0].metrics["quiet_days"] == pytest.approx(60)
    usual = [(150 + 60 * 24, "S", "A", 1_200), (155 + 60 * 24, "A", "T", 900)]
    assert patterns.dormant_accounts(book(*quiet, *usual), CONFIG) == [], "returning with small payments is ordinary"


def test_settings_are_checked():
    assert AmlConfig.from_dict({"fan_min_accounts": 12}).fan_min_accounts == 12
    for wrong in ({"fan_min_accounts": 1}, {"min_kept_share": 2}, {"cycle_days": None}, {"made_up": 5}):
        with pytest.raises(AppError):
            AmlConfig.from_dict(wrong)


# --------------------------------------------------------------------------- the whole analysis
@pytest.fixture(scope="module")
def transfers() -> pd.DataFrame:
    return generate_aml(rows=4_000, accounts=400, days=90, seed=5)


@pytest.fixture(scope="module")
def analysed(transfers):
    frame = transfers.assign(id=range(1, len(transfers) + 1))
    return frame, run_analysis(frame, CONFIG, NO_PROGRESS)


def test_planted_patterns_are_found_with_few_wasted_alerts(analysed):
    frame, result = analysed
    planted = result.summary["planted"]
    marked = set(frame.loc[frame["label_suspicious"] == 1, "id"])
    seen = {number for alert in result.alerts for number in alert["transaction_ids"]}
    assert len(marked & seen) / len(marked) > 0.85, planted
    useful = [alert for alert in result.alerts if marked & set(alert["transaction_ids"])]
    assert len(useful) / len(result.alerts) > 0.4
    share = len({*frame["from_account"], *frame["to_account"]})
    assert result.summary["bands"]["urgent"] + result.summary["bands"]["high"] < 0.2 * share, "most accounts must stay quiet"


def test_labels_never_influence_scores_or_alerts(analysed):
    frame, result = analysed
    blind = run_analysis(frame.assign(label_suspicious=np.nan, pattern_tag=None), CONFIG, NO_PROGRESS)
    pd.testing.assert_series_equal(blind.accounts["risk_score"], result.accounts["risk_score"])
    assert [alert["title"] for alert in blind.alerts] == [alert["title"] for alert in result.alerts]
    assert "planted" not in blind.summary


def test_every_alert_explains_itself_in_careful_words(analysed):
    frame, result = analysed
    accounts = set(result.accounts.index)
    for alert in result.alerts:
        assert alert["explanation"] and set(alert["accounts"]) <= accounts and 0 <= alert["score"] <= 100
        assert set(alert["transaction_ids"]) <= set(frame["id"])
        words = f"{alert['title']} {alert['explanation']}".lower()
        assert not any(word in words for word in ("launder", "criminal", "fraud", "illegal", "guilty"))
    assert result.accounts["risk_score"].between(0, 100).all()


def test_people_who_only_make_everyday_payments_are_not_flagged():
    rng = np.random.default_rng(2)
    people = [f"P{number}" for number in range(120)]
    rows = [(float(hour), *rng.choice(people, 2, replace=False), float(rng.lognormal(7, 0.8))) for hour in np.sort(rng.uniform(0, 2_000, 2_500))]
    ledger = book(*rows)
    result = run_analysis(ledger.frame.assign(label_suspicious=np.nan, pattern_tag=None, from_region=None, to_region=None), CONFIG, NO_PROGRESS)
    assert [alert for alert in result.alerts if alert["pattern"] != "behaviour"] == []
    assert result.summary["bands"]["urgent"] == result.summary["bands"]["high"] == 0


def test_network_view_keeps_its_limit_and_its_focus(analysed):
    frame, result = analysed
    everyone = network_view(frame, result.accounts, limit=40)
    assert len(everyone["nodes"]) <= 40
    shown = {node["id"] for node in everyone["nodes"]}
    assert all(link["source"] in shown and link["target"] in shown for link in everyone["links"])
    account = result.accounts["risk_score"].idxmax()
    around = network_view(frame, result.accounts, focus=account, hops=1)
    contacts = set(frame.loc[frame["from_account"] == account, "to_account"]) | set(frame.loc[frame["to_account"] == account, "from_account"])
    assert {node["id"] for node in around["nodes"]} == contacts | {account}
    assert [node["id"] for node in around["nodes"] if node["focus"]] == [account]


def test_account_models_are_judged_on_accounts_they_never_saw(analysed):
    frame, result = analysed
    labels = account_model.account_labels(frame)
    trained = account_model.train_models(result.features, labels, ["logistic_regression"], NO_PROGRESS)[0]
    assert trained["metrics"]["roc_auc"] > 0.75
    mixed = pd.Series(np.random.default_rng(3).permutation(labels.to_numpy()), index=labels.index)
    assert account_model.train_models(result.features, mixed, ["logistic_regression"], NO_PROGRESS)[0]["metrics"]["roc_auc"] < 0.65


# --------------------------------------------------------------------------- through the API
@pytest.fixture(scope="module")
def dataset(client, transfers) -> int:
    return bring_in(client, "aml", "transfers.csv", as_csv(transfers))["id"]


@pytest.fixture(scope="module")
def analysis(client, dataset) -> int:
    return result_of(client, client.post(f"/api/aml/datasets/{dataset}/analysis", json={"use_model": False}))["analysis_id"]


def test_alerts_can_be_filtered_searched_and_opened(client, analysis):
    everything = ok(client.get(f"/api/aml/analyses/{analysis}/alerts", params={"size": 100}))
    rows = everything["rows"]
    assert everything["total"] == len(rows) > 0
    assert [row["score"] for row in rows] == sorted((row["score"] for row in rows), reverse=True)
    kind = rows[-1]["pattern"]
    part = ok(client.get(f"/api/aml/analyses/{analysis}/alerts", params={"pattern": kind, "size": 100}))
    assert part["total"] == sum(row["pattern"] == kind for row in rows)
    found = ok(client.get(f"/api/aml/analyses/{analysis}/alerts", params={"search": rows[0]["code"].lower()}))
    assert [row["code"] for row in found["rows"]] == [rows[0]["code"]]
    opened = ok(client.get(f"/api/aml/alerts/{rows[0]['id']}"))
    assert len(opened["transfer_rows"]) == rows[0]["transfers"] and "human review" in opened["disclaimer"]
    assert opened["guidance"]["innocent"] if "innocent" in opened["guidance"] else opened["guidance"]
    assert opened["analysis_id"] == analysis and opened["dataset_id"]  # the page says when an alert is from an earlier analysis


def test_review_steps_are_recorded_and_closing_needs_a_reason(client, analysis):
    alert = ok(client.get(f"/api/aml/analyses/{analysis}/alerts"))["rows"][0]["id"]
    address = f"/api/aml/alerts/{alert}/review"
    assert "explains why" in refused(client.post(address, json={"status": "closed"}))
    refused(client.post(address, json={}))
    refused(client.post(address, json={"status": "guilty", "note": "x"}))
    ok(client.post(address, json={"status": "in_review", "note": "Asked the branch", "author": "Reviewer 1"}))
    closed = ok(client.post(address, json={"status": "closed", "note": "Family business, invoices seen"}))
    assert closed["status"] == "closed"
    assert [(note["status_from"], note["status_to"]) for note in closed["notes"]] == [("new", "in_review"), ("in_review", "closed")]
    waiting = ok(client.get(f"/api/aml/analyses/{analysis}/alerts", params={"status": "closed"}))
    assert [row["id"] for row in waiting["rows"]] == [alert]


def test_accounts_and_network_answers(client, analysis):
    accounts = ok(client.get(f"/api/aml/analyses/{analysis}/accounts", params={"size": 10}))
    top = accounts["rows"][0]["account"]
    detail = ok(client.get(f"/api/aml/analyses/{analysis}/accounts/{top}"))
    assert detail["risk_score"] == accounts["rows"][0]["risk_score"] and detail["measures"] and detail["contacts"]
    assert len(detail["contacts"]) == min(12, detail["contact_count"])  # the page names the largest and states the real number
    refused(client.get(f"/api/aml/analyses/{analysis}/accounts/NOBODY"), 404)
    assert ok(client.get(f"/api/aml/analyses/{analysis}/network", params={"focus": top}))["links"]
    refused(client.get(f"/api/aml/analyses/{analysis}/network", params={"focus": "NOBODY"}), 404)
    refused(client.get(f"/api/aml/analyses/{analysis}/network", params={"limit": 5_000}), 422)
    alert = ok(client.get(f"/api/aml/analyses/{analysis}/alerts"))["rows"][0]
    view = ok(client.get(f"/api/aml/analyses/{analysis}/network", params={"alert_id": alert["id"]}))
    assert set(alert["accounts"]) <= {node["id"] for node in view["nodes"]} and any(link["marked"] for link in view["links"])


def test_training_then_analysing_adds_the_model_to_the_score(client, dataset):
    trained = result_of(client, client.post(f"/api/aml/datasets/{dataset}/train", json={"algorithms": ["logistic_regression"]}))
    assert trained["best"] == "Logistic regression"
    ran = result_of(client, client.post(f"/api/aml/datasets/{dataset}/analysis", json={}))
    summary = ok(client.get(f"/api/aml/datasets/{dataset}/analysis"))["analysis"]
    assert summary["id"] == ran["analysis_id"] and summary["summary"]["used_model"]
    scored = ok(client.get(f"/api/aml/analyses/{ran['analysis_id']}/accounts"))["rows"][0]
    assert scored["model_score"] is not None


def test_files_without_labels_are_analysed_but_cannot_train(client, transfers):
    plain = transfers.drop(columns=["label_suspicious", "pattern_tag"]).head(1_500)
    number = bring_in(client, "aml", "plain.csv", as_csv(plain))["id"]
    ran = result_of(client, client.post(f"/api/aml/datasets/{number}/analysis", json={"use_model": False}))
    assert ran["analysis_id"]
    job = finish(client, client.post(f"/api/aml/datasets/{number}/train", json={}))
    assert job["status"] == "failed" and "no label column" in job["error"]
    refused(client.post(f"/api/aml/datasets/{number}/analysis", json={"config": {"cycle_days": 900}}))
