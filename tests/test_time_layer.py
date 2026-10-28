"""Tests for the time layer: the reference, the model and the comparison.

The model is measured against a lap the car actually drove, so most of what
is tested here is that it says the same thing as the measurement, and that a
change of wing moves the lap time the way the physics says it should.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.aero import Aero, Wing
from acautotune.ac.cars import CarSpec, SetupParameter
from acautotune.ac.powertrain import Brakes, Drivetrain, Engine, Powertrain
from acautotune.ac.setups import SetupValues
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


def _spec_for(vehicle: Vehicle, ride_height: bool = False) -> CarSpec:
    """The declaration of the test car: the adjustments it offers."""
    parameters = {
        "WING_2": SetupParameter(
            key="WING_2",
            name="Rear wing",
            tab="AERO",
            minimum=0.0,
            maximum=14.0,
            step=1.0,
            show_clicks=0,
            help_key="",
        )
    }
    if ride_height:
        # the game stores the ride height as a mark, ten units to the mark,
        # and one unit is a tenth of a millimetre in the car's own terms
        parameters["ROD_LENGTH_LR"] = SetupParameter(
            key="ROD_LENGTH_LR",
            name="Height LR",
            tab="SUSPENSIONS",
            minimum=-200.0,
            maximum=300.0,
            step=10.0,
            show_clicks=2,
            help_key="",
        )
        parameters["ROD_LENGTH_RR"] = SetupParameter(
            key="ROD_LENGTH_RR",
            name="Height RR",
            tab="SUSPENSIONS",
            minimum=-200.0,
            maximum=300.0,
            step=10.0,
            show_clicks=2,
            help_key="",
        )
    return CarSpec(
        car_id=vehicle.car_id,
        root=Path("."),
        parameters=parameters,
        compounds=(),
        source="test",
        mass_kg=vehicle.mass_kg,
        aero=vehicle.aero,
    )


def _setup_for_spec(_vehicle, ride_height: bool = False) -> SetupValues:
    values = {"WING_2": 5.0}
    if ride_height:
        values["ROD_LENGTH_LR"] = 40.0
        values["ROD_LENGTH_RR"] = 40.0
    return SetupValues(values=values)


def _height_sensitive_vehicle() -> Vehicle:
    """A car with a wing whose lift is written against the ride height.

    The table is the shape the real cars use: the force is highest when the
    car is close to the ground and falls away as it rises, and there is a
    window below which the wing stalls and makes almost nothing.
    """
    wing = Wing(
        name="DIFFUSER",
        section="WING_3",
        angle_deg=1.0,
        chord_m=1.0,
        span_m=2.0,
        position_m=(0.0, -0.31, -0.150),
        cl_gain=1.0,
        cd_gain=1.0,
        lift=Table(points=((0.0, 0.435), (20.0, 0.435))),
        drag=Table(points=((0.0, 0.0), (20.0, 0.0))),
        height_lift=Table(
            points=((0.0, 0.0), (0.035, 0.2), (0.040, 1.06), (0.075, 0.99), (0.095, 0.50), (0.155, 0.0))
        ),
    )
    aero = Aero(car_id="test", wings=(wing,))
    powertrain = Powertrain(
        engine=Engine(
            torque_nm=Table(points=((0.0, 400.0), (9000.0, 400.0))),
            limiter_rpm=8750,
            idle_rpm=2100,
        ),
        drivetrain=Drivetrain(
            drive_type="RWD",
            gear_count=6,
            gears=(2.5, 2.0, 1.5, 1.2, 1.0, 0.85),
            final_ratio=4.5,
        ),
        brakes=Brakes(max_torque_nm=4000.0, front_share=0.72),
    )
    return Vehicle(
        car_id="test",
        mass_kg=1300.0,
        aero=aero,
        powertrain=powertrain,
        tyre_radius_m=0.34,
        rod_length_m={"rear": 0.020},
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


def test_the_height_a_wing_sits_at_moves_the_downforce() -> None:
    """A wing whose aero table is written against the ride height makes more
    downforce when the car sits closer to the ground, and the lap time
    follows."""
    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _height_sensitive_vehicle()
    angles = {"WING_3": 1.0}
    base = {"WING_3": 0.075}
    low = {"WING_3": 0.045}

    low_car = predict(reference, vehicle, angles, angles, base, low)
    high_car = predict(reference, vehicle, angles, angles, base, base)

    assert low_car.lap_time_s < high_car.lap_time_s


def test_the_height_of_a_wing_that_has_no_table_changes_nothing() -> None:
    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _vehicle()
    angles = {"WING_2": 5.0}

    lowered = predict(reference, vehicle, angles, angles, {"WING_2": 0.075}, {"WING_2": 0.045})
    as_it_was = predict(reference, vehicle, angles, angles, {"WING_2": 0.075}, {"WING_2": 0.075})

    assert lowered.lap_time_s == pytest.approx(as_it_was.lap_time_s)


def test_the_pricer_prices_a_ride_height_change_through_the_cars_table() -> None:
    """A ride height step is priced, and the two directions are not the same
    price: the aero table is not a straight line.

    The values are the ones the game stores, which for this adjustment are
    marks: mark 40 is the 200 the car is assembled at.
    """
    from acautotune.optimization.pricing import make_pricer

    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _height_sensitive_vehicle()
    spec = _spec_for(vehicle, ride_height=True)
    setup = _setup_for_spec(vehicle, ride_height=True)
    pricer = make_pricer(reference, vehicle, spec, setup, {"rear": 0.075}, yardstick_s=0.5)

    lowered = pricer.worth("ROD_LENGTH_LR", 40.0, 39.0)
    raised = pricer.worth("ROD_LENGTH_LR", 40.0, 41.0)

    assert lowered is not None
    assert raised is not None
    assert lowered < 0.0 < raised


def test_the_pricer_refuses_a_ride_height_whose_unit_is_not_settled() -> None:
    """Without a scale the height cannot be worked out, and the model says so
    rather than pricing a number it does not have."""
    from dataclasses import replace

    from acautotune.optimization.pricing import make_pricer

    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _height_sensitive_vehicle()
    bare = replace(vehicle, rod_length_m={})
    spec = _spec_for(vehicle, ride_height=True)
    setup = _setup_for_spec(vehicle, ride_height=True)
    pricer = make_pricer(reference, bare, spec, setup, {"rear": 0.075}, yardstick_s=0.5)

    assert pricer.worth("ROD_LENGTH_LR", 40.0, 39.0) is None


def test_a_change_that_costs_more_than_the_yardstick_is_refused_with_a_reason() -> None:
    """The reason names the cost and the yardstick, so the driver can see
    what overruled the rule book and by how much."""
    from acautotune.optimization.pricing import make_pricer

    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _height_sensitive_vehicle()
    spec = _spec_for(vehicle, ride_height=True)
    setup = _setup_for_spec(vehicle, ride_height=True)
    # a yardstick small enough that raising the car clears it
    pricer = make_pricer(reference, vehicle, spec, setup, {"rear": 0.075}, yardstick_s=1e-6)

    worth = pricer.worth("ROD_LENGTH_LR", 40.0, 41.0)
    reason = pricer.refusal("ROD_LENGTH_LR", 40.0, 41.0)

    assert worth is not None and worth > 0.0
    assert reason is not None
    assert "the time layer" in reason
    assert f"{worth:.3f}" in reason


def test_a_change_inside_the_yardstick_is_not_refused() -> None:
    """A difference the lap time makes on its own is the driving, and the
    driving is not a reason to refuse anything."""
    from acautotune.optimization.pricing import make_pricer

    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _height_sensitive_vehicle()
    spec = _spec_for(vehicle, ride_height=True)
    setup = _setup_for_spec(vehicle, ride_height=True)
    # a yardstick wide enough to swallow the change
    pricer = make_pricer(reference, vehicle, spec, setup, {"rear": 0.075}, yardstick_s=10.0)

    assert pricer.refusal("ROD_LENGTH_LR", 40.0, 41.0) is None


def test_a_log_with_no_counted_lap_is_refused() -> None:
    log = TelemetryLog(path=Path("synthetic.csv"), columns=COLUMNS, rows=[], meta={})

    with pytest.raises(ReferenceError):
        measure_reference(log, "test", "test_track")


def test_the_pricer_prices_a_wing_change() -> None:
    """The plan carries what the time layer says a wing change is worth."""
    from acautotune.diagnosis.classify import Diagnosis, Symptom
    from acautotune.diagnosis.playbook import plan
    from acautotune.optimization.pricing import make_pricer

    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _vehicle()
    spec = _spec_for(vehicle)
    setup = _setup_for_spec(vehicle)
    pricer = make_pricer(reference, vehicle, spec, setup, yardstick_s=0.5)

    assert pricer.worth("WING_2", 5.0, 6.0) is not None
    # the change is smaller than the yardstick, so it is not refused
    assert pricer.refusal("WING_2", 5.0, 6.0) is None

    class FakeDiagnosis(Diagnosis):
        def __init__(self) -> None:
            super().__init__(
                symptoms=(
                    Symptom(
                        symptom_class="understeer",
                        persists=True,
                        confidence=0.9,
                    ),
                ),
                reason="",
                measurements=(),
            )

    result = plan(spec, setup, FakeDiagnosis(), price=pricer)
    assert result.made
    assert result.worth_s is not None
    assert result.worth_s < 0.0


def test_the_pricer_is_silent_about_what_it_cannot_price() -> None:
    """An adjustment the model has nothing to say about is neither priced
    nor refused: it is left to the rule book."""
    from acautotune.optimization.pricing import make_pricer

    reference = measure_reference(_log(), "test", "test_track")
    vehicle = _vehicle()
    spec = _spec_for(vehicle)
    setup = _setup_for_spec(vehicle)
    pricer = make_pricer(reference, vehicle, spec, setup, yardstick_s=0.5)

    assert pricer.worth("ARB_FRONT", 3.0, 4.0) is None
    assert pricer.refusal("ARB_FRONT", 3.0, 4.0) is None
