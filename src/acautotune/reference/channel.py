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

import time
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

#: How long the program's word that it is driving holds, in seconds.
#:
#: The patch keeps the last value it was given, so a value on its own cannot
#: say whether the program is still there: an app that reloads mid-stint
#: reads whatever was written last, and if that was the "not driving" of the
#: run before, it parks a car that is being driven at a hundred kilometres an
#: hour. Measured on this machine: that is what happened twice, and the car
#: coasted to a stop in the middle of a lap both times.
#:
#: So the word carries the time it was written, and a word older than this is
#: a program that has stopped -- which is also how a program that is killed
#: hands the car back, since a latch would leave it lapping with nobody
#: watching.
DRIVE_FRESH_S = 60.0

#: How often the word is written again while the program drives, in seconds.
HEARTBEAT_S = 1.0

#: When the word was last written, in seconds since the epoch.
_written_at = 0.0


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


def write_drive(active: bool, now: float | None = None) -> None:
    """Say whether the program is driving the car, and when it said so.

    The app hands the car to the game's autopilot and keeps it there until it
    is told otherwise, because only the game can take the car back. A stint
    that ends without this leaves the car lapping for as long as the game is
    open, which is what happened on this machine.

    The answer is written before the time, so a reader that catches the file
    half written still has the answer in front of it.
    """
    global _written_at
    moment = time.time() if now is None else now
    _written_at = moment
    DRIVE_FILE.parent.mkdir(parents=True, exist_ok=True)
    DRIVE_FILE.write_text(
        f"active={1 if active else 0}\nwritten_at={moment:.3f}\n",
        encoding="utf-8",
    )


def keep_driving(now: float | None = None) -> bool:
    """Write the word again, at most once a heartbeat.

    A program that is being waited on writes this while it waits, so the app
    can tell a program that is still working from one that has gone. It gives
    back whether it wrote.
    """
    global _written_at
    moment = time.time() if now is None else now
    if moment - _written_at < HEARTBEAT_S:
        return False
    write_drive(True, moment)
    return True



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
