"""The launch path takes the session over before it starts the game.

`session_config` is tested on its own; this holds the wiring to it. The order
matters: the game reads its session file when it opens, so a file written
after the launch would describe the session that had already been chosen — the
fault that made the first live attempts join a server.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import pytest

from acautotune import cli
from acautotune.reference.session_config import session_path

REAL = "[RACE]\nTRACK=miami_f1\nMODEL=cadillac_ct5v_blackwing_c\n\n[REMOTE]\nACTIVE=1\n"


class _Paths:
    def __init__(self, documents: Path) -> None:
        self.install_root = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
        self.documents_root = documents
        self.setups_root = documents / "setups"
        self.content_manager = None


def _args(**overrides) -> Namespace:
    base = dict(
        launch=True,
        car="bmw_z4_gt3",
        track="magione",
        layout="",
        car_index=0,
    )
    base.update(overrides)
    return Namespace(**base)


def _game_is_not_running_and_starting_it_records_the_file(
    monkeypatch, documents: Path
) -> list[str]:
    """What the session file said at the moment the game was started."""
    seen: list[str] = []
    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda index: None)
    monkeypatch.setattr("acautotune.reference.screen.the_game_window", lambda: None)
    monkeypatch.setattr(cli, "_TAKEN_OVER", None)

    def fake_start(install_root, timeout_s=0.0) -> None:
        seen.append(session_path(documents).read_text(encoding="utf-8"))

    monkeypatch.setattr("acautotune.reference.game.start_game", fake_start)
    return seen


@pytest.fixture
def documents(tmp_path) -> Path:
    root = tmp_path / "documents"
    path = session_path(root)
    path.parent.mkdir(parents=True)
    path.write_bytes(REAL.encode("utf-8"))
    yield root
    cli._give_the_session_back()


def test_the_session_file_is_written_before_the_game_starts(documents, monkeypatch):
    seen = _game_is_not_running_and_starting_it_records_the_file(monkeypatch, documents)

    assert cli._start_the_game_if_asked(_Paths(documents), _args()) is True

    assert len(seen) == 1
    assert "TRACK=magione" in seen[0]
    assert "MODEL=bmw_z4_gt3" in seen[0]
    assert "ACTIVE=0" in seen[0]


def test_the_owners_file_comes_back_when_the_run_ends(documents, monkeypatch):
    _game_is_not_running_and_starting_it_records_the_file(monkeypatch, documents)

    assert cli._start_the_game_if_asked(_Paths(documents), _args()) is True
    assert "TRACK=magione" in session_path(documents).read_text(encoding="utf-8")

    cli._give_the_session_back()

    assert session_path(documents).read_bytes().decode("utf-8") == REAL


def test_a_command_that_does_not_name_a_car_gets_no_session(documents, monkeypatch):
    seen = _game_is_not_running_and_starting_it_records_the_file(monkeypatch, documents)

    assert cli._start_the_game_if_asked(_Paths(documents), _args(car=None)) is True

    assert len(seen) == 1
    assert "TRACK=miami_f1" in seen[0]
