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

from ..ac.cars import DamperZone
from . import dampers
from .features import (
    KERB_G,
    WHEEL_OFF_ROAD_N,
    Lap,
    SessionAnalysis,
    analyse,
    corner_columns,
    corner_part_columns,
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

#: How much of a corner is its entry, and how much is its exit.
#:
#: A third each, which is the usual way a corner is divided: the turn-in,
#: the part where the car is held at its limit, and the part where it is
#: unwinding onto the power.
PHASE_SHARE = 1.0 / 3.0

#: The damper measures a rule's signature can name, and the band each one is
#: measured from. These are the bands the car declares, not bands this module
#: names: a car that declares no boundary leaves the share unset, and the
#: report says why.
DAMPER_SHARES = (
    ("front_slow_bump_share", "front", "slow bump"),
    ("front_fast_bump_share", "front", "fast bump"),
    ("front_slow_rebound_share", "front", "slow rebound"),
    ("front_fast_rebound_share", "front", "fast rebound"),
    ("rear_slow_bump_share", "rear", "slow bump"),
    ("rear_fast_bump_share", "rear", "fast bump"),
    ("rear_slow_rebound_share", "rear", "slow rebound"),
    ("rear_fast_rebound_share", "rear", "fast rebound"),
)


@dataclass(frozen=True)
class Corner:
    """One named corner of a track, as a fraction of the lap.

    The balance layer works on the corners the game names, so the parts of
    a corner can be told apart: the entry, where the car turns in, the
    middle, and the exit.
    """

    name: str
    start: float
    end: float

    @property
    def length(self) -> float:
        """The corner's share of the lap, a section that wraps included."""
        if self.start <= self.end:
            return self.end - self.start
        return 1.0 - self.start + self.end

    def phase_at(self, progress: float) -> str:
        """Which part of the corner a lap fraction belongs to."""
        if self.length <= 0:
            return "mid_corner"
        offset = (progress - self.start) % 1.0
        fraction = offset / self.length
        if fraction < PHASE_SHARE:
            return "entry"
        if fraction < 1.0 - PHASE_SHARE:
            return "mid_corner"
        return "exit"


@dataclass(frozen=True)
class CornerBalance:
    """One named corner, in one lap.

    The three ratios are the understeer in the three parts of the corner:
    the entry, where the car turns in, the middle, and the exit. They are
    what says whether the car pushes on turn-in or mid-corner, which are
    different complaints with different answers.
    """

    name: str
    entry_ratio: float | None = None
    midcorner_ratio: float | None = None
    exit_ratio: float | None = None
    mean_speed_kmh: float = 0.0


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
    entry_understeer_ratio: float | None = None
    midcorner_understeer_ratio: float | None = None
    exit_understeer_ratio: float | None = None
    entry_samples: int = 0
    midcorner_samples: int = 0
    exit_samples: int = 0
    rear_roll_share: float | None = None
    tyre_temperature_spread: float | None = None
    tyre_temperature_middle_excess: float | None = None
    front_slow_bump_share: float | None = None
    front_fast_bump_share: float | None = None
    front_slow_rebound_share: float | None = None
    front_fast_rebound_share: float | None = None
    rear_slow_bump_share: float | None = None
    rear_fast_bump_share: float | None = None
    rear_slow_rebound_share: float | None = None
    rear_fast_rebound_share: float | None = None
    corners: tuple[CornerBalance, ...] = ()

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
    entry_understeer_ratio: float | None = None
    midcorner_understeer_ratio: float | None = None
    exit_understeer_ratio: float | None = None
    tyre_temperature_spread: float | None = None
    braking_front_slip: float | None = None
    braking_rear_slip: float | None = None
    rear_roll_share: float | None = None
    tyre_temperature_middle_excess: float | None = None
    notes: tuple[str, ...] = ()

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


def _temperature_parts(
    log: TelemetryLog,
) -> list[tuple[list[float | None], list[float | None], list[float | None]]]:
    """The inner edge, the middle and the outer edge of each tyre."""
    parts = []
    for inner, middle, outer in corner_part_columns(log, "tyre_temp"):
        parts.append((log.column(inner), log.column(middle), log.column(outer)))
    return parts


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
    corners: tuple[Corner, ...] = (),
    spline: list[float] = (),
    damper: dampers.DamperHistogram | None = None,
) -> LapBalance:
    """Measure one lap.

    The slip columns are the four corners in front-left order, and the
    load columns likewise, so the front axle is the first pair and the
    rear the second.

    `damper` is the histogram of the rate the travel moved at, and the
    shares are taken from it. When the log cannot carry that measurement,
    the shares stay unset rather than being reported as zero.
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
    corners_found = 0

    # The corner samples, split by the part of the corner they are in.
    phase_front = {"entry": 0.0, "mid_corner": 0.0, "exit": 0.0}
    phase_rear = {"entry": 0.0, "mid_corner": 0.0, "exit": 0.0}
    phase_samples = {"entry": 0, "mid_corner": 0, "exit": 0}

    # And the same, per named corner, so the corners the game names can be
    # looked at one by one.
    per_corner: dict[str, dict[str, float]] = {}

    # The three parts of each tyre: the inner edge, the middle and the outer
    # edge. The difference between the outer and the inner says where the
    # heat sits on the tread.
    temperatures = _temperature_parts(log)
    spread_total = 0.0
    spread_samples = 0
    middle_total = 0.0
    middle_samples = 0

    for row in range(lap.start_row, min(lap.end_row + 1, len(speed))):
        if not _is_clean(loads, vertical, speed, row):
            continue
        clean += 1
        g = abs(lateral[row]) if lateral else 0.0

        for inner, middle, outer in temperatures:
            if row >= len(inner) or row >= len(middle) or row >= len(outer):
                continue
            if inner[row] is None or middle[row] is None or outer[row] is None:
                continue
            spread_total += outer[row] - inner[row]
            spread_samples += 1
            middle_total += middle[row] - max(inner[row], outer[row])
            middle_samples += 1

        if g > CORNER_G and slip and len(slip) == 4:
            corners_found += 1
            front = (abs(slip[0][row]) + abs(slip[1][row])) / 2.0
            rear = (abs(slip[2][row]) + abs(slip[3][row])) / 2.0
            front_slip_total += front
            rear_slip_total += rear
            slip_samples += 1

            phase = None
            corner = None
            if corners and spline and row < len(spline):
                progress = spline[row]
                if progress is not None:
                    for candidate in corners:
                        if candidate.start <= candidate.end:
                            inside = candidate.start <= progress <= candidate.end
                        else:
                            inside = progress >= candidate.start or progress <= candidate.end
                        if inside:
                            corner = candidate
                            phase = candidate.phase_at(progress)
                            break
            if phase is None:
                # No corner to name it by: the driver's own inputs say
                # whether the car is still braking, already on the power, or
                # in the middle of the corner.
                if brake and brake[row] > BRAKING_BRAKE:
                    phase = "entry"
                elif gas and gas[row] > POWER_GAS:
                    phase = "exit"
                else:
                    phase = "mid_corner"
            phase_front[phase] += front
            phase_rear[phase] += rear
            phase_samples[phase] += 1

            if corner is not None:
                bucket = per_corner.setdefault(
                    corner.name,
                    {
                        "entry_front": 0.0,
                        "entry_rear": 0.0,
                        "entry_samples": 0.0,
                        "mid_front": 0.0,
                        "mid_rear": 0.0,
                        "mid_samples": 0.0,
                        "exit_front": 0.0,
                        "exit_rear": 0.0,
                        "exit_samples": 0.0,
                        "speed_total": 0.0,
                        "samples": 0.0,
                    },
                )
                if phase == "entry":
                    bucket["entry_front"] += front
                    bucket["entry_rear"] += rear
                    bucket["entry_samples"] += 1
                elif phase == "exit":
                    bucket["exit_front"] += front
                    bucket["exit_rear"] += rear
                    bucket["exit_samples"] += 1
                else:
                    bucket["mid_front"] += front
                    bucket["mid_rear"] += rear
                    bucket["mid_samples"] += 1
                bucket["speed_total"] += speed[row] if speed[row] is not None else 0.0
                bucket["samples"] += 1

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

    phase_ratios: dict[str, float] = {}
    for name in ("entry", "mid_corner", "exit"):
        count = phase_samples[name]
        if not count:
            continue
        rear_mean = phase_rear[name] / count
        if rear_mean > 1e-9:
            phase_ratios[name] = (phase_front[name] / count) / rear_mean

    corner_rows = []
    for name, bucket in per_corner.items():
        corner_rows.append(
            CornerBalance(
                name=name,
                entry_ratio=_ratio(bucket["entry_front"], bucket["entry_rear"], bucket["entry_samples"]),
                midcorner_ratio=_ratio(bucket["mid_front"], bucket["mid_rear"], bucket["mid_samples"]),
                exit_ratio=_ratio(bucket["exit_front"], bucket["exit_rear"], bucket["exit_samples"]),
                mean_speed_kmh=(
                    bucket["speed_total"] / bucket["samples"] if bucket["samples"] else 0.0
                ),
            )
        )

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
        corner_samples=corners_found,
        clean_samples=clean,
        entry_understeer_ratio=phase_ratios.get("entry"),
        midcorner_understeer_ratio=phase_ratios.get("mid_corner"),
        exit_understeer_ratio=phase_ratios.get("exit"),
        entry_samples=phase_samples["entry"],
        midcorner_samples=phase_samples["mid_corner"],
        exit_samples=phase_samples["exit"],
        rear_roll_share=1.0 - roll_share if roll_share is not None else None,
        tyre_temperature_spread=spread_total / spread_samples if spread_samples else None,
        tyre_temperature_middle_excess=middle_total / middle_samples if middle_samples else None,
        **{
            name: damper.axle_share(axle, band) if damper is not None else None
            for name, axle, band in DAMPER_SHARES
        },
        corners=tuple(corner_rows),
    )


def _ratio(front: float, rear: float, samples: float) -> float | None:
    """The front's slip over the rear's, for one part of a corner."""
    if not samples:
        return None
    rear_mean = rear / samples
    if rear_mean <= 1e-9:
        return None
    return (front / samples) / rear_mean


def measure(
    log: TelemetryLog,
    session: SessionAnalysis | None = None,
    corners: tuple[Corner, ...] = (),
    zones: tuple[DamperZone, ...] = (),
) -> BalanceReport:
    """Measure the balance of a session.

    Only the laps the game counted are measured: a lap the game did not
    count is a run from the pits, and its numbers say nothing about the
    car.

    `zones` are the band boundaries this car declares. Without them the
    damper shares are left unset, because the bands a share is measured
    against are the car's, not the tool's.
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
    spline = _column(log, "spline_position")

    reason = dampers.why_not_measured(log)
    notes: list[str] = [reason] if reason else []
    histograms: dict[int, dampers.DamperHistogram] = {}
    if reason is None:
        for lap in session.valid_laps:
            histogram = dampers.histogram(log, lap, zones)
            histograms[lap.number] = histogram
            for note in histogram.notes:
                if note not in notes:
                    notes.append(note)

    laps = tuple(
        measure_lap(
            log,
            lap,
            loads,
            slip,
            vertical,
            speed,
            brake,
            gas,
            lateral,
            corners,
            spline,
            histograms.get(lap.number),
        )
        for lap in session.valid_laps
    )

    def mean_of(name: str) -> float | None:
        values = [getattr(lap, name) for lap in laps if getattr(lap, name) is not None]
        if not values:
            return None
        return sum(values) / len(values)

    def median_of(name: str) -> float | None:
        values = [
            float(getattr(lap, name))
            for lap in laps
            if getattr(lap, name) is not None
        ]
        if not values:
            return None
        ordered = sorted(values)
        middle = len(ordered) // 2
        if len(ordered) % 2:
            return ordered[middle]
        return (ordered[middle - 1] + ordered[middle]) / 2.0

    return BalanceReport(
        laps=laps,
        pace_variation=session.pace_variation,
        understeer_ratio=mean_of("understeer_ratio"),
        front_roll_share=mean_of("front_roll_share"),
        braking_front_share=mean_of("braking_front_share"),
        power_rear_slip=mean_of("power_rear_slip"),
        bottoming_events=sum(lap.bottoming_events for lap in laps),
        entry_understeer_ratio=median_of("entry_understeer_ratio"),
        midcorner_understeer_ratio=median_of("midcorner_understeer_ratio"),
        exit_understeer_ratio=median_of("exit_understeer_ratio"),
        tyre_temperature_spread=median_of("tyre_temperature_spread"),
        braking_front_slip=mean_of("braking_front_slip"),
        braking_rear_slip=mean_of("braking_rear_slip"),
        rear_roll_share=mean_of("rear_roll_share"),
        tyre_temperature_middle_excess=median_of("tyre_temperature_middle_excess"),
        notes=tuple(notes),
    )


def _rear_roll_share(laps: tuple[LapBalance, ...]) -> float | None:
    """The rear axle's share of the body's roll moment.

    The roll moment goes to the two axles, so the rear's share is what is
    left of the front's.
    """
    shares = [
        1.0 - lap.front_roll_share
        for lap in laps
        if lap.front_roll_share is not None
    ]
    if not shares:
        return None
    return sum(shares) / len(shares)
