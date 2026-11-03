"""The laps of a session that is still running.

The bridge writes one file per session and appends to it while the session
runs, so the laps of a stint that has not finished yet are read from the file
as it grows. The game's own counter says which laps count and the game's own
time says how long each of them took: the counter moves when the game commits
a lap, and the time of the lap that was committed is written at that same
moment.

Reading the file as it grows needs two things the game's own dump does not
need. The last line of the file is written in pieces while the session runs,
so a line that is not finished is kept until the rest of it arrives. And a
session that starts again writes a new file, so the laps of the old session
are set aside when a new file appears.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

#: The prefix of the files the bridge writes.
LOG_PREFIX = "ac-"

#: The speed above which the car counts as moving, in km/h.
#:
#: Settling of the suspension when the car spawns in the pit box can produce
#: transient wheel speeds up to ~5 km/h while stationary. A moving car drives
#: well above this.
MOVING_KMH = 10.0


@dataclass
class LiveLaps:
    """The laps the game has counted in the session that is running."""

    folder: Path
    #: The log the session had before this one began. The laps in it were
    #: driven before the watcher began, so they are not the watcher's own.
    previous_log: Path | None = None
    path: Path | None = None
    count: int = 0
    times_ms: list[int] = field(default_factory=list)
    #: The speed in the last row read, in km/h, or None before a row arrives.
    #:
    #: The laps say whether the car is lapping; the speed says whether the car
    #: is moving at all. They are different questions, and a stint that only
    #: asks the first one cannot tell the failure of the game's driver from a
    #: car that has been let go of: measured on this machine, the autopilot
    #: stopped applying any input at seventy-five seconds of a lap, the car
    #: coasted to a stop off the track, and the session counted nothing more.
    speed_kmh: float | None = None
    #: Whether the car has moved at all in the session that is running.
    #:
    #: The speed is the speed of the last row read, and a reader that is given
    #: a whole session at once only sees where it ended. This is the other
    #: question -- has this car moved, ever -- and a session read in one go
    #: answers it.
    moved: bool = False
    #: How many rows have been read from the session that is running.
    rows: int = 0
    #: The lap count the watcher had when it started reading, and how many
    #: lap times it had then. What came before is not this stint's.
    _start_count: int = 0
    _start_times: int = 0
    #: Whether the watcher has taken its baseline yet. The baseline is the
    #: laps of the log the session had before, when that is the log the
    #: watcher began with: those laps were driven before the watcher began.
    #: A log that comes later is a session that started again, and its laps
    #: are new ones.
    _baseline_taken: bool = False
    _names: list[str] = field(default_factory=list, repr=False)
    _offset: int = 0
    _partial: bytes = b""
    _last_count: float | None = field(default=None, repr=False)

    @property
    def laps(self) -> int:
        """The laps counted since this watcher started reading.

        The game's own lap number counts the laps of the session, which is
        not the same thing: a stint that continues a session the run before
        it left open would count that session's laps as its own. What a stint
        has to know is how many laps it drove.
        """
        return max(0, self.count - self._start_count)

    @property
    def lap_times_ms(self) -> list[int]:
        """The lap times counted since this watcher started reading."""
        return self.times_ms[self._start_times :]

    def newest(self) -> Path | None:
        """The file the bridge is writing now."""
        if not self.folder.is_dir():
            return None
        logs = sorted(self.folder.glob(f"{LOG_PREFIX}*.csv"), key=lambda path: path.stat().st_mtime)
        return logs[-1] if logs else None

    def read(self) -> int:
        """Read what has been written since the last call, and give the lap count."""
        path = self.newest()
        if path is None:
            return self.count
        if path != self.path:
            self.path = path
            self._names = []
            self._offset = 0
            self._partial = b""
            self._last_count = None
            self.count = 0
            self.times_ms = []
            self.speed_kmh = None
            self.moved = False
            self.rows = 0
            # A log that comes after the first is a session that started
            # again: its laps are new ones, and they all count.
            if self._baseline_taken:
                self._start_count = 0
                self._start_times = 0

        try:
            with path.open("rb") as handle:
                handle.seek(self._offset)
                chunk = handle.read()
        except OSError:
            return self.count
        self._offset += len(chunk)

        data = self._partial + chunk
        lines = data.split(b"\n")
        # The last piece is the line being written; it is kept until the rest
        # of it arrives.
        self._partial = lines.pop()

        for line in lines:
            self._read_line(line)
        if not self._baseline_taken:
            # The baseline is the laps of the log the session had before, when
            # that is the log the watcher began with: they were driven before
            # the watcher began. A log the watcher begins with that is not
            # that one is a log of its own -- the session started again and
            # wrote it -- and its laps are the watcher's own.
            self._baseline_taken = True
            if self.previous_log is not None and path == self.previous_log:
                self._start_count = self.count
                self._start_times = len(self.times_ms)
        return self.count

    def _read_line(self, line: bytes) -> None:
        """One row of the log."""
        text = line.decode("utf-8", errors="replace").strip()
        if not text:
            return
        if not self._names:
            self._names = text.split(",")
            return

        values = text.split(",")
        speed = self._value(values, "speed_kmh")
        if speed is not None:
            self.speed_kmh = speed
            if speed > MOVING_KMH:
                self.moved = True
        self.rows += 1
        count = self._value(values, "lap_count")
        if count is None:
            return
        if self._last_count is None:
            self._last_count = count
            return
        if count < self._last_count:
            # The session started again, and the laps of the old one are of
            # no use to the round that is being measured now.
            self.count = 0
            self.times_ms = []
        elif count > self._last_count:
            self.count = int(count)
            official = self._value(values, "last_lap_ms")
            if official is not None and official > 0:
                self.times_ms.append(int(official))
        self._last_count = count

    def _value(self, values: list[str], name: str) -> float | None:
        """One channel's value in a row."""
        try:
            index = self._names.index(name)
        except ValueError:
            return None
        if index >= len(values):
            return None
        text = values[index].strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
