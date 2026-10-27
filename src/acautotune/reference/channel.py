"""The channel the program writes the car's controls into.

The patch's custom-AI interface carries the controls in a shared memory
file, and the patch does not hand the car over on this machine. The
controls therefore go through a file as well, which the in-game app reads
after every simulation update and applies to the car's controls.

The file sits beside the logs the in-game app writes, because that is the
one folder both sides already agree on.
"""

from __future__ import annotations

from pathlib import Path

#: The file the controls are written into.
CHANNEL_FILE = Path(__file__).resolve().parents[3] / "var" / "telemetry" / "controls.txt"

#: The order the controls are written in.
#:
#: The in-game app reads them in the same order, so the two sides cannot
#: disagree about what is in the file. The last number is the car the
#: program wants driven.
ORDER = ("gas", "brake", "clutch", "steer", "handbrake", "car")


def write(controls: object, car: int = 0) -> None:
    """Write the controls the program wants the car to have."""
    values = [getattr(controls, name) for name in ORDER[:-1]] + [float(car)]
    CHANNEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    CHANNEL_FILE.write_text(
        " ".join(f"{value:.6f}" for value in values) + "\n",
        encoding="utf-8",
    )


def read() -> dict[str, float] | None:
    """The controls in the file, or None when there are none to read."""
    try:
        text = CHANNEL_FILE.read_text(encoding="utf-8")
    except OSError:
        return None
    parts = text.split()
    if len(parts) < len(ORDER):
        return None
    try:
        values = [float(part) for part in parts[: len(ORDER)]]
    except ValueError:
        return None
    return dict(zip(ORDER, values, strict=True))
