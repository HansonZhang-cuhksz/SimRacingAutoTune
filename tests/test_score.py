"""Tests for scoring the time layer against the car.

The model says what a change is worth before the car is driven. That is a
prediction, and a prediction nobody scores is advice that cannot be wrong.
The score is held to the yardstick the atlas carries: how much this car's
lap time moves on its own at this track.
"""

from __future__ import annotations

from acautotune.optimization.score import FAILED, HELD, UNSCORED, score


def test_a_prediction_inside_the_yardstick_held() -> None:
    judged = score(-0.033, -0.020, 0.067)

    assert judged.verdict == HELD
    assert judged.held
    assert not judged.failed
    assert "0.067" in judged.reason


def test_a_prediction_further_out_than_the_yardstick_failed() -> None:
    judged = score(-0.150, 0.010, 0.067)

    assert judged.verdict == FAILED
    assert judged.failed
    assert judged.error_s < 0.0  # the model said it would be quicker, and it was not


def test_a_prediction_is_not_scored_without_a_yardstick() -> None:
    """Below three rounds the atlas says nothing about the scatter, and a
    prediction judged against a guess is not judged."""
    judged = score(-0.033, -0.020, None)

    assert judged.verdict == UNSCORED
    assert "too few rounds" in judged.reason


def test_a_prediction_is_not_scored_without_a_measurement() -> None:
    judged = score(-0.033, None, 0.067)

    assert judged.verdict == UNSCORED
    assert "not timed" in judged.reason


def test_a_change_the_model_said_nothing_about_is_not_scored() -> None:
    judged = score(None, -0.020, 0.067)

    assert judged.verdict == UNSCORED
    assert "made no prediction" in judged.reason


def test_a_sign_error_counts_as_wrong() -> None:
    """A model that says a change gains two tenths when the car loses two is
    wrong by four tenths, not by nothing."""
    judged = score(-0.200, 0.200, 0.067)

    assert judged.verdict == FAILED
    assert judged.error_s == -0.4
