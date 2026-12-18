"""Build NL_FlightDelays.ipynb and run it from a clean kernel.

The notebook is generated so that it can always be rebuilt and rerun in one step. Its
text quotes no results by hand: each finding is printed by a code cell that reads the
saved tables, or is calculated in the notebook from the cleaned flights.
"""
import re

import nbformat
from nbclient import NotebookClient
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook

from src import config

OUT = config.ROOT / "NL_FlightDelays.ipynb"
MAX_MB = 20

SETUP = '''
# Works on your own computer (run from the project folder) and in Google Colab.
import os, subprocess, sys
from pathlib import Path

REPO_URL = "%(repo)s"          # the public repository
IN_COLAB = "google.colab" in sys.modules

if IN_COLAB and not Path("src").exists():
    if not REPO_URL.startswith("http"):
        raise SystemExit("The public repository link is not filled in yet.")
    subprocess.run(["git", "clone", "--depth", "1", REPO_URL, "project"], check=True)
    os.chdir("project")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt"], check=True)

import warnings
warnings.filterwarnings("ignore", category=FutureWarning)

import duckdb
import pandas as pd
from IPython.display import Image, Markdown, display

from src import config, metrics

# The raw file is only needed to repeat the cleaning; everything below uses the cleaned data in the repository.
DOWNLOAD_RAW = False
if DOWNLOAD_RAW:
    import gdown
    gdown.download_folder(config.DATA_SOURCE_URL, output=str(config.DATA_RAW), quiet=True)

m = metrics.load()             # every saved number
TABLES, FIGURES = config.TABLES, config.FIGURES
pd.set_option("display.max_colwidth", 90)
con = duckdb.connect()
con.execute(f"""CREATE VIEW flights AS SELECT * FROM
    read_parquet('{config.CLEAN_PARQUET_DIR.relative_to(config.ROOT).as_posix()}/*/*.parquet', hive_partitioning = true)""")

def say(text):
    """Show a sentence whose numbers come from the saved results."""
    display(Markdown(text))

def show_chart(name):
    display(Image(filename=str(next(FIGURES.glob(f"{name}*.png"))), width=630))

print("Ready:", f"{con.execute('SELECT count(*) FROM flights').fetchall()[0][0]:,} flights")
'''


def cells() -> list:
    md, code = new_markdown_cell, lambda s: new_code_cell(s.strip("\n"))
    return [
        md("""# Flight delays and cancellations: what goes wrong, and can we see it coming?

A walk through the work in order: business context, data overview, analysis, approach, results and
recommendations. The longer code lives in `src/`; the key steps are repeated here in short form so the
work can be followed, and checked, inside this notebook alone."""),
        code(SETUP % {"repo": config.GITHUB_URL}),

        md("""## 1. Business context

A flight-tracking and trip-planning company hears more complaints about delays and cancellations than about
anything else. Travellers want a warning before they leave for the airport. Airline partners want to know
where problems build up.

**The problem in one sentence:** find which flights are most likely to arrive 15 or more minutes late, and why,
so travellers and airline partners can be warned before departure.

**Rules fixed before computing anything**

| Term | Rule |
|---|---|
| Delayed | Arrived 15 or more minutes late (exactly 15 counts) |
| Completed | Not cancelled |
| Diverted flights | Left out of the Delay Rate, because the file holds no arrival delay for them; reported as their own rate, with a check that includes them |
| Delay Rate | Delayed / (completed and not diverted) |
| Every rate | A ratio of sums, never an average of rates |"""),

        md("""## 2. Data overview

Three files: one row per scheduled flight, a list of airlines and a list of airports. The flights file is too
large for a spreadsheet, so it is read with DuckDB and stored as Parquet, one folder per month."""),
        code('''
con.sql("""
SELECT count(*) AS scheduled, count(DISTINCT AIRLINE) AS airlines, count(DISTINCT ORIGIN_AIRPORT) AS airports,
       min(FLIGHT_DATE) AS first_day, max(FLIGHT_DATE) AS last_day,
       count(*) FILTER (WHERE CANCELLED) AS cancelled, count(*) FILTER (WHERE DIVERTED) AS diverted
FROM flights""").df()
'''),
        md("""### Why are so many cells blank?

A blank can mean "does not apply" or "was not recorded". The share of blanks by flight status answers this:
a cancelled flight has no arrival time, and a flight that was not late has no delay cause."""),
        code('''
con.sql("""
SELECT CASE WHEN CANCELLED THEN 'Cancelled' WHEN DIVERTED THEN 'Diverted'
            WHEN ARRIVAL_DELAY >= 15 THEN 'Late 15+ min' ELSE 'Not late' END AS status,
       count(*) AS flights,
       round(100.0 * count(*) FILTER (WHERE ARRIVAL_DELAY IS NULL) / count(*), 1)       AS arrival_delay_blank_pct,
       round(100.0 * count(*) FILTER (WHERE LATE_AIRCRAFT_DELAY IS NULL) / count(*), 1) AS cause_blank_pct,
       round(100.0 * count(*) FILTER (WHERE CANCELLATION_REASON IS NULL) / count(*), 1) AS cancel_reason_blank_pct
FROM flights GROUP BY 1 ORDER BY 2 DESC""").df()
'''),
        md("""### The biggest problem: October's airport codes

In October the raw file stores airports as numbers instead of letter codes. Left alone, October would silently
vanish from every airport and route result. The numbers were matched back to letter codes using flights in
the neighbouring months, then checked against the official list of airport numbers (`src/airport_codes.py`)."""),
        code('''
con.sql("""
SELECT ORIGIN_CODE_RAW AS raw_code, ORIGIN_AIRPORT AS recovered_code, count(*) AS october_flights
FROM flights WHERE MONTH = 10 GROUP BY ALL ORDER BY 3 DESC LIMIT 5""").df()
'''),
        md("""### Cleaning log

Every problem, the fix, and the number before and after. Checks that found nothing wrong stay in the log,
because they show the data was tested."""),
        code('''
log = pd.read_csv(config.CLEANING_LOG_CSV)
print(len(log), "entries; columns:", ", ".join(log.columns))
log[[c for c in log.columns if c.lower() in ("id", "problem", "title", "rows_affected", "before", "after")]]
'''),

        md("""## 3. Analysis

Hypotheses were written down with fixed judging rules (`outputs/hypotheses.md`); the verdicts come at the end of
this section. An early draft dashboard of the same data had been seen by then, so they are not a blind test.

### The headline numbers"""),
        code('''
kpi = con.sql("""
SELECT 100.0 * count(*) FILTER (WHERE ARRIVAL_DELAY >= 15 AND NOT CANCELLED AND NOT DIVERTED)
             / count(*) FILTER (WHERE NOT CANCELLED AND NOT DIVERTED)                     AS delay_rate,
       100.0 * count(*) FILTER (WHERE CANCELLED) / count(*)                               AS cancellation_rate,
       avg(ARRIVAL_DELAY) FILTER (WHERE ARRIVAL_DELAY >= 15 AND NOT CANCELLED AND NOT DIVERTED) AS avg_delay_of_delayed,
       100.0 * count(*) FILTER (WHERE DIVERTED) / count(*)                                AS diversion_rate
FROM flights""").df()

saved = m["analysis"]["kpis"]        # the pipeline's own answer must agree with this short version
assert abs(kpi.delay_rate[0] - saved["delay_rate"]) < 1e-9
assert abs(kpi.cancellation_rate[0] - saved["cancel_rate"]) < 1e-9
kpi.round(2)
'''),
        md("### Airlines: they differ widely, and not only because of where they fly"),
        code('''
aa = m["analysis"]["airline_adjusted"]
show_chart("fig01"); show_chart("fig05")
say(f"The gap between the best and worst airline is **{aa['raw_gap_pp']:.0f} points**. Comparing airlines on the same "
    f"airports, hours and months, it is still **{aa['adjusted_gap_pp']:.0f} points**, so most of it belongs to the airlines themselves.")
'''),
        md("### Time: delays build through the day"),
        code('''
t = m["analysis"]["time"]
show_chart("fig02")
say(f"Evening departures (17:00 or later) were late **{t['evening_delay_rate']:.0f}%** of the time, against "
    f"**{t['early_morning_delay_rate']:.0f}%** before 08:00. The hour matters far more than the weekday.")
'''),
        md("### Causes: a late aircraft is the largest one"),
        code('''
cs = saved["cause_share"]
show_chart("fig06")
say("Share of recorded delay minutes: " + ", ".join(f"{k} **{v:.0f}%**" for k, v in sorted(cs.items(), key=lambda x: -x[1]))
    + ". The weather figure covers extreme weather only; milder weather is counted under air system.")
'''),
        md("""### Knock-on: following each aircraft through its day

Each flight is linked to the same aircraft's previous flight that day. This is the clearest explanation of why
delays build up."""),
        code('''
ko = m["analysis"]["knock_on"]
show_chart("fig08"); show_chart("fig09")
say(f"After a late previous departure, **{ko['p_dep_late_given_prev_late']:.0f}%** of flights left late, against "
    f"**{ko['p_dep_late_given_prev_on_time']:.0f}%** after an on-time one. With a late inbound aircraft and a turn under 45 "
    f"minutes, **{ko['turn_under45_prev_late_rate']:.0f}%** left late.")
say(f"Is it only bad days? Among flights leaving the same airport on the same day in the same hour, it was "
    f"**{ko['same_hour_rate_after_late']:.0f}%** against **{ko['same_hour_rate_after_on_time']:.0f}%** "
    f"({ko['same_hour_ratio']:.1f} times), so the pattern shrinks but stays.")
'''),
        md("### Routes and airports"),
        code('''
show_chart("fig11"); show_chart("fig12")
'''),
        md("### Can a late departure still arrive on time?"),
        code('''
con.sql("""
SELECT CASE WHEN DEPARTURE_DELAY >= 15 THEN 'Left 15+ min late' ELSE 'Left on time' END AS departure, count(*) AS flights,
       round(100.0 * count(*) FILTER (WHERE ARRIVAL_DELAY >= 15) / count(*), 1) AS arrived_late_pct
FROM flights WHERE NOT CANCELLED AND NOT DIVERTED GROUP BY 1 ORDER BY 3 DESC""").df()
'''),
        md("### Cancellations: mostly weather, mostly in winter"),
        code('''
show_chart("fig07")
'''),
        md("### Were the hypotheses right?"),
        code('''
verdicts = pd.read_csv(TABLES / "hypothesis_verdicts.csv")
print(verdicts.verdict.value_counts().to_string())
verdicts[["id", "topic", "verdict", "evidence"]]
'''),

        md("""## 4. Approach: a tool that gives each flight a chance of being late

**Only facts known at booking are used:** airline, flight number, airports, date, scheduled times and distance.
Past delay rates come from the training months only. Automated tests fail if any after-departure column is used.

**The test is a time split**, because that is how the tool would be used: learn from January to August, choose
settings on September and October, then test once on November and December. Shuffling flights at random would
look better but would let the tool learn from the very days it is tested on."""),
        code('''
pd.read_csv(TABLES / "model_comparison.csv")[["model", "auc", "avg_precision", "brier"]].round(3)
'''),
        code('''
mm = m["model"]
show_chart("fig13")
say(f"**In plain words:** warning on {mm['flagged_share_pct']:.0f}% of flights, the tool catches **{mm['caught_per_100_delayed']:.0f} of "
    f"every 100 delayed flights**. A simple rule (the airline's past delay rate at that hour) warning on the same number "
    f"catches {mm['rule3_caught_per_100_delayed_same_count']:.0f}. Of every 100 warnings, **{mm['false_alarms_per_100_warnings']:.0f} are false alarms**.")
'''),
        md("### Are the percentages honest?"),
        code('''
show_chart("fig14")
say("The ranking holds, but November and December ran later than the tool expected, so its percentages read low. "
    "It needs recalibrating each season.")
'''),
        md("### Try it: the chance that one flight is late"),
        code('''
example = subprocess.run([sys.executable, "predict.py", "--airline", "DL", "--origin", "ATL", "--destination", "LGA",
                          "--date", "2015-12-18", "--dep", "1830"], capture_output=True, text=True, encoding="utf-8",
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"})
print(example.stdout or example.stderr)
'''),
        md("""### A stronger version for the day of travel

Two hours before departure the company could also know whether the inbound aircraft is running late."""),
        code('''
say(f"That one extra fact lifts the AUC (0.5 = guessing, 1 = perfect) from **{mm['test']['auc']:.2f}** to "
    f"**{mm['model_b']['auc']:.2f}**. It needs live data, so it is kept separate from the booking-time tool.")
'''),

        md("## 5. Results and recommendations\n\n### What it could mean"),
        code('''
imp = m["impact"]; src = imp["passengers_source"]; pax = imp["passengers_per_flight"]
say(f"""Catching {mm['caught_per_100_delayed']:.0f}% of delayed flights before departure would give early warning on about
**{imp['warned_delayed_flights_per_month']:,.0f} delayed flights a month**: about **{imp['passengers_warned_per_month_central']/1e6:.1f} million
passengers** at {pax['central']} per flight ({imp['passengers_warned_per_month_low']/1e6:.1f} to {imp['passengers_warned_per_month_high']/1e6:.1f} million at {pax['low']} to {pax['high']}).

The {pax['central']} is our own calculation from [{src['title']}]({src['url']}): {src['domestic_passengers_millions']:,.1f} million domestic
passengers / ({src['all_flights_thousands']:,.1f} - {src['international_flights_thousands']:,.1f}) thousand domestic flights = {imp['passengers_per_flight_calculated']:.1f}.
It covers all US airlines, not only the {m['data']['airlines']} here. {pax['low']} and {pax['high']} are assumptions.""")
'''),
        md("### What someone should do"),
        code('''
from src.readme import actions_markdown
say(actions_markdown(m))
'''),
        md("""### Limits

- One year (2015); airlines and networks have changed since.
- The booking-time tool ranks risk. Most of its warnings are false alarms, so it should inform, not decide.
- Delay causes are reported by the airlines, and only for late flights.
- The patterns are links in the records, not proof that changing one thing would remove the delay."""),
        md(f"### The dashboard\n\nThe same measures, with filters and a five-point story: {config.TABLEAU_URL}"),
    ]


def clean_metadata(nb) -> None:
    """Keep only neutral metadata: no machine names, paths or run times."""
    nb.metadata = {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
                   "language_info": {"name": "python"}}
    for cell in nb.cells:
        cell.metadata = {}


def run() -> None:
    nb = new_notebook(cells=cells())
    for i, cell in enumerate(nb.cells):
        cell["id"] = f"cell-{i:02d}"          # fixed ids, so a rebuild does not change the file for no reason
    clean_metadata(nb)
    NotebookClient(nb, timeout=900, kernel_name="python3", resources={"metadata": {"path": str(config.ROOT)}}).execute()
    clean_metadata(nb)
    text = nbformat.writes(nb)
    problems = [w for w in ("stderr", "Traceback") if f'"name": "{w}"' in text or f'"{w}' in text]
    if re.search(r"[A-Za-z]:(\\\\|/)+Users|/home/|/Users/", text):
        problems.append("a personal folder path")
    if problems:
        raise SystemExit(f"[notebook] outputs contain: {', '.join(problems)}")
    OUT.write_text(text, encoding="utf-8", newline="\n")
    size = OUT.stat().st_size / 1e6
    if size > MAX_MB:
        raise SystemExit(f"[notebook] {size:.1f} MB is over the {MAX_MB} MB limit")
    print(f"[notebook] {OUT.name}: {len(nb.cells)} cells ran with no errors, {size:.1f} MB")


if __name__ == "__main__":
    run()
