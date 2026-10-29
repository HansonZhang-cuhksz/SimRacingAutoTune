"""The channels the program writes into and reads from.

The patch's custom-AI interface carries the controls in a shared memory
file, and the patch does not hand the car over on this machine. The
controls therefore go through a file as well, which the in-game app reads
after every simulation update and applies to the car's controls.

The file sits beside the logs the in-game app writes, because that is the
one folder both sides already agree on.

The change of the car's setup travels the same way, in two more files: the
program writes what it wants changed, and the in-game app writes what it
made of it. The change is carried through the patch's own shared storage by
the telemetry bridge, because that is where the bridge and the app meet.
"""

from __future__ import annotations

from pathlib import Path

#: The file the controls are written into.
CHANNEL_FILE = Path(__file__).resolve().parents[3] / "var" / "telemetry" / "controls.txt"

#: The file a change of the car's setup is asked for in.
SETUP_FILE = Path(__file__).resolve().parents[3] / "var" / "telemetry" / "setup.txt"

#: The file the in-game app's answer to that change is written into.
SETUP_RESULT_FILE = (
    Path(__file__).resolve().parents[3] / "var" / "telemetry" / "setup-result.txt"
)

#: The file that says whether the program is driving the car at all.
#:
#: The app hands the car to the game's autopilot, and nothing else hands it
#: back: a session that is left running keeps the car lapping for as long as
#: the game is open. Measured on this machine, a stint the program had
#: finished went on to a hundred laps because the autopilot was still on.
#:
#: So the program says whether it is driving, and the app parks the car when
#: it is not.
DRIVE_FILE = Path(__file__).resolve().parents[3] / "var" / "telemetry" / "drive.txt"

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


def write_setup_request(key: str, value: float, request: int) -> None:
    """Ask the in-game app to change one adjustment of the car's setup.

    The request carries a number, and the app applies a change only when the
    number is one it has not applied before. A number that counts up is
    therefore how a change is asked for, and asking for the same change
    again is a new request.
    """
    SETUP_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETUP_FILE.write_text(
        f"key={key}\nvalue={value:.6f}\nrequest={request}\n",
        encoding="utf-8",
    )


def read_setup_request() -> dict[str, str] | None:
    """The setup change the program asked for, if there is one."""
    try:
        text = SETUP_FILE.read_text(encoding="utf-8")
    except OSError:
        return None
    values: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip()
    return values or None


def write_drive(active: bool) -> None:
    """Say whether the program is driving the car.

    The app hands the car to the game's autopilot and keeps it there until it
    is told otherwise, because only the game can take the car back. A stint
    that ends without this leaves the car lapping for as long as the game is
    open, which is what happened on this machine.
    """
    DRIVE_FILE.parent.mkdir(parents=True, exist_ok=True)
    DRIVE_FILE.write_text(
        "active=1\n" if active else "active=0\n", encoding="utf-8"
    )


def read_drive() -> bool | None:
    """Whether the program is driving, or None when it has not said."""
    try:
        text = DRIVE_FILE.read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines():
        name, _, value = line.partition("=")
        if name.strip() != "active":
            continue
        try:
            return float(value.strip()) >= 0.5
        except ValueError:
            return None
    return None


def read_setup_result() -> dict[str, str] | None:
    """What the in-game app made of the setup change, if it has said."""
    try:
        text = SETUP_RESULT_FILE.read_text(encoding="utf-8")
    except OSError:
        return None
    values: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip()
    return values or None
