"""predict.py: returns a calibrated %, band, average and reasons; rejects bad input clearly."""
import pandas as pd
import pytest

import predict
from src import config

pytestmark = pytest.mark.skipif(not predict.MODEL_PATH.exists(), reason="run the model first")


@pytest.fixture(scope="module")
def art():
    return predict.load_model()


GOOD = {"airline": "AA", "origin": "ORD", "destination": "LGA", "date": "2015-12-18", "dep": "1830", "arr": "2145"}


def test_good_flight_returns_all_parts(art):
    r = predict.score(GOOD, art)
    assert 0 < r["risk_pct"] < 100
    assert r["band"] in {"Low", "Medium", "High"}
    assert r["average_pct"] == pytest.approx(100 * art["avg_risk"], abs=0.1)
    assert r["reasons_up"] or r["reasons_down"]


def test_band_matches_saved_threshold(art):
    r = predict.score(GOOD, art)
    p = r["risk_pct"] / 100
    expected = "High" if p >= art["threshold"] - 1e-3 else ("Medium" if p >= art["avg_risk"] - 1e-3 else "Low")
    assert r["band"] == expected


@pytest.mark.parametrize("change, message", [
    ({"airline": "XX"}, "unknown airline"),
    ({"origin": "ZZZ"}, "unknown origin"),
    ({"destination": "ORD"}, "same airport"),
    ({"date": "18/12/2015"}, "YYYY-MM-DD"),
    ({"dep": "2575"}, "not a valid time"),
    ({"dep": "abc"}, "time like"),
    ({"date": None}, "missing required"),
])
def test_bad_input_is_explained(art, change, message):
    with pytest.raises(predict.InputError, match=message):
        predict.score({**GOOD, **change}, art)


def test_lower_case_codes_accepted(art):
    r = predict.score({**GOOD, "airline": "aa", "origin": "ord", "destination": "lga"}, art)
    assert r["risk_pct"] == predict.score(GOOD, art)["risk_pct"]


def test_unseen_route_and_missing_optional_fields(art):
    r = predict.score({"airline": "WN", "origin": "BLI", "destination": "MIA", "date": "2015-12-20", "dep": "1500"}, art)
    assert 0 < r["risk_pct"] < 100
    assert any("not flown" in n for n in r["notes"])
    assert any("arrival time not given" in n for n in r["notes"])


def test_csv_mode_scores_good_rows_and_reports_bad(tmp_path):
    src = tmp_path / "in.csv"
    pd.DataFrame([GOOD, {**GOOD, "airline": "ZZ"}]).to_csv(src, index=False)
    out = tmp_path / "out.csv"
    assert predict.main(["--csv", str(src), "--out", str(out)]) == 0
    res = pd.read_csv(out, dtype=str, keep_default_na=False)
    assert res.loc[0, "error"] == "" and float(res.loc[0, "risk_pct"]) > 0
    assert "unknown airline" in res.loc[1, "error"]


def test_example_file_scores(tmp_path):
    out = tmp_path / "out.csv"
    assert predict.main(["--csv", str(config.ROOT / "examples" / "flights.csv"), "--out", str(out)]) == 0
