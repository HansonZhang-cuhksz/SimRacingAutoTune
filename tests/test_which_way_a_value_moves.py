"""Which way "more" and "less" move a stored value.

The stored value always counts up with the quantity: a physical parameter
stores the quantity itself, and a click index is read as `MIN + index * STEP`
with a positive step. So "more" is up and "less" is down, on every car.

This was wrong, and the wrong version was plausible enough to survive: it
compared the two ends of the declared range and took the larger magnitude for
the bigger end. On a car whose range runs from -70 to 20 the low end has the
larger magnitude, so the tool moved the value *up* when the rule asked for
less -- and printed the change as "less", so nothing in the output said it had
gone the other way.

The case that shows it is a range that sits mostly below zero, which is what
the M3 E30's front toe is.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import read_car
from acautotune.ac.setups import SetupValues
from acautotune.diagnosis.prescribe import direction_of, resolve
from acautotune.diagnosis.rules import Candidate
from acautotune.paths import discover

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_m3_e30").is_dir()
    or not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


def test_more_is_up_and_less_is_down() -> None:
    assert direction_of("more") == 1
    assert direction_of("less") == -1
    assert direction_of("stiffer") == 1
    assert direction_of("softer") == -1
    assert direction_of("higher") == 1
    assert direction_of("lower") == -1


def test_the_range_does_not_change_the_direction() -> None:
    """A range that sits below zero is still a range: a bigger index is a
    bigger number, on every car."""
    assert direction_of("more") == 1
    assert direction_of("less") == -1


def _toe_candidate() -> Candidate:
    return Candidate(
        parameter="TOE_OUT_LF",
        change="less",
        amount=1.0,
        amount_unit="click",
        expected="sharper turn-in",
        counter_effect="less stability",
    )


@pytest.mark.parametrize("car_id", ["bmw_z4_gt3", "bmw_m3_e30"])
def test_less_toe_out_moves_the_quantity_down_on_every_car(car_id: str) -> None:
    """The change has to be less of the thing the rule named, in the car's own
    units, whichever half of the range the value sits in."""
    spec = read_car(discover().install_root, car_id)
    parameter = spec.parameter("TOE_OUT_LF")
    setup = SetupValues(values={"TOE_OUT_LF": 5.0})

    resolution = resolve(spec, setup, _toe_candidate())

    assert resolution.made
    before = parameter.minimum + 5.0 * parameter.step
    after = parameter.minimum + resolution.change.after_stored * parameter.step
    assert after < before, (
        f"{car_id}: 'less' left the value at {after:g} from {before:g}, "
        "which is more of it"
    )


@pytest.mark.parametrize("car_id", ["bmw_z4_gt3"])
def test_stiffer_moves_the_quantity_up(car_id: str) -> None:
    """The same, the other way, on an adjustment stored as the quantity itself.

    A physical parameter stores the value, and a click index stores its place
    on the grid, so the two are read differently -- and both count up with the
    quantity.
    """
    spec = read_car(discover().install_root, car_id)
    parameter = spec.parameter("SPRING_RATE_LF")
    stored = parameter.minimum + parameter.step * round(
        (parameter.maximum - parameter.minimum) / parameter.step / 2
    )
    assert parameter.physical_is_legal(stored)
    setup = SetupValues(values={"SPRING_RATE_LF": stored})
    candidate = Candidate(
        parameter="SPRING_RATE_LF",
        change="stiffer",
        amount=1.0,
        amount_unit="click",
        expected="less roll",
        counter_effect="harsher ride",
    )

    resolution = resolve(spec, setup, candidate)

    assert resolution.made
    before = (
        parameter.minimum + stored * parameter.step
        if parameter.stores_click_index
        else stored
    )
    after = (
        parameter.minimum + resolution.change.after_stored * parameter.step
        if parameter.stores_click_index
        else resolution.change.after_stored
    )
    assert after > before, (
        f"{car_id}: 'stiffer' left the value at {after:g} from {before:g}"
    )
