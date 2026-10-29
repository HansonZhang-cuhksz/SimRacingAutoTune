"""Starting the game.

The patch looks for the request for the car while the session's cars are
set up, so the request has to be asked for at the same time as the session
starts. The program opens the request first and starts the game after it.

The game keeps one instance at a time: a second one starts and closes
again at once. So the program waits for the game that was running to go
before it starts a new one, and it says so when the game does not come up.

The game is started the way the game itself is started: its own program,
run from its own folder. The session it opens is the one the game's own
session file describes. Nothing in the game is written by this module.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from . import csp
from .screen import GAME_EXECUTABLES

#: The game's own program. The other executable in the folder is the
#: launcher, which shows menus for a person to click. The name lives beside
#: the window lookup, because that lookup tells the game's window from every
#: other window by this same name.
GAME_EXECUTABLE = GAME_EXECUTABLES[0]

#: How long the program waits for the game to come up, in seconds.
START_TIMEOUT_S = 120.0

#: How long the program waits for a game that is already running to close,
#: in seconds.
CLOSE_TIMEOUT_S = 60.0


class GameError(RuntimeError):
    """Raised when the game cannot be started."""


def game_executable(install_root: Path) -> Path:
    """Where the game's own program is."""
    path = install_root / GAME_EXECUTABLE
    if not path.is_file():
        raise GameError(
            f"the game is not installed at {path}; the install root is wrong"
        )
    return path


def _wait_for_the_game_to_close(timeout_s: float) -> None:
    """Wait for the game that is running to close.

    The game keeps one instance at a time: a second one starts and closes
    again at once. So the program waits for the game that was running to go
    before it starts a new one, and it says so when the game does not come up.

    The game is taken to be running when its window is up, and not only when a
    session is running: a game sitting at its menu is a game that is running,
    and starting a second one then would close the second one at once.
    """
    from .screen import the_game_window

    def running() -> bool:
        return csp.published() or the_game_window() is not None

    deadline = time.monotonic() + timeout_s
    while running() and time.monotonic() < deadline:
        time.sleep(0.5)
    if running():
        raise GameError(
            "the game is already running; close it before the program starts it"
        )


def start_game(install_root: Path, timeout_s: float = START_TIMEOUT_S) -> None:
    """Start the game and wait for it to come up.

    The game is started from its own folder, because that is where it looks
    for its own files.

    The game is up when its window is up, and that is what is waited for here.
    The session is a different thing: the game waits at its menu for Drive to
    be pressed, and the program presses it, so waiting here for a session that
    only the press can start would wait for the thing it is meant to cause.
    """
    from .screen import the_game_window

    executable = game_executable(install_root)
    _wait_for_the_game_to_close(CLOSE_TIMEOUT_S)
    try:
        subprocess.Popen(
            [str(executable)],
            cwd=str(install_root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise GameError(f"the game did not start: {error}") from None

    deadline = time.monotonic() + timeout_s
    while the_game_window() is None:
        if time.monotonic() > deadline:
            raise GameError(
                f"the game did not come up within {timeout_s:.0f} seconds: its window "
                "did not appear, so the program has nothing to press Drive on"
            )
        time.sleep(0.5)
