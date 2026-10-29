"""Starting the game when the command is asked to.

The program starts the game and presses Drive itself, so a run needs nobody at
the keyboard. What is stood in for: the game process and its window. What is
real: the decision, the reason it gives, and the fact that a game which is
already up is left alone rather than started a second time.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest

from acautotune import cli


def _paths() -> SimpleNamespace:
    """A stand-in for the paths: the game's own folder is all this needs."""
    return SimpleNamespace(install_root=Path("."))


def _args(launch: bool) -> Namespace:
    return Namespace(launch=launch)


def test_nothing_is_started_when_it_was_not_asked_for(monkeypatch) -> None:
    """Without `--launch` the program leaves the game alone."""
    started: list[object] = []
    monkeypatch.setattr(
        "acautotune.reference.game.start_game", lambda *a, **k: started.append(a)
    )

    assert cli._start_the_game_if_asked(_paths(), _args(False)) is True
    assert not started


def test_the_game_is_started_when_it_is_asked_for(monkeypatch) -> None:
    started: list[object] = []
    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda _index: None)
    monkeypatch.setattr(
        "acautotune.reference.screen.the_game_window", lambda: None
    )
    monkeypatch.setattr(
        "acautotune.reference.game.start_game", lambda *a, **k: started.append(a)
    )

    assert cli._start_the_game_if_asked(_paths(), _args(True)) is True
    assert len(started) == 1


def test_a_game_that_is_already_up_is_left_alone(monkeypatch, capsys) -> None:
    """The game keeps one instance at a time, so a second one is not started."""
    started: list[object] = []
    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda _index: None)
    monkeypatch.setattr(
        "acautotune.reference.screen.the_game_window", lambda: (0, 0, 800, 600)
    )
    monkeypatch.setattr(
        "acautotune.reference.game.start_game", lambda *a, **k: started.append(a)
    )

    assert cli._start_the_game_if_asked(_paths(), _args(True)) is True
    assert not started
    assert "already up" in capsys.readouterr().out


def test_a_game_that_will_not_start_is_refused(monkeypatch, capsys) -> None:
    """A game that cannot be started is said plainly, and the run does not go on."""
    from acautotune.reference.game import GameError

    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda _index: None)
    monkeypatch.setattr(
        "acautotune.reference.screen.the_game_window", lambda: None
    )

    def refuse(*_a, **_k):
        raise GameError("the game did not come up")

    monkeypatch.setattr("acautotune.reference.game.start_game", refuse)

    assert cli._start_the_game_if_asked(_paths(), _args(True)) is False
    assert "did not come up" in capsys.readouterr().out


@pytest.mark.parametrize("command", ["tune", "sweep"])
def test_both_commands_can_start_the_game(command: str) -> None:
    """The search and the sweep are both instruments of the same experiment."""
    from acautotune.cli import build_parser

    parser = build_parser()
    arguments = parser.parse_args(
        [command, "--car", "bmw_z4_gt3", "--track", "magione"]
        + (["--parameter", "PRESSURE_LF", "--values", "26,27"] if command == "sweep" else [])
        + ["--launch"]
    )

    assert arguments.launch is True


def test_the_launcher_being_open_does_not_stop_the_game_being_started(
    monkeypatch, capsys
) -> None:
    """The fault that stopped a whole run, from end to end.

    Content Manager was open, so a window whose name carries the game's was
    up. The window was found by that name, the program took the launcher for
    the game, said the game was already up, started nothing, brought the
    launcher forward and tried to press Enter there -- and then waited five
    minutes for a session nobody had asked the game for.
    """
    import ctypes

    from acautotune.reference import screen

    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda _index: None)
    monkeypatch.setattr(screen, "the_program_behind", lambda _hwnd: "content manager.exe")
    monkeypatch.setattr(screen._user32, "IsWindowVisible", lambda _hwnd: True)
    monkeypatch.setattr(screen._user32, "GetWindowTextLengthW", lambda _hwnd: 16)

    def get_rect(_hwnd, out):
        out._obj.left, out._obj.top, out._obj.right, out._obj.bottom = 0, 0, 900, 650
        return 0

    def enumerate_windows(callback, _lparam):
        callback(ctypes.c_void_p(4321), 0)
        return True

    monkeypatch.setattr(screen._user32, "GetWindowRect", get_rect)
    monkeypatch.setattr(screen._user32, "EnumWindows", enumerate_windows)
    started: list[object] = []
    monkeypatch.setattr(
        "acautotune.reference.game.start_game", lambda *a, **k: started.append(a)
    )

    assert cli._start_the_game_if_asked(_paths(), _args(True)) is True
    assert len(started) == 1, "Content Manager is not the game"
    assert "already up" not in capsys.readouterr().out
