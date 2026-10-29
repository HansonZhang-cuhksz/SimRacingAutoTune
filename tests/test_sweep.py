"""Tests for a sweep: one adjustment, several values, and what it can say.

A sweep is the instrument for measuring a law, because it holds the car, the
track and the driver fixed and changes one thing. What it must not do is call
a difference a result when the sweep's own laps scatter by more than the
difference.
"""

from __future__ import annotations

import pytest

from acautotune.optimization.sweep import Point, Sweep


def _point(value: float, best: float | None, laps: int = 5) -> Point:
    return Point(value=value, best_lap_s=best, laps=laps)


def test_the_fastest_value_is_the_best() -> None:
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(24.0, 72.10),
            _point(26.0, 71.60),
            _point(28.0, 71.90),
        ),
    )

    best = sweep.best

    assert best is not None
    assert best.value == 26.0
    assert best.best_lap_s == pytest.approx(71.60)


def test_a_clear_win_is_a_result() -> None:
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(24.0, 72.40),
            _point(26.0, 71.60),
            _point(28.0, 72.50),
        ),
    )

    assert sweep.difference() == pytest.approx(0.80)
    assert sweep.scatter() is not None
    assert sweep.is_a_result() is True
    assert "clear of the next value" in sweep.describe()


def test_a_win_inside_the_scatter_is_not_a_result() -> None:
    """A sweep whose own points scatter by more than the gap has found
    nothing, and saying so is the answer."""
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(24.0, 71.60),
            _point(25.0, 71.58),
            _point(26.0, 71.70),
            _point(27.0, 72.60),
        ),
    )

    assert sweep.difference() == pytest.approx(0.02)
    assert sweep.scatter() == pytest.approx(0.089, abs=0.01)
    assert sweep.is_a_result() is False
    assert "not a result" in sweep.describe()
    # A driver's next question is how close it was, so both numbers are given:
    # the gap between the two best values, and the smallest gap this sweep
    # could have called. Measured on this machine: the first live pressure
    # sweep found the two best values 0.048 s apart against a yardstick of
    # 0.056 s, which is a miss a reader can judge for themselves.
    sentence = sweep.describe()
    assert "0.020 s apart" in sentence
    assert "bigger than" in sentence


def test_below_three_points_there_is_no_yardstick() -> None:
    """Two points give a difference and no way to know whether it means
    anything, so the answer is that it cannot be judged."""
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(_point(24.0, 72.00), _point(26.0, 71.80)),
    )

    assert sweep.difference() == pytest.approx(0.20)
    assert sweep.scatter() is None
    assert sweep.is_a_result() is False


def test_a_point_that_was_not_timed_is_left_out() -> None:
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(24.0, 72.10),
            Point(value=26.0, best_lap_s=None, laps=0),
            _point(28.0, 71.90),
        ),
    )

    assert len(sweep.timed) == 2
    assert sweep.best is not None
    assert sweep.best.value == 28.0


def test_a_sweep_where_nothing_was_timed_says_so() -> None:
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(Point(value=24.0, laps=0), Point(value=26.0, laps=0)),
    )

    assert sweep.best is None
    assert "no value" in sweep.describe()


def test_one_timed_value_is_not_a_comparison() -> None:
    sweep = Sweep(parameter="PRESSURE_LF", points=(_point(26.0, 71.60),))

    assert sweep.difference() is None
    assert sweep.is_a_result() is False
    assert "not a result" in sweep.describe()


def test_a_point_carries_the_grip_it_made() -> None:
    """The grip is what tells a sweep why a value was faster, when the lap
    time alone cannot."""
    point = Point(value=26.0, best_lap_s=71.60, grip=1.196, grip_samples=23012, laps=5)

    assert point.timed
    assert point.grip == pytest.approx(1.196)
    assert point.grip_samples == 23012
