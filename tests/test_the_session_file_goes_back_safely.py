"""The session file going back to its owner, and the game reading it.

The failure this file is about happened on this machine: a run started the
game, gave the session file back before the game had read it, and the game
then opened the owner's multiplayer session and failed its handshake. The
owner's file says `[REMOTE] ACTIVE=1` because that is the session they last
played, and the game joins it the moment Drive is pressed.

So two things are checked here: the program holds the file for as long as the
game may read it, and a game the program started is closed before the file
goes back. The game itself is stood in for -- the window lookup is what is
replaced -- while the rules are the real ones.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

from acautotune import cli


def _args(**overrides) -> Namespace:
    values = {
        "car": "bmw_z4_gt3",
        "track": "magione",
        "at": "magione",
        "install": None,
        "documents": None,
        "content_manager": None,
        "car_index": 0,
    }
    values.update(overrides)
    return Namespace(**values)


def test_a_game_this_process_started_is_closed_before_the_file_goes_back(
    monkeypatch, capsys
) -> None:
    """The order matters: close first, then give the file back.

    The other order would let the game read the owner's file on the way out.
    """
    order: list[str] = []

    monkeypatch.setattr(cli, "_STARTED_THE_GAME", True)
    monkeypatch.setattr(
        "acautotune.reference.screen.close_the_game_window", lambda *a, **k: True
    )
    monkeypatch.setattr(cli, "_give_the_session_back", lambda: order.append("restore"))

    cli._close_the_game_this_process_started()

    assert cli._STARTED_THE_GAME is False
    assert order == []  # the close does not restore the file itself
    assert "closed" in capsys.readouterr().out


def test_a_game_the_owner_started_is_not_closed(monkeypatch) -> None:
    """Only a game this process started is closed; the owner's is theirs."""
    closed: list[bool] = []
    monkeypatch.setattr(cli, "_STARTED_THE_GAME", False)
    monkeypatch.setattr(
        "acautotune.reference.screen.close_the_game_window",
        lambda *a, **k: closed.append(True) or True,
    )

    cli._close_the_game_this_process_started()

    assert closed == []


def test_a_game_that_will_not_close_is_said_so(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "_STARTED_THE_GAME", True)
    monkeypatch.setattr(
        "acautotune.reference.screen.close_the_game_window", lambda *a, **k: False
    )

    cli._close_the_game_this_process_started()

    assert "did not close" in capsys.readouterr().out


def test_a_session_that_is_running_means_the_game_has_read_the_file(monkeypatch) -> None:
    """The patch publishes the cars of a running session, so a session that is
    up says so."""
    monkeypatch.setattr(
        "acautotune.reference.csp.public_state", lambda index: object()
    )
    assert cli._a_session_opened(Path("."), _args()) is True


def test_no_session_means_the_game_may_still_read_the_file(monkeypatch) -> None:
    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda index: None)
    assert cli._a_session_opened(Path("."), _args()) is False


def test_the_toolkit_says_whether_a_session_opened() -> None:
    """The agent's own knowledge, which the command reads to close the game."""
    from acautotune.agent.tools import Toolkit

    toolkit = Toolkit.__new__(Toolkit)
    toolkit._launched = False
    assert toolkit.session_opened is False
    toolkit._launched = True
    assert toolkit.session_opened is True


def test_the_tunnel_waits_for_the_session_through_the_caller() -> None:
    """The session is waited for by the entry point, which knows the menu.

    The tunnel asks for it rather than waiting itself: starting a session is
    the game's own dance, and the tunnel is not allowed to learn it.
    """
    from acautotune.agent.tools import Toolkit

    asked: list[str] = []

    class Rig:
        def wait(self, timeout_s, hint):
            asked.append("rig")
            return object()

    toolkit = Toolkit.__new__(Toolkit)
    toolkit.wait_for_session = lambda: asked.append("caller")
    toolkit.rig = Rig()
    toolkit.wait_s = 30.0
    toolkit._launched = False
    toolkit._request = 0
    toolkit._pending = None
    toolkit._last_change = {}
    toolkit._previous_log = None
    toolkit.car_id = "bmw_z4_gt3"
    toolkit.track_id = "magione"

    toolkit.take_the_session()

    assert asked == ["caller"]
    assert toolkit.session_opened is True
