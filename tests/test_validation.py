"""Are the reported model results honest? These tests check the way of testing, not how good a model is."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from sklearn import metrics

from backend.analytics import upi_monitor
from backend.graph_analytics.builder import AmlConfig, TransferBook
from backend.graph_analytics.features import account_features
from backend.ml_models import evaluation
from backend.ml_models.aml import account_model
from backend.ml_models.reconciliation import matcher
from backend.ml_models.upi import failure_model
from backend.ml_models.upi.features import build_features
from backend.preprocessing import column_mapping, pipeline
from backend.preprocessing.schemas import SCHEMAS
from backend.reconciliation import similarity
from datasets.generators.aml import generate_aml
from datasets.generators.upi import generate_upi

QUIET = lambda _share, _message: None  # noqa: E731


def _clean(module: str, raw: pd.DataFrame) -> pd.DataFrame:
    text = raw.astype(object).where(raw.notna(), None)
    return pipeline.prepare(module, text, column_mapping.suggest_mapping(text, SCHEMAS[module])[0]).frame


@pytest.fixture(scope="module")
def payments() -> pd.DataFrame:
    return _clean("upi", generate_upi(rows=6_000, days=30, seed=81)).sort_values("timestamp", kind="stable").reset_index(drop=True)


@pytest.fixture(scope="module")
def network() -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    frame = _clean("aml", generate_aml(rows=5_000, accounts=500, days=90, seed=81))
    features = account_features(TransferBook(frame), AmlConfig())
    return frame, features, account_model.account_labels(frame).reindex(features.index)


# --------------------------------------------------------------------------- the figures themselves
def test_reported_figures_equal_a_direct_calculation(payments):
    """Score the test period again from the saved model and compare every figure with scikit-learn."""
    trained = failure_model.train_models(payments, ["logistic_regression"], QUIET)[0]
    bundle, reported = trained["bundle"], trained["metrics"]
    later = payments.index[-reported["rows"]:]
    features = build_features(payments).loc[later, bundle["numeric"] + bundle["categorical"]]
    truth = (payments.loc[later, "status"] == "FAILED").astype(int)
    score = bundle["pipeline"].predict_proba(features)[:, 1]
    marked = score >= bundle["threshold"]
    expected = {
        "accuracy": metrics.accuracy_score(truth, marked), "precision": metrics.precision_score(truth, marked),
        "recall": metrics.recall_score(truth, marked), "f1": metrics.f1_score(truth, marked),
        "roc_auc": metrics.roc_auc_score(truth, score), "average_precision": metrics.average_precision_score(truth, score),
        "brier": metrics.brier_score_loss(truth, score), "log_loss": metrics.log_loss(truth, score), "positive_rate": truth.mean()}
    for name, value in expected.items():
        assert reported[name] == pytest.approx(value, abs=1e-6), name


def test_the_range_of_a_roc_auc_matches_repeated_sampling():
    rng = np.random.default_rng(5)
    truth = (rng.random(1_500) < 0.12).astype(int)
    score = rng.normal(size=1_500) + 0.9 * truth
    result = evaluation.evaluate(truth, score.clip(0, 1), 0.5)
    drawn = []
    for _ in range(300):
        rows = rng.integers(0, len(truth), len(truth))
        drawn.append(metrics.roc_auc_score(truth[rows], score.clip(0, 1)[rows]))
    low, high = np.quantile(drawn, [0.025, 0.975])
    assert result["roc_auc_low"] < result["roc_auc"] < result["roc_auc_high"]
    assert result["roc_auc_high"] - result["roc_auc_low"] == pytest.approx(high - low, rel=0.25)


# --------------------------------------------------------------------------- nothing leaks into a test
def test_the_test_period_never_influences_training_or_the_choice_of_model(payments):
    """Turn every result in the test period around: the model, its warning level and the choice must stay the same."""
    before = failure_model.train_models(payments, ["logistic_regression"], QUIET)[0]
    start = len(payments) - before["metrics"]["rows"]
    changed = payments.copy()
    changed.loc[changed.index[start:], "status"] = payments["status"].iloc[start:].map({"SUCCESS": "FAILED", "FAILED": "SUCCESS"})
    after = failure_model.train_models(changed, ["logistic_regression"], QUIET)[0]
    assert after["bundle"]["threshold"] == before["bundle"]["threshold"] and after["selection"] == before["selection"]
    weights = [run["bundle"]["pipeline"].named_steps["model"].coef_ for run in (before, after)]
    assert np.array_equal(*weights)
    assert after["metrics"]["roc_auc"] != before["metrics"]["roc_auc"]


def test_linked_accounts_are_never_split_between_training_and_test(network):
    frame, features, labels = network
    groups = account_model.linked_groups(frame, features.index)
    marked = frame[frame["label_suspicious"] == 1]
    number = pd.Series(groups, index=features.index)
    assert (number[marked["from_account"]].to_numpy() == number[marked["to_account"]].to_numpy()).all()
    folds, together = account_model._folds(labels.to_numpy(), groups)
    assert together and sorted(np.concatenate([held for _, held in folds])) == list(range(len(features)))
    for rest, held in folds:
        assert not set(groups[rest]) & set(groups[held])


def test_a_single_labelled_ring_falls_back_to_single_accounts_and_says_so(network):
    _, features, labels = network
    trained = account_model.train_models(features, labels, ["logistic_regression"], QUIET, np.zeros(len(features), dtype=int))[0]
    assert trained["details"]["folds"] == {"count": 5, "groups_kept_together": False}


@pytest.mark.parametrize("algorithm", ["random_forest", "xgboost"])
def test_account_models_learn_nothing_from_mixed_up_labels(network, algorithm):
    _, features, labels = network
    mixed = pd.Series(np.random.default_rng(4).permutation(labels.to_numpy()), index=labels.index)
    found = account_model.train_models(features, mixed, [algorithm], QUIET)[0]["metrics"]
    assert found["roc_auc_low"] < 0.55 and found["roc_auc"] < 0.62


def test_a_cut_off_is_chosen_without_the_rows_it_is_judged_on():
    """On pure noise, the best cut-off for all rows looks better than one chosen on the other rows."""
    rng = np.random.default_rng(8)
    truth, score = (rng.random(400) < 0.2).astype(int), rng.random(400)
    order = rng.permutation(400)
    folds = [(np.setdiff1d(order, part), part) for part in np.array_split(order, 5)]
    cut = evaluation.best_f1_threshold(truth, score)
    honest = evaluation.evaluate(truth, score, cut, evaluation.flag_by_fold(truth, score, folds))
    assert honest["f1"] <= evaluation.evaluate(truth, score, cut)["f1"]


def test_the_matcher_is_tested_on_files_that_decide_nothing(monkeypatch):
    """Swap the answers of the test files only: the cut-off and the choice of model must not move."""
    assert not set(matcher._TRAIN_SEEDS) & set(matcher._TEST_SEEDS)

    def train(swapped: bool) -> list[dict]:
        def made_up(seed: int) -> pd.DataFrame:
            rng = np.random.default_rng(seed)
            table = pd.DataFrame(rng.random((160, len(similarity.FEATURES))), columns=similarity.FEATURES)
            label = (table[similarity.FEATURES[0]] + 0.3 * rng.random(160) > 0.4).astype(int)
            return table.assign(label=1 - label if swapped and seed in matcher._TEST_SEEDS else label)

        monkeypatch.setattr(matcher, "labelled_pairs", made_up)
        return matcher.train_models(pd.DataFrame(columns=[*similarity.FEATURES, "label"]), QUIET)

    first, second = train(False), train(True)
    for one, other in zip(first, second, strict=True):
        assert one["metrics"]["threshold"] == other["metrics"]["threshold"] and one["selection"] == other["selection"]
        assert one["metrics"]["roc_auc"] == pytest.approx(1 - other["metrics"]["roc_auc"])


# --------------------------------------------------------------------------- volume and explanations
def test_the_expected_volume_is_tested_on_weeks_it_has_not_seen(payments):
    check = upi_monitor.volume_monitor(payments)["check"]["hour"]
    assert check["weeks"] == 2 and check["average"] > 0
    assert 0 < check["expected"]["mae"] <= check["expected"]["rmse"]
    assert check["expected"]["mae"] < check["last_week"]["mae"]


def test_a_change_in_the_last_week_does_not_reach_its_own_forecast():
    hours = pd.date_range("2026-10-01", periods=24 * 28 + 1, freq="h")
    count = pd.Series(20.0 + 10 * np.sin(np.arange(len(hours)) / 24 * 2 * np.pi), index=hours)
    design = upi_monitor._hour_design(hours)
    until = len(count) - 1 - 168
    surprise = count.copy()
    surprise.iloc[until:] *= 5
    assert np.allclose(upi_monitor._expected(count, design, until)[0], upi_monitor._expected(surprise, design, until)[0])


def test_short_datasets_have_no_volume_test():
    few = _clean("upi", generate_upi(rows=2_000, days=12, seed=3)).sort_values("timestamp").reset_index(drop=True)
    assert upi_monitor.volume_monitor(few)["check"] == {"hour": None, "day": None}


def test_reasons_for_a_model_answer_come_from_the_model(network):
    """A model that only looks at one measure must name that measure and nothing else."""

    class OneMeasure:
        def predict_proba(self, table: np.ndarray) -> np.ndarray:
            chance = 1 / (1 + np.exp(-(table[:, names.index("near_threshold")] * 6 - 2)))
            return np.column_stack([1 - chance, chance])

    _, features, _ = network
    names = list(features.columns)
    account = features["near_threshold"].idxmax()
    reasons = account_model.drivers({"model": OneMeasure(), "features": names}, features, account)
    assert [item["label"] for item in reasons] == ["Transfers just below the threshold"] and reasons[0]["effect"] > 0
