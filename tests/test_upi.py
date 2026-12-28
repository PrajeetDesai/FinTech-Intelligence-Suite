"""UPI Transaction Intelligence: analytics, failure prediction, unusual payments and monitoring."""
from __future__ import annotations

import io

import numpy as np
import pandas as pd
import pytest

from backend.analytics import upi_analytics, upi_monitor, upi_patterns
from backend.analytics.upi_common import UpiFilter, failure_class, with_bands
from backend.errors import AppError
from backend.ml_models.upi import anomaly_model, failure_model
from backend.ml_models.upi.features import build_features, past_window
from datasets.generators.upi import generate_upi
from tests.helpers import as_csv, bring_in, finish, ok, refused, result_of, send

NO_PROGRESS = lambda share, text: None  # noqa: E731


@pytest.fixture(scope="module")
def payments() -> pd.DataFrame:
    return generate_upi(rows=5_000, days=20, seed=11)


@pytest.fixture(scope="module")
def dataset(client, payments) -> int:
    return bring_in(client, "upi", "payments.csv", as_csv(payments))["id"]


@pytest.fixture(scope="module")
def trained(client, dataset) -> dict:
    return result_of(client, client.post(f"/api/upi/datasets/{dataset}/train", json={}))


def small(*rows: tuple) -> pd.DataFrame:
    """Hand-made payments: (time, amount, status, payer bank, payee bank, reason)."""
    frame = pd.DataFrame(rows, columns=["timestamp", "amount", "status", "payer_bank", "payee_bank", "failure_reason"])
    frame["timestamp"] = pd.to_datetime(frame["timestamp"])
    frame["response_ms"] = np.nan
    return frame.assign(payer_id="p1", payee_id="m1", psp_app="App", txn_type="P2M")


# --------------------------------------------------------------------------- analytics
def test_headline_figures_by_hand():
    frame = small(("2026-11-02 10:00", 100, "SUCCESS", "A", "B", None), ("2026-11-02 11:00", 300, "FAILED", "A", "B", "Bank server error"),
                  ("2026-11-03 10:00", 200, "SUCCESS", "B", "A", None), ("2026-11-03 12:00", 400, "FAILED", "B", "A", "Incorrect UPI PIN"),
                  ("2026-11-03 13:00", 500, "SUCCESS", "B", "A", None))
    head = upi_analytics.headline(frame)
    assert (head["transactions"], head["failed"], head["value"], head["failed_value"]) == (5, 2, 1500, 700)
    assert head["success_rate"] == pytest.approx(0.6)
    assert head["technical_rate"] == pytest.approx(0.2) and head["business_rate"] == pytest.approx(0.2)
    banks = {row["bank"]: row for row in upi_analytics.bank_performance(frame)["banks"]}
    assert banks["A"]["failure_rate"] == pytest.approx(1 / 2) and banks["B"]["failure_rate"] == pytest.approx(1 / 3)
    assert banks["B"]["value"] == 1100


def test_overview_matches_a_direct_count(client, dataset, payments):
    shown = ok(client.get(f"/api/upi/datasets/{dataset}/overview"))
    failed = payments[payments["status"] == "FAILED"]
    assert shown["headline"]["transactions"] == len(payments)
    assert shown["headline"]["failed"] == len(failed)
    assert shown["headline"]["value"] == pytest.approx(payments["amount"].sum())
    assert sum(shown["series"]["count"]) == len(payments)
    assert sum(shown["series"]["failed"]) == len(failed)
    assert {row["reason"]: row["count"] for row in shown["reasons"]} == failed["failure_reason"].value_counts().to_dict()
    assert sum(sum(row) for row in shown["heatmap"]["count"]) == len(payments)


@pytest.mark.parametrize(("query", "keep"), [
    ({"payer_bank": "Neem Bank"}, lambda f: f["payer_bank"] == "Neem Bank"),
    ({"app": ["Comet Pay", "Peacock Pay"]}, lambda f: f["psp_app"].isin(["Comet Pay", "Peacock Pay"])),
    ({"type": "P2P", "status": "FAILED"}, lambda f: (f["txn_type"] == "P2P") & (f["status"] == "FAILED")),
    ({"state": "Kerala"}, lambda f: f["state"] == "Kerala"),
    ({"min_amount": 500, "max_amount": 2000}, lambda f: f["amount"].between(500, 2000)),
    ({"start": "2026-11-15", "end": "2026-11-17"}, lambda f: f["timestamp"].dt.strftime("%Y-%m-%d").between("2026-11-15", "2026-11-17")),
])
def test_filters_match_a_direct_selection(client, dataset, payments, query, keep):
    expected = payments[keep(payments)]
    assert len(expected) > 0
    assert ok(client.get(f"/api/upi/datasets/{dataset}/overview", params=query))["headline"]["transactions"] == len(expected)
    assert ok(client.get(f"/api/upi/datasets/{dataset}/transactions", params=query))["total"] == len(expected)


def test_filters_that_leave_nothing_or_make_no_sense_are_explained(client, dataset):
    address = f"/api/upi/datasets/{dataset}/overview"
    assert "No payments match" in refused(client.get(address, params={"payer_bank": "No such bank"}), 422)
    assert "after the end date" in refused(client.get(address, params={"start": "2026-11-20", "end": "2026-11-10"}))
    refused(client.get(address, params={"min_amount": -5}), 422)


def test_every_view_loads_and_adds_up(client, dataset, payments):
    base = f"/api/upi/datasets/{dataset}"
    for side in ("payer", "payee"):
        banks = ok(client.get(f"{base}/banks", params={"side": side}))["banks"]
        assert sum(bank["transactions"] for bank in banks) == len(payments)
        assert sum(bank["share"] for bank in banks) == pytest.approx(1)
        for bank in banks:
            assert bank["failure_low"] <= bank["failure_rate"] <= bank["failure_high"]
    assert sum(map(sum, ok(client.get(f"{base}/banks/matrix"))["count"])) == len(payments)
    detail = ok(client.get(f"{base}/banks/detail", params={"bank": "Neem Bank"}))
    assert detail["headline"]["transactions"] == (payments["payer_bank"] == "Neem Bank").sum()
    for granularity in ("hour", "day", "week"):
        trend = ok(client.get(f"{base}/trends", params={"granularity": granularity, "dimension": "network_type"}))
        assert sum(trend["series"]["count"]) == len(payments)
    for dimension in ok(client.get(f"{base}/filters"))["columns"]:
        ok(client.get(f"{base}/trends", params={"dimension": dimension}))
    refused(client.get(f"{base}/trends", params={"dimension": "password"}))


def test_payments_table_sorts_searches_and_pages(client, dataset, payments):
    address = f"/api/upi/datasets/{dataset}/transactions"
    first = ok(client.get(address, params={"sort": "amount", "size": 10}))
    assert [row["amount"] for row in first["rows"]] == sorted(payments["amount"], reverse=True)[:10]
    payer = payments["payer_id"].iloc[0]
    found = ok(client.get(address, params={"search": payer.lower(), "size": 100}))
    assert found["total"] == ((payments["payer_id"] == payer) | (payments["payee_id"] == payer)).sum()
    assert ok(client.get(address, params={"search": "%"}))["total"] == 0, "wildcards are plain text"
    assert "anomaly_label" not in first["rows"][0], "the planted label is not shown as if it were known"
    refused(client.get(address, params={"sort": "id; drop table"}))


def test_failure_reasons_are_split_into_technical_and_business():
    kinds = failure_class(pd.Series(["Payer bank timeout", "Insufficient balance", "Incorrect UPI PIN", "NPCI switch down", "Other"]))
    assert list(kinds) == ["Technical", "Business", "Business", "Technical", "Unclassified"]


def test_bands_have_no_gaps():
    frame = pd.DataFrame({"timestamp": pd.date_range("2026-11-01", periods=24, freq="h"), "amount": np.logspace(-1, 6, 24)})
    banded = with_bands(frame)
    assert banded["amount_band"].notna().all() and banded["hour_band"].notna().all()
    edge = with_bands(pd.DataFrame({"timestamp": pd.to_datetime(["2026-11-01"]), "amount": [100.0]}))
    assert str(edge["amount_band"].iloc[0]) == "₹100 to 500"


def test_wilson_interval_matches_published_values():
    low, high = upi_analytics.wilson_interval(10, 100)
    assert (low, high) == (pytest.approx(0.0552, abs=1e-4), pytest.approx(0.1744, abs=1e-4))
    assert upi_analytics.wilson_interval(0, 0) == (0.0, 1.0)


def test_uploads_without_the_optional_columns_still_work(client, payments):
    slim = payments[["timestamp", "amount", "status", "payer_bank", "payee_bank"]].head(2_600)
    base = f"/api/upi/datasets/{bring_in(client, 'upi', 'slim.csv', as_csv(slim))['id']}"
    for view in ("overview", "trends", "volume", "banks", "banks/matrix", "patterns", "transactions"):
        ok(client.get(f"{base}/{view}", params={"dimension": "payer_bank"} if view == "trends" else {}))
    assert result_of(client, client.post(f"{base}/anomalies/run", json={}))["flagged"] == 26
    assert result_of(client, client.post(f"{base}/train", json={"algorithms": ["logistic_regression"]}))["best"]


# --------------------------------------------------------------------------- monitoring and patterns
def steady(per_hour: int = 30, days: int = 14) -> pd.DataFrame:
    rng = np.random.default_rng(4)
    hours = pd.date_range("2026-11-02", periods=24 * days, freq="h").repeat(rng.poisson(per_hour, 24 * days))
    stamp = hours + pd.to_timedelta(rng.integers(0, 3600, len(hours)), unit="s")
    failed = rng.random(len(hours)) < 0.05
    return pd.DataFrame({"timestamp": stamp, "amount": 100.0, "status": np.where(failed, "FAILED", "SUCCESS"),
                         "payer_bank": rng.choice(["A", "B", "C"], len(hours)), "payee_bank": rng.choice(["A", "B", "C"], len(hours)),
                         "failure_reason": np.where(failed, "Bank server error", None)}).sort_values("timestamp", ignore_index=True)


def test_volume_monitor_finds_a_surge_and_a_drop_and_little_else():
    frame = steady()
    quiet = upi_monitor.volume_monitor(frame)["events"]
    assert len([event for event in quiet if event["unit"] == "hour"]) <= 1
    surge, drop = pd.Timestamp("2026-11-06 14:00"), pd.Timestamp("2026-11-10 09:00")
    hour = frame["timestamp"].dt.floor("h")
    changed = pd.concat([frame[~hour.between(drop, drop + pd.Timedelta(hours=1))], *[frame[hour == surge]] * 3]).sort_values("timestamp")
    events = {(event["direction"], pd.Timestamp(event["start"])) for event in upi_monitor.volume_monitor(changed)["events"]
              if event["unit"] == "hour"}
    assert {("surge", surge), ("drop", drop)} <= events


def test_an_outage_is_found_with_its_bank_and_time():
    frame = steady()
    assert upi_patterns.outages(frame) == []
    during = frame["timestamp"].between("2026-11-08 18:00", "2026-11-08 19:59:59") & (frame["payer_bank"] == "B")
    frame.loc[during, ["status", "failure_reason"]] = ["FAILED", "Payer bank timeout"]
    found = upi_patterns.outages(frame)
    assert (found[0]["bank"], found[0]["side"], found[0]["main_reason"]) == ("B", "payer", "Payer bank timeout")
    assert found[0]["start"] >= pd.Timestamp("2026-11-08 18:00") and found[0]["end"] <= pd.Timestamp("2026-11-08 20:00")
    # Customers typing a wrong PIN at the same time is not a bank outage.
    frame.loc[during, "failure_reason"] = "Incorrect UPI PIN"
    assert upi_patterns.outages(frame) == []


def test_risky_segments_find_a_planted_combination_but_not_noise():
    frame = steady(days=20)
    assert upi_patterns.risky_segments(frame)["segments"] == []
    weak = (frame["payer_bank"] == "A") & (frame["payee_bank"] == "C")
    chance = np.random.default_rng(1).random(len(frame)) < 0.25
    frame.loc[weak & chance, "status"] = "FAILED"
    top = upi_patterns.risky_segments(frame)["segments"][0]
    assert {(part["dimension"], part["value"]) for part in top["conditions"]} == {("payer_bank", "A"), ("payee_bank", "C")}


# --------------------------------------------------------------------------- failure prediction
def test_past_window_counts_only_earlier_rows_of_the_same_group():
    seconds, group = np.array([0, 10, 10, 50, 200]), np.array([0, 0, 0, 1, 0])
    assert past_window(seconds, group, 100, np.ones(5))[0].tolist() == [0, 1, 1, 0, 0]


def test_features_never_look_ahead(payments):
    """Cutting off the future, or changing a payment's own result, must not change its inputs."""
    cut = 3_000
    whole = build_features(payments)
    earlier = build_features(payments.iloc[:cut])
    pd.testing.assert_frame_equal(whole.iloc[:cut], earlier)
    changed = payments.iloc[:cut].copy()
    last = changed.index[-1]
    changed.loc[last, ["status", "failure_reason", "response_ms"]] = ["FAILED" if changed.loc[last, "status"] == "SUCCESS" else "SUCCESS", "x", 1.0]
    pd.testing.assert_series_equal(build_features(changed).loc[last], earlier.loc[last])


def test_results_of_a_payment_are_not_model_inputs(payments):
    names = set(build_features(payments).columns)
    assert not names & {"status", "failure_reason", "response_ms", "anomaly_label", "txn_id", "id"}


def test_all_three_models_beat_chance_and_the_best_one_is_active(client, trained):
    assert set(trained["model_ids"]) == set(failure_model.ALGORITHMS)
    models = ok(client.get("/api/upi/models"))
    models = {model["id"]: model for model in (models["rows"] if isinstance(models, dict) and "rows" in models else models)}
    for number in trained["model_ids"].values():
        metrics = models[number]["metrics"]
        assert metrics["roc_auc"] > 0.62
        assert metrics["average_precision"] > 1.5 * metrics["positive_rate"]
    assert models[trained["best_model_id"]]["is_active"]
    assert sum(bool(model["is_active"]) for model in models.values()) == 1


def test_a_model_trained_on_shuffled_results_learns_nothing(payments):
    """If this scored well, some input would be leaking the answer."""
    shuffled = payments.copy()
    order = np.random.default_rng(0).permutation(len(payments))
    shuffled["status"] = payments["status"].to_numpy()[order]
    result = failure_model.train_models(shuffled, ["logistic_regression"], NO_PROGRESS)[0]
    assert 0.40 < result["metrics"]["roc_auc"] < 0.60


def test_periods_run_from_past_to_future_and_small_files_still_train(payments):
    few = payments.iloc[:2_000]
    details = failure_model.train_models(few, ["logistic_regression"], NO_PROGRESS)[0]["details"]["periods"]
    assert details["train"]["end"] <= details["tune"]["start"] and details["tune"]["end"] <= details["test"]["start"]
    assert sum(part["rows"] for part in details.values()) == 2_000
    assert min(part["failed"] for part in details.values()) >= 10


def test_too_little_data_to_train_is_explained(payments):
    with pytest.raises(AppError, match="at least 1,000 payments"):
        failure_model.train_models(payments.head(400), ["xgboost"], NO_PROGRESS)
    calm = payments.head(1_500).assign(status="SUCCESS")
    calm.loc[calm.index[:12], "status"] = "FAILED"
    with pytest.raises(AppError, match="12 failed payments out of 1,500"):
        failure_model.train_models(calm, ["xgboost"], NO_PROGRESS)


def test_one_payment_is_predicted_with_reasons(client, dataset, trained):
    payment = {"amount": 900, "timestamp": "2026-11-25T19:30:00", "payer_bank": "Banyan Bank", "payee_bank": "Neem Bank",
               "psp_app": "Comet Pay", "txn_type": "P2M", "network_type": "5G", "device_type": "iOS"}
    address = f"/api/upi/datasets/{dataset}/predict"
    good = ok(client.post(address, json=payment))
    risky = ok(client.post(address, json={**payment, "timestamp": "2026-11-25T23:30:00", "payer_bank": "Sandal Bank", "payee_bank": "Mahua Bank",
                                          "network_type": "3G", "device_type": "Feature phone", "txn_type": "Collect request", "amount": 60_000}))
    assert 0 <= good["probability"] < risky["probability"] <= 1
    assert risky["drivers"] and risky["context"]["history_rows"] > 0
    ok(client.post(address, json={"amount": 10, "timestamp": "2026-11-25T10:00:00", "payer_bank": "Never seen", "payee_bank": "Unknown"}))
    refused(client.post(address, json={**payment, "amount": 0}), 422)
    refused(client.post(address, json={**payment, "model_id": 999_999}), 404)
    assert ok(client.get("/api/upi/predictions"))[0]["kind"] == "single"


def test_a_file_of_payments_is_scored(client, dataset, trained, payments):
    batch = as_csv(payments.tail(300).drop(columns=["status", "failure_reason", "response_ms"]))
    upload = ok(client.post("/api/upi/scoring/uploads", files={"file": ("new.csv", batch)}, data={"confirmed": "true"}), 201)
    answer = ok(client.post(f"/api/upi/datasets/{dataset}/score/{upload['upload_id']}", json={"mapping": upload["mapping"]}))
    chances = [row["failure_probability"] for row in answer["rows"]]
    assert answer["summary"]["rows"] == sum(answer["summary"]["histogram"]) == 300
    assert chances == sorted(chances, reverse=True) and 0 <= chances[-1] <= chances[0] <= 1
    saved = client.get(f"/api/upi/reports/{answer['report_id']}/download")
    assert len(pd.read_csv(io.BytesIO(saved.content))) == 300


def test_new_payments_are_scored_exactly_like_the_ones_the_model_was_tested_on(payments):
    """A difference here would mean the tested quality says nothing about real use."""
    bundle = failure_model.train_models(payments, ["logistic_regression"], NO_PROGRESS)[0]["bundle"]
    inputs = build_features(payments)[bundle["numeric"] + bundle["categorical"]]
    in_place = bundle["pipeline"].predict_proba(inputs)[:, 1]
    from_file = failure_model.score_batch(bundle, payments, payments.tail(300))["failure_probability"]
    np.testing.assert_allclose(from_file, in_place[-300:], atol=1e-4)
    for row in (2_500, 4_400):
        one = failure_model.score_payment(bundle, payments, payments.iloc[row].to_dict())
        assert one["probability"] == pytest.approx(in_place[row], abs=1e-6)


# --------------------------------------------------------------------------- unusual payments
def test_planted_payments_are_found_without_reading_the_label(payments):
    share = payments["anomaly_label"].mean()
    flagged, summary = anomaly_model.detect(payments.assign(id=range(len(payments))), max(share, 0.005), NO_PROGRESS)
    assert summary["planted"]["roc_auc"] > 0.97
    assert summary["planted"]["recall"] > 0.6
    hidden, _ = anomaly_model.detect(payments.assign(id=range(len(payments)), anomaly_label=0), max(share, 0.005), NO_PROGRESS)
    assert flagged["id"].tolist() == hidden["id"].tolist()
    assert all(flagged["reasons"].str.len() > 0)


def test_the_check_runs_from_the_page_and_its_table_filters(client, dataset, payments):
    count = round(0.02 * len(payments))
    assert result_of(client, client.post(f"/api/upi/datasets/{dataset}/anomalies/run", json={"share": 0.02}))["flagged"] == count
    shown = ok(client.get(f"/api/upi/datasets/{dataset}/anomalies"))
    assert shown["table"]["total"] == sum(shown["by_day"]["count"]) == count
    category = shown["table"]["rows"][0]["category"]
    part = ok(client.get(f"/api/upi/datasets/{dataset}/anomalies", params={"category": category}))
    assert 0 < part["table"]["total"] <= count and {row["category"] for row in part["table"]["rows"]} == {category}
    refused(client.post(f"/api/upi/datasets/{dataset}/anomalies/run", json={"share": 0.9}), 422)


def test_a_job_that_cannot_work_fails_with_a_reason(client, payments):
    tiny = bring_in(client, "upi", "tiny.csv", as_csv(payments.head(60)))["id"]
    for path, message in (("anomalies/run", "at least 500"), ("train", "at least 1,000")):
        job = finish(client, client.post(f"/api/upi/datasets/{tiny}/{path}", json={}))
        assert job["status"] == "failed" and message in job["error"]
    refused(client.post(f"/api/upi/datasets/{tiny}/train", json={"algorithms": ["magic"]}))


def test_filter_describes_itself_for_reports():
    chosen = UpiFilter(payer_banks=("Neem Bank",), min_amount=500)
    assert chosen.describe() == {"Payer bank": "Neem Bank", "Amount": "₹500 to any"}


def test_wrong_file_type_is_refused(client):
    refused(send(client, "upi", "payments.exe", b"MZ"))
