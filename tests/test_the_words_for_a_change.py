"""The words the tool uses for a change.

A driver reads "TOE_OUT_LF: mark 5 -> 4" and then the words after it. Those
words were "softer", which is a statement about compliance: a spring goes
softer, and a toe angle does not. The tool was describing an adjustment in a
vocabulary that belongs to a different one.

A spring, a bar and a damper go softer and stiffer. Everything else goes down
and up, which is true of every adjustment and cannot say something about the
car that is not so.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import read_car
from acautotune.ac.setups import describe_change
from acautotune.paths import discover

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


@pytest.fixture(scope="module")
def spec():
    return read_car(discover().install_root, "bmw_z4_gt3")


def _describe(spec, key: str, before: float, after: float) -> str:
    return describe_change(spec, spec.parameter(key), before, after)


def test_a_softer_bar_is_softer(spec) -> None:
    assert "softer" in _describe(spec, "ARB_FRONT", 4.0, 3.0)


def test_a_stiffer_bar_is_stiffer(spec) -> None:
    assert "stiffer" in _describe(spec, "ARB_FRONT", 3.0, 4.0)


def test_a_softer_spring_is_softer(spec) -> None:
    assert "softer" in _describe(spec, "SPRING_RATE_LF", 170.0, 160.0)


def test_less_toe_out_is_not_softer(spec) -> None:
    """Toe is an angle. A car does not get softer by pointing its wheels
    straighter."""
    words = _describe(spec, "TOE_OUT_LF", 5.0, 4.0)

    assert "softer" not in words
    assert "down" in words
    assert "mark 5 -> 4" in words


def test_more_toe_out_is_not_stiffer(spec) -> None:
    words = _describe(spec, "TOE_OUT_LF", 4.0, 5.0)

    assert "stiffer" not in words
    assert "up" in words


def test_the_physical_change_is_still_named(spec) -> None:
    """The mark is what the driver sets; the value behind it is still useful."""
    words = _describe(spec, "TOE_OUT_LF", 5.0, 4.0)

    assert "physical" in words
