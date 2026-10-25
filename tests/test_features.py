"""Tests for the response features."""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.telemetry.features import analyse, corner_channel_notes
from acautotune.telemetry.ingest import TelemetryLog

COLUMNS = [
    "time_s",
    "spline_position",
    "acc_g_0",
    "acc_g_2",
    "speed_kmh",
    "gas",
    "brake",
    "ride_height_m_0",
    "ride_height_m_1",
    "slip_angle_0",
    "slip_angle_1",
    "slip_angle_2",
    "slip_angle_3",
]


def _log(rows: list[list[float | None]], columns: list[str] | None = None) -> TelemetryLog:
    return TelemetryLog(
        path=Path("synthetic.csv"),
        columns=columns or COLUMNS,
        rows=rows,
        meta={},
    )


def _lap_rows(count: int, offset: float, start: float = 0.0) -> list[list[float | None]]:
    """Rows for one lap.

    The position runs from `start` up to just under one, so the next block
    begins with a wrap. Braking dives the front and squats the rear.
    """
    rows = []
    for step in range(count):
        fraction = start + step * (1.0 - start) / count
        braking = fraction < 0.3
        rows.append(
            [
                offset + step * 0.02,
                fraction,
                1.5 if fraction > 0.4 else 0.0,
                -2.0 if braking else 0.5,
                200.0,
                0.0 if braking else 1.0,
                0.8 if braking else 0.0,
                0.060 if braking else 0.072,
                0.090 if braking else 0.070,
                1.0,
                1.0,
                1.0,
                1.0,
            ]
        )
    return rows


def test_drops_the_partial_lap_the_log_began_in_the_middle_of() -> None:
    rows = _lap_rows(50, 0.0, start=0.8)
    rows += _lap_rows(100, 1.0)
    rows += _lap_rows(100, 3.0)
    session = analyse(_log(rows))
    assert len(session.laps) == 1
    assert session.laps[0].number == 2


def test_keeps_the_first_lap_when_the_log_starts_on_the_line() -> None:
    rows = _lap_rows(100, 0.0)
    rows += _lap_rows(100, 2.0)
    rows += _lap_rows(100, 4.0)
    session = analyse(_log(rows))
    assert len(session.laps) == 2
    assert session.laps[0].number == 1


def test_measures_dive_and_squat_under_braking() -> None:
    rows = _lap_rows(100, 0.0)
    rows += _lap_rows(100, 2.0)
    session = analyse(_log(rows))
    lap = session.laps[0]
    # The front sits at 60 mm while braking and 72 mm the rest of the lap, so
    # braking takes it 8.4 mm below its own average; the rear does the
    # opposite, rising 14 mm above its average.
    assert lap.dive_under_braking_m == pytest.approx(-0.0084, abs=0.0005)
    assert lap.squat_under_braking_m == pytest.approx(0.014, abs=0.0005)


def test_counts_bottoming_as_sustained_excursions_not_moments() -> None:
    rows = _lap_rows(100, 0.0)
    rows += _lap_rows(100, 2.0)
    rows[10][7] = 0.001  # one sample on the floor: a bump, not bottoming
    session = analyse(_log(rows))
    assert session.laps[0].bottoming_events == 0

    for index in range(20, 40):
        rows[index][7] = 0.001  # a stretch on the floor: bottoming
    session = analyse(_log(rows))
    assert session.laps[0].bottoming_events == 1


def test_pace_variation_is_the_spread_of_the_lap_times() -> None:
    rows = _lap_rows(100, 0.0)
    rows += _lap_rows(100, 2.0)
    rows += _lap_rows(100, 4.0)
    session = analyse(_log(rows))
    assert session.pace_variation == pytest.approx(0.0, abs=0.01)
    assert session.best_lap_s is not None


def test_reports_a_channel_that_is_not_really_per_corner() -> None:
    rows = _lap_rows(100, 0.0)
    rows += _lap_rows(100, 2.0)
    notes = corner_channel_notes(_log(rows))
    assert any("slip_angle" in note for note in notes)


def test_says_nothing_about_corners_when_they_differ() -> None:
    rows = _lap_rows(100, 0.0)
    rows += _lap_rows(100, 2.0)
    for index, row in enumerate(rows):
        row[10] = float(index) * 0.01
    assert not any("slip_angle" in note for note in corner_channel_notes(_log(rows)))
