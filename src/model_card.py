"""Write models/MODEL_CARD.md: a one-page summary of the delay-risk tool.

Every number is read from outputs/metrics.json and outputs/tables; none is typed in.
"""
import pandas as pd

from src import config, features, metrics


def _p(x, d=0):
    return f"{x:.{d}f}%"


def build() -> str:
    allm = metrics.load()
    k = allm["analysis"]["kpis"]
    n_airlines = len(pd.read_csv(config.TABLES / "airline_kpis.csv"))
    m, bands = allm["model"], allm.get("model_bands", {})
    t = m["test"]
    checks = m["split_checks"]
    seg = pd.read_csv(config.TABLES / "model_segments_test.csv")
    air = seg[seg.dimension == "AIRLINE"].sort_values("auc")
    blocks = seg[seg.dimension == "time_block"].sort_values("auc")
    gap = 100 * (m["test_actual_rate"] - m["valid_mean_risk"])
    band_line = "; ".join(f"{b} {_p(v['actual_delay_rate_pct'])} late" for b, v in
                          sorted(bands.items(), key=lambda kv: ["Low", "Medium", "High"].index(kv[0])))
    return f"""# Model card: flight delay-risk tool (Model A, booking time)

**What it does.** Gives the chance that a US domestic flight arrives 15 or more minutes late,
using only facts in the published schedule: airline, flight number, airports, date, scheduled
times, distance. It says "higher than usual risk of delay", never "your flight will be late".
Run it with `python predict.py` (one flight or a CSV).

**Who it is for.** A product team showing travellers a risk hint at booking time, and
operations staff looking for flights that are often late. Not for compensation, crew or
safety decisions, and not for individual-flight guarantees.

**Data.** 2015 US DOT on-time records ({k['scheduled'] / 1e6:.1f} million scheduled flights, {n_airlines} airlines).
Training: Jan-Aug ({m['train_rows']:,} completed, non-diverted flights). Choices and
calibration: Sep-Oct ({m['valid_rows']:,}). Test, used once: Nov-Dec ({m['test_rows']:,}).
Cancelled and diverted flights are excluded (no arrival delay).

**Inputs.** {', '.join(features.MODEL_A_INPUTS)}. Past delay rates (airline, airports, route,
hour, flight number and their pairs) come from training months only, out-of-fold by week,
smoothed toward the average with {features.SMOOTHING} pseudo-flights. Departure delay, taxi
times, tail number and anything else known only on the day are forbidden; `tests/test_leakage.py`
fails if one is used.

**Model.** {m['chosen_model']}, kept because LightGBM's gain on Sep-Oct was below 0.01 AUC
({m['valid_auc_logit']:.3f} vs {m['valid_auc_lightgbm']:.3f}). Isotonic calibration fitted on Sep-Oct.

**Results on Nov-Dec (never used for tuning).**

| Measure | Tool | All on time | Hour rule | Airline x hour rule |
|---|---|---|---|---|
| AUC | {t['auc']:.3f} | 0.500 | {m['rule2_auc']:.3f} | {m['rule3_auc']:.3f} |
| Average precision | {t['avg_precision']:.3f} | {m['test_actual_rate']:.3f} | | |
| Brier score | {t['brier']:.3f} | {m['test_actual_rate']:.3f} | | |

Warning level: the riskiest {int(100 * 0.20)}% of Sep-Oct flights (risk {_p(100 * m['threshold'], 1)} or more);
it flagged {_p(m['flagged_share_pct'])} of Nov-Dec flights.
**Of every 100 truly delayed flights the tool warned about {m['caught_per_100_delayed']:.0f}; of every 100
warnings {m['false_alarms_per_100_warnings']:.0f} were false alarms; the simple rule warning on the same
number caught {m['rule3_caught_per_100_delayed_same_count']:.0f}.** Bands on recurring Nov-Dec flights: {band_line}.

**Honesty checks.** LightGBM on 1 million training flights each time, three ways of holding data out (AUC):
time split {checks['Time split: train Jan-Aug, test Nov-Dec']:.3f}; whole weeks
{checks['Whole weeks held out (every 6th week)']:.3f}; random flights
{checks['Random 20% of flights held out']:.3f}. The random split looks best only because
it lets the model learn from the same days it is tested on; it is not the headline.

**Known limits.**
- Weak signal: most delay comes from the day's weather and knock-on delays, which no schedule shows.
- Level drift: Nov-Dec flights were {gap:.0f} points later than the Sep-Oct calibration expected. The
  ranking held, but the percentages read low in a bad season (`outputs/figures/fig14_model_calibration.png`).
- Uneven by airline: AUC ranges from {air.auc.min():.2f} ({air.group.iloc[0]}) to {air.auc.max():.2f}
  ({air.group.iloc[-1]}); by time of day from {blocks.auc.min():.2f} to {blocks.auc.max():.2f}.
- One year (2015), US domestic only; routes and airlines change. New routes fall back to the average.
- Most warnings are false alarms. Use it to rank and inform, not to act alone.

**Day-of-travel version (Model B).** Adds the aircraft's previous flight as known two hours
before departure. AUC {m['model_b']['auc']:.3f} on Nov-Dec. It needs live data, so it is a
separate model and not part of `predict.py`.
"""


def run():
    path = config.MODELS / "MODEL_CARD.md"
    path.write_text(build(), encoding="utf-8")
    print(f"[model card] {path.relative_to(config.ROOT)}")


if __name__ == "__main__":
    run()
