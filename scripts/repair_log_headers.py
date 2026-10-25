"""Repair the header of telemetry logs written by the first bridge build.

The bug
-------

The bridge worked out the shape of a channel by asking for it without naming
a wheel first. For most channels that is right, because the game returns the
whole car in one tuple. For the tyre temperatures it is wrong: an unnamed
wheel means the front left, so the no-argument call returns that tyre's three
temperatures and the bridge wrote a header of three columns while the writer
produced four values.

The consequence was a file whose header was one label short from that point
on, so every column after it was named wrongly. The values themselves were
written in the right order, which is why the file can be repaired rather than
thrown away.

The repair
-----------

The three `tyre_temp_*` labels become one per corner. The script checks the
arithmetic balances against the row width before it writes anything, and
refuses if it does not, so it cannot make a file worse.

    python scripts/repair_log_headers.py var/telemetry
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

# The channel that was mis-detected, and the labels it produced.
BROKEN_PREFIX = "tyre_temp_"
BROKEN_LABELS = ("tyre_temp_0", "tyre_temp_1", "tyre_temp_2")
REPAIRED_LABELS = ("tyre_temp_FL", "tyre_temp_FR", "tyre_temp_RL", "tyre_temp_RR")


def repair(path: Path) -> bool:
    """Repair one log. Returns True when something was changed."""
    with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header is None:
            print(f"{path.name}: empty, skipped")
            return False
        first_row = next(reader, None)

    if first_row is None:
        print(f"{path.name}: no data rows, skipped")
        return False

    width = len(first_row)
    if width == len(header):
        print(f"{path.name}: already consistent ({width} columns)")
        return False

    if width != len(header) + 1:
        print(
            f"{path.name}: header has {len(header)} names, rows have {width} values; "
            "that is not the known fault, refusing"
        )
        return False

    if not all(label in header for label in BROKEN_LABELS):
        print(f"{path.name}: the known fault is not present, refusing")
        return False

    repaired = list(header)
    first = repaired.index(BROKEN_LABELS[0])
    if repaired[first : first + 3] != list(BROKEN_LABELS):
        print(f"{path.name}: the broken labels are not together, refusing")
        return False
    repaired[first : first + 3] = list(REPAIRED_LABELS)

    if len(repaired) != width:
        print(f"{path.name}: repair gives {len(repaired)} names for {width} values, refusing")
        return False

    backup = path.with_suffix(path.suffix + ".badheader")
    backup.write_text(",".join(header) + "\n", encoding="utf-8")

    lines = [",".join(repaired)]
    with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.reader(handle)
        next(reader)
        for record in reader:
            if record:
                lines.append(",".join(record))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(
        f"{path.name}: header repaired, {len(header)} -> {len(repaired)} names; "
        f"original header kept in {backup.name}"
    )
    return True


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    folder = Path(argv[0])
    logs = sorted(folder.glob("*.csv")) if folder.is_dir() else [Path(argv[0])]
    if not logs:
        print(f"no logs in {folder}")
        return 1
    changed = sum(1 for path in logs if repair(path))
    print(f"{changed} of {len(logs)} logs repaired")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
