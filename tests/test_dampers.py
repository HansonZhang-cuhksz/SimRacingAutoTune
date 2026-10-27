"""Tests for the damper bands.

The bands are what the car declares, and what is measured is the rate the
travel moves at. These tests check that the boundary is read from the car's own
file, that a channel which is not four corners of data is refused, and that a
rate the channel cannot show is not reported as a band.

The corners are given different series in the fixtures below, because four
corners holding the same series are the default corner repeated and the layer
refuses them. A fixture that gave every corner the same rate would be refused
before it could say anything about the bands, so the rates are the same only
where a test is about that refusal.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from acautotune.ac.cars import CarDataError, damper_zones_from_sections
from acautotune.ac.ini import read_ini
from acautotune.telemetry import dampers
from acautotune.telemetry.balance import DAMPER_SHARES, measure
from acautotune.telemetry.features import analyse
from acautotune.telemetry.ingest import TelemetryLog

CORNERS = ("FL", "FR", "RL", "RR")
STEP_S = 0.02

BASE = ["time_s", "speed_kmh", "acc_g_0"]
LOAD = [f"load_{corner}" for corner in CORNERS]
TRAVEL = [f"damper_travel_{corner}" for corner in CORNERS]
STOP = [f"bumpstop_{corner}" for corner in CORNERS]
HEIGHT = ["ride_height_m_0", "ride_height_m_1"]
COLUMNS = BASE + LOAD + TRAVEL + STOP + HEIGHT

#: Where each corner starts, kept apart so the four series are four corners of
#: data. A real lap never has one corner's travel equal to another's on every
#: sample, and equal series would be read as the default corner repeated.
START = {"FL": 0.0401, "FR": 0.0402, "RL": 0.0301, "RR": 0.0302}

#: The boundaries this car declares, in its own words.
CAR = (
    "[FRONT]\n"
    "DAMP_FAST_BUMPTHRESHOLD=0.060\n"
    "[REAR]\n"
    "DAMP_FAST_REBOUNDTHRESHOLD=0.120\n"
)

#: The load below the 150 N the features layer calls a wheel off the road.
AIR_LOAD = 100.0

Rate = float | Callable[[int], float]


def _log(rows: list[list[float | None]], columns: list[str] | None = None) -> TelemetryLog:
    return TelemetryLog(
        path=Path("synthetic.csv"),
        columns=columns or COLUMNS,
        rows=rows,
        meta={},
    )


def _rows(
    rates: dict[str, Rate],
    samples: int = 200,
    lift_row: int | None = None,
    stop_row: int | None = None,
    spike_row: int | None = None,
    start: dict[str, float] | None = None,
) -> list[list[float | None]]:
    """One sample per row, with each corner moving at the rate given.

    The travel is built up sample by sample rather than from the row number, so
    a rate that changes part way through the rows is continuous, as it is on a
    real lap. A rate may be a number or a function of the row number.

    The ride height falls as the travel rises, which is how the two channels
    were found to agree on a real session, and which is what makes a rising
    travel the suspension compressing.
    """
    start = start or START
    travel = dict(start)
    rows = []
    for index in range(samples):
        row: list[float | None] = [index * STEP_S, 180.0, 1.2]
        for _corner in CORNERS:
            row.append(AIR_LOAD if index == lift_row else 2000.0)
        for corner in CORNERS:
            if index:
                rate = rates[corner]
                rate = rate(index) if callable(rate) else rate
                travel[corner] = round(travel[corner] + rate * STEP_S, 6)
            if index == spike_row:
                travel[corner] = round(travel[corner] + 0.0001, 6)
            row.append(travel[corner])
        for corner in CORNERS:
            # A bump stop engages on one corner, not on all four at once.
            row.append(0.002 if index == stop_row and corner == "FL" else 0.0)
        row.append(0.070 - 0.002 * index)
        row.append(0.090 - 0.003 * index)
        rows.append(row)
    return rows


def _histogram(
    rows: list[list[float | None]],
    text: str = CAR,
    window: int | None = None,
) -> dampers.DamperHistogram:
    return dampers.histogram(
        _log(rows), None, damper_zones_from_sections(read_ini(text)), window
    )


def test_the_car_declares_where_its_fast_branch_begins() -> None:
    zones = damper_zones_from_sections(read_ini(CAR))

    assert [(zone.axle, zone.direction, zone.boundary_m_s) for zone in zones] == [
        ("front", "bump", 0.060),
        ("rear", "rebound", 0.120),
    ]
    # The key the car wrote is kept, so the answer can name it.
    assert zones[0].key == "DAMP_FAST_BUMPTHRESHOLD"


def test_a_key_that_is_not_a_velocity_is_refused() -> None:
    with pytest.raises(CarDataError):
        damper_zones_from_sections(read_ini("[FRONT]\nDAMP_FAST_BUMPTHRESHOLD=slow\n"))


def test_a_negative_boundary_is_refused() -> None:
    with pytest.raises(CarDataError):
        damper_zones_from_sections(read_ini("[FRONT]\nDAMP_FAST_BUMPTHRESHOLD=-0.05\n"))


def test_a_boundary_at_zero_is_the_cars_own_answer_and_is_kept() -> None:
    """A car that writes 0.0 says the branch begins at zero, and the whole direction is that branch."""
    text = "[FRONT]\nDAMP_FAST_BUMPTHRESHOLD=0.0\n"
    zones = damper_zones_from_sections(read_ini(text))
    assert zones[0].boundary_m_s == 0.0

    histogram = _histogram(_rows({corner: 0.03 for corner in CORNERS}), text=text)
    assert {band.name for band in histogram.corner("FL").bands} == {"fast bump"}
    assert any("at 0.0" in note for note in histogram.notes)
    # A boundary at zero is kept as the car's answer but does not set the window,
    # because every rate the channel can show is above it.
    assert histogram.window_samples == dampers.SMOOTH_SAMPLES


def test_the_bands_are_the_ones_the_car_declares() -> None:
    """A rate above the boundary the car writes is the fast branch, and below it is not."""
    histogram = _histogram(_rows({"FL": 0.10, "FR": 0.10, "RL": -0.15, "RR": -0.15}))

    assert histogram.corner("FL").band("fast bump").share == pytest.approx(1.0)
    assert histogram.corner("RL").band("fast rebound").share == pytest.approx(1.0)
    # The boundary the band is named against is the one this car wrote for it.
    assert histogram.corner("FL").band("fast bump").boundary_m_s == pytest.approx(0.060)
    assert histogram.corner("RL").band("fast rebound").boundary_m_s == pytest.approx(0.120)


def test_a_direction_the_car_does_not_divide_is_said_not_to_be_divided() -> None:
    """A car that declares no boundary for a direction has one band, named plainly."""
    histogram = _histogram(
        _rows({"FL": 0.10, "FR": 0.10, "RL": 0.05, "RR": 0.05}),
        text="[REAR]\nDAMP_FAST_REBOUNDTHRESHOLD=0.120\n",
    )

    assert {band.name for band in histogram.corner("FL").bands} == {"bump"}

    # The note names the directions the car leaves undivided, so the reader can
    # see which bands the car itself did not create.
    note = histogram.notes[0]
    assert "does not divide" in note
    for pair in ("front bump", "front rebound", "rear bump"):
        assert pair in note
    assert "rear rebound" not in note


def test_a_travel_channel_that_is_the_default_corner_repeated_is_refused() -> None:
    """Four columns holding one value are not four corners of data."""
    same = {corner: 0.0400 for corner in CORNERS}
    rows = _rows({corner: 0.10 for corner in CORNERS}, start=same)
    with pytest.raises(dampers.DamperError, match="default corner repeated"):
        _histogram(rows)


def test_a_log_without_the_travel_channel_is_refused() -> None:
    columns = BASE + LOAD + HEIGHT
    rows = [[index * STEP_S, 180.0, 1.2] + [2000.0] * 4 + [0.070, 0.090] for index in range(20)]
    with pytest.raises(dampers.DamperError, match="no damper travel"):
        dampers.histogram(_log(rows, columns), None, damper_zones_from_sections(read_ini(CAR)))


def test_a_channel_that_never_moves_claims_no_rate() -> None:
    """Four corners holding a flat value say nothing about the rate of travel."""
    rows = _rows({corner: 0.0 for corner in CORNERS}, samples=20)
    with pytest.raises(dampers.DamperError, match="no variation"):
        _histogram(rows)


def test_a_rate_the_channel_cannot_show_is_not_counted_as_a_band() -> None:
    """One step of the channel is not movement, so it is not put in a band."""
    rows = _rows({corner: 0.0 for corner in CORNERS}, samples=200, spike_row=100)

    histogram = _histogram(rows)
    corner = histogram.corner("FL")

    # The window is five samples at fifty hertz, so a single step of the channel
    # is worth one thousandth of a metre per second, which is what the histogram
    # reports as its resolution.
    assert histogram.window_samples == dampers.SMOOTH_SAMPLES
    assert histogram.resolution_m_s == pytest.approx(0.001)
    assert corner.measured_samples == 0
    assert corner.bands == ()
    assert corner.unresolved_samples == 195


def test_the_window_is_lengthened_until_the_boundary_the_car_declares_can_be_resolved() -> None:
    assert dampers.window_for(0.001, 50.0, 0.020) == 25
    assert dampers.window_for(0.0001, 50.0, 0.060) == dampers.SMOOTH_SAMPLES
    # A boundary within a few steps of zero is not a band this log can tell.
    with pytest.raises(dampers.DamperError, match="not fine enough"):
        dampers.window_for(0.002, 50.0, 0.010)


def test_the_direction_is_read_from_the_travel_rising_as_the_height_falls() -> None:
    """A rising travel is the suspension compressing, because the height on the same axle falls."""
    histogram = _histogram(_rows({"FL": 0.10, "FR": 0.10, "RL": -0.15, "RR": -0.15}))

    # Front rising is bump, rear falling is rebound, and both are above the
    # boundaries this car declares for those directions.
    assert {band.name for band in histogram.corner("FL").bands} == {"fast bump"}
    assert {band.name for band in histogram.corner("RL").bands} == {"fast rebound"}


def test_a_corner_in_the_air_is_left_out_and_counted() -> None:
    rows = _rows({corner: 0.10 for corner in CORNERS}, lift_row=150)
    histogram = _histogram(rows, window=dampers.SMOOTH_SAMPLES)
    corner = histogram.corner("FL")

    assert corner.airborne_samples == 1
    # The rows before the window are not measured at all, so the rows the
    # histogram can count are the 195 that have a window behind them.
    assert corner.measured_samples + corner.airborne_samples == 195


def test_a_corner_in_the_air_breaks_a_run_in_a_band() -> None:
    """The length of a run is an unbroken stretch, and the wheel leaving the road ends it."""
    rows = _rows({corner: 0.10 for corner in CORNERS}, lift_row=60)
    histogram = _histogram(rows, window=dampers.SMOOTH_SAMPLES)
    corner = histogram.corner("FL")

    assert corner.measured_samples == 194
    # The stretch after the wheel comes back is the longer one: 139 samples at
    # fifty hertz, and the 55 before it are a separate run.
    assert corner.band("fast bump").longest_run_s == pytest.approx(139 / 50.0)


def test_a_bump_stop_channel_that_reads_zero_claims_nothing() -> None:
    """A flat channel is the game's physics answering with nothing, not a stop never used."""
    histogram = _histogram(_rows({corner: 0.10 for corner in CORNERS}))

    assert histogram.corner("FL").bump_stop_samples is None
    assert any("reads zero on every sample" in note for note in histogram.notes)


def test_a_bump_stop_that_was_engaged_is_counted() -> None:
    rows = _rows({corner: 0.10 for corner in CORNERS}, stop_row=120)
    histogram = _histogram(rows)

    assert histogram.corner("FL").bump_stop_samples == 1
    assert histogram.corner("FR").bump_stop_samples == 0


def test_a_band_that_the_car_declares_but_the_lap_never_reaches_reads_as_zero() -> None:
    """The falsifier a rule carries is often exactly the statement that the rate never got there."""
    histogram = _histogram(_rows({"FL": 0.03, "FR": 0.03, "RL": -0.15, "RR": -0.15}))
    corner = histogram.corner("FL")

    assert {band.name for band in corner.bands} == {"slow bump"}
    # The car divides the front bump direction, so the fast band exists and this
    # lap put no samples in it. That is a measurement, not an absence.
    assert histogram.axle_share("front", "fast bump") == 0.0
    assert histogram.axle_share("front", "slow bump") == pytest.approx(1.0)
    # The rear has no bump boundary, so its fast-bump share is not a share.
    assert histogram.axle_share("rear", "fast bump") is None


def test_the_shares_the_rule_book_names_are_the_ones_the_balance_report_carries() -> None:
    """The measures a signature names are filled from the histogram, lap by lap."""
    rates = {"FL": 0.10, "FR": 0.10, "RL": -0.05, "RR": -0.05}
    travel = dict(START)
    rows = _lap_block(1, 0.0, rates, travel) + _lap_block(2, 0.8, rates, travel)

    log = _log(rows, SHARE_COLUMNS)
    report = measure(log, analyse(log), zones=damper_zones_from_sections(read_ini(CAR)))
    lap = report.laps[0]

    # The front's rate is above the boundary it declares, the rear's is below the
    # boundary it declares, and each band the car declares but this lap did not
    # visit reads as zero rather than as nothing.
    assert lap.front_fast_bump_share == pytest.approx(1.0)
    assert lap.front_slow_bump_share == 0.0
    assert lap.rear_slow_rebound_share == pytest.approx(1.0)
    assert lap.rear_fast_rebound_share == 0.0
    # The car declares a rebound boundary for the rear and no bump one, so the
    # rear has no bump bands and its bump shares are left unset rather than
    # written as zero.
    assert lap.rear_fast_bump_share is None
    assert lap.rear_slow_bump_share is None
    # The report says why, in the same words the histogram uses.
    assert any("rear bump" in note for note in report.notes)


def test_a_report_without_the_car_is_measured_without_the_bands() -> None:
    """A session measured without the car's declaration cannot have band shares."""
    rates = {"FL": 0.10, "FR": 0.10, "RL": -0.15, "RR": -0.15}
    travel = dict(START)
    rows = _lap_block(1, 0.0, rates, travel) + _lap_block(2, 0.8, rates, travel)

    report = measure(_log(rows, SHARE_COLUMNS), analyse(_log(rows, SHARE_COLUMNS)))
    lap = report.laps[0]

    assert all(getattr(lap, name) is None for name, _, _ in DAMPER_SHARES)


#: The columns the balance layer reads for the shares, in the order the rows
#: below are built. The loads are numbered, which is the form `analyse` reads.
SHARE_COLUMNS = [
    "time_s",
    "spline_position",
    "acc_g_0",
    "acc_g_1",
    "speed_kmh",
    "gas",
    "brake",
    "slip_angle_0",
    "slip_angle_1",
    "slip_angle_2",
    "slip_angle_3",
    "load_0",
    "load_1",
    "load_2",
    "load_3",
    "damper_travel_FL",
    "damper_travel_FR",
    "damper_travel_RL",
    "damper_travel_RR",
    "lap_count",
    "last_lap_ms",
    "lap_invalidated",
]


def _lap_block(
    number: int,
    offset: float,
    rates: dict[str, Rate],
    travel: dict[str, float],
    samples: int = 40,
) -> list[list[float | None]]:
    """One lap block, with the game's counter committing on its second row.

    The blocks together make one counted lap: the second block begins at the
    line, which is where the lap is detected, and the counter commits a row
    after the crossing.
    """
    rows = []
    for step in range(samples):
        fraction = step / samples
        row: list[float | None] = [
            offset + step * STEP_S,
            fraction,
            1.2,
            0.0,
            180.0,
            1.0,
            0.0,
            2.0,
            2.0,
            1.5,
            1.5,
            2000.0,
            2000.0,
            2000.0,
            2000.0,
        ]
        for corner in CORNERS:
            if step:
                rate = rates[corner]
                rate = rate(step) if callable(rate) else rate
                travel[corner] = round(travel[corner] + rate * STEP_S, 6)
            row.append(travel[corner])
        committed = step > 0
        row.append(float(number - 1) if committed else float(max(number - 2, 0)))
        row.append(72000.0 if committed else 0.0)
        row.append(0.0)
        rows.append(row)
    return rows
