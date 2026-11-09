from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

# The operations the tuning loop needs from the game, gathered in one place.
#
# The loop is the part of this program that has to be right, and it is the part
# that cannot be tested on a machine that is not driving: it waits for a
# session, restarts it, drives laps, and asks the app for a change, and every
# one of those needs Assetto Corsa. Four defects were found in it by reading it
# in four passes, and a fifth pass would have found a fifth.
#
# So the reaching is separated from the deciding. `Rig` holds the four calls
# that touch the game; the loop holds everything else. A test supplies a rig
# whose calls hand back a recorded log, and the loop's own logic -- the
# baseline, the per-round verification, the writing, the reporting and every
# refusal -- runs for real.
#
# What that means precisely: the game is stood in for, and nothing else is. The
# telemetry reading, the measurement, the diagnosis, the rule book, the time
# layer, the atlas and the report are the real code, on real recorded laps.

#: How far the car may be from the racing line and still be judged to be on the
#: track the session was asked for, in metres.
TRACK_TOLERANCE_M = 50.0


@dataclass(frozen=True)
class Rig:
    """The four things the loop asks of the game."""

    #: Wait for a session, and give back the car's state or raise.
    wait: Callable[..., object]
    #: Restart the session, so the laps counted are the ones this round drove.
    restart: Callable[[], None]
    #: Drive a number of laps, and give back what was driven.
    drive: Callable[..., object]
    #: Ask the app in the game to make one change, or None when it did not answer.
    ask: Callable[..., object]
    #: Let the game go.
    close: Callable[[], None]


def the_game(index: int = 0) -> Rig:
    """The rig that talks to Assetto Corsa.

    The game-facing modules are imported here rather than at the top of the
    file, so that a test supplying its own rig does not load them.
    """
    from .csp import SessionControl
    from .screen import bring_the_game_to_the_front, press_drive
    from .session import ask_for_the_setup_change, drive_the_laps, wait_for_the_session

    control = SessionControl()
    # A request left in place by an interrupted run would still be acting on
    # the session when this one starts, so the controls are taken back before
    # anything is asked for.
    control.release()
    return Rig(
        wait=lambda timeout_s, hint: wait_for_the_session(
            index, timeout_s=timeout_s, hint=hint
        ),
        restart=control.restart,
        drive=lambda laps, folder, previous, restart_expected=True, on_lap=None, should_stop=None: drive_the_laps(
            laps,
            folder,
            previous_log=previous,
            restart_expected=restart_expected,
            # The game pauses itself when another window takes the focus, so
            # the window is put back in front if the laps stop coming.
            on_stall=bring_the_game_to_the_front,
            # A car that has stopped is put back on the track by the game's own
            # way of starting the session again, which is the only thing that
            # can do it from outside the game.
            restart=control.restart,
            on_menu=press_drive,
            on_lap=on_lap,
            should_stop=should_stop,
        ),
        ask=ask_for_the_setup_change,
        close=control.close,
    )
