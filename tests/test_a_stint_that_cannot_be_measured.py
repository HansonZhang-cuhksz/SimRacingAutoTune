"""A stint the car drove without producing evidence does not end the run.

Measured on this machine: a live run had measured five stints when a sixth
produced three steady laps instead of four — one lap the game did not count —
and the whole run aborted, throwing away everything it had measured and
writing no evidence file. A missing measurement is not a fault in the run.
"""

from __future__ import annotations

import pytest
from tests.test_optimizer import _space

from acautotune.optimization.optimizer import Prediction, StructuredOptimizer
from acautotune.optimization.search import Measurement, SearchSpaceError
from acautotune.optimization.telemetry import UnmeasurableSession


def _predict(_point) -> Prediction:
    return Prediction(70.0, 0.5)


def test_a_stint_that_cannot_be_measured_is_skipped_and_the_run_goes_on():
    space = _space()
    refused = {space.point({"PRESSURE_LF": 0.0, "SPRING_RATE_LF": 0.0})}

    def evaluate(point) -> Measurement:
        if point in refused:
            raise UnmeasurableSession(
                "a setup needs at least 4 steady laps; the session provided 3"
            )
        return Measurement(point, 70.0 + sum(point.values), 0.01, 8, 0.99)

    run = StructuredOptimizer(
        space,
        _predict,
        evaluate,
        max_evaluations=6,
        max_non_improving_per_stage=2,
        confidence=0.95,
    ).run()

    assert len(run.skipped) == 1
    assert "3" in run.skipped[0]
    # The measurements it did produce are kept, and the run still ends with a
    # certificate over them.
    assert run.evaluated_count >= 2
    assert run.certificate.status == "best_measured"


def test_a_run_whose_baseline_cannot_be_measured_stops_with_a_reason():
    space = _space()

    def evaluate(point) -> Measurement:
        if point == space.baseline:
            raise UnmeasurableSession("a setup needs at least 4 steady laps; the session provided 1")
        return Measurement(point, 70.0, 0.01, 8, 0.99)

    with pytest.raises(SearchSpaceError, match="baseline could not be measured"):
        StructuredOptimizer(
            space, _predict, evaluate, max_evaluations=4, confidence=0.95
        ).run()
