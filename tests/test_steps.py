"""Tests for the step an adjustment is moved in.

The step is the car's own declaration, and it is the grid every change lands
on. A car that declares a step of zero has said the adjustment has no grid,
and the tool has to refuse a change it cannot place rather than invent one.
"""

from __future__ import annotations

from pathlib import Path

from acautotune.ac.cars import CarSpec, SetupParameter, _parameters_from_setup_ini
from acautotune.ac.setups import SetupValues
from acautotune.diagnosis.prescribe import resolve
from acautotune.diagnosis.rules import Candidate


def _setup_text(step: str | None) -> str:
    lines = [
        "[MY_ADJUSTMENT]",
        "NAME = My adjustment",
        "TAB = SUSPENSIONS",
        "MIN = 0",
        "MAX = 100",
        "SHOW_CLICKS = 0",
    ]
    if step is not None:
        lines.append(f"STEP = {step}")
    return "\n".join(lines) + "\n"


def test_the_declared_step_is_read_as_the_car_wrote_it() -> None:
    parameters = _parameters_from_setup_ini(_setup_text("10"))

    assert parameters["MY_ADJUSTMENT"].step == 10.0


def test_a_step_of_zero_is_kept_rather_than_folded_to_one() -> None:
    """A zero step says the adjustment has no grid. Folding it to 1.0 would
    move the value onto a grid the car never described."""
    parameters = _parameters_from_setup_ini(_setup_text("0"))

    assert parameters["MY_ADJUSTMENT"].step == 0.0


def test_a_step_the_car_does_not_declare_falls_back() -> None:
    parameters = _parameters_from_setup_ini(_setup_text(None))

    assert parameters["MY_ADJUSTMENT"].step == 1.0


def _spec(step: float) -> CarSpec:
    return CarSpec(
        car_id="test",
        root=Path("."),
        parameters={
            "MY_ADJUSTMENT": SetupParameter(
                key="MY_ADJUSTMENT",
                name="My adjustment",
                tab="SUSPENSIONS",
                minimum=0.0,
                maximum=100.0,
                step=step,
                show_clicks=0,
                help_key="",
            )
        },
        compounds=(),
        source="test",
    )


def _candidate() -> Candidate:
    return Candidate(
        parameter="MY_ADJUSTMENT",
        change="stiffer",
        amount=1.0,
        amount_unit="click",
        expected="it moves",
        counter_effect="it costs",
    )


def test_a_change_on_an_adjustment_with_no_grid_is_refused() -> None:
    """The tool cannot place a value on a grid the car says does not exist,
    so it refuses and says why instead of picking a number."""
    resolution = resolve(_spec(0.0), SetupValues(values={"MY_ADJUSTMENT": 50.0}), _candidate())

    assert not resolution.made
    assert "no step" in resolution.reason
    assert "grid" in resolution.reason


def test_no_step_is_a_different_answer_from_out_of_range() -> None:
    """A car whose adjustment cannot be placed and a car whose adjustment is
    at the end of its range are two different facts, and the driver needs to
    know which one they have."""
    at_the_end = resolve(
        _spec(10.0), SetupValues(values={"MY_ADJUSTMENT": 100.0}), _candidate()
    )

    assert not at_the_end.made
    assert "end of its range" in at_the_end.reason
    assert "no step" not in at_the_end.reason


def test_a_change_on_an_adjustment_with_a_grid_is_made() -> None:
    resolution = resolve(_spec(10.0), SetupValues(values={"MY_ADJUSTMENT": 50.0}), _candidate())

    assert resolution.made
    assert resolution.change is not None
    assert resolution.change.after_stored == 60.0
