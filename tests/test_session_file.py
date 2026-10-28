"""Tests for the session the game is set up to run."""

from __future__ import annotations

from pathlib import Path

from acautotune.ac.session_file import read_session_file

RACE_INI = """[RACE]
TRACK=magione
MODEL=bmw_z4_gt3
CARS=1

[SESSION_0]
NAME=Hotlap
TYPE=4
"""


def test_the_session_the_game_will_run_is_read(tmp_path: Path) -> None:
    path = tmp_path / "race.ini"
    path.write_text(RACE_INI, encoding="utf-8")

    session = read_session_file(path)

    assert session.track_id == "magione"
    assert session.car_id == "bmw_z4_gt3"
    assert session.kind == "Hotlap"
    assert session.describe() == "Hotlap at magione with the bmw_z4_gt3"


def test_a_file_that_is_not_there_gives_an_empty_session(tmp_path: Path) -> None:
    session = read_session_file(tmp_path / "nothing.ini")

    assert session.track_id == ""
    assert session.describe() == "the session the game is set up to run"


def test_a_file_that_says_nothing_gives_an_empty_session(tmp_path: Path) -> None:
    path = tmp_path / "race.ini"
    path.write_text("[RACE]\n", encoding="utf-8")

    session = read_session_file(path)

    assert session.car_id == ""
    assert session.describe() == "the session the game is set up to run"


def test_a_session_type_the_game_does_not_name_still_says_something(tmp_path: Path) -> None:
    path = tmp_path / "race.ini"
    path.write_text("[SESSION_0]\nNAME=Something\nTYPE=99\n", encoding="utf-8")

    session = read_session_file(path)

    assert session.kind == "session 99"
