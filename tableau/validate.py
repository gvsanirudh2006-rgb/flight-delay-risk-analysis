"""Write tableau/validation.csv: dashboard numbers vs the same numbers computed independently.

The "expected" column is computed here, with DuckDB, from the extract that Tableau reads
(tableau/data/flights_summary.csv) or from outputs/metrics.json. The "shown_in_tableau" column
holds what Tableau Public desktop displayed, read from screenshots of the built workbook
(see SHOWN below); it is typed in by hand, so the date of that check is recorded.

Run: python -m tableau.validate
"""
import csv
from pathlib import Path

import duckdb

from src import metrics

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
        rows.append({"check": key, "view": view, "shown_in_tableau": shown, "expected": exp[key],
                     "match": "yes" if shown == exp[key] else "NO", "checked_on": CHECKED_ON})
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    bad = [r["check"] for r in rows if r["match"] != "yes"]
    print(f"[validate] {len(rows) - len(bad)}/{len(rows)} match -> {OUT.name}" + (f"; MISMATCH: {bad}" if bad else ""))


if __name__ == "__main__":
    main()
