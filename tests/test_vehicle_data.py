"""Tests for what the car declares about its tyres, its engine and its brakes."""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import read_car, read_car_file
from acautotune.ac.powertrain import read_powertrain
from acautotune.ac.tables import Table, read_table
from acautotune.ac.tyres import read_tyres

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
HAS_AC = (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir()

pytestmark = pytest.mark.skipif(not HAS_AC, reason="Assetto Corsa is not installed")


def _reader():
    """Read any of the car's own files, loose or out of the packed archive."""

    def read(filename: str) -> str | None:
        return read_car_file(AC_ROOT, "bmw_z4_gt3", filename)

    return read


def test_a_table_is_read_between_its_points() -> None:
    table = read_table("0|10\n5|20\n10|40\n")

    assert table.at(0.0) == pytest.approx(10.0)
    assert table.at(2.5) == pytest.approx(15.0)
    assert table.at(7.5) == pytest.approx(30.0)
    assert table.at(10.0) == pytest.approx(40.0)
    assert table.at(-1.0) == pytest.approx(10.0)
    assert table.at(99.0) == pytest.approx(40.0)


def test_a_table_with_nothing_in_it_says_nothing() -> None:
    assert read_table(None).at(3.0) == 0.0
    assert read_table("not a table").at(3.0) == 0.0
    assert Table().at(3.0) == 0.0


def test_the_tyres_of_the_car_are_read_from_its_own_file() -> None:
    tyres = read_tyres(_reader())

    front = next(tyre for tyre in tyres if tyre.axle == "front")
    rear = next(tyre for tyre in tyres if tyre.axle == "rear")

    assert front.compound == "Slick Soft"
    assert front.radius_m == pytest.approx(0.340)
    assert front.ideal_pressure == pytest.approx(26.0)
    assert front.static_pressure == pytest.approx(16.0)
    assert front.reference_load_n == pytest.approx(3768.0)
    assert rear.radius_m == pytest.approx(0.3525)


def test_the_grip_curve_of_the_compound_is_the_cars_own_table() -> None:
    """The car writes how much grip the compound has against its temperature."""
    tyres = read_tyres(_reader())

    front = next(tyre for tyre in tyres if tyre.axle == "front")

    assert front.performance_curve.at(80.0) == pytest.approx(1.0)
    assert front.performance_curve.at(0.0) == pytest.approx(0.70)


def test_the_engine_curve_is_read_from_the_cars_own_file() -> None:
    powertrain = read_powertrain(_reader())

    assert powertrain.engine.limiter_rpm == pytest.approx(8750.0)
    assert powertrain.engine.torque_at(0.0) == pytest.approx(100.0)
    assert powertrain.engine.torque_at(3000.0) == pytest.approx(327.0)


def test_the_gears_are_read_from_the_cars_own_file() -> None:
    powertrain = read_powertrain(_reader())

    assert powertrain.drivetrain.drive_type == "RWD"
    assert powertrain.drivetrain.gear_count == 6
    assert powertrain.drivetrain.gears[0] == pytest.approx(2.5)
    assert powertrain.drivetrain.gears[5] == pytest.approx(0.8571)
    assert powertrain.drivetrain.final_ratio == pytest.approx(4.5)
    assert powertrain.drivetrain.ratio_in(2) == pytest.approx(2.0)
    assert powertrain.drivetrain.ratio_in(0) == pytest.approx(2.5)


def test_the_brakes_are_read_from_the_cars_own_file() -> None:
    powertrain = read_powertrain(_reader())

    assert powertrain.brakes.max_torque_nm == pytest.approx(4000.0)
    assert powertrain.brakes.front_share == pytest.approx(0.72)
    assert powertrain.brakes.rear_share == pytest.approx(0.28)


def test_the_car_is_read_with_its_own_mass() -> None:
    car = read_car(AC_ROOT, "bmw_z4_gt3")

    assert car.mass_kg == pytest.approx(1305.0)
    assert car.wheelbase_m == pytest.approx(2.51)
