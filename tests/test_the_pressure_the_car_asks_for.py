"""The cold pressure the car is set up with, and the rule about it.

The compound in the car's own tyres file declares the pressure the tyre is
meant to run at when it is cold and the pressure it wants once it is hot. The
Z4 GT3 asks for 16 psi cold and 26 psi hot, and the driver's saved setup runs
at 16 cold -- which is why a pressure sweep has to be around the cold number
and not around the hot one.

A cold setting below the one the car is set up with is off its own
recommendation. The prescription refuses to offer one, and now the writer
refuses to write one, so that no route can get around the rule.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import pressure_floor, read_car
from acautotune.ac.setups import SetupError, SetupValues, set_physical
from acautotune.paths import discover

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


@pytest.fixture(scope="module")
def spec():
    return read_car(discover().install_root, "bmw_z4_gt3")


def test_the_car_declares_the_pressures_it_asks_for(spec) -> None:
    """The cold pressure and the hot one are the car's own statement."""
    compound = spec.compounds[0]

    assert compound.static_pressure_front == pytest.approx(16.0)
    assert compound.ideal_pressure_front == pytest.approx(26.0)
    assert compound.static_pressure_rear == pytest.approx(16.0)
    assert compound.ideal_pressure_rear == pytest.approx(26.0)


def test_the_floor_is_the_cold_pressure_of_that_axle(spec) -> None:
    assert pressure_floor(spec, "PRESSURE_LF") == pytest.approx(16.0)
    assert pressure_floor(spec, "PRESSURE_RR") == pytest.approx(16.0)
    assert pressure_floor(spec, "ARB_FRONT") is None


def test_a_cold_pressure_below_the_cars_own_is_not_written(spec) -> None:
    """The writer refuses it, so no route can get around the rule."""
    setup = SetupValues(values={"PRESSURE_LF": 16.0})

    with pytest.raises(SetupError) as error:
        set_physical(spec, setup, "PRESSURE_LF", 15.0)

    assert "below the 16" in str(error.value)
    assert "off the car's own recommendation" in str(error.value)


def test_a_cold_pressure_at_or_above_the_cars_own_is_written(spec) -> None:
    """The car's own pressure is allowed, and so is anything above it."""
    setup = SetupValues(values={"PRESSURE_LF": 16.0})

    at_the_floor = set_physical(spec, setup, "PRESSURE_LF", 16.0)
    above = set_physical(spec, setup, "PRESSURE_LF", 18.0)

    assert at_the_floor.get("PRESSURE_LF") == pytest.approx(16.0)
    assert above.get("PRESSURE_LF") == pytest.approx(18.0)


def test_the_rule_does_not_touch_the_other_adjustments(spec) -> None:
    """Only the pressures have a floor, and it is the cold one."""
    setup = SetupValues(values={"ARB_FRONT": 4.0})

    changed = set_physical(spec, setup, "ARB_FRONT", 28000.0)

    assert changed.get("ARB_FRONT") is not None
    assert changed.get("ARB_FRONT") != pytest.approx(4.0)
