"""The filter settings used to check the dashboards, shared by the test builds and validate.py.

    python -m tableau.filter_checks <folder>     write one test copy of the workbook per check

Each copy is the real workbook with the filters below already set, opened on the dashboard named.
"""
import sys
from pathlib import Path

O, A, W = "Overview", "Airlines and causes", "When delays build"
CHECKS = {   # id: (dashboard, {filter: values}, plain description)
    "october": (O, {"month": [10]}, "Month = October"),
    "us_airways": (A, {"airline_name": ["US Airways (Jan-Jun)"]}, "Airline = US Airways"),
    "small_airport": (O, {"origin": ["DVL"]}, "Origin airport = DVL (Devils Lake, 574 flights)"),
    "three_filters": (W, {"airline_name": ["Delta"], "origin": ["ATL"], "month": [10]},
                      "Airline = Delta; Origin airport = ATL; Month = October"),
    "weekday_time": (A, {"weekday": [4], "time_block": ["Evening (17-20)"]},
                     "Weekday = Thursday; Time of day = Evening (17-20)"),
    "destination": (O, {"destination": ["HNL"]}, "Destination airport = HNL (Honolulu)"),
    "october_airport": (O, {"origin": ["ORD"], "month": [10]}, "Origin airport = ORD; Month = October"),
    "longest_name": (A, {"airline_name": ["Atlantic Southeast"]}, "Airline = Atlantic Southeast"),
    "two_months": (W, {"month": [11, 12], "weekday": [7]}, "Month = November and December; Weekday = Sunday"),
    "no_flights": (O, {"airline_name": ["US Airways (Jan-Jun)"], "month": [10]},
                   "Airline = US Airways; Month = October (no such flights)"),
}


def main(folder: str) -> None:
    from tableau import build_workbook
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    for name, (dash, filters, _) in CHECKS.items():
        build_workbook.build(out=out / f"{name}.twbx", start_tab=dash, filters=filters)


if __name__ == "__main__":
    main(sys.argv[1])
