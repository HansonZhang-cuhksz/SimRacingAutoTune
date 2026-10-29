"""Ingest the telemetry log the in-game bridge writes.

The bridge writes one CSV per session and a small `.meta` file beside it. The
CSV has one header row and one row per sample; the meta file has the
settings the session ran under, including the ride height at which the car
bottomed out.

This module only reads. It does not know what the channels mean -- that is
the response-feature layer's job -- so it stays a plain, fast table with
column access, and nothing more.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path


class TelemetryError(RuntimeError):
    """Raised when a telemetry log cannot be read."""


@dataclass
class TelemetryLog:
    """One session's telemetry."""

    path: Path
    columns: list[str]
    rows: list[list[float | None]]
    meta: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._cache: dict[str, list[float | None]] = {}

    @property
    def duration_s(self) -> float:
        """How long the session ran, from the first and last sample."""
        times = self.column("time_s")
        if len(times) < 2:
            return 0.0
        first, last = times[0], times[-1]
        if first is None or last is None:
            return 0.0
        return last - first

    @property
    def sample_hz(self) -> float:
        """The rate the session was logged at.

        The sidecar's own figure is used when the bridge wrote one, because
        the rate is not derivable from a log that has gaps in it: a bridge
        that passes over the frames of a paused game leaves the samples
        further apart, and dividing the row count by the duration would then
        report a rate the session never had.
        """
        raw = self.meta.get("sample_hz")
        if raw is not None:
            try:
                stated = float(raw)
            except ValueError:
                stated = 0.0
            if stated > 0.0:
                return stated
        duration = self.duration_s
        if duration <= 0:
            return 0.0
        return (len(self.rows) - 1) / duration

    @property
    def repeated_rows(self) -> int:
        """How many rows are the same as the row before them.

        A game that is paused goes on answering with the frame it last had,
        and a bridge older than 0.8.0 wrote that frame again every time it was
        asked. Measured on a real log: 16621 of 21425 rows were the row before
        them, in one run of 16551 -- 313 seconds of a session that lasted 447.

        Such a row carries no new state. It is worth counting, because every
        share and every average taken over the samples counts it as though it
        were a measurement.
        """
        counted = self.meta.get("repeated_rows")
        if counted is not None:
            try:
                return int(float(counted))
            except ValueError:
                pass
        return self._count_repeats()

    def _count_repeats(self) -> int:
        """How many rows repeat the one before, counted from the rows."""
        cache = getattr(self, "_repeats", None)
        if cache is not None:
            return cache
        index = [place for place, name in enumerate(self.columns) if name != "time_s"]
        counted = 0
        for row in range(1, len(self.rows)):
            here, before = self.rows[row], self.rows[row - 1]
            if all(
                here[place] == before[place]
                for place in index
                if place < len(here) and place < len(before)
            ):
                counted += 1
        self._repeats = counted
        return counted

    @property
    def share_repeated(self) -> float:
        """What part of the log is the same frame handed over again."""
        if not self.rows:
            return 0.0
        return self.repeated_rows / len(self.rows)

    @property
    def min_height_m(self) -> float | None:
        """The ride height at which the car bottoms out, if the session recorded it."""
        raw = self.meta.get("min_height_m")
        if raw is None:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    def column(self, name: str) -> list[float | None]:
        """Every value of one channel, in order.

        The result is cached: a session has tens of thousands of samples and
        the feature layer asks for the same channel once per lap, so
        rebuilding the list each time turns a linear pass into a quadratic
        one.
        """
        cached = self._cache.get(name)
        if cached is not None:
            return cached
        try:
            index = self.columns.index(name)
        except ValueError:
            raise TelemetryError(
                f"{self.path.name} has no channel {name!r}; it has "
                + ", ".join(self.columns[:12])
                + ("..." if len(self.columns) > 12 else "")
            ) from None
        values = [row[index] if index < len(row) else None for row in self.rows]
        self._cache[name] = values
        return values

    def has(self, name: str) -> bool:
        return name in self.columns


def _read_meta(path: Path) -> dict[str, str]:
    """Read the sidecar settings file, if there is one."""
    meta_path = path.with_suffix(".meta")
    if not meta_path.is_file():
        return {}
    values: dict[str, str] = {}
    try:
        text = meta_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    for line in text.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def read_log(path: Path) -> TelemetryLog:
    """Read one telemetry CSV."""
    path = Path(path)
    if not path.is_file():
        raise TelemetryError(f"no telemetry log at {path}")

    try:
        handle = path.open("r", encoding="utf-8", errors="replace", newline="")
    except OSError as error:
        raise TelemetryError(f"cannot read telemetry log {path}: {error}") from error

    with handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration:
            raise TelemetryError(f"{path.name} is empty") from None

        columns = [name.strip() for name in header]
        rows: list[list[float | None]] = []
        width = len(columns)
        short_line = 0
        short_width = 0
        for number, record in enumerate(reader, start=2):
            if not record:
                # A blank line ends the file. The writer does not produce
                # one in the middle of a log.
                break
            if short_line:
                # A row that does not match the header, with more rows after
                # it, means the file is mislabelled: the header and the
                # writer disagreed, and every column after the break names
                # the wrong thing. Reading it anyway would produce
                # confident nonsense, so it is refused.
                raise TelemetryError(
                    f"{path.name} line {short_line} has {short_width} values but the "
                    f"header names {width}. The file is mislabelled; repair it with "
                    f"scripts/repair_log_headers.py before reading it."
                )
            if len(record) != width:
                # The one row that may be short is the last one: a log that
                # is still being written can be caught part way through a
                # line. It is dropped when the file ends.
                short_line, short_width = number, len(record)
                continue
            values: list[float | None] = []
            for cell in record:
                cell = cell.strip()
                if not cell:
                    values.append(None)
                    continue
                try:
                    values.append(float(cell))
                except ValueError:
                    values.append(None)
            rows.append(values)

    return TelemetryLog(
        path=path,
        columns=columns,
        rows=rows,
        meta=_read_meta(path),
    )


def list_logs(directory: Path) -> list[Path]:
    """Every telemetry log in a folder, oldest first."""
    if not directory.is_dir():
        return []
    return sorted(
        (path for path in directory.glob("*.csv") if path.is_file()),
        key=lambda path: path.name,
    )
