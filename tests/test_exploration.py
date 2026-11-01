"""The exploration phase: leftover budget goes to the far, unmeasured grid.

The staged search stops when improvements dry up, and the tightness study
measured the consequence: a raised budget went unspent. With exploration
on, the leftover goes where the certificate needs it — the setups farthest
from everything measured — reached one legal change at a time.
"""

from __future__ import annotations

import pytest
from tests.test_optimizer import _space

from acautotune.optimization.optimizer import Prediction, StructuredOptimizer
from acautotune.optimization.search import Measurement, SearchSpaceError


def _predict(_point) -> Prediction:
    return Prediction(70.0, 0.5)


def _evaluate(point) -> Measurement:
    return Measurement(point, 70.0 + sum(point.values), 0.01, 8, 0.99)


def test_the_leftover_budget_goes_unspent_without_exploration():
    space = _space()
    run = StructuredOptimizer(
        space,
        _predict,
        _evaluate,
        max_evaluations=8,
        max_non_improving_per_stage=1,
        confidence=0.95,
    ).run()

    assert run.evaluated_count < 8


def test_exploration_spends_the_leftover_budget_on_far_setups():
    space = _space()
    run = StructuredOptimizer(
        space,
        _predict,
        _evaluate,
        max_evaluations=8,
        max_non_improving_per_stage=1,
        confidence=0.95,
        explore_unmeasured=True,
    ).run()

    assert run.evaluated_count == 8
    assert len({measurement.point for measurement in run.measurements}) == 8


def test_exploration_reaches_each_target_one_change_at_a_time():
    space = _space()
    driven: list = []

    def evaluate(point) -> Measurement:
        driven.append(point)
        return Measurement(point, 70.0 + sum(point.values), 0.01, 8, 0.99)

    StructuredOptimizer(
        space,
        _predict,
        evaluate,
        max_evaluations=8,
        max_non_improving_per_stage=1,
        confidence=0.95,
        explore_unmeasured=True,
    ).run()

    distinct = [point for index, point in enumerate(driven) if index == 0 or point != driven[index - 1]]
    for before, after in zip(distinct, distinct[1:], strict=False):
        space.single_change(before, after)


def test_exploration_stops_when_even_the_corners_are_measured():
    space = _space()
    run = StructuredOptimizer(
        space,
        _predict,
        _evaluate,
        max_evaluations=9,
        max_non_improving_per_stage=1,
        confidence=0.95,
        explore_unmeasured=True,
    ).run()

    assert run.evaluated_count == 9
    # Measuring the whole grid is the exhaustive proof: the certificate says
    # so rather than hiding behind best_measured.
    assert run.certificate.status == "certified_epsilon_optimal"


def test_the_path_to_a_far_target_starts_where_the_car_is():
    space = _space()
    start = space.point({"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 0.0})
    target = space.point({"PRESSURE_LF": 0.0, "SPRING_RATE_LF": 2.0})
    transitions = space.transitions_from(start, target)

    assert [transition.after for transition in transitions] == [
        space.point({"PRESSURE_LF": 0.0, "SPRING_RATE_LF": 0.0}),
        target,
    ]
    assert transitions[0].before == start
    with pytest.raises(SearchSpaceError, match="exactly one"):
        space.single_change(start, target)