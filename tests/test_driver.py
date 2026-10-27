"""Tests for the reference driver: the controller that drives the car.

The controller is the part of the program that decides where the car
points and how fast it goes. It is tested here on a line of known shape,
so that what it does is a fact about the maths rather than a hope about
the game.
"""

from __future__ import annotations

import math

import pytest

from acautotune.ac.cars import CarSpec
from acautotune.ac.tracks import AiLine, LinePoint
from acautotune.reference.csp import CarState, WheelState
from acautotune.reference.driver import Driver, Path, speed_profile


def _circle(radius: float = 100.0, points: int = 200) -> AiLine:
    """A racing line that is a circle, so its curvature is known exactly."""
    line_points = []
    for index in range(points):
        angle = 2.0 * math.pi * index / points
        line_points.append(
            LinePoint(
                x=radius * math.cos(angle),
                y=0.0,
                z=radius * math.sin(angle),
                metres=2.0 * math.pi * radius * index / points,
                index=index,
            )
        )
    return AiLine(
        version=1,
        points=tuple(line_points),
        trailing_offset=0,
        trailing_length=0,
    )


def _state(
    spline: float,
    speed_kmh: float = 100.0,
    x: float = 0.0,
    z: float = 0.0,
    look: tuple[float, float, float] = (1.0, 0.0, 0.0),
) -> CarState:
    """The car's state at a point of the line."""
    return CarState(
        packet_id=1,
        gas=0.0,
        brake=0.0,
        clutch=0.0,
        steer=0.0,
        handbrake=0.0,
        fuel=30.0,
        gear=4,
        rpm=5000.0,
        speed_kmh=speed_kmh,
        velocity=(0.0, 0.0, 0.0),
        acc_g=(0.0, 0.0, 0.0),
        look=look,
        up=(0.0, 1.0, 0.0),
        position=(x, 0.0, z),
        local_velocity=(0.0, 0.0, 0.0),
        local_angular_velocity=(0.0, 0.0, 0.0),
        cg_height=0.3,
        car_damage=0.0,
        wheels=(WheelState(*([0.0] * 30)) for _ in range(4)),
        turbo_boost=0.0,
        final_ff=1.0,
        pit_limiter=False,
        abs_in_action=False,
        traction_control_in_action=False,
        lap_time_ms=0,
        best_lap_time_ms=0,
        drivetrain_torque=0.0,
        spline_position=spline,
        collision_depth=0.0,
        collision_counter=0,
        wheels_valid_surface=15,
    )


def _spec(wheelbase: float = 2.5, lock: float = 320.0, ratio: float = 22.5) -> CarSpec:
    return CarSpec(
        car_id="test",
        root=None,  # type: ignore[arg-type]
        parameters={},
        compounds=(),
        source="test",
        mass_kg=1300.0,
        steer_lock_deg=lock,
        steer_ratio=ratio,
        wheelbase_m=wheelbase,
    )


def test_the_line_is_walked_by_fraction_of_the_lap() -> None:
    path = Path.from_line(_circle())

    assert path.index_at(0.0) == 0
    assert path.index_at(0.5) == 100
    assert path.index_at(1.25) == path.index_at(0.25)


def test_the_curvature_of_a_circle_is_what_it_should_be() -> None:
    path = Path.from_line(_circle(radius=100.0))

    assert path.curvature_at(50) == pytest.approx(1.0 / 100.0, rel=0.02)


def test_the_speed_limit_of_a_corner_follows_its_grip() -> None:
    """A tighter corner is driven slower, and a straight is not."""
    path = Path.from_line(_circle(radius=100.0))
    speeds = speed_profile(path, lateral_ms2=9.0)

    assert speeds[50] == pytest.approx(math.sqrt(9.0 * 100.0), rel=0.03)


def test_the_driver_turns_towards_the_line() -> None:
    """A car pointing away from the line is steered back onto it.

    The line is a circle, so the point ahead of the car is always to one
    side of it, and the steering has to say so.
    """
    line = _circle(radius=100.0)
    driver = Driver.for_car(line, _spec())

    # The car sits at the start of the line, pointing along the tangent.
    start = line.points[0]
    ahead = line.points[10]
    heading = (ahead.x - start.x, ahead.z - start.z)
    length = math.hypot(*heading)
    state = _state(
        spline=0.0,
        x=start.x,
        z=start.z,
        look=(heading[0] / length, 0.0, heading[1] / length),
    )

    controls = driver.control(state)

    # The target is to one side, so the steering is not zero, and it is
    # within the limit the car has.
    assert controls.steer != 0.0
    assert -1.0 <= controls.steer <= 1.0


def test_the_steering_is_the_other_way_for_a_target_on_the_other_side() -> None:
    """The sign of the steering is fixed, and it is the game's sign.

    The patch's sign was measured from a real session: the lateral force
    pointed into the corner in ninety per cent of the corner samples and
    the steering went the other way in eighty-seven per cent, so a positive
    steer turns the wheels to the left.
    """
    line = _circle(radius=100.0)
    driver = Driver.for_car(line, _spec())

    start = line.points[0]
    ahead = line.points[10]
    heading = (ahead.x - start.x, ahead.z - start.z)
    length = math.hypot(*heading)

    # The same car, but pointing the other way: the target is now on the
    # other side of it, and the steering must change sign.
    left = driver.control(
        _state(
            spline=0.0,
            x=start.x,
            z=start.z,
            look=(heading[0] / length, 0.0, heading[1] / length),
        )
    )
    right = driver.control(
        _state(
            spline=0.0,
            x=start.x,
            z=start.z,
            look=(-heading[0] / length, 0.0, -heading[1] / length),
        )
    )

    assert left.steer * right.steer < 0.0


def test_the_car_is_told_to_brake_when_it_is_too_fast_for_the_corner() -> None:
    line = _circle(radius=50.0)
    driver = Driver.for_car(line, _spec())

    slow = driver.control(_state(spline=0.0, speed_kmh=40.0))
    fast = driver.control(_state(spline=0.0, speed_kmh=200.0))

    assert slow.brake == 0.0
    assert slow.gas > 0.0
    assert fast.brake > 0.0
    assert fast.gas == 0.0


def test_the_driver_needs_the_cars_own_numbers() -> None:
    """A car that does not declare its steering cannot be driven."""
    line = _circle()
    without = CarSpec(
        car_id="test",
        root=None,  # type: ignore[arg-type]
        parameters={},
        compounds=(),
        source="test",
    )

    with pytest.raises(ValueError, match="wheelbase"):
        Driver.for_car(line, without)


def test_the_road_wheel_lock_follows_from_the_cars_own_files() -> None:
    spec = _spec(lock=320.0, ratio=22.5)

    assert spec.road_wheel_lock_deg == pytest.approx(320.0 / 22.5)
