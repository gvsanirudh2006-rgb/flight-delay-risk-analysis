# Flight delay risk: what goes wrong, why, and an early warning

**Interactive dashboard (Tableau Public):** https://public.tableau.com/views/flight_delays_2015/Overview

![Overview page of the published dashboard](tableau/web_screenshot.png)

Full report: `NL_FlightDelays.pdf`. Walk-through notebook: `NL_FlightDelays.ipynb`.
Data: US domestic flights, 2015 (5,819,079 scheduled flights).

## 1. What problem does this solve?

This project finds which flights are most likely to arrive 15 or more minutes late, and why, so the
operations team can warn travellers and airline partners before departure and plan buffers where
delays start.

## 2. What is the business impact?

- In 2015, **18.6%** of completed flights arrived 15+ minutes late: about
  **88,620 delayed flights a month**. A further 1.54% of
  scheduled flights were cancelled.
- The warning tool, tested once on Nov-Dec 2015 flights it had never seen, flagged 24% of
  flights and caught **36 of every 100 delayed flights**. At that rate it would give
  early warning on about **31,792 delayed flights a month**, which is about
  **2.7 million passengers a month** at
  86 passengers per flight (2.4 to
  3.2 million at 75 to 100).
- The cost: 73 of every 100 warnings are false alarms (about
  83,593 a month). Picking flights at random would give 82.
- A simple rule (each airline's delay rate at that hour), warning on the same number of flights, caught
  33 of 100. The tool's extra catch is about
  2,256 delayed flights (about 194,013
  passengers) a month. That gain is real but small.

Where 86 comes from: the flight data holds no passenger counts, so this is our own calculation from
US Bureau of Transportation Statistics totals, [2015 U.S.-Based Airline Traffic Data](https://www.bts.gov/newsroom/2015-us-based-airline-traffic-data):
696.2 million domestic passengers / (9,526.0 - 1,466.8) thousand domestic flights =
86.4. It covers all US airlines, not only the 14 in this data. 75 and 100 are assumptions.

Other assumptions: a month is one
twelfth of 2015's completed flights; the tool keeps its Nov-Dec catch rate in other months.

## 3. What did you do?

1. **Cleaned** all 5,819,079 flight records with code (DuckDB), keeping a cleaning log
   (`data/cleaning_log.md`). The biggest fix: October's airport codes were stored as numbers and were
   matched back to real airport codes (306 departure airports that month), which brought
   486,165 October flights back into the airport results.
   Times stored as plain numbers were turned into real times in each airport's time zone.
2. **Fixed the rules first:** delayed = arrived 15+ minutes late; Delay Rate counts completed, non-diverted
   flights; diverted flights are reported separately (0.27%). Every rate is a ratio of sums.
3. **Analysed** delays by airline, airport, route, month, weekday, hour and distance. The airline, airport-size
   and distance patterns were checked again after allowing for schedule differences, and the knock-on pattern by
   comparing flights at the same airport, day and hour.
   I followed each aircraft through its day to measure knock-on delays.
4. **Wrote 8 hypotheses before the analysis** (`outputs/hypotheses.md`) and judged them by rules fixed in advance.
   An early draft dashboard of the same data had been seen by then, so they are not a blind test.
5. **Built the warning tool** from facts known at booking time only (airline, airports, date, scheduled
   hour, distance), trained on Jan-Aug, tuned on Sep-Oct, and tested once on Nov-Dec. It is compared with
   three simple rules; a test fails the build if any after-departure field is used.
6. **Built** a Tableau dashboard and story, generated in code and checked number by number
   (`tableau/validation.csv`).

## 4. What are the key findings?

- **Delays build through the day.** Flights leaving in the evening (17:00 or later) were late
  25% of the time, 2.5 times the early-morning rate
  (10%). The worst hour was 20:00 (26%).
- **Late aircraft is the largest cause:** 40% of recorded delay minutes, ahead of the
  airline itself (32%), air traffic and airport operations (23%) and
  weather (5%).
- **Delay spreads from plane to plane.** When the same aircraft's previous flight that day left late,
  66% of departures left late, against 12%
  after an on-time one. When a late aircraft had a scheduled turn under 45 minutes,
  87% of departures left late, against 34% with two hours or more.
  Bad days explain only part of this: among flights leaving the same airport on the same day in the same hour, it was
  65% against 20%.
- **Airlines differ widely, even on equal terms.** Raw Delay Rates ran from 11%
  (Hawaiian Airlines Inc.) to 30% (Spirit Air Lines). Allowing for where and
  when each airline flies, the gap narrows from 18 to 12 points:
  Spirit Air Lines stays worst and Alaska Airlines Inc. is best.
- **Seasons:** June was the worst month (23%), October
  the best (12%). Weather caused 54% of cancellations,
  peaking in February and January.
- **Busy airports are only a little worse.** The 30 busiest airports had a Delay Rate of 19.6%,
  against 16.5% elsewhere, and a lower cancellation rate.
- **Riskiest busy route:** ORD-ASE, late on 41% of 569 flights.
- **The booking-time tool is modestly better than simple rules** (test AUC 0.627 vs 0.607
  for the airline-and-hour rule). Its High-risk flights were late 26% of the
  time, against 12% for Low-risk ones. Knowing the inbound aircraft's
  status two hours before departure lifts the AUC to 0.75.
- **Hypotheses:** 5 right, 2 partly right, 1 wrong. The wrong one:
  H2 (month): Top three months: Jun, Feb, Jan; bottom two: Sep, Oct.

| Id | Topic | Verdict | Evidence |
|---|---|---|---|
| H1 | Time of day | Right | Evening (17:00+) Delay Rate 25.1% vs early morning (before 08:00) 9.9%: 2.53 times. |
| H2 | Month | Wrong | Top three months: Jun, Feb, Jan; bottom two: Sep, Oct. |
| H3 | Weekday | Right | Largest weekday gap from the yearly 18.6%: 2.6 points (Thursday 20.0%, Saturday 16.0%); hours span 19.1 points. |
| H4 | Airline | Right | Best-to-worst gap 18.4 points raw, 12.0 after adjusting for origin airport, hour and month (65% of the raw gap). |
| H5 | Airport size | Partly right | 30 busiest airports vs the rest: Delay Rate 19.6% vs 16.5% (higher); Cancellation Rate 1.49% vs 1.67% (not higher). |
| H6 | Distance and making up time | Partly right | (a) Flights of 1,000+ miles: adjusted Delay Rate 19.2% vs 18.4% for shorter flights; late departures recover 1.0 min on the shortest band and 10.3 min on the longest. (b) 20.9% of flights leaving 15+ min late arrive on time. |
| H7 | Knock-on delay | Right | Late departure after a late previous departure (same aircraft, same day): 65.8% vs 12.2% (5.4 times). Largest cause share: Late aircraft (39.8%). |
| H8 | Weather | Right | Weather share of delay minutes 4.9%; top cancellation reason: Weather (54%); months with most weather cancellations: Feb, Jan. |

## 5. What should someone do about it?

| Action | Owner | Trigger | Success measure |
|---|---|---|---|
| 1. Protect short turns: add buffer to scheduled turns under 45 minutes, evening departures first | Airline partners' schedule planners, with the Operations Analytics Lead | A turn under 45 minutes at 17:00 or later, or on a Top 10 route in the dashboard | Share leaving late when the inbound aircraft is late, for turns under 45 minutes (now 87%) |
| 2. Send day-of-travel alerts, using the two-hour version of the tool | Product Manager | Two hours before departure, when the inbound aircraft is already running late | Delayed flights caught per 100 and false alarms per 100 warnings (booking-time tool now 36 and 73) |
| 3. Offer an earlier flight at booking, worded as a higher chance of delay, not a forecast | Product Manager | The booking-time tool rates the flight High risk | Delay Rate of travellers who switch, against High-risk flights (now 26%) |
| 4. Review the worst airline-months with partners, comparing like with like | Airline Partnerships team | An airline's monthly Delay Rate is well above what its airports, hours and season explain | That airline's Delay Rate in the same month next year (worst in 2015: Spirit in June, 47%) |
| 5. Check and recalibrate the tool before relying on it in a new season | Operations Analytics team | Each month end, or when actual and predicted delay rates drift apart | Gap between predicted and actual Delay Rate for each risk band |

"Now" is the 2015 figure to beat. No target size is given, because this data cannot show how far each
action would move it; agree targets after a trial.

## How to run it

```
git clone https://github.com/gvsanirudh2006-rgb/flight-delay-risk-analysis
cd flight-delay-risk-analysis
python -m venv .venv && .venv/Scripts/activate      # Windows; use .venv/bin/activate elsewhere
pip install -r requirements.txt
# put flights.csv, airlines.csv and airports.csv in data/raw/ (see data/raw/README.md)
python run_all.py --force                             # every step from the raw data
python -m pytest                                      # tests, including the leakage tests
python predict.py --airline DL --origin ATL --destination LGA --date 2015-12-18 --dep 1830
```

The warning models are frozen, because their November-December test has been used. The run above scores
the flights again with the saved models and stops if the results do not repeat.
`python -m src.model --retrain` fits new ones; their numbers can differ slightly.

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

- The patterns are links in the records, not proof that changing one thing would remove the delay. Trial the buffer first.
- "Weather" counts extreme weather only; milder weather is recorded under air traffic and airport operations.
- 2015 only; airline names and networks have changed since.
- Passenger numbers are estimated from national totals, not measured on these flights.
- Delay causes are recorded only for delayed flights, as reported by the airlines.
- The booking-time tool is honest but weak (AUC 0.63); it ranks risk and should not be read as a yes/no forecast.
