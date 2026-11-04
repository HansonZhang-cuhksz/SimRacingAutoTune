"""Tests for a sweep: one adjustment, several values, and what it can say.

A sweep is the instrument for measuring a law, because it holds the car, the
track and the driver fixed and changes one thing. What it must not do is claim
an order that its own driving cannot support.

Two things are tested here, and both were learned from live runs on this car.

The yardstick is the laps, not the values. The first version measured the spread
of the values being compared, so a wide real effect read as noise and a narrow
one read as quiet: a 0.056 s gap was called a result on one sweep and a 0.122 s
gap was called nothing on the next.

The top two values may be the same car. Eight laps at seventeen pounds and eight
at eighteen came out 71.595 s and 71.578 s, which is a hundredth of a second --
the order of the sweep's own noise. A tool that reported "eighteen was fastest"
from that would be reporting the order of its own noise, so the values it cannot
separate are reported as a group.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import pytest

from acautotune import cli
from acautotune.optimization.sweep import Point, Sweep

#: How eight laps at one value move around their best, in seconds.
#:
#: Measured on this car at Magione: the laps of a stint sit within about a tenth
#: of the best, which is a standard deviation near five hundredths.
SPREAD = (-0.05, 0.03, -0.01, 0.06, -0.03, 0.04, 0.02, -0.06)

#: The three values of the sweep of 29 October, and their best laps.
WIDE = ((18.0, 71.578), (19.0, 71.700), (20.0, 71.809))

#: The sweep of the same evening, where the top two are a hundredth apart.
TIE = ((17.0, 71.595), (18.0, 71.578), (19.0, 71.700))

#: Sixteen, seventeen and eighteen: three values inside six hundredths.
NARROW = ((16.0, 71.633), (17.0, 71.637), (18.0, 71.577))


def _point(value: float, best: float | None = None, spread=SPREAD) -> Point:
    """One value of a sweep, with the laps the car drove at it."""
    if best is None:
        return Point(value=value, best_lap_s=None, laps=0)
    return Point(
        value=value,
        best_lap_s=best,
        laps=len(spread),
        steady_laps=tuple(best + offset for offset in spread),
    )


def _sweep(points: tuple[tuple[float, float], ...]) -> Sweep:
    return Sweep(
        parameter="PRESSURE_LF",
        points=tuple(_point(value, best) for value, best in points),
    )


def test_the_fastest_value_is_the_best() -> None:
    sweep = _sweep(WIDE)

    best = sweep.best

    assert best is not None
    assert best.value == 18.0
    assert best.best_lap_s == pytest.approx(71.578)


def test_a_win_bigger_than_the_driving_is_a_result() -> None:
    """Measured on this car at Magione: 71.578, 71.700 and 71.809 s.

    The values are in a clear order and the laps at each value repeat to within
    a tenth, so the 0.122 s between the best two is the car and not the driver.
    """
    sweep = _sweep(WIDE)

    assert sweep.difference() == pytest.approx(0.122, abs=0.001)
    assert sweep.limit_s() is not None and sweep.limit_s() < 0.10
    assert sweep.is_a_result() is True

    sentence = sweep.describe()
    assert "was the fastest at" in sentence
    assert "clear of 19" in sentence
    assert "more than the driving alone is worth" in sentence


def test_a_win_inside_the_driving_is_not_a_result() -> None:
    """Three values inside six hundredths is not an order.

    Measured on this machine: sixteen, seventeen and eighteen pounds came out
    71.633, 71.637 and 71.577 s. The best of them is a hundredth clear of the
    two behind it, and that is the noise, not the car.
    """
    sweep = _sweep(NARROW)

    assert sweep.is_a_result() is False
    assert len(sweep.tied_with_best()) == 3, "all three are the same car here"

    sentence = sweep.describe()
    assert "not a result" in sentence
    assert "apart" in sentence


def test_the_top_two_that_cannot_be_told_apart_are_named_as_a_group() -> None:
    """The tie is the answer, and it is said rather than hidden.

    Measured on this machine: seventeen and eighteen pounds came out 71.595 and
    71.578 s, and nineteen was 71.700 s. Eighteen is the fastest and seventeen
    is the same car; they are both clear of nineteen.
    """
    sweep = _sweep(TIE)

    tied = sweep.tied_with_best()

    assert [point.value for point in tied] == [18.0, 17.0]
    assert sweep.beyond_the_tie() is not None
    assert sweep.beyond_the_tie().value == 19.0
    assert sweep.is_a_result() is True

    sentence = sweep.describe()
    assert "PRESSURE_LF = 18 and 17" in sentence
    assert "cannot be told apart" in sentence
    assert "clear of 19" in sentence


def test_a_group_that_takes_every_value_has_found_nothing() -> None:
    """A tie that reaches the last value separates nothing at all."""
    sweep = _sweep(((24.0, 71.64), (25.0, 71.60), (26.0, 71.62), (27.0, 71.58)))

    assert len(sweep.tied_with_best()) == 4
    assert sweep.beyond_the_tie() is None
    assert sweep.is_a_result() is False


def test_below_two_laps_there_is_no_yardstick() -> None:
    """One lap a value says nothing about how much that value moves."""
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(
            Point(value=18.0, best_lap_s=71.60, laps=1, steady_laps=(71.60,)),
            Point(value=19.0, best_lap_s=71.80, laps=1, steady_laps=(71.80,)),
        ),
    )

    assert sweep.difference() == pytest.approx(0.20)
    assert sweep.limit_s() is None
    assert sweep.scatter() is None
    assert sweep.is_a_result() is False


def test_a_point_that_was_not_timed_is_left_out() -> None:
    sweep = Sweep(
        parameter="PRESSURE_LF",
        points=(_point(16.0, 71.633), _point(17.0), _point(18.0, 71.577)),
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
    sweep = _sweep(((26.0, 71.60),))

    assert sweep.difference() is None
    assert sweep.is_a_result() is False
    assert "not a result" in sweep.describe()


def test_the_fastest_value_at_the_edge_of_the_range_says_so() -> None:
    """A sweep that stops at its own end has not found the best the car takes."""
    sweep = _sweep(WIDE)

    assert sweep.is_at_the_edge() is True


def test_a_best_value_inside_the_range_is_not_at_the_edge() -> None:
    sweep = _sweep(TIE)

    assert sweep.is_at_the_edge() is False


def test_a_point_carries_the_grip_it_made() -> None:
    """The grip is what tells a sweep why a value was faster, when the lap
    time alone cannot."""
    point = Point(
        value=26.0,
        best_lap_s=71.60,
        grip=1.196,
        grip_samples=23012,
        laps=5,
        steady_laps=tuple(71.60 + offset for offset in SPREAD[:5]),
    )

    assert point.timed
    assert point.grip == pytest.approx(1.196)
    assert point.grip_samples == 23012


def test_cmd_sweep_refuses_tyre_compound(monkeypatch) -> None:
    args = Namespace(
        install="c:/fake_install",
        documents="c:/fake_docs",
        car="ks_bmw_m235i_racing",
        track="magione",
        layout="",
        parameter="TYRES",
        values=None,
        step=None,
        laps=8,
    )
    monkeypatch.setattr(cli, "_paths", lambda a: Namespace(install_root=Path(a.install), documents_root=Path(a.documents)))
    monkeypatch.setattr(cli, "read_car", lambda root, car: None)
    monkeypatch.setattr("acautotune.ac.tracks.read_track", lambda root, track, layout: Namespace(ai_line="fake_line"))
    result = cli.cmd_sweep(args)
    assert result == 2


@pytest.mark.parametrize("param", ["ABS", "TC", "TRACTION_CONTROL"])
def test_cmd_sweep_refuses_driver_aids(monkeypatch, param: str) -> None:
    args = Namespace(
        install="c:/fake_install",
        documents="c:/fake_docs",
        car="ks_bmw_m235i_racing",
        track="magione",
        layout="",
        parameter=param,
        values=None,
        step=None,
        laps=8,
    )
    monkeypatch.setattr(cli, "_paths", lambda a: Namespace(install_root=Path(a.install), documents_root=Path(a.documents)))
    monkeypatch.setattr(cli, "read_car", lambda root, car: None)
    monkeypatch.setattr("acautotune.ac.tracks.read_track", lambda root, track, layout: Namespace(ai_line="fake_line"))
    result = cli.cmd_sweep(args)
    assert result == 2


def test_cmd_sweep_refuses_fuel(monkeypatch) -> None:
    args = Namespace(
        install="c:/fake_install",
        documents="c:/fake_docs",
        car="ks_bmw_m235i_racing",
        track="magione",
        layout="",
        parameter="FUEL",
        values=None,
        step=None,
        laps=8,
    )
    monkeypatch.setattr(cli, "_paths", lambda a: Namespace(install_root=Path(a.install), documents_root=Path(a.documents)))
    monkeypatch.setattr(cli, "read_car", lambda root, car: None)
    monkeypatch.setattr("acautotune.ac.tracks.read_track", lambda root, track, layout: Namespace(ai_line="fake_line"))
    result = cli.cmd_sweep(args)
    assert result == 2










