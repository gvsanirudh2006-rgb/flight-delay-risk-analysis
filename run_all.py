"""Run the whole project, from the raw files to the dashboard, notebook and report.

    python run_all.py            reuse finished steps where their outputs already exist
    python run_all.py --force    redo every step from the raw data

The delay-risk models are frozen, because the Nov-Dec test has been used: --force scores the
flights again with the saved models and stops if the results do not repeat. To fit new models:
python -m src.model --retrain

Needs the three raw files in data/raw/ (see data/raw/README.md). Every number in the
README, report, model card and dashboards is read from what these steps save.
"""
import sys
import time

from src import analyse, charts, clean, config, data_dictionary, impact, model, model_card, notebook, readme, report, tableau_extracts
from tableau import build_workbook, validate


def step(name, fn, *args, **kwargs):
    start = time.time()
    print(f"\n=== {name}")
    out = fn(*args, **kwargs)
    print(f"=== {name}: done in {time.time() - start:.0f} s")
    return out


def main(force: bool) -> None:
    start = time.time()
    step("1/12 clean the raw data", clean.run, force=force)
    step("2/12 data dictionary", data_dictionary.build)
    step("3/12 analysis and hypothesis verdicts", analyse.run, force=force)
    step("4/12 delay-risk model (frozen: score again and check)", model.run, force=force)
    if force or not (config.OUTPUTS / "tables" / "high_risk_flights_test.csv").exists():
        step("5/12 score the Nov-Dec test flights", model.score_test_flights)
    else:
        print("\n=== 5/12 score the Nov-Dec test flights: cached")
    step("6/12 model card and business impact", lambda: (model_card.run(), impact.run()))
    step("7/12 charts", charts.run)
    step("8/12 Tableau extracts and workbook", lambda: (tableau_extracts.run(), build_workbook.build()))
    step("9/12 dashboard number check", validate.main)
    step("10/12 README", readme.run)
    step("11/12 notebook (runs in a clean kernel)", notebook.run)
    step("12/12 PDF report", report.run)
    print(f"\nAll steps finished in {(time.time() - start) / 60:.1f} min.")


if __name__ == "__main__":
    main(force="--force" in sys.argv[1:])
