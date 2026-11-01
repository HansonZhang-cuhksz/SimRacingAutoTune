"""The conversation's own drive: the car drives, the tool measures, and the
conversation carries on with what was measured.

A conversation that can only describe a session the driver drove cannot tune a
car. The half that changes the car is the half that is not the explanation:
the conversation prescribes a change, applies it to the running session, and
then has to find out whether the car did what it said it would -- and the only
way to find that out is to have the car drive again and measure it.

So the conversation can be told to drive. The car is handed to the game's own
autopilot, it drives the laps asked for, the session it wrote is measured, and
the conversation continues with the new numbers: the diagnosis is made again
from what the car did, the plan is made again from that diagnosis, and the
standing instruction is checked against the session that followed the change.

What the driver is asked for, and what they get back, is the same as the loop's
own: the number of laps, the track, and the car. The conversation adds the part
the loop does not have, which is the talking.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

#: How long the car is given to settle after the session is restarted.
RESTART_SETTLE_S = 3.0


@dataclass
class DriveOutcome:
    """What one drive of the conversation produced."""

    #: The log the bridge wrote for the session the car drove.
    log: Path | None = None
    #: How many laps the game counted.
    laps: int = 0
    #: The best of them, in seconds.
    best_s: float | None = None
    #: Why the drive did not happen, when it did not.
    reason: str = ""
    #: Whether the car is still with the program.
    driving: bool = False


def drive_the_car(
    rig,
    telemetry_folder: Path,
    laps: int,
    previous_log: Path | None = None,
    on_session_restarted=None,
) -> DriveOutcome:
    """Drive the car for a stint, and say what came of it.

    `rig` is the loop's own rig, so the calls that touch the game are the same
    ones the loop makes and the game is stood in for in the tests in exactly
    the same way.

    The session is started again first, because a stint that inherits the laps
    of the one before it measures a car that was not driven for this round.
    """
    from ..reference import channel

    channel.write_drive(True)
    try:
        if previous_log is not None and on_session_restarted is not None:
            on_session_restarted()
        report = rig.drive(laps, telemetry_folder, previous_log)
    except Exception as error:
        return DriveOutcome(reason=str(error))
    finally:
        channel.write_drive(False)

    outcome = DriveOutcome(log=report.log, laps=len(report.laps))
    if report.laps:
        outcome.best_s = min(report.laps) / 1000.0
    return outcome


def the_session_to_check_against(paths, car_id: str, driven: DriveOutcome) -> Path | None:
    """The session the standing instruction is checked against.

    It is the session the conversation drove, when it has driven one, and the
    session it was given otherwise.
    """
    if driven.log is not None:
        return driven.log
    from ..ac.setups import last_setup_path

    path = last_setup_path(paths.setups_root, car_id)
    return path


def wait_for_the_laps(rig, telemetry_folder: Path, laps: int, timeout_s: float) -> DriveOutcome:
    """Wait for the laps of a session the driver started themselves.

    The conversation is sometimes given a session that is still running, and
    the laps of it arrive while the driver is driving. This waits for them and
    reports what arrived.
    """
    from ..telemetry.live import LiveLaps

    watcher = LiveLaps(telemetry_folder)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        watcher.read()
        if watcher.laps >= laps:
            return DriveOutcome(
                log=watcher.path,
                laps=len(watcher.lap_times_ms),
                best_s=(
                    min(watcher.lap_times_ms) / 1000.0 if watcher.lap_times_ms else None
                ),
            )
        time.sleep(0.5)
    return DriveOutcome(log=watcher.path, laps=watcher.laps)
