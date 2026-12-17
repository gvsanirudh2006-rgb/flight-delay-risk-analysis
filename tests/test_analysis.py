"""Checks on the saved analysis outputs."""
import pandas as pd
import pytest

from src import config, metrics

pytestmark = pytest.mark.skipif(not (config.TABLES / "airport_kpis.csv").exists(),
                                reason="analysis not run; run python run_all.py")


def test_october_in_airport_and_route_results():
    airports = pd.read_csv(config.TABLES / "airport_kpis.csv")
    routes = pd.read_csv(config.TABLES / "route_kpis.csv")
    assert airports["october_flights"].sum() == 486_165
    assert routes["october_flights"].sum() > 0
    fix = pd.read_csv(config.TABLES / "airport_october_fix_before_after.csv")
    assert (fix["flights_after_fix"] > fix["flights_before_fix"]).all()


def test_airline_month_rates_are_ratios_of_sums():
    am = pd.read_csv(config.TABLES / "airline_month_delay_rate.csv")
    recomputed = 100 * am["delayed"] / am["measured"]
    assert (recomputed - am["delay_rate"]).abs().max() < 1e-9
    # the overall rate is the ratio of the summed counts, not a mean of rates
    k = metrics.load()["analysis"]["kpis"]
    assert abs(k["delay_rate"] - 100 * am["delayed"].sum() / am["measured"].sum()) < 1e-9


def test_route_threshold_respected():
    routes = pd.read_csv(config.TABLES / "route_kpis.csv")
    assert routes["scheduled"].min() >= config.MIN_ROUTE_FLIGHTS


def test_cause_shares_sum_to_100():
    shares = metrics.load()["analysis"]["kpis"]["cause_share"]
    assert abs(sum(shares.values()) - 100) < 1e-6


def test_every_hypothesis_has_a_verdict():
    v = pd.read_csv(config.TABLES / "hypothesis_verdicts.csv")
    assert list(v["id"]) == [f"H{i}" for i in range(1, 9)]
    assert set(v["verdict"]) <= {"Right", "Partly right", "Wrong"}
