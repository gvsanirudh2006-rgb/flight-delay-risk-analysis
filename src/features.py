"""Features for the delay-risk tool.

Model A (booking time) may use ONLY facts in the published schedule. The
columns it may read are listed in MODEL_A_INPUTS; anything known only once a
flight is under way is in FORBIDDEN, and tests/test_leakage.py fails if a
forbidden column reaches Model A.

Past delay rates ("target encodings") are computed from the training rows
only. Inside the training period they are out-of-fold: a training row never
sees its own week's outcomes. Small groups are smoothed toward the overall
training rate.

Model B (day of travel) adds what is known two hours before departure about
the aircraft's previous flight, compared in UTC.
"""
import datetime as dt

import duckdb
import numpy as np
import pandas as pd

from src import config

# Known only after the flight starts (or is the answer itself).
FORBIDDEN = {
    "DEPARTURE_TIME", "DEPARTURE_DELAY", "DEP_LATE", "DEP_UTC", "TAXI_OUT", "WHEELS_OFF",
    "ELAPSED_TIME", "AIR_TIME", "WHEELS_ON", "TAXI_IN", "ARRIVAL_TIME", "ARRIVAL_DELAY",
    "ARR_UTC", "IS_DELAYED", "DELAYED_MINUTES", "MEASURED", "DIVERTED", "CANCELLED",
    "CANCELLATION_REASON", "CANCELLATION_REASON_NAME", "TAIL_NUMBER",
    *config.CAUSE_COLUMNS,
    "FLAG_SPEED_HIGH", "FLAG_SPEED_LOW", "FLAG_VERY_EARLY_DEP", "FLAG_EXTREME_DELAY",
    "FLAG_TIME_SUM", "FLAG_DELAY_SUM", "FLAG_DEPARTED_THEN_CANCELLED",
}
# The only raw columns Model A reads (all from the schedule).
MODEL_A_INPUTS = ["AIRLINE", "FLIGHT_NUMBER", "ORIGIN_AIRPORT", "DESTINATION_AIRPORT", "FLIGHT_DATE",
                  "DAY_OF_WEEK", "MONTH", "SCHEDULED_DEPARTURE", "SCHEDULED_ARRIVAL", "SCHED_DEP_HOUR",
                  "SCHED_ARR_HOUR", "DISTANCE", "SCHEDULED_TIME"]

SMOOTHING = 50          # pseudo-flights pulling a small group's rate toward the average
N_FOLDS = 5             # out-of-fold folds inside training, assigned by ISO week

# Past-rate keys: name -> SQL expression
TE_KEYS = {
    "te_airline": "AIRLINE",
    "te_origin": "ORIGIN_AIRPORT",
    "te_dest": "DESTINATION_AIRPORT",
    "te_route": "ORIGIN_AIRPORT || '-' || DESTINATION_AIRPORT",
    "te_airline_hour": "AIRLINE || '-' || SCHED_DEP_HOUR",
    "te_origin_hour": "ORIGIN_AIRPORT || '-' || SCHED_DEP_HOUR",
    "te_dest_arr_hour": "DESTINATION_AIRPORT || '-' || SCHED_ARR_HOUR",
    "te_airline_origin": "AIRLINE || '-' || ORIGIN_AIRPORT",
    "te_flight_number": "AIRLINE || '-' || FLIGHT_NUMBER",
    "te_hour": "CAST(SCHED_DEP_HOUR AS VARCHAR)",
}
NUMERIC_A = ["dep_minute", "arr_minute", "dep_hour", "weekday", "distance", "scheduled_time",
             "sched_speed", "overnight", "days_to_holiday", "abs_days_to_holiday", "holiday_window",
             "is_winter", "origin_hour_volume", "dest_hour_volume", "origin_daily_volume",
             *TE_KEYS]
MODEL_B_EXTRA = ["prev_status_departed", "prev_status_not_yet", "prev_status_none",
                 "prev_dep_delay_known", "prev_late_so_far", "sched_turn_minutes", "position"]


# ---------------------------------------------------------------- calendar
def _nth_weekday(year, month, weekday, n):
    """n-th given weekday (0 = Monday) of a month; n = -1 for the last one."""
    if n > 0:
        first = dt.date(year, month, 1)
        return first + dt.timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = dt.date(year + (month == 12), month % 12 + 1, 1) - dt.timedelta(days=1)
    return last - dt.timedelta(days=(last.weekday() - weekday) % 7)


def major_holidays(year: int) -> list:
    """US holidays with heavy travel, by their fixed rules (works for any year)."""
    return [dt.date(year, 1, 1), _nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3),
            _nth_weekday(year, 5, 0, -1), dt.date(year, 7, 4), _nth_weekday(year, 9, 0, 1),
            _nth_weekday(year, 11, 3, 4), dt.date(year, 12, 25)]


def holiday_offsets(dates) -> np.ndarray:
    """Signed days to the nearest major holiday (negative = before it), capped at +/-14."""
    dates = pd.to_datetime(pd.Series(dates)).dt.date
    years = {d.year for d in dates}
    hols = sorted({h for y in years for yy in (y - 1, y, y + 1) for h in major_holidays(yy)})
    hol_ord = np.array([h.toordinal() for h in hols])
    d_ord = np.array([d.toordinal() for d in dates])
    diff = d_ord[:, None] - hol_ord[None, :]
    nearest = diff[np.arange(len(d_ord)), np.abs(diff).argmin(axis=1)]
    return np.clip(nearest, -14, 14)


def hhmm_to_minutes(hhmm) -> np.ndarray:
    """'0930' -> 570; '2400' -> 1440."""
    v = pd.to_numeric(pd.Series(hhmm), errors="coerce").to_numpy()
    return (v // 100) * 60 + v % 100


# ---------------------------------------------------------------- base table
def register_base(con: duckdb.DuckDBPyConnection, sample_rows: int | None = None) -> None:
    """Create `base`: measured flights with schedule columns, the target and a week fold.

    Only MODEL_A_INPUTS (plus ROW_ID and the target) are selected here.
    """
    cols = ", ".join(MODEL_A_INPUTS)
    sample = (f"USING SAMPLE {sample_rows} ROWS (reservoir, {config.RANDOM_SEED})" if sample_rows else "")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE base AS
        SELECT ROW_ID, {cols}, IS_DELAYED::INT AS y,
               week(FLIGHT_DATE) AS iso_week,
               week(FLIGHT_DATE) % {N_FOLDS} AS fold,
               hash(ROW_ID) % 100 AS rnd_bucket      -- fixed pseudo-random bucket for the random split
        FROM flights WHERE MEASURED {sample}""")
    # Typical schedule volume, from the training months' published schedule
    # (all scheduled flights, cancelled or not): flights per day leaving an
    # airport in that hour on that weekday.
    train = ", ".join(map(str, config.TRAIN_MONTHS))
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE vol_origin AS
        SELECT ORIGIN_AIRPORT, DAY_OF_WEEK, SCHED_DEP_HOUR,
               count(*) / count(DISTINCT FLIGHT_DATE)::DOUBLE AS origin_hour_volume
        FROM flights WHERE MONTH IN ({train}) GROUP BY ALL""")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE vol_dest AS
        SELECT DESTINATION_AIRPORT, DAY_OF_WEEK, SCHED_ARR_HOUR,
               count(*) / count(DISTINCT FLIGHT_DATE)::DOUBLE AS dest_hour_volume
        FROM flights WHERE MONTH IN ({train}) GROUP BY ALL""")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE vol_daily AS
        SELECT ORIGIN_AIRPORT, count(*) / count(DISTINCT FLIGHT_DATE)::DOUBLE AS origin_daily_volume
        FROM flights WHERE MONTH IN ({train}) GROUP BY ALL""")


def target_encodings(con, train_where: str) -> tuple[pd.DataFrame, dict]:
    """Smoothed past delay rates for every key, from training rows only.

    Training rows get out-of-fold values (their own week-fold excluded).
    Returns the encoded columns for every base row and the full-training
    lookup tables (used later by predict.py).
    """
    prior = con.execute(f"SELECT avg(y) FROM base WHERE {train_where}").fetchall()[0][0]
    # The smoothing prior is out-of-fold too: a training row's prior excludes its own week-fold.
    con.execute(f"""CREATE OR REPLACE TEMP TABLE prior_oof AS
        WITH f AS (SELECT fold, sum(y) AS s, count(*) AS n FROM base WHERE {train_where} GROUP BY fold),
             t AS (SELECT sum(s) AS s, sum(n) AS n FROM f)
        SELECT f.fold, (t.s - f.s) / (t.n - f.n)::DOUBLE AS prior FROM f, t""")
    m = SMOOTHING
    lookups = {}
    for i, (name, expr) in enumerate(TE_KEYS.items()):
        con.execute(f"""CREATE OR REPLACE TEMP TABLE te_f{i} AS
            SELECT {expr} AS k, fold, sum(y) AS s, count(*) AS n FROM base WHERE {train_where} GROUP BY ALL""")
        con.execute(f"""CREATE OR REPLACE TEMP TABLE te_t{i} AS
            SELECT k, sum(s) AS s, sum(n) AS n FROM te_f{i} GROUP BY k""")
        lookups[name] = con.execute(f"SELECT k, (s + {m} * CAST({prior!r} AS DOUBLE)) / (n + {m}) AS rate, n FROM te_t{i}").df()
    # Build one query: compute each key on base, join totals and own-fold sums.
    key_cols = ", ".join(f"{expr} AS b_{i}" for i, expr in enumerate(TE_KEYS.values()))
    parts = []
    for i, name in enumerate(TE_KEYS):
        parts.append(f"""CASE WHEN {train_where} THEN
                (coalesce(t{i}.s, 0) - coalesce(f{i}.s, 0) + {m} * po.prior) /
                (coalesce(t{i}.n, 0) - coalesce(f{i}.n, 0) + {m})
            ELSE (coalesce(t{i}.s, 0) + {m} * CAST({prior!r} AS DOUBLE)) / (coalesce(t{i}.n, 0) + {m}) END AS {name}""")
    join_sql = "\n".join(
        f"LEFT JOIN te_t{i} t{i} ON t{i}.k = bk.b_{i} "
        f"LEFT JOIN te_f{i} f{i} ON f{i}.k = bk.b_{i} AND f{i}.fold = bk.own_fold"
        for i in range(len(TE_KEYS)))
    df = con.execute(f"""
        WITH bk AS (SELECT ROW_ID, MONTH, fold AS own_fold, iso_week, rnd_bucket, {key_cols} FROM base)
        SELECT bk.ROW_ID, {', '.join(parts)}
        FROM bk LEFT JOIN prior_oof po ON po.fold = bk.own_fold
        {join_sql}""").df()
    return df, {"prior": prior, "smoothing": m, "tables": lookups}


def schedule_features(con) -> pd.DataFrame:
    """Plain schedule features for every base row (no outcomes used)."""
    df = con.execute("""
        SELECT b.ROW_ID, b.AIRLINE, b.ORIGIN_AIRPORT, b.MONTH, b.FLIGHT_DATE, b.iso_week, b.rnd_bucket, b.y,
               b.SCHEDULED_DEPARTURE, b.SCHEDULED_ARRIVAL, b.SCHED_DEP_HOUR AS dep_hour,
               b.DAY_OF_WEEK AS weekday, b.DISTANCE AS distance, b.SCHEDULED_TIME AS scheduled_time,
               coalesce(vo.origin_hour_volume, 0) AS origin_hour_volume,
               coalesce(vd.dest_hour_volume, 0) AS dest_hour_volume,
               coalesce(vy.origin_daily_volume, 0) AS origin_daily_volume
        FROM base b
        LEFT JOIN vol_origin vo ON vo.ORIGIN_AIRPORT = b.ORIGIN_AIRPORT AND vo.DAY_OF_WEEK = b.DAY_OF_WEEK
                                AND vo.SCHED_DEP_HOUR = b.SCHED_DEP_HOUR
        LEFT JOIN vol_dest vd ON vd.DESTINATION_AIRPORT = b.DESTINATION_AIRPORT AND vd.DAY_OF_WEEK = b.DAY_OF_WEEK
                              AND vd.SCHED_ARR_HOUR = b.SCHED_ARR_HOUR
        LEFT JOIN vol_daily vy ON vy.ORIGIN_AIRPORT = b.ORIGIN_AIRPORT
        ORDER BY b.ROW_ID   -- fixed row order, so every run gives the same numbers""").df()
    return add_calendar_features(df)


def add_calendar_features(df: pd.DataFrame) -> pd.DataFrame:
    """Derived schedule features, shared by training and predict.py."""
    df["dep_minute"] = hhmm_to_minutes(df["SCHEDULED_DEPARTURE"])
    df["arr_minute"] = hhmm_to_minutes(df["SCHEDULED_ARRIVAL"])
    df["overnight"] = (df["arr_minute"] < df["dep_minute"]).astype(int)
    st = df["scheduled_time"].astype(float)
    df["sched_speed"] = np.where(st > 0, df["distance"] / (st / 60), np.nan)
    off = holiday_offsets(df["FLIGHT_DATE"])
    df["days_to_holiday"] = off
    df["abs_days_to_holiday"] = np.abs(off)
    df["holiday_window"] = (np.abs(off) <= 3).astype(int)
    month = pd.to_datetime(df["FLIGHT_DATE"]).dt.month
    # Season from the calendar, so December (test) can borrow what Jan-Feb
    # (training) teach about winter. A raw month number cannot be learned for
    # months absent from training.
    df["is_winter"] = month.isin([12, 1, 2]).astype(int)
    return df


# ---------------------------------------------------------------- Model B
def model_b_features(con) -> pd.DataFrame:
    """What is known about the aircraft's previous flight 2 hours before departure.

    Compared in UTC. If the previous flight had not left by the cutoff, its
    status is "not yet departed" and its later delay is never revealed; we
    only know it is already late by (cutoff - its scheduled departure), if
    that is positive.
    """
    cutoff = config.MODEL_B_CUTOFF_MIN
    chains = (config.DATA_INTERIM / "chains.parquet").as_posix()
    return con.execute(f"""
        WITH c AS (SELECT * , SCHED_DEP_UTC - INTERVAL {cutoff} MINUTE AS cutoff_utc FROM '{chains}')
        SELECT ROW_ID,
               (prev_row_id IS NULL)::INT AS prev_status_none,
               (prev_row_id IS NOT NULL AND prev_dep_utc <= cutoff_utc)::INT AS prev_status_departed,
               (prev_row_id IS NOT NULL AND (prev_dep_utc IS NULL OR prev_dep_utc > cutoff_utc))::INT AS prev_status_not_yet,
               CASE WHEN prev_row_id IS NOT NULL AND prev_dep_utc <= cutoff_utc THEN prev_dep_delay END AS prev_dep_delay_known,
               CASE WHEN prev_row_id IS NOT NULL AND (prev_dep_utc IS NULL OR prev_dep_utc > cutoff_utc)
                    THEN greatest(date_diff('minute', prev_sched_dep_utc, cutoff_utc), 0) END AS prev_late_so_far,
               sched_turn_minutes, position
        FROM c""").df()


def model_b_cutoff_logic(prev_sched_dep_utc, prev_dep_utc, sched_dep_utc, prev_dep_delay,
                         cutoff_min: int = config.MODEL_B_CUTOFF_MIN) -> dict:
    """Pure-Python version of the Model B rule, used by tests and predict.py."""
    if prev_sched_dep_utc is None:
        return {"status": "none", "prev_dep_delay_known": None, "prev_late_so_far": None}
    cutoff = sched_dep_utc - dt.timedelta(minutes=cutoff_min)
    if prev_dep_utc is not None and prev_dep_utc <= cutoff:
        return {"status": "departed", "prev_dep_delay_known": prev_dep_delay, "prev_late_so_far": None}
    late = max(int((cutoff - prev_sched_dep_utc).total_seconds() // 60), 0)
    return {"status": "not yet departed", "prev_dep_delay_known": None, "prev_late_so_far": late}
