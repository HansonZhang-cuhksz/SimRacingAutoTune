"""Starting the game.

The patch only hands a car to a program that asked for it before the
session's cars were set up, so the request has to be open before the game
starts. This module starts the game and says what it did.

The game is started the way the game itself is started: its own program,
run from its own folder. The session it opens is the one the last session
left, which is the session in the game's own file. Nothing in the game is
written by this module.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

#: The game's own program. The other executable in the folder is the
#: launcher, which shows menus for a person to click.
GAME_EXECUTABLE = "acs.exe"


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


def start_game(install_root: Path) -> subprocess.Popen[bytes]:
    """Start the game.

    The game is started from its own folder, because that is where it
    looks for its own files.
    """
    executable = game_executable(install_root)
    try:
        return subprocess.Popen(
            [str(executable)],
            cwd=str(install_root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise GameError(f"the game did not start: {error}") from None
