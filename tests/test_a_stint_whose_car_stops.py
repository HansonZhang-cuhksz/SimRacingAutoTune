"""A stint whose car stops is put together again, and says what it saw.

The game's own driver stopped applying any input seventy-five seconds into a lap
of one stint, and the car coasted off the track and came to a stop. The lap
counter then said nothing for three minutes, and the wait for laps had only one
answer for that: give up, and say the game had paused itself. It had not -- the
log the bridge was writing was growing the whole time, with the car's speed at
nothing in every row.

So the car is watched as well as the counter. A log that has stopped growing is
a game that is not simulating; a log that is growing while the car is not moving
is a car that nothing is driving, and the session is started again, because that
is the game's own way of putting a car back on the track.

The log here is a file written in the game's own columns and the restart is a
call that is counted, so the game is stood in for and the reader and the wait
are the real code.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from acautotune.reference import session as session_module
from acautotune.reference.session import DriveError, drive_the_laps

HEADER = "time_s,speed_kmh,lap_count,last_lap_ms"


def _row(time_s: float, speed: float, count: int, last_ms: int) -> str:
    return f"{time_s:.2f},{speed:.1f},{count},{last_ms}"


def _log(path: Path, rows: list[str], when: float | None = None) -> None:
    path.write_text("\n".join([HEADER] + rows) + "\n", encoding="utf-8")
    if when is not None:
        os.utime(path, (when, when))


def test_a_car_that_stops_has_the_session_started_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stint goes on in a session of its own rather than being lost."""
    monkeypatch.setattr(session_module, "CAR_STOPPED_S", 0.05)
    monkeypatch.setattr(session_module, "POLL_INTERVAL_S", 0.01)
    folder = tmp_path / "telemetry"
    folder.mkdir()
    first = folder / "ac-20261029-211649.csv"
    _log(
        first,
        [
            _row(0.0, 0.0, 0, 0),
            _row(10.0, 120.0, 0, 0),
            _row(98.0, 96.0, 1, 98000),
            _row(160.0, 0.0, 1, 98000),
        ],
        when=1_800_000_000.0,
    )
    second = folder / "ac-20261029-212000.csv"

    def restart() -> None:
        # The session begins again and the car drives the laps of this one.
        _log(
            second,
            [
                _row(0.0, 0.0, 0, 0),
                _row(60.0, 120.0, 1, 71600),
                _row(140.0, 120.0, 2, 71500),
            ],
            when=1_800_000_001.0,
        )

    report = drive_the_laps(2, folder, poll_s=0.01, restart=restart)

    assert report.restarts == 1
    assert report.laps == [71600, 71500]
    assert report.log == second


def test_a_car_that_stops_and_stops_again_is_given_up_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two attempts say the car cannot be driven here, and no more are spent."""
    monkeypatch.setattr(session_module, "CAR_STOPPED_S", 0.05)
    monkeypatch.setattr(session_module, "POLL_INTERVAL_S", 0.01)
    monkeypatch.setattr(session_module, "STOPPED_RESTARTS", 2)
    folder = tmp_path / "telemetry"
    folder.mkdir()
    _log(
        folder / "ac-20261029-211649.csv",
        [_row(0.0, 120.0, 0, 0), _row(100.0, 0.0, 0, 0)],
        when=1_800_000_000.0,
    )
    restarts: list[int] = []

    def restart() -> None:
        # Each session that is started again stops its car in the same way.
        restarts.append(1)
        _log(
            folder / f"ac-20261029-21200{len(restarts)}.csv",
            [_row(0.0, 120.0, 0, 0), _row(100.0, 0.0, 0, 0)],
            when=1_800_000_000.0 + len(restarts),
        )

    with pytest.raises(DriveError) as raised:
        drive_the_laps(1, folder, poll_s=0.01, restart=restart)

    assert len(restarts) == 2
    assert "came to a standstill" in str(raised.value)
    assert "started again 2 times" in str(raised.value)


def test_a_car_that_never_moves_says_the_app_was_not_heard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A car in its pit box is a car the app never let out, and that is not a
    pause in the game."""
    monkeypatch.setattr(session_module, "FIRST_LAP_TIMEOUT_S", 0.05)
    monkeypatch.setattr(session_module, "POLL_INTERVAL_S", 0.01)
    folder = tmp_path / "telemetry"
    folder.mkdir()
    _log(folder / "ac-20261029-211649.csv", [_row(0.0, 0.0, 0, 0)])

    with pytest.raises(DriveError) as raised:
        drive_the_laps(1, folder, poll_s=0.01, restart=lambda: None)

    assert "has not moved since the session started" in str(raised.value)
    assert "Start button" in str(raised.value)


def test_a_car_that_moves_and_is_not_counted_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A car doing a hundred and twenty and counted nowhere is driving a lap
    the game does not count."""
    monkeypatch.setattr(session_module, "FIRST_LAP_TIMEOUT_S", 0.05)
    monkeypatch.setattr(session_module, "POLL_INTERVAL_S", 0.01)
    folder = tmp_path / "telemetry"
    folder.mkdir()
    _log(folder / "ac-20261029-211649.csv", [_row(0.0, 120.0, 0, 0)])

    with pytest.raises(DriveError) as raised:
        drive_the_laps(1, folder, poll_s=0.01, restart=lambda: None)

    assert "while the car was moving" in str(raised.value)
    assert "120 km/h" in str(raised.value)


def test_a_command_says_when_the_stint_was_started_again(capsys) -> None:
    """A lap time from a stint that was put back has to be named as one."""
    from acautotune import cli

    cli._say_when_the_stint_was_started_again(session_module.DriveReport(restarts=1))

    printed = capsys.readouterr().out
    assert "session was started again once" in printed
    assert "after that" in printed


def test_a_stint_that_was_not_put_back_says_nothing(capsys) -> None:
    from acautotune import cli

    cli._say_when_the_stint_was_started_again(session_module.DriveReport())

    assert capsys.readouterr().out == ""


def test_both_commands_ask_for_the_same_two_answers_as_the_loop() -> None:
    """`tune` and `sweep` drive the car themselves; neither starts with a rig.

    So the window going back in front for a log that stopped growing, and the
    session starting again for a car that stopped, have to be asked for here
    as well -- and the sweep asked for neither until this was fixed.
    """
    import inspect

    from acautotune import cli

    for name in ("cmd_tune", "cmd_sweep"):
        source = inspect.getsource(getattr(cli, name))
        assert "_say_when_the_stint_was_started_again(report)" in source, name

    sweep = inspect.getsource(cli.cmd_sweep)
    assert "on_stall=bring_the_game_to_the_front" in sweep
    assert "restart=session_control.restart" in sweep


def test_a_log_that_stops_growing_is_a_pause_and_not_a_stopped_car(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The game pauses itself when another window takes the focus.

    A paused game writes no rows, and the car's last speed stays where it was.
    That must not be read as a car that has stopped: the window is put back in
    front, and no session is started again.
    """
    monkeypatch.setattr(session_module, "STALL_BEFORE_ASKING_S", 0.05)
    monkeypatch.setattr(session_module, "FIRST_LAP_TIMEOUT_S", 0.2)
    monkeypatch.setattr(session_module, "POLL_INTERVAL_S", 0.01)
    folder = tmp_path / "telemetry"
    folder.mkdir()
    _log(folder / "ac-20261029-211649.csv", [_row(0.0, 120.0, 0, 0)])
    asked: list[int] = []
    restarts: list[int] = []

    with pytest.raises(DriveError):
        drive_the_laps(
            1,
            folder,
            poll_s=0.01,
            on_stall=lambda: asked.append(1),
            restart=lambda: restarts.append(1),
        )

    assert asked == [1], "the window is put back in front once"
    assert restarts == [], "a paused game is not a stopped car"
