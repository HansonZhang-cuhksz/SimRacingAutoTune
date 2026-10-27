from __future__ import annotations

import math
from dataclasses import dataclass

from ..ac.cars import CarSpec
from ..ac.tracks import AiLine
from .csp import Controls, PublicState

# The reference driver: a car that follows the racing line by itself.
#
# The patch hands us the car's state and takes our controls in return. This
# module is the part in between. It reads where the car is on the line,
# works out where it should be pointing and how fast it should be going,
# and says so in the controls the patch reads.
#
# Two things about the sign of the steering were measured rather than
# assumed, because the patch does not write down which way is left:
#
# * the lateral force points into the corner, and it agreed with the turn
#   of the racing line in ninety per cent of the corner samples of a real
#   session, which fixes the direction the line turns in;
# * the steering went the other way in eighty-seven per cent of them,
#   which fixes the patch's sign: a positive steer turns the wheels to the
#   left, as the driver's own hands do.


#: How far ahead of the car the driver looks, in metres.
#:
#: Long enough that the car is aimed where it is going rather than where it
#: is, short enough that the line's own corners still guide the car.
LOOKAHEAD_M = 12.0

#: The most the car is asked to accelerate, in metres per second squared.
#:
#: The tyres of a GT car on slicks deliver about one and a half grams, and
#: the driver asks for less than that.
ACCELERATION_MS2 = 9.0

#: The most the car is asked to brake, in metres per second squared.
BRAKING_MS2 = 12.0

#: The fastest the car is driven, in metres per second.
MAX_SPEED_MS = 72.0


def _cross(a: tuple[float, float], b: tuple[float, float]) -> float:
    """The cross product of two directions in the horizontal plane."""
    return a[0] * b[1] - a[1] * b[0]


def _dot(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1]


@dataclass(frozen=True)
class Path:
    """The racing line, as the controller walks it.

    The points are the line's own, in order, with the distance along the
    line at each of them. The car's place on the line is a fraction of the
    lap, which is what the patch publishes, and the line's points are
    evenly spaced, so the fraction and the point index are the same
    thing.
    """

    points: tuple[tuple[float, float], ...]
    metres: tuple[float, ...]

    @classmethod
    def from_line(cls, line: AiLine) -> Path:
        """The path a decoded racing line describes."""
        return cls(
            points=tuple((point.x, point.z) for point in line.points),
            metres=tuple(point.metres for point in line.points),
        )

    @property
    def length_m(self) -> float:
        """The length of a lap of the line, in metres."""
        return self.metres[-1] if self.metres else 0.0

    def index_at(self, fraction: float) -> int:
        """The point at a fraction of the lap."""
        last = len(self.points) - 1
        if last < 0:
            return 0
        index = int(round((fraction % 1.0) * last))
        return max(0, min(last, index))

    def fraction_at(self, metres: float) -> float:
        """The fraction of the lap a distance along the line falls at."""
        if self.length_m <= 0:
            return 0.0
        return (metres % self.length_m) / self.length_m

    def curvature_at(self, index: int) -> float:
        """How tightly the line turns at a point, in one per metre.

        The curvature of the circle through three points: the reciprocal of
        that circle's radius. On a circle of radius R it gives exactly 1/R,
        which the change of direction over the distance either side would
        only get close to.
        """
        if len(self.points) < 3:
            return 0.0
        index = max(1, min(len(self.points) - 2, index))
        before = self.points[index - 1]
        here = self.points[index]
        after = self.points[index + 1]
        first = (here[0] - before[0], here[1] - before[1])
        second = (after[0] - here[0], after[1] - here[1])
        third = (after[0] - before[0], after[1] - before[1])
        side_one = math.hypot(*first)
        side_two = math.hypot(*second)
        side_three = math.hypot(*third)
        if side_one <= 0.0 or side_two <= 0.0 or side_three <= 0.0:
            return 0.0
        area = abs(_cross(first, second)) / 2.0
        return 4.0 * area / (side_one * side_two * side_three)


def speed_profile(
    path: Path,
    lateral_ms2: float = ACCELERATION_MS2,
    braking_ms2: float = BRAKING_MS2,
    max_speed_ms: float = MAX_SPEED_MS,
) -> tuple[float, ...]:
    """The speed the car may carry at each point of the line.

    Two limits apply. The car cannot corner faster than its tyres hold it:
    the faster it goes, the tighter the corner it can take. And it cannot
    arrive at a corner faster than it can stop before it, so the profile is
    walked backwards from the end and each point is limited by the one
    after it.
    """
    limits = []
    for index in range(len(path.points)):
        curvature = path.curvature_at(index)
        if curvature <= 1e-6:
            limits.append(max_speed_ms)
        else:
            limits.append(min(max_speed_ms, math.sqrt(lateral_ms2 / curvature)))

    speeds = list(limits)
    for index in range(len(speeds) - 1, 0, -1):
        gap = path.metres[index] - path.metres[index - 1]
        if gap <= 0:
            continue
        allowed = math.sqrt(speeds[index] ** 2 + 2.0 * braking_ms2 * gap)
        speeds[index - 1] = min(speeds[index - 1], allowed)
    return tuple(speeds)


def distance_to_line(line: AiLine, state: PublicState) -> float:
    """How far the car is from the point of the line it is on.

    The patch publishes where the car is on the line, so the line's own
    point at that place is where the car should be. A car a long way from
    it is on another track.
    """
    return _distance(Path.from_line(line), state)


def _distance(path: Path, state: PublicState) -> float:
    """How far the car is from the point of the path it is on."""
    index = path.index_at(state.spline_position)
    point = path.points[index]
    return math.hypot(state.position[0] - point[0], state.position[2] - point[1])


@dataclass(frozen=True)
class Driver:
    """The controller: the car's state in, the patch's controls out."""

    path: Path
    speeds: tuple[float, ...]
    wheelbase_m: float
    steer_lock_deg: float
    lookahead_m: float = LOOKAHEAD_M
    max_speed_ms: float = MAX_SPEED_MS

    @classmethod
    def for_car(
        cls,
        line: AiLine,
        spec: CarSpec,
        lookahead_m: float = LOOKAHEAD_M,
        lateral_ms2: float = ACCELERATION_MS2,
        braking_ms2: float = BRAKING_MS2,
        max_speed_ms: float = MAX_SPEED_MS,
    ) -> Driver:
        """The driver for one car on one track.

        The car's own files give the wheelbase and the steering lock, so the
        controller is built from the car rather than from a number written
        down here.
        """
        if spec.wheelbase_m is None or not spec.road_wheel_lock_deg:
            raise ValueError(
                f"{spec.car_id} does not declare a wheelbase and a steering lock, so the "
                "controller cannot be built for it"
            )
        path = Path.from_line(line)
        return cls(
            path=path,
            speeds=speed_profile(path, lateral_ms2, braking_ms2, max_speed_ms),
            wheelbase_m=spec.wheelbase_m,
            steer_lock_deg=spec.road_wheel_lock_deg,
            lookahead_m=lookahead_m,
            max_speed_ms=max_speed_ms,
        )

    def target_speed(self, fraction: float) -> float:
        """How fast the car may go where it is now."""
        index = self.path.index_at(fraction)
        return self.speeds[index] if index < len(self.speeds) else self.max_speed_ms

    def distance_to_line(self, state: PublicState) -> float:
        """How far the car is from the point of the line it is on.

        The patch publishes where the car is on the line, so the line's own
        point at that place is where the car should be. A car a long way
        from it is on another track.
        """
        return _distance(self.path, state)

    def control(self, state: PublicState) -> Controls:
        """What the car should do, given where it is and how fast it is going."""
        fraction = state.spline_position
        index = self.path.index_at(fraction)

        # Where the car should be pointing: a point on the line, a fixed
        # distance ahead of where the car is.
        ahead = self.path.index_at(
            self.path.fraction_at(
                self.path.metres[index] + self.lookahead_m
            )
        )
        target = self.path.points[ahead]
        here = self.path.points[index]

        # The angle from the car's heading to that point.
        forward = (state.look[0], state.look[2])
        to_target = (target[0] - here[0], target[1] - here[1])
        if math.hypot(*forward) < 1e-6 or math.hypot(*to_target) < 1e-6:
            steer = 0.0
        else:
            angle = math.atan2(_cross(forward, to_target), _dot(forward, to_target))
            # The pure pursuit: the angle the front wheels need so that the car
            # goes through the target rather than past it.
            wanted = math.atan2(
                2.0 * self.wheelbase_m * math.sin(angle), self.lookahead_m
            )
            # A positive steer turns the wheels to the left, and the angle
            # above is positive to the right.
            steer = -wanted / self.steer_lock_deg
            steer = max(-1.0, min(1.0, steer))

        # How fast to go: the limit at the point the car is aiming at, so the
        # car is already slowing when it reaches the corner.
        limit = self.target_speed(
            self.path.fraction_at(self.path.metres[ahead])
        )
        speed = state.speed_kmh / 3.6
        error = limit - speed
        if error > 0.0:
            gas = min(1.0, error * 0.4)
            brake = 0.0
        else:
            gas = 0.0
            brake = min(1.0, -error * 0.25)

        return Controls(
            gas=gas,
            brake=brake,
            clutch=1.0,
            steer=steer,
            handbrake=0.0,
            autoclutch_on_start=True,
            autoclutch_on_change=True,
        )
