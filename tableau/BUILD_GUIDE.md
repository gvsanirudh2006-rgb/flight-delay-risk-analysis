# Tableau workbook: build, check, publish

The workbook `tableau/flight_delays_2015.twbx` is generated in code. Nothing in
it is edited by hand, so anyone can rebuild it and get the same file contents.

## 1. Rebuild

From the repository root, with the project's Python environment active:

```
python -m src.tableau_extracts     # writes tableau/data/*.hyper, *.csv and flights_summary.csv.zip
python -m tableau.build_workbook   # writes tableau/flight_delays_2015.twbx (and the plain .twb)
python -m tableau.validate         # writes tableau/validation.csv
```

`run_all.py` runs these steps after the analysis and the model. The extracts are
built from `data/processed/` (cleaned flights), `data/interim/chains.parquet`
(aircraft rotations) and `outputs/metrics.json`.

## 2. What is in the workbook

- Data: `Data/flights_summary.hyper` (flights grouped by airline, origin, destination, month, weekday
  and hour, holding counts and minute totals only) and `Data/lookups.hyper` (model results).
- Dashboards: Overview, Airlines and causes, When delays build. Each is 1200 x 800 px with six shared filters.
- Story: 5 points (problem, cause, spread, warning, action).
- Layout, colours and rules: see `DESIGN.md`.

## 3. Check it

1. Open the `.twbx` in Tableau Public (desktop). It must open with no error dialog.
2. Look at each dashboard tab and each Story point: no cut-off text, no "###", no scroll bars inside tiles.
3. Pick a value in a filter (for example Airline = Hawaiian): the KPI tiles, map, routes, heatmaps and
   knock-on chart change; the warning-tool chart does not (its title says "not filtered").
4. Compare with `validation.csv`. Each "expected" value there is computed independently from the extract
   or from `outputs/metrics.json`. The "shown_in_tableau" column was read from the desktop app on the
   date in `checked_on`.
5. `tests/test_tableau_extracts.py` checks that the extract totals equal the cleaned data and that
   rates rebuilt from its sums equal the reported rates.

## 4. Publish to Tableau Public (done by the project owner)

Saving to Tableau Public puts the workbook on a public website. The owner signs in;
no password or token is stored anywhere in this project.

1. Open `flight_delays_2015.twbx` in Tableau Public (desktop).
2. File > Save to Tableau Public As... and sign in when asked.
3. Name it "Flight delays 2015" and save.
4. In the browser page that opens: on the viz's settings, confirm that "Show viz on profile" is set
   the way you want, that downloads are allowed or not as you prefer, and that the account's display
   name shows nothing you want kept private.
5. Copy the viz URL into the README.

## 5. Remove it from Tableau Public

Sign in at public.tableau.com, open your profile, open the viz, and use its
settings menu to delete it (menu names can change; check on the site). The link stops working once it is deleted.

## Known limits

- Desktop Tableau on a high-DPI screen draws text larger relative to the layout. The layout was checked at
  that scale; on the website the dashboards scale to the browser window.
- Click an airport on the Overview map, or an airline on "Airlines and causes", to filter that dashboard; click it again to clear.
