"""Tests for the time layer: the reference, the model and the comparison.

The model is measured against a lap the car actually drove, so most of what
is tested here is that it says the same thing as the measurement, and that a
change of wing moves the lap time the way the physics says it should.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.aero import Aero, Wing
from acautotune.ac.powertrain import Brakes, Drivetrain, Engine, Powertrain
from acautotune.ac.tables import Table
from acautotune.optimization.evaluate import compare, predict
from acautotune.optimization.profile import solve
from acautotune.optimization.reference import ReferenceError, measure_reference
from acautotune.optimization.vehicle import Vehicle
from acautotune.telemetry.ingest import TelemetryLog

COLUMNS = [
    "time_s",
    "spline_position",
    "acc_g_0",
    "acc_g_1",
    "acc_g_2",
    "speed_kmh",
    "brake",
    "gas",
    "local_angular_velocity_1",
    "load_FL",
    "load_FR",
    "load_RL",
    "load_RR",
    "lap_count",
    "last_lap_ms",
    "lap_invalidated",
]

LAP_TIME_MS = 20000.0
SPEED_KMH = 144.0
CURVATURE = 0.01


def _lap(number: int, offset: float, rows: int = 1000) -> list[list[float | None]]:
    """One lap at a constant speed round a corner of a known radius."""
    out: list[list[float | None]] = []
    for step in range(rows):
        fraction = step / rows
        committed = step > 0
        out.append(
            [
                offset + step * 0.02,
                fraction,
                1.0,
                0.0,
                0.0,
                SPEED_KMH,
                0.0,
                1.0,
                CURVATURE * SPEED_KMH / 3.6,
                3000.0,
                3000.0,
                3000.0,
                3000.0,
                float(number - 1) if committed else float(max(number - 2, 0)),
                LAP_TIME_MS if committed else 0.0,
                0.0,
            ]
        )
    return out


def _log(laps: int = 3) -> TelemetryLog:
    rows: list[list[float | None]] = []
    time = 0.0
    for number in range(1, laps + 1):
        rows.extend(_lap(number, time))
        time += 2.0
    return TelemetryLog(path=Path("synthetic.csv"), columns=COLUMNS, rows=rows, meta={})


def _vehicle(lift_per_degree: float = 0.2) -> Vehicle:
    """A car with one wing whose lift grows with the angle it is set at."""
    aero = Aero(
        car_id="test",
        wings=(
            Wing(
                name="REAR",
                section="WING_2",
                angle_deg=5.0,
                chord_m=1.0,
                span_m=2.0,
                position_m=(0.0, 0.5, -1.8),
                cl_gain=1.0,
                cd_gain=1.0,
                lift=Table(points=((0.0, 0.0), (20.0, lift_per_degree * 20.0))),
                drag=Table(points=((0.0, 0.02), (20.0, 0.02))),
            ),
        ),
    )
    powertrain = Powertrain(
        engine=Engine(torque_nm=Table(points=((0.0, 400.0), (9000.0, 400.0))), limiter_rpm=8750, idle_rpm=2100),
        drivetrain=Drivetrain(drive_type="RWD", gear_count=6, gears=(2.5, 2.0, 1.5, 1.2, 1.0, 0.85), final_ratio=4.5),
        brakes=Brakes(max_torque_nm=4000.0, front_share=0.72),
    )
    return Vehicle(
        car_id="test",
        mass_kg=1300.0,
        aero=aero,
        powertrain=powertrain,
        tyre_radius_m=0.34,
    )


def test_the_reference_is_measured_from_the_lap_the_game_counted() -> None:
    reference = measure_reference(_log(), "test", "test_track")

    assert reference.lap_time_s == pytest.approx(20.0)
    assert reference.length_m == pytest.approx(800.0, abs=5.0)
    assert reference.governing
    assert set(reference.governing) <= {"corner", "brake", "traction"}


def test_the_path_comes_from_the_yaw_rate_the_car_turned_at() -> None:
    reference = measure_reference(_log(), "test", "test_track")

    assert reference.curvature
    assert reference.curvature[10] == pytest.approx(CURVATURE, rel=0.2)


def test_the_model_reproduces_the_lap_it_was_measured_against() -> None:
    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _vehicle()
    angles = {"WING_2": 5.0}

    profile = solve(reference, vehicle, angles, angles)

    assert profile.lap_time_s == pytest.approx(reference.lap_time_s, rel=0.01)


def test_more_downforce_makes_the_lap_faster() -> None:
    """The corner speed goes with the square root of the load on the tyres."""
    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _vehicle()
    base = {"WING_2": 5.0}

    before = predict(reference, vehicle, base, base)
    after = predict(reference, vehicle, base, {"WING_2": 6.0})

    assert before.lap_time_s == pytest.approx(reference.lap_time_s, rel=0.01)
    assert after.lap_time_s < before.lap_time_s


def test_a_wing_that_makes_no_lift_changes_nothing() -> None:
    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _vehicle(lift_per_degree=0.0)
    angles = {"WING_2": 5.0}

    comparison = compare(reference, vehicle, angles, {"WING_2": 6.0})

    assert comparison.delta_s == pytest.approx(0.0, abs=1e-9)


def test_a_change_that_does_not_touch_the_air_moves_nothing() -> None:
    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _vehicle()
    angles = {"WING_2": 5.0}

    comparison = compare(reference, vehicle, angles, angles)

    assert comparison.delta_s == pytest.approx(0.0)


def test_a_log_with_no_counted_lap_is_refused() -> None:
    log = TelemetryLog(path=Path("synthetic.csv"), columns=COLUMNS, rows=[], meta={})

    with pytest.raises(ReferenceError):
        measure_reference(log, "test", "test_track")
