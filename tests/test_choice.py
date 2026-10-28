"""Tests for choosing between changes that are both mechanically valid.

The tuning order is a gate: the first stage that has any change to make is
the stage the change comes out of, and no later stage is considered while it
has one. Within that stage, two changes are not equally good, and the time
layer chooses between them. That is what the time layer is for: between two
mechanically valid alternatives, the faster one wins.
"""

from __future__ import annotations

from pathlib import Path

from acautotune.ac.cars import CarSpec, SetupParameter
from acautotune.ac.setups import SetupValues
from acautotune.diagnosis.classify import Diagnosis, Symptom
from acautotune.diagnosis.playbook import plan
from acautotune.diagnosis.rules import Candidate


class StubPrice:
    """A time layer whose answer is a lookup, so the ordering is what is tested."""

    def __init__(self, worth: dict[str, float | None]) -> None:
        self._worth = worth
        self.asked: list[str] = []

    def worth(self, parameter: str, before: float, after: float) -> float | None:
        self.asked.append(parameter)
        return self._worth.get(parameter)

    def refusal(self, parameter: str, before: float, after: float) -> str | None:
        return None


def _spec(*keys: str) -> CarSpec:
    """A car that offers exactly these adjustments, each 0 to 100 by one."""
    parameters = {
        key: SetupParameter(
            key=key,
            name=key.replace("_", " ").title(),
            tab="SUSPENSIONS",
            minimum=0.0,
            maximum=100.0,
            step=1.0,
            show_clicks=0,
            help_key="",
        )
        for key in keys
    }
    return CarSpec(
        car_id="test",
        root=Path("."),
        parameters=parameters,
        compounds=(),
        source="test",
    )


def _setup(*keys: str) -> SetupValues:
    return SetupValues(values={key: 50.0 for key in keys})


def _diagnosis() -> Diagnosis:
    return Diagnosis(
        symptoms=(Symptom(symptom_class="understeer", persists=True, confidence=0.9),),
        reason="",
        measurements=(),
    )


def _candidate(parameter: str) -> Candidate:
    return Candidate(
        parameter=parameter,
        change="stiffer",
        amount=1.0,
        amount_unit="click",
        expected="it moves",
        counter_effect="it costs",
    )


def _book(monkeypatch, candidates: tuple[Candidate, ...]) -> None:
    """Make the rule book propose exactly these candidates."""
    from acautotune.diagnosis import playbook

    class Prescription:
        rule_id = "stub"
        mechanism = "stub"
        falsifier = "stub"
        prerequisites = ()
        order = 6

    class Book:
        def __init__(self, _rules) -> None:
            pass

        def prescribe(self, complaint):
            prescription = Prescription()
            prescription.candidates = candidates
            return prescription

        def order_key(self, parameter: str) -> int:
            return playbook.order_key(parameter)

    monkeypatch.setattr(playbook, "Playbook", Book)


def test_the_better_priced_change_wins_within_a_stage(monkeypatch) -> None:
    """Two springs, both legal, and the model says one is worth more."""
    keys = ("SPRING_RATE_LF", "SPRING_RATE_LR")
    _book(monkeypatch, tuple(_candidate(key) for key in keys))
    price = StubPrice({"SPRING_RATE_LF": -0.010, "SPRING_RATE_LR": -0.120})

    result = plan(_spec(*keys), _setup(*keys), _diagnosis(), price=price)

    assert result.made
    assert result.change.parameter == "SPRING_RATE_LR"
    assert result.worth_s == -0.120


def test_a_later_stage_never_beats_an_earlier_one(monkeypatch) -> None:
    """The order is a gate, not a preference: a wing worth fifty times a
    spring is still not the change to make while the springs are unsorted."""
    keys = ("WING_2", "SPRING_RATE_LF")
    _book(monkeypatch, (_candidate("WING_2"), _candidate("SPRING_RATE_LF")))
    price = StubPrice({"WING_2": -0.500, "SPRING_RATE_LF": -0.010})

    result = plan(_spec(*keys), _setup(*keys), _diagnosis(), price=price)

    assert result.made
    assert result.change.parameter == "SPRING_RATE_LF"


def test_a_priced_cost_loses_to_a_change_the_model_cannot_price(monkeypatch) -> None:
    """A change the model says costs time does not win its own stage."""
    keys = ("SPRING_RATE_LF", "SPRING_RATE_LR")
    _book(monkeypatch, tuple(_candidate(key) for key in keys))
    price = StubPrice({"SPRING_RATE_LF": 0.040, "SPRING_RATE_LR": None})

    result = plan(_spec(*keys), _setup(*keys), _diagnosis(), price=price)

    assert result.made
    assert result.change.parameter == "SPRING_RATE_LR"
    assert result.worth_s is None


def test_an_unpriced_change_is_reported_as_unknown_and_not_as_zero(monkeypatch) -> None:
    """Nothing known is not the same statement as worth nothing."""
    keys = ("SPRING_RATE_LF",)
    _book(monkeypatch, (_candidate("SPRING_RATE_LF"),))
    price = StubPrice({})

    result = plan(_spec(*keys), _setup(*keys), _diagnosis(), price=price)

    assert result.made
    assert result.worth_s is None


def test_with_no_model_the_first_candidate_is_taken(monkeypatch) -> None:
    keys = ("SPRING_RATE_LF", "SPRING_RATE_LR")
    _book(monkeypatch, tuple(_candidate(key) for key in keys))

    result = plan(_spec(*keys), _setup(*keys), _diagnosis())

    assert result.made
    assert result.change.parameter == "SPRING_RATE_LF"
    assert result.worth_s is None


def test_a_stage_with_no_possible_change_falls_through_to_the_next(monkeypatch) -> None:
    """A pressure the car cannot go below is passed over, and the change comes
    from the next stage down rather than being abandoned."""
    from acautotune.ac.cars import SetupParameter

    keys = ("PRESSURE_LF", "SPRING_RATE_LF")
    _book(monkeypatch, (_candidate("PRESSURE_LF"), _candidate("SPRING_RATE_LF")))
    spec = _spec(*keys)
    # the pressure is at the top of its range, so it cannot go stiffer
    spec.parameters["PRESSURE_LF"] = SetupParameter(
        key="PRESSURE_LF",
        name="Pressure LF",
        tab="TYRES",
        minimum=20.0,
        maximum=100.0,
        step=1.0,
        show_clicks=0,
        help_key="",
    )
    setup = SetupValues(values={"PRESSURE_LF": 100.0, "SPRING_RATE_LF": 50.0})

    result = plan(spec, setup, _diagnosis(), price=StubPrice({}))

    assert result.made
    assert result.change.parameter == "SPRING_RATE_LF"
