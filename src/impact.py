"""Estimate the business impact of the delay warning, from saved results only.

The flight records hold no passenger counts. The central value is our own
calculation from published US Bureau of Transportation Statistics (BTS) totals for
2015: domestic passengers / (all flights - international flights). It covers every
US airline in scheduled service, not only the 14 in this data. The low and high
values (75 and 100) are ASSUMPTIONS that show how much the answer depends on it.

Other assumptions, also stated in the README and report:
- a month = one twelfth of the 2015 completed (measured) flights;
- the tool and the simple rule catch the same share of delayed flights as they
  did on the unseen Nov-Dec 2015 test flights.

Saves metrics["impact"].
"""
from src import metrics

BTS_2015 = {   # figures read from the BTS page below (preliminary data, scheduled service, US airlines)
    "title": "2015 U.S.-Based Airline Traffic Data",
    "url": "https://www.bts.gov/newsroom/2015-us-based-airline-traffic-data",
    "domestic_passengers_millions": 696.2,
    "all_flights_thousands": 9526.0,
    "international_flights_thousands": 1466.8,
}
BTS_PASSENGERS_PER_FLIGHT = (BTS_2015["domestic_passengers_millions"] * 1000
                             / (BTS_2015["all_flights_thousands"] - BTS_2015["international_flights_thousands"]))
PASSENGERS_PER_FLIGHT = {"low": 75, "central": round(BTS_PASSENGERS_PER_FLIGHT), "high": 100}


def run() -> dict:
    m = metrics.load()
    k, mm = m["analysis"]["kpis"], m["model"]
    flights_per_month = k["measured"] / 12
    delayed_per_month = k["delayed"] / 12
    caught = mm["caught_per_100_delayed"] / 100
    rule_caught = mm["rule3_caught_per_100_delayed_same_count"] / 100
    warnings_per_month = flights_per_month * mm["flagged_share_pct"] / 100

    out = {
        "passengers_per_flight": PASSENGERS_PER_FLIGHT,
        "passengers_per_flight_calculated": BTS_PASSENGERS_PER_FLIGHT,
        "passengers_source": BTS_2015,
        "completed_flights_per_month": flights_per_month,
        "delayed_flights_per_month": delayed_per_month,
        "warned_delayed_flights_per_month": delayed_per_month * caught,
        "extra_vs_rule_flights_per_month": delayed_per_month * (caught - rule_caught),
        "warnings_per_month": warnings_per_month,
        "false_alarms_per_month": warnings_per_month * mm["false_alarms_per_100_warnings"] / 100,
    }
    for name, pax in PASSENGERS_PER_FLIGHT.items():
        out[f"passengers_warned_per_month_{name}"] = out["warned_delayed_flights_per_month"] * pax
        out[f"extra_passengers_vs_rule_per_month_{name}"] = out["extra_vs_rule_flights_per_month"] * pax
    metrics.update("impact", out)
    print(f"[impact] about {out['warned_delayed_flights_per_month']:,.0f} delayed flights a month warned; "
          f"{out['passengers_warned_per_month_central']:,.0f} passengers at "
          f"{PASSENGERS_PER_FLIGHT['central']} a flight (from BTS totals)")
    return out


if __name__ == "__main__":
    run()
