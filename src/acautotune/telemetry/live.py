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


@dataclass
class LiveLaps:
    """The laps the game has counted in the session that is running."""

    folder: Path
    path: Path | None = None
    count: int = 0
    times_ms: list[int] = field(default_factory=list)
    _names: list[str] = field(default_factory=list, repr=False)
    _offset: int = 0
    _partial: bytes = b""
    _last_count: float | None = field(default=None, repr=False)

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
