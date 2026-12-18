"""Write tableau/validation.csv: dashboard numbers vs the same numbers computed independently.

The "expected" column is computed here with DuckDB: unfiltered values from the extract that Tableau
reads (tableau/data/flights_summary.csv) or outputs/metrics.json, and the filtered values straight from
the cleaned flight records (data/processed/flights), so a mistake in the extract would show up. The "shown_in_tableau" column
holds what Tableau Public desktop displayed, read from screenshots of the built workbook
(see SHOWN below); it is typed in by hand, so the date of that check is recorded.

Run: python -m tableau.validate
"""
import csv
from pathlib import Path

import duckdb

from src import config, metrics
from tableau.filter_checks import CHECKS

HERE = Path(__file__).resolve().parent
CSV = HERE / "data" / "flights_summary.csv"
OUT = HERE / "validation.csv"
CHECKED_ON = "2026-12-18"

# What the desktop app displayed (rounded as displayed). Key -> (view, text shown).
SHOWN = {
    "delay_rate": ("All dashboards, KPI tile (no filter)", "18.6%"),
    "cancel_rate": ("All dashboards, KPI tile (no filter)", "1.54%"),
    "avg_delay": ("All dashboards, KPI tile (no filter)", "59 min"),
    "largest_cause": ("All dashboards, KPI tile (no filter)", "Late aircraft"),
    "largest_cause_share": ("All dashboards, KPI tile (no filter)", "40%"),
    "top_route": ("Overview, Highest-risk routes, first bar", "ORD-ASE"),
    "top_route_rate": ("Overview, Highest-risk routes, first bar", "38.3%"),
    "knock_late": ("When delays build, knock-on chart", "66%"),
    "knock_ontime": ("When delays build, knock-on chart", "12%"),
    "hawaiian_delay_rate": ("KPI tile, Airline filter = Hawaiian", "11.3%"),
    "hawaiian_cancel_rate": ("KPI tile, Airline filter = Hawaiian", "0.22%"),
    "hawaiian_avg_delay": ("KPI tile, Airline filter = Hawaiian", "40 min"),
    "hawaiian_largest_cause_share": ("KPI tile, Airline filter = Hawaiian", "Airline, 58%"),
    "tool_caught": ("Story point 4 note", "36"),
    "rule_caught": ("Story point 4 note", "33"),
    "false_alarms": ("Story point 4 note", "73"),
}

CAUSES = {"late_aircraft_minutes": "Late aircraft", "airline_minutes": "Airline",
          "air_system_minutes": "Air system", "weather_minutes": "Weather", "security_minutes": "Security"}


# Filtered checks: id -> what the dashboard showed (filters for each id are in filter_checks.py).
FILTERED_SHOWN = {
    "october": {"delay_rate": "12.4%", "cancel_rate": "0.50%", "avg_delay": "55 min", "cause": "Airline, 36%",
                "top_route": "ORD-BOI, 31.1%"},
    "us_airways": {"delay_rate": "18.8%", "cancel_rate": "2.05%", "avg_delay": "50 min", "cause": "Airline, 35%"},
    "small_airport": {"delay_rate": "11.9%", "cancel_rate": "8.01%", "avg_delay": "70 min", "cause": "Late aircraft, 46%",
                      "top_route": "blank"},
    "three_filters": {"delay_rate": "6.2%", "cancel_rate": "0.01%", "avg_delay": "45 min", "cause": "Airline, 60%",
                      "knock_late": "28%"},
    "weekday_time": {"delay_rate": "28.8%", "cancel_rate": "1.60%", "avg_delay": "59 min", "cause": "Late aircraft, 49%"},
    "destination": {"delay_rate": "16.1%", "cancel_rate": "0.38%", "avg_delay": "50 min", "cause": "Airline, 53%",
                    "top_route": "DFW-HNL, 38.2%"},
    "october_airport": {"delay_rate": "13.2%", "cancel_rate": "0.18%", "avg_delay": "47 min", "cause": "Airline, 38%",
                        "top_route": "ORD-BOI, 31.1%"},
    "longest_name": {"delay_rate": "19.7%", "cancel_rate": "2.66%", "avg_delay": "63 min", "cause": "Late aircraft, 38%"},
    "two_months": {"delay_rate": "17.8%", "cancel_rate": "1.36%", "avg_delay": "63 min", "cause": "Late aircraft, 41%",
                   "knock_late": "66%"},
    "no_flights": {"delay_rate": "None", "cancel_rate": "None", "avg_delay": "None", "cause": "None", "top_route": "blank"},
}

LABELS = {"delay_rate": "Delay Rate tile", "cancel_rate": "Cancellation Rate tile", "avg_delay": "Avg minutes late tile",
          "cause": "Largest delay cause tile", "top_route": "Highest-risk routes, first bar",
          "knock_late": "Knock-on chart, after a late leg"}


def filtered_expected(filters: dict) -> dict:
    """The same numbers from the cleaned flight records, one row per flight (no Tableau extract involved)."""
    con = duckdb.connect()
    names = dict(con.execute("select short_name, code from read_csv_auto(?)",
                             [(HERE / "data" / "airlines.csv").as_posix()]).fetchall())
    blocks = {label: (lo, hi) for lo, hi, label in config.TIME_BLOCKS}
    where = []
    for field, values in filters.items():
        if field == "time_block":
            where.append("(" + " or ".join("f.SCHED_DEP_HOUR >= {} and f.SCHED_DEP_HOUR < {}".format(*blocks[v]) for v in values) + ")")
            continue
        col = {"airline_name": "AIRLINE", "origin": "ORIGIN_AIRPORT", "destination": "DESTINATION_AIRPORT",
               "month": "MONTH", "weekday": "DAY_OF_WEEK"}[field]
        vals = [names[v] if field == "airline_name" else v for v in values]
        where.append(f"f.{col} in ({', '.join(repr(v) for v in vals)})")
    src = (f"(select f.*, c.prev_row_id, c.prev_dep_late, c.DEPARTURE_DELAY dep_known, c.DEP_LATE dep_late_c "
           f"from read_parquet('{config.CLEAN_PARQUET_DIR.as_posix()}/*/*.parquet', hive_partitioning=true) f "
           f"left join '{(config.DATA_INTERIM / 'chains.parquet').as_posix()}' c using (ROW_ID) where {' and '.join(where)})")
    causes = {"LATE_AIRCRAFT_DELAY": "Late aircraft", "AIRLINE_DELAY": "Airline", "AIR_SYSTEM_DELAY": "Air system",
              "WEATHER_DELAY": "Weather", "SECURITY_DELAY": "Security"}
    ok = "not CANCELLED and not DIVERTED and ARRIVAL_DELAY is not null"
    r = con.execute(f"""select count(*), count(*) filter (where {ok}), count(*) filter (where {ok} and ARRIVAL_DELAY >= 15),
        count(*) filter (where CANCELLED), sum(ARRIVAL_DELAY) filter (where {ok} and ARRIVAL_DELAY >= 15),
        {', '.join(f'sum({c})' for c in causes)},
        100.0 * count(*) filter (where dep_known is not null and prev_row_id is not null and prev_dep_late and dep_late_c)
              / nullif(count(*) filter (where dep_known is not null and prev_row_id is not null and prev_dep_late), 0)
        from {src}""").fetchone()
    scheduled, measured, delayed, cancelled, late_minutes = r[:5]
    if not scheduled:
        return {**dict.fromkeys(LABELS, "None"), "top_route": "blank"}   # Tableau writes "None" in a tile with no data
    sums = dict(zip(causes.values(), r[5:10]))
    top = max(sums, key=sums.get)
    m = metrics.load()["analysis"]
    k, p = m["routes"]["route_shrink_k"], m["kpis"]["delay_rate"] / 100
    need = 365 * len(filters.get("month", range(12))) / 12 * len(filters.get("weekday", range(7))) / 7
    route = con.execute(f"""select ORIGIN_AIRPORT || '-' || DESTINATION_AIRPORT,
        100 * (count(*) filter (where {ok} and ARRIVAL_DELAY >= 15) + {k} * {p}) / (count(*) filter (where {ok}) + {k}) r
        from {src} group by 1 having count(*) >= {need} order by r desc limit 1""").fetchone()
    return {"delay_rate": f"{100 * delayed / measured:.1f}%", "cancel_rate": f"{100 * cancelled / scheduled:.2f}%",
            "avg_delay": f"{late_minutes / delayed:.0f} min", "cause": f"{top}, {100 * sums[top] / sum(sums.values()):.0f}%",
            "top_route": f"{route[0]}, {route[1]:.1f}%" if route else "blank", "knock_late": f"{r[10]:.0f}%"}


def expected() -> dict:
    con = duckdb.connect()
    src = f"read_csv_auto('{CSV.as_posix()}')"

    def kpis(where=""):
        cause_sums = ", ".join(f"sum({c})" for c in CAUSES)
        r = con.execute(f"select 100.0*sum(delayed)/sum(measured), 100.0*sum(cancelled)/sum(scheduled), "
                        f"1.0*sum(delayed_minutes)/sum(delayed), {cause_sums} from {src} {where}").fetchall()[0]
        sums = dict(zip(CAUSES.values(), r[3:]))
        top = max(sums, key=sums.get)
        return r[0], r[1], r[2], top, 100.0 * sums[top] / sum(sums.values())

    m = metrics.load()
    rt = m["analysis"]["routes"]
    k, p = rt["route_shrink_k"], None
    dr, cr, ad, cause, share = kpis()
    hdr, hcr, had, hcause, hshare = kpis("where airline_name = 'Hawaiian'")
    p = con.execute(f"select 1.0*sum(delayed)/sum(measured) from {src}").fetchall()[0][0]
    route = con.execute(
        f"select origin || '-' || destination, (sum(delayed) + {k}*{p}) / (sum(measured) + {k}) * 100 as r "
        f"from {src} group by 1 having sum(scheduled) >= 365 order by r desc limit 1").fetchall()[0]
    ko = con.execute(f"select 100.0*sum(after_late_prev_dep_late)/sum(after_late_prev), "
                     f"100.0*sum(after_ontime_prev_dep_late)/sum(after_ontime_prev) from {src}").fetchall()[0]
    mm = m["model"]
    return {
        "delay_rate": f"{dr:.1f}%", "cancel_rate": f"{cr:.2f}%", "avg_delay": f"{ad:.0f} min",
        "largest_cause": cause, "largest_cause_share": f"{share:.0f}%",
        "top_route": route[0], "top_route_rate": f"{route[1]:.1f}%",
        "knock_late": f"{ko[0]:.0f}%", "knock_ontime": f"{ko[1]:.0f}%",
        "hawaiian_delay_rate": f"{hdr:.1f}%", "hawaiian_cancel_rate": f"{hcr:.2f}%",
        "hawaiian_avg_delay": f"{had:.0f} min", "hawaiian_largest_cause_share": f"{hcause}, {hshare:.0f}%",
        "tool_caught": f"{mm['caught_per_100_delayed']:.0f}",
        "rule_caught": f"{mm['rule3_caught_per_100_delayed_same_count']:.0f}",
        "false_alarms": f"{mm['false_alarms_per_100_warnings']:.0f}",
    }


def main() -> None:
    exp = expected()
    rows = []
    for key, (view, shown) in SHOWN.items():
        filters = "Airline = Hawaiian" if key.startswith("hawaiian") else "none"
        rows.append({"check": key, "filters": filters, "view": view, "shown_in_tableau": shown, "expected": exp[key],
                     "match": "yes" if shown == exp[key] else "NO", "checked_on": CHECKED_ON})
    for name, values in FILTERED_SHOWN.items():
        dash, filters, words = CHECKS[name]
        exp_f = filtered_expected(filters)
        for item, shown in values.items():
            rows.append({"check": f"{name}: {item}", "filters": words, "view": f"{dash}, {LABELS[item]}",
                         "shown_in_tableau": shown, "expected": exp_f[item],
                         "match": "yes" if shown == exp_f[item] else "NO", "checked_on": CHECKED_ON})
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    bad = [r["check"] for r in rows if r["match"] != "yes"]
    print(f"[validate] {len(rows) - len(bad)}/{len(rows)} match -> {OUT.name}" + (f"; MISMATCH: {bad}" if bad else ""))


if __name__ == "__main__":
    main()
