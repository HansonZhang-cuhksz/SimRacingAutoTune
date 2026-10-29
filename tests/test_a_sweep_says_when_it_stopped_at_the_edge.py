"""A sweep says when its best value is the edge of its own range.

A sweep that stops at the end of its range has found the best of the values it
drove, not the best the car will take. Measured on this machine: eighteen
pounds was the fastest of sixteen, seventeen and eighteen, and it was also the
highest value tried -- so the answer may lie past the end, and nothing in the
output said so.

That is the difference between an answer and a boundary, and a driver reading
"fastest" would take the boundary for the answer.
"""

from __future__ import annotations

import inspect

from acautotune import cli
from acautotune.optimization.sweep import Point, Sweep


def _sweep(*points: tuple[float, float]) -> Sweep:
    """A sweep of the eight-lap values this car has driven, with laps.

    Each value gets eight laps that repeat to five hundredths, which is what a
    stint at a pressure produces on this car.
    """
    rows = []
    for value, lap in points:
        spread = (-0.03, -0.01, -0.02, 0.04, 0.01, -0.04, 0.05, -0.02)
        rows.append(
            Point(
                value=value,
                best_lap_s=lap,
                laps=8,
                steady_laps=tuple(lap + offset for offset in spread),
            )
        )
    return Sweep(parameter="PRESSURE_LF", points=tuple(rows))


def test_the_real_sweep_was_at_the_edge() -> None:
    """The eight-lap pressure sweep: 18 was fastest and 18 was the highest.

    Sixteen and seventeen were the same to four thousandths of a second, so
    the car was still getting faster at the top of the range. Whether the gap
    is the car or the driving is a separate question, and it is the sweep's own
    yardstick that answers it.
    """
    sweep = _sweep((16.0, 71.633), (17.0, 71.637), (18.0, 71.577))

    assert sweep.is_at_the_edge() is True


def test_a_best_value_inside_the_range_is_not_at_the_edge() -> None:
    """A peak the sweep went past on both sides is an answer."""
    sweep = _sweep((16.0, 71.700), (17.0, 71.600), (18.0, 71.690))

    assert sweep.is_at_the_edge() is False


def test_the_lowest_value_being_fastest_is_at_the_edge_too() -> None:
    """The range can be wrong in either direction."""
    sweep = _sweep((16.0, 71.500), (17.0, 71.600), (18.0, 71.690))

    assert sweep.is_at_the_edge() is True


def test_the_command_says_the_best_may_lie_past_the_range() -> None:
    """A boundary is named as a boundary."""
    source = inspect.getsource(cli.cmd_sweep)

    assert "is_at_the_edge()" in source
    assert "past the end of this sweep" in source
