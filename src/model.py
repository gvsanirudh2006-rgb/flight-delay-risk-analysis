"""Train and test the delay-risk tool honestly.

Target: will a completed, non-diverted flight arrive 15+ minutes late?
(Cancelled and diverted flights have no arrival delay, so the tool says
nothing about them; this limit is stated in the model card.)

Design
- Time split: train Jan-Aug; choose settings, calibration and the warning
  threshold on Sep-Oct; test ONCE on Nov-Dec.
- Baselines: (1) every flight on time, (2) past delay rate for the hour,
  (3) past delay rate for the airline and hour.
- Models: logistic regression, then LightGBM; the simpler one is kept unless
  LightGBM gains at least 0.01 AUC on Sep-Oct.
- Second check: hold out whole weeks across the year (month allowed).
- Random split, only to show it flatters the model (same-day weather leaks).
- Model B (day-of-travel update) is trained and reported separately.

The test months have been used, so both models are frozen. A normal rerun loads
models/*.joblib, scores the flights again from the cleaned data and stops if the
headline results are not reproduced. `python -m src.model --retrain` fits new models.
"""
import time

import gc

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from scipy import sparse

from src import clean, config, features, load, metrics
from src.estimators import LogitModel

T = config.TABLES
TRAIN = f"MONTH IN ({', '.join(map(str, config.TRAIN_MONTHS))})"
FEATURES_A = features.NUMERIC_A
FEATURES_B = features.NUMERIC_A + features.MODEL_B_EXTRA
LGB_PARAMS = dict(objective="binary", learning_rate=0.05, num_leaves=63, min_child_samples=200,
                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
                  n_estimators=2000, random_state=config.RANDOM_SEED, verbose=-1, n_jobs=-1)
FLAG_SHARES = [0.05, 0.10, 0.20, 0.30]
# The warning level: the risk above which this share of Sep-Oct flights sits.
# (Maximising F1 instead flags about half of all flights: no use as a warning.)
WARNING_SHARE = 0.20


# ---------------------------------------------------------------- helpers
def scores(y, p) -> dict:
    """ROC-AUC, average precision and Brier score."""
    return {"auc": roc_auc_score(y, p), "avg_precision": average_precision_score(y, p),
            "brier": brier_score_loss(y, np.clip(p, 0, 1)), "n": int(len(y)), "positive_rate": float(np.mean(y))}


def fit_lgb(X, y, Xv, yv, feature_names, n_estimators=None):
    """LightGBM with early stopping on the validation months (or a fixed size)."""
    params = dict(LGB_PARAMS)
    if n_estimators:
        params["n_estimators"] = n_estimators
        model = lgb.LGBMClassifier(**params)
        model.fit(X, y, feature_name=feature_names)
        return model
    model = lgb.LGBMClassifier(**params)
    model.fit(X, y, eval_X=(Xv,), eval_y=(yv,), eval_metric="auc", feature_name=feature_names,
              callbacks=[lgb.early_stopping(100, verbose=False)])
    return model


def warning_table(y_valid, p_valid, y_test, p_test, rule_test, threshold_main):
    """Results at several warning levels: thresholds set on Sep-Oct, applied to Nov-Dec."""
    rows = []
    levels = [(f"Flag top {int(s * 100)}% (set on Sep-Oct)", np.quantile(p_valid, 1 - s)) for s in FLAG_SHARES]
    levels.append((f"Chosen warning level (top {int(WARNING_SHARE * 100)}% of Sep-Oct risk)", threshold_main))
    for name, thr in levels:
        flag = p_test >= thr
        k = int(flag.sum())
        tp = int((flag & (y_test == 1)).sum())
        # the airline-and-hour rule, warning on the same number of flights
        rule_flag = np.zeros(len(rule_test), bool)
        if k:
            rule_flag[np.argsort(-rule_test, kind="stable")[:k]] = True
        rule_tp = int((rule_flag & (y_test == 1)).sum())
        rows.append({
            "level": name, "threshold": thr, "flagged_share_pct": 100 * k / len(y_test), "flagged": k,
            "caught_pct": 100 * tp / max(y_test.sum(), 1), "precision_pct": 100 * tp / max(k, 1),
            "false_alarm_pct": 100 * (k - tp) / max(k, 1),
            "rule_airline_hour_caught_pct": 100 * rule_tp / max(y_test.sum(), 1),
            "rule_airline_hour_precision_pct": 100 * rule_tp / max(k, 1),
        })
    return pd.DataFrame(rows)


def best_f1_threshold(y, p):
    """Threshold maximising F1 on the validation months."""
    grid = np.quantile(p, np.linspace(0.5, 0.97, 95))
    best, best_thr = -1, grid[0]
    for thr in grid:
        flag = p >= thr
        tp = (flag & (y == 1)).sum()
        f1 = 2 * tp / (flag.sum() + y.sum())
        if f1 > best:
            best, best_thr = f1, thr
    return float(best_thr), float(best)


def test_tables(df, te, p_te, yt) -> None:
    """Calibration and performance by group on the test months."""
    bins = pd.qcut(p_te, 10, duplicates="drop")
    calib = pd.DataFrame({"p": p_te, "y": yt}).groupby(bins, observed=True).agg(
        mean_predicted=("p", "mean"), actual_rate=("y", "mean"), flights=("y", "size")).reset_index(drop=True)
    calib.to_csv(T / "model_calibration_test.csv", index=False)

    # performance by airline, airport size and time block (test months)
    seg = df.loc[te, ["AIRLINE", "ORIGIN_AIRPORT", "dep_hour"]].copy()
    seg["p"], seg["y"] = p_te, yt
    ap = pd.read_csv(T / "airport_kpis.csv")[["airport", "size_group"]]
    seg = seg.merge(ap, left_on="ORIGIN_AIRPORT", right_on="airport", how="left")
    seg["time_block"] = pd.cut(seg.dep_hour, [-1, 5, 11, 16, 20, 23],
                               labels=[b[2] for b in config.TIME_BLOCKS]).astype(str)
    seg_rows = []
    for dim in ["AIRLINE", "size_group", "time_block"]:
        for key, g in seg.groupby(dim, observed=True):
            if g.y.nunique() < 2 or len(g) < 1000:
                continue
            seg_rows.append({"dimension": dim, "group": str(key), "flights": len(g), "auc": roc_auc_score(g.y, g.p),
                             "mean_predicted_pct": 100 * g.p.mean(), "actual_rate_pct": 100 * g.y.mean()})
    segments = pd.DataFrame(seg_rows)
    segments.to_csv(T / "model_segments_test.csv", index=False)


def rerun_frozen(saved: dict) -> dict:
    """Score Sep-Dec again with the saved models, without fitting anything, and check the results repeat.

    Figures that need training (the LightGBM comparison, the three test designs) keep their
    saved values from the one training run; everything else is recomputed.
    """
    start = time.time()
    art = joblib.load(config.MODELS / "model_a.joblib")
    con = load.connect()
    clean.register_clean(con)
    features.register_base(con)
    df, _ = build_frame(con, TRAIN)
    df = df[~df.MONTH.isin(config.TRAIN_MONTHS)].reset_index(drop=True)
    gc.collect()
    va, te = df.MONTH.isin(config.VALID_MONTHS).values, df.MONTH.isin(config.TEST_MONTHS).values
    y, yt = df.y.values, df.y.values[te]
    p_raw_te = art["model"].predict_proba(df[te])
    p_va = art["calibrator"].predict(art["model"].predict_proba(df[va]))
    p_te = art["calibrator"].predict(p_raw_te)
    rule_hour, rule_airline_hour = df.loc[te, "te_hour"].values, df.loc[te, "te_airline_hour"].values

    comparison = pd.read_csv(T / "model_comparison.csv").set_index("model")
    for name, p in [("Rule 2: past delay rate for the hour", rule_hour),
                    ("Rule 3: past delay rate for airline and hour", rule_airline_hour),
                    ("Logistic regression", p_raw_te),
                    (f"Model A (chosen: {art['kind']}, calibrated)", p_te)]:
        for k, v in scores(yt, p).items():
            comparison.loc[name, k] = v
    comparison.reset_index().to_csv(T / "model_comparison.csv", index=False)
    levels = warning_table(y[va], p_va, yt, p_te, rule_airline_hour, art["threshold"])
    levels.to_csv(T / "model_results_by_level.csv", index=False)
    test_tables(df, te, p_te, yt)

    b = joblib.load(config.MODELS / "model_b.joblib")
    fb = df.loc[te, ["ROW_ID", *FEATURES_A]].merge(features.model_b_features(con), on="ROW_ID", how="left")
    fb[features.MODEL_B_EXTRA] = fb[features.MODEL_B_EXTRA].astype("float32")
    p_b = b["calibrator"].predict(b["model"].predict_proba(fb[b["features"]])[:, 1])
    out_b = scores(yt, p_b)
    out_b.update({f"share_{k}": float(100 * fb[k].mean())
                  for k in ["prev_status_none", "prev_status_departed", "prev_status_not_yet"]})
    pd.DataFrame([out_b]).to_csv(T / "model_b_results.csv", index=False)

    level = levels[levels.level.str.startswith("Chosen")].iloc[0]
    m = {**saved, "test": scores(yt, p_te), "model_b": out_b,
         "rule2_auc": roc_auc_score(yt, rule_hour), "rule3_auc": roc_auc_score(yt, rule_airline_hour),
         "caught_per_100_delayed": level.caught_pct, "false_alarms_per_100_warnings": level.false_alarm_pct,
         "rule3_caught_per_100_delayed_same_count": level.rule_airline_hour_caught_pct,
         "flagged_share_pct": level.flagged_share_pct, "precision_pct": level.precision_pct}
    for name, old, new in [("Model A AUC", saved["test"]["auc"], m["test"]["auc"]),
                           ("Model A caught per 100", saved["caught_per_100_delayed"], m["caught_per_100_delayed"]),
                           ("Model B AUC", saved["model_b"]["auc"], out_b["auc"]),
                           ("threshold", saved["threshold"], art["threshold"])]:
        print(f"[model] frozen rerun, {name}: saved {old:.6f}, now {new:.6f}")
        if not np.isclose(old, new, rtol=1e-6):
            raise RuntimeError(f"The frozen model did not reproduce its saved {name}: {old} vs {new}")
    metrics.update("model", m)
    print(f"[model] frozen models reproduced in {time.time() - start:.0f}s (nothing was retrained)")
    return m


# ---------------------------------------------------------------- main
def build_frame(con, train_where: str) -> tuple[pd.DataFrame, dict]:
    sched = features.schedule_features(con)
    te, lookups = features.target_encodings(con, train_where)
    df = sched.merge(te, on="ROW_ID")
    df["AIRLINE"] = df["AIRLINE"].astype("category")
    for c in features.NUMERIC_A:
        df[c] = df[c].astype("float32")
    return df, lookups


def run(sample_rows: int | None = None, force: bool = False, retrain: bool = False) -> dict:
    """Test the frozen tool again, or (retrain, or no saved model) train, choose, calibrate and test a new one."""
    if not force and not retrain and "model" in metrics.load() and (config.MODELS / "model_a.joblib").exists() and not sample_rows:
        print("[model] cached")
        return metrics.load()["model"]
    saved = metrics.load().get("model")
    files = [config.MODELS / "model_a.joblib", config.MODELS / "model_b.joblib", T / "model_comparison.csv"]
    frozen = not retrain and not sample_rows and saved is not None and all(f.exists() for f in files)
    if frozen:
        return rerun_frozen(saved)
    start = time.time()
    config.MODELS.mkdir(parents=True, exist_ok=True)
    con = load.connect()
    clean.register_clean(con)
    features.register_base(con, sample_rows)
    df, lookups = build_frame(con, TRAIN)
    print(f"[model] features for {len(df):,} flights in {time.time() - start:.0f}s")

    tr = df.MONTH.isin(config.TRAIN_MONTHS).values
    va = df.MONTH.isin(config.VALID_MONTHS).values
    te = df.MONTH.isin(config.TEST_MONTHS).values
    y = df.y.values
    Xa = df[FEATURES_A]

    # ---- models, chosen on Sep-Oct
    logit = LogitModel(FEATURES_A).fit(df[tr], y[tr])
    p_logit_va = logit.predict_proba(df[va])
    gbm = fit_lgb(Xa[tr], y[tr], Xa[va], y[va], FEATURES_A)
    p_gbm_va = gbm.predict_proba(Xa[va])[:, 1]
    auc_logit_va, auc_gbm_va = roc_auc_score(y[va], p_logit_va), roc_auc_score(y[va], p_gbm_va)
    use_gbm = auc_gbm_va - auc_logit_va >= 0.01
    chosen = "LightGBM" if use_gbm else "Logistic regression"
    print(f"[model] valid AUC logit {auc_logit_va:.4f}, LightGBM {auc_gbm_va:.4f} -> {chosen}")

    def predict_raw(frame):
        return gbm.predict_proba(frame[FEATURES_A])[:, 1] if use_gbm else logit.predict_proba(frame)

    p_va_raw = p_gbm_va if use_gbm else p_logit_va
    calibrator = IsotonicRegression(out_of_bounds="clip").fit(p_va_raw, y[va])
    p_va = calibrator.predict(p_va_raw)
    threshold = float(np.quantile(p_va, 1 - WARNING_SHARE))
    _, f1_valid = best_f1_threshold(y[va], p_va)
    avg_rate_train = float(y[tr].mean())

    # ---- the single test on Nov-Dec
    p_te = calibrator.predict(predict_raw(df[te]))
    rule_hour = df.loc[te, "te_hour"].values
    rule_airline_hour = df.loc[te, "te_airline_hour"].values
    p_logit_te = logit.predict_proba(df[te])
    p_gbm_te = gbm.predict_proba(Xa[te])[:, 1]
    yt = y[te]
    comparison = pd.DataFrame([
        {"model": "Rule 1: every flight on time", **scores(yt, np.zeros(len(yt))), "accuracy": float(1 - yt.mean())},
        {"model": "Rule 2: past delay rate for the hour", **scores(yt, rule_hour)},
        {"model": "Rule 3: past delay rate for airline and hour", **scores(yt, rule_airline_hour)},
        {"model": "Logistic regression", **scores(yt, p_logit_te)},
        {"model": "LightGBM", **scores(yt, p_gbm_te)},
        {"model": f"Model A (chosen: {chosen}, calibrated)", **scores(yt, p_te)},
    ])
    comparison.to_csv(T / "model_comparison.csv", index=False)
    levels = warning_table(y[va], p_va, yt, p_te, rule_airline_hour, threshold)
    levels.to_csv(T / "model_results_by_level.csv", index=False)

    test_tables(df, te, p_te, yt)

    importance = pd.DataFrame({"feature": FEATURES_A, "gain": gbm.booster_.feature_importance("gain")})
    importance["gain_share_pct"] = 100 * importance.gain / importance.gain.sum()
    importance.sort_values("gain", ascending=False).to_csv(T / "model_feature_importance.csv", index=False)
    print(f"[model] main test done in {time.time() - start:.0f}s")

    # ---- Model B, separately
    b = model_b(con, df, tr, va, te)
    del df, Xa
    gc.collect()

    # ---- second checks (equal training size, month allowed where it can be learned)
    checks = honesty_checks(con, gbm.best_iteration_ or LGB_PARAMS["n_estimators"])
    checks.to_csv(T / "model_split_checks.csv", index=False)

    main_level = levels[levels.level.str.startswith("Chosen")].iloc[0]
    m = {
        "chosen_model": chosen, "valid_auc_logit": auc_logit_va, "valid_auc_lightgbm": auc_gbm_va,
        "lightgbm_trees": int(gbm.best_iteration_ or 0),
        "test": scores(yt, p_te), "train_rows": int(tr.sum()), "valid_rows": int(va.sum()), "test_rows": int(te.sum()),
        "rule1_accuracy": float(1 - yt.mean()), "rule1_auc": 0.5,
        "rule2_auc": roc_auc_score(yt, rule_hour), "rule3_auc": roc_auc_score(yt, rule_airline_hour),
        "threshold": threshold, "valid_f1_at_threshold": f1_valid, "avg_rate_train": avg_rate_train,
        "test_actual_rate": float(yt.mean()),
        "caught_per_100_delayed": main_level.caught_pct,
        "false_alarms_per_100_warnings": main_level.false_alarm_pct,
        "rule3_caught_per_100_delayed_same_count": main_level.rule_airline_hour_caught_pct,
        "flagged_share_pct": main_level.flagged_share_pct,
        "precision_pct": main_level.precision_pct,
        "split_checks": checks.set_index("design").auc.to_dict(),
        "model_b": b,
        "top_features": importance.sort_values("gain", ascending=False).feature.head(5).tolist(),
        "sample_rows": sample_rows,
    }

    if not sample_rows:
        m["valid_mean_risk"] = float(p_va.mean())
        m["valid_median_risk"] = float(np.median(p_va))
        save_artifacts(con, gbm if use_gbm else logit, chosen, calibrator, lookups, threshold, avg_rate_train, m)
        metrics.update("model", m)
    print(f"[model] done in {time.time() - start:.0f}s")
    return m


def honesty_checks(con, n_trees: int) -> pd.DataFrame:
    """Compare three test designs with the same training size (1M flights).

    - time split (Nov-Dec unseen; no month feature)
    - whole weeks held out across the year (month allowed)
    - random rows held out (month allowed): flatters the model, because
      flights on the same day share weather and the past rates see that day.
    """
    designs = {
        "Time split: train Jan-Aug, test Nov-Dec": (
            TRAIN, lambda d: d.MONTH.isin(config.TRAIN_MONTHS), lambda d: d.MONTH.isin(config.TEST_MONTHS), False),
        "Whole weeks held out (every 6th week)": (
            "iso_week % 6 <> 0", lambda d: d.iso_week % 6 != 0, lambda d: d.iso_week % 6 == 0, True),
        "Random 20% of flights held out": (
            "rnd_bucket >= 20", lambda d: d.rnd_bucket >= 20, lambda d: d.rnd_bucket < 20, True),
    }
    rows = []
    rng = np.random.default_rng(config.RANDOM_SEED)
    for name, (train_where, train_mask, test_mask, use_month) in designs.items():
        df, _ = build_frame(con, train_where)
        feats = FEATURES_A + (["MONTH"] if use_month else [])
        tr, tst = train_mask(df).values, test_mask(df).values
        idx = np.flatnonzero(tr)
        idx = np.sort(rng.choice(idx, size=min(1_000_000, len(idx)), replace=False))
        model = fit_lgb(df[feats].iloc[idx], df.y.values[idx], None, None, feats, n_estimators=n_trees)
        p = model.predict_proba(df.loc[tst, feats])[:, 1]
        rows.append({"design": name, "auc": roc_auc_score(df.y.values[tst], p), "test_flights": int(tst.sum()),
                     "train_flights_used": len(idx), "month_feature": use_month})
        print(f"[model] check '{name}': AUC {rows[-1]['auc']:.4f}")
        del df
        gc.collect()
    return pd.DataFrame(rows)


def model_b(con, df, tr, va, te) -> dict:
    """Day-of-travel update: add the previous flight's status 2 hours before departure."""
    fb = features.model_b_features(con)
    d = df[["ROW_ID"]].merge(fb, on="ROW_ID", how="left")
    X = pd.concat([df[FEATURES_A].reset_index(drop=True), d[features.MODEL_B_EXTRA].astype("float32")], axis=1)
    y = df.y.values
    model = fit_lgb(X[tr], y[tr], X[va], y[va], FEATURES_B)
    cal = IsotonicRegression(out_of_bounds="clip").fit(model.predict_proba(X[va])[:, 1], y[va])
    p = cal.predict(model.predict_proba(X[te])[:, 1])
    out = scores(y[te], p)
    status = d.loc[te, ["prev_status_none", "prev_status_departed", "prev_status_not_yet"]].mean() * 100
    out.update({f"share_{k}": float(v) for k, v in status.items()})
    pd.DataFrame([out]).to_csv(T / "model_b_results.csv", index=False)
    joblib.dump({"model": model, "calibrator": cal, "features": FEATURES_B,
                 "cutoff_minutes": config.MODEL_B_CUTOFF_MIN}, config.MODELS / "model_b.joblib", compress=3)
    print(f"[model] Model B test AUC {out['auc']:.4f}")
    return out


def save_artifacts(con, model, chosen, calibrator, lookups, threshold, avg_rate, m):
    """Everything predict.py needs, from the training period only."""
    vol_origin = con.execute("SELECT * FROM vol_origin").df()
    vol_dest = con.execute("SELECT * FROM vol_dest").df()
    vol_daily = con.execute("SELECT * FROM vol_daily").df()
    routes = con.execute(f"""SELECT ORIGIN_AIRPORT, DESTINATION_AIRPORT, median(DISTANCE) AS distance,
        median(SCHEDULED_TIME) AS scheduled_time FROM flights WHERE {TRAIN} GROUP BY ALL""").df()
    airports = con.execute("SELECT IATA_CODE, AIRPORT, CITY, STATE, LATITUDE, LONGITUDE, TZ FROM airports_clean").df()
    airlines = con.execute("SELECT IATA_CODE, AIRLINE FROM airlines").df()
    joblib.dump({
        "model": model, "kind": chosen, "calibrator": calibrator, "features": FEATURES_A,
        "te": lookups, "te_keys": features.TE_KEYS,
        "vol_origin": vol_origin, "vol_dest": vol_dest, "vol_daily": vol_daily,
        "routes": routes, "airports": airports, "airlines": airlines,
        "threshold": threshold, "avg_rate_train": avg_rate,
        # comparison point for travellers: the average calibrated risk (Sep-Oct scale)
        "avg_risk": m["valid_mean_risk"],
        "trained_on": "2015-01 to 2015-08; calibrated and threshold set on 2015-09 to 2015-10",
        "test_auc": m["test"]["auc"],
    }, config.MODELS / "model_a.joblib", compress=3)


def score_test_flights() -> pd.DataFrame:
    """Score every Nov-Dec flight with the saved Model A and list the riskiest recurring flights.

    Uses the saved model only (no refitting). A recurring flight is the same
    airline, flight number, route and scheduled departure time.
    """
    art = joblib.load(config.MODELS / "model_a.joblib")
    con = load.connect()
    clean.register_clean(con)
    features.register_base(con)
    df, _ = build_frame(con, TRAIN)
    test = df[df.MONTH.isin(config.TEST_MONTHS)].copy()
    raw = (art["model"].predict_proba(test[FEATURES_A])[:, 1] if art["kind"] == "LightGBM"
           else art["model"].predict_proba(test))
    test["risk"] = art["calibrator"].predict(raw)
    keys = con.execute(f"""SELECT ROW_ID, FLIGHT_NUMBER, DESTINATION_AIRPORT
                           FROM flights WHERE MONTH IN ({', '.join(map(str, config.TEST_MONTHS))})""").df()
    test = test.merge(keys, on="ROW_ID")
    grp = (test.groupby(["AIRLINE", "FLIGHT_NUMBER", "ORIGIN_AIRPORT", "DESTINATION_AIRPORT", "SCHEDULED_DEPARTURE"],
                        observed=True)
           .agg(flights=("y", "size"), mean_risk_pct=("risk", "mean"), actual_delay_rate_pct=("y", "mean"))
           .reset_index())
    grp = grp[grp.flights >= 20]
    grp[["mean_risk_pct", "actual_delay_rate_pct"]] *= 100
    grp["band"] = np.where(grp.mean_risk_pct >= 100 * art["threshold"], "High",
                           np.where(grp.mean_risk_pct >= 100 * art["avg_risk"], "Medium", "Low"))
    top = grp.sort_values("mean_risk_pct", ascending=False, kind="stable").head(50)
    top.insert(0, "risk_rank", np.arange(1, len(top) + 1))
    top.to_csv(T / "high_risk_flights_test.csv", index=False)
    by_band = grp.groupby("band").apply(lambda g: pd.Series({
        "flights": g.flights.sum(), "actual_delay_rate_pct": np.average(g.actual_delay_rate_pct, weights=g.flights)}))
    by_band.reset_index().to_csv(T / "risk_band_outcomes_test.csv", index=False)
    metrics.update("model_bands", {b: {"flights": int(r.flights), "actual_delay_rate_pct": float(r.actual_delay_rate_pct)}
                                   for b, r in by_band.iterrows()})
    print(f"[model] scored {len(test):,} test flights; top recurring flight risk {top.mean_risk_pct.iloc[0]:.1f}%")
    return top


if __name__ == "__main__":
    import sys
    args = [a for a in sys.argv[1:] if a != "--retrain"]
    rows = int(args[0]) if args else None
    run(sample_rows=rows, force=True, retrain="--retrain" in sys.argv)
    if rows is None:
        score_test_flights()
