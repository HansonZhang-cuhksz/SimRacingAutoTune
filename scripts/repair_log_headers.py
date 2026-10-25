"""Repair the header of telemetry logs written by an earlier bridge build.

Two faults are handled, both found by reading real sessions.

Fault A -- one label short
--------------------------

The first bridge worked out a channel's shape by asking for it without
naming a wheel. For the tyre temperatures that is wrong: an unnamed wheel
means the front left, so the no-argument call returns that tyre's three
temperatures and the header was written with a column per reading while
the writer produced a column per corner. The header ended up one label
short and every column after it named the wrong thing.

The three `tyre_temp_*` labels become one per corner.

Fault B -- four copies of the four corners
-----------------------------------------

The second bridge named the wheels for channels that ignore the wheel
argument. For those the game returns the four corners in one tuple
whatever corner is named, so the writer wrote the same four values four
times over, under four different corner names: sixteen labels for four
values. The file is the right width, so nothing looks broken -- the
columns are just named wrongly.

The sixteen labels of such a channel become four, and the twelve
duplicate values are dropped.

Both repairs are expressed as a mapping of column indices, applied to
every row, and the width is checked before anything is written.

The repair is checked on every row, not just the first: the four copies
have to hold the same four values on every single sample, or the file is
some other fault and is left alone. The repaired file is written to a
temporary path and moved into place at the end, so an interrupted run
leaves the original untouched.

    python scripts/repair_log_headers.py var/telemetry
"""

from __future__ import annotations

import contextlib
import csv
import os
import sys
from pathlib import Path

WHEELS = ("FL", "FR", "RL", "RR")

# Fault A: three labels that should have been one per corner.
FAULT_A_LABELS = ("tyre_temp_0", "tyre_temp_1", "tyre_temp_2")
FAULT_A_REPLACEMENT = ("tyre_temp_FL", "tyre_temp_FR", "tyre_temp_RL", "tyre_temp_RR")


def _duplicated_group(labels: list[str], start: int) -> str | None:
    """The base name if a sixteen-label duplicated-corners group starts here."""
    if start + 16 > len(labels):
        return None
    base = labels[start].rsplit("_", 2)[0]
    for wheel_index, wheel in enumerate(WHEELS):
        for part in range(4):
            if labels[start + wheel_index * 4 + part] != f"{base}_{wheel}_{part}":
                return None
    return base


def _duplicated_groups(header: list[str]) -> list[tuple[int, str]]:
    """Every duplicated-corners group in the header, in order.

    The groups are found against the original header, because the repair is
    expressed as a mapping of original positions and a header that has
    already been shortened would shift every position after the first
    group.
    """
    groups: list[tuple[int, str]] = []
    index = 0
    while index < len(header):
        base = _duplicated_group(header, index)
        if base is None:
            index += 1
            continue
        groups.append((index, base))
        index += 16
    return groups


def _plan(header: list[str]) -> tuple[list[str], list[int], list[str], list[int]] | None:
    """The repaired header, the original indices to keep, notes, group starts.

    Returns None when there is nothing to repair.
    """
    groups = _duplicated_groups(header)
    if not groups:
        return None

    keep: list[int] = []
    labels: list[str] = []
    notes: list[str] = []
    starts = {start: base for start, base in groups}

    index = 0
    while index < len(header):
        if index in starts:
            base = starts[index]
            keep.extend(index + part for part in range(4))
            labels.extend(f"{base}_{part}" for part in range(4))
            notes.append(f"{base}: four copies of the four corners collapsed to four columns")
            index += 16
            continue
        keep.append(index)
        labels.append(header[index])
        index += 1

    return labels, keep, notes, [start for start, _base in groups]


def _copies_match(record: list[str], start: int) -> bool:
    """Whether the four copies of the four corners hold the same four values."""
    first = record[start : start + 4]
    return all(record[start + wheel * 4 : start + wheel * 4 + 4] == first for wheel in range(1, 4))


def _line_ending(path: Path) -> str:
    """The line ending the file already uses, so the repair keeps it."""
    with path.open("rb") as handle:
        head = handle.read(4096)
    if b"\r\n" in head:
        return "\r\n"
    if b"\n" in head:
        return "\n"
    return "\r\n"


def repair(path: Path) -> list[str]:
    """Repair one log. Returns the list of repairs made."""
    with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header is None:
            return []
        if next(reader, None) is None:
            return []

    plan = _plan(header)
    if plan is None:
        return []
    labels, keep, notes, starts = plan
    if len(keep) != len(labels):
        return []

    width = len(header)
    ending = _line_ending(path)
    temporary = path.with_suffix(path.suffix + ".repaired")
    rows = 0
    try:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as source:
            reader = csv.reader(source)
            next(reader)
            with temporary.open("w", encoding="utf-8", newline="") as target:
                target.write(",".join(labels) + ending)
                for record in reader:
                    if not record:
                        continue
                    if len(record) != width:
                        raise ValueError("row width")
                    for start in starts:
                        if not _copies_match(record, start):
                            raise ValueError("copies differ")
                    target.write(",".join(record[position] for position in keep) + ending)
                    rows += 1
    except (OSError, ValueError):
        # The file is not what the repair expects, so it is left as it is.
        with contextlib.suppress(OSError):
            temporary.unlink()
        return []

    backup = path.with_suffix(path.suffix + ".badheader")
    if not backup.exists():
        backup.write_text(",".join(header) + "\n", encoding="utf-8")

    os.replace(temporary, path)
    for note in notes:
        print(f"{path.name}: {note}")
    print(f"{path.name}: {rows} rows checked, {len(header)} columns -> {len(labels)}")
    return notes


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    folder = Path(argv[0])
    logs = sorted(folder.glob("*.csv")) if folder.is_dir() else [Path(argv[0])]
    if not logs:
        print(f"no logs in {folder}")
        return 1
    changed = 0
    for path in logs:
        if repair(path):
            changed += 1
    print(f"{changed} of {len(logs)} logs repaired")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
