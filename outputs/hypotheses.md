# Hypotheses

Written in Phase 1, before any delay or cancellation pattern was computed in this repository. They are not changed afterwards; the verdicts are recorded separately in the analysis outputs.

**Note on prior exposure.** Before these hypotheses were written, the author had seen an early draft dashboard of the same data, showing delays by month, airline, hour and airport, delay causes, and cancellation reasons. The hypotheses were not changed to fit those results.

The git history shows when this file was committed relative to the analysis code in this repository. It does not prove that no results had been seen before they were written (see the note above).

## Definitions used to judge them

- Delayed: arrival delay of 15 minutes or more. "On time" means under 15 minutes late.
- Delay Rate: delayed flights / completed, non-diverted flights x 100, computed as a ratio of sums.
- Scoring for hypotheses with several parts: all parts true = **right**, some true = **partly right**, none true = **wrong**.

## The hypotheses

| # | Topic | Hypothesis | How it is judged |
|---|---|---|---|
| H1 | Time of day | Flights scheduled to leave after 5 PM have a Delay Rate at least 1.5 times that of flights leaving before 8 AM. | "After 5 PM" = scheduled departure 17:00 or later; "before 8 AM" = 00:00 to 07:59. Right if the ratio is 1.5 or more. |
| H2 | Month | June, July and December have the highest Delay Rates; September and October have the lowest. | Right only if June, July and December are exactly the top three months and September and October exactly the bottom two. |
| H3 | Weekday | Weekday matters less than hour: no weekday's Delay Rate is more than 3 percentage points from the yearly average. | Right if every weekday is within 3 percentage points of the full-year Delay Rate. |
| H4 | Airline | Airlines differ a lot in raw Delay Rate, but the gap between best and worst shrinks by at least a third once airports, hours and months are adjusted for. | Compare the best-to-worst gap (percentage points) in raw and adjusted Delay Rates. Right if the adjusted gap is at most two thirds of the raw gap. |
| H5 | Airport size | The 30 busiest airports have a higher Delay Rate and Cancellation Rate than smaller airports. | Busiest = most scheduled departures. Delay Rate and Cancellation Rate are judged separately (two parts). |
| H6 | Distance and making up time | Longer flights are not more likely to arrive late once airline and hour are held constant, because they recover more minutes in the air. Even so, fewer than a third of flights that leave 15+ minutes late arrive on time. | Two parts judged separately: (a) the distance claim, (b) the recovery claim, where "on time" = under 15 minutes late. |
| H7 | Knock-on delay | When the aircraft's previous flight left 15+ minutes late, the next departure is at least 3 times as likely to be late, and "late aircraft" is the largest Delay Cause Share. | Comparison group: flights whose previous flight (same aircraft, same day) left under 15 minutes late. Two parts: the 3x ratio, and late aircraft being the largest cause share. |
| H8 | Weather | Weather is a small recorded share of delay minutes (under 10%) but the top cancellation reason, peaking in January and February. | "Peaking" = January and February are the two months with the most weather cancellations. Three parts: share under 10%, top cancellation reason, peak months. |
