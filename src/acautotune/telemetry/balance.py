"""The car's steady-state behaviour, measured from a session's log.

A race engineer does not judge a car on the whole session. They look at
the corners where the car is doing its work, with the wheels on the road,
and they ignore the lap that went wrong. This module does the same: for
each lap it measures what the car was doing in the corners, on the brakes
and on the power, and leaves out every sample where a kerb, a contact or
a spin means the number belongs to the driver rather than to the car.

The measures are deliberately ratios and differences, never absolute
values, because the game's slip-angle channel has no unit this tool
knows. The ratio of the front axle's slip to the rear axle's means the
same thing whether that channel is in degrees, in radians or in
something the game invented, and it is the ratio that says whether the
car pushes or steers. The one exception is the braking load, which is a
force in newtons and can be compared with the brake bias the car itself
declares.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .features import (
    KERB_G,
    WHEEL_OFF_ROAD_N,
    Lap,
    SessionAnalysis,
    analyse,
    corner_columns,
)
from .ingest import TelemetryLog

#: The lateral acceleration above which a corner is worth measuring.
CORNER_G = 0.8

#: The speed below which a slip angle is noise and a kerb is the whole story.
MIN_SPEED_KMH = 60.0

#: The brake pressure above which the car is braking.
BRAKING_BRAKE = 0.4

#: The throttle above which the car is driving on the power.
POWER_GAS = 0.6

#: The lateral acceleration below which the car is going straight.
STRAIGHT_G = 0.5


@dataclass(frozen=True)
class LapBalance:
    """What the car did in one lap.

    The slip figures are in the game's own undeclared units; the ratios
    between them are not, which is why the ratios are the measures and the
    raw numbers are only kept for the record.
    """

    number: int
    lap_time_s: float
    understeer_ratio: float | None
    front_slip: float | None
    rear_slip: float | None
    front_roll_share: float | None
    braking_front_share: float | None
    braking_front_slip: float | None
    braking_rear_slip: float | None
    power_rear_slip: float | None
    bottoming_events: int
    corner_samples: int
    clean_samples: int

    @property
    def clean_fraction(self) -> float:
        """The share of the lap's samples that were about the car."""
        if self.clean_samples <= 0:
            return 0.0
        return self.corner_samples / self.clean_samples


@dataclass(frozen=True)
class BalanceReport:
    """The session's balance, and the per-lap evidence behind it."""

    laps: tuple[LapBalance, ...]
    pace_variation: float
    understeer_ratio: float | None
    front_roll_share: float | None
    braking_front_share: float | None
    power_rear_slip: float | None
    bottoming_events: int = 0

    def attribute(self, name: str) -> tuple[float, ...]:
        """The per-lap values of one measure, for the ones that have it."""
        values = []
        for lap in self.laps:
            value = getattr(lap, name)
            if value is not None:
                values.append(value)
        return tuple(values)

    def correlation_with_pace(self, name: str) -> float | None:
        """How closely a measure follows the lap time.

        A measure that moves with the pace belongs to the driving. A
        measure that stays put while the pace changes belongs to the car.
        That is the difference requirement R5 turns on, and it is why the
        measure has to be taken per lap.
        """
        pairs = [
            (lap.lap_time_s, getattr(lap, name))
            for lap in self.laps
            if getattr(lap, name) is not None
        ]
        if len(pairs) < 4:
            return None
        times = [pair[0] for pair in pairs]
        values = [float(pair[1]) for pair in pairs]
        mean_time = sum(times) / len(times)
        mean_value = sum(values) / len(values)
        numerator = sum(
            (times[i] - mean_time) * (values[i] - mean_value) for i in range(len(pairs))
        )
        spread_time = math.sqrt(sum((t - mean_time) ** 2 for t in times))
        spread_value = math.sqrt(sum((v - mean_value) ** 2 for v in values))
        if spread_time == 0 or spread_value == 0:
            return None
        return numerator / (spread_time * spread_value)


def _column(log: TelemetryLog, name: str) -> list[float]:
    """A channel as a plain list of floats, empty when the log lacks it."""
    if not log.has(name):
        return []
    return [0.0 if value is None else float(value) for value in log.column(name)]


def _is_clean(
    loads: list[list[float]],
    vertical: list[float],
    speed: list[float],
    row: int,
) -> bool:
    """Whether a sample is about the car rather than about a kerb.

    A kerb strike takes a wheel off the ground and throws the loads
    around by more than any setup change does, so a sample where that has
    happened says nothing about the car's balance.
    """
    if loads:
        for corner in loads:
            if corner[row] < WHEEL_OFF_ROAD_N:
                return False
    if vertical and abs(vertical[row]) > KERB_G:
        return False
    return not (speed and speed[row] < MIN_SPEED_KMH)


def measure_lap(
    log: TelemetryLog,
    lap: Lap,
    loads: list[list[float]],
    slip: list[list[float]],
    vertical: list[float],
    speed: list[float],
    brake: list[float],
    gas: list[float],
    lateral: list[float],
) -> LapBalance:
    """Measure one lap.

    The slip columns are the four corners in front-left order, and the
    load columns likewise, so the front axle is the first pair and the
    rear the second.
    """
    front_slip_total = rear_slip_total = 0.0
    slip_samples = 0
    front_roll = rear_roll = 0.0
    roll_samples = 0
    braking_front_load = braking_rear_load = 0.0
    braking_samples = 0
    braking_front_slip = braking_rear_slip = 0.0
    braking_slip_samples = 0
    power_rear_slip = 0.0
    power_samples = 0
    clean = 0
    corners = 0

    for row in range(lap.start_row, min(lap.end_row + 1, len(speed))):
        if not _is_clean(loads, vertical, speed, row):
            continue
        clean += 1
        g = abs(lateral[row]) if lateral else 0.0

        if g > CORNER_G and slip and len(slip) == 4:
            corners += 1
            front_slip_total += (abs(slip[0][row]) + abs(slip[1][row])) / 2.0
            rear_slip_total += (abs(slip[2][row]) + abs(slip[3][row])) / 2.0
            slip_samples += 1
            if loads and len(loads) == 4:
                front_roll += abs(loads[0][row] - loads[1][row]) / g
                rear_roll += abs(loads[2][row] - loads[3][row]) / g
                roll_samples += 1

        if brake and brake[row] > BRAKING_BRAKE:
            if loads and len(loads) == 4:
                braking_front_load += loads[0][row] + loads[1][row]
                braking_rear_load += loads[2][row] + loads[3][row]
                braking_samples += 1
            if slip and len(slip) == 4:
                braking_front_slip += (abs(slip[0][row]) + abs(slip[1][row])) / 2.0
                braking_rear_slip += (abs(slip[2][row]) + abs(slip[3][row])) / 2.0
                braking_slip_samples += 1

        if gas and gas[row] > POWER_GAS and g < STRAIGHT_G and slip and len(slip) == 4:
            power_rear_slip += (abs(slip[2][row]) + abs(slip[3][row])) / 2.0
            power_samples += 1

    understeer = None
    front_slip_mean = rear_slip_mean = None
    if slip_samples:
        front_slip_mean = front_slip_total / slip_samples
        rear_slip_mean = rear_slip_total / slip_samples
        if rear_slip_mean > 1e-9:
            understeer = front_slip_mean / rear_slip_mean

    roll_share = None
    if roll_samples and (front_roll + rear_roll) > 0:
        roll_share = front_roll / (front_roll + rear_roll)

    braking_share = None
    if braking_samples:
        total = braking_front_load + braking_rear_load
        if total > 0:
            braking_share = braking_front_load / total

    brake_front_slip_mean = brake_rear_slip_mean = None
    if braking_slip_samples:
        brake_front_slip_mean = braking_front_slip / braking_slip_samples
        brake_rear_slip_mean = braking_rear_slip / braking_slip_samples

    return LapBalance(
        number=lap.number,
        lap_time_s=lap.lap_time_s,
        understeer_ratio=understeer,
        front_slip=front_slip_mean,
        rear_slip=rear_slip_mean,
        front_roll_share=roll_share,
        braking_front_share=braking_share,
        braking_front_slip=brake_front_slip_mean,
        braking_rear_slip=brake_rear_slip_mean,
        power_rear_slip=power_rear_slip / power_samples if power_samples else None,
        bottoming_events=lap.bottoming_events,
        corner_samples=corners,
        clean_samples=clean,
    )


def measure(log: TelemetryLog, session: SessionAnalysis | None = None) -> BalanceReport:
    """Measure the balance of a session.

    Only the laps the game counted are measured: a lap the game did not
    count is a run from the pits, and its numbers say nothing about the
    car.
    """
    if session is None:
        session = analyse(log)

    loads = [_column(log, name) for name in corner_columns(log, "load")]
    slip = [_column(log, name) for name in corner_columns(log, "slip_angle")]
    loads = [column for column in loads if column]
    slip = [column for column in slip if column]
    vertical = _column(log, "acc_g_1")
    speed = _column(log, "speed_kmh")
    brake = _column(log, "brake")
    gas = _column(log, "gas")
    lateral = _column(log, "acc_g_0")

    laps = tuple(
        measure_lap(log, lap, loads, slip, vertical, speed, brake, gas, lateral)
        for lap in session.valid_laps
    )

    def mean_of(name: str) -> float | None:
        values = [getattr(lap, name) for lap in laps if getattr(lap, name) is not None]
        if not values:
            return None
        return sum(values) / len(values)

    return BalanceReport(
        laps=laps,
        pace_variation=session.pace_variation,
        understeer_ratio=mean_of("understeer_ratio"),
        front_roll_share=mean_of("front_roll_share"),
        braking_front_share=mean_of("braking_front_share"),
        power_rear_slip=mean_of("power_rear_slip"),
        bottoming_events=sum(lap.bottoming_events for lap in laps),
    )
