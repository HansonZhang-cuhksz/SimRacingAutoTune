"""The car's behaviour steers the search, not the stopwatch alone.

A search that ranks candidates only by predicted lap time spends its stints
on whatever the prior finds attractive. An engineer reads the car: a car
that pushes on entry names the adjustment to reach for, and that adjustment
should be the next stint. These tests hold the ranking to that.
"""

from __future__ import annotations

from tests.test_optimizer import _space

from acautotune.optimization.guided import (
    DiagnosisGuidedPredictor,
    Indication,
    indication_from_plan,
)
from acautotune.optimization.optimizer import Prediction


def _flat(_point) -> Prediction:
    """A prior with no opinion: every candidate is equally promising."""
    return Prediction(70.0, 0.5)


def _indication(parameter="PRESSURE_LF", direction=1) -> Indication:
    return Indication(
        symptom="understeer",
        rule_id="understeer-entry",
        parameter=parameter,
        direction=direction,
        mechanism="a softer front gives the front axle more grip at turn-in",
        falsifier="the entry understeer ratio does not fall",
    )


def test_the_indicated_change_outranks_an_equal_alternative():
    space = _space()
    predictor = DiagnosisGuidedPredictor(space, _flat)
    predictor.guide(_indication("PRESSURE_LF", -1))

    pressure_down = space.point({"PRESSURE_LF": 0.0, "SPRING_RATE_LF": 1.0})
    spring_down = space.point({"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 0.0})

    assert predictor(pressure_down).lower_s < predictor(spring_down).lower_s


def test_a_change_against_the_indication_gets_no_bonus():
    space = _space()
    predictor = DiagnosisGuidedPredictor(space, _flat)
    predictor.guide(_indication("PRESSURE_LF", -1))

    # The indication says less pressure; more is not what the car asked for.
    pressure_up = space.point({"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 1.0})

    assert predictor(pressure_up).lower_s == _flat(pressure_up).lower_s


def test_with_no_indication_the_prior_is_untouched():
    space = _space()
    predictor = DiagnosisGuidedPredictor(space, _flat)
    point = space.point({"PRESSURE_LF": 0.0, "SPRING_RATE_LF": 1.0})

    assert predictor(point) == _flat(point)


def test_the_indication_never_changes_the_predicted_lap_time():
    """The bonus is uncertainty, not a claim about the lap: the certificate
    is built from measurements and a prior that has been nudged would be a
    number nobody measured."""
    space = _space()
    predictor = DiagnosisGuidedPredictor(space, _flat)
    predictor.guide(_indication("PRESSURE_LF", -1))
    point = space.point({"PRESSURE_LF": 0.0, "SPRING_RATE_LF": 1.0})

    assert predictor(point).mean_lap_s == _flat(point).mean_lap_s


def test_an_indication_is_read_off_the_plan_the_rule_book_made():
    from types import SimpleNamespace

    plan = SimpleNamespace(
        candidate=SimpleNamespace(parameter="ARB_FRONT"),
        prescription=SimpleNamespace(
            rule_id="understeer-entry",
            mechanism="a softer front bar loads the outside front less",
            falsifier="the entry understeer ratio does not fall",
        ),
        change=SimpleNamespace(before_physical=4.0, after_physical=3.0),
    )

    indication = indication_from_plan(plan, "understeer")

    assert indication is not None
    assert indication.parameter == "ARB_FRONT"
    assert indication.direction == -1
    assert indication.matches("ARB_FRONT", 4.0, 3.0)
    assert not indication.matches("ARB_FRONT", 4.0, 5.0)


def test_a_plan_with_no_change_is_not_an_indication():
    from types import SimpleNamespace

    assert indication_from_plan(SimpleNamespace(candidate=None), "understeer") is None
