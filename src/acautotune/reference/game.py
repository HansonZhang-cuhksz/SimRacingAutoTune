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

from .csp import published

#: The game's own program. The other executable in the folder is the
#: launcher, which shows menus for a person to click.
GAME_EXECUTABLE = "acs.exe"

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

    The patch publishes a file for every car of a running session, so the
    file is there exactly while the game is up.
    """
    deadline = time.monotonic() + timeout_s
    while published() and time.monotonic() < deadline:
        time.sleep(0.5)
    if published():
        raise GameError(
            "the game is already running; close it before the program starts it"
        )


def start_game(install_root: Path, timeout_s: float = START_TIMEOUT_S) -> None:
    """Start the game and wait for it to come up.

    The game is started from its own folder, because that is where it looks
    for its own files.
    """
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
    while not published():
        if time.monotonic() > deadline:
            raise GameError(
                f"the game did not come up within {timeout_s:.0f} seconds; it writes a "
                "file for every car of a running session, and no such file appeared"
            )
        time.sleep(0.5)
