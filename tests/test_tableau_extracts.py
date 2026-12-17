"""The Tableau extracts must add up to the cleaned data exactly."""
import pytest
from tableauhyperapi import Connection, HyperProcess, Telemetry

from src import config, metrics

HYPER = config.TABLEAU / "data" / "flights_summary.hyper"
pytestmark = pytest.mark.skipif(not HYPER.exists(), reason="build the Tableau extracts first")


@pytest.fixture(scope="module")
def totals():
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                      parameters={"log_dir": str(config.DATA_INTERIM)}) as hyper:
        with Connection(hyper.endpoint, HYPER) as hc:
            row = hc.execute_list_query("""SELECT SUM(scheduled), SUM(cancelled), SUM(diverted), SUM(measured),
                SUM(delayed), SUM(delayed_minutes) FROM "Extract"."flights_summary" """)[0]
            cause_cols = [c for c in ("air_system_minutes", "security_minutes", "airline_minutes",
                                      "late_aircraft_minutes", "weather_minutes")]
            causes = hc.execute_list_query(
                "SELECT " + ", ".join(f"SUM({c})" for c in cause_cols) + ' FROM "Extract"."flights_summary"')[0]
    return dict(zip(["scheduled", "cancelled", "diverted", "measured", "delayed", "delayed_minutes"], row)), causes


def test_counts_match_cleaned_data(totals):
    t, _ = totals
    k = metrics.load()["analysis"]["kpis"]
    for name in ["scheduled", "cancelled", "diverted", "measured", "delayed"]:
        assert t[name] == k[name], name


def test_rates_rebuilt_from_sums_match(totals):
    t, causes = totals
    k = metrics.load()["analysis"]["kpis"]
    assert 100 * t["delayed"] / t["measured"] == pytest.approx(k["delay_rate"], abs=1e-9)
    assert 100 * t["cancelled"] / t["scheduled"] == pytest.approx(k["cancel_rate"], abs=1e-9)
    assert t["delayed_minutes"] / t["delayed"] == pytest.approx(k["avg_delay_of_delayed"], abs=1e-9)
    assert sum(causes) == pytest.approx(k["cause_minutes_total"])
