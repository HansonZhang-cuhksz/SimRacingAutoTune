"""The bridge noticing that the game has started a session again.

A session that is restarted is a session of its own, and its laps have to be
in a file of their own: a reader has to be able to tell this session's laps
from the laps of the session before it.

Measured on this machine: a round's laps were written into the file of the
round before, because the bridge kept writing into the file it had opened when
the car first appeared, and the tool could not tell the two rounds apart.

What is stood in for: the game. What is real: the bridge's own decision, taken
from the game's own lap counter.
"""

from __future__ import annotations

from types import ModuleType

import pytest

from test_bridge_patch import _load_bridge


@pytest.fixture(scope="module")
def bridge() -> ModuleType:
    return _load_bridge()


def test_the_lap_counter_is_found_in_the_row(bridge: ModuleType) -> None:
    """The place of the counter in the row is worked out from the plan.

    The plan is the order the channels are read in and the row is the order
    they are written in, and they are the same order, so the place of a
    channel is the sum of the widths of the channels before it.
    """
    plan = [
        ("speed", None, "car", 1, None),
        ("lap_count", None, "car", 1, None),
        ("gear", None, "car", 1, None),
    ]

    assert bridge._row_index(plan, "lap_count") == 1
    assert bridge._row_index(plan, "gear") == 2
    assert bridge._row_index(plan, "nothing") is None


def test_a_counter_that_goes_up_is_not_a_new_session(bridge: ModuleType) -> None:
    """The car completed a lap. That is the same session."""
    bridge._state["lap_index"] = 0
    bridge._state["last_laps"] = 3.0

    assert bridge._the_session_started_again(["4.0"]) is False
    assert bridge._state["last_laps"] == 4.0


def test_a_counter_that_goes_back_is_a_new_session(bridge: ModuleType) -> None:
    """The car was on lap seven and is suddenly on lap zero.

    That is the game starting a session again, and the laps that follow
    belong to that new session.
    """
    bridge._state["lap_index"] = 0
    bridge._state["last_laps"] = 7.0

    assert bridge._the_session_started_again(["0.0"]) is True


def test_the_first_counter_of_a_log_is_not_a_new_session(bridge: ModuleType) -> None:
    """There is nothing to have gone down from."""
    bridge._state["lap_index"] = 0
    bridge._state["last_laps"] = None

    assert bridge._the_session_started_again(["0.0"]) is False


def test_a_row_without_a_counter_is_not_a_new_session(bridge: ModuleType) -> None:
    """A game that does not offer the counter leaves the bridge where it was."""
    bridge._state["lap_index"] = None
    bridge._state["last_laps"] = 7.0

    assert bridge._the_session_started_again(["0.0"]) is False
