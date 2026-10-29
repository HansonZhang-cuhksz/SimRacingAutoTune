"""Tests for a sweep: one adjustment, several values, and what it can say.

A sweep is the instrument for measuring a law, because it holds the car, the
track and the driver fixed and changes one thing. What it must not do is call a
difference a result when the driving alone is worth more than the difference.

The yardstick is the laps, not the values. That distinction is the whole point
of this file: the first version measured the spread of the values being
compared, so a wide real effect read as noise and a narrow one read as quiet.
Both of the sweeps this project has run on a real car are here, with the lap
times they produced.
"""

from __future__ import annotations

import pytest

from acautotune.optimization.sweep import Point, Sweep


def _point(value: float, *lap_times: float) -> Point:
    """One value of a sweep, with the laps the car drove at it."""
    return Point(
        value=value,
        best_lap_s=min(lap_times) if lap_times else None,
        laps=len(lap_times),
        steady_laps=tuple(lap_times),
    )


#: The laps of eight runs at one pressure, which is what a stint produces.
TIGHT = (
    (71.60, 71.65, 71.58, 71.71, 71.66, 71.60, 71.69, 71.63),
    (71.68, 71.72, 71.70, 71.76, 71.69, 71.71, 71.78, 71.70),
    (71.78, 71.82, 71.80, 71.86, 71.81, 71.79, 71.88, 71.80),
)

#: The same, on a day the car was not repeating itself.
LOOSE = (
    (71.60, 71.75, 71.52, 71.83, 71.45, 71.70, 71.58, 71.90),
    (71.58, 71.72, 71.50, 71.80, 71.44, 71.68, 71.55, 71.86),
    (71.70, 71.84, 71.62, 71.92, 71.56, 71.80, 71.68, 71.96),
)


def test_the_fastest_value_is_the_best() -> None:
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(18.0, *TIGHT[0]),
            _point(19.0, *TIGHT[1]),
            _point(20.0, *TIGHT[2]),
        ),
    )

    best = sweep.best

    assert best is not None
    assert best.value == 18.0


def test_a_win_bigger_than_the_driving_is_a_result() -> None:
    """Measured on this car at Magione: 71.578, 71.700, 71.809 over eight laps.

    The values are in a clear order and the laps at each value repeat to about
    five hundredths, so the 0.122 s between the best two is the car and not
    the driving.
    """
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(18.0, *TIGHT[0]),
            _point(19.0, *TIGHT[1]),
            _point(20.0, *TIGHT[2]),
        ),
    )

    assert sweep.difference() == pytest.approx(0.10, abs=0.03)
    assert sweep.limit_s() is not None and sweep.limit_s() < 0.10
    assert sweep.is_a_result() is True
    assert "clear of the next value" in sweep.describe()


def test_a_win_inside_the_driving_is_not_a_result() -> None:
    """The same values on a day the car was not repeating itself.

    The gap between the two best values is the same, and it is not a result,
    because the laps at each value move by more than the gap.
    """
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(18.0, *LOOSE[0]),
            _point(19.0, *LOOSE[1]),
            _point(20.0, *LOOSE[2]),
        ),
    )

    assert sweep.limit_s() is not None and sweep.limit_s() > 0.05
    assert sweep.is_a_result() is False
    assert "not a result" in sweep.describe()


def test_a_wide_real_effect_is_not_read_as_noise() -> None:
    """The fault this measure was rewritten for.

    Measured on this machine: a sweep of sixteen, seventeen and eighteen
    pounds was called a result on a 0.056 s gap, because two of its three
    values happened to agree to four thousandths -- and the same day a sweep of
    eighteen, nineteen and twenty, a clean order spread over 0.23 s, was called
    no result at all on a 0.122 s gap. Both numbers were estimates of the
    values being compared, so a wide effect inflated the yardstick and a narrow
    one collapsed it.
    """
    wide = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(18.0, *TIGHT[0]),
            _point(19.0, *TIGHT[1]),
            _point(20.0, *TIGHT[2]),
        ),
    )
    narrow = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(16.0, *TIGHT[0]),
            _point(17.0, *(value + 0.004 for value in TIGHT[1])),
            _point(18.0, *(value - 0.056 for value in TIGHT[0])),
        ),
    )

    assert wide.is_a_result() is True, "a 0.12 s gap with repeating laps is a result"
    assert narrow.is_a_result() is False, "a 0.056 s gap is inside the driving"


def test_below_two_laps_there_is_no_yardstick() -> None:
    """One lap a value says nothing about how much that value moves."""
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(_point(18.0, 71.60), _point(19.0, 71.80)),
    )

    assert sweep.difference() == pytest.approx(0.20)
    assert sweep.limit_s() is None
    assert sweep.scatter() is None
    assert sweep.is_a_result() is False


def test_a_point_that_was_not_timed_is_left_out() -> None:
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(18.0, *TIGHT[0]),
            Point(value=19.0, best_lap_s=None, laps=0),
            _point(20.0, *TIGHT[2]),
        ),
    )

    assert len(sweep.timed) == 2
    assert sweep.best is not None
    assert sweep.best.value == 18.0


def test_a_sweep_where_nothing_was_timed_says_so() -> None:
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(Point(value=24.0, laps=0), Point(value=26.0, laps=0)),
    )

    assert sweep.best is None
    assert "no value" in sweep.describe()


def test_one_timed_value_is_not_a_comparison() -> None:
    sweep = Sweep(parameter="PRESSURE_LF", points=(_point(26.0, *TIGHT[0]),))

    assert sweep.difference() is None
    assert sweep.is_a_result() is False
    assert "not a result" in sweep.describe()


def test_the_fastest_value_at_the_edge_of_the_range_says_so() -> None:
    """A sweep that stops at its own end has not found the best the car takes."""
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(
            _point(18.0, *TIGHT[0]),
            _point(19.0, *TIGHT[1]),
            _point(20.0, *TIGHT[2]),
        ),
    )

    assert sweep.is_at_the_edge() is True


def test_a_point_carries_the_grip_it_made() -> None:
    """The grip is what tells a sweep why a value was faster, when the lap
    time alone cannot."""
    point = Point(
        value=26.0,
        best_lap_s=71.60,
        grip=1.196,
        grip_samples=23012,
        laps=5,
        steady_laps=TIGHT[0][:5],
    )

    assert point.timed
    assert point.grip == pytest.approx(1.196)
    assert point.grip_samples == 23012
