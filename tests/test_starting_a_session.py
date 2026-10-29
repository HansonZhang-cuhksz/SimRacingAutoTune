"""Starting the session, and stopping with a reason when it cannot be started.

The game waits at its menu for a press of Drive, and the program presses Enter
there. When it cannot -- the game is not up, or its window will not come to the
front -- the run stops and says why. A run that waits five minutes for a session
nobody asked the game for is a run that looks stuck, and that is how it was
reported.
"""

from __future__ import annotations

import pytest

from acautotune import cli
from acautotune.reference import screen
from acautotune.reference.session import DriveError


def _no_session_first(waits: list[float]):
    """A wait that has no session the first time and one the second."""

    def wait(timeout_s, _hint):
        waits.append(timeout_s)
        if len(waits) == 1:
            raise DriveError("no session yet")
        return "the car's state"

    return wait


def test_the_wait_starts_the_session_when_it_does_not_come(monkeypatch, capsys) -> None:
    """The program starts the session rather than waiting for a person to."""
    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    monkeypatch.setattr(screen, "the_game_window", lambda: (0, 0, 800, 600))
    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda _index: None)
    pressed: list[str] = []
    monkeypatch.setattr(
        screen, "press_drive", lambda **_kwargs: pressed.append("pressed")
    )
    waits: list[float] = []

    state = cli._wait_for_the_session(_no_session_first(waits), None, 120.0)

    assert state == "the car's state"
    assert pressed == ["pressed"]
    assert waits == [cli.PRESS_DRIVE_AFTER_S, min(cli.PRESS_DRIVE_WAIT_S, 120.0)]
    assert "pressed Enter" in capsys.readouterr().out


def test_the_key_is_sent_again_while_the_game_is_still_loading(
    monkeypatch, capsys
) -> None:
    """The game takes tens of seconds to open its menu after it is started.

    A single press sent while the game is loading is a press the menu never
    sees, and the run would then wait out its whole timeout for a session
    nobody asked for. So the key is sent again, a bounded number of times.
    """
    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    monkeypatch.setattr(screen, "the_game_window", lambda: (0, 0, 800, 600))
    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda _index: None)
    pressed: list[str] = []
    monkeypatch.setattr(
        screen, "press_drive", lambda **_kwargs: pressed.append("pressed")
    )
    waits: list[float] = []

    def wait(timeout_s, _hint):
        waits.append(timeout_s)
        if len(waits) <= 3:
            raise DriveError("no session yet")
        return "the car's state"

    state = cli._wait_for_the_session(wait, None, 120.0)

    assert state == "the car's state"
    assert len(pressed) == 3, "three presses, one per look at the menu"
    assert "press 2 of 3" in capsys.readouterr().out


def test_a_game_that_never_answers_the_key_is_reported(monkeypatch) -> None:
    """A game that will not start is a fault to be reported, not waited on."""
    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    monkeypatch.setattr(screen, "the_game_window", lambda: (0, 0, 800, 600))
    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda _index: None)
    monkeypatch.setattr(screen, "press_drive", lambda **_kwargs: None)
    waits: list[float] = []

    def never(_timeout_s, _hint):
        waits.append(_timeout_s)
        raise DriveError("no session yet")

    with pytest.raises(DriveError) as error:
        cli._wait_for_the_session(never, None, 120.0)

    assert "did not start after 3 runs of the menu sequence" in str(error.value)
    assert len(waits) == 1 + cli.PRESS_DRIVE_ATTEMPTS, (
        "the six second wait and one wait per press, and then it stops"
    )


def test_the_wait_does_not_press_when_the_session_is_already_running(
    monkeypatch, capsys
) -> None:
    """A session that is running is left alone."""
    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    pressed: list[str] = []
    monkeypatch.setattr(
        screen, "press_drive", lambda **_kwargs: pressed.append("pressed")
    )

    state = cli._wait_for_the_session(lambda _t, _h: "the car's state", None, 120.0)

    assert state == "the car's state"
    assert not pressed
    assert "pressed Enter" not in capsys.readouterr().out


def test_no_key_is_sent_while_a_session_is_loading(monkeypatch, capsys) -> None:
    """A session that is coming does not need a press, and an Enter sent now
    would land on whatever the game has on screen."""
    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    monkeypatch.setattr(screen, "the_game_window", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(
        "acautotune.reference.csp.public_state", lambda _index: object()
    )
    pressed: list[str] = []
    monkeypatch.setattr(
        screen, "press_drive", lambda **_kwargs: pressed.append("pressed")
    )
    waits: list[float] = []

    state = cli._wait_for_the_session(_no_session_first(waits), None, 120.0)

    assert state == "the car's state"
    assert not pressed, "the patch is publishing a car, so a session is running"
    assert waits == [cli.PRESS_DRIVE_AFTER_S, 120.0]


def test_a_game_that_is_not_running_stops_the_run_and_names_the_flag(
    monkeypatch,
) -> None:
    """Nothing can be started from here, so waiting would only look stuck."""
    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    monkeypatch.setattr(screen, "the_game_window", lambda: None)
    waited: list[float] = []

    def wait(timeout_s, _hint):
        waited.append(timeout_s)
        raise DriveError("no session yet")

    with pytest.raises(DriveError) as error:
        cli._wait_for_the_session(wait, None, 120.0)

    assert "the game is not running" in str(error.value)
    assert "--launch" in str(error.value)
    assert waited == [cli.PRESS_DRIVE_AFTER_S], (
        "it does not go on waiting for a session nobody asked the game for"
    )


def test_a_key_that_could_not_be_sent_stops_the_run(monkeypatch) -> None:
    """A press that did not happen is not a session that is coming."""
    monkeypatch.setattr(cli, "_session_hint", lambda _paths: "press Drive")
    monkeypatch.setattr(screen, "the_game_window", lambda: (0, 0, 800, 600))
    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda _index: None)

    def press(**_kwargs):
        raise screen.ScreenError("the game's window could not be brought to the front")

    monkeypatch.setattr(screen, "press_drive", press)
    waits: list[float] = []

    with pytest.raises(DriveError) as error:
        cli._wait_for_the_session(_no_session_first(waits), None, 120.0)

    assert "could not be started" in str(error.value)
    assert "brought to the front" in str(error.value)
    assert waits == [cli.PRESS_DRIVE_AFTER_S], "and it stops rather than waiting"
