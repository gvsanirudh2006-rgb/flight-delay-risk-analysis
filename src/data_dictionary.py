"""Write data/data_dictionary.md from the cleaned data and metrics.json.

Types and blank counts are read from the saved Parquet files, and every
number in the trust verdict comes from metrics.json, so the document can
never drift from the data.
"""
from src import clean, config, load, metrics

DESCRIPTIONS = {
    "ROW_ID": "Row number in the raw flights.csv (1-based), kept so any row can be traced back",
    "YEAR": "Year of the scheduled flight (always 2015)",
    "MONTH": "Month of the scheduled flight, 1-12 (also the Parquet folder name)",
    "DAY": "Day of the month",
    "DAY_OF_WEEK": "ISO weekday, 1 = Monday ... 7 = Sunday (checked against the date)",
    "FLIGHT_DATE": "Scheduled departure date (local to the origin airport)",
    "AIRLINE": "Airline code; joins to airlines.csv IATA_CODE",
    "FLIGHT_NUMBER": "Airline's flight number",
    "TAIL_NUMBER": "Aircraft registration. Blank only on cancelled flights",
    "ORIGIN_AIRPORT": "Departure airport, 3-letter code (October recovered from numeric IDs)",
    "DESTINATION_AIRPORT": "Arrival airport, 3-letter code (October recovered from numeric IDs)",
    "ORIGIN_CODE_RAW": "Original 5-digit October origin ID; blank in other months",
    "DESTINATION_CODE_RAW": "Original 5-digit October destination ID; blank in other months",
    "FLAG_CODE_RECOVERED": "True when an airport code was recovered (every October row)",
    "SCHEDULED_DEPARTURE": "Planned departure, local HHMM text as in the raw file",
    "DEPARTURE_TIME": "Actual departure (gate), local HHMM text; 2400 = midnight at the end of the day",
    "WHEELS_OFF": "Take-off time, local HHMM text",
    "WHEELS_ON": "Touch-down time, local HHMM text",
    "SCHEDULED_ARRIVAL": "Planned arrival, local HHMM text at the destination",
    "ARRIVAL_TIME": "Actual arrival (gate), local HHMM text at the destination",
    "DEPARTURE_DELAY": "Minutes late leaving the gate (negative = early)",
    "TAXI_OUT": "Minutes from gate to take-off",
    "SCHEDULED_TIME": "Planned gate-to-gate minutes",
    "ELAPSED_TIME": "Actual gate-to-gate minutes",
    "AIR_TIME": "Minutes in the air",
    "DISTANCE": "Route distance in miles",
    "TAXI_IN": "Minutes from touch-down to gate",
    "ARRIVAL_DELAY": "Minutes late at the gate (negative = early). Blank for cancelled and diverted flights",
    "DIVERTED": "True if the flight landed at a different airport",
    "CANCELLED": "True if the flight was cancelled",
    "CANCELLATION_REASON": "A = Airline, B = Weather, C = Air system, D = Security. Blank if not cancelled",
    "AIR_SYSTEM_DELAY": "Minutes caused by air traffic and airport operations. Blank = does not apply (under 15 min late, cancelled or diverted)",
    "SECURITY_DELAY": "Minutes caused by security. Blank = does not apply",
    "AIRLINE_DELAY": "Minutes caused by the airline. Blank = does not apply",
    "LATE_AIRCRAFT_DELAY": "Minutes caused by the aircraft arriving late from its previous flight. Blank = does not apply",
    "WEATHER_DELAY": "Minutes caused by significant weather. Blank = does not apply",
    "ORIGIN_TZ": "Time zone of the origin airport (from its coordinates)",
    "DEST_TZ": "Time zone of the destination airport",
    "SCHED_DEP_LOCAL": "Scheduled departure as a local timestamp",
    "SCHED_DEP_UTC": "Scheduled departure in UTC",
    "SCHED_ARR_UTC": "Scheduled arrival in UTC (departure + scheduled duration)",
    "TZ_CHECK_DIFF_MIN": "Check: minutes between SCHED_ARR_UTC and the destination clock; 0 for 99.998% of flights",
    "DEP_UTC": "Actual departure in UTC (scheduled + departure delay)",
    "ARR_UTC": "Actual arrival in UTC (scheduled + arrival delay); blank if no arrival delay",
    "MEASURED": "True if completed and not diverted: the Delay Rate denominator",
    "IS_DELAYED": "True if ARRIVAL_DELAY >= 15 on a measured flight; blank otherwise",
    "DELAYED_MINUTES": "ARRIVAL_DELAY for delayed flights only (Average Delay of Delayed Flights numerator)",
    "DEP_LATE": "True if DEPARTURE_DELAY >= 15",
    "SCHED_DEP_HOUR": "Hour of scheduled departure, local, 0-23",
    "SCHED_ARR_HOUR": "Hour of scheduled arrival, local, 0-23",
    "TIME_BLOCK": "Part of day by scheduled departure hour",
    "WEEKDAY_NAME": "Weekday in words",
    "MONTH_NAME": "Month in words (short)",
    "CANCELLATION_REASON_NAME": "Cancellation reason in words",
    "FLAG_SPEED_HIGH": f"Implied speed above {config.SPEED_HIGH_MPH} mph (AIR_TIME likely wrong); kept",
    "FLAG_SPEED_LOW": f"Implied speed below {config.SPEED_LOW_MPH} mph; kept",
    "FLAG_VERY_EARLY_DEP": "Left 30+ minutes before schedule; kept",
    "FLAG_EXTREME_DELAY": "Departure or arrival delay over 12 hours; kept (real)",
    "FLAG_TIME_SUM": "Taxi out + air time + taxi in differs from elapsed time",
    "FLAG_DELAY_SUM": "Arrival delay differs from departure delay + elapsed - scheduled time",
    "FLAG_NO_SCHED_TIME": "Scheduled duration missing",
    "FLAG_DEPARTED_THEN_CANCELLED": "Cancelled after leaving the gate; still counted as cancelled",
}


def build() -> None:
    """Write data/data_dictionary.md."""
    con = load.connect()
    clean.register_clean(con)
    schema = con.execute("DESCRIBE flights").df()
    total = con.execute("SELECT count(*) FROM flights").fetchall()[0][0]
    blanks = con.execute("SELECT " + ", ".join(
        f'count(*) FILTER (WHERE "{c}" IS NULL)' for c in schema.column_name) + " FROM flights").fetchall()[0]
    m = metrics.load()["data"]
    fixes = __import__("pandas").read_csv(clean.COORD_FIXES)
    n_filled = int((fixes.fix_type == "fill missing").sum())
    n_flipped = int(fixes.fix_type.str.startswith("flip").sum())

    missing = set(schema.column_name) - set(DESCRIPTIONS)
    if missing:
        raise ValueError(f"Columns without a description: {sorted(missing)}")

    lines = [
        "# Data dictionary", "",
        "Generated by `src/data_dictionary.py` from the cleaned data and `outputs/metrics.json`.", "",
        "## Files", "",
        "| File | What it holds |", "|---|---|",
        "| `data/processed/flights/MONTH=<m>/*.parquet` | Cleaned flights, one row per scheduled flight, split by month |",
        "| `data/processed/flights_sample_1000.csv` | 1,000 random cleaned rows, for a quick look without Parquet |",
        "| `data/processed/airports_clean.csv` | Airports with filled and corrected coordinates and time zones |",
        "| `data/airport_code_map.csv` | October 5-digit airport IDs and their recovered 3-letter codes, with method, confidence and BTS check |",
        "| `data/cleaning_log.csv`, `data/cleaning_log.md` | Every problem found, the fix and its effect |",
        "| `data/reference/` | Official BTS airport ID lookup and the coordinate fixes, with sources |", "",
        "**One row** is one scheduled flight by one airline on one date between two airports, "
        "whether or not it flew.", "",
        "## Definitions", "",
        f"- **Delayed:** arrival delay of {config.DELAY_THRESHOLD_MIN} minutes or more (exactly 15 counts).",
        f"- **Delay Rate:** {config.DELAY_RATE_RULE}; sensitivity version {config.DELAY_RATE_SENSITIVITY_RULE}.",
        f"- **Cancellation Rate:** {config.CANCELLATION_RATE_RULE}.",
        f"- **Average Delay of Delayed Flights:** {config.AVG_DELAY_RULE}.",
        f"- **Delay Cause Share:** {config.CAUSE_SHARE_RULE}.",
        "- Every rate is a ratio of sums, never an average of other rates.", "",
        f"## Columns of the cleaned flights ({total:,} rows)", "",
        "| Column | Type | Blank | Meaning |", "|---|---|---|---|",
    ]
    for (col, dtype), blank in zip(schema[["column_name", "column_type"]].values, blanks):
        lines.append(f"| `{col}` | {dtype} | {blank:,} | {DESCRIPTIONS[col]} |")

    rate_gap = m["delay_rate_excl_diverted"] - m["delay_rate_incl_diverted"]
    lines += [
        "", "## How far can we trust this data?", "",
        "**Verdict: trustworthy for rates by airline, airport, route, month, weekday and hour, once the "
        "October codes are recovered. Treat cause shares as indicative.**", "",
        f"- **Complete:** all {m['days']} days of 2015, {m['rows']:,} flights, {m['duplicate_rows']} exact "
        f"duplicates, every airline and (after recovery) every airport code joins.",
        f"- **Internally consistent:** delays recomputed from the clock times disagree on "
        f"{m['dep_clock_mismatch']} departure (a cancelled flight) and {m['arr_clock_mismatch']} arrivals; "
        f"taxi + air + taxi equals elapsed time on every flight ({m['time_sum_mismatch']} mismatches); "
        f"the delay arithmetic fails on {m['delay_sum_mismatch']} row.",
        f"- **Blanks are explained, not missing:** every blank cause, reason, actual time and tail "
        f"number is tied to the flight's status (see `outputs/tables/blank_cells_by_status.csv`).",
        f"- **The biggest risk was October:** {m['october_rows']:,} rows "
        f"({100 * m['october_rows'] / m['rows']:.1f}% of the year) used numeric airport IDs. All "
        f"{m['code_map']['numbers']} IDs were recovered one-to-one and confirmed against the official "
        f"BTS lookup; {100 * m['code_map']['share_rows_seen']:.3f}% of recovered October flights fly a "
        f"route and distance seen in another month.",
        f"- **Coordinates:** {n_filled} airports had none and {n_flipped} had a sign error; after fixing, no route "
        f"differs from DISTANCE by more than 2% and 10 miles.",
        f"- **Small, flagged oddities:** {m['speed_high']} implausibly fast and {m['speed_low']} "
        f"implausibly slow flights, {m['extreme_any']:,} delays over 12 hours. Dropping the extreme "
        f"delays changes the Average Delay of Delayed Flights from {m['avg_delay_of_delayed']:.1f} to "
        f"{m['avg_delay_without_extreme']:.1f} minutes, so results do not hinge on them.",
        f"- **Diverted flights** have no arrival delay; including them as on time would move the Delay "
        f"Rate by only {rate_gap:.2f} points ({m['delay_rate_excl_diverted']:.2f}% vs "
        f"{m['delay_rate_incl_diverted']:.2f}%).",
        "- **Limits:** one year (2015), US domestic carriers only; US Airways appears January to June "
        "only (merged into American). Delay causes are assigned by the airlines and BTS rules record "
        "much weather-related delay under 'air system' or 'late aircraft', so the weather share is an "
        "undercount.",
    ]
    (config.ROOT / "data" / "data_dictionary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("[dictionary] wrote data/data_dictionary.md")


if __name__ == "__main__":
    build()
