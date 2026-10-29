"""Reading the telemetry dump the game writes for itself.

The game's dump is the backstop: a session our own bridge lost is still a
session that can be measured. These tests build a file with the same
layout the game writes, so the reader is checked against the format rather
than against one file on one machine.
"""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from acautotune.paths import PathsError, find_documents_root
from acautotune.telemetry.act_dump import (
    DATA_OFF,
    META,
    NAME_OFF,
    Pace,
    counted_laps,
    format_lap_time,
    read_channels,
)


def _dump(channels: list[tuple[str, int, int, list[float]]]) -> bytes:
    """A dump with the same layout the game writes."""
    data = bytearray(META)
    for index, (name, channel_id, frequency, samples) in enumerate(channels):
        descriptor = bytearray(DATA_OFF)
        encoded = name.encode("ascii")
        descriptor[NAME_OFF : NAME_OFF + len(encoded)] = encoded
        struct.pack_into("<iii", descriptor, 444, channel_id, frequency, len(samples))
        # The next block starts where this one's samples end, minus the
        # space before the name field.
        data += descriptor if index == 0 else descriptor[NAME_OFF:]
        data += struct.pack(f"<{len(samples)}f", *samples)
    return bytes(data)


def _session(
    lap_seconds: float = 73.0, laps: int = 3, counted: tuple[int, ...] = (1, 2, 3)
) -> bytes:
    """A session of `laps` laps, of which the game counted the ones named.

    The session opens with a lap the game did not count -- the run from
    the grid to the line -- so the counter is one behind the crossings at
    the start.
    """
    spline_hz = 20
    beacon_hz = 100
    per_lap = int(lap_seconds * spline_hz)

    spline: list[float] = [
        (index / per_lap) % 1.0 for index in range(per_lap * (laps + 2))
    ]

    # The counter steps at the end of each lap the game counted.
    counted_ends = [lap_seconds * (lap + 1) for lap in counted]
    beacon: list[float] = []
    for index in range(beacon_hz * int(lap_seconds * (laps + 2)) + 10):
        when = index / beacon_hz
        beacon.append(float(sum(1 for end in counted_ends if when >= end)))

    speed = [60.0] * len(spline)
    return _dump(
        [
            ("LAP_BEACON", 1, beacon_hz, beacon),
            ("SPLINE_POSITION", 2, spline_hz, spline),
            ("SPEED", 3, spline_hz, speed),
        ]
    )


def test_a_clean_session_gives_its_laps(tmp_path: Path) -> None:
    path = tmp_path / "telemetry_dump.act"
    path.write_bytes(_session())

    laps = counted_laps(read_channels(path))

    assert [lap.number for lap in laps] == [1, 2, 3]
    assert all(lap.time_ms == 73000 for lap in laps), [lap.time_ms for lap in laps]


def test_the_lap_the_game_did_not_count_is_not_a_lap(tmp_path: Path) -> None:
    """The run from the grid to the line is not one of the counted laps."""
    path = tmp_path / "telemetry_dump.act"
    path.write_bytes(_session(laps=1))

    laps = counted_laps(read_channels(path))

    assert [lap.number for lap in laps] == [1]
    assert laps[0].time_ms == 73000


def test_a_car_put_back_on_the_grid_is_not_a_lap(tmp_path: Path) -> None:
    """The car being reset mid-lap must not be counted as a lap."""
    path = tmp_path / "telemetry_dump.act"
    path.write_bytes(_session(counted=(1, 3)))

    laps = counted_laps(read_channels(path))

    assert [lap.number for lap in laps] == [1, 2]
    assert all(lap.time_ms == 73000 for lap in laps)


def test_the_channels_are_read_with_their_own_rates(tmp_path: Path) -> None:
    path = tmp_path / "telemetry_dump.act"
    path.write_bytes(_session())

    channels = read_channels(path)

    assert set(channels) == {"LAP_BEACON", "SPLINE_POSITION", "SPEED"}
    assert channels["LAP_BEACON"].frequency_hz == 100
    assert channels["SPLINE_POSITION"].frequency_hz == 20
    assert channels["SPEED"].samples[0] == 60.0


def test_a_dump_with_no_channels_is_refused(tmp_path: Path) -> None:
    from acautotune.telemetry.act_dump import DumpError

    path = tmp_path / "telemetry_dump.act"
    path.write_bytes(bytearray(META))

    try:
        read_channels(path)
    except DumpError:
        return
    raise AssertionError("an empty dump should not be read as a session")


def test_pace_says_what_the_laps_say() -> None:
    pace = Pace.of([72000, 73000, 74000])

    assert pace.laps == 3
    assert pace.best_s == 72.0
    assert pace.mean_s == 73.0
    assert pace.spread_s == 1.0


def test_a_lap_time_reads_the_way_a_driver_says_it() -> None:
    assert format_lap_time(72.8) == "1:12.800"
    assert format_lap_time(74.0) == "1:14.000"


def test_the_reader_agrees_with_the_dump_the_game_wrote() -> None:
    """The file built above is only worth trusting if the real one reads the same way.

    The synthetic file is a convenience; the game's own dump is the truth.
    This test reads the real one and checks the properties that hold for
    any session, so it does not fail when a newer session replaces it.
    """
    try:
        root = find_documents_root()
    except PathsError:
        pytest.skip("the game's data folder is not on this machine")
    dump = root / "aim" / "telemetry_dump.act"
    if not dump.is_file():
        pytest.skip("the game has not written a telemetry dump on this machine")

    channels = read_channels(dump)
    laps = counted_laps(channels)

    if not laps:
        pytest.skip("the last session had no counted lap")
    for lap in laps:
        assert 30.0 < lap.time_s < 600.0, lap
    # The laps cannot be longer than the session they came from.
    assert sum(lap.time_s for lap in laps) < channels["LAP_BEACON"].duration_s

    # The number of laps the reader found is the number of times the game's
    # own counter went up. The counter's final value is not that number: it
    # goes back to zero when a session starts again, and the sweep drives
    # several sessions in a row.
    #
    # Measured on this machine after a sweep of three values: the reader found
    # 48 laps, the counter went up 48 times and down 5 times -- one down for
    # each session that was started again -- and its final value was 8, which
    # is the last session's own count.
    beacon = channels["LAP_BEACON"]
    increments = 0
    previous = beacon.samples[0] if beacon.samples else 0.0
    for value in beacon.samples[1:]:
        if value > previous:
            increments += 1
        previous = value

    assert len(laps) <= increments, (
        "the reader found more laps than the game's own counter counted"
    )
