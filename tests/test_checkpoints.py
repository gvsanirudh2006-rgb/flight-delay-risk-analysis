"""Checkpoints: figures profiled independently before this code was written.

If one fails, investigate the data; never edit the expected value to force a pass.
These tests read the cleaned data, so run `python run_all.py` (or
`python -m src.clean`) first.
"""
import duckdb
import pandas as pd
import pytest

from src import clean, config, load

pytestmark = pytest.mark.skipif(
    not list(config.CLEAN_PARQUET_DIR.glob("MONTH=*/*.parquet")),
    reason="cleaned data not built; run python run_all.py")


@pytest.fixture(scope="module")
def con():
    connection = load.connect()
    clean.register_clean(connection)
    return connection


def one(con, sql):
    return con.execute(sql).fetchall()[0][0]


def test_rows_and_days(con):
    assert one(con, "SELECT count(*) FROM flights") == 5_819_079
    assert one(con, "SELECT count(DISTINCT FLIGHT_DATE) FROM flights") == 365
    assert one(con, "SELECT min(FLIGHT_DATE)::VARCHAR FROM flights") == "2015-01-01"
    assert one(con, "SELECT max(FLIGHT_DATE)::VARCHAR FROM flights") == "2015-12-31"


def test_no_exact_duplicates():
    if not config.RAW_PARQUET.exists():
        pytest.skip("raw parquet cache not present")
    connection = load.connect()
    load.register_raw(connection)
    dupes = one(connection, "SELECT count(*) FROM (SELECT * EXCLUDE (ROW_ID) FROM raw_flights "
                            "GROUP BY ALL HAVING count(*) > 1)")
    assert dupes == 0


def test_airlines_and_airports(con):
    assert one(con, "SELECT count(*) FROM airlines") == 14
    assert one(con, "SELECT count(*) FROM airports_clean") == 322
    assert one(con, "SELECT count(DISTINCT AIRLINE) FROM flights") == 14


def test_cancelled_diverted(con):
    assert one(con, "SELECT count(*) FROM flights WHERE CANCELLED") == 89_884
    assert one(con, "SELECT count(*) FROM flights WHERE DIVERTED") == 15_187


def test_arrival_delay_and_delayed(con):
    assert one(con, "SELECT count(*) FROM flights WHERE ARRIVAL_DELAY IS NOT NULL") == 5_714_008
    assert one(con, "SELECT count(*) FROM flights WHERE MEASURED") == 5_714_008
    assert one(con, "SELECT count(*) FROM flights WHERE IS_DELAYED") == 1_063_439
    # exactly 15 minutes counts as delayed
    assert one(con, "SELECT bool_and(IS_DELAYED) FROM flights WHERE ARRIVAL_DELAY = 15 AND MEASURED")


def test_delay_rates(con):
    excl = one(con, "SELECT 100.0 * count(*) FILTER (WHERE IS_DELAYED) / count(*) FILTER (WHERE MEASURED) FROM flights")
    incl = one(con, "SELECT 100.0 * count(*) FILTER (WHERE IS_DELAYED) / count(*) FILTER (WHERE NOT CANCELLED) FROM flights")
    assert round(excl, 2) == 18.61
    assert round(incl, 2) == 18.56


def test_blank_tail_numbers_all_cancelled(con):
    assert one(con, "SELECT count(*) FROM flights WHERE TAIL_NUMBER IS NULL") == 14_721
    assert one(con, "SELECT count(*) FROM flights WHERE TAIL_NUMBER IS NULL AND NOT CANCELLED") == 0


def test_cause_rows_are_delayed_rows(con):
    causes = " OR ".join(f"{c} IS NOT NULL" for c in config.CAUSE_COLUMNS)
    assert one(con, f"SELECT count(*) FROM flights WHERE {causes}") == 1_063_439
    assert one(con, f"SELECT count(*) FROM flights WHERE ({causes}) <> coalesce(IS_DELAYED, false)") == 0


def test_october_codes_recovered(con):
    raw = config.RAW_PARQUET
    if raw.exists():
        n = one(duckdb.connect(), f"SELECT count(*) FROM '{raw.as_posix()}' WHERE MONTH = '10' "
                                  "AND regexp_matches(ORIGIN_AIRPORT, '^[0-9]{5}$')")
        assert n == 486_165
    assert one(con, "SELECT count(*) FROM flights WHERE MONTH = 10") == 486_165
    assert one(con, "SELECT count(*) FROM flights WHERE MONTH = 10 AND FLAG_CODE_RECOVERED") == 486_165
    # every flight, October included, now joins to a known airport at both ends
    assert one(con, """SELECT count(*) FROM flights f
                       JOIN airports_clean o ON f.ORIGIN_AIRPORT = o.IATA_CODE
                       JOIN airports_clean d ON f.DESTINATION_AIRPORT = d.IATA_CODE""") == 5_819_079


def test_code_map_is_one_to_one():
    code_map = pd.read_csv(config.AIRPORT_CODE_MAP, dtype=str)
    assert len(code_map) == 307
    assert code_map["numeric_code"].is_unique
    assert code_map["iata_code"].is_unique
    assert (code_map["bts_check"] == "confirmed").all()


def test_weekday_one_is_monday(con):
    assert one(con, "SELECT count(*) FROM flights WHERE DAY_OF_WEEK <> isodow(FLIGHT_DATE)") == 0
    assert one(con, "SELECT DISTINCT WEEKDAY_NAME FROM flights WHERE DAY_OF_WEEK = 1") == "Monday"


def test_us_airways_jan_to_jun(con):
    months = [r[0] for r in con.execute("SELECT DISTINCT MONTH FROM flights WHERE AIRLINE='US' ORDER BY 1").fetchall()]
    assert months == [1, 2, 3, 4, 5, 6]


def test_odd_value_counts(con):
    assert one(con, "SELECT count(*) FROM flights WHERE DEPARTURE_TIME IS NOT NULL AND CANCELLED") == 3_731
    assert one(con, "SELECT count(*) FROM flights WHERE SCHEDULED_TIME IS NULL") == 6
    assert one(con, "SELECT count(*) FROM flights WHERE FLAG_DELAY_SUM") == 1
    assert one(con, "SELECT count(*) FROM flights WHERE DIVERTED AND ARRIVAL_TIME IS NOT NULL") == 12_558
    assert one(con, "SELECT count(*) FROM flights WHERE DEPARTURE_DELAY > 720 AND MEASURED") == 865
    assert 20 <= one(con, "SELECT count(*) FROM flights WHERE FLAG_SPEED_HIGH") <= 35
    assert 30 <= one(con, "SELECT count(*) FROM flights WHERE FLAG_SPEED_LOW") <= 45


def test_utc_times_are_consistent(con):
    # scheduled arrival is always after scheduled departure in UTC
    assert one(con, "SELECT count(*) FROM flights WHERE SCHED_ARR_UTC <= SCHED_DEP_UTC") == 0
    # departure + duration lands on the destination clock for at least 99.99% of flights
    bad = one(con, "SELECT count(*) FROM flights WHERE TZ_CHECK_DIFF_MIN <> 0")
    assert bad / 5_819_079 < 0.0001
