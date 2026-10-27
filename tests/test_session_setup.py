"""Which setup a session was actually run with.

A telemetry log does not say what the car was running, and the setup saved
under a name may be a different one. The game writes the setup it used to
`setups/<car>/generic/last.ini`, and that file is the only record -- so the
tool reads it, and only claims it when the timing says it belongs to that
session.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

from acautotune.ac.setups import differences, last_setup_path, session_setup

CAR = "bmw_z4_gt3"


def _write_last_ini(root: Path, when: datetime) -> Path:
    """Write the game's own record of the setup the car was running."""
    folder = root / CAR / "generic"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "last.ini"
    path.write_text(
        "[ARB_FRONT]\nVALUE=4\n\n[SPRING_RATE_LF]\nVALUE=160\n\n"
        "[SPRING_RATE_RF]\nVALUE=160\n\n[CAR]\nMODEL=bmw_z4_gt3\n",
        encoding="utf-8",
    )
    stamp = when.timestamp()
    os.utime(path, (stamp, stamp))
    return path


def _write_log(folder: Path, name: str, when: datetime) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("time_s,speed_kmh\n0.000,0.0\n", encoding="utf-8")
    stamp = when.timestamp()
    os.utime(path, (stamp, stamp))
    return path


def test_the_setup_a_session_ran_is_read_from_the_game(tmp_path: Path) -> None:
    """The setup the game recorded during the session is the session's setup."""
    start = datetime(2026, 10, 26, 15, 1, 44)
    _write_last_ini(tmp_path / "setups", start + timedelta(minutes=16))
    log = _write_log(tmp_path / "logs", "ac-20261026-150144.csv", start + timedelta(minutes=16))

    setup = session_setup(tmp_path / "setups", CAR, log)

    assert setup is not None
    assert setup.get("ARB_FRONT") == 4
    assert setup.get("SPRING_RATE_LF") == 160
    assert setup.get("SPRING_RATE_RF") == 160


def test_a_setup_written_after_the_session_is_not_claimed(tmp_path: Path) -> None:
    """A setup changed in the garage afterwards belongs to no earlier session.

    Attributing it to the session would mean prescribing against a baseline
    the car was never running.
    """
    start = datetime(2026, 10, 26, 15, 1, 44)
    _write_last_ini(tmp_path / "setups", start + timedelta(hours=3))
    log = _write_log(tmp_path / "logs", "ac-20261026-150144.csv", start + timedelta(minutes=16))

    assert session_setup(tmp_path / "setups", CAR, log) is None


def test_a_setup_written_before_the_session_is_not_claimed(tmp_path: Path) -> None:
    """A setup from a previous day is not this session's setup."""
    start = datetime(2026, 10, 26, 15, 1, 44)
    _write_last_ini(tmp_path / "setups", start - timedelta(days=1))
    log = _write_log(tmp_path / "logs", "ac-20261026-150144.csv", start + timedelta(minutes=16))

    assert session_setup(tmp_path / "setups", CAR, log) is None


def test_no_record_means_no_setup(tmp_path: Path) -> None:
    log = _write_log(tmp_path / "logs", "ac-20261026-150144.csv", datetime(2026, 10, 26, 15, 1, 44))

    assert session_setup(tmp_path / "setups", CAR, log) is None
    assert last_setup_path(tmp_path / "setups", CAR) is None


def test_a_log_the_bridge_did_not_name_is_not_claimed(tmp_path: Path) -> None:
    """Without a start time in the name, the window cannot be checked."""
    start = datetime(2026, 10, 26, 15, 1, 44)
    _write_last_ini(tmp_path / "setups", start + timedelta(minutes=16))
    log = _write_log(tmp_path / "logs", "session.csv", start + timedelta(minutes=16))

    assert session_setup(tmp_path / "setups", CAR, log) is None


def test_it_says_what_else_changed_between_two_setups() -> None:
    """A session that changed more than the one adjustment is not clean."""
    expected = {"ARB_FRONT": 4.0, "SPRING_RATE_LF": 150.0, "WING_2": 5.0}
    actual = {"ARB_FRONT": 1.0, "SPRING_RATE_LF": 170.0, "WING_2": 5.0}

    found = differences(expected, actual)

    assert [key for key, _before, _after in found] == ["ARB_FRONT", "SPRING_RATE_LF"]


def test_the_adjustment_the_change_is_about_is_left_out() -> None:
    """The wing was supposed to move, so it is not a difference."""
    expected = {"ARB_FRONT": 4.0, "SPRING_RATE_LF": 150.0, "WING_2": 5.0}
    actual = {"ARB_FRONT": 4.0, "SPRING_RATE_LF": 150.0, "WING_2": 6.0}

    assert differences(expected, actual, ("WING_2",)) == []


def test_a_setup_that_is_not_there_at_all_is_a_difference() -> None:
    found = differences({"ARB_FRONT": 4.0}, {})

    assert found == [("ARB_FRONT", 4.0, None)]
