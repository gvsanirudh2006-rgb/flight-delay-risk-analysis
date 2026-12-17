"""Write README.md from saved results (outputs/metrics.json, outputs/tables, release.json).

No result is typed into the README by hand: every number below is read from the files
that run_all.py saves, so the README always matches the latest run.
"""
import csv
import json

from src import config, metrics

RELEASE = config.ROOT / "release.json"
_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
MONTHS = {**{i + 1: n for i, n in enumerate(_NAMES)}, **{n[:3]: n for n in _NAMES}}   # 2 or "Feb" -> "February"


def release() -> dict:
    """Public links, filled in only after the owner publishes (empty until then)."""
    return json.loads(RELEASE.read_text(encoding="utf-8")) if RELEASE.exists() else {}


def verdicts() -> list:
    with (config.OUTPUTS / "tables" / "hypothesis_verdicts.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def build() -> str:
    m = metrics.load()
    a, mm, imp, d = m["analysis"], m["model"], m["impact"], m["data"]
    k, t, ko, aa = a["kpis"], a["time"], a["knock_on"], a["airline_adjusted"]
    c, ap, rt, al = a["causes"], a["airports"], a["routes"], a["airlines"]
    bands, test, pax = m["model_bands"], mm["test"], imp["assumed_passengers_per_flight"]
    rel = release()
    viz = rel.get("tableau_url")
    repo = rel.get("github_url")
    cs = k["cause_share"]
    right = sum(v["verdict"] == "Right" for v in verdicts())
    partly = sum(v["verdict"] == "Partly right" for v in verdicts())
    wrong = [v for v in verdicts() if v["verdict"] == "Wrong"]

    dash = (f"**Interactive dashboard (Tableau Public):** {viz}" if viz else
            "**Interactive dashboard (Tableau Public):** not yet published. The workbook is in "
            "`tableau/flight_delays_2015.twbx`; the link will be added here once it is published.")
    clone = repo or "<repository URL>"
    hyp_rows = "\n".join(f"| {v['id']} | {v['topic']} | {v['verdict']} | {v['evidence']} |" for v in verdicts())

    return f"""# Flight delay risk: what goes wrong, why, and an early warning

{dash}

Full report: `NL_FlightDelays.pdf`. Walk-through notebook: `NL_FlightDelays.ipynb`.
Data: US domestic flights, 2015 ({k['scheduled']:,} scheduled flights).

## 1. What problem does this solve?

This project finds which flights are most likely to arrive 15 or more minutes late, and why, so the
operations team can warn travellers and airline partners before departure and plan buffers where
delays start.

## 2. What is the business impact?

- In 2015, **{k['delay_rate']:.1f}%** of completed flights arrived 15+ minutes late: about
  **{imp['delayed_flights_per_month']:,.0f} delayed flights a month**. A further {k['cancel_rate']:.2f}% of
  scheduled flights were cancelled.
- The warning tool, tested once on Nov-Dec 2015 flights it had never seen, flagged {mm['flagged_share_pct']:.0f}% of
  flights and caught **{mm['caught_per_100_delayed']:.0f} of every 100 delayed flights**. At that rate it would give
  early warning on about **{imp['warned_delayed_flights_per_month']:,.0f} delayed flights a month**, which is about
  **{imp['passengers_warned_per_month_central'] / 1e6:.1f} million passengers a month** at an assumed
  {pax['central']} passengers per flight ({imp['passengers_warned_per_month_low'] / 1e6:.1f} to
  {imp['passengers_warned_per_month_high'] / 1e6:.1f} million at {pax['low']} to {pax['high']}).
- The cost: {mm['false_alarms_per_100_warnings']:.0f} of every 100 warnings are false alarms (about
  {imp['false_alarms_per_month']:,.0f} a month).
- A simple rule (each airline's delay rate at that hour), warning on the same number of flights, caught
  {mm['rule3_caught_per_100_delayed_same_count']:.0f} of 100. The tool's extra catch is about
  {imp['extra_vs_rule_flights_per_month']:,.0f} delayed flights (about {imp['extra_passengers_vs_rule_per_month_central']:,.0f}
  passengers) a month. That gain is real but small.

Assumptions: the data holds no passenger counts, so passengers per flight is assumed; a month is one
twelfth of 2015's completed flights; the tool keeps its Nov-Dec catch rate in other months.

## 3. What did you do?

1. **Cleaned** all {d['rows']:,} flight records with code (DuckDB), keeping a cleaning log
   (`data/cleaning_log.md`). The biggest fix: October's airport codes were stored as numbers and were
   matched back to real airport codes ({d['october_origin_airports_after']} departure airports that month), which brought
   {ap['october_flights_in_airport_results_after']:,} October flights back into the airport results.
   Times stored as plain numbers were turned into real times in each airport's time zone.
2. **Fixed the rules first:** delayed = arrived 15+ minutes late; Delay Rate counts completed, non-diverted
   flights; diverted flights are reported separately ({k['diversion_rate']:.2f}%). Every rate is a ratio of sums.
3. **Analysed** delays by airline, airport, route, month, weekday, hour and distance, and checked that each
   pattern survives allowing for the others (for example, airlines compared on the same airports and hours).
   I followed each aircraft through its day to measure knock-on delays.
4. **Wrote 8 hypotheses before the analysis** (`outputs/hypotheses.md`) and judged them by rules fixed in advance.
5. **Built the warning tool** from facts known at booking time only (airline, airports, date, scheduled
   hour, distance), trained on Jan-Aug, tuned on Sep-Oct, and tested once on Nov-Dec. It is compared with
   three simple rules; a test fails the build if any after-departure field is used.
6. **Built** a Tableau dashboard and story, generated in code and checked number by number
   (`tableau/validation.csv`).

## 4. What are the key findings?

- **Delays build through the day.** Flights leaving in the evening (17:00 or later) were late
  {t['evening_delay_rate']:.0f}% of the time, {t['evening_vs_morning_ratio']:.1f} times the early-morning rate
  ({t['early_morning_delay_rate']:.0f}%). The worst hour was {t['worst_hour']}:00 ({t['worst_hour_rate']:.0f}%).
- **Late aircraft is the largest cause:** {cs['Late aircraft']:.0f}% of recorded delay minutes, ahead of the
  airline itself ({cs['Airline']:.0f}%), air traffic and airport operations ({cs['Air system']:.0f}%) and
  weather ({cs['Weather']:.0f}%).
- **Delay spreads from plane to plane.** When the same aircraft's previous flight that day left late,
  {ko['p_dep_late_given_prev_late']:.0f}% of departures left late, against {ko['p_dep_late_given_prev_on_time']:.0f}%
  after an on-time one. When a late aircraft had a scheduled turn under 45 minutes,
  {ko['turn_under45_prev_late_rate']:.0f}% of departures left late, against {ko['turn_120plus_prev_late_rate']:.0f}% with two hours or more.
- **Airlines differ widely, even on equal terms.** Raw Delay Rates ran from {al['best_airline_rate']:.0f}%
  ({al['best_airline']}) to {al['worst_airline_rate']:.0f}% ({al['worst_airline']}). Allowing for where and
  when each airline flies, the gap narrows from {aa['raw_gap_pp']:.0f} to {aa['adjusted_gap_pp']:.0f} points:
  {aa['adjusted_worst']} stays worst and {aa['adjusted_best']} is best.
- **Seasons:** {MONTHS[t['worst_month']]} was the worst month ({t['worst_month_rate']:.0f}%), {MONTHS[t['best_month']]}
  the best ({t['best_month_rate']:.0f}%). Weather caused {c['cancel_reason_shares']['Weather']:.0f}% of cancellations,
  peaking in {' and '.join(MONTHS[x] for x in c['weather_cancel_top2_months'])}.
- **Busy airports are only a little worse.** The 30 busiest airports had a Delay Rate of {ap['top30_delay_rate']:.1f}%,
  against {ap['rest_delay_rate']:.1f}% elsewhere, and a lower cancellation rate.
- **Riskiest busy route:** {rt['worst_route']}, late on {rt['worst_route_rate']:.0f}% of {rt['worst_route_flights']:,} flights.
- **The booking-time tool is modestly better than simple rules** (test AUC {test['auc']:.3f} vs {mm['rule3_auc']:.3f}
  for the airline-and-hour rule). Its High-risk flights were late {bands['High']['actual_delay_rate_pct']:.0f}% of the
  time, against {bands['Low']['actual_delay_rate_pct']:.0f}% for Low-risk ones. Knowing the inbound aircraft's
  status two hours before departure lifts the AUC to {mm['model_b']['auc']:.2f}.
- **Hypotheses:** {right} right, {partly} partly right, {len(wrong)} wrong. The wrong one:
  {'; '.join(f"{w['id']} ({w['topic'].lower()}): {w['evidence']}" for w in wrong)}

| Id | Topic | Verdict | Evidence |
|---|---|---|---|
{hyp_rows}

## 5. What should someone do about it?

1. **Protect turn times.** Late aircraft is the largest cause and short turns pass delay on. Add buffer to
   turns under 45 minutes, most of all for evening departures and on the high-risk routes in the dashboard.
2. **Warn on the day, not only at booking.** The booking-time tool ranks risk but misses most delays. Use the
   day-of-travel version (inbound aircraft status, two hours ahead) to send alerts; keep the booking-time
   score for planning and for offering earlier flights.
3. **Steer travellers with tight connections to morning flights,** where delays are rarest.
4. **Review the worst airline-month pairs with partners** ({al['worst_airline_month']}: {al['worst_airline_month_rate']:.0f}%
   late) using the adjusted comparison, so airlines are not blamed for their airports or hours.
5. **Retrain before each season:** the Nov-Dec test months ran later than the tool expected, so recalibrate
   monthly.

## How to run it

```
git clone {clone}
cd flight-delay-risk-analysis
python -m venv .venv && .venv/Scripts/activate      # Windows; use .venv/bin/activate elsewhere
pip install -r requirements.txt
# put flights.csv, airlines.csv and airports.csv in data/raw/ (see data/raw/README.md)
python run_all.py                                     # about 20-30 minutes from raw data
python -m pytest                                      # tests, including the leakage tests
python predict.py --airline DL --origin ATL --destination LGA --date 2015-12-18 --dep 1830
```

## What is where

| Path | What it holds |
|---|---|
| `src/` | Cleaning, analysis, model, charts and Tableau extract code |
| `data/processed/` | Cleaned flights (Parquet, one folder per month) |
| `data/cleaning_log.md`, `.csv` | Every problem found, the fix, and its effect on the numbers |
| `data/data_dictionary.md` | Columns of the cleaned data |
| `outputs/metrics.json` | Every number used in the README, report and dashboard |
| `outputs/tables/`, `outputs/figures/` | Result tables and charts |
| `outputs/hypotheses.md` | Hypotheses and the rules for judging them |
| `models/` | Saved warning tool and its one-page model card |
| `predict.py` | Risk for one flight or a CSV of flights, with reasons in words |
| `tableau/` | Workbook, extracts, design note, build guide and number check |
| `tests/` | Tests, including the leakage tests |

## Limits

- 2015 only; airline names and networks have changed since.
- Passenger numbers are assumed, not measured.
- Delay causes are recorded only for delayed flights, as reported by the airlines.
- The booking-time tool is honest but weak (AUC {test['auc']:.2f}); it ranks risk and should not be read as a yes/no forecast.
"""


def run() -> None:
    (config.ROOT / "README.md").write_text(build(), encoding="utf-8")
    print("[readme] README.md")


if __name__ == "__main__":
    run()
