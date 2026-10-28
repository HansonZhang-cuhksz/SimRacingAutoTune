"""Tests for the response features."""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.telemetry.features import (
    analyse,
    corner_channel_notes,
    lap_state,
    select_laps,
)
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

GAME_COLUMNS = COLUMNS + ["lap_count", "last_lap_ms", "lap_invalidated"]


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


def test_measures_the_rake_the_car_is_running() -> None:
    """The rake is how much higher the front sits than the rear."""
    rows = _lap_rows(100, 0.0)
    rows += _lap_rows(100, 2.0)
    session = analyse(_log(rows))
    lap = session.laps[0]

    # The front dives under braking and the rear squats, so over the lap the
    # front sits lower than the rear.
    assert lap.mean_rake_m == pytest.approx(-0.0076, abs=0.0005)


def test_keeps_the_ride_height_series_of_the_lap() -> None:
    """The series is what the rake and the dive are measured from."""
    rows = _lap_rows(100, 0.0)
    rows += _lap_rows(100, 2.0)
    session = analyse(_log(rows))
    lap = session.laps[0]

    assert len(lap.ride_height_front_m) == len(lap.ride_height_rear_m)
    assert lap.ride_height_front_m
    assert all(value is None or isinstance(value, float) for value in lap.ride_height_front_m)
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


def _game_session(
    lap_times_ms: list[float],
    reset_at: int | None = None,
    invalidated: int | None = None,
) -> list[list[float | None]]:
    """Rows for a session in which the game counts each lap.

    The game publishes a completed lap a tick after the car crosses the
    line, so the lap counter changes on the second row of the *next* lap
    and not on the crossing itself. That is what the real logs show.
    """
    rows: list[list[float | None]] = []
    time = 0.0
    for index in range(len(lap_times_ms) + 1):
        block = _lap_rows(100, time)
        for position, row in enumerate(block):
            if reset_at is not None and index >= reset_at:
                # the game started its count again from scratch
                lap_count, last_lap = 0.0, 0.0
            else:
                lap_count = float(max(index - 1, 0)) if position == 0 else float(index)
                last_lap = lap_times_ms[index - 1] if index > 0 and position > 0 else 0.0
            # The flag is raised while the lap is being driven. The
            # boundary row and the tick the game commits the lap on are
            # left out, because the game reports the previous lap's
            # verdict on the latter.
            owner = index if position >= 2 else -1
            flag = 1.0 if invalidated is not None and owner == invalidated else 0.0
            row.extend([lap_count, last_lap, flag])
        rows.extend(block)
        time += 2.0
    return rows


def test_a_lap_the_game_counted_carries_the_games_own_time() -> None:
    rows = _game_session([70000.0, 71000.0])
    session = analyse(_log(rows, GAME_COLUMNS))
    assert [lap.official_lap_time_s for lap in session.laps] == [70.0, 71.0]
    assert all(lap.counted_by_game for lap in session.laps)


def test_a_lap_the_game_reset_its_counter_on_is_not_a_lap() -> None:
    rows = _game_session([70000.0, 71000.0], reset_at=2)
    session = analyse(_log(rows, GAME_COLUMNS))
    assert len(session.laps) == 2
    assert session.laps[0].counted_by_game is True
    assert session.laps[1].counted_by_game is False
    assert lap_state(session.laps[1]) == "not a lap"


def test_an_invalidated_lap_is_not_counted() -> None:
    rows = _game_session([70000.0, 71000.0], invalidated=0)
    session = analyse(_log(rows, GAME_COLUMNS))
    assert session.laps[0].invalidated is True
    assert session.laps[1].invalidated is False
    assert lap_state(session.laps[0]) == "invalidated"
    assert len(session.valid_laps) == 1


def test_selects_the_laps_that_are_valid_and_inside_the_limit() -> None:
    rows = _game_session([70000.0, 80000.0, 73000.0])
    session = analyse(_log(rows, GAME_COLUMNS))
    selection = select_laps(session, 74.0)
    assert selection.count == 2
    assert [lap.number for lap in selection.laps] == [1, 3]
    reasons = {lap.number: reason for lap, reason in selection.rejected}
    assert "slower" in reasons[2]


def test_a_contact_is_not_reported_as_a_cornering_load() -> None:
    rows = _lap_rows(100, 0.0)
    rows += _lap_rows(100, 2.0)
    rows[50][2] = 16.0  # lateral
    rows[50][3] = -35.0  # longitudinal
    session = analyse(_log(rows))
    lap = session.laps[0]
    assert lap.max_lat_g < 5.0
    assert lap.max_brake_g < 5.0
    assert lap.impact_events == 1


def test_a_sustained_load_is_still_reported() -> None:
    rows = _lap_rows(100, 0.0)
    rows += _lap_rows(100, 2.0)
    for index in range(40, 60):
        rows[index][2] = 2.4
        rows[index][3] = -2.1
    session = analyse(_log(rows))
    lap = session.laps[0]
    assert lap.max_lat_g == pytest.approx(2.4, abs=0.05)
    assert lap.max_brake_g == pytest.approx(2.1, abs=0.05)
    assert lap.impact_events == 0


DRIVING_COLUMNS = [
    "time_s",
    "spline_position",
    "acc_g_0",
    "acc_g_1",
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
    "load_0",
    "load_1",
    "load_2",
    "load_3",
]


def _driving_rows(count: int, offset: float) -> list[list[float | None]]:
    """Rows with the load and vertical channels a kerb strike needs."""
    rows = []
    for step in range(count):
        rows.append(
            [
                offset + step * 0.02,
                step / count,
                1.0,
                0.0,
                0.0,
                120.0,
                1.0,
                0.0,
                0.070,
                0.070,
                1.0,
                1.0,
                1.0,
                1.0,
                4000.0,
                4000.0,
                4000.0,
                4000.0,
            ]
        )
    return rows


def test_counts_a_wheel_leaving_the_ground_and_a_kerb_strike() -> None:
    rows = _driving_rows(100, 0.0)
    rows += _driving_rows(100, 2.0)
    for index in range(40, 46):
        rows[index][14] = 0.0  # the front left is in the air
        rows[index][3] = 2.0  # and the car is thrown upward
    session = analyse(_log(rows, DRIVING_COLUMNS))
    lap = session.laps[0]
    assert lap.wheel_lift_events == 1
    assert lap.kerb_events == 1


def test_a_lap_with_no_kerbs_has_none() -> None:
    rows = _driving_rows(100, 0.0)
    rows += _driving_rows(100, 2.0)
    session = analyse(_log(rows, DRIVING_COLUMNS))
    assert session.laps[0].wheel_lift_events == 0
    assert session.laps[0].kerb_events == 0


def _accelerating_lap(count: int, offset: float, start_kmh: float, end_kmh: float) -> list[list[float | None]]:
    """A lap whose speed rises while the driver is at full throttle."""
    rows = []
    for step in range(count):
        fraction = step / count
        rows.append(
            [
                offset + step * 0.02,
                fraction,
                0.0,
                0.5,
                start_kmh + (end_kmh - start_kmh) * fraction,
                1.0,
                0.0,
                0.072,
                0.070,
                1.0,
                1.0,
                1.0,
                1.0,
            ]
        )
    return rows


def test_measures_how_hard_the_car_accelerates() -> None:
    """The speed the car gained over the time it spent at full throttle."""
    rows = _accelerating_lap(100, 0.0, 100.0, 200.0)
    rows += _accelerating_lap(100, 2.0, 100.0, 200.0)
    session = analyse(_log(rows))
    lap = session.laps[0]
    # A hundred km/h in two seconds is 13.9 m/s squared.
    assert lap.accel_ms2 == pytest.approx(13.9, abs=0.6)
    assert lap.max_speed_kmh == pytest.approx(200.0, abs=1.0)


def test_the_session_says_how_fast_the_car_went_and_how_hard_it_pulled() -> None:
    rows = _accelerating_lap(100, 0.0, 100.0, 200.0)
    rows += _accelerating_lap(100, 2.0, 100.0, 200.0)
    session = analyse(_log(rows))
    assert session.mean_top_speed_kmh == pytest.approx(200.0, abs=1.0)
    assert session.mean_accel_ms2 == pytest.approx(13.9, abs=0.6)


def test_says_what_each_lap_cost_against_the_best_one() -> None:
    """A session with one slow lap gives away more than a tidy one."""
    rows: list[list[float | None]] = []
    time = 0.0
    for count, length in ((0, 100), (1, 50), (2, 100)):
        for step in range(length):
            rows.append(
                [
                    time,
                    step / length,
                    0.0,
                    0.5,
                    150.0,
                    1.0,
                    0.0,
                    0.072,
                    0.070,
                    1.0,
                    1.0,
                    1.0,
                    1.0,
                    float(count),
                    0.0,
                    0.0,
                ]
            )
            time += 0.02

    # The game publishes a completed lap a tick after the car crosses the
    # line, so the counter steps on the row after the crossing and the time
    # of the lap that just ended comes with it.
    rows[100][13] = 0.0
    rows[101][13] = 1.0
    rows[101][14] = 2000.0
    rows[150][13] = 1.0
    rows[151][13] = 2.0
    rows[151][14] = 1000.0

    session = analyse(_log(rows, GAME_COLUMNS))
    # The mean lap gave half a second away against the best one.
    assert session.time_lost_per_lap == pytest.approx(0.5, abs=0.05)