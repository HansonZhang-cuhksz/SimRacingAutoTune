"""Tests for the steady-state measurements."""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.telemetry.balance import measure
from acautotune.telemetry.ingest import TelemetryLog

COLUMNS = [
    "time_s",
    "spline_position",
    "acc_g_0",
    "acc_g_1",
    "acc_g_2",
    "speed_kmh",
    "brake",
    "gas",
    "slip_angle_0",
    "slip_angle_1",
    "slip_angle_2",
    "slip_angle_3",
    "load_0",
    "load_1",
    "load_2",
    "load_3",
    "lap_count",
    "last_lap_ms",
    "lap_invalidated",
]

LAP_TIME_MS = 72000.0


def _lap(
    number: int,
    offset: float,
    slip_ratio: float,
    roll_share: float,
    rows: int = 100,
    lift: bool = False,
) -> list[list[float | None]]:
    """One lap with a known balance.

    `slip_ratio` is how much more the front axle slides than the rear, and
    `roll_share` is the front axle's share of the body's roll moment. A
    lap with `lift` puts a corner in the air for a stretch, the way a kerb
    strike does.

    The game commits a lap one sample after the line, so the counter and
    the lap time change on the second row of the block and not on the
    first, which is the row the crossing is detected on.
    """
    front_slip = slip_ratio
    rear_slip = 1.0
    front_transfer = roll_share * 3000.0
    rear_transfer = (1.0 - roll_share) * 3000.0
    out = []
    for step in range(rows):
        fraction = step / rows
        lateral = 1.5 if 0.2 < fraction < 0.8 else 0.0
        g = abs(lateral)
        front_load = 2000.0 + front_transfer * g / 1.5 / 2.0
        rear_load = 2000.0 + rear_transfer * g / 1.5 / 2.0
        load_0 = front_load + front_transfer * g / 1.5 / 2.0
        load_1 = front_load - front_transfer * g / 1.5 / 2.0
        load_2 = rear_load + rear_transfer * g / 1.5 / 2.0
        load_3 = rear_load - rear_transfer * g / 1.5 / 2.0
        if lift and 0.4 < fraction < 0.45:
            load_0 = 0.0
        committed = step > 0
        out.append(
            [
                offset + step * 0.02,
                fraction,
                lateral,
                0.0,
                0.0,
                150.0,
                0.8 if fraction < 0.3 else 0.0,
                1.0,
                front_slip,
                front_slip,
                rear_slip,
                rear_slip,
                load_0,
                load_1,
                load_2,
                load_3,
                float(number - 1) if committed else float(max(number - 2, 0)),
                LAP_TIME_MS if committed else 0.0,
                0.0,
            ]
        )
    return out


def _log(rows: list[list[float | None]]) -> TelemetryLog:
    return TelemetryLog(path=Path("synthetic.csv"), columns=COLUMNS, rows=rows, meta={})


def _session(
    laps: int,
    slip_ratio: float,
    roll_share: float,
    lift_laps=(),
    slip_by_lap=None,
) -> TelemetryLog:
    """A session of `laps` laps, with the game counting them.

    The last lap is never completed, because the log ends before the line,
    so `laps` blocks make `laps - 1` counted laps.
    """
    rows: list[list[float | None]] = []
    time = 0.0
    for number in range(1, laps + 1):
        ratio = slip_ratio if slip_by_lap is None else slip_by_lap(number)
        rows.extend(
            _lap(number, time, ratio, roll_share, lift=number in lift_laps)
        )
        time += 2.0
    return _log(rows)


def test_the_temperature_spread_across_the_tyre_is_measured() -> None:
    """The outer edge of a working tyre is hotter than the inner edge.

    The game reports the temperature of the inner, the middle and the outer
    edge of each tyre, and the difference between the outer edge and the
    inner one says how the tyre is working.
    """
    columns = COLUMNS + [
        f"tyre_temp_{corner}_{part}"
        for corner in ("FL", "FR", "RL", "RR")
        for part in range(3)
    ]
    rows: list[list[float | None]] = []
    time = 0.0
    for number in range(1, 7):
        rows.extend(
            [row + [70.0, 80.0, 90.0] * 4 for row in _lap(number, time, 1.1, 0.58)]
        )
        time += 2.0
    log = TelemetryLog(path=Path("synthetic.csv"), columns=columns, rows=rows, meta={})

    report = measure(log)

    assert report.tyre_temperature_spread == pytest.approx(20.0)
    # The middle is ten degrees cooler than the hotter of the two edges.
    assert report.tyre_temperature_middle_excess == pytest.approx(-10.0)


def test_measures_the_balance_a_lap_was_driven_with() -> None:
    report = measure(_session(laps=6, slip_ratio=1.25, roll_share=0.58))

    assert report.understeer_ratio == pytest.approx(1.25, abs=0.02)
    assert report.front_roll_share == pytest.approx(0.58, abs=0.02)
    # The last lap never finishes, so five of the six are counted.
    assert len(report.laps) == 5


def test_the_measure_is_the_same_whatever_the_slip_channel_is_in() -> None:
    """A ratio does not care about the unit of the channel it is made from."""
    report = measure(_session(laps=5, slip_ratio=1.4, roll_share=0.55))

    assert report.understeer_ratio == pytest.approx(1.4, abs=0.02)


def test_a_wheel_in_the_air_is_left_out() -> None:
    """A kerb strike says more about the driver than about the car."""
    clean = measure(_session(laps=5, slip_ratio=1.25, roll_share=0.58))
    lifted = measure(_session(laps=5, slip_ratio=1.25, roll_share=0.58, lift_laps=(3,)))

    assert lifted.understeer_ratio == pytest.approx(clean.understeer_ratio, abs=0.02)


def test_the_braking_load_split_is_measured() -> None:
    report = measure(_session(laps=5, slip_ratio=1.1, roll_share=0.5))

    assert report.braking_front_share is not None
    assert 0.0 < report.braking_front_share < 1.0


def test_the_correlation_with_the_pace_needs_enough_laps() -> None:
    report = measure(_session(laps=3, slip_ratio=1.2, roll_share=0.5))

    assert report.correlation_with_pace("understeer_ratio") is None
