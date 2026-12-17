# Model card: flight delay-risk tool (Model A, booking time)

**What it does.** Gives the chance that a US domestic flight arrives 15 or more minutes late,
using only facts in the published schedule: airline, flight number, airports, date, scheduled
times, distance. It says "higher than usual risk of delay", never "your flight will be late".
Run it with `python predict.py` (one flight or a CSV).

**Who it is for.** A product team showing travellers a risk hint at booking time, and
operations staff looking for flights that are often late. Not for compensation, crew or
safety decisions, and not for individual-flight guarantees.

**Data.** 2015 US DOT on-time records (5.8 million scheduled flights, 14 airlines).
Training: Jan-Aug (3,836,893 completed, non-diverted flights). Choices and
calibration: Sep-Oct (945,031). Test, used once: Nov-Dec (932,084).
Cancelled and diverted flights are excluded (no arrival delay).

**Inputs.** AIRLINE, FLIGHT_NUMBER, ORIGIN_AIRPORT, DESTINATION_AIRPORT, FLIGHT_DATE, DAY_OF_WEEK, MONTH, SCHEDULED_DEPARTURE, SCHEDULED_ARRIVAL, SCHED_DEP_HOUR, SCHED_ARR_HOUR, DISTANCE, SCHEDULED_TIME. Past delay rates (airline, airports, route,
hour, flight number and their pairs) come from training months only, out-of-fold by week,
smoothed toward the average with 50 pseudo-flights. Departure delay, taxi
times, tail number and anything else known only on the day are forbidden; `tests/test_leakage.py`
fails if one is used.

**Model.** Logistic regression, kept because LightGBM's gain on Sep-Oct was below 0.01 AUC
(0.638 vs 0.645). Isotonic calibration fitted on Sep-Oct.

**Results on Nov-Dec (never used for tuning).**

| Measure | Tool | All on time | Hour rule | Airline x hour rule |
|---|---|---|---|---|
| AUC | 0.627 | 0.500 | 0.586 | 0.607 |
| Average precision | 0.255 | 0.180 | | |
| Brier score | 0.145 | 0.180 | | |

Warning level: the riskiest 20% of Sep-Oct flights (risk 17.2% or more);
it flagged 24% of Nov-Dec flights.
**Of every 100 truly delayed flights the tool warned about 36; of every 100
warnings 73 were false alarms; the simple rule warning on the same
number caught 33.** Bands on recurring Nov-Dec flights: Low 12% late; Medium 19% late; High 26% late.

**Honesty checks.** LightGBM on 1 million training flights each time, three ways of holding data out (AUC):
time split 0.624; whole weeks
0.676; random flights
0.713. The random split looks best only because
it lets the model learn from the same days it is tested on; it is not the headline.

**Known limits.**
- Weak signal: most delay comes from the day's weather and knock-on delays, which no schedule shows.
- Level drift: Nov-Dec flights were 5 points later than the Sep-Oct calibration expected. The
  ranking held, but the percentages read low in a bad season (`outputs/figures/fig14_model_calibration.png`).
- Uneven by airline: AUC ranges from 0.54 (MQ) to 0.68
  (HA); by time of day from 0.59 to 0.64.
- One year (2015), US domestic only; routes and airlines change. New routes fall back to the average.
- Most warnings are false alarms. Use it to rank and inform, not to act alone.

**Day-of-travel version (Model B).** Adds the aircraft's previous flight as known two hours
before departure. AUC 0.749 on Nov-Dec. It needs live data, so it is a
separate model and not part of `predict.py`.
