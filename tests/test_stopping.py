"""Tests for when the search has gone as far as this tool can see.

A round of the loop is a stint of the car, and a change worth less than the
lap time moves on its own cannot be told from the driving by any number of
stints. Stopping there is the answer; stopping for any other reason is the
search giving up early.
"""

from __future__ import annotations

import pytest

from acautotune.optimization.stopping import nothing_left_to_learn


def test_a_change_smaller_than_the_yardstick_stops_the_search() -> None:
    decided = nothing_left_to_learn(-0.005, 0.067)

    assert decided.stop is True
    assert "0.005" in decided.reason
    assert "0.067" in decided.reason
    assert "measure the driving" in decided.reason


def test_a_change_bigger_than_the_yardstick_does_not() -> None:
    """A gain the lap time could not have produced on its own is worth a
    stint, however small in absolute terms."""
    assert nothing_left_to_learn(-0.120, 0.067).stop is False


def test_a_change_exactly_the_size_of_the_yardstick_does_not() -> None:
    """The boundary belongs to the search: the yardstick is the scatter, and
    a change that reaches it is not inside it."""
    assert nothing_left_to_learn(-0.067, 0.067).stop is False


def test_a_change_the_model_cannot_price_does_not_stop_the_search() -> None:
    """Nothing known is not the same as too small. A search that stopped
    because its model was silent would stop at the second round."""
    decided = nothing_left_to_learn(None, 0.067)

    assert decided.stop is False
    assert decided.reason == ""


def test_no_yardstick_does_not_stop_the_search() -> None:
    """With fewer than three rounds there is no measure of how much the lap
    time moves, so nothing can be called too small."""
    assert nothing_left_to_learn(-0.001, None).stop is False


def test_a_yardstick_of_zero_is_no_yardstick() -> None:
    """A scatter of zero would make every change infinite by comparison,
    which is the wrong way round: it means the yardstick was not measured."""
    assert nothing_left_to_learn(-0.001, 0.0).stop is False


def test_a_change_the_model_says_costs_time_stops_the_search() -> None:
    """A cost that is larger than the scatter is not worth a stint either,
    and the reason says the magnitude, which is what a driver reads."""
    decided = nothing_left_to_learn(+0.030, 0.067)

    assert decided.stop is True
    assert "0.030" in decided.reason


@pytest.mark.parametrize("worth", [-1.0, -0.2, 0.2, 1.0])
def test_a_large_difference_in_either_direction_keeps_the_search_going(
    worth: float,
) -> None:
    assert nothing_left_to_learn(worth, 0.067).stop is False
