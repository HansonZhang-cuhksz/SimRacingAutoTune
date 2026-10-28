from __future__ import annotations

import math
from dataclasses import dataclass

from .reference import Reference
from .vehicle import Vehicle


@dataclass(frozen=True)
class Profile:
    """One lap worked out by the model: the speeds and the time they take."""

    speeds_ms: tuple[float, ...]
    lap_time_s: float
    downforce_n: tuple[float, ...] = ()
    notes: tuple[str, ...] = ()


def solve(
    reference: Reference,
    vehicle: Vehicle,
    base_angles: dict[str, float],
    angles: dict[str, float],
    base_heights: dict[str, float] | None = None,
    heights: dict[str, float] | None = None,
) -> Profile:
    """Work out the lap the car would run with a setup.

    The measured lap is the reference: the path the reference driver took and
    the speeds it took it at. The model works out what the car can do at each
    point of that path with the setup in front of it.

    Three things move when the setup moves:

    * the downforce, which is the car's own aero table at the new angles and
      the new heights, and with it the load the tyres carry and the speed the
      car can hold through a corner;
    * the drag, which is the same table, and with it how hard the car can
      pull and how fast it can go;
    * nothing else. A change that does not touch the aero does not move the
      lap time in this model, and saying so is part of the answer.

    The corner speeds of the measured lap are scaled by the change in the
    load, because a cornering speed goes with the square root of the load on
    the tyres. The braking and the traction are then re-solved on the new
    profile, so that the braking point moves when the corner it leads to
    moves.
    """
    count = len(reference.speeds_ms)
    if count < 2:
        raise ValueError("the reference holds too few points to work out a lap")

    distances = reference.distances_m
    mass = vehicle.mass_kg if vehicle.mass_kg > 0.0 else 1.0

    downforce_base: list[float] = []
    downforce_new: list[float] = []
    drag_base: list[float] = []
    drag_new: list[float] = []
    for index in range(count):
        speed = reference.speeds_ms[index]
        downforce_base.append(vehicle.downforce_n(speed, base_angles, base_heights))
        downforce_new.append(vehicle.downforce_n(speed, angles, heights))
        drag_base.append(vehicle.drag_n(speed, base_angles, base_heights))
        drag_new.append(vehicle.drag_n(speed, angles, heights))

    # The corner speeds: the same fraction of the same limit, with the load
    # the new setup gives the tyres.
    speeds: list[float | None] = []
    for index in range(count):
        if reference.governing[index] != "corner":
            speeds.append(None)
            continue
        speed = reference.speeds_ms[index]
        base_load = vehicle.weight_n() + downforce_base[index]
        new_load = vehicle.weight_n() + downforce_new[index]
        if base_load <= 0.0:
            speeds.append(speed)
            continue
        speeds.append(speed * math.sqrt(new_load / base_load))

    # The braking: backwards. The capability the car showed is what it can
    # do, and the drag it now has to push through is added to it, because a
    # wing that adds drag also helps the car stop.
    ahead_speed: float | None = None
    ahead_distance = 0.0
    for index in range(count - 1, -1, -1):
        if index + 1 < count:
            ahead_distance += distances[index + 1] - distances[index]
        kind = reference.governing[index]
        if kind == "traction":
            continue
        if ahead_speed is None:
            continue
        capability = reference.braking.at(reference.speeds_ms[index])
        capability += (drag_new[index] - drag_base[index]) / mass
        if capability <= 0.0:
            continue
        allowed = math.sqrt(max(0.0, ahead_speed * ahead_speed + 2.0 * capability * ahead_distance))
        if kind == "corner":
            speeds[index] = min(speeds[index] or allowed, allowed)
        else:
            speeds[index] = allowed
        ahead_speed = speeds[index]
        ahead_distance = 0.0

    # The traction: forwards. The capability the car showed is what it can
    # do, less the drag it now has to push through, and no more than the
    # engine and the gears can make.
    behind_speed: float | None = None
    behind_distance = 0.0
    for index in range(count):
        if index > 0:
            behind_distance += distances[index] - distances[index - 1]
        kind = reference.governing[index]
        if kind == "corner":
            behind_speed = speeds[index]
            behind_distance = 0.0
            continue
        if behind_speed is None:
            continue
        capability = reference.traction.at(reference.speeds_ms[index])
        capability -= (drag_new[index] - drag_base[index]) / mass
        power = vehicle.drive_force_n(reference.speeds_ms[index]) / mass
        capability = min(capability, power)
        if capability <= 0.0:
            continue
        allowed = math.sqrt(
            max(0.0, behind_speed * behind_speed + 2.0 * capability * behind_distance)
        )
        if kind == "traction":
            speeds[index] = allowed
        behind_speed = speeds[index]
        behind_distance = 0.0

    # Whatever is still open keeps the speed the car had there.
    for index in range(count):
        if speeds[index] is None:
            speeds[index] = reference.speeds_ms[index]

    final = tuple(max(0.5, value) for value in speeds)  # type: ignore[arg-type]
    lap_time = 0.0
    for index in range(count):
        step = distances[index] - (distances[index - 1] if index else 0.0)
        lap_time += step / final[index]

    return Profile(
        speeds_ms=final,
        lap_time_s=lap_time,
        downforce_n=tuple(downforce_new),
    )
