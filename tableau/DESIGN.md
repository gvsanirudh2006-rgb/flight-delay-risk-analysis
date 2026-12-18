# Dashboard design

Readers: an Operations Lead and a Product Manager. Each dashboard should make its
point within ten seconds. The workbook is built in code by
`tableau/build_workbook.py`; nothing is edited by hand. This note describes
what that script builds.

## Messages

| View | Question | Message (titles state the finding; numbers come from the data) |
|---|---|---|
| Overview | Where and how often do flights go wrong? | About 1 in 5 completed flights arrived 15+ minutes late; a few routes carry far more risk. |
| Airlines and causes | Which airlines, which months, and why? | Late aircraft is the largest recorded cause of delay minutes; airlines differ widely. |
| When delays build | When in the week and day, and how do delays spread? | Delays build through the day; after a late previous leg most departures leave late. |
| Story (5 points) | Problem -> cause -> spread -> warning -> action | Each caption carries its number, read from `outputs/metrics.json`. |

The Story's points 4 and 5 use two small dashboards ("Story - warning tool",
"Story - what to do"). They are hidden from the tab bar and appear only inside the Story.

## Canvas and grid

- Dashboards: fixed 1200 x 800 px. Story: fixed 1240 x 1010 px, so a 1200 x 800 dashboard fits
  under the title and caption bar.
- Outer margin 16 px; gap between tiles 12 px; all zones tiled (no floating objects).
- Right column 216 px for the six filters and the "How to use" note; main area 944 px.

| Band | y (px) | Height | Content |
|---|---|---|---|
| Header | 8 | 76 | Title (the finding, 18 pt) and subtitle (measure and scope, 10 pt) |
| KPI row | 92 | 104 | 4 tiles: Delay Rate, Cancellation Rate, Avg minutes late (of delayed flights), Largest delay cause and its share |
| Findings (Overview only) | 208 | 96 | Full-year headline findings as text, labelled "not affected by filters" |
| Main | 208 (316 on Overview) | to 784 | Charts; the most important chart gets the most space |

- **Overview:** delay map, Top 10 high-risk routes (ranked after all filters) and the Top 10 high-risk flights.
- **Airlines and causes:** airline x month heatmap (600 px) with its colour legend below; cause share by airline, with a colour key below.
- **When delays build:** weekday x hour heatmap across the full width; under it, knock-on (two bars) and the warning-tool comparison.

## Colour

- Accent `#D9480F` (orange-red) always means "late". Neutrals: `#D0D0D0`, `#8C8C8C`; ink `#222222`, secondary ink `#555555`.
- Rates use one sequential ramp, light to dark: `#FFF4EC` -> `#F9C9A6` -> `#F08A4B` -> `#D9480F` -> `#8A2A04`.
- Delay causes, in this fixed order everywhere: Late aircraft `#D9480F`, Airline `#257DE0`, Air system `#00A887`, Weather `#6A4CE2`, Security `#8C8C8C`.
- Warning-tool chart: tool = accent, simple rule = grey.
- Highlighted text panels use the lightest ramp step `#FFF4EC`.

## Type

One family: Tableau Book / Tableau Semibold.

| Use | Size |
|---|---|
| Dashboard and Story title | 18 pt semibold |
| KPI values | 22 pt semibold (cause name 15 pt) |
| Chart titles | 12 pt semibold |
| Body text, story notes | 10-11 pt |
| Axis labels, legends, captions | 9-10 pt (never below 9 pt) |

## Rules

- Titles state the finding; subtitles state the measure, unit and scope.
- Every rate is a ratio of sums, computed by Tableau under the current filters:
  `SUM([delayed]) / SUM([measured])`, `SUM([cancelled]) / SUM([scheduled])`,
  `SUM([delayed_minutes]) / SUM([delayed])`, cause minutes / all recorded cause minutes.
- High-risk routes use the same route-size adjustment as the analysis:
  `(SUM(delayed) + k * p) / (SUM(measured) + k)`, with k and p read from `outputs/metrics.json`. A route
  must have about one flight a day in the current selection to be ranked.
- Six shared filters on every dashboard (airline, origin, destination, month, weekday, time of day). They apply
  to every chart built on the flights extract.
- Groups with fewer than 100 completed flights after filtering are hidden; the "How to use" note says so.
- The warning-tool chart cannot follow the filters (it is a fixed test result). Its title says "not filtered".
- Text that quotes a number (findings panel, story notes, captions) is generated from `outputs/metrics.json`
  and labelled "Full year 2015" or "Nov-Dec 2015".
- Guam and Saipan are left off the map only, so the map stays on the 50 states; they remain in every number.
- Tooltips in plain words; no raw field names.
- Dashboards and the Story are tabs; worksheet tabs are hidden.

## Known limits

- Click to filter: an airport on the map (Overview) or an airline in either chart (Airlines and causes) filters
  the rest of that dashboard, KPI tiles included. Clicking the same mark again clears it; each dashboard's side
  panel says how to reset. Clicks do not carry over to another dashboard; the six filter lists do.
- "Highest-risk flights" and "Tool vs simple rule" are fixed Nov-Dec 2015 test results and do not follow filters;
  both say so on the dashboard.
- The map opens on the 48 contiguous states; zoom out for Alaska, Hawaii and Puerto Rico.
- Desktop Tableau on a high-DPI screen draws text about 1.5 times larger relative to the layout; the layout was
  checked at that scale so it also fits at normal scale.
