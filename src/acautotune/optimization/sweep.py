from __future__ import annotations

from dataclasses import dataclass, field

# A sweep: one adjustment, several values, the same car and track throughout.
#
# The loop the rule book drives changes one thing at a time and learns from
# the lap time. That is right for finding out whether a mechanism held, and
# it is the wrong instrument for measuring a law: a law needs several points,
# and the points have to differ in the one thing being measured and nothing
# else.
#
# A sweep is the experiment. The car, the track and the reference driver are
# the same at every point; the adjustment is the only thing that changes. The
# reference driver is what makes it controlled -- a person learns the track
# over a session and a sweep would measure the learning.
#
# What a sweep can say, and what it cannot:
#
# * it can say which value was fastest, and by how much;
# * it can say whether that difference clears the scatter of the laps at that
#   value, which is the only way a difference is a result;
# * it cannot say what the shape between the points is, and it does not try:
#   a law fitted through three noisy points is a drawing, not a measurement.


@dataclass(frozen=True)
class Point:
    """One value of the adjustment, and what the car did at it."""

    value: float
    best_lap_s: float | None = None
    median_lap_s: float | None = None
    pace_variation: float | None = None
    grip: float | None = None
    grip_samples: int = 0
    laps: int = 0
    pressures: tuple[tuple[float, float, float, float], ...] = ()
    pressures_samples: int = 0

    @property
    def timed(self) -> bool:
        """Whether this point produced a lap the game counted."""
        return self.best_lap_s is not None and self.laps > 0


@dataclass(frozen=True)
class Sweep:
    """Every point of a sweep, and what it says."""

    parameter: str
    points: tuple[Point, ...] = ()
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def timed(self) -> tuple[Point, ...]:
        """The points that produced a lap."""
        return tuple(point for point in self.points if point.timed)

    @property
    def best(self) -> Point | None:
        """The fastest value, when any value was timed."""
        timed = self.timed
        if not timed:
            return None
        return min(timed, key=lambda point: point.best_lap_s or float("inf"))

    def scatter(self) -> float | None:
        """How much the best lap of a point moves on its own, across the sweep."""
        return scatter_of([point.best_lap_s for point in self.timed])

    def difference(self) -> float | None:
        """How much faster the best value was than the next best, in seconds.

        None when fewer than two values were timed. A number that is smaller
        than the scatter the sweep itself shows is not a result, and
        `is_a_result` is what says so.
        """
        return difference_of([point.best_lap_s for point in self.timed])

    def is_a_result(self) -> bool:
        """Whether the best value is faster by more than the sweep scatters."""
        return a_result([point.best_lap_s for point in self.timed])

    def is_at_the_edge(self) -> bool:
        """Whether the fastest value is the first or the last one tested.

        A sweep that stops at the edge of its own range has found the best of
        the values it drove, not the best the car will take. Measured on this
        machine: eighteen pounds was the fastest of sixteen, seventeen and
        eighteen, and it was also the highest value tried -- so the answer may
        lie past the end of the sweep, and the sweep does not say so on its
        own.
        """
        best = self.best
        if best is None or len(self.points) < 2:
            return False
        values = [point.value for point in self.points]
        return best.value in (min(values), max(values))

    def describe(self) -> str:
        """What the sweep found, in one sentence, without overclaiming."""
        best = self.best
        if best is None:
            return "no value of this sweep produced a lap the game counted"
        if not self.is_a_result():
            # A driver's next question is how close it was, so both numbers
            # are given: the gap between the best two values, and the smallest
            # gap this sweep could have called. The second is the sweep's own
            # scatter, which is what a difference has to clear.
            gap = self.difference()
            scatter = self.scatter()
            detail = ""
            if gap is not None and scatter is not None:
                detail = (
                    f": the two best values were {gap:.3f} s apart, and this sweep can "
                    f"only call a difference bigger than {scatter:.3f} s"
                )
            return (
                f"{self.parameter} = {best.value:g} was the fastest at "
                f"{float(best.best_lap_s or 0.0):.3f} s, but the difference from the "
                f"next value is inside the scatter of this sweep, so it is not a "
                f"result{detail}"
            )
        difference = self.difference()
        return (
            f"{self.parameter} = {best.value:g} was the fastest at "
            f"{float(best.best_lap_s or 0.0):.3f} s, {float(difference or 0.0):.3f} s "
            "clear of the next value, which is more than this sweep scatters"
        )


def scatter_of(best_laps: list[float | None]) -> float | None:
    """How much the best lap of a point moves on its own, across a sweep.

    The same measure the atlas uses for the lap time's own scatter: the
    median absolute deviation of the best laps, scaled so that it reads as a
    standard deviation. Below three points there is nothing to say, and None
    is the answer rather than a guess.
    """
    times = [value for value in best_laps if value is not None]
    if len(times) < 3:
        return None
    middle = _median(times)
    deviations = [abs(value - middle) for value in times]
    return 1.4826 * _median(deviations)


def difference_of(best_laps: list[float | None]) -> float | None:
    """How much faster the best value was than the next best, in seconds."""
    times = sorted(value for value in best_laps if value is not None)
    if len(times) < 2:
        return None
    return float(times[1]) - float(times[0])


def a_result(best_laps: list[float | None]) -> bool:
    """Whether the best value is faster by more than the sweep scatters."""
    difference = difference_of(best_laps)
    scatter = scatter_of(best_laps)
    if difference is None or scatter is None:
        return False
    return difference > scatter


class SweepError(RuntimeError):
    """Raised when a sweep cannot be planned or read."""


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0
