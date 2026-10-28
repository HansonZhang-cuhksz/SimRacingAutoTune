"""Tests for the ride height: the unit it is stored in, and what a step of it
is worth through the car's own aero tables.

The setup gives the ride height as a rod length in a unit it never names. The
car declares the same quantity in metres, in its own suspension file, and the
ratio between the two is the unit when every corner agrees on it and the
ratio is a whole power of ten. Everything here is about that derivation and
about what it then buys.
"""

from __future__ import annotations

import pytest

from acautotune.optimization.vehicle import axle_of_ride_height, rod_scale_m


def test_a_ride_height_adjustment_names_its_axle() -> None:
    assert axle_of_ride_height("ROD_LENGTH_LF") == "front"
    assert axle_of_ride_height("ROD_LENGTH_RF") == "front"
    assert axle_of_ride_height("ROD_LENGTH_LR") == "rear"
    assert axle_of_ride_height("ROD_LENGTH_RR") == "rear"


def test_another_adjustment_is_not_a_ride_height() -> None:
    assert axle_of_ride_height("SPRING_RATE_LF") is None
    assert axle_of_ride_height("ARB_FRONT") is None
    assert axle_of_ride_height("WING_2") is None
    assert axle_of_ride_height("PACKER_RANGE_LR") is None


def test_the_unit_is_the_ratio_when_every_corner_agrees() -> None:
    """The Z4 GT3 declares 6 mm and 20 mm and its setup holds 60 and 200."""
    declared = {"front": 0.006, "rear": 0.020}
    physical = {
        "ROD_LENGTH_LF": 60.0,
        "ROD_LENGTH_RF": 60.0,
        "ROD_LENGTH_LR": 200.0,
        "ROD_LENGTH_RR": 200.0,
    }

    assert rod_scale_m(declared, physical) == pytest.approx(1e-4)


def test_a_ratio_that_is_not_a_power_of_ten_is_not_a_unit() -> None:
    """The ratio has to be a whole power of ten, because that is how the game
    writes its units. Anything else is not a conversion."""
    declared = {"front": 0.006}
    physical = {"ROD_LENGTH_LF": 47.0, "ROD_LENGTH_RF": 47.0}

    assert rod_scale_m(declared, physical) is None


def test_one_corner_is_not_enough_to_set_the_unit() -> None:
    """Two corners landing on the same power of ten is what makes it a unit;
    one corner is a coincidence."""
    declared = {"front": 0.006, "rear": 0.020}
    physical = {"ROD_LENGTH_LF": 60.0}

    assert rod_scale_m(declared, physical) is None


def test_an_axle_the_car_declares_at_zero_is_left_out() -> None:
    """The tatuusfa1 declares a front rod length of zero, which says it has not
    stated one. The other axle still carries the derivation."""
    declared = {"front": 0.0, "rear": 0.007}
    physical = {"ROD_LENGTH_LF": 60.0, "ROD_LENGTH_LR": 70.0, "ROD_LENGTH_RR": 70.0}

    assert rod_scale_m(declared, physical) == pytest.approx(1e-4)


def test_corners_that_disagree_give_no_answer() -> None:
    """A car whose front and rear do not share a scale has not said what its
    unit is, and a guessed scale would put the wrong height on it."""
    declared = {"front": 0.006, "rear": 0.020}
    physical = {
        "ROD_LENGTH_LF": 60.0,
        "ROD_LENGTH_LR": 40.0,
    }

    assert rod_scale_m(declared, physical) is None


def test_a_car_that_declares_no_rod_length_gives_no_answer() -> None:
    assert rod_scale_m({}, {"ROD_LENGTH_LF": 60.0}) is None
    assert rod_scale_m({"front": 0.0}, {"ROD_LENGTH_LF": 60.0}) is None
