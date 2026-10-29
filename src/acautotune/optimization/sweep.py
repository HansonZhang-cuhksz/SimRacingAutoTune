from __future__ import annotations

from dataclasses import dataclass, field

from ..diagnosis.pace import SIGNIFICANCE, standard_error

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
# * it can say whether that difference is bigger than the driving alone is
#   worth, measured from the laps at the two values being compared -- which is
#   the only way a difference is a result;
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
    #: The lap times of this value's laps that are the car lapping.
    #:
    #: The lap out of the pits, a lap the car stopped on and the lap after one
    #: are left out by the pace layer's own rule, and it is these laps that say
    #: how much a lap at this value moves by chance.
    steady_laps: tuple[float, ...] = ()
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

    def two_best(self) -> tuple[Point, ...]:
        """The two fastest values, fastest first.

        A sweep's question is whether the fastest value is faster than the one
        behind it, so those two are the pair that carries the answer.
        """
        return tuple(sorted(self.timed, key=lambda point: point.best_lap_s or float("inf"))[:2])

    def limit_s(self) -> float | None:
        """The smallest gap a value has to win by for the win to be a result.

        It comes from the laps themselves: how much the mean of a value's own
        laps moves by chance, twice over, once for each of the two values being
        compared. Below two such laps at either value there is nothing to say
        and None is the answer rather than a guess.
        """
        pair = self.two_best()
        if len(pair) < 2:
            return None
        errors = []
        for point in pair:
            if len(point.steady_laps) < 2:
                return None
            errors.append(standard_error(point.steady_laps))
        return SIGNIFICANCE * sum(errors)

    def scatter(self) -> float | None:
        """How much a lap at one of the two best values moves on its own.

        This is the yardstick on its own, without the doubling the gap has to
        clear: it is what a driver means by "this track is worth about a tenth
        to me today".
        """
        limit = self.limit_s()
        if limit is None:
            return None
        return limit / SIGNIFICANCE

    def difference(self) -> float | None:
        """How much faster the best value was than the next best, in seconds.

        None when fewer than two values were timed. A number that is smaller
        than the yardstick `limit_s` is not a result, and `is_a_result` is what
        says so.
        """
        return difference_of([point.best_lap_s for point in self.timed])

    def is_a_result(self) -> bool:
        """Whether the best value is faster by more than the driving could be.

        Measured on this machine, twice, and this is why the yardstick is the
        laps and not the spread of the values: a sweep of sixteen, seventeen
        and eighteen pounds called a 0.056 s gap a result because two of its
        three values happened to agree to four thousandths, and a sweep of
        eighteen, nineteen and twenty -- a clean order, 71.578, 71.700, 71.809
        -- called a 0.122 s gap no result because the three values were spread
        out. Both estimates were of the values being compared, so a wide real
        effect read as noise and a narrow one read as quiet.
        """
        difference = self.difference()
        limit = self.limit_s()
        if difference is None or limit is None:
            return False
        return difference > limit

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
            # gap the laps at those two values could have resolved.
            gap = self.difference()
            limit = self.limit_s()
            detail = ""
            if gap is not None and limit is not None:
                detail = (
                    f": the two best values were {gap:.3f} s apart, and the laps at "
                    f"those two values can only resolve a difference bigger than "
                    f"{limit:.3f} s"
                )
            elif gap is not None:
                detail = (
                    f": the two best values were {gap:.3f} s apart, and there were too "
                    "few laps at one of them to say whether that is real"
                )
            return (
                f"{self.parameter} = {best.value:g} was the fastest at "
                f"{float(best.best_lap_s or 0.0):.3f} s, but the difference from the "
                f"next value is inside what the driving alone is worth, so it is not a "
                f"result{detail}"
            )
        difference = self.difference()
        return (
            f"{self.parameter} = {best.value:g} was the fastest at "
            f"{float(best.best_lap_s or 0.0):.3f} s, {float(difference or 0.0):.3f} s "
            "clear of the next value, which is more than the driving alone is worth"
        )


def difference_of(best_laps: list[float | None]) -> float | None:
    """How much faster the best value was than the next best, in seconds."""
    times = sorted(value for value in best_laps if value is not None)
    if len(times) < 2:
        return None
    return float(times[1]) - float(times[0])


class SweepError(RuntimeError):
    """Raised when a sweep cannot be planned or read."""
