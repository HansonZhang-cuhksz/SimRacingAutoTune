from __future__ import annotations

from dataclasses import dataclass, field

from ..ac.tables import Table
from ..telemetry.features import analyse
from ..telemetry.ingest import TelemetryLog

#: The gravity of the earth, in metres per second squared.
GRAVITY = 9.81

#: How close to the limit a sample has to be before the limit is said to
#: govern it. The reference driver does not sit exactly on the limit, so the
#: test has some room in it.
GOVERNING_MARGIN = 0.85

#: The deceleration, in metres per second squared, above which the car is
#: said to be braking rather than cornering.
BRAKING_DECELERATION = 0.5

#: The lateral acceleration, in g, above which the car is said to be held by
#: the tyres rather than by the engine.
CORNERING_LATERAL = 0.30


class ReferenceError(RuntimeError):
    """Raised when a log cannot give a reference."""


@dataclass(frozen=True)
class Reference:
    """What one measured stint says about this car on this track.

    The reference is the measured lap and the two things the model needs from
    it: which limit governed the car at each point of the lap, and what the
    car could do under braking and under power at each speed.

    The limits are named per point: ``corner`` where the car was held by the
    tyres, ``brake`` where it was slowing down and ``traction`` where it was
    pulling. Which one governed decides what a change of setup is allowed to
    move: a change of downforce moves the cornering limit and nothing else.
    """

    car_id: str
    track_id: str
    lap_time_s: float
    lap_number: int
    distances_m: tuple[float, ...]
    speeds_ms: tuple[float, ...]
    curvature: tuple[float, ...]
    lateral_ms2: tuple[float, ...]
    fractions: tuple[float, ...]
    governing: tuple[str, ...]
    braking: Table = field(default_factory=Table)
    traction: Table = field(default_factory=Table)
    load: Table = field(default_factory=Table)
    ride_height_m: dict[str, float] = field(default_factory=dict)
    notes: tuple[str, ...] = ()

    @property
    def length_m(self) -> float:
        """The distance the car covered in the measured lap."""
        return self.distances_m[-1] if self.distances_m else 0.0

    def corner_grip(self, index: int) -> float:
        """The grip coefficient the car showed at a point of the lap.

        This is the lateral force the car made over the load it carried, and
        it is the number the model's limit is built on.
        """
        load = self.load.at(self.speeds_ms[index])
        if load <= 0.0:
            return 0.0
        return abs(self.lateral_ms2[index]) / load


def _median(values: list[float], window: int) -> list[float]:
    """A running median, so that one bad sample does not move the answer."""
    half = window // 2
    out: list[float] = []
    for index in range(len(values)):
        chunk = sorted(values[max(0, index - half) : index + half + 1])
        out.append(chunk[len(chunk) // 2])
    return out


def _capability(values: dict[int, list[float]], fraction: float) -> Table:
    """The best the car managed at each speed, as a table."""
    points = []
    for key in sorted(values):
        chunk = sorted(values[key])
        if len(chunk) < 10:
            continue
        points.append((key / 3.6, chunk[min(len(chunk) - 1, int(len(chunk) * fraction))]))
    return Table(points=tuple(points))


def measure_reference(log: TelemetryLog, car_id: str = "", track_id: str = "") -> Reference:
    """Measure the reference for a car on a track out of one telemetry log.

    The lap the game counted and did not invalidate, and the fastest of
    those, is the lap the model is measured against: the fastest lap is the
    one where the car was driving at its own limit rather than where it
    happened to be on the day.

    The curvature of the path comes from the yaw rate the car turned at
    against the speed it was going, which is the shape of the road the
    reference driver actually took, rather than the shape of the centre line
    of the track.
    """
    session = analyse(log)
    laps = session.valid_laps
    if not laps:
        raise ReferenceError(
            "the log holds no lap the game counted, so there is nothing to measure"
        )
    best = min(laps, key=lambda lap: lap.lap_time_s)

    time_s = log.column("time_s")
    speed = log.column("speed_kmh")
    yaw = log.column("local_angular_velocity_1")
    lateral = log.column("acc_g_0")
    brake = log.column("brake")
    gas = log.column("gas")
    spline = log.column("spline_position")
    loads = [log.column(name) for name in ("load_FL", "load_FR", "load_RL", "load_RR")]
    ride_front = log.column("ride_height_m_0") if log.has("ride_height_m_0") else [None] * len(log.rows)
    ride_rear = log.column("ride_height_m_1") if log.has("ride_height_m_1") else [None] * len(log.rows)

    rows = list(range(best.start_row, best.end_row + 1))
    count = len(rows)
    if count < 10:
        raise ReferenceError("the measured lap holds too few samples to work from")

    speeds = [max(0.0, (speed[row] or 0.0) / 3.6) for row in rows]
    curvature = _median(
        [
            abs(yaw[row] or 0.0) / speeds[index] if speeds[index] > 1.0 else 0.0
            for index, row in enumerate(rows)
        ],
        21,
    )
    distances: list[float] = [0.0]
    for index in range(1, count):
        step = time_s[rows[index]] - time_s[rows[index - 1]]
        if step is None or step <= 0:
            step = 0.02
        distances.append(distances[-1] + speeds[index] * step)

    total_load = [
        sum(column[row] or 0.0 for column in loads) for row in rows
    ]

    # The ride height the car ran at on the straight, per axle. It is what a
    # change of the ride height moves from, and a height that is averaged
    # over the braking zones would say the car sits lower than the setup
    # leaves it.
    ride_height_m: dict[str, float] = {}
    for axle, channel in (("front", ride_front), ("rear", ride_rear)):
        samples = [
            channel[row]
            for row in rows
            if spline[row] is not None
            and 0.40 < spline[row] < 0.60
            and speed[row] is not None
            and speed[row] > 120.0
            and channel[row] is not None
        ]
        if samples:
            ride_height_m[axle] = sum(samples) / len(samples)

    # What the car could do under braking and under power, and the load it
    # carried, each against the speed it was doing.
    braking: dict[int, list[float]] = {}
    traction: dict[int, list[float]] = {}
    carried: dict[int, list[float]] = {}
    for index in range(count):
        row = rows[index]
        kmh = speeds[index] * 3.6
        if kmh < 20.0:
            continue
        key = int(kmh // 20) * 20
        carried.setdefault(key, []).append(total_load[index])
        if index == 0:
            continue
        previous = speeds[index - 1]
        step = time_s[row] - time_s[rows[index - 1]]
        if step is None or step <= 0:
            continue
        accel = (speeds[index] - previous) / step
        if (brake[row] or 0.0) > 0.8 and accel < -0.5:
            braking.setdefault(key, []).append(-accel)
        elif (gas[row] or 0.0) > 0.95 and accel > 0.3:
            traction.setdefault(key, []).append(accel)

    braking_table = _capability(braking, 0.9)
    traction_table = _capability(traction, 0.9)
    load_table = Table(
        points=tuple(
            (key / 3.6, sum(chunk) / len(chunk)) for key, chunk in sorted(carried.items())
        )
    )

    # Which limit governed the car at each point of the lap.
    #
    # The order matters: a car that is slowing down is braking, whatever it
    # is doing with the steering at the same time, and a car that is turning
    # hard is held by the tyres, whatever the throttle is doing.
    governing: list[str] = []
    for index in range(count):
        row = rows[index]
        decel = 0.0
        if index > 0:
            step = time_s[row] - time_s[rows[index - 1]]
            if step:
                decel = -(speeds[index] - speeds[index - 1]) / step
        side = abs(lateral[row] or 0.0)
        if decel > BRAKING_DECELERATION:
            governing.append("brake")
        elif side >= CORNERING_LATERAL:
            governing.append("corner")
        else:
            governing.append("traction")

    notes = [
        f"the lap measured is the fastest of the {len(laps)} the game counted",
        "the curvature of the path comes from the yaw rate the car turned at",
    ]

    return Reference(
        car_id=car_id,
        track_id=track_id,
        lap_time_s=best.lap_time_s,
        lap_number=best.number,
        distances_m=tuple(distances),
        speeds_ms=tuple(speeds),
        curvature=tuple(curvature),
        lateral_ms2=tuple((lateral[row] or 0.0) * GRAVITY for row in rows),
        fractions=tuple(spline[row] if spline[row] is not None else 0.0 for row in rows),
        governing=tuple(governing),
        braking=braking_table,
        traction=traction_table,
        load=load_table,
        ride_height_m=ride_height_m,
        notes=tuple(notes),
    )
