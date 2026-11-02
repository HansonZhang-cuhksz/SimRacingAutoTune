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


def test_an_indication_is_read_off_a_real_playbook_plan():
    """`playbook.plan` produces a `prescribe.Change` with `before_stored` and
    `after_stored`; `indication_from_plan` must read that real object."""
    from acautotune.diagnosis.playbook import Plan, Prescription
    from acautotune.diagnosis.prescribe import Change
    from acautotune.diagnosis.rules import Candidate

    candidate = Candidate(
        parameter="ARB_FRONT",
        change="softer",
        amount=1.0,
        expected="entry understeer falls",
        counter_effect="slower front response",
    )
    prescription = Prescription(
        rule_id="understeer-entry-mechanical",
        mechanism="a softer front bar transfers less load across the front axle",
        candidates=(candidate,),
        falsifier="entry_understeer_ratio does not fall",
        prerequisites=(),
        order=2,
    )
    change = Change(
        parameter="ARB_FRONT",
        direction="softer",
        before_stored=4.0,
        after_stored=3.0,
        amount=1.0,
        expected=candidate.expected,
        counter_effect=candidate.counter_effect,
    )
    real_plan = Plan(prescription=prescription, change=change, candidate=candidate)

    indication = indication_from_plan(real_plan, "understeer")

    assert indication is not None
    assert indication.parameter == "ARB_FRONT"
    assert indication.direction == -1
    assert indication.rule_id == "understeer-entry-mechanical"


def test_the_indication_steers_from_the_current_incumbent_after_the_first_step():
    """After a step has been taken, the next indication is relative to the
    point the car is now at rather than the initial baseline."""
    space = _space()
    predictor = DiagnosisGuidedPredictor(space, _flat)
    current = space.point({"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 1.0})
    predictor.guide(_indication("PRESSURE_LF", 1), from_point=current)

    further_up = space.point({"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 1.0})
    back_down = space.point({"PRESSURE_LF": 0.0, "SPRING_RATE_LF": 1.0})

    assert predictor(further_up).lower_s < predictor(back_down).lower_s
    assert predictor(current) == _flat(current)
