from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Table:
    """A lookup table a car declares, read against its own points.

    The cars write their tables as lines of ``key|value``, and the keys are
    not always sorted, so the points are sorted once when the table is read.
    """

    points: tuple[tuple[float, float], ...] = ()

    def at(self, key: float) -> float:
        """The value the table gives at a key, read between its points."""
        if not self.points:
            return 0.0
        if key <= self.points[0][0]:
            return self.points[0][1]
        if key >= self.points[-1][0]:
            return self.points[-1][1]
        for (low_key, low_value), (high_key, high_value) in zip(
            self.points, self.points[1:], strict=False
        ):
            if low_key <= key <= high_key:
                span = high_key - low_key
                if span == 0:
                    return high_value
                return low_value + (high_value - low_value) * (key - low_key) / span
        return self.points[-1][1]


def read_table(text: str | None) -> Table:
    """A lookup table in the ``key|value`` form the cars write."""
    if not text:
        return Table()
    points: list[tuple[float, float]] = []
    for line in text.splitlines():
        if "|" not in line:
            continue
        key, _, value = line.partition("|")
        try:
            points.append((float(key.strip()), float(value.strip())))
        except ValueError:
            continue
    return Table(points=tuple(sorted(points)))
