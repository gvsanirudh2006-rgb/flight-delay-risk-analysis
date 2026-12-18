"""The same data must give the same numbers on every run, so row order has to be fixed."""
import inspect

from src import analyse, features, model


def test_features_come_back_in_row_order():
    assert "ORDER BY b.ROW_ID" in inspect.getsource(features.schedule_features)


def test_no_thread_dependent_sampling_in_analysis():
    assert "USING SAMPLE" not in inspect.getsource(analyse)


def test_normal_rerun_never_fits_a_model():
    source = inspect.getsource(model.rerun_frozen)
    assert ".fit(" not in source and "fit_lgb" not in source and "joblib.dump" not in source
