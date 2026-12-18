"""Build the Tableau data sources (CSV for reading, .hyper for Tableau Public).

Every extract holds counts and sums only, so Tableau computes each rate as a
ratio of sums under any filter, e.g. SUM([Delayed]) / SUM([Measured Flights]).
"""
import time
import zipfile

import pandas as pd
from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition,
                             TableName, Telemetry, escape_string_literal)

from src import clean, config, load
from src.charts import short_airline

OUT = config.TABLEAU / "data"
MAX_COMMIT_MB = 50
BLOCK_SQL = "CASE " + " ".join(f"WHEN SCHED_DEP_HOUR < {end} THEN '{label}'" for _, end, label in config.TIME_BLOCKS) + " END"


def flights_summary(con) -> pd.DataFrame:
    """One row per airline x route x month x weekday x hour, holding only counts and sums.

    Knock-on counts use the same rule as the analysis: a flight's previous leg
    is the same aircraft's previous departure that day; a previous leg with no
    departure delay recorded (e.g. cancelled) counts as "not late".
    """
    chains = (config.DATA_INTERIM / "chains.parquet").as_posix()
    causes = ", ".join(f"coalesce(sum(f.{c}), 0)::BIGINT AS {c.lower().replace('_delay', '')}_minutes"
                       for c in config.CAUSE_COLUMNS)
    reasons = ", ".join(f"count(*) FILTER (WHERE f.CANCELLATION_REASON = '{k}') AS cancelled_{v.lower().replace(' ', '_')}"
                        for k, v in config.CANCELLATION_REASONS.items())
    knock = ("c.DEPARTURE_DELAY IS NOT NULL AND c.prev_row_id IS NOT NULL")
    return con.execute(f"""
        SELECT f.AIRLINE AS airline, al.AIRLINE AS airline_name,
               f.ORIGIN_AIRPORT AS origin, ao.CITY AS origin_city, ao.STATE AS origin_state,
               ao.LATITUDE AS origin_lat, ao.LONGITUDE AS origin_lon,
               f.DESTINATION_AIRPORT AS destination, ad.CITY AS destination_city,
               f.MONTH::INT AS month, f.DAY_OF_WEEK::INT AS weekday, f.SCHED_DEP_HOUR::INT AS dep_hour,
               {BLOCK_SQL.replace('SCHED_DEP_HOUR', 'f.SCHED_DEP_HOUR')} AS time_block,
               count(*) AS scheduled, count(*) FILTER (WHERE f.CANCELLED) AS cancelled,
               count(*) FILTER (WHERE f.DIVERTED) AS diverted, count(*) FILTER (WHERE f.MEASURED) AS measured,
               count(*) FILTER (WHERE f.IS_DELAYED) AS delayed,
               coalesce(sum(f.DELAYED_MINUTES), 0)::BIGINT AS delayed_minutes,
               {causes}, {reasons},
               count(*) FILTER (WHERE {knock} AND c.prev_dep_late) AS after_late_prev,
               count(*) FILTER (WHERE {knock} AND c.prev_dep_late AND c.DEP_LATE) AS after_late_prev_dep_late,
               count(*) FILTER (WHERE {knock} AND NOT coalesce(c.prev_dep_late, false)) AS after_ontime_prev,
               count(*) FILTER (WHERE {knock} AND NOT coalesce(c.prev_dep_late, false) AND c.DEP_LATE)
                   AS after_ontime_prev_dep_late
        FROM flights f
        JOIN airlines al ON al.IATA_CODE = f.AIRLINE
        JOIN airports_clean ao ON ao.IATA_CODE = f.ORIGIN_AIRPORT
        JOIN airports_clean ad ON ad.IATA_CODE = f.DESTINATION_AIRPORT
        LEFT JOIN '{chains}' c ON c.ROW_ID = f.ROW_ID
        GROUP BY ALL ORDER BY airline, origin, destination, month, weekday, dep_hour""").df()


def lookups(con) -> tuple[pd.DataFrame, pd.DataFrame]:
    airports = con.execute("""SELECT IATA_CODE AS code, AIRPORT AS name, CITY AS city, STATE AS state,
        LATITUDE AS latitude, LONGITUDE AS longitude FROM airports_clean ORDER BY 1""").df()
    airlines = con.execute("SELECT IATA_CODE AS code, AIRLINE AS name FROM airlines ORDER BY 1").df()
    months = con.execute("SELECT AIRLINE AS code, count(DISTINCT MONTH) AS months FROM flights GROUP BY 1").df()
    airlines = airlines.merge(months, on="code")
    airlines["note"] = airlines.months.map(lambda m: "Jan-Jun only (merged into American)" if m < 12 else "")
    return airports, airlines


def route_risk() -> pd.DataFrame:
    r = pd.read_csv(config.TABLES / "route_kpis.csv")
    keep = ["risk_rank", "route", "origin", "destination", "distance", "scheduled", "cancelled", "measured",
            "delayed", "delayed_minutes", "delay_rate", "delay_rate_shrunk", "cancel_rate"]
    return r[keep]


def high_risk_flights() -> pd.DataFrame:
    """The riskiest recurring Nov-Dec flights by the saved tool's score, with what actually happened.

    The source table has one row per scheduled departure time; a flight whose time moved by
    a few minutes is kept once (its highest-risk row).
    """
    f = pd.read_csv(config.TABLES / "high_risk_flights_test.csv", dtype={"SCHEDULED_DEPARTURE": str})
    f = f.drop_duplicates(["AIRLINE", "FLIGHT_NUMBER", "ORIGIN_AIRPORT", "DESTINATION_AIRPORT"]).copy()
    t = f.SCHEDULED_DEPARTURE.str.zfill(4)
    f["flight"] = f.AIRLINE + " " + f.FLIGHT_NUMBER.astype(str) + " " + f.ORIGIN_AIRPORT + "-" + f.DESTINATION_AIRPORT
    f["departs"] = t.str[:2] + ":" + t.str[2:]
    f["flight_rank"] = range(1, len(f) + 1)
    return f[["flight_rank", "flight", "departs", "flights", "mean_risk_pct", "actual_delay_rate_pct", "band"]]


def model_results() -> pd.DataFrame:
    return pd.read_csv(config.TABLES / "model_results_by_level.csv")


def control_totals(summary: pd.DataFrame) -> dict:
    """Totals that must match the cleaned data exactly."""
    return {"scheduled": int(summary.scheduled.sum()), "cancelled": int(summary.cancelled.sum()),
            "measured": int(summary.measured.sum()), "delayed": int(summary.delayed.sum()),
            "delay_rate": float(100 * summary.delayed.sum() / summary.measured.sum()),
            "knock_on_late": float(100 * summary.after_late_prev_dep_late.sum() / summary.after_late_prev.sum()),
            "knock_on_ontime": float(100 * summary.after_ontime_prev_dep_late.sum() / summary.after_ontime_prev.sum())}


def write_hyper(frames: dict, path) -> None:
    """Write several tables into one .hyper file (schema Extract), loading each from its CSV."""
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                      parameters={"log_dir": str(config.DATA_INTERIM)}) as hyper:
        with Connection(hyper.endpoint, path, CreateMode.CREATE_AND_REPLACE) as hc:
            hc.catalog.create_schema_if_not_exists("Extract")
            for name, (df, csv_path) in frames.items():
                cols = []
                for c, dtype in df.dtypes.items():
                    if pd.api.types.is_integer_dtype(dtype):
                        t = SqlType.big_int()
                    elif pd.api.types.is_float_dtype(dtype):
                        t = SqlType.double()
                    else:
                        t = SqlType.text()
                    cols.append(TableDefinition.Column(c, t))
                table = TableDefinition(TableName("Extract", name), cols)
                hc.catalog.create_table(table)
                hc.execute_command(f"COPY {table.table_name} FROM {escape_string_literal(str(csv_path))} "
                                   "WITH (format csv, NULL '', delimiter ',', header)")


def run() -> dict:
    start = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    con = load.connect()
    clean.register_clean(con)
    summary = flights_summary(con)
    airports, airlines = lookups(con)
    # short display names, the same as in the report's charts (US Airways marked Jan-Jun)
    short = dict(zip(airlines.name, short_airline(airlines.name, airlines.months.tolist())))
    summary["airline_name"] = summary.airline_name.map(short)
    airlines["short_name"] = airlines.name.map(short)
    frames = {"flights_summary": summary, "airports": airports, "airlines": airlines,
              "route_risk": route_risk(), "model_results": model_results(),
              "high_risk_flights": high_risk_flights()}
    paths = {}
    for name, df in frames.items():
        p = OUT / f"{name}.csv"
        df.to_csv(p, index=False)
        paths[name] = p
    totals = control_totals(summary)
    write_hyper({"flights_summary": (summary, paths["flights_summary"])}, OUT / "flights_summary.hyper")
    write_hyper({n: (frames[n], paths[n]) for n in ["airports", "airlines", "route_risk", "model_results",
                                                     "high_risk_flights"]},
                OUT / "lookups.hyper")
    # CSVs over the commit limit are committed zipped instead
    for p in OUT.glob("*.csv"):
        if p.stat().st_size > MAX_COMMIT_MB * 1e6:
            with zipfile.ZipFile(p.with_suffix(".csv.zip"), "w", zipfile.ZIP_DEFLATED) as zf:
                zf.write(p, p.name)
    sizes = {p.name: round(p.stat().st_size / 1e6, 1) for p in sorted(OUT.iterdir())}
    print(f"[tableau] extracts built in {time.time() - start:.0f}s; summary rows {len(summary):,}")
    return {"control_totals": totals, "rows_flights_summary": len(summary), "sizes_mb": sizes}


if __name__ == "__main__":
    print(run())
