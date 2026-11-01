"""Starting a session with a chosen car and track.

The game opens whatever session `cfg/race.ini` describes, which is what
Content Manager writes before launching it. These tests hold the module to
that: the session's identity is replaced, the game's own keys are kept, the
multiplayer flag is cleared, and the owner's file is given back exactly.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.reference.session_config import (
    SessionFileError,
    SessionOverride,
    SessionRequest,
    render,
    session_path,
)

#: The shape the game itself wrote on the machine this was built on, with the
#: multiplayer flag set: pressing Drive there joins a server.
REAL = """[RACE]
TRACK=miami_f1
CONFIG_TRACK=layout_f1_2026
MODEL=cadillac_ct5v_blackwing_c
MODEL_CONFIG=
CARS=1
AI_LEVEL=100
FIXED_SETUP=0
PENALTIES=1
SKIN=4
RACE_LAPS=20

[SESSION_0]
NAME=Nothing
TYPE=1
DURATION_MINUTES=0

[REMOTE]
ACTIVE=1
SERVER_IP=101.34.216.148
SERVER_PORT=9601
SERVER_NAME=Cadillac-JS

[CAR_0]
SETUP=
SKIN=4
MODEL=-
"""


def _request(**overrides) -> SessionRequest:
    base = dict(car_id="bmw_z4_gt3", track_id="magione", layout="")
    base.update(overrides)
    return SessionRequest(**base)


def _parsed(text: str) -> dict[str, dict[str, str]]:
    import configparser

    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    parser.read_string(text)
    return {section: dict(parser[section]) for section in parser.sections()}


def test_the_session_names_the_car_and_track_it_was_asked_for():
    found = _parsed(render(REAL, _request()))

    assert found["RACE"]["TRACK"] == "magione"
    assert found["RACE"]["MODEL"] == "bmw_z4_gt3"
    assert found["RACE"]["CONFIG_TRACK"] == ""


def test_a_local_session_clears_the_multiplayer_flag():
    """The reason this module exists: the file on this machine pointed Drive
    at a server, so the session it opened was never the car's own."""
    found = _parsed(render(REAL, _request()))

    assert found["REMOTE"]["ACTIVE"] == "0"
    # The address is left where the game put it; only the flag decides.
    assert found["REMOTE"]["SERVER_IP"] == "101.34.216.148"


def test_the_games_own_keys_are_kept():
    found = _parsed(render(REAL, _request()))

    assert found["RACE"]["AI_LEVEL"] == "100"
    assert found["CAR_0"]["SETUP"] == ""


def test_the_session_allows_more_laps_than_the_previous_one_did():
    """The file the game left behind allowed twenty laps, and a search drives
    forty or more across its stints. A session that ends early would end the
    search with it, and silently."""
    found = _parsed(render(REAL, _request()))

    assert int(found["RACE"]["RACE_LAPS"]) >= 40


def test_the_session_is_one_practice_stint_with_nothing_to_invalidate_a_lap():
    found = _parsed(render(REAL, _request()))

    assert found["SESSION_0"]["TYPE"] == "1"
    assert found["SESSION_0"]["NAME"] == "Practice"
    assert int(found["SESSION_0"]["DURATION_MINUTES"]) >= 1
    assert found["LAP_INVALIDATOR"]["ALLOWED_TYRES_OUT"] == "-1"


def test_the_file_is_written_the_way_the_game_writes_it():
    """The game's reader does not trim, so `TRACK = magione` names a track
    with a leading space and the session is refused with `invalid race
    configuration` from `require_track`."""
    text = render(REAL, _request())

    assert "TRACK=magione\r\n" in text
    assert "MODEL=bmw_z4_gt3\r\n" in text
    assert " = " not in text


def test_a_file_without_a_race_section_is_refused_not_overwritten():
    with pytest.raises(SessionFileError, match=r"no \[RACE\] section"):
        render("[OTHER]\nA=1\n", _request())


def test_a_file_that_is_not_ini_is_refused():
    with pytest.raises(SessionFileError, match="cannot be read"):
        render("this is not a session file\n", _request())


def test_the_owner_file_comes_back_exactly(tmp_path: Path):
    root = tmp_path / "documents"
    path = session_path(root)
    path.parent.mkdir(parents=True)
    path.write_bytes(REAL.encode("utf-8"))

    with SessionOverride(root, _request(), backup_dir=tmp_path / "backup"):
        assert "bmw_z4_gt3" in path.read_text(encoding="utf-8")

    assert path.read_bytes().decode("utf-8") == REAL


def test_a_copy_of_the_owners_file_survives_a_run_that_is_killed(tmp_path: Path):
    """`atexit` does not run when the process is killed outright, so the
    original is also kept on disk before anything is written."""
    root = tmp_path / "documents"
    path = session_path(root)
    path.parent.mkdir(parents=True)
    path.write_bytes(REAL.encode("utf-8"))
    backup = tmp_path / "backup"

    with SessionOverride(root, _request(), backup_dir=backup):
        assert (backup / "race.ini.original").read_bytes().decode("utf-8") == REAL
        # A killed run leaves the taken-over file behind; the copy is what
        # makes that recoverable.
    assert (backup / "race.ini.original").read_bytes().decode("utf-8") == REAL


def test_the_owner_file_comes_back_when_the_run_raises(tmp_path: Path):
    root = tmp_path / "documents"
    path = session_path(root)
    path.parent.mkdir(parents=True)
    path.write_bytes(REAL.encode("utf-8"))

    with pytest.raises(RuntimeError, match="the run failed"), SessionOverride(root, _request(), backup_dir=tmp_path / "backup"):
        raise RuntimeError("the run failed")

    assert path.read_bytes().decode("utf-8") == REAL


def test_a_missing_session_file_is_refused_with_a_reason(tmp_path: Path):
    with (
        pytest.raises(SessionFileError, match="no session file"),
        SessionOverride(tmp_path, _request(), backup_dir=tmp_path / "backup"),
    ):
        raise AssertionError("it must not get this far")


def test_the_backup_is_the_authority_when_the_game_writes_over_the_restore(
    tmp_path: Path,
):
    """The game rewrites the session file when a session ends, after the
    process that asked for it has gone. Measured here: a finished run's
    restore was followed by the game writing our session back over it, so the
    next take-over must repair from the copy rather than trust the file."""
    root = tmp_path / "documents"
    path = session_path(root)
    path.parent.mkdir(parents=True)
    path.write_bytes(REAL.encode("utf-8"))
    backup = tmp_path / "backup"

    with SessionOverride(root, _request(), backup_dir=backup):
        pass
    # The game rewrites the file with our session after the run has restored it.
    path.write_bytes(render(REAL, _request()).encode("utf-8"))

    with SessionOverride(root, _request(track_id="imola"), backup_dir=backup):
        # The take-over repaired the file from the copy before reading it, so
        # what it now holds is the requested session and not a blend of ours.
        written = path.read_text(encoding="utf-8")
        assert "TRACK=imola" in written

    assert path.read_bytes().decode("utf-8") == REAL
    assert (backup / "race.ini.original").read_bytes().decode("utf-8") == REAL


def test_a_session_needs_a_car_and_a_track():
    with pytest.raises(SessionFileError, match="needs a car"):
        SessionRequest(car_id="", track_id="magione")
    with pytest.raises(SessionFileError, match="needs a track"):
        SessionRequest(car_id="bmw_z4_gt3", track_id="")
