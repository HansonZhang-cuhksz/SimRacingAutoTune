from types import SimpleNamespace

import pytest
from tests.test_optimizer import _space

from acautotune.optimization.search import SearchSpaceError
from acautotune.optimization.session import SessionEvaluator


def test_session_evaluator_applies_only_one_change(monkeypatch):
    simple_space = _space()
    monkeypatch.setattr(
        "acautotune.optimization.session.measurement_from_session",
        lambda point, _session, confidence: SimpleNamespace(
            point=point, mean_lap_s=70.0, radius_s=0.1, laps=4, confidence=confidence
        ),
    )
    applied = []
    evaluator = SessionEvaluator(
        simple_space,
        applied.append,
        lambda _point: object(),
    )
    evaluator(simple_space.baseline)
    neighbor = simple_space.point({"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 1.0})
    evaluator(neighbor)
    assert applied == [neighbor]

    distant = simple_space.point({"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 0.0})
    second = SessionEvaluator(simple_space, applied.append, lambda _point: object())
    with pytest.raises(SearchSpaceError, match="one experiment"):
        second(distant)
