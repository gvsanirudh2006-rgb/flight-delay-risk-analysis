"""Analyse delays and cancellations; save every table and number.

Each function answers one question, writes its table to outputs/tables/ and
returns the key numbers, which run() stores in metrics.json (section
"analysis"). Charts, README and report read only these saved outputs.

All rates are ratios of sums. With millions of rows almost any difference is
"statistically significant", so results are reported as effect sizes
(percentage-point gaps, ratios, odds ratios), not p-values.
"""
import time

import numpy as np
import pandas as pd

from src import clean, config, load, metrics

T = config.TABLES
CAUSES = list(config.CAUSE_COLUMNS)
CAUSE_LABEL = {"AIR_SYSTEM_DELAY": "Air system", "SECURITY_DELAY": "Security",
               "AIRLINE_DELAY": "Airline", "LATE_AIRCRAFT_DELAY": "Late aircraft",
               "WEATHER_DELAY": "Weather"}
DIST_BANDS = [(0, 250), (250, 500), (500, 750), (750, 1000), (1000, 1500), (1500, 2000), (2000, 99999)]
BTS_CAUSES_URL = ("https://www.bts.gov/topics/airlines-and-airports/"
                  "understanding-reporting-causes-flight-delays-and-cancellations")


def _dist_band_sql(col="DISTANCE"):
    parts = " ".join(f"WHEN {col} < {hi} THEN '{lo:04d}-{hi if hi < 99999 else 'plus'}'"
                     for lo, hi in DIST_BANDS)
    return f"CASE {parts} END"


def _save(df: pd.DataFrame, name: str) -> pd.DataFrame:
    df.to_csv(T / f"{name}.csv", index=False)
    return df


def _q(con, sql) -> pd.DataFrame:
    return con.execute(sql).df()


def _rates(df: pd.DataFrame) -> pd.DataFrame:
    """Add the four KPI rates to a table of counts (ratio of sums)."""
    df = df.copy()
    if {"delayed", "measured"} <= set(df.columns):
        df["delay_rate"] = 100 * df["delayed"] / df["measured"]
    if {"cancelled", "scheduled"} <= set(df.columns):
        df["cancel_rate"] = 100 * df["cancelled"] / df["scheduled"]
    if {"delayed_minutes", "delayed"} <= set(df.columns):
        df["avg_delay_of_delayed"] = df["delayed_minutes"] / df["delayed"]
    return df


COUNTS = """count(*) AS scheduled,
            count(*) FILTER (WHERE CANCELLED) AS cancelled,
            count(*) FILTER (WHERE DIVERTED) AS diverted,
            count(*) FILTER (WHERE MEASURED) AS measured,
            count(*) FILTER (WHERE IS_DELAYED) AS delayed,
            coalesce(sum(DELAYED_MINUTES), 0) AS delayed_minutes"""


def shrink(delayed, measured, overall_rate):
    """Empirical-Bayes shrinkage of group rates toward the overall rate.

    Small groups are pulled toward the average so a route with 3 late flights
    out of 5 cannot top a league table. The prior strength k is estimated from
    the spread between groups (method of moments on a beta-binomial).
    Returns (shrunk rates in %, k).
    """
    delayed = np.asarray(delayed, float)
    measured = np.asarray(measured, float)
    p = overall_rate / 100
    rates = delayed / measured
    observed_var = np.average((rates - p) ** 2, weights=measured)
    sampling_var = np.average(p * (1 - p) / measured, weights=measured)
    between_var = max(observed_var - sampling_var, 1e-6)
    k = p * (1 - p) / between_var - 1
    return 100 * (delayed + k * p) / (measured + k), k


# ---------------------------------------------------------------- KPIs
def kpis(con) -> dict:
    row = _q(con, f"""SELECT {COUNTS},
        {', '.join(f'coalesce(sum({c}), 0) AS {c.lower()}' for c in CAUSES)}
        FROM flights""").iloc[0]
    total_cause = sum(row[c.lower()] for c in CAUSES)
    shares = {CAUSE_LABEL[c]: 100 * row[c.lower()] / total_cause for c in CAUSES}
    out = {
        "scheduled": int(row.scheduled), "cancelled": int(row.cancelled),
        "diverted": int(row.diverted), "measured": int(row.measured), "delayed": int(row.delayed),
        "delay_rate": 100 * row.delayed / row.measured,
        "delay_rate_incl_diverted": 100 * row.delayed / (row.measured + row.diverted),
        "cancel_rate": 100 * row.cancelled / row.scheduled,
        "diversion_rate": 100 * row.diverted / (row.scheduled - row.cancelled),
        "avg_delay_of_delayed": row.delayed_minutes / row.delayed,
        "cause_minutes_total": float(total_cause),
        "cause_share": shares,
        "largest_cause": max(shares, key=shares.get),
    }
    _save(pd.DataFrame([{"cause": k, "share_pct": v} for k, v in shares.items()]), "cause_share_overall")
    return out


# ---------------------------------------------------------------- airlines
def airlines(con, overall) -> dict:
    df = _q(con, f"""SELECT f.AIRLINE AS airline, a.AIRLINE AS airline_name,
            count(DISTINCT MONTH) AS months_active, {COUNTS},
            {', '.join(f'coalesce(sum({c}), 0) AS {c.lower()}' for c in CAUSES)}
        FROM flights f JOIN airlines a ON f.AIRLINE = a.IATA_CODE GROUP BY ALL""")
    df = _rates(df)
    df["diversion_rate"] = 100 * df["diverted"] / (df["scheduled"] - df["cancelled"])
    cause_total = df[[c.lower() for c in CAUSES]].sum(axis=1)
    for c in CAUSES:
        df[f"share_{CAUSE_LABEL[c].lower().replace(' ', '_')}"] = 100 * df[c.lower()] / cause_total
    df["label"] = np.where(df["months_active"] < 12, df["airline_name"] + " (Jan-Jun only)", df["airline_name"])
    df = df.sort_values("delay_rate", ascending=False)
    _save(df, "airline_kpis")

    am = _q(con, f"""SELECT f.AIRLINE AS airline, a.AIRLINE AS airline_name, MONTH AS month, {COUNTS}
        FROM flights f JOIN airlines a ON f.AIRLINE = a.IATA_CODE GROUP BY ALL ORDER BY 1, 3""")
    am = _rates(am)
    _save(am, "airline_month_delay_rate")
    worst = am.loc[am.delay_rate.idxmax()]
    best = am.loc[am.delay_rate.idxmin()]
    return {
        "worst_airline": df.iloc[0].airline_name, "worst_airline_rate": df.iloc[0].delay_rate,
        "best_airline": df.iloc[-1].airline_name, "best_airline_rate": df.iloc[-1].delay_rate,
        "airline_rate_gap_pp": df.iloc[0].delay_rate - df.iloc[-1].delay_rate,
        "worst_airline_month": f"{worst.airline_name}, {config.MONTHS[int(worst.month)]}",
        "worst_airline_month_rate": worst.delay_rate,
        "best_airline_month": f"{best.airline_name}, {config.MONTHS[int(best.month)]}",
        "best_airline_month_rate": best.delay_rate,
        "highest_cancel_airline": df.loc[df.cancel_rate.idxmax(), "airline_name"],
        "highest_cancel_airline_rate": df.cancel_rate.max(),
    }


# ---------------------------------------------------------------- airports and routes
def airports(con, overall) -> dict:
    df = _q(con, f"""SELECT ORIGIN_AIRPORT AS airport, a.AIRPORT AS airport_name, a.CITY AS city,
            a.STATE AS state, a.LATITUDE AS lat, a.LONGITUDE AS lon, {COUNTS},
            count(*) FILTER (WHERE MONTH = 10) AS october_flights
        FROM flights f JOIN airports_clean a ON f.ORIGIN_AIRPORT = a.IATA_CODE GROUP BY ALL""")
    df = _rates(df)
    df["delay_rate_shrunk"], k = shrink(df.delayed, df.measured, overall["delay_rate"])
    df = df.sort_values("airport")   # ties broken by code, so every run gives the same ranks
    df["size_rank"] = df["scheduled"].rank(ascending=False, method="first").astype(int)
    df["size_group"] = pd.cut(df["size_rank"], [0, 10, 30, 100, 10_000],
                              labels=["Top 10", "11-30", "31-100", "Smaller (101+)"]).astype(str)
    df = df.sort_values("size_rank")
    _save(df, "airport_kpis")

    # Before and after the October fix: airport results with a plain join
    # (October silently drops out) versus with recovered codes.
    before = _q(con, f"""SELECT ORIGIN_CODE_RAW IS NULL AS joins_plainly, ORIGIN_AIRPORT AS airport, {COUNTS}
        FROM flights WHERE ORIGIN_CODE_RAW IS NULL GROUP BY ALL""").drop(columns="joins_plainly")
    before = _rates(before).set_index("airport")
    top = df.head(10).set_index("airport")
    fix = pd.DataFrame({
        "airport": top.index,
        "flights_before_fix": before.loc[top.index, "scheduled"].values,
        "flights_after_fix": top["scheduled"].values,
        "october_flights_added": top["october_flights"].values,
        "delay_rate_before_fix": before.loc[top.index, "delay_rate"].values,
        "delay_rate_after_fix": top["delay_rate"].values,
        "cancel_rate_before_fix": before.loc[top.index, "cancel_rate"].values,
        "cancel_rate_after_fix": top["cancel_rate"].values,
    })
    _save(fix, "airport_october_fix_before_after")

    big = df[df.size_rank <= 30]
    small = df[df.size_rank > 30]
    groups = _rates(df.groupby("size_group", as_index=False)[["scheduled", "cancelled", "measured", "delayed", "delayed_minutes"]].sum())
    _save(groups, "airport_size_groups")
    eligible = df[df.measured >= config.MIN_ROUTE_FLIGHTS]
    worst = eligible.sort_values("delay_rate_shrunk", ascending=False).iloc[0]
    return {
        "airport_shrink_k": k,
        "top30_delay_rate": 100 * big.delayed.sum() / big.measured.sum(),
        "rest_delay_rate": 100 * small.delayed.sum() / small.measured.sum(),
        "top30_cancel_rate": 100 * big.cancelled.sum() / big.scheduled.sum(),
        "rest_cancel_rate": 100 * small.cancelled.sum() / small.scheduled.sum(),
        "top30_share_of_flights": 100 * big.scheduled.sum() / df.scheduled.sum(),
        "worst_airport": f"{worst.airport} ({worst.city})", "worst_airport_rate": worst.delay_rate,
        "worst_airport_flights": int(worst.measured),
        "october_flights_in_airport_results_before": 0,
        "october_flights_in_airport_results_after": int(df.october_flights.sum()),
        "top_airport_flights_before_fix": int(fix.iloc[0].flights_before_fix),
        "top_airport_flights_after_fix": int(fix.iloc[0].flights_after_fix),
        "top_airport": fix.iloc[0].airport,
    }


def routes(con, overall) -> dict:
    df = _q(con, f"""SELECT ORIGIN_AIRPORT AS origin, DESTINATION_AIRPORT AS destination,
            ORIGIN_AIRPORT || '-' || DESTINATION_AIRPORT AS route,
            any_value(DISTANCE) AS distance, {COUNTS},
            count(*) FILTER (WHERE MONTH = 10) AS october_flights
        FROM flights GROUP BY ALL""")
    df = _rates(df)
    n_all = len(df)
    df = df[df.scheduled >= config.MIN_ROUTE_FLIGHTS].copy()
    df["delay_rate_shrunk"], k = shrink(df.delayed, df.measured, overall["delay_rate"])
    df = df.sort_values(["delay_rate_shrunk", "route"], ascending=[False, True])   # ties broken by name
    df["risk_rank"] = np.arange(1, len(df) + 1)
    _save(df, "route_kpis")
    top = df.head(20)
    return {
        "routes_total": n_all, "routes_365plus": len(df), "route_shrink_k": k,
        "route_min_flights": config.MIN_ROUTE_FLIGHTS,
        "share_flights_on_365plus_routes": 100 * df.scheduled.sum() / overall["scheduled"],
        "worst_route": top.iloc[0].route, "worst_route_rate": top.iloc[0].delay_rate,
        "worst_route_rate_shrunk": top.iloc[0].delay_rate_shrunk,
        "worst_route_flights": int(top.iloc[0].measured),
        "top20_routes_october_flights": int(top.october_flights.sum()),
        "best_route": df.iloc[-1].route, "best_route_rate": df.iloc[-1].delay_rate,
    }


# ---------------------------------------------------------------- time patterns
def time_patterns(con, overall) -> dict:
    month = _save(_rates(_q(con, f"SELECT MONTH AS month, {COUNTS} FROM flights GROUP BY 1 ORDER BY 1")), "by_month")
    wd = _save(_rates(_q(con, f"SELECT DAY_OF_WEEK AS weekday, any_value(WEEKDAY_NAME) AS weekday_name, {COUNTS} FROM flights GROUP BY 1 ORDER BY 1")), "by_weekday")
    hour = _save(_rates(_q(con, f"SELECT SCHED_DEP_HOUR AS hour, {COUNTS} FROM flights GROUP BY 1 ORDER BY 1")), "by_hour")
    _save(_rates(_q(con, f"""SELECT DAY_OF_WEEK AS weekday, any_value(WEEKDAY_NAME) AS weekday_name,
        SCHED_DEP_HOUR AS hour, {COUNTS} FROM flights GROUP BY 1, 3 ORDER BY 1, 3""")), "weekday_by_hour")
    blocks = _save(_rates(_q(con, f"SELECT TIME_BLOCK AS time_block, min(SCHED_DEP_HOUR) AS first_hour, {COUNTS} FROM flights GROUP BY 1 ORDER BY 2")), "by_time_block")

    eve = _q(con, f"SELECT {COUNTS} FROM flights WHERE SCHED_DEP_HOUR >= 17").iloc[0]
    morn = _q(con, f"SELECT {COUNTS} FROM flights WHERE SCHED_DEP_HOUR < 8").iloc[0]
    m_sorted = month.sort_values("delay_rate", ascending=False)
    busy_hours = hour[hour.measured >= 10_000]
    return {
        "evening_delay_rate": 100 * eve.delayed / eve.measured,
        "early_morning_delay_rate": 100 * morn.delayed / morn.measured,
        "evening_vs_morning_ratio": (eve.delayed / eve.measured) / (morn.delayed / morn.measured),
        "top3_months": [int(x) for x in m_sorted.month.head(3)],
        "bottom2_months": [int(x) for x in m_sorted.month.tail(2)],
        "worst_month": config.MONTHS[int(m_sorted.iloc[0].month)], "worst_month_rate": m_sorted.iloc[0].delay_rate,
        "best_month": config.MONTHS[int(m_sorted.iloc[-1].month)], "best_month_rate": m_sorted.iloc[-1].delay_rate,
        "weekday_max_abs_gap_pp": float((wd.delay_rate - overall["delay_rate"]).abs().max()),
        "worst_weekday": wd.loc[wd.delay_rate.idxmax(), "weekday_name"], "worst_weekday_rate": wd.delay_rate.max(),
        "best_weekday": wd.loc[wd.delay_rate.idxmin(), "weekday_name"], "best_weekday_rate": wd.delay_rate.min(),
        "worst_hour": int(busy_hours.loc[busy_hours.delay_rate.idxmax(), "hour"]),
        "worst_hour_rate": busy_hours.delay_rate.max(),
        "best_hour": int(busy_hours.loc[busy_hours.delay_rate.idxmin(), "hour"]),
        "best_hour_rate": busy_hours.delay_rate.min(),
        "hour_range_pp": busy_hours.delay_rate.max() - busy_hours.delay_rate.min(),
        "worst_time_block": blocks.loc[blocks.delay_rate.idxmax(), "time_block"],
        "worst_time_block_rate": blocks.delay_rate.max(),
    }


# ---------------------------------------------------------------- standardisation
def indirect_standardise(con, group_col: str, strata: list, label: str) -> pd.DataFrame:
    """Observed vs expected delays for each group, given the strata it flies in.

    Expected = sum over the group's flights of the all-airline delay rate in
    the same stratum (e.g. same origin airport, hour and month). Adjusted rate
    = observed / expected x overall rate: the rate the group would have if its
    flights met the average performance for when and where it flies.
    """
    s = ", ".join(strata)
    df = _q(con, f"""
        WITH cell AS (SELECT {s}, avg(IS_DELAYED::INT) AS cell_rate FROM flights WHERE MEASURED GROUP BY ALL)
        SELECT {group_col} AS grp, count(*) AS measured, sum(IS_DELAYED::INT) AS delayed,
               sum(cell.cell_rate) AS expected
        FROM flights JOIN cell USING ({s}) WHERE MEASURED GROUP BY 1""")
    overall = df.delayed.sum() / df.measured.sum()
    df["raw_rate"] = 100 * df.delayed / df.measured
    df["expected_rate"] = 100 * df.expected / df.measured
    df["obs_exp_ratio"] = df.delayed / df.expected
    df["adjusted_rate"] = 100 * df.obs_exp_ratio * overall
    df["adjusted_by"] = label
    return df


def airline_adjusted(con, overall) -> dict:
    df = indirect_standardise(con, "AIRLINE", ["ORIGIN_AIRPORT", "SCHED_DEP_HOUR", "MONTH"],
                              "origin airport x departure hour x month")
    names = _q(con, "SELECT IATA_CODE AS grp, AIRLINE AS airline_name FROM airlines")
    df = df.merge(names, on="grp").rename(columns={"grp": "airline"})
    df["raw_rank"] = df.raw_rate.rank(ascending=False, method="min").astype(int)
    df["adjusted_rank"] = df.adjusted_rate.rank(ascending=False, method="min").astype(int)
    df["rank_change"] = df.raw_rank - df.adjusted_rank        # + = looks worse after adjusting
    df["schedule_effect_pp"] = df.expected_rate - 100 * overall["delay_rate"] / 100
    df = df.sort_values("raw_rank")
    _save(df, "airline_adjusted_ranks")
    raw_gap = df.raw_rate.max() - df.raw_rate.min()
    adj_gap = df.adjusted_rate.max() - df.adjusted_rate.min()
    mover_up = df.loc[df.rank_change.idxmax()]
    mover_down = df.loc[df.rank_change.idxmin()]
    return {
        "raw_gap_pp": raw_gap, "adjusted_gap_pp": adj_gap, "gap_ratio": adj_gap / raw_gap,
        "biggest_mover_worse": mover_up.airline_name, "biggest_mover_worse_steps": int(mover_up.rank_change),
        "biggest_mover_worse_raw": mover_up.raw_rate, "biggest_mover_worse_adj": mover_up.adjusted_rate,
        "biggest_mover_worse_expected": mover_up.expected_rate,
        "biggest_mover_better": mover_down.airline_name, "biggest_mover_better_steps": int(-mover_down.rank_change),
        "biggest_mover_better_raw": mover_down.raw_rate, "biggest_mover_better_adj": mover_down.adjusted_rate,
        "biggest_mover_better_expected": mover_down.expected_rate,
        "adjusted_worst": df.loc[df.adjusted_rate.idxmax(), "airline_name"],
        "adjusted_worst_rate": df.adjusted_rate.max(),
        "adjusted_best": df.loc[df.adjusted_rate.idxmin(), "airline_name"],
        "adjusted_best_rate": df.adjusted_rate.min(),
    }


def airport_size_adjusted(con) -> dict:
    """Are big airports worse once airline, hour and month are held constant?"""
    con.execute("""CREATE OR REPLACE TEMP TABLE size_lookup AS
        SELECT ORIGIN_AIRPORT, CASE WHEN row_number() OVER (ORDER BY count(*) DESC, ORIGIN_AIRPORT) <= 30
               THEN 'Top 30' ELSE 'Other' END AS size_group FROM flights GROUP BY 1""")
    df = indirect_standardise(con, "(SELECT size_group FROM size_lookup s WHERE s.ORIGIN_AIRPORT = flights.ORIGIN_AIRPORT)",
                              ["AIRLINE", "SCHED_DEP_HOUR", "MONTH"], "airline x departure hour x month")
    df = df.sort_values("grp", ascending=False)
    _save(df.rename(columns={"grp": "size_group"}), "airport_size_adjusted")
    d = df.set_index("grp")
    return {"top30_adjusted_rate": d.loc["Top 30", "adjusted_rate"], "other_adjusted_rate": d.loc["Other", "adjusted_rate"]}


def distance_effect(con, overall) -> dict:
    band = _dist_band_sql()
    raw = _rates(_q(con, f"SELECT {band} AS distance_band, {COUNTS} FROM flights GROUP BY 1 ORDER BY 1"))
    adj = indirect_standardise(con, band, ["AIRLINE", "SCHED_DEP_HOUR"], "airline x departure hour")
    adj = adj.rename(columns={"grp": "distance_band"})[["distance_band", "expected_rate", "obs_exp_ratio", "adjusted_rate"]]
    rec = _q(con, f"""SELECT {band} AS distance_band,
            avg(DEPARTURE_DELAY - ARRIVAL_DELAY) AS mean_minutes_recovered,
            median(DEPARTURE_DELAY - ARRIVAL_DELAY) AS median_minutes_recovered,
            100 * avg((ARRIVAL_DELAY < 15)::INT) AS pct_late_departures_arriving_on_time,
            count(*) AS late_departures
        FROM flights WHERE MEASURED AND DEP_LATE GROUP BY 1""")
    df = raw.merge(adj, on="distance_band").merge(rec, on="distance_band").sort_values("distance_band")
    _save(df, "distance_effect")

    long_short = _q(con, f"""SELECT DISTANCE >= 1000 AS long, sum(IS_DELAYED::INT) AS delayed, count(*) AS measured
        FROM flights WHERE MEASURED GROUP BY 1""").set_index("long")
    adj2 = indirect_standardise(con, "DISTANCE >= 1000", ["AIRLINE", "SCHED_DEP_HOUR"], "airline x hour").set_index("grp")
    return {
        "short_raw_rate": 100 * long_short.loc[False, "delayed"] / long_short.loc[False, "measured"],
        "long_raw_rate": 100 * long_short.loc[True, "delayed"] / long_short.loc[True, "measured"],
        "short_adjusted_rate": adj2.loc[False, "adjusted_rate"],
        "long_adjusted_rate": adj2.loc[True, "adjusted_rate"],
        "recovered_minutes_shortest_band": df.iloc[0].mean_minutes_recovered,
        "recovered_minutes_longest_band": df.iloc[-1].mean_minutes_recovered,
        "shortest_band": df.iloc[0].distance_band, "longest_band": df.iloc[-1].distance_band,
        "band_adjusted_min": df.adjusted_rate.min(), "band_adjusted_max": df.adjusted_rate.max(),
    }


# ---------------------------------------------------------------- causes and cancellations
def causes_and_cancellations(con, overall) -> dict:
    reasons = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in config.CANCELLATION_REASONS.items())
    cm = _q(con, f"""SELECT MONTH AS month, CANCELLATION_REASON_NAME AS reason, count(*) AS cancelled
        FROM flights WHERE CANCELLED GROUP BY ALL ORDER BY 1, 2""")
    totals = _q(con, "SELECT MONTH AS month, count(*) AS scheduled FROM flights GROUP BY 1")
    cm = cm.merge(totals, on="month")
    cm["cancel_rate"] = 100 * cm.cancelled / cm.scheduled
    _save(cm, "cancellation_reasons_by_month")
    by_reason = cm.groupby("reason").cancelled.sum().sort_values(ascending=False)
    weather = cm[cm.reason == "Weather"].sort_values("cancelled", ascending=False)

    # worst days for cancellations: what drove them, and where
    days = _q(con, f"""SELECT FLIGHT_DATE AS date, any_value(WEEKDAY_NAME) AS weekday, {COUNTS},
            mode(CANCELLATION_REASON_NAME ORDER BY CANCELLATION_REASON_NAME) AS main_reason,
            100.0 * count(*) FILTER (WHERE CANCELLATION_REASON = 'B') / nullif(count(*) FILTER (WHERE CANCELLED), 0) AS weather_share_pct
        FROM flights GROUP BY 1""")
    days = _rates(days).sort_values("cancelled", ascending=False)
    top_days = days.head(10).copy()
    where = _q(con, f"""SELECT FLIGHT_DATE AS date, ORIGIN_AIRPORT AS airport, count(*) AS cancelled
        FROM flights WHERE CANCELLED AND FLIGHT_DATE IN ({', '.join(f"DATE '{d.date()}'" for d in top_days.date)})
        GROUP BY ALL""")
    where = where.sort_values(["cancelled", "airport"], ascending=[False, True]).groupby("date").head(3)
    top_days["top_airports"] = top_days.date.map(
        where.groupby("date").apply(lambda g: ", ".join(f"{a} {c}" for a, c in zip(g.airport, g.cancelled))))
    _save(top_days, "worst_cancellation_days")
    _save(days.sort_values("date"), "daily_kpis")

    # do cancellations and delays share drivers? compare across airports and days
    ap = pd.read_csv(T / "airport_kpis.csv")
    ap = ap[ap.scheduled >= 3650]
    corr_airports = float(np.corrcoef(ap.delay_rate, ap.cancel_rate)[0, 1])
    corr_days = float(np.corrcoef(days.delay_rate, days.cancel_rate)[0, 1])
    top10_share = 100 * top_days.cancelled.sum() / overall["cancelled"]
    return {
        "cancel_reason_counts": by_reason.to_dict(),
        "cancel_reason_shares": (100 * by_reason / by_reason.sum()).to_dict(),
        "top_cancel_reason": by_reason.index[0],
        "weather_cancel_top2_months": [int(x) for x in weather.month.head(2)],
        "worst_cancel_day": str(top_days.iloc[0].date.date()),
        "worst_cancel_day_count": int(top_days.iloc[0].cancelled),
        "worst_cancel_day_rate": top_days.iloc[0].cancel_rate,
        "worst_cancel_day_reason": top_days.iloc[0].main_reason,
        "worst_cancel_day_airports": top_days.iloc[0].top_airports,
        "top10_days_share_of_cancellations": top10_share,
        "corr_delay_cancel_airports": corr_airports,
        "corr_delay_cancel_days": corr_days,
        "bts_causes_url": BTS_CAUSES_URL,
    }


# ---------------------------------------------------------------- knock-on delays
def build_chains(con) -> None:
    """Order each aircraft's flights in a day (UTC) and attach its previous flight.

    Only flights that operated are chained (cancelled flights did not fly; they
    are also the only ones with no tail number). The chain is cached as Parquet
    because the model's day-of-travel features reuse it.
    """
    out = config.DATA_INTERIM / "chains.parquet"
    con.execute(f"""
        COPY (
        SELECT ROW_ID, TAIL_NUMBER, FLIGHT_DATE, AIRLINE, ORIGIN_AIRPORT, DESTINATION_AIRPORT, MONTH,
               DAY_OF_WEEK, SCHED_DEP_HOUR, TIME_BLOCK, DISTANCE, SCHED_DEP_UTC, DEP_UTC,
               DEPARTURE_DELAY, DEP_LATE, ARRIVAL_DELAY, IS_DELAYED, MEASURED,
               row_number() OVER w AS position,
               lag(ROW_ID) OVER w AS prev_row_id,
               lag(DEP_LATE) OVER w AS prev_dep_late,
               lag(DEPARTURE_DELAY) OVER w AS prev_dep_delay,
               lag(ARRIVAL_DELAY) OVER w AS prev_arr_delay,
               lag(ARRIVAL_DELAY >= 15) OVER w AS prev_arr_late,
               lag(DESTINATION_AIRPORT) OVER w AS prev_destination,
               lag(SCHED_DEP_UTC) OVER w AS prev_sched_dep_utc,
               lag(DEP_UTC) OVER w AS prev_dep_utc,
               lag(SCHED_ARR_UTC) OVER w AS prev_sched_arr_utc,
               date_diff('minute', lag(SCHED_ARR_UTC) OVER w, SCHED_DEP_UTC) AS sched_turn_minutes,
               first_value(DEP_LATE) OVER w AS first_leg_dep_late
        FROM flights
        WHERE NOT CANCELLED AND TAIL_NUMBER IS NOT NULL
        WINDOW w AS (PARTITION BY TAIL_NUMBER, FLIGHT_DATE ORDER BY SCHED_DEP_UTC, ROW_ID)
        ) TO '{out.as_posix()}' (FORMAT parquet, COMPRESSION zstd)""")
    con.execute(f"CREATE OR REPLACE VIEW chains AS SELECT * FROM '{out.as_posix()}'")


def knock_on(con) -> dict:
    build_chains(con)
    status = """CASE WHEN prev_row_id IS NULL THEN 'No earlier flight'
                     WHEN prev_dep_late THEN 'Previous left late' ELSE 'Previous left on time' END"""
    pos = "least(position, 6)"
    tab = _q(con, f"""SELECT {pos} AS position, {status} AS prev_status,
            count(*) AS flights, count(*) FILTER (WHERE DEP_LATE) AS dep_late
        FROM chains WHERE DEPARTURE_DELAY IS NOT NULL GROUP BY ALL ORDER BY 1, 2""")
    tab["dep_late_rate"] = 100 * tab.dep_late / tab.flights
    _save(tab, "knock_on_by_position")

    overall = _q(con, f"""SELECT {status} AS prev_status, count(*) AS flights, count(*) FILTER (WHERE DEP_LATE) AS dep_late
        FROM chains WHERE DEPARTURE_DELAY IS NOT NULL GROUP BY 1""").set_index("prev_status")
    overall["rate"] = 100 * overall.dep_late / overall.flights
    p_late = overall.loc["Previous left late", "rate"]
    p_on = overall.loc["Previous left on time", "rate"]

    # how quickly a delay fades: later legs after a late vs on-time first leg
    fade = _q(con, f"""SELECT {pos} AS position, first_leg_dep_late,
            count(*) AS flights, 100 * avg(DEP_LATE::INT) AS dep_late_rate,
            avg(DEPARTURE_DELAY) AS mean_dep_delay
        FROM chains WHERE DEPARTURE_DELAY IS NOT NULL AND first_leg_dep_late IS NOT NULL
        GROUP BY ALL ORDER BY 1, 2""")
    _save(fade, "knock_on_fade")

    # scheduled turn time: does a bigger buffer absorb a late arrival?
    turn = _q(con, """SELECT CASE WHEN sched_turn_minutes < 45 THEN '1 under 45 min'
                                  WHEN sched_turn_minutes < 60 THEN '2 45-59 min'
                                  WHEN sched_turn_minutes < 90 THEN '3 60-89 min'
                                  WHEN sched_turn_minutes < 120 THEN '4 90-119 min'
                                  ELSE '5 120+ min' END AS turn_band,
            prev_arr_late, count(*) AS flights, 100 * avg(DEP_LATE::INT) AS dep_late_rate
        FROM chains WHERE prev_row_id IS NOT NULL AND DEPARTURE_DELAY IS NOT NULL AND prev_arr_late IS NOT NULL
        GROUP BY ALL ORDER BY 1, 2""")
    _save(turn, "knock_on_turn_time")

    # Is it only bad days? Compare flights leaving the same airport on the same date in the same scheduled
    # hour, so weather and congestion there are shared. Weighted by the flights whose previous flight left late.
    same = _q(con, """WITH cells AS (
            SELECT f.ORIGIN_AIRPORT, f.FLIGHT_DATE, f.SCHED_DEP_HOUR,
                count(*) FILTER (WHERE c.prev_dep_late) AS n_late, count(*) FILTER (WHERE NOT c.prev_dep_late) AS n_on,
                count(*) FILTER (WHERE c.prev_dep_late AND c.DEP_LATE) AS late_after_late,
                count(*) FILTER (WHERE NOT c.prev_dep_late AND c.DEP_LATE) AS late_after_on
            FROM chains c JOIN flights f USING (ROW_ID)
            WHERE c.prev_row_id IS NOT NULL AND c.prev_dep_late IS NOT NULL AND c.DEPARTURE_DELAY IS NOT NULL
            GROUP BY ALL)
        SELECT sum(n_late)::BIGINT AS flights_compared,
            100.0 * sum(late_after_late) / sum(n_late) AS rate_after_late,
            100.0 * sum(n_late * late_after_on / n_on) / sum(n_late) AS rate_after_on_time
        FROM cells WHERE n_late > 0 AND n_on > 0""")
    _save(same, "knock_on_same_airport_day_hour")
    same = same.iloc[0]

    integrity = _q(con, """SELECT count(*) FILTER (WHERE prev_destination = ORIGIN_AIRPORT) AS linked,
        count(*) AS with_prev FROM chains WHERE prev_row_id IS NOT NULL""").iloc[0]
    f6 = fade[fade.position == 6].set_index("first_leg_dep_late")
    f2 = fade[fade.position == 2].set_index("first_leg_dep_late")
    tight_late = turn[(turn.turn_band == "1 under 45 min") & (turn.prev_arr_late == True)].dep_late_rate.iloc[0]
    loose_late = turn[(turn.turn_band == "5 120+ min") & (turn.prev_arr_late == True)].dep_late_rate.iloc[0]
    return {
        "p_dep_late_given_prev_late": p_late, "p_dep_late_given_prev_on_time": p_on,
        "p_dep_late_first_flight": overall.loc["No earlier flight", "rate"],
        "knock_on_ratio": p_late / p_on,
        "knock_on_gap_pp": p_late - p_on,
        "same_hour_flights_compared": int(same.flights_compared),
        "same_hour_rate_after_late": same.rate_after_late, "same_hour_rate_after_on_time": same.rate_after_on_time,
        "same_hour_ratio": same.rate_after_late / same.rate_after_on_time,
        "chain_link_integrity_pct": 100 * integrity.linked / integrity.with_prev,
        "chained_flights_with_previous": int(integrity.with_prev),
        "fade_pos2_after_late_first": f2.loc[True, "dep_late_rate"], "fade_pos2_after_ontime_first": f2.loc[False, "dep_late_rate"],
        "fade_pos6_after_late_first": f6.loc[True, "dep_late_rate"], "fade_pos6_after_ontime_first": f6.loc[False, "dep_late_rate"],
        "turn_under45_prev_late_rate": tight_late, "turn_120plus_prev_late_rate": loose_late,
    }


# ---------------------------------------------------------------- departure vs arrival
def departure_vs_arrival(con) -> dict:
    t = _q(con, """SELECT DEP_LATE AS departed_late, IS_DELAYED AS arrived_late, count(*) AS flights
        FROM flights WHERE MEASURED GROUP BY ALL ORDER BY 1, 2""")
    _save(t, "departure_vs_arrival_2x2")
    g = t.set_index(["departed_late", "arrived_late"]).flights
    late_dep = g.loc[True].sum()
    rec = _q(con, """SELECT avg(DEPARTURE_DELAY - ARRIVAL_DELAY) AS mean_recovered,
        100 * avg((ARRIVAL_DELAY < DEPARTURE_DELAY)::INT) AS pct_recovering_some
        FROM flights WHERE MEASURED AND DEP_LATE""").iloc[0]
    return {
        "late_dep_on_time_arrival_pct": 100 * g.loc[(True, False)] / late_dep,
        "late_dep_late_arrival_pct": 100 * g.loc[(True, True)] / late_dep,
        "ontime_dep_late_arrival_pct": 100 * g.loc[(False, True)] / g.loc[False].sum(),
        "share_of_delayed_that_departed_late_pct": 100 * g.loc[(True, True)] / (g.loc[(True, True)] + g.loc[(False, True)]),
        "late_departures": int(late_dep),
        "mean_minutes_recovered_late_departures": rec.mean_recovered,
        "pct_late_departures_recovering_some": rec.pct_recovering_some,
    }


# ---------------------------------------------------------------- logistic check
def logistic_check(con) -> dict:
    """Odds ratios for airline and distance with airport, hour and month held constant.

    A cross-check on the standardisation, fitted on a fixed pseudo-random sample
    of about 500,000 measured flights (chosen by a hash of the row number) to fit in memory.
    """
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import OneHotEncoder

    df = _q(con, f"""SELECT IS_DELAYED::INT AS y, AIRLINE, ORIGIN_AIRPORT, SCHED_DEP_HOUR::VARCHAR AS hour,
            MONTH::VARCHAR AS month, {_dist_band_sql()} AS distance_band
        FROM flights WHERE MEASURED AND hash(ROW_ID) % 1000 < 88 ORDER BY ROW_ID""")
    cols = ["AIRLINE", "ORIGIN_AIRPORT", "hour", "month", "distance_band"]
    # Reference levels: the largest airline (WN), shortest band - dropped so odds ratios read against them
    enc = OneHotEncoder(drop=[["WN"], ["ATL"], ["8"], ["1"], ["0000-250"]], handle_unknown="ignore",
                        min_frequency=50)
    X = enc.fit_transform(df[cols])
    model = LogisticRegression(max_iter=2000, C=10.0)
    model.fit(X, df.y)
    names = enc.get_feature_names_out(cols)
    coefs = pd.DataFrame({"term": names, "odds_ratio": np.exp(model.coef_[0])})
    keep = coefs[coefs.term.str.startswith(("AIRLINE_", "distance_band_"))].copy()
    _save(keep, "logistic_odds_ratios")
    d = keep.set_index("term").odds_ratio
    long_terms = [t for t in d.index if t.startswith("distance_band_") and t >= "distance_band_1000"]
    return {
        "sample_rows": len(df),
        "airline_odds_ratio_min": float(d[d.index.str.startswith("AIRLINE_")].min()),
        "airline_odds_ratio_max": float(d[d.index.str.startswith("AIRLINE_")].max()),
        "distance_odds_ratio_long_bands_mean": float(d[long_terms].mean()),
        "reference_levels": "airline WN, origin ATL, hour 8, month Jan, distance 0-250 mi",
    }


# ---------------------------------------------------------------- hypotheses
def hypothesis_verdicts(a: dict) -> pd.DataFrame:
    """Judge H1-H8 by the rules fixed in outputs/hypotheses.md."""
    def verdict(parts):
        if all(parts):
            return "Right"
        return "Partly right" if any(parts) else "Wrong"

    t, k, ad, c, sz, ds, dv = (a["time"], a["knock_on"], a["airline_adjusted"], a["causes"],
                               a["airports"], a["distance"], a["dep_vs_arr"])
    kp = a["kpis"]
    rows = []
    h1 = t["evening_vs_morning_ratio"] >= 1.5
    rows.append(("H1", "Time of day", [h1],
                 f"Evening (17:00+) Delay Rate {t['evening_delay_rate']:.1f}% vs early morning (before 08:00) "
                 f"{t['early_morning_delay_rate']:.1f}%: {t['evening_vs_morning_ratio']:.2f} times."))
    h2 = sorted(t["top3_months"]) == [6, 7, 12] and sorted(t["bottom2_months"]) == [9, 10]
    rows.append(("H2", "Month", [h2],
                 f"Top three months: {', '.join(config.MONTHS[m] for m in t['top3_months'])}; bottom two: "
                 f"{', '.join(config.MONTHS[m] for m in t['bottom2_months'])}."))
    h3 = t["weekday_max_abs_gap_pp"] <= 3
    rows.append(("H3", "Weekday", [h3],
                 f"Largest weekday gap from the yearly {kp['delay_rate']:.1f}%: {t['weekday_max_abs_gap_pp']:.1f} points "
                 f"({t['worst_weekday']} {t['worst_weekday_rate']:.1f}%, {t['best_weekday']} {t['best_weekday_rate']:.1f}%); "
                 f"hours span {t['hour_range_pp']:.1f} points."))
    h4 = ad["gap_ratio"] <= 2 / 3
    rows.append(("H4", "Airline", [h4],
                 f"Best-to-worst gap {ad['raw_gap_pp']:.1f} points raw, {ad['adjusted_gap_pp']:.1f} after adjusting for "
                 f"origin airport, hour and month ({100 * ad['gap_ratio']:.0f}% of the raw gap)."))
    h5a = sz["top30_delay_rate"] > sz["rest_delay_rate"]
    h5b = sz["top30_cancel_rate"] > sz["rest_cancel_rate"]
    rows.append(("H5", "Airport size", [h5a, h5b],
                 f"30 busiest airports vs the rest: Delay Rate {sz['top30_delay_rate']:.1f}% vs {sz['rest_delay_rate']:.1f}% "
                 f"({'higher' if h5a else 'not higher'}); Cancellation Rate {sz['top30_cancel_rate']:.2f}% vs "
                 f"{sz['rest_cancel_rate']:.2f}% ({'higher' if h5b else 'not higher'})."))
    h6a = ds["long_adjusted_rate"] <= ds["short_adjusted_rate"]
    h6b = dv["late_dep_on_time_arrival_pct"] < 100 / 3
    rows.append(("H6", "Distance and making up time", [h6a, h6b],
                 f"(a) Flights of 1,000+ miles: adjusted Delay Rate {ds['long_adjusted_rate']:.1f}% vs "
                 f"{ds['short_adjusted_rate']:.1f}% for shorter flights; late departures recover "
                 f"{ds['recovered_minutes_shortest_band']:.1f} min on the shortest band and "
                 f"{ds['recovered_minutes_longest_band']:.1f} min on the longest. (b) "
                 f"{dv['late_dep_on_time_arrival_pct']:.1f}% of flights leaving 15+ min late arrive on time."))
    h7a = k["knock_on_ratio"] >= 3
    h7b = kp["largest_cause"] == "Late aircraft"
    rows.append(("H7", "Knock-on delay", [h7a, h7b],
                 f"Late departure after a late previous departure (same aircraft, same day): "
                 f"{k['p_dep_late_given_prev_late']:.1f}% vs {k['p_dep_late_given_prev_on_time']:.1f}% "
                 f"({k['knock_on_ratio']:.1f} times). Largest cause share: {kp['largest_cause']} "
                 f"({kp['cause_share'][kp['largest_cause']]:.1f}%)."))
    h8a = kp["cause_share"]["Weather"] < 10
    h8b = c["top_cancel_reason"] == "Weather"
    h8c = sorted(c["weather_cancel_top2_months"]) == [1, 2]
    rows.append(("H8", "Weather", [h8a, h8b, h8c],
                 f"Weather share of delay minutes {kp['cause_share']['Weather']:.1f}%; top cancellation reason: "
                 f"{c['top_cancel_reason']} ({c['cancel_reason_shares'][c['top_cancel_reason']]:.0f}%); months with most "
                 f"weather cancellations: {', '.join(config.MONTHS[m] for m in c['weather_cancel_top2_months'])}."))
    out = pd.DataFrame([{"id": i, "topic": topic, "verdict": verdict(p),
                         "parts_true": f"{sum(p)} of {len(p)}", "evidence": ev}
                        for i, topic, p, ev in rows])
    _save(out, "hypothesis_verdicts")
    return out


# ---------------------------------------------------------------- run
def run(force: bool = False) -> dict:
    """Run every analysis (skipped if results exist and force is False)."""
    if not force and "analysis" in metrics.load() and (T / "hypothesis_verdicts.csv").exists():
        print("[analyse] cached")
        return metrics.load()["analysis"]
    start = time.time()
    T.mkdir(parents=True, exist_ok=True)
    con = load.connect()
    clean.register_clean(con)
    a = {}
    a["kpis"] = kpis(con)
    a["airlines"] = airlines(con, a["kpis"])
    a["airports"] = airports(con, a["kpis"])
    a["routes"] = routes(con, a["kpis"])
    a["time"] = time_patterns(con, a["kpis"])
    a["airline_adjusted"] = airline_adjusted(con, a["kpis"])
    a["airport_size_adjusted"] = airport_size_adjusted(con)
    a["distance"] = distance_effect(con, a["kpis"])
    a["causes"] = causes_and_cancellations(con, a["kpis"])
    a["knock_on"] = knock_on(con)
    a["dep_vs_arr"] = departure_vs_arrival(con)
    print(f"[analyse] tables done in {time.time() - start:.1f}s")
    a["logistic"] = logistic_check(con)
    verdicts = hypothesis_verdicts(a)
    a["hypotheses"] = verdicts.set_index("id").verdict.to_dict()
    metrics.update("analysis", a)
    print(f"[analyse] done in {time.time() - start:.1f}s")
    return a


if __name__ == "__main__":
    run(force=True)
