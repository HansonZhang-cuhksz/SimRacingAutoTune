"""Tests for the stint: the laps of one session, counted as the game counts them."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from acautotune.reference.session import DriveError, drive_the_laps

HEADER = "time_s,speed_kmh,lap_count,last_lap_ms"


def _row(time_s: float, count: int, last_ms: int) -> str:
    return f"{time_s:.2f},120.5,{count},{last_ms}"


def _log(path: Path, rows: list[str]) -> None:
    path.write_text("\n".join([HEADER] + rows) + "\n", encoding="utf-8")


def _touch(path: Path, when: float) -> None:
    os.utime(path, (when, when))


def test_a_round_counts_the_laps_of_its_own_log(tmp_path: Path) -> None:
    """A round that counted the laps of the round before would measure the car
    as it was before the change."""
    folder = tmp_path / "telemetry"
    folder.mkdir()
    before = folder / "ac-20261027-214411.csv"
    _log(before, [_row(0.0, 0, 0), _row(73.0, 1, 73198)])
    _touch(before, 1000.0)

    this_round = folder / "ac-20261027-220724.csv"
    _log(this_round, [_row(0.0, 0, 0), _row(72.0, 1, 72000), _row(144.0, 2, 72100)])
    _touch(this_round, 2000.0)

    report = drive_the_laps(2, folder, previous_log=before)

    assert report.laps == [72000, 72100]
    assert report.log == this_round


def test_a_round_waits_for_a_log_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The session has to start again before the round has laps to count."""
    from acautotune.reference import session as session_module

    monkeypatch.setattr(session_module, "SESSION_RESTART_TIMEOUT_S", 0.05)
    folder = tmp_path / "telemetry"
    folder.mkdir()
    only = folder / "ac-20261027-214411.csv"
    _log(only, [_row(0.0, 0, 0), _row(73.0, 1, 73198)])

    with pytest.raises(DriveError, match="did not start again"):
        session_module.drive_the_laps(1, folder, previous_log=only, timeout_s=0.01)


def test_a_round_with_no_log_at_all_says_nothing_was_counted(tmp_path: Path) -> None:
    folder = tmp_path / "telemetry"
    folder.mkdir()

    with pytest.raises(DriveError, match="counted 0 of 1 laps"):
        drive_the_laps(1, folder, timeout_s=0.01)


def test_drive_the_laps_drives_menu_when_car_has_not_moved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the car is sitting at the pit menu (not moved), on_menu is called,
    even if suspension settling in the pit box had transient speeds."""
    import time

    folder = tmp_path / "telemetry"
    folder.mkdir()
    log = folder / "ac-stationary.csv"
    log.write_text(f"{HEADER}\n0.00,4.7,0,0\n0.50,0.0,0,0\n", encoding="utf-8")

    # Patch time so that now - started > 5.0 on loop
    t = [1000.0]

    def fake_monotonic():
        val = t[0]
        t[0] += 2.0
        return val

    monkeypatch.setattr(time, "monotonic", fake_monotonic)
    menu_called: list[str] = []

    with pytest.raises(DriveError):
        drive_the_laps(
            1,
            folder,
            timeout_s=10.0,
            poll_s=0.001,
            on_menu=lambda: menu_called.append("driven"),
        )

    assert "driven" in menu_called


def test_drive_the_laps_stops_immediately_when_requested(tmp_path: Path) -> None:
    folder = tmp_path / "telemetry"
    folder.mkdir()
    log = folder / "ac-test.csv"
    _log(log, [_row(0.0, 0, 0)])

    report = drive_the_laps(
        5,
        folder,
        poll_s=0.001,
        should_stop=lambda: True,
    )
    assert report.stopped is True
    assert report.user_stopped is True
