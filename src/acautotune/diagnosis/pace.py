"""Comparing the pace of two rounds of the same car.

The lap time is the measure that can see a small change. The car's own
behaviour moves by more than a one-click adjustment does: measured on this
machine, the understeer ratio at the entry of the corners scatters by about
0.03 from lap to lap, while a click of toe moves it by about 0.014. The pace
the car keeps over a lap does not scatter like that.

The pace is also the measure that belongs to the driver, and that matters. A
person learning the track gets faster lap by lap, so a lap time measured over
a person's laps says about the person. The game's own autopilot drives the
same line every lap, so over its laps the pace is the car's.

So this comparison is made on the laps of a stint the tool drove itself, and
it says so.

Two laps are left out of it:

**The lap out of the pits.** The game counts the first lap of a session from
the moment the car leaves the pits, so that lap includes the run down the lane
and is not a lap of the car on the track. Measured: 80.074 s against a lap time
of 71.7 s, in every round. The game's own lap counter says which lap that is:
it is the one the game numbered one.

**The lap the game did not count.** The features layer already leaves those
out, and a lap that was not counted is not a lap.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..telemetry.features import SessionAnalysis

#: How many standard errors a difference has to clear to count as a result.
#:
#: The same number the behaviour comparison uses, so that the two kinds of
#: evidence are held to the same bar.
SIGNIFICANCE = 2.0


#: How long a lap may spend below racing speed and still be the car on the
#: track, in seconds.
#:
#: Measured on this machine: the racing laps of this car spent 0.64 to 0.92
#: seconds below sixty kilometres an hour -- the slowest corner -- and the
#: laps down the pit lane spent 7.5 to 7.6. Two seconds sits between the two
#: with room on both sides.
PIT_LAP_SLOW_S = 2.0


def steady_laps(session: SessionAnalysis) -> tuple[float, ...]:
    """The lap times of the laps that are the car lapping.

    Three kinds of lap are left out, and they are not the same kind.

    **The lap the game numbered one** is the lap out of the pits: the game
    counts it from the moment the car leaves the pits, so it is a run down
    the lane and a lap. Measured on this car: 81.414 s against 71.7 s. The
    pit lane here is fast enough that the car does not fall below racing
    speed in it, so the number is the only thing that says what it is.

    **A lap that spent seconds below racing speed** is a lap the car stopped
    on. Measured on this car: 82.1 s with 7.5 s below sixty kilometres an
    hour and a minimum speed of 0.5, which is a car standing still.

    **The lap after one of those** is the car pulling away from a standstill.
    Measured on this car: 73.950 s, which is two seconds off a racing lap and
    has no stop in it at all. It is not the car lapping either.
    """
    steady = []
    stopped_before = False
    for lap in session.valid_laps:
        time = float(lap.official_lap_time_s or lap.lap_time_s)
        stopped = lap.seconds_below_racing_speed > PIT_LAP_SLOW_S
        if not stopped and not stopped_before and lap.game_lap_number != 1:
            steady.append(time)
        stopped_before = stopped
    return tuple(steady)


def _mean(values: tuple[float, ...]) -> float:
    return sum(values) / len(values)


def standard_error(values: tuple[float, ...]) -> float:
    """How much the mean of these values moves by chance.

    This is the yardstick the whole project judges a lap time with, so it is
    written once: a sweep compares two values with it, the pace of two rounds
    compares two sessions with it, and a behaviour verdict compares what it
    expected against what it saw.
    """
    if len(values) < 2:
        return 0.0
    mean = _mean(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance) / math.sqrt(len(values))


@dataclass(frozen=True)
class PaceComparison:
    """What two rounds of the same car said about their pace."""

    before_laps: tuple[float, ...]
    after_laps: tuple[float, ...]
    before_mean_s: float
    after_mean_s: float
    difference_s: float
    error_s: float

    @property
    def is_a_result(self) -> bool:
        """Whether the difference is bigger than the driving could have made it.

        The difference of two rounds carries the scatter of both of them, so
        the yardstick is the sum of the two, and the difference has to clear
        twice it.
        """
        if self.error_s <= 0.0:
            return self.difference_s != 0.0
        return abs(self.difference_s) > SIGNIFICANCE * self.error_s

    @property
    def is_a_gain(self) -> bool:
        """Whether the car was quicker, by more than the driving could explain."""
        return self.is_a_result and self.difference_s < 0.0

    @property
    def is_a_loss(self) -> bool:
        """Whether the car was slower, by more than the driving could explain."""
        return self.is_a_result and self.difference_s > 0.0

    @property
    def limit_s(self) -> float:
        """The yardstick the difference has to clear."""
        return SIGNIFICANCE * self.error_s

    def reason(self) -> str:
        """One sentence saying what the pace was worth."""
        if self.error_s <= 0.0:
            return (
                "the car drove one lap in each round, so there is nothing to compare "
                "them on"
            )
        if not self.is_a_result:
            return (
                f"the car was {abs(self.difference_s):.3f} s a lap "
                f"{'quicker' if self.difference_s < 0 else 'slower'}, and the driving "
                f"alone moves it by {self.limit_s:.3f} s, so the pace says nothing"
            )
        if self.difference_s < 0.0:
            return (
                f"the car was {abs(self.difference_s):.3f} s a lap quicker, and the "
                f"driving alone moves it by {self.limit_s:.3f} s, so the gain is a "
                "result"
            )
        return (
            f"the car was {self.difference_s:.3f} s a lap slower, and the driving "
            f"alone moves it by {self.limit_s:.3f} s, so the loss is a result"
        )


def compare(before: SessionAnalysis, after: SessionAnalysis) -> PaceComparison | None:
    """Compare the pace of two rounds, or None when there is nothing to compare."""
    before_laps = steady_laps(before)
    after_laps = steady_laps(after)
    if len(before_laps) < 2 or len(after_laps) < 2:
        return None

    before_mean = _mean(before_laps)
    after_mean = _mean(after_laps)
    error = math.hypot(
        standard_error(before_laps), standard_error(after_laps)
    )
    return PaceComparison(
        before_laps=before_laps,
        after_laps=after_laps,
        before_mean_s=before_mean,
        after_mean_s=after_mean,
        difference_s=after_mean - before_mean,
        error_s=error,
    )
