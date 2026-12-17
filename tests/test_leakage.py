"""Leakage and cutoff tests for the delay-risk tool.

Model A may use only schedule facts; Model B may use only what is known two
hours before departure. These tests fail if either rule is broken.
"""
import datetime as dt

import duckdb
import numpy as np
import pandas as pd
import pytest

from src import config, features


# ---------------------------------------------------------------- Model A
def test_model_a_inputs_exclude_forbidden_columns():
    assert not set(features.MODEL_A_INPUTS) & features.FORBIDDEN


def test_model_a_feature_names_do_not_name_forbidden_columns():
    lowered = {f.lower() for f in features.FORBIDDEN}
    for name in features.NUMERIC_A:
        assert name.lower() not in lowered
        for bad in ["arrival_delay", "departure_delay", "taxi", "wheels", "elapsed", "air_time",
                    "cancel", "divert", "_delay", "tail"]:
            assert bad not in name.lower(), f"{name} looks like an outcome column"


def _toy_flights(n=400, seed=0) -> pd.DataFrame:
    """A small synthetic `flights` table with every column the base query reads."""
    rng = np.random.default_rng(seed)
    dates = pd.to_datetime("2015-01-01") + pd.to_timedelta(rng.integers(0, 365, n), unit="D")
    hours = rng.integers(5, 23, n)
    return pd.DataFrame({
        "ROW_ID": np.arange(1, n + 1), "AIRLINE": rng.choice(["AA", "DL"], n),
        "FLIGHT_NUMBER": rng.integers(1, 20, n), "ORIGIN_AIRPORT": rng.choice(["ATL", "ORD"], n),
        "DESTINATION_AIRPORT": rng.choice(["LAX", "JFK"], n), "FLIGHT_DATE": dates.date,
        "DAY_OF_WEEK": dates.day_of_week + 1, "MONTH": dates.month,
        "SCHEDULED_DEPARTURE": [f"{h:02d}00" for h in hours], "SCHEDULED_ARRIVAL": [f"{(h + 2) % 24:02d}30" for h in hours],
        "SCHED_DEP_HOUR": hours, "SCHED_ARR_HOUR": (hours + 2) % 24, "DISTANCE": rng.integers(200, 2500, n),
        "SCHEDULED_TIME": rng.integers(60, 300, n), "MEASURED": True,
        "IS_DELAYED": rng.random(n) < 0.2,
        # outcome columns present in the table, but must never be read
        "ARRIVAL_DELAY": rng.integers(-20, 200, n), "DEPARTURE_DELAY": rng.integers(-10, 200, n),
    })


def _encode(flights: pd.DataFrame, train_where: str) -> pd.DataFrame:
    con = duckdb.connect()
    con.register("flights_df", flights)
    con.execute("CREATE TABLE flights AS SELECT * FROM flights_df")
    features.register_base(con)
    base_cols = set(con.execute("SELECT * FROM base LIMIT 0").df().columns)
    allowed = set(features.MODEL_A_INPUTS) | {"ROW_ID", "y", "iso_week", "fold", "rnd_bucket"}
    assert base_cols <= allowed, f"base reads more than the schedule: {base_cols - allowed}"
    te, _ = features.target_encodings(con, train_where)
    return te.sort_values("ROW_ID").reset_index(drop=True)


def test_base_reads_only_schedule_columns():
    _encode(_toy_flights(), "MONTH IN (1, 2, 3, 4, 5, 6, 7, 8)")


def test_past_rates_ignore_test_month_outcomes():
    """Changing every Nov-Dec outcome must not change any past-rate feature."""
    flights = _toy_flights()
    a = _encode(flights, "MONTH IN (1, 2, 3, 4, 5, 6, 7, 8)")
    flipped = flights.copy()
    test = flipped.MONTH.isin([9, 10, 11, 12])
    flipped.loc[test, "IS_DELAYED"] = ~flipped.loc[test, "IS_DELAYED"]
    b = _encode(flipped, "MONTH IN (1, 2, 3, 4, 5, 6, 7, 8)")
    pd.testing.assert_frame_equal(a, b)


def test_training_rows_do_not_see_their_own_outcome():
    """Out-of-fold: flipping one training flight's outcome leaves its own features unchanged."""
    flights = _toy_flights()
    row = flights.index[flights.MONTH.isin(config.TRAIN_MONTHS)][0]
    a = _encode(flights, "MONTH IN (1, 2, 3, 4, 5, 6, 7, 8)")
    flipped = flights.copy()
    flipped.loc[row, "IS_DELAYED"] = ~flipped.loc[row, "IS_DELAYED"]
    b = _encode(flipped, "MONTH IN (1, 2, 3, 4, 5, 6, 7, 8)")
    rid = flights.loc[row, "ROW_ID"]
    pd.testing.assert_series_equal(a[a.ROW_ID == rid].iloc[0], b[b.ROW_ID == rid].iloc[0], check_names=False)


# ---------------------------------------------------------------- Model B cutoff
UTC = dt.datetime(2015, 11, 10, 15, 0)          # this flight's scheduled departure, UTC


def test_previous_flight_departed_before_cutoff_is_revealed():
    r = features.model_b_cutoff_logic(UTC - dt.timedelta(hours=4), UTC - dt.timedelta(hours=3, minutes=30), UTC, 30)
    assert r == {"status": "departed", "prev_dep_delay_known": 30, "prev_late_so_far": None}


def test_previous_flight_departing_after_cutoff_is_hidden():
    # scheduled 2h30 before, actually left 1h before (after the 2h cutoff): delay must stay hidden
    r = features.model_b_cutoff_logic(UTC - dt.timedelta(hours=2, minutes=30), UTC - dt.timedelta(hours=1), UTC, 90)
    assert r["status"] == "not yet departed"
    assert r["prev_dep_delay_known"] is None
    assert r["prev_late_so_far"] == 30           # only "at least 30 min late" is known at the cutoff


def test_previous_flight_exactly_at_cutoff_counts_as_departed():
    r = features.model_b_cutoff_logic(UTC - dt.timedelta(hours=3), UTC - dt.timedelta(hours=2), UTC, 60)
    assert r["status"] == "departed"


def test_previous_flight_scheduled_after_cutoff_has_no_lateness():
    r = features.model_b_cutoff_logic(UTC - dt.timedelta(hours=1), UTC - dt.timedelta(minutes=50), UTC, 10)
    assert r == {"status": "not yet departed", "prev_dep_delay_known": None, "prev_late_so_far": 0}


def test_first_flight_of_day_has_no_previous():
    assert features.model_b_cutoff_logic(None, None, UTC, None)["status"] == "none"


def test_sql_cutoff_matches_python_rule(tmp_path, monkeypatch):
    """The SQL used in training applies the same cutoff as the Python rule."""
    cases = [  # (prev sched dep, prev actual dep, prev delay)
        (UTC - dt.timedelta(hours=4), UTC - dt.timedelta(hours=3, minutes=30), 30),
        (UTC - dt.timedelta(hours=2, minutes=30), UTC - dt.timedelta(hours=1), 90),
        (UTC - dt.timedelta(hours=3), UTC - dt.timedelta(hours=2), 60),
        (UTC - dt.timedelta(hours=1), UTC - dt.timedelta(minutes=50), 10),
    ]
    chains = pd.DataFrame({
        "ROW_ID": range(1, len(cases) + 1), "prev_row_id": [100] * len(cases),
        "SCHED_DEP_UTC": [UTC] * len(cases), "prev_sched_dep_utc": [c[0] for c in cases],
        "prev_dep_utc": [c[1] for c in cases], "prev_dep_delay": [c[2] for c in cases],
        "sched_turn_minutes": [45] * len(cases), "position": [2] * len(cases),
    })
    monkeypatch.setattr(config, "DATA_INTERIM", tmp_path)
    chains.to_parquet(tmp_path / "chains.parquet")
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    out = features.model_b_features(con).sort_values("ROW_ID").reset_index(drop=True)
    for i, (psd, pdu, delay) in enumerate(cases):
        rule = features.model_b_cutoff_logic(psd, pdu, UTC, delay)
        assert bool(out.prev_status_departed[i]) == (rule["status"] == "departed")
        assert bool(out.prev_status_not_yet[i]) == (rule["status"] == "not yet departed")
        known = out.prev_dep_delay_known[i]
        assert (pd.isna(known) and rule["prev_dep_delay_known"] is None) or known == rule["prev_dep_delay_known"]
        so_far = out.prev_late_so_far[i]
        assert (pd.isna(so_far) and rule["prev_late_so_far"] is None) or so_far == rule["prev_late_so_far"]
