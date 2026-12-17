"""Delay-risk tool: how likely is a flight to arrive 15+ minutes late?

Uses only facts from the published schedule (Model A). Returns a calibrated
percentage, a risk band, the average for comparison and the main reasons.

Examples
    python predict.py --airline AA --origin ORD --destination LGA --date 2015-12-18 --dep 1830 --arr 2145
    python predict.py --csv my_flights.csv --out scored.csv

CSV columns: airline, origin, destination, date, dep (HHMM); optional: arr (HHMM),
flight_number, distance, scheduled_time.

Wording: the tool reports "higher than usual risk of delay", never "your
flight will be late". It was trained on 2015 US domestic flights only.
"""
import argparse
import datetime as dt
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from src import features  # noqa: E402

MODEL_PATH = ROOT / "models" / "model_a.joblib"
REQUIRED = ["airline", "origin", "destination", "date", "dep"]


class InputError(ValueError):
    """A problem with the flight details, explained in plain words."""


def load_model(path: Path = MODEL_PATH) -> dict:
    if not path.exists():
        raise SystemExit(f"Model file not found: {path}. Run `python run_all.py` first.")
    return joblib.load(path)


# ---------------------------------------------------------------- validation
def _hhmm(value, field) -> str:
    text = str(value).strip().replace(":", "")
    if not text.isdigit() or not 1 <= len(text) <= 4:
        raise InputError(f"{field} must be a time like 0930 or 18:45, got {value!r}")
    text = text.zfill(4)
    h, m = int(text[:2]), int(text[2:])
    if h > 24 or m > 59 or (h == 24 and m > 0):
        raise InputError(f"{field} {value!r} is not a valid time")
    return text


def clean_flight(raw: dict, art: dict) -> tuple[dict, list]:
    """Check and complete one flight; returns (flight, notes)."""
    notes = []
    missing = [f for f in REQUIRED if raw.get(f) in (None, "") or pd.isna(raw.get(f))]
    if missing:
        raise InputError(f"missing required field(s): {', '.join(missing)}")
    airline = str(raw["airline"]).strip().upper()
    origin = str(raw["origin"]).strip().upper()
    dest = str(raw["destination"]).strip().upper()
    known_airlines = set(art["airlines"].IATA_CODE)
    known_airports = set(art["airports"].IATA_CODE)
    if airline not in known_airlines:
        raise InputError(f"unknown airline code {airline!r}; known codes: {', '.join(sorted(known_airlines))}")
    for code, role in [(origin, "origin"), (dest, "destination")]:
        if code not in known_airports:
            raise InputError(f"unknown {role} airport {code!r} (use a 3-letter IATA code flown in 2015)")
    if origin == dest:
        raise InputError("origin and destination are the same airport")
    try:
        date = pd.to_datetime(str(raw["date"]), format="%Y-%m-%d").date()
    except ValueError as err:
        raise InputError(f"date must be YYYY-MM-DD, got {raw['date']!r}") from err
    dep = _hhmm(raw["dep"], "departure time")

    route = art["routes"][(art["routes"].ORIGIN_AIRPORT == origin) & (art["routes"].DESTINATION_AIRPORT == dest)]
    distance = raw.get("distance")
    if distance in (None, "") or pd.isna(distance):
        if len(route):
            distance = float(route.distance.iloc[0])
        else:
            ap = art["airports"].set_index("IATA_CODE")
            lat1, lon1, lat2, lon2 = map(np.radians, [ap.loc[origin, "LATITUDE"], ap.loc[origin, "LONGITUDE"],
                                                      ap.loc[dest, "LATITUDE"], ap.loc[dest, "LONGITUDE"]])
            a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
            distance = float(round(2 * 3958.8 * np.arcsin(np.sqrt(a))))
            notes.append(f"route {origin}-{dest} was not flown in Jan-Aug 2015; distance estimated as {distance:.0f} miles")
    sched_time = raw.get("scheduled_time")
    if sched_time in (None, "") or pd.isna(sched_time):
        if len(route) and not pd.isna(route.scheduled_time.iloc[0]):
            sched_time = float(route.scheduled_time.iloc[0])
        else:
            r = art["routes"].dropna()
            slope, intercept = np.polyfit(r.distance, r.scheduled_time, 1)
            sched_time = float(round(intercept + slope * float(distance)))
            notes.append(f"scheduled flight time estimated as {sched_time:.0f} minutes from the distance")
    arr = raw.get("arr")
    if arr in (None, "") or pd.isna(arr):
        tz = art["airports"].set_index("IATA_CODE").TZ
        dep_local = dt.datetime.combine(date, dt.time(int(dep[:2]) % 24, int(dep[2:])), ZoneInfo(tz[origin]))
        arr_local = (dep_local + dt.timedelta(minutes=float(sched_time))).astimezone(ZoneInfo(tz[dest]))
        arr = arr_local.strftime("%H%M")
        notes.append(f"arrival time not given; estimated as {arr[:2]}:{arr[2:]} local")
    arr = _hhmm(arr, "arrival time")
    flight_number = raw.get("flight_number")
    if flight_number in (None, "") or pd.isna(flight_number):
        flight_number = None
    if date.year != 2015:
        notes.append("the tool learned from 2015 only; treat other years as a rough guide")
    return {"airline": airline, "origin": origin, "destination": dest, "date": date, "dep": dep, "arr": arr,
            "distance": float(distance), "scheduled_time": float(sched_time),
            "flight_number": None if flight_number is None else int(float(flight_number))}, notes


# ---------------------------------------------------------------- features
def build_row(f: dict, art: dict) -> pd.DataFrame:
    """Same features as training, from the training-period lookup tables."""
    dep_hour = int(f["dep"][:2]) % 24
    arr_hour = int(f["arr"][:2]) % 24
    weekday = f["date"].isoweekday()
    df = pd.DataFrame([{"SCHEDULED_DEPARTURE": f["dep"], "SCHEDULED_ARRIVAL": f["arr"], "FLIGHT_DATE": f["date"],
                        "distance": f["distance"], "scheduled_time": f["scheduled_time"],
                        "dep_hour": dep_hour, "weekday": weekday, "AIRLINE": f["airline"]}])
    df = features.add_calendar_features(df)

    def look(table, keys, col):
        t = art[table]
        mask = np.ones(len(t), bool)
        for c, v in keys.items():
            mask &= t[c].values == v
        return float(t.loc[mask, col].iloc[0]) if mask.any() else 0.0

    df["origin_hour_volume"] = look("vol_origin", {"ORIGIN_AIRPORT": f["origin"], "DAY_OF_WEEK": weekday, "SCHED_DEP_HOUR": dep_hour}, "origin_hour_volume")
    df["dest_hour_volume"] = look("vol_dest", {"DESTINATION_AIRPORT": f["destination"], "DAY_OF_WEEK": weekday, "SCHED_ARR_HOUR": arr_hour}, "dest_hour_volume")
    df["origin_daily_volume"] = look("vol_daily", {"ORIGIN_AIRPORT": f["origin"]}, "origin_daily_volume")

    keys = {
        "te_airline": f["airline"], "te_origin": f["origin"], "te_dest": f["destination"],
        "te_route": f"{f['origin']}-{f['destination']}", "te_airline_hour": f"{f['airline']}-{dep_hour}",
        "te_origin_hour": f"{f['origin']}-{dep_hour}", "te_dest_arr_hour": f"{f['destination']}-{arr_hour}",
        "te_airline_origin": f"{f['airline']}-{f['origin']}",
        "te_flight_number": f"{f['airline']}-{f['flight_number']}" if f["flight_number"] else None,
        "te_hour": str(dep_hour),
    }
    prior = art["te"]["prior"]
    for name, key in keys.items():
        table = art["te"]["tables"][name]
        hit = table[table.k == key] if key is not None else table.iloc[0:0]
        df[name] = float(hit.rate.iloc[0]) if len(hit) else prior
    df["AIRLINE"] = pd.Categorical(df["AIRLINE"])
    for c in art["features"]:
        df[c] = df[c].astype("float32")
    return df


# ---------------------------------------------------------------- reasons
def _describe(feature, value, f, art, up=True):
    """Plain words for one feature's push on the risk (up = raises it)."""
    names = art["airlines"].set_index("IATA_CODE").AIRLINE
    rate = f"{100 * value:.0f}%"
    when = (f"departs at {f['dep'][:2]}:{f['dep'][2:]}, later in the day when delays have built up" if up
            else f"departs at {f['dep'][:2]}:{f['dep'][2:]}, before delays build up")
    return {
        "dep_minute": when,
        "dep_hour": when,
        "arr_minute": f"arrives at {f['arr'][:2]}:{f['arr'][2:]}",
        "te_hour": f"flights leaving at this hour were late {rate} of the time in Jan-Aug 2015",
        "te_airline": f"{names[f['airline']]} flights were late {rate} of the time in Jan-Aug 2015",
        "te_airline_hour": f"{f['airline']} flights at this hour were late {rate} of the time",
        "te_origin": f"flights from {f['origin']} were late {rate} of the time",
        "te_dest": f"flights to {f['destination']} were late {rate} of the time",
        "te_route": f"the {f['origin']}-{f['destination']} route was late {rate} of the time",
        "te_origin_hour": f"{f['origin']} departures at this hour were late {rate} of the time",
        "te_dest_arr_hour": f"arrivals at {f['destination']} at this hour were late {rate} of the time",
        "te_airline_origin": f"{f['airline']} flights from {f['origin']} were late {rate} of the time",
        "te_flight_number": f"this flight number was late {rate} of the time",
        "origin_hour_volume": f"about {value:.0f} departures are scheduled at {f['origin']} in this hour",
        "dest_hour_volume": f"about {value:.0f} arrivals are scheduled at {f['destination']} in this hour",
        "origin_daily_volume": f"{f['origin']} handles about {value:.0f} departures a day",
        "days_to_holiday": f"{abs(value):.0f} day(s) {'before' if value < 0 else 'after'} a major holiday",
        "abs_days_to_holiday": f"{value:.0f} day(s) from a major holiday",
        "holiday_window": "within 3 days of a major holiday" if value else "not near a major holiday",
        "is_winter": "winter travel (December to February)" if value else "outside winter",
        "weekday": f"travels on a {f['date'].strftime('%A')}",
        "distance": f"{value:.0f}-mile route",
        "scheduled_time": f"{value:.0f}-minute scheduled flight",
        "sched_speed": "schedule leaves little or much slack for the distance",
        "overnight": "overnight arrival" if value else "same-day arrival",
    }.get(feature, feature)


def reasons(row: pd.DataFrame, f: dict, art: dict, n=3) -> list:
    """The features pushing this flight's risk up the most (or down, if low risk)."""
    model, feats = art["model"], art["features"]
    if art["kind"] == "LightGBM":
        contrib = model.booster_.predict(row[feats], pred_contrib=True)[0][:-1]
    else:  # logistic regression: coefficient x scaled value for the numeric features
        x = model._x(row)
        coef = model.model.coef_[0]
        contrib = np.asarray(x.multiply(coef).todense())[0][:len(feats)]
    prior = art["te"]["prior"]

    def consistent(i, up):
        # a past rate is only offered as a reason if it points the same way
        name = feats[i]
        if name.startswith("te_"):
            value = row[name].iloc[0]
            return value > prior if up else value < prior
        return True

    def top(indices, up):
        # several features can share one wording (e.g. departure hour and minute): keep each wording once
        out = []
        for i in indices:
            text = _describe(feats[i], row[feats[i]].iloc[0], f, art, up=up)
            if text not in out:
                out.append(text)
            if len(out) == n:
                break
        return out

    order = np.argsort(-contrib)
    up = top([i for i in order if contrib[i] > 0 and consistent(i, True)], True)
    down = top([i for i in order[::-1] if contrib[i] < 0 and consistent(i, False)], False)
    return [("raises risk", t) for t in up], [("lowers risk", t) for t in down]


# ---------------------------------------------------------------- scoring
def score(raw: dict, art: dict) -> dict:
    """Score one flight; raises InputError with a clear message on bad input."""
    f, notes = clean_flight(raw, art)
    row = build_row(f, art)
    raw_p = (art["model"].predict_proba(row[art["features"]])[:, 1] if art["kind"] == "LightGBM"
             else art["model"].predict_proba(row))
    p = float(art["calibrator"].predict(np.asarray(raw_p))[0])
    avg = art["avg_risk"]
    band = "High" if p >= art["threshold"] else ("Medium" if p >= avg else "Low")
    up, down = reasons(row, f, art)
    message = {"High": "higher than usual risk of delay", "Medium": "about the usual risk of delay or a little higher",
               "Low": "lower than usual risk of delay"}[band]
    return {"flight": f"{f['airline']} {f['origin']}-{f['destination']} {f['date']} {f['dep'][:2]}:{f['dep'][2:]}",
            "risk_pct": round(100 * p, 1), "band": band, "average_pct": round(100 * avg, 1),
            "message": message, "reasons_up": [r for _, r in up], "reasons_down": [r for _, r in down],
            "notes": notes}


def format_result(r: dict) -> str:
    lines = [f"Flight: {r['flight']}",
             f"Chance of arriving 15+ minutes late: {r['risk_pct']:.0f}%  ({r['band']} risk: {r['message']})",
             f"Average for comparison: {r['average_pct']:.0f}%"]
    if r["band"] == "Low":
        if r["reasons_down"]:
            lines.append("Main reasons it is lower: " + "; ".join(r["reasons_down"]))
    elif r["reasons_up"]:
        lines.append("Main reasons it is higher: " + "; ".join(r["reasons_up"]))
    for note in r["notes"]:
        lines.append(f"Note: {note}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--airline"), parser.add_argument("--origin"), parser.add_argument("--destination")
    parser.add_argument("--date", help="YYYY-MM-DD"), parser.add_argument("--dep", help="scheduled departure, HHMM")
    parser.add_argument("--arr", help="scheduled arrival, HHMM (optional)")
    parser.add_argument("--flight-number", dest="flight_number"), parser.add_argument("--distance", type=float)
    parser.add_argument("--scheduled-time", dest="scheduled_time", type=float)
    parser.add_argument("--csv", help="score every flight in a CSV file")
    parser.add_argument("--out", help="where to write scored CSV results")
    args = parser.parse_args(argv)
    art = load_model()

    if args.csv:
        flights = pd.read_csv(args.csv, dtype=str)
        results = []
        for i, raw in flights.iterrows():
            try:
                r = score(raw.to_dict(), art)
                results.append({**raw.to_dict(), "risk_pct": r["risk_pct"], "band": r["band"],
                                "average_pct": r["average_pct"],
                                "reasons": "; ".join(r["reasons_down"] if r["band"] == "Low" else r["reasons_up"]),
                                "notes": "; ".join(r["notes"]), "error": ""})
            except InputError as err:
                results.append({**raw.to_dict(), "error": str(err)})
        out = pd.DataFrame(results)
        if args.out:
            out.to_csv(args.out, index=False)
            print(f"Scored {len(out)} flights ({(out.error != '').sum()} with errors) -> {args.out}")
        else:
            print(out.to_string(index=False))
        return 0
    try:
        print(format_result(score(vars(args), art)))
    except InputError as err:
        print(f"Cannot score this flight: {err}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
