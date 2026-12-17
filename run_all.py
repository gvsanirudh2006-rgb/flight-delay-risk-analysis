"""Run the whole project, from the raw files to the Tableau workbook.

    python run_all.py            reuse finished steps where their outputs already exist
    python run_all.py --force    redo every step from the raw data (about 20-30 minutes)

Needs the three raw files in data/raw/ (see data/raw/README.md). Every number in the
README, report, model card and dashboards is read from what these steps save.
"""
import sys
import time

from src import analyse, charts, clean, config, data_dictionary, impact, model, model_card, tableau_extracts
from tableau import build_workbook, validate


def step(name, fn, *args, **kwargs):
    start = time.time()
    print(f"\n=== {name}")
    out = fn(*args, **kwargs)
    print(f"=== {name}: done in {time.time() - start:.0f} s")
    return out


def main(force: bool) -> None:
    start = time.time()
    step("1/9 clean the raw data", clean.run, force=force)
    step("2/9 data dictionary", data_dictionary.build)
    step("3/9 analysis and hypothesis verdicts", analyse.run, force=force)
    step("4/9 delay-risk model (train, choose, calibrate, test)", model.run, force=force)
    if force or not (config.OUTPUTS / "tables" / "high_risk_flights_test.csv").exists():
        step("5/9 score the Nov-Dec test flights", model.score_test_flights)
    else:
        print("\n=== 5/9 score the Nov-Dec test flights: cached")
    step("6/9 model card and business impact", lambda: (model_card.run(), impact.run()))
    step("7/9 charts", charts.run)
    step("8/9 Tableau extracts and workbook", lambda: (tableau_extracts.run(), build_workbook.build()))
    step("9/9 dashboard number check", validate.main)
    print(f"\nAll steps finished in {(time.time() - start) / 60:.1f} min.")


if __name__ == "__main__":
    main(force="--force" in sys.argv[1:])
