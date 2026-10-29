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
    monkeypatch.setattr("acautotune.reference.csp.published", lambda: False)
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
    monkeypatch.setattr("acautotune.reference.csp.published", lambda: False)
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

    monkeypatch.setattr("acautotune.reference.csp.published", lambda: False)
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
