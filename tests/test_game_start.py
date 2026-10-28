"""The game being started, and the game already running.

Two things were wrong here, and both would have shown up in the first live
stint rather than in a test.

Starting the game waited for a session to be published. A session is published
while it is running, and a session only starts when Drive is pressed, so the
program would have waited for the thing it was meant to cause.

Deciding that the game was already running looked only at a published session.
A game sitting at its menu is a game that is running, and the game keeps one
instance at a time, so starting a second one would have closed it at once.

The game is stood in for by its window and by the published file, which is
what the two decisions are made from. What is real is the waiting, the reason
it gives, and the game's own program being the one that is started.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.reference import game


@pytest.fixture
def install(tmp_path: Path) -> Path:
    """A folder with the game's own program in it."""
    (tmp_path / "acs.exe").write_bytes(b"not really a game")
    return tmp_path


def test_the_game_is_waited_for_by_its_window(install: Path, monkeypatch) -> None:
    """The game is up when its window is up."""
    started: list[Path] = []
    looks: list[int] = []

    monkeypatch.setattr(game, "_wait_for_the_game_to_close", lambda _t: None)
    monkeypatch.setattr(game.subprocess, "Popen", lambda *a, **k: started.append(install))

    def fake_window():
        looks.append(1)
        return None if len(looks) < 3 else (0, 0, 800, 600)

    monkeypatch.setattr("acautotune.reference.screen.the_game_window", fake_window)

    game.start_game(install, timeout_s=10.0)

    assert started == [install], "the game's own program was started"
    assert len(looks) >= 3, "the window was waited for"


def test_a_game_that_does_not_come_up_says_so(install: Path, monkeypatch) -> None:
    """A game with no window is a game the program cannot press Drive on."""
    monkeypatch.setattr(game, "_wait_for_the_game_to_close", lambda _t: None)
    monkeypatch.setattr(game.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr("acautotune.reference.screen.the_game_window", lambda: None)

    with pytest.raises(game.GameError) as error:
        game.start_game(install, timeout_s=0.2)

    assert "window did not appear" in str(error.value)


def test_a_game_at_its_menu_is_a_game_that_is_running(
    install: Path, monkeypatch
) -> None:
    """The game keeps one instance at a time.

    A game sitting at its menu is a game that is running -- it is not
    publishing a session, because a session has not started -- and starting a
    second one would close it at once.
    """
    monkeypatch.setattr("acautotune.reference.csp.published", lambda: False)
    monkeypatch.setattr("acautotune.reference.screen.the_game_window", lambda: (0, 0, 800, 600))

    with pytest.raises(game.GameError) as error:
        game._wait_for_the_game_to_close(0.2)

    assert "already running" in str(error.value)


def test_a_game_that_is_not_running_is_no_obstacle(install: Path, monkeypatch) -> None:
    """With nothing running, the program starts the game."""
    monkeypatch.setattr("acautotune.reference.csp.published", lambda: False)
    monkeypatch.setattr("acautotune.reference.screen.the_game_window", lambda: None)

    game._wait_for_the_game_to_close(0.2)
