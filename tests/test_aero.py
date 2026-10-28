"""Tests for the aerodynamics the car declares."""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.aero import AIR_DENSITY, Table, downforce_difference_n
from acautotune.ac.cars import read_car

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
HAS_AC = (AC_ROOT / "content" / "cars").is_dir()


def test_a_table_is_read_between_its_points() -> None:
    table = Table(points=((0.0, 0.0), (2.0, 1.0), (4.0, 1.0)))

    assert table.at(0.0) == pytest.approx(0.0)
    assert table.at(1.0) == pytest.approx(0.5)
    assert table.at(2.0) == pytest.approx(1.0)
    assert table.at(3.0) == pytest.approx(1.0)
    assert table.at(99.0) == pytest.approx(1.0)
    assert table.at(-5.0) == pytest.approx(0.0)


def test_an_empty_table_says_nothing() -> None:
    assert Table().at(3.0) == 0.0


@pytest.fixture(scope="module")
def z4():
    if not HAS_AC:
        pytest.skip("Assetto Corsa is not installed")
    return read_car(AC_ROOT, "bmw_z4_gt3")


def test_the_wings_of_the_car_are_read_from_its_own_files(z4) -> None:
    sections = [wing.section for wing in z4.aero.wings]

    assert "WING_2" in sections
    rear = z4.aero.wing("WING_2")
    assert rear is not None
    assert rear.name == "REAR"
    assert rear.area_m2 == pytest.approx(2.15)


def test_the_lift_comes_from_the_cars_own_table(z4) -> None:
    """The rear wing's table reads 0.378 at four degrees and 0.425 at six."""
    rear = z4.aero.wing("WING_2")

    assert rear is not None
    assert rear.lift_coefficient(4.0) == pytest.approx(0.378)
    assert rear.lift_coefficient(6.0) == pytest.approx(0.425)
    assert rear.lift_coefficient(5.0) == pytest.approx(0.4015)


def test_one_more_click_of_the_wing_pushes_the_car_down(z4) -> None:
    """The force is the pressure of the air times the area times the
    coefficient."""
    rear = z4.aero.wing("WING_2")

    assert rear is not None
    speed_ms = 200.0 / 3.6
    pressure = 0.5 * AIR_DENSITY * speed_ms * speed_ms
    expected = pressure * 2.15 * (0.425 - 0.4015)

    difference = downforce_difference_n(
        z4.aero,
        200.0,
        {"WING_2": 5.0},
        {"WING_2": 6.0},
    )

    assert difference == pytest.approx(expected)
    assert difference == pytest.approx(96.0, abs=2.0)
