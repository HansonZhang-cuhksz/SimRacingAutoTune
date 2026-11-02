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
    """One lap of the session.

    Three times are kept, because the game and the trace disagree slightly
    and both are worth having:

    ``lap_time_s``
        the time of the lap, taken from the game when it reported one and
        measured from the trace otherwise;
    ``measured_lap_time_s``
        what the telemetry says, which is accurate to about one sample;
    ``official_lap_time_s``
        the game's own figure, or None when the game never counted the lap.
    """

    number: int
    start_s: float
    end_s: float
    start_row: int
    end_row: int
    lap_time_s: float
    measured_lap_time_s: float
    official_lap_time_s: float | None
    counted_by_game: bool
    game_lap_number: int | None
    invalidated: bool
    max_lat_g: float
    max_brake_g: float
    impact_events: int
    wheel_lift_events: int
    kerb_events: int
    mean_speed_kmh: float
    max_speed_kmh: float
    accel_ms2: float | None
    full_throttle_s: float
    braking_s: float
    min_ride_height_front_m: float | None
    min_ride_height_rear_m: float | None
    bottoming_events: int
    mean_rake_m: float | None
    dive_under_braking_m: float | None
    squat_under_braking_m: float | None
    slip_p90_raw: float | None
    ride_height_front_m: tuple[float | None, ...] = ()
    ride_height_rear_m: tuple[float | None, ...] = ()
    #: How long this lap spent below racing speed, in seconds.
    #:
    #: A lap that comes down the pit lane or that stopped spends seconds
    #: there; a lap of the car on the track drops below it only into the
    #: slowest corner, for a fraction of a second. Measured on this machine:
    #: the racing laps spend 0.64 to 0.92 s below sixty kilometres an hour,
    #: and the laps down the pit lane spend 7.5 to 7.6 s. The two do not
    #: overlap, and the difference is what lets a comparison leave the pit
    #: laps out without guessing from the lap time.
    seconds_below_racing_speed: float = 0.0


@dataclass(frozen=True)
class SessionAnalysis:
    """Everything the features layer can say about a session."""

    laps: tuple[Lap, ...]
    corner_channel_notes: tuple[str, ...]
    duration_s: float

    @property
    def valid_laps(self) -> tuple[Lap, ...]:
        """The laps the game counted and did not invalidate.

        A lap the game did not count is not a lap at all -- it is the
        remainder of a lap that began before the log did, or the run from the
        pits back to the line after the session's counter was reset. Both
        would otherwise be averaged into the car's behaviour.
        """
        return tuple(
            lap for lap in self.laps if lap.counted_by_game and not lap.invalidated
        )

    @property
    def best_lap_s(self) -> float | None:
        laps = self.valid_laps
        if not laps:
            return None
        return min(lap.lap_time_s for lap in laps)

    @property
    def median_lap_s(self) -> float | None:
        """The middle lap time, which a ruined lap does not move.

        The best lap says what the car can do when everything went right, and
        the median says what the car does most of the time. A change that
        moves one and not the other has changed the car's limit or its
        consistency, and those are different things.
        """
        times = sorted(lap.lap_time_s for lap in self.valid_laps if lap.lap_time_s > 0)
        if not times:
            return None
        middle = len(times) // 2
        if len(times) % 2:
            return times[middle]
        return (times[middle - 1] + times[middle]) / 2.0

    @property
    def pace_variation(self) -> float:
        """The spread of lap times as a fraction of their mean.

        This is the number the car-versus-driver gate turns on: a symptom
        that stays constant while the pace varies belongs to the car, and one
        that comes and goes with the pace belongs to the driving.

        It is measured over the laps the game counted and did not
        invalidate, because a lap that was cut is not evidence of anything,
        and over all of them rather than only the quick ones, because the
        spread *is* the inconsistency being measured.
        """
        times = [lap.lap_time_s for lap in self.valid_laps if lap.lap_time_s > 0]
        if len(times) < 2:
            return 0.0
        mean = sum(times) / len(times)
        if mean <= 0:
            return 0.0
        variance = sum((t - mean) ** 2 for t in times) / len(times)
        return math.sqrt(variance) / mean

    @property
    def time_lost_per_lap(self) -> float | None:
        """What each lap cost against the best lap of the session.

        The best lap is the reference and every other lap is measured
        against it, so a session with three ruined laps and a session with
        one are told apart without a threshold to argue about. It says how
        much a session gave away, and not why: the pace belongs to whoever
        was driving.
        """
        times = [lap.lap_time_s for lap in self.valid_laps if lap.lap_time_s > 0]
        if len(times) < 2:
            return None
        return (sum(times) / len(times)) - min(times)

    @property
    def contacts(self) -> int:
        """How many times the car hit something over the session."""
        return sum(lap.impact_events for lap in self.valid_laps)

    @property
    def kerb_strikes(self) -> int:
        """How many kerbs the car put a wheel over, over the session."""
        return sum(lap.kerb_events for lap in self.valid_laps)

    @property
    def mean_top_speed_kmh(self) -> float | None:
        """The mean of the top speed of each lap.

        The straight-line speed of the car, which the lap times cannot show:
        a car that drags on the straights and corners well has quick lap
        times and a low top speed, and the two are different facts.
        """
        tops = [lap.max_speed_kmh for lap in self.valid_laps if lap.max_speed_kmh > 0]
        if not tops:
            return None
        return sum(tops) / len(tops)

    @property
    def mean_accel_ms2(self) -> float | None:
        """How hard the car accelerates when the driver is at full throttle."""
        values = [lap.accel_ms2 for lap in self.valid_laps if lap.accel_ms2 is not None]
        if not values:
            return None
        return sum(values) / len(values)


@dataclass(frozen=True)
class LapSelection:
    """The laps that count, and why each of the others did not."""

    laps: tuple[Lap, ...]
    rejected: tuple[tuple[Lap, str], ...]

    @property
    def count(self) -> int:
        return len(self.laps)

    @property
    def best_lap_s(self) -> float | None:
        if not self.laps:
            return None
        return min(lap.lap_time_s for lap in self.laps)

    @property
    def pace_variation(self) -> float:
        times = [lap.lap_time_s for lap in self.laps if lap.lap_time_s > 0]
        if len(times) < 2:
            return 0.0
        mean = sum(times) / len(times)
        if mean <= 0:
            return 0.0
        variance = sum((t - mean) ** 2 for t in times) / len(times)
        return math.sqrt(variance) / mean


def lap_state(lap: Lap, faster_than_s: float | None = None) -> str:
    """What the lap is worth, in one word.

    ``counted``       the game counted it, did not invalidate it, and it is
                      inside the time limit;
    ``not a lap``     the game did not count it as a completed lap;
    ``invalidated``   the game flagged it;
    ``too slow``      it is outside the time limit.
    """
    if not lap.counted_by_game:
        return "not a lap"
    if lap.invalidated:
        return "invalidated"
    if faster_than_s is not None and lap.lap_time_s >= faster_than_s:
        return "too slow"
    return "counted"


def select_laps(session: SessionAnalysis, faster_than_s: float | None = None) -> LapSelection:
    """The laps that count under a rule, and the reason for every other one.

    The rule is the one a driver would use in the pit lane: the game has to
    have counted the lap, the game must not have invalidated it, and it has
    to be inside the time limit.
    """
    kept: list[Lap] = []
    rejected: list[tuple[Lap, str]] = []
    for lap in session.laps:
        state = lap_state(lap, faster_than_s)
        if state == "counted":
            kept.append(lap)
            continue
        if state == "not a lap":
            reason = "the game did not count it as a completed lap"
        elif state == "invalidated":
            reason = "the game invalidated it"
        else:
            reason = f"slower than {faster_than_s:.3f} s ({lap.lap_time_s:.3f} s)"
        rejected.append((lap, reason))
    return LapSelection(laps=tuple(kept), rejected=tuple(rejected))


def _values(log: TelemetryLog, name: str) -> list[float | None]:
    return log.column(name) if log.has(name) else []


def corner_columns(log: TelemetryLog, base: str) -> list[str]:
    """The four columns of a corner channel, in front-left order.

    A log written by the current bridge names the corners; a log written by
    an earlier one, and repaired afterwards, numbers them. Both describe
    the same four corners in the same order -- the front pair first, and
    within a pair the left one -- so the rest of the code can treat them
    alike.
    """
    for names in (("FL", "FR", "RL", "RR"), ("0", "1", "2", "3")):
        columns = [f"{base}_{name}" for name in names]
        if all(log.has(column) for column in columns):
            return columns
    return []


def corner_part_columns(log: TelemetryLog, base: str) -> list[list[str]]:
    """The columns of each corner for a channel that has a part per corner.

    A log written by the current bridge names the corner and then the part:
    `tyre_temp_FL_0` is the inner edge of the front left, `_1` the middle
    and `_2` the outer edge. The four groups come back in the game's own
    corner order.
    """
    groups = []
    for corner in ("FL", "FR", "RL", "RR"):
        columns = [f"{base}_{corner}_{part}" for part in range(3)]
        if all(log.has(column) for column in columns):
            groups.append(columns)
    return groups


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


def is_constant_across_corners(log: TelemetryLog, group: list[str]) -> bool:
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
        if is_constant_across_corners(log, group):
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


def _commit_row(lap_counts: list[float | None], boundary: int, limit: int) -> int | None:
    """The row on which the game committed the lap that just ended.

    The game publishes a completed lap a tick or two after the car crosses
    the line, so the official time of a lap has to be read at that tick and
    not at the crossing itself, where the counter still describes the lap
    before.

    The search stops at the next crossing, because a commit that lands after
    it belongs to the next lap and not to this one.
    """
    if not lap_counts:
        return None
    before = lap_counts[boundary]
    for row in range(boundary + 1, limit):
        if lap_counts[row] != before:
            return row
    return None


#: Below this the car is crawling or stopped, in kilometres an hour.
#:
#: A lap of the car on the track never drops below this even into the slowest
#: hairpin of a tight circuit (which for slow road cars is 40 to 50 km/h).
#: A lap where the car stopped, spun or sat in the pits sits below it for
#: seconds. The time spent below it tells them apart across every car class.
RACING_SPEED_KMH = 30.0

IMPACT_G = 4.0
"""Acceleration beyond this is a contact, not driving.
The tyres of a GT3 car on slicks deliver something like two grams, and a
kerb or a racing transition adds briefly to that. Four grams is well past
anything the tyres can produce, so a reading that far out is the car
hitting something. The threshold is deliberately generous, because a
contact worth telling the driver about is worth a false positive and a
false alarm is not.
"""

WHEEL_OFF_ROAD_N = 150.0
"""The load below which a corner is not touching the road.

The car weighs about 17 000 N over four wheels, so a corner carrying less
than 150 N is carrying under one percent of what it should. That is a
wheel in the air, which on a circuit with wide kerbs means the car was
thrown off the kerb rather than driven over it. The samples around one of
these say more about how the driver treats a kerb than about the car, and
they move the wheel loads far more than any adjustment does, so the
diagnosis has to be able to see them and set them aside.
"""

KERB_G = 1.5
"""Vertical acceleration beyond this is a kerb or a bump.

The car is flat on the road most of the time. A kerb strike throws it
upward and the vertical channel records it directly.
"""


def _wheel_lift_events(loads: list[list[float | None]]) -> int:
    """How many times a corner left the ground.

    One kerb strike is one event, not hundreds of samples, so a run of
    consecutive samples with a corner in the air counts once.
    """
    if not loads:
        return 0
    rows = len(loads[0])
    episodes = 0
    inside = False
    for row in range(rows):
        lifted = any(
            loads[corner][row] is not None
            and float(loads[corner][row]) < WHEEL_OFF_ROAD_N
            for corner in range(len(loads))
        )
        if lifted:
            if not inside:
                episodes += 1
                inside = True
        else:
            inside = False
    return episodes


def _kerb_events(vertical: list[float | None]) -> int:
    """How many kerb strikes, as runs of samples beyond the limit."""
    episodes = 0
    inside = False
    for value in vertical:
        over = value is not None and abs(float(value)) > KERB_G
        if over:
            if not inside:
                episodes += 1
                inside = True
        else:
            inside = False
    return episodes


def _sustained_peak(
    values: list[float | None], minimum_run: int, absolute: bool = False
) -> float | None:
    """The highest level that held for the whole window.

    A momentary spike is not a load. Hitting a barrier produces tens of g
    for a couple of samples, and taking the plain maximum would report a
    cornering load the car never had. The window *minimum* is taken rather
    than the window maximum, so a level only counts if it was maintained
    for the whole window.
    """
    numbers: list[float] = []
    for value in values:
        if value is None:
            continue
        number = float(value)
        numbers.append(abs(number) if absolute else number)
    if not numbers:
        return None
    if len(numbers) < minimum_run:
        return max(numbers)
    best: float | None = None
    for start in range(len(numbers) - minimum_run + 1):
        level = min(numbers[start : start + minimum_run])
        if best is None or level > best:
            best = level
    return best


def _count_impacts(
    lat: list[float | None], lon: list[float | None], limit: float
) -> int:
    """How many contacts, where a contact is a sample beyond what the tyres can do.

    One contact is one event, not a handful of samples and not one event
    per channel, so a run of consecutive samples over the limit counts once
    however many of the channels went over it.
    """
    episodes = 0
    inside = False
    for lateral, longitudinal in zip(lat, lon, strict=False):
        over = (lateral is not None and abs(float(lateral)) > limit) or (
            longitudinal is not None and abs(float(longitudinal)) > limit
        )
        if over:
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
    lap_counts = _values(log, "lap_count")
    last_laps = _values(log, "last_lap_ms")
    invalidations = _values(log, "lap_invalidated")
    loads = [_values(log, f"load_{corner}") for corner in range(4)]
    loads = [column for column in loads if column]

    # A lap only counts if the log began near the start line, otherwise the
    # first one is the remainder of a lap that started before the log did.
    # When the game publishes its own lap counter that rule is unnecessary:
    # the counter says which laps the game counted, and it does not count
    # that one either.
    position = _values(log, "spline_position")
    started_on_the_line = bool(position) and position[0] is not None and position[0] < 0.05

    # A commit normally lands within a sample or two of the crossing; a
    # second is a generous window for a game running slowly.
    window = max(10, int(log.sample_hz * 2))

    laps: list[Lap] = []
    for number, end in enumerate(boundaries, start=1):
        start = boundaries[number - 2] if number > 1 else 0
        if start >= end:
            continue
        if number == 1 and not started_on_the_line and not lap_counts:
            continue
        start_time = times[start] if start < len(times) else None
        end_time = times[end] if end < len(times) else None
        if start_time is None or end_time is None:
            continue

        # The game's own verdict on this lap.
        limit = boundaries[number] if number < len(boundaries) else min(end + window, len(times))
        commit = _commit_row(lap_counts, end, limit)
        official: float | None = None
        counted = True
        game_number: int | None = None
        if lap_counts:
            counted = (
                commit is not None and lap_counts[commit] == lap_counts[end] + 1
            )
            if commit is not None:
                game_number = int(lap_counts[commit])
                if last_laps and commit < len(last_laps):
                    value = last_laps[commit]
                    if value is not None and float(value) > 0:
                        official = float(value) / 1000.0

        # The invalidation flag is read across the lap's own rows. The
        # boundary row is left out, because the tick on which the game
        # commits the lap still carries the verdict of the lap before, and
        # a flag read there would be charged to the wrong lap.
        invalidated = False
        if invalidations:
            invalidated = any(
                value is not None and float(value) > 0.5
                for value in invalidations[start:end]
            )

        measured = float(end_time) - float(start_time)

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
        if braking_rows and front and rear:
            front_braking = [front[i] for i in braking_rows if front[i] is not None]
            rear_braking = [rear[i] for i in braking_rows if rear[i] is not None]
            if front_braking and rear_braking:
                dive = sum(front_braking) / len(front_braking) - _stat(front, "mean")
                squat = sum(rear_braking) / len(rear_braking) - _stat(rear, "mean")

        # The rake: how much higher the front sits than the rear. It is a
        # statement about the car rather than about the lap, because the
        # ride height is a setup thing and the rake is what the setup
        # leaves the car running.
        rake = None
        rakes = [
            float(front[i]) - float(rear[i])
            for i in range(min(len(front), len(rear)))
            if front[i] is not None and rear[i] is not None
        ]
        if rakes:
            rake = sum(rakes) / len(rakes)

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

        # How hard the car accelerates when the driver asks, and how fast it
        # gets. The acceleration is the speed the car gained over the time
        # it spent at full throttle, so it answers the question the lap
        # times cannot: whether the car pulls away as hard as it did. The
        # top speed says the same thing at the other end of the straight.
        accel = None
        gained = 0.0
        seconds = 0.0
        for index in range(1, len(speed)):
            if speed[index] is None or speed[index - 1] is None:
                continue
            if gas[index] is None or gas[index - 1] is None:
                continue
            if gas[index] < 0.95 and gas[index - 1] < 0.95:
                continue
            gained += float(speed[index]) - float(speed[index - 1])
            seconds += 1.0 / max(log.sample_hz, 1.0)
        if seconds > 1.0:
            accel = gained / seconds / 3.6

        laps.append(
            Lap(
                number=number,
                start_s=float(start_time),
                end_s=float(end_time),
                start_row=start,
                end_row=end,
                lap_time_s=official if official is not None else measured,
                measured_lap_time_s=measured,
                official_lap_time_s=official,
                counted_by_game=counted,
                game_lap_number=game_number,
                invalidated=invalidated,
                max_lat_g=_sustained_peak(lat, run, absolute=True) or 0.0,
                max_brake_g=_sustained_peak(lon, run, absolute=True) or 0.0,
                impact_events=_count_impacts(lat, lon, IMPACT_G),
                wheel_lift_events=_wheel_lift_events(
                    [column[start:end] for column in loads]
                ),
                kerb_events=_kerb_events(_slice(log, start, end, "acc_g_1")),
                mean_speed_kmh=_stat(speed, "mean") or 0.0,
                max_speed_kmh=_stat(speed, "max") or 0.0,
                accel_ms2=accel,
                full_throttle_s=full_throttle / max(log.sample_hz, 1.0),
                braking_s=braking / max(log.sample_hz, 1.0),
                min_ride_height_front_m=_stat(front, "min"),
                min_ride_height_rear_m=_stat(rear, "min"),
                ride_height_front_m=tuple(front),
                ride_height_rear_m=tuple(rear),
                bottoming_events=bottoming,
                mean_rake_m=rake,
                dive_under_braking_m=dive,
                squat_under_braking_m=squat,
                slip_p90_raw=_percentile(cornering, 0.9),
                seconds_below_racing_speed=sum(
                    1
                    for value in speed
                    if value is not None and value < RACING_SPEED_KMH
                )
                / max(log.sample_hz, 1.0),
            )
        )

    return SessionAnalysis(
        laps=tuple(laps),
        corner_channel_notes=corner_channel_notes(log),
        duration_s=log.duration_s,
    )
