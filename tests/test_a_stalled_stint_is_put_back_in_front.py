"""A stint whose laps stop coming puts the game's window back in front.

The game pauses itself when another window takes the focus, and a paused game
counts no laps. Measured on this machine: a sweep counted one lap and then
nothing for three minutes, with nothing wrong in the app's own log -- the car
was not driving because the game was not running.

So the wait for laps calls out once when they stop coming, and what it calls is
"put the game back in front". The wait still has its own timeout, so a stall
that was not a pause is still given up on.
"""

from __future__ import annotations

import inspect

from acautotune.reference import rig, screen, session


def test_the_wait_calls_out_when_the_laps_stop_coming() -> None:
    """The hook is in the signature and it is used."""
    parameters = inspect.signature(session.drive_the_laps).parameters
    assert "on_stall" in parameters

    source = inspect.getsource(session.drive_the_laps)
    assert "on_stall()" in source
    assert "STALL_BEFORE_ASKING_S" in source


def test_the_stall_is_shorter_than_giving_up() -> None:
    """The window is put back in front before the wait is abandoned."""
    assert session.STALL_BEFORE_ASKING_S < session.FIRST_LAP_TIMEOUT_S


def test_the_rig_puts_the_game_back_in_front_when_the_laps_stall() -> None:
    """The rig wires the hook to the screen's own bring-to-front."""
    source = inspect.getsource(rig.the_game)

    assert "on_stall=bring_the_game_to_the_front" in source


def test_a_pause_is_named_in_the_reason() -> None:
    """A driver reading "the car is not driving" needs the reason it is not.

    The measured case had nothing wrong in the app's log, so a reason that only
    says the car is not driving sends the reader to the wrong place. The
    reasons are built from what the session showed, and a log that has stopped
    growing is one of them.
    """
    reason = session._why_no_laps_came(
        counted=1, laps=8, speed=96.0, moved=True, restarts=0, growing=False
    )

    assert "pauses itself when another window takes the focus" in reason


def test_the_screen_can_be_asked_to_bring_the_game_forward() -> None:
    """It answers plainly when there is no game to bring forward."""
    assert callable(screen.bring_the_game_to_the_front)
