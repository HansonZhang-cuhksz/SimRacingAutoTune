"""What a log says about a game that was paused while it was being written.

The game goes on answering with the frame it last had while it is paused, and
a bridge older than 0.8.0 wrote that frame again every time it was asked.
Measured on a real log from this machine: 16621 of 21425 rows were the row
before them, in one run of 16551, which is 313 seconds of a session that
lasted 447.

The bridge is stopped from writing those rows, and the tool says how much of a
log that was written before is the same frame handed over again -- because
every share taken over the samples counts that time as though it were
measured.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.telemetry.ingest import read_log

HEADER = "time_s,speed_kmh,gear,damper_travel_FL"


def _write_log(folder: Path, rows: list[tuple[float, float, float]], meta: str = "") -> Path:
    """A log holding the given rows, as the columns the bridge writes them."""
    path = folder / "ac-20260101-120000.csv"
    lines = [HEADER]
    for time_s, speed, travel in rows:
        lines.append(f"{time_s:.3f},{speed:.4f},{speed:.4f},{travel:.4f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.with_suffix(".meta").write_text(
        f"sample_hz=50.0\ncolumns=4\n{meta}", encoding="utf-8"
    )
    return path


def test_a_frame_the_game_handed_over_again_is_counted(tmp_path: Path) -> None:
    """Four rows that repeat the first are four frames of nothing."""
    log = read_log(
        _write_log(
            tmp_path,
            [
                (0.000, 100.0, 0.02),
                (0.020, 100.0, 0.02),
                (0.040, 100.0, 0.02),
                (0.060, 100.0, 0.02),
                (0.080, 101.5, 0.03),
            ],
        )
    )

    assert log.repeated_rows == 3
    assert log.share_repeated == pytest.approx(0.6)


def test_a_log_where_every_row_is_new_has_no_repeats(tmp_path: Path) -> None:
    log = read_log(
        _write_log(
            tmp_path,
            [(0.000, 100.0, 0.02), (0.020, 101.0, 0.03), (0.040, 102.0, 0.04)],
        )
    )

    assert log.repeated_rows == 0
    assert log.share_repeated == 0.0


def test_the_sidecar_figure_is_believed_over_a_count(tmp_path: Path) -> None:
    """A bridge that passes frames over says how many in the sidecar."""
    log = read_log(
        _write_log(
            tmp_path,
            [(0.000, 100.0, 0.02), (0.020, 100.0, 0.02), (0.040, 101.0, 0.03)],
            meta="repeated_rows=57\n",
        )
    )

    assert log.repeated_rows == 57


def test_the_rate_comes_from_the_sidecar_not_from_the_row_count(tmp_path: Path) -> None:
    """A log with gaps in it cannot be measured for a rate by counting rows.

    The bridge passes over the frames of a paused game, so the samples sit
    further apart than the session's own rate. Dividing the row count by the
    duration would then report a rate the session never had.
    """
    log = read_log(
        _write_log(tmp_path, [(0.000, 100.0, 0.02), (10.000, 101.0, 0.03)])
    )

    assert log.sample_hz == pytest.approx(50.0), "the sidecar's own figure"
    assert (len(log.rows) - 1) / log.duration_s == pytest.approx(0.1), (
        "counting the rows would have said a tenth of a hertz"
    )


def test_the_time_column_does_not_make_a_row_different(tmp_path: Path) -> None:
    """Every row has its own time, so the time is not what is compared.

    A frame is the same frame when the channels the game gave are the same;
    the time it was written at is the bridge's own clock, not the game's.
    """
    log = read_log(
        _write_log(
            tmp_path, [(0.000, 100.0, 0.02), (0.020, 100.0, 0.02), (0.040, 100.0, 0.02)]
        )
    )

    assert log.repeated_rows == 2
