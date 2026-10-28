"""Tests for a change that cost time coming back out of the car.

The lap time is the objective. A change whose mechanism held can still have made
the car slower, and the atlas refuses that direction again -- but refusing it is
not enough. If the change is left fitted, the next round diagnoses a car that is
worse than the one before it and builds its change on top of the loss, which is a
search walking away from the optimum it was asked to find.

`RoundVerdict` is the number that decides it, and these tests are about that
number: a loss too big for the driving to have made it is a loss; anything
smaller is the driving.
"""

from __future__ import annotations

import pytest

from acautotune.cli import RoundVerdict


def test_a_loss_too_big_for_the_driving_is_worth_reverting() -> None:
    checked = RoundVerdict(
        verdict="confirmed",
        lap_time_before_s=72.000,
        lap_time_after_s=72.400,
        scatter_s=0.067,
    )

    assert checked.cost_s == pytest.approx(0.400)
    assert checked.worth_reverting is True


def test_a_loss_inside_the_scatter_is_the_driving() -> None:
    """A change is not undone on the strength of the driving."""
    checked = RoundVerdict(
        verdict="confirmed",
        lap_time_before_s=72.000,
        lap_time_after_s=72.030,
        scatter_s=0.067,
    )

    assert checked.cost_s == pytest.approx(0.030)
    assert checked.worth_reverting is False


def test_a_loss_that_only_clears_one_scatter_is_the_driving() -> None:
    """The difference of two rounds carries the scatter of both of them.

    This is the threshold the refusal to offer a direction again uses, and a
    revert that fired on a weaker number would undo a change the atlas still
    considers worth offering.
    """
    checked = RoundVerdict(
        verdict="confirmed",
        lap_time_before_s=72.000,
        lap_time_after_s=72.100,
        scatter_s=0.067,
    )

    assert checked.cost_s == pytest.approx(0.100)
    assert checked.cost_s > checked.scatter_s
    assert checked.worth_reverting is False


def test_the_revert_and_the_refusal_ask_at_the_same_limit() -> None:
    """One limit, two questions, so they cannot drift apart.

    A direction the atlas will offer again is a direction the loop must not have
    already undone, and a direction the atlas refuses is one the car should not
    be left carrying. Both read the factor from the same place.

    The scatter is a sixteenth of a second here so that the limit and the loss
    are exact in binary, because the comparison is strict: a decimal scatter
    puts the two sides of it a rounding error apart and the test would then be
    measuring the arithmetic rather than the limit.
    """
    from acautotune.diagnosis.playbook import LOSS_LIMIT

    scatter = 0.0625
    exactly_at_the_limit = RoundVerdict(
        verdict="confirmed",
        lap_time_before_s=72.0,
        lap_time_after_s=72.0 + LOSS_LIMIT * scatter,
        scatter_s=scatter,
    )
    past_the_limit = RoundVerdict(
        verdict="confirmed",
        lap_time_before_s=72.0,
        lap_time_after_s=72.0 + LOSS_LIMIT * scatter + 0.03125,
        scatter_s=scatter,
    )

    assert exactly_at_the_limit.cost_s == LOSS_LIMIT * scatter
    assert exactly_at_the_limit.worth_reverting is False
    assert past_the_limit.worth_reverting is True


def test_a_gain_is_never_a_revert() -> None:
    checked = RoundVerdict(
        verdict="confirmed",
        lap_time_before_s=72.000,
        lap_time_after_s=71.600,
        scatter_s=0.067,
    )

    assert checked.cost_s is None
    assert checked.worth_reverting is False


def test_the_car_standing_still_is_not_a_loss() -> None:
    checked = RoundVerdict(
        verdict="unclear",
        lap_time_before_s=72.0,
        lap_time_after_s=72.0,
        scatter_s=0.067,
    )

    assert checked.cost_s is None
    assert checked.worth_reverting is False


def test_without_a_yardstick_nothing_is_reverted() -> None:
    """With fewer than three rounds there is no measure of how much the lap
    time moves, so nothing can be called too slow."""
    checked = RoundVerdict(
        verdict="confirmed",
        lap_time_before_s=72.0,
        lap_time_after_s=73.5,
        scatter_s=None,
    )

    assert checked.cost_s == pytest.approx(1.5)
    assert checked.worth_reverting is False


def test_without_one_of_the_times_nothing_is_reverted() -> None:
    """A round that was not timed says nothing about what the change was worth."""
    untimed_after = RoundVerdict(verdict="unclear", lap_time_after_s=72.4, scatter_s=0.067)
    untimed_before = RoundVerdict(
        verdict="unclear", lap_time_before_s=72.0, scatter_s=0.067
    )

    assert untimed_after.worth_reverting is False
    assert untimed_before.worth_reverting is False


def test_a_verdict_that_was_falsified_still_reports_its_cost() -> None:
    """The two questions are separate: whether the mechanism held, and whether
    the car got faster. A falsified change that gained time is not reverted."""
    checked = RoundVerdict(
        verdict="falsified",
        lap_time_before_s=72.000,
        lap_time_after_s=71.900,
        scatter_s=0.067,
    )

    assert checked.verdict == "falsified"
    assert checked.worth_reverting is False
