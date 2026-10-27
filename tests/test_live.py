"""Tests for reading the laps of a session that is still running."""

from __future__ import annotations

from pathlib import Path

from acautotune.telemetry.live import LiveLaps

HEADER = "time_s,speed_kmh,lap_count,last_lap_ms"


def _row(time_s: float, count: int, last_ms: int) -> str:
    return f"{time_s:.2f},120.5,{count},{last_ms}"


def _log(path: Path, rows: list[str], header: str = HEADER) -> None:
    path.write_text("\n".join([header] + rows) + "\n", encoding="utf-8")


def test_the_game_s_counter_says_which_laps_count(tmp_path: Path) -> None:
    """The counter moves when the game commits a lap, and that is when the
    time of the lap is written."""
    _log(
        tmp_path / "ac-20261027-214411.csv",
        [
            _row(0.0, 0, 0),
            _row(0.1, 0, 0),
            _row(73.0, 1, 73198),
            _row(73.1, 1, 73198),
            _row(146.0, 2, 73580),
        ],
    )

    watcher = LiveLaps(tmp_path)
    watcher.read()

    assert watcher.count == 2
    assert watcher.times_ms == [73198, 73580]


def test_a_line_that_is_still_being_written_is_kept(tmp_path: Path) -> None:
    """The file grows while it is read, so the last line may be half a row."""
    path = tmp_path / "ac-20261027-214411.csv"
    path.write_text(
        "\n".join([HEADER, _row(0.0, 0, 0), _row(73.0, 1, 73198)]) + "\n",
        encoding="utf-8",
    )
    watcher = LiveLaps(tmp_path)
    watcher.read()
    assert watcher.count == 1

    with path.open("a", encoding="utf-8") as handle:
        handle.write(_row(146.0, 2, 73580)[:8])
    watcher.read()
    assert watcher.count == 1, "the half-written row must not be counted"

    with path.open("a", encoding="utf-8") as handle:
        handle.write(_row(146.0, 2, 73580)[8:] + "\n")
    watcher.read()
    assert watcher.count == 2
    assert watcher.times_ms == [73198, 73580]


def test_a_new_session_starts_the_count_again(tmp_path: Path) -> None:
    """A session that starts again writes a new file."""
    _log(
        tmp_path / "ac-20261027-214411.csv",
        [_row(0.0, 0, 0), _row(73.0, 1, 73198)],
    )
    watcher = LiveLaps(tmp_path)
    watcher.read()
    assert watcher.count == 1

    _log(
        tmp_path / "ac-20261027-220724.csv",
        [_row(0.0, 0, 0), _row(72.0, 1, 72000)],
    )
    watcher.read()

    assert watcher.count == 1
    assert watcher.times_ms == [72000]
    assert watcher.path is not None
    assert watcher.path.name == "ac-20261027-220724.csv"


def test_a_counter_that_goes_back_means_the_session_started_again(tmp_path: Path) -> None:
    _log(
        tmp_path / "ac-20261027-214411.csv",
        [
            _row(0.0, 0, 0),
            _row(73.0, 1, 73198),
            _row(146.0, 2, 73580),
            _row(150.0, 0, 0),
            _row(223.0, 1, 72000),
        ],
    )

    watcher = LiveLaps(tmp_path)
    watcher.read()

    assert watcher.count == 1
    assert watcher.times_ms == [72000]


def test_an_empty_folder_gives_no_laps(tmp_path: Path) -> None:
    watcher = LiveLaps(tmp_path)

    assert watcher.read() == 0
    assert watcher.times_ms == []
