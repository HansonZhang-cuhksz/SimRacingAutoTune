from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean, median, stdev

# The session the game recorded for itself.
#
# Assetto Corsa writes a telemetry dump of its own at the end of every
# session: `Documents/Assetto Corsa/aim/telemetry_dump.act`. It is a dump
# of the game's telemetry structures -- the channels, their sampling rates
# and their samples -- and the game writes it whether or not our own bridge
# is working.
#
# On 26 October 2026 our bridge raised on every sample, and the session
# was lost from our point of view: a log with a header and no rows. The
# game's own dump had the whole session in it -- eight laps, their times,
# the speed trace, the steering. So a session our bridge missed is still a
# session that can be measured, and this module reads it.
#
# The format is not documented anywhere. What is written here was found by
# reading the file and checking every claim against the game's own log: the
# channel count and frequency in the dump match the "Saving telemetry
# channel X with N samples @ H" lines the game writes at the end of a
# session, one for one.
#
#     [0, 1068)                      session header: the car, the driver, the track
#     then, one block per channel:
#
#         [B+0    , B+1480)           descriptor (1480 bytes)
#             +412  char[]  channel name, NUL terminated
#             +444  int32   channel id
#             +448  int32   sampling frequency [Hz]
#             +452  int32   sample count
#             +456  int32   0x00007FFC   (the marker the blocks are found by)
#         [B+1480 , B+1480+4*count)  float32 samples
#
#     The next block starts at B+1480+4*count-412, which is the next
#     channel's name field.
#
# `LAP_BEACON` is a lap *counter*, not a lap time. It steps when the car
# crosses the line, so the lap times come from the instants of those steps,
# and `SPLINE_POSITION` is used to tell a real lap from an abandoned
# attempt: the car being put back on the grid is a jump in the spline, not
# a wrap.

#: The size of the session header before the first channel block.
META = 1068
#: Where each field of a channel's descriptor sits, from the block's start.
NAME_OFF = 412
ID_OFF = 444
FRQ_OFF = 448
CNT_OFF = 452
#: Where the samples start, from the block's start.
DATA_OFF = 1480

#: The channel the game counts laps with.
LAP_CHANNEL = "LAP_BEACON"
#: The channel that says where the car is around the circuit.
SPLINE_CHANNEL = "SPLINE_POSITION"
#: The channel that says how fast it is going.
SPEED_CHANNEL = "SPEED"

#: What a channel name may be made of.
_NAME = re.compile(r"^[A-Za-z0-9_]+$")

#: How close the game's lap counter has to step to a crossing for the
#: crossing to be one it counted. The counter steps a tick or two after
#: the car goes over the line.
COMMIT_WINDOW = 0.5


class DumpError(RuntimeError):
    """Raised when the game's dump cannot be read."""


@dataclass(frozen=True)
class Channel:
    """One channel of the game's own telemetry."""

    name: str
    channel_id: int
    frequency_hz: int
    samples: tuple[float, ...]

    @property
    def duration_s(self) -> float:
        return len(self.samples) / self.frequency_hz if self.frequency_hz else 0.0


@dataclass(frozen=True)
class Lap:
    """One lap the game counted."""

    number: int
    time_ms: int
    start_s: float
    end_s: float
    min_speed_kmh: float

    @property
    def time_s(self) -> float:
        return self.time_ms / 1000.0


def find_dump(documents_root: Path) -> Path | None:
    """The game's own telemetry dump, if it wrote one."""
    candidate = documents_root / "aim" / "telemetry_dump.act"
    return candidate if candidate.is_file() else None


def parse_blocks(data: bytes) -> list[tuple[int, str, int, int, int, int]]:
    """Every channel block in the dump: start, name, id, frequency, count, data offset.

    The blocks are found by walking them. The name of a block sits 412 bytes
    into its descriptor, the samples start 1480 bytes into it, and the next
    block begins where this one's samples end. The field 44 bytes after the
    name is the low half of a pointer into the game's own memory: it read
    0x7ffc in one session and 0x7ff8 in the next, so it is not used to
    find anything.
    """
    blocks: list[tuple[int, str, int, int, int, int]] = []
    offset = META
    while offset + META <= len(data):
        start = offset
        end = data.find(b"\x00", start + NAME_OFF)
        if end < 0:
            break
        name = data[start + NAME_OFF : end].decode("ascii", "replace")
        channel_id, frequency, count = struct.unpack_from("<iii", data, start + ID_OFF)
        if count <= 0 or not 0 < frequency <= 1000 or not _NAME.match(name):
            break
        blocks.append((start, name, channel_id, frequency, count, start + DATA_OFF))
        offset = start + DATA_OFF + count * 4 - NAME_OFF
    return blocks


def read_channels(path: Path) -> dict[str, Channel]:
    """Every channel the game recorded, by name."""
    try:
        data = path.read_bytes()
    except OSError as error:
        raise DumpError(f"cannot read {path}: {error}") from error

    channels: dict[str, Channel] = {}
    for _start, name, channel_id, frequency, count, offset in parse_blocks(data):
        if offset + count * 4 > len(data):
            raise DumpError(f"the dump is truncated in the {name} channel")
        samples = struct.unpack_from(f"<{count}f", data, offset)
        channels[name] = Channel(name, channel_id, frequency, samples)
    if not channels:
        raise DumpError(f"{path} holds no channels")
    return channels


def _unwrap(spline: tuple[float, ...], first: int, last: int) -> tuple[list[float], int]:
    """The spline as a running distance, and how many times it wrapped."""
    running: list[float] = []
    offset = 0.0
    previous: float | None = None
    wraps = 0
    for value in spline[first:last]:
        position = value + offset
        if previous is not None and position < previous - 0.5:
            offset += 1.0
            position = value + offset
            wraps += 1
        running.append(position)
        previous = position
    base = running[0] if running else 0.0
    return [value - base for value in running], wraps


def counted_laps(channels: dict[str, Channel]) -> list[Lap]:
    """The laps the game counted, with their times.

    The spline says where the car crossed the line and the game's own
    counter says which of those crossings it counted: the counter steps a
    tick or two after the crossing, because the lap is published a moment
    after the car goes over the line. So a lap is the stretch between two
    crossings, and it is a counted lap when the counter stepped at its
    end.

    A crossing the game did not count -- the car was put back on the grid
    after an attempt -- has no counter step, and is not a lap.
    """
    beacon = channels.get(LAP_CHANNEL)
    spline = channels.get(SPLINE_CHANNEL)
    speed = channels.get(SPEED_CHANNEL)
    if beacon is None or spline is None:
        raise DumpError(f"the dump has no {LAP_CHANNEL} or {SPLINE_CHANNEL} channel")

    crossings = [
        index / spline.frequency_hz
        for index in range(1, len(spline.samples))
        if spline.samples[index] < spline.samples[index - 1] - 0.5
    ]
    steps = [
        index / beacon.frequency_hz
        for index in range(1, len(beacon.samples))
        if beacon.samples[index] != beacon.samples[index - 1]
    ]
    if not crossings:
        return []

    laps: list[Lap] = []
    for index in range(1, len(crossings)):
        start = crossings[index - 1]
        end = crossings[index]
        if not any(abs(step - end) <= COMMIT_WINDOW for step in steps):
            continue  # the car crossed the line and the game did not count it
        first = int(round(start * spline.frequency_hz))
        last = int(round(end * spline.frequency_hz))
        if first < 0 or last > len(spline.samples) or last <= first:
            continue
        laps.append(
            Lap(
                number=len(laps) + 1,
                time_ms=round((end - start) * 1000),
                start_s=start,
                end_s=end,
                min_speed_kmh=_min_speed(speed, first, last),
            )
        )

    return laps


def _min_speed(speed: Channel | None, first: int, last: int) -> float:
    """The slowest the car went in a lap, in km/h."""
    if speed is None:
        return 0.0
    window = speed.samples[first:last]
    if not window:
        return 0.0
    return min(window) * 3.6


@dataclass(frozen=True)
class Pace:
    """What a set of lap times says about the pace."""

    laps: int
    best_s: float
    mean_s: float
    median_s: float
    spread_s: float
    slowest_s: float

    @classmethod
    def of(cls, times_ms: list[int]) -> Pace:
        times = [value / 1000.0 for value in times_ms]
        return cls(
            laps=len(times),
            best_s=min(times),
            mean_s=fmean(times),
            median_s=median(times),
            spread_s=stdev(times) if len(times) > 1 else 0.0,
            slowest_s=max(times),
        )


def format_lap_time(seconds: float) -> str:
    """A lap time as a driver reads it."""
    minutes, remainder = divmod(seconds, 60.0)
    return f"{int(minutes)}:{remainder:06.3f}"
