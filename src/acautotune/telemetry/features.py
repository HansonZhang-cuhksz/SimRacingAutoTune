"""Response features: what the car was doing, lap by lap.

This is the layer that turns a telemetry trace into statements about the
car's behaviour rather than about a lap time. It answers questions like
whether the car was bottoming out, how much rake it was running, how hard it
was braking and turning, and how consistent the driver was.

Two things are deliberately honest about limits:

* a channel that was meant to be per-corner but was not is detected and
  reported, because the game answers a per-corner channel with the default
  corner's value repeated when no wheel is named, and a file that looks like
  four corners of data but holds one is worse than no file at all;
* the balance features that need a front and a rear are only computed when
  the data actually has them.

The axis conventions were established from the data rather than assumed:
``acc_g_0`` is lateral, ``acc_g_1`` vertical, ``acc_g_2`` longitudinal and
negative under braking, and ``ride_height_m_0`` is the front axle while
``ride_height_m_1`` is the rear, the front diving and the rear squatting
under braking.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .ingest import TelemetryLog


@dataclass(frozen=True)
class Lap:
    """One lap of the session."""

    number: int
    start_s: float
    end_s: float
    lap_time_s: float
    max_lat_g: float
    max_brake_g: float
    mean_speed_kmh: float
    full_throttle_s: float
    braking_s: float
    min_ride_height_front_m: float | None
    min_ride_height_rear_m: float | None
    bottoming_events: int
    mean_rake_m: float | None
    dive_under_braking_m: float | None
    squat_under_braking_m: float | None
    slip_p90_raw: float | None


@dataclass(frozen=True)
class SessionAnalysis:
    """Everything the features layer can say about a session."""

    laps: tuple[Lap, ...]
    corner_channel_notes: tuple[str, ...]
    duration_s: float

    @property
    def best_lap_s(self) -> float | None:
        if not self.laps:
            return None
        return min(lap.lap_time_s for lap in self.laps)

    @property
    def pace_variation(self) -> float:
        """The spread of lap times as a fraction of their mean.

        This is the number the car-versus-driver gate turns on: a symptom
        that stays constant while the pace varies belongs to the car, and one
        that comes and goes with the pace belongs to the driving.
        """
        times = [lap.lap_time_s for lap in self.laps if lap.lap_time_s > 0]
        if len(times) < 2:
            return 0.0
        mean = sum(times) / len(times)
        if mean <= 0:
            return 0.0
        variance = sum((t - mean) ** 2 for t in times) / len(times)
        return math.sqrt(variance) / mean


def _values(log: TelemetryLog, name: str) -> list[float | None]:
    return log.column(name) if log.has(name) else []


def _corner_groups(log: TelemetryLog) -> list[tuple[str, list[str]]]:
    """The groups of four columns that should be one per corner."""
    groups: list[tuple[str, list[str]]] = []
    index = 0
    while index < len(log.columns):
        name = log.columns[index]
        if name.endswith("_0") and index + 3 < len(log.columns):
            base = name[:-2]
            if all(log.columns[index + n] == base + "_" + str(n) for n in range(1, 4)):
                groups.append((base, log.columns[index : index + 4]))
                index += 4
                continue
        index += 1
    return groups


def _is_constant_across_corners(log: TelemetryLog, group: list[str]) -> bool:
    """True when the four corners hold the same series."""
    series = []
    for name in group:
        values = log.column(name)
        if not values:
            return False
        series.append(values)
    length = min(len(s) for s in series)
    for index in range(length):
        first = series[0][index]
        if first is None:
            continue
        for other in series[1:]:
            value = other[index]
            if value is None:
                continue
            if abs(float(value) - float(first)) > 1e-9:
                return False
    return True


def corner_channel_notes(log: TelemetryLog) -> tuple[str, ...]:
    """Which corner channels in this log are not really per-corner."""
    notes: list[str] = []
    for base, group in _corner_groups(log):
        if _is_constant_across_corners(log, group):
            notes.append(
                f"{base} is the same value in all four corners, so it is the default "
                "corner repeated rather than four corners of data"
            )
    return tuple(notes)


def _percentile(values, fraction: float) -> float | None:
    """A percentile of the values that are present."""
    numbers = sorted(float(v) for v in values if v is not None)
    if not numbers:
        return None
    if len(numbers) == 1:
        return numbers[0]
    position = (len(numbers) - 1) * fraction
    low = int(position)
    high = min(low + 1, len(numbers) - 1)
    return numbers[low] + (numbers[high] - numbers[low]) * (position - low)


def _sustained_below(values, limit: float, minimum_run: int) -> int:
    """Episodes below a limit that last long enough to be a real event.

    A momentary dip is suspension travel. Bottoming out is the car sitting
    on its stops, which shows up as an excursion that stays down.
    """
    episodes = 0
    run = 0
    for value in values:
        if value is not None and float(value) < limit:
            run += 1
            if run == minimum_run:
                episodes += 1
        else:
            run = 0
    return episodes


def _lap_boundaries(log: TelemetryLog) -> list[int]:
    """Row indices where a lap completes.

    The spline position runs from zero to one around the lap, so a lap ends
    where it drops back. That is more reliable than the lap counter, which
    the game leaves at zero in a practice session.
    """
    position = _values(log, "spline_position")
    if not position:
        return []
    boundaries: list[int] = []
    for index in range(1, len(position)):
        current, previous = position[index], position[index - 1]
        if current is None or previous is None:
            continue
        if current < previous - 0.5:
            boundaries.append(index)
    return boundaries


def _stat(values, kind: str):
    numbers = [float(v) for v in values if v is not None]
    if not numbers:
        return None
    if kind == "min":
        return min(numbers)
    if kind == "max":
        return max(numbers)
    if kind == "mean":
        return sum(numbers) / len(numbers)
    return None


def _slice(log: TelemetryLog, start: int, end: int, name: str) -> list[float | None]:
    column = _values(log, name)
    return column[start:end]


def _count_below(values, limit: float) -> int:
    """How many samples sit below a limit, counted as episodes.

    One long scrape is one event, not hundreds of samples, so a run of
    consecutive samples below the limit counts once.
    """
    episodes = 0
    inside = False
    for value in values:
        if value is not None and float(value) < limit:
            if not inside:
                episodes += 1
                inside = True
        else:
            inside = False
    return episodes


def analyse(log: TelemetryLog) -> SessionAnalysis:
    """Compute the per-lap features of a session."""
    times = _values(log, "time_s")
    boundaries = _lap_boundaries(log)

    # A lap only counts if the log began near the start line, otherwise the
    # first one is the remainder of a lap that started before the log did.
    position = _values(log, "spline_position")
    started_on_the_line = bool(position) and position[0] is not None and position[0] < 0.05

    laps: list[Lap] = []
    for number, end in enumerate(boundaries, start=1):
        start = boundaries[number - 2] if number > 1 else 0
        if start >= end:
            continue
        if number == 1 and not started_on_the_line:
            continue
        start_time = times[start] if start < len(times) else None
        end_time = times[end] if end < len(times) else None
        if start_time is None or end_time is None:
            continue

        lat = _slice(log, start, end, "acc_g_0")
        lon = _slice(log, start, end, "acc_g_2")
        speed = _slice(log, start, end, "speed_kmh")
        gas = _slice(log, start, end, "gas")
        brake = _slice(log, start, end, "brake")
        front = _slice(log, start, end, "ride_height_m_0")
        rear = _slice(log, start, end, "ride_height_m_1")
        slip = _slice(log, start, end, "slip_angle_0")

        # Bottoming is measured against the floor this session actually
        # reached, held for long enough to be more than a bump.
        floor = None
        for series in (front, rear):
            lowest = _stat(series, "min")
            if lowest is not None and (floor is None or lowest < floor):
                floor = lowest
        run = max(1, int(log.sample_hz * 0.15))
        bottoming = 0
        if floor is not None:
            bottoming = _sustained_below(front, floor + 0.002, run)
            bottoming += _sustained_below(rear, floor + 0.002, run)

        # Dive and squat, as changes rather than absolutes: the front falls
        # and the rear rises under braking, and that difference is the
        # statement worth making, whatever the absolute datum turns out to be.
        dive = squat = None
        braking_rows = [i for i, b in enumerate(brake) if b is not None and float(b) > 0.4]
        if braking_rows:
            front_braking = [front[i] for i in braking_rows if front[i] is not None]
            rear_braking = [rear[i] for i in braking_rows if rear[i] is not None]
            if front_braking and rear_braking:
                dive = sum(front_braking) / len(front_braking) - _stat(front, "mean")
                squat = sum(rear_braking) / len(rear_braking) - _stat(rear, "mean")

        # The slip channel's unit is not established, so it is reported in
        # raw units and only as a distribution, never as an angle.
        cornering = [
            abs(float(slip[i]))
            for i in range(len(slip))
            if slip[i] is not None
            and i < len(lat)
            and lat[i] is not None
            and abs(float(lat[i])) > 1.0
        ]

        full_throttle = sum(1 for v in gas if v is not None and v > 0.95)
        braking = sum(1 for v in brake if v is not None and v > 0.05)

        laps.append(
            Lap(
                number=number,
                start_s=float(start_time),
                end_s=float(end_time),
                lap_time_s=float(end_time) - float(start_time),
                max_lat_g=_stat(lat, "max") or 0.0,
                max_brake_g=abs(_stat(lon, "min") or 0.0),
                mean_speed_kmh=_stat(speed, "mean") or 0.0,
                full_throttle_s=full_throttle / max(log.sample_hz, 1.0),
                braking_s=braking / max(log.sample_hz, 1.0),
                min_ride_height_front_m=_stat(front, "min"),
                min_ride_height_rear_m=_stat(rear, "min"),
                bottoming_events=bottoming,
                mean_rake_m=None,
                dive_under_braking_m=dive,
                squat_under_braking_m=squat,
                slip_p90_raw=_percentile(cornering, 0.9),
            )
        )

    return SessionAnalysis(
        laps=tuple(laps),
        corner_channel_notes=corner_channel_notes(log),
        duration_s=log.duration_s,
    )
