"""Checking a prescription against what the car did.

A rule's `expected` prose says what should happen when a change is made.
This module asks the harder question: did it?

The comparison is between two sessions of the same car on the same track
with one adjustment changed, and it is made on the car's behaviour rather
than on the lap time. The balance and the roll split are properties of the
car; the pace belongs to whoever was driving, and it moves as that person
learns. A change that improved the car and cost the driver time is a real
outcome, and the tool has to be able to see both halves of it.

A measure counts as moved when the change is larger than the scatter of
that measure inside the sessions, so a difference the car's own spread
could have produced is not called a result.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..telemetry.balance import BalanceReport
from .rules import Signature

#: How many standard errors a change has to clear to count as a result.
SIGNIFICANCE = 2.0

CONFIRMED = "confirmed"
PARTLY = "partly confirmed"
FALSIFIED = "falsified"
UNCLEAR = "unclear"


@dataclass(frozen=True)
class Measured:
    """One measure, before and after the change."""

    measure: str
    before: float
    after: float
    direction: str
    moved: bool
    significant: bool


@dataclass(frozen=True)
class Verification:
    """The verdict on a prescription."""

    verdict: str
    measurements: tuple[Measured, ...]
    reason: str

    @property
    def confirmed(self) -> bool:
        return self.verdict == CONFIRMED

    @property
    def partly(self) -> bool:
        """Whether the change held for the measures that moved, but not for all."""
        return self.verdict == PARTLY

    @property
    def falsified(self) -> bool:
        return self.verdict == FALSIFIED


def _values(report: BalanceReport, name: str) -> list[float]:
    """Every lap's value of one measure."""
    if name == "bottoming_events":
        return [float(lap.bottoming_events) for lap in report.laps]
    return [float(value) for value in report.attribute(name)]


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _standard_error(values: list[float]) -> float:
    """How much the mean of these values moves by chance."""
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance) / math.sqrt(len(values))


def _measure(
    before: BalanceReport, after: BalanceReport, signature: Signature
) -> Measured | None:
    """One measure, before and after, and whether it moved as predicted."""
    before_values = _values(before, signature.measure)
    after_values = _values(after, signature.measure)
    before_median = _median(before_values)
    after_median = _median(after_values)
    if before_median is None or after_median is None:
        return None

    error = math.hypot(
        _standard_error(before_values), _standard_error(after_values)
    )
    difference = after_median - before_median
    significant = abs(difference) > SIGNIFICANCE * error if error > 0 else difference != 0

    moved = difference < 0 if signature.direction == "falls" else difference > 0

    return Measured(
        measure=signature.measure,
        before=before_median,
        after=after_median,
        direction=signature.direction,
        moved=moved,
        significant=significant,
    )


def verify(
    before: BalanceReport, after: BalanceReport, signature: tuple[Signature, ...]
) -> Verification:
    """Check a prediction against a second session.

    The verdict is `confirmed` when every measure that moved, moved the
    way the rule said it would; `falsified` when one of them moved the
    other way; and `unclear` when nothing moved far enough to be called a
    result, or when the measures disagree with each other.
    """
    if not signature:
        return Verification(
            verdict=UNCLEAR,
            measurements=(),
            reason="the rule makes no claim that can be measured",
        )

    measurements = []
    for item in signature:
        measured = _measure(before, after, item)
        if measured is not None:
            measurements.append(measured)

    if not measurements:
        return Verification(
            verdict=UNCLEAR,
            measurements=(),
            reason="the log does not carry the measures the rule talks about",
        )

    significant = [item for item in measurements if item.significant]
    if not significant:
        return Verification(
            verdict=UNCLEAR,
            measurements=tuple(measurements),
            reason="nothing moved further than the car scatters on its own",
        )

    wrong = [item for item in significant if not item.moved]
    if wrong:
        names = ", ".join(item.measure for item in wrong)
        return Verification(
            verdict=FALSIFIED,
            measurements=tuple(measurements),
            reason=f"{names} moved the other way",
        )

    # A rule can name a direct effect and the consequence that follows from
    # it. The direct one is the cleaner measurement, because the consequence
    # also depends on how the car was driven, so an inconclusive consequence
    # does not undo a confirmed cause.
    #
    # A rule that holds for one measure and not for another has not been
    # confirmed, and calling it confirmed is how a prescription that only
    # half worked ends up trusted. It is partly confirmed, and the measure
    # that stayed quiet is named.
    quiet = [item for item in measurements if not item.significant]
    if quiet:
        names = ", ".join(item.measure for item in quiet)
        return Verification(
            verdict=PARTLY,
            measurements=tuple(measurements),
            reason=(
                "the measures that moved did so as predicted; "
                f"{names} did not move far enough to say"
            ),
        )

    return Verification(
        verdict=CONFIRMED,
        measurements=tuple(measurements),
        reason="every measure the rule names moved the way it said it would",
    )
